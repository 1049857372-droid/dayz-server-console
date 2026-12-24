"""地图配置 ·「globals 编辑」的可视化面板（db/globals.xml 中文表单）。

- 只负责把编辑器里那份 globals.xml 文本渲染成按用途分组的列表表单（每项一行）；
- 改一个值就回写新文本 emit ``textReady``（ConfigurationPage 负责同步进编辑器，
  「保存」仍是唯一落盘点，写前自动留 .bak）；
- 只改被改的那一行 ``value="..."``，其余原样保留；改回原值等于没改；
- 未知变量（模组新增）放到「其他变量」组里照常编辑，不丢。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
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

from . import globals_schema as GS
from . import theme_v2 as T
from .wheel_guard import ensure_wheel_guard

class GlobalsPage(QWidget):
    """globals.xml 的中文表单（按分组卡片、每项一行列表）。"""

    textReady = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ensure_wheel_guard()          # 数值框：鼠标只划过时滚轮只滚页面（与模组配置一致）
        self._path: Path | None = None
        self._text = ""
        self._doc: GS.Doc | None = None
        self._widgets: dict[str, QWidget] = {}
        self._cells: dict[str, dict[str, QLabel]] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # -- 顶部：文件与统计 -------------------------------------------
        self.head = QFrame()
        self.head.setObjectName("glHead")
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(10, 5, 10, 5)
        hl.setSpacing(8)
        self.head_key = QLabel("db/globals.xml")
        self.head_key.setObjectName("glHeadKey")
        self.head_val = QLabel("—")
        self.head_val.setObjectName("glHeadVal")
        self.head_val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        hl.addWidget(self.head_key)
        hl.addWidget(self.head_val, 1)
        lay.addWidget(self.head)

        # -- 表单 ---------------------------------------------------------
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().setSingleStep(24)
        self.body = QWidget()
        self.form = QVBoxLayout(self.body)
        self.form.setContentsMargins(0, 0, 6, 0)
        self.form.setSpacing(8)
        self.form.addStretch(1)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

    # -- 上下文 ---------------------------------------------------------
    def set_context(self, path: Path | None, text: str) -> None:
        """载入一份 globals.xml 文本；内容没变就不重建（保留正在编辑的控件）。"""
        p = Path(path) if path else None
        if text == self._text and self._doc is not None and self._widgets:
            self._path = p
            self._sync_head()
            return
        self._path = p
        self._text = text
        doc, err = GS.parse(text)
        if doc is None:
            self._doc = None
            self._build_error(err)
            return
        self._doc = doc
        self._rebuild()

    def current_text(self) -> str:
        return self._text

    def mark_saved(self) -> None:
        """ConfigPage 保存成功后调用：把当前值记为新的原值基准。"""
        if self._doc is None:
            return
        self._doc.commit()
        for it in self._doc.items:
            self._mark_cell(it)
        self._sync_head()

    def is_bound(self) -> bool:
        return bool(self._widgets)

    # -- 构建 -----------------------------------------------------------
    def _clear(self) -> None:
        self._widgets.clear()
        self._cells.clear()
        while self.form.count():
            item = self.form.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _build_error(self, err: str) -> None:
        self._clear()
        box = QLabel(
            f"globals.xml 解析不了：{err}\n"
            "请先在「文档模式」里确认文件是完整的 <variables><var …/></variables>。"
        )
        box.setWordWrap(True)
        box.setStyleSheet(f"color:{T.WARN};")
        self.form.addWidget(box)
        self.form.addStretch(1)
        self.head_val.setText("解析失败：" + err)

    def _rebuild(self) -> None:
        self._clear()
        doc = self._doc
        if doc is None:
            return
        # 组内按规格表的逻辑顺序排（方便对照着看），不跟文件里的字母序走
        by_group: dict[str, list[GS.VarItem]] = {g: [] for g in GS.GROUP_ORDER}
        for spec in GS.SPECS:
            it = doc.get(spec.name)
            if it is not None:
                by_group[spec.group].append(it)
        extras: list[GS.VarItem] = [it for it in doc.items if it.spec is None]
        for g in GS.GROUP_ORDER:
            if by_group[g]:
                self.form.addWidget(self._group_card(g, by_group[g]))
        if extras:
            self.form.addWidget(self._extra_card(extras))
        self.form.addStretch(1)
        self._sync_head()

    def _group_card(self, group: str, items: list[GS.VarItem]) -> QFrame:
        return self._list_card(GS.GROUP_TITLES.get(group, group), items)

    def _extra_card(self, items: list[GS.VarItem]) -> QFrame:
        return self._list_card("其他变量（模组扩展）", items)

    def _list_card(self, title_text: str, items: list[GS.VarItem]) -> QFrame:
        """一组一行一个变量：左侧名称/单位/说明，右侧控件。"""
        card = QFrame()
        card.setObjectName("glCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 9, 12, 8)
        v.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        title = QLabel(title_text)
        title.setObjectName("glGroupTitle")
        count = QLabel(f"{len(items)} 项")
        count.setObjectName("glGroupCount")
        head.addWidget(title)
        head.addWidget(count)
        head.addStretch(1)
        v.addLayout(head)

        for it in items:
            v.addWidget(self._field_cell(it))
        return card

    def _field_cell(self, it: GS.VarItem) -> QWidget:
        spec = it.spec
        row = QFrame()
        row.setObjectName("glRow")
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 6, 8, 6)
        h.setSpacing(12)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(2)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        label = spec.label if spec is not None else it.name
        name_lab = QLabel(label)
        name_lab.setObjectName("glName")
        orig_lab = QLabel("")
        orig_lab.setObjectName("glOrig")
        orig_lab.setVisible(False)
        top.addWidget(name_lab)
        if spec is not None and spec.unit:
            unit = QLabel(spec.unit)
            unit.setObjectName("glUnit")
            top.addWidget(unit)
        top.addWidget(orig_lab)
        top.addStretch(1)
        left.addLayout(top)

        if spec is not None:
            desc_text = spec.desc
            tip = (f"{spec.label} · {it.name}\n{spec.desc}\n"
                   f"类型：{GS.KIND_CN.get(spec.kind, spec.kind)} · 原版默认：{spec.default}"
                   + (f" {spec.unit}" if spec.unit else ""))
        else:
            desc_text = f"模组添加的变量（{it.name}），按原类型 {it.type_id if it.type_id is not None else '?'} 原样保留"
            tip = f"{it.name}\n{desc_text}"
        desc = QLabel(desc_text)
        desc.setObjectName("glDesc")
        desc.setWordWrap(True)
        desc.setToolTip(tip)
        left.addWidget(desc)
        h.addLayout(left, 1)

        widget = self._make_editor(it)
        name_lab.setToolTip(tip)
        widget.setToolTip(tip)
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addStretch(1)
        hl.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        holder.setFixedWidth(200)
        h.addWidget(holder, 0, Qt.AlignmentFlag.AlignVCenter)

        self._widgets[it.name] = widget
        self._cells[it.name] = {"name": name_lab, "orig": orig_lab}
        self._mark_cell(it)
        return row

    def _make_editor(self, it: GS.VarItem) -> QWidget:
        spec = it.spec
        if spec is not None and spec.kind == GS.KIND_BOOL:
            box = QCheckBox()
            box.setObjectName("glCheck")
            checked = bool(GS.parse_value(spec, it.value))
            box.setChecked(checked)
            box.setText("开启" if checked else "关闭")
            box.toggled.connect(lambda on, b=box: b.setText("开启" if on else "关闭"))
            box.toggled.connect(lambda on, item=it: self._on_value(item, bool(on)))
            return box

        if spec is not None and spec.kind == GS.KIND_INT:
            spin = QSpinBox()
            spin.setObjectName("glInput")
            spin.setRange(int(spec.lo), int(spec.hi))
            spin.setSingleStep(max(1, int(spec.step)))
            spin.setValue(int(GS.parse_value(spec, it.value)))
            spin.valueChanged.connect(lambda v, item=it: self._on_value(item, int(v)))
            return spin

        if spec is not None and spec.kind == GS.KIND_FLOAT:
            spin = QDoubleSpinBox()
            spin.setObjectName("glInput")
            spin.setDecimals(2)
            spin.setRange(float(spec.lo), float(spec.hi))
            spin.setSingleStep(float(spec.step))
            spin.setValue(float(GS.parse_value(spec, it.value)))
            spin.valueChanged.connect(lambda v, item=it: self._on_value(item, float(v)))
            return spin

        # 未知变量 / 字符串：按原文编辑
        edit = QLineEdit(it.value)
        edit.setObjectName("glInput")
        edit.textEdited.connect(lambda txt, item=it: self._on_value(item, txt))
        return edit

    # -- 值变化 ---------------------------------------------------------
    def _on_value(self, it: GS.VarItem, value: object) -> None:
        doc = self._doc
        if doc is None:
            return
        spec = it.spec
        kind = it.kind if spec is None else spec.kind
        text = GS.value_to_text(spec, value, kind=kind)
        # 数值相等时沿用原文写法（例如 0.82 / 0.0 / 200），保证「改回原值 = 没改」
        if spec is not None and it.orig_value.strip():
            try:
                if spec.kind == GS.KIND_BOOL:
                    if bool(GS.parse_value(spec, it.orig_value)) == bool(value):
                        text = it.orig_value
                elif spec.kind == GS.KIND_FLOAT:
                    if abs(float(it.orig_value) - float(value)) < 1e-9:  # type: ignore[arg-type]
                        text = it.orig_value
                else:
                    if int(float(it.orig_value)) == int(float(value)):  # type: ignore[arg-type]
                        text = it.orig_value
            except (TypeError, ValueError):
                pass
        if not doc.set_value(it, text):
            return
        self._mark_cell(it)
        new_text = doc.text()
        if new_text != self._text:
            self._text = new_text
            self._sync_head()
            self.textReady.emit(new_text)
        else:
            self._sync_head()

    def _mark_cell(self, it: GS.VarItem) -> None:
        cell = self._cells.get(it.name)
        if not cell:
            return
        changed = it.is_changed
        cell["orig"].setText(f"原 {it.orig_value}")
        cell["orig"].setVisible(changed)
        cell["name"].setStyleSheet(f"color:{T.ACCENT};" if changed else "")

    # -- 顶部统计 -------------------------------------------------------
    def _sync_head(self) -> None:
        doc = self._doc
        n = len(doc.items) if doc is not None else 0
        ch = len(doc.changed_names()) if doc is not None else 0
        where = ("db/" + self._path.name) if self._path is not None else "db/globals.xml"
        tail = f"已改 {ch} 项" if ch else "未修改"
        self.head_val.setText(f"{n} 项 · {tail}")
        self.head_key.setText(where)
        self.head_key.setToolTip(str(self._path) if self._path is not None else "")
