"""地图 / 模组配置「备份」核心逻辑（无 Qt 依赖，可单测）。

备份直接放在配置目录里，结构统一（地图 = 地图任务目录；模组配置 = ExpansionMod 目录）：

    <配置目录>/备份/
        原版/                 改动前的原始文件（首次改动前整份留存，只存一份）
        backup.json           登记信息：原版时间、各预设、当前预设、磁盘已套用的预设
        测试1/                预设「测试1」改过的文件（相对原版有改动的才存；每个文件只留最新一份）
        测试2/
        ...

规则：
* 地图配置范围 = cfgeconomycore.xml、cfggameplay.json、cfgeventspawns.xml、cfgenvironment.xml、
  db/globals.xml、MOD_* 目录、expansion/、CE 登记的自定义目录、清单里 env/*.xml 活动区域；
  递归排除 MOD_*/_ce_backups 与 *.bak* / *.tmp 备份。
* 模组配置范围（ExpansionMod 下）= Market / Traders / Loadouts / AI / Settings；
  另含同级的 A_Profiles/VPPAdminTools（权限凭证 Permissions、ConfigurablePlugins、BanList.json、
  LogOptions.json 等，排除运行时产生的 Logging / Backups / Exports 与 *.bak）。
  VPP 文件在备份里以 ``VPPAdminTools/...`` 相对键登记，套用/还原时写回 ExpansionMod 的上级目录。
* 写配置前：把改动前的状态登记进「原版」（只存一次）；改完由界面同步进当前预设的备份文件夹。
* 「切换至当前预设」（手动）：先把磁盘现状存回它当前对应的预设 → 再把目标预设的备份套到磁盘
  （该预设没改过的文件复原「原版」，其它预设新增的文件清掉），不会串档。
* 加载预设不再自动替换磁盘配置；只有点「切换至当前预设」/ 写配置前检查 才会套用。
* 拆除全部模组链接 / 解绑当前预设：把磁盘配置复原为「原版」。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

BACKUP_DIR_NAME = "备份"
ORIGINAL_DIR_NAME = "原版"
MANIFEST_NAME = "backup.json"
INITIAL_KEY = "_initial"      # 兼容旧接口名：代表「原版」
META_NAME = "_meta.json"      # 旧版 data/snapshots 的清单文件名（迁移时用）

# 地图任务目录里纳入备份的单文件（相对地图目录）
MISSION_TRACK_FILES: tuple[str, ...] = (
    "cfgeconomycore.xml",
    "cfggameplay.json",
    "cfgeventspawns.xml",
    "cfgenvironment.xml",     # 动物 / 丧尸事件「文件的引入」写的 <file path> 与 <territory>
    "db/globals.xml",
    "_exp_install.json",      # 「EXP 安装」页的安装清单
    "BM_animal_events.json",  # 「动物事件」页的清单
    "BM_zombie_events.json",  # 「丧尸事件」页的清单
)
# 固定纳入的目录（另外所有 MOD_* 目录、cfgeconomycore.xml 登记的自定义 CE 目录也纳入）
MISSION_TRACK_DIRS: tuple[str, ...] = ("expansion",)
# 模组配置（ExpansionMod 下）纳入备份的子目录
MODCFG_TRACK_DIRS: tuple[str, ...] = ("Market", "Traders", "Loadouts", "AI", "Settings")
# 模组配置里的 VPP 管理（A_Profiles/VPPAdminTools，与 ExpansionMod 同级；VPP 页面常用所以放首页）
MODCFG_VPP_DIR = "VPPAdminTools"
# VPP 目录里跳过：运行时日志 / VPP 自带备份 / 导出（不属于配置）
MODCFG_VPP_SKIP_DIRS = {"logging", "backups", "exports"}
# 递归跳过：CE 切换备份目录
SKIP_DIR_NAMES = {"_ce_backups", BACKUP_DIR_NAME}

_CE_FOLDER_RE = re.compile(r'<ce\s+[^>]*folder\s*=\s*"([^"]+)"', re.I)
_SAFE_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _is_backup(name: str) -> bool:
    low = name.lower()
    return ".bak" in low or low.endswith(".tmp") or low.endswith(".orig")


def _existing_child_dir(parent: Path, name: str) -> Path | None:
    want = str(name).lower()
    try:
        for p in parent.iterdir():
            if p.is_dir() and p.name.lower() == want:
                return p
    except OSError:
        return None
    return None


def _ce_folders(mission: Path) -> list[str]:
    p = mission / "cfgeconomycore.xml"
    if not p.is_file():
        return []
    try:
        text = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    out: list[str] = []
    for m in _CE_FOLDER_RE.finditer(text):
        name = m.group(1).strip()
        if (not name or name.lower() == "db" or name in out
                or any(ch in name for ch in "/\\") or name in (".", "..")):
            continue
        out.append(name)
    return out


def _tracked_mission_dirs(mission: Path) -> list[Path]:
    """地图任务目录里纳入备份的顶层目录：MOD_*、expansion、CE 自定义登记目录。"""
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path | None) -> None:
        if p is not None and p.is_dir() and p.name.lower() not in seen \
                and p.name != BACKUP_DIR_NAME:
            seen.add(p.name.lower())
            out.append(p)

    try:
        for child in sorted(mission.iterdir(), key=lambda x: x.name.lower()):
            if child.is_dir() and child.name.lower().startswith("mod_"):
                add(child)
    except OSError:
        pass
    for name in MISSION_TRACK_DIRS:
        add(_existing_child_dir(mission, name))
    for name in _ce_folders(mission):
        add(_existing_child_dir(mission, name))
    return out


def _manifest_env_files(mission: Path, manifest_name: str) -> list[str]:
    """清单（如 BM_animal_events.json）里登记的活动区域文件（env/ 下）。"""
    out: list[str] = []
    try:
        data = json.loads((mission / manifest_name).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return out
    if not isinstance(data, dict):
        return out
    for b in data.get("bundles") or []:
        if not isinstance(b, dict):
            continue
        rel = str(b.get("territory_file") or "").strip().replace("\\", "/").strip("/")
        if rel and rel.lower().startswith("env/") and rel.lower().endswith(".xml") \
                and ".." not in rel.split("/"):
            if rel not in out:
                out.append(rel)
    return out


def _animal_env_files(mission: Path) -> list[str]:
    return _manifest_env_files(mission, "BM_animal_events.json")


def _zombie_env_files(mission: Path) -> list[str]:
    return _manifest_env_files(mission, "BM_zombie_events.json")


def iter_mission_files(mission: Path | None) -> dict[str, Path]:
    """地图任务目录里纳入备份的文件：{相对路径(posix): 绝对路径}。"""
    out: dict[str, Path] = {}
    if mission is None:
        return out
    mission = Path(mission)
    if not mission.is_dir():
        return out
    for rel in MISSION_TRACK_FILES:
        p = mission.joinpath(*rel.split("/"))
        if p.is_file():
            out[rel] = p
    for rel in (*_animal_env_files(mission), *_zombie_env_files(mission)):
        p = mission.joinpath(*rel.split("/"))
        if p.is_file():
            out[rel] = p
    for d in _tracked_mission_dirs(mission):
        for root, dnames, fnames in os.walk(d):
            dnames[:] = [x for x in dnames if x.lower() not in SKIP_DIR_NAMES]
            for fn in fnames:
                if _is_backup(fn):
                    continue
                fp = Path(root) / fn
                try:
                    rel = fp.relative_to(mission).as_posix()
                except ValueError:
                    continue
                out[rel] = fp
    return out


def iter_modcfg_files(exp_dir: Path | None) -> dict[str, Path]:
    """模组配置目录（ExpansionMod）里纳入备份的文件：{相对路径(posix): 绝对路径}。"""
    out: dict[str, Path] = {}
    if exp_dir is None:
        return out
    exp_dir = Path(exp_dir)
    if not exp_dir.is_dir():
        return out
    seen: set[str] = set()
    for name in MODCFG_TRACK_DIRS:
        d = _existing_child_dir(exp_dir, name)
        if d is None or d.name.lower() in seen:
            continue
        seen.add(d.name.lower())
        for root, dnames, fnames in os.walk(d):
            dnames[:] = [x for x in dnames if x.lower() not in SKIP_DIR_NAMES]
            for fn in fnames:
                if _is_backup(fn):
                    continue
                fp = Path(root) / fn
                try:
                    rel = fp.relative_to(exp_dir).as_posix()
                except ValueError:
                    continue
                out[rel] = fp
    # VPP 管理（A_Profiles/VPPAdminTools）跟随模组配置一起备份：权限凭证 / 插件配置 / 封禁名单等
    vpp = _existing_child_dir(exp_dir.parent, MODCFG_VPP_DIR)
    if vpp is not None:
        for root, dnames, fnames in os.walk(vpp):
            top = Path(root) == vpp
            dnames[:] = [x for x in dnames
                         if x.lower() not in SKIP_DIR_NAMES
                         and not (top and x.lower() in MODCFG_VPP_SKIP_DIRS)]
            for fn in fnames:
                if _is_backup(fn):
                    continue
                fp = Path(root) / fn
                try:
                    rel = f"{MODCFG_VPP_DIR}/{fp.relative_to(vpp).as_posix()}"
                except ValueError:
                    continue
                out[rel] = fp
    return out


def _live_target(config_root: Path, kind: str, rel: str) -> Path:
    """备份相对键 → 磁盘真实路径。

    模组配置里 ``VPPAdminTools/...`` 的真实位置是 ExpansionMod 的上级目录（A_Profiles），
    其余键都在配置根目录下。
    """
    parts = rel.split("/")
    if kind == "modcfg" and parts and parts[0].lower() == MODCFG_VPP_DIR.lower():
        return config_root.parent.joinpath(*parts)
    return config_root.joinpath(*parts)


def _tracked(root: Path, kind: str) -> dict[str, Path]:
    return iter_mission_files(root) if kind == "map" else iter_modcfg_files(root)


# ---------------------------------------------------------------- 基础工具
def _iter_snapshot_files(snap_dir: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not snap_dir.is_dir():
        return out
    for root, dnames, fnames in os.walk(snap_dir):
        dnames[:] = [x for x in dnames if x.lower() not in SKIP_DIR_NAMES]
        for fn in fnames:
            if fn == META_NAME:
                continue
            fp = Path(root) / fn
            try:
                rel = fp.relative_to(snap_dir).as_posix()
            except ValueError:
                continue
            out[rel] = fp
    return out


def _reset_dir(d: Path) -> None:
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True, exist_ok=True)


def _copy_files(files: dict[str, Path], dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for rel, src in files.items():
        target = dest.joinpath(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)


def _prune_empty_dirs(d: Path) -> None:
    """删掉目录下的空子目录（含 d 以下的层级；d 本身保留）。"""
    if not d.is_dir():
        return
    for child in list(d.iterdir()):
        if child.is_dir():
            _prune_empty_dirs(child)
            try:
                if not any(child.iterdir()):
                    child.rmdir()
            except OSError:
                pass


def _md5(p: Path) -> str:
    h = hashlib.md5()
    try:
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def diff_files(base_files: dict[str, Path] | None, current_files: dict[str, Path]) -> dict:
    """两份「相对路径 → 文件」映射的差异：{added, modified, removed, count, base_missing}。"""
    res = {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": False}
    if base_files is None:
        res["base_missing"] = True
        return res
    snap = {k.lower(): (k, v) for k, v in base_files.items()}
    cur = {k.lower(): (k, v) for k, v in current_files.items()}
    added = sorted(cur[k][0] for k in cur if k not in snap)
    removed = sorted(snap[k][0] for k in snap if k not in cur)
    modified = sorted(cur[k][0] for k in cur
                      if k in snap and _md5(snap[k][1]) != _md5(cur[k][1]))
    res.update(added=added, modified=modified, removed=removed,
               count=len(added) + len(modified) + len(removed))
    return res


def diff_text(diff: dict, limit: int = 12) -> str:
    """把 diff_files 结果整理成几行说明（用于 tooltip / 日志）。"""
    if diff.get("base_missing"):
        return "（还没有原版备份）"
    if not diff.get("count"):
        return "与原版一致（无改动）"
    lines: list[str] = []
    for tag, key in (("修改", "modified"), ("新增", "added"), ("删除", "removed")):
        items = diff.get(key) or []
        if not items:
            continue
        shown = "、".join(items[:limit])
        more = f" 等 {len(items)} 个" if len(items) > limit else ""
        lines.append(f"{tag} {len(items)}：{shown}{more}")
    return "\n".join(lines)


def diff_snapshots(base_dir: Path | None, target_dir: Path | None) -> dict:
    """两份目录的差异（兼容旧接口）。"""
    res = {"added": [], "modified": [], "removed": [], "count": 0,
           "base_missing": False, "target_missing": False}
    if base_dir is None or not Path(base_dir).is_dir():
        res["base_missing"] = True
        return res
    if target_dir is None or not Path(target_dir).is_dir():
        res["target_missing"] = True
        return res
    base = _iter_snapshot_files(Path(base_dir))
    targ = _iter_snapshot_files(Path(target_dir))
    d = diff_files(base, targ)
    res.update(added=d["added"], modified=d["modified"], removed=d["removed"], count=d["count"])
    return res


# ---------------------------------------------------------------- 备份目录结构
def backup_root(config_root: Path) -> Path:
    """配置目录里的 备份/ 文件夹。"""
    return Path(config_root) / BACKUP_DIR_NAME


def original_dir(config_root: Path) -> Path:
    return backup_root(config_root) / ORIGINAL_DIR_NAME


def manifest_path(config_root: Path) -> Path:
    return backup_root(config_root) / MANIFEST_NAME


def _default_manifest(kind: str) -> dict:
    return {
        "version": 2, "kind": kind,
        "original": {"saved_at": "", "files": []},
        "presets": {},
        "active_preset": "",     # 当前绑定 / 选中的预设（界面「当前绑定预设」）
        "applied_preset": "",    # 磁盘上的配置当前对应的预设
        "updated_at": "",
    }


def load_manifest(config_root: Path, kind: str) -> dict:
    base = _default_manifest(kind)
    p = manifest_path(config_root)
    try:
        if p.is_file():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                orig = raw.get("original")
                if isinstance(orig, dict):
                    base["original"] = {
                        "saved_at": str(orig.get("saved_at") or ""),
                        "files": [str(x) for x in (orig.get("files") or [])],
                    }
                pres = raw.get("presets")
                if isinstance(pres, dict):
                    for name, e in pres.items():
                        if isinstance(e, dict):
                            base["presets"][str(name)] = {
                                "dir": str(e.get("dir") or ""),
                                "bound_at": str(e.get("bound_at") or ""),
                                "updated_at": str(e.get("updated_at") or ""),
                                "files": [str(x) for x in (e.get("files") or [])],
                                "added": [str(x) for x in (e.get("added") or [])],
                                "modified": [str(x) for x in (e.get("modified") or [])],
                                "deleted": [str(x) for x in (e.get("deleted") or [])],
                            }
                base["kind"] = str(raw.get("kind") or kind)
                base["active_preset"] = str(raw.get("active_preset") or "")
                base["applied_preset"] = str(raw.get("applied_preset") or "")
                base["updated_at"] = str(raw.get("updated_at") or "")
    except Exception:  # noqa: BLE001
        pass
    return base


def save_manifest(config_root: Path, manifest: dict) -> None:
    root = backup_root(config_root)
    root.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = _now()
    p = manifest_path(config_root)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _preset_dirname(preset: str, manifest: dict) -> str:
    """预设文件夹名：用预设名本身（只替换非法字符），重名时加后缀。"""
    for name, e in (manifest.get("presets") or {}).items():
        if name == preset and e.get("dir"):
            return str(e["dir"])
    base = _SAFE_RE.sub("_", str(preset or "").strip()).rstrip(" .") or "unnamed"
    base = base[:48]
    if base in (ORIGINAL_DIR_NAME, MANIFEST_NAME) or base.lower() in (ORIGINAL_DIR_NAME, "backup.json"):
        base += "_预设"
    used = {str(e.get("dir") or "").lower()
            for n, e in (manifest.get("presets") or {}).items() if n != preset}
    cand, i = base, 2
    while cand.lower() in used:
        cand = f"{base}_{i}"
        i += 1
    return cand


def preset_dir(config_root: Path, manifest: dict, preset: str) -> Path | None:
    e = (manifest.get("presets") or {}).get(preset)
    if not e or not e.get("dir"):
        return None
    return backup_root(config_root) / e["dir"]


def _register_preset(config_root: Path, manifest: dict, preset: str) -> dict:
    presets = manifest.setdefault("presets", {})
    entry = presets.get(preset)
    if entry is None:
        entry = {"dir": _preset_dirname(preset, manifest), "bound_at": _now(), "updated_at": "",
                 "files": [], "added": [], "modified": [], "deleted": []}
        presets[preset] = entry
    (backup_root(config_root) / entry["dir"]).mkdir(parents=True, exist_ok=True)
    return entry


def _ensure_original(config_root: Path, kind: str, manifest: dict,
                     files: dict[str, Path] | None = None) -> int:
    """首次记录「原版」：把改动前的当前文件整份复制进 备份/原版/（只做一次）。返回文件数，0=已有。"""
    orig = manifest.setdefault("original", {"saved_at": "", "files": []})
    if orig.get("saved_at"):
        return 0
    files = files if files is not None else _tracked(config_root, kind)
    od = original_dir(config_root)
    _reset_dir(od)
    _copy_files(files, od)
    manifest["original"] = {"saved_at": _now(), "files": sorted(files.keys())}
    return len(files)


def _changed_vs_original(config_root: Path, manifest: dict,
                         files: dict[str, Path]) -> tuple[list[str], list[str], list[str], list[str]]:
    """当前文件相对「原版」的改动：(changed, added, modified, deleted)。"""
    orig_files = list((manifest.get("original") or {}).get("files") or [])
    orig_low = {r.lower(): r for r in orig_files}
    cur = {r.lower(): (r, p) for r, p in files.items()}
    od = original_dir(config_root)
    added: list[str] = []
    modified: list[str] = []
    changed: list[str] = []
    for low, (rel, p) in cur.items():
        if low not in orig_low:
            added.append(rel)
            changed.append(rel)
            continue
        op = od.joinpath(*orig_low[low].split("/"))
        if not op.is_file() or _md5(op) != _md5(p):
            modified.append(rel)
            changed.append(rel)
    deleted = sorted(orig_low[low] for low in orig_low if low not in cur)
    return sorted(changed), sorted(added), sorted(modified), deleted


def _sync_preset(config_root: Path, kind: str, preset: str, manifest: dict,
                 files: dict[str, Path] | None = None) -> tuple[int, bool]:
    """把当前状态记入 备份/<预设>/：只存相对原版有改动的文件，每个文件只留最新一份。"""
    preset = str(preset or "").strip()
    if not preset:
        return 0, False
    files = files if files is not None else _tracked(config_root, kind)
    if not (manifest.get("original") or {}).get("saved_at"):
        _ensure_original(config_root, kind, manifest, files)
    changed, added, modified, deleted = _changed_vs_original(config_root, manifest, files)
    old = (manifest.get("presets") or {}).get(preset) or {}
    entry = {
        "dir": old.get("dir") or _preset_dirname(preset, manifest),
        "bound_at": old.get("bound_at") or _now(),
        "updated_at": old.get("updated_at") or "",
        "files": sorted(changed), "added": added, "modified": modified, "deleted": deleted,
    }
    dirty = (sorted(old.get("files") or []) != entry["files"]
             or sorted(old.get("added") or []) != added
             or sorted(old.get("modified") or []) != modified
             or sorted(old.get("deleted") or []) != deleted
             or not old.get("updated_at"))
    pdir = backup_root(config_root) / entry["dir"]
    pdir.mkdir(parents=True, exist_ok=True)
    # 清理不再属于该预设的旧备份文件（同一文件只留最新一份）
    keep_low = {r.lower() for r in changed}
    for rel, fp in list(_iter_snapshot_files(pdir).items()):
        if rel.lower() not in keep_low:
            try:
                fp.unlink()
            except OSError:
                pass
    _prune_empty_dirs(pdir)
    for rel in changed:
        src = files[rel]
        dst = pdir.joinpath(*rel.split("/"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.is_file() or _md5(dst) != _md5(src):
            shutil.copy2(src, dst)
            dirty = True
    if dirty:
        entry["updated_at"] = _now()
    manifest.setdefault("presets", {})[preset] = entry
    return len(changed), dirty


def _expected_view(config_root: Path, manifest: dict, key: str) -> dict[str, Path] | None:
    """某档（原版 / 预设）套用后磁盘应有的文件视图：{rel: 备份里的源文件}。"""
    orig_files = list((manifest.get("original") or {}).get("files") or [])
    od = original_dir(config_root)
    if key == INITIAL_KEY:
        view: dict[str, Path] = {}
        for rel in orig_files:
            p = od.joinpath(*rel.split("/"))
            if p.is_file():
                view[rel] = p
        return view
    entry = (manifest.get("presets") or {}).get(key)
    if entry is None:
        return None
    pdir = backup_root(config_root) / entry["dir"]
    pfiles_low = {r.lower(): r for r in (entry.get("files") or [])}
    del_low = {r.lower() for r in (entry.get("deleted") or [])}
    orig_low = {r.lower(): r for r in orig_files}
    view = {}
    for rel in orig_files:
        low = rel.lower()
        if low in del_low:
            continue
        src = pdir.joinpath(*rel.split("/")) if low in pfiles_low else od.joinpath(*rel.split("/"))
        if src.is_file():
            view[rel] = src
    for rel in (entry.get("files") or []):
        if rel.lower() in orig_low:
            continue
        src = pdir.joinpath(*rel.split("/"))
        if src.is_file():
            view[rel] = src
    return view


def _apply_preset_files(config_root: Path, kind: str, preset: str, manifest: dict) -> int:
    """把 备份/<预设>/ 套到配置目录：改过的用备份、没改的复原原版、其它预设新增的清掉。"""
    entry = (manifest.get("presets") or {}).get(preset)
    if entry is None:
        return -1
    od = original_dir(config_root)
    pdir = backup_root(config_root) / entry["dir"]
    orig_files = list((manifest.get("original") or {}).get("files") or [])
    orig_low = {r.lower(): r for r in orig_files}
    pfiles = list(entry.get("files") or [])
    pfiles_low = {r.lower(): r for r in pfiles}
    pdel_low = {r.lower() for r in (entry.get("deleted") or [])}
    written = 0

    def _copy(src: Path, rel: str) -> None:
        nonlocal written
        target = _live_target(config_root, kind, rel)
        if not src.is_file():
            return
        if target.is_file() and _md5(target) == _md5(src):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        written += 1

    def _remove(rel: str) -> None:
        nonlocal written
        target = _live_target(config_root, kind, rel)
        if target.is_file():
            try:
                target.unlink()
                written += 1
            except OSError:
                pass

    # 1) 原版文件：被该预设删掉的 → 删除；改过的 → 用预设备份；其余 → 复原原版
    for rel in orig_files:
        low = rel.lower()
        if low in pdel_low:
            _remove(rel)
        elif low in pfiles_low:
            _copy(pdir.joinpath(*rel.split("/")), rel)
        else:
            _copy(od.joinpath(*rel.split("/")), rel)
    # 2) 该预设新增的文件（原版没有）
    for rel in pfiles:
        if rel.lower() in orig_low:
            continue
        _copy(pdir.joinpath(*rel.split("/")), rel)
    # 3) 其它预设新增 / 删过、该预设没有的文件：清掉，避免串档
    for other, e in (manifest.get("presets") or {}).items():
        if other == preset:
            continue
        for rel in list(e.get("files") or []) + list(e.get("deleted") or []):
            low = rel.lower()
            if low in orig_low or low in pfiles_low or low in pdel_low:
                continue
            _remove(rel)
    manifest["applied_preset"] = preset
    return written


def _restore_original_files(config_root: Path, kind: str, manifest: dict) -> int:
    """把「原版」复原到配置目录，并清掉各预设备份新增出来的文件。"""
    orig_files = list((manifest.get("original") or {}).get("files") or [])
    od = original_dir(config_root)
    orig_low = {r.lower() for r in orig_files}
    written = 0
    for rel in orig_files:
        src = od.joinpath(*rel.split("/"))
        if not src.is_file():
            continue
        target = _live_target(config_root, kind, rel)
        if target.is_file() and _md5(target) == _md5(src):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        written += 1
    for _other, e in (manifest.get("presets") or {}).items():
        for rel in list(e.get("files") or []) + list(e.get("deleted") or []):
            if rel.lower() in orig_low:
                continue
            target = _live_target(config_root, kind, rel)
            if target.is_file():
                try:
                    target.unlink()
                    written += 1
                except OSError:
                    pass
    manifest["applied_preset"] = ""
    return written


# ---------------------------------------------------------------- 写前备份登记 + .bak 统一收编
# 目录 → (配置根目录, 类型, 该目录对应的磁盘基目录, 备份相对键前缀)
_CONFIG_ROOTS: dict[str, tuple[Path, str, Path, str]] = {}


def register_config_roots(mission: Path | None = None, exp_dir: Path | None = None,
                          vpp_dir: Path | None = None) -> None:
    """登记当前生效的配置目录（地图任务目录 / ExpansionMod / VPPAdminTools），供写前备份找归属。"""
    def _add(folder, kind: str, config_root: Path | None = None) -> None:
        if folder is None:
            return
        try:
            folder = Path(folder)
        except (TypeError, ValueError):
            return
        if folder.is_dir():
            _CONFIG_ROOTS[os.path.normcase(str(folder))] = (
                Path(config_root) if config_root is not None else folder, kind, folder, "")

    _add(mission, "map")
    _add(exp_dir, "modcfg")
    if exp_dir is not None:
        try:
            exp_path = Path(exp_dir)
        except (TypeError, ValueError):
            exp_path = None
        if exp_path is not None:
            vpp = Path(vpp_dir) if vpp_dir is not None else (exp_path.parent / MODCFG_VPP_DIR)
            if vpp.is_dir():
                # 同一份模组配置清单（root=ExpansionMod）；磁盘基目录是 VPPAdminTools，键前缀 VPPAdminTools/
                _CONFIG_ROOTS[os.path.normcase(str(vpp))] = (
                    exp_path, "modcfg", vpp, MODCFG_VPP_DIR)


def clear_config_roots() -> None:
    _CONFIG_ROOTS.clear()


def _find_config_entry(path: Path) -> tuple[Path, str, Path, str] | None:
    if not _CONFIG_ROOTS:
        return None
    try:
        p = Path(path)
    except (TypeError, ValueError):
        return None
    for parent in (p.parent, *p.parent.parents):
        hit = _CONFIG_ROOTS.get(os.path.normcase(str(parent)))
        if hit is not None:
            return hit
    return None


def find_config_root(path: Path) -> tuple[Path, str] | None:
    """从文件路径往上找：属于哪个已登记的配置目录（返回 (根目录, 类型)）。"""
    hit = _find_config_entry(path)
    return (hit[0], hit[1]) if hit is not None else None


def capture_original_for_path(path: Path) -> bool:
    """在改动任何配置之前调用：把已登记配置目录的当前状态整份记为「原版」。

    即使目标配置 ``path`` 本身还不存在（如首次导入时才新建 cfgeconomycore.xml）也能登记，
    从而避免同一次操作里先写了别的文件、后来才登记原版而把新写的文件算进「原版」。
    返回 True 表示本次新登记了原版；已登记 / 不在配置目录内返回 False。
    """
    hit = find_config_root(path)
    if hit is None:
        return False
    root, kind = hit
    manifest = load_manifest(root, kind)
    if (manifest.get("original") or {}).get("saved_at"):
        return False
    files = _tracked(root, kind)
    _ensure_original(root, kind, manifest, files)
    save_manifest(root, manifest)
    return True


def snapshot_before_write(path: Path, tag: str = "") -> "Path | None":
    """写配置文件前调用：把改动前状态收进配置目录的 备份/（原版只存一次，不散落 .bak）。

    * 文件在已登记的配置目录内且属于跟踪范围 → 首次改动前把当前配置整份记为「原版」；
      返回 None（不生成旁路 .bak）。
    * 其它情况（serverDZ.cfg 等非配置目录文件 / 目录尚未登记 / 单测环境）→ 沿用旧行为：
      在文件旁留 ``<名称>.bak`` 或 ``<名称>.bak_<tag>``，返回该备份路径。
    """
    path = Path(path)
    entry = _find_config_entry(path)
    if entry is not None:
        root, kind, base, prefix = entry
        try:
            files = _tracked(root, kind)
            rel = path.relative_to(base).as_posix()
            if prefix:
                rel = f"{prefix}/{rel}"
            rel = rel.lower()
        except Exception:  # noqa: BLE001
            files, rel = {}, ""
        if rel and any(k.lower() == rel for k in files):
            manifest = load_manifest(root, kind)
            if not (manifest.get("original") or {}).get("saved_at"):
                _ensure_original(root, kind, manifest, files)
                save_manifest(root, manifest)
            return None
    if not path.is_file():
        return None
    name = path.name + (f".bak_{tag}" if tag else ".bak")
    bak = path.with_name(name)
    if bak.exists() and tag:
        n = 2
        while bak.exists():
            bak = path.with_name(f"{path.name}.bak_{tag}_{n}")
            n += 1
    try:
        if not bak.exists():
            shutil.copy2(path, bak)
    except OSError:
        return None
    return bak


# ---------------------------------------------------------------- 切换结果
@dataclass
class SwitchResult:
    ok: bool = True
    needs_confirm: bool = False   # 预设尚未绑定到该地图，需要界面弹窗询问
    bound: bool = False           # 本次是否新绑定
    lines: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class SnapshotStore:
    """配置目录 备份/ 的读写、预设备份登记与手动切换。"""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self._resolver = None   # fn(map_name) -> (mission|None, exp_dir|None)
        self._maps_fn = None    # fn() -> list[str]

    # ---------- 路径解析 ----------
    def set_resolver(self, fn) -> None:
        """注入路径解析：fn(map_name) -> (mission, exp_dir)；map_name 可为空（只要 exp_dir）。"""
        self._resolver = fn

    def set_maps_provider(self, fn) -> None:
        """注入地图列表（解绑时判断预设是否还绑定在其它地图上）。"""
        self._maps_fn = fn

    def _paths(self, map_name: str = "") -> tuple[Path | None, Path | None]:
        if self._resolver is None:
            return None, None
        try:
            mission, exp = self._resolver(str(map_name or ""))
        except Exception:  # noqa: BLE001
            return None, None
        m = Path(mission) if mission else None
        e = Path(exp) if exp else None
        if m is not None and not m.is_dir():
            m = None
        if e is not None and not e.is_dir():
            e = None
        return m, e

    def _map_root(self, map_name: str, mission: Path | None = None) -> Path | None:
        if mission is not None:
            p = Path(mission)
            return p if p.is_dir() else None
        return self._paths(map_name)[0]

    def _exp_root(self, exp_dir: Path | None = None, map_name: str = "") -> Path | None:
        if exp_dir is not None:
            p = Path(exp_dir)
            return p if p.is_dir() else None
        return self._paths(map_name)[1]

    def _map_manifest(self, map_name: str, mission: Path | None = None) -> tuple[dict | None, Path | None]:
        root = self._map_root(map_name, mission)
        if root is None:
            return None, None
        return load_manifest(root, "map"), root

    def _mod_manifest(self, exp_dir: Path | None = None, map_name: str = "") -> tuple[dict | None, Path | None]:
        root = self._exp_root(exp_dir, map_name)
        if root is None:
            return None, None
        return load_manifest(root, "modcfg"), root

    # ---------- 查询（地图配置） ----------
    def has_initial(self, map_name: str, mission: Path | None = None) -> bool:
        m, _ = self._map_manifest(map_name, mission)
        return bool(m and (m.get("original") or {}).get("saved_at"))

    def has_preset(self, map_name: str, preset: str, mission: Path | None = None) -> bool:
        if not preset:
            return False
        m, _ = self._map_manifest(map_name, mission)
        return bool(m and preset in (m.get("presets") or {}))

    def bound_presets(self, map_name: str, mission: Path | None = None) -> list[str]:
        m, _ = self._map_manifest(map_name, mission)
        if not m:
            return []
        return sorted((m.get("presets") or {}).keys(), key=str.casefold)

    def active_preset(self, map_name: str, mission: Path | None = None) -> str:
        m, _ = self._map_manifest(map_name, mission)
        return str((m or {}).get("active_preset") or "")

    def applied_preset(self, map_name: str, mission: Path | None = None) -> str:
        m, _ = self._map_manifest(map_name, mission)
        return str((m or {}).get("applied_preset") or "")

    def preset_entry(self, map_name: str, preset: str, mission: Path | None = None) -> dict:
        m, _ = self._map_manifest(map_name, mission)
        return dict(((m or {}).get("presets") or {}).get(preset) or {})

    def meta(self, map_name: str, key: str, mission: Path | None = None) -> dict:
        m, _ = self._map_manifest(map_name, mission)
        if not m:
            return {}
        if key == INITIAL_KEY:
            o = m.get("original") or {}
            if not o.get("saved_at"):
                return {}
            return {"key": INITIAL_KEY, "saved_at": o.get("saved_at", ""),
                    "files": list(o.get("files") or [])}
        e = (m.get("presets") or {}).get(key)
        if not e:
            return {}
        changed = sorted(list(e.get("files") or []) + list(e.get("deleted") or []))
        return {"key": key, "saved_at": e.get("updated_at") or e.get("bound_at") or "",
                "bound_at": e.get("bound_at", ""), "updated_at": e.get("updated_at", ""),
                "files": changed}

    # ---------- 查询（模组配置） ----------
    def modcfg_has_initial(self, exp_dir: Path | None = None) -> bool:
        m, _ = self._mod_manifest(exp_dir)
        return bool(m and (m.get("original") or {}).get("saved_at"))

    def modcfg_has_preset(self, preset: str, exp_dir: Path | None = None) -> bool:
        if not preset:
            return False
        m, _ = self._mod_manifest(exp_dir)
        return bool(m and preset in (m.get("presets") or {}))

    def modcfg_bound_presets(self, exp_dir: Path | None = None) -> list[str]:
        m, _ = self._mod_manifest(exp_dir)
        if not m:
            return []
        return sorted((m.get("presets") or {}).keys(), key=str.casefold)

    def modcfg_active(self, exp_dir: Path | None = None) -> str:
        m, _ = self._mod_manifest(exp_dir)
        return str((m or {}).get("active_preset") or "")

    def modcfg_applied(self, exp_dir: Path | None = None) -> str:
        m, _ = self._mod_manifest(exp_dir)
        return str((m or {}).get("applied_preset") or "")

    def modcfg_entry(self, preset: str, exp_dir: Path | None = None) -> dict:
        m, _ = self._mod_manifest(exp_dir)
        return dict(((m or {}).get("presets") or {}).get(preset) or {})

    def modcfg_meta(self, preset: str, exp_dir: Path | None = None) -> dict:
        m, _ = self._mod_manifest(exp_dir)
        if not m:
            return {}
        if preset == INITIAL_KEY:
            o = m.get("original") or {}
            if not o.get("saved_at"):
                return {}
            return {"key": INITIAL_KEY, "saved_at": o.get("saved_at", ""),
                    "files": list(o.get("files") or [])}
        e = (m.get("presets") or {}).get(preset)
        if not e:
            return {}
        changed = sorted(list(e.get("files") or []) + list(e.get("deleted") or []))
        return {"key": preset, "saved_at": e.get("updated_at") or e.get("bound_at") or "",
                "bound_at": e.get("bound_at", ""), "updated_at": e.get("updated_at", ""),
                "files": changed}

    # ---------- 保存 / 还原（测试与底层调用） ----------
    def save_map(self, map_name: str, mission: Path | None, key: str, *,
                 exp_dir: Path | None = None) -> int:
        mission = Path(mission) if mission is not None else None
        if mission is None or not mission.is_dir():
            return 0
        manifest = load_manifest(mission, "map")
        if key == INITIAL_KEY:
            files = iter_mission_files(mission)
            _reset_dir(original_dir(mission))
            _copy_files(files, original_dir(mission))
            manifest["original"] = {"saved_at": _now(), "files": sorted(files.keys())}
            save_manifest(mission, manifest)
            return len(files)
        files = iter_mission_files(mission)
        n, _dirty = _sync_preset(mission, "map", key, manifest, files)
        save_manifest(mission, manifest)
        return n

    def restore_map(self, map_name: str, mission: Path | None, key: str, *,
                    exp_dir: Path | None = None) -> int:
        if mission is None or not Path(mission).is_dir():
            return -1
        mission = Path(mission)
        manifest = load_manifest(mission, "map")
        if key == INITIAL_KEY:
            if not (manifest.get("original") or {}).get("saved_at"):
                return -1
            n = _restore_original_files(mission, "map", manifest)
            save_manifest(mission, manifest)
            return n
        if key not in (manifest.get("presets") or {}):
            return -1
        n = _apply_preset_files(mission, "map", key, manifest)
        manifest["active_preset"] = key
        save_manifest(mission, manifest)
        return max(n, 0)

    def save_modcfg(self, key: str, exp_dir: Path | None) -> int:
        root = self._exp_root(exp_dir)
        if root is None:
            return 0
        manifest = load_manifest(root, "modcfg")
        if key == INITIAL_KEY:
            files = iter_modcfg_files(root)
            _reset_dir(original_dir(root))
            _copy_files(files, original_dir(root))
            manifest["original"] = {"saved_at": _now(), "files": sorted(files.keys())}
            save_manifest(root, manifest)
            return len(files)
        files = iter_modcfg_files(root)
        n, _dirty = _sync_preset(root, "modcfg", key, manifest, files)
        save_manifest(root, manifest)
        return n

    def restore_modcfg(self, key: str, exp_dir: Path | None) -> int:
        root = self._exp_root(exp_dir)
        if root is None:
            return -1
        manifest = load_manifest(root, "modcfg")
        if key == INITIAL_KEY:
            if not (manifest.get("original") or {}).get("saved_at"):
                return -1
            n = _restore_original_files(root, "modcfg", manifest)
            save_manifest(root, manifest)
            return n
        if key not in (manifest.get("presets") or {}):
            return -1
        n = _apply_preset_files(root, "modcfg", key, manifest)
        manifest["active_preset"] = key
        save_manifest(root, manifest)
        return max(n, 0)

    # ---------- 登记原版 / 同步当前预设备份 ----------
    def capture_original(self, map_name: str, mission: Path | None,
                         exp_dir: Path | None = None) -> list[str]:
        """写配置前调用：两个配置目录首次出现时把当时状态记为「原版」。"""
        lines: list[str] = []
        mroot = self._map_root(map_name, mission)
        if mroot is not None:
            man = load_manifest(mroot, "map")
            if not (man.get("original") or {}).get("saved_at"):
                n = _ensure_original(mroot, "map", man)
                save_manifest(mroot, man)
                lines.append(f"已把地图「{map_name}」改动前的配置存为原版备份："
                             f"{backup_root(mroot) / ORIGINAL_DIR_NAME}（{n} 个文件，只存一份）")
        eroot = self._exp_root(exp_dir, map_name)
        if eroot is not None:
            man = load_manifest(eroot, "modcfg")
            if not (man.get("original") or {}).get("saved_at"):
                n = _ensure_original(eroot, "modcfg", man)
                save_manifest(eroot, man)
                lines.append(f"已把模组配置改动前的状态存为原版备份："
                             f"{backup_root(eroot) / ORIGINAL_DIR_NAME}（{n} 个文件，只存一份）")
        return lines

    def sync_active(self, map_name: str, mission: Path | None,
                    exp_dir: Path | None = None) -> list[str]:
        """写配置后调用：把磁盘现状同步进「磁盘当前对应的预设」的备份文件夹。"""
        lines: list[str] = []
        mroot = self._map_root(map_name, mission)
        if mroot is not None:
            man = load_manifest(mroot, "map")
            applied = str(man.get("applied_preset") or "")
            if applied and applied in (man.get("presets") or {}) \
                    and (man.get("original") or {}).get("saved_at"):
                n, dirty = _sync_preset(mroot, "map", applied, man)
                if dirty:
                    save_manifest(mroot, man)
                    lines.append(f"预设「{applied}」的地图配置备份已更新（{n} 个改动文件 → "
                                 f"{backup_root(mroot) / man['presets'][applied]['dir']}）")
        eroot = self._exp_root(exp_dir, map_name)
        if eroot is not None:
            man = load_manifest(eroot, "modcfg")
            applied = str(man.get("applied_preset") or "")
            if applied and applied in (man.get("presets") or {}) \
                    and (man.get("original") or {}).get("saved_at"):
                n, dirty = _sync_preset(eroot, "modcfg", applied, man)
                if dirty:
                    save_manifest(eroot, man)
                    lines.append(f"预设「{applied}」的模组配置备份已更新（{n} 个改动文件 → "
                                 f"{backup_root(eroot) / man['presets'][applied]['dir']}）")
        return lines

    # ---------- 绑定 / 选择预设（只登记，不动磁盘配置文件） ----------
    def activate(self, map_name: str, mission: Path | None, preset: str,
                 exp_dir: Path | None = None, *, bind: bool | None = None) -> SwitchResult:
        """把预设绑定到地图并设为「当前绑定预设」。只登记与记录原版，不替换磁盘配置。"""
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        preset = str(preset or "").strip()
        if not map_name or not preset:
            res.ok = False
            res.errors.append("缺少地图名或预设名")
            return res
        mission = self._map_root(map_name, mission)
        if mission is None:
            res.ok = False
            res.errors.append(f"地图「{map_name}」任务目录不存在，无法建立备份")
            return res
        exp = self._exp_root(exp_dir, map_name)
        manifest = load_manifest(mission, "map")
        bound = preset in (manifest.get("presets") or {})
        if not bound and bind is None:
            res.needs_confirm = True
            return res
        if not bound and not bind:
            res.lines.append(f"未把预设「{preset}」绑定到地图「{map_name}」：地图配置保持现状")
            return res
        if not (manifest.get("original") or {}).get("saved_at"):
            n0 = _ensure_original(mission, "map", manifest)
            res.lines.append(f"已把地图「{map_name}」当前配置存为原版备份（{n0} 个文件 → 备份/原版/）")
        if not bound:
            _register_preset(mission, manifest, preset)
            res.bound = True
            res.lines.append(f"已把预设「{preset}」绑定到地图「{map_name}」（备份/{preset}/，初始与原版一致）")
        manifest["active_preset"] = preset
        save_manifest(mission, manifest)
        if exp is not None:
            mm = load_manifest(exp, "modcfg")
            if not (mm.get("original") or {}).get("saved_at"):
                _ensure_original(exp, "modcfg", mm)
                res.lines.append("已把模组配置当前状态存为原版备份（备份/原版/）")
            if preset not in (mm.get("presets") or {}):
                _register_preset(exp, mm, preset)
            mm["active_preset"] = preset
            save_manifest(exp, mm)
        res.lines.append("配置文件未自动替换：需要把磁盘配置切到该预设的备份时，点配置页顶部「切换至当前预设」")
        return res

    def prepare_for_preset(self, map_name: str, mission: Path | None, preset: str,
                           exp_dir: Path | None = None) -> SwitchResult:
        """加载/挂载预设时调用（不弹窗、不绑定、不替换磁盘配置）：只更新当前绑定预设并记录原版。"""
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        preset = str(preset or "").strip()
        mission = self._map_root(map_name, mission) if map_name else None
        if mission is None or not preset:
            return res
        exp = self._exp_root(exp_dir, map_name)
        manifest = load_manifest(mission, "map")
        if not (manifest.get("original") or {}).get("saved_at"):
            _ensure_original(mission, "map", manifest)
            save_manifest(mission, manifest)
        bound = preset in (manifest.get("presets") or {})
        manifest["active_preset"] = preset if bound else ""
        save_manifest(mission, manifest)
        if exp is not None:
            mm = load_manifest(exp, "modcfg")
            if not (mm.get("original") or {}).get("saved_at"):
                n = _ensure_original(exp, "modcfg", mm)
                res.lines.append(f"已把模组配置当前状态存为原版备份（{n} 个文件 → 备份/原版/）")
            if bound and preset not in (mm.get("presets") or {}):
                # 绑定时模组配置目录还不存在（如 ExpansionMod 由服务端首次启动才生成）→ 补登记
                _register_preset(exp, mm, preset)
                m_applied0 = str(mm.get("applied_preset") or "")
                if m_applied0 in ("", preset):
                    _sync_preset(exp, "modcfg", preset, mm)
                    mm["applied_preset"] = preset
                res.lines.append(f"已把预设「{preset}」补登记进模组配置备份（备份/{preset}/）")
            mm["active_preset"] = preset if preset in (mm.get("presets") or {}) else ""
            save_manifest(exp, mm)
        if bound:
            applied = str(manifest.get("applied_preset") or "")
            if applied == preset:
                res.lines.append(f"预设「{preset}」已是地图「{map_name}」当前绑定的预设（磁盘配置已对应它）")
            else:
                res.lines.append(
                    f"预设「{preset}」已是地图「{map_name}」当前绑定的预设；"
                    "磁盘配置不会自动替换，需要时点配置页顶部「切换至当前预设」")
        else:
            res.lines.append(
                f"预设「{preset}」尚未绑定到地图「{map_name}」：不自动替换配置，"
                "修改地图/模组配置时会自动登记原版备份并绑定")
        return res

    def sync_modcfg_binding(self, map_name: str, mission: Path | None,
                            exp_dir: Path | None = None) -> list[str]:
        """自愈：地图配置已绑定并激活某个预设，但模组配置还没登记这个预设。

        典型场景：绑定地图预设时 ExpansionMod 目录还不存在（服务端首次启动才生成），
        模组配置侧整段登记被跳过；之后目录出现也只补记了原版、没补预设 → 地图配置显示
        已绑定、模组配置显示未绑定。这里把预设补登记进模组配置备份并同步「当前绑定预设」。
        没变化不写盘、不记日志。
        """
        lines: list[str] = []
        mroot = self._map_root(map_name, mission)
        if mroot is None:
            return lines
        man = load_manifest(mroot, "map")
        active = str(man.get("active_preset") or "")
        if not active or active not in (man.get("presets") or {}):
            return lines
        exp = self._exp_root(exp_dir, map_name)
        if exp is None:
            return lines
        mm = load_manifest(exp, "modcfg")
        changed = False
        if not (mm.get("original") or {}).get("saved_at"):
            _ensure_original(exp, "modcfg", mm)
            changed = True
        if active not in (mm.get("presets") or {}):
            _register_preset(exp, mm, active)
            m_applied = str(mm.get("applied_preset") or "")
            if m_applied in ("", active):
                _sync_preset(exp, "modcfg", active, mm)
                mm["applied_preset"] = active
            lines.append(f"模组配置补登记预设「{active}」（备份/{active}/）")
            changed = True
        if str(mm.get("active_preset") or "") != active:
            mm["active_preset"] = active
            lines.append(f"模组配置「当前绑定预设」同步为「{active}」")
            changed = True
        if changed:
            save_manifest(exp, mm)
        return lines

    def bind_from_current(self, map_name: str, mission: Path | None, preset: str,
                          exp_dir: Path | None = None) -> SwitchResult:
        """服务器运行中写配置用：不回档，把当前状态记为原版（若没有）并同步进该预设备份。"""
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        preset = str(preset or "").strip()
        mission = self._map_root(map_name, mission)
        if mission is None or not map_name or not preset:
            res.ok = False
            res.errors.append("缺少地图任务目录，无法登记备份")
            return res
        exp = self._exp_root(exp_dir, map_name)
        manifest = load_manifest(mission, "map")
        if not (manifest.get("original") or {}).get("saved_at"):
            n0 = _ensure_original(mission, "map", manifest)
            res.lines.append(f"已记录地图「{map_name}」原版备份（{n0} 个文件）")
        _register_preset(mission, manifest, preset)
        n, _dirty = _sync_preset(mission, "map", preset, manifest)
        manifest["active_preset"] = preset
        manifest["applied_preset"] = preset
        save_manifest(mission, manifest)
        res.lines.append(f"预设「{preset}」的地图配置备份已更新（{n} 个改动文件，服务器运行中不回档）")
        if exp is not None:
            mm = load_manifest(exp, "modcfg")
            if not (mm.get("original") or {}).get("saved_at"):
                _ensure_original(exp, "modcfg", mm)
            _register_preset(exp, mm, preset)
            k, _d2 = _sync_preset(exp, "modcfg", preset, mm)
            mm["active_preset"] = preset
            mm["applied_preset"] = preset
            save_manifest(exp, mm)
            res.lines.append(f"预设「{preset}」的模组配置备份已更新（{k} 个改动文件）")
        res.bound = True
        return res

    def prepare_write(self, map_name: str, mission: Path | None, preset: str,
                      exp_dir: Path | None = None) -> SwitchResult:
        """写配置前的检查（ensure_binding_for_write 调用）：

        1) 首次写前把当前状态记为「原版」；
        2) 预设未绑定则自动登记绑定；
        3) 磁盘配置当前对应的预设不是它 → 先把现状存回旧预设备份，再把磁盘切到该预设的备份
           （避免把 A 预设的磁盘状态错记进 B 预设）；
        4) 「当前绑定预设」= 该预设。之后写盘，写完由 sync_active 更新备份。
        """
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        preset = str(preset or "").strip()
        mission = self._map_root(map_name, mission)
        if mission is None or not map_name or not preset:
            return res
        exp = self._exp_root(exp_dir, map_name)
        manifest = load_manifest(mission, "map")
        if not (manifest.get("original") or {}).get("saved_at"):
            n0 = _ensure_original(mission, "map", manifest)
            res.lines.append(f"已把地图「{map_name}」改动前的配置存为原版备份（{n0} 个文件 → 备份/原版/）")
        if preset not in (manifest.get("presets") or {}):
            _register_preset(mission, manifest, preset)
            res.lines.append(f"已把预设「{preset}」绑定到地图「{map_name}」并建立预设备份")
        applied = str(manifest.get("applied_preset") or "")
        if applied != preset:
            if applied and applied in (manifest.get("presets") or {}):
                n = _sync_preset(mission, "map", applied, manifest)[0]
                res.lines.append(f"已把当前磁盘的地图配置存回预设「{applied}」的备份（{n} 个改动文件）")
            if preset in (manifest.get("presets") or {}):
                n = _apply_preset_files(mission, "map", preset, manifest)
                res.lines.append(f"写入前已把地图配置切到预设「{preset}」的备份（写入/复原 {max(n, 0)} 个文件）")
            manifest["applied_preset"] = preset
        manifest["active_preset"] = preset
        save_manifest(mission, manifest)
        if exp is not None:
            mm = load_manifest(exp, "modcfg")
            if not (mm.get("original") or {}).get("saved_at"):
                _ensure_original(exp, "modcfg", mm)
                res.lines.append("已把模组配置改动前的状态存为原版备份（备份/原版/）")
            if preset not in (mm.get("presets") or {}):
                _register_preset(exp, mm, preset)
                res.lines.append(f"已为预设「{preset}」建立模组配置备份（备份/{preset}/）")
            m_applied = str(mm.get("applied_preset") or "")
            if m_applied != preset:
                if m_applied and m_applied in (mm.get("presets") or {}):
                    k = _sync_preset(exp, "modcfg", m_applied, mm)[0]
                    res.lines.append(f"已把当前磁盘的模组配置存回预设「{m_applied}」的备份（{k} 个改动文件）")
                k2 = _apply_preset_files(exp, "modcfg", preset, mm)
                res.lines.append(f"写入前已把模组配置切到预设「{preset}」的备份（写入/复原 {max(k2, 0)} 个文件）")
                mm["applied_preset"] = preset
            mm["active_preset"] = preset
            save_manifest(exp, mm)
        res.bound = True
        return res

    def apply_preset(self, map_name: str, mission: Path | None, preset: str,
                     exp_dir: Path | None = None, *, map_cfg: bool = True,
                     modcfg: bool = True) -> SwitchResult:
        """手动「切换至当前预设」：把该预设的备份套到磁盘（地图配置 + 模组配置）。"""
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        preset = str(preset or "").strip()
        if not preset:
            res.ok = False
            res.errors.append("当前没有绑定预设，无法切换")
            return res
        mroot = self._map_root(map_name, mission) if map_name else None
        eroot = self._exp_root(exp_dir, map_name)
        if mroot is None and eroot is None:
            res.ok = False
            res.errors.append("当前地图任务目录 / 模组配置目录不存在，无法切换")
            return res
        if map_cfg and mroot is not None:
            manifest = load_manifest(mroot, "map")
            if not (manifest.get("original") or {}).get("saved_at"):
                _ensure_original(mroot, "map", manifest)
            cur_applied = str(manifest.get("applied_preset") or "")
            if cur_applied and cur_applied != preset and cur_applied in (manifest.get("presets") or {}):
                n = _sync_preset(mroot, "map", cur_applied, manifest)[0]
                res.lines.append(f"已把当前磁盘的地图配置存回预设「{cur_applied}」的备份（{n} 个改动文件）")
            if preset not in (manifest.get("presets") or {}):
                _register_preset(mroot, manifest, preset)
                res.lines.append(f"预设「{preset}」在这张地图上还没有备份：已登记（从原版开始）")
            n = _apply_preset_files(mroot, "map", preset, manifest)
            manifest["applied_preset"] = preset
            manifest["active_preset"] = preset
            save_manifest(mroot, manifest)
            res.lines.append(f"地图配置已切到预设「{preset}」的备份（写入/复原 {max(n, 0)} 个文件）")
        if modcfg and eroot is not None:
            mm = load_manifest(eroot, "modcfg")
            if not (mm.get("original") or {}).get("saved_at"):
                _ensure_original(eroot, "modcfg", mm)
            m_applied = str(mm.get("applied_preset") or "")
            if m_applied and m_applied != preset and m_applied in (mm.get("presets") or {}):
                k = _sync_preset(eroot, "modcfg", m_applied, mm)[0]
                res.lines.append(f"已把当前磁盘的模组配置存回预设「{m_applied}」的备份（{k} 个改动文件）")
            if preset not in (mm.get("presets") or {}):
                _register_preset(eroot, mm, preset)
                res.lines.append(f"预设「{preset}」还没有模组配置备份：已登记（从原版开始）")
            k2 = _apply_preset_files(eroot, "modcfg", preset, mm)
            mm["applied_preset"] = preset
            mm["active_preset"] = preset
            save_manifest(eroot, mm)
            res.lines.append(f"模组配置已切到预设「{preset}」的备份（写入/复原 {max(k2, 0)} 个文件）")
        return res

    def deactivate(self, map_name: str, mission: Path | None,
                   exp_dir: Path | None = None) -> SwitchResult:
        """拆除全部模组链接 / 取消当前预设：现状存回它对应的预设备份 → 磁盘复原原版。"""
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        mroot = self._map_root(map_name, mission) if map_name else None
        eroot = self._exp_root(exp_dir, map_name)
        if mroot is None and eroot is None:
            return res
        if mroot is not None:
            manifest = load_manifest(mroot, "map")
            applied = str(manifest.get("applied_preset") or "")
            if applied and applied in (manifest.get("presets") or {}):
                n = _sync_preset(mroot, "map", applied, manifest)[0]
                res.lines.append(f"已把预设「{applied}」的地图配置备份更新到最新（{n} 个改动文件）")
            if (manifest.get("original") or {}).get("saved_at"):
                n = _restore_original_files(mroot, "map", manifest)
                res.lines.append(f"已把地图「{map_name}」的配置复原为原版（改动 {n} 个文件）")
            manifest["active_preset"] = ""
            manifest["applied_preset"] = ""
            save_manifest(mroot, manifest)
        if eroot is not None:
            mm = load_manifest(eroot, "modcfg")
            m_applied = str(mm.get("applied_preset") or "")
            if m_applied and m_applied in (mm.get("presets") or {}):
                k = _sync_preset(eroot, "modcfg", m_applied, mm)[0]
                res.lines.append(f"已把预设「{m_applied}」的模组配置备份更新到最新（{k} 个改动文件）")
            if (mm.get("original") or {}).get("saved_at"):
                k2 = _restore_original_files(eroot, "modcfg", mm)
                res.lines.append(f"已把模组配置复原为原版（改动 {k2} 个文件）")
            mm["active_preset"] = ""
            mm["applied_preset"] = ""
            save_manifest(eroot, mm)
        return res

    def _preset_bound_anywhere(self, preset: str, exclude_map: str = "") -> bool:
        names: list[str] = []
        if self._maps_fn is not None:
            try:
                names = [str(x) for x in (self._maps_fn() or [])]
            except Exception:  # noqa: BLE001
                names = []
        for name in names:
            if name == exclude_map:
                continue
            mission, _ = self._paths(name)
            if mission is None:
                continue
            try:
                man = load_manifest(mission, "map")
            except Exception:  # noqa: BLE001
                continue
            if preset in (man.get("presets") or {}):
                return True
        return False

    def unbind(self, map_name: str, preset: str, mission: Path | None = None,
               exp_dir: Path | None = None) -> SwitchResult:
        """解除某预设在这张地图上的绑定（删除它的 备份/<预设>/ 文件夹与登记）。"""
        res = SwitchResult()
        map_name = str(map_name or "").strip()
        preset = str(preset or "").strip()
        if not map_name or not preset:
            res.ok = False
            res.errors.append("缺少地图名或预设名")
            return res
        mroot = self._map_root(map_name, mission)
        if mroot is None:
            res.ok = False
            res.errors.append(f"地图「{map_name}」任务目录不存在")
            return res
        manifest = load_manifest(mroot, "map")
        presets = manifest.get("presets") or {}
        if preset not in presets:
            res.lines.append(f"预设「{preset}」本来就没有绑定到地图「{map_name}」")
            return res
        entry = presets.get(preset) or {}
        was_active = str(manifest.get("active_preset") or "") == preset
        was_applied = str(manifest.get("applied_preset") or "") == preset
        pdir = backup_root(mroot) / str(entry.get("dir") or "")
        try:
            if entry.get("dir") and pdir.is_dir():
                shutil.rmtree(pdir)
        except OSError as exc:
            res.ok = False
            res.errors.append(f"删除预设备份失败：{exc}")
            return res
        presets.pop(preset, None)
        manifest["presets"] = presets
        res.lines.append(f"已删除预设「{preset}」在地图「{map_name}」的备份（备份/{entry.get('dir', '')}/ 已删）")
        if was_active:
            manifest["active_preset"] = ""
        if was_applied:
            if (manifest.get("original") or {}).get("saved_at"):
                n = _restore_original_files(mroot, "map", manifest)
                res.lines.append(f"该预设正是磁盘当前对应的预设：已把地图「{map_name}」配置复原为原版（{n} 个文件）")
            manifest["applied_preset"] = ""
        save_manifest(mroot, manifest)
        # 该预设不再绑定任何地图 → 清理它的模组配置备份
        eroot = self._exp_root(exp_dir, map_name)
        if eroot is not None and not self._preset_bound_anywhere(preset, exclude_map=map_name):
            mm = load_manifest(eroot, "modcfg")
            mentry = (mm.get("presets") or {}).get(preset)
            if mentry is not None:
                if str(mm.get("applied_preset") or "") == preset:
                    if (mm.get("original") or {}).get("saved_at"):
                        _restore_original_files(eroot, "modcfg", mm)
                        res.lines.append("已把模组配置复原为原版")
                    mm["applied_preset"] = ""
                if str(mm.get("active_preset") or "") == preset:
                    mm["active_preset"] = ""
                (mm.get("presets") or {}).pop(preset, None)
                md = backup_root(eroot) / str(mentry.get("dir") or "")
                try:
                    if mentry.get("dir") and md.is_dir():
                        shutil.rmtree(md)
                except OSError:
                    pass
                save_manifest(eroot, mm)
                res.lines.append(f"预设「{preset}」不再绑定任何地图：已清理它的模组配置备份")
        return res

    # ---------- 换地图 ----------
    def leave_map(self, map_name: str, mission: Path | None,
                  exp_dir: Path | None = None) -> list[str]:
        """离开一张地图前：把当前磁盘配置存回它对应的预设备份（不替换任何文件）。"""
        map_name = str(map_name or "").strip()
        if not map_name:
            return []
        return self.sync_active(map_name, mission, exp_dir)

    def enter_map(self, map_name: str, mission: Path | None) -> list[str]:
        """进入新地图：不自动替换磁盘配置（各图配置在各自任务目录里，互不影响）。"""
        return []

    # ---------- 差异 ----------
    def diff_map(self, map_name: str, mission: Path | None,
                 base_key: str = INITIAL_KEY) -> dict:
        mroot = self._map_root(map_name, mission)
        if mroot is None:
            return {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": True}
        manifest = load_manifest(mroot, "map")
        if not (manifest.get("original") or {}).get("saved_at"):
            return {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": True}
        view = _expected_view(mroot, manifest, base_key)
        if view is None:
            return {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": True}
        return diff_files(view, iter_mission_files(mroot))

    def diff_modcfg(self, exp_dir: Path | None, base_key: str = INITIAL_KEY) -> dict:
        eroot = self._exp_root(exp_dir)
        if eroot is None:
            return {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": True}
        manifest = load_manifest(eroot, "modcfg")
        if not (manifest.get("original") or {}).get("saved_at"):
            return {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": True}
        view = _expected_view(eroot, manifest, base_key)
        if view is None:
            return {"added": [], "modified": [], "removed": [], "count": 0, "base_missing": True}
        return diff_files(view, iter_modcfg_files(eroot))

    # ---------- 旧版 data/snapshots 迁移 ----------
    def migrate_legacy(self) -> list[str]:
        """把旧版 data/snapshots 的存档点迁移到配置目录的 备份/（每个配置目录只做一次）。"""
        lines: list[str] = []
        if self.data_dir is None:
            return lines
        old = self.data_dir / "snapshots"
        if not old.is_dir() or not (old / "index.json").is_file():
            return lines
        try:
            idx = json.loads((old / "index.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return lines
        if not isinstance(idx, dict):
            return lines

        def _legacy_meta(d: Path) -> dict:
            try:
                if (d / META_NAME).is_file():
                    raw = json.loads((d / META_NAME).read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        return raw
            except Exception:  # noqa: BLE001
                pass
            return {}

        def _safe_key(name: str) -> str:
            raw = str(name or "").strip()
            s = _SAFE_RE.sub("_", raw).rstrip(" .") or "unnamed"
            h = hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]
            return f"{s[:48]}_{h}"

        def _migrate_root(legacy_root: Path, config_root: Path, kind: str, preset_names: list[str],
                          active: str) -> bool:
            init_dir = legacy_root / INITIAL_KEY
            if not init_dir.is_dir() or manifest_path(config_root).is_file():
                return False
            meta0 = _legacy_meta(init_dir)
            if not meta0:
                return False
            orig_src = _iter_snapshot_files(init_dir)
            if not orig_src:
                return False
            man = load_manifest(config_root, kind)
            _reset_dir(original_dir(config_root))
            _copy_files(orig_src, original_dir(config_root))
            man["original"] = {"saved_at": str(meta0.get("saved_at") or _now()),
                               "files": sorted(orig_src.keys())}
            orig_low = {k.lower(): k for k in orig_src.keys()}
            orig_md5 = {k.lower(): _md5(v) for k, v in orig_src.items()}
            for pname in preset_names:
                pdir_old = legacy_root / "presets" / _safe_key(pname)
                if not pdir_old.is_dir():
                    continue
                pm = _legacy_meta(pdir_old)
                pfiles = _iter_snapshot_files(pdir_old)
                if not pfiles:
                    continue
                changed, added, modified, deleted = [], [], [], []
                cur_low = {k.lower() for k in pfiles}
                for rel, src in pfiles.items():
                    low = rel.lower()
                    if low not in orig_low:
                        added.append(rel)
                        changed.append(rel)
                    elif _md5(src) != orig_md5.get(low, ""):
                        modified.append(rel)
                        changed.append(rel)
                for low, rel in orig_low.items():
                    if low not in cur_low:
                        deleted.append(rel)
                entry = _register_preset(config_root, man, pname)
                for rel in changed:
                    src = pfiles[rel]
                    dst = backup_root(config_root) / entry["dir"]
                    dst = dst.joinpath(*rel.split("/"))
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                entry.update({"files": sorted(changed), "added": sorted(added),
                              "modified": sorted(modified), "deleted": sorted(deleted),
                              "updated_at": str(pm.get("updated_at") or pm.get("saved_at") or ""),
                              "bound_at": str(pm.get("bound_at") or pm.get("saved_at") or "")})
            active = str(active or "")
            man["active_preset"] = active if active in (man.get("presets") or {}) else ""
            man["applied_preset"] = man["active_preset"]
            save_manifest(config_root, man)
            return True

        for map_name, m in (idx.get("maps") or {}).items():
            if not isinstance(m, dict):
                continue
            mission, _exp = self._paths(map_name)
            if mission is None:
                continue
            legacy_root = old / "maps" / _safe_key(map_name)
            names = list((m.get("presets") or {}).keys())
            if _migrate_root(legacy_root, mission, "map", names, str(m.get("active_preset") or "")):
                lines.append(f"已把旧版存档点迁移到地图「{map_name}」的 {backup_root(mission)}")
                # 迁移后重算一遍备份（原样保留旧版差异）
        mc = idx.get("modcfg") or {}
        if isinstance(mc, dict):
            _mission0, exp = self._paths("")
            if exp is not None:
                names = list((mc.get("presets") or {}).keys())
                if _migrate_root(old / "modcfg", exp, "modcfg", names, str(mc.get("active_preset") or "")):
                    lines.append(f"已把旧版模组配置存档点迁移到 {backup_root(exp)}")
        return lines


# ---------------------------------------------------------------- 预设改动登记（当前绑定页）
def preset_changes(store: "SnapshotStore", map_name: str, preset: str) -> dict:
    """预设「preset」两类备份的登记情况与改动（相对原版）。

    返回 {preset, map, modcfg, mapcfg}；每类 = {bound, active, has_initial, saved_at, files, diff}：
    * bound：该预设在该配置目录里已登记备份（备份/<预设>/ 存在）；
    * files：改动的文件数（新增 + 修改 + 删除）；
    * diff：{added, modified, removed, count, base_missing, target_missing}。
    """
    map_name = str(map_name or "")
    preset = str(preset or "")

    def _tier(bound: bool, active: bool, has_initial: bool, entry: dict, saved_at: str) -> dict:
        if not bound:
            return {"bound": False, "active": False, "has_initial": has_initial, "saved_at": "",
                    "files": 0,
                    "diff": {"added": [], "modified": [], "removed": [], "count": 0,
                             "base_missing": not has_initial, "target_missing": True}}
        added = list(entry.get("added") or [])
        modified = list(entry.get("modified") or [])
        removed = list(entry.get("deleted") or [])
        diff = {"added": added, "modified": modified, "removed": removed,
                "count": len(added) + len(modified) + len(removed),
                "base_missing": not has_initial, "target_missing": False}
        return {"bound": True, "active": bool(active), "has_initial": bool(has_initial),
                "saved_at": saved_at, "files": diff["count"], "diff": diff}

    map_bound = bool(map_name and preset and store.has_preset(map_name, preset))
    mod_bound = bool(preset and store.modcfg_has_preset(preset))
    map_has_init = bool(map_name and store.has_initial(map_name))
    mod_has_init = bool(store.modcfg_has_initial())
    map_entry = store.preset_entry(map_name, preset) if map_bound else {}
    mod_entry = store.modcfg_entry(preset) if mod_bound else {}
    map_meta = store.meta(map_name, preset) if map_bound else {}
    mod_meta = store.modcfg_meta(preset) if mod_bound else {}
    return {
        "preset": preset,
        "map": map_name,
        "modcfg": _tier(mod_bound, mod_bound and store.modcfg_active() == preset, mod_has_init,
                        mod_entry, str(mod_meta.get("saved_at") or "")),
        "mapcfg": _tier(map_bound, map_bound and store.active_preset(map_name) == preset, map_has_init,
                        map_entry, str(map_meta.get("saved_at") or "")),
    }


# ---------------------------------------------------------------- 写入前检查
_WRITE_GUARD = None


def set_write_guard(fn) -> None:
    """主窗口注入「写配置前检查」回调：fn(action: str) -> bool。"""
    global _WRITE_GUARD
    _WRITE_GUARD = fn


def request_write_permission(action: str = "") -> bool:
    """修改地图/模组配置前调用：登记原版备份 / 预设备份 / 写入前切换。

    未注入回调（单测 / 无界面）时直接放行返回 True。
    """
    fn = _WRITE_GUARD
    if fn is None:
        return True
    try:
        return bool(fn(action))
    except Exception:  # noqa: BLE001
        return True


# ---------------------------------------------------------------- 地图概览（绑定信息面板）
def core_summary(mission: Path | None) -> dict:
    """当前地图的核心文件 / 载具事件概况（更换地图页「绑定信息」用）。"""
    out = {
        "exists": False, "ce": False, "ce_files": 0, "mod_dirs": [],
        "globals": False, "gameplay": False, "spawns": False, "environment": False,
        "expansion_files": 0, "tracked_files": 0,
        "vehicle_events": 0, "vehicle_ok": 0, "vehicle_bundles": 0,
        "animal_bundles": 0, "animal_ok": 0,
        "zombie_bundles": 0, "zombie_ok": 0,
    }
    if mission is None:
        return out
    mission = Path(mission)
    if not mission.is_dir():
        return out
    out["exists"] = True
    files = iter_mission_files(mission)
    out["tracked_files"] = len(files)
    mod_dirs: list[tuple[str, int]] = []
    for d in _tracked_mission_dirs(mission):
        low = d.name.lower()
        if low.startswith("mod_"):
            cnt = sum(1 for rel in files if rel.lower().startswith(low + "/"))
            mod_dirs.append((d.name, cnt))
    out["mod_dirs"] = sorted(mod_dirs, key=lambda x: x[0].lower())
    ce = mission / "cfgeconomycore.xml"
    out["ce"] = ce.is_file()
    if out["ce"]:
        try:
            text = ce.read_text(encoding="utf-8", errors="ignore")
            out["ce_files"] = len(re.findall(r"<file\s+[^>]*name\s*=", text, flags=re.I))
        except OSError:
            pass
    out["globals"] = (mission / "db" / "globals.xml").is_file()
    out["gameplay"] = (mission / "cfggameplay.json").is_file()
    out["spawns"] = (mission / "cfgeventspawns.xml").is_file()
    out["environment"] = (mission / "cfgenvironment.xml").is_file()
    exp = _existing_child_dir(mission, "expansion")
    if exp is not None:
        low = exp.name.lower()
        out["expansion_files"] = sum(1 for rel in files if rel.lower().startswith(low + "/"))
    try:
        from . import vehicle_event as ve
        evs = ve.installed_events(mission)
        out["vehicle_events"] = len(evs)
        out["vehicle_ok"] = sum(1 for e in evs if getattr(e, "coord_state", "") == "ok")
        out["vehicle_bundles"] = len(ve.load_manifest(mission).get("bundles") or [])
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import animal_event as ae
        abs_ = ae.installed_bundles(mission)
        out["animal_bundles"] = len(abs_)
        out["animal_ok"] = sum(1 for b in abs_ if b.complete)
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import zombie_event as ze
        zbs = ze.installed_bundles(mission)
        out["zombie_bundles"] = len(zbs)
        out["zombie_ok"] = sum(1 for b in zbs if b.complete)
    except Exception:  # noqa: BLE001
        pass
    return out


def format_core_summary(summary: dict) -> str:
    """把 core_summary 的结果排成绑定信息面板里的多行文字。"""
    if not summary.get("exists"):
        return "当前地图目录不存在，无法读取核心文件。"
    on = "✔"
    off = "—"
    line1 = (
        f"cfgeconomycore.xml {on if summary.get('ce') else off}"
        + (f"（登记 {summary.get('ce_files', 0)} 项）" if summary.get("ce") else "")
        + f" · cfggameplay.json {on if summary.get('gameplay') else off}"
        + f" · cfgeventspawns.xml {on if summary.get('spawns') else off}"
        + f" · cfgenvironment.xml {on if summary.get('environment') else off}"
        + f" · db/globals.xml {on if summary.get('globals') else off}"
    )
    mods = summary.get("mod_dirs") or []
    if mods:
        line2 = "MOD 目录：" + " · ".join(f"{n} {c} 个" for n, c in mods)
    else:
        line2 = "MOD 目录：无（尚未安装经济核心文件）"
    line3 = f"expansion：{summary.get('expansion_files', 0)} 个文件"
    ev = summary.get("vehicle_events", 0)
    if ev:
        line4 = (f"载具事件：已安装 {ev} 个（坐标齐全 {summary.get('vehicle_ok', 0)} 个）"
                 f" · 整合组 {summary.get('vehicle_bundles', 0)} 个")
    else:
        line4 = "载具事件：未安装"
    ab = summary.get("animal_bundles", 0)
    if ab:
        line5 = f"动物事件：已安装 {ab} 组（完整 {summary.get('animal_ok', 0)} 组）"
    else:
        line5 = "动物事件：未安装"
    zb = summary.get("zombie_bundles", 0)
    if zb:
        line6 = f"丧尸事件：已安装 {zb} 组（完整 {summary.get('zombie_ok', 0)} 组）"
    else:
        line6 = "丧尸事件：未安装"
    return "\n".join((line1, line2, line3, line4, line5, line6))
