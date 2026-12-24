"""单实例：Windows 命名互斥体（Local\\…）+ 本地管道唤醒已有实例。

用法::

    if SingleInstance.notify_existing():   # 已有实例在跑 → 让它把窗口拎到前台，自己退出
        return 0
    si = SingleInstance()
    si.acquire()                           # 抢锁并开始监听激活请求
    si.activated.connect(window.bring_to_front)

实现要点：
- **锁**：Windows 用 ``CreateMutexW("Local\\<name>")`` + ``ERROR_ALREADY_EXISTS`` 判定，
  进程退出（包括崩溃）由内核自动释放，不存在残留占名；不能用 QLocalServer.listen() 当锁——
  Qt 在 Windows 上允许同名管道建多个实例，第二份也能 listen 成功。
- **唤醒**：QLocalServer 监听同名管道，第二个实例连上写一个字节 → 本实例发出 ``activated``。
- 名字按当前用户派生：同一用户只允许一份（开发目录与 release 版算同一份），不同用户各一份。
"""
from __future__ import annotations

import getpass
import hashlib
import sys

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

APP_ID = "DayZServerConsole_v2"
ERROR_ALREADY_EXISTS = 183


def instance_name() -> str:
    """按当前 Windows 用户派生的通道名（纯 ASCII，避免中文用户名出岔子）。"""
    try:
        user = getpass.getuser() or "user"
    except Exception:  # noqa: BLE001
        user = "user"
    digest = hashlib.md5(user.encode("utf-8", "replace")).hexdigest()[:10]
    return f"{APP_ID}_{digest}"


class SingleInstance(QObject):
    """单实例锁 + 激活唤醒通道。"""

    activated = Signal()

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = name or instance_name()
        self._mutex = None
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_new_connection)

    # ---------- 锁 ----------
    def _try_lock(self) -> bool:
        """抢锁（不建监听）。True = 本进程是首个实例。"""
        if self._mutex is not None:
            return True
        if sys.platform == "win32":
            try:
                import ctypes
                k32 = ctypes.windll.kernel32
                handle = k32.CreateMutexW(None, False, "Local\\" + self.name)
                err = k32.GetLastError()
                if handle:
                    if err == ERROR_ALREADY_EXISTS:
                        k32.CloseHandle(handle)
                        return False
                    self._mutex = handle
                    return True
            except Exception:  # noqa: BLE001
                pass
        # 非 Windows（或 API 调用失败）：退回本地套接字监听当锁（Unix 上同名 listen 会失败）
        return self._server.listen(self.name)

    def acquire(self, attempts: int = 1, delay_ms: int = 300) -> bool:
        """抢单实例锁并开始监听激活请求；True = 本进程是首个实例。

        界面缩放重载时「新进程先起、旧进程后退出」，锁可能还被旧进程占着：
        attempts > 1 时按 delay_ms 重试，期间不阻塞界面启动。
        """
        if self._try_lock():
            self.listen_with_retry()
            return True
        if attempts <= 1:
            return False
        state = {"left": int(attempts) - 1}

        def _retry() -> None:
            if self._try_lock():
                self.listen_with_retry()
                return
            state["left"] -= 1
            if state["left"] > 0:
                QTimer.singleShot(delay_ms, _retry)

        QTimer.singleShot(delay_ms, _retry)
        return False

    def release(self) -> None:
        """释放锁与监听（测试 / 退出清理用）。"""
        try:
            if self._server.isListening():
                self._server.close()
        except Exception:  # noqa: BLE001
            pass
        if self._mutex is not None:
            try:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self._mutex)
            except Exception:  # noqa: BLE001
                pass
            self._mutex = None

    # ---------- 唤醒通道 ----------
    def is_listening(self) -> bool:
        return self._server.isListening()

    def listen(self) -> bool:
        if self._server.isListening():
            return True
        return bool(self._server.listen(self.name))

    def listen_with_retry(self, attempts: int = 8, delay_ms: int = 250) -> bool:
        if self.listen():
            return True
        state = {"left": int(attempts)}

        def _retry() -> None:
            if self._server.isListening():
                return
            if self.listen():
                return
            state["left"] -= 1
            if state["left"] > 0:
                QTimer.singleShot(delay_ms, _retry)

        QTimer.singleShot(delay_ms, _retry)
        return False

    @staticmethod
    def notify_existing(name: str | None = None, timeout_ms: int = 400) -> bool:
        """连一下已有实例：连上（说明首个实例在跑）写个字节通知它，返回 True。"""
        sock = QLocalSocket()
        sock.connectToServer(name or instance_name())
        if not sock.waitForConnected(timeout_ms):
            return False
        try:
            sock.write(b"activate")
            sock.flush()
            sock.waitForBytesWritten(300)
        except Exception:  # noqa: BLE001
            pass
        sock.disconnectFromServer()
        if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            sock.waitForDisconnected(200)
        return True

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock is None:
                break
            try:
                sock.waitForReadyRead(80)
                sock.readAll()
            except Exception:  # noqa: BLE001
                pass
            try:
                sock.disconnectFromServer()
                sock.deleteLater()
            except Exception:  # noqa: BLE001
                pass
            self.activated.emit()
