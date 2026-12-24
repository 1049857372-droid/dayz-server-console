"""「EXP 商店检测 / 自动修复」弹窗（内置检测引擎，不依赖任何外部 exe）。

- 目标始终是当前模组配置目录下的 ExpansionMod（与模组配置页一致，不手动选）；
- 开始检测：只读扫描并列出问题；
- 一键修复：确认后先打 zip 快照，再就地修复（每个被改文件另留 .bak），随后自动复检；
- 修复完成后通过 on_done 回调让模组配置页重新加载磁盘数据。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import exp_fix, theme_v2 as T
from .widgets import Btn


class ExpFixDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        exp_dir: Path | None = None,
        backup_dir: Path | None = None,
        on_done: Callable[[], Any] | None = None,
        log: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("EXP 商店检测与修复")
        self.setMinimumSize(860, 620)
        self.exp_dir = Path(exp_dir) if exp_dir else None
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.on_done = on_done
        self._log = log or (lambda *_a, **_k: None)
        self._busy = False
        self._last_issues: int | None = None
        self._last_ok = False
        self._build()
        self._set_status("就绪：点「开始检测」查看问题（只读）。", "")
        self._update_buttons()

    # ---------- 构建 ----------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        title = QLabel("商店配置检测与修复")
        title.setFont(T.disp_font(13, True))
        root.addWidget(title)

        info = QFrame()
        info.setObjectName("pathChip")
        info.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        grid = QVBoxLayout(info)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setSpacing(4)
        exp_ok = self.exp_dir is not None and self.exp_dir.is_dir()
        self._info_row(grid, "配置目录", str(self.exp_dir or "（未设置）"), warn=not exp_ok)
        self._info_row(grid, "修复快照", str(self.backup_dir) if self.backup_dir else "（未设置）")
        root.addWidget(info)

        self.output = QPlainTextEdit()
        self.output.setObjectName("docEditor")
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("检测结果会显示在这里…")
        root.addWidget(self.output, 1)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("hintText")
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_check = Btn("开始检测", "primary")
        self.btn_check.setFixedHeight(32)
        self.btn_check.clicked.connect(self._on_check)
        self.btn_fix = Btn("一键修复", "danger")
        self.btn_fix.setFixedHeight(32)
        self.btn_fix.clicked.connect(self._on_fix)
        self.btn_close = Btn("关闭", "ghost")
        self.btn_close.setFixedHeight(32)
        self.btn_close.clicked.connect(self.reject)
        bar.addWidget(self.btn_check)
        bar.addWidget(self.btn_fix)
        bar.addStretch(1)
        bar.addWidget(self.btn_close)
        root.addLayout(bar)

    def _info_row(self, parent_lay: QVBoxLayout, key: str, value: str, warn: bool = False) -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(8)
        k = QLabel(key)
        k.setObjectName("chipKey")
        k.setFixedWidth(60)
        v = QLabel(value)
        v.setObjectName("chipVal")
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if warn:
            v.setStyleSheet(f"color:{T.WARN};")
        row.addWidget(k, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(v, 1)
        parent_lay.addLayout(row)
        return v

    # ---------- 状态 ----------
    def _set_status(self, text: str, level: str = "") -> None:
        color = {"ok": T.OK, "warn": T.WARN, "err": T.DANGER}.get(level, "")
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet(f"color:{color};" if color else "")

    def _update_buttons(self) -> None:
        self.btn_check.setEnabled(not self._busy)
        can_fix = (not self._busy) and self._last_ok and (self._last_issues or 0) > 0
        self.btn_fix.setEnabled(can_fix)
        self.btn_close.setEnabled(not self._busy)

    def _show_output(self, text: str) -> None:
        self.output.setPlainText(text)
        cur = self.output.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.Start)
        self.output.setTextCursor(cur)

    def _precheck(self) -> bool:
        if self.exp_dir is None or not self.exp_dir.is_dir():
            QMessageBox.warning(
                self, "目录不存在",
                f"当前模组配置目录不存在：\n{self.exp_dir or '（未设置）'}",
            )
            return False
        return True

    def _execute(self, fix: bool) -> exp_fix.FixResult | None:
        if self._busy or not self._precheck():
            return None
        assert self.exp_dir is not None
        self._busy = True
        self._update_buttons()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._set_status("正在修复…" if fix else "正在检测…", "")
        QApplication.processEvents()
        try:
            res = exp_fix.run_check(self.exp_dir, fix=fix)
        finally:
            QApplication.restoreOverrideCursor()
            self._busy = False
            self._update_buttons()
        return res

    # ---------- 检测 ----------
    def _on_check(self) -> None:
        res = self._execute(False)
        if res is None:
            return
        self._last_ok = res.ok
        self._show_output(f"{res.output}\n\n[耗时 {res.seconds:.2f}s]")
        if not res.ok:
            self._last_issues = None
            self._set_status(f"检测未完成：{res.error}", "warn")
            self._log(f"EXP 商店检测失败：{res.error}", "warn")
        elif (res.issues or 0) == 0:
            self._last_issues = 0
            self._set_status("✓ 检查通过：没有发现问题", "ok")
            self._log("EXP 商店检测：检查通过（0 个问题）", "ok")
        else:
            self._last_issues = res.issues
            self._set_status(
                f"发现 {res.issues} 个问题（{res.issue_files or 0} 个文件），可点「一键修复」", "warn"
            )
            self._log(
                f"EXP 商店检测：发现 {res.issues} 个问题（{res.issue_files or 0} 个文件）", "warn"
            )
        self._update_buttons()

    # ---------- 修复 ----------
    def _on_fix(self) -> None:
        if self._busy or not self._precheck():
            return
        n = self._last_issues or 0
        if n <= 0:
            return
        snap_hint = str(self.backup_dir) if self.backup_dir else "（未设置）"
        ans = QMessageBox.question(
            self, "确认自动修复",
            f"修复这 {n} 个问题？\n{self.exp_dir}\n\n"
            f"修复前先打快照到：\n{snap_hint}\n每个被改文件也会保留 .bak 备份。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        snap: Path | None = None
        if self.backup_dir is not None:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                snap = exp_fix.snapshot_exp_config(self.exp_dir, self.backup_dir)  # type: ignore[arg-type]
            finally:
                QApplication.restoreOverrideCursor()

        res = self._execute(True)
        if res is None:
            return
        text = f"{res.output}\n\n[耗时 {res.seconds:.2f}s]"
        if snap is not None:
            text = f"[快照] {snap}\n\n" + text
        if not res.ok:
            self._show_output(text)
            self._last_ok = False
            self._last_issues = None
            self._set_status(f"修复未完成：{res.error}", "warn")
            self._log(f"EXP 商店修复失败：{res.error}", "warn")
            self._update_buttons()
            return

        fixed_txt = (f"已修复 {res.fixed}/{res.fixed_total} 个问题"
                     if res.fixed is not None else "修复完成")
        recheck = self._execute(False)
        if recheck is not None and recheck.ok:
            text += f"\n\n===== 修复后复检 =====\n{recheck.output}"
            left = recheck.issues or 0
            self._last_ok = True
            self._last_issues = left
        else:
            left = None
            self._last_ok = False
            self._last_issues = None
        self._show_output(text)
        snap_txt = f"；快照：{snap.name}" if snap is not None else ""
        if left == 0:
            self._set_status(f"✓ {fixed_txt}；复检通过（0 个问题）{snap_txt}", "ok")
            self._log(f"EXP 商店修复：{fixed_txt}，复检通过{('，快照 ' + snap.name) if snap else ''}", "ok")
        elif left is not None:
            self._set_status(f"{fixed_txt}；复检仍有 {left} 个问题{snap_txt}", "warn")
            self._log(f"EXP 商店修复：{fixed_txt}，复检仍有 {left} 个问题", "warn")
        else:
            self._set_status(f"{fixed_txt}；复检未完成{snap_txt}", "warn")
        if self.on_done is not None:
            try:
                self.on_done()
            except Exception:  # noqa: BLE001
                pass
        self._update_buttons()
