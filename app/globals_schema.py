"""地图配置 · ``db/globals.xml`` 的字段说明与无损读写（纯逻辑，不依赖 Qt）。

``globals.xml`` 是 DayZ 中央经济（CE）的全局参数：人口上限、清理时间、战利品刷新、
玩家计时、世界环境等。结构很简单::

    <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <variables>
        <var name="AnimalMaxCount" type="0" value="200"/>
        ...
    </variables>

设计要点：
- 原版 30 个变量在这里登记：中文名 / 说明 / 单位 / 默认值 / 分组 / 控件类型
  （参考 BI Wiki「Central Economy Configuration」）；
- **无损**：只替换被改字段所在那一行的 ``value="..."``，其余行、注释、缩进原样保留；
  把值改回打开时的原值，整份文本与原文逐字节一致；
- ``type`` 属性：0=整数，1=浮点，2=字符串；开关型变量在文件里也是 ``type="0"``（0/1）；
- 文件里出现的**未知变量**（模组新增）照常解析，放进「其他变量」分组，不丢。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KIND_INT = "int"
KIND_FLOAT = "float"
KIND_BOOL = "bool"
KIND_TEXT = "text"

KIND_CN = {
    KIND_INT: "整数",
    KIND_FLOAT: "小数",
    KIND_BOOL: "开关",
    KIND_TEXT: "文本",
}

TYPE_INT = 0
TYPE_FLOAT = 1
TYPE_STRING = 2

MAX_INT = 2_000_000_000

GROUP_ORDER: list[str] = ["caps", "cleanup", "flags", "loot", "timers", "world"]
GROUP_TITLES: dict[str, str] = {
    "caps": "人口上限",
    "cleanup": "尸体与物品清理",
    "flags": "领地旗帜",
    "loot": "战利品刷新",
    "timers": "玩家计时",
    "world": "世界与环境",
}


@dataclass(frozen=True)
class GlobalSpec:
    name: str
    label: str
    group: str
    desc: str
    kind: str = KIND_INT
    unit: str = ""
    default: object = 0
    lo: float | int = 0
    hi: float | int = MAX_INT
    step: float | int = 1

    @property
    def type_id(self) -> int:
        return TYPE_FLOAT if self.kind == KIND_FLOAT else TYPE_INT


def _s(
    name: str, label: str, group: str, desc: str, *, kind: str = KIND_INT,
    unit: str = "", default: object = 0, lo: float | int = 0,
    hi: float | int = MAX_INT, step: float | int = 1,
) -> GlobalSpec:
    return GlobalSpec(name, label, group, desc, kind=kind, unit=unit,
                      default=default, lo=lo, hi=hi, step=step)


# 30 个原版 globals.xml 变量（分组顺序 = 界面展示顺序）
SPECS: list[GlobalSpec] = [
    # ---- 人口上限 -------------------------------------------------------
    _s("AnimalMaxCount", "动物上限", "caps",
       "全图同时存在的动物数量上限（不含环境生物）", unit="只", default=200),
    _s("ZombieMaxCount", "感染者上限", "caps",
       "全图同时存在的感染者数量上限", unit="只", default=1000),
    # ---- 尸体与物品清理 -------------------------------------------------
    _s("CleanupAvoidance", "清理避让距离", "cleanup",
       "离玩家多近的物品不会被清理（安全避让半径）", unit="米", default=100),
    _s("CleanupLifetimeDeadAnimal", "动物尸体清理", "cleanup",
       "动物尸体保留多久后清理", unit="秒", default=1200),
    _s("CleanupLifetimeDeadInfected", "感染者尸体清理", "cleanup",
       "感染者尸体保留多久后清理", unit="秒", default=330),
    _s("CleanupLifetimeDeadPlayer", "玩家尸体清理", "cleanup",
       "玩家尸体保留多久后清理", unit="秒", default=3600),
    _s("CleanupLifetimeDefault", "默认清理时间", "cleanup",
       "没有单独寿命的已损坏物品（damage≥1.0）保留多久", unit="秒", default=45),
    _s("CleanupLifetimeLimit", "单次清理数量", "cleanup",
       "每次标准清理最多一次删掉多少件物品", unit="件", default=50),
    _s("CleanupLifetimeRuined", "损坏物品清理", "cleanup",
       "已损坏（ruined）的战利品保留多久后清理", unit="秒", default=330),
    # ---- 领地旗帜 -------------------------------------------------------
    _s("FlagRefreshFrequency", "旗帜刷新间隔", "flags",
       "旗帜多久刷新一次物品寿命（默认 432000 秒 = 5 天）", unit="秒", default=432000),
    _s("FlagRefreshMaxDuration", "旗帜最长持续", "flags",
       "旗帜刷新最多持续多久（默认 3456000 秒 = 40 天）", unit="秒", default=3456000),
    # ---- 战利品刷新 -----------------------------------------------------
    _s("InitialSpawn", "初始生成比例", "loot",
       "开服首次启动（没有存档时）刷出多少战利品", unit="%", default=100, hi=100),
    _s("RestartSpawn", "重启补充比例", "loot",
       "服务器重启时补充刷出多少战利品（相对满额）", unit="%", default=0, hi=100),
    _s("SpawnInitial", "初始尝试次数", "loot",
       "开服时为物品生成允许的初始测试次数", unit="次", default=1200),
    _s("LootSpawnAvoidance", "刷新避让距离", "loot",
       "离玩家多近不刷出战利品（刷新避让半径）", unit="米", default=100),
    _s("LootProxyPlacement", "允许容器接收", "loot",
       "允许占位 / 投递容器接收战利品", kind=KIND_BOOL, default=1),
    _s("LootDamageMin", "最低刷新损坏", "loot",
       "新刷出战利品的最低损坏程度（0 完好 ~ 1 损坏）", kind=KIND_FLOAT,
       default=0.0, lo=0.0, hi=1.0, step=0.01),
    _s("LootDamageMax", "最高刷新损坏", "loot",
       "新刷出战利品的最高损坏程度（0 完好 ~ 1 损坏）", kind=KIND_FLOAT,
       default=0.82, lo=0.0, hi=1.0, step=0.01),
    _s("RespawnAttempt", "重生尝试次数", "loot",
       "单件物品重生时进行多少次尝试", unit="次", default=2),
    _s("RespawnLimit", "单次重生数量", "loot",
       "同一种物品一次最多重生多少件", unit="件", default=20),
    _s("RespawnTypes", "单次重生种类", "loot",
       "一次最多重生多少种不同物品", unit="种", default=12),
    # ---- 玩家计时 -------------------------------------------------------
    _s("TimeLogin", "登录时间", "timers",
       "进入服务器时的登录准备时间", unit="秒", default=15),
    _s("TimeLogout", "登出时间", "timers",
       "退出服务器时的登出读条时间", unit="秒", default=15),
    _s("TimePenalty", "处罚时间", "timers",
       "玩家仍在游戏内时的额外惩罚时间", unit="秒", default=20),
    _s("TimeHopping", "跳服惩罚", "timers",
       "跳服（切换服务器）后的冷却惩罚时间", unit="秒", default=60),
    # ---- 世界与环境 -----------------------------------------------------
    _s("FoodDecay", "食物腐烂", "world",
       "开启食物腐烂（需同时开启「世界湿润与温度」）", kind=KIND_BOOL, default=1),
    _s("WorldWetTempUpdate", "世界湿润与温度", "world",
       "允许更新世界中所有物品的湿度与温度", kind=KIND_BOOL, default=1),
    _s("IdleModeCountdown", "空闲模式倒计时", "world",
       "服务器无人多久后进入经济空闲模式", unit="秒", default=60),
    _s("IdleModeStartup", "启动即空闲", "world",
       "服务器启动时即启用经济空闲模式", kind=KIND_BOOL, default=1),
    _s("ZoneSpawnDist", "刷怪触发距离", "world",
       "离玩家多远时触发附近区域的动态感染者生成", unit="米", default=300),
]

SPEC_BY_NAME: dict[str, GlobalSpec] = {s.name: s for s in SPECS}

# ---------------------------------------------------------------- 解析 / 写回

_VAR_RE = re.compile(r"<var\b([^>]*?)(/?)>", re.I | re.S)
_ATTR_RE = re.compile(r"""([A-Za-z_][\w:.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_VALUE_ATTR_RE = re.compile(r"""(\bvalue\s*=\s*)(["'])(.*?)\2""", re.I | re.S)


@dataclass
class VarItem:
    """文件里的一条 ``<var .../>``。"""

    name: str
    type_id: int | None
    value: str
    orig_value: str
    line: int            # 所在行号（0 起，按 \n 切）
    spec: GlobalSpec | None
    order: int

    @property
    def known(self) -> bool:
        return self.spec is not None

    @property
    def is_changed(self) -> bool:
        return self.value != self.orig_value

    @property
    def kind(self) -> str:
        if self.spec is not None:
            return self.spec.kind
        if self.type_id == TYPE_FLOAT:
            return KIND_FLOAT
        if self.type_id == TYPE_STRING:
            return KIND_TEXT
        return KIND_INT


def _parse_attrs(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(raw):
        key = m.group(1).lower()
        out.setdefault(key, m.group(2) if m.group(2) is not None else (m.group(3) or ""))
    return out


class Doc:
    """一份 globals.xml 的解析结果 + 当前行文本（保留原文排版）。"""

    def __init__(self, text: str) -> None:
        self._orig_lines: list[str] = text.split("\n")
        self._lines: list[str] = list(self._orig_lines)
        self.items: list[VarItem] = []
        self._by_name: dict[str, VarItem] = {}
        self.error: str = ""
        for i, line in enumerate(self._orig_lines):
            m = _VAR_RE.search(line)
            if not m:
                continue
            attrs = _parse_attrs(m.group(1))
            name = (attrs.get("name") or "").strip()
            if not name:
                continue
            raw_type = (attrs.get("type") or "").strip()
            try:
                type_id: int | None = int(raw_type) if raw_type != "" else None
            except ValueError:
                type_id = None
            value = attrs.get("value", "")
            spec = SPEC_BY_NAME.get(name)
            item = VarItem(name=name, type_id=type_id, value=value,
                           orig_value=value, line=i, spec=spec,
                           order=len(self.items))
            self.items.append(item)
            self._by_name.setdefault(name, item)
        if not self.items:
            self.error = "文件里没有找到 <var name=\"…\" value=\"…\"/> 条目"

    # -- 查询 -----------------------------------------------------------
    def get(self, name: str) -> VarItem | None:
        return self._by_name.get(name)

    def changed_names(self) -> list[str]:
        return [it.name for it in self.items if it.is_changed]

    def text(self) -> str:
        return "\n".join(self._lines)

    def commit(self) -> None:
        """保存成功后：把当前文本当作新的原文基准（原值 / 改动统计清零）。"""
        self._orig_lines = list(self._lines)
        for it in self.items:
            it.orig_value = it.value

    # -- 修改 -----------------------------------------------------------
    def set_value(self, item: VarItem, value: str) -> bool:
        """把一条变量的 value 写进它所在的那一行（只动 value 属性）。"""
        if item.line < 0 or item.line >= len(self._orig_lines):
            return False
        new_value = str(value)
        if new_value == item.orig_value:
            item.value = item.orig_value
            self._lines[item.line] = self._orig_lines[item.line]
            return True
        line = self._orig_lines[item.line]
        m = _VALUE_ATTR_RE.search(line)
        if m is None:
            return False
        quote = m.group(2)
        safe = new_value if quote == "'" else new_value.replace('"', "&quot;")
        new_line = line[:m.start()] + m.group(1) + quote + safe + quote + line[m.end():]
        item.value = new_value
        self._lines[item.line] = new_line
        return True


def parse(text: str) -> tuple[Doc | None, str]:
    """解析 globals.xml 文本；失败返回 (None, 错误说明)。"""
    doc = Doc(text)
    if doc.error:
        return None, doc.error
    return doc, ""


# ---------------------------------------------------------------- 值转换

def parse_value(spec: GlobalSpec | None, raw: str, *, kind: str | None = None) -> object:
    """把文件里的字符串值转成控件使用的值（bool / int / float / str）。"""
    k = kind or (spec.kind if spec is not None else KIND_TEXT)
    s = str(raw).strip()
    if k == KIND_BOOL:
        low = s.lower()
        if low in ("", "0", "false", "off", "no"):
            return False
        try:
            return float(low) != 0.0
        except ValueError:
            return True
    if k == KIND_INT:
        try:
            return int(float(s)) if s else 0
        except ValueError:
            return 0
    if k == KIND_FLOAT:
        try:
            return float(s) if s else 0.0
        except ValueError:
            return 0.0
    return str(raw)


def value_to_text(spec: GlobalSpec | None, value: object, *,
                  kind: str | None = None) -> str:
    """控件值 → 写回 value 属性的字符串。"""
    k = kind or (spec.kind if spec is not None else KIND_TEXT)
    if k == KIND_BOOL:
        return "1" if value else "0"
    if k == KIND_INT:
        try:
            return str(int(round(float(value))))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return "0"
    if k == KIND_FLOAT:
        try:
            s = ("%.2f" % float(value)).rstrip("0")  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return "0.0"
        return s + "0" if s.endswith(".") else s
    return str(value)
