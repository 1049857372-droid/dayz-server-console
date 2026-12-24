"""「安装经济核心文件」重建版的纯逻辑自检（ce_ops.py，不需要 Qt）。

覆盖：
  1. 新建 CE 的四个**空**块（无 <file> 占位）、幂等、原版骨架兜底、建目录 / ce_ready；
  2. 扫描地图：其它子目录按类型移动、搬空删目录、db/ 与任务根源文件不动；
  3. 扫描模组：A_Mods 复制归类、模组名前缀、源目录不动；
  4. 安装文件：单文件 / 文件夹都按内容扫描归类；
  5. 一键清除：文件移进可还原备份、登记清空、ce_ready 复位；
  6. 文件校验 / 修复：合格、可修复、不合格三档 + 成功失败统计 + 手动修复标记；
  7. FileOp 排队 → apply_ops 才真正动磁盘（保存才生效）。
"""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import ce_ops as O  # noqa: E402
from app.ce_doc import CE_BASE, CeDoc  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    results.append((name, ok, note))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  {note}" if note else ""))


def xml(root: str, body: str = '<type name="X"/>', decl: bool = True) -> str:
    head = '<?xml version="1.0" encoding="utf-8"?>\n' if decl else ""
    return f"{head}<{root}>\n\t{body}\n</{root}>\n"


def make_mission(base: Path) -> Path:
    m = base / "mission"
    (m / "db").mkdir(parents=True)
    (m / "db" / "types.xml").write_text(xml("types", '<type name="VANILLA"/>'),
                                         encoding="utf-8")
    (m / "cfgeventspawns.xml").write_text(xml("eventposdef"), encoding="utf-8")
    (m / "cfgeconomycore.xml").write_text(
        CE_BASE.replace("</economycore>", "</economycore>"), encoding="utf-8")
    return m


def empty_ce(m: Path) -> str:
    text, _note, _made = O.insert_empty_ce(
        (m / "cfgeconomycore.xml").read_text(encoding="utf-8"))
    O.ensure_ce_dirs(m)
    return text


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="dayz_ceops_"))
    try:
        return _run(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _run(base: Path) -> int:
    print("\n[1] 新建 CE：四个空块 + 目录")
    m = make_mission(base)
    text = (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
    new, note, made = O.insert_empty_ce(text)
    blocks = re.findall(r'<ce folder="([^"]+)">', new)
    check("插入四个 CE 块", blocks == list(O.CE_FOLDERS), str(blocks))
    check("★ 未引入文件时块内是空的（没有 <file>）",
          "<file " not in new, note)
    check("★ 空块写法是一个开标签 + 一个闭标签",
          '<ce folder="MOD_spawnabletypes">\n\t</ce>' in new)
    check("原版 classes/defaults 保留",
          "DefaultWeapon" in new and 'name="dyn_radius"' in new)
    check("CE 块在根闭合标签之前",
          new.rstrip().endswith("</economycore>"))
    again, note2, made2 = O.insert_empty_ce(new)
    check("重复新建幂等", again == new and made2 == [], note2)
    skeleton, _n, _m = O.insert_empty_ce("")
    check("空文本按原版骨架兜底",
          "<economycore>" in skeleton and skeleton.count("<ce folder=") == 4)
    check("未建目录时 ce_ready=False", not O.ce_ready(m, new))
    dirs_made = O.ensure_ce_dirs(m)
    check("★ 新建 CE 建好四个目录", len(dirs_made) == 4
          and all((m / f).is_dir() for f in O.CE_FOLDERS), str(dirs_made))
    check("建目录后 ce_ready=True", O.ce_ready(m, new))
    check("再建一次不重复", O.ensure_ce_dirs(m) == [])

    print("\n[2] 扫描地图：归类移动 + 删空目录")
    legacy = m / "OldCEMod"
    (legacy / "deep").mkdir(parents=True)
    (legacy / "old_types.xml").write_text(xml("types"), encoding="utf-8")
    (legacy / "deep" / "old_spawn.xml").write_text(xml("spawnabletypes"), encoding="utf-8")
    (legacy / "old_events.xml").write_text(xml("events"), encoding="utf-8")
    (m / "db" / "more_types.xml").write_text(xml("types"), encoding="utf-8")
    plan = O.plan_scan_map(m, new)
    moves = [o for o in plan.ops if o.mode == "move"]
    check("扫描到旧目录里的三个经济文件", len(moves) == 3,
          str([o.src.name for o in moves]))
    check("按类型落到三个规范目录",
          {o.dest.parent.name for o in moves}
          == {"MOD_types", "MOD_spawnabletypes", "MOD_events"},
          str([str(o.dest.parent.name) for o in moves]))
    check("★ 不碰 db/ 里的文件",
          all("db" not in o.src.parts for o in moves))
    check("★ 不碰任务根目录的源文件",
          all(o.src.parent != m for o in moves))
    check("规划阶段不动磁盘", legacy.is_dir() and (legacy / "old_types.xml").is_file())
    check("生成了删空目录的操作",
          any(o.mode == "rmdir" for o in plan.ops))
    check("登记里出现三个文件",
          all(f'<file name="{n}"' in plan.text
              for n in ("old_types.xml", "old_spawn.xml", "old_events.xml")))
    check("登记类型与内容一致",
          'name="old_spawn.xml" type="spawnabletypes"' in plan.text
          and 'name="old_events.xml" type="events"' in plan.text)
    done, problems = O.apply_ops(plan.ops)
    check("apply_ops 后才真正移动", done >= 3 and not problems, str(problems))
    check("文件进规范目录",
          (m / "MOD_types" / "old_types.xml").is_file()
          and (m / "MOD_spawnabletypes" / "old_spawn.xml").is_file()
          and (m / "MOD_events" / "old_events.xml").is_file())
    check("★ 搬空的旧目录（含子目录）被删掉", not legacy.exists())
    check("db/ 原版文件仍在", (m / "db" / "types.xml").is_file()
          and (m / "db" / "more_types.xml").is_file())
    check("任务根源文件仍在", (m / "cfgeventspawns.xml").is_file())

    print("\n[3] 扫描模组：复制 + 模组名前缀 + 源目录不动")
    mods = base / "A_Mods"
    (mods / "@WeaponsPack" / "Config" ).mkdir(parents=True)
    (mods / "@WeaponsPack" / "Config" / "types.xml").write_text(
        xml("types"), encoding="utf-8")
    (mods / "@WeaponsPack" / "Config" / "spawn.xml").write_text(
        xml("spawnabletypes"), encoding="utf-8")
    (mods / "@GearPack").mkdir()
    (mods / "@GearPack" / "types.xml").write_text(xml("types"), encoding="utf-8")
    (mods / "@GearPack" / "readme.txt").write_text("x", encoding="utf-8")
    cur = (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
    p3 = O.plan_scan_mods(m, mods, cur)
    writes = [o for o in p3.ops if o.mode == "write"]
    check("扫描到三个模组的经济文件", len(writes) == 3,
          str([o.dest.name for o in writes]))
    check("★ 多文件模组整组带模组名前缀",
          any("WeaponsPack_types.xml" in o.dest.name for o in writes)
          and any("WeaponsPack_spawn.xml" in o.dest.name for o in writes),
          str([o.dest.name for o in writes]))
    check("★ 名称冲突改名不覆盖已有文件",
          all(not o.dest.exists() for o in writes))
    check("源模组目录不动（复制而非移动）",
          all(o.mode == "write" for o in p3.ops)
          and (mods / "@WeaponsPack" / "Config" / "types.xml").is_file())
    check("登记里出现模组文件",
          'name="WeaponsPack_types.xml" type="types"' in p3.text
          and 'name="WeaponsPack_spawn.xml" type="spawnabletypes"' in p3.text
          and 'name="types.xml" type="types"' in p3.text,
          str([l for l in p3.text.splitlines() if "<file " in l]))
    O.apply_ops(p3.ops)
    check("复制后源文件仍完好",
          (mods / "@GearPack" / "types.xml").is_file()
          and (mods / "@WeaponsPack" / "Config" / "spawn.xml").is_file())

    print("\n[4] 安装文件：单文件 / 文件夹")
    inbox = base / "inbox"
    (inbox / "sub").mkdir(parents=True)
    (inbox / "one.xml").write_text(xml("randompresets"), encoding="utf-8")
    (inbox / "sub" / "two.xml").write_text(xml("types"), encoding="utf-8")
    (inbox / "bad.xml").write_text("<notatag><x></notatag>", encoding="utf-8")
    cur = (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
    p4 = O.plan_install(m, [inbox / "one.xml"], cur)
    check("单个文件按内容识别为 randompresets",
          any("MOD_randompresets" in str(o.dest) for o in p4.ops),
          str([str(o.dest) for o in p4.ops]))
    check("单文件有登记", 'type="randompresets"' in p4.text)
    p5 = O.plan_install(m, [inbox], cur)
    check("文件夹递归扫描内容", len([o for o in p5.ops if o.mode == "write"]) == 2,
          str([o.dest.name for o in p5.ops]))
    check("坏文件被跳过并写进报告",
          any("bad.xml" in s for s in p5.skipped), str(p5.skipped))
    check("安装不移动源文件", (inbox / "one.xml").is_file())

    print("\n[5] 一键清除：可还原备份 + 登记清空")
    # 把前面规划的文本先写盘，模拟已保存状态
    (m / "cfgeconomycore.xml").write_text(p5.text, encoding="utf-8")
    O.apply_ops(p5.ops)
    before = len(list((m / "MOD_types").glob("*.xml")))
    p6 = O.plan_clear(m, p5.text)
    check("清除规划列出待清理文件", p6.count >= before, str(p6.count))
    check("备份路径是 _ce_removed/ce-*",
          all("_ce_removed" in str(o.dest) for o in p6.ops if o.mode == "move"))
    check("★ 清除后登记全空",
          CeDoc(p6.text).file_total() == 0 and not CeDoc(p6.text).folders())
    done6, prob6 = O.apply_ops(p6.ops)
    check("清除执行无错误", not prob6, str(prob6))
    check("★ 文件不是硬删，落在备份目录",
          any(p.is_file() for p in (m / "_ce_removed").rglob("*.xml")))
    check("统一目录被清空/删掉",
          all(not (m / f).is_dir() or not any((m / f).iterdir())
              for f in O.CE_FOLDERS))
    check("★ 清除后 ce_ready 复位（按钮该置灰）", not O.ce_ready(m, p6.text))

    print("\n[6] 文件校验 / 修复")
    m2 = make_mission(base / "check")
    text2 = empty_ce(m2)
    (m2 / "MOD_types" / "good.xml").write_text(xml("types"), encoding="utf-8")
    (m2 / "MOD_types" / "fixme.xml").write_text(
        '<types>\n\t<type name="A"/>\n', encoding="utf-8")   # 缺 XML 声明 + 缺闭合，可自动修
    (m2 / "MOD_types" / "broken.xml").write_text(
        '<types>\n\t<type name="B">\n</types>\n', encoding="utf-8")  # 标签交叉，不可修
    entries = O.collect_ce_files(m2, text2)
    check("清单收录统一目录里的三个文件", len(entries) == 3,
          str([e.name for e in entries]))
    ok, fixable, bad = O.run_check(entries)
    check("★ 校验分档正确", (ok, fixable, bad) == (1, 1, 1),
          f"{ok}/{fixable}/{bad}")
    by = {e.name: e for e in entries}
    check("合格项状态 ok", by["good.xml"].status == "ok")
    check("可修复项状态 fixable", by["fixme.xml"].status == "fixable")
    check("不合格项写明原因", by["broken.xml"].status == "bad"
          and by["broken.xml"].detail)
    good, fail, lines = O.run_fix(entries)
    check("★ 修复统计：成功 1 / 失败 1", (good, fail) == (1, 1),
          f"{good}/{fail}")
    check("修复成功写回并留 .bak",
          (m2 / "MOD_types" / "fixme.xml.bak").is_file()
          and "</types>" in (m2 / "MOD_types" / "fixme.xml").read_text(encoding="utf-8"))
    check("★ 失败项标记为手动修复",
          by["broken.xml"].status == "manual"
          and "手动修复" in O.status_label(by["broken.xml"])[0],
          O.status_label(by["broken.xml"])[0])
    check("报告含成功与失败明细", len(lines) == 2, str(lines))
    missing = O.CeEntry(path=m2 / "MOD_types" / "gone.xml", folder="MOD_types",
                        name="gone.xml", kind="types")
    check("登记了但文件缺失也判为不合格",
          (O.run_check([missing])[2] == 1))

    print("\n[7] 保存才生效：FileOp 排队")
    m3 = make_mission(base / "pending")
    text3 = empty_ce(m3)
    src = base / "pending" / "outside"
    src.mkdir()
    (src / "p.xml").write_text(xml("types"), encoding="utf-8")
    p7 = O.plan_install(m3, [src / "p.xml"], text3)
    check("规划阶段目标文件不存在",
          not any(o.dest.exists() for o in p7.ops))
    check("规划里带待执行操作", len(p7.ops) == 1)
    O.apply_ops(p7.ops)
    check("执行后目标文件出现", (m3 / "MOD_types" / "p.xml").is_file())

    passed = sum(1 for _n, ok, _note in results if ok)
    print(f"\n合计：{passed}/{len(results)} 通过")
    for name, ok, note in results:
        if not ok:
            print(f"  FAILED: {name}  {note}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
