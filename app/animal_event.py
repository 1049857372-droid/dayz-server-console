"""地图配置 ·「动物事件」纯逻辑层（无 Qt 依赖，可单测）。

动物事件（如 @DayZ-Dog 的狗群）装进地图任务目录要动四块内容：

1. 事件文件   ``events.xml`` 片段里的 ``<event name="AnimalWildDog">…</event>``
   → 写进 ``MOD_events/BM_animal_events.xml`` 并登记 ``cfgeconomycore.xml``
   （与「载具事件」同一套托管事件文件机制；已登记在别处的同名事件就地更新）；
2. 动物活动区域 ``dog_territories_<地图>.xml``（``<territory-type><territory><zone …/>``）
   → 写进地图任务目录 ``env/dog_territories.xml``（整份文件，可编辑坐标 / 半径）；
3. 事件的引入  ``cfgeventspawns.xml`` 片段（``<event name="AnimalWildDog" />``）
   → **写入型合并**：追加进地图任务目录的 ``cfgeventspawns.xml``
   （``</eventposdef>`` 之前，同名已存在则跳过）；
4. 文件的引入  ``cfgenvironment.xml`` 片段：
       ``<file path="env/dog_territories.xml" />``
       ``<territory type="Herd" name="WildDog" behavior="DZWolfGroupBeh">…</territory>``
   → **写入型合并**：写进地图任务目录的 ``cfgenvironment.xml`` 的 ``<territories>``
   （同 path 的 ``<file>`` 已存在则跳过；同名 ``<territory>`` 原地替换，没有就追加）。

★ 3、4 是写入型：只往原文件里加 / 换这几块，其余内容逐字节保留
（原文件的 BOM / 换行 / 注释 / 缩进都不动）。
安装清单 ``BM_animal_events.json`` 记在包根：每条「动物事件」= 组名 + 事件名 +
活动区域文件 + 领地；删除时按清单把写入的事件 / 坐标引入 / 环境引入 / 区域文件清掉。
"""
from __future__ import annotations

import json
import math
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import ce_doc
from . import vehicle_event as VE

EVENTS_FILE = VE.EVENTS_FILE
COORDS_FILE = VE.COORDS_FILE
CE_CONFIG = VE.CE_CONFIG
ENV_FILE = "cfgenvironment.xml"

MANAGED_EVENTS_FILE = "BM_animal_events.xml"
MANIFEST_FILE = "BM_animal_events.json"
MANIFEST_VERSION = 1
DEFAULT_TERRITORY_REL = "env/dog_territories.xml"

XML_DECL = VE.XML_DECL
CFG_EVENTS = VE.CFG_EVENTS
CFG_COORDS = VE.CFG_COORDS
CFG_ENV = XML_DECL + "\n<env>\n\t<territories>\n\t</territories>\n</env>\n"

NAME_RE = VE.NAME_RE
_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_EVENT_RE = re.compile(r"<event(?=[\s/>])([^>]*?)(/?)>", re.S)
_TERR_RE = re.compile(r"<territory(?=[\s>])([^>]*)>(.*?)</territory\s*>", re.S)
_FILE_RE = re.compile(r"<file(?=[\s/>])([^>]*?)/?>", re.S)
_ZONE_RE = re.compile(r"<zone(?=[\s/>])([^>]*?)/?>", re.S)

# 地图名 → dog_territories_<后缀>.xml 的别名（地图任务目录名 / 地图名都认）
_MAP_ALIASES: dict[str, set[str]] = {
    "cherno": {"chernarus", "chernarusplus", "chernarusplusgloom"},
    "livonia": {"enoch", "livonia"},
    "namalsk": {"namalsk"},
    "deerisle": {"deerisle"},
    "banov": {"banov"},
    "chiemsee": {"chiemsee"},
    "bitterroot": {"bitterroot"},
    "iztek": {"iztek"},
    "pripjat": {"pripjat"},
    "rostow": {"rostow"},
    "takistanplus": {"takistanplus", "takistan"},
}


# ------------------------------------------------------------------ 数据模型
@dataclass
class AnimalPick:
    cls: str
    mn: int = 0
    mx: int = 1
    lootmin: int = 0
    lootmax: int = 0


@dataclass
class EventDraft:
    name: str = ""
    children: list[AnimalPick] = field(default_factory=list)
    nominal: int = 6
    mn: int = 1
    mx: int = 5
    lifetime: int = 180
    restock: int = 0
    saferadius: int = 350
    distanceradius: int = 0
    cleanupradius: int = 0
    deletable: int = 0
    init_random: int = 0
    remove_damaged: int = 0
    position: str = "fixed"
    limit: str = "mixed"
    active: int = 1
    extra: list[str] = field(default_factory=list)   # 不认识的子元素原样保留


@dataclass
class Zone:
    x: str = ""
    z: str = ""
    r: str = ""
    name: str = "Zone_dog"
    smin: str = "0"
    smax: str = "0"
    dmin: str = "0"
    dmax: str = "0"


@dataclass
class Territory:
    color: str = "3556750600"
    zones: list[Zone] = field(default_factory=list)


@dataclass
class EnvFile:
    path: str


@dataclass
class EnvTerritory:
    name: str
    typ: str = "Herd"
    behavior: str = "DZWolfGroupBeh"
    usable: str = "dog_territories"
    extra: list[str] = field(default_factory=list)


@dataclass
class CoordEntry:
    name: str
    self_closing: bool = True
    raw: str = ""


@dataclass
class BundleStatus:
    name: str
    events: list[str] = field(default_factory=list)
    event_file: str = ""
    territory_file: str = ""
    territories: list[str] = field(default_factory=list)
    missing_events: list[str] = field(default_factory=list)
    territory_ok: bool = False
    n_territories: int = 0
    n_zones: int = 0
    coords_missing: list[str] = field(default_factory=list)
    env_missing: list[str] = field(default_factory=list)
    source: str = ""

    @property
    def complete(self) -> bool:
        return not (self.missing_events or not self.territory_ok
                    or self.coords_missing or self.env_missing)


# ------------------------------------------------------------------ 小工具
def _comment_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _COMMENT_RE.finditer(text)]


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def _read_text(path: Path) -> str:
    try:
        text, _enc, _nl = VE._read(path)
        return text
    except (OSError, UnicodeDecodeError):
        return ""


def _xml_attr(value: str) -> str:
    return VE._xml_attr(value)


def _leading(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _iter_event_blocks(text: str):
    """遍历顶层 ``<event name=…>`` 块：(name, start, end, attrs, selfclose)；跳过注释内。"""
    spans = _comment_spans(text)
    for m in _EVENT_RE.finditer(text):
        if _in_spans(m.start(), spans):
            continue
        a = VE._attrs(m.group(1))
        name = (a.get("name") or "").strip()
        if not name:
            continue
        if m.group(2) == "/":
            yield name, m.start(), m.end(), a, True
            continue
        end = text.find("</event>", m.end())
        if end < 0:
            continue
        yield name, m.start(), end + len("</event>"), a, False


def _event_names(text: str) -> set[str]:
    return {name for name, _s, _e, _a, _sc in _iter_event_blocks(text)}


# ------------------------------------------------------------------ 事件文件
def _parse_children(body: str) -> list[AnimalPick]:
    out: list[AnimalPick] = []
    seen: set[str] = set()
    for m in re.finditer(r"<child(?=[\s/>])([^>]*?)/?>", body, re.S):
        a = VE._attrs(m.group(1))
        cls = (a.get("type") or "").strip()
        if not cls or cls in seen:
            continue
        seen.add(cls)

        def _i(key: str, dflt: int = 0) -> int:
            try:
                return max(0, int(float(a.get(key, str(dflt)))))
            except (TypeError, ValueError):
                return dflt

        mn = _i("min", 0)
        mx = _i("max", mn)
        out.append(AnimalPick(cls=cls, mn=mn, mx=mx,
                              lootmin=_i("lootmin", 0), lootmax=_i("lootmax", 0)))
    return out


_SCALAR_INT_FIELDS = ("nominal", "lifetime", "restock", "saferadius",
                      "distanceradius", "cleanupradius", "active")


def parse_event_defs(text: str) -> list[EventDraft]:
    """解析 events 文件 / 片段里的 ``<event>`` 定义（含动物列表与全部参数）。"""
    out: list[EventDraft] = []
    for name, start, end, _attrs, selfclose in _iter_event_blocks(text):
        if selfclose:
            continue
        body = text[start:end]
        open_end = body.find(">") + 1
        inner = body[open_end: body.rfind("</event>")]
        d = EventDraft(name=name)
        extra: list[str] = []
        children: list[AnimalPick] = []
        for m in re.finditer(r"<([A-Za-z_][\w:.-]*)\b([^>]*?)(?:/>|>(.*?)</\1\s*>)", inner, re.S):
            tag = m.group(1).lower()
            attrs_part = m.group(2) or ""
            val = (m.group(3) or "").strip()
            if tag == "children":
                children = _parse_children(m.group(3) or "")
            elif tag == "flags":
                fa = VE._attrs(attrs_part)
                for key in ("deletable", "init_random", "remove_damaged"):
                    if key in fa:
                        try:
                            setattr(d, key, 1 if int(float(fa[key])) else 0)
                        except (TypeError, ValueError):
                            pass
            elif tag in ("min", "max"):
                try:
                    setattr(d, "mn" if tag == "min" else "mx", max(0, int(float(val))))
                except (TypeError, ValueError):
                    pass
            elif tag in _SCALAR_INT_FIELDS:
                try:
                    setattr(d, tag, max(0, int(float(val))))
                except (TypeError, ValueError):
                    pass
            elif tag in ("position", "limit"):
                if val:
                    setattr(d, tag, val)
            else:
                extra.append(m.group(0).strip())
        d.children = children
        d.extra = extra
        out.append(d)
    return out


def build_event_block(d: EventDraft, ind0: str, unit: str) -> str:
    u = unit
    lines = [
        f'{ind0}<event name="{_xml_attr(d.name)}">',
        f"{ind0}{u}<nominal>{int(d.nominal)}</nominal>",
        f"{ind0}{u}<min>{int(d.mn)}</min>",
        f"{ind0}{u}<max>{int(d.mx)}</max>",
        f"{ind0}{u}<lifetime>{int(d.lifetime)}</lifetime>",
        f"{ind0}{u}<restock>{int(d.restock)}</restock>",
        f"{ind0}{u}<saferadius>{int(d.saferadius)}</saferadius>",
        f"{ind0}{u}<distanceradius>{int(d.distanceradius)}</distanceradius>",
        f"{ind0}{u}<cleanupradius>{int(d.cleanupradius)}</cleanupradius>",
        f'{ind0}{u}<flags deletable="{int(d.deletable)}" init_random="{int(d.init_random)}"'
        f' remove_damaged="{int(d.remove_damaged)}"/>',
        f"{ind0}{u}<position>{_xml_attr(d.position)}</position>",
        f"{ind0}{u}<limit>{_xml_attr(d.limit)}</limit>",
        f"{ind0}{u}<active>{int(d.active)}</active>",
    ]
    for x in (d.extra or []):
        lines.append(f"{ind0}{u}{x}")
    lines.append(f"{ind0}{u}<children>")
    for c in d.children:
        lines.append(
            f'{ind0}{u}{u}<child lootmax="{int(c.lootmax)}" lootmin="{int(c.lootmin)}" '
            f'max="{int(c.mx)}" min="{int(c.mn)}" type="{_xml_attr(c.cls)}"/>')
    lines += [f"{ind0}{u}</children>", f"{ind0}</event>"]
    return "\n".join(lines)


def _replace_event_block(text: str, d: EventDraft) -> str | None:
    """把 text 里同名 ``<event>`` 块整块换成 d（保留原缩进）；找不到返回 None。"""
    span = VE._find_event_span(text, d.name)
    if span is None or span[2]:
        return None
    start, end, _selfclose = span
    ind0, unit = VE._indent_events(text)
    ls = text.rfind("\n", 0, start) + 1
    lead = text[ls:start]
    if lead.strip() == "":
        block_start, indent = ls, (lead or ind0)
    else:
        block_start, indent = start, ind0
    block = build_event_block(d, indent or ind0, unit)
    return text[:block_start] + block + text[end:]


def _check_event_draft(d: EventDraft, tag: str, errs: list[str]) -> EventDraft:
    out = EventDraft(
        name=(d.name or "").strip(),
        children=[],
        nominal=max(0, int(d.nominal)), mn=max(0, int(d.mn)), mx=max(0, int(d.mx)),
        lifetime=max(0, int(d.lifetime)), restock=max(0, int(d.restock)),
        saferadius=max(0, int(d.saferadius)), distanceradius=max(0, int(d.distanceradius)),
        cleanupradius=max(0, int(d.cleanupradius)),
        deletable=1 if int(d.deletable) else 0,
        init_random=1 if int(d.init_random) else 0,
        remove_damaged=1 if int(d.remove_damaged) else 0,
        position=(d.position or "fixed").strip() or "fixed",
        limit=(d.limit or "mixed").strip() or "mixed",
        active=max(0, int(d.active)),
        extra=list(d.extra or []),
    )
    if out.mn > out.mx:
        errs.append(f"{tag}：最少数量不能大于最多数量（当前 {out.mn} > {out.mx}）")
    seen: set[str] = set()
    for j, c in enumerate(d.children or [], 1):
        cls = (c.cls or "").strip()
        if not cls:
            continue
        if not NAME_RE.match(cls):
            errs.append(f"{tag} 第 {j} 种动物：类名「{cls}」不合法（只能用字母、数字、下划线）")
            continue
        if cls in seen:
            errs.append(f"{tag}：动物「{cls}」重复添加了")
            continue
        seen.add(cls)
        cmn, cmx = int(c.mn), int(c.mx)
        if cmn < 0 or cmx < 0:
            errs.append(f"{tag} 动物「{cls}」：数量不能为负数")
        if cmn > cmx:
            errs.append(f"{tag} 动物「{cls}」：最少数量不能大于最多数量（{cmn} > {cmx}）")
        out.children.append(AnimalPick(cls=cls, mn=max(0, cmn), mx=max(0, cmx),
                                       lootmin=max(0, int(c.lootmin)),
                                       lootmax=max(0, int(c.lootmax))))
    if not out.children:
        errs.append(f"{tag}：至少要添加 1 种动物（填写动物类名）")
    return out


# ------------------------------------------------------------------ 活动区域（env）
def parse_territories(text: str) -> list[Territory]:
    """解析 ``<territory-type>`` 文件 / 片段里的领地与区域（``<zone x z r …/>``）。"""
    out: list[Territory] = []
    spans = _comment_spans(text)
    for m in _TERR_RE.finditer(text):
        if _in_spans(m.start(), spans):
            continue
        a = VE._attrs(m.group(1))
        zones: list[Zone] = []
        for zm in _ZONE_RE.finditer(m.group(2)):
            za = VE._attrs(zm.group(1))
            if "x" not in za and "z" not in za:
                continue
            zones.append(Zone(
                x=(za.get("x") or "").strip(), z=(za.get("z") or "").strip(),
                r=(za.get("r") or "").strip(),
                name=(za.get("name") or "Zone_dog").strip() or "Zone_dog",
                smin=(za.get("smin") or "0").strip() or "0",
                smax=(za.get("smax") or "0").strip() or "0",
                dmin=(za.get("dmin") or "0").strip() or "0",
                dmax=(za.get("dmax") or "0").strip() or "0"))
        out.append(Territory(color=(a.get("color") or "3556750600").strip() or "3556750600",
                             zones=zones))
    return out


def read_territories(path: Path | None) -> list[Territory]:
    if path is None:
        return []
    p = Path(path)
    if not p.is_file():
        return []
    return parse_territories(_read_text(p))


def build_territory_file(territories: list[Territory], header: str = "") -> str:
    lines = ["<?xml version='1.0' encoding='UTF-8'?>"]
    if header:
        lines.append(header)
    lines.append("<territory-type>")
    for t in territories:
        lines.append(f'    <territory color="{_xml_attr(t.color)}">')
        for z in t.zones:
            lines.append(
                f'        <zone name="{_xml_attr(z.name)}" smin="{_xml_attr(z.smin)}" '
                f'smax="{_xml_attr(z.smax)}" dmin="{_xml_attr(z.dmin)}" '
                f'dmax="{_xml_attr(z.dmax)}" x="{_xml_attr(z.x)}" z="{_xml_attr(z.z)}" '
                f'r="{_xml_attr(z.r)}" />')
        lines.append("    </territory>")
    lines.append("</territory-type>")
    return "\n".join(lines) + "\n"


def _clean_territories(territories: list[Territory], errs: list[str]) -> list[Territory]:
    out: list[Territory] = []
    if not territories:
        errs.append("至少添加 1 个领地（每个领地至少 1 个区域）")
        return out
    for i, t in enumerate(territories, 1):
        zones: list[Zone] = []
        for j, z in enumerate(t.zones, 1):
            xs, zs, rs = (z.x or "").strip(), (z.z or "").strip(), (z.r or "").strip()
            if not xs and not zs and not rs:
                continue
            if not (xs and zs and rs):
                errs.append(f"领地 #{i} 第 {j} 个区域：X / Z / 半径 都要填")
                continue
            try:
                ok = bool(_NUM_RE.match(xs) and _NUM_RE.match(zs) and _NUM_RE.match(rs)
                          and math.isfinite(float(xs)) and math.isfinite(float(zs))
                          and math.isfinite(float(rs)))
            except ValueError:
                ok = False
            if not ok:
                errs.append(f"领地 #{i} 第 {j} 个区域：X / Z / 半径 必须是数字"
                            f"（当前 {xs} , {zs} , {rs}）")
                continue
            if float(rs) <= 0:
                errs.append(f"领地 #{i} 第 {j} 个区域：半径要大于 0（当前 {rs}）")
                continue
            zones.append(Zone(
                x=xs, z=zs, r=rs,
                name=(z.name or "Zone_dog").strip() or "Zone_dog",
                smin=(z.smin or "0").strip() or "0",
                smax=(z.smax or "0").strip() or "0",
                dmin=(z.dmin or "0").strip() or "0",
                dmax=(z.dmax or "0").strip() or "0"))
        if not zones:
            errs.append(f"领地 #{i} 还没有有效区域（至少填 1 个 X / Z / 半径）")
            continue
        out.append(Territory(color=(t.color or "3556750600").strip() or "3556750600",
                             zones=zones))
    return out


def plan_save_territory(mission: Path | str | None, rel: str,
                        territories: list[Territory], *, events=None,
                        group: str = "") -> VE.Plan:
    """写入动物活动区域文件（整份 env/dog_territories.xml，写前备份）。

    events / group 非空时在文件开头（XML 声明之后）写一行注释：
    ``<!-- 动物事件：小狗事件（AnimalWildDog） -->``。
    """
    plan = VE.Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    rel_n = (rel or "").strip().replace("\\", "/").strip("/")
    if not rel_n:
        plan.errors.append("活动区域文件路径不能为空（例如 env/dog_territories.xml）")
        return plan
    if rel_n.startswith("/") or ".." in rel_n.split("/") or ":" in rel_n:
        plan.errors.append(f"活动区域文件路径不合法：{rel}")
        return plan
    if not rel_n.lower().startswith("env/"):
        plan.errors.append(f"活动区域文件必须放在 env/ 目录下（例如 env/dog_territories.xml，当前 {rel_n}）")
        return plan
    if not rel_n.lower().endswith(".xml"):
        plan.errors.append(f"活动区域文件名要以 .xml 结尾（当前 {rel_n}）")
        return plan
    errs: list[str] = []
    cleaned = _clean_territories(territories, errs)
    if errs:
        plan.errors = errs
        return plan
    hdr = VE.event_comment(events or [], "动物事件", group=group)
    text = build_territory_file(cleaned, header=hdr)
    target = mission / rel_n
    if target.is_file():
        try:
            old_text, enc, nl = VE._read(target)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {rel_n} 失败：{exc}")
            return plan
        exists = True
        if old_text == text:
            plan.ok = True
            plan.notes.append("活动区域没有变化，无需写入")
            return plan
    else:
        old_text, enc, nl, exists = "", "utf-8", "\n", False
    n_zones = sum(len(t.zones) for t in cleaned)
    plan.edits.append(VE.PlannedEdit(
        kind="territory", path=target, label=rel_n, old_text=old_text, new_text=text,
        encoding=enc, newline=nl, exists=exists, creates_file=not exists,
        summary=f"写入 {len(cleaned)} 个领地 / {n_zones} 个区域"))
    plan.ok = True
    return plan


# ------------------------------------------------------------------ 事件的引入（cfgeventspawns）
def parse_coord_snippet(text: str) -> list[CoordEntry]:
    """解析 cfgeventspawns 文件 / 片段里的 ``<event name=…>``（自闭合或坐标块）。"""
    out: list[CoordEntry] = []
    for name, start, end, _a, selfclose in _iter_event_blocks(text):
        raw = text[start:end]
        out.append(CoordEntry(name=name, self_closing=selfclose, raw=raw))
    return out


def read_coord_state(mission: Path | None) -> dict[str, CoordEntry]:
    if mission is None:
        return {}
    p = Path(mission) / COORDS_FILE
    if not p.is_file():
        return {}
    out: dict[str, CoordEntry] = {}
    for e in parse_coord_snippet(_read_text(p)):
        out.setdefault(e.name, e)
    return out


def _indent_raw_block(raw: str, indent: str) -> str:
    lines = [ln.strip() for ln in raw.strip("\n").split("\n") if ln.strip()]
    return "\n".join(indent + ln for ln in lines)


def _detect_line_indent(text: str, pattern: str, default: str) -> str:
    for ln in text.split("\n"):
        if re.match(pattern, ln):
            return _leading(ln)
    return default


def plan_save_coords(mission: Path | str | None, entries: list[CoordEntry], *,
                     label: str = "动物事件", group: str = "") -> VE.Plan:
    """把事件引入（``<event name="X" />``）合并写进 cfgeventspawns.xml；同名已存在则跳过。

    每条新增的 <event> 上方写一行注释 ``<!-- 动物事件：X -->``（便于在文件里定位）。
    """
    plan = VE.Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    want: list[CoordEntry] = []
    seen: set[str] = set()
    for e in entries or []:
        nm = (e.name or "").strip()
        if not nm or nm in seen:
            continue
        seen.add(nm)
        want.append(CoordEntry(name=nm, self_closing=bool(e.self_closing), raw=str(e.raw or "")))
    if not want:
        plan.errors.append("还没有可写入的事件引入（先在「事件文件」页填好事件名）")
        return plan

    target = mission / COORDS_FILE
    if target.is_file():
        try:
            old_text, enc, nl = VE._read(target)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {COORDS_FILE} 失败：{exc}")
            return plan
        if "</eventposdef>" not in old_text:
            plan.errors.append(f"{COORDS_FILE} 里找不到 </eventposdef> 结束标签，文件可能不完整")
            return plan
        exists = True
    else:
        old_text, enc, nl, exists = CFG_COORDS, "utf-8", "\n", False

    existing = _event_names(old_text)
    indent = _detect_line_indent(
        old_text, r"^[ \t]*<event(?=[\s/>])[^>]*/>\s*$", VE._indent_coords(old_text)[0])
    new_text = old_text
    added: list[str] = []
    skipped: list[str] = []
    for e in want:
        if e.name in existing:
            skipped.append(e.name)
            continue
        if not e.self_closing and e.raw.strip():
            block = _indent_raw_block(e.raw, indent)
        else:
            block = f'{indent}<event name="{_xml_attr(e.name)}" />'
        cmt = VE.event_comment([e.name], label, group=group)
        block = VE.comment_before_block(block, indent, cmt)
        new_text = VE._insert_block(new_text, "</eventposdef>", block, COORDS_FILE)
        existing.add(e.name)
        added.append(e.name)
    if not added:
        plan.ok = True
        plan.notes.append("事件引入已存在，无需写入"
                          + (f"（跳过 {len(skipped)} 个：{'、'.join(skipped[:6])}）" if skipped else ""))
        return plan
    tail = f"；同名已存在跳过 {len(skipped)} 个" if skipped else ""
    plan.edits.append(VE.PlannedEdit(
        kind="coords", path=target, label=COORDS_FILE, old_text=old_text, new_text=new_text,
        encoding=enc, newline=nl, exists=exists, creates_file=not exists,
        summary=f"写入事件引入 {len(added)} 个：{'、'.join(added[:6])}{tail}"))
    plan.ok = True
    return plan


# ------------------------------------------------------------------ 文件的引入（cfgenvironment）
def parse_env_snippet(text: str) -> tuple[list[EnvFile], list[EnvTerritory]]:
    """解析 cfgenvironment 片段：``<file path=…/>`` 行与 ``<territory>`` 块（含 usable）。"""
    files: list[EnvFile] = []
    terrs: list[EnvTerritory] = []
    spans = _comment_spans(text)
    tblocks: list[tuple[int, int]] = []
    for m in _TERR_RE.finditer(text):
        if _in_spans(m.start(), spans):
            continue
        a = VE._attrs(m.group(1))
        body = m.group(2)
        tblocks.append((m.start(), m.end()))
        usable = ""
        extra: list[str] = []
        for fm in _FILE_RE.finditer(body):
            fa = VE._attrs(fm.group(1))
            if "usable" in fa and not usable:
                usable = (fa.get("usable") or "").strip()
            else:
                extra.append(fm.group(0).strip())
        for em in re.finditer(r"<([A-Za-z_][\w:.-]*)\b([^>]*?)(?:/>|>(.*?)</\1\s*>)", body, re.S):
            if em.group(1).lower() != "file":
                extra.append(em.group(0).strip())
        nm = (a.get("name") or "").strip()
        if not nm:
            continue
        terrs.append(EnvTerritory(
            name=nm, typ=(a.get("type") or "Herd").strip() or "Herd",
            behavior=(a.get("behavior") or "").strip() or "DZWolfGroupBeh",
            usable=usable, extra=extra))
    for fm in _FILE_RE.finditer(text):
        if _in_spans(fm.start(), spans):
            continue
        if any(s <= fm.start() < e for s, e in tblocks):
            continue
        fa = VE._attrs(fm.group(1))
        p = (fa.get("path") or "").strip()
        if p:
            files.append(EnvFile(path=p.replace("\\", "/")))
    return files, terrs


def build_env_file_line(path: str, indent: str = "\t\t") -> str:
    return f'{indent}<file path="{_xml_attr(path)}" />'


def build_env_territory_block(t: EnvTerritory, ind0: str = "\t\t", unit: str = "\t") -> str:
    lines = [
        f'{ind0}<territory type="{_xml_attr(t.typ)}" name="{_xml_attr(t.name)}" '
        f'behavior="{_xml_attr(t.behavior)}">',
        f'{ind0}{unit}<file usable="{_xml_attr(t.usable)}" />',
    ]
    for x in (t.extra or []):
        lines.append(f"{ind0}{unit}{x}")
    lines.append(f"{ind0}</territory>")
    return "\n".join(lines)


def parse_env_state(text: str) -> dict:
    """解析地图 cfgenvironment.xml 的 ``<territories>``：file 行与 territory 块（跳过注释）。"""
    spans = _comment_spans(text)
    territories: dict[str, str] = {}
    tblocks: list[tuple[int, int, str]] = []
    for m in _TERR_RE.finditer(text):
        if _in_spans(m.start(), spans):
            continue
        a = VE._attrs(m.group(1))
        nm = (a.get("name") or "").strip()
        if nm:
            territories[nm] = m.group(0)
        tblocks.append((m.start(), m.end(), nm))
    files: list[tuple[str, int, int]] = []
    for fm in _FILE_RE.finditer(text):
        if _in_spans(fm.start(), spans):
            continue
        if any(s <= fm.start() < e for s, e, _ in tblocks):
            continue
        fa = VE._attrs(fm.group(1))
        p = (fa.get("path") or "").strip()
        if p:
            files.append((p.replace("\\", "/"), fm.start(), fm.end()))
    return {"files": files, "territories": territories, "territory_blocks": tblocks}


def read_env_state(mission: Path | None) -> dict:
    out: dict = {"exists": False, "text": "", "enc": "utf-8", "nl": "\n",
                 "files": [], "territories": {}}
    if mission is None:
        return out
    p = Path(mission) / ENV_FILE
    if not p.is_file():
        return out
    try:
        text, enc, nl = VE._read(p)
    except (OSError, UnicodeDecodeError):
        return out
    st = parse_env_state(text)
    out.update(exists=True, text=text, enc=enc, nl=nl,
               files=[f[0] for f in st["files"]], territories=st["territories"])
    return out


def plan_save_env(mission: Path | str | None, files: list[EnvFile],
                  territories: list[EnvTerritory], *, events=None,
                  group: str = "", label: str = "动物事件") -> VE.Plan:
    """把文件引入（``<file path=…/>``）与领地引入（``<territory name=…>``）合并写进
    cfgenvironment.xml 的 ``<territories>``；原文件其余内容逐字节保留。

    * 同 path 的 ``<file>`` 已存在 → 跳过；
    * 同名 ``<territory>`` 已存在 → 原地替换（内容相同则跳过），没有就追加到
      ``</territories>`` 之前；
    * 新增 / 更新的条目上方写一行注释 ``<!-- 动物事件：… -->``（events / group 给出时）。
    """
    plan = VE.Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    clean_files: list[EnvFile] = []
    seen_paths: set[str] = set()
    for f in files or []:
        p = (f.path or "").strip().replace("\\", "/")
        if not p or p.lower() in seen_paths:
            continue
        seen_paths.add(p.lower())
        clean_files.append(EnvFile(path=p))
    clean_terrs: list[EnvTerritory] = []
    seen_terrs: set[str] = set()
    for t in territories or []:
        nm = (t.name or "").strip()
        if not nm:
            plan.errors.append("领地名称不能为空（例如 WildDog）")
            continue
        if nm.lower() in seen_terrs:
            plan.errors.append(f"领地「{nm}」重复添加了")
            continue
        seen_terrs.add(nm.lower())
        clean_terrs.append(EnvTerritory(
            name=nm, typ=(t.typ or "Herd").strip() or "Herd",
            behavior=(t.behavior or "DZWolfGroupBeh").strip() or "DZWolfGroupBeh",
            usable=(t.usable or "").strip(), extra=list(t.extra or [])))
    if plan.errors:
        return plan
    if not clean_files and not clean_terrs:
        plan.errors.append("还没有可写入的引入内容（至少填文件路径或领地）")
        return plan

    target = mission / ENV_FILE
    if target.is_file():
        try:
            old_text, enc, nl = VE._read(target)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {ENV_FILE} 失败：{exc}")
            return plan
        if "<territories" not in old_text or "</territories>" not in old_text:
            plan.errors.append(f"{ENV_FILE} 里找不到 <territories>…</territories>，文件可能不完整")
            return plan
        exists = True
    else:
        old_text, enc, nl, exists = CFG_ENV, "utf-8", "\n", False

    new_text = old_text
    base_cmt = VE.event_comment(events or [], label, group=group)

    def _entry_cmt(fallback: str) -> str:
        return base_cmt or VE.event_comment([fallback], label, group=group)

    file_indent = _detect_line_indent(
        old_text, r"^[ \t]*<file(?=[\s/>])[^>]*\bpath=", "\t\t")
    terr_indent = _detect_line_indent(
        old_text, r"^[ \t]*<territory(?=[\s>])", "\t\t")
    unit = "\t"
    for ln in old_text.split("\n"):
        if re.match(r"^[ \t]*<territory(?=[\s>])", ln):
            idx = old_text.split("\n").index(ln)
            nxt = next((x for x in old_text.split("\n")[idx + 1: idx + 4] if x.strip()), "")
            if nxt.strip() and _leading(nxt).startswith(terr_indent) \
                    and len(_leading(nxt)) > len(terr_indent):
                unit = _leading(nxt)[len(terr_indent):]
            break

    state = parse_env_state(new_text)
    tstart = new_text.find("<territories")
    tend = new_text.rfind("</territories>")
    added_files: list[str] = []
    skipped_files: list[str] = []
    new_file_lines: list[str] = []
    for f in clean_files:
        if any(p.lower() == f.path.lower() for p, _s, _e in state["files"]):
            skipped_files.append(f.path)
            continue
        fl = build_env_file_line(f.path, file_indent)
        fcmt = _entry_cmt(f.path)
        if fcmt:
            fl = f"{file_indent}{fcmt}\n{fl}"
        new_file_lines.append(fl)
        added_files.append(f.path)
    if new_file_lines:
        in_sec = [(s, e) for p, s, e in state["files"]
                  if tstart >= 0 and tstart < s < tend]
        if in_sec:
            last_end = max(e for _s, e in in_sec)
            nlpos = new_text.find("\n", last_end)
            pos = len(new_text) if nlpos < 0 else nlpos
            new_text = new_text[:pos] + "\n" + "\n".join(new_file_lines) + new_text[pos:]
        else:
            idx = new_text.rfind("</territories>")
            ls = new_text.rfind("\n", 0, idx) + 1
            lead = new_text[ls:idx]
            ins = "\n".join(new_file_lines)
            if lead.strip() == "":
                new_text = new_text[:ls] + ins + "\n" + new_text[ls:]
            else:
                new_text = new_text[:idx] + "\n" + ins + "\n" + new_text[idx:]
        state = parse_env_state(new_text)

    added_terrs: list[str] = []
    updated_terrs: list[str] = []
    same_terrs: list[str] = []
    for t in clean_terrs:
        block = build_env_territory_block(t, terr_indent, unit)
        tcmt = _entry_cmt(t.name)
        st = parse_env_state(new_text)
        hit = next(((s, e) for s, e, nm in st["territory_blocks"]
                    if nm.lower() == t.name.lower()), None)
        if hit is not None:
            s, e = hit
            old_block = new_text[s:e]
            if old_block.strip() == block.strip():
                same_terrs.append(t.name)
                continue
            cand = VE.replace_block_with_comment(new_text, s, e, tcmt, block, terr_indent)
            if cand == new_text:
                same_terrs.append(t.name)
                continue
            new_text = cand
            updated_terrs.append(t.name)
        else:
            idx = new_text.rfind("</territories>")
            ls = new_text.rfind("\n", 0, idx) + 1
            lead = new_text[ls:idx]
            ins_block = VE.comment_before_block(block, terr_indent, tcmt)
            if lead.strip() == "":
                new_text = new_text[:ls] + ins_block + "\n" + new_text[ls:]
            else:
                new_text = new_text[:idx] + "\n" + ins_block + "\n" + new_text[idx:]
            added_terrs.append(t.name)

    if new_text == old_text:
        plan.ok = True
        bits: list[str] = []
        if skipped_files:
            bits.append(f"文件引入已存在 {len(skipped_files)} 条")
        if same_terrs:
            bits.append(f"领地引入没有变化 {len(same_terrs)} 个")
        plan.notes.append("没有需要写入的改动" + (f"（{'；'.join(bits)}）" if bits else ""))
        return plan
    parts: list[str] = []
    if added_files:
        parts.append(f"文件引入 +{len(added_files)}（{'、'.join(added_files[:4])}）")
    if updated_terrs:
        parts.append(f"领地引入更新 {len(updated_terrs)}（{'、'.join(updated_terrs[:4])}）")
    if added_terrs:
        parts.append(f"领地引入 +{len(added_terrs)}（{'、'.join(added_terrs[:4])}）")
    if skipped_files:
        parts.append(f"文件引入已存在跳过 {len(skipped_files)}")
    if same_terrs:
        parts.append(f"领地未变化 {len(same_terrs)}")
    plan.edits.append(VE.PlannedEdit(
        kind="env", path=target, label=ENV_FILE, old_text=old_text, new_text=new_text,
        encoding=enc, newline=nl, exists=exists, creates_file=not exists,
        summary="写入 " + "、".join(parts)))
    plan.ok = True
    return plan


# ------------------------------------------------------------------ 模板 / 模组目录识别
def _map_keys(map_name: str) -> set[str]:
    raw = (map_name or "").strip().lower()
    tokens = set(re.split(r"[^a-z0-9]+", raw))
    tokens -= {"", "dayzoffline", "dayz", "offline", "mpmissions", "mission"}
    keys = set(tokens)
    for key, aliases in _MAP_ALIASES.items():
        if key in keys or (aliases & keys):
            keys.add(key)
            keys |= aliases
    return keys


def suggest_territory_rel(src_path: str | Path) -> str:
    """从源文件名推断目标活动区域路径：dog_territories_Cherno.xml → env/dog_territories.xml。"""
    stem = Path(src_path).stem
    if stem.lower().startswith("dog_territories"):
        return DEFAULT_TERRITORY_REL
    return f"env/{stem}.xml"


def suggest_territory_name(events: list[str] | tuple[str, ...], bundle_name: str = "") -> str:
    for ev in events or []:
        nm = (ev or "").strip()
        if nm.lower().startswith("animal") and len(nm) > 6:
            return nm[6:]
        if nm:
            return nm
    return (bundle_name or "").strip() or "WildDog"


def env_territory_defaults(events: list[str] | tuple[str, ...], territory_rel: str,
                           bundle_name: str = "") -> EnvTerritory:
    name = suggest_territory_name(events, bundle_name)
    low = name.lower()
    behavior = "DZWolfGroupBeh" if ("dog" in low or "wolf" in low) else "DZDeerGroupBeh"
    usable = Path(territory_rel or DEFAULT_TERRITORY_REL).stem
    return EnvTerritory(name=name, typ="Herd", behavior=behavior, usable=usable)


def resolve_dog_dir(root: Path | str | None, map_name: str = "") -> dict | None:
    """识别 dog_territories 目录（或模组根目录里的 dog_territories 子目录）。

    返回 ``{base, events, coords, env, territory, territories:[(后缀, 路径, 是否匹配当前地图)]}``；
    不是狗狗模组目录时返回 None。
    """
    if root is None:
        return None
    root = Path(root)
    if not root.is_dir():
        return None
    base: Path | None = None
    cand = root / "dog_territories"
    if cand.is_dir():
        base = cand
    elif any(root.glob("dog_territories_*.xml")):
        base = root
    elif any((root / n).is_file() for n in ("events.xml", "cfgeventspawns.xml", "cfgenvironment.xml")):
        base = root
    if base is None:
        return None
    out: dict = {"base": base, "events": None, "coords": None, "env": None,
                 "territory": None, "territories": []}
    for key, name in (("events", "events.xml"), ("coords", "cfgeventspawns.xml"),
                      ("env", "cfgenvironment.xml")):
        p = base / name
        if p.is_file():
            out[key] = p
    keys = _map_keys(map_name)
    cands: list[tuple[str, Path, bool]] = []
    for p in sorted(base.glob("dog_territories_*.xml"), key=lambda x: x.name.lower()):
        stem = p.stem
        suffix = stem[len("dog_territories_"):] if stem.lower().startswith("dog_territories_") else stem
        norm = re.sub(r"[^a-z0-9]", "", suffix.lower())
        matched = bool(keys and norm in keys)
        cands.append((suffix, p, matched))
    cands.sort(key=lambda x: (not x[2], x[0].lower()))
    out["territories"] = cands
    if cands:
        out["territory"] = cands[0][1]
    return out


# ------------------------------------------------------------------ 识别预设模组里的狗狗事件
# 严格识别：只认「dog_territories 目录 + dog_territories_<当前地图>.xml + events.xml +
# cfgeventspawns.xml + cfgenvironment.xml（且 env 里确实引用了这份活动区域）」这一套；
# 只取与这份活动区域对应的事件 / 坐标引入 / file 行 / territory 块，其它事件与配置一律不碰。
def _find_dog_base(root: Path) -> Path | None:
    try:
        if not root.is_dir():
            return None
        sub = root / "dog_territories"
        if sub.is_dir():
            return sub
        if any(root.glob("dog_territories_*.xml")):
            return root
    except OSError:
        return None
    return None


def _looks_animal_event(d: EventDraft) -> bool:
    nm = (d.name or "").lower()
    if nm.startswith(("animal", "dog", "wolf")):
        return True
    for c in d.children:
        low = (c.cls or "").lower()
        if "dog" in low or "wolf" in low or low.startswith("animal"):
            return True
    return False


@dataclass
class DogModCandidate:
    """一个已挂载（预设）模组里的狗狗类动物事件识别结果。"""
    mod: str = ""
    root: Path | None = None
    base: Path | None = None
    events_path: Path | None = None
    coords_path: Path | None = None
    env_path: Path | None = None
    territory_path: Path | None = None
    territory_rel: str = DEFAULT_TERRITORY_REL
    map_matched: bool = False
    event_names: list[str] = field(default_factory=list)
    event_defs: list[EventDraft] = field(default_factory=list)
    on_disk: dict[str, tuple[str, str, EventDraft]] = field(default_factory=dict)
    coords: list[CoordEntry] = field(default_factory=list)
    env_files: list[EnvFile] = field(default_factory=list)
    env_terrs: list[EnvTerritory] = field(default_factory=list)
    territories: list[Territory] = field(default_factory=list)
    n_territories: int = 0
    n_zones: int = 0
    notes: list[str] = field(default_factory=list)
    reason: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.event_names and self.territories and self.coords
                    and self.env_files and self.env_terrs and not self.reason)

    @property
    def missing_events(self) -> list[str]:
        return [n for n in self.event_names if n not in self.on_disk]

    @property
    def events_installed(self) -> bool:
        """事件是否都已在经济核心（已登记的事件文件里已有同名事件）。"""
        return bool(self.event_names) and all(n in self.on_disk for n in self.event_names)

    @property
    def disk_event_file(self) -> str:
        labels: list[str] = []
        for n in self.event_names:
            hit = self.on_disk.get(n)
            if hit is not None and hit[0] not in labels:
                labels.append(hit[0])
        return labels[0] if labels else ""


def identify_dog_mod(mod_name: str, root: Path | str | None, map_name: str = "",
                     disk_defs: dict | None = None) -> DogModCandidate:
    """识别单个模组目录里的狗狗类动物事件（严格：不是狗狗模组就写 reason 返回）。"""
    cand = DogModCandidate(mod=(mod_name or "").strip(),
                           root=Path(root) if root else None)
    if cand.root is None:
        cand.reason = "模组目录为空"
        return cand
    base = _find_dog_base(cand.root)
    if base is None:
        cand.reason = "没有 dog_territories 目录 / dog_territories_*.xml（不是狗狗类动物模组）"
        return cand
    cand.base = base
    events_p, coords_p, env_p = base / "events.xml", base / COORDS_FILE, base / ENV_FILE
    for p, nm in ((events_p, "events.xml"), (coords_p, COORDS_FILE), (env_p, ENV_FILE)):
        if not p.is_file():
            cand.reason = f"缺少 {nm}"
            return cand
    cand.events_path, cand.coords_path, cand.env_path = events_p, coords_p, env_p

    # 1) 活动区域：只认 dog_territories_*.xml，且必须匹配当前地图
    try:
        terr_cands = sorted(base.glob("dog_territories_*.xml"), key=lambda x: x.name.lower())
    except OSError:
        terr_cands = []
    if not terr_cands:
        cand.reason = "没有 dog_territories_*.xml（活动区域文件）"
        return cand
    keys = _map_keys(map_name)
    pick: Path | None = None
    if keys:
        for p in terr_cands:
            stem_s = p.stem[len("dog_territories_"):] if p.stem.lower().startswith("dog_territories_") else p.stem
            if re.sub(r"[^a-z0-9]", "", stem_s.lower()) in keys:
                pick = p
                cand.map_matched = True
                break
        if pick is None:
            cand.reason = (f"没有匹配当前地图「{map_name}」的 dog_territories_*.xml"
                           f"（只有 {'、'.join(p.name for p in terr_cands[:6])}）")
            return cand
    else:
        pick = terr_cands[0]
    cand.territory_path = pick
    cand.territory_rel = suggest_territory_rel(pick)

    try:
        ev_all = parse_event_defs(_read_text(events_p))
        coords_all = parse_coord_snippet(_read_text(coords_p))
        env_files_all, env_terrs_all = parse_env_snippet(_read_text(env_p))
    except (OSError, UnicodeDecodeError) as exc:
        cand.reason = f"读取模组配置失败：{exc}"
        return cand

    # 2) 事件：只取 events.xml 里定义、且 cfgeventspawns.xml 里挂出来的动物事件
    ev_by_name = {d.name: d for d in ev_all if d.name}
    coord_names = list(dict.fromkeys(c.name for c in coords_all if c.name in ev_by_name))
    animal_in_coords = [n for n in coord_names if _looks_animal_event(ev_by_name[n])]
    if animal_in_coords:
        dog_names = animal_in_coords
    elif coord_names:
        dog_names = coord_names
    else:
        dog_names = [d.name for d in ev_all if _looks_animal_event(d)]
    if not dog_names:
        cand.reason = "events.xml / cfgeventspawns.xml 里没识别到动物事件"
        return cand
    cand.event_names = dog_names
    cand.event_defs = [ev_by_name[n] for n in dog_names]
    want = set(dog_names)
    picked = [c for c in coords_all if c.name in want]
    if picked:
        cand.coords = [CoordEntry(name=c.name, self_closing=c.self_closing, raw=c.raw) for c in picked]
    else:
        cand.coords = [CoordEntry(name=n, self_closing=True) for n in dog_names]
        cand.notes.append(f"{COORDS_FILE} 里没有对应事件，已按事件名补默认引入")

    # 3) 活动区域内容
    try:
        cand.territories = parse_territories(_read_text(pick))
    except (OSError, UnicodeDecodeError) as exc:
        cand.reason = f"读取 {pick.name} 失败：{exc}"
        return cand
    if not cand.territories:
        cand.reason = f"{pick.name} 里没有解析到领地"
        return cand
    cand.n_territories = len(cand.territories)
    cand.n_zones = sum(len(t.zones) for t in cand.territories)

    # 4) 环境引入：只取引用这份活动区域的那一块（file path 对应 / territory usable 对应）
    stem = Path(cand.territory_rel).stem.lower()
    rel_low = cand.territory_rel.lower()
    files = [f for f in env_files_all
             if f.path.lower() == rel_low or Path(f.path).stem.lower() == stem]
    terrs = [t for t in env_terrs_all if (t.usable or "").lower() == stem]
    if not files and not terrs:
        cand.reason = (f"{ENV_FILE} 里没有引用 {cand.territory_rel}"
                       f"（<file path=…> / <territory><file usable=\"{stem}\" />）")
        return cand
    if not files:
        files = [EnvFile(path=cand.territory_rel)]
        cand.notes.append(f"{ENV_FILE} 里缺少 <file path=\"{cand.territory_rel}\" />，已按活动区域路径补齐")
    if not terrs:
        terrs = [env_territory_defaults(dog_names, cand.territory_rel, cand.mod)]
        cand.notes.append(f"{ENV_FILE} 里缺少引用 {stem} 的领地，已按事件名补默认领地")
    cand.env_files = [EnvFile(path=f.path) for f in files]
    cand.env_terrs = [EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                   usable=t.usable, extra=list(t.extra or [])) for t in terrs]

    # 5) 事件是否已在经济核心（安装经济核心文件导入过 / 托管事件文件里已有）
    defs = disk_defs if disk_defs is not None else {}
    for n in dog_names:
        hit = defs.get(n)
        if hit is not None:
            cand.on_disk[n] = hit
    return cand


def scan_preset_dog_mods(mods: list[tuple[str, Path]], map_name: str = "",
                         disk_defs: dict | None = None
                         ) -> tuple[list[DogModCandidate], list[DogModCandidate]]:
    """扫描当前已挂载（预设）模组：返回 (识别到的狗狗事件, 被跳过的模组及原因)。"""
    found: list[DogModCandidate] = []
    skipped: list[DogModCandidate] = []
    seen: set[str] = set()
    for mod_name, root in mods or []:
        cand = identify_dog_mod(mod_name, root, map_name, disk_defs)
        key = ""
        if cand.base is not None:
            try:
                key = str(cand.base.resolve()).lower()
            except OSError:
                key = str(cand.base).lower()
        if key:
            if key in seen:
                continue
            seen.add(key)
        (found if cand.ok else skipped).append(cand)
    found.sort(key=lambda c: c.mod.casefold())
    skipped.sort(key=lambda c: c.mod.casefold())
    return found, skipped


def describe_dog_candidate(cand: DogModCandidate, install_event: bool = True) -> str:
    """识别结果说明（弹窗详情 / 提示用）。"""
    lines: list[str] = []
    lines.append(f"模组：{cand.mod}" + (f"（{cand.base}）" if cand.base is not None else ""))
    if cand.reason or not cand.ok:
        lines.append("未识别：" + (cand.reason or "缺少事件 / 活动区域 / 引入"))
        return "\n".join(lines)
    ev_bits: list[str] = []
    for d in cand.event_defs:
        hit = cand.on_disk.get(d.name)
        if hit:
            state = f"已在经济核心：{hit[0]}"
        elif install_event:
            state = "未在经济核心，将写入 MOD_events 并登记"
        else:
            state = "未在经济核心（不安装，仅关联）"
        ev_bits.append(f"{d.name}（{len(d.children)} 种动物，{state}）")
    lines.append("事件：" + "；".join(ev_bits))
    lines.append(
        f"活动区域：{cand.territory_path.name}（{'匹配当前地图' if cand.map_matched else '未匹配当前地图'}）"
        f" → {cand.territory_rel}：{cand.n_territories} 个领地 / {cand.n_zones} 个区域")
    lines.append(f"事件的引入：{COORDS_FILE} → " + "、".join(c.name for c in cand.coords))
    fbits = "、".join(f.path for f in cand.env_files)
    tbits = "；".join(f"{t.name}（{t.typ} / {t.behavior} / usable={t.usable}）" for t in cand.env_terrs)
    lines.append(f"文件的引入：{ENV_FILE} → <file path=\"{fbits}\" /> + 领地 {tbits}")
    for n in cand.notes:
        lines.append("说明：" + n)
    return "\n".join(lines)


def plan_import_dog_mod(mission: Path | str | None, cand: DogModCandidate,
                        bundle_name: str = "",
                        install_event: bool = True) -> tuple[VE.Plan, dict]:
    """「识别预设模组」点添加：一次算好四块的写入计划（合并成一个 Plan）。

    * 事件：已在经济核心（安装经济核心文件导入过）的直接关联，不重写；
      不在的，install_event=True 时写进 MOD_events/BM_animal_events.xml 并登记，
      install_event=False 时不写（只做关联）；
    * 活动区域：整份写进 env/dog_territories.xml（已存在且不同则覆盖，先备份）；
    * 事件的引入 / 文件的引入：写入型合并（同名跳过 / 原地替换）。
    """
    plan = VE.Plan(ok=False)
    meta = {
        "events": list(cand.event_names),
        "territory_file": cand.territory_rel,
        "territories": [t.name for t in cand.env_terrs],
        "source": f"识别预设模组：{cand.mod}" + (f"（{cand.root}）" if cand.root else ""),
        "event_file": cand.disk_event_file,
        "install_event": bool(install_event),
    }
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan, meta
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan, meta
    if not cand.ok:
        plan.errors.append("识别结果不完整：" + (cand.reason or "缺少事件 / 活动区域 / 引入"))
        return plan, meta

    sub: list[tuple[str, VE.Plan]] = []
    missing = [d for d in cand.event_defs if d.name not in cand.on_disk]
    if missing and install_event:
        sub.append(("事件文件", plan_save_events(mission, missing, bundle_name=bundle_name,
                                                source=meta["source"])))
    elif missing:
        plan.notes.append("未勾选安装事件文件：事件未写入经济核心，可在第 1 页保存时补上")
    sub.append(("动物活动区域", plan_save_territory(mission, cand.territory_rel, cand.territories,
                                                    events=cand.event_names, group=bundle_name)))
    sub.append(("事件的引入", plan_save_coords(mission, cand.coords, group=bundle_name)))
    sub.append(("文件的引入", plan_save_env(mission, cand.env_files, cand.env_terrs,
                                            events=cand.event_names, group=bundle_name)))
    errs: list[str] = []
    for label, p in sub:
        if p.errors:
            errs += [f"{label}：{e}" for e in p.errors]
        for n in p.notes:
            if n not in plan.notes:
                plan.notes.append(n)
    if errs:
        plan.errors = errs
        return plan, meta
    plan.edits = [e for _l, p in sub for e in p.edits]
    plan.ok = True
    if not plan.edits:
        plan.notes.insert(0, "四块内容都已存在且一致，没有需要写入的改动（只登记到动物事件表）")
    return plan, meta


# ------------------------------------------------------------------ 清单
def manifest_path(mission: Path | str) -> Path:
    return Path(mission) / MANIFEST_FILE


def load_manifest(mission: Path | None) -> dict:
    empty = {"version": MANIFEST_VERSION, "bundles": []}
    if mission is None:
        return empty
    p = manifest_path(mission)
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
                       if isinstance(b, dict) and str(b.get("name") or "").strip()]
    return data


def save_manifest(mission: Path, data: dict) -> bool:
    try:
        p = manifest_path(mission)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(p)
        return True
    except OSError:
        return False


def upsert_bundle(mission: Path | None, *, name: str, events: list[str] | None = None,
                  event_file: str | None = None, territory_file: str | None = None,
                  territories: list[str] | None = None, source: str = "") -> dict | None:
    """把一条动物事件写进清单（按组名找同一条；新记录新建）。"""
    if mission is None or not Path(mission).is_dir():
        return None
    mission = Path(mission)
    name = (name or "").strip()
    if not name:
        return None
    data = load_manifest(mission)
    bundles = data["bundles"]
    b = next((x for x in bundles if str(x.get("name") or "").strip().lower() == name.lower()), None)
    if b is None:
        b = {"name": name, "event_file": "", "events": [], "territory_file": "",
             "territories": [], "source": source or "", "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        bundles.append(b)
    if event_file is not None and str(event_file).strip():
        b["event_file"] = str(event_file).replace("\\", "/").strip()
    if territory_file is not None and str(territory_file).strip():
        b["territory_file"] = str(territory_file).replace("\\", "/").strip()
    if events is not None:
        merged = [str(x) for x in (b.get("events") or []) if x]
        for e in events:
            s = str(e).strip()
            if s and s not in merged:
                merged.append(s)
        b["events"] = merged
    if territories is not None:
        merged_t = [str(x) for x in (b.get("territories") or []) if x]
        for t in territories:
            s = str(t).strip()
            if s and s not in merged_t:
                merged_t.append(s)
        b["territories"] = merged_t
    if source:
        b["source"] = source
    save_manifest(mission, data)
    return b


def remove_bundle(mission: Path | None, name: str) -> bool:
    if mission is None:
        return False
    mission = Path(mission)
    want = (name or "").strip().lower()
    if not want:
        return False
    data = load_manifest(mission)
    before = len(data["bundles"])
    data["bundles"] = [b for b in data["bundles"]
                       if str(b.get("name") or "").strip().lower() != want]
    if len(data["bundles"]) == before:
        return False
    return save_manifest(mission, data)


# ------------------------------------------------------------------ 事件定义读取 / 建议
def managed_events_path(mission: Path | str) -> Path:
    return Path(mission) / ce_doc.target_folder(Path(mission), "events") / MANAGED_EVENTS_FILE


def _foreign_event_files(mission: Path) -> list[tuple[str, Path]]:
    managed = managed_events_path(mission)
    out: list[tuple[str, Path]] = []
    for label, p in VE.registered_event_files(mission):
        try:
            if p.resolve() == managed.resolve():
                continue
        except OSError:
            pass
        out.append((label, p))
    return out


def event_defs_from_disk(mission: Path | None) -> dict[str, tuple[str, str, EventDraft]]:
    """托管 / 其它已登记事件文件里的动物事件定义：事件名 → (文件 label, origin, 定义)。"""
    if mission is None or not Path(mission).is_dir():
        return {}
    mission = Path(mission)
    files: list[tuple[str, str, Path]] = []
    mp = managed_events_path(mission)
    if mp.is_file():
        files.append((VE._rel(mission, mp), "managed", mp))
    for label, p in _foreign_event_files(mission):
        files.append((label, "foreign", p))
    defs: dict[str, tuple[str, str, EventDraft]] = {}
    for label, origin, fp in files:
        for d in parse_event_defs(_read_text(fp)):
            if d.name not in defs:
                defs[d.name] = (label, origin, d)
    return defs


def animal_suggestions_all(mission: Path | None) -> list[str]:
    """动物类名下拉建议：现有 Animal* 事件 / 含 Doggo_ / Animal_ 子项的事件里用过的类名。"""
    out: list[str] = []
    seen: set[str] = set()

    def _add(cls: str) -> None:
        c = (cls or "").strip()
        if c and c not in seen:
            seen.add(c)
            out.append(c)

    texts: list[str] = []
    if mission is not None and Path(mission).is_dir():
        mission = Path(mission)
        db = mission / "db" / EVENTS_FILE
        if db.is_file():
            texts.append(_read_text(db))
        mp = managed_events_path(mission)
        if mp.is_file():
            texts.append(_read_text(mp))
        for _label, fp in _foreign_event_files(mission):
            texts.append(_read_text(fp))
    for text in texts:
        for d in parse_event_defs(text):
            low = d.name.lower()
            cls_low = [c.cls.lower() for c in d.children]
            if (low.startswith("animal") or low.startswith("dog")
                    or any(c.startswith(("doggo", "animal_", "animal")) for c in cls_low)):
                for c in d.children:
                    _add(c.cls)
    return out


# ------------------------------------------------------------------ 写入：事件文件
def plan_save_events(mission: Path | str | None, drafts: list[EventDraft],
                     bundle_name: str | None = None, source: str = "") -> VE.Plan:
    """保存动物事件：新事件写进 ``MOD_events/BM_animal_events.xml`` 并登记 cfgeconomycore.xml；
    已在其它已登记事件文件里的同名事件就地更新那个文件（不重复建）。"""
    plan = VE.Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    if not drafts:
        plan.errors.append("至少添加 1 个动物事件（填写事件名并添加动物）")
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
            errs.append(f"{tag}：事件名只能用字母、数字、下划线，且不能以数字开头（例如 AnimalWildDog）")
        elif name in seen:
            errs.append(f"事件名「{name}」重复添加了，请合并或改名")
        if name:
            seen.add(name)
        cleaned.append(_check_event_draft(d, tag, errs))
    if errs:
        plan.errors = errs
        return plan

    managed = managed_events_path(mission)
    label = f"{managed.parent.name}/{MANAGED_EVENTS_FILE}"
    if managed.is_file():
        try:
            managed_text, m_enc, m_nl = VE._read(managed)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {label} 失败：{exc}")
            return plan
        if "</events>" not in managed_text:
            plan.errors.append(f"{label} 里找不到 </events> 结束标签，文件可能不完整")
            return plan
        managed_exists = True
    else:
        managed_text, m_enc, m_nl, managed_exists = CFG_EVENTS, "utf-8", "\n", False
    managed_names = _event_names(managed_text)

    foreign_texts: dict[str, tuple[str, str, str]] = {}
    foreign_owner: dict[str, str] = {}
    foreign_paths: dict[str, Path] = {}
    for flabel, fp in _foreign_event_files(mission):
        try:
            ftext, fenc, fnl = VE._read(fp)
        except (OSError, UnicodeDecodeError):
            continue
        foreign_paths[flabel] = fp
        foreign_texts[flabel] = (ftext, fenc, fnl)
        for n in _event_names(ftext):
            foreign_owner.setdefault(n, flabel)

    new_managed = managed_text
    managed_changed = False
    foreign_old: dict[str, str] = {}
    foreign_new: dict[str, str] = {}
    written_by_file: dict[str, list[str]] = {}

    for d in cleaned:
        if d.name in managed_names:
            replaced = _replace_event_block(new_managed, d)
            if replaced is None or replaced == new_managed:
                continue
            new_managed = replaced
            managed_changed = True
            written_by_file.setdefault(label, []).append(d.name)
        elif d.name in foreign_owner:
            flabel = foreign_owner[d.name]
            if flabel not in foreign_texts:
                continue
            ftext, _fenc, _fnl = foreign_texts[flabel]
            if flabel not in foreign_old:
                foreign_old[flabel] = ftext
                foreign_new[flabel] = ftext
            work = foreign_new[flabel]
            replaced = _replace_event_block(work, d)
            if replaced is None or replaced == work:
                continue
            foreign_new[flabel] = replaced
            written_by_file.setdefault(flabel, []).append(d.name)
        else:
            ind0, unit = VE._indent_events(new_managed)
            block = build_event_block(d, ind0, unit)
            new_managed = VE._insert_block(new_managed, "</events>", block, label)
            managed_names.add(d.name)
            managed_changed = True
            written_by_file.setdefault(label, []).append(d.name)

    group_name = str(bundle_name or "").strip()
    hdr = ""
    if managed_changed and new_managed != managed_text:
        # 事件文件开头写一行总览注释（只列本软件写入 / 管理的事件名）
        own = VE.ordered_event_names(new_managed)
        hdr = VE.event_comment(own, "动物事件", group=group_name)
        new_managed = VE.apply_header_comment(new_managed, hdr)
        plan.edits.append(VE.PlannedEdit(
            kind="events", path=managed, label=label, old_text=managed_text,
            new_text=new_managed, encoding=m_enc, newline=m_nl, exists=managed_exists,
            creates_file=not managed_exists,
            summary="写入动物事件：" + "、".join(written_by_file.get(label, [])[:6])))

    if managed_changed or managed_exists:
        ce_cmt = hdr or VE.event_comment(list(managed_names), "动物事件", group=group_name)
        ce_edit, ce_err = VE._register_ce_edit(mission, managed.parent.name,
                                               MANAGED_EVENTS_FILE, "events", comment=ce_cmt)
        if ce_err:
            plan.errors.append(ce_err)
        if ce_edit is not None:
            plan.edits.append(ce_edit)

    for flabel, ntext in foreign_new.items():
        otext = foreign_old[flabel]
        if ntext == otext:
            continue
        own = VE.our_file_event_names(mission, flabel, ntext, extra=written_by_file.get(flabel))
        hdr2 = VE.event_comment(own, "动物事件", group=group_name)
        ntext = VE.apply_header_comment(ntext, hdr2)
        if ntext == otext:
            continue
        foreign_new[flabel] = ntext
        ftext, fenc, fnl = foreign_texts[flabel]
        plan.edits.append(VE.PlannedEdit(
            kind="events", path=foreign_paths[flabel], label=flabel, old_text=otext,
            new_text=ntext, encoding=fenc, newline=fnl, exists=True, creates_file=False,
            summary="更新已登记事件文件里的事件：" + "、".join(written_by_file.get(flabel, [])[:6])))
        plan.notes.append(f"事件原本登记在 {flabel}，保存是就地更新该文件（自动备份），不会重复新建同名事件")

    if not plan.edits and not plan.errors:
        plan.ok = True
        plan.notes.append("事件没有变化，无需写入")
        return plan
    if not plan.errors:
        plan.notes.append("重启服务器后生效；接着到「动物活动区域」「事件的引入」「文件的引入」页补齐其余内容")
    plan.ok = not plan.errors
    return plan


# ------------------------------------------------------------------ 状态 / 删除
def installed_bundles(mission: Path | None) -> list[BundleStatus]:
    if mission is None or not Path(mission).is_dir():
        return []
    mission = Path(mission)
    data = load_manifest(mission)
    defs = event_defs_from_disk(mission)
    coord_names = set(read_coord_state(mission).keys())
    env_state = read_env_state(mission)
    env_paths = {p.lower() for p in env_state["files"]}
    env_terrs = {k.lower() for k in env_state["territories"]}
    out: list[BundleStatus] = []
    for b in data["bundles"]:
        name = str(b.get("name") or "").strip()
        events = [str(x) for x in (b.get("events") or []) if x]
        tfile = str(b.get("territory_file") or "").strip()
        terrs = [str(x) for x in (b.get("territories") or []) if x]
        st = BundleStatus(name=name, events=events,
                          event_file=str(b.get("event_file") or ""),
                          territory_file=tfile, territories=terrs,
                          source=str(b.get("source") or ""))
        st.missing_events = [e for e in events if e not in defs]
        if tfile:
            tp = mission / tfile
            if tp.is_file():
                ts = parse_territories(_read_text(tp))
                st.n_territories = len(ts)
                st.n_zones = sum(len(t.zones) for t in ts)
                st.territory_ok = st.n_zones > 0
        st.coords_missing = [e for e in events if e not in coord_names]
        if tfile and tfile.lower() not in env_paths:
            st.env_missing.append(f"file:{tfile}")
        for t in terrs:
            if t.lower() not in env_terrs:
                st.env_missing.append(f"territory:{t}")
        out.append(st)
    return out


def env_territories_from_state(mission: Path | None, names: list[str], territory_rel: str,
                               events: list[str] | tuple[str, ...] = (),
                               bundle_name: str = "") -> list[EnvTerritory]:
    """按领地名为当前动物事件准备「文件的引入」字段：地图里已有的读原文属性，没有给默认值。"""
    st = read_env_state(mission)
    found: dict[str, EnvTerritory] = {}
    if st["exists"]:
        _files, terrs = parse_env_snippet(st["text"])
        for t in terrs:
            found[t.name.lower()] = t
    out: list[EnvTerritory] = []
    for nm in names:
        t = found.get(str(nm).lower())
        if t is None:
            t = env_territory_defaults(events, territory_rel, bundle_name)
            t.name = str(nm)
        out.append(t)
    return out


def describe_bundle(st: BundleStatus) -> str:
    bits: list[str] = []
    bits.append(f"事件 {len(st.events)} 个" + (f"（缺 {len(st.missing_events)}）" if st.missing_events else ""))
    bits.append(f"活动区域 {st.n_territories} 领地 / {st.n_zones} 区域" if st.territory_ok
                else "活动区域缺失")
    bits.append("事件引入完整" if not st.coords_missing else f"缺事件引入 {len(st.coords_missing)}")
    bits.append("文件引入完整" if not st.env_missing else f"缺文件引入 {len(st.env_missing)}")
    return " · ".join(bits)


def delete_bundle(mission: Path | str | None, name: str) -> VE.ApplyResult:
    """删除一条动物事件：剪掉事件块 / 坐标引入 / 环境引入，删活动区域文件（先备份），移出清单。"""
    res = VE.ApplyResult(ok=False)
    if mission is None or not Path(mission).is_dir():
        res.errors.append("还没有地图配置目录")
        return res
    mission = Path(mission)
    data = load_manifest(mission)
    want = (name or "").strip()
    b = next((x for x in data["bundles"]
              if str(x.get("name") or "").strip().lower() == want.lower()), None)
    if b is None:
        res.errors.append(f"动物事件清单里没有「{want}」")
        return res
    events = [str(x) for x in (b.get("events") or []) if x]
    tfile = str(b.get("territory_file") or "").strip()
    terrs = [str(x) for x in (b.get("territories") or []) if x]
    others = [x for x in data["bundles"] if x is not b]
    other_files = {str(x.get("territory_file") or "").strip().lower() for x in others}
    other_terrs = {str(t).strip().lower() for x in others for t in (x.get("territories") or [])}

    plan = VE.Plan(ok=True)
    plan.mission = mission

    # 1) 事件文件：托管 + 其它已登记事件文件里剪掉同名事件块
    remaining = list(events)
    cands: list[tuple[str, Path]] = []
    mp = managed_events_path(mission)
    if mp.is_file():
        cands.append((f"{mp.parent.name}/{MANAGED_EVENTS_FILE}", mp))
    cands.extend(_foreign_event_files(mission))
    for label, fp in cands:
        if not remaining:
            break
        try:
            old_text, enc, nl = VE._read(fp)
        except (OSError, UnicodeDecodeError):
            continue
        work = old_text
        removed: list[str] = []
        for nm in list(remaining):
            if nm not in _event_names(work):
                continue
            span = VE._find_event_span(work, nm)
            if span is None:
                continue
            nxt = VE._cut_block(work, span[0], span[1])
            if nxt == work:
                continue
            work = nxt
            removed.append(nm)
        if not removed:
            continue
        own = (VE.ordered_event_names(work) if fp == mp
               else VE.our_file_event_names(mission, label, work))
        work = VE.apply_header_comment(work, VE.event_comment(own, "动物事件", group=want))
        plan.edits.append(VE.PlannedEdit(
            kind="events", path=fp, label=label, old_text=old_text, new_text=work,
            encoding=enc, newline=nl, exists=True, creates_file=False,
            summary="删除动物事件：" + "、".join(removed[:6])))
        remaining = [x for x in remaining if x not in removed]

    # 1b) 托管事件文件删空了 → 文件删掉、经济核心登记也移除
    drop_managed = False
    if mp.is_file():
        managed_work = next((e.new_text for e in plan.edits if e.path == mp), None)
        if managed_work is None:
            managed_work = _read_text(mp)
        if managed_work and not _event_names(managed_work):
            drop_managed = True
            ce_path = mission / CE_CONFIG
            if ce_path.is_file():
                try:
                    ctext, cenc, cnl = VE._read(ce_path)
                except (OSError, UnicodeDecodeError):
                    ctext = ""
                if ctext and "<economycore" in ctext:
                    doc = ce_doc.CeDoc(ctext)
                    changed, msg = doc.remove_file(mp.parent.name, MANAGED_EVENTS_FILE)
                    new_ce = doc.render() if changed else ctext
                    if changed and new_ce != ctext:
                        plan.edits.append(VE.PlannedEdit(
                            kind="ce", path=ce_path, label=CE_CONFIG, old_text=ctext,
                            new_text=new_ce, encoding=cenc, newline=cnl, exists=True,
                            creates_file=False, summary=f"移除经济核心登记（{msg}）"))

    # 2) 事件的引入：剪掉 cfgeventspawns.xml 里同名 <event> 项
    cpath = mission / COORDS_FILE
    if cpath.is_file():
        try:
            ctext, cenc, cnl = VE._read(cpath)
        except (OSError, UnicodeDecodeError):
            ctext = ""
        if ctext:
            work = ctext
            cut: list[str] = []
            for nm in events:
                span = VE._find_event_span(work, nm)
                if span is None:
                    continue
                nxt = VE._cut_block(work, span[0], span[1])
                if nxt != work:
                    work = nxt
                    cut.append(nm)
            if cut:
                plan.edits.append(VE.PlannedEdit(
                    kind="coords", path=cpath, label=COORDS_FILE, old_text=ctext,
                    new_text=work, encoding=cenc, newline=cnl, exists=True,
                    creates_file=False, summary="删除事件引入：" + "、".join(cut[:6])))

    # 3) 文件的引入：剪掉 cfgenvironment.xml 里的领地块与 file 行
    epath = mission / ENV_FILE
    if epath.is_file():
        try:
            etext, eenc, enl = VE._read(epath)
        except (OSError, UnicodeDecodeError):
            etext = ""
        if etext:
            work = etext
            cut_bits: list[str] = []
            for t in terrs:
                if t.lower() in other_terrs:
                    continue
                st = parse_env_state(work)
                hit = next(((s, e) for s, e, nm in st["territory_blocks"]
                            if nm.lower() == t.lower()), None)
                if hit is not None:
                    nxt = VE._cut_block(work, hit[0], hit[1])
                    if nxt != work:
                        work = nxt
                        cut_bits.append(f"领地 {t}")
            if tfile and tfile.lower() not in other_files:
                st = parse_env_state(work)
                hit = next(((s, e) for p, s, e in st["files"]
                            if p.lower() == tfile.lower()), None)
                if hit is not None:
                    nxt = VE._cut_block(work, hit[0], hit[1])
                    if nxt != work:
                        work = nxt
                        cut_bits.append(f"文件 {tfile}")
            if cut_bits:
                plan.edits.append(VE.PlannedEdit(
                    kind="env", path=epath, label=ENV_FILE, old_text=etext, new_text=work,
                    encoding=eenc, newline=enl, exists=True, creates_file=False,
                    summary="删除文件引入：" + "、".join(cut_bits[:4])))

    if plan.edits:
        res = VE.apply_plan(plan)
        if not res.ok:
            return res
    else:
        res = VE.ApplyResult(ok=True)

    # 4) 活动区域文件：没有别的动物事件共用就删掉（先备份）；托管事件文件删空了也删掉
    if drop_managed and mp.is_file():
        tag = time.strftime("%Y%m%d-%H%M%S")
        bak = None
        try:
            from . import snapshots as _bk
            bak = _bk.snapshot_before_write(mp, tag=tag)
        except Exception:  # noqa: BLE001
            bak = mp.with_name(f"{mp.name}.bak_{tag}")
            n = 1
            while bak.exists():
                n += 1
                bak = mp.with_name(f"{mp.name}.bak_{tag}_{n}")
            shutil.copy2(mp, bak)
        try:
            mp.unlink()
            if bak is not None:
                res.backups.append(bak)
            res.lines.append(f"{VE._rel(mission, mp)}：动物事件已删空，移除托管事件文件"
                             f"（{'已备份为 ' + bak.name if bak is not None else '写前状态已记入 备份/'}）")
        except OSError as exc:
            res.errors.append(f"删除 {VE._rel(mission, mp)} 失败：{exc}")
    if tfile and tfile.lower() not in other_files:
        tp = mission / tfile
        if tp.is_file():
            tag = time.strftime("%Y%m%d-%H%M%S")
            bak = None
            try:
                from . import snapshots as _bk2
                bak = _bk2.snapshot_before_write(tp, tag=tag)
            except Exception:  # noqa: BLE001
                bak = tp.with_name(f"{tp.name}.bak_{tag}")
                n = 1
                while bak.exists():
                    n += 1
                    bak = tp.with_name(f"{tp.name}.bak_{tag}_{n}")
                shutil.copy2(tp, bak)
            try:
                tp.unlink()
                if bak is not None:
                    res.backups.append(bak)
                res.lines.append(f"{tfile}：删除活动区域文件"
                                 f"（{'原文件已备份为 ' + bak.name if bak is not None else '写前状态已记入 备份/'}）")
            except OSError as exc:
                res.errors.append(f"删除 {tfile} 失败：{exc}")

    # 5) 清单里移除这条动物事件
    if remove_bundle(mission, want):
        res.lines.append(f"动物事件清单（{MANIFEST_FILE}）：移除「{want}」")
    else:
        res.lines.append(f"动物事件清单（{MANIFEST_FILE}）：未找到「{want}」记录")

    VE.clear_parse_cache()
    res.ok = not res.errors
    return res
