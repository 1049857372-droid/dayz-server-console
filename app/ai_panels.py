"""AI 配置编辑面板与弹窗（装备 Loadouts / 掉落 LootDrops / AI 数值 AISettings）。

- LoadoutPanel：按部位折叠卡片，每个部位一张小表格列出「穿什么 / 物品池」，
  双击行编辑，底部工具栏只保留「添加 / 删除 / 上移 / 下移」。
- DropEditor：AI 掉落表格（类名 + 概率），双击行编辑，工具栏「添加 / 删除」。
- AiSettingsPanel：按分组自动生成 AI 数值 / 开关 / 列表表单，改哪个写哪个（内存态，保存写盘）。
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import exp_ai, theme_v2 as T
from .mod_cfg_legacy import _fl, _section
from .widgets import Btn


def _short(v: Any) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if x == int(x):
        return str(int(x))
    return f"{x:.4f}".rstrip("0").rstrip(".")


def _spin(lo: float, hi: float, dec: int = 4, step: float = 0.05) -> QDoubleSpinBox:
    sp = QDoubleSpinBox()
    sp.setRange(lo, hi)
    sp.setDecimals(dec)
    sp.setSingleStep(step)
    return sp


# ================================================================ 装备物品弹窗
class LoadoutItemDialog(QDialog):
    """添加 / 编辑一件装备（或物品栏物品）。只改用户实际动过的字段，其余原样保留。"""

    def __init__(self, parent: QWidget | None = None, item: dict | None = None) -> None:
        super().__init__(parent)
        self._item = item
        self._result: dict | None = None
        self.setWindowTitle("编辑装备物品" if item is not None else "添加装备物品")
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(8)
        t = QLabel(self.windowTitle())
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)

        if item is not None:
            cls = str(item.get("ClassName") or "")
            chance = exp_ai.item_num(item, "Chance", 1.0)
            qmin, qmax = exp_ai.item_qty(item)
            h = exp_ai.item_health(item)
            hmin, hmax = h if h is not None else (0.7, 1.0)
            self._had_qty = isinstance(item.get("Quantity"), dict)
            self._had_health = h is not None
        else:
            cls, chance, qmin, qmax, hmin, hmax = "", 1.0, 0.0, 0.0, 0.7, 1.0
            self._had_qty = True
            self._had_health = True

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.ed_cls = QLineEdit(cls)
        self.ed_cls.setPlaceholderText("物品类名，如 GorkaHelmet_Yeet")
        self.sp_chance = _spin(0.0, 1.0, 4, 0.05)
        self.sp_qmin = _spin(0.0, 1_000_000.0, 3, 1.0)
        self.sp_qmax = _spin(0.0, 1_000_000.0, 3, 1.0)
        self.sp_hmin = _spin(0.0, 1.0, 4, 0.05)
        self.sp_hmax = _spin(0.0, 1.0, 4, 0.05)
        self.sp_achance = _spin(0.0, 1.0, 4, 0.05)
        self.sp_cchance = _spin(0.0, 1.0, 4, 0.05)
        for sp, v in ((self.sp_chance, chance), (self.sp_qmin, qmin), (self.sp_qmax, qmax),
                      (self.sp_hmin, hmin), (self.sp_hmax, hmax),
                      (self.sp_achance, 1.0), (self.sp_cchance, 1.0)):
            sp.setValue(float(v))
        self.sp_achance.setToolTip("新增配件条目的出现概率（已有配件保持原值）")
        self.sp_cchance.setToolTip("新增物品栏条目的出现概率（已有条目保持原值）")
        grid.addWidget(_fl("类名"), 0, 0)
        grid.addWidget(self.ed_cls, 0, 1, 1, 3)
        grid.addWidget(_fl("概率"), 1, 0)
        grid.addWidget(self.sp_chance, 1, 1)
        grid.addWidget(_fl("数量 Min"), 1, 2)
        grid.addWidget(self.sp_qmin, 1, 3)
        grid.addWidget(_fl("数量 Max"), 2, 0)
        grid.addWidget(self.sp_qmax, 2, 1)
        grid.addWidget(_fl("耐久 Min"), 2, 2)
        grid.addWidget(self.sp_hmin, 2, 3)
        grid.addWidget(_fl("耐久 Max"), 3, 0)
        grid.addWidget(self.sp_hmax, 3, 1)
        grid.addWidget(_fl("新增配件概率"), 3, 2)
        grid.addWidget(self.sp_achance, 3, 3)
        grid.addWidget(_fl("新增物品栏概率"), 4, 0)
        grid.addWidget(self.sp_cchance, 4, 1)
        lay.addLayout(grid)

        lay.addWidget(_fl("配件（每行：槽位|类名，槽位可省略）"))
        self.ed_attach = QPlainTextEdit()
        self.ed_attach.setFixedHeight(64)
        self.ed_attach.setPlaceholderText("weaponOptics|HoloOptic")
        lay.addWidget(self.ed_attach)
        lay.addWidget(_fl("物品栏内容（每行一个类名）"))
        self.ed_cargo = QPlainTextEdit()
        self.ed_cargo.setFixedHeight(64)
        self.ed_cargo.setPlaceholderText("Bandage")
        lay.addWidget(self.ed_cargo)
        self.ed_attach.setPlainText(exp_ai.attachment_lines(item) if item is not None else "")
        self.ed_cargo.setPlainText(exp_ai.cargo_lines(item) if item is not None else "")

        self._init = {
            "chance": self.sp_chance.value(), "qmin": self.sp_qmin.value(),
            "qmax": self.sp_qmax.value(), "hmin": self.sp_hmin.value(),
            "hmax": self.sp_hmax.value(),
        }
        self._init_attach = self.ed_attach.toPlainText()
        self._init_cargo = self.ed_cargo.toPlainText()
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

    def _changed(self, name: str) -> bool:
        w = {"chance": self.sp_chance, "qmin": self.sp_qmin, "qmax": self.sp_qmax,
             "hmin": self.sp_hmin, "hmax": self.sp_hmax}[name]
        return abs(w.value() - self._init[name]) > 1e-9

    def _ok(self) -> None:
        cls = self.ed_cls.text().strip()
        if not cls:
            self.lbl_err.setText("物品类名不能为空")
            return
        ach, cch = self.sp_achance.value(), self.sp_cchance.value()
        if self._item is None:
            item = exp_ai.new_item(cls, self.sp_chance.value(), self.sp_qmin.value(),
                                   self.sp_qmax.value(), self.sp_hmin.value(), self.sp_hmax.value())
            exp_ai.apply_attachments(item, self.ed_attach.toPlainText(), ach)
            exp_ai.apply_cargo(item, self.ed_cargo.toPlainText(), cch)
            self._result = item
            self.accept()
            return
        item = self._item
        item["ClassName"] = cls
        if self._changed("chance"):
            item["Chance"] = self.sp_chance.value()
        qchg = self._changed("qmin") or self._changed("qmax")
        if qchg:
            q = item.get("Quantity")
            if not isinstance(q, dict):
                q = {"Min": 0.0, "Max": 0.0}
                item["Quantity"] = q
            if self._changed("qmin"):
                q["Min"] = self.sp_qmin.value()
            if self._changed("qmax"):
                q["Max"] = self.sp_qmax.value()
        hchg = self._changed("hmin") or self._changed("hmax")
        if hchg:
            h = item.get("Health")
            if not isinstance(h, list) or not h or not isinstance(h[0], dict):
                h = [{"Min": self.sp_hmin.value(), "Max": self.sp_hmax.value(), "Zone": ""}]
                item["Health"] = h
            else:
                if self._changed("hmin"):
                    h[0]["Min"] = self.sp_hmin.value()
                if self._changed("hmax"):
                    h[0]["Max"] = self.sp_hmax.value()
        atxt = self.ed_attach.toPlainText()
        if atxt != self._init_attach:
            exp_ai.apply_attachments(item, atxt, ach)
        ctxt = self.ed_cargo.toPlainText()
        if ctxt != self._init_cargo:
            exp_ai.apply_cargo(item, ctxt, cch)
        self._result = item
        self.accept()

    def result_item(self) -> dict | None:
        return self._result


# ================================================================ 装备面板
_SLOT_EXAMPLE = {
    "Shoulder": "AKM",
    "Melee": "HuntingKnife",
    "Vest": "PlateCarrierVest",
    "Body": "GorkaEJacket_Summer",
    "Hips": "CargoPants_Green",
    "Legs": "CargoPants_Green",
    "Back": "AssaultBag_Green",
    "Headgear": "DarkMotoHelmet_YellowScarred",
    "Mask": "BalaclavaMask_Black",
    "Eyewear": "AviatorGlasses",
    "Gloves": "TacticalGloves_Black",
    "Feet": "CombatBoots_Black",
    "Armband": "Armband_White",
    "Cargo": "Bandage",
}


def _tiny_label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("formLabel")
    return lab


def _field_cell(label: str, widget: QWidget) -> QVBoxLayout:
    """小标签在上 + 控件在下的表单格（窄卡片里比左标签更省宽度）。"""
    v = QVBoxLayout()
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(1)
    v.addWidget(_tiny_label(label))
    v.addWidget(widget)
    return v


def _spin22(lo: float, hi: float, dec: int, step: float) -> QDoubleSpinBox:
    sp = _spin(lo, hi, dec, step)
    sp.setObjectName("slotSpin")
    sp.setFixedHeight(25)
    sp.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
    return sp


def _nested_details(item: dict) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(配件 [(槽位|类名, 概率)], 物品栏 [(类名, 概率)])，用于卡片内逐条展示。"""
    atts: list[tuple[str, str]] = []
    for g in item.get("InventoryAttachments") or []:
        if not isinstance(g, dict):
            continue
        slot = str(g.get("SlotName") or "")
        for sub in g.get("Items") or []:
            if isinstance(sub, dict):
                cls = str(sub.get("ClassName") or "")
                if cls:
                    name = f"{slot}|{cls}" if slot else cls
                    atts.append((name, _short(exp_ai.item_num(sub, "Chance", 1.0))))
    cargo: list[tuple[str, str]] = []
    for sub in item.get("InventoryCargo") or []:
        if isinstance(sub, dict):
            cls = str(sub.get("ClassName") or "")
            if cls:
                cargo.append((cls, _short(exp_ai.item_num(sub, "Chance", 1.0))))
    return atts, cargo


def _detail_text(prefix: str, pairs: list[tuple[str, str]]) -> str:
    if not pairs:
        return f"{prefix}：无"
    return f"{prefix}：" + "、".join(f"{name}（概率 {ch}）" for name, ch in pairs)


class _SlotCard(QFrame):
    """单个部位卡片：当前物品明细 + 直接填写的添加表单（两列卡片布局）。"""

    def __init__(self, panel: "LoadoutPanel", slot: str) -> None:
        super().__init__(panel)
        self.panel = panel
        self.slot = slot
        self.item_rows: list[dict] = []
        self._expanded = False
        self._built = False
        self.setObjectName("slotCard")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)
        self._vbox = v

        # ---- 标题行（箭头 / 部位 / 件数 / 折叠预览）
        self.head = QFrame()
        self.head.setObjectName("slotHead")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(2, 2, 2, 2)
        hl.setSpacing(6)
        self.lbl_arrow = QLabel("▸")
        self.lbl_arrow.setFixedWidth(12)
        self.lbl_arrow.setStyleSheet(f"color:{T.MUTED}; font-weight:600;")
        self.lbl_name = QLabel(exp_ai.slot_label(slot))
        self.lbl_name.setObjectName("slotTitle")
        self.lbl_count = QLabel("空")
        self.lbl_prev = QLabel("")
        self.lbl_prev.setStyleSheet(f"color:{T.MUTED}; font-size:8pt;")
        for w in (self.lbl_arrow, self.lbl_name, self.lbl_count, self.lbl_prev):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hl.addWidget(self.lbl_arrow)
        hl.addWidget(self.lbl_name)
        hl.addWidget(self.lbl_count)
        hl.addWidget(self.lbl_prev, 1)
        v.addWidget(self.head)
        self.head.mouseReleaseEvent = lambda _ev: self.toggle()  # noqa: ARG005

        # ---- 卡片主体占位：首次展开时才构建表单与明细（避免切入页面时一次建 14 套控件）
        self.body = QWidget(self)
        self.body.setObjectName("slotBody")
        self.body.setVisible(False)
        v.addWidget(self.body)
        self._refresh_head()

    def _ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        body = self.body
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(6)
        self.items_box = QVBoxLayout()
        self.items_box.setContentsMargins(0, 0, 0, 0)
        self.items_box.setSpacing(6)
        bv.addLayout(self.items_box)
        self.sep = QFrame()
        self.sep.setObjectName("hline")
        self.sep.setFixedHeight(1)
        bv.addWidget(self.sep)

        slot = self.slot
        example = _SLOT_EXAMPLE.get(slot, "AKM")
        self.ed_cls = QLineEdit(body)
        self.ed_cls.setObjectName("slotInput")
        self.ed_cls.setPlaceholderText(f"物品类名，如 {example}")
        self.ed_cls.setClearButtonEnabled(True)
        self.ed_cls.setFixedHeight(26)
        self.ed_cls.textEdited.connect(self._clear_cls_err)

        self.sp_chance = _spin22(0.0, 1.0, 2, 0.05)
        self.sp_qmin = _spin22(0.0, 1_000_000.0, 0, 1.0)
        self.sp_qmax = _spin22(0.0, 1_000_000.0, 0, 1.0)
        self.sp_hmin = _spin22(0.0, 1.0, 2, 0.05)
        self.sp_hmax = _spin22(0.0, 1.0, 2, 0.05)
        self.sp_achance = _spin22(0.0, 1.0, 2, 0.05)
        self.sp_cchance = _spin22(0.0, 1.0, 2, 0.05)
        for sp, tip in (
            (self.sp_chance, "这件物品的出现概率（0~1）"),
            (self.sp_qmin, "最小数量"), (self.sp_qmax, "最大数量"),
            (self.sp_hmin, "最低耐久（0~1）"), (self.sp_hmax, "最高耐久（0~1）"),
            (self.sp_achance, "本次新增配件的出现概率（0~1）"),
            (self.sp_cchance, "本次新增物品栏物品的出现概率（0~1）"),
        ):
            sp.setToolTip(tip)

        self.ed_attach = QPlainTextEdit(body)
        self.ed_attach.setObjectName("slotArea")
        self.ed_attach.setFixedHeight(46)
        self.ed_attach.setTabChangesFocus(True)
        self.ed_attach.setPlaceholderText("每行一条：槽位|类名，槽位可省略")
        self.ed_attach.setToolTip("例如：Glass|GorkaHelmetVisor 或 HoloOptic")
        self.ed_cargo = QPlainTextEdit(body)
        self.ed_cargo.setObjectName("slotArea")
        self.ed_cargo.setFixedHeight(46)
        self.ed_cargo.setTabChangesFocus(True)
        self.ed_cargo.setPlaceholderText("每行一个类名，如 Bandage")
        self.ed_cargo.setToolTip("物品栏 / 口袋里携带的物品，每行一个类名")

        form = QGridLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(6)
        form.setVerticalSpacing(4)
        for c in range(3):
            form.setColumnStretch(c, 1)
        form.addLayout(_field_cell("物品类名", self.ed_cls), 0, 0, 1, 3)
        form.addLayout(_field_cell("出现概率", self.sp_chance), 1, 0)
        form.addLayout(_field_cell("数量 Min", self.sp_qmin), 1, 1)
        form.addLayout(_field_cell("数量 Max", self.sp_qmax), 1, 2)
        form.addLayout(_field_cell("耐久 Min", self.sp_hmin), 2, 0)
        form.addLayout(_field_cell("耐久 Max", self.sp_hmax), 2, 1)
        att_lab = _tiny_label("配件（每行：槽位|类名）")
        att_lab.setToolTip("每行一条：槽位|类名，槽位可省略（如 Glass|GorkaHelmetVisor）")
        form.addWidget(att_lab, 3, 0, 1, 2)
        form.addLayout(_field_cell("配件概率", self.sp_achance), 3, 2)
        form.addWidget(self.ed_attach, 4, 0, 1, 3)
        form.addWidget(_tiny_label("物品栏内容（每行一个类名）"), 5, 0, 1, 2)
        form.addLayout(_field_cell("物品栏概率", self.sp_cchance), 5, 2)
        form.addWidget(self.ed_cargo, 6, 0, 1, 3)
        cn = exp_ai.slot_label(slot).split()[0]
        self.btn_add = Btn(f"＋ 添加到{cn}", "primary")
        self.btn_add.setObjectName("slotAddBtn")
        self.btn_add.setFixedHeight(28)
        self.btn_add.setText(f"＋ 添加到{cn}")
        self.btn_add.setDefault(False)
        self.btn_add.setAutoDefault(False)
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.clicked.connect(self._add_inline)
        form.addWidget(self.btn_add, 7, 0, 1, 3)
        bv.addLayout(form)
        _reset_slot_form(self)

    # ------------------------------------------------------------ 头部 / 折叠
    def _items(self) -> list:
        if self.panel.doc is None:
            return []
        return exp_ai.items_of(self.panel.doc.data, self.slot)

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        self._expanded = on
        if on:
            self._ensure_built()
        self.body.setVisible(on)
        self.lbl_arrow.setText("▾" if on else "▸")
        if on:
            self.refresh()
        else:
            self._refresh_head()

    def _refresh_head(self) -> None:
        items = self._items()
        n = len(items)
        self.lbl_count.setText(f"{n} 件" if n else "空")
        self.lbl_count.setStyleSheet(
            f"color:{T.ACCENT if n else T.MUTED}; font-size:8.5pt; font-weight:600; padding:0 2px;"
        )
        names = [str(it.get("ClassName") or "?") for it in items if isinstance(it, dict)]
        prev = "、".join(names)
        if len(prev) > 30:
            prev = prev[:29] + "…"
        self.lbl_prev.setText(prev)
        self.lbl_prev.setVisible((not self._expanded) and bool(prev))

    # ------------------------------------------------------------ 已有物品明细
    def _make_item_widget(self, idx: int, it: dict, total: int) -> QFrame:
        cls = str(it.get("ClassName") or "（空类名）")
        h = exp_ai.item_health(it)
        qmin, qmax = exp_ai.item_qty(it)
        atts, cargo = _nested_details(it)

        w = QFrame()
        w.setObjectName("poolItem")
        iv = QVBoxLayout(w)
        iv.setContentsMargins(8, 6, 8, 6)
        iv.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        lbl_cls = QLabel(cls)
        lbl_cls.setObjectName("poolTitle")
        lbl_cls.setWordWrap(True)
        lbl_cls.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl_cls.setToolTip(cls)
        lbl_ch = QLabel(f"概率 {_short(exp_ai.item_num(it, 'Chance', 1.0))}")
        lbl_ch.setObjectName("poolChance")
        lbl_ch.setToolTip("这件物品的出现概率")
        top.addWidget(lbl_cls, 1)
        top.addWidget(lbl_ch, 0, Qt.AlignmentFlag.AlignTop)
        iv.addLayout(top)

        dur = f"{_short(h[0])}–{_short(h[1])}" if h is not None else "—"
        lbl_meta = QLabel(f"数量 {_short(qmin)}–{_short(qmax)} · 耐久 {dur}")
        lbl_meta.setObjectName("poolMeta")
        iv.addWidget(lbl_meta)

        lbl_att = QLabel(_detail_text("配件", atts))
        lbl_att.setObjectName("poolDetail")
        lbl_att.setWordWrap(True)
        lbl_att.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        iv.addWidget(lbl_att)

        lbl_cargo = QLabel(_detail_text("物品栏", cargo))
        lbl_cargo.setObjectName("poolDetail")
        lbl_cargo.setWordWrap(True)
        lbl_cargo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        iv.addWidget(lbl_cargo)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        bar.addStretch(1)

        def _mini(text: str, tip: str, fn) -> QPushButton:  # noqa: ANN001
            b = Btn(text, "mini")
            b.setFixedHeight(22)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.setDefault(False)
            b.clicked.connect(fn)
            return b

        btn_up = _mini("↑", "上移", lambda _c=False, i=idx: self._move(i, -1))
        btn_down = _mini("↓", "下移", lambda _c=False, i=idx: self._move(i, 1))
        btn_edit = _mini("编辑", "打开弹窗编辑（保留原有嵌套配件）", lambda _c=False, i=idx: self._edit(i))
        btn_del = _mini("删除", "删除这件物品", lambda _c=False, i=idx: self._del(i))
        btn_up.setEnabled(idx > 0)
        btn_down.setEnabled(idx < total - 1)
        bar.addWidget(btn_up)
        bar.addWidget(btn_down)
        bar.addWidget(btn_edit)
        bar.addWidget(btn_del)
        iv.addLayout(bar)

        self.item_rows.append({
            "frame": w, "cls": lbl_cls, "meta": lbl_meta, "att": lbl_att, "cargo": lbl_cargo,
            "chance": lbl_ch, "btn_up": btn_up, "btn_down": btn_down,
            "btn_edit": btn_edit, "btn_del": btn_del,
        })
        return w

    def refresh(self) -> None:
        if not self._built:
            self._refresh_head()
            return
        items = self._items()
        while self.items_box.count():
            it = self.items_box.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.item_rows = []
        n = len(items)
        if n == 0:
            empty = QLabel("暂无物品，填下方表单添加")
            empty.setObjectName("hintText")
            self.items_box.addWidget(empty)
            self.sep.setVisible(False)
        else:
            for r, it in enumerate(items):
                if not isinstance(it, dict):
                    continue
                self.items_box.addWidget(self._make_item_widget(r, it, n))
            self.sep.setVisible(True)
        self._refresh_head()

    # ------------------------------------------------------------ 表单操作
    def _clear_cls_err(self, _txt: str = "") -> None:
        if self.ed_cls.styleSheet():
            self.ed_cls.setStyleSheet("")

    def _reset_form(self) -> None:
        _reset_slot_form(self)

    def _add_inline(self) -> None:
        if self.panel.doc is None:
            return
        cls = self.ed_cls.text().strip()
        if not cls:
            self.ed_cls.setFocus()
            self.ed_cls.setStyleSheet(f"border:1px solid {T.DANGER};")
            return
        item = exp_ai.new_item(
            cls, self.sp_chance.value(), self.sp_qmin.value(), self.sp_qmax.value(),
            self.sp_hmin.value(), self.sp_hmax.value(),
        )
        exp_ai.apply_attachments(item, self.ed_attach.toPlainText(), self.sp_achance.value())
        exp_ai.apply_cargo(item, self.ed_cargo.toPlainText(), self.sp_cchance.value())
        items = exp_ai.ensure_slot(self.panel.doc.data, self.slot)
        items.append(item)
        self._reset_form()
        self.set_expanded(True)
        self.panel.after_change(self.slot)

    def _add(self) -> None:
        self._add_inline()

    def _edit(self, row: int) -> None:
        if self.panel.doc is None:
            return
        items = self._items()
        if not (0 <= row < len(items)) or not isinstance(items[row], dict):
            return
        dlg = LoadoutItemDialog(self.window(), items[row])
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.panel.after_change(self.slot)

    def _del(self, row: int) -> None:
        if self.panel.doc is None:
            return
        items = self._items()
        if not (0 <= row < len(items)):
            return
        items.pop(row)
        exp_ai.remove_slot_if_empty(self.panel.doc.data, self.slot)
        self.panel.after_change(self.slot)

    def _move(self, row: int, delta: int) -> None:
        if self.panel.doc is None:
            return
        items = self._items()
        j = row + delta
        if row < 0 or not (0 <= j < len(items)):
            return
        items[row], items[j] = items[j], items[row]
        self.panel.after_change(self.slot)


def _reset_slot_form(card: _SlotCard) -> None:
    card.ed_cls.clear()
    card.ed_cls.setStyleSheet("")
    card.sp_chance.setValue(1.0)
    card.sp_qmin.setValue(0.0)
    card.sp_qmax.setValue(0.0)
    card.sp_hmin.setValue(0.7)
    card.sp_hmax.setValue(1.0)
    card.sp_achance.setValue(1.0)
    card.sp_cchance.setValue(1.0)
    card.ed_attach.clear()
    card.ed_cargo.clear()


class LoadoutPanel(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None, log=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.doc: exp_ai.AiDoc | None = None
        self.cards: dict[str, _SlotCard] = {}
        self._log = log or (lambda *_a, **_k: None)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 6, 8)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(_section("部位装备"))
        self.lbl_stats = QLabel("")
        self.lbl_stats.setObjectName("hintText")
        head.addWidget(self.lbl_stats)
        head.addStretch(1)
        self.btn_expand_all = Btn("全部展开", "ghost")
        self.btn_expand_all.setFixedHeight(26)
        self.btn_expand_all.clicked.connect(lambda: self._set_all_expanded(True))
        self.btn_collapse_all = Btn("全部折叠", "ghost")
        self.btn_collapse_all.setFixedHeight(26)
        self.btn_collapse_all.clicked.connect(lambda: self._set_all_expanded(False))
        head.addWidget(self.btn_expand_all)
        head.addWidget(self.btn_collapse_all)
        v.addLayout(head)
        self.cards_grid = QGridLayout()
        self.cards_grid.setContentsMargins(0, 0, 0, 0)
        self.cards_grid.setHorizontalSpacing(10)
        self.cards_grid.setVerticalSpacing(10)
        self.cards_grid.setColumnStretch(0, 1)
        self.cards_grid.setColumnStretch(1, 1)
        v.addLayout(self.cards_grid)
        v.addStretch(1)

    def _set_all_expanded(self, on: bool) -> None:
        for card in self.cards.values():
            card.set_expanded(on)

    def set_doc(self, doc: exp_ai.AiDoc | None) -> None:
        self.doc = doc
        if doc is None or not isinstance(doc.data, dict):
            self.cards = {}
            while self.cards_grid.count():
                item = self.cards_grid.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            self.lbl_stats.setText("")
            return
        slots = list(exp_ai.ordered_slots(doc.data))
        if list(self.cards.keys()) != slots:
            self.cards = {}
            while self.cards_grid.count():
                item = self.cards_grid.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            for i, slot in enumerate(slots):
                card = _SlotCard(self, slot)
                self.cards[slot] = card
                self.cards_grid.addWidget(card, i // 2, i % 2, Qt.AlignmentFlag.AlignTop)
        else:
            # 部位结构相同（切换同结构存档/保存后刷新）：复用卡片，仅刷新头部摘要并折叠
            for card in self.cards.values():
                if card._expanded:
                    card.set_expanded(False)
                else:
                    card._refresh_head()
        self.refresh_stats()

    def refresh_stats(self) -> None:
        if self.doc is None or not isinstance(self.doc.data, dict):
            self.lbl_stats.setText("")
            return
        slots, items = exp_ai.stats(self.doc.data)
        self.lbl_stats.setText(f"{slots} 个部位 · {items} 件")

    def items(self, slot: str) -> list:
        if self.doc is None:
            return []
        return exp_ai.items_of(self.doc.data, slot)

    def after_change(self, slot: str) -> None:
        card = self.cards.get(slot)
        if card is not None:
            card.refresh()
        self.refresh_stats()
        self.changed.emit()

    def focus_slot(self, slot: str) -> None:
        card = self.cards.get(slot)
        if card is None:
            return
        card.set_expanded(True)
        p = self.parentWidget()
        while p is not None and not isinstance(p, QScrollArea):
            p = p.parentWidget()
        if p is not None:
            p.ensureWidgetVisible(card, 0, 16)


# ================================================================ 掉落面板
class DropItemDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, item: dict | None = None) -> None:
        super().__init__(parent)
        self._item = item
        self._result: dict | None = None
        self.setWindowTitle("编辑掉落物品" if item is not None else "添加掉落物品")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(8)
        t = QLabel(self.windowTitle())
        t.setFont(T.disp_font(10, True))
        lay.addWidget(t)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.ed_cls = QLineEdit(str(item.get("ClassName") or "") if item is not None else "")
        self.ed_cls.setPlaceholderText("物品类名")
        self.sp_chance = _spin(0.0, 1.0, 4, 0.05)
        self.sp_chance.setValue(float(exp_ai.item_num(item, "Chance", 1.0)) if item is not None else 1.0)
        grid.addWidget(_fl("类名"), 0, 0)
        grid.addWidget(self.ed_cls, 0, 1)
        grid.addWidget(_fl("概率"), 1, 0)
        grid.addWidget(self.sp_chance, 1, 1)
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

    def _ok(self) -> None:
        cls = self.ed_cls.text().strip()
        if not cls:
            self.lbl_err.setText("物品类名不能为空")
            return
        if self._item is None:
            self._result = {"ClassName": cls, "Chance": self.sp_chance.value()}
        else:
            self._item["ClassName"] = cls
            self._item["Chance"] = self.sp_chance.value()
            self._result = self._item
        self.accept()

    def result_item(self) -> dict | None:
        return self._result


class DropEditor(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.doc: exp_ai.AiDoc | None = None
        self._rows: list[int] = []
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 6, 8)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(_section("掉落物品"))
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("hintText")
        head.addWidget(self.lbl_count)
        head.addStretch(1)
        v.addLayout(head)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("cfgSearch")
        self.ed_search.setPlaceholderText("搜索类名…")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.setFixedWidth(180)
        self.ed_search.textChanged.connect(lambda _t: self._rebuild())
        bar.addWidget(self.ed_search)
        bar.addStretch(1)
        self.btn_add = Btn("添加", "plain")
        self.btn_add.setFixedHeight(28)
        self.btn_add.clicked.connect(self._add)
        self.btn_del = Btn("删除", "danger")
        self.btn_del.setFixedHeight(28)
        self.btn_del.clicked.connect(self._del)
        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_del)
        v.addLayout(bar)
        self.table = QTableWidget(0, 2)
        self.table.setObjectName("typesTable")
        self.table.setHorizontalHeaderLabels(["类名", "概率"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 90)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setToolTip("双击行编辑")
        self.table.cellDoubleClicked.connect(lambda r, _c: self._edit(r))
        self.table.itemSelectionChanged.connect(self._update_btns)
        v.addWidget(self.table, 1)
        self.lbl_empty = QLabel("")
        self.lbl_empty.setObjectName("hintText")
        v.addWidget(self.lbl_empty)

    def set_doc(self, doc: exp_ai.AiDoc | None) -> None:
        self.doc = doc
        self.ed_search.blockSignals(True)
        self.ed_search.clear()
        self.ed_search.blockSignals(False)
        self._rebuild()

    def _all(self) -> list:
        return exp_ai.drop_items(self.doc)

    def _rebuild(self) -> None:
        items = self._all()
        flt = self.ed_search.text().strip().lower()
        self.table.blockSignals(True)
        self._rows = []
        row = 0
        self.table.setRowCount(0)
        self.table.setRowCount(max(0, sum(1 for it in items if isinstance(it, dict) and (not flt or flt in str(it.get("ClassName") or "").lower()))))
        for idx, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            cls = str(it.get("ClassName") or "")
            if flt and flt not in cls.lower():
                continue
            self._rows.append(idx)
            a = QTableWidgetItem(cls)
            a.setToolTip(cls)
            b = QTableWidgetItem(_short(exp_ai.item_num(it, "Chance", 1.0)))
            b.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 0, a)
            self.table.setItem(row, 1, b)
            row += 1
        self.table.blockSignals(False)
        if self._rows:
            self.table.setCurrentCell(0, 0)
        self._update_btns()
        if flt:
            self.lbl_count.setText(f"共 {len(items)} 件 · 匹配 {len(self._rows)} 件")
        else:
            self.lbl_count.setText(f"共 {len(items)} 件")
        if not self._rows:
            self.lbl_empty.setText("没有匹配的物品" if items else "暂无掉落物品，点「添加」")
            self.lbl_empty.setVisible(True)
            self.table.setVisible(False)
        else:
            self.lbl_empty.setVisible(False)
            self.table.setVisible(True)

    def _update_btns(self) -> None:
        self.btn_del.setEnabled(0 <= self.table.currentRow() < len(self._rows))

    def _sel_index(self) -> int:
        r = self.table.currentRow()
        return self._rows[r] if 0 <= r < len(self._rows) else -1

    def _add(self) -> None:
        if self.doc is None:
            return
        dlg = DropItemDialog(self.window(), None)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        it = dlg.result_item()
        if it is None:
            return
        if not isinstance(self.doc.data, list):
            self.doc.data = []
        self.doc.data.append(it)
        self._rebuild()
        if self._rows:
            self.table.setCurrentCell(len(self._rows) - 1, 0)
        self.changed.emit()

    def _edit(self, row: int | None = None) -> None:
        if self.doc is None:
            return
        r = self.table.currentRow() if row is None else row
        if not (0 <= r < len(self._rows)):
            return
        idx = self._rows[r]
        it = self._all()[idx]
        if not isinstance(it, dict):
            return
        dlg = DropItemDialog(self.window(), it)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._rebuild()
        self.changed.emit()

    def _del(self) -> None:
        if self.doc is None:
            return
        idx = self._sel_index()
        if idx < 0:
            return
        self._all().pop(idx)
        self._rebuild()
        if self._rows:
            self.table.setCurrentCell(min(idx, len(self._rows) - 1), 0)
        self.changed.emit()


# ================================================================ AI 数值面板
class AiSettingsPanel(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.doc: exp_ai.AiDoc | None = None
        self.fields: dict[str, QWidget] = {}
        self._loading = False
        self._body = QVBoxLayout(self)
        self._body.setContentsMargins(0, 0, 6, 8)
        self._body.setSpacing(8)

    def set_doc(self, doc: exp_ai.AiDoc | None) -> None:
        self.doc = doc
        self.fields = {}
        self._loading = True
        while self._body.count():
            item = self._body.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        try:
            if doc is None or not isinstance(doc.data, dict):
                return
            data = doc.data
            fields = exp_ai.settings_fields(data)
            groups = ["战斗与感知", "行为与招募", "日志与杂项", "其他"]
            for group in groups:
                specs = [s for s in fields if s.group == group]
                if not specs:
                    continue
                box = QWidget()
                bv = QVBoxLayout(box)
                bv.setContentsMargins(0, 0, 0, 4)
                bv.setSpacing(6)
                bv.addWidget(_section(group))
                grid = QGridLayout()
                grid.setHorizontalSpacing(10)
                grid.setVerticalSpacing(6)
                grid.setColumnStretch(1, 1)
                grid.setColumnStretch(3, 1)
                row = 0
                col = 0
                for spec in specs:
                    val = data.get(spec.key)
                    wide = spec.kind in ("lines", "lighting")
                    if wide:
                        if col:
                            row += 1
                            col = 0
                        lab = _fl(spec.label)
                        if spec.tip:
                            lab.setToolTip(spec.tip)
                        ed = QPlainTextEdit()
                        ed.setPlainText(exp_ai.format_setting_value(val))
                        ed.setFixedHeight(58)
                        if spec.tip:
                            ed.setToolTip(spec.tip)
                        ed.textChanged.connect(lambda sp=spec, w=ed: self._on_wide(sp, w))
                        self.fields[spec.key] = ed
                        grid.addWidget(lab, row, 0, Qt.AlignmentFlag.AlignTop)
                        grid.addWidget(ed, row, 1, 1, 3)
                        row += 1
                        continue
                    c0 = 0 if col == 0 else 2
                    lab = _fl(spec.label)
                    if spec.tip:
                        lab.setToolTip(spec.tip)
                    if spec.kind == "bool":
                        wdg: QWidget = QCheckBox()
                        wdg.setChecked(bool(val))
                        wdg.toggled.connect(lambda chk, sp=spec: self._on_bool(sp, chk))
                    elif spec.kind == "text":
                        wdg = QLineEdit(str(val))
                        wdg.textEdited.connect(lambda txt, sp=spec: self._on_text(sp, txt))
                    else:
                        shown = _short(val) if spec.kind in ("number", "int") else str(val)
                        wdg = QLineEdit(shown)
                        wdg.setProperty("origText", shown)
                        if spec.tip:
                            wdg.setToolTip(spec.tip)
                        wdg.textEdited.connect(lambda txt, sp=spec, w=wdg: self._on_num(sp, txt, w))
                    self.fields[spec.key] = wdg
                    grid.addWidget(lab, row, c0)
                    grid.addWidget(wdg, row, c0 + 1)
                    col += 1
                    if col >= 2:
                        col = 0
                        row += 1
                bv.addLayout(grid)
                self._body.addWidget(box)
            self._body.addStretch(1)
        finally:
            self._loading = False

    def _apply(self, spec: exp_ai.SettingSpec, new_val: Any) -> None:
        if self._loading or self.doc is None or not isinstance(self.doc.data, dict):
            return
        old = self.doc.data.get(spec.key)
        if old != new_val or type(old) is not type(new_val):
            if old == new_val and isinstance(old, (list, dict)):
                return
            self.doc.data[spec.key] = new_val
            self.changed.emit()

    def _on_bool(self, spec: exp_ai.SettingSpec, checked: bool) -> None:
        self._apply(spec, 1 if checked else 0)

    def _on_text(self, spec: exp_ai.SettingSpec, txt: str) -> None:
        self._apply(spec, txt)

    def _on_num(self, spec: exp_ai.SettingSpec, txt: str, ed: QLineEdit) -> None:
        if self._loading or self.doc is None:
            return
        if txt.strip() == str(ed.property("origText") or ""):
            ed.setStyleSheet("")
            return
        old = self.doc.data.get(spec.key)
        ok, val = exp_ai.parse_setting_value(spec, txt, old)
        if ok:
            ed.setStyleSheet("")
            self._apply(spec, val)
        else:
            ed.setStyleSheet(f"border:1px solid {T.DANGER};")

    def _on_wide(self, spec: exp_ai.SettingSpec, ed: QPlainTextEdit) -> None:
        if self._loading or self.doc is None:
            return
        old = self.doc.data.get(spec.key)
        ok, val = exp_ai.parse_setting_value(spec, ed.toPlainText(), old)
        if ok:
            ed.setStyleSheet("")
            self._apply(spec, val)
        else:
            ed.setStyleSheet(f"border:1px solid {T.DANGER};")
