"""EXP AI 配置数据层（不依赖 Qt）。

三类 AI 配置，全部位于当前模组配置目录（``ExpansionMod``）内：

- ``Loadouts/*.json``：AI 装备配置（各部位穿什么 + 同部位多物品池）；
- ``AI/LootDrops/*.json``：AI 掉落配置（JSON 数组，物品类名 + 概率）；
- ``Settings/AISettings.json``：AI 数值 / 行为设置。

掉落文件名通常为「装备名 + ``_Drop``」，两者按名称对应。
写回保留原缩进 / 换行 / BOM，写前由 ``exp_cfg.save_doc`` 自动备份 ``.bak_<时间戳>``。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import exp_cfg

LOADOUT = "loadout"
DROP = "drop"
AISETTINGS = "aisettings"

CARGO = "Cargo"

# 装备部位：游戏 SlotName → 显示名
SLOT_META: list[tuple[str, str]] = [
    ("Shoulder", "主武器 Shoulder"),
    ("Melee", "近战 Melee"),
    ("Vest", "护甲背心 Vest"),
    ("Body", "上衣 Body"),
    ("Hips", "腰带 Hips"),
    ("Legs", "裤子 Legs"),
    ("Back", "背包 Back"),
    ("Headgear", "头部 Headgear"),
    ("Mask", "面罩 Mask"),
    ("Eyewear", "护目镜 Eyewear"),
    ("Gloves", "手套 Gloves"),
    ("Feet", "鞋靴 Feet"),
    ("Armband", "臂章 Armband"),
]
SLOT_LABELS: dict[str, str] = dict(SLOT_META)
SLOT_LABELS[CARGO] = "物品栏 Cargo"
STANDARD_SLOTS: tuple[str, ...] = tuple(s for s, _l in SLOT_META)


# ---------------------------------------------------------------- JSON 文档（支持数组顶层）
def detect_layout(text: str, raw: bytes) -> exp_cfg.Layout:
    """按最浅缩进推断 JSON 排版（顶层是数组时 exp_cfg.detect_layout 会误判）。"""
    crlf = "\r\n" in text
    if text.endswith("\r\n"):
        trailing = "\r\n"
    elif text.endswith("\n"):
        trailing = "\n"
    else:
        trailing = ""
    levels: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = re.match(r"^([ \t]+)", line)
        if m:
            levels.append(m.group(1))
    indent: int | str = 4
    if levels:
        minw = min(len(x) for x in levels)
        first = next(x for x in levels if len(x) == minw)
        indent = "\t" if first.startswith("\t") else minw
    return exp_cfg.Layout(indent=indent, crlf=crlf, trailing=trailing,
                          bom=raw.startswith(b"\xef\xbb\xbf"))


@dataclass
class AiDoc:
    path: Path
    data: Any
    layout: exp_cfg.Layout
    saved_text: str = ""

    @property
    def name(self) -> str:
        return self.path.stem

    def serialize(self) -> str:
        return exp_cfg.serialize(self.data, self.layout)

    def is_dirty(self) -> bool:
        return self.serialize() != self.saved_text


def load_any_doc(path: Path) -> AiDoc:
    """读取顶层为对象或数组的 JSON，保留排版；基准按规范化文本记录，避免浮点尾数误报脏。"""
    path = Path(path)
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    data = json.loads(text)
    layout = detect_layout(text, raw)
    doc = AiDoc(path=path, data=data, layout=layout)
    doc.saved_text = doc.serialize()
    return doc


def save_any_doc(doc: Any, stamp: str | None = None) -> Path | None:
    """复用 exp_cfg.save_doc（备份 + 原子替换）。"""
    return exp_cfg.save_doc(doc, stamp)


def new_ai_doc_layout() -> exp_cfg.Layout:
    return exp_cfg.Layout(indent=4, crlf=False, trailing="", bom=False)


# ---------------------------------------------------------------- 物品结构
def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def nested_item(class_name: str, chance: Any = 1.0, hmin: Any = 0.7, hmax: Any = 1.0) -> dict:
    """最小标准物品结构（与官方 JSON / 原 HTML 生成器同构）。"""
    return {
        "ClassName": str(class_name),
        "Include": "",
        "Chance": chance,
        "Quantity": {"Min": 0.0, "Max": 0.0},
        "Health": [{"Min": hmin, "Max": hmax, "Zone": ""}],
        "InventoryAttachments": [],
        "InventoryCargo": [],
        "ConstructionPartsBuilt": [],
        "Sets": [],
    }


def new_item(class_name: str, chance: Any = 1.0, qmin: Any = 0.0, qmax: Any = 0.0,
             hmin: Any = 0.7, hmax: Any = 1.0) -> dict:
    it = nested_item(class_name, chance, hmin, hmax)
    it["Quantity"] = {"Min": qmin, "Max": qmax}
    return it


# ---------------------------------------------------------------- 装备 Loadouts
@dataclass
class LoadoutInfo:
    stem: str
    path: Path
    slot_count: int
    item_count: int
    error: str = ""


@dataclass
class DropInfo:
    stem: str
    path: Path
    count: int
    error: str = ""


def _slot_groups(data: dict) -> list[dict]:
    groups = data.get("InventoryAttachments")
    if not isinstance(groups, list):
        groups = []
        data["InventoryAttachments"] = groups
    return [g for g in groups if isinstance(g, dict)]


def ordered_slots(data: dict) -> list[str]:
    """标准部位顺序 + 文档中额外出现的部位名 + 物品栏 Cargo。"""
    out: list[str] = list(STANDARD_SLOTS)
    for g in _slot_groups(data):
        name = str(g.get("SlotName") or "")
        if name and name != CARGO and name not in out:
            out.append(name)
    out.append(CARGO)
    return out


def slot_label(slot: str) -> str:
    return SLOT_LABELS.get(slot, slot)


def items_of(data: dict, slot: str) -> list:
    """读取某部位的物品列表（不存在返回空列表，不创建结构）。"""
    if slot == CARGO:
        cargo = data.get("InventoryCargo")
        return cargo if isinstance(cargo, list) else []
    for g in _slot_groups(data):
        if str(g.get("SlotName") or "") == slot:
            items = g.get("Items")
            return items if isinstance(items, list) else []
    return []


def ensure_slot(data: dict, slot: str) -> list:
    """取得（必要时创建）某部位的物品列表；Cargo 对应根 InventoryCargo。"""
    if slot == CARGO:
        cargo = data.get("InventoryCargo")
        if not isinstance(cargo, list):
            cargo = []
            data["InventoryCargo"] = cargo
        return cargo
    groups = _slot_groups(data)
    for g in groups:
        if str(g.get("SlotName") or "") == slot:
            items = g.get("Items")
            if not isinstance(items, list):
                items = []
                g["Items"] = items
            return items
    items: list = []
    groups.append({"SlotName": slot, "Items": items})
    return items


def remove_slot_if_empty(data: dict, slot: str) -> None:
    if slot == CARGO:
        return
    groups = data.get("InventoryAttachments")
    if not isinstance(groups, list):
        return
    data["InventoryAttachments"] = [
        g for g in groups
        if not (isinstance(g, dict) and str(g.get("SlotName") or "") == slot
                and not (g.get("Items") if isinstance(g.get("Items"), list) else []))
    ]


def stats(data: dict) -> tuple[int, int]:
    """(非空部位数含物品栏, 顶层物品总数)。"""
    slots = 0
    items = 0
    for g in _slot_groups(data):
        its = g.get("Items")
        if isinstance(its, list) and its:
            slots += 1
            items += len(its)
    cargo = data.get("InventoryCargo")
    if isinstance(cargo, list) and cargo:
        slots += 1
        items += len(cargo)
    return slots, items


def item_num(item: Any, key: str, default: float = 0.0) -> float:
    if not isinstance(item, dict):
        return default
    return _f(item.get(key), default)


def item_qty(item: dict) -> tuple[float, float]:
    q = item.get("Quantity") if isinstance(item, dict) else None
    if not isinstance(q, dict):
        return 0.0, 0.0
    return _f(q.get("Min"), 0.0), _f(q.get("Max"), 0.0)


def item_health(item: dict) -> tuple[float, float] | None:
    h = item.get("Health") if isinstance(item, dict) else None
    if isinstance(h, list) and h and isinstance(h[0], dict):
        return _f(h[0].get("Min"), 0.7), _f(h[0].get("Max"), 1.0)
    return None


def item_counts(item: dict) -> tuple[int, int]:
    """(配件数量, 物品栏物品数量)，按嵌套项展开计数。"""
    att = item.get("InventoryAttachments") if isinstance(item, dict) else None
    n_att = 0
    if isinstance(att, list):
        for g in att:
            if isinstance(g, dict) and isinstance(g.get("Items"), list):
                n_att += len(g["Items"])
    cargo = item.get("InventoryCargo") if isinstance(item, dict) else None
    n_cargo = len(cargo) if isinstance(cargo, list) else 0
    return n_att, n_cargo


def attachment_lines(item: dict) -> str:
    out: list[str] = []
    for g in item.get("InventoryAttachments") or []:
        if not isinstance(g, dict):
            continue
        slot = str(g.get("SlotName") or "")
        for sub in g.get("Items") or []:
            if not isinstance(sub, dict):
                continue
            cls = str(sub.get("ClassName") or "")
            if cls:
                out.append(f"{slot}|{cls}" if slot else cls)
    return "\n".join(out)


def cargo_lines(item: dict) -> str:
    out: list[str] = []
    for sub in item.get("InventoryCargo") or []:
        if isinstance(sub, dict):
            cls = str(sub.get("ClassName") or "")
            if cls:
                out.append(cls)
    return "\n".join(out)


def parse_attachment_lines(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for raw in str(text or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if "|" in s:
            slot, cls = s.split("|", 1)
            slot, cls = slot.strip(), cls.strip()
        else:
            slot, cls = "", s
        if cls:
            out.append((slot, cls))
    return out


def parse_cargo_lines(text: str) -> list[str]:
    return [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]


def apply_attachments(item: dict, text: str, chance: Any = 1.0) -> None:
    """按「槽位|类名」文本重建配件；能匹配到原条目的字典原样复用（保留嵌套内容）。"""
    old: dict[tuple[str, str], dict] = {}
    for g in item.get("InventoryAttachments") or []:
        if not isinstance(g, dict):
            continue
        slot = str(g.get("SlotName") or "")
        for sub in g.get("Items") or []:
            if isinstance(sub, dict):
                old.setdefault((slot, str(sub.get("ClassName") or "")), sub)
    groups: list[dict] = []
    by_slot: dict[str, dict] = {}
    for slot, cls in parse_attachment_lines(text):
        g = by_slot.get(slot)
        if g is None:
            g = {"SlotName": slot, "Items": []}
            by_slot[slot] = g
            groups.append(g)
        sub = old.pop((slot, cls), None)
        if sub is None:
            sub = nested_item(cls, chance)
        g["Items"].append(sub)
    item["InventoryAttachments"] = groups


def apply_cargo(item: dict, text: str, chance: Any = 1.0) -> None:
    """按每行一个类名重建物品栏；原有同类名条目字典复用。"""
    old: dict[str, dict] = {}
    for sub in item.get("InventoryCargo") or []:
        if isinstance(sub, dict):
            old.setdefault(str(sub.get("ClassName") or ""), sub)
    out: list[dict] = []
    for cls in parse_cargo_lines(text):
        sub = old.pop(cls, None)
        if sub is None:
            sub = nested_item(cls, chance)
        out.append(sub)
    item["InventoryCargo"] = out


def load_loadouts(exp_dir: Path | None) -> dict[str, LoadoutInfo]:
    out: dict[str, LoadoutInfo] = {}
    if exp_dir is None:
        return out
    folder = Path(exp_dir) / "Loadouts"
    if not folder.is_dir():
        return out
    try:
        files = sorted((p for p in folder.glob("*.json")
                        if p.is_file() and ".bak" not in p.name.lower()),
                       key=lambda p: p.name.lower())
    except OSError:
        return out
    for f in files:
        try:
            data = json.loads(f.read_bytes().decode("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("顶层不是对象")
            sc, ic = stats(data)
            out[f.stem] = LoadoutInfo(f.stem, f, sc, ic)
        except Exception as exc:  # noqa: BLE001
            out[f.stem] = LoadoutInfo(f.stem, f, 0, 0, str(exc))
    return out


def drop_stem_for(loadout_stem: str) -> str:
    return f"{loadout_stem}_Drop"


def loadout_stem_for(drop_stem: str) -> str:
    if drop_stem.lower().endswith("_drop"):
        return drop_stem[:-5]
    return ""


# ---------------------------------------------------------------- 掉落 LootDrops
def load_drops(exp_dir: Path | None) -> dict[str, DropInfo]:
    out: dict[str, DropInfo] = {}
    if exp_dir is None:
        return out
    folder = Path(exp_dir) / "AI" / "LootDrops"
    if not folder.is_dir():
        return out
    try:
        files = sorted((p for p in folder.glob("*.json")
                        if p.is_file() and ".bak" not in p.name.lower()),
                       key=lambda p: p.name.lower())
    except OSError:
        return out
    for f in files:
        try:
            data = json.loads(f.read_bytes().decode("utf-8-sig"))
            if not isinstance(data, list):
                raise ValueError("顶层不是数组")
            out[f.stem] = DropInfo(f.stem, f, len(data))
        except Exception as exc:  # noqa: BLE001
            out[f.stem] = DropInfo(f.stem, f, 0, str(exc))
    return out


def drop_items(doc: Any) -> list:
    data = doc.data if doc is not None else None
    return data if isinstance(data, list) else []


# ---------------------------------------------------------------- AI 数值 AISettings
@dataclass(frozen=True)
class SettingSpec:
    key: str
    label: str
    kind: str      # bool | number | int | lines | lighting | text
    group: str
    tip: str = ""


_SPECS: list[SettingSpec] = [
    SettingSpec("AccuracyMin", "最低命中率", "number", "战斗与感知", "AI 最低命中率（0~1）"),
    SettingSpec("AccuracyMax", "最高命中率", "number", "战斗与感知", "AI 最高命中率（0~1）"),
    SettingSpec("ThreatDistanceLimit", "威胁判定距离", "number", "战斗与感知", "AI 判定威胁的最大距离（米）"),
    SettingSpec("NoiseInvestigationDistanceLimit", "噪音调查距离", "number", "战斗与感知", "AI 调查噪音的最大距离（米）"),
    SettingSpec("MaxFlankingDistance", "最大包抄距离", "number", "战斗与感知", "AI 绕后包抄的最大距离（米）"),
    SettingSpec("EnableFlankingOutsideCombat", "非战斗包抄", "bool", "战斗与感知", "1=非战斗状态也会包抄"),
    SettingSpec("DamageMultiplier", "造成伤害倍率", "number", "战斗与感知", "AI 对玩家/其他单位造成的伤害倍率"),
    SettingSpec("DamageReceivedMultiplier", "受到伤害倍率", "number", "战斗与感知", "AI 受到的伤害倍率"),
    SettingSpec("ShoryukenChance", "升龙拳概率", "number", "战斗与感知", "AI 近战击飞动作触发概率（0~1）"),
    SettingSpec("ShoryukenDamageMultiplier", "升龙拳伤害倍率", "number", "战斗与感知", "升龙拳的伤害倍率"),
    SettingSpec("AggressionTimeout", "激战超时（秒）", "number", "战斗与感知", "AI 追敌超时后放弃（秒）"),
    SettingSpec("GuardAggressionTimeout", "守卫激战超时（秒）", "number", "战斗与感知", "守卫追敌超时后放弃（秒）"),
    SettingSpec("SniperProneDistanceThreshold", "狙击手卧倒距离", "number", "战斗与感知", "小于此距离狙击手不卧倒"),
    SettingSpec("Vaulting", "允许翻越", "bool", "战斗与感知", "1=AI 可翻越障碍"),
    SettingSpec("Manners", "嘲讽/表情", "bool", "行为与招募", "1=AI 会嘲讽 / 做表情"),
    SettingSpec("MemeLevel", "搞笑行为等级", "int", "行为与招募", "0=关闭，数值越大搞笑行为越多"),
    SettingSpec("CanRecruitFriendly", "可招募友好AI", "bool", "行为与招募", "1=可按派系关系招募友好 AI"),
    SettingSpec("CanRecruitGuards", "可招募守卫", "bool", "行为与招募", "1=可招募守卫"),
    SettingSpec("MaxRecruitableAI", "最大可招募数", "int", "行为与招募", "同时可招募的 AI 上限"),
    SettingSpec("FormationScale", "队形间距倍率", "number", "行为与招募", "编队跟随的间距倍率"),
    SettingSpec("PreventClimb", "禁止攀爬类名", "lines", "行为与招募", "每行一个类名；AI 不会攀爬这些对象"),
    SettingSpec("PlayerFactions", "玩家派系", "lines", "行为与招募", "每行一个派系名；新玩家随机分配"),
    SettingSpec("Admins", "调试管理员 SteamID", "lines", "行为与招募", "每行一个 SteamID；可打开 AI 调试菜单"),
    SettingSpec("LogAIHitBy", "记录 AI 被击中", "bool", "日志与杂项", "1=写入管理日志"),
    SettingSpec("LogAIKilled", "记录 AI 被击杀", "bool", "日志与杂项", "1=写入管理日志"),
    SettingSpec("EnableZombieVehicleAttackHandler", "僵尸攻击车内玩家", "bool", "日志与杂项", "1=僵尸会攻击载具内的玩家"),
    SettingSpec("EnableZombieVehicleAttackPhysics", "僵尸攻击载具晃动", "bool", "日志与杂项", "1=僵尸攻击载具时产生晃动"),
    SettingSpec("OverrideClientWeaponFiring", "接管客户端开火", "bool", "日志与杂项", "1=服务端接管 AI 武器开火"),
    SettingSpec("RecreateWeaponNetworkRepresentation", "重建武器网络表现", "bool", "日志与杂项", "1=重建 AI 武器网络实体"),
    SettingSpec("LightingConfigMinNightVisibilityMeters", "夜间能见度", "lighting", "日志与杂项",
                "每行「光照等级 = 能见度米数」，如 0 = 100"),
]
_SPEC_BY_KEY: dict[str, SettingSpec] = {s.key: s for s in _SPECS}
_IGNORED_KEYS = {"m_Version"}


def _guess_spec(key: str, value: Any) -> SettingSpec:
    if isinstance(value, bool):
        kind = "bool"
    elif isinstance(value, int):
        kind = "int"
    elif isinstance(value, float):
        kind = "number"
    elif isinstance(value, list):
        kind = "lines"
    elif isinstance(value, dict):
        kind = "lighting"
    else:
        kind = "text"
    return SettingSpec(key, key, kind, "其他")


def settings_fields(data: Any) -> list[SettingSpec]:
    """按已知顺序返回可编辑字段；未知字段归入「其他」放在末尾。"""
    if not isinstance(data, dict):
        return []
    out: list[SettingSpec] = []
    seen: set[str] = set()
    for spec in _SPECS:
        if spec.key in data:
            out.append(spec)
            seen.add(spec.key)
    for key, value in data.items():
        if key in seen or key in _IGNORED_KEYS:
            continue
        out.append(_guess_spec(key, value))
    return out


def settings_path(exp_dir: Path | None) -> Path | None:
    if exp_dir is None:
        return None
    return Path(exp_dir) / "Settings" / "AISettings.json"


def format_setting_value(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, list):
        return "\n".join(str(x) for x in value)
    if isinstance(value, dict):
        lines: list[str] = []
        for k, v in value.items():
            lines.append(f"{k} = {v}")
        return "\n".join(lines)
    return str(value)


def parse_setting_value(spec: SettingSpec, text: str, old: Any) -> tuple[bool, Any]:
    """解析输入；返回 (是否有效, 新值)。"""
    s = text.strip()
    if spec.kind == "bool":
        return True, 1 if s.lower() in ("1", "true", "yes", "on") else 0
    if spec.kind in ("number", "int"):
        try:
            num = float(s)
        except ValueError:
            return False, old
        if spec.kind == "int" or isinstance(old, int) and not isinstance(old, bool):
            if abs(num - round(num)) > 1e-9:
                if spec.kind == "int":
                    return False, old
            return True, int(round(num))
        return True, num
    if spec.kind == "lines":
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if isinstance(old, list) and old and isinstance(old[0], (int, float)) and not isinstance(old[0], bool):
            vals: list[Any] = []
            for ln in lines:
                try:
                    num = float(ln)
                except ValueError:
                    return False, old
                vals.append(int(num) if isinstance(old[0], int) and num.is_integer() else num)
            return True, vals
        return True, lines
    if spec.kind == "lighting":
        out: dict[str, Any] = {}
        for ln in text.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            if "=" not in ln:
                return False, old
            k, v = ln.split("=", 1)
            k = k.strip().strip('"')
            try:
                num = float(v.strip())
            except ValueError:
                return False, old
            out[k] = int(num) if num.is_integer() and isinstance(old, dict) and isinstance(old.get(k), int) else num
        return True, out
    return True, text
