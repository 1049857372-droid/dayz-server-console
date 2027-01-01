"""v2 主窗口：Workspace 双模式 + 预设驱动挂载 + CFG/任务 + 日志中心。

沿用旧版三栏布局，视觉现代化；交互全部内置，无外置脚本、无初始化。
"""
from __future__ import annotations

import ctypes
import math
import os
import shutil
import sys
import webbrowser
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSlider,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QScrollArea,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import ce_swap, coffee_assets, core, log_tools, snapshots, theme_v2 as T
from .cfg_doc import FIELDS, GROUP_ORDER, FieldSpec
from .cfg_doc import load as load_cfg_doc
from .tasks import Task
from .ui_icons import IconBadge, RailActionButton, icon_pixmap
from .map_cfg_page import MapCfgPage
from .mod_cfg_page import ModCfgPage
from .utils import human_size
from .vpp_page_v2 import VppPage


# 版本标识（界面显示用；打包与说明同步此值）
VERSION_LABEL = "测试版 0.2"
# 模组页「模组」列宽度（像素）：模组名列固定宽，其余全给备注输入框
MOD_NAME_COL_W = 250
# 模组行高度（像素）：固定行高，名字与备注框垂直居中，不会被挤压裁字
MOD_ROW_H = 34


# ---------------------------------------------------------------- 小工具
def _open_dir(path) -> None:
    p = Path(path)
    if p.is_dir():
        os.startfile(str(p))  # noqa: S606


def _wrap_path_text(path) -> str:
    """路径显示用：在分隔符后插入零宽空格，让 QLabel 能按段换行，不被截断。"""
    return str(path).replace("\\", "\\\u200b").replace("/", "/\u200b")


def _btn(text: str, kind: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(f"btn{kind[0].upper()}{kind[1:]}")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _muted_item(text: str) -> QListWidgetItem:
    """列表空态占位行：弱化颜色 + 不可选中（避免出现选中高亮框）。"""
    it = QListWidgetItem(text)
    try:
        it.setForeground(T_qcolor(T.MUTED))
        it.setFlags(Qt.ItemFlag.NoItemFlags)
    except Exception:  # noqa: BLE001
        pass
    return it


class _WidgetRowDelegate(QStyledItemDelegate):
    """内嵌 setItemWidget 的列表行：只画行背景（悬停/选中），不画 item 自带文字。

    QListWidget 在 itemWidget 下方仍会按默认委托绘制 item 文本，而 modRow 背景透明，
    两层文字叠在一起会变成重影/糊字。这里对带 UserRole 数据的行清空绘制文本；
    空态占位行（无 UserRole 数据）仍走默认绘制。
    """

    def paint(self, painter, option, index) -> None:  # noqa: N802
        if index.data(Qt.ItemDataRole.UserRole) in (None, ""):
            super().paint(painter, option, index)
            return
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        w = opt.widget
        style = w.style() if w is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, w)


def _btn_icon(b: QPushButton, kind: str, color: str = "") -> QPushButton:
    """给按钮加统一线性图标（mock / 异常环境静默跳过）。"""
    try:
        from PySide6.QtGui import QIcon
        b.setIcon(QIcon(icon_pixmap(kind, 16, color or T.ACCENT)))
    except Exception:  # noqa: BLE001
        pass
    return b


# ---------------------------------------------------------------- 通用控件
class ModNoteEdit(QLineEdit):
    """模组备注输入框：平时只读（单击不进入编辑），双击才开始编辑；编辑时只用键盘操作。

    * 平时：只读 + NoFocus，单击只会选中/悬停，不会弹出光标；
    * 双击：解锁为可编辑并聚焦（QSS 的 :focus 给出高亮边框），回车/失焦/Esc 结束；
    * 不提供右键菜单：右键直接吞掉（编辑中也不弹 Qt 默认菜单），
      编辑时用键盘完成——Ctrl+C 复制、Ctrl+V 粘贴、Ctrl+X 剪切、退格/Delete 删除、
      Ctrl+A 全选、Ctrl+Z 撤销/重做。
    """

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text or "", parent)
        self._editing = False
        self._before = self.text()
        self.setObjectName("modNoteEdit")
        self._lock_readonly()

    # -- 状态 --
    def is_editing(self) -> bool:
        return self._editing

    def _lock_readonly(self) -> None:
        self.setReadOnly(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # 只读时鼠标完全穿透：单击/双击直接落到列表 viewport（选中行、Shift/Ctrl 多选）
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def begin_edit(self) -> None:
        if self._editing:
            return
        self._editing = True
        self._before = self.text()
        self.setReadOnly(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.deselect()
        self.end(False)

    def end_edit(self) -> None:
        if not self._editing:
            return
        self._editing = False
        self.deselect()
        self._lock_readonly()
        if self.hasFocus():
            self.clearFocus()

    # -- 事件 --
    def mousePressEvent(self, e) -> None:  # noqa: N802
        # 只读（未双击进入编辑）时，单击事件忽略 → 向上传播给模组列表做选中 / Shift·Ctrl 多选
        if not self._editing:
            e.ignore()
            return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        try:
            if e.button() == Qt.MouseButton.LeftButton:
                self.begin_edit()
                e.accept()
                return
        except Exception:  # noqa: BLE001
            pass
        super().mouseDoubleClickEvent(e)

    def focusOutEvent(self, e) -> None:  # noqa: N802
        super().focusOutEvent(e)
        if self._editing:
            self.end_edit()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if self._editing and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()
            self.end_edit()
            self.editingFinished.emit()
            return
        if self._editing and e.key() == Qt.Key.Key_Escape:
            e.accept()
            self.setText(self._before)
            self.end_edit()
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e) -> None:  # noqa: N802
        # 不要右键菜单（编辑中也不弹 Qt 默认的剪切/复制/粘贴菜单），全部走键盘快捷键；
        # 吞掉事件即可，不影响当前编辑状态与焦点。
        e.accept()


class SideIconButton(QAbstractButton):
    """左侧窄栏圆形图标按钮（参考 NODO 启动器侧边栏）：自绘 home / folder / gear / coffee。"""

    def __init__(self, kind: str, tooltip: str = "") -> None:
        super().__init__()
        self.kind = kind
        if tooltip:
            self.setToolTip(tooltip)
        self.setFixedSize(40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event) -> None:  # noqa: N802
        try:
            self.update()
        except Exception:
            pass
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        try:
            self.update()
        except Exception:
            pass
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QPointF, QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        hovered = False
        try:
            hovered = bool(self.underMouse())
        except Exception:
            pass
        active = False
        try:
            active = bool(self.isChecked())
        except Exception:
            pass
        # 圆角方形底座：选中 = 抬升表面 + 左缘 2px 柠绿信号刻度；未选中 = 透明
        r = QRectF(1, 1, w - 2, h - 2)
        if active:
            p.setPen(QPen(QColor(T.BORDER_HI), 1.0))
            p.setBrush(QColor(T.SEL))
            p.drawRoundedRect(r, 10, 10)
            p.setPen(_Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(0.0, h * 0.5 - 9.0, 2.5, 18.0), 1.2, 1.2)
        elif hovered:
            p.setPen(QPen(QColor(T.BORDER), 1.0))
            p.setBrush(QColor(T.HOVER))
            p.drawRoundedRect(r, 10, 10)
        col = QColor(T.ACCENT if active else (T.TEXT if hovered else T.MUTED))
        pen = QPen(col, 1.7, _Qt.PenStyle.SolidLine, _Qt.PenCapStyle.RoundCap, _Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(_Qt.BrushStyle.NoBrush)
        s = 1.16   # 图形略放大，避免在圆里显得又小又扁

        def P(x, y):  # noqa: N802
            return QPointF(cx + x * s, cy + y * s)

        def L(x1, y1, x2, y2):  # noqa: N802
            p.drawLine(P(x1, y1), P(x2, y2))

        if self.kind == "home":
            # 屋顶 + 房体 + 门
            L(-8.0, -0.6, 0.0, -8.4)
            L(0.0, -8.4, 8.0, -0.6)
            L(-5.6, -1.0, -5.6, 7.6)
            L(-5.6, 7.6, 5.6, 7.6)
            L(5.6, 7.6, 5.6, -1.0)
            L(-1.9, 7.6, -1.9, 2.4)
            L(-1.9, 2.4, 1.9, 2.4)
            L(1.9, 2.4, 1.9, 7.6)
        elif self.kind == "folder":
            # 文件夹轮廓（左上带标签页）
            L(-8.2, -4.4, -3.4, -4.4)
            L(-3.4, -4.4, -1.8, -2.4)
            L(-1.8, -2.4, 8.2, -2.4)
            L(8.2, -2.4, 8.2, 6.8)
            L(8.2, 6.8, -8.2, 6.8)
            L(-8.2, 6.8, -8.2, -4.4)
        elif self.kind == "gear":
            p.drawEllipse(QPointF(cx, cy), 5.3 * s, 5.3 * s)
            p.drawEllipse(QPointF(cx, cy), 1.9 * s, 1.9 * s)
            for i in range(8):
                ang = i * math.pi / 4.0 + math.pi / 8.0
                ca, sa = math.cos(ang), math.sin(ang)
                p.drawLine(QPointF(cx + ca * 6.4 * s, cy + sa * 6.4 * s),
                           QPointF(cx + ca * 8.4 * s, cy + sa * 8.4 * s))
        elif self.kind == "coffee":
            # 杯身 + 把手 + 蒸汽 + 杯碟
            L(-6.6, -1.2, 4.6, -1.2)
            L(4.6, -1.2, 3.7, 4.9)
            L(3.7, 4.9, -5.0, 4.9)
            L(-5.0, 4.9, -6.6, -1.2)
            p.drawArc(QRectF(cx + 3.8 * s, cy - 0.9 * s, 6.8 * s, 5.4 * s), 90 * 16, -180 * 16)
            L(-7.6, 7.6, 5.4, 7.6)
            for dx in (-3.8, -0.3, 3.0):
                L(dx, -8.6, dx, -5.4)
                L(dx, -5.4, dx - 0.9, -3.8)
        elif self.kind == "map":
            # 定位图钉（同面板 map 图标）：圆 + 两条斜线 + 实心内点
            p.drawEllipse(QRectF(cx + (8.6 - 14) * s, cy + (5.8 - 14) * s, 10.8 * s, 10.8 * s))
            L(9.6 - 14, 13.8 - 14, 0.0, 22.4 - 14)
            L(4.4, -0.2, 0.0, 8.4)
            p.setPen(_Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(QRectF(cx + (12.4 - 14) * s, cy + (9.6 - 14) * s, 3.2 * s, 3.2 * s))
        elif self.kind == "box":
            # 立方体（同面板 box 图标）：模组配置
            for a, b in (((6, 9.8), (14, 5.6)), ((14, 5.6), (22, 9.8)),
                         ((22, 9.8), (22, 18.2)), ((22, 18.2), (14, 22.4)),
                         ((14, 22.4), (6, 18.2)), ((6, 18.2), (6, 9.8)),
                         ((14, 14), (6, 9.8)), ((14, 14), (22, 9.8)),
                         ((14, 14), (14, 22.4))):
                L(a[0] - 14, a[1] - 14, b[0] - 14, b[1] - 14)
        p.end()


class RoundIconButton(QAbstractButton):
    """圆形矢量图标按钮（参考 NODO 顶栏 / 底部圆形按钮）：刷新、窗口控制、添加。"""

    def __init__(self, kind: str, size: int = 30, tooltip: str = "") -> None:
        super().__init__()
        self.kind = kind
        self._size = size
        if tooltip:
            self.setToolTip(tooltip)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        try:
            self.update()
        except Exception:
            pass

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QPointF, QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        hovered = False
        try:
            hovered = bool(self.underMouse())
        except Exception:
            pass
        close = self.kind == "close"
        if hovered:
            p.setPen(_Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.DANGER if close else T.HOVER))
            p.drawEllipse(QRectF(0.5, 0.5, w - 1, h - 1))
        col = QColor("#FFFFFF" if (close and hovered) else (T.TEXT if hovered else T.MUTED))
        k = w / 30.0
        pen_w = 1.7
        p.setPen(QPen(col, pen_w, _Qt.PenStyle.SolidLine, _Qt.PenCapStyle.RoundCap, _Qt.PenJoinStyle.RoundJoin))
        p.setBrush(_Qt.BrushStyle.NoBrush)
        if self.kind == "min":
            p.drawLine(QPointF(cx - 5 * k, cy), QPointF(cx + 5 * k, cy))
        elif self.kind == "max":
            p.drawRoundedRect(QRectF(cx - 4.6 * k, cy - 4.6 * k, 9.2 * k, 9.2 * k), 1.6 * k, 1.6 * k)
        elif self.kind == "restore":
            p.drawRoundedRect(QRectF(cx - 4.6 * k, cy - 1.2 * k, 6.4 * k, 6.4 * k), 1.4 * k, 1.4 * k)
            p.drawLine(QPointF(cx - 2.6 * k, cy - 2.6 * k), QPointF(cx + 2.2 * k, cy - 2.6 * k))
            p.drawLine(QPointF(cx + 2.2 * k, cy - 2.6 * k), QPointF(cx + 4.4 * k, cy - 0.4 * k))
            p.drawLine(QPointF(cx + 4.4 * k, cy - 0.4 * k), QPointF(cx + 4.4 * k, cy + 3.2 * k))
        elif self.kind == "close":
            d = 4.4 * k
            p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            p.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))
        elif self.kind == "refresh":
            r = 5.6 * k
            p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 55 * 16, 285 * 16)
            # 箭头（接在弧线起点 55° 处，朝顺时针方向）
            ang = math.radians(55)
            ax, ay = cx + r * math.cos(ang), cy - r * math.sin(ang)
            p.drawLine(QPointF(ax, ay), QPointF(ax + 3.4 * k, ay - 0.2 * k))
            p.drawLine(QPointF(ax, ay), QPointF(ax + 0.2 * k, ay - 3.6 * k))
        elif self.kind == "plus":
            d = 4.2 * k
            p.drawLine(QPointF(cx - d, cy), QPointF(cx + d, cy))
            p.drawLine(QPointF(cx, cy - d), QPointF(cx, cy + d))
        p.end()


class LinkIconButton(QAbstractButton):
    """底部常用链接的圆形图标按钮（参照 NODO 底栏 CF / GH / HF 圆钮）。

    没有图片素材时先用占位图形：☕ 咖啡杯 / ▶ 电视播放（B站）/ 自定义链接取名称首字。
    链接网址为空也照样显示占位圆钮，点击时弹出输入框补填网址。
    """

    def __init__(self, name: str, url: str = "") -> None:
        super().__init__()
        self.name = name
        self.has_url = bool((url or "").strip())
        self.setText(name)   # 文本不直接显示，供无障碍/测试读取
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if self.has_url:
            self.setToolTip(f"{name}\n{url}")
        else:
            self.setToolTip(f"{name}（未设置链接，点击填写网址）")

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QPointF, QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        hovered = False
        try:
            hovered = bool(self.underMouse())
        except Exception:
            pass
        p.setPen(QPen(QColor(T.ACCENT if hovered else T.BORDER), 1.0))
        p.setBrush(QColor(T.PANEL_ALT if hovered else T.PANEL))
        p.drawEllipse(QRectF(0.5, 0.5, w - 1, h - 1))
        col = QColor(T.ACCENT if hovered else (T.TEXT if self.has_url else T.MUTED))
        p.setPen(QPen(col, 1.6, _Qt.PenStyle.SolidLine, _Qt.PenCapStyle.RoundCap, _Qt.PenJoinStyle.RoundJoin))
        p.setBrush(_Qt.BrushStyle.NoBrush)
        nm = self.name or ""
        if "咖啡" in nm:
            # 占位：小咖啡杯 + 蒸汽
            p.drawLine(QPointF(cx - 5.2, cy - 2.2), QPointF(cx + 3.4, cy - 2.2))
            p.drawLine(QPointF(cx + 3.4, cy - 2.2), QPointF(cx + 2.6, cy + 3.4))
            p.drawLine(QPointF(cx + 2.6, cy + 3.4), QPointF(cx - 4.2, cy + 3.4))
            p.drawLine(QPointF(cx - 4.2, cy + 3.4), QPointF(cx - 5.2, cy - 2.2))
            p.drawArc(QRectF(cx + 2.6, cy - 1.6, 4.8, 3.8), 90 * 16, -180 * 16)
            p.drawLine(QPointF(cx - 5.8, cy + 5.4), QPointF(cx + 3.8, cy + 5.4))
            p.drawLine(QPointF(cx - 2.4, cy - 5.6), QPointF(cx - 2.4, cy - 4.0))
            p.drawLine(QPointF(cx + 0.6, cy - 5.6), QPointF(cx + 0.6, cy - 4.0))
        elif "B站" in nm or "bilibili" in nm.lower():
            # 占位：小电视 + 播放三角（B站）
            p.drawRoundedRect(QRectF(cx - 6.0, cy - 3.4, 12.0, 8.2), 2.0, 2.0)
            p.drawLine(QPointF(cx - 3.4, cy - 5.6), QPointF(cx - 2.0, cy - 3.6))
            p.drawLine(QPointF(cx + 3.4, cy - 5.6), QPointF(cx + 2.0, cy - 3.6))
            p.setBrush(col)
            p.setPen(_Qt.PenStyle.NoPen)
            p.drawPolygon([QPointF(cx - 1.5, cy - 1.0), QPointF(cx - 1.5, cy + 2.6),
                           QPointF(cx + 2.0, cy + 0.8)])
        else:
            # 自定义链接：名称首字占位
            p.setPen(col)
            p.setFont(T.sans_font(8, True))
            p.drawText(self.rect(), int(_Qt.AlignmentFlag.AlignCenter), nm[:1] or "?")
        p.end()


class MiniRing(QWidget):
    """环形小指标（参考 NODO 启动器状态环）：显示配置就绪度 0-100%。"""

    def __init__(self, size: int = 56) -> None:
        super().__init__()
        self._value = -1
        self._text = ""
        self.setFixedSize(size, size)

    def set_value(self, value: int, text: str = "") -> None:
        v = max(0, min(100, int(value)))
        t = text or f"{v}%"
        if v == self._value and t == self._text:
            return
        self._value, self._text = v, t
        try:
            self.update()
        except Exception:
            pass

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        w, h = self.width(), self.height()
        pen = 5.5
        rect = QRectF(pen / 2 + 1, pen / 2 + 1, w - pen - 2, h - pen - 2)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(T.BORDER_HI), pen, _Qt.PenStyle.SolidLine, _Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 0, 360 * 16)
        val = max(0, min(100, self._value))
        p.setPen(QPen(QColor(T.OK if val >= 100 else T.ACCENT), pen, _Qt.PenStyle.SolidLine, _Qt.PenCapStyle.RoundCap))
        if val > 0:
            p.drawArc(rect, 90 * 16, -int(360 * 16 * val / 100))
        p.setPen(QColor(T.TEXT))
        p.setFont(T.sans_font(9, True))
        p.drawText(self.rect(), int(_Qt.AlignmentFlag.AlignCenter), self._text)
        p.end()


class Panel(QFrame):
    def __init__(self, title: str, hint: str = "", icon: str = "") -> None:
        super().__init__()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QFrame()
        head.setObjectName("panelHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 2)
        hl.setSpacing(8)
        # 面板标题只留文字：每张卡片都配图标徽章只会加噪，不增信息
        self.title = QLabel(title)
        self.title.setObjectName("panelTitle")
        self.title.setFont(T.disp_font(11, True))
        hl.addWidget(self.title)
        self.hint = QLabel(hint)
        self.hint.setObjectName("panelHint")
        hl.addWidget(self.hint, 1)
        self.head_lay = hl   # 需要「右上角操作按钮」的页面可直接往标题行右侧追加
        lay.addWidget(head)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(6)
        lay.addLayout(self.body, 1)


class LogView(QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("logConsole")
        self.setReadOnly(True)
        self.setMaximumBlockCount(4000)
        self.setPlaceholderText("操作结果与保存明细会显示在这里")

    def log(self, text: str, level: str = "info") -> None:
        color = T.LEVEL_COLORS.get(level, T.TEXT_DIM)
        esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        esc = esc.replace("\r\n", "\n").replace("\n", "<br>")   # 多行明细真正换行显示
        self.appendHtml(f'<span style="color:{T.MUTED}">[·]</span> <span style="color:{color}">{esc}</span>')
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


def _stat(k: str, v: str, panel: Panel) -> QLabel:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    a = QLabel(k)
    a.setObjectName("statLabel")
    b = QLabel(v)
    b.setObjectName("statValue")
    lay.addWidget(a)
    lay.addStretch(1)
    lay.addWidget(b)
    panel.body.addWidget(w)
    return b


# ---------------------------------------------------------------- 首次设置向导
class ModeWizard(QDialog):
    """首次运行多步向导：服务器目录 → 工作模式 → 部署 → 模组源 → 完成。

    走完即可完全接管服务器；所有值都写进 Settings，后续可在「设置」里改。
    """
    STEPS = ("欢迎", "服务器目录", "工作模式", "部署文件夹", "模组源", "完成")

    def __init__(self, settings: core.Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("首次设置 · 服务器接管向导")
        self.setMinimumSize(680, 560)
        self._step = 0
        self._deploy_key = None
        self._deploy_report = None
        self._steam_cache = None          # Steam 自动识别结果（只探测一次）
        self._auto_server_hint = False    # 当前服务器目录是否来自 Steam 自动识别
        self._auto_repo_hint = False      # 当前模组源是否来自 Steam 自动识别

        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 18)
        lay.setSpacing(14)

        # 顶部：标题 + 环形数字 + 进度条（用户要的进度反馈）
        head = QFrame()
        head.setObjectName("wizHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 8)
        hl.setSpacing(10)
        self.lbl_step = QLabel()
        self.lbl_step.setObjectName("stepIndicator")
        hl.addWidget(self.lbl_step, 1)
        self.lbl_step_pct = QLabel("0%")
        self.lbl_step_pct.setObjectName("stepPct")
        hl.addWidget(self.lbl_step_pct)
        lay.addWidget(head)
        self.wiz_bar = QProgressBar()
        self.wiz_bar.setObjectName("wizBar")
        self.wiz_bar.setRange(0, 100)
        self.wiz_bar.setTextVisible(False)
        self.wiz_bar.setFixedHeight(6)
        lay.addWidget(self.wiz_bar)

        # 步骤页容器
        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_welcome())   # 0
        self.stack.addWidget(self._page_server())    # 1
        self.stack.addWidget(self._page_mode())      # 2
        self.stack.addWidget(self._page_deploy())    # 3
        self.stack.addWidget(self._page_mods())      # 4
        self.stack.addWidget(self._page_done())      # 5
        lay.addWidget(self.stack, 1)

        # 底部导航
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.btn_prev = _btn("上一步")
        self.btn_prev.clicked.connect(self._prev)
        self.btn_next = _btn("下一步", "primary")
        self.btn_next.clicked.connect(self._next)
        bar.addWidget(self.btn_prev)
        bar.addWidget(self.btn_next)
        lay.addLayout(bar)

        # 初值：从已有 settings 回填
        self.ed_server.setText(str(settings.get("server_root") or ""))
        self.ed_repo.setText(str(settings.get("mod_repo") or ""))
        mode = settings.get("workspace_mode") or core.MODE_SERVER
        (self.rb_internal if mode == core.MODE_INTERNAL else self.rb_server).setChecked(True)
        self._refresh_cards()

        # 没填过的项：以 Steam 目录为核心自动识别并填入（不对可点「浏览…」手动改）
        if not self.ed_server.text().strip():
            self._auto_detect_server(manual=False)
        if not self.ed_repo.text().strip():
            self._auto_detect_repo(manual=False)
        self._goto(0)

    # ---------- 各步骤页 ----------
    def _page_welcome(self) -> QWidget:
        p = QWidget()
        v = QVBoxLayout(p)
        v.setContentsMargins(6, 10, 6, 10)
        v.setSpacing(10)
        t = QLabel("欢迎使用 DayZ 服务器控制台")
        t.setObjectName("sectionTitle")
        v.addWidget(t)
        lead = QLabel(
            "这个向导会用几步完成服务器的初始设置。走完之后，你以后只需要"
            "加载一个预设、点「启动」，就能接管整台服务器。所有设置都能随时在「⚙ 设置」里改。"
        )
        lead.setObjectName("wizardLead")
        lead.setWordWrap(True)
        v.addWidget(lead)
        steps = QLabel(
            "① 选择服务器目录 —— 自动从 Steam 识别 DayZ 服务器目录（不对可手动改）\n"
            "② 选择工作模式 —— 独立管理 or 直接用服务器文件（含各自的优缺点）\n"
            "③ 部署工作文件夹 —— 选独立模式时，软件目录内自动生成模组/任务文件夹，serverDZ.cfg 直接放根目录\n"
            "④ 模组源 —— 自动从 Steam 识别 !Workshop 模组目录（不对可手动改）；可选填自定义模组源\n"
            "⑤ 完成 —— 确认设置，之后加载预设即可一键启动"
        )
        steps.setObjectName("wizardStepList")
        v.addWidget(steps)
        note = QLabel("提示：如果暂时没想好，直接选默认的「服务器模式」最稳妥。")
        note.setObjectName("hintText")
        note.setWordWrap(True)
        v.addWidget(note)
        v.addStretch(1)
        return p

    def _page_server(self) -> QWidget:
        p = QWidget()
        v = QVBoxLayout(p)
        v.setContentsMargins(6, 10, 6, 10)
        v.setSpacing(10)
        t = QLabel("选择服务器目录")
        t.setObjectName("sectionTitle")
        v.addWidget(t)
        d = QLabel("选择包含 DayZServer_x64.exe 的目录。软件会在这一步定位服务器，后面挂载模组、读 CFG 和地图任务都基于它。")
        d.setObjectName("wizardLead")
        d.setWordWrap(True)
        v.addWidget(d)
        rp = QHBoxLayout()
        self.ed_server = QLineEdit()
        self.ed_server.setPlaceholderText("例如：D:/Steam/steamapps/common/DayZServer（含 DayZServer_x64.exe）")
        self.ed_server.textEdited.connect(self._on_server_edited)
        self.btn_auto_server = _btn("自动识别")
        self.btn_auto_server.setToolTip("以 Steam 目录为核心自动识别 DayZ 服务器目录（识别不对可点「浏览…」手动选）")
        self.btn_auto_server.clicked.connect(lambda: self._auto_detect_server(manual=True))
        bp = _btn("浏览…")
        def pick():
            start = self.ed_server.text() or str(Path.home())
            chosen = QFileDialog.getExistingDirectory(self, "选择服务器目录", start)
            if chosen:
                self.ed_server.setText(chosen)
                self._auto_server_hint = False
                self._check_server()
        bp.clicked.connect(pick)
        rp.addWidget(self.ed_server, 1)
        rp.addWidget(self.btn_auto_server)
        rp.addWidget(bp)
        v.addLayout(rp)
        self.lbl_server_check = QLabel("尚未选择目录")
        self.lbl_server_check.setObjectName("hintText")
        self.lbl_server_check.setWordWrap(True)
        v.addWidget(self.lbl_server_check)
        bp.clicked.connect(self._check_server)
        v.addStretch(1)
        return p

    def _mode_card(self, title: str, desc: str, pro: str, note: str) -> tuple[QFrame, QRadioButton]:
        card = QFrame()
        card.setObjectName("modeCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 12, 14, 12)
        cv.setSpacing(6)
        rb = QRadioButton(title)
        rb.setObjectName("modeTitle")
        rb.toggled.connect(self._refresh_cards)
        cv.addWidget(rb)
        dl = QLabel(desc)
        dl.setObjectName("modeDesc")
        dl.setWordWrap(True)
        cv.addWidget(dl)
        pl = QLabel(pro)
        pl.setObjectName("modePro")
        pl.setWordWrap(True)
        cv.addWidget(pl)
        nl = QLabel(note)
        nl.setObjectName("modeNote")
        nl.setWordWrap(True)
        cv.addWidget(nl)
        return card, rb

    def _page_mode(self) -> QWidget:
        p = QWidget()
        v = QVBoxLayout(p)
        v.setContentsMargins(6, 8, 6, 8)
        v.setSpacing(10)
        t = QLabel("选择工作模式")
        t.setObjectName("sectionTitle")
        v.addWidget(t)
        d = QLabel("两种模式的区别在于：模组链接、CFG、地图任务这些工作文件放在哪里。选完可以随时在设置里切换。")
        d.setObjectName("wizardLead")
        d.setWordWrap(True)
        v.addWidget(d)

        self.card_server, self.rb_server = self._mode_card(
            "直接使用服务器里的文件（传统模式）",
            "模组链接直接挂在服务器根目录（@XXX），只建 A_Profiles；CFG 和地图任务直接读取服务器里的文件。",
            "优点：传统模式，不容易出错，对模组兼容性更好。",
            "适用：想要最稳妥、和原服务器目录结构一致、兼容老模组。",
        )
        self.rb_server.setChecked(True)
        v.addWidget(self.card_server, 1)

        self.card_internal, self.rb_internal = self._mode_card(
            "独立内容（软件目录内管理）",
            "在软件目录建立「DAYZ_start」，内含 A_Mods / A_ServerMods / A_Profiles / 地图任务，serverDZ.cfg 直接放根目录；地图任务会自动从服务器复制一份到软件里。",
            "优点：方便管理，设置项都集中在软件里，好找好改。",
            "注意：地图任务是一份副本，改完需同步回服务器才生效。",
        )
        v.addWidget(self.card_internal, 1)
        # ★ 两个单选按钮分属不同 QFrame，默认 autoExclusive 不跨 parent —— 必须用 QButtonGroup 显式互斥
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.rb_server)
        self.mode_group.addButton(self.rb_internal)
        return p

    def _page_deploy(self) -> QWidget:
        p = QWidget()
        v = QVBoxLayout(p)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(12)
        t = QLabel("部署工作文件夹")
        t.setObjectName("sectionTitle")
        v.addWidget(t)
        self.lbl_deploy_lead = QLabel("")
        self.lbl_deploy_lead.setObjectName("wizardLead")
        self.lbl_deploy_lead.setWordWrap(True)
        v.addWidget(self.lbl_deploy_lead)

        # 可视化部署清单：一张卡片，逐项显示已完成状态
        card = QFrame()
        card.setObjectName("deployCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(18, 16, 18, 16)
        cv.setSpacing(4)
        head = QLabel("部署进度")
        head.setObjectName("deployCardHead")
        cv.addWidget(head)
        self.deploy_bar = QProgressBar()
        self.deploy_bar.setObjectName("deployBar")
        self.deploy_bar.setRange(0, 100)
        self.deploy_bar.setTextVisible(False)
        self.deploy_bar.setFixedHeight(7)
        cv.addWidget(self.deploy_bar)
        self.deploy_steps: list[QLabel] = []
        for line in (
            "定位服务器程序",
            "建立模组挂载目录",
            "准备模组存档目录",
            "接入服务器CFG设置与地图任务",
        ):
            row = QLabel(f"○  {line}")
            row.setObjectName("deployStep")
            self.deploy_steps.append(row)
            cv.addWidget(row)
        self.lbl_deploy = QLabel("")
        self.lbl_deploy.setObjectName("deployDetail")
        self.lbl_deploy.setWordWrap(True)
        cv.addWidget(self.lbl_deploy)
        v.addWidget(card, 1)

        d = QLabel(
            "独立模式在软件目录建「DAYZ_start」（A_Mods / A_ServerMods / A_Profiles / 地图任务），"
            "serverDZ.cfg 直接放根目录（由软件内置的默认 CFG 写入），地图任务从服务器复制一份；"
            "服务器模式模组链接直接挂服务器根目录，CFG 与地图任务用服务器里的。"
        )
        d.setObjectName("hintText")
        d.setWordWrap(True)
        v.addWidget(d)
        return p

    def _do_deploy(self) -> None:
        """进入部署页时，按当前选择创建工作文件夹（幂等，重复进入不重复建）。"""
        root = self.ed_server.text().strip()
        mode = core.MODE_INTERNAL if self.rb_internal.isChecked() else core.MODE_SERVER
        key = (root, mode, self.settings.get("work_dir", "") or "")
        if self._deploy_key == key:
            return
        self._deploy_key = key
        if not root or not Path(root, "DayZServer_x64.exe").is_file():
            self.lbl_deploy_lead.setText("服务器目录无效，请返回第 1 步重新选择。")
            for row in self.deploy_steps:
                row.setText("○  " + row.text()[4:])
            self.deploy_bar.setValue(0)
            self.lbl_deploy.setText("")
            return
        # 用临时 Settings 构造工作区，不落盘（最终在 _accept 统一保存）
        tmp = core.Settings(self.settings.data_dir)
        tmp.data = dict(self.settings.data)
        tmp.data["server_root"] = root
        tmp.data["workspace_mode"] = mode
        ws = core.build_workspace(tmp)
        rep = core.deploy_workspace(ws)
        self._deploy_report = rep
        if mode == core.MODE_INTERNAL:
            self.lbl_deploy_lead.setText("✔ 独立模式已部署 —— 工作文件夹建在软件目录内")
            work = ws.work_dir
        else:
            self.lbl_deploy_lead.setText("✔ 服务器模式已就绪 —— 模组链接直接挂在服务器根目录")
            work = ws.server_root
        # 逐项打勾 + 进度条充满
        done = (
            f"定位服务器程序：{ws.server_root / core.SERVER_EXE_NAME}",
            f"模组挂载目录：{ws.mods_dir}",
            f"模组存档目录：{ws.profiles_dir}",
            f"服务器CFG设置：{ws.cfg_path if ws.cfg_path.is_file() else '（用服务器内文件）'}",
        )
        for row, text in zip(self.deploy_steps, done):
            row.setText("✔  " + text)
            row.setObjectName("deployStepDone")
            row.style().unpolish(row); row.style().polish(row)
        self.deploy_bar.setValue(100)
        self.lbl_deploy.setText(f"工作目录：{work}\n" + rep.summary())

    def _page_mods(self) -> QWidget:
        p = QWidget()
        v = QVBoxLayout(p)
        v.setContentsMargins(6, 10, 6, 10)
        v.setSpacing(10)
        t = QLabel("模组源")
        t.setObjectName("sectionTitle")
        v.addWidget(t)
        d = QLabel(
            "模组源 = 存放 @XXX 模组的文件夹，一般是 Steam 里客户端 DayZ 根目录下的 !Workshop。"
            "加载预设后，软件只会把你预设里的模组清单拿到这个目录里比对："
            "有的建立链接，没有的列出跳过。不会复制、不改源目录，也不会去其它目录抓模组。"
        )
        d.setObjectName("wizardLead")
        d.setWordWrap(True)
        v.addWidget(d)

        rr = QHBoxLayout()
        self.ed_repo = QLineEdit()
        self.ed_repo.setPlaceholderText("一般是 Steam\\...\\common\\DayZ\\!Workshop（点「自动识别」或「浏览…」）")
        self.ed_repo.textEdited.connect(self._on_repo_edited)
        self.btn_auto_repo = _btn("自动识别")
        self.btn_auto_repo.setToolTip("以 Steam 目录为核心自动识别 DayZ 客户端下的 !Workshop 模组目录")
        self.btn_auto_repo.clicked.connect(lambda: self._auto_detect_repo(manual=True))
        self.lbl_repo_found = QLabel("")
        self.lbl_repo_found.setObjectName("hintText")
        self.lbl_repo_found.setWordWrap(True)
        v.addWidget(QLabel("模组源目录"))
        rr.addWidget(self.ed_repo, 1)
        rr.addWidget(self.btn_auto_repo)
        bp = _btn("浏览…")
        def pick_repo():
            d = QFileDialog.getExistingDirectory(self, "选择模组源目录（含 @XXX 文件夹）",
                                                 self.ed_repo.text() or str(Path.home()))
            if d:
                self.ed_repo.setText(d)
                self._auto_repo_hint = False
                self._check_repo()
        bp.clicked.connect(pick_repo)
        rr.addWidget(bp)
        v.addLayout(rr)
        v.addWidget(self.lbl_repo_found)

        note = QLabel("点「自动识别」会从 Steam 目录自动找客户端 DayZ 下的 !Workshop；"
                      "识别不对再点「浏览…」手动选（Steam 库里右键 DayZ → 管理 → 浏览本地文件，"
                      "打开后里面的 !Workshop 就是模组源）。")
        note.setObjectName("hintText")
        note.setWordWrap(True)
        v.addWidget(note)

        # ---- 自定义模组源（选填）：主模组源里找不到的模组来这里按同名文件夹找 ----
        t2 = QLabel("自定义模组源（选填）")
        t2.setObjectName("sectionTitle")
        v.addWidget(t2)
        d2 = QLabel(
            "选填，不选也可以。预设里标为 Local 的本地模组（例如 @BM_CAJAN）或主模组源里没有的模组，"
            "会再到这个自定义模组源里按同名 @ 文件夹找一次；主模组源里已有的模组始终以主源为准。"
        )
        d2.setObjectName("wizardLead")
        d2.setWordWrap(True)
        v.addWidget(d2)
        cr = QHBoxLayout()
        self.ed_repo_custom = QLineEdit()
        self.ed_repo_custom.setPlaceholderText("选填：另一个放 @XXX 模组的文件夹（不填则只在主模组源里查找）")
        self.ed_repo_custom.textChanged.connect(self._check_repo_custom)
        cr.addWidget(self.ed_repo_custom, 1)
        bpc = _btn("浏览…")
        def pick_repo_custom():
            d = QFileDialog.getExistingDirectory(self, "选择自定义模组源（含 @XXX 文件夹）",
                                                 self.ed_repo_custom.text().strip() or str(Path.home()))
            if d:
                self.ed_repo_custom.setText(d)
        bpc.clicked.connect(pick_repo_custom)
        cr.addWidget(bpc)
        v.addLayout(cr)
        self.lbl_repo_custom_found = QLabel("选填：不填则只在主模组源里查找模组。")
        self.lbl_repo_custom_found.setObjectName("hintText")
        self.lbl_repo_custom_found.setWordWrap(True)
        v.addWidget(self.lbl_repo_custom_found)
        v.addStretch(1)
        return p

    def _page_done(self) -> QWidget:
        p = QWidget()
        v = QVBoxLayout(p)
        v.setContentsMargins(6, 10, 6, 10)
        v.setSpacing(10)
        t = QLabel("完成")
        t.setObjectName("sectionTitle")
        v.addWidget(t)
        d = QLabel("下面是本次设置摘要。点「完成」保存，之后加载预设 → 点「启动」即可接管服务器。")
        d.setObjectName("wizardLead")
        d.setWordWrap(True)
        v.addWidget(d)
        self.lbl_summary = QLabel("")
        self.lbl_summary.setObjectName("summaryBox")
        self.lbl_summary.setWordWrap(True)
        v.addWidget(self.lbl_summary, 1)
        tail = QLabel("以后要调整：顶栏「⚙ 设置」里可改路径、模式和端口。")
        tail.setObjectName("hintText")
        tail.setWordWrap(True)
        v.addWidget(tail)
        return p

    # ---------- 导航 ----------
    def _goto(self, step: int) -> None:
        self._step = max(0, min(len(self.STEPS) - 1, step))
        self.stack.setCurrentIndex(self._step)
        # 进度条 + 百分比；最后一步为 100%
        pct = round(self._step / (len(self.STEPS) - 1) * 100)
        self.wiz_bar.setValue(pct)
        self.lbl_step_pct.setText(f"{pct}%")
        self.lbl_step.setText(f"第 {self._step + 1} / {len(self.STEPS)} 步 · {self.STEPS[self._step]}")
        self.btn_prev.setEnabled(self._step > 0)
        self.btn_next.setText("完成" if self._step == len(self.STEPS) - 1 else "下一步")
        if self._step == 1:
            if not self.ed_server.text().strip():
                self._auto_detect_server(manual=False)
            self._check_server()
        if self._step == 3:
            self._do_deploy()
        if self._step == 4:
            if not self.ed_repo.text().strip():
                self._auto_detect_repo(manual=False)
            self._check_repo()
            self._check_repo_custom()
        if self._step == len(self.STEPS) - 1:
            self._fill_summary()

    def _refresh_cards(self) -> None:
        sel = getattr(self, "rb_internal", None)
        if sel is None:
            return
        internal = sel.isChecked()
        self.card_server.setObjectName("modeCardSel" if not internal else "modeCard")
        self.card_internal.setObjectName("modeCardSel" if internal else "modeCard")
        # objectName 变化后需要重新 polish 才能生效（真机 Qt）；mock 环境忽略即可
        for card in (self.card_server, self.card_internal):
            try:
                card.style().unpolish(card)
                card.style().polish(card)
            except Exception:
                pass

    # ---------- Steam 自动识别（服务器目录 + 模组源） ----------
    def _steam_assets(self):
        """Steam 自动识别结果（整个向导只探测一次，避免重复读注册表/扫描磁盘）。"""
        if self._steam_cache is None:
            try:
                self._steam_cache = core.detect_steam_assets()
            except Exception:  # noqa: BLE001
                self._steam_cache = core.SteamAssets()
        return self._steam_cache

    def _on_server_edited(self, _text: str = "") -> None:
        self._auto_server_hint = False

    def _on_repo_edited(self, _text: str = "") -> None:
        self._auto_repo_hint = False

    def _nearby_repo(self):
        """Steam 找不到时的兜底：服务器目录附近的模组源（如整合包旁的「模组」目录）。"""
        root = self.ed_server.text().strip()
        if not root or not Path(root).is_dir():
            return None
        try:
            cand = core.detect_mod_repo(Path(root), "")
            if cand.is_dir() and core.list_repo_mods(cand):
                return cand
        except Exception:  # noqa: BLE001
            pass
        return None

    def _auto_detect_server(self, manual: bool = False) -> None:
        """以 Steam 目录为核心自动识别 DayZ 服务器目录（steamapps/common/DayZServer）。"""
        if not manual and self.ed_server.text().strip():
            return
        srv = self._steam_assets().server_dir
        if srv is not None:
            self.ed_server.setText(str(srv))
            self._auto_server_hint = True
            self._check_server()
            if not self.ed_repo.text().strip():
                self._auto_detect_repo(manual=False)
        else:
            self._auto_server_hint = False
            self.lbl_server_check.setText(
                "未在 Steam 目录中找到 DayZServer（DayZ 服务端）\n"
                "请点「浏览…」手动选择含 DayZServer_x64.exe 的服务器目录。"
            )

    def _auto_detect_repo(self, manual: bool = False) -> None:
        """以 Steam 目录为核心自动识别模组源（客户端 DayZ 下的 !Workshop）。"""
        if not manual and self.ed_repo.text().strip():
            return
        repo = self._steam_assets().repo_dir
        if repo is None:
            repo = self._nearby_repo()
        if repo is not None:
            self.ed_repo.setText(str(repo))
            self._auto_repo_hint = True
            self._check_repo()
        else:
            self._auto_repo_hint = False
            self.lbl_repo_found.setText(
                "未在 Steam 目录中找到模组源（客户端 DayZ\\!Workshop，含 @XXX 模组）\n"
                "请点「浏览…」手动选择存放 @XXX 模组的文件夹。"
            )

    def _check_server(self, *_args) -> None:
        root = self.ed_server.text().strip()
        exe = Path(root, "DayZServer_x64.exe") if root else None
        if root and exe and exe.is_file():
            head = "Steam 自动识别：" if self._auto_server_hint else ""
            msg = f"✔ {head}已找到服务器程序：{exe}"
            mp = Path(root) / "mpmissions"
            if not mp.is_dir():
                msg += "\n⚠ 服务器无 mpmissions 地图任务文件，需手动配置（独立模式部署后请把地图任务放进 mpmissions，或稍后手动指定）。"
            else:
                try:
                    has_task = any(d.is_dir() and (d / "db").is_dir() for d in mp.iterdir())
                except OSError:
                    has_task = False
                if not has_task:
                    msg += "\n⚠ 服务器 mpmissions 里没有地图任务，需手动配置。"
            self.lbl_server_check.setText(msg)
        elif root:
            self.lbl_server_check.setText("✘ 该目录下没有 DayZServer_x64.exe，请重新选择。")
        else:
            self.lbl_server_check.setText("尚未选择目录")

    def _check_repo(self, *_args) -> None:
        override = self.ed_repo.text().strip()
        if override:
            p = Path(override)
            if p.is_dir():
                head = "Steam 自动识别：" if self._auto_repo_hint else ""
                n = len(core.list_repo_mods(p))
                self.lbl_repo_found.setText(f"✔ {head}模组源：{override}（含 {n} 个 @ 模组）")
            else:
                self.lbl_repo_found.setText(f"✘ 目录不存在，请重新选择：{override}")
            return
        # 没填：给建议但不自动保存（进入第 5 步 / 点「自动识别」时才会真正填入）
        suggest = self._steam_assets().repo_dir or self._nearby_repo()
        if suggest and suggest.is_dir():
            self.lbl_repo_found.setText(
                f"建议模组源：{suggest}（点「自动识别」填入，或点「浏览…」改用别的目录）"
            )
        else:
            self.lbl_repo_found.setText("尚未指定模组源，请点「自动识别」或「浏览…」选择存放 @XXX 模组的文件夹。")

    def _check_repo_custom(self, *_args) -> None:
        val = self.ed_repo_custom.text().strip()
        if not val:
            self.lbl_repo_custom_found.setText("选填：不填则只在主模组源里查找模组。")
            return
        p = Path(val)
        if p.is_dir():
            n = len(core.list_repo_mods(p))
            self.lbl_repo_custom_found.setText(f"✔ 自定义模组源：{val}（含 {n} 个 @ 模组）")
        else:
            self.lbl_repo_custom_found.setText(f"✘ 目录不存在，请重新选择：{val}")

    def _fill_summary(self) -> None:
        mode_txt = "独立内容（软件目录内管理）" if self.rb_internal.isChecked() else "服务器文件（传统模式）"
        root = self.ed_server.text().strip()
        repo = self.ed_repo.text().strip() or "（未设置：加载预设前需先指定模组源）"
        custom = self.ed_repo_custom.text().strip() or "（未设置·选填）"
        self.lbl_summary.setText(
            f"服务器目录：{root or '（未设置）'}\n"
            f"工作模式：{mode_txt}\n"
            f"模组源：{repo}\n"
            f"自定义模组源：{custom}\n\n"
            "下一步：在「服务器功能 → 模组管理」里加载一个预设，然后点「启动服务器」。"
        )

    def _next(self) -> None:
        if self._step == 1:
            self._check_server()
            root = self.ed_server.text().strip()
            if not root or not Path(root, "DayZServer_x64.exe").is_file():
                QMessageBox.warning(self, "服务器目录无效", "请选择含 DayZServer_x64.exe 的服务器目录后再继续。")
                return
        # ★ 最后一步的按钮文字是「完成」，必须真正调用 _accept 保存并关闭，
        #   否则 _goto 会把 step clamp 在末页，窗口卡死无法关闭。
        if self._step == len(self.STEPS) - 1:
            self._accept()
            return
        self._goto(self._step + 1)

    def _prev(self) -> None:
        self._goto(self._step - 1)

    def _accept(self) -> None:
        root = self.ed_server.text().strip()
        if not root or not Path(root, "DayZServer_x64.exe").is_file():
            QMessageBox.warning(self, "服务器目录无效", "请先完成第 1 步，选择含 DayZServer_x64.exe 的服务器目录。")
            return
        self.settings.set("server_root", root)
        self.settings.set("workspace_mode", core.MODE_INTERNAL if self.rb_internal.isChecked() else core.MODE_SERVER)
        self.settings.set("mod_repo", self.ed_repo.text().strip())
        self.settings.set("mod_repo_custom", self.ed_repo_custom.text().strip())
        self.settings.save()
        self.accept()


# 兼容旧引用
ModeWizardAlias = ModeWizard


# ---------------------------------------------------------------- 加载预设对话框
class PresetLoadDialog(QDialog):
    """加载 .html 预设：预览在模组源里找到/缺失的模组，确认后存为预设。

    和旧版软件逻辑一致：读预设 → 在模组源(！Workshop)里按 id/名字定位实体 → 挂载。
    """
    def __init__(self, result: "core.PresetParseResult", repo: Path, parent=None,
                 custom_repo: Path | None = None) -> None:
        super().__init__(parent)
        self.result = result
        self.setWindowTitle(f"加载预设 · {result.preset_name}")
        self.setMinimumSize(560, 480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(12)

        t = QLabel(f"预设「{result.preset_name}」")
        t.setObjectName("sectionTitle")
        lay.addWidget(t)

        def _from_custom(e) -> bool:
            if custom_repo is None or not e.resolved_from:
                return False
            try:
                return Path(e.resolved_from).resolve() == Path(custom_repo).resolve()
            except OSError:
                return False

        n_custom = sum(1 for e in result.found if _from_custom(e))
        src_txt = f"主模组源：{repo}"
        if custom_repo:
            src_txt += f"\n自定义模组源：{custom_repo}"
        extra = f"（其中 {n_custom} 个来自自定义模组源）" if n_custom else ""
        sub = QLabel(
            f"{src_txt}\n在模组源里找到 {len(result.found)} 个{extra}，缺失 {len(result.missing)} 个。"
            "点「确定」即保存预设并把这些模组链接到模组目录（只建链接，不复制）。"
        )
        sub.setObjectName("wizardLead")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.list = QListWidget()
        self.list.setObjectName("modList")
        for e in result.found:
            mark = "  ← 自定义模组源" if _from_custom(e) else ""
            self.list.addItem(f"✓  {e.resolved}    （{e.name}）{mark}")
        for e in result.missing:
            it = QListWidgetItem(f"✕  {e.name}    （模组源未找到，跳过）")
            it.setForeground(T_qcolor(T.MUTED))
            self.list.addItem(it)
        lay.addWidget(self.list, 1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        b_cancel = _btn("取消"); b_cancel.clicked.connect(self.reject)
        self.btn_ok = _btn("确定", "primary")
        self.btn_ok.setEnabled(bool(result.found))
        self.btn_ok.clicked.connect(self.accept)
        bar.addWidget(b_cancel); bar.addWidget(self.btn_ok)
        lay.addLayout(bar)


class AddModsDialog(QDialog):
    """向当前预设新增模组：勾选主模组源 / 自定义模组源里的 @ 模组，或浏览选择模组文件夹。

    ★ 只接受位于「主模组源」或「自定义模组源」里的模组文件夹：
      在源里 → 加入预设；不在源里 → 弹窗提醒（不加入）。
      因为预设只保存「@文件夹名」，链接时按名字到模组源里查找，源外的目录挂不上。
    """

    def __init__(self, repos: list[Path], existing: list[str], parent=None) -> None:
        super().__init__(parent)
        self.repos = [Path(r) for r in repos]
        self._existing = set(core.Preset.norm_list(existing))
        self.setWindowTitle("新增模组到预设")
        self.setMinimumSize(520, 440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)
        t = QLabel("新增模组")
        t.setObjectName("sectionTitle")
        lay.addWidget(t)
        src_names = []
        if self.repos:
            src_names.append(f"主模组源：{self.repos[0]}")
        if len(self.repos) > 1:
            src_names.append(f"自定义模组源：{self.repos[1]}")
        sub = QLabel(
            ("\n".join(src_names) if src_names else "（还没设置模组源）")
            + "\n勾选要加入当前预设的 @ 模组；也可点「浏览选择模组文件夹…」直接选源里的某个 @ 文件夹。"
        )
        sub.setObjectName("wizardLead")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.list = QListWidget()
        self.list.setObjectName("modList")
        seen: set[str] = set()
        for i, repo in enumerate(self.repos):
            for n in core.list_repo_mods(repo):
                if n in seen or n in self._existing:
                    continue
                seen.add(n)
                label = n + ("    （自定义模组源）" if i > 0 else "")
                self._append_item(n, label)
        if self.list.count() == 0:
            it = QListWidgetItem("（模组源里没有可新增的模组；可点下方浏览选择文件夹）")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        b_browse = _btn("浏览选择模组文件夹…")
        b_browse.setToolTip("选择主模组源或自定义模组源里的 @ 模组文件夹（源外面的目录会被拒绝并提醒）")
        b_browse.clicked.connect(self._browse)
        row.addWidget(b_browse)
        row.addStretch(1)
        lay.addLayout(row)

        bar = QHBoxLayout()
        bar.addStretch(1)
        b_cancel = _btn("取消"); b_cancel.clicked.connect(self.reject)
        self.btn_ok = _btn("添加到预设", "primary")
        self.btn_ok.clicked.connect(self.accept)
        bar.addWidget(b_cancel); bar.addWidget(self.btn_ok)
        lay.addLayout(bar)

    def _append_item(self, name: str, label: str) -> None:
        it = QListWidgetItem(label)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
        it.setCheckState(Qt.CheckState.Unchecked)
        it.setData(Qt.ItemDataRole.UserRole, name)
        self.list.addItem(it)

    def _source_of(self, folder: Path) -> Path | None:
        """判断文件夹是否位于某个已配置模组源里（直接子目录）。"""
        try:
            parent = folder.resolve().parent
        except OSError:
            return None
        for r in self.repos:
            try:
                if r.resolve() == parent:
                    return r
            except OSError:
                continue
        return None

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择 @ 模组文件夹（须在模组源里）",
                                             str(self.repos[0]) if self.repos else str(Path.home()))
        if not d:
            return
        folder = Path(d)
        if self._source_of(folder) is None:
            QMessageBox.warning(
                self, "不在模组源里",
                f"所选文件夹不在模组源或自定义模组源里，无法加入预设：\n{folder}\n\n"
                f"请选择主模组源或自定义模组源里的 @ 模组文件夹；\n"
                f"或者先把这个文件夹放进模组源，或在「设置」里把它所在目录设为自定义模组源。",
            )
            return
        name = folder.name
        if not name.startswith("@"):
            QMessageBox.warning(self, "不是 @ 模组文件夹",
                                f"模组文件夹名需要以 @ 开头：\n{folder}")
            return
        if name in self._existing:
            QMessageBox.information(self, "已在预设里", f"「{name}」已经在当前预设的模组清单里了。")
            return
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == name:
                it.setCheckState(Qt.CheckState.Checked)
                self.list.scrollToItem(it)
                return
        self._append_item(name, name)
        it = self.list.item(self.list.count() - 1)
        it.setCheckState(Qt.CheckState.Checked)
        self.list.scrollToItem(it)

    def chosen(self) -> list[str]:
        out: list[str] = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) and it.checkState() == Qt.CheckState.Checked:
                out.append(str(it.data(Qt.ItemDataRole.UserRole)))
        return out


class ServerModsDialog(QDialog):
    """手动链接服务端模组：勾选模组源里的 @ 模组，或直接浏览选择任意位置的模组文件夹。

    确定后在服务端模组目录建 junction 链接（只建链接、不复制文件、不走预设）。
    """

    def __init__(self, repo: Path | None, existing: list[str], parent=None) -> None:
        super().__init__(parent)
        self.repo = repo
        self._extra_sources: dict[str, Path] = {}   # 链接名 -> 直接选择的源目录
        self._last_browse = str(repo) if repo and repo.is_dir() else ""
        self.setWindowTitle("链接服务端模组")
        self.setMinimumSize(600, 500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(10)
        t = QLabel("勾选要链接到服务端模组目录的模组，或直接浏览选择模组文件夹")
        t.setObjectName("sectionTitle")
        lay.addWidget(t)
        repo_line = f"模组源：{repo}" if repo and repo.is_dir() else "模组源：未设置（仍可直接浏览选择任意位置的模组文件夹）"
        sub = QLabel(
            f"{repo_line}\n"
            "确定后按勾选在服务端模组目录建链接（junction，只建链接、不复制文件，不进预设）；"
            "直接选择的模组不必放在模组源里，选中 @模组 文件夹（或其中的 addons 目录）即可。"
        )
        sub.setObjectName("wizardLead"); sub.setWordWrap(True)
        lay.addWidget(sub)

        self.list = QListWidget(); self.list.setObjectName("modList")
        existing_l = {n.lstrip("@").lower() for n in existing}
        if repo and repo.is_dir():
            for name in core.list_repo_mods(repo):
                it = QListWidgetItem(name)
                it.setData(Qt.ItemDataRole.UserRole, name)
                it.setToolTip(str(repo / name))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if name.lstrip("@").lower() in existing_l else Qt.CheckState.Unchecked)
                self.list.addItem(it)
        if self.list.count() == 0:
            hint = QListWidgetItem("（模组源里没找到 @ 开头的模组，可点下方「浏览选择模组文件夹…」直接选择）")
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(hint)
        lay.addWidget(self.list, 1)

        tools = QHBoxLayout(); tools.setSpacing(8)
        self.btn_browse = _btn("浏览选择模组文件夹…")
        self.btn_browse.setToolTip("直接选择任意位置的 @模组 文件夹（或它里面的 addons 目录），不必先放进模组源")
        self.btn_browse.clicked.connect(self._browse)
        tools.addWidget(self.btn_browse)
        lbl_tip = QLabel("支持直接选 @模组 文件夹 / 模组内的 addons 目录 / 含 @模组 的上级目录")
        lbl_tip.setObjectName("wizardLead"); lbl_tip.setWordWrap(True)
        tools.addWidget(lbl_tip, 1)
        lay.addLayout(tools)

        bar = QHBoxLayout(); bar.addStretch(1)
        b_cancel = _btn("取消"); b_cancel.clicked.connect(self.reject)
        self.btn_ok = _btn("确定", "primary")
        self.btn_ok.clicked.connect(self.accept)
        bar.addWidget(b_cancel); bar.addWidget(self.btn_ok)
        lay.addLayout(bar)

    # ---------- 直接浏览选择 ----------
    @staticmethod
    def _mod_root_for(path: Path) -> Path:
        """把用户选的目录归到模组根目录：自身/最近的 @ 祖先；选到 addons 时取父目录。"""
        p = Path(path)
        for cand in (p, *p.parents):
            if cand.name.startswith("@"):
                return cand
        if p.name.lower() == "addons":
            return p.parent
        return p

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, "选择服务端模组文件夹（@模组 或其中的 addons 目录）", self._last_browse
        )
        if not d:
            return
        p = Path(d)
        self._last_browse = str(p)

        # 情况 1：选中的就是模组 / 模组内部（addons）→ 直接作为单个模组加入并勾选
        has_at_ancestor = any(c.name.startswith("@") for c in (p, *p.parents))
        if has_at_ancestor or p.name.lower() == "addons" or (p / "addons").is_dir():
            self._add_external(self._mod_root_for(p), checked=True)
            return

        # 情况 2：选中的是含 @模组 的上级目录 → 把其中的 @模组列出来（未勾选，由用户挑）
        subs = core.list_repo_mods(p)
        if subs:
            for name in subs:
                self._add_external(p / name, checked=False)
            return

        # 情况 3：普通文件夹也当作单个模组（链接名自动补 @）
        self._add_external(p, checked=True)

    def _add_external(self, src: Path, checked: bool = True) -> None:
        src = Path(src)
        name = src.name if src.name.startswith("@") else "@" + src.name
        # 已存在同名项：只更新勾选状态与来源
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == name:
                if checked:
                    it.setCheckState(Qt.CheckState.Checked)
                self._extra_sources[name] = src
                it.setText(f"{name}    ← {src}")
                it.setToolTip(f"直接选择的模组：{src}")
                return
        it = QListWidgetItem(f"{name}    ← {src}")
        it.setData(Qt.ItemDataRole.UserRole, name)
        it.setToolTip(f"直接选择的模组：{src}")
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.list.addItem(it)
        self._extra_sources[name] = src

    def chosen(self) -> list[str]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                name = it.data(Qt.ItemDataRole.UserRole) or it.text()
                name = str(name)
                if name.startswith("@"):
                    out.append(name)
        return out

    def chosen_sources(self) -> list[tuple[str, Path]]:
        """勾选的 (链接名, 源目录)：直接选择的用所选路径，其余用 模组源/名字。"""
        out: list[tuple[str, Path]] = []
        for name in self.chosen():
            src = self._extra_sources.get(name)
            if src is None:
                if not self.repo:
                    continue
                src = self.repo / name
            out.append((name, src))
        return out


# ---------------------------------------------------------------- CFG 页
class ToggleSwitch(QAbstractButton):
    """自绘开关（参考 BM整合包启动器可视化模式的复选框）：
    开启 = 柠绿轨道 + 深色圆点靠右；关闭 = 深色轨道 + 圆点靠左。"""

    def __init__(self, checked: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self.setFixedSize(44, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击切换 开启 / 关闭")

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        on = False
        try:
            on = bool(self.isChecked())
        except Exception:
            pass
        rect = QRectF(1, 3, w - 2, h - 6)
        if on:
            p.setPen(_Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(rect, (h - 6) / 2.0, (h - 6) / 2.0)
        else:
            p.setPen(QPen(QColor(T.BORDER_HI), 1.0))
            p.setBrush(QColor(T.PANEL_ALT))
            p.drawRoundedRect(rect, (h - 6) / 2.0, (h - 6) / 2.0)
        d = h - 10
        kx = w - d - 5 if on else 5
        p.setPen(_Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.INK if on else T.MUTED))
        p.drawEllipse(QRectF(kx, 5, d, d))
        p.end()


class CfgPage(QWidget):
    """serverDZ.cfg 可视化编辑（参考 BM整合包启动器「可视化模式」）：

    * 单列逐项：分组标题（柠绿 + 右侧条数）→ 每行 中文名 | 英文键名 | 控件 | 单位；
    * 顶部搜索框：按中文名 / 键名实时过滤；右侧「未修改 / 已修改」状态胶囊；
    * 底部操作条：重新载入 CFG / 备份 CFG / 保存 CFG / 打开目录 + 共解析 N 项；
    * 写回仍走 CfgDocument 字节级替换，只改对应键值，注释与其余字节不动。
    """

    COL_LABEL = 170
    COL_KEY = 190
    COL_CTL_MIN = 170
    COL_CTL_MAX = 360
    COL_UNIT = 56

    def __init__(self, log) -> None:
        super().__init__()
        self.log = log
        self.ws: core.Workspace | None = None
        self.doc = None
        self._widgets: dict[str, QWidget] = {}
        self._rows: list[tuple[object, QFrame]] = []
        self._groups: list[tuple[QWidget, list[object]]] = []
        self._bool_labels: dict[str, QLabel] = {}
        self._initial: dict[str, object] = {}
        self._row_by_key: dict[str, QFrame] = {}
        self._active_key: str | None = None
        self.mode = "visual"          # 可视化模式 / 文档模式（直接编辑 CFG 原文）
        self._doc_dirty = False
        self._raw_bytes = b""
        self._loading = False
        self._dirty = False
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        p = Panel("serverDZ.cfg", "只写改动项", icon="sliders")
        p.setToolTip("可视化模式 / 文档模式 · 只改写对应键值，其余字节原样保留")
        # 右上角操作：与 VPP 配置页同构 —— 统计 → 保存(primary)，30px 高
        self.lbl_count = QLabel("共解析 0 项")
        self.lbl_count.setObjectName("cfgCount")
        p.head_lay.addWidget(self.lbl_count)
        self.btn_save = _btn("保存 CFG", "primary")
        self.btn_save.setFixedHeight(30)
        self.btn_save.setMinimumWidth(118)
        self.btn_save.clicked.connect(self.save)
        p.head_lay.addWidget(self.btn_save)

        # 模式切换：紧跟 CFG 标题下方（可视化模式 / 文档模式）
        row0 = QHBoxLayout()
        row0.setSpacing(8)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self.btn_mode_vis = QPushButton("可视化模式")
        self.btn_mode_doc = QPushButton("文档模式")
        for b in (self.btn_mode_vis, self.btn_mode_doc):
            b.setObjectName("cfgModePill")
            b.setCheckable(True)
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self._mode_group.addButton(b)
            row0.addWidget(b)
        self.btn_mode_vis.setChecked(True)
        self.btn_mode_vis.setToolTip("逐项表单编辑：中文名 + 键名 + 控件，滚轮需先点击选中行")
        self.btn_mode_doc.setToolTip("文档模式：直接编辑 serverDZ.cfg 原文，保存时自动备份 .bak")
        self.btn_mode_vis.clicked.connect(lambda: self.set_mode("visual"))
        self.btn_mode_doc.clicked.connect(lambda: self.set_mode("doc"))
        row0.addStretch(1)
        p.body.addLayout(row0)

        # 路径：不再单设「打开目录」按钮，双击路径直接打开所在目录
        self.lbl_path = QLabel("")
        self.lbl_path.setObjectName("cfgPath")
        self.lbl_path.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_path.setToolTip("双击打开所在目录")
        self.lbl_path.installEventFilter(self)
        p.body.addWidget(self.lbl_path)

        # 工具条：搜索 + 修改状态
        tool = QHBoxLayout()
        tool.setSpacing(10)
        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("cfgSearch")
        self.ed_search.setPlaceholderText("搜索配置项：中文名 / 键名（如 玩家、maxPlayers）")
        # 不启用 QLineEdit 自带的清空按钮：深色主题下它的标准图标会渲染成乱码方块
        try:
            self.ed_search.setClearButtonEnabled(False)
        except Exception:
            pass
        tool.addWidget(self.ed_search, 1)
        self.btn_search_clear = _btn("清除")
        self.btn_search_clear.setObjectName("panelAction")
        self.btn_search_clear.setToolTip("清空搜索（在搜索框按 Esc 同样生效）")
        self.btn_search_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_search_clear.setVisible(False)
        self.btn_search_clear.clicked.connect(self.ed_search.clear)
        try:
            self.ed_search.installEventFilter(self)
        except Exception:
            pass
        tool.addWidget(self.btn_search_clear)
        self.lbl_state = QLabel("● 未修改")
        self.lbl_state.setObjectName("cfgState")
        self.lbl_state.setProperty("dirty", "false")
        self.lbl_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tool.addWidget(self.lbl_state)

        # 可视化面板：工具条 + 单列滚动区（与文档模式互斥显示）
        self.vis_panel = QWidget()
        self.vis_panel.setObjectName("cfgVisPane")
        vp = QVBoxLayout(self.vis_panel)
        vp.setContentsMargins(0, 0, 0, 0)
        vp.setSpacing(8)
        vp.addLayout(tool)

        # 单列滚动区
        self.scroll = QScrollArea()
        self.scroll.setObjectName("cfgScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        try:
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        except Exception:
            pass
        self.body_host = QWidget()
        self.body_host.setObjectName("cfgBody")
        self.body_lay = QVBoxLayout(self.body_host)
        self.body_lay.setContentsMargins(0, 2, 6, 4)
        self.body_lay.setSpacing(0)
        self.scroll.setWidget(self.body_host)
        try:
            self.scroll.viewport().installEventFilter(self)   # 点击空白处取消行激活
        except Exception:
            pass
        vp.addWidget(self.scroll, 1)
        p.body.addWidget(self.vis_panel, 1)

        # 文档模式：直接编辑 CFG 原文
        self.doc_editor = QPlainTextEdit()
        self.doc_editor.setObjectName("cfgDocEditor")
        self.doc_editor.setFont(T.mono_font(10))
        self.doc_editor.setPlaceholderText("文档模式：直接编辑 serverDZ.cfg 原文（保存前自动备份 .bak）")
        try:
            self.doc_editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        except Exception:
            pass
        try:
            self.doc_editor.textChanged.connect(self._on_doc_text_changed)
        except Exception:
            pass
        self.doc_editor.setVisible(False)
        p.body.addWidget(self.doc_editor, 1)
        root.addWidget(p, 1)

        try:
            self.ed_search.textChanged.connect(self._filter_rows)
        except Exception:
            pass

    # ---------- 模式切换（可视化 / 文档） ----------
    def _sync_mode_buttons(self) -> None:
        try:
            vis = self.mode == "visual"
            self.btn_mode_vis.setChecked(vis)
            self.btn_mode_doc.setChecked(not vis)
        except Exception:
            pass

    def _apply_mode_visibility(self) -> None:
        doc = getattr(self, "mode", "visual") == "doc"
        try:
            self.vis_panel.setVisible(not doc)
            self.doc_editor.setVisible(doc)
        except Exception:
            pass

    def set_mode(self, mode: str) -> None:
        """可视化模式 ⇄ 文档模式。可视化有未保存修改时先确认，避免误丢。"""
        mode = "doc" if mode == "doc" else "visual"
        if mode == self.mode:
            self._sync_mode_buttons()
            return
        if mode == "doc" and getattr(self, "_dirty", False):
            ans = QMessageBox.question(
                self, "切换文档模式",
                "可视化模式还有未保存的修改。\n切换到文档模式会重新读取磁盘上的 serverDZ.cfg，未保存修改将丢弃，继续？",
            )
            if ans != QMessageBox.StandardButton.Yes:
                self._sync_mode_buttons()
                return
        self.mode = mode
        self._sync_mode_buttons()
        self._apply_mode_visibility()
        if mode == "doc":
            self._load_doc_editor()
        else:
            self.reload()

    def _raw_bytes_now(self) -> bytes:
        ws = getattr(self, "ws", None)
        try:
            path = ws.cfg_path if ws is not None else None
            return path.read_bytes() if (path is not None and path.is_file()) else b""
        except OSError:
            return b""

    def _load_doc_editor(self) -> None:
        raw = self._raw_bytes_now()
        self._raw_bytes = raw
        try:
            text = raw.decode("utf-8", "replace")
        except Exception:
            text = ""
        if text.startswith("\ufeff"):
            text = text[1:]
        self._loading = True
        try:
            self.doc_editor.setPlainText(text.replace("\r\n", "\n"))
        except Exception:
            pass
        self._loading = False
        self._doc_dirty = False
        self._doc_update_count()
        if getattr(self, "btn_save", None) is not None:
            self._update_state()

    def _doc_update_count(self) -> None:
        try:
            text = self.doc_editor.toPlainText()
        except Exception:
            text = ""
        lines = len(text.replace("\r\n", "\n").split("\n"))
        self.lbl_count.setText(f"文档模式 · {lines} 行 · {len(text)} 字符")

    def _on_doc_text_changed(self) -> None:
        if getattr(self, "_loading", False):
            return
        self._doc_dirty = True
        self._doc_update_count()
        self._update_state()

    def _save_doc(self) -> None:
        """文档模式保存：按原换行风格写回全文，写前备份 .bak。"""
        ws = getattr(self, "ws", None)
        if ws is None:
            return
        path = ws.cfg_path
        try:
            text = self.doc_editor.toPlainText()
        except Exception:
            return
        old = self._raw_bytes_now()
        nl = "\r\n" if b"\r\n" in old else "\n"
        norm = text.replace("\r\n", "\n")
        if not norm.strip():
            self.log("CFG 文档为空，未保存", "warn")
            return
        if not norm.endswith("\n"):
            norm += "\n"
        data = norm.replace("\n", nl).encode("utf-8")
        if data == old:
            self.log("CFG 文档无改动", "dim")
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file():
                shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
            path.write_bytes(data)
            self.doc = load_cfg_doc(path) if path.is_file() else None
            self._raw_bytes = data
            self._doc_dirty = False
            self.log(f"已保存 CFG 文档（{len(norm.splitlines())} 行，备份 .bak）", "ok")
            self.reload()
        except OSError as exc:
            self.log(f"保存失败：{exc}", "error")

    # ---------- 生命周期 ----------
    def bind(self, ws: core.Workspace) -> None:
        self.ws = ws
        self.reload()

    def _clear_body(self) -> None:
        lay = self.body_lay
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget() if hasattr(it, "widget") else None
            if w is not None:
                try:
                    w.hide()
                    w.deleteLater()
                except Exception:
                    pass

    def reload(self) -> None:
        ws = getattr(self, "ws", None)
        if not ws:
            return
        path = ws.cfg_path
        self.lbl_path.setText(str(path))
        self.lbl_path.setToolTip(f"{path}\n双击打开所在目录")
        self.doc = load_cfg_doc(path) if path.is_file() else None
        self._loading = True
        self._clear_body()
        self._widgets.clear()
        self._rows.clear()
        self._groups.clear()
        self._row_by_key.clear()
        self._bool_labels.clear()
        self._active_key = None
        self._initial.clear()
        if self.doc is None:
            b = _btn("从服务器复制 serverDZ.cfg 到工作区", "primary")
            b.clicked.connect(self._copy_from_server)
            wrap = QWidget()
            wl = QVBoxLayout(wrap)
            wl.setContentsMargins(0, 28, 0, 0)
            wl.setSpacing(8)
            wl.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            tip = QLabel("工作区里还没有 serverDZ.cfg")
            tip.setObjectName("cfgEmpty")
            tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            wl.addWidget(tip)
            wl.addStretch(1)
            self.body_lay.addWidget(wrap, 1)
            self.lbl_count.setText("未载入 CFG")
            self._loading = False
            self._dirty = False
            self._update_state()
            if getattr(self, "mode", "visual") == "doc":
                self._apply_mode_visibility()
                self._load_doc_editor()
            return

        entries = self.doc.entries
        known = {spec.key for spec in FIELDS}
        groups: dict[str, list] = {g: [] for g in GROUP_ORDER}
        for spec in FIELDS:
            if spec.key in entries:
                groups.setdefault(spec.group, []).append(spec)
        # 未收录的键归到「其它（未收录）」，避免可视化模式看不到 / 改不了
        for key in self.doc.keys():
            if key not in known:
                spec = FieldSpec(key, key, GROUP_ORDER[-1], "text")
                groups[GROUP_ORDER[-1]].append(spec)
        total = 0
        for g in GROUP_ORDER:
            specs = [sp for sp in groups.get(g, []) if sp.key in entries]
            if not specs:
                continue
            total += len(specs)
            gw = QWidget()
            gw.setObjectName("cfgGroup")
            gv = QVBoxLayout(gw)
            gv.setContentsMargins(0, 8, 0, 0)
            gv.setSpacing(0)
            head = QFrame()
            head.setObjectName("cfgGroupHead")
            head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            hl = QHBoxLayout(head)
            hl.setContentsMargins(10, 7, 10, 6)
            ht = QLabel(str(g))
            ht.setObjectName("cfgGroupTitle")
            hl.addWidget(ht)
            hl.addStretch(1)
            hc = QLabel(f"{len(specs)} 项")
            hc.setObjectName("cfgGroupCount")
            hl.addWidget(hc)
            gv.addWidget(head)
            for spec in specs:
                row = self._make_row(spec)
                gv.addWidget(row)
                self._rows.append((spec, row))
            self.body_lay.addWidget(gw)
            self._groups.append((gw, specs))
        self.body_lay.addStretch(1)
        self.lbl_count.setText(f"共解析 {total} 项")
        self._loading = False
        self._dirty = False
        self._update_state()
        try:
            if self.ed_search.text().strip():
                self._filter_rows(self.ed_search.text())
        except Exception:
            pass
        if getattr(self, "mode", "visual") == "doc":
            self._apply_mode_visibility()
            self._load_doc_editor()

    def _repolish(self, w: QWidget) -> None:
        try:
            w.style().unpolish(w)
            w.style().polish(w)
        except Exception:
            pass

    def _update_state(self) -> None:
        mode = getattr(self, "mode", "visual")
        dirty = bool(getattr(self, "_doc_dirty", False)) if mode == "doc" else bool(self._dirty)
        has_doc = getattr(self, "doc", None) is not None
        self.lbl_state.setText("● 已修改" if dirty else "● 未修改")
        self.lbl_state.setProperty("dirty", "true" if dirty else "false")
        self._repolish(self.lbl_state)
        try:
            self.btn_save.setEnabled(dirty and has_doc)
            self.btn_save.setToolTip("保存改动，写盘前自动备份 .bak" if dirty else "没有改动 · 改一项后即可保存")
        except Exception:
            pass

    def _mark_dirty(self) -> None:
        if self._loading:
            return
        if not self._dirty:
            self._dirty = True
            self._update_state()

    def _on_bool_toggled(self, key: str, checked: bool) -> None:
        lbl = self._bool_labels.get(key)
        if lbl is not None:
            lbl.setText("开启" if checked else "关闭")
            lbl.setProperty("on", "true" if checked else "false")
            self._repolish(lbl)
        self._mark_dirty()

    # ---------- 行构建 ----------
    def _bind_filter(self, w: QWidget, key: str) -> None:
        """记录所属配置键并安装事件过滤器（滚轮需先激活该行，防止误触改值）。"""
        try:
            w._cfg_key = key
            w.installEventFilter(self)
        except Exception:
            pass

    def _make_widget(self, spec) -> QWidget:
        val = self.doc.value(spec.key)
        if spec.kind == "bool":
            w = ToggleSwitch(bool(val))
            self._bind_filter(w, spec.key)
            return w
        if spec.kind == "choice":
            w = QComboBox()
            w.setObjectName("cfgCtl")
            for value, label in spec.options:
                w.addItem(label, value)
            idx = w.findData(str(val))
            if idx >= 0:
                w.setCurrentIndex(idx)
            try:
                w.currentIndexChanged.connect(lambda _i: self._mark_dirty())
            except Exception:
                pass
            self._bind_filter(w, spec.key)
            self._style_combo_popup(w)
            return w
        w = QLineEdit(str(val if val is not None else ""))
        w.setObjectName("cfgCtl")
        try:
            w.textChanged.connect(lambda _t: self._mark_dirty())
        except Exception:
            pass
        self._bind_filter(w, spec.key)
        return w

    def _style_combo_popup(self, w) -> None:
        """下拉弹出列表强制深色（顶层弹出容器不走全局 QSS，会显示白底）。"""
        try:
            from PySide6.QtGui import QColor, QPalette
            view = w.view()
            pal = view.palette()
            pal.setColor(QPalette.ColorRole.Base, QColor(T.PANEL_ALT))
            pal.setColor(QPalette.ColorRole.AlternateBase, QColor(T.PANEL))
            pal.setColor(QPalette.ColorRole.Text, QColor(T.TEXT))
            pal.setColor(QPalette.ColorRole.Window, QColor(T.PANEL_ALT))
            pal.setColor(QPalette.ColorRole.WindowText, QColor(T.TEXT))
            pal.setColor(QPalette.ColorRole.Highlight, QColor(T.SEL))
            pal.setColor(QPalette.ColorRole.HighlightedText, QColor(T.ACCENT))
            view.setPalette(pal)
            sheet = (
                f"QAbstractItemView {{ background: {T.PANEL_ALT}; color: {T.TEXT};"
                f" border: 1px solid {T.BORDER_HI}; outline: 0; padding: 4px; }}"
                f"QAbstractItemView::item {{ background: {T.PANEL_ALT}; color: {T.TEXT};"
                f" padding: 6px 10px; min-height: 22px; }}"
                f"QAbstractItemView::item:selected, QAbstractItemView::item:hover"
                f" {{ background: {T.SEL}; color: {T.ACCENT}; }}"
            )
            view.setStyleSheet(sheet)
            cont = view.window()
            if cont is not None and cont is not w:
                cont.setStyleSheet(
                    f"background: {T.PANEL_ALT}; border: 1px solid {T.BORDER_HI};"
                )
        except Exception:
            pass

    # ---------- 行激活 / 滚轮防护 ----------
    def _repolish_row(self, key: str, active: bool) -> None:
        row = self._row_by_key.get(key)
        if row is None:
            return
        try:
            row.setProperty("active", "true" if active else "false")
            row.style().unpolish(row)
            row.style().polish(row)
        except Exception:
            pass

    def _activate_row(self, key: str) -> None:
        """点击选中一行：只有当前激活行的控件才接受滚轮改值。"""
        if key == self._active_key:
            return
        old = self._active_key
        self._active_key = key
        if old:
            self._repolish_row(old, False)
        self._repolish_row(key, True)

    def _clear_active_row(self) -> None:
        old = self._active_key
        self._active_key = None
        if old:
            self._repolish_row(old, False)

    def _scroll_by_wheel(self, event) -> None:
        """未激活行的滚轮：转成页面滚动，不改配置值。"""
        try:
            dy = int(event.angleDelta().y())
        except Exception:
            return
        if not dy:
            return
        try:
            bar = self.scroll.verticalScrollBar()
            step = 60 if dy < 0 else -60
            bar.setValue(bar.value() + step)
        except Exception:
            pass

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        try:
            from PySide6.QtCore import QEvent
            et = event.type()
        except Exception:
            return False
        key = getattr(obj, "_cfg_key", None)
        if key is None:
            # 搜索框按 Esc 清空
            try:
                from PySide6.QtCore import Qt as _Qt
                if obj is getattr(self, "ed_search", None) and et == QEvent.Type.KeyPress \
                        and event.key() == _Qt.Key.Key_Escape:
                    self.ed_search.clear()
                    return True
            except Exception:
                pass
            # 双击路径：直接打开 serverDZ.cfg 所在目录（替代原「打开目录」按钮）
            if obj is getattr(self, "lbl_path", None) and et == QEvent.Type.MouseButtonDblClick:
                self._reveal()
                return True
            # 点击滚动区空白处：取消当前行激活
            try:
                if et == QEvent.Type.MouseButtonPress and hasattr(self, "scroll") and obj is self.scroll.viewport():
                    self._clear_active_row()
            except Exception:
                pass
            return False
        if et == QEvent.Type.MouseButtonPress:
            self._activate_row(key)
        elif et == QEvent.Type.Wheel:
            if self._active_key != key:
                try:
                    event.ignore()
                except Exception:
                    pass
                self._scroll_by_wheel(event)
                return True
        return False

    def _make_row(self, spec) -> QFrame:
        row = QFrame()
        row.setObjectName("cfgRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row.setFixedHeight(40)
        h = QHBoxLayout(row)
        h.setContentsMargins(10, 4, 8, 4)
        h.setSpacing(8)

        lab = QLabel(spec.label)
        lab.setObjectName("cfgLabel")
        lab.setFixedWidth(self.COL_LABEL)
        tip = f"{spec.label}（{spec.key}）" + (f"\n{spec.hint}" if spec.hint else "")
        lab.setToolTip(tip)
        self._bind_filter(lab, spec.key)
        h.addWidget(lab)

        key = QLabel(spec.key)
        key.setObjectName("cfgKey")
        key.setFont(T.mono_font(9))
        key.setFixedWidth(self.COL_KEY)
        key.setToolTip(spec.key)
        self._bind_filter(key, spec.key)
        h.addWidget(key)

        box = QWidget()
        box.setMinimumWidth(self.COL_CTL_MIN)
        box.setMaximumWidth(self.COL_CTL_MAX)
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        w = self._make_widget(spec)
        w.setFixedHeight(30)
        if spec.hint:
            w.setToolTip(spec.hint)
        if spec.kind == "bool":
            on_lbl = QLabel("开启" if w.isChecked() else "关闭")
            on_lbl.setObjectName("cfgBoolText")
            on_lbl.setProperty("on", "true" if w.isChecked() else "false")
            self._bool_labels[spec.key] = on_lbl
            self._bind_filter(on_lbl, spec.key)
            try:
                w.toggled.connect(lambda c, k=spec.key: self._on_bool_toggled(k, c))
            except Exception:
                pass
            bl.addWidget(w)
            bl.addWidget(on_lbl)
            bl.addStretch(1)
        else:
            bl.addWidget(w, 1)
        h.addWidget(box, 1)

        unit = QLabel(spec.unit or "")
        unit.setObjectName("cfgUnit")
        unit.setFixedWidth(self.COL_UNIT)
        self._bind_filter(unit, spec.key)
        h.addWidget(unit)

        self._widgets[spec.key] = w
        self._row_by_key[spec.key] = row
        try:
            row.mousePressEvent = lambda _e, k=spec.key: self._activate_row(k)
        except Exception:
            pass
        if isinstance(w, ToggleSwitch):
            self._initial[spec.key] = bool(w.isChecked())
        elif isinstance(w, QComboBox):
            self._initial[spec.key] = w.currentData()
        else:
            self._initial[spec.key] = w.text().strip()
        return row

    def _filter_rows(self, text: str) -> None:
        q = str(text or "").strip().lower()
        shown = 0
        visible_by_spec: dict[str, bool] = {}
        for spec, row in self._rows:
            hit = (not q) or (q in spec.label.lower()) or (q in spec.key.lower()) or (
                bool(getattr(spec, "hint", "")) and q in spec.hint.lower())
            visible_by_spec[spec.key] = hit
            if hit:
                shown += 1
            try:
                row.setVisible(hit)
            except Exception:
                pass
        for gw, specs in self._groups:
            try:
                gw.setVisible(any(visible_by_spec.get(sp.key, True) for sp in specs))
            except Exception:
                pass
        total = len(self._rows)
        try:
            self.btn_search_clear.setVisible(bool(q))
        except Exception:
            pass
        if q:
            self.lbl_count.setText(f"共解析 {total} 项 · 匹配 {shown} 项")
            if shown == 0:
                self.lbl_count.setText(f"共解析 {total} 项 · 没有匹配「{text.strip()}」的项（按 Esc 清空）")
        else:
            self.lbl_count.setText(f"共解析 {total} 项")

    # ---------- 写回 ----------
    def save(self) -> None:
        if getattr(self, "mode", "visual") == "doc":
            self._save_doc()
            return
        if not hasattr(self, "ws") or self.doc is None:
            return
        path = self.ws.cfg_path
        changed = 0
        for spec in FIELDS:
            w = self._widgets.get(spec.key)
            if not w:
                continue
            init = self._initial.get(spec.key)
            if isinstance(w, ToggleSwitch):
                v = bool(w.isChecked())
                if v == bool(init):
                    continue
            elif isinstance(w, QComboBox):
                v = w.currentData()
                if str(v) == str(init):
                    continue
            else:
                txt = w.text().strip()
                if txt == init:
                    continue
                v = txt
                if spec.kind in ("int", "float"):
                    try:
                        v = int(v) if spec.kind == "int" else float(v)
                    except (TypeError, ValueError):
                        self.log(f"{spec.label} 不是数字，已跳过", "warn")
                        continue
            if self.doc.set_value(spec.key, v):
                changed += 1
        # 未收录的键：文本框直接改原值
        for key in self.doc.keys():
            if key in {sp.key for sp in FIELDS}:
                continue
            w = self._widgets.get(key)
            if isinstance(w, QLineEdit):
                txt = w.text().strip()
                if txt == self._initial.get(key):
                    continue
                if self.doc.set_value(key, txt):
                    changed += 1
        if not changed:
            self.log("CFG 无改动", "dim")
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
            path.write_bytes(self.doc.text().encode("utf-8"))  # 保持原换行符，防 CRLF 被再翻译
            self._dirty = False
            for key, w in self._widgets.items():
                if isinstance(w, ToggleSwitch):
                    self._initial[key] = bool(w.isChecked())
                elif isinstance(w, QComboBox):
                    self._initial[key] = w.currentData()
                else:
                    self._initial[key] = w.text().strip()
            self._update_state()
            self.log(f"已保存 CFG（{changed} 项，备份 .bak）", "ok")
        except OSError as exc:
            self.log(f"保存失败：{exc}", "error")

    def backup(self) -> None:
        path = self.ws.cfg_path
        if not path.is_file():
            return
        dst = path.with_name(path.name + ".backup")
        try:
            shutil.copy2(path, dst)
            self.log(f"已备份：{dst.name}", "ok")
        except OSError as exc:
            self.log(f"备份失败：{exc}", "error")

    def _copy_from_server(self) -> None:
        src = self.ws.server_root / "serverDZ.cfg"
        if not src.is_file():
            self.log("服务器 CFG 不存在", "error")
            return
        self.ws.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, self.ws.cfg_path)
        self.log(f"已复制服务器 CFG 到工作区", "ok")
        self.reload()

    def _reveal(self) -> None:
        _open_dir(self.ws.cfg_path.parent)


# ---------------------------------------------------------------- 日志中心
def _log_tab_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("logTab")
    b.setCheckable(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class LogsPage(QWidget):
    """日志管理：客户端缓存 / 服务端日志 / 客户端日志 三个互不重叠的清理页。

    全部内置实现（清理算法在 app/log_tools.py），不调用外部 exe / bat；
    每页都有「仅预演」先核对清单，实际删除前再次确认。
    """

    KINDS = ("cache", "server", "client")
    TAB_LABELS = {"cache": "客户端缓存", "server": "服务端日志", "client": "客户端日志"}
    TITLES = {"cache": "清理客户端缓存", "server": "清理服务端日志", "client": "清理客户端日志"}

    def __init__(self, log) -> None:
        super().__init__()
        self.log = log
        self.ws: core.Workspace | None = None
        self._running: dict[str, bool] = {k: False for k in self.KINDS}
        self._build()

    def _scope_text(self, kind: str) -> str:
        if kind == "cache":
            d = log_tools.local_dayz_dir()
            return f"范围：{d} · *.mdmp / *.tmp / KillFeedClient.json / DataCache + cache（保留目录）"
        if kind == "server":
            d = self.ws.profiles_dir if self.ws is not None else Path("A_Profiles")
            return f"范围：A_Profiles（{d}）· *.log / *.RPT / *.ADM / *.mdmp（含子目录）"
        d = log_tools.local_dayz_dir()
        return f"范围：{d} · *.log / *.RPT（含 WebApiLog，跳过 DataCache / cache）"

    @staticmethod
    def _scope_tooltip(kind: str) -> str:
        if kind == "cache":
            return ("清理崩溃转储 (*.mdmp)、临时文件 (*.tmp)、击杀缓存 (KillFeedClient.json)，\n"
                    "以及 DataCache / cache 缓存目录内的文件（保留目录本身）。\n"
                    "不碰 Addons / dta / steam_settings 等核心目录。")
        if kind == "server":
            return ("清理服务器模组存档目录 A_Profiles 下的服务端日志\n"
                    "（*.log / *.RPT / *.ADM / *.mdmp，含子目录）。\n"
                    "不碰客户端目录、地图与模组；服务器运行中正在写入的文件会自动跳过。")
        return ("清理 DayZ 客户端目录下的客户端日志（*.log / *.RPT，含 WebApiLog 等子目录）。\n"
                "跳过 DataCache / cache 缓存目录；不碰模组配置与服务器日志。")

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.tab_buttons: dict[str, QPushButton] = {}
        for kind in self.KINDS:
            b = _log_tab_button(self.TAB_LABELS[kind])
            b.clicked.connect(lambda _checked=False, k=kind: self._switch(k))
            head.addWidget(b)
            self.tab_buttons[kind] = b
        head.addStretch(1)
        hint = QLabel("三类互不重叠 · 建议先预演")
        hint.setObjectName("logHint")
        hint.setToolTip("三类清理范围互不重叠；先勾选「仅预演」核对清单再执行")
        head.addWidget(hint)
        root.addLayout(head)

        self.stack = QStackedWidget()
        self.views: dict[str, dict] = {}
        for kind in self.KINDS:
            page = QFrame()
            page.setObjectName("logPanel")
            page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            lay = QVBoxLayout(page)
            lay.setContentsMargins(16, 14, 16, 14)
            lay.setSpacing(8)

            trow = QHBoxLayout()
            trow.setSpacing(8)
            trow.addWidget(IconBadge("trash", 20))
            title = QLabel(self.TITLES[kind])
            title.setObjectName("logTitle")
            trow.addWidget(title, 1)
            lay.addLayout(trow)

            scope = QLabel(self._scope_text(kind))
            scope.setObjectName("logScope")
            scope.setWordWrap(True)
            scope.setToolTip(self._scope_tooltip(kind))
            lay.addWidget(scope)

            row = QHBoxLayout()
            row.setSpacing(10)
            btn = _btn("开始清理", "primary")
            btn.setMinimumWidth(130)
            _btn_icon(btn, "trash", T.INK)
            btn.clicked.connect(lambda _checked=False, k=kind: self._start(k))
            row.addWidget(btn)
            dry = QCheckBox("仅预演")
            dry.setToolTip("只列清单，不删除任何文件")
            dry.setCursor(Qt.CursorShape.PointingHandCursor)
            dry.toggled.connect(lambda checked, k=kind: self._sync_caption(k))
            row.addWidget(dry)
            row.addStretch(1)
            open_btn = _btn("打开目录", "ghost")
            open_btn.clicked.connect(lambda _checked=False, k=kind: self._open_root(k))
            row.addWidget(open_btn)
            lay.addLayout(row)

            panel = Panel("操作记录", "", icon="info")
            out = LogView()
            out.setPlaceholderText("// 等待操作…可先勾选「仅预演」")
            panel.body.addWidget(out, 1)
            lay.addWidget(panel, 1)

            self.stack.addWidget(page)
            self.views[kind] = {
                "title": title, "scope": scope, "btn": btn, "dry": dry,
                "open": open_btn, "out": out,
            }
        root.addWidget(self.stack, 1)
        self._switch("cache")

    def _sync_caption(self, kind: str) -> None:
        """「仅预演」勾选后，主按钮文案随之变为「仅预演清理」，避免误以为会删除。"""
        v = self.views.get(kind)
        if not v:
            return
        try:
            dry = bool(v["dry"].isChecked())
            v["btn"].setText("仅预演清理" if dry else "开始清理")
            v["btn"].setToolTip("只列出将删除的文件清单，不做任何删除" if dry else "核对清单后再执行；删除前会再确认一次")
        except Exception:
            pass

    def _switch(self, kind: str) -> None:
        for k, b in self.tab_buttons.items():
            b.setChecked(k == kind)
        self.stack.setCurrentIndex(self.KINDS.index(kind))

    def bind(self, ws: core.Workspace) -> None:
        self.ws = ws
        for kind in self.KINDS:
            self.views[kind]["scope"].setText(self._scope_text(kind))

    def _root_for(self, kind: str) -> Path:
        if kind == "server":
            return self.ws.profiles_dir if self.ws is not None else Path()
        return log_tools.local_dayz_dir()

    def _open_root(self, kind: str) -> None:
        target = self._root_for(kind)
        if target.is_dir():
            _open_dir(target)
        else:
            self.views[kind]["out"].log(f"目录不存在：{target}", "warn")

    def _start(self, kind: str) -> None:
        if self._running[kind]:
            return
        v = self.views[kind]
        dry = bool(v["dry"].isChecked())
        title = self.TITLES[kind] + ("（预演）" if dry else "")
        if not dry:
            if QMessageBox.question(
                self,
                "确认" + self.TITLES[kind],
                f"将永久删除{self.TAB_LABELS[kind]}范围内的文件（不进回收站）。\n"
                "建议先勾选「仅预演」核对清单；删除前请先关闭服务器 / 游戏。\n\n是否继续？",
            ) != QMessageBox.StandardButton.Yes:
                return
        self._running[kind] = True
        v["btn"].setEnabled(False)
        v["dry"].setEnabled(False)
        v["open"].setEnabled(False)
        v["btn"].setText("正在处理…")
        out: LogView = v["out"]
        out.log(f"── {title} ──", "sys")
        msgs: list[tuple[str, str]] = []
        client_dir = log_tools.local_dayz_dir()
        profiles_dir = self.ws.profiles_dir if self.ws is not None else Path()

        def report(level: str, text: str) -> None:
            msgs.append((level, text))

        def work(progress=None):  # noqa: ANN001
            return log_tools.clean(kind, client_dir, profiles_dir, dry, report)

        task = Task(work, self)
        task.done.connect(lambda res, k=kind, mm=msgs, d=dry: self._done(k, mm, res, d))
        task.error.connect(lambda m, k=kind, mm=msgs: self._failed(k, mm, m))
        task.start()

    def _release(self, kind: str) -> None:
        self._running[kind] = False
        v = self.views[kind]
        v["btn"].setEnabled(True)
        v["dry"].setEnabled(True)
        v["open"].setEnabled(True)
        self._sync_caption(kind)

    def _done(self, kind: str, msgs: list[tuple[str, str]], res, dry: bool) -> None:  # noqa: ANN001
        self._release(kind)
        out: LogView = self.views[kind]["out"]
        for level, text in msgs:
            out.log(text, level)
        if isinstance(res, tuple) and len(res) == 4:
            matched, matched_bytes, deleted, freed = res
            if dry:
                summary = (f"预演结束：匹配 {matched} 个文件，合计 {human_size(matched_bytes)}（未删除）"
                           if matched else "没有需要清理的文件")
            elif matched == 0:
                summary = "没有需要清理的文件"
            else:
                summary = f"清理完成：删除 {deleted} 个文件，释放 {human_size(freed)}"
            self.log(f"{self.TITLES[kind]}：{summary}", "ok" if matched else "dim")

    def _failed(self, kind: str, msgs: list[tuple[str, str]], message: str) -> None:
        self._release(kind)
        out: LogView = self.views[kind]["out"]
        for level, text in msgs:
            out.log(text, level)
        out.log(f"执行失败：{message}", "error")
        self.log(f"{self.TITLES[kind]}失败：{message}", "error")


# ---------------------------------------------------------------- 更换地图
class MapsPage(QWidget):
    """更换地图：左栏地图列表；右侧绑定信息（预设 / 模组配置 / CFG / 改动统计）。

    核心文件 · 载具事件与改动文件登记的详情只在「当前绑定的文件夹」页显示。

    * 绑定信息 = 地图预设：点「保存并立即生效」→ 把所用的 CFG 的 template 改成该地图，
      套用绑定的模组预设、模组配置文件夹与 CFG 路径，立即生效并长期保存到 maps_v2.json；
    * 地图配置存档点（地图为大）：每张地图可绑定多个预设，各自一份地图配置档；
      本页只展示绑定/初始档/改动统计概况。
    """

    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.win = win
        self._loading_binding = False
        self._filling_bound = False
        self._pending_preset = ""
        self._loaded_sig: tuple | None = None
        self._last_map = ""
        self._build()

    @staticmethod
    def _field_label(text: str) -> QLabel:
        # 固定窄列（最长「CFG 文件」46px）+ 左对齐，标签与输入框之间留白恒定 10px
        lb = QLabel(text)
        lb.setObjectName("chipKey")
        lb.setFixedWidth(56)
        return lb

    def _build(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- 左栏：地图列表 ----
        left = QVBoxLayout(); left.setSpacing(8)
        p_maps = Panel("地图", "点一行查看绑定", icon="map")
        self.list_maps = QListWidget(); self.list_maps.setObjectName("presetList")
        self.list_maps.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list_maps.itemClicked.connect(self._on_map_clicked)
        self.list_maps.currentItemChanged.connect(
            lambda cur, _prev: self._on_map_current_changed(cur))
        p_maps.body.addWidget(self.list_maps, 1)
        self.lbl_maps_hint = QLabel("")
        self.lbl_maps_hint.setObjectName("hintText")
        self.lbl_maps_hint.setWordWrap(True)
        p_maps.body.addWidget(self.lbl_maps_hint)
        left.addWidget(p_maps, 1)
        root.addLayout(left, 1)   # 地图栏加宽：与右侧绑定/链接区 1:1

        # ---- 右侧：绑定信息（整列加高，展示绑定预设 / 核心文件 / 载具事件 / 存档点） ----
        right = QVBoxLayout(); right.setSpacing(8)

        p_bind = Panel("绑定信息", "", icon="sliders")
        # 标题行右侧「详细信息」：跳到「当前绑定的文件夹」页，看选中预设登记 / 改动的文件
        self.btn_detail = _btn("详细信息")
        self.btn_detail.setObjectName("btnMini")
        self.btn_detail.setFixedHeight(24)
        self.btn_detail.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_detail.setToolTip(
            "查看当前选中预设的详情：\n"
            "跳到「当前绑定的文件夹」页——地图核心文件 · 载具事件、\n"
            "当前预设所有改动文件的登记（地图配置 / 模组配置，用于备份还原）")
        self.btn_detail.clicked.connect(self._show_bind_detail)
        p_bind.head_lay.addWidget(self.btn_detail)
        self.lbl_current = QLabel("当前生效地图：—")
        self.lbl_current.setObjectName("chipKey")
        self.lbl_current.setWordWrap(True)   # 别让长路径把左栏地图列表挤窄
        p_bind.body.addWidget(self.lbl_current)

        # ---- 模组预设（表：每行一个预设，● 当前档 / ○ 已绑定 / ○ 未绑定） ----
        lbl_pt = QLabel("模组预设（● 当前档 · ○ 已绑定 · ○ 未绑定）")
        lbl_pt.setObjectName("chipKey")
        lbl_pt.setWordWrap(True)
        p_bind.body.addWidget(lbl_pt)
        self.list_bound = QListWidget()
        self.list_bound.setObjectName("presetList")
        self.list_bound.setMinimumHeight(210)
        self.list_bound.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.list_bound.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_bound.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_bound.setToolTip(
            "这张地图可用的模组预设：\n"
            "● 当前档：这张地图当前正在用的预设档位\n"
            "○ 已绑定：已在这张地图上建有存档点的预设（双击切换为当前档）\n"
            "○ 未绑定：还没绑定到这张地图的预设（右键 → 绑定到该地图）\n"
            "Shift 连选 / Ctrl 多选后右键 = 批量绑定 / 批量删除档位；选中后按 Delete = 删除已绑定档位")
        self.list_bound.itemSelectionChanged.connect(self._on_preset_row_selected)
        self.list_bound.itemDoubleClicked.connect(self._on_bound_dblclicked)
        self.list_bound.customContextMenuRequested.connect(self._on_bound_context_menu)
        # Delete 键批量删除已绑定档位
        self.list_bound.installEventFilter(self)
        p_bind.body.addWidget(self.list_bound, 1)

        # ---- 存档点 / 绑定预设概况 ----
        self.lbl_bound = QLabel("绑定预设：—")
        self.lbl_bound.setObjectName("chipKey")
        self.lbl_bound.setWordWrap(True)
        p_bind.body.addWidget(self.lbl_bound)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        # 模组配置
        grid.addWidget(self._field_label("模组配置"), 0, 0)
        self.ed_profiles = QLineEdit()
        self.ed_profiles.setFixedHeight(32)
        self.ed_profiles.setToolTip("默认跟随工作区 A_Profiles；可改填其它文件夹或点「选择…」换绑")
        grid.addWidget(self.ed_profiles, 0, 1)
        b_prof = _btn("选择…")
        b_prof.setFixedHeight(32)
        b_prof.setFixedWidth(64)
        b_prof.clicked.connect(self._browse_profiles)
        grid.addWidget(b_prof, 0, 2)
        # CFG 文件
        grid.addWidget(self._field_label("CFG 文件"), 1, 0)
        self.ed_cfg = QLineEdit()
        self.ed_cfg.setFixedHeight(32)
        self.ed_cfg.setToolTip("默认跟随工作区当前 serverDZ.cfg；可另选其它 .cfg 文件换绑")
        grid.addWidget(self.ed_cfg, 1, 1)
        b_cfg = _btn("选择…")
        b_cfg.setFixedHeight(32)
        b_cfg.setFixedWidth(64)
        b_cfg.clicked.connect(self._browse_cfg)
        grid.addWidget(b_cfg, 1, 2)
        grid.setColumnStretch(1, 1)
        p_bind.body.addLayout(grid)
        self.ed_profiles.textChanged.connect(lambda _t: self._on_binding_edited())
        self.ed_cfg.textChanged.connect(lambda _t: self._on_binding_edited())

        # 说明：核心文件 / 载具事件与改动文件登记的详情只在「当前绑定的文件夹」页显示，
        # 本页不再重复放卡片，空间留给上面的「模组预设」表。

        # ---- 当前档改动统计（相对初始档） ----
        self.lbl_snap = QLabel("")
        self.lbl_snap.setObjectName("hintText")
        self.lbl_snap.setWordWrap(True)
        p_bind.body.addWidget(self.lbl_snap)

        # ---- 保存并立即生效：固定放在「绑定信息」框右下角 ----
        save_row = QHBoxLayout(); save_row.setSpacing(8)
        self.lbl_map_state = QLabel("● 未选择地图")
        self.lbl_map_state.setObjectName("mapState")
        save_row.addWidget(self.lbl_map_state)
        save_row.addStretch(1)
        self.btn_save_map = _btn("保存并立即生效", "primary")
        self.btn_save_map.setFixedHeight(34)
        self.btn_save_map.setToolTip(
            "保存这张地图的绑定，并立刻把 CFG 切到该地图、套用绑定的预设/配置文件夹/CFG"
        )
        self.btn_save_map.clicked.connect(self._save_apply)
        save_row.addWidget(self.btn_save_map)
        p_bind.body.addLayout(save_row)

        right.addWidget(p_bind, 1)

        root.addLayout(right, 1)

    # ---------- 列表 / 绑定回填 ----------
    def reload(self) -> None:
        self.refresh_list(keep=self._selected_map() or self._last_map)

    def refresh_list(self, keep: str = "") -> None:
        win = self.win
        maps = core.list_maps(win.ws)
        cur = core.map_template(win.ws)
        preferred = keep or self._last_map or cur
        self.list_maps.blockSignals(True)
        self.list_maps.clear()
        sel_item = None
        for m in maps:
            b = win.map_store.get(m)
            marks: list[str] = []
            store = getattr(win, "snap_store", None)
            bound = store.bound_presets(m) if store is not None else []
            if bound:
                marks.append("预设 " + "、".join(bound))
            elif b.preset:
                marks.append(f"预设 {b.preset}")
            if b.profiles:
                marks.append("配置文件夹")
            if b.cfg:
                marks.append("CFG")
            suffix = "  ·  已绑定" if marks else ""
            it = QListWidgetItem(f"{'●' if m == cur else '○'}  {m}{suffix}")
            it.setData(Qt.ItemDataRole.UserRole, m)
            tip = f"地图任务：{m}\n状态：{'当前 CFG 生效中' if m == cur else '未生效'}"
            if marks:
                tip += "\n绑定：" + "；".join(marks)
            it.setToolTip(tip)
            if m == cur:
                it.setForeground(T_qcolor(T.OK))
            self.list_maps.addItem(it)
            if m == preferred:
                sel_item = it
        if sel_item is None and self.list_maps.count():
            sel_item = self.list_maps.item(0)
        if sel_item is not None:
            self.list_maps.setCurrentItem(sel_item)
        self.list_maps.blockSignals(False)

        ws = win.ws
        self.lbl_current.setText(
            f"当前 {cur or '—'} · {ws.profiles_dir.name} · {ws.cfg_path.name}"
        )
        self.lbl_current.setToolTip(
            f"当前生效地图：{cur or '—'}\n"
            f"模组配置文件夹：{ws.profiles_dir}\nCFG 文件：{ws.cfg_path}"
        )
        self.lbl_maps_hint.setText(
            f"共 {len(maps)} 张可用地图（工作区 mpmissions + 服务器 mpmissions）"
        )
        if not maps:
            self.list_maps.blockSignals(True)
            self.list_maps.addItem(_muted_item("未发现地图：检查工作区或服务器的 mpmissions 目录"))
            self.list_maps.blockSignals(False)
            self.lbl_maps_hint.setText("没有可用地图 · 把地图文件夹放进工作区 mpmissions 后点右上角刷新")
            self._load_binding("")
        else:
            chosen = ""
            if sel_item is not None:
                chosen = str(sel_item.data(Qt.ItemDataRole.UserRole) or "")
            self._load_binding(chosen)
        self._sync_save_state()

    def refresh_snapshot_info(self) -> None:
        """刷新右侧「绑定预设 / 改动统计」概况（核心文件与改动登记详情在「当前绑定的文件夹」页）。"""
        try:
            self._update_snapshot_info(self._selected_map() or self._last_map)
        except Exception:  # noqa: BLE001
            pass

    def _update_snapshot_info(self, map_name: str) -> None:
        win = self.win
        store = getattr(win, "snap_store", None)
        ws = win.ws
        if not map_name:
            self.lbl_bound.setText("绑定预设：—")
            self.lbl_bound.setToolTip("")
            self.lbl_snap.setText("")
            self._fill_bound_list("", None, [], "")
            return
        mission = core.mission_dir_for(ws, map_name)
        if store is None:
            self.lbl_bound.setText("绑定预设：—")
            self.lbl_snap.setText("存档点不可用（snap_store 未初始化）")
            self._fill_bound_list("", None, [], "")
            return
        bound = store.bound_presets(map_name)
        active = store.active_preset(map_name)
        has_init = store.has_initial(map_name)
        if bound:
            parts = [f"{p}{'（当前档）' if p == active else ''}" for p in bound]
            txt = "绑定预设：" + " · ".join(parts)
        else:
            txt = "绑定预设：未绑定（修改配置时会自动登记原版备份并绑定预设）"
        if has_init:
            try:
                n0 = len(store.meta(map_name, snapshots.INITIAL_KEY).get("files") or [])
            except Exception:  # noqa: BLE001
                n0 = 0
            txt += f" ｜ 原版备份 {n0} 个文件"
        self.lbl_bound.setText(txt)
        tips = [f"地图：{map_name}", f"任务目录：{mission or '（不存在）'}"]
        if mission is not None:
            tips.append(f"备份目录：{Path(mission) / snapshots.BACKUP_DIR_NAME}")
        if has_init:
            tips.append(f"原版备份时间：{store.meta(map_name, snapshots.INITIAL_KEY).get('saved_at', '—')}")
        for p in bound:
            meta = store.meta(map_name, p)
            mark = "（当前绑定预设）" if p == active else ""
            tips.append(f"预设备份「{p}」{mark}：{len(meta.get('files') or [])} 个改动文件，"
                        f"更新时间 {meta.get('saved_at') or '—'}")
        self.lbl_bound.setToolTip("\n".join(tips))
        if active and has_init:
            d = store.diff_map(map_name, mission)
            detail = snapshots.diff_text(d).replace("\n", "；")
            applied = store.applied_preset(map_name)
            disk = f"磁盘配置对应预设「{applied}」" if applied else "磁盘配置尚未切到任何预设备份"
            self.lbl_snap.setText(
                f"当前绑定预设「{active}」：{disk}；磁盘配置相对原版已修改 {d.get('count', 0)} 个文件：{detail}")
            self.lbl_snap.setToolTip(snapshots.diff_text(d))
        elif bound:
            self.lbl_snap.setText("该地图已绑定预设，但当前没有绑定激活的预设。")
            self.lbl_snap.setToolTip("")
        else:
            self.lbl_snap.setText("绑定预设后这里会显示备份（原版 / 各预设备份）与改动统计；点配置页「切换至当前预设」可手动切换配置。")
            self.lbl_snap.setToolTip("")
        self._fill_bound_list(map_name, store, bound, active)

    def _fill_bound_list(self, map_name: str, store, bound: list[str], active: str) -> None:
        """填充「模组预设」表：列出所有预设（● 当前档 / ○ 已绑定 / ○ 未绑定），选中项保持/回填。"""
        want = self._pending_preset or ""
        if not want:
            it0 = self.list_bound.currentItem()
            if it0 is not None:
                want = str(it0.data(Qt.ItemDataRole.UserRole) or "")
        self._filling_bound = True
        try:
            self.list_bound.clear()
            names = list(self.win.store.names())
            for p in bound:
                if p not in names:
                    names.append(p)
            if not names:
                self.list_bound.addItem(_muted_item("（还没有预设：先到「模组管理」双击预设栏空白处添加）"))
            else:
                for p in names:
                    meta = store.meta(map_name, p) if (store is not None and map_name) else {}
                    n = len(meta.get("files") or [])
                    saved = str(meta.get("saved_at") or "")
                    if p == active:
                        text = f"● {p}（当前档） · {n} 个文件" + (f" · {saved[5:16]}" if saved else "")
                        tip = (f"预设「{p}」是地图「{map_name}」的当前档：{n} 个文件\n"
                               f"绑定/更新时间：{saved or '—'}")
                        color = T.OK
                    elif p in bound:
                        text = f"○ {p} · 已绑定 · {n} 个文件" + (f" · {saved[5:16]}" if saved else "")
                        tip = (f"预设「{p}」已绑定到地图「{map_name}」：{n} 个文件\n"
                               f"绑定/更新时间：{saved or '—'}\n双击切换为当前档")
                        color = ""
                    else:
                        text = f"○ {p} · 未绑定"
                        tip = (f"预设「{p}」尚未绑定到地图「{map_name}」\n"
                               "右键 → 绑定到该地图：从初始档开始建档并切为当前档")
                        color = T.MUTED
                    it = QListWidgetItem(text)
                    it.setData(Qt.ItemDataRole.UserRole, p)
                    it.setToolTip(tip)
                    if color:
                        it.setForeground(T_qcolor(color))
                    self.list_bound.addItem(it)
                    if p == want:
                        self.list_bound.setCurrentItem(it)
        finally:
            self._filling_bound = False
            self._pending_preset = ""
        self._sync_bound_actions()

    def _preset_choice(self) -> str:
        """「模组预设」表里当前选中的预设名（空=没选）。"""
        it = self.list_bound.currentItem()
        if it is None:
            return ""
        return str(it.data(Qt.ItemDataRole.UserRole) or "")

    def _on_preset_row_selected(self) -> None:
        if self._filling_bound:
            return
        self._on_binding_edited()

    def _selected_bound_presets(self) -> list[str]:
        """「模组预设」表当前选中的所有预设名（按列表顺序；占位行忽略）。"""
        picked = set()
        for it in self.list_bound.selectedItems():
            nm = it.data(Qt.ItemDataRole.UserRole)
            if nm:
                picked.add(str(nm))
        order: list[str] = []
        for i in range(self.list_bound.count()):
            nm = self.list_bound.item(i).data(Qt.ItemDataRole.UserRole)
            if nm and str(nm) in picked and str(nm) not in order:
                order.append(str(nm))
        return order

    def _sync_bound_actions(self) -> None:
        """刷新「模组预设」表当前可执行动作的状态（按钮已移除：操作走右键菜单 / 双击 / Delete）。"""
        if self._filling_bound:
            return
        try:
            map_name = self._selected_map()
            sel = self._preset_choice()
            store = getattr(self.win, "snap_store", None)
            bound = store.bound_presets(map_name) if (store is not None and map_name) else []
            active = store.active_preset(map_name) if (store is not None and map_name) else ""
            is_bound = sel in bound
            self._bound_state = {
                "map": map_name, "preset": sel, "bound": is_bound, "active": active,
                "can_bind": bool(map_name and sel and sel != active),
                "can_unbind": bool(map_name and sel and is_bound),
            }
        except Exception:  # noqa: BLE001
            pass

    def _on_bound_context_menu(self, pos) -> None:
        """「模组预设」表右键：点上 = 绑定 / 设为当前档 / 删除档位（多选可批量）；空白处无操作。"""
        from PySide6.QtWidgets import QMenu
        item = self.list_bound.itemAt(pos)
        if item is None or not item.data(Qt.ItemDataRole.UserRole):
            return
        # 右键点在未选中的行上：只选中这一行；点在已选区域内保留 Shift/Ctrl 多选
        if not item.isSelected():
            self.list_bound.clearSelection()
            item.setSelected(True)
            self.list_bound.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
        presets = self._selected_bound_presets()
        if not presets:
            return
        win = self.win
        map_name = self._selected_map()
        store = getattr(win, "snap_store", None)
        bound = store.bound_presets(map_name) if (store is not None and map_name) else []
        active = store.active_preset(map_name) if (store is not None and map_name) else ""
        n = len(presets)
        menu = QMenu(self)
        acts: dict = {}

        def add(key: str, text: str, tip: str = "", enabled: bool = True):
            a = menu.addAction(text)
            a.setEnabled(enabled)
            if tip:
                a.setToolTip(tip)
            acts[a] = key
            return a

        if not map_name:
            add("none", "请先在左侧「地图」列表选一张地图", enabled=False)
        elif n == 1:
            p = presets[0]
            if p == active:
                add("cur", f"「{p}」已是当前档", enabled=False)
            elif p in bound:
                add("setcur", f"设为当前档（{p}）",
                    "只登记当前绑定预设，不自动替换磁盘配置；切换配置请点配置页「切换至当前预设」")
            else:
                add("bind", f"绑定预设「{p}」到该地图…",
                    "记录原版备份并建立该预设的存档点，绑为当前档；不自动替换磁盘配置")
            if p in bound:
                add("unbind", f"删除档位「{p}」（解除绑定并删存档点）…",
                    "若是当前档会先还原初始档；不会删除预设本身，也不会动模组文件")
            menu.addSeparator()
            add("detail", "查看改动的文件（详细信息）…")
        else:
            unbound = [p for p in presets if p not in bound]
            bound_sel = [p for p in presets if p in bound]
            if unbound:
                add("bind_many", f"绑定所选 {len(unbound)} 个预设到该地图…",
                    "逐个建立存档点；最后一个成为当前档")
            if bound_sel:
                tip = "逐个解除绑定并删除对应存档点（含当前档时先还原初始档）；不动预设与模组文件"
                add("unbind_many", f"删除所选 {len(bound_sel)} 个已绑定档位…", tip)
            menu.addSeparator()
            add("detail", "查看当前预设改动的文件（详细信息）…")
        chosen = menu.exec(self.list_bound.viewport().mapToGlobal(pos))
        key = acts.get(chosen)
        if key in ("bind", "setcur", "bind_many"):
            if key == "bind_many":
                self._bind_presets_to_map(presets, confirm=True)
            else:
                self._bind_selected_preset()
        elif key in ("unbind", "unbind_many"):
            if key == "unbind_many":
                self._unbind_presets(presets, confirm=True)
            else:
                self._unbind_selected_preset()
        elif key == "detail":
            self._show_bind_detail()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """「模组预设」表：Delete 键 = 删除所选已绑定档位（带确认）。"""
        from PySide6.QtCore import QEvent
        if obj is getattr(self, "list_bound", None) and event.type() == QEvent.Type.KeyPress:
            try:
                if event.key() == Qt.Key.Key_Delete:
                    picked = self._selected_bound_presets()
                    if picked:
                        self._unbind_presets(picked, confirm=True)
                        return True
            except Exception:  # noqa: BLE001
                pass
        return super().eventFilter(obj, event)

    def _on_bound_dblclicked(self, item) -> None:
        if item is None:
            return
        preset = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not preset:
            return
        map_name = self._selected_map()
        if not map_name:
            return
        store = getattr(self.win, "snap_store", None)
        if store is not None:
            if store.active_preset(map_name) == preset:
                self.win.log(f"预设「{preset}」已经是地图「{map_name}」的当前档", "dim")
                return
            if not store.has_preset(map_name, preset):
                self.win.log(f"预设「{preset}」还没绑定到地图「{map_name}」：先右键该预设 → 「绑定到该地图」", "warn")
                return
        self._apply_preset_binding(map_name, preset, confirm=False)

    def _show_bind_detail(self) -> None:
        """「详细信息」：跳到「当前绑定的文件夹」页，展示选中的预设登记了哪些改动文件。"""
        map_name = self._selected_map()
        preset = self._preset_choice()
        store = getattr(self.win, "snap_store", None)
        if not preset and store is not None and map_name:
            try:
                preset = store.active_preset(map_name)
            except Exception:  # noqa: BLE001
                preset = ""
        if not preset:
            self.win.log("请先在「模组预设」表里点选一个预设，再看详细信息", "warn")
            return
        try:
            self.win.page_dirs.set_focus_preset(preset, map_name=map_name or "")
        except Exception:  # noqa: BLE001
            pass
        self.win._select_func("dirs")

    def _bind_selected_preset(self) -> None:
        """绑定当前选中（第一项）的预设到该地图（右键「绑定预设」/ 双击未绑定时不直接走这里）。"""
        map_name = self._selected_map()
        if not map_name:
            self.win.log("请先在左侧「地图」列表选择一张地图", "warn")
            return
        preset = self._preset_choice()
        if not preset:
            self.win.log("请先在上面的「模组预设」表里点选要绑定的预设", "warn")
            return
        self._bind_presets_to_map([preset], confirm=True)

    def _bind_presets_to_map(self, presets: list[str], confirm: bool = True) -> None:
        """把一个或多个预设绑定到当前地图（多个时一次确认，逐个建档；最后一个成为当前档）。"""
        map_name = self._selected_map()
        if not map_name:
            self.win.log("请先在左侧「地图」列表选择一张地图", "warn")
            return
        want = [p for p in dict.fromkeys(str(x) for x in presets if x)]
        if not want:
            return
        if len(want) == 1:
            self._apply_preset_binding(map_name, want[0], confirm=confirm)
            return
        store = getattr(self.win, "snap_store", None)
        if store is None:
            return
        if confirm:
            already = [p for p in want if store.has_preset(map_name, p)]
            fresh = [p for p in want if p not in already]
            lines = "、".join(f"「{p}」" for p in want[:6]) + ("…" if len(want) > 6 else "")
            body = (f"把所选 {len(want)} 个预设绑定到地图「{map_name}」？\n\n{lines}\n\n"
                    f"· 未绑定 {len(fresh)} 个：记录原版备份并逐个建立存档点；\n"
                    f"· 已绑定 {len(already)} 个：保持绑定并依次设为当前档；\n"
                    f"· 最后一个预设会成为这张地图的当前档；不会自动替换磁盘配置。")
            if QMessageBox.question(
                    self, "批量绑定预设", body,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        for p in want:
            self._apply_preset_binding(map_name, p, confirm=False)

    def _bound_exp_dir(self):
        """当前绑定信息对应的模组配置目录（ExpansionMod）。"""
        try:
            prof = self.ed_profiles.text().strip()
            if prof:
                from . import exp_world
                p = exp_world.profile_exp_dir(Path(prof))
                if p is not None and p.is_dir():
                    return p
        except Exception:  # noqa: BLE001
            pass
        try:
            return self.win._snap_paths()[2]
        except Exception:  # noqa: BLE001
            return None

    def _apply_preset_binding(self, map_name: str, preset: str, *, confirm: bool = True) -> bool:
        """把预设强绑定到地图并切为当前档（存档点 activate；已绑定则直接切换）。"""
        win = self.win
        store = getattr(win, "snap_store", None)
        if store is None:
            return False
        if not getattr(win, "ws", None) or not win.ws.valid:
            win.log("服务器目录未就绪", "warn")
            return False
        mission = core.mission_dir_for(win.ws, map_name)
        if mission is None:
            win.log(f"地图「{map_name}」的任务目录不存在，无法建立存档点", "warn")
            return False
        if core.running_pids():
            win.log("服务器运行中：地图配置存档暂不切换（关闭服务器后再绑定/切换预设档位）", "warn")
            return False
        already = store.has_preset(map_name, preset)
        cur = store.active_preset(map_name)
        if confirm:
            if already:
                body = (
                    f"预设「{preset}」已绑定在地图「{map_name}」上。\n\n"
                    f"是否把它设为这张地图的当前绑定预设？\n"
                    f"· 只登记「当前绑定预设」，不会自动替换磁盘配置文件；\n"
                    f"· 需要把配置切到它的备份时，点配置页顶部「切换至当前预设」。"
                )
            else:
                body = (
                    f"是否把预设「{preset}」绑定到地图「{map_name}」？\n\n"
                    f"· 记录原文备份（备份/原版/，只存一份）并为该预设建立备份文件夹（备份/{preset}/）；\n"
                    f"· 只登记绑定与当前绑定预设，不会自动替换磁盘配置；\n"
                    f"· 之后在预设「{preset}」下修改地图配置 / 模组配置时，改动自动记入它的备份文件夹；\n"
                    f"· 点配置页顶部「切换至当前预设」可把配置切到该预设的备份。"
                )
            ans = QMessageBox.question(
                self, "绑定预设到地图", body,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False
        exp_dir = self._bound_exp_dir()
        try:
            r = store.activate(map_name, mission, preset, exp_dir=exp_dir, bind=True)
        except Exception as exc:  # noqa: BLE001
            win.log(f"绑定预设失败：{exc}", "error")
            return False
        for ln in r.lines:
            win.log(ln, "ok" if r.ok else "warn")
        for err in r.errors:
            win.log(f"预设备份：{err}", "error")
        if not r.ok:
            return False
        try:
            ce_swap.set_state_owner(mission, preset)
        except Exception:  # noqa: BLE001
            pass
        # 绑定关系同步到地图绑定（绑定信息里「模组预设」表选中该预设）
        try:
            b = win.map_store.get(map_name)
            win.map_store.set_binding(core.MapBinding(
                map=map_name, preset=preset, profiles=b.profiles, cfg=b.cfg))
        except Exception:  # noqa: BLE001
            pass
        win._refresh()
        self.refresh_list(keep=map_name)
        win._refresh_snapshot_labels()
        win.log(f"预设「{preset}」已绑定到地图「{map_name}」并成为当前绑定预设"
                "（未自动替换配置：需要时点配置页「切换至当前预设」）", "ok")
        return True

    def _unbind_selected_preset(self) -> None:
        """删除当前选中（currentItem）预设在该地图上的档位。"""
        map_name = self._selected_map()
        if not map_name:
            return
        it = self.list_bound.currentItem()
        preset = str(it.data(Qt.ItemDataRole.UserRole) or "") if it is not None else ""
        if not preset:
            self.win.log("请先在「地图预设档位」列表里选中要删除的预设档位", "warn")
            return
        self._unbind_presets([preset], confirm=True)

    def _unbind_presets(self, presets: list[str], confirm: bool = True) -> None:
        """批量删除预设档位（默认一次确认；只删已绑定的，未绑定的自动跳过）。"""
        win = self.win
        map_name = self._selected_map()
        if not map_name:
            return
        store = getattr(win, "snap_store", None)
        if store is None:
            return
        want = [p for p in dict.fromkeys(str(x) for x in presets if x)]
        targets = [p for p in want if store.has_preset(map_name, p)]
        if not targets:
            win.log(f"所选预设都没有绑定到地图「{map_name}」，没有可删除的档位", "warn")
            return
        active = store.active_preset(map_name)
        if confirm:
            if len(targets) == 1:
                msg = f"删除预设「{targets[0]}」在地图「{map_name}」上的存档点？\n\n"
            else:
                lines = "、".join(f"「{p}」" for p in targets[:6]) + ("…" if len(targets) > 6 else "")
                msg = (f"删除所选 {len(targets)} 个预设档位在地图「{map_name}」上的存档点？\n\n"
                       f"{lines}\n\n")
            msg += "· 这些预设在这张地图上的存档点会被删除（解除绑定）；\n"
            if active in targets:
                msg += "· 其中包含当前档：删除后地图配置会还原到初始档；\n"
            msg += ("· 若预设不再绑定任何地图，它的模组配置存档点也会一并删除；\n"
                    "· 不会删除预设本身，也不会动模组文件。")
            ans = QMessageBox.question(
                self, "删除预设档位", msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        mission = core.mission_dir_for(win.ws, map_name)
        exp_dir = self._bound_exp_dir()
        for preset in targets:
            was_active = store.active_preset(map_name) == preset
            try:
                r = store.unbind(map_name, preset, mission=mission, exp_dir=exp_dir)
            except Exception as exc:  # noqa: BLE001
                win.log(f"删除预设档位失败（{preset}）：{exc}", "error")
                continue
            for ln in r.lines:
                win.log(ln, "ok" if r.ok else "warn")
            for err in r.errors:
                win.log(f"地图配置存档：{err}", "error")
            if not r.ok:
                continue
            if was_active:
                try:
                    ce_swap.set_state_owner(mission, store.active_preset(map_name))
                except Exception:  # noqa: BLE001
                    pass
                try:
                    b = win.map_store.get(map_name)
                    if b.preset == preset:
                        win.map_store.set_binding(core.MapBinding(
                            map=map_name, preset="", profiles=b.profiles, cfg=b.cfg))
                except Exception:  # noqa: BLE001
                    pass
        win._refresh()
        self.refresh_list(keep=map_name)
        win._refresh_snapshot_labels()

    def _selected_map(self) -> str:
        it = self.list_maps.currentItem()
        if it is None:
            return ""
        nm = it.data(Qt.ItemDataRole.UserRole)
        return str(nm or "")

    def _binding_sig(self) -> tuple:
        return (
            self._preset_choice(),
            self.ed_profiles.text().strip(),
            self.ed_cfg.text().strip(),
        )

    def _sync_save_state(self) -> None:
        has_map = bool(self._selected_map())
        try:
            dirty = has_map and self._loaded_sig is not None and self._binding_sig() != self._loaded_sig
            self.btn_save_map.setEnabled(has_map)
            self.btn_save_map.setToolTip(
                "保存这张地图的绑定，并立刻把 CFG 切到该地图、套用绑定的预设/配置文件夹/CFG"
                if has_map else "先在左侧「地图」列表选一张地图")
            if not has_map:
                self.lbl_map_state.setText("● 未选择地图")
            elif dirty:
                self.lbl_map_state.setText("● 有改动，尚未保存")
            else:
                self.lbl_map_state.setText("● 与已保存一致")
            self.lbl_map_state.setProperty("dirty", "true" if (has_map and dirty) else "false")
            self.lbl_map_state.style().unpolish(self.lbl_map_state)
            self.lbl_map_state.style().polish(self.lbl_map_state)
        except Exception:
            pass

    def _on_binding_edited(self) -> None:
        if self._loading_binding:
            return
        self._sync_save_state()
        self._sync_bound_actions()

    def _on_map_current_changed(self, item) -> None:
        """键盘上下键切换地图行时也回填绑定（鼠标点选用 _on_map_clicked）。"""
        if item is None:
            return
        nm = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
        if nm and nm != self._last_map:
            self._load_binding(nm)

    def _load_binding(self, map_name: str) -> None:
        self._last_map = map_name
        b = self.win.map_store.get(map_name) if map_name else core.MapBinding()
        self._loading_binding = True
        # 预选：地图绑定里记的预设 → 否则该地图当前档
        want = b.preset
        if not want and map_name:
            try:
                want = self.win.snap_store.active_preset(map_name)
            except Exception:  # noqa: BLE001
                want = ""
        self._pending_preset = want
        # ★ 默认值直接显示在输入框：模组配置文件夹 = A_Profiles，CFG = 当前 serverDZ.cfg
        #   （可点「选择…」换绑）；保存时若值等于默认 → 记为空（跟随默认）。
        def_profiles, def_cfg = core.default_binding_paths(self.win.ws)
        self._def_profiles, self._def_cfg = str(def_profiles), str(def_cfg)
        self.ed_profiles.setPlaceholderText(self._def_profiles)
        self.ed_cfg.setPlaceholderText(self._def_cfg)
        self.ed_profiles.setText(b.profiles or self._def_profiles)
        self.ed_cfg.setText(b.cfg or self._def_cfg)
        # 长路径默认显示开头（D://game//...//A_Profiles），不要滚到尾部只剩文件名
        self.ed_profiles.setCursorPosition(0)
        self.ed_cfg.setCursorPosition(0)
        # 先填预设表并回填选中行，再记录「已保存基线」，否则基线里的预设是旧值
        self._update_snapshot_info(map_name)
        self._loading_binding = False
        self._loaded_sig = self._binding_sig()
        self._sync_save_state()

    def _on_map_clicked(self, item) -> None:
        if item is None:
            return
        self.list_maps.setCurrentItem(item)
        nm = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
        if nm:
            self._load_binding(nm)

    def _browse_profiles(self) -> None:
        start = self.ed_profiles.text().strip() or str(self.win.ws.profiles_dir)
        d = QFileDialog.getExistingDirectory(self, "选择模组配置文件夹", start)
        if d:
            self.ed_profiles.setText(d)

    def _browse_cfg(self) -> None:
        start = self.ed_cfg.text().strip() or str(self.win.ws.cfg_path.parent)
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 CFG 文件", start, "CFG 文件 (*.cfg);;所有文件 (*.*)"
        )
        if path:
            self.ed_cfg.setText(path)

    # ---------- 保存并立即生效 ----------
    @staticmethod
    def _same_path(a: str, b: str) -> bool:
        if not a or not b:
            return False
        return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))

    def _save_apply(self) -> None:
        name = self._selected_map()
        if not name:
            self.win.log("请先在左侧「地图」列表选择一张地图", "warn")
            return
        # 等于默认（A_Profiles / 当前 serverDZ.cfg）→ 记为空 = 跟随默认，换绑的才落具体路径
        def_profiles, def_cfg = core.default_binding_paths(self.win.ws)
        profiles = self.ed_profiles.text().strip()
        cfg = self.ed_cfg.text().strip()
        if self._same_path(profiles, str(def_profiles)):
            profiles = ""
        if self._same_path(cfg, str(def_cfg)):
            cfg = ""
        binding = core.MapBinding(
            map=name,
            preset=self._preset_choice(),
            profiles=profiles,
            cfg=cfg,
        )
        self.win.map_store.set_binding(binding)
        old_map, old_mission, old_exp = self.win._snap_paths()
        prev_linked = self.win._linked_preset_name()
        # 离开旧地图前：把旧地图当前档的改动存回它的存档点
        if old_map and old_map != name:
            self.win._snapshot_leave_map(old_map, old_mission, old_exp)
        report, preset = core.apply_map(
            self.win.settings, self.win.store, name, binding, self.win.repos,
        )
        self._last_map = name
        miss_maps = [m.split(":", 1)[1] for m in report.missing if m.startswith("地图任务:")]
        if miss_maps:
            self.win.log(f"地图任务缺失：{miss_maps[0]}（工作区和服务器 mpmissions 都没有）", "warn")
            QMessageBox.warning(self, "缺少地图任务", core.missing_mission_message(self.win.ws, miss_maps[0]))
        self.win._refresh()
        self.refresh_list(keep=name)
        # 进入新地图：还原新地图的当前档（没有当前档就还原初始档）
        if old_map and old_map != name and not report.errors:
            new_map, new_mission, _new_exp = self.win._snap_paths()
            if new_map == name and new_mission is not None:
                self.win._snapshot_enter_map(name, new_mission)
        # 地图绑定指定了预设 → 按存档点切换（切走保存旧档、切回还原；首次绑定从初始档建档）
        if preset is not None and not report.errors:
            new_map, new_mission, new_exp = self.win._snap_paths()
            if new_mission is None:
                self.win._ce_swap(preset.name, fallback_from=prev_linked)
            else:
                self.win._on_preset_loaded(
                    preset.name, prev_linked, bind=True,
                    map_name=new_map or name, mission=new_mission, exp_dir=new_exp)
        self.win._refresh_snapshot_labels()
        # ---- 变更明细（写入底部操作记录）：地图 / CFG 文件 / 配置文件夹 / CFG 地图信息 / 预设 / 链接 ----
        lines: list[str] = []
        if old_map and old_map != name:
            lines.append(f"地图已更换：{old_map} → {name}")
        elif old_map == name:
            lines.append(f"地图：{name}（未变）")
        else:
            lines.append(f"地图：{name}（原 CFG 未读到 template）")
        lines += report.changes
        if report.errors:
            lines.append("失败：" + "；".join(report.errors))
            self.win.log(f"地图「{name}」绑定已保存，但立即生效时出现问题\n" + "\n".join(lines), "warn")
        else:
            self.win.log(f"地图「{name}」绑定已保存并立即生效，变更明细：\n" + "\n".join(lines), "ok")

# ---------------------------------------------------------------- Win32（无边框）
class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]


class _MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", wintypes.POINT), ("ptMaxSize", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT), ("ptMinTrackSize", wintypes.POINT),
        ("ptMaxTrackSize", wintypes.POINT),
    ]


class DirsPopup(QFrame):
    """侧栏「目录」图标点击弹出的浮层：列出当前 5 个目录，单击任意一行打开对应文件夹。

    点外部任意处自动收起（Qt.Popup）；每次弹出前刷新为最新路径。
    """

    ORDER = (("root", "服务端根目录"), ("mods", "模组目录"),
             ("profiles", "模组存档目录"), ("cfg", "CFG设置目录"), ("map", "地图目录"))

    def __init__(self, win: "MainWindow") -> None:
        super().__init__(win, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.win = win
        self.setObjectName("dirsPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(440)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(7)
        head = QHBoxLayout()
        head.setSpacing(8)
        t = QLabel("目录位置")
        t.setObjectName("panelTitle")
        head.addWidget(t)
        h = QLabel("当前生效的 5 个目录 · 单击一行打开文件夹")
        h.setObjectName("panelHint")
        head.addWidget(h, 1)
        outer.addLayout(head)
        self.rows: dict[str, QLabel] = {}
        for key, label in self.ORDER:
            row = QFrame()
            row.setObjectName("dirRow")
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            rl = QVBoxLayout(row)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(1)
            k = QLabel(label)
            k.setObjectName("dirKey")
            v = QLabel("—")
            v.setObjectName("dirVal")
            v.setWordWrap(True)
            rl.addWidget(k)
            rl.addWidget(v)
            row.mousePressEvent = lambda _e, kk=key: self._open(kk)
            outer.addWidget(row)
            self.rows[key] = v

    def _open(self, key: str) -> None:
        self.hide()
        self.win._open_dir_row(key)

    def refresh(self) -> None:
        dm = self.win._dir_map()
        for key, lbl in self.rows.items():
            path = dm[key]
            lbl.setText(_wrap_path_text(path))
            lbl.setToolTip(str(path))

    def popup_near(self, anchor: QWidget) -> None:
        """在侧栏图标右侧弹出（贴近图标顶部，超出屏幕时向内收）。"""
        self.refresh()
        self.adjustSize()
        top_left = anchor.mapToGlobal(QPoint(anchor.width() + 8, -8))
        x, y = top_left.x(), top_left.y()
        try:
            from PySide6.QtWidgets import QApplication
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                x = min(x, geo.right() - self.width() - 8)
                y = min(y, geo.bottom() - self.height() - 8)
                y = max(y, geo.top() + 8)
        except Exception:
            pass
        self.move(max(0, x), max(0, y))
        self.show()


class SponsorDialog(QDialog):
    """「请作者喝杯咖啡」弹窗：只保留微信赞赏码一张图。

    * 只展示微信支持（绿点），白底圆角图框，与 NODO 的赞助浮层一致；
    * 收款码写死在软件代码里（``app/coffee_assets.py`` 的 Base64 PNG）：
      不读取 data/coffee 等外部目录，也不提供「点击选择/更换图片」入口，防止被替换成他人收款码。
    """

    CHANNELS = (("wechat", "微信支持", "#5c9868", "微"),)
    IMG_SIZE = 180

    def __init__(self, parent, data_dir=None) -> None:
        super().__init__(parent)
        self.setObjectName("appDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("请作者喝杯咖啡")
        self.slots: dict[str, QLabel] = {}
        self.hints: dict[str, QLabel] = {}
        self.cards: dict[str, QFrame] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("请作者喝杯咖啡")
        title.setObjectName("dlgTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.btn_close = RoundIconButton("close", 28, "关闭")
        self.btn_close.clicked.connect(self.reject)
        head.addWidget(self.btn_close)
        lay.addLayout(head)
        msg = QLabel("一个人开发，一群人支持。感谢你使用 DayZ 服务器控制台，也感谢你为下一次更新添一杯咖啡。")
        msg.setObjectName("dlgSub")
        msg.setWordWrap(True)
        lay.addWidget(msg)
        lay.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(16)
        for key, label, color, glyph in self.CHANNELS:
            card = QFrame()
            card.setObjectName("sponsorCard")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            cv = QVBoxLayout(card)
            cv.setContentsMargins(12, 12, 12, 10)
            cv.setSpacing(8)
            box = QFrame()
            box.setObjectName("qrBox")
            box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(10, 10, 10, 10)
            bl.setSpacing(0)
            img = QLabel()
            img.setObjectName("qrSlot")
            img.setFixedSize(self.IMG_SIZE, self.IMG_SIZE)
            img.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.addWidget(img)
            cv.addWidget(box, 0, Qt.AlignmentFlag.AlignHCenter)
            cap_row = QHBoxLayout()
            cap_row.setSpacing(7)
            cap_row.addStretch(1)
            dot = QLabel()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(f"background:{color}; border-radius:4px;")
            cap = QLabel(label)
            cap.setObjectName("sponsorCaption")
            cap_row.addWidget(dot)
            cap_row.addWidget(cap)
            cap_row.addStretch(1)
            cv.addLayout(cap_row)
            hint = QLabel("")
            hint.setObjectName("sponsorHint")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cv.addWidget(hint)
            row.addWidget(card, 1)
            self.slots[key] = img
            self.hints[key] = hint
            self.cards[key] = card
        lay.addLayout(row)
        # 作者 B 站主页（内置固定链接）
        bili_row = QHBoxLayout()
        bili_row.setSpacing(8)
        bili_row.addStretch(1)
        bili_tip = QLabel("作者 B 站主页")
        bili_tip.setObjectName("sponsorHint")
        bili_row.addWidget(bili_tip)
        self.btn_bilibili = _btn("打开 B 站主页 ↗", "ghost")
        self.btn_bilibili.setToolTip(core.BILIBILI_URL)
        self.btn_bilibili.clicked.connect(self._open_bilibili)
        bili_row.addWidget(self.btn_bilibili)
        bili_row.addStretch(1)
        lay.addLayout(bili_row)
        bot = QHBoxLayout()
        bot.addStretch(1)
        b_ok = _btn("关闭", "ghost")
        b_ok.clicked.connect(self.reject)
        bot.addWidget(b_ok)
        lay.addLayout(bot)
        self.refresh()

    def _builtin_pixmap(self, key: str):
        """从代码内置的 Base64 PNG 生成 QPixmap；未内置返回 None。"""
        raw = coffee_assets.png_bytes(key)
        if not raw:
            return None
        try:
            from PySide6.QtGui import QPixmap
            pm = QPixmap()
            if pm.loadFromData(raw, "PNG") and not pm.isNull():
                return pm
        except Exception:  # noqa: BLE001
            pass
        return None

    def _placeholder(self, key: str, label: str, color: str, glyph: str):
        from PySide6.QtCore import QPointF, QRectF, Qt as _Qt
        from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
        s = self.IMG_SIZE
        pm = QPixmap(s, s)
        pm.fill(QColor(T.BG_DEEP))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # 虚线边框
        p.setPen(QPen(QColor(T.BORDER_HI), 1.4, _Qt.PenStyle.DashLine))
        p.setBrush(_Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(5, 5, s - 10, s - 10), 10, 10)
        # 四角取景框（暗示扫码框）
        p.setPen(QPen(QColor(color), 2.2, _Qt.PenStyle.SolidLine,
                      _Qt.PenCapStyle.RoundCap, _Qt.PenJoinStyle.RoundJoin))
        for x, y, sx, sy in ((24, 24, 1, 1), (s - 24, 24, -1, 1),
                             (24, s - 24, 1, -1), (s - 24, s - 24, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + 14 * sx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + 14 * sy))
        # 渠道字标
        f1 = QFont()
        f1.setFamilies(T.SANS_FAMILIES)
        f1.setPixelSize(40)
        f1.setBold(True)
        p.setFont(f1)
        p.setPen(QColor(color))
        p.drawText(QRectF(0, 44, s, 52), int(_Qt.AlignmentFlag.AlignCenter), glyph)
        f2 = QFont()
        f2.setFamilies(T.SANS_FAMILIES)
        f2.setPixelSize(12)
        f2.setBold(True)
        p.setFont(f2)
        p.setPen(QColor(T.TEXT_DIM))
        p.drawText(QRectF(0, 98, s, 20), int(_Qt.AlignmentFlag.AlignCenter), f"{label}收款码")
        f3 = QFont()
        f3.setFamilies(T.SANS_FAMILIES)
        f3.setPixelSize(10)
        p.setFont(f3)
        p.setPen(QColor(T.MUTED))
        p.drawText(QRectF(0, 118, s, 18), int(_Qt.AlignmentFlag.AlignCenter), "暂未提供")
        p.end()
        return pm

    def refresh(self) -> None:
        from PySide6.QtCore import Qt as _Qt
        for key, label, color, glyph in self.CHANNELS:
            img = self.slots[key]
            hint = self.hints[key]
            pm = self._builtin_pixmap(key)
            if pm is not None:
                img.setPixmap(pm.scaled(self.IMG_SIZE, self.IMG_SIZE,
                                        _Qt.AspectRatioMode.KeepAspectRatio,
                                        _Qt.TransformationMode.SmoothTransformation))
                img.setToolTip(f"{label}收款码")
                hint.setText("扫码赞赏")
            else:
                img.setPixmap(self._placeholder(key, label, color, glyph))
                img.setToolTip(f"{label}收款码（暂未提供）")
                hint.setText("暂未提供")

    def _open_bilibili(self) -> None:
        """打开作者 B 站主页（内置固定链接）。"""
        try:
            webbrowser.open(core.BILIBILI_URL)
        except Exception as exc:  # noqa: BLE001
            print("open bilibili failed:", exc)


class LinkEditDialog(QDialog):
    """添加 / 编辑自定义友情链接：名称 + 网址。"""

    def __init__(self, parent=None, *, title: str = "添加友情链接", name: str = "", url: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.addWidget(QLabel("名称"), 0, 0)
        self.ed_name = QLineEdit(name)
        self.ed_name.setFixedHeight(32)
        self.ed_name.setPlaceholderText("例如：B站主页 / 模组社区")
        form.addWidget(self.ed_name, 0, 1)
        form.addWidget(QLabel("网址"), 1, 0)
        self.ed_url = QLineEdit(url)
        self.ed_url.setFixedHeight(32)
        self.ed_url.setPlaceholderText("例如：https://example.com（可省略 https://）")
        form.addWidget(self.ed_url, 1, 1)
        form.setColumnStretch(1, 1)
        lay.addLayout(form)
        tip = QLabel("自定义链接保存在 data/links_v2.json，可随时编辑或删除；内置链接不可删除。")
        tip.setObjectName("hintText")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        row = QHBoxLayout()
        row.addStretch(1)
        b_cancel = _btn("取消")
        b_cancel.setFixedHeight(32)
        b_cancel.clicked.connect(self.reject)
        b_ok = _btn("保存", "primary")
        b_ok.setFixedHeight(32)
        b_ok.setDefault(True)
        b_ok.clicked.connect(self._ok)
        row.addWidget(b_cancel)
        row.addWidget(b_ok)
        lay.addLayout(row)

    def _ok(self) -> None:
        if not self.ed_name.text().strip():
            QMessageBox.warning(self, "缺少名称", "请填写链接名称")
            return
        if not self.ed_url.text().strip():
            QMessageBox.warning(self, "缺少网址", "请填写链接网址")
            return
        self.accept()

    def values(self) -> tuple[str, str]:
        return self.ed_name.text().strip(), self.ed_url.text().strip()


class LinksPage(QWidget):
    """友情链接页：内置链接（写死、不可删除/修改）+ 自定义链接（可添加 / 编辑 / 删除）。"""

    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.win = win
        self.rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        p = Panel("友情链接", "内置链接不可删除 · 自定义链接存 data/links_v2.json", icon="link")
        self.panel = p
        self.btn_add = _btn("＋ 添加链接", "primary")
        self.btn_add.setFixedHeight(30)
        self.btn_add.setToolTip("添加一条自定义友情链接（名称 + 网址）")
        self.btn_add.clicked.connect(self._add_link)
        p.head_lay.addWidget(self.btn_add)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setObjectName("linksScroll")
        self._host = QWidget()
        self._host.setObjectName("linksHost")
        self._rows_lay = QVBoxLayout(self._host)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(6)
        self.scroll.setWidget(self._host)
        p.body.addWidget(self.scroll, 1)

        self.lbl_hint = QLabel("")
        self.lbl_hint.setObjectName("hintText")
        self.lbl_hint.setWordWrap(True)
        p.body.addWidget(self.lbl_hint)
        root.addWidget(p, 1)

    def refresh(self) -> None:
        lay = self._rows_lay
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget() if hasattr(it, "widget") else None
            if w is not None:
                try:
                    w.hide()
                    w.deleteLater()
                except Exception:  # noqa: BLE001
                    pass
        self.rows = []
        links = self.win.links.items()
        for lk in links:
            row = QFrame()
            row.setObjectName("linkRow")
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            h = QHBoxLayout(row)
            h.setContentsMargins(10, 8, 10, 8)
            h.setSpacing(10)
            badge = QLabel((lk.name[:1] or "?").upper())
            badge.setObjectName("linkBadge")
            badge.setFixedSize(28, 28)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.addWidget(badge)
            tv = QVBoxLayout()
            tv.setSpacing(1)
            nm = QLabel(lk.name)
            nm.setObjectName("linkName")
            tv.addWidget(nm)
            meta = QLabel("微信赞赏码（点击打开赞赏码弹窗）" if not lk.url else lk.url)
            meta.setObjectName("linkMeta")
            meta.setToolTip(lk.url or "点击打开赞赏码弹窗")
            tv.addWidget(meta)
            h.addLayout(tv, 1)
            tag = QLabel("内置" if lk.builtin else "自定义")
            tag.setObjectName("chipKey")
            tag.setToolTip("内置链接由作者提供，不可删除或修改" if lk.builtin else "自定义链接，可编辑或删除")
            h.addWidget(tag)
            b_open = _btn("打开")
            b_open.setObjectName("panelAction")
            b_open.setFixedHeight(28)
            b_open.clicked.connect(lambda _c=False, n=lk.name: self._open_link(n))
            h.addWidget(b_open)
            if not lk.builtin:
                b_edit = _btn("编辑")
                b_edit.setObjectName("panelAction")
                b_edit.setFixedHeight(28)
                b_edit.clicked.connect(lambda _c=False, n=lk.name: self._edit_link(n))
                h.addWidget(b_edit)
                b_del = _btn("删除")
                b_del.setObjectName("panelAction")
                b_del.setFixedHeight(28)
                b_del.setToolTip("删除这条自定义链接（内置链接不可删除）")
                b_del.clicked.connect(lambda _c=False, n=lk.name: self._remove_link(n))
                h.addWidget(b_del)
            row.mousePressEvent = lambda _e, n=lk.name: self._open_link(n)
            lay.addWidget(row)
            self.rows.append({"name": lk.name, "url": lk.url, "builtin": lk.builtin, "widget": row})
        lay.addStretch(1)
        n_b = sum(1 for lk in links if lk.builtin)
        self.lbl_hint.setText(
            f"共 {len(links)} 条链接：内置 {n_b} 条（不可删除）· 自定义 {len(links) - n_b} 条"
            f"（保存在 {self.win.links.path}）"
        )

    def _open_link(self, name: str) -> None:
        self.win._open_quick_link(name)

    def _add_link(self) -> None:
        d = LinkEditDialog(self, title="添加友情链接")
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        name, url = d.values()
        ok, msg = self.win.links.add(name, url)
        self.win.log(msg, "ok" if ok else "warn")
        self.refresh()

    def _edit_link(self, name: str) -> None:
        lk = self.win.links.get(name)
        if lk is None:
            return
        if lk.builtin:
            self.win.log(f"内置链接「{name}」不可修改", "warn")
            return
        d = LinkEditDialog(self, title="编辑友情链接", name=lk.name, url=lk.url)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        nm, url = d.values()
        ok, msg = self.win.links.set_url(name, url, new_name=nm)
        self.win.log(msg, "ok" if ok else "warn")
        self.refresh()

    def _remove_link(self, name: str) -> None:
        lk = self.win.links.get(name)
        if lk is None:
            return
        if lk.builtin:
            self.win.log(f"内置链接「{name}」不可删除", "warn")
            return
        ans = QMessageBox.question(
            self, "删除友情链接", f"确定删除自定义链接「{name}」？\n{lk.url}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        ok, msg = self.win.links.remove(name)
        self.win.log(msg, "ok" if ok else "warn")
        self.refresh()


class DirsPage(QWidget):
    """侧栏「目录」图标切换到的页面：当前绑定信息，按三大分类展示。

    1. 当前绑定的文件夹：5 个固定目录（标签固定，路径随设置/覆盖实时解析）——单击一行打开对应文件夹，点「复制」复制路径；
    2. 绑定预设：当前挂载预设（或从「更换地图 · 详细信息」点进来查看的预设）与档位状态；
    3. 地图核心文件 · 载具事件：当前地图的核心文件 / MOD 目录 / 事件概况（更换地图页只留概况入口）；
    4. 配置改动登记：当前预设所有改动文件的登记（地图配置文件夹 / 模组配置文件夹，相对初始档新增 / 修改 / 删除），
       附登记汇总与备份目录，用于备份还原。
    """

    ORDER = DirsPopup.ORDER

    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.win = win
        self.rows: dict[str, QLabel] = {}
        self.paths: dict[str, Path] = {}
        self._focus_preset = ""
        self._focus_map = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("dirsScroll")
        host = QWidget()
        host.setObjectName("dirsHost")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        # ---- 1) 当前绑定的文件夹 ----
        p = Panel("当前绑定的文件夹", "5 个目录 · 单击打开", icon="folder")
        for key, label in self.ORDER:
            row = QFrame()
            row.setObjectName("dirRow")
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(16, 12, 16, 12)
            rl.setSpacing(12)
            k = QLabel(label)
            k.setObjectName("dirKey")
            k.setFixedWidth(120)
            rl.addWidget(k)
            v = QLabel("—")
            v.setObjectName("dirVal")
            v.setWordWrap(True)
            rl.addWidget(v, 1)
            tip = QLabel("打开文件夹 →")
            tip.setObjectName("dirOpenHint")
            rl.addWidget(tip)
            cp = _btn("复制")
            cp.setObjectName("panelAction")
            cp.setToolTip("复制完整路径到剪贴板")
            cp.clicked.connect(lambda _c=False, kk=key: self._copy(kk))
            rl.addWidget(cp)
            row.mousePressEvent = lambda _e, kk=key: self._open(kk)
            p.body.addWidget(row)
            self.rows[key] = v
        lay.addWidget(p)

        # ---- 2) 绑定预设 ----
        p2 = Panel("绑定预设", "当前挂载的预设；或从「更换地图 · 详细信息」点进来查看指定预设", icon="box")
        head2 = QHBoxLayout()
        head2.setSpacing(8)
        self.lbl_detail_title = QLabel("当前预设：—")
        self.lbl_detail_title.setObjectName("detailTitle")
        self.lbl_detail_title.setToolTip("当前挂载的模组预设（或从「更换地图 · 详细信息」点进来查看的预设）")
        self.btn_detail_reset = _btn("回到当前预设")
        self.btn_detail_reset.setObjectName("panelAction")
        self.btn_detail_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_detail_reset.setToolTip("取消查看其它预设，回到当前挂载的预设")
        self.btn_detail_reset.clicked.connect(self._clear_focus)
        self.btn_detail_reset.setVisible(False)
        head2.addWidget(self.lbl_detail_title)
        head2.addStretch(1)
        head2.addWidget(self.btn_detail_reset)
        p2.body.addLayout(head2)
        self.lbl_detail_sub = QLabel("")
        self.lbl_detail_sub.setObjectName("hintText")
        self.lbl_detail_sub.setWordWrap(True)
        self.lbl_detail_sub.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        p2.body.addWidget(self.lbl_detail_sub)
        lay.addWidget(p2)

        # ---- 2.5) 地图核心文件 · 载具事件（详情只在「绑定文件夹」页显示，更换地图页不再重复） ----
        p_core = Panel("地图核心文件 · 载具事件",
                       "当前地图的核心文件 · MOD 目录 · 载具 / 动物 / 丧尸事件", icon="map")
        self.lbl_core = QLabel("—")
        self.lbl_core.setObjectName("dirVal")
        self.lbl_core.setWordWrap(True)
        self.lbl_core.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        p_core.body.addWidget(self.lbl_core)
        lay.addWidget(p_core)

        # ---- 3) 配置改动登记：地图配置文件夹 / 模组配置文件夹（记录当前预设所有改动文件，用于备份还原） ----
        p3 = Panel("配置改动登记",
                   "当前预设所有改动文件的登记（用于备份还原）· + 新增 / ~ 修改 / - 删除", icon="sliders")
        self.detail_caps: dict[str, QLabel] = {}
        self.detail_lists: dict[str, QListWidget] = {}
        for key, title in (("mapcfg", "地图配置文件夹"), ("modcfg", "模组配置文件夹")):
            cap = QLabel(f"{title} · —")
            cap.setObjectName("detailCap")
            p3.body.addWidget(cap)
            lst = QListWidget()
            lst.setObjectName("detailList")
            lst.setSelectionMode(QListWidget.SelectionMode.NoSelection)
            lst.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lst.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            lst.setWordWrap(True)
            lst.setVisible(False)
            p3.body.addWidget(lst)
            self.detail_caps[key] = cap
            self.detail_lists[key] = lst
        # 登记汇总：当前预设所有改动文件（地图配置 + 模组配置）与备份位置，用于备份还原
        self.lbl_registry = QLabel("")
        self.lbl_registry.setObjectName("hintText")
        self.lbl_registry.setWordWrap(True)
        self.lbl_registry.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        p3.body.addWidget(self.lbl_registry)
        lay.addWidget(p3)
        lay.addStretch(1)

    def refresh(self) -> None:
        dm = self.win._dir_map()
        self.paths = dict(dm)
        for key, lbl in self.rows.items():
            path = dm[key]
            lbl.setText(str(path))
            lbl.setToolTip(str(path))
        try:
            self._refresh_preset_detail()
        except Exception:  # noqa: BLE001
            pass

    # ---------- 绑定预设 / 改动登记 ----------
    def set_focus_preset(self, preset: str, map_name: str = "") -> None:
        """从「更换地图 · 详细信息」跳来：查看这个预设（地图先记下当时选中的那张）。"""
        self._focus_preset = str(preset or "")
        self._focus_map = str(map_name or "")

    def clear_focus(self) -> None:
        """静默取消「查看其它预设」（切到其它页面时调用）。"""
        self._focus_preset = ""
        self._focus_map = ""

    def _clear_focus(self) -> None:
        self.clear_focus()
        self.refresh()

    def _detail_target(self) -> tuple[str, str, str]:
        """(要展示的预设, 要展示的地图, 当前挂载的预设)。"""
        win = self.win
        store = getattr(win, "snap_store", None)
        cur_map, _mission, _exp = win._snap_paths()
        cur_preset = str(win.settings.get("active_preset", "") or "")
        if not cur_preset and store is not None and cur_map:
            try:
                cur_preset = store.active_preset(cur_map)
            except Exception:  # noqa: BLE001
                cur_preset = ""
        if self._focus_preset:
            return self._focus_preset, (self._focus_map or cur_map), cur_preset
        return cur_preset, cur_map, cur_preset

    def _refresh_core_summary(self, map_name: str) -> None:
        """刷新「地图核心文件 · 载具事件」面板（原更换地图页的卡片内容）。"""
        win = self.win
        if not map_name:
            self.lbl_core.setText("未选择地图（先在「更换地图」选一张地图）")
            self.lbl_core.setToolTip("")
            return
        try:
            mission = core.mission_dir_for(win.ws, map_name)
        except Exception:  # noqa: BLE001
            mission = None
        try:
            summ = snapshots.core_summary(mission)
            self.lbl_core.setText(snapshots.format_core_summary(summ))
        except Exception as exc:  # noqa: BLE001
            self.lbl_core.setText(f"读取核心文件失败：{exc}")
            return
        tips = [f"地图：{map_name}", f"任务目录：{mission or '（不存在）'}"]
        if mission is not None:
            tips.append(f"备份目录：{Path(mission) / snapshots.BACKUP_DIR_NAME}")
        self.lbl_core.setToolTip("\n".join(tips))

    @staticmethod
    def _tier_text(info: dict, what: str) -> str:
        if not info.get("bound"):
            return "未登记"
        tag = "当前档" if info.get("active") else "已登记"
        return f"{tag}（{int(info.get('files') or 0)} 个文件）"

    def _refresh_preset_detail(self) -> None:
        win = self.win
        store = getattr(win, "snap_store", None)
        preset, map_name, cur_preset = self._detail_target()
        # 核心文件 · 载具事件：不管有没有选预设都按当前选中的地图刷新
        try:
            self._refresh_core_summary(map_name)
        except Exception as exc:  # noqa: BLE001
            self.lbl_core.setText(f"读取核心文件失败：{exc}")
        focusing = bool(self._focus_preset)
        changed = focusing and preset != cur_preset
        try:
            self.btn_detail_reset.setVisible(changed)
        except Exception:  # noqa: BLE001
            pass

        caps = self.detail_caps
        lists = self.detail_lists
        if not preset:
            self.lbl_detail_title.setText("当前预设：未选择")
            self.lbl_detail_sub.setText(
                "还没有挂载预设 —— 到「模组管理」选预设并创建链接；或在「更换地图」选中预设后点「详细信息」查看。")
            for key, title in (("mapcfg", "地图配置文件夹"), ("modcfg", "模组配置文件夹")):
                caps[key].setText(f"{title} · 未登记（没有选择预设）")
                lists[key].clear()
                lists[key].setVisible(False)
            self.lbl_registry.setText("登记汇总：未选择预设")
            self.lbl_registry.setToolTip("")
            return

        self.lbl_detail_title.setText(f"{'查看预设' if focusing else '当前预设'}：{preset}")
        if store is None:
            self.lbl_detail_sub.setText("存档点不可用（snap_store 未初始化）")
            for key, title in (("mapcfg", "地图配置文件夹"), ("modcfg", "模组配置文件夹")):
                caps[key].setText(f"{title} · 不可用")
                lists[key].clear()
                lists[key].setVisible(False)
            self.lbl_registry.setText("登记汇总：存档点不可用")
            self.lbl_registry.setToolTip("")
            return
        try:
            rep = snapshots.preset_changes(store, map_name, preset)
        except Exception as exc:  # noqa: BLE001
            self.lbl_detail_sub.setText(f"读取预设登记失败：{exc}")
            for key, title in (("mapcfg", "地图配置文件夹"), ("modcfg", "模组配置文件夹")):
                caps[key].setText(f"{title} · 读取失败")
                lists[key].clear()
                lists[key].setVisible(False)
            self.lbl_registry.setText(f"登记汇总：读取失败（{exc}）")
            self.lbl_registry.setToolTip("")
            return

        mc = rep.get("modcfg") or {}
        mp = rep.get("mapcfg") or {}
        bits = [f"地图：{map_name or '未选择'}",
                f"模组配置档：{self._tier_text(mc, 'modcfg')}",
                f"地图配置档：{self._tier_text(mp, 'mapcfg')}"]
        if changed:
            bits.append(f"不是当前挂载的预设（当前预设：{cur_preset or '未选择'}）")
        self.lbl_detail_sub.setText(" ｜ ".join(bits))
        self.lbl_detail_title.setToolTip(f"预设：{preset}\n地图：{map_name or '（没有选择地图）'}")

        for key, title in (("mapcfg", "地图配置文件夹"), ("modcfg", "模组配置文件夹")):
            info = rep.get(key) or {}
            diff = info.get("diff") or {}
            cap = caps[key]
            lst = lists[key]
            if not info.get("bound"):
                if key == "modcfg":
                    why = "该预设还没有模组配置存档点"
                elif not map_name:
                    why = "没有选择地图"
                else:
                    why = f"该预设还没绑定到地图「{map_name}」"
                cap.setText(f"{title} · 未登记（{why}）")
                lst.clear()
                lst.setVisible(False)
                continue
            if diff.get("base_missing"):
                cap.setText(f"{title} · 初始档缺失，无法对比改动（登记 {int(info.get('files') or 0)} 个文件）")
                lst.clear()
                lst.setVisible(False)
                continue
            n = int(diff.get("count") or 0)
            nf = int(info.get("files") or 0)
            tag = "当前档" if info.get("active") else "已登记"
            if n:
                cap.setText(f"{title} · {tag} · 改动 {n} 个（登记 {nf} 个文件）")
            else:
                cap.setText(f"{title} · {tag} · 无改动（登记 {nf} 个文件，与初始档一致）")
            rows: list[tuple[str, str]] = []
            for rel in diff.get("added") or []:
                rows.append(("+", rel))
            for rel in diff.get("modified") or []:
                rows.append(("~", rel))
            for rel in diff.get("removed") or []:
                rows.append(("-", rel))
            lst.clear()
            for sym, rel in rows:
                it = QListWidgetItem(f"{sym}  {rel}")
                it.setForeground(T_qcolor({"+": T.OK, "~": T.WARN, "-": T.DANGER}[sym]))
                it.setToolTip(f"{ {'+': '新增', '~': '修改', '-': '删除'}[sym] }：{rel}")
                lst.addItem(it)
            if rows:
                lst.setFixedHeight(min(len(rows), 5) * 26 + 12)
                lst.setVisible(True)
            else:
                lst.setVisible(False)

        # 登记汇总：当前预设所有改动文件（地图配置 + 模组配置）与备份位置，用于备份还原
        try:
            win2 = self.win
            _cm, mission_now, exp_now = win2._snap_paths()
            if not mission_now and map_name:
                mission_now = core.mission_dir_for(win2.ws, map_name)
            n0_map = len(store.meta(map_name, snapshots.INITIAL_KEY, mission_now)
                         .get("files") or []) if map_name else 0
            n0_mod = len(store.modcfg_meta(snapshots.INITIAL_KEY, exp_now).get("files") or [])
            a = m = r = 0
            for key in ("mapcfg", "modcfg"):
                d = (rep.get(key) or {}).get("diff") or {}
                a += len(d.get("added") or [])
                m += len(d.get("modified") or [])
                r += len(d.get("removed") or [])
            tot = a + m + r
            if tot:
                self.lbl_registry.setText(
                    f"登记汇总：当前预设共登记 {tot} 个改动文件（+{a} 新增 · ~{m} 修改 · -{r} 删除）"
                    f" ｜ 原版备份 地图 {n0_map} 个 / 模组 {n0_mod} 个文件 ｜ 用于备份还原")
            else:
                self.lbl_registry.setText(
                    f"登记汇总：当前预设暂无改动文件登记 ｜ 原版备份 地图 {n0_map} 个 / 模组 {n0_mod} 个文件"
                    " ｜ 通过软件修改配置后会自动登记，用于备份还原")
            reg_tips = [
                f"预设：{preset} ｜ 地图：{map_name or '未选择'}",
                "改动文件登记（用于备份还原）：新增 = 初始档没有、本预设新增；修改 = 本预设改过；删除 = 本预设删掉",
            ]
            for key, title in (("mapcfg", "地图配置"), ("modcfg", "模组配置")):
                d = (rep.get(key) or {}).get("diff") or {}
                if (rep.get(key) or {}).get("bound"):
                    reg_tips.append(
                        f"{title}：改动 {int(d.get('count') or 0)} 个（+{len(d.get('added') or [])} "
                        f"~{len(d.get('modified') or [])} -{len(d.get('removed') or [])}）")
                else:
                    reg_tips.append(f"{title}：未登记")
            if mission_now:
                reg_tips.append(f"地图配置备份目录：{Path(mission_now) / snapshots.BACKUP_DIR_NAME}"
                                f"（原版/ 与 各预设文件夹）")
            if exp_now:
                reg_tips.append(f"模组配置备份目录：{Path(exp_now) / snapshots.BACKUP_DIR_NAME}"
                                f"（原版/ 与 各预设文件夹）")
            self.lbl_registry.setToolTip("\n".join(reg_tips))
        except Exception as exc:  # noqa: BLE001
            self.lbl_registry.setText(f"登记汇总：计算失败（{exc}）")
            self.lbl_registry.setToolTip("")

    def _copy(self, key: str) -> None:
        path = str(self.paths.get(key, "") or "")
        if not path:
            return
        try:
            from PySide6.QtWidgets import QApplication as _App
            _App.clipboard().setText(path)
            self.win.log(f"已复制路径：{path}", "ok")
        except Exception:
            pass

    def _open(self, key: str) -> None:
        self.win._open_dir_row(key)


# ---------------------------------------------------------------- 主窗口
class MainWindow(QMainWindow):
    """布局照参考的整合包启动器：启动栏 → 服务器功能树 → 内容区 → 底部日志。
    功能全部是我们自己的：连服务器、独立配路径、预设挂载、内置启动/关闭。
    """
    FUNC_PAGES = {"mods": 0, "map": 1, "cfg": 2, "logs": 3, "dirs": 4, "vpp": 5, "mapcfg": 6, "modcfg": 7, "links": 8}

    def __init__(self, data_dir: Path) -> None:
        super().__init__()
        self.data_dir = Path(data_dir)
        self.settings = core.Settings(self.data_dir)
        self.store = core.PresetStore(self.data_dir)
        self.map_store = core.MapStore(self.data_dir)
        self.snap_store = snapshots.SnapshotStore(self.data_dir)
        self.snap_store.set_resolver(self._resolve_snap_paths)
        self.snap_store.set_maps_provider(self._maps_provider)
        snapshots.set_write_guard(self.ensure_binding_for_write)
        self.links = core.LinkStore(self.data_dir)
        self.ws = core.build_workspace(self.settings)
        self.repos = core.mod_repos(self.settings)
        self.repo = self.repos[0]
        self.repo_custom = self.repos[1] if len(self.repos) > 1 else None
        self.mod_notes = core.ModNoteStore(self.data_dir)
        self._busy = False
        self._current_page = "mods"
        # 仅在 main_v2 真实入口里由入口设为 True：保存界面缩放后自动重载窗口即刻生效
        self._can_relaunch = False
        # 系统托盘：只有 main_v2 在真实桌面环境调 enable_tray() 后才启用（离屏测试保持 None，关闭即退出）
        self._tray = None
        self._force_quit = False

        self.setWindowTitle("DayZ 服务器控制台")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setMinimumSize(1020, 740)
        # 4:3 附近的比例，避免宽而扁；90% 缩放后约 1116×792
        self.resize(1240, 880)
        self._build()
        self._wire()
        self._refresh()
        self._migrate_snapshots_legacy()

        self._tick = QTimer(self)
        self._tick.timeout.connect(self._status_tick)
        self._tick.start(1500)

        if not self.settings.mode or not self.settings.server_root:
            QTimer.singleShot(200, self._first_run)

    # ---------- 构建 ----------
    # 各功能页顶部大标题（照搬 NODO 启动器的主标题区：大号白字 + 绿色句点 + 副标题）
    HERO = {
        "mods": ("准备好，让服务器{acc}", "管理模组与预设、一键挂载链接，专注下一次开服。"),
        "map": ("更换地图{acc}", "为每张地图绑定预设、模组配置文件夹与 CFG，保存立即生效。"),
        "cfg": ("CFG 设置{acc}", "按字段编辑 serverDZ.cfg，保存写回英文键名，不动其余字节。"),
        "logs": ("日志管理{acc}", "客户端缓存 / 服务端日志 / 客户端日志三类清理互不重叠。"),
        "vpp": ("VPP 配置{acc}", "配置 VPPAdminTools 管理员密码与超级管理员 Steam64 ID，保存前自动留 .bak。"),
        "dirs": ("当前绑定的文件夹{acc}", "服务端根目录、模组目录、模组存档目录、CFG设置目录、地图目录——单击任意一行打开文件夹。"),
        "mapcfg": ("地图配置{acc}", "安装经济核心文件，编辑 types / spawnabletypes / events / cfggameplay。"),
        "modcfg": ("模组配置{acc}", "EXP 商店三段式配置：商品 ↔ 商人 ↔ 坐标 ↔ 安全区，跟随当前地图与模组配置。"),
        "links": ("友情链接{acc}", "内置链接不可删除；自定义链接保存在 data/links_v2.json，可随时添加、编辑、删除。"),
    }

    def _lazy_placeholder(self, key: str) -> QWidget:
        """重页面的占位控件：保持 stack 下标不变，首次选中时由 _ensure_page 替换为真实页面。"""
        w = QWidget()
        w.setObjectName("lazyPage")
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        vl = QVBoxLayout(w)
        vl.setContentsMargins(20, 20, 20, 20)
        lab = QLabel("正在加载…（该页首次打开需要一小会儿）")
        lab.setObjectName("hintText")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        vl.addWidget(lab)
        self._lazy_stub[key] = w
        return w

    def _defer_lazy_build(self, key: str) -> bool:
        """重页面首次点开：真实窗口下先显示占位页（正在加载…），下一拍再构建，
        避免点击后整窗卡住像“跳了几个窗口”。离屏测试保持同步构建。"""
        return (key in ("cfg", "mapcfg", "modcfg") and key not in self._lazy_built
                and bool(self.isVisible())
                and os.environ.get("QT_QPA_PLATFORM") != "offscreen")

    def _bind_page(self, key: str) -> None:
        """切到页面后把当前工作区注入页面（路径 / 数据来源 / 刷新）。"""
        if key == "cfg":
            self.page_cfg.bind(self.ws)
        elif key == "logs":
            self.page_logs.bind(self.ws)
        elif key == "map":
            self.page_map.reload()
        elif key == "dirs":
            self.page_dirs.refresh()
        elif key == "vpp":
            self.page_vpp.bind(self.ws)
        elif key == "mapcfg":
            self.page_mapcfg.bind(self.ws)
        elif key == "modcfg":
            self.page_modcfg.bind(self.ws)
        elif key == "links":
            self.page_links.refresh()

    def _build_deferred_page(self, key: str) -> None:
        """延迟构建重页面（占位页已先画出来）；若期间用户已切到别的页就放弃，回来再建。"""
        if getattr(self, "_lazy_pending", "") == key:
            self._lazy_pending = ""
        if getattr(self, "_current_page", "") != key or key in self._lazy_built:
            return
        try:
            pg = self._ensure_page(key)
        except Exception:  # noqa: BLE001
            return
        if getattr(self, "_current_page", "") == key and self.stack.currentWidget() is pg:
            self._bind_page(key)

    def _ensure_page(self, key: str) -> QWidget:
        """按需构建并缓存重页面（cfg / mapcfg / modcfg）；已构建则直接返回。"""
        pg = self._lazy_built.get(key)
        if pg is not None:
            return pg
        from PySide6.QtWidgets import QApplication as _QApp
        busy = bool(self.isVisible()) and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
        if busy:
            _QApp.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if key == "cfg":
                pg = CfgPage(self.log)
            elif key == "mapcfg":
                pg = MapCfgPage(self)
            elif key == "modcfg":
                pg = ModCfgPage(self)
            else:
                raise KeyError(key)
        finally:
            if busy:
                _QApp.restoreOverrideCursor()
        idx = self.FUNC_PAGES.get(key)
        stub = self._lazy_stub.pop(key, None)
        was_cur = stub is not None and self.stack.currentWidget() is stub
        if stub is not None:
            self.stack.removeWidget(stub)
            stub.deleteLater()
        if idx is None:
            self.stack.addWidget(pg)
        else:
            self.stack.insertWidget(idx, pg)
        self._lazy_built[key] = pg
        if was_cur and idx is not None:
            self.stack.setCurrentIndex(idx)
        return pg

    @property
    def page_cfg(self):
        return self._ensure_page("cfg")

    @property
    def page_mapcfg(self):
        return self._ensure_page("mapcfg")

    @property
    def page_modcfg(self):
        return self._ensure_page("modcfg")

    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.setCentralWidget(root)
        lay.addWidget(self._topbar())

        # 顶栏以下：左侧窄图标栏（主页 / 目录 / 设置 / 咖啡）+ 右侧内容（NODO 布局）
        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        mid.addWidget(self._side_rail())
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._nav_bar())          # 工作区顶部：功能导航胶囊（原顶栏标签栏下移）

        body = QHBoxLayout()
        body.setContentsMargins(24, 12, 24, 12)
        body.setSpacing(16)
        body.addWidget(self._rail(), 0)          # 第一栏：启动/关闭 + 状态
        self.stack = QStackedWidget()
        self.stack.addWidget(self._mods_page())                                      # 0 模组管理
        self.page_map = MapsPage(self); self.stack.addWidget(self.page_map)           # 1 更换地图
        # ★ 首启提速：三个重页面（CFG / 地图配置 / 模组配置）先放占位符，首次点开时再构建
        #   （三页合计占 MainWindow 构造耗时 ~1.5s，构造期间窗口还看不到 → 体感卡顿）。
        self._lazy_stub: dict[str, QWidget] = {}
        self._lazy_built: dict[str, QWidget] = {}
        self.stack.addWidget(self._lazy_placeholder("cfg"))                           # 2 CFG（按需构建）
        self.page_logs = LogsPage(self.log); self.stack.addWidget(self.page_logs)     # 3 日志
        self.page_dirs = DirsPage(self); self.stack.addWidget(self.page_dirs)         # 4 目录位置
        self.page_vpp = VppPage(self); self.stack.addWidget(self.page_vpp)            # 5 VPP 管理员
        self.stack.addWidget(self._lazy_placeholder("mapcfg"))                        # 6 地图配置（按需构建）
        self.stack.addWidget(self._lazy_placeholder("modcfg"))                        # 7 模组配置（按需构建）
        self.page_links = LinksPage(self); self.stack.addWidget(self.page_links)      # 8 友情链接
        body.addWidget(self.stack, 1)            # 内容区
        right.addLayout(body, 1)

        log_wrap = QWidget()
        lw = QVBoxLayout(log_wrap)
        lw.setContentsMargins(24, 0, 24, 8)
        lw.setSpacing(0)
        p_log = Panel("运行日志", "最近操作", icon="info")
        self.log_view = LogView()
        self.log_view.setObjectName("logConsole")
        self.log_view.setFixedHeight(64)
        p_log.body.addWidget(self.log_view)
        self.btn_log_clear = QPushButton("清空")
        self.btn_log_clear.setObjectName("panelAction")
        self.btn_log_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log_clear.setToolTip("清空运行日志（Ctrl+L）")
        self.btn_log_clear.clicked.connect(self.log_view.clear)
        self.btn_log_toggle = QPushButton("收起")
        self.btn_log_toggle.setObjectName("panelAction")
        self.btn_log_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log_toggle.setToolTip("收起 / 展开运行日志，给内容区让出高度")
        self.btn_log_toggle.clicked.connect(self._toggle_log_console)
        p_log.head_lay.addWidget(self.btn_log_clear)
        p_log.head_lay.addWidget(self.btn_log_toggle)
        lw.addWidget(p_log)
        right.addWidget(log_wrap)
        right.addWidget(self._footer_bar())       # 最底部：作者 + 常用链接（B站主页 / 请喝咖啡）

        mid.addLayout(right, 1)
        lay.addLayout(mid, 1)
        self._update_hero("mods")
        # 目录位置浮层（侧栏「目录」图标点开）：保留 _dir_rows 引用给刷新逻辑
        self.dirs_popup = DirsPopup(self)
        self._dir_rows = self.dirs_popup.rows

    def _hero(self) -> QWidget:
        """主标题区（参考 NODO 启动器：「准备好，让灵感发生。」式大标题）。"""
        w = QWidget()
        w.setObjectName("heroBar")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(22, 14, 22, 4)
        lay.setSpacing(12)
        tv = QVBoxLayout()
        tv.setSpacing(1)
        self.hero_kicker = QLabel("DAYZ  ·  服务器工作台")
        self.hero_kicker.setObjectName("heroKicker")
        tv.addWidget(self.hero_kicker)
        self.hero_title = QLabel("")
        self.hero_title.setObjectName("heroTitle")
        tv.addWidget(self.hero_title)
        self.hero_sub = QLabel("")
        self.hero_sub.setObjectName("heroSub")
        tv.addWidget(self.hero_sub)
        lay.addLayout(tv)
        lay.addStretch(1)
        return w

    def _update_hero(self, key: str) -> None:
        if not hasattr(self, "hero_title"):
            return
        title, sub = self.HERO.get(key, self.HERO["mods"])
        self.hero_title.setText(title.format(acc=f'<span style="color:{T.ACCENT}">。</span>'))
        self.hero_sub.setText(sub)

    def _side_rail(self) -> QWidget:
        """最左侧窄图标栏（参考 NODO 启动器）：只留 主页 / 目录 / 设置 / 咖啡 四个圆形图标。"""
        bar = QFrame()
        bar.setObjectName("sideRail")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setFixedWidth(56)
        v = QVBoxLayout(bar)
        v.setContentsMargins(8, 12, 8, 12)
        v.setSpacing(8)
        self.btn_home = SideIconButton("home", "主页（模组管理）")
        self.btn_home.setCheckable(True)
        self.btn_home.setChecked(True)
        self.btn_home.clicked.connect(self._go_home)
        v.addWidget(self.btn_home)
        # 左侧栏两个入口按钮：地图配置 → 独立「地图配置」页；模组配置 → 模组管理页
        self.btn_side_map = SideIconButton("map", "地图配置（安装经济核心文件 · types / events 编辑）")
        self.btn_side_map.setCheckable(True)
        self.btn_side_map.clicked.connect(lambda: self._select_func("mapcfg"))
        v.addWidget(self.btn_side_map)
        self.btn_side_mods = SideIconButton("box", "模组配置（EXP 商店：商品 / 商人 / 坐标 / 安全区）")
        self.btn_side_mods.setCheckable(True)
        self.btn_side_mods.clicked.connect(lambda: self._select_func("modcfg"))
        v.addWidget(self.btn_side_mods)
        # 文件夹按钮紧跟「模组配置」下面
        self.btn_folder = SideIconButton("folder", "当前绑定的文件夹（切换页面查看，单击打开）")
        self.btn_folder.setCheckable(True)
        self.btn_folder.clicked.connect(lambda: self._select_func("dirs"))
        v.addWidget(self.btn_folder)
        v.addStretch(1)
        self.btn_side_settings = SideIconButton("gear", "设置")
        self.btn_side_settings.clicked.connect(self._settings_dialog)
        v.addWidget(self.btn_side_settings)
        self.btn_coffee = SideIconButton("coffee", "请作者喝杯咖啡（微信赞赏码）")
        self.btn_coffee.clicked.connect(self._open_sponsor_dialog)
        v.addWidget(self.btn_coffee)
        return bar

    def _go_home(self) -> None:
        """侧栏主页：回到模组管理页；只点亮主页图标，不连带点亮「模组配置」。"""
        self._select_func("mods", origin="home")

    def _show_dirs_popup(self) -> None:
        self.dirs_popup.popup_near(self.btn_folder)

    def _coffee_about(self) -> None:
        """打开「请作者喝杯咖啡」弹窗（保留兼容调用）。"""
        self._open_sponsor_dialog()

    def _about_dialog(self) -> None:
        """兼容旧调用：侧栏咖啡图标统一打开赞赏码弹窗。"""
        self._open_sponsor_dialog()

    def _open_sponsor_dialog(self) -> None:
        d = SponsorDialog(self, self.data_dir)
        d.exec()

    # ---------- 底栏（作者 + 版本；常用链接已移到顶栏「友情链接」页） ----------
    def _footer_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("footerBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setFixedHeight(36)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(24, 0, 16, 0)
        lay.setSpacing(8)
        author = QLabel(
            f'<a href="{core.BILIBILI_URL}" style="color:{T.MUTED}; text-decoration:none;">作者：BM博铭</a>'
        )
        author.setObjectName("footMuted")
        author.setTextFormat(Qt.TextFormat.RichText)
        author.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        author.setOpenExternalLinks(True)
        author.setCursor(Qt.CursorShape.PointingHandCursor)
        author.setToolTip(f"打开作者 B 站主页：{core.BILIBILI_URL}")
        lay.addWidget(author)
        dot = QLabel("·"); dot.setObjectName("footDot")
        lay.addWidget(dot)
        author2 = QLabel(f"DayZ 服务器控制台 {VERSION_LABEL}")
        author2.setObjectName("footMuted")
        lay.addWidget(author2)
        lay.addStretch(1)
        return bar

    def _toggle_log_console(self) -> None:
        """运行日志折叠 / 展开：只留标题行，把高度还给当前页。"""
        show = not self.log_view.isVisible()
        self.log_view.setVisible(show)
        self.btn_log_toggle.setText("收起" if show else "展开")

    def _rebuild_link_pills(self) -> None:
        """刷新友情链接页（保留旧方法名，添加/修改/删除链接后自动调用）。"""
        page = getattr(self, "page_links", None)
        if page is not None:
            try:
                page.refresh()
            except Exception:  # noqa: BLE001
                pass

    def _open_quick_link(self, name: str) -> None:
        if "咖啡" in name:
            self._open_sponsor_dialog()
            return
        link = self.links.get(name) if hasattr(self, "links") else None
        url = link.url if link is not None else ""
        if not url:
            url = next((u for n, u in core.BUILTIN_FRIEND_LINKS if n == name), "")
        if not url:
            self.log(f"链接「{name}」没有可用网址", "warn")
            return
        try:
            webbrowser.open(url)
            self.log(f"已打开链接「{name}」：{url}", "dim")
        except Exception as exc:  # noqa: BLE001
            self.log(f"打开链接失败：{exc}", "error")

    def _nav_bar(self) -> QWidget:
        """工作区顶部导航胶囊（模组管理 / 更换地图 / CFG 设置 / 日志管理）。

        从顶栏下移到内容区上方，与左侧功能栏同高起排，像工作区标签栏。
        """
        wrap = QWidget()
        wrap.setObjectName("navBar")
        self.nav_bar = wrap
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(24, 4, 24, 0)
        lay.setSpacing(24)
        self._func_items = {}
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for key, label, tip in (("mods", "模组管理", "模组管理（Ctrl+1）"), ("map", "更换地图", "更换地图（Ctrl+4）"),
                                ("cfg", "CFG 设置", "CFG 设置（Ctrl+2）"), ("logs", "日志管理", "日志管理（Ctrl+3）"),
                                ("vpp", "VPP 配置", "VPP 配置")):
            b = QPushButton(label)
            b.setObjectName("navPill")
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setFixedHeight(40)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self._select_func(k))
            lay.addWidget(b)
            self._func_items[key] = b
            self._nav_group.addButton(b)
        self._func_items["mods"].setChecked(True)
        lay.addStretch(1)
        # 右上角「友情链接」：内置链接 + 自定义链接（可添加/编辑/删除）
        b_links = QPushButton("友情链接")
        b_links.setObjectName("navPill")
        b_links.setToolTip("友情链接：内置链接（不可删除）+ 自定义链接")
        b_links.setCheckable(True)
        b_links.setFixedHeight(40)
        b_links.setCursor(Qt.CursorShape.PointingHandCursor)
        b_links.clicked.connect(lambda _c=False: self._select_func("links"))
        lay.addWidget(b_links)
        self._func_items["links"] = b_links
        self._nav_group.addButton(b_links)
        wrap.setFixedHeight(44)
        return wrap

    def _topbar(self) -> QWidget:
        """顶栏（照搬 NODO 启动器）：左侧 Logo + 品牌 → 右侧 状态 / 版本号 / 刷新 / 窗口控制。"""
        bar = QFrame()
        bar.setObjectName("topBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(20, 0, 12, 0)
        lay.setSpacing(10)
        mark = QLabel("DZ")
        mark.setObjectName("logoMark")
        mark.setFixedSize(28, 28)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(mark)
        brand = QLabel("DAYAZ")
        brand.setObjectName("brand")
        brand.setFont(T.sans_font(12, True))
        lay.addWidget(brand)
        lay.addStretch(1)

        # 右侧：环境状态（安静文字）→ 刷新 → 窗口控制
        self.env_badge = QLabel("● 未就绪")
        self.env_badge.setObjectName("envBadge")
        self.env_badge.setFixedHeight(24)
        self.env_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.env_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.env_badge.setToolTip("环境未就绪：点击打开设置")
        self.env_badge.installEventFilter(self)
        lay.addWidget(self.env_badge)
        self.lbl_version = QLabel(VERSION_LABEL)
        self.lbl_version.setObjectName("versionPill")
        self.lbl_version.setFixedHeight(24)
        self.lbl_version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_version.setToolTip(f"当前版本 {VERSION_LABEL}")
        lay.addWidget(self.lbl_version)
        self.btn_refresh = RoundIconButton("refresh", 28, "更新（重新读取环境并检查更新）")
        self.btn_refresh.clicked.connect(self._refresh_env)
        lay.addWidget(self.btn_refresh)
        lay.addSpacing(8)
        self.btn_min = RoundIconButton("min", 28, "最小化")
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max = RoundIconButton("max", 28, "最大化")
        self.btn_max.clicked.connect(self._toggle_max)
        self.btn_close = RoundIconButton("close", 28, "关闭")
        self.btn_close.clicked.connect(self.close)
        for x in (self.btn_min, self.btn_max, self.btn_close):
            lay.addWidget(x)
        return bar

    def _refresh_env(self) -> None:
        """顶栏「更新」按钮：重新读取工作区/预设/目录并给出反馈。"""
        self._refresh()
        if self.ws.valid:
            self.log(f"更新完成：服务器目录就绪，当前版本 {VERSION_LABEL}", "ok")
        else:
            self.log("更新完成：服务器目录未就绪，请点侧栏「设置」指定", "warn")

    def _guide_box(self) -> QWidget:  # 兼容旧引用：不再有提示框
        w = QWidget()
        w.setVisible(False)
        return w

    def _fade_page_in(self) -> None:
        """切页时主内容 140ms 淡入：只说明上下文已切换，不做位移 / 弹跳。"""
        try:
            if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not self.isVisible():
                return
            from PySide6.QtCore import QEasingCurve, QPropertyAnimation
            from PySide6.QtWidgets import QGraphicsOpacityEffect
            page = self.stack.currentWidget()
            eff = QGraphicsOpacityEffect(page)
            eff.setOpacity(0.0)
            page.setGraphicsEffect(eff)
            anim = QPropertyAnimation(eff, b"opacity", self)
            anim.setDuration(140)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.finished.connect(lambda p=page: p.setGraphicsEffect(None))
            self._page_anim = anim
            anim.start()
        except Exception:  # noqa: BLE001
            pass

    def _select_func(self, key: str, origin: str = "") -> None:
        if key != "dirs":
            pd = getattr(self, "page_dirs", None)
            if pd is not None:
                try:
                    pd.clear_focus()
                except Exception:  # noqa: BLE001
                    pass
        idx = self.FUNC_PAGES.get(key, 0)
        self._current_page = key
        defer = self._defer_lazy_build(key)
        if key in ("cfg", "mapcfg", "modcfg") and not defer:
            # 重页面按需构建：首次进入时才创建（构建期间光标显示忙碌），避免启动时一次卡 1s+
            try:
                self._ensure_page(key)
            except Exception:  # noqa: BLE001
                pass
        prev = self.stack.currentIndex()
        self.stack.setCurrentIndex(idx)
        if idx != prev:
            self._fade_page_in()
        # 文件夹页 / 地图配置页是独立页面：不显示「模组管理 / 更换地图 / CFG 设置 / 日志管理」导航胶囊
        if hasattr(self, "nav_bar"):
            try:
                self.nav_bar.setVisible(key not in ("dirs", "mapcfg", "modcfg"))
            except Exception:
                pass
        # 文件夹页 / 地图配置页同时也是独立页面：不显示左侧「启动服务器 / 关闭服务器 / 服务器状态 / 操作提示」栏
        if hasattr(self, "rail_panel"):
            try:
                self.rail_panel.setVisible(key not in ("dirs", "mapcfg", "modcfg"))
            except Exception:
                pass
        btn = self._func_items.get(key)
        if btn is not None:
            try:
                self._nav_group.setExclusive(True)
                btn.setChecked(True)
            except Exception:
                pass
        elif hasattr(self, "_nav_group"):
            try:
                self._nav_group.setExclusive(False)
                for b in self._func_items.values():
                    b.setChecked(False)
                self._nav_group.setExclusive(True)
            except Exception:
                pass
        if hasattr(self, "btn_home"):
            try:
                # 侧栏「主页」与「模组配置」都指向模组管理页：按点击来源只点亮一个图标
                if key == "mods":
                    self.btn_home.setChecked(origin != "mods")
                else:
                    self.btn_home.setChecked(key in ("cfg", "logs", "vpp", "links"))
            except Exception:
                pass
        if hasattr(self, "btn_folder"):
            try:
                self.btn_folder.setChecked(key == "dirs")
            except Exception:
                pass
        if hasattr(self, "btn_side_map"):
            try:
                self.btn_side_map.setChecked(key == "mapcfg")
            except Exception:
                pass
        if hasattr(self, "btn_side_mods"):
            try:
                self.btn_side_mods.setChecked(key == "modcfg")
            except Exception:
                pass
        self._update_hero(key)
        if defer:
            # 已经切到占位页并绘制「正在加载…」，下一拍再构建真实页面（见 _build_deferred_page）
            self._lazy_pending = key
            QTimer.singleShot(40, lambda k=key: self._build_deferred_page(k))
        else:
            self._bind_page(key)

    def _chip(self, key: str) -> QFrame:
        c = QFrame()
        c.setObjectName("pathChip")
        c.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        c.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(c)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(2)
        k = QLabel(key); k.setObjectName("chipKey")
        v = QLabel("—"); v.setObjectName("chipVal")
        v.setTextInteractionFlags(Qt.TextInteractionFlags.TextSelectableByMouse)
        lay.addWidget(k); lay.addWidget(v)
        c._value = v  # type: ignore[attr-defined]
        return c

    def _rail(self) -> QWidget:
        rail = QFrame()
        rail.setObjectName("railPanel")
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rail.setFixedWidth(240)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        # ★ 单颗电源按钮：未运行显示「启动服务器」（Enter），运行中自动切换为「关闭服务器」
        self.btn_power = RailActionButton("启动服务器", "play", variant="primary", hint="Enter")
        lay.addWidget(self.btn_power)

        p = Panel("服务器状态", icon="pulse")
        lay.addWidget(p, 0)
        self.st_state = QLabel("● 已停止")
        self.st_state.setFont(T.disp_font(11, True))
        p.body.addWidget(self.st_state)
        self.st_env = _stat("环境", "—", p)
        self.st_map = _stat("当前地图", "—", p)
        self.st_map.setWordWrap(True)
        self.st_map.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.st_profiles = _stat("当前模组配置", "—", p)
        # 长地图名/长文件夹名换行显示完整，不要被省略号截断
        for _lbl in (self.st_map, self.st_profiles):
            _lbl.setWordWrap(True)
            _lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.st_preset = _stat("当前预设", "—", p)
        self.st_mods = _stat("挂载模组", "—", p)
        self.st_smods = _stat("服务端模组", "—", p)
        self.st_pid = _stat("PID", "—", p)
        self.st_map.setProperty("accent", True)   # 唯一强调读数：当前地图
        lay.addStretch(1)
        # ★ 左下「下一步」提示框已去掉（占地方），左栏底部留空。
        self.rail_panel = rail
        return rail

    def _dir_map(self) -> dict[str, Path]:
        """目录页的 5 个固定目录（标签固定，路径按当前设置/覆盖实时解析）。

        * root     服务端根目录：始终 = 第一步选择的服务器根目录（含 DayZServer_x64.exe）
        * mods     模组目录（独立模式在软件创建的 DAYZ_start 内）
        * profiles 模组存档目录（A_Profiles）
        * cfg      CFG设置目录：当前生效 CFG 文件所在目录（跟随设置里「覆盖 CFG 路径」）
        * map      地图目录（按 CFG 的 template 解析到 mpmissions/<template>）
        """
        return {
            "root": self.ws.server_root,
            "mods": self.ws.mods_dir,
            "profiles": self.ws.profiles_dir,
            "cfg": self.ws.cfg_path.parent,
            "map": core.map_dir(self.ws),
        }

    def _open_dir_row(self, key: str) -> None:
        target = self._dir_map().get(key)
        if target is None:
            return
        if not target.is_dir():
            self.log(f"目录不存在：{target}", "warn")
            if key == "map" and self.ws.missions_dir.is_dir():
                _open_dir(self.ws.missions_dir)
            return
        self.log(f"打开目录：{target}", "dim")
        _open_dir(target)

    def _mods_page(self) -> QWidget:
        """模组管理页：左「模组」（宽，模组名 + 备注栏 + 右键操作）→ 右「预设」（窄）。

        * 左侧模组表：当前选中预设的模组清单；每行 = 模组名 + 备注输入框（直接输入即存）。
          右键模组：设为仅服务端 / 取消仅服务端、删除该模组；右键空白：新增模组。
          所有增删改都同步写回预设（presets_v2.json）。
        * 右侧预设表：单击选中（左侧模组清单随之更替）；右键删除（Shift 连选 / Ctrl 多选可批量删）；
          双击空白处或空白处右键 = 添加预设（选 .html）。
        * 左侧底部按钮：「创建链接」（点一下才真正挂载/替换链接）、「拆除全部链接」。
        """
        w = QWidget()
        root = QHBoxLayout(w)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- 左侧主栏：模组（放大的主区域）----
        left = QVBoxLayout(); left.setSpacing(8)
        p1 = Panel("模组", "当前预设的模组 · Shift/Ctrl 多选 · 右键批量编辑/删除 · 空白处右键或点「添加模组」", icon="box")
        # 列标题：模组 | 备注
        hdr = QWidget()
        hdr.setObjectName("modColHeader")
        hdr.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QHBoxLayout(hdr); hl.setContentsMargins(8, 4, 8, 2); hl.setSpacing(10)
        h_name = QLabel("模组"); h_name.setObjectName("modColHead"); h_name.setFixedWidth(MOD_NAME_COL_W)
        h_note = QLabel("备注（双击编辑）"); h_note.setObjectName("modColHead")
        hl.addWidget(h_name); hl.addWidget(h_note, 1)
        p1.body.addWidget(hdr)

        self.list_preset = QListWidget(); self.list_preset.setObjectName("modList")
        self.list_preset.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_preset.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_preset.customContextMenuRequested.connect(self._on_mod_context_menu)
        self.list_preset.setItemDelegate(_WidgetRowDelegate(self.list_preset))
        # Delete 键批量删除所选模组（键盘事件到达 QListWidget 本身，装在其上监听）
        self.list_preset.installEventFilter(self)
        # 双击备注框区域进入编辑（只读备注框鼠标穿透，双击事件落到 viewport 上）
        self._mod_viewport = self.list_preset.viewport()
        self._mod_viewport.installEventFilter(self)
        try:
            self.list_preset.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.list_preset.setTextElideMode(Qt.TextElideMode.ElideRight)
            self.list_preset.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
            self.list_preset.setSpacing(0)
        except Exception:
            pass
        self.list_preset.setToolTip(
            "单击选中模组；按住 Shift 连选、按住 Ctrl 逐个多选；\n"
            "选中后右键 = 批量设为/取消仅服务端、批量编辑备注、批量删除；\n"
            "选中后按 Delete 键 = 批量从预设删除\n"
            "斜体占位行 / 空白处右键 = 新增模组"
        )
        p1.body.addWidget(self.list_preset, 1)
        bar1 = QHBoxLayout(); bar1.setSpacing(8)
        bar1.setContentsMargins(0, 8, 0, 0)
        self.btn_add_mod = _btn("添加模组"); self.btn_add_mod.clicked.connect(self._add_mods_dialog)
        self.btn_add_mod.setToolTip("从主模组源 / 自定义模组源里勾选 @ 模组加入当前预设")
        self.btn_link = _btn("创建链接", "primary"); self.btn_link.clicked.connect(self._link_preset)
        self.btn_link.setToolTip("按当前选中预设，在模组目录创建/替换链接（只建链接，不复制文件）")
        b_unmount = _btn("拆除全部链接"); b_unmount.clicked.connect(self._unmount_all)
        self.btn_add_mod.setFixedHeight(32); self.btn_link.setFixedHeight(32); b_unmount.setFixedHeight(32)
        self.btn_unmount = b_unmount
        bar1.addWidget(self.btn_add_mod); bar1.addWidget(self.btn_link, 1); bar1.addWidget(b_unmount)
        p1.body.addLayout(bar1)
        left.addWidget(p1, 1)

        self.banner = QFrame(); self.banner.setObjectName("banner"); self.banner.setVisible(False)
        bl = QHBoxLayout(self.banner); bl.setContentsMargins(10, 5, 8, 5)
        self.banner_text = QLabel(""); self.banner_text.setObjectName("bannerText")
        bl.addWidget(self.banner_text, 1)
        left.addWidget(self.banner)
        root.addLayout(left, 4)

        # ---- 右侧窄栏：预设表 ----
        right = QVBoxLayout(); right.setSpacing(8)
        p0 = Panel("预设", "单击切换", icon="layers")
        self.list_presets = QListWidget(); self.list_presets.setObjectName("presetList")
        self.list_presets.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list_presets.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_presets.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_presets.itemSelectionChanged.connect(self._sync_action_states)
        try:
            self.list_presets.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.list_presets.setTextElideMode(Qt.TextElideMode.ElideRight)
        except Exception:
            pass
        self.list_presets.itemClicked.connect(self._on_preset_clicked)
        self.list_presets.itemDoubleClicked.connect(self._on_preset_dblclicked)
        self.list_presets.customContextMenuRequested.connect(self._on_preset_context_menu)
        # 双击空白处 = 添加预设（QListWidget 对空白区域不发 itemDoubleClicked，装到 viewport 上监听）
        self._preset_viewport = self.list_presets.viewport()
        self._preset_viewport.installEventFilter(self)
        self.list_presets.setToolTip(
            "单击选中预设（左侧显示其模组）\n双击预设行 = 立即创建链接挂载\n"
            "双击空白处 / 空白处右键 = 添加预设（选 .html）\n"
            "Shift 连选、Ctrl 多选后，右键 → 删除所选预设"
        )
        p0.body.addWidget(self.list_presets, 1)
        # 预设只是辅助切换栏：给宽度封顶，窗口拉大时额外空间都留给左侧模组表
        p0.setMinimumWidth(190)
        p0.setMaximumWidth(230)
        right.addWidget(p0, 1)
        root.addLayout(right, 1)
        return w

    # ---------- 模组行（模组名 + 备注输入框）----------
    def _make_mod_row(self, mod: str, server_only: bool) -> QWidget:
        row = QWidget()
        row.setObjectName("modRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row.setFixedHeight(MOD_ROW_H)
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 0, 8, 0)
        h.setSpacing(10)
        suffix = "（仅服务端）" if server_only else ""
        full = mod + suffix
        nm = QLabel()
        nm.setObjectName("modNameServer" if server_only else "modName")
        nm.setFixedSize(MOD_NAME_COL_W, MOD_ROW_H - 4)
        nm.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        nm.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        try:
            from PySide6.QtGui import QFontMetrics
            fm = QFontMetrics(nm.font())
            # 留 8px 余量，避免贴边被裁
            nm.setText(fm.elidedText(full, Qt.TextElideMode.ElideRight, MOD_NAME_COL_W - 8))
        except Exception:
            nm.setText(full)
        nm.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        nm.setToolTip(
            full + ("\n仅服务端：只链接到服务端模组目录（-serverMod=），不进客户端模组目录"
                    if server_only else "\n客户端模组（-mod=）；右键可设为仅服务端或删除")
        )
        ed = ModNoteEdit(self.mod_notes.get(mod))
        ed.setPlaceholderText("双击添加备注…")
        ed.setFixedHeight(MOD_ROW_H - 6)
        ed.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        ed.editingFinished.connect(lambda m=mod, e=ed: self._save_mod_note(m, e))
        h.addWidget(nm, 0, Qt.AlignmentFlag.AlignVCenter)
        h.addWidget(ed, 1, Qt.AlignmentFlag.AlignVCenter)
        row.mod_name = mod  # type: ignore[attr-defined]
        row.note_edit = ed  # type: ignore[attr-defined]
        row.name_label = nm  # type: ignore[attr-defined]
        return row

    def _add_mod_row(self, mod: str, server_only: bool) -> None:
        row = self._make_mod_row(mod, server_only)
        # item 文本保留（导出/测试读取用）；文字不实际绘制，见 _WidgetRowDelegate
        item = QListWidgetItem(mod + ("（仅服务端）" if server_only else ""))
        item.setData(Qt.ItemDataRole.UserRole, mod)
        item.setData(Qt.ItemDataRole.UserRole + 1, bool(server_only))
        if server_only:
            item.setForeground(T_qcolor(T.INFO))
        try:
            vw = max(120, self.list_preset.viewport().width() - 2)
        except Exception:
            vw = 0
        item.setSizeHint(QSize(vw, MOD_ROW_H + 2))
        self.list_preset.addItem(item)
        self.list_preset.setItemWidget(item, row)

    def _preset_mod_rows(self, p: "core.Preset") -> list[tuple[str, bool]]:
        """预设的模组清单：[(模组目录名, 是否仅服务端)]；客户端在前，仅服务端在后。"""
        smods = p.normalized_server_mods()
        smod_set = set(smods)
        rows = [(m, False) for m in p.normalized_mods() if m not in smod_set]
        rows += [(m, True) for m in smods]
        return rows

    def _save_mod_note(self, mod: str, edit) -> None:
        old = self.mod_notes.get(mod)
        txt = edit.text().strip()
        if txt == old:
            return
        self.mod_notes.set(mod, txt)
        if txt:
            self.log(f"已保存备注：{mod} — {txt}", "ok")
        else:
            self.log(f"已清除备注：{mod}", "dim")

    # ---------- 模组右键菜单：支持 Shift/Ctrl 多选后批量编辑 / 批量删除（全部同步回预设）----------
    def _selected_mod_items(self) -> list[tuple[str, bool]]:
        """模组表当前选中的 [(模组名, 是否仅服务端)]，按列表显示顺序；占位行自动忽略。"""
        picked: dict[str, bool] = {}
        for it in self.list_preset.selectedItems():
            nm = it.data(Qt.ItemDataRole.UserRole)
            if nm:
                picked[str(nm)] = bool(it.data(Qt.ItemDataRole.UserRole + 1))
        if not picked:
            return []
        order: list[str] = []
        for i in range(self.list_preset.count()):
            nm = self.list_preset.item(i).data(Qt.ItemDataRole.UserRole)
            if nm and str(nm) in picked and str(nm) not in order:
                order.append(str(nm))
        return [(m, picked[m]) for m in order]

    def _select_mods(self, mods: list[str]) -> None:
        """刷新后把选择恢复到指定模组（批量操作后保持多选，方便继续操作）。"""
        want = {str(m) for m in mods if m}
        if not want:
            return
        self.list_preset.blockSignals(True)
        try:
            last = None
            for i in range(self.list_preset.count()):
                it = self.list_preset.item(i)
                nm = it.data(Qt.ItemDataRole.UserRole)
                if nm and str(nm) in want:
                    it.setSelected(True)
                    last = it
            if last is not None:
                self.list_preset.setCurrentItem(last, QItemSelectionModel.SelectionFlag.NoUpdate)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.list_preset.blockSignals(False)

    def _on_mod_context_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        item = self.list_preset.itemAt(pos)
        menu = QMenu(self)
        if item is None or not item.data(Qt.ItemDataRole.UserRole):
            act_add = menu.addAction("新增模组…")
            act_add.setToolTip("从模组源里选 @ 模组加入当前预设")
            chosen = menu.exec(self.list_preset.viewport().mapToGlobal(pos))
            if chosen is act_add:
                self._add_mods_dialog()
            return
        # 右键点在未选中的行上：只选中这一行（避免误操作其它已选）；点在已选区域内保留多选
        if not item.isSelected():
            self.list_preset.clearSelection()
            item.setSelected(True)
            self.list_preset.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
        pairs = self._selected_mod_items()
        if not pairs:
            return
        mods = [m for m, _ in pairs]
        n = len(mods)
        n_server = sum(1 for _, so in pairs if so)
        acts = {}

        def add(key: str, text: str, tip: str = ""):
            a = menu.addAction(text)
            if tip:
                a.setToolTip(tip)
            acts[a] = key
            return a

        if n == 1:
            mod, server_only = pairs[0]
            if server_only:
                add("unserver", "取消「仅服务端」（改回客户端模组）")
            else:
                add("server", "设为仅服务端（只在服务端加载）")
            add("note", "编辑备注…")
            add("add", "新增模组…")
            menu.addSeparator()
            add("del", "从预设删除该模组")
        else:
            if n_server < n:
                add("server", f"所选 {n} 个设为仅服务端（只在服务端加载）")
            if n_server:
                add("unserver", f"所选 {n_server} 个取消「仅服务端」（改回客户端）")
            add("note", f"批量编辑备注（所选 {n} 个）…")
            add("add", "新增模组…")
            menu.addSeparator()
            add("del", f"从预设删除所选 {n} 个模组…")
        chosen = menu.exec(self.list_preset.viewport().mapToGlobal(pos))
        act = acts.get(chosen)
        if act == "server":
            self._set_mods_server_only(mods, True)
        elif act == "unserver":
            self._set_mods_server_only(mods, False)
        elif act == "note":
            self._edit_mods_note(mods)
        elif act == "add":
            self._add_mods_dialog()
        elif act == "del":
            self._remove_mods_from_preset(mods)

    def _set_mods_server_only(self, mods: list[str], flag: bool) -> None:
        """批量把模组设为 / 取消「仅服务端」，一次写回当前预设并保持选择。"""
        p = self._current_preset()
        if p is None:
            self.log("请先选择或添加预设，再标记服务端模组", "warn")
            return
        want = [m for m in dict.fromkeys(mods) if m]
        if not want:
            return
        cur_mods = p.normalized_mods()
        cur_smods = p.normalized_server_mods()
        changed: list[str] = []
        if flag:
            for m in want:
                if m not in cur_smods or m in cur_mods:
                    changed.append(m)
                cur_mods = [x for x in cur_mods if x != m]
                if m not in cur_smods:
                    cur_smods.append(m)
        else:
            for m in want:
                if m in cur_smods:
                    changed.append(m)
                cur_smods = [x for x in cur_smods if x != m]
                if m not in cur_mods:
                    cur_mods.append(m)
        if not changed:
            self.log("所选模组已经" + ("是「仅服务端」" if flag else "是客户端模组"), "dim")
            return
        self.store.upsert(p.name, cur_mods, cur_smods)
        self._refresh_preset(select=want)
        self._sync_action_states()
        if len(want) == 1:
            m = want[0]
            msg = (f"已设为「仅服务端」：{m}（已同步预设「{p.name}」，重新创建链接/启动后生效）" if flag
                   else f"已取消「仅服务端」：{m} → 改回客户端模组（已同步预设「{p.name}」）")
        else:
            msg = (f"已将所选 {len(changed)} 个模组设为「仅服务端」（已同步预设「{p.name}」，重新创建链接/启动后生效）"
                   if flag else
                   f"已取消所选 {len(changed)} 个模组的「仅服务端」（改回客户端模组，已同步预设「{p.name}」）")
        self.log(msg, "ok")

    def _edit_mods_note(self, mods: list[str]) -> None:
        """批量编辑备注：为所选模组写入同一条备注（留空 = 清除备注）。"""
        want = [m for m in dict.fromkeys(mods) if m]
        if not want:
            return
        if len(want) == 1:
            self._edit_mod_note(want[0])
            return
        old_vals = {self.mod_notes.get(m) for m in want}
        cur = old_vals.pop() if len(old_vals) == 1 else ""
        label = (f"为所选 {len(want)} 个模组设置同一条备注：\n{', '.join(want)}\n\n"
                 + ("（原备注不一致，已留空）" if cur == "" else "（留空 = 清除全部备注）"))
        txt, ok = QInputDialog.getText(self, f"批量编辑备注（{len(want)} 个模组）", label, text=cur)
        if not ok:
            return
        txt = txt.strip()
        for m in want:
            self.mod_notes.set(m, txt)
        self._refresh_preset(select=want)
        self._sync_action_states()
        self.log((f"已为 {len(want)} 个模组设置备注：{txt}" if txt
                  else f"已清除 {len(want)} 个模组的备注"), "ok" if txt else "dim")

    def _remove_mods_from_preset(self, mods: list[str], confirm: bool = True) -> None:
        """从当前预设批量删除模组（默认弹确认；只改预设，不动模组文件）。"""
        p = self._current_preset()
        if p is None:
            return
        want = [m for m in dict.fromkeys(mods) if m]
        if not want:
            return
        if confirm:
            if len(want) == 1:
                msg = (f"从预设「{p.name}」删除模组 {want[0]}？\n"
                       "（只改预设，不动模组文件；已建链接点「创建链接」后同步拆除）")
            else:
                shown = "、".join(want[:6]) + ("…" if len(want) > 6 else "")
                msg = (f"从预设「{p.name}」删除所选 {len(want)} 个模组？\n{shown}\n"
                       "（只改预设，不动模组文件；已建链接点「创建链接」后同步拆除）")
            if QMessageBox.question(self, "删除模组", msg) != QMessageBox.StandardButton.Yes:
                return
        dead = set(want)
        mods_l = [m for m in p.normalized_mods() if m not in dead]
        smods_l = [m for m in p.normalized_server_mods() if m not in dead]
        self.store.upsert(p.name, mods_l, smods_l)
        self._refresh_preset()
        self._build_preset_items()
        self._sync_action_states()
        shown = "、".join(want[:6]) + ("…" if len(want) > 6 else "")
        self.log(f"已从预设「{p.name}」删除 {len(want)} 个模组：{shown}（已同步预设；已建链接点「创建链接」后同步拆除）",
                 "ok")

    def _delete_selected_mods(self) -> None:
        """Delete 键：批量删除当前选中的模组（带确认）。"""
        pairs = self._selected_mod_items()
        if not pairs:
            return
        self._remove_mods_from_preset([m for m, _ in pairs])

    def _toggle_server_only(self, mod: str) -> None:
        """把模组在「客户端」与「仅服务端」之间切换，并写回当前预设。"""
        p = self._current_preset()
        if p is None:
            self.log("请先选择或添加预设，再标记服务端模组", "warn")
            return
        mods = p.normalized_mods()
        smods = p.normalized_server_mods()
        if mod in smods:
            smods = [m for m in smods if m != mod]
            if mod not in mods:
                mods.append(mod)
            msg = f"已取消「仅服务端」：{mod} → 改回客户端模组（已同步预设「{p.name}」）"
        else:
            mods = [m for m in mods if m != mod]
            if mod not in smods:
                smods.append(mod)
            msg = f"已设为「仅服务端」：{mod}（已同步预设「{p.name}」，重新创建链接/启动后生效）"
        self.store.upsert(p.name, mods, smods)
        self._refresh_preset()
        self.log(msg, "ok")

    def _remove_mod_from_preset(self, mod: str) -> None:
        p = self._current_preset()
        if p is None:
            return
        mods = [m for m in p.normalized_mods() if m != mod]
        smods = [m for m in p.normalized_server_mods() if m != mod]
        self.store.upsert(p.name, mods, smods)
        self._refresh_preset()
        self._build_preset_items()
        self.log(f"已从预设「{p.name}」删除模组：{mod}（已同步预设；已建链接点「创建链接」后同步拆除）", "ok")

    def _edit_mod_note(self, mod: str) -> None:
        txt, ok = QInputDialog.getText(self, "编辑备注", f"{mod} 的备注：", text=self.mod_notes.get(mod))
        if not ok:
            return
        self.mod_notes.set(mod, txt)
        self._refresh_preset()
        self.log(f"已保存备注：{mod}" if txt.strip() else f"已清除备注：{mod}",
                 "ok" if txt.strip() else "dim")

    def _add_mods_dialog(self) -> None:
        """右键空白处「新增模组」：从模组源（主源 / 自定义源）里挑模组加入当前预设。"""
        p = self._current_preset()
        if p is None:
            self.log("请先选择或添加预设，再新增模组", "warn")
            return
        existing = list(p.normalized_mods()) + list(p.normalized_server_mods())
        repos = [r for r in self.repos if r.is_dir()]
        if not repos:
            QMessageBox.warning(
                self, "还没设置模组源",
                "请先在顶栏「⚙ 设置」里指定模组源目录（存放 @XXX 模组的文件夹），"
                "或在首次设置向导里填写；需要第二个位置时再填「自定义模组源（选填）」。",
            )
            return
        dlg = AddModsDialog(repos, existing, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        picked = dlg.chosen()
        if not picked:
            self.log("没有勾选要新增的模组", "warn")
            return
        self._add_mods_to_current(picked)

    def _add_mods_to_current(self, picked: list[str]) -> None:
        """把选中的模组名加入当前预设（客户端模组），并同步写回预设文件。"""
        p = self._current_preset()
        if p is None:
            self.log("请先选择或添加预设，再新增模组", "warn")
            return
        mods = p.normalized_mods()
        smods = p.normalized_server_mods()
        have = set(mods) | set(smods)
        added = [m for m in picked if m and m not in have]
        if not added:
            return
        mods += added
        self.store.upsert(p.name, mods, smods)
        self._build_preset_items()
        self._refresh_preset()
        self.log(f"已向预设「{p.name}」新增 {len(added)} 个模组：{', '.join(added)}（点「创建链接」生效）", "ok")


    # ---------- 信号 ----------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent
        if obj is getattr(self, "env_badge", None) and event.type() == QEvent.Type.MouseButtonRelease:
            if self.ws.valid:
                self._refresh_env()
            else:
                self._settings_dialog()
            return True
        # 预设表 viewport：双击空白区域 = 添加预设（itemDoubleClicked 不会为空白处发出）
        if obj is getattr(self, "_preset_viewport", None) and event.type() == QEvent.Type.MouseButtonDblClick:
            try:
                pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
                if self.list_presets.itemAt(pos) is None:
                    self._add_preset()
                    return True
            except Exception:  # noqa: BLE001
                pass
        # 模组表 viewport：双击某行的备注框区域 = 进入备注编辑
        if obj is getattr(self, "_mod_viewport", None) and event.type() == QEvent.Type.MouseButtonDblClick:
            try:
                pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
                item = self.list_preset.itemAt(pos)
                row = self.list_preset.itemWidget(item) if item is not None else None
                ed = getattr(row, "note_edit", None) if row is not None else None
                if ed is not None:
                    tl = ed.mapTo(self._mod_viewport, QPoint(0, 0))
                    rect = QRect(tl, ed.size())
                    if rect.contains(pos):
                        self.list_preset.setCurrentItem(item)
                        ed.begin_edit()
                        return True
            except Exception:  # noqa: BLE001
                pass
        # 模组表：Delete 键 = 批量删除所选模组
        if obj is getattr(self, "list_preset", None) and event.type() == QEvent.Type.KeyPress:
            try:
                if event.key() == Qt.Key.Key_Delete and self._selected_mod_items():
                    self._delete_selected_mods()
                    return True
            except Exception:  # noqa: BLE001
                pass
        return super().eventFilter(obj, event)

    def _wire(self) -> None:
        self.btn_power.clicked.connect(self._toggle_server)

        # ---- 快捷键----
        from PySide6.QtGui import QKeySequence, QShortcut
        def sc(key: str, slot) -> None:
            s = QShortcut(QKeySequence(key), self)
            s.activated.connect(slot)
        sc("Ctrl+S", lambda: (self.settings.save(), self.log("配置已保存 (Ctrl+S)", "ok")))
        sc("F5", self._refresh)
        sc("Ctrl+L", lambda: self.log_view.clear())
        sc("Ctrl+1", lambda: self._select_func("mods"))
        sc("Ctrl+2", lambda: self._select_func("cfg"))
        sc("Ctrl+3", lambda: self._select_func("logs"))
        sc("Ctrl+4", lambda: self._select_func("map"))
        self.btn_power.setToolTip("启动服务器（Enter）")
        QShortcut(QKeySequence("Return"), self).activated.connect(
            lambda: self._start() if self.stack.currentIndex() == 0 else None
        )

    def log(self, text: str, level: str = "info") -> None:
        self.log_view.log(text, level)

    def _feedback(self, text: str, level: str) -> None:  # 兼容旧调用点（提示框已去掉）
        return

    def _update_guide(self) -> None:  # 兼容旧调用点（提示框已去掉）
        return

    def _set_guide_state(self, state: str) -> None:  # 兼容旧调用点（提示框已去掉）
        return

    # ---------- 首次 ----------
    def _first_run(self) -> None:
        wiz = ModeWizard(self.settings, self)
        if wiz.exec() == QDialog.DialogCode.Accepted:
            self._refresh()
            self.log("首次设置完成", "ok")
            # 零配置：若服务器旁已有整合包启动器的 launcher_config.json，
            # 自动导入为初始预设，用户打开即可「选预设→启动」。
            self._auto_import_launcher()

    def _auto_import_launcher(self) -> None:
        if self.store.names():
            return  # 已有预设，不打扰
        guesses = [
            self.ws.server_root.parent / "data" / "launcher_config.json",
            self.ws.server_root.parent / "launcher_config.json",
            self.ws.server_root / "launcher_config.json",
        ]
        for g in guesses:
            if g.is_file():
                p = self.store.import_launcher_json(g, name="默认预设")
                if p:
                    self.settings.set("active_preset", p.name)
                    self.settings.save()
                    self._refresh()
                    self.log(f"已自动导入预设「{p.name}」：{len(p.mods)} 客户端 / {len(p.server_mods)} 服务端模组", "ok")
                    return

    # ---------- 刷新 ----------
    def _refresh(self) -> None:
        self.settings = core.Settings(self.data_dir)
        self.ws = core.build_workspace(self.settings)
        self._migrate_manual_server_mods()
        # 模组源：主模组源 + 自定义模组源（选填，主源找不到的模组到这里按同名文件夹兜底）
        self.repos = core.mod_repos(self.settings)
        self.repo = self.repos[0]
        self.repo_custom = self.repos[1] if len(self.repos) > 1 else None
        ok = self.ws.valid
        # 状态栏「目录位置」：显示实际路径，tooltip 给全路径
        dir_map = self._dir_map()
        for key, lbl in self._dir_rows.items():
            path = dir_map[key]
            lbl.setText(_wrap_path_text(path))
            lbl.setToolTip(str(path))
        # 顶栏状态
        self.env_badge.setText("● 就绪" if ok else "● 未就绪")
        self.env_badge.setStyleSheet(f"color:{T.OK if ok else T.WARN};")
        self.env_badge.setToolTip("环境就绪：点击更新" if ok else "环境未就绪：点击打开设置")
        msgs = list(self.ws.problems) + list(getattr(self.ws, "notices", None) or [])
        if msgs:
            if not ok:
                tail = "　→ 到顶栏「⚙ 设置」里指定"
            else:
                tail = "　→ 请把地图任务放进服务器 mpmissions，或在「更换地图」/设置里指定地图目录"
            self.banner_text.setText("⚠ " + "；".join(msgs) + tail)
            self.banner.setVisible(True)
        else:
            self.banner.setVisible(False)

        # 预设表：列出所有已添加/保存的预设，标记已链接项并选中当前选中项
        self._build_preset_items()
        self._refresh_preset()
        pm = getattr(self, "page_map", None)
        if pm is not None:
            pm.refresh_list(keep=pm._selected_map())
        pd = getattr(self, "page_dirs", None)
        if pd is not None:
            pd.refresh()
        pv = getattr(self, "page_vpp", None)
        if pv is not None:
            pv.bind(self.ws)
        self._status_tick()
        self._update_guide()
        # ★ 启动/手动刷新只刷新标签，不把磁盘现状回写进备份（备份只在「软件写配置」后同步）
        self._refresh_snapshot_labels(sync=False)

    def _build_preset_items(self) -> None:
        """重建预设表：● 已链接 / ○ 未链接；保持选中 active_preset。"""
        active = str(self.settings.get("active_preset", "") or "")
        linked = self._linked_preset_name()
        names = self.store.names()
        self.list_presets.blockSignals(True)
        self.list_presets.clear()
        sel_item = None
        for nm in names:
            pr = self.store.get(nm)
            # 同一个模组可能同时列在 mods / server_mods（按仅服务端处理），按行统计避免重复计数
            rows = self._preset_mod_rows(pr) if pr else []
            server_n = sum(1 for _, so in rows if so)
            client_n = len(rows) - server_n
            cnt = len(rows)
            is_linked = nm == linked
            it = QListWidgetItem(
                f"{'●' if is_linked else '○'} {nm} · {cnt} 个"
            )
            it.setData(Qt.ItemDataRole.UserRole, nm)
            it.setToolTip(
                f"预设「{nm}」：{client_n} 个客户端模组 + {server_n} 个仅服务端模组；"
                + ("当前模组目录即按此预设链接" if is_linked else "点击选中 → 左侧查看模组 → 点「创建链接」挂载")
            )
            if is_linked:
                it.setForeground(T_qcolor(T.OK))
            self.list_presets.addItem(it)
            if nm == active:
                sel_item = it
        if sel_item is not None:
            self.list_presets.setCurrentItem(sel_item)
        if not names:
            self.list_presets.addItem(_muted_item("（还没有预设：双击空白处添加 .html 预设）"))
        self.list_presets.blockSignals(False)

    def _linked_preset_name(self) -> str:
        """当前模组目录里的链接是按哪个预设创建的（空=尚未通过「创建链接」挂载过）。"""
        return str(self.settings.get("linked_preset", "") or "")

    # ---------- 服务端模组（已并入预设：预设里标为「仅服务端」的模组）----------
    def _server_only_mods(self) -> list[str]:
        """当前预设里标记为「仅服务端」的模组名（启动走 -serverMod=，不进客户端模组目录）。"""
        p = self._current_preset()
        return p.normalized_server_mods() if p is not None else []

    def _manual_server_mods(self) -> list[str]:
        """兼容旧调用名 = 当前预设的「仅服务端」模组。"""
        return self._server_only_mods()

    def _save_manual_server_mods(self, names: list[str]) -> None:
        """兼容旧接口/测试：把名单作为「仅服务端」写入所有预设（旧版全局手动服务端模组语义）。"""
        want = core.Preset.norm_list(names)
        want_set = set(want)
        for nm in self.store.names():
            p = self.store.get(nm)
            if p is None:
                continue
            mods = [m for m in p.normalized_mods() if m not in want_set]
            self.store.upsert(nm, mods, want)
        if not self.store.names():
            self.settings.set("manual_server_mods", want)
            self.settings.save()
        if hasattr(self, "list_preset"):
            self._refresh_preset()

    def _migrate_manual_server_mods(self) -> None:
        """旧版「服务端模组」是全局手动名单（settings.manual_server_mods）：升级后并入每个预设的
        「仅服务端」列表，保持旧行为（切预设仍保留这些模组），并清空旧键。"""
        raw = self.settings.get("manual_server_mods")
        if raw is None:
            return
        names = core.Preset.norm_list(raw)
        if names:
            name_set = set(names)
            for nm in self.store.names():
                p = self.store.get(nm)
                if p is None:
                    continue
                smods = p.normalized_server_mods()
                for n in names:
                    if n not in smods:
                        smods.append(n)
                mods = [m for m in p.normalized_mods() if m not in name_set]
                self.store.upsert(nm, mods, smods)
        self.settings.set("manual_server_mods", [])
        self.settings.save()

    def _selected_preset_name(self) -> str:
        """当前选中的预设名：优先预设表选中行，其次激活预设设置。"""
        lst = getattr(self, "list_presets", None)
        if lst is not None:
            it = lst.currentItem()
            if it is not None:
                try:
                    nm = it.data(Qt.ItemDataRole.UserRole)
                except Exception:
                    nm = None
                if nm:
                    return str(nm)
        return str(self.settings.get("active_preset", "") or "")

    def _on_preset_clicked(self, item) -> None:
        """在预设表点一行：只选中预设 → 右侧模组清单随之更替；不自动链接。

        真正挂载/替换链接由右侧「创建链接」按钮执行（便于先预览再决定）。
        """
        if item is None:
            return
        if self.list_presets.currentItem() is not item:
            self.list_presets.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
        name = item.data(Qt.ItemDataRole.UserRole) or item.text()
        name = str(name or "").strip()
        p = self.store.get(name)
        if not p:
            return
        if not self.ws.valid:
            self.log("服务器目录未就绪，先完成设置再切换预设", "error")
            return
        self.settings.set("active_preset", name); self.settings.save()
        self._refresh_preset()
        self._status_tick()
        self._update_guide()
        n = len(p.normalized_mods())
        if name == self._linked_preset_name():
            self.log(f"已选中预设「{name}」（{n} 个模组，已链接）", "dim")
        else:
            self.log(f"已选中预设「{name}」：{n} 个模组（未链接），点「创建链接」挂载", "info")

    def _selected_preset_names(self) -> list[str]:
        """预设表里当前选中的所有预设名（按列表顺序；占位行无 UserRole 会被忽略）。"""
        names: list[str] = []
        for it in self.list_presets.selectedItems():
            nm = it.data(Qt.ItemDataRole.UserRole)
            if nm:
                names.append(str(nm))
        return names

    def _on_preset_context_menu(self, pos) -> None:
        """预设表右键：点上 = 删除（可 Shift 连选 / Ctrl 多选后批量删除）；点空白 = 添加预设。"""
        from PySide6.QtWidgets import QMenu
        item = self.list_presets.itemAt(pos)
        menu = QMenu(self)
        if item is None or not (item.data(Qt.ItemDataRole.UserRole)):
            act_add = menu.addAction("添加预设…（选择 .html）")
            act_add.setToolTip("双击空白处也可以添加预设")
            chosen = menu.exec(self.list_presets.viewport().mapToGlobal(pos))
            if chosen is act_add:
                self._add_preset()
            return
        # 右键点在未选中的行上：先只选中这一行，避免误删其它已选预设
        if not item.isSelected():
            self.list_presets.clearSelection()
            item.setSelected(True)
            self._on_preset_clicked(item)
        names = self._selected_preset_names()
        if not names:
            return
        if len(names) > 1:
            act_del = menu.addAction(f"删除所选 {len(names)} 个预设…")
        else:
            act_del = menu.addAction(f"删除预设「{names[0]}」…")
        act_del.setToolTip("只删预设条目，不动模组文件，也不拆已建链接")
        chosen = menu.exec(self.list_presets.viewport().mapToGlobal(pos))
        if chosen is act_del:
            self._delete_presets(names)

    def _on_preset_dblclicked(self, item) -> None:
        """双击预设行 = 选中并直接挂载（等同点「创建链接」）。"""
        if item is None or not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        self._on_preset_clicked(item)
        if self.btn_link.isEnabled():
            self._link_preset()

    def _link_preset(self) -> None:
        """右侧「创建链接」：按当前选中的预设重建模组目录链接（视为挂载）。"""
        if not self.ws.valid:
            self.log("服务器目录未就绪", "error")
            return
        p = self._current_preset()
        if p is None:
            self.log("请先在左侧「预设」表选择或添加一个预设", "warn")
            return
        n = len(p.normalized_mods())
        self.log(f"正在按预设「{p.name}」创建链接（{n} 个模组）…", "sys")
        self._mount_preset(p)

    def _refresh_preset(self, select: list[str] | None = None) -> None:
        """重建模组表；select 传模组名列表时刷新后恢复这些行的多选状态。"""
        self.list_preset.clear()
        name = self._selected_preset_name()
        p = self.store.get(name) if name else None
        if not p:
            self.list_preset.addItem(_muted_item("（无预设：双击右侧空白处添加一个 .html 预设）"))
        else:
            rows = self._preset_mod_rows(p)
            if not rows:
                self.list_preset.addItem(_muted_item("（该预设没有模组：点「添加模组」或空白处右键新增）"))
            for mod, server_only in rows:
                self._add_mod_row(mod, server_only)
        if select:
            self._select_mods(select)
        self._sync_action_states()

    def _sync_action_states(self) -> None:
        """按选中 / 挂载状态启用或置灰操作按钮，不用点了才提示。"""
        try:
            ws_ok = bool(self.ws.valid)
            preset_ok = bool(self._current_preset())
            links_n = len(core.links_in(self.ws.mods_dir)) if ws_ok else 0
            if hasattr(self, "btn_add_mod"):
                self.btn_add_mod.setEnabled(preset_ok)
            if hasattr(self, "btn_link"):
                self.btn_link.setEnabled(ws_ok and preset_ok)
            if hasattr(self, "btn_unmount"):
                slinks = len(core.links_in(self.ws.server_mods_dir)) if ws_ok else 0
                self.btn_unmount.setEnabled(ws_ok and (links_n + slinks) > 0)
        except Exception:  # noqa: BLE001
            pass

    def _toggle_server(self) -> None:
        """单颗电源按钮：运行中 → 关闭服务器；未运行 → 启动服务器。"""
        if core.running_pids():
            self._stop()
        else:
            self._start()

    def _sync_power_button(self, running: bool) -> None:
        """按运行状态切换左栏电源按钮形态：启动（骨白主按钮 + Enter）⇄ 关闭（砖红危险按钮）。"""
        btn = getattr(self, "btn_power", None)
        if btn is None:
            return
        if running:
            btn.set_state("关闭服务器", "stop", variant="danger", hint="")
            if btn.toolTip() != "关闭服务器":
                btn.setToolTip("关闭服务器")
        else:
            btn.set_state("启动服务器", "play", variant="primary", hint="Enter")
            if btn.toolTip() != "启动服务器（Enter）":
                btn.setToolTip("启动服务器（Enter）")

    def _status_tick(self) -> None:
        pids = core.running_pids()
        running = bool(pids)
        if getattr(self, "_last_running", None) != running:
            self._last_running = running
            self._update_guide()
        def _set(lbl, txt: str, tip: str | None = None) -> None:
            if lbl.text() != txt:
                lbl.setText(txt)
            if tip is not None and lbl.toolTip() != tip:
                lbl.setToolTip(tip)

        st_txt = "● 运行中" if pids else "● 已停止"
        _set(self.st_state, st_txt)
        self._sync_power_button(running)
        # 样式只在状态文本变化时重设：setStyleSheet 每次都会触发样式重算/重绘
        if getattr(self, "_st_state_txt", "") != st_txt:
            self._st_state_txt = st_txt
            self.st_state.setStyleSheet(f"color:{T.OK if pids else T.MUTED};")
        _set(self.st_env, "完整" if self.ws.valid else "待配置")
        cur_map = core.map_template(self.ws)
        # 显示完整地图名（含 dayzOffline. 前缀），面板窄时自动换行，不截断
        # 「dayzOffline.chernarusplus」在窄栏放不下：在 . 后插零宽空格让它按段换行，完整不截断
        map_show = cur_map.replace(".", ".\u200b") if cur_map else "—"
        _set(self.st_map, map_show,
             f"{cur_map}\n{core.map_dir(self.ws)}" if cur_map else str(core.map_dir(self.ws)))
        _set(self.st_profiles, self.ws.profiles_dir.name or str(self.ws.profiles_dir),
             str(self.ws.profiles_dir))
        _set(self.st_pid, ", ".join(map(str, pids)) if pids else "—")
        _set(self.st_mods, str(len(core.links_in(self.ws.mods_dir))))
        _set(self.st_smods, str(len(self._server_only_mods())))
        _set(self.st_preset, self._selected_preset_name() or "—")
        self._sync_action_states()

    def _unmount_all(self) -> None:
        if not self.ws.valid:
            self.log("服务器目录未就绪", "error")
            return
        if QMessageBox.question(self, "拆除全部链接",
                                "拆除模组挂载目录里的所有链接？（只拆链接，不动模组实体文件）") != QMessageBox.StandardButton.Yes:
            return
        r = core.unmount_all(self.ws)
        prev_linked = self._linked_preset_name()
        self.settings.set("linked_preset", ""); self.settings.save()
        self.log("拆除链接：" + r.summary(), "ok")
        map_name, mission, exp_dir = self._snap_paths()
        if map_name and mission is not None and not core.running_pids():
            try:
                res = self.snap_store.deactivate(map_name, mission, exp_dir=exp_dir)
                for ln in res.lines:
                    self.log(ln, "ok")
                for err in res.errors:
                    self.log(f"地图配置存档：{err}", "warn")
                self._refresh_snapshot_labels()
            except Exception as exc:  # noqa: BLE001
                self.log(f"地图配置存档还原失败：{exc}", "warn")
        else:
            self._ce_swap("", fallback_from=prev_linked)
        self._build_preset_items()
        self._refresh_preset()
        self._status_tick()
        self._update_guide()

    # ---------- 路径 ----------
    def _pick_server(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择服务器目录", str(self.settings.server_root or self.ws.server_root))
        if d:
            self.settings.set("server_root", d)
            self.settings.save()
            self._refresh()
            self.log(f"服务器目录：{d}", "ok")

    def _pick_repo(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择模组源（含 @XXX）", str(self.repo))
        if d:
            self.settings.set("mod_repo", d)
            self.settings.save()
            self._refresh()

    # ---------- 预设 ----------
    def _current_preset(self) -> core.Preset | None:
        name = self._selected_preset_name()
        return self.store.get(name) if name else None

    def _new_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "新建预设", "预设名称：")
        if ok and name.strip():
            p = self.store.upsert(name.strip(), [], [])
            self.settings.set("active_preset", p.name); self.settings.save()
            self._refresh(); self.log(f"已新建预设：{p.name}", "ok")

    def _save_preset_as(self) -> None:
        cur = self._selected_preset_name()
        name, ok = QInputDialog.getText(self, "另存预设", "新名称：", text=cur)
        if not ok or not name.strip():
            return
        mods, smods = [], []
        p = self._current_preset()
        if p:
            mods, smods = list(p.mods), list(p.server_mods)
        np = self.store.upsert(name.strip(), mods, smods)
        self.settings.set("active_preset", np.name); self.settings.save()
        self._refresh(); self.log(f"已保存预设：{np.name}", "ok")

    def _delete_presets(self, names: list[str]) -> None:
        """删除一个或多个预设（右键菜单入口；只删预设条目，不动模组文件、不拆链接）。"""
        names = [n for n in dict.fromkeys(str(x) for x in names if x)]
        if not names:
            return
        if len(names) == 1:
            msg = f"删除预设「{names[0]}」？（不动模组文件，也不拆已建链接）"
        else:
            shown = "、".join(f"「{n}」" for n in names[:6]) + ("…" if len(names) > 6 else "")
            msg = f"删除所选 {len(names)} 个预设：{shown}\n（不动模组文件，也不拆已建链接）"
        if QMessageBox.question(self, "删除预设", msg) != QMessageBox.StandardButton.Yes:
            return
        for n in names:
            self.store.delete(n)
        dead = set(names)
        if str(self.settings.get("active_preset", "") or "") in dead:
            remain = self.store.names()
            self.settings.set("active_preset", remain[0] if remain else "")
        if self._linked_preset_name() in dead:
            self.settings.set("linked_preset", "")
        self.settings.save()
        self.log("已删除预设：" + "、".join(names), "ok")
        self._refresh()

    def _delete_preset(self) -> None:
        """兼容旧调用：删除当前选中的预设。"""
        name = self._selected_preset_name()
        if name:
            self._delete_presets([name])

    def _add_preset(self) -> None:
        """「添加预设」：选 .html → 在模组源比对定位 → 预览确认 → 长期保存进预设表。

        只保存到预设列表并选中（右侧模组清单随之显示），不自动建链接；
        用户确认模组清单后点右侧「创建链接」才真正挂载。
        """
        path, _ = QFileDialog.getOpenFileName(self, "添加预设", "", "HTML 预设 (*.html *.htm);;启动器配置 (*.json)")
        if not path:
            return
        p = Path(path)
        # 兼容整合包 json
        if p.suffix.lower() == ".json":
            preset = self.store.import_launcher_json(p)
            if not preset:
                self.log("预设读取失败", "error")
                return
            self.settings.set("active_preset", preset.name)
            if self._linked_preset_name() == preset.name:
                self.settings.set("linked_preset", "")
            self.settings.save()
            self._refresh()
            self.log(f"已添加预设「{preset.name}」：{len(preset.normalized_mods())} 个模组，点「创建链接」挂载", "ok")
            return
        # DayZ Launcher .html：解析 + 在模组源定位实体 + 预览确认
        # ★ 模组源只用用户设置的路径：主模组源找不到的，再到自定义模组源按同名文件夹找
        if not self.repo or not self.repo.is_dir():
            QMessageBox.warning(
                self, "还没设置模组源",
                "请先在顶栏「⚙ 设置」里指定模组源目录（就是存放 @XXX 模组的那个文件夹）。\n"
                "软件只会拿预设里的模组清单到你指定的这个目录里比对，不会去其它地方抓模组。\n"
                "（主模组源里找不到的本地模组，可在设置里另填「自定义模组源（选填）」去兜底查找。）",
            )
            return
        try:
            result = core.resolve_html_preset(p, self.repo, self.repo_custom)
        except OSError as exc:
            self.log(f"读取预设失败：{exc}", "error")
            return
        dlg = PresetLoadDialog(result, self.repo, self, custom_repo=self.repo_custom)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        # ★ 存「实体目录名」而非显示名 —— _apply_one 用 repo/name 建链接
        mods = [e.resolved for e in result.found]
        n_custom = 0
        if self.repo_custom is not None:
            try:
                cr = self.repo_custom.resolve()
                n_custom = sum(1 for e in result.found
                               if e.resolved_from and Path(e.resolved_from).resolve() == cr)
            except OSError:
                n_custom = 0
        note = f"加载自 {p.name}；源 {self.repo}"
        if self.repo_custom is not None:
            note += f"；自定义源 {self.repo_custom}"
        preset = self.store.upsert(result.preset_name or p.stem, mods, [], note)
        self.settings.set("active_preset", preset.name)
        if self._linked_preset_name() == preset.name:
            self.settings.set("linked_preset", "")
        self.settings.save()
        self._refresh()
        extra = f"（其中 {n_custom} 个来自自定义模组源）" if n_custom else ""
        self.log(f"已添加预设「{preset.name}」：{len(mods)} 个模组{extra}，点「创建链接」挂载", "ok")

    # 兼容旧方法名
    def _import_preset(self) -> None:
        self._add_preset()

    def _add_mod_to(self, name: str, server: bool) -> None:
        p = self._current_preset()
        cur = self._selected_preset_name()
        if not p or not cur:
            self.log("请先新建或选择预设", "warn")
            return
        name = name if name.startswith("@") else "@" + name
        mods, smods = list(p.mods), list(p.server_mods)
        if server:
            smods = [m for m in smods if m.lstrip("@").lower() != name.lstrip("@").lower()]
            mods = [m for m in mods if m.lstrip("@").lower() != name.lstrip("@").lower()]
            smods.append(name)
        else:
            smods = [m for m in smods if m.lstrip("@").lower() != name.lstrip("@").lower()]
            if name not in mods:
                mods.append(name)
        self.store.upsert(cur, mods, smods)
        self._refresh_preset()

    # ---------- 应用 / 任务 ----------
    def _ce_swap(self, to_owner: str, fallback_from: str = "") -> None:
        """CE 随预设切换：切走备份并清空当前地图 CE → 切回从备份重挂。

        备份位置：当前地图任务目录的 MOD_types\\_ce_backups\\<预设名>。
        服务器运行中不改（避免动到正在读取的 CE 文件）。
        """
        try:
            if not getattr(self, "ws", None) or not self.ws.valid:
                return
            mission = core.active_mission_dir(self.ws)
            if mission is None:
                self.log("CE 未切换：当前没有可用的地图任务目录（检查 CFG 的 template 与 mpmissions）", "warn")
                return
            if core.running_pids():
                self.log("服务器运行中：CE 文件暂不切换（关闭服务器后切换/启动预设会自动备份与重挂）", "warn")
                return
            rep = ce_swap.switch_ce(mission, to_owner, fallback_from=fallback_from)
            for text, level in rep.log_lines(mission):
                self.log(text, level)
        except Exception as exc:  # noqa: BLE001
            self.log(f"CE 切换失败：{exc}", "error")

    # ---------- 配置备份（配置目录内 备份/：原版 + 各预设备份 + backup.json） ----------
    def _resolve_snap_paths(self, map_name: str = "") -> tuple[Path | None, Path | None]:
        """按地图名解析 (地图任务目录, ExpansionMod 目录)；map_name 可为空（只要模组配置目录）。"""
        ws = getattr(self, "ws", None)
        if ws is None:
            return None, None
        mission: Path | None = None
        try:
            if map_name:
                mission = core.mission_dir_for(ws, map_name)
            else:
                mission = core.active_mission_dir(ws)
        except Exception:  # noqa: BLE001
            mission = None
        exp_dir: Path | None = None
        try:
            prof = getattr(ws, "profiles_dir", None)
            if prof:
                from . import exp_world
                p = exp_world.profile_exp_dir(prof)
                if p is not None and p.is_dir():
                    exp_dir = p
        except Exception:  # noqa: BLE001
            exp_dir = None
        try:
            snapshots.register_config_roots(mission, exp_dir)
        except Exception:  # noqa: BLE001
            pass
        return mission, exp_dir

    def _maps_provider(self) -> list[str]:
        try:
            ws = getattr(self, "ws", None)
            return [str(m) for m in core.list_maps(ws)] if ws is not None else []
        except Exception:  # noqa: BLE001
            return []

    def _migrate_snapshots_legacy(self) -> None:
        """把旧版 data/snapshots 存档点迁移进各配置目录的 备份/（只在首次发现时做一次）。"""
        try:
            lines = self.snap_store.migrate_legacy()
        except Exception:  # noqa: BLE001
            lines = []
        for ln in lines:
            try:
                self.log(ln, "ok")
            except Exception:  # noqa: BLE001
                pass
        if lines:
            self._refresh_snapshot_labels()

    def _snap_paths(self, ws=None) -> tuple[str, Path | None, Path | None]:
        """(当前地图名, 地图任务目录, ExpansionMod 目录)。"""
        ws = ws or getattr(self, "ws", None)
        if ws is None:
            return "", None, None
        try:
            map_name = core.map_template(ws) or ""
        except Exception:  # noqa: BLE001
            map_name = ""
        try:
            mission = core.active_mission_dir(ws)
        except Exception:  # noqa: BLE001
            mission = None
        exp_dir = None
        try:
            prof = getattr(ws, "profiles_dir", None)
            if prof:
                from . import exp_world
                p = exp_world.profile_exp_dir(prof)
                if p is not None and p.is_dir():
                    exp_dir = p
        except Exception:  # noqa: BLE001
            exp_dir = None
        try:
            snapshots.register_config_roots(mission, exp_dir)
        except Exception:  # noqa: BLE001
            pass
        return map_name, mission, exp_dir

    def _backup_sync_active(self) -> None:
        """把磁盘现状同步进它当前对应的预设的 备份/<预设>/（写配置后调用，无改动不写）。"""
        try:
            if not getattr(self, "ws", None) or not self.ws.valid:
                return
            map_name, mission, exp_dir = self._snap_paths()
            for ln in self.snap_store.sync_active(map_name, mission, exp_dir):
                self.log(ln, "dim")
        except Exception:  # noqa: BLE001
            pass

    def _repair_modcfg_binding(self) -> None:
        """自愈：地图配置已绑定预设、模组配置还没登记（如绑定后 ExpansionMod 才生成）→ 补登记。"""
        try:
            if not getattr(self, "ws", None) or not self.ws.valid:
                return
            map_name, mission, exp_dir = self._snap_paths()
            for ln in self.snap_store.sync_modcfg_binding(map_name, mission, exp_dir):
                self.log(ln, "ok")
        except Exception:  # noqa: BLE001
            pass

    def _refresh_snapshot_labels(self, sync: bool = True) -> None:
        """写配置后同步当前预设备份；并刷新「更换地图 / 地图配置 / 模组配置」三处的绑定显示。

        sync=False：只刷新显示，不做磁盘 → 备份的同步（启动 / 手动刷新时用，省 IO）。
        未构建的按需页面（占位符）直接跳过，等首次点开时自己刷新。
        """
        self._repair_modcfg_binding()
        if sync:
            self._backup_sync_active()
        for page, meth in ((getattr(self, "page_map", None), "refresh_snapshot_info"),
                           (self._lazy_built.get("mapcfg"), "refresh_snapshot_label"),
                           (self._lazy_built.get("modcfg"), "refresh_snapshot_label")):
            try:
                fn = getattr(page, meth, None)
                if callable(fn):
                    fn()
            except Exception:  # noqa: BLE001
                pass

    def switch_to_current_preset(self, source: str = "map") -> bool:
        """手动「切换至当前预设」：把当前绑定预设的备份套到磁盘（地图配置 + 模组配置）。

        加载预设不再自动替换磁盘配置，只有点这个按钮（或写配置前检查）才会切换。
        """
        if not getattr(self, "ws", None) or not self.ws.valid:
            self.log("服务器目录未就绪", "error")
            return False
        if core.running_pids():
            self.log("服务器运行中：不能切换配置备份（请先关闭服务器再切换）", "warn")
            return False
        map_name, mission, exp_dir = self._snap_paths()
        store = self.snap_store
        preset = ""
        if source == "modcfg":
            preset = store.modcfg_active(exp_dir) or store.active_preset(map_name)
        else:
            preset = store.active_preset(map_name) or store.modcfg_active(exp_dir)
        if not preset:
            self.log("当前没有绑定预设，无法切换（先在「模组管理」挂载预设 / 「更换地图」绑定预设）", "warn")
            return False
        try:
            r = store.apply_preset(map_name, mission, preset, exp_dir=exp_dir)
        except Exception as exc:  # noqa: BLE001
            self.log(f"切换配置备份失败：{exc}", "error")
            return False
        for ln in r.lines:
            self.log(ln, "ok" if r.ok else "warn")
        for err in r.errors:
            self.log(f"切换配置备份：{err}", "error")
        if r.ok:
            self.log(f"已切换至当前预设「{preset}」的配置备份", "ok")
            self._reload_pages_after_switch()
        self._refresh_snapshot_labels()
        return bool(r.ok)

    def _reload_pages_after_switch(self) -> None:
        """切换备份后让配置页重新读取磁盘内容（避免编辑器里还停留在切换前的内容）。"""
        try:
            pg = self._lazy_built.get("mapcfg")
            if pg is not None and hasattr(pg, "_refresh_inner"):
                pg._refresh_inner()
        except Exception:  # noqa: BLE001
            pass
        try:
            pg = self._lazy_built.get("modcfg")
            if pg is not None and hasattr(pg, "_reload_world_keep"):
                if hasattr(pg, "_is_dirty") and pg._is_dirty():
                    self.log("模组配置页有未保存修改：切换后请点右上角「重新加载」查看最新内容", "warn")
                else:
                    pg._reload_world_keep(want_key=getattr(pg, "sel_key", None), force=True)
        except Exception:  # noqa: BLE001
            pass

    def _ask_bind_preset(self, preset_name: str, map_name: str) -> bool:
        ans = QMessageBox.question(
            self, "绑定预设到地图",
            f"是否将预设「{preset_name}」绑定到当前地图「{map_name}」？\n\n"
            f"· 是：把这张地图当前的配置状态记为初始档，并为该预设建立存档点；\n"
            f"  之后在本预设里改的地图配置 / 模组配置，切走时自动保存，切回来自动还原。\n"
            f"· 否：只切换模组链接，不绑定地图配置（地图配置保持现状）。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return ans == QMessageBox.StandardButton.Yes

    def _on_preset_loaded(self, preset_name: str, prev_linked: str = "", *,
                          bind: bool | None = None, map_name: str = "",
                          mission: Path | None = None,
                          exp_dir: Path | None = None) -> bool:
        """预设挂载/绑定/换地图后：只登记「当前绑定预设」并记录原版备份，**不自动替换磁盘配置**。

        * bind=None（挂载预设 / 启动服务器）：更新当前绑定预设（预设已绑定时）并确保原版备份已记录；
          磁盘配置保持现状，用户点配置页顶部「切换至当前预设」时才切换。
        * bind=True（更换地图「绑定所选预设」/ 保存并立即生效）：绑定该预设并设为当前绑定预设。
        """
        if not getattr(self, "ws", None) or not self.ws.valid:
            return False
        if not map_name or mission is None:
            m2, ms2, e2 = self._snap_paths()
            map_name = map_name or m2
            mission = mission if mission is not None else ms2
            if exp_dir is None:
                exp_dir = e2
        if not map_name or mission is None:
            if bind is None:
                self._ce_swap(preset_name, fallback_from=prev_linked)
            return False
        store = self.snap_store
        try:
            if bind is True:
                r = store.activate(map_name, mission, preset_name, exp_dir=exp_dir, bind=True)
            else:
                r = store.prepare_for_preset(map_name, mission, preset_name, exp_dir=exp_dir)
        except Exception as exc:  # noqa: BLE001
            self.log(f"预设备份登记失败：{exc}", "error")
            return False
        for ln in r.lines:
            self.log(ln, "ok" if r.ok else "warn")
        for err in r.errors:
            self.log(f"预设备份：{err}", "error")
        if r.ok:
            try:
                cur = store.active_preset(map_name)
                if cur:
                    ce_swap.set_state_owner(mission, cur)
            except Exception:  # noqa: BLE001
                pass
        self._refresh_snapshot_labels()
        return bool(r.ok)

    def _current_preset_for_write(self) -> str:
        """写入配置时用来绑定的预设名：优先预设表选中行，其次已链接预设 / 当前预设。"""
        try:
            name = self._selected_preset_name()
        except Exception:  # noqa: BLE001
            name = ""
        if name and self.store.get(name) is not None:
            return name
        linked = self._linked_preset_name()
        if linked and self.store.get(linked) is not None:
            return linked
        active = str(self.settings.get("active_preset", "") or "")
        return active if (active and self.store.get(active) is not None) else ""

    def ensure_binding_for_write(self, action: str = "") -> bool:
        """修改地图 / 模组配置前的检查：登记原版备份、绑定/切换当前预设的备份（始终放行写入）。

        * 首次写前：把当前配置整份存入配置目录的 备份/原版/（只存一份）；
        * 选中/链接的预设未绑定 → 自动登记绑定（备份/<预设>/）；
        * 磁盘配置当前对应的预设不是它 → 先把现状存回旧预设备份，再切到当前预设的备份
          （防止把别的预设的磁盘状态写进这个预设的备份）；
        * 写完由 _backup_sync_active 把改动同步进 备份/<预设>/（每文件只留最新一份）。
        """
        try:
            if not getattr(self, "ws", None) or not self.ws.valid:
                return True
            map_name, mission, exp_dir = self._snap_paths()
            if not map_name or mission is None:
                return True
            act = action or "修改配置"
            preset = self._current_preset_for_write()
            store = self.snap_store
            if not preset:
                for ln in store.capture_original(map_name, mission, exp_dir):
                    self.log(ln, "ok")
                self.log(f"{act}：当前没有选中/链接预设，只记录原版备份、改动不归属任何预设"
                         "（建议先在「模组管理」选一个预设或「更换地图」绑定预设）", "warn")
                return True
            if core.running_pids():
                r = store.bind_from_current(map_name, mission, preset, exp_dir=exp_dir)
            else:
                r = store.prepare_write(map_name, mission, preset, exp_dir=exp_dir)
            for ln in r.lines:
                self.log(ln, "ok" if r.ok else "warn")
            for err in r.errors:
                self.log(f"预设备份：{err}", "error")
            if r.ok:
                try:
                    ce_swap.set_state_owner(mission, preset)
                except Exception:  # noqa: BLE001
                    pass
                self._refresh_snapshot_labels()
                try:
                    QTimer.singleShot(400, self._backup_sync_active)
                except Exception:  # noqa: BLE001
                    pass
            return True
        except Exception as exc:  # noqa: BLE001
            self.log(f"预设备份检查失败：{exc}", "warn")
            return True

    def _snapshot_leave_map(self, map_name: str, mission: Path | None,
                            exp_dir: Path | None) -> None:
        """离开旧地图前：把当前档的改动存回它的存档点。"""
        if not map_name or mission is None or core.running_pids():
            return
        try:
            for ln in self.snap_store.leave_map(map_name, mission, exp_dir):
                self.log(ln, "dim")
        except Exception as exc:  # noqa: BLE001
            self.log(f"保存地图配置存档点失败：{exc}", "warn")

    def _snapshot_enter_map(self, map_name: str, mission: Path | None) -> None:
        """进入新地图后：还原它当前档（没有当前档就还原初始档）。"""
        if not map_name or mission is None or core.running_pids():
            return
        try:
            for ln in self.snap_store.enter_map(map_name, mission):
                self.log(ln, "ok")
        except Exception as exc:  # noqa: BLE001
            self.log(f"还原地图配置存档点失败：{exc}", "warn")
        self._refresh_snapshot_labels()

    def _mount_preset(self, p: "core.Preset | None" = None) -> None:
        """按指定预设重建模组目录链接（「创建链接」/启动确认后调用）。

        完成后记录 linked_preset，并按预设切换 CE（备份旧的、重挂该预设的）。
        """
        if not self.ws.valid:
            self.log("服务器目录未就绪", "error")
            return
        if p is None:
            p = self._current_preset()
        if p is None:
            self.log("请先选择预设", "warn")
            return
        p = self.store.get(p.name) or p
        prev_linked = self._linked_preset_name()
        self.settings.set("active_preset", p.name); self.settings.save()
        self.ws.ensure_dirs()
        def work(progress=None):
            # 预设里的「仅服务端」模组已包含在 p.server_mods 里，按工作区模式分别链接
            return core.apply_preset(self.ws, self.repos, p, progress)
        task = Task(work, self)

        def on_done(r):
            self.log("模组链接完成\n" + r.summary(), "ok" if not r.errors else "warn")
            if not r.errors:
                self.settings.set("linked_preset", p.name); self.settings.save()
            if str(self.settings.get("active_preset", "") or "") == p.name:
                self._refresh_preset()
            self._build_preset_items()
            if not r.errors:
                self._on_preset_loaded(p.name, prev_linked)
            self._status_tick()
            self._update_guide()

        task.done.connect(on_done)
        task.error.connect(lambda m: self.log(f"模组链接失败：{m}", "error"))
        task.start()

    def _apply_preset(self) -> None:  # 兼容旧调用点
        self._mount_preset()

    def _copy_missions(self) -> None:
        if self.ws.mode != core.MODE_INTERNAL:
            self.log("仅独立模式需要复制地图任务", "warn")
            return
        r = core.copy_server_missions_to_workspace(self.ws, overwrite=False)
        self.log("地图任务：" + r.summary(), "ok" if not r.errors else "warn")

    # ---------- 启动 / 关闭 ----------
    def _start(self) -> None:
        """一键启动：按当前预设重建链接 → 准备任务 → 直接拉起服务器。"""
        if not self.ws.valid:
            self.log("服务器目录未就绪", "error")
            return
        if core.running_pids():
            self.log("服务器已在运行", "warn")
            return
        self.ws.ensure_dirs()
        # 1) 启动前检查当前选中预设是否与已链接的预设一致
        #    例：先给预设1创建链接，再点选预设2（未点创建链接）就启动 →
        #    必须询问是否用当前预设2重新创建链接并启动，不能悄悄沿用预设1的链接。
        preset = self._current_preset()
        linked = self._linked_preset_name()
        if preset:
            if linked and linked != preset.name:
                ans = QMessageBox.question(
                    self, "按当前预设启动？",
                    f"当前模组链接是按预设「{linked}」创建的。\n"
                    f"你当前选中的是预设「{preset.name}」。\n\n"
                    f"是否使用当前预设「{preset.name}」重新创建链接，然后启动服务器？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    self.log(f"已取消启动：当前链接仍对应预设「{linked}」", "warn")
                    return
            self.log(f"按预设「{preset.name}」创建链接并启动…", "sys")
            r = core.apply_preset(self.ws, self.repos, preset)
            self.log("模组挂载：" + r.summary(), "ok" if not r.errors else "warn")
            if not r.errors:
                self.settings.set("linked_preset", preset.name); self.settings.save()
                self._build_preset_items()
                self._refresh_preset()
                self._on_preset_loaded(preset.name, linked)
                self._update_guide()
        else:
            where = "服务器根目录" if self.ws.shared_mods_dir else "A_Mods"
            self.log(f"未选预设：使用 {where} 中现有链接", "warn")
        # 2) 任务准备（独立模式：只把服务器地图任务复制到工作区，不建链接；缺任务弹窗提醒并取消启动）
        if self.ws.mode == core.MODE_INTERNAL:
            r = core.prepare_internal_missions(self.ws)
            self.log("任务准备：" + r.summary(), "dim")
            for line in r.changes:
                self.log("  " + line, "dim")
            for line in r.errors:
                self.log("  " + line, "error")
            if r.missing:
                tpl = core.map_template(self.ws) or r.missing[0]
                QMessageBox.warning(self, "缺少地图任务", core.missing_mission_message(self.ws, tpl))
                self.log(f"启动已取消：缺少地图任务「{tpl}」", "error")
                return
        cmd = core.build_server_cmd(self.ws, port=str(self.settings.get("port", "2302")))
        try:
            pid = core.start_server(self.ws, cmd)
        except OSError as exc:
            self.log(f"启动失败：{exc}", "error")
            return
        self.log(f"服务器已启动 PID {pid}", "ok")
        self.log(" ".join(f'"{x}"' if " " in x else x for x in cmd), "dim")
        self._sync_power_button(bool(core.running_pids()))
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, self._status_tick)

    def _stop(self) -> None:
        for m in core.stop_server():
            self.log(m, "warn")
        self._sync_power_button(bool(core.running_pids()))
        from PySide6.QtCore import QTimer
        QTimer.singleShot(800, self._status_tick)

    # ---------- 系统托盘 / 关闭提示 ----------
    CLOSE_MODE_LABELS = {
        "tray": "关闭时最小化到托盘（不再询问）",
        "quit": "关闭时直接退出程序",
        "": "每次关闭都询问",
    }

    def enable_tray(self, icon=None) -> bool:
        """启用系统托盘：首次关闭提示「最小化到托盘 / 退出程序 / 取消」，选择被记住。

        只有真实桌面环境（main_v2 入口）才调用；返回 False 表示系统托盘不可用，关闭窗口仍是直接退出。
        """
        if self._tray is not None:
            return True
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return False
        except Exception:  # noqa: BLE001
            return False
        ico = icon if icon is not None else self.windowIcon()
        if ico is None or ico.isNull():
            return False
        from .tray import TrayController
        self._tray = TrayController(ico, "DayZ 服务器控制台 · 单击打开 / 右键退出", self)
        self._tray.showRequested.connect(self.bring_to_front)
        self._tray.closeModeRequested.connect(self.change_close_mode)
        self._tray.quitRequested.connect(self._tray_quit_requested)
        self._tray.show()
        app = QApplication.instance()
        if app is not None:
            # 关窗只是隐藏到托盘，不能因为「最后一个窗口关闭」把整个程序带走
            app.setQuitOnLastWindowClosed(False)
        return True

    def close_mode(self) -> str:
        """记住的关闭行为：'tray' 最小化到托盘 / 'quit' 直接退出 / '' 每次询问。"""
        v = str(self.settings.get("close_action", "") or "").strip().lower()
        return v if v in ("tray", "quit") else ""

    def _remember_close_mode(self, act: str) -> None:
        """把关闭行为写入 console_v2.json（close_action），下次启动仍有效。"""
        act = act if act in ("tray", "quit") else ""
        old = str(self.settings.get("close_action", "") or "")
        if old == act and self.close_mode() == act:
            return
        self.settings.set("close_action", act)
        try:
            self.settings.save()
        except Exception:  # noqa: BLE001
            pass

    def ask_close_action(self) -> str:
        """关闭提示：返回值 "tray"（最小化到托盘）/ "quit"（退出程序）/ "cancel"（取消）。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("关闭 DayZ 服务器控制台")
        box.setText("要让控制台最小化到系统托盘继续在后台运行，还是退出程序？")
        box.setInformativeText(
            "最小化到托盘后：单击或双击托盘图标可重新打开；\n"
            "右键托盘图标选「退出程序」可完全退出。\n\n"
            "本次选择会被记住，下次点关闭直接按所选执行；\n"
            "如需更改：右键托盘图标选「更改关闭方式…」。"
        )
        btn_tray = box.addButton("最小化到托盘", QMessageBox.ButtonRole.AcceptRole)
        btn_quit = box.addButton("退出程序", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_tray)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_tray:
            return "tray"
        if clicked is btn_quit:
            return "quit"
        return "cancel"

    def ask_close_mode(self) -> str | None:
        """「更改关闭方式」选择框：返回 'tray' / 'quit' / ''（每次询问）/ None（取消）。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("更改关闭方式")
        box.setText("点击窗口右上角关闭按钮（X）时，希望控制台怎么做？")
        cur = self.close_mode()
        box.setInformativeText(
            f"当前设置：{self.CLOSE_MODE_LABELS.get(cur, self.CLOSE_MODE_LABELS[''])}\n"
            "· 最小化到托盘：点 X 后静默留在系统托盘，不再询问（服务器继续运行）；\n"
            "· 退出程序：点 X 后直接退出；\n"
            "· 每次询问：每次点 X 都弹出选择框。\n\n"
            "选择后立即生效并记住，下次启动仍然有效。"
        )
        btn_tray = box.addButton("最小化到托盘", QMessageBox.ButtonRole.AcceptRole)
        btn_quit = box.addButton("退出程序", QMessageBox.ButtonRole.DestructiveRole)
        btn_ask = box.addButton("每次询问", QMessageBox.ButtonRole.ActionRole)
        btn_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        if cur == "quit":
            box.setDefaultButton(btn_quit)
        elif cur == "":
            box.setDefaultButton(btn_ask)
        else:
            box.setDefaultButton(btn_tray)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_tray:
            return "tray"
        if clicked is btn_quit:
            return "quit"
        if clicked is btn_ask:
            return ""
        return None

    def change_close_mode(self) -> None:
        """托盘右键「更改关闭方式…」：重新选择点 X 的行为并记住（立即生效）。"""
        choice = self.ask_close_mode()
        if choice is None:
            return
        self._remember_close_mode(choice)
        if self._tray is not None:
            self._tray.notify(
                "关闭方式已更新",
                f"现在点关闭按钮：{self.CLOSE_MODE_LABELS.get(choice, '')}。\n"
                "如需再改，右键托盘图标选「更改关闭方式…」。",
            )

    def _tray_quit_requested(self) -> None:
        """托盘右键「退出程序」：直接退出。"""
        self.quit_from_tray()

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        # 托盘未启用 / 托盘不可用 / 已经在退出的流程里 → 照常关闭
        if self._tray is None or getattr(self, "_force_quit", False):
            super().closeEvent(event)
            return
        mode = self.close_mode()
        if mode == "":
            # 首次（或设为「每次询问」）：弹选择框，选定后记住，下次不再问
            act = self.ask_close_action()
            if act in ("tray", "quit"):
                self._remember_close_mode(act)
            if act == "tray":
                event.ignore()
                self.hide()
                self._tray.notify_minimized()
                return
            if act == "quit":
                event.ignore()
                self.quit_from_tray()
                return
            event.ignore()
            return
        if mode == "tray":
            # 已记住：点 X 直接收进托盘，不再询问（服务器继续在后台运行）
            event.ignore()
            self.hide()
            self._tray.notify_minimized()
            return
        # 已记住「直接退出」：直接退出
        event.ignore()
        self.quit_from_tray()

    def bring_to_front(self) -> None:
        """从托盘（或第二个实例的唤醒）把主界面重新显示并拎到最前。"""
        if self.isMinimized():
            self.showNormal()
        if not self.isVisible():
            self.show()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                ctypes.windll.user32.ShowWindow(hwnd, 9)        # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)  # 抢到前台
            except Exception:  # noqa: BLE001
                pass

    def quit_from_tray(self) -> None:
        """真退出（托盘右键「退出程序」/ 关闭提示里选「退出程序」）：不再弹提示、不留托盘图标。"""
        self._force_quit = True
        if self._tray is not None:
            self._tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # ---------- 设置 ----------
    RELAUNCH_FILE = "_ui_relaunch.json"

    def _take_relaunch_state(self) -> dict:
        """读取并删除上次缩放重载时留下的窗口状态（页码 / 位置大小 / 是否最大化）。"""
        p = self.data_dir / self.RELAUNCH_FILE
        try:
            if not p.is_file():
                return {}
            import json
            data = json.loads(p.read_text(encoding="utf-8"))
            p.unlink()
            return data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _relaunch_with_scale(self, scale: float) -> bool:
        """界面缩放保存后立刻生效：带新 QT_SCALE_FACTOR 重载自身，并回到同一页。

        只有从 main_v2 真实入口启动（_can_relaunch）且非离屏测试时才执行；
        重载前记录当前页码 / 窗口位置到 data/_ui_relaunch.json，新窗口启动时恢复。
        """
        if not getattr(self, "_can_relaunch", False):
            return False
        if os.environ.get("QT_QPA_PLATFORM", "") == "offscreen":
            return False
        try:
            import json
            import subprocess
            geo = self.normalGeometry() if self.isMaximized() else self.geometry()
            state = {
                "page": getattr(self, "_current_page", "mods"),
                "geometry": [int(geo.x()), int(geo.y()), int(geo.width()), int(geo.height())],
                "maximized": bool(self.isMaximized()),
            }
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / self.RELAUNCH_FILE).write_text(
                json.dumps(state), encoding="utf-8")
            env = dict(os.environ)
            env["DSC_RELAUNCH"] = "1"  # 新进程跳过单实例拦截（旧进程马上退出，管道由重试接管）
            if abs(scale - 1.0) < 1e-6:
                env.pop("QT_SCALE_FACTOR", None)
            else:
                env["QT_SCALE_FACTOR"] = f"{scale:g}"
            if getattr(sys, "frozen", False):
                # 打包后的 exe：直接重启 exe 自身，不能去找不存在的 main_v2.py
                exe = Path(sys.executable).resolve()
                cmd = [str(exe)]
                cwd = exe.parent
            else:
                script = Path(__file__).resolve().parents[1] / "main_v2.py"
                cmd = [sys.executable, str(script)]
                cwd = script.parent
            subprocess.Popen(
                cmd,
                cwd=str(cwd), env=env, close_fds=True,
            )
            from PySide6.QtWidgets import QApplication as _App
            QTimer.singleShot(150, lambda: (_App.instance() and _App.instance().quit()))
            return True
        except Exception:  # noqa: BLE001
            return False

    def _settings_dialog(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("设置")
        d.setMinimumWidth(520)
        lay = QVBoxLayout(d)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        t = QLabel("路径设置（覆盖项默认显示当前生效路径；保持或改回该路径 = 留空跟随工作区模式）")
        t.setObjectName("sectionTitle")
        t.setWordWrap(True)
        lay.addWidget(t)

        # 五项覆盖：未填时显示工作区当前生效路径，保存时若与默认路径相同则仍记为空（跟随模式）。
        override_keys = ("path_mods", "path_server_mods", "path_profiles", "path_cfg", "path_missions")
        import copy as _copy
        _tmp = _copy.copy(self.settings)
        _tmp.data = dict(self.settings.data)
        for _k in override_keys:
            _tmp.data[_k] = ""
        _base_ws = core.build_workspace(_tmp)
        base_paths = {
            "path_mods": str(_base_ws.mods_dir),
            "path_server_mods": str(_base_ws.server_mods_dir),
            "path_profiles": str(_base_ws.profiles_dir),
            "path_cfg": str(_base_ws.cfg_path),
            "path_missions": str(_base_ws.missions_dir),
        }

        def _norm_path(p: str) -> str:
            return os.path.normcase(os.path.normpath(str(p).strip()))

        fields: list[tuple[str, QLineEdit]] = []
        entries = [
            ("server_root", "服务器目录"), ("mod_repo", "模组源 !Workshop"),
            ("mod_repo_custom", "自定义模组源（选填）"),
            ("port", "端口"), ("path_mods", "覆盖模组"),
            ("path_server_mods", "覆盖服务器模组"), ("path_profiles", "覆盖模组配置"),
            ("path_cfg", "覆盖 CFG 设置"), ("path_missions", "覆盖地图任务"),
        ]
        for key, label in entries:
            row = QHBoxLayout()
            lc = QLabel(label); lc.setMinimumWidth(150)
            raw_val = str(self.settings.get(key, "") or "").strip()
            if key in base_paths:
                shown = raw_val or base_paths[key]
                ed = QLineEdit(shown)
                ed.setPlaceholderText(f"留空跟随：{base_paths[key]}")
                ed.setToolTip("当前生效路径；保持或改回该路径保存 = 留空跟随工作区模式。修改后则作为独立覆盖路径。")
                ed.setCursorPosition(0)
            else:
                ed = QLineEdit(raw_val)
            row.addWidget(lc); row.addWidget(ed, 1)
            lay.addLayout(row); fields.append((key, ed))

        # 模式
        mr = QHBoxLayout()
        ml = QLabel("工作区模式"); ml.setMinimumWidth(150)
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("服务器（用服务器里的文件）", core.MODE_SERVER)
        self.cb_mode.addItem("独立（软件目录建工作文件夹）", core.MODE_INTERNAL)
        idx = self.cb_mode.findData(self.ws.mode)
        if idx >= 0:
            self.cb_mode.setCurrentIndex(idx)
        mr.addWidget(ml); mr.addWidget(self.cb_mode, 1)
        lay.addLayout(mr)

        # 界面缩放（整体缩小/放大，写入 ui_scale；重启后生效）
        sr = QHBoxLayout()
        sl = QLabel("界面缩放"); sl.setMinimumWidth(150)
        self.cb_scale = QComboBox()
        for label, val in (("较小 80%", 0.80), ("紧凑 90%", 0.90),
                           ("标准 100%", 1.00), ("较大 110%", 1.10)):
            self.cb_scale.addItem(label, val)
        try:
            cur_scale = float(self.settings.get("ui_scale", 0.90) or 0.90)
        except (TypeError, ValueError):
            cur_scale = 0.90
        idx_s = self.cb_scale.findData(round(cur_scale, 2))
        if idx_s >= 0:
            self.cb_scale.setCurrentIndex(idx_s)
        can_reload = bool(getattr(self, "_can_relaunch", False))
        self.cb_scale.setToolTip(
            "整体缩放窗口、文字与控件；保存后立即生效（自动重载界面，无需手动重启）"
            if can_reload else "整体缩放窗口、文字与控件；保存后下次启动生效")
        sr.addWidget(sl); sr.addWidget(self.cb_scale, 1)
        lay.addLayout(sr)
        note_scale = QLabel(
            "界面缩放保存后立即生效：自动重新载入界面并停在同一页，无需手动重启（默认 90% 紧凑）。"
            if can_reload else "界面缩放保存后需下次启动生效（默认 90% 紧凑）。")
        note_scale.setObjectName("hintText")
        lay.addWidget(note_scale)

        bar = QHBoxLayout()
        b_reset = _btn("清零设置", "danger")
        b_reset.setToolTip("清空全部设置并重新进入首次设置向导（会先备份配置，不删模组与服务器文件）")
        def do_reset():
            msg = (
                "确定清零并重新设置吗？\n\n"
                "· 清空：服务器目录、工作区模式、工作目录、模组源、自定义模组源、端口、五项路径覆盖、"
                "当前预设 / 挂载记录、地图绑定、界面缩放\n"
                "· 拆除：当前工作区模组目录里的挂载链接（只拆 junction，不删除模组实体文件）\n"
                "· 保留：预设库（presets_v2.json）、模组备注（mod_notes.json）、服务器与模组源文件、"
                "DAYZ_start 里的配置与地图文件\n\n"
                "清零前自动备份 console_v2.json / maps_v2.json（.bak_reset_时间）。\n"
                "清零后立即弹出首次设置向导。"
            )
            if QMessageBox.question(d, "清零并重新设置", msg,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            d.accept()
            QTimer.singleShot(100, self._reset_all)
        b_reset.clicked.connect(do_reset)
        bar.addWidget(b_reset)
        bar.addStretch(1)
        bc = _btn("取消"); bc.clicked.connect(d.reject)
        bo = _btn("保存", "primary")
        def save():
            for key, ed in fields:
                val = ed.text().strip()
                if key in base_paths and val and _norm_path(val) == _norm_path(base_paths[key]):
                    val = ""  # 与默认生效路径一致 → 记为空，继续跟随工作区模式
                self.settings.set(key, val)
            self.settings.set("workspace_mode", self.cb_mode.currentData())
            new_scale = float(self.cb_scale.currentData() or 0.90)
            scale_changed = abs(new_scale - cur_scale) > 1e-6
            self.settings.set("ui_scale", new_scale)
            self.settings.save()
            d.accept(); self._refresh()
            if scale_changed:
                if self._relaunch_with_scale(new_scale):
                    return
                self.log(f"设置已保存；界面缩放改为 {int(new_scale * 100)}%，下次启动生效", "ok")
            else:
                self.log("设置已保存", "ok")
        bo.clicked.connect(save)
        bar.addWidget(bc); bar.addWidget(bo)
        lay.addLayout(bar)
        d.exec()

    def _reset_all(self) -> None:
        """清零：备份配置 → 拆当前工作区挂载链接 → 重置设置/地图绑定 → 重进首次设置向导。"""
        from datetime import datetime
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_names: list[str] = []
        for nm in ("console_v2.json", "maps_v2.json"):
            p = self.data_dir / nm
            if p.is_file():
                try:
                    shutil.copy2(p, p.with_name(f"{nm}.bak_reset_{stamp}"))
                    backup_names.append(f"{nm}.bak_reset_{stamp}")
                except OSError as exc:
                    self.log(f"清零中止：备份 {nm} 失败：{exc}", "error")
                    QMessageBox.warning(self, "清零失败", f"备份 {nm} 失败，未改动任何设置：\n{exc}")
                    return
        # 只拆 junction，不碰模组实体和映射目录里的文件
        removed: list[str] = []
        try:
            if self.ws.server_root.is_dir():
                removed = list(core.unmount_all(self.ws).removed)
        except Exception as exc:  # noqa: BLE001
            self.log(f"清零：拆除挂载链接时出错（继续清零设置）：{exc}", "warn")
        try:
            s = core.Settings(self.data_dir)
            s.reset()
            ms = core.MapStore(self.data_dir)
            ms.bindings.clear()
            ms.links.clear()
            ms.save()
        except OSError as exc:
            self.log(f"清零失败：{exc}", "error")
            QMessageBox.warning(self, "清零失败", f"写入默认设置失败：\n{exc}")
            return
        self.settings = s
        self.map_store = ms
        self._refresh()
        extra = f"；已拆除挂载链接 {len(removed)} 个" if removed else ""
        self.log(f"已清零并恢复初始设置（备份 {', '.join(backup_names) or '无'}）{extra}", "ok")
        self._first_run()

    # ---------- 无边框 ----------
    def _toggle_max(self) -> None:
        if self.isMaximized():
            self.showNormal(); self.btn_max.set_kind("max")
        else:
            self.showMaximized(); self.btn_max.set_kind("restore")

    def nativeEvent(self, event_type, message):  # noqa: N802, ANN001
        if sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG":
            try:
                msg = wintypes.MSG.from_address(int(message))
            except (TypeError, ValueError):
                msg = None
            if msg is not None:
                if msg.message == 0x0083 and msg.wParam:
                    return True, 0
                if msg.message == 0x0024:
                    try:
                        hwnd = wintypes.HWND(int(self.winId()))
                        mon = ctypes.windll.user32.MonitorFromWindow(hwnd, 2)
                        info = _MONITORINFO(); info.cbSize = ctypes.sizeof(_MONITORINFO)
                        if mon and ctypes.windll.user32.GetMonitorInfoW(mon, ctypes.byref(info)):
                            mmi = _MINMAXINFO.from_address(msg.lParam)
                            work, full = info.rcWork, info.rcMonitor
                            mmi.ptMaxPosition.x = work.left - full.left
                            mmi.ptMaxPosition.y = work.top - full.top
                            mmi.ptMaxSize.x = work.right - work.left
                            mmi.ptMaxSize.y = work.bottom - work.top
                            return True, 0
                    except Exception:
                        pass
                if msg.message == 0x0084:
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    dpr = self.devicePixelRatioF() or 1.0
                    p = self.mapFromGlobal(QPoint_local(x, y, dpr))
                    top = self.findChild(QFrame, "topBar")
                    if top and top.isVisible():
                        org = top.mapTo(self, QPoint_local(0, 0, 1))
                        if org.y() <= p.y() <= org.y() + top.height():
                            w = self.childAt(p)
                            clickable = False
                            while w is not None and w is not self:
                                if isinstance(w, (QAbstractButton, QLineEdit, QComboBox, QAbstractSlider)):
                                    clickable = True; break
                                w = w.parentWidget()
                            if not clickable:
                                return True, 2
        try:
            return super().nativeEvent(event_type, message)
        except (TypeError, ValueError):
            return False, 0


def QPoint_local(x, y, dpr):  # noqa: N802
    from PySide6.QtCore import QPoint
    return QPoint(round(x / dpr), round(y / dpr))


def T_qcolor(hexstr):
    from PySide6.QtGui import QColor
    return QColor(hexstr)
