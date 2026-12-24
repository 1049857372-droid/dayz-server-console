"""cfggameplay.json 字段表：中文标签 / 类型 / 范围 / 默认值（可视化模式用）。

★ 出处（唯一权威，不臆造）：官方脚本源码 ``3_Game/CfgGameplayDataJson.c``，
  本机副本在 ``A_A工作空间/_开发产物/SG_Hideout_诊断/dz_scripts/scripts/3_Game/``。
  每个字段名、类型都对着该文件的类成员抄，枚举值对着 ``3_Game/constants.c``
  （HitDirectionModes / HitIndicatorType）与同文件的 EWeaponObstructionMode。

设计边界
--------
- 本表**只登记官方类里存在的键**。用户文件里出现表外的键（例如旧版本的
  ``disableColdAreaBuildingCheck``）可视化不显示，但保存时原样保留 ——
  ``apply_values()`` 只改它认识的路径，不做整份重建。
- 只有用户真的改过的字段才写回（见 ``GameplayPage._commit``）：可视化模式
  打开一次不会把整份 JSON 重排、也不会凭空补一堆键。
- ``aliases`` 用来兼容改过名的键：读时先找官方名，找不到再看别名；
  写时保持文件里原来用的那个名字，避免同一份文件出现两个近似键。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field as dc_field

KIND_BOOL = "bool"
KIND_INT = "int"
KIND_FLOAT = "float"
KIND_STR = "str"
KIND_INTS = "ints"
KIND_FLOATS = "floats"
KIND_STRS = "strs"

ENUM_OBSTRUCTION = ((0, "禁用（不遮挡）"), (1, "启用（先遮挡再抬起）"), (2, "始终遮挡"))
ENUM_HIT_DIRECTION = ((0, "关闭"), (1, "固定方向"), (2, "动态方向"))
ENUM_HIT_STYLE = ((0, "飞溅"), (1, "尖刺"), (2, "箭头"))


@dataclass(frozen=True)
class Field:
    """一个可编辑的 JSON 键。"""

    key: str
    label: str
    kind: str
    desc: str = ""
    unit: str = ""
    lo: float = 0.0
    hi: float = 100.0
    step: float = 0.1
    decimals: int = 2
    enum: tuple[tuple[int, str], ...] = ()
    aliases: tuple[str, ...] = ()
    default: object = None

    @property
    def is_bool(self) -> bool:
        return self.kind == KIND_BOOL

    @property
    def is_list(self) -> bool:
        return self.kind in (KIND_INTS, KIND_FLOATS, KIND_STRS)


@dataclass(frozen=True)
class Group:
    """一组字段（对应 JSON 里的一层对象）。"""

    title: str
    path: tuple[str, ...]
    note: str = ""
    fields: tuple[Field, ...] = dc_field(default_factory=tuple)

    @property
    def dotted(self) -> str:
        return ".".join(self.path)


GROUPS: tuple[Group, ...] = (
    Group(
        "常规设置", ("GeneralData",),
        "服务器整体规则，改完要重启服务器。",
        (
            Field("disableBaseDamage", "关闭基地伤害", KIND_BOOL,
                  "基地部件不再因受到攻击而掉血", default=False),
            Field("disableContainerDamage", "关闭容器损伤", KIND_BOOL,
                  "储物箱、帐篷等容器不再掉血", default=False),
            Field("disableRespawnDialog", "关闭重生选择", KIND_BOOL,
                  "死亡后不再弹出重生点选择界面", default=False),
            Field("disableRespawnInUnconsciousness", "昏迷也能重生", KIND_BOOL,
                  "开启后昏迷状态可以直接重生（等于放弃救援）", default=False),
            Field("disableBaseDecay", "关闭基地腐坏", KIND_BOOL,
                  "官方类里有这个字段，但当前版本 InitServer 没有读取它，可能不生效",
                  default=False),
        ),
    ),
    Group(
        "玩家数据", ("PlayerData",),
        "出生装备的文件列表就在这一层（spawnGearPresetFiles）。",
        (
            Field("disablePersonalLight", "关闭个人光源", KIND_BOOL,
                  "关闭角色自带的微光，夜里更黑", default=False),
            Field("disable2dMap", "禁用 2D 地图", KIND_BOOL,
                  "1.24 之后加入：禁止打开 2D 地图", default=False),
            Field("spawnGearPresetFiles", "出生装备预设文件", KIND_STRS,
                  "每项是相对地图目录的 JSON 路径，例如 SpawnGear/AllCharacter.json。"
                  "「自定义初始装备」会自动往这里登记",
                  default=()),
        ),
    ),
    Group(
        "体力 · 负重", ("PlayerData", "StaminaData"),
        "消耗类修正系数：0.5 = 只花一半体力，1 = 原版，2 = 双倍消耗。",
        (
            Field("staminaWeightLimitThreshold", "负重阈值", KIND_FLOAT,
                  "总重量超过这个值（单位：克）就开始扣体力", "克", 0, 200000, 50, 0, default=6000.0),
            Field("staminaMax", "体力上限", KIND_FLOAT,
                  "满体力数值；0 会被官方校验判为非法", "", 1, 1000, 1, 1, default=100.0),
            Field("staminaKgToStaminaPercentPenalty", "超重惩罚", KIND_FLOAT,
                  "每超重 1 公斤额外消耗的体力百分比系数", "", 0, 100, 0.01, 2, default=1.75),
            Field("staminaMinCap", "体力下限", KIND_FLOAT,
                  "体力最低停留值，不会掉到 0", "", 0, 100, 0.5, 1, default=5.0),
            Field("sprintStaminaModifierErc", "站立冲刺消耗", KIND_FLOAT,
                  "站立冲刺的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
            Field("sprintStaminaModifierCro", "蹲伏冲刺消耗", KIND_FLOAT,
                  "蹲着冲刺的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
            Field("sprintSwimmingStaminaModifier", "游泳冲刺消耗", KIND_FLOAT,
                  "水里加速游的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
            Field("sprintLadderStaminaModifier", "爬梯消耗", KIND_FLOAT,
                  "快速爬梯的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
            Field("meleeStaminaModifier", "近战消耗", KIND_FLOAT,
                  "近战攻击与闪避的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
            Field("obstacleTraversalStaminaModifier", "翻越消耗", KIND_FLOAT,
                  "翻越、攀爬障碍的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
            Field("holdBreathStaminaModifier", "屏息消耗", KIND_FLOAT,
                  "屏息瞄准的体力消耗系数", "", 0, 10, 0.05, 2, default=1.0),
        ),
    ),
    Group(
        "休克恢复", ("PlayerData", "ShockHandlingData"),
        "被打晕、打休克后的恢复速度。",
        (
            Field("shockRefillSpeedConscious", "清醒时恢复", KIND_FLOAT,
                  "清醒状态下每秒恢复的休克值", "/秒", 0, 100, 0.5, 1, default=5.0),
            Field("shockRefillSpeedUnconscious", "昏迷时恢复", KIND_FLOAT,
                  "昏迷状态下每秒恢复的休克值", "/秒", 0, 100, 0.5, 1, default=1.0),
            Field("allowRefillSpeedModifier", "允许速度修正", KIND_BOOL,
                  "是否允许其它系统（药物等）修正恢复速度", default=True),
        ),
    ),
    Group(
        "移动手感", ("PlayerData", "MovementData"),
        "转身、起步的时间与速度，数值越大越「迟钝」。",
        (
            Field("timeToStrafeJog", "慢跑横移时间", KIND_FLOAT,
                  "从静止到横向慢跑的时间", "秒", 0, 5, 0.05, 2, default=0.1),
            Field("rotationSpeedJog", "慢跑转身速度", KIND_FLOAT,
                  "慢跑时转视角的跟随速度", "", 0, 10, 0.01, 2, default=0.15),
            Field("timeToSprint", "转入冲刺时间", KIND_FLOAT,
                  "从慢跑切到冲刺需要的过渡时间", "秒", 0, 5, 0.05, 2, default=0.45),
            Field("timeToStrafeSprint", "冲刺横移时间", KIND_FLOAT,
                  "冲刺状态下横向移动的过渡时间", "秒", 0, 5, 0.05, 2, default=0.3),
            Field("rotationSpeedSprint", "冲刺转身速度", KIND_FLOAT,
                  "冲刺时转视角的跟随速度", "", 0, 10, 0.01, 2, default=0.15),
            Field("allowStaminaAffectInertia", "体力影响惯性", KIND_BOOL,
                  "体力越低惯性越大（跑起来更难立刻停下）", default=True),
        ),
    ),
    Group(
        "溺水消耗", ("PlayerData", "DrowningData"),
        "水下每秒消耗的数值，调大 = 死得更快。",
        (
            Field("staminaDepletionSpeed", "体力消耗", KIND_FLOAT,
                  "水下每秒减少的体力", "/秒", 0, 100, 0.5, 1, default=10.0),
            Field("healthDepletionSpeed", "生命消耗", KIND_FLOAT,
                  "水下每秒减少的血量", "/秒", 0, 100, 0.5, 1, default=10.0),
            Field("shockDepletionSpeed", "休克消耗", KIND_FLOAT,
                  "水下每秒增加的休克值", "/秒", 0, 100, 0.5, 1, default=10.0),
        ),
    ),
    Group(
        "武器遮挡", ("PlayerData", "WeaponObstructionData"),
        "枪口贴墙时枪身的处理方式（官方枚举 EWeaponObstructionMode）。",
        (
            Field("staticMode", "静止时模式", KIND_INT,
                  "站着不动时的遮挡表现", "", 0, 2, 1, 0, enum=ENUM_OBSTRUCTION, default=1),
            Field("dynamicMode", "移动时模式", KIND_INT,
                  "移动时的遮挡表现", "", 0, 2, 1, 0, enum=ENUM_OBSTRUCTION, default=1),
        ),
    ),
    Group(
        "世界环境", ("WorldsData",),
        "光照、气温与潮湿，改之前先备份；数组必须整段写对。",
        (
            Field("lightingConfig", "光照配置", KIND_INT,
                  "夜间亮度档位，0 = 默认；不同地图会用到不同档位", "", 0, 10, 1, 0, default=0),
            Field("bunkerBroadcastEnabled", "地堡广播", KIND_BOOL,
                  "是否启用地下掩体的广播提示（新版本字段）", default=False),
            Field("objectSpawnersArr", "自定义物体生成器", KIND_STRS,
                  "额外挂载的 object spawner 配置路径列表", default=()),
            Field("environmentMinTemps", "每月最低气温", KIND_FLOATS,
                  "12 个数，1 月到 12 月的最低气温（摄氏度）", "°C", -60, 60, 0.5, 1,
                  default=()),
            Field("environmentMaxTemps", "每月最高气温", KIND_FLOATS,
                  "12 个数，1 月到 12 月的最高气温（摄氏度）", "°C", -60, 60, 0.5, 1,
                  default=()),
            Field("wetnessWeightModifiers", "潮湿重量倍率", KIND_FLOATS,
                  "必须正好 5 个数（干 / 微湿 / 湿 / 浸透 / 全湿），少一个官方校验会报错",
                  "", 0, 10, 0.01, 2, default=()),
            Field("playerRestrictedAreaFiles", "玩家禁区文件", KIND_STRS,
                  "限制玩家进入的区域配置文件列表", default=()),
        ),
    ),
    Group(
        "建造 · 全息投影", ("BaseBuildingData", "HologramData"),
        "「关闭 XX 检查」= 不再阻止这种放置，等于放开建造限制。",
        (
            Field("disableIsCollidingBBoxCheck", "关闭包围盒碰撞", KIND_BOOL,
                  "不检查模型包围盒是否重叠", default=False),
            Field("disableIsCollidingPlayerCheck", "关闭玩家碰撞", KIND_BOOL,
                  "不检查玩家站的位置是否被占", default=False),
            Field("disableIsClippingRoofCheck", "关闭穿顶检查", KIND_BOOL,
                  "不检查是否穿进屋顶", default=False),
            Field("disableIsBaseViableCheck", "关闭地基检查", KIND_BOOL,
                  "不检查地基是否可用", default=False),
            Field("disableIsCollidingGPlotCheck", "关闭地块碰撞", KIND_BOOL,
                  "不检查与地块（菜园等）的碰撞", default=False),
            Field("disableIsCollidingAngleCheck", "关闭角度碰撞", KIND_BOOL,
                  "不检查与已有建筑的角度冲突", default=False),
            Field("disableIsPlacementPermittedCheck", "关闭放置许可", KIND_BOOL,
                  "不检查该位置是否允许建造", default=False),
            Field("disableHeightPlacementCheck", "关闭高度检查", KIND_BOOL,
                  "不检查放置高度限制", default=False),
            Field("disableIsUnderwaterCheck", "关闭水下检查", KIND_BOOL,
                  "允许在水下建造", default=False),
            Field("disableIsInTerrainCheck", "关闭地形内检查", KIND_BOOL,
                  "不检查是否陷进地形", default=False),
            Field("disableColdAreaPlacementCheck", "关闭寒冷区检查", KIND_BOOL,
                  "不检查寒冷区域限制（旧文件里可能叫 disableColdAreaBuildingCheck）",
                  aliases=("disableColdAreaBuildingCheck",), default=False),
            Field("disallowedTypesInUnderground", "禁止地下的类型", KIND_STRS,
                  "这些建造套件不允许放在地下（默认围栏 / 旗帜 / 瞭望塔）", default=()),
        ),
    ),
    Group(
        "建造 · 施工", ("BaseBuildingData", "ConstructionData"),
        "建造过程中的检查与材料返还。",
        (
            Field("disablePerformRoofCheck", "关闭屋顶检查", KIND_BOOL,
                  "建造时跳过屋顶相关检查", default=False),
            Field("disableIsCollidingCheck", "关闭碰撞检查", KIND_BOOL,
                  "建造时跳过碰撞检查", default=False),
            Field("disableDistanceCheck", "关闭距离检查", KIND_BOOL,
                  "建造时跳过距离检查", default=False),
            Field("disableItemFalling", "关闭物品掉落", KIND_BOOL,
                  "建造失败时物品不掉落", default=False),
            Field("disableDropAttachmentsOnFall", "掉落时不丢配件", KIND_BOOL,
                  "建造失败掉落时不拆掉配件", default=False),
            Field("disableRefundMaterialsOnFall", "掉落时不退材料", KIND_BOOL,
                  "建造失败掉落时不退还材料", default=False),
        ),
    ),
    Group(
        "界面", ("UIData",),
        "客户端界面相关（服务端下发改动）。",
        (
            Field("use3DMap", "使用 3D 地图", KIND_BOOL,
                  "开启后地图界面用手持的 3D 物品表现", default=False),
        ),
    ),
    Group(
        "受击方向指示", ("UIData", "HitIndicationData"),
        "被打时屏幕上的方向提示；枚举值来自官方 constants.c。",
        (
            Field("hitDirectionOverrideEnabled", "启用方向提示", KIND_BOOL,
                  "是否覆盖默认的受击方向显示", default=False),
            Field("hitDirectionBehaviour", "方向行为", KIND_INT,
                  "关闭 / 固定方向 / 动态方向", "", 0, 2, 1, 0,
                  enum=ENUM_HIT_DIRECTION, default=1),
            Field("hitDirectionStyle", "指示样式", KIND_INT,
                  "飞溅 / 尖刺 / 箭头", "", 0, 2, 1, 0, enum=ENUM_HIT_STYLE, default=0),
            Field("hitDirectionIndicatorColorStr", "指示颜色", KIND_STR,
                  "ARGB 十六进制字符串，例如 0xffbb0a1e", default=""),
            Field("hitDirectionMaxDuration", "最长显示时间", KIND_FLOAT,
                  "指示条最多停留多久", "秒", 0, 30, 0.1, 1, default=2.0),
            Field("hitDirectionBreakPointRelative", "断点相对位置", KIND_FLOAT,
                  "指示条从哪一段开始衰减（0-1）", "", 0, 1, 0.01, 2, default=0.2),
            Field("hitDirectionScatter", "散布角", KIND_FLOAT,
                  "方向指示的随机散布角度", "°", 0, 180, 1, 1, default=10.0),
            Field("hitIndicationPostProcessEnabled", "启用后处理", KIND_BOOL,
                  "受击时叠加后处理特效", default=False),
        ),
    ),
    Group(
        "地图标记", ("MapData",),
        "地图上的玩家位置与导航信息显示。",
        (
            Field("ignoreMapOwnership", "忽略地图归属", KIND_BOOL,
                  "不检查玩家是否拥有该地图物品", default=False),
            Field("ignoreNavItemsOwnership", "忽略导航物归属", KIND_BOOL,
                  "不检查导航物（指南针等）归属", default=False),
            Field("displayPlayerPosition", "显示玩家位置", KIND_BOOL,
                  "地图上直接显示自己所在位置", default=False),
            Field("displayNavInfo", "显示导航信息", KIND_BOOL,
                  "显示坐标、方位等导航信息", default=True),
        ),
    ),
    Group(
        "载具", ("VehicleData",),
        "车轮拆装与船体腐坏。",
        (
            Field("boatDecayMultiplier", "船只腐坏倍率", KIND_FLOAT,
                  "船只劣化速度倍率，0 = 不腐坏", "", 0, 100, 0.1, 1, default=1.0),
            Field("canDetachAttachedCarWheels", "可拆汽车车轮", KIND_BOOL,
                  "允许从汽车上拆下已装的车轮", default=True),
            Field("canDamageAttachedCarWheels", "可损坏汽车车轮", KIND_BOOL,
                  "已装的车轮会被打坏", default=True),
            Field("canDetachAttachedBikeWheels", "可拆摩托车轮", KIND_BOOL,
                  "允许从摩托车上拆下车轮", default=True),
            Field("canDamageAttachedBikeWheels", "可损坏摩托车轮", KIND_BOOL,
                  "已装的摩托车轮会被打坏", default=True),
        ),
    ),
    Group(
        "外部锁", ("ExternalLockData",),
        "1.28 之后加入：门锁保护与重置时间（文件里没有这一段时不用管）。",
        (
            Field("protectionCountStageOne", "一阶段保护次数", KIND_INT,
                  "第一阶段允许的错误尝试次数", "次", 0, 100, 1, 0, default=3),
            Field("protectionCountStageTwo", "二阶段保护次数", KIND_INT,
                  "第二阶段允许的错误尝试次数", "次", 0, 100, 1, 0, default=1),
            Field("protectionTime", "保护时间", KIND_FLOAT,
                  "触发保护后锁定的时长", "秒", 0, 86400, 1, 1, default=30.0),
            Field("protectionResetTime", "保护重置时间", KIND_FLOAT,
                  "多久没有错误尝试就清空计数", "秒", 0, 86400, 60, 1, default=3600.0),
        ),
    ),
    Group(
        "沙尘暴", ("SandstormData",),
        "1.28 之后加入：沙尘暴出现频率。",
        (
            Field("sandstormFrequency", "沙尘暴频率", KIND_FLOAT,
                  "0 = 从不出现，1 = 正常频率，2 = 两倍频率", "", 0, 10, 0.1, 1,
                  default=1.0),
        ),
    ),
)

# 路径 → Field，便于按 key 反查（自检与「自定义初始装备」登记时用）
FIELDS: dict[str, tuple[Group, Field]] = {
    ".".join((*g.path, f.key)): (g, f) for g in GROUPS for f in g.fields
}

GAMEPLAY_KEY = "PlayerData.spawnGearPresetFiles"


# ------------------------------------------------------------------ 读写
def get_value(data: dict, path: tuple[str, ...]) -> tuple[bool, object]:
    """按路径取值；返回 (是否存在, 值)。"""
    cur: object = data
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return False, None
        cur = cur[key]
    return True, cur


def find_field(data: dict, group: Group, fld: Field) -> tuple[str | None, object]:
    """找到字段在文件里实际用的键名与值（兼容改过名的键）。"""
    for key in (fld.key, *fld.aliases):
        found, value = get_value(data, (*group.path, key))
        if found:
            return key, value
    return None, None


def set_value(data: dict, path: tuple[str, ...], value: object) -> None:
    """按路径写入，缺的中间层自动补成空字典。"""
    cur = data
    for key in path[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[path[-1]] = value


def coerce(fld: Field, raw: object) -> object:
    """把文件里的值规整成 UI 能用的类型（容忍 0/1 当布尔、整数当小数）。"""
    if fld.kind == KIND_BOOL:
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        if isinstance(raw, str):
            return raw.strip().lower() in ("1", "true", "yes", "on")
        return bool(fld.default)
    if fld.kind in (KIND_INT, KIND_FLOAT):
        try:
            num = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return fld.default
        return int(round(num)) if fld.kind == KIND_INT else num
    if fld.kind == KIND_STR:
        return "" if raw is None else str(raw)
    if fld.is_list:
        if not isinstance(raw, (list, tuple)):
            return []
        if fld.kind == KIND_INTS:
            return [int(float(x)) for x in raw if _is_number(x)]
        if fld.kind == KIND_FLOATS:
            return [float(x) for x in raw if _is_number(x)]
        return [str(x) for x in raw]
    return raw


def _is_number(x: object) -> bool:
    if isinstance(x, bool):
        return False
    if isinstance(x, (int, float)):
        return True

    try:
        float(str(x))
    except (TypeError, ValueError):
        return False
    return True


def flatten(data: dict) -> dict[str, object]:
    """把整份 JSON 拍平成 {点路径: 值}，缺的字段给 None（UI 显示默认值）。"""
    out: dict[str, object] = {}
    for grp in GROUPS:
        for fld in grp.fields:
            _key, raw = find_field(data, grp, fld)
            out[f"{grp.dotted}.{fld.key}"] = None if raw is None else coerce(fld, raw)
    return out


def is_present(data: dict, group: Group, fld: Field) -> bool:
    return find_field(data, group, fld)[0] is not None


def apply_values(data: dict, changed: dict[str, object]) -> int:
    """把 {点路径: 值} 写进 data，只动命中的路径；返回写入条数。

    ``changed`` 的键必须是 ``GROUPS`` 里登记过的完整路径，表外的键忽略 ——
    这条规则保证可视化模式永远不会碰到它不认识的内容。
    """
    count = 0
    for dotted, value in changed.items():
        entry = FIELDS.get(dotted)
        if entry is None:
            continue
        grp, fld = entry
        key, _old = find_field(data, grp, fld)
        set_value(data, (*grp.path, key or fld.key), value)
        count += 1
    return count


def parse(text: str) -> tuple[dict | None, str]:
    """解析 JSON 文本；返回 (数据, 错误说明)。"""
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


def dumps(data: dict) -> str:
    """按 cfggameplay.json 的常用风格输出（Tab 缩进、保留中文）。"""
    return json.dumps(data, ensure_ascii=False, indent="\t") + "\n"


def hint_text(group: Group, fld: Field, value: object) -> str:
    """字段下方那行「对应代码」：点路径 + 当前值，按 JSON 写法给。"""
    if value is None:
        shown = "（未写入，服务器用默认值）"
    elif isinstance(value, bool):
        shown = "true" if value else "false"
    elif isinstance(value, (int, float)):
        shown = f"{value}"
        if isinstance(value, float) and float(value).is_integer():
            shown = f"{value:.1f}"
    elif isinstance(value, (list, tuple)):
        shown = "[" + ", ".join(
            ("true" if v else "false") if isinstance(v, bool) else f'"{v}"'
            if isinstance(v, str) else str(v) for v in value) + "]"
    else:
        shown = json.dumps(value, ensure_ascii=False)
    return f'"{group.dotted}.{fld.key}": {shown}'


def tooltip(group: Group, fld: Field) -> str:
    """悬停看到的完整说明（中文 + JSON 位置 + 类型 + 默认值）。"""
    kind_cn = {
        KIND_BOOL: "开关（true / false）",
        KIND_INT: "整数",
        KIND_FLOAT: "小数",
        KIND_STR: "文本",
        KIND_INTS: "整数列表",
        KIND_FLOATS: "小数列表",
        KIND_STRS: "文本列表（逗号分隔）",
    }.get(fld.kind, fld.kind)
    lines = [f"{fld.label}  ·  {group.title}"]
    if fld.desc:
        lines.append(fld.desc)
    lines.append("")
    lines.append(f"JSON：{group.dotted}.{fld.key}")
    lines.append(f"类型：{kind_cn}")
    if fld.kind in (KIND_INT, KIND_FLOAT):
        lines.append(f"范围：{fld.lo:g} - {fld.hi:g}" + (f" {fld.unit}" if fld.unit else ""))
    if fld.default is not None:
        lines.append(f"官方默认：{json.dumps(fld.default, ensure_ascii=False)}")
    if fld.aliases:
        lines.append("也识别旧键名：" + "、".join(fld.aliases))
    return "\n".join(lines)
