"""扫描模组目录（A_Mods）里可安装的经济文件，并把选中的复制到中转目录。

为什么单独做扫描器而并进「安装经济核心」
--------------------------------------
模组作者的命名与目录约定完全没有统一标准：同一个 ``types.xml`` 有的放 ``Extras``、
有的放 ``XML_FilesServer``、有的直接放模组根目录，还有的只给一份 classname 清单
（``Classnames.txt`` / ``AllClassName.txt``），格式又分纯列表、cpp 类块、「废弃名 →
替换名」映射表三种。把这套模糊识别塞进安装流程，会让「导入文件夹」变得不可预测，
所以这里只做**只读扫描 + 复制到中转目录**，装不装由用户在安装页里再走一遍确认。

三级判定（按内容，不看文件名）
------------------------------
- ``install``   xml 且根标签属于 types / spawnabletypes / randompresets / events，
                直接可装；``check_file`` 顺带完成格式校验与自动修复
- ``classlist`` txt 且「类名行占比 ≥ 60%」，同时不是交易配置、不是替换映射表。
                只列出清单与样例，**不生成任何文件**（骨架数值需要人来定）
- ``other``     其余（交易配置、更新日志、说明文档、别种根标签的 xml）

命名规则
--------
默认保留作者原文件名；只有**跨模组同名**时才加模组短名前缀（``BVB_types.xml``），
短名取目录名开头的连续大写（``@BVBModularBuilding`` → ``BVB``），取不到就退化到
驼峰首字母（``@ForwardOperatorGear`` → ``FOG``）。

本模块不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .ce_doc import CE_SUFFIX, KIND_FOLDERS, check_file, decode_bytes

# 只认这两类文本文件，其余（pbo / bisign / bikey / cpp / 贴图 / 模型）一律跳过
TEXT_SUFFIX = (".xml", ".txt")
SKIP_DIRS = {"changelogs", "changelog", "docs", "doc"}
MAX_TEXT_BYTES = 8 * 1024 * 1024       # 超过 8 MB 的 txt 不当清单读

LEVEL_INSTALL = "install"
LEVEL_CLASSLIST = "classlist"
LEVEL_OTHER = "other"

LEVEL_LABEL = {
    LEVEL_INSTALL: "可直接安装",
    LEVEL_CLASSLIST: "类名清单",
    LEVEL_OTHER: "仅列出",
}

# 一行「看起来像 DayZ classname」：允许 ``class X`` 前缀，要求含下划线
CLS_LINE = re.compile(r"^\s*(?:class\s+)?([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\s*$")
_CLASS_DECL = re.compile(r"^\s*class\s+([A-Za-z][A-Za-z0-9_]*)\s*$")
# 替换映射表：``旧名  > replace with "新名"``（这类是让你从经济里删掉的废弃名）
_REPLACE_HINT = re.compile(r"(?:>|->|=>)\s*(?:replace|remove|use)\b", re.I)
# 交易 / 商店配置：Trader、Category 与价格结构同时出现
_TRADE_HINT = re.compile(r"\b(?:Trader|Category|Categories|SellPrice|BuyPrice)\b", re.I)
# 形如 ``<VehicleParts> FordRaptor`` 的分组表：一整车配件 / 一个商店分组，
# 行内容虽然是合法 classname，但语义是「归属关系」，拿来生成 types 会得到一堆
# nominal=0 的空壳（dbn_vehiclesparts_1.23.txt 就是这种）。
_PSEUDO_TAG = re.compile(r"<\s*(?:VehicleParts|Vehicle|Trader|Category|Categories|Item|Group)\b", re.I)
_NOISE_NAME = re.compile(r"changelog|instruction|инструкц|readme|license|目录说明", re.I)

# 这些是「通用名」：即使只有一个模组用，也强制加前缀，否则 MOD_types 里出现一个
# 光秃秃的 types.xml，跟原版 db/types.xml 很容易看混。
GENERIC_NAMES = {
    "types.xml", "spawnabletypes.xml", "cfgspawnabletypes.xml",
    "events.xml", "cfgrandompresets.xml", "randompresets.xml",
    "globals.xml", "economy.xml", "messages.xml",
}


@dataclass
class ModFile:
    """一个候选文件（扫描结果的一条）。"""

    path: Path
    mod: str                       # 模组目录名，如 @BVBModularBuilding
    short: str                     # 模组短名，如 BVB
    rel: str                       # 相对模组目录的路径
    level: str                     # install / classlist / other
    kind: str = ""                 # types / spawnabletypes / ...
    items: int = 0                 # 条目数（xml）或类名行数（txt）
    reason: str = ""               # 判定理由（给人看的）
    target: str = ""               # 建议落盘文件名（install 才有）
    samples: tuple[str, ...] = ()  # classlist 的前几个类名
    fixable: bool = False          # xml 有自动修复项

    @property
    def label(self) -> str:
        return f"{self.mod}/{self.rel}"


@dataclass
class ScanResult:
    root: Path | None = None
    files: list[ModFile] = field(default_factory=list)
    mods: int = 0
    mod_names: list[str] = field(default_factory=list)
    scanned: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    def by_level(self, level: str) -> list[ModFile]:
        return [f for f in self.files if f.level == level]


# ---------------------------------------------------------------- 短名
def short_name(mod: str) -> str:
    """从模组目录名推一个 2–5 字符的前缀。"""
    s = (mod or "").lstrip("@").strip()
    if not s:
        return "MOD"
    m = re.match(r"^([A-Z]{2,5})(?![a-z])", s)
    if m:
        return m.group(1)
    caps = re.findall(r"[A-Z]", s)
    if 2 <= len(caps) <= 5:
        return "".join(caps)
    if len(caps) > 5:
        return "".join(caps[:4])
    head = re.split(r"[_\-\s.]", s)[0]
    return (head[:6] or "MOD").upper()


# ---------------------------------------------------------------- 文本判定
def _read_text(path: Path) -> str:
    """读文本，按 BOM / UTF-8 / GBK / cp1251 依次尝试（俄文说明书常是 cp1251）。"""
    raw = path.read_bytes()
    if len(raw) > MAX_TEXT_BYTES:
        return ""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", "ignore")
    text, _enc = decode_bytes(raw)
    return text


def _classname_line(line: str) -> str:
    """取一行的类名（纯 classname 或 ``class X`` 声明），不是类名返回空串。"""
    m = CLS_LINE.match(line)
    if m:
        return m.group(1)
    m = _CLASS_DECL.match(line)
    if m and "_" in m.group(1):
        return m.group(1)
    return ""


def _analyze_txt(path: Path) -> tuple[str, int, str, tuple[str, ...]]:
    """判定 txt：返回 (级别, 类名数, 理由, 样例)。"""
    name_hit = _NOISE_NAME.search(path.name)
    text = _read_text(path)
    if not text:
        return LEVEL_OTHER, 0, "空文件或过大", ()
    # JSON 片段（车库 / 交易数据）：开头是 { 或 [，且带 "键": 值
    head = text.lstrip("\ufeff \t\r\n")
    if head[:1] in ("{", "[") and re.search(r'"\s*:\s*', text[:2000]):
        return LEVEL_OTHER, 0, "JSON 片段（车库 / 交易数据），不是经济清单", ()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    names = [n for n in (_classname_line(ln) for ln in lines) if n]
    ratio = len(names) / max(len(lines), 1)

    if _REPLACE_HINT.search(text):
        return (LEVEL_OTHER, len(names), "废弃名替换表，照着导会把该删的类加进经济", ())
    if _PSEUDO_TAG.search(text):
        return (LEVEL_OTHER, len(names), "车辆 / 交易分组表，不是经济清单", ())
    if _TRADE_HINT.search(text):
        return LEVEL_OTHER, len(names), "交易 / 商店配置，不是经济文件", ()
    if name_hit and ratio < 0.8:
        return LEVEL_OTHER, len(names), "说明或更新日志", ()
    if ratio < 0.6:
        return (LEVEL_OTHER, len(names),
                f"类名行只占 {ratio:.0%}，不像清单", ())
    if len(names) < 3:
        return LEVEL_OTHER, len(names), "类名太少，多半不是清单", ()
    samples = tuple(names[:5])
    return LEVEL_CLASSLIST, len(names), f"类名清单（{ratio:.0%} 的行是类名）", samples


def _targets(items: list[ModFile]) -> None:
    """给 install 项算落盘文件名：仅跨模组同名时加模组短名前缀。"""
    installs = [f for f in items if f.level == LEVEL_INSTALL]
    groups: dict[str, list[ModFile]] = {}
    for f in installs:
        groups.setdefault(f.path.name.lower(), []).append(f)

    taken: set[str] = set()
    for name in sorted(groups):
        group = groups[name]
        clash = len({f.mod.lower() for f in group}) > 1
        generic = name in GENERIC_NAMES
        for f in group:
            base = f"{f.short}_{f.path.name}" if (clash or generic) else f.path.name
            cand = base
            if cand.lower() in taken:      # 同模组内也重名（少见）：补 _2
                stem, suffix = Path(cand).stem, Path(cand).suffix
                i = 2
                while f"{stem}_{i}{suffix}".lower() in taken:
                    i += 1
                cand = f"{stem}_{i}{suffix}"
            taken.add(cand.lower())
            f.target = cand


# ---------------------------------------------------------------- 扫描
def scan(root: Path | str, progress=None) -> ScanResult:  # noqa: ANN001
    """扫描一个 A_Mods 目录，返回分级结果。``progress(done, total, text)`` 可选。"""
    base = Path(root)
    res = ScanResult(root=base)
    if not base.is_dir():
        res.errors.append(f"目录不存在：{base}")
        return res

    mods = sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
    res.mods = len(mods)
    res.mod_names = [m.name for m in mods]
    total = 0
    for mod in mods:
        try:
            total += sum(1 for _ in mod.rglob("*"))
        except OSError:
            pass
    done = 0

    for mod in mods:
        short = short_name(mod.name)
        for p in sorted(mod.rglob("*"), key=lambda x: str(x).lower()):
            done += 1
            if progress and done % 25 == 0:
                progress(done, max(total, 1), p.name)
            if p.is_dir():
                continue
            rel_parts = p.relative_to(mod).parts
            if any(part.lower() in SKIP_DIRS for part in rel_parts[:-1]):
                res.skipped += 1
                continue
            suffix = p.suffix.lower()
            if suffix not in TEXT_SUFFIX:
                res.skipped += 1
                continue
            res.scanned += 1
            try:
                rel = str(p.relative_to(mod))
                if suffix == ".xml":
                    res.files.append(_analyze_xml(p, mod.name, short, rel))
                else:
                    level, n, why, samples = _analyze_txt(p)
                    res.files.append(ModFile(
                        path=p, mod=mod.name, short=short, rel=rel,
                        level=level, items=n, reason=why, samples=samples,
                    ))
            except Exception as exc:  # noqa: BLE001 - 单个文件出错不影响整轮扫描
                res.errors.append(f"{mod.name}/{p.name}：{type(exc).__name__}: {exc}")

    _targets(res.files)
    if progress:
        progress(max(total, 1), max(total, 1), "扫描完成")
    return res


def _analyze_xml(p: Path, mod: str, short: str, rel: str) -> ModFile:
    c = check_file(p)
    if c.ok and c.kind in KIND_FOLDERS:
        return ModFile(
            path=p, mod=mod, short=short, rel=rel, level=LEVEL_INSTALL,
            kind=c.kind, items=c.items,
            reason=f"{c.encoding} · {c.items} 个条目" + ("（有自动修复项）" if c.fixes else ""),
            fixable=bool(c.fixes),
        )
    if c.ok:
        why = f"根标签 <{c.kind or '?'}> 不是经济类型"
    else:
        why = "；".join(c.errors)[:80] or "格式校验不通过"
    return ModFile(path=p, mod=mod, short=short, rel=rel,
                   level=LEVEL_OTHER, kind=c.kind, items=c.items, reason=why)


# ---------------------------------------------------------------- 提取
@dataclass
class ExtractResult:
    copied: list[tuple[Path, Path]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def extract(items: list[ModFile], out_dir: Path | str, progress=None) -> ExtractResult:  # noqa: ANN001
    """把 install 项复制到 ``out_dir``，保持「输出目录/模组/文件名」两层结构。"""
    res = ExtractResult()
    out = Path(out_dir)
    todo = [f for f in items if f.level == LEVEL_INSTALL and f.target]
    for i, f in enumerate(todo, 1):
        dest_dir = out / f.mod
        dest = dest_dir / f.target
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                if dest.read_bytes() == f.path.read_bytes():
                    res.skipped.append(f"{f.mod}/{f.target}（已存在且内容相同）")
                    continue
                stem, suffix = dest.stem, dest.suffix
                n = 2
                while (dest_dir / f"{stem}_{n}{suffix}").exists():
                    n += 1
                dest = dest_dir / f"{stem}_{n}{suffix}"
            shutil.copy2(f.path, dest)
            res.copied.append((f.path, dest))
        except OSError as exc:
            res.errors.append(f"{f.mod}/{f.path.name}：{exc}")
        if progress:
            progress(i, max(len(todo), 1), f.path.name)
    return res


def summarize(res: ScanResult) -> list[str]:
    """扫描结果的一行行文字摘要（日志 / 报告共用）。"""
    lines = [
        f"目录：{res.root}",
        f"模组 {res.mods} 个 · 可读文本 {res.scanned} 个 · 跳过 {res.skipped} 个"
        f" · 可直接安装 {len(res.by_level(LEVEL_INSTALL))} 个"
        f" · 类名清单 {len(res.by_level(LEVEL_CLASSLIST))} 个"
        f" · 仅列出 {len(res.by_level(LEVEL_OTHER))} 个",
    ]
    if res.errors:
        lines.append(f"⚠ {len(res.errors)} 个文件处理失败：")
        lines.extend(f"    · {e}" for e in res.errors[:8])
    return lines
