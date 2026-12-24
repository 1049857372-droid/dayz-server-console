"""配置持久化。

分两层：
1. AppConfig  —— 本程序自身的配置（data/console.json），记录脚本目录、工作坊目录、
   启动/关闭策略等与本工具相关的内容。
2. ScriptConfig —— DayZ 开服脚本目录内的 config.json，键名必须与
   initGameServer.bat 中 jq 读取的键一致（serverPath / mpmissions / serverCfg /
   serverPort / cpuCount / limitFPS）。写入时保留未知键，避免破坏用户自定义内容。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from .utils import map_dir_state

APP_NAME = "DayZServerConsole"
APP_VERSION = "0.2.0-beta"

# ---------------------------------------------------------------- 数据目录
if getattr(sys, "frozen", False):
    # PyInstaller 打包后：__file__ 在临时解包目录（_MEIPASS），配置若跟着它走
    # 就会在退出时被清掉，表现为「每次启动都要重新设置」。所以固定用 exe 同级。
    APP_ROOT = Path(sys.executable).resolve().parent
else:
    APP_ROOT = Path(__file__).resolve().parent.parent  # DayZServerConsole/


def _probe(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write_test"
        probe.write_text("1", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _resolve_data_dir() -> Path:
    preferred = APP_ROOT / "data"
    if _probe(preferred):
        return preferred
    fallback = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


DATA_DIR = _resolve_data_dir()
# 自检脚本可用 DAYZ_CONSOLE_CONFIG 指向临时文件，避免覆盖用户真实配置
CONFIG_PATH = Path(os.environ.get("DAYZ_CONSOLE_CONFIG") or (DATA_DIR / "console.json"))
STATE_PATH = DATA_DIR / "state.json"
LOG_DIR = DATA_DIR / "logs"
PRESET_DIR = DATA_DIR / "presets"

for _d in (LOG_DIR, PRESET_DIR):
    _d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- 应用配置
DEFAULTS: dict[str, Any] = {
    "script_root": "",
    "workshop_dir": "",           # 模组更新校验目录（!Workshop）
    "map_config_dir": "",         # 预留：模组配置-地图配置目录（手动指定，不写入脚本 config.json）
    "mod_archive_dir": "",        # 预留：模组配置-模组存档目录（与 -profiles 的 A_Profiles 无关）
    "vpp_admin_dir": "",          # 模组配置·VPP 管理：VPPAdminTools 目录（空 = 按 profiles 自动探测）
    "mod_config_custom": False,   # False = 两条路径跟随默认；True = 允许自选
    "stop_mode": "safe",          # safe | kill_bat
    "start_mode": "bat",          # 固定为 bat：只运行初始化后生成的启动脚本
    "sanitize_names": True,
    "auto_derived_init": True,
    "confirm_before_start": True,
    "auto_scroll_log": True,
    "check_updates_on_start": True,
    "window": {"w": 1360, "h": 860, "x": -1, "y": -1},
    "last_preset": "",
    "recent_presets": [],
    "extract_mods_dir": "",       # 服务器功能·提取模组配置：上次扫描的模组目录
    "extract_out_dir": "",        # 同上：上次用的中转目录
    "pbo_library_root": "",       # pbo库：手动选择的三件套总文件夹
    "pbo_source": "server",       # 当前来源：server（启动器自动读取）| library（手动），与按钮顺序一致
    "pbo_page_size": 48,          # 图库每页卡片数（分页，不再硬截断 300）
    "pbo_cfgconvert": "",         # config.bin 转换用的 CfgConvert.exe（空 = 自动探测）
    "wizard_done": False,
}


class AppConfig:
    """轻量键值配置，data 内容整体落盘。"""

    def __init__(self) -> None:
        self.data: dict[str, Any] = deepcopy(DEFAULTS)
        self.load()

    # -- 读写 ---------------------------------------------------------
    def load(self) -> None:
        if CONFIG_PATH.exists():
            try:
                raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        self.data[k] = v
            except (OSError, json.JSONDecodeError):
                pass
        merged = deepcopy(DEFAULTS)
        merged.update({k: v for k, v in self.data.items() if k in DEFAULTS})
        self.data = merged

    def save(self) -> None:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=4), encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)

    # -- 访问 ---------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)

    # -- 便捷属性 -----------------------------------------------------
    @property
    def script_root(self) -> str:
        return str(self.get("script_root") or "")

    @script_root.setter
    def script_root(self, v: str) -> None:
        self.set("script_root", v)

    def remember_preset(self, path: str) -> None:
        recent = [p for p in self.get("recent_presets", []) if p != path]
        recent.insert(0, path)
        self.set("recent_presets", recent[:8])
        self.set("last_preset", path)


# ---------------------------------------------------------------- 脚本配置
SCRIPT_KEYS = ("serverPath", "mpmissions", "serverCfg", "serverPort", "cpuCount", "limitFPS")

SCRIPT_DEFAULT: dict[str, Any] = {
    "serverPath": "",
    "mpmissions": "",
    "serverCfg": "",
    "serverPort": 2302,
    "cpuCount": 4,
    "limitFPS": 90,
}


class ScriptConfig:
    """DayZ 开服脚本目录中的 config.json（jq 读取的那份）。"""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.data: dict[str, Any] = deepcopy(SCRIPT_DEFAULT)
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.data = deepcopy(SCRIPT_DEFAULT)
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                self.data = raw
                for k, v in SCRIPT_DEFAULT.items():
                    self.data.setdefault(k, v)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            # 读取失败时保持默认值，但不覆盖磁盘文件（等待用户显式保存）
            self.data = deepcopy(SCRIPT_DEFAULT)

    def is_readable(self) -> bool:
        if not self.path.exists():
            return False
        try:
            json.loads(self.path.read_text(encoding="utf-8-sig"))
            return True
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return False

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                from . import snapshots as _bk
                if _bk.find_config_root(self.path) is not None:
                    _bk.snapshot_before_write(self.path)
                else:
                    bak = self.path.with_suffix(".json.bak")
                    shutil.copy2(self.path, bak)
            except Exception:  # noqa: BLE001
                pass
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=4), encoding="utf-8")
        os.replace(tmp, self.path)

    # -- 便捷访问 -----------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default if default is not None else SCRIPT_DEFAULT.get(key))

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    def update(self, values: dict[str, Any]) -> None:
        for k, v in values.items():
            self.data[k] = v

    @property
    def server_path(self) -> str:
        return str(self.data.get("serverPath") or "")

    @property
    def mpmissions(self) -> str:
        return str(self.data.get("mpmissions") or "")

    @property
    def server_cfg(self) -> str:
        return str(self.data.get("serverCfg") or "")

    @property
    def server_port(self) -> int:
        try:
            return int(self.data.get("serverPort") or 2302)
        except (TypeError, ValueError):
            return 2302

    def missing_paths(self) -> list[str]:
        """返回仍为空、不存在或形式不对的字段名。

        mpmissions 不能只判"目录存在"：mpmissions 这个父目录本身也存在，
        但不含 db 配置，服务器启动时会直接报找不到 mission。
        """
        out: list[str] = []
        if not self.server_path or not Path(self.server_path).is_dir():
            out.append("serverPath")
        if not self.mpmissions or map_dir_state(self.mpmissions)[0] != "ok":
            out.append("mpmissions")
        if not self.server_cfg or not Path(self.server_cfg).exists():
            out.append("serverCfg")
        return out

    def map_problem(self) -> str:
        """地图目录的具体问题；空字符串表示已指向有效地图。"""
        state, detail = map_dir_state(self.mpmissions)
        return "" if state == "ok" else detail

    def warnings(self) -> list[str]:
        """路径存在但形式可疑（例如 serverCfg 指向目录、serverPath 缺少可执行文件）。"""
        out: list[str] = []
        if self.server_cfg and Path(self.server_cfg).is_dir():
            out.append("serverCfg 指向的是目录而非 .cfg 文件")
        if self.server_path and Path(self.server_path).is_dir():
            if not (Path(self.server_path) / "DayZServer_x64.exe").exists():
                out.append("serverPath 下未找到 DayZServer_x64.exe")
        return out
