"""模组配置 · VPP 管理面板。

对应 VPPAdminTools 的两份配置文件（见 ``vpp_doc.py``）：

- 管理员密码 → ``Permissions/credentials.txt``（第一行）
- 超级管理员 → ``Permissions/SuperAdmins/SuperAdmins.txt``（每行一个 Steam64）

只有「保存」才写盘（写前自动留 ``.bak``），与配置页其它功能的语义一致。
密码框**永远不回显**已有值：现有的是摘要时填不了、明文时也不回填，避免
「打开页面就等于改密码」。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from . import vpp_doc as V
from .utils import open_in_explorer
from .widgets import Btn


class VppPage(QWidget):
    """VPP 管理员凭证编辑面板。"""

    notice = Signal(str, str)      # (级别, 文本)
    changeDir = Signal()           # 请求换一个 VPPAdminTools 目录
    dirtyChanged = Signal(bool)    # 面板是否有未保存改动（配置页据此点亮「保存」）

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._root: Path | None = None
        self._saved_ids = ""
        self._perm_ok = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # -- 目录行 ---------------------------------------------------
        self.dir_box = QFrame()
        self.dir_box.setObjectName("vppDir")
        self.dir_box.setStyleSheet(
            f"QFrame#vppDir{{background:{T.PANEL};border:1px solid {T.BORDER};border-radius:3px;}}")
        dh = QHBoxLayout(self.dir_box)
        dh.setContentsMargins(9, 5, 9, 5)
        dh.setSpacing(8)
        key = QLabel("读取目录")
        key.setObjectName("vppKey")
        key.setFont(T.mono_font(8))
        key.setStyleSheet(f"color:{T.MUTED};border:0;")
        self.dir_label = QLabel("—")
        self.dir_label.setObjectName("vppDirVal")
        self.dir_label.setFont(T.mono_font(8))
        self.dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_open = Btn("打开目录", "mini")
        self.btn_open.setFixedHeight(22)
        self.btn_open.setToolTip("在资源管理器里打开 VPPAdminTools 目录")
        self.btn_open.clicked.connect(self._open_dir)
        self.btn_change = Btn("更换目录", "mini")
        self.btn_change.setFixedHeight(22)
        self.btn_change.setToolTip("VPP 不在这个 profiles 目录时，手动指定 VPPAdminTools 目录")
        self.btn_change.clicked.connect(self.changeDir.emit)
        dh.addWidget(key)
        dh.addWidget(self.dir_label, 1)
        dh.addWidget(self.btn_open)
        dh.addWidget(self.btn_change)
        lay.addWidget(self.dir_box)

        # 目录不对时给一句能照做的提示（VPP 可能根本没在当前 profiles 里跑过）
        self.dir_hint = QLabel("")
        self.dir_hint.setWordWrap(True)
        self.dir_hint.setFont(T.mono_font(8))
        self.dir_hint.setStyleSheet(f"color:{T.WARN};")
        self.dir_hint.setVisible(False)
        lay.addWidget(self.dir_hint)

        # -- 管理员密码 -----------------------------------------------
        self.pw_box = self._section("管理员凭证")
        pv = QVBoxLayout()
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(4)
        self.f_password = QLineEdit()
        self.f_password.setObjectName("vppPw")
        self.f_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.f_password.setMaxLength(V.MAX_PASSWORD)
        self.f_password.setPlaceholderText("留空 = 不修改；最多 32 个字符")
        self.f_password.setToolTip(
            "写入 Permissions/credentials.txt 的第一行。\n"
            "按 VPP 官方说明填明文，服务器下次启动时自动转成摘要。")
        self.f_password.textChanged.connect(lambda _t: self._sync_state())
        self.pw_state = QLabel("—")
        self.pw_state.setObjectName("vppState")
        self.pw_state.setFont(T.mono_font(8))
        self.pw_hint = QLabel(
            "按 VPP 官方说明写入明文（32 字符以内）；留空表示保持现有密码不变。")
        self.pw_hint.setWordWrap(True)
        self.pw_hint.setFont(T.mono_font(8))
        self.pw_hint.setStyleSheet(f"color:{T.MUTED};")
        pv.addWidget(self._row("管理员密码", self.f_password))
        pv.addWidget(self.pw_state)
        pv.addWidget(self.pw_hint)
        self.pw_box.layout().addLayout(pv)
        lay.addWidget(self.pw_box)

        # -- 超级管理员 -----------------------------------------------
        self.id_box = self._section("超级管理员")
        iv = QVBoxLayout()
        iv.setContentsMargins(0, 0, 0, 0)
        iv.setSpacing(4)
        self.f_ids = QPlainTextEdit()
        self.f_ids.setObjectName("vppIds")
        self.f_ids.setFont(T.mono_font(9))
        self.f_ids.setFixedHeight(86)
        self.f_ids.setPlaceholderText("每行一个 Steam64 ID，例如 76561198137864659")
        self.f_ids.setToolTip(
            "写入 Permissions/SuperAdmins/SuperAdmins.txt，每行一个。\n"
            "个人账号 Steam64 为 17 位、7656119 开头。")
        self.f_ids.textChanged.connect(lambda: self._sync_state())
        self.id_state = QLabel("—")
        self.id_state.setObjectName("vppState")
        self.id_state.setFont(T.mono_font(8))
        self.id_hint = QLabel("每行一个 Steam64 ID（17 位，7656119 开头）；列表里的所有人都拥有超级管理员权限。")
        self.id_hint.setWordWrap(True)
        self.id_hint.setFont(T.mono_font(8))
        self.id_hint.setStyleSheet(f"color:{T.MUTED};")
        iv.addWidget(self._row("Steam64 ID", self.f_ids))
        iv.addWidget(self.id_state)
        iv.addWidget(self.id_hint)
        self.id_box.layout().addLayout(iv)
        lay.addWidget(self.id_box)
        lay.addStretch(1)

        self.set_root(None)

    # -- 小工具 -------------------------------------------------------
    @staticmethod
    def _section(title: str) -> QFrame:
        box = QFrame()
        box.setObjectName("vppSection")
        box.setStyleSheet(
            f"QFrame#vppSection{{background:{T.PANEL};border:1px solid {T.BORDER};border-radius:3px;}}")
        v = QVBoxLayout(box)
        v.setContentsMargins(9, 7, 9, 9)
        v.setSpacing(6)
        lab = QLabel(title)
        lab.setObjectName("vppSectionTitle")
        lab.setFont(T.disp_font(10))
        lab.setStyleSheet(f"color:{T.ACCENT};border:0;")
        v.addWidget(lab)
        return box

    @staticmethod
    def _row(label: str, widget: QWidget) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        lab = QLabel(label)
        lab.setFixedWidth(96)
        lab.setFont(T.mono_font(9))
        h.addWidget(lab)
        h.addWidget(widget, 1)
        return w

    # -- 上下文 -------------------------------------------------------
    def set_root(self, root: Path | None) -> None:
        self._root = Path(root) if root else None
        self.load()

    def root(self) -> Path | None:
        return self._root

    def load(self) -> None:
        root = self._root
        if root is None:
            self.dir_label.setText("未找到 VPPAdminTools 目录")
            self.dir_label.setToolTip("")
            self.dir_hint.setText(
                "没有可用的候选目录：点「更换目录」指定 VPPAdminTools 所在位置"
                "（服务器 -profiles= 指向的 A_Profiles 下）。")
            self.dir_hint.setVisible(True)
            self._perm_ok = False
            self._saved_ids = ""
            self.f_password.clear()
            self.f_ids.blockSignals(True)
            self.f_ids.setPlainText("")
            self.f_ids.blockSignals(False)
            self._sync_state()
            self.btn_open.setEnabled(False)
            return

        self.dir_label.setText(str(root))
        self.dir_label.setToolTip(str(root))
        self._perm_ok = (root / V.PERMISSIONS).is_dir()
        self.btn_open.setEnabled(True)
        if self._perm_ok:
            self.dir_hint.setVisible(False)
        else:
            self.dir_hint.setText(
                "这个目录里没有 Permissions：点「更换目录」指定 VPP 真正写入的 profiles 目录"
                "（服务器 -profiles= 指向处，里面应有 VPPAdminTools\\Permissions）。")
            self.dir_hint.setVisible(True)

        state, _value = V.credential_state(V.cred_path(root))
        self._cred_state = state
        self.f_password.clear()

        ids = V.read_admins(V.admin_path(root))
        self._saved_ids = "\n".join(ids)
        self.f_ids.blockSignals(True)
        self.f_ids.setPlainText(self._saved_ids)
        self.f_ids.blockSignals(False)
        self._ids_exist = V.admin_path(root).is_file()

        self.f_password.setEnabled(self._perm_ok)
        self.f_ids.setEnabled(self._perm_ok)
        self._sync_state()

    # -- 状态 ---------------------------------------------------------
    def _ids_text(self) -> str:
        return "\n".join(V.split_ids(self.f_ids.toPlainText()))

    def is_dirty(self) -> bool:
        if not self._perm_ok:
            return False
        return bool(self.f_password.text().strip()) or self._ids_text() != self._saved_ids

    def _sync_state(self) -> None:
        if not self._perm_ok:
            msg = ("目录不存在" if self._root is None
                   else f"缺 {V.PERMISSIONS} 目录，先让服务器启动一次生成")
            self.pw_state.setText("✗ " + msg)
            self.pw_state.setStyleSheet(f"color:{T.WARN};")
            self.id_state.setText("✗ " + msg)
            self.id_state.setStyleSheet(f"color:{T.WARN};")
            return

        state = getattr(self, "_cred_state", V.STATE_MISSING)
        typed = bool(self.f_password.text().strip())
        if typed:
            self.pw_state.setText("● 待保存：将写入新密码")
            self.pw_state.setStyleSheet(f"color:{T.WARN};")
        else:
            self.pw_state.setText("○ " + V.STATE_CN.get(state, state))
            self.pw_state.setStyleSheet(f"color:{T.MUTED};")

        ids = V.split_ids(self.f_ids.toPlainText())
        bad = V.bad_ids(ids)
        if bad:
            self.id_state.setText(f"✗ 格式不对：{bad[0]}（应为 17 位、7656119 开头）")
            self.id_state.setStyleSheet(f"color:{T.WARN};")
        elif not ids:
            self.id_state.setText("✗ 至少要有一个管理员 ID")
            self.id_state.setStyleSheet(f"color:{T.WARN};")
        elif self._ids_text() != self._saved_ids:
            self.id_state.setText(f"● 待保存：{len(ids)} 个 ID")
            self.id_state.setStyleSheet(f"color:{T.WARN};")
        else:
            where = "" if getattr(self, "_ids_exist", False) else "（文件尚未生成）"
            self.id_state.setText(f"○ 已设置 {len(ids)} 个{where}")
            self.id_state.setStyleSheet(f"color:{T.MUTED};")

        self.dirtyChanged.emit(self.is_dirty())

    # -- 保存 ---------------------------------------------------------
    def save(self) -> tuple[bool, str]:
        if self._root is None:
            return False, "还没有可用的 VPPAdminTools 目录"
        if not self._perm_ok:
            return False, f"缺 {V.PERMISSIONS} 目录：{self._root}"

        ids = V.split_ids(self.f_ids.toPlainText())
        bad = V.bad_ids(ids)
        if bad:
            return False, "Steam64 ID 格式不对：" + "、".join(bad[:5])
        if not ids:
            # 先把空列表挡住，避免「密码写进去了、ID 却写失败」的半吊子状态
            return False, "至少要保留一个管理员 ID（清空会导致没人能进 VPP）"

        ok, msg = V.save_all(self._root, self.f_password.text(), self.f_ids.toPlainText())
        if ok:
            self.load()           # 重新读一遍：状态标签与脏标记一起归位
            self.notice.emit("ok", "VPP 管理 · " + msg)
        return ok, msg

    def _open_dir(self) -> None:
        if self._root is not None and self._root.is_dir():
            open_in_explorer(self._root)
