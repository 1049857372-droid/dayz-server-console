"""经济核心（CE）配置扫描：只看「当前已挂载的模组」，按内容识别可引入的配置。

设计要点
--------
* **扫描范围**：只扫工作区里已经链接/挂载的模组（``mods_dir`` / ``server_mods_dir``
  下的 ``@xxx``），**不扫模组源目录**（``!Workshop`` 等）。
* **按内容判断，不看文件名**：读取文件内容嗅探根标签（``types`` /
  ``spawnabletypes`` / ``events`` / ``randompresets``）；文件名只作辅助提示。
* **TXT 片段**：不少模组把 ``<type name="…">…</type>`` 直接存成 ``.txt``，没有外层
  根标签 → 自动补 ``<types>…</types>``（或 spawnabletypes / events）再解析。
* **变体互斥**：同一模组同一类型的多份文件（休闲 / 硬核 / 新旧版 / Required /
  Optional）归为一个变体组，组内只能选一份，默认按「休闲 > 必需 > 可选 > 硬核」、
  非 Extras 目录、版本号高者优先。
* **风险提示**：重复 md5、疑似整包原版、跨文件类名冲突、events 缺刷新坐标。
* 本模块**只读**，不写任何文件；不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from . import ce_doc

# 扫描时跳过的目录（引擎/工具目录，不含经济配置）
SKIP_DIRS = {
    "addons", "keys", "scripts", "sounds", "music", ".git", "__pycache__",
    "_ce_removed", "storage", "dta", "logs", "profiles", "mpmissions",
}
CAND_SUFFIX = {".xml", ".txt", ".cfg", ".ini"}
MAX_SIZE = 16 * 1024 * 1024
ROOT_KINDS = {
    "types": "types",
    "spawnabletypes": "spawnabletypes",
    "events": "events",
    "randompresets": "randompresets",
}
NONSTANDARD_DIRS = {
    "extras", "extra", "extra files", "info", "infos", "doc", "docs",
    "documentation", "readme", "server-files", "serverfiles", "server files",
    "optional", "optionals", "examples", "example", "sample", "samples",
}
_HEAD_RE = re.compile(
    r"<\s*(types|spawnabletypes|events|randompresets|type\s+name|event\s+name|preset\s+name)\b",
    re.I,
)
_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
_COMMENT_RE = re.compile(r"^\s*<!--.*?-->", re.S)
_NAME_ATTR_RE = re.compile(r'name\s*=\s*["\']([^"\']+)["\']', re.I)


# ---------------------------------------------------------------- 解码
def decode_text(raw: bytes) -> tuple[str, str]:
    """按 BOM / XML 声明 / 常见编码解码；返回 (文本, 编码)。"""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    head = raw[:400].decode("latin-1", errors="ignore")
    m = re.search(r'encoding\s*=\s*["\']([\w.-]+)["\']', head, re.I)
    order = [m.group(1)] if m else []
    order += ["utf-8", "gb18030", "cp1252"]
    for enc in order:
        try:
            return raw.decode(enc), enc.lower()
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1", errors="replace"), "latin-1"


def _strip_leading(text: str) -> str:
    """去掉开头的 BOM / XML 声明 / 注释 / 空行，便于判断是否以标签开头。"""
    s = text.lstrip("\ufeff \t\r\n")
    for _ in range(20):
        before = s
        s = _DECL_RE.sub("", s, count=1).lstrip()
        s = _COMMENT_RE.sub("", s, count=1).lstrip()
        if s.startswith("//") or s.startswith("#"):
            nl = s.find("\n")
            s = (s[nl + 1:] if nl >= 0 else "").lstrip()
        if s == before:
            break
    return s


def _classify(text: str, filename: str = "") -> tuple[str, str, bool]:
    """按内容判定类型。返回 (kind, normalized_xml, wrapped)。

    kind 为空串 = 不是经济配置（说明文档 / 类名清单 / 事件坐标文件等）。
    """
    s = _strip_leading(text)
    if not s.startswith("<"):
        return "", "", False
    m = re.match(r"<\s*([A-Za-z_][\w.-]*)", s)
    if not m:
        return "", "", False
    tag = m.group(1).lower()
    if tag in ROOT_KINDS:
        return ROOT_KINDS[tag], text, False
    # 片段：没有根标签，直接是若干 <type>/<event>/<preset> 条目
    if tag == "type":
        low = s[:20000].lower()
        kind = "spawnabletypes" if ("<cargo" in low or "<attachments" in low or "<damage" in low) else "types"
        return kind, _wrap(kind, s), True
    if tag == "event":
        # cfgeventspawns 片段（带 <pos x=…/> 或文件名带 spawn）不是 events 配置，跳过
        if re.search(r"<pos[\s/>]", s[:20000], re.I) or "spawn" in filename.lower():
            return "", "", False
        return "events", _wrap("events", s), True
    if tag == "preset":
        return "randompresets", _wrap("randompresets", s), True
    return "", "", False


def _wrap(kind: str, body: str) -> str:
    root = "types" if kind == "types" else kind
    return f'<?xml version="1.0" encoding="utf-8"?>\n<{root}>\n{body}\n</{root}>\n'


def _item_names(kind: str, root: ET.Element) -> set[str]:
    if kind == "randompresets":
        # randompresets 的子项是 <cargo name="..."> 或 <preset name="...">
        tags = {"cargo", "preset"}
    elif kind == "events":
        tags = {"event"}
    else:
        tags = {"type"}
    out: set[str] = set()
    for el in root:
        if isinstance(el.tag, str) and el.tag.lower() in tags:
            nm = (el.get("name") or "").strip()
            if nm:
                out.add(nm)
    return out


# ---------------------------------------------------------------- 命名/分级辅助
def _safe_ascii(text: str, limit: int = 28) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    if len(s) > limit:
        s = s[:limit].rstrip("_")
    return s


def _target_name(mod: str, rel: str, kind: str, taken: set[str]) -> str:
    ms = _safe_ascii(mod.lstrip("@"), 24) or "mod"
    stem = Path(rel).stem
    ss = _safe_ascii(stem, 32)
    if not ss or not re.search(r"[A-Za-z]", ss):
        ss = hashlib.md5(f"{mod}/{rel}".encode("utf-8")).hexdigest()[:6]
    base = f"{ms}__{ss}"
    name = f"{base}.xml"
    n = 1
    while name.lower() in taken:
        n += 1
        name = f"{base}_{n}.xml"
    taken.add(name.lower())
    return name


def _tier_of(rel: str) -> tuple[str, tuple[int, ...]]:
    """按目录名/文件名识别档位与版本号。"""
    low = rel.lower().replace("\\", "/")
    tier = ""
    if re.search(r"hard[-_ ]?core|extreme|硬核", low):
        tier = "硬核"
    elif re.search(r"casual|regular|normal|easy|light|休闲", low):
        tier = "休闲"
    stem = low.rsplit("/", 1)[-1]
    if re.search(r"example|sample|overview|preview|demo", stem):
        tier = "示例"
    elif "compat" in stem:
        tier = "兼容"
    elif re.search(r"optional", low):
        tier = "可选"
    elif re.search(r"required", low):
        tier = "必需"
    vers = [tuple(int(x) for x in v.split(".")) for v in re.findall(r"(?:^|[/_\-. ])v?(\d+(?:\.\d+){1,3})(?=[/_\-. ]|$)", low)]
    ver = max(vers) if vers else ()
    if tier not in ("示例",):
        if re.search(r"[/_\-. ](old|legacy|deprecated|backup|bak|旧)[/_\-. ]", low):
            tier = tier or "旧版"
        elif re.search(r"[/_\-. ](new|latest|最新)[/_\-. ]", low):
            tier = tier or "新版"
    return tier, ver


def _is_nonstandard(rel: str) -> bool:
    parts = [p.strip().lower() for p in re.split(r"[\\/]", rel)[:-1]]
    if any(p in NONSTANDARD_DIRS for p in parts):
        return True
    return any(p.startswith(("extra", "info", "doc")) for p in parts)


# ---------------------------------------------------------------- 数据模型
@dataclass
class ScanFile:
    mod: str
    path: Path
    rel: str
    kind: str = ""
    tier: str = ""
    ver: tuple[int, ...] = ()
    size: int = 0
    md5: str = ""
    encoding: str = "utf-8"
    wrapped: bool = False
    count: int = 0
    names: frozenset[str] = frozenset()
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    status: str = "green"            # green | yellow | red
    default_checked: bool = False
    target_name: str = ""
    nonstandard: bool = False
    text: str = ""                   # 规范化后可直接写的文本（片段已包根）
    vanilla_overlap: int = 0
    md5_dup_of: str = ""             # 与哪个文件内容完全相同
    cluster: str = ""               # 互斥变体簇标识（非空 = 组内只能选一个）
    imported: bool = False           # 目标目录已有同名且内容一致的副本（已导入）
    vehicle_hint: bool = False       # 初步识别：很像载具事件（界面上提醒用户人工确认）
    vehicle_related: bool = False    # 同模组有疑似载具事件时的配件文件提示
    vehicle_note: str = ""           # 识别提示文案

    @property
    def key(self) -> str:
        return f"{self.mod}/{self.rel}"

    @property
    def title(self) -> str:
        return f"{self.mod} / {self.rel}"

    def brief(self) -> str:
        bits = [self.mod, self.rel]
        if self.count:
            bits.append(f"{self.count} 条")
        return " · ".join(bits)


@dataclass
class VariantGroup:
    mod: str
    kind: str
    files: list[ScanFile] = field(default_factory=list)

    @property
    def exclusive(self) -> bool:
        return len(self.files) > 1

    @property
    def same_content(self) -> bool:
        return len(self.files) > 1 and len({f.md5 for f in self.files}) == 1

    @property
    def label(self) -> str:
        return ce_doc.kind_label(self.kind).split("（")[0] if self.kind else "其他"


@dataclass
class ScanReport:
    mods: list[str] = field(default_factory=list)
    files: list[ScanFile] = field(default_factory=list)
    groups: list[VariantGroup] = field(default_factory=list)
    docs_skipped: int = 0
    errors: list[str] = field(default_factory=list)
    conflicts: dict[str, list[str]] = field(default_factory=dict)
    event_warnings: list[str] = field(default_factory=list)
    mission: str = ""
    scan_roots: list[str] = field(default_factory=list)

    @property
    def candidates(self) -> int:
        return len(self.files)

    @property
    def selected(self) -> list[ScanFile]:
        return [f for f in self.files if f.default_checked]

    def count(self, status: str) -> int:
        return sum(1 for f in self.files if f.status == status)

    @property
    def imported_count(self) -> int:
        return sum(1 for f in self.files if f.imported)

    def summary(self) -> str:
        sel = len(self.selected)
        bits = [
            f"{len(self.mods)} 个已挂载模组",
            f"{self.candidates} 个候选文件",
            f"默认勾选 {sel}",
        ]
        ic = self.imported_count
        if ic:
            bits.append(f"已导入 {ic}")
        w = self.count("yellow")
        r = self.count("red")
        if w or r:
            bits.append(f"警告 {w} · 不推荐 {r}")
        return " · ".join(bits)


# ---------------------------------------------------------------- 扫描
def linked_mod_dirs(ws) -> list[tuple[str, Path]]:
    """当前已挂载（链接）的模组目录：只取工作区 mods_dir / server_mods_dir 下的 @xxx。"""
    from . import core
    out: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for base in (ws.mods_dir, ws.server_mods_dir):
        for name in core.list_repo_mods(base):
            d = base / name
            if not d.is_dir():
                continue
            try:
                real = str(d.resolve()).lower()
            except OSError:
                real = str(d).lower()
            if real in seen:
                continue
            seen.add(real)
            out.append((name, d))
    return out


def mission_dir(ws, map_name: str) -> Path | None:
    """当前地图对应的任务目录（优先工作区 mpmissions，其次服务器 mpmissions）。"""
    if not map_name:
        return None
    for base in (ws.missions_dir, ws.server_root / "mpmissions"):
        p = Path(base) / map_name
        if p.is_dir():
            return p
    return None


def _read_vanilla(mission: Path | None) -> set[str]:
    if mission is None:
        return set()
    for name in ("types.xml", "Types.xml", "TYPES.XML"):
        p = mission / "db" / name
        if p.is_file():
            try:
                root = ET.parse(p).getroot()
                return {e.get("name") for e in root.findall("type") if e.get("name")}
            except Exception:  # noqa: BLE001
                return set()
    return set()


def _apply_vehicle_hint(f: ScanFile) -> None:
    """事件文件：按携带实体 / 事件名初步判断「是不是很像载具事件」，只做提示。"""
    try:
        from . import vehicle_event as VE
        children_map = VE.parse_event_children(f.text)
    except Exception:  # noqa: BLE001
        return
    if not children_map:
        return
    names = list(children_map.keys())
    children: list[str] = []
    for ev in names:
        for c in children_map.get(ev, []):
            if c not in children:
                children.append(c)
    if not children:
        return
    like = VE.looks_like_vehicle(children) or VE.looks_like_vehicle(names)
    evs = "、".join(names[:3]) + ("…" if len(names) > 3 else "")
    sample = "、".join(children[:4]) + ("…" if len(children) > 4 else "")
    f.vehicle_hint = bool(like)
    if like:
        f.vehicle_note = (
            f"有可能是载具事件：{len(names)} 个事件（{evs}），携带 {len(children)} 个实体"
            f"（{sample}）；若确认是载具事件，可在「载具事件」里补齐配件概率与生成坐标"
        )
    else:
        f.vehicle_note = (
            f"事件文件：{len(names)} 个事件（{evs}），携带 {len(children)} 个实体"
            f"（{sample}，名称不像载具，可能是动物 / 其他事件）"
        )


def _scan_one(mod: str, rel: str, path: Path, taken: set[str], vanilla: set[str]) -> ScanFile:
    f = ScanFile(mod=mod, path=path, rel=rel)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        f.ok = False
        f.status = "red"
        f.errors.append(f"读取失败：{exc}")
        return f
    f.size = len(raw)
    f.md5 = hashlib.md5(raw).hexdigest()
    if f.size > MAX_SIZE:
        f.ok = False
        f.status = "red"
        f.errors.append("文件过大（超过 16 MB）")
        return f
    text, enc = decode_text(raw)
    f.encoding = enc
    kind, norm, wrapped = _classify(text, path.name)
    if not kind:
        return f  # 不是经济配置（调用方不收集）
    f.kind = kind
    f.wrapped = wrapped
    f.nonstandard = _is_nonstandard(rel)
    f.tier, f.ver = _tier_of(rel)
    if wrapped:
        f.notes.append("TXT/无根标签片段：已自动补 <" + kind + "> 根标签")
    if f.nonstandard:
        f.notes.append("位于 Extras/Info 等非常规目录：可能是可选/示例，按需勾选")
        f.status = "yellow"
    try:
        el = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", norm))
        f.names = frozenset(_item_names(kind, el))
        f.count = len(f.names)
        if not f.names:
            f.ok = False
            f.status = "red"
            f.errors.append("解析成功但没有任何条目（缺少 name 属性？）")
    except ET.ParseError as exc:
        f.ok = False
        f.status = "red"
        f.errors.append(f"XML 解析失败：{exc}")
    if kind == "types" and f.ok and vanilla and f.names:
        ov = len(f.names & vanilla)
        f.vanilla_overlap = ov
        ratio = ov / max(1, len(f.names))
        if len(f.names) > 200 and ratio >= 0.6:
            f.status = "red"
            f.warnings.append(f"含 {ov} 条原版类名（{ratio:.0%}），疑似整包/地图 types，不建议直接引入")
    f.text = norm
    if f.ok and kind == "events":
        _apply_vehicle_hint(f)
    if f.ok:
        f.target_name = _target_name(mod, rel, kind, taken)
    return f


def scan_workspace(ws, map_name: str = "") -> ScanReport:
    """扫描当前已挂载模组的 CE 配置（只读）。"""
    mods = linked_mod_dirs(ws)
    mission = mission_dir(ws, map_name)
    return scan_mods(mods, mission_path=mission, mission_label=map_name)


def scan_mods(
    mods: list[tuple[str, Path]],
    mission_path: Path | None = None,
    mission_label: str = "",
) -> ScanReport:
    rep = ScanReport(
        mods=[m for m, _ in mods],
        mission=mission_label or (str(mission_path) if mission_path else ""),
        scan_roots=[str(p) for _, p in mods],
    )
    vanilla = _read_vanilla(mission_path)
    taken: set[str] = set()
    all_files: list[ScanFile] = []

    for mod, root in mods:
        if not root.is_dir():
            continue
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for fn in fns:
                p = Path(dp) / fn
                if p.suffix.lower() not in CAND_SUFFIX:
                    continue
                try:
                    if p.stat().st_size == 0 or p.stat().st_size > MAX_SIZE:
                        continue
                except OSError:
                    continue
                # 快速内容预筛：不命中任何经济相关标签的直接跳过（不读整文件）
                try:
                    with open(p, "rb") as fp:
                        head = fp.read(262144)
                except OSError:
                    continue
                htxt, _ = decode_text(head)
                if not _HEAD_RE.search(htxt):
                    if p.suffix.lower() == ".txt":
                        rep.docs_skipped += 1
                    continue
                f = _scan_one(mod, p.relative_to(root).as_posix(), p, taken, vanilla)
                if not f.kind:
                    if p.suffix.lower() == ".txt":
                        rep.docs_skipped += 1
                    continue
                all_files.append(f)

    # ---- 同模组含疑似载具事件 → 配件概率文件也提示一下（仅文案，不影响勾选/安装）----
    veh_mods = {f.mod for f in all_files
                if f.kind == "events" and f.ok and f.vehicle_hint}
    if veh_mods:
        for f in all_files:
            if f.kind == "spawnabletypes" and f.ok and f.mod in veh_mods and not f.vehicle_note:
                f.vehicle_related = True
                f.vehicle_note = (
                    "同模组含疑似载具事件文件；若确认是载具事件，可在「载具事件」里"
                    "配置对应的配件概率"
                )

    # ---- md5 去重（内容完全相同的文件只默认保留第一个）----
    by_md5: dict[str, ScanFile] = {}
    for f in sorted(all_files, key=lambda x: (x.nonstandard, x.mod.casefold(), x.rel.casefold())):
        if not f.ok:
            continue
        prev = by_md5.get(f.md5)
        if prev is None:
            by_md5[f.md5] = f
            continue
        f.md5_dup_of = prev.key
        f.notes.append(f"内容与 {prev.key} 完全相同（md5 重复）")
        if f.status == "green":
            f.status = "yellow"
        f.default_checked = False

    # ---- 已导入检测：目标目录已有同名且内容一致的文件 → 标「已导入」且不再默认勾选 ----
    if mission_path is not None and mission_path.is_dir():
        for f in all_files:
            if not f.ok or not f.target_name or f.kind not in ROOT_KINDS.values():
                continue
            folder = ce_doc.target_folder(mission_path, f.kind)
            dest = mission_path / folder / f.target_name
            if not dest.is_file():
                continue
            try:
                if hashlib.md5(dest.read_bytes()).hexdigest() == _payload_md5(f):
                    f.imported = True
                    f.default_checked = False
                    f.notes.append(f"已导入：当前地图 {folder}/{f.target_name} 内容一致")
            except OSError:
                continue

    # ---- 分组：同模组 + 同类型；只有真变体才互斥，其余可同时勾选 ----
    EXCLUDED_TIERS = {"可选", "旧版", "示例", "兼容"}
    buckets: dict[tuple[str, str], list[ScanFile]] = {}
    for f in all_files:
        buckets.setdefault((f.mod, f.kind), []).append(f)

    def _usable(f: ScanFile) -> bool:
        return f.ok and f.status != "red" and not f.md5_dup_of and not f.imported

    def _rank(f: ScanFile):
        tier_score = {"休闲": 0, "必需": 1, "": 1, "新版": 1, "可选": 2, "兼容": 3, "旧版": 4, "硬核": 5, "示例": 6}.get(f.tier, 1)
        negver = tuple(-x for x in f.ver) if f.ver else (0,)
        return (tier_score, f.nonstandard, f.status == "red", negver, f.rel.casefold())

    def _norm_stem(rel: str) -> str:
        stem = Path(rel).stem.lower()
        stem = re.sub(r"(old|new|latest|legacy|version|final|fix|copy|bak)\d*", "", stem)
        stem = re.sub(r"v?\d+(?:[._-]\d+)*", "", stem)
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", stem) or "x"

    for (mod, kind), flist in sorted(buckets.items(), key=lambda kv: (kv[0][0].casefold(), kv[0][1])):
        flist.sort(key=_rank)
        g = VariantGroup(mod=mod, kind=kind, files=flist)
        rep.groups.append(g)
        usable = [f for f in flist if _usable(f)]
        cand = [f for f in flist if f.ok and f.status != "red" and not f.md5_dup_of]
        if not usable and not any(f.imported for f in flist):
            continue
        # 互斥簇 1：休闲 / 硬核 两套环境（已导入的同样占位，避免另一套被默认勾上）
        clustered: set[int] = set()
        env = [f for f in cand if f.tier in ("休闲", "硬核")]
        if len(env) > 1 and {f.tier for f in env} >= {"休闲", "硬核"}:
            env.sort(key=_rank)
            env_imported = any(f.imported for f in env)
            winner = None if env_imported else next((f for f in env if not f.imported and f.tier not in EXCLUDED_TIERS), None)
            if winner is not None:
                winner.default_checked = True
            for f in env:
                clustered.add(id(f))
                if f.imported:
                    continue
                f.cluster = f"env|{mod}|{kind}"
                if env_imported:
                    f.notes.append("同组已有变体导入，其余变体默认不勾选")
                    if f.status == "green":
                        f.status = "yellow"
                elif f is not winner and f.tier not in EXCLUDED_TIERS:
                    f.notes.append(f"同组未选（默认选「{winner.rel}」，{winner.tier}）")
                    if f.status == "green":
                        f.status = "yellow"
        # 互斥簇 2：同名变体（新旧版 / 版本号不同 / 不同目录的同名文件）
        by_stem: dict[str, list[ScanFile]] = {}
        for f in cand:
            if id(f) in clustered:
                continue
            by_stem.setdefault(_norm_stem(f.rel), []).append(f)
        for norm, lst in by_stem.items():
            if len(lst) < 2:
                continue
            has_variant_marker = (
                any(f.tier in ("旧版", "新版") for f in lst)
                or len({f.ver for f in lst if f.ver}) >= 1
                or len({Path(f.rel).name.lower() for f in lst}) == 1
            )
            if not has_variant_marker:
                continue
            lst.sort(key=_rank)
            var_imported = any(f.imported for f in lst)
            winner = None if var_imported else next((f for f in lst if not f.imported and f.tier not in EXCLUDED_TIERS), None)
            if winner is not None:
                winner.default_checked = True
            for f in lst:
                clustered.add(id(f))
                if f.imported:
                    continue
                f.cluster = f"var|{mod}|{kind}|{norm}"
                if var_imported:
                    f.notes.append("同组已有变体导入，其余变体默认不勾选")
                    if f.status == "green":
                        f.status = "yellow"
                elif f is not winner and f.tier not in EXCLUDED_TIERS:
                    f.notes.append(f"同组未选（默认选「{winner.rel}」）")
                    if f.status == "green":
                        f.status = "yellow"
        # 其余：各自独立，可同时勾选；可选/兼容/示例/旧版默认不勾
        for f in flist:
            if id(f) in clustered or not _usable(f):
                continue
            if f.tier in EXCLUDED_TIERS:
                f.default_checked = False
                f.notes.append(f"「{f.tier}」文件默认不勾选，需要时请手动勾选")
                if f.status == "green":
                    f.status = "yellow"
            else:
                f.default_checked = True

    # ---- 跨模组类名冲突（同类型、不同模组之间；默认勾选项互相冲突时后来者取消）----
    owners: dict[tuple[str, str], dict[str, set[str]]] = {}
    for f in all_files:
        if not f.ok or f.kind not in ("types", "spawnabletypes", "randompresets"):
            continue
        names = (f.names - vanilla) if f.kind in ("types", "spawnabletypes") else f.names
        for n in names:
            owners.setdefault((f.kind, n), {}).setdefault(f.mod, set()).add(f.key)
    for (kind, n), mods_map in owners.items():
        if len(mods_map) > 1:
            rep.conflicts[n] = sorted({k for ks in mods_map.values() for k in ks})

    accepted: dict[tuple[str, str], ScanFile] = {}
    for f in sorted([x for x in all_files if x.default_checked],
                    key=lambda x: (x.nonstandard, x.mod.casefold(), x.rel.casefold())):
        if f.kind not in ("types", "spawnabletypes"):
            continue
        new_names = f.names - vanilla
        clash: set[str] = set()
        first: ScanFile | None = None
        for n in new_names:
            prev = accepted.get((f.kind, n))
            if prev is not None and prev.mod != f.mod:
                clash.add(n)
                first = first or prev
        if clash and first is not None:
            sample = "、".join(sorted(clash)[:5])
            f.default_checked = False
            f.notes.append(f"与已选 {first.key} 有 {len(clash)} 个同名类（{sample}），默认取消勾选")
            if f.status == "green":
                f.status = "yellow"
            continue
        for n in new_names:
            accepted.setdefault((f.kind, n), f)

    # ---- events 刷新坐标检查 ----
    if mission_path is not None and mission_path.is_dir():
        spawns = ce_doc.spawn_point_counts(mission_path)
        for f in all_files:
            if f.kind != "events" or not f.ok:
                continue
            entries = ce_doc.parse_events(f.text)
            if not entries:
                continue
            fixed = [e for e in entries if e.position == "fixed" and e.active]
            no_group = [e.name for e in fixed if e.name not in spawns]
            empty = [e.name for e in fixed if e.name in spawns and not spawns[e.name]]
            if no_group:
                f.warnings.append(
                    f"{len(no_group)} 个 fixed 事件在 cfgeventspawns.xml 没有分组（不会刷出）："
                    + "、".join(no_group[:8])
                )
                if f.status == "green":
                    f.status = "yellow"
                rep.event_warnings.append(f"{f.key}：缺少刷新坐标的事件 {len(no_group)} 个（" + "、".join(no_group[:6]) + "）")
            if empty:
                f.warnings.append(
                    f"{len(empty)} 个 fixed 事件有分组但无 <pos>（同样刷不出）：" + "、".join(empty[:8])
                )
                if f.status == "green":
                    f.status = "yellow"
                rep.event_warnings.append(f"{f.key}：事件坐标为空的 {len(empty)} 个（" + "、".join(empty[:6]) + "）")

    rep.files = all_files
    return rep


def apply_selection(rep: ScanReport) -> list[ScanFile]:
    """返回当前应导入（默认勾选）的文件清单；由界面按用户勾选结果维护 default_checked。"""
    return [f for f in rep.files if f.default_checked and f.ok and f.status != "red" and not f.imported]


def _payload_md5(f: ScanFile) -> str:
    """规范化后将被写入的字节的 md5（与 ce_scan_apply 的落盘内容一致）。"""
    text = (f.text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.endswith("\n"):
        text += "\n"
    return hashlib.md5(text.encode("utf-8")).hexdigest()
