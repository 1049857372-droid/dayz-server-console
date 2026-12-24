"""ExpansionMod 商人 / 商品配置（Traders、Market）读写内核。

纯数据层：不依赖 PySide6，方便单测。

- 读取时检测原文件的缩进、换行、BOM、末尾换行，写回时按原样还原；
- 保存前自动备份 ``.bak_<时间戳>``，写临时文件再原子替换，避免写一半损坏；
- 配置目录定位顺序：用户指定（settings.exp_config_dir）→ 工作区 profiles →
  服务器目录下的 A_Profiles → 已知部署路径。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

TRADER = "trader"
MARKET = "market"
DIR_NAMES = {TRADER: "Traders", MARKET: "Market"}
KIND_LABELS = {TRADER: "EXP 商人", MARKET: "EXP 商品"}

# 标准字段顺序（新建 / 规范化条目时按此排序）
TRADER_KEYS = [
    "m_Version", "DisplayName", "MinRequiredReputation", "MaxRequiredReputation",
    "RequiredFaction", "RequiredCompletedQuestID", "TraderIcon", "Currencies",
    "DisplayCurrencyValue", "DisplayCurrencyName", "UseCategoryOrder",
    "Categories", "Items",
]
MARKET_KEYS = [
    "m_Version", "DisplayName", "Icon", "Color", "IsExchange",
    "InitStockPercent", "Items",
]
ITEM_KEYS = [
    "ClassName", "MaxPriceThreshold", "MinPriceThreshold", "SellPricePercent",
    "MaxStockThreshold", "MinStockThreshold", "QuantityPercent",
    "SpawnAttachments", "Variants",
]

TRADER_ICON_SUGGESTIONS = [
    "Trader", "Backpack", "Shotgun", "Car", "Helicopter", "Nails",
    "Can Of Beans Big", "Medic Box", "Deliver", "Gun", "Square",
]
MARKET_ICON_SUGGESTIONS = ["Deliver", "Car", "Square", "Gun"]
CURRENCY_SUGGESTIONS = [
    "expansionbanknotehryvnia", "expansiongoldnugget", "expansionsilvernugget",
]
DEFAULT_COLOR = "FBFCFEFF"

# 配置目录只跟随「当前模组配置」（ws.profiles_dir），不提供手动选择、不硬编码兜底


# ---------------------------------------------------------------- 文件格式
@dataclass
class Layout:
    """原文件的排版特征，写回时照原样还原。"""
    indent: int | str = 4
    crlf: bool = False
    trailing: str = ""
    bom: bool = False


def detect_layout(text: str, raw: bytes) -> Layout:
    crlf = "\r\n" in text
    if text.endswith("\r\n"):
        trailing = "\r\n"
    elif text.endswith("\n"):
        trailing = "\n"
    else:
        trailing = ""
    m = re.search(r'^([ \t]+)"', text, re.M)
    if m and m.group(1).startswith("\t"):
        indent: int | str = "\t"
    elif m:
        indent = len(m.group(1))
    else:
        indent = 4
    return Layout(indent=indent, crlf=crlf, trailing=trailing,
                  bom=raw.startswith(b"\xef\xbb\xbf"))


def serialize(data: Any, layout: Layout) -> str:
    body = json.dumps(data, ensure_ascii=False, indent=layout.indent)
    if layout.crlf:
        body = body.replace("\n", "\r\n")
    return body + layout.trailing


@dataclass
class Doc:
    path: Path
    kind: str
    data: dict
    layout: Layout
    saved_text: str = ""

    @property
    def name(self) -> str:
        return self.path.stem

    @property
    def display_name(self) -> str:
        return str(self.data.get("DisplayName") or self.name)

    def serialize(self) -> str:
        return serialize(self.data, self.layout)

    def is_dirty(self) -> bool:
        return self.serialize() != self.saved_text


def infer_kind(path: Path) -> str:
    parent = Path(path).parent.name.lower()
    if parent == "traders":
        return TRADER
    if parent == "market":
        return MARKET
    return MARKET


def load_doc(path: Path, kind: str | None = None) -> Doc:
    """读取一个 Trader / Market JSON，保留原排版特征。"""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"读取失败：{exc}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"不是 UTF-8 文本：{exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 解析失败（第 {exc.lineno} 行）：{exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError("JSON 顶层不是对象（{...}）")
    if kind is None:
        kind = infer_kind(path)
    layout = detect_layout(text, raw)
    return Doc(path=path, kind=kind, data=data, layout=layout, saved_text=text)


def save_doc(doc: Doc, stamp: str | None = None, backup: bool = True) -> Path | None:
    """写回配置：默认先备份 ``.bak_<时间戳>`` 再原子替换；``backup=False`` 用于已做快照的批量写。
    返回备份路径（无改动或无备份返回 None）。"""
    text = doc.serialize()
    if text == doc.saved_text and doc.path.is_file():
        return None
    if stamp is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path: Path | None = None
    if backup and doc.path.is_file():
        try:
            from . import snapshots as _bk
            backup_path = _bk.snapshot_before_write(doc.path, tag=stamp)
        except Exception:  # noqa: BLE001
            backup_path = doc.path.with_name(f"{doc.path.name}.bak_{stamp}")
            shutil.copy2(doc.path, backup_path)
    payload = (b"\xef\xbb\xbf" if doc.layout.bom else b"") + text.encode("utf-8")
    tmp = doc.path.with_name(doc.path.name + ".tmp_saving")
    tmp.write_bytes(payload)
    os.replace(tmp, doc.path)
    doc.saved_text = text
    return backup_path


# ---------------------------------------------------------------- 目录定位
def is_exp_base(p: Path) -> bool:
    p = Path(p)
    return (p / "Traders").is_dir() or (p / "Market").is_dir()


def normalize_base(p: Path) -> Path:
    """把用户选的目录归到 ExpansionMod 根（支持选到 A_Profiles 或 ExpansionMod 本身）。"""
    p = Path(p)
    if is_exp_base(p):
        return p
    sub = p / "ExpansionMod"
    if sub.is_dir() and is_exp_base(sub):
        return sub
    return p


def candidate_bases(ws: Any, settings: Any = None) -> list[Path]:
    """只跟随当前模组配置：``ws.profiles_dir`` 下的 ExpansionMod（或它本身）。"""
    del settings  # 不再读取 settings.exp_config_dir：不支持手动选目录
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Any) -> None:
        pp = Path(p)
        key = str(pp).replace("\\", "/").rstrip("/").lower()
        if key in seen:
            return
        seen.add(key)
        out.append(pp)

    prof = getattr(ws, "profiles_dir", None) if ws is not None else None
    if prof:
        p = Path(prof)
        if p.name.lower() == "expansionmod":
            add(p)
        else:
            add(p / "ExpansionMod")
            if (p / "Traders").is_dir() or (p / "Market").is_dir():
                add(p)
    return out


def resolve_base(ws: Any, settings: Any) -> Path | None:
    """找到实际存在的 ExpansionMod 配置目录（含 Traders 或 Market）。"""
    for cand in candidate_bases(ws, settings):
        try:
            if cand.is_dir() and is_exp_base(cand):
                return cand
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- 列表读取
@dataclass
class FileEntry:
    kind: str
    stem: str
    display: str
    path: Path
    mtime: float = 0.0
    error: str = ""


def _read_display(path: Path, stem: str) -> tuple[str, str]:
    """只取 DisplayName 用于列表显示；解析失败返回 (stem, 错误信息)。"""
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        return stem, str(exc)
    if not isinstance(data, dict):
        return stem, "顶层不是对象"
    return str(data.get("DisplayName") or stem), ""


def list_configs(base: Path) -> dict[str, list[FileEntry]]:
    """列出 Traders / Market 下的全部 *.json，按文件名排序。"""
    out: dict[str, list[FileEntry]] = {TRADER: [], MARKET: []}
    if base is None:
        return out
    for kind in (TRADER, MARKET):
        folder = Path(base) / DIR_NAMES[kind]
        if not folder.is_dir():
            continue
        try:
            files = sorted(folder.glob("*.json"), key=lambda p: p.stem.lower())
        except OSError:
            files = []
        for p in files:
            if not p.is_file():
                continue
            try:
                mtime = p.stat().st_mtime
            except OSError:
                mtime = 0.0
            disp, err = _read_display(p, p.stem)
            out[kind].append(FileEntry(kind=kind, stem=p.stem, display=disp,
                                       path=p, mtime=mtime, error=err))
    return out


def market_categories(base: Path | None) -> list[str]:
    """Market 目录下的分类名（文件名去 .json），供商人 Categories 引用。"""
    if base is None:
        return []
    folder = Path(base) / DIR_NAMES[MARKET]
    if not folder.is_dir():
        return []
    try:
        return sorted((p.stem for p in folder.glob("*.json") if p.is_file()), key=str.lower)
    except OSError:
        return []


# ---------------------------------------------------------------- 数值 / 颜色
_INT_RE = re.compile(r"^[+-]?\d+$")


def parse_number(text: str) -> int | float:
    s = str(text).strip()
    if _INT_RE.match(s):
        return int(s)
    return float(s)


def _to_int(text: Any, label: str, minimum: int | None = None) -> int:
    s = str(text).strip()
    try:
        v = int(parse_number(s))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{label} 必须是整数") from exc
    if minimum is not None and v < minimum:
        raise ValueError(f"{label} 不能小于 {minimum}")
    return v


def _to_num(text: Any, label: str) -> int | float:
    try:
        return parse_number(str(text))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{label} 必须是数字") from exc


def parse_name_list(text: str) -> list[str]:
    """类名列表：每行一个（也容忍逗号分隔）。"""
    out: list[str] = []
    for part in re.split(r"[\r\n,]+", str(text or "")):
        s = part.strip()
        if s:
            out.append(s)
    return out


def parse_rgba(text: str) -> tuple[int, int, int, int] | None:
    """解析 RRGGBB / RRGGBBAA（可带 #）。"""
    s = re.sub(r"[^0-9a-fA-F]", "", str(text or ""))
    if len(s) == 6:
        s += "FF"
    if len(s) != 8:
        return None
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4, 6))  # type: ignore[return-value]


def format_rgba(r: int, g: int, b: int, a: int = 255) -> str:
    return f"{r & 255:02X}{g & 255:02X}{b & 255:02X}{a & 255:02X}"


# ---------------------------------------------------------------- 商品条目
def new_market_item(klass: str = "") -> dict:
    return {
        "ClassName": klass,
        "MaxPriceThreshold": 200,
        "MinPriceThreshold": 100,
        "SellPricePercent": 10.0,
        "MaxStockThreshold": 1,
        "MinStockThreshold": 0,
        "QuantityPercent": -1,
        "SpawnAttachments": [],
        "Variants": [],
    }


def order_item(item: dict) -> dict:
    out: dict[str, Any] = {k: item.get(k) for k in ITEM_KEYS}
    for k, v in item.items():
        if k not in out:
            out[k] = v
    return out


def build_market_item(
    klass: str,
    min_price: str,
    max_price: str,
    sell_pct: str,
    min_stock: str,
    max_stock: str,
    qty_pct: str,
    attachments: str,
    variants: str,
) -> tuple[dict | None, str]:
    """校验并组装一条 Market 商品；失败返回 (None, 中文错误)。"""
    name = str(klass or "").strip()
    if not name:
        return None, "类名不能为空"
    if any(ch.isspace() for ch in name):
        return None, "类名不能包含空格"
    try:
        minp = _to_int(min_price, "最低价", 0)
        maxp = _to_int(max_price, "最高价", 0)
        sell = _to_num(sell_pct, "售卖%")
        if sell != -1 and sell < 0:
            raise ValueError("售卖% 只能是 -1（不出售）或 ≥ 0")
        mins = _to_int(min_stock, "最低库存", 0)
        maxs = _to_int(max_stock, "最高库存", 0)
        qty = _to_int(qty_pct, "数量%", -1)
        if qty > 100:
            raise ValueError("数量% 只能是 -1（不适用）或 0-100")
    except ValueError as exc:
        return None, str(exc)
    item = {
        "ClassName": name,
        "MaxPriceThreshold": maxp,
        "MinPriceThreshold": minp,
        "SellPricePercent": sell,
        "MaxStockThreshold": maxs,
        "MinStockThreshold": mins,
        "QuantityPercent": qty,
        "SpawnAttachments": parse_name_list(attachments),
        "Variants": parse_name_list(variants),
    }
    return item, ""


_TYPE_TAG_RE = re.compile(r"<type\b[^>]*>", re.IGNORECASE)
_NAME_ATTR_RE = re.compile(r'\bname\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)


def parse_types_names(text: str) -> list[str]:
    """从 types.xml 文本里提取全部 ``<type name="...">`` 类名（去重、保持顺序）。"""
    clean = re.sub(r"<!--.*?-->", "", str(text or ""), flags=re.S)
    out: list[str] = []
    seen: set[str] = set()
    for tag in _TYPE_TAG_RE.findall(clean):
        m = _NAME_ATTR_RE.search(tag)
        if not m:
            continue
        name = m.group(1).strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def build_batch_ops(mult_text: str, sell_text: str) -> tuple[tuple[float, int | float | None] | None, str]:
    """校验批量调价参数：返回 ((倍率, 售卖%或 None), 错误)。"""
    s = str(mult_text or "").strip()
    if s == "":
        return None, "价格倍率不能为空"
    try:
        mult = float(s)
    except ValueError:
        return None, "价格倍率必须是数字"
    if mult <= 0 or mult > 1000:
        return None, "价格倍率应在 0-1000 之间"
    sell_txt = str(sell_text or "").strip()
    sell: int | float | None = None
    if sell_txt != "":
        try:
            sell = parse_number(sell_txt)
        except ValueError:
            return None, "售卖% 必须是数字或留空"
        if sell != -1 and sell < 0:
            return None, "售卖% 只能是 -1（不出售）或 ≥ 0"
    if abs(mult - 1.0) < 1e-12 and sell is None:
        return None, "没有填写任何调整（倍率 1.0 且售卖% 留空）"
    return (mult, sell), ""
