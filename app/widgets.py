"""自定义控件：面板、按钮、状态灯、路径片、模组列表、终端日志。"""
from __future__ import annotations

import time
from html import escape as h

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .mods import ModInfo


# ---------------------------------------------------------------- 分隔线
def hline() -> QFrame:
    f = QFrame()
    f.setObjectName("hline")
    f.setFixedHeight(1)
    return f


def vline() -> QFrame:
    f = QFrame()
    f.setObjectName("vline")
    f.setFixedWidth(1)
    return f


# ---------------------------------------------------------------- 按钮
class Btn(QPushButton):
    """统一样式的按钮。

    variant: primary | danger | ghost | plain | mini | rail | win | tab | subtab
    """

    def __init__(self, text: str, variant: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        if variant == "rail":
            self.setObjectName("railBtn")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "win":
            self.setObjectName("winBtn")
            self.setFixedSize(34, 26)
        elif variant == "tab":
            self.setObjectName("pageTab")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "subtab":
            self.setObjectName("subTab")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "menu":
            self.setObjectName("menuBtn")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "primary":
            self.setObjectName("btnPrimary")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "danger":
            self.setObjectName("btnDanger")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "plain":
            self.setObjectName("btnOutline")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif variant == "mini":
            # 小号按钮：零内边距，用于列表行内的「打开 / ×」
            self.setObjectName("btnMini")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setObjectName("btnGhost")
            self.setCursor(Qt.CursorShape.PointingHandCursor)


class TabStrip(QWidget):
    """一排互斥页签按钮，点击切换，`currentChanged` 带回索引。

    variant: "tab"（页面级，大）| "subtab"（页内分组，小）
    """

    currentChanged = Signal(int)

    def __init__(
        self,
        labels: list[str],
        variant: str = "tab",
        parent: QWidget | None = None,
        stretch: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("pageTabs" if variant == "tab" else "subTabs")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        if variant == "tab":
            lay.setContentsMargins(10, 6, 10, 0)
        else:
            lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[Btn] = []
        for i, text in enumerate(labels):
            b = Btn(text, variant)
            b.setCheckable(True)
            self.group.addButton(b, i)
            lay.addWidget(b)
            self.buttons.append(b)
        if stretch:
            lay.addStretch(1)
        if self.buttons:
            self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.currentChanged)

    # -- 状态 ---------------------------------------------------------
    def set_current(self, index: int) -> None:
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)
            self.currentChanged.emit(index)

    def current_index(self) -> int:
        return self.group.checkedId()



# ---------------------------------------------------------------- 面板
class Panel(QFrame):
    """带标题栏与四角括角的面板。

    调用 `set_openable(True)` 后，双击标题栏（含标题文字与徽标）会发出
    `doubleClicked`，用于打开面板对应的目录。
    """

    doubleClicked = Signal()

    def __init__(
        self,
        title: str = "",
        hint: str = "",
        parent: QWidget | None = None,
        corners: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("panel")
        self._corners = corners
        self._accent = False
        self._openable = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        self.head = QFrame()
        self.head.setObjectName("panelHead")
        self.head.setFixedHeight(30)
        self.head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(10, 0, 8, 0)
        hl.setSpacing(8)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("panelTitle")
        self.title_label.setFont(T.mono_font(9, True))
        self.hint_label = QLabel(hint)
        self.hint_label.setObjectName("panelHint")
        self.hint_label.setFont(T.mono_font(8))
        hl.addWidget(self.title_label)
        hl.addWidget(self.hint_label)
        hl.addStretch(1)
        self.head_layout = hl
        outer.addWidget(self.head)

        self.body_frame = QFrame()
        self.body_frame.setObjectName("panelBody")
        self.body = QVBoxLayout(self.body_frame)
        self.body.setContentsMargins(9, 8, 9, 9)
        self.body.setSpacing(7)
        outer.addWidget(self.body_frame, 1)

    def add_head_widget(self, w: QWidget) -> None:
        self.head_layout.addWidget(w)
        if self._openable:
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_openable(self, on: bool = True, tooltip: str = "") -> None:
        """允许双击标题栏触发 doubleClicked（标题栏整体不拦截鼠标）。"""
        self._openable = on
        # 标题栏与其中的文字/徽标都让出鼠标事件，双击才能落到 Panel 本身
        targets: list[QWidget] = [self.head, *self.head.findChildren(QWidget)]
        for w in targets:
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, on)
        if on:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(tooltip or "双击标题栏打开对应目录")
        else:
            self.unsetCursor()
            self.setToolTip("")

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self._openable:
            self.doubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def set_hint(self, text: str) -> None:
        self.hint_label.setText(text)

    def set_accent(self, on: bool) -> None:
        self._accent = on
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self._corners:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        col = QColor(T.ACCENT if self._accent else T.BORDER_HI)
        pen = QPen(col)
        pen.setWidth(1)
        p.setPen(pen)
        w, hgt, L = self.width() - 1, self.height() - 1, 12
        p.drawLine(0, 0, L, 0)
        p.drawLine(0, 0, 0, L)
        p.drawLine(w, 0, w - L, 0)
        p.drawLine(w, 0, w, L)
        p.drawLine(0, hgt, L, hgt)
        p.drawLine(0, hgt, 0, hgt - L)
        p.drawLine(w, hgt, w - L, hgt)
        p.drawLine(w, hgt, w, hgt - L)
        p.end()


# ---------------------------------------------------------------- 状态灯
class StatusDot(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self._on = False
        self._color = QColor(T.DANGER)
        self._phase = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(600)

    def set_state(self, on: bool, color: str | None = None) -> None:
        self._on = on
        self._color = QColor(color or (T.ACCENT if on else T.DANGER))
        self.update()

    def _tick(self) -> None:
        if self._on:
            self._phase = (self._phase + 1) % 2
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QColor(self._color)
        # 外圈光晕
        glow = QColor(c)
        glow.setAlpha(60 if self._on and self._phase else 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QRect(0, 0, 12, 12))
        p.setBrush(c)
        p.drawEllipse(QRect(3, 3, 6, 6))
        p.end()


# ---------------------------------------------------------------- 路径片
class PathChip(QFrame):
    """顶栏路径展示：点击更换路径，右键打开所在目录。"""

    clicked = Signal()
    revealed = Signal()

    def __init__(self, key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pathChip")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(42)
        self._hover = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(1)
        self.key = QLabel(key)
        self.key.setObjectName("chipKey")
        self.key.setFont(T.mono_font(7, True))
        self.val = QLabel("未设置")
        self.val.setObjectName("chipVal")
        self.val.setFont(T.mono_font(9))
        lay.addWidget(self.key)
        lay.addWidget(self.val)
        self._full = ""
        self._key_base = key
        self._dirty = False

    def set_path(self, path: str, missing: bool = False, tooltip: str = "", dirty: bool = False) -> None:
        self._full = path
        self._dirty = dirty
        self.val.setProperty("missing", "true" if missing else "false")
        self.val.style().unpolish(self.val)
        self.val.style().polish(self.val)
        self.key.setText(self._key_base + (" · 待保存" if dirty else ""))
        self.key.setStyleSheet(f"color:{T.WARN};" if dirty else "")
        text = path or "未设置"
        self.val.setText(self._elide(text))
        tip = tooltip or (f"{path}\n\n左键：更换路径　右键：打开目录" if path else "左键：设置路径")
        self.setToolTip(("已选择但尚未写入 config.json，点击右上「保存」生效\n\n" + tip) if dirty else tip)
        self.update()

    def _elide(self, text: str) -> str:
        fm = QFontMetrics(self.val.font())
        return fm.elidedText(text, Qt.TextElideMode.ElideMiddle, max(self.width() - 24, 80))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._full:
            self.val.setText(self._elide(self._full))

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        elif event.button() == Qt.MouseButton.RightButton:
            self.revealed.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        bg = QColor(T.HOVER if self._hover else T.PANEL)
        p.fillRect(self.rect(), bg)
        border = T.WARN if self._dirty else (T.BORDER_HI if self._hover else T.BORDER)
        pen = QPen(QColor(border))
        p.setPen(pen)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()


# ---------------------------------------------------------------- 模组列表
class ModRowDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(120, 28)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if selected:
            painter.fillRect(rect, QColor(T.SEL))
            painter.fillRect(QRect(rect.left(), rect.top(), 2, rect.height()), QColor(T.ACCENT))
        elif hovered:
            painter.fillRect(rect, QColor(T.HOVER))

        name: str = index.data(Qt.ItemDataRole.UserRole) or ""
        meta: str = index.data(Qt.ItemDataRole.UserRole + 1) or ""
        warn: bool = bool(index.data(Qt.ItemDataRole.UserRole + 2))

        fm_name = QFontMetrics(T.mono_font(9, selected))
        left = rect.left() + 10
        right = rect.right() - 8

        meta_w = 0
        if meta:
            fm_meta = QFontMetrics(T.mono_font(8))
            meta_w = fm_meta.horizontalAdvance(meta) + 10
            painter.setFont(T.mono_font(8))
            painter.setPen(QColor(T.ACCENT_DIM if selected else T.MUTED))
            painter.drawText(
                QRect(right - meta_w, rect.top(), meta_w, rect.height()),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                meta,
            )

        painter.setFont(T.mono_font(9, selected))
        painter.setPen(QColor(T.WARN if warn else (T.ACCENT if selected else T.TEXT)))
        avail = max(right - left - meta_w - 6, 40)
        text = fm_name.elidedText(name, Qt.TextElideMode.ElideRight, avail)
        painter.drawText(
            QRect(left, rect.top(), avail, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            text,
        )
        painter.restore()


class ModList(QListWidget):
    """模组列表，双击触发上层逻辑。"""

    activated = Signal(str)  # 模组名

    def __init__(self, empty_hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setItemDelegate(ModRowDelegate(self))
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._empty_hint = empty_hint
        self.itemDoubleClicked.connect(self._on_double)

        self._placeholder = QLabel(self.viewport())
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setWordWrap(True)
        self._placeholder.setFont(T.mono_font(8))
        self._placeholder.setStyleSheet(f"color:{T.MUTED}; background:transparent;")
        self._placeholder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._placeholder.setText(empty_hint)

    def set_empty_hint(self, text: str) -> None:
        self._empty_hint = text
        self._placeholder.setText(text)
        self._sync_placeholder()

    def _sync_placeholder(self) -> None:
        self._placeholder.setGeometry(self.viewport().rect().adjusted(14, 0, -14, 0))
        self._placeholder.setVisible(self.count() == 0 and bool(self._empty_hint))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_placeholder()

    def _on_double(self, item: QListWidgetItem) -> None:
        self.activated.emit(item.data(Qt.ItemDataRole.UserRole) or item.text())

    def load_rows(self, rows: list[tuple[str, str, bool]]) -> None:
        """通用行加载：(名称, 右侧元信息, 是否告警色)。"""
        self.clear()
        for name, meta, warn in rows:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, name)
            it.setData(Qt.ItemDataRole.UserRole + 1, meta)
            it.setData(Qt.ItemDataRole.UserRole + 2, warn)
            it.setToolTip(name)
            self.addItem(it)
        self._sync_placeholder()

    def load(self, items: list[ModInfo]) -> None:
        current = self.selected_name()
        self.clear()
        for info in items:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, info.name)
            size_txt = ""
            if info.size:
                size_txt = _short_size(info.size)
            flag = "" if info.has_addons else "!"
            it.setData(Qt.ItemDataRole.UserRole + 1, f"{size_txt}{flag}")
            it.setData(Qt.ItemDataRole.UserRole + 2, not info.has_addons)
            it.setToolTip(
                f"{info.name}\n{info.path}\n"
                f"addons: {'有' if info.has_addons else '无'}    keys: {'有' if info.has_keys else '无'}"
            )
            self.addItem(it)
        if current:
            self.select_name(current)
        self._sync_placeholder()

    def selected_name(self) -> str:
        it = self.currentItem()
        return (it.data(Qt.ItemDataRole.UserRole) or "") if it else ""

    def select_name(self, name: str) -> None:
        for i in range(self.count()):
            it = self.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == name:
                self.setCurrentItem(it)
                return

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        self._sync_placeholder()


def _short_size(num: int) -> str:
    if num < 1024 * 1024:
        return f"{num / 1024:.0f}K"
    if num < 1024**3:
        return f"{num / 1024 / 1024:.1f}M"
    return f"{num / 1024**3:.2f}G"


# ---------------------------------------------------------------- 日志终端
class LogConsole(QPlainTextEdit):
    """终端风格日志，按级别着色，带时间戳。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("logConsole")
        self.setReadOnly(True)
        self.setMaximumBlockCount(5000)
        self.setFont(T.mono_font(9))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("// 等待操作…")
        self.auto_scroll = True

    def log(self, text: str, level: str = "info") -> None:
        color = T.LEVEL_COLORS.get(level, T.TEXT_DIM)
        tag = {"info": "··", "ok": "OK", "warn": "!!", "error": "XX", "sys": ">>", "dim": "  "}.get(level, "··")
        stamp = time.strftime("%H:%M:%S")
        html = (
            f'<span style="color:{T.MUTED}">[{stamp}]</span> '
            f'<span style="color:{color}">{h(tag)}</span> '
            f'<span style="color:{color}">{h(text)}</span>'
        )
        self.appendHtml(html)
        if self.auto_scroll:
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())

    def rule(self, text: str = "") -> None:
        self.appendHtml(f'<span style="color:{T.ACCENT_DARK}">{"─" * 4} {h(text)}</span>')


class LogPanel(Panel):
    """底部操作日志面板，含清空/保存/自动滚动。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("程序操作日志", "", parent)
        self.setMinimumHeight(150)
        self.console = LogConsole()
        self.body.addWidget(self.console, 1)

        self.chk_auto = Btn("自动滚动")
        self.chk_auto.setCheckable(True)
        self.chk_auto.setChecked(True)
        self.chk_auto.setObjectName("btnGhost")
        self.chk_auto.toggled.connect(self._toggle_auto)

        self.btn_clear = Btn("清空")
        self.btn_clear.clicked.connect(self.console.clear)

        self.head_layout.insertWidget(self.head_layout.count() - 1, self.chk_auto)
        self.head_layout.insertWidget(self.head_layout.count() - 1, self.btn_clear)

    def _toggle_auto(self, on: bool) -> None:
        self.console.auto_scroll = on

    def log(self, text: str, level: str = "info") -> None:
        self.console.log(text, level)


# ---------------------------------------------------------------- 小徽标
class Badge(QLabel):
    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setFont(T.mono_font(8))
        self.setStyleSheet(
            f"color:{T.ACCENT}; border:1px solid {T.ACCENT_DARK}; padding:1px 6px; background:#08170E;"
        )
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_text(self, text: str) -> None:
        self.setText(text)


class StatRow(QWidget):
    """左栏"标签 : 值"行。"""

    def __init__(self, key: str, value: str = "—", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.k = QLabel(key)
        self.k.setObjectName("statLabel")
        self.k.setFont(T.mono_font(8))
        self.v = QLabel(value)
        self.v.setObjectName("statValue")
        self.v.setFont(T.mono_font(8))
        self.v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.k)
        lay.addStretch(1)
        lay.addWidget(self.v)

    def set_value(self, text: str, color: str | None = None) -> None:
        self.v.setText(text)
        if color:
            self.v.setStyleSheet(f"color:{color};")
        else:
            self.v.setStyleSheet("")


def label(text: str, kind: str = "hint", size: int = 8, bold: bool = False) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName(
        {
            "hint": "hintText",
            "danger": "dangerText",
            "warn": "warnText",
            "step": "stepNum",
            "stepTitle": "stepTitle",
        }.get(kind, "hintText")
    )
    lb.setFont(T.mono_font(size, bold))
    lb.setWordWrap(True)
    return lb


def glyph_icon(kind: str = "warn", size: int = 44) -> QPixmap:
    """自绘对话框图标：暗底 + 同色圆环 + 符号，避免系统黄色三角破坏配色。"""
    color = {
        "warn": T.WARN,
        "question": T.ACCENT,
        "info": T.INFO,
        "error": T.DANGER,
        "ok": T.ACCENT,
    }.get(kind, T.WARN)
    char = {"warn": "!", "question": "?", "info": "i", "error": "×", "ok": "✓"}.get(kind, "!")

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidth(2)
    p.setPen(pen)
    p.drawEllipse(3, 3, size - 6, size - 6)
    p.setFont(T.mono_font(max(int(size * 0.42), 10), True))
    p.setPen(QColor(color))
    p.drawText(pm.rect(), int(Qt.AlignmentFlag.AlignCenter), char)
    p.end()
    return pm


def apply_dark_titlebar(widget: QWidget) -> None:
    """让 Windows 原生标题栏跟随暗色主题（Win10 1809+）。"""
    try:
        import ctypes

        hwnd = int(widget.winId())
        value = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(  # type: ignore[attr-defined]
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:  # noqa: BLE001 - 非 Windows 或调用失败时静默忽略
        pass


class MonoLabel(QLabel):
    def __init__(self, text: str = "", size: int = 9, bold: bool = False, color: str = T.TEXT, parent=None):
        super().__init__(text, parent)
        self.setFont(T.mono_font(size, bold))
        if color:
            self.setStyleSheet(f"color:{color};")


# ---------------------------------------------------------------- 只读路径
class LockedPath(QWidget):
    """灰色只读路径行：由脚本目录或其它字段推导，不允许单独指定。"""

    def __init__(
        self,
        title: str,
        value: str = "",
        note: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title = QLabel(title)
        self.title.setFont(T.mono_font(9, True))
        self.title.setStyleSheet(f"color:{T.TEXT_DIM};")
        self.lock = QLabel("🔒 随脚本目录")
        self.lock.setFont(T.mono_font(7))
        self.lock.setStyleSheet(f"color:{T.MUTED};")
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.lock)
        lay.addLayout(head)

        self.edit = QLineEdit(value)
        self.edit.setFont(T.mono_font(9))
        self.edit.setReadOnly(True)
        self.edit.setEnabled(False)
        self.edit.setPlaceholderText("（未设置）")
        lay.addWidget(self.edit)

        self.note = QLabel(note)
        self.note.setObjectName("hintText")
        self.note.setFont(T.mono_font(8))
        self.note.setVisible(bool(note))
        lay.addWidget(self.note)

    def set_value(self, value: str) -> None:
        self.edit.setText(value or "")

    def value(self) -> str:
        return self.edit.text().strip()


# ---------------------------------------------------------------- 开关
class Switch(QWidget):
    """胶囊开关：绿色 = 开，灰色 = 关，禁用时整体压暗。"""

    toggled = Signal(bool)

    TRACK_W = 42
    TRACK_H = 22
    KNOB = 16

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self._hover = False
        self.setFixedSize(self.TRACK_W, self.TRACK_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    # -- 状态 ---------------------------------------------------------
    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, on: bool, emit: bool = True) -> None:
        on = bool(on)
        if on == self._checked:
            return
        self._checked = on
        self.update()
        if emit:
            self.toggled.emit(on)

    def toggle(self) -> None:
        if self.isEnabled():
            self.setChecked(not self._checked)

    # -- 事件 ---------------------------------------------------------
    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.toggle()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        on = self._checked
        live = self.isEnabled()
        track_rect = QRectF(1.0, 1.0, self.TRACK_W - 2.0, self.TRACK_H - 2.0)
        radius = track_rect.height() / 2

        if not live:
            track, knob, edge = QColor(T.BORDER), QColor(T.MUTED), QColor(T.BORDER)
        elif on:
            track = QColor(T.ACCENT_DIM if self._hover else T.ACCENT_DARK)
            knob, edge = QColor(T.ACCENT), QColor(T.BORDER_HI)
        else:
            track = QColor(T.HOVER if self._hover else T.PANEL_ALT)
            knob, edge = QColor(T.TEXT_DIM if self._hover else T.MUTED), QColor(T.BORDER)

        p.setPen(QPen(edge, 1))
        p.setBrush(track)
        p.drawRoundedRect(track_rect, radius, radius)

        d = self.KNOB
        x = (self.TRACK_W - d - 3) if on else 3
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(knob)
        p.drawEllipse(QRectF(x, (self.TRACK_H - d) / 2, d, d))
        p.end()
