"""EXP 地图侧数据：商人坐标（``traders/*.map``）与交易安全区（``traderzones/*.json``）。

数据来源全部跟随控制台当前状态，**不提供手动选择目录**：

- 配置（Traders / Market）：当前模组配置 ``ws.profiles_dir/ExpansionMod``；
- 坐标与安全区：当前地图目录 ``core.map_dir(ws)/expansion``。

本模块为纯数据层（不依赖 PySide6），用于单测与页面共用。
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import exp_ai, exp_cfg

ZONE = "zone"

# .map 一行：目标类名.商人键|X Y Z|yaw pitch roll|穿着服装（多个用英文逗号分隔，可留空）
_NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"


def profile_exp_dir(profiles_dir: Any) -> Path | None:
    """当前模组配置目录下的 ExpansionMod 根目录（不读任何手动配置/硬编码兜底）。"""
    if not profiles_dir:
        return None
    p = Path(profiles_dir)
    if p.name.lower() == "expansionmod":
        return p
    sub = p / "ExpansionMod"
    if sub.is_dir():
        return sub
    if (p / "Traders").is_dir() or (p / "Market").is_dir():
        return p
    return sub


def map_exp_dir(mission_dir: Any) -> Path | None:
    """当前地图目录下的 expansion 目录（expansion/traders、traderzones 的上级）。"""
    if not mission_dir:
        return None
    return Path(mission_dir) / "expansion"


# ---------------------------------------------------------------- 商人坐标 .map
@dataclass
class MapPoint:
    path: Path
    line_index: int                  # 0 基行号
    raw_line: str                    # 原始行（不含换行符）
    obj_class: str                   # 点号前的生成类名，如 Land_VENDING_Trader_Food
    trader_key: str                  # 点号后的商人配置名，如 Trader_Food
    pos_tokens: tuple[str, str, str]
    rot_tokens: tuple[str, str, str]
    x: float
    y: float
    z: float
    yaw: float
    pitch: float
    roll: float
    clothes: str = ""                # 第 4 段：AI 商人穿着服装类名（英文逗号分隔）

    @property
    def key(self) -> str:
        return f"{self.path.name}#{self.line_index}"

    @property
    def full_class(self) -> str:
        return f"{self.obj_class}.{self.trader_key}" if self.trader_key else self.obj_class

    @property
    def display_class(self) -> str:
        return self.full_class


def parse_map_line(line: str, path: Path, idx: int) -> MapPoint | None:
    """解析一行 .map；空行 / 注释 / 格式不符返回 None。"""
    raw = line.rstrip("\r\n")
    s = raw.strip().lstrip("\ufeff")
    if not s or s.startswith("#") or s.startswith("//"):
        return None
    parts = [p.strip() for p in s.split("|")]
    if len(parts) < 3:
        return None
    target, pos_s, rot_s = parts[0], parts[1], parts[2]
    if not target:
        return None
    pos_t = pos_s.split()
    rot_t = rot_s.split()
    if len(pos_t) != 3 or len(rot_t) < 3:
        return None
    try:
        x, y, z = (float(v) for v in pos_t)
        yaw, pitch, roll = (float(v) for v in rot_t[:3])
    except ValueError:
        return None
    if "." in target:
        obj_class, trader_key = target.rsplit(".", 1)
    else:
        obj_class, trader_key = target, ""
    clothes = parts[3].strip() if len(parts) > 3 else ""
    return MapPoint(
        path=path, line_index=idx, raw_line=raw, obj_class=obj_class,
        trader_key=trader_key, pos_tokens=(pos_t[0], pos_t[1], pos_t[2]),
        rot_tokens=(rot_t[0], rot_t[1], rot_t[2]),
        x=x, y=y, z=z, yaw=yaw, pitch=pitch, roll=roll, clothes=clothes,
    )


def map_files_in(map_exp: Path | None) -> list[Path]:
    if map_exp is None:
        return []
    folder = Path(map_exp) / "traders"
    if not folder.is_dir():
        return []
    try:
        files = [
            p for p in folder.glob("*.map")
            if p.is_file() and ".bak" not in p.name.lower()
        ]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name.lower())


def read_map_points(map_exp: Path | None) -> tuple[list[MapPoint], list[Path], list[str]]:
    """读取当前地图 expansion/traders 下全部 .map，返回 (点位, 文件, 错误)。"""
    files = map_files_in(map_exp)
    points: list[MapPoint] = []
    errors: list[str] = []
    for f in files:
        try:
            raw = f.read_bytes()
            text = raw.decode("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{f.name} 读取失败：{exc}")
            continue
        for idx, line in enumerate(text.splitlines()):
            p = parse_map_line(line, f, idx)
            if p is not None:
                points.append(p)
    return points, files, errors


def build_map_line(point: MapPoint, changes: dict[str, Any]) -> str:
    """按原行文本只替换被修改的 token，其余字节原样保留。

    ``changes`` 可含 x/y/z/yaw/pitch/roll（数值）与 ``clothes``（字符串）。
    """
    pos = list(point.pos_tokens)
    rot = list(point.rot_tokens)
    for name in ("x", "y", "z"):
        if name in changes:
            pos[{"x": 0, "y": 1, "z": 2}[name]] = f"{float(changes[name]):.6f}"
    for name in ("yaw", "pitch", "roll"):
        if name in changes:
            rot[{"yaw": 0, "pitch": 1, "roll": 2}[name]] = f"{float(changes[name]):.6f}"
    raw = point.raw_line.lstrip("\ufeff")
    s = raw.strip()
    parts = s.split("|")
    tail = parts[3:] if len(parts) > 3 else []
    if "clothes" in changes:
        new_c = str(changes["clothes"] or "").strip()
        tail = ([new_c] + tail[1:]) if len(tail) > 1 else ([new_c] if new_c or tail else [])
    body = f"{parts[0].strip()}|{' '.join(pos)}|{' '.join(rot)}"
    if tail:
        body += "|" + "|".join(tail)
    elif s.endswith("|"):
        body += "|"
    lead = raw[: len(raw) - len(raw.lstrip())]
    return lead + body


def save_map_updates(
    updates: list[tuple[MapPoint, dict[str, Any]]],
    stamp: str | None = None,
) -> tuple[list[Path], list[Path]]:
    """把修改后的坐标写回 .map（只重写被修改的行，其余行逐字节保留）。

    返回 ``(写入的文件, 备份文件)``；行号对不上（磁盘文件已变）时抛 ValueError。
    """
    if not updates:
        return [], []
    if stamp is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    by_file: dict[Path, list[tuple[MapPoint, dict[str, Any]]]] = {}
    for p, changes in updates:
        if not changes:
            continue
        by_file.setdefault(p.path, []).append((p, changes))
    written: list[Path] = []
    backups: list[Path] = []
    for path, items in by_file.items():
        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        lines = text.splitlines(keepends=True)
        for p, changes in items:
            if p.line_index < 0 or p.line_index >= len(lines):
                raise ValueError(f"{path.name} 第 {p.line_index + 1} 行已不存在，请刷新后重试")
            cur = lines[p.line_index]
            body = cur.rstrip("\r\n")
            eol = cur[len(body):]
            if body != p.raw_line and body.lstrip("\ufeff") != p.raw_line:
                raise ValueError(f"{path.name} 第 {p.line_index + 1} 行内容已变化，请刷新后重试")
            lines[p.line_index] = build_map_line(p, changes) + eol
        backup = None
        try:
            from . import snapshots as _bk
            backup = _bk.snapshot_before_write(path, tag=stamp)
        except Exception:  # noqa: BLE001
            backup = path.with_name(f"{path.name}.bak_{stamp}")
            shutil.copy2(path, backup)
        payload = (b"\xef\xbb\xbf" if bom else b"") + "".join(lines).encode("utf-8")
        tmp = path.with_name(path.name + ".tmp_saving")
        tmp.write_bytes(payload)
        os.replace(tmp, path)
        written.append(path)
        if backup is not None:
            backups.append(backup)
    return written, backups


# ---------------------------------------------------------------- 交易安全区
@dataclass
class SafeZone:
    stem: str
    doc: exp_cfg.Doc

    @property
    def path(self) -> Path:
        return self.doc.path

    @property
    def data(self) -> dict:
        return self.doc.data

    @property
    def display_name(self) -> str:
        return str(self.doc.data.get("m_DisplayName") or self.stem)

    def _num(self, key: str, default: float) -> float:
        try:
            return float(self.doc.data.get(key, default))
        except (TypeError, ValueError):
            return default

    @property
    def position(self) -> tuple[float, float, float]:
        pos = self.doc.data.get("Position")
        if isinstance(pos, (list, tuple)) and len(pos) >= 3:
            try:
                return float(pos[0]), float(pos[1]), float(pos[2])
            except (TypeError, ValueError):
                pass
        return (0.0, 0.0, 0.0)

    @property
    def radius(self) -> float:
        return max(0.0, self._num("Radius", 0.0))

    @property
    def buy_pct(self) -> float:
        return self._num("BuyPricePercent", 100.0)

    @property
    def sell_pct(self) -> float:
        return self._num("SellPricePercent", -1.0)

    @property
    def stock(self) -> dict:
        s = self.doc.data.get("Stock")
        return s if isinstance(s, dict) else {}

    @property
    def stock_count(self) -> int:
        return len(self.stock)


def load_safe_zones(map_exp: Path | None) -> tuple[list[SafeZone], list[str]]:
    if map_exp is None:
        return [], []
    folder = Path(map_exp) / "traderzones"
    if not folder.is_dir():
        return [], []
    zones: list[SafeZone] = []
    errors: list[str] = []
    try:
        files = sorted(
            (p for p in folder.glob("*.json")
             if p.is_file() and ".bak" not in p.name.lower()),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        return [], []
    for f in files:
        try:
            doc = exp_cfg.load_doc(f, ZONE)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{f.name} 读取失败：{exc}")
            continue
        zones.append(SafeZone(stem=f.stem, doc=doc))
    return zones, errors


def save_safe_zone(zone: SafeZone, stamp: str | None = None) -> Path | None:
    return exp_cfg.save_doc(zone.doc, stamp)


@dataclass
class ClearResult:
    """清空安全区库存结果（供工作区操作日志展示）。"""

    folder: Path
    scanned: int = 0
    cleared: list[tuple[Path, int]] = field(default_factory=list)
    backup: Path | None = None
    backup_files: list[str] = field(default_factory=list)
    pruned: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def total_cleared(self) -> int:
        return sum(n for _p, n in self.cleared)


def _unique_backup_path(dest_dir: Path, stamp: str) -> Path:
    p = dest_dir / f"traderzones_{stamp}.zip"
    i = 2
    while p.exists():
        p = dest_dir / f"traderzones_{stamp}_{i}.zip"
        i += 1
    return p


def clear_zone_stock(
    map_exp: Path | None,
    stamp: str | None = None,
    backup_dir: Path | str | None = None,
    keep_backups: int = 2,
) -> ClearResult:
    """清空当前地图 ``expansion/traderzones/*.json`` 里的 ``Stock`` 库存计数。

    只把 ``Stock`` 置空 ``{}``，其余字段与排版逐字保留。
    清理前把待清空的原文件打包成一个 zip 快照（放到 ``backup_dir``，默认同目录），
    并只保留最近 ``keep_backups``（默认 2）份 ``traderzones_*.zip`` 备份；
    已为空的文件不写盘、不产生备份；不处理任何 ``.bak*`` 备份文件。
    """
    folder = (Path(map_exp) / "traderzones") if map_exp is not None else Path(".")
    res = ClearResult(folder=folder)
    if map_exp is None or not folder.is_dir():
        return res
    if stamp is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        files = sorted(
            (p for p in folder.glob("*.json")
             if p.is_file() and ".bak" not in p.name.lower()),
            key=lambda p: p.name.lower(),
        )
    except OSError as exc:
        res.errors.append(f"读取目录失败：{exc}")
        return res
    res.scanned = len(files)

    targets: list[tuple[Path, Any, int]] = []
    for f in files:
        try:
            doc = exp_cfg.load_doc(f, ZONE)
            stock = doc.data.get("Stock")
            if not isinstance(stock, dict) or not stock:
                continue
            targets.append((f, doc, len(stock)))
        except Exception as exc:  # noqa: BLE001
            res.errors.append(f"{f.name}：{exc}")
    if not targets:
        return res

    # 1) 先打 zip 快照（失败则不改任何文件）
    dest_dir = Path(backup_dir) if backup_dir is not None else folder
    zip_path: Path | None = None
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        zip_path = _unique_backup_path(dest_dir, stamp)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f, _doc, _n in targets:
                zf.write(f, arcname=f.name)
    except Exception as exc:  # noqa: BLE001
        res.errors.append(f"备份失败，未修改任何文件：{exc}")
        try:
            if zip_path is not None and zip_path.exists():
                zip_path.unlink()
        except OSError:
            pass
        return res
    res.backup = zip_path
    res.backup_files = [f.name for f, _doc, _n in targets]

    # 2) 旧备份只保留最近 keep_backups 份（总文件数 <= keep_backups）
    if keep_backups > 0:
        try:
            olds = sorted(
                (p for p in dest_dir.glob("traderzones_*.zip") if p.is_file()),
                key=lambda p: (p.stat().st_mtime_ns, p.name),
            )
            for old in olds[:-keep_backups]:
                try:
                    old.unlink()
                    res.pruned.append(old)
                except OSError as exc:
                    res.errors.append(f"清理旧备份失败（{old.name}）：{exc}")
        except OSError as exc:
            res.errors.append(f"整理旧备份失败：{exc}")

    # 3) 写回：只清 Stock，其余字段/排版原样（已有 zip 快照，不再逐文件留 .bak）
    for f, doc, n in targets:
        try:
            doc.data["Stock"] = {}
            exp_cfg.save_doc(doc, stamp, backup=False)
            res.cleared.append((f, n))
        except Exception as exc:  # noqa: BLE001
            res.errors.append(f"{f.name}：{exc}")
    return res


# ---------------------------------------------------------------- 世界索引（含关系）
@dataclass
class TraderInfo:
    stem: str
    path: Path
    display: str
    categories: list[str]
    items_count: int
    error: str = ""


@dataclass
class MarketInfo:
    stem: str
    path: Path
    display: str
    item_count: int
    error: str = ""


@dataclass
class World:
    profiles_dir: Path | None = None
    exp_dir: Path | None = None
    mission_dir: Path | None = None
    map_exp_dir: Path | None = None
    traders: dict[str, TraderInfo] = field(default_factory=dict)
    markets: dict[str, MarketInfo] = field(default_factory=dict)
    points: list[MapPoint] = field(default_factory=list)
    map_files: list[Path] = field(default_factory=list)
    zones: dict[str, SafeZone] = field(default_factory=dict)
    loadouts: dict[str, exp_ai.LoadoutInfo] = field(default_factory=dict)
    drops: dict[str, exp_ai.DropInfo] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    # ---- 关系 ----
    def traders_of_market(self, market: str) -> list[str]:
        return [t.stem for t in self.traders.values() if market in t.categories]

    def missing_categories(self, trader: str) -> list[str]:
        t = self.traders.get(trader)
        if t is None:
            return []
        return [c for c in t.categories if c not in self.markets]

    def points_of_trader(self, trader: str) -> list[MapPoint]:
        return [p for p in self.points if p.trader_key == trader]

    def trader_display(self, key: str) -> str:
        t = self.traders.get(key)
        return t.display if t is not None else ""

    def zone_of_xyz(self, x: float, z: float) -> tuple[SafeZone, float] | None:
        """按水平距离判定 (x, z) 落在哪个安全区半径内；取最近的。"""
        best: tuple[SafeZone, float] | None = None
        for zone in self.zones.values():
            px, _py, pz = zone.position
            dist = math.hypot(x - px, z - pz)
            if dist <= zone.radius + 1e-6 and (best is None or dist < best[1]):
                best = (zone, dist)
        return best

    def zone_of_point(self, point: MapPoint) -> tuple[SafeZone, float] | None:
        return self.zone_of_xyz(point.x, point.z)

    def points_in_zone(self, zone_stem: str) -> list[MapPoint]:
        zone = self.zones.get(zone_stem)
        if zone is None:
            return []
        px, _py, pz = zone.position
        return [p for p in self.points
                if math.hypot(p.x - px, p.z - pz) <= zone.radius + 1e-6]

    def traders_in_zone(self, zone_stem: str) -> list[str]:
        seen: list[str] = []
        for p in self.points_in_zone(zone_stem):
            if p.trader_key and p.trader_key not in seen:
                seen.append(p.trader_key)
        return sorted(seen, key=str.lower)

    def markets_in_zone(self, zone_stem: str) -> list[str]:
        out: list[str] = []
        for key in self.traders_in_zone(zone_stem):
            t = self.traders.get(key)
            if t is None:
                continue
            for c in t.categories:
                if c in self.markets and c not in out:
                    out.append(c)
        return sorted(out, key=str.lower)


def _read_exp_dirs(exp_dir: Path | None) -> tuple[dict[str, TraderInfo], dict[str, MarketInfo], list[str]]:
    traders: dict[str, TraderInfo] = {}
    markets: dict[str, MarketInfo] = {}
    errors: list[str] = []
    if exp_dir is None:
        return traders, markets, errors
    tdir = exp_dir / "Traders"
    if tdir.is_dir():
        for f in sorted(tdir.glob("*.json"), key=lambda p: p.name.lower()):
            if not f.is_file() or ".bak" in f.name.lower():
                continue
            try:
                data = json.loads(f.read_bytes().decode("utf-8-sig"))
                if not isinstance(data, dict):
                    raise ValueError("顶层不是对象")
            except Exception as exc:  # noqa: BLE001
                traders[f.stem] = TraderInfo(f.stem, f, f.stem, [], 0, str(exc))
                errors.append(f"Traders/{f.name} 读取失败：{exc}")
                continue
            cats = [str(x) for x in (data.get("Categories") or []) if isinstance(x, str)]
            items = data.get("Items")
            traders[f.stem] = TraderInfo(
                stem=f.stem, path=f,
                display=str(data.get("DisplayName") or f.stem),
                categories=cats,
                items_count=len(items) if isinstance(items, (dict, list)) else 0,
            )
    mdir = exp_dir / "Market"
    if mdir.is_dir():
        for f in sorted(mdir.glob("*.json"), key=lambda p: p.name.lower()):
            if not f.is_file() or ".bak" in f.name.lower():
                continue
            try:
                data = json.loads(f.read_bytes().decode("utf-8-sig"))
                if not isinstance(data, dict):
                    raise ValueError("顶层不是对象")
            except Exception as exc:  # noqa: BLE001
                markets[f.stem] = MarketInfo(f.stem, f, f.stem, 0, str(exc))
                errors.append(f"Market/{f.name} 读取失败：{exc}")
                continue
            items = data.get("Items")
            markets[f.stem] = MarketInfo(
                stem=f.stem, path=f,
                display=str(data.get("DisplayName") or f.stem),
                item_count=len(items) if isinstance(items, list) else 0,
            )
    return traders, markets, errors


def _sig_of_files(folder: Path | None, pattern: str) -> list[tuple[str, int, int]]:
    if folder is None or not folder.is_dir():
        return []
    out: list[tuple[str, int, int]] = []
    try:
        for f in folder.glob(pattern):
            if not f.is_file() or ".bak" in f.name.lower():
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            out.append((f.name.lower(), st.st_mtime_ns, st.st_size))
    except OSError:
        return []
    out.sort()
    return out


def _world_sig(exp_dir: Path | None, m_exp: Path | None) -> tuple:
    """商店世界数据签名：任一来源文件改名 / 改大小 / 改 mtime 即失效。"""
    if exp_dir is None:
        exp_sig: tuple = ()
    else:
        exp_sig = (
            tuple(_sig_of_files(exp_dir / "Traders", "*.json")),
            tuple(_sig_of_files(exp_dir / "Market", "*.json")),
            tuple(_sig_of_files(exp_dir / "Loadouts", "*.json")),
            tuple(_sig_of_files(exp_dir / "AI" / "LootDrops", "*.json")),
            tuple(_sig_of_files(exp_dir / "Settings", "AISettings.json")),
        )
    if m_exp is None:
        map_sig: tuple = ()
    else:
        map_sig = (
            tuple(_sig_of_files(m_exp / "traders", "*.map")),
            tuple(_sig_of_files(m_exp / "traderzones", "*.json")),
        )
    return (str(exp_dir) if exp_dir else "", str(m_exp) if m_exp else "", exp_sig, map_sig)


_WORLD_CACHE: dict[tuple[str, str], tuple[tuple, "World"]] = {}
_WORLD_CACHE_MAX = 8


def clear_world_cache() -> None:
    """清空商店世界缓存（写盘 / 测试改文件后可调用；正常由文件签名自动失效）。"""
    _WORLD_CACHE.clear()


def load_world(profiles_dir: Any, mission_dir: Any) -> World:
    """按「当前模组配置 + 当前地图」加载 EXP 配置与地图侧数据的关系索引。

    同一批文件（按 mtime+size 判定）第二次进入不再重读 270+ 个 JSON / .map。
    """
    exp_dir = profile_exp_dir(profiles_dir)
    m_exp = map_exp_dir(mission_dir)
    sig = _world_sig(exp_dir, m_exp)
    ckey = (str(exp_dir) if exp_dir else "", str(m_exp) if m_exp else "")
    hit = _WORLD_CACHE.get(ckey)
    if hit is not None and hit[0] == sig:
        return hit[1]
    w = World(
        profiles_dir=Path(profiles_dir) if profiles_dir else None,
        exp_dir=exp_dir,
        mission_dir=Path(mission_dir) if mission_dir else None,
        map_exp_dir=m_exp,
    )
    if exp_dir is not None and not exp_dir.is_dir():
        w.errors.append(f"未找到当前模组配置目录：{exp_dir}")
    traders, markets, errs = _read_exp_dirs(exp_dir)
    w.traders = traders
    w.markets = markets
    w.errors.extend(errs)
    points, files, perrs = read_map_points(m_exp)
    w.points = points
    w.map_files = files
    w.errors.extend(perrs)
    zones, zerrs = load_safe_zones(m_exp)
    w.zones = {z.stem: z for z in zones}
    w.errors.extend(zerrs)
    w.loadouts = exp_ai.load_loadouts(exp_dir)
    w.drops = exp_ai.load_drops(exp_dir)
    if len(_WORLD_CACHE) >= _WORLD_CACHE_MAX:
        _WORLD_CACHE.clear()
    _WORLD_CACHE[ckey] = (sig, w)
    return w


def dump_map_point(p: MapPoint) -> str:
    """调试 / 测试用：标准格式输出一行。"""
    return (
        f"{p.full_class}|{p.x:.6f} {p.y:.6f} {p.z:.6f}"
        f"|{p.yaw:.6f} {p.pitch:.6f} {p.roll:.6f}|{p.clothes}"
    )
