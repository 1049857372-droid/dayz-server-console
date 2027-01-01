"""全局统一的线性图标（QPainter 自绘，无外部资源）。

设计语言：
* 图标统一画在 28×28 逻辑坐标里，按尺寸等比缩放；
* 面板/卡片用 ``IconBadge``（圆角方形徽章 + 柠绿描边图标）；
* 按钮/小标识用 ``icon_pixmap``（透明底纯图标）。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QWidget

T_Qt = Qt

from . import theme_v2 as T


def _draw_glyph(p, kind: str, accent: str) -> None:
    """在 28×28 坐标系里用当前画笔描出图标路径。"""
    from PySide6.QtCore import QPointF, QRectF, Qt as _Qt
    from PySide6.QtGui import QBrush, QColor, QPen

    pen = QPen(QColor(accent), 1.7, _Qt.PenStyle.SolidLine,
               _Qt.PenCapStyle.RoundCap, _Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "folder":
        p.drawRoundedRect(QRectF(6.5, 10.2, 15, 10.4), 2, 2)
        p.drawLine(QPointF(6.5, 10.2), QPointF(6.5, 8))
        p.drawLine(QPointF(6.5, 8), QPointF(12.6, 8))
        p.drawLine(QPointF(12.6, 8), QPointF(14.8, 10.2))
    elif kind == "key":
        p.drawEllipse(QRectF(5.8, 9.8, 8.4, 8.4))
        p.drawLine(QPointF(14.2, 14), QPointF(22.2, 14))
        p.drawLine(QPointF(18.4, 14), QPointF(18.4, 17.4))
        p.drawLine(QPointF(21.6, 14), QPointF(21.6, 17.4))
    elif kind == "user":
        p.drawEllipse(QRectF(10.2, 6.2, 7.6, 7.6))
        p.drawArc(QRectF(6.8, 15.2, 14.4, 12), 0, 180 * 16)
    elif kind == "layers":
        p.drawLine(QPointF(14, 6.2), QPointF(22, 10.2))
        p.drawLine(QPointF(22, 10.2), QPointF(14, 14.2))
        p.drawLine(QPointF(14, 14.2), QPointF(6, 10.2))
        p.drawLine(QPointF(6, 10.2), QPointF(14, 6.2))
        p.drawLine(QPointF(6, 14.4), QPointF(14, 18.4))
        p.drawLine(QPointF(14, 18.4), QPointF(22, 14.4))
        p.drawLine(QPointF(6, 18.4), QPointF(14, 22.4))
        p.drawLine(QPointF(14, 22.4), QPointF(22, 18.4))
    elif kind == "server":
        p.drawRoundedRect(QRectF(6, 7, 16, 6.2), 1.8, 1.8)
        p.drawRoundedRect(QRectF(6, 14.8, 16, 6.2), 1.8, 1.8)
        p.setBrush(QBrush(QColor(accent)))
        p.drawEllipse(QRectF(8.6, 9.3, 1.8, 1.8))
        p.drawEllipse(QRectF(8.6, 17.1, 1.8, 1.8))
    elif kind == "box":
        for a, b in (((6, 9.8), (14, 5.6)), ((14, 5.6), (22, 9.8)),
                     ((22, 9.8), (22, 18.2)), ((22, 18.2), (14, 22.4)),
                     ((14, 22.4), (6, 18.2)), ((6, 18.2), (6, 9.8)),
                     ((14, 14), (6, 9.8)), ((14, 14), (22, 9.8)),
                     ((14, 14), (14, 22.4))):
            p.drawLine(QPointF(*a), QPointF(*b))
    elif kind == "map":
        p.drawEllipse(QRectF(8.6, 5.8, 10.8, 10.8))
        p.drawLine(QPointF(9.6, 13.8), QPointF(14, 22.4))
        p.drawLine(QPointF(18.4, 13.8), QPointF(14, 22.4))
        p.setBrush(QBrush(QColor(accent)))
        p.setPen(_Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(12.4, 9.6, 3.2, 3.2))
    elif kind == "link":
        p.drawRoundedRect(QRectF(4.6, 10, 10, 8), 4, 4)
        p.drawRoundedRect(QRectF(13.4, 10, 10, 8), 4, 4)
        p.drawLine(QPointF(11.4, 14), QPointF(16.6, 14))
    elif kind == "trash":
        p.drawLine(QPointF(6.4, 9.4), QPointF(21.6, 9.4))
        p.drawLine(QPointF(11, 9.4), QPointF(11, 6.6))
        p.drawLine(QPointF(11, 6.6), QPointF(17, 6.6))
        p.drawLine(QPointF(17, 6.6), QPointF(17, 9.4))
        p.drawLine(QPointF(8.4, 9.4), QPointF(9.6, 22.2))
        p.drawLine(QPointF(9.6, 22.2), QPointF(18.4, 22.2))
        p.drawLine(QPointF(18.4, 22.2), QPointF(19.6, 9.4))
        p.drawLine(QPointF(12, 13), QPointF(12.4, 18.6))
        p.drawLine(QPointF(16, 13), QPointF(15.6, 18.6))
    elif kind == "info":
        p.drawEllipse(QRectF(5.4, 5.4, 17.2, 17.2))
        p.drawLine(QPointF(14, 12.6), QPointF(14, 18.4))
        p.setBrush(QBrush(QColor(accent)))
        p.setPen(_Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(13, 8.2, 2, 2))
    elif kind == "pulse":
        pts = ((5.2, 14), (9.6, 14), (11.8, 8.2), (15.4, 19.8), (17.8, 14), (22.8, 14))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(QPointF(*a), QPointF(*b))
    elif kind == "sliders":
        for y, kx in ((8.6, 10.4), (14, 18), (19.4, 12.2)):
            p.drawLine(QPointF(6, y), QPointF(22, y))
            p.setPen(_Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(accent)))
            p.drawEllipse(QRectF(kx - 2.2, y - 2.2, 4.4, 4.4))
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "play":
        p.setPen(_Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(accent)))
        from PySide6.QtGui import QPolygonF
        p.drawPolygon(QPolygonF([QPointF(9.6, 6.8), QPointF(21.4, 14), QPointF(9.6, 21.2)]))
    elif kind == "stop":
        p.setPen(_Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(accent)))
        p.drawRoundedRect(QRectF(8, 8, 12, 12), 2, 2)
    elif kind == "spark":
        # 四角星（清理 / 完成）
        for a, b in (((14, 5.6), (14, 22.4)), ((5.6, 14), (22.4, 14))):
            p.drawLine(QPointF(*a), QPointF(*b))
        for a, b in (((10, 10), (18, 18)), ((18, 10), (10, 18))):
            p.drawLine(QPointF(*a), QPointF(*b))


class IconBadge(QWidget):
    """圆角方形徽章 + 线性图标（面板标题 / 卡片左侧统一使用）。"""

    def __init__(self, kind: str, size: int = 28, accent: str | None = None) -> None:
        super().__init__()
        self.kind = kind
        self.accent = accent or T.MUTED   # 图标跟随文字角色色，不再每个徽章都上柠绿
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        k = self._size / 28.0
        p.scale(k, k)
        p.setPen(QPen(QColor(T.BORDER), 1.0 / k))
        p.setBrush(QColor(T.PANEL_ALT))
        p.drawRoundedRect(QRectF(0.5 / k, 0.5 / k, 28 - 1.0 / k, 28 - 1.0 / k), 8, 8)
        _draw_glyph(p, self.kind, self.accent)
        p.end()


class RailActionButton(QAbstractButton):
    """左栏电源主按钮：同一颗按钮在「启动服务器 / 关闭服务器」两种形态间切换。

    未运行 = 骨白底 + 墨色字 + 图标 play + Enter 键帽（主操作）；
    运行中 = 透明底细线 + 砖红字 + 图标 stop（危险操作）。
    图标、文字共用左对齐基线，右侧只放一枚小键帽（Enter）。
    """

    def __init__(self, text: str, glyph: str, variant: str = "primary",
                 hint: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.glyph = glyph
        self.variant = variant
        self.hint = hint
        self.setFixedHeight(48)
        try:
            self.setCursor(T_Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(T_Qt.FocusPolicy.StrongFocus)
        except Exception:  # noqa: BLE001
            pass

    def set_state(self, text: str, glyph: str, variant: str = "primary", hint: str = "") -> None:
        """切换文案 / 图标 / 配色 / 键帽（值没变时不重绘，避免定时刷新闪烁）。"""
        if (self.text() == text and self.glyph == glyph
                and self.variant == variant and self.hint == hint):
            return
        self.setText(text)
        self.glyph = glyph
        self.variant = variant
        self.hint = hint
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        try:
            self.update()
        except Exception:  # noqa: BLE001
            pass
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        try:
            self.update()
        except Exception:  # noqa: BLE001
            pass
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        enabled = bool(self.isEnabled())
        hovered = enabled and bool(self.underMouse())
        pressed = enabled and bool(self.isDown())
        primary = self.variant == "primary"

        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        if not enabled:
            bg = QColor(T.PANEL)
            border = QColor(T.BORDER)
            fg = glyph_c = QColor(T.MUTED)
            badge = QColor(255, 255, 255, 10)
        elif primary:
            if pressed:
                bg = QColor(T.PAPER_PRESSED)
            elif hovered:
                bg = QColor(T.PAPER_HOVER)
            else:
                bg = QColor(T.PAPER)
            border = QColor(bg)
            fg = glyph_c = QColor(T.INK)
            badge = QColor(14, 17, 9, 22)
        else:
            # 危险操作（关闭服务器）：允许用砖红，悬停加深底色
            if hovered:
                bg = QColor(197, 128, 120, 30)
            else:
                bg = QColor(0, 0, 0, 0)
            border = QColor(T.DANGER) if hovered else QColor(T.BORDER_HI)
            fg = glyph_c = QColor(T.DANGER)
            badge = QColor(197, 128, 120, 26)

        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 10, 10)

        # 图标徽章 28×28（圆角 6）：与 14px 左内边距对齐
        bx, bs = 14.0, 28.0
        by = (h - bs) / 2.0
        p.setPen(_Qt.PenStyle.NoPen)
        p.setBrush(badge)
        p.drawRoundedRect(QRectF(bx, by, bs, bs), 6, 6)
        p.save()
        gs = 15.0
        p.translate(bx + (bs - gs) / 2.0, by + (bs - gs) / 2.0)
        p.scale(gs / 28.0, gs / 28.0)
        _draw_glyph(p, self.glyph, glyph_c.name())
        p.restore()

        tx = bx + bs + 10.0
        tw = w - tx - 12.0

        if self.hint:
            hf = T.mono_font(8, False)
            fm = QFontMetrics(hf)
            hw = fm.horizontalAdvance(self.hint) + 14.0
            hr = QRectF(w - 12.0 - hw, (h - 20.0) / 2.0, hw, 20.0)
            if enabled and primary:
                hbg = QColor(14, 17, 9, 20)
                hfg = QColor(14, 17, 9, 150)
            else:
                hbg = QColor(255, 255, 255, 14)
                hfg = QColor(T.MUTED)
            p.setPen(_Qt.PenStyle.NoPen)
            p.setBrush(hbg)
            p.drawRoundedRect(hr, 5, 5)
            p.setFont(hf)
            p.setPen(hfg)
            p.drawText(hr, int(_Qt.AlignmentFlag.AlignCenter), self.hint)
            tw = hr.left() - tx - 6.0

        p.setFont(T.sans_font(10, True))
        p.setPen(fg)
        p.drawText(QRectF(tx, 0.0, max(tw, 10.0), h),
                   int(_Qt.AlignmentFlag.AlignVCenter | _Qt.AlignmentFlag.AlignLeft),
                   self.text())
        p.end()


def icon_pixmap(kind: str, size: int = 16, color: str | None = None):
    """透明底纯图标 QPixmap（用于按钮 / 标题前的 QIcon）。"""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QPixmap
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    k = size / 28.0
    p.scale(k, k)
    p.setPen(Qt.PenStyle.NoPen)
    _draw_glyph(p, kind, color or T.ACCENT)
    p.end()
    return pm
