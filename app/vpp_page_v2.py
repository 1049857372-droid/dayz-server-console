"""v2 · VPP 配置页面（图标化、对齐的紧凑布局）。

对应 VPPAdminTools 的两份配置文件（读写逻辑复用 ``app/vpp_doc.py``）：

- 管理员密码 → ``<模组存档目录>/VPPAdminTools/Permissions/credentials.txt``（第一行明文）
- 超级管理员 → ``<模组存档目录>/VPPAdminTools/Permissions/SuperAdmins/SuperAdmins.txt``（每行一个 Steam64）

只有点「保存」才写盘（写前自动留 ``.bak``）。密码框永远不回显已有值：
留空 = 不修改。读取目录不单独保存，始终跟随当前工作区的模组存档目录绑定
（A_Profiles / 设置里的「覆盖 A_Profiles」）下的 ``VPPAdminTools``。
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme_v2 as T
from . import vpp_doc as V
from .ui_icons import IconBadge

# 左列：图标徽章 28 + 间距 10 + 标签 96 + 间距 10 → 输入框/状态行对齐基准
_BADGE = 28
_GAP = 10
_LABEL_W = 96
_INDENT = _BADGE + _GAP + _LABEL_W + _GAP


def _btn(text: str, kind: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(f"btn{kind[0].upper()}{kind[1:]}")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class VppPage(QWidget):
    """VPP 配置凭证编辑页（v2 主题）。"""

    MAX_PASSWORD = V.MAX_PASSWORD

    def __init__(self, win) -> None:
        super().__init__()
        self.win = win
        self.ws = getattr(win, "ws", None)
        self._root: Path | None = None
        self._perm_ok = False
        self._saved_ids = ""
        self._cred_state = V.STATE_MISSING
        self._ids_exist = False
        self._build()
        self.reload()

    # ---------- 构建 ----------
    @staticmethod
    def _panel(title: str, hint: str = "") -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        box = QFrame()
        box.setObjectName("panel")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 13, 16, 14)
        lay.setSpacing(10)
        head = QFrame()
        head.setObjectName("panelHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 2)
        hl.setSpacing(8)
        t = QLabel(title)
        t.setObjectName("panelTitle")
        t.setFont(T.disp_font(10, True))
        hl.addWidget(t)
        h = QLabel(hint)
        h.setObjectName("panelHint")
        hl.addWidget(h)
        hl.addStretch(1)   # 右侧留给操作按钮（保存 / 打开目录）
        lay.addWidget(head)
        return box, lay, hl

    @staticmethod
    def _card() -> tuple[QFrame, QVBoxLayout]:
        box = QFrame()
        box.setObjectName("vppCard")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(6)
        return box, lay

    @staticmethod
    def _label(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setObjectName("vppFieldLabel")
        lb.setFixedWidth(_LABEL_W)
        return lb

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        top, body, head_lay = self._panel("VPP 配置", "VPPAdminTools 管理员凭证 · 保存前自动备份")

        # 右上角只留「保存结果 + 保存」（与 CFG 设置页同构）；打开目录改为双击下方路径
        self.lbl_saved = QLabel("")
        self.lbl_saved.setObjectName("vppHint")
        head_lay.addWidget(self.lbl_saved)
        self.btn_save = _btn("保存 VPP 配置", "primary")
        self.btn_save.setFixedHeight(30)
        self.btn_save.setMinimumWidth(118)
        self.btn_save.clicked.connect(self.save)
        head_lay.addWidget(self.btn_save)

        # 目录行：图标 + 「模组存档目录」+ 路径
        dbox = QFrame()
        dbox.setObjectName("vppDir")
        dbox.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        dbox.setToolTip(
            "VPP 读取目录自动跟随「模组存档目录」（A_Profiles）绑定：\n"
            "<模组存档目录>\\VPPAdminTools\n"
            "在设置里「覆盖 A_Profiles」或更换工作区后会同步切换。"
        )
        dh = QHBoxLayout(dbox)
        dh.setContentsMargins(12, 8, 8, 8)
        dh.setSpacing(_GAP)
        dh.addWidget(IconBadge("folder"))
        key = QLabel("模组存档目录")
        key.setObjectName("vppDirKey")
        key.setFixedWidth(_LABEL_W)
        dh.addWidget(key)
        self.dir_label = QLabel("—")
        self.dir_label.setObjectName("vppDirVal")
        self.dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.dir_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dir_label.setToolTip("双击打开 VPPAdminTools 目录")
        self.dir_label.installEventFilter(self)
        dh.addWidget(self.dir_label, 1)
        body.addWidget(dbox)

        self.dir_hint = QLabel("")
        self.dir_hint.setObjectName("vppWarn")
        self.dir_hint.setWordWrap(True)
        self.dir_hint.setVisible(False)
        body.addWidget(self.dir_hint)

        # 管理员凭证
        pw_card, pw_lay = self._card()
        pw_tip = (
            "写入 Permissions/credentials.txt 的第一行。\n"
            "按 VPP 官方说明填明文（最多 32 字符），服务器下次启动时自动转成摘要。"
        )
        pw_card.setToolTip(pw_tip)
        pw_row = QHBoxLayout()
        pw_row.setSpacing(_GAP)
        pw_row.addWidget(IconBadge("key"))
        pw_row.addWidget(self._label("管理员密码"))
        self.f_password = QLineEdit()
        self.f_password.setObjectName("vppInput")
        self.f_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.f_password.setMaxLength(self.MAX_PASSWORD)
        self.f_password.setPlaceholderText("留空不改 · 最多 32 字符")
        self.f_password.setToolTip(pw_tip)
        self.f_password.textChanged.connect(lambda _t: self._sync_state())
        pw_row.addWidget(self.f_password, 1)
        pw_lay.addLayout(pw_row)
        self.pw_state = QLabel("—")
        self.pw_state.setObjectName("vppState")
        pw_st = QHBoxLayout()
        pw_st.setSpacing(0)
        pw_st.addSpacing(_INDENT)
        pw_st.addWidget(self.pw_state, 1)
        pw_lay.addLayout(pw_st)
        body.addWidget(pw_card)

        # 超级管理员
        id_card, id_lay = self._card()
        id_tip = (
            "写入 Permissions/SuperAdmins/SuperAdmins.txt，每行一个 Steam64 ID。\n"
            "个人账号 Steam64 为 17 位、7656119 开头；列表里的所有人都拥有超级管理员权限。"
        )
        id_card.setToolTip(id_tip)
        id_row = QHBoxLayout()
        id_row.setSpacing(_GAP)
        id_row.addWidget(IconBadge("user"), 0, Qt.AlignmentFlag.AlignTop)
        id_lab = self._label("Steam64 ID")
        id_lab.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        id_lab.setContentsMargins(0, 6, 0, 0)
        id_row.addWidget(id_lab, 0, Qt.AlignmentFlag.AlignTop)
        self.f_ids = QPlainTextEdit()
        self.f_ids.setObjectName("vppIds")
        self.f_ids.setFont(T.mono_font(9))
        self.f_ids.setFixedHeight(92)
        self.f_ids.setPlaceholderText("每行一个 Steam64 ID")
        self.f_ids.setToolTip(id_tip)
        self.f_ids.textChanged.connect(self._sync_state)
        id_row.addWidget(self.f_ids, 1)
        id_lay.addLayout(id_row)
        self.id_state = QLabel("—")
        self.id_state.setObjectName("vppState")
        id_st = QHBoxLayout()
        id_st.setSpacing(0)
        id_st.addSpacing(_INDENT)
        id_st.addWidget(self.id_state, 1)
        id_lay.addLayout(id_st)
        body.addWidget(id_card)

        body.addStretch(1)
        root.addWidget(top, 1)

    # ---------- 目录解析 ----------
    def _auto_root(self) -> Path:
        profiles = getattr(self.ws, "profiles_dir", None) or Path("A_Profiles")
        return Path(profiles) / "VPPAdminTools"

    def _resolve_root(self) -> Path:
        """VPPAdminTools 目录始终跟随模组存档目录（ws.profiles_dir）绑定。"""
        return self._auto_root()

    def bind(self, ws) -> None:
        self.ws = ws
        self.reload()

    def reload(self) -> None:
        """重新解析 VPPAdminTools 目录并读取两份配置。"""
        root = self._resolve_root()
        self._root = root
        self._perm_ok = (root / V.PERMISSIONS).is_dir()
        self.dir_label.setText(str(root))
        self.dir_label.setToolTip(f"{root}\n双击打开所在目录")
        self._saved_ids = ""
        self.lbl_saved.setText("")

        if root.is_dir() and self._perm_ok:
            self.dir_hint.setVisible(False)
        elif root.is_dir():
            self.dir_hint.setText(
                "此目录缺 Permissions 子目录：请检查「模组存档目录」绑定"
                "（服务器 -profiles= 指向处应有 VPPAdminTools\\Permissions）。"
            )
            self.dir_hint.setVisible(True)
        else:
            self.dir_hint.setText(
                "当前「模组存档目录」下还没有 VPPAdminTools：服务器首次启动并加载 VPPAdminTools 后会自动生成。"
            )
            self.dir_hint.setVisible(True)

        if root.is_dir() and self._perm_ok:
            state, _value = V.credential_state(V.cred_path(root))
            self._cred_state = state
            ids = [x for x in V.read_admins(V.admin_path(root)) if V.valid_steam_id(x)]
            self._saved_ids = "\n".join(ids)
            self._ids_exist = V.admin_path(root).is_file()
        else:
            self._cred_state = V.STATE_MISSING
            ids = []
            self._ids_exist = False

        self.f_password.blockSignals(True)
        self.f_password.clear()
        self.f_password.blockSignals(False)
        self.f_ids.blockSignals(True)
        self.f_ids.setPlainText(self._saved_ids)
        self.f_ids.blockSignals(False)

        self.f_password.setEnabled(self._perm_ok)
        self.f_ids.setEnabled(self._perm_ok)
        self.btn_save.setEnabled(self._perm_ok)
        self._sync_state()

    # ---------- 状态 ----------
    def _ids_text(self) -> str:
        return "\n".join(V.split_ids(self.f_ids.toPlainText()))

    def is_dirty(self) -> bool:
        if not self._perm_ok:
            return False
        return bool(self.f_password.text().strip()) or self._ids_text() != self._saved_ids

    def _sync_state(self, *_args) -> None:
        if not self._perm_ok:
            if self._root is None:
                msg = "目录不存在"
            elif self._root.is_dir():
                msg = f"缺 {V.PERMISSIONS} 目录，先让服务器启动一次生成"
            else:
                msg = "目录不存在（先启动一次服务器让 VPP 生成）"
            self.pw_state.setText("✗ " + msg)
            self.pw_state.setProperty("warn", True)
            self.id_state.setText("✗ " + msg)
            self.id_state.setProperty("warn", True)
            self._repolish(self.pw_state)
            self._repolish(self.id_state)
            return

        state = self._cred_state
        if self.f_password.text().strip():
            self.pw_state.setText("● 待保存：将写入新密码")
            self.pw_state.setProperty("warn", True)
        else:
            self.pw_state.setText("○ " + V.STATE_CN.get(state, state))
            self.pw_state.setProperty("warn", False)
        self._repolish(self.pw_state)

        ids = V.split_ids(self.f_ids.toPlainText())
        bad = V.bad_ids(ids)
        if bad:
            self.id_state.setText(f"✗ 格式不对：{bad[0]}（应为 17 位、7656119 开头）")
            self.id_state.setProperty("warn", True)
        elif not ids:
            self.id_state.setText("✗ 至少要有一个管理员 ID")
            self.id_state.setProperty("warn", True)
        elif self._ids_text() != self._saved_ids:
            self.id_state.setText(f"● 待保存：{len(ids)} 个 ID")
            self.id_state.setProperty("warn", True)
        else:
            where = "" if self._ids_exist else "（文件尚未生成）"
            self.id_state.setText(f"○ 已设置 {len(ids)} 个{where}")
            self.id_state.setProperty("warn", False)
        self._repolish(self.id_state)

    @staticmethod
    def _repolish(w: QWidget) -> None:
        try:
            w.style().unpolish(w)
            w.style().polish(w)
        except Exception:
            pass

    # ---------- 保存 ----------
    def save(self) -> tuple[bool, str]:
        if self._root is None:
            return False, "还没有可用的 VPPAdminTools 目录"
        if not self._perm_ok:
            return False, f"VPPAdminTools 目录不完整（缺 {V.PERMISSIONS}）：{self._root}"
        ids = V.split_ids(self.f_ids.toPlainText())
        bad = V.bad_ids(ids)
        if bad:
            msg = "Steam64 ID 格式不对：" + "、".join(bad[:5])
            self.lbl_saved.setText("✗ " + msg)
            self._log(msg, "error")
            return False, msg
        if not ids:
            msg = "至少要保留一个管理员 ID（清空会导致没人能进 VPP）"
            self.lbl_saved.setText("✗ " + msg)
            self._log(msg, "error")
            return False, msg
        # VPP 管理也属于模组配置：写前走与地图/模组配置相同的存档点检查（原版备份 / 当前预设备份）
        try:
            from . import snapshots as _snaps
            if not _snaps.request_write_permission("保存 VPP 管理配置"):
                msg = "已取消保存"
                self.lbl_saved.setText("· " + msg)
                return False, msg
            for fp in (V.cred_path(self._root), V.admin_path(self._root)):
                _snaps.snapshot_before_write(fp, "vpp")
        except Exception:  # noqa: BLE001
            pass
        ok, msg = V.save_all(self._root, self.f_password.text(), self.f_ids.toPlainText())
        if ok:
            self.reload()
            self.lbl_saved.setText("✓ " + msg)
            self._log("VPP 配置 · " + msg, "ok")
            # 写后把改动同步进当前绑定预设的备份（模组配置 备份/<预设>/VPPAdminTools/...）
            try:
                fn = getattr(self.win, "_refresh_snapshot_labels", None)
                if callable(fn):
                    fn()
            except Exception:  # noqa: BLE001
                pass
        else:
            self.lbl_saved.setText("✗ " + msg)
            self._log("VPP 配置 · " + msg, "error")
        return ok, msg

    def _log(self, text: str, level: str = "info") -> None:
        try:
            self.win.log(text, level)
        except Exception:
            pass

    # ---------- 目录操作 ----------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # 双击路径：直接打开 VPPAdminTools 目录（替代原「打开目录」按钮，与 CFG 页一致）
        try:
            from PySide6.QtCore import QEvent
            if obj is getattr(self, "dir_label", None) and event.type() == QEvent.Type.MouseButtonDblClick:
                self._open_dir()
                return True
        except Exception:
            pass
        return False

    def _open_dir(self) -> None:
        if self._root is not None and self._root.is_dir():
            try:
                os.startfile(str(self._root))  # noqa: S606
            except OSError as exc:
                self._log(f"打开目录失败：{exc}", "error")
