"""新架构核心（无 UI 依赖）：Workspace 双模式 / Junction 挂载 / 预设 / 启动参数。

设计（2026-12-17 重构，用户提供最终定义）：
* 完全不要外置脚本，全部内置；
* 「工作区」双模式：
    - internal（独立）：在软件根目录建工作文件夹，含 A_Mods / A_ServerMods /
      A_Profiles / CFG / 地图任务文件夹；
    - server（服务器）：在服务器目录建 A_Mods / A_ServerMods / A_Profiles，
      CFG 与地图任务直接用服务器里的；
  ★ 每个路径都可在设置里单独覆盖。
* 模组源 = DayZ\\!Workshop（兼容旧「模组」目录）：加载预设→扫描实体→建 junction；
* 切预设 = 重建 A_Mods / A_ServerMods 链接（不再需要卸载区 / 初始化）；
* 启动参数全内置：独立模式用 -mission=<工作区地图目录> 读工作区副本；
  服务器模式不传 -mission=，由 serverDZ.cfg 的 template 在服务器里解析。
"""
from __future__ import annotations

import html as html_mod
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

# ---------------------------------------------------------------- 常量
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
CREATE_NO_WINDOW = 0x08000000

A_MODS = "A_Mods"
A_SERVER_MODS = "A_ServerMods"
A_PROFILES = "A_Profiles"
MISSIONS_DIR = "mpmissions"
WORK_DIR_NAME = "DAYZ_start"
# 从服务器任务目录复制进工作区时要跳过的软件自有目录：备份/（备份清单+原版+各预设档）
# 与 CE 临时备份目录。它们属于「原配置目录」，复制过去会把旧预设/旧原版带进新工作区
# （表现：全新软件首次启动就冒出旧预设）。
MISSION_COPY_SKIP_DIRS = {"备份", "_ce_backups"}

SERVER_EXE_NAME = "DayZServer_x64.exe"
DEFAULT_CFG = "serverDZ.cfg"
BUILTIN_CFG_DIR = "defaults"     # 内置 CFG 模板目录：<软件根>/data/defaults/serverDZ.cfg

SETTINGS_JSON = "console_v2.json"
PRESETS_JSON = "presets_v2.json"
MAPS_JSON = "maps_v2.json"
LINKS_JSON = "links_v2.json"
MOD_NOTES_JSON = "mod_notes.json"

MODE_INTERNAL = "internal"
MODE_SERVER = "server"


def _run(cmd: list[str]) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
    except OSError as exc:
        return False, str(exc)
    out = (p.stdout + p.stderr).decode("gbk", "ignore").strip()
    return p.returncode == 0, out


# ---------------------------------------------------------------- Junction
def is_link(path: Path) -> bool:
    """是否为目录联接 / 符号链接（重解析点）。"""
    try:
        st = os.lstat(str(path))
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def link_target(path: Path) -> str:
    """链接目标的原始字符串。"""
    try:
        return os.readlink(str(path))
    except OSError:
        return ""


def link_target_real(path: Path) -> str:
    """规范化目标路径（剥 \\\\?\\ 前缀），可与真实目录比较。"""
    t = link_target(path)
    if t.startswith("\\\\?\\UNC\\"):
        return "\\\\" + t[8:]
    if t.startswith("\\\\?\\"):
        return t[4:]
    return t


def make_link(link: Path, target: Path) -> tuple[bool, str]:
    """建目录联接（mklink /J），普通用户权限即可。"""
    link.parent.mkdir(parents=True, exist_ok=True)
    ok, out = _run(["cmd", "/c", "mklink", "/J", str(link), str(target)])
    return ok and is_link(link), out


def remove_link(path: Path) -> tuple[bool, str]:
    """只拆链接本身，绝不进入目标目录。"""
    if not is_link(path):
        return False, "not a link"
    ok, out = _run(["cmd", "/c", "rmdir", str(path)])
    return ok, out


def links_in(directory: Path) -> dict[str, str]:
    """目录内所有链接：{名称: 规范目标}。"""
    out: dict[str, str] = {}
    if not directory.is_dir():
        return out
    try:
        for p in directory.iterdir():
            if is_link(p):
                out[p.name] = link_target_real(p)
    except OSError:
        pass
    return out


def _same_dir(a: str | Path, b: str | Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


# ---------------------------------------------------------------- 设置
class Settings:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / SETTINGS_JSON
        self.data: dict = {}
        self.load()

    @staticmethod
    def defaults() -> dict:
        """设置默认值（清零 / 首次运行的基准）。"""
        return {
            "server_root": "",           # 服务器目录（含 DayZServer_x64.exe）
            "workspace_mode": "",        # internal | server（空=首次询问）
            "work_dir": "",              # internal 模式的工作文件夹（空=软件根/DAYZ_start）
            "mod_repo": "",              # 主模组源（空=自动探测 !Workshop / 模组）
            "mod_repo_custom": "",       # 自定义模组源（选填：主模组源找不到时按同名文件夹兜底）
            "port": "2302",
            "close_action": "",
            # 五项路径覆盖（空=跟随 workspace_mode）
            "path_mods": "",
            "path_server_mods": "",
            "path_profiles": "",
            "path_cfg": "",
            "path_missions": "",
        }

    def load(self) -> None:
        defaults = self.defaults()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
            if isinstance(raw, dict):
                defaults.update(raw)
        except (OSError, json.JSONDecodeError):
            pass
        self.data = defaults

    def reset(self) -> None:
        """清零：恢复全部默认设置并写盘（不含预设库 / 地图绑定文件）。"""
        self.data = self.defaults()
        self.save()

    def save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=4), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value

    @property
    def app_root(self) -> Path:
        """软件根目录 = data 的父目录。"""
        return self.data_dir.parent

    @property
    def server_root(self) -> Path:
        return Path(str(self.get("server_root") or ""))

    @property
    def mode(self) -> str:
        return str(self.get("workspace_mode") or "")


# ---------------------------------------------------------------- 工作区
@dataclass
class Workspace:
    """五种工作位置的统一抽象。所有路径都可在设置里覆盖。"""
    server_root: Path
    app_root: Path
    mode: str
    work_dir: Path
    mods_dir: Path
    server_mods_dir: Path
    profiles_dir: Path
    cfg_dir: Path
    cfg_path: Path
    missions_dir: Path
    shared_mods_dir: bool = False  # server 模式：模组直接挂在服务器根目录，两目录合一
    valid: bool = False
    problems: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)   # 提醒（不阻塞使用，例如服务器无 mpmissions）

    def ensure_dirs(self) -> None:
        dirs = {self.mods_dir, self.server_mods_dir, self.profiles_dir,
                self.cfg_dir, self.missions_dir}
        for d in dirs:
            try:
                d.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass

    def summary(self) -> dict[str, str]:
        return {
            "模组目录": str(self.mods_dir),
            "服务端模组目录": str(self.server_mods_dir),
            "A_Profiles": str(self.profiles_dir),
            "CFG": str(self.cfg_path),
            "地图任务": str(self.missions_dir),
        }


def build_workspace(settings: Settings) -> Workspace:
    """按 mode 构造工作区；五项路径可被单独覆盖。"""
    server = settings.server_root
    app_root = settings.app_root
    mode = settings.mode or MODE_SERVER
    work_dir = Path(str(settings.get("work_dir") or "")) if settings.get("work_dir") else (app_root / WORK_DIR_NAME)

    # 默认五个位置
    if mode == MODE_INTERNAL:
        base = work_dir
        mods = base / A_MODS
        smods = base / A_SERVER_MODS
        profiles = base / A_PROFILES
        cfg_dir = base                    # serverDZ.cfg 直接放工作目录根，不建 CFG 子目录
        cfg = base / DEFAULT_CFG
        missions = base / MISSIONS_DIR
    else:  # server：模组直接挂在服务器根目录，不建 A_Mods / A_ServerMods
        base = server
        mods = server                    # 客户端模组链接直接建在服务器根
        smods = server                   # 服务端模组链接也建在服务器根（同一处）
        profiles = base / A_PROFILES     # 只有 Profiles 仍在服务器目录内单独建
        cfg_dir = server
        cfg = server / DEFAULT_CFG
        missions = base / MISSIONS_DIR

    # 覆盖
    def ov(key: str, default: Path) -> Path:
        val = str(settings.get(key) or "").strip()
        return Path(val) if val else default

    mods = ov("path_mods", mods)
    smods = ov("path_server_mods", smods)
    profiles = ov("path_profiles", profiles)
    cfg = ov("path_cfg", cfg)
    missions = ov("path_missions", missions)

    problems: list[str] = []
    if not server.is_dir():
        problems.append(f"服务器目录不存在：{server}")
    elif not (server / SERVER_EXE_NAME).is_file():
        problems.append(f"未找到 {SERVER_EXE_NAME}：{server}")

    notices: list[str] = []
    if mode == MODE_INTERNAL and server.is_dir():
        mp = server / MISSIONS_DIR
        if not mp.is_dir():
            notices.append("服务器无 mpmissions 地图任务文件，需手动配置")
        elif not any(p.is_dir() and (p / "db").is_dir() for p in _safe_iter(mp)):
            notices.append("服务器 mpmissions 里没有地图任务，需手动配置")

    return Workspace(
        server_root=server, app_root=app_root, mode=mode, work_dir=work_dir,
        mods_dir=mods, server_mods_dir=smods, profiles_dir=profiles,
        cfg_dir=cfg.parent, cfg_path=cfg, missions_dir=missions,
        shared_mods_dir=(mods == smods),
        valid=not problems, problems=problems, notices=notices,
    )


# ---------------------------------------------------------------- 模组源
def detect_mod_repo(server_root: Path, override: str = "") -> Path:
    """定位模组实体仓库。

    优先用户手填；否则按 DayZ\\!Workshop → 服务器同级 !Workshop → 旧「模组」 顺序探测。
    """
    if override:
        p = Path(override)
        if p.is_dir():
            return p
    candidates = [
        server_root.parent / "DayZ" / "!Workshop",
        server_root / "!Workshop",
        server_root.parent / "!Workshop",
        server_root.parent / "模组",
        server_root / "模组",
        server_root.parent.parent / "模组",
        server_root.parent / "DayZ",
    ]
    for c in candidates:
        if c.is_dir() and any(p.is_dir() and p.name.startswith("@") for p in _safe_iter(c)):
            return c
    return candidates[0]


def mod_repos(settings: Settings) -> list[Path]:
    """本次可用的模组源列表：[主模组源, 自定义模组源]。

    * 主模组源 = detect_mod_repo（设置里的 mod_repo，空时自动探测）；
    * 自定义模组源（设置 mod_repo_custom，选填）：填了且目录存在、且与主模组源
      不是同一个目录时才追加。加载预设时主源找不到的模组（例如预设里标为 Local
      的本地模组），会到这个源里按同名文件夹再找一次。
    """
    primary = detect_mod_repo(settings.server_root, settings.get("mod_repo", ""))
    out = [primary]
    custom = str(settings.get("mod_repo_custom", "") or "").strip()
    if custom:
        p = Path(custom)
        if p.is_dir():
            same = False
            if primary.is_dir():
                try:
                    same = p.resolve() == primary.resolve()
                except OSError:
                    same = False
            if not same:
                out.append(p)
    return out


# ---------------------------------------------------------------- Steam 自动识别
# 以 Steam 安装目录为核心：找 Steam → libraryfolders.vdf 全部库 →
#   · 服务器目录：<库>/steamapps/common/DayZServer（含 DayZServer_x64.exe）
#   · 模组源目录：<库>/steamapps/common/DayZ/!Workshop（含 @XXX 模组）
DAYZ_CLIENT_APPID = "221100"
_DAYZ_SERVER_COMMON = ("DayZServer", "DayZ Server")
_VDF_PATH_RE = re.compile(r'"path"\s+"((?:[^"\\]|\\.)*)"', re.I)
_VDF_IDX_RE = re.compile(r'"\d+"\s+"((?:[^"\\]|\\.)*)"')


def _win_reg_steam_roots() -> list[Path]:
    """从 Windows 注册表读 Steam 安装目录（只读；非 Windows / 读不到返回空）。"""
    if os.name != "nt":
        return []
    out: list[Path] = []
    try:
        import winreg

        probes = (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        )
        for hive, sub, name in probes:
            try:
                with winreg.OpenKey(hive, sub) as key:
                    val, _typ = winreg.QueryValueEx(key, name)
                p = Path(str(val))
                if p.is_dir():
                    out.append(p)
            except OSError:
                continue
    except Exception:  # noqa: BLE001
        pass
    return out


def _common_steam_roots() -> list[Path]:
    """注册表读不到时的兜底：扫各磁盘根的几个常见 Steam 位置。"""
    try:
        drives = list(os.listdrives()) if hasattr(os, "listdrives") else [f"{c}:\\" for c in "CDEFGH"]
    except OSError:
        drives = [f"{c}:\\" for c in "CDEFGH"]
    rels = (
        os.path.join("Program Files (x86)", "Steam"),
        "Steam",
        os.path.join("games", "Steam"),
        "SteamLibrary",
    )
    out: list[Path] = []
    for d in drives:
        for rel in rels:
            try:
                p = Path(d) / rel
                if (p / "steamapps").is_dir():
                    out.append(p)
            except OSError:
                continue
    return out


def _unescape_vdf(s: str) -> str:
    return s.replace("\\\\", "\\")


def _vdf_library_paths(vdf: Path) -> list[Path]:
    """解析 Steam 的 libraryfolders.vdf，返回其中登记的库根目录（新旧格式都认）。"""
    try:
        text = vdf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    out: list[Path] = []
    seen: set[str] = set()
    for raw in _VDF_PATH_RE.findall(text):
        p = Path(_unescape_vdf(raw))
        try:
            if p.is_dir() and str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        except OSError:
            continue
    if not out:
        # 旧版 libraryfolders.vdf："1"  "D:\\SteamLibrary"
        for raw in _VDF_IDX_RE.findall(text):
            p = Path(_unescape_vdf(raw))
            try:
                if p.is_dir() and str(p).lower() not in seen:
                    seen.add(str(p).lower())
                    out.append(p)
            except OSError:
                continue
    return out


def _has_mod_dirs(p: Path) -> bool:
    try:
        return any(c.is_dir() and c.name.startswith("@") for c in p.iterdir())
    except OSError:
        return False


@dataclass
class SteamAssets:
    """从 Steam 自动识别到的 DayZ 相关目录。"""
    steam_roots: list[Path] = field(default_factory=list)
    libraries: list[Path] = field(default_factory=list)
    server_dirs: list[Path] = field(default_factory=list)   # 含 DayZServer_x64.exe 的服务器目录
    repo_dirs: list[Path] = field(default_factory=list)     # 含 @XXX 模组的 !Workshop 目录

    @property
    def server_dir(self) -> Path | None:
        return self.server_dirs[0] if self.server_dirs else None

    @property
    def repo_dir(self) -> Path | None:
        return self.repo_dirs[0] if self.repo_dirs else None


def _norm_dir(p: Path) -> Path:
    """尽量规范成真实路径（Windows 下统一大小写）；失败就用原样。"""
    try:
        return Path(p).resolve()
    except OSError:
        return Path(p)


def detect_steam_assets(steam_roots=None, *, use_registry: bool = True) -> SteamAssets:
    """以 Steam 安装目录为核心，自动识别 DayZ 服务器目录与模组源目录。

    * Steam 根：注册表（HKCU/HKLM）→ 各磁盘常见路径兜底；
    * 读 ``steamapps/libraryfolders.vdf`` 得到全部 Steam 库；
    * 每个库里找：
        - 服务器：``steamapps/common/DayZServer``（或 ``DayZ Server``，须含 DayZServer_x64.exe）
        - 模组源：``steamapps/common/DayZ/!Workshop``（含 @XXX 目录；没有 !Workshop 时退而看 DayZ 根目录）
    传入 ``steam_roots`` 时只用给定目录（测试用，不读注册表、不扫磁盘）。
    """
    out = SteamAssets()
    if steam_roots is not None:
        roots = [Path(r) for r in steam_roots]
    else:
        roots = []
        if use_registry:
            roots.extend(_win_reg_steam_roots())
        roots.extend(_common_steam_roots())
    seen_root: set[str] = set()
    for r in roots:
        r = _norm_dir(r)
        key = str(r).lower()
        if key not in seen_root and r.is_dir():
            seen_root.add(key)
            out.steam_roots.append(r)
    if not out.steam_roots:
        return out

    libs: list[Path] = []
    seen_lib: set[str] = set()
    for root in out.steam_roots:
        cands: list[Path] = [root]
        cands.extend(_vdf_library_paths(root / "steamapps" / "libraryfolders.vdf"))
        cands.extend(_vdf_library_paths(root / "config" / "libraryfolders.vdf"))
        for cand in cands:
            cand = _norm_dir(cand)
            key = str(cand).lower()
            if key not in seen_lib and cand.is_dir():
                seen_lib.add(key)
                libs.append(cand)
    out.libraries = libs

    seen_srv: set[str] = set()
    seen_repo: set[str] = set()
    for lib in libs:
        common = lib / "steamapps" / "common"
        for name in _DAYZ_SERVER_COMMON:
            d = common / name
            try:
                ok = (d / SERVER_EXE_NAME).is_file()
            except OSError:
                ok = False
            if ok:
                d = _norm_dir(d)
                key = str(d).lower()
                if key not in seen_srv:
                    seen_srv.add(key)
                    out.server_dirs.append(d)
        dayz = common / "DayZ"
        for cand in (dayz / "!Workshop", dayz):
            try:
                ok = cand.is_dir() and _has_mod_dirs(cand)
            except OSError:
                ok = False
            if ok:
                cand = _norm_dir(cand)
                key = str(cand).lower()
                if key not in seen_repo:
                    seen_repo.add(key)
                    out.repo_dirs.append(cand)
                break
    return out


def _safe_iter(path: Path):
    try:
        return list(path.iterdir())
    except OSError:
        return []


def list_repo_mods(repo: Path) -> list[str]:
    if not repo.is_dir():
        return []
    return sorted((p.name for p in _safe_iter(repo) if p.is_dir() and p.name.startswith("@")), key=str.casefold)


def server_mods_in_repo(repo: Path) -> list[str]:
    """仓库里名字含 Server/server 的模组，供「服务端模组」快速挑选。"""
    return [n for n in list_repo_mods(repo) if "server" in n.lower()]


# ---------------------------------------------------------------- DayZ Launcher HTML 预设
# 旧版 DayZServerConsole 的真实解析规则，原样移植：
# html 里每条模组 = <tr data-type="ModContainer"> ... 显示名 + data-meta(local) 或 filedetails?id
@dataclass
class PresetEntry:
    name: str                 # 显示名
    source: str = ""          # local | steam
    workshop_id: str = ""
    local_folder: str = ""
    resolved: str = ""        # 在模组源里定位到的实体目录名（相对），空=未找到
    resolved_from: str = ""   # 定位到该模组的模组源目录（主源 / 自定义源），空=未找到

    @property
    def found(self) -> bool:
        return bool(self.resolved)


@dataclass
class PresetParseResult:
    preset_name: str = ""
    entries: list[PresetEntry] = field(default_factory=list)

    @property
    def found(self) -> list[PresetEntry]:
        return [e for e in self.entries if e.found]

    @property
    def missing(self) -> list[PresetEntry]:
        return [e for e in self.entries if not e.found]


_ROW_RE = re.compile(r"<tr[^>]*data-type\s*=\s*[\"']ModContainer[\"'][^>]*>(.*?)</tr>", re.S | re.I)
_NAME_RE = re.compile(r"data-type\s*=\s*[\"']DisplayName[\"'][^>]*>(.*?)</td>", re.S | re.I)
_META_RE = re.compile(r"data-meta\s*=\s*[\"']local:([^\"'|]*)\|([^\"'|]*)\|", re.I)
_ID_RE = re.compile(r"filedetails/\?id\s*=\s*(\d+)", re.I)
_TITLE_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)
_PRESETNAME_RE = re.compile(r"dayz:PresetName\"\s+content=\"([^\"]*)\"", re.I)


def _preset_name(raw: str, fallback: str) -> str:
    m = _PRESETNAME_RE.search(raw)
    if m:
        return html_mod.unescape(m.group(1)).strip()
    m = _TITLE_RE.search(raw)
    if m:
        return html_mod.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
    return fallback


def _norm_key(s: str) -> str:
    """宽松匹配键：忽略 @ 前缀与所有非字母数字/汉字字符。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", s.lower())


def _repo_index(repo: Path | None) -> dict[str, str]:
    """模组源实体索引：目录名（小写）→ 实际目录名。"""
    index: dict[str, str] = {}
    if repo and Path(repo).is_dir():
        for p in _safe_iter(Path(repo)):
            if p.is_dir():
                index.setdefault(p.name.lower(), p.name)
    return index


def _match_in_repo(ent: PresetEntry, index: dict[str, str]) -> str:
    """按 显示名 / 文件夹名 / workshop id / 宽松名 在一个模组源索引里找实体目录名。"""
    cands = [ent.name, "@" + ent.name, ent.local_folder, ent.workshop_id]
    if ent.local_folder:
        cands.append(ent.local_folder.lstrip("@"))
    if ent.workshop_id:
        cands.append("@" + ent.workshop_id)
    for cand in cands:
        if not cand:
            continue
        hit = index.get(cand.lower()) or index.get(cand.lower().lstrip("@"))
        if hit:
            return hit
    for cand in cands:
        if not cand:
            continue
        key = _norm_key(cand)
        if not key:
            continue
        for k, v in index.items():
            if _norm_key(k) == key:
                return v
    return ""


def resolve_html_preset(html_path: Path, repo: Path | None,
                        extra_repos: list[Path] | None = None) -> PresetParseResult:
    """解析 DayZ Launcher 导出的 .html 预设，并在模组源里定位实体目录。

    不使用粗暴的 @xxx 正则 —— html 里通常是「显示名 + workshop id」，
    真正能链接的是 !Workshop 里的实体目录名，所以必须按 id / 名字 / 宽松名匹配。

    extra_repos：自定义模组源（选填，可传 1 个或多个）。主模组源里找不到的条目
    （典型：预设里标为 Local 的本地模组，如 BM CAJAN），再到自定义模组源里按
    同名文件夹找；全部源都找不到才记为缺失。
    """
    raw = Path(html_path).read_text(encoding="utf-8", errors="replace")
    result = PresetParseResult(preset_name=_preset_name(raw, Path(html_path).stem))

    for row in _ROW_RE.findall(raw):
        nm = _NAME_RE.search(row)
        if not nm:
            continue
        display = html_mod.unescape(re.sub(r"<[^>]+>", "", nm.group(1))).strip()
        if not display:
            continue
        local = _META_RE.search(row)
        sid = _ID_RE.search(row)
        if local:
            ent = PresetEntry(display, "local", local_folder=local.group(2).strip())
        elif sid:
            ent = PresetEntry(display, "steam", workshop_id=sid.group(1))
        else:
            ent = PresetEntry(display, "steam")
        result.entries.append(ent)

    # 模组源顺序：主源 → 自定义源（去重）
    repos: list[Path] = []
    for r in [repo, *(extra_repos or [])]:
        if r is None:
            continue
        rp = Path(r)
        try:
            key = str(rp.resolve()).lower()
        except OSError:
            key = str(rp).lower()
        if key not in {str(x.resolve()).lower() if x.exists() else str(x).lower() for x in repos}:
            repos.append(rp)
    indexes: list[tuple[Path, dict[str, str]]] = [(r, _repo_index(r)) for r in repos]

    for ent in result.entries:
        for r, idx in indexes:
            hit = _match_in_repo(ent, idx)
            if hit:
                ent.resolved = hit
                ent.resolved_from = str(r)
                break
    return result


# ---------------------------------------------------------------- 预设
@dataclass
class Preset:
    name: str
    mods: list[str] = field(default_factory=list)         # → A_Mods
    server_mods: list[str] = field(default_factory=list)   # → A_ServerMods
    note: str = ""

    @staticmethod
    def norm_list(items) -> list[str]:
        out: list[str] = []
        for m in (items or []):
            n = str(m).strip().strip("\\/")
            if not n:
                continue
            if not n.startswith("@"):
                n = "@" + n
            if n not in out:
                out.append(n)
        return out

    def normalized_mods(self) -> list[str]:
        return self.norm_list(self.mods)

    def normalized_server_mods(self) -> list[str]:
        return self.norm_list(self.server_mods)


class PresetStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / PRESETS_JSON
        self.presets: dict[str, Preset] = {}
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        items = raw.get("presets", []) if isinstance(raw, dict) else raw if isinstance(raw, list) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            self.presets[name] = Preset(
                name,
                list(item.get("mods") or []),
                list(item.get("server_mods") or []),
                str(item.get("note") or ""),
            )

    def save(self) -> None:
        items = [
            {"name": p.name, "mods": p.normalized_mods(),
             "server_mods": p.normalized_server_mods(), "note": p.note}
            for p in self.presets.values()
        ]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"presets": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def upsert(self, name: str, mods: list[str], server_mods: list[str] | None = None,
               note: str | None = None) -> Preset:
        """新增/更新预设。note=None 表示保留原有备注（新建时为空）。"""
        nm = name.strip()
        old = self.presets.get(nm)
        if note is None:
            note = old.note if old is not None else ""
        p = Preset(nm, [str(m) for m in mods], [str(m) for m in (server_mods or [])], note)
        self.presets[p.name] = p
        self.save()
        return p

    def delete(self, name: str) -> bool:
        if name in self.presets:
            del self.presets[name]
            self.save()
            return True
        return False

    def get(self, name: str) -> Preset | None:
        return self.presets.get(name)

    def names(self) -> list[str]:
        return sorted(self.presets, key=str.casefold)

    def import_html(self, html_path: Path, name: str = "", repo: Path | None = None,
                    extra_repos: list[Path] | None = None) -> Preset:
        """兼容 DayZ Launcher .html 预设。

        正确解析：每条 = 显示名 + workshop id / 本地文件夹名。
        ★ 存进预设的必须是「模组源里的实体目录名」（resolved），_apply_one 用 repo/name 建链接。
        repo 为空时退化为显示名（仅供预览/没有模组源的场景）。
        extra_repos：自定义模组源（主源找不到时按同名文件夹兜底）。
        """
        result = resolve_html_preset(html_path, repo, extra_repos)
        mods = [e.resolved for e in result.found] if repo else [e.name for e in result.entries]
        return self.upsert(
            name.strip() or result.preset_name or Path(html_path).stem,
            mods, [], f"加载自 {Path(html_path).name}",
        )

    def import_launcher_json(self, json_path: Path, name: str = "") -> Preset | None:
        """兼容整合包启动器的 launcher_config.json。"""
        try:
            raw = json.loads(Path(json_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        mods = [Path(str(x)).name for x in (raw.get("mods") or [])]
        smods = [Path(str(x)).name for x in (raw.get("server_mods") or [])]
        return self.upsert(name.strip() or (Path(json_path).parent.name + "预设"), mods, smods,
                           f"导入自 {Path(json_path).name}")


class ModNoteStore:
    """模组备注表：{模组目录名: 备注文字}，保存在 data/mod_notes.json。

    备注按模组名全局保存（不跟预设走），同一模组在不同预设里看到的是同一条备注。
    """

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / MOD_NOTES_JSON
        self.notes: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        items = raw.get("notes", raw) if isinstance(raw, dict) else {}
        if isinstance(items, dict):
            for k, v in items.items():
                txt = str(v or "").strip()
                if k and txt:
                    self.notes[str(k)] = txt

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"notes": self.notes}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)
        except OSError:
            pass

    def get(self, name: str) -> str:
        return self.notes.get(str(name or ""), "")

    def set(self, name: str, text: str) -> None:
        key = str(name or "").strip()
        if not key:
            return
        txt = str(text or "").strip()
        if txt:
            self.notes[key] = txt
        else:
            self.notes.pop(key, None)
        self.save()


# ---------------------------------------------------------------- 友情链接（内置 + 自定义）
@dataclass
class QuickLink:
    """一条友情链接（名称 + 网址）。内置链接 builtin=True：不可删除、不可修改。"""
    name: str = ""
    url: str = ""
    builtin: bool = False


BILIBILI_URL = "https://space.bilibili.com/1886027?spm_id_from=333.788.0.0"

# 内置友情链接（写死在软件里，不可删除 / 不可修改）。
# ★ 以后要新增内置链接：直接往这个元组里追加 ("名称", "网址") 即可（顺序即显示顺序）。
#   网址留空 = 特殊动作：目前只有「请喝咖啡」→ 打开微信赞赏码弹窗。
BUILTIN_FRIEND_LINKS: tuple[tuple[str, str], ...] = (
    ("B站主页", BILIBILI_URL),
    ("请喝咖啡", ""),
)
# 兼容旧引用名
DEFAULT_QUICK_LINKS = BUILTIN_FRIEND_LINKS


def normalize_url(url: str) -> str:
    """补全网址：没有协议头时自动补 https://。"""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    return u


class LinkStore:
    """友情链接：内置链接写死在代码里（不可删除/修改），自定义链接存 data/links_v2.json（可增删改）。"""

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / LINKS_JSON
        self.links: list[QuickLink] = []
        self.load()

    def load(self) -> None:
        builtins = [QuickLink(n, u, True) for n, u in BUILTIN_FRIEND_LINKS]
        taken = {b.name for b in builtins}
        custom: list[QuickLink] = []
        try:
            if self.path.is_file():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                items = raw.get("links", []) if isinstance(raw, dict) else raw
                for it in items or []:
                    if not isinstance(it, dict):
                        continue
                    nm = str(it.get("name", "")).strip()
                    url = normalize_url(str(it.get("url", "")))
                    if not nm or not url or nm in taken:
                        continue
                    taken.add(nm)
                    custom.append(QuickLink(nm, url, False))
        except Exception:  # noqa: BLE001
            custom = []
        self.links = builtins + custom

    def save(self) -> None:
        """只落盘自定义链接；内置链接永远来自代码常量。"""
        custom = [{"name": l.name, "url": l.url} for l in self.links if not l.builtin]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps({"version": 1, "links": custom}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def items(self) -> list[QuickLink]:
        return [QuickLink(l.name, l.url, l.builtin) for l in self.links]

    def builtin_items(self) -> list[QuickLink]:
        return [QuickLink(l.name, l.url, True) for l in self.links if l.builtin]

    def custom_items(self) -> list[QuickLink]:
        return [QuickLink(l.name, l.url, False) for l in self.links if not l.builtin]

    def get(self, name: str) -> QuickLink | None:
        for l in self.links:
            if l.name == name:
                return l
        return None

    def add(self, name: str, url: str = "") -> tuple[bool, str]:
        """添加自定义链接。返回 (是否成功, 说明)。"""
        nm = (name or "").strip()
        u = normalize_url(url)
        if not nm:
            return False, "链接名称不能为空"
        if not u:
            return False, "网址不能为空"
        if any(l.name == nm for l in self.links):
            return False, f"已存在同名链接「{nm}」"
        self.links.append(QuickLink(nm, u, False))
        self.save()
        return True, f"已添加友情链接「{nm}」"

    def set_url(self, name: str, url: str, new_name: str = "") -> tuple[bool, str]:
        """修改自定义链接（内置链接不可修改）；new_name 为空表示不改名。"""
        link = self.get(name)
        if link is None:
            return False, f"链接「{name}」不存在"
        if link.builtin:
            return False, f"内置链接「{name}」不可修改"
        u = normalize_url(url)
        if not u:
            return False, "网址不能为空"
        nm = (new_name or "").strip() or link.name
        if nm != link.name and any(l.name == nm for l in self.links):
            return False, f"已存在同名链接「{nm}」"
        link.name = nm
        link.url = u
        self.save()
        return True, f"已更新友情链接「{nm}」"

    def remove(self, name: str) -> tuple[bool, str]:
        """删除自定义链接（内置链接不可删除）。"""
        link = self.get(name)
        if link is None:
            return False, f"链接「{name}」不存在"
        if link.builtin:
            return False, f"内置链接「{name}」不可删除"
        self.links = [l for l in self.links if l.name != name]
        self.save()
        return True, f"已删除友情链接「{name}」"


# ---------------------------------------------------------------- 更换地图（地图绑定 + 链接记录）
@dataclass
class MapBinding:
    """一张地图的绑定信息（相当于地图预设）。

    * preset   模组预设名（空=不切换预设）
    * profiles 模组配置文件夹路径（空=跟随工作区默认 A_Profiles）
    * cfg      CFG 文件路径（空=跟随工作区默认 serverDZ.cfg）
    """
    map: str = ""
    preset: str = ""
    profiles: str = ""
    cfg: str = ""

    def is_empty(self) -> bool:
        return not (self.preset or self.profiles or self.cfg)


@dataclass
class MapLink:
    """其它地图的链接记录（纯保存，不影响服务器）。"""
    name: str = ""
    link: str = ""


class MapStore:
    """长期保存：各地图绑定（preset/profiles/cfg）+ 自定义链接表（名称/链接）。

    文件：data/maps_v2.json，按地图目录名索引；与预设、设置相互独立。
    """

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / MAPS_JSON
        self.bindings: dict[str, MapBinding] = {}
        self.links: list[MapLink] = []
        self.load()

    def load(self) -> None:
        self.bindings = {}
        self.links = []
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        bmap = raw.get("bindings") or {}
        if isinstance(bmap, dict):
            for key, val in bmap.items():
                if not isinstance(val, dict):
                    continue
                name = str(key).strip()
                if not name:
                    continue
                self.bindings[name] = MapBinding(
                    map=name,
                    preset=str(val.get("preset") or "").strip(),
                    profiles=str(val.get("profiles") or "").strip(),
                    cfg=str(val.get("cfg") or "").strip(),
                )
        links = raw.get("links") or []
        if isinstance(links, list):
            for item in links:
                if not isinstance(item, dict):
                    continue
                nm = str(item.get("name") or "")
                lk = str(item.get("link") or "")
                if nm.strip() or lk.strip():
                    self.links.append(MapLink(nm, lk))

    def save(self) -> None:
        data = {
            "bindings": {
                name: {"preset": b.preset, "profiles": b.profiles, "cfg": b.cfg}
                for name, b in self.bindings.items()
            },
            "links": [{"name": l.name, "link": l.link} for l in self.links],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, map_name: str) -> MapBinding:
        b = self.bindings.get(str(map_name or "").strip())
        if b is None:
            return MapBinding(map=str(map_name or "").strip())
        return MapBinding(b.map, b.preset, b.profiles, b.cfg)

    def set_binding(self, binding: MapBinding) -> None:
        name = str(binding.map or "").strip()
        if not name:
            return
        clean = MapBinding(
            name,
            str(binding.preset or "").strip(),
            str(binding.profiles or "").strip(),
            str(binding.cfg or "").strip(),
        )
        if clean.is_empty():
            self.bindings.pop(name, None)
        else:
            self.bindings[name] = clean
        self.save()

    def set_links(self, links: list[MapLink]) -> None:
        out: list[MapLink] = []
        for item in links or []:
            nm = str(item.name).strip()
            lk = str(item.link).strip()
            if nm or lk:
                out.append(MapLink(nm, lk))
        self.links = out
        self.save()


# ---------------------------------------------------------------- 挂载
@dataclass
class ApplyReport:
    created: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # 变更明细（人读的一行行说明：什么从什么变成了什么），用于「保存并立即生效」的结果记录
    changes: list[str] = field(default_factory=list)

    def merge(self, other: "ApplyReport") -> None:
        self.created += other.created
        self.removed += other.removed
        self.kept += other.kept
        self.missing += other.missing
        self.errors += other.errors
        self.changes += other.changes

    def summary(self) -> str:
        bits = []
        if self.created:
            bits.append(f"新建 {len(self.created)}：{', '.join(self.created)}")
        if self.removed:
            bits.append(f"移除 {len(self.removed)}：{', '.join(self.removed)}")
        if self.kept:
            bits.append(f"保持 {len(self.kept)}")
        if self.missing:
            bits.append(f"源缺失 {len(self.missing)}：{', '.join(self.missing)}")
        if self.errors:
            bits.append(f"失败 {len(self.errors)}：{', '.join(self.errors)}")
        return "\n".join(bits) if bits else "无需变更"


def _as_repos(repo) -> list[Path]:
    """把单个模组源或模组源列表统一成 list[Path]。"""
    if repo is None:
        return []
    if isinstance(repo, (list, tuple, set)):
        return [Path(r) for r in repo if r]
    return [Path(repo)]


def find_mod_dir(repos, name: str) -> Path | None:
    """在模组源列表里按同名文件夹定位模组实体目录（主源优先，其次自定义源）。"""
    for r in _as_repos(repos):
        try:
            p = r / name
            if p.is_dir():
                return p
        except OSError:
            continue
    return None


def _apply_one(target_dir: Path, repos, wanted: list[str], report: ApplyReport,
               progress=None, label: str = "") -> None:
    repo_list = _as_repos(repos)
    want_set = set(wanted)
    existing = links_in(target_dir)
    removable = [n for n in existing if n not in want_set]
    for i, name in enumerate(removable):
        ok, _ = remove_link(target_dir / name)
        (report.removed if ok else report.errors).append(f"{label}{name}")
        if progress:
            progress(f"移除 {name}")
    for i, name in enumerate(wanted):
        link = target_dir / name
        src = find_mod_dir(repo_list, name)
        if src is None:
            report.missing.append(f"{label}{name}")
            continue
        if is_link(link):
            if link_target_real(link) and _same_dir(link_target_real(link), src):
                report.kept.append(f"{label}{name}")
                continue
            remove_link(link)
        elif link.exists():
            report.errors.append(f"{label}{name}：目标已有实体目录，未改动")
            continue
        ok, msg = make_link(link, src)
        (report.created if ok else report.errors).append(f"{label}{name}" if ok else f"{label}{name}：{msg}")
        if progress:
            progress(f"链接 {name}")


def apply_preset(ws: Workspace, repo, preset: Preset | None,
                 progress: Callable[[str], None] | None = None,
                 server_extras: list[str] | None = None) -> ApplyReport:
    """把工作区模组目录调整到与预设一致：删多余链接、补缺链接。只动链接。

    * repo 可以是单个模组源，也可以是模组源列表（主源 + 自定义源，按顺序兜底查找）；
    * 预设里标为「仅服务端」（Preset.server_mods）的模组只链接到服务端模组目录
      （独立模式 A_ServerMods，启动走 -serverMod=）；其余客户端模组链接到模组目录；
    * server_extras：旧版设置里遗留的手动服务端模组，合并进服务端链接，兼容保留。

    server 模式下两类模组同挂服务器根目录（shared_mods_dir），必须合并成一次
    _apply_one，否则第二次会把第一次刚建的链接当「多余」删掉。
    """
    repos = _as_repos(repo)
    report = ApplyReport()
    ws.ensure_dirs()
    p = preset or Preset("")
    extras = [str(x) for x in (server_extras or [])]
    smods = p.normalized_server_mods()
    smod_set = set(smods)
    client = [n for n in p.normalized_mods() if n not in smod_set]
    server_only: list[str] = []
    for n in smods + extras:
        if n not in server_only:
            server_only.append(n)
    if ws.shared_mods_dir:
        # 两目录合一：客户端模组 + 仅服务端模组，全部保留
        wanted: list[str] = []
        for n in client + server_only:
            if n not in wanted:
                wanted.append(n)
        _apply_one(ws.mods_dir, repos, wanted, report, progress, "")
    else:
        _apply_one(ws.mods_dir, repos, client, report, progress, "")
        _apply_one(ws.server_mods_dir, repos, server_only, report, progress, "")
    return report


def list_server_links(ws: Workspace) -> list[str]:
    """服务端模组目录里当前的链接名（手动维护的真实状态）。"""
    return sorted(links_in(ws.server_mods_dir).keys(), key=str.casefold)


def _link_server_mod(ws: Workspace, name: str, src: Path, report: ApplyReport) -> None:
    """在服务端模组目录为单个模组建/保留链接（只建链接，不复制文件）。"""
    link = ws.server_mods_dir / name
    if not src.is_dir():
        report.missing.append(name)
        return
    if is_link(link) and link_target_real(link) and _same_dir(link_target_real(link), src):
        report.kept.append(name)
        return
    if is_link(link):
        remove_link(link)
    elif link.exists():
        report.errors.append(f"{name}：目标已有实体目录，未改动")
        return
    ok, msg = make_link(link, src)
    (report.created if ok else report.errors).append(name if ok else f"{name}：{msg}")


def add_server_links(ws: Workspace, repo: Path, names: list[str]) -> ApplyReport:
    """手动把模组源里的模组链接到服务端模组目录。只建链接，不碰预设。"""
    report = ApplyReport()
    ws.ensure_dirs()
    for name in names:
        name = str(name).strip()
        if not name.startswith("@"):
            name = "@" + name
        _link_server_mod(ws, name, repo / name, report)
    return report


def add_server_links_paths(ws: Workspace, sources: list[tuple[str, Path]]) -> ApplyReport:
    """按「链接名 + 任意源目录」手动建服务端模组链接（可直接选择模组源以外的 @ 模组）。

    sources：[(链接名, 源目录), ...]；链接名缺少 @ 前缀时自动补上。
    只建链接（mklink /J），不复制文件、不修改源目录、不碰预设。
    """
    report = ApplyReport()
    ws.ensure_dirs()
    for raw_name, src in sources:
        name = str(raw_name).strip()
        if not name.startswith("@"):
            name = "@" + name
        _link_server_mod(ws, name, Path(src), report)
    return report


def remove_server_links(ws: Workspace, names: list[str]) -> ApplyReport:
    """手动拆除服务端模组目录里的链接。只拆链接，绝不进目标目录。"""
    report = ApplyReport()
    for name in names:
        link = ws.server_mods_dir / str(name)
        ok, msg = remove_link(link)
        (report.removed if ok else report.errors).append(str(name) if ok else f"{name}：{msg}")
    return report


def unmount_all(ws: Workspace) -> ApplyReport:
    report = ApplyReport()
    dirs = {ws.mods_dir, ws.server_mods_dir}
    for d in dirs:
        for name in links_in(d):
            ok, _ = remove_link(d / name)
            (report.removed if ok else report.errors).append(name)
    return report


# ---------------------------------------------------------------- 启动参数
def build_server_cmd(ws: Workspace, port: str = "2302") -> list[str]:
    """拼装启动命令。

    * 独立模式（internal）：追加 `-mission=<工作区地图目录绝对路径>`，让服务端
      直接加载工作区 mpmissions\\<template> 这份【副本】，存档也写到工作区
      （不再往服务器 mpmissions 建 junction）。不能只传模板名
      `-mission=dayzOffline.xxx`——1.30 会因此找不到 $mission: 下的经济核心文件。
    * 服务器模式（server）：不传 -mission=，任务由 serverDZ.cfg 的 template
      在服务器根目录的 mpmissions 下解析。

    server 模式下两类模组同挂服务器根目录：全部以 -mod= 加载（传统方式），
    不传 -serverMod=，避免同一批模组被重复传入两个参数。
    """
    mods = [str(ws.mods_dir / n) for n in list_repo_mods(ws.mods_dir)]
    cmd = [
        str(ws.server_root / SERVER_EXE_NAME),
        f"-config={ws.cfg_path}",
        f"-profiles={ws.profiles_dir}",
        f"-port={port or '2302'}",
    ]
    if ws.mode == MODE_INTERNAL:
        tpl = map_template(ws)
        if tpl:
            mission = ws.missions_dir / tpl
            if mission.is_dir() and not is_link(mission):
                cmd.append(f"-mission={mission}")
    if ws.shared_mods_dir:
        if mods:
            cmd.append("-mod=" + ";".join(mods))
    else:
        smods = [str(ws.server_mods_dir / n) for n in list_repo_mods(ws.server_mods_dir)]
        if mods:
            cmd.append("-mod=" + ";".join(mods))
        if smods:
            cmd.append("-serverMod=" + ";".join(smods))
    return cmd


def start_server(ws: Workspace, cmd: list[str]) -> int:
    p = subprocess.Popen(cmd, cwd=str(ws.server_root), creationflags=CREATE_NO_WINDOW)
    return p.pid


def stop_server() -> list[str]:
    ok, msg = _run(["taskkill", "/IM", SERVER_EXE_NAME, "/F", "/T"])
    return [msg or ("已结束服务器进程" if ok else "未发现服务器进程")]


def _win_running_pids(exe_name: str = SERVER_EXE_NAME) -> list[int] | None:
    """Win32 进程快照查同名进程 PID（不启子进程，约 1ms，避免 tasklist 的 100ms+ 卡顿）。

    非 Windows / 接口失败返回 None，由调用方退回 tasklist。
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wintypes.BOOL
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        k32.Process32NextW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        TH32CS_SNAPPROCESS = 0x00000002
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == wintypes.HANDLE(-1).value:
            return None
        try:
            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            target = exe_name.lower()
            pids: list[int] = []
            ok = k32.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                if str(pe.szExeFile).lower() == target:
                    pids.append(int(pe.th32ProcessID))
                ok = k32.Process32NextW(snap, ctypes.byref(pe))
            return pids
        finally:
            k32.CloseHandle(snap)
    except Exception:  # noqa: BLE001
        return None


def running_pids() -> list[int]:
    pids = _win_running_pids()
    if pids is not None:
        return pids
    ok, out = _run(["tasklist", "/FI", f"IMAGENAME eq {SERVER_EXE_NAME}", "/FO", "CSV", "/NH"])
    if not ok:
        return []
    pids = []
    for line in out.splitlines():
        m = re.search(r'"' + re.escape(SERVER_EXE_NAME) + r'","(\d+)"', line)
        if m:
            pids.append(int(m.group(1)))
    return pids


# ---------------------------------------------------------------- 地图任务
def list_mission_folders(ws: Workspace, source: str) -> list[str]:
    d = ws.missions_dir
    if not d.is_dir():
        return []
    return sorted((p.name for p in _safe_iter(d) if p.is_dir()), key=str.casefold)


def _mission_copy_ignore(directory: str, names: list[str]) -> set[str]:
    """shutil.copytree 的 ignore：跳过 备份/ 与 _ce_backups（软件自己的备份数据）。"""
    return {n for n in names if n in MISSION_COPY_SKIP_DIRS}


def server_mission_folders(ws: Workspace) -> list[str]:
    """服务器 mpmissions 下含 db 的真实地图任务目录名（junction / 符号链接不算）。"""
    d = ws.server_root / MISSIONS_DIR
    if not d.is_dir():
        return []
    return sorted(
        (p.name for p in _safe_iter(d) if p.is_dir() and not is_link(p) and (p / "db").is_dir()),
        key=str.casefold,
    )


def map_template(ws: Workspace) -> str:
    """读取当前 CFG 里的 ``template``（如 dayzOffline.chernarusplus）。

    独立模式工作区 CFG 尚未生成时，退回读取服务器根目录里的 serverDZ.cfg。
    """
    from .cfg_doc import load as load_cfg
    for cand in (ws.cfg_path, ws.server_root / DEFAULT_CFG):
        try:
            if not cand.is_file():
                continue
            doc = load_cfg(cand)
            raw = str(doc.raw("template") or "").strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
                raw = raw[1:-1].strip()
            if raw:
                return raw
        except Exception:
            continue
    return ""


def map_dir(ws: Workspace) -> Path:
    """当前 CFG 指定的地图目录：mpmissions/<template>。

    优先工作区里的地图目录；独立模式尚未复制地图任务时退回服务器里的同名目录；
    都没有则返回期望路径；读不到 template 才退回 mpmissions 根目录。
    """
    t = map_template(ws)
    if not t:
        return ws.missions_dir
    d = ws.missions_dir / t
    if d.is_dir():
        return d
    alt = ws.server_root / MISSIONS_DIR / t
    if alt.is_dir():
        return alt
    return d


def active_mission_dir(ws: Workspace) -> Path | None:
    """当前 CFG template 对应的真实地图任务目录；没有就返回 None。

    ★ 绝不返回 mpmissions 根目录：CFG 读不到 template 或任务文件夹不存在时返回 None，
      防止写盘逻辑（CE 切换 / EXP 商店等）把 mpmissions 根当任务目录、在根下建出
      与地图任务同级的 MOD_types / expansion 等目录。
    """
    t = map_template(ws)
    if not t:
        return None
    d = ws.missions_dir / t
    if d.is_dir():
        return d
    alt = ws.server_root / MISSIONS_DIR / t
    if alt.is_dir():
        return alt
    return None


def mission_dir_for(ws: Workspace, map_name: str) -> Path | None:
    """指定地图名的真实任务目录（工作区优先，其次服务器 mpmissions）；不存在返回 None。"""
    name = str(map_name or "").strip()
    if not name:
        return None
    d = ws.missions_dir / name
    if d.is_dir():
        return d
    alt = ws.server_root / MISSIONS_DIR / name
    if alt.is_dir():
        return alt
    return None


def default_binding_paths(ws: Workspace) -> tuple[Path, Path]:
    """地图绑定的默认「模组配置文件夹」与「CFG 文件」。

    = 工作区自身的默认位置（独立模式在 DAYZ_start 内；服务器模式在服务器根目录），
    **不受 path_profiles / path_cfg 覆盖影响** —— 地图绑定里留空即表示跟随这两个默认值。
    """
    if ws.mode == MODE_INTERNAL:
        base = ws.work_dir
    else:
        base = ws.server_root
    return base / A_PROFILES, base / DEFAULT_CFG


def list_maps(ws: Workspace) -> list[str]:
    """可用地图目录名：工作区 mpmissions + 服务器 mpmissions 的并集。

    当前 CFG 的 template 即使目录缺失也保留在列表里，方便切回。
    """
    names: set[str] = set()
    for d in (ws.missions_dir, ws.server_root / MISSIONS_DIR):
        try:
            if not d.is_dir():
                continue
            for p in d.iterdir():
                if p.is_dir():
                    names.add(p.name)
        except OSError:
            pass
    cur = map_template(ws)
    if cur:
        names.add(cur)
    return sorted(names, key=str.casefold)


def apply_map(settings: Settings, preset_store: PresetStore, map_name: str,
              binding: MapBinding, repo: Path,
              server_extras: list[str] | None = None) -> tuple[ApplyReport, Preset | None]:
    """按地图绑定立即生效（「保存并立即生效」的核心动作）。

    1. 校验预设/CFG/模板字段（失败时不改设置、不改任何文件）；
    2. path_cfg / path_profiles 按绑定覆盖（留空=回到工作区默认）；
    3. 把所用地图 CFG 的 ``template`` 写成所选地图名（有变化才备份 .bak 并写回）；
    4. 独立模式：工作区缺该地图任务而服务器有时，复制一份进工作区；
    5. 绑定指定了预设 → 立即重建模组链接（保留手动服务端模组），成功后记 linked_preset。
    """
    report = ApplyReport()
    map_name = str(map_name or "").strip()
    if not map_name:
        report.errors.append("未选择地图")
        return report, None
    # 应用前的生效路径（用于变更明细里的「旧 → 新」对比）
    ws_old = build_workspace(settings)
    old_profiles, old_cfg = ws_old.profiles_dir, ws_old.cfg_path

    preset = preset_store.get(binding.preset) if binding.preset else None
    if binding.preset and preset is None:
        report.errors.append(f"预设不存在：{binding.preset}")
        return report, None

    cfg_override = str(binding.cfg or "").strip()
    profiles_override = str(binding.profiles or "").strip()
    if cfg_override and not Path(cfg_override).is_file():
        report.errors.append(f"CFG 文件不存在：{cfg_override}")
        return report, None

    keys = ("path_cfg", "path_profiles", "active_preset", "linked_preset")
    prev = {k: settings.get(k, "") for k in keys}

    def restore() -> None:
        for k, v in prev.items():
            settings.set(k, v)
        report.changes.clear()

    # 先在工作区默认值/绑定覆盖下解析 CFG 路径并校验 template 字段
    settings.set("path_cfg", cfg_override)
    settings.set("path_profiles", profiles_override)
    ws = build_workspace(settings)
    cfg_path = ws.cfg_path
    if not cfg_path.is_file():
        restore()
        report.errors.append(f"CFG 文件不存在：{cfg_path}")
        return report, None
    from .cfg_doc import load as load_cfg
    try:
        doc = load_cfg(cfg_path)
    except Exception as exc:  # noqa: BLE001
        restore()
        report.errors.append(f"读取 CFG 失败：{exc}")
        return report, None
    if "template" not in doc.entries:
        restore()
        report.errors.append(f"CFG 缺少 template 字段：{cfg_path}")
        return report, None

    # 校验通过：路径与预设选择落盘
    if preset is not None:
        settings.set("active_preset", preset.name)
    settings.save()

    # ---- 变更明细：CFG 文件 / 模组配置文件夹 用的是哪个 ----
    if ws.cfg_path != old_cfg:
        report.changes.append(f"CFG 文件已更换：{old_cfg} → {ws.cfg_path}")
    else:
        report.changes.append(f"CFG 文件：{ws.cfg_path}（未变）")
    profiles_existed = ws.profiles_dir.is_dir()
    if ws.profiles_dir != old_profiles:
        report.changes.append(
            f"模组配置文件夹已更换：{old_profiles} → {ws.profiles_dir}"
            + ("" if profiles_existed else "（新建）")
        )
    else:
        report.changes.append(
            f"模组配置文件夹：{ws.profiles_dir}（未变" + ("" if profiles_existed else "，新建") + "）"
        )

    # 写 CFG template（只有变化才写，保留 .bak 备份与原文件格式）
    old_tpl = str(doc.value("template") or "")
    try:
        if doc.set_value("template", map_name):
            shutil.copy2(cfg_path, cfg_path.with_name(cfg_path.name + ".bak"))
            # ★ 二进制写回：避免 Windows 文本模式把 CRLF 再翻译成 \r\r\n（会破坏 CFG 行解析）
            cfg_path.write_bytes(doc.text().encode("utf-8"))
            report.created.append(f"CFG template→{map_name}")
            report.changes.append(
                f"CFG 地图信息（template）已更新：{old_tpl or '（空）'} → {map_name}"
                f"（原文件已备份 {cfg_path.name}.bak）"
            )
        else:
            report.changes.append(f"CFG 地图信息（template）：已是 {map_name}（无需改动）")
    except OSError as exc:
        report.errors.append(f"写 CFG 失败：{exc}")
        report.changes.append(f"CFG 地图信息（template）写入失败：{exc}")

    # 模组配置文件夹（留空=使用工作区默认 A_Profiles，已由 ensure_dirs/后面创建）
    try:
        ws.ensure_dirs()
        ws.profiles_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        report.errors.append(f"创建模组配置文件夹失败：{exc}")

    # 独立模式：工作区没有这张地图任务而服务器有 → 复制一份进工作区
    if ws.mode == MODE_INTERNAL:
        dst = ws.missions_dir / map_name
        src = ws.server_root / MISSIONS_DIR / map_name
        if not dst.is_dir() and src.is_dir():
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src, dst, ignore=_mission_copy_ignore)
                report.created.append(f"复制地图:{map_name}")
                report.changes.append(f"地图任务：工作区缺少 {map_name}，已从服务器复制 → {dst}")
            except OSError as exc:
                report.errors.append(f"复制地图失败：{exc}")
        elif not dst.is_dir():
            report.missing.append(f"地图任务:{map_name}")
            report.changes.append(
                f"地图任务缺失：「{map_name}」在工作区和服务器 mpmissions 里都找不到，"
                f"请先把地图任务文件夹放进服务器 mpmissions"
            )

    # 绑定里的模组预设 → 立即创建/替换模组链接（保留手动服务端模组）
    if preset is not None:
        n = len(preset.normalized_mods())
        r = apply_preset(ws, repo, preset, server_extras=server_extras)
        report.merge(r)
        report.changes.append(f"模组预设：已套用「{preset.name}」（{n} 个客户端模组）")
        if not r.errors:
            settings.set("linked_preset", preset.name)
            settings.save()
        link_line = f"模组链接：新建 {len(r.created)} 个，移除 {len(r.removed)} 个，保持 {len(r.kept)} 个"
        if r.missing:
            link_line += f"，源缺失 {len(r.missing)} 个"
        if r.errors:
            link_line += f"，失败 {len(r.errors)} 个"
        report.changes.append(link_line)
    else:
        report.changes.append("模组预设：未选（保持现有模组链接不变）")

    return report, preset


def copy_server_missions_to_workspace(ws: Workspace, overwrite: bool = False) -> ApplyReport:
    """独立模式首次使用：把服务器地图任务【复制】进软件工作区任务文件夹。

    * 只复制含 db 的任务目录；
    * 目标已存在默认跳过（不覆盖用户改过的任务），overwrite=True 才合并覆盖；
    * 返回 ApplyReport.created 为本次复制的任务名。
    """
    report = ApplyReport()
    if ws.mode != MODE_INTERNAL:
        return report
    ws.missions_dir.mkdir(parents=True, exist_ok=True)
    for name in server_mission_folders(ws):
        src = ws.server_root / MISSIONS_DIR / name
        dst = ws.missions_dir / name
        if is_link(src):
            continue
        if dst.exists():
            if not overwrite:
                report.kept.append(name)
                continue
            try:
                shutil.rmtree(dst)
            except OSError as exc:
                report.errors.append(f"{name}：清理旧副本失败 {exc}")
                continue
        try:
            shutil.copytree(src, dst, ignore=_mission_copy_ignore)
            report.created.append(name)
        except OSError as exc:
            report.errors.append(f"{name}：复制失败 {exc}")
    return report


def prepare_internal_missions(ws: Workspace) -> ApplyReport:
    """独立模式启动前准备地图任务：只做【复制】，绝不建链接 / junction。

    用户定案的独立模式规则：
    * 工作区 DAYZ_start\\mpmissions 为空 → 把服务器 mpmissions 的地图任务复制进来；
    * 当前 CFG template 指向的地图：工作区没有、服务器有 → 单独复制这一张；
    * 工作区和服务器都没有这张地图的任务 → report.missing 记下地图名，
      由界面弹窗提醒并取消启动（不再偷偷建 junction 顶替）。

    独立模式启动时 build_server_cmd 用 `-mission=<工作区地图目录>` 让服务端
    直接读工作区这份副本，存档也写在工作区。
    """
    report = ApplyReport()
    if ws.mode != MODE_INTERNAL:
        return report
    ws.missions_dir.mkdir(parents=True, exist_ok=True)
    tpl = map_template(ws)

    # 工作区一个任务都没有 → 先把服务器的地图任务整体复制过来
    if not list_mission_folders(ws, "internal"):
        copied = copy_server_missions_to_workspace(ws)
        report.created += [f"复制任务:{n}" for n in copied.created]
        report.errors += copied.errors

    # 当前 CFG 生效的地图必须有任务副本（工作区缺则从服务器复制，两边都没有则记缺失）
    if tpl:
        dst = ws.missions_dir / tpl
        if not dst.is_dir():
            src = ws.server_root / MISSIONS_DIR / tpl
            if src.is_dir() and not is_link(src) and (src / "db").is_dir():
                try:
                    shutil.copytree(src, dst, ignore=_mission_copy_ignore)
                    report.created.append(f"复制任务:{tpl}")
                    report.changes.append(f"地图任务：工作区缺少 {tpl}，已从服务器复制 → {dst}")
                except OSError as exc:
                    report.errors.append(f"{tpl}：复制失败 {exc}")
            else:
                report.missing.append(tpl)
                report.changes.append(
                    f"地图任务缺失：「{tpl}」在工作区（{ws.missions_dir}）和服务器（{ws.server_root / MISSIONS_DIR}）里都找不到"
                )
    else:
        report.changes.append("CFG 未读到 template，无法确定当前地图任务")
    return report


def missing_mission_message(ws: Workspace, tpl: str) -> str:
    """缺少地图任务时给弹窗用的完整说明。"""
    return (
        f"地图「{tpl}」没有地图任务文件，无法以独立模式启动服务器。\n\n"
        f"已查找的位置：\n"
        f"  工作区：{ws.missions_dir / tpl}\n"
        f"  服务器：{ws.server_root / MISSIONS_DIR / tpl}\n\n"
        f"请把该地图的任务文件夹放进服务器的 mpmissions 目录，"
        f"或在「更换地图」里换一张已有任务文件的地图后再启动。"
    )


# ---------------------------------------------------------------- 首次部署
@dataclass
class DeployReport:
    """首次设置向导部署工作区的结果。"""
    dirs: list[str] = field(default_factory=list)
    cfg: str = ""
    missions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)     # 提醒（不阻塞，如服务器无 mpmissions）

    def summary(self) -> str:
        parts: list[str] = []
        if self.dirs:
            parts.append("已建立：" + "、".join(self.dirs))
        if self.cfg:
            parts.append("CFG：" + self.cfg)
        if self.missions:
            parts.append("地图任务副本：" + "、".join(self.missions))
        if self.warnings:
            parts.append("⚠ 提醒：" + "；".join(self.warnings))
        if self.errors:
            parts.append("注意：" + "；".join(self.errors))
        return "\n".join(parts) if parts else "无需部署"


def builtin_cfg_template(app_root: Path) -> Path:
    """软件内置的默认 CFG 模板：<软件根>/data/defaults/serverDZ.cfg。

    这是「全面汉化版」serverDZ.cfg：internal 模式的 DAYZ_start/serverDZ.cfg 与
    server 模式缺 CFG / 仍是官方示例时都用它；用户自己的非示例 CFG 不会被覆盖。
    """
    p = Path(app_root) / "data" / BUILTIN_CFG_DIR / DEFAULT_CFG
    if p.is_file():
        return p
    # 打包版兜底：默认 CFG 已内嵌进 exe（spec datas → data/defaults/serverDZ.cfg），
    # 就算用户误删了 exe 旁边的 data/defaults 也能用内置全面汉化版。
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        alt = Path(meipass) / "data" / BUILTIN_CFG_DIR / DEFAULT_CFG
        if alt.is_file():
            return alt
    return p


_OFFICIAL_CFG_RE = re.compile(r'hostname\s*=\s*"EXAMPLE NAME"', re.I)
OFFICIAL_CFG_BAK_TAG = ".bak_official_"


def is_official_example_cfg(path: Path) -> bool:
    """是否是官方出厂示例 serverDZ.cfg（hostname = "EXAMPLE NAME"）。"""
    try:
        head = Path(path).read_text(encoding="utf-8", errors="ignore")[:4096]
    except OSError:
        return False
    return bool(_OFFICIAL_CFG_RE.search(head))


def _backup_cfg(path: Path) -> Path:
    """替换 CFG 前留备份：<原名>.bak_official_<时间戳>。"""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak = path.with_name(f"{path.name}{OFFICIAL_CFG_BAK_TAG}{stamp}")
    i = 1
    while bak.exists():
        bak = path.with_name(f"{path.name}{OFFICIAL_CFG_BAK_TAG}{stamp}_{i}")
        i += 1
    shutil.copy2(path, bak)
    return bak


def deploy_workspace(ws: Workspace, copy_cfg: bool = True, copy_missions: bool = True,
                     cfg_source: str = "") -> DeployReport:
    """按工作区模式部署文件夹骨架（首次设置向导用）。

    * internal：在软件工作目录建 A_Mods / A_ServerMods / A_Profiles / mpmissions；
      serverDZ.cfg 直接放工作目录根（缺文件时用软件内置全面汉化模板写入；若是官方示例
      CFG 则备份后替换；用户自己的 CFG 不覆盖），地图任务从服务器复制。
    * server：模组挂服务器根目录，只建 A_Profiles；CFG 默认也统一为软件内置全面汉化版
      （缺文件时补写；仍是官方示例时备份后替换；用户自己的 CFG 不动），地图任务用服务器里的。

    只建文件夹、只复制初始文件，不建任何链接，不覆盖用户自己的 CFG。
    """
    rep = DeployReport()
    if ws.shared_mods_dir:
        # server 模式：模组直接挂服务器根目录，不建 A_Mods / A_ServerMods
        targets = (("模组存档目录", ws.profiles_dir),)
    else:
        targets = (
            ("模组挂载目录", ws.mods_dir),
            ("服务端模组目录", ws.server_mods_dir),
            ("模组存档目录", ws.profiles_dir),
            ("地图任务目录", ws.missions_dir),
        )
    for label, d in targets:
        try:
            d.mkdir(parents=True, exist_ok=True)
            rep.dirs.append(label)
        except OSError as exc:
            rep.errors.append(f"{label}：{exc}")

    builtin = builtin_cfg_template(ws.app_root)

    def _install_cfg(src: Path, *, from_builtin: bool, label: str,
                     report_kept: bool = True) -> None:
        """把 CFG 源写入 ws.cfg_path：缺文件 → 写；官方示例 → 备份后替换；其余不覆盖。

        report_kept=False 时，已有且不合规的 CFG 保持原样且不写 rep.cfg（server 模式用：
        服务器上已有的自定义 CFG 不打扰、也不报告改动）。
        """
        try:
            ws.cfg_path.parent.mkdir(parents=True, exist_ok=True)
            if not ws.cfg_path.exists():
                shutil.copy2(src, ws.cfg_path)
                rep.cfg = str(ws.cfg_path)
            elif from_builtin and is_official_example_cfg(ws.cfg_path):
                bak = _backup_cfg(ws.cfg_path)
                shutil.copy2(src, ws.cfg_path)
                rep.cfg = f"已用内置全面汉化 CFG 替换官方示例（原文件备份：{bak.name}）→ {ws.cfg_path}"
            elif report_kept:
                rep.cfg = f"已存在，未覆盖：{ws.cfg_path}"
        except OSError as exc:
            rep.errors.append(f"{label}写入失败：{exc}")

    if ws.mode == MODE_INTERNAL:
        if copy_cfg:
            # 源优先级：显式 cfg_source（兼容/测试）→ 软件内置模板 → 服务器根目录的 serverDZ.cfg
            src = None
            from_builtin = False
            for cand in (
                Path(cfg_source) if cfg_source else None,
                builtin,
                ws.server_root / DEFAULT_CFG,
            ):
                if cand is not None and cand.is_file():
                    src = cand
                    from_builtin = cand == builtin
                    break
            if src is not None:
                _install_cfg(src, from_builtin=from_builtin, label="CFG ")
        if copy_missions:
            copied = copy_server_missions_to_workspace(ws)
            rep.missions = copied.created
            rep.errors += copied.errors
        if not (ws.server_root / MISSIONS_DIR).is_dir():
            rep.warnings.append("服务器无 mpmissions 地图任务文件，需手动配置")
        elif not server_mission_folders(ws):
            rep.warnings.append("服务器 mpmissions 里没有地图任务，需手动配置")
    else:
        # server 模式：默认 CFG 同样统一为内置全面汉化版
        if copy_cfg and builtin.is_file():
            _install_cfg(builtin, from_builtin=True, label="CFG ", report_kept=False)
    return rep
