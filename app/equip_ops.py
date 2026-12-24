"""「自定义初始装备」的纯逻辑层（不依赖 Qt，可直接跑自检）。

机制出处（不臆造）
------------------
- 官方脚本 ``4_World/Classes/PlayerGearSpawn/CfgPlayerSpawnHandler.c``：
  读 ``CfgGameplayHandler.GetPlayerSpawnGearPresetFiles()``，对每个路径拼
  ``"$mission:" + path`` 再用 ``JsonFileLoader<PlayerSpawnPreset>`` 加载 ——
  也就是说**路径相对地图目录**，文件放在 ``mpmissions/<地图>/`` 下面。
- 官方脚本 ``3_Game/CfgGameplayDataJson.c``：该列表是
  ``PlayerData.spawnGearPresetFiles``（不是顶层键）。
- 预设结构 ``PlayerSpawnPreset``：spawnWeight / name / characterTypes /
  attachmentSlotItemSets / discreteUnsortedItemSets；``spawnWeight < 1`` 会被
  官方判为非法预设直接跳过。
- 插槽名 ``PlayerSpawnPresetSlotData.TranslateAndValidateSlot``：只有
  ``shoulderL`` / ``shoulderR`` 会被翻译成 Shoulder / Melee，其余直接按
  CfgSlots 的名字（Headgear / Mask / Body …）。

写盘策略
--------
- 新建 ``SpawnGear/AllCharacter.json``（模板）与在 ``cfggameplay.json`` 里
  登记路径都要先留 ``.bak``；``cfggameplay.json`` 不存在时只补一个
  ``{"version": 123, "PlayerData": {"spawnGearPresetFiles": [...]}}`` 的最小骨架，
  其余段落服务器会按默认值走。
- 登记是幂等的：已经登记过就不重复写，也不会改动列表里其它文件的顺序。
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

EQUIP_DIR = "SpawnGear"
EQUIP_FILE = "AllCharacter.json"
GAMEPLAY_FILE = "cfggameplay.json"
DEFAULT_VERSION = 123
REG_KEYS = ("PlayerData", "spawnGearPresetFiles")
CFG_FLAG = "enableCfgGameplayFile"

# 插槽代码 → 中文（顺序即下拉框顺序：先武器，再身上）
SLOT_LABELS: dict[str, str] = {
    "shoulderL": "主武器（左肩）",
    "shoulderR": "近战武器（右肩）",
    "Headgear": "头盔",
    "Mask": "面具",
    "Eyewear": "眼镜",
    "Gloves": "手套",
    "Armband": "臂章",
    "Vest": "背心",
    "Body": "上衣",
    "Back": "背包",
    "Hips": "腰带",
    "Legs": "裤子",
    "Feet": "鞋子",
}

SLOT_CODES: tuple[str, ...] = tuple(SLOT_LABELS)

# 字段中文释义：给界面上的 tooltip / 「中文解读」用。
# key 就是 JSON 里真实的键名 —— 表里没有的键一律标「未知」，不臆造含义。
FIELD_NOTES: dict[str, str] = {
    "spawnWeight": "生成权重：多个预设之间按它抽签，数字越大越容易被抽中。\n"
                   "★ 小于 1 的预设会被服务器直接跳过（判定为非法）。",
    "name": "名字：只在配置文件里给自己看，玩家界面上不显示。",
    "characterTypes": "适用角色：留空 = 所有角色都能用这套；\n"
                      "填了（例如 SurvivorM_Base）就只有这些角色会拿到这套。",
    "attachmentSlotItemSets": "身上装备：每个元素 = 一个身体插槽（手套 / 裤子 / 背包 …）。",
    "slotName": "插槽代码：游戏里的挂点名（Gloves / Legs / Back …）。\n"
                "只有 shoulderL / shoulderR 会被翻译成 Shoulder / Melee，其余按原名。",
    "discreteItemSets": "候选物品池：这个插槽里可能出现的物品，服务器按权重抽一件。\n"
                        "留空 = 这个插槽不生成任何东西。",
    "itemType": "物品类名：游戏里物品的类名（如 AK101）。\n"
                "可在「物品库」CSV 里查，填错不会报错，只是刷不出来。",
    "quickBarSlot": "快捷栏位置：-1 = 不放进快捷栏（推荐保持 -1）。",
    "attributes": "属性区间：这类物品生成时的耐久与数量，取值 0~1。\n"
                  "1 = 全新 / 满量，0.5 = 半旧。",
    "healthMin": "最小耐久（0~1，1 = 全新）。",
    "healthMax": "最大耐久（0~1）。",
    "quantityMin": "最小数量比例（0~1；1 = 满，0 = 空）。",
    "quantityMax": "最大数量比例（0~1）。",
    "simpleChildrenTypes": "子物品 / 配件：直接写类名，按默认属性生成。\n"
                            "放在插槽里 = 这件的配件；放在随身物品里 = 一起带上的物品。",
    "complexChildrenTypes": "复杂子物品：每项还能单独带属性和子配件（本面板只读，改请用文档模式）。",
    "simpleChildrenUseDefaultAttributes": "子物品用默认属性生成（1 = 是）。",
    "discreteUnsortedItemSets": "随身物品：背包 / 口袋里一起带上的东西，每组是一批。",
}

# 「中文解读」里对每个字段的一句话白话（比 tooltip 短，排在正文里）
_SHORT_NOTES: dict[str, str] = {
    "spawnWeight": "多个预设之间抽签用，越大越容易被抽中，小于 1 会被跳过",
    "name": "只在配置里区分用，玩家看不到",
    "characterTypes": "留空 = 所有角色",
}


# ------------------------------------------------------------------ 路径
def equip_dir(mission: Path | str) -> Path:
    return Path(mission) / EQUIP_DIR


def equip_file(mission: Path | str, name: str = EQUIP_FILE) -> Path:
    return equip_dir(mission) / name


def gameplay_file(mission: Path | str) -> Path:
    return Path(mission) / GAMEPLAY_FILE


def rel_path(path: Path) -> str:
    """登记进 JSON 的相对路径：统一正斜杠（DayZ 的 $mission: 走正斜杠）。"""
    path = Path(path)
    return f"{path.parent.name}/{path.name}"


def clean_name(raw: str) -> str:
    """把用户输入收拾成合法的预设文件名（只取名字，不接受路径与非法字符）。

    空串表示输入不可用（调用方应提示后让用户重填）。
    """
    name = str(raw or "").strip().replace("\\", "").replace("/", "")
    for ch in '<>:"|?*':
        name = name.replace(ch, "")
    name = re.sub(r"\s+", "", name)
    name = name.strip(". ")          # 去掉残留的前导点（"../x" → "x"）
    if not name or name in (".", ".."):
        return ""
    if not name.lower().endswith(".json"):
        name += ".json"
    return name


# ------------------------------------------------------------------ 读取
def parse_text(text: str) -> tuple[dict | None, str]:
    """解析预设 JSON 文本。"""
    body = text.lstrip("\ufeff").strip()
    if not body:
        return None, "文件是空的"
    try:
        data = json.loads(body)
    except ValueError as exc:
        return None, f"JSON 格式错误：{exc}"
    if not isinstance(data, dict):
        return None, "顶层不是一个 JSON 对象"
    return data, ""


def load(path: Path) -> tuple[dict | None, str]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"读不到 {path.name}：{exc}"
    try:
        body = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, f"{path.name} 不是 UTF-8 编码"
    data, err = parse_text(body)
    if data is None:
        return None, f"{path.name} {err}"
    return data, ""


def read_registered(mission: Path | str) -> list[str]:
    """cfggameplay.json 里已登记的预设路径（读不到就返回空列表）。"""
    path = gameplay_file(mission)
    if not path.is_file():
        return []
    data, err = load(path)
    if data is None:
        return []
    node = data
    for key in REG_KEYS:
        node = node.get(key) if isinstance(node, dict) else None
        if node is None:
            return []
    if not isinstance(node, list):
        return []
    return [str(x) for x in node if isinstance(x, str)]


def list_presets(mission: Path | str) -> list[Path]:
    folder = equip_dir(mission)
    try:
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".json"]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name.lower())


def status(mission: Path | str | None) -> dict:
    """面板顶部要显示的几个状态。"""
    out = {
        "mission": str(mission or ""),
        "dir": "",
        "dir_exists": False,
        "files": [],
        "registered": [],
        "unregistered": [],
        "error": "",
    }
    if not mission:
        out["error"] = "还没有地图目录"
        return out
    folder = equip_dir(mission)
    out["dir"] = str(folder)
    out["dir_exists"] = folder.is_dir()
    files = list_presets(mission)
    out["files"] = [p.name for p in files]
    reg = read_registered(mission)
    out["registered"] = reg
    reg_norm = {r.replace("\\", "/").lower() for r in reg}
    out["unregistered"] = [
        p.name for p in files
        if f"{EQUIP_DIR}/{p.name}".lower() not in reg_norm
        and p.name.lower() not in reg_norm
    ]
    gp = gameplay_file(mission)
    if gp.is_file():
        data, err = load(gp)
        if err:
            out["error"] = err
    return out


def gameplay_enabled(cfg_path: Path | str | None) -> bool | None:
    """serverDZ.cfg 里 enableCfgGameplayFile 是否开着；读不到返回 None。"""
    if not cfg_path:
        return None
    try:
        text = Path(cfg_path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for line in text.splitlines():
        if CFG_FLAG not in line:
            continue
        body = line.split("//")[0].strip().rstrip(";")
        if "=" not in body:
            continue
        value = body.split("=", 1)[1].strip()
        return value not in ("0", "false", "False", "")
    return None


# ------------------------------------------------------------------ 模板
def _slot(slot: str, item: str = "") -> dict:
    return {
        "slotName": slot,
        "discreteItemSets": [{
            "spawnWeight": 1,
            "itemType": item,
            "quickBarSlot": -1,
            "simpleChildrenUseDefaultAttributes": 1,
            "attributes": {
                "healthMin": 1, "healthMax": 1,
                "quantityMin": 1, "quantityMax": 1,
            },
            "complexChildrenTypes": [],
            "simpleChildrenTypes": [],
        }],
    }


def template_data() -> dict:
    """新建预设的内容：五个身上插槽 + 一组随身物品（类名都取自实战参考文件）。"""
    return {
        "spawnWeight": 1,
        "name": "默认套装",
        "characterTypes": [],
        "attachmentSlotItemSets": [
            _slot("Body", "HuntingJacket_Autumn"),
            _slot("Gloves", "LeatherGloves_Beige"),
            _slot("Legs", "HunterPants_Autumn"),
            _slot("Feet", "CombatBoots_Beige"),
            _slot("Back", "AssaultBag_Green"),
        ],
        "discreteUnsortedItemSets": [{
            "spawnWeight": 1,
            "name": "随身物品",
            "simpleChildrenUseDefaultAttributes": 1,
            "attributes": {
                "healthMin": 0.0, "healthMax": 0.0,
                "quantityMin": 0.0, "quantityMax": 0.0,
            },
            "complexChildrenTypes": [],
            "simpleChildrenTypes": ["Apple", "BandageDressing", "Matchbox"],
        }],
    }


def dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=4) + "\n"


# ------------------------------------------------------------------ 写入
def _backup(path: Path) -> None:
    if path.is_file():
        try:
            from . import snapshots as _bk
            _bk.snapshot_before_write(path)
            return
        except Exception:  # noqa: BLE001
            pass
        try:
            bak = path.with_name(path.name + ".bak")
            if not bak.exists():
                shutil.copy2(path, bak)
        except OSError:
            pass


def ensure_registration(mission: Path | str, rels: list[str]) -> tuple[list[str], str]:
    """把 rels 里还没登记的路径补进 PlayerData.spawnGearPresetFiles。

    返回 (新登记进去的路径, 错误说明)。已经登记过的不重复加，顺序不动。
    """
    mission = Path(mission)
    path = gameplay_file(mission)
    wanted = [r.replace("\\", "/") for r in rels if r.strip()]
    if not wanted:
        return [], ""

    if path.is_file():
        data, err = load(path)
        if data is None:
            return [], err
    else:
        data = {"version": DEFAULT_VERSION}

    player = data.get("PlayerData")
    if not isinstance(player, dict):
        player = {}
        data["PlayerData"] = player
    current = player.get("spawnGearPresetFiles")
    if not isinstance(current, list):
        current = []
        player["spawnGearPresetFiles"] = current

    seen = {str(x).replace("\\", "/").lower() for x in current if isinstance(x, str)}
    added: list[str] = []
    for rel in wanted:
        if rel.lower() in seen:
            continue
        current.append(rel)
        seen.add(rel.lower())
        added.append(rel)

    if not added and path.is_file():
        return [], ""

    _backup(path)
    try:
        path.write_text(dumps(data), encoding="utf-8")
    except OSError as exc:
        return [], f"写入 {path.name} 失败：{exc}"
    return added, ""


def create(mission: Path | str) -> tuple[bool, str, list[str]]:
    """一键创建：目录 + 模板文件 + 登记。幂等，重复点只会补缺的那一步。"""
    mission = Path(mission)
    if not mission.is_dir():
        return False, "地图目录不存在", []
    steps: list[str] = []

    folder = equip_dir(mission)
    if not folder.is_dir():
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"建不了 {EQUIP_DIR} 目录：{exc}", []
        steps.append(f"新建目录 {EQUIP_DIR}/")
    else:
        steps.append(f"目录 {EQUIP_DIR}/ 已存在")

    target = folder / EQUIP_FILE
    if not target.is_file():
        try:
            target.write_text(dumps(template_data()), encoding="utf-8")
        except OSError as exc:
            return False, f"写不了 {EQUIP_FILE}：{exc}", steps
        steps.append(f"写入模板 {EQUIP_FILE}")
    else:
        steps.append(f"{EQUIP_FILE} 已存在，保留原内容")

    rels = [rel_path(p) for p in list_presets(mission)]
    added, err = ensure_registration(mission, rels)
    if err:
        return False, err, steps
    gp = gameplay_file(mission)
    if added:
        steps.append(
            f"已登记 {len(added)} 个预设到 cfggameplay.json"
            f"（PlayerData.spawnGearPresetFiles）；原件备份为 {gp.name}.bak")
    else:
        steps.append("cfggameplay.json 里已登记过，未重复写入")
    return True, "；".join(steps), rels


def create_preset(mission: Path | str, name: str) -> tuple[bool, str, Path | None]:
    """在 SpawnGear 里新建一份**命名**预设（模板内容）并登记。

    与 ``create()`` 的区别：``create()`` 是「一键建档」（目录 + 固定模板 + 登记），
    这个是多预设场景下的「新建」——文件名由用户给，``name`` 字段默认取文件名。

    返回 (成功?, 说明, 新文件路径)。重名直接拒绝，不覆盖已有预设。
    """
    mission = Path(mission)
    if not mission.is_dir():
        return False, "地图目录不存在", None
    clean = clean_name(name)
    if not clean:
        return False, "文件名不合法（不能为空，也不能含 / \\ : * ? \" < > |）", None

    folder = equip_dir(mission)
    if not folder.is_dir():
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"建不了 {EQUIP_DIR} 目录：{exc}", None

    target = folder / clean
    if target.exists():
        return False, f"{clean} 已经存在", None

    data = template_data()
    data["name"] = target.stem
    try:
        target.write_text(dumps(data), encoding="utf-8")
    except OSError as exc:
        return False, f"写不了 {clean}：{exc}", None

    rels = [rel_path(p) for p in list_presets(mission)]
    added, err = ensure_registration(mission, rels)
    if err:
        return False, f"{clean} 已建好，但登记失败：{err}", target
    msg = f"已新建 {clean}"
    msg += "，并登记到 cfggameplay.json" if added else "（cfggameplay.json 里已登记）"
    return True, msg, target


# ------------------------------------------------------------------ 视图模型
@dataclass
class CandidateView:
    """一个插槽里的**一件候选物品**（= ``discreteItemSets`` 里的一项）。"""

    index: int
    item: str
    weight: int
    health: tuple[float, float]
    quantity: tuple[float, float]
    children: list[str]                 # simpleChildrenTypes
    complex_children: list[str]         # complexChildrenTypes[].itemType（只读）
    quickbar: int = -1

    @property
    def summary(self) -> str:
        """一行白话摘要，给卡片标题/解读用。"""
        bits = [f"权重 {self.weight}",
                f"耐久 {_pct(self.health[0])}~{_pct(self.health[1])}",
                f"数量 {_pct(self.quantity[0])}~{_pct(self.quantity[1])}"]
        if self.children:
            bits.append(f"子物品 {len(self.children)} 件")
        if self.complex_children:
            bits.append(f"复杂子物品 {len(self.complex_children)} 件")
        return " ｜ ".join(bits)


@dataclass
class SlotView:
    index: int
    slot: str
    label: str
    item: str
    children: list[str]
    extra: list[str]
    candidates: list[CandidateView] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        """这个插槽一件候选都没有（= 不生成装备）。"""
        return not any(c.item.strip() for c in self.candidates)


@dataclass
class CargoView:
    index: int
    name: str
    weight: int
    simple: list[str]
    extra: list[str]


def _slots_list(data: dict) -> list:
    slots = data.get("attachmentSlotItemSets")
    if not isinstance(slots, list):
        slots = []
        data["attachmentSlotItemSets"] = slots
    return slots


def _cargo_list(data: dict) -> list:
    cargo = data.get("discreteUnsortedItemSets")
    if not isinstance(cargo, list):
        cargo = []
        data["discreteUnsortedItemSets"] = cargo
    return cargo


def _first_set(slot: dict) -> dict:
    sets = slot.get("discreteItemSets")
    if not isinstance(sets, list):
        sets = []
        slot["discreteItemSets"] = sets
    if not sets:
        fresh = _slot(str(slot.get("slotName") or ""))["discreteItemSets"][0]
        sets.append(fresh)
        return fresh
    first = sets[0]
    if not isinstance(first, dict):
        first = {}
        sets[0] = first
    return first


def _names(node: object) -> list[str]:
    if isinstance(node, list):
        return [str(x.get("itemType")) for x in node
                if isinstance(x, dict) and x.get("itemType")]
    return []


def _int(value: object, fallback: int) -> int:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return fallback


def _float(value: object, fallback: float) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return fallback


def _pct(value: float) -> str:
    """0.85 → 「85%」；整数就不带小数点（1 → 「100%」）。"""
    num = value * 100
    if abs(num - round(num)) < 0.05:
        return f"{int(round(num))}%"
    return f"{num:.1f}%"


def _pair(node: object, lo: str, hi: str, fallback: float) -> tuple[float, float]:
    attrs = node if isinstance(node, dict) else {}
    return (_float(attrs.get(lo), fallback), _float(attrs.get(hi), fallback))


def candidates_of(data: dict, slot_index: int) -> list[CandidateView]:
    """某个插槽的全部候选物品（含属性区间与子物品）。"""
    lst = _slots_list(data)
    if not 0 <= slot_index < len(lst) or not isinstance(lst[slot_index], dict):
        return []
    sets = lst[slot_index].get("discreteItemSets")
    if not isinstance(sets, list):
        return []
    out: list[CandidateView] = []
    for i, raw in enumerate(sets):
        if not isinstance(raw, dict):
            continue
        simple = raw.get("simpleChildrenTypes")
        out.append(CandidateView(
            index=i,
            item=str(raw.get("itemType") or ""),
            weight=_int(raw.get("spawnWeight"), 1),
            health=_pair(raw.get("attributes"), "healthMin", "healthMax", 1.0),
            quantity=_pair(raw.get("attributes"), "quantityMin", "quantityMax", 1.0),
            children=[str(x) for x in simple] if isinstance(simple, list) else [],
            complex_children=_names(raw.get("complexChildrenTypes")),
            quickbar=_int(raw.get("quickBarSlot"), -1),
        ))
    return out


def slots(data: dict) -> list[SlotView]:
    out: list[SlotView] = []
    for i, slot in enumerate(_slots_list(data)):
        if not isinstance(slot, dict):
            continue
        code = str(slot.get("slotName") or "")
        cands = candidates_of(data, i)
        first = cands[0] if cands else None
        out.append(SlotView(
            index=i,
            slot=code,
            label=SLOT_LABELS.get(code, code or "（未命名）"),
            item=first.item if first else "",
            children=list(first.children) if first else [],
            extra=list(first.complex_children) if first else [],
            candidates=cands,
        ))
    return out


def cargo(data: dict) -> list[CargoView]:
    out: list[CargoView] = []
    for i, group in enumerate(_cargo_list(data)):
        if not isinstance(group, dict):
            continue
        simple = group.get("simpleChildrenTypes")
        out.append(CargoView(
            index=i,
            name=str(group.get("name") or ""),
            weight=int(group.get("spawnWeight") or 1),
            simple=[str(x) for x in simple] if isinstance(simple, list) else [],
            extra=_names(group.get("complexChildrenTypes")),
        ))
    return out


def preset_name(data: dict) -> str:
    return str(data.get("name") or "")


def preset_weight(data: dict) -> int:
    try:
        return int(data.get("spawnWeight") or 1)
    except (TypeError, ValueError):
        return 1


def set_preset_name(data: dict, name: str) -> None:
    data["name"] = name


def set_preset_weight(data: dict, weight: int) -> None:
    # 官方玩家生成逻辑：spawnWeight < 1 的预设会被跳过
    data["spawnWeight"] = max(1, int(weight))


def add_slot(data: dict, code: str = "Body", item: str = "") -> int:
    lst = _slots_list(data)
    lst.append(_slot(code, item))
    return len(lst) - 1


def remove_slot(data: dict, index: int) -> bool:
    lst = _slots_list(data)
    if not 0 <= index < len(lst):
        return False
    del lst[index]
    return True


def set_slot(data: dict, index: int, *, code: str | None = None,
             item: str | None = None, children: list[str] | None = None) -> bool:
    lst = _slots_list(data)
    if not 0 <= index < len(lst) or not isinstance(lst[index], dict):
        return False
    slot = lst[index]
    if code is not None:
        slot["slotName"] = code
    first = _first_set(slot)
    if item is not None:
        first["itemType"] = item
    if children is not None:
        first["simpleChildrenTypes"] = [c for c in children if c]
    return True


# ------------------------------------------------------------------ 候选物品
def add_candidate(data: dict, slot_index: int, item: str = "") -> int:
    """给某个插槽加一件候选物品（返回新下标；插槽不存在返回 -1）。"""
    lst = _slots_list(data)
    if not 0 <= slot_index < len(lst) or not isinstance(lst[slot_index], dict):
        return -1
    sets = lst[slot_index].get("discreteItemSets")
    if not isinstance(sets, list):
        sets = []
        lst[slot_index]["discreteItemSets"] = sets
    code = str(lst[slot_index].get("slotName") or "")
    sets.append(_slot(code, item)["discreteItemSets"][0])
    return len(sets) - 1


def remove_candidate(data: dict, slot_index: int, cand_index: int) -> bool:
    """删掉一件候选物品。删空后这个插槽就不生成装备（卡片会提示）。"""
    lst = _slots_list(data)
    if not 0 <= slot_index < len(lst) or not isinstance(lst[slot_index], dict):
        return False
    sets = lst[slot_index].get("discreteItemSets")
    if not isinstance(sets, list) or not 0 <= cand_index < len(sets):
        return False
    del sets[cand_index]
    return True


def set_candidate(data: dict, slot_index: int, cand_index: int, *,
                  item: str | None = None, weight: int | None = None,
                  health: tuple[float, float] | None = None,
                  quantity: tuple[float, float] | None = None,
                  children: list[str] | None = None) -> bool:
    """改一件候选物品。只动传进来的那几项，其它键原样保留。"""
    lst = _slots_list(data)
    if not 0 <= slot_index < len(lst) or not isinstance(lst[slot_index], dict):
        return False
    sets = lst[slot_index].get("discreteItemSets")
    if not isinstance(sets, list) or not 0 <= cand_index < len(sets):
        return False
    node = sets[cand_index]
    if not isinstance(node, dict):
        node = {}
        sets[cand_index] = node
    if item is not None:
        node["itemType"] = item
    if weight is not None:
        node["spawnWeight"] = max(1, int(weight))
    if children is not None:
        node["simpleChildrenTypes"] = [c for c in children if c]
    if health is not None or quantity is not None:
        attrs = node.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {"healthMin": 1, "healthMax": 1,
                     "quantityMin": 1, "quantityMax": 1}
            node["attributes"] = attrs
        if health is not None:
            lo, hi = _clamp01(health)
            attrs["healthMin"], attrs["healthMax"] = lo, hi
        if quantity is not None:
            lo, hi = _clamp01(quantity)
            attrs["quantityMin"], attrs["quantityMax"] = lo, hi
    return True


def _clamp01(pair: tuple[float, float]) -> tuple[float, float]:
    """属性区间夹在 0~1，并保证 min ≤ max（官方按比例读）。"""
    lo = min(1.0, max(0.0, float(pair[0])))
    hi = min(1.0, max(0.0, float(pair[1])))
    return (min(lo, hi), max(lo, hi))


def add_cargo(data: dict, name: str = "随身物品", items: list[str] | None = None) -> int:
    lst = _cargo_list(data)
    lst.append({
        "spawnWeight": 1,
        "name": name,
        "simpleChildrenUseDefaultAttributes": 1,
        "attributes": {
            "healthMin": 0.0, "healthMax": 0.0,
            "quantityMin": 0.0, "quantityMax": 0.0,
        },
        "complexChildrenTypes": [],
        "simpleChildrenTypes": list(items or []),
    })
    return len(lst) - 1


def remove_cargo(data: dict, index: int) -> bool:
    lst = _cargo_list(data)
    if not 0 <= index < len(lst):
        return False
    del lst[index]
    return True


def set_cargo(data: dict, index: int, *, name: str | None = None,
              items: list[str] | None = None, weight: int | None = None) -> bool:
    lst = _cargo_list(data)
    if not 0 <= index < len(lst) or not isinstance(lst[index], dict):
        return False
    group = lst[index]
    if name is not None:
        group["name"] = name
    if items is not None:
        group["simpleChildrenTypes"] = [i for i in items if i]
    if weight is not None:
        group["spawnWeight"] = max(1, int(weight))
    return True


def split_items(text: str) -> list[str]:
    """把「AK101, Mag_STANAG_30Rnd」拆成列表（中英文逗号都认）。"""
    parts = text.replace("，", ",").replace(";", ",").split(",")
    return [p.strip().strip('"') for p in parts if p.strip()]


def join_items(items: list[str]) -> str:
    return ", ".join(items)


# ------------------------------------------------------------------ 中文解读
def describe(data: dict) -> str:
    """把整份预设翻成人话：每段讲它是什么、每个数字什么意义。

    这是给「看不懂 JSON」的人看的：结构、键名、含义一一对应，
    不做任何猜测 —— 表里没收录的键不出现在解读里（它们原样留在文件里）。
    """
    if not isinstance(data, dict):
        return "这个文件不是一个 JSON 对象，没法解读。"

    lines: list[str] = []
    slot_views = slots(data)
    cargo_views = cargo(data)

    lines.append("【这份文件是什么】")
    lines.append(f"  出生装备预设。服务器在玩家出生时，从 cfggameplay.json 的")
    lines.append(f"  PlayerData.spawnGearPresetFiles 列出的所有预设里按权重抽一份，")
    lines.append(f"  再照它把装备穿到身上、把随身物品塞进背包。")
    lines.append("")
    lines.append("【预设本身】")
    lines.append(f"  spawnWeight    = {preset_weight(data)}")
    lines.append(f"      {_SHORT_NOTES['spawnWeight']}")
    name = preset_name(data)
    lines.append(f"  name           = {json.dumps(name, ensure_ascii=False)}")
    lines.append(f"      {_SHORT_NOTES['name']}")
    types = data.get("characterTypes")
    shown = ([str(x) for x in types] if isinstance(types, list) else [])
    lines.append(f"  characterTypes = [{', '.join(shown)}]")
    lines.append(f"      {_SHORT_NOTES['characterTypes']}")
    lines.append("")

    lines.append(f"【身上装备 · {len(slot_views)} 个插槽】")
    if not slot_views:
        lines.append("  没有配置任何身体插槽 —— 玩家出生时身上是空的。")
    for no, slot in enumerate(slot_views, 1):
        hint = SLOT_LABELS.get(slot.slot, "")
        head = f"{no}. {hint}（{slot.slot}）" if hint else f"{no}. {slot.slot or '（未命名插槽）'}"
        lines.append(f"  {head} — {len([c for c in slot.candidates if c.item.strip()])} 件候选")
        if slot.empty:
            lines.append("     · 这个插槽没有物品，不会生成")
            continue
        for cand in slot.candidates:
            if not cand.item.strip():
                lines.append("     · （空候选，不会生成任何东西）")
                continue
            lines.append(f"     · {cand.item}")
            lines.append(f"       {cand.summary}")
            if cand.children:
                lines.append(f"       子物品 / 配件：{'、'.join(cand.children)}")
            if cand.complex_children:
                lines.append(f"       复杂子物品（只读）：{'、'.join(cand.complex_children)}")
    lines.append("")

    lines.append(f"【随身物品 · {len(cargo_views)} 组】")
    if not cargo_views:
        lines.append("  没有随身物品 —— 玩家身上只有装备，口袋里是空的。")
    for no, group in enumerate(cargo_views, 1):
        title = group.name or "（未命名分组）"
        lines.append(f"  {no}. {title}（权重 {group.weight}）— "
                     f"一起生成 {len(group.simple)} 件")
        if group.simple:
            lines.append(f"     {'、'.join(group.simple)}")
        else:
            lines.append("     这一组是空的")
        if group.extra:
            lines.append(f"     复杂物品（只读）：{'、'.join(group.extra)}")
    lines.append("")
    lines.append("【要生效还得满足】")
    lines.append("  · cfggameplay.json 的 PlayerData.spawnGearPresetFiles 里有本文件的相对路径")
    lines.append("  · serverDZ.cfg 里 enableCfgGameplayFile = 1")
    lines.append("    （填 0 的话整份 cfggameplay.json 都不读，这里配了也不会生效）")
    return "\n".join(lines)

