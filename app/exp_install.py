"""地图配置 ·「EXP 安装」：把 Expansion 官方地图模板装进当前地图任务目录（无 Qt 依赖）。

模板目录（``DayZ-Expansion-Missions`` 的 ``Template/<地图>``，如 ``Chernarus``）包含：

* ``expansion/``            贸易区 / 商人 / 物件 ``.map`` —— 直接复制到任务目录（保留子目录）
* ``expansion_ce/``         独立 CE 目录：``expansion_types.xml`` / ``expansion_spawnabletypes.xml`` /
                            ``expansion_events.xml`` —— 直接复制到任务目录；
                            **保持独立**，不并入 ``MOD_types`` / ``MOD_events`` 等统一目录
* ``cfgeconomycore.xml``    只取其中 ``<ce folder="expansion_ce">…</ce>`` 块，追加进任务目录的
                            ``cfgeconomycore.xml``（已有同名块则不重复写）
* ``cfgeventspawns.xml``    其中每个 ``<event name="…">…</event>`` 坐标块追加进任务目录的
                            ``cfgeventspawns.xml``（同名事件已存在则跳过）

安装会在任务目录根写一份清单 ``_exp_install.json``，记录：复制了哪些文件、覆盖前备份在哪、
写入了哪个 CE 块、追加了哪些事件；卸载时严格按清单还原 / 删除，不动用户原有内容。
已存在的同名文件默认跳过（不覆盖）；勾选「覆盖」时先把原文件备份到
``_exp_install_backup/<时间戳>/``，卸载时再还原。
"""
from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import ce_doc

MANIFEST_NAME = "_exp_install.json"
BACKUP_DIR = "_exp_install_backup"
EXP_DIR = "expansion"
EXP_CE_DIR = "expansion_ce"
CE_FILE = "cfgeconomycore.xml"
EVENTS_FILE = "cfgeventspawns.xml"

_CE_BLOCK_RE = re.compile(
    r'<ce\b[^>]*\bfolder\s*=\s*["\']expansion_ce["\'][^>]*>.*?</ce\s*>', re.S | re.I)
_FILE_TAG_RE = re.compile(r"<file\b[^>]*?/?>", re.S)
_ATTR_RE = re.compile(r"([\w:.-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_EVENT_RE = re.compile(
    r'<event\b[^>]*\bname\s*=\s*["\']([^"\']+)["\'][^>]*>.*?</event\s*>', re.S)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_DEFAULT_EVENTS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
    "<eventposdef>\n</eventposdef>\n"
)

# 地图 template 名与模板文件夹名不一致时的别名
_MAP_ALIASES = {
    "livonia": "enoch",
    "chernarusplus": "chernarus",
}


# ---------------------------------------------------------------- 基础工具
@dataclass
class TemplateInfo:
    """一个 EXP 地图模板文件夹里能装进地图的全部内容。"""

    path: Path
    label: str
    expansion_files: list[str] = field(default_factory=list)
    ce_files: list[str] = field(default_factory=list)
    ce_entries: list[tuple[str, str]] = field(default_factory=list)   # (name, type)
    events: list[tuple[str, str]] = field(default_factory=list)       # (name, block)
    warnings: list[str] = field(default_factory=list)

    @property
    def event_names(self) -> list[str]:
        return [n for n, _ in self.events]


@dataclass
class Result:
    ok: bool
    report: str
    manifest: dict | None = None


@dataclass
class Status:
    installed: bool = False
    manifest: dict | None = None
    installed_at: str = ""
    template: str = ""
    n_files: int = 0
    ce_registered: bool = False
    n_events: int = 0


def _attrs(chunk: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(chunk or ""):
        out[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3) or ""
    return out


def _read(path: Path) -> tuple[str, str, str]:
    """读取 XML：返回 (统一 \\n 的文本, 编码, 换行符)。保留 BOM 编码标记。"""
    raw = path.read_bytes()
    text, enc = ce_doc.decode_bytes(raw)
    nl = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), enc, nl


def _write(path: Path, text: str, enc: str, nl: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", nl).encode(enc))


def _backup_file(path: Path) -> None:
    """写前备份：配置目录内统一进 备份/（首次存原版）；其它情况留同名 .bak。"""
    if not path.is_file():
        return
    try:
        from . import snapshots as _bk
        _bk.snapshot_before_write(path)
        return
    except Exception:  # noqa: BLE001
        pass
    bak = path.with_name(path.name + ".bak")
    if not bak.exists():
        shutil.copy2(path, bak)


def _rel_files(base: Path, sub: str) -> list[str]:
    """目录下全部文件（递归，跳过 .bak/.tmp 备份），返回相对 base 的 posix 路径。"""
    d = base / sub
    if not d.is_dir():
        return []
    out: list[str] = []
    try:
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            low = p.name.lower()
            if ".bak" in low or low.endswith(".tmp") or low.endswith(".orig"):
                continue
            out.append(p.relative_to(base).as_posix())
    except OSError:
        return []
    return out


# ---------------------------------------------------------------- 事件解析
def _comment_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _COMMENT_RE.finditer(text or "")]


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def _iter_events(text: str):
    """遍历未被注释掉的 <event> 块，返回 (name, start, end)。"""
    spans = _comment_spans(text)
    for m in _EVENT_RE.finditer(text or ""):
        if _in_spans(m.start(), spans):
            continue
        yield m.group(1), m.start(), m.end()


def _events_from_text(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name, start, end in _iter_events(text):
        if name in seen:
            continue
        seen.add(name)
        out.append((name, text[start:end]))
    return out


def _indent_block(block: str) -> str:
    """把事件块统一缩进：<event>/</event> 一层，其余两层。"""
    lines = [ln.strip() for ln in (block or "").strip().split("\n") if ln.strip()]
    out: list[str] = []
    for ln in lines:
        out.append(("\t" if (ln.startswith("<event") or ln.startswith("</event")) else "\t\t") + ln)
    return "\n".join(out)


def _remove_events(text: str, names: set[str]) -> tuple[str, int]:
    """从 cfgeventspawns.xml 文本里删掉指定名称的活动 <event> 块（连带整行缩进）。"""
    if not names:
        return text, 0
    targets = [(s, e, n) for n, s, e in _iter_events(text) if n in names]
    removed = 0
    for start, end, _name in sorted(targets, key=lambda x: x[0], reverse=True):
        ls = text.rfind("\n", 0, start) + 1
        if text[ls:start].strip() == "":
            start = ls
            if end < len(text) and text[end] == "\n":
                end += 1
        text = text[:start] + text[end:]
        removed += 1
    return text, removed


# ---------------------------------------------------------------- 模板识别
def _ce_entries_from_template(tpl: Path, ce_files: list[str]) -> list[tuple[str, str]]:
    """模板 cfgeconomycore.xml 里 <ce folder="expansion_ce"> 登记的 (文件名, 类型)。"""
    entries: list[tuple[str, str]] = []
    cc = tpl / CE_FILE
    if cc.is_file():
        try:
            text, _enc, _nl = _read(cc)
        except OSError:
            text = ""
        m = _CE_BLOCK_RE.search(text)
        if m:
            for fm in _FILE_TAG_RE.finditer(m.group(0)):
                a = _attrs(fm.group(0))
                name = (a.get("name") or "").strip()
                typ = (a.get("type") or "").strip()
                if name and typ:
                    entries.append((name, typ))
    if not entries:
        # 模板缺 CE 块时按文件内容兜底识别
        for rel in ce_files:
            if not rel.startswith(EXP_CE_DIR + "/") or not rel.lower().endswith(".xml"):
                continue
            p = tpl / rel
            try:
                c = ce_doc.check_file(p)
            except OSError:
                continue
            kind = c.kind or ce_doc.kind_of_name(p.name)
            if kind:
                entries.append((p.name, kind))
    return entries


def is_template_dir(path: Path | str | None) -> bool:
    """是不是一个 EXP 地图模板文件夹：有 expansion_ce 目录或 CE 块里登记了 expansion_ce。"""
    if path is None:
        return False
    p = Path(path)
    if not p.is_dir():
        return False
    if (p / EXP_CE_DIR).is_dir():
        return True
    cc = p / CE_FILE
    if cc.is_file():
        try:
            text, _enc, _nl = _read(cc)
        except OSError:
            return False
        return bool(_CE_BLOCK_RE.search(text))
    return False


def inspect_template(path: Path | str, label: str = "") -> TemplateInfo | None:
    """读取模板内容；不是有效 EXP 地图模板时返回 None。"""
    p = Path(path)
    if not is_template_dir(p):
        return None
    exp_files = _rel_files(p, EXP_DIR)
    ce_files = _rel_files(p, EXP_CE_DIR)
    ce_entries = _ce_entries_from_template(p, ce_files)
    events: list[tuple[str, str]] = []
    ep = p / EVENTS_FILE
    if ep.is_file():
        try:
            text, _enc, _nl = _read(ep)
            events = _events_from_text(text)
        except OSError:
            events = []
    warnings: list[str] = []
    if not exp_files:
        warnings.append("模板没有 expansion/ 目录（商人 / 贸易区地图不安装）")
    if not ce_files and not ce_entries:
        warnings.append("模板没有 expansion_ce 内容")
    if not events:
        warnings.append("模板没有 cfgeventspawns.xml 坐标事件")
    return TemplateInfo(
        path=p, label=label or p.name,
        expansion_files=exp_files, ce_files=ce_files,
        ce_entries=ce_entries, events=events, warnings=warnings,
    )


def _map_keys(map_name: str) -> list[str]:
    s = (map_name or "").strip().lower()
    keys: list[str] = []

    def add(k: str) -> None:
        if k and k not in keys:
            keys.append(k)
        a = _MAP_ALIASES.get(k)
        if a and a not in keys:
            keys.append(a)

    parts = [x for x in re.split(r"[.\-_ ]+", s) if x]
    for raw in [s, *parts]:
        if not raw or raw in ("dayzoffline", "dayz", "offline", "mpmissions"):
            continue
        add(raw)
        if raw.endswith("plus") and len(raw) > 4:
            add(raw[:-4])
    return keys


def resolve_templates(root: Path | str | None, map_name: str = "") -> list[tuple[str, Path, bool]]:
    """从用户选的文件夹里找 EXP 地图模板，按与当前地图名的匹配度排序。

    返回 ``[(显示名, 模板路径, 是否匹配当前地图), …]``；``root`` 本身是模板时只返回它。
    """
    if root is None:
        return []
    root = Path(root)
    if not root.is_dir():
        return []
    found: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        if not is_template_dir(p):
            return
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).lower()
        if key in seen:
            return
        seen.add(key)
        found.append(p)

    if is_template_dir(root):
        add(root)
    else:
        bases: list[Path] = []
        if (root / "Template").is_dir():
            bases.append(root / "Template")
        bases.append(root)
        for base in bases:
            try:
                children = sorted((c for c in base.iterdir() if c.is_dir()),
                                  key=lambda x: x.name.lower())
            except OSError:
                continue
            for child in children:
                if is_template_dir(child):
                    add(child)
                else:
                    try:
                        subs = sorted((c for c in child.iterdir() if c.is_dir()),
                                      key=lambda x: x.name.lower())
                    except OSError:
                        continue
                    for sub in subs:
                        add(sub)

    keys = _map_keys(map_name)

    def matched(p: Path) -> bool:
        name = p.name.lower()
        parent = p.parent.name.lower()
        return any(k and (k in name or name in k or k in parent) for k in keys)

    def sort_key(p: Path):
        name = p.name.lower()
        return (0 if matched(p) else 1,
                0 if name == "regular" else 1,
                str(p).lower())

    found.sort(key=sort_key)
    out: list[tuple[str, Path, bool]] = []
    for p in found:
        try:
            label = p.relative_to(root).as_posix()
        except ValueError:
            label = p.name
        if label in ("", "."):
            label = p.name
        out.append((label, p, matched(p)))
    return out


# ---------------------------------------------------------------- 安装规划
def plan_install(
    mission: Path | str | None,
    template: Path | str | None,
    *,
    overwrite: bool = False,
    map_name: str = "",
) -> dict:
    """只读分析：列出要复制 / 覆盖 / 跳过的文件、CE 块、坐标事件，不碰磁盘。"""
    plan: dict = {
        "ok": False, "errors": [], "info": None,
        "copy": [], "ce": {"folder": EXP_CE_DIR, "entries": [], "exists": False, "will_add": False},
        "events": {"add": [], "skip": []},
        "summary": "",
    }
    errors: list[str] = plan["errors"]
    mission_p = Path(mission) if mission else None
    if mission_p is None or not mission_p.is_dir():
        errors.append(f"地图任务目录不存在：{mission or '（未选择）'}")
        return plan
    info = inspect_template(template) if template else None
    if info is None:
        errors.append("请先选择 EXP 地图模板文件夹（含 expansion_ce 的 Template/<地图> 目录）")
        return plan
    plan["info"] = info

    # 1) 文件：expansion/ + expansion_ce/
    for rel in [*info.expansion_files, *info.ce_files]:
        src = info.path / rel
        dest = mission_p / rel
        if dest.is_file():
            try:
                same = dest.stat().st_size == src.stat().st_size and dest.read_bytes() == src.read_bytes()
            except OSError:
                same = False
            if same:
                action = "skip_same"
            elif overwrite:
                action = "overwrite"
            else:
                action = "skip_exist"
        else:
            action = "copy"
        plan["copy"].append({"rel": rel, "action": action})

    # 2) CE 块
    cc = mission_p / CE_FILE
    has_block = False
    if cc.is_file():
        try:
            text, _enc, _nl = _read(cc)
            has_block = ce_doc.CeDoc(text).block(EXP_CE_DIR) is not None
        except OSError:
            has_block = False
    plan["ce"]["entries"] = [list(e) for e in info.ce_entries]
    plan["ce"]["exists"] = has_block
    plan["ce"]["will_add"] = bool(info.ce_entries) and not has_block

    # 3) 坐标事件：同名已存在则跳过
    existing_events: set[str] = set()
    ep = mission_p / EVENTS_FILE
    if ep.is_file():
        try:
            etext, _enc, _nl = _read(ep)
            existing_events = {n for n, _s, _e in _iter_events(etext)}
        except OSError:
            existing_events = set()
    seen_tpl: set[str] = set()
    for name, _block in info.events:
        if name in seen_tpl:
            continue
        seen_tpl.add(name)
        if name in existing_events:
            plan["events"]["skip"].append(name)
        else:
            plan["events"]["add"].append(name)

    plan["ok"] = not errors
    plan["summary"] = describe_plan(plan)
    return plan


def _count_actions(copy: list[dict]) -> dict[str, int]:
    out = {"copy": 0, "overwrite": 0, "skip_same": 0, "skip_exist": 0}
    for c in copy:
        out[c.get("action", "")] = out.get(c.get("action", ""), 0) + 1
    return out


def describe_plan(plan: dict) -> str:
    """把 plan_install 的结果写成界面预览用的多行文字。"""
    info: TemplateInfo | None = plan.get("info")
    if info is None:
        return "\n".join(plan.get("errors") or [])
    lines: list[str] = [f"模板：{info.path}"]
    exp_cnt = sum(1 for c in plan["copy"] if c["rel"].startswith(EXP_DIR + "/"))
    ce_cnt = sum(1 for c in plan["copy"] if c["rel"].startswith(EXP_CE_DIR + "/"))
    cnt = _count_actions(plan["copy"])

    def _line(label: str, total: int) -> str:
        if not total:
            return f"· {label}：模板里没有"
        bits = [f"新增 {cnt.get('copy', 0)}"] if cnt.get("copy") else []
        # 分别统计 expansion / expansion_ce 的新增数
        sub = [c for c in plan["copy"] if (c["rel"].startswith(EXP_DIR + "/") if label == "expansion/"
                                           else c["rel"].startswith(EXP_CE_DIR + "/"))]
        n_new = sum(1 for c in sub if c["action"] == "copy")
        n_over = sum(1 for c in sub if c["action"] == "overwrite")
        n_skip = sum(1 for c in sub if c["action"] in ("skip_same", "skip_exist"))
        parts = [f"新增 {n_new} 个"]
        if n_over:
            parts.append(f"覆盖 {n_over} 个（先备份）")
        if n_skip:
            parts.append(f"已存在跳过 {n_skip} 个")
        return f"· {label} {total} 个文件：" + " · ".join(parts)

    lines.append(_line("expansion/", exp_cnt))
    lines.append(_line("expansion_ce/", ce_cnt))
    ce = plan["ce"]
    entries = ce.get("entries") or []
    if entries:
        names = "、".join(f"{n}（{t}）" for n, t in entries)
        if ce.get("exists"):
            lines.append(f"· CE 登记：cfgeconomycore.xml 里已有 <ce folder=\"expansion_ce\">，不重复写")
        else:
            lines.append(f"· CE 登记：写入 <ce folder=\"expansion_ce\"> → {names}")
    else:
        lines.append("· CE 登记：模板没有可登记的 expansion_ce 文件")
    ev = plan["events"]
    if ev["add"] or ev["skip"]:
        s = f"· 坐标事件：新增 {len(ev['add'])} 个"
        if ev["skip"]:
            s += f" · 同名已存在跳过 {len(ev['skip'])} 个（{'、'.join(ev['skip'][:6])}"
            if len(ev["skip"]) > 6:
                s += f" 等 {len(ev['skip'])} 个"
            s += "）"
        lines.append(s)
    else:
        lines.append("· 坐标事件：模板没有 cfgeventspawns.xml 事件")
    for w in info.warnings:
        lines.append(f"! {w}")
    for e in plan.get("errors") or []:
        lines.append(f"✗ {e}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 安装
def install(
    mission: Path | str | None,
    template: Path | str | None,
    *,
    overwrite: bool = False,
    map_name: str = "",
) -> Result:
    """把模板装进地图任务目录，并写安装清单。"""
    mission_p = Path(mission) if mission else None
    if mission_p is None or not mission_p.is_dir():
        return Result(False, f"地图任务目录不存在：{mission or '（未选择）'}")
    mpath = mission_p / MANIFEST_NAME
    if mpath.is_file():
        return Result(
            False,
            "当前地图已经安装过 EXP 地图文件（存在安装记录 _exp_install.json）。\n"
            "如需重新安装，请先点「卸载 / 删除已安装内容」，再重新安装。",
        )
    plan = plan_install(mission_p, template, overwrite=overwrite, map_name=map_name)
    if plan["errors"]:
        return Result(False, "\n".join(plan["errors"]))
    info: TemplateInfo = plan["info"]
    has_copy = any(c["action"] in ("copy", "overwrite") for c in plan["copy"])
    if not has_copy and not plan["ce"]["will_add"] and not plan["events"]["add"]:
        return Result(
            False,
            "没有需要安装的内容：模板里的文件都已存在、CE 登记已存在、坐标事件也都有同名分组。\n"
            "如要强制覆盖同名文件，请勾选「覆盖已存在的同名文件」后再安装。",
        )

    ts = time.strftime("%Y%m%d-%H%M%S")
    backup_root = mission_p / BACKUP_DIR / ts
    manifest: dict = {
        "version": 1,
        "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "map": map_name or mission_p.name,
        "template": str(info.path),
        "files": [],
        "created_dirs": [],
        "ce": {"folder": EXP_CE_DIR, "added": False,
               "entries": [list(e) for e in info.ce_entries]},
        "events": {"added": [], "skipped": list(plan["events"]["skip"])},
    }
    errors: list[str] = []
    lines: list[str] = [f"【EXP 安装】模板：{info.path}", ""]

    # 1) 复制 expansion/ + expansion_ce/
    created_dirs: list[str] = []

    def _ensure_dir(d: Path) -> None:
        chain: list[Path] = []
        cur = d
        while cur != mission_p and mission_p in cur.parents and not cur.exists():
            chain.append(cur)
            cur = cur.parent
        for c in reversed(chain):
            c.mkdir(exist_ok=True)
            rel = c.relative_to(mission_p).as_posix()
            if rel not in created_dirs:
                created_dirs.append(rel)

    n_new = n_over = n_skip = 0
    for item in plan["copy"]:
        rel = item["rel"]
        act = item["action"]
        if act in ("skip_same", "skip_exist"):
            n_skip += 1
            continue
        src = info.path / rel
        dest = mission_p / rel
        try:
            _ensure_dir(dest.parent)
            if act == "overwrite":
                bpath = backup_root / rel
                bpath.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, bpath)
                shutil.copy2(src, dest)
                manifest["files"].append({
                    "rel": rel, "action": "overwritten",
                    "backup": bpath.relative_to(mission_p).as_posix(),
                })
                n_over += 1
            else:
                shutil.copy2(src, dest)
                manifest["files"].append({"rel": rel, "action": "created", "backup": ""})
                n_new += 1
        except OSError as exc:
            errors.append(f"{rel}：{exc}")
    manifest["created_dirs"] = created_dirs
    file_bits = [f"新增 {n_new} 个"]
    if n_over:
        file_bits.append(f"覆盖 {n_over} 个（原文件已备份）")
    if n_skip:
        file_bits.append(f"已存在跳过 {n_skip} 个")
    lines.append("✓ 文件复制：" + " · ".join(file_bits))

    # 2) cfgeconomycore.xml：只写 <ce folder="expansion_ce"> 块
    if plan["ce"]["exists"]:
        lines.append("· cfgeconomycore.xml：已存在 <ce folder=\"expansion_ce\"> 登记，未重复写入")
    elif not info.ce_entries:
        lines.append("· cfgeconomycore.xml：模板没有可登记的 expansion_ce 文件，跳过")
    else:
        cc_path = mission_p / CE_FILE
        try:
            if cc_path.is_file():
                text, enc, nl = _read(cc_path)
                if "<economycore" not in text:
                    raise ValueError("缺少 <economycore> 根标签")
            else:
                text, enc, nl = ce_doc.CE_BASE, "utf-8", "\n"
            doc = ce_doc.CeDoc(text)
            doc.add_block(EXP_CE_DIR)
            for name, kind in info.ce_entries:
                doc.add_file(EXP_CE_DIR, name, kind)
            new_text = doc.render()
            _backup_file(cc_path)
            _write(cc_path, new_text, enc, nl)
            manifest["ce"]["added"] = True
            names = "、".join(f"{n}（{t}）" for n, t in info.ce_entries)
            lines.append(f"✓ cfgeconomycore.xml：写入 <ce folder=\"expansion_ce\"> → {names}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cfgeconomycore.xml 写入失败：{exc}")

    # 3) cfgeventspawns.xml：追加坐标事件（同名跳过）
    to_add = list(plan["events"]["add"])
    skipped_ev = list(plan["events"]["skip"])
    if to_add:
        ep_path = mission_p / EVENTS_FILE
        try:
            if ep_path.is_file():
                text, enc, nl = _read(ep_path)
            else:
                text, enc, nl = _DEFAULT_EVENTS, "utf-8", "\n"
            if "</eventposdef>" not in text:
                raise ValueError("缺少 </eventposdef> 闭合标签")
            want = set(to_add)
            blocks = [_indent_block(b) for n, b in info.events if n in want]
            idx = text.rfind("</eventposdef>")
            before = text[:idx]
            sep = "" if (not before or before.endswith("\n")) else "\n"
            text = before + sep + "\n".join(blocks) + "\n" + text[idx:]
            _backup_file(ep_path)
            _write(ep_path, text, enc, nl)
            manifest["events"]["added"] = to_add
            s = f"✓ cfgeventspawns.xml：追加 {len(to_add)} 个事件的刷新坐标"
            if skipped_ev:
                s += f"（同名已存在跳过 {len(skipped_ev)} 个）"
            lines.append(s)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cfgeventspawns.xml 写入失败：{exc}")
    elif skipped_ev:
        lines.append(f"· cfgeventspawns.xml：{len(skipped_ev)} 个事件已存在同名分组，全部跳过")

    if skipped_ev:
        lines.append("  同名事件跳过：" + "、".join(skipped_ev))

    # 4) 写安装清单
    changed = bool(manifest["files"] or manifest["ce"]["added"] or manifest["events"]["added"])
    if changed:
        try:
            mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            errors.append(f"写安装记录失败：{exc}")

    lines.append("")
    if errors:
        lines.append(f"安装未全部成功（{len(errors)} 个问题）：")
        lines.extend(f"  ✗ {e}" for e in errors)
        if changed:
            lines.append("已写入的部分可用「卸载」按清单清理。")
    else:
        lines.append("安装完成：可到「安装经济核心文件」查看 expansion_ce 登记；"
                     "卸载请点「卸载 / 删除已安装内容」。")
    return Result(not errors, "\n".join(lines), manifest if changed else None)


# ---------------------------------------------------------------- 卸载
def uninstall(mission: Path | str | None) -> Result:
    """按安装清单卸载：删新增文件 / 还原被覆盖文件、移除 CE 块、删追加的事件。"""
    mission_p = Path(mission) if mission else None
    if mission_p is None or not mission_p.is_dir():
        return Result(False, f"地图任务目录不存在：{mission or '（未选择）'}")
    mpath = mission_p / MANIFEST_NAME
    if not mpath.is_file():
        return Result(False, "没有找到安装记录 _exp_install.json：当前地图没有通过本页安装 EXP 地图文件。")
    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return Result(False, f"安装记录读取失败：{exc}")
    if not isinstance(manifest, dict):
        return Result(False, "安装记录格式不正确")

    errors: list[str] = []
    lines: list[str] = ["【EXP 卸载】"]

    # 1) 坐标事件
    added_events = [str(x) for x in ((manifest.get("events") or {}).get("added") or [])]
    ep = mission_p / EVENTS_FILE
    if added_events:
        if ep.is_file():
            try:
                text, enc, nl = _read(ep)
                new_text, n_removed = _remove_events(text, set(added_events))
                if n_removed:
                    _backup_file(ep)
                    _write(ep, new_text, enc, nl)
                lines.append(f"✓ cfgeventspawns.xml：移除 {n_removed} 个安装时追加的事件"
                             + (f"（{len(added_events) - n_removed} 个已不存在）"
                                if len(added_events) - n_removed else ""))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"cfgeventspawns.xml 清理失败：{exc}")
        else:
            lines.append("· cfgeventspawns.xml 不存在，跳过事件清理")

    # 2) CE 登记块
    ce = manifest.get("ce") or {}
    if ce.get("added"):
        folder = str(ce.get("folder") or EXP_CE_DIR)
        cc = mission_p / CE_FILE
        if cc.is_file():
            try:
                text, enc, nl = _read(cc)
                doc = ce_doc.CeDoc(text)
                if doc.block(folder) is not None:
                    doc.remove_block(folder)
                    new_text = doc.render()
                    _backup_file(cc)
                    _write(cc, new_text, enc, nl)
                    lines.append(f"✓ cfgeconomycore.xml：移除 <ce folder=\"{folder}\"> 登记")
                else:
                    lines.append(f"· cfgeconomycore.xml：<ce folder=\"{folder}\"> 登记已不存在，跳过")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"cfgeconomycore.xml 清理失败：{exc}")
        else:
            lines.append("· cfgeconomycore.xml 不存在，跳过 CE 登记清理")

    # 3) 文件：删新增 / 还原被覆盖
    n_removed = n_restored = n_missing = 0
    for ent in manifest.get("files") or []:
        rel = str((ent or {}).get("rel") or "")
        if not rel:
            continue
        dest = mission_p / rel
        backup_rel = str((ent or {}).get("backup") or "")
        restored = False
        if backup_rel:
            bpath = mission_p / backup_rel
            if bpath.is_file():
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bpath, dest)
                    n_restored += 1
                    restored = True
                except OSError as exc:
                    errors.append(f"还原 {rel} 失败：{exc}")
        if restored:
            continue
        try:
            if dest.is_file():
                dest.unlink()
                n_removed += 1
            else:
                n_missing += 1
        except OSError as exc:
            errors.append(f"删除 {rel} 失败：{exc}")
    bits = [f"删除新增文件 {n_removed} 个"]
    if n_restored:
        bits.append(f"还原被覆盖文件 {n_restored} 个")
    if n_missing:
        bits.append(f"{n_missing} 个已不存在")
    lines.append("✓ 文件清理：" + " · ".join(bits))

    # 4) 清理空目录 + 备份目录
    dirs = [str(x) for x in (manifest.get("created_dirs") or [])]
    for rel in (f"{EXP_DIR}/objects", f"{EXP_DIR}/traders", EXP_DIR, EXP_CE_DIR):
        if rel not in dirs:
            dirs.append(rel)
    for rel in sorted(set(dirs), key=lambda s: s.count("/"), reverse=True):
        d = mission_p / rel
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass
    broot = mission_p / BACKUP_DIR
    if broot.is_dir():
        try:
            # 备份目录完全由安装创建（覆盖前原文件）：还原后整目录清掉
            shutil.rmtree(broot)
        except OSError:
            pass

    # 5) 删清单
    try:
        mpath.unlink()
    except OSError as exc:
        errors.append(f"删除安装记录失败：{exc}")

    lines.append("")
    if errors:
        lines.append(f"卸载未全部成功（{len(errors)} 个问题）：")
        lines.extend(f"  ✗ {e}" for e in errors)
    else:
        lines.append("卸载完成：安装时写入的文件 / CE 登记 / 坐标事件已清理；地图里原有内容未动。")
    return Result(not errors, "\n".join(lines))


# ---------------------------------------------------------------- 状态
def read_status(mission: Path | str | None) -> Status:
    """当前地图的 EXP 安装状态（看清单 + 磁盘现状）。"""
    st = Status()
    mission_p = Path(mission) if mission else None
    if mission_p is None or not mission_p.is_dir():
        return st
    mpath = mission_p / MANIFEST_NAME
    if mpath.is_file():
        try:
            raw = json.loads(mpath.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                st.installed = True
                st.manifest = raw
                st.installed_at = str(raw.get("installed_at") or "")
                st.template = str(raw.get("template") or "")
                st.n_files = len(raw.get("files") or [])
                st.n_events = len(((raw.get("events") or {}).get("added")) or [])
        except (OSError, ValueError):
            pass
    cc = mission_p / CE_FILE
    if cc.is_file():
        try:
            text, _enc, _nl = _read(cc)
            st.ce_registered = ce_doc.CeDoc(text).block(EXP_CE_DIR) is not None
        except OSError:
            pass
    return st


def describe_status(st: Status, mission: Path | str | None = None) -> str:
    """状态摘要（界面状态行 / 悬停提示用）。"""
    if st.installed:
        bits = [f"已安装（{st.installed_at or '时间未知'}）",
                f"文件 {st.n_files} 个"]
        if st.ce_registered:
            bits.append("CE 登记 expansion_ce 已写入")
        if st.n_events:
            bits.append(f"追加事件 {st.n_events} 个")
        return " · ".join(bits)
    if st.ce_registered:
        return "未通过本页安装（磁盘上已有 expansion_ce 登记）"
    return "未安装"
