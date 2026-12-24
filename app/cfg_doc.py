"""serverDZ.cfg 结构化读写：文本 ⇄ 字段值。

只把**平铺的 `key = value; // 注释` 行**当字段（`class Missions { template = ...; }`
里的 template 也算），其余内容（空行、单独成行的注释、class 花括号）原样保留。

写回时只替换值片段，注释按原列尽量对齐，缩进、注释文字、行序、换行符都不变，
所以文件始终是"人读的 cfg"，可视化只是另一种编辑入口。

不认识的键不会被丢掉：它们照常出现在「其它」分组里，用文本框直接改原值。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


def _disp_width(text: str) -> int:
    """终端/等宽字体下的显示宽度：东亚宽字符按 2 列算。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)

_LINE_RE = re.compile(
    r"^(?P<indent>[ \t]*)"
    r"(?P<key>[A-Za-z_]\w*)[ \t]*=[ \t]*"
    r"(?P<raw>[^;]*?)[ \t]*;"
    r"(?P<gap>[ \t]*)"
    r"(?P<comment>//.*?)?"
    r"[ \t]*$"
)


# ---------------------------------------------------------------- 字段规格
@dataclass(frozen=True)
class FieldSpec:
    """一个配置项在界面上的呈现方式。"""

    key: str
    label: str
    group: str
    kind: str = "text"          # bool | int | float | text | choice
    unit: str = ""              # 控件右侧的小字，如「秒」「米」「0-30」
    hint: str = ""              # 悬浮说明（与文件里的注释分开写）
    options: tuple[tuple[str, str], ...] = ()   # choice: (写入值, 显示文本)
    minimum: float = 0
    maximum: float = 999999


G_BASE = "基础"
G_CONN = "连接与校验"
G_AUDIO = "语音与视角"
G_TIME = "游戏时间"
G_PLAYER = "玩家与重生"
G_SAVE = "存档与实例"
G_LOG = "日志"
G_NET = "网络与性能"
G_RULE = "规则与调试"
G_MISSION = "任务与地图"
G_OTHER = "其它（未收录）"

GROUP_ORDER = [G_BASE, G_CONN, G_AUDIO, G_TIME, G_PLAYER, G_SAVE, G_LOG, G_NET, G_RULE, G_MISSION, G_OTHER]


def _b(key: str, label: str, group: str, hint: str = "") -> FieldSpec:
    return FieldSpec(key, label, group, "bool", "", hint)


def _i(key: str, label: str, group: str, lo: int, hi: int, unit: str = "", hint: str = "") -> FieldSpec:
    return FieldSpec(key, label, group, "int", unit, hint, (), lo, hi)


def _f(key: str, label: str, group: str, lo: float, hi: float, unit: str = "", hint: str = "") -> FieldSpec:
    return FieldSpec(key, label, group, "float", unit, hint, (), lo, hi)


def _t(key: str, label: str, group: str, unit: str = "", hint: str = "") -> FieldSpec:
    return FieldSpec(key, label, group, "text", unit, hint)


def _c(key: str, label: str, group: str, options: tuple[tuple[str, str], ...], hint: str = "") -> FieldSpec:
    return FieldSpec(key, label, group, "choice", "", hint, options)


FIELDS: list[FieldSpec] = [
    # -- 基础 ---------------------------------------------------------
    _t("hostname", "服务器名称", G_BASE, "", "显示在服务器浏览器里的名字，支持中文"),
    _t("password", "连接密码", G_BASE, "", "留空表示任何人可直接进入"),
    _t("passwordAdmin", "管理员密码", G_BASE, "", "游戏内 #login 用的密码，留空则关闭管理员登录"),
    _i("maxPlayers", "最大玩家数", G_BASE, 1, 200, "人"),
    _b("enableWhitelist", "白名单", G_BASE, "开启后只允许白名单内的玩家进入"),
    _b("enableCfgGameplayFile", "使用 cfgGameplay.json", G_BASE, "由 json 文件覆盖部分玩法参数"),
    _b("BattlEye", "BattlEye 反作弊", G_BASE, "一般保持开启，关闭会降低防护"),

    # -- 连接与校验 ---------------------------------------------------
    _c(
        "verifySignatures",
        "签名校验",
        G_CONN,
        (("0", "0 · 关闭"), ("2", "2 · 开启（官方值）")),
        "校验客户端 .pbo 与 .bisign 是否匹配，官方只支持 2",
    ),
    _b("forceSameBuild", "强制版本一致", G_CONN, "只允许与服务器 .exe 版本相同的客户端连接"),
    _b("allowFilePatching", "允许 filePatching", G_CONN, "允许带 -filePatching 启动参数的客户端进入"),
    _c(
        "guaranteedUpdates",
        "通信协议版本",
        G_CONN,
        (("1", "1 · 默认"), ("2", "2 · 实验")),
        "官方只使用 1",
    ),

    # -- 语音与视角 ---------------------------------------------------
    _b("disableVoN", "禁用语音", G_AUDIO, "关闭后玩家之间不能语音"),
    _i("vonCodecQuality", "语音质量", G_AUDIO, 0, 30, "0-30", "越高越清晰，也越占带宽"),
    _b("disable3rdPerson", "禁用第三人称", G_AUDIO, "开启后强制第一人称"),
    _b("disableCrosshair", "禁用准星", G_AUDIO, ""),
    _b("disablePersonalLight", "禁用个人光源", G_AUDIO, "夜里没有角色自带微光，更硬核"),
    _c(
        "lightingConfig",
        "夜间亮度",
        G_AUDIO,
        (("0", "0 · 较亮的夜晚"), ("1", "1 · 较暗的夜晚")),
        "",
    ),

    # -- 游戏时间 -----------------------------------------------------
    _t("serverTime", "初始时间", G_TIME, "", '填 "YYYY/MM/DD/HH/MM"，或 "SystemTime" 跟随本机时间'),
    _i("serverTimeAcceleration", "时间加速", G_TIME, 0, 24, "×", "游戏内时间流速倍数，24 即一天 1 小时"),
    _f("serverNightTimeAcceleration", "夜间加速", G_TIME, 0.1, 64, "×", "仅夜间生效，再乘以时间加速"),
    _b("serverTimePersistent", "时间持久化", G_TIME, "重启后接着上次的游戏内时间继续"),

    # -- 玩家与重生 ---------------------------------------------------
    _i("loginQueueConcurrentPlayers", "并发登录数", G_PLAYER, 1, 200, "人", "同时处理的登录请求，过高会掉性能"),
    _i("loginQueueMaxPlayers", "登录队列上限", G_PLAYER, 1, 500, "人", "排队等待进入的最大人数"),
    _i("simulatedPlayersBatch", "每帧模拟玩家数", G_PLAYER, 1, 200, "人", "调低可减轻服务器压力"),
    _i("respawnTime", "重生等待", G_PLAYER, 0, 300, "秒", "死亡后多久可以重新出生"),
    _i("maxPing", "最大延迟", G_PLAYER, 50, 1000, "ms", "超过即踢出"),
    _b("disableRespawnDialog", "禁用重生对话框", G_PLAYER, "开启后新角色随机出生"),

    # -- 存档与实例 ---------------------------------------------------
    _i("instanceId", "实例 ID", G_SAVE, 1, 999, "", "决定使用哪个存档文件夹，不同实例互不干扰"),
    _i("lootHistory", "持久化历史份数", G_SAVE, 0, 100, "份", "保存时循环保留多少份历史"),
    _b("storeHouseStateDisabled", "禁用房屋持久化", G_SAVE, "出现房屋/门持久化问题时可用"),
    _b("storageAutoFix", "存档自动修复", G_SAVE, "用空文件替换损坏的持久化文件"),
    _i("ActionRateLimit", "动作频率限制", G_SAVE, 0, 60, "次/秒", "防刷动作，0 表示不限"),

    # -- 日志 ---------------------------------------------------------
    _c(
        "timeStampFormat",
        "时间戳格式",
        G_LOG,
        (("Short", "Short · 简短"), ("Full", "Full · 完整")),
        ".rpt 文件里的时间格式",
    ),
    _t("logFile", "控制台日志文件", G_LOG, "", "相对服务器目录的路径，如 ServerLogs\\server_console.log"),
    _i("logAverageFps", "记录平均 FPS", G_LOG, 0, 600, "秒", "0 关闭；需要 -doLogs 启动参数"),
    _i("logMemory", "记录内存", G_LOG, 0, 600, "秒", "0 关闭；需要 -doLogs"),
    _i("logPlayers", "记录在线人数", G_LOG, 0, 600, "秒", "0 关闭；需要 -doLogs"),
    _b("adminLogPlayerHitsOnly", "只记录玩家命中", G_LOG, "关闭则动物/感染者的命中也会记录"),
    _b("adminLogPlacement", "记录放置操作", G_LOG, "陷阱、帐篷等"),
    _b("adminLogBuildActions", "记录建造操作", G_LOG, "建造、拆除、破坏"),
    _b("adminLogPlayerList", "定期记录玩家列表", G_LOG, "每 5 分钟一次，带位置"),

    # -- 网络与性能 ---------------------------------------------------
    _i("networkRangeClose", "近距离气泡", G_NET, 0, 500, "米", "背包等随身物品的生成半径"),
    _i("networkRangeNear", "近距气泡", G_NET, 0, 1000, "米", "近距离库存物品"),
    _i("networkRangeFar", "远距气泡", G_NET, 0, 5000, "米", "远距离对象（不含库存物品）"),
    _i("networkRangeDistantEffect", "特效气泡", G_NET, 0, 10000, "米", "音效等远景效果"),
    _i("defaultVisibility", "地形渲染距离", G_NET, 0, 10000, "米", "地面上限，客户端更小时以客户端为准"),
    _i("defaultObjectViewDistance", "物件渲染距离", G_NET, 0, 10000, "米", "同上，作用于物件"),
    _b("multithreadedReplication", "多线程复制", G_NET, "线程数取 dayzSettings.xml 的 jobsystem 设置"),
    _f("speedhackDetection", "加速检测灵敏度", G_NET, 1, 10, "1-10", "1 最严格，10 最宽松，可带小数"),

    # -- 规则与调试 ---------------------------------------------------
    _b("disableBaseDamage", "禁用基地破坏", G_RULE, "围栏、瞭望塔不再被破坏"),
    _b("disableContainerDamage", "禁用容器破坏", G_RULE, "帐篷、桶、木箱、海箱"),
    _b("enableDebugMonitor", "调试监视器", G_RULE, "屏幕角落显示角色信息"),

    # -- 任务与地图 ---------------------------------------------------
    _t("template", "地图任务", G_MISSION, "", "形如 dayzOffline.chernarusplus / empty.deerisle"),
]

SPECS: dict[str, FieldSpec] = {s.key: s for s in FIELDS}


# ---------------------------------------------------------------- 文档
@dataclass
class Entry:
    """文件里的一个 `key = value;` 行。"""

    key: str
    raw: str            # 原始值文本（可能带引号）
    line: int           # 行索引（0 基）
    indent: str
    comment: str        # 含 "//" 的原文，无则空
    comment_col: int    # 注释起始列，无注释为 -1
    comment_disp: int   # 注释起始**显示**列（中文按 2 列），无注释为 -1


class CfgDocument:
    """可增量改写的 serverDZ.cfg。"""

    def __init__(self, text: str = "") -> None:
        self._nl = "\r\n" if "\r\n" in text else "\n"
        self._lines: list[str] = text.split(self._nl) if text else []
        self.entries: dict[str, Entry] = {}
        self._values: dict[str, str] = {}
        for idx, line in enumerate(self._lines):
            m = _LINE_RE.match(line)
            if not m:
                continue
            key = m.group("key")
            if key in self.entries:      # 同名键只认第一次出现
                continue
            comment = m.group("comment") or ""
            col = m.start("comment") if comment else -1
            self.entries[key] = Entry(
                key=key,
                raw=m.group("raw"),
                line=idx,
                indent=m.group("indent"),
                comment=comment,
                comment_col=col,
                comment_disp=_disp_width(line[:col]) if col >= 0 else -1,
            )
            self._values[key] = m.group("raw")

    # -- 读 -----------------------------------------------------------
    def keys(self) -> list[str]:
        return list(self.entries.keys())

    def raw(self, key: str) -> str:
        return self._values.get(key, "")

    def comment(self, key: str) -> str:
        e = self.entries.get(key)
        return e.comment if e else ""

    def value(self, key: str):  # noqa: ANN201
        """按字面推断类型：带引号→str，true/false→bool，数字→int/float。"""
        raw = self._values.get(key)
        if raw is None:
            return None
        if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
            return raw[1:-1]
        low = raw.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        try:
            return int(raw)
        except ValueError:
            pass
        try:
            return float(raw)
        except ValueError:
            return raw

    def is_quoted(self, key: str) -> bool:
        raw = self._values.get(key, "")
        return len(raw) >= 2 and raw.startswith('"') and raw.endswith('"')

    # -- 写 -----------------------------------------------------------
    def set_value(self, key: str, value) -> bool:  # noqa: ANN001
        """改一个字段的值，返回是否真的变了。"""
        e = self.entries.get(key)
        if e is None:
            return False
        raw = self._format(e, value)
        if raw == self._values[key]:
            return False
        self._values[key] = raw
        self._lines[e.line] = self._build_line(e, raw)
        return True

    def text(self) -> str:
        return self._nl.join(self._lines)

    # -- 内部 ---------------------------------------------------------
    def _format(self, e: Entry, value) -> str:  # noqa: ANN001
        if e.raw.startswith('"') and e.raw.endswith('"'):
            return f'"{value}"'
        if isinstance(value, bool):
            if e.raw.lower() in ("true", "false"):
                return "true" if value else "false"
            return "1" if value else "0"
        if isinstance(value, float):
            return f"{value:g}"
        return str(value)

    def _build_line(self, e: Entry, raw: str) -> str:
        body = f"{e.indent}{e.key} = {raw};"
        if not e.comment:
            return body
        gap = e.comment_disp - _disp_width(body)
        return body + " " * (gap if gap > 0 else 1) + e.comment


def load(path) -> CfgDocument:  # noqa: ANN001
    """读文件（UTF-8 → GBK → cp1252 回退），返回解析结果。"""
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "cp1252"):
        try:
            return CfgDocument(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return CfgDocument(data.decode("latin-1"))
