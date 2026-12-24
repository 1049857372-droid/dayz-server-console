"""「安装经济核心文件」的**文件校验**栏位（取代原「可视化模式」）。

两个功能（用户 2026-11-09 指定）：

* **校验文件** —— 扫描 CE 引入的经济文件，把格式不合格的标记出来；
* **修复文件** —— 能自动补的（BOM / XML 声明 / 缺闭合标签）直接写回并留 `.bak`，
  不能自动修的标记「手动修复」；顶部统计「修复成功 X 个 / 失败 Y 个」，
  双击任意文件名即跳到文件所在位置手动处理。

列表同时收录「已登记的 <file>」和「统一目录里但还没登记的 .xml」，
这样校验不会漏掉扫描/安装后尚未保存的登记。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import ce_ops as O
from . import theme as T
from .utils import reveal_path
from .widgets import Btn

_STATUS_COLOR = {
    "ok": T.ACCENT,
    "fixed": T.ACCENT,
    "fixable": T.WARN,
    "bad": T.DANGER,
    "manual": T.DANGER,
    "dim": T.MUTED,
}


class CeReportDialog(QDialog):
    """结果报告：只读文本 + 滚动，按钮不会被长报告顶出屏幕。"""

    def __init__(self, parent: QWidget | None, title: str, text: str,
                 ok: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QLabel("✓ 处理完成" if ok else "✗ 未全部成功")
        head.setFont(T.disp_font(11, True))
        head.setStyleSheet(f"color:{T.ACCENT if ok else T.DANGER};")
        lay.addWidget(head)
        view = QPlainTextEdit()
        view.setObjectName("reportText")
        view.setReadOnly(True)
        view.setFont(T.mono_font(9))
        view.setPlainText(text)
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        btn = Btn("关闭", "primary")
        btn.setFixedWidth(96)
        btn.clicked.connect(self.accept)
        row.addWidget(btn)
        lay.addLayout(row)
        self.resize(700, min(480, 200 + min(280, text.count("\n") * 16)))


class CeCheckPage(QWidget):
    """文件校验栏位：工具行 + 结果列表。"""

    notice = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mission: Path | None = None
        self._entries: list[O.CeEntry] = []
        self._ready = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.btn_check = Btn("校验文件", "primary")
        self.btn_fix = Btn("修复文件", "plain")
        for b in (self.btn_check, self.btn_fix):
            b.setFixedHeight(26)
        self.btn_check.setToolTip(
            "扫描 CE 引入的文件，检查 XML 格式；不合格的会标红并写明原因")
        self.btn_fix.setToolTip(
            "能自动修的（BOM / XML 声明 / 缺闭合标签）直接写回，原文件留 .bak；\n"
            "不能自动修的标记「手动修复」，双击文件名可跳到文件位置")
        self.stat = QLabel("○ 未校验")
        self.stat.setObjectName("docState")
        self.stat.setFont(T.mono_font(8))
        bar.addWidget(self.btn_check)
        bar.addWidget(self.btn_fix)
        bar.addStretch(1)
        bar.addWidget(self.stat)
        lay.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["文件名", "类型", "状态", "说明"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setFont(T.mono_font(9))
        self.tree.setObjectName("ceCheckTree")
        # ★ 样式已挪到全局 QSS（theme_v2.py 的 QTreeWidget#ceCheckTree 规则）：
        #   这里原本对 QTreeWidget 调 setStyleSheet，首次执行要 ~0.4s（解析/编译整份控件样式），
        #   是「第一次点开地图配置/模组配置卡一下」的最大单点。全局规则零成本复用。
        pal = self.tree.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor(T.PANEL))
        pal.setColor(QPalette.ColorRole.Text, QColor(T.TEXT))
        self.tree.setPalette(pal)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tree, 1)

        self.btn_check.clicked.connect(self.check_all)
        self.btn_fix.clicked.connect(self.fix_all)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.set_ready(False)

    # -- 外部接口 -----------------------------------------------------
    @property
    def entries(self) -> list[O.CeEntry]:
        return self._entries

    def set_ready(self, ready: bool) -> None:
        self._ready = bool(ready)
        self.btn_check.setEnabled(self._ready)
        self.btn_fix.setEnabled(self._ready)
        if not self._ready:
            self.stat.setText("○ 请先点「新建CE」")
            self.stat.setStyleSheet(f"color:{T.MUTED};")

    def set_context(self, mission: Path | None, text: str) -> None:
        """重建待校验文件清单；不自动跑校验（点「校验文件」才跑）。"""
        self._mission = mission
        self._entries = O.collect_ce_files(mission, text)
        self._render()

    # -- 列表 ---------------------------------------------------------
    def _render(self) -> None:
        self.tree.clear()
        if not self._entries:
            item = QTreeWidgetItem(["（还没有 CE 引入的文件）", "", "", "先扫描 / 安装文件"])
            item.setForeground(0, QColor(T.MUTED))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tree.addTopLevelItem(item)
            return
        for i, e in enumerate(self._entries):
            label, tone = O.status_label(e)
            kind = O.CE_TYPES.get(e.kind)
            item = QTreeWidgetItem([
                e.name,
                f"{kind.label}（{e.kind}）" if kind else (e.kind or "—"),
                label,
                e.detail,
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, i)
            item.setForeground(2, QColor(_STATUS_COLOR.get(tone, T.MUTED)))
            if tone in ("bad", "manual"):
                item.setForeground(0, QColor(T.DANGER))
            item.setToolTip(0, str(e.path))
            item.setToolTip(3, e.detail)
            self.tree.addTopLevelItem(item)

    def _statistics(self, ok: int, fixable: int, bad: int) -> None:
        total = len(self._entries)
        self.stat.setText(
            f"共 {total} 个 · ✓ 合格 {ok} · ⚠ 可修复 {fixable} · ✗ 不合格 {bad}"
        )
        color = T.DANGER if bad else (T.WARN if fixable else T.ACCENT)
        self.stat.setStyleSheet(f"color:{color};")

    # -- 两个功能 -----------------------------------------------------
    def check_all(self) -> tuple[int, int, int]:
        """校验文件，返回 (合格, 可修复, 不合格)。"""
        if not self._ready:
            return 0, 0, 0
        # 清单由配置页在切入栏位时 set_context() 注入（含只在 CE 里登记的文件），
        # 这里只跑校验，不重建，避免把「登记了但磁盘缺失」的条目漏掉。
        ok, fixable, bad = O.run_check(self._entries)
        self._render()
        self._statistics(ok, fixable, bad)
        report = (
            f"校验完成：共 {len(self._entries)} 个文件\n"
            f"  ✓ 合格 {ok} 个\n"
            f"  ⚠ 可自动修复 {fixable} 个\n"
            f"  ✗ 格式不合格 / 缺失 {bad} 个\n\n"
            + "\n".join(
                f"  {O.status_label(e)[0]}  {e.folder}/{e.name}  {e.detail}"
                for e in self._entries if e.status != "ok"
            )
        )
        self.notice.emit("info", f"经济核心 · 文件校验：合格 {ok} / 可修复 {fixable} / 不合格 {bad}")
        CeReportDialog(self, "校验文件", report, ok=(bad == 0)).exec()
        return ok, fixable, bad

    def fix_all(self) -> tuple[int, int]:
        """修复文件；失败项标记「手动修复」，返回 (成功数, 失败数)。"""
        if not self._ready:
            return 0, 0
        good, bad, lines = O.run_fix(self._entries)
        self._render()
        self._statistics(
            sum(1 for e in self._entries if e.status in ("ok", "fixed")), 0, bad
        )
        report = (
            f"修复完成：成功 {good} 个，失败 {bad} 个\n"
            + ("\n".join(lines) if lines else "  （没有需要修复的文件）")
            + "\n\n失败的文件已标记「手动修复」，双击文件名可跳转到文件位置。"
        )
        self.notice.emit("ok" if bad == 0 else "warn",
                         f"经济核心 · 修复文件：成功 {good} 个 / 失败 {bad} 个")
        CeReportDialog(self, "修复文件", report, ok=(bad == 0)).exec()
        return good, bad

    # -- 双击跳转 -----------------------------------------------------
    def _on_double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        raw = item.data(0, Qt.ItemDataRole.UserRole)
        if raw is None or not (0 <= int(raw) < len(self._entries)):
            return
        e = self._entries[int(raw)]
        if e.path.is_file():
            reveal_path(e.path)
            self.notice.emit("info", f"经济核心：已定位 {e.folder}/{e.name}")
        elif (e.path.parent).is_dir():
            reveal_path(e.path.parent)
            self.notice.emit("dim", f"经济核心：{e.name} 不在磁盘上，已打开它所在的目录")
        else:
            self.notice.emit("dim", f"经济核心：{e.folder}/{e.name} 不在磁盘上")
