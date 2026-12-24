"""地图配置 →「经济核心」扫描 / 导入弹窗（v2 控制台）。

展示扫描结果（候选分组 / 变体单选 / 风险提示 / 事件坐标警告）；
勾选后点「导入所选」把文件复制进当前地图并登记 cfgeconomycore.xml
（实际写入与确认由窗口层通过 ``on_import`` 回调完成）。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme_v2 as T
from .ce_scan import ScanFile, ScanReport
from .ui_icons import IconBadge

_TIER_COLORS = {
    "休闲": "ok",
    "必需": "ok",
    "可选": "warn",
    "兼容": "muted",
    "旧版": "muted",
    "新版": "accent",
    "示例": "muted",
    "硬核": "danger",
}
_STATUS_TEXT = {"green": "推荐", "yellow": "留意", "red": "不推荐"}


def _btn(text: str, kind: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(f"btn{kind[0].upper()}{kind[1:]}")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class CeScanDialog(QDialog):
    def __init__(self, parent, report: ScanReport, on_rescan=None, on_import=None) -> None:
        super().__init__(parent)
        self.setObjectName("appDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("经济核心")
        # 固定弹窗大小：顶部标题/摘要与底部按钮固定，中间内容超出时只走滚动条
        self.setFixedSize(940, 700)
        self.report = report
        self._on_rescan = on_rescan
        self._on_import = on_import
        self._checks: dict[int, QCheckBox] = {}
        self._build()
        self._render()

    # ---------- 静态框架 ----------
    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(IconBadge("box", 26))
        title = QLabel("经济核心")
        title.setObjectName("dlgTitle")
        head.addWidget(title)
        self.lbl_sub = QLabel("仅当前已挂载的模组 · 勾选后导入当前地图并登记 cfgeconomycore.xml")
        self.lbl_sub.setObjectName("dlgSub")
        head.addWidget(self.lbl_sub)
        head.addStretch(1)
        self.btn_rescan = _btn("重新扫描", "ghost")
        self.btn_rescan.setFixedHeight(28)
        self.btn_rescan.clicked.connect(self._rescan)
        if self._on_rescan is not None:
            head.addWidget(self.btn_rescan)
        else:
            self.btn_rescan.setVisible(False)
        self.btn_close = _btn("关闭", "ghost")
        self.btn_close.setFixedHeight(28)
        self.btn_close.clicked.connect(self.reject)
        head.addWidget(self.btn_close)
        lay.addLayout(head)

        self.lbl_summary = QLabel("")
        self.lbl_summary.setObjectName("ceSummary")
        self.lbl_summary.setWordWrap(True)
        lay.addWidget(self.lbl_summary)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("cfgScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.scroll.setMinimumHeight(0)
        self.host = QWidget()
        self.host.setObjectName("ceHost")
        self.host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.body_lay = QVBoxLayout(self.host)
        self.body_lay.setContentsMargins(0, 0, 6, 0)
        self.body_lay.setSpacing(8)
        self.scroll.setWidget(self.host)
        lay.addWidget(self.scroll, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.lbl_footer = QLabel("")
        self.lbl_footer.setObjectName("hintText")
        self.lbl_footer.setWordWrap(True)
        foot.addWidget(self.lbl_footer, 1)
        self.btn_import = _btn("导入所选", "primary")
        self.btn_import.setFixedHeight(32)
        self.btn_import.setMinimumWidth(132)
        self.btn_import.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import.clicked.connect(self._do_import)
        self.btn_import.setVisible(self._on_import is not None)
        foot.addWidget(self.btn_import)
        lay.addLayout(foot)

    # ---------- 渲染 ----------
    def _clear_body(self) -> None:
        self._checks.clear()
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)

    def _render(self) -> None:
        self._clear_body()
        rep = self.report
        self.lbl_summary.setText(rep.summary() + self._extra_summary())

        if not rep.groups:
            empty = QLabel(
                "当前已挂载的模组里没有发现可引入的经济配置。\n"
                "（只扫描已挂载的 @模组，不会扫描模组源目录）"
            )
            empty.setObjectName("ceEmpty")
            empty.setWordWrap(True)
            self.body_lay.addWidget(empty)

        for g in rep.groups:
            self.body_lay.addWidget(self._group_card(g))
        self.body_lay.addStretch(1)
        self._update_footer()

    def _extra_summary(self) -> str:
        rep = self.report
        extra = []
        if rep.conflicts:
            extra.append(f"跨模组同名类 {len(rep.conflicts)}")
        if rep.event_warnings:
            extra.append(f"事件坐标警告 {len(rep.event_warnings)}")
        if rep.docs_skipped:
            extra.append(f"忽略说明文档 {rep.docs_skipped} 份")
        return (" · " + " · ".join(extra)) if extra else ""

    def _group_card(self, g) -> QFrame:
        card = QFrame()
        card.setObjectName("ceCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 9, 12, 10)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setSpacing(8)
        nm = QLabel(g.mod)
        nm.setObjectName("ceMod")
        head.addWidget(nm)
        kind = QLabel(g.label)
        kind.setObjectName("ceKind")
        kind.setProperty("kind", g.kind)
        head.addWidget(kind)
        if len(g.files) > 1:
            sel = sum(1 for f in g.files if f.default_checked)
            clusters = {f.cluster for f in g.files if f.cluster}
            if clusters and all(f.cluster for f in g.files) and len(clusters) == 1:
                meta_txt = f"{len(g.files)} 个文件 · 变体单选" + ("（已选 1）" if sel else "")
            elif clusters:
                meta_txt = f"{len(g.files)} 个文件 · 含互斥变体（{len(clusters)} 组）"
            else:
                meta_txt = f"{len(g.files)} 个文件 · 可同时勾选"
            meta = QLabel(meta_txt)
            meta.setObjectName("ceMeta")
            head.addWidget(meta)
        head.addStretch(1)
        v.addLayout(head)

        for f in g.files:
            v.addWidget(self._file_row(f))
        return card

    def _file_row(self, f: ScanFile) -> QFrame:
        row = QFrame()
        row.setObjectName("ceRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v = QVBoxLayout(row)
        v.setContentsMargins(9, 6, 9, 6)
        v.setSpacing(2)

        h = QHBoxLayout()
        h.setSpacing(8)
        cb = QCheckBox(f.rel)
        cb.setObjectName("ceCheck")
        cb.setChecked(bool(f.default_checked and not f.imported))
        usable = f.ok and f.status != "red" and not f.imported
        cb.setEnabled(usable)
        tip = str(f.path)
        if f.imported:
            tip = "已导入当前地图（内容一致），无需重复导入\n" + tip
        if f.target_name:
            tip += f"\n导入后文件名：{f.target_name}"
            if f.wrapped:
                tip += "\n（TXT/片段内容，已自动补根标签）"
        cb.setToolTip(tip)
        cb.toggled.connect(lambda on, ff=f: self._on_toggle(ff, bool(on)))
        self._checks[id(f)] = cb
        h.addWidget(cb, 1)

        if f.tier:
            tb = QLabel(f.tier)
            tb.setObjectName("ceBadge")
            tb.setProperty("tier", _TIER_COLORS.get(f.tier, "muted"))
            h.addWidget(tb)
        if f.count:
            cnt = QLabel(f"{f.count} 条")
            cnt.setObjectName("ceCount")
            h.addWidget(cnt)
        if f.imported:
            st = QLabel("已导入")
            st.setObjectName("ceStatus")
            st.setProperty("level", "muted")
        else:
            st = QLabel(_STATUS_TEXT.get(f.status, f.status))
            st.setObjectName("ceStatus")
            st.setProperty("level", f.status)
        h.addWidget(st)
        v.addLayout(h)

        if f.vehicle_note:
            # 只做界面提示：疑似载具事件 → 用户自己去「载具事件」里确认并配置
            hot = f.vehicle_hint or getattr(f, "vehicle_related", False)
            hint = QLabel(("提示：" if hot else "识别：") + f.vehicle_note)
            hint.setObjectName("ceNote")
            hint.setProperty("level", "accent" if hot else "muted")
            hint.setWordWrap(True)
            v.addWidget(hint)

        lines: list[str] = []
        level = "muted"
        if f.errors:
            lines.extend(f.errors)
            level = "red"
        if f.warnings:
            lines.extend(f.warnings)
            if level != "red":
                level = "warn"
        if f.notes and not f.errors:
            lines.extend(f.notes[:2])
        if lines:
            lbl = QLabel("；".join(lines))
            lbl.setObjectName("ceNote")
            lbl.setProperty("level", level)
            lbl.setWordWrap(True)
            v.addWidget(lbl)
        return row

    # ---------- 交互 ----------
    def _on_toggle(self, f: ScanFile, on: bool) -> None:
        f.default_checked = on
        if on and f.cluster:
            for other in self.report.files:
                if other is not f and other.cluster == f.cluster and other.default_checked:
                    other.default_checked = False
                    cb = self._checks.get(id(other))
                    if cb is not None:
                        cb.blockSignals(True)
                        cb.setChecked(False)
                        cb.blockSignals(False)
        self.lbl_summary.setText(self.report.summary() + self._extra_summary())
        self._update_footer()

    def _selected_files(self) -> list[ScanFile]:
        return [f for f in self.report.files
                if f.default_checked and f.ok and f.status != "red"]

    def _update_footer(self) -> None:
        rep = self.report
        sel = len(self._selected_files())
        self.lbl_footer.setText(
            f"已选 {sel} / {rep.candidates} 个文件 · 导入会复制到当前地图 MOD_* 目录并登记 cfgeconomycore.xml"
        )
        self.btn_import.setText(f"导入所选（{sel}）")
        self.btn_import.setEnabled(sel > 0)

    def _do_import(self) -> None:
        if self._on_import is None:
            return
        files = self._selected_files()
        if not files:
            return
        try:
            res = self._on_import(files)
        except Exception as exc:  # noqa: BLE001
            self.lbl_footer.setText(f"导入失败：{exc}")
            return
        if res is None:      # 用户在确认框里取消
            return
        if getattr(res, "written", None) and self._on_rescan is not None:
            try:
                rep = self._on_rescan()
            except Exception:  # noqa: BLE001
                rep = None
            if rep is not None:
                self.report = rep
                self._render()

    def _rescan(self) -> None:
        if self._on_rescan is None:
            return
        try:
            rep = self._on_rescan()
        except Exception as exc:  # noqa: BLE001
            self.lbl_footer.setText(f"扫描失败：{exc}")
            return
        if rep is not None:
            self.report = rep
            self._render()
