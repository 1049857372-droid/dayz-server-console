"""EXP 商店配置检测 / 自动修复（**内置实现**，不依赖任何外部 exe 或工具路径）。

检测规则对齐社区工具 check_expansion_market_variants（lava76，GPL-3.0）的行为，
用本工程自己的代码实现，直接对「当前模组配置」的 ExpansionMod 目录做扫描：

- Market：重复 ClassName（保留变体 / 附件更全的一条）、空类名 / 非法字符类名、
  Items / Variants / SpawnAttachments 结构错误、变体归属问题；
- 附件：SpawnAttachments 里的物品在商店里完全没有对应条目 → 自动补进
  ``Market/Missing_Attachments_N.json``；
- Traders：固定商品在商店不存在、附件/变体链推导出的经营分类缺失（补 ``分类:3``）。

写回沿用 ``exp_cfg`` 的排版保留 + ``.bak_<时间>`` 备份（新建文件除外）。
"""
from __future__ import annotations

import json
import time
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import exp_cfg
from .exp_cfg import MARKET, TRADER

CLASSNAME_ALPHABET = frozenset(
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz"
)

MISSING_DISPLAY = "缺失附件（自动补齐）"


# ---------------------------------------------------------------- 结果模型
@dataclass
class Issue:
    file: str            # 相对 ExpansionMod 的路径，如 Market/MOD_CP.json
    message: str
    fixed: bool = False


@dataclass
class FixResult:
    ok: bool = False
    mode: str = "check"          # check | fix
    target: Path | None = None
    issues: int | None = None
    issue_files: int | None = None
    fixed: int | None = None
    fixed_total: int | None = None
    total_files: int = 0
    details: list[Issue] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    created: list[str] = field(default_factory=list)
    output: str = ""
    seconds: float = 0.0
    error: str = ""


@dataclass
class _FileState:
    path: Path
    rel: str
    kind: str
    data: dict
    layout: exp_cfg.Layout
    text: str
    modified: bool = False


def _sanitize(name: str) -> str:
    return "".join(c if c in CLASSNAME_ALPHABET else "_" for c in name)


class _Checker:
    def __init__(self, exp_dir: Path, fix: bool, stamp: str) -> None:
        self.exp_dir = exp_dir
        self.market_root = exp_dir / "Market"
        self.fix = fix
        self.stamp = stamp
        self.states: list[_FileState] = []
        self.issues: list[Issue] = []
        self.all_parents: dict[str, dict] = {}
        self.item_file: dict[str, _FileState] = {}
        self.all_variants: dict[str, list[str]] = defaultdict(list)
        self.category_index: dict[str, _FileState] = {}
        self.modified: list[str] = []
        self.created: list[str] = []

    # ------------------------------------------------------------ 工具
    def _add(self, state: _FileState, msg: str, fixed: bool = False) -> Issue:
        issue = Issue(file=state.rel, message=msg, fixed=fixed)
        self.issues.append(issue)
        return issue

    def _touch(self, state: _FileState) -> None:
        state.modified = True
        if state.rel not in self.modified:
            self.modified.append(state.rel)

    # ------------------------------------------------------------ 加载
    def load(self) -> None:
        for sub, kind in (("Market", MARKET), ("Traders", TRADER)):
            root = self.exp_dir / sub
            if not root.is_dir():
                continue
            files = sorted(
                (p for p in root.rglob("*.json") if p.is_file()),
                key=lambda p: str(p).lower(),
            )
            for path in files:
                rel = f"{sub}/{path.relative_to(root).as_posix()}"
                try:
                    raw = path.read_bytes()
                    text = raw.decode("utf-8-sig")
                    data = json.loads(text)
                except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self.issues.append(Issue(file=rel, message=f"JSON 读取失败：{exc}"))
                    continue
                if not isinstance(data, dict):
                    self.issues.append(Issue(file=rel, message="顶层不是 JSON 对象"))
                    continue
                state = _FileState(
                    path=path, rel=rel, kind=kind, data=data,
                    layout=exp_cfg.detect_layout(text, raw), text=text,
                )
                self.states.append(state)
                if kind == MARKET:
                    key = path.relative_to(root).with_suffix("").as_posix().lower()
                    self.category_index[key] = state
                    self.category_index.setdefault(path.stem.lower(), state)

    # ------------------------------------------------------------ 第一步：清理 / 索引
    def step_index(self) -> None:
        for state in self.states:
            data = state.data
            if data.get("Categories") is not None:
                self._check_trader_shape(state)
                continue
            self._index_market(state)

    def _check_trader_shape(self, state: _FileState) -> None:
        cats = state.data.get("Categories")
        if not isinstance(cats, list):
            issue = self._add(state, "Categories 不是列表")
            if self.fix:
                state.data["Categories"] = []
                self._touch(state)
                issue.fixed = True
        items = state.data.get("Items")
        if items is not None and not isinstance(items, dict):
            issue = self._add(state, "商人 Items 不是对象")
            if self.fix:
                state.data["Items"] = {}
                self._touch(state)
                issue.fixed = True

    def _index_market(self, state: _FileState) -> None:
        data = state.data
        items = data.get("Items", [])
        if not isinstance(items, list):
            issue = self._add(state, "Items 不是列表")
            if self.fix:
                data["Items"] = []
                self._touch(state)
                issue.fixed = True
            return

        # Items 被多套了一层列表：解包
        if items and isinstance(items[0], list) and items[0] and isinstance(items[0][0], dict):
            issue = self._add(state, "Items 多套了一层列表")
            if self.fix:
                items = items[0]
                data["Items"] = items
                self._touch(state)
                issue.fixed = True
            else:
                items = [x for x in items if isinstance(x, dict)]

        for item in list(items):
            if not isinstance(item, dict):
                issue = self._add(state, "Items 里有非对象条目")
                if self.fix:
                    items.remove(item)
                    self._touch(state)
                    issue.fixed = True
                continue

            raw_parent = item.get("ClassName", "")
            parent = raw_parent if isinstance(raw_parent, str) else ("" if raw_parent is None else str(raw_parent))
            if not parent.strip():
                issue = self._add(state, "ClassName 为空")
                if self.fix:
                    items.remove(item)
                    self._touch(state)
                    issue.fixed = True
                continue

            safe = _sanitize(parent)
            if safe != parent:
                issue = self._add(state, f"类名含非法字符：'{parent}' → '{safe}'")
                if self.fix:
                    item["ClassName"] = safe
                    self._touch(state)
                    issue.fixed = True
                    parent = safe
            parent_low = parent.lower()

            variants_orig = item.get("Variants", [])
            if not isinstance(variants_orig, list):
                issue = self._add(state, f"Variants 不是列表（{parent}）")
                if self.fix:
                    item["Variants"] = []
                    self._touch(state)
                    issue.fixed = True
                variants_orig = []

            atts_orig = item.get("SpawnAttachments", [])
            if not isinstance(atts_orig, list):
                issue = self._add(state, f"SpawnAttachments 不是列表（{parent}）")
                if self.fix:
                    item["SpawnAttachments"] = []
                    self._touch(state)
                    issue.fixed = True
                atts_orig = []

            existing = self.all_parents.get(parent_low)
            if existing is not None:
                exist_state = self.item_file[parent_low]
                ex_vars = existing.get("Variants", [])
                ex_atts = existing.get("SpawnAttachments", [])
                ex_score = (len(ex_vars) if isinstance(ex_vars, list) else 0,
                            len(ex_atts) if isinstance(ex_atts, list) else 0)
                cur_score = (len(variants_orig), len(atts_orig))
                if ex_score[0] < cur_score[0] or ex_score[1] < cur_score[1]:
                    drop, drop_state = existing, exist_state
                    keep, keep_state = item, state
                else:
                    drop, drop_state = item, state
                    keep, keep_state = existing, exist_state
                drop_name = str(drop.get("ClassName") or parent_low)
                issue = self._add(drop_state, f"重复商品：'{drop_name}'")
                if self.fix:
                    drop_items = drop_state.data.get("Items", [])
                    if isinstance(drop_items, list):
                        try:
                            drop_items.remove(drop)
                        except ValueError:
                            pass
                    self._touch(drop_state)
                    self.all_parents[parent_low] = keep
                    self.item_file[parent_low] = keep_state
                    issue.fixed = True
                continue

            self.all_parents[parent_low] = item
            self.item_file[parent_low] = state

            variants_new: list[str] = []
            for variant in variants_orig:
                if not isinstance(variant, str):
                    continue
                if not variant.strip():
                    issue = self._add(state, f"空变体（{parent}）")
                    if self.fix:
                        self._touch(state)
                        issue.fixed = True
                    continue
                v_safe = _sanitize(variant)
                if v_safe != variant:
                    issue = self._add(state, f"变体类名含非法字符：'{variant}' → '{v_safe}'")
                    if self.fix:
                        variant = v_safe
                        self._touch(state)
                        issue.fixed = True
                variants_new.append(variant)
                self.all_variants[variant.lower()].append(parent_low)
            if self.fix and variants_new != variants_orig:
                item["Variants"] = variants_new

    # ------------------------------------------------------------ 第二步：关系检查
    def step_relations(self) -> None:
        # 1) 商人：固定商品 / 经营分类
        for state in self.states:
            if state.kind != TRADER:
                continue
            cats = state.data.get("Categories")
            if not isinstance(cats, list):
                continue
            items = state.data.get("Items", {})
            if not isinstance(items, dict):
                items = {}
            self._process_trader(state, cats, items)

        # 2) 商品：变体归属 / 缺失附件
        attachments_to_add: dict[str, dict | None] = {}
        for state in self.states:
            if state.kind != MARKET:
                continue
            items = state.data.get("Items", [])
            if not isinstance(items, list):
                continue
            for item in list(items):
                if not isinstance(item, dict):
                    continue
                parent = str(item.get("ClassName") or "")
                variants = item.get("Variants", [])
                if isinstance(variants, list):
                    for variant in list(variants):
                        if isinstance(variant, str) and variant.strip():
                            self._process_variant(
                                state, item, variant.lower(), self.all_variants[variant.lower()]
                            )
                atts_orig = item.get("SpawnAttachments", [])
                if not isinstance(atts_orig, list):
                    continue
                atts_new: list = []
                for att in list(atts_orig):
                    if not isinstance(att, str):
                        atts_new.append(att)
                        continue
                    if not att.strip():
                        issue = self._add(state, f"空附件（{parent}）")
                        if self.fix:
                            issue.fixed = True
                            self._touch(state)
                        continue
                    a_safe = _sanitize(att)
                    if a_safe != att:
                        issue = self._add(state, f"附件类名含非法字符：'{att}' → '{a_safe}'")
                        if self.fix:
                            att = a_safe
                            issue.fixed = True
                            self._touch(state)
                    atts_new.append(att)
                    low = att.lower()
                    if (
                        low not in self.all_parents
                        and low not in self.all_variants
                        and low not in attachments_to_add
                    ):
                        issue = self._add(state, f"附件 '{att}'（属于 {parent}）在商店里不存在")
                        if self.fix:
                            attachments_to_add[low] = {
                                "ClassName": att,
                                "MaxPriceThreshold": 0,
                                "MinPriceThreshold": 0,
                                "SellPricePercent": 0.0,
                                "MaxStockThreshold": 1,
                                "MinStockThreshold": 1,
                                "QuantityPercent": -1,
                                "SpawnAttachments": [],
                                "Variants": [],
                            }
                            issue.fixed = True
                        else:
                            attachments_to_add[low] = None
                if self.fix and atts_new != atts_orig:
                    item["SpawnAttachments"] = atts_new
        if self.fix and attachments_to_add:
            self._write_missing_attachments(attachments_to_add)

    def _process_variant(
        self, state: _FileState, item: dict, variant_low: str, parents: list[str]
    ) -> None:
        same_parent_counts: dict[str, int] = {}
        for parent_low in list(parents):
            if variant_low == parent_low:
                issue = self._add(state, f"变体 '{variant_low}' 把自己列为变体")
                try:
                    parents.remove(parent_low)
                except ValueError:
                    pass
                if self.fix:
                    self._update_variants(variant_low, item)
                    self._touch(state)
                    issue.fixed = True
            else:
                same_parent_counts[parent_low] = same_parent_counts.get(parent_low, 0) + 1

        own_vars = self.all_parents.get(variant_low, {}).get("Variants", [])
        if isinstance(own_vars, list) and own_vars:
            for parent_low in list(parents):
                if parent_low != variant_low:
                    issue = self._add(
                        state,
                        f"变体 '{variant_low}' 自己还有变体，却又是 '{parent_low}' 的变体",
                    )
                    if self.fix:
                        self._update_variants(variant_low, self.all_parents[parent_low])
                        self._touch(state)
                        issue.fixed = True

        if len(parents) > 1:
            for parent_low, cnt in same_parent_counts.items():
                if cnt > 1:
                    issue = self._add(
                        state, f"'{parent_low}' 重复列出变体 '{variant_low}' {cnt} 次"
                    )
                    n = cnt
                    while n > 1:
                        try:
                            parents.remove(parent_low)
                        except ValueError:
                            break
                        n -= 1
                    if self.fix and parent_low in self.all_parents:
                        self._update_variants(
                            variant_low, self.all_parents[parent_low], add_once=True
                        )
                        self._touch(state)
                        issue.fixed = True
            if len(parents) > 1:
                issue = self._add(
                    state, f"变体 '{variant_low}' 同时属于多个物品：{'、'.join(parents)}"
                )
                if self.fix:
                    for p_low in parents[1:]:
                        if p_low in self.all_parents:
                            self._update_variants(variant_low, self.all_parents[p_low])
                    self._touch(state)
                    issue.fixed = True
                parents[1:] = []

        if parents:
            v_state = self.item_file.get(variant_low)
            if v_state is not None and v_state is not state:
                issue = self._add(
                    state, f"变体 '{variant_low}' 实际在另一个分类 '{v_state.rel}'"
                )
                if self.fix:
                    v_item = self.all_parents.get(variant_low)
                    if v_item is not None:
                        old_items = v_state.data.get("Items", [])
                        if isinstance(old_items, list):
                            try:
                                old_items.remove(v_item)
                            except ValueError:
                                pass
                        new_items = state.data.get("Items", [])
                        if isinstance(new_items, list):
                            new_items.append(v_item)
                        self._touch(v_state)
                        self._touch(state)
                        self.item_file[variant_low] = state
                        issue.fixed = True

    @staticmethod
    def _update_variants(variant_low: str, parent_item: dict, add_once: bool = False) -> None:
        src = parent_item.get("Variants", [])
        if not isinstance(src, list):
            return
        out: list = []
        add = add_once
        for variant in src:
            if not isinstance(variant, str) or variant.lower() != variant_low or add:
                out.append(variant)
                if add and isinstance(variant, str) and variant.lower() == variant_low:
                    add = False
        if out != src:
            parent_item["Variants"] = out

    # ------------------------------------------------------------ 商人分类
    def _process_trader(self, state: _FileState, cats: list, items: dict) -> None:
        category_names_lower: list[str] = []
        for entry in cats:
            if not isinstance(entry, str):
                continue
            if ":" in entry:
                cname = entry.split(":", 1)[0]
            else:
                cname = entry
            category_names_lower.append(cname.lower())

        item_names_lower: list[str] = []
        for name in list(items.keys()):
            low = str(name).lower()
            if low not in self.all_parents and low not in self.all_variants:
                issue = self._add(state, f"固定商品 '{name}' 在商店里不存在")
                if self.fix:
                    items.pop(name, None)
                    self._touch(state)
                    issue.fixed = True
                    continue
            item_names_lower.append(low)

        for cname_low in list(category_names_lower):
            cstate = self.category_index.get(cname_low)
            if cstate is None or cstate.data.get("Categories"):
                continue
            c_items = cstate.data.get("Items", [])
            if not isinstance(c_items, list):
                continue
            for item in c_items:
                if isinstance(item, dict):
                    self._check_add_trader_categories(
                        item, 1, False, False, 0,
                        category_names_lower, item_names_lower,
                        state, cats, items,
                    )

    def _check_add_trader_categories(
        self,
        item: dict,
        buy_sell: int,
        is_variant: bool,
        is_attachment: bool,
        level: int,
        category_names_lower: list[str],
        item_names_lower: list[str],
        state: _FileState,
        trader_cats: list,
        trader_items: dict,
    ) -> None:
        if level > 24:
            return
        variants = item.get("Variants", [])
        if isinstance(variants, list):
            for variant in variants:
                if isinstance(variant, str):
                    self._check_add_trader_category(
                        variant, buy_sell, True, is_attachment, level,
                        category_names_lower, item_names_lower,
                        state, trader_cats, trader_items,
                    )
        atts = item.get("SpawnAttachments", [])
        if not isinstance(atts, list):
            return
        for att in atts:
            if not isinstance(att, str):
                continue
            att_low = att.lower()
            is_var = att_low in self.all_variants
            self._check_add_trader_category(
                att, 3, is_var, True, level + 1,
                category_names_lower, item_names_lower,
                state, trader_cats, trader_items,
            )
            att_item = self.all_parents.get(att_low)
            if att_item is not None:
                self._check_add_trader_categories(
                    att_item, 3, is_var, True, level + 1,
                    category_names_lower, item_names_lower,
                    state, trader_cats, trader_items,
                )

    def _check_add_trader_category(
        self,
        item_name: str,
        buy_sell: int,
        is_variant: bool,
        is_attachment: bool,
        level: int,
        category_names_lower: list[str],
        item_names_lower: list[str],
        state: _FileState,
        trader_cats: list,
        trader_items: dict,
    ) -> None:
        if not (is_variant and is_attachment):
            return
        low = item_name.lower()
        for parent_low in list(self.all_variants.get(low, [])):
            if parent_low in item_names_lower:
                return
            p_state = self.item_file.get(parent_low)
            if p_state is None:
                continue
            category = p_state.path.stem
            cat_low = category.lower()
            if cat_low not in category_names_lower:
                issue = self._add(state, f"缺少经营分类 '{category}'")
                category_names_lower.append(cat_low)
                if self.fix:
                    trader_cats.append(f"{category}:{buy_sell}")
                    self._touch(state)
                    issue.fixed = True

    # ------------------------------------------------------------ 缺失附件 / 保存
    def _write_missing_attachments(self, attachments_to_add: dict[str, dict | None]) -> None:
        items = [v for v in attachments_to_add.values() if v]
        if not items:
            return
        root = self.market_root
        if not root.is_dir():
            return
        num = 1
        while (root / f"Missing_Attachments_{num}.json").exists():
            num += 1
        path = root / f"Missing_Attachments_{num}.json"
        data = {
            "m_Version": 12,
            "DisplayName": MISSING_DISPLAY,
            "Icon": "",
            "Color": "",
            "IsExchange": 0,
            "InitStockPercent": 75,
            "Items": items,
        }
        doc = exp_cfg.Doc(
            path=path, kind=MARKET, data=data,
            layout=exp_cfg.Layout(indent=4, crlf=False, trailing="\n", bom=False),
            saved_text="",
        )
        exp_cfg.save_doc(doc, self.stamp)
        self.created.append(f"Market/{path.name}")

    def save(self) -> None:
        for state in self.states:
            if not state.modified:
                continue
            doc = exp_cfg.Doc(
                path=state.path, kind=state.kind, data=state.data,
                layout=state.layout, saved_text=state.text,
            )
            exp_cfg.save_doc(doc, self.stamp)


# ---------------------------------------------------------------- 对外接口
def run_check(
    exp_dir: Path | str,
    fix: bool = False,
    stamp: str | None = None,
) -> FixResult:
    """检测（只读）或自动修复当前模组配置的 ExpansionMod 目录。"""
    t0 = time.monotonic()
    exp = Path(exp_dir)
    res = FixResult(mode="fix" if fix else "check", target=exp)
    if not exp.exists():
        res.error = f"当前模组配置目录不存在：{exp}"
        res.seconds = time.monotonic() - t0
        return res
    if not exp.is_dir():
        res.error = f"不是文件夹：{exp}"
        res.seconds = time.monotonic() - t0
        return res
    if not (exp / "Market").is_dir() and not (exp / "Traders").is_dir():
        res.error = f"目录下没有 Traders / Market 文件夹：{exp}"
        res.seconds = time.monotonic() - t0
        return res

    if stamp is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    chk = _Checker(exp, fix=fix, stamp=stamp)
    try:
        chk.load()
        chk.step_index()
        chk.step_relations()
        if fix:
            chk.save()
    except Exception as exc:  # noqa: BLE001
        res.error = f"检测过程出错：{exc}"
        res.seconds = time.monotonic() - t0
        return res

    res.ok = True
    res.seconds = time.monotonic() - t0
    res.total_files = len(chk.states)
    res.details = chk.issues
    res.issues = len(chk.issues)
    res.issue_files = len({i.file for i in chk.issues})
    res.modified = chk.modified
    res.created = chk.created
    if fix:
        res.fixed = sum(1 for i in chk.issues if i.fixed)
        res.fixed_total = len(chk.issues)
    res.output = _format_output(res)
    return res


def _format_output(res: FixResult) -> str:
    lines = [f"共 {res.total_files} 个文件"]
    groups: dict[str, list[Issue]] = {}
    for it in res.details:
        groups.setdefault(it.file, []).append(it)
    for rel, items in groups.items():
        n_fixed = sum(1 for i in items if i.fixed)
        head = f"{rel}（{len(items)}）"
        if res.mode == "fix":
            head = f"{rel}（已修复 {n_fixed}/{len(items)}）"
        lines.append("")
        lines.append(head)
        for it in items:
            mark = "✓" if it.fixed else "·"
            lines.append(f"  {mark} {it.message}")
    lines.append("")
    if res.mode == "fix":
        lines.append(
            f"已修复 {res.fixed or 0}/{res.fixed_total or 0} 个问题"
            f"（涉及 {res.issue_files or 0} 个文件）"
        )
        if res.created:
            lines.append("新建文件：" + "、".join(res.created))
        if res.modified:
            lines.append(f"写回文件：{len(res.modified)} 个（均已保留 .bak_ 备份）")
    elif not res.details:
        lines.append("没有发现问题。")
    else:
        lines.append(f"发现 {res.issues} 个问题（涉及 {res.issue_files} 个文件）")
    return "\n".join(lines)


def snapshot_exp_config(exp_dir: Path | str, dest_dir: Path | str,
                        stamp: str | None = None) -> Path | None:
    """修复前把 Traders / Market 打包成 zip 快照（控制台侧备份）。"""
    exp_dir = Path(exp_dir)
    if not exp_dir.is_dir():
        return None
    if stamp is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_dir = Path(dest_dir)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    dest = dest_dir / f"exp_config_{stamp}.zip"
    added = 0
    try:
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
            for sub in ("Traders", "Market"):
                folder = exp_dir / sub
                if not folder.is_dir():
                    continue
                for p in sorted(folder.rglob("*")):
                    if p.is_file():
                        zf.write(p, arcname=str(Path(sub) / p.relative_to(folder)))
                        added += 1
    except OSError:
        try:
            dest.unlink()
        except OSError:
            pass
        return None
    if added == 0:
        try:
            dest.unlink()
        except OSError:
            pass
        return None
    return dest
