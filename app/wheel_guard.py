"""滚轮保护：数值框 / 下拉框只有「用鼠标点进去」之后滚轮才改值；其余情况滚轮只滚动页面。

规则（对应实际操作习惯）：
- 鼠标只是划过（哪怕该控件因 Tab / 自动焦点持有焦点，但不是点进来的）：滚轮滚动页面，值不变；
- 用鼠标点击数值框 / 下拉框后（鼠标还停在它上面）：滚轮照常改值；
- 滚轮滚动页面、鼠标移出该控件、焦点移走或点击别处后失效，再划过只会滚动页面。

在 ModCfgPage 创建时通过 ``ensure_wheel_guard()`` 装到 QApplication 上（全局一次）。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QWidget,
)


def _wheel_owner(obj):  # noqa: ANN001, ANN202
    """滚轮事件的真正数值控件：事件可能先落到 spinbox / combobox 内部的 QLineEdit。"""
    w = obj if isinstance(obj, QWidget) else None
    while w is not None:
        if isinstance(w, (QAbstractSpinBox, QComboBox)):
            return w
        w = w.parentWidget()
    return None


def _owner_focused(ctrl) -> bool:  # noqa: ANN001
    """控件本身或它的内部编辑框持有键盘焦点才算在选中状态。"""
    fw = QApplication.focusWidget()
    if fw is None:
        return bool(ctrl.hasFocus())
    return fw is ctrl or ctrl.isAncestorOf(fw)


def _under_cursor(widget) -> bool:  # noqa: ANN001
    """鼠标当前是否还停在该控件矩形内。"""
    try:
        return widget.rect().contains(widget.mapFromGlobal(QCursor.pos()))
    except RuntimeError:
        return False


def _enclosing_scroll(widget):  # noqa: ANN001, ANN202
    """找到包含该控件的最近一个滚动区域（QScrollArea / QTableWidget 等）。"""
    p = widget.parentWidget()
    while p is not None:
        if isinstance(p, QAbstractScrollArea) and p.isAncestorOf(widget):
            return p
        p = p.parentWidget()
    return None


def _scroll_by_wheel(sa, ev) -> None:  # noqa: ANN001
    sb = sa.verticalScrollBar()
    if sb is None or sb.maximum() <= sb.minimum():
        return
    px = ev.pixelDelta().y()
    ang = ev.angleDelta().y()
    if px:
        delta = px
    elif ang:
        lines = QApplication.wheelScrollLines()
        if lines < 0:
            delta = ang / 120.0 * sb.pageStep()
        else:
            delta = ang / 120.0 * max(1, lines) * max(1, sb.singleStep())
    else:
        return
    # 滚轮向上（正）→ 页面向上（滚动条值减小）
    sb.setValue(int(sb.value() - delta))


class WheelGuard(QObject):
    def __init__(self, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        # 最近一次用鼠标点击进入的数值 / 下拉控件；滚轮只对它放行。
        self._armed = None

    def disarm(self) -> None:
        self._armed = None

    def eventFilter(self, obj, ev) -> bool:  # noqa: ANN001
        try:
            etype = ev.type()
            if etype == QEvent.Type.MouseButtonPress:
                if isinstance(obj, QWidget):
                    # 点到数值框：武装它；点到任何别的控件：解除武装
                    self._armed = _wheel_owner(obj)
                return False
            if etype == QEvent.Type.FocusOut:
                a = self._armed
                if (a is not None and isinstance(obj, QWidget)
                        and (obj is a or a.isAncestorOf(obj))):
                    self._armed = None
                return False
            if etype == QEvent.Type.Leave:
                a = self._armed
                if (a is not None and isinstance(obj, QWidget)
                        and (obj is a or a.isAncestorOf(obj)) and not _under_cursor(a)):
                    self._armed = None
                return False
            if etype != QEvent.Type.Wheel:
                return False
            ctrl = _wheel_owner(obj)
            if ctrl is None:
                return False
            armed = (ctrl is self._armed and _owner_focused(ctrl)
                     and _under_cursor(ctrl))
            if armed:
                # 点进来的控件：滚轮正常改值
                return False
        except RuntimeError:
            return False
        # 未武装（只是划过 / 焦点残留 / 程序设的焦点）：滚轮只滚页面，绝不动数值
        a = self._armed
        if a is not None:
            try:
                if not (_owner_focused(a) and _under_cursor(a)):
                    self._armed = None
            except RuntimeError:
                self._armed = None
        sa = _enclosing_scroll(ctrl)
        if sa is not None:
            _scroll_by_wheel(sa, ev)
        ev.accept()
        return True


def ensure_wheel_guard(app=None):  # noqa: ANN001, ANN202
    """给 QApplication 装一次全局滚轮保护（重复调用无副作用）。"""
    app = app if app is not None else QApplication.instance()
    if app is None:
        return None
    guard = getattr(app, "_wheel_guard", None)
    if guard is None:
        guard = WheelGuard(app)
        setattr(app, "_wheel_guard", guard)
        app.installEventFilter(guard)
    return guard
