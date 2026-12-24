"""「示例参考」页：把内置讲义原样显示出来（只读，不参与保存）。

内容在 ``samples_text.py`` 里硬编码，不读任何外部文件 —— 用户要求
「写入程序里，不用借助任何文件」。这里只负责摆版：
标题 + 一句说明 + 等宽滚动区（不折行，注释才对得齐）。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from . import samples_text as S
from . import theme as T


class SamplePage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        self.title = QLabel(S.TITLE)
        self.title.setFont(T.disp_font(10))
        self.title.setStyleSheet(f"color:{T.ACCENT};")

        self.sub = QLabel(S.SUBTITLE)
        self.sub.setWordWrap(True)
        self.sub.setFont(T.mono_font(8))
        self.sub.setStyleSheet(f"color:{T.MUTED};")

        self.view = QPlainTextEdit()
        self.view.setObjectName("docEditor")
        self.view.setReadOnly(True)
        self.view.setFont(T.mono_font(9))
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setPlainText(S.SAMPLE_TEXT)
        self.view.setToolTip("只读讲义：可以选中复制，但改不到任何文件")
        self.view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)

        self.foot = QLabel(
            f"共 {len(S.SAMPLE_TEXT.splitlines())} 行 · 只读 · 不影响服务器，也不参与「保存」")
        self.foot.setFont(T.mono_font(8))
        self.foot.setStyleSheet(f"color:{T.MUTED};")

        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.foot)
