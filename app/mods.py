"""模组仓储：预设解析、目录扫描、复制/安装、移入待删除区、还原、归档。"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .env import MOD_DIR, SERVER_MOD_DIR, TRASH_DIR, ScriptEnv
from .utils import dir_size

KIND_CLIENT = "client"   # A_Mods
KIND_SERVER = "server"   # A_ServerMods
KIND_TRASH = "trash"     # A_NeedDel

ORIGIN_FILE = "_origins.json"

_FORBIDDEN = re.compile(r'[\s!@#$%^&*()+=\[\]{}|\\:;"\'<>,?/~`]+')


# ---------------------------------------------------------------- 数据结构
@dataclass
class ModInfo:
    name: str
    path: Path
    size: int = 0
    mtime: float = 0.0
    has_addons: bool = False
    has_keys: bool = False


@dataclass
class PresetEntry:
    name: str
    source: str               # steam | local
    workshop_id: str = ""
    local_folder: str = ""
    resolved: Path | None = None
    exists: bool = False


@dataclass
class PresetResult:
    preset_name: str = ""
    entries: list[PresetEntry] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def found(self) -> list[PresetEntry]:
        return [e for e in self.entries if e.exists]

    @property
    def missing(self) -> list[PresetEntry]:
        return [e for e in self.entries if not e.exists]


# ---------------------------------------------------------------- 预设解析
_ROW_RE = re.compile(r"<tr[^>]*data-type\s*=\s*[\"']ModContainer[\"'][^>]*>(.*?)</tr>", re.S | re.I)
_NAME_RE = re.compile(r"data-type\s*=\s*[\"']DisplayName[\"'][^>]*>(.*?)</td>", re.S | re.I)
_META_RE = re.compile(r"data-meta\s*=\s*[\"']local:([^\"'|]*)\|([^\"'|]*)\|", re.I)
_ID_RE = re.compile(r"filedetails/\?id\s*=\s*(\d+)", re.I)
_TITLE_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)
_PRESETNAME_RE = re.compile(r"dayz:PresetName\"\s+content=\"([^\"]*)\"", re.I)


def parse_preset(path: Path) -> tuple[str, list[PresetEntry]]:
    """解析 DayZ Launcher 导出的 .html 预设，返回 (预设名, 条目列表)。"""
    raw = path.read_text(encoding="utf-8", errors="replace")
    name = ""
    m = _PRESETNAME_RE.search(raw)
    if m:
        name = html.unescape(m.group(1)).strip()
    if not name:
        m = _TITLE_RE.search(raw)
        if m:
            title = re.sub(r"<[^>]+>", "", m.group(1))
            name = html.unescape(title).strip()
    if not name:
        name = path.stem

    entries: list[PresetEntry] = []
    for row in _ROW_RE.findall(raw):
        nm = _NAME_RE.search(row)
        if not nm:
            continue
        display = html.unescape(re.sub(r"<[^>]+>", "", nm.group(1))).strip()
        if not display:
            continue
        local = _META_RE.search(row)
        sid = _ID_RE.search(row)
        if local:
            entries.append(
                PresetEntry(
                    name=display,
                    source="local",
                    local_folder=local.group(2).strip(),
                )
            )
        elif sid:
            entries.append(PresetEntry(name=display, source="steam", workshop_id=sid.group(1)))
        else:
            entries.append(PresetEntry(name=display, source="steam"))
    return name, entries


# ---------------------------------------------------------------- 仓储
class ModRepo:
    def __init__(self, env: ScriptEnv) -> None:
        self.env = env

    # -- 目录 ---------------------------------------------------------
    def dir_for(self, kind: str) -> Path:
        if kind == KIND_CLIENT:
            return self.env.mods_dir
        if kind == KIND_SERVER:
            return self.env.server_mods_dir
        if kind == KIND_TRASH:
            return self.env.trash_dir
        raise ValueError(kind)

    def ensure(self, kind: str) -> Path:
        d = self.dir_for(kind)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def path_of(self, kind: str, name: str) -> Path:
        return self.dir_for(kind) / name

    # -- 扫描 ---------------------------------------------------------
    def scan(self, kind: str, with_size: bool = True) -> list[ModInfo]:
        d = self.dir_for(kind)
        if not d.is_dir():
            return []
        out: list[ModInfo] = []
        try:
            for entry in sorted(os.scandir(d), key=lambda e: e.name.lower()):
                if not entry.is_dir() or entry.name.startswith("_"):
                    continue
                p = Path(entry.path)
                try:
                    st = entry.stat()
                except OSError:
                    continue
                info = ModInfo(name=entry.name, path=p, mtime=st.st_mtime)
                if with_size:
                    info.size = dir_size(p)
                info.has_addons = (p / "addons").is_dir()
                info.has_keys = (p / "keys").is_dir()
                out.append(info)
        except OSError:
            pass
        return out

    # -- 来源记录 -----------------------------------------------------
    def _origins_path(self) -> Path:
        return self.env.trash_dir / ORIGIN_FILE

    def _load_origins(self) -> dict[str, str]:
        p = self._origins_path()
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_origins(self, data: dict[str, str]) -> None:
        try:
            self._origins_path().parent.mkdir(parents=True, exist_ok=True)
            self._origins_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def origin_of(self, name: str) -> str:
        return self._load_origins().get(name, MOD_DIR)

    # -- 移动 ---------------------------------------------------------
    def move_to_trash(self, name: str, from_kind: str) -> tuple[bool, str]:
        src = self.path_of(from_kind, name)
        dst = self.env.trash_dir / name
        if not src.is_dir():
            return False, f"源目录不存在：{src}"
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                return False, f"A_NeedDel 中已存在同名模组：{name}"
            shutil.move(str(src), str(dst))
        except OSError as exc:
            return False, f"移动失败：{exc}"
        origins = self._load_origins()
        origins[name] = self.dir_for(from_kind).name
        self._save_origins(origins)
        return True, f"{name} → A_NeedDel（下次初始化时移除其签名与 Key）"

    def restore(self, name: str) -> tuple[bool, str]:
        src = self.env.trash_dir / name
        if not src.is_dir():
            return False, f"待删除区不存在该模组：{name}"
        target_dir_name = self.origin_of(name)
        dst_root = self.env.root / target_dir_name
        if dst_root.name not in (MOD_DIR, SERVER_MOD_DIR):
            dst_root = self.env.mods_dir
        dst_root.mkdir(parents=True, exist_ok=True)
        dst = dst_root / name
        if dst.exists():
            return False, f"{dst_root.name} 中已存在同名模组，无法还原"
        try:
            shutil.move(str(src), str(dst))
        except OSError as exc:
            return False, f"还原失败：{exc}"
        origins = self._load_origins()
        origins.pop(name, None)
        self._save_origins(origins)
        return True, f"{name} 已还原到 {dst_root.name}"

    def remove_forever(self, kind: str, name: str) -> tuple[bool, str]:
        target = self.path_of(kind, name)
        if not target.is_dir():
            return False, "目录不存在"
        try:
            shutil.rmtree(target)
        except OSError as exc:
            return False, f"删除失败：{exc}"
        if kind == KIND_TRASH:
            origins = self._load_origins()
            origins.pop(name, None)
            self._save_origins(origins)
        return True, f"{name} 已从磁盘删除"

    # -- 命名净化 -----------------------------------------------------
    @staticmethod
    def sanitize(name: str) -> str:
        cleaned = _FORBIDDEN.sub("", name).strip()
        if not cleaned:
            cleaned = "mod"
        if not cleaned.startswith("@"):
            cleaned = "@" + cleaned
        return cleaned

    # -- 安装 ---------------------------------------------------------
    def install_folder(
        self,
        src: Path,
        kind: str = KIND_CLIENT,
        sanitize: bool = True,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> tuple[bool, str]:
        if not src.is_dir():
            return False, f"不是有效目录：{src}"
        target_root = self.ensure(kind)
        name = src.name
        if sanitize:
            name = self.sanitize(name)
        dst = target_root / name
        if dst.exists():
            return False, f"{target_root.name} 中已存在 {name}"
        try:
            _copy_tree(src, dst, progress)
        except OSError as exc:
            return False, f"复制失败：{exc}"
        note = f"{name} 已复制到 {target_root.name}"
        if not (dst / "addons").is_dir():
            note += "（注意：未发现 addons 目录，可能不是标准模组）"
        return True, note

    # -- 从模组更新校验目录替换（更新模组） ----------------------------
    def replace_from_workshop(
        self,
        name: str,
        src: Path,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> tuple[bool, str]:
        """更新模组：旧版移入 A_NeedDel，新版本从 !Workshop 复制到 A_Mods。

        随后由调用方执行初始化脚本，让签名与密钥同步到服务器目录。
        """
        if not src.is_dir():
            return False, f"更新源不存在：{src}"
        dst = self.env.mods_dir / name
        trash = self.env.trash_dir
        try:
            trash.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"无法创建 A_NeedDel：{exc}"

        target_trash = trash / name
        moved_old = False
        if dst.exists():
            if target_trash.exists():
                target_trash = trash / f"{name}__old_{time.strftime('%Y%m%d%H%M%S')}"
            try:
                shutil.move(str(dst), str(target_trash))
            except OSError as exc:
                return False, f"移动旧模组失败：{exc}"
            moved_old = True

        try:
            _copy_tree(src, dst, progress)
        except OSError as exc:
            # 顺序是「先处理旧的，再放新的」。新版本没复制成功时不能让 A_Mods 空着，
            # 否则服务器会少一个模组；这里把旧版本原样移回来，保持可用状态。
            rollback = ""
            if moved_old:
                try:
                    if dst.exists():
                        shutil.rmtree(dst, ignore_errors=True)
                    shutil.move(str(target_trash), str(dst))
                    rollback = "，旧版本已回滚到 A_Mods"
                except OSError:
                    rollback = f"，旧版本仍在 {trash.name}/{target_trash.name}，请手动移回"
            return False, f"复制新模组失败：{exc}{rollback}"

        origins = self._load_origins()
        origins.pop(name, None)
        self._save_origins(origins)
        return True, f"{name} 已更新（旧版本移入 A_NeedDel）"

    def resolve_preset(self, preset: Path, workshop: Path | None) -> PresetResult:
        preset_name, entries = parse_preset(preset)
        result = PresetResult(preset_name=preset_name, entries=entries)
        index: dict[str, Path] = {}
        if workshop and workshop.is_dir():
            try:
                for e in os.scandir(workshop):
                    if e.is_dir():
                        index[e.name.lower()] = Path(e.path)
            except OSError:
                pass

        for ent in entries:
            candidates = [ent.name, "@" + ent.name, ent.local_folder, ent.workshop_id]
            if ent.local_folder:
                candidates.append(ent.local_folder.lstrip("@"))
            if ent.workshop_id:
                candidates.append("@" + ent.workshop_id)
            for cand in candidates:
                if not cand:
                    continue
                hit = index.get(cand.lower()) or index.get(cand.lower().lstrip("@"))
                if hit is None:
                    # 宽松匹配：忽略 @ 前缀与常见分隔符差异
                    key = re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", cand.lower())
                    for k, v in index.items():
                        if re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", k) == key:
                            hit = v
                            break
                if hit is not None:
                    ent.resolved = hit
                    ent.exists = True
                    break
        return result

    def install_preset(
        self,
        preset: Path,
        workshop: Path | None,
        kind: str = KIND_CLIENT,
        sanitize: bool = True,
        progress: Callable[[int, int, str], None] | None = None,
        skip_existing: bool = True,
    ) -> dict[str, list[str]]:
        result = self.resolve_preset(preset, workshop)
        target_root = self.ensure(kind)
        report: dict[str, list[str]] = {"copied": [], "skipped": [], "missing": []}

        todo = result.found
        # 每个模组的体积只统计一次：整合包动辄数 GB，重复 walk 会明显拖慢进度
        sizes: dict[int, int] = {}
        total_bytes = 0
        for idx, ent in enumerate(todo):
            if ent.resolved:
                sz = dir_size(ent.resolved)
                sizes[idx] = sz
                total_bytes += sz
            else:
                sizes[idx] = 0
        done = 0

        for idx, ent in enumerate(todo):
            assert ent.resolved is not None
            name = self.sanitize(ent.name) if sanitize else ent.name
            dst = target_root / name
            if dst.exists() and skip_existing:
                report["skipped"].append(ent.name)
                done += sizes.get(idx, 0)
                if progress:
                    progress(done, max(total_bytes, 1), ent.name)
                continue
            try:
                _copy_tree(
                    ent.resolved,
                    dst,
                    # 子进度：把单个模组的字节换算成全预设的绝对值，进度条才连续
                    (
                        lambda d, _t, m, _i=idx: progress(
                            done + min(d, sizes.get(_i, 0)), max(total_bytes, 1), m
                        )
                    )
                    if progress
                    else None,
                )
                report["copied"].append(ent.name)
            except OSError:
                report["missing"].append(ent.name)
            except Exception as exc:  # noqa: BLE001 - 单个模组出错不影响其余模组
                print(f"[mods] 安装 {ent.name} 出错：{type(exc).__name__}: {exc}")
                report["missing"].append(ent.name)
            done += sizes.get(idx, 0)
            if progress:
                progress(done, max(total_bytes, 1), ent.name)

        report["missing"].extend(e.name for e in result.missing)
        return report

    # -- 预设存档 -----------------------------------------------------
    def save_preset_record(self, name: str, entries: Iterable[PresetEntry], out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r'[\\/:*?"<>|]+', "_", name) or "preset"
        path = out_dir / f"{safe}.json"
        payload = {
            "name": name,
            "mods": [
                {
                    "name": e.name,
                    "source": e.source,
                    "workshop_id": e.workshop_id,
                    "local_folder": e.local_folder,
                }
                for e in entries
            ],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


def _copy_tree(src: Path, dst: Path, progress: Callable[[int, int, str], None] | None) -> None:
    """带进度回调的目录复制（保留时间戳，容忍长路径）。

    进度必须**节流**：一个 1 GB 的模组有上万个文件，逐文件发信号会让主线程
    忙于刷新进度条，表现为「导入预设卡死」。这里按"每 1% 或每 120 ms"上报一次。

    另外禁止「源 = 目标」或「目标在源内部」：把 !Workshop 误填成 A_Mods 时，
    copytree 会边读边写同一个目录，最终卡死或把目录套娃。
    """
    src_r, dst_r = src.resolve(), dst.resolve()
    if src_r == dst_r:
        raise OSError(f"源目录与目标目录相同：{src}")
    if dst_r.is_relative_to(src_r):
        raise OSError(f"目标目录在源目录内部：{dst}")
    if progress is None:
        shutil.copytree(src, dst, dirs_exist_ok=True)
        return
    total = max(dir_size(src), 1)
    step = max(total // 100, 1)
    done = 0
    reported = 0
    tick = time.monotonic()
    for root, dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            s = Path(root) / f
            d = dst / rel / f
            try:
                shutil.copy2(s, d)
                done += s.stat().st_size
            except OSError:
                continue
            now = time.monotonic()
            if done - reported >= step or now - tick >= 0.12:
                reported = done
                tick = now
                progress(done, total, f)
    progress(done, total, "")       # 收尾：进度条落到 100%
