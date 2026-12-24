"""通用工具函数：编码探测、路径展示、资源管理器调用等。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_CONSOLE = 0x00000010 if os.name == "nt" else 0


def read_text_auto(path: Path) -> tuple[str, str]:
    """按 UTF-8 → GBK 顺序探测读取文本，返回 (文本, 使用的编码)。"""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def decode_console(data: bytes) -> str:
    """解码子进程输出（中文 Windows 控制台以 GBK 为主）。"""
    for enc in ("gbk", "utf-8"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("gbk", errors="replace")


def human_size(num: int) -> str:
    if num <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num)
    for u in units:
        if val < 1024 or u == units[-1]:
            return f"{val:.0f} {u}" if u == "B" else f"{val:.1f} {u}"
        val /= 1024
    return f"{val:.1f} TB"


def dir_size(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += (Path(root) / f).stat().st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total


def is_ascii_path(p: str) -> bool:
    try:
        p.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


# ---------------------------------------------------------------- DayZ 地图目录
# 判据来自真实服务端布局：mpmissions/<地图名>/ 下必须有 db 目录，db 里放
# types.xml / globals.xml / events.xml 等经济配置。只判断"目录存在"会把
# mpmissions 这个父目录也算成有效地图，服务器启动时就会报找不到 mission。
MAP_DB_DIR = "db"
MAP_DB_FILES = ("types.xml", "globals.xml", "events.xml", "economy.xml", "messages.xml")
MAP_CORE_FILES = ("init.c", "mapgrouppos.xml", "cfgeconomycore.xml")


def looks_like_map(path: Path | str) -> bool:
    """目录本身是否是 DayZ 地图目录（只看这一层，不向下递归）。"""
    p = Path(path)
    try:
        if not p.is_dir():
            return False
        db = p / MAP_DB_DIR
        if db.is_dir():
            return any((db / name).is_file() for name in MAP_DB_FILES)
        # 极少数精简地图没有 db，退回用 init.c + 地图分组文件确认
        return (p / "init.c").is_file() and any((p / name).is_file() for name in MAP_CORE_FILES[1:])
    except OSError:
        return False


def map_dir_state(path: Path | str) -> tuple[str, str]:
    """判断路径是不是可用的地图目录，返回 (状态, 说明)。

    状态：
      ok        地图目录，可以直接写进 config.json 的 mpmissions
      missing   空值 / 不存在 / 不可访问
      container 是放地图的父目录（例如 mpmissions 本身），说明里给出候选地图
      bad       存在但不是地图目录
    """
    raw = str(path or "").strip()
    if not raw:
        return "missing", "尚未选择地图目录"
    p = Path(raw)
    try:
        if not p.is_dir():
            return "missing", f"目录不存在：{p}"
    except OSError:
        return "missing", "路径无法访问"
    if looks_like_map(p):
        return "ok", ""
    try:
        children = [c for c in p.iterdir() if c.is_dir()]
    except OSError:
        children = []
    maps = [c.name for c in children if looks_like_map(c)]
    if maps:
        shown = "、".join(maps[:3]) + ("…" if len(maps) > 3 else "")
        return "container", f"这是地图上级目录，请选择里面的具体地图：{shown}"
    if (p / MAP_DB_DIR).is_dir():
        return "bad", "db 目录里没有 types.xml / globals.xml，地图配置不完整"
    return "bad", "不是地图目录：缺少 db 文件夹（DayZ 地图必备）"


def find_maps(parent: Path | str) -> list[Path]:
    """列出一个目录下所有看起来是地图的子目录。"""
    p = Path(parent)
    try:
        if not p.is_dir():
            return []
        return sorted((c for c in p.iterdir() if c.is_dir() and looks_like_map(c)), key=lambda x: x.name.lower())
    except OSError:
        return []


def open_in_explorer(target: Path | str) -> None:
    """在资源管理器中打开目录（或选中文件）。"""
    target = Path(target)
    if not target.exists():
        return
    if sys.platform == "win32":
        if target.is_dir():
            os.startfile(str(target))  # noqa: S606
        else:
            subprocess.Popen(["explorer", "/select,", str(target)])
    else:  # pragma: no cover - 仅 Windows 目标
        subprocess.Popen(["xdg-open", str(target)])


def reveal_path(target: Path | str) -> None:
    target = Path(target)
    if target.is_file() and sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(target)])
    else:
        open_in_explorer(target.parent if target.is_file() else target)


def running_dayz_pids() -> list[int]:
    """查询 DayZServer_x64.exe 的进程号列表。"""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq DayZServer_x64.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=8,
        )
        text = decode_console(out.stdout or b"")
    except (OSError, subprocess.SubprocessError):
        return []
    pids: list[int] = []
    for line in text.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower().startswith("dayzserver"):
            try:
                pids.append(int(parts[1]))
            except ValueError:
                continue
    return pids


def kill_pid_tree(pid: int) -> None:
    if os.name != "nt":
        return
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)],
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
    )


def kill_image(image: str) -> None:
    if os.name != "nt":
        return
    subprocess.run(
        ["taskkill", "/F", "/IM", image],
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
    )
