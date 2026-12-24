"""cfggameplay 可视化编辑页：中文表单 + 每行下方的对应代码。

交互约定（2026-11-10 用户要求「尽量中文显示，下方代码，或者悬停能看到」）：
- 每行 = 中文标签 + 控件 + 单位，控件下面一行等宽小字显示
  ``"PlayerData.StaminaData.staminaMax": 100.0`` —— 就是这一项在 JSON 里的写法；
- 标签与代码行都带 tooltip：中文说明 + JSON 路径 + 类型 + 取值范围 + 官方默认值；
- 只写「用户真正改过的字段」：改动集中记在 ``_changed`` 里，每次重算
  ``deepcopy(原始 JSON) + 改动``，所以把值改回原样就等于没改，
  也不会因为打开一次可视化就凭空往文件里补一堆键（未见过的键原样保留）。

保存仍然走配置页那条唯一出口：本页只把新文本 emit 给 ``ConfigPage``，
编辑器里的文本变了，「保存」才会亮。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import gameplay_schema as S
from . import theme as T

LABEL_W = 208      # 中文标签列宽
CODE_INDENT = 216  # 代码行相对左侧的缩进（与控件起点对齐）
EDITOR_H = 22      # 输入控件统一高度（2026-11-10 用户要求「行高缩短一点」）
ROW_GAP = 0        # 一行内部（标签行 + 代码行）的间距


class _WheelRouter(QObject):
    """把输入控件上的滚轮事件转给滚动区。

    ★ 2026-11-10 用户反馈「向下滚轮容易误触，导致数值改变」：
    ``QSpinBox`` / ``QComboBox`` 默认把滚轮当成改值，鼠标划过就变。
    这里一律不让控件吃滚轮（始终转给 QScrollArea 滚动页面），
    要改值就用键盘方向键或直接输入 —— 数值不会被滚轮悄悄改掉。
    """

    def __init__(self, scroll: QScrollArea, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._scroll = scroll

    def eventFilter(self, obj: QObject, ev: QEvent) -> bool:  # noqa: N802
        if ev.type() == QEvent.Type.Wheel:
            QApplication.sendEvent(self._scroll.viewport(), ev)
            return True
        return False


class GameplayPage(QWidget):
    """cfggameplay.json 的中文表单。"""

    textReady = Signal(str)     # 用户改了某个值 → 新的整份 JSON 文本

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path: Path | None = None
        self._base: dict = {}                      # 磁盘上的原始 JSON（不改动）
        self._orig: dict[str, object] = {}          # 每个字段「打开时显示的值」
        self._present: dict[str, bool] = {}         # 该键是否真的写在文件里
        self._changed: dict[str, object] = {}       # 用户改过、且与原始值不同的字段
        self._widgets: dict[str, QWidget] = {}
        self._hints: dict[str, QLabel] = {}
        self._text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # -- 顶部：文件与统计 -------------------------------------------
        self.head = QFrame()
        self.head.setObjectName("gpHead")
        self.head.setStyleSheet(
            f"QFrame#gpHead{{background:{T.PANEL};border:1px solid {T.BORDER};"
            f"border-radius:3px;}}")
        hh = QHBoxLayout(self.head)
        hh.setContentsMargins(9, 5, 9, 5)
        hh.setSpacing(8)
        self.head_key = QLabel("cfggameplay.json")
        self.head_key.setFont(T.mono_font(8))
        self.head_key.setStyleSheet(f"color:{T.ACCENT};border:0;")
        self.head_val = QLabel("—")
        self.head_val.setObjectName("gpHeadVal")
        self.head_val.setFont(T.mono_font(8))
        self.head_val.setStyleSheet(f"color:{T.TEXT_DIM};border:0;")
        self.head_val.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        hh.addWidget(self.head_key)
        hh.addWidget(self.head_val, 1)
        lay.addWidget(self.head)

        self.tip = QLabel(
            "只写你改过的字段：把值改回原样等于没改，没见过的键原样保留。"
            "每行下方的灰字就是这一项在 JSON 里的位置。")
        self.tip.setWordWrap(True)
        self.tip.setFont(T.mono_font(8))
        self.tip.setStyleSheet(f"color:{T.MUTED};")
        lay.addWidget(self.tip)

        # -- 表单 -------------------------------------------------------
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().setSingleStep(24)
        self._wheel = _WheelRouter(self.scroll, self)
        self.body = QWidget()
        self.form = QVBoxLayout(self.body)
        self.form.setContentsMargins(0, 0, 6, 0)
        self.form.setSpacing(5)
        self.form.addStretch(1)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

    # -- 上下文 -------------------------------------------------------
    def set_context(self, path: Path | None, text: str) -> None:
        """载入一份 cfggameplay.json 文本（内容没变就不重建表单）。"""
        self._path = Path(path) if path else None
        if text == self._text and self._widgets:
            return
        self._text = text
        data, err = S.parse(text)
        if data is None:
            self._build_error(err)
            return
        self._base = data
        self._changed.clear()
        self._rebuild()

    def current_text(self) -> str:
        return self._text

    def is_bound(self) -> bool:
        return bool(self._widgets)

    # -- 构建 ---------------------------------------------------------
    def _clear_form(self) -> None:
        self._widgets.clear()
        self._hints.clear()
        while self.form.count():
            item = self.form.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _build_error(self, err: str) -> None:
        self._clear_form()
        self._base = {}
        self._changed.clear()
        self._text = ""
        box = QLabel(f"可视化模式暂时用不了：{err}\n\n"
                     "请先在「文档模式」里把 JSON 改对（常见问题：多了逗号、"
                     "少写了大括号、用了中文引号）。")
        box.setWordWrap(True)
        box.setFont(T.mono_font(9))
        box.setStyleSheet(f"color:{T.WARN};")
        self.form.addWidget(box)
        self.form.addStretch(1)
        self.head_val.setText("解析失败：" + err)

    def _rebuild(self) -> None:
        self._clear_form()
        present_all = 0
        for grp in S.GROUPS:
            box = self._group_box(grp)
            inner = box.layout()
            for fld in grp.fields:
                dotted = f"{grp.dotted}.{fld.key}"
                present = S.is_present(self._base, grp, fld)
                _key, raw = S.find_field(self._base, grp, fld)
                value = S.coerce(fld, raw) if present else self._default_of(fld)
                if present:
                    present_all += 1
                self._orig[dotted] = value
                self._present[dotted] = present
                inner.addWidget(self._row(grp, fld, value, present))
            self.form.addWidget(box)
        self.form.addStretch(1)
        self._sync_head(present_all)

    def _group_box(self, grp: S.Group) -> QFrame:
        box = QFrame()
        box.setObjectName("gpGroup")
        box.setStyleSheet(
            f"QFrame#gpGroup{{background:{T.PANEL_ALT};border:1px solid {T.BORDER};"
            f"border-radius:3px;}}")
        v = QVBoxLayout(box)
        v.setContentsMargins(9, 6, 9, 7)
        v.setSpacing(5)

        title = QLabel(grp.title)
        title.setFont(T.disp_font(10))
        title.setStyleSheet(f"color:{T.ACCENT};border:0;")

        path = QLabel("{" + grp.dotted + "}")
        path.setFont(T.mono_font(8))
        path.setStyleSheet(f"color:{T.MUTED};border:0;")
        path.setToolTip("这一组字段在 JSON 里的层：" + grp.dotted)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(title)
        head.addWidget(path)
        head.addStretch(1)
        v.addLayout(head)

        if grp.note:
            note = QLabel(grp.note)
            note.setWordWrap(True)
            note.setFont(T.mono_font(8))
            note.setStyleSheet(f"color:{T.MUTED};border:0;")
            v.addWidget(note)
        return box

    def _row(self, grp: S.Group, fld: S.Field, value: object, present: bool) -> QWidget:
        dotted = f"{grp.dotted}.{fld.key}"
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(ROW_GAP)

        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)

        lab = QLabel(fld.label + ("" if present else " ·默"))
        lab.setFixedWidth(LABEL_W)
        lab.setFixedHeight(EDITOR_H)
        lab.setFont(T.mono_font(9))
        lab.setStyleSheet(
            f"color:{T.TEXT if present else T.TEXT_DIM};")
        lab.setToolTip(S.tooltip(grp, fld))

        widget = self._editor(fld, value, dotted)
        line.addWidget(lab)
        line.addWidget(widget, 1)
        if fld.unit:
            unit = QLabel(fld.unit)
            unit.setFixedWidth(34)
            unit.setFixedHeight(EDITOR_H)
            unit.setFont(T.mono_font(8))
            unit.setStyleSheet(f"color:{T.MUTED};")
            line.addWidget(unit)
        v.addLayout(line)

        code = QLabel(S.hint_text(grp, fld, value if present else None))
        code.setContentsMargins(CODE_INDENT, 0, 0, 0)
        code.setFixedHeight(15)
        code.setFont(T.mono_font(8))
        code.setStyleSheet(f"color:{T.MUTED};")
        code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        code.setToolTip(S.tooltip(grp, fld))
        self._hints[dotted] = code
        v.addWidget(code)
        return wrap

    def _editor(self, fld: S.Field, value: object, dotted: str) -> QWidget:
        widget = self._make_editor(fld, value, dotted)
        widget.setFixedHeight(EDITOR_H)
        # 滚轮一律转给滚动区，避免鼠标划过就把数值改掉（见 _WheelRouter）
        widget.installEventFilter(self._wheel)
        self._widgets[dotted] = widget
        return widget

    def _make_editor(self, fld: S.Field, value: object, dotted: str) -> QWidget:
        if fld.kind == S.KIND_BOOL:
            box = QCheckBox()
            box.setChecked(bool(value))
            box.setText("开启" if box.isChecked() else "关闭")
            box.toggled.connect(lambda on, b=box: b.setText("开启" if on else "关闭"))
            box.toggled.connect(lambda _on, d=dotted: self._commit(d))
            return box

        if fld.enum:
            combo = QComboBox()
            combo.setObjectName("gpInput")
            for num, name in fld.enum:
                combo.addItem(f"{name}（{num}）", num)
            idx = combo.findData(int(value))
            combo.setCurrentIndex(max(0, idx))
            combo.currentIndexChanged.connect(lambda _i, d=dotted: self._commit(d))
            combo.setMinimumWidth(190)
            return combo

        if fld.kind == S.KIND_INT:
            spin = QSpinBox()
            spin.setObjectName("gpInput")
            spin.setRange(int(fld.lo), int(fld.hi))
            spin.setSingleStep(max(1, int(fld.step)))
            spin.setValue(int(value))
            spin.valueChanged.connect(lambda _v, d=dotted: self._commit(d))
            return spin

        if fld.kind == S.KIND_FLOAT:
            spin = QDoubleSpinBox()
            spin.setObjectName("gpInput")
            spin.setDecimals(max(0, fld.decimals))
            spin.setRange(float(fld.lo), float(fld.hi))
            spin.setSingleStep(float(fld.step))
            spin.setValue(float(value))
            spin.valueChanged.connect(lambda _v, d=dotted: self._commit(d))
            return spin

        edit = QLineEdit()
        edit.setObjectName("gpInput")
        if fld.is_list:
            edit.setText(_join_list(value))
            edit.setPlaceholderText("多个值用逗号分隔，例如 1.0, 1.33, 1.66, 2.0")
        else:
            edit.setText(str(value))
        edit.textEdited.connect(lambda _t, d=dotted: self._commit(d))
        return edit

    # -- 提交 ---------------------------------------------------------
    def _commit(self, dotted: str) -> None:
        entry = S.FIELDS.get(dotted)
        widget = self._widgets.get(dotted)
        if entry is None or widget is None:
            return
        grp, fld = entry
        value, ok = self._read(fld, widget)
        hint = self._hints.get(dotted)
        if not ok:
            if hint is not None:
                hint.setStyleSheet(f"color:{T.WARN};")
                hint.setText(f'"{dotted}": 输入格式不对（需要{_kind_cn(fld)}），'
                             "这一项先不写入")
            return

        orig = self._orig.get(dotted)
        if _same(value, orig):
            self._changed.pop(dotted, None)
        else:
            self._changed[dotted] = value
        if hint is not None:
            hint.setStyleSheet(f"color:{T.MUTED};")
            hint.setText(S.hint_text(grp, fld, value))

        data = copy.deepcopy(self._base)
        written = S.apply_values(data, self._changed)
        self._text = S.dumps(data)
        self._sync_head_after(written)
        self.textReady.emit(self._text)

    def _read(self, fld: S.Field, widget: QWidget) -> tuple[object, bool]:
        if fld.kind == S.KIND_BOOL:
            return bool(widget.isChecked()), True
        if fld.enum:
            num = widget.currentData()
            return (int(num), True) if num is not None else (0, False)
        if fld.kind == S.KIND_INT:
            return int(widget.value()), True
        if fld.kind == S.KIND_FLOAT:
            return float(widget.value()), True
        text = widget.text().strip()
        if fld.kind == S.KIND_STR:
            return text, True
        parts = [p for p in text.replace("，", ",").split(",") if p.strip()]
        if fld.kind == S.KIND_STRS:
            return [p.strip().strip('"') for p in parts], True
        nums: list[float] = []
        for p in parts:
            try:
                nums.append(float(p.strip()))
            except ValueError:
                return [], False
        if fld.kind == S.KIND_INTS:
            return [int(round(n)) for n in nums], True
        return nums, True

    # -- 顶部统计 -----------------------------------------------------
    def _sync_head(self, present_all: int) -> None:
        total = len(S.FIELDS)
        where = str(self._path) if self._path else "（未指定）"
        self.head_val.setText(
            f"{where}   ·   已写入 {present_all}/{total} 项，其余用官方默认值")
        self.head_val.setToolTip(where)

    def _sync_head_after(self, written: int) -> None:
        total = len(S.FIELDS)
        n = len(self._changed)
        extra = f"；改过 {n} 项" if n else ""
        where = str(self._path) if self._path else "（未指定）"
        self.head_val.setText(
            f"{where}   ·   共 {total} 项，本次写入 {written} 项改动{extra}")
        self.head_val.setToolTip(where)

    @staticmethod
    def _default_of(fld: S.Field) -> object:
        if fld.is_list:
            default = fld.default
            return list(default) if isinstance(default, (list, tuple)) else []
        if fld.kind == S.KIND_STR:
            return "" if fld.default is None else str(fld.default)
        if fld.kind == S.KIND_BOOL:
            return bool(fld.default)
        if fld.default is None:
            return 0 if fld.kind == S.KIND_INT else 0.0
        return fld.default


def _join_list(value: object) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return ""


def _kind_cn(fld: S.Field) -> str:
    return {
        S.KIND_INTS: "整数，逗号分隔",
        S.KIND_FLOATS: "小数，逗号分隔",
        S.KIND_STRS: "文本，逗号分隔",
        S.KIND_INT: "整数",
        S.KIND_FLOAT: "小数",
        S.KIND_STR: "文本",
    }.get(fld.kind, fld.kind)


def _same(a: object, b: object) -> bool:
    """值比较：列表按内容，数字按数值（避免 1 与 1.0 被当成改动）。"""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return False
        return all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    return a == b


def dump_value(value: object) -> str:
    """给外部（自检/日志）用的紧凑写法。"""
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return str(value)
