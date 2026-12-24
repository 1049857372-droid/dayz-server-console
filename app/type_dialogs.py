"""types 编辑相关对话框：单条编辑 / 批量编辑 / 整体调整。

为什么要弹窗
------------
底部常驻字段面板会一直占着半屏，而且改一个值就即时写回文本，误触无法撤回。
改成「双击条目 → 弹窗 → 保存才落地」：看表格时视野最大，改的时候才展开细节，
取消就是真的没改。

三个对话框都只处理纯数据（dict 进、dict 出），不碰文件，方便单独测。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .types_doc import FLAG_KEYS, FLAG_LABELS, NUM_KEYS, NUM_LABELS
from .widgets import Btn, hline

# 存活 / 补货的常用档位（照抄 DayZ 官方 types 里最常见的几档）
LIFETIME_PRESETS: list[tuple[int, str]] = [
    (300, "5m"), (900, "15m"), (1800, "30m"), (3600, "1h"), (7200, "2h"),
    (21600, "6h"), (43200, "12h"), (86400, "24h"), (172800, "48h"),
]
RESTOCK_PRESETS: list[tuple[int, str]] = [
    (0, "0"), (300, "5m"), (900, "15m"), (1800, "30m"), (3600, "1h"),
    (7200, "2h"), (21600, "6h"),
]

CATEGORY_HINTS = [
    "weapons", "clothes", "food", "tools", "containers", "medical", "explosives", "books",
]
USAGE_HINTS = ["Coast", "Farm", "Village", "Town", "Hunting", "Military", "Police", "Medic"]
VALUE_HINTS = ["Tier1", "Tier2", "Tier3", "Tier4"]
TAG_HINTS = ["floor", "ceiling", "wall", "history"]


def _title_row(text: str, sub: str = "") -> QWidget:
    """标题 + 一行说明。"""
    box = QWidget()
    box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(10)
    t = QLabel(text)
    t.setFont(T.disp_font(11, True))
    t.setStyleSheet(f"color:{T.ACCENT}; letter-spacing:1px;")
    h.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("hintText")
        s.setFont(T.mono_font(8))
        h.addWidget(s, 0, Qt.AlignmentFlag.AlignBottom)
    h.addStretch(1)
    return box


def _chip_row(items: list[str], on_pick, size: int = 3) -> QWidget:  # noqa: ANN001
    """一排小按钮（常用值一键填）。"""
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    for text in items:
        b = Btn(text, "mini")
        b.setFixedHeight(20)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False, t=text: on_pick(t))
        h.addWidget(b)
    h.addStretch(1)
    return box


def _num_chip_row(pairs: list[tuple[int, str]], on_pick) -> QWidget:  # noqa: ANN001
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    for value, text in pairs:
        b = Btn(text, "mini")
        b.setFixedHeight(20)
        b.setToolTip(f"{value} 秒")
        b.clicked.connect(lambda _c=False, v=value: on_pick(v))
        h.addWidget(b)
    h.addStretch(1)
    return box


def _wrap_scroll(body: QWidget, object_name: str = "dlgScroll") -> QScrollArea:
    """把表单主体装进无边框滚动区：屏幕装不下时滚动，标题栏与底部按钮永不被裁掉。"""
    body.setObjectName("dlgBody")
    body.setAutoFillBackground(False)
    scroll = QScrollArea()
    scroll.setObjectName(object_name)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setAutoFillBackground(False)
    scroll.viewport().setAutoFillBackground(False)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setWidget(body)
    return scroll


def _fit_to_screen(dlg: QDialog, want_w: int, want_h: int, scroll: QScrollArea | None = None) -> None:
    """按「首选尺寸」摆窗，但不超过当前屏幕可用区域（留出标题栏/任务栏的余量）。

    高度被压到比自然高度小时，滚动区会出纵向滚动条；这里顺手把窗口宽度加上滚动条
    宽度，避免内部表单被挤出一条横向滚动条。
    """
    scr = None
    try:
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    except Exception:  # noqa: BLE001  离屏/无屏环境下没有屏幕信息
        scr = None
    w, h = int(want_w), int(want_h)
    if scr is not None:
        g = scr.availableGeometry()
        cap_w = max(320, g.width() - 48)
        cap_h = max(240, g.height() - 72)
        if h > cap_h and scroll is not None:
            w += scroll.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
            w += 4
        w = min(w, cap_w)
        h = min(h, cap_h)
    dlg.resize(w, h)


def _natural_size(dlg: QDialog, min_w: int, scroll: QScrollArea) -> tuple[int, int]:
    """布局自然尺寸（不滚动时的高度），作为首选窗口大小。

    QScrollArea 自己的 sizeHint 会把高度封顶，所以把「滚动区那块」换回主体实际高度。
    """
    dlg.ensurePolished()
    lay = dlg.layout()
    if lay is not None:
        lay.activate()
    hint = dlg.sizeHint()
    body = scroll.widget()
    if body is None:
        return max(min_w, hint.width()), hint.height()
    bh = body.sizeHint()
    w = max(min_w, hint.width(), bh.width() + 44)
    h = hint.height() - scroll.sizeHint().height() + bh.height()
    return w, h


class _Field(QWidget):
    """一行「标签 + 输入框」，供网格表单复用。"""

    def __init__(self, label: str, width: int = 96, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.label = QLabel(label)
        self.label.setObjectName("typesLabel")
        self.label.setFont(T.mono_font(8))
        self.edit = QLineEdit()
        self.edit.setObjectName("cfgInput")
        self.edit.setFixedHeight(26)
        self.edit.setFixedWidth(width)
        lay.addWidget(self.label)
        lay.addWidget(self.edit)


class TypeDialog(QDialog):
    """单条编辑：名称只读，其余字段改完点保存才落地。"""

    def __init__(
        self,
        name: str,
        values: dict,
        categories: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"编辑类型 — {name}")
        self.setMinimumWidth(760)
        self.values_in = dict(values)
        self.categories = list(categories or [])

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(8)
        root.addWidget(_title_row("编辑类型", name))
        root.addWidget(hline())

        # 表单主体放进滚动区：小屏 / 高缩放下也完整可见，底部按钮固定不随内容滚走
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 6, 0)
        bv.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setContentsMargins(0, 4, 0, 0)

        # 名称（只读）
        self.f_name = _Field("名称", 300)
        self.f_name.edit.setText(name)
        self.f_name.edit.setReadOnly(True)
        self.f_name.edit.setStyleSheet(f"color:{T.TEXT_DIM};")
        grid.addWidget(self.f_name, 0, 0, 1, 5)

        # 分类 + 常用分类
        self.f_category = _Field("分类 category", 150)
        self.f_category.edit.setText(str(values.get("category") or ""))
        cell = QWidget()
        cv = QVBoxLayout(cell)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(3)
        cv.addWidget(self.f_category)
        cv.addWidget(_chip_row(CATEGORY_HINTS, self._set_category))
        grid.addWidget(cell, 1, 0, 1, 5)

        # 数值：一行摆完（目标数量 / 最小 / 权重 / 数量上下限）
        self._nums: dict[str, _Field] = {}
        num_row = [
            ("nominal", "Nominal 目标数量", 118),
            ("min", "Min 最小数量", 118),
            ("cost", "权重 cost", 118),
            ("quantmin", "数量下限（-1 不限）", 118),
            ("quantmax", "数量上限（-1 不限）", 118),
        ]
        for c, (key, label, width) in enumerate(num_row):
            f = _Field(label, width)
            f.edit.setText(str(values.get(key, 0)))
            self._nums[key] = f
            grid.addWidget(f, 2, c)

        # 存活 / 补货 + 档位
        self._nums["lifetime"] = self._lifetime = _Field("存活 lifetime（秒）", 96)
        self._lifetime.edit.setText(str(values.get("lifetime", 0)))
        lt = QWidget()
        lv = QVBoxLayout(lt)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(3)
        lv.addWidget(self._lifetime)
        lv.addWidget(_num_chip_row(
            LIFETIME_PRESETS,
            lambda v: self._lifetime.edit.setText(str(v)),
        ))
        grid.addWidget(lt, 3, 0, 1, 5)

        self._nums["restock"] = self._restock = _Field("补货 restock（秒）", 96)
        self._restock.edit.setText(str(values.get("restock", 0)))
        rs = QWidget()
        rv = QVBoxLayout(rs)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(3)
        rv.addWidget(self._restock)
        rv.addWidget(_num_chip_row(
            RESTOCK_PRESETS,
            lambda v: self._restock.edit.setText(str(v)),
        ))
        grid.addWidget(rs, 4, 0, 1, 5)

        # 三个列表
        self._lists: dict[str, _Field] = {}
        list_spec = [
            ("usage", "用途 usage（空格分隔）", USAGE_HINTS),
            ("value", "等级 value（Tier1 …）", VALUE_HINTS),
            ("tag", "标签 tag（floor …）", TAG_HINTS),
        ]
        for i, (key, label, hints) in enumerate(list_spec):
            f = _Field(label, 300)
            f.edit.setText(" ".join(values.get(key) or []))
            self._lists[key] = f
            cell = QWidget()
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(3)
            v.addWidget(f)
            v.addWidget(_chip_row(hints, lambda t, k=key: self._append(k, t)))
            grid.addWidget(cell, 5 + i, 0, 1, 5)

        bv.addLayout(grid)

        # 标记
        marks = QWidget()
        mh = QHBoxLayout(marks)
        mh.setContentsMargins(0, 6, 0, 0)
        mh.setSpacing(14)
        mtitle = QLabel("标记 flags")
        mtitle.setObjectName("typesLabel")
        mtitle.setFont(T.mono_font(8))
        mh.addWidget(mtitle)
        self._flags: dict[str, QCheckBox] = {}
        flags = values.get("flags") or {}
        for key in FLAG_KEYS:
            cb = QCheckBox(FLAG_LABELS[key])
            cb.setFont(T.mono_font(8))
            cb.setChecked(bool(flags.get(key)))
            self._flags[key] = cb
            mh.addWidget(cb)
        mh.addStretch(1)
        bv.addWidget(marks)

        self._scroll = _wrap_scroll(body)
        root.addWidget(self._scroll, 1)

        root.addWidget(hline())
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.hint = QLabel("")
        self.hint.setObjectName("hintText")
        self.hint.setFont(T.mono_font(8))
        foot.addWidget(self.hint, 1)
        btn_cancel = Btn("取消", "plain")
        btn_cancel.setFixedWidth(84)
        btn_cancel.clicked.connect(self.reject)
        self.btn_ok = Btn("保存", "primary")
        self.btn_ok.setFixedWidth(84)
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_ok)
        root.addLayout(foot)

        w, h = _natural_size(self, 760, self._scroll)
        _fit_to_screen(self, w, h, self._scroll)

    # -- 交互 ---------------------------------------------------------
    def _set_category(self, text: str) -> None:
        self.f_category.edit.setText(text)

    def _append(self, key: str, text: str) -> None:
        edit = self._lists[key].edit
        items = [p for p in edit.text().replace(",", " ").split() if p]
        if text not in items:
            items.append(text)
        edit.setText(" ".join(items))

    def values(self) -> dict:
        """当前表单内容（字段名与 TypeEntry 对齐）。"""
        out: dict = {}
        for key in NUM_KEYS:
            field = self._nums.get(key)
            if field is None:
                continue
            raw = field.edit.text().strip()
            try:
                out[key] = int(raw)
            except ValueError:
                out[key] = self.values_in.get(key, 0)
        out["category"] = self.f_category.edit.text().strip()
        for key, field in self._lists.items():
            out[key] = [p for p in field.edit.text().replace(",", " ").split() if p]
        out["flags"] = {k: cb.isChecked() for k, cb in self._flags.items()}
        return out

    def changed_fields(self) -> dict:
        """只返回真正改过的字段，发给 TypesDocument 更省事。"""
        now = self.values()
        diff = {k: v for k, v in now.items() if v != self.values_in.get(k)}
        return diff


class _BField(QWidget):
    """批量表单的一格：标签左边一个小勾选框，勾上才会改这一项。"""

    def __init__(
        self,
        label: str,
        width: int = 96,
        numeric: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.numeric = numeric
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.check = QCheckBox()
        self.check.setObjectName("useField")
        self.check.setFixedSize(16, 16)       # 固定尺寸，几行的勾选框才对得齐
        self.check.setToolTip("勾上才改这一项")
        self.check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.label = QLabel(label)
        self.label.setObjectName("typesLabel")
        self.label.setFont(T.mono_font(8))
        head.addWidget(self.check)
        head.addWidget(self.label)
        head.addStretch(1)
        self.edit = QLineEdit()
        self.edit.setObjectName("cfgInput")
        self.edit.setFixedHeight(26)
        self.edit.setFixedWidth(width)
        lay.addLayout(head)
        lay.addWidget(self.edit)
        self.check.toggled.connect(self._sync)
        self._sync(False)

    def _sync(self, on: bool) -> None:
        self.edit.setEnabled(on)
        self.edit.setPlaceholderText("" if on else "不修改")
        if on and self.numeric and not self.edit.text().strip():
            self.edit.setText("0")
        self.label.setStyleSheet(f"color:{T.ACCENT if on else T.MUTED};")

    def on(self) -> bool:
        return self.check.isChecked()

    def text(self) -> str:
        return self.edit.text().strip()

    def fill(self, text: str) -> None:
        """芯片：点一下就连勾带填。"""
        self.check.setChecked(True)
        self.edit.setText(text)

    def append(self, text: str) -> None:
        self.check.setChecked(True)
        items = [p for p in self.edit.text().replace(",", " ").split() if p]
        if text not in items:
            items.append(text)
        self.edit.setText(" ".join(items))


class BatchDialog(QDialog):
    """批量编辑：跟单条编辑同一套表单，只改勾上的字段。

    老版是「一个字段 + 一个动作 + 一个值」，想同时改数量和分类得开两次窗，
    而且看不出到底会动哪些条目；新版把整套字段摆出来，勾谁改谁、没勾的一律不碰，
    顶上原本放「名称」的那一行换成范围选择，直接显示选中了多少条。
    """

    NUM_SPECS = [
        ("nominal", "Nominal 目标数量", 118),
        ("min", "Min 最小数量", 118),
        ("cost", "权重 cost", 118),
        ("quantmin", "数量下限（-1 不限）", 118),
        ("quantmax", "数量上限（-1 不限）", 118),
    ]
    LIST_SPECS = [
        ("usage", "用途 usage（空格分隔）", USAGE_HINTS),
        ("value", "等级 value（Tier1 …）", VALUE_HINTS),
        ("tag", "标签 tag（floor …）", TAG_HINTS),
    ]
    SHORT = {
        "nominal": "标准数量", "min": "Min", "cost": "权重",
        "quantmin": "数量下限", "quantmax": "数量上限",
        "lifetime": "存活", "restock": "补货",
        "category": "分类", "usage": "用途", "value": "等级", "tag": "标签",
    }

    def __init__(self, counts: dict[str, int], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("批量编辑")
        self.setMinimumWidth(780)
        self.counts = dict(counts)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(8)
        root.addWidget(_title_row("批量编辑", "勾上的字段才会改，没勾的保持原样"))
        root.addWidget(hline())

        # 表单主体放进滚动区：小屏 / 高缩放下也完整可见，底部按钮固定不随内容滚走
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 6, 0)
        bv.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setContentsMargins(0, 4, 0, 0)

        # 0) 范围：顶替单条弹窗里的「名称」，这里显示选中了多少条
        scope_cell = QWidget()
        sv = QVBoxLayout(scope_cell)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        slab = QLabel("范围（选中 / 筛选结果 / 全部）")
        slab.setObjectName("typesLabel")
        slab.setFont(T.mono_font(8))
        top.addWidget(slab)
        top.addStretch(1)
        self.scope_count = QLabel("")
        self.scope_count.setFont(T.mono_font(9, True))
        self.scope_count.setStyleSheet(f"color:{T.ACCENT};")
        top.addWidget(self.scope_count)
        sv.addLayout(top)

        chips = QHBoxLayout()
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        self._scope_btns: dict[str, Btn] = {}
        for key, text in (
            ("sel", f"已选中 {counts.get('sel', 0)} 条"),
            ("filter", f"筛选结果 {counts.get('filter', 0)} 条"),
            ("all", f"全部 {counts.get('all', 0)} 条"),
        ):
            b = Btn(text, "plain")
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.setEnabled(int(counts.get(key, 0)) > 0)
            b.clicked.connect(lambda _c=False, k=key: self._set_scope(k))
            self._scope_btns[key] = b
            chips.addWidget(b)
        chips.addStretch(1)
        sv.addLayout(chips)
        grid.addWidget(scope_cell, 0, 0, 1, 5)

        # 1) 分类 + 常用分类
        self.f_category = _BField("分类 category", 150, numeric=False)
        cat_cell = QWidget()
        cv = QVBoxLayout(cat_cell)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(3)
        cv.addWidget(self.f_category)
        cv.addWidget(_chip_row(CATEGORY_HINTS, lambda t: self.f_category.fill(t)))
        grid.addWidget(cat_cell, 1, 0, 1, 5)

        # 2) 数值一行
        self._nums: dict[str, _BField] = {}
        for c, (key, label, width) in enumerate(self.NUM_SPECS):
            f = _BField(label, width)
            self._nums[key] = f
            grid.addWidget(f, 2, c)

        # 3) 存活 + 档位
        self._nums["lifetime"] = self.f_lifetime = _BField("存活 lifetime（秒）", 96)
        lt = QWidget()
        lv = QVBoxLayout(lt)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(3)
        lv.addWidget(self.f_lifetime)
        lv.addWidget(_num_chip_row(LIFETIME_PRESETS, lambda v: self.f_lifetime.fill(str(v))))
        grid.addWidget(lt, 3, 0, 1, 5)

        # 4) 补货 + 档位
        self._nums["restock"] = self.f_restock = _BField("补货 restock（秒）", 96)
        rs = QWidget()
        rv = QVBoxLayout(rs)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(3)
        rv.addWidget(self.f_restock)
        rv.addWidget(_num_chip_row(RESTOCK_PRESETS, lambda v: self.f_restock.fill(str(v))))
        grid.addWidget(rs, 4, 0, 1, 5)

        # 5) 三个列表（勾上 + 留空 = 清空）
        self._lists: dict[str, _BField] = {}
        for i, (key, label, hints) in enumerate(self.LIST_SPECS):
            f = _BField(label, 300, numeric=False)
            self._lists[key] = f
            cell = QWidget()
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(3)
            v.addWidget(f)
            v.addWidget(_chip_row(hints, lambda t, ff=f: ff.append(t)))
            grid.addWidget(cell, 5 + i, 0, 1, 5)

        bv.addLayout(grid)

        # 6) 标记：三态（灰 = 不动）
        marks = QWidget()
        mh = QHBoxLayout(marks)
        mh.setContentsMargins(0, 6, 0, 0)
        mh.setSpacing(12)
        mtitle = QLabel("标记 flags")
        mtitle.setObjectName("typesLabel")
        mtitle.setFont(T.mono_font(8))
        mh.addWidget(mtitle)
        self._flags: dict[str, QCheckBox] = {}
        for key in FLAG_KEYS:
            cb = QCheckBox(FLAG_LABELS[key])
            cb.setFont(T.mono_font(8))
            cb.setTristate(True)
            cb.setCheckState(Qt.CheckState.PartiallyChecked)
            cb.setToolTip("灰 = 不改这一项；点一下改成「开」，再点改成「关」，再点回到不改")
            cb.stateChanged.connect(lambda _s, c=cb, k=key: self._paint_flag(c, k))
            self._flags[key] = cb
            mh.addWidget(cb)
            self._paint_flag(cb, key)
        ftip = QLabel("灰 = 不动")
        ftip.setObjectName("hintText")
        ftip.setFont(T.mono_font(8))
        mh.addWidget(ftip)
        mh.addStretch(1)
        bv.addWidget(marks)

        self._scroll = _wrap_scroll(body)
        root.addWidget(self._scroll, 1)

        root.addWidget(hline())
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.hint = QLabel("")
        self.hint.setObjectName("hintText")
        self.hint.setFont(T.mono_font(8))
        self.hint.setWordWrap(True)
        foot.addWidget(self.hint, 1)
        btn_cancel = Btn("取消", "plain")
        btn_cancel.setFixedWidth(84)
        btn_cancel.clicked.connect(self.reject)
        self.btn_ok = Btn("保存", "primary")
        self.btn_ok.setFixedWidth(84)
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_ok)
        root.addLayout(foot)

        # 任何一个勾选 / 输入变化都刷新底部提示
        for f in [self.f_category, *self._nums.values(), *self._lists.values()]:
            f.check.toggled.connect(self._sync)
            f.edit.textChanged.connect(self._sync)
        for cb in self._flags.values():
            cb.stateChanged.connect(self._sync)

        self._scope = self._default_scope()
        self._sync()
        w, h = _natural_size(self, 800, self._scroll)
        _fit_to_screen(self, w, h, self._scroll)

    # -- 状态 ---------------------------------------------------------
    @staticmethod
    def _paint_flag(cb: QCheckBox, key: str) -> None:
        """三态的方框本身不好认，顺便把状态写进文字里。"""
        base = FLAG_LABELS[key]
        state = cb.checkState()
        if state == Qt.CheckState.Checked:
            cb.setText(f"{base} ·开")
            cb.setStyleSheet(f"color:{T.ACCENT};")
        elif state == Qt.CheckState.Unchecked:
            cb.setText(f"{base} ·关")
            cb.setStyleSheet(f"color:{T.MUTED};")
        else:
            cb.setText(base)
            cb.setStyleSheet(f"color:{T.TEXT_DIM};")

    def _default_scope(self) -> str:
        if self.counts.get("sel", 0) > 0:
            return "sel"
        if self.counts.get("filter", 0) < self.counts.get("all", 0):
            return "filter"
        return "all"

    def _set_scope(self, key: str) -> None:
        self._scope = key
        self._sync()

    def scope(self) -> str:
        return self._scope

    def scope_total(self) -> int:
        return int(self.counts.get(self._scope, 0))

    def field_names(self) -> list[str]:
        """勾了哪些字段（给底部提示用）。"""
        names = [self.SHORT[k] for k, f in self._nums.items() if f.on()]
        if self.f_category.on() and self.f_category.text():
            names.append(self.SHORT["category"])
        names += [self.SHORT[k] for k, f in self._lists.items() if f.on()]
        picked = [k for k, cb in self._flags.items()
                  if cb.checkState() != Qt.CheckState.PartiallyChecked]
        if picked:
            names.append(f"标记 ×{len(picked)}")
        return names

    def fields(self) -> dict:
        """勾上的字段 → 目标值；没勾的一律不出现。"""
        out: dict = {}
        for key, f in self._nums.items():
            if not f.on():
                continue
            try:
                out[key] = int(f.text())
            except ValueError:
                out[key] = 0
        if self.f_category.on() and self.f_category.text():
            out["category"] = self.f_category.text()
        for key, f in self._lists.items():
            if f.on():
                out[key] = [p for p in f.text().replace(",", " ").split() if p]
        flags = {k: cb.checkState() == Qt.CheckState.Checked
                 for k, cb in self._flags.items()
                 if cb.checkState() != Qt.CheckState.PartiallyChecked}
        if flags:
            out["flags"] = flags
        return out

    def _sync(self, *_args) -> None:  # noqa: ANN002
        for key, b in self._scope_btns.items():
            b.setChecked(key == self._scope)
        n = self.scope_total()
        self.scope_count.setText(f"将作用于 {n} 条")
        picked = self.field_names()
        if not picked:
            self.hint.setText("还没有勾选字段 —— 勾上字段左边的方框才会改这一项")
            self.btn_ok.setEnabled(False)
        else:
            self.hint.setText(f"将修改 {n} 条 · {'、'.join(picked)}")
            self.btn_ok.setEnabled(n > 0)


class ScaleDialog(QDialog):
    """整体调整：按百分比缩放 nominal（物品刷新数量）。"""

    PRESETS = [20, 50, 70, 100]

    def __init__(
        self,
        counts: dict[str, int],
        preview,  # noqa: ANN001  (scope, percent) -> (条数, 前总数, 后总数)
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("整体调整 · 物品刷新数量")
        self.counts = dict(counts)
        self._preview = preview
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)
        root.addWidget(_title_row("整体调整 nominal", "以打开文件时的原始数量为基准，100% = 复原"))
        root.addWidget(hline())

        # 范围
        row = QHBoxLayout()
        row.setSpacing(8)
        lab = QLabel("范围")
        lab.setObjectName("typesLabel")
        lab.setFont(T.mono_font(8))
        lab.setFixedWidth(64)
        row.addWidget(lab)
        self._scope_btns: dict[str, Btn] = {}
        for key, text in (
            ("sel", f"选中 {counts.get('sel', 0)} 条"),
            ("filter", f"筛选结果 {counts.get('filter', 0)} 条"),
            ("all", f"全部 {counts.get('all', 0)} 条"),
        ):
            b = Btn(text, "plain")
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.setEnabled(int(counts.get(key, 0)) > 0)
            b.clicked.connect(lambda _c=False, k=key: self._set_scope(k))
            self._scope_btns[key] = b
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)

        # 百分比
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        lab2 = QLabel("比例")
        lab2.setObjectName("typesLabel")
        lab2.setFont(T.mono_font(8))
        lab2.setFixedWidth(64)
        row2.addWidget(lab2)
        self._preset_btns: dict[int, Btn] = {}
        for pct in self.PRESETS:
            b = Btn(f"{pct}%", "plain")
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.clicked.connect(lambda _c=False, p=pct: self.set_percent(p))
            self._preset_btns[pct] = b
            row2.addWidget(b)
        row2.addStretch(1)
        root.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(10)
        lab3 = QLabel("滑块")
        lab3.setObjectName("typesLabel")
        lab3.setFont(T.mono_font(8))
        lab3.setFixedWidth(64)
        row3.addWidget(lab3)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(10, 300)
        self.slider.setSingleStep(5)
        self.slider.setPageStep(10)
        self.slider.valueChanged.connect(self._on_slider)
        row3.addWidget(self.slider, 1)
        self.pct_label = QLabel("100%")
        self.pct_label.setFont(T.mono_font(10, True))
        self.pct_label.setFixedWidth(56)
        self.pct_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pct_label.setStyleSheet(f"color:{T.ACCENT};")
        row3.addWidget(self.pct_label)
        root.addLayout(row3)

        self.summary = QLabel("")
        self.summary.setObjectName("hintText")
        self.summary.setFont(T.mono_font(9))
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)
        root.addStretch(1)

        root.addWidget(hline())
        foot = QHBoxLayout()
        tip = QLabel("原本为 0 的条目保持 0；缩放后不足 1 的按 1 算")
        tip.setObjectName("hintText")
        tip.setFont(T.mono_font(8))
        foot.addWidget(tip, 1)
        btn_cancel = Btn("取消", "plain")
        btn_cancel.setFixedWidth(84)
        btn_cancel.clicked.connect(self.reject)
        self.btn_ok = Btn("应用", "primary")
        self.btn_ok.setFixedWidth(84)
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_cancel)
        foot.addWidget(self.btn_ok)
        root.addLayout(foot)

        self._scope = "all"          # 整体调整默认作用于全表
        self.set_percent(100)
        self.ensurePolished()
        hint = self.sizeHint()
        _fit_to_screen(self, max(760, hint.width()), max(250, hint.height()))

    def _set_scope(self, key: str) -> None:
        self._scope = key
        self._sync()

    def set_percent(self, pct: int) -> None:
        self.slider.setValue(int(pct))       # 会触发 _on_slider

    def _on_slider(self, pct: int) -> None:
        self.pct_label.setText(f"{pct}%")
        for p, b in self._preset_btns.items():
            b.setChecked(p == pct)
        self._sync()

    def _sync(self) -> None:
        for key, b in self._scope_btns.items():
            b.setChecked(key == self._scope)
        count, before, after = self._preview(self._scope, self.slider.value())
        self.btn_ok.setEnabled(count > 0)
        if count <= 0:
            self.summary.setText(
                "这个比例下没有任何条目需要改动。" if self.slider.value() != 100
                else "回到 100%：没有需要复原的条目。"
            )
            return
        delta = after - before
        sign = "+" if delta > 0 else ""
        self.summary.setText(
            f"将修改 {count} 条 · 总数量 {before} → {after}（{sign}{delta}）"
        )

    def percent(self) -> int:
        return int(self.slider.value())

    def scope(self) -> str:
        return self._scope
