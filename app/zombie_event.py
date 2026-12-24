"""地图配置 ·「丧尸事件」纯逻辑层（无 Qt 依赖，可单测）。

丧尸（Infected）事件与动物事件（@DayZ-Dog）是同一套四块机制，但它是**原版地图自带**：

1. 事件文件   ``db/events.xml`` 里的 ``<event name="InfectedVillage">…</event>``
   - 原版已有事件：保存时就地更新 ``db/events.xml`` 里那个块（自动备份），不重复新建；
   - 新事件：写进 ``MOD_events/BM_zombie_events.xml`` 并登记 ``cfgeconomycore.xml``；
2. 活动区域（env）``env/zombie_territories.xml`` 是**多个事件共用的一个文件**：
   ``<territory color="…"><zone name="InfectedVillage" …/></territory>``，
   ``zone name`` 就是事件名 → **按事件名做写入型合并**：只换 / 加 / 删本组事件的 ``<zone>`` 行，
   其它事件的区域、领地颜色、缩进、换行逐字节保留；
3. 事件的引入  ``cfgeventspawns.xml`` 片段 ``<event name="InfectedVillage" />``
   → 复用动物的写入型合并（同名已存在跳过）；
4. 文件的引入  ``cfgenvironment.xml`` 片段 ``<file path="env/zombie_territories.xml" />`` +
   ``<territory … name="ZombieTest" …><file usable="zombie_territories" /></territory>``
   → 复用动物的写入型合并（原版地图通常已存在，保存时直接跳过）。

安装清单 ``BM_zombie_events.json`` 记在包根：每条「丧尸事件」= 组名 + 事件名 + 活动区域文件 +
领地 + **首次保存前的原样快照（orig）**。删除时按清单把本软件新增的内容撤掉、
把改过的原版内容按 orig 还原（事件块 / 区域行 / 坐标引入 / 环境引入）。
"""
from __future__ import annotations

import json
import math
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import animal_event as AE
from . import ce_doc
from . import vehicle_event as VE

EVENTS_FILE = VE.EVENTS_FILE
COORDS_FILE = VE.COORDS_FILE
CE_CONFIG = VE.CE_CONFIG
ENV_FILE = AE.ENV_FILE

MANAGED_EVENTS_FILE = "BM_zombie_events.xml"
MANIFEST_FILE = "BM_zombie_events.json"
MANIFEST_VERSION = 1
DEFAULT_TERRITORY_REL = "env/zombie_territories.xml"
DEFAULT_ENV_TERRITORY = "ZombieTest"
ZOMBIE_BEHAVIOR = "DZdomesticGroupBeh"

XML_DECL = VE.XML_DECL
CFG_EVENTS = VE.CFG_EVENTS
CFG_COORDS = VE.CFG_COORDS

NAME_RE = VE.NAME_RE
_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_DIGITS_RE = re.compile(r"^\d+$")

# 数据模型直接复用动物事件那一套（事件定义 / 区域 / 领地 / 引入 / 状态）
EventDraft = AE.EventDraft
ZombiePick = AE.AnimalPick
Zone = AE.Zone
EnvFile = AE.EnvFile
EnvTerritory = AE.EnvTerritory
CoordEntry = AE.CoordEntry
BundleStatus = AE.BundleStatus

# 事件的引入 / 环境解析直接复用动物事件那一套（写入型合并，与物种无关）
def plan_save_coords(mission, entries, *, group: str = ""):
    return AE.plan_save_coords(mission, entries, label="丧尸事件", group=group)


read_coord_state = AE.read_coord_state
read_env_state = AE.read_env_state
parse_env_state = AE.parse_env_state
parse_env_snippet = AE.parse_env_snippet


@dataclass
class ZTerritory:
    """丧尸活动区域里的一个领地（对应 zombie_territories.xml 的一个 <territory> 块）。"""
    color: str = "3556750600"
    zones: list[AE.Zone] = field(default_factory=list)
    orig_color: str = ""      # 磁盘上原来那个块的 color（新加的领地留空）


@dataclass
class ZombieSummary:
    """「载入地图丧尸事件」列表里的一项。"""
    name: str = ""
    label: str = ""           # 事件所在文件（db/events.xml / MOD_events/…）
    origin: str = "db"
    n_children: int = 0
    n_zones: int = 0
    coord: bool = False
    draft: AE.EventDraft = field(default_factory=AE.EventDraft)


# ------------------------------------------------------------------ 事件来源 / 解析
def managed_events_path(mission: Path | str) -> Path:
    return Path(mission) / ce_doc.target_folder(Path(mission), "events") / MANAGED_EVENTS_FILE


def _key(p: Path) -> str:
    try:
        return str(p.resolve()).lower()
    except OSError:
        return str(p).lower()


def _event_sources(mission: Path) -> list[tuple[str, str, Path]]:
    """事件文件（优先级：托管 > 已登记 events > db/events.xml）：(label, origin, path)。"""
    out: list[tuple[str, str, Path]] = []
    seen: set[str] = set()

    def add(label: str, origin: str, p: Path) -> None:
        if not p.is_file():
            return
        k = _key(p)
        if k in seen:
            return
        seen.add(k)
        out.append((label, origin, p))

    mp = managed_events_path(mission)
    add(VE._rel(mission, mp), "managed", mp)
    for label, p in VE.registered_event_files(mission):
        add(label, "managed" if _key(p) == _key(mp) else "foreign", p)
    add(f"db/{EVENTS_FILE}", "db", mission / "db" / EVENTS_FILE)
    return out


def _label_paths(mission: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    mp = managed_events_path(mission)
    out[VE._rel(mission, mp)] = mp
    for label, _o, p in _event_sources(mission):
        out[label] = p
    out[f"db/{EVENTS_FILE}"] = mission / "db" / EVENTS_FILE
    return out


def looks_zombie_event(d: AE.EventDraft) -> bool:
    """像丧尸事件：名字以 Infected 开头 / 含 zombie，或子项是 Zmb* / Zombie* 类。"""
    nm = (d.name or "").lower()
    if nm.startswith("infected") or "zombie" in nm:
        return True
    for c in d.children:
        low = (c.cls or "").lower()
        if low.startswith(("zmb", "zombie", "infected")):
            return True
    return False


def all_event_defs(mission: Path | None) -> dict[str, tuple[str, str, AE.EventDraft]]:
    """地图里所有生效的事件定义：事件名 → (文件 label, origin, 定义)。"""
    if mission is None or not Path(mission).is_dir():
        return {}
    mission = Path(mission)
    out: dict[str, tuple[str, str, AE.EventDraft]] = {}
    for label, origin, fp in _event_sources(mission):
        for d in AE.parse_event_defs(AE._read_text(fp)):
            if d.name and d.name not in out:
                out[d.name] = (label, origin, d)
    return out


def zombie_event_defs(mission: Path | None) -> dict[str, tuple[str, str, AE.EventDraft]]:
    """只留丧尸类事件（给「载入地图丧尸事件」列表用）。"""
    return {k: v for k, v in all_event_defs(mission).items() if looks_zombie_event(v[2])}


def zombie_suggestions(mission: Path | None) -> list[str]:
    """僵尸类名下拉建议：地图现有丧尸事件里用过的 Zmb* 类名。"""
    out: list[str] = []
    seen: set[str] = set()
    for _nm, (_label, _o, d) in zombie_event_defs(mission).items():
        for c in d.children:
            cls = (c.cls or "").strip()
            if cls and cls not in seen:
                seen.add(cls)
                out.append(cls)
    return out


# ------------------------------------------------------------------ 活动区域（共用 env/zombie_territories.xml）
def _read_territories_text(mission: Path, rel: str) -> tuple[bool, str, str, str]:
    """返回 (是否存在, 文本, 编码, 换行)。"""
    p = mission / rel
    if not p.is_file():
        return False, "", "utf-8", "\n"
    try:
        text, enc, nl = VE._read(p)
        return True, text, enc, nl
    except (OSError, UnicodeDecodeError):
        return False, "", "utf-8", "\n"


def read_zone_state(mission: Path | None, rel: str = DEFAULT_TERRITORY_REL) -> dict:
    """读共用活动区域文件：{exists, text, enc, nl, territories:[ZTerritory], counts:{事件名: 区域数}}。"""
    out: dict = {"exists": False, "text": "", "enc": "utf-8", "nl": "\n",
                 "territories": [], "counts": {}}
    if mission is None or not Path(mission).is_dir():
        return out
    rel_n = _norm_rel(rel) or DEFAULT_TERRITORY_REL
    exists, text, enc, nl = _read_territories_text(Path(mission), rel_n)
    if not exists:
        return out
    terrs: list[ZTerritory] = []
    counts: dict[str, int] = {}
    for t in AE.parse_territories(text):
        terrs.append(ZTerritory(color=t.color, zones=list(t.zones), orig_color=t.color))
        for z in t.zones:
            counts[z.name] = counts.get(z.name, 0) + 1
    out.update(exists=True, text=text, enc=enc, nl=nl, territories=terrs, counts=counts)
    return out


def _norm_rel(rel: str) -> str:
    return (rel or "").strip().replace("\\", "/").strip("/")


def read_event_zones(mission: Path | None, events: list[str] | tuple[str, ...],
                     rel: str = DEFAULT_TERRITORY_REL) -> list[ZTerritory]:
    """从共用活动区域文件里取出属于本组事件（zone name ∈ events）的区域，按领地分块。"""
    want = {(e or "").strip() for e in (events or []) if (e or "").strip()}
    if not want:
        return []
    st = read_zone_state(mission, rel)
    out: list[ZTerritory] = []
    for t in st["territories"]:
        zs = [Zone(**vars(z)) for z in t.zones if z.name in want]
        if zs:
            out.append(ZTerritory(color=t.color, zones=zs, orig_color=t.orig_color))
    return out


def zone_line(z: AE.Zone, indent: str = "        ") -> str:
    """一行 <zone>（属性顺序 / 写法与原版 zombie_territories.xml 完全一致）。"""
    return (f'{indent}<zone name="{AE._xml_attr(z.name)}" smin="{AE._xml_attr(z.smin or "0")}" '
            f'smax="{AE._xml_attr(z.smax or "0")}" dmin="{AE._xml_attr(z.dmin or "0")}" '
            f'dmax="{AE._xml_attr(z.dmax or "0")}" x="{AE._xml_attr(z.x)}" '
            f'z="{AE._xml_attr(z.z)}" r="{AE._xml_attr(z.r)}"/>')


def _check_zones(events: list[str], territories: list[ZTerritory], errs: list[str]) -> list[ZTerritory]:
    want = [e for e in (events or []) if e]
    wset = set(want)
    out: list[ZTerritory] = []
    if not territories:
        errs.append("至少添加 1 个领地（每个领地至少 1 个区域）")
        return out
    for i, t in enumerate(territories, 1):
        color = (t.color or "").strip()
        if not color:
            color = "3556750600"
        if not _DIGITS_RE.match(color):
            errs.append(f"领地 #{i}：颜色只能是数字（原版是数字 color，例如 2193199729）")
            continue
        zones: list[AE.Zone] = []
        for j, z in enumerate(t.zones, 1):
            xs, zs, rs = (z.x or "").strip(), (z.z or "").strip(), (z.r or "").strip()
            if not xs and not zs and not rs:
                continue
            nm = (z.name or "").strip() or (want[0] if want else "")
            if not nm:
                errs.append(f"领地 #{i} 第 {j} 个区域：先填事件名（先在「丧尸事件」页填事件名）")
                continue
            if nm not in wset:
                errs.append(f"领地 #{i} 第 {j} 个区域：事件名「{nm}」不在本组事件里"
                            f"（可选：{'、'.join(want[:4])}）")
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
                errs.append(f"领地 #{i} 第 {j} 个区域：X / Z / 半径 必须是数字（当前 {xs} , {zs} , {rs}）")
                continue
            if float(rs) <= 0:
                errs.append(f"领地 #{i} 第 {j} 个区域：半径要大于 0（当前 {rs}）")
                continue
            nums: dict[str, str] = {}
            bad_num = ""
            for key, dflt in (("smin", "0"), ("smax", "0"), ("dmin", "0"), ("dmax", "0")):
                raw = (getattr(z, key) or dflt).strip() or dflt
                if not _NUM_RE.match(raw):
                    bad_num = f"{key}={raw}"
                    break
                nums[key] = raw
            if bad_num:
                errs.append(f"领地 #{i} 第 {j} 个区域：{bad_num} 必须是数字")
                continue
            zones.append(Zone(x=xs, z=zs, r=rs, name=nm, smin=nums["smin"], smax=nums["smax"],
                              dmin=nums["dmin"], dmax=nums["dmax"]))
        if not zones:
            errs.append(f"领地 #{i} 还没有有效区域（至少填 1 个 X / Z / 半径）")
            continue
        out.append(ZTerritory(color=color, zones=zones, orig_color=(t.orig_color or "").strip()))
    return out


def _iter_territory_blocks(text: str):
    """遍历顶层 ``<territory …>…</territory>``：(start, end, color, 原文块)；跳过注释。"""
    spans = AE._comment_spans(text)
    for m in AE._TERR_RE.finditer(text):
        if AE._in_spans(m.start(), spans):
            continue
        a = VE._attrs(m.group(1))
        yield m.start(), m.end(), (a.get("color") or "").strip(), m.group(0)


def _rebuild_block(block: str, color: str, evset: set[str],
                   new_zones: list[AE.Zone] | None, zone_indent: str,
                   comment: str = "") -> str:
    """重写一个 <territory> 块：只动 zone name ∈ evset 的 <zone> 行；new_zones=None 不改。

    返回 "" 表示这个领地已经没有任何区域 → 整块去掉。
    """
    if new_zones is None:
        return block
    open_end = block.find(">") + 1
    close_idx = block.rfind("</territory")
    if open_end <= 0 or close_idx < open_end:
        return block
    open_tag = block[:open_end]
    if color and f'color="{color}"' not in open_tag:
        open_tag = re.sub(r'color\s*=\s*"[^"]*"', f'color="{color}"', open_tag, count=1)
    inner = block[open_end:close_idx]
    closing = block[close_idx:]
    # 本组事件的 <zone> 行跟新内容一模一样 → 不动这个块（不写盘、不加注释）
    old_lines: list[str] = []
    for m in AE._ZONE_RE.finditer(inner):
        za = VE._attrs(m.group(1))
        if (za.get("name") or "").strip() in evset:
            old_lines.append(m.group(0).strip())
    if old_lines == [zone_line(z, zone_indent).strip() for z in (new_zones or [])]:
        return block
    spans: list[tuple[int, int]] = []
    for m in AE._ZONE_RE.finditer(inner):
        a = VE._attrs(m.group(1))
        if (a.get("name") or "").strip() not in evset:
            continue
        ls = inner.rfind("\n", 0, m.start()) + 1
        if ls > 0:
            prev_ls = inner.rfind("\n", 0, ls - 1) + 1
            if VE._ENTRY_COMMENT_RE.match(inner[prev_ls:ls].rstrip("\r")):
                ls = prev_ls
        le = inner.find("\n", m.end())
        le = len(inner) if le < 0 else le + 1
        if spans and ls < spans[-1][1]:
            continue
        spans.append((ls, le))
    zone_text = "".join(zone_line(z, zone_indent) + "\n" for z in (new_zones or []))
    if zone_text and comment:
        zone_text = f"{zone_indent}{comment}\n" + zone_text
    if spans:
        out: list[str] = []
        cursor = 0
        inserted = False
        for ls, le in spans:
            out.append(inner[cursor:ls])
            if not inserted:
                out.append(zone_text)
                inserted = True
            cursor = max(cursor, le)
        out.append(inner[cursor:])
        new_inner = "".join(out)
    else:
        if not zone_text:
            return block
        ls = inner.rfind("\n") + 1
        if inner[ls:].strip() == "":
            new_inner = inner[:ls] + zone_text + inner[ls:]
        else:
            pad = "\n" if (inner and not inner.endswith("\n")) else ""
            new_inner = inner + pad + zone_text
    if "<zone" not in new_inner:
        return ""
    return open_tag + new_inner + closing


def _new_territory_block(t: ZTerritory, terr_indent: str, zone_indent: str,
                         comment: str = "") -> str:
    lines = []
    if comment:
        lines.append(f"{terr_indent}{comment}")
    lines.append(f'{terr_indent}<territory color="{AE._xml_attr(t.color)}">')
    lines += [zone_line(z, zone_indent) for z in t.zones]
    lines.append(f"{terr_indent}</territory>")
    return "\n".join(lines)


def _apply_text_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    for start, end, repl in sorted(edits, key=lambda x: (-x[0], -x[1])):
        text = text[:start] + repl + text[end:]
    return text


def _rewrite_zones(old_text: str, events: list[str], cleaned: list[ZTerritory],
                   group: str = "") -> str:
    """按事件名重写共用活动区域文件：只换 / 加 / 删本组事件的 <zone>，其余逐字节保留。"""
    cmt = VE.event_comment(events, "丧尸事件", group=group)
    zone_indent = AE._detect_line_indent(old_text, r"^[ \t]*<zone\b", "        ") if old_text else "        "
    # 用 <territory(空白|>) 而不是 \b：\b 会把根标签 <territory-type> 也当成领地块，缩进探测成空串
    terr_indent = AE._detect_line_indent(old_text, r"^[ \t]*<territory[ \t>]", "    ") if old_text else "    "
    if not old_text.strip():
        lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<territory-type>"]
        for t in cleaned:
            if cmt:
                lines.append(f"{terr_indent}{cmt}")
            lines.append(f'{terr_indent}<territory color="{AE._xml_attr(t.color)}">')
            lines += [zone_line(z, zone_indent) for z in t.zones]
            lines.append(f"{terr_indent}</territory>")
        lines.append("</territory-type>")
        return "\n".join(lines) + "\n"

    evset = set(events)
    cards = list(cleaned)
    used = [False] * len(cards)
    edits: list[tuple[int, int, str]] = []
    for start, end, color, blk in _iter_territory_blocks(old_text):
        card_i = None
        for i, t in enumerate(cards):
            if used[i]:
                continue
            if color and (t.orig_color or "").strip() == color:
                card_i = i
                break
        if card_i is not None:
            used[card_i] = True
            nb = _rebuild_block(blk, cards[card_i].color, evset, cards[card_i].zones,
                                zone_indent, cmt)
        else:
            nb = _rebuild_block(blk, color, evset, [], zone_indent, cmt)
        if nb == blk:
            continue
        if nb == "":
            ls = old_text.rfind("\n", 0, start) + 1
            cut_from = start
            if old_text[ls:start].strip() == "":
                cut_from = ls
                if ls > 0:
                    pls = old_text.rfind("\n", 0, ls - 1) + 1
                    if VE._ENTRY_COMMENT_RE.match(old_text[pls:ls].rstrip("\r")):
                        cut_from = pls
            le = old_text.find("\n", end)
            le = len(old_text) if le < 0 else le + 1
            edits.append((cut_from, le, ""))
        else:
            edits.append((start, end, nb))
    new_text = _apply_text_edits(old_text, edits)

    add_blocks = [_new_territory_block(t, terr_indent, zone_indent, cmt)
                  for i, t in enumerate(cards) if not used[i]]
    if add_blocks:
        idx = new_text.rfind("</territory-type>")
        if idx < 0:
            raise ValueError("zombie_territories.xml 里找不到 </territory-type> 结束标签")
        ls = new_text.rfind("\n", 0, idx) + 1
        lead = new_text[ls:idx]
        ins = "\n".join(add_blocks)
        if lead.strip() == "":
            new_text = new_text[:ls] + ins + "\n" + new_text[ls:]
        else:
            new_text = new_text[:idx] + "\n" + ins + "\n" + new_text[idx:]
    return new_text


def plan_save_zones(mission: Path | str | None, rel: str, events: list[str],
                    territories: list[ZTerritory], *, group: str = "") -> VE.Plan:
    """保存丧尸活动区域：写入型合并进共用文件（默认 env/zombie_territories.xml）。"""
    plan = VE.Plan(ok=False)
    if mission is None:
        plan.errors.append("还没有地图配置目录")
        return plan
    mission = Path(mission)
    plan.mission = mission
    if not mission.is_dir():
        plan.errors.append(f"地图配置目录不存在：{mission}")
        return plan
    rel_n = _norm_rel(rel) or DEFAULT_TERRITORY_REL
    if rel_n.startswith("/") or ".." in rel_n.split("/") or ":" in rel_n:
        plan.errors.append(f"活动区域文件路径不合法：{rel}")
        return plan
    if not rel_n.lower().startswith("env/"):
        plan.errors.append(f"活动区域文件必须放在 env/ 目录下（例如 env/zombie_territories.xml，当前 {rel_n}）")
        return plan
    if not rel_n.lower().endswith(".xml"):
        plan.errors.append(f"活动区域文件名要以 .xml 结尾（当前 {rel_n}）")
        return plan
    evs = [e for e in ((x or "").strip() for x in (events or [])) if e]
    if not evs:
        plan.errors.append("至少添加 1 个丧尸事件（先在「丧尸事件」页填事件名）")
        return plan
    errs: list[str] = []
    cleaned = _check_zones(evs, territories, errs)
    if errs:
        plan.errors = errs
        return plan

    target = mission / rel_n
    exists, old_text, enc, nl = _read_territories_text(mission, rel_n)
    if exists and "</territory-type>" not in old_text:
        plan.errors.append(f"{rel_n} 里找不到 </territory-type> 结束标签，文件可能不完整")
        return plan
    try:
        new_text = _rewrite_zones(old_text, evs, cleaned, group)
    except ValueError as exc:
        plan.errors.append(str(exc))
        return plan
    if exists and new_text == old_text:
        plan.ok = True
        plan.notes.append("活动区域没有变化，无需写入")
        return plan
    n_zones = sum(len(t.zones) for t in cleaned)
    plan.edits.append(VE.PlannedEdit(
        kind="territory", path=target, label=rel_n, old_text=old_text, new_text=new_text,
        encoding=enc, newline=nl, exists=exists, creates_file=not exists,
        summary=f"写入 {len(cleaned)} 个领地 / {n_zones} 个区域（事件 {'、'.join(evs[:4])}；"
                "只改本组事件的 <zone>，其余逐字节保留）"))
    plan.ok = True
    return plan


def restore_zones_text(text: str, events: list[str],
                       zones_orig: list[dict]) -> str:
    """删除组时把共用活动区域文件里本组事件的 <zone> 换回原始行（zones_orig 为空 = 全部删掉）。"""
    evset = set(events)
    zone_indent = AE._detect_line_indent(text, r"^[ \t]*<zone\b", "        ")
    terr_indent = AE._detect_line_indent(text, r"^[ \t]*<territory[ \t>]", "    ")
    by_color: dict[str, list[str]] = {}
    for item in zones_orig or []:
        color = str(item.get("color") or "").strip()
        by_color.setdefault(color, []).extend(str(x) for x in (item.get("zones") or []))
    edits: list[tuple[int, int, str]] = []
    seen_colors: set[str] = set()
    for start, end, color, blk in _iter_territory_blocks(text):
        has_ours = any(((VE._attrs(m.group(1)).get("name") or "").strip() in evset)
                       for m in AE._ZONE_RE.finditer(blk))
        raw_lines = by_color.get(color) if color not in seen_colors else None
        if raw_lines is not None:
            seen_colors.add(color)
        if not has_ours and not raw_lines:
            continue
        nb = _restore_block(blk, raw_lines or [], evset, zone_indent)
        if nb == blk:
            continue
        if nb == "":
            ls = text.rfind("\n", 0, start) + 1
            cut_from = start
            if text[ls:start].strip() == "":
                cut_from = ls
                if ls > 0:
                    pls = text.rfind("\n", 0, ls - 1) + 1
                    if VE._ENTRY_COMMENT_RE.match(text[pls:ls].rstrip("\r")):
                        cut_from = pls
            le = text.find("\n", end)
            le = len(text) if le < 0 else le + 1
            edits.append((cut_from, le, ""))
        else:
            edits.append((start, end, nb))
    new_text = _apply_text_edits(text, edits)
    # 原块被删掉的领地：把原始行补成新领地块
    missing = [(c, lines) for c, lines in by_color.items() if c not in seen_colors and lines]
    if missing:
        blocks: list[str] = []
        for color, lines in missing:
            bl = [f'{terr_indent}<territory color="{AE._xml_attr(color)}">']
            bl += [f"{zone_indent}{ln.strip()}" for ln in lines]
            bl.append(f"{terr_indent}</territory>")
            blocks.append("\n".join(bl))
        idx = new_text.rfind("</territory-type>")
        if idx >= 0:
            ls = new_text.rfind("\n", 0, idx) + 1
            ins = "\n".join(blocks)
            if new_text[ls:idx].strip() == "":
                new_text = new_text[:ls] + ins + "\n" + new_text[ls:]
            else:
                new_text = new_text[:idx] + "\n" + ins + "\n" + new_text[idx:]
    return new_text


def _restore_block(block: str, raw_lines: list[str], evset: set[str], zone_indent: str) -> str:
    open_end = block.find(">") + 1
    close_idx = block.rfind("</territory")
    if open_end <= 0 or close_idx < open_end:
        return block
    open_tag = block[:open_end]
    inner = block[open_end:close_idx]
    closing = block[close_idx:]
    spans: list[tuple[int, int]] = []
    for m in AE._ZONE_RE.finditer(inner):
        a = VE._attrs(m.group(1))
        if (a.get("name") or "").strip() not in evset:
            continue
        ls = inner.rfind("\n", 0, m.start()) + 1
        if ls > 0:
            prev_ls = inner.rfind("\n", 0, ls - 1) + 1
            if VE._ENTRY_COMMENT_RE.match(inner[prev_ls:ls].rstrip("\r")):
                ls = prev_ls
        le = inner.find("\n", m.end())
        le = len(inner) if le < 0 else le + 1
        if spans and ls < spans[-1][1]:
            continue
        spans.append((ls, le))
    restore_text = "".join(f"{zone_indent}{ln.strip()}\n" for ln in raw_lines)
    if spans:
        out: list[str] = []
        cursor = 0
        inserted = False
        for ls, le in spans:
            out.append(inner[cursor:ls])
            if not inserted:
                out.append(restore_text)
                inserted = True
            cursor = max(cursor, le)
        out.append(inner[cursor:])
        new_inner = "".join(out)
    else:
        if not restore_text:
            return block
        ls = inner.rfind("\n") + 1
        if inner[ls:].strip() == "":
            new_inner = inner[:ls] + restore_text + inner[ls:]
        else:
            pad = "\n" if (inner and not inner.endswith("\n")) else ""
            new_inner = inner + pad + restore_text
    if "<zone" not in new_inner:
        return ""
    return open_tag + new_inner + closing


# ------------------------------------------------------------------ 事件文件
def _check_event_draft(d: AE.EventDraft, tag: str, errs: list[str]) -> AE.EventDraft:
    out = AE.EventDraft(
        name=(d.name or "").strip(), children=[],
        nominal=max(0, int(d.nominal)), mn=max(0, int(d.mn)), mx=max(0, int(d.mx)),
        lifetime=max(0, int(d.lifetime)), restock=max(0, int(d.restock)),
        saferadius=max(0, int(d.saferadius)), distanceradius=max(0, int(d.distanceradius)),
        cleanupradius=max(0, int(d.cleanupradius)),
        deletable=1 if int(d.deletable) else 0,
        init_random=1 if int(d.init_random) else 0,
        remove_damaged=1 if int(d.remove_damaged) else 0,
        position=(d.position or "player").strip() or "player",
        limit=(d.limit or "custom").strip() or "custom",
        active=max(0, int(d.active)), extra=list(d.extra or []))
    if out.mn > out.mx:
        errs.append(f"{tag}：最少数量不能大于最多数量（当前 {out.mn} > {out.mx}）")
    seen: set[str] = set()
    for j, c in enumerate(d.children or [], 1):
        cls = (c.cls or "").strip()
        if not cls:
            continue
        if not NAME_RE.match(cls):
            errs.append(f"{tag} 第 {j} 种僵尸：类名「{cls}」不合法（只能用字母、数字、下划线）")
            continue
        if cls in seen:
            errs.append(f"{tag}：僵尸「{cls}」重复添加了")
            continue
        seen.add(cls)
        cmn, cmx = int(c.mn), int(c.mx)
        if cmn < 0 or cmx < 0:
            errs.append(f"{tag} 僵尸「{cls}」：数量不能为负数")
        # ★ 原版丧尸事件里 child 的 min / max 常是「min=权重, max=0」（min > max 合法），不校验大小
        out.children.append(AE.AnimalPick(cls=cls, mn=max(0, cmn), mx=max(0, cmx),
                                          lootmin=max(0, int(c.lootmin)),
                                          lootmax=max(0, int(c.lootmax))))
    if not out.children:
        errs.append(f"{tag}：至少要添加 1 种僵尸（填写僵尸类名，例如 ZmbM_PatrolNormal_Autumn）")
    return out


def _same_draft(a: AE.EventDraft, b: AE.EventDraft) -> bool:
    keys = ("name", "nominal", "mn", "mx", "lifetime", "restock", "saferadius",
            "distanceradius", "cleanupradius", "deletable", "init_random",
            "remove_damaged", "position", "limit", "active", "extra")

    def kids(x: AE.EventDraft):
        return [(c.cls, int(c.mn), int(c.mx), int(c.lootmin), int(c.lootmax)) for c in x.children]

    return all(getattr(a, k) == getattr(b, k) for k in keys) and kids(a) == kids(b)


def plan_save_events(mission: Path | str | None, drafts: list[AE.EventDraft],
                     bundle_name: str | None = None, source: str = "") -> VE.Plan:
    """保存丧尸事件：原版已有事件就地更新原文件（db/events.xml 等，自动备份）；
    新事件写进 ``MOD_events/BM_zombie_events.xml`` 并登记 cfgeconomycore.xml。"""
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
        plan.errors.append("至少添加 1 个丧尸事件（填写事件名并添加僵尸）")
        return plan

    errs: list[str] = []
    cleaned: list[AE.EventDraft] = []
    seen: set[str] = set()
    for i, d in enumerate(drafts, 1):
        name = (d.name or "").strip()
        tag = f"事件「{name}」" if name else f"第 {i} 个事件"
        if not name:
            errs.append(f"第 {i} 个事件：事件名不能为空")
        elif not NAME_RE.match(name):
            errs.append(f"{tag}：事件名只能用字母、数字、下划线，且不能以数字开头（例如 InfectedVillage）")
        elif name in seen:
            errs.append(f"事件名「{name}」重复添加了，请合并或改名")
        if name:
            seen.add(name)
        cleaned.append(_check_event_draft(d, tag, errs))
    if errs:
        plan.errors = errs
        return plan

    managed = managed_events_path(mission)
    mlabel = f"{managed.parent.name}/{MANAGED_EVENTS_FILE}"
    if managed.is_file():
        try:
            m_old, m_enc, m_nl = VE._read(managed)
        except (OSError, UnicodeDecodeError) as exc:
            plan.errors.append(f"读取 {mlabel} 失败：{exc}")
            return plan
        if "</events>" not in m_old:
            plan.errors.append(f"{mlabel} 里找不到 </events> 结束标签，文件可能不完整")
            return plan
        m_exists = True
    else:
        m_old, m_enc, m_nl, m_exists = CFG_EVENTS, "utf-8", "\n", False
    m_new = m_old
    m_names = AE._event_names(m_new)
    m_changed = False

    # 其它事件文件（已登记 events + db/events.xml）：同名事件就地更新
    other: dict[str, dict] = {}
    owner: dict[str, str] = {}
    for label, _origin, fp in _event_sources(mission):
        if _key(fp) == _key(managed):
            continue
        try:
            text, enc, nl = VE._read(fp)
        except (OSError, UnicodeDecodeError):
            continue
        other[label] = {"path": fp, "old": text, "new": text, "enc": enc, "nl": nl, "names": []}
        for n in AE._event_names(text):
            owner.setdefault(n, label)

    notes: list[str] = []
    m_written: list[str] = []
    for d in cleaned:
        if d.name in m_names:
            cand = AE._replace_event_block(m_new, d)
            if cand is None or cand == m_new:
                continue
            old_d = next((x for x in AE.parse_event_defs(m_new) if x.name == d.name), None)
            if old_d is not None and _same_draft(old_d, d):
                continue
            m_new = cand
            m_changed = True
            m_written.append(d.name)
        elif d.name in owner:
            label = owner[d.name]
            slot = other[label]
            old_d = next((x for x in AE.parse_event_defs(slot["new"]) if x.name == d.name), None)
            if old_d is not None and _same_draft(old_d, d):
                continue
            cand = AE._replace_event_block(slot["new"], d)
            if cand is None or cand == slot["new"]:
                continue
            slot["new"] = cand
            slot["names"].append(d.name)
        else:
            ind0, unit = VE._indent_events(m_new)
            block = AE.build_event_block(d, ind0, unit)
            m_new = VE._insert_block(m_new, "</events>", block, mlabel)
            m_names.add(d.name)
            m_changed = True
            m_written.append(d.name)

    group_name = str(bundle_name or "").strip()
    hdr = ""
    if m_changed and m_new != m_old:
        # 事件文件开头写一行总览注释（只列本软件写入 / 管理的事件名）
        own = VE.ordered_event_names(m_new)
        hdr = VE.event_comment(own, "丧尸事件", group=group_name)
        m_new = VE.apply_header_comment(m_new, hdr)
        plan.edits.append(VE.PlannedEdit(
            kind="events", path=managed, label=mlabel, old_text=m_old, new_text=m_new,
            encoding=m_enc, newline=m_nl, exists=m_exists, creates_file=not m_exists,
            summary="写入丧尸事件：" + "、".join(m_written[:6])))
    if m_changed:
        ce_edit, ce_err = VE._register_ce_edit(mission, managed.parent.name,
                                               MANAGED_EVENTS_FILE, "events",
                                               comment=hdr or VE.event_comment(
                                                   sorted(m_names), "丧尸事件", group=group_name))
        if ce_err:
            plan.errors.append(ce_err)
        if ce_edit is not None:
            plan.edits.append(ce_edit)
    for label, slot in other.items():
        if slot["new"] == slot["old"]:
            continue
        own = VE.our_file_event_names(mission, label, slot["new"], extra=slot["names"])
        hdr2 = VE.event_comment(own, "丧尸事件", group=group_name)
        slot["new"] = VE.apply_header_comment(slot["new"], hdr2)
        if slot["new"] == slot["old"]:
            continue
        plan.edits.append(VE.PlannedEdit(
            kind="events", path=slot["path"], label=label, old_text=slot["old"],
            new_text=slot["new"], encoding=slot["enc"], newline=slot["nl"], exists=True,
            creates_file=False,
            summary="更新原事件定义：" + "、".join(slot["names"][:6])[:80]))
        notes.append(f"事件原本在 {label}：保存是就地更新那个文件（自动备份），不会重复新建同名事件")

    if not plan.edits and not plan.errors:
        plan.ok = True
        plan.notes.append("事件没有变化，无需写入")
        return plan
    if not plan.errors:
        plan.notes.append("重启服务器后生效；接着到「丧尸活动区域」「事件的引入」「文件的引入」页补齐其余内容")
    for n in notes:
        if n not in plan.notes:
            plan.notes.append(n)
    plan.ok = not plan.errors
    return plan


def _replace_event_raw(text: str, name: str, raw_block: str) -> str | None:
    """把 text 里同名 <event> 块换回 raw_block（不含前导缩进）；找不到返回 None。"""
    span = VE._find_event_span(text, name)
    if span is None or span[2]:
        return None
    s, e, _sc = span
    return text[:s] + raw_block + text[e:]


# ------------------------------------------------------------------ 环境引入 / 默认值 / 载入列表
def _env_terr_sig(t: EnvTerritory) -> tuple:
    ex = re.sub(r"\s+", " ", " ".join(str(x).strip() for x in (t.extra or []))).strip()
    return ((t.name or "").strip(), (t.typ or "").strip(), (t.behavior or "").strip(),
            (t.usable or "").strip(), ex)


def plan_save_env(mission: Path | str | None, files: list[EnvFile],
                  territories: list[EnvTerritory], *, events=None,
                  group: str = "") -> VE.Plan:
    """文件的引入写入型合并（先语义去重：已存在的 file 行 / 内容一致的同名领地直接跳过，不动原块）。"""
    if mission is None or not Path(mission).is_dir():
        return AE.plan_save_env(mission, files, territories, events=events,
                                group=group, label="丧尸事件")
    mission = Path(mission)
    plan_bad = VE.Plan(ok=False)
    plan_bad.mission = mission
    for f in files or []:
        p = (f.path or "").strip().replace("\\", "/")
        if not p:
            continue
        if p.startswith("/") or ".." in p.split("/") or ":" in p:
            plan_bad.errors.append(f"文件引入路径不合法：{f.path}")
        elif not p.lower().startswith("env/"):
            plan_bad.errors.append(f"文件引入必须放在 env/ 目录下（例如 env/zombie_territories.xml，当前 {p}）")
        elif not p.lower().endswith(".xml"):
            plan_bad.errors.append(f"文件引入文件名要以 .xml 结尾（当前 {p}）")
    if plan_bad.errors:
        return plan_bad
    st = AE.read_env_state(mission)
    disk_files: set[str] = set()
    disk_terrs: dict[str, EnvTerritory] = {}
    if st["exists"]:
        disk_files = {p.lower() for p in st["files"]}
        _f, ts = AE.parse_env_snippet(st["text"])
        for t in ts:
            disk_terrs[t.name.strip().lower()] = t
    keep_files: list[EnvFile] = []
    skipped_f: list[str] = []
    for f in files or []:
        p = (f.path or "").strip().replace("\\", "/")
        if not p:
            continue
        if p.lower() in disk_files:
            skipped_f.append(p)
            continue
        keep_files.append(EnvFile(path=p))
    keep_terrs: list[EnvTerritory] = []
    skipped_t: list[str] = []
    for t in territories or []:
        nm = (t.name or "").strip()
        if not nm:
            keep_terrs.append(t)
            continue
        d = disk_terrs.get(nm.lower())
        if d is not None and _env_terr_sig(d) == _env_terr_sig(t):
            skipped_t.append(nm)
            continue
        keep_terrs.append(t)
    if not keep_files and not keep_terrs:
        plan = VE.Plan(ok=True)
        plan.mission = mission
        bits: list[str] = []
        if skipped_f:
            bits.append(f"文件引入已存在 {len(skipped_f)} 条")
        if skipped_t:
            bits.append(f"领地引入已存在 {len(skipped_t)} 个（内容一致，跳过）")
        plan.notes.append("无需写入：" + ("；".join(bits) or "没有可写入的引入内容"))
        return plan
    plan = AE.plan_save_env(mission, keep_files, keep_terrs, events=events,
                            group=group, label="丧尸事件")
    if skipped_f:
        plan.notes.append(f"文件引入已存在跳过 {len(skipped_f)} 条")
    if skipped_t:
        plan.notes.append(f"领地引入内容一致跳过 {len(skipped_t)} 个（原块不动）")
    return plan


def env_territory_defaults(mission: Path | None, rel: str = DEFAULT_TERRITORY_REL) -> list[EnvTerritory]:
    """「文件的引入」默认领地：地图里已有引用 zombie_territories 的就用原文；没有给 ZombieTest。"""
    rel_n = _norm_rel(rel) or DEFAULT_TERRITORY_REL
    stem = Path(rel_n).stem.lower()
    st = AE.read_env_state(mission)
    if st["exists"]:
        _files, terrs = AE.parse_env_snippet(st["text"])
        for t in terrs:
            if (t.usable or "").lower() == stem:
                return [EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                     usable=t.usable, extra=list(t.extra or []))]
    return [EnvTerritory(name=DEFAULT_ENV_TERRITORY, typ="Herd", behavior=ZOMBIE_BEHAVIOR,
                         usable=stem)]


def list_zombie_events(mission: Path | None, rel: str = DEFAULT_TERRITORY_REL) -> list[ZombieSummary]:
    """地图里现有的丧尸类事件（db/events.xml + 已登记 events + 托管），按名字排序。"""
    if mission is None or not Path(mission).is_dir():
        return []
    mission = Path(mission)
    counts = read_zone_state(mission, rel)["counts"]
    coords = AE.read_coord_state(mission)
    out: list[ZombieSummary] = []
    for nm, (label, origin, d) in zombie_event_defs(mission).items():
        out.append(ZombieSummary(
            name=nm, label=label, origin=origin, n_children=len(d.children),
            n_zones=int(counts.get(nm, 0)), coord=(nm in coords),
            draft=AE.EventDraft(**{**vars(d), "children": [
                AE.AnimalPick(c.cls, c.mn, c.mx, c.lootmin, c.lootmax) for c in d.children],
                "extra": list(d.extra or [])})))
    out.sort(key=lambda s: s.name.casefold())
    return out


def describe_summary(s: ZombieSummary) -> str:
    bits = [f"{s.n_children} 种僵尸", f"{s.n_zones} 个区域",
            "事件引入已有" if s.coord else "需补事件引入"]
    return f"{s.name}（{' · '.join(bits)}）"


def suggest_group_name(events: list[str]) -> str:
    evs = [e for e in (events or []) if e]
    if not evs:
        return "ZombieGroup"
    if len(evs) == 1:
        return evs[0]
    base = evs[0]
    if base.lower().startswith("infected") and len(base) > 8:
        base = base[8:]
    return base + "等"


# ------------------------------------------------------------------ 清单 / 原样快照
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


def get_bundle(mission: Path | None, name: str) -> dict | None:
    low = (name or "").strip().lower()
    if not low:
        return None
    return next((x for x in load_manifest(mission)["bundles"]
                 if str(x.get("name") or "").strip().lower() == low), None)


def _merge_orig(old: dict, new: dict) -> dict:
    out = {k: v for k, v in (old or {}).items()}
    for k, v in (new or {}).items():
        if k in ("events", "coords", "env_files", "env_terrs") and isinstance(v, dict):
            cur = out.get(k)
            if not isinstance(cur, dict):
                out[k] = dict(v)
            else:
                for kk, vv in v.items():
                    cur.setdefault(kk, vv)
        elif k == "zones":
            out.setdefault("zones", v)
        else:
            out.setdefault(k, v)
    return out


def upsert_bundle(mission: Path | None, *, name: str, events: list[str] | None = None,
                  event_file: str | None = None, territory_file: str | None = None,
                  territories: list[str] | None = None, source: str = "",
                  orig: dict | None = None) -> dict | None:
    """把一条丧尸事件写进清单（按组名找同一条；新记录新建）；orig 只补缺不覆盖。"""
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
             "territories": [], "source": source or "",
             "created": time.strftime("%Y-%m-%d %H:%M:%S"), "orig": {}}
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
    if orig:
        b["orig"] = _merge_orig(b.get("orig") or {}, orig)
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


# ------------------------------------------------------------------ 首次保存前的原样快照
def capture_events_orig(mission: Path, events: list[str]) -> dict[str, dict]:
    """事件名 → {file: 所在文件 label, block: 原始块文本 或 None（原本没有 = 本次新增）}。"""
    out: dict[str, dict] = {}
    for nm in events:
        if not nm or nm in out:
            continue
        out[nm] = {"file": "", "block": None}
    for label, _origin, fp in _event_sources(mission):
        text = AE._read_text(fp)
        if not text:
            continue
        for nm in list(out.keys()):
            if out[nm]["file"]:
                continue
            span = VE._find_event_span(text, nm)
            if span is None or span[2]:
                continue
            s, e, _sc = span
            out[nm] = {"file": label, "block": text[s:e]}
    return out


def capture_zones_orig(mission: Path, events: list[str],
                       rel: str = DEFAULT_TERRITORY_REL) -> list[dict]:
    """本组事件在共用活动区域文件里的原始 <zone> 行（按领地 color 分块）。"""
    want = set(events or [])
    if not want:
        return []
    rel_n = _norm_rel(rel) or DEFAULT_TERRITORY_REL
    exists, text, _enc, _nl = _read_territories_text(Path(mission), rel_n)
    if not exists:
        return []
    out: list[dict] = []
    for _s, _e, color, blk in _iter_territory_blocks(text):
        lines = [m.group(0).strip() for m in AE._ZONE_RE.finditer(blk)
                 if (VE._attrs(m.group(1)).get("name") or "").strip() in want]
        if lines:
            out.append({"color": color, "zones": lines})
    return out


def capture_coords_orig(mission: Path, events: list[str]) -> dict[str, bool]:
    state = AE.read_coord_state(Path(mission))
    return {nm: (nm in state) for nm in events if nm}


def capture_env_orig(mission: Path, files: list[str], terrs: list[str]) -> dict:
    st = AE.read_env_state(Path(mission))
    paths = {p.lower() for p in st["files"]}
    tmap = {k.lower(): v for k, v in (st["territories"] or {}).items()}
    return {
        "env_files": {str(f): (str(f).lower() in paths) for f in (files or []) if str(f).strip()},
        "env_terrs": {str(t): tmap.get(str(t).lower()) for t in (terrs or []) if str(t).strip()},
    }


def installed_bundles(mission: Path | None) -> list[BundleStatus]:
    if mission is None or not Path(mission).is_dir():
        return []
    mission = Path(mission)
    data = load_manifest(mission)
    defs = all_event_defs(mission)
    coord_names = set(AE.read_coord_state(mission).keys())
    env_state = AE.read_env_state(mission)
    env_paths = {p.lower() for p in env_state["files"]}
    env_terrs = {k.lower() for k in env_state["territories"]}
    zone_cache: dict[str, dict] = {}
    out: list[BundleStatus] = []
    for b in data["bundles"]:
        name = str(b.get("name") or "").strip()
        events = [str(x) for x in (b.get("events") or []) if x]
        tfile = str(b.get("territory_file") or "").strip() or DEFAULT_TERRITORY_REL
        terrs = [str(x) for x in (b.get("territories") or []) if x]
        st = BundleStatus(name=name, events=events,
                          event_file=str(b.get("event_file") or ""),
                          territory_file=tfile, territories=terrs,
                          source=str(b.get("source") or ""))
        st.missing_events = [e for e in events if e not in defs]
        if tfile:
            if tfile not in zone_cache:
                zone_cache[tfile] = read_zone_state(mission, tfile)
            counts = zone_cache[tfile]["counts"]
            nz: list[int] = []
            for t in zone_cache[tfile]["territories"]:
                c = sum(1 for z in t.zones if z.name in set(events))
                if c:
                    nz.append(c)
            st.n_territories = len(nz)
            st.n_zones = sum(int(counts.get(e, 0)) for e in events)
            st.territory_ok = st.n_zones > 0
        st.coords_missing = [e for e in events if e not in coord_names]
        if tfile and tfile.lower() not in env_paths:
            st.env_missing.append(f"file:{tfile}")
        for t in terrs:
            if t.lower() not in env_terrs:
                st.env_missing.append(f"territory:{t}")
        out.append(st)
    return out


def describe_bundle(st: BundleStatus) -> str:
    bits: list[str] = []
    bits.append(f"事件 {len(st.events)} 个" + (f"（缺 {len(st.missing_events)}）" if st.missing_events else ""))
    bits.append(f"活动区域 {st.n_territories} 个领地 / {st.n_zones} 个区域" if st.territory_ok
                else "活动区域缺失")
    bits.append("事件引入完整" if not st.coords_missing else f"缺事件引入 {len(st.coords_missing)}")
    bits.append("文件引入完整" if not st.env_missing else f"缺文件引入 {len(st.env_missing)}")
    return " · ".join(bits)


# ------------------------------------------------------------------ 删除（本软件新增的撤掉，改过的按 orig 还原）
class _Work:
    """一次删除里按文件累计文本改动（同一文件多处改动顺序叠加）。"""

    def __init__(self, mission: Path) -> None:
        self.mission = mission
        self.items: dict[Path, dict] = {}

    def slot(self, path: Path, label: str) -> dict:
        if path not in self.items:
            if path.is_file():
                try:
                    old, enc, nl = VE._read(path)
                except (OSError, UnicodeDecodeError):
                    old, enc, nl = "", "utf-8", "\n"
                self.items[path] = {"path": path, "label": label, "old": old, "new": old,
                                    "enc": enc, "nl": nl, "exists": True, "summaries": []}
            else:
                self.items[path] = {"path": path, "label": label, "old": "", "new": "",
                                    "enc": "utf-8", "nl": "\n", "exists": False, "summaries": []}
        return self.items[path]

    def add(self, path: Path, label: str, new_text: str, summary: str) -> bool:
        slot = self.slot(path, label)
        if new_text is None or new_text == slot["new"]:
            return False
        slot["new"] = new_text
        slot["summaries"].append(summary)
        return True

    def edits(self) -> list[VE.PlannedEdit]:
        out: list[VE.PlannedEdit] = []
        for slot in self.items.values():
            if slot["new"] == slot["old"]:
                continue
            out.append(VE.PlannedEdit(
                kind="events", path=slot["path"], label=slot["label"], old_text=slot["old"],
                new_text=slot["new"], encoding=slot["enc"], newline=slot["nl"],
                exists=slot["exists"], creates_file=False,
                summary="；".join(slot["summaries"])[:120]))
        return out


def delete_bundle(mission: Path | str | None, name: str) -> VE.ApplyResult:
    """删除一条丧尸事件：本软件新增的事件 / 区域 / 引入撤掉，改过的原版内容按 orig 还原，移出清单。"""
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
        res.errors.append(f"丧尸事件清单里没有「{want}」")
        return res
    events = [str(x) for x in (b.get("events") or []) if x]
    tfile = str(b.get("territory_file") or "").strip() or DEFAULT_TERRITORY_REL
    terrs = [str(x) for x in (b.get("territories") or []) if x]
    orig = dict(b.get("orig") or {})
    labels = _label_paths(mission)
    managed = managed_events_path(mission)
    work = _Work(mission)

    # 1) 事件文件：有原块 → 还原；orig 记的是新增（block=None）→ 从当前所在文件剪掉
    orig_events = orig.get("events") if isinstance(orig.get("events"), dict) else {}
    for nm in events:
        info = orig_events.get(nm)
        if not isinstance(info, dict):
            continue
        label = str(info.get("file") or "")
        block = info.get("block")
        if block is not None:
            if not label:
                continue
            fp = labels.get(label)
            if fp is None and label.endswith(MANAGED_EVENTS_FILE):
                fp = managed
            if fp is None or not fp.is_file():
                continue
            slot = work.slot(fp, label)
            nxt = _replace_event_raw(slot["new"], nm, str(block))
            if nxt is None:
                continue
            work.add(fp, label, nxt, f"还原事件定义 {nm}")
            continue
        # 本软件新增的事件：在托管文件 / 已登记 events / db 里找当前所在文件剪掉
        cands: list[tuple[str, Path]] = []
        if managed.is_file():
            cands.append((VE._rel(mission, managed), managed))
        for clabel, _o, cp in _event_sources(mission):
            if all(_key(cp) != _key(x[1]) for x in cands):
                cands.append((clabel, cp))
        for clabel, fp in cands:
            if not fp.is_file():
                continue
            slot = work.slot(fp, clabel)
            if nm not in AE._event_names(slot["new"]):
                continue
            span = VE._find_event_span(slot["new"], nm)
            if span is None:
                continue
            work.add(fp, clabel, VE._cut_block(slot["new"], span[0], span[1]),
                     f"删除本软件新增的事件 {nm}")
            break

    # 1b) 托管事件文件删空了 → 删文件 + 取消经济核心登记
    drop_managed = False
    mslot = work.items.get(managed)
    if mslot is not None:
        if not AE._event_names(mslot["new"]):
            drop_managed = True
    elif managed.is_file() and not events:
        pass

    # 2) 事件的引入：orig 记了「原本没有」才剪掉（原版已有的保留）
    orig_coords = orig.get("coords") if isinstance(orig.get("coords"), dict) else {}
    cpath = mission / COORDS_FILE
    for nm in events:
        if orig_coords.get(nm) is not False:
            continue
        if not cpath.is_file():
            break
        slot = work.slot(cpath, COORDS_FILE)
        span = VE._find_event_span(slot["new"], nm)
        if span is None:
            continue
        work.add(cpath, COORDS_FILE, VE._cut_block(slot["new"], span[0], span[1]),
                 f"删除事件引入 {nm}")

    # 3) 文件的引入：orig 记了「原本没有」才剪；原本有原块 → 还原
    epath = mission / ENV_FILE
    if epath.is_file() and (orig.get("env_files") or orig.get("env_terrs")):
        orig_files = orig.get("env_files") if isinstance(orig.get("env_files"), dict) else {}
        orig_terrs = orig.get("env_terrs") if isinstance(orig.get("env_terrs"), dict) else {}
        if tfile and orig_files.get(tfile) is False:
            slot = work.slot(epath, ENV_FILE)
            st = AE.parse_env_state(slot["new"])
            hit = next(((s, e) for p, s, e in st["files"] if p.lower() == tfile.lower()), None)
            if hit is not None:
                work.add(epath, ENV_FILE, VE._cut_block(slot["new"], hit[0], hit[1]),
                         f"删除文件引入 {tfile}")
        for t in terrs:
            if t not in orig_terrs:
                continue
            orig_block = orig_terrs.get(t)
            slot = work.slot(epath, ENV_FILE)
            st = AE.parse_env_state(slot["new"])
            hit = next(((s, e) for s, e, nmm in st["territory_blocks"] if nmm.lower() == t.lower()), None)
            if orig_block is None:
                if hit is not None:
                    work.add(epath, ENV_FILE, VE._cut_block(slot["new"], hit[0], hit[1]),
                             f"删除领地引入 {t}")
            elif hit is not None and slot["new"][hit[0]:hit[1]] != orig_block:
                s0 = hit[0]
                tls = slot["new"].rfind("\n", 0, s0) + 1
                if tls > 0:
                    pls = slot["new"].rfind("\n", 0, tls - 1) + 1
                    if VE._ENTRY_COMMENT_RE.match(slot["new"][pls:tls].rstrip("\r")):
                        s0 = pls
                slot["new"] = slot["new"][:s0] + str(orig_block) + slot["new"][hit[1]:]
                slot["summaries"].append(f"还原领地引入 {t}")

    # 4) 活动区域：按 orig.zones 还原（空 = 本组新增的 zone 全部删掉）
    if "zones" in orig:
        tp = mission / tfile
        if tp.is_file():
            slot = work.slot(tp, tfile)
            nxt = restore_zones_text(slot["new"], events, orig.get("zones") or [])
            if nxt != slot["new"]:
                work.add(tp, tfile, nxt, "还原 / 删除活动区域里本组事件的 <zone>")

    # 5) 事件文件改完：刷新开头的总览注释（只留本软件仍在本文件的事件）
    event_paths = {managed}
    for _cl, _o, cp in _event_sources(mission):
        event_paths.add(cp)
    for fp in event_paths:
        slot = work.items.get(fp)
        if slot is None or slot["new"] == slot["old"]:
            continue
        own = (VE.ordered_event_names(slot["new"]) if fp == managed
               else VE.our_file_event_names(mission, slot["label"], slot["new"]))
        slot["new"] = VE.apply_header_comment(
            slot["new"], VE.event_comment(own, "丧尸事件", group=want))

    plan = VE.Plan(ok=True)
    plan.mission = mission
    plan.edits = work.edits()

    if drop_managed:
        ce_path = mission / CE_CONFIG
        if ce_path.is_file():
            try:
                ctext, cenc, cnl = VE._read(ce_path)
            except (OSError, UnicodeDecodeError):
                ctext = ""
            if ctext and "<economycore" in ctext:
                doc = ce_doc.CeDoc(ctext)
                changed, msg = doc.remove_file(managed.parent.name, MANAGED_EVENTS_FILE)
                new_ce = doc.render() if changed else ctext
                if changed and new_ce != ctext:
                    plan.edits.append(VE.PlannedEdit(
                        kind="ce", path=ce_path, label=CE_CONFIG, old_text=ctext,
                        new_text=new_ce, encoding=cenc, newline=cnl, exists=True,
                        creates_file=False, summary=f"移除经济核心登记（{msg}）"))

    if plan.edits:
        res = VE.apply_plan(plan)
        if not res.ok:
            return res
    else:
        res = VE.ApplyResult(ok=True)

    if drop_managed and managed.is_file():
        tag = time.strftime("%Y%m%d-%H%M%S")
        bak = None
        try:
            from . import snapshots as _bk
            bak = _bk.snapshot_before_write(managed, tag=tag)
        except Exception:  # noqa: BLE001
            bak = managed.with_name(f"{managed.name}.bak_{tag}")
            n = 1
            while bak.exists():
                n += 1
                bak = managed.with_name(f"{managed.name}.bak_{tag}_{n}")
            shutil.copy2(managed, bak)
        try:
            managed.unlink()
            if bak is not None:
                res.backups.append(bak)
            res.lines.append(f"{VE._rel(mission, managed)}：丧尸事件已删空，移除托管事件文件"
                             f"（{'已备份为 ' + bak.name if bak is not None else '写前状态已记入 备份/'}）")
        except OSError as exc:
            res.errors.append(f"删除 {VE._rel(mission, managed)} 失败：{exc}")

    if remove_bundle(mission, want):
        res.lines.append(f"丧尸事件清单（{MANIFEST_FILE}）：移除「{want}」")
    else:
        res.lines.append(f"丧尸事件清单（{MANIFEST_FILE}）：未找到「{want}」记录")
    VE.clear_parse_cache()
    res.ok = not res.errors
    return res
