"""「载具事件」自测：解析 / 校验 / 规划 / 写盘 / 事件记录 + 新建三页签界面。

只复制项目夹具 DAYZ_start 的任务文件到临时目录操作，不碰真实服务器。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os  # noqa: E402
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

from app import theme_v2 as T  # noqa: E402
from app import vehicle_event as VE  # noqa: E402
from app.vehicle_page import VehicleEventPage  # noqa: E402

_WORK_MISSION = ROOT / "DAYZ_start" / "mpmissions" / "dayzOffline.chernarusplus"
_FIXTURE_MISSION = ROOT / "tools" / "_fixtures" / "dayzOffline.chernarusplus"
# 优先用仓库内固定夹具：DAYZ_start 若被本地运行残留覆盖（缺 Terje 登记项等）会误伤断言
SRC_MISSION = _FIXTURE_MISSION if _FIXTURE_MISSION.is_dir() else _WORK_MISSION
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  ({detail})" if detail else ""))


def fill_mission(mission: Path) -> None:
    (mission / "db").mkdir(parents=True, exist_ok=True)
    for rel in ("db/events.xml", "cfgspawnabletypes.xml", "cfgeventspawns.xml", "cfgeconomycore.xml"):
        shutil.copy2(SRC_MISSION / rel, mission / rel)
    for d in ("MOD_events", "MOD_spawnabletypes", "MOD_types"):
        (mission / d).mkdir(exist_ok=True)


def make_mission() -> tuple[Path, Path]:
    """临时目录里放一份任务副本（db/events.xml + cfgspawnabletypes + cfgeventspawns + CE 登记）。"""
    fx = Path(tempfile.mkdtemp(prefix="dayz_veh_test_"))
    mission = fx / "mpmissions" / "dayzOffline.chernarusplus"
    fill_mission(mission)
    return fx, mission


def patch_question() -> tuple[list[tuple[str, str]], object]:
    asked: list[tuple[str, str]] = []
    orig = QMessageBox.question

    def fake_q(_parent, title, text, *_a, **_k):
        asked.append((str(title), str(text)))
        return QMessageBox.StandardButton.Yes

    QMessageBox.question = staticmethod(fake_q)
    return asked, orig


# ================================================================== 纯逻辑
def test_logic(app: QApplication) -> None:
    print("== 1) 解析 / 校验 / 文本生成 ==")
    pts, bad = VE.parse_positions_text(
        "12071.9 9129.9 317.9\n"
        "# 注释\n"
        "<pos x=\"1.5\" z=\"2.5\" />\n"
        "3,4,5\n"
        "坏行\n"
        "6;7\n")
    check("批量粘贴解析：X Z 朝向 / 逗号分号 / <pos/> 都认，坏行给行号",
          [(p.x, p.z, p.a) for p in pts] == [("12071.9", "9129.9", "317.9"),
                                              ("1.5", "2.5", "0"), ("3", "4", "5"),
                                              ("6", "7", "0")] and bad == [5],
          f"pts={len(pts)} bad={bad}")

    sp_sample = (
        '<spawnabletypes>\n'
        '\t<type name="CarA">\n'
        '\t\t<attachments chance="1">\n\t\t\t<item name="Wheel" chance="1" />\n\t\t</attachments>\n'
        '\t\t<attachments chance="1">\n\t\t\t<item name="Wheel" chance="1" />\n\t\t</attachments>\n'
        '\t\t<attachments chance="1">\n\t\t\t<item name="CarBattery" chance="0.5" />\n\t\t</attachments>\n'
        '\t</type>\n</spawnabletypes>\n')
    types = VE.parse_spawn_types(sp_sample)
    rows = types.get("CarA", [])
    check("配件表解析：同种配件合并计数、chance 0.5 → 50%",
          [(r.item, r.chance, r.count) for r in rows] == [("Wheel", 100.0, 2), ("CarBattery", 50.0, 1)],
          str([(r.item, r.chance, r.count) for r in rows]))
    check("配件物品下拉建议把常用件排前面",
          VE.spawn_item_suggestions(types)[:2] == ["CarBattery", "Wheel"],
          str(VE.spawn_item_suggestions(types)))

    check("载具初判：载具类名 / Vehicle 事件为 True，狗 / 动物 / 普通物品为 False",
          VE.looks_like_vehicle(["CivilianSedan", "Hatchback02"])
          and VE.looks_like_vehicle(["Doggo_Wild1", "CivilianSedan"])
          and VE.looks_like_vehicle(["VehicleTruckIveco"])
          and not VE.looks_like_vehicle(["Doggo_Wild1", "Doggo_Wild2"])
          and not VE.looks_like_vehicle(["AnimalWildDog", "Animal_CanisLupus"])
          and not VE.looks_like_vehicle(["Apple", "Bandage"]),
          str(VE.looks_like_vehicle(["Doggo_Wild1"])))

    parsed = VE.parse_event_children(
        '<events>\n'
        '  <event name="E1"><children><child type="A"/><child type="B"/></children></event>\n'
        '  <event name="E2" />\n'
        '  <event name="E3"><children><child type="A"/></children></event>\n'
        '</events>')
    check("事件解析：读到每个事件携带的实体（自闭合占位不算事件体）",
          parsed == {"E1": ["A", "B"], "E3": ["A"]}, str(parsed))

    check("概率格式：100→1，50→0.5，80→0.8，12.5→0.125",
          [VE._fmt_chance(x) for x in (100, 50, 80, 12.5)] == ["1", "0.5", "0.8", "0.125"])

    _, e1 = VE.clean_event_drafts(None, [VE.EventDraft(name="", vehicles=[])])
    check("空事件名 / 无载具都给中文报错",
          any("事件名不能为空" in x for x in e1) and any("至少要添加 1 辆载具" in x for x in e1),
          "；".join(e1))
    _, e2 = VE.clean_event_drafts(None, [
        VE.EventDraft(name="1bad name", vehicles=[VE.VehiclePick("Bad Cls", 3, 1), VE.VehiclePick("Dup"),
                                                  VE.VehiclePick("Dup")], mn=5, mx=3)])
    check("非法名字 / 载具重复 / 载具类名非法 / 最少>最多 都拦下",
          any("事件名只能用" in x for x in e2) and any("类名「Bad Cls」不合法" in x for x in e2)
          and any("载具「Dup」重复添加" in x for x in e2)
          and any("最少数量不能大于最多数量" in x for x in e2), "；".join(e2))

    blk = VE.build_event_block(VE.EventDraft(
        "VehicleBlk", [VE.VehiclePick("CivilianSedan", 1, 2), VE.VehiclePick("Hatchback02", 0, 1)],
        nominal=6, mn=2, mx=6), "\t", "\t")
    check("事件文本：FC 同款默认参数 + child 带 min/max/type",
          '<event name="VehicleBlk">' in blk and "<nominal>6</nominal>" in blk
          and "<lifetime>300</lifetime>" in blk and "<restock>0</restock>" in blk
          and '<flags deletable="0" init_random="0" remove_damaged="1"/>' in blk
          and "<position>fixed</position>" in blk and "<limit>mixed</limit>" in blk
          and '<child lootmax="0" lootmin="0" max="2" min="1" type="CivilianSedan"/>' in blk
          and '<child lootmax="0" lootmin="0" max="1" min="0" type="Hatchback02"/>' in blk,
          blk.splitlines()[0])
    chk = "\t\t\t<child"
    check("事件块内缩进与父级一致", ("\t\t<nominal>6</nominal>" in blk) and (chk in blk), "")

    sblk = VE.build_spawn_type_block("X", [VE.AttachPick("Wheel", 100, 4),
                                           VE.AttachPick("CarBattery", 50, 1)], "\t", "\t")
    check("配件文本：数量 4 写 4 个 attachments 块、概率 50% 写 0.5",
          sblk.count('<attachments chance="1">') == 5
          and sblk.count('<item name="Wheel" chance="1" />') == 4
          and sblk.count('<item name="CarBattery" chance="0.5" />') == 1
          and sblk.startswith('\t<type name="X">') and sblk.endswith("\t</type>"), "")

    span = VE._find_event_span('<eventposdef>\n\t<event name="X" />\n\t<event name="Y">\n\t\t<pos x="1" z="2" a="0" />\n\t</event>\n</eventposdef>', "X")
    check("坐标分组定位：自闭合占位也能识别", span is not None and span[2] is True, str(span))

    # ---- 规划 / 写盘 ----
    print("== 2) 页1 规划 / 写入事件并登记 CE ==")
    fx, m = make_mission()
    try:
        ce_before = (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
        plan = VE.plan_add_events(m, [
            VE.EventDraft("VehicleTestVan", [VE.VehiclePick("CivilianSedan", 1, 2),
                                             VE.VehiclePick("Hatchback02", 1, 1)], 6, 2, 6),
            VE.EventDraft("VehicleTestBike", [VE.VehiclePick("Hatchback02", 1, 1)], 3, 1, 3),
        ])
        kinds = [e.kind for e in plan.edits]
        check("规划：先写托管事件文件、再登记 CE（两条 edit）",
              plan.ok and kinds == ["events", "ce"] and [e.label for e in plan.edits]
              == ["MOD_events/BM_vehicle_events.xml", "cfgeconomycore.xml"],
              f"ok={plan.ok} errs={plan.errors} kinds={kinds}")
        ev_edit, ce_edit = plan.edits
        check("事件文件新建：ML 声明 + events 根 + 两个事件块（默认参数）",
              ev_edit.creates_file and not ev_edit.exists and ev_edit.encoding == "utf-8"
              and ev_edit.new_text.startswith(VE.XML_DECL)
              and '<event name="VehicleTestVan">' in ev_edit.new_text
              and '<event name="VehicleTestBike">' in ev_edit.new_text
              and "<lifetime>300</lifetime>" in ev_edit.new_text, ev_edit.summary)
        check("CE 登记 edit：新增 MOD_events 块与 <file type=\"events\">，原登记项保留",
              ce_edit.kind == "ce" and 'name="BM_vehicle_events.xml"' in ce_edit.new_text
              and 'type="events"' in ce_edit.new_text and "MOD_events" in ce_edit.new_text
              and ce_edit.new_text.count("Terje_Medicine__Types_Optional_items.xml") == 1
              and ce_before.count("Terje_Medicine__Types_Optional_items.xml") == 1, ce_edit.summary)
        check("plan.bundles 预置一条关联（事件文件 + 两个事件名）",
              plan.bundles == [{"event_file": "MOD_events/BM_vehicle_events.xml",
                                "events": ["VehicleTestVan", "VehicleTestBike"],
                                "source": "添加载具事件"}], str(plan.bundles))

        res = VE.apply_plan(plan, stamp="T1")
        m_ev = m / "MOD_events" / "BM_vehicle_events.xml"
        ce_txt = (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
        ev_txt = m_ev.read_text(encoding="utf-8")
        check("写入成功：托管事件文件落盘、CE 登记、CE 留备份、新文件无备份",
              res.ok and m_ev.is_file() and (m / "cfgeconomycore.xml.bak_T1").is_file()
              and not (m / "MOD_events" / "BM_vehicle_events.xml.bak_T1").exists()
              and 'name="BM_vehicle_events.xml"' in ce_txt
              and ce_txt.count("Terje_Medicine__Types_Optional_items.xml") == 1,
              str([b.name for b in res.backups]))
        check("写入结果行含事件文件与关联记录（BM_vehicle_events.json）",
              any("MOD_events/BM_vehicle_events.xml" in x for x in res.lines)
              and any("BM_vehicle_events.json" in x and "MOD_events/BM_vehicle_events.xml" in x
                      for x in res.lines), " | ".join(res.lines))
        man = VE.load_manifest(m)
        b0 = man["bundles"][0]
        check("manifest：1 条关联、事件名齐全、source=添加载具事件、spawn_file 暂空",
              len(man["bundles"]) == 1
              and b0["event_file"] == "MOD_events/BM_vehicle_events.xml"
              and b0["spawn_file"] == ""
              and b0["events"] == ["VehicleTestVan", "VehicleTestBike"]
              and b0["source"] == "添加载具事件", str(b0))
        check("事件文本内 child 正确",
              'max="2" min="1" type="CivilianSedan"' in ev_txt
              and 'max="1" min="1" type="Hatchback02"' in ev_txt)
        check("事件文件开头写入事件名注释（XML 声明之后）",
              ev_txt.splitlines()[0].startswith("<?xml")
              and ev_txt.splitlines()[1].strip() == "<!-- 载具事件：VehicleTestVan、VehicleTestBike -->",
              repr(ev_txt[:120]))

        # 校验失败不写盘
        bad_plan = VE.plan_add_events(m, [VE.EventDraft("VehicleTestVan", [VE.VehiclePick("X")])])
        check("新事件与已写入事件同名 → 拦下（已存在）",
              not bad_plan.ok and any("已存在" in x for x in bad_plan.errors), "；".join(bad_plan.errors))
        dup_plan = VE.plan_add_events(m, [
            VE.EventDraft("VehicleNew1", [VE.VehiclePick("A")]),
            VE.EventDraft("VehicleNew1", [VE.VehiclePick("B")])])
        check("同一批里事件名重复 → 拦下", not dup_plan.ok and any("重复添加" in x for x in dup_plan.errors),
              "；".join(dup_plan.errors))

        # 第二批：追加 + CE 不重复登记 + manifest 合并事件名
        before_txt = ev_txt
        p2 = VE.plan_add_events(m, [
            VE.EventDraft("VehicleTestSecond", [VE.VehiclePick("CivilianSedan", 1, 3)], 7, 2, 7),
            VE.EventDraft("VehicleTestSolo", [VE.VehiclePick("BrandNewSoloCar", 1, 1)], 2, 1, 2),
        ])
        check("第二批追加：旧事件块原样保留、新事件块追加在 </events> 前",
              p2.ok and p2.edits[0].exists
              and p2.edits[0].new_text.count('name="VehicleTestVan"') == 1
              and p2.edits[0].new_text.count('name="VehicleTestBike"') == 1
              and p2.edits[0].new_text.count('name="VehicleTestSecond"') == 1
              and p2.edits[0].new_text.count('name="VehicleTestSolo"') == 1
              and "<nominal>7</nominal>" in p2.edits[0].new_text,
              p2.edits[0].summary if p2.edits else str(p2.errors))
        ce_e2 = next((e for e in p2.edits if e.kind == "ce"), None)
        check("第二批已登记 CE 不重复登记（无新增 <file>；有 ce 也只是同步登记注释）",
              p2.edits and p2.edits[0].kind == "events"
              and all(e.kind in ("events", "ce") for e in p2.edits)
              and (ce_e2 is None or ce_e2.new_text.count('name="BM_vehicle_events.xml"') == 1),
              str([e.kind for e in p2.edits]))
        res2 = VE.apply_plan(p2, stamp="T2")
        before_body = "\n".join(ln for ln in before_txt.split("</events>")[0].split("\n")
                                 if not ln.lstrip().startswith("<!--"))
        after_ev = m_ev.read_text(encoding="utf-8")
        after_body = "\n".join(ln for ln in after_ev.split("</events>")[0].split("\n")
                                if not ln.lstrip().startswith("<!--"))
        check("追加写入留备份，旧内容保留",
              res2.ok and (m / "MOD_events" / "BM_vehicle_events.xml.bak_T2").is_file()
              and before_body in after_body,
              str([b.name for b in res2.backups]))
        man2 = VE.load_manifest(m)
        check("manifest 仍是 1 条，事件名合并（4 个）",
              len(man2["bundles"]) == 1
              and man2["bundles"][0]["events"]
              == ["VehicleTestVan", "VehicleTestBike", "VehicleTestSecond", "VehicleTestSolo"],
              str(man2["bundles"][0]["events"]))
        # 收尾：把第二批两个事件删掉（只留前面两个，方便配件/坐标用例无干扰）
        ev_txt = m_ev.read_text(encoding="utf-8")
        cut = ev_txt.index("    <event name=\"VehicleTestSecond\">")
        m_ev.write_text(ev_txt[:cut] + "</events>\n", encoding="utf-8")
        VE.upsert_bundle(m, event_file="MOD_events/BM_vehicle_events.xml",
                         events=["VehicleTestVan", "VehicleTestBike"])
        man_cut = VE.load_manifest(m)
        man_cut["bundles"][0]["events"] = ["VehicleTestVan", "VehicleTestBike"]
        VE.save_manifest(m, man_cut)

        print("== 3) 页2 规划 / 写入配件并登记 CE ==")
        sp_orig = (m / "cfgspawnabletypes.xml").read_bytes()
        orig_sp_txt = (m / "cfgspawnabletypes.xml").read_text(encoding="utf-8")
        keep = VE.plan_save_attachments(m, [VE.VehicleAttachDraft(
            "CivilianSedan", [VE.AttachPick("CivSedanWheel", 80, 4), VE.AttachPick("CarBattery", 60, 1)])])
        keep_new = keep.edits[0].new_text if keep.edits else ""
        check("已有配置（cfgspawnabletypes.xml）的载具 → 规划原地更新原文件的配件块（不新建托管文件）",
              keep.ok and len(keep.edits) == 1 and keep.edits[0].label == "cfgspawnabletypes.xml"
              and not keep.edits[0].creates_file
              and keep_new.count('<type name="CivilianSedan">') == 1
              and keep_new.count("<type ") == orig_sp_txt.count("<type ")
              and '<item name="CivSedanWheel" chance="0.8" />' in keep_new
              and not (m / "MOD_spawnabletypes" / "BM_vehicle_attachments.xml").exists(),
              str([e.label for e in keep.edits]) + " | " + "；".join(keep.errors))
        cur_rows = VE.parse_spawn_types(orig_sp_txt)["CivilianSedan"]
        keep_same = VE.plan_save_attachments(m, [VE.VehicleAttachDraft("CivilianSedan", cur_rows)])
        check("已有配置没改 → 不产生 edit（跳过不写）",
              keep_same.ok and not keep_same.edits and any("没有变化" in x for x in keep_same.notes),
              f"rows={[(r.item, r.chance, r.count) for r in cur_rows]} notes={keep_same.notes}")
        check("只规划不写盘：cfgspawnabletypes.xml 原文未动", (m / "cfgspawnabletypes.xml").read_text(encoding="utf-8") == orig_sp_txt, "")
        bad_att = VE.plan_save_attachments(m, [
            VE.VehicleAttachDraft("Bad Class", [VE.AttachPick("Wheel", 100, 1)]),
            VE.VehicleAttachDraft("EmptyCar", [VE.AttachPick("  ", 100, 1)]),
            VE.VehicleAttachDraft("BadChance", [VE.AttachPick("Wheel", 150, 1)]),
            VE.VehicleAttachDraft("BadCount", [VE.AttachPick("Wheel", 100, 99)]),
        ])
        errs = "；".join(bad_att.errors)
        check("配件校验：类名非法 / 空配件行 / 概率越界 / 数量越界都给中文错误",
              not bad_att.ok and "类名「Bad Class」不合法" in errs and "没有填写任何配件行" in errs
              and "概率要在 0~100" in errs and "数量要在 1~50" in errs, errs[:160])

        pa = VE.plan_save_attachments(m, [VE.VehicleAttachDraft(
            "Hatchback02", [VE.AttachPick("Wheel", 100, 4), VE.AttachPick("CarBattery", 50, 1)])])
        check("配件规划：新建 MOD_spawnabletypes/BM_vehicle_attachments.xml + CE 登记",
              pa.ok and [e.kind for e in pa.edits] == ["spawn", "ce"]
              and pa.edits[0].creates_file and pa.edits[0].encoding == "utf-8"
              and pa.edits[1].new_text.count('name="BM_vehicle_attachments.xml"') == 1
              and 'type="spawnabletypes"' in pa.edits[1].new_text, str([e.label for e in pa.edits]))
        pa_txt = pa.edits[0].new_text
        check("配件文件内容：type + 4 个 Wheel + 1 个 CarBattery(0.5)",
              pa_txt.startswith(VE.XML_DECL) and '<type name="Hatchback02">' in pa_txt
              and pa_txt.count('<item name="Wheel" chance="1" />') == 4
              and pa_txt.count('<item name="CarBattery" chance="0.5" />') == 1
              and pa_txt.rstrip().endswith("</spawnabletypes>"), pa_txt[:120])
        check("配件 plan.bundles 指向托管事件文件 ↔ 配件文件",
              pa.bundles == [{"event_file": "MOD_events/BM_vehicle_events.xml",
                              "spawn_file": "MOD_spawnabletypes/BM_vehicle_attachments.xml",
                              "source": "添加载具事件"}], str(pa.bundles))
        ra = VE.apply_plan(pa, stamp="T3")
        m_sp = m / "MOD_spawnabletypes" / "BM_vehicle_attachments.xml"
        check("配件写入成功：文件落盘、manifest 记录 spawn_file、CE 留备份、新文件无备份",
              ra.ok and m_sp.is_file()
              and (m / "cfgeconomycore.xml.bak_T3").is_file()
              and not (m / "MOD_spawnabletypes" / "BM_vehicle_attachments.xml.bak_T3").exists()
              and VE.load_manifest(m)["bundles"][0]["spawn_file"]
              == "MOD_spawnabletypes/BM_vehicle_attachments.xml"
              and any("↔" in x for x in ra.lines), " | ".join(ra.lines))
        check("原 cfgspawnabletypes.xml 一字节未动", (m / "cfgspawnabletypes.xml").read_bytes() == sp_orig)

        pa_same = VE.plan_save_attachments(m, [VE.VehicleAttachDraft(
            "Hatchback02", [VE.AttachPick("Wheel", 100, 4), VE.AttachPick("CarBattery", 50, 1)])])
        check("内容相同 → 不产生 edit、提示无需写入", pa_same.ok and not pa_same.edits
              and any("没有变化" in x for x in pa_same.notes), str(pa_same.notes))

        pa_up = VE.plan_save_attachments(m, [VE.VehicleAttachDraft(
            "Hatchback02", [VE.AttachPick("Wheel", 90, 1)])])
        check("更新本页自己写过的：更新 1 辆、整份重写（旧 CarBattery 消失）",
              pa_up.ok and len(pa_up.edits) == 1 and "更新 1 辆" in pa_up.edits[0].summary
              and 'chance="0.9"' in pa_up.edits[0].new_text
              and "CarBattery" not in pa_up.edits[0].new_text,
              pa_up.edits[0].summary if pa_up.edits else str(pa_up.errors))
        check("已登记 CE 不再重复生成登记 edit", [e.kind for e in pa_up.edits] == ["spawn"])
        ru = VE.apply_plan(pa_up, stamp="T4")
        check("更新写入留备份", ru.ok and (m_sp.parent / "BM_vehicle_attachments.xml.bak_T4").is_file(),
              str([b.name for b in ru.backups]))
        # 恢复为完整配置（Wheel×4 + CarBattery 50%）
        pr = VE.plan_save_attachments(m, [VE.VehicleAttachDraft(
            "Hatchback02", [VE.AttachPick("Wheel", 100, 4), VE.AttachPick("CarBattery", 50, 1)])])
        VE.apply_plan(pr, stamp="T5")
        mixed = VE.plan_save_attachments(m, [VE.VehicleAttachDraft("Hatchback02", [VE.AttachPick("Wheel", 100, 1)]),
                                             VE.VehicleAttachDraft("CivilianSedan", [VE.AttachPick("Wheel", 100, 1)])])
        mixed_labels = sorted(e.label for e in mixed.edits)
        check("混合提交：本页载具写托管文件 + 已有配置载具原地更新原文件（两条 edit）",
              mixed.ok
              and mixed_labels == ["MOD_spawnabletypes/BM_vehicle_attachments.xml", "cfgspawnabletypes.xml"]
              and (m / "cfgspawnabletypes.xml").read_bytes() == sp_orig,
              f"{mixed_labels} | {'；'.join(mixed.errors)}")

        print("== 4) 页3 规划 / 写入坐标 ==")
        co_orig = (m / "cfgeventspawns.xml").read_text(encoding="utf-8")
        n_pos0 = co_orig.count("<pos ")
        pu = VE.plan_save_coords(m, [VE.CoordDraft("NotAnEvent", [VE.PosPick("1", "2")])])
        check("事件不在事件文件里 → 拦下", not pu.ok and any("不在经济核心事件文件里" in x for x in pu.errors),
              "；".join(pu.errors))
        pe = VE.plan_save_coords(m, [
            VE.CoordDraft("VehicleTestVan", [VE.PosPick("1", "")]),
            VE.CoordDraft("VehicleTestVan", []),
            VE.CoordDraft("VehicleTestBike", [VE.PosPick("abc", "2"), VE.PosPick("-1", "2", "abc")]),
        ])
        pe_err = "；".join(pe.errors)
        check("坐标校验：缺 Z / 重复提交 / 非数字 / 朝向非数字 都拦下",
              not pe.ok and "X 和 Z 都要填" in pe_err and "重复提交" in pe_err
              and "必须是数字" in pe_err and "朝向必须是数字" in pe_err, pe_err[:180])
        pempty = VE.plan_save_coords(m, [VE.CoordDraft("VehicleTestVan", [])])
        check("完全没填坐标 → 拦下", not pempty.ok and any("还没有填写坐标" in x for x in pempty.errors),
              "；".join(pempty.errors))

        pc = VE.plan_save_coords(m, [
            VE.CoordDraft("VehicleTestVan", [VE.PosPick("12071.933594", "9129.989258", "317.953339"),
                                             VE.PosPick("100.5", "200.25", "")]),
            VE.CoordDraft("VehicleTestBike", [VE.PosPick("11", "22", "0")]),
        ])
        check("坐标规划：追加两个新分组，留空朝向写成 0，summary 新增 2",
              pc.ok and [e.kind for e in pc.edits] == ["coords"] and pc.edits[0].exists
              and "新增 2 / 更新 0" in pc.edits[0].summary and "共 3 个坐标点" in pc.edits[0].summary
              and 'name="VehicleTestBike"' in pc.edits[0].new_text
              and '<pos x="100.5" z="200.25" a="0" />' in pc.edits[0].new_text
              and pc.edits[0].new_text.count("<pos ") == n_pos0 + 3,
              pc.edits[0].summary if pc.edits else str(pc.errors))
        check("其余原内容原样保留（前缀一致 + </eventposdef> 在末尾）",
              pc.edits[0].new_text.startswith(co_orig.split("</eventposdef>")[0].rstrip("\n")[:2000])
              and pc.edits[0].new_text.rstrip().endswith("</eventposdef>"), "")
        rc = VE.apply_plan(pc, stamp="T6")
        groups = VE.parse_coord_groups((m / "cfgeventspawns.xml").read_text(encoding="utf-8"))
        check("坐标写入成功 + 留备份 + 解析回读 3 / 2 个点 + 原分组 55 点未动",
              rc.ok and (m / "cfgeventspawns.xml.bak_T6").is_file()
              and [(p.x, p.z, p.a) for p in groups["VehicleTestVan"]]
              == [("12071.933594", "9129.989258", "317.953339"), ("100.5", "200.25", "0")]
              and len(groups["VehicleTestBike"]) == 1 and len(groups["VehicleCivilianSedan"]) == 55,
              f"van={len(groups.get('VehicleTestVan', []))} bike={len(groups.get('VehicleTestBike', []))}")

        pu2 = VE.plan_save_coords(m, [VE.CoordDraft("VehicleTestVan", [VE.PosPick("7", "8", "9")])])
        check("同名事件坐标原地替换（更新 1 / 新增 0，不产生重复分组）",
              pu2.ok and "新增 0 / 更新 1" in pu2.edits[0].summary
              and pu2.edits[0].new_text.count('name="VehicleTestVan"') == 1
              and pu2.edits[0].new_text.count('name="VehicleTestBike"') == 1,
              pu2.edits[0].summary if pu2.edits else str(pu2.errors))
        VE.apply_plan(pu2, stamp="T7")
        g2 = VE.parse_coord_groups((m / "cfgeventspawns.xml").read_text(encoding="utf-8"))
        check("替换后回读：VehicleTestVan 只剩 1 个新点", len(g2["VehicleTestVan"]) == 1
              and g2["VehicleTestVan"][0].x == "7", str(len(g2["VehicleTestVan"])))
        # 恢复到 2 个点
        VE.apply_plan(VE.plan_save_coords(m, [VE.CoordDraft("VehicleTestVan", [
            VE.PosPick("12071.933594", "9129.989258", "317.953339"),
            VE.PosPick("100.5", "200.25", "0")])]), stamp="T8")

        cur_co = (m / "cfgeventspawns.xml").read_text(encoding="utf-8")
        pv = VE.plan_save_coords(m, [VE.CoordDraft(
            "VehicleCivilianSedan", [VE.PosPick("1.5", "2.5", "0"), VE.PosPick("3.5", "4.5", "90")])])
        pv_txt = pv.edits[0].new_text if pv.edits else ""
        pv_groups = VE.parse_coord_groups(pv_txt)
        check("覆盖原版已有分组：更新 1 / 新增 0、分组总数不变、其它原版分组坐标不变",
              pv.ok and "更新 1" in pv.edits[0].summary
              and pv_txt.count('name="VehicleCivilianSedan"') == 1
              and len(pv_groups) == len(VE.parse_coord_groups(cur_co))
              and len(pv_groups["VehicleCivilianSedan"]) == 2
              and len(pv_groups["VehicleTransitBus"]) == len(
                  VE.parse_coord_groups(cur_co).get("VehicleTransitBus", [])),
              pv.edits[0].summary if pv.edits else str(pv.errors))

        print("== 5) 已安装状态 / 关联完整度 ==")
        man3 = VE.load_manifest(m)
        st = VE.bundle_status(m, man3["bundles"][0])
        check("关联完整度：2 个事件都坐标 ok / 配件 ok → complete",
              st.exists and st.complete and not st.problem
              and [e.name for e in st.events] == ["VehicleTestVan", "VehicleTestBike"]
              and all(e.coord_state == "ok" and e.attach_state == "ok" for e in st.events),
              f"complete={st.complete} miss_c={st.missing_coord_events} miss_a={st.missing_attach_events}")
        inst = VE.installed_events(m)
        check("installed_events：只统计经济核心已登记的 events 文件（托管文件 2 个事件）",
              [(e.name, e.file_label, e.coord_count, e.coord_state, e.attach_state) for e in inst]
              == [("VehicleTestVan", "MOD_events/BM_vehicle_events.xml", 2, "ok", "ok"),
                  ("VehicleTestBike", "MOD_events/BM_vehicle_events.xml", 1, "ok", "ok")],
              str([(e.name, e.coord_count, e.coord_state, e.attach_state) for e in inst]))
        check("原版 db/events.xml 的事件不进列表（原版事件需手动改原版文件）",
              not any(e.name in ("VehicleCivilianSedan", "VehicleTransitBus", "VehicleTruckIveco")
                      for e in inst)
              and not any("db/events.xml" in e.file_label for e in inst), "")

        # 缺坐标 / 缺配件 / 占位 / 文件缺失 状态
        fx2, m2 = make_mission()
        try:
            fill_mission(m2)
            (m2 / "MOD_events" / "BM_vehicle_events.xml").write_text(
                '<events>\n'
                '    <event name="VehicleS1"><children><child type="CivilianSedan"/></children></event>\n'
                '    <event name="VehicleS2"><children><child type="MissingCar"/></children></event>\n'
                '</events>\n', encoding="utf-8")
            (m2 / "cfgeventspawns.xml").write_text(
                '<eventposdef>\n'
                '    <event name="VehicleS1" />\n'
                '</eventposdef>\n', encoding="utf-8")
            VE.upsert_bundle(m2, event_file="MOD_events/BM_vehicle_events.xml",
                             spawn_file="MOD_spawnabletypes/BM_vehicle_attachments.xml")
            sts = VE.installed_bundles(m2)
            st2 = sts[0]
            evs = {e.name: e for e in st2.events}
            check("缺坐标（无分组 + 自闭合占位空）与缺配件都能标出",
                  not st2.complete
                  and st2.missing_coord_events == ["VehicleS1", "VehicleS2"]
                  and evs["VehicleS1"].coord_state == "empty"
                  and evs["VehicleS2"].coord_state == "missing"
                  and st2.missing_attach_events == [("VehicleS2", ["MissingCar"])]
                  and evs["VehicleS1"].attach_state == "ok",
                  f"mc={st2.missing_coord_events} ma={st2.missing_attach_events}")
            bad_st = VE.bundle_status(m2, {"event_file": "MOD_events/Gone.xml"})
            check("事件文件不在磁盘 → exists False + problem",
                  not bad_st.exists and "不在磁盘" in bad_st.problem and not bad_st.complete, bad_st.problem)
            # 另一个已登记但未关联的模组事件文件：不进托管事件列表
            ed0, err0 = VE._register_ce_edit(m2, "MOD_events", "BM_vehicle_events.xml", "events")
            if ed0 is not None:
                ed0.path.write_text(ed0.new_text, encoding="utf-8")
            ed, ed_err = VE._register_ce_edit(m2, "MOD_events", "OtherMod_events.xml", "events")
            if ed is not None:
                ed.path.write_text(ed.new_text, encoding="utf-8")
            (m2 / "MOD_events" / "OtherMod_events.xml").write_text(
                '<events>\n    <event name="VehicleOtherNotLinked"><children><child type="CivilianSedan"/></children></event>\n</events>\n',
                encoding="utf-8")
            lst = [e.name for e in VE.installed_events(m2)]
            check("未关联的已登记事件文件不进列表（页面只处理新增 / 关联的）",
                  err0 is None and ed_err is None and "VehicleOtherNotLinked" in
                  VE.all_event_names(m2) and lst == ["VehicleS1", "VehicleS2"]
                  and "VehicleOtherNotLinked" not in lst, str(lst))
            # 删掉关联（大小写不敏感）
            ok1 = VE.remove_bundle(m2, "mod_events/bm_vehicle_events.xml")
            ok2 = VE.remove_bundle(m2, "MOD_events/BM_vehicle_events.xml")
            check("解除关联：大小写不敏感，只删记录不删文件；重复解除返回 False",
                  ok1 and not ok2 and VE.load_manifest(m2)["bundles"] == []
                  and (m2 / "MOD_events" / "BM_vehicle_events.xml").is_file(), "")
            b = VE.upsert_bundle(m2, event_file="MOD_events/BM_vehicle_events.xml", source="手动关联")
            check("upsert 不给 events 时自动从事件文件解析事件名",
                  b is not None and b["events"] == ["VehicleS1", "VehicleS2"]
                  and b["source"] == "手动关联", str(b))
            check("bundled_event_files 小写集合",
                  VE.bundled_event_files(m2) == {"mod_events/bm_vehicle_events.xml"}, "")
        finally:
            shutil.rmtree(fx2, ignore_errors=True)

        print("== 6) BOM / CRLF / 缺文件 边界 ==")
        # 6a) 已有托管事件文件带 BOM + CRLF → 追加后仍 BOM + 全 CRLF
        fx3, m3 = make_mission()
        try:
            evp = m3 / "MOD_events" / "BM_vehicle_events.xml"
            evp.write_bytes(b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\r\n'
                            b"<events>\r\n</events>\r\n")
            p = VE.plan_add_events(m3, [VE.EventDraft("VehicleCrlf", [VE.VehiclePick("CivilianSedan")])])
            r = VE.apply_plan(p, stamp="CRLF")
            raw = evp.read_bytes()
            check("BOM 保留、CRLF 全文一致、缩进 4 空格",
                  r.ok and raw.startswith(b"\xef\xbb\xbf")
                  and raw.count(b"\n") == raw.count(b"\r\n")
                  and b'    <event name="VehicleCrlf">\r\n        <nominal>5</nominal>' in raw,
                  f"bom={raw[:3]!r} crlf={raw.count(b'\r\n')}/{raw.count(b'\n')}")
        finally:
            shutil.rmtree(fx3, ignore_errors=True)
        # 6b) cfgeventspawns 带 BOM + CRLF + 自闭合占位替换
        fx4, m4 = make_mission()
        try:
            cop = m4 / "cfgeventspawns.xml"
            orig_txt = cop.read_text(encoding="utf-8")
            orig_txt = orig_txt.replace('</eventposdef>', '    <event name="VehiclePosTest" />\n</eventposdef>')
            cop.write_bytes(b"\xef\xbb\xbf" + orig_txt.replace("\n", "\r\n").encode("utf-8"))
            (m4 / "MOD_events" / "BM_vehicle_events.xml").write_text(
                '<events>\n    <event name="VehiclePosTest"><children><child type="CivilianSedan"/></children></event>\n</events>\n',
                encoding="utf-8")
            p4 = VE.plan_save_coords(m4, [VE.CoordDraft("VehiclePosTest", [VE.PosPick("10", "20", "")])])
            r4 = VE.apply_plan(p4, stamp="CRLF2")
            raw4 = cop.read_bytes()
            txt4 = raw4.decode("utf-8-sig")
            check("自闭合占位替换为完整分组 + BOM 保留 + 全 CRLF",
                  r4.ok and raw4.startswith(b"\xef\xbb\xbf")
                  and raw4.count(b"\n") == raw4.count(b"\r\n")
                  and txt4.count('name="VehiclePosTest"') == 1
                  and '<pos x="10" z="20" a="0" />' in txt4
                  and len(VE.parse_coord_groups(txt4)["VehicleCivilianSedan"]) == 55,
                  p4.edits[0].summary if p4.edits else str(p4.errors))
        finally:
            shutil.rmtree(fx4, ignore_errors=True)
        # 6c) 缺文件场景
        fx5, m5 = make_mission()
        try:
            (m5 / "cfgeventspawns.xml").unlink()
            (m5 / "cfgeconomycore.xml").unlink()
            (m5 / "db" / "events.xml").unlink()
            p5 = VE.plan_add_events(m5, [VE.EventDraft("VehicleNoDb", [VE.VehiclePick("CivilianSedan")])])
            check("缺 db/events.xml → 规划报错不写盘",
                  not p5.ok and any("缺少 db/events.xml" in x for x in p5.errors), "；".join(p5.errors))
            check("无地图目录 / 无 mission → 中文报错",
                  not VE.plan_add_events(None, [VE.EventDraft("A", [VE.VehiclePick("B")])]).ok
                  and not VE.plan_add_events(fx5 / "nope", [VE.EventDraft("A", [VE.VehiclePick("B")])]).ok, "")
        finally:
            shutil.rmtree(fx5, ignore_errors=True)
    finally:
        shutil.rmtree(fx, ignore_errors=True)

# ================================================================== 事件表 / 关联导入 / 就地更新 / 删除
def test_table_api(app: QApplication) -> None:
    print("== 7) 事件表 / 关联导入 / 就地更新 / 删除（纯逻辑） ==")
    fx, m = make_mission()
    try:
        EV_SRC = (
            "<events>\n"
            '    <event name="VehicleApiOne">\n'
            "        <nominal>5</nominal>\n"
            "        <min>2</min>\n"
            "        <max>6</max>\n"
            "        <children>\n"
            '            <child lootmax="0" lootmin="0" max="2" min="1" type="CivilianSedan" />\n'
            "        </children>\n"
            "    </event>\n"
            '    <event name="AnimalApiSkip">\n'
            "        <nominal>5</nominal>\n"
            "        <min>3</min>\n"
            "        <max>5</max>\n"
            "        <children>\n"
            '            <child max="1" min="1" type="Doggo_Wild1" />\n'
            "        </children>\n"
            "    </event>\n"
            '    <event name="VehicleApiTwo">\n'
            "        <nominal>3</nominal>\n"
            "        <min>1</min>\n"
            "        <max>3</max>\n"
            "        <children>\n"
            '            <child max="1" min="1" type="Hatchback02" />\n'
            "        </children>\n"
            "    </event>\n"
            "</events>\n")
        defs = VE.parse_event_defs(EV_SRC)
        check("事件文件解析：事件名 / nominal / 最少 / 最多 / 载具（类名 + 最少最多）",
              [(d.name, d.nominal, d.mn, d.mx, [(v.cls, v.mn, v.mx) for v in d.vehicles]) for d in defs]
              == [("VehicleApiOne", 5, 2, 6, [("CivilianSedan", 1, 2)]),
                  ("AnimalApiSkip", 5, 3, 5, [("Doggo_Wild1", 1, 1)]),
                  ("VehicleApiTwo", 3, 1, 3, [("Hatchback02", 1, 1)])],
              str([(d.name, d.nominal, d.mn, d.mx) for d in defs]))

        imp, skipped = VE.import_event_defs(EV_SRC)
        check("关联导入事件：只取载具事件（动物事件跳过并计数）",
              [d.name for d in imp] == ["VehicleApiOne", "VehicleApiTwo"] and skipped == 1,
              f"{[d.name for d in imp]} skipped={skipped}")

        CO_SRC = (
            "<eventposdef>\n"
            '    <event name="VehicleApiOne">\n'
            '        <pos x="10" z="20" a="30" />\n'
            "    </event>\n"
            '    <event name="StaticRock">\n'
            '        <pos x="1" z="2" a="0" />\n'
            "    </event>\n"
            '    <event name="VehicleApiNoDef">\n'
            '        <pos x="3" z="4" a="5" />\n'
            "    </event>\n"
            '    <event name="AnimalCow">\n'
            '        <pos x="6" z="7" a="0" />\n'
            "    </event>\n"
            "</eventposdef>\n")
        cg = VE.import_coord_groups(CO_SRC)
        check("关联导入坐标（没选定事件名范围）：排除 Static* / Animal* 前缀，只留像载具的分组",
              sorted(cg) == ["VehicleApiNoDef", "VehicleApiOne"]
              and [(p.x, p.z, p.a) for p in cg["VehicleApiOne"]] == [("10", "20", "30")],
              str(sorted(cg)))
        cg_keep = VE.import_coord_groups(CO_SRC, keep={"VehicleApiOne"})
        check("关联导入坐标（同时选了事件文件）：按事件名白名单只留选中的事件",
              sorted(cg_keep) == ["VehicleApiOne"], str(sorted(cg_keep)))

        # 新建整合事件（组名）→ 写托管事件文件 + 登记 CE + 写内部索引 manifest
        mp = m / "MOD_events" / "BM_vehicle_events.xml"
        p_add = VE.plan_upsert_events(
            m, [VE.EventDraft("VehicleApiOne", [VE.VehiclePick("CivilianSedan", 1, 2)], 5, 2, 6)],
            source="新建事件", bundle_name="整合组A")
        check("新建整合事件规划：写托管文件 + 登记 CE + 索引带组名 / 成员事件",
              p_add.ok and [e.kind for e in p_add.edits] == ["events", "ce"]
              and p_add.edits[0].creates_file and p_add.edits[0].encoding == "utf-8"
              and p_add.bundles == [{"name": "整合组A",
                                     "event_file": "MOD_events/BM_vehicle_events.xml",
                                     "events": ["VehicleApiOne"], "source": "新建事件"}],
              str(p_add.bundles) + " " + "；".join(p_add.errors))
        r_add = VE.apply_plan(p_add, stamp="A1")
        man = VE.load_manifest(m)
        check("新建写入成功：文件落盘、CE 登记、内部索引记录整合事件（组名 + 事件文件 + 成员事件）",
              r_add.ok and mp.is_file() and 'name="VehicleApiOne"' in mp.read_text(encoding="utf-8")
              and 'name="BM_vehicle_events.xml"' in (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
              and len(man["bundles"]) == 1
              and man["bundles"][0]["name"] == "整合组A"
              and man["bundles"][0]["events"] == ["VehicleApiOne"]
              and any("整合事件索引" in ln and "整合组A" in ln for ln in r_add.lines),
              " | ".join(r_add.lines))

        # 另一个已登记外部事件文件
        fext = m / "MOD_events" / "Other_events.xml"
        fext.write_text(EV_SRC, encoding="utf-8")
        ed, ed_err = VE._register_ce_edit(m, "MOD_events", "Other_events.xml", "events")
        if ed is not None:
            ed.path.write_text(ed.new_text, encoding="utf-8")
        check("外部事件文件登记进 CE",
              ed_err is None and 'name="Other_events.xml"' in (m / "cfgeconomycore.xml").read_text(encoding="utf-8"), "")

        bundles7 = VE.installed_bundles(m)
        check("整合事件完整度：成员 1 个、事件文件对、缺坐标、配件 ok",
              len(bundles7) == 1 and bundles7[0].event_file == "MOD_events/BM_vehicle_events.xml"
              and [e.name for e in bundles7[0].events] == ["VehicleApiOne"]
              and bundles7[0].missing_coord_events == ["VehicleApiOne"]
              and not bundles7[0].missing_attach_events and not bundles7[0].complete,
              str(bundles7[0].missing_coord_events))
        inst7 = {e.name: e for e in VE.installed_events(m)}
        check("已安装事件：只列内部索引里的成员事件（带来源文件 / 坐标 / 配件状态）",
              set(inst7) == {"VehicleApiOne"}
              and inst7["VehicleApiOne"].file_label == "MOD_events/BM_vehicle_events.xml"
              and inst7["VehicleApiOne"].coord_state == "missing"
              and inst7["VehicleApiOne"].attach_state == "ok",
              str([(e.name, e.file_label) for e in inst7.values()]))

        # 第二个整合事件：已登记在别处的事件 → 就地更新原事件文件
        p_upd = VE.plan_upsert_events(
            m, [VE.EventDraft("VehicleApiTwo", [VE.VehiclePick("Hatchback02", 1, 2)], 4, 1, 4)],
            source="关联事件", bundle_name="整合组B")
        kinds = [e.kind for e in p_upd.edits]
        check("保存到新整合事件（外部已登记事件）：就地更新原事件文件（不写托管文件、不再登记 CE）",
              p_upd.ok and kinds == ["events"] and p_upd.edits[0].path == fext
              and p_upd.edits[0].summary == "更新已登记事件文件里的事件：VehicleApiTwo"
              and any("就地更新" in n for n in p_upd.notes)
              and p_upd.bundles == [{"name": "整合组B",
                                     "event_file": "MOD_events/Other_events.xml",
                                     "events": ["VehicleApiTwo"], "source": "关联事件"}],
              f"kinds={kinds} notes={p_upd.notes} bundles={p_upd.bundles}")
        r_upd = VE.apply_plan(p_upd, stamp="A2")
        ftxt = fext.read_text(encoding="utf-8")
        check("就地更新已登记事件：原文件留备份、事件块唯一、旧值 3 → 4、同文件别的事件保留",
              r_upd.ok and (m / "MOD_events" / "Other_events.xml.bak_A2").is_file()
              and ftxt.count('name="VehicleApiTwo"') == 1 and "<nominal>4</nominal>" in ftxt
              and "AnimalApiSkip" in ftxt and "VehicleApiOne" in ftxt
              and 'name="VehicleApiTwo"' not in mp.read_text(encoding="utf-8"), "")
        inst7b = {e.name: e for e in VE.installed_events(m)}
        man7 = VE.load_manifest(m)
        check("两个整合事件并存：内部索引 2 条、各自成员 / 来源文件对；第二条缺坐标缺配件",
              [b.get("name") for b in man7["bundles"]] == ["整合组A", "整合组B"]
              and set(inst7b) == {"VehicleApiOne", "VehicleApiTwo"}
              and inst7b["VehicleApiTwo"].file_label == "MOD_events/Other_events.xml"
              and inst7b["VehicleApiTwo"].coord_state == "missing"
              and inst7b["VehicleApiTwo"].missing_vehicles == ["Hatchback02"]
              and inst7b["VehicleApiTwo"].attach_state == "missing",
              str([(e.name, e.file_label) for e in inst7b.values()]))

        # 托管文件里已有同名事件 → 原地替换（同组再保存一次）
        p_ed = VE.plan_upsert_events(
            m, [VE.EventDraft("VehicleApiOne", [VE.VehiclePick("CivilianSedan", 1, 3)], 6, 2, 6)],
            source="编辑事件", bundle_name="整合组A")
        check("编辑托管文件里的事件：原地替换该事件块，不重复追加、不再登记 CE、索引仍按组名不新增",
              p_ed.ok and [e.kind for e in p_ed.edits] == ["events"]
              and p_ed.edits[0].new_text.count('name="VehicleApiOne"') == 1
              and "<nominal>6</nominal>" in p_ed.edits[0].new_text
              and p_ed.edits[0].summary == "写入载具事件：VehicleApiOne"
              and p_ed.bundles[0]["name"] == "整合组A"
              and p_ed.bundles[0]["events"] == ["VehicleApiOne"],
              p_ed.edits[0].summary if p_ed.edits else str(p_ed.errors))
        VE.apply_plan(p_ed, stamp="A3")
        man_after_ed = VE.load_manifest(m)
        check("同组再保存不新增整合事件（仍 2 条），成员不重复",
              [b.get("name") for b in man_after_ed["bundles"]] == ["整合组A", "整合组B"]
              and man_after_ed["bundles"][0]["events"] == ["VehicleApiOne"], str(man_after_ed["bundles"]))

        # 旧接口（不给组名）：仍按事件文件出索引记录
        p_legacy = VE.plan_upsert_events(
            m, [VE.EventDraft("VehicleApiSix", [VE.VehiclePick("CivilianSedan", 1, 1)], 3, 1, 3)],
            source="旧接口")
        check("旧接口（不给组名）：仍按事件文件出索引记录（兼容旧 manifest）",
              p_legacy.ok and p_legacy.bundles == [{
                  "event_file": "MOD_events/BM_vehicle_events.xml",
                  "events": ["VehicleApiSix"], "source": "旧接口"}], str(p_legacy.bundles))
        check("旧记录缺 name 时组名从事件文件名推导",
              VE.bundle_name_of({"event_file": "MOD_events/BM_vehicle_events.xml"}) == "BM_vehicle"
              and VE.bundle_name_of({"name": "FC载具包", "event_file": "MOD_events/BM_vehicle_events.xml"}) == "FC载具包",
              VE.bundle_name_of({"event_file": "MOD_events/BM_vehicle_events.xml"}))

        # 删除整合事件：剪事件块 + 剪坐标分组 + 索引移除该组
        VE.apply_plan(VE.plan_save_coords(
            m, [VE.CoordDraft("VehicleApiTwo", [VE.PosPick("7", "8", "9")])]), stamp="A4")
        p_del = VE.plan_delete_events(m, ["VehicleApiTwo"], bundle_name="整合组B")
        check("删除整合事件规划：剪事件块 + 剪坐标分组（两条 edit）+ 索引移除该组",
              p_del.ok and sorted(e.kind for e in p_del.edits) == ["coords", "events"]
              and p_del.remove_bundle == "整合组B",
              str([e.kind for e in p_del.edits]) + " " + "；".join(p_del.errors))
        r_del = VE.apply_plan(p_del, stamp="A5")
        ftxt2 = fext.read_text(encoding="utf-8")
        ctxt = (m / "cfgeventspawns.xml").read_text(encoding="utf-8")
        man_del = VE.load_manifest(m)
        check("删除整合事件后：事件块从原文件消失（同文件别的保留）、坐标分组剪掉、索引只剩组A",
              r_del.ok and 'name="VehicleApiTwo"' not in ftxt2 and "AnimalApiSkip" in ftxt2
              and 'name="VehicleApiTwo"' not in ctxt and 'name="VehicleCivilianSedan"' in ctxt
              and [b.get("name") for b in man_del["bundles"]] == ["整合组A"]
              and any("整合事件索引" in ln and "整合组B" in ln for ln in r_del.lines),
              f"{[b.get('name') for b in man_del['bundles']]} | {r_del.lines[-1] if r_del.lines else ''}")
        check("删除后已安装事件 / 完整度同步：只剩 VehicleApiOne",
              [e.name for e in VE.installed_events(m)] == ["VehicleApiOne"]
              and len(VE.installed_bundles(m)) == 1
              and VE.installed_bundles(m)[0].event_file == "MOD_events/BM_vehicle_events.xml", "")

        # 组内多个事件一起删：同一事件文件只生成一条 edit
        p_add3 = VE.plan_upsert_events(m, [
            VE.EventDraft("VehicleApiFour", [VE.VehiclePick("CivilianSedan", 1, 1)], 3, 1, 3),
            VE.EventDraft("VehicleApiFive", [VE.VehiclePick("Hatchback02", 1, 1)], 2, 1, 2),
        ], source="新建事件", bundle_name="整合组C")
        check("同组多事件新建：一次规划写入 2 个事件并登记同一整合事件",
              p_add3.ok and p_add3.bundles[0]["name"] == "整合组C"
              and p_add3.bundles[0]["events"] == ["VehicleApiFour", "VehicleApiFive"]
              and p_add3.edits[0].new_text.count('name="VehicleApiFour"') == 1
              and p_add3.edits[0].new_text.count('name="VehicleApiFive"') == 1,
              str(p_add3.bundles) + " " + str(p_add3.errors))
        VE.apply_plan(p_add3, stamp="A6")
        p_del3 = VE.plan_delete_events(m, ["VehicleApiFour", "VehicleApiFive"], bundle_name="整合组C")
        check("删除整合事件含多个事件：同一事件文件只生成 1 条 edit（一次剪掉多个块）",
              p_del3.ok and [e.kind for e in p_del3.edits] == ["events"]
              and 'name="VehicleApiFour"' not in p_del3.edits[0].new_text
              and 'name="VehicleApiFive"' not in p_del3.edits[0].new_text
              and 'name="VehicleApiOne"' in p_del3.edits[0].new_text
              and p_del3.remove_bundle == "整合组C",
              str([e.kind for e in p_del3.edits]))
        VE.apply_plan(p_del3, stamp="A7")
        check("删除后索引回到只剩整合组A",
              [b.get("name") for b in VE.load_manifest(m)["bundles"]] == ["整合组A"], "")

        p_del2 = VE.plan_delete_event(m, "VehicleApiTwo")
        check("删除不存在的事件（旧接口不带组名）→ 中文报错",
              not p_del2.ok and any("不在任何已登记的事件文件里" in x for x in p_del2.errors),
              "；".join(p_del2.errors))
        p_stale = VE.plan_delete_events(m, ["VehicleApiGone"], bundle_name="整合组X")
        check("删除整合事件：成员事件找不到时仍允许清理坐标 / 索引（带说明）",
              p_stale.ok and p_stale.remove_bundle == "整合组X"
              and any("找不到" in n for n in p_stale.notes),
              f"ok={p_stale.ok} notes={p_stale.notes}")
        ok_name = VE.upsert_bundle(m, name="手动组", events=["VehicleApiManual"], source="手动")
        ok_same = VE.upsert_bundle(m, name="手动组", events=["VehicleApiManual2"])
        man_u = VE.load_manifest(m)
        hit_u = next(b for b in man_u["bundles"] if b.get("name") == "手动组")
        check("upsert_bundle 按组名合并（不新建重复组，成员取并集）",
              ok_name is not None and ok_same is not None
              and sum(1 for b in man_u["bundles"] if b.get("name") == "手动组") == 1
              and hit_u["events"] == ["VehicleApiManual", "VehicleApiManual2"], str(hit_u))
        check("remove_bundle 按组名移除（大小写不敏感）",
              VE.remove_bundle(m, name="手动组") and not VE.remove_bundle(m, name="手动组")
              and not any(b.get("name") == "手动组" for b in VE.load_manifest(m)["bundles"]), "")
    finally:
        shutil.rmtree(fx, ignore_errors=True)


# ================================================================== 界面
def test_ui(app: QApplication) -> None:
    print("== 8) 界面：载具事件表（整合事件）+ 组名 + 新建 / 关联 + 三页签 ==")
    import app.vehicle_page as VP  # noqa: E402
    from app.vehicle_page import _BundleNameDialog, _LinkFilesDialog, _NewModeDialog  # noqa: E402
    fx, m = make_mission()
    asked, orig_q = patch_question()
    try:
        EV_SRC = (
            "<events>\n"
            '    <event name="VehicleApiOne">\n'
            "        <nominal>5</nominal>\n"
            "        <min>2</min>\n"
            "        <max>6</max>\n"
            "        <children>\n"
            '            <child lootmax="0" lootmin="0" max="2" min="1" type="CivilianSedan" />\n'
            "        </children>\n"
            "    </event>\n"
            '    <event name="AnimalApiSkip">\n'
            "        <nominal>5</nominal>\n"
            "        <min>3</min>\n"
            "        <max>5</max>\n"
            "        <children>\n"
            '            <child max="1" min="1" type="Doggo_Wild1" />\n'
            "        </children>\n"
            "    </event>\n"
            '    <event name="VehicleApiTwo">\n'
            "        <nominal>3</nominal>\n"
            "        <min>1</min>\n"
            "        <max>3</max>\n"
            "        <children>\n"
            '            <child max="1" min="1" type="Hatchback02" />\n'
            "        </children>\n"
            "    </event>\n"
            "</events>\n")
        CO_SRC = (
            "<eventposdef>\n"
            '    <event name="VehicleApiOne">\n'
            '        <pos x="10" z="20" a="30" />\n'
            "    </event>\n"
            '    <event name="StaticRock">\n'
            '        <pos x="1" z="2" a="0" />\n'
            "    </event>\n"
            '    <event name="VehicleApiNoDef">\n'
            '        <pos x="3" z="4" a="5" />\n'
            "    </event>\n"
            '    <event name="AnimalCow">\n'
            '        <pos x="6" z="7" a="0" />\n'
            "    </event>\n"
            "</eventposdef>\n")

        vp = VehicleEventPage()
        vp.resize(1200, 860)
        vp.show(); app.processEvents()
        vp.set_context(m); app.processEvents()
        notices: list[tuple[str, str]] = []
        vp.notice.connect(lambda lv, tx: notices.append((lv, tx)))

        check("界面：左侧载具事件表（整合事件索引）+ 新建 / 删除，宽度收窄、初始为空",
              vp.table_frame.objectName() == "veTable" and vp.event_list.objectName() == "veEventList"
              and vp.table_title.text() == "载具事件表"
              and vp.table_frame.width() == 158
              and vp.btn_new_event.text() == "新建" and vp.btn_delete_event.text() == "删除"
              and not vp.btn_delete_event.isEnabled()
              and vp.event_list.count() == 0 and vp._saved_bundles == [],
              f"{vp.event_list.count()} 行 w={vp.table_frame.width()}")
        check("右侧三页签：载具事件 / 载具携带配件概率 / 载具生成坐标 + 第 1 步工具行（添加事件 / 全部折叠 / 展开全部）",
              [vp.tabs.buttons[i].text() for i in range(len(vp.tabs.buttons))]
              == ["载具事件", "载具携带配件概率", "载具生成坐标"] and vp.stack.count() == 3
              and vp.btn_add_event.text() == "＋ 添加事件"
              and vp.btn_evt_collapse_all.text() == "全部折叠"
              and vp.btn_evt_expand_all.text() == "展开全部", "")
        check("初始：就绪、空态提示、写入按钮不可用",
              vp.tabs.current_index() == 0 and vp.head_val.text() == "就绪"
              and "还没有整合事件" in vp.summary1.text()
              and not vp.btn_save_events.isEnabled() and not vp.btn_save_attach.isEnabled()
              and not vp.btn_save_coords.isEnabled(), vp.summary1.text())

        # ---- 二选一弹窗 + 组名弹窗 ----
        dlg = _NewModeDialog()
        t_new = [l.text() for l in dlg.opt_new.findChildren(QLabel)]
        t_link = [l.text() for l in dlg.opt_link.findChildren(QLabel)]
        check("「新建」二选一弹窗：新建 / 关联 两张选项卡 + 说明",
              t_new[0] == "新建" and t_link[0] == "关联"
              and "空白" in t_new[1] and "已有" in t_link[1], f"{t_new[0]} / {t_link[0]}")
        dlg.opt_new.clicked.emit()
        check("点「新建」选项卡 → 选择 new 并关闭", dlg.choice == "new" and dlg.result() == 1, str(dlg.choice))
        dlg2 = _NewModeDialog()
        dlg2.opt_link.clicked.emit()
        check("点「关联」选项卡 → 选择 link", dlg2.choice == "link", str(dlg2.choice))

        bn = _BundleNameDialog(vp, "新建整合事件")
        bn.btn_ok.click(); app.processEvents()
        check("组名弹窗：空组名点确定 → 红字提示、不关闭",
              "先填整合事件名称" in bn.err.text() and bn.result() != 1, bn.err.text())
        bn.ed_name.setText("  FC载具包  "); bn.btn_ok.click(); app.processEvents()
        check("组名弹窗：填组名 → 通过并去掉首尾空格", bn.result() == 1 and bn.name == "FC载具包", bn.name)

        # ---- 新建整合事件：先起组名再空白建 ----
        class _FakeNameDlg:
            value = ""
            def __init__(self, parent=None, title=""):
                self.title = title
                self.name = ""
            def exec(self):
                if not self.value:
                    return 0
                self.name = self.value
                return 1

        orig_nd = VP._BundleNameDialog
        VP._BundleNameDialog = _FakeNameDlg  # type: ignore[assignment]
        try:
            vp._choose_new_mode = lambda: "new"  # type: ignore[assignment]
            _FakeNameDlg.value = ""
            vp.btn_new_event.click(); app.processEvents()
            check("新建弹窗取消（没起组名）→ 不新增行", vp.event_list.count() == 0, f"{vp.event_list.count()}")

            _FakeNameDlg.value = "新组A"
            vp.btn_new_event.click(); app.processEvents()
            check("新建整合事件：先起组名「新组A」→ 表里一行草稿（灰色），第 1 步 1 张空白事件卡展开",
                  vp.event_list.count() == 1 and vp.event_list.item(0).text() == "新组A"
                  and vp.event_list.item(0).foreground().color().name().lower()
                  == QColor(T.TEXT_DIM).name().lower()
                  and "草稿整合事件「新组A」" in vp.event_list.item(0).toolTip()
                  and vp.tabs.current_index() == 0
                  and len(vp.event_cards) == 1 and vp.event_cards[0].expanded
                  and "新建整合事件「新组A」" in vp.status1.text(),
                  vp.event_list.item(0).toolTip().replace("\n", " | "))

            _FakeNameDlg.value = "新组A"
            vp.btn_new_event.click(); app.processEvents()
            check("再新建同名组「新组A」→ 拦下并提示已有同名整合事件、不新增行",
                  vp.event_list.count() == 1 and "已经有同名整合事件「新组A」" in vp.status1.text(),
                  vp.status1.text())
        finally:
            VP._BundleNameDialog = orig_nd  # type: ignore[assignment]

        c = vp.event_cards[0]
        c.ed_name.setText("VehicleUiVan"); app.processEvents()
        check("改事件名 → 事件表行仍显示组名「新组A」（组名 ≠ 事件名）",
              vp.event_list.item(0).text() == "新组A"
              and vp.event_list.item(0).foreground().color().name().lower()
              == QColor(T.TEXT_DIM).name().lower(), vp.event_list.item(0).text())
        c.sp_nominal.setValue(6); c.sp_min.setValue(2); c.sp_max.setValue(6)
        c.veh_rows[0]["combo"].setEditText("CivilianSedan")
        c.veh_rows[0]["min"].setValue(1); c.veh_rows[0]["max"].setValue(2)
        c.btn_add_veh.click(); app.processEvents()
        c.veh_rows[1]["combo"].setEditText("Hatchback02")
        c.veh_rows[1]["min"].setValue(1); c.veh_rows[1]["max"].setValue(1)
        app.processEvents()
        check("第 1 步摘要联动：草稿整合事件 新组A · 事件 1 个 · 载具 2 辆 · 写入托管文件并登记 CE",
              "草稿整合事件 新组A" in vp.summary1.text() and "事件 1 个" in vp.summary1.text()
              and "载具 2 辆" in vp.summary1.text()
              and "MOD_events/BM_vehicle_events.xml" in vp.summary1.text()
              and "草稿（未写入）" in vp.event_state.text(), vp.summary1.text())
        veh_combo = c.veh_rows[0]["combo"]
        veh_combo.setFocus(); app.processEvents()
        check("事件载具下拉：聚焦时才绑定共享建议模型（不每行复制），已填文本保留",
              veh_combo._bound and veh_combo.model() is vp._veh_model
              and veh_combo.count() == len(vp._vehicle_suggestions)
              and veh_combo.currentText() == "CivilianSedan",
              f"bound={veh_combo._bound} count={veh_combo.count()} text={veh_combo.currentText()!r}")

        asked.clear()
        c.ed_name.setText(""); app.processEvents()
        vp.btn_save_events.click(); app.processEvents()
        check("草稿事件没填事件名 → 红字提示、不弹确认、不写盘",
              not asked and "第 1 个事件还没填事件名" in vp.status1.text()
              and not (m / "MOD_events" / "BM_vehicle_events.xml").exists(), vp.status1.text())
        c.ed_name.setText("VehicleUiVan"); app.processEvents()

        asked.clear()
        vp.btn_save_events.click(); app.processEvents()
        ev_file = m / "MOD_events" / "BM_vehicle_events.xml"
        man = VE.load_manifest(m)
        check("保存事件：确认框写明整合事件组名 / 事件数 / 事件文件 / 备份",
              len(asked) == 1 and "将保存整合事件「新组A」的 1 个事件" in asked[0][1]
              and "MOD_events/BM_vehicle_events.xml" in asked[0][1] and "备份" in asked[0][1],
              asked[0][1][:120] if asked else "未弹")
        it0 = vp.event_list.item(0)
        check("保存后：整合事件进表（组名 · 缺坐标缺配件 → 黄）、文件 & CE 落盘、内部索引带组名、切到配件页",
              ev_file.is_file() and 'name="VehicleUiVan"' in ev_file.read_text(encoding="utf-8")
              and 'name="BM_vehicle_events.xml"' in (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
              and len(man["bundles"]) == 1 and man["bundles"][0]["name"] == "新组A"
              and man["bundles"][0]["events"] == ["VehicleUiVan"]
              and vp.event_list.count() == 1 and it0.text() == "新组A"
              and it0.foreground().color().name().lower() == QColor(T.WARN).name().lower()
              and "整合事件「新组A」" in it0.toolTip() and "缺坐标 1 个" in it0.toolTip()
              and vp.tabs.current_index() == 1 and vp.head_val.text() == "✓ 已写入事件"
              and any(lv == "ok" and "新组A" in tx for lv, tx in notices),
              it0.toolTip().replace("\n", " | ") + f" tab={vp.tabs.current_index()}")

        # ---- 第 1 步：保存后的整合事件事件卡（默认折叠）+ 添加事件 + 移除事件 ----
        vp.tabs.set_current(0); app.processEvents()
        check("保存后第 1 步事件卡片：默认折叠（标题 + 摘要），「已写入」不可移除",
              len(vp.event_cards) == 1 and not vp.event_cards[0].expanded
              and vp.event_cards[0].body is None and vp.event_cards[0].btn_del is None
              and vp.event_cards[0].tag.text() == "已写入"
              and "载具 2 辆 · 目标 6（最少 2 ~ 最多 6）" in vp.event_cards[0].mini.text(),
              vp.event_cards[0].mini.text())
        vp.btn_evt_expand_all.click(); app.processEvents()
        check("第 1 步「展开全部」：事件卡展开并建好编辑控件（已写入事件名只读）",
              vp.event_cards[0].expanded and vp.event_cards[0].body is not None
              and vp.event_cards[0].ed_name is not None and vp.event_cards[0].ed_name.isReadOnly()
              and vp.event_cards[0].sp_nominal.value() == 6, "")
        vp.btn_evt_collapse_all.click(); app.processEvents()
        check("第 1 步「全部折叠」：事件卡收起、摘要可见",
              not vp.event_cards[0].expanded and vp.event_cards[0].mini.isVisible(), "")

        vp.btn_add_event.click(); app.processEvents()
        check("「＋ 添加事件」：给当前整合事件追加第 2 张事件卡并展开聚焦",
              len(vp.event_cards) == 2 and vp.event_cards[1].expanded
              and vp.event_cards[1].ed_name is not None
              and "已给整合事件「新组A」添加事件 #2" in vp.status1.text(),
              vp.status1.text()[:80])
        c2 = vp.event_cards[1]
        c2.ed_name.setText("VehicleUiBike"); app.processEvents()
        c2.veh_rows[0]["combo"].setEditText("Hatchback02"); app.processEvents()
        c2.sp_nominal.setValue(3); c2.sp_min.setValue(1); c2.sp_max.setValue(3); app.processEvents()
        check("第 1 步摘要：同一整合事件 2 个事件", "事件 2 个" in vp.summary1.text(), vp.summary1.text())

        c2.ed_name.setText("VehicleUiVan"); app.processEvents()
        asked.clear()
        vp.btn_save_events.click(); app.processEvents()
        check("同一整合事件里事件名重复 → 拦下不写盘、不弹确认",
              not asked and "重复了" in vp.status1.text(), vp.status1.text())
        c2.ed_name.setText("VehicleUiBike"); app.processEvents()

        asked.clear()
        vp.btn_save_events.click(); app.processEvents()
        man2 = VE.load_manifest(m)
        ev_txt = ev_file.read_text(encoding="utf-8")
        check("保存 2 个事件：同组一起写入托管事件文件、登记同一整合事件（成员 2 个）",
              len(asked) == 1 and ev_txt.count('name="VehicleUiVan"') == 1
              and ev_txt.count('name="VehicleUiBike"') == 1
              and len(man2["bundles"]) == 1 and man2["bundles"][0]["name"] == "新组A"
              and man2["bundles"][0]["events"] == ["VehicleUiVan", "VehicleUiBike"],
              str(man2["bundles"]))
        check("保存后仍选中整合事件「新组A」：第 1 步 2 张事件卡折叠、切到配件页",
              vp._active is not None and vp._active.name == "新组A"
              and vp.tabs.current_index() == 1
              and len(vp.event_cards) == 2
              and all(not cc.expanded for cc in vp.event_cards)
              and vp.event_list.count() == 1, f"tab={vp.tabs.current_index()}")

        vp.tabs.set_current(0); app.processEvents()
        vp.btn_evt_expand_all.click(); app.processEvents()
        exp_all = all(cc.expanded and cc.body is not None for cc in vp.event_cards)
        vp.btn_evt_collapse_all.click(); app.processEvents()
        col_all = all(not cc.expanded and cc.mini.isVisible() for cc in vp.event_cards)
        check("第 1 步「全部折叠 / 展开全部」：全部事件卡收起 / 展开", exp_all and col_all, f"{exp_all}/{col_all}")

        vp.btn_add_event.click(); app.processEvents()
        c3 = vp.event_cards[2]
        c3.ed_name.setText("VehicleUiTemp"); app.processEvents()
        c3.btn_del.click(); app.processEvents()
        check("「移除事件」：还没写入的事件卡从整合事件移除（不写盘）",
              len(vp.event_cards) == 2 and vp.event_list.item(0).text() == "新组A"
              and ev_file.read_text(encoding="utf-8") == ev_txt, str(len(vp.event_cards)))

        # ---- 第 2 步：配件概率（整合事件全部事件的载具） ----
        vp.tabs.set_current(1); app.processEvents()
        vp.btn_read_vehicles.click(); app.processEvents()
        by_cls = {c.cls: c for c in vp.veh_cards}
        same_cards = list(vp.veh_cards)
        check("第 2 步读取事件载具：整合事件里 2 个事件的载具合并去重（CivilianSedan / Hatchback02）",
              set(by_cls) == {"CivilianSedan", "Hatchback02"}
              and by_cls["CivilianSedan"].editable and by_cls["CivilianSedan"].status == "other"
              and by_cls["CivilianSedan"].tag.text() == "已有配置"
              and len(by_cls["CivilianSedan"].raw_rows()) >= 1
              and by_cls["Hatchback02"].editable and by_cls["Hatchback02"].status == "missing"
              and by_cls["Hatchback02"].tag.text() == "缺配件"
              and "整合事件「新组A」：2 个事件 · 2 辆载具" in vp.veh_read_info.text()
              and "已有配置" in vp.btn_read_vehicles.toolTip(), vp.veh_read_info.text())
        vp.set_context(m); app.processEvents()
        check("同一地图再次进入（磁盘没变）：不整页重读重建，已有卡片原样保留",
              vp.veh_cards == same_cards and vp.event_list.count() == 1
              and vp.tabs.current_index() == 1, f"count={vp.event_list.count()}")
        card = by_cls["Hatchback02"]
        check("配件卡片默认折叠：箭头 ▸、摘要可见、配件行控件尚未创建（懒构建）",
              not card.expanded and card.btn_toggle.text() == "▸" and card.mini.isVisible()
              and card.body is None and card.btn_add_row is None and card.att_rows == [],
              f"expanded={card.expanded} mini={card.mini.text()}")
        vp.btn_expand_all.click(); app.processEvents()
        open_all = all(c.expanded and c.body is not None and c.body.isVisible()
                       and c.btn_toggle.text() == "▾" and len(c.att_rows) >= 1
                       for c in vp.veh_cards)
        vp.btn_collapse_all.click(); app.processEvents()
        closed_all = all(not c.expanded and c.btn_toggle.text() == "▸"
                         and not c.body.isVisible() and c.mini.isVisible()
                         for c in vp.veh_cards)
        check("「展开全部」展开全部载具并建好配件行；「全部折叠」全部收起（标题行显示配件摘要）",
              vp.btn_collapse_all.text() == "全部折叠" and vp.btn_expand_all.text() == "展开全部"
              and open_all and closed_all,
              f"open={open_all} closed={closed_all}")
        card.lbl_name.clicked.emit(); app.processEvents()
        unfolded = (card.expanded and card.btn_toggle.text() == "▾" and card.body is not None
                    and card.body.isVisible() and not card.mini.isVisible()
                    and len(card.att_rows) == 1 and card.btn_add_row is not None)
        card.btn_toggle.click(); app.processEvents()
        folded = (not card.expanded and card.btn_toggle.text() == "▸"
                  and not card.body.isVisible() and card.mini.isVisible())
        card.btn_toggle.click(); app.processEvents()
        check("配件卡片：点载具名展开 / 点箭头折叠（标题行显示配件摘要）/ 再展开",
              unfolded and folded and card.expanded and card.body.isVisible(),
              f"unfolded={unfolded} folded={folded} mini={card.mini.text()}")
        item_combo = card.att_rows[0]["item"]
        item_combo.setFocus(); app.processEvents()
        check("建议下拉：共享建议模型，聚焦时才绑定（不每行复制几百项）",
              item_combo._bound and item_combo.model() is vp._att_model
              and item_combo.count() == len(vp._att_suggestions)
              and item_combo.currentText() == "",
              f"bound={item_combo._bound} count={item_combo.count()} text={item_combo.currentText()!r}")
        card.att_rows[0]["item"].setEditText("Wheel")
        card.att_rows[0]["chance"].setValue(100); card.att_rows[0]["count"].setValue(4)
        card.btn_add_row.click(); app.processEvents()
        card.att_rows[1]["item"].setEditText("CarBattery")
        card.att_rows[1]["chance"].setValue(50); card.att_rows[1]["count"].setValue(1)
        app.processEvents()
        asked.clear()
        vp.btn_save_attach.click(); app.processEvents()
        sp_file = m / "MOD_spawnabletypes" / "BM_vehicle_attachments.xml"
        sp_txt = sp_file.read_text(encoding="utf-8") if sp_file.is_file() else ""
        check("保存配件：写入托管配件文件 + 登记 CE + 自动切到坐标页签",
              len(asked) == 1 and sp_file.is_file()
              and '<type name="Hatchback02">' in sp_txt
              and sp_txt.count('<item name="Wheel" chance="1" />') == 4
              and '<item name="CarBattery" chance="0.5" />' in sp_txt
              and sp_txt.count('<type name="Hatchback02">') == 1
              and "CivilianSedan" not in sp_txt,
              "")
        check("配件保存后：CE 登记、切到坐标页、头部状态已写入配件",
              'name="BM_vehicle_attachments.xml"' in (m / "cfgeconomycore.xml").read_text(encoding="utf-8")
              and vp.tabs.current_index() == 2 and vp.head_val.text() == "✓ 已写入配件",
              f"tab={vp.tabs.current_index()} head={vp.head_val.text()}")

        # ---- 已有配置的载具也能改：CivilianSedan 来自 cfgspawnabletypes.xml → 原地更新原文件 ----
        fresh = {c.cls: c for c in vp.veh_cards}
        cs = fresh["CivilianSedan"]
        cs.set_expanded(True); app.processEvents()
        cs.btn_add_row.click(); app.processEvents()
        cs.att_rows[-1]["item"].setEditText("TestModPart")
        cs.att_rows[-1]["chance"].setValue(50); cs.att_rows[-1]["count"].setValue(2)
        app.processEvents()
        cfg_before = (m / "cfgspawnabletypes.xml").read_text(encoding="utf-8")
        asked.clear()
        vp.btn_save_attach.click(); app.processEvents()
        cfg_after = (m / "cfgspawnabletypes.xml").read_text(encoding="utf-8")
        cs_rows_after = VE.parse_spawn_types(cfg_after)["CivilianSedan"]
        sp_txt2 = sp_file.read_text(encoding="utf-8")
        check("已有配置载具改配件：就地更新 cfgspawnabletypes.xml（自动备份、其它 type 保留），托管文件不重复",
              len(asked) == 1 and "cfgspawnabletypes.xml" in asked[0][1]
              and cfg_after != cfg_before
              and any((r.item, int(round(r.chance)), r.count) == ("TestModPart", 50, 2) for r in cs_rows_after)
              and cfg_after.count("<type ") == cfg_before.count("<type ")
              and any(m.glob("cfgspawnabletypes.xml.bak_*"))
              and "TestModPart" not in sp_txt2 and sp_txt2.count("<type ") == 1
              and vp.tabs.current_index() == 2 and vp.head_val.text() == "✓ 已写入配件",
              f"rows={[(r.item, r.chance, r.count) for r in cs_rows_after][-3:]} tab={vp.tabs.current_index()}")

        # ---- 第 3 步：生成坐标（整合事件里每个事件一张坐标卡） ----
        vp.btn_read_events.click(); app.processEvents()
        ccs = {c.name: c for c in vp.coord_cards}
        check("第 3 步读取坐标：整合事件里 2 个事件各一张坐标卡（都缺坐标 → 展开空白行）",
              [c.name for c in vp.coord_cards] == ["VehicleUiVan", "VehicleUiBike"]
              and all(c.expanded and c.valid_count() == 0 for c in vp.coord_cards)
              and "整合事件「新组A」：2 个事件 · 缺坐标 2 个（已填 0 个）" in vp.pos_read_info.text()
              and "2 个事件 · 已填坐标 0 个 · 还缺坐标 2 个" in vp.summary3.text(),
              vp.pos_read_info.text())
        check("第 3 步「复制追加到」下拉读取后即同步当前事件",
              vp.cmb_target.findData("VehicleUiVan") >= 0
              and vp.cmb_target.findData("VehicleUiBike") >= 0
              and vp.cmb_target.currentText().startswith("VehicleUiVan（"),
              str([vp.cmb_target.itemData(i) for i in range(vp.cmb_target.count())]))
        van = ccs["VehicleUiVan"]
        vp.cmb_copy.setCurrentIndex(vp.cmb_copy.findData("VehicleCivilianSedan"))
        vp.cmb_target.setCurrentIndex(vp.cmb_target.findData("VehicleUiVan"))
        app.processEvents()
        vp.btn_copy_to.click(); app.processEvents()
        check("从已有坐标组复制追加：55 个点进当前事件、原坐标组不动",
              van.valid_count() == 55 and len(vp._coord_groups.get("VehicleCivilianSedan", [])) == 55
              and "已把「VehicleCivilianSedan」的 55 个坐标追加到「VehicleUiVan」" in vp.status3.text(),
              f"valid={van.valid_count()} | {vp.status3.text()[:90]}")
        for row in list(van.pos_rows):
            van._remove_pos_row(row)
        van.add_pos_row()
        van.refresh_tag(); van.changed.emit(); app.processEvents()
        check("清掉复制来的坐标后回到缺坐标状态",
              van.valid_count() == 0 and "缺坐标" in van.tag.text()
              and "还缺坐标 2 个" in vp.summary3.text(), vp.summary3.text())
        van.paste_edit.setPlainText('1.5 2.5\n3,4,5\n<pos x="5" z="6" a="7" />\n坏行\n')
        van._paste_apply(); app.processEvents()
        got = van.raw_rows()
        check("批量粘贴：追加 3 个坐标、坏行跳过并提示行号、摘要联动",
              got == [("1.5", "2.5", ""), ("3", "4", "5"), ("5", "6", "7")]
              and "第 4 行" in vp.status3.text() and van.valid_count() == 3
              and "已填坐标 3 个 · 还缺坐标 1 个" in vp.summary3.text(),
              f"{got} | {vp.status3.text()}")
        bike = ccs["VehicleUiBike"]
        bike.add_pos_row("1", "2", "")
        bike.refresh_tag(); bike.changed.emit(); app.processEvents()
        asked.clear()
        vp.btn_save_coords.click(); app.processEvents()
        groups = VE.parse_coord_groups((m / "cfgeventspawns.xml").read_text(encoding="utf-8"))
        check("保存坐标：整合事件里 2 个事件的坐标合并写进 cfgeventspawns.xml + 备份",
              len(asked) == 1 and "cfgeventspawns.xml" in asked[0][1]
              and "写入 2 个事件的坐标" in asked[0][1]
              and [(p.x, p.z, p.a) for p in groups.get("VehicleUiVan", [])]
              == [("1.5", "2.5", "0"), ("3", "4", "5"), ("5", "6", "7")]
              and [(p.x, p.z, p.a) for p in groups.get("VehicleUiBike", [])] == [("1", "2", "0")]
              and len(groups.get("VehicleCivilianSedan", [])) == 55
              and any(m.glob("cfgeventspawns.xml.bak_*"))
              and vp.head_val.text() == "✓ 已写入坐标", vp.status3.text()[:80])
        it0 = vp.event_list.item(0)
        check("坐标保存后：整合事件「新组A」完整（黄 → 正文色），悬停提示 状态：完整",
              it0.text() == "新组A"
              and it0.foreground().color().name().lower() == QColor(T.TEXT).name().lower()
              and "状态：完整" in it0.toolTip(),
              it0.toolTip().replace("\n", " | "))
        check("坐标保存后重读仍停在同一个整合事件（2 张坐标卡都已有坐标）",
              [c.name for c in vp.coord_cards] == ["VehicleUiVan", "VehicleUiBike"]
              and all(c.valid_count() > 0 for c in vp.coord_cards)
              and "还缺坐标 0 个" in vp.summary3.text(), vp.summary3.text())

        # ---- 双击整合事件行 ----
        vp.tabs.set_current(2); app.processEvents()
        vp.event_list.itemDoubleClicked.emit(vp.event_list.item(0)); app.processEvents()
        check("双击整合事件行 → 切回第 1 步并在状态里给出该组三份文件状态",
              vp.tabs.current_index() == 0
              and "整合事件「新组A」" in vp.status1.text()
              and "MOD_events/BM_vehicle_events.xml" in vp.status1.text()
              and "含 2 个事件" in vp.status1.text() and "完整" in vp.status1.text(),
              vp.status1.text())
        tip0 = vp.event_list.item(0).toolTip()
        check("事件表行悬停提示：组名 / 成员事件 / 事件文件 / 状态 / 双击说明",
              all(x in tip0 for x in ("整合事件「新组A」", "含 2 个事件", "VehicleUiVan", "VehicleUiBike",
                                      "状态：完整", "双击")),
              tip0.replace("\n", " | "))

        # ---- 关联：选文件弹窗（先填组名再选文件） ----
        ld = _LinkFilesDialog(vp, m)
        ld.btn_next.click(); app.processEvents()
        check("关联弹窗：没填组名 → 红字提示先填整合事件名称、不关闭",
              "先填整合事件名称" in ld.err.text() and ld.result() != 1, ld.err.text())
        ld.ed_name.setText("关联组")
        ld.btn_next.click(); app.processEvents()
        check("关联弹窗：填了组名但一个文件都没选 → 红字提示、不关闭",
              "至少选择 1 个文件" in ld.err.text() and ld.result() != 1, ld.err.text())
        ld.ed_events.setText(str(fx / "nope.xml")); ld.btn_next.click(); app.processEvents()
        check("关联弹窗：文件不存在 → 指出是哪一行、不关闭",
              "事件文件不存在" in ld.err.text() and ld.result() != 1, ld.err.text())
        ld.ed_events.setText("")
        (m / "source_coords.xml").write_text(CO_SRC, encoding="utf-8")
        ld.ed_coords.setText("source_coords.xml"); ld.btn_next.click(); app.processEvents()
        check("关联弹窗：可只选 1 个文件（相对地图目录解析）→ 通过并收集组名 + paths",
              ld.result() == 1 and ld.bundle_name == "关联组"
              and ld.paths == {"coords": str(m / "source_coords.xml")},
              f"{ld.result()} {ld.bundle_name} {ld.paths}")
        (m / "source_coords.xml").unlink()

        # ---- 关联：事件 + 坐标 + 配件一起载入（先起组名；只在内存，保存才写盘） ----
        src_ev = fx / "linked_events.xml"
        src_ev.write_text(EV_SRC, encoding="utf-8")
        src_co = fx / "linked_coords.xml"
        src_co.write_text(CO_SRC, encoding="utf-8")
        src_sp = fx / "linked_spawn.xml"
        src_sp.write_text(
            "<spawnabletypes>\n"
            '\t<type name="Hatchback02">\n'
            '\t\t<attachments chance="1">\n'
            '\t\t\t<item name="Wheel" chance="1" />\n'
            "\t\t</attachments>\n"
            "\t</type>\n"
            "</spawnabletypes>\n", encoding="utf-8")
        vp._choose_new_mode = lambda: "link"  # type: ignore[assignment]
        vp._ask_link_files = lambda: {"bundle_name": "", "paths": {"events": str(src_ev)}}  # type: ignore[assignment]
        vp.btn_new_event.click(); app.processEvents()
        check("关联没给组名 → 拦下不载入（不新增行）",
              "必须先给整合事件起组名" in vp.status1.text() and vp.event_list.count() == 1,
              vp.status1.text()[:80])

        vp._ask_link_files = lambda: {  # type: ignore[assignment]
            "bundle_name": "关联组",
            "paths": {"events": str(src_ev), "coords": str(src_co), "spawn": str(src_sp)}}
        ev_before = ev_file.read_bytes()
        vp.btn_new_event.click(); app.processEvents()
        row_texts = [vp.event_list.item(i).text() for i in range(vp.event_list.count())]
        check("关联载入：先起组名「关联组」→ 草稿整合事件一行（灰色），里面 2 个事件进卡片（动物事件跳过）",
              row_texts == ["关联组", "新组A"]
              and vp.event_list.item(0).foreground().color().name().lower()
              == QColor(T.TEXT_DIM).name().lower()
              and "草稿整合事件「关联组」" in vp.event_list.item(0).toolTip()
              and len(vp.event_cards) == 2
              and all(not cc.expanded for cc in vp.event_cards)
              and vp.tabs.current_index() == 0,
              str(row_texts))
        check("关联载入后：选中草稿整合事件、状态说明已载入未写盘（事件 2 个 / 坐标 1 组 / 配件概率 1 类）",
              vp._active is not None and vp._active.name == "关联组"
              and "已关联载入整合事件「关联组」（还没写入磁盘）：事件 2 个（跳过非载具事件 1 个）、坐标 1 组、配件概率 1 类载具"
              in vp.status1.text()
              and set(vp._import_coords) == {"VehicleApiOne"}
              and "Hatchback02" in (vp._import_pool or {})
              and ev_file.read_bytes() == ev_before, vp.status1.text()[:150])
        c = vp.event_cards[0]
        c.set_expanded(True); app.processEvents()
        check("关联导入的事件卡展开后回填事件定义（nominal / min / max + 载具）",
              c.ed_name.text() == "VehicleApiOne" and c.sp_nominal.value() == 5
              and c.sp_min.value() == 2 and c.sp_max.value() == 6
              and [(r["combo"].currentText(), r["min"].value(), r["max"].value()) for r in c.veh_rows]
              == [("CivilianSedan", 1, 2)],
              str([(r["combo"].currentText(), r["min"].value(), r["max"].value()) for r in c.veh_rows]))

        # 保存第 1 步 → 托管文件追加，不覆盖 VehicleUiVan / VehicleUiBike；自动到第 2 步
        asked.clear()
        vp.btn_save_events.click(); app.processEvents()
        ev_txt2 = ev_file.read_text(encoding="utf-8")
        man3 = VE.load_manifest(m)
        check("关联组保存：事件写进托管文件（与 新组A 的 2 个事件并存）+ 内部索引新增组「关联组」+ 自动到配件页",
              len(asked) == 1 and ev_txt2.count('name="VehicleApiOne"') == 1
              and ev_txt2.count('name="VehicleApiTwo"') == 1
              and 'name="VehicleUiVan"' in ev_txt2 and 'name="VehicleUiBike"' in ev_txt2
              and [b.get("name") for b in man3["bundles"]] == ["新组A", "关联组"]
              and man3["bundles"][1]["events"] == ["VehicleApiOne", "VehicleApiTwo"]
              and vp.tabs.current_index() == 1
              and vp._active is not None and vp._active.name == "关联组",
              f"active={vp._active.name if vp._active else None} tab={vp.tabs.current_index()}")

        # 第 3 步：关联载入的坐标（还没写盘），同组另一个事件缺坐标
        vp.tabs.set_current(2); app.processEvents()
        vp.btn_read_events.click(); app.processEvents()
        cc1 = next((x for x in vp.coord_cards if x.name == "VehicleApiOne"), None)
        cc2 = next((x for x in vp.coord_cards if x.name == "VehicleApiTwo"), None)
        check("关联载入的坐标进第 3 步（标待写入标记），同组另一个事件缺坐标",
              cc1 is not None and cc2 is not None and cc1.valid_count() == 1 and cc2.valid_count() == 0
              and "整合事件「关联组」：2 个事件 · 缺坐标 1 个（已填 1 个）" in vp.pos_read_info.text()
              and "（含关联载入，待写入）" in vp.summary3.text()
              and "已填坐标 1 个" in vp.summary3.text(), vp.pos_read_info.text())
        asked.clear()
        vp.btn_save_coords.click(); app.processEvents()
        groups2 = VE.parse_coord_groups((m / "cfgeventspawns.xml").read_text(encoding="utf-8"))
        check("保存关联坐标：合并写进 cfgeventspawns.xml（同名分组就位），其它分组保留，载入坐标清掉",
              len(asked) == 1
              and [(p.x, p.z, p.a) for p in groups2.get("VehicleApiOne", [])] == [("10", "20", "30")]
              and "VehicleApiNoDef" not in groups2
              and len(groups2.get("VehicleUiVan", [])) == 3
              and len(groups2.get("VehicleCivilianSedan", [])) == 55
              and not vp._import_coords, f"{sorted(vp._import_coords)} {len(groups2)}")

        # ---- 只选配件概率文件：起组名 → 草稿整合事件里的空白事件卡等用户填 ----
        vp._ask_link_files = lambda: {"bundle_name": "配件组", "paths": {"spawn": str(src_sp)}}  # type: ignore[assignment]
        vp.btn_new_event.click(); app.processEvents()
        rows_sp = [vp.event_list.item(i).text() for i in range(vp.event_list.count())]
        check("只选配件概率表（起组名「配件组」）→ 草稿整合事件含 1 张空白事件卡，等用户填事件名 / 载具",
              rows_sp == ["配件组", "新组A", "关联组"]
              and vp._active is not None and vp._active.name == "配件组"
              and vp.tabs.current_index() == 0 and len(vp.event_cards) == 1
              and "第 1 步给这个事件起个名字并添加载具" in vp.status1.text(),
              f"{rows_sp} | {vp.status1.text()[:100]}")
        c = vp.event_cards[0]
        c.set_expanded(True); c.ed_name.setText("VehicleSpawnOnly"); app.processEvents()
        check("草稿整合事件里事件改名 → 行仍是组名「配件组」（灰色），摘要事件 1 个",
              vp.event_list.item(0).text() == "配件组"
              and vp.event_list.item(0).foreground().color().name().lower() == QColor(T.TEXT_DIM).name().lower()
              and "事件 1 个" in vp.summary1.text(), vp.summary1.text())
        asked.clear()
        vp.btn_delete_event.click(); app.processEvents()
        after = [vp.event_list.item(i).text() for i in range(vp.event_list.count())]
        check("删除草稿整合事件：整行直接移除、不弹确认、不动磁盘文件",
              not asked and after == ["新组A", "关联组"]
              and "已移除草稿整合事件「配件组」" in vp.status1.text()
              and ev_file.read_text(encoding="utf-8") == ev_txt2,
              str(after))

        # ---- 只选坐标文件：起组名 → 坐标分组名进草稿整合事件做成事件卡 ----
        vp._ask_link_files = lambda: {"bundle_name": "坐标组", "paths": {"coords": str(src_co)}}  # type: ignore[assignment]
        vp.btn_new_event.click(); app.processEvents()
        rows_c = [vp.event_list.item(i).text() for i in range(vp.event_list.count())]
        check("只选坐标文件（起组名「坐标组」）→ 分组名进草稿整合事件成 2 张事件卡，排除 Static*/Animal*",
              rows_c == ["坐标组", "新组A", "关联组"] and len(vp.event_cards) == 2
              and set(vp._import_coords) == {"VehicleApiOne", "VehicleApiNoDef"}
              and "已关联载入整合事件「坐标组」（还没写入磁盘）：坐标 2 组" in vp.status1.text()
              and "第 1 步给这个整合事件里的事件填好载具与数量并保存" in vp.status1.text(),
              str(rows_c))
        check("坐标文件带出的草稿事件卡片是空的（等用户填事件内容），未写任何文件",
              all(not v.cls for v in vp.event_cards[0].to_draft().vehicles)
              and vp.event_cards[0].to_draft().name == "VehicleApiOne"
              and ev_file.read_text(encoding="utf-8") == ev_txt2, "")
        vp.tabs.set_current(2); app.processEvents()
        vp.btn_read_events.click(); app.processEvents()
        check("坐标组草稿的第 3 步：2 个事件卡显示关联载入的坐标（1 个点，待写入）",
              [x.name for x in vp.coord_cards] == ["VehicleApiOne", "VehicleApiNoDef"]
              and all(x.valid_count() == 1 for x in vp.coord_cards)
              and all(any("关联载入的坐标（待写入 cfgeventspawns.xml）" in l.text()
                          for l in x.findChildren(QLabel)) for x in vp.coord_cards)
              and "2 个事件都有坐标" in vp.pos_read_info.text(),
              vp.pos_read_info.text())
        vp.tabs.set_current(0); app.processEvents()
        vp.btn_delete_event.click(); app.processEvents()
        check("删除草稿整合事件「坐标组」：关联载入的坐标一起清掉（不写盘）",
              not vp._import_coords
              and [vp.event_list.item(i).text() for i in range(vp.event_list.count())] == ["新组A", "关联组"],
              str(sorted(vp._import_coords)))

        # ---- 删除已保存整合事件：剪它的全部事件块 + 剪同名坐标分组 + 索引移除该组，不删配件 ----
        idx_rel = next(i for i in range(vp.event_list.count())
                       if vp.event_list.item(i).text() == "关联组")
        vp.event_list.setCurrentRow(idx_rel); app.processEvents()
        check("选中已保存整合事件「关联组」", vp._active is not None and vp._active.name == "关联组",
              vp._active.name if vp._active else "None")
        asked.clear()
        vp.btn_delete_event.click(); app.processEvents()
        final_texts = [vp.event_list.item(i).text() for i in range(vp.event_list.count())]
        ev_txt3 = ev_file.read_text(encoding="utf-8")
        grp3 = VE.parse_coord_groups((m / "cfgeventspawns.xml").read_text(encoding="utf-8"))
        man4 = VE.load_manifest(m)
        check("删除已保存整合事件：确认框写明剪 2 个事件 + 剪坐标 + 移除内部索引 + 不删配件",
              len(asked) == 1
              and "将删除整合事件「关联组」" in asked[0][1]
              and "从事件文件里剪掉它的 2 个事件" in asked[0][1]
              and "cfgeventspawns.xml 里剪掉同名坐标分组" in asked[0][1]
              and "BM_vehicle_events.json" in asked[0][1] and "不删" in asked[0][1],
              asked[0][1][:160] if asked else "未弹")
        check("删除后：整行没了、2 个事件从托管事件文件剪掉（新组A 的事件保留）、坐标分组剪掉、索引只剩新组A、配件不删",
              final_texts == ["新组A"]
              and "VehicleApiOne" not in ev_txt3 and "VehicleApiTwo" not in ev_txt3
              and 'name="VehicleUiVan"' in ev_txt3 and 'name="VehicleUiBike"' in ev_txt3
              and "VehicleApiOne" not in grp3 and len(grp3.get("VehicleUiVan", [])) == 3
              and [b.get("name") for b in man4["bundles"]] == ["新组A"]
              and '<type name="Hatchback02">' in sp_file.read_text(encoding="utf-8"),
              f"{final_texts} | {[b.get('name') for b in man4['bundles']]}")

        # ---- 未绑定地图 / 缺文件 ----
        vp2 = VehicleEventPage()
        vp2.set_context(None); app.processEvents()
        check("未绑定地图：头标「未绑定地图」/ 写入按钮禁用 / 提示先绑定",
              vp2.head_val.text() == "未绑定地图"
              and not vp2.btn_save_events.isEnabled()
              and not vp2.btn_save_attach.isEnabled()
              and not vp2.btn_save_coords.isEnabled()
              and "还没有地图配置目录" in vp2.status1.text(),
              vp2.status1.text()[:60])
        fx_b = Path(tempfile.mkdtemp(prefix="dayz_veh_nodb_"))
        try:
            mb = fx_b / "mpmissions" / "dayzOffline.chernarusplus"
            mb.mkdir(parents=True)
            vp2.set_context(mb); app.processEvents()
            check("有地图目录但缺 db/events.xml：头标「缺少文件」、按钮禁用、提示缺什么",
                  vp2.head_val.text() == "缺少文件"
                  and not vp2.btn_save_events.isEnabled()
                  and "缺少 db/events.xml" in vp2.status1.text(),
                  vp2.status1.text()[:100])
        finally:
            shutil.rmtree(fx_b, ignore_errors=True)
        vp2.deleteLater()

        # ---- 接入：地图配置 → 载具事件 ----
        print("== 9) 地图配置页接入 ==")
        from app.map_cfg_page import MapCfgPage  # noqa: E402
        fx6 = Path(tempfile.mkdtemp(prefix="dayz_veh_cfg_"))
        try:
            srv = fx6 / "server"
            mission6 = srv / "mpmissions" / "dayzOffline.chernarusplus"
            fill_mission(mission6)
            (srv / "serverDZ.cfg").write_text(
                'class Missions\n{\n    class DayZ\n    {\n'
                '        template = "dayzOffline.chernarusplus";\n    };\n};\n', encoding="utf-8")
            ws = SimpleNamespace(
                profiles_dir=srv / "A_Profiles", missions_dir=srv / "mpmissions",
                server_root=srv, cfg_path=srv / "serverDZ.cfg", mods_dir=srv / "A_Mods")
            win = SimpleNamespace(ws=ws, settings=None, data_dir=fx6 / "data",
                                  log=lambda *a, **k: None)
            page = MapCfgPage(win)
            page.resize(1240, 880)
            page.bind(ws)
            page.show(); app.processEvents()
            inner = page.inner
            names = [inner.list.item(i).text() for i in range(inner.list.count())]
            check("功能列表七项：安装经济核心文件 / ▸ types 编辑 / globals 编辑 / 载具事件 / 动物事件 / 丧尸事件 / EXP 安装",
                  names == ["安装经济核心文件", "▸ types 编辑", "globals 编辑", "载具事件", "动物事件", "丧尸事件", "EXP 安装"], str(names))
            inner.list.setCurrentRow(3); app.processEvents()
            vmode = inner.vehicle_page
            check("选中「载具事件」→ 载具事件表 + 三页签、标题/提示正确、无关控件隐藏",
                  inner.is_vehicle_item() and inner.stack.currentWidget() is vmode
                  and isinstance(vmode, VehicleEventPage)
                  and inner.p_detail.hint_label.text() == "载具事件 · 新建（事件 → 配件 → 坐标）"
                  and inner.modes.isHidden() and inner.btn_save.isHidden()
                  and inner.doc_state.isHidden() and inner.ce_toolbar.isHidden()
                  and inner.search_bar.isHidden(), inner.p_detail.hint_label.text())
            check("切换后已绑定当前地图、事件表与三页签就绪（路径条嵌在配置详情标题栏一行）",
                  vmode._mission == mission6 and vmode.head_val.text() == "就绪"
                  and [vmode.tabs.buttons[i].text() for i in range(len(vmode.tabs.buttons))]
                  == ["载具事件", "载具携带配件概率", "载具生成坐标"]
                  and vmode.table_frame.parent() is vmode,
                  f"{vmode._mission} | {vmode.head_val.text()}")
        finally:
            shutil.rmtree(fx6, ignore_errors=True)
    finally:
        QMessageBox.question = orig_q
        shutil.rmtree(fx, ignore_errors=True)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(T.build_qss())
    test_logic(app)
    test_table_api(app)
    test_ui(app)
    fails = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n共 {len(RESULTS)} 项，失败 {len(fails)} 项")
    for n in fails:
        print("  [FAIL] " + n)
    print("ALL PASS" if not fails else "FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
