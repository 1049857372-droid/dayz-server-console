"""v2「地图配置」页（左侧栏「地图配置」按钮 → 独立页面）。

页面按 v2 设计语言呈现（圆角卡片面板 + 柠绿强调 + 无衬线字体 + 胶囊页签），
功能沿用旧版「配置 → 地图配置」的编辑内核（``ConfigPage``），不再套旧版主题：

    左侧「功能列表」：安装经济核心文件 / types 编辑 / globals 编辑 / 载具事件
    右侧「配置详情」：模式切换（文档 / 可视化 / …）+ 保存

皮肤统一由 ``_apply_v2_skin`` 完成：旧版 Panel 去掉四角括角、改 v2 圆角卡片；
模式切换用 v2 胶囊；编辑器 / 表格 / 经济核心列表补 v2 兼容样式（见 theme_v2）。

「安装经济核心文件」工具行的「扫描已挂载模组」接新扫描流程：**只扫当前已挂载
（链接）的模组** → 勾选 → 复制进当前地图 MOD_* 目录并登记 cfgeconomycore.xml
（写前自动备份）。
"""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractScrollArea, QComboBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from . import core, snapshots, theme as T1, theme_v2 as T2, widgets as W1
from .config_page import ANIMAL_FEATURE, EXP_INSTALL_FEATURE, ZOMBIE_FEATURE, ConfigPage
from .ui_icons import IconBadge
from .widgets import Btn

CE_DOCS = ("MOD_types", "MOD_spawnabletypes", "MOD_randompresets", "MOD_events")

# 本页功能列表只保留这几项（用户要求：spawnabletypes / events / cfggameplay 编辑删掉）
KEEP_FEATURES = ("安装经济核心文件", "types 编辑", "globals 编辑", "载具事件", ANIMAL_FEATURE,
                 ZOMBIE_FEATURE, EXP_INSTALL_FEATURE)

# 旧编辑内核里的内联样式用的是 v1 色板 → 运行时统一换成 v2 色板（仅本页生效）
_V1_TO_V2 = {
    T1.BG: T2.BG, T1.BG_DEEP: T2.BG_DEEP, T1.PANEL: T2.PANEL,
    T1.PANEL_ALT: T2.PANEL_ALT, T1.PANEL_HEAD: T2.PANEL_HEAD,
    T1.HOVER: T2.HOVER, T1.SEL: T2.SEL, T1.BORDER: T2.BORDER,
    T1.BORDER_HI: T2.BORDER_HI, T1.GRID: T2.GRID, T1.ACCENT: T2.ACCENT,
    T1.ACCENT_DIM: T2.ACCENT_DIM, T1.ACCENT_DARK: T2.ACCENT_DARK,
    T1.TEXT: T2.TEXT, T1.TEXT_DIM: T2.TEXT_DIM, T1.MUTED: T2.MUTED,
    T1.DANGER: T2.DANGER, T1.WARN: T2.WARN, T1.INFO: T2.INFO,
}
_COLOR_PATS = [(re.compile(re.escape(a), re.I), b) for a, b in _V1_TO_V2.items()]
_RADIUS_PAT = re.compile(r"border-radius:\s*[234]px")


class MapCfgPage(QWidget):
    def __init__(self, win) -> None:
        super().__init__()
        self.win = win
        self._sources_sig: tuple | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # 当前绑定预设：并入「数据来源」行右侧（同一行，不额外占高度）；详情看悬停提示
        self.lbl_snap = QLabel("● 当前绑定预设：—")
        self.lbl_snap.setObjectName("chipVal")
        self.lbl_snap.setFont(T2.sans_font(9))
        self.lbl_snap.setWordWrap(False)
        self.lbl_snap.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # 手动切换：把当前绑定预设的备份套到磁盘（地图配置 + 模组配置）；没有绑定预设置灰
        self.btn_switch = Btn("切换至当前预设", "plain")
        self.btn_switch.setFont(T2.sans_font(9))
        self.btn_switch.setEnabled(False)
        self.btn_switch.setToolTip("当前没有绑定预设（先在「模组管理」挂载预设 / 「更换地图」绑定预设）")
        self.btn_switch.clicked.connect(self._click_switch)

        self.inner = ConfigPage()
        self.inner.tabs.setVisible(False)      # 地图/模组由左侧栏按钮区分，页内不再重复子页签
        lay.addWidget(self.inner, 1)

        # EXP 安装 / 动物 / 丧尸页：子页懒构建，用 hook 在它们真正建好时才注入设置与接线
        # （原来在构造时直接访问这三个属性，会把懒构建又提前拉起来）。
        def _hook_exp(pg):
            pg.set_settings(lambda: getattr(win, "settings", None))
            pg.filesChanged.connect(self._on_exp_files_changed)

        def _hook_animal(pg):
            pg.set_settings(lambda: getattr(win, "settings", None))
            pg.set_workspace(lambda: getattr(win, "ws", None))
            pg.filesChanged.connect(self._on_exp_files_changed)

        def _hook_zombie(pg):
            pg.set_settings(lambda: getattr(win, "settings", None))
            pg.set_workspace(lambda: getattr(win, "ws", None))
            pg.filesChanged.connect(self._on_exp_files_changed)

        self.inner.hook_page("exp_install_page", _hook_exp)
        self.inner.hook_page("animal_page", _hook_animal)
        self.inner.hook_page("zombie_page", _hook_zombie)
        self.inner.notice.connect(self._on_inner_notice)

        self._apply_v2_skin()
        self._wire_ce_scan()
        self.refresh_snapshot_label()

    # ---------- 内层页面通知 / EXP 安装改动 ----------
    def _on_inner_notice(self, level: str, text: str) -> None:
        """配置页内的操作通知（保存 / 扫描 / EXP 安装等）转发到底部操作记录。"""
        lv = "warn" if str(level or "").lower() in ("warn", "err", "error") else str(level or "info")
        try:
            self.win.log(text, lv)
        except Exception:  # noqa: BLE001
            pass

    def _on_exp_files_changed(self) -> None:
        """EXP 安装 / 删除改动了地图目录：刷新顶部存档点标签与「更换地图」页概览。"""
        self.refresh_snapshot_label()
        fn = getattr(self.win, "_refresh_snapshot_labels", None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    # ---------- v2 皮肤（不改旧控件逻辑，只统一外观） ----------
    def _v2_panel(self, p, icon: str = "") -> None:
        """旧版 Panel → v2 圆角卡片：去四角括角、标题改为 v2 无衬线、补图标徽章。"""
        try:
            p._corners = False
            p.update()
            head = getattr(p, "head", None)
            hl = head.layout() if head is not None else None
            if head is not None:
                head.setFixedHeight(34)
            if hl is not None:
                hl.setContentsMargins(2, 2, 2, 0)
                hl.setSpacing(8)
            body = getattr(p, "body", None)
            if body is not None:
                body.setContentsMargins(2, 6, 2, 2)
                body.setSpacing(8)
            t = getattr(p, "title_label", None)
            if t is not None:
                t.setFont(T2.disp_font(10, True))
            h = getattr(p, "hint_label", None)
            if h is not None:
                h.setFont(T2.sans_font(9))
        except Exception:  # noqa: BLE001
            pass

    def _drop_hidden_features(self) -> None:
        """从功能列表里移除不再展示的功能行（只留 KEEP_FEATURES 里的功能）。"""
        lst = self.inner.list
        removed = False
        lst.blockSignals(True)
        try:
            for i in range(lst.count() - 1, -1, -1):
                data = lst.item(i).data(Qt.ItemDataRole.UserRole)
                if (isinstance(data, dict) and data.get("kind") == "feature"
                        and str(data.get("name") or "") not in KEEP_FEATURES):
                    lst.takeItem(i)
                    removed = True
        finally:
            lst.blockSignals(False)
        if removed and self.inner._cur_sel not in {
                "feature:" + n for n in KEEP_FEATURES}:
            self.inner._cur_sel = ""
            self.inner._select_sel()

    def _v2_list_items(self) -> None:
        """功能列表行：旧版等宽小字 → v2 无衬线字号 + 更松的行高，颜色换成 v2 色板。"""
        lst = self.inner.list
        for i in range(lst.count()):
            it = lst.item(i)
            data = it.data(Qt.ItemDataRole.UserRole)
            if not isinstance(data, dict):
                continue
            kind = data.get("kind")
            old_col = it.foreground().color().name().upper()
            if old_col == T1.ACCENT.upper():
                new_col = T2.ACCENT
            elif old_col == T1.MUTED.upper():
                new_col = T2.MUTED
            elif old_col == T1.TEXT_DIM.upper():
                new_col = T2.TEXT_DIM
            else:
                new_col = T2.TEXT
            it.setForeground(QColor(new_col))
            if kind == "feature":
                it.setFont(T2.sans_font(10, True))
                it.setSizeHint(QSize(0, 38))
            elif kind == "ghost":
                it.setFont(T2.sans_font(9))
                it.setSizeHint(QSize(0, 28))
            else:
                it.setFont(T2.sans_font(9))
                it.setSizeHint(QSize(0, 28))

    def _apply_v2_skin(self) -> None:
        inner = self.inner
        root = inner.layout()
        if root is not None:
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(8)

        # 顶部「数据来源」行：v2 小字；同一行右侧追加「当前绑定预设」（路径可压缩，不换行）
        for lb in (inner.source_key, inner.source_val):
            lb.setFont(T2.sans_font(9))
        inner.source_val.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        inner.source_val.setMinimumWidth(0)
        # 这一行右侧放了「当前绑定预设」+「切换至当前预设」按钮：行高要跟着按钮（32px）走，
        # 否则固定 22px 会把按钮上下裁掉、看着没对齐/文字不全。
        inner.source_row.setFixedHeight(36)
        sl = inner.source_row.layout()
        if sl is not None:
            sl.setContentsMargins(0, 0, 2, 0)
            sl.setSpacing(10)
        if sl is not None and sl.indexOf(self.lbl_snap) < 0:
            sl.addWidget(
                self.lbl_snap, 0,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if sl is not None and sl.indexOf(self.btn_switch) < 0:
            sl.addWidget(
                self.btn_switch, 0,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.btn_switch.setFixedHeight(32)
        self.lbl_snap.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        # 主面板：v2 圆角卡片 + 标题图标（与「更换地图」页一致）
        self._v2_panel(inner.p_list, "layers")
        self._v2_panel(inner.p_detail, "sliders")
        # 旧版子页（types 看板 / 配件表 / 初始装备 …）里的 Panel 一并统一
        for p in inner.findChildren(W1.Panel):
            if p not in (inner.p_list, inner.p_detail):
                self._v2_panel(p)

        # 列表 / 编辑器 / 状态文字：v2 字体
        inner.list.setFont(T2.sans_font(10))
        inner.editor.setFont(T2.mono_font(10))
        metrics = QFontMetricsF(inner.editor.font())
        inner.editor.setTabStopDistance(metrics.horizontalAdvance(" ") * 4)
        inner.doc_state.setFont(T2.sans_font(9))

        # 旧页面写死的扁高度 → 统一到 v2 控件自然高度，避免文字被压扁 / 截断
        inner.btn_save.setFixedHeight(32)
        inner.btn_save.setMinimumWidth(118)
        inner.btn_create_equip.setFixedHeight(32)
        inner.search_edit.setFixedHeight(32)
        inner.btn_search_prev.setFixedSize(26, 26)
        inner.btn_search_next.setFixedSize(26, 26)
        for box in inner.findChildren(QAbstractButton) + inner.findChildren(QLineEdit) + inner.findChildren(QComboBox):
            try:
                sh = box.sizeHint()
                # 只纠正「写死了小尺寸」的控件：固定高度 / 宽度小于自然尺寸时就抬到自然尺寸
                if (box.minimumHeight() == box.maximumHeight() <= 60
                        and box.maximumHeight() < sh.height()):
                    box.setFixedHeight(sh.height())
                if (box.minimumWidth() == box.maximumWidth() <= 60
                        and box.maximumWidth() < sh.width()):
                    box.setFixedWidth(sh.width())
                # 旧工具行按钮（原 26px）统一到 v2 按钮规格 32px
                if isinstance(box, QPushButton) and box.objectName() in (
                        "btnPrimary", "btnDanger", "btnOutline", "btnGhost") \
                        and box.maximumHeight() <= 34:
                    box.setFixedHeight(max(32, sh.height()))
            except Exception:  # noqa: BLE001
                pass

        # cfggameplay 工具行：长路径标签允许压缩，避免把右侧按钮挤出面板
        inner.equip_dir_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        inner.equip_hint.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        inner.btn_create_equip.setFixedHeight(34)

        # 滚动区底色：旧子页的滚动容器默认涂系统浅色底，会把分组之间的缝隙露成白条
        for sa in inner.findChildren(QAbstractScrollArea):
            try:
                sa.viewport().setAutoFillBackground(False)
                wdg = sa.widget()
                if wdg is not None and wdg is not sa.viewport():
                    wdg.setAutoFillBackground(False)
            except Exception:  # noqa: BLE001
                pass

        # 功能列表每次重建（展开文件树 / 切换来源）后重新套 v2 行样式
        orig = inner._rebuild_list

        def _rebuild() -> None:
            orig()
            self._drop_hidden_features()
            self._v2_list_items()

        inner._rebuild_list = _rebuild
        self._drop_hidden_features()
        self._v2_list_items()

        # 旧子页的内联样式（cfggameplay 表单 / 校验报告等）用的是 v1 色板 → 换成 v2 色板 + v2 圆角
        self._reskin_inline(inner)
        orig_rv = inner._refresh_view

        def _refresh_view(*a, **k):
            r = orig_rv(*a, **k)
            self._reskin_inline(inner)
            return r

        inner._refresh_view = _refresh_view

    @staticmethod
    def _reskin_inline(root: QWidget) -> None:
        widgets = [root, *root.findChildren(QWidget)]
        for w in widgets:
            try:
                ss = w.styleSheet()
            except Exception:  # noqa: BLE001
                continue
            if not ss:
                continue
            new = ss
            for pat, rep in _COLOR_PATS:
                new = pat.sub(rep, new)
            new = _RADIUS_PAT.sub("border-radius: 10px", new)
            if new != ss:
                w.setStyleSheet(new)

    # ---------- 数据来源 ----------
    def _sources(self) -> dict[str, str]:
        ws = self.win.ws
        out = {"cfg": "", "map": "", "mod": "", "mods": "", "vpp": ""}
        try:
            if ws.cfg_path:
                out["cfg"] = str(ws.cfg_path)
            out["mods"] = str(ws.mods_dir) if ws.mods_dir else ""
            map_name = core.map_template(ws) or ""
            if map_name:
                p = Path(ws.missions_dir) / map_name
                if p.is_dir():
                    out["map"] = str(p)
            if ws.profiles_dir:
                out["mod"] = str(ws.profiles_dir)
                vp = Path(ws.profiles_dir) / "VPPAdminTools"
                if vp.is_dir():
                    out["vpp"] = str(vp)
        except Exception:  # noqa: BLE001
            pass
        return out

    def bind(self, ws=None) -> None:
        """进入页面时按当前工作区注入来源目录（地图任务目录 / 配置目录 / 模组目录）。"""
        src = self._sources()
        sig = tuple(sorted(src.items()))
        if sig != self._sources_sig:
            self._sources_sig = sig
            self.inner.set_sources(src)
        self.refresh_snapshot_label()

    def _click_switch(self) -> None:
        """「切换至当前预设」：把当前绑定预设的备份替换到配置文件（手动切换）。"""
        win = self.win
        try:
            win.switch_to_current_preset("map")
        except Exception as exc:  # noqa: BLE001
            try:
                win.log(f"切换至当前预设失败：{exc}", "error")
            except Exception:  # noqa: BLE001
                pass
        self.refresh_snapshot_label()

    def refresh_snapshot_label(self) -> None:
        """顶部「数据来源」行右侧：只显示当前绑定预设（改动统计等详情放悬停提示）；同步切换按钮状态。"""
        win = self.win
        try:
            ws = win.ws
            store = getattr(win, "snap_store", None)
            map_name = core.map_template(ws) or ""
            if store is None or not map_name:
                self.lbl_snap.setText("● 当前绑定预设：—")
                self.lbl_snap.setToolTip("")
                self.btn_switch.setEnabled(False)
                return
            mission = core.active_mission_dir(ws)
            active = store.active_preset(map_name)
            bound = store.bound_presets(map_name)
            applied = store.applied_preset(map_name)
            self.lbl_snap.setText(
                f"● 当前绑定预设：{active}" if active else "● 当前绑定预设：未绑定")
            tips = [f"地图：{map_name}"]
            if mission is not None:
                tips.append(f"任务目录：{mission}")
            tips.append("已绑定预设：" + ("、".join(bound) if bound else "无"))
            if active:
                tips.append(f"磁盘配置当前对应预设：{applied or '（尚未切换，还是原版/当前文件）'}")
                tips.append("点右侧「切换至当前预设」：把该预设的备份替换到配置文件"
                            "（没改过的文件复原原版）")
            if not bound:
                tips.append("修改地图配置（保存 / 扫描模组 / 安装 types 等）时会自动登记原版备份并绑定预设")
            if mission is not None and store.has_initial(map_name):
                d = store.diff_map(map_name, mission)
                detail = snapshots.diff_text(d)
                tips.append(f"磁盘配置相对原版已修改 {d.get('count', 0)} 个文件：\n" + detail)
            self.lbl_snap.setToolTip("\n".join(tips))
            can = bool(active and mission is not None)
            self.btn_switch.setEnabled(can)
            if can:
                self.btn_switch.setToolTip(
                    f"把当前绑定预设「{active}」的备份替换到配置文件：\n"
                    f"备份位置：{Path(mission) / snapshots.BACKUP_DIR_NAME / active}\n"
                    "· 该预设改过的文件 → 用它的备份替换；\n"
                    "· 没改过的文件 → 复原为原版；\n"
                    "· 地图配置与模组配置一起切换（服务器运行中不可切换）。")
            else:
                self.btn_switch.setToolTip(
                    "当前没有绑定预设（先在「模组管理」挂载预设 / 「更换地图」绑定预设）")
        except Exception as exc:  # noqa: BLE001
            self.lbl_snap.setText("● 当前绑定预设：—")
            self.lbl_snap.setToolTip(f"备份信息读取失败：{exc}")
            self.btn_switch.setEnabled(False)

    # ---------- 安装经济核心文件 → 新扫描流程 ----------
    def _wire_ce_scan(self) -> None:
        tb = self.inner.ce_toolbar
        # 工具行只保留「扫描已挂载模组」与「打开地图目录」；
        # 旧版的新建CE / 一键清除 / 扫描地图 / 安装文件 全部隐藏
        for b in (tb.btn_new, tb.btn_clear, tb.btn_scan_map, tb.btn_install):
            b.setVisible(False)
        tb.btn_scan_mods.setText("扫描已挂载模组")
        tb.btn_scan_mods.setToolTip(
            "扫描当前已挂载（链接）模组里的经济配置：types / spawnabletypes / events / randompresets。\n"
            "勾选后复制进当前地图 MOD_* 目录并登记 cfgeconomycore.xml（写前自动备份）。"
        )
        try:
            tb.btn_scan_mods.clicked.disconnect()
        except Exception:  # noqa: BLE001
            pass
        tb.btn_scan_mods.clicked.connect(self._open_ce_scan)

        orig_set_ready = tb.set_ready

        def _set_ready(ready: bool, _tb=tb) -> None:
            orig_set_ready(ready)
            _tb.btn_scan_mods.setEnabled(True)   # 新扫描不要求先点「新建CE」

        tb.set_ready = _set_ready

    def _open_ce_scan(self) -> None:
        """扫描当前已挂载模组，勾选后导入到当前地图并登记 cfgeconomycore.xml。"""
        from . import ce_scan
        from .ce_scan_dialog import CeScanDialog

        win = self.win
        map_name = core.map_template(win.ws) or ""
        # 参与地图配置（扫描/安装经济核心文件）前：未绑定预设时提醒绑定（回档点）
        snapshots.request_write_permission(f"扫描已挂载模组并安装到地图「{map_name or '当前地图'}」")

        def _scan():
            return ce_scan.scan_workspace(win.ws, map_name)

        def _import(files):
            return self._import_ce_scan(map_name, files)

        try:
            report = _scan()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(win, "经济核心扫描失败", f"扫描当前已挂载模组时出错：{exc}")
            return
        dlg = CeScanDialog(win, report, on_rescan=_scan, on_import=_import)
        dlg.exec()
        self._refresh_inner()

    def _refresh_inner(self) -> None:
        self._sources_sig = None
        self.bind()

    def _import_ce_scan(self, map_name: str, files):
        """确认后把所选配置导入当前地图；返回 ImportResult，用户取消返回 None。"""
        from . import ce_scan, ce_scan_apply

        win = self.win
        mission = ce_scan.mission_dir(win.ws, map_name)
        if mission is None:
            QMessageBox.warning(
                win, "找不到地图任务目录",
                f"当前地图「{map_name or '未选择'}」的 mpmissions 目录不存在，无法导入。\n"
                "请确认 CFG 里的地图 template 指向一张已存在的地图。",
            )
            return None
        if not snapshots.request_write_permission(f"导入经济核心文件到地图「{map_name}」"):
            return None
        events_warn = [f for f in files
                       if f.kind == "events" and any("坐标" in w for w in f.warnings)]
        lines = [
            f"将把所选 {len(files)} 个文件复制到地图目录并登记到 cfgeconomycore.xml：",
            str(mission),
            "",
        ]
        for f in files[:10]:
            lines.append(f"  · {f.mod} / {f.rel}  →  {f.target_name or '（自动命名）'}")
        if len(files) > 10:
            lines.append(f"  … 另有 {len(files) - 10} 个")
        if events_warn:
            lines.append("")
            lines.append(f"注意：其中 {len(events_warn)} 个事件文件缺少刷新坐标（cfgeventspawns.xml），"
                         "导入后事件仍需补坐标才会刷出。")
        lines.append("")
        lines.append("模组源目录不会被修改；缺少的 MOD_* 文件夹会自动新建，cfgeconomycore.xml 会补齐 CE 登记块"
                     "（原文件先备份为 .bak_<时间戳>）。")
        ans = QMessageBox.question(
            win, "导入所选配置", "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return None
        try:
            res = ce_scan_apply.import_selected(mission, files)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(win, "导入失败", f"导入过程出错：{exc}")
            return None
        box = QMessageBox(win)
        box.setWindowTitle("导入完成" if res.ok else "导入未完成")
        box.setIcon(QMessageBox.Icon.Information if res.ok else QMessageBox.Icon.Warning)
        box.setText("经济核心配置导入" + ("完成" if res.ok else "有问题"))
        box.setInformativeText(res.summary or "没有可显示的结果")
        box.exec()
        return res
