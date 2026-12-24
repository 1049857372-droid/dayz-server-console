"""地图配置 ·「EXP 安装」工具页（Qt 界面）。

交互（用户要求：上面就一个按钮，选完地图模板就自动安装并记录）：

    顶部「选择 EXP 当前地图配置文件…」→ 选模板文件夹（Template/<地图>，也可以选
    DayZ-Expansion-Missions 根目录 / Template 目录，多个模板时弹下拉选一个）
    → 立即安装：复制 expansion/ 与 expansion_ce/、往 cfgeconomycore.xml 写
    <ce folder="expansion_ce">、往 cfgeventspawns.xml 追加坐标事件
    → 安装记录写进地图目录的 _exp_install.json（状态行显示「已安装（时间）」）

工作区四个选项卡：
    1. EXP CE         地图目录 expansion_ce/ 下的那几个 CE 文件（含登记状态）
    2. 地图配置文件夹  地图目录 expansion/ 下的文件（安装的 + EXP 运行后生成的）
    3. 经济核心文件    cfgeconomycore.xml 里 EXP 的 <ce folder="expansion_ce"> 引入块
    4. 事件关联        cfgeventspawns.xml 里 EXP 追加的坐标事件

「删除已安装的 EXP 文件」按清单把安装时新增 / 覆盖 / 写入的内容全部清掉或还原。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import ce_doc
from . import exp_install as EI
from . import snapshots
from . import theme_v2 as T2
from .filedialogs import pick_dir
from .widgets import Btn, TabStrip

PICK_TEXT = "选择 EXP 当前地图配置文件…"
INSTALLED_TEXT = "已安装 EXP 地图文件"
TAB_LABELS = ["EXP CE", "地图配置文件夹", "经济核心文件", "事件关联"]


def _size_text(n: int) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


class ExpInstallPage(QWidget):
    """「EXP 安装」独立工具页（嵌入配置页工作区，不用文档编辑器 / 保存按钮）。"""

    notice = Signal(str, str)       # (级别, 文本) → 主窗口操作日志
    filesChanged = Signal()         # 安装 / 卸载改动了地图目录

    def __init__(self, parent: QWidget | None = None, embedded: bool = False) -> None:
        super().__init__(parent)
        self._embedded = embedded
        self._mission: Path | None = None
        self._map_name = ""
        self._settings = None
        self._last_dir = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # -- 顶部：选择模板（选完即安装）+ 状态 + 删除 --------------------
        self.bar = QFrame()
        self.bar.setObjectName("pathChip")
        bh = QHBoxLayout(self.bar)
        bh.setContentsMargins(10, 6, 10, 6)
        bh.setSpacing(10)
        self.btn_pick = Btn(PICK_TEXT, "primary")
        self.btn_pick.clicked.connect(self._pick_and_install)
        self.lbl_state = QLabel("未安装")
        self.lbl_state.setObjectName("docState")
        self.lbl_state.setFont(T2.sans_font(9))
        self.lbl_state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_state.setMinimumWidth(0)
        self.btn_uninstall = Btn("删除已安装的 EXP 文件", "plain")
        self.btn_uninstall.setToolTip(
            "按安装记录清理：删除新增的文件、移除写入的 CE 登记与坐标事件；\n"
            "安装时覆盖过的原文件会从备份还原。地图里原有内容不动。"
        )
        self.btn_uninstall.clicked.connect(self._uninstall_clicked)
        bh.addWidget(self.btn_pick)
        bh.addWidget(self.lbl_state, 1)
        bh.addWidget(self.btn_uninstall)
        lay.addWidget(self.bar)

        # -- 次行：覆盖选项 + 当前地图目录 --------------------------------
        sub = QHBoxLayout()
        sub.setContentsMargins(2, 0, 2, 0)
        sub.setSpacing(10)
        self.chk_overwrite = QCheckBox("覆盖已存在的同名文件（先备份，卸载时还原）")
        self.chk_overwrite.setFont(T2.sans_font(9))
        self.chk_overwrite.setToolTip(
            "默认不覆盖：地图目录里已有同名文件就跳过。\n"
            "勾选后覆盖，覆盖前把原文件备份到 _exp_install_backup/<时间>/，卸载时还原。"
        )
        self.lbl_map = QLabel("地图目录：—")
        self.lbl_map.setObjectName("hintText")
        self.lbl_map.setFont(T2.sans_font(9))
        self.lbl_map.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_map.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_map.setMinimumWidth(0)
        sub.addWidget(self.chk_overwrite)
        sub.addStretch(1)
        sub.addWidget(self.lbl_map, 1)
        lay.addLayout(sub)

        # -- 工作区：四个选项卡 -------------------------------------------
        self.tabs = TabStrip(TAB_LABELS, "subtab")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.btn_refresh = Btn("刷新", "mini")
        self.btn_refresh.setToolTip("重新读取地图目录：EXP 运行后生成的文件、CE 登记、坐标事件都会刷新")
        self.btn_refresh.clicked.connect(self._on_refresh_clicked)
        try:
            self.tabs.layout().addWidget(self.btn_refresh)
        except Exception:  # noqa: BLE001
            pass
        lay.addWidget(self.tabs)

        self.stack = QStackedWidget()
        self.page_ce, self.lbl_ce, self.list_ce = self._build_list_page("expansion_ce 目录：—")
        self.page_map, self.lbl_mapdir, self.list_map = self._build_list_page("地图目录：—")
        self.page_core, self.lbl_core, self.txt_core = self._build_text_page(
            "cfgeconomycore.xml · <ce folder=\"expansion_ce\"> 登记")
        self.page_events, self.lbl_events, self.txt_events = self._build_text_page(
            "cfgeventspawns.xml · EXP 坐标事件")
        for w in (self.page_ce, self.page_map, self.page_core, self.page_events):
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)

        # -- 安装 / 卸载报告（最近一次操作） --------------------------------
        self.report = QPlainTextEdit()
        self.report.setObjectName("reportText")
        self.report.setReadOnly(True)
        self.report.setFont(T2.mono_font(8))
        self.report.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.report.setFixedHeight(122)
        self.report.setPlaceholderText(
            "安装 / 删除完成后，这里显示最近一次操作的报告（选完模板即自动安装）。")
        lay.addWidget(self.report)

        if embedded:
            self.setVisible(False)
        self.tabs.set_current(0)
        self.refresh()

    # ---------------------------------------------------------------- 页面构造
    @staticmethod
    def _build_list_page(header: str) -> tuple[QWidget, QLabel, QListWidget]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        lbl = QLabel(header)
        lbl.setObjectName("chipVal")
        lbl.setFont(T2.sans_font(9))
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl.setMinimumWidth(0)
        lst = QListWidget()
        lst.setObjectName("funcList")
        lst.setFont(T2.sans_font(9))
        lst.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        lst.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(lbl)
        v.addWidget(lst, 1)
        return w, lbl, lst

    @staticmethod
    def _build_text_page(header: str) -> tuple[QWidget, QLabel, QPlainTextEdit]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        lbl = QLabel(header)
        lbl.setObjectName("chipVal")
        lbl.setFont(T2.sans_font(9))
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl.setMinimumWidth(0)
        txt = QPlainTextEdit()
        txt.setObjectName("reportText")
        txt.setReadOnly(True)
        txt.setFont(T2.mono_font(9))
        txt.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        v.addWidget(lbl)
        v.addWidget(txt, 1)
        return w, lbl, txt

    @staticmethod
    def _add_item(lst: QListWidget, text: str, tip: str = "", color: str = T2.TEXT) -> None:
        it = QListWidgetItem(text)
        it.setFont(T2.sans_font(9))
        it.setForeground(QColor(color))
        if tip:
            it.setToolTip(tip)
        lst.addItem(it)

    def _on_tab_changed(self, idx: int) -> None:
        if 0 <= idx < self.stack.count():
            self.stack.setCurrentIndex(idx)

    def _on_refresh_clicked(self) -> None:
        self.refresh()
        self.notice.emit("info", "EXP 安装：已重新读取地图目录")

    # ---------------------------------------------------------------- 外部接口
    def set_settings(self, settings) -> None:
        """主窗口的 settings 对象或取它的函数（记住上次选择的模板目录）。

        MainWindow 刷新时会重建 Settings 实例，所以传 callable 每次现取最新对象。
        """
        if callable(settings):
            self._settings = settings
        elif settings is not None:
            self._settings = (lambda s=settings: s)
        else:
            self._settings = None

    def _settings_obj(self):
        if self._settings is None:
            return None
        try:
            return self._settings()
        except Exception:  # noqa: BLE001
            return None

    def set_context(self, mission: Path | None, map_name: str = "") -> None:
        """进入功能时调用：换了地图就清空报告并刷新状态 / 四个选项卡。"""
        p = Path(mission) if mission else None
        if p != self._mission or (map_name and map_name != self._map_name):
            self._mission = p
            self._map_name = map_name or (p.name if p is not None else "")
            self.report.clear()
        elif p is not None and not self._map_name:
            self._map_name = p.name
        self.refresh()

    def refresh(self) -> None:
        mission = self._mission
        valid = mission is not None and mission.is_dir()
        st = EI.read_status(mission) if valid else EI.Status()

        self.lbl_map.setText(f"地图目录：{mission}" if valid else "地图目录：未找到（请先绑定地图）")
        self.lbl_map.setToolTip(str(mission) if valid else "")

        self.lbl_state.setText(EI.describe_status(st))
        color = T2.ACCENT if st.installed else (T2.WARN if st.ce_registered else T2.MUTED)
        self.lbl_state.setStyleSheet(f"color:{color};")
        tips: list[str] = []
        if valid:
            tips.append(f"地图目录：{mission}")
        if st.installed:
            if st.template:
                tips.append(f"模板：{st.template}")
            tips.append(f"安装时间：{st.installed_at or '未知'}")
            tips.append("安装记录：_exp_install.json（随地图配置存档点一起回档）")
        elif st.ce_registered:
            tips.append("磁盘上已有 <ce folder=\"expansion_ce\"> 登记，但不是通过本页安装的（没有 _exp_install.json）")
        else:
            tips.append("还没有安装 EXP 地图文件：点左上按钮选择当前地图对应的 EXP 模板文件夹即可")
        self.lbl_state.setToolTip("\n".join(tips))

        installed = bool(st.installed)
        self.btn_pick.setEnabled(valid and not installed)
        self.btn_pick.setText(INSTALLED_TEXT if installed else PICK_TEXT)
        self.btn_pick.setToolTip(
            "当前地图已安装过 EXP 地图文件（记录在 _exp_install.json）。\n"
            "如需重新安装，请先点右侧「删除已安装的 EXP 文件」。"
            if installed else
            "选择 Expansion 官方地图模板文件夹（Template/<地图>，含 expansion_ce 与 expansion/）。\n"
            "选好后立即安装：复制 expansion/、expansion_ce/ 到地图目录，\n"
            "往 cfgeconomycore.xml 写入 <ce folder=\"expansion_ce\"> 登记，\n"
            "并把模板 cfgeventspawns.xml 里的坐标事件追加进地图的坐标文件。\n"
            "也可以直接选 DayZ-Expansion-Missions 根目录或 Template 目录（多个模板时再选一个）。"
        )
        self.btn_uninstall.setEnabled(installed)
        self.chk_overwrite.setEnabled(valid and not installed)

        self._fill_ce_tab(st, valid)
        self._fill_map_tab(st, valid)
        self._fill_core_tab(valid)
        self._fill_events_tab(st, valid)

    # ---------------------------------------------------------------- 选项卡 1：EXP CE
    def _fill_ce_tab(self, st: EI.Status, valid: bool) -> None:
        self.list_ce.clear()
        if not valid:
            self.lbl_ce.setText("expansion_ce 目录：—（还没有地图任务目录）")
            self._add_item(self.list_ce, "（还没有地图任务目录）", "", T2.MUTED)
            return
        mission = self._mission
        d = mission / EI.EXP_CE_DIR
        reg: dict[str, str] = {}
        cc = mission / EI.CE_FILE
        if cc.is_file():
            try:
                text, _enc, _nl = EI._read(cc)
                blk = ce_doc.CeDoc(text).block(EI.EXP_CE_DIR)
                if blk is not None:
                    reg = {f.name: f.type for f in blk.files}
            except Exception:  # noqa: BLE001
                reg = {}
        files: list[Path] = []
        if d.is_dir():
            try:
                files = sorted((p for p in d.iterdir() if p.is_file()),
                               key=lambda p: p.name.lower())
            except OSError:
                files = []
        names = {p.name for p in files}
        missing = [n for n in reg if n not in names]

        head = f"expansion_ce · 文件 {len(files)} 个 · CE 登记 {len(reg)} 条  ·  {d}"
        if not d.is_dir() and not reg:
            head = f"expansion_ce · 尚未安装  ·  {d}"
        self.lbl_ce.setText(head)
        self.lbl_ce.setToolTip(str(d))

        if not files and not reg:
            self._add_item(
                self.list_ce,
                "（尚未安装：地图目录下没有 expansion_ce/ —— 点上方按钮选择 EXP 地图模板）",
                str(d), T2.MUTED)
            return
        for p in files:
            try:
                size = _size_text(p.stat().st_size)
            except OSError:
                size = "?"
            typ = reg.get(p.name, "")
            if typ:
                self._add_item(
                    self.list_ce, f"✓ {p.name}  ·  {size}  ·  已登记（{typ}）",
                    f"{p}\n类型：{typ}\n已在 cfgeconomycore.xml 的 <ce folder=\"expansion_ce\"> 里登记",
                    T2.TEXT)
            else:
                self._add_item(
                    self.list_ce, f"· {p.name}  ·  {size}  ·  未登记",
                    f"{p}\ncfgeconomycore.xml 里没有它的登记（重启后 CE 不会加载）",
                    T2.WARN)
        for nm in missing:
            self._add_item(
                self.list_ce, f"✗ {nm}  ·  已登记但文件缺失",
                f"{d / nm}\ncfgeconomycore.xml 已登记（{reg[nm]}），但磁盘上没有这个文件",
                T2.WARN)

    # ---------------------------------------------------------------- 选项卡 2：地图配置文件夹
    def _fill_map_tab(self, st: EI.Status, valid: bool) -> None:
        self.list_map.clear()
        if not valid:
            self.lbl_mapdir.setText("地图目录：—（还没有地图任务目录）")
            self._add_item(self.list_map, "（还没有地图任务目录）", "", T2.MUTED)
            return
        mission = self._mission
        exp_dir = mission / EI.EXP_DIR
        manifest = st.manifest if isinstance(st.manifest, dict) else {}
        installed_rel: dict[str, str] = {}
        for ent in manifest.get("files") or []:
            if isinstance(ent, dict) and ent.get("rel"):
                installed_rel[str(ent["rel"])] = str(ent.get("action") or "created")

        files: list[Path] = []
        if exp_dir.is_dir():
            try:
                files = sorted((p for p in exp_dir.rglob("*") if p.is_file()),
                               key=lambda p: p.relative_to(mission).as_posix().lower())
            except OSError:
                files = []
        n_inst = sum(1 for p in files
                     if installed_rel.get(p.relative_to(mission).as_posix()))
        n_other = len(files) - n_inst
        if exp_dir.is_dir():
            head = (f"expansion/ 共 {len(files)} 个文件"
                    f"（安装 {n_inst} · 运行生成/原有 {n_other}）  ·  地图目录：{mission}")
        else:
            head = f"还没有 expansion/ 目录  ·  地图目录：{mission}"
        self.lbl_mapdir.setText(head)
        self.lbl_mapdir.setToolTip(str(exp_dir))

        if not files:
            self._add_item(
                self.list_map,
                "（还没有 expansion/ 目录 —— 安装后这里显示商人 / 贸易区 .map 等文件；"
                "EXP 运行后生成的文件也会出现在这里）",
                str(exp_dir), T2.MUTED)
            return
        for p in files:
            rel = p.relative_to(mission).as_posix()
            try:
                size = _size_text(p.stat().st_size)
            except OSError:
                size = "?"
            act = installed_rel.get(rel)
            if act:
                mark = "↻" if act == "overwritten" else "＋"
                tail = "  ·  安装（覆盖）" if act == "overwritten" else "  ·  安装"
                col = T2.WARN if act == "overwritten" else T2.TEXT
            else:
                mark = "·"
                tail = "  ·  运行生成 / 原有"
                col = T2.TEXT_DIM
            self._add_item(self.list_map, f"{mark} {rel}  ·  {size}{tail}", str(p), col)

    # ---------------------------------------------------------------- 选项卡 3：经济核心文件
    def _fill_core_tab(self, valid: bool) -> None:
        if not valid:
            self.lbl_core.setText("cfgeconomycore.xml · 还没有地图任务目录")
            self.txt_core.setPlainText("")
            return
        mission = self._mission
        cc = mission / EI.CE_FILE
        if not cc.is_file():
            self.lbl_core.setText(f"cfgeconomycore.xml · 文件不存在：{cc}")
            self.txt_core.setPlainText("（地图目录下没有 cfgeconomycore.xml）")
            return
        block_text = ""
        entries: list[tuple[str, str]] = []
        try:
            text, _enc, _nl = EI._read(cc)
            doc = ce_doc.CeDoc(text)
            blk = doc.block(EI.EXP_CE_DIR)
            if blk is not None:
                block_text = doc.render_block(blk)
                entries = [(f.name, f.type) for f in blk.files]
        except Exception as exc:  # noqa: BLE001
            self.lbl_core.setText(f"cfgeconomycore.xml · 读取失败：{exc}")
            self.txt_core.setPlainText("")
            return
        if blk is None:
            self.lbl_core.setText(
                f"cfgeconomycore.xml · 未写入 <ce folder=\"expansion_ce\"> 登记  ·  {cc}")
            self.lbl_core.setToolTip(str(cc))
            self.txt_core.setPlainText(
                "cfgeconomycore.xml 里还没有 <ce folder=\"expansion_ce\"> 引入块。\n"
                "安装 EXP 地图文件时会自动写入，只写这一个 CE 标签块，文件其它内容原样保留。")
            return
        self.lbl_core.setText(
            f"cfgeconomycore.xml · <ce folder=\"expansion_ce\"> 已写入（{len(entries)} 条登记）  ·  {cc}")
        self.lbl_core.setToolTip(str(cc))
        self.txt_core.setPlainText(block_text)

    # ---------------------------------------------------------------- 选项卡 4：事件关联
    def _fill_events_tab(self, st: EI.Status, valid: bool) -> None:
        if not valid:
            self.lbl_events.setText("cfgeventspawns.xml · 还没有地图任务目录")
            self.txt_events.setPlainText("")
            return
        mission = self._mission
        ep = mission / EI.EVENTS_FILE
        manifest = st.manifest if isinstance(st.manifest, dict) else {}
        ev = (manifest.get("events") or {}) if manifest else {}
        added = [str(x) for x in (ev.get("added") or [])]
        skipped = [str(x) for x in (ev.get("skipped") or [])]

        if not ep.is_file():
            self.lbl_events.setText(f"cfgeventspawns.xml · 文件不存在：{ep}")
            self.txt_events.setPlainText("（地图目录下没有 cfgeventspawns.xml）")
            return

        blocks: dict[str, str] = {}
        try:
            text, _enc, _nl = EI._read(ep)
            for name, block in EI._events_from_text(text):
                blocks[name] = block
        except Exception as exc:  # noqa: BLE001
            self.lbl_events.setText(f"cfgeventspawns.xml · 读取失败：{exc}")
            self.txt_events.setPlainText("")
            return

        if st.installed:
            bits = [f"安装时追加 {len(added)} 个"]
            if skipped:
                bits.append(f"同名已存在跳过 {len(skipped)} 个")
            self.lbl_events.setText("cfgeventspawns.xml · " + " · ".join(bits) + f"  ·  {ep}")
            self.lbl_events.setToolTip(str(ep))
            if not added:
                lines = ["安装时模板里的事件都与地图已有分组同名，没有追加新的事件。"]
                if skipped:
                    lines.append("同名已存在（未改动）：")
                    lines.extend(f"  · {n}" for n in skipped)
                self.txt_events.setPlainText("\n".join(lines))
                return
            lines: list[str] = []
            for name in added:
                blk = blocks.get(name)
                if blk:
                    lines.append(EI._indent_block(blk))
                else:
                    lines.append(f"<!-- {name}：cfgeventspawns.xml 里已找不到这个事件 -->")
            if skipped:
                lines.append("")
                lines.append(f"<!-- 同名已存在、安装时跳过（未改动）：{'、'.join(skipped)} -->")
            self.txt_events.setPlainText("\n\n".join(lines))
            return

        # 未通过本页安装：只给只读说明（已有事件分组数）
        self.lbl_events.setText(
            "cfgeventspawns.xml · 尚未通过本页安装"
            + (f"（地图里已有 {len(blocks)} 个事件分组）" if blocks else "") + f"  ·  {ep}")
        self.lbl_events.setToolTip(str(ep))
        self.txt_events.setPlainText(
            "尚未安装 EXP 地图文件。\n"
            "安装后这里显示追加到 cfgeventspawns.xml 的 EXP 坐标事件（<event name=\"…\"> 块）；\n"
            "与地图已有分组同名的事件会跳过，不覆盖原有坐标。")

    # ---------------------------------------------------------------- 目录记忆
    def _start_dir(self) -> str:
        st = self._settings_obj()
        if st is not None:
            try:
                val = str(st.get("exp_template_dir", "") or "")
                if val:
                    return val
            except Exception:  # noqa: BLE001
                pass
        if self._last_dir:
            return self._last_dir
        return str(self._mission) if self._mission else ""

    def _remember_dir(self, d: str) -> None:
        self._last_dir = d
        st = self._settings_obj()
        if st is not None:
            try:
                st.set("exp_template_dir", d)
                st.save()
            except Exception:  # noqa: BLE001
                pass

    # ---------------------------------------------------------------- 选择并安装
    def _pick_and_install(self) -> None:
        mission = self._mission
        if mission is None or not mission.is_dir():
            QMessageBox.warning(
                self, "找不到地图任务目录",
                "当前地图的任务目录不存在，无法安装 EXP 地图文件。\n"
                "请先在「更换地图」页确认地图已绑定、CFG 的 template 正确。")
            self.notice.emit("warn", "EXP 安装：当前地图任务目录不存在")
            return
        if EI.read_status(mission).installed:
            QMessageBox.information(
                self, "已安装过 EXP 地图文件",
                "当前地图已经安装过 EXP 地图文件（有安装记录 _exp_install.json）。\n"
                "如需重新安装，请先点「删除已安装的 EXP 文件」。")
            return

        map_name = self._map_name or mission.name
        d = pick_dir(self.window(), f"选择 EXP 地图模板文件夹（当前地图：{map_name}）", self._start_dir())
        if not d:
            return
        self._remember_dir(d)

        templates = EI.resolve_templates(d, map_name)
        if not templates:
            msg = ("所选文件夹里没有找到 EXP 地图模板。\n\n"
                   "请选择 Template/<地图> 文件夹（里面含 expansion_ce/ 和 expansion/），\n"
                   "或选择 DayZ-Expansion-Missions 根目录 / Template 目录。")
            QMessageBox.warning(self, "没有找到 EXP 地图模板", msg)
            self.notice.emit("warn", "EXP 安装：所选文件夹里没有 EXP 地图模板")
            return

        if len(templates) == 1:
            label, tpl, _matched = templates[0]
        else:
            labels = [f"{lb}  ★ 匹配当前地图" if m else lb for lb, _p, m in templates]
            choice, ok = QInputDialog.getItem(
                self, "选择要安装的地图模板",
                f"所选文件夹里找到 {len(templates)} 个 EXP 地图模板，请选择当前地图对应的一个：",
                labels, 0, False)
            if not ok or not choice or choice not in labels:
                return
            label, tpl, _matched = templates[labels.index(choice)]

        if not snapshots.request_write_permission(f"安装 EXP 地图文件到地图「{map_name}」"):
            return

        res = EI.install(mission, tpl, overwrite=self.chk_overwrite.isChecked(), map_name=map_name)
        self.report.setPlainText(res.report)
        if res.ok:
            self.notice.emit("ok", f"EXP 安装：已把模板「{label}」安装到地图「{map_name}」")
        elif res.manifest is not None:
            self.notice.emit("warn", f"EXP 安装部分完成：{res.report.splitlines()[0] if res.report else ''}")
        else:
            self.notice.emit("warn", f"EXP 安装未完成：{res.report.splitlines()[0] if res.report else ''}")
        self.filesChanged.emit()
        if res.ok:
            self.tabs.set_current(0)
        self.refresh()
        if not res.ok:
            QMessageBox.warning(self, "EXP 安装未完成", res.report)

    # ---------------------------------------------------------------- 卸载
    def _uninstall_clicked(self) -> None:
        mission = self._mission
        if mission is None or not mission.is_dir():
            QMessageBox.warning(self, "找不到地图任务目录", "当前地图的任务目录不存在。")
            return
        st = EI.read_status(mission)
        if not st.installed:
            QMessageBox.information(
                self, "没有可删除的安装记录",
                "当前地图没有本页的安装记录（_exp_install.json）。\n"
                "磁盘上已有的 expansion_ce 等内容不是通过本页安装的，本页不会去删。")
            self.notice.emit("warn", "EXP 安装：当前地图没有本页的安装记录")
            return

        files = [x for x in ((st.manifest or {}).get("files") or []) if isinstance(x, dict)]
        n_new = sum(1 for x in files if x.get("action") != "overwritten")
        n_over = len(files) - n_new
        bits = [f"新增文件 {n_new} 个"]
        if n_over:
            bits.append(f"覆盖文件 {n_over} 个（还原原文件）")
        if (st.manifest or {}).get("ce", {}).get("added"):
            bits.append("CE 登记 expansion_ce")
        if st.n_events:
            bits.append(f"追加的坐标事件 {st.n_events} 个")
        ans = QMessageBox.question(
            self, "删除已安装的 EXP 文件",
            "将按安装记录清理当前地图里 EXP 安装写入的内容：\n\n"
            f"  · {' · '.join(bits)}\n\n"
            "地图里原有的内容不会动。确定删除？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return

        res = EI.uninstall(mission)
        self.report.setPlainText(res.report)
        if res.ok:
            self.notice.emit("ok", "EXP 卸载：已清理安装的文件 / CE 登记 / 坐标事件")
        else:
            self.notice.emit("warn", "EXP 卸载未全部完成，详见报告")
        self.filesChanged.emit()
        self.refresh()
        if not res.ok:
            QMessageBox.warning(self, "EXP 卸载未全部完成", res.report)
