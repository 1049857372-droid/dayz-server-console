"""经济核心（CE）随模组预设切换：切走自动备份并清空，切回自动重挂。

用户需求（2026-12-19）
----------------------
切换其他模组（预设）时，把当前地图任务目录里的 CE 文件备份到
``MOD_types/_ce_backups/<预设名>/`` 下，然后清空当前 CE；等切回这个预设时，
再从该备份恢复文件并重新登记 ``cfgeconomycore.xml`` —— 即「重新挂载 CE」。

约定
----
* 备份根：``<地图任务>/MOD_types/_ce_backups/``（沿用磁盘上 MOD_types 的真实大小写）。
  - ``_state.json``：记录当前地图当前活跃 CE 属于哪个预设（每张地图独立跟踪）。
  - ``<预设名>/manifest.json``：原预设名、备份时间、文件数、目录清单。
  - ``<预设名>/cfgeconomycore.xml``：原样保留当时的 CE 登记文件。
  - ``<预设名>/folders/<CE 目录>/...``：各 CE 目录内的全部文件（含子目录）。
* 备份根自身不参与复制 / 清空（递归排除），且因为引擎只加载 cfgeconomycore.xml
  里明确登记的 ``<file>``，留存在 MOD_types 下的备份文件不会被服务器加载。
* 只处理 CE 目录：四个规范目录（MOD_types / MOD_spawnabletypes /
  MOD_randompresets / MOD_events）、MOD_other，以及 cfgeconomycore.xml 里
  已登记的 ``<ce folder="...">`` 自定义目录；不碰 ``db/`` 等原版目录。
* 清空只移走模组 CE 目录里的文件，并只移除模组 ``<ce>`` 登记；原版
  ``<ce folder="db">`` 等原版登记、``classes``/``defaults`` 骨架与 ``db/``
  文件一律保留。文件已在备份里，不会硬删。
* 本模块不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .ce_doc import (
    KIND_FOLDERS,
    OTHER_FOLDER,
    CeDoc,
    decode_bytes,
    existing_folder,
    is_vanilla_ce_folder,
)

TYPES_FOLDER = KIND_FOLDERS["types"]          # MOD_types
BACKUP_DIR_NAME = "_ce_backups"
MANIFEST_NAME = "manifest.json"
STATE_NAME = "_state.json"
CORE_FILE = "cfgeconomycore.xml"
MANUAL_OWNER = "_manual"
MANUAL_LABEL = "手动安装（未关联预设）"

CANONICAL_FOLDERS: tuple[str, ...] = (*KIND_FOLDERS.values(), OTHER_FOLDER)

_SAFE_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def owner_label(owner: str) -> str:
    if not owner:
        return "未挂载预设"
    if owner == MANUAL_OWNER:
        return MANUAL_LABEL
    return f"预设「{owner}」"


def _safe_name(name: str) -> str:
    s = _SAFE_RE.sub("_", str(name or "").strip()).rstrip(" .")
    return s[:48] or "unnamed"


# ---------------------------------------------------------------- 路径
def backup_root(mission: Path) -> Path:
    """备份根目录：<任务>/MOD_types/_ce_backups（MOD_types 不存在时返回期望路径）。"""
    real = existing_folder(mission, TYPES_FOLDER)
    return mission / real / BACKUP_DIR_NAME


def _core_file(mission: Path) -> Path | None:
    direct = mission / CORE_FILE
    if direct.is_file():
        return direct
    try:
        for child in mission.iterdir():
            if child.is_file() and child.name.lower() == CORE_FILE.lower():
                return child
    except OSError:
        pass
    return None


def _read_core(mission: Path) -> tuple[Path | None, bytes, str]:
    p = _core_file(mission)
    if p is None:
        return None, b"", ""
    try:
        raw = p.read_bytes()
    except OSError:
        return p, b"", ""
    text, _enc = decode_bytes(raw)
    if text.startswith("\ufeff"):
        text = text[1:]
    return p, raw, text


def ce_dirs(mission: Path) -> list[tuple[str, Path]]:
    """当前任务目录里值得纳入 CE 快照的目录：规范目录 + MOD_other + 已登记的自定义目录。"""
    out: list[tuple[str, Path]] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        name = str(name or "").strip()
        if not name or any(ch in name for ch in "/\\") or name in (".", ".."):
            return
        key = name.lower()
        if key in seen:
            return
        seen.add(key)
        real = existing_folder(mission, name)
        p = mission / real
        if p.is_dir():
            out.append((real, p))

    for name in CANONICAL_FOLDERS:
        add(name)
    try:
        _p, _raw, text = _read_core(mission)
        if text:
            for f in CeDoc(text).folders():
                # 原版登记（<ce folder="db"> 等）不纳入：db/ 不是模组 CE 目录，
                # 否则清空 CE 会把原版 db 文件一起删掉
                if not is_vanilla_ce_folder(f):
                    add(f)
    except Exception:  # noqa: BLE001
        pass
    return out


def _walk_files(folder: Path, skip: set[Path]):
    """遍历目录内全部文件，跳过 skip 里的目录（解析后的绝对路径集合）。"""
    folder = Path(folder)
    for dirpath, dirnames, filenames in os.walk(folder):
        dp = Path(dirpath)
        keep = []
        for d in sorted(dirnames):
            try:
                if (dp / d).resolve() in skip:
                    continue
            except OSError:
                continue
            keep.append(d)
        dirnames[:] = keep
        for fn in sorted(filenames):
            p = dp / fn
            try:
                if p.is_file():
                    yield p
            except OSError:
                continue


@dataclass
class ActiveCE:
    files: list[tuple[str, Path, Path]] = field(default_factory=list)  # (folder, rel, abs)
    blocks: int = 0
    core_path: Path | None = None
    core_raw: bytes = b""

    @property
    def empty(self) -> bool:
        return not self.files and self.blocks == 0


def active_ce(mission: Path) -> ActiveCE:
    info = ActiveCE()
    if not mission.is_dir():
        return info
    skip = {backup_root(mission).resolve()}
    for name, base in ce_dirs(mission):
        for p in _walk_files(base, skip):
            try:
                rel = p.relative_to(base)
            except ValueError:
                continue
            info.files.append((name, rel, p))
    core, raw, text = _read_core(mission)
    info.core_path = core
    info.core_raw = raw
    if text:
        try:
            # 只数模组块：地图自带的原版 <ce folder="db"> 登记不算活跃 CE
            info.blocks = len(CeDoc(text).removable_folders())
        except Exception:  # noqa: BLE001
            info.blocks = 0
    return info


# ---------------------------------------------------------------- 载具事件附带文件
VEHICLE_MANIFEST = "BM_vehicle_events.json"
CE_COORDS_FILE = "cfgeventspawns.xml"
EXTRAS_DIR = "extras"
VEHICLE_EXTRAS_JSON = "vehicle_events.json"


def _backup_before_edit(path: Path) -> None:
    """改 mission 根目录的既有文件前留备份：配置目录内统一进 备份/，其它留 .bak_ce_<时间戳>。"""
    try:
        from . import snapshots as _bk
        _bk.snapshot_before_write(path, tag="ce_" + time.strftime("%Y%m%d-%H%M%S"))
    except Exception:  # noqa: BLE001
        try:
            bak = path.with_name(f"{path.name}.bak_ce_{time.strftime('%Y%m%d-%H%M%S')}")
            if not bak.exists():
                shutil.copy2(str(path), str(bak))
        except OSError:
            pass


def _vehicle_event_names(mission: Path) -> list[str]:
    """与载具事件工具相关的事件名：manifest 记录的事件 + MOD_events 里事件文件的事件名。"""
    from . import vehicle_event as ve

    names: list[str] = []
    try:
        data = ve.load_manifest(mission)
    except Exception:  # noqa: BLE001
        data = {}
    for b in data.get("bundles", []) or []:
        for e in (b.get("events") or []):
            e = str(e)
            if e and e not in names:
                names.append(e)
    for e in (data.get("table_events") or []):
        e = str(e)
        if e and e not in names:
            names.append(e)
    root = backup_root(mission)
    try:
        skip = {root.resolve()}
    except OSError:
        skip = set()
    for folder, base in ce_dirs(mission):
        if str(folder).lower() != "mod_events":
            continue
        try:
            files = list(_walk_files(base, skip))
        except OSError:
            continue
        for fp in files:
            if fp.suffix.lower() != ".xml":
                continue
            try:
                text, _enc, _nl = ve._read(fp)
            except Exception:  # noqa: BLE001
                continue
            for n in ve.parse_event_names(text):
                if n not in names:
                    names.append(n)
    return names


def _collect_vehicle_extras(mission: Path) -> dict | None:
    """当前地图载具事件工具的附带内容：manifest 原文 + cfgeventspawns.xml 里对应事件的坐标分组。"""
    from . import vehicle_event as ve

    extras: dict = {}
    mp = mission / VEHICLE_MANIFEST
    if mp.is_file():
        try:
            extras["manifest"] = mp.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            pass
    groups: dict[str, list[dict]] = {}
    names = _vehicle_event_names(mission)
    cp = mission / CE_COORDS_FILE
    if names and cp.is_file():
        try:
            text, _enc, _nl = ve._read(cp)
            all_groups = ve.parse_coord_groups(text)
        except Exception:  # noqa: BLE001
            all_groups = {}
        for n in names:
            pts = all_groups.get(n) or []
            if pts:
                groups[n] = [{"x": p.x, "z": p.z, "a": p.a} for p in pts]
    if groups:
        extras["coords"] = groups
    return extras or None


def _clear_vehicle_extras(mission: Path, names: list[str]) -> tuple[int, int, list[str]]:
    """清空载具事件工具的附带内容：删 manifest，从 cfgeventspawns.xml 剪掉对应事件的坐标分组。"""
    from . import vehicle_event as ve

    removed_groups = 0
    errors: list[str] = []
    manifest_removed = 0
    mp = mission / VEHICLE_MANIFEST
    if mp.is_file():
        try:
            mp.unlink()
            manifest_removed = 1
        except OSError as exc:
            errors.append(f"移除 {VEHICLE_MANIFEST} 失败：{exc}")
    cp = mission / CE_COORDS_FILE
    if names and cp.is_file():
        try:
            text, enc, nl = ve._read(cp)
        except (OSError, UnicodeDecodeError) as exc:
            return removed_groups, manifest_removed, errors + [f"读取 {CE_COORDS_FILE} 失败：{exc}"]
        new_text = text
        for n in names:
            span = ve._find_event_span(new_text, n)
            if span is None:
                continue
            newer = ve._cut_block(new_text, span[0], span[1])
            if newer != new_text:
                new_text = newer
                removed_groups += 1
        if new_text != text:
            try:
                _backup_before_edit(cp)
                cp.write_bytes(new_text.replace("\n", nl).encode(enc))
            except OSError as exc:
                errors.append(f"写回 {CE_COORDS_FILE} 失败：{exc}")
    return removed_groups, manifest_removed, errors


def _restore_vehicle_extras(mission: Path, snap: Path) -> tuple[int, int, list[str]]:
    """按快照恢复载具事件附带内容：写回 manifest + 把坐标分组合并写回 cfgeventspawns.xml。"""
    from . import vehicle_event as ve

    ef = snap / EXTRAS_DIR / VEHICLE_EXTRAS_JSON
    if not ef.is_file():
        return 0, 0, []
    data = _read_json(ef)
    errors: list[str] = []
    manifest_ok = 0
    man = data.get("manifest")
    if isinstance(man, str) and man:
        try:
            (mission / VEHICLE_MANIFEST).write_bytes(man.encode("utf-8"))
            manifest_ok = 1
        except OSError as exc:
            errors.append(f"恢复 {VEHICLE_MANIFEST} 失败：{exc}")
    coords = data.get("coords")
    restored = 0
    if isinstance(coords, dict) and coords:
        cp = mission / CE_COORDS_FILE
        if cp.is_file():
            try:
                text, enc, nl = ve._read(cp)
                exists = True
            except (OSError, UnicodeDecodeError) as exc:
                return restored, manifest_ok, errors + [f"读取 {CE_COORDS_FILE} 失败：{exc}"]
        else:
            text, enc, nl, exists = ve.CFG_COORDS, "utf-8", "\n", False
        if "</eventposdef>" not in text:
            errors.append(f"{CE_COORDS_FILE} 里找不到 </eventposdef> 结束标签，跳过坐标恢复")
            return restored, manifest_ok, errors
        new_text = text
        for name, items in coords.items():
            if not isinstance(items, list):
                continue
            pts: list[ve.PosPick] = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                x = str(it.get("x", "")).strip()
                z = str(it.get("z", "")).strip()
                a = str(it.get("a", "0") or "0").strip() or "0"
                if x and z:
                    pts.append(ve.PosPick(x, z, a))
            if not pts:
                continue
            ind0, unit = ve._indent_coords(new_text)
            span = ve._find_event_span(new_text, name)
            if span is None:
                block = ve._build_coords_block(name, pts, ind0, unit)
                new_text = ve._insert_block(new_text, "</eventposdef>", block, CE_COORDS_FILE)
            else:
                start, end, _sc = span
                ls = new_text.rfind("\n", 0, start) + 1
                lead = new_text[ls:start]
                if lead.strip() == "":
                    bs, bi = ls, lead
                else:
                    bs, bi = start, ind0
                new_text = new_text[:bs] + ve._build_coords_block(name, pts, bi, unit) + new_text[end:]
            restored += 1
        if new_text != text:
            try:
                if exists:
                    _backup_before_edit(cp)
                cp.write_bytes(new_text.replace("\n", nl).encode(enc))
            except OSError as exc:
                errors.append(f"写回 {CE_COORDS_FILE} 失败：{exc}")
    return restored, manifest_ok, errors


# ---------------------------------------------------------------- 状态 / 清单
def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_state(mission: Path) -> dict:
    return _read_json(backup_root(mission) / STATE_NAME)


def _write_state(mission: Path, owner: str) -> None:
    root = backup_root(mission)
    root.mkdir(parents=True, exist_ok=True)
    _write_json(root / STATE_NAME, {
        "owner": owner,
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    })


def find_snapshot(mission: Path, owner: str) -> Path | None:
    """在备份根里按 manifest 的 owner 找已有快照目录（不依赖目录名）。"""
    root = backup_root(mission)
    if not root.is_dir():
        return None
    try:
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            man = _read_json(child / MANIFEST_NAME)
            if man.get("owner") == owner:
                return child
    except OSError:
        pass
    return None


def _new_snapshot_dir(root: Path, owner: str) -> Path:
    base = "manual_install" if owner == MANUAL_OWNER else _safe_name(owner)
    for i in range(1, 200):
        cand = root / (base if i == 1 else f"{base}_{i}")
        if not cand.exists():
            return cand
        man = _read_json(cand / MANIFEST_NAME)
        if man.get("owner") == owner:
            return cand
    return root / f"{base}_{int(time.time())}"


# ---------------------------------------------------------------- 备份 / 清空 / 恢复
def write_snapshot(mission: Path, owner: str) -> dict | None:
    """把当前地图的活跃 CE 存为该 owner 的快照（覆盖旧快照）。

    * 当前没有活跃 CE 且该 owner 从没备份过 → 返回 None（不建空目录）。
    * 当前没有活跃 CE 但该 owner 有旧快照 → 用「空快照」覆盖，保证切回时不会
      把早先已手动清掉的 CE 又装回来。
    """
    act = active_ce(mission)
    existing = find_snapshot(mission, owner)
    if act.empty and existing is None:
        return None
    root = backup_root(mission)
    root.mkdir(parents=True, exist_ok=True)
    target = existing or _new_snapshot_dir(root, owner)
    replaced = existing is not None
    tmp = root / f".{target.name}.tmp-{int(time.time() * 1000)}"
    try:
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        folders: list[str] = []
        if act.core_raw:
            (tmp / CORE_FILE).write_bytes(act.core_raw)
        for folder, rel, src in act.files:
            if folder not in folders:
                folders.append(folder)
            dest = tmp / "folders" / folder / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dest))
        extras = _collect_vehicle_extras(mission)
        coords_n = 0
        if extras:
            (tmp / EXTRAS_DIR).mkdir(parents=True, exist_ok=True)
            _write_json(tmp / EXTRAS_DIR / VEHICLE_EXTRAS_JSON, extras)
            coords_n = len(extras.get("coords") or {})
        manifest = {
            "owner": owner,
            "label": owner_label(owner),
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "files": len(act.files),
            "blocks": act.blocks,
            "folders": folders,
            "has_core": bool(act.core_raw),
            "vehicle_extras": bool(extras),
            "vehicle_coord_groups": coords_n,
        }
        _write_json(tmp / MANIFEST_NAME, manifest)
        if target.exists():
            shutil.rmtree(target)
        os.replace(str(tmp), str(target))
        return {"dir": target, "files": len(act.files), "folders": folders,
                "replaced": replaced, "empty": not act.files and act.blocks == 0,
                "has_extras": bool(extras), "coord_groups": coords_n}
    except OSError:
        if tmp.exists():
            try:
                shutil.rmtree(tmp)
            except OSError:
                pass
        raise


def clear_active(mission: Path) -> tuple[int, int, list[str]]:
    """清空模组 CE：移走 CE 目录里的文件（保留 _ce_backups），并移除模组 ``<ce>`` 登记。

    原版 ``<ce folder="db">`` 等原版登记与 db/ 文件保留。
    返回 (移走文件数, 移除登记块数, 错误列表)。
    """
    removed = 0
    blocks_removed = 0
    errors: list[str] = []
    # 载具事件工具的附带内容：manifest + cfgeventspawns.xml 里对应事件的坐标分组
    ve_names = _vehicle_event_names(mission)
    _g, _m, ve_errs = _clear_vehicle_extras(mission, ve_names)
    errors.extend(ve_errs)
    root = backup_root(mission)
    skip = {root.resolve()}
    for name, base in ce_dirs(mission):
        for p in list(_walk_files(base, skip)):
            try:
                p.unlink()
                removed += 1
            except OSError as exc:
                errors.append(f"移除 {name}/{p.name} 失败：{exc}")
        # 清掉搬空的子目录（不删 CE 目录本身，也不动备份根）
        for dirpath, _dirnames, _filenames in os.walk(base, topdown=False):
            dp = Path(dirpath)
            if dp == base:
                continue
            try:
                if dp.resolve() in skip or root.resolve() in dp.resolve().parents:
                    continue
                if dp.is_dir() and not any(dp.iterdir()):
                    dp.rmdir()
            except OSError:
                pass
    core, raw, text = _read_core(mission)
    if core is not None and text:
        try:
            doc = CeDoc(text)
            blocks_removed, _gone = doc.remove_module_blocks()
            if blocks_removed:
                # 只移除模组 <ce> 块；原版 db/env 等登记与 classes/defaults 原样保留
                new_text = doc.render()
                bom = raw.startswith(b"\xef\xbb\xbf")
                data = new_text.encode("utf-8")
                if bom:
                    data = b"\xef\xbb\xbf" + data
                core.write_bytes(data)
        except OSError as exc:
            errors.append(f"写回 cfgeconomycore.xml 失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"处理 cfgeconomycore.xml 失败：{exc}")
    return removed, blocks_removed, errors


def restore_snapshot(mission: Path, owner: str) -> dict | None:
    """按 owner 的备份恢复 CE（文件 + cfgeconomycore.xml），返回信息；无备份返回 None。"""
    snap = find_snapshot(mission, owner)
    if snap is None:
        return None
    man = _read_json(snap / MANIFEST_NAME)
    files = 0
    folders_src = snap / "folders"
    if folders_src.is_dir():
        try:
            sub_dirs = [p for p in sorted(folders_src.iterdir(), key=lambda p: p.name.lower())
                        if p.is_dir()]
        except OSError:
            sub_dirs = []
        for sub in sub_dirs:
            real = existing_folder(mission, sub.name)
            dest_base = mission / real
            for src in _walk_files(sub, set()):
                rel = src.relative_to(sub)
                dest = dest_base / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(src), str(dest))
                files += 1
    core_snap = snap / CORE_FILE
    core_ok = False
    if core_snap.is_file():
        snap_raw = core_snap.read_bytes()
        snap_text, _enc = decode_bytes(snap_raw)
        if snap_text.startswith("\ufeff"):
            snap_text = snap_text[1:]
        cur_core, cur_raw, cur_text = _read_core(mission)
        if cur_core is not None and cur_text:
            # 合并而不是整文件覆盖：保留当前地图的原版 <ce>（db / env）登记，
            # 只换回快照里的模组 <ce> 块（先移掉当前模组块，再逐个登记）
            doc = CeDoc(cur_text)
            doc.remove_module_blocks()
            sdoc = CeDoc(snap_text)
            for blk in sdoc.blocks:
                if blk.removed or is_vanilla_ce_folder(blk.folder):
                    continue
                for f in blk.files:
                    doc.add_file(blk.folder, f.name, f.type)
            if doc.changed:
                data = doc.render().encode("utf-8")
                if cur_raw.startswith(b"\xef\xbb\xbf"):
                    data = b"\xef\xbb\xbf" + data
                cur_core.write_bytes(data)
        else:
            shutil.copy2(str(core_snap), str(mission / CORE_FILE))
        core_ok = True
    coords_n, manifest_n, ve_errs = _restore_vehicle_extras(mission, snap)
    return {"dir": snap, "files": files, "core": core_ok,
            "saved_at": man.get("saved_at", ""), "manifest_files": man.get("files", files),
            "coords_restored": coords_n, "manifest_restored": manifest_n,
            "errors": ve_errs}


# ---------------------------------------------------------------- 切换
@dataclass
class SwapReport:
    changed: bool = False
    adopted: bool = False
    unchanged: bool = False
    to_owner: str = ""
    from_owner: str = ""
    backed_up: str = ""
    backup_files: int = 0
    backup_replaced: bool = False
    backup_dir: str = ""
    cleared_files: int = 0
    cleared_blocks: int = 0
    restored: str = ""
    restored_files: int = 0
    restored_core: bool = False
    restore_dir: str = ""
    backup_coord_groups: int = 0
    restored_coord_groups: int = 0
    errors: list[str] = field(default_factory=list)

    def _rel(self, path: Path, mission: Path) -> str:
        try:
            return str(path.relative_to(mission))
        except Exception:  # noqa: BLE001
            return str(path)

    def log_lines(self, mission: Path | None = None) -> list[tuple[str, str]]:
        """给操作日志用的人读说明 [(文本, 级别)]。"""
        out: list[tuple[str, str]] = []
        for e in self.errors:
            out.append((f"CE 切换警告：{e}", "warn"))
        if self.unchanged:
            if self.adopted:
                out.append((f"CE 归属：{owner_label(self.to_owner)}（沿用当前地图 CE，未改动）", "dim"))
            return out
        if not self.changed:
            return out
        if self.backed_up:
            where = self.backup_dir or ""
            note = "，覆盖上次备份" if self.backup_replaced else ""
            ve_note = (f"，含载具事件坐标 {self.backup_coord_groups} 组"
                       if self.backup_coord_groups else "")
            out.append((
                f"CE 已备份：{owner_label(self.backed_up)} {self.backup_files} 个文件{ve_note} → {where}"
                f"（切回时自动重挂{note}）", "ok",
            ))
        if self.cleared_files or self.cleared_blocks:
            extra = f"，移除 {self.cleared_blocks} 条 <ce> 登记" if self.cleared_blocks else ""
            out.append((f"CE 已清空：当前地图移出 {self.cleared_files} 个文件{extra}", "dim"))
        else:
            out.append(("CE 清空：当前地图没有活跃 CE 文件", "dim"))
        if self.to_owner:
            if self.restored and self.restored_files == 0:
                out.append((
                    f"CE 重挂：{owner_label(self.to_owner)} 上次切走时 CE 为空，当前保持为空"
                    "（不会恢复更早的旧文件）", "dim",
                ))
            elif self.restored:
                with_core = "，含 cfgeconomycore.xml" if self.restored_core else ""
                ve_note = (f"，含载具事件坐标 {self.restored_coord_groups} 组"
                           if self.restored_coord_groups else "")
                out.append((
                    f"CE 已重挂：{owner_label(self.to_owner)} 恢复 {self.restored_files} 个文件"
                    f"（来自 {self.restore_dir}{with_core}{ve_note}）", "ok",
                ))
            else:
                out.append((
                    f"CE 重挂：{owner_label(self.to_owner)} 还没有 CE 备份，当前地图 CE 保持为空"
                    "（首次使用该预设不会带入上一套模组的 CE）", "dim",
                ))
        else:
            out.append(("CE 已清空：当前未挂载预设（备份已留在 MOD_types/_ce_backups/）", "dim"))
        return out


def switch_ce(mission: Path | str | None, to_owner: str, *,
              fallback_from: str = "") -> SwapReport:
    """把当前地图任务的 CE 切换到 ``to_owner`` 对应版本。

    步骤：备份当前 owner 的 CE → 清空活跃 CE → 恢复目标 owner 的快照 → 写状态。
    ``fallback_from`` 只在还没有状态文件时用来判断当前 CE 属于哪个预设
    （一般是切换前已链接的预设名）。``to_owner=""`` 表示未挂载预设（只备份清空）。
    """
    rep = SwapReport(to_owner=str(to_owner or "").strip())
    if mission is None:
        rep.errors.append("未提供地图任务目录")
        return rep
    mission = Path(mission)
    if not mission.is_dir():
        rep.errors.append(f"地图任务目录不存在：{mission}")
        return rep

    state = read_state(mission)
    state_owner: str | None = state.get("owner") if "owner" in state else None
    fb = str(fallback_from or "").strip()
    cur = (state_owner if state_owner is not None else (fb or MANUAL_OWNER)) or ""
    rep.from_owner = cur

    # 归属没变：不重挂，只在没有状态文件时补记归属（首次接管已有 CE）
    if rep.to_owner and rep.to_owner == cur:
        if state_owner is None:
            try:
                _write_state(mission, cur)
                rep.adopted = True
            except OSError as exc:
                rep.errors.append(f"写 CE 状态失败：{exc}")
        rep.unchanged = True
        return rep

    act = active_ce(mission)
    try:
        if cur or not act.empty:
            info = write_snapshot(mission, cur or MANUAL_OWNER)
            if info is not None:
                rep.backed_up = cur or MANUAL_OWNER
                rep.backup_files = int(info.get("files", 0))
                rep.backup_replaced = bool(info.get("replaced"))
                rep.backup_dir = rep._rel(Path(info["dir"]), mission)
                rep.backup_coord_groups = int(info.get("coord_groups", 0))
    except OSError as exc:
        rep.errors.append(f"备份 CE 失败：{exc}")

    removed, blocks, errs = clear_active(mission)
    rep.cleared_files = removed
    rep.cleared_blocks = blocks
    rep.errors.extend(errs)

    if rep.to_owner:
        try:
            info = restore_snapshot(mission, rep.to_owner)
            if info is not None:
                rep.restored = rep.to_owner
                rep.restored_files = int(info.get("files", 0))
                rep.restored_core = bool(info.get("core"))
                rep.restore_dir = rep._rel(Path(info["dir"]), mission)
                rep.restored_coord_groups = int(info.get("coords_restored", 0))
                rep.errors.extend(str(e) for e in (info.get("errors") or []))
        except OSError as exc:
            rep.errors.append(f"恢复 CE 备份失败：{exc}")

    try:
        _write_state(mission, rep.to_owner)
    except OSError as exc:
        rep.errors.append(f"写 CE 状态失败：{exc}")
    rep.changed = True
    return rep


def set_state_owner(mission: Path | str | None, owner: str) -> None:
    """仅同步 _state.json 里的归属（存档点机制接管 CE 切换后调用，不改任何 CE 文件）。"""
    if mission is None:
        return
    mission = Path(mission)
    if not mission.is_dir():
        return
    try:
        # 没有旧 CE 备份目录就不创建（避免凭空建出 MOD_types/_ce_backups）
        if backup_root(mission).is_dir():
            _write_state(mission, str(owner or "").strip())
    except OSError:
        pass
