"""v2「模组配置」页：左侧配置列表 + 右侧可视化编辑（EXP 商人 / EXP 商品）。

- EXP 商人（Traders/*.json）：商人名称、图标、货币、声望门槛、阵营、任务要求、
  经营分类（可勾选并调整生效顺序）、固定商品（类名 → 数值）。
- EXP 商品（Market/*.json）：分类名称、图标、颜色、兑换标记、初始库存%，
  以及商品清单（价格区间、售卖%、库存阈值、数量%、刷新附件、随机变体），
  支持搜索、添加 / 删除、双击编辑弹窗、多选批量调价。

保存前自动备份 ``.bak_<时间戳>``，写回保留原文件缩进 / 换行 / BOM。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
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
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import exp_cfg, theme_v2 as T
from .widgets import Btn

# Market 商品表列：(标题, 宽度；0 = 自适应拉伸)
ITEM_COLUMNS: list[tuple[str, int]] = [
    ("类名", 0),
    ("最低价", 76),
    ("最高价", 76),
    ("售卖%", 64),
    ("最低库存", 72),
    ("最高库存", 72),
    ("数量%", 60),
    ("附件", 50),
    ("变体", 50),
]


# ---------------------------------------------------------------- 小工具
def _fmt_num(v) -> str:  # noqa: ANN001
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:g}"
    if v is None:
        return ""
    return str(v)


def _clamp_int(v, lo: int, hi: int, default: int = 0) -> int:  # noqa: ANN001
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _clamp_float(v, lo: float, hi: float, default: float = 0.0) -> float:  # noqa: ANN001
    try:
        n = float(v)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _mid_elide(text: str, limit: int = 78) -> str:
    if len(text) <= limit:
        return text
    head = (limit - 1) // 2
    tail = limit - 1 - head
    return text[:head] + "…" + text[-tail:]


def _section(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setFont(T.sans_font(9, True))
    lb.setStyleSheet(f"color:{T.ACCENT}; letter-spacing:1px;")
    return lb


def _fl(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("statLabel")
    return lb


def _hint(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("hintText")
    lb.setWordWrap(True)
    return lb


def _icon_combo(items: list[str]) -> QComboBox:
    cb = QComboBox()
    cb.setEditable(True)
    cb.addItems(list(items))
    cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    return cb


class _Panel(QFrame):
    """与其它页同款圆角卡片（#panel / #panelTitle / #panelHint）。"""

    def __init__(self, title: str, hint: str = "") -> None:
        super().__init__()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QFrame()
        head.setObjectName("panelHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 2)
        hl.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName("panelTitle")
        self.title.setFont(T.disp_font(11, True))
        hl.addWidget(self.title)
        self.hint = QLabel(hint)
        self.hint.setObjectName("panelHint")
        hl.addWidget(self.hint, 1)
        self.head_lay = hl
        lay.addWidget(head)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        lay.addLayout(self.body, 1)


# ---------------------------------------------------------------- 弹窗
class TraderItemDialog(QDialog):
    """商人固定商品（Items：类名 → 数值）单条编辑。"""

    def __init__(self, parent: QWidget | None = None, name: str = "", value: int = 1) -> None:
        super().__init__(parent)
        self.setWindowTitle("商人固定商品")
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        t = QLabel("固定商品（类名 → 数值）")
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)
        lay.addWidget(_hint("兑换商人用：把某个物品写进商人的固定商品表，数值通常为 1。常规商人可留空。"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.ed_name = QLineEdit(str(name))
        self.ed_name.setPlaceholderText("物品类名，如 expansionsilverbar")
        self.sp_val = QSpinBox()
        self.sp_val.setRange(-2147483647, 2147483647)
        self.sp_val.setValue(int(value))
        grid.addWidget(_fl("物品类名"), 0, 0)
        grid.addWidget(self.ed_name, 0, 1)
        grid.addWidget(_fl("数值"), 1, 0)
        grid.addWidget(self.sp_val, 1, 1)
        lay.addLayout(grid)
        self.lbl_err = QLabel("")
        self.lbl_err.setObjectName("dangerText")
        lay.addWidget(self.lbl_err)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bc = Btn("取消", "ghost")
        bc.clicked.connect(self.reject)
        bo = Btn("确定", "primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        bar.addWidget(bc)
        bar.addWidget(bo)
        lay.addLayout(bar)
        self._out: tuple[str, int] = (str(name).strip(), int(value))

    def _ok(self) -> None:
        nm = self.ed_name.text().strip()
        if not nm:
            self.lbl_err.setText("类名不能为空")
            return
        if any(ch.isspace() for ch in nm):
            self.lbl_err.setText("类名不能包含空格")
            return
        self._out = (nm, int(self.sp_val.value()))
        self.accept()

    def result_pair(self) -> tuple[str, int]:
        return self._out


class MarketItemDialog(QDialog):
    """Market 商品单条编辑（添加 / 修改）。只处理纯数据，不碰文件。"""

    def __init__(self, parent: QWidget | None = None, item: dict | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑商品" if item else "添加商品")
        self.setMinimumWidth(580)
        self._result: dict | None = None
        it = dict(item) if isinstance(item, dict) else exp_cfg.new_market_item()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        t = QLabel("商品条目")
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        self.ed_name = QLineEdit(str(it.get("ClassName") or ""))
        self.ed_name.setPlaceholderText("物品类名，如 AK101")
        grid.addWidget(_fl("类名"), 0, 0)
        grid.addWidget(self.ed_name, 0, 1, 1, 3)

        self.ed_min_price = QLineEdit(_fmt_num(it.get("MinPriceThreshold", 0)))
        self.ed_max_price = QLineEdit(_fmt_num(it.get("MaxPriceThreshold", 0)))
        grid.addWidget(_fl("最低价"), 1, 0)
        grid.addWidget(self.ed_min_price, 1, 1)
        grid.addWidget(_fl("最高价"), 1, 2)
        grid.addWidget(self.ed_max_price, 1, 3)

        self.ed_sell = QLineEdit(_fmt_num(it.get("SellPricePercent", 10.0)))
        self.sp_qty = QSpinBox()
        self.sp_qty.setRange(-1, 100)
        self.sp_qty.setSpecialValueText("不适用（-1）")
        self.sp_qty.setValue(_clamp_int(it.get("QuantityPercent", -1), -1, 100, -1))
        grid.addWidget(_fl("售卖%"), 2, 0)
        grid.addWidget(self.ed_sell, 2, 1)
        grid.addWidget(_fl("数量%"), 2, 2)
        grid.addWidget(self.sp_qty, 2, 3)

        self.ed_min_stock = QLineEdit(_fmt_num(it.get("MinStockThreshold", 0)))
        self.ed_max_stock = QLineEdit(_fmt_num(it.get("MaxStockThreshold", 1)))
        grid.addWidget(_fl("最低库存"), 3, 0)
        grid.addWidget(self.ed_min_stock, 3, 1)
        grid.addWidget(_fl("最高库存"), 3, 2)
        grid.addWidget(self.ed_max_stock, 3, 3)
        lay.addLayout(grid)
        lay.addWidget(_hint("售卖%：-1 = 不出售；数量%：-1 = 不适用，0-100 为子弹 / 液体等叠加物数量百分比。"))

        lay.addWidget(_fl("刷新附件 SpawnAttachments（每行一个类名，可留空）"))
        self.ed_attach = QPlainTextEdit("\n".join(str(x) for x in (it.get("SpawnAttachments") or [])))
        self.ed_attach.setPlaceholderText("每行一个类名，例如：\nExpansionHelicopterBattery\nSparkPlug")
        self.ed_attach.setFixedHeight(84)
        lay.addWidget(self.ed_attach)

        lay.addWidget(_fl("随机变体 Variants（每行一个类名，可留空）"))
        self.ed_var = QPlainTextEdit("\n".join(str(x) for x in (it.get("Variants") or [])))
        self.ed_var.setPlaceholderText("每行一个变体类名，可留空")
        self.ed_var.setFixedHeight(84)
        lay.addWidget(self.ed_var)

        self.lbl_err = QLabel("")
        self.lbl_err.setObjectName("dangerText")
        lay.addWidget(self.lbl_err)

        bar = QHBoxLayout()
        bar.addStretch(1)
        bc = Btn("取消", "ghost")
        bc.clicked.connect(self.reject)
        bo = Btn("确定", "primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        bar.addWidget(bc)
        bar.addWidget(bo)
        lay.addLayout(bar)

    def _ok(self) -> None:
        item, err = exp_cfg.build_market_item(
            self.ed_name.text(),
            self.ed_min_price.text(),
            self.ed_max_price.text(),
            self.ed_sell.text(),
            self.ed_min_stock.text(),
            self.ed_max_stock.text(),
            str(int(self.sp_qty.value())),
            self.ed_attach.toPlainText(),
            self.ed_var.toPlainText(),
        )
        if err or item is None:
            self.lbl_err.setText(err or "数据无效")
            return
        self._result = item
        self.accept()

    def result_item(self) -> dict | None:
        return self._result


class BatchPriceDialog(QDialog):
    """批量调价：价格倍率 + 可选统一售卖%。"""

    def __init__(self, parent: QWidget | None = None, count: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle("批量调价")
        self.setMinimumWidth(440)
        self._result: tuple[float, int | float | None] | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        t = QLabel(f"批量调价 · 已选 {count} 件商品")
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)
        lay.addWidget(_hint("价格倍率同时作用于最低价与最高价（结果四舍五入为整数）；售卖% 留空表示不改。"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.ed_mult = QLineEdit("1.0")
        self.ed_mult.setPlaceholderText("如 1.2 = 全部涨价 20%；0.9 = 打九折")
        self.ed_sell = QLineEdit("")
        self.ed_sell.setPlaceholderText("留空不改；-1 = 不出售，10 = 10%")
        grid.addWidget(_fl("价格倍率"), 0, 0)
        grid.addWidget(self.ed_mult, 0, 1)
        grid.addWidget(_fl("售卖%"), 1, 0)
        grid.addWidget(self.ed_sell, 1, 1)
        lay.addLayout(grid)
        self.lbl_err = QLabel("")
        self.lbl_err.setObjectName("dangerText")
        lay.addWidget(self.lbl_err)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bc = Btn("取消", "ghost")
        bc.clicked.connect(self.reject)
        bo = Btn("应用", "primary")
        bo.setDefault(True)
        bo.clicked.connect(self._ok)
        bar.addWidget(bc)
        bar.addWidget(bo)
        lay.addLayout(bar)

    def _ok(self) -> None:
        res, err = exp_cfg.build_batch_ops(self.ed_mult.text(), self.ed_sell.text())
        if err or res is None:
            self.lbl_err.setText(err or "参数无效")
            return
        self._result = res
        self.accept()

    def result_ops(self) -> tuple[float, int | float | None] | None:
        return self._result


# ---------------------------------------------------------------- 页面
class ModCfgPage(QWidget):
    """侧栏「模组配置」独立页：左侧列表（EXP 商人 / EXP 商品），右侧可视化编辑。"""

    def __init__(self, win) -> None:  # noqa: ANN001
        super().__init__()
        self.win = win
        self._base: Path | None = None
        self._entries: dict[str, list[exp_cfg.FileEntry]] = {exp_cfg.TRADER: [], exp_cfg.MARKET: []}
        self._doc: exp_cfg.Doc | None = None
        self._cur_key: tuple[str, str] | None = None
        self._tree_items: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._loading = False
        self._loading_tree = False
        self._just_saved = False
        self._mk_rows: list[int] = []
        self._tr_pairs: list[tuple[str, int]] = []
        self._build()

    # ---------- 构建 ----------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # 顶部：EXP 配置目录
        bar = QHBoxLayout()
        bar.setContentsMargins(2, 0, 2, 0)
        bar.setSpacing(8)
        lbl = QLabel("EXP 配置目录")
        lbl.setObjectName("statLabel")
        bar.addWidget(lbl)
        self.lbl_base = QLabel("—")
        self.lbl_base.setObjectName("cfgPath")
        self.lbl_base.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bar.addWidget(self.lbl_base, 1)
        self.btn_open_base = Btn("打开目录", "ghost")
        self.btn_open_base.clicked.connect(self._open_base)
        self.btn_pick_base = Btn("更改目录…", "ghost")
        self.btn_pick_base.clicked.connect(self._pick_base)
        bar.addWidget(self.btn_open_base)
        bar.addWidget(self.btn_pick_base)
        root.addLayout(bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        root.addLayout(body, 1)

        # 左侧：配置列表
        self.panel_left = _Panel("配置列表", "")
        self.panel_left.setFixedWidth(316)
        self.tree_search = QLineEdit()
        self.tree_search.setObjectName("cfgSearch")
        self.tree_search.setPlaceholderText("搜索配置名称 / 文件名")
        self.tree_search.setClearButtonEnabled(True)
        self.tree_search.textChanged.connect(lambda _t: self._fill_tree())
        self.panel_left.body.addWidget(self.tree_search)
        self.tree = QTreeWidget()
        self.tree.setObjectName("modTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setAnimated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.currentItemChanged.connect(self._on_tree_sel)
        self.panel_left.body.addWidget(self.tree, 1)
        body.addWidget(self.panel_left)

        # 右侧：配置详情
        self.panel_right = _Panel("配置详情", "选择左侧配置")
        head = QHBoxLayout()
        head.setSpacing(8)
        self.lbl_detail_title = QLabel("—")
        self.lbl_detail_title.setFont(T.disp_font(11, True))
        head.addWidget(self.lbl_detail_title)
        self.lbl_detail_badge = QLabel("")
        self.lbl_detail_badge.setStyleSheet(
            f"color:{T.ACCENT}; border:1px solid {T.BORDER_HI}; border-radius:6px;"
            "padding:1px 8px; font-size:8pt; font-weight:600;"
        )
        self.lbl_detail_badge.setVisible(False)
        head.addWidget(self.lbl_detail_badge)
        head.addStretch(1)
        self.lbl_status = QLabel("○ 未选择配置")
        self.lbl_status.setObjectName("cfgState")
        head.addWidget(self.lbl_status)
        self.btn_reload = Btn("重新加载", "ghost")
        self.btn_reload.clicked.connect(self._reload)
        head.addWidget(self.btn_reload)
        self.btn_save = Btn("保存", "primary")
        self.btn_save.setMinimumWidth(96)
        self.btn_save.clicked.connect(self._save)
        head.addWidget(self.btn_save)
        self.panel_right.body.addLayout(head)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_empty())       # 0 空态 / 错误 / 无目录
        self.stack.addWidget(self._build_trader())      # 1 EXP 商人
        self.stack.addWidget(self._build_market())      # 2 EXP 商品
        self.panel_right.body.addWidget(self.stack, 1)
        body.addWidget(self.panel_right, 1)

        self._update_status()

    def _build_empty(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(10)
        self.empty_lbl = QLabel("")
        self.empty_lbl.setObjectName("hintText")
        self.empty_lbl.setWordWrap(True)
        v.addWidget(self.empty_lbl)
        self.btn_empty_pick = Btn("选择 EXP 配置目录…", "plain")
        self.btn_empty_pick.clicked.connect(self._pick_base)
        self.btn_empty_pick.setVisible(False)
        v.addWidget(self.btn_empty_pick, 0, Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        return w

    def _build_trader(self) -> QWidget:
        body = QWidget()
        body.setObjectName("mcTraderBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(10)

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
        self.tr_order = QCheckBox("按 Categories 顺序排列分类")
        self.tr_minrep = QSpinBox()
        self.tr_minrep.setRange(0, 2147483647)
        self.tr_maxrep = QSpinBox()
        self.tr_maxrep.setRange(0, 2147483647)
        self.tr_faction = QLineEdit()
        self.tr_faction.setPlaceholderText("留空 = 无阵营要求")
        self.tr_quest = QSpinBox()
        self.tr_quest.setRange(-1, 2147483647)
        self.tr_quest.setSpecialValueText("无（-1）")

        grid.addWidget(_fl("商人名称"), 0, 0)
        grid.addWidget(self.tr_name, 0, 1)
        grid.addWidget(_fl("图标 TraderIcon"), 0, 2)
        grid.addWidget(self.tr_icon, 0, 3)
        grid.addWidget(_fl("货币 Currencies"), 1, 0)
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

        v.addWidget(_section("经营分类 Categories"))
        cat_row = QHBoxLayout()
        cat_row.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(_fl("可选分类（来自 Market 目录）"))
        self.cat_filter = QLineEdit()
        self.cat_filter.setObjectName("cfgSearch")
        self.cat_filter.setPlaceholderText("过滤分类…")
        self.cat_filter.setClearButtonEnabled(True)
        self.cat_filter.textChanged.connect(lambda _t: self._apply_cat_filter())
        left.addWidget(self.cat_filter)
        self.cat_avail = QListWidget()
        self.cat_avail.setFixedHeight(168)
        self.cat_avail.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cat_avail.itemChanged.connect(self._on_cat_toggled)
        left.addWidget(self.cat_avail)
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(_fl("已选顺序（上 → 下）"))
        self.cat_order = QListWidget()
        self.cat_order.setFixedHeight(168)
        right.addWidget(self.cat_order)
        orb = QHBoxLayout()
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
        right.addLayout(orb)
        cat_row.addLayout(left, 1)
        cat_row.addLayout(right, 1)
        v.addLayout(cat_row)
        self.lbl_cat_count = QLabel("")
        self.lbl_cat_count.setObjectName("hintText")
        v.addWidget(self.lbl_cat_count)

        item_hdr = QHBoxLayout()
        item_hdr.setSpacing(6)
        item_hdr.addWidget(_section("固定商品 Items（类名 → 数值）"))
        hi = QLabel("常规商人留空；兑换商人使用")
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
        self.tr_items_tbl.setFixedHeight(132)
        self.tr_items_tbl.cellDoubleClicked.connect(lambda r, _c: self._edit_tr_item(r))
        v.addWidget(self.tr_items_tbl)
        v.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("cfgScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(body)
        return scroll

    def _build_market(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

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
        self.mk_exchange = QCheckBox("IsExchange（兑换分类）")
        grid.addWidget(_fl("分类名称"), 0, 0)
        grid.addWidget(self.mk_name, 0, 1)
        grid.addWidget(_fl("图标 Icon"), 0, 2)
        grid.addWidget(self.mk_icon, 0, 3)
        grid.addWidget(_fl("初始库存%"), 1, 0)
        grid.addWidget(self.mk_stock, 1, 1)
        grid.addWidget(_fl("标记"), 1, 2)
        grid.addWidget(self.mk_exchange, 1, 3)
        grid.addWidget(_fl("颜色 Color"), 2, 0)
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

        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(_section("商品列表 Items"))
        self.mk_search = QLineEdit()
        self.mk_search.setObjectName("cfgSearch")
        self.mk_search.setPlaceholderText("搜索类名…")
        self.mk_search.setClearButtonEnabled(True)
        self.mk_search.setFixedWidth(196)
        self.mk_search.textChanged.connect(self._on_mk_search)
        bar.addWidget(self.mk_search)
        self.lbl_mk_count = QLabel("")
        self.lbl_mk_count.setObjectName("hintText")
        bar.addWidget(self.lbl_mk_count)
        bar.addStretch(1)
        self.btn_mk_add = Btn("添加商品", "plain")
        self.btn_mk_add.setFixedHeight(28)
        self.btn_mk_add.clicked.connect(self._add_mk_item)
        self.btn_mk_edit = Btn("编辑选中", "plain")
        self.btn_mk_edit.setFixedHeight(28)
        self.btn_mk_edit.clicked.connect(lambda: self._edit_mk_item())
        self.btn_mk_batch = Btn("批量调价…", "plain")
        self.btn_mk_batch.setFixedHeight(28)
        self.btn_mk_batch.clicked.connect(self._batch_mk_price)
        self.btn_mk_del = Btn("删除选中", "danger")
        self.btn_mk_del.setFixedHeight(28)
        self.btn_mk_del.clicked.connect(self._del_mk_items)
        for b in (self.btn_mk_add, self.btn_mk_edit, self.btn_mk_batch, self.btn_mk_del):
            bar.addWidget(b)
        v.addLayout(bar)

        self.mk_table = QTableWidget(0, len(ITEM_COLUMNS))
        self.mk_table.setObjectName("typesTable")
        self.mk_table.setHorizontalHeaderLabels([c[0] for c in ITEM_COLUMNS])
        self.mk_table.verticalHeader().setVisible(False)
        self.mk_table.verticalHeader().setDefaultSectionSize(27)
        hh = self.mk_table.horizontalHeader()
        for i, (_t, width) in enumerate(ITEM_COLUMNS):
            if width == 0:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            else:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                self.mk_table.setColumnWidth(i, width)
        self.mk_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mk_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.mk_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mk_table.setAlternatingRowColors(True)
        self.mk_table.setShowGrid(False)
        self.mk_table.setWordWrap(False)
        self.mk_table.cellDoubleClicked.connect(lambda r, _c: self._edit_mk_item(r))
        v.addWidget(self.mk_table, 1)

        # 编辑信号
        for wd, sig in (
            (self.mk_name, self.mk_name.textChanged),
            (self.mk_icon, self.mk_icon.currentTextChanged),
            (self.mk_stock, self.mk_stock.valueChanged),
            (self.mk_exchange, self.mk_exchange.toggled),
            (self.mk_color, self.mk_color.textChanged),
        ):
            sig.connect(self._sync_market_fields)
        del wd
        return w

    # ---------- 绑定与列表 ----------
    def bind(self, ws=None) -> None:  # noqa: ANN001
        """进入页面时定位配置目录并刷新列表（保留当前编辑状态与未保存修改）。"""
        base = exp_cfg.resolve_base(self.win.ws, self.win.settings)
        self._base = base
        try:
            self._entries = (exp_cfg.list_configs(base) if base is not None
                             else {exp_cfg.TRADER: [], exp_cfg.MARKET: []})
        except OSError:
            self._entries = {exp_cfg.TRADER: [], exp_cfg.MARKET: []}
        self._update_base_bar()
        self._fill_tree()
        # 当前文档仍在新列表里：保留
        if self._doc is not None:
            entry = self._entry_for(self._doc.kind, self._doc.name)
            if entry is not None and entry.path == self._doc.path:
                self._select_tree_item(self._cur_key)
                return
            self._clear_doc()
        first: tuple[str, str] | None = None
        for kind in (exp_cfg.TRADER, exp_cfg.MARKET):
            if self._entries[kind]:
                first = (kind, self._entries[kind][0].stem)
                break
        if first is not None and self._base is not None:
            self._select_key(first[0], first[1], confirm=False)
        else:
            self._show_empty_state()

    def _entry_for(self, kind: str, stem: str) -> exp_cfg.FileEntry | None:
        for e in self._entries.get(kind, []):
            if e.stem == stem:
                return e
        return None

    def _update_base_bar(self) -> None:
        tr = len(self._entries.get(exp_cfg.TRADER, []))
        mk = len(self._entries.get(exp_cfg.MARKET, []))
        self.panel_left.hint.setText(f"{tr} 商人 · {mk} 商品")
        if self._base is None:
            self.lbl_base.setText("未找到 ExpansionMod 配置目录（需要包含 Traders 或 Market 文件夹）")
            self.lbl_base.setStyleSheet(f"color:{T.WARN}; font-size:9pt;")
            self.lbl_base.setToolTip("点右侧「更改目录…」选择 .../A_Profiles/ExpansionMod")
            self.btn_open_base.setEnabled(False)
        else:
            text = str(self._base)
            self.lbl_base.setText(_mid_elide(text, 76))
            self.lbl_base.setStyleSheet("")
            self.lbl_base.setToolTip(text)
            self.btn_open_base.setEnabled(True)

    def _fill_tree(self) -> None:
        self._loading_tree = True
        tree = self.tree
        tree.blockSignals(True)
        tree.clear()
        self._tree_items = {}
        flt = self.tree_search.text().strip().lower()
        for kind, dirname in ((exp_cfg.TRADER, "Traders"), (exp_cfg.MARKET, "Market")):
            entries = self._entries.get(kind, [])
            shown: list[tuple[exp_cfg.FileEntry, str]] = []
            for e in entries:
                disp = e.display or e.stem
                if (self._doc is not None and (self._doc.kind, self._doc.name) == (kind, e.stem)):
                    disp = self._doc.display_name or e.stem
                if flt and flt not in f"{disp} {e.stem}".lower():
                    continue
                shown.append((e, disp))
            grp = QTreeWidgetItem(tree, [f"{exp_cfg.KIND_LABELS[kind]} · {dirname}（{len(shown)}）"])
            grp.setFlags(Qt.ItemFlag.ItemIsEnabled)
            f = grp.font(0)
            f.setBold(True)
            grp.setFont(0, f)
            grp.setForeground(0, QColor(T.MUTED))
            for e, disp in shown:
                text = disp if disp.lower() == e.stem.lower() else f"{disp}  ·  {e.stem}"
                child = QTreeWidgetItem(grp, [text])
                child.setData(0, Qt.ItemDataRole.UserRole, {"kind": kind, "stem": e.stem})
                if e.error:
                    child.setForeground(0, QColor(T.DANGER))
                    child.setToolTip(0, f"{e.path}\n读取失败：{e.error}")
                else:
                    child.setToolTip(0, f"{e.path}\n{exp_cfg.KIND_LABELS[kind]}")
                self._tree_items[(kind, e.stem)] = child
            grp.setExpanded(True)
            grp.setHidden(len(shown) == 0 and bool(flt))
        tree.blockSignals(False)
        self._loading_tree = False
        if self._cur_key is not None:
            self._select_tree_item(self._cur_key)

    def _select_tree_item(self, key: tuple[str, str] | None) -> None:
        it = self._tree_items.get(key) if key is not None else None
        self._loading_tree = True
        try:
            if it is not None:
                self.tree.setCurrentItem(it)
            else:
                self.tree.setCurrentItem(None)
        finally:
            self._loading_tree = False

    def _on_tree_sel(self, current: QTreeWidgetItem | None, _prev) -> None:  # noqa: ANN001
        if self._loading_tree or current is None:
            return
        data = current.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(data, dict):
            return
        kind, stem = str(data.get("kind") or ""), str(data.get("stem") or "")
        if not kind or not stem or (kind, stem) == self._cur_key:
            return
        self._select_key(kind, stem)

    def _select_key(self, kind: str, stem: str, confirm: bool = True) -> None:
        if confirm and not self._confirm_leave():
            self._select_tree_item(self._cur_key)
            return
        entry = self._entry_for(kind, stem)
        if entry is None:
            return
        try:
            doc = exp_cfg.load_doc(entry.path, kind)
        except Exception as exc:  # noqa: BLE001
            self._doc = None
            self._cur_key = (kind, stem)
            self._fill_tree()
            self._select_tree_item(self._cur_key)
            self._show_doc_error(f"{entry.path.name} 读取失败：{exc}")
            return
        self._doc = doc
        self._cur_key = (kind, stem)
        self._just_saved = False
        self._load_into_editors()
        self._select_tree_item(self._cur_key)
        self._update_status()

    def _show_doc_error(self, text: str) -> None:
        self.lbl_detail_title.setText("—")
        self.lbl_detail_badge.setVisible(False)
        self.empty_lbl.setText(text)
        self.empty_lbl.setStyleSheet(f"color:{T.DANGER};")
        self.btn_empty_pick.setVisible(False)
        self.stack.setCurrentIndex(0)
        self.btn_reload.setEnabled(False)
        self.btn_save.setEnabled(False)
        self.lbl_status.setText("✕ 读取失败")
        self.lbl_status.setProperty("dirty", "false")
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)
        self.panel_right.hint.setText("读取失败")

    def _show_empty_state(self) -> None:
        self.lbl_detail_title.setText("—")
        self.lbl_detail_badge.setVisible(False)
        if self._base is None:
            text = (
                "没有找到 ExpansionMod 配置目录。\n\n"
                "请点「更改目录…」选择服务器存档里的 A_Profiles\\ExpansionMod 文件夹"
                "（里面应有 Traders 与 Market 两个子文件夹）。\n\n"
                "也可以在顶部「EXP 配置目录」一行确认当前指向的位置。"
            )
            self.btn_empty_pick.setVisible(True)
        elif not any(self._entries.get(k) for k in (exp_cfg.TRADER, exp_cfg.MARKET)):
            text = (
                f"目录存在，但 Traders / Market 里没有找到 .json 配置：\n{self._base}\n\n"
                "请确认目录指向 .../A_Profiles/ExpansionMod。"
            )
            self.btn_empty_pick.setVisible(True)
        else:
            text = "在左侧列表里选择一条配置开始编辑。"
            self.btn_empty_pick.setVisible(False)
        self.empty_lbl.setText(text)
        self.empty_lbl.setStyleSheet("")
        self.stack.setCurrentIndex(0)
        self.btn_reload.setEnabled(False)
        self.btn_save.setEnabled(False)
        self.lbl_status.setText("○ 未选择配置")
        self.lbl_status.setProperty("dirty", "false")
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)
        self.panel_right.hint.setText("选择左侧配置")

    def _clear_doc(self) -> None:
        self._doc = None
        self._cur_key = None
        self._show_empty_state()

    # ---------- 状态 / 保存 / 换项确认 ----------
    def _update_status(self) -> None:
        doc = self._doc
        if doc is None:
            self.btn_save.setEnabled(False)
            if self.stack.currentIndex() != 0:
                self.btn_reload.setEnabled(False)
            return
        dirty = doc.is_dirty()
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
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)
        self.panel_right.hint.setText(f"{exp_cfg.DIR_NAMES[doc.kind]}/{doc.path.name}")
        self.panel_right.hint.setToolTip(str(doc.path))

    def _confirm_leave(self) -> bool:
        if self._doc is None or not self._doc.is_dirty():
            return True
        box = QMessageBox(self)
        box.setWindowTitle("未保存的修改")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"「{self._doc.name}」有未保存的修改，切换前要保存吗？")
        b_save = box.addButton("保存", QMessageBox.ButtonRole.AcceptRole)
        b_discard = box.addButton("放弃修改", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is b_save:
            return self._save()
        if clicked is b_discard:
            return True
        return False

    def _confirm_discard(self) -> bool:
        ans = QMessageBox.question(
            self, "放弃修改", f"重新读取会丢弃「{self._doc.name}」里未保存的修改，继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return ans == QMessageBox.StandardButton.Yes

    def _save(self) -> bool:
        doc = self._doc
        if doc is None:
            return False
        if not doc.is_dirty():
            self._just_saved = False
            self._update_status()
            return True
        try:
            backup = exp_cfg.save_doc(doc)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", f"写入 {doc.path} 失败：\n{exc}")
            return False
        self._just_saved = True
        self._update_status()
        kind_cn = exp_cfg.KIND_LABELS[doc.kind]
        bk = f"，已备份 {backup.name}" if backup is not None else ""
        self.win.log(f"{kind_cn}已保存：{doc.path.name}{bk}", "ok")
        return True

    def _reload(self) -> None:
        doc = self._doc
        if doc is None:
            return
        if doc.is_dirty() and not self._confirm_discard():
            return
        self._select_key(doc.kind, doc.name, confirm=False)

    # ---------- 目录条 ----------
    def _open_base(self) -> None:
        if self._base is None:
            return
        try:
            os.startfile(str(self._base))  # noqa: S606
        except OSError as exc:
            self.win.log(f"打开目录失败：{exc}", "warn")

    def _pick_base(self) -> None:
        start = str(self._base) if self._base is not None else str(self.win.ws.profiles_dir or "")
        d = QFileDialog.getExistingDirectory(self, "选择 ExpansionMod 配置目录（包含 Traders / Market）", start)
        if not d:
            return
        chosen = exp_cfg.normalize_base(Path(d))
        if not exp_cfg.is_exp_base(chosen):
            ans = QMessageBox.question(
                self, "目录里没有 Traders / Market",
                f"所选目录里没有找到 Traders 或 Market 文件夹：\n{chosen}\n\n仍然使用这个目录吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.win.settings.set("exp_config_dir", str(chosen))
        self.win.settings.save()
        self.win.log(f"EXP 配置目录已设为：{chosen}", "ok")
        self.bind()
        if self._base is None:
            self._show_empty_state()

    # ---------- 编辑区装载 ----------
    def _load_into_editors(self) -> None:
        doc = self._doc
        if doc is None:
            return
        self._loading = True
        try:
            if doc.kind == exp_cfg.TRADER:
                self.stack.setCurrentIndex(1)
                self._populate_trader(doc)
            else:
                self.stack.setCurrentIndex(2)
                self._populate_market(doc)
        finally:
            self._loading = False
        self.lbl_detail_title.setText(doc.name)
        self.lbl_detail_badge.setText(exp_cfg.KIND_LABELS[doc.kind])
        self.lbl_detail_badge.setVisible(True)
        self.empty_lbl.setStyleSheet("")

    # ---------- EXP 商人 ----------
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

    def _sync_trader_fields(self, *_a) -> None:
        if self._loading or self._doc is None or self._doc.kind != exp_cfg.TRADER:
            return
        d = self._doc.data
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
        self._sync_tree_label()
        self._update_status()

    def _sync_tree_label(self) -> None:
        doc = self._doc
        if doc is None or self._cur_key is None:
            return
        it = self._tree_items.get(self._cur_key)
        if it is None:
            return
        disp = doc.display_name or doc.name
        new = disp if disp.lower() == doc.name.lower() else f"{disp}  ·  {doc.name}"
        if it.text(0) != new:
            it.setText(0, new)

    def _rebuild_cat_avail(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            lw = self.cat_avail
            lw.clear()
            sel: list[str] = []
            if self._doc is not None and self._doc.kind == exp_cfg.TRADER:
                sel = [str(x) for x in (self._doc.data.get("Categories") or [])]
            sel_set = set(sel)
            known = [e.stem for e in self._entries.get(exp_cfg.MARKET, [])]
            known_l = {k.lower() for k in known}
            extras = sorted({c for c in sel if c.lower() not in known_l}, key=str.lower)
            names = extras + sorted(known, key=str.lower)
            for name in names:
                it = QListWidgetItem(name)
                it.setData(Qt.ItemDataRole.UserRole, name)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                            | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if name in sel_set else Qt.CheckState.Unchecked)
                it.setToolTip(name if name not in extras else
                              "该分类在 Market 目录里没有对应文件（可能已删除或名字写错）")
                if name in extras:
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
            it.setHidden(bool(flt) and flt not in name.lower())

    def _rebuild_cat_order(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            self.cat_order.clear()
            cats: list[str] = []
            if self._doc is not None and self._doc.kind == exp_cfg.TRADER:
                cats = [str(x) for x in (self._doc.data.get("Categories") or [])]
            for name in cats:
                self.cat_order.addItem(name)
        finally:
            self._loading = prev

    def _update_cat_count(self) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.TRADER:
            self.lbl_cat_count.setText("")
            return
        cats = list(self._doc.data.get("Categories") or [])
        on = bool(self._doc.data.get("UseCategoryOrder"))
        tail = "按此顺序生效" if on else "UseCategoryOrder 关闭：顺序不生效"
        self.lbl_cat_count.setText(f"已选 {len(cats)} 个分类 · {tail}")

    def _on_cat_toggled(self, it: QListWidgetItem) -> None:
        if self._loading or self._doc is None or self._doc.kind != exp_cfg.TRADER:
            return
        name = str(it.data(Qt.ItemDataRole.UserRole) or "")
        if not name:
            return
        cats = [str(x) for x in (self._doc.data.get("Categories") or [])]
        if it.checkState() == Qt.CheckState.Checked:
            if name not in cats:
                cats.append(name)
        else:
            cats = [c for c in cats if c != name]
        self._doc.data["Categories"] = cats
        self._rebuild_cat_order()
        self._update_cat_count()
        self._update_status()

    def _move_cat(self, delta: int) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.TRADER:
            return
        row = self.cat_order.currentRow()
        cats = [str(x) for x in (self._doc.data.get("Categories") or [])]
        j = row + delta
        if row < 0 or j < 0 or j >= len(cats):
            return
        cats[row], cats[j] = cats[j], cats[row]
        self._doc.data["Categories"] = cats
        self._rebuild_cat_order()
        self.cat_order.setCurrentRow(j)
        self._update_status()

    def _remove_cat(self) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.TRADER:
            return
        row = self.cat_order.currentRow()
        cats = [str(x) for x in (self._doc.data.get("Categories") or [])]
        if row < 0 or row >= len(cats):
            self.win.log("先在「已选顺序」里选中要移除的分类", "warn")
            return
        cats.pop(row)
        self._doc.data["Categories"] = cats
        self._rebuild_cat_order()
        self._rebuild_cat_avail()
        self._update_cat_count()
        self._update_status()

    # ---- 商人固定商品 ----
    def _tr_items_dict(self) -> dict:
        if self._doc is None:
            return {}
        items = self._doc.data.get("Items")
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
                c1 = QTableWidgetItem(str(v))
                c1.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl.setItem(r, 0, c0)
                tbl.setItem(r, 1, c1)
            tbl.blockSignals(False)
        finally:
            self._loading = prev

    def _add_tr_item(self) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.TRADER:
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
        self._doc.data["Items"] = items
        self._rebuild_tr_items()
        self._update_status()

    def _edit_tr_item(self, row: int | None = None) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.TRADER:
            return
        if row is None:
            row = self.tr_items_tbl.currentRow()
        if row < 0 or row >= len(self._tr_pairs):
            self.win.log("先在固定商品表格里选中一行（或双击）再编辑", "warn")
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
        self._doc.data["Items"] = new_items
        self._rebuild_tr_items()
        if 0 <= row < self.tr_items_tbl.rowCount():
            self.tr_items_tbl.selectRow(row)
        self._update_status()

    def _del_tr_item(self) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.TRADER:
            return
        row = self.tr_items_tbl.currentRow()
        if row < 0 or row >= len(self._tr_pairs):
            self.win.log("先在固定商品表格里选中要删除的行", "warn")
            return
        name = self._tr_pairs[row][0]
        ans = QMessageBox.question(
            self, "删除固定商品", f"从「{self._doc.name}」的固定商品里移除「{name}」？\n（保存后才写盘）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        items = dict(self._tr_items_dict())
        items.pop(name, None)
        self._doc.data["Items"] = items
        self._rebuild_tr_items()
        self._update_status()

    # ---------- EXP 商品 ----------
    def _populate_market(self, doc: exp_cfg.Doc) -> None:
        d = doc.data
        self.mk_name.setText(str(d.get("DisplayName", "")))
        self.mk_icon.setCurrentText(str(d.get("Icon", "")))
        self.mk_stock.setValue(_clamp_float(d.get("InitStockPercent", 75.0), 0.0, 100.0, 75.0))
        self.mk_exchange.setChecked(bool(d.get("IsExchange", 0)))
        self.mk_color.setText(str(d.get("Color", exp_cfg.DEFAULT_COLOR)))
        self._update_color_swatch()
        self.mk_search.blockSignals(True)
        self.mk_search.clear()
        self.mk_search.blockSignals(False)
        self._rebuild_mk_table()

    def _sync_market_fields(self, *_a) -> None:
        if self._loading or self._doc is None or self._doc.kind != exp_cfg.MARKET:
            return
        d = self._doc.data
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
        try:
            same = abs(val - float(cur)) < 1e-9
        except (TypeError, ValueError):
            same = False
        if not same:
            d["InitStockPercent"] = int(val) if (val.is_integer() and isinstance(cur, int)) else round(val, 4)
        col = self.mk_color.text().strip().upper()
        if exp_cfg.parse_rgba(col) and col != str(d.get("Color", "")):
            d["Color"] = col
        self._update_color_swatch()
        self._sync_tree_label()
        self._update_status()

    def _update_color_swatch(self) -> None:
        rgba = exp_cfg.parse_rgba(self.mk_color.text())
        if rgba is None:
            self.mk_swatch.setStyleSheet(
                f"background:{T.PANEL_ALT}; border:1px solid {T.DANGER}; border-radius:5px;"
            )
            self.mk_swatch.setToolTip("颜色格式无效：应填 6 位 RRGGBB 或 8 位 RRGGBBAA 十六进制")
        else:
            r, g, b, a = rgba
            self.mk_swatch.setStyleSheet(
                f"background: rgba({r},{g},{b},{a / 255.0:.3f});"
                f"border:1px solid {T.BORDER_HI}; border-radius:5px;"
            )
            self.mk_swatch.setToolTip(f"RGBA {r}, {g}, {b}, {a}（{exp_cfg.format_rgba(r, g, b, a)}）")

    def _pick_color(self) -> None:
        rgba = exp_cfg.parse_rgba(self.mk_color.text()) or (251, 252, 254, 255)
        r, g, b, a = rgba
        col = QColorDialog.getColor(QColor(r, g, b, a), self, "选择分类颜色",
                                    QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if not col.isValid():
            return
        self.mk_color.setText(exp_cfg.format_rgba(col.red(), col.green(), col.blue(), col.alpha()))

    def _mk_items_list(self) -> list:
        if self._doc is None:
            return []
        items = self._doc.data.get("Items")
        return items if isinstance(items, list) else []

    def _on_mk_search(self, _text: str) -> None:
        if self._loading:
            return
        self._rebuild_mk_table()

    def _rebuild_mk_table(self) -> None:
        prev = self._loading
        self._loading = True
        try:
            tbl = self.mk_table
            doc = self._doc
            if doc is None or doc.kind != exp_cfg.MARKET:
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
        finally:
            self._loading = prev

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
        if self._doc is None or self._doc.kind != exp_cfg.MARKET:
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
        self._doc.data["Items"] = items
        self._rebuild_mk_table()
        try:
            self._select_mk_master(len(items) - 1)
        except Exception:  # noqa: BLE001
            pass
        self._update_status()

    def _edit_mk_item(self, row: int | None = None) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.MARKET:
            return
        if row is None:
            row = self.mk_table.currentRow()
        if row < 0 or row >= len(self._mk_rows):
            self.win.log("先在商品表里选中（或双击）一件商品再编辑", "warn")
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
        self._doc.data["Items"] = items
        self._rebuild_mk_table()
        self._select_mk_master(idx)
        self._update_status()

    def _del_mk_items(self) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.MARKET:
            return
        sel = self._selected_mk_masters()
        if not sel:
            self.win.log("先在商品表里选中要删除的行（可按住 Ctrl / Shift 多选）", "warn")
            return
        ans = QMessageBox.question(
            self, "删除商品",
            f"从「{self._doc.name}」里删除选中的 {len(sel)} 件商品？\n（保存后才写盘）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        drop = set(sel)
        items = [it for i, it in enumerate(self._mk_items_list()) if i not in drop]
        self._doc.data["Items"] = items
        self._rebuild_mk_table()
        self._update_status()
        self.win.log(f"已删除 {len(sel)} 件商品（未保存）", "info")

    def _batch_mk_price(self) -> None:
        if self._doc is None or self._doc.kind != exp_cfg.MARKET:
            return
        sel = self._selected_mk_masters()
        if not sel:
            self.win.log("先在商品表里选中要调价的商品（可按住 Ctrl / Shift 多选）", "warn")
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
        self._doc.data["Items"] = items
        self._rebuild_mk_table()
        for idx in sel:
            self._select_mk_master(idx) if len(sel) == 1 else None
        self._update_status()
        if changed:
            self.win.log(f"批量调价：{len(sel)} 件商品，改动 {changed} 处（未保存）", "info")
        else:
            self.win.log("批量调价：没有数值发生变化", "dim")
