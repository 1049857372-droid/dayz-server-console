"""后台任务封装：把阻塞操作放到线程，通过信号回主线程更新 UI。"""
from __future__ import annotations

import threading
import traceback
from typing import Callable

from PySide6.QtCore import QObject, Signal


class Task(QObject):
    """执行 fn(report) -> result，report(done, total, msg) 用于进度回报。

    注意：进度用 `object` 而不是 `int` 传递。Qt 的 `int` 是 32 位有符号，
    模组预设的总字节数很容易超过 2^31-1（例如 9.15 GB 的整合包），
    用 `Signal(int, int, str)` 会在 emit 时抛无消息、无堆栈的 OverflowError，
    并被 sys.excepthook 当成运行时异常反复弹窗。`object` 直接传 Python 对象，
    不做窄化转换，彻底规避该问题。
    """

    done = Signal(object)
    error = Signal(str)
    progress = Signal(object, object, str)

    def __init__(self, fn: Callable[..., object], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def start(self, *args, **kwargs) -> None:
        threading.Thread(target=self._run, args=args, kwargs=kwargs, daemon=True).start()

    def _report(self, done: object = 0, total: object = 0, msg: str = "") -> None:
        """安全上报进度：任何转换/信号异常都不允许中断后台任务。"""
        try:
            self.progress.emit(int(done or 0), int(total or 0), str(msg or ""))
        except Exception:  # noqa: BLE001 - 进度失败不该影响复制
            pass

    def _run(self, *args, **kwargs) -> None:
        try:
            result = self._fn(*args, progress=self._report, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 需把异常传回 UI
            traceback.print_exc()
            self.error.emit(f"{type(exc).__name__}: {exc}")
            return
        self.done.emit(result)
