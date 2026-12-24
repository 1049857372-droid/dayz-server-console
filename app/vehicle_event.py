"""载具事件工具（地图配置 · 不依赖 Qt）。

四块能力
--------
1. **新建载具事件**：多个事件一起写进 ``MOD_events/BM_vehicle_events.xml``，
   并登记进 ``cfgeconomycore.xml``（``type="events"``）；已有事件名 / 重名拦下。
2. **携带配件概率**：按载具类名生成 ``<type name="…">`` 配件块，写进
   ``MOD_spawnabletypes/BM_vehicle_attachments.xml`` 并登记进 ``cfgeconomycore.xml``；
   别处已有配件配置的载具保持原样，不覆盖。
3. **生成坐标**：把事件的 ``<pos …/>`` 分组写入任务根目录 ``cfgeventspawns.xml``
   （已有同名分组原地替换，没有就追加；整份文件其余内容原样保留）。
4. **写入记录（manifest）**：在 ``BM_vehicle_events.json`` 里记下本工具新建 / 写入过
   的事件文件与配件文件，便于溯源与排查。

写盘原则
--------
* 先 plan（只读盘 + 算新文本）→ 界面确认 → apply（备份 + 写盘 + manifest）；
* 原文件写前先备份为 ``<文件名>.bak_<时间戳>``；
* 事件 / 配件登记进经济核心前，若 ``cfgeconomycore.xml`` 缺失则用原版骨架兜底；
* 扫描时「可能是载具事件」的识别也在本模块（``looks_like_vehicle``）。
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import ce_doc

EVENTS_FILE = "events.xml"
COORDS_FILE = "cfgeventspawns.xml"
CE_CONFIG = "cfgeconomycore.xml"
SPAWN_FILE = "spawnabletypes.xml"
SPAWN_LEGACY = "cfgspawnabletypes.xml"

# 本工具自己管理的经济核心文件（放在按类型归档的 MOD_* 目录里）
MANAGED_EVENTS_FILE = "BM_vehicle_events.xml"
MANAGED_SPAWN_FILE = "BM_vehicle_attachments.xml"
MANIFEST_FILE = "BM_vehicle_events.json"
MANIFEST_VERSION = 1

XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
CFG_EVENTS = XML_DECL + "\n<events>\n</events>\n"
CFG_SPAWN = XML_DECL + "\n<spawnabletypes>\n</spawnabletypes>\n"
CFG_COORDS = XML_DECL + "\n<eventposdef>\n</eventposdef>\n"

# 新事件的固定参数（与 FC 载具事件一致）
EVENT_DEFAULTS: dict[str, object] = {
    "lifetime": 300,
    "restock": 0,
    "saferadius": 500,
    "distanceradius": 500,
    "cleanupradius": 200,
    "flags": 'deletable="0" init_random="0" remove_damaged="1"',
    "position": "fixed",
    "limit": "mixed",
    "active": 1,
}

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")

# 初步判断「像载具」的类名词根（只看名字，误报由用户人工确认兜底）
_VEHICLE_HINTS = (
    "vehicle", "sedan", "hatchback", "offroad", "truck", "tractor", "bus",
    "atv", "uaz", "volga", "v3s", "scania", "niva", "vaz", "lada", "gaz",
    "boat", "ship", "heli", "plane", "motorbike", "motorcycle", "bicycle",
    "policecar", "ambulance", "firetruck", "suv", "pickup", "coupe",
)


# ------------------------------------------------------------------ 数据模型
@dataclass
class VehiclePick:
    cls: str
    mn: int = 1
    mx: int = 1


@dataclass
class AttachPick:
    item: str
    chance: float = 100.0      # 百分比 0~100；写入时换成 0~1
    count: int = 1             # 写几个 <attachments> 块（同一种配件重复出现）


@dataclass
class PosPick:
    x: str
    z: str
    a: str = "0"


@dataclass
class EventDraft:
    name: str
    vehicles: list[VehiclePick] = field(default_factory=list)
    nominal: int = 5
    mn: int = 3
    mx: int = 5


@dataclass
class VehicleAttachDraft:
    cls: str
    rows: list[AttachPick] = field(default_factory=list)


@dataclass
class CoordDraft:
    name: str
    positions: list[PosPick] = field(default_factory=list)


@dataclass
class PlannedEdit:
    kind: str                  # events / spawn / coords / ce
    path: Path
    label: str                 # 相对地图目录的展示名，如 MOD_events/BM_vehicle_events.xml
    old_text: str              # 规范化换行后的原文
    new_text: str              # 规范化换行后的新文
    encoding: str
    newline: str
    exists: bool
    summary: str               # 一句话改动说明（确认框 / 结果里用）
    creates_file: bool = False


@dataclass
class Plan:
    ok: bool = False
    errors: list[str] = field(default_factory=list)
    edits: list[PlannedEdit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    mission: Path | None = None
    bundles: list[dict] = field(default_factory=list)   # apply 成功后写入 manifest 的关联
    add_table: list[str] = field(default_factory=list)    # （兼容旧接口）记入 table_events 的事件名
    remove_table: list[str] = field(default_factory=list) # （兼容旧接口）从 table_events 移除的事件名
    remove_bundle: str = ""                               # apply 成功后从 manifest.bundles 移除的整合事件名

    def confirm_lines(self) -> list[str]:
        lines: list[str] = []
        for e in self.edits:
            tail = "（文件不存在，将新建）" if e.creates_file else ""
            lines.append(f"· {e.label}：{e.summary}{tail}")
        for n in self.notes:
            lines.append(f"· {n}")
        return lines


@dataclass
class ApplyResult:
    ok: bool = False
    lines: list[str] = field(default_factory=list)
    backups: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class SpawnSource:
    label: str
    path: Path
    ours: bool
    types: dict[str, list[AttachPick]] = field(default_factory=dict)


@dataclass
class InstalledEvent:
    name: str
    file_label: str
    file_path: Path
    vehicles: list[str] = field(default_factory=list)
    coord_count: int = 0
    coord_state: str = "missing"       # ok | missing | empty
    missing_vehicles: list[str] = field(default_factory=list)
    attach_state: str = "na"           # ok | missing | na


@dataclass
class BundleEvent:
    name: str
    vehicles: list[str] = field(default_factory=list)
    coord_count: int = 0
    coord_state: str = "missing"
    missing_vehicles: list[str] = field(default_factory=list)
    attach_state: str = "na"


@dataclass
class BundleStatus:
    event_file: str
    spawn_file: str = ""
    source: str = ""
    created: str = ""
    exists: bool = True
    events: list[BundleEvent] = field(default_factory=list)
    problem: str = ""

    @property
    def missing_coord_events(self) -> list[str]:
        return [e.name for e in self.events if e.coord_state != "ok"]

    @property
    def missing_attach_events(self) -> list[tuple[str, list[str]]]:
        return [(e.name, e.missing_vehicles) for e in self.events
                if e.attach_state == "missing" and e.missing_vehicles]

    @property
    def complete(self) -> bool:
        return (self.exists and not self.problem and bool(self.events)
                and not self.missing_coord_events and not self.missing_attach_events)


# ------------------------------------------------------------------ 小工具
def _attrs(s: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(r'([A-Za-z_][\w:.-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', s):
        out[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
    return out


def _read(path: Path) -> tuple[str, str, str]:
    """返回（规范化 \\n 的文本, 编码, 换行符）。"""
    raw = path.read_bytes()
    enc = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    text = raw.decode(enc)
    nl = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), enc, nl


# ------------------------------------------------------------------ 解析缓存
# 同一份 events / spawnabletypes / cfgeventspawns / cfgeconomycore 会被多个入口反复读
# （状态计算、表格、详情卡片、配件索引…）。按「路径 + mtime_ns + size」缓存解析结果，
# 文件没变就不重复读盘 + 正则，写盘后由 apply_plan 统一清空，避免页面卡顿。
_PARSE_CACHE: dict[tuple[str, str], tuple[tuple[int, int], object]] = {}
_PARSE_CACHE_MAX = 256


def clear_parse_cache() -> None:
    """清空文件解析缓存（写盘 / 测试改文件后调用；外部改动由 mtime+size 自动失效）。"""
    _PARSE_CACHE.clear()


def _cached_file(kind: str, path: Path, builder):  # noqa: ANN001, ANN202
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    key = (kind, str(path).lower())
    hit = _PARSE_CACHE.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]
    val = builder(path)
    if len(_PARSE_CACHE) >= _PARSE_CACHE_MAX:
        _PARSE_CACHE.clear()
    _PARSE_CACHE[key] = (sig, val)
    return val


def _rel(mission: Path, path: Path) -> str:
    try:
        return path.relative_to(mission).as_posix()
    except ValueError:
        return path.name


def _insert_block(text: str, close_tag: str, block: str, what: str) -> str:
    """把 block 插到最后一个 close_tag 之前；其余文本原样不动。"""
    idx = text.rfind(close_tag)
    if idx < 0:
        raise ValueError(f"{what} 里找不到 {close_tag}")
    before = text[:idx]
    sep = "" if (not before or before.endswith("\n")) else "\n"
    return before + sep + block + "\n" + text[idx:]


def _leading(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _indent_events(text: str) -> tuple[str, str]:
    ind0 = None
    for ln in text.split("\n"):
        if re.match(r'^[ \t]*<event\s+name="[^"]+"\s*>\s*$', ln):
            ind0 = _leading(ln)
            break
    if ind0 is None:
        return "    ", "    "
    unit = "    "
    for ln in text.split("\n"):
        s = ln.strip()
        if s.startswith("<nominal>") or s.startswith("<children>"):
            lead = _leading(ln)
            if lead.startswith(ind0) and len(lead) > len(ind0):
                unit = lead[len(ind0):]
                break
    return ind0, unit


def _indent_spawn(text: str) -> tuple[str, str]:
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if re.match(r'^[ \t]*<type\s+name="[^"]+"', ln):
            ind0 = _leading(ln)
            for nxt in lines[i + 1:i + 6]:
                if nxt.strip():
                    lead = _leading(nxt)
                    if lead.startswith(ind0) and len(lead) > len(ind0):
                        return ind0, lead[len(ind0):]
            break
    return "\t", "\t"


def _indent_coords(text: str) -> tuple[str, str]:
    ind0 = None
    for ln in text.split("\n"):
        if re.match(r'^[ \t]*<event\s+name="[^"]+"\s*>\s*$', ln):
            ind0 = _leading(ln)
            break
    if ind0 is None:
        return "\t", "\t"
    unit = "\t"
    for ln in text.split("\n"):
        if ln.strip().startswith("<pos"):
            lead = _leading(ln)
            if lead.startswith(ind0) and len(lead) > len(ind0):
                unit = lead[len(ind0):]
                break
    return ind0, unit


def _fmt_chance(pct: float) -> str:
    """百分比 → chance 属性文本：100→1，50→0.5，80→0.8。"""
    f = round(float(pct) / 100.0, 4)
    if abs(f - 1.0) < 1e-9:
        return "1"
    s = f"{f:.4f}".rstrip("0").rstrip(".")
    return s or "0"


def _xml_attr(value: str) -> str:
    return (value.replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


# ------------------------------------------------------------------ 注释（事件名定位）
# 约定：所有注释都是一行 XML 注释 <!-- 类别：名称… -->
#   * 事件文件开头（XML 声明之后）写一行总览：<!-- 事件：A、B、C -->（每次保存原地更新，不叠加）
#   * 写入 / 追加进别的文件的条目上方写一行：<!-- 载具事件：A -->（删除条目时一并去掉）
_HEADER_LINE_RE = re.compile(
    r"^[ \t]*<!--\s*(?:事件|载具事件|动物事件|丧尸事件|载具配件)\s*[:：].*?-->[ \t]*$")
_ENTRY_COMMENT_RE = re.compile(
    r"^[ \t]*<!--\s*(?:载具事件|动物事件|丧尸事件)\s*[:：].*?-->[ \t]*$")


def event_comment(names, label: str = "事件", group: str = "") -> str:
    """生成一行注释文本：``<!-- 事件：A、B -->``（只写我们自己的事件名）。

    group（用户起的组名，例如「小狗事件」）与事件名不同时合成
    ``<!-- 动物事件：小狗事件（AnimalWildDog） -->``；名称太多时截断显示。
    """
    out: list[str] = []
    for n in names or []:
        s = str(n).strip()
        if s and s not in out:
            out.append(s)
    g = str(group or "").strip()
    if g and len(out) == 1 and out[0] == g:
        g = ""
    shown = "、".join(out[:40]) + (f"…等共 {len(out)} 个" if len(out) > 40 else "")
    if g and shown:
        body = f"{g}（{shown}）"
    else:
        body = g or shown
    if not body:
        return ""
    return f"<!-- {label}：{body} -->"


def our_file_event_names(mission: Path | str | None, label: str, text: str,
                         extra=None) -> list[str]:
    """文件里属于本软件的事件名（按文件内出现顺序）：清单里登记在该文件的 + 本次写入的。"""
    names_in_file = ordered_event_names(text)
    own: set[str] = {str(x).strip() for x in (extra or []) if str(x).strip()}
    if mission is not None:
        try:
            data = load_manifest(Path(mission))
        except Exception:  # noqa: BLE001
            data = {}
        for b in data.get("bundles") or []:
            ef = str(b.get("event_file") or "").strip()
            if ef and (ef == label or Path(ef).name.lower() == Path(label).name.lower()):
                own.update(str(x).strip() for x in (b.get("events") or []) if str(x).strip())
    return [n for n in names_in_file if n in own]


def ordered_event_names(text: str) -> list[str]:
    """按出现顺序列出文件里的 ``<event name="…">``（注释掉的不算）。"""
    clean = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    out: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r'<event\b[^>]*?\bname="([^"]+)"', clean):
        nm = m.group(1).strip()
        if nm and nm not in seen:
            seen.add(nm)
            out.append(nm)
    return out


def apply_header_comment(text: str, comment: str) -> str:
    """把文件开头的总览注释放在 XML 声明之后（没有声明就放第一行）。

    * 已有同类总览注释（紧跟声明的那一行）→ 原地更新（comment 为空则删掉该行）；
    * 没有 → 在声明后插入一行；
    * 除这一行外，声明 / 根标签 / 内容 / 缩进逐字节原样保留（BOM、换行由落盘层负责）。
    """
    lines = text.split("\n")
    decl_idx = -1
    for i in range(min(3, len(lines))):
        if lines[i].lstrip().startswith("<?xml"):
            decl_idx = i
            break
    if decl_idx >= 0 and "?>" in lines[decl_idx]:
        pos = lines[decl_idx].find("?>") + 2
        rest = lines[decl_idx][pos:]
        if rest.strip():
            lines[decl_idx:decl_idx + 1] = [lines[decl_idx][:pos], rest]
    insert_at = decl_idx + 1 if decl_idx >= 0 else 0
    j = insert_at
    while j < len(lines) and lines[j].strip() == "":
        j += 1
    if j < len(lines) and _HEADER_LINE_RE.match(lines[j]):
        if comment:
            lines[j] = comment
        else:
            del lines[j]
        return "\n".join(lines)
    if comment:
        lines.insert(insert_at, comment)
    return "\n".join(lines)


def comment_before_block(block: str, indent: str, comment: str) -> str:
    """在要追加的块（首行已带 indent）上方加一行注释。"""
    if not comment:
        return block
    return f"{indent}{comment}\n{block}"


def replace_block_with_comment(text: str, start: int, end: int, comment: str,
                               block: str, indent: str) -> str:
    """把 [start, end) 的块换成 block，并在它上方写 / 更新一行「事件：…」注释。"""
    ls = text.rfind("\n", 0, start) + 1
    lead = text[ls:start]
    if lead.strip() == "":
        if ls > 0:
            prev_ls = text.rfind("\n", 0, ls - 1) + 1
            prev_line = text[prev_ls:ls]
            if _ENTRY_COMMENT_RE.match(prev_line.rstrip("\r")):
                if comment:
                    cmt_indent = _leading(prev_line)
                    return text[:prev_ls] + f"{cmt_indent}{comment}\n" + block + text[end:]
                return text[:prev_ls] + block + text[end:]
        head = f"{indent}{comment}\n" if comment else ""
        return text[:ls] + head + block + text[end:]
    head = f"{comment}\n" if comment else ""
    return text[:start] + head + block + text[end:]


# ------------------------------------------------------------------ 解析
def parse_event_names(text: str) -> set[str]:
    return set(re.findall(r'<event\b[^>]*?\bname="([^"]+)"', text))


def parse_event_children(text: str) -> dict[str, list[str]]:
    """事件名 → 它的 <child type=...> 列表（保持出现顺序）。"""
    out: dict[str, list[str]] = {}
    for m in re.finditer(r"<event\b([^>]*?)(/?)>", text, re.S):
        a = _attrs(m.group(1))
        name = a.get("name")
        if not name or m.group(2) == "/":
            continue
        end = text.find("</event>", m.end())
        body = text[m.end():end] if end >= 0 else ""
        out[name] = re.findall(r'<child\b[^>]*?\btype="([^"]+)"', body)
    return out


def parse_event_defs(text: str) -> list[EventDraft]:
    """解析 events 文件里的事件定义（nominal / min / max + child 的 min/max/type）。"""
    out: list[EventDraft] = []
    for m in re.finditer(r"<event\b([^>]*?)(/?)>", text, re.S):
        a = _attrs(m.group(1))
        name = a.get("name")
        if not name or m.group(2) == "/":
            continue
        end = text.find("</event>", m.end())
        body = text[m.end():end] if end >= 0 else ""

        def _int(tag: str, default: int) -> int:
            mm = re.search(rf"<{tag}>\s*([+-]?\d+)\s*</{tag}>", body)
            return int(mm.group(1)) if mm else default

        nominal = _int("nominal", 5)
        mn = _int("min", 3)
        mx = _int("max", 5)
        vehicles: list[VehiclePick] = []
        seen: set[str] = set()
        for cm in re.finditer(r"<child\b([^>]*?)/?>", body, re.S):
            ca = _attrs(cm.group(1))
            cls = (ca.get("type") or "").strip()
            if not cls or cls in seen:
                continue
            seen.add(cls)
            try:
                cmn = int(ca.get("min", "1"))
            except ValueError:
                cmn = 1
            try:
                cmx = int(ca.get("max", str(cmn)))
            except ValueError:
                cmx = cmn
            vehicles.append(VehiclePick(cls, max(0, cmn), max(0, cmx)))
        out.append(EventDraft(name=name, vehicles=vehicles, nominal=max(0, nominal),
                              mn=max(0, mn), mx=max(0, mx)))
    return out


def vehicle_suggestions(text: str) -> list[str]:
    """现有 Vehicle* 事件里用过的载具类名（去重、保持出现顺序）。"""
    out: list[str] = []
    seen: set[str] = set()
    for ev, children in parse_event_children(text).items():
        if not ev.lower().startswith("vehicle"):
            continue
        for c in children:
            if c not in seen:
                seen.add(c)
                out.append(c)
    return out


def looks_like_vehicle(names: list[str] | tuple[str, ...]) -> bool:
    """按类名 / 事件名粗判是否像载具（供扫描提示用，最终由人工确认）。"""
    for n in names:
        low = (n or "").lower()
        if not low:
            continue
        if any(h in low for h in _VEHICLE_HINTS):
            return True
        if re.search(r"(?:^|[_0-9])(car|van|bike)(?:$|[_0-9])", low):
            return True
    return False


def parse_coord_groups(text: str) -> dict[str, list[PosPick]]:
    """cfgeventspawns：事件名 → 坐标列表（自闭合分组记为空列表）。"""
    out: dict[str, list[PosPick]] = {}
    for m in re.finditer(r"<event\b([^>]*?)(/?)>", text, re.S):
        a = _attrs(m.group(1))
        name = a.get("name")
        if not name:
            continue
        if m.group(2) == "/":
            out.setdefault(name, [])
            continue
        end = text.find("</event>", m.end())
        body = text[m.end():end] if end >= 0 else ""
        pts: list[PosPick] = []
        for pm in re.finditer(r"<pos\b([^>]*?)/?>", body, re.S):
            pa = _attrs(pm.group(1))
            if "x" in pa and "z" in pa:
                pts.append(PosPick(pa.get("x", "").strip(), pa.get("z", "").strip(),
                                   (pa.get("a", "") or "0").strip() or "0"))
        out[name] = pts
    return out


def parse_spawn_types(text: str) -> dict[str, list[AttachPick]]:
    """spawnabletypes：type 名 → 配件行列表（相同 item/chance 合并计数）。"""
    out: dict[str, list[AttachPick]] = {}
    for m in re.finditer(r"<type\b([^>]*?)>(.*?)</type>", text, re.S):
        name = _attrs(m.group(1)).get("name")
        if not name:
            continue
        rows: list[AttachPick] = []
        index: dict[tuple[str, float], int] = {}
        for ab in re.finditer(r"<attachments\b([^>]*)>(.*?)</attachments>", m.group(2), re.S):
            for im in re.finditer(r"<item\b([^>]*?)/?>", ab.group(2), re.S):
                ia = _attrs(im.group(1))
                item = ia.get("name")
                if not item:
                    continue
                try:
                    w = float(ia.get("chance", "1"))
                except ValueError:
                    w = 1.0
                pct = max(0.0, min(100.0, round(w * 100.0, 2)))
                key = (item, pct)
                if key in index:
                    rows[index[key]].count += 1
                else:
                    index[key] = len(rows)
                    rows.append(AttachPick(item, pct, 1))
        out[name] = rows
    return out


def _event_file_info(path: Path):
    """缓存：一个 XML 文件解析一次 → (text, names:set, children:dict, defs:list)；坏文件 None。"""
    def build(p: Path):
        try:
            text, _, _ = _read(p)
        except (OSError, UnicodeDecodeError):
            return None
        return (text, parse_event_names(text), parse_event_children(text), parse_event_defs(text))
    return _cached_file("events", path, build)


def _spawn_types_file(path: Path) -> dict[str, list[AttachPick]]:
    def build(p: Path):
        try:
            text, _, _ = _read(p)
        except (OSError, UnicodeDecodeError):
            return {}
        return parse_spawn_types(text)
    return _cached_file("spawn", path, build) or {}


def _coord_groups_file(path: Path) -> dict[str, list[PosPick]]:
    def build(p: Path):
        try:
            text, _, _ = _read(p)
        except (OSError, UnicodeDecodeError):
            return {}
        return parse_coord_groups(text)
    return _cached_file("coords", path, build) or {}


def spawn_item_suggestions(types: dict[str, list[AttachPick]]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for rows in types.values():
        for r in rows:
            if r.item not in seen:
                seen.add(r.item)
                out.append(r.item)
    common = ["CarBattery", "SparkPlug", "HeadlightH7", "CarRadiator", "Wheel"]
    head = [c for c in common if c in seen]
    return head + [x for x in out if x not in head]


def parse_positions_text(text: str) -> tuple[list[PosPick], list[int]]:
    """批量粘贴解析：每行 ``X Z [朝向]``（空格/逗号/分号分隔）或 ``<pos x=… z=… a=…/>``。

    返回 (坐标列表, 解析不了的行号列表)。空行与 # / // 开头的注释行跳过。
    """
    pts: list[PosPick] = []
    bad: list[int] = []
    for no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("//"):
            continue
        m = re.search(r"<pos\b([^>]*?)/?>", s)
        if m:
            a = _attrs(m.group(1))
            x = a.get("x", "").strip()
            z = a.get("z", "").strip()
            ang = (a.get("a", "") or "0").strip() or "0"
        else:
            parts = [t for t in re.split(r"[\s,;]+", s) if t]
            if len(parts) == 2:
                x, z, ang = parts[0], parts[1], "0"
            elif len(parts) >= 3:
                x, z, ang = parts[0], parts[1], parts[2]
            else:
                bad.append(no)
                continue
        try:
            ok = bool(_NUM_RE.match(x) and _NUM_RE.match(z) and _NUM_RE.match(ang)
                      and all(math.isfinite(float(v)) for v in (x, z, ang)))
        except ValueError:
            ok = False
        if not ok:
            bad.append(no)
            continue
        pts.append(PosPick(x, z, ang))
    return pts, bad


# ------------------------------------------------------------------ 路径 / 上下文
def managed_events_path(mission: Path) -> Path:
    return Path(mission) / ce_doc.target_folder(mission, "events") / MANAGED_EVENTS_FILE


def managed_spawn_path(mission: Path) -> Path:
    return Path(mission) / ce_doc.target_folder(mission, "spawnabletypes") / MANAGED_SPAWN_FILE


def _manifest_path(mission: Path) -> Path:
    return Path(mission) / MANIFEST_FILE


def _ce_doc_now(mission: Path) -> ce_doc.CeDoc | None:
    p = Path(mission) / CE_CONFIG
    if not p.is_file():
        return None

    def build(path: Path):
        try:
            text, _, _ = _read(path)
        except (OSError, UnicodeDecodeError):
            return None
        if "<economycore" not in text:
            return None
        try:
            return ce_doc.CeDoc(text)
        except Exception:  # noqa: BLE001
            return None

    return _cached_file("ce", p, build)


def registered_files(mission: Path | None) -> list[tuple[str, str, str, Path]]:
    """cfgeconomycore.xml 已登记的 (folder, name, type, 磁盘路径) 列表。"""
    if mission is None or not Path(mission).is_dir():
        return []
    p = Path(mission) / CE_CONFIG
    if not p.is_file():
        return []

    def build(path: Path):
        try:
            text, _, _ = _read(path)
        except (OSError, UnicodeDecodeError):
            return ()
        if "<economycore" not in text:
            return ()
        try:
            doc = ce_doc.CeDoc(text)
            return tuple((folder, f.name, f.type) for folder, f in doc.all_files())
        except Exception:  # noqa: BLE001
            return ()

    hit = _cached_file("ce_files", p, build) or ()
    mission = Path(mission)
    return [(folder, name, typ, mission / folder / name) for folder, name, typ in hit]


def registered_event_files(mission: Path | None) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for folder, name, typ, path in registered_files(mission):
        if typ != "events" or not path.is_file():
            continue
        label = f"{folder}/{name}"
        if label.lower() in seen:
            continue
        seen.add(label.lower())
        out.append((label, path))
    return out


def registered_spawn_files(mission: Path | None) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for folder, name, typ, path in registered_files(mission):
        if typ != "spawnabletypes" or not path.is_file():
            continue
        label = f"{folder}/{name}"
        if label.lower() in seen:
            continue
        seen.add(label.lower())
        out.append((label, path))
    return out


def event_sources(mission: Path | None) -> list[tuple[str, Path, str]]:
    """所有生效的事件文件：(展示名, 路径, 文本)。

    顺序：db/events.xml → 经济核心已登记 events → 托管事件文件（即使还没登记）。
    """
    if mission is None:
        return []
    mission = Path(mission)
    out: list[tuple[str, Path, str]] = []
    seen: set[str] = set()

    def _key(p: Path) -> str:
        try:
            return str(p.resolve()).lower()
        except OSError:
            return str(p).lower()

    def add(label: str, p: Path) -> None:
        if not p.is_file():
            return
        k = _key(p)
        if k in seen:
            return
        info = _event_file_info(p)
        if info is None:
            return
        seen.add(k)
        out.append((label, p, info[0]))

    add(f"db/{EVENTS_FILE}", mission / "db" / EVENTS_FILE)
    for label, p in registered_event_files(mission):
        add(label, p)
    mp = managed_events_path(mission)
    add(_rel(mission, mp), mp)
    return out


def all_event_names(mission: Path | None) -> set[str]:
    names: set[str] = set()
    for _label, _p, text in event_sources(mission):
        info = _event_file_info(_p)
        names |= (info[1] if info is not None else parse_event_names(text))
    return names


def coord_groups(mission: Path | None) -> dict[str, list[PosPick]]:
    if mission is None:
        return {}
    p = Path(mission) / COORDS_FILE
    if not p.is_file():
        return {}
    return _coord_groups_file(p)


def spawn_type_sources(mission: Path | None) -> list[SpawnSource]:
    """所有生效的 spawnabletypes 来源：根 cfg、db/spawnabletypes、已登记文件、托管文件。"""
    if mission is None:
        return []
    mission = Path(mission)
    entries: dict[str, SpawnSource] = {}

    def _key(p: Path) -> str:
        try:
            return str(p.resolve()).lower()
        except OSError:
            return str(p).lower()

    def add(p: Path, label: str, ours: bool) -> None:
        if not p.is_file():
            return
        k = _key(p)
        if k in entries:
            if ours:
                entries[k].ours = True
            return
        types = _spawn_types_file(p)
        entries[k] = SpawnSource(label=label, path=p, ours=ours, types=types)

    add(mission / SPAWN_LEGACY, SPAWN_LEGACY, False)
    add(mission / "db" / SPAWN_FILE, f"db/{SPAWN_FILE}", False)
    our_p = managed_spawn_path(mission)
    our_k = _key(our_p)
    for label, p in registered_spawn_files(mission):
        add(p, label, _key(p) == our_k)
    add(our_p, _rel(mission, our_p), True)
    return list(entries.values())


def spawn_type_index(mission: Path | None) -> tuple[list[SpawnSource], dict[str, tuple[SpawnSource, list[AttachPick]]]]:
    sources = spawn_type_sources(mission)
    index: dict[str, tuple[SpawnSource, list[AttachPick]]] = {}
    for src in sources:
        for cls, rows in src.types.items():
            index[cls] = (src, rows)
    return sources, index


def vehicle_suggestions_all(mission: Path | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    files = event_sources(mission)
    for _label, p, text in files:
        info = _event_file_info(p)
        children = info[2] if info is not None else parse_event_children(text)
        for ev, kids in children.items():
            if not ev.lower().startswith("vehicle"):
                continue
            for c in kids:
                if c not in seen:
                    seen.add(c)
                    out.append(c)
    for _label, p, text in files:
        info = _event_file_info(p)
        children = info[2] if info is not None else parse_event_children(text)
        for ev, kids in children.items():
            if not looks_like_vehicle([ev]):
                continue
            for c in kids:
                if c not in seen:
                    seen.add(c)
                    out.append(c)
    return out


def item_suggestions_all(mission: Path | None) -> list[str]:
    sources = spawn_type_sources(mission)
    merged: dict[str, list[AttachPick]] = {}
    for src in sources:
        for cls, rows in src.types.items():
            merged.setdefault(cls, []).extend(rows)
    return spawn_item_suggestions(merged)


# ------------------------------------------------------------------ manifest（整合事件内部索引）
def bundle_name_of(bundle: dict) -> str:
    """整合事件（载具事件表一行）的名字：优先 name；旧记录没有就从事件 / 配件文件名推导。"""
    nm = str(bundle.get("name") or "").strip()
    if nm:
        return nm
    for key in ("event_file", "spawn_file"):
        raw = str(bundle.get(key) or "").replace("\\", "/").strip()
        if not raw:
            continue
        stem = Path(raw).stem
        low = stem.lower()
        for suf in ("_events", "-events", "_spawnabletypes", "-spawnabletypes"):
            if low.endswith(suf) and len(stem) > len(suf):
                stem = stem[:-len(suf)]
                break
        if stem:
            return stem
    return ""


def load_manifest(mission: Path | None) -> dict:
    """读取 BM_vehicle_events.json；缺失 / 损坏时返回空结构。"""
    empty = {"version": MANIFEST_VERSION, "bundles": []}
    if mission is None:
        return empty
    p = _manifest_path(Path(mission))
    if not p.is_file():
        return empty
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return empty
    if not isinstance(data, dict) or not isinstance(data.get("bundles"), list):
        return empty
    data.setdefault("version", MANIFEST_VERSION)
    data["bundles"] = [b for b in data["bundles"]
                       if isinstance(b, dict) and (b.get("event_file") or b.get("name"))]
    return data


def save_manifest(mission: Path, data: dict) -> bool:
    try:
        p = _manifest_path(Path(mission))
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(p)
        return True
    except OSError:
        return False


def upsert_bundle(
    mission: Path | None, *,
    name: str | None = None,
    event_file: str | None = None,
    spawn_file: str | None = None,
    events: list[str] | None = None,
    source: str = "",
) -> dict | None:
    """把一条整合事件（组名 + 成员事件 + 关联文件）写进 manifest。

    * 给 name → 按整合事件名找同一条（没有就新建），旧记录缺 name 时补上；
    * 不给 name（旧接口）→ 按事件文件 event_file 找；
    * events 取并集合并；新记录同时记下首个事件文件 / 配件文件方便溯源。
    """
    if mission is None or not Path(mission).is_dir():
        return None
    mission = Path(mission)
    event_file = (event_file or "").replace("\\", "/").strip() or None
    name = (name or "").strip() or None
    if not name and not event_file:
        return None
    data = load_manifest(mission)
    bundles: list[dict] = data["bundles"]
    if name is not None:
        low = name.lower()
        b = next((x for x in bundles if bundle_name_of(x).lower() == low), None)
    else:
        b = next((x for x in bundles
                  if str(x.get("event_file", "")).replace("\\", "/").lower()
                  == event_file.lower()), None)  # type: ignore[union-attr]
    if b is None:
        b = {
            "name": name or "",
            "event_file": event_file or "",
            "spawn_file": "",
            "events": [],
            "source": source or "",
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        bundles.append(b)
    elif name is not None and not str(b.get("name") or "").strip():
        b["name"] = name
    if event_file is not None and not str(b.get("event_file") or "").strip():
        b["event_file"] = event_file
    if spawn_file is not None:
        b["spawn_file"] = (spawn_file or "").replace("\\", "/").strip()
    if events is not None:
        merged: list[str] = [str(x) for x in (b.get("events") or []) if x]
        for e in events:
            s = str(e)
            if s and s not in merged:
                merged.append(s)
        b["events"] = merged
    if source:
        b["source"] = source
    if not b.get("events") and event_file:
        p = mission / event_file
        if p.is_file():
            try:
                text, _, _ = _read(p)
                b["events"] = list(parse_event_children(text).keys())
            except (OSError, UnicodeDecodeError):
                pass
    save_manifest(mission, data)
    return b


def remove_bundle(mission: Path | None, event_file: str = "", *,
                  name: str | None = None) -> bool:
    """从 manifest 里移除一条整合事件（按 name，或按事件文件 event_file 旧接口）。"""
    if mission is None:
        return False
    mission = Path(mission)
    want_file = (event_file or "").replace("\\", "/").lower()
    want_name = (name or "").strip().lower()
    if not want_file and not want_name:
        return False
    data = load_manifest(mission)
    before = len(data["bundles"])
    if want_name:
        data["bundles"] = [b for b in data["bundles"]
                           if bundle_name_of(b).lower() != want_name]
    else:
        data["bundles"] = [b for b in data["bundles"]
                           if str(b.get("event_file", "")).replace("\\", "/").lower() != want_file]
    if len(data["bundles"]) == before:
        return False
    return save_manifest(mission, data)


# ------------------------------------------------------------------ 事件记录 / 完整度状态
def _bundle_events_from_text(
    text: str,
    groups: dict[str, list[PosPick]],
    tindex: dict[str, tuple[SpawnSource, list[AttachPick]]],
) -> list[BundleEvent]:
    """解析 events 文本里每个 <event> 的坐标 / 配件状态（不读写盘）。"""
    out: list[BundleEvent] = []
    for ev_name, children in parse_event_children(text).items():
        vehs: list[str] = []
        for c in children:
            if c not in vehs:
                vehs.append(c)
        pts = groups.get(ev_name)
        if pts is None:
            coord_state, coord_count = "missing", 0
        elif not pts:
            coord_state, coord_count = "empty", 0
        else:
            coord_state, coord_count = "ok", len(pts)
        missing = [v for v in vehs if v not in tindex]
        if not vehs:
            attach_state = "na"
        elif missing:
            attach_state = "missing"
        else:
            attach_state = "ok"
        out.append(BundleEvent(
            name=ev_name, vehicles=vehs, coord_count=coord_count,
            coord_state=coord_state, missing_vehicles=missing,
            attach_state=attach_state))
    return out


def installed_events(mission: Path | None) -> list[InstalledEvent]:
    """manifest.bundles（载具事件表）里各整合事件登记的成员事件 + 缺坐标 / 缺配件状态。

    只统计内部索引里记录的成员事件；原版 db/events.xml 与其它未关联的事件不进列表。
    """
    if mission is None or not Path(mission).is_dir():
        return []
    mission = Path(mission)
    data = load_manifest(mission)
    names: list[str] = []
    for b in data["bundles"]:
        for e in (b.get("events") or []):
            s = str(e)
            if s and s not in names:
                names.append(s)
    if not names:
        return []
    defs = event_defs(mission)
    groups = coord_groups(mission)
    _sources, tindex = spawn_type_index(mission)
    out: list[InstalledEvent] = []
    for nm in names:
        hit = defs.get(nm)
        if hit is None:
            continue
        label, _origin, d = hit
        ev = _bundle_event_status(nm, d, groups, tindex)
        out.append(InstalledEvent(
            name=nm, file_label=label, file_path=mission / label,
            vehicles=list(ev.vehicles), coord_count=ev.coord_count,
            coord_state=ev.coord_state, missing_vehicles=list(ev.missing_vehicles),
            attach_state=ev.attach_state))
    return out


def _bundle_event_status(name: str, d: EventDraft | None,
                         groups: dict[str, list[PosPick]],
                         tindex: dict[str, tuple[SpawnSource, list[AttachPick]]]) -> BundleEvent:
    """单个成员事件的坐标 / 配件状态（d 为 None 表示事件定义缺失）。"""
    vehs: list[str] = []
    for v in (d.vehicles if d is not None else []):
        cls = (v.cls or "").strip()
        if cls and cls not in vehs:
            vehs.append(cls)
    pts = groups.get(name)
    if pts is None:
        coord_state, coord_count = "missing", 0
    elif not pts:
        coord_state, coord_count = "empty", 0
    else:
        coord_state, coord_count = "ok", len(pts)
    missing = [v for v in vehs if v not in tindex]
    if not vehs:
        attach_state = "na"
    elif missing:
        attach_state = "missing"
    else:
        attach_state = "ok"
    return BundleEvent(name=name, vehicles=vehs, coord_count=coord_count,
                       coord_state=coord_state, missing_vehicles=missing,
                       attach_state=attach_state)


def bundle_status(mission: Path | None, bundle: dict, *,
                  defs: dict | None = None,
                  groups: dict[str, list[PosPick]] | None = None,
                  tindex: dict | None = None) -> BundleStatus:
    """计算一条整合事件（组）的完整度：按成员事件逐个查坐标 / 配件。

    可选传入已算好的 defs / groups / tindex（批量算多条整合事件时避免重复取）；
    不传则自己取（解析结果有文件级缓存）。"""
    mission = Path(mission) if mission else None
    ev_file = str(bundle.get("event_file", "")).replace("\\", "/")
    st = BundleStatus(
        event_file=ev_file,
        spawn_file=str(bundle.get("spawn_file", "") or "").replace("\\", "/"),
        source=str(bundle.get("source", "") or ""),
        created=str(bundle.get("created", "") or ""),
    )
    if mission is None or not mission.is_dir():
        st.exists, st.problem = False, "地图目录不存在"
        return st
    names = [str(x) for x in (bundle.get("events") or []) if x]
    if defs is None:
        defs = event_defs(mission)
    if names and groups is None:
        groups = coord_groups(mission)
    if names and tindex is None:
        _sources, tindex = spawn_type_index(mission)
    if not names:
        # 旧记录没有成员事件名：从它的事件文件里解析
        p = mission / ev_file if ev_file else None
        if p is None or not p.is_file():
            st.exists, st.problem = False, "事件文件不在磁盘上（可能已移除）"
            return st
        try:
            text, _, _ = _read(p)
        except (OSError, UnicodeDecodeError) as exc:
            st.exists, st.problem = False, f"读取事件文件失败：{exc}"
            return st
        defs_in_file = {x.name: x for x in parse_event_defs(text)}
        for nm in parse_event_children(text).keys():
            st.events.append(_bundle_event_status(nm, defs_in_file.get(nm), groups, tindex))
        st.exists = True
        return st
    found = False
    for nm in names:
        hit = defs.get(nm)
        if hit is not None:
            found = True
        st.events.append(_bundle_event_status(nm, hit[2] if hit else None, groups, tindex))
    if not found:
        st.exists, st.problem = False, "成员事件都不在事件文件里（可能已移除）"
        return st
    st.exists = True
    return st


def installed_bundles(mission: Path | None) -> list[BundleStatus]:
    data = load_manifest(mission)
    return [bundle_status(mission, b) for b in data["bundles"]]


def bundled_event_files(mission: Path | None) -> set[str]:
    data = load_manifest(mission)
    return {str(b.get("event_file", "")).replace("\\", "/").lower()
            for b in data["bundles"]}


def managed_events(mission: Path | None) -> list[InstalledEvent]:
    """本工具新建的托管事件文件（BM_vehicle_events.xml）里的事件（新建流程的配件 / 坐标页读取）。"""
    if mission is None or not Path(mission).is_dir():
        return []
    mission = Path(mission)
    p = managed_events_path(mission)
    if not p.is_file():
        return []
    info = _event_file_info(p)
    if info is None:
        return []
    groups = coord_groups(mission)
    _sources, tindex = spawn_type_index(mission)
    label = _rel(mission, p)
    out: list[InstalledEvent] = []
    for ev_name, children in info[2].items():
        vehs: list[str] = []
        for c in children:
            if c not in vehs:
                vehs.append(c)
        pts = groups.get(ev_name)
        if pts is None:
            coord_state, coord_count = "missing", 0
        elif not pts:
            coord_state, coord_count = "empty", 0
        else:
            coord_state, coord_count = "ok", len(pts)
        missing = [v for v in vehs if v not in tindex]
        if not vehs:
            attach_state = "na"
        elif missing:
            attach_state = "missing"
        else:
            attach_state = "ok"
        out.append(InstalledEvent(
            name=ev_name, file_label=label, file_path=p,
            vehicles=vehs, coord_count=coord_count,
            coord_state=coord_state, missing_vehicles=missing,
            attach_state=attach_state))
    return out


# ------------------------------------------------------------------ 事件表 / 关联导入
@dataclass
class TableEvent:
    """事件表的一行：一个事件 + 它的事件文件 / 坐标 / 配件当前状态。"""
    name: str
    origin: str                      # managed（本工具事件文件）| foreign（其它已登记事件文件）
    file_label: str                  # 事件所在文件（相对地图目录，如 MOD_events/BM_vehicle_events.xml）
    draft: EventDraft
    vehicles: list[str] = field(default_factory=list)
    coord_count: int = 0
    coord_state: str = "missing"     # ok | missing | empty
    missing_vehicles: list[str] = field(default_factory=list)
    attach_state: str = "na"         # ok | missing | na

    @property
    def complete(self) -> bool:
        return self.coord_state == "ok" and self.attach_state in ("ok", "na")


def _resolved_key(p: Path) -> str:
    try:
        return str(p.resolve()).lower()
    except OSError:
        return str(p).lower()


def _foreign_event_files(mission: Path) -> list[tuple[str, Path]]:
    """除托管事件文件外的已登记 events 文件（如「安装经济核心文件」装进来的模组文件）。"""
    managed_key = _resolved_key(managed_events_path(mission))
    out: list[tuple[str, Path]] = []
    for label, p in registered_event_files(mission):
        if _resolved_key(p) == managed_key:
            continue
        out.append((label, p))
    return out


def event_defs(mission: Path | None) -> dict[str, tuple[str, str, EventDraft]]:
    """全部托管 / 其它已登记事件文件里的事件定义：事件名 → (文件 label, origin, 定义)。

    没登记的 db/events.xml 等原版事件不在里面；事件按「托管文件 → 其它已登记文件」优先。
    """
    if mission is None or not Path(mission).is_dir():
        return {}
    mission = Path(mission)
    files: list[tuple[str, str, Path]] = []
    mp = managed_events_path(mission)
    if mp.is_file():
        files.append((_rel(mission, mp), "managed", mp))
    for label, p in _foreign_event_files(mission):
        files.append((label, "foreign", p))
    defs: dict[str, tuple[str, str, EventDraft]] = {}
    for label, origin, fp in files:
        info = _event_file_info(fp)
        if info is None:
            continue
        for d in info[3]:
            if d.name not in defs:
                defs[d.name] = (label, origin, d)
    return defs


def _table_event_from_def(name: str, origin: str, label: str, d: EventDraft,
                          groups: dict[str, list[PosPick]],
                          tindex: dict[str, tuple[SpawnSource, list[AttachPick]]]) -> TableEvent:
    vehs = [v.cls for v in d.vehicles]
    pts = groups.get(name)
    if pts is None:
        cstate, ccount = "missing", 0
    elif not pts:
        cstate, ccount = "empty", 0
    else:
        cstate, ccount = "ok", len(pts)
    missing = [v for v in vehs if v not in tindex]
    if not vehs:
        astate = "na"
    elif missing:
        astate = "missing"
    else:
        astate = "ok"
    return TableEvent(
        name=name, origin=origin, file_label=label, draft=d, vehicles=vehs,
        coord_count=ccount, coord_state=cstate, missing_vehicles=missing,
        attach_state=astate)


def table_events(mission: Path | None) -> list[TableEvent]:
    """（兼容旧接口）按 manifest.table_events 列出事件；新版界面的载具事件表用 manifest.bundles。"""
    if mission is None or not Path(mission).is_dir():
        return []
    mission = Path(mission)
    data = load_manifest(mission)
    names = [str(x) for x in (data.get("table_events") or []) if x]
    if not names:
        return []
    defs = event_defs(mission)
    groups = coord_groups(mission)
    _sources, tindex = spawn_type_index(mission)
    out: list[TableEvent] = []
    for name in names:
        hit = defs.get(name)
        if hit is None:
            continue
        label, origin, d = hit
        out.append(_table_event_from_def(name, origin, label, d, groups, tindex))
    return out


def _update_table_events(mission: Path, add: list[str] | None = None,
                         remove: list[str] | None = None) -> bool:
    """维护 manifest.table_events（载具事件表记录）：只增删本工具保存 / 删除过的事件名。"""
    data = load_manifest(mission)
    before = [str(x) for x in (data.get("table_events") or []) if x]
    cur = list(before)
    rm = {str(x) for x in (remove or [])}
    if rm:
        cur = [x for x in cur if x not in rm]
    for n in add or []:
        s = str(n)
        if s and s not in cur:
            cur.append(s)
    bundles_changed = False
    if rm:
        for b in data.get("bundles", []) or []:
            evs = [str(x) for x in (b.get("events") or []) if x]
            ne = [x for x in evs if x not in rm]
            if ne != evs:
                b["events"] = ne
                bundles_changed = True
    if cur == before and not bundles_changed:
        if not cur or "table_events" in data:
            return True
    if not cur and not data.get("bundles"):
        if "table_events" in data and before:
            data["table_events"] = []
            return save_manifest(mission, data)
        return True
    data["table_events"] = cur
    return save_manifest(mission, data)


def import_event_defs(text: str) -> tuple[list[EventDraft], int]:
    """关联导入：从事件文件文本里取载具事件定义，返回 (定义列表, 跳过的非载具事件数)。"""
    out: list[EventDraft] = []
    skipped = 0
    for d in parse_event_defs(text):
        vehs = [v.cls for v in d.vehicles]
        if looks_like_vehicle([d.name]) or looks_like_vehicle(vehs):
            out.append(d)
        else:
            skipped += 1
    return out, skipped


def import_coord_groups(text: str, keep: set[str] | None = None) -> dict[str, list[PosPick]]:
    """关联导入：从坐标文件取载具事件的坐标分组。

    keep 给定时（已同时选了事件文件）只留这些事件名对应的分组；
    否则按「像载具事件」筛（排除 Static* / Infected* / Animal* 等非载具分组）。
    """
    out: dict[str, list[PosPick]] = {}
    for name, pts in parse_coord_groups(text).items():
        if keep is not None:
            if name in keep:
                out[name] = list(pts)
            continue
        low = name.lower()
        if low.startswith(("static", "infected", "animal")):
            continue
        if looks_like_vehicle([name]):
            out[name] = list(pts)
    return out


def _cut_block(text: str, start: int, end: int) -> str:
    """把 [start, end) 的 XML 块连同它独占的整行 / 换行剪掉；紧贴在上面的「事件：…」注释一并剪掉。"""
    ls = text.rfind("\n", 0, start) + 1
    cut_from = start
    if text[ls:start].strip() == "":
        cut_from = ls
        if ls > 0:
            prev_ls = text.rfind("\n", 0, ls - 1) + 1
            prev_line = text[prev_ls:ls]
            if _ENTRY_COMMENT_RE.match(prev_line.rstrip("\r")):
                cut_from = prev_ls
    if end < len(text) and text[end] == "\n":
        end += 1
    return text[:cut_from] + text[end:]


def _replace_event_block(text: str, draft: EventDraft, ind0: str, unit: str) -> str | None:
    """把 text 里同名 <event> 块整块换成 draft（保留原缩进）；找不到返回 None。"""
    span = _find_event_span(text, draft.name)
    if span is None:
        return None
    start, end, _selfclose = span
    ls = text.rfind("\n", 0, start) + 1
    lead = text[ls:start]
    if lead.strip() == "":
        block_start, block_indent = ls, lead
    else:
        block_start, block_indent = start, ind0
    block = build_event_block(draft, block_indent, unit)
    return text[:block_start] + block + text[end:]


def plan_upsert_events(mission: Path | str | None, drafts: list[EventDraft],
                       source: str = "载具事件", bundle_name: str | None = None) -> Plan:
    """保存事件：托管的写 BM_vehicle_events.xml，别处已登记的同名事件就地更新（不重复建）。

    * 托管事件文件里已有同名事件 → 原地更新该事件块；
    * 其它已登记事件文件里有同名事件 → 更新那个文件里的块（不重复新建同名事件）；
    * 哪都没有 → 追加到托管事件文件并登记进 cfgeconomycore.xml；
    * bundle_name 给定 → 把这些事件并进同一条整合事件（载具事件表的一行）。
    """
    plan = Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    if not (mission / "db" / EVENTS_FILE).is_file():
        plan.errors.append(f"缺少 db/{EVENTS_FILE}（经济核心事件文件）")
        return plan
    if not drafts:
        plan.errors.append("至少添加 1 个载具事件（填写事件名并添加载具）")
        return plan

    errs: list[str] = []
    cleaned: list[EventDraft] = []
    seen: set[str] = set()
    for i, d in enumerate(drafts, 1):
        name = (d.name or "").strip()
        tag = f"事件「{name}」" if name else f"第 {i} 个事件"
        if not name:
            errs.append(f"第 {i} 个事件：事件名不能为空")
        elif not NAME_RE.match(name):
            errs.append(f"{tag}：事件名只能用字母、数字、下划线，且不能以数字开头（例如 VehicleMyVan）")
        elif name in seen:
            errs.append(f"事件名「{name}」重复添加了，请合并或改名")
        if name:
            seen.add(name)
        cleaned.append(_check_event_draft(d, tag, errs))
    if errs:
        plan.errors = errs
        return plan

    managed_path = managed_events_path(mission)
    managed_label = f"{managed_path.parent.name}/{MANAGED_EVENTS_FILE}"
    if managed_path.is_file():
        try:
            managed_text, m_enc, m_nl = _read(managed_path)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {managed_label} 失败：{exc}")
            return plan
        if "</events>" not in managed_text:
            plan.errors.append(f"{managed_label} 里找不到 </events> 结束标签，文件可能不完整")
            return plan
        managed_exists = True
    else:
        managed_text, m_enc, m_nl, managed_exists = CFG_EVENTS, "utf-8", "\n", False
    managed_names = parse_event_names(managed_text)

    foreign: dict[str, Path] = {}
    foreign_texts: dict[str, tuple[str, str, str]] = {}
    foreign_owner: dict[str, str] = {}
    for label, fp in _foreign_event_files(mission):
        foreign[label] = fp
        try:
            ftext, fenc, fnl = _read(fp)
        except (OSError, UnicodeDecodeError):
            continue
        foreign_texts[label] = (ftext, fenc, fnl)
        for n in parse_event_names(ftext):
            foreign_owner.setdefault(n, label)

    new_managed = managed_text
    managed_changed = False
    foreign_new: dict[str, str] = {}
    foreign_old: dict[str, str] = {}
    written_by_file: dict[str, list[str]] = {}

    for d in cleaned:
        if d.name in managed_names:
            ind0, unit = _indent_events(new_managed)
            replaced = _replace_event_block(new_managed, d, ind0, unit)
            if replaced is None or replaced == new_managed:
                continue
            new_managed = replaced
            managed_changed = True
            written_by_file.setdefault(managed_label, []).append(d.name)
        elif d.name in foreign_owner:
            label = foreign_owner[d.name]
            if label not in foreign_texts:
                continue
            ftext, _fenc, _fnl = foreign_texts[label]
            if label not in foreign_old:
                foreign_old[label] = ftext
                foreign_new[label] = ftext
            work = foreign_new[label]
            ind0, unit = _indent_events(work)
            replaced = _replace_event_block(work, d, ind0, unit)
            if replaced is None or replaced == work:
                continue
            foreign_new[label] = replaced
            written_by_file.setdefault(label, []).append(d.name)
        else:
            ind0, unit = _indent_events(new_managed)
            block = build_event_block(d, ind0, unit)
            new_managed = _insert_block(new_managed, "</events>", block, managed_label)
            managed_changed = True
            written_by_file.setdefault(managed_label, []).append(d.name)

    if not written_by_file:
        plan.notes.append("事件没有变化，无需写入")
        plan.ok = not plan.errors
        return plan

    group_name = str(bundle_name or "").strip()
    if managed_changed and new_managed != managed_text:
        # 事件文件开头写一行总览注释（只列本软件写入 / 管理的事件名）
        own = ordered_event_names(new_managed)
        hdr = event_comment(own, "载具事件", group=group_name)
        new_managed = apply_header_comment(new_managed, hdr)
        plan.edits.append(PlannedEdit(
            kind="events", path=managed_path, label=managed_label,
            old_text=managed_text, new_text=new_managed, encoding=m_enc, newline=m_nl,
            exists=managed_exists, creates_file=not managed_exists,
            summary="写入载具事件：" + "、".join(written_by_file.get(managed_label, [])[:6])))
        ce_edit, ce_err = _register_ce_edit(mission, managed_path.parent.name,
                                            MANAGED_EVENTS_FILE, "events", comment=hdr)
        if ce_err:
            plan.errors.append(ce_err)
        if ce_edit is not None:
            plan.edits.append(ce_edit)

    for label, ntext in foreign_new.items():
        otext = foreign_old[label]
        if ntext == otext:
            continue
        own = our_file_event_names(mission, label, ntext, extra=written_by_file.get(label))
        hdr = event_comment(own, "载具事件", group=group_name)
        ntext = apply_header_comment(ntext, hdr)
        if ntext == otext:
            continue
        foreign_new[label] = ntext
        ftext, fenc, fnl = foreign_texts[label]
        plan.edits.append(PlannedEdit(
            kind="events", path=foreign[label], label=label, old_text=otext, new_text=ntext,
            encoding=fenc, newline=fnl, exists=True, creates_file=False,
            summary="更新已登记事件文件里的事件：" + "、".join(written_by_file.get(label, [])[:6])))
        plan.notes.append(f"事件原本登记在 {label}，保存是就地更新该文件（自动备份），不会重复新建同名事件")

    add_names: list[str] = []
    for names in written_by_file.values():
        for n in names:
            if n not in add_names:
                add_names.append(n)
    if bundle_name and str(bundle_name).strip():
        plan.bundles.append({
            "name": str(bundle_name).strip(),
            "event_file": next(iter(written_by_file)),
            "events": add_names,
            "source": source or "载具事件",
        })
    else:
        for label, names in written_by_file.items():
            plan.bundles.append({"event_file": label, "events": names, "source": source or "载具事件"})
    if not plan.errors:
        plan.notes.append("重启服务器后生效；接着把配件概率和生成坐标补齐")
    plan.ok = not plan.errors
    return plan


def plan_delete_events(mission: Path | str | None, names: list[str],
                       bundle_name: str | None = None) -> Plan:
    """删除一个或多个事件：从所在事件文件剪掉同名 <event> 块，并剪掉 cfgeventspawns.xml 同名坐标分组。

    每个文件只生成一条 edit（整份文本算好再写）；bundle_name 给定 → apply 成功后把这条
    整合事件从 manifest 内部索引里移除。
    """
    plan = Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    want: list[str] = []
    for n in names or []:
        s = (str(n) or "").strip()
        if s and s not in want:
            want.append(s)
    if not want:
        plan.errors.append("事件名不能为空")
        return plan

    remaining = list(want)
    candidates: list[tuple[str, Path]] = []
    mp = managed_events_path(mission)
    if mp.is_file():
        candidates.append((f"{mp.parent.name}/{MANAGED_EVENTS_FILE}", mp))
    candidates.extend(_foreign_event_files(mission))
    for label, fp in candidates:
        if not remaining:
            break
        try:
            old_text, enc, nl = _read(fp)
        except (OSError, UnicodeDecodeError):
            continue
        work = old_text
        removed: list[str] = []
        for name in list(remaining):
            if name not in parse_event_names(work):
                continue
            span = _find_event_span(work, name)
            if span is None:
                continue
            nxt = _cut_block(work, span[0], span[1])
            if nxt == work:
                continue
            work = nxt
            removed.append(name)
        if not removed:
            continue
        # 刷新文件开头的总览注释：只保留仍在本软件清单里的事件名，删空了就去掉注释行
        own = (ordered_event_names(work) if fp == mp
               else our_file_event_names(mission, label, work))
        work = apply_header_comment(work, event_comment(own, "载具事件"))
        plan.edits.append(PlannedEdit(
            kind="events", path=fp, label=label, old_text=old_text, new_text=work,
            encoding=enc, newline=nl, exists=True, creates_file=False,
            summary=(f"删除事件「{removed[0]}」" if len(removed) == 1
                     else f"删除 {len(removed)} 个事件：" + "、".join(removed[:6]))))
        remaining = [x for x in remaining if x not in removed]
    if len(remaining) == len(want):
        if not (bundle_name and str(bundle_name).strip()):
            show = "」「".join(want[:3]) + ("…" if len(want) > 3 else "")
            plan.errors.append(f"事件「{show}」不在任何已登记的事件文件里（可能已经删除了）")
            return plan
        plan.notes.append("事件文件里找不到这些事件（可能已手动删除），只清理坐标分组 / 内部索引")

    cpath = mission / COORDS_FILE
    if cpath.is_file():
        try:
            ctext, cenc, cnl = _read(cpath)
        except (OSError, UnicodeDecodeError):
            ctext = ""
        if ctext:
            work = ctext
            cut: list[str] = []
            for name in want:
                span = _find_event_span(work, name)
                if span is None:
                    continue
                nxt = _cut_block(work, span[0], span[1])
                if nxt != work:
                    work = nxt
                    cut.append(name)
            if cut:
                plan.edits.append(PlannedEdit(
                    kind="coords", path=cpath, label=COORDS_FILE, old_text=ctext,
                    new_text=work, encoding=cenc, newline=cnl, exists=True,
                    creates_file=False,
                    summary=(f"删除事件「{cut[0]}」的坐标分组" if len(cut) == 1
                             else f"删除 {len(cut)} 个事件的坐标分组")))
    if bundle_name and str(bundle_name).strip():
        plan.remove_bundle = str(bundle_name).strip()
    plan.ok = True
    return plan


def plan_delete_event(mission: Path | str | None, name: str) -> Plan:
    """删除单个事件（plan_delete_events 单个版；旧接口）。"""
    return plan_delete_events(mission, [name])


# ------------------------------------------------------------------ 校验与文本生成
def _clean_positions(items: list[PosPick], label: str, errs: list[str]) -> list[PosPick]:
    out: list[PosPick] = []
    for i, p in enumerate(items, 1):
        xs, zs, as_ = (p.x or "").strip(), (p.z or "").strip(), (p.a or "").strip()
        if not xs and not zs and not as_:
            continue
        if not xs or not zs:
            errs.append(f"{label}第 {i} 个坐标：X 和 Z 都要填")
            continue
        try:
            ok = bool(_NUM_RE.match(xs) and _NUM_RE.match(zs)
                      and math.isfinite(float(xs)) and math.isfinite(float(zs)))
        except ValueError:
            ok = False
        if not ok:
            errs.append(f"{label}第 {i} 个坐标：X / Z 必须是数字（当前 {xs} , {zs}）")
            continue
        if as_:
            try:
                ok_a = bool(_NUM_RE.match(as_) and math.isfinite(float(as_)))
            except ValueError:
                ok_a = False
            if not ok_a:
                errs.append(f"{label}第 {i} 个坐标：朝向必须是数字（当前 {as_}）")
                continue
        else:
            as_ = "0"
        out.append(PosPick(xs, zs, as_))
    return out


def _check_event_draft(d: EventDraft, tag: str, errs: list[str]) -> EventDraft:
    """校验单个事件的数量 / 载具列表，返回规范化的 EventDraft（名字只去空白）。"""
    nominal, mn, mx = int(d.nominal), int(d.mn), int(d.mx)
    if nominal < 0 or mn < 0 or mx < 0:
        errs.append(f"{tag}：事件数量不能为负数")
    if mn > mx:
        errs.append(f"{tag}：最少数量不能大于最多数量（当前 {mn} > {mx}）")
    vehicles: list[VehiclePick] = []
    vseen: set[str] = set()
    has_cls = False
    for j, v in enumerate(d.vehicles, 1):
        cls = (v.cls or "").strip()
        if not cls:
            continue
        has_cls = True
        if not NAME_RE.match(cls):
            errs.append(f"{tag} 第 {j} 辆载具：类名「{cls}」不合法（只能用字母、数字、下划线）")
            continue
        if cls in vseen:
            errs.append(f"{tag}：载具「{cls}」重复添加了")
            continue
        vseen.add(cls)
        vmn, vmx = int(v.mn), int(v.mx)
        if vmn < 0 or vmx < 0:
            errs.append(f"{tag} 载具「{cls}」：数量不能为负数")
        if vmn > vmx:
            errs.append(f"{tag} 载具「{cls}」：最少数量不能大于最多数量（{vmn} > {vmx}）")
        vehicles.append(VehiclePick(cls, max(0, vmn), max(0, vmx)))
    if not vehicles and not has_cls:
        errs.append(f"{tag}：至少要添加 1 辆载具（填写车辆类名）")
    return EventDraft(name=(d.name or "").strip(), vehicles=vehicles,
                      nominal=max(0, nominal), mn=max(0, mn), mx=max(0, mx))


def clean_event_drafts(mission: Path | None, drafts: list[EventDraft]) -> tuple[list[EventDraft], list[str]]:
    errs: list[str] = []
    if not drafts:
        return [], ["至少添加 1 个载具事件（填写事件名并添加载具）"]
    existing = all_event_names(mission)
    seen: set[str] = set()
    cleaned: list[EventDraft] = []
    for i, d in enumerate(drafts, 1):
        name = (d.name or "").strip()
        tag = f"事件「{name}」" if name else f"第 {i} 个事件"
        if not name:
            errs.append(f"第 {i} 个事件：事件名不能为空")
        elif not NAME_RE.match(name):
            errs.append(f"{tag}：事件名只能用字母、数字、下划线，且不能以数字开头（例如 VehicleMyVan）")
        else:
            if name in existing:
                errs.append(f"事件名「{name}」在现有事件文件里已存在，请换一个名字")
            if name in seen:
                errs.append(f"事件名「{name}」重复添加了，请合并或改名")
            seen.add(name)
        cleaned.append(_check_event_draft(d, tag, errs))
    return cleaned, errs


def _clean_attach_entries(entries: list[VehicleAttachDraft]) -> tuple[list[VehicleAttachDraft], list[str]]:
    errs: list[str] = []
    out: list[VehicleAttachDraft] = []
    if not entries:
        return [], ["还没有填写任何配件配置"]
    seen: set[str] = set()
    for i, e in enumerate(entries, 1):
        cls = (e.cls or "").strip()
        if not cls:
            errs.append(f"第 {i} 辆载具：类名不能为空")
            continue
        if not NAME_RE.match(cls):
            errs.append(f"载具类名「{cls}」不合法（只能用字母、数字、下划线）")
            continue
        if cls in seen:
            errs.append(f"载具「{cls}」重复配置了")
            continue
        seen.add(cls)
        rows: list[AttachPick] = []
        for j, r in enumerate(e.rows, 1):
            item = (r.item or "").strip()
            if not item:
                continue
            if not NAME_RE.match(item):
                errs.append(f"载具「{cls}」第 {j} 行配件：物品类名「{item}」不合法")
                continue
            try:
                chance = float(r.chance)
            except (TypeError, ValueError):
                chance = -1.0
            if not math.isfinite(chance) or chance < 0 or chance > 100:
                errs.append(f"载具「{cls}」第 {j} 行配件「{item}」：概率要在 0~100 之间")
                chance = 100.0
            cnt = int(r.count)
            if cnt < 1 or cnt > 50:
                errs.append(f"载具「{cls}」第 {j} 行配件「{item}」：数量要在 1~50 之间")
                cnt = max(1, min(50, cnt))
            rows.append(AttachPick(item, chance, cnt))
        if not rows:
            errs.append(f"载具「{cls}」没有填写任何配件行（至少填 1 个配件类名）")
            continue
        out.append(VehicleAttachDraft(cls, rows))
    return out, errs


def build_event_block(spec: EventDraft, ind0: str, unit: str) -> str:
    u = unit
    d = EVENT_DEFAULTS
    lines = [
        f'{ind0}<event name="{_xml_attr(spec.name)}">',
        f"{ind0}{u}<nominal>{spec.nominal}</nominal>",
        f"{ind0}{u}<min>{spec.mn}</min>",
        f"{ind0}{u}<max>{spec.mx}</max>",
        f"{ind0}{u}<lifetime>{d['lifetime']}</lifetime>",
        f"{ind0}{u}<restock>{d['restock']}</restock>",
        f"{ind0}{u}<saferadius>{d['saferadius']}</saferadius>",
        f"{ind0}{u}<distanceradius>{d['distanceradius']}</distanceradius>",
        f"{ind0}{u}<cleanupradius>{d['cleanupradius']}</cleanupradius>",
        f"{ind0}{u}<flags {d['flags']}/>",
        f"{ind0}{u}<position>{d['position']}</position>",
        f"{ind0}{u}<limit>{d['limit']}</limit>",
        f"{ind0}{u}<active>{d['active']}</active>",
        f"{ind0}{u}<children>",
    ]
    for v in spec.vehicles:
        lines.append(
            f'{ind0}{u}{u}<child lootmax="0" lootmin="0" max="{v.mx}" min="{v.mn}" '
            f'type="{_xml_attr(v.cls)}"/>')
    lines += [f"{ind0}{u}</children>", f"{ind0}</event>"]
    return "\n".join(lines)


def build_spawn_type_block(cls: str, rows: list[AttachPick], ind0: str, unit: str) -> str:
    u = unit
    lines = [f'{ind0}<type name="{_xml_attr(cls)}">']
    for r in rows:
        ch = _fmt_chance(r.chance)
        for _ in range(max(1, int(r.count))):
            lines.append(f'{ind0}{u}<attachments chance="1">')
            lines.append(f'{ind0}{u}{u}<item name="{_xml_attr(r.item)}" chance="{ch}" />')
            lines.append(f"{ind0}{u}</attachments>")
    lines.append(f"{ind0}</type>")
    return "\n".join(lines)


def _build_spawn_file(types: dict[str, list[AttachPick]]) -> str:
    lines = [XML_DECL, "<spawnabletypes>"]
    for cls, rows in types.items():
        if not rows:
            continue
        lines.append(build_spawn_type_block(cls, rows, "\t", "\t"))
    lines.append("</spawnabletypes>")
    return "\n".join(lines) + "\n"


def _build_coords_block(name: str, positions: list[PosPick], ind0: str, unit: str) -> str:
    lines = [f'{ind0}<event name="{_xml_attr(name)}">']
    for p in positions:
        lines.append(f'{ind0}{unit}<pos x="{_xml_attr(p.x)}" z="{_xml_attr(p.z)}" '
                     f'a="{_xml_attr(p.a)}" />')
    lines.append(f"{ind0}</event>")
    return "\n".join(lines)


def _find_event_span(text: str, name: str) -> tuple[int, int, bool] | None:
    """找 cfgeventspawns 里某个事件的块：(start, end, 是否自闭合)。"""
    for m in re.finditer(r"<event\b([^>]*?)(/?)>", text, re.S):
        a = _attrs(m.group(1))
        if a.get("name") != name:
            continue
        if m.group(2) == "/":
            return m.start(), m.end(), True
        end = text.find("</event>", m.end())
        if end < 0:
            return m.start(), len(text), False
        return m.start(), end + len("</event>"), False
    return None


# ------------------------------------------------------------------ 经济核心登记
def _register_ce_edit(mission: Path, folder: str, fname: str, kind: str,
                      comment: str = "") -> tuple[PlannedEdit | None, str | None]:
    """生成「把 folder/fname (kind) 登记进 cfgeconomycore.xml」的 edit（已登记时返回 None）。

    comment 非空时在那条 <file> 登记上方写一行注释（已有则原地更新，内容不变不写盘）。
    """
    path = mission / CE_CONFIG
    if path.is_file():
        try:
            old, enc, nl = _read(path)
        except (OSError, UnicodeDecodeError) as exc:
            return None, f"读取 {CE_CONFIG} 失败：{exc}"
        if "<economycore" not in old:
            return None, f"{CE_CONFIG} 里找不到 <economycore>，无法登记经济核心"
        doc = ce_doc.CeDoc(old)
        existed = True
    else:
        old, enc, nl = "", "utf-8", "\n"
        doc = ce_doc.CeDoc(ce_doc.CE_BASE)
        existed = False
    changed, msg = doc.add_file(folder, fname, kind, comment=comment)
    if not changed and not comment:
        return None, None
    if comment and doc.set_file_comment(folder, fname, comment) and not changed:
        changed, msg = True, ""
    if not changed:
        return None, None
    new = doc.render()
    if new == old:
        return None, None
    edit = PlannedEdit(
        kind="ce", path=path, label=CE_CONFIG, old_text=old, new_text=new,
        encoding=enc, newline=nl, exists=existed, creates_file=not existed,
        summary=msg or f"登记 {folder}/{fname}（{kind}）")
    return edit, None


# ------------------------------------------------------------------ 规划：新建事件
def plan_add_events(mission: Path | str | None, drafts: list[EventDraft]) -> Plan:
    plan = Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    if not (mission / "db" / EVENTS_FILE).is_file():
        plan.errors.append(f"缺少 db/{EVENTS_FILE}（经济核心事件文件）")
        return plan
    cleaned, errs = clean_event_drafts(mission, drafts)
    if errs:
        plan.errors.extend(errs)
        return plan
    if not cleaned:
        plan.errors.append("至少添加 1 个载具事件")
        return plan

    target = managed_events_path(mission)
    folder = target.parent.name
    label = f"{folder}/{MANAGED_EVENTS_FILE}"
    if target.is_file():
        try:
            old_text, enc, nl = _read(target)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {label} 失败：{exc}")
            return plan
        if "</events>" not in old_text:
            plan.errors.append(f"{label} 里找不到 </events> 结束标签，文件可能不完整")
            return plan
        exists = True
    else:
        old_text, enc, nl, exists = CFG_EVENTS, "utf-8", "\n", False
    ind0, unit = _indent_events(old_text)
    blocks = [build_event_block(d, ind0, unit) for d in cleaned]
    new_text = _insert_block(old_text, "</events>", "\n".join(blocks), label)
    hdr = event_comment(ordered_event_names(new_text), "载具事件")
    new_text = apply_header_comment(new_text, hdr)
    names = "、".join(d.name for d in cleaned[:6]) + ("…" if len(cleaned) > 6 else "")
    plan.edits.append(PlannedEdit(
        kind="events", path=target, label=label, old_text=old_text, new_text=new_text,
        encoding=enc, newline=nl, exists=exists, creates_file=not exists,
        summary=f"追加 {len(cleaned)} 个载具事件：{names}"))

    ce_edit, ce_err = _register_ce_edit(mission, folder, MANAGED_EVENTS_FILE, "events",
                                        comment=hdr)
    if ce_err:
        plan.errors.append(ce_err)
    if ce_edit is not None:
        plan.edits.append(ce_edit)
    if not plan.errors:
        plan.notes.append("写入后需重启服务器生效；fixed 事件还要在「载具生成坐标」页补坐标才会刷出")
        plan.bundles.append({
            "event_file": label,
            "events": [d.name for d in cleaned],
            "source": "添加载具事件",
        })
    plan.ok = not plan.errors
    return plan


# ------------------------------------------------------------------ 规划：配件概率
def _attach_rows_equal(a: list[AttachPick], b: list[AttachPick]) -> bool:
    """比较两组配件行（顺序无关；同 item/chance 合并计数后比较）。"""
    def norm(rows: list[AttachPick]) -> list[tuple[str, float, int]]:
        out: list[tuple[str, float, int]] = []
        idx: dict[tuple[str, float], int] = {}
        for r in rows:
            item = (r.item or "").strip()
            if not item:
                continue
            key = (item, round(float(r.chance), 2))
            if key in idx:
                old = out[idx[key]]
                out[idx[key]] = (old[0], old[1], old[2] + int(r.count))
            else:
                idx[key] = len(out)
                out.append((item, key[1], int(r.count)))
        return sorted(out)
    return norm(a) == norm(b)


def _find_type_span(text: str, name: str) -> tuple[int, int, bool] | None:
    """找 spawnabletypes 里某个 <type name="..."> 块：(start, end, 是否自闭合)。"""
    for m in re.finditer(r"<type\b([^>]*?)(/?)>", text, re.S):
        if _attrs(m.group(1)).get("name") != name:
            continue
        if m.group(2) == "/":
            return m.start(), m.end(), True
        end = text.find("</type>", m.end())
        if end < 0:
            return m.start(), len(text), False
        return m.start(), end + len("</type>"), False
    return None


def _replace_type_block(text: str, cls: str, rows: list[AttachPick]) -> str | None:
    """原地更新某个 <type> 的配件：只替换 <attachments> 部分，<type> 里其它内容与缩进保留。"""
    span = _find_type_span(text, cls)
    if span is None:
        return None
    start, end, self_closing = span
    line_start = text.rfind("\n", 0, start) + 1
    lead = text[line_start:start]
    ind0 = lead if not lead.strip() else ""
    if self_closing:
        old_inner = ""
    else:
        open_end = text.find(">", start) + 1
        old_inner = text[open_end:end - len("</type>")]
    child_ind = ""
    for ln in old_inner.split("\n"):
        if ln.strip():
            l = _leading(ln)
            if l.startswith(ind0) and len(l) > len(ind0):
                child_ind = l
                break
    if not child_ind:
        child_ind = ind0 + "\t"
    unit = child_ind[len(ind0):] if child_ind.startswith(ind0) else "\t"
    item_ind = child_ind + unit

    new_lines: list[str] = []
    for r in rows:
        ch = _fmt_chance(r.chance)
        for _ in range(max(1, int(r.count))):
            new_lines.append(f'{child_ind}<attachments chance="1">')
            new_lines.append(f'{item_ind}<item name="{_xml_attr(r.item)}" chance="{ch}" />')
            new_lines.append(f"{child_ind}</attachments>")

    rest = re.sub(r"[ \t]*<attachments\b[^>]*?(?:/>|>.*?</attachments>)[ \t]*\n?",
                  "", old_inner, flags=re.S)
    rest = rest.strip("\n")
    parts: list[str] = []
    if rest.strip():
        parts.append("\n" + rest.rstrip() + "\n")
    else:
        parts.append("\n")
    if new_lines:
        parts.append("\n".join(new_lines) + "\n")
    new_inner = "".join(parts)
    # 行首缩进已经在 text[:start] 里，这里不再重复加 ind0
    built = f'<type name="{_xml_attr(cls)}">{new_inner}{ind0}</type>'
    return text[:start] + built + text[end:]


def plan_save_attachments(mission: Path | str | None, entries: list[VehicleAttachDraft]) -> Plan:
    """保存配件配置：

    * 还没有配件配置的载具 / 本工具文件里已有的载具 → 写入 MOD_spawnabletypes/BM_vehicle_attachments.xml
      （并登记 cfgeconomycore.xml）；
    * 其它文件里已有配件配置的载具 → 就地更新那个文件里同名 <type> 的 <attachments>（只改配件块，
      其它内容与缩进原样保留，写前自动备份）；配置没变的载具跳过不写。
    """
    plan = Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    cleaned, errs = _clean_attach_entries(entries)
    if errs:
        plan.errors.extend(errs)
        return plan

    _sources, tindex = spawn_type_index(mission)
    target = managed_spawn_path(mission)
    folder = target.parent.name
    label = f"{folder}/{MANAGED_SPAWN_FILE}"
    to_managed: list[VehicleAttachDraft] = []
    to_foreign: dict[str, tuple[SpawnSource, list[VehicleAttachDraft]]] = {}
    for e in cleaned:
        info = tindex.get(e.cls)
        if info is None:
            to_managed.append(e)
            continue
        src, rows = info
        if _attach_rows_equal(rows, e.rows):
            continue
        if src.ours:
            to_managed.append(e)
        else:
            key = str(src.path)
            if key not in to_foreign:
                to_foreign[key] = (src, [])
            to_foreign[key][1].append(e)

    if not to_managed and not to_foreign:
        plan.ok = True
        plan.notes.append("配件配置没有变化，无需写入")
        return plan

    # 1) 本工具配件文件（缺失 / 本工具已配过的载具）
    if to_managed:
        if target.is_file():
            try:
                old_text, enc, nl = _read(target)
            except (OSError, UnicodeDecodeError) as exc:
                plan.errors.append(f"读取 {label} 失败：{exc}")
                return plan
            if "</spawnabletypes>" not in old_text:
                plan.errors.append(f"{label} 里找不到 </spawnabletypes> 结束标签，文件可能不完整")
                return plan
            exists = True
        else:
            old_text, enc, nl, exists = CFG_SPAWN, "utf-8", "\n", False
        types = {k: list(v) for k, v in parse_spawn_types(old_text).items()} if exists else {}
        added = updated = 0
        for e in to_managed:
            if e.cls in types:
                updated += 1
            else:
                added += 1
            types[e.cls] = list(e.rows)
        new_text = _build_spawn_file(types)
        if new_text != old_text:
            plan.edits.append(PlannedEdit(
                kind="spawn", path=target, label=label, old_text=old_text, new_text=new_text,
                encoding=enc, newline=nl, exists=exists, creates_file=not exists,
                summary=f"写入 {len(to_managed)} 辆载具的配件配置（新增 {added} 辆 / 更新 {updated} 辆）"))
            ce_edit, ce_err = _register_ce_edit(mission, folder, MANAGED_SPAWN_FILE, "spawnabletypes")
            if ce_err:
                plan.errors.append(ce_err)
            if ce_edit is not None:
                plan.edits.append(ce_edit)

    # 2) 其它文件里已有配置的载具：就地更新原文件的 <type> 配件块
    for _key, (src, items) in to_foreign.items():
        try:
            old_text, enc, nl = _read(src.path)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {src.label} 失败：{exc}")
            continue
        work = old_text
        done: list[str] = []
        for e in items:
            nxt = _replace_type_block(work, e.cls, e.rows)
            if nxt is None:
                plan.errors.append(f"在 {src.label} 里找不到载具「{e.cls}」的 <type> 块")
                continue
            if nxt != work:
                done.append(e.cls)
            work = nxt
        if done and work != old_text:
            plan.edits.append(PlannedEdit(
                kind="spawn", path=src.path, label=src.label, old_text=old_text, new_text=work,
                encoding=enc, newline=nl, exists=True, creates_file=False,
                summary="原地更新原有配件配置：" + "、".join(done[:6]) +
                        ("…" if len(done) > 6 else "")))

    if plan.errors:
        return plan
    if not plan.edits:
        plan.ok = True
        plan.notes.append("配件配置没有变化，无需写入")
        return plan
    if any(e.path == target for e in plan.edits):
        ev_path = managed_events_path(mission)
        if ev_path.is_file():
            plan.bundles.append({
                "event_file": _rel(mission, ev_path),
                "spawn_file": label,
                "source": "添加载具事件",
            })
    if to_foreign:
        plan.notes.append("已有配置的载具是就地更新它原来所在的文件（只改配件块，写前自动备份）")
    plan.notes.append("重启服务器后生效")
    plan.ok = True
    return plan


# ------------------------------------------------------------------ 规划：生成坐标
def plan_save_coords(mission: Path | str | None, entries: list[CoordDraft]) -> Plan:
    plan = Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    if not entries:
        plan.errors.append("还没有可写入的事件坐标（先给事件添加坐标行）")
        return plan
    known = all_event_names(mission)
    cleaned: list[CoordDraft] = []
    seen: set[str] = set()
    for i, e in enumerate(entries, 1):
        name = (e.name or "").strip()
        if not name:
            plan.errors.append(f"第 {i} 个坐标分组：事件名不能为空")
            continue
        if name in seen:
            plan.errors.append(f"事件「{name}」的坐标重复提交了")
            continue
        seen.add(name)
        if name not in known:
            plan.errors.append(
                f"事件「{name}」不在经济核心事件文件里（先在「载具事件」里新建并写入）")
            continue
        before = len(plan.errors)
        pts = _clean_positions(e.positions, f"事件「{name}」", plan.errors)
        if not pts:
            if len(plan.errors) == before:
                plan.errors.append(f"事件「{name}」还没有填写坐标（X / Z）")
            continue
        cleaned.append(CoordDraft(name, pts))
    if plan.errors:
        return plan
    if not cleaned:
        plan.errors.append("还没有可写入的事件坐标")
        return plan

    target = mission / COORDS_FILE
    if target.is_file():
        try:
            old_text, enc, nl = _read(target)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {COORDS_FILE} 失败：{exc}")
            return plan
        if "</eventposdef>" not in old_text:
            plan.errors.append(f"{COORDS_FILE} 里找不到 </eventposdef> 结束标签，文件可能不完整")
            return plan
        exists = True
    else:
        old_text, enc, nl, exists = CFG_COORDS, "utf-8", "\n", False

    ind0, unit = _indent_coords(old_text)
    new_text = old_text
    added = updated = 0
    for e in cleaned:
        span = _find_event_span(new_text, e.name)
        cmt = event_comment([e.name], "载具事件")
        if span is None:
            block = _build_coords_block(e.name, e.positions, ind0, unit)
            block = comment_before_block(block, ind0, cmt)
            new_text = _insert_block(new_text, "</eventposdef>", block, COORDS_FILE)
            added += 1
        else:
            start, end, _selfclose = span
            ls = new_text.rfind("\n", 0, start) + 1
            lead = new_text[ls:start]
            block_indent = lead if lead.strip() == "" else ind0
            block = _build_coords_block(e.name, e.positions, block_indent, unit)
            new_text = replace_block_with_comment(new_text, start, end, cmt, block, block_indent)
            updated += 1
    total = sum(len(e.positions) for e in cleaned)
    if new_text == old_text:
        plan.ok = True
        plan.notes.append("坐标没有变化，无需写入")
        return plan
    plan.edits.append(PlannedEdit(
        kind="coords", path=target, label=COORDS_FILE, old_text=old_text, new_text=new_text,
        encoding=enc, newline=nl, exists=exists, creates_file=not exists,
        summary=(f"写入 {len(cleaned)} 个事件的坐标"
                 f"（新增 {added} / 更新 {updated}，共 {total} 个坐标点）")))
    plan.ok = True
    return plan


# ------------------------------------------------------------------ 写盘
def apply_plan(plan: Plan, stamp: str | None = None) -> ApplyResult:
    res = ApplyResult(ok=False)
    if not plan.ok or not plan.edits:
        res.errors.extend(plan.errors or ["没有可写入的改动"])
        return res
    tag = stamp or time.strftime("%Y%m%d-%H%M%S")
    # 1) 先把所有要改的原文件备份好
    baks: dict[Path, Path | None] = {}
    for e in plan.edits:
        if not e.exists or not e.path.is_file():
            baks[e.path] = None
            continue
        try:
            from . import snapshots as _bk
            bak = _bk.snapshot_before_write(e.path, tag=tag)
        except Exception:  # noqa: BLE001
            bak = e.path.with_name(f"{e.path.name}.bak_{tag}")
            n = 1
            while bak.exists():
                n += 1
                bak = e.path.with_name(f"{e.path.name}.bak_{tag}_{n}")
            try:
                shutil.copy2(e.path, bak)
            except OSError as exc:
                res.errors.append(f"备份 {e.label} 失败：{exc}")
                return res
        baks[e.path] = bak
    # 2) 逐个写回
    for e in plan.edits:
        data = e.new_text.replace("\n", e.newline).encode(e.encoding)
        try:
            e.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = e.path.with_name(e.path.name + ".ve_tmp")
            tmp.write_bytes(data)
            tmp.replace(e.path)
        except OSError as exc:
            res.errors.append(f"写入 {e.label} 失败：{exc}")
            clear_parse_cache()
            return res
        bak = baks.get(e.path)
        if bak is not None:
            res.backups.append(bak)
        res.lines.append(f"{e.label}：{e.summary}")
    clear_parse_cache()
    # 3) 整合事件内部索引（manifest.bundles：组名 + 成员事件）
    if plan.bundles and plan.mission is not None:
        done: list[str] = []
        for b in plan.bundles:
            kw = {k: v for k, v in b.items()
                  if k in ("name", "event_file", "spawn_file", "events", "source")}
            if upsert_bundle(plan.mission, **kw) is not None:
                ev = str(b.get("event_file", ""))
                sp = str(b.get("spawn_file", "") or "")
                nm = str(b.get("name", "") or "")
                desc = ev + (f" ↔ {sp}" if sp else "")
                done.append(f"{nm}（{desc}）" if nm else desc)
        if done:
            res.lines.append(f"整合事件索引（{MANIFEST_FILE}）：" + "、".join(done))
        else:
            res.lines.append(f"写入完成，但整合事件索引（{MANIFEST_FILE}）更新失败")
    # 4) （兼容旧记录）manifest.table_events
    if (plan.add_table or plan.remove_table) and plan.mission is not None:
        if _update_table_events(plan.mission, add=plan.add_table, remove=plan.remove_table):
            bits: list[str] = []
            if plan.add_table:
                bits.append("记入 " + "、".join(plan.add_table))
            if plan.remove_table:
                bits.append("移除 " + "、".join(plan.remove_table))
            if bits:
                res.lines.append("载具事件表：" + "；".join(bits))
        else:
            res.lines.append("写入完成，但载具事件表记录更新失败")
    # 5) 删除整条整合事件时把它从内部索引里移除
    if plan.remove_bundle and plan.mission is not None:
        if remove_bundle(plan.mission, name=plan.remove_bundle):
            res.lines.append(f"整合事件索引（{MANIFEST_FILE}）：移除「{plan.remove_bundle}」")
        else:
            res.lines.append("写入完成，但整合事件索引移除记录失败")
    res.ok = True
    return res
