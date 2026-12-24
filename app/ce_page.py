"""地图配置 · 安装经济核心文件：可视化编辑 ``cfgeconomycore.xml`` 的 ``<ce>`` 条目。

界面结构
--------
::

    [＋ CE 模板] [＋ 导入文件] [＋ 导入文件夹] [＋ 新建 CE 块] [校验全部] [一键整理] [一键清除 CE] [扫描] [打开地图目录]
    工具行由文档模式与可视化模式共用（CeToolbar）：文档模式只留
    「CE 模板 / 一键清除 CE / 扫描」，可视化模式显示全部按钮
    导入时按文件内容分目录：types → MOD_types，spawnabletypes → MOD_spawnabletypes，
    randompresets → MOD_randompresets，events → MOD_events，其余类型归 MOD_other
    （其他，不登记）；保存后生效
    ┌ MOD_types · 48 个文件 ───────────────────────── [打开] [×] ┐
    │ AC_sample_types.xml    types           ✓ 校验通过          [×] │
    │ FOG_Types.xml          types           ● 已在磁盘          [×] │
    └──────────────────────────────────────────────────────────────┘
    ┌ MOD_spawnabletypes · 2 个文件 ──────────────────── [打开] [×] ┐
    │ FOG_spawnabletypes.xml spawnabletypes  ✓ 校验通过          [×] │
    └──────────────────────────────────────────────────────────────┘
    ┌ MOD_events · 1 个文件 ──────────────────────────── [打开] [×] ┐
    │ expansion_events.xml   events          ✓ 校验通过 · 12 个事件 │
    └──────────────────────────────────────────────────────────────┘

「一键整理」把散落在多个 CE 目录里的文件按类型归档，改写登记，搬空的旧目录删掉。
「一键清除 CE」先弹确认，同意后把 CE 目录里的经济文件全部移到
``_ce_removed/ce-<时间戳>/``（不硬删，随时能捞回来），并清空全部 ``<ce>`` 登记，
回到没装过经济核心的状态。
文件行：双击 = 在资源管理器里定位该文件（文件不在就打开它所在的目录），
右键 = 用默认程序打开 / 定位 / 复制路径 / 取消登记。

本控件不自己存文件：每次改动都把新的 XML 文本通过 ``textReady`` 交回配置页，
由配置页写进编辑器，这样「文档模式 / 可视化模式」共用同一份文本，保存逻辑
（`.bak`、编码、换行）也只有一套。
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .ce_doc import (
    CE_TYPES,
    KIND_FOLDERS,
    OTHER_FOLDER,
    CeDoc,
    Check,
    ClearItem,
    ImportItem,
    MoveItem,
    apply_clear,
    apply_items,
    apply_organize,
    check_file,
    event_report,
    kind_label,
    missing_files,
    is_vanilla_ce_folder,
    plan_clear,
    plan_files,
    plan_folder,
    plan_organize,
    scan_ce,
    trash_dir,
)
from .filedialogs import pick_dir, pick_files as _pick_files
from .utils import open_in_explorer, reveal_path
from .widgets import Btn

ROW_H = 28


def _state_of(check: Check | None, exists: bool) -> tuple[str, str]:
    """返回 (文字, 颜色)。"""
    if check is not None:
        if check.errors:
            return "✗ 校验不通过", T.DANGER
        if check.fixes:
            return f"⚠ 已自动修复 {len(check.fixes)} 处", T.WARN
        return "✓ 校验通过", T.ACCENT
    if exists:
        return "● 已在磁盘", T.TEXT_DIM
    return "✗ 文件缺失", T.DANGER


def _report_height(text: str) -> int:
    """按结果行数给个合适高度，封顶 480，保证「关闭」按钮始终在屏幕内。"""
    n = text.count("\n") + 1
    if n <= 6:
        return 200
    if n <= 16:
        return 300
    if n <= 36:
        return 420
    return 480


class _ReportDialog(QDialog):
    """结果报告弹窗：内容放进只读文本区，超高后靠鼠标滚轮滚动，按钮不再被顶出屏。

    ``primary_label`` 是主按钮文字（默认「关闭」）；给了 ``cancel_label`` 就再多一个
    次要按钮（点击 = reject）。扫描结果用它来放「确认引入 / 关闭」两个按钮。
    """

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        ok: bool,
        text: str,
        primary_label: str = "关闭",
        cancel_label: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        icon = QLabel("✓" if ok else "✗")
        icon.setFont(T.mono_font(12, True))
        icon.setStyleSheet(f"color:{T.ACCENT if ok else T.DANGER};")
        headline = QLabel("处理结果如下：" if ok else "处理未全部成功：")
        headline.setFont(T.mono_font(10, True))
        head.addWidget(icon)
        head.addWidget(headline)
        head.addStretch(1)
        lay.addLayout(head)

        view = QPlainTextEdit()
        view.setObjectName("reportText")
        view.setReadOnly(True)
        view.setFont(T.mono_font(9))
        view.setPlainText(text)
        lay.addWidget(view, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        if cancel_label:
            btn_cancel = Btn(cancel_label, "plain")
            btn_cancel.setFixedWidth(96)
            btn_cancel.clicked.connect(self.reject)
            row.addWidget(btn_cancel)
        btn = Btn(primary_label, "primary")
        btn.setFixedWidth(120 if cancel_label else 96)
        btn.clicked.connect(self.accept)
        row.addWidget(btn)
        lay.addLayout(row)

        self.resize(720, _report_height(text))


class CeToolbar(QWidget):
    """经济核心的工具栏：两个模式共用同一条，按钮位置不随模式跳。

    只负责摆按钮和发信号；具体动作（选文件、确认框、结果报告）都在
    ``CeInstallPage`` 里。设置页收到信号后会先按当前编辑器文本同步一次文档，
    再调用对应方法，所以「文档模式里改了但还没保存」的内容也能参与整理与校验。

    两种模式显示不同按钮（``set_doc_mode``）：
    - 文档模式：只留「CE 模板 / 一键清除 CE / 扫描」；
    - 可视化模式：导入文件 / 导入文件夹 / 新建 CE 块 / 校验全部 / 一键整理 /
      一键清除 CE / 扫描 / 打开目录。
    """

    templateAsked = Signal()
    filesPicked = Signal()
    folderPicked = Signal()
    blockAsked = Signal()
    checkAsked = Signal()
    tidyAsked = Signal()
    clearAsked = Signal()
    scanAsked = Signal()
    openAsked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)

        self.btn_template = Btn("＋ CE 模板", "plain")
        self.btn_files = Btn("＋ 导入文件", "primary")
        self.btn_folder = Btn("＋ 导入文件夹", "plain")
        self.btn_block = Btn("＋ 新建 CE 块", "plain")
        self.btn_check = Btn("校验全部", "plain")
        self.btn_tidy = Btn("一键整理", "plain")
        self.btn_clear = Btn("一键清除 CE", "danger")
        self.btn_scan = Btn("扫描", "plain")
        self.btn_open = Btn("打开地图目录", "ghost")
        for b in (self.btn_template, self.btn_files, self.btn_folder, self.btn_block,
                  self.btn_check, self.btn_tidy, self.btn_clear, self.btn_scan):
            b.setFixedHeight(26)
        self.btn_open.setFixedHeight(26)

        self.btn_template.setToolTip("在 </economycore> 前插入一段 <ce> 模板")
        self.btn_files.setToolTip(
            "选择 types / spawnabletypes / randompresets / events 等文件导入\n"
            "程序按文件内容（根标签）自动分到 MOD_types / MOD_spawnabletypes /\n"
            "MOD_randompresets / MOD_events，其余类型放进 MOD_other（其他，不登记）"
        )
        self.btn_folder.setToolTip(
            "选一个文件夹：递归收集里面的 .xml，按类型分目录复制并逐个登记\n"
            "（CE 只认一层子目录，所以不保留源文件夹层级）"
        )
        self.btn_block.setToolTip("登记一个新的 CE 文件夹（只改 cfgeconomycore.xml 的登记）")
        self.btn_check.setToolTip("重新校验所有已登记文件的 XML 格式")
        self.btn_tidy.setToolTip(
            "把现有各 CE 目录里的文件按类型归到 MOD_types / MOD_spawnabletypes /\n"
            "MOD_randompresets / MOD_events，其余进 MOD_other；同步改写 cfgeconomycore.xml，\n"
            "搬空的旧目录删掉"
        )
        self.btn_clear.setToolTip(
            "清空经济核心：CE 目录里的经济文件全部移到 _ce_removed/ 备份目录，\n"
            "并移除 cfgeconomycore.xml 里全部 <ce> 登记（不碰原版 db/ 与任务根目录）"
        )
        self.btn_scan.setToolTip(
            "重新扫描任务目录里可引入的经济文件（含上次清除后的 _ce_removed 备份），\n"
            "只看不改；扫到之后点「一键整理」即可按类型重新归档引入"
        )
        self.btn_open.setToolTip("在资源管理器里打开地图配置目录")

        h.addWidget(self.btn_template)
        h.addWidget(self.btn_files)
        h.addWidget(self.btn_folder)
        h.addWidget(self.btn_block)
        h.addWidget(self.btn_check)
        h.addWidget(self.btn_tidy)
        h.addWidget(self.btn_clear)
        h.addWidget(self.btn_scan)
        h.addStretch(1)
        h.addWidget(self.btn_open)

        self.btn_template.clicked.connect(self.templateAsked)
        self.btn_files.clicked.connect(self.filesPicked)
        self.btn_folder.clicked.connect(self.folderPicked)
        self.btn_block.clicked.connect(self.blockAsked)
        self.btn_check.clicked.connect(self.checkAsked)
        self.btn_tidy.clicked.connect(self.tidyAsked)
        self.btn_clear.clicked.connect(self.clearAsked)
        self.btn_scan.clicked.connect(self.scanAsked)
        self.btn_open.clicked.connect(self.openAsked)
        self.set_ready(False)

    # -- 外部接口 -----------------------------------------------------
    def set_ready(self, ready: bool) -> None:
        for b in self.buttons():
            b.setEnabled(ready)

    def set_doc_mode(self, doc: bool) -> None:
        """文档模式只留「CE 模板 / 一键清除 CE / 扫描」，其余归可视化模式。"""
        self.btn_template.setVisible(doc)
        for b in (self.btn_files, self.btn_folder, self.btn_block, self.btn_check,
                  self.btn_tidy, self.btn_open):
            b.setVisible(not doc)
        self.btn_clear.setVisible(True)
        self.btn_scan.setVisible(True)

    def set_open_label(self, text: str) -> None:
        if text and self.btn_open.text() != text:
            self.btn_open.setText(text)

    def buttons(self) -> tuple[Btn, ...]:
        """按显示顺序返回全部按钮（测试用）。"""
        return (self.btn_template, self.btn_files, self.btn_folder, self.btn_block,
                self.btn_check, self.btn_tidy, self.btn_clear, self.btn_scan, self.btn_open)


class _FileRow(QFrame):
    """登记列表里的一行。双击 = 在资源管理器里定位文件，右键有更多操作。"""

    activated = Signal(str, str)       # (folder, name) 双击
    ctxOpen = Signal(str, str)         # 用默认程序打开
    ctxReveal = Signal(str, str)       # 资源管理器定位
    ctxCopy = Signal(str, str)         # 复制路径
    ctxDrop = Signal(str, str)         # 取消登记

    def __init__(self, folder: str, name: str, kind: str, state: str, color: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ceFileRow")
        self.setFixedHeight(ROW_H)
        self.folder = folder
        self.name = name
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 0, 6, 0)
        h.setSpacing(8)

        self.name_label = QLabel(name)
        self.name_label.setObjectName("ceFileName")
        self.name_label.setFont(T.mono_font(9))
        self.name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # 标签会吃掉鼠标事件，让双击落到整行上
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        t = CE_TYPES.get(kind)
        chip = QLabel(kind or "未知")
        chip.setObjectName("ceChip")
        chip.setFont(T.mono_font(8))
        chip.setFixedWidth(116)
        chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        chip.setToolTip(
            f"{kind_label(kind)}\n对应原版文件：{t.vanilla}\n{t.note}" if t else f"未知类型：{kind}"
        )
        if t is None:
            chip.setStyleSheet(f"color:{T.WARN};border-color:{T.WARN};")

        self.state_label = QLabel(state)
        self.state_label.setObjectName("ceState")
        self.state_label.setFont(T.mono_font(8))
        self.state_label.setFixedWidth(104)
        self.state_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.state_label.setStyleSheet(f"color:{color};")
        self.state_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        h.addWidget(self.name_label, 1)
        h.addWidget(chip)
        h.addWidget(self.state_label)

    # -- 交互 ---------------------------------------------------------
    def enterEvent(self, event) -> None:  # noqa: N802
        # 鼠标移上去把文件名点亮，暗示这一行可以双击
        self.name_label.setStyleSheet(f"color:{T.ACCENT};")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.name_label.setStyleSheet("")
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.folder, self.name)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        act_open = menu.addAction("打开文件（默认程序）")
        act_reveal = menu.addAction("在资源管理器中定位")
        act_copy = menu.addAction("复制完整路径")
        menu.addSeparator()
        act_drop = menu.addAction("取消登记（不删文件）")
        act_open.triggered.connect(lambda: self.ctxOpen.emit(self.folder, self.name))
        act_reveal.triggered.connect(lambda: self.ctxReveal.emit(self.folder, self.name))
        act_copy.triggered.connect(lambda: self.ctxCopy.emit(self.folder, self.name))
        act_drop.triggered.connect(lambda: self.ctxDrop.emit(self.folder, self.name))
        menu.exec(event.globalPos())
        event.accept()


class _BlockCard(QFrame):
    """一个 ``<ce folder="...">`` 块。"""

    openFolder = Signal(str)
    dropBlock = Signal(str)
    dropFile = Signal(str, str)

    def __init__(self, folder: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ceBlock")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        head = QFrame()
        head.setObjectName("ceBlockHead")
        head.setFixedHeight(ROW_H)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(9, 0, 6, 0)
        hl.setSpacing(8)
        icon = QLabel("▤")
        icon.setFont(T.mono_font(9))
        icon.setStyleSheet(f"color:{T.ACCENT_DIM};")
        name = QLabel(folder)
        name.setObjectName("ceFolder")
        name.setFont(T.mono_font(9, True))
        name.setToolTip(f"CE 文件夹（相对任务目录）：{folder}")
        self.count_label = QLabel("")
        self.count_label.setObjectName("ceCount")
        self.count_label.setFont(T.mono_font(8))
        self.note_label = QLabel("")
        self.note_label.setObjectName("ceCount")
        self.note_label.setFont(T.mono_font(8))
        self.note_label.setStyleSheet(f"color:{T.WARN};")

        btn_open = Btn("打开", "mini")
        btn_open.setFixedSize(46, 20)
        btn_open.setToolTip(f"在资源管理器里打开 {folder}")
        btn_open.clicked.connect(lambda: self.openFolder.emit(folder))
        btn_del = Btn("×", "mini")
        btn_del.setFixedSize(20, 20)
        btn_del.setToolTip("移除这个 CE 块（不会删文件夹与文件）")
        btn_del.clicked.connect(lambda: self.dropBlock.emit(folder))

        hl.addWidget(icon)
        hl.addWidget(name)
        hl.addWidget(self.count_label)
        hl.addWidget(self.note_label)
        hl.addStretch(1)
        hl.addWidget(btn_open)
        hl.addWidget(btn_del)
        outer.addWidget(head)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        outer.addLayout(self.body)


class CeInstallPage(QWidget):
    """经济核心安装视图：登记列表 + 导入。

    工具行已经上移到配置页（``CeToolbar``），本页只留状态行 + 登记卡片。
    每次重建都会用 ``stateChanged(是否可用, 打开按钮文字)`` 把工具行状态同步出去，
    所以文档模式 / 可视化模式看到的按钮位置、启用状态完全一致。
    """

    textReady = Signal(str)        # 新的 cfgeconomycore.xml 文本
    notice = Signal(str, str)      # (级别, 文本) 交给主窗口写日志
    stateChanged = Signal(bool, str)  # (工具行可用?, 打开按钮文字)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mission: Path | None = None
        self._file_path: Path | None = None
        self._doc = CeDoc("")
        self._checks: dict[tuple[str, str], Check] = {}
        self._scroll_seq = 0
        # 测试里把它换成记录函数，避免真的去弹资源管理器 / 启动默认程序
        self._shell_hook = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        self.hint = QLabel("")
        self.hint.setObjectName("ceHint")
        self.hint.setFont(T.mono_font(8))
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

        # -- 列表 -----------------------------------------------------
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.host = QWidget()
        # 重建列表时会删掉当前获得焦点的「×」按钮。焦点一旦落到工具栏按钮上，
        # QScrollArea 会把它当成键盘导航目标、把视图滚到底部——把 host 设为可聚焦，
        # 焦点就停在列表里，不会带着滚动条跑。
        self.host.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.host.setAutoFillBackground(False)
        self.host_lay = QVBoxLayout(self.host)
        self.host_lay.setContentsMargins(0, 0, 8, 8)
        self.host_lay.setSpacing(8)
        scroll.setWidget(self.host)
        self.scroll = scroll
        lay.addWidget(scroll, 1)

        self.empty = QLabel("")
        self.empty.setObjectName("ceEmpty")
        self.empty.setFont(T.mono_font(9))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty, 1)

    # -- 外部接口 -----------------------------------------------------
    def set_context(self, mission: Path | None, file_path: Path | None, text: str) -> None:
        self._mission = mission
        self._file_path = file_path
        self._doc = CeDoc(text)
        self._checks.clear()
        self._rebuild()

    def render(self) -> str:
        return self._doc.render()

    def _open_label(self) -> str:
        """工具行「打开」按钮的文字：直接打开地图配置目录。"""
        return "打开地图目录"

    @property
    def dirty(self) -> bool:
        return self._doc.changed

    # -- 构建 ---------------------------------------------------------
    def _clear(self) -> None:
        # 正在被删掉的按钮如果还拿着焦点，Qt 会把焦点转给别的控件，
        # QScrollArea 又会替那个控件「保证可见」→ 整页滚到底。先把焦点收回列表区。
        fw = self.focusWidget()
        if fw is not None and fw is not self.host and self.host.isAncestorOf(fw):
            self.host.setFocus(Qt.FocusReason.OtherFocusReason)
        while self.host_lay.count():
            item = self.host_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _restore_scroll(self, value: int) -> None:
        """把滚动条放回 rebuild 之前的位置（内容变短了就当到底处理）。"""
        sb = self.scroll.verticalScrollBar()
        sb.setValue(min(int(value), sb.maximum()))
        # 布局在下一轮事件里才最终定高，顺序靠后的 ensureVisible 还会把值改掉，
        # 所以再钉一次；这颗钉子和后来的手动滚动之间用序号区分，不会互相打架。
        self._scroll_seq += 1
        seq = self._scroll_seq
        QTimer.singleShot(0, lambda: self._pin_scroll(seq, value))

    def _pin_scroll(self, seq: int, value: int) -> None:
        if seq != self._scroll_seq:
            return                      # 这中间已经又 rebuild 过或者用户自己滚了
        sb = self.scroll.verticalScrollBar()
        if sb.value() != min(int(value), sb.maximum()):
            sb.setValue(min(int(value), sb.maximum()))

    def _rebuild(self, scroll_delta: int = 0) -> None:
        keep = max(0, self.scroll.verticalScrollBar().value() + int(scroll_delta))
        self._clear()
        has_mission = self._mission is not None and self._mission.is_dir()

        if not has_mission:
            self.stateChanged.emit(False, "打开地图目录")
            self.host.setVisible(False)
            self.empty.setVisible(True)
            self.empty.setText(
                "还没有可用的地图配置目录。\n"
                "请先在「设置 → 运行路径」里指定地图文件（地图文件夹），或到本页的\n"
                "「地图配置目录」确认来源。"
            )
            self.hint.setText("")
            self._restore_scroll(keep)
            return

        self.stateChanged.emit(True, self._open_label())
        self.host.setVisible(True)
        self.empty.setVisible(False)

        blocks = [b for b in self._doc.blocks if not b.removed]
        if not blocks:
            self.host_lay.addStretch(1)
            filler = QLabel(
                "还没有登记任何经济文件。\n\n"
                "点「＋ 导入文件」选择 types / spawnabletypes / randompresets / events 等文件，\n"
                "程序会校验格式、按类型分到 "
                + " / ".join(KIND_FOLDERS.values())
                + " 并自动登记；\n"
                "历史遗留的多个 CE 目录用「一键整理」归到一起；\n"
                "也可以在「文档模式」里手写 <ce> 条目。"
            )
            filler.setObjectName("ceEmpty")
            filler.setFont(T.mono_font(9))
            filler.setAlignment(Qt.AlignmentFlag.AlignCenter)
            filler.setWordWrap(True)
            self.host_lay.addWidget(filler)
        else:
            for blk in blocks:
                self.host_lay.addWidget(self._make_card(blk))
        self.host_lay.addStretch(1)

        n_files = self._doc.file_total()
        gone = missing_files(self._doc, self._mission)
        bits = [f"{len(blocks)} 个 CE 块", f"{n_files} 个文件登记"]
        if gone:
            bits.append(f"{len(gone)} 个文件在磁盘上缺失")
        self.hint.setText(
            "导入的文件按类型分目录（types → MOD_types，spawnabletypes → "
            "MOD_spawnabletypes，randompresets → MOD_randompresets，events → MOD_events），"
            "并登记到 cfgeconomycore.xml；点右上角「保存」后生效\n· "
            + " · ".join(bits) + " · 双击文件行可在资源管理器里定位"
        )
        self.hint.setStyleSheet(f"color:{T.WARN};" if gone else f"color:{T.MUTED};")
        self._restore_scroll(keep)

    # -- 定位文件 -----------------------------------------------------
    def _reveal_file(self, folder: str, name: str) -> None:
        """双击文件行：在资源管理器里定位到该文件（文件不在就打开它所在的目录）。"""
        if self._mission is None:
            return
        path = self._mission / folder / name
        if path.is_file():
            if self._shell_hook is not None:       # 测试里替换掉，别真弹资源管理器
                self._shell_hook("reveal", path)
            else:
                reveal_path(path)
            self.notice.emit("info", f"经济核心：已在资源管理器中定位 {folder}/{name}")
            return
        target = path.parent if path.parent.is_dir() else self._mission
        if self._shell_hook is not None:
            self._shell_hook("open", target)
        else:
            open_in_explorer(target)
        self.notice.emit("dim", f"经济核心：{folder}/{name} 不在磁盘上，已打开 {target.name}/")

    def _open_file_default(self, folder: str, name: str) -> None:
        """用系统默认程序打开该文件（右键菜单里的「打开文件」）。"""
        if self._mission is None:
            return
        path = self._mission / folder / name
        if not path.is_file():
            self.notice.emit("dim", f"经济核心：{folder}/{name} 不在磁盘上")
            return
        if self._shell_hook is not None:
            self._shell_hook("launch", path)
        else:
            try:
                os.startfile(str(path))  # noqa: S606
            except OSError as exc:  # pragma: no cover - 取决于系统关联
                self.notice.emit("err", f"无法打开 {name}：{exc}")
                return
        self.notice.emit("info", f"经济核心：已用默认程序打开 {folder}/{name}")

    def _copy_path(self, folder: str, name: str) -> None:
        if self._mission is None:
            return
        path = str(self._mission / folder / name)
        QApplication.clipboard().setText(path)
        self.notice.emit("info", f"经济核心：已复制路径 {path}")

    def _make_card(self, blk) -> _BlockCard:  # noqa: ANN001
        card = _BlockCard(blk.folder)
        card.count_label.setText(f"· {len(blk.files)} 个文件")
        folder_dir = (self._mission / blk.folder) if self._mission else None
        if folder_dir is not None and not folder_dir.is_dir():
            card.note_label.setText("· 目录不存在")
            card.note_label.setToolTip(f"磁盘上找不到 {folder_dir}")
        else:
            card.note_label.setText("")
        card.openFolder.connect(self._open_folder)
        card.dropBlock.connect(self._confirm_drop_block)
        card.dropFile.connect(self._drop_file)

        for f in blk.files:
            path = (self._mission / blk.folder / f.name) if self._mission else None
            exists = bool(path and path.is_file())
            chk = self._checks.get((blk.folder, f.name))
            text, color = _state_of(chk, exists)
            row = _FileRow(blk.folder, f.name, f.type, text, color)
            tip = str(path) if path else f.name
            if chk is not None:
                extra = (chk.fixes + chk.errors + chk.notes)
                if extra:
                    tip += "\n\n" + "\n".join(extra)
            row.setToolTip(tip + "\n\n双击 = 在资源管理器中定位该文件；右键有更多操作")
            row.name_label.setToolTip(row.toolTip())
            row.activated.connect(self._reveal_file)
            row.ctxOpen.connect(self._open_file_default)
            row.ctxReveal.connect(self._reveal_file)
            row.ctxCopy.connect(self._copy_path)
            row.ctxDrop.connect(lambda fo, na, r=row: self._drop_row(fo, na, r))
            btn = Btn("×", "mini")
            btn.setFixedSize(20, 20)
            btn.setToolTip("只取消登记，不删除文件")
            btn.clicked.connect(
                lambda _=False, fo=blk.folder, na=f.name, r=row: self._drop_row(fo, na, r)
            )
            row.layout().addWidget(btn)
            card.body.addWidget(row)

        if not blk.files:
            tip = QLabel("（这个 CE 块没有登记任何文件）")
            tip.setObjectName("ceHint")
            tip.setFont(T.mono_font(8))
            tip.setStyleSheet(f"color:{T.MUTED};padding:6px 10px;")
            card.body.addWidget(tip)
        return card

    # -- 导入 ---------------------------------------------------------
    def pick_files(self) -> None:
        files = _pick_files(self.window(), "选择经济文件（types / spawnabletypes / randompresets / events …）", "", "*.xml")
        if files:
            self.report(*self.install_files(files), "导入文件")

    def pick_folder(self) -> None:
        folder = pick_dir(self.window(), "选择要导入的 CE 文件夹")
        if folder:
            self.report(*self.install_folder(folder), "导入文件夹")

    def install_files(self, paths: list[str | Path]) -> tuple[bool, str]:
        """导入一批文件：校验 → 按类型分目录复制 → 登记。返回 (是否成功, 报告)。"""
        if self._mission is None:
            return False, "还没有确定地图配置目录"
        items = plan_files([Path(p) for p in paths], self._mission)
        return self._finish(items)

    def install_folder(self, folder: str | Path) -> tuple[bool, str]:
        """导入一个文件夹：递归收集 .xml 后按类型分目录（不建子目录）。"""
        if self._mission is None:
            return False, "还没有确定地图配置目录"
        items = plan_folder(Path(folder), self._mission)
        if not items:
            return False, "这个文件夹里没有可导入的 .xml 文件"
        return self._finish(items)

    def _finish(self, items: list[ImportItem]) -> tuple[bool, str]:
        if not items:
            return False, "没有可导入的文件"
        written, problems = apply_items(items)
        lines: list[str] = []
        added = 0
        for it in items:
            if it.action == "跳过":
                lines.append(f"✗ {it.src.name}：{it.reason}")
                continue
            if it.register:
                ok, msg = self._doc.add_file(it.ce_folder, it.dest.name, it.kind)
                if ok:
                    added += 1
            else:
                ok, msg = True, "其他类型，未登记"
            if it.check is not None:
                self._checks[(it.ce_folder, it.dest.name)] = it.check
            tag = "✓" if ok else "·"
            detail = ""
            if it.check is not None and it.check.fixes:
                detail = "（" + "；".join(it.check.fixes) + "）"
            elif it.check is not None and it.check.notes:
                detail = "（" + "；".join(it.check.notes) + "）"
            suffix = "" if it.register else " · 需手动配置"
            lines.append(
                f"{tag} {it.dest.name} → {it.ce_folder}/ · {kind_label(it.kind)}"
                f" · {it.action}{detail}{suffix}"
            )
        for p in problems:
            lines.append(f"✗ {p}")

        # 事件文件导完立刻查一遍刷新点：fixed 事件没有 cfgeventspawns 分组时，
        # 引擎会安静地加载但不刷，光看「登记成功」是发现不了的。
        event_texts = [
            it.check.text for it in items
            if it.action != "跳过" and it.kind == "events" and it.check is not None
        ]
        if event_texts and self._mission is not None:
            lines.append("")
            lines.append("— 事件刷新点检查 —")
            lines.extend(event_report(self._mission, event_texts))

        self._rebuild()
        if added:
            self.textReady.emit(self.render())
            self.notice.emit("info", f"经济核心：已登记 {added} 个文件（保存后生效）")
        ok = written > 0
        head = f"已写入 {written} 个文件，登记 {added} 个"
        return ok, head + "\n\n" + "\n".join(lines)

    # -- 一键整理 -----------------------------------------------------
    def plan_tidy(self) -> list[MoveItem]:
        """算出整理方案（不碰磁盘），测试和确认框都用它。"""
        if self._mission is None:
            return []
        return plan_organize(self._mission, self._doc)

    def ask_organize(self) -> None:
        if self._mission is None:
            return
        items = self.plan_tidy()
        actions = [i for i in items if i.action in ("移动", "登记")]
        if not actions:
            self.report(
                False,
                "没有需要整理的文件：现有 CE 目录已经按类型分好，且都已登记。",
                "一键整理",
            )
            return
        moves = [i for i in actions if i.action == "移动"]
        regs = [i for i in actions if i.action == "登记"]
        groups: dict[str, int] = {}
        others = 0
        for it in moves:
            if it.other:
                others += 1
                continue
            groups[it.to_folder] = groups.get(it.to_folder, 0) + 1
        olds = sorted({i.from_folder for i in moves})
        body = "\n".join(f"· {k}：{v} 个文件" for k, v in sorted(groups.items()))
        if others:
            body += f"\n· {OTHER_FOLDER}（其他，手动配置）：{others} 个文件"
        if regs:
            body += f"\n· 补登记（已在正确目录但未登记）：{len(regs)} 个文件"
        extra_note = ""
        if others:
            extra_note = (
                "\n\n其中 " + str(others) + " 个是 types / spawnabletypes / randompresets / "
                "events 以外的 xml（事件刷新点、全局变量等），会放进 "
                + OTHER_FOLDER + "，不做 CE 引入，需要手动配置。"
            )
        if regs:
            extra_note += (
                "\n\n另有 " + str(len(regs)) + " 个文件已经在 MOD_types / "
                "MOD_spawnabletypes / MOD_randompresets / MOD_events 里，只是还没登记进 "
                "cfgeconomycore.xml，这次会一并补登记（文件不移动）。"
            )
        box = QMessageBox(self.window())
        box.setWindowTitle("一键整理")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"整理 {len(actions)} 个文件（{len(moves)} 个归档、{len(regs)} 个补登记）？")
        box.setInformativeText(
            f"来源目录：{'、'.join(olds) if olds else '（无文件移动，仅补登记）'}\n\n归到：\n{body}{extra_note}\n\n"
            "cfgeconomycore.xml 里的登记会同步更新；"
            "搬空的旧目录会被删除（非空的保留）。保存后生效。"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            self.report(*self.organize(), "一键整理")

    def organize(self) -> tuple[bool, str]:
        """按类型归档全部 CE 文件、补登记已就位未登记的文件，并删掉搬空的旧目录。"""
        if self._mission is None:
            return False, "还没有确定地图配置目录"
        items = self.plan_tidy()
        actions = [i for i in items if i.action in ("移动", "登记")]
        if not actions:
            return False, "没有需要整理的文件：现有 CE 目录已经按类型分好，且都已登记。"
        done, problems, gone_dirs = apply_organize(items, self._doc, self._mission)
        self._checks.clear()

        lines: list[str] = []
        groups: dict[str, list[MoveItem]] = {}
        for it in actions:
            groups.setdefault(it.to_folder, []).append(it)
        regs = [i for i in actions if i.action == "已登记"]
        other_items = [i for i in actions if i.other]
        for folder in sorted(groups):
            files = groups[folder]
            srcs = sorted({i.from_folder for i in files if i.action == "已移动"})
            moved = sum(1 for i in files if i.action == "已移动")
            regged = sum(1 for i in files if i.action == "已登记")
            tag = "（其他，未引入 CE）" if folder == OTHER_FOLDER else ""
            extra = "" if all(i.registered for i in files) else "（含未登记文件，仍未登记）"
            parts = []
            if moved:
                parts.append(f"{moved} 个文件 ← {'、'.join(srcs)}")
            if regged:
                parts.append(f"{regged} 个文件补登记")
            if not parts:
                continue
            lines.append(f"✓ {folder} · {'、'.join(parts)}{extra}{tag}")
        for it in items:
            if it.action == "跳过":
                lines.append(f"· {it.from_folder}/{it.name}：未处理 —— {it.reason}")
        for p in problems:
            lines.append(f"✗ {p}")
        if gone_dirs:
            lines.append("已删除空目录：" + "、".join(gone_dirs))
        if regs:
            names = "\n".join(f"   · {i.name}（{i.to_folder}/）" for i in regs)
            lines.append("\n✓ 补登记了 " + str(len(regs)) + " 个已就位但未登记的文件：\n" + names)
        if other_items:
            names = "\n".join(
                f"   · {i.name}（{i.from_folder}/）" for i in other_items
            )
            lines.append(
                "\n⚠ 有 " + str(len(other_items)) + " 个文件不属于 "
                "types/spawnabletypes/randompresets/events，已放进 " + OTHER_FOLDER
                + "（其他），未做 CE 引入，需要手动配置：\n" + names
            )

        self._rebuild()
        if done:
            self.textReady.emit(self.render())
            self.notice.emit("info", f"经济核心：已整理 {done} 个文件（保存后生效）")
        head = f"已整理 {done} 个文件" + (f"，删掉 {len(gone_dirs)} 个空目录" if gone_dirs else "")
        return done > 0, head + "\n\n" + "\n".join(lines)

    # -- 一键清除 -----------------------------------------------------
    def plan_clear_list(self) -> list[ClearItem]:
        """列出所有将被清除的 CE 文件（不碰磁盘）。"""
        if self._mission is None:
            return []
        return plan_clear(self._mission, self._doc)

    def ask_clear(self) -> None:
        if self._mission is None:
            return
        items = self.plan_clear_list()
        if not items:
            self.report(False, "没有需要清除的文件：CE 目录里已经没有经济文件了。",
                        "一键清除 CE")
            return
        n_reg = sum(1 for i in items if i.registered)
        n_total = len(items)
        folders = sorted({i.folder for i in items})
        box = QMessageBox(self.window())
        box.setWindowTitle("一键清除 CE")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"清除经济核心所有用 CE 引入的文件？")
        box.setInformativeText(
            f"将把 {n_total} 个文件（其中 {n_reg} 个已登记）移出经济核心：\n"
            f"{'、'.join(folders)}\n\n"
            f"文件会备份到任务目录的 _ce_removed/ce-<时间戳>/ 下（不硬删，可找回），\n"
            f"cfgeconomycore.xml 里的模组 <ce> 登记会移除；\n"
            f"原版 db/ 与 <ce folder=\"db\"> 等原版登记、classes/defaults 骨架都保留。保存后生效。"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            self.report(*self.clear_ce(), "一键清除 CE")

    def clear_ce(self) -> tuple[bool, str]:
        """清空经济核心：文件移到备份目录，登记全清，恢复到默认状态。"""
        if self._mission is None:
            return False, "还没有确定地图配置目录"
        items = self.plan_clear_list()
        if not items:
            return False, "没有需要清除的文件：CE 目录里已经没有经济文件了。"
        trash = trash_dir(self._mission)
        done, problems, gone_dirs = apply_clear(items, self._mission, trash)
        # 只移除模组 <ce> 登记；原版 <ce folder="db"> 等原版部分保留
        removed_n, _gone = self._doc.remove_module_blocks()
        kept = [f for f in self._doc.folders() if is_vanilla_ce_folder(f)]
        self._checks.clear()

        lines = [f"✓ 已移出 {done} 个文件 → {trash.name}/"]
        if gone_dirs:
            lines.append("已删除空目录：" + "、".join(gone_dirs))
        for p in problems:
            lines.append(f"✗ {p}")
        lines.append(
            f"\ncfgeconomycore.xml 已移除 {removed_n} 个模组 <ce> 登记"
            + (f"，原版登记保留：{'、'.join(kept)}" if kept else "")
            + "。"
            "\n要重新引入，点「一键整理」即可把备份目录里的文件按类型重新归档登记。"
        )

        self._rebuild()
        if done:
            self.textReady.emit(self.render())
            self.notice.emit("info", f"经济核心：已清除 {done} 个文件（保存后生效）")
        return done > 0, "\n".join(lines)

    # -- 扫描 ---------------------------------------------------------
    def scan(self) -> tuple[bool, str]:
        """重新扫描任务目录里可引入的经济文件（含上次清除的备份），返回报告。"""
        if self._mission is None:
            return False, "还没有确定地图配置目录"
        rows = scan_ce(self._mission, self._doc)
        if not rows:
            return False, "没有扫描到可引入的 .xml 经济文件。"
        by_kind: dict[str, int] = {}
        for r in rows:
            by_kind[r.kind or "未识别"] = by_kind.get(r.kind or "未识别", 0) + 1
        lines = [f"共扫描到 {len(rows)} 个文件：" + "、".join(
            f"{k} {v}" for k, v in sorted(by_kind.items()))]
        lines.append("")
        for r in rows:
            mark = "✓已登记" if r.registered else (" 待引入" if r.ok else "✗坏文件")
            lines.append(f"{mark}  {r.folder}/{r.name}  ·  {r.kind or r.root or '未知'}")
        lines.append("\n点「确认引入」可把这些文件按类型归档并登记进 cfgeconomycore.xml。")
        return True, "\n".join(lines)

    def scan_flow(self) -> None:
        """扫描并弹出带「确认引入」的结果窗：确认后直接执行整理（归档 + 补登记）。"""
        ok, text = self.scan()
        if not ok:
            self.report(False, text, "扫描")
            return
        dlg = _ReportDialog(
            self.window(), "扫描完成", True, text,
            primary_label="确认引入", cancel_label="关闭",
        )
        dlg.exec()
        if dlg.result() == QDialog.DialogCode.Accepted:
            self.report(*self.organize(), "一键整理")

    # -- 条目操作 -----------------------------------------------------
    def ask_block(self) -> None:
        name, ok = QInputDialog.getText(
            self.window(), "新建 CE 块",
            "CE 文件夹名（相对任务目录，例如 MOD_types 或自定义名称）：",
        )
        if ok and name.strip():
            self.add_block(name.strip())

    def add_block(self, folder: str) -> tuple[bool, str]:
        ok, msg = self._doc.add_block(folder)
        if ok:
            self._rebuild()
            self.textReady.emit(self.render())
        return ok, msg

    def _confirm_drop_block(self, folder: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("移除 CE 块")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"从 cfgeconomycore.xml 里移除「{folder}」这个 CE 块？")
        box.setInformativeText("只取消登记，文件夹和里面的文件都不会删除。保存后生效。")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            self.drop_block(folder)

    def drop_block(self, folder: str) -> tuple[bool, str]:
        ok, msg = self._doc.remove_block(folder)
        if ok:
            for key in [k for k in self._checks if k[0] == folder]:
                self._checks.pop(key, None)
            self._rebuild()
            self.textReady.emit(self.render())
        return ok, msg

    def _drop_file(self, folder: str, name: str, row_y: int | None = None) -> None:
        ok, msg = self.drop_file(folder, name, row_y)
        if ok:
            self.notice.emit("info", f"经济核心：{msg}")

    def _drop_row(self, folder: str, name: str, row: QWidget) -> None:
        """行上的「×」/ 右键菜单：删之前先记下这行在内容里的 y。

        这里必须当场取坐标——列表一重建，row 这个 C++ 对象就没了，
        再去 mapTo 会直接踩空指针。
        """
        try:
            y: int | None = row.mapTo(self.host, QPoint(0, 0)).y()
        except (RuntimeError, AttributeError):
            y = None
        self._drop_file(folder, name, y)

    def _row_delta(self, row_y: int | None) -> int:
        """被删掉的那行在视口上方时，滚动条要少走一行。

        否则列表整体上移一格，用户盯着的那些文件会突然窜一下——看起来又像"跳了"。
        """
        if row_y is None:
            return 0
        return -ROW_H if row_y < self.scroll.verticalScrollBar().value() else 0

    def drop_file(self, folder: str, name: str, row_y: int | None = None) -> tuple[bool, str]:
        ok, msg = self._doc.remove_file(folder, name)
        if ok:
            self._checks.pop((folder, name), None)
            self._rebuild(self._row_delta(row_y))
            self.textReady.emit(self.render())
        return ok, msg

    # -- 校验 ---------------------------------------------------------
    def check_all(self) -> tuple[int, int, str]:
        """校验所有登记的文件，返回 (通过数, 总数, 报告)。"""
        if self._mission is None:
            return 0, 0, "还没有确定地图配置目录"
        lines: list[str] = []
        passed = 0
        files = self._doc.all_files()
        for folder, f in files:
            path = self._mission / folder / f.name
            if not path.is_file():
                lines.append(f"✗ {folder}/{f.name}：磁盘上找不到该文件")
                self._checks.pop((folder, f.name), None)
                continue
            chk = check_file(path, f.type if f.type in CE_TYPES else "")
            self._checks[(folder, f.name)] = chk
            if chk.ok:
                passed += 1
            lines.append(f"{'✓' if chk.ok else '✗'} {folder}/{f.name}：{chk.summary()}")
        self._rebuild()
        head = f"{passed}/{len(files)} 个文件通过校验"
        return passed, len(files), head + ("\n\n" + "\n".join(lines) if lines else "")

    def check_flow(self) -> None:
        """校验全部：只有发现失败文件才弹窗；全部通过就只写一条日志，不弹多余的窗。"""
        passed, total, detail = self.check_all()
        if total == 0:
            self.notice.emit("dim", "经济核心：没有登记任何经济文件，无需校验。")
            return
        bad = [ln for ln in detail.splitlines() if ln.startswith("✗")]
        if not bad:
            self.notice.emit("ok", f"经济核心：全部 {total} 个文件都通过校验，没有问题。")
            return
        head = f"{passed}/{total} 个文件通过校验"
        body = f"{head}\n\n有 {len(bad)} 个文件未通过校验：\n\n" + "\n".join(bad)
        dlg = _ReportDialog(self.window(), "一键校验", False, body)
        dlg.exec()

    # -- 杂项 ---------------------------------------------------------
    def open_dir(self) -> None:
        if self._mission is not None:
            open_in_explorer(self._mission)

    def _open_folder(self, folder: str) -> None:
        if self._mission is not None:
            open_in_explorer(self._mission / folder)

    def report(self, ok: bool, text: str, title: str) -> None:
        dlg = _ReportDialog(self.window(), title + ("完成" if ok else "未完成"), ok, text)
        dlg.exec()
