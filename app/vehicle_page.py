"""地图配置 ·「载具事件」可视化面板：左侧载具事件表（整合事件索引）+ 右侧三步三页签。

  载具事件表 每行 = 一个整合事件（组名）：三份文件（事件 + 配件概率 + 坐标）合一的软件内部索引，
           初始为空、不读原版 / 其它已登记事件；新建 / 关联时都要先给组名；
           行标颜色：缺坐标 / 缺配件 = 黄，草稿 = 灰，完整 = 正文色；悬停看详情；
           底部「新建」二选一：新建（空白组）/ 关联（选已有 事件 / 配件概率 / 坐标 文件载入）
  ① 载具事件       选中整合事件里的事件列表：每个事件一张可折叠卡片（跟配件概率页一样，点事件名 /
                    箭头展开），可「＋ 添加事件」新增、卡片里「＋ 添加载具」；
                    保存 → 事件写 MOD_events/BM_vehicle_events.xml 并登记 cfgeconomycore.xml
                    （已登记在别处的同名事件就地更新原名文件），并把成员并进这条整合事件
  ② 载具携带配件概率 读取当前整合事件里全部事件的载具类名，逐辆折叠卡片：配件类名 / 概率 / 数量可增删改
                    （已有配置也能改）；保存 → 缺配置 / 本页配置写
                    MOD_spawnabletypes/BM_vehicle_attachments.xml，已有配置就地更新原文件
  ③ 载具生成坐标    当前整合事件里每个事件的坐标（一个事件一张坐标卡），补坐标 / 批量粘贴 / 从已有坐标组复制，
                    保存 → 合并写进任务根目录 cfgeventspawns.xml（同名分组原地替换）

纯逻辑（解析 / 校验 / 生成文本 / 备份写盘 / 整合事件索引 / 关联导入）在 ``vehicle_event.py``。
"""
from __future__ import annotations

from pathlib import Path

from dataclasses import dataclass, field

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import snapshots
from . import theme_v2 as T
from . import vehicle_event as VE
from .wheel_guard import ensure_wheel_guard
from .widgets import Btn, TabStrip

TAB_LABELS = ["载具事件", "载具携带配件概率", "载具生成坐标"]


def _rows_text(rows: list[VE.AttachPick], limit: int = 4) -> str:
    bits = [f"{a.item} {int(round(a.chance))}%×{a.count}" for a in rows[:limit]]
    if len(rows) > limit:
        bits.append(f"…另 {len(rows) - limit} 类")
    return "、".join(bits) or "（空）"


def _make_tab_page(action_text: str, action_tip: str, style: str = "primary") -> tuple[
        QWidget, QVBoxLayout, QLabel, QLabel, Btn]:
    """生成一个标准页签页：滚动内容区 + 底部状态/摘要/动作按钮。"""
    page = QWidget()
    v = QVBoxLayout(page)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(6)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.verticalScrollBar().setSingleStep(24)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 2, 6, 2)
    lay.setSpacing(8)
    scroll.setWidget(body)
    v.addWidget(scroll, 1)

    foot = QFrame()
    foot.setObjectName("veFoot")
    fv = QVBoxLayout(foot)
    fv.setContentsMargins(10, 8, 10, 8)
    fv.setSpacing(6)
    status = QLabel("")
    status.setObjectName("veStatus")
    status.setWordWrap(True)
    status.setVisible(False)
    fv.addWidget(status)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    summary = QLabel("")
    summary.setObjectName("veSummary")
    summary.setWordWrap(True)
    row.addWidget(summary, 1)
    btn = Btn(action_text, style)
    btn.setToolTip(action_tip)
    row.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
    fv.addLayout(row)
    v.addWidget(foot)
    return page, lay, summary, status, btn


def _confirm_text(head: str, plan: VE.Plan) -> str:
    lines = [head, ""]
    lines += plan.confirm_lines()
    lines += ["", "写入前会把原文件备份为 .bak_<时间戳>；重启服务器后生效。"]
    return "\n".join(lines)


def _errors_text(errors: list[str], limit: int = 6) -> str:
    if not errors:
        return "操作失败，请重试。"
    text = "；".join(errors[:limit])
    if len(errors) > limit:
        text += f"…（共 {len(errors)} 条）"
    return text


class _ClickLabel(QLabel):
    """可点击的标签（点载具名展开 / 收起配件）。"""
    clicked = Signal()

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(ev)


class _SugCombo(QComboBox):
    """可输入的下拉框：共享建议模型按需绑定 —— 首次点进 / 聚焦时才挂上几百条建议。

    QComboBox 挂上几百项时，每建一行（addWidget）样式 / completer 要算约 10~20ms；
    页面有几十行配件时这一步会卡好几秒。保持空模型直到用户真正要点这一行才挂。
    """

    def __init__(self, model: QStringListModel, placeholder: str = "") -> None:
        super().__init__()
        self._sug_model = model
        self._bound = False
        self.setObjectName("veInput")
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(16)
        if placeholder and self.lineEdit() is not None:
            self.lineEdit().setPlaceholderText(placeholder)

    def _bind_suggestions(self) -> None:
        if self._bound:
            return
        self._bound = True
        text = self.currentText()
        self.blockSignals(True)
        self.setModel(self._sug_model)
        self.setCurrentIndex(-1)
        self.setEditText(text)
        self.blockSignals(False)

    def focusInEvent(self, ev) -> None:  # noqa: N802
        self._bind_suggestions()
        super().focusInEvent(ev)

    def showPopup(self) -> None:  # noqa: N802
        self._bind_suggestions()
        super().showPopup()

    def keyPressEvent(self, ev) -> None:  # noqa: N802
        self._bind_suggestions()
        super().keyPressEvent(ev)


# ------------------------------------------------------------------ 卡片：事件草稿
class _EventDraftCard(QFrame):
    """整合事件里的一个事件卡片：默认折叠（标题行 + 摘要），点事件名 / 箭头才建编辑控件。

    saved=True：已写入事件文件（事件名只读、不能移除卡片，只可改数量 / 载具）；
    saved=False：新建 / 关联载入 / 刚「添加事件」的事件（事件名可改，可移除卡片）。
    折叠时不建控件，数据以 to_draft() 为准（折叠时返回初始值）。
    """
    changed = Signal()
    removed = Signal(object)

    def __init__(self, page: "VehicleEventPage", draft: VE.EventDraft, saved: bool = False) -> None:
        super().__init__()
        self.setObjectName("veSubCard")
        self.page = page
        self.saved = bool(saved)
        self._loading = True
        self._built = False
        self.expanded = False
        self.body: QWidget | None = None
        self.veh_box: QVBoxLayout | None = None
        self.btn_add_veh: Btn | None = None
        self.ed_name: QLineEdit | None = None
        self.sp_nominal: QSpinBox | None = None
        self.sp_min: QSpinBox | None = None
        self.sp_max: QSpinBox | None = None
        self.btn_del: Btn | None = None
        self.veh_rows: list[dict] = []
        self._seed = VE.EventDraft(
            name=str(draft.name or "").strip(),
            vehicles=[VE.VehiclePick(str(v.cls or "").strip(), int(v.mn), int(v.mx))
                      for v in draft.vehicles],
            nominal=int(draft.nominal), mn=int(draft.mn), mx=int(draft.mx))

        v = QVBoxLayout(self)
        self._vlay = v
        v.setContentsMargins(10, 6, 10, 7)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.btn_toggle = Btn("▾", "mini")
        self.btn_toggle.setFixedSize(24, 22)
        self.btn_toggle.setToolTip("展开 / 收起这个事件的编辑内容")
        self.btn_toggle.clicked.connect(self._toggle)
        head.addWidget(self.btn_toggle)
        self.lbl_title = _ClickLabel("")
        self.lbl_title.setObjectName("veVehName")
        self.lbl_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_title.setToolTip("点事件名展开 / 收起（事件名、目标数 / 最少 / 最多、携带的载具）")
        self.lbl_title.clicked.connect(self._toggle)
        head.addWidget(self.lbl_title)
        self.tag = QLabel("已写入" if self.saved else "未写入")
        self.tag.setObjectName("veTag")
        self.tag.setStyleSheet(f"color:{T.TEXT_DIM if self.saved else T.ACCENT};")
        self.tag.setToolTip(
            "这个事件已写进事件文件：事件名不可改，改数量 / 载具保存后原地更新"
            if self.saved else
            "这个事件还没写入：保存后新事件进 MOD_events/BM_vehicle_events.xml（已登记的同名事件就地更新）")
        head.addWidget(self.tag)
        head.addStretch(1)
        self.mini = QLabel("")
        self.mini.setObjectName("veMini")
        head.addWidget(self.mini)
        v.addLayout(head)

        self._loading = False
        self.refresh_mini()
        self.set_expanded(False)

    def _title(self) -> str:
        nm = self.ed_name.text().strip() if self.ed_name is not None else self._seed.name
        return f"载具事件 · {nm}" if nm else "载具事件 ·（未命名）"

    def _ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        self.setUpdatesEnabled(False)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 2, 0, 0)
        bv.setSpacing(6)
        pg = self.page

        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(5)
        r1.addWidget(pg._lab("事件名", "veFieldLab"))
        self.ed_name = QLineEdit(self._seed.name)
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 VehicleMyFCVan")
        self.ed_name.setMinimumWidth(130)
        r1.addWidget(self.ed_name, 1)
        r1.addWidget(pg._lab("目标数", "veMini"))
        self.sp_nominal = pg._num_spin(self._seed.nominal, 0, 9999,
                                       "事件希望维持的刷新总数（nominal）", 58)
        r1.addWidget(self.sp_nominal)
        r1.addWidget(pg._lab("最少", "veMini"))
        self.sp_min = pg._num_spin(self._seed.mn, 0, 9999, "事件刷新数量下限（min）", 52)
        r1.addWidget(self.sp_min)
        r1.addWidget(pg._lab("最多", "veMini"))
        self.sp_max = pg._num_spin(self._seed.mx, 0, 9999, "事件刷新数量上限（max）", 52)
        r1.addWidget(self.sp_max)
        if self.saved:
            self.ed_name.setReadOnly(True)
            self.ed_name.setToolTip("已写入的事件名不可改（要换名请新建事件、删除旧事件）")
        else:
            self.ed_name.setToolTip(
                "事件名（只能用字母 / 数字 / 下划线）；已在事件文件里的同名事件会就地更新")
            self.btn_del = Btn("移除事件", "mini")
            self.btn_del.setToolTip("从这个整合事件里移除这个新事件（还没写入磁盘）")
            self.btn_del.clicked.connect(lambda: self.removed.emit(self))
            r1.addWidget(self.btn_del)
        bv.addLayout(r1)

        h2 = QHBoxLayout()
        h2.setContentsMargins(0, 2, 0, 0)
        h2.setSpacing(6)
        h2.addWidget(pg._lab("携带的载具", "veFieldLab"))
        h2.addWidget(pg._lab("类名可下拉选现有载具，也可直接输入", "veMini"))
        h2.addStretch(1)
        self.btn_add_veh = Btn("＋ 添加载具", "plain")
        self.btn_add_veh.setToolTip("再加一辆这个事件会刷的载具")
        self.btn_add_veh.clicked.connect(self._on_add_veh)
        h2.addWidget(self.btn_add_veh)
        bv.addLayout(h2)

        self.veh_box = QVBoxLayout()
        self.veh_box.setContentsMargins(0, 0, 0, 0)
        self.veh_box.setSpacing(4)
        bv.addLayout(self.veh_box)

        self.body = body
        self._vlay.addWidget(body)
        for vv in (self._seed.vehicles or [VE.VehiclePick("")]):
            self._add_vehicle_widget(vv.cls, vv.mn, vv.mx)
        self.ed_name.textChanged.connect(self._on_name_changed)
        self.sp_nominal.valueChanged.connect(self._emit)
        self.sp_min.valueChanged.connect(self._emit)
        self.sp_max.valueChanged.connect(self._emit)
        self.setUpdatesEnabled(True)

    def _add_vehicle_widget(self, cls: str = "", mn: int = 1, mx: int = 1) -> dict:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(5)
        combo = _SugCombo(self.page._veh_model, "车辆类名，例如 FC_Vaz_2101_RedR")
        combo.setCurrentIndex(-1)
        combo.setEditText(cls)
        combo.setToolTip("车辆类名；下拉里是现有 Vehicle* 事件用过的载具，也可直接输入新类名")
        h.addWidget(combo, 1)
        h.addWidget(self.page._lab("最少", "veMini"))
        sp_min = self.page._num_spin(mn, 0, 999, "该载具最少刷几辆（child 的 min）", 52)
        h.addWidget(sp_min)
        h.addWidget(self.page._lab("最多", "veMini"))
        sp_max = self.page._num_spin(mx, 0, 999, "该载具最多刷几辆（child 的 max）", 52)
        h.addWidget(sp_max)

        row: dict = {"widget": w, "combo": combo, "min": sp_min, "max": sp_max}
        btn = self.page._del_btn("移除这辆载具", lambda _=False, r=row: self._remove_vehicle(r))
        row["del"] = btn
        h.addWidget(btn)
        combo.editTextChanged.connect(self._emit)
        sp_min.valueChanged.connect(self._emit)
        sp_max.valueChanged.connect(self._emit)
        self.veh_box.addWidget(w)
        self.veh_rows.append(row)
        return row

    def _toggle(self) -> None:
        self.set_expanded(not self.expanded)

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on:
            self._ensure_built()
        self.expanded = on
        if self.body is not None:
            self.body.setVisible(on)
        self.btn_toggle.setText("▾" if on else "▸")
        self.mini.setVisible(not on)
        if not on:
            self.refresh_mini()

    def _emit(self, *_a) -> None:
        if self._loading:
            return
        self.refresh_mini()
        self.changed.emit()

    def _on_name_changed(self, _text: str) -> None:
        self._emit()

    def refresh_mini(self) -> None:
        d = self.to_draft()
        n = sum(1 for v in d.vehicles if (v.cls or "").strip())
        self.lbl_title.setText(self._title())
        self.mini.setText(f"载具 {n} 辆 · 目标 {d.nominal}（最少 {d.mn} ~ 最多 {d.mx}）")

    def _on_add_veh(self) -> None:
        if not self._built:
            self._ensure_built()
        self._add_vehicle_widget()
        self._emit()

    def _remove_vehicle(self, row: dict) -> None:
        if row not in self.veh_rows:
            return
        self.veh_rows.remove(row)
        self.veh_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self._emit()

    def apply_vehicle_suggestions(self, sugs: list[str]) -> None:
        # 建议项在共享模型里更新；这里只把各行已填的文本恢复
        for r in self.veh_rows:
            combo = r["combo"]
            text = combo.currentText()
            combo.blockSignals(True)
            combo.setCurrentIndex(-1)
            combo.setEditText(text)
            combo.blockSignals(False)

    def is_blank(self) -> bool:
        d = self.to_draft()
        if d.name:
            return False
        return not any((v.cls or "").strip() for v in d.vehicles)

    def to_draft(self) -> VE.EventDraft:
        if not self._built or self.ed_name is None:
            s = self._seed
            return VE.EventDraft(
                name=s.name, vehicles=[VE.VehiclePick(v.cls, v.mn, v.mx) for v in s.vehicles],
                nominal=s.nominal, mn=s.mn, mx=s.mx)
        vehicles = [VE.VehiclePick(r["combo"].currentText().strip(), r["min"].value(), r["max"].value())
                    for r in self.veh_rows]
        return VE.EventDraft(
            name=self.ed_name.text().strip(), vehicles=vehicles,
            nominal=self.sp_nominal.value(), mn=self.sp_min.value(), mx=self.sp_max.value())


# ------------------------------------------------------------------ 卡片：单辆载具配件
class _VehicleAttCard(QFrame):
    """单车载具的配件卡片：默认折叠（标题 + 配件摘要）；点载具名 / 箭头展开时才建配件行控件。

    折叠时不创建配件行控件（几十辆载具 × 十几个配件也不会卡首屏）；展开后配件行可增删改
    （已有配置也能改），数据以 ``raw_rows()`` 为准——折叠时返回载入的配件数据。
    """
    changed = Signal()

    def __init__(self, page: "VehicleEventPage", cls: str, event_names: list[str],
                 status: str, rows: list[VE.AttachPick], source_label: str = "") -> None:
        super().__init__()
        self.setObjectName("veSubCard")
        self.page = page
        self.cls = cls
        self.status = status
        self.source_label = source_label
        self.editable = True
        self.att_rows: list[dict] = []
        self.expanded = False
        self._built = False
        self.body: QWidget | None = None
        self.btn_add_row: Btn | None = None
        self.rows_box: QVBoxLayout | None = None
        # 折叠时保留的配件数据 (类名, 概率%, 数量)；展开时用它建控件行
        self._seed: list[tuple[str, int, int]] = [
            (str(a.item).strip(), max(0, min(100, int(round(a.chance)))),
             max(1, min(50, int(a.count))))
            for a in rows
        ]

        v = QVBoxLayout(self)
        self._vlay = v
        v.setContentsMargins(10, 6, 10, 7)
        v.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.btn_toggle = Btn("▾", "mini")
        self.btn_toggle.setFixedSize(24, 22)
        self.btn_toggle.setToolTip("展开 / 收起这辆载具的配件")
        self.btn_toggle.clicked.connect(self._toggle)
        head.addWidget(self.btn_toggle)
        self.lbl_name = _ClickLabel(cls)
        self.lbl_name.setObjectName("veVehName")
        self.lbl_name.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_name.setToolTip("点载具名展开 / 收起它的配件列表")
        self.lbl_name.clicked.connect(self._toggle)
        head.addWidget(self.lbl_name)
        self.tag = QLabel("")
        self.tag.setObjectName("veTag")
        if status == "ours":
            self._set_tag("本页已配置", T.ACCENT,
                          "本工具配件文件里已有这辆载具的配置，可继续修改")
        elif status == "missing":
            self._set_tag("缺配件", T.WARN,
                          "现有配件表里还没有这辆载具的配置，补上后保存会写进本工具配件文件")
        else:
            where = f"来自 {source_label}" if source_label else "来自其它文件"
            self._set_tag("已有配置", T.TEXT_DIM,
                          f"这辆载具已有配件配置（{where}）；改了保存会就地更新原文件并自动备份")
        head.addWidget(self.tag)
        src_txt = "事件：" + "、".join(event_names[:3]) + ("…" if len(event_names) > 3 else "")
        src = QLabel(src_txt)
        src.setObjectName("veMini")
        src.setToolTip("来源事件：" + "、".join(event_names))
        head.addWidget(src)
        head.addStretch(1)
        self.mini = QLabel("")
        self.mini.setObjectName("veMini")
        head.addWidget(self.mini)
        v.addLayout(head)

        self.refresh_mini()
        self.set_expanded(False)

    def _ensure_built(self) -> None:
        """首次展开时才创建配件行控件（折叠卡片只有标题一行）。"""
        if self._built:
            return
        self._built = True
        self.setUpdatesEnabled(False)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(4)
        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(4)
        bv.addLayout(self.rows_box)
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 2, 0, 0)
        tools.setSpacing(6)
        self.btn_add_row = Btn("＋ 添加配件", "plain")
        self.btn_add_row.setToolTip("再加一种这辆载具会携带的配件（填配件类名 / 概率 / 数量）")
        self.btn_add_row.clicked.connect(self._on_add_row)
        tools.addWidget(self.btn_add_row)
        hint = self.page._lab("配件类名 · 概率 0~100% · 数量（4 = 写 4 个配件块）", "veMini")
        hint.setToolTip("数量 4 = 写 4 个 <attachments> 块，比如四个轮子；概率 50% 写成 chance 0.5")
        tools.addWidget(hint)
        tools.addStretch(1)
        bv.addLayout(tools)
        self.body = body
        self._vlay.addWidget(body)
        for item, chance, count in self._seed:
            self._add_row_widget(item, chance, count)
        self.setUpdatesEnabled(True)

    def _set_tag(self, text: str, color: str, tip: str = "") -> None:
        self.tag.setText(text)
        self.tag.setStyleSheet(f"color:{color};")
        if tip:
            self.tag.setToolTip(tip)

    def _toggle(self) -> None:
        self.set_expanded(not self.expanded)

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on:
            self._ensure_built()
            if not self.att_rows:
                self._add_row_widget("", 100.0, 1)
        self.expanded = on
        if self.body is not None:
            self.body.setVisible(on)
        self.btn_toggle.setText("▾" if on else "▸")
        self.mini.setVisible(not on)
        if not on:
            self.refresh_mini()

    def refresh_mini(self) -> None:
        bits = [f"{item} {ch}%×{cnt}" for item, ch, cnt in self.raw_rows() if item]
        self.mini.setText(("配件：" + "、".join(bits[:3]) + ("…" if len(bits) > 3 else ""))
                          if bits else "（还没填配件）")

    def _on_add_row(self) -> None:
        self.add_row()
        self.changed.emit()

    def _on_row_changed(self, *_a) -> None:
        self.refresh_mini()
        self.changed.emit()

    def add_row(self, item: str = "", chance: float = 100.0, count: int = 1) -> dict:
        if not self._built:
            self._ensure_built()
        return self._add_row_widget(item, chance, count)

    def _add_row_widget(self, item: str, chance: float, count: int) -> dict:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(5)
        combo = _SugCombo(self.page._att_model,
                          "配件物品类名，例如 CarBattery / HeadlightH7 / Wheel")
        combo.setCurrentIndex(-1)
        combo.setEditText(item)
        combo.setToolTip("配件物品类名；下拉是现有配件表里出现过的物品，也可直接输入")
        h.addWidget(combo, 1)
        h.addWidget(self.page._lab("概率", "veMini"))
        sp_chance = QSpinBox()
        sp_chance.setObjectName("veNum")
        sp_chance.setRange(0, 100)
        sp_chance.setValue(max(0, min(100, int(round(chance)))))
        sp_chance.setSuffix("%")
        sp_chance.setFixedWidth(68)
        sp_chance.setToolTip('出现概率 0~100%；100% 写成 chance="1"')
        h.addWidget(sp_chance)
        h.addWidget(self.page._lab("数量", "veMini"))
        sp_count = QSpinBox()
        sp_count.setObjectName("veNum")
        sp_count.setRange(1, 50)
        sp_count.setValue(max(1, min(50, int(count))))
        sp_count.setFixedWidth(56)
        sp_count.setToolTip("同一种配件写几个 <attachments> 块（四个轮子就填 4）")
        h.addWidget(sp_count)

        row: dict = {"widget": w, "item": combo, "chance": sp_chance, "count": sp_count}
        btn = self.page._del_btn("移除这行配件", lambda _=False, r=row: self._remove_row(r))
        row["del"] = btn
        h.addWidget(btn)
        combo.editTextChanged.connect(self._on_row_changed)
        sp_chance.valueChanged.connect(self._on_row_changed)
        sp_count.valueChanged.connect(self._on_row_changed)
        self.rows_box.addWidget(w)
        self.att_rows.append(row)
        return row

    def _remove_row(self, row: dict) -> None:
        if row not in self.att_rows:
            return
        self.att_rows.remove(row)
        self.rows_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self.refresh_mini()
        self.changed.emit()

    def raw_rows(self) -> list[tuple[str, int, int]]:
        if not self._built:
            return list(self._seed)
        return [
            (r["item"].currentText().strip(), r["chance"].value(), r["count"].value())
            for r in self.att_rows
        ]

    def apply_item_suggestions(self, sugs: list[str]) -> None:
        # 建议项在共享模型里更新；这里只把各行已填的文本恢复（模型刷新可能把当前索引拨回 0）
        for r in self.att_rows:
            combo = r["item"]
            text = combo.currentText()
            combo.blockSignals(True)
            combo.setCurrentIndex(-1)
            combo.setEditText(text)
            combo.blockSignals(False)


# ------------------------------------------------------------------ 卡片：单个事件的坐标
class _CoordEventCard(QFrame):
    changed = Signal()

    def __init__(self, page: "VehicleEventPage", name: str, file_label: str,
                 positions: list[VE.PosPick]) -> None:
        super().__init__()
        self.setObjectName("veSubCard")
        self.page = page
        self.name = name
        self.pos_rows: list[dict] = []
        self.expanded = False
        self._built = False
        self.body: QWidget | None = None
        self.paste_frame: QFrame | None = None
        self.paste_edit: QPlainTextEdit | None = None
        self.pos_box: QVBoxLayout | None = None
        # 折叠时只存坐标文本；展开（或增删 / 粘贴 / 复制）时才建坐标行控件。
        # 真实载具事件常有几十个刷新点，一次建 9 个事件 × 30 行会卡 1 秒。
        self._seed: list[tuple[str, str, str]] = [
            (str(p.x), str(p.z), "" if p.a in ("", "0") else str(p.a)) for p in positions
        ]

        v = QVBoxLayout(self)
        self._vlay = v
        v.setContentsMargins(10, 7, 10, 8)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.btn_toggle = Btn("▾", "mini")
        self.btn_toggle.setFixedSize(26, 24)
        self.btn_toggle.setToolTip("展开 / 收起坐标列表")
        self.btn_toggle.clicked.connect(lambda: self.set_expanded(not self.expanded))
        head.addWidget(self.btn_toggle)
        nm = QLabel(name)
        nm.setObjectName("veVehName")
        head.addWidget(nm)
        self.tag = QLabel("")
        self.tag.setObjectName("veTag")
        head.addWidget(self.tag)
        src = QLabel(file_label)
        src.setObjectName("veMini")
        src.setToolTip("事件所在文件：" + file_label)
        head.addWidget(src)
        head.addStretch(1)
        v.addLayout(head)

        self.refresh_tag()
        if self._seed:
            self.set_expanded(False)
        else:
            self.set_expanded(True)

    def _ensure_built(self) -> None:
        """首次展开时才创建坐标行 / 批量粘贴等控件（折叠只有标题行）。"""
        if self._built:
            return
        self._built = True
        self.setUpdatesEnabled(False)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 2, 0, 0)
        bv.setSpacing(4)
        self.body = body
        self._vlay.addWidget(body)
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(6)
        self.btn_add = Btn("＋ 添加坐标", "plain")
        self.btn_add.setToolTip("再给这个事件加一个刷新点")
        self.btn_add.clicked.connect(self._on_add_row)
        tools.addWidget(self.btn_add)
        self.btn_paste = Btn("批量粘贴", "plain")
        self.btn_paste.setToolTip("展开 / 收起批量粘贴框")
        self.btn_paste.clicked.connect(self._toggle_paste)
        tools.addWidget(self.btn_paste)
        tools.addWidget(self.page._lab("每行 X / Z / 朝向（度，空着 = 0）", "veMini"))
        tools.addStretch(1)
        bv.addLayout(tools)

        pf = QFrame()
        pf.setObjectName("vePaste")
        self.paste_frame = pf
        pv = QVBoxLayout(pf)
        pv.setContentsMargins(0, 2, 0, 2)
        pv.setSpacing(5)
        pe = QPlainTextEdit()
        pe.setObjectName("vePasteEdit")
        pe.setFixedHeight(78)
        pe.setPlaceholderText(
            "每行一个坐标：X Z 朝向(可空)\n"
            "例如：12071.933594 9129.989258 317.953339\n"
            "也可以直接粘贴：<pos x=\"12071.93\" z=\"9129.98\" a=\"317.95\" />")
        self.paste_edit = pe
        pv.addWidget(pe)
        pr = QHBoxLayout()
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(6)
        btn_apply = Btn("解析并追加", "plain")
        btn_apply.clicked.connect(self._paste_apply)
        pr.addWidget(btn_apply)
        btn_clear = Btn("清空", "plain")
        btn_clear.clicked.connect(pe.clear)
        pr.addWidget(btn_clear)
        pr.addWidget(self.page._lab("支持空格 / 逗号 / 分号分隔，朝向空着 = 0；解析不了的行会跳过并提示", "veMini"))
        pr.addStretch(1)
        pv.addLayout(pr)
        pf.setVisible(False)
        bv.addWidget(pf)

        self.pos_box = QVBoxLayout()
        self.pos_box.setContentsMargins(0, 0, 0, 0)
        self.pos_box.setSpacing(4)
        bv.addLayout(self.pos_box)
        seed, self._seed = self._seed, []
        for x, z, a in seed:
            self.add_pos_row(x, z, a)
        if not seed:
            self.add_pos_row()
        self.setUpdatesEnabled(True)

    # -- 展开 / 收起 ---------------------------------------------------
    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on:
            self._ensure_built()
        self.expanded = on
        if self.body is not None:
            self.body.setVisible(on)
        self.btn_toggle.setText("▾" if on else "▸")

    def _toggle_paste(self) -> None:
        self._ensure_built()
        if self.paste_frame is None:
            return
        show = not self.paste_frame.isVisible()
        self.paste_frame.setVisible(show)
        if show and self.paste_edit is not None:
            self.paste_edit.setFocus()

    # -- 坐标行 --------------------------------------------------------
    def add_pos_row(self, x: str = "", z: str = "", a: str = "") -> dict:
        if not self._built:
            self._ensure_built()
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(5)
        h.addWidget(self.page._lab("X", "veMini"))
        ed_x = QLineEdit(x)
        ed_x.setObjectName("veCoord")
        ed_x.setPlaceholderText("X 坐标，例如 12071.93")
        ed_x.setToolTip("世界坐标 X（数字）")
        h.addWidget(ed_x, 1)
        h.addWidget(self.page._lab("Z", "veMini"))
        ed_z = QLineEdit(z)
        ed_z.setObjectName("veCoord")
        ed_z.setPlaceholderText("Z 坐标，例如 9129.99")
        ed_z.setToolTip("世界坐标 Z（数字）")
        h.addWidget(ed_z, 1)
        h.addWidget(self.page._lab("朝向°", "veMini"))
        ed_a = QLineEdit(a)
        ed_a.setObjectName("veCoord")
        ed_a.setPlaceholderText("可空 = 0")
        ed_a.setFixedWidth(100)
        ed_a.setToolTip("朝向角度（度，可空 = 0）")
        h.addWidget(ed_a)
        row: dict = {"widget": w, "x": ed_x, "z": ed_z, "a": ed_a}
        btn = self.page._del_btn("移除这个坐标", lambda _=False, r=row: self._remove_pos_row(r))
        row["del"] = btn
        h.addWidget(btn)
        for ed in (ed_x, ed_z, ed_a):
            ed.textChanged.connect(self._on_row_changed)
        self.pos_box.addWidget(w)
        self.pos_rows.append(row)
        return row

    def _on_row_changed(self, *_a) -> None:
        self.refresh_tag()
        self.changed.emit()

    def _remove_pos_row(self, row: dict) -> None:
        if row not in self.pos_rows:
            return
        self.pos_rows.remove(row)
        self.pos_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self.refresh_tag()
        self.changed.emit()

    def _on_add_row(self) -> None:
        self.add_pos_row()
        self.refresh_tag()
        self.changed.emit()

    def raw_rows(self) -> list[tuple[str, str, str]]:
        if not self._built or self.pos_box is None:
            return list(self._seed)
        return [(r["x"].text().strip(), r["z"].text().strip(), r["a"].text().strip())
                for r in self.pos_rows]

    def row_is_blank(self, row: dict) -> bool:
        return not (row["x"].text().strip() or row["z"].text().strip()
                    or row["a"].text().strip())

    def valid_count(self) -> int:
        n = 0
        for x, z, _a in self.raw_rows():
            if x and z:
                n += 1
        return n

    def refresh_tag(self) -> None:
        n = self.valid_count()
        if n:
            self.tag.setText(f"{n} 个坐标")
            self.tag.setStyleSheet(f"color:{T.ACCENT_DIM};")
        else:
            self.tag.setText("缺坐标 / 待填写")
            self.tag.setStyleSheet(f"color:{T.WARN};")

    def append_positions(self, pts: list[VE.PosPick]) -> None:
        # 先清掉全空行，再把坐标追加进去
        if not self._built:
            self._ensure_built()
        for row in list(self.pos_rows):
            if self.row_is_blank(row):
                self._remove_pos_row(row)
        for p in pts:
            self.add_pos_row(p.x, p.z, "" if p.a in ("", "0") else p.a)
        if not self.pos_rows:
            self.add_pos_row()
        self.refresh_tag()
        self.set_expanded(True)
        self.changed.emit()

    def _paste_apply(self) -> None:
        if self.paste_edit is None:
            return
        text = self.paste_edit.toPlainText()
        pts, bad = VE.parse_positions_text(text)
        if not pts:
            self.page._set_status(2, "没有解析到坐标：每行请写 X Z 朝向（或粘贴 <pos .../>）。", ok=False)
            return
        if not self._built:
            self._ensure_built()
        for row in list(self.pos_rows):
            if self.row_is_blank(row):
                self._remove_pos_row(row)
        for p in pts:
            self.add_pos_row(p.x, p.z, "" if p.a in ("", "0") else p.a)
        if not self.pos_rows:
            self.add_pos_row()
        self.paste_edit.clear()
        self.refresh_tag()
        self.set_expanded(True)
        self.changed.emit()
        msg = f"已给「{self.name}」追加 {len(pts)} 个坐标。"
        if bad:
            msg += "第 " + "、".join(str(b) for b in bad[:8]) + " 行解析不了已跳过。"
        self.page._set_status(2, msg, ok=not bad)


# ------------------------------------------------------------------ 载具事件表行 / 弹窗
@dataclass(eq=False)
class _BundleRow:
    """载具事件表的一行 = 一个整合事件（组：三份文件合一的内部索引）。

    origin="draft"：新建 / 关联载入、还没写进内部索引（manifest）；
    origin="saved"：manifest.bundles 里已记录的整合事件。
    cards：这个组里的事件数据 [{"draft": EventDraft, "saved": bool}]；None = 还没从磁盘展开。
    """

    name: str = ""
    origin: str = "draft"
    events: list[str] = field(default_factory=list)      # 已写入的成员事件名（saved 行）
    event_file: str = ""
    spawn_file: str = ""
    source: str = ""
    missing_coord: list[str] = field(default_factory=list)
    missing_attach: list[str] = field(default_factory=list)
    missing_defs: list[str] = field(default_factory=list)
    cards: list[dict] | None = None

    @property
    def label(self) -> str:
        return self.name or "（未命名整合事件）"

    @property
    def complete(self) -> bool:
        return (self.origin == "saved" and bool(self.events)
                and not self.missing_coord and not self.missing_attach
                and not self.missing_defs)


class _BundleNameDialog(QDialog):
    """「新建」整合事件前先起个组名（载具事件表里显示的组名，内部索引用）。"""

    def __init__(self, parent: QWidget | None = None, title: str = "新建整合事件") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.name: str = ""
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QLabel("给这个整合事件起个名字（组名）")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        tip = QLabel("三份文件（事件 + 配件概率 + 坐标）合起来算一个整合事件；"
                     "组名只记在载具事件表（软件内部索引）里方便识别，不写进游戏文件。")
        tip.setObjectName("veMini")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.ed_name = QLineEdit()
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 FC载具包 / 新载具事件")
        self.ed_name.setToolTip("整合事件名称（组名，必填）")
        v.addWidget(self.ed_name)
        self.err = QLabel("")
        self.err.setObjectName("veMini")
        self.err.setStyleSheet(f"color:{T.WARN};")
        self.err.setVisible(False)
        v.addWidget(self.err)
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addStretch(1)
        self.btn_cancel = Btn("取消", "plain")
        self.btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_cancel)
        self.btn_ok = Btn("确定", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._on_ok)
        row.addWidget(self.btn_ok)
        v.addLayout(row)
        self.resize(440, 210)

    def _on_ok(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            self.err.setText("先填整合事件名称（组名，例如 FC载具包），再点「确定」。")
            self.err.setVisible(True)
            self.ed_name.setFocus()
            return
        self.name = name
        self.accept()


class _OptionCard(QFrame):
    """「新建 / 关联」二选一里的一张可点击选项卡。"""

    clicked = Signal()

    def __init__(self, title: str, desc: str) -> None:
        super().__init__()
        self.setObjectName("veOption")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setToolTip(desc)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("veOptionTitle")
        v.addWidget(t)
        d = QLabel(desc)
        d.setObjectName("veMini")
        d.setWordWrap(True)
        v.addWidget(d)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class _NewModeDialog(QDialog):
    """点「新建」后先选：新建（空白）还是 关联（选已有文件载入）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新建事件")
        self.setModal(True)
        self.choice: str | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        head = QLabel("怎么建立这个载具事件？")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        self.opt_new = _OptionCard(
            "新建",
            "从空白开始：填事件名 / 目标数 / 载具 → 填配件概率 → 填生成坐标，逐项保存。")
        self.opt_new.clicked.connect(lambda: self._pick("new"))
        v.addWidget(self.opt_new)
        self.opt_link = _OptionCard(
            "关联",
            "选已有的事件文件 / 配件概率文件 / 坐标文件，载入三页签逐项保存；"
            "前两个写进本工具的托管文件并登记经济核心，坐标文件只取坐标写进 cfgeventspawns.xml。")
        self.opt_link.clicked.connect(lambda: self._pick("link"))
        v.addWidget(self.opt_link)
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addStretch(1)
        cancel = Btn("取消", "plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        v.addLayout(row)
        self.resize(480, 250)

    def _pick(self, mode: str) -> None:
        self.choice = mode
        self.accept()


class _LinkFilesDialog(QDialog):
    """「关联」：先给整合事件起组名，再选已有的事件 / 配件概率 / 坐标文件（至少一个）载入三页签。"""

    def __init__(self, parent: QWidget | None = None, mission: Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("关联已有文件")
        self.setModal(True)
        self._mission = mission
        self.paths: dict[str, str] = {}
        self.bundle_name: str = ""
        self.ed_events = QLineEdit()
        self.ed_spawn = QLineEdit()
        self.ed_coords = QLineEdit()
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QLabel("关联已有文件：先给这个整合事件起个组名，再选文件（至少选 1 个，可只选其中几个）")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        name_box = QVBoxLayout()
        name_box.setContentsMargins(0, 2, 0, 0)
        name_box.setSpacing(3)
        lab_name = QLabel("整合事件名称（组名，必填；只记在载具事件表 / 内部索引里，不写进游戏文件）")
        lab_name.setObjectName("veFieldLab")
        name_box.addWidget(lab_name)
        self.ed_name = QLineEdit()
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 FC载具包 / ZZ_TEST_警车")
        self.ed_name.setToolTip("整个整合事件（三份文件合一）的组名，载具事件表里显示这个名字")
        name_box.addWidget(self.ed_name)
        v.addLayout(name_box)
        intro = QLabel(
            "事件文件 / 配件概率文件：载入三页签，保存时新事件写进托管文件（BM_*.xml）并登记经济核心，"
            "已在别处的同名事件就地更新；\n"
            "坐标文件：只取里面的坐标分组，保存时合并写进现有 cfgeventspawns.xml（不替换整份文件）。")
        intro.setObjectName("veMini")
        intro.setWordWrap(True)
        v.addWidget(intro)
        self._add_row(v, "事件文件",
                      "例如 MOD_events/xxx_events.xml 或模组里的事件文件（events XML）",
                      self.ed_events, "选择事件文件")
        self._add_row(v, "配件概率文件",
                      "例如 MOD_spawnabletypes/xxx_spawnabletypes.xml（spawnabletypes XML）",
                      self.ed_spawn, "选择配件概率文件")
        self._add_row(v, "坐标文件",
                      "例如 cfgeventspawns.xml（只取 <event name=…><pos …/> 坐标分组，合并写入）",
                      self.ed_coords, "选择坐标文件")
        self.err = QLabel("")
        self.err.setObjectName("veMini")
        self.err.setStyleSheet(f"color:{T.WARN};")
        self.err.setWordWrap(True)
        v.addWidget(self.err)
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 0)
        row.addStretch(1)
        cancel = Btn("取消", "plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.btn_next = Btn("下一步", "primary")
        self.btn_next.setToolTip("解析所选文件，把内容载入三页签（还没写盘，保存时才写入）")
        self.btn_next.clicked.connect(self._on_next)
        row.addWidget(self.btn_next)
        v.addLayout(row)
        self.resize(660, 430)

    def _add_row(self, v: QVBoxLayout, title: str, placeholder: str, ed: QLineEdit,
                 dlg_title: str) -> None:
        box = QVBoxLayout()
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(3)
        lab = QLabel(title)
        lab.setObjectName("veFieldLab")
        box.addWidget(lab)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        ed.setObjectName("veInput")
        ed.setPlaceholderText(placeholder)
        ed.setToolTip(placeholder)
        row.addWidget(ed, 1)
        btn = Btn("选择…", "plain")
        btn.clicked.connect(lambda _=False, e=ed, t=dlg_title: self._browse(e, t))
        row.addWidget(btn)
        box.addLayout(row)
        v.addLayout(box)

    def _browse(self, ed: QLineEdit, title: str) -> None:
        start = ""
        if self._mission is not None and self._mission.is_dir():
            start = str(self._mission)
        cur = ed.text().strip().strip('"')
        if cur:
            cp = Path(cur)
            if cp.parent.is_dir():
                start = str(cp.parent)
            elif not cp.is_absolute() and self._mission is not None:
                pp = self._mission / cp.parent
                if pp.is_dir():
                    start = str(pp)
        path, _f = QFileDialog.getOpenFileName(
            self, title, start, "XML 文件 (*.xml);;所有文件 (*)")
        if path:
            ed.setText(path)

    def _resolved(self, text: str) -> Path | None:
        s = (text or "").strip().strip('"')
        if not s:
            return None
        p = Path(s)
        if not p.is_absolute() and self._mission is not None:
            cand = self._mission / s
            if cand.is_file():
                return cand
        return p

    def _on_next(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            self.err.setText("先填整合事件名称（组名，例如 FC载具包），再点「下一步」。")
            self.ed_name.setFocus()
            return
        paths: dict[str, str] = {}
        missing: list[str] = []
        for key, label, ed in (("events", "事件文件", self.ed_events),
                               ("spawn", "配件概率文件", self.ed_spawn),
                               ("coords", "坐标文件", self.ed_coords)):
            raw = ed.text().strip().strip('"')
            if not raw:
                continue
            p = self._resolved(raw)
            if p is None or not p.is_file():
                missing.append(f"{label}不存在：{raw}")
                continue
            paths[key] = str(p)
        if missing:
            self.err.setText("；".join(missing))
            return
        if not paths:
            self.err.setText("请至少选择 1 个文件（事件文件 / 配件概率文件 / 坐标文件）。")
            return
        self.bundle_name = name
        self.paths = paths
        self.accept()


# ------------------------------------------------------------------ 页面
class VehicleEventPage(QWidget):
    """「载具事件」：左侧载具事件表（整合事件索引）+ 右侧三页签（事件 / 配件概率 / 生成坐标）。

    * 载具事件表：每行一个整合事件（组名，三份文件合一的内部索引），初始为空，不读原版 / 其它已登记事件；
    * 点一行 → 右侧第 1 步列出这个组里的事件（每个事件一张可折叠卡片 + 「＋ 添加事件」）；
      第 2 步读取组里所有事件的载具配件；第 3 步按事件逐张坐标卡；
    * 「新建」先二选一：新建（先起组名再空白建）或 关联（先起组名再选已有文件载入三页签）；
    * 坐标只按事件名合并写进 cfgeventspawns.xml（同名分组原地替换，不替换整份文件）。
    """

    notice = Signal(str, str)      # (级别, 文本)

    def __init__(self, parent: QWidget | None = None, embedded: bool = False) -> None:
        super().__init__(parent)
        ensure_wheel_guard()
        self._embedded = embedded
        self._mission: Path | None = None
        self._problems: list[str] = []
        self._had_problems = False

        # 缓存（_reload_meta 刷新）
        self._existing_events: set[str] = set()
        self._vehicle_suggestions: list[str] = []
        self._att_suggestions: list[str] = []
        # 共享建议模型：所有「载具类名 / 配件类名」下拉共用一份，新增行不再各塞几百项
        self._veh_model = QStringListModel(self)
        self._att_model = QStringListModel(self)
        self._meta_sig: tuple | None = None
        self._spawn_sources: list[VE.SpawnSource] = []
        self._spawn_index: dict[str, tuple[VE.SpawnSource, list[VE.AttachPick]]] = {}
        self._coord_groups: dict[str, list[VE.PosPick]] = {}
        self._managed: list[VE.InstalledEvent] = []
        self._all_defs: dict[str, tuple[str, str, VE.EventDraft]] = {}   # 已登记 / 托管事件定义
        self._saved_bundles: list[_BundleRow] = []      # manifest.bundles → 载具事件表已保存行

        # 载具事件表状态
        self._drafts: list[_BundleRow] = []      # 未写入内部索引的新建 / 关联草稿整合事件
        self._rows: list[_BundleRow] = []        # 当前显示的行（草稿 + 已保存整合事件）
        self._active: _BundleRow | None = None   # 当前选中的整合事件
        self._select_after_reload: str | None = None
        self._import_coords: dict[str, list[VE.PosPick]] = {}   # 关联载入、尚未写进 cfgeventspawns 的坐标
        self._import_pool: dict[str, list[VE.AttachPick]] | None = None  # 关联载入的配件概率表
        self._building = False
        self._rebuilding = False

        self.event_cards: list[_EventDraftCard] = []
        self.veh_cards: list[_VehicleAttCard] = []
        self.coord_cards: list[_CoordEventCard] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---------------------------------------------------------- 左侧：载具事件表（整合事件索引）
        self.table_frame = QFrame()
        self.table_frame.setObjectName("veTable")
        self.table_frame.setFixedWidth(158)
        tv = QVBoxLayout(self.table_frame)
        tv.setContentsMargins(6, 6, 6, 6)
        tv.setSpacing(5)
        t_title = QLabel("载具事件表")
        t_title.setObjectName("veTableTitle")
        self.table_title = t_title
        t_title.setToolTip("整合事件索引：每行 = 一个整合事件（组名：事件 + 配件概率 + 坐标三份文件合一）\n"
                           "初始为空，不读取原版 / 其它已登记事件\n"
                           "黄色 = 缺坐标或缺配件 · 灰色 = 草稿（未写入内部索引）\n"
                           "点选 / 双击一行 → 右侧显示这个整合事件的全部事件、配件与坐标")
        tv.addWidget(t_title)
        self.event_list = QListWidget()
        self.event_list.setObjectName("veEventList")
        self.event_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.event_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.event_list.setToolTip("点一行查看 / 编辑这个整合事件（右侧按事件折叠显示）\n"
                                   "黄色 = 缺坐标或缺配件 · 灰色 = 草稿")
        self.event_list.currentRowChanged.connect(self._on_table_row_changed)
        self.event_list.itemDoubleClicked.connect(self._on_table_double_clicked)
        tv.addWidget(self.event_list, 1)
        btns = QHBoxLayout()
        btns.setContentsMargins(0, 0, 0, 0)
        btns.setSpacing(6)
        self.btn_new_event = Btn("新建", "primary")
        self.btn_new_event.setToolTip("新建整合事件（二选一）：新建（先起组名，空白组）/ 关联（先起组名，选已有事件 / 配件概率 / 坐标文件载入）")
        self.btn_new_event.clicked.connect(self._on_new_clicked)
        btns.addWidget(self.btn_new_event, 1)
        self.btn_delete_event = Btn("删除", "plain")
        self.btn_delete_event.setToolTip("删除选中的整合事件：草稿直接移除；已保存的从事件文件剪掉它的全部事件、剪同名坐标分组并从内部索引移除（写前自动备份）")
        self.btn_delete_event.clicked.connect(self._on_delete_clicked)
        btns.addWidget(self.btn_delete_event, 1)
        tv.addLayout(btns)
        root.addWidget(self.table_frame)

        # ---------------------------------------------------------- 右侧：三页签
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)
        root.addLayout(right, 1)

        # 顶部状态条（嵌在配置详情标题栏里；这里只建控件不占位）
        self.head = QFrame()
        self.head.setObjectName("veHead")
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        self.head_key = QLabel("")
        self.head_key.setObjectName("veHeadKey")
        self.head_val = QLabel("—")
        self.head_val.setObjectName("veHeadVal")
        hl.addWidget(self.head_key, 1)
        hl.addWidget(self.head_val)
        if embedded:
            self.head.setVisible(False)

        self.tabs = TabStrip(TAB_LABELS, variant="tab")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        right.addWidget(self.tabs)

        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)

        self._build_tab_events()
        self._build_tab_attach()
        self._build_tab_coords()

        self._on_tab_changed(0)
        self._reload_meta()

    # ------------------------------------------------------------------ 布局辅助
    @staticmethod
    def _lab(text: str, name: str) -> QLabel:
        lab = QLabel(text)
        lab.setObjectName(name)
        return lab

    def _card(self, title: str, sub: str) -> tuple[QFrame, QVBoxLayout]:
        """卡片：说明文字不占版面，悬停在标题 / 卡片上时以气泡显示。"""
        card = QFrame()
        card.setObjectName("veCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 8, 12, 9)
        v.setSpacing(6)
        t = QLabel(f"{title}  ⓘ")
        t.setObjectName("veCardTitle")
        tip = sub.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        t.setToolTip(tip)
        t.setCursor(Qt.CursorShape.WhatsThisCursor)
        card.setToolTip(tip)
        v.addWidget(t)
        return card, v

    def _num_spin(self, value: int, lo: int, hi: int, tip: str, width: int) -> QSpinBox:
        sp = QSpinBox()
        sp.setObjectName("veNum")
        sp.setRange(lo, hi)
        sp.setValue(max(lo, min(hi, int(value))))
        sp.setFixedWidth(width)
        sp.setToolTip(tip)
        return sp

    @staticmethod
    def _del_btn(tip: str, slot) -> QPushButton:
        b = Btn("×", "mini")
        b.setFixedSize(28, 26)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def _tab_page(self, action_text: str, action_tip: str) -> tuple[
            QWidget, QVBoxLayout, QLabel, QLabel, Btn]:
        return _make_tab_page(action_text, action_tip)

    # ------------------------------------------------------------------ 页签 1：载具事件
    def _build_tab_events(self) -> None:
        page, lay, self.summary1, self.status1, self.btn_save_events = self._tab_page(
            "写入事件文件并安装到经济核心",
            "校验 → 确认 → 备份原文件 → 写入事件（本工具事件文件 BM_vehicle_events.xml 或"
            "已登记事件文件里同名事件的原地更新）并登记 cfgeconomycore.xml，"
            "同时把事件并进这条整合事件（载具事件表内部索引）")
        self.btn_save_events.clicked.connect(self._click_save_events)

        card, cv = self._card(
            "载具事件",
            "右侧显示左侧载具事件表选中的「整合事件」里包含的全部事件：每个事件一张可折叠卡片"
            "（点事件名 / 箭头展开，收起时显示载具数与数量摘要）。"
            "点「＋ 添加事件」可给这个整合事件再加一个事件；展开后填事件名、目标数 / 最少 / 最多，"
            "再逐辆添加携带的载具（最少 / 最多 = 该载具刷新数量范围）。"
            "保存时新事件写入 MOD_events/BM_vehicle_events.xml 并登记进 cfgeconomycore.xml；"
            "已在其它已登记事件文件里的同名事件就地更新那个文件（自动备份）；"
            "其余参数按 FC 载具事件统一写好：lifetime 300 / fixed / mixed / active 1。")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.btn_add_event = Btn("＋ 添加事件", "plain")
        self.btn_add_event.setToolTip("给当前整合事件再加一个事件（填事件名并添加携带的载具）")
        self.btn_add_event.clicked.connect(self._on_add_event)
        row.addWidget(self.btn_add_event)
        self.btn_evt_collapse_all = Btn("全部折叠", "plain")
        self.btn_evt_collapse_all.setToolTip("把这个整合事件的所有事件卡片收起来，只看事件名与摘要")
        self.btn_evt_collapse_all.clicked.connect(lambda: self._set_all_events_expanded(False))
        row.addWidget(self.btn_evt_collapse_all)
        self.btn_evt_expand_all = Btn("展开全部", "plain")
        self.btn_evt_expand_all.setToolTip("展开所有事件卡片，逐个编辑事件名 / 数量 / 携带的载具")
        self.btn_evt_expand_all.clicked.connect(lambda: self._set_all_events_expanded(True))
        row.addWidget(self.btn_evt_expand_all)
        self.event_state = self._lab("", "veMini")
        self.event_state.setWordWrap(True)
        row.addWidget(self.event_state, 1)
        cv.addLayout(row)
        self.event_empty = QLabel("这个整合事件还没有事件：点上方「＋ 添加事件」开始。")
        self.event_empty.setObjectName("veMini")
        self.event_empty.setVisible(False)
        cv.addWidget(self.event_empty)
        self.event_box = QVBoxLayout()
        self.event_box.setContentsMargins(0, 0, 0, 0)
        self.event_box.setSpacing(6)
        cv.addLayout(self.event_box)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 页签 2：配件概率
    def _build_tab_attach(self) -> None:
        page, lay, self.summary2, self.status2, self.btn_save_attach = self._tab_page(
            "保存并写入配件（安装到经济核心）",
            "写入 MOD_spawnabletypes/BM_vehicle_attachments.xml 并登记 cfgeconomycore.xml")
        self.btn_save_attach.clicked.connect(self._click_save_attach)

        card, cv = self._card(
            "载具携带配件概率",
            "点「读取事件载具」读取当前整合事件里全部事件（第 1 步里填的载具）携带的载具类名；"
            "给标「缺配件」的载具逐辆填写配件（配件类名 / 出现概率 / 数量），保存后写入 MOD_spawnabletypes/"
            f"{VE.MANAGED_SPAWN_FILE} 并登记进 cfgeconomycore.xml。"
            "其它文件里已有配件配置的载具原样保留、不覆盖；本页自己写过的可继续编辑。"
            "关联载入的配件概率文件会按载具类名预填到缺配件的载具上。")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.btn_read_vehicles = Btn("读取事件载具", "plain")
        self.btn_read_vehicles.setToolTip("读取当前事件携带的载具类名，并对照现有配件表")
        self.btn_read_vehicles.clicked.connect(lambda: self._read_event_vehicles(quiet=False))
        row.addWidget(self.btn_read_vehicles)
        self.btn_collapse_all = Btn("全部折叠", "plain")
        self.btn_collapse_all.setToolTip("把所有载具卡片收起来，只看载具列表与配件摘要")
        self.btn_collapse_all.clicked.connect(lambda: self._set_all_expanded(False))
        row.addWidget(self.btn_collapse_all)
        self.btn_expand_all = Btn("展开全部", "plain")
        self.btn_expand_all.setToolTip("展开所有载具卡片，逐辆查看 / 编辑配件")
        self.btn_expand_all.clicked.connect(lambda: self._set_all_expanded(True))
        row.addWidget(self.btn_expand_all)
        row.addStretch(1)
        cv.addLayout(row)
        self.veh_read_info = QLabel("尚未读取 · 先在左侧载具事件表选一个整合事件或点「新建」")
        self.veh_read_info.setObjectName("veMini")
        self.veh_read_info.setVisible(False)
        self.veh_empty = QLabel("尚未读取。")
        self.veh_empty.setObjectName("veMini")
        self.veh_empty.setVisible(False)
        self.veh_list_box = QVBoxLayout()
        self.veh_list_box.setContentsMargins(0, 0, 0, 0)
        self.veh_list_box.setSpacing(6)
        cv.addLayout(self.veh_list_box)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 页签 3：生成坐标
    def _build_tab_coords(self) -> None:
        page, lay, self.summary3, self.status3, self.btn_save_coords = self._tab_page(
            "写入 cfgeventspawns.xml",
            "校验 → 确认 → 备份原文件 → 把当前事件的坐标合并写进任务根目录 cfgeventspawns.xml"
            "（同名分组原地替换、没有就追加，整份文件其余内容原样保留）")
        self.btn_save_coords.clicked.connect(self._click_save_coords)

        card, cv = self._card(
            "载具生成坐标（cfgeventspawns.xml）",
            "点「读取事件」读取当前整合事件里每个事件在 cfgeventspawns.xml 里已有的坐标分组（一个事件一张坐标卡）；"
            "缺坐标的事件会直接展开：手动添加、批量粘贴，或从已有坐标组复制过来。"
            "保存时同名分组原地替换、没有的追加进 cfgeventspawns.xml，整份文件其余内容原样保留；"
            "关联载入的坐标文件只取坐标内容，不会替换整份 cfgeventspawns.xml。"
            "<position>fixed</position> 的事件必须有同名分组且至少 1 个 <pos> 才会刷出。")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.btn_read_events = Btn("读取事件", "plain")
        self.btn_read_events.setToolTip("读取当前事件在 cfgeventspawns.xml 里的坐标分组")
        self.btn_read_events.clicked.connect(lambda: self._read_events(quiet=False))
        row.addWidget(self.btn_read_events)
        row.addStretch(1)
        cv.addLayout(row)
        self.pos_read_info = QLabel("尚未读取 · 先在左侧载具事件表选一个整合事件或点「新建」")
        self.pos_read_info.setObjectName("veMini")
        self.pos_read_info.setVisible(False)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 2, 0, 0)
        row2.setSpacing(6)
        row2.addWidget(self._lab("从已有坐标组", "veFieldLab"))
        self.cmb_copy = QComboBox()
        self.cmb_copy.setObjectName("veInput")
        self.cmb_copy.setMinimumWidth(210)
        self.cmb_copy.setToolTip("选 cfgeventspawns.xml 里已有坐标的事件分组，把它的坐标复制过来")
        row2.addWidget(self.cmb_copy)
        row2.addWidget(self._lab("复制追加到", "veFieldLab"))
        self.cmb_target = QComboBox()
        self.cmb_target.setObjectName("veInput")
        self.cmb_target.setMinimumWidth(180)
        self.cmb_target.setToolTip("把坐标追加到当前事件")
        row2.addWidget(self.cmb_target)
        self.btn_copy_to = Btn("复制追加", "plain")
        self.btn_copy_to.setToolTip("把所选坐标组的全部坐标追加到当前事件（原事件不动）")
        self.btn_copy_to.clicked.connect(self._copy_to_target)
        row2.addWidget(self.btn_copy_to)
        row2.addStretch(1)
        cv.addLayout(row2)

        self.coord_empty = QLabel("尚未读取。")
        self.coord_empty.setObjectName("veMini")
        self.coord_empty.setVisible(False)
        self.coord_box = QVBoxLayout()
        self.coord_box.setContentsMargins(0, 0, 0, 0)
        self.coord_box.setSpacing(6)
        cv.addLayout(self.coord_box)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 载具事件表（整合事件索引）
    def _ordered_rows(self) -> list[_BundleRow]:
        draft_names = {r.name.lower() for r in self._drafts if r.name}
        out = list(self._drafts)
        for r in self._saved_bundles:
            if r.name.lower() in draft_names:
                continue
            out.append(r)
        return out

    @staticmethod
    def _copy_draft(d: VE.EventDraft) -> VE.EventDraft:
        return VE.EventDraft(
            name=str(d.name or ""), vehicles=[VE.VehiclePick(v.cls, int(v.mn), int(v.mx)) for v in d.vehicles],
            nominal=int(d.nominal), mn=int(d.mn), mx=int(d.mx))

    def _ensure_row_cards(self, row: _BundleRow) -> None:
        """把已保存整合事件的事件定义从磁盘缓存展开成卡片数据（草稿行直接用自带的 cards）。"""
        if row.cards is not None:
            return
        cards: list[dict] = []
        if row.origin == "saved":
            for nm in row.events:
                hit = self._all_defs.get(nm)
                if hit is None:
                    continue
                cards.append({"draft": self._copy_draft(hit[2]), "saved": True})
        row.cards = cards

    @staticmethod
    def _row_complete(row: _BundleRow) -> bool:
        return row.complete

    @classmethod
    def _row_color(cls, row: _BundleRow) -> QColor:
        """行颜色：草稿=灰，缺坐标 / 缺配件 / 事件缺失=黄，完整=正文色。"""
        if row.origin == "draft":
            return QColor(T.TEXT_DIM)
        return QColor(T.TEXT) if cls._row_complete(row) else QColor(T.WARN)

    @staticmethod
    def _short_names(names: list[str], limit: int = 4) -> str:
        return "、".join(names[:limit]) + ("…" if len(names) > limit else "")

    def _row_tooltip(self, row: _BundleRow) -> str:
        if row.origin == "draft":
            cards = row.cards or []
            ev_names = [str(c["draft"].name or "").strip() for c in cards]
            ev_names = [x for x in ev_names if x]
            lines = [f"草稿整合事件「{row.label}」（还没写入内部索引，灰色）",
                     f"含 {len(cards)} 个事件" + (f"：{self._short_names(ev_names, 5)}" if ev_names else ""),
                     "第 1 步点「写入事件文件并安装到核心」后才会生效"]
            return "\n".join(lines)
        lines = [f"整合事件「{row.label}」（组名，软件内部索引）",
                 f"含 {len(row.events)} 个事件：{self._short_names(row.events, 5) or '（空）'}",
                 f"事件文件：{row.event_file or '（按事件分别写入）'}"]
        lack: list[str] = []
        if row.missing_coord:
            lack.append(f"缺坐标 {len(row.missing_coord)} 个")
        if row.missing_attach:
            lack.append(f"缺配件 {len(row.missing_attach)} 个")
        if row.missing_defs:
            lack.append(f"事件定义缺失 {len(row.missing_defs)} 个")
        lines.append("状态：" + (" / ".join(lack) + "（黄色）" if lack else "完整"))
        if row.missing_coord:
            lines.append("缺坐标事件：" + self._short_names(row.missing_coord, 5))
        if row.missing_attach:
            lines.append("缺配件事件：" + self._short_names(row.missing_attach, 5))
        if row.missing_defs:
            lines.append("事件定义找不到：" + self._short_names(row.missing_defs, 5))
        lines.append("双击 → 跳到第 1 步「载具事件」并显示这个整合事件的状态")
        return "\n".join(lines)

    def _fill_table(self, select_row: _BundleRow | None = None,
                    select_name: str | None = None) -> int:
        """重建载具事件表控件（不发 currentRowChanged），返回应选中的行下标（-1 表示无行）。"""
        want_name = select_name if select_name is not None else self._select_after_reload
        self._select_after_reload = None
        self._rebuilding = True
        self.event_list.blockSignals(True)
        self.event_list.clear()
        ordered = self._ordered_rows()
        self._rows = ordered
        for row in ordered:
            it = QListWidgetItem(row.label)
            it.setForeground(QBrush(self._row_color(row)))
            it.setToolTip(self._row_tooltip(row))
            self.event_list.addItem(it)
        idx = -1
        if select_row is not None:
            idx = next((i for i, r in enumerate(ordered) if r is select_row), -1)
        if idx < 0 and want_name is not None:
            idx = next((i for i, r in enumerate(ordered) if r.name == want_name), -1)
        if idx < 0 and self._active is not None:
            if self._active.origin == "draft" and self._active in ordered:
                idx = ordered.index(self._active)
            elif self._active.name:
                idx = next((i for i, r in enumerate(ordered) if r.name == self._active.name), -1)
        if idx < 0 and ordered:
            idx = 0
        if idx >= 0:
            self.event_list.setCurrentRow(idx)
        self.event_list.blockSignals(False)
        self._rebuilding = False
        return idx

    def _rebuild_table(self, select_row: _BundleRow | None = None,
                       select_name: str | None = None) -> None:
        idx = self._fill_table(select_row=select_row, select_name=select_name)
        self.btn_delete_event.setEnabled(bool(self._rows))
        if idx >= 0:
            self._active = None
            self._on_table_row_changed(idx)
        else:
            self._active = None
            self._load_active()

    def _update_row_item(self, row: _BundleRow) -> None:
        try:
            idx = self._rows.index(row)
        except ValueError:
            return
        it = self.event_list.item(idx)
        if it is None:
            return
        it.setText(row.label)
        it.setForeground(QBrush(self._row_color(row)))
        it.setToolTip(self._row_tooltip(row))

    def _on_table_row_changed(self, idx: int) -> None:
        if self._rebuilding:
            return
        row = self._rows[idx] if 0 <= idx < len(self._rows) else None
        if row is self._active:
            return
        self._active = row
        self._load_active()

    def _on_table_double_clicked(self, _item: QListWidgetItem) -> None:
        # 双击整合事件：切回第 1 步「载具事件」并显示这个组的当前状态
        self.tabs.set_current(0)
        row = self._active
        if row is None:
            return
        if row.origin == "draft":
            self._set_status(
                0, f"草稿整合事件「{row.label}」：含 {len(row.cards or [])} 个事件（还没写入磁盘）", ok=True)
            return
        bits = [f"含 {len(row.events)} 个事件"]
        if row.missing_coord:
            bits.append(f"缺坐标 {len(row.missing_coord)} 个（{self._short_names(row.missing_coord, 3)}）")
        if row.missing_attach:
            bits.append(f"缺配件 {len(row.missing_attach)} 个（{self._short_names(row.missing_attach, 3)}）")
        if row.missing_defs:
            bits.append(f"事件定义缺失 {len(row.missing_defs)} 个")
        if not row.missing_coord and not row.missing_attach and not row.missing_defs:
            bits.append("完整")
        self._set_status(
            0, f"整合事件「{row.label}」：事件文件 {row.event_file or '（按事件分别写入）'} · " + " · ".join(bits),
            ok=True)

    def _load_active(self) -> None:
        """按选中的整合事件重建右侧：事件卡片（第 1 步）+ 载具配件（第 2 步）+ 坐标卡片（第 3 步）。"""
        self._build_event_cards()
        self._read_event_vehicles(quiet=True)
        self._read_events(quiet=True)
        for i in range(3):
            self._set_status(i, "", ok=True)
        self._apply_problems()
        self._update_event_summary()
        self._update_attach_summary()
        self._update_coord_summary()
        self.btn_delete_event.setEnabled(self._active is not None)

    # ------------------------------------------------------------------ 第 1 步：整合事件里的事件卡片
    def _add_event_card(self, draft: VE.EventDraft, saved: bool) -> _EventDraftCard:
        card = _EventDraftCard(self, draft, saved=saved)
        card.changed.connect(lambda c=card: self._on_event_card_changed(c))
        card.removed.connect(self._on_event_card_removed)
        self.event_box.addWidget(card)
        self.event_cards.append(card)
        return card

    def _build_event_cards(self) -> None:
        self._building = True
        for card in self.event_cards:
            self.event_box.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.event_cards.clear()
        self._building = False
        row = self._active
        if row is not None:
            self._ensure_row_cards(row)
            for spec in row.cards or []:
                self._add_event_card(spec["draft"], bool(spec.get("saved")))
        self._update_event_summary()

    def _on_add_event(self) -> None:
        row = self._active
        if row is None:
            self._set_status(0, "先在左侧载具事件表选一个整合事件，或点「新建」。", ok=False)
            return
        self._ensure_row_cards(row)
        assert row.cards is not None
        spec = {"draft": VE.EventDraft(name="", vehicles=[], nominal=5, mn=3, mx=5), "saved": False}
        row.cards.append(spec)
        card = self._add_event_card(spec["draft"], False)
        card.set_expanded(True)
        if card.ed_name is not None:
            card.ed_name.setFocus()
        self._update_row_item(row)
        self._update_event_summary()
        self._set_status(
            0, f"已给整合事件「{row.label}」添加事件 #{len(row.cards)}：填事件名、目标数 / 最少 / 最多和携带的载具，"
               "再点「写入事件文件并安装到核心」。", ok=True)

    def _on_event_card_changed(self, card: _EventDraftCard | None = None) -> None:
        if self._building:
            return
        row = self._active
        if row is None or row.cards is None or card is None:
            return
        try:
            idx = self.event_cards.index(card)
        except ValueError:
            return
        if 0 <= idx < len(row.cards):
            row.cards[idx]["draft"] = card.to_draft()
        self._update_row_item(row)
        self._update_event_summary()

    def _on_event_card_removed(self, card: _EventDraftCard) -> None:
        row = self._active
        if row is None or row.cards is None:
            return
        try:
            idx = self.event_cards.index(card)
        except ValueError:
            return
        self._building = True
        self.event_cards.pop(idx)
        if 0 <= idx < len(row.cards):
            row.cards.pop(idx)
        self.event_box.removeWidget(card)
        card.hide()
        card.deleteLater()
        self._building = False
        self._update_row_item(row)
        self._update_event_summary()
        self._update_attach_summary()
        self._update_coord_summary()

    def _set_all_events_expanded(self, on: bool) -> None:
        """「全部折叠」/「展开全部」：一次切换当前整合事件里所有事件卡片。"""
        for card in self.event_cards:
            card.set_expanded(on)
        self._update_event_summary()

    def _update_event_summary(self, *_a) -> None:
        if self._building:
            return
        row = self._active
        if row is None:
            self.event_state.setText("在左侧载具事件表选一个整合事件，或点「新建」。")
            self.event_state.setToolTip("")
            self.summary1.setText("还没有整合事件 · 点左侧「新建」开始配置")
            self.btn_save_events.setEnabled(False)
            self.event_empty.setVisible(False)
            return
        self._ensure_row_cards(row)
        cards = self.event_cards
        n_events = len(cards)
        n_veh = sum(sum(1 for v in c.to_draft().vehicles if (v.cls or "").strip()) for c in cards)
        label = row.label
        if row.origin == "draft":
            self.event_state.setText(
                "草稿（未写入）：保存后事件写进事件文件（新事件进托管文件 BM_vehicle_events.xml，"
                "已登记的同名事件就地更新原名文件），并把成员并进这个整合事件。")
            self.event_state.setToolTip(
                "第 1 步保存后，这个整合事件进入载具事件表（内部索引）；之后接着到第 2 / 3 步补配件概率与坐标。")
            self.summary1.setText(
                f"草稿整合事件 {label} · 事件 {n_events} 个 · 载具 {n_veh} 辆 · "
                f"写入 MOD_events/{VE.MANAGED_EVENTS_FILE} 并登记 {VE.CE_CONFIG}（同名已登记事件就地更新）")
        else:
            self.event_state.setText(
                f"来源：{row.event_file or '已登记事件文件'}；含 {n_events} 个事件；保存会更新事件文件并自动备份。")
            self.event_state.setToolTip(
                f"整合事件：{label}\n事件文件：{row.event_file or '（按事件分别写入）'}\n"
                f"成员事件：{'、'.join(row.events) or '（空）'}\n"
                "修改事件 / 载具后点保存：同名事件块原地替换，写前自动备份为 .bak_<时间戳>")
            self.summary1.setText(
                f"整合事件 {label} · 事件 {n_events} 个 · 载具 {n_veh} 辆 · 保存后更新事件文件（自动备份）")
        self.event_empty.setVisible(n_events == 0)
        self.btn_save_events.setEnabled(bool(cards) and not self._problems)
        self._sync_read_tips()

    def _click_save_events(self) -> None:
        if self._mission is None:
            self._set_status(0, "还没有地图配置目录，不能写入。", ok=False)
            return
        row = self._active
        if row is None:
            self._set_status(0, "还没有整合事件：先点左侧「新建」创建或关联一个整合事件。", ok=False)
            return
        if not self.event_cards:
            self._set_status(0, "这个整合事件还没有事件：先点「＋ 添加事件」并填事件名 / 载具，再保存。", ok=False)
            return
        drafts: list[VE.EventDraft] = []
        for i, card in enumerate(self.event_cards, 1):
            d = card.to_draft()
            d.name = (d.name or "").strip()
            if not d.name:
                self._set_status(
                    0, f"第 {i} 个事件还没填事件名：先展开这张事件卡片填事件名（字母 / 数字 / 下划线）再保存。",
                    ok=False)
                if not card.expanded:
                    card.set_expanded(True)
                if card.ed_name is not None:
                    card.ed_name.setFocus()
                return
            if not any((v.cls or "").strip() for v in d.vehicles):
                self._set_status(
                    0, f"事件「{d.name}」还没有载具：先展开这张事件卡片点「＋ 添加载具」填至少 1 辆载具，再保存。",
                    ok=False)
                if not card.expanded:
                    card.set_expanded(True)
                return
            drafts.append(d)
        seen_names: set[str] = set()
        for d in drafts:
            if d.name in seen_names:
                self._set_status(0, f"同一条整合事件里事件名「{d.name}」重复了，请改名或删掉重复的那张卡片。", ok=False)
                return
            seen_names.add(d.name)
        bundle_name = row.name.strip() or drafts[0].name
        src = "新建整合事件" if row.origin == "draft" else "编辑整合事件"
        if not snapshots.request_write_permission(f"保存载具事件「{bundle_name}」"):
            return
        plan = VE.plan_upsert_events(self._mission, drafts, source=src, bundle_name=bundle_name)
        if not plan.ok:
            self._set_status(0, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._reload_meta()
            notes = "；".join(plan.notes) if plan.notes else "没有可写入的改动。"
            self._set_status(0, f"事件没有变化，无需写入（{notes}）", ok=True)
            return
        msg = self._confirm_text(
            f"将保存整合事件「{bundle_name}」的 {len(drafts)} 个事件"
            "（新事件写入并登记经济核心；同名已登记事件就地更新并先备份原文件）：", plan)
        ans = QMessageBox.question(
            self, "确认保存载具事件", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(0, "写入失败：" + "；".join(res.errors), ok=False)
            return
        lines = [f"✓ 已保存整合事件「{bundle_name}」（{len(drafts)} 个事件）："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        lines.append("重启服务器后生效；已切到「载具携带配件概率」页，接着读取载具并补配件。")
        self._drafts = [r for r in self._drafts if r is not row]
        self._select_after_reload = bundle_name
        self._reload_meta()
        self.head_val.setText("✓ 已写入事件")
        self.tabs.set_current(1)
        self._set_status(0, "\n".join(lines), ok=True)
        self.notice.emit("ok", f"整合事件「{bundle_name}」已保存（{len(drafts)} 个事件）")

    # ------------------------------------------------------------------ 第 2 步：配件概率
    def _clear_veh_cards(self) -> None:
        self._building = True
        for card in self.veh_cards:
            self.veh_list_box.removeWidget(card)
            card.hide()                      # 先藏再延迟销毁：比 setParent(None) 快得多
            card.deleteLater()
        self.veh_cards.clear()
        self._building = False
        self._update_attach_summary()

    def _set_all_expanded(self, on: bool) -> None:
        """「全部折叠」/「展开全部」：一次切换所有载具卡片（折叠卡不建配件行控件）。"""
        for card in self.veh_cards:
            card.set_expanded(on)
        self._update_attach_summary()

    def _sync_read_tips(self) -> None:
        """把读取状态写到「读取…」按钮的悬停提示里（页面不占一行文字）。"""
        self.btn_read_vehicles.setToolTip(
            "读取当前整合事件里全部事件携带的载具类名，并对照现有配件表\n" + self.veh_read_info.text())
        self.btn_read_events.setToolTip(
            "读取当前整合事件里每个事件在 cfgeventspawns.xml 里的坐标分组\n" + self.pos_read_info.text())

    def _active_vehicles(self) -> list[str]:
        """当前整合事件的载具类名：取第 1 步全部事件卡片里现在的值（可能是还没保存的修改）。"""
        out: list[str] = []
        for c in self.event_cards:
            for v in c.to_draft().vehicles:
                cls = (v.cls or "").strip()
                if cls and cls not in out:
                    out.append(cls)
        return out

    def _active_event_names(self) -> list[str]:
        """当前整合事件里已填名字的事件名（按卡片顺序，去重）。"""
        out: list[str] = []
        for c in self.event_cards:
            nm = (c.to_draft().name or "").strip()
            if nm and nm not in out:
                out.append(nm)
        return out

    def _read_event_vehicles(self, quiet: bool = False) -> None:
        self._clear_veh_cards()
        row = self._active
        if row is None:
            self.veh_read_info.setText("尚未读取 · 先在左侧载具事件表选一个整合事件或点「新建」")
            if not quiet:
                self._set_status(1, "还没有选中的整合事件：先在左侧载具事件表选一个整合事件或点「新建」。", ok=False)
            self._update_attach_summary()
            self._sync_read_tips()
            return
        if self._mission is None or not self._mission.is_dir():
            self.veh_read_info.setText("尚未读取 · 还没有地图配置目录")
            if not quiet:
                self._set_status(1, self._errors_text(self._problems), ok=False)
            self._update_attach_summary()
            self._sync_read_tips()
            return
        vehs = self._active_vehicles()
        label = row.label
        n_events = len(self.event_cards)
        if not vehs:
            self.veh_read_info.setText(f"整合事件「{label}」还没有载具 · 先在第 1 步添加事件 / 载具")
            if not quiet:
                self._set_status(
                    1, "这个整合事件还没有载具：先在第 1 步「载具事件」里添加事件和载具，再点「读取事件载具」。",
                    ok=False)
            self._update_attach_summary()
            self._sync_read_tips()
            return
        evs_by_cls: dict[str, list[str]] = {}
        for c in self.event_cards:
            d = c.to_draft()
            nm = (d.name or "").strip() or "（未命名事件）"
            for v in d.vehicles:
                cls = (v.cls or "").strip()
                if cls:
                    evs_by_cls.setdefault(cls, [])
                    if nm not in evs_by_cls[cls]:
                        evs_by_cls[cls].append(nm)
        n_missing = n_ours = n_other = 0
        self._building = True
        for cls in vehs:
            info = self._spawn_index.get(cls)
            if info is None:
                status = "missing"
                rows = list(self._import_pool.get(cls, [])) if self._import_pool else []
                n_missing += 1
            else:
                src, existing = info
                rows = list(existing)
                if src.ours:
                    status = "ours"
                    n_ours += 1
                else:
                    status = "other"
                    n_other += 1
            src_label = info[0].label if info is not None else ""
            card = _VehicleAttCard(self, cls, evs_by_cls.get(cls, [label]), status, rows,
                                   source_label=src_label)
            card.changed.connect(self._update_attach_summary)
            self.veh_list_box.addWidget(card)
            self.veh_cards.append(card)
        self._building = False
        self.veh_read_info.setText(
            f"整合事件「{label}」：{n_events} 个事件 · {len(vehs)} 辆载具（缺配件 {n_missing} · 本页已配 {n_ours}"
            f" · 其它文件已有配置 {n_other}）")
        if not quiet:
            self._set_status(
                1, f"已读取整合事件「{label}」的 {len(vehs)} 辆载具（{n_events} 个事件）：缺配件 {n_missing} 辆、"
                   f"本页已配 {n_ours} 辆、其它文件已有配置 {n_other} 辆；"
                   "点载具名可折叠 / 展开，改完配件点保存。", ok=True)
        self._update_attach_summary()
        self._sync_read_tips()

    def _update_attach_summary(self, *_a) -> None:
        if self._building:
            return
        row = self._active
        cards = self.veh_cards
        if row is None:
            txt = "尚未读取 · 先在左侧载具事件表选一个整合事件或点「新建」"
        elif not cards:
            txt = "尚未读取载具 · 点「读取事件载具」读取当前整合事件的载具类名"
        else:
            filled = sum(1 for c in cards
                         if any(item for item, _ch, _cnt in c.raw_rows()))
            others = sum(1 for c in cards if c.status == "other")
            ours = sum(1 for c in cards if c.status == "ours")
            missing = len(cards) - others - ours
            txt = (f"整合事件「{row.label}」：载具 {len(cards)} 辆 · 已填配件 {filled} 辆（缺配件 {missing} · "
                   f"本页已配 {ours} · 已有配置 {others}）· 写入 MOD_spawnabletypes/{VE.MANAGED_SPAWN_FILE}，"
                   "已有配置的就地更新原文件")
        self.summary2.setText(txt)
        self.btn_save_attach.setEnabled(not self._problems and bool(cards))

    def _click_save_attach(self) -> None:
        if self._mission is None:
            self._set_status(1, "还没有地图配置目录，不能写入。", ok=False)
            return
        if not self.veh_cards:
            self._set_status(1, "还没有读取载具：先点「读取事件载具」。", ok=False)
            return
        entries: list[VE.VehicleAttachDraft] = []
        for c in self.veh_cards:
            rows = [VE.AttachPick(item.strip(), float(ch), int(cnt))
                    for item, ch, cnt in c.raw_rows() if item.strip()]
            if rows:
                entries.append(VE.VehicleAttachDraft(c.cls, rows))
        if not entries:
            self._set_status(
                1, "还没有填写任何配件：先给载具填上配件类名、概率、数量再保存。", ok=False)
            return
        if not snapshots.request_write_permission("保存载具携带配件配置"):
            return
        plan = VE.plan_save_attachments(self._mission, entries)
        if not plan.ok:
            self._set_status(1, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._reload_meta()
            self._read_event_vehicles(quiet=True)
            self._set_status(1, "配件配置没有变化，无需写入。", ok=True)
            return
        msg = self._confirm_text("将写入配件配置并登记进经济核心：", plan)
        ans = QMessageBox.question(
            self, "确认写入配件配置", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(1, "写入失败：" + "；".join(res.errors), ok=False)
            return
        lines = ["✓ 已写入配件并登记进经济核心："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        lines.append("重启服务器后生效；已切到「载具生成坐标」页，接着补坐标。")
        self._reload_meta()
        self._read_event_vehicles(quiet=True)
        self.head_val.setText("✓ 已写入配件")
        self.tabs.set_current(2)
        self._set_status(1, "\n".join(lines), ok=True)
        self.notice.emit("ok", f"配件配置已写入经济核心（{len(entries)} 辆载具）")

    # ------------------------------------------------------------------ 第 3 步：生成坐标
    def _clear_coord_cards(self) -> None:
        self._building = True
        for card in self.coord_cards:
            self.coord_box.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.coord_cards.clear()
        self._building = False
        self._update_coord_summary()

    def _refresh_copy_combo(self) -> None:
        cur = self.cmb_copy.currentData()
        self.cmb_copy.blockSignals(True)
        self.cmb_copy.clear()
        added = 0
        for name, pts in self._coord_groups.items():
            if pts:
                self.cmb_copy.addItem(f"{name}（{len(pts)} 个坐标）", name)
                added += 1
        if not added:
            self.cmb_copy.addItem("（没有可复制的坐标组）", "")
        else:
            idx = self.cmb_copy.findData(cur) if cur else -1
            if idx >= 0:
                self.cmb_copy.setCurrentIndex(idx)
        self.cmb_copy.blockSignals(False)
        self._refresh_copy_enabled()

    def _refresh_target_combo(self) -> None:
        cur = self.cmb_target.currentData()
        self.cmb_target.blockSignals(True)
        self.cmb_target.clear()
        for card in self.coord_cards:
            self.cmb_target.addItem(f"{card.name}（{card.valid_count()} 个）", card.name)
        if not self.coord_cards:
            self.cmb_target.addItem("（先点「读取事件」）", "")
        else:
            idx = self.cmb_target.findData(cur) if cur else -1
            if idx >= 0:
                self.cmb_target.setCurrentIndex(idx)
        self.cmb_target.blockSignals(False)
        self._refresh_copy_enabled()

    def _refresh_copy_enabled(self) -> None:
        has_src = bool(self.cmb_copy.currentData())
        has_tgt = bool(self.coord_cards) and bool(self.cmb_target.currentData())
        self.btn_copy_to.setEnabled(has_src and has_tgt)

    def _read_events(self, quiet: bool = False) -> None:
        self._clear_coord_cards()
        self._refresh_target_combo()
        row = self._active
        if row is None:
            self.pos_read_info.setText("尚未读取 · 先在左侧载具事件表选一个整合事件或点「新建」")
            if not quiet:
                self._set_status(2, "还没有选中的整合事件：先在左侧载具事件表选一个整合事件或点「新建」。", ok=False)
            self._update_coord_summary()
            self._sync_read_tips()
            return
        if self._mission is None or not self._mission.is_dir():
            self.pos_read_info.setText("尚未读取 · 还没有地图配置目录")
            if not quiet:
                self._set_status(2, self._errors_text(self._problems), ok=False)
            self._update_coord_summary()
            self._sync_read_tips()
            return
        names = self._active_event_names()
        if not names:
            self.pos_read_info.setText("整合事件里还没有事件名 · 先在第 1 步添加事件并填事件名")
            if not quiet:
                self._set_status(2, "整合事件里还没有事件名：先在第 1 步「载具事件」添加事件并填事件名。", ok=False)
            self._update_coord_summary()
            self._sync_read_tips()
            return
        label = row.label
        self._building = True
        for name in names:
            if name in self._import_coords:
                pts = list(self._import_coords[name])
                flabel = "关联载入的坐标（待写入 cfgeventspawns.xml）"
            else:
                pts = list(self._coord_groups.get(name, []))
                flabel = f"{VE.COORDS_FILE}"
            card = _CoordEventCard(self, name, flabel, pts)
            card.changed.connect(self._on_coord_changed)
            self.coord_box.addWidget(card)
            self.coord_cards.append(card)
        self._building = False
        self._refresh_target_combo()
        total = sum(c.valid_count() for c in self.coord_cards)
        missing = [c.name for c in self.coord_cards if c.valid_count() == 0]
        if not missing:
            self.pos_read_info.setText(
                f"整合事件「{label}」：{len(names)} 个事件都有坐标（共 {total} 个）")
            if not quiet:
                self._set_status(
                    2, f"已读取整合事件「{label}」：{len(names)} 个事件都有坐标（共 {total} 个）。", ok=True)
        else:
            self.pos_read_info.setText(
                f"整合事件「{label}」：{len(names)} 个事件 · 缺坐标 {len(missing)} 个（已填 {total} 个）")
            if not quiet:
                miss_txt = "、".join(missing[:4]) + ("…" if len(missing) > 4 else "")
                self._set_status(
                    2, f"已读取整合事件「{label}」：{len(names)} 个事件，缺坐标 {len(missing)} 个（{miss_txt}）；"
                       "填好 X / Z 再点「写入 cfgeventspawns.xml」。", ok=True)
        self._update_coord_summary()
        self._sync_read_tips()

    def _on_coord_changed(self, *_a) -> None:
        if self._building:
            return
        self._refresh_target_combo()
        self._update_coord_summary()

    def _update_coord_summary(self, *_a) -> None:
        if self._building:
            return
        row = self._active
        cards = self.coord_cards
        if row is None:
            self.summary3.setText("尚未读取事件 · 先在左侧载具事件表选一个整合事件，再点「读取事件」")
            self.btn_save_coords.setEnabled(False)
        elif not cards:
            self.summary3.setText(f"整合事件「{row.label}」：还没有可填坐标的事件（先在第 1 步添加事件）")
            self.btn_save_coords.setEnabled(False)
        else:
            total = sum(c.valid_count() for c in cards)
            missing = sum(1 for c in cards if c.valid_count() == 0)
            tag = "（含关联载入，待写入）" if any(c.name in self._import_coords for c in cards) else ""
            self.summary3.setText(
                f"整合事件「{row.label}」：{len(cards)} 个事件 · 已填坐标 {total} 个 · 还缺坐标 {missing} 个{tag} · "
                f"写入 {VE.COORDS_FILE}")
            self.btn_save_coords.setEnabled(not self._problems)
        self._refresh_copy_enabled()

    def _copy_to_target(self) -> None:
        src = str(self.cmb_copy.currentData() or "")
        target = str(self.cmb_target.currentData() or "")
        if not src:
            self._set_status(2, "没有可复制的坐标组（cfgeventspawns.xml 里还没有带坐标的事件分组）。",
                             ok=False)
            return
        if not target:
            self._set_status(2, "先点「读取事件」确认要追加到的事件。", ok=False)
            return
        pts = self._coord_groups.get(src) or []
        card = next((c for c in self.coord_cards if c.name == target), None)
        if not pts or card is None:
            self._set_status(2, "所选坐标组或目标事件不可用。", ok=False)
            return
        card.append_positions(pts)
        self._set_status(
            2, f"已把「{src}」的 {len(pts)} 个坐标追加到「{target}」"
               f"（还要点「写入 {VE.COORDS_FILE}」才生效）。", ok=True)

    def _click_save_coords(self) -> None:
        if self._mission is None:
            self._set_status(2, "还没有地图配置目录，不能写入。", ok=False)
            return
        if not self.coord_cards:
            self._set_status(2, "还没有读取事件：先在左侧载具事件表选一个整合事件。", ok=False)
            return
        entries: list[VE.CoordDraft] = []
        for c in self.coord_cards:
            rows = c.raw_rows()
            if any(x or z or a for x, z, a in rows):
                entries.append(VE.CoordDraft(c.name, [VE.PosPick(x, z, a) for x, z, a in rows]))
        if not entries:
            self._set_status(
                2, "还没有填写任何坐标：给整合事件里的事件添加坐标（X / Z）后再保存。", ok=False)
            return
        if not snapshots.request_write_permission("保存载具事件生成坐标"):
            return
        plan = VE.plan_save_coords(self._mission, entries)
        if not plan.ok:
            self._set_status(2, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._reload_meta()
            self._read_events(quiet=True)
            self._set_status(2, "坐标没有变化，无需写入。", ok=True)
            return
        msg = self._confirm_text(
            "将把事件坐标合并写进 cfgeventspawns.xml（同名分组原地替换，其余内容原样保留）：", plan)
        ans = QMessageBox.question(
            self, "确认写入生成坐标", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(2, "写入失败：" + "；".join(res.errors), ok=False)
            return
        lines = ["✓ 已写入事件坐标："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        lines.append("重启服务器后生效。")
        for c in self.coord_cards:
            self._import_coords.pop(c.name, None)
        self._reload_meta()
        self._read_events(quiet=True)
        self.head_val.setText("✓ 已写入坐标")
        self._set_status(2, "\n".join(lines), ok=True)
        self.notice.emit("ok", f"已把 {len(entries)} 个事件的坐标写入 {VE.COORDS_FILE}")

    # ------------------------------------------------------------------ 新建 / 关联 / 删除
    def _choose_new_mode(self) -> str | None:
        dlg = _NewModeDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.choice
        return None

    def _ask_link_files(self) -> dict | None:
        """关联弹窗：返回 {"bundle_name": 组名, "paths": {events/spawn/coords: 路径}}。"""
        dlg = _LinkFilesDialog(self, self._mission)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return {"bundle_name": dlg.bundle_name, "paths": dict(dlg.paths)}
        return None

    def _find_row_by_name(self, name: str) -> _BundleRow | None:
        low = (name or "").strip().lower()
        if not low:
            return None
        for r in self._ordered_rows():
            if (r.name or "").strip().lower() == low:
                return r
        return None

    def _row_event_names(self, row: _BundleRow) -> list[str]:
        if row.origin == "draft":
            out: list[str] = []
            for c in row.cards or []:
                nm = str(c["draft"].name or "").strip()
                if nm and nm not in out:
                    out.append(nm)
            return out
        return list(row.events)

    def _warn_duplicate_name(self, name: str) -> bool:
        """组名已在载具事件表里 → 提示并返回 True。"""
        hit = self._find_row_by_name(name)
        if hit is None:
            return False
        self._set_status(
            0, f"载具事件表里已经有同名整合事件「{hit.label}」：请换一个组名，"
               "或直接选中它继续编辑 / 删除。", ok=False)
        return True

    def _on_new_clicked(self) -> None:
        if self._mission is None or not self._mission.is_dir():
            self._set_status(0, "还没有地图配置目录（先在主界面绑定服务器），不能新建 / 关联事件。", ok=False)
            return
        mode = self._choose_new_mode()
        if mode == "new":
            dlg = _BundleNameDialog(self, "新建整合事件")
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            if self._warn_duplicate_name(dlg.name):
                return
            self._start_new_event(dlg.name)
        elif mode == "link":
            got = self._ask_link_files()
            if not got:
                return
            self._start_link_import(str(got.get("bundle_name") or ""), dict(got.get("paths") or {}))

    def _start_new_event(self, bundle_name: str) -> None:
        self._import_pool = None
        row = _BundleRow(
            name=bundle_name, origin="draft",
            cards=[{"draft": VE.EventDraft(name="", vehicles=[], nominal=5, mn=3, mx=5), "saved": False}])
        self._drafts.append(row)
        self._rebuild_table(select_row=row)
        self.tabs.set_current(0)
        if self.event_cards:
            first = self.event_cards[0]
            first.set_expanded(True)
            if first.ed_name is not None:
                first.ed_name.setFocus()
        self._set_status(
            0, f"新建整合事件「{bundle_name}」：第 1 步填事件名、目标数 / 最少 / 最多和携带的载具"
               "（点「＋ 添加事件」可再加一个事件），再点「写入事件文件并安装到核心」。"
               f"组名「{bundle_name}」只记在载具事件表（内部索引）里。", ok=True)

    def _read_text_file(self, p: str, what: str, problems: list[str]) -> str | None:
        try:
            return Path(p).read_bytes().decode(
                "utf-8-sig" if Path(p).read_bytes().startswith(b"\xef\xbb\xbf") else "utf-8",
                errors="strict")
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(f"读取{what}失败：{exc}")
            return None

    def _start_link_import(self, bundle_name: str, paths: dict[str, str]) -> None:
        bundle_name = (bundle_name or "").strip()
        if not bundle_name:
            self._set_status(0, "关联载入前必须先给整合事件起组名。", ok=False)
            return
        if self._warn_duplicate_name(bundle_name):
            return
        if not paths:
            return
        problems: list[str] = []
        ev_defs: list[VE.EventDraft] = []
        skipped_ev = 0
        coord_import: dict[str, list[VE.PosPick]] = {}
        pool: dict[str, list[VE.AttachPick]] = {}
        if paths.get("events"):
            text = self._read_text_file(paths["events"], "事件文件", problems)
            if text is not None:
                ev_defs, skipped_ev = VE.import_event_defs(text)
                if not ev_defs:
                    problems.append("事件文件里没有解析到载具事件（需要 <event name=…> 的 events XML）")
        if paths.get("coords"):
            text = self._read_text_file(paths["coords"], "坐标文件", problems)
            if text is not None:
                keep = {d.name for d in ev_defs} if ev_defs else None
                coord_import = VE.import_coord_groups(text, keep)
                if not coord_import:
                    problems.append("坐标文件里没有解析到载具事件的坐标分组（<event name=…><pos …/>）")
        if paths.get("spawn"):
            text = self._read_text_file(paths["spawn"], "配件概率文件", problems)
            if text is not None:
                pool = VE.parse_spawn_types(text)
                if not pool:
                    problems.append("配件概率文件里没有解析到任何 <type name=…> 载具配件配置")
        if problems:
            self._set_status(0, "关联文件解析失败：" + "；".join(problems), ok=False)
            return

        # 只是载入内存（还没写盘）：事件进这个整合事件的卡片，坐标 / 配件按事件名 / 载具类名挂好
        self._import_pool = pool or None
        cards: list[dict] = []
        card_names: set[str] = set()
        for d in ev_defs:
            cards.append({"draft": d, "saved": False})
            card_names.add(d.name)
        for gname, pts in coord_import.items():
            self._import_coords[gname] = list(pts)
            if gname not in card_names:
                cards.append({"draft": VE.EventDraft(name=gname, vehicles=[], nominal=5, mn=3, mx=5),
                              "saved": False})
                card_names.add(gname)
        if not cards and pool:
            cards.append({"draft": VE.EventDraft(name="", vehicles=[], nominal=5, mn=3, mx=5),
                          "saved": False})
        if not cards:
            self._set_status(0, "没有可载入的内容。", ok=False)
            return
        row = _BundleRow(name=bundle_name, origin="draft", cards=cards)
        self._drafts.append(row)
        self._rebuild_table(select_row=row)
        self.tabs.set_current(0)
        bits: list[str] = []
        if ev_defs:
            extra = f"（跳过非载具事件 {skipped_ev} 个）" if skipped_ev else ""
            bits.append(f"事件 {len(ev_defs)} 个{extra}")
        if coord_import:
            bits.append(f"坐标 {len(coord_import)} 组")
        if pool:
            bits.append(f"配件概率 {len(pool)} 类载具")
        msg = f"已关联载入整合事件「{bundle_name}」（还没写入磁盘）：" + "、".join(bits) + "。"
        if ev_defs:
            msg += "第 1 步检查事件卡片后点「写入事件文件并安装到核心」，再依次补配件概率 / 生成坐标。"
        elif coord_import:
            msg += "第 1 步给这个整合事件里的事件填好载具与数量并保存（坐标已按事件名载入第 3 步）。"
        else:
            msg += "第 1 步给这个事件起个名字并添加载具。"
        self._set_status(0, msg, ok=True)
        self.notice.emit("ok", f"已关联载入整合事件「{bundle_name}」：" + "、".join(bits))

    def _drop_import_coords_for(self, row: _BundleRow) -> None:
        """移除这个草稿整合事件时，顺带清掉只属于它的事件名的关联载入坐标。"""
        if row.origin != "draft":
            return
        names = self._row_event_names(row)
        if not names:
            return
        others: set[str] = set()
        for r in self._drafts:
            if r is row:
                continue
            others.update(self._row_event_names(r))
        for nm in names:
            if nm not in others:
                self._import_coords.pop(nm, None)

    def _on_delete_clicked(self) -> None:
        row = self._active
        if row is None:
            self._set_status(0, "先在左侧载具事件表里选一个要删除的整合事件。", ok=False)
            return
        if row.origin == "draft":
            name = row.label
            n_ev = len(row.cards or [])
            self._drop_import_coords_for(row)
            self._drafts = [r for r in self._drafts if r is not row]
            self._active = None
            self._reload_meta()
            self._set_status(
                0, f"已移除草稿整合事件「{name}」（含 {n_ev} 个事件，还没写入磁盘，不影响任何文件）。", ok=True)
            self.notice.emit("ok", f"已移除草稿整合事件「{name}」")
            return
        if self._mission is None:
            self._set_status(0, "还没有地图配置目录，不能删除。", ok=False)
            return
        name = row.name
        names = self._row_event_names(row)
        if not names:
            self._set_status(0, f"整合事件「{name}」里没有成员事件，无需删除。", ok=False)
            return
        if not snapshots.request_write_permission(f"删除整合事件「{name}」"):
            return
        msg = (
            f"将删除整合事件「{name}」：\n"
            f"· 从事件文件里剪掉它的 {len(names)} 个事件（{self._short_names(names, 5)}）；\n"
            f"· 从 cfgeventspawns.xml 里剪掉同名坐标分组（若有）；\n"
            f"· 从载具事件表内部索引（{VE.MANIFEST_FILE}）移除这条整合事件；\n"
            f"· 配件配置按载具类名共用，不删。\n\n"
            f"写入前会备份原文件；重启服务器后生效。确定删除？")
        ans = QMessageBox.question(
            self, "确认删除整合事件", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        plan = VE.plan_delete_events(self._mission, names, bundle_name=name)
        if not plan.ok:
            self._set_status(0, self._errors_text(plan.errors), ok=False)
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(0, "删除失败：" + "；".join(res.errors), ok=False)
            return
        lines = [f"✓ 已删除整合事件「{name}」（{len(names)} 个事件）："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        self._drop_import_coords_for(row)
        self._active = None
        self._reload_meta()
        self._set_status(0, "\n".join(lines), ok=True)
        self.notice.emit("ok", f"已删除整合事件「{name}」（{len(names)} 个事件）")

    # ------------------------------------------------------------------ 状态 / 上下文
    def _set_status(self, idx: int, text: str, ok: bool = True) -> None:
        labels = [self.status1, self.status2, self.status3]
        lab = labels[idx]
        lab.setText(text)
        lab.setVisible(bool(text))
        lab.setStyleSheet(f"color:{T.ACCENT if ok else T.WARN};")

    @staticmethod
    def _errors_text(errors: list[str], limit: int = 6) -> str:
        if not errors:
            return "操作失败，请重试。"
        text = "；".join(errors[:limit])
        if len(errors) > limit:
            text += f"…（共 {len(errors)} 条）"
        return text

    @staticmethod
    def _confirm_text(head: str, plan: VE.Plan) -> str:
        return _confirm_text(head, plan)

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)

    def _sync_head(self) -> None:
        self.head_key.setText(
            f"MOD_events/{VE.MANAGED_EVENTS_FILE} · MOD_spawnabletypes/{VE.MANAGED_SPAWN_FILE}"
            f" · {VE.COORDS_FILE}")
        self.head_key.setToolTip(str(self._mission) if self._mission else "")
        cur = self.head_val.text()
        if self._mission is None or not self._mission.is_dir():
            self.head_val.setText("未绑定地图")
        elif self._problems:
            self.head_val.setText("缺少文件")
        elif cur in ("—", "缺少文件", "未绑定地图"):
            self.head_val.setText("就绪")

    def _apply_problems(self) -> None:
        if self._problems:
            msg = "缺少文件，暂时不能写入：" + "；".join(self._problems)
            for i in range(3):
                self._set_status(i, msg, ok=False)
            self._had_problems = True
        elif self._had_problems:
            for i in range(3):
                self._set_status(i, "", ok=True)
            self._had_problems = False

    def _mission_signature(self) -> tuple:
        """相关文件签名（路径 + mtime_ns + size）：文件没变就不用整页重读重建。"""
        m = self._mission
        if m is None or not m.is_dir():
            return ()
        paths: list[Path] = [
            m / "db" / VE.EVENTS_FILE,
            m / VE.COORDS_FILE,
            m / VE.SPAWN_LEGACY,
            m / "db" / VE.SPAWN_FILE,
            m / VE.CE_CONFIG,
            VE._manifest_path(m),
            VE.managed_events_path(m),
            VE.managed_spawn_path(m),
        ]
        try:
            paths += [p for _l, p in VE.registered_event_files(m)]
            paths += [p for _l, p in VE.registered_spawn_files(m)]
        except Exception:  # noqa: BLE001
            pass
        sig: list[tuple[str, int, int]] = []
        for p in paths:
            try:
                st = p.stat()
                sig.append((str(p).lower(), st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((str(p).lower(), 0, -1))
        return tuple(sig)

    def _reload_meta(self) -> None:
        """重读经济核心 / 坐标 / 事件表缓存（保留草稿与关联载入内容）。"""
        self._problems = []
        self._existing_events = set()
        self._vehicle_suggestions = []
        self._att_suggestions = []
        self._spawn_sources = []
        self._spawn_index = {}
        self._coord_groups = {}
        self._managed = []
        self._all_defs = {}
        self._saved_bundles = []
        m = self._mission
        if m is None or not m.is_dir():
            self._problems.append("还没有地图配置目录（先在主界面绑定服务器）")
        else:
            if not (m / "db" / VE.EVENTS_FILE).is_file():
                self._problems.append(f"缺少 db/{VE.EVENTS_FILE}（经济核心事件文件）")
            self._existing_events = VE.all_event_names(m)
            self._vehicle_suggestions = VE.vehicle_suggestions_all(m)
            self._spawn_sources, self._spawn_index = VE.spawn_type_index(m)
            self._att_suggestions = VE.item_suggestions_all(m)
            self._coord_groups = VE.coord_groups(m)
            self._managed = VE.managed_events(m)
            self._all_defs = VE.event_defs(m)
            groups = self._coord_groups
            _srcs, tindex = VE.spawn_type_index(m)
            for b in VE.load_manifest(m).get("bundles", []):
                st = VE.bundle_status(m, b, defs=self._all_defs,
                                      groups=groups, tindex=tindex)
                ev_names = [e.name for e in st.events if e.name]
                if not ev_names:
                    ev_names = [str(x) for x in (b.get("events") or []) if x]
                self._saved_bundles.append(_BundleRow(
                    name=VE.bundle_name_of(b),
                    origin="saved",
                    events=ev_names,
                    event_file=st.event_file,
                    spawn_file=st.spawn_file,
                    source=str(b.get("source", "") or ""),
                    missing_coord=[e.name for e in st.events if e.coord_state != "ok"],
                    missing_attach=[e.name for e in st.events
                                    if e.attach_state == "missing" and e.missing_vehicles],
                    missing_defs=[e.name for e in st.events if e.name not in self._all_defs],
                    cards=None,
                ))
        # 共享建议模型：只在建议列表真的变化时一次性更新（所有下拉共用，不逐行重建）
        if self._veh_model.stringList() != self._vehicle_suggestions:
            self._veh_model.setStringList(self._vehicle_suggestions)
        if self._att_model.stringList() != self._att_suggestions:
            self._att_model.setStringList(self._att_suggestions)
        for c in self.event_cards:
            c.apply_vehicle_suggestions(self._vehicle_suggestions)
        for c in self.veh_cards:
            c.apply_item_suggestions(self._att_suggestions)
        self._refresh_copy_combo()
        self._sync_head()
        self._apply_problems()
        self._rebuild_table()
        self._update_event_summary()
        self._update_attach_summary()
        self._update_coord_summary()
        self._sync_read_tips()
        self._meta_sig = self._mission_signature()

    def _reset_for_mission(self) -> None:
        self._drafts = []
        self._rows = []
        self._saved_bundles = []
        self._all_defs = {}
        self._import_coords = {}
        self._import_pool = None
        self._select_after_reload = None
        self._active = None
        for i in range(3):
            self._set_status(i, "", ok=True)
        self._had_problems = False
        self.head_val.setText("—")
        self.tabs.set_current(0)
        self._on_tab_changed(0)
        self._building = True
        for card in self.event_cards:
            self.event_box.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.event_cards.clear()
        self._clear_veh_cards()
        self._clear_coord_cards()
        self._building = False

    def set_context(self, mission: Path | None) -> None:
        """进入功能时调用：换了地图就重置；同一地图且磁盘没变只同步状态，不整页重读重建。"""
        p = Path(mission) if mission else None
        switched = False
        if p != self._mission:
            self._mission = p
            self._reset_for_mission()
            switched = True
        if not switched and p is not None and p.is_dir() \
                and self._meta_sig is not None and self._meta_sig == self._mission_signature():
            self._sync_head()
            return
        self._reload_meta()
