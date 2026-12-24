"""经济核心扫描 →「导入所选」：把选中的配置复制进当前地图并登记 cfgeconomycore.xml。

设计要点
--------
* **只读扫描之后才允许写**：本模块只处理用户已勾选的 ``ScanFile``，不重新扫模组。
* **不动模组源**：源文件只读，写入目标是当前地图任务目录里的 ``MOD_types`` /
  ``MOD_spawnabletypes`` / ``MOD_randompresets`` / ``MOD_events``。
* **TXT 片段已包根**：``ScanFile.text`` 是扫描阶段规范化好的完整 XML（片段自动补
  ``<types>`` 等根标签），这里统一按 UTF-8（无 BOM）写入。
* **重名不覆盖**：目标目录已有同名但内容不同的文件时自动补 ``_1``、``_2``；
  内容完全相同则跳过（视为上次已导入）。
* **写前备份**：``cfgeconomycore.xml`` 改写前留 ``.bak_<时间戳>``，不硬删不覆盖备份。
* 不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import hashlib
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import ce_doc, ce_ops
from .ce_scan import ScanFile

CE_CONFIG = "cfgeconomycore.xml"
IMPORT_KINDS: tuple[str, ...] = ("types", "spawnabletypes", "randompresets", "events")


@dataclass
class ImportItem:
    file: ScanFile
    kind: str
    folder: str
    name: str
    dest: Path
    payload: bytes
    skip: str = ""            # 非空 = 本轮不写（已存在相同内容等）

    @property
    def label(self) -> str:
        return f"{self.folder}/{self.name}"


@dataclass
class ImportPlan:
    mission: Path | None = None
    ce_path: Path | None = None
    ce_text: str = ""
    ce_enc: str = "utf-8"
    ce_existed: bool = False
    items: list[ImportItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def todo(self) -> list[ImportItem]:
        return [it for it in self.items if not it.skip]

    @property
    def skipped(self) -> list[ImportItem]:
        return [it for it in self.items if it.skip]

    @property
    def ce_changed(self) -> bool:
        return bool(self.todo)


@dataclass
class ImportResult:
    ok: bool = False
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    ce_written: bool = False
    ce_backup: str = ""
    dirs_made: list[str] = field(default_factory=list)
    summary: str = ""
    plan: ImportPlan | None = None


def _payload(f: ScanFile) -> bytes:
    """规范化后的 XML 文本 → UTF-8（无 BOM）字节。"""
    text = (f.text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.endswith("\n"):
        text += "\n"
    return text.encode("utf-8")


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def _free_name(mission: Path, folder: str, want: str, taken: set[tuple[str, str]]) -> str:
    """在目标目录里找一个没被磁盘 / 本批占用 / 已登记占用的名字。"""
    base = Path(want)
    stem, suffix = base.stem, base.suffix or ".xml"
    cand = want
    n = 0
    while True:
        key = (folder.lower(), cand.lower())
        dest = mission / folder / cand
        if key not in taken and not dest.exists():
            taken.add(key)
            return cand
        n += 1
        cand = f"{stem}_{n}{suffix}"


def plan_import(mission: Path | None, files: list[ScanFile]) -> ImportPlan:
    """规划一次导入（只算不写）：目标目录、最终文件名、新的 cfgeconomycore.xml 文本。"""
    plan = ImportPlan(mission=mission)
    if mission is None or not mission.is_dir():
        plan.errors.append("找不到当前地图的任务目录，无法导入")
        return plan
    ce_path = mission / CE_CONFIG
    plan.ce_path = ce_path
    old_text = ""
    if ce_path.is_file():
        plan.ce_existed = True
        try:
            raw = ce_path.read_bytes()
        except OSError as exc:
            plan.errors.append(f"读取 {CE_CONFIG} 失败：{exc}")
            return plan
        old_text, enc = ce_doc.decode_bytes(raw)
        plan.ce_enc = enc or "utf-8"
    # 不管 cfgeconomycore.xml 是否存在 / 是否缺块，都先补齐四个空 <ce> 块（同「新建 CE」）
    text, note, created_blocks = ce_ops.insert_empty_ce(old_text if old_text else "")
    if created_blocks:
        plan.notes.append(note)

    doc = ce_doc.CeDoc(text)
    taken: set[tuple[str, str]] = {
        (folder.lower(), f.name.lower()) for folder, f in doc.all_files()
    }
    for f in files:
        if not f.ok or f.status == "red":
            continue
        kind = f.kind
        if kind not in IMPORT_KINDS:
            plan.errors.append(f"{f.title}：类型「{kind or '未知'}」不支持自动登记，已跳过")
            continue
        folder = ce_doc.target_folder(mission, kind)
        payload = _payload(f)
        want = f.target_name or f"{f.mod.lstrip('@')}__{Path(f.rel).stem}.xml"
        dest = mission / folder / want
        item = ImportItem(file=f, kind=kind, folder=folder, name=want, dest=dest, payload=payload)
        plan.items.append(item)
        # 目标已存在：内容相同 → 跳过；不同 → 自动补序号，绝不覆盖
        if dest.is_file():
            try:
                if _md5(dest.read_bytes()) == _md5(payload):
                    item.skip = "目标已存在相同内容（此前已导入）"
                    continue
            except OSError:
                pass
        name = _free_name(mission, folder, want, taken)
        item.name = name
        item.dest = mission / folder / name
        taken.add((folder.lower(), name.lower()))
        doc.add_file(folder, name, kind)

    plan.ce_text = doc.render() if plan.todo else text
    return plan


def apply_plan(plan: ImportPlan, stamp: str = "") -> ImportResult:
    """执行导入规划：写文件 → 备份并改写 cfgeconomycore.xml。"""
    res = ImportResult(plan=plan)
    if plan.mission is None or not plan.mission.is_dir():
        res.errors = list(plan.errors) or ["找不到当前地图的任务目录，无法导入"]
        res.summary = "；".join(res.errors)
        return res
    res.skipped = [f"{it.label}：{it.skip}" for it in plan.skipped]
    res.errors.extend(plan.errors)
    todo = plan.todo
    if not todo:
        res.ok = not res.errors
        if not res.errors:
            res.summary = "没有需要写入的文件（所选内容此前都已导入）" if plan.items else "没有选中任何可导入的文件"
            if res.skipped:
                res.summary += "\n" + "\n".join(f"· 跳过 {s}" for s in res.skipped[:8])
        else:
            res.summary = "；".join(res.errors)
        return res

    # 0) 写前登记原版：在改动任何文件（含新建 MOD_* 文件）之前，把配置目录当时的状态存为「原版」。
    #    否则同一批里先写的新文件会被算进「原版」，导致「原版」不再是真正的改动前状态。
    if plan.ce_path is not None:
        try:
            from . import snapshots as _bk0
            _bk0.capture_original_for_path(plan.ce_path)
        except Exception:  # noqa: BLE001
            pass

    # 1) 先建好四个规范文件夹（MOD_types / MOD_spawnabletypes / MOD_randompresets / MOD_events），
    #    再写配置文件（新文件，不会覆盖已有文件）
    res.dirs_made = ce_ops.ensure_ce_dirs(plan.mission)
    for it in todo:
        try:
            it.dest.parent.mkdir(parents=True, exist_ok=True)
            it.dest.write_bytes(it.payload)
            res.written.append(it.label)
        except OSError as exc:
            res.errors.append(f"写入 {it.label} 失败：{exc}")

    # 2) 再改写 cfgeconomycore.xml（写前留 .bak_<时间戳>）
    if plan.ce_path is not None and res.written:
        try:
            if plan.ce_path.is_file():
                tag = stamp or time.strftime("%Y%m%d-%H%M%S")
                bak = None
                try:
                    from . import snapshots as _bk
                    bak = _bk.snapshot_before_write(plan.ce_path, tag=tag)
                except Exception:  # noqa: BLE001
                    bak = plan.ce_path.with_name(f"{plan.ce_path.name}.bak_{tag}")
                    n = 1
                    while bak.exists():
                        n += 1
                        bak = plan.ce_path.with_name(f"{plan.ce_path.name}.bak_{tag}_{n}")
                    shutil.copy2(plan.ce_path, bak)
                res.ce_backup = bak.name if bak is not None else "备份/原版"
            enc = plan.ce_enc or "utf-8"
            if enc == "utf-8-sig":
                enc = "utf-8"
            try:
                payload = plan.ce_text.encode(enc)
            except (UnicodeEncodeError, LookupError):
                payload = plan.ce_text.encode("utf-8")
            plan.ce_path.write_bytes(payload)
            res.ce_written = True
        except OSError as exc:
            res.errors.append(f"写入 {CE_CONFIG} 失败：{exc}")

    res.ok = not res.errors and bool(res.written) and res.ce_written
    lines: list[str] = []
    if res.written:
        lines.append(
            f"已导入 {len(res.written)} 个文件并登记到 {CE_CONFIG}"
            + (f"（原 {CE_CONFIG} 已备份为 {res.ce_backup}）" if res.ce_backup else "")
        )
        lines.extend(f"· {name}" for name in res.written[:12])
        if len(res.written) > 12:
            lines.append(f"… 另有 {len(res.written) - 12} 个")
        if res.dirs_made:
            lines.append(f"新建文件夹：{' / '.join(res.dirs_made)}")
    if res.skipped:
        lines.append(f"跳过 {len(res.skipped)} 个：")
        lines.extend(f"· {s}" for s in res.skipped[:8])
    if res.errors:
        lines.append("错误：")
        lines.extend(f"· {e}" for e in res.errors)
    res.summary = "\n".join(lines)
    return res


def import_selected(mission: Path | None, files: list[ScanFile], stamp: str = "") -> ImportResult:
    """一步完成：规划 + 执行。返回 ImportResult（含 summary 供界面展示）。"""
    return apply_plan(plan_import(mission, files), stamp=stamp)
