"""「自定义装备设置」面板：左侧文件列表 + 右侧**槽位卡片** + 中文解读 / JSON。

它在 2026-11-10 从「地图配置」的独立功能行**并进 cfggameplay 编辑**，
作为 cfggameplay 模式栏的第三个栏位（文档模式 / 可视化模式 / 自定义装备设置）：

- 前两个栏位改的是 ``cfggameplay.json``；
- 这个栏位改的是 ``SpawnGear/*.json`` 里的一份出生装备预设 ——
  左边的列表就是 ``SpawnGear`` 目录，点哪个就编辑哪个；
- 「＋ 新建」在列表下方就地输入文件名，回车即在磁盘上生成一份模板 JSON
  并登记到 ``PlayerData.spawnGearPresetFiles``，随后直接进入编辑。

为什么是「卡片」而不是表格（2026-11-10 晚 用户反馈「看不懂」后重做）
--------------------------------------------------------------------
一张卡片 = 一个身体插槽，卡片里的每一行 = **一件候选物品**，
这正是官方 ``attachmentSlotItemSets[i].discreteItemSets`` 的结构：
每个插槽可以有多个候选，服务器按 ``spawnWeight`` 抽一件穿上。
旧版一行只显示第一个候选、且没有权重/耐久/数量，所以看起来「莫名其妙」。

界面三块（从上到下）：

1. 装备目录行，**右端是三个只读视图的切换**：``装备卡片 | 中文解读 | JSON 预览``；
2. 主区（``self.view``，一个 QStackedWidget）：
   - **装备卡片**（默认）：插槽卡片 + 随身物品卡片，每张卡片都能加/删候选。
     视口够宽（≥1000px）时自动排**两列**，窄了退回一列（`_pick_cols` / `_grid`）；
   - **中文解读**：``equip_ops.describe`` 的白话全文，占满整块高度；
   - **JSON 预览**：只读原文，占满整块高度。

★ 2026-11-10 深夜（用户反馈「中文解读和 json 那条有点碍事」）：
  原来底部固定 128px 的「中文解读 / JSON 代码」页签条**整条删掉**，
  改成跟卡片共用主区的三个平级视图 —— 卡片能一屏多放两行，
  解读和 JSON 也从 128px 的小窗变成整块高度。切换不丢改动（数据只在 ``self._data``）。

★ 这个栏位**没有**「创建自定义初始装备」按钮（用户明确：建预设走左下「＋ 新建」，
  一键建档按钮只属于文档模式 / 可视化模式）。目录不存在时「＋ 新建」会顺手建目录。

★ 顶部**没有**单独的「这份文件是什么」说明块 —— 那句白话就是「中文解读」的第一段。

写盘纪律与其它页一致：这里只把改动回灌给配置页的编辑器，
点「保存」才真正落盘（写前留 ``.bak``）。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import equip_ops as E
from . import theme as T
from .utils import open_in_explorer
from .widgets import Btn, TabStrip

DEFAULT_NEW = "NewPreset"
FIELD_H = 22          # 紧凑输入框高度（配合 theme 里的 #gpInput）
TAG_W = 30            # 「物品 / 权重 / 耐久」小标签宽度
SPIN_W = 58

# 主区三个平级视图（顺序 == self.view 的索引 == self.view_tabs 的顺序）
VIEW_CARDS = "装备卡片"
VIEW_DESC = "中文解读"
VIEW_CODE = "JSON 预览"
VIEW_LABELS = (VIEW_CARDS, VIEW_DESC, VIEW_CODE)

# 文件名清洗放在纯逻辑层（equip_ops），这里保留同名别名方便调用与自检
clean_name = E.clean_name


class EquipPage(QWidget):
    """出生装备预设的可视化编辑器（左列表 / 右卡片）。"""

    textReady = Signal(str)        # 改动 → 新的整份 JSON 文本
    notice = Signal(str, str)      # (级别, 文本)
    fileChosen = Signal(str)       # 左侧换了一份预设文件（文件名）
    newAsked = Signal(str)         # 请求新建一份命名预设（已清洗的文件名）

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mission: Path | None = None
        self._text = ""
        self._data: dict = {}
        self._building = False
        self._cfg_ok: bool | None = None
        self._file = E.EQUIP_FILE
        self.cards: list[QWidget] = []        # 插槽卡片（自检按数量断言）
        self.cargo_cards: list[QWidget] = []  # 随身物品卡片

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        root.addWidget(self._build_files())
        root.addWidget(self._build_editor(), 1)

        self.set_mission(None)

    # ================================================================ 左栏
    def _build_files(self) -> QWidget:
        """左栏：SpawnGear 目录里的预设文件 + 新建。"""
        box = QFrame()
        box.setObjectName("eqFiles")
        box.setStyleSheet(
            f"QFrame#eqFiles{{background:{T.PANEL};border:1px solid {T.BORDER};"
            f"border-radius:3px;}}")
        box.setFixedWidth(196)

        v = QVBoxLayout(box)
        v.setContentsMargins(8, 7, 8, 8)
        v.setSpacing(5)

        title = QLabel("装备文件")
        title.setFont(T.disp_font(9))
        title.setStyleSheet(f"color:{T.ACCENT};border:0;")
        sub = QLabel(E.EQUIP_DIR + "/*.json")
        sub.setFont(T.mono_font(8))
        sub.setStyleSheet(f"color:{T.MUTED};border:0;")
        v.addWidget(title)
        v.addWidget(sub)

        self.files = QListWidget()
        self.files.setObjectName("funcList")
        self.files.setFont(T.mono_font(9))
        self.files.setSpacing(0)
        self.files.currentItemChanged.connect(self._on_file_row)
        v.addWidget(self.files, 1)

        self.btn_new = Btn("＋ 新建", "mini")
        self.btn_new.setFixedHeight(22)
        self.btn_new.setToolTip("在 SpawnGear 里新建一份预设 JSON（会登记到 cfggameplay.json）")
        self.btn_new.clicked.connect(self._ask_new)
        v.addWidget(self.btn_new)

        # 内联命名行：点「新建」后才出现，回车即确认（不弹对话框）
        self.name_row = QWidget()
        nr = QHBoxLayout(self.name_row)
        nr.setContentsMargins(0, 0, 0, 0)
        nr.setSpacing(4)
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("gpInput")
        self.name_edit.setFixedHeight(FIELD_H)
        self.name_edit.setPlaceholderText("预设文件名")
        self.name_edit.returnPressed.connect(self.confirm_new)
        self.btn_name_ok = Btn("确定", "mini")
        self.btn_name_ok.setFixedSize(40, FIELD_H)
        self.btn_name_ok.clicked.connect(self.confirm_new)
        nr.addWidget(self.name_edit, 1)
        nr.addWidget(self.btn_name_ok)
        self.name_row.setVisible(False)
        v.addWidget(self.name_row)

        self.btn_open = Btn("打开目录", "mini")
        self.btn_open.setFixedHeight(22)
        self.btn_open.setToolTip("在资源管理器里打开 SpawnGear 目录")
        self.btn_open.clicked.connect(self._open_dir)
        v.addWidget(self.btn_open)
        return box

    # ================================================================ 右栏
    def _build_editor(self) -> QWidget:
        right = QWidget()
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # -- 装备目录行 -------------------------------------------------
        self.dir_box = QFrame()
        self.dir_box.setObjectName("eqDir")
        self.dir_box.setStyleSheet(
            f"QFrame#eqDir{{background:{T.PANEL};border:1px solid {T.BORDER};border-radius:3px;}}")
        dh = QHBoxLayout(self.dir_box)
        dh.setContentsMargins(9, 4, 9, 4)
        dh.setSpacing(8)
        key = QLabel("装备目录")
        key.setFont(T.mono_font(8))
        key.setStyleSheet(f"color:{T.MUTED};border:0;")
        self.dir_label = QLabel("—")
        self.dir_label.setObjectName("eqDirVal")
        self.dir_label.setFont(T.mono_font(8))
        self.dir_label.setStyleSheet(f"color:{T.TEXT_DIM};border:0;")
        self.dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # 目录行右边多了三个视图按钮，窄窗口长路径会被硬切 → 按自身宽度中间省略
        self.dir_label.setMinimumWidth(70)
        self.dir_label.installEventFilter(self)
        self._dir_full = ""

        # 右端：卡片 / 中文解读 / JSON 预览（三选一，只换显示，不动数据）
        self.view_tabs = TabStrip(
            [VIEW_CARDS, VIEW_DESC, VIEW_CODE], "subtab", stretch=False)
        self.view_tabs.setStyleSheet(
            "#subTabs{background:transparent;}"
            "QPushButton#subTab{padding:3px 11px;}")
        self.view_tabs.setToolTip(
            "装备卡片：按身体部位编辑\n"
            "中文解读：整份文件的逐段白话\n"
            "JSON 预览：磁盘上这份文件的原文（只读）")
        self.view_tabs.currentChanged.connect(self._on_view_tab)
        dh.addWidget(key)
        dh.addWidget(self.dir_label, 1)
        dh.addWidget(self.view_tabs)
        lay.addWidget(self.dir_box)

        self.state = QLabel("—")
        self.state.setObjectName("eqState")
        self.state.setWordWrap(True)
        self.state.setFont(T.mono_font(8))
        self.state.setStyleSheet(f"color:{T.MUTED};")
        lay.addWidget(self.state)

        # -- 预设本身（名称 / 权重） ------------------------------------
        info = QFrame()
        info.setObjectName("eqInfo")
        info.setStyleSheet(
            f"QFrame#eqInfo{{background:{T.PANEL_ALT};border:1px solid {T.BORDER};border-radius:3px;}}")
        ih = QHBoxLayout(info)
        ih.setContentsMargins(9, 5, 9, 5)
        ih.setSpacing(8)
        file_key = QLabel("当前文件")
        file_key.setFont(T.mono_font(9))
        file_key.setStyleSheet(f"color:{T.MUTED};border:0;")
        self.file_label = QLabel("—")
        self.file_label.setFont(T.mono_font(9))
        self.file_label.setStyleSheet(f"color:{T.ACCENT};border:0;")
        name_key = QLabel("套装名称")
        name_key.setFont(T.mono_font(9))
        name_key.setStyleSheet(f"color:{T.MUTED};border:0;")
        name_key.setToolTip(E.FIELD_NOTES["name"])
        self.f_name = QLineEdit()
        self.f_name.setObjectName("gpInput")
        self.f_name.setFixedHeight(FIELD_H)
        self.f_name.setPlaceholderText("只用于自己辨认，玩家看不到")
        self.f_name.setToolTip(E.FIELD_NOTES["name"])
        self.f_name.textEdited.connect(self._on_name)
        weight_key = QLabel("生成权重")
        weight_key.setFont(T.mono_font(9))
        weight_key.setStyleSheet(f"color:{T.MUTED};border:0;")
        weight_key.setToolTip(E.FIELD_NOTES["spawnWeight"])
        self.f_weight = QSpinBox()
        self.f_weight.setObjectName("gpInput")
        self.f_weight.setRange(1, 999)
        self.f_weight.setFixedSize(72, FIELD_H)
        self.f_weight.setToolTip(E.FIELD_NOTES["spawnWeight"])
        self.f_weight.valueChanged.connect(self._on_weight)
        self.slot_count = QLabel("—")
        self.slot_count.setFont(T.mono_font(8))
        self.slot_count.setStyleSheet(f"color:{T.MUTED};border:0;")
        ih.addWidget(file_key)
        ih.addWidget(self.file_label)
        ih.addSpacing(10)
        ih.addWidget(name_key)
        ih.addWidget(self.f_name, 1)
        ih.addWidget(weight_key)
        ih.addWidget(self.f_weight)
        ih.addWidget(self.slot_count)
        lay.addWidget(info)

        # -- 滚动区：插槽卡片 + 随身物品卡片 ----------------------------
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("eqScroll")
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.body_lay = QVBoxLayout(body)
        self.body_lay.setContentsMargins(0, 0, 6, 0)
        self.body_lay.setSpacing(7)
        self.body_lay.addStretch(1)
        self.scroll.setWidget(body)
        self._cols = 1          # 当前列数（resizeEvent 里跨阈值才重建）
        # 滚动区先进 self.view（下面建），不直接挂到 lay 上

        # -- 主区：卡片 / 中文解读 / JSON 预览（三选一，共用整块高度） ----
        self.desc = QPlainTextEdit()
        self.desc.setObjectName("docEditor")
        self.desc.setReadOnly(True)
        self.desc.setFont(T.mono_font(9))
        self.desc.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.code = QPlainTextEdit()
        self.code.setObjectName("docEditor")
        self.code.setReadOnly(True)
        self.code.setFont(T.mono_font(9))
        self.code.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        self.view = QStackedWidget()
        self.view.addWidget(self.scroll)
        self.view.addWidget(self.desc)
        self.view.addWidget(self.code)
        lay.addWidget(self.view, 1)
        return right

    # -- 小工具 -------------------------------------------------------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """目录标签自己的宽度一变就重算省略位置（窄窗口下用 … 代替中段）。"""
        if obj is getattr(self, "dir_label", None) and \
                event.type() == QEvent.Type.Resize:
            self._fit_dir()
        return super().eventFilter(obj, event)

    def _fit_dir(self) -> None:
        full = getattr(self, "_dir_full", "")
        if not full:
            return
        fm = QFontMetrics(self.dir_label.font())
        width = max(60, self.dir_label.width())
        self.dir_label.setText(
            fm.elidedText(full, Qt.TextElideMode.ElideMiddle, width))

    @staticmethod
    def _tag(text: str, tip: str = "") -> QLabel:
        lab = QLabel(text)
        lab.setFont(T.mono_font(8))
        lab.setFixedWidth(TAG_W)
        lab.setStyleSheet(f"color:{T.MUTED};")
        if tip:
            lab.setToolTip(tip)
        return lab

    @staticmethod
    def _section(title: str, hint: str, buttons: list[Btn]) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 1, 0, 0)
        h.setSpacing(6)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        top = QLabel(title)
        top.setFont(T.disp_font(9))
        top.setStyleSheet(f"color:{T.ACCENT};")
        sub = QLabel(hint)
        sub.setFont(T.mono_font(8))
        sub.setStyleSheet(f"color:{T.MUTED};")
        col.addWidget(top)
        col.addWidget(sub)
        h.addLayout(col)
        h.addStretch(1)
        for b in buttons:
            h.addWidget(b)
        return w

    @staticmethod
    def _clear(lay: QVBoxLayout) -> None:
        """清空布局里的控件（重建卡片时用）。最后那个 stretch 保留。"""
        while lay.count() > 1:
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _spin_f(self, value: float, tip: str) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setObjectName("gpInput")
        sp.setRange(0.0, 1.0)
        sp.setDecimals(2)
        sp.setSingleStep(0.05)
        sp.setValue(value)
        sp.setFixedSize(SPIN_W, FIELD_H)
        sp.setToolTip(tip)
        return sp

    # ================================================================ 上下文
    def set_mission(self, mission: Path | None, cfg_path: str | None = None) -> None:
        self._mission = Path(mission) if mission else None
        if cfg_path is not None:
            self._cfg_ok = E.gameplay_enabled(cfg_path)
        self.refresh_status()

    def set_context(self, mission: Path | None, text: str, current: str = "") -> None:
        """载入预设文本（内容没变就不重建卡片）。"""
        if mission is not None:
            self._mission = Path(mission)
        if current:
            self._file = current
        self.file_label.setText(self._file or "—")
        if text == self._text and (self._data or not text):
            self.refresh_status()
            return
        self._text = text
        self._rebuild(text)

    def current_text(self) -> str:
        return self._text

    def current_file(self) -> str:
        return self._file

    def has_data(self) -> bool:
        return bool(self._data)

    def card_count(self) -> int:
        return len(self.cards)

    def cargo_count(self) -> int:
        return len(self.cargo_cards)

    def describe_text(self) -> str:
        return self.desc.toPlainText()

    # ================================================================ 状态
    def refresh_status(self) -> None:
        mission = self._mission
        if mission is None:
            self._dir_full = ""
            self.dir_label.setText("未读取到地图目录")
            self.state.setText("先在设置里指定开服脚本目录，地图目录才能定位。")
            self.state.setStyleSheet(f"color:{T.WARN};")
            self.btn_open.setEnabled(False)
            self.btn_new.setEnabled(False)
            self._fill_files([])
            return

        info = E.status(mission)
        self._dir_full = info["dir"]
        self.dir_label.setToolTip(info["dir"])
        self.dir_label.setText(info["dir"])
        self._fit_dir()
        self.btn_open.setEnabled(info["dir_exists"])
        # ★ 目录不存在也能点「＋ 新建」：create_preset 会顺手把 SpawnGear 建出来
        self.btn_new.setEnabled(True)

        parts: list[str] = []
        if not info["dir_exists"]:
            parts.append("目录还没创建 · 点左下「＋ 新建」会自动建目录并登记到 cfggameplay.json")
            color = T.WARN
        elif not info["files"]:
            parts.append("目录是空的 · 点左下「＋ 新建」写一份模板预设")
            color = T.WARN
        else:
            parts.append(f"{len(info['files'])} 个预设文件")
            reg = info["registered"]
            parts.append("已登记 " + ("、".join(reg) if reg else "0 个"))
            if info["unregistered"]:
                parts.append("未登记：" + "、".join(info["unregistered"]))
                color = T.WARN
            else:
                color = T.ACCENT
        if info["error"]:
            parts.append("⚠ " + info["error"])
            color = T.WARN
        if self._cfg_ok is False:
            parts.append("⚠ serverDZ.cfg 里 enableCfgGameplayFile = 0，"
                         "cfggameplay.json 整份都不会被读取，出生装备不会生效")
            color = T.WARN
        self.state.setText("  ·  ".join(parts))
        self.state.setStyleSheet(f"color:{color};")
        self._fill_files(info["files"])

    def _fill_files(self, names: list[str]) -> None:
        """左侧列表：SpawnGear 里**真实存在**的预设文件（不凭空补当前名字）。"""
        rows = list(names)
        self.files.blockSignals(True)
        self.files.clear()
        for name in rows:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFont(T.mono_font(9, name == self._file))
            item.setSizeHint(QSize(0, 23))
            if name == self._file:
                item.setForeground(QColor(T.ACCENT))
            self.files.addItem(item)
        if self._file:
            for i in range(self.files.count()):
                if self.files.item(i).text() == self._file:
                    self.files.setCurrentRow(i)
                    break
        self.files.blockSignals(False)

    def _on_file_row(self, cur: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if self._building or cur is None:
            return
        name = str(cur.data(Qt.ItemDataRole.UserRole) or cur.text())
        if not name or name == self._file:
            return
        self.fileChosen.emit(name)

    # ================================================================ 新建
    def _ask_new(self) -> None:
        if self._mission is None:
            self.notice.emit("warn", "还没有地图目录，先设置开服脚本目录")
            return
        # 目录不存在也允许：确认后会由 equip_ops.create_preset 顺手建目录
        self.name_row.setVisible(True)
        taken = {self.files.item(i).text().lower() for i in range(self.files.count())}
        name = DEFAULT_NEW
        n = 1
        while f"{name}.json".lower() in taken:
            n += 1
            name = f"{DEFAULT_NEW}{n}"
        self.name_edit.setText(name + ".json")
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def confirm_new(self) -> None:
        """回车 / 点确定：清洗文件名后交给配置页创建（重名会被拒绝）。"""
        name = clean_name(self.name_edit.text())
        if not name:
            self.notice.emit("warn", "文件名不能为空，也不能包含 / \\ : * ? \" < > |")
            return
        taken = {self.files.item(i).text().lower() for i in range(self.files.count())}
        if name.lower() in taken:
            self.notice.emit("warn", f"{name} 已经存在，换一个名字")
            return
        self.name_row.setVisible(False)
        self.newAsked.emit(name)

    def hide_name_row(self) -> None:
        self.name_row.setVisible(False)

    # ================================================================ 重建
    def _rebuild(self, text: str) -> None:
        data, err = E.parse_text(text)
        self._building = True
        self._data = data or {}
        self.cards = []
        self.cargo_cards = []
        self.file_label.setText(self._file or "—")
        self._clear(self.body_lay)

        if data is None:
            self.f_name.setText("")
            self.slot_count.setText("—")
            self.code.setPlainText(text)
            self.desc.setPlainText(f"这个文件还不能解读：{err}\n请切「文档模式」修好 JSON。")
            self.state.setText(f"这个文件还不能可视化编辑：{err}（请切「文档模式」修 JSON）")
            self.state.setStyleSheet(f"color:{T.WARN};")
            self._building = False
            return

        self.f_name.blockSignals(True)
        self.f_name.setText(E.preset_name(data))
        self.f_name.blockSignals(False)
        self.f_weight.blockSignals(True)
        self.f_weight.setValue(E.preset_weight(data))
        self.f_weight.blockSignals(False)

        cols = self._pick_cols()
        self._cols = cols

        # -- 身上装备 ---------------------------------------------------
        btn_add_slot = Btn("＋ 加插槽", "mini")
        btn_add_slot.setFixedHeight(22)
        btn_add_slot.setToolTip("增加一个身体插槽（默认挑一个还没用过的）")
        btn_add_slot.clicked.connect(self._add_slot)
        self._add_block(self._section(
            "身上装备（插槽）", "一张卡片 = 一个挂点；卡片里每行 = 一件候选物品，按权重抽一件",
            [btn_add_slot]))

        slot_views = E.slots(data)
        for slot in slot_views:
            self.cards.append(self._slot_card(slot))
        if slot_views:
            self._add_block(self._grid(self.cards, cols))
        else:
            self._add_block(self._empty_hint("还没有任何插槽 —— 出生时身上是空的"))

        # -- 随身物品 ---------------------------------------------------
        btn_add_cargo = Btn("＋ 加一组随身物品", "mini")
        btn_add_cargo.setFixedHeight(22)
        btn_add_cargo.setToolTip("增加一组随身物品（这一组里的物品会一起生成）")
        btn_add_cargo.clicked.connect(self._add_cargo)
        self._add_block(self._section(
            "随身物品（背包 / 口袋）", "一组里的物品会一起带上；权重决定同时出几组",
            [btn_add_cargo]))

        cargo_views = E.cargo(data)
        for group in cargo_views:
            self.cargo_cards.append(self._cargo_card(group))
        if cargo_views:
            self._add_block(self._grid(self.cargo_cards, cols))
        else:
            self._add_block(self._empty_hint("没有随身物品 —— 玩家出生时口袋是空的"))

        self.slot_count.setText(
            f"{len(slot_views)} 个插槽 / {len(cargo_views)} 组随身物品")
        self.code.setPlainText(text if text.strip() else E.dumps(data))
        self.desc.setPlainText(E.describe(data))
        self._building = False
        self.refresh_status()

    def _add_block(self, w: QWidget) -> None:
        """往滚动区末尾（stretch 之前）追加一块。"""
        self.body_lay.insertWidget(self.body_lay.count() - 1, w)

    def _pick_cols(self) -> int:
        """宽了就两列（像参考工具的 grid），窄了退回一列，别把控件挤坏。

        ★ 用 ``self.view`` 的宽度而不是滚动区视口 —— 停在「中文解读 / JSON 预览」
          时滚动区是隐藏的，视口尺寸会停在切走前那一刻，拿它判断会算错。
        """
        w = self.view.width() if hasattr(self, "view") else 0
        if w <= 0:
            w = self.scroll.viewport().width() if hasattr(self, "scroll") else 0
        return 2 if w >= 1000 else 1

    @staticmethod
    def _grid(cards: list[QWidget], cols: int) -> QWidget:
        box = QWidget()
        g = QGridLayout(box)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(7)
        for i, card in enumerate(cards):
            g.addWidget(card, i // cols, i % cols)
        for c in range(cols):
            g.setColumnStretch(c, 1)
        return box

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self._data:
            return
        if self._pick_cols() != getattr(self, "_cols", 1):
            self._rebuild(self._text or E.dumps(self._data))

    @staticmethod
    def _empty_hint(text: str) -> QWidget:
        lab = QLabel(text)
        lab.setFont(T.mono_font(8))
        lab.setStyleSheet(f"color:{T.MUTED};padding:6px 9px;")
        return lab

    # -- 插槽卡片 -----------------------------------------------------
    def _slot_card(self, slot: E.SlotView) -> QWidget:
        card = QFrame()
        card.setObjectName("eqCard")
        card.setStyleSheet(
            f"QFrame#eqCard{{background:{T.PANEL};border:1px solid {T.BORDER};border-radius:3px;}}")
        v = QVBoxLayout(card)
        v.setContentsMargins(9, 2, 9, 4)
        v.setSpacing(2)

        head = QHBoxLayout()
        head.setSpacing(6)
        combo = QComboBox()
        combo.setObjectName("gpInput")
        for code, label in E.SLOT_LABELS.items():
            combo.addItem(label, code)
        idx = combo.findData(slot.slot)
        if idx < 0:      # 文件里出现了面板没收录的插槽名：原样保留，别偷偷改掉
            combo.addItem(slot.slot or "（未命名）", slot.slot)
            idx = combo.count() - 1
        combo.setCurrentIndex(max(0, idx))
        combo.setFixedWidth(126)
        combo.setToolTip(E.FIELD_NOTES["slotName"] + "\n\n★ 只改「插到哪个挂点」，"
                         "不动物品本身；面板没收录的插槽名会原样保留。")
        combo.currentIndexChanged.connect(
            lambda _i, s=slot.index, c=combo: self._on_slot_combo(s, c))
        head.addWidget(combo)

        n = len([c for c in slot.candidates if c.item.strip()])
        code_txt = slot.slot or "未命名"
        badge = QLabel(f"{code_txt} · " + ("不生成装备" if n == 0 else f"{n} 件候选"))
        badge.setFont(T.mono_font(8))
        badge.setStyleSheet(f"color:{T.WARN if n == 0 else T.MUTED};")
        head.addWidget(badge)
        head.addStretch(1)

        btn_add = Btn("＋ 加一件候选", "mini")
        btn_add.setFixedHeight(22)
        btn_add.setToolTip("同一个插槽可以有多件候选，服务器按权重抽一件")
        btn_add.clicked.connect(lambda _=False, s=slot.index: self._add_cand(s))
        btn_del = Btn("－ 删除插槽", "mini")
        btn_del.setFixedHeight(22)
        btn_del.setToolTip("整张卡片删掉 = 玩家出生时这里不穿东西")
        btn_del.clicked.connect(lambda _=False, s=slot.index: self._del_slot(s))
        head.addWidget(btn_add)
        head.addWidget(btn_del)
        v.addLayout(head)

        if not slot.candidates:
            v.addWidget(self._empty_hint("没有候选物品 —— 这个插槽会被跳过"))
        for cand in slot.candidates:
            v.addWidget(self._cand_row(slot.index, cand))
        return card

    def _cand_row(self, slot_index: int, cand: E.CandidateView) -> QWidget:
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 1, 0, 1)
        v.setSpacing(3)

        # 第一行：物品类名 + 权重 + 删除
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        edit = QLineEdit(cand.item)
        edit.setObjectName("gpInput")
        edit.setFixedHeight(FIELD_H)
        edit.setPlaceholderText("物品类名，例如 AK101（留空 = 这件不生成）")
        edit.setToolTip(E.FIELD_NOTES["itemType"])
        edit.textEdited.connect(
            lambda t, s=slot_index, c=cand.index: self._set_cand(s, c, item=t))
        row1.addWidget(self._tag("物品", E.FIELD_NOTES["itemType"]))
        row1.addWidget(edit, 1)

        row1.addWidget(self._tag("权重", E.FIELD_NOTES["spawnWeight"]))
        sp_w = QSpinBox()
        sp_w.setObjectName("gpInput")
        sp_w.setRange(1, 999)
        sp_w.setValue(cand.weight)
        sp_w.setFixedSize(SPIN_W, FIELD_H)
        sp_w.setToolTip(E.FIELD_NOTES["spawnWeight"])
        sp_w.valueChanged.connect(
            lambda val, s=slot_index, c=cand.index: self._set_cand(s, c, weight=int(val)))
        row1.addWidget(sp_w)

        btn_del = Btn("✕", "mini")
        btn_del.setFixedSize(22, FIELD_H)
        btn_del.setToolTip("删掉这件候选（插槽里一件都不剩时，这个插槽就不生成装备）")
        btn_del.clicked.connect(
            lambda _=False, s=slot_index, c=cand.index: self._del_cand(s, c))
        row1.addWidget(btn_del)
        v.addLayout(row1)

        # 第二行：耐久 / 数量 / 配件
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)

        row2.addWidget(self._tag("耐久", E.FIELD_NOTES["attributes"] + "\n耐久：1 = 全新"))
        sp_hl = self._spin_f(cand.health[0], E.FIELD_NOTES["healthMin"])
        sp_hh = self._spin_f(cand.health[1], E.FIELD_NOTES["healthMax"])
        sp_hl.valueChanged.connect(
            lambda val, s=slot_index, c=cand.index, o=sp_hh:
            self._set_cand(s, c, health=(float(val), o.value())))
        sp_hh.valueChanged.connect(
            lambda val, s=slot_index, c=cand.index, o=sp_hl:
            self._set_cand(s, c, health=(o.value(), float(val))))
        row2.addWidget(sp_hl)
        row2.addWidget(self._dash())
        row2.addWidget(sp_hh)

        row2.addWidget(self._tag("数量", E.FIELD_NOTES["attributes"] + "\n数量比例：1 = 满"))
        sp_ql = self._spin_f(cand.quantity[0], E.FIELD_NOTES["quantityMin"])
        sp_qh = self._spin_f(cand.quantity[1], E.FIELD_NOTES["quantityMax"])
        sp_ql.valueChanged.connect(
            lambda val, s=slot_index, c=cand.index, o=sp_qh:
            self._set_cand(s, c, quantity=(float(val), o.value())))
        sp_qh.valueChanged.connect(
            lambda val, s=slot_index, c=cand.index, o=sp_ql:
            self._set_cand(s, c, quantity=(o.value(), float(val))))
        row2.addWidget(sp_ql)
        row2.addWidget(self._dash())
        row2.addWidget(sp_qh)

        row2.addWidget(self._tag("配件", E.FIELD_NOTES["simpleChildrenTypes"]))
        edit_ch = QLineEdit(E.join_items(cand.children))
        edit_ch.setObjectName("gpInput")
        edit_ch.setFixedHeight(FIELD_H)
        edit_ch.setPlaceholderText("这件物品自带的配件类名，逗号分隔，可留空")
        tip = E.FIELD_NOTES["simpleChildrenTypes"]
        if cand.complex_children:
            tip += "\n\n这件还有复杂子物品（只读，改请用文档模式）：\n" + \
                   "\n".join(cand.complex_children)
        edit_ch.setToolTip(tip)
        edit_ch.textEdited.connect(
            lambda t, s=slot_index, c=cand.index:
            self._set_cand(s, c, children=E.split_items(t)))
        row2.addWidget(edit_ch, 1)
        v.addLayout(row2)
        return wrap

    @staticmethod
    def _dash() -> QLabel:
        lab = QLabel("~")
        lab.setFont(T.mono_font(8))
        lab.setStyleSheet(f"color:{T.MUTED};")
        lab.setFixedWidth(8)
        return lab

    # -- 随身物品卡片 -------------------------------------------------
    def _cargo_card(self, group: E.CargoView) -> QWidget:
        card = QFrame()
        card.setObjectName("eqCard")
        card.setStyleSheet(
            f"QFrame#eqCard{{background:{T.PANEL};border:1px solid {T.BORDER};border-radius:3px;}}")
        v = QVBoxLayout(card)
        v.setContentsMargins(9, 2, 9, 4)
        v.setSpacing(2)

        head = QHBoxLayout()
        head.setSpacing(6)
        edit = QLineEdit(group.name)
        edit.setObjectName("gpInput")
        edit.setFixedHeight(FIELD_H)
        edit.setFixedWidth(150)
        edit.setPlaceholderText("这一组的名字")
        edit.setToolTip("分组名字：只在配置里区分用，随便起")
        edit.textEdited.connect(
            lambda t, i=group.index: self._set_cargo(i, name=t))
        head.addWidget(edit)

        head.addWidget(self._tag("权重", E.FIELD_NOTES["spawnWeight"]))
        sp_w = QSpinBox()
        sp_w.setObjectName("gpInput")
        sp_w.setRange(1, 999)
        sp_w.setValue(group.weight)
        sp_w.setFixedSize(SPIN_W, FIELD_H)
        sp_w.setToolTip(E.FIELD_NOTES["spawnWeight"])
        sp_w.valueChanged.connect(
            lambda val, i=group.index: self._set_cargo(i, weight=int(val)))
        head.addWidget(sp_w)
        head.addStretch(1)

        btn_del = Btn("－ 删除这一组", "mini")
        btn_del.setFixedHeight(22)
        btn_del.clicked.connect(lambda _=False, i=group.index: self._del_cargo(i))
        head.addWidget(btn_del)
        v.addLayout(head)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        edit_items = QLineEdit(E.join_items(group.simple))
        edit_items.setObjectName("gpInput")
        edit_items.setFixedHeight(FIELD_H)
        edit_items.setPlaceholderText("一起带上的物品类名，逗号分隔，例如 Apple, BandageDressing")
        edit_items.setToolTip(E.FIELD_NOTES["simpleChildrenTypes"])
        edit_items.textEdited.connect(
            lambda t, i=group.index: self._set_cargo(i, items=E.split_items(t)))
        row.addWidget(self._tag("物品", E.FIELD_NOTES["simpleChildrenTypes"]))
        row.addWidget(edit_items, 1)
        v.addLayout(row)

        if group.extra:
            more = QLabel("另有复杂物品（只读）：" + "、".join(group.extra))
            more.setFont(T.mono_font(8))
            more.setStyleSheet(f"color:{T.MUTED};")
            more.setWordWrap(True)
            more.setToolTip("这些是带独立属性和配件的物品，本面板不改，需要时切「文档模式」")
            v.addWidget(more)
        return card

    # ================================================================ 编辑
    def _set_cand(self, slot_index: int, cand_index: int, **kwargs) -> None:
        if self._building or not self._data:
            return
        E.set_candidate(self._data, slot_index, cand_index, **kwargs)
        self._commit()

    def _del_cand(self, slot_index: int, cand_index: int) -> None:
        if not self._data:
            return
        E.remove_candidate(self._data, slot_index, cand_index)
        self._apply()

    def _add_cand(self, slot_index: int) -> None:
        if not self._data:
            self.notice.emit("warn", "左边还没有可编辑的预设：先点左下「＋ 新建」生成一份")
            return
        E.add_candidate(self._data, slot_index)
        self._apply()

    def _on_slot_combo(self, slot_index: int, combo: QComboBox) -> None:
        if self._building or not self._data:
            return
        E.set_slot(self._data, slot_index, code=str(combo.currentData() or ""))
        self._apply()      # 卡片头要跟着换名字 → 整体重建最省心
        self.notice.emit("info", f"插槽已改为 {combo.currentText()}")

    def _add_slot(self) -> None:
        if not self._data:
            self.notice.emit("warn", "左边还没有可编辑的预设：先点左下「＋ 新建」生成一份")
            return
        used = {s.slot for s in E.slots(self._data)}
        code = next((c for c in E.SLOT_CODES if c not in used), "Body")
        E.add_slot(self._data, code)
        self._apply()

    def _del_slot(self, slot_index: int) -> None:
        if not self._data:
            return
        view = next((s for s in E.slots(self._data) if s.index == slot_index), None)
        E.remove_slot(self._data, slot_index)
        self._apply()
        if view is not None:
            self.notice.emit("info", f"已删除插槽 {view.label}")

    def _add_cargo(self) -> None:
        if not self._data:
            self.notice.emit("warn", "左边还没有可编辑的预设：先点左下「＋ 新建」生成一份")
            return
        E.add_cargo(self._data, "随身物品", [])
        self._apply()

    def _del_cargo(self, group_index: int) -> None:
        if not self._data:
            return
        E.remove_cargo(self._data, group_index)
        self._apply()

    def _set_cargo(self, group_index: int, **kwargs) -> None:
        if self._building or not self._data:
            return
        E.set_cargo(self._data, group_index, **kwargs)
        self._commit()

    def _on_name(self, text: str) -> None:
        if self._building or not self._data:
            return
        E.set_preset_name(self._data, text.strip())
        self._commit()

    def _on_weight(self, value: int) -> None:
        if self._building or not self._data:
            return
        E.set_preset_weight(self._data, value)
        self._commit()

    def _on_view_tab(self, index: int) -> None:
        """切 卡片 / 中文解读 / JSON 预览 —— 只换显示，不动 ``self._data``。"""
        if not hasattr(self, "view"):
            return
        self.view.setCurrentIndex(max(0, min(index, self.view.count() - 1)))
        if index == 1 and self._data:
            self.desc.setPlainText(E.describe(self._data))
        elif index == 2:
            self.code.setPlainText(self._text)

    def current_view(self) -> int:
        """当前主区视图索引（0 卡片 / 1 解读 / 2 JSON），自检在用。"""
        return self.view_tabs.current_index()

    # ================================================================ 提交
    def _apply(self) -> None:
        text = E.dumps(self._data)
        self._text = text
        self.code.setPlainText(text)
        self.desc.setPlainText(E.describe(self._data))
        self.textReady.emit(text)
        self._rebuild(text)      # 增删卡片后重排

    def _commit(self) -> None:
        text = E.dumps(self._data)
        self._text = text
        self.code.setPlainText(text)
        self.desc.setPlainText(E.describe(self._data))
        self.textReady.emit(text)

    def _open_dir(self) -> None:
        mission = self._mission
        if mission is None:
            return
        folder = E.equip_dir(mission)
        open_in_explorer(folder if folder.is_dir() else mission)
