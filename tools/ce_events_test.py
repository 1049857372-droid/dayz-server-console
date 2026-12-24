"""MOD_events 功能测试：events 文件独立归档、自动登记、刷新点校验。

覆盖三件事：
  1. `events` 类型是「一等公民」：进 MOD_events、自动登记 ``type="events"``；
  2. 刷新点校验能抓出「fixed 事件没有 cfgeventspawns 分组」这个静默失败；
  3. 用真实的 Expansion 模板文件跑一遍端到端，确认解析与登记都对。
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ce_doc import (  # noqa: E402
    EVENTS_FOLDER,
    KIND_FOLDERS,
    CeDoc,
    event_report,
    parse_events,
    plan_files,
    spawn_point_counts,
)

# 真实数据路径按「环境变量 → 项目内候选 → 历史路径」探测，避免整根迁移后测试假红。
# 找不到时相关断言降级为 SKIP，而不是把环境缺失误报成功能回归。
PROJ = Path(__file__).resolve().parents[3]


def _first_dir(candidates: list[str], must_have: str | None = None) -> Path:
    for raw in candidates:
        if not raw:
            continue
        p = Path(raw)
        if p.is_dir() and (must_have is None or (p / must_have).is_file()):
            return p
    return Path(candidates[-1])


EXP_TEMPLATE = _first_dir([
    os.environ.get("DAYZ_EXPANSION_TEMPLATE", ""),
    str(PROJ / "A_A配置文件/地图文件/DayZ-Expansion-Missions-master/"
        "DayZ-Expansion-Missions-master/Template/Chernarus"),
    "E:/game/DAYZfwq/dayzstart/配置文件/DayZ-Expansion-Missions-master/"
    "DayZ-Expansion-Missions-master/Template/Chernarus",
], "expansion_ce/expansion_events.xml")

SERVER_MISSION = _first_dir([
    os.environ.get("DAYZ_SERVER_MISSION", ""),
    str(PROJ / "dayz_Server_ceshi/mpmissions/dayzOffline.chernarusplus"),
    str(PROJ / "A_A配置文件/dayzstart开服脚本/dayz_server/mpmissions/dayzOffline.chernarusplus"),
    "E:/game/DAYZfwq/dayz1.30/mpmissions/dayzOffline.chernarusplus",
], "cfgeventspawns.xml")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    results.append((name, ok, note))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  {note}" if note else ""))


def make_mission(base: Path) -> Path:
    m = base / "mission"
    (m / "db").mkdir(parents=True)
    (m / "db" / "types.xml").write_text('<types><type name="V"/></types>', encoding="utf-8")
    return m


def main() -> int:
    print("== 1. 类型表 ==")
    check("events → MOD_events", KIND_FOLDERS.get("events") == "MOD_events", str(KIND_FOLDERS))
    check("EVENTS_FOLDER 与之一致", EVENTS_FOLDER == "MOD_events")
    check("其余三类没被改动",
          (KIND_FOLDERS.get("types"), KIND_FOLDERS.get("spawnabletypes"),
           KIND_FOLDERS.get("randompresets"))
          == ("MOD_types", "MOD_spawnabletypes", "MOD_randompresets"))

    print("== 2. parse_events 解析真实 events 文件 ==")
    src = EXP_TEMPLATE / "expansion_ce" / "expansion_events.xml"
    if src.is_file():
        text = src.read_text(encoding="utf-8-sig", errors="replace")
        entries = parse_events(text)
        names = [e.name for e in entries]
        check("解析到 13 个事件", len(entries) == 13, f"{len(entries)} 个")
        check("事件名不漏", "VehicleUAZ" in names and "VehicleTruck01" in names, str(names[:5]))
        check("position 解析正确",
              all(e.position for e in entries) and entries[0].position == "fixed",
              str([(e.name, e.position) for e in entries[:3]]))
        check("active 解析为 True", all(e.active for e in entries))
    else:
        print(f"     [SKIP] 未找到真实 Expansion 模板：{src}")
        print("            可设环境变量 DAYZ_EXPANSION_TEMPLATE 指向 Template/Chernarus 目录")

    print("== 3. 导入规划：events 进 MOD_events 且登记 ==")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        mission = make_mission(base)
        sample = base / "my_events.xml"
        sample.write_text(
            '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
            "<events>\n"
            '  <event name="VehicleCustom">\n'
            "    <nominal>3</nominal><min>1</min><max>5</max>\n"
            "    <flags deletable=\"0\" init_random=\"0\" remove_damaged=\"1\"/>\n"
            "    <position>fixed</position><limit>mixed</limit><active>1</active>\n"
            '    <children><child lootmax="0" lootmin="0" max="3" min="1" type="SomeCar"/></children>\n'
            "  </event>\n"
            "</events>\n",
            encoding="utf-8",
        )
        items = plan_files([sample], mission)
        it = items[0]
        check("判定类型为 events", it.kind == "events", it.kind)
        check("落点是 MOD_events", it.ce_folder == EVENTS_FOLDER, it.ce_folder)
        check("register=True（会登记）", it.register is True)

        # 真正写盘 + 登记（等价于 ce_page._finish 的流程）
        it.dest.parent.mkdir(parents=True, exist_ok=True)
        it.dest.write_text(it.check.text, encoding="utf-8")
        doc = CeDoc('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n<economycore>\n</economycore>\n')
        ok, msg = doc.add_file(it.ce_folder, it.dest.name, it.kind)
        out = doc.render()
        check("登记成功", ok, msg)
        check("cfgeconomycore.xml 里有 MOD_events 块",
              re.search(r'<ce folder="MOD_events">.*?</ce>', out, re.S) is not None, out)
        check("type 写成 events",
              re.search(r'<file name="my_events.xml" type="events" />', out) is not None, out)
        check("文件真的落到 MOD_events/", (mission / "MOD_events" / "my_events.xml").is_file())
        check("重新解析仍是 1 个 CE 块",
              len([b for b in CeDoc(out).blocks if not b.removed]) == 1, out)

        print("== 4. 刷新点校验（缺 spawn 的情况）==")
        rep = event_report(mission, [it.check.text])
        joined = " ".join(rep)
        check("检测出缺刷新点", "不会刷出" in joined, joined[:110])
        check("点名具体事件", "VehicleCustom" in joined, joined[:110])
        check("给出处理建议", "cfgeventspawns" in joined)

        print("== 5. 补上刷新点后不再报警 ==")
        (mission / "cfgeventspawns.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
            "<eventposdef>\n"
            '  <event name="VehicleCustom">\n'
            '    <pos x="1000" z="2000" a="90" />\n'
            '    <pos x="1100" z="2100" a="45" />\n'
            "  </event>\n"
            "</eventposdef>\n",
            encoding="utf-8",
        )
        counts = spawn_point_counts(mission)
        check("读到刷新点计数", counts.get("VehicleCustom") == 2, str(counts))
        rep2 = event_report(mission, [it.check.text])
        check("不再报缺刷新点", "不会刷出" not in " ".join(rep2), " ".join(rep2)[:110])
        check("给出通过结论", any("都有刷新点" in l for l in rep2), str(rep2))

        print("== 6. 非 fixed 事件不需要刷新点 ==")
        player_ev = ('<?xml version="1.0" encoding="UTF-8"?>\n<events>'
                     '<event name="X"><position>player</position><active>1</active></event></events>')
        rep3 = event_report(mission, [player_ev])
        check("player 事件不误报", "没有刷新点" not in " ".join(rep3), str(rep3))

        print("== 7. 空文件/无事件给出明确提示 ==")
        rep4 = event_report(mission, ["<?xml version=\"1.0\"?>\n<events></events>"])
        check("空 events 有提示", rep4 and "没有解析到任何" in rep4[0], str(rep4))

    print("== 8. 只读对照：当前服务器真实任务 ==")
    if SERVER_MISSION.is_dir():
        counts = spawn_point_counts(SERVER_MISSION)
        # 该文件里有 16 个自闭合 <event name="X" />，逐个标签扫描才能数全 35 个
        check("分组数完整（不是被自闭合标签合并后的 19）",
              len(counts) == 35, f"{len(counts)} 个分组")
        check("自闭合分组计 0 个点", counts.get("Loot") == 0, str(counts.get("Loot")))
        check("有刷新点的分组计数正常",
              (counts.get("VehicleCivilianSedan") or 0) > 0, str(counts.get("VehicleCivilianSedan")))
        src2 = EXP_TEMPLATE / "expansion_ce" / "expansion_events.xml"
        if src2.is_file():
            rep = event_report(SERVER_MISSION, [src2.read_text(encoding="utf-8-sig")])
            warn = [l for l in rep if "不会刷出" in l]
            print("     参考：" + ("Expansion events 在当前服务器" +
                                ("有缺失刷新点" if warn else "全部有刷新点")))
            for line in rep[:6]:
                print("       " + line)
    else:
        print("     （服务器任务目录不存在，跳过）")

    bad = [r for r in results if not r[1]]
    print("\n%d/%d 通过" % (len(results) - len(bad), len(results)))
    for name, _, note in bad:
        print("  FAILED:", name, note[:100])
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
