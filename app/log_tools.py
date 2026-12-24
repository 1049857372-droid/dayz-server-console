"""日志 / 缓存清理核心（全部内置实现，不调用外部 exe / bat）。

三个范围互不重叠：
* 客户端缓存：%LOCALAPPDATA%\\DayZ 根目录的崩溃转储 (*.mdmp)、临时文件 (*.tmp)、
  击杀缓存 (KillFeedClient.json)，以及 DataCache / cache 目录内的文件
  （只删文件，保留目录本身）；
* 客户端日志：%LOCALAPPDATA%\\DayZ 下递归的 *.log / *.rpt，跳过 DataCache / cache；
* 服务端日志：仅当前服务器的 A_Profiles 内递归的 *.log / *.RPT / *.ADM / *.mdmp。

所有删除都做边界校验：只能删除收集根目录内的文件；删除不进回收站，
因此 UI 提供「仅预演」先列清单。
"""
from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Callable

from .utils import human_size

Report = Callable[[str, str], None]

KIND_CACHE = "cache"
KIND_SERVER = "server"
KIND_CLIENT = "client"

# 客户端缓存根目录下直接清理的文件（大小写不敏感）
CACHE_ROOT_PATTERNS = ("KillFeedClient.json", "*.mdmp", "*.tmp")
# 客户端缓存目录（清空其中文件，保留目录本身）
CACHE_DIR_NAMES = ("DataCache", "cache")

CLIENT_LOG_PATTERNS = ("*.log", "*.rpt")
SKIP_DIRS = frozenset({"datacache", "cache"})
SERVER_LOG_PATTERNS = ("*.log", "*.rpt", "*.adm", "*.mdmp")

MAX_PREVIEW_LINES = 80


def local_dayz_dir() -> Path:
    """客户端本地目录：%LOCALAPPDATA%\\DayZ（与参考清理脚本一致）。"""
    base = os.environ.get("LOCALAPPDATA") or ""
    return Path(base) / "DayZ" if base else Path()


def _dedupe(files: list[Path]) -> list[Path]:
    seen: set[str] = set()
    out: list[Path] = []
    for f in files:
        key = str(f).lower()
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def _match_files(directory: Path, patterns: tuple[str, ...]) -> list[Path]:
    """目录顶层匹配（大小写不敏感），不递归。"""
    if not directory.is_dir():
        return []
    pats = [p.lower() for p in patterns]
    out: list[Path] = []
    try:
        for f in directory.iterdir():
            if f.is_file() and any(fnmatch.fnmatch(f.name.lower(), p) for p in pats):
                out.append(f)
    except OSError:
        pass
    return out


def _walk_matching(directory: Path, patterns: tuple[str, ...],
                   skip_dirs: frozenset[str] = frozenset()) -> list[Path]:
    """递归匹配文件（大小写不敏感），可跳过指定名字的子目录。"""
    if not directory.is_dir():
        return []
    pats = [p.lower() for p in patterns]
    out: list[Path] = []
    try:
        for root, dirs, files in os.walk(directory):
            if skip_dirs:
                dirs[:] = [d for d in dirs if d.lower() not in skip_dirs]
            for name in files:
                if any(fnmatch.fnmatch(name.lower(), p) for p in pats):
                    out.append(Path(root) / name)
    except OSError:
        pass
    return out


def _walk_files(directory: Path) -> list[Path]:
    """递归列出目录下所有文件。"""
    if not directory.is_dir():
        return []
    out: list[Path] = []
    try:
        for root, _dirs, files in os.walk(directory):
            for name in files:
                out.append(Path(root) / name)
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- 收集
def collect_client_cache(client_dir: Path) -> list[Path]:
    if not client_dir or not client_dir.is_dir():
        return []
    files: list[Path] = []
    for name in CACHE_DIR_NAMES:
        d = client_dir / name
        if d.is_dir():
            files.extend(_walk_files(d))
    files.extend(_match_files(client_dir, CACHE_ROOT_PATTERNS))
    return _dedupe(files)


def collect_client_logs(client_dir: Path) -> list[Path]:
    return _dedupe(_walk_matching(client_dir, CLIENT_LOG_PATTERNS, SKIP_DIRS))


def collect_server_logs(profiles_dir: Path) -> list[Path]:
    return _dedupe(_walk_matching(profiles_dir, SERVER_LOG_PATTERNS))


COLLECTORS = {
    KIND_CACHE: collect_client_cache,
    KIND_CLIENT: collect_client_logs,
    KIND_SERVER: collect_server_logs,
}


# ---------------------------------------------------------------- 执行
def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def clean(kind: str, client_dir: Path, profiles_dir: Path, dry: bool,
          report: Report) -> tuple[int, int, int, int]:
    """清理指定范围，返回 (匹配数, 匹配字节, 删除数, 释放字节)。"""
    if kind == KIND_SERVER:
        root = Path(profiles_dir) if profiles_dir else Path()
        label = "服务端 A_Profiles"
    else:
        root = Path(client_dir) if client_dir else Path()
        label = "客户端 %LOCALAPPDATA%\\DayZ"

    if not root or not root.is_dir():
        report("warn", f"未找到{label}目录：{root if root else '（未设置）'}")
        return 0, 0, 0, 0

    files = COLLECTORS[kind](root)
    total = sum(_size(f) for f in files)
    report("dim", f"扫描目录：{root}（匹配 {len(files)} 个文件，合计 {human_size(total)}）")

    if not files:
        report("dim", "没有需要清理的文件")
        return 0, 0, 0, 0

    if dry:
        for f in files[:MAX_PREVIEW_LINES]:
            report("dim", f"· {f}（{human_size(_size(f))}）")
        if len(files) > MAX_PREVIEW_LINES:
            report("dim", f"… 其余 {len(files) - MAX_PREVIEW_LINES} 个未逐条列出")
        report("ok", f"预演完成：匹配 {len(files)} 个文件，合计 {human_size(total)}；未删除任何文件")
        return len(files), total, 0, 0

    deleted = 0
    freed = 0
    for f in files:
        if not _inside(f, root):
            report("warn", f"跳过（不在允许目录内）：{f}")
            continue
        try:
            size = _size(f)
            f.unlink()
            deleted += 1
            freed += size
            report("ok", f"已删除 {f}")
        except OSError as exc:
            report("warn", f"跳过（占用或无权限）：{f}：{exc}")
    report("ok", f"清理完成：删除 {deleted} 个文件，释放 {human_size(freed)}")
    return len(files), total, deleted, freed
