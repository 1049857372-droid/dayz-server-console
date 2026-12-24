"""左栏动作项的独立工作区页面：商店检测 / 清空库存。

- 不再是点一下就直接执行或弹窗：点击左栏动作项先切到本工作区；
- 上方一个操作按钮（开始扫描 / 开始清理），下方只读操作日志，展示统计与明细；
- 所有路径跟随当前控制台状态，不手动选择；结果写回工作区并同步到状态。
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import exp_fix, exp_world, theme_v2 as T
from .widgets import Btn


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _append_block(out: QPlainTextEdit, text: str) -> None:
    if out.toPlainText().strip():
        out.appendPlainText("")
    out.appendPlainText(text)
    cur = out.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.End)
    out.setTextCursor(cur)
    out.verticalScrollBar().setValue(out.verticalScrollBar().maximum())


def _issue_lines(details: list[exp_fix.Issue]) -> list[str]:
    groups: dict[str, list[exp_fix.Issue]] = {}
    for it in details:
        groups.setdefault(it.file, []).append(it)
    lines: list[str] = []
    for rel, items in groups.items():
        lines.append(f"{rel}（{len(items)}）")
        for it in items:
            mark = "✓" if it.fixed else "·"
            lines.append(f"  {mark} {it.message}")
    return lines


class _ActionPage(QWidget):
    """动作工作区公共骨架：顶部操作条 + 只读操作日志。"""

    stateChanged = Signal()

    def __init__(self, parent: QWidget | None = None, log=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._log_cb = log or (lambda *_a, **_k: None)
        self._busy = False
        self._status = "○ 就绪"
        self.prepare: Callable[[], bool] | None = None  # 执行写盘前确认（未保存提示）
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 6, 8)
        v.setSpacing(8)
        self.bar = QHBoxLayout()
        self.bar.setSpacing(8)
        v.addLayout(self.bar)
        self.output = QPlainTextEdit()
        self.output.setObjectName("docEditor")
        self.output.setReadOnly(True)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        v.addWidget(self.output, 1)

    def status_text(self) -> str:
        return self._status

    def _set_status(self, text: str) -> None:
        self._status = text
        try:
            self.stateChanged.emit()
        except RuntimeError:
            pass

    def _log(self, text: str, level: str = "info") -> None:
        try:
            self._log_cb(text, level)
        except Exception:  # noqa: BLE001
            pass

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        QApplication.processEvents()


# ================================================================ 商店检测
class ExpFixPage(_ActionPage):
    def __init__(self, parent: QWidget | None = None, log=None) -> None:  # noqa: ANN001
        super().__init__(parent, log)
        self.exp_dir: Path | None = None
        self.backup_dir: Path | None = None
        self._target_key = ""
        self._last_ok = False
        self._last_issues: int | None = None
        self.on_done: Callable[[], Any] | None = None

        self.btn_scan = Btn("开始扫描", "primary")
        self.btn_scan.setFixedHeight(32)
        self.btn_scan.setMinimumWidth(104)
        self.btn_scan.clicked.connect(self._scan)
        self.btn_fix = Btn("修复问题", "plain")
        self.btn_fix.setFixedHeight(32)
        self.btn_fix.setMinimumWidth(104)
        self.btn_fix.setEnabled(False)
        self.btn_fix.setToolTip("扫描发现问题后可修复：修复前自动打快照，改前保留 .bak，修复后自动复检")
        self.btn_fix.clicked.connect(self._fix)
        self.bar.addWidget(self.btn_scan)
        self.bar.addWidget(self.btn_fix)
        hint = QLabel("扫描 Market / Traders 配置 · 修复前自动快照")
        hint.setObjectName("hintText")
        self.bar.addWidget(hint, 1, Qt.AlignmentFlag.AlignVCenter)
        self.output.setPlaceholderText(
            "点上方「开始扫描」检查当前模组配置（只读列出问题）。\n"
            "扫描结果、问题文件明细、修复统计与备份位置都会记录在这里。"
        )

    def set_target(self, exp_dir: Path | None, backup_dir: Path | None = None) -> None:
        exp = Path(exp_dir) if exp_dir is not None else None
        key = str(exp or "")
        self.exp_dir = exp
        self.backup_dir = Path(backup_dir) if backup_dir is not None else None
        if key == self._target_key:
            return
        self._target_key = key
        self.output.clear()
        self._last_ok = False
        self._last_issues = None
        self.btn_fix.setEnabled(False)
        self._status = "○ 就绪"

    def _missing_msg(self) -> str:
        exp = self.exp_dir
        if exp is None or not exp.is_dir():
            return f"当前模组配置目录不存在：{exp or '（未设置）'}"
        return ""

    def _scan(self) -> None:
        if self._busy:
            return
        exp = self.exp_dir
        lines = [f"[扫描] {_now_text()}"]
        msg = self._missing_msg()
        if msg:
            lines += [f"配置目录：{exp}", "", f"✗ 无法扫描：{msg}"]
            _append_block(self.output, "\n".join(lines))
            self._last_ok = False
            self._last_issues = None
            self.btn_fix.setEnabled(False)
            self._set_status("⚠ 无法扫描")
            self._log(f"EXP 商店检测失败：{msg}", "warn")
            return
        assert exp is not None
        self._busy = True
        self._set_status("… 正在扫描")
        self.btn_scan.setEnabled(False)
        self.btn_fix.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            res = exp_fix.run_check(exp, fix=False)
        finally:
            QApplication.restoreOverrideCursor()
            self._busy = False
            self.btn_scan.setEnabled(True)

        lines += [f"配置目录：{exp}", f"耗时：{res.seconds:.2f}s"]
        if not res.ok:
            lines += ["", f"✗ 扫描失败：{res.error}"]
            self._last_ok = False
            self._last_issues = None
            self.btn_fix.setEnabled(False)
            _append_block(self.output, "\n".join(lines))
            self._set_status("⚠ 扫描失败")
            self._log(f"EXP 商店检测失败：{res.error}", "warn")
            return

        issues = res.issues or 0
        lines.append(f"扫描文件：{res.total_files} 个")
        self._last_ok = True
        self._last_issues = issues
        if issues == 0:
            lines.append("结果：✓ 检查通过，没有发现问题")
            self._set_status("✓ 检查通过")
            self._log(f"EXP 商店检测：检查通过（{res.total_files} 个文件，0 个问题）", "ok")
        else:
            lines += [
                f"结果：⚠ 发现 {issues} 个问题（涉及 {res.issue_files or 0} 个文件）",
                "",
                "── 问题明细 ──",
            ]
            lines += _issue_lines(res.details)
            self._set_status(f"⚠ 发现 {issues} 个问题")
            self._log(
                f"EXP 商店检测：发现 {issues} 个问题（涉及 {res.issue_files or 0} 个文件）",
                "warn",
            )
        _append_block(self.output, "\n".join(lines))
        self.btn_fix.setEnabled(issues > 0)

    def _fix(self) -> None:
        if self._busy:
            return
        exp = self.exp_dir
        msg = self._missing_msg()
        if msg:
            _append_block(self.output, f"[修复] {_now_text()}\n\n✗ 无法修复：{msg}")
            self._set_status("⚠ 无法修复")
            return
        if not self._last_ok or not (self._last_issues or 0) > 0:
            return
        if self.prepare is not None and not self.prepare():
            return
        assert exp is not None
        self._busy = True
        self._set_status("… 正在修复")
        self.btn_scan.setEnabled(False)
        self.btn_fix.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        snap: Path | None = None
        try:
            if self.backup_dir is not None:
                snap = exp_fix.snapshot_exp_config(exp, self.backup_dir, stamp)
            res = exp_fix.run_check(exp, fix=True, stamp=stamp)
        finally:
            QApplication.restoreOverrideCursor()
            self._busy = False
            self.btn_scan.setEnabled(True)

        lines = [f"[修复] {_now_text()} · 耗时 {res.seconds:.2f}s", f"配置目录：{exp}"]
        if snap is not None:
            lines.append(f"修复前快照：{snap}")
        left: int | None = None
        if not res.ok:
            lines += ["", f"✗ 修复失败：{res.error}"]
            self._last_ok = False
            self._last_issues = None
            self._set_status("⚠ 修复失败")
            self._log(f"EXP 商店修复失败：{res.error}", "warn")
            _append_block(self.output, "\n".join(lines))
            return

        fixed_txt = f"已修复 {res.fixed or 0}/{res.fixed_total or 0} 个问题"
        lines += [f"结果：{fixed_txt}（涉及 {res.issue_files or 0} 个文件）"]
        if res.modified:
            lines.append(f"写回文件（{len(res.modified)}，均保留 .bak_{stamp}）：")
            for rel in res.modified:
                lines.append(f"  · {rel}")
        if res.created:
            lines.append(f"新建文件（{len(res.created)}）：" + "、".join(res.created))

        recheck = exp_fix.run_check(exp, fix=False)
        lines += ["", "── 修复后复检 ──"]
        if recheck.ok:
            left = recheck.issues or 0
            if left == 0:
                lines.append(f"✓ 复检通过：扫描 {recheck.total_files} 个文件，0 个问题")
            else:
                lines.append(f"⚠ 复检仍有 {left} 个问题（涉及 {recheck.issue_files or 0} 个文件）")
                lines += _issue_lines(recheck.details)
        else:
            lines.append(f"⚠ 复检失败：{recheck.error}")

        self._last_ok = True
        self._last_issues = left
        if left == 0:
            self._set_status("✓ 修复完成 · 复检通过")
            self._log(f"EXP 商店修复：{fixed_txt}，复检通过", "ok")
        elif left is not None:
            self._set_status(f"⚠ 已修复，复检仍有 {left} 个问题")
            self._log(f"EXP 商店修复：{fixed_txt}，复检仍有 {left} 个问题", "warn")
        else:
            self._set_status("⚠ 已修复，复检未完成")
        _append_block(self.output, "\n".join(lines))
        self.btn_fix.setEnabled(bool(left and left > 0))
        if self.on_done is not None:
            try:
                self.on_done()
            except Exception:  # noqa: BLE001
                pass


# ================================================================ 清空库存
class ClearZonePage(_ActionPage):
    def __init__(self, parent: QWidget | None = None, log=None) -> None:  # noqa: ANN001
        super().__init__(parent, log)
        self.map_exp: Path | None = None
        self.backup_dir: Path | None = None
        self._target_key = ""
        self.on_done: Callable[[], Any] | None = None

        self.btn_clear = Btn("开始清理", "primary")
        self.btn_clear.setFixedHeight(32)
        self.btn_clear.setMinimumWidth(104)
        self.btn_clear.clicked.connect(self._clear)
        self.bar.addWidget(self.btn_clear)
        hint = QLabel("只清空 Stock 库存（其余字段不变）· 自动备份，最多保留 2 份")
        hint.setObjectName("hintText")
        self.bar.addWidget(hint, 1, Qt.AlignmentFlag.AlignVCenter)
        self.output.setPlaceholderText(
            "点上方「开始清理」清空当前地图 expansion/traderzones 下各安全区的库存。\n"
            "会列出清理了哪些文件、多少条目、备份位置与保留的备份份数。"
        )

    def set_target(self, map_exp: Path | None, backup_dir: Path | None = None) -> None:
        me = Path(map_exp) if map_exp is not None else None
        key = str(me or "")
        self.map_exp = me
        self.backup_dir = Path(backup_dir) if backup_dir is not None else None
        if key == self._target_key:
            return
        self._target_key = key
        self.output.clear()
        self._status = "○ 就绪"

    def _missing_msg(self) -> str:
        me = self.map_exp
        if me is None:
            return "当前没有地图目录（地图 expansion 不存在）"
        if not (me / "traderzones").is_dir():
            return f"当前地图没有 traderzones 目录：{me / 'traderzones'}"
        return ""

    def _clear(self) -> None:
        if self._busy:
            return
        me = self.map_exp
        msg = self._missing_msg()
        if msg:
            _append_block(self.output, f"[清理] {_now_text()}\n\n✗ 无法清理：{msg}")
            self._set_status("⚠ 无法清理")
            self._log(f"清空安全区库存失败：{msg}", "warn")
            return
        if self.prepare is not None and not self.prepare():
            return
        assert me is not None
        self._busy = True
        self._set_status("… 正在清理")
        self.btn_clear.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        t0 = time.monotonic()
        try:
            res = exp_world.clear_zone_stock(me, backup_dir=self.backup_dir, keep_backups=2)
        except Exception as exc:  # noqa: BLE001
            res = exp_world.ClearResult(folder=me / "traderzones", errors=[str(exc)])
        finally:
            secs = time.monotonic() - t0
            QApplication.restoreOverrideCursor()
            self._busy = False
            self.btn_clear.setEnabled(True)

        lines = [f"[清理] {_now_text()} · 耗时 {secs:.2f}s", f"目标目录：{res.folder}"]
        if not res.cleared:
            if res.errors:
                lines += ["", "✗ 清理未完成："]
                lines += [f"  · {e}" for e in res.errors]
                self._set_status("⚠ 清理失败")
                self._log(f"清空安全区库存失败：{res.errors[0]}", "warn")
            else:
                lines.append(f"结果：✓ 库存已经是空的，无需清理（检查 {res.scanned} 个文件）")
                self._set_status("✓ 已是空库存")
                self._log("清空安全区库存：库存已经是空的，无需清理", "dim")
            _append_block(self.output, "\n".join(lines))
            return

        total = res.total_cleared
        lines.append(f"结果：✓ 已清空 {len(res.cleared)} 个安全区的库存，共 {total:,} 条")
        if res.backup is not None:
            lines.append(
                f"备份：{res.backup}（含 {len(res.backup_files)} 个文件；最多保留 2 份）"
            )
            if res.pruned:
                lines.append("已清理旧备份：" + "、".join(p.name for p in res.pruned))
        lines += ["", "── 清理明细 ──"]
        for f, n in res.cleared:
            lines.append(f"  {f.name}    {n:,} 条")
        if res.backup_files:
            lines.append("备份包含：" + "、".join(res.backup_files))
        if res.errors:
            lines += ["", "⚠ 部分警告："]
            lines += [f"  · {e}" for e in res.errors]
        self._set_status(f"✓ 清理完成：{total:,} 条")
        self._log(
            f"清空安全区库存：{len(res.cleared)} 个文件，共 {total} 条"
            + (f"，备份 {res.backup.name}" if res.backup else ""),
            "ok",
        )
        _append_block(self.output, "\n".join(lines))
        if self.on_done is not None:
            try:
                self.on_done()
            except Exception:  # noqa: BLE001
                pass

    # 兼容：保留旧方法名（可从外部触发同一流程）
    _run = _clear
