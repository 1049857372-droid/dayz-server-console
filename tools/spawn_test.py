"""spawndoc 自检：解析真实 spawnabletypes、定点改写、新增/删除、未知标签保留。

用法：python tools/spawn_test.py [真实文件目录]
不给目录时只用内置样例，全部用例都可离线跑。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.spawndoc import SpawnDocument, SpawnGroup, SpawnItem, sniff_unit  # noqa: E402

OK = 0
FAIL = 0
NOTES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"  <- {detail}" if detail else ""))


def note(msg: str) -> None:
    NOTES.append(msg)
    print(f"  ..   {msg}")


SAMPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
<spawnabletypes>
\t<type name="AK74">
\t\t<attachments chance="0.25">
\t\t\t<item name="AK74_WoodBttstck" chance="1.00" />
\t\t</attachments>
\t\t<attachments chance="0.30">
\t\t\t<item name="KashtanOptic" chance="0.50" />
\t\t\t<item name="PSO11Optic" chance="0.30" />
\t\t</attachments>
\t\t<cargo chance="0.2">
\t\t\t<item name="Mag_AK74_30Rnd" chance="0.75" />
\t\t</cargo>
\t\t<damage min="0.0" max="0.32" />
\t</type>
\t<type name="FirstAidKit">
\t\t<tag name="shelves" />
\t\t<cargo chance="1">
\t\t\t<item name="BandageDressing" />
\t\t</cargo>
\t</type>
\t<type name="Barrel_Blue">
\t\t<hoarder />
\t</type>
\t<type name="PlateCarrierVest">
\t</type>
</spawnabletypes>
"""


def test_sample() -> None:
    print("[1] 样例文件解析")
    doc = SpawnDocument(SAMPLE)
    check("root 识别", doc.root == "spawnabletypes", doc.root)
    check("条目数 4", doc.count == 4, str(doc.count))
    ak = doc.get(0)
    assert ak is not None
    check("AK74 两组配件", len(ak.groups_of("attachments")) == 2,
          str(len(ak.groups_of("attachments"))))
    check("AK74 配件项共 3", ak.attachment_count() == 3, str(ak.attachment_count()))
    check("AK74 货品 1 项", ak.cargo_count() == 1)
    check("AK74 耐久", ak.damage == ("0.0", "0.32"), str(ak.damage))
    k = doc.get(1)
    assert k is not None
    check("FirstAidKit 标签", k.tags == ["shelves"], str(k.tags))
    check("无 chance 的 item 保留空", k.groups[0].items[0].chance == "",
          k.groups[0].items[0].chance)
    b = doc.get(2)
    assert b is not None
    check("Barrel 是 hoarder", b.hoarder)
    v = doc.get(3)
    assert v is not None
    check("空条目无子节点", not v.groups and v.damage is None)


def test_edit() -> None:
    print("[2] 定点改写")
    doc = SpawnDocument(SAMPLE)
    ak = doc.get(0)
    assert ak is not None

    # 改第一组配件的概率
    groups = [SpawnGroup(kind=g.kind, chance=g.chance, preset=g.preset,
                         items=[SpawnItem(i.name, i.chance) for i in g.items])
              for g in ak.groups]
    groups[0].chance = "0.75"
    check("改组概率返回 True", doc.apply_entry(0, {"groups": groups}))
    ak2 = doc.get(0)
    assert ak2 is not None
    check("组概率已改", ak2.groups[0].chance == "0.75", ak2.groups[0].chance)
    check("其余组不受影响", ak2.groups[1].chance == "0.30", ak2.groups[1].chance)
    check("行数未膨胀", doc.text().count("\n") == SAMPLE.count("\n"),
          f"{doc.text().count(chr(10))} vs {SAMPLE.count(chr(10))}")

    # 给第一组加一个 item
    groups = [SpawnGroup(kind=g.kind, chance=g.chance, preset=g.preset,
                         items=[SpawnItem(i.name, i.chance) for i in g.items])
              for g in ak2.groups]
    groups[0].items.append(SpawnItem("AK74_BlackBttstck", "1.00"))
    doc.apply_entry(0, {"groups": groups})
    ak3 = doc.get(0)
    assert ak3 is not None
    check("配件加了一项", ak3.attachment_count() == 4, str(ak3.attachment_count()))
    check("新项概率写入", ak3.groups[0].items[-1].chance == "1.00")

    # 改耐久
    doc.apply_entry(0, {"damage": ("0.1", "0.9")})
    check("耐久已改", doc.get(0).damage == ("0.1", "0.9"), str(doc.get(0).damage))

    # 删耐久
    doc.apply_entry(0, {"damage": None})
    check("耐久已删", doc.get(0).damage is None)
    check("删耐久不留空行", "\n\n\t</type>" not in doc.text())

    # 给空条目加 hoarder
    doc.apply_entry(3, {"hoarder": True})
    v = doc.get(3)
    assert v is not None
    check("空条目加 hoarder", v.hoarder)
    check("缩进跟随文件", "\n\t\t<hoarder />" in doc.text())


def test_preset_and_unknown() -> None:
    print("[3] preset 引用与未知标签")
    text = """<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
<spawnabletypes>
\t<type name="MysteryBox">
\t\t<cargo preset="foodArmy" />
\t\t<futuretag mode="x" />
\t</type>
</spawnabletypes>
"""
    doc = SpawnDocument(text)
    e = doc.get(0)
    assert e is not None
    check("preset 识别", e.groups[0].preset_ref and e.groups[0].preset == "foodArmy",
          str(e.groups))
    check("preset 不计入货品项", e.cargo_count() == 0)
    doc.apply_entry(0, {"damage": ("0", "1")})
    check("未知标签 futuretag 仍在", "<futuretag mode=\"x\" />" in doc.text())
    out = doc.text()
    check("preset 行未被改写", '<cargo preset="foodArmy" />' in out)


def test_add_remove() -> None:
    print("[4] 新增与删除条目")
    doc = SpawnDocument(SAMPLE)
    ok, msg = doc.add_entry("M4A1")
    check("新增成功", ok, msg)
    check("条目数 5", doc.count == 5, str(doc.count))
    check("新条目可解析", doc.index_of("M4A1") is not None)
    m4 = doc.get(doc.index_of("M4A1"))  # type: ignore[arg-type]
    assert m4 is not None
    check("新条目为空", not m4.groups)

    ok, msg = doc.add_entry("M4A1")
    check("重名被拒", not ok, msg)

    ok, msg = doc.add_entry("M4A1_WithKit", {
        "groups": [SpawnGroup(kind="cargo", chance="1",
                              items=[SpawnItem("Mag_STANAG_30Rnd", "0.8")])],
        "damage": ("0.2", "1.0"),
        "hoarder": True,
        "tags": ["shelves"],
    })
    check("带内容新增", ok, msg)
    idx = doc.index_of("M4A1_WithKit")
    e = doc.get(idx)  # type: ignore[arg-type]
    assert e is not None
    check("新条目货品 1 项", e.cargo_count() == 1)
    check("新条目耐久", e.damage == ("0.2", "1.0"), str(e.damage))
    check("新条目 hoarder", e.hoarder)
    check("新条目标签", e.tags == ["shelves"], str(e.tags))

    ok, msg = doc.remove_entry(doc.index_of("AK74"))  # type: ignore[arg-type]
    check("删除成功", ok, msg)
    check("AK74 已消失", doc.index_of("AK74") is None)
    check("删除不留空行", "\n\n\n" not in doc.text())
    check("其他条目还在", doc.count == 5, str(doc.count))


def test_real(folder: Path) -> None:
    print(f"[5] 真实文件：{folder}")
    files = sorted(folder.glob("*.xml"))
    targets = [f for f in files if "spawnabletypes" in f.name.lower()]
    if not targets:
        note("目录里没有 spawnabletypes 文件，跳过")
        return
    for f in targets:
        raw = f.read_text(encoding="utf-8-sig")
        doc = SpawnDocument(raw, sniff_unit(raw))
        expect = len(re.findall(r'<type\b[^>]*name\s*=', raw))
        check(f"{f.name} 条目数 {doc.count} == {expect}", doc.count == expect,
              f"{doc.count} vs {expect}")
        # 只读往返：解析后不改，文本必须一字不差
        check(f"{f.name} 往返无损", doc.text() == raw)
        if doc.count:
            e = doc.entries[0]
            note(f"{f.name} 首条 {e.name}：{e.shape() or '（空）'}")


def test_real_edit(src: Path) -> None:
    """在副本上跑一遍完整编辑，确认真实文件也能改得住（原件不动）。"""
    import shutil
    import tempfile
    import xml.etree.ElementTree as ET

    print(f"[6] 真实文件编辑（副本）：{src.name}")
    if not src.is_file():
        note("目标不存在，跳过")
        return
    raw = src.read_text(encoding="utf-8-sig")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / src.name
        work.write_text(raw, encoding="utf-8-sig")

        doc = SpawnDocument(work.read_text(encoding="utf-8-sig"), sniff_unit(raw))
        before = doc.count
        before_lines = doc.text().count("\n")
        target = next((e for e in doc.entries if e.groups), None)
        if target is None:
            note("没有带子节点的条目，跳过")
            return
        idx = target.index

        groups = [SpawnGroup(kind=g.kind, chance=g.chance, preset=g.preset,
                             items=[SpawnItem(i.name, i.chance) for i in g.items])
                  for g in target.groups]
        groups[0].chance = "0.99"
        changed = doc.apply_entry(idx, {"groups": groups})
        check(f"{src.name} 改组成功", changed)
        check(f"{src.name} 组概率生效", doc.get(idx).groups[0].chance == "0.99")  # type: ignore[union-attr]

        ok, _msg = doc.add_entry("ZZ_TestSpawn")
        check(f"{src.name} 新增条目", ok and doc.count == before + 1, str(doc.count))

        ok, _msg = doc.remove_entry(doc.index_of("ZZ_TestSpawn"))  # type: ignore[arg-type]
        check(f"{src.name} 删回原样", ok and doc.count == before, str(doc.count))
        check(f"{src.name} 行数回到原值",
              doc.text().count("\n") == before_lines + 0,
              f"{doc.text().count(chr(10))} vs {before_lines}")

        work.write_text(doc.text(), encoding="utf-8-sig")
        try:
            ET.parse(str(work))
            check(f"{src.name} 改后仍是合法 XML", True)
        except ET.ParseError as exc:
            check(f"{src.name} 改后仍是合法 XML", False, str(exc))

        # 除了改动的两处，其余行必须逐行一致
        old_lines = raw.split("\n")
        new_lines = work.read_text(encoding="utf-8-sig").split("\n")
        diff = [i for i, (a, b) in enumerate(zip(old_lines, new_lines)) if a != b]
        check(f"{src.name} 只改了必要行", len(diff) <= 2, f"{len(diff)} 行不同")


def main() -> int:
    arg = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    test_sample()
    test_edit()
    test_preset_and_unknown()
    test_add_remove()
    if arg is not None and arg.is_dir():
        test_real(arg)
    else:
        default = Path("C:/Users/Administrator/Desktop/dayz_start_server-master/"
                       "mpmissions/dayzOffline.chernarusplus")
        if default.is_dir():
            test_real(default)
            test_real(default / "MOD_ce")
            test_real_edit(default / "cfgspawnabletypes.xml")
            test_real_edit(default / "MOD_ce" / "FOG_spawnabletypes.xml")
        else:
            note("没有找到真实目录，跳过真实文件用例")
    print(f"\n结果：{OK} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
