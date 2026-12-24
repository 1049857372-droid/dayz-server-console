"""经济核心（cfgeconomycore.xml）与 CE 经济文件的解析、校验、修复与安装。

背景
----
DayZ 从 1.08 起允许把自定义经济文件放到任务目录下的独立子目录，再在任务根
目录的 ``cfgeconomycore.xml`` 里登记：

    <ce folder="MOD_types">
        <file name="types_mod.xml" type="types" />
        <file name="cfgspawnabletypes_mod.xml" type="spawnabletypes" />
    </ce>

``folder`` 是任务目录下的**一层**子目录名 —— 引擎不接受 ``MOD_types/expansion_ce``
这类多级写法（本机 9 个任务、24 处登记全是单层），``type`` 告诉引擎按哪种
格式解释该文件。登记的条目是**追加/覆盖**语义：同名 classname 以后面加载的
为准，未提到的 vanilla 条目依然生效，所以不必担心「只登记一部分就把原版冲掉」。

目录按类型分开：``MOD_types`` / ``MOD_spawnabletypes`` / ``MOD_randompresets`` /
``MOD_events``，其余类型归 ``MOD_other``（其他，需手动配置）。``events`` 单独
一个目录是照 Expansion 的官方示例来的（它的 ``expansion_ce`` 里就登记了
``expansion_events.xml`` 且 ``type="events"``）——模组事件必须登记才会加载。
导入时按文件内容（根标签）自动归类，历史遗留的一堆 CE 目录（含 ``MOD_ce``）
可以用「一键整理」归档并清掉。「一键清除」则把 CE 目录里的经济文件全部移到
``_ce_removed/ce-<时间戳>/`` 下（不硬删）并移除模组的 ``<ce>`` 登记（原版
``db`` 等登记保留），回到没装过模组经济核心的状态。

设计原则
--------
1. **只改该改的地方**：``<classes>``、``<defaults>``、注释、缩进、行序一律原样
   保留，只在 ``<ce>`` 块上做定点增删，不会把用户手写的核心文件重排成机器格式。
2. **导入前先校验**：缺 XML 声明、缺根闭合标签、根标签与 type 对不上都会被拦下；
   能安全补的自动补，补不了的报到具体行让用户手动改。
3. 本模块不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator
from xml.etree import ElementTree as ET

# 存放导入文件的子目录（相对任务根目录）。
# 按类型分成四个规范目录：编辑功能按类找文件、按类修复，混在一起时
# 「types 编辑」展开会冒出一堆 spawnabletypes，后面每加一个功能都要再筛一遍。
KIND_FOLDERS: dict[str, str] = {
    "types": "MOD_types",
    "spawnabletypes": "MOD_spawnabletypes",
    "randompresets": "MOD_randompresets",
    "events": "MOD_events",
}
"""type → 规范目录。这四类会按类型自动归档并登记进 cfgeconomycore.xml。

``events`` 单独立一个 ``MOD_events``：Expansion 的做法就是把
``<file name="expansion_events.xml" type="events" />`` 登记在 ``<ce>`` 里，
引擎按事件名追加/覆盖，所以模组事件（自定义载具刷新、动态事件）只有登记后
才会生效。早期把它归到 ``MOD_other`` 不登记，等于「导入了但不生效」。

表里没有的类型（eventspawns / globals / economy …）仍归「其他」目录。
"""

EVENTS_FOLDER = KIND_FOLDERS["events"]
"""模组事件目录名。"""

OTHER_FOLDER = "MOD_other"
"""「其他」目录：整理时把不属于四类主力类型的 xml 都丢进来。

这些文件（事件刷新点、全局变量、经济参数……）格式五花八门，还经常是残缺片段，
自动登记反而会让引擎报错，所以只归档、**不做 CE 引入**，由用户手动配置。
"""

OTHER_LABEL = "其他（手动配置）"

EXP_CE_FOLDER = "expansion_ce"
"""Expansion 官方地图模板的独立 CE 目录（由「EXP 安装」页管理）。

它里面的 types / spawnabletypes / events 保持独立：整理 / 扫描 / 一键清除 CE
都不会碰它（既不搬进 MOD_* 统一目录，也不移除它的 <ce> 登记）。
"""

CE_TRASH_DIR = "_ce_removed"
"""一键清除时文件的落点（相对任务目录）。不硬删，用户随时能捞回来。"""

# 「一键整理」时按这个顺序排，读起来稳定
FOLDER_ORDER: tuple[str, ...] = (
    *KIND_FOLDERS.values(),
    OTHER_FOLDER,
)


def _is_payload(path: Path) -> bool:
    """这个文件算不算 CE 引入的经济文件（``.xml`` 以及导入时留下的 ``.xml.bak``）。"""
    low = path.name.lower()
    return low.endswith(".xml") or low.endswith(".xml.bak")


def existing_folder(mission: Path | None, name: str) -> str:
    """磁盘上同类目录真实的写法（大小写）。

    引擎按 Windows 路径匹配，``MOD_types`` 与 ``MOD_TYPES`` 是同一个目录；任务里
    已经有 ``MOD_TYPES`` 就沿用它的写法，避免又建一个大小写不同的目录、把同一批
    文件登记两遍。
    """
    if mission is not None:
        try:
            for child in mission.iterdir():
                if child.is_dir() and child.name.lower() == name.lower():
                    return child.name
        except OSError:
            pass
    return name


def folder_for_kind(kind: str) -> str:
    """这类文件该放哪个目录（只按规则算名字，不看磁盘）。"""
    return KIND_FOLDERS.get(kind, OTHER_FOLDER)


def target_folder(mission: Path | None, kind: str) -> str:
    """这类文件实际该放的目录名（沿用磁盘上已有的大小写）。"""
    return existing_folder(mission, folder_for_kind(kind))


# ---------------------------------------------------------------- 类型表
@dataclass(frozen=True)
class CeType:
    """一种 CE 文件类型：type 属性值 → 根标签。"""

    name: str        # <file type="..."> 的取值
    root: str        # XML 根标签
    label: str       # 中文名
    vanilla: str     # 对应的原版文件
    official: bool = True
    note: str = ""


CE_TYPES: dict[str, CeType] = {
    t.name: t
    for t in (
        CeType("types", "types", "物品刷新", "db/types.xml",
               note="控制物品的数量、刷新与重生，最常用的一种"),
        CeType("spawnabletypes", "spawnabletypes", "刷新配件", "cfgspawnabletypes.xml",
               note="控制物品出生时自带的配件与货物"),
        CeType("randompresets", "randompresets", "随机预设", "cfgrandompresets.xml",
               note="货物与配件的随机池；社区常用，官方文档未列出"),
        CeType("events", "events", "动态事件", "db/events.xml",
               note="直升机坠机、邪教营地等动态事件"),
        CeType("eventspawns", "eventposdef", "事件刷新点", "cfgeventspawns.xml",
               note="事件在地图上的刷新坐标；社区常用"),
        CeType("eventgroups", "eventgroupdef", "事件组", "cfgeventgroups.xml",
               note="事件点的分组定义；社区常用"),
        CeType("globals", "variables", "全局变量", "db/globals.xml",
               note="动物上限、刷新距离等全局参数"),
        CeType("economy", "economy", "经济参数", "db/economy.xml",
               note="动态/静态/玩家的初始化与存档开关"),
        CeType("messages", "messages", "提示消息", "db/messages.xml",
               note="进服提示等，只追加不覆盖"),
    )
}

ROOT_TO_TYPE: dict[str, str] = {t.root: t.name for t in CE_TYPES.values()}

# 文件名 → 类型（内容识别失败时的兜底）
_NAME_HINTS: tuple[tuple[str, str], ...] = (
    ("spawnabletypes", "spawnabletypes"),
    ("randompresets", "randompresets"),
    ("eventspawns", "eventspawns"),
    ("eventgroups", "eventgroups"),
    ("events", "events"),
    ("globals", "globals"),
    ("economy", "economy"),
    ("messages", "messages"),
    ("types", "types"),
)

CE_TEMPLATE = (
    '\t<ce folder="MOD_types">\n'
    '\t\t<file name="类型文件名" type="types" />\n'
    "\t</ce>\n"
    '\t<ce folder="MOD_spawnabletypes">\n'
    '\t\t<file name="配件文件名" type="spawnabletypes" />\n'
    "\t</ce>\n"
    '\t<ce folder="MOD_randompresets">\n'
    '\t\t<file name="随机预设" type="randompresets" />\n'
    "\t</ce>\n"
    '\t<ce folder="MOD_events">\n'
    '\t\t<file name="事件文件名" type="events" />\n'
    "\t</ce>"
)

CE_SUFFIX = (".xml",)

# 原版 cfgeconomycore.xml 的骨架（rootclass 与 defaults 取自官方主题文件），
# 只在目标文件缺失 / 内容为空、又需要插模板时用它兜底。
CE_BASE = """<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
<economycore>
\t<classes>
\t\t<rootclass name="DefaultWeapon" /> <!-- weapons -->
\t\t<rootclass name="DefaultMagazine" /> <!-- magazines -->
\t\t<rootclass name="Inventory_Base" /> <!-- inventory items -->
\t\t<rootclass name="HouseNoDestruct" reportMemoryLOD="no" /> <!-- houses, wrecks -->
\t\t<rootclass name="SurvivorBase" act="character" reportMemoryLOD="no" /> <!-- player characters -->
\t\t<rootclass name="DZ_LightAI" act="character" reportMemoryLOD="no" /> <!-- infected, animals -->
\t\t<rootclass name="CarScript" act="car" reportMemoryLOD="no" /> <!-- cars -->
\t\t<rootclass name="BoatScript" act="car" reportMemoryLOD="no" /> <!-- boats -->
\t\t<rootclass name="MotorbikeScript" act="car" reportMemoryLOD="no" /> <!-- motorbike -->
\t\t<rootclass name="HouseDestructible" reportMemoryLOD="no" /> <!-- houses, wrecks -->
\t</classes>
\t<defaults>
\t\t<default name="dyn_radius" value="30" />
\t\t<default name="dyn_smin" value="0" />
\t\t<default name="dyn_smax" value="0" />
\t\t<default name="dyn_dmin" value="1" />
\t\t<default name="dyn_dmax" value="5" />
\t\t<default name="log_ce_loop" value="false"/>
\t\t<default name="log_ce_lootspawn" value="false"/>
\t\t<default name="log_ce_lootcleanup" value="false"/>
\t\t<default name="log_ce_lootrespawn" value="false"/>
\t\t<default name="log_ce_statistics" value="false"/>
\t\t<default name="log_hivewarning" value="true"/>
\t\t<default name="log_missionfilewarning" value="true"/>
\t\t<default name="save_events_startup" value="true"/>
\t\t<default name="save_types_startup" value="true"/>
\t</defaults>
</economycore>
"""


def kind_label(kind: str) -> str:
    t = CE_TYPES.get(kind)
    return f"{t.label}（{t.name}）" if t else (kind or "未知类型")


def kind_of_root(root: str) -> str:
    return ROOT_TO_TYPE.get((root or "").strip().lower(), "")


def kind_of_name(name: str) -> str:
    low = (name or "").lower()
    for hint, kind in _NAME_HINTS:
        if hint in low:
            return kind
    return ""


# ---------------------------------------------------------------- 文本工具
def decode_bytes(raw: bytes) -> tuple[str, str]:
    """解码为文本，返回 (内容, 编码)。BOM 由调用方负责剔除。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    for enc in ("utf-8", "gbk", "cp1252"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


_TAG_RE = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<![^>]*>|<[^<>]*>", re.S)
_ATTR_RE = re.compile(r"([\w:.-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def _line_no(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _attrs(chunk: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(chunk):
        out[m.group(1).lower()] = m.group(2) if m.group(2) is not None else m.group(3)
    return out


def _is_special(tok: str) -> bool:
    return tok.startswith(("<?", "<!", "<!--"))


def _scan_tags(text: str) -> tuple[list[tuple[str, int]], list[str], bool]:
    """扫描标签配对，返回 (未闭合栈, 错误列表, 是否存在悬空的 '<')。"""
    stack: list[tuple[str, int]] = []
    errors: list[str] = []
    for m in _TAG_RE.finditer(text):
        tok = m.group(0)
        if _is_special(tok):
            continue
        body = tok[1:-1].strip()
        if not body:
            continue
        if body.startswith("/"):
            tag = body[1:].strip()
            if not stack:
                errors.append(f"第 {_line_no(text, m.start())} 行：多余的闭合标签 </{tag}>")
            elif stack[-1][0] != tag:
                errors.append(
                    f"第 {_line_no(text, m.start())} 行：</{tag}> 与未闭合的 "
                    f"<{stack[-1][0]}>（第 {_line_no(text, stack[-1][1])} 行）不匹配"
                )
                names = [s[0] for s in stack]
                if tag in names:
                    while stack and stack[-1][0] != tag:
                        stack.pop()
                    stack.pop()
            else:
                stack.pop()
        elif body.endswith("/"):
            continue
        else:
            tag = re.split(r"\s", body, 1)[0]
            if tag:
                stack.append((tag, m.start()))
    masked = _TAG_RE.sub(lambda m: " " * len(m.group(0)), text)
    dangling = "<" in masked
    return stack, errors, dangling


def _root_tag(text: str) -> str:
    for m in _TAG_RE.finditer(text):
        tok = m.group(0)
        if _is_special(tok):
            continue
        body = tok[1:-1].strip()
        if not body or body.startswith("/"):
            continue
        # <types/> 也是合法的空根元素，去掉结尾斜杠再取名字
        return re.split(r"\s", body.rstrip("/"), 1)[0]
    return ""


# ---------------------------------------------------------------- 校验结果
@dataclass
class Check:
    """单个经济文件的校验结果。"""

    name: str = ""
    kind: str = ""
    encoding: str = "utf-8"
    newline: str = "\n"
    text: str = ""                       # 规范化（必要时已修复）后的文本
    fixes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    items: int = 0                       # 顶层条目数
    bytes_in: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def status(self) -> str:
        if self.errors:
            return "bad"
        return "fixed" if self.fixes else "ok"

    def summary(self) -> str:
        if self.errors:
            return self.errors[0]
        bits = [kind_label(self.kind)]
        if self.items:
            bits.append(f"{self.items} 个条目")
        if self.fixes:
            bits.append(f"已自动修复 {len(self.fixes)} 处")
        return " · ".join(bits)


def check_bytes(raw: bytes, name: str = "", expect_kind: str = "") -> Check:
    """校验一个经济文件的字节内容；能安全补的自动补进 ``text``。"""
    c = Check(name=name, bytes_in=len(raw))
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    text, enc = decode_bytes(raw)
    c.encoding = enc
    c.newline = "\r\n" if "\r\n" in text else "\n"
    norm = text.replace("\r\n", "\n")

    if had_bom or norm.startswith("\ufeff"):
        norm = norm.lstrip("\ufeff")
        c.fixes.append("移除文件开头的 BOM")
    stripped = norm.strip()
    if not stripped:
        c.errors.append("文件是空的，没有任何 XML 内容")
        return c

    if not stripped.startswith("<?xml"):
        norm = '<?xml version="1.0" encoding="utf-8"?>\n' + stripped
        c.fixes.append("补写 XML 声明")

    stack, errors, dangling = _scan_tags(norm)
    c.errors.extend(errors)
    if dangling:
        c.errors.append("文件末尾被截断：存在一个没写完的「<」，无法自动修复")
    elif stack:
        closers = "".join(f"</{tag}>" for tag, _ in reversed(stack))
        norm = norm.rstrip() + "\n" + closers + "\n"
        c.fixes.append("补上缺少的闭合标签：" + closers)

    root = _root_tag(norm)
    if not root:
        c.errors.append("没有找到 XML 根标签")
        c.text = norm
        return c

    by_root = kind_of_root(root)
    if by_root:
        c.kind = by_root
        guess = kind_of_name(name) if name else ""
        if guess and guess != by_root:
            c.notes.append(f"文件名像 {guess}，内容实际是 {by_root}，已按内容登记")
    else:
        c.kind = kind_of_name(name) if name else ""
        if not c.kind:
            c.errors.append(
                f"无法识别的经济文件：根标签 <{root}> 不在支持列表内"
                "（" + "、".join(sorted(ROOT_TO_TYPE)) + "）"
            )
            c.text = norm
            return c
        c.errors.append(
            f"根标签是 <{root}>，但 DayZ 只认 {kind_label(c.kind)} 的根标签 <"
            f"{CE_TYPES[c.kind].root}>，引擎会当成坏文件跳过"
        )
        c.text = norm
        return c

    if expect_kind and expect_kind != c.kind:
        c.notes.append(f"按内容识别为 {kind_label(c.kind)}，与指定的 {expect_kind} 不同")

    try:
        el = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", norm))
        c.items = len(el)
    except ET.ParseError as exc:
        c.errors.append(f"XML 解析失败：{exc}")

    c.text = norm
    return c


def check_file(path: Path | str, expect_kind: str = "") -> Check:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        return Check(name=p.name, errors=[f"读取失败：{exc}"])
    c = check_bytes(raw, p.name, expect_kind)
    if c.bytes_in > 64 * 1024 * 1024:
        c.errors.append("文件过大（超过 64 MB）")
    return c


# ---------------------------------------------------------------- CE 文档
@dataclass
class CeFile:
    name: str
    type: str = ""
    comment: str = ""      # 紧贴在这条 <file> 上方的单行注释（原样保留 / 可更新）


@dataclass
class CeBlock:
    folder: str
    files: list[CeFile] = field(default_factory=list)
    start: int = -1
    end: int = -1
    raw: str = ""
    indent: str = "\t"
    unit: str = "\t"
    dirty: bool = False
    removed: bool = False
    new: bool = False


_BLOCK_RE = re.compile(r"<ce\b(?P<head>[^>]*)>(?P<body>.*?)</ce\s*>", re.S)
_FILE_RE = re.compile(r"<file\b[^>]*?/?>", re.S)


def _ce_indent(text: str, pos: int) -> str:
    line_start = text.rfind("\n", 0, pos) + 1
    head = text[line_start:pos]
    return head if head.strip() == "" else ""


def _inner_unit(body: str, indent: str = "") -> str:
    """推断块内 ``<file>`` 相对 ``<ce>`` 的缩进单位。"""
    for line in body.split("\n"):
        if "<file" in line:
            lead = line[: len(line) - len(line.lstrip())]
            if indent and lead.startswith(indent) and len(lead) > len(indent):
                return lead[len(indent) :]
            if lead:
                return lead
    return "\t"


class CeDoc:
    """``cfgeconomycore.xml`` 的可编辑视图。

    只记录 ``<ce>`` 块的位置与内容；渲染时把改动过的块重写，其余字符原样复制。
    """

    def __init__(self, text: str = "") -> None:
        self.text = text
        self.blocks: list[CeBlock] = []
        self._removed_spans: list[tuple[int, int]] = []
        self._parse()

    # -- 解析 ---------------------------------------------------------
    def _parse(self) -> None:
        self.blocks.clear()
        self._removed_spans.clear()
        for m in _BLOCK_RE.finditer(self.text):
            body = m.group("body")
            folder = _attrs(m.group("head")).get("folder", "")
            indent = _ce_indent(self.text, m.start())
            blk = CeBlock(
                folder=folder,
                start=m.start(),
                end=m.end(),
                raw=m.group(0),
                indent=indent,
                unit=_inner_unit(body, indent),
            )
            last_comment = ""
            for line in body.split("\n"):
                s = line.strip()
                if not s:
                    continue
                if s.startswith("<!--") and s.endswith("-->"):
                    last_comment = s
                    continue
                fm = _FILE_RE.search(line)
                if fm:
                    a = _attrs(fm.group(0))
                    blk.files.append(CeFile(name=a.get("name", ""), type=a.get("type", ""),
                                            comment=last_comment))
                    last_comment = ""
            self.blocks.append(blk)

    # -- 查询 ---------------------------------------------------------
    @property
    def changed(self) -> bool:
        return any(b.dirty or b.removed or b.new for b in self.blocks)

    def block(self, folder: str) -> CeBlock | None:
        for b in self.blocks:
            if b.folder == folder and not b.removed:
                return b
        return None

    def folders(self) -> list[str]:
        return [b.folder for b in self.blocks if not b.removed]

    def file_total(self) -> int:
        return sum(len(b.files) for b in self.blocks if not b.removed)

    def all_files(self) -> list[tuple[str, CeFile]]:
        out: list[tuple[str, CeFile]] = []
        for b in self.blocks:
            if b.removed:
                continue
            for f in b.files:
                out.append((b.folder, f))
        return out

    # -- 编辑 ---------------------------------------------------------
    def ensure_block(self, folder: str) -> tuple[CeBlock, bool]:
        blk = self.block(folder)
        if blk is not None:
            return blk, False
        blk = CeBlock(folder=folder, new=True, dirty=True, indent="\t", unit="\t")
        self.blocks.append(blk)
        return blk, True

    def add_file(self, folder: str, name: str, kind: str, comment: str = "") -> tuple[bool, str]:
        if not name:
            return False, "文件名为空"
        blk, created = self.ensure_block(folder)
        for f in blk.files:
            if f.name == name:
                if f.type == kind:
                    if comment and f.comment != comment:
                        f.comment = comment
                        blk.dirty = True
                        return True, f"更新 {folder}/{name} 的登记注释"
                    return False, f"{folder}/{name} 已经在登记里"
                f.type = kind
                if comment and f.comment != comment:
                    f.comment = comment
                blk.dirty = True
                return True, f"已把 {folder}/{name} 的类型改为 {kind}"
        blk.files.append(CeFile(name=name, type=kind, comment=comment))
        blk.dirty = True
        verb = "新建 CE 块并登记" if created else "登记"
        return True, f"已{verb} {folder}/{name}"

    def set_file_comment(self, folder: str, name: str, comment: str) -> bool:
        """更新某条已登记文件的注释；返回是否有变化（改动只写回该 <ce> 块）。"""
        blk = self.block(folder)
        if blk is None:
            return False
        for f in blk.files:
            if f.name == name:
                if f.comment != (comment or ""):
                    f.comment = comment or ""
                    blk.dirty = True
                    return True
                return False
        return False

    def remove_file(self, folder: str, name: str) -> tuple[bool, str]:
        blk = self.block(folder)
        if blk is None:
            return False, "没有这个 CE 块"
        for i, f in enumerate(blk.files):
            if f.name == name:
                blk.files.pop(i)
                blk.dirty = True
                if not blk.files:
                    # 空块没有意义，整块一起去掉
                    blk.removed = True
                    return True, f"已移除 {folder} 里最后一个文件，该 CE 块也一并去掉"
                return True, f"已从 {folder} 移除 {name}（文件仍在磁盘上）"
        return False, "没有这个文件条目"

    def add_block(self, folder: str) -> tuple[bool, str]:
        folder = (folder or "").strip().strip("/\\")
        if not folder:
            return False, "文件夹名不能为空"
        if self.block(folder) is not None:
            return False, f"{folder} 已经存在"
        self.blocks.append(CeBlock(folder=folder, new=True, dirty=True))
        return True, f"已添加 CE 块 {folder}"

    def remove_block(self, folder: str) -> tuple[bool, str]:
        blk = self.block(folder)
        if blk is None:
            return False, "没有这个 CE 块"
        blk.removed = True
        return True, f"已移除 CE 块 {folder}（文件夹与文件都没有删除）"

    def removable_folders(self) -> list[str]:
        """清空 CE 时应移除的 <ce> 块目录：模组目录，不含原版 db/env 等登记。"""
        return [b.folder for b in self.blocks
                if not b.removed and not is_vanilla_ce_folder(b.folder)]

    def remove_module_blocks(self) -> tuple[int, list[str]]:
        """只移除模组 CE 的 <ce> 块，原版目录（db / env 等）的登记保留。

        返回 (移除块数, 被移除的目录名列表)。
        """
        gone: list[str] = []
        for folder in self.removable_folders():
            self.remove_block(folder)
            gone.append(folder)
        return len(gone), gone

    # -- 渲染 ---------------------------------------------------------
    def render_block(self, b: CeBlock) -> str:
        lines = [f'{b.indent}<ce folder="{b.folder}">']
        for f in b.files:
            if f.comment:
                lines.append(f"{b.indent}{b.unit}{f.comment}")
            lines.append(f'{b.indent}{b.unit}<file name="{f.name}" type="{f.type}" />')
        lines.append(f"{b.indent}</ce>")
        return "\n".join(lines)

    def render(self) -> str:
        text = self.text
        out: list[str] = []
        pos = 0
        ordered = sorted((b for b in self.blocks if not b.new), key=lambda b: b.start)
        for b in ordered:
            chunk = text[pos : b.start]
            if b.removed:
                # 整行删除：连带去掉行首缩进与行尾换行，避免留下空行或塌缩的缩进
                if b.indent and chunk.endswith(b.indent):
                    chunk = chunk[: -len(b.indent)]
                out.append(chunk)
                pos = b.end
                if b.indent and pos < len(text) and text[pos] == "\n":
                    pos += 1
                continue
            if b.dirty and b.indent and chunk.endswith(b.indent):
                # 重写整块时，行首缩进由 render_block 负责，避免缩进翻倍
                chunk = chunk[: -len(b.indent)]
            out.append(chunk)
            pos = b.end
            out.append(b.raw if not b.dirty else self.render_block(b))
        out.append(text[pos:])
        merged = "".join(out)

        fresh = [b for b in self.blocks if b.new and not b.removed]
        if fresh:
            chunk = "\n".join(self.render_block(b) for b in fresh)
            anchor = merged.rfind("</economycore>")
            if anchor >= 0:
                # 插在根闭合标签之前，保持它独占最后一行
                line_start = merged.rfind("\n", 0, anchor) + 1
                merged = merged[:line_start] + chunk + "\n" + merged[line_start:]
            else:
                merged = merged.rstrip("\n") + "\n" + chunk + "\n"
        return merged


def insert_template(text: str) -> tuple[str, str]:
    """在 ``</economycore>`` 前插入一段 CE 模板，返回 (新文本, 说明)。

    目标文件缺失或内容为空时，用原版骨架兜底，保证结果是结构完整的 XML。
    """
    if "<economycore" not in text:
        head, _, _tail = CE_BASE.rstrip("\n").rpartition("</economycore>")
        merged = head + CE_TEMPLATE + "\n</economycore>\n"
        note = "文件里没有 <economycore>，已按原版生成基础骨架并插入 CE 模板"
        return merged, note
    anchor = text.rfind("</economycore>")
    line_start = text.rfind("\n", 0, anchor) + 1
    return text[:line_start] + CE_TEMPLATE + "\n" + text[line_start:], "已在根标签前插入 CE 模板"


def missing_files(doc: CeDoc, mission: Path | None) -> list[tuple[str, CeFile]]:
    """登记了但磁盘上找不到的文件。"""
    if mission is None:
        return []
    out: list[tuple[str, CeFile]] = []
    for folder, f in doc.all_files():
        if not (mission / folder / f.name).is_file():
            out.append((folder, f))
    return out


# ---------------------------------------------------------------- 事件（events）
@dataclass(frozen=True)
class EventEntry:
    """``events`` 文件里的一个 ``<event>``。"""

    name: str
    position: str = ""      # fixed | player | 空
    nominal: int = 0
    active: bool = True


_EVENT_TAG = re.compile(r"<event\b([^>]*)>", re.I)
_EVENT_END = re.compile(r"</event>", re.I)
_POS_TAG = re.compile(r"<pos\b", re.I)
_EVENT_NAME = re.compile(r'name="([^"]+)"', re.I)


def _iter_event_blocks(text: str) -> Iterator[tuple[str, str]]:
    """逐个 ``<event>`` 产出 (事件名, 块内文本)。

    必须自己扫标签而不是一条 ``<event[^>]*>(.*?)</event>`` 正则：事件刷新点文件里
    大量使用自闭合写法（``<event name="Loot" />``），正则会把它们并进上一个块，
    导致刷新点算到别人头上、事件名凭空消失（实测 35 个事件只剩 19 个）。
    """
    for m in _EVENT_TAG.finditer(text or ""):
        attrs = m.group(1)
        nm = _EVENT_NAME.search(attrs)
        if not nm:
            continue
        if attrs.rstrip().endswith("/"):        # 自闭合：没有块内容
            yield nm.group(1), ""
            continue
        rest = text[m.end():]
        end = _EVENT_END.search(rest)
        yield nm.group(1), (rest[: end.start()] if end else rest)


def parse_events(text: str) -> list[EventEntry]:
    """把一个 ``events`` 文件的文本解析成事件清单（只取校验要用的字段）。"""
    out: list[EventEntry] = []
    for name, body in _iter_event_blocks(text):
        m = re.search(r"<position>\s*([^<]*?)\s*</position>", body, re.I)
        position = (m.group(1) if m else "").lower()
        m = re.search(r"<nominal>\s*(\d+)\s*</nominal>", body, re.I)
        nominal = int(m.group(1)) if m else 0
        m = re.search(r"<active>\s*(\d+)\s*</active>", body, re.I)
        active = (m.group(1).strip() != "0") if m else True
        out.append(EventEntry(name=name, position=position, nominal=nominal, active=active))
    return out


def _mission_file(mission: Path, name: str) -> Path | None:
    """在任务根目录里按不区分大小写找文件（引擎在 Windows 上也不区分）。"""
    direct = mission / name
    if direct.is_file():
        return direct
    try:
        for child in mission.iterdir():
            if child.is_file() and child.name.lower() == name.lower():
                return child
    except OSError:
        pass
    return None


def spawn_point_counts(mission: Path | None) -> dict[str, int]:
    """读任务根的 ``cfgeventspawns.xml``，返回「事件名 → 刷新点个数」。"""
    if mission is None:
        return {}
    p = _mission_file(mission, "cfgeventspawns.xml")
    if p is None:
        return {}
    try:
        text = decode_bytes(p.read_bytes())[0]
    except OSError:
        return {}
    return {
        name: len(_POS_TAG.findall(body))
        for name, body in _iter_event_blocks(text)
    }


def event_report(mission: Path | None, texts: list[str]) -> list[str]:
    """检查导入的事件是否会真的刷出来，返回给人看的提示行（空列表=没问题）。

    最容易踩的坑：``<position>fixed</position>`` 的事件必须在地图根目录的
    ``cfgeventspawns.xml`` 里有同名 ``<event name="...">`` 分组，否则引擎照样
    加载、日志也不报错，但**永远不刷**。载具类事件基本全是 fixed。
    """
    entries: dict[str, EventEntry] = {}
    for text in texts:
        for e in parse_events(text):
            entries.setdefault(e.name, e)      # 同名以第一次出现为准
    if not entries:
        return ["没有解析到任何 <event>，确认文件根标签是 <events>"]
    spawns = spawn_point_counts(mission)
    lines: list[str] = []
    fixed = [e for e in entries.values() if e.position == "fixed" and e.active]
    no_group = [e for e in fixed if e.name not in spawns]
    empty_group = [e for e in fixed if e.name in spawns and not spawns[e.name]]
    if no_group:
        lines.append(
            f"⚠ {len(no_group)}/{len(fixed)} 个 fixed 事件在 cfgeventspawns.xml 里没有同名分组，"
            "登记后也不会刷出："
        )
        for e in no_group[:12]:
            lines.append(f"    · {e.name}")
        if len(no_group) > 12:
            lines.append(f"    · …另有 {len(no_group) - 12} 个")
    if empty_group:
        lines.append(
            f"⚠ {len(empty_group)} 个 fixed 事件有分组但没有任何 <pos>，同样刷不出："
            + "、".join(e.name for e in empty_group[:8])
        )
    if no_group or empty_group:
        lines.append(
            "  处理：把对应 <event name=\"…\"><pos x=… z=… a=… /></event> 补进任务根目录的"
            " cfgeventspawns.xml（或把 <position> 改成 player）"
        )
    inactive = [e.name for e in entries.values() if not e.active]
    if inactive:
        lines.append(f"· {len(inactive)} 个事件 <active>0</active>，不会参与刷新：{', '.join(inactive[:6])}")
    if not lines:
        lines.append(f"✓ {len(entries)} 个事件，{len(fixed)} 个 fixed 事件都有刷新点")
    return lines


# ---------------------------------------------------------------- 导入
@dataclass
class ImportItem:
    src: Path
    dest: Path
    ce_folder: str
    kind: str = ""
    check: Check | None = None
    action: str = "新增"        # 新增 | 覆盖 | 跳过
    reason: str = ""
    register: bool = True       # 是否登记进 cfgeconomycore.xml（其他类型不登记）

    @property
    def name(self) -> str:
        return self.dest.name


def _unique(dest: Path, taken: set[str]) -> Path:
    while str(dest).lower() in taken:
        stem, suffix = dest.stem, dest.suffix
        m = re.match(r"^(.*)_(\d+)$", stem)
        stem = f"{m.group(1)}_{int(m.group(2)) + 1}" if m else f"{stem}_1"
        dest = dest.with_name(stem + suffix)
    taken.add(str(dest).lower())
    return dest


def _plan_one(src: Path, mission: Path, fallback: str) -> ImportItem:
    """单个文件的校验 + 落点判定（不改动磁盘）。

    落点看**内容**而不是目录：读根标签定类型。四类主力类型（types /
    spawnabletypes / randompresets / events）进各自的规范目录并登记；
    其余类型（eventspawns / globals …）进 ``MOD_other``（其他），**不登记**，
    由用户手动配置。
    """
    plain = mission / fallback / src.name
    if not src.is_file():
        return ImportItem(src=src, dest=plain, ce_folder=fallback,
                          action="跳过", reason="不是文件")
    if src.suffix.lower() not in CE_SUFFIX:
        return ImportItem(src=src, dest=plain, ce_folder=fallback,
                          action="跳过", reason="只接受 .xml 文件")
    c = check_file(src)
    if not c.ok:
        return ImportItem(src=src, dest=plain, ce_folder=fallback, check=c,
                          action="跳过", reason="；".join(c.errors))
    if c.kind in KIND_FOLDERS:
        folder = target_folder(mission, c.kind)
        register = True
    else:
        folder = existing_folder(mission, OTHER_FOLDER)
        register = False
    return ImportItem(src=src, dest=mission / folder / src.name, ce_folder=folder,
                      kind=c.kind, check=c, register=register)


def _settle(items: list[ImportItem], taken: dict[str, set[str]]) -> None:
    """给每条规划分配最终文件名（同目录重名补 ``_1``），并判定新增/覆盖。"""
    for it in items:
        if it.action == "跳过":
            continue
        pool = taken.setdefault(it.ce_folder.lower(), set())
        it.dest = _unique(it.dest, pool)
        it.action = "覆盖" if it.dest.exists() else "新增"


def plan_files(
    paths: list[Path | str],
    mission: Path | None,
    ce_folder: str | None = None,
) -> list[ImportItem]:
    """规划「导入文件」：校验 + 按类型分目录，不改动任何文件。"""
    if mission is None:
        return []
    fallback = ce_folder or OTHER_FOLDER
    items = [_plan_one(Path(raw), mission, fallback) for raw in paths]
    _settle(items, {})
    return items


def plan_folder(
    folder: Path | str,
    mission: Path | None,
    ce_folder: str | None = None,
) -> list[ImportItem]:
    """规划「导入文件夹」：把里面的 .xml **平铺**放进各自的规范目录，不保留源层级。

    ``<ce folder="...">`` 只认任务目录下的一层子目录，写 ``MOD_types/子目录`` 引擎
    读不到，所以这里递归收集文件后按类型铺开；不同子目录里出现同名文件时，
    用「源文件夹名_文件名」区分，仍然冲突再补 ``_1``。
    """
    root = Path(folder)
    if mission is None or not root.is_dir():
        return []
    fallback = ce_folder or OTHER_FOLDER
    sources = sorted(
        (p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in CE_SUFFIX),
        key=lambda p: (len(p.relative_to(root).parts), str(p).lower()),
    )
    items = [_plan_one(src, mission, fallback) for src in sources]

    # 先看理想文件名有没有撞车：撞了且来自子目录的，才加源文件夹前缀
    live = [i for i in items if i.action != "跳过"]
    counts: dict[str, int] = {}
    for it in live:
        key = str(it.dest).lower()
        counts[key] = counts.get(key, 0) + 1
    for it in live:
        if counts.get(str(it.dest).lower(), 0) > 1 and it.src.parent != root:
            it.dest = it.dest.with_name(f"{it.src.parent.name}_{it.src.name}")

    _settle(items, {})
    return items


def apply_items(items: list[ImportItem]) -> tuple[int, list[str]]:
    """把规划好的文件真正写下去（覆盖前留一份 .bak）。"""
    done = 0
    problems: list[str] = []
    for it in items:
        if it.action == "跳过" or it.check is None:
            continue
        try:
            it.dest.parent.mkdir(parents=True, exist_ok=True)
            if it.dest.exists():
                try:
                    from . import snapshots as _bk
                    if _bk.snapshot_before_write(it.dest) is not None:
                        pass
                except Exception:  # noqa: BLE001
                    bak = it.dest.with_name(it.dest.name + ".bak")
                    if not bak.exists():
                        shutil.copy2(it.dest, bak)
            nl = it.check.newline
            data = it.check.text.replace("\n", nl)
            enc = it.check.encoding if it.check.encoding != "utf-8-sig" else "utf-8"
            try:
                payload = data.encode(enc)
            except (UnicodeEncodeError, LookupError):
                payload = data.encode("utf-8")
            it.dest.write_bytes(payload)
            done += 1
        except OSError as exc:
            it.action = "跳过"
            it.reason = f"写入失败：{exc}"
            problems.append(f"{it.src.name}：{exc}")
    return done, problems


# ---------------------------------------------------------------- 一键整理
@dataclass
class MoveItem:
    """一条「把文件从旧 CE 目录搬到规范目录」的规划。"""

    src: Path
    dest: Path
    from_folder: str
    to_folder: str
    kind: str = ""
    registered: bool = False
    action: str = "移动"            # 移动 | 登记 | 跳过 | 已移动 | 已登记
    reason: str = ""
    other: bool = False             # 进「其他」目录：不登记，需手动配置

    @property
    def name(self) -> str:
        return self.src.name


# 这些目录是原版 / 引擎自己的（外加 EXP 安装页独立管理的 expansion_ce），整理时一律不碰
_PROTECTED_DIRS = {"db", "env", "storage_1", "mpmissions", EXP_CE_FOLDER}


def is_vanilla_ce_folder(folder: str) -> bool:
    """``<ce folder="...">`` 是否属于原版 / 引擎目录，或独立管理的 EXP CE 目录。

    这类登记（例如地图自己往 ``db`` 追加 ``types_xxx.xml``、以及「EXP 安装」页
    写入的 ``expansion_ce``）不参与一键整理 / 一键清除，也不删它的块、不搬它的文件。
    """
    return (folder or "").strip().lower() in _PROTECTED_DIRS


def _free_name(dest: Path, taken: set[str]) -> Path:
    """找一个既不在磁盘上、也没被本次规划占用的文件名。"""
    base = dest
    n = 0
    while dest.exists() or str(dest).lower() in taken:
        n += 1
        dest = base.with_name(f"{base.stem}_{n}{base.suffix}")
    taken.add(str(dest).lower())
    return dest


def organize_folders(mission: Path, doc: CeDoc) -> list[str]:
    """整理时检查哪些目录：登记过的 CE 目录 + 磁盘上已存在的规范目录。"""
    names: list[str] = []
    for f in doc.folders():
        if f and f.lower() not in _PROTECTED_DIRS and f not in names:
            names.append(f)
    for n in FOLDER_ORDER:
        real = existing_folder(mission, n)
        if real not in names and (mission / real).is_dir():
            names.append(real)
    return names


def ce_candidate_folders(mission: Path, doc: CeDoc) -> list[str]:
    """扫描用：所有可能装着 CE 经济文件的一层子目录。

    在 ``organize_folders``（已登记 + 规范目录）基础上，再把任务目录下**任何**含
    ``.xml`` 的一层子目录也算进来——这样历史遗留的 ``MMGDLC_CE`` 这类没登记的目录
    也能被扫描到、被整理。不碰 ``db/`` 等原版目录、``_ce_removed`` 备份目录，也不碰
    由「EXP 安装」页独立管理的 ``expansion_ce``（后者由该页自己安装 / 卸载）。
    """
    names = organize_folders(mission, doc)
    protected = _PROTECTED_DIRS | {CE_TRASH_DIR}
    try:
        for child in sorted(mission.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.lower() in protected:
                continue
            if child.name in names:
                continue
            if any(p.is_file() and _is_payload(p) for p in child.glob("*.xml*")):
                names.append(child.name)
    except OSError:
        pass
    return names


def _plan_src(
    src: Path,
    from_folder: str,
    mission: Path,
    registered: set[tuple[str, str]],
    taken: dict[str, set[str]],
) -> MoveItem | None:
    """给一个待归档文件判定落点。返回 ``None`` 表示无需动作。

    三种情况：

    - 已在规范目录且已登记 → ``None``（无事可做）
    - 已在规范目录但**没登记** → ``action="登记"``（补登记，不搬文件）
    - 不在规范目录 → ``action="移动"``（搬过去，必要时登记）
    """
    c = check_file(src)
    known = bool(c.ok and c.kind in KIND_FOLDERS)
    if known:
        to_folder = target_folder(mission, c.kind)
        other, kind = False, c.kind
    else:
        # 四类主力类型之外的 xml（eventspawns / globals … 或残缺片段）→ 「其他」
        to_folder = existing_folder(mission, OTHER_FOLDER)
        other, kind = True, c.kind
    if to_folder.lower() == from_folder.lower():
        # 已经待在目标目录（规范目录或「其他」）。只有「规范目录里还没登记」的
        # 正本需要补登记；「其他」与 .bak 都不登记（「其他」留待手动配置）。
        is_bak = src.name.lower().endswith(".xml.bak")
        if (not other and not is_bak and c.ok
                and (from_folder.lower(), src.name.lower()) not in registered):
            return MoveItem(src=src, dest=src, from_folder=from_folder,
                            to_folder=to_folder, kind=kind, other=False,
                            registered=False, action="登记")
        return None
    dest = mission / to_folder / src.name
    if dest.exists() and dest.is_file():
        try:
            if dest.read_bytes() == src.read_bytes():
                return MoveItem(src=src, dest=dest, from_folder=from_folder,
                                to_folder=to_folder, kind=kind, other=other,
                                action="跳过", reason="目标目录已有同名同内容文件")
        except OSError:
            pass
    pool = taken.setdefault(to_folder.lower(), set())
    dest = _free_name(dest, pool)
    return MoveItem(
        src=src, dest=dest, from_folder=from_folder, to_folder=to_folder,
        kind=kind, other=other,
        registered=(from_folder.lower(), src.name.lower()) in registered,
    )


def _baks_in(folder: Path) -> list[Path]:
    """目录里的 ``*.xml.bak`` 文件。"""
    return sorted(p for p in folder.glob("*.xml.bak") if p.is_file())


def plan_organize(
    mission: Path | None,
    doc: CeDoc,
    folders: list[str] | None = None,
) -> list[MoveItem]:
    """规划「一键整理」：把各 CE 目录里的文件按类型归到规范目录，不改动磁盘。

    扫三类来源：

    1. 已登记 + 规范 + 含 xml 的一层子目录（``ce_candidate_folders``）；
    2. 其中的 ``.xml`` 按根标签分目录：四类主力类型（types / spawnabletypes /
       randompresets / events）进规范目录并（重新）登记，
       其余类型进 ``MOD_other``（其他），**不做 CE 引入**；
    3. ``_ce_removed`` 备份目录——一键清除后若想重新引入，这些文件会被搬回规范
       目录并登记（所以「清除 → 扫描 → 整理」能重新把东西装回来）。

    不碰 ``db/``、任务根目录，所以不会误动原版的 ``types.xml`` /
    ``cfgspawnabletypes.xml``。
    """
    if mission is None or not mission.is_dir():
        return []
    names = folders if folders is not None else ce_candidate_folders(mission, doc)
    registered = {(f.lower(), cf.name.lower()) for f, cf in doc.all_files()}
    taken: dict[str, set[str]] = {}
    out: list[MoveItem] = []

    def scan_dir(base: Path, display: str) -> None:
        if not base.is_dir():
            return
        xmls = [p for p in base.glob("*.xml") if p.is_file()]
        baks = _baks_in(base)
        moved_base = set()
        for src in sorted(xmls):
            it = _plan_src(src, display, mission, registered, taken)
            if it is None:
                continue
            out.append(it)
            if it.action == "移动":
                moved_base.add(src.name.lower())
        for bak in baks:
            base_name = bak.name[:-4].lower()       # 去掉 ".bak"
            if base_name in moved_base:
                # 备份跟着正本走：正本进哪个目录，.bak 也放那儿（不登记）
                pair = next(
                    (i for i in out if i.src.name.lower() == base_name
                     and i.from_folder == display and i.action != "跳过"),
                    None,
                )
                if pair is not None:
                    dest = mission / pair.to_folder / bak.name
                    pool = taken.setdefault(pair.to_folder.lower(), set())
                    dest = _free_name(dest, pool)
                    out.append(MoveItem(src=bak, dest=dest, from_folder=display,
                                        to_folder=pair.to_folder, kind=pair.kind,
                                        other=False, registered=False))
                    continue
            # 找不到正本的 .bak：一并丢进「其他」
            it = _plan_src(bak, display, mission, registered, taken)
            if it is not None:
                out.append(it)

    for folder in names:
        scan_dir(mission / folder, folder)

    # 重新引入：_ce_removed 备份目录里的文件（清除后想装回来）
    trash_root = mission / CE_TRASH_DIR
    if trash_root.is_dir():
        try:
            for ce_dir in sorted(trash_root.iterdir(), key=lambda p: p.name):
                if not ce_dir.is_dir():
                    continue
                for sub in sorted(ce_dir.iterdir(), key=lambda p: p.name):
                    if sub.is_dir():
                        scan_dir(sub, f"{CE_TRASH_DIR}/{ce_dir.name}/{sub.name}")
        except OSError:
            pass
    return out


def apply_organize(
    items: list[MoveItem],
    doc: CeDoc,
    mission: Path,
) -> tuple[int, list[str], list[str]]:
    """执行整理：搬文件 / 补登记 + 改登记；搬空的旧目录（含 ``_ce_removed`` 的临时目录）删掉。

    返回 (处理了几个（搬动 + 补登记）, 出错信息, 删掉的空目录显示名)。
    """
    done = 0
    problems: list[str] = []
    removed_dirs: list[str] = []
    canonical = {n.lower() for n in (*KIND_FOLDERS.values(), OTHER_FOLDER)}
    parents: set[Path] = set()
    for it in items:
        if it.action == "登记":
            ok, msg = doc.add_file(it.to_folder, it.name, it.kind)
            if ok:
                it.action = "已登记"
                done += 1
            else:
                it.action = "跳过"
                it.reason = msg or "登记失败"
            continue
        if it.action != "移动":
            continue
        try:
            it.dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(it.src), str(it.dest))
        except OSError as exc:
            it.action = "跳过"
            it.reason = f"移动失败：{exc}"
            problems.append(f"{it.name}：{exc}")
            continue
        it.action = "已移动"
        done += 1
        parents.add(it.src.parent)
        if it.registered:
            doc.remove_file(it.from_folder, it.src.name)
            if not it.other:
                doc.add_file(it.to_folder, it.dest.name, it.kind)

    # 清空后的目录：规范目录即使空也留着，其余删掉（含 _ce_removed 里的临时目录）
    for base in sorted(parents, key=lambda p: len(p.parts), reverse=True):
        if base.name.lower() in canonical:
            continue
        try:
            if base.is_dir() and not any(base.iterdir()):
                base.rmdir()
                try:
                    rel = base.relative_to(mission).as_posix()
                except ValueError:
                    rel = base.name
                removed_dirs.append(rel)
        except OSError:
            pass
    return done, problems, removed_dirs


# ---------------------------------------------------------------- 扫描
@dataclass
class ScanItem:
    """扫描结果里的一条：任务目录里一个可引入的经济文件。"""

    path: Path
    folder: str        # 相对任务目录的显示位置（含 _ce_removed/… 时是完整相对路径）
    name: str
    kind: str = ""     # 识别出的类型（可能空）
    root: str = ""     # XML 根标签
    registered: bool = False
    ok: bool = False


def scan_ce(mission: Path, doc: CeDoc) -> list[ScanItem]:
    """扫描任务目录里所有可引入的经济文件（含上次清除的备份），只读。"""
    if mission is None or not mission.is_dir():
        return []
    registered = {(f.lower(), cf.name.lower()) for f, cf in doc.all_files()}
    out: list[ScanItem] = []

    def scan_dir(base: Path, display: str) -> None:
        if not base.is_dir():
            return
        try:
            files = sorted(
                p for p in base.glob("*.xml") if p.is_file() and _is_payload(p)
            )
        except OSError:
            return
        for src in files:
            c = check_file(src)
            out.append(ScanItem(
                path=src, folder=display, name=src.name,
                kind=c.kind, root=_root_tag(c.text or ""),
                registered=(display.lower(), src.name.lower()) in registered,
                ok=c.ok,
            ))

    for folder in ce_candidate_folders(mission, doc):
        scan_dir(mission / folder, folder)

    trash_root = mission / CE_TRASH_DIR
    if trash_root.is_dir():
        try:
            for ce_dir in sorted(trash_root.iterdir(), key=lambda p: p.name):
                if not ce_dir.is_dir():
                    continue
                for sub in sorted(ce_dir.iterdir(), key=lambda p: p.name):
                    if sub.is_dir():
                        scan_dir(sub, f"{CE_TRASH_DIR}/{ce_dir.name}/{sub.name}")
        except OSError:
            pass
    return out


# ---------------------------------------------------------------- 一键清除
@dataclass
class ClearItem:
    """一条「把 CE 文件移出经济核心」的规划。"""

    path: Path
    folder: str
    name: str
    registered: bool = False
    action: str = "清除"            # 清除 | 跳过 | 已清除
    reason: str = ""

    @property
    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0


def trash_dir(mission: Path) -> Path:
    """本次清除的备份目录：``<任务目录>/_ce_removed/ce-20261102-204612``。"""
    return mission / CE_TRASH_DIR / time.strftime("ce-%Y%m%d-%H%M%S")


def plan_clear(
    mission: Path | None,
    doc: CeDoc,
    folders: list[str] | None = None,
) -> list[ClearItem]:
    """规划「一键清除」：列出所有 CE 目录里的经济文件，不改动磁盘。

    范围和「一键整理」一致（登记过的 CE 目录 + 已存在的规范目录），不碰
    ``db/``、任务根目录——原版的 ``types.xml`` / ``cfgspawnabletypes.xml``
    不在其中，所以清完不会把原版经济打掉。
    """
    if mission is None or not mission.is_dir():
        return []
    names = folders if folders is not None else ce_candidate_folders(mission, doc)
    registered = {(f.lower(), cf.name.lower()) for f, cf in doc.all_files()}
    out: list[ClearItem] = []
    for folder in names:
        base = mission / folder
        if not base.is_dir():
            continue
        try:
            files = sorted(p for p in base.glob("*.xml*") if p.is_file() and _is_payload(p))
        except OSError:
            continue
        for src in files:
            out.append(ClearItem(
                path=src, folder=folder, name=src.name,
                registered=(folder.lower(), src.name.lower()) in registered,
            ))
    return out


def apply_clear(
    items: list[ClearItem],
    mission: Path,
    trash: Path,
    folders: list[str] | None = None,
) -> tuple[int, list[str], list[str]]:
    """执行清除：文件移到 ``trash`` 下（保持目录结构），清空的 CE 目录删掉。

    返回 (移走几个, 出错信息, 删掉的空目录)。``trash`` 只在真要搬东西时才创建，
    一个文件都没搬就留空——不会平白多出一个空目录。
    """
    done = 0
    problems: list[str] = []
    removed_dirs: list[str] = []
    for it in items:
        if it.action != "清除":
            continue
        dest = trash / it.folder / it.name
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                dest = _free_name(dest, set())
            shutil.move(str(it.path), str(dest))
        except OSError as exc:
            it.action = "跳过"
            it.reason = f"移动失败：{exc}"
            problems.append(f"{it.folder}/{it.name}：{exc}")
            continue
        it.action = "已清除"
        done += 1
    if done and not any(trash.rglob("*")):
        try:
            trash.rmdir()
            trash.parent.rmdir()        # _ce_removed 也空了就一起收掉
        except OSError:
            pass

    names = list(folders or [])
    for it in items:
        if it.folder not in names:
            names.append(it.folder)
    for folder in names:
        base = mission / folder
        try:
            if base.is_dir() and not any(base.iterdir()):
                base.rmdir()
                removed_dirs.append(folder)
        except OSError:
            pass
    return done, problems, removed_dirs
