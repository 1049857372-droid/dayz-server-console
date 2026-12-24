"""配置页（第三版）：地图 / 模组 两个子页签。

布局：
- 顶部两个子页签按钮，点击切换；
- 每个页签顶部标明**当前读取的位置**（由主窗口注入，只读展示）；
- 左侧「功能列表」列出本页的功能；文档型功能可就地展开成文件树；
- 右侧「配置详情」顶部一行：模式切换（文档 / 可视化 / 自定义装备设置 / 示例参考）+ 保存。

地图配置（``map``）的功能列表：
  安装经济核心文件 / types 编辑 / spawnabletypes 编辑 / events 编辑 / cfggameplay 编辑

模组配置（``mod``）的功能列表：
  VPP 管理（管理员密码 + Steam64 超级管理员，见 vpp_page.py）

★ 三个文档型 XML 功能各自的读取范围（2026-11-09 / 11-10 用户明确要求）：
  · types 编辑           → ``db/types.xml`` + ``MOD_types/``
  · spawnabletypes 编辑  → ``db/spawnabletypes.xml``（没有就 ``cfgspawnabletypes.xml``）
                          + ``MOD_spawnabletypes/``
  · events 编辑          → ``db/events.xml`` + ``MOD_events/``
  互不串门：原来的「地图配置目录」功能行与「模组存档目录」功能行已按用户要求删除，
  目录位置只在顶部「数据来源」里只读展示。

★ 2026-11-10 新增（用户明确要求）：
  · 「示例参考」= 模式栏第四项（放在可视化后面），只在 types 编辑下出现；
    内容是 ``samples_text.py`` 里硬编码的合并讲义（types 条目 + 刷新位置清单），
    不读任何外部文件，只读教学。
  · 「cfggameplay 编辑」= 单文件功能，文档模式改原始 JSON，
    可视化模式是 ``gameplay_page.py`` 的中文表单（每行下方带对应代码）。

★ 2026-11-10 晚（用户第二次要求）把「自定义初始装备」**并进 cfggameplay 编辑**：
  · 不再是独立功能行，改成 cfggameplay 模式栏的第三项「自定义装备设置」；
  · 文档模式 / 可视化模式共用一条工具行，上面有「＋ 创建自定义初始装备」
    （建 ``SpawnGear/`` 目录 + 模板 ``AllCharacter.json`` + 登记到
    ``PlayerData.spawnGearPresetFiles``，见 ``equip_ops.create``）；
  · 「自定义装备设置」页左栏是 ``SpawnGear/*.json`` 文件列表，点哪个编辑哪个，
    左下「＋ 新建」就地命名并生成一份模板（``equip_ops.create_preset``）；
    改动照旧点「保存」落盘（写前留 ``.bak``）。

★ 2026-11-10 深夜（用户第三次要求）：
  · 装备设置栏位里那个「＋ 创建自定义初始装备」与左下「＋ 新建」重复 → 删掉，
    一键建档按钮只留在文档 / 可视化两个栏位；
  · 它原来的位置改成 ``装备卡片 / 中文解读 / JSON 预览`` 三个视图切换，
    同时把底部固定 128px 的解读条整条删掉（用户说「有点碍事」）。

★ spawnabletypes / events 第一版**只有文档模式**，可视化按钮置灰（后续版本再加）。

★ 「安装经济核心文件」在 2026-11-09 重建后**只有文档模式一种编辑方式**：
  第二个栏位改叫「文件校验」（诊断面板，不是编辑器），工具行换成
  「新建CE / 一键清除 / 扫描地图 / 扫描模组 / 安装文件 / 打开地图目录」。
  「新建 CE」与「一键清除」立刻写盘生效；其余动作先规划成 ``ce_ops.Plan``
  （新文本进编辑器 + FileOp 排队），点「保存」才一起落地。
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import ce_ops as O
from . import equip_ops as EQ
from . import theme as T
from .animal_page import AnimalEventPage
from .zombie_page import ZombieEventPage
from .ce_check_page import CeCheckPage, CeReportDialog
from .ce_doc import KIND_FOLDERS, ROOT_TO_TYPE
from .ce_page import CeInstallPage
from .ce_toolbar import CeToolbar
from .equip_page import EquipPage
from .exp_install_page import ExpInstallPage
from .filedialogs import pick_dir, pick_files as _pick_files
from .gameplay_page import GameplayPage
from .globals_page import GlobalsPage
from .samples_page import SamplePage
from .spawn_page import SpawnPage
from .spawndoc import root_tag as _root_tag_of
from .spawndoc import sniff_unit
from .types_page import TypesPage
from .utils import open_in_explorer
from .vehicle_page import VehicleEventPage
from .vpp_page import VppPage
from .widgets import Btn, Panel, Switch, TabStrip

MODE_DOC = 0
MODE_VIS = 1
MODE_GEAR = 2   # cfggameplay · 自定义装备设置（编辑 SpawnGear/*.json）
MODE_REF = 3    # types 编辑 · 示例参考（只读讲义）

# 单个文件超过这个大小就不在编辑区打开（serverDZ.cfg 通常只有几 KB）
MAX_DOC_BYTES = 2 * 1024 * 1024

# 文档型功能：功能名 → 读取的 CE 目录（相对地图目录）。
# types 编辑额外多一个「服务器 types」= db/types.xml；另外两个读 db 里对应的原版文件
# 加各自的 MOD_* 目录（2026-11-10 用户要求补上 db 里那份）。
DOC_FEATURES: dict[str, str] = {
    "types 编辑": "MOD_types",
    "spawnabletypes 编辑": "MOD_spawnabletypes",
    "events 编辑": "MOD_events",
}

# 单文件功能：功能名 → 相对地图目录的文件名（不可展开，点开就是这个文件）
JSON_FEATURES: dict[str, str] = {
    "cfggameplay 编辑": "cfggameplay.json",
}

# 自定义初始装备：不再是独立功能行，已并进「cfggameplay 编辑」的模式栏
# （第三项「自定义装备设置」）。常量只作为标签与提示文案的单一出处。
EQUIP_FEATURE = "自定义初始装备"
GEAR_MODE_LABEL = "自定义装备设置"

# 地图页单文件 XML 功能：db/globals.xml（中央经济全局参数，直出中文可视化表单）
GLOBALS_FEATURE = "globals 编辑"
GLOBALS_FILE = "globals.xml"

# 地图页工具型功能：载具事件（只做新建：事件 → 配件概率 → 生成坐标）
VEHICLE_FEATURE = "载具事件"

# 地图页工具型功能：动物事件（事件 → 动物活动区域 → 事件的引入 → 文件的引入）
ANIMAL_FEATURE = "动物事件"

# 地图页工具型功能：丧尸事件（事件 → 丧尸活动区域 → 事件的引入 → 文件的引入）
ZOMBIE_FEATURE = "丧尸事件"

# 地图页工具型功能：EXP 安装（把 Expansion 官方地图模板装进地图任务目录 / 按清单删除）
EXP_INSTALL_FEATURE = "EXP 安装"

# 地图页功能行的完整顺序
MAP_FEATURES: list[str] = ["安装经济核心文件", *DOC_FEATURES, *JSON_FEATURES, GLOBALS_FEATURE,
                           VEHICLE_FEATURE, ANIMAL_FEATURE, ZOMBIE_FEATURE,
                           EXP_INSTALL_FEATURE]

# 只有文档模式的功能（可视化按钮置灰；vpp 页整条模式栏都不显示）
DOC_ONLY = ("spawnabletypes 编辑", "events 编辑")

# (key, 页签标题, 面板说明, 功能列表项)
SECTIONS: list[tuple[str, str, str, list[str]]] = [
    (
        "map",
        "地图配置",
        "地图目录 · mpmissions/<地图>",
        MAP_FEATURES,
    ),
    ("mod", "模组配置", "VPPAdminTools · 管理员凭证", ["VPP 管理"]),
]

SOURCE_NAMES = {"map": "地图目录", "mod": "VPP 目录"}

VPP_FEATURE = "VPP 管理"

CE_FILE = "cfgeconomycore.xml"
TYPES_DIR = "db"
TYPES_FILE = "types.xml"
SPAWN_FILE = "spawnabletypes.xml"
EVENTS_FILE = "events.xml"

# ★ 「types 编辑」只读两处（2026-11-09 用户明确要求）：
#   · db/types.xml    服务器原版 types
#   · MOD_types/      模组登记进来的 types（一层目录）
# 「spawnabletypes 编辑」读 db/spawnabletypes.xml（不存在时退回根目录的
# cfgspawnabletypes.xml）+ MOD_spawnabletypes/；「events 编辑」读 db/events.xml
# + MOD_events/（2026-11-10 用户要求补上 db 那两份）。
MOD_TYPES_FOLDER = KIND_FOLDERS["types"]        # "MOD_types"

# 文档模式搜索的命中高亮上限（原版 types.xml 三万行，全高亮会拖慢输入）
MAX_HITS = 400



def _short_path(path: str, limit: int = 70) -> str:
    """过长路径保留盘符 + 末尾若干段，避免从中间硬切。"""
    if len(path) <= limit:
        return path
    parts = [p for p in path.replace("/", "\\").split("\\") if p]
    if len(parts) <= 2:
        return path
    head, tail = parts[0], parts[1:]
    keep: list[str] = []
    while tail:
        candidate = "\\".join([head, "…", *([tail[-1]] + keep)])
        if len(candidate) > limit and keep:
            break
        keep.insert(0, tail.pop())
    return "\\".join([head, "…", *keep])


def _sniff_kind(path: Path) -> str:
    """粗判一个 xml 的根标签类型（只读开头 2KB，够用且快）。"""
    try:
        with path.open("rb") as fh:
            head = fh.read(2048).decode("utf-8", "ignore")
    except OSError:
        return ""
    head = re.sub(r"<!--.*?-->", "", head, flags=re.S)
    for root, kind in ROOT_TO_TYPE.items():
        if re.search(rf"<{root}\b", head):
            return kind
    return "other"


def _list_types_xml(folder: Path) -> list[Path]:
    """目录里**一层**的 .xml 文件（按名排序，`.xml.bak` 不算）。

    只认 ``suffix == .xml``：``FC_FISH.xml.bak`` 这类备份不会被列进来，
    否则一保存就多出一堆同名条目。
    """
    try:
        files = [p for p in folder.iterdir()
                 if p.is_file() and p.suffix.lower() == ".xml"]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name.lower())


def _decode(raw: bytes) -> tuple[str, str, str]:
    """解码文本，返回 (内容, 编码, 换行符)。

    DayZ 的 cfg 多为 UTF-8，也见过 ANSI/GBK 保存的，按序回退；
    换行符单独记下来，保存时按原样写回。
    """
    nl = "\r\n" if b"\r\n" in raw else "\n"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig", nl
    for enc in ("utf-8", "gbk", "cp1252"):
        try:
            return raw.decode(enc), enc, nl
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1", nl


class _Placeholder(QWidget):
    """空状态：小标签 + 标题 + 说明。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addStretch(1)

        self.kicker = QLabel("CONFIG · 界面占位")
        self.kicker.setObjectName("configKicker")
        self.kicker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.kicker.setFont(T.mono_font(8))

        self.title = QLabel("")
        self.title.setObjectName("configEmptyTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setFont(T.disp_font(11, True))

        self.sub = QLabel("")
        self.sub.setObjectName("configEmpty")
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub.setFont(T.mono_font(9))
        self.sub.setWordWrap(True)

        for w in (self.kicker, self.title, self.sub):
            lay.addWidget(w)
        lay.addStretch(1)
        lay.addSpacing(20)

    def set_text(self, title: str, sub: str, kicker: str = "") -> None:
        if kicker:
            self.kicker.setText(kicker)
        self.title.setText(title)
        self.sub.setText(sub)


class ConfigPage(QWidget):
    """配置页：子页签 + 左侧功能列表 + 右侧「文档 / 可视化」工作区。"""

    documentSaved = Signal(str)   # 保存成功，带回文件路径
    notice = Signal(str, str)     # (级别, 文本) 转给主窗口写操作日志
    vppDirChanged = Signal(str)   # VPP 目录被手动更换：主窗口负责落配置

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._sources: dict[str, str] = {}
        self._cur_index = -1

        self._mode = MODE_DOC
        self._doc_path: Path | None = None
        self._doc_enc = "utf-8"
        self._doc_nl = "\n"
        self._saved_text = ""
        self._dirty = False
        # 经济核心：扫描 / 安装等动作排队等候「保存」的磁盘操作
        self._ce_ops: list[O.FileOp] = []
        self._loading = False
        self._row_guard = False
        self._cur_row = 0
        self._doc_creatable = False

        # 文档型功能：当前选中的文件 + 文档搜索状态
        self._types_path: Path | None = None
        self._search_hits: list[QTextCursor] = []
        self._search_pos = -1

        # 功能列表：文档型功能都能就地展开成文件树（双击展开 / 收起）
        self._expanded: set[str] = set()      # 已展开的功能名（types 编辑 / …）
        self._doc_paths: dict[str, Path] = {}  # 功能名 → 它上次打开的文件，切回来能接上
        self._open_groups: set[str] = set()   # 已展开的目录名（统一小写，Windows 路径不敏感）
        self._cur_sel = ""                    # 当前选中行的标识，重建列表后用它还原
        self._equip_name = EQ.EQUIP_FILE      # 自定义初始装备：正在编辑哪个预设文件

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(9)

        # -- 子页签 ---------------------------------------------------
        self.tabs = TabStrip([s[1] for s in SECTIONS], "subtab")
        lay.addWidget(self.tabs)

        # -- 数据来源（只读） -----------------------------------------
        self.source_row = QWidget()
        self.source_row.setFixedHeight(22)
        sl = QHBoxLayout(self.source_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        self.source_key = QLabel("● 数据来源")
        self.source_key.setObjectName("chipKey")
        self.source_key.setFont(T.mono_font(8))
        self.source_val = QLabel("—")
        self.source_val.setObjectName("chipVal")
        self.source_val.setFont(T.mono_font(8))
        sl.addWidget(self.source_key)
        sl.addWidget(self.source_val, 1)
        lay.addWidget(self.source_row)

        # -- 左侧功能列表 / 右侧工作区 --------------------------------
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)

        self.p_list = Panel("功能列表", "")
        self.p_list.setFixedWidth(160)
        self.list = QListWidget()
        self.list.setObjectName("funcList")
        self.list.setFont(T.mono_font(9))
        self.list.setSpacing(0)
        self.list.itemDoubleClicked.connect(self._on_func_double_clicked)
        self.p_list.body.addWidget(self.list, 1)
        body.addWidget(self.p_list)

        self.p_detail = Panel("配置详情", "")
        self.p_detail.set_openable(True, "双击标题栏打开文件所在目录")
        self.p_detail.doubleClicked.connect(self._open_detail_dir)
        body.addWidget(self.p_detail, 1)

        # 工作区工具行：模式切换 + 状态 + 保存
        self.modes = TabStrip(
            ["文档模式", "可视化模式", GEAR_MODE_LABEL, "示例参考"],
            "subtab", stretch=False)
        self.doc_state = QLabel("—")
        self.doc_state.setObjectName("docState")
        self.doc_state.setFont(T.mono_font(8))
        self.btn_save = Btn("保存", "primary")
        self.btn_save.setFixedWidth(76)
        self.btn_save.setEnabled(False)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(10)
        toolbar.addWidget(self.modes)
        toolbar.addStretch(1)
        toolbar.addWidget(self.doc_state)
        toolbar.addWidget(self.btn_save)
        self.p_detail.body.addLayout(toolbar)

        # 工作区内容：编辑器 / 文档占位 / 可视化占位
        self.stack = QStackedWidget()
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("docEditor")
        self.editor.setFont(T.mono_font(9))
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        metrics = QFontMetricsF(self.editor.font())
        self.editor.setTabStopDistance(metrics.horizontalAdvance(" ") * 4)
        self.editor.setPlaceholderText("（空文件）")

        self.doc_empty = _Placeholder()
        self.vis_empty = _Placeholder()
        # ★ 重子页改为懒构建（首次用到才建）：ConfigPage 被「地图配置」一次性构造，
        #   原先把 13 个子页全部建好约 0.45s（其中树表控件首次样式初始化最贵），
        #   首次点开地图配置就卡住。现在只建轻量的 ce_page / vehicle_page，
        #   其余通过属性按需构造（属性名不变，外部与自检照旧直接访问）。
        self._pages: dict[str, QWidget] = {}
        self._page_hooks: dict[str, list] = {}
        self._ce_ready = False
        self.ce_page = CeInstallPage()          # 旧可视化页保留兼容，不再作为 CE 栏位
        self.vehicle_page = VehicleEventPage()  # 载具事件：新建（事件 → 配件概率 → 生成坐标）
        # 载具事件顶部文件条（路径 · 就绪）并入「配置详情」标题栏同一行（标题后、留白前）
        self.p_detail.head_layout.insertWidget(2, self.vehicle_page.head, 1)
        self.vehicle_page.head.setVisible(False)
        for _hw in (self.vehicle_page.head, *self.vehicle_page.head.findChildren(QWidget)):
            _hw.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        # 经济核心新工具行：六个动作，两个栏位共用同一条
        self.ce_toolbar = CeToolbar()

        # cfggameplay 工具行：文档模式 / 可视化模式都能看到「创建自定义初始装备」
        self.equip_bar = QWidget()
        eb = QHBoxLayout(self.equip_bar)
        eb.setContentsMargins(0, 0, 0, 0)
        eb.setSpacing(8)
        self.equip_dir_label = QLabel("—")
        self.equip_dir_label.setObjectName("chipVal")
        self.equip_dir_label.setFont(T.mono_font(8))
        self.equip_dir_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_create_equip = Btn("＋ 创建自定义初始装备", "primary")
        self.btn_create_equip.setFixedHeight(24)
        self.btn_create_equip.setToolTip(
            f"一步到位：建 {EQ.EQUIP_DIR} 目录、写一份模板 {EQ.EQUIP_FILE}、"
            "并把路径登记到 cfggameplay.json 的 PlayerData.spawnGearPresetFiles")
        self.btn_create_equip.clicked.connect(self._on_equip_create_asked)
        self.equip_hint = QLabel("")
        self.equip_hint.setFont(T.mono_font(8))
        self.equip_hint.setStyleSheet(f"color:{T.MUTED};")
        eb.addWidget(self.equip_dir_label, 1)
        eb.addWidget(self.equip_hint)
        eb.addWidget(self.btn_create_equip)
        self.equip_bar.setVisible(False)

        # 文档模式搜索条（只在 types 编辑的文档模式下出现）
        self.search_bar = self._build_search_bar()

        self.stack.addWidget(self.editor)
        self.stack.addWidget(self.doc_empty)
        self.stack.addWidget(self.vis_empty)
        self.stack.addWidget(self.ce_page)
        self.stack.addWidget(self.vehicle_page)

        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(6)
        content.addWidget(self.ce_toolbar)
        content.addWidget(self.equip_bar)
        content.addWidget(self.search_bar)
        content.addWidget(self.stack, 1)

        self.p_detail.body.addLayout(content, 1)

        lay.addLayout(body, 1)

        # -- 联动 -----------------------------------------------------
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.list.currentRowChanged.connect(self._on_row_changed)
        self.modes.currentChanged.connect(self._on_mode_changed)
        self.editor.textChanged.connect(self._on_text_changed)
        self.btn_save.clicked.connect(self._on_save_clicked)
        self.ce_page.textReady.connect(self._on_ce_text)
        self.ce_page.notice.connect(self.notice)
        self.ce_page.stateChanged.connect(self._on_ce_state)
        self.vehicle_page.notice.connect(self.notice)

        # 经济核心新工具行：六个动作
        self.ce_toolbar.newAsked.connect(self.new_ce)
        self.ce_toolbar.clearAsked.connect(self.clear_ce)
        self.ce_toolbar.scanMapAsked.connect(self.scan_map)
        self.ce_toolbar.scanModsAsked.connect(self.scan_mods)
        self.ce_toolbar.installAsked.connect(self.install_ce_files)
        self.ce_toolbar.openAsked.connect(self._ce_open_dir)

        self._on_tab_changed(0)

    # -- 懒构建子页 ---------------------------------------------------
    def _new_page(self, name: str) -> QWidget:
        if name == "ce_check_page":
            return CeCheckPage()
        if name == "types_page":
            return TypesPage()
        if name == "spawn_page":
            return SpawnPage()
        if name == "vpp_page":
            return VppPage()
        if name == "gameplay_page":
            return GameplayPage()
        if name == "globals_page":
            return GlobalsPage()
        if name == "animal_page":
            return AnimalEventPage()
        if name == "zombie_page":
            return ZombieEventPage()
        if name == "exp_install_page":
            return ExpInstallPage()
        if name == "equip_page":
            return EquipPage()
        if name == "ref_page":
            return SamplePage()
        raise KeyError(name)

    def _wire_page(self, name: str, pg: QWidget) -> None:
        if name == "ce_check_page":
            pg.notice.connect(self.notice)
            pg.set_ready(getattr(self, "_ce_ready", False))
        elif name == "types_page":
            pg.textReady.connect(self._on_types_text)
            pg.notice.connect(self.notice)
        elif name == "spawn_page":
            pg.textReady.connect(self._on_types_text)
            pg.notice.connect(self.notice)
        elif name == "vpp_page":
            pg.notice.connect(self.notice)
            pg.changeDir.connect(self.pick_vpp_dir)
            pg.dirtyChanged.connect(self._on_vpp_dirty)
        elif name in ("gameplay_page", "globals_page"):
            pg.textReady.connect(self._on_types_text)
        elif name == "equip_page":
            pg.textReady.connect(self._on_types_text)
            pg.notice.connect(self.notice)
            pg.fileChosen.connect(self._on_equip_file_chosen)
            pg.newAsked.connect(self._on_equip_new)
        elif name in ("animal_page", "zombie_page", "exp_install_page"):
            pg.notice.connect(self.notice)

    def _page(self, name: str) -> QWidget:
        pg = self._pages.get(name)
        if pg is not None:
            return pg
        pg = self._new_page(name)
        self._pages[name] = pg
        self.stack.addWidget(pg)
        self._wire_page(name, pg)
        for fn in self._page_hooks.get(name, []):
            try:
                fn(pg)
            except Exception:  # noqa: BLE001
                pass
        return pg

    def hook_page(self, name: str, fn) -> None:
        """子页构造完成时回调（已构造则立即调用）；给外部注入设置用，不触发提前构造。"""
        pg = self._pages.get(name)
        if pg is not None:
            try:
                fn(pg)
            except Exception:  # noqa: BLE001
                pass
        else:
            self._page_hooks.setdefault(name, []).append(fn)

    @property
    def ce_check_page(self) -> QWidget:
        return self._page("ce_check_page")

    @property
    def types_page(self) -> QWidget:
        return self._page("types_page")

    @property
    def spawn_page(self) -> QWidget:
        return self._page("spawn_page")

    @property
    def vpp_page(self) -> QWidget:
        return self._page("vpp_page")

    @property
    def gameplay_page(self) -> QWidget:
        return self._page("gameplay_page")

    @property
    def globals_page(self) -> QWidget:
        return self._page("globals_page")

    @property
    def animal_page(self) -> QWidget:
        return self._page("animal_page")

    @property
    def zombie_page(self) -> QWidget:
        return self._page("zombie_page")

    @property
    def exp_install_page(self) -> QWidget:
        return self._page("exp_install_page")

    @property
    def equip_page(self) -> QWidget:
        return self._page("equip_page")

    @property
    def ref_page(self) -> QWidget:
        return self._page("ref_page")

    # -- 外部注入：各页签读取的位置 -----------------------------------
    def set_sources(self, sources: dict[str, str]) -> None:
        self._sources = dict(sources)
        self._update_source()
        self._rebuild_list()
        # 正在编辑（有未保存改动）时保留编辑器内容，避免设置页保存后把草稿冲掉
        if not self._needs_save():
            self._load_document()

    def current_key(self) -> str:
        idx = max(0, self.tabs.current_index())
        return SECTIONS[idx][0]

    def is_ce_item(self) -> bool:
        """当前是否停在地图页的「安装经济核心文件」。"""
        data = self._cur_data()
        return (
            self.current_key() == "map"
            and data.get("kind") == "feature"
            and data.get("name") == "安装经济核心文件"
        )

    def _doc_feature(self) -> str:
        """当前所在的文档型功能名（types / spawnabletypes / events 编辑），否则空串。

        功能行、展开出来的目录行、文件行都算——靠行数据里的 ``feature`` 记住归属，
        这样三个功能共用一个编辑器也不会串到别人的文件上。
        """
        if self.current_key() != "map":
            return ""
        data = self._cur_data()
        if data.get("kind") == "feature":
            name = str(data.get("name") or "")
        else:
            name = str(data.get("feature") or "")
        return name if name in DOC_FEATURES else ""

    def is_types_item(self) -> bool:
        """当前是否停在某个文档型功能上（保留旧名字，外部与自检都在用）。"""
        return bool(self._doc_feature())

    def _feature_name(self) -> str:
        """当前所在的功能名（xml 文档 / 单文件 / 自定义初始装备都算），否则空串。

        功能行、展开出来的目录行、文件行都认，靠行数据里的 ``name`` / ``feature``
        记住归属 —— 多个功能共用一个编辑器也不会串到别人的文件上。
        """
        if self.current_key() != "map":
            return ""
        data = self._cur_data()
        if data.get("kind") == "feature":
            name = str(data.get("name") or "")
        else:
            name = str(data.get("feature") or "")
        return name if name in MAP_FEATURES else ""

    def _json_feature(self) -> str:
        """当前所在的是单文件功能（cfggameplay）时返回功能名。"""
        name = self._feature_name()
        return name if name in JSON_FEATURES else ""

    def is_gameplay_item(self) -> bool:
        """当前是否停在「cfggameplay 编辑」。"""
        return self._json_feature() == "cfggameplay 编辑"

    def is_equip_item(self) -> bool:
        """当前是否停在 cfggameplay 的「自定义装备设置」栏位（编辑 SpawnGear/*.json）。"""
        return self.is_gameplay_item() and self._mode == MODE_GEAR

    def is_equip_mode(self) -> bool:
        """同上，名字更直白（自检在用）。"""
        return self.is_equip_item()

    def _doc_like(self) -> bool:
        """当前功能是否用同一个编辑器装文本（xml / json / 预设 JSON 都算）。"""
        return bool(self._feature_name())

    def is_types_file(self) -> bool:
        return self._cur_data().get("kind") == "file"

    def is_vpp_item(self) -> bool:
        """当前是否停在模组配置的「VPP 管理」上。"""
        if self.current_key() != "mod":
            return False
        data = self._cur_data()
        return data.get("kind") == "feature" and data.get("name") == VPP_FEATURE

    def is_vehicle_item(self) -> bool:
        """当前是否停在地图配置的「载具事件」工具页上。"""
        return self.current_key() == "map" and self._feature_name() == VEHICLE_FEATURE

    def is_animal_item(self) -> bool:
        """当前是否停在地图配置的「动物事件」工具页上。"""
        return self.current_key() == "map" and self._feature_name() == ANIMAL_FEATURE

    def is_zombie_item(self) -> bool:
        """当前是否停在地图配置的「丧尸事件」工具页上。"""
        return self.current_key() == "map" and self._feature_name() == ZOMBIE_FEATURE

    def is_exp_install_item(self) -> bool:
        """当前是否停在地图配置的「EXP 安装」工具页上。"""
        return self.current_key() == "map" and self._feature_name() == EXP_INSTALL_FEATURE

    def _mission_dir(self) -> Path | None:
        raw = self._sources.get("map", "")
        p = Path(raw) if raw else None
        if p is None or not p.is_dir():
            return None
        # ★ mpmissions 根不是地图任务目录：防止把 MOD_types 等写进根目录（与地图任务同级）
        if p.name.lower() == "mpmissions":
            return None
        return p

    def _vpp_root(self) -> Path | None:
        """VPPAdminTools 目录（主窗口注入；没有就退回购档目录下的同名子目录）。"""
        raw = self._sources.get("vpp", "")
        if raw:
            return Path(raw)
        mod = self._sources.get("mod", "")
        return (Path(mod) / "VPPAdminTools") if mod else None

    # -- 功能列表：文档型功能可就地展开 ---------------------------------
    def _sub_dir(self, mission: Path, name: str) -> Path | None:
        """定位地图目录下的一层子目录（大小写不敏感：引擎按 Windows 路径匹配）。"""
        want = name.lower()
        try:
            for p in mission.iterdir():
                if p.is_dir() and p.name.lower() == want:
                    return p
        except OSError:
            return None
        return None

    def _mod_types_dir(self, mission: Path) -> Path | None:
        """兼容接口：定位 MOD_types（自检脚本在用）。"""
        return self._sub_dir(mission, MOD_TYPES_FOLDER)

    def _cur_data(self) -> dict:
        item = self.list.currentItem()
        if item is None:
            return {}
        return dict(item.data(Qt.ItemDataRole.UserRole) or {})

    @staticmethod
    def _item_data(item: QListWidgetItem | None) -> dict:
        if item is None:
            return {}
        return dict(item.data(Qt.ItemDataRole.UserRole) or {})

    @staticmethod
    def _sel_key(data: dict) -> str:
        kind = data.get("kind")
        if kind == "file":
            return "file:" + str(data.get("path", ""))
        if kind == "group":
            return "group:" + str(data.get("name", ""))
        return "feature:" + str(data.get("name", ""))

    def _feature_label(self, name: str) -> str:
        if self.current_key() == "map" and name in DOC_FEATURES:
            return ("▾ " if name in self._expanded else "▸ ") + name
        return name

    def _add_row(
        self,
        text: str,
        data: dict,
        tip: str = "",
        *,
        level: int = 0,
        dim: bool = False,
        active: bool = False,
    ) -> QListWidgetItem:
        item = QListWidgetItem(("   " * level) + text)
        item.setData(Qt.ItemDataRole.UserRole, data)
        font = T.mono_font(9 if level == 0 else 8, active)
        item.setFont(font)
        if active:
            item.setForeground(QColor(T.ACCENT))
        elif dim:
            item.setForeground(QColor(T.MUTED))
        elif level:
            item.setForeground(QColor(T.TEXT_DIM))
        if tip:
            item.setToolTip(tip)
        item.setSizeHint(QSize(0, 20 if level == 0 else 17))
        self.list.addItem(item)
        return item

    def _rebuild_list(self) -> None:
        """按当前页签与展开状态重建功能列表，并把选中行还原回去。"""
        idx = max(0, self.tabs.current_index())
        key, _title, _hint, items = SECTIONS[idx]
        self.list.blockSignals(True)
        self.list.clear()
        for name in items:
            tip = ""
            if key == "map" and name in DOC_FEATURES:
                tip = f"双击展开 / 收起 {name} 的文件列表"
            elif key == "map" and name == GLOBALS_FEATURE:
                tip = (f"点开就是 {TYPES_DIR}/{GLOBALS_FILE}：文档模式改原文，"
                       "可视化模式是中文表单（人口上限 / 清理时间 / 战利品刷新 / 玩家计时 / 世界环境）")
            elif key == "map" and name == VEHICLE_FEATURE:
                tip = "载具事件：新建（事件 → 配件概率 → 生成坐标）"
            elif key == "map" and name == ANIMAL_FEATURE:
                tip = ("动物事件：事件 → 动物活动区域 → 事件的引入 → 文件的引入"
                       "（可关联 @DayZ-Dog 模组目录自动识别四块内容）")
            elif key == "map" and name == ZOMBIE_FEATURE:
                tip = ("丧尸事件：事件 → 丧尸活动区域 → 事件的引入 → 文件的引入"
                       "（原版 Infected* 事件可直接载入修改，删除时按首次保存前快照还原）")
            elif key == "map" and name == EXP_INSTALL_FEATURE:
                tip = ("EXP 安装：选择当前地图对应的 EXP 模板文件夹即自动安装"
                       "（expansion/、expansion_ce/、CE 登记、坐标事件）；可一键删除已安装内容")
            elif key == "map" and name in JSON_FEATURES:
                tip = (f"点开就是 {JSON_FEATURES[name]}：文档模式改原文，"
                       "可视化模式是中文表单（每行下方有对应代码），"
                       f"第三个栏位「{GEAR_MODE_LABEL}」管出生装备预设")
            self._add_row(self._feature_label(name), {"kind": "feature", "name": name}, tip)
            if key == "map" and name in DOC_FEATURES and name in self._expanded:
                self._add_doc_rows(name)
        self.list.blockSignals(False)
        self._select_sel()

    def _add_doc_rows(self, feature: str) -> None:
        """展开出来的子行：只列该功能自己的来源。

        · types 编辑          → 「服务器 types」(db/types.xml) + ``MOD_types/``
        · spawnabletypes 编辑 → 「服务器 spawnabletypes」(db/spawnabletypes.xml，
                                没有就取根目录的 cfgspawnabletypes.xml) + ``MOD_spawnabletypes/``
        · events 编辑         → 「服务器 events」(db/events.xml) + ``MOD_events/``

        ★ 2026-11-09 / 11-10 用户明确要求：三个功能互不串门，其它 CE 目录
          （MOD_randompresets / MOD_other …）一律不进列表；它们的归档与登记
          仍由「安装经济核心文件」负责。db 里那一份原版文件在 11-10 补上，
          之前只有 MOD_* 目录，看不到服务器自己的配置。
        """
        mission = self._mission_dir()
        if mission is None:
            self._add_row("（还没有地图配置目录）", {"kind": "ghost"}, level=1, dim=True)
            return

        folder_name = DOC_FEATURES[feature]
        server, title, note = self._server_doc(feature, mission)
        exists = server.is_file()
        tip = str(server)
        if exists:
            if note:
                tip += f"\n{note}"
        else:
            tip += "\n（文件不存在）"
        self._add_row(
            title,
            {"kind": "file", "path": str(server), "feature": feature},
            tip,
            level=1,
            dim=not exists,
            active=self._types_path == server,
        )

        folder = self._sub_dir(mission, folder_name)
        if folder is None:
            self._add_row(
                f"（没有 {folder_name} 目录）",
                {"kind": "ghost"},
                f"{mission / folder_name}\n先到「安装经济核心文件」里新建 CE",
                level=1,
                dim=True,
            )
            return

        files = _list_types_xml(folder)
        opened = folder.name.lower() in self._open_groups
        head = ("▾ " if opened else "▸ ") + folder.name + f"  ·  {len(files)} 个文件"
        self._add_row(
            head,
            {"kind": "group", "name": folder.name, "feature": feature},
            f"{folder}\n双击{'收起' if opened else '展开'}",
            level=1,
        )
        if not opened:
            return
        if not files:
            self._add_row("（没有 xml 文件）", {"kind": "ghost"}, level=2, dim=True)
            return
        for f in files:
            kind = _sniff_kind(f)
            tip = str(f)
            if feature == "types 编辑":
                if kind == "spawnabletypes":
                    tip += "\n配件 / 货品表：双击进入配件表可视化"
                elif kind != "types":
                    tip += f"\n根标签是 <{kind or '未知'}>，不是 <types>：只能在文档模式里改"
                dim = kind not in ("types", "spawnabletypes")
            else:
                want = "spawnabletypes" if feature == "spawnabletypes 编辑" else "events"
                if kind != want:
                    tip += f"\n根标签是 <{kind or '未知'}>，不是 <{want}>：请确认文件是否放错目录"
                tip += "\n第一版只有文档模式"
                dim = kind != want
            self._add_row(
                f.name,
                {"kind": "file", "path": str(f), "feature": feature},
                tip,
                level=2,
                dim=dim,
                active=self._types_path == f,
            )

    @staticmethod
    def _server_doc(feature: str, mission: Path) -> tuple[Path, str, str]:
        """各功能对应的「服务器原版那一份」文件。

        spawnabletypes 有两条历史路径：新版在 ``db/spawnabletypes.xml``，
        老地图只有根目录的 ``cfgspawnabletypes.xml``（本机 chernarusplus 就是
        后者），所以先看 db，再退回根目录。
        """
        if feature == "types 编辑":
            return mission / TYPES_DIR / TYPES_FILE, "服务器 types", ""
        if feature == "events 编辑":
            return mission / TYPES_DIR / EVENTS_FILE, "服务器 events", ""
        db_file = mission / TYPES_DIR / SPAWN_FILE
        if db_file.is_file():
            return db_file, "服务器 spawnabletypes", ""
        legacy = mission / "cfgspawnabletypes.xml"
        if legacy.is_file():
            return legacy, "服务器 spawnabletypes", "（来自根目录 cfgspawnabletypes.xml）"
        return db_file, "服务器 spawnabletypes", "（db 与根目录都没有这份文件）"


    def _select_sel(self) -> None:
        """把选中行还原到 ``_cur_sel``（找不到就回到第一行）。"""
        row = None
        for i in range(self.list.count()):
            if self._sel_key(self._item_data(self.list.item(i))) == self._cur_sel:
                row = i
                break
        if row is None:
            row = 0
        self.list.blockSignals(True)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        self._cur_row = row

    def _on_func_double_clicked(self, item: QListWidgetItem) -> None:
        data = self._item_data(item)
        kind = data.get("kind")
        if kind == "feature":
            name = str(data.get("name") or "")
            if self.current_key() == "map" and name in DOC_FEATURES:
                sel = self._sel_key(data)
                # 双击等于「选中这一行 + 切展开状态」：有未保存改动时与单击一样先问
                if sel != self._cur_sel and self._needs_save() and not self._confirm_leave():
                    self._select_sel()
                    return
                self._cur_sel = sel
                if name in self._expanded:
                    self._expanded.discard(name)
                else:
                    self._expanded.add(name)
                # ★ 每个功能各记各的文件：切过来要接上它上次打开的那个
                self._types_path = self._doc_paths.get(name)
                self._rebuild_list()
                self.p_detail.hint_label.setText(name)
                # ★ 右侧要跟着切到这一项（上一次的文档不能留在新功能标题下）；
                #   但当前文档还有未保存改动时只刷新视图，绝不重载把改动丢掉。
                if self._needs_save():
                    self._refresh_view()
                else:
                    self._load_document()
            return
        if kind == "group":
            name = str(data.get("name"))
            key = name.lower()          # 引擎按 Windows 路径匹配，大小写不敏感
            if key in self._open_groups:
                self._open_groups.discard(key)
            else:
                self._open_groups.add(key)
            self._cur_sel = self._sel_key(data)
            self._rebuild_list()
            return
        if kind == "file":
            self.open_types_file(Path(str(data.get("path"))))

    def open_types_file(self, path: Path, feature: str | None = None) -> bool:
        """切换当前编辑的文档文件（有未保存改动时先确认）。

        ``feature`` 省略时按当前行归属判断；三个文档型功能各自记住自己的文件。

        注意：``same_row`` 为真说明这次点击本来就是点在这一行上（列表已经选中它），
        此时**不能重建列表**——正在 currentRowChanged 回调里把当前项删掉会踩到 Qt 的段错误。
        """
        feature = feature or self._doc_feature()
        cur = self._cur_data()
        same_row = cur.get("kind") == "file" and str(cur.get("path")) == str(path)
        if path == self._types_path and self._doc_path is not None and not self._needs_save():
            self._cur_sel = "file:" + str(path)
            if feature:
                self._doc_paths[feature] = path
            if not same_row:
                self._rebuild_list()
            self._refresh_view()
            return True
        if self._needs_save() and not self._confirm_leave():
            return False
        self._types_path = path
        self._cur_sel = "file:" + str(path)
        if feature:
            self._doc_paths[feature] = path
        self._open_groups.add(path.parent.name.lower())   # 顺手展开它所在的目录
        if not same_row:
            self._rebuild_list()                     # 选中行先切到目标文件
        self._load_document()
        self._refresh_view()
        return True

    # -- 文档模式搜索 --------------------------------------------------
    def _build_search_bar(self) -> QWidget:
        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("cfgSearch")
        self.search_edit.setPlaceholderText("在文档里搜索关键词（回车跳到下一处）")
        self.search_edit.setFixedHeight(26)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_text)
        self.search_edit.returnPressed.connect(lambda: self._goto_hit(1))

        self.search_info = QLabel("")
        self.search_info.setObjectName("docState")
        self.search_info.setFont(T.mono_font(8))
        self.search_info.setMinimumWidth(76)
        self.search_info.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.btn_search_prev = Btn("‹", "mini")
        self.btn_search_next = Btn("›", "mini")
        for b, tip in ((self.btn_search_prev, "上一处"), (self.btn_search_next, "下一处")):
            b.setFixedSize(22, 22)
            b.setToolTip(tip)
        self.btn_search_prev.clicked.connect(lambda: self._goto_hit(-1))
        self.btn_search_next.clicked.connect(lambda: self._goto_hit(1))

        h.addWidget(self.search_edit, 1)
        h.addWidget(self.search_info)
        h.addWidget(self.btn_search_prev)
        h.addWidget(self.btn_search_next)
        bar.setVisible(False)
        return bar

    def _on_search_text(self, text: str) -> None:
        doc = self.editor.document()
        needle = text.strip()
        self._search_hits = []
        self._search_pos = -1
        if not needle:
            self.editor.setExtraSelections([])
            self.search_info.setText("")
            return
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(T.SEL))
        fmt.setForeground(QColor(T.ACCENT))
        cursor = QTextCursor(doc)
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        hits: list[QTextCursor] = []
        while len(hits) < MAX_HITS:
            cursor = doc.find(needle, cursor)
            if cursor.isNull():
                break
            hits.append(QTextCursor(cursor))
        self._search_hits = hits
        sels = []
        for c in hits:
            sel = QTextEdit.ExtraSelection()
            sel.cursor = c
            sel.format = fmt
            sels.append(sel)
        self.editor.setExtraSelections(sels)
        if not hits:
            self.search_info.setText("未找到")
            return
        more = "+" if len(hits) >= MAX_HITS else ""
        self.search_info.setText(f"{len(hits)}{more} 处")
        self._goto_hit(1, first=True)

    def _goto_hit(self, delta: int, first: bool = False) -> None:
        if not self._search_hits:
            return
        if first:
            self._search_pos = 0
        else:
            self._search_pos = (self._search_pos + delta) % len(self._search_hits)
        cursor = self._search_hits[self._search_pos]
        self.editor.setTextCursor(cursor)
        self.editor.centerCursor()
        self.search_info.setText(f"{self._search_pos + 1}/{len(self._search_hits)} 处")

    def _target(self) -> tuple[Path | None, Path | None, bool]:
        """当前功能项对应的 (文件路径, 目录路径, 文件不存在时是否允许新建)。"""
        key = self.current_key()
        raw = self._sources.get(key, "")
        base = Path(raw) if raw else None

        if self.is_ce_item():
            if base is None or not base.is_dir():
                return None, base, False
            return base / CE_FILE, base, True
        if self._feature_name() == GLOBALS_FEATURE:
            mission = self._mission_dir()
            if mission is None:
                return None, None, False
            # 只改不建：缺文件时给提示，不凭空写一份空壳
            return mission / TYPES_DIR / GLOBALS_FILE, mission / TYPES_DIR, False
        json_feat = self._json_feature()
        if json_feat:
            mission = self._mission_dir()
            if mission is None:
                return None, None, False
            # 「自定义装备设置」栏位改的是 SpawnGear 里的预设，不是 cfggameplay.json
            # 本身（预设由「创建自定义装备」或「＋ 新建」产生，这里不给空文件兜底）
            if json_feat == "cfggameplay 编辑" and self._mode == MODE_GEAR:
                path = self.equip_file()
                return path, (path.parent if path else None), False
            # cfggameplay.json 只改不建：缺文件时先说明去哪生成，避免写出一份空壳
            return mission / JSON_FEATURES[json_feat], mission, False
        if self.is_types_item():
            if self._types_path is None:
                return None, self._mission_dir(), False
            return self._types_path, self._types_path.parent, False
        return None, (base if base and base.is_dir() else None), False

    # -- 模式 ---------------------------------------------------------
    def current_mode(self) -> int:
        idx = self.modes.current_index()
        return idx if idx in (MODE_VIS, MODE_GEAR, MODE_REF) else MODE_DOC

    def _on_mode_changed(self, index: int) -> None:
        feat = self._feature_name()
        # spawnabletypes / events 编辑第一版只有文档模式：切到可视化一律退回
        if feat in DOC_ONLY and index == MODE_VIS:
            self._revert_mode("这个功能第一版只有文档模式")
            return
        # 「自定义装备设置」只在 cfggameplay 编辑下出现
        if index == MODE_GEAR and feat != "cfggameplay 编辑":
            self._revert_mode(f"「{GEAR_MODE_LABEL}」只在 cfggameplay 编辑下提供")
            return
        # 「示例参考」只在 types 编辑下出现（其它功能没有可讲的内容）
        if index == MODE_REF and feat != "types 编辑":
            self._revert_mode("示例参考只在 types 编辑下提供")
            return

        new_mode = index if index in (MODE_VIS, MODE_GEAR, MODE_REF) else MODE_DOC
        if new_mode == self._mode:
            self._refresh_view()
            return
        # 换栏位可能换文件（cfggameplay.json ↔ SpawnGear/*.json），先处理未保存改动
        if self._needs_save() and not self._confirm_leave():
            self._revert_mode("已取消切换（当前改动未保存）")
            return
        self._mode = new_mode

        # 目标文件是否变了：变了才重新读盘，否则只刷新视图（不打断正在看的文档）
        old_path = self._doc_path
        new_path, _folder, _creatable = self._target()
        if new_path != old_path:
            self._load_document()
            return
        # 「文件校验」栏位的清单在 _refresh_view 里按当前文本重建
        if self._mode == MODE_VIS and self.is_types_item() and self._doc_path is not None:
            self._sync_types_page()
        self._refresh_view()

    def _revert_mode(self, why: str) -> None:
        """把模式栏退回上一个有效模式（不触发信号，避免递归）。"""
        self.modes.blockSignals(True)
        self.modes.set_current(self._mode)
        self.modes.blockSignals(False)
        self.notice.emit("info", why)

    # -- 页签 ---------------------------------------------------------
    def _on_tab_changed(self, index: int) -> None:
        if not (0 <= index < len(SECTIONS)):
            return
        # 有未保存改动时先确认，取消则退回原来的页签
        if 0 <= self._cur_index < len(SECTIONS) and index != self._cur_index:
            if self._needs_save() and not self._confirm_leave():
                self.tabs.blockSignals(True)
                self.tabs.set_current(self._cur_index)
                self.tabs.blockSignals(False)
                return
        self._cur_index = index
        self._row_guard = True

        _key, title, _hint, items = SECTIONS[index]
        self.p_list.hint_label.setText("")
        self.p_detail.hint_label.setText(title)

        self._cur_sel = "feature:" + items[0]
        self._rebuild_list()
        self._row_guard = False

        self._update_source()
        if self._cur_sel == "feature:" + VPP_FEATURE:
            self.p_detail.hint_label.setText(VPP_FEATURE)
        self._load_document()

    def _on_row_changed(self, row: int) -> None:
        if self._row_guard or row < 0:
            return
        item = self.list.item(row)
        if item is None:
            self.p_detail.hint_label.setText(SECTIONS[max(0, self._cur_index)][1])
            return
        data = self._item_data(item)
        kind = data.get("kind")
        sel = self._sel_key(data)

        if kind == "ghost":
            return
        if kind == "group":
            # 分组行只是展开/收起的把手，选它不动右侧内容
            self._cur_sel = sel
            return
        if kind == "file":
            if not self.open_types_file(Path(str(data.get("path")))):
                self._select_sel()          # 取消保存 → 选中行退回原来那一条
            return

        if sel != self._cur_sel and self._needs_save() and not self._confirm_leave():
            self._select_sel()
            return
        self._cur_sel = sel
        name = str(data.get("name") or "")
        if kind == "feature" and name in DOC_FEATURES:
            # 切到另一个文档型功能：把它自己上次打开的文件接上
            self._types_path = self._doc_paths.get(name)
        self.p_detail.hint_label.setText(name)
        self._load_document()

    # -- 文档读写 -----------------------------------------------------
    def _load_document(self) -> None:
        if self.is_exp_install_item():
            # EXP 安装是独立工具页：不读文档、不走编辑器
            self._doc_path = None
            self._dirty = False
            self._saved_text = ""
            self._loading = True
            self.editor.clear()
            self._loading = False
            self._update_doc_state()
            self._refresh_view()
            return
        if self.is_vehicle_item():
            # 载具事件是独立工具页：不读文档、不走编辑器
            self._doc_path = None
            self._dirty = False
            self._saved_text = ""
            self._loading = True
            self.editor.clear()
            self._loading = False
            self._update_doc_state()
            self._refresh_view()
            return
        if self.is_animal_item():
            # 动物事件是独立工具页：不读文档、不走编辑器
            self._doc_path = None
            self._dirty = False
            self._saved_text = ""
            self._loading = True
            self.editor.clear()
            self._loading = False
            self._update_doc_state()
            self._refresh_view()
            return
        if self.is_zombie_item():
            # 丧尸事件是独立工具页：不读文档、不走编辑器
            self._doc_path = None
            self._dirty = False
            self._saved_text = ""
            self._loading = True
            self.editor.clear()
            self._loading = False
            self._update_doc_state()
            self._refresh_view()
            return
        if self.is_vpp_item():
            # VPP 管理不是文档编辑器：清空编辑器、把两份配置文件读进面板
            self._doc_path = None
            self._dirty = False
            self._saved_text = ""
            self._loading = True
            self.editor.clear()
            self._loading = False
            self.vpp_page.set_root(self._vpp_root())
            self._update_doc_state()
            self._refresh_view()
            return
        path, _folder, creatable = self._target()
        self._doc_creatable = creatable
        exists = bool(path and path.is_file())
        usable = exists or (creatable and path is not None and path.parent.is_dir())
        self._doc_path = path if (path is not None and usable) else None
        self._dirty = False

        if self._doc_path is None or not exists:
            self._loading = True
            self.editor.clear()
            self._loading = False
            self._saved_text = ""
            self._update_doc_state()
            self._refresh_view()
            return

        try:
            if self._doc_path.stat().st_size > MAX_DOC_BYTES:
                raise ValueError("文件过大")
            text, enc, nl = _decode(self._doc_path.read_bytes())
        except (OSError, ValueError):
            self._loading = True
            self.editor.clear()
            self._loading = False
            self._doc_path = None
            self._saved_text = ""
            self._update_doc_state()
            self._refresh_view()
            return

        self._doc_enc = enc
        self._doc_nl = nl
        self._saved_text = text.replace("\r\n", "\n")
        self._loading = True
        self.editor.setPlainText(self._saved_text)
        self._loading = False
        self._update_doc_state()
        self._refresh_view()

    def _on_text_changed(self) -> None:
        if self._loading:
            return
        self._dirty = bool(self._doc_path) and self.editor.toPlainText() != self._saved_text
        if self.is_ce_item():
            # 手动删掉 CE 块也要立刻把功能按钮置灰
            ready = O.ce_ready(self._mission_dir(), self.editor.toPlainText())
            self.ce_toolbar.set_ready(ready)
            self._set_ce_check_ready(ready)
        self._update_doc_state()

    def _set_ce_check_ready(self, ready: bool) -> None:
        """记住文件校验页的就绪状态；页面尚未构建时不触发构建，等它首次显示再同步。"""
        self._ce_ready = bool(ready)
        pg = self._pages.get("ce_check_page")
        if pg is not None:
            pg.set_ready(ready)

    def _needs_save(self) -> bool:
        """文本脏、经济核心有排队文件操作、或 VPP 面板有未保存改动。"""
        if self.is_vpp_item():
            return self.vpp_page.is_dirty()
        return self._dirty or (self.is_ce_item() and bool(self._ce_ops))

    def save_document(self) -> tuple[bool, str]:
        """把编辑器内容写回文件；写前留一份同名 `.bak`。

        经济核心页会先把排队的文件操作（扫描 / 安装规划）落地，再写核心文件，
        这样「保存」是唯一生效点，不会出现登记写了但文件没搬的半吊子状态。
        """
        if self.is_vpp_item():
            # VPP 管理属于模组配置：写前做存档点检查并登记原版备份
            try:
                from . import snapshots as _snaps
                from . import vpp_doc as _vppdoc
                if not _snaps.request_write_permission("保存 VPP 管理配置"):
                    return False, "已取消保存"
                root = self.vpp_page.root()
                if root is not None:
                    for fp in (_vppdoc.cred_path(root), _vppdoc.admin_path(root)):
                        _snaps.snapshot_before_write(fp, "vpp")
            except Exception:  # noqa: BLE001
                pass
            ok, msg = self.vpp_page.save()
            if ok:
                self._dirty = False
                self._saved_text = ""
                self._update_doc_state(just_saved=True)
                root = self.vpp_page.root()
                if root is not None:
                    self.documentSaved.emit(str(root))
                try:
                    win = getattr(self, "win", None)
                    fn = getattr(win, "_refresh_snapshot_labels", None)
                    if callable(fn):
                        fn()
                except Exception:  # noqa: BLE001
                    pass
            return ok, msg
        if self._doc_path is None:
            return False, "当前页没有可保存的文档"
        if self.current_key() == "map":
            # 保存地图配置前：未绑定预设时提醒绑定（回档点）；已绑定则确保切到该预设档
            try:
                from . import snapshots as _snaps
                if not _snaps.request_write_permission(f"保存地图配置 {self._doc_path.name}"):
                    return False, "已取消保存"
            except Exception:  # noqa: BLE001
                pass
        if self._ce_ops:
            done, problems = O.apply_ops(self._ce_ops)
            self._ce_ops = []
            if problems:
                self.notice.emit("warn", "经济核心：部分文件操作失败 → "
                                 + "；".join(problems[:3]))
            else:
                self.notice.emit("ok", f"经济核心：已执行 {done} 个文件操作")
        text = self.editor.toPlainText()
        data = text.replace("\r\n", "\n")
        if self._doc_nl == "\r\n":
            data = data.replace("\n", "\r\n")
        try:
            payload = data.encode(self._doc_enc)
        except UnicodeEncodeError:
            return False, f"文件原编码为 {self._doc_enc}，当前内容含有该编码无法表示的字符"

        try:
            if self._doc_path.exists():
                try:
                    from . import snapshots as _bk
                    _bk.snapshot_before_write(self._doc_path)
                except Exception:  # noqa: BLE001
                    bak = self._doc_path.with_name(self._doc_path.name + ".bak")
                    if not bak.exists():
                        shutil.copy2(self._doc_path, bak)
            self._doc_path.write_bytes(payload)
        except OSError as exc:
            return False, f"写入失败：{exc}"

        self._saved_text = text
        self._dirty = False
        if self._feature_name() == GLOBALS_FEATURE:
            self.globals_page.mark_saved()
        self._update_doc_state(just_saved=True)
        self.documentSaved.emit(str(self._doc_path))
        return True, f"已保存 {self._doc_path.name}"

    def _on_save_clicked(self) -> None:
        ok, msg = self.save_document()
        if not ok:
            box = QMessageBox(self)
            box.setWindowTitle("保存失败")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("无法写入该文件。")
            box.setInformativeText(msg)
            box.exec()

    def _confirm_leave(self) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("有未保存的修改")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("当前文档已修改，尚未保存。")
        name = self._doc_path.name if self._doc_path else "文档"
        box.setInformativeText(f"切换后「{name}」的改动会丢失。")
        b_save = box.addButton("保存并切换", QMessageBox.ButtonRole.AcceptRole)
        b_drop = box.addButton("放弃修改", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_save)
        box.exec()
        if box.clickedButton() is b_save:
            return self.save_document()[0]
        return box.clickedButton() is b_drop

    # -- 视图刷新 -----------------------------------------------------
    def _update_doc_state(self, just_saved: bool = False) -> None:
        if self.is_exp_install_item():
            self.doc_state.setText("")
            self.btn_save.setEnabled(False)
            return
        if self.is_vehicle_item():
            self.doc_state.setText("")
            self.btn_save.setEnabled(False)
            return
        if self.is_animal_item():
            self.doc_state.setText("")
            self.btn_save.setEnabled(False)
            return
        if self.is_zombie_item():
            self.doc_state.setText("")
            self.btn_save.setEnabled(False)
            return
        if self._mode == MODE_REF:
            # 示例参考是纯只读讲义：没有「保存」这回事
            self.doc_state.setText("○ 只读示例")
            self.doc_state.setStyleSheet(f"color:{T.MUTED};")
            self.btn_save.setEnabled(False)
            return
        if self.is_vpp_item():
            if self.vpp_page.is_dirty():
                self.doc_state.setText("● 已修改 · 未保存")
                self.doc_state.setStyleSheet(f"color:{T.WARN};")
                self.btn_save.setEnabled(True)
            elif just_saved:
                self.doc_state.setText("✓ 已保存")
                self.doc_state.setStyleSheet(f"color:{T.ACCENT};")
                self.btn_save.setEnabled(False)
            else:
                self.doc_state.setText("○ 未修改")
                self.doc_state.setStyleSheet(f"color:{T.MUTED};")
                self.btn_save.setEnabled(False)
            return
        if self._doc_path is None:
            self.doc_state.setText("—")
            self.doc_state.setStyleSheet(f"color:{T.MUTED};")
            self.btn_save.setEnabled(False)
            return
        if self._needs_save():
            self.doc_state.setText("● 已修改 · 未保存")
            self.doc_state.setStyleSheet(f"color:{T.WARN};")
            self.btn_save.setEnabled(True)
        elif just_saved:
            self.doc_state.setText("✓ 已保存")
            self.doc_state.setStyleSheet(f"color:{T.ACCENT};")
            self.btn_save.setEnabled(False)
        else:
            self.doc_state.setText("○ 未修改")
            self.doc_state.setStyleSheet(f"color:{T.MUTED};")
            self.btn_save.setEnabled(False)

    def _refresh_view(self) -> None:
        ce_item = self.is_ce_item()
        vpp_item = self.is_vpp_item()
        feature = self._feature_name()          # xml / json / 出生装备都算
        if feature == EXP_INSTALL_FEATURE:
            # EXP 安装：独立工具页，不用模式栏 / 保存按钮 / 文档搜索 / 经济核心工具行
            self.vehicle_page.head.setVisible(False)
            self.modes.setVisible(False)
            self.doc_state.setVisible(False)
            self.btn_save.setVisible(False)
            self.ce_toolbar.setVisible(False)
            self.equip_bar.setVisible(False)
            self.search_bar.setVisible(False)
            if self.search_edit.text():
                self.search_edit.clear()
            mission = self._mission_dir()
            self.p_detail.hint_label.setText(f"{EXP_INSTALL_FEATURE} · 安装 Expansion 官方地图文件")
            self.p_detail.hint_label.setToolTip(str(mission) if mission else "")
            self.exp_install_page.set_context(mission)
            self.stack.setCurrentWidget(self.exp_install_page)
            self._update_doc_state()
            return
        if feature == VEHICLE_FEATURE:
            # 添加载具事件：独立工具页，不用模式栏 / 保存按钮 / 文档搜索；文件条在标题栏同一行
            self.vehicle_page.head.setVisible(True)
            self.modes.setVisible(False)
            self.doc_state.setVisible(False)
            self.btn_save.setVisible(False)
            self.ce_toolbar.setVisible(False)
            self.equip_bar.setVisible(False)
            self.search_bar.setVisible(False)
            if self.search_edit.text():
                self.search_edit.clear()
            mission = self._mission_dir()
            self.p_detail.hint_label.setText(f"{VEHICLE_FEATURE} · 新建（事件 → 配件 → 坐标）")
            self.p_detail.hint_label.setToolTip(str(mission) if mission else "")
            self.vehicle_page.set_context(mission)
            self.stack.setCurrentWidget(self.vehicle_page)
            self._update_doc_state()
            return
        if feature == ANIMAL_FEATURE:
            # 动物事件：独立工具页，不用模式栏 / 保存按钮 / 文档搜索
            self.vehicle_page.head.setVisible(False)
            self.modes.setVisible(False)
            self.doc_state.setVisible(False)
            self.btn_save.setVisible(False)
            self.ce_toolbar.setVisible(False)
            self.equip_bar.setVisible(False)
            self.search_bar.setVisible(False)
            if self.search_edit.text():
                self.search_edit.clear()
            mission = self._mission_dir()
            self.p_detail.hint_label.setText(f"{ANIMAL_FEATURE} · 事件 → 活动区域 → 引入")
            self.p_detail.hint_label.setToolTip(str(mission) if mission else "")
            self.animal_page.set_context(mission)
            self.stack.setCurrentWidget(self.animal_page)
            self._update_doc_state()
            return
        if feature == ZOMBIE_FEATURE:
            # 丧尸事件：独立工具页，不用模式栏 / 保存按钮 / 文档搜索
            self.vehicle_page.head.setVisible(False)
            self.modes.setVisible(False)
            self.doc_state.setVisible(False)
            self.btn_save.setVisible(False)
            self.ce_toolbar.setVisible(False)
            self.equip_bar.setVisible(False)
            self.search_bar.setVisible(False)
            if self.search_edit.text():
                self.search_edit.clear()
            mission = self._mission_dir()
            self.p_detail.hint_label.setText(f"{ZOMBIE_FEATURE} · 事件 → 活动区域 → 引入")
            self.p_detail.hint_label.setToolTip(str(mission) if mission else "")
            self.zombie_page.set_context(mission)
            self.stack.setCurrentWidget(self.zombie_page)
            self._update_doc_state()
            return
        self.vehicle_page.head.setVisible(False)
        self.doc_state.setVisible(True)
        self.btn_save.setVisible(True)
        doc_feature = self._doc_feature()       # 只有 xml 那三个
        types_item = bool(doc_feature)
        json_feature = self._json_feature()
        equip_item = self.is_equip_item()
        globals_item = feature == GLOBALS_FEATURE
        doc_only = doc_feature in DOC_ONLY
        ref_ok = doc_feature == "types 编辑"
        mission = self._mission_dir()
        text = self.editor.toPlainText()

        # 模式栏：可视化在 CE 页改叫「文件校验」；
        # 「自定义装备设置」只在 cfggameplay 编辑下出现，示例参考只在 types 编辑下出现
        self.modes.setVisible(not vpp_item)
        self.doc_state.setVisible(True)
        self.btn_save.setVisible(True)
        self.modes.buttons[1].setText("文件校验" if ce_item else "可视化模式")
        self.modes.buttons[1].setEnabled(not doc_only and not vpp_item)
        self.modes.buttons[1].setToolTip(
            "第一版只有文档模式，可视化后续版本再加" if doc_only else "")
        gear_ok = json_feature == "cfggameplay 编辑"
        self.modes.buttons[MODE_GEAR].setVisible(gear_ok and not vpp_item)
        self.modes.buttons[MODE_REF].setVisible(ref_ok and not vpp_item)
        if (
            (doc_only and self._mode == MODE_VIS)
            or (self._mode == MODE_GEAR and not gear_ok)
            or (self._mode == MODE_REF and not ref_ok)
        ):
            self.modes.blockSignals(True)
            self.modes.set_current(MODE_DOC)
            self.modes.blockSignals(False)
            self._mode = MODE_DOC

        # 经济核心工具行常驻；没点过「新建CE」时五个功能按钮全部置灰
        self.ce_toolbar.setVisible(ce_item)
        self.ce_toolbar.set_usable(mission is not None)
        ready = O.ce_ready(mission, text) if ce_item else False
        self.ce_toolbar.set_ready(ready)
        self._set_ce_check_ready(ready)

        # cfggameplay 工具行：「创建自定义初始装备」只属于文档 / 可视化两个栏位。
        # ★ 装备设置栏位（MODE_GEAR）整条隐藏 —— 那一页建预设走左下「＋ 新建」，
        #   一键建档按钮留在前两个栏位（2026-11-10 用户两次指出这里的重复）。
        self.equip_bar.setVisible(
            gear_ok and not vpp_item and self._mode != MODE_GEAR)
        if gear_ok:
            self._sync_equip_bar()

        if vpp_item:
            self.search_bar.setVisible(False)
            if self.search_edit.text():
                self.search_edit.clear()
            self.stack.setCurrentWidget(self.vpp_page)
            return

        want_search = (self._mode == MODE_DOC and self._doc_path is not None
                       and bool(feature))
        self.search_bar.setVisible(want_search)
        if not want_search and self.search_edit.text():
            self.search_edit.clear()

        # -- 面板标题：功能 + 当前文件 ---------------------------------
        if types_item:
            if doc_feature == "types 编辑":
                is_spawn = _root_tag_of(self.editor.toPlainText()) == "spawnabletypes"
                label = "配件表" if is_spawn else "types 编辑"
            else:
                label = doc_feature
            if self._types_path is None:
                self.p_detail.hint_label.setText(f"{label} · 未选择文件")
            else:
                mission = self._mission_dir()
                try:
                    rel = (self._types_path.relative_to(mission) if mission
                           else Path(self._types_path.name))
                except ValueError:
                    rel = Path(self._types_path.name)
                self.p_detail.hint_label.setText(f"{label} · {rel.as_posix()}")
                if str(rel).replace("\\", "/").startswith(f"{TYPES_DIR}/"):
                    self.p_detail.hint_label.setToolTip(
                        "改的是原版 db 里的文件；保存前会自动留一份 .bak"
                    )
                else:
                    self.p_detail.hint_label.setToolTip(str(self._types_path))
        elif json_feature:
            name = JSON_FEATURES[json_feature]
            if equip_item:
                hint = (f"{GEAR_MODE_LABEL} · {EQ.EQUIP_DIR}/{self._equip_name}"
                        + ("" if self._doc_path else " · 未创建"))
            else:
                hint = f"{json_feature} · {name}" + ("" if self._doc_path else " · 未找到")
            self.p_detail.hint_label.setText(hint)
            self.p_detail.hint_label.setToolTip(
                str(self._doc_path) if self._doc_path else str(mission or ""))
        elif globals_item:
            self.p_detail.hint_label.setText(
                f"{GLOBALS_FEATURE} · {TYPES_DIR}/{GLOBALS_FILE}"
                + ("" if self._doc_path else " · 未找到"))
            self.p_detail.hint_label.setToolTip(
                str(self._doc_path) if self._doc_path else str(mission or ""))

        # -- 自定义装备设置（左列表 / 右插槽表） ------------------------
        if self._mode == MODE_GEAR:
            self._sync_equip_page()
            self.stack.setCurrentWidget(self.equip_page)
            self._update_doc_state()
            return

        # -- 示例参考（只读，不参与保存） -------------------------------
        if self._mode == MODE_REF:
            self.stack.setCurrentWidget(self.ref_page)
            self._update_doc_state()
            return

        if self._mode == MODE_VIS:
            if ce_item:
                self.ce_check_page.set_context(mission, text)
                self.stack.setCurrentWidget(self.ce_check_page)
                return
            if json_feature:
                if self._doc_path is None:
                    self.vis_empty.set_text(
                        "找不到 cfggameplay.json",
                        f"这个地图目录里没有 {JSON_FEATURES[json_feature]}：\n"
                        f"{_short_path(str(mission or ''))}\n"
                        "先在服务器里生成一份（或放一份官方默认文件），再来这里改。",
                        "VISUAL · 缺少文件",
                    )
                    self.stack.setCurrentWidget(self.vis_empty)
                    return
                self._sync_gameplay_page()
                self.stack.setCurrentWidget(self.gameplay_page)
                return
            if globals_item:
                if self._doc_path is None:
                    self.vis_empty.set_text(
                        f"找不到 {GLOBALS_FILE}",
                        f"当前地图目录的 {TYPES_DIR}/{GLOBALS_FILE} 不存在：\n"
                        f"{_short_path(str(mission or ''))}\n"
                        "请确认地图目录里带有 db/globals.xml（原版地图都自带）。",
                        "VISUAL · 缺少文件",
                    )
                    self.stack.setCurrentWidget(self.vis_empty)
                    return
                self._sync_globals_page()
                self.stack.setCurrentWidget(self.globals_page)
                return
            if types_item:
                if self._doc_path is None:
                    self.vis_empty.set_text(
                        "还没有选择 types 文件",
                        "在左侧「功能列表」里双击「types 编辑」展开文件，\n"
                        "再双击「服务器 types」（db/types.xml）或 MOD_types 里的\n"
                        "某个文件即可进入。",
                        "VISUAL · 未选择文件",
                    )
                    self.stack.setCurrentWidget(self.vis_empty)
                    return
                # 同一个入口按根标签分流：<types> 走物品表，<spawnabletypes> 走配件表
                if _root_tag_of(self.editor.toPlainText()) == "spawnabletypes":
                    self._sync_spawn_page()
                    sdoc = self.spawn_page.doc
                    if sdoc is None or not sdoc.count:
                        self.vis_empty.set_text(
                            "没有可编辑的条目",
                            "这个文件里没有解析到 <type name=\"...\"> 条目。\n"
                            "请用「文档模式」直接编辑。",
                            "VISUAL · 无法成表",
                        )
                        self.stack.setCurrentWidget(self.vis_empty)
                    else:
                        self.stack.setCurrentWidget(self.spawn_page)
                    return
                self._sync_types_page()
                doc = self.types_page.doc
                if doc is None or not doc.count:
                    self.vis_empty.set_text(
                        "没有可编辑的条目",
                        "这个文件里没有解析到 <type> 条目。\n"
                        "可能是配件表（spawnabletypes），请用「文档模式」直接编辑。",
                        "VISUAL · 无法成表",
                    )
                    self.stack.setCurrentWidget(self.vis_empty)
                elif doc.root != "types":
                    self.vis_empty.set_text(
                        f"这是 <{doc.root or '未知'}> 文件，表格编辑不适用",
                        "可视化只支持 <types>（物品刷新）和 "
                        "<spawnabletypes>（配件/货品）。\n"
                        "随机预设等其它文件请在「文档模式」里改。",
                        "VISUAL · 类型不匹配",
                    )
                    self.stack.setCurrentWidget(self.vis_empty)
                else:
                    self.stack.setCurrentWidget(self.types_page)
                return
            if self._doc_path is None:
                self.vis_empty.set_text(
                    "可视化模式暂不可用",
                    "本页没有可直接编辑的文档文件。\n切回「文档模式」可以看到具体原因。",
                    "VISUAL · 无文档",
                )
                self.stack.setCurrentWidget(self.vis_empty)
            return
        if self._doc_path is not None:
            if ce_item and not self._doc_path.exists():
                self.editor.setPlaceholderText(
                    f"（空文件）保存后会在这里创建 {CE_FILE}"
                )
            else:
                self.editor.setPlaceholderText("（空文件）")
            self.stack.setCurrentWidget(self.editor)
            return

        raw = self._sources.get(self.current_key(), "")
        self.stack.setCurrentWidget(self.doc_empty)
        if types_item:
            if self._types_path is None:
                if doc_feature == "types 编辑":
                    title = "先选一个 types 文件"
                    sub = ("双击左侧「types 编辑」展开文件列表：\n"
                           "· 「服务器 types」= db/types.xml（原版）\n"
                           "· MOD_types = 模组登记进来的 types（双击展开）\n"
                           "这个功能只读这两处；其它 MOD_* 目录请到「安装经济核心文件」打理。")
                else:
                    folder_name = DOC_FEATURES[doc_feature]
                    title = f"先选一个 {folder_name} 里的文件"
                    sub = (f"双击左侧「{doc_feature}」展开 {folder_name}（只读这一层目录）。\n"
                           "第一版只有文档模式：改动直接写回原文件，保存前自动留 .bak。")
                self.doc_empty.set_text(title, sub, f"CONFIG · {doc_feature}")
            else:
                self.doc_empty.set_text(
                    "文件不存在",
                    f"配置里记录的位置在本机找不到：\n{_short_path(str(self._types_path))}",
                    "CONFIG · 路径失效",
                )
        elif json_feature:
            self.doc_empty.set_text(
                f"缺少 {JSON_FEATURES[json_feature]}",
                f"这个地图目录里没有 {JSON_FEATURES[json_feature]}：\n"
                f"{_short_path(str(mission or ''))}\n"
                "服务器此时按默认值走；要自定义就放一份官方默认文件进去再来改。",
                "CONFIG · 缺少 cfggameplay",
            )
        elif globals_item:
            self.doc_empty.set_text(
                f"缺少 {GLOBALS_FILE}",
                f"这个地图目录里没有 {TYPES_DIR}/{GLOBALS_FILE}：\n"
                f"{_short_path(str(mission or ''))}\n"
                "请确认地图目录里有 db/globals.xml（原版地图都自带）。",
                "CONFIG · 缺少 globals",
            )
        elif ce_item and raw:
            self.doc_empty.set_text(
                f"缺少 {CE_FILE}",
                f"这个地图目录里没有 {CE_FILE}：\n{_short_path(raw)}\n"
                "经济文件必须先登记到该文件才能被服务器读取。",
                "CONFIG · 缺少经济核心",
            )
        elif not raw:
            self.doc_empty.set_text(
                "未读取到文件",
                "请先在设置里指定本页对应的位置（或重新选择开服脚本目录）。",
                "CONFIG · 无来源",
            )
        elif Path(raw).is_dir():
            self.doc_empty.set_text(
                "文档模式暂不可用",
                f"该页读取的是目录，不是单个文件：\n{_short_path(raw)}\n"
                "「安装经济核心文件」里可以看到并编辑 cfgeconomycore.xml。",
                "CONFIG · 目录",
            )
        else:
            self.doc_empty.set_text(
                "文件不存在",
                f"配置里记录的位置在本机找不到：\n{_short_path(raw)}\n请到设置里重新指定。",
                "CONFIG · 路径失效",
            )

    # -- 经济核心（地图页第一项） --------------------------------------
    def _ce_mods_root(self) -> Path | None:
        """主窗口注入的 A_Mods 目录（扫描模组用）。"""
        raw = self._sources.get("mods", "")
        p = Path(raw) if raw else None
        return p if p is not None and p.is_dir() else None

    def _ce_guard(self) -> bool:
        """★ 未保存就点其它功能 → 提醒保存；给「保存并继续」一步到位。"""
        if not self._needs_save():
            return True
        box = QMessageBox(self)
        box.setWindowTitle("请先保存")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("当前有未保存的修改，请先点「保存」再执行其它操作。")
        box.setInformativeText(
            "扫描 / 安装产生的改动会先落在文档里，手动保存后才生效。"
        )
        b_save = box.addButton("保存并继续", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("返回", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_save)
        box.exec()
        if box.clickedButton() is b_save:
            return self.save_document()[0]
        return False

    def _apply_plan(self, plan: O.Plan, title: str) -> None:
        """规划落地到编辑器 + FileOp 排队；只有点「保存」才真正生效。"""
        if plan.text != self.editor.toPlainText():
            self.editor.setPlainText(plan.text)
        self._ce_ops.extend(plan.ops)
        self._update_doc_state()
        head = plan.report.splitlines()[0] if plan.report else ""
        self.notice.emit("info", f"经济核心 · {title}：{head}")
        CeReportDialog(self, title, plan.report, ok=not plan.skipped).exec()

    def new_ce(self) -> tuple[bool, str]:
        """★ 立刻生效：写四个**空** CE 块 + 建四个目录，马上写盘。"""
        mission = self._mission_dir()
        if not self.is_ce_item() or mission is None:
            return False, "当前不是经济核心页面或地图目录不存在"
        if not self._ce_guard():
            return False, "有未保存修改，请先保存"
        new, note, created = O.insert_empty_ce(self.editor.toPlainText())
        if created:
            self.editor.setPlainText(new)
        made = O.ensure_ce_dirs(mission)
        ok, msg = self.save_document()
        if not ok:
            return False, msg
        self._refresh_view()
        detail = (f"{note}；新建目录 {len(made)} 个"
                  + (f"（{'、'.join(made)}）" if made else "（已存在）"))
        self.notice.emit("ok", f"经济核心 · 新建CE：{detail}")
        return True, detail

    def clear_ce(self) -> tuple[bool, str]:
        """★ 删除操作：二次确认后立即清理，文件移到可还原备份，马上写盘。"""
        mission = self._mission_dir()
        if not self.is_ce_item() or mission is None:
            return False, "当前不是经济核心页面"
        if not self._ce_guard():
            return False, "有未保存修改，请先保存"
        try:
            from . import snapshots as _snaps
            if not _snaps.request_write_permission("一键清除经济核心"):
                return False, "已取消"
        except Exception:  # noqa: BLE001
            pass
        plan = O.plan_clear(mission, self.editor.toPlainText())
        box = QMessageBox(self)
        box.setWindowTitle("确认清除经济核心")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("⚠ 此操作会清除 CE 引入的全部文件与登记，是否继续？")
        box.setInformativeText(plan.report)
        b_yes = box.addButton("确认清除", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not b_yes:
            return False, "已取消"
        done, problems = O.apply_ops(plan.ops)      # 立即执行，不进 pending
        self.editor.setPlainText(plan.text)
        ok, msg = self.save_document()
        self._refresh_view()
        text = f"已清除 {plan.count} 个文件、执行 {done} 个操作；备份可还原。"
        if problems:
            text += " 部分失败：" + "；".join(problems[:3])
        self.notice.emit("ok", f"经济核心 · 一键清除：{text}")
        return ok, text if ok else msg

    def scan_map(self) -> tuple[bool, str]:
        """扫描地图目录并归类；改动等「保存」生效。"""
        mission = self._mission_dir()
        if not self.is_ce_item() or mission is None:
            return False, "当前不是经济核心页面"
        if not self._ce_guard():
            return False, "有未保存修改，请先保存"
        plan = O.plan_scan_map(mission, self.editor.toPlainText())
        self._apply_plan(plan, "扫描地图")
        return True, plan.report.splitlines()[0] if plan.report else ""

    def scan_mods(self) -> tuple[bool, str]:
        """扫描 A_Mods 所有子目录并归类；改动等「保存」生效。"""
        mission = self._mission_dir()
        if not self.is_ce_item() or mission is None:
            return False, "当前不是经济核心页面"
        if not self._ce_guard():
            return False, "有未保存修改，请先保存"
        plan = O.plan_scan_mods(mission, self._ce_mods_root(),
                                self.editor.toPlainText())
        self._apply_plan(plan, "扫描模组")
        return True, plan.report.splitlines()[0] if plan.report else ""

    def install_ce_files(self) -> tuple[bool, str]:
        """一个按钮 → 菜单里选「单个文件」或「文件夹」，之后都按内容扫描安装。"""
        if not self.is_ce_item() or self._mission_dir() is None:
            return False, "当前不是经济核心页面"
        if not self._ce_guard():
            return False, "有未保存修改，请先保存"
        menu = QMenu(self)
        act_file = menu.addAction("选择单个文件…")
        act_dir = menu.addAction("选择文件夹…")
        btn = self.ce_toolbar.btn_install
        act = menu.exec(btn.mapToGlobal(QPoint(0, btn.height())))
        # 按动作文字判断，不依赖 Qt 返回的 QAction 包装对象与 addAction() 是否同一实例
        label = act.text() if act is not None else ""
        if label == act_file.text():
            paths = _pick_files(self.window(), "选择要安装的经济文件", "", "*.xml") or []
        elif label == act_dir.text():
            d = pick_dir(self.window(), "选择要安装的文件夹")
            paths = [d] if d else []
        else:
            return False, "已取消"
        return self.install_paths(paths)

    def install_paths(self, paths: list[Path | str]) -> tuple[bool, str]:
        """安装文件 / 文件夹的实际规划入口（自检脚本可直接调，不弹选择器）。"""
        mission = self._mission_dir()
        if not self.is_ce_item() or mission is None:
            return False, "当前不是经济核心页面"
        if not paths:
            return False, "没有选中文件"
        plan = O.plan_install(mission, paths, self.editor.toPlainText())
        self._apply_plan(plan, "安装文件")
        return True, plan.report.splitlines()[0] if plan.report else ""

    def _ce_open_dir(self) -> None:
        p = self._mission_dir()
        if p is not None:
            open_in_explorer(p)

    # -- 旧可视化页的兼容接口（不再作为 CE 栏位使用） ----------------------
    def _sync_ce_page(self) -> None:
        _path, folder, _creatable = self._target()
        self.ce_page.set_context(folder, self._doc_path, self.editor.toPlainText())

    def _on_ce_state(self, _ready: bool, _label: str) -> None:
        """旧页状态信号：新工具行的置灰只由 ce_ops.ce_ready() 决定。"""

    def _ce_ready(self) -> bool:
        return self.is_ce_item() and self._mission_dir() is not None

    def _on_ce_text(self, text: str) -> None:
        if text == self.editor.toPlainText():
            return
        self._loading = False
        self.editor.setPlainText(text)

    # -- types 编辑（地图页第二项） ------------------------------------
    def _sync_types_page(self) -> None:
        if self._doc_path is None:
            return
        self.types_page.set_context(self._doc_path, self.editor.toPlainText())

    def _on_types_text(self, text: str) -> None:
        """表格里改了一个值 → 同步回编辑器文本。"""
        if text == self.editor.toPlainText():
            return
        self.editor.setPlainText(text)

    # -- spawnabletypes 编辑（同一个「types 编辑」入口按根标签分流） -----
    def _sync_spawn_page(self) -> None:
        if self._doc_path is None:
            return
        text = self.editor.toPlainText()
        self.spawn_page.set_context(self._doc_path, text, sniff_unit(text))

    # -- cfggameplay 编辑（地图页第五项） -------------------------------
    def _sync_gameplay_page(self) -> None:
        if self._doc_path is None:
            return
        self.gameplay_page.set_context(self._doc_path, self.editor.toPlainText())

    # -- globals 编辑（地图页 · db/globals.xml） --------------------------
    def _sync_globals_page(self) -> None:
        if self._doc_path is None:
            return
        self.globals_page.set_context(self._doc_path, self.editor.toPlainText())

    # -- 自定义装备设置（cfggameplay 的第三个栏位） ----------------------
    def _sync_equip_page(self) -> None:
        mission = self._mission_dir()
        self.equip_page.set_mission(mission, self._sources.get("cfg", ""))
        self.equip_page.set_context(mission, self.editor.toPlainText(), self._equip_name)

    def equip_file(self) -> Path | None:
        mission = self._mission_dir()
        return EQ.equip_file(mission, self._equip_name) if mission else None

    def _sync_equip_bar(self) -> None:
        """cfggameplay 工具行：显示 SpawnGear 目录 + 预设数量/登记情况。"""
        mission = self._mission_dir()
        if mission is None:
            self.equip_dir_label.setText("尚未读取到地图目录")
            self.equip_dir_label.setToolTip("")
            self.equip_hint.setText("")
            self.btn_create_equip.setEnabled(False)
            return
        info = EQ.status(mission)
        self.equip_dir_label.setText(
            f"{EQ.EQUIP_DIR}：{_short_path(info['dir'], 58)}")
        self.equip_dir_label.setToolTip(info["dir"])
        self.btn_create_equip.setEnabled(True)
        if not info["dir_exists"]:
            self.equip_hint.setText("目录未创建")
            self.equip_hint.setStyleSheet(f"color:{T.WARN};")
        elif not info["files"]:
            self.equip_hint.setText("目录里还没有预设")
            self.equip_hint.setStyleSheet(f"color:{T.WARN};")
        elif info["unregistered"]:
            self.equip_hint.setText(f"{len(info['files'])} 个预设 · "
                                    f"{len(info['unregistered'])} 个未登记")
            self.equip_hint.setStyleSheet(f"color:{T.WARN};")
        else:
            self.equip_hint.setText(f"{len(info['files'])} 个预设 · 已全部登记")
            self.equip_hint.setStyleSheet(f"color:{T.MUTED};")

    def _on_equip_file_chosen(self, name: str) -> None:
        """左栏换了一份预设文件：有未保存改动先问，确认后载入新文件。"""
        if self._needs_save() and not self._confirm_leave():
            self._sync_equip_page()          # 取消 → 列表选中退回去
            return
        self._equip_name = name
        self._load_document()

    def _on_equip_new(self, name: str) -> None:
        """左栏「＋ 新建」：立刻生成模板文件并登记，然后直接编辑它。"""
        ok, msg = self.create_preset(name)
        if not ok:
            self.notice.emit("warn", "自定义装备设置：" + msg)
            self._sync_equip_page()
            return
        self.notice.emit("ok", "自定义装备设置 · " + msg)

    def create_preset(self, name: str) -> tuple[bool, str]:
        """新建一份命名预设：写模板 + 登记到 cfggameplay.json（先确认）。"""
        mission = self._mission_dir()
        if mission is None:
            return False, "还没有地图目录，先在设置里指定开服脚本目录"
        if not self.is_gameplay_item():
            return False, "当前不是 cfggameplay 编辑页面"
        clean = EQ.clean_name(name)
        if not clean:
            return False, "文件名不合法（不能为空，也不能含 / \\ : * ? \" < > |）"
        folder = EQ.equip_dir(mission)
        target = folder / clean
        if target.exists():
            return False, f"{clean} 已经存在"
        if self._needs_save() and not self._confirm_leave():
            return False, "有未保存修改，已取消"
        try:
            from . import snapshots as _snaps
            if not _snaps.request_write_permission(f"新建装备预设 {clean}"):
                return False, "已取消"
        except Exception:  # noqa: BLE001
            pass

        gp = EQ.gameplay_file(mission)
        box = QMessageBox(self)
        box.setWindowTitle("新建装备预设")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"要新建 {clean} 吗？")
        box.setInformativeText(
            f"1. 写在：{target}\n"
            f"2. 并把 {EQ.EQUIP_DIR}/{clean} 登记到 {gp.name} 的 "
            f"PlayerData.spawnGearPresetFiles\n"
            f"　（{gp.name} 会先备份成 {gp.name}.bak）"
        )
        b_yes = box.addButton("新建", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_yes)
        box.exec()
        if box.clickedButton() is not b_yes:
            return False, "已取消"

        ok, msg, path = EQ.create_preset(mission, clean)
        if not ok:
            return False, msg
        self._equip_name = clean
        if self._mode != MODE_GEAR:
            self._mode = MODE_GEAR
            self.modes.blockSignals(True)
            self.modes.set_current(MODE_GEAR)
            self.modes.blockSignals(False)
        self._load_document()        # 新文件刚写盘：读进编辑器
        return True, msg

    def _on_equip_create_asked(self) -> None:
        ok, msg = self.create_equip()
        if not ok:
            self.notice.emit("warn", "自定义初始装备：" + msg)

    def create_equip(self) -> tuple[bool, str]:
        """一键创建：SpawnGear 目录 + AllCharacter.json 模板 + 登记到 cfggameplay.json。

        ★ 会改真实配置 → 先确认；写前 cfggameplay.json 自动留 ``.bak``。
        幂等：已经建过/登记过就只补缺的那一步，不会重复写列表。
        入口在 cfggameplay 工具行（文档 / 可视化 / 装备设置三个栏位都看得到）。
        """
        mission = self._mission_dir()
        if mission is None:
            return False, "还没有地图目录，先在设置里指定开服脚本目录"
        if not self.is_gameplay_item():
            return False, "当前不是 cfggameplay 编辑页面"
        if self._needs_save() and not self._confirm_leave():
            return False, "有未保存修改，已取消"
        try:
            from . import snapshots as _snaps
            if not _snaps.request_write_permission("创建自定义初始装备"):
                return False, "已取消"
        except Exception:  # noqa: BLE001
            pass

        folder = EQ.equip_dir(mission)
        target = folder / EQ.EQUIP_FILE
        gp = EQ.gameplay_file(mission)
        box = QMessageBox(self)
        box.setWindowTitle("创建自定义初始装备")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("会在下面三处写入，是否继续？")
        box.setInformativeText(
            f"1. 建目录：{folder}\n"
            f"2. 写模板：{target}（已存在则不覆盖）\n"
            f"3. 在 {gp.name} 的 PlayerData.spawnGearPresetFiles 里登记 "
            f"{EQ.EQUIP_DIR}/*.json\n"
            f"　 {gp.name} 原文件会先备份成 {gp.name}.bak"
        )
        b_yes = box.addButton("创建", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_yes)
        box.exec()
        if box.clickedButton() is not b_yes:
            return False, "已取消"

        ok, report, _rels = EQ.create(mission)
        if not ok:
            return False, report
        self._equip_name = EQ.EQUIP_FILE       # 创建后直接打开刚生成的那份模板
        self.notice.emit("ok", "自定义初始装备 · " + report)
        # 文件可能刚生成 / cfggameplay.json 刚被登记：两个栏位都要重读
        self._load_document()
        return True, report

    def insert_ce_template(self) -> tuple[bool, str]:
        """兼容接口：在文档里插入四个**空** CE 块（只改文本，不写盘）。

        正式入口是 ``new_ce()``——它会立刻写盘并建目录。
        """
        if not self.is_ce_item():
            return False, "当前不是经济核心页面"
        new, note, _created = O.insert_empty_ce(self.editor.toPlainText())
        if new != self.editor.toPlainText():
            self.editor.setPlainText(new)
            self._on_text_changed()
        return True, note

    def ce_ready(self) -> bool:
        """经济核心页是否可编辑（目录存在即可，缺文件时保存会新建）。"""
        return self.is_ce_item() and self._doc_path is not None

    def _open_detail_dir(self) -> None:
        if self.is_vpp_item():
            root = self._vpp_root()
            if root is not None and root.is_dir():
                open_in_explorer(root)
            return
        if self.is_equip_item():
            mission = self._mission_dir()
            if mission is not None:
                folder = EQ.equip_dir(mission)
                open_in_explorer(folder if folder.is_dir() else mission)
            return
        if self._doc_path is not None:
            open_in_explorer(self._doc_path.parent)
            return
        raw = self._sources.get(self.current_key(), "")
        if raw and Path(raw).exists():
            open_in_explorer(raw if Path(raw).is_dir() else Path(raw).parent)

    # -- VPP 管理（模组页） --------------------------------------------
    def _on_vpp_dirty(self, _dirty: bool = False) -> None:
        """VPP 面板改动 → 立刻刷新「保存」按钮与状态文字。"""
        if self.is_vpp_item():
            self._update_doc_state()

    def pick_vpp_dir(self) -> None:
        """手动指定 VPPAdminTools 目录（VPP 不在默认 profiles 位置时用）。"""
        start = str(self._vpp_root() or "")
        d = pick_dir(self.window(), "选择 VPPAdminTools 目录", start)
        if not d:
            return
        root = Path(d)
        if root.name.lower() == "profiles":
            root = root / "VPPAdminTools"
        if not (root / "Permissions").is_dir():
            self.notice.emit("warn", f"VPP 管理：{root} 里没有 Permissions 目录，请选 VPPAdminTools 本身")
        self.vppDirChanged.emit(str(root))

    def _update_source(self) -> None:
        key = self.current_key()
        # 模组页读的是 VPPAdminTools 目录（原来的「模组存档目录」功能行已删除）
        path = self._sources.get("vpp" if key == "mod" else key, "")
        name = SOURCE_NAMES.get(key, "读取目录")
        if path:
            self.source_val.setText(f"{name}：{_short_path(path)}")
            self.source_val.setToolTip(path)
        else:
            self.source_val.setText(f"{name}：未读取到（请先设置开服脚本目录）")
            self.source_val.setToolTip("")
