"""模组配置提取（mod_extract）测试。

覆盖四件事：
  1. 按内容分级：xml 看根标签、txt 看「类名行占比 + 排除交易/替换映射/分组表」；
  2. 命名规则：跨模组同名、以及 types.xml 这类通用名，都要加模组短名前缀；
  3. 短名推导：@BVBModularBuilding → BVB、@ForwardOperatorGear → FOG、@CF → CF；
  4. 端到端：用真实 A_Mods 目录扫描 + 提取到临时目录，再让 ``check_file`` 复核。

真实目录不存在时跳过端到端部分（只跑构造样本）。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ce_doc import check_file  # noqa: E402
from app.mod_extract import (  # noqa: E402
    LEVEL_CLASSLIST,
    LEVEL_INSTALL,
    LEVEL_OTHER,
    extract,
    scan,
    short_name,
)

# 演示样本模组（@ForwardOperatorGear 这批）在几处服务器目录之间搬过。
# 只认真正含这批样本的目录，别拿别的模组目录硬套断言。
DEMO_CANDIDATES = (
    Path("E:/game/DAYZfwq/dayz1.30/A_Mods"),
    Path("E:/game/DAYZfwq/dayzstart开服脚本/dayz_start_server-master/A_Mods"),
    Path("E:/game/DAYZfwq/DayZServerStart/A_A配置文件/dayzstart开服脚本/dayz_server/A_Mods"),
)
DEMO_MARKERS = ("@ForwardOperatorGear", "@BVBModularBuilding", "@DBN_FordRaptor_Scorpio")


def _pick_demo() -> Path | None:
    for cand in DEMO_CANDIDATES:
        try:
            if not cand.is_dir():
                continue
            names = {p.name for p in cand.iterdir()}
        except OSError:
            continue
        if any(m in names for m in DEMO_MARKERS):
            return cand
    return None


DEMO_MODS = _pick_demo()

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    results.append((name, ok, note))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  {note}" if note else ""))


TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<types>
    <type name="Demo_Item_A">
        <nominal>5</nominal>
        <min>2</min>
    </type>
</types>
"""

SPAWN_XML = """<?xml version="1.0" encoding="utf-8"?>
<spawnabletypes>
    <type name="Demo_Item_A">
        <attachments chance="0.5"><item name="Demo_Att" /></attachments>
    </type>
</spawnabletypes>
"""

CLASS_TXT = "\n".join(["Some_Class_A", "Some_Class_B", "Some_Class_C", "Some_Class_D"])

TRADE_TXT = """// trader file
<Trader> Trader_Demo
    Category Weapons
    Demo_Rifle 5000
</Trader>
"""

REPLACE_TXT = """<--UNUSED CLASSNAMES-->
Demo_Old_Name  > replace with "Demo_New_Name"
Demo_Old_Two   > replace with "Demo_New_Two"
"""


def build_sample(base: Path) -> Path:
    """两个模组都放 types.xml（跨模组同名），第三个模组只有通用名 + 清单。"""
    mods = base / "A_Mods"
    a = mods / "@AlphaMod"
    (a / "Extras").mkdir(parents=True)
    (a / "Extras" / "types.xml").write_text(TYPES_XML, encoding="utf-8")
    (a / "Extras" / "Classnames.txt").write_text(CLASS_TXT, encoding="utf-8")

    b = mods / "@BetaPack"
    (b / "XML").mkdir(parents=True)
    (b / "XML" / "types.xml").write_text(TYPES_XML, encoding="utf-8")
    (b / "XML" / "trade.txt").write_text(TRADE_TXT, encoding="utf-8")

    c = mods / "@GammaWeaponPack"
    c.mkdir(parents=True)
    (c / "spawnabletypes.xml").write_text(SPAWN_XML, encoding="utf-8")
    (c / "OLD.txt").write_text(REPLACE_TXT, encoding="utf-8")
    (c / "readme.txt").write_text("Install steps...\n", encoding="utf-8")
    # 噪音：pbo / cpp 不该被当成文本读
    (c / "data.pbo").write_bytes(b"\x00" * 16)
    (c / "config.cpp").write_text("class CfgPatches {};", encoding="utf-8")
    return mods


def main() -> int:
    print("== 1. 短名推导 ==")
    check("@BVBModularBuilding → BVB", short_name("@BVBModularBuilding") == "BVB",
          short_name("@BVBModularBuilding"))
    check("@DBN_FordRaptor_Scorpio → DBN", short_name("@DBN_FordRaptor_Scorpio") == "DBN",
          short_name("@DBN_FordRaptor_Scorpio"))
    check("@ForwardOperatorGear → FOG", short_name("@ForwardOperatorGear") == "FOG",
          short_name("@ForwardOperatorGear"))
    check("@CF → CF", short_name("@CF") == "CF", short_name("@CF"))

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        mods = build_sample(base)

        print("\n== 2. 构造样本：分级与命名 ==")
        res = scan(mods)
        check("扫到 3 个模组", res.mods == 3, str(res.mods))
        installs = res.by_level(LEVEL_INSTALL)
        check("3 个 xml 判为可安装", len(installs) == 3, str([f.rel for f in installs]))
        kinds = sorted(f.kind for f in installs)
        check("类型识别为 2 types + 1 spawnabletypes", kinds == ["spawnabletypes", "types", "types"],
              str(kinds))

        by_name = {f.target: f for f in installs}
        check("跨模组同名 types.xml 加各自前缀",
              "AM_types.xml" in by_name and "BP_types.xml" in by_name, str(sorted(by_name)))
        check("spawnabletypes.xml 是通用名，也加前缀",
              "GWP_spawnabletypes.xml" in by_name, str(sorted(by_name)))

        lists = res.by_level(LEVEL_CLASSLIST)
        check("Classnames.txt 判为类名清单", len(lists) == 1 and lists[0].items == 4,
              str([(f.rel, f.items) for f in lists]))

        others = {Path(f.rel).name: f.reason for f in res.by_level(LEVEL_OTHER)}
        check("交易配置判为仅列出", "trade.txt" in others and "交易" in others["trade.txt"],
              others.get("trade.txt", ""))
        check("废弃名替换表判为仅列出", "OLD.txt" in others and "替换表" in others["OLD.txt"],
              others.get("OLD.txt", ""))
        check("说明文档判为仅列出", "readme.txt" in others, others.get("readme.txt", ""))
        check("pbo / cpp 未被当作文本", res.scanned == 7, f"scanned={res.scanned}")

        print("\n== 3. 构造样本：提取 ==")
        out = base / "out"
        pick = [f for f in installs if f.target.startswith("AM_")]
        r = extract(pick, out)
        ok = len(r.copied) == 1 and (out / "@AlphaMod" / "AM_types.xml").is_file()
        check("按「输出目录/模组/文件名」落盘", ok, str(r.copied))
        if ok:
            c = check_file(out / "@AlphaMod" / "AM_types.xml")
            check("提取出来的文件仍能通过经济文件校验", c.ok and c.kind == "types", c.summary())
        r2 = extract(pick, out)
        check("重复提取同一批不报错（内容相同则跳过）",
              len(r2.skipped) == 1 and not r2.copied, str(r2.skipped))

    print("\n== 4. 真实 A_Mods 目录（演示样本）==")
    if DEMO_MODS is None or not DEMO_MODS.is_dir():
        print("  [SKIP] 没找到含 @ForwardOperatorGear 这批样本的 A_Mods 目录")
        print(f"         试过：{[str(p) for p in DEMO_CANDIDATES]}")
    else:
        print(f"  样本目录：{DEMO_MODS}")
        res = scan(DEMO_MODS)
        installs = res.by_level(LEVEL_INSTALL)
        check("演示目录：5 个可安装 xml", len(installs) == 5, str(len(installs)))
        targets = sorted(f.target for f in installs)
        check("演示目录：通用名 types.xml 已改名为 BVB_types.xml",
              "BVB_types.xml" in targets, str(targets))
        lists = res.by_level(LEVEL_CLASSLIST)
        check("演示目录：4 个类名清单", len(lists) == 4,
              str([(Path(f.rel).name, f.items) for f in lists]))
        reasons = {Path(f.rel).name: f.reason for f in res.by_level(LEVEL_OTHER)}
        check("演示目录：ALL_CLASSNAMES 判为替换表",
              "ALL_CLASSNAMES.txt" in reasons and "替换表" in reasons["ALL_CLASSNAMES.txt"],
              reasons.get("ALL_CLASSNAMES.txt", ""))
        check("演示目录：dbn_vehiclesparts 判为分组表",
              "dbn_vehiclesparts_1.23.txt" in reasons
              and "分组表" in reasons["dbn_vehiclesparts_1.23.txt"],
              reasons.get("dbn_vehiclesparts_1.23.txt", ""))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            r = extract(installs, out)
            check("演示目录：5 个文件全部复制成功", len(r.copied) == 5 and not r.errors,
                  f"copied={len(r.copied)} errors={r.errors}")
            bad = [p for _s, p in r.copied if not check_file(p).ok]
            check("演示目录：复制结果全部通过校验", not bad, str(bad))

    total = len(results)
    passed = sum(1 for _n, ok, _x in results if ok)
    print(f"\n{'=' * 52}\n通过 {passed}/{total}")
    failed = [n for n, ok, _x in results if not ok]
    if failed:
        print("失败项：")
        for n in failed:
            print("  ·", n)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
