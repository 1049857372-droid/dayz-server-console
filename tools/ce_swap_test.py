#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CE 随预设切换（备份到 MOD_types/_ce_backups/<预设>，切回自动重挂）自检。"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import ce_swap  # noqa: E402
from app.ce_doc import CeDoc  # noqa: E402

ok_n = 0
bad_n = 0


def check(cond, msg=""):
    global ok_n, bad_n
    if cond:
        ok_n += 1
        print(f"[OK] {msg}")
    else:
        bad_n += 1
        print(f"[FAIL] {msg}")


BASE_CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
<economycore>
\t<classes>
\t\t<rootclass name="DefaultWeapon" />
\t</classes>
\t<defaults>
\t\t<default name="dyn_radius" value="30" />
\t</defaults>
</economycore>
"""


def add_ce_block(core_path: Path, folder: str, file_name: str, ftype: str) -> None:
    doc = CeDoc(core_path.read_text(encoding="utf-8"))
    doc.add_file(folder, file_name, ftype)
    core_path.write_bytes(doc.render().encode("utf-8"))


def blocks_of(core_path: Path) -> list[str]:
    return CeDoc(core_path.read_text(encoding="utf-8")).folders()


def blocks_of_like(text: str) -> list[str]:
    return CeDoc(text).folders()


def all_files_under(d: Path) -> list[str]:
    if not d.is_dir():
        return []
    return sorted(str(p.relative_to(d)).replace("\\", "/") for p in d.rglob("*") if p.is_file())


tmp = Path(tempfile.mkdtemp(prefix="dzc_ceswap_"))
try:
    mission = tmp / "dayzOffline.chernarusplus"
    mission.mkdir(parents=True)
    core = mission / "cfgeconomycore.xml"
    core.write_text(BASE_CORE, encoding="utf-8")

    # ---- 1) 预设A 的 CE：types + 子目录 + spawnabletypes ----
    (mission / "MOD_types").mkdir()
    (mission / "MOD_types" / "types_a.xml").write_text("<types><type name=\"AKM\"/></types>", encoding="utf-8")
    (mission / "MOD_types" / "sub").mkdir()
    (mission / "MOD_types" / "sub" / "extra.xml").write_text("<types><type name=\"M4\"/></types>", encoding="utf-8")
    (mission / "MOD_spawnabletypes").mkdir()
    (mission / "MOD_spawnabletypes" / "spawn_a.xml").write_text("<spawnabletypes/>", encoding="utf-8")
    add_ce_block(core, "MOD_types", "types_a.xml", "types")
    add_ce_block(core, "MOD_spawnabletypes", "spawn_a.xml", "spawnabletypes")

    a_types = (mission / "MOD_types" / "types_a.xml").read_bytes()
    a_extra = (mission / "MOD_types" / "sub" / "extra.xml").read_bytes()
    a_spawn = (mission / "MOD_spawnabletypes" / "spawn_a.xml").read_bytes()
    a_core = core.read_bytes()

    # ---- 2) 切到预设B（无备份，首次）→ 备份A + 清空 + B保持空 ----
    rep = ce_swap.switch_ce(mission, "预设B", fallback_from="预设A")
    check(rep.changed and rep.backed_up == "预设A", f"切走时备份预设A ({rep.backed_up})")
    check(rep.backup_files == 3, f"A 备份 3 个文件 ({rep.backup_files})")
    root = ce_swap.backup_root(mission)
    check(str(root).replace("\\", "/").endswith("MOD_types/_ce_backups"), f"备份根在 MOD_types 内 ({root})")
    snap_a = ce_swap.find_snapshot(mission, "预设A")
    check(snap_a is not None and (snap_a / "manifest.json").is_file(), "生成 预设A/manifest.json")
    check((snap_a / "cfgeconomycore.xml").read_bytes() == a_core, "备份保留原 cfgeconomycore.xml")
    check((snap_a / "folders" / "MOD_types" / "types_a.xml").read_bytes() == a_types
          and (snap_a / "folders" / "MOD_types" / "sub" / "extra.xml").read_bytes() == a_extra
          and (snap_a / "folders" / "MOD_spawnabletypes" / "spawn_a.xml").read_bytes() == a_spawn,
          "备份保留全部 CE 文件（含子目录）")
    check(all_files_under(mission / "MOD_spawnabletypes") == [], "切走后 MOD_spawnabletypes 已清空")
    check(blocks_of(core) == [], f"cfgeconomycore.xml 已移除 <ce> 登记 ({blocks_of(core)})")
    core_after_clear = core.read_text(encoding="utf-8")
    check("DefaultWeapon" in core_after_clear and "dyn_radius" in core_after_clear,
          "清空只去 <ce>，保留 classes/defaults 骨架")
    check(ce_swap.read_state(mission).get("owner") == "预设B", "状态文件记录当前归属 预设B")
    check(rep.restored == "", "预设B 首次没有备份 → 不重挂")
    check(len([p for p in (mission / "MOD_types").iterdir() if p.is_file()]) == 0, "MOD_types 活跃文件已清空")

    # ---- 3) 给预设B 装一套 CE ----
    (mission / "MOD_types" / "types_b.xml").write_text("<types><type name=\"BK18\"/></types>", encoding="utf-8")
    add_ce_block(core, "MOD_types", "types_b.xml", "types")

    # ---- 4) 切回预设A → B 备份，A 从备份重挂 ----
    rep = ce_swap.switch_ce(mission, "预设A")
    check(rep.backed_up == "预设B" and rep.backup_files == 1, f"切走时备份预设B ({rep.backed_up}, {rep.backup_files})")
    check(rep.cleared_files == 1 and rep.cleared_blocks == 1,
          f"清空 B 的 CE（文件 {rep.cleared_files} / 登记 {rep.cleared_blocks}）")
    check(rep.restored == "预设A" and rep.restored_files == 3 and rep.restored_core,
          f"切回预设A 自动重挂 3 个文件 + core ({rep.restored}, {rep.restored_files}, {rep.restored_core})")
    check((mission / "MOD_types" / "types_a.xml").read_bytes() == a_types, "types_a.xml 恢复一致")
    check((mission / "MOD_types" / "sub" / "extra.xml").read_bytes() == a_extra, "子目录 extra.xml 恢复一致")
    check((mission / "MOD_spawnabletypes" / "spawn_a.xml").read_bytes() == a_spawn, "spawn_a.xml 恢复一致")
    check(core.read_bytes() == a_core, "cfgeconomycore.xml 恢复为 A 的登记")
    check(not (mission / "MOD_types" / "types_b.xml").exists(), "B 的 types_b.xml 不残留")
    check(ce_swap.read_state(mission).get("owner") == "预设A", "状态记录切回 预设A")
    # 备份根自身不会被当成活跃 CE 再次备份（无嵌套）
    act = ce_swap.active_ce(mission)
    check(all("_ce_backups" not in p[0] and "_ce_backups" not in str(p[1]) for p in act.files),
          "活跃 CE 统计排除 _ce_backups")
    check(len([p for p in (mission / "MOD_types" / "_ce_backups").rglob("*") if p.is_file()
               and p.name.endswith(".xml") and "_.tmp-" not in p.parent.name]) >= 2,
          "备份目录保留 A/B 两套 CE")

    # ---- 5) 切回预设B → 重挂 B ----
    rep = ce_swap.switch_ce(mission, "预设B")
    check(rep.restored == "预设B" and rep.restored_files == 1, f"切到预设B 重挂 B ({rep.restored_files})")
    check((mission / "MOD_types" / "types_b.xml").is_file(), "types_b.xml 恢复")
    check(not (mission / "MOD_types" / "types_a.xml").exists(), "A 的 types_a.xml 已移走")
    check(blocks_of(core) == ["MOD_types"] and "types_b" in core.read_text(encoding="utf-8"),
          f"B 的登记恢复 ({blocks_of(core)})")

    # ---- 6) 同名再切（已链接同一预设）→ 不改动 ----
    rep = ce_swap.switch_ce(mission, "预设B")
    check(rep.unchanged and not rep.changed and (mission / "MOD_types" / "types_b.xml").is_file(),
          "同一预设再挂载：不改动 CE")

    # ---- 7) 手动清空 B 后切走：空快照覆盖旧快照，切回不会复活 ----
    (mission / "MOD_types" / "types_b.xml").unlink()
    doc = CeDoc(core.read_text(encoding="utf-8"))
    while doc.folders():
        doc.remove_block(doc.folders()[0])
    core.write_bytes(doc.render().encode("utf-8"))
    rep = ce_swap.switch_ce(mission, "预设A")
    check(rep.backed_up == "预设B" and rep.backup_files == 0, f"手动清空后切走：空快照覆盖 B ({rep.backup_files})")
    check(rep.restored == "预设A" and rep.restored_files == 3, "A 仍正常重挂")
    rep = ce_swap.switch_ce(mission, "预设B")
    check(rep.restored == "预设B" and rep.restored_files == 0 and blocks_of(core) == []
          and not (mission / "MOD_types" / "types_b.xml").exists(),
          "切回 B 不再复活已手动清掉的 CE（重挂空快照）")

    # ---- 8) 拆除全部链接（to_owner=""）→ 备份清空；再挂预设A 重新恢复 ----
    rep = ce_swap.switch_ce(mission, "", fallback_from="预设A")
    check(rep.backed_up == "预设B" and rep.to_owner == "", "卸载时备份当前归属并清空")
    check(ce_swap.read_state(mission).get("owner") == "" and blocks_of(core) == [], "卸载后状态为空且无登记")
    check(all_files_under(mission / "MOD_spawnabletypes") == [], "卸载后地图 CE 清空")
    rep = ce_swap.switch_ce(mission, "预设A")
    check(rep.restored == "预设A" and rep.restored_files == 3 and blocks_of(core) == ["MOD_types", "MOD_spawnabletypes"],
          f"卸载后重新挂 A 从备份恢复 ({rep.restored_files}, {blocks_of(core)})")

    # ---- 9) 预设名含非法字符 / 大小写目录 ----
    weird = 'A/B:C*?"<>|D'
    check(ce_swap._safe_name(weird) == "A_B_C_D", f"预设名文件名净化 ({ce_swap._safe_name(weird)})")
    rep = ce_swap.switch_ce(mission, weird)
    check(rep.backed_up == "预设A", "切到奇怪名字预设：先备份 A")
    (mission / "MOD_types" / "w_types.xml").write_text("<types/>", encoding="utf-8")
    add_ce_block(core, "MOD_types", "w_types.xml", "types")
    rep = ce_swap.switch_ce(mission, "预设A")
    check(rep.backed_up == weird and rep.restored == "预设A", "奇怪名字预设备份/恢复")
    rep = ce_swap.switch_ce(mission, weird)
    check(rep.restored == weird and (mission / "MOD_types" / "w_types.xml").is_file(),
          "奇怪名字预设也能重挂自身 CE")

    # ---- 10) 全新地图：无 CE → 切预设不产空目录、不报错 ----
    m2 = tmp / "dayzOffline.enoch"
    m2.mkdir()
    (m2 / "cfgeconomycore.xml").write_text(BASE_CORE, encoding="utf-8")
    rep = ce_swap.switch_ce(m2, "空预设")
    m2_root = ce_swap.backup_root(m2)
    m2_dirs = [p for p in m2_root.iterdir() if p.is_dir()] if m2_root.is_dir() else []
    check(rep.changed and rep.backed_up == "" and not m2_dirs,
          "无 CE 的图：切走不生成预设备份目录（只记一条状态）")
    check(ce_swap.read_state(m2).get("owner") == "空预设", "空图状态记录归属")
    check(rep.restored == "" and blocks_of(m2 / "cfgeconomycore.xml") == [], "空地图保持无 CE")
    rep = ce_swap.switch_ce(m2, "另一个空预设")
    check(rep.changed and rep.backed_up == "" and rep.restored == "", "空图连续切换正常不报错")

    # ---- 11) 备份目录不干扰原有 CE 统计 / 整理 ----
    act = ce_swap.active_ce(mission)
    check(len(act.files) == 1, f"活跃 CE 文件统计只算当前 w_types.xml ({len(act.files)})")
    from app import ce_ops  # noqa: E402
    rep_check = ce_ops.collect_ce_files(mission, core.read_text(encoding="utf-8"))
    check(all("_ce_backups" not in str(e.path) for e in rep_check),
          f"CE 清单不包含 _ce_backups 内文件 ({len(rep_check)})")

    # ---- 12) 原版 <ce folder="db"> 登记与 db/ 文件：清空 / 重挂都保留 ----
    m3 = tmp / "dayzOffline.namalsk"
    m3.mkdir()
    (m3 / "db").mkdir()
    db_types = m3 / "db" / "types_dzn.xml"
    db_types.write_text('<types><type name="Dzn"/></types>', encoding="utf-8")
    core3 = m3 / "cfgeconomycore.xml"
    core3.write_text(
        BASE_CORE.replace(
            "</economycore>",
            '\t<ce folder="db">\n\t\t<file name="types_dzn.xml" type="types" />\n\t</ce>\n</economycore>',
        ),
        encoding="utf-8",
    )
    (m3 / "MOD_types").mkdir()
    (m3 / "MOD_types" / "types_m.xml").write_text("<types/>", encoding="utf-8")
    add_ce_block(core3, "MOD_types", "types_m.xml", "types")
    act3 = ce_swap.active_ce(m3)
    check(len(act3.files) == 1 and act3.blocks == 1,
          f"原版 db/ 不算活跃 CE（文件 {len(act3.files)} / 模组块 {act3.blocks}）")
    rep = ce_swap.switch_ce(m3, "预设X", fallback_from="预设M")
    check(rep.cleared_files == 1 and rep.cleared_blocks == 1,
          f"只清模组 CE（文件 {rep.cleared_files} / 登记 {rep.cleared_blocks}）")
    check(db_types.is_file(), "清空 CE 不动原版 db/ 里的文件")
    check(blocks_of(core3) == ["db"], f"原版 <ce folder=db> 登记保留 ({blocks_of(core3)})")
    core3_text = core3.read_text(encoding="utf-8")
    check("types_dzn.xml" in core3_text and "dyn_radius" in core3_text and "DefaultWeapon" in core3_text,
          "原版 db 登记与 classes/defaults 内容都在")
    rep = ce_swap.switch_ce(m3, "预设M")
    check(rep.restored == "预设M" and blocks_of(core3) == ["db", "MOD_types"],
          f"切回预设：模组登记恢复且原版 db 仍在 ({blocks_of(core3)})")
    check((m3 / "MOD_types" / "types_m.xml").is_file() and db_types.is_file(),
          "重挂后模组与原版 db 文件并存")
    # 空快照（手动清空后切走）：切回时不复活模组块，但原版 db 依然保留
    (m3 / "MOD_types" / "types_m.xml").unlink()
    doc3 = CeDoc(core3.read_text(encoding="utf-8"))
    doc3.remove_module_blocks()
    core3.write_bytes(doc3.render().encode("utf-8"))
    rep = ce_swap.switch_ce(m3, "预设X")
    rep = ce_swap.switch_ce(m3, "预设M")
    check(rep.restored_files == 0 and blocks_of(core3) == ["db"] and db_types.is_file(),
          f"空快照切回：不复活模组块、原版 db 登记/文件保留 ({blocks_of(core3)})")
    # 一键清除规划（ce_ops）：保留原版块
    from app import ce_ops  # noqa: E402
    add_ce_block(core3, "MOD_types", "types_m.xml", "types")
    (m3 / "MOD_types" / "types_m.xml").write_text("<types/>", encoding="utf-8")
    p_clear = ce_ops.plan_clear(m3, core3.read_text(encoding="utf-8"))
    check(blocks_of_like(p_clear.text) == ["db"],
          f"ce_ops 一键清除后只留原版 db 块 ({blocks_of_like(p_clear.text)})")
    check("原版登记保留" in p_clear.report, "ce_ops 清除报告注明原版登记保留")

    # ---- 13) 载具事件附带内容（manifest + cfgeventspawns 同名坐标分组）随预设备份 / 清空 / 还原 ----
    m4 = tmp / "dayzOffline.livonia"
    m4.mkdir()
    core4 = m4 / "cfgeconomycore.xml"
    core4.write_text(BASE_CORE, encoding="utf-8")
    coords4 = m4 / "cfgeventspawns.xml"
    COORD_INIT = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
        '<eventposdef>\n'
        '    <event name="StaticVanilla">\n'
        '        <pos x="1.5" z="2.5" a="10" />\n'
        '    </event>\n'
        '    <event name="VehicleTest_One">\n'
        '        <pos x="100" z="200" a="15" />\n'
        '        <pos x="300" z="400" a="45" />\n'
        '    </event>\n'
        '    <event name="OtherModEvent">\n'
        '        <pos x="5" z="6" a="0" />\n'
        '    </event>\n'
        '    <event name="VehicleTest_Two">\n'
        '        <pos x="700" z="800" a="90" />\n'
        '    </event>\n'
        '</eventposdef>\n'
    )
    coords4.write_text(COORD_INIT, encoding="utf-8")
    (m4 / "MOD_events").mkdir()
    (m4 / "MOD_events" / "BM_vehicle_events.xml").write_text(
        '<events>\n'
        '\t<event name="VehicleTest_One">\n'
        '\t\t<child type="Land_Rover" />\n'
        '\t</event>\n'
        '\t<event name="VehicleTest_Two">\n'
        '\t\t<child type="Sedan" />\n'
        '\t</event>\n'
        '</events>\n',
        encoding="utf-8",
    )
    add_ce_block(core4, "MOD_events", "BM_vehicle_events.xml", "events")
    MANIFEST_TEXT = '{\n  "version": 1,\n  "bundles": [\n    {\n      "event_file": "MOD_events/BM_vehicle_events.xml",\n      "events": ["VehicleTest_One", "VehicleTest_Two"]\n    }\n  ]\n}\n'
    (m4 / "BM_vehicle_events.json").write_bytes(MANIFEST_TEXT.encode("utf-8"))

    rep = ce_swap.switch_ce(m4, "预设P", fallback_from="预设O")
    check(rep.backed_up == "预设O" and rep.backup_coord_groups == 2,
          f"切走备份：记录载具事件坐标 2 组 ({rep.backed_up}, {rep.backup_coord_groups})")
    snap_p0 = ce_swap.find_snapshot(m4, "预设O")
    ex_file = snap_p0 / "extras" / "vehicle_events.json" if snap_p0 else None
    check(ex_file is not None and ex_file.is_file(), "快照内写 extras/vehicle_events.json")
    ex_data = ce_swap._read_json(ex_file) if ex_file and ex_file.is_file() else {}
    check(ex_data.get("manifest") == MANIFEST_TEXT, "快照保留 manifest 原文")
    check(set((ex_data.get("coords") or {}).keys()) == {"VehicleTest_One", "VehicleTest_Two"},
          f"快照只含载具事件坐标分组 ({sorted((ex_data.get('coords') or {}).keys())})")
    man_p0 = ce_swap._read_json(snap_p0 / "manifest.json") if snap_p0 else {}
    check(man_p0.get("vehicle_extras") is True and man_p0.get("vehicle_coord_groups") == 2,
          f"manifest 记录 vehicle_extras / 坐标组数 ({man_p0.get('vehicle_coord_groups')})")
    check(not (m4 / "BM_vehicle_events.json").exists(), "切走后 manifest 已移除")
    c_text = coords4.read_text(encoding="utf-8")
    check("VehicleTest_One" not in c_text and "VehicleTest_Two" not in c_text,
          "切走后 cfgeventspawns 里对应事件的坐标分组被剪掉")
    check("StaticVanilla" in c_text and "OtherModEvent" in c_text,
          "cfgeventspawns 里原版 / 别的模组分组保留")
    check(any(p.name.startswith("cfgeventspawns.xml.bak_ce_") for p in m4.iterdir()),
          "改 cfgeventspawns 前留了 .bak_ce_* 备份")
    logs = "\n".join(t for t, _lv in rep.log_lines(m4))
    check("含载具事件坐标 2 组" in logs, f"日志注明随预设备份的载具事件坐标 ({logs.splitlines()[0] if logs else ''})")

    # 切到另一个预设：没有备份 → 载具事件附带内容不出现
    rep = ce_swap.switch_ce(m4, "预设Q")
    check(not (m4 / "BM_vehicle_events.json").exists() and "VehicleTest_One" not in coords4.read_text(encoding="utf-8"),
          "切到别的预设：载具事件附带内容保持为空")

    # 别的预设期间 cfgeventspawns 被写了同名分组 + 其他分组 → 切回原预设：同名原地替换，其他保留
    coords4.write_text(
        coords4.read_text(encoding="utf-8").replace(
            "    <event name=\"OtherModEvent\">",
            '    <event name="VehicleTest_One">\n        <pos x="9" z="9" a="0" />\n    </event>\n'
            '    <event name="OtherModEvent">',
        ),
        encoding="utf-8",
    )
    rep = ce_swap.switch_ce(m4, "预设O")
    check(rep.restored == "预设O" and rep.restored_coord_groups == 2,
          f"切回原预设：恢复载具事件坐标 2 组 ({rep.restored_coord_groups})")
    check((m4 / "BM_vehicle_events.json").read_text(encoding="utf-8") == MANIFEST_TEXT,
          "manifest 恢复一致")
    from app import vehicle_event as ve4  # noqa: E402
    rest_groups = ve4.parse_coord_groups(coords4.read_text(encoding="utf-8"))
    check([(p.x, p.z, p.a) for p in rest_groups.get("VehicleTest_One", [])] ==
          [("100", "200", "15"), ("300", "400", "45")],
          "VehicleTest_One 同名分组原地替换为快照坐标（无重复）")
    check([(p.x, p.z, p.a) for p in rest_groups.get("VehicleTest_Two", [])] == [("700", "800", "90")],
          "VehicleTest_Two 分组恢复")
    check("StaticVanilla" in rest_groups and "OtherModEvent" in rest_groups,
          "原版 / 别的模组分组不被覆盖")
    check(coords4.read_text(encoding="utf-8").count('name="VehicleTest_One"') == 1,
          "同名坐标分组不重复")
    restored_text = coords4.read_text(encoding="utf-8")
    check(restored_text.startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'),
          "cfgeventspawns 声明与整体结构保留")

    # 手动清掉附属内容后切走：空快照覆盖，切回不复活
    (m4 / "BM_vehicle_events.json").unlink()
    (m4 / "MOD_events" / "BM_vehicle_events.xml").unlink()
    coords4.write_text(
        '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
        '<eventposdef>\n'
        '    <event name="StaticVanilla">\n'
        '        <pos x="1.5" z="2.5" a="10" />\n'
        '    </event>\n'
        '</eventposdef>\n',
        encoding="utf-8",
    )
    rep = ce_swap.switch_ce(m4, "预设Q")
    check(rep.backed_up == "预设O" and rep.backup_coord_groups == 0,
          f"附属内容清空后切走：坐标组数 0 ({rep.backup_coord_groups})")
    snap_o2 = ce_swap.find_snapshot(m4, "预设O")
    check(snap_o2 is not None and not (snap_o2 / "extras" / "vehicle_events.json").is_file(),
          "空快照不含 extras（旧 extras 被覆盖）")
    rep = ce_swap.switch_ce(m4, "预设O")
    back_text = coords4.read_text(encoding="utf-8")
    check(not (m4 / "BM_vehicle_events.json").exists()
          and not (m4 / "MOD_events" / "BM_vehicle_events.xml").exists()
          and "VehicleTest_One" not in back_text and "StaticVanilla" in back_text,
          "切回空快照：不复活已清除的 manifest / 事件文件 / 坐标")

    # 同一预设重复挂载：不触碰
    before_bytes = coords4.read_bytes()
    rep = ce_swap.switch_ce(m4, "预设O")
    check(rep.unchanged and coords4.read_bytes() == before_bytes, "同一预设再挂载：坐标文件不动")

    # ---- 14) 换地图（预设不变）：新地图首次进入不写入、不沿用旧地图的载具事件附带内容 ----
    m5 = tmp / "dayzOffline.deerisle"
    m5.mkdir()
    core5 = m5 / "cfgeconomycore.xml"
    core5.write_text(BASE_CORE, encoding="utf-8")
    coords5 = m5 / "cfgeventspawns.xml"
    VANILLA5 = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
                '<eventposdef>\n'
                '    <event name="VehicleCivilianSedan">\n'
                '        <pos x="1" z="2" a="0" />\n'
                '    </event>\n'
                '</eventposdef>\n')
    coords5.write_text(VANILLA5, encoding="utf-8")
    rep = ce_swap.switch_ce(m5, "预设P", fallback_from="预设P")
    check(rep.unchanged and rep.adopted and not rep.changed,
          f"换地图同预设首次进入：只补记归属、不做任何写入 ({rep.unchanged}/{rep.adopted})")
    check(not (m5 / "BM_vehicle_events.json").exists()
          and coords5.read_text(encoding="utf-8") == VANILLA5
          and not any(p.is_dir() for p in ce_swap.backup_root(m5).iterdir())
          and ce_swap.read_state(m5).get("owner") == "预设P",
          "新地图：不写 manifest、不动 cfgeventspawns、不产生备份目录，仅记归属")
    check(not (m5 / "MOD_types" / "types_a.xml").exists()
          and not any((m5 / "MOD_types").glob("*.xml"))
          and not (m5 / "MOD_events").exists(),
          "旧地图的载具事件 / CE 文件不会带进新地图")

    print(f"\n通过 {ok_n}/{ok_n + bad_n}")
    sys.exit(0 if bad_n == 0 else 1)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
