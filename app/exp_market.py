"""EXP 商店检测与修复：内置实现。

检查并修复 DayZ Expansion Mod 的 Market（商品）与 Traders（交易者）配置 JSON。
检测规则参考开源工具 lava76/check_expansion_market_variants（GPL-3.0），
全部内置实现，不引用任何外部 exe / 脚本。

目录结构约定（ExpansionMod 目录下）：
    Market/   商品分类 JSON（含 Categories / Items / Variants / SpawnAttachments）
    Traders/  交易者 JSON

支持手动选择目录，智能识别：
  - 选到 Market / market 目录     → 自动找同级 Traders
  - 选到 Traders / traders 目录   → 自动找同级 Market
  - 选到 ExpansionMod 或任意父目录 → 在其下找 Market/ 与 Traders/ 子目录

检测在后台线程执行，逐条把问题回传到页面的操作记录；修复前自动留时间戳备份。
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .filedialogs import pick_dir
from .widgets import Btn, LogConsole, Panel

BRAND = "博铭"

# 目录名（大小写不敏感查找）
MARKET_NAMES = ("Market", "market")
TRADERS_NAMES = ("Traders", "traders")


@dataclass
class Issue:
    """一条检测结果。file 为相对路径；fixable 表示是否可用「一键修复」自动修正。"""

    file: str
    level: str          # critical / error / warning
    message: str
    fixable: bool = False


class _Worker(QObject):
    """后台线程执行 fn(report)；report(level, text) 逐条回传主线程。"""

    record = Signal(str, str)
    done = Signal(object)

    def __init__(self, fn, parent: QObject | None = None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._fn = fn

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            result = self._fn(self.record.emit)
        except Exception as exc:  # noqa: BLE001
            self.record.emit("error", f"{exc}")
            result = None
        self.done.emit(result)


# ---------------------------------------------------------------- 检测核心
def _find_subdir(parent: Path, names: tuple[str, ...]) -> Path | None:
    """在 parent 下按 names 顺序大小写不敏感地查找第一个存在的子目录。"""
    if not parent.is_dir():
        return None
    lowered = {n.lower(): n for n in os.listdir(parent)}
    for name in names:
        hit = lowered.get(name.lower())
        if hit is not None:
            p = parent / hit
            if p.is_dir():
                return p
    return None


class ExpMarketChecker:
    """EXP 商店配置检测器：加载 → 分析 → 生成修复计划。"""

    def __init__(self) -> None:
        self.issues: list[Issue] = []
        self.market_items: set[str] = set()        # 所有商品 ClassName（小写）
        self._market: dict[str, dict] = {}          # 相对路径 -> 原始数据（Market 文件）
        self._traders: dict[str, dict] = {}         # 相对路径 -> 原始数据（Traders 文件）
        self._market_root: Path | None = None
        self._traders_root: Path | None = None
        self.fixed: dict[str, dict] = {}            # 相对路径 -> 修复后的数据
        self.missing_attachments: dict[str, list[str]] = {}  # 文件 -> 缺失附件列表

    # -- 目录解析 -----------------------------------------------------
    def resolve_folders(self, folder: Path) -> tuple[Path | None, Path | None]:
        """根据所选目录解析出 Market / Traders 目录。"""
        name = folder.name.lower()
        if name == "market":
            market = folder
            traders = _find_subdir(folder.parent, TRADERS_NAMES)
        elif name == "traders":
            traders = folder
            market = _find_subdir(folder.parent, MARKET_NAMES)
        else:
            market = _find_subdir(folder, MARKET_NAMES)
            traders = _find_subdir(folder, TRADERS_NAMES)
        return market, traders

    # -- 加载 ---------------------------------------------------------
    def _load_folder(self, folder: Path, bucket: dict[str, dict], label: str, report) -> int:  # noqa: ANN001
        count = 0
        for fp in sorted(folder.rglob("*.json")):
            rel = str(fp.relative_to(folder))
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                self.issues.append(Issue(rel, "critical", f"JSON 解析失败：{exc}"))
                report("error", f"[{label}] {rel}：JSON 解析失败")
                continue
            if not isinstance(data, dict):
                self.issues.append(Issue(rel, "critical", "顶层不是 JSON 对象"))
                report("error", f"[{label}] {rel}：顶层不是 JSON 对象")
                continue
            bucket[rel] = data
            count += 1
        return count

    def load(self, market: Path | None, traders: Path | None, report) -> int:  # noqa: ANN001
        """加载 Market / Traders 目录下所有 JSON。返回文件总数。"""
        total = 0
        if market is not None:
            self._market_root = market
            total += self._load_folder(market, self._market, "Market", report)
        if traders is not None:
            self._traders_root = traders
            total += self._load_folder(traders, self._traders, "Traders", report)
        return total

    # -- 分析 ---------------------------------------------------------
    def analyze(self, report) -> None:  # noqa: ANN001
        """两遍分析：第一遍结构 + 空/重复/自引用，第二遍附件与交易者引用。"""
        # 第一遍：market 文件结构 + 收集 ClassName
        for rel, data in self._market.items():
            self._analyze_market(data, rel, report)

        # 第二遍：附件存在性 + trader 引用
        for rel, data in self._market.items():
            self._check_attachments(data, rel, report)
        for rel, data in self._traders.items():
            self._analyze_trader(data, rel, report)

    def _analyze_market(self, data: dict, rel: str, report) -> None:  # noqa: ANN001
        items = data.get("Items")
        if items is None:
            return
        if not isinstance(items, list):
            self.issues.append(Issue(rel, "critical", "Items 不是数组"))
            report("error", f"[Market] {rel}：Items 不是数组")
            return

        new_items: list = []
        seen_names: set[str] = set()
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                self.issues.append(Issue(rel, "error", f"Items[{idx}] 不是对象"))
                report("warn", f"[Market] {rel}：Items[{idx}] 不是对象")
                new_items.append(item)
                continue

            cn = item.get("ClassName")
            cn_s = str(cn).strip() if cn is not None else ""
            if not cn_s:
                self.issues.append(Issue(rel, "critical", f"Items[{idx}] 的 ClassName 为空"))
                report("error", f"[Market] {rel}：Items[{idx}] ClassName 为空")
                new_items.append(item)
                continue

            cn_l = cn_s.lower()
            if cn_l in seen_names:
                self.issues.append(Issue(rel, "error", f"ClassName「{cn_s}」重复"))
                report("warn", f"[Market] {rel}：ClassName「{cn_s}」重复")
                continue  # 移除重复项（修复）
            seen_names.add(cn_l)
            self.market_items.add(cn_l)

            # Variants
            variants = item.get("Variants")
            if variants is not None:
                if not isinstance(variants, list):
                    self.issues.append(Issue(rel, "error", f"「{cn_s}」的 Variants 不是数组"))
                else:
                    cleaned = self._clean_variants(variants, cn_s, rel, report)
                    if cleaned != variants:
                        item = dict(item)
                        item["Variants"] = cleaned

            # SpawnAttachments
            atts = item.get("SpawnAttachments")
            if atts is not None:
                if not isinstance(atts, list):
                    self.issues.append(Issue(rel, "error", f"「{cn_s}」的 SpawnAttachments 不是数组"))
                else:
                    cleaned = self._clean_attachments(atts, cn_s, rel, report)
                    if cleaned != atts:
                        item = dict(item)
                        item["SpawnAttachments"] = cleaned

            new_items.append(item)

        if new_items != items:
            fixed = dict(data)
            fixed["Items"] = new_items
            self.fixed[rel] = fixed

    def _clean_variants(self, variants: list, cn: str, rel: str, report) -> list:  # noqa: ANN001
        cn_l = cn.lower()
        out: list = []
        seen: set[str] = set()
        changed = False
        for v in variants:
            s = str(v).strip() if v is not None else ""
            if not s:
                self.issues.append(Issue(rel, "error", f"「{cn}」存在空的 Variant"))
                report("warn", f"[Market] {rel}：{cn} 有空 Variant")
                changed = True
                continue
            key = s.lower()
            if key == cn_l:
                self.issues.append(Issue(rel, "error", f"「{cn}」把自己列为 Variant"))
                report("warn", f"[Market] {rel}：{cn} 自引用 Variant")
                changed = True
                continue
            if key in seen:
                self.issues.append(Issue(rel, "error", f"「{cn}」重复列出 Variant「{s}」"))
                report("warn", f"[Market] {rel}：{cn} 重复 Variant「{s}」")
                changed = True
                continue
            seen.add(key)
            out.append(v)
        return out if changed else variants

    def _clean_attachments(self, atts: list, cn: str, rel: str, report) -> list:  # noqa: ANN001
        """只移除空附件。重复的 SpawnAttachments 是合法的（表示生成数量，如一辆车 4 个轮子），不去重。"""
        out: list = []
        changed = False
        for a in atts:
            s = str(a).strip() if a is not None else ""
            if not s:
                self.issues.append(Issue(rel, "error", f"「{cn}」存在空的 SpawnAttachment"))
                report("warn", f"[Market] {rel}：{cn} 有空附件")
                changed = True
                continue
            out.append(a)
        return out if changed else atts

    def _check_attachments(self, data: dict, rel: str, report) -> None:  # noqa: ANN001
        items = data.get("Items")
        if not isinstance(items, list):
            return
        missing: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            cn = item.get("ClassName")
            cn_s = str(cn).strip() if cn is not None else ""
            atts = item.get("SpawnAttachments")
            if not isinstance(atts, list):
                continue
            for a in atts:
                s = str(a).strip() if a is not None else ""
                if s and s.lower() not in self.market_items:
                    missing.append(s)
                    self.issues.append(
                        Issue(rel, "warning", f"「{cn_s}」的附件「{s}」在 Market 中不存在")
                    )
        if missing:
            self.missing_attachments[rel] = sorted(set(missing))
            report("warn", f"[Market] {rel}：有 {len(missing)} 个附件在 Market 中不存在")

    def _analyze_trader(self, data: dict, rel: str, report) -> None:  # noqa: ANN001
        items = data.get("Items")
        if items is None:
            return
        # Trader 文件的 Items 是对象 {ClassName: 库存数}，不是数组。逐 key 校验引用。
        if isinstance(items, dict):
            for cn in items:
                cn_s = str(cn).strip()
                if not cn_s:
                    continue
                if cn_s.lower() not in self.market_items:
                    self.issues.append(
                        Issue(rel, "error", f"交易者引用商品「{cn_s}」，Market 中不存在")
                    )
                    report("warn", f"[Traders] {rel}：引用不存在的商品「{cn_s}」")
            return
        # 兼容：个别 Trader 若被误写成数组，仍按数组逐项校验
        if not isinstance(items, list):
            self.issues.append(Issue(rel, "critical", f"Items 类型异常（{type(items).__name__}）"))
            report("error", f"[Traders] {rel}：Items 类型异常")
            return
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                self.issues.append(Issue(rel, "error", f"Items[{idx}] 不是对象"))
                continue
            cn = item.get("ClassName")
            cn_s = str(cn).strip() if cn is not None else ""
            if not cn_s:
                self.issues.append(Issue(rel, "critical", f"Items[{idx}] 的 ClassName 为空"))
                continue
            if cn_s.lower() not in self.market_items:
                self.issues.append(Issue(rel, "error", f"交易者引用商品「{cn_s}」，Market 中不存在"))
                report("warn", f"[Traders] {rel}：引用不存在的商品「{cn_s}」")

    # -- 修复（写回） -------------------------------------------------
    def save_fixed(self, report) -> int:  # noqa: ANN001
        """备份 + 写回修复后的文件，返回写回的文件数。"""
        saved = 0
        for rel, new_data in self.fixed.items():
            # Market 优先；否则 Traders
            root = self._market_root if rel in self._market else self._traders_root
            if root is None:
                continue
            fp = root / rel
            if not fp.is_file():
                continue
            # 写前备份：配置目录内统一进 备份/（首次存原版）；其它情况留时间戳 .bak
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                from . import snapshots as _bk
                bak = _bk.snapshot_before_write(fp, tag=ts)
                if bak is not None:
                    report("dim", f"已备份 {fp.name} → {bak.name}")
                else:
                    report("dim", f"已把 {fp.name} 写前状态记入 备份/")
            except Exception:  # noqa: BLE001
                try:
                    bak = fp.with_name(f"{fp.name}.{ts}.bak")
                    bak.write_bytes(fp.read_bytes())
                    report("dim", f"已备份 {fp.name} → {bak.name}")
                except OSError as exc:
                    report("warn", f"备份失败 {fp.name}：{exc}（跳过写回）")
                    continue
            try:
                fp.write_text(json.dumps(new_data, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
                report("ok", f"已保存 {rel}")
                saved += 1
            except OSError as exc:
                report("error", f"写回失败 {rel}：{exc}")
        return saved


# ---------------------------------------------------------------- 页面
class ExpMarketPage(QWidget):
    """EXP 商店检测页：手动选择目录 → 检测 → 一键修复。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._folder: Path | None = None
        self._checker: ExpMarketChecker | None = None
        self._worker: _Worker | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # 标题
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        t = QLabel("EXP 商店检测")
        t.setObjectName("cfgGroup")
        t.setFont(T.mono_font(9, True))
        hl.addWidget(t)
        hl.addStretch(1)
        lay.addWidget(head)

        # 说明
        hint = QLabel(
            "检查并修复 Expansion Mod 的 Market（商品）与 Traders（交易者）配置 JSON。\n"
            "检测：JSON 结构、ClassName 空/重复、Variant 空/重复/自引用、空附件、"
            "附件与交易者引用不存在的商品。\n"
            "修复：备份后自动移除空/重复/自引用的 Variant 与空附件。"
        )
        hint.setObjectName("hintText")
        hint.setFont(T.mono_font(8))
        hint.setWordWrap(True)
        lay.addWidget(hint)

        # 目录选择
        drow = QWidget()
        dl = QHBoxLayout(drow)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(8)
        dl.addWidget(QLabel("目录"))
        self.path_edit = QLineEdit()
        self.path_edit.setObjectName("cfgInput")
        self.path_edit.setPlaceholderText("选择 Market / Traders / ExpansionMod 目录")
        self.path_edit.setReadOnly(True)
        self.path_edit.setFixedHeight(28)
        dl.addWidget(self.path_edit, 1)
        self.btn_browse = Btn("浏览…", "plain")
        self.btn_browse.clicked.connect(self._browse)
        dl.addWidget(self.btn_browse)
        lay.addWidget(drow)

        # 按钮行
        brow = QWidget()
        bl = QHBoxLayout(brow)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        self.btn_check = Btn("开始检测", "primary")
        self.btn_check.setMinimumWidth(120)
        self.btn_fix = Btn("一键修复", "danger")
        self.btn_fix.setMinimumWidth(120)
        self.btn_fix.setEnabled(False)
        self.btn_check.clicked.connect(self.start_check)
        self.btn_fix.clicked.connect(self.start_fix)
        bl.addWidget(self.btn_check)
        bl.addWidget(self.btn_fix)
        bl.addStretch(1)
        lay.addWidget(brow)

        # 操作记录
        panel = Panel("操作记录", "")
        self.log = LogConsole()
        self.log.setPlaceholderText("// 选择目录后点击「开始检测」…")
        panel.body.addWidget(self.log, 1)
        lay.addWidget(panel, 1)

    # -- 目录 ---------------------------------------------------------
    def _browse(self) -> None:
        start = str(self._folder) if self._folder else ""
        chosen = pick_dir(self, "选择 EXP 商店目录", start)
        if not chosen:
            return
        self.set_folder(Path(chosen))

    def set_folder(self, folder: Path) -> None:
        self._folder = folder
        self.path_edit.setText(str(folder))

    # -- 检测 ---------------------------------------------------------
    def start_check(self) -> None:
        if self._worker is not None:
            return
        folder = self._folder
        if folder is None or not folder.is_dir():
            self.log.log("请先选择目录", "error")
            return
        self._set_busy(True)
        self.btn_fix.setEnabled(False)
        self.log.rule(f"{BRAND} DayZ 服务器 · EXP 商店检测")
        self.log.log(f"检测目录：{folder}", "sys")

        def job(report) -> int:
            checker = ExpMarketChecker()
            market, traders = checker.resolve_folders(folder)
            if market is None and traders is None:
                report("error", "未找到 Market / Traders 目录")
                return 0
            if market is not None:
                report("dim", f"Market 目录：{market}")
            if traders is not None:
                report("dim", f"Traders 目录：{traders}")
            total = checker.load(market, traders, report)
            report("dim", f"共加载 {total} 个 JSON 文件")
            checker.analyze(report)
            self._checker = checker
            return total

        self._worker = _Worker(job, self)
        self._worker.record.connect(lambda lvl, txt: self.log.log(txt, lvl))
        self._worker.done.connect(self._on_check_done)
        self._worker.start()

    def _on_check_done(self, total) -> None:  # noqa: ANN001
        self._worker = None
        self._set_busy(False)
        checker = self._checker
        if checker is None:
            self.log.log("检测结束（无结果）", "dim")
            return
        issues = checker.issues
        crit = sum(1 for i in issues if i.level == "critical")
        err = sum(1 for i in issues if i.level == "error")
        warn = sum(1 for i in issues if i.level == "warning")
        fixable = sum(1 for i in issues if i.fixable)

        self.log.rule("检测完成")
        self.log.log(f"扫描 {total} 个文件，发现 {len(issues)} 处问题", "sys")
        for i in issues:
            lvl = "error" if i.level == "critical" else ("warn" if i.level == "warning" else "error")
            self.log.log(f"[{i.level.upper()}] {i.file}：{i.message}", lvl)
        if crit:
            self.log.log(f"严重问题 {crit} 处（JSON 结构/ClassName 为空，需手动处理）", "error")
        if err:
            self.log.log(f"错误 {err} 处", "warn")
        if warn:
            self.log.log(f"警告 {warn} 处", "warn")
        if checker.fixed:
            self.log.log(f"可自动修复 {len(checker.fixed)} 个文件（空/重复/自引用 Variant、空附件）", "ok")
            self.btn_fix.setEnabled(True)
        elif issues:
            self.log.log("没有可自动修复的项，请按报告手动处理", "dim")
        else:
            self.log.log("未发现问题", "ok")

    # -- 修复 ---------------------------------------------------------
    def start_fix(self) -> None:
        checker = self._checker
        if checker is None or not checker.fixed:
            return
        if self._worker is not None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("一键修复")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"将修复 {len(checker.fixed)} 个文件（写入前自动留时间戳备份）。")
        box.setInformativeText("仅移除空 / 重复 / 自引用的 Variant 与空附件，不修改其它内容。是否继续？")
        b_yes = box.addButton("开始修复", QMessageBox.ButtonRole.DestructiveRole)
        b_no = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_no)
        box.exec()
        if box.clickedButton() is not b_yes:
            return

        self._set_busy(True)
        self.log.rule("一键修复")

        def job(report) -> int:
            return checker.save_fixed(report)

        self._worker = _Worker(job, self)
        self._worker.record.connect(lambda lvl, txt: self.log.log(txt, lvl))
        self._worker.done.connect(self._on_fix_done)
        self._worker.start()

    def _on_fix_done(self, saved) -> None:  # noqa: ANN001
        self._worker = None
        self._set_busy(False)
        self.log.log(f"修复完成：写回 {saved} 个文件", "ok")
        self.btn_fix.setEnabled(False)
        self._checker = None

    def _set_busy(self, on: bool) -> None:
        self.btn_check.setEnabled(not on)
        self.btn_browse.setEnabled(not on)
        if not on and self._checker is not None and self._checker.fixed:
            self.btn_fix.setEnabled(True)
        elif on:
            self.btn_fix.setEnabled(False)
