"""系统托盘图标：单击 / 双击显示主界面，右键菜单「显示主界面 / 更改关闭方式… / 退出程序」。

只负责托盘本身（图标、菜单、气泡提示），窗口的显示 / 退出 / 关闭方式由 MainWindow 接线：
    tray.showRequested      -> MainWindow.bring_to_front
    tray.closeModeRequested -> MainWindow.change_close_mode
    tray.quitRequested      -> MainWindow._tray_quit_requested
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class TrayController(QObject):
    showRequested = Signal()
    quitRequested = Signal()
    closeModeRequested = Signal()

    def __init__(self, icon: QIcon, tooltip: str = "", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(tooltip or "DayZ 服务器控制台")
        self._hint_shown = False

        menu = QMenu()
        self.act_show = QAction("显示主界面", menu)
        self.act_close_mode = QAction("更改关闭方式…", menu)
        self.act_quit = QAction("退出程序", menu)
        menu.addAction(self.act_show)
        menu.addSeparator()
        menu.addAction(self.act_close_mode)
        menu.addSeparator()
        menu.addAction(self.act_quit)
        # 默认动作（粗体）＝ 显示主界面
        menu.setDefaultAction(self.act_show)
        self.menu = menu
        self._tray.setContextMenu(menu)

        self.act_show.triggered.connect(lambda *_: self.showRequested.emit())
        self.act_close_mode.triggered.connect(lambda *_: self.closeModeRequested.emit())
        self.act_quit.triggered.connect(lambda *_: self.quitRequested.emit())
        self._tray.activated.connect(self._on_activated)

    # ---------- 对外 ----------
    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def is_visible(self) -> bool:
        return bool(self._tray.isVisible())

    def supports_messages(self) -> bool:
        try:
            return bool(QSystemTrayIcon.supportsMessages())
        except Exception:  # noqa: BLE001
            return False

    def notify(self, title: str, body: str, ms: int = 4000) -> None:
        """弹一个托盘气泡提示（不可用 / 无消息支持时静默跳过）。"""
        try:
            if self.is_visible() and self.supports_messages():
                self._tray.showMessage(
                    title, body, QSystemTrayIcon.MessageIcon.Information, int(ms))
        except Exception:  # noqa: BLE001
            pass

    def notify_minimized(self) -> None:
        """首次最小化到托盘时弹一个气泡说明怎么再打开 / 怎么退出（只提示一次）。"""
        if self._hint_shown:
            return
        self._hint_shown = True
        self.notify(
            "已最小化到系统托盘",
            "控制台仍在后台运行：单击或双击托盘图标可重新打开，右键图标选「退出程序」可完全退出。",
        )

    def _on_activated(self, reason) -> None:
        # 单击（Trigger）/ 双击（DoubleClick）都把主界面拎出来；右键（Context）走菜单
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.showRequested.emit()
