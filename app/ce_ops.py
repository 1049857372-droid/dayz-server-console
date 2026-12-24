"""地图配置 · 安装经济核心文件（重建版）的**纯逻辑层**。

这一层不碰 Qt、不弹窗、不直接写 ``cfgeconomycore.xml``：所有动作先算成
``Plan(text, ops, report)`` —— ``text`` 是新的核心文件全文（由调用方放进编辑器，
点「保存」才落盘），``ops`` 是待执行的磁盘操作（同样在保存时执行）。
只有「新建 CE」与「一键清除」由调用方立即提交，详见 config_page.py。

设计要点（2026-11-09 用户指定）
--------------------------------
* 新建 CE 写入**四个空的** ``<ce folder="...">`` 块：未引入文件时块内不放
  ``<file>`` 占位行；等扫描 / 安装文件后才按类型登记 ``<file name type />``。
* 四个规范目录：MOD_types / MOD_spawnabletypes / MOD_randompresets / MOD_events，
  其余类型进 MOD_other（只归档、不登记）。
* 扫描地图 = **移动**（把散落在其它子目录的经济文件搬进统一目录，搬空的目录删掉）；
  扫描模组 / 安装文件 = **复制**（A_Mods 与用户选中的源目录一律不动）。
* ``db/``、``env/``、任务根目录的源文件、``_ce_removed/`` 备份都不参与整理。
* 名称冲突：加来源前缀（扫描模组用模组文件夹名，扫描地图 / 安装文件用源文件夹名），
  仍冲突再补 ``_1``；同一模组扫出多个文件时整组都带模组名前缀。
* 一键清除不硬删：文件移到 ``_ce_removed/ce-<时间戳>/``，随时可捞回。
"""
from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .ce_doc import (
    CE_BASE,
    CE_TRASH_DIR,
    CE_TYPES,
    KIND_FOLDERS,
    OTHER_FOLDER,
    CeDoc,
    Check,
    check_file,
    existing_folder,
    is_vanilla_ce_folder,
    kind_label,
    target_folder,
)

# 新建 CE 会建的四个规范目录（顺序即写入顺序）
CE_FOLDERS: tuple[str, ...] = tuple(KIND_FOLDERS.values())

FOLDER_TO_KIND: dict[str, str] = {v: k for k, v in KIND_FOLDERS.items()}

# ★ 用户 2026-11-09 22:19 明确：没引入文件时块内是空的
CE_EMPTY_TEMPLATE = (
    '\t<ce folder="MOD_types">\n\t</ce>\n'
    '\t<ce folder="MOD_spawnabletypes">\n\t</ce>\n'
    '\t<ce folder="MOD_randompresets">\n\t</ce>\n'
    '\t<ce folder="MOD_events">\n\t</ce>'
)

# 扫描地图 / 一键清除时一律不碰的目录（原版 + 备份 + 我们自己的统一目录）
PROTECTED_DIRS: frozenset[str] = frozenset({
    "db", "env", "storage_1", "mpmissions", CE_TRASH_DIR.lower(),
    *[n.lower() for n in CE_FOLDERS], OTHER_FOLDER.lower(),
    "expansion_ce",          # EXP 安装页独立管理的 CE 目录，不参与归类
})

MAX_XML_BYTES = 8 * 1024 * 1024       # 太大的 xml 不读全文（A_Mods 里可能有巨型文件）
MAX_MOD_FILES = 60                    # 单个模组最多收集多少个 xml


# ---------------------------------------------------------------- 新建 CE
def insert_empty_ce(text: str) -> tuple[str, str, list[str]]:
    """补上四个**空** CE 块，返回 (新文本, 说明, 本次补的文件夹名列表)。

    幂等：已有同名块（忽略大小写）不重复插。文件里没有 ``<economycore>`` 时，
    用原版骨架 ``CE_BASE`` 兜底，保证结果是结构完整的 XML。
    """
    base = text if "<economycore" in (text or "") else ""
    doc = CeDoc(base)
    have = {f.lower() for f in doc.folders()}
    created: list[str] = []
    for folder in CE_FOLDERS:
        if folder.lower() in have:
            continue
        doc.add_block(folder)
        created.append(folder)
    if not created:
        return text, "四个 CE 块已经存在，没有重复新建", []
    new = doc.render()
    if not base:
        # CeDoc 在空文本上 render 只会拼出块，需要套回原版骨架
        head, _, _tail = CE_BASE.rstrip("\n").rpartition("</economycore>")
        new = head + new.strip("\n") + "\n</economycore>\n"
        note = "已按原版生成基础骨架，并建好四个空 CE 块"
    else:
        note = "已在 </economycore> 前插入四个空 CE 块"
    return new, note, created


def ensure_ce_dirs(mission: Path | None) -> list[str]:
    """在任务目录里建好四个规范目录，返回本次真正新建的目录名。"""
    if mission is None or not mission.is_dir():
        return []
    made: list[str] = []
    for folder in CE_FOLDERS:
        real = existing_folder(mission, folder)
        p = mission / real
        if not p.is_dir():
            p.mkdir(parents=True, exist_ok=True)
            made.append(real)
    return made


def ce_ready(mission: Path | None, text: str) -> bool:
    """是否已经「新建过 CE」：四个块都在 + 四个目录都在。

    这是所有功能按钮的置灰依据。只看磁盘与当前文本，不存额外状态，
    程序重启后也能正确识别。
    """
    if mission is None or not mission.is_dir():
        return False
    have = {f.lower() for f in CeDoc(text or "").folders()}
    if not all(f.lower() in have for f in CE_FOLDERS):
        return False
    return all((mission / existing_folder(mission, f)).is_dir() for f in CE_FOLDERS)


# ---------------------------------------------------------------- 磁盘操作
@dataclass
class FileOp:
    """一条待执行的磁盘操作；规划阶段只生成，保存阶段才真正动文件。"""

    mode: str                          # move | write | rmdir
    src: Path | None = None
    dest: Path | None = None
    payload: bytes | None = None

    def describe(self) -> str:
        if self.mode == "rmdir":
            return f"删空目录 {self.dest}"
        return f"{self.mode} {self.src} → {self.dest}"


def apply_ops(ops: list[FileOp]) -> tuple[int, list[str]]:
    """按顺序执行磁盘操作，返回 (成功条数, 出错信息)。

    ``rmdir`` 只删真正空了的目录，非空直接跳过（不算错误）——原目录里若还留着
    非 xml 资源，不能因为「搬空」就把人家删掉。
    """
    done = 0
    problems: list[str] = []
    for op in ops:
        try:
            if op.mode == "rmdir":
                d = Path(op.dest or "")
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
                    done += 1
                continue
            dest = Path(op.dest or "")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                try:
                    from . import snapshots as _bk
                    _bk.snapshot_before_write(dest)
                except Exception:  # noqa: BLE001
                    bak = dest.with_name(dest.name + ".bak")
                    if not bak.exists():
                        shutil.copy2(dest, bak)
            if op.mode == "move":
                if not op.src or not Path(op.src).is_file():
                    continue
                shutil.move(str(op.src), str(dest))
            elif op.mode == "write":
                dest.write_bytes(op.payload or b"")
            else:
                continue
            done += 1
        except OSError as exc:
            problems.append(f"{op.mode} {getattr(op.src, 'name', '') or op.dest}：{exc}")
    return done, problems


@dataclass
class Plan:
    """一次功能操作的完整规划。"""

    text: str                           # 新的 cfgeconomycore.xml 全文
    ops: list[FileOp] = field(default_factory=list)
    report: str = ""
    count: int = 0                      # 归类 / 清除的文件数
    skipped: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return self.count == 0


# ---------------------------------------------------------------- 归类内核
def _safe_prefix(name: str) -> str:
    """把模组 / 源文件夹名收敛成能当文件名前缀的字符串。"""
    s = (name or "").lstrip("@").strip()
    s = re.sub(r"[^0-9A-Za-z_.-]+", "_", s)
    return s.strip("._") or "mod"


def _free_name(mission: Path, folder: str, name: str, taken: set[str]) -> str:
    """在目标目录里找一个没被磁盘 / 本批占用的名字。"""
    base = Path(name)
    stem, suffix = base.stem, base.suffix
    candidate = name
    n = 0
    while (mission / folder / candidate).exists() or (folder.lower(), candidate.lower()) in taken:
        n += 1
        candidate = f"{stem}_{n}{suffix}"
    taken.add((folder.lower(), candidate.lower()))
    return candidate


def _encode_check(c: Check) -> bytes:
    """把校验（含自动修复）后的文本按原编码、原换行符编成字节。"""
    data = c.text.replace("\n", c.newline)
    enc = "utf-8" if c.encoding == "utf-8-sig" else c.encoding
    try:
        return data.encode(enc)
    except (UnicodeEncodeError, LookupError):
        return data.encode("utf-8")


def _classify(
    mission: Path,
    text: str,
    sources: list[tuple[Path, str]],
    *,
    mode: str,
) -> Plan:
    """把一批源 xml 按内容归类、登记，生成 Plan（不动磁盘）。

    ``sources`` = [(源路径, 来源前缀)]；``mode="move"`` 用于扫描地图，
    ``mode="write"`` 用于安装文件（只复制，绝不改源）。
    扫描模组的「多文件整组带前缀」规则在 ``plan_scan_mods`` 里单独实现。
    """
    doc = CeDoc(text)
    taken: set[tuple[str, str]] = set()
    ops: list[FileOp] = []
    skipped: list[str] = []
    lines: list[str] = []
    parent_dirs: set[Path] = set()

    for src, prefix in sources:
        try:
            if not src.is_file() or src.stat().st_size > MAX_XML_BYTES:
                skipped.append(f"{src.name}：不是文件或超过 8 MB")
                continue
        except OSError:
            skipped.append(f"{src.name}：无法读取")
            continue
        # 记录源目录到最外层子目录的整条链，搬空后从深到浅删掉
        cur = src.parent
        while cur != mission and mission in cur.parents:
            if cur.name.lower() in PROTECTED_DIRS:
                break
            parent_dirs.add(cur)
            cur = cur.parent
        c = check_file(src)
        if c.errors or not c.kind:
            skipped.append(f"{src.name}：{'；'.join(c.errors) or '无法识别类型'}")
            continue
        register = c.kind in KIND_FOLDERS
        folder = (target_folder(mission, c.kind) if register
                  else existing_folder(mission, OTHER_FOLDER))
        want = src.name
        name = _free_name(mission, folder, want, taken)
        if name != want:
            # 目标撞名：改用「来源前缀_原名」，仍撞再补序号
            alt = f"{prefix}_{src.name}"
            if alt != want:
                taken.discard((folder.lower(), name.lower()))
                name = _free_name(mission, folder, alt, taken)
        dest = mission / folder / name
        ops.append(FileOp(mode=mode, src=src, dest=dest, payload=_encode_check(c)))
        if register:
            doc.add_file(folder, name, c.kind)
            lines.append(f"  ✓ {src.name} → {folder}/{name}（{kind_label(c.kind)}，已登记）")
        else:
            lines.append(f"  ✓ {src.name} → {folder}/{name}（{kind_label(c.kind)}，不登记）")

    count = sum(1 for line in lines if line.startswith("  ✓"))
    if mode == "move":
        # 搬空的源目录删掉（从深到浅）；统一目录本身、任务根目录都不删
        for d in sorted(parent_dirs, key=lambda p: len(p.parts), reverse=True):
            ops.append(FileOp(mode="rmdir", dest=d))

    head = f"共 {count} 个文件待归档，跳过 {len(skipped)} 个。"
    if skipped:
        lines.append("")
        lines.append("跳过：")
        lines.extend(f"  ✗ {s}" for s in skipped[:12])
        if len(skipped) > 12:
            lines.append(f"  … 另有 {len(skipped) - 12} 个")
    report = head + ("\n" + "\n".join(lines) if lines else "")
    return Plan(text=doc.render(), ops=ops, report=report,
                count=count, skipped=skipped)


# ---------------------------------------------------------------- 扫描地图
def plan_scan_map(mission: Path | None, text: str) -> Plan:
    """扫描地图目录：其它子目录里的经济文件按类型**移动**进统一目录，搬空的目录删掉。

    不扫 ``db/``、``env/``、``_ce_removed/``、四个统一目录，也不碰任务根目录的
    原版源文件（``types.xml`` / ``cfgeconomycore.xml`` / ``cfgeventspawns.xml`` …）。
    """
    if mission is None or not mission.is_dir():
        return Plan(text=text, report="地图配置目录不存在，无法扫描。")
    sources: list[tuple[Path, str]] = []
    try:
        children = sorted((p for p in mission.iterdir() if p.is_dir()),
                          key=lambda p: p.name.lower())
    except OSError:
        children = []
    for child in children:
        if child.name.lower() in PROTECTED_DIRS:
            continue
        try:
            files = sorted((p for p in child.rglob("*.xml") if p.is_file()),
                           key=lambda p: (len(p.relative_to(child).parts), str(p).lower()))
        except OSError:
            continue
        for p in files:
            sources.append((p, _safe_prefix(child.name)))
    plan = _classify(mission, text, sources, mode="move")
    plan.report = "【扫描地图】" + plan.report + "\n\n改动需点「保存」才生效。"
    return plan


# ---------------------------------------------------------------- 扫描模组
def plan_scan_mods(mission: Path | None, mods_root: Path | None, text: str) -> Plan:
    """扫描 A_Mods：遍历所有子文件夹，把里面的经济文件**复制**进统一目录。

    只认校验通过、能识别出类型的 xml；源模组目录一律不动。
    同一模组有多个文件时整组带模组名前缀，避免不同模组的同名 types.xml 打架。
    """
    if mission is None or not mission.is_dir():
        return Plan(text=text, report="地图配置目录不存在，无法扫描模组。")
    if mods_root is None or not mods_root.is_dir():
        return Plan(text=text, report="没有读取到 A_Mods 目录，无法扫描模组。")
    groups: list[tuple[str, list[Path]]] = []
    try:
        children = sorted((p for p in mods_root.iterdir() if p.is_dir()),
                          key=lambda p: p.name.lower())
    except OSError:
        children = []
    for mod_dir in children:
        prefix = _safe_prefix(mod_dir.name)
        found: list[Path] = []
        try:
            for p in sorted(mod_dir.rglob("*.xml"), key=lambda p: str(p).lower()):
                if len(found) >= MAX_MOD_FILES:
                    break
                if p.is_file() and p.stat().st_size <= MAX_XML_BYTES:
                    found.append(p)
        except OSError:
            continue
        if found:
            groups.append((prefix, found))
    # _classify 的 force_prefix 是整批开关，这里按「组内多文件」逐组判断更精确：
    # 单文件组保留原名，多文件组整组带模组名前缀。
    doc = CeDoc(text)
    taken: set[tuple[str, str]] = set()
    ops: list[FileOp] = []
    skipped: list[str] = []
    lines: list[str] = []
    for prefix, files in groups:
        force = len(files) > 1
        for src in files:
            c = check_file(src)
            if c.errors or not c.kind:
                skipped.append(f"{prefix}/{src.name}：{'；'.join(c.errors) or '无法识别类型'}")
                continue
            register = c.kind in KIND_FOLDERS
            folder = (target_folder(mission, c.kind) if register
                      else existing_folder(mission, OTHER_FOLDER))
            want = f"{prefix}_{src.name}" if force else src.name
            name = _free_name(mission, folder, want, taken)
            if name != want and not want.startswith(prefix + "_"):
                taken.discard((folder.lower(), name.lower()))
                name = _free_name(mission, folder, f"{prefix}_{src.name}", taken)
            dest = mission / folder / name
            ops.append(FileOp(mode="write", src=src, dest=dest, payload=_encode_check(c)))
            if register:
                doc.add_file(folder, name, c.kind)
                lines.append(f"  ✓ {prefix}/{src.name} → {folder}/{name}（已登记）")
            else:
                lines.append(f"  ✓ {prefix}/{src.name} → {folder}/{name}（不登记）")
    parts = [f"【扫描模组】共 {len(lines)} 个文件待归档，跳过 {len(skipped)} 个。"]
    if groups:
        parts.append(f"扫描到 {len(groups)} 个模组子文件夹："
                     + "、".join(p for p, _ in groups[:8])
                     + ("…" if len(groups) > 8 else ""))
    if lines:
        parts.append("\n".join(lines[:20]))
        if len(lines) > 20:
            parts.append(f"  … 另有 {len(lines) - 20} 个")
    if skipped:
        parts.append("跳过：" + "；".join(skipped[:6]))
    parts.append("名称冲突用模组名做前缀；改动需点「保存」才生效。")
    return Plan(text=doc.render(), ops=ops, report="\n".join(parts),
                count=len(lines), skipped=skipped)


# ---------------------------------------------------------------- 安装文件
def plan_install(mission: Path | None, paths: list[Path | str], text: str) -> Plan:
    """安装文件：单个文件按内容识别类型，文件夹则递归扫描内容，一律**复制**。"""
    if mission is None or not mission.is_dir():
        return Plan(text=text, report="地图配置目录不存在，无法安装文件。")
    sources: list[tuple[Path, str]] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            try:
                files = sorted((x for x in p.rglob("*.xml") if x.is_file()),
                               key=lambda x: (len(x.relative_to(p).parts), str(x).lower()))
            except OSError:
                files = []
            for x in files:
                sources.append((x, _safe_prefix(p.name)))
        elif p.is_file():
            sources.append((p, _safe_prefix(p.parent.name)))
    if not sources:
        return Plan(text=text, report="【安装文件】没有选中任何 .xml 文件。")
    plan = _classify(mission, text, sources, mode="write")
    plan.report = "【安装文件】" + plan.report + "\n\n改动需点「保存」才生效。"
    return plan


# ---------------------------------------------------------------- 一键清除
def plan_clear(mission: Path | None, text: str) -> Plan:
    """一键清除：把统一目录里的经济文件移到备份目录、删空目录、清空全部 CE 登记。

    ★ 属于删除操作，调用方必须先弹二次确认；这里只生成规划，不碰磁盘。
    """
    if mission is None or not mission.is_dir():
        return Plan(text=text, report="地图配置目录不存在，无法清除。")
    doc = CeDoc(text)
    trash = mission / CE_TRASH_DIR / time.strftime("ce-%Y%m%d-%H%M%S")
    ops: list[FileOp] = []
    dirs: list[Path] = []
    names: list[str] = []
    for folder in (*CE_FOLDERS, OTHER_FOLDER):
        real = existing_folder(mission, folder)
        base = mission / real
        if not base.is_dir():
            continue
        for p in sorted(base.glob("*.xml*")):
            if p.is_file() and (p.name.lower().endswith(".xml")
                               or p.name.lower().endswith(".xml.bak")):
                ops.append(FileOp(mode="move", src=p, dest=trash / real / p.name))
                names.append(f"{real}/{p.name}")
        dirs.append(base)
    removed_n, _gone = doc.remove_module_blocks()
    kept = [f for f in doc.folders() if is_vanilla_ce_folder(f)]
    ops.extend(FileOp(mode="rmdir", dest=d) for d in dirs)
    kept_note = f"（原版登记保留：{'、'.join(kept)}）" if kept else ""
    report = (
        f"【一键清除】将清掉 {len(names)} 个文件、{len(dirs)} 个空目录，"
        f"并移除 cfgeconomycore.xml 里 {removed_n} 个模组 <ce> 登记{kept_note}。\n"
        f"文件不硬删，会移到可还原的备份目录：\n{trash}\n"
        + ("\n".join(f"  · {n}" for n in names[:12]) if names else "  （目录里没有经济文件）")
        + (f"\n  … 另有 {len(names) - 12} 个" if len(names) > 12 else "")
    )
    return Plan(text=doc.render(), ops=ops, report=report, count=len(names))


# ---------------------------------------------------------------- 文件校验
@dataclass
class CeEntry:
    """文件校验栏位里的一行（CE 引入的经济文件）。"""

    path: Path
    folder: str
    name: str
    kind: str = ""
    status: str = ""          # "" 未校验 | ok | fixable | bad | fixed | manual
    detail: str = ""
    check: Check | None = None


def collect_ce_files(mission: Path | None, text: str) -> list[CeEntry]:
    """CE 引入的文件清单 = 已登记的 ``<file>`` + 统一目录里的 .xml（含未登记的）。"""
    if mission is None or not mission.is_dir():
        return []
    doc = CeDoc(text or "")
    out: list[CeEntry] = []
    seen: set[tuple[str, str]] = set()
    for folder, f in doc.all_files():
        key = (folder.lower(), f.name.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(CeEntry(path=mission / folder / f.name, folder=folder,
                           name=f.name, kind=f.type))
    for folder in (*CE_FOLDERS, OTHER_FOLDER):
        real = existing_folder(mission, folder)
        base = mission / real
        if not base.is_dir():
            continue
        for p in sorted(base.glob("*.xml")):
            if not p.is_file():
                continue
            key = (real.lower(), p.name.lower())
            if key in seen:
                continue
            seen.add(key)
            kind = next((k for f, k in FOLDER_TO_KIND.items()
                         if f.lower() == real.lower()), "")
            out.append(CeEntry(path=p, folder=real, name=p.name, kind=kind))
    return sorted(out, key=lambda e: (e.folder.lower(), e.name.lower()))


def run_check(entries: list[CeEntry]) -> tuple[int, int, int]:
    """逐个校验格式，返回 (合格, 可自动修复, 不合格/缺失)。"""
    ok = fixable = bad = 0
    for e in entries:
        e.check = None
        if not e.path.is_file():
            e.status = "bad"
            e.detail = "文件缺失：CE 里登记了，磁盘上找不到"
            bad += 1
            continue
        c = check_file(e.path, expect_kind=e.kind)
        e.check = c
        if c.errors:
            e.status = "bad"
            e.detail = "；".join(c.errors)
            bad += 1
        elif c.fixes:
            e.status = "fixable"
            e.detail = f"可自动修复 {len(c.fixes)} 处：" + "、".join(c.fixes[:3])
            fixable += 1
        else:
            e.status = "ok"
            e.detail = c.summary()
            ok += 1
    return ok, fixable, bad


def run_fix(entries: list[CeEntry]) -> tuple[int, int, list[str]]:
    """修复文件：能自动补的写回（留 .bak）；不能修的标记「手动修复」。

    返回 (修复成功数, 修复失败数, 明细)。双击失败行可跳到文件位置手动修。
    """
    if any(e.status == "" for e in entries):
        run_check(entries)
    good = bad = 0
    lines: list[str] = []
    for e in entries:
        if e.status == "fixable" and e.check is not None and not e.check.errors:
            try:
                try:
                    from . import snapshots as _bk
                    _bk.snapshot_before_write(e.path)
                except Exception:  # noqa: BLE001
                    bak = e.path.with_name(e.path.name + ".bak")
                    if not bak.exists():
                        shutil.copy2(e.path, bak)
                e.path.write_bytes(_encode_check(e.check))
                e.status = "fixed"
                e.detail = "✓ 修复成功（写前已备份）"
                good += 1
                lines.append(f"  ✓ {e.folder}/{e.name}：修复成功")
            except OSError as exc:
                e.status = "manual"
                e.detail = f"✗ 修复失败 · 手动修复（{exc}）"
                bad += 1
                lines.append(f"  ✗ {e.folder}/{e.name}：写入失败，需手动修复")
        elif e.status in ("bad", "manual"):
            e.status = "manual"
            e.detail = "✗ 修复失败 · 手动修复（双击定位文件）"
            bad += 1
            lines.append(f"  ✗ {e.folder}/{e.name}：格式错误，需手动修复")
    return good, bad, lines


def status_label(e: CeEntry) -> tuple[str, str]:
    """(状态文字, 语义色名) —— 颜色由界面层映射到主题色。"""
    return {
        "ok": ("✓ 校验通过", "ok"),
        "fixable": ("⚠ 可自动修复", "warn"),
        "bad": ("✗ 格式不合格", "bad"),
        "fixed": ("✓ 修复成功", "ok"),
        "manual": ("✗ 手动修复", "bad"),
    }.get(e.status, ("○ 未校验", "dim"))
