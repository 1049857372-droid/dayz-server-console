"""v2「模组配置」页：EXP 商店配置 + AI 配置 三段式可视化编辑。

三栏布局：

- 左栏「功能」分两组：
  · 商人功能：商品配置（Market）/ 商人配置（Traders）/ 商人坐标（.map）
    + 动作项：商店检测 / 修复…、清空安全区库存…
  · AI 配置：装备配置（Loadouts）/ 掉落配置（AI/LootDrops）/ AI 数值（Settings/AISettings.json）
- 中栏：搜索 + 列表（只显示文件名与一句关系）
- 右栏：配置详情（保存按钮与标题同一行）+ 一行可点击的关系链 + 编辑区

数据来源全部跟随控制台当前状态，**不提供手动选择目录**：

- 配置（Traders / Market / Loadouts / AI / Settings）：当前模组配置 ``ws.profiles_dir/ExpansionMod``；
- 坐标与安全区：当前地图目录 ``core.map_dir(ws)/expansion``。

顶部两条路径可双击直接打开所在文件夹。保存前自动备份 ``.bak_<时间戳>``，
写回保留原文件缩进 / 换行 / BOM；.map 只重写被修改的那一行。
"""
from __future__ import annotations

import html as _html
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import core, exp_ai, exp_cfg, exp_world, snapshots, theme_v2 as T
from .ai_panels import AiSettingsPanel, DropEditor, LoadoutPanel
from .exp_action_pages import ClearZonePage, ExpFixPage
from .wheel_guard import ensure_wheel_guard
from .mod_cfg_legacy import (
    BatchPriceDialog,
    ITEM_COLUMNS,
    MarketItemDialog,
    TraderItemDialog,
    _Panel,
    _clamp_int,
    _fl,
    _fmt_num,
    _hint,
    _icon_combo,
    _mid_elide,
    _section,
)
from .utils import open_in_explorer
from .widgets import Btn

FUNCS = ("market", "trader", "coord", "loadout", "drop", "aisettings")

FUNC_META = {
    "market": ("商品配置", "Market/*.json"),
    "trader": ("商人配置", "Traders/*.json"),
    "coord": ("商人坐标", "*.map"),
    "loadout": ("装备配置", "Loadouts/*.json"),
    "drop": ("掉落配置", "AI/LootDrops/*.json"),
    "aisettings": ("AI 数值", "Settings/AISettings.json"),
}

# 左栏功能列表布局：分组标题（不可选）/ 功能项（选择题）/ 动作项（点击直接执行）
FUNC_LAYOUT: tuple[tuple[str, str], ...] = (
    ("group", "商人功能"),
    ("func", "market"),
    ("func", "trader"),
    ("func", "coord"),
    ("action", "fix"),
    ("action", "clearzone"),
    ("group", "AI 配置"),
    ("func", "loadout"),
    ("func", "drop"),
    ("func", "aisettings"),
)

ACTION_META: dict[str, tuple[str, str]] = {
    "fix": ("商店检测", "扫描并修复当前模组配置的 Market / Traders 问题（先备份）"),
    "clearzone": ("清空库存", "清空当前地图 traderzones 的安全区库存（自动备份，最多保留 2 份）"),
}

# 新建文件按钮文案（按功能）
NEW_BTN_TEXT = {
    "market": "新建商品分类…",
    "loadout": "新建装备配置…",
    "drop": "新建掉落配置…",
}

# 商品表列：窄列宽，优先保证「类名」可读（表格内出现横向滚动也比挤成省略号好）
MK_COLUMNS: list[tuple[str, int]] = [
    ("类名", 164),
    ("最低价", 58),
    ("最高价", 58),
    ("售卖%", 54),
    ("最低库存", 62),
    ("最高库存", 62),
    ("数量%", 54),
    ("附件", 38),
    ("变体", 38),
]

_EPS_POS = 0.75e-6
_EPS_2 = 0.005


def _num(v, default: float = 0.0) -> float:  # noqa: ANN001
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _normalize_clothes(text: str) -> str:
    """服装类名：逗号 / 点号 / 顿号 / 空白都当分隔，统一输出英文逗号。"""
    return ",".join(x for x in re.split(r"[\s,，、;；.。]+", str(text or "").strip()) if x)


class _CoordTreeDelegate(QStyledItemDelegate):
    """坐标树两项绘制：组 = 文件名 + 安全区/商人数量；子项 = 商人 + 行号。"""

    def sizeHint(self, option, index) -> QSize:  # noqa: ANN001
        return QSize(120, 42 if index.parent().isValid() else 46)

    def paint(self, painter, option, index) -> None:  # noqa: ANN001
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = (opt.text or "").replace("\u2028", "\n")
        opt.text = ""
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        style = opt.widget.style() if opt.widget is not None else self.parent().style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        title, _sep, sub = text.partition("\n")
        if not title:
            return
        head = not index.parent().isValid()
        painter.save()
        painter.setRenderHint(painter.RenderHint.TextAntialiasing, True)
        rect = opt.rect.adjusted(3, 2, -3, -2)
        f1 = QFont(opt.font)
        f1.setPointSizeF(8.5 if head else 9.0)
        f1.setBold(head)
        painter.setFont(f1)
        painter.setPen(QColor(T.ACCENT if head else T.TEXT))
        fm = painter.fontMetrics()
        lh = fm.height()
        painter.drawText(QPointF(rect.left(), rect.top() + fm.ascent()), title)
        f2 = QFont(opt.font)
        f2.setPointSizeF(8.0)
        painter.setFont(f2)
        painter.setPen(QColor(T.MUTED))
        fm2 = painter.fontMetrics()
        painter.drawText(QPointF(rect.left(), rect.top() + lh + 1 + fm2.ascent()), sub)
        painter.restore()


def _href(scheme: str, key: str) -> str:
    return f"{scheme}:{quote(key, safe='')}"


def _lnk(text: str, scheme: str, key: str) -> str:
    return (
        f'<a href="{_href(scheme, key)}" '
        f'style="color:{T.ACCENT}; text-decoration:none;">{_html.escape(text)}</a>'
    )


def _warn(text: str) -> str:
    return f'<span style="color:{T.WARN}">{_html.escape(text)}</span>'


def _muted(text: str) -> str:
    return f'<span style="color:{T.MUTED}">{_html.escape(text)}</span>'


# ---------------------------------------------------------------- 弹窗（新建分类 / types 导入）
class NewCategoryDialog(QDialog):
    """新建一个空白的 Market 商品分类文件。"""

    def __init__(self, parent: QWidget | None = None, existing=()) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle("新建商品分类")
        self.setMinimumWidth(480)
        self._existing = {str(x).lower() for x in existing}
        self._result: tuple[str, str] | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        t = QLabel("新建 Market 商品分类")
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.ed_stem = QLineEdit()
        self.ed_stem.setPlaceholderText("文件名（不含 .json），如 New_Shop_Category")
        self.ed_display = QLineEdit()
        self.ed_display.setPlaceholderText("显示名称（留空 = 与文件名相同）")
        grid.addWidget(_fl("分类文件名"), 0, 0)
        grid.addWidget(self.ed_stem, 0, 1)
        grid.addWidget(_fl("显示名称"), 1, 0)
        grid.addWidget(self.ed_display, 1, 1)
        lay.addLayout(grid)
        self.lbl_err = QLabel("")
        self.lbl_err.setObjectName("dangerText")
        lay.addWidget(self.lbl_err)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bc = Btn("取消", "ghost")
        bc.clicked.connect(self.reject)
        bo = Btn("创建", "primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        bar.addWidget(bc)
        bar.addWidget(bo)
        lay.addLayout(bar)

    def _ok(self) -> None:
        stem = self.ed_stem.text().strip()
        if stem.lower().endswith(".json"):
            stem = stem[:-5].strip()
        if not stem:
            self.lbl_err.setText("分类文件名不能为空")
            return
        if any(ch in stem for ch in '\\/:*?"<>|') or any(ch.isspace() for ch in stem):
            self.lbl_err.setText("文件名不能包含空格或 \\ / : * ? \" < > |")
            return
        if stem.lower() in self._existing:
            self.lbl_err.setText(f"分类文件「{stem}.json」已存在")
            return
        disp = self.ed_display.text().strip() or stem
        self._result = (stem, disp)
        self.accept()

    def result_pair(self) -> tuple[str, str] | None:
        return self._result


class NewSimpleFileDialog(QDialog):
    """新建一个空白配置文件（装备 / 掉落）：只填文件名。"""

    def __init__(self, parent: QWidget | None = None, title: str = "", field_label: str = "文件名",
                 placeholder: str = "", existing=()) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self._existing = {str(x).lower() for x in existing}
        self._result: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        t = QLabel(title)
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_fl(field_label))
        self.ed_stem = QLineEdit()
        self.ed_stem.setPlaceholderText(placeholder)
        row.addWidget(self.ed_stem, 1)
        lay.addLayout(row)
        self.lbl_err = QLabel("")
        self.lbl_err.setObjectName("dangerText")
        lay.addWidget(self.lbl_err)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bc = Btn("取消", "ghost")
        bc.clicked.connect(self.reject)
        bo = Btn("创建", "primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        bar.addWidget(bc)
        bar.addWidget(bo)
        lay.addLayout(bar)

    def _ok(self) -> None:
        stem = self.ed_stem.text().strip()
        if stem.lower().endswith(".json"):
            stem = stem[:-5].strip()
        if not stem:
            self.lbl_err.setText("文件名不能为空")
            return
        if any(ch in stem for ch in '\\/:*?"<>|') or any(ch.isspace() for ch in stem):
            self.lbl_err.setText("文件名不能包含空格或 \\ / : * ? \" < > |")
            return
        if stem.lower() in self._existing:
            self.lbl_err.setText(f"文件「{stem}.json」已存在")
            return
        self._result = stem
        self.accept()

    def result_stem(self) -> str | None:
        return self._result


class TypesImportDialog(QDialog):
    """从 types.xml 提取物品类名，批量加入当前商品分类。"""

    def __init__(self, parent: QWidget | None = None, start_dir: Path | None = None,
                 existing=()) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.setWindowTitle("从 types 导入商品")
        self.setMinimumSize(680, 660)
        self._start_dir = Path(start_dir) if start_dir else None
        self._existing = {str(x).lower() for x in existing}
        self._names: list[str] = []
        self._result: list[dict] = []
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(8)
        t = QLabel("从 types 导入商品")
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)

        frow = QHBoxLayout()
        frow.setSpacing(6)
        self.ed_file = QLineEdit()
        self.ed_file.setReadOnly(True)
        self.ed_file.setPlaceholderText("尚未选择 types 文件…")
        self.btn_pick = Btn("选择 types 文件…", "plain")
        self.btn_pick.setFixedHeight(30)
        self.btn_pick.clicked.connect(self._pick_file)
        frow.addWidget(self.ed_file, 1)
        frow.addWidget(self.btn_pick)
        lay.addLayout(frow)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        grid.setColumnStretch(5, 1)
        self.ed_min = QLineEdit("100")
        self.ed_max = QLineEdit("200")
        self.ed_sell = QLineEdit("10")
        self.ed_minstock = QLineEdit("0")
        self.ed_maxstock = QLineEdit("1")
        self.sp_qty = QSpinBox()
        self.sp_qty.setRange(-1, 100)
        self.sp_qty.setValue(-1)
        self.sp_qty.setSpecialValueText("不适用（-1）")
        grid.addWidget(_fl("最低价"), 0, 0)
        grid.addWidget(self.ed_min, 0, 1)
        grid.addWidget(_fl("最高价"), 0, 2)
        grid.addWidget(self.ed_max, 0, 3)
        grid.addWidget(_fl("售卖%"), 0, 4)
        grid.addWidget(self.ed_sell, 0, 5)
        grid.addWidget(_fl("最低库存"), 1, 0)
        grid.addWidget(self.ed_minstock, 1, 1)
        grid.addWidget(_fl("最高库存"), 1, 2)
        grid.addWidget(self.ed_maxstock, 1, 3)
        grid.addWidget(_fl("数量%"), 1, 4)
        grid.addWidget(self.sp_qty, 1, 5)
        lay.addLayout(grid)

        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("cfgSearch")
        self.ed_search.setPlaceholderText("搜索物品类名…")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda _t: self._rebuild_list())
        self.btn_all = Btn("全选", "plain")
        self.btn_all.setFixedHeight(28)
        self.btn_all.clicked.connect(lambda: self._check_all(True))
        self.btn_none = Btn("全不选", "plain")
        self.btn_none.setFixedHeight(28)
        self.btn_none.clicked.connect(lambda: self._check_all(False))
        srow.addWidget(self.ed_search, 1)
        srow.addWidget(self.btn_all)
        srow.addWidget(self.btn_none)
        lay.addLayout(srow)

        self.list_w = QListWidget()
        self.list_w.setObjectName("modList")
        self.list_w.itemChanged.connect(lambda _it: self._update_count())
        lay.addWidget(self.list_w, 1)

        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("hintText")
        lay.addWidget(self.lbl_count)
        self.lbl_err = QLabel("")
        self.lbl_err.setObjectName("dangerText")
        lay.addWidget(self.lbl_err)

        bar = QHBoxLayout()
        bar.addStretch(1)
        bc = Btn("取消", "ghost")
        bc.clicked.connect(self.reject)
        bo = Btn("导入所选", "primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        bar.addWidget(bc)
        bar.addWidget(bo)
        lay.addLayout(bar)
        self._update_count()

    def _pick_file(self) -> None:
        start = str(self._start_dir) if self._start_dir and self._start_dir.is_dir() else ""
        fn, _f = QFileDialog.getOpenFileName(
            self, "选择 types 文件", start, "types 文件 (*.xml);;所有文件 (*)"
        )
        if not fn:
            return
        self.load_file(Path(fn))

    def load_file(self, path: Path | str) -> bool:
        path = Path(path)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            self.lbl_err.setText(f"读取失败：{exc}")
            return False
        text = ""
        for enc in ("utf-8-sig", "gbk", "utf-8"):
            try:
                text = raw.decode(enc)
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if not text:
            text = raw.decode("utf-8", errors="replace")
        names = exp_cfg.parse_types_names(text)
        if not names:
            self.lbl_err.setText("这个文件里没有找到 <type name=\"...\"> 物品类名，确认选的是 types.xml。")
            return False
        self._names = names
        self.ed_file.setText(str(path))
        self.ed_file.setToolTip(str(path))
        self.lbl_err.setText("")
        self._rebuild_list()
        return True

    def _rebuild_list(self) -> None:
        prev_checked = set(self._checked_names())
        flt = self.ed_search.text().strip().lower()
        self.list_w.blockSignals(True)
        try:
            self.list_w.clear()
            for name in self._names:
                if flt and flt not in name.lower():
                    continue
                exists = name.lower() in self._existing
                it = QListWidgetItem(name + ("（已存在）" if exists else ""))
                it.setData(Qt.ItemDataRole.UserRole, name)
                if exists:
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    it.setForeground(QColor(T.MUTED))
                    it.setToolTip("当前分类里已有该商品，跳过")
                    it.setCheckState(Qt.CheckState.Unchecked)
                else:
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                                | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(Qt.CheckState.Checked if name in prev_checked else Qt.CheckState.Unchecked)
                self.list_w.addItem(it)
        finally:
            self.list_w.blockSignals(False)
        self._update_count()

    def _checked_names(self) -> list[str]:
        out: list[str] = []
        for i in range(self.list_w.count()):
            it = self.list_w.item(i)
            if it is None or it.isHidden():
                continue
            if not (it.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                continue
            if it.checkState() == Qt.CheckState.Checked:
                out.append(str(it.data(Qt.ItemDataRole.UserRole) or ""))
        return [x for x in out if x]

    def _check_all(self, state: bool) -> None:
        self.list_w.blockSignals(True)
        try:
            for i in range(self.list_w.count()):
                it = self.list_w.item(i)
                if it is None or it.isHidden():
                    continue
                if it.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    it.setCheckState(Qt.CheckState.Checked if state else Qt.CheckState.Unchecked)
        finally:
            self.list_w.blockSignals(False)
        self._update_count()

    def _update_count(self) -> None:
        total = len(self._names)
        exist = sum(1 for n in self._names if n.lower() in self._existing)
        selected = len(self._checked_names())
        self.lbl_count.setText(
            f"共 {total} 个类名 · 可导入 {total - exist} · 已存在 {exist} · 已勾选 {selected}"
        )

    def _ok(self) -> None:
        names = self._checked_names()
        if not names:
            self.lbl_err.setText("请先勾选要导入的物品类名")
            return
        items: list[dict] = []
        for name in names:
            item, err = exp_cfg.build_market_item(
                name, self.ed_min.text(), self.ed_max.text(), self.ed_sell.text(),
                self.ed_minstock.text(), self.ed_maxstock.text(),
                str(int(self.sp_qty.value())), "", "",
            )
            if err or item is None:
                self.lbl_err.setText(f"{name}：{err or '数据无效'}")
                return
            items.append(exp_cfg.order_item(item))
        self._result = items
        self.accept()

    def result_items(self) -> list[dict]:
        return self._result


# ---------------------------------------------------------------- 路径框（双击打开）
class _PathBox(QFrame):
    doubleClicked = Signal()

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("pathChip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(2)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("chipKey")
        self.value_lbl = QLabel("—")
        self.value_lbl.setObjectName("chipVal")
        for w in (self.title_lbl, self.value_lbl):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.title_lbl)
        lay.addWidget(self.value_lbl)
        self.setMinimumWidth(200)

    def set_path(self, display: str, tooltip: str, warn: bool = False) -> None:
        self.value_lbl.setText(display)
        self.value_lbl.setToolTip(tooltip)
        self.setToolTip(tooltip)
        self.value_lbl.setStyleSheet(f"color:{T.WARN};" if warn else "")

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.doubleClicked.emit()
        super().mouseDoubleClickEvent(event)


# ---------------------------------------------------------------- 页面
class ModCfgPage(QWidget):
    def __init__(self, win) -> None:  # noqa: ANN001
        super().__init__()
        self.win = win
        self.ws = None
        self.world = exp_world.World()
        self.kind = "market"
        self.action: str | None = None  # None | "fix" | "clearzone"（工作区动作页）
        self.sel_key: str | None = None
        self.doc: exp_cfg.Doc | None = None
        self.point: exp_world.MapPoint | None = None
        self._prof_dir: Path | None = None
        self._mission_dir: Path | None = None
        self._exp_dir: Path | None = None
        self._map_exp: Path | None = None
        self._loading = False
        self._loading_list = False
        self._just_saved = False
        self._mk_rows: list[int] = []
        self._tr_pairs: list[tuple[str, int]] = []
        self._func_rows: dict[str, int] = {}
        self._loading_detail = False
        ensure_wheel_guard()
        self._build()

    # ============================================================ 构建
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # 顶部：两条路径（跟随当前模组配置 / 当前地图，不可手动选择，双击打开）
        top = QHBoxLayout()
        top.setContentsMargins(2, 0, 2, 0)
        top.setSpacing(8)
        self.box_profiles = _PathBox("模组配置 · ExpansionMod")
        self.box_profiles.doubleClicked.connect(self._open_profiles_dir)
        self.box_map = _PathBox("地图 · expansion")
        self.box_map.doubleClicked.connect(self._open_map_dir)
        self.btn_refresh_top = Btn("重新加载", "ghost")
        self.btn_refresh_top.clicked.connect(self._manual_refresh)
        # 当前绑定预设：与两条路径同一行（只显示绑定哪个预设，详情看悬停提示）
        self.lbl_snap = QLabel("● 当前绑定预设：—")
        self.lbl_snap.setObjectName("chipVal")
        self.lbl_snap.setFont(T.sans_font(9))
        self.lbl_snap.setWordWrap(False)
        self.lbl_snap.setMinimumWidth(0)
        self.lbl_snap.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_snap.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # 手动切换：把当前绑定预设的备份套到磁盘（地图配置 + 模组配置）；没有绑定预设置灰
        self.btn_switch = Btn("切换至当前预设", "plain")
        self.btn_switch.setFont(T.sans_font(9))
        self.btn_switch.setEnabled(False)
        self.btn_switch.setToolTip("当前没有绑定预设（先在「模组管理」挂载预设 / 「更换地图」绑定预设）")
        self.btn_switch.clicked.connect(self._click_switch)
        # 顶栏整理成一行：两条路径（等宽拉伸）+ 当前绑定预设 + 两个操作按钮；
        # 路径框允许收窄到 150 给标签/按钮让位，标签不压缩文字，按钮统一 32px 高居中对齐。
        self.box_profiles.setMinimumWidth(150)
        self.box_map.setMinimumWidth(150)
        self.lbl_snap.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_snap.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.btn_switch.setFixedHeight(32)
        self.btn_refresh_top.setFixedHeight(32)
        top.addWidget(self.box_profiles, 1)
        top.addWidget(self.box_map, 1)
        top.addWidget(self.lbl_snap, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.btn_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.btn_refresh_top, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)

        # ---- 左栏：功能（分组：商人功能 / AI 配置；动作项也放在这里）
        self.panel_func = _Panel("功能")
        self.panel_func.setFixedWidth(150)
        self.panel_func.layout().setContentsMargins(8, 12, 8, 12)
        self.func_list = QListWidget()
        self.func_list.setObjectName("funcList")
        self.func_list.setWordWrap(True)
        for _kind, _val in FUNC_LAYOUT:
            if _kind == "group":
                it = QListWidgetItem(_val)
                it.setData(Qt.ItemDataRole.UserRole, None)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                f = it.font()
                f.setPointSizeF(8.0)
                f.setBold(True)
                it.setFont(f)
                it.setForeground(QColor(T.MUTED))
                it.setSizeHint(QSize(0, 26))
                self.func_list.addItem(it)
            elif _kind == "func":
                it = QListWidgetItem(FUNC_META[_val][0])
                it.setData(Qt.ItemDataRole.UserRole, _val)
                self.func_list.addItem(it)
                self._func_rows[_val] = self.func_list.count() - 1
            else:
                label, tip = ACTION_META[_val]
                it = QListWidgetItem(label)
                it.setData(Qt.ItemDataRole.UserRole, f"action:{_val}")
                it.setToolTip(tip)
                self.func_list.addItem(it)
        self.func_list.currentRowChanged.connect(self._on_func_changed)
        self.func_list.itemClicked.connect(self._on_func_item_clicked)
        self.panel_func.body.addWidget(self.func_list, 1)
        body.addWidget(self.panel_func)

        # ---- 中栏：搜索 + 对象列表（文件名 + 一句关系）
        self.panel_list = _Panel("列表")
        self.panel_list.setFixedWidth(236)
        self.panel_list.layout().setContentsMargins(10, 12, 10, 12)
        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("cfgSearch")
        self.ed_search.setPlaceholderText("搜索…")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self._on_search_changed)
        self.panel_list.body.addWidget(self.ed_search)
        self.list_w = QListWidget()
        self.list_w.setObjectName("modList")
        self.list_w.setWordWrap(True)
        self.list_w.currentRowChanged.connect(self._on_list_sel)
        self.panel_list.body.addWidget(self.list_w, 1)
        # 商人坐标：按 .map 文件分组的树（只在 kind == coord 时显示）
        self.coord_tree = QTreeWidget()
        self.coord_tree.setObjectName("coordTree")
        self.coord_tree.setHeaderHidden(True)
        self.coord_tree.setIndentation(10)
        self.coord_tree.setWordWrap(True)
        self.coord_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.coord_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.coord_tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._coord_delegate = _CoordTreeDelegate(self.coord_tree)
        self.coord_tree.setItemDelegate(self._coord_delegate)
        self.coord_tree.setVisible(False)
        self.coord_tree.itemSelectionChanged.connect(self._on_coord_tree_sel)
        self.coord_tree.itemClicked.connect(self._on_coord_tree_click)
        self.panel_list.body.addWidget(self.coord_tree, 1)
        self.lbl_list_count = QLabel("")
        self.lbl_list_count.setObjectName("hintText")
        self.panel_list.body.addWidget(self.lbl_list_count)
        list_btn_row = QHBoxLayout()
        list_btn_row.setSpacing(6)
        self.btn_list_new = Btn("新建商品分类…", "plain")
        self.btn_list_new.setFixedHeight(28)
        self.btn_list_new.setToolTip("新建一个空白配置文件（之后在右侧添加内容，保存后写盘）")
        self.btn_list_new.clicked.connect(self._new_list_item)
        list_btn_row.addWidget(self.btn_list_new)
        list_btn_row.addStretch(1)
        self.panel_list.body.addLayout(list_btn_row)
        self.btn_list_new.setVisible(False)
        body.addWidget(self.panel_list)

        # ---- 右栏：配置详情（标题 + 状态 + 还原 / 保存 同一行）
        self.panel_right = _Panel("配置详情")
        self.panel_right.layout().setContentsMargins(14, 12, 14, 12)
        self.panel_right.hint.setVisible(False)
        head = self.panel_right.head_lay
        head.setSpacing(8)
        self.lbl_title = QLabel("—")
        self.lbl_title.setStyleSheet(f"color:{T.ACCENT}; font-size:10pt; font-weight:600;")
        head.addWidget(self.lbl_title)
        head.addStretch(1)
        self.lbl_status = QLabel("○ 未选择")
        self.lbl_status.setObjectName("cfgState")
        head.addWidget(self.lbl_status)
        self.btn_reload = Btn("还原", "ghost")
        self.btn_reload.setFixedHeight(28)
        self.btn_reload.setToolTip("丢弃未保存修改，重新从磁盘读取当前项")
        self.btn_reload.clicked.connect(self._reload_selected)
        head.addWidget(self.btn_reload)
        self.btn_save = Btn("保存", "primary")
        self.btn_save.setFixedHeight(28)
        self.btn_save.setMinimumWidth(84)
        self.btn_save.clicked.connect(self._save)
        head.addWidget(self.btn_save)

        # 关系链（可滚动，链接可点击跳转；只占 1~2 行）
        self.chain_scroll = QScrollArea()
        self.chain_scroll.setObjectName("cfgScroll")
        self.chain_scroll.setWidgetResizable(True)
        self.chain_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chain_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chain_scroll.setMaximumHeight(86)
        self.chain_host = QWidget()
        self.chain_lay = QVBoxLayout(self.chain_host)
        self.chain_lay.setContentsMargins(0, 0, 4, 0)
        self.chain_lay.setSpacing(0)
        self.lbl_chain = QLabel("")
        self.lbl_chain.setWordWrap(True)
        self.lbl_chain.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_chain.setOpenExternalLinks(False)
        self.lbl_chain.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.lbl_chain.setStyleSheet(f"color:{T.TEXT_DIM}; font-size:9pt;")
        self.lbl_chain.linkActivated.connect(self._on_link)
        self.chain_lay.addWidget(self.lbl_chain)
        self.chain_scroll.setWidget(self.chain_host)
        self.panel_right.body.addWidget(self.chain_scroll)

        # ★ 8 个详情子页改为懒构建（首次真正显示某一页时才建）：
        #   原来初始化就把商品/商人/坐标/装备/掉落/AI/商店检测/清空库存全部建好，
        #   第一次点「模组配置」要卡 ~0.3s；现在先放空占位，下标照旧 0~8，点哪页建哪页。
        self._pages: dict[int, QWidget] = {}
        self._stubs: dict[int, QWidget] = {}
        self.stack = QStackedWidget()
        self._empty_page = self._build_empty()
        self.stack.addWidget(self._empty_page)       # 0
        for _i in range(1, 9):
            _stub = QWidget()
            self._stubs[_i] = _stub
            self.stack.addWidget(_stub)
        self._page_builders = {
            1: self._build_market,
            2: self._build_trader,
            3: self._build_coord,
            4: self._build_loadout,
            5: self._build_drop,
            6: self._build_aisettings,
            7: self._build_fix_page,
            8: self._build_clear_page,
        }
        self.panel_right.body.addWidget(self.stack, 1)
        body.addWidget(self.panel_right, 1)
        root.addLayout(body, 1)

        self._update_func_list()

    @property
    def lo_panel(self):
        self._ensure_page(4)
        return self._lo_panel_obj

    @property
    def drop_editor(self):
        self._ensure_page(5)
        return self._drop_editor_obj

    @property
    def ai_panel(self):
        self._ensure_page(6)
        return self._ai_panel_obj

    @property
    def fix_page(self):
        self._ensure_page(7)
        return self._fix_page_obj

    @property
    def clear_page(self):
        self._ensure_page(8)
        return self._clear_page_obj

    def _ensure_page(self, idx: int) -> QWidget | None:
        """按需构建详情子页（1~8）；占位控件在原下标位置换成真实页面。"""
        pg = self._pages.get(idx)
        if pg is not None:
            return pg
        builder = self._page_builders.get(idx)
        if builder is None:
            return None
        pg = builder()
        stub = self._stubs.pop(idx, None)
        if stub is not None:
            was_cur = self.stack.currentWidget() is stub
            self.stack.removeWidget(stub)
            stub.deleteLater()
            self.stack.insertWidget(idx, pg)
            if was_cur:
                self.stack.setCurrentIndex(idx)
        else:
            self.stack.insertWidget(idx, pg)
        self._pages[idx] = pg
        return pg

    def _show_page(self, idx: int) -> None:
        """切到详情子页（先确保该页已构建）。"""
        if idx:
            self._ensure_page(idx)
        self.stack.setCurrentIndex(idx)

    def _build_empty(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        self.lbl_empty = QLabel("在左侧列表里选择一个项目查看 / 编辑。")
        self.lbl_empty.setObjectName("hintText")
        self.lbl_empty.setWordWrap(True)
        v.addWidget(self.lbl_empty)
        v.addStretch(1)
        return w

    def _wrap_scroll(self, body: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setObjectName("cfgScroll")
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sc.setWidget(body)
        return sc

    # ------------------------------------------------------------ 商品编辑页
    def _build_market(self) -> QWidget:
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(8)

        v.addWidget(_section("基本信息"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.mk_name = QLineEdit()
        self.mk_icon = _icon_combo(exp_cfg.MARKET_ICON_SUGGESTIONS)
        self.mk_stock = QDoubleSpinBox()
        self.mk_stock.setRange(0.0, 100.0)
        self.mk_stock.setDecimals(1)
        self.mk_stock.setSingleStep(5.0)
        self.mk_stock.setSuffix(" %")
        self.mk_exchange = QCheckBox("兑换分类")
        grid.addWidget(_fl("显示名"), 0, 0)
        grid.addWidget(self.mk_name, 0, 1)
        grid.addWidget(_fl("图标"), 0, 2)
        grid.addWidget(self.mk_icon, 0, 3)
        grid.addWidget(_fl("初始库存%"), 1, 0)
        grid.addWidget(self.mk_stock, 1, 1)
        grid.addWidget(_fl("标记"), 1, 2)
        grid.addWidget(self.mk_exchange, 1, 3)
        grid.addWidget(_fl("颜色"), 2, 0)
        crow = QWidget()
        hl = QHBoxLayout(crow)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        self.mk_color = QLineEdit()
        self.mk_color.setPlaceholderText("RRGGBB / RRGGBBAA，如 FBFCFEFF")
        self.mk_color.setFixedWidth(180)
        self.mk_swatch = QLabel()
        self.mk_swatch.setFixedSize(28, 24)
        self.btn_color = Btn("选色…", "plain")
        self.btn_color.setFixedHeight(30)
        self.btn_color.clicked.connect(self._pick_color)
        hl.addWidget(self.mk_color)
        hl.addWidget(self.mk_swatch)
        hl.addWidget(self.btn_color)
        hl.addStretch(1)
        grid.addWidget(crow, 2, 1, 1, 3)
        v.addLayout(grid)

        head_bar = QHBoxLayout()
        head_bar.setSpacing(6)
        head_bar.addWidget(_section("商品列表"))
        self.lbl_mk_count = QLabel("")
        self.lbl_mk_count.setObjectName("hintText")
        head_bar.addWidget(self.lbl_mk_count)
        head_bar.addStretch(1)
        v.addLayout(head_bar)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.mk_search = QLineEdit()
        self.mk_search.setObjectName("cfgSearch")
        self.mk_search.setPlaceholderText("搜索类名…")
        self.mk_search.setClearButtonEnabled(True)
        self.mk_search.setFixedWidth(150)
        self.mk_search.textChanged.connect(self._on_mk_search)
        bar.addWidget(self.mk_search)
        bar.addStretch(1)
        self.btn_mk_add = Btn("添加", "plain")
        self.btn_mk_add.setFixedHeight(28)
        self.btn_mk_add.setToolTip("添加单件商品：填写类名、价格、库存、附件、变体等")
        self.btn_mk_add.clicked.connect(self._add_mk_item)
        self.btn_mk_types = Btn("从 types 导入…", "plain")
        self.btn_mk_types.setFixedHeight(28)
        self.btn_mk_types.setToolTip("选择 types.xml，批量勾选物品类名加入当前分类")
        self.btn_mk_types.clicked.connect(self._import_types_to_market)
        self.btn_mk_batch = Btn("批量调价…", "plain")
        self.btn_mk_batch.setFixedHeight(28)
        self.btn_mk_batch.clicked.connect(self._batch_mk_price)
        self.btn_mk_del = Btn("删除", "danger")
        self.btn_mk_del.setFixedHeight(28)
        self.btn_mk_del.setToolTip("删除选中商品（可按住 Ctrl / Shift 多选，保存后写盘）")
        self.btn_mk_del.clicked.connect(self._del_mk_items)
        for b in (self.btn_mk_add, self.btn_mk_types, self.btn_mk_batch, self.btn_mk_del):
            bar.addWidget(b)
        v.addLayout(bar)

        self.mk_table = QTableWidget(0, len(MK_COLUMNS))
        self.mk_table.setObjectName("typesTable")
        self.mk_table.setHorizontalHeaderLabels([c[0] for c in MK_COLUMNS])
        self.mk_table.verticalHeader().setVisible(False)
        self.mk_table.verticalHeader().setDefaultSectionSize(27)
        hh = self.mk_table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(64)
        for i, (_t, width) in enumerate(MK_COLUMNS):
            if i == 0:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                self.mk_table.setColumnWidth(i, width)
        self.mk_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.mk_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.mk_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mk_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.mk_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mk_table.setAlternatingRowColors(True)
        self.mk_table.setShowGrid(False)
        self.mk_table.setWordWrap(False)
        self.mk_table.setMinimumHeight(220)
        self.mk_table.cellDoubleClicked.connect(lambda r, _c: self._edit_mk_item(r))
        v.addWidget(self.mk_table, 1)

        for wd, sig in (
            (self.mk_name, self.mk_name.textChanged),
            (self.mk_icon, self.mk_icon.currentTextChanged),
            (self.mk_stock, self.mk_stock.valueChanged),
            (self.mk_exchange, self.mk_exchange.toggled),
            (self.mk_color, self.mk_color.textChanged),
        ):
            sig.connect(self._sync_market_fields)
        del wd
        return self._wrap_scroll(body)

    # ------------------------------------------------------------ 商人编辑页
    def _build_trader(self) -> QWidget:
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(8)

        v.addWidget(_section("基本信息"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.tr_name = QLineEdit()
        self.tr_icon = _icon_combo(exp_cfg.TRADER_ICON_SUGGESTIONS)
        self.tr_curr = QLineEdit()
        self.tr_curr.setPlaceholderText("多个用逗号分隔，如 expansionbanknotehryvnia")
        self.tr_dcv = QSpinBox()
        self.tr_dcv.setRange(0, 1_000_000_000)
        self.tr_dcn = QLineEdit()
        self.tr_dcn.setPlaceholderText("留空 = 不显示")
        self.tr_order = QCheckBox("按分类顺序排列")
        self.tr_minrep = QSpinBox()
        self.tr_minrep.setRange(0, 2147483647)
        self.tr_maxrep = QSpinBox()
        self.tr_maxrep.setRange(0, 2147483647)
        self.tr_faction = QLineEdit()
        self.tr_faction.setPlaceholderText("留空 = 无阵营要求")
        self.tr_quest = QSpinBox()
        self.tr_quest.setRange(-1, 2147483647)
        self.tr_quest.setSpecialValueText("无（-1）")
        grid.addWidget(_fl("显示名"), 0, 0)
        grid.addWidget(self.tr_name, 0, 1)
        grid.addWidget(_fl("图标"), 0, 2)
        grid.addWidget(self.tr_icon, 0, 3)
        grid.addWidget(_fl("货币"), 1, 0)
        grid.addWidget(self.tr_curr, 1, 1)
        grid.addWidget(_fl("显示货币值"), 1, 2)
        grid.addWidget(self.tr_dcv, 1, 3)
        grid.addWidget(_fl("显示货币名"), 2, 0)
        grid.addWidget(self.tr_dcn, 2, 1)
        grid.addWidget(_fl("分类排序"), 2, 2)
        grid.addWidget(self.tr_order, 2, 3)
        grid.addWidget(_fl("最低声望"), 3, 0)
        grid.addWidget(self.tr_minrep, 3, 1)
        grid.addWidget(_fl("最高声望"), 3, 2)
        grid.addWidget(self.tr_maxrep, 3, 3)
        grid.addWidget(_fl("需求阵营"), 4, 0)
        grid.addWidget(self.tr_faction, 4, 1)
        grid.addWidget(_fl("需求完成任务"), 4, 2)
        grid.addWidget(self.tr_quest, 4, 3)
        v.addLayout(grid)

        # 左：已挂载（可上移 / 下移 / 移除）　右：可选（勾选即挂载）
        v.addWidget(_section("经营分类"))
        cgrid = QGridLayout()
        cgrid.setHorizontalSpacing(10)
        cgrid.setVerticalSpacing(4)
        cgrid.setColumnStretch(0, 1)
        cgrid.setColumnStretch(1, 1)

        left_hd = QWidget()
        lh = QHBoxLayout(left_hd)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(6)
        lh.addWidget(_fl("已挂载（上 → 下）"))
        lh.addStretch(1)
        left_hd.setFixedHeight(28)
        cgrid.addWidget(left_hd, 0, 0)

        right_hd = QWidget()
        rh = QHBoxLayout(right_hd)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setSpacing(6)
        rh.addWidget(_fl("可选分类"))
        self.cat_filter = QLineEdit()
        self.cat_filter.setObjectName("cfgSearch")
        self.cat_filter.setPlaceholderText("过滤…")
        self.cat_filter.setClearButtonEnabled(True)
        self.cat_filter.setFixedHeight(26)
        self.cat_filter.textChanged.connect(lambda _t: self._apply_cat_filter())
        rh.addWidget(self.cat_filter, 1)
        right_hd.setFixedHeight(28)
        cgrid.addWidget(right_hd, 0, 1)

        self.cat_order = QListWidget()
        self.cat_order.setFixedHeight(170)
        cgrid.addWidget(self.cat_order, 1, 0)
        self.cat_avail = QListWidget()
        self.cat_avail.setFixedHeight(170)
        self.cat_avail.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cat_avail.itemChanged.connect(self._on_cat_toggled)
        cgrid.addWidget(self.cat_avail, 1, 1)

        orb = QHBoxLayout()
        orb.setContentsMargins(0, 0, 0, 0)
        orb.setSpacing(6)
        self.btn_cat_up = Btn("上移", "plain")
        self.btn_cat_up.setFixedHeight(28)
        self.btn_cat_up.clicked.connect(lambda: self._move_cat(-1))
        self.btn_cat_down = Btn("下移", "plain")
        self.btn_cat_down.setFixedHeight(28)
        self.btn_cat_down.clicked.connect(lambda: self._move_cat(1))
        self.btn_cat_rm = Btn("移除", "danger")
        self.btn_cat_rm.setFixedHeight(28)
        self.btn_cat_rm.clicked.connect(self._remove_cat)
        orb.addWidget(self.btn_cat_up)
        orb.addWidget(self.btn_cat_down)
        orb.addWidget(self.btn_cat_rm)
        orb.addStretch(1)
        cgrid.addLayout(orb, 2, 0)
        self.lbl_cat_count = QLabel("")
        self.lbl_cat_count.setObjectName("hintText")
        self.lbl_cat_count.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        cgrid.addWidget(self.lbl_cat_count, 2, 1)
        v.addLayout(cgrid)

        item_hdr = QHBoxLayout()
        item_hdr.setSpacing(6)
        item_hdr.addWidget(_section("固定商品（类名 → 数值）"))
        hi = QLabel("兑换商人用")
        hi.setObjectName("hintText")
        item_hdr.addWidget(hi)
        item_hdr.addStretch(1)
        self.btn_tr_add = Btn("添加", "plain")
        self.btn_tr_add.setFixedHeight(28)
        self.btn_tr_add.clicked.connect(self._add_tr_item)
        self.btn_tr_edit = Btn("编辑选中", "plain")
        self.btn_tr_edit.setFixedHeight(28)
        self.btn_tr_edit.clicked.connect(lambda: self._edit_tr_item())
        self.btn_tr_del = Btn("删除选中", "danger")
        self.btn_tr_del.setFixedHeight(28)
        self.btn_tr_del.clicked.connect(self._del_tr_item)
        item_hdr.addWidget(self.btn_tr_add)
        item_hdr.addWidget(self.btn_tr_edit)
        item_hdr.addWidget(self.btn_tr_del)
        v.addLayout(item_hdr)

        self.tr_items_tbl = QTableWidget(0, 2)
        self.tr_items_tbl.setObjectName("typesTable")
        self.tr_items_tbl.setHorizontalHeaderLabels(["物品类名", "数值"])
        self.tr_items_tbl.verticalHeader().setVisible(False)
        self.tr_items_tbl.verticalHeader().setDefaultSectionSize(26)
        hh = self.tr_items_tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tr_items_tbl.setColumnWidth(1, 100)
        self.tr_items_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tr_items_tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tr_items_tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tr_items_tbl.setAlternatingRowColors(True)
        self.tr_items_tbl.setFixedHeight(116)
        self.tr_items_tbl.cellDoubleClicked.connect(lambda r, _c: self._edit_tr_item(r))
        v.addWidget(self.tr_items_tbl)
        v.addStretch(1)

        for wd, sig in (
            (self.tr_name, self.tr_name.textChanged),
            (self.tr_icon, self.tr_icon.currentTextChanged),
            (self.tr_curr, self.tr_curr.textChanged),
            (self.tr_dcv, self.tr_dcv.valueChanged),
            (self.tr_dcn, self.tr_dcn.textChanged),
            (self.tr_order, self.tr_order.toggled),
            (self.tr_minrep, self.tr_minrep.valueChanged),
            (self.tr_maxrep, self.tr_maxrep.valueChanged),
            (self.tr_faction, self.tr_faction.textChanged),
            (self.tr_quest, self.tr_quest.valueChanged),
        ):
            sig.connect(self._sync_trader_fields)
        del wd
        return self._wrap_scroll(body)

    # ------------------------------------------------------------ 坐标编辑页
    def _dspin(self, lo: float, hi: float, decimals: int = 6, step: float = 0.1) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setDecimals(decimals)
        sp.setSingleStep(step)
        return sp

    def _build_coord(self) -> QWidget:
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(10)

        v.addWidget(_section("所属"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.co_trader_key = QLineEdit()
        self.co_trader_key.setReadOnly(True)
        self.co_loc = QLineEdit()
        self.co_loc.setReadOnly(True)
        self.co_obj = QLineEdit()
        self.co_obj.setReadOnly(True)
        self.co_clothes = QLineEdit()
        self.co_clothes.setPlaceholderText("服装类名，多个用逗号分隔（可留空）")
        self.co_clothes.setToolTip("AI 商人穿着的服装类名，多个用英文逗号分隔；也支持点号分隔，保存时统一为英文逗号。")
        grid.addWidget(_fl("所属商人"), 0, 0)
        grid.addWidget(self.co_trader_key, 0, 1)
        grid.addWidget(_fl("文件 · 行"), 0, 2)
        grid.addWidget(self.co_loc, 0, 3)
        grid.addWidget(_fl("对象类名"), 1, 0)
        grid.addWidget(self.co_obj, 1, 1, 1, 3)
        grid.addWidget(_fl("穿着服装"), 2, 0)
        grid.addWidget(self.co_clothes, 2, 1, 1, 3)
        v.addLayout(grid)

        v.addWidget(_section("坐标与朝向"))
        g2 = QGridLayout()
        g2.setHorizontalSpacing(10)
        g2.setVerticalSpacing(6)
        g2.setColumnStretch(1, 1)
        g2.setColumnStretch(3, 1)
        self.co_spins: dict[str, QDoubleSpinBox] = {}
        self.co_spins["x"] = self._dspin(-50000, 50000, 6, 0.5)
        self.co_spins["y"] = self._dspin(-50000, 50000, 6, 0.1)
        self.co_spins["z"] = self._dspin(-50000, 50000, 6, 0.5)
        self.co_spins["yaw"] = self._dspin(-360, 360, 6, 1.0)
        self.co_spins["pitch"] = self._dspin(-360, 360, 6, 1.0)
        self.co_spins["roll"] = self._dspin(-360, 360, 6, 1.0)
        g2.addWidget(_fl("X"), 0, 0)
        g2.addWidget(self.co_spins["x"], 0, 1)
        g2.addWidget(_fl("Y"), 0, 2)
        g2.addWidget(self.co_spins["y"], 0, 3)
        g2.addWidget(_fl("Z"), 1, 0)
        g2.addWidget(self.co_spins["z"], 1, 1)
        g2.addWidget(_fl("朝向 yaw"), 1, 2)
        g2.addWidget(self.co_spins["yaw"], 1, 3)
        g2.addWidget(_fl("俯仰 pitch"), 2, 0)
        g2.addWidget(self.co_spins["pitch"], 2, 1)
        g2.addWidget(_fl("翻滚 roll"), 2, 2)
        g2.addWidget(self.co_spins["roll"], 2, 3)
        v.addLayout(g2)
        for sp in self.co_spins.values():
            sp.valueChanged.connect(self._on_coord_edit)
        self.co_clothes.textChanged.connect(self._on_coord_edit)

        v.addStretch(1)
        return self._wrap_scroll(body)

    # ------------------------------------------------------------ AI 装备 / 掉落 / 数值页
    def _build_loadout(self) -> QWidget:
        self._lo_panel_obj = LoadoutPanel(self, log=self._log)
        self._lo_panel_obj.changed.connect(self._on_doc_changed)
        return self._wrap_scroll(self._lo_panel_obj)

    def _build_drop(self) -> QWidget:
        self._drop_editor_obj = DropEditor(self)
        self._drop_editor_obj.changed.connect(self._on_doc_changed)
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 6, 0)
        v.addWidget(self._drop_editor_obj, 1)
        return wrap

    def _build_aisettings(self) -> QWidget:
        self._ai_panel_obj = AiSettingsPanel(self)
        self._ai_panel_obj.changed.connect(self._on_doc_changed)
        return self._wrap_scroll(self._ai_panel_obj)

    def _build_fix_page(self) -> QWidget:
        self._fix_page_obj = ExpFixPage(self, log=self._log)
        self._fix_page_obj.prepare = self._prepare_action_write
        self._fix_page_obj.on_done = self._after_action_fix
        self._fix_page_obj.stateChanged.connect(self._on_action_state)
        return self._fix_page_obj

    def _build_clear_page(self) -> QWidget:
        self._clear_page_obj = ClearZonePage(self, log=self._log)
        self._clear_page_obj.prepare = self._prepare_action_write
        self._clear_page_obj.on_done = self._after_action_clear
        self._clear_page_obj.stateChanged.connect(self._on_action_state)
        return self._clear_page_obj

    def _on_doc_changed(self) -> None:
        if self._loading_detail:
            return
        self._refresh_chain()
        self._update_status()

    # ============================================================ 绑定与路径
    def bind(self, ws=None) -> None:  # noqa: ANN001
        wall = ws if ws is not None else getattr(self.win, "ws", None)
        if wall is None:
            return
        if self._is_dirty() and not self._confirm_leave():
            return
        self.ws = wall
        self._reload_world_keep()

    def _current_paths(self) -> tuple[Path | None, Path | None, Path | None, Path | None]:
        prof = getattr(self.ws, "profiles_dir", None)
        try:
            # ★ 用 active_mission_dir：CFG 读不到 template / 地图不存在时返回 None，
            #   不把 mpmissions 根当任务目录（否则会在根下读/写 expansion）
            mission = core.active_mission_dir(self.ws)
        except Exception:  # noqa: BLE001
            mission = None
        prof_p = Path(prof) if prof else None
        mis_p = Path(mission) if mission else None
        exp = exp_world.profile_exp_dir(prof_p)
        map_exp = exp_world.map_exp_dir(mis_p)
        return prof_p, mis_p, exp, map_exp

    def _reload_world_keep(self, want_key: str | None = None, force: bool = False) -> None:
        if want_key is None:
            want_key = self.sel_key
        prof, mission, exp_dir, map_exp = self._current_paths()
        self._prof_dir, self._mission_dir = prof, mission
        self._exp_dir, self._map_exp = exp_dir, map_exp
        prev_world = getattr(self, "world", None)
        try:
            self.world = exp_world.load_world(prof, mission)
        except Exception as exc:  # noqa: BLE001
            self.world = exp_world.World()
            self._log(f"读取 EXP 商店数据失败：{exc}", "warn")
        world_changed = force or (self.world is not prev_world)
        self._update_path_ui()
        self._update_func_list()
        self._fill_middle(want_key=want_key, force_load=world_changed)
        if self.action is not None:
            self._show_action(self.action)

    def _update_path_ui(self) -> None:
        exp = self._exp_dir
        if exp is None:
            self.box_profiles.set_path("（未设置当前模组配置）", "当前控制台没有模组配置目录", warn=True)
        elif exp.is_dir():
            self.box_profiles.set_path(
                _mid_elide(str(exp), 40),
                f"{exp}\n双击打开所在文件夹",
            )
        else:
            self.box_profiles.set_path(
                _mid_elide(str(exp), 34) + "（目录不存在）",
                f"{exp}",
                warn=True,
            )
        me = self._map_exp
        if self._mission_dir is None:
            self.box_map.set_path("（没有当前地图）", "当前 CFG 未指定地图", warn=True)
        elif me is not None and me.is_dir():
            self.box_map.set_path(
                _mid_elide(str(me), 40),
                f"{me}\n双击打开所在文件夹",
            )
        else:
            self.box_map.set_path(
                _mid_elide(str(me), 32) + "（未安装 Expansion）",
                f"{me}",
                warn=True,
            )
        self.refresh_snapshot_label()

    def _click_switch(self) -> None:
        """「切换至当前预设」：把当前绑定预设的备份替换到配置文件（手动切换）。"""
        try:
            self.win.switch_to_current_preset("modcfg")
        except Exception as exc:  # noqa: BLE001
            try:
                self.win.log(f"切换至当前预设失败：{exc}", "error")
            except Exception:  # noqa: BLE001
                pass
        self.refresh_snapshot_label()

    def refresh_snapshot_label(self) -> None:
        """顶部同一行：只显示当前绑定预设（改动统计等详情放悬停提示）；同步切换按钮状态。"""
        try:
            # 地图已绑定、模组配置漏登记时先补登记（绑定当时 ExpansionMod 目录可能还不存在）
            fn = getattr(self.win, "_repair_modcfg_binding", None)
            if callable(fn):
                fn()
        except Exception:  # noqa: BLE001
            pass
        try:
            store = getattr(self.win, "snap_store", None)
            exp = getattr(self, "_exp_dir", None)
            if store is None:
                self.lbl_snap.setText("● 当前绑定预设：—")
                self.lbl_snap.setToolTip("备份不可用")
                self.btn_switch.setEnabled(False)
                return
            active = store.modcfg_active(exp)
            bound = store.modcfg_bound_presets(exp)
            applied = store.modcfg_applied(exp)
            exp_ready = bool(exp is not None and exp.is_dir())
            # ★ 模组配置目录还没生成（如 ExpansionMod 首次启动服务端才建）时，模组配置侧
            #   没有任何备份清单，但地图侧已经绑定并激活了预设：当前绑定预设沿用地图配置的，
            #   避免同一绑定在模组配置页显示成「未绑定」。
            fallback = ""
            if not active and not exp_ready:
                try:
                    mn = core.map_template(self.win.ws) or ""
                    ms = getattr(self, "_mission_dir", None)
                    if mn:
                        m_act = store.active_preset(mn, ms)
                        if m_act and store.has_preset(mn, m_act, ms):
                            fallback = m_act
                except Exception:  # noqa: BLE001
                    fallback = ""
            shown = active or fallback
            self.lbl_snap.setText(
                f"● 当前绑定预设：{shown}" if shown else "● 当前绑定预设：未绑定")
            bound_show = bound or ([fallback] if fallback else [])
            tips = ["已绑定预设：" + ("、".join(bound_show) if bound_show else "无")]
            if exp_ready:
                tips.append(f"模组配置：{exp}")
                tips.append(f"备份目录：{Path(exp) / snapshots.BACKUP_DIR_NAME}")
                if active:
                    tips.append(f"磁盘配置当前对应预设：{applied or '（尚未切换，还是原版/当前文件）'}")
                    tips.append("点右侧「切换至当前预设」：把该预设的备份替换到配置文件（地图配置一起切换）")
                if store.modcfg_has_initial(exp):
                    d = store.diff_modcfg(exp)
                    tips.append(f"磁盘配置相对原版已修改 {d.get('count', 0)} 个文件：\n"
                                + snapshots.diff_text(d))
            else:
                tips.append("当前模组配置目录不存在" + (f"：{exp}" if exp is not None else ""))
                if fallback:
                    tips.append(
                        f"当前绑定预设「{fallback}」沿用地图配置的绑定（模组配置目录尚未生成）；"
                        "首次启动服务端 / 保存模组配置生成 ExpansionMod 目录后会自动补登记模组配置备份")
            if not bound and not fallback:
                tips.append("保存模组配置时会自动登记原版备份并绑定预设")
            self.lbl_snap.setToolTip("\n".join(tips))
            can = bool(active and exp_ready)
            self.btn_switch.setEnabled(can)
            if can:
                self.btn_switch.setToolTip(
                    f"把当前绑定预设「{active}」的备份替换到配置文件：\n"
                    f"备份位置：{Path(exp) / snapshots.BACKUP_DIR_NAME / active}\n"
                    "· 该预设改过的文件 → 用它的备份替换；\n"
                    "· 没改过的文件 → 复原为原版；\n"
                    "· 地图配置与模组配置一起切换（服务器运行中不可切换）。")
            elif fallback:
                self.btn_switch.setToolTip(
                    f"模组配置目录尚未生成（{exp if exp is not None else '未设置'}）：还没有可切换的模组配置备份；\n"
                    "首次启动服务端 / 保存模组配置生成 ExpansionMod 目录后会自动补登记。")
            else:
                self.btn_switch.setToolTip(
                    "当前没有绑定预设（先在「模组管理」挂载预设 / 「更换地图」绑定预设）")
        except Exception as exc:  # noqa: BLE001
            self.lbl_snap.setText("● 当前绑定预设：—")
            self.lbl_snap.setToolTip(f"备份信息读取失败：{exc}")
            self.btn_switch.setEnabled(False)

    def _open_profiles_dir(self) -> None:
        target = None
        if self._exp_dir is not None and self._exp_dir.is_dir():
            target = self._exp_dir
        elif self._prof_dir is not None and self._prof_dir.is_dir():
            target = self._prof_dir
        if target is None:
            self._log("当前模组配置目录不存在，无法打开", "warn")
            return
        open_in_explorer(target)

    def _open_map_dir(self) -> None:
        target = None
        if self._map_exp is not None and self._map_exp.is_dir():
            target = self._map_exp
        elif self._mission_dir is not None and self._mission_dir.is_dir():
            target = self._mission_dir
        if target is None:
            self._log("当前地图目录不存在，无法打开", "warn")
            return
        open_in_explorer(target)

    def _manual_refresh(self) -> None:
        if self._is_dirty() and not self._confirm_discard():
            return
        self._reload_world_keep(want_key=self.sel_key, force=True)

    def _after_external_fix(self) -> None:
        self._reload_world_keep(want_key=self.sel_key, force=True)

    # ============================================================ 工作区动作页（商店检测 / 清空库存）
    def _prepare_action_write(self) -> bool:
        """动作页真正写盘前：当前编辑有未保存修改时先让用户处理；并检查预设绑定（回档点）。"""
        if self._is_dirty():
            return self._confirm_leave()
        if not snapshots.request_write_permission("执行模组配置写盘动作"):
            return False
        return True

    def _after_action_fix(self) -> None:
        self._reload_world_keep(want_key=self.sel_key, force=True)

    def _after_action_clear(self) -> None:
        self._reload_world_keep(want_key=self.sel_key, force=True)

    def _on_action_state(self) -> None:
        if self.action is not None:
            self._update_status()

    def _select_action_row(self, act: str) -> None:
        target = f"action:{act}"
        for i in range(self.func_list.count()):
            it = self.func_list.item(i)
            if it is not None and it.data(Qt.ItemDataRole.UserRole) == target:
                self.func_list.blockSignals(True)
                try:
                    self.func_list.setCurrentRow(i)
                finally:
                    self.func_list.blockSignals(False)
                return

    def _action_chain(self, act: str) -> str:
        if act == "fix":
            exp = self._exp_dir
            if exp is None or not exp.is_dir():
                return "→ " + _warn(f"配置目录不存在：{exp or '（未设置）'}")
            return f"→ <b>配置目录</b>：{_muted(str(exp))}"
        me = self._map_exp
        folder = (me / "traderzones") if me is not None else None
        if folder is None or not folder.is_dir():
            return "→ " + _warn(f"traderzones 目录不存在：{folder or '（没有当前地图）'}")
        try:
            n = sum(1 for p in folder.glob("*.json")
                    if p.is_file() and ".bak" not in p.name.lower())
        except OSError:
            n = 0
        return f"→ <b>库存目录</b>：{_muted(str(folder))}（{n} 个安全区文件）"

    def _show_action(self, act: str) -> None:
        """切换到动作工作区（不自动执行，等用户在工作区点开始按钮）。"""
        if act not in ("fix", "clearzone"):
            return
        self.action = act
        self.panel_list.setVisible(False)
        self.btn_save.setVisible(False)
        self.btn_reload.setVisible(False)
        data_dir = getattr(self.win, "data_dir", None)
        backup_dir = (Path(data_dir) / "exp_backups") if data_dir is not None else None
        if act == "fix":
            self._ensure_page(7)
            self.fix_page.set_target(self._exp_dir, backup_dir)
            idx = 7
            title = ACTION_META["fix"][0]
            target = self._exp_dir
        else:
            self._ensure_page(8)
            self.clear_page.set_target(self._map_exp, backup_dir)
            idx = 8
            title = ACTION_META["clearzone"][0]
            target = (self._map_exp / "traderzones") if self._map_exp is not None else None
        self.lbl_title.setText(title)
        self.lbl_title.setToolTip(str(target or ""))
        self.lbl_chain.setText(self._action_chain(act))
        self._show_page(idx)
        self._select_action_row(act)
        self._update_status()

    def _leave_action_mode(self) -> None:
        self.action = None
        self.panel_list.setVisible(True)
        self.btn_save.setVisible(True)
        self.btn_reload.setVisible(True)

    def _restore_detail_view(self) -> None:
        """从动作页回到当前功能的详情页（保留内存里未保存的编辑）。"""
        if self.kind == "coord" and self.point is not None:
            self._show_page(3)
            self.lbl_title.setText(self.point.trader_key or "（未指定商人）")
            self.lbl_title.setToolTip(str(self.point.path))
            self.lbl_chain.setText(self._chain_coord(self.point))
        elif self.doc is not None:
            idx = {"market": 1, "trader": 2, "loadout": 4, "drop": 5, "aisettings": 6}.get(self.kind, 0)
            self._show_page(idx)
            self.lbl_title.setText(self.doc.name)
            self.lbl_title.setToolTip(str(self.doc.path))
            self._refresh_chain()
        else:
            self._show_page(0)
            self.lbl_title.setText("—")
            self.lbl_title.setToolTip("")
            self.lbl_chain.setText("")
            self.lbl_empty.setText("在列表里选择一个项目查看 / 编辑。")
            self.lbl_empty.setStyleSheet("")

    def _log(self, text: str, level: str = "info") -> None:
        try:
            self.win.log(text, level)
        except Exception:  # noqa: BLE001
            pass

    # ============================================================ 左栏功能 / 中栏列表
    def _update_func_list(self) -> None:
        w = self.world
        tips = {
            "market": f"商品配置：Market/*.json · {len(w.markets)} 个分类",
            "trader": f"商人配置：Traders/*.json · {len(w.traders)} 个商人",
            "coord": f"商人坐标：traders/*.map · {len(w.points)} 个坐标",
            "loadout": f"装备配置：Loadouts/*.json · {len(w.loadouts)} 个配置",
            "drop": f"掉落配置：AI/LootDrops/*.json · {len(w.drops)} 个配置",
            "aisettings": "AI 数值：Settings/AISettings.json",
        }
        self.func_list.blockSignals(True)
        try:
            for key, row in self._func_rows.items():
                it = self.func_list.item(row)
                if it is None:
                    continue
                it.setText(FUNC_META[key][0])
                it.setToolTip(tips.get(key, FUNC_META[key][0]))
            if self.action is not None:
                self._select_action_row(self.action)
            else:
                self._select_func_row(self.kind)
        finally:
            self.func_list.blockSignals(False)

    def _func_key(self, row: int) -> str | None:
        it = self.func_list.item(row)
        if it is None:
            return None
        val = it.data(Qt.ItemDataRole.UserRole)
        return str(val) if val is not None else None

    def _on_func_changed(self, row: int) -> None:
        key = self._func_key(row)
        if key is None or key not in FUNCS:
            return
        if self.action is not None:
            if key == self.kind:
                # 从动作工作区回到原功能详情：保留未保存的编辑
                self._leave_action_mode()
                self._sync_list_row(self.sel_key)
                self._restore_detail_view()
                self._update_status()
                return
            if not self._confirm_leave():
                self._select_action_row(self.action)
                return
            self._leave_action_mode()
        elif key == self.kind:
            return
        else:
            if not self._confirm_leave():
                self._select_func_row(self.kind)
                return
        self.kind = key
        self.sel_key = None
        self._clear_detail()
        self.ed_search.blockSignals(True)
        self.ed_search.clear()
        self.ed_search.blockSignals(False)
        self._fill_middle(want_key=None, force_load=True)

    def _on_func_item_clicked(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(key, str) and key.startswith("action:"):
            act = key.split(":", 1)[1]
            if act in ("fix", "clearzone"):
                self._show_action(act)

    def _select_func_row(self, kind: str) -> None:
        row = self._func_rows.get(kind)
        if row is None:
            return
        self.func_list.blockSignals(True)
        try:
            self.func_list.setCurrentRow(row)
        finally:
            self.func_list.blockSignals(False)

    def _on_search_changed(self, _text: str) -> None:
        self._fill_middle(want_key=self.sel_key, force_load=False)

    def _coord_groups(self) -> list[tuple[Path, list[exp_world.MapPoint]]]:
        """按 .map 文件分组（保持文件名顺序，组内按行号）。"""
        w = self.world
        by_path: dict[Path, list[exp_world.MapPoint]] = {}
        for p in w.points:
            by_path.setdefault(p.path, []).append(p)
        groups: list[tuple[Path, list[exp_world.MapPoint]]] = []
        for path in dict.fromkeys(list(w.map_files) + list(by_path.keys())):
            pts = sorted(by_path.get(path, []), key=lambda p: p.line_index)
            if pts:
                groups.append((path, pts))
        return groups

    def _point_place(self, p: exp_world.MapPoint) -> str:
        """坐标所在位置：落在安全区里显示安全区名，否则显示 .map 文件名。"""
        z = self.world.zone_of_point(p)
        return z[0].display_name if z is not None else p.path.name

    def _entries_for(self, kind: str) -> list[tuple[str, str, str, str]]:
        """返回 [(key, 第一行, 第二行, 悬停提示)]；主显示一律用文件名，不翻译。"""
        w = self.world
        out: list[tuple[str, str, str, str]] = []
        if kind == "market":
            for info in sorted(w.markets.values(), key=lambda m: m.stem.lower()):
                trs = sorted(w.traders_of_market(info.stem), key=str.lower)
                badge = ("挂 " + "、".join(trs)) if trs else "未挂载"
                line1 = info.stem
                line2 = f"{info.item_count} 件 · {badge}"
                out.append((info.stem, line1, line2, f"{info.path}\n{line2}"))
        elif kind == "trader":
            for info in sorted(w.traders.values(), key=lambda t: t.stem.lower()):
                pts = w.points_of_trader(info.stem)
                loc = f"{len(pts)} 坐标" if pts else "没有配置位置"
                line1 = info.stem
                line2 = f"{len(info.categories)} 分类 · {loc}"
                out.append((info.stem, line1, line2, f"{info.path}\n{line2}"))
        elif kind == "loadout":
            for info in sorted(w.loadouts.values(), key=lambda x: x.stem.lower()):
                line2 = f"读取失败：{info.error}" if info.error else f"{info.slot_count} 部位 · {info.item_count} 件"
                out.append((info.stem, info.stem, line2, f"{info.path}\n{line2}"))
        elif kind == "drop":
            for info in sorted(w.drops.values(), key=lambda x: x.stem.lower()):
                base = exp_ai.loadout_stem_for(info.stem)
                rel = "有对应装备" if base and base in w.loadouts else "未匹配装备"
                line2 = f"读取失败：{info.error}" if info.error else f"{info.count} 件 · {rel}"
                out.append((info.stem, info.stem, line2, f"{info.path}\n{line2}"))
        elif kind == "aisettings":
            path = exp_ai.settings_path(self._exp_dir)
            if path is not None and path.is_file():
                try:
                    doc = exp_ai.load_any_doc(path)
                    n = len(exp_ai.settings_fields(doc.data))
                    line2 = f"{n} 项设置"
                    out.append((doc.name, path.name, line2, f"{path}\n{line2}"))
                except Exception as exc:  # noqa: BLE001
                    out.append(("AISettings", path.name, f"读取失败：{exc}", str(path)))
        return out

    def _fill_middle(self, want_key: str | None = None, force_load: bool = True) -> None:
        flt = self.ed_search.text().strip().lower()
        title, hint = FUNC_META[self.kind]
        self.panel_list.title.setText(title)
        self.panel_list.hint.setText(hint)
        self.btn_list_new.setVisible(self.kind in NEW_BTN_TEXT)
        if self.kind in NEW_BTN_TEXT:
            self.btn_list_new.setText(NEW_BTN_TEXT[self.kind])
        self.list_w.setVisible(self.kind != "coord")
        self.coord_tree.setVisible(self.kind == "coord")
        if self.kind == "coord":
            self._fill_coord_tree(want_key, force_load)
            return
        entries = self._entries_for(self.kind)
        self.list_w.blockSignals(True)
        self.list_w.clear()
        sel_row = -1
        shown = 0
        for key, line1, line2, tip in entries:
            if flt and flt not in f"{line1} {line2} {key}".lower():
                continue
            it = QListWidgetItem(f"{line1}\n{line2}")
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setToolTip(tip)
            self.list_w.addItem(it)
            if key == want_key:
                sel_row = shown
            shown += 1
        if sel_row < 0 and shown > 0:
            sel_row = 0
        self._loading_list = True
        try:
            self.list_w.setCurrentRow(sel_row)
        finally:
            self._loading_list = False
        self.list_w.blockSignals(False)

        if flt:
            self.lbl_list_count.setText(f"共 {len(entries)} 项 · 匹配 {shown} 项")
        else:
            self.lbl_list_count.setText(f"共 {len(entries)} 项")

        if sel_row >= 0:
            it = self.list_w.item(sel_row)
            key = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
            self._load_selected(key, force=force_load)
        else:
            self.sel_key = None
            self._clear_detail()
            if entries:
                self._show_empty("没有符合搜索条件的项目，或当前地图 / 模组配置下暂无此类数据。")
            else:
                self._show_empty(self._empty_text_for_kind())

    def _fill_coord_tree(self, want_key: str | None, force_load: bool) -> None:
        """坐标列表：按 .map 文件分组（组 = 文件 + 商人数量，子项 = 商人坐标）。"""
        flt = self.ed_search.text().strip().lower()
        groups = self._coord_groups()
        total = len(self.world.points)
        tree = self.coord_tree
        target: QTreeWidgetItem | None = None
        shown = 0
        self._loading_list = True
        tree.blockSignals(True)
        try:
            tree.clear()
            first: QTreeWidgetItem | None = None
            for path, pts in groups:
                z = self.world.zone_of_point(pts[0])
                zname = z[0].display_name if z is not None else ""
                group_hit = bool(flt) and flt in f"{path.name} {zname}".lower()
                head = QTreeWidgetItem()
                head.setData(0, Qt.ItemDataRole.UserRole, None)
                head.setFlags(Qt.ItemFlag.ItemIsEnabled)
                head.setToolTip(0, f"{path}\n{zname}")
                specs: list[tuple[QTreeWidgetItem, str, str]] = []
                for p in pts:
                    label = p.trader_key or "（未指定商人）"
                    hay = (f"{label} {p.path.name} 第 {p.line_index + 1} 行 "
                           f"{p.obj_class} {self._point_place(p)}").lower()
                    if flt and not group_hit and flt not in hay:
                        continue
                    line2 = f"第 {p.line_index + 1} 行"
                    it = QTreeWidgetItem(head)
                    it.setText(0, f"{label}\n{line2}")
                    it.setData(0, Qt.ItemDataRole.UserRole, p.key)
                    it.setToolTip(0, f"{p.path}\n第 {p.line_index + 1} 行\n{p.raw_line}")
                    it.setSizeHint(0, QSize(120, 42))
                    specs.append((it, label, line2))
                    shown += 1
                    if p.key == want_key:
                        target = it
                    if first is None:
                        first = it
                if not specs:
                    continue
                cnt = len(specs)
                line2 = f"{zname} · {cnt} 个商人" if zname else f"{cnt} 个商人"
                head.setText(0, f"{path.name}\n{line2}")
                head.setSizeHint(0, QSize(120, 46))
                tree.addTopLevelItem(head)
                head.setExpanded(True)
            if target is None:
                target = first
            if target is not None:
                if target.parent() is not None:
                    target.parent().setExpanded(True)
                tree.setCurrentItem(target)
                tree.scrollToItem(target)
        finally:
            tree.blockSignals(False)
            self._loading_list = False

        if flt:
            self.lbl_list_count.setText(f"共 {total} 个坐标 · 匹配 {shown} 项")
        else:
            self.lbl_list_count.setText(f"共 {total} 个坐标 · {len(groups)} 个文件")

        if target is not None:
            key = target.data(0, Qt.ItemDataRole.UserRole)
            self._load_selected(str(key), force=force_load)
        else:
            self.sel_key = None
            self._clear_detail()
            if total:
                self._show_empty("没有符合搜索条件的坐标。")
            else:
                self._show_empty(self._empty_text_for_kind())

    def _coord_item(self, key: str | None) -> QTreeWidgetItem | None:
        if key is None:
            return None
        tree = self.coord_tree
        for i in range(tree.topLevelItemCount()):
            head = tree.topLevelItem(i)
            for j in range(head.childCount()):
                ch = head.child(j)
                if ch.data(0, Qt.ItemDataRole.UserRole) == key:
                    return ch
        return None

    def _on_coord_tree_sel(self) -> None:
        if self._loading_list:
            return
        items = self.coord_tree.selectedItems()
        if not items:
            return
        key = items[0].data(0, Qt.ItemDataRole.UserRole)
        if not key:
            return
        key = str(key)
        if key == self.sel_key and self._detail_loaded():
            return
        if not self._confirm_leave():
            self._sync_list_row(self.sel_key)
            return
        self._load_selected(key, force=True)

    def _on_coord_tree_click(self, item: QTreeWidgetItem | None, _col: int = 0) -> None:
        if item is None:
            return
        if item.data(0, Qt.ItemDataRole.UserRole) is None and item.childCount():
            item.setExpanded(not item.isExpanded())

    def _empty_text_for_kind(self) -> str:
        if self.kind in ("market", "trader", "loadout", "drop", "aisettings"):
            exp = self._exp_dir
            if exp is None or not exp.is_dir():
                return f"当前模组配置目录不存在：{exp or '（未设置）'}"
            if self.kind == "aisettings":
                return f"没有找到 AI 数值文件：{exp_ai.settings_path(exp)}"
            folder = {"market": "Market", "trader": "Traders",
                      "loadout": "Loadouts", "drop": "AI/LootDrops"}[self.kind]
            sub = {"market": "商品分类", "trader": "商人配置",
                   "loadout": "装备配置", "drop": "掉落配置"}[self.kind]
            tail = "\n点下方按钮新建一个" if self.kind in NEW_BTN_TEXT else ""
            return f"没有找到{sub}：{exp / folder}{tail}"
        me = self._map_exp
        if me is None or not me.is_dir():
            return f"当前地图没有 expansion 目录：{me or '（没有当前地图）'}"
        return f"没有找到坐标文件：{me / 'traders'}"

    def _find_middle_row(self, key: str | None) -> int:
        if key is None:
            return -1
        for i in range(self.list_w.count()):
            it = self.list_w.item(i)
            if it is not None and it.data(Qt.ItemDataRole.UserRole) == key:
                return i
        return -1

    def _sync_list_row(self, key: str | None) -> None:
        if self.kind == "coord":
            item = self._coord_item(key)
            tree = self.coord_tree
            self._loading_list = True
            try:
                tree.blockSignals(True)
                if item is None:
                    tree.setCurrentItem(None)
                    tree.clearSelection()
                else:
                    if item.parent() is not None:
                        item.parent().setExpanded(True)
                    tree.setCurrentItem(item)
                    tree.scrollToItem(item)
            finally:
                tree.blockSignals(False)
                self._loading_list = False
            return
        row = self._find_middle_row(key)
        if row == self.list_w.currentRow():
            return
        self._loading_list = True
        try:
            self.list_w.blockSignals(True)
            self.list_w.setCurrentRow(row)
        finally:
            self.list_w.blockSignals(False)
            self._loading_list = False

    def _on_list_sel(self, row: int) -> None:
        if self._loading_list or row < 0:
            return
        it = self.list_w.item(row)
        if it is None:
            return
        key = str(it.data(Qt.ItemDataRole.UserRole) or "")
        if not key:
            return
        if key == self.sel_key and self._detail_loaded():
            return
        if not self._confirm_leave():
            self._sync_list_row(self.sel_key)
            return
        self._load_selected(key, force=True)

    # ============================================================ 详情加载
    def _detail_loaded(self) -> bool:
        if self.sel_key is None:
            return False
        if self.kind == "coord":
            return self.point is not None and self.point.key == self.sel_key
        if self.kind in ("market", "trader", "loadout", "drop", "aisettings"):
            return self.doc is not None and self.doc.name == self.sel_key
        return False

    def _load_selected(self, key: str | None, force: bool = False) -> None:
        if key is None:
            self._clear_detail()
            return
        if not force and key == self.sel_key and self._detail_loaded():
            self._sync_list_row(key)
            return
        self.sel_key = key
        self._sync_list_row(key)
        if self.kind == "market":
            self._load_doc(key, exp_cfg.MARKET)
        elif self.kind == "trader":
            self._load_doc(key, exp_cfg.TRADER)
        elif self.kind == "coord":
            self._load_coord(key)
        elif self.kind in ("loadout", "drop", "aisettings"):
            self._load_ai_doc(key)
        self._update_status()

    def _load_doc(self, key: str, kind: str) -> None:
        info = self.world.markets.get(key) if kind == exp_cfg.MARKET else self.world.traders.get(key)
        path = info.path if info is not None else None
        if path is None or not path.is_file():
            self._show_error(f"找不到配置文件：{key}.json")
            return
        try:
            doc = exp_cfg.load_doc(path, kind)
        except Exception as exc:  # noqa: BLE001
            self._show_error(f"读取 {path.name} 失败：{exc}")
            return
        self._loading = True
        try:
            self.doc = doc
            self.point = None
            self._just_saved = False
            if kind == exp_cfg.MARKET:
                self._ensure_page(1)
                self._populate_market(doc)
                self._show_page(1)
                self.lbl_chain.setText(self._chain_market(doc))
            else:
                self._ensure_page(2)
                self._populate_trader(doc)
                self._show_page(2)
                self.lbl_chain.setText(self._chain_trader(doc))
            self.lbl_title.setText(doc.name)
            self.lbl_title.setToolTip(str(path))
            self.lbl_empty.setStyleSheet("")
        finally:
            self._loading = False

    def _load_coord(self, key: str) -> None:
        p = next((x for x in self.world.points if x.key == key), None)
        if p is None:
            self._show_error(f"找不到坐标点：{key}（文件可能已变化，请重新加载）")
            return
        self._loading = True
        try:
            self.doc = None
            self.point = p
            self._just_saved = False
            self._ensure_page(3)
            self._populate_coord(p)
            self._show_page(3)
            self.lbl_title.setText(p.trader_key or "（未指定商人）")
            self.lbl_title.setToolTip(str(p.path))
            self.lbl_chain.setText(self._chain_coord(p))
            self.lbl_empty.setStyleSheet("")
        finally:
            self._loading = False

    def _load_ai_doc(self, key: str) -> None:
        if self.kind == "loadout":
            info = self.world.loadouts.get(key)
            path = info.path if info is not None else None
        elif self.kind == "drop":
            info = self.world.drops.get(key)
            path = info.path if info is not None else None
        else:
            path = exp_ai.settings_path(self._exp_dir)
        if path is None or not Path(path).is_file():
            self._show_error(f"找不到配置文件：{path or key}")
            return
        try:
            doc = exp_ai.load_any_doc(path)
        except Exception as exc:  # noqa: BLE001
            self._show_error(f"读取 {Path(path).name} 失败：{exc}")
            return
        if self.kind == "loadout" and not isinstance(doc.data, dict):
            self._show_error(f"{Path(path).name} 顶层不是对象（{...}）")
            return
        if self.kind == "drop" and not isinstance(doc.data, list):
            self._show_error(f"{Path(path).name} 顶层不是数组（[...]）")
            return
        if self.kind == "aisettings" and not isinstance(doc.data, dict):
            self._show_error(f"{Path(path).name} 顶层不是对象（{...}）")
            return
        self._loading = True
        self._loading_detail = True
        try:
            self.doc = doc
            self.point = None
            self._just_saved = False
            if self.kind == "loadout":
                self._ensure_page(4)
                self.lo_panel.set_doc(doc)
                self._show_page(4)
            elif self.kind == "drop":
                self._ensure_page(5)
                self.drop_editor.set_doc(doc)
                self._show_page(5)
            else:
                self._ensure_page(6)
                self.ai_panel.set_doc(doc)
                self._show_page(6)
            self.lbl_title.setText(doc.name)
            self.lbl_title.setToolTip(str(path))
            self.lbl_chain.setText(self._chain_for_doc(doc))
            self.lbl_empty.setStyleSheet("")
        finally:
            self._loading = False
            self._loading_detail = False

    def _show_error(self, text: str) -> None:
        self.lbl_title.setText("—")
        self.lbl_title.setToolTip("")
        self.lbl_chain.setText("")
        self.lbl_empty.setText(text)
        self.lbl_empty.setStyleSheet(f"color:{T.DANGER};")
        self._show_page(0)

    def _show_empty(self, text: str) -> None:
        self.lbl_empty.setText(text)
        self.lbl_empty.setStyleSheet("")
        if self.stack.currentIndex() != 0:
            self._show_page(0)

    def _clear_detail(self) -> None:
        self.doc = None
        self.point = None
        for _idx, _attr in ((4, "_lo_panel_obj"), (5, "_drop_editor_obj"), (6, "_ai_panel_obj")):
            if _idx in self._pages:
                _w = getattr(self, _attr, None)
                if _w is not None:
                    _w.set_doc(None)
        self.lbl_title.setText("—")
        self.lbl_title.setToolTip("")
        self.lbl_chain.setText("")
        self.lbl_empty.setText("在列表里选择一个项目查看 / 编辑。")
        self.lbl_empty.setStyleSheet("")
        self._show_page(0)
        self._update_status()

    # ============================================================ 关系链
    def _refresh_chain(self) -> None:
        if self.doc is not None and self.kind in ("market", "trader", "loadout", "drop", "aisettings"):
            self.lbl_chain.setText(self._chain_for_doc(self.doc))
        elif self.kind == "coord" and self.point is not None:
            self.lbl_chain.setText(self._chain_coord(self.point))

    def _chain_for_doc(self, doc) -> str:  # noqa: ANN001
        if self.kind == "market":
            return self._chain_market(doc)
        if self.kind == "trader":
            return self._chain_trader(doc)
        if self.kind == "loadout":
            return self._chain_loadout(doc)
        if self.kind == "drop":
            return self._chain_drop(doc)
        if self.kind == "aisettings":
            return self._chain_aisettings(doc)
        return ""

    def _chain_market(self, doc: exp_cfg.Doc) -> str:
        trs = sorted(self.world.traders_of_market(doc.name), key=str.lower)
        if not trs:
            return "→ " + _warn("未挂载")
        return f"→ <b>挂载商人</b>（{len(trs)}）：" + "、".join(_lnk(t, "trader", t) for t in trs)

    def _chain_trader(self, doc: exp_cfg.Doc) -> str:
        w = self.world
        cats = [str(x) for x in (doc.data.get("Categories") or [])]
        cat_parts: list[str] = []
        for c in cats:
            if c in w.markets:
                cat_parts.append(_lnk(c, "market", c))
            else:
                cat_parts.append(f'<span style="color:{T.WARN}">{_html.escape(c)}（缺失）</span>')
        lines = [f"→ <b>经营分类</b>（{len(cats)}）：" + ("、".join(cat_parts) if cat_parts else "无")]
        pts = sorted(w.points_of_trader(doc.name), key=lambda p: (p.path.name.lower(), p.line_index))
        if pts:
            places = [self._point_place(p) for p in pts]
            cnt = Counter(places)
            plinks: list[str] = []
            for p, place in zip(pts, places):
                label = place if cnt[place] == 1 else f"{place}·{p.line_index + 1}行"
                plinks.append(_lnk(label, "coord", p.key))
            lines.append(f"→ <b>坐标</b>（{len(pts)}）：" + "、".join(plinks))
        else:
            lines.append("→ " + _warn("没有配置位置"))
        return "<br>".join(lines)

    def _chain_loadout(self, doc: exp_ai.AiDoc) -> str:
        lines: list[str] = []
        if isinstance(doc.data, dict):
            parts: list[str] = []
            for slot in exp_ai.ordered_slots(doc.data):
                if exp_ai.items_of(doc.data, slot):
                    parts.append(_lnk(exp_ai.slot_label(slot), "ai_slot", slot))
            if parts:
                lines.append(f"→ <b>部位</b>（{len(parts)}）：" + "、".join(parts))
            else:
                lines.append("→ " + _muted("暂无装备"))
        drop = exp_ai.drop_stem_for(doc.name)
        if drop in self.world.drops:
            lines.append(f"→ <b>掉落</b>：{_lnk(drop, 'drop', drop)}")
        else:
            lines.append("→ " + _muted("未配掉落"))
        return "<br>".join(lines)

    def _chain_drop(self, doc: exp_ai.AiDoc) -> str:
        base = exp_ai.loadout_stem_for(doc.name)
        if base and base in self.world.loadouts:
            return f"→ <b>对应装备</b>：{_lnk(base, 'loadout', base)}"
        return "→ " + _warn("未匹配到装备配置")

    def _chain_aisettings(self, doc: exp_ai.AiDoc) -> str:
        n = len(exp_ai.settings_fields(doc.data))
        return "→ " + _muted(f"AI 行为与数值 · {n} 项设置")

    def _chain_coord(self, p: exp_world.MapPoint) -> str:
        key = p.trader_key
        if key and key in self.world.traders:
            return f"→ <b>所属商人</b>：{_lnk(key, 'trader', key)}"
        if key:
            return "→ " + _warn(f"所属商人 {key}（Traders 里没有对应配置）")
        return "→ " + _warn("未指定所属商人")

    def _on_link(self, href: str) -> None:
        if not href or ":" not in href:
            return
        scheme, rest = href.split(":", 1)
        key = unquote(rest)
        if scheme == "ai_slot":
            if self.kind == "loadout":
                self.lo_panel.focus_slot(key)
            return
        if scheme not in FUNCS:
            return
        self._jump_to(scheme, key)

    def _jump_to(self, func: str, key: str) -> None:
        if func not in FUNCS:
            return
        if self.action is not None:
            if func == self.kind and key == self.sel_key:
                self._leave_action_mode()
                self._sync_list_row(self.sel_key)
                self._restore_detail_view()
                self._update_status()
                return
            if not self._confirm_leave():
                return
            self._leave_action_mode()
        if func == self.kind and key == self.sel_key:
            return
        if not self._confirm_leave():
            return
        if func != self.kind:
            self.kind = func
            self.sel_key = None
            self._clear_detail()
            self._select_func_row(func)
            self.ed_search.blockSignals(True)
            self.ed_search.clear()
            self.ed_search.blockSignals(False)
            self._fill_middle(want_key=key, force_load=True)
        else:
            if self.kind == "coord":
                if self._coord_item(key) is None:
                    self.ed_search.blockSignals(True)
                    self.ed_search.clear()
                    self.ed_search.blockSignals(False)
                    self._fill_middle(want_key=key, force_load=True)
                else:
                    self._sync_list_row(key)
                    self._load_selected(key, force=True)
                return
            row = self._find_middle_row(key)
            if row < 0:
                self.ed_search.blockSignals(True)
                self.ed_search.clear()
                self.ed_search.blockSignals(False)
                self._fill_middle(want_key=key, force_load=True)
            else:
                self._loading_list = True
                try:
                    self.list_w.blockSignals(True)
                    self.list_w.setCurrentRow(row)
                finally:
                    self.list_w.blockSignals(False)
                    self._loading_list = False
                self._load_selected(key, force=True)

    # ============================================================ 状态 / 保存 / 切换确认
    def _is_dirty(self) -> bool:
        if self.kind == "coord":
            return self.point is not None and bool(self._coord_changes())
        return self.doc is not None and self.doc.is_dirty()

    def _update_status(self) -> None:
        if self.action is not None:
            page = self.fix_page if self.action == "fix" else self.clear_page
            self.btn_save.setEnabled(False)
            self.btn_reload.setEnabled(False)
            self.lbl_status.setText(page.status_text())
            self.lbl_status.setProperty("dirty", "false")
            self._repolish_status()
            return
        loaded = self._detail_loaded()
        if not loaded:
            self.btn_save.setEnabled(False)
            self.btn_reload.setEnabled(False)
            self.lbl_status.setText("○ 未选择")
            self.lbl_status.setProperty("dirty", "false")
            self._repolish_status()
            return
        dirty = self._is_dirty()
        if dirty:
            self._just_saved = False
        self.btn_save.setEnabled(dirty)
        self.btn_reload.setEnabled(True)
        if dirty:
            text = "● 已修改 · 未保存"
        elif self._just_saved:
            text = "✓ 已保存"
        else:
            text = "○ 未修改"
        self.lbl_status.setText(text)
        self.lbl_status.setProperty("dirty", "true" if dirty else "false")
        self._repolish_status()

    def _repolish_status(self) -> None:
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)

    def _confirm_leave(self) -> bool:
        if not self._is_dirty():
            return True
        if self.kind == "coord" and self.point is not None:
            what = f"坐标 {self.point.path.name} 第 {self.point.line_index + 1} 行"
        elif self.doc is not None:
            what = f"「{self.doc.name}」"
        else:
            what = "当前项目"
        box = QMessageBox(self)
        box.setWindowTitle("未保存的修改")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"{what}有未保存的修改，切换前要保存吗？")
        b_save = box.addButton("保存并继续", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("放弃修改", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is b_save:
            return self._save()
        if clicked is not None and box.buttonRole(clicked) == QMessageBox.ButtonRole.DestructiveRole:
            return True
        return False

    def _confirm_discard(self) -> bool:
        ans = QMessageBox.question(
            self, "放弃修改", "重新读取会丢弃当前未保存的修改，继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return ans == QMessageBox.StandardButton.Yes

    def _reload_selected(self) -> None:
        if self._is_dirty() and not self._confirm_discard():
            return
        self._reload_world_keep(want_key=self.sel_key)

    def _save(self) -> bool:
        if self.kind == "coord":
            return self._save_coord()
        doc = self.doc
        if doc is None:
            return False
        if not doc.is_dirty():
            self._just_saved = False
            self._update_status()
            return True
        if not snapshots.request_write_permission(f"保存模组配置 {doc.path.name}"):
            return False
        try:
            backup = exp_cfg.save_doc(doc)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", f"写入 {doc.path} 失败：\n{exc}")
            return False
        kind_cn = {"market": "EXP 商品", "trader": "EXP 商人",
                   "loadout": "EXP 装备配置", "drop": "EXP 掉落配置",
                   "aisettings": "EXP AI 数值"}.get(self.kind, "EXP 配置")
        bk = f"，已备份 {backup.name}" if backup is not None else ""
        self._log(f"{kind_cn}已保存：{doc.path.name}{bk}", "ok")
        key = self.sel_key
        self._reload_world_keep(want_key=key)
        self._just_saved = True
        self._update_status()
        return True

    def _save_coord(self) -> bool:
        p = self.point
        if p is None:
            return False
        changes = self._coord_changes()
        if not changes:
            self._just_saved = False
            self._update_status()
            return True
        if not snapshots.request_write_permission(f"保存商人坐标 {p.path.name}"):
            return False
        try:
            written, backups = exp_world.save_map_updates([(p, changes)])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", f"写入 {p.path} 失败：\n{exc}")
            return False
        bk = f"，已备份 {backups[0].name}" if backups else ""
        self._log(f"EXP 商人坐标已保存：{p.path.name} 第 {p.line_index + 1} 行{bk}", "ok")
        key = p.key
        self._reload_world_keep(want_key=key)
        self._just_saved = True
        self._update_status()
        return True

    # ============================================================ 新建分类 / types 导入
    def _new_list_item(self) -> None:
        """中栏底部「新建…」按钮：按当前功能新建商品分类 / 装备配置 / 掉落配置。"""
        if self.kind == "market":
            self._new_market_category()
        elif self.kind in ("loadout", "drop"):
            self._new_ai_file(self.kind)

    def _new_ai_file(self, kind: str) -> None:
        if not self._confirm_leave():
            return
        exp = self._exp_dir
        if exp is None or not exp.is_dir():
            QMessageBox.warning(self, "无法新建", "当前模组配置目录不存在（路径跟随当前模组配置，不可手动选择）。")
            return
        if kind == exp_ai.LOADOUT:
            folder = exp / "Loadouts"
            title, ph = "新建装备配置", "如 CustomAI_Loadout（不含 .json）"
            existing = list(self.world.loadouts.keys())
            skeleton: Any = {
                "ClassName": "", "Include": "", "Chance": 1.0,
                "Quantity": {"Min": 0.0, "Max": 0.0}, "Health": [],
                "InventoryAttachments": [], "InventoryCargo": [],
                "ConstructionPartsBuilt": [], "Sets": [],
            }
        else:
            folder = exp / "AI" / "LootDrops"
            title, ph = "新建掉落配置", "如 CustomAI_Drop（不含 .json）"
            existing = list(self.world.drops.keys())
            skeleton = []
        if not folder.is_dir():
            QMessageBox.warning(self, "无法新建", f"目录不存在：\n{folder}")
            return
        dlg = NewSimpleFileDialog(self, title, "文件名", ph, existing)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        stem = dlg.result_stem()
        if not stem:
            return
        path = folder / f"{stem}.json"
        if path.exists():
            QMessageBox.warning(self, "文件已存在", f"已存在同名文件：\n{path}")
            return
        if not snapshots.request_write_permission(f"新建 EXP 配置 {path.name}"):
            return
        try:
            path.write_text(exp_cfg.serialize(skeleton, exp_ai.new_ai_doc_layout()), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "新建失败", f"写入 {path} 失败：\n{exc}")
            return
        rel = path.relative_to(exp).as_posix()
        self._log(f"已新建 EXP {FUNC_META[kind][0]}：{rel}", "ok")
        self.kind = kind
        self.sel_key = None
        self._select_func_row(kind)
        self.ed_search.blockSignals(True)
        self.ed_search.clear()
        self.ed_search.blockSignals(False)
        self._reload_world_keep(want_key=stem)

    def _new_market_category(self) -> None:
        if not self._confirm_leave():
            return
        exp = self._exp_dir
        if exp is None or not (exp / "Market").is_dir():
            QMessageBox.warning(
                self, "无法新建分类",
                f"当前模组配置的 Market 目录不存在：\n{(exp / 'Market') if exp else '（未设置）'}\n\n"
                "路径跟随当前模组配置，不可手动选择。",
            )
            return
        dlg = NewCategoryDialog(self, list(self.world.markets.keys()))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        pair = dlg.result_pair()
        if not pair:
            return
        self._create_market_category(pair[0], pair[1])

    def _create_market_category(self, stem: str, display: str = "") -> bool:
        """在当前模组配置的 Market 下新建空白分类文件，并切到该分类。"""
        exp = self._exp_dir
        if exp is None:
            return False
        folder = exp / "Market"
        if not folder.is_dir():
            return False
        path = folder / f"{stem}.json"
        if path.exists():
            QMessageBox.warning(self, "文件已存在", f"已存在同名分类文件：\n{path}")
            return False
        data = {
            "m_Version": 12,
            "DisplayName": display or stem,
            "Icon": "Deliver",
            "Color": exp_cfg.DEFAULT_COLOR,
            "IsExchange": 0,
            "InitStockPercent": 75.0,
            "Items": [],
        }
        layout = exp_cfg.Layout(indent=4, crlf=False, trailing="\n", bom=False)
        if not snapshots.request_write_permission(f"新建 EXP 商品分类 {path.name}"):
            return False
        try:
            path.write_text(exp_cfg.serialize(data, layout), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "新建失败", f"写入 {path} 失败：\n{exc}")
            return False
        self._log(f"已新建 EXP 商品分类：Market/{path.name}", "ok")
        self.kind = "market"
        self.sel_key = None
        self._select_func_row("market")
        self.ed_search.blockSignals(True)
        self.ed_search.clear()
        self.ed_search.blockSignals(False)
        self._reload_world_keep(want_key=stem)
        return True

    def _import_types_to_market(self) -> None:
        if self.doc is None or self.kind != "market":
            self._log("先选择一个商品分类再导入 types", "warn")
            return
        existing = [str(it.get("ClassName") or "") for it in self._mk_items_list() if isinstance(it, dict)]
        start: Path | None = self._mission_dir
        if start is not None:
            tdir = Path(start) / "types"
            if tdir.is_dir():
                start = tdir
        dlg = TypesImportDialog(self, start_dir=start, existing=existing)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._import_types_items(dlg.result_items())

    def _import_types_items(self, items: list[dict]) -> int:
        """把 types 对话框返回的商品条目并入当前分类（只改内存，保存后写盘）。"""
        if self.doc is None or self.kind != "market" or not items:
            return 0
        current = self._mk_items_list()
        have = {str(it.get("ClassName") or "").lower() for it in current if isinstance(it, dict)}
        added = 0
        for it in items:
            name = str(it.get("ClassName") or "")
            if not name or name.lower() in have:
                continue
            current.append(exp_cfg.order_item(it))
            have.add(name.lower())
            added += 1
        if added:
            self.doc.data["Items"] = current
            self._rebuild_mk_table()
            self._update_status()
            self._log(f"从 types 导入 {added} 件商品（未保存，点「保存」写盘）", "info")
        else:
            self._log("没有新增商品（所选类名都已存在或为空）", "dim")
        return added

    # ============================================================ 商品字段
    def _mk_items_list(self) -> list:
        if self.doc is None:
            return []
        items = self.doc.data.get("Items")
        return items if isinstance(items, list) else []

    def _populate_market(self, doc: exp_cfg.Doc) -> None:
        d = doc.data
        self.mk_name.setText(str(d.get("DisplayName", "")))
        self.mk_icon.setCurrentText(str(d.get("Icon", "")))
        self.mk_stock.setValue(max(0.0, min(100.0, _num(d.get("InitStockPercent", 75.0), 75.0))))
        self.mk_exchange.setChecked(bool(d.get("IsExchange", 0)))
        self.mk_color.setText(str(d.get("Color", exp_cfg.DEFAULT_COLOR)))
        self._update_color_swatch()
        self.mk_search.blockSignals(True)
        self.mk_search.clear()
        self.mk_search.blockSignals(False)
        self._rebuild_mk_table()

    def _sync_market_fields(self, *_a) -> None:  # noqa: ANN002
        if self._loading or self.doc is None or self.kind != "market":
            return
        d = self.doc.data
        name = self.mk_name.text().strip()
        if name != str(d.get("DisplayName", "")):
            d["DisplayName"] = name
        icon = self.mk_icon.currentText().strip()
        if icon != str(d.get("Icon", "")):
            d["Icon"] = icon
        ex = 1 if self.mk_exchange.isChecked() else 0
        if ex != d.get("IsExchange"):
            d["IsExchange"] = ex
        val = float(self.mk_stock.value())
        cur = d.get("InitStockPercent", 0.0)
        if abs(val - _num(cur, -1.0)) > 1e-9:
            d["InitStockPercent"] = int(val) if (val.is_integer() and isinstance(cur, int)) else round(val, 4)
        col = self.mk_color.text().strip().upper()
        if exp_cfg.parse_rgba(col) and col != str(d.get("Color", "")):
            d["Color"] = col
        self._update_color_swatch()
        self.lbl_title.setText(self.doc.name)
        self._refresh_chain()
        self._update_status()

    def _update_color_swatch(self) -> None:
        rgba = exp_cfg.parse_rgba(self.mk_color.text())
        if rgba is None:
            self.mk_swatch.setStyleSheet(
                f"background:{T.PANEL_ALT}; border:1px solid {T.DANGER}; border-radius:4px;"
            )
        else:
            r, g, b, a = rgba
            self.mk_swatch.setStyleSheet(
                f"background: rgba({r},{g},{b},{a}); border:1px solid {T.BORDER_HI}; border-radius:4px;"
            )

    def _pick_color(self) -> None:
        rgba = exp_cfg.parse_rgba(self.mk_color.text()) or (255, 255, 255, 255)
        r, g, b, a = rgba
        col = QColorDialog.getColor(
            QColor(r, g, b, a), self, "选择分类颜色",
            QColorDialog.ColorDialogOption.ShowAlphaChannel,
        )
        if not col.isValid():
            return
        self.mk_color.setText(exp_cfg.format_rgba(col.red(), col.green(), col.blue(), col.alpha()))

    def _on_mk_search(self, _text: str) -> None:
        if self._loading:
            return
        self._rebuild_mk_table()

    def _rebuild_mk_table(self) -> None:
        tbl = self.mk_table
        doc = self.doc
        if doc is None or self.kind != "market":
            self._mk_rows = []
            tbl.setRowCount(0)
            self.lbl_mk_count.setText("")
            return
        items = self._mk_items_list()
        flt = self.mk_search.text().strip().lower()
        view: list[tuple[int, dict]] = []
        for idx, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            cls = str(it.get("ClassName") or "")
            if flt and flt not in cls.lower():
                continue
            view.append((idx, it))
        self._mk_rows = [idx for idx, _ in view]
        tbl.blockSignals(True)
        tbl.setRowCount(len(view))
        for r, (idx, it) in enumerate(view):
            cells = [
                str(it.get("ClassName") or ""),
                _fmt_num(it.get("MinPriceThreshold")),
                _fmt_num(it.get("MaxPriceThreshold")),
                _fmt_num(it.get("SellPricePercent")),
                _fmt_num(it.get("MinStockThreshold")),
                _fmt_num(it.get("MaxStockThreshold")),
                _fmt_num(it.get("QuantityPercent")),
                str(len(it.get("SpawnAttachments") or [])),
                str(len(it.get("Variants") or [])),
            ]
            for c, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if c == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, idx)
                else:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl.setItem(r, c, cell)
        tbl.blockSignals(False)
        if flt:
            self.lbl_mk_count.setText(f"共 {len(items)} 件 · 匹配 {len(view)} 件")
        else:
            self.lbl_mk_count.setText(f"共 {len(items)} 件")

    def _selected_mk_masters(self) -> list[int]:
        sm = self.mk_table.selectionModel()
        rows = sorted({ix.row() for ix in sm.selectedRows()}) if sm is not None else []
        out: list[int] = []
        for r in rows:
            if 0 <= r < len(self._mk_rows):
                out.append(self._mk_rows[r])
        return out

    def _select_mk_master(self, idx: int) -> None:
        try:
            row = self._mk_rows.index(idx)
        except ValueError:
            return
        self.mk_table.selectRow(row)
        item = self.mk_table.item(row, 0)
        if item is not None:
            self.mk_table.scrollToItem(item)

    def _add_mk_item(self) -> None:
        if self.doc is None or self.kind != "market":
            return
        dlg = MarketItemDialog(self, exp_cfg.new_market_item())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        item = dlg.result_item()
        if item is None:
            return
        items = self._mk_items_list()
        new_name = str(item["ClassName"]).lower()
        for other in items:
            if isinstance(other, dict) and str(other.get("ClassName") or "").lower() == new_name:
                QMessageBox.warning(self, "类名重复", f"该分类里已有「{item['ClassName']}」。")
                return
        items.append(exp_cfg.order_item(item))
        self.doc.data["Items"] = items
        self._rebuild_mk_table()
        try:
            self._select_mk_master(len(items) - 1)
        except Exception:  # noqa: BLE001
            pass
        self._update_status()

    def _edit_mk_item(self, row: int | None = None) -> None:
        if self.doc is None or self.kind != "market":
            return
        if row is None:
            row = self.mk_table.currentRow()
        if row < 0 or row >= len(self._mk_rows):
            self._log("先在商品表里选中（或双击）一件商品再编辑", "warn")
            return
        idx = self._mk_rows[row]
        items = self._mk_items_list()
        if idx < 0 or idx >= len(items) or not isinstance(items[idx], dict):
            return
        dlg = MarketItemDialog(self, items[idx])
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_item = dlg.result_item()
        if new_item is None:
            return
        new_name = str(new_item["ClassName"]).lower()
        for j, other in enumerate(items):
            if j != idx and isinstance(other, dict) and str(other.get("ClassName") or "").lower() == new_name:
                QMessageBox.warning(self, "类名重复", f"该分类里已有「{new_item['ClassName']}」。")
                return
        items[idx] = exp_cfg.order_item(new_item)
        self.doc.data["Items"] = items
        self._rebuild_mk_table()
        self._select_mk_master(idx)
        self._update_status()

    def _del_mk_items(self) -> None:
        if self.doc is None or self.kind != "market":
            return
        sel = self._selected_mk_masters()
        if not sel:
            self._log("先在商品表里选中要删除的行（可按住 Ctrl / Shift 多选）", "warn")
            return
        ans = QMessageBox.question(
            self, "删除商品",
            f"从「{self.doc.name}」里删除选中的 {len(sel)} 件商品？\n（保存后才写盘）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        drop = set(sel)
        items = [it for i, it in enumerate(self._mk_items_list()) if i not in drop]
        self.doc.data["Items"] = items
        self._rebuild_mk_table()
        self._update_status()
        self._log(f"已删除 {len(sel)} 件商品（未保存）", "info")

    def _batch_mk_price(self) -> None:
        if self.doc is None or self.kind != "market":
            return
        sel = self._selected_mk_masters()
        if not sel:
            self._log("先在商品表里选中要调价的商品（可按住 Ctrl / Shift 多选）", "warn")
            return
        dlg = BatchPriceDialog(self, len(sel))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        ops = dlg.result_ops()
        if ops is None:
            return
        mult, sell = ops
        items = self._mk_items_list()
        changed = 0
        for idx in sel:
            if idx < 0 or idx >= len(items) or not isinstance(items[idx], dict):
                continue
            it = items[idx]
            if abs(mult - 1.0) > 1e-12:
                for key in ("MinPriceThreshold", "MaxPriceThreshold"):
                    v = it.get(key, 0)
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        nv = max(0, int(round(float(v) * mult)))
                        if nv != v:
                            it[key] = nv
                            changed += 1
            if sell is not None and it.get("SellPricePercent") != sell:
                it["SellPricePercent"] = sell
                changed += 1
        self.doc.data["Items"] = items
        self._rebuild_mk_table()
        self._update_status()
        if changed:
            self._log(f"批量调价：{len(sel)} 件商品，改动 {changed} 处（未保存）", "info")
        else:
            self._log("批量调价：没有数值发生变化", "dim")

    # ============================================================ 商人字段
    def _populate_trader(self, doc: exp_cfg.Doc) -> None:
        d = doc.data
        self.tr_name.setText(str(d.get("DisplayName", "")))
        self.tr_icon.setCurrentText(str(d.get("TraderIcon", "")))
        self.tr_curr.setText(", ".join(str(x) for x in (d.get("Currencies") or [])))
        self.tr_dcv.setValue(_clamp_int(d.get("DisplayCurrencyValue", 1), 0, 1_000_000_000, 1))
        self.tr_dcn.setText(str(d.get("DisplayCurrencyName", "")))
        self.tr_order.setChecked(bool(d.get("UseCategoryOrder", 0)))
        self.tr_minrep.setValue(_clamp_int(d.get("MinRequiredReputation", 0), 0, 2147483647))
        self.tr_maxrep.setValue(_clamp_int(d.get("MaxRequiredReputation", 2147483647), 0, 2147483647, 2147483647))
        self.tr_faction.setText(str(d.get("RequiredFaction", "")))
        self.tr_quest.setValue(_clamp_int(d.get("RequiredCompletedQuestID", -1), -1, 2147483647, -1))
        self._rebuild_cat_avail()
        self._rebuild_cat_order()
        self._update_cat_count()
        self._rebuild_tr_items()

    def _sync_trader_fields(self, *_a) -> None:  # noqa: ANN002
        if self._loading or self.doc is None or self.kind != "trader":
            return
        d = self.doc.data
        name = self.tr_name.text().strip()
        if name != str(d.get("DisplayName", "")):
            d["DisplayName"] = name
        icon = self.tr_icon.currentText().strip()
        if icon != str(d.get("TraderIcon", "")):
            d["TraderIcon"] = icon
        currs = [s for s in re.split(r"[,;\s]+", self.tr_curr.text()) if s]
        if currs != list(d.get("Currencies") or []):
            d["Currencies"] = currs
        v = int(self.tr_dcv.value())
        if v != d.get("DisplayCurrencyValue"):
            d["DisplayCurrencyValue"] = v
        s = self.tr_dcn.text().strip()
        if s != str(d.get("DisplayCurrencyName", "")):
            d["DisplayCurrencyName"] = s
        flag = 1 if self.tr_order.isChecked() else 0
        if flag != d.get("UseCategoryOrder"):
            d["UseCategoryOrder"] = flag
            self._update_cat_count()
        v = int(self.tr_minrep.value())
        if v != d.get("MinRequiredReputation"):
            d["MinRequiredReputation"] = v
        v = int(self.tr_maxrep.value())
        if v != d.get("MaxRequiredReputation"):
            d["MaxRequiredReputation"] = v
        fac = self.tr_faction.text().strip()
        if fac != str(d.get("RequiredFaction", "")):
            d["RequiredFaction"] = fac
        q = int(self.tr_quest.value())
        if q != d.get("RequiredCompletedQuestID"):
            d["RequiredCompletedQuestID"] = q
        self.lbl_title.setText(self.doc.name)
        self._refresh_chain()
        self._update_status()

    def _rebuild_cat_avail(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            lw = self.cat_avail
            lw.clear()
            sel: list[str] = []
            if self.doc is not None and self.kind == "trader":
                sel = [str(x) for x in (self.doc.data.get("Categories") or [])]
            sel_set = set(sel)
            known = sorted(self.world.markets.keys(), key=str.lower)
            known_l = {k.lower() for k in known}
            extras = sorted({c for c in sel if c.lower() not in known_l}, key=str.lower)
            for name in extras + known:
                it = QListWidgetItem(name)
                it.setData(Qt.ItemDataRole.UserRole, name)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                            | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if name in sel_set else Qt.CheckState.Unchecked)
                info = self.world.markets.get(name)
                if info is not None:
                    it.setToolTip(f"{info.display} · {info.item_count} 件商品")
                else:
                    it.setToolTip("该分类在 Market 目录里没有对应文件（可能已删除或名字写错）")
                    it.setForeground(QColor(T.WARN))
                lw.addItem(it)
            self._apply_cat_filter()
        finally:
            self._loading = prev

    def _apply_cat_filter(self) -> None:
        flt = self.cat_filter.text().strip().lower()
        for i in range(self.cat_avail.count()):
            it = self.cat_avail.item(i)
            name = str(it.data(Qt.ItemDataRole.UserRole) or it.text())
            info = self.world.markets.get(name)
            hay = f"{name} {info.display if info else ''}".lower()
            it.setHidden(bool(flt) and flt not in hay)

    def _rebuild_cat_order(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            self.cat_order.clear()
            cats: list[str] = []
            if self.doc is not None and self.kind == "trader":
                cats = [str(x) for x in (self.doc.data.get("Categories") or [])]
            for name in cats:
                self.cat_order.addItem(name)
        finally:
            self._loading = prev

    def _update_cat_count(self) -> None:
        if self.doc is None or self.kind != "trader":
            self.lbl_cat_count.setText("")
            return
        cats = list(self.doc.data.get("Categories") or [])
        on = bool(self.doc.data.get("UseCategoryOrder"))
        tail = "顺序生效" if on else "顺序不生效"
        self.lbl_cat_count.setText(f"已挂载 {len(cats)} 个 · {tail}")

    def _on_cat_toggled(self, it: QListWidgetItem) -> None:
        if self._loading or self.doc is None or self.kind != "trader":
            return
        name = str(it.data(Qt.ItemDataRole.UserRole) or "")
        if not name:
            return
        cats = [str(x) for x in (self.doc.data.get("Categories") or [])]
        if it.checkState() == Qt.CheckState.Checked:
            if name not in cats:
                cats.append(name)
        else:
            cats = [c for c in cats if c != name]
        self.doc.data["Categories"] = cats
        self._rebuild_cat_order()
        self._update_cat_count()
        self._refresh_chain()
        self._update_status()

    def _move_cat(self, delta: int) -> None:
        if self.doc is None or self.kind != "trader":
            return
        row = self.cat_order.currentRow()
        cats = [str(x) for x in (self.doc.data.get("Categories") or [])]
        j = row + delta
        if row < 0 or j < 0 or j >= len(cats):
            return
        cats[row], cats[j] = cats[j], cats[row]
        self.doc.data["Categories"] = cats
        self._rebuild_cat_order()
        self.cat_order.setCurrentRow(j)
        self._refresh_chain()
        self._update_status()

    def _remove_cat(self) -> None:
        if self.doc is None or self.kind != "trader":
            return
        row = self.cat_order.currentRow()
        cats = [str(x) for x in (self.doc.data.get("Categories") or [])]
        if row < 0 or row >= len(cats):
            self._log("先在「已选顺序」里选中要移除的分类", "warn")
            return
        cats.pop(row)
        self.doc.data["Categories"] = cats
        self._rebuild_cat_order()
        self._rebuild_cat_avail()
        self._update_cat_count()
        self._refresh_chain()
        self._update_status()

    # ---- 商人固定商品 ----
    def _tr_items_dict(self) -> dict:
        if self.doc is None:
            return {}
        items = self.doc.data.get("Items")
        if not isinstance(items, dict):
            return {}
        return items

    def _rebuild_tr_items(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            pairs: list[tuple[str, int]] = []
            for k, v in self._tr_items_dict().items():
                pairs.append((str(k), _clamp_int(v, -2147483647, 2147483647, 0)))
            self._tr_pairs = pairs
            tbl = self.tr_items_tbl
            tbl.blockSignals(True)
            tbl.setRowCount(len(pairs))
            for r, (k, v) in enumerate(pairs):
                c0 = QTableWidgetItem(k)
                c0.setData(Qt.ItemDataRole.UserRole, k)
                c1 = QTableWidgetItem(str(v))
                c1.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl.setItem(r, 0, c0)
                tbl.setItem(r, 1, c1)
            tbl.blockSignals(False)
        finally:
            self._loading = prev

    def _add_tr_item(self) -> None:
        if self.doc is None or self.kind != "trader":
            return
        dlg = TraderItemDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, val = dlg.result_pair()
        items = dict(self._tr_items_dict())
        if name in items:
            QMessageBox.warning(self, "类名重复", f"固定商品里已有「{name}」。")
            return
        items[name] = int(val)
        self.doc.data["Items"] = items
        self._rebuild_tr_items()
        self._update_status()

    def _edit_tr_item(self, row: int | None = None) -> None:
        if self.doc is None or self.kind != "trader":
            return
        if row is None:
            row = self.tr_items_tbl.currentRow()
        if row < 0 or row >= len(self._tr_pairs):
            self._log("先在固定商品表格里选中一行（或双击）再编辑", "warn")
            return
        old_name, old_val = self._tr_pairs[row]
        dlg = TraderItemDialog(self, old_name, old_val)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_name, new_val = dlg.result_pair()
        items = self._tr_items_dict()
        if new_name != old_name and new_name in items:
            QMessageBox.warning(self, "类名重复", f"固定商品里已有「{new_name}」。")
            return
        new_items: dict[str, int] = {}
        for k, v in items.items():
            if k == old_name:
                new_items[new_name] = int(new_val)
            else:
                new_items[k] = v
        self.doc.data["Items"] = new_items
        self._rebuild_tr_items()
        if 0 <= row < self.tr_items_tbl.rowCount():
            self.tr_items_tbl.selectRow(row)
        self._update_status()

    def _del_tr_item(self) -> None:
        if self.doc is None or self.kind != "trader":
            return
        row = self.tr_items_tbl.currentRow()
        if row < 0 or row >= len(self._tr_pairs):
            self._log("先在固定商品表格里选中要删除的行", "warn")
            return
        name = self._tr_pairs[row][0]
        ans = QMessageBox.question(
            self, "删除固定商品", f"从「{self.doc.name}」的固定商品里移除「{name}」？\n（保存后才写盘）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        items = dict(self._tr_items_dict())
        items.pop(name, None)
        self.doc.data["Items"] = items
        self._rebuild_tr_items()
        self._update_status()

    # ============================================================ 坐标字段
    def _populate_coord(self, p: exp_world.MapPoint) -> None:
        self.co_loc.setText(f"{p.path.name} · 第 {p.line_index + 1} 行")
        self.co_obj.setText(p.full_class)
        self.co_clothes.setText(p.clothes)
        self._show_coord_trader(p)
        for name in ("x", "y", "z", "yaw", "pitch", "roll"):
            self.co_spins[name].setValue(_num(getattr(p, name)))

    def _show_coord_trader(self, p: exp_world.MapPoint) -> None:
        key = p.trader_key
        if key and key in self.world.traders:
            self.co_trader_key.setText(key)
            self.co_trader_key.setStyleSheet("")
            self.co_trader_key.setToolTip(f"Traders/{key}.json")
        elif key:
            self.co_trader_key.setText(f"{key}（Traders 里没有对应配置）")
            self.co_trader_key.setStyleSheet(f"color:{T.WARN};")
            self.co_trader_key.setToolTip(f"Traders/{key}.json 不存在")
        else:
            self.co_trader_key.setText("（未指定商人）")
            self.co_trader_key.setStyleSheet(f"color:{T.WARN};")
            self.co_trader_key.setToolTip("该行点号后没有商人配置名")

    def _coord_changes(self) -> dict[str, Any]:
        p = self.point
        if p is None:
            return {}
        out: dict[str, Any] = {}
        for name in ("x", "y", "z", "yaw", "pitch", "roll"):
            v = float(self.co_spins[name].value())
            if abs(v - _num(getattr(p, name))) > _EPS_POS:
                out[name] = v
        clothes = _normalize_clothes(self.co_clothes.text())
        if clothes != _normalize_clothes(p.clothes):
            out["clothes"] = clothes
        return out

    def _on_coord_edit(self, *_a) -> None:  # noqa: ANN002
        if self._loading or self.point is None:
            return
        self._update_status()
