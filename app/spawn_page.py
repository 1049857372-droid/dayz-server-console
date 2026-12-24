"""spawnabletypes 可视化编辑页：表格 + 弹窗（结构同 types 页，编辑对象不同）。

与 types 页的差异
----------------
- 一个条目里是**多组** 配件/货品，组内才是 item，所以弹窗用 ``QTreeWidget``
  做两层：组 → item。双击单元格就地改，不需要第三层弹窗。
- ``<cargo preset="foodArmy" />`` 这种引用没有 item，概率列直接显示预设名。
- 条目名不在这里改（改名会让别的文件里的引用失效），只做增删条目。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QStyledItemDelegate,
    QTableView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .spawndoc import (
    GROUP_LABELS,
    SpawnDocument,
    SpawnEntry,
    SpawnGroup,
    SpawnItem,
)
from .widgets import Btn

COLUMNS: list[tuple[str, str, int]] = [
    ("物品名", "name", 0),
    ("配件", "att", 56),
    ("货品", "cargo", 56),
    ("预设", "preset", 56),
    ("耐久", "damage", 108),
    ("其他", "other", 150),
]

NAME_COL = 0
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
_ROLE_GROUP = Qt.ItemDataRole.UserRole + 2      # 组节点携带 SpawnGroup


class SpawnModel(QAbstractTableModel):
    def __init__(self, doc: SpawnDocument | None = None) -> None:
        super().__init__()
        self._doc = doc
        self._rows: list[SpawnEntry] = doc.entries if doc else []

    def set_doc(self, doc: SpawnDocument | None) -> None:
        self.beginResetModel()
        self._doc = doc
        self._rows = doc.entries if doc else []
        self.endResetModel()

    def entry(self, row: int) -> SpawnEntry | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation, role):  # noqa: ANN001, N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section][0]
        return str(section + 1)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: ANN201, N802
        if not index.isValid():
            return None
        e = self.entry(index.row())
        if e is None:
            return None
        key = COLUMNS[index.column()][1]
        if role == Qt.ItemDataRole.DisplayRole:
            if key == "name":
                return e.name
            if key == "att":
                return str(e.attachment_count()) or "—"
            if key == "cargo":
                return str(e.cargo_count()) or "—"
            if key == "preset":
                return str(e.preset_count()) or "—"
            if key == "damage":
                return e.damage_text() or "—"
            bits = []
            if e.hoarder:
                bits.append("仓库")
            if e.tags:
                bits.append("标签 " + "/".join(e.tags))
            if not e.groups and e.damage is None and not bits:
                return "（空条目）"
            return " · ".join(bits)
        if role == Qt.ItemDataRole.TextAlignmentRole and key in ("att", "cargo", "preset"):
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == SORT_ROLE:
            if key == "att":
                return e.attachment_count()
            if key == "cargo":
                return e.cargo_count()
            if key == "preset":
                return e.preset_count()
            return e.name.lower()
        if role == Qt.ItemDataRole.ToolTipRole:
            return e.shape() or "这个条目没有任何子节点"
        return None


class SpawnFilter(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self._needle = ""

    def set_needle(self, text: str) -> None:
        self._needle = (text or "").strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:  # noqa: N802
        if not self._needle:
            return True
        model = self.sourceModel()
        e = model.entry(row) if isinstance(model, SpawnModel) else None
        if e is None:
            return True
        hay = [e.name, e.shape()]
        for g in e.groups:
            hay.append(g.preset)
            hay.extend(i.name for i in g.items)
        return any(self._needle in s.lower() for s in hay if s)


def cell_editable(index: QModelIndex) -> bool:
    """这个格子能不能就地改：类型列、组名（派生文本）都不行。"""
    if index.column() == 2:
        return False
    if index.column() == 0 and not index.parent().isValid():
        return False
    return True


class _CellDelegate(QStyledItemDelegate):
    """只让「真能改」的格子进编辑态。

    组名（如「配件组 · 3 项」）是根据内容自动生成的，类型列是内部标记，
    这两类格子双击后弹出的编辑器改了也没用，还会盖住整行文字，很费眼。
    """

    def createEditor(self, parent, option, index):  # noqa: N802
        if not cell_editable(index):
            return None
        return super().createEditor(parent, option, index)


# ---------------------------------------------------------------- 编辑弹窗
class SpawnDialog(QDialog):
    """编辑一个 ``<type>``：组 → item 两层树，就地改概率/名字。"""

    def __init__(self, entry: SpawnEntry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"编辑 · {entry.name}")
        self.setModal(True)
        self.resize(680, 560)
        self._entry = entry
        self._result: dict | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(9)

        head = QLabel(f"<b>{entry.name}</b>")
        head.setStyleSheet(f"color:{T.ACCENT};font-size:10pt;")
        lay.addWidget(head)
        sub = QLabel(G_ICON_HINT + "\n双击项目名或概率就地改；右键或下方按钮增删")
        sub.setStyleSheet(f"color:{T.TEXT_DIM};font-size:8pt;")
        lay.addWidget(sub)

        self.tree = QTreeWidget()
        self.tree.setObjectName("spawnTree")
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["组 / 项", "概率 / 预设", "类型"])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(
            QTreeWidget.EditTrigger.DoubleClicked
            | QTreeWidget.EditTrigger.EditKeyPressed
        )
        hh = self.tree.header()
        hh.setFont(T.mono_font(8, True))
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(1, 110)
        self.tree.setColumnWidth(2, 96)
        self.tree.setItemDelegate(_CellDelegate(self.tree))
        lay.addWidget(self.tree, 1)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        b1 = Btn("＋ 配件组", "plain")
        b2 = Btn("＋ 货品组", "plain")
        b3 = Btn("＋ 项", "plain")
        b4 = Btn("删除", "plain")
        for b in (b1, b2, b3, b4):
            b.setFixedHeight(24)
            bar.addWidget(b)
        b1.clicked.connect(lambda: self._add_group("attachments"))
        b2.clicked.connect(lambda: self._add_group("cargo"))
        b3.clicked.connect(self._add_item)
        b4.clicked.connect(self._remove)
        bar.addStretch(1)
        lay.addLayout(bar)

        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        self.chk_damage = QCheckBox("启用耐久区间")
        self.sp_min = QDoubleSpinBox()
        self.sp_max = QDoubleSpinBox()
        for sp in (self.sp_min, self.sp_max):
            sp.setObjectName("cfgInput")
            sp.setRange(0.0, 1.0)
            sp.setSingleStep(0.05)
            sp.setDecimals(2)
            sp.setFixedWidth(96)
            sp.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        dmg_row = QHBoxLayout()
        dmg_row.setSpacing(6)
        dmg_row.addWidget(self.chk_damage)
        dmg_row.addWidget(QLabel("min"))
        dmg_row.addWidget(self.sp_min)
        dmg_row.addWidget(QLabel("max"))
        dmg_row.addWidget(self.sp_max)
        dmg_row.addStretch(1)
        form.addRow("耐久", _wrap(dmg_row))

        self.chk_hoarder = QCheckBox("仓库物品（hoarder）")
        form.addRow("标记", self.chk_hoarder)

        self.ed_tags = QLineEdit()
        self.ed_tags.setPlaceholderText("多个用逗号分隔，如 shelves, floor")
        form.addRow("标签", self.ed_tags)
        lay.addLayout(form)

        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        box.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._load()

    # -- 载入 ---------------------------------------------------------
    def _load(self) -> None:
        e = self._entry
        for g in e.groups:
            self._append_group(g)
        if e.damage is not None:
            self.chk_damage.setChecked(True)
            self.sp_min.setValue(_f(e.damage[0]))
            self.sp_max.setValue(_f(e.damage[1]))
        else:
            self.sp_min.setValue(0.0)
            self.sp_max.setValue(1.0)
        self.chk_damage.toggled.connect(self._sync_damage_enabled)
        self._sync_damage_enabled(self.chk_damage.isChecked())
        self.chk_hoarder.setChecked(e.hoarder)
        self.ed_tags.setText(", ".join(e.tags))
        if self.tree.topLevelItemCount():
            self.tree.topLevelItem(0).setExpanded(True)

    def _sync_damage_enabled(self, on: bool) -> None:
        self.sp_min.setEnabled(on)
        self.sp_max.setEnabled(on)

    def _append_group(self, g: SpawnGroup) -> QTreeWidgetItem:
        it = QTreeWidgetItem(self.tree)
        label = GROUP_LABELS.get(g.kind, g.kind)
        if g.preset_ref:
            it.setText(0, f"{label}（引用预设）")
            it.setText(1, g.preset)
            it.setText(2, g.kind)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            it.setForeground(0, QBrush(QColor(T.ACCENT)))
            return it
        n = len(g.items)
        it.setText(0, f"{label}组 · {n} 项")
        it.setText(1, g.chance)
        it.setText(2, g.kind)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        it.setForeground(0, QBrush(QColor(T.ACCENT)))
        for child in g.items:
            self._append_item(it, child)
        it.setExpanded(True)
        return it

    def _append_item(self, parent: QTreeWidgetItem, item: SpawnItem) -> QTreeWidgetItem:
        ch = QTreeWidgetItem(parent)
        ch.setText(0, item.name)
        ch.setText(1, item.chance)
        ch.setText(2, "")
        ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsEditable)
        ch.setForeground(0, QBrush(QColor(T.TEXT)))
        return ch

    # -- 增删 ---------------------------------------------------------
    def _sel(self) -> QTreeWidgetItem | None:
        return self.tree.currentItem()

    def _add_group(self, kind: str) -> None:
        it = self._append_group(SpawnGroup(kind=kind, chance="1.00",
                                           items=[SpawnItem("", "")]))
        self._refresh_labels()
        first = it.child(0) if it.childCount() else it
        self.tree.setCurrentItem(first)
        it.setExpanded(True)
        self.tree.editItem(first, 0 if first.parent() else 1)

    def _add_item(self) -> None:
        cur = self._sel()
        if cur is None:
            return
        parent = cur if cur.parent() is None else cur.parent()
        if "预设" in parent.text(0):
            QMessageBox.information(self, "不能加项", "引用预设的组没有内联项，请先删掉预设。")
            return
        self._append_item(parent, SpawnItem("", "1.00"))
        parent.setExpanded(True)
        self.tree.setCurrentItem(parent.child(parent.childCount() - 1))
        self._refresh_labels()
        self.tree.editItem(self.tree.currentItem(), 0)

    def _remove(self) -> None:
        cur = self._sel()
        if cur is None:
            return
        parent = cur.parent()
        if parent is None:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(cur))
        else:
            parent.removeChild(cur)
        self._refresh_labels()

    def _refresh_labels(self) -> None:
        """组标题里的「N 项」跟着改。"""
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            kind = it.text(2)
            if "预设" in it.text(0):
                continue
            label = GROUP_LABELS.get(kind, kind)
            it.setText(0, f"{label}组 · {it.childCount()} 项")

    # -- 收集 ---------------------------------------------------------
    def _collect(self) -> dict:
        groups: list[SpawnGroup] = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            kind = (it.text(2) or "attachments").strip()
            val = it.text(1).strip()
            if "预设" in it.text(0):
                groups.append(SpawnGroup(kind=kind, preset=val))
                continue
            items: list[SpawnItem] = []
            for j in range(it.childCount()):
                ch = it.child(j)
                name = ch.text(0).strip()
                if not name:
                    continue
                items.append(SpawnItem(name, ch.text(1).strip()))
            groups.append(SpawnGroup(kind=kind, chance=val, items=items))
        tags = [t.strip() for t in self.ed_tags.text().replace("，", ",").split(",") if t.strip()]
        return {
            "groups": groups,
            "damage": ((_s(self.sp_min.value()), _s(self.sp_max.value()))
                       if self.chk_damage.isChecked() else None),
            "hoarder": self.chk_hoarder.isChecked(),
            "tags": tags,
        }

    def _accept(self) -> None:
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if "预设" in it.text(0):
                if not it.text(1).strip():
                    QMessageBox.warning(self, "预设名为空", "引用预设的组必须填预设名。")
                    return
                continue
            for j in range(it.childCount()):
                if not it.child(j).text(0).strip():
                    QMessageBox.warning(self, "还有空项", "有 item 的名字是空的，请填上或删掉它。")
                    return
        self._result = self._collect()
        self.accept()

    def values(self) -> dict:
        return self._result or {}


G_ICON_HINT = "配件组按概率独立抽取；货品组决定初始携带内容"


def _wrap(lay) -> QWidget:  # noqa: ANN001
    w = QWidget()
    lay.setContentsMargins(0, 0, 0, 0)
    w.setLayout(lay)
    return w


def _f(text: str) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def _s(value: float) -> str:
    return f"{value:.2f}"


# ---------------------------------------------------------------- 页面
class SpawnPage(QWidget):
    """一份 spawnabletypes.xml 的可视化编辑页。"""

    textReady = Signal(str)
    notice = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._doc: SpawnDocument | None = None
        self._path: Path | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("cfgSearch")
        self.search.setPlaceholderText("搜索：物品名 / 配件名 / 预设名")
        self.search.setFixedHeight(28)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.count = QLabel("—")
        self.count.setObjectName("docState")
        self.count.setFont(T.mono_font(8))
        top.addWidget(self.search, 1)
        top.addWidget(self.count)
        lay.addLayout(top)

        self.model = SpawnModel()
        self.proxy = SpawnFilter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setObjectName("typesTable")
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(NAME_COL, Qt.SortOrder.AscendingOrder)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setToolTip("双击打开编辑 · Shift / Ctrl 可多选")
        hh = self.table.horizontalHeader()
        hh.setFont(T.mono_font(8, True))
        hh.setHighlightSections(False)
        hh.setFixedHeight(26)
        hh.setMinimumSectionSize(40)
        for i, (_l, _k, w) in enumerate(COLUMNS):
            if w:
                self.table.setColumnWidth(i, w)
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
        # 只有物品名拉伸，其余按固定宽：全拉伸会让「其他」空列吃掉半屏
        hh.setSectionResizeMode(NAME_COL, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda _i: self.open_editor())
        lay.addWidget(self.table, 1)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_add = Btn("＋ 新增物品", "plain")
        self.btn_add.setFixedHeight(26)
        self.btn_add.setToolTip("在当前文件里追加一个新的 <type> 条目")
        self.btn_del = Btn("删除物品", "plain")
        self.btn_del.setFixedHeight(26)
        self.btn_add.clicked.connect(self.add_entry)
        self.btn_del.clicked.connect(self.remove_entry)
        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_del)
        bar.addStretch(1)
        self.sel_info = QLabel("双击条目打开编辑")
        self.sel_info.setObjectName("hintText")
        self.sel_info.setFont(T.mono_font(8))
        bar.addWidget(self.sel_info)
        lay.addLayout(bar)

        self._set_enabled(False)

    # -- 外部接口 -----------------------------------------------------
    def set_context(self, path: Path | None, text: str, unit: str = "\t") -> None:
        if path == self._path and self._doc is not None and self._doc.text() == text:
            return
        self._path = path
        self._doc = SpawnDocument(text, unit) if text.strip() else None
        self.model.set_doc(self._doc)
        self.table.clearSelection()
        ok = self._doc is not None and self._doc.count > 0
        self._set_enabled(ok)
        self._update_count()
        if ok:
            self.table.selectRow(0)

    def render(self) -> str:
        return self._doc.text() if self._doc is not None else ""

    @property
    def doc(self) -> SpawnDocument | None:
        return self._doc

    def _set_enabled(self, on: bool) -> None:
        self.table.setEnabled(on)
        self.btn_add.setEnabled(on)
        self.btn_del.setEnabled(on)

    # -- 选择 ---------------------------------------------------------
    def current_index(self) -> int | None:
        idx = self.table.currentIndex()
        if not idx.isValid():
            return None
        return self.proxy.mapToSource(idx).row()

    def selected_indices(self) -> list[int]:
        rows = {self.proxy.mapToSource(i).row()
                for i in self.table.selectionModel().selectedRows()}
        return sorted(rows)

    def _update_count(self) -> None:
        if self._doc is None:
            self.count.setText("—")
            return
        s = self._doc.stats()
        self.count.setText(
            f"{s['types']} 条 / {s['attachments'] + s['cargo']} 项 / {s['presets']} 预设"
        )
        self.count.setToolTip(
            f"{s['types']} 个物品条目\n"
            f"内联配件 {s['attachments']} 项、内联货品 {s['cargo']} 项\n"
            f"引用预设 {s['presets']} 处\n"
            f"设了耐久 {s['damage']} 个、仓库物品 {s['hoarder']} 个"
        )

    def _on_search(self, text: str) -> None:
        self.proxy.set_needle(text)

    # -- 编辑 ---------------------------------------------------------
    def open_editor(self, index: int | None = None) -> bool:
        if self._doc is None:
            return False
        idx = index if index is not None else self.current_index()
        if idx is None:
            return False
        entry = self._doc.get(idx)
        if entry is None:
            return False
        dlg = SpawnDialog(entry, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        want = dlg.values()
        if not want:
            return False
        if self._doc.apply_entry(idx, want):
            self._after_change()
            self.notice.emit("info", f"{entry.name} 已修改")
        return True

    def add_entry(self) -> bool:
        if self._doc is None:
            return False
        name, ok = QInputDialog.getText(
            self, "新增物品", "物品类名（与 types.xml / 模组里的类名一致）："
        )
        name = (name or "").strip()
        if not ok or not name:
            return False
        done, msg = self._doc.add_entry(name)
        if not done:
            QMessageBox.warning(self, "无法新增", msg)
            return False
        self._after_change()
        self.notice.emit("info", msg)
        return True

    def remove_entry(self) -> bool:
        if self._doc is None:
            return False
        rows = self.selected_indices()
        if not rows:
            return False
        names = [self._doc.get(r).name for r in rows if self._doc.get(r) is not None]  # type: ignore[union-attr]
        if not names:
            return False
        ask = f"确定删除这 {len(names)} 个条目？\n\n" + "\n".join(names[:8])
        if len(names) > 8:
            ask += f"\n…… 还有 {len(names) - 8} 个"
        ask += "\n\n删除后可以撤销（Ctrl+Z 恢复编辑器内容），但保存后就找不回了。"
        if QMessageBox.question(self, "删除条目", ask) != QMessageBox.StandardButton.Yes:
            return False
        for r in sorted(rows, reverse=True):
            self._doc.remove_entry(r)
        self._after_change()
        self.notice.emit("info", f"已删除 {len(names)} 个条目")
        return True

    def _after_change(self) -> None:
        self.model.set_doc(self._doc)
        self._update_count()
        self.textReady.emit(self.render())
