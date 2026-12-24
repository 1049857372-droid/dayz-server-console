"""types 可视化编辑页：一张表 + 底部操作条（编辑走弹窗）。

设计取舍
--------
- 表格用 ``QTableView`` + 自定义 model，原版 ``db/types.xml`` 有 2000+ 条，
  ``QTableWidget`` 逐格塞 item 会明显卡顿；
- 搜索走 ``QSortFilterProxyModel``，名字 / 分类 / 用途 / 等级 / 标签都能命中；
- **不在页面里放字段面板**：字段都在弹窗里改（双击条目打开），看表时视野最大，
  弹窗取消就是真没改，也不会误触把值改掉；
- 批量编辑 / 整体调整走 ``TypesDocument.bulk``，一次 splice 只重解析一次，
  2000+ 条整体缩放实测 0.1s；
- 不做左侧分类栏（按需求去掉），分类只作为表格最后一列。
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
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .type_dialogs import BatchDialog, ScaleDialog, TypeDialog
from .types_doc import NUM_KEYS, TypeEntry, TypesDocument
from .widgets import Btn

# 表格列：(标题, 取值函数, 是否数字, 宽度；0 表示自适应拉伸)
# 名称在最前（好认物品），紧跟一眼要看的「标准数量」，分类放最后当附加信息
COLUMNS: list[tuple[str, str, bool, int]] = [
    ("名称", "name", False, 0),
    ("标准数量", "nominal", True, 78),
    ("Min", "min", True, 48),
    ("存活", "lifetime", True, 58),
    ("补货", "restock", True, 58),
    ("标记", "flags", False, 62),
    ("用途 / 等级", "tags", False, 0),
    ("分类", "category", False, 84),
]

NAME_COL = next(i for i, c in enumerate(COLUMNS) if c[1] == "name")

SORT_ROLE = Qt.ItemDataRole.UserRole + 1


def _hm(seconds: int) -> str:
    """秒 → 1.0h / 30m 这种紧凑写法。"""
    if seconds >= 3600:
        return f"{seconds / 3600:.1f}h".replace(".0h", "h")
    if seconds >= 60:
        return f"{round(seconds / 60)}m"
    return f"{seconds}s"


def entry_values(e: TypeEntry) -> dict:
    """把一个条目拍成对话框用的字典。"""
    out: dict = {key: e.num(key) for key in NUM_KEYS}
    out["category"] = e.category or ""
    out["usage"] = list(e.usages)
    out["value"] = list(e.values)
    out["tag"] = list(e.tags)
    out["flags"] = {k: e.flag_on(k) for k in
                    ("count_in_cargo", "count_in_hoarder", "count_in_map",
                     "count_in_player", "crafted", "deloot")}
    return out


class TypesModel(QAbstractTableModel):
    def __init__(self, doc: TypesDocument | None = None) -> None:
        super().__init__()
        self._doc = doc

    def set_doc(self, doc: TypesDocument | None) -> None:
        self.beginResetModel()
        self._doc = doc
        self.endResetModel()

    def entry(self, row: int) -> TypeEntry | None:
        if self._doc is None:
            return None
        return self._doc.get(row)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid() or self._doc is None:
            return 0
        return self._doc.count

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation, role):  # noqa: ANN001, N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section][0]
        return str(section + 1)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: ANN201, N802
        e = self.entry(index.row())
        if e is None or not index.isValid():
            return None
        _label, key, numeric, _w = COLUMNS[index.column()]
        if role == SORT_ROLE:
            if numeric:
                return e.num(key)
            if key == "name":
                return e.name.lower()
            if key == "category":
                return (e.category or "").lower()
            if key == "tags":
                return " ".join([*e.usages, *e.values]).lower()
            if key == "flags":
                return sum(1 for k in ("count_in_map", "crafted", "deloot") if e.flag_on(k))
            return ""
        if role == Qt.ItemDataRole.TextAlignmentRole and numeric:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return (
                f"{e.name}\n分类：{e.category or '（无）'}\n"
                f"nominal={e.num('nominal')}  min={e.num('min')}  cost={e.num('cost')}\n"
                f"用途：{' '.join(e.usages) or '（无）'}\n等级：{' '.join(e.values) or '（无）'}\n"
                "双击打开编辑"
            )
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if key == "name":
            return e.name
        if key == "category":
            return e.category or "—"
        if key in ("lifetime", "restock"):
            n = e.num(key)
            return _hm(n) if key == "lifetime" or n else "—"
        if numeric:
            return str(e.num(key))
        if key == "flags":
            marks = ("count_in_map", "crafted", "deloot")
            return "".join("●" if e.flag_on(k) else "·" for k in marks)
        parts = [*e.usages[:2], *e.values[:2]]
        return " ".join(parts) if parts else "—"


class TypesFilter(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self._needle = ""
        self.setSortRole(SORT_ROLE)

    def set_needle(self, text: str) -> None:
        self._needle = (text or "").strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:  # noqa: N802
        if not self._needle:
            return True
        model = self.sourceModel()
        if not isinstance(model, TypesModel):
            return True
        e = model.entry(row)
        if e is None:
            return True
        hay = " ".join([
            e.name, e.category, *e.usages, *e.values, *e.tags,
        ]).lower()
        return self._needle in hay


class TypesPage(QWidget):
    """一个 types 文件的可视化编辑页。"""

    textReady = Signal(str)          # 改完的整份文本
    notice = Signal(str, str)        # (级别, 文本)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._doc: TypesDocument | None = None
        self._path: Path | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        # -- 搜索行 ---------------------------------------------------
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("cfgSearch")
        self.search.setPlaceholderText("搜索：名称 / 分类 / 用途 / 等级（如 AK、Military、Tier3）")
        self.search.setFixedHeight(28)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.count = QLabel("—")
        self.count.setObjectName("docState")
        self.count.setFont(T.mono_font(8))
        top.addWidget(self.search, 1)
        top.addWidget(self.count)
        lay.addLayout(top)

        # -- 表格 -----------------------------------------------------
        self.model = TypesModel()
        self.proxy = TypesFilter()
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
        self.table.setToolTip("单击选中 · Shift 连选一段 · Ctrl 点选多个 · 双击编辑")
        hh = self.table.horizontalHeader()
        hh.setFont(T.mono_font(8, True))
        hh.setHighlightSections(False)
        hh.setFixedHeight(26)
        hh.setMinimumSectionSize(40)
        # 先把定宽的列定下来，再统一设拉伸列：交错设置会让 Qt 把剩余宽度算歪
        for i, (_l, _k, _n, w) in enumerate(COLUMNS):
            if w:
                self.table.setColumnWidth(i, w)
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
        for i, (_l, _k, _n, w) in enumerate(COLUMNS):
            if not w:
                hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda _i: self.open_editor())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._refresh_sel())
        lay.addWidget(self.table, 1)

        # -- 底部操作条 -----------------------------------------------
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.btn_batch = Btn("批量编辑", "plain")
        self.btn_batch.setFixedHeight(26)
        self.btn_batch.setToolTip("对选中 / 筛选结果 / 全部条目，按表单批量改勾选的字段")
        self.btn_scale = Btn("整体调整", "plain")
        self.btn_scale.setFixedHeight(26)
        self.btn_scale.setToolTip("按 20% / 50% / 70% / 100% 缩放物品刷新数量（nominal）")
        self.btn_batch.clicked.connect(self.open_batch)
        self.btn_scale.clicked.connect(self.open_scale)
        bar.addWidget(self.btn_batch)
        bar.addWidget(self.btn_scale)
        bar.addStretch(1)
        self.sel_info = QLabel("双击条目打开编辑")
        self.sel_info.setObjectName("hintText")
        self.sel_info.setFont(T.mono_font(8))
        bar.addWidget(self.sel_info)
        lay.addLayout(bar)

        self._set_enabled(False)

    # -- 外部接口 -----------------------------------------------------
    def set_context(self, path: Path | None, text: str) -> None:
        # 同一份文件、同一份文本就别重建（表格有两千多行，重建一次要 1s）
        if (
            path == self._path
            and self._doc is not None
            and self._doc.text() == text
        ):
            return
        self._path = path
        self._doc = TypesDocument(text) if text.strip() else None
        self.model.set_doc(self._doc)
        self.table.clearSelection()
        ok = self._doc is not None and self._doc.count > 0 and self._doc.root == "types"
        self._set_enabled(ok)
        self._update_count()
        if ok:
            self.table.selectRow(0)

    def render(self) -> str:
        return self._doc.text() if self._doc is not None else ""

    @property
    def doc(self) -> TypesDocument | None:
        return self._doc

    def _set_enabled(self, on: bool) -> None:
        self.table.setEnabled(on)
        self.btn_batch.setEnabled(on)
        self.btn_scale.setEnabled(on)

    # -- 选择 ---------------------------------------------------------
    def current_index(self) -> int | None:
        idx = self.table.currentIndex()
        if not idx.isValid():
            return None
        return self.proxy.mapToSource(idx).row()

    def selected_indices(self) -> list[int]:
        if self._doc is None:
            return []
        rows = self.table.selectionModel().selectedRows()
        return sorted({self.proxy.mapToSource(i).row() for i in rows})

    def scope_indices(self, scope: str) -> list[int]:
        if self._doc is None:
            return []
        if scope == "sel":
            return self.selected_indices()
        if scope == "filter":
            return [self.proxy.mapToSource(self.proxy.index(r, 0)).row()
                    for r in range(self.proxy.rowCount())]
        return list(range(self._doc.count))

    def counts(self) -> dict[str, int]:
        return {
            "sel": len(self.selected_indices()),
            "filter": self.proxy.rowCount(),
            "all": self._doc.count if self._doc is not None else 0,
        }

    def _refresh_sel(self) -> None:
        n = len(self.table.selectionModel().selectedRows())
        if self._doc is None:
            self.sel_info.setText("双击条目打开编辑")
        elif n > 1:
            self.sel_info.setText(f"已选 {n} 条 · 双击编辑第一条 · 批量编辑作用于这 {n} 条")
        elif n == 1:
            self.sel_info.setText("已选 1 条 · Shift 连选 / Ctrl 多选 · 双击编辑")
        else:
            self.sel_info.setText("单击选中 · Shift 连选 · Ctrl 多选 · 双击编辑")

    # -- 单条编辑（弹窗） ----------------------------------------------
    def open_editor(self, index: int | None = None) -> bool:
        if self._doc is None:
            return False
        idx = self.current_index() if index is None else index
        if idx is None:
            return False
        e = self._doc.get(idx)
        if e is None:
            return False
        dlg = TypeDialog(e.name, entry_values(e),
                         [c for c, _n in self._doc.categories()], self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        diff = dlg.changed_fields()
        if not diff:
            self.notice.emit("dim", f"{e.name}：没有改动")
            return False
        if not self.apply_values(idx, diff):
            return False
        self.notice.emit("ok", f"{e.name}：已修改 {len(diff)} 个字段")
        return True

    def apply_values(self, index: int, want: dict) -> bool:
        """把字段字典写进条目（弹窗与测试共用的落地口）。"""
        if self._doc is None:
            return False
        if not self._doc.apply_entry(index, want):
            return False
        self._commit(index)
        return True

    def _commit(self, index: int | None = None) -> None:
        if self._doc is None:
            return
        self._update_count()
        if index is None:
            # 批量改动：整表 dataChanged 就够（layoutChanged 会让排序代理整体重排，容易踩到 Qt 的坑）
            if self._doc.count:
                self.model.dataChanged.emit(
                    self.model.index(0, 0),
                    self.model.index(self._doc.count - 1, len(COLUMNS) - 1),
                )
        else:
            self.model.dataChanged.emit(
                self.model.index(index, 0),
                self.model.index(index, len(COLUMNS) - 1),
            )
        self._refresh_sel()
        self.textReady.emit(self._doc.text())

    # -- 批量编辑 ------------------------------------------------------
    def open_batch(self) -> bool:
        if self._doc is None:
            return False
        dlg = BatchDialog(self.counts(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        fields = dlg.fields()
        if not fields:
            self.notice.emit("dim", "批量编辑：没有勾选任何字段")
            return False
        changed, skipped = self.run_batch(fields, self.scope_indices(dlg.scope()))
        if not changed:
            self.notice.emit("dim", "批量编辑：这些条目本来就是这个值")
            return False
        msg = f"批量编辑：改了 {changed} 条"
        if skipped:
            msg += f"，{skipped} 条无需改动"
        self.notice.emit("ok", msg)
        return True

    def run_batch(self, fields: dict, indices: list[int]) -> tuple[int, int]:
        """把 ``fields`` 里的每个字段都套到 ``indices`` 上，一次 splice 落地。"""
        if self._doc is None or not fields:
            return 0, 0
        want = dict(fields)                 # 同一份目标值发给每条，_plan_entry 不改它
        changed, skipped = self._doc.bulk(indices, lambda _e: want)
        if changed:
            self._commit(None)
        return changed, skipped

    # -- 整体调整 ------------------------------------------------------
    def open_scale(self) -> bool:
        if self._doc is None:
            return False
        dlg = ScaleDialog(self.counts(), self.preview_scale, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        changed, skipped = self.run_scale(dlg.scope(), dlg.percent())
        if not changed:
            self.notice.emit("dim", "整体调整：数量没有变化")
            return False
        msg = f"整体调整 {dlg.percent()}%：改了 {changed} 条"
        if skipped:
            msg += f"，{skipped} 条跳过"
        self.notice.emit("ok", msg)
        return True

    def preview_scale(self, scope: str, percent: int) -> tuple[int, int, int]:
        if self._doc is None:
            return 0, 0, 0
        return self._doc.preview_scale(self.scope_indices(scope), percent)

    def run_scale(self, scope: str, percent: int) -> tuple[int, int]:
        if self._doc is None:
            return 0, 0
        changed, skipped = self._doc.scale_nominal(self.scope_indices(scope), percent)
        if changed:
            self._commit(None)
        return changed, skipped

    # -- 搜索 ---------------------------------------------------------
    def _on_search(self, text: str) -> None:
        self.proxy.set_needle(text)
        self._update_count()
        self._refresh_sel()

    def _update_count(self) -> None:
        total = self._doc.count if self._doc is not None else 0
        shown = self.proxy.rowCount()
        zero = self._doc is not None and total and shown == 0
        if self.search.text().strip() and total:
            self.count.setText(f"匹配 {shown} / 共 {total} 条" + (" · 无命中" if zero else ""))
        else:
            self.count.setText(f"共 {total} 条")
        color = T.WARN if zero else T.MUTED
        self.count.setStyleSheet(f"color:{color};")
