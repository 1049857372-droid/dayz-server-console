"""回归：配置目录内 备份/（原版 + 各预设备份 + backup.json）+ 手动「切换至当前预设」。

运行：python tools/snapshot_test.py
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from app import core, snapshots, window_v2  # noqa: E402

app = QApplication.instance() or QApplication([])
FAILS: list[str] = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


CE_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
    '<economycore>\n'
    '    <ce folder="MOD_types">\n'
    '        <file name="types.xml" type="types" />\n'
    '    </ce>\n'
    '    <ce folder="MOD_events">\n'
    '        <file name="events.xml" type="events" />\n'
    '    </ce>\n'
    '    <ce folder="MOD_custom" />\n'
    '</economycore>\n'
)


def build_mission(mission: Path) -> None:
    mission.mkdir(parents=True, exist_ok=True)
    (mission / "db").mkdir(exist_ok=True)
    (mission / "cfgeconomycore.xml").write_text(CE_XML, encoding="utf-8")
    (mission / "cfggameplay.json").write_text('{"v":1}', encoding="utf-8")
    (mission / "cfgeventspawns.xml").write_text("<eventposdef></eventposdef>", encoding="utf-8")
    (mission / "cfgenvironment.xml").write_text(
        '<env><territories><file path="env/zombie_territories.xml" /></territories></env>',
        encoding="utf-8")
    (mission / "db" / "globals.xml").write_text("<variables></variables>", encoding="utf-8")
    for d in ("MOD_types", "MOD_events", "MOD_custom", "expansion", "other"):
        (mission / d).mkdir(exist_ok=True)
    (mission / "MOD_types" / "types.xml").write_text("<types></types>", encoding="utf-8")
    (mission / "MOD_types" / "types.xml.bak").write_text("bak", encoding="utf-8")
    (mission / "MOD_types" / "_ce_backups").mkdir(exist_ok=True)
    (mission / "MOD_types" / "_ce_backups" / "old.xml").write_text("old", encoding="utf-8")
    (mission / "MOD_events" / "events.xml").write_text("<events></events>", encoding="utf-8")
    (mission / "MOD_custom" / "c.xml").write_text("<c/>", encoding="utf-8")
    (mission / "expansion" / "a.json").write_text("{}", encoding="utf-8")
    (mission / "other" / "ignored.txt").write_text("x", encoding="utf-8")


EXP_M1 = json.dumps({"v": 1}, ensure_ascii=False, indent=4) + "\n"
EXP_M2 = json.dumps({"v": 2}, ensure_ascii=False, indent=4) + "\n"
EXP_MB = json.dumps({"v": "B"}, ensure_ascii=False, indent=4) + "\n"
EXP_T1 = json.dumps({"t": 1}, ensure_ascii=False, indent=4) + "\n"


def build_exp(exp: Path) -> None:
    (exp / "Market").mkdir(parents=True, exist_ok=True)
    (exp / "Traders").mkdir(exist_ok=True)
    (exp / "Logs").mkdir(exist_ok=True)
    (exp / "Market" / "m.json").write_text(EXP_M1, encoding="utf-8")
    (exp / "Traders" / "t.json").write_text(EXP_T1, encoding="utf-8")
    (exp / "Logs" / "x.log").write_text("log", encoding="utf-8")


def read(root: Path, rel: str) -> str:
    p = root.joinpath(*rel.split("/"))
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def make_store(data: Path, mission_map: dict, exp: Path | None):
    store = snapshots.SnapshotStore(data)

    def _resolve(map_name: str):
        m = mission_map.get(map_name) if map_name else None
        return m, exp

    store.set_resolver(_resolve)
    store.set_maps_provider(lambda: list(mission_map.keys()))
    return store


# ---------------------------------------------------------------- 1) 纳入备份的文件范围
def test_scope():
    with tempfile.TemporaryDirectory(prefix="dzc_snap_scope_") as t:
        mission = Path(t) / "mission"
        build_mission(mission)
        files = snapshots.iter_mission_files(mission)
        keys = set(files)
        for want in ("cfgeconomycore.xml", "cfggameplay.json", "cfgeventspawns.xml",
                     "cfgenvironment.xml", "db/globals.xml",
                     "MOD_types/types.xml", "MOD_events/events.xml",
                     "MOD_custom/c.xml", "expansion/a.json"):
            check(want in keys, f"备份范围包含 {want}")
        check(not any("_ce_backups" in k for k in keys), "备份范围排除 MOD_types/_ce_backups")
        check(not any(k.endswith(".bak") for k in keys), "备份范围排除 .bak 备份")
        check(not any(k.startswith("other/") for k in keys), "备份范围排除非配置目录 other/")
        # 备份/ 目录本身不进入范围
        (mission / "备份" / "原版").mkdir(parents=True)
        (mission / "备份" / "原版" / "cfggameplay.json").write_text('{"orig":1}', encoding="utf-8")
        keys2 = set(snapshots.iter_mission_files(mission))
        check(not any(k.startswith("备份/") for k in keys2), "备份目录本身不进入备份范围")
        print("[PASS] scope: 地图配置文件范围")


# ---------------------------------------------------------------- 2) 备份目录结构：原版 / 预设 / backup.json
def test_backup_layout_and_manual_apply():
    with tempfile.TemporaryDirectory(prefix="dzc_backup_io_") as t:
        t = Path(t)
        mission = t / "mission"
        build_mission(mission)
        exp = t / "profiles" / "ExpansionMod"
        build_exp(exp)
        store = make_store(t / "data", {"chernarus": mission}, exp)

        # 绑定：只登记 + 记录原版，不动磁盘
        r = store.activate("chernarus", mission, "预设甲", exp_dir=exp, bind=True)
        check(r.ok and r.bound, "首次绑定 activate(bind=True) 成功")
        broot = mission / "备份"
        check((broot / "backup.json").is_file(), "配置目录内生成 备份/backup.json")
        check((broot / "原版").is_dir() and len(snapshots.iter_mission_files(mission)) == 9
              and len(list((broot / "原版").rglob("*.*"))) >= 9,
              "备份/原版/ 留存改动前的原始文件（整份）")
        check((broot / "预设甲").is_dir(), "备份/预设甲/ 预设备份文件夹已建立")
        man = json.loads((broot / "backup.json").read_text(encoding="utf-8"))
        check(man["original"]["saved_at"] and len(man["original"]["files"]) == 9,
              "backup.json 记录原版时间与文件清单")
        check(store.active_preset("chernarus") == "预设甲" and not store.applied_preset("chernarus"),
              "当前绑定预设=预设甲，但磁盘还没切到任何预设备份（未自动替换）")
        check(read(mission, "cfggameplay.json") == '{"v":1}', "绑定不改磁盘文件")
        check((exp / "备份").is_dir() and (exp / "备份" / "backup.json").is_file(),
              "模组配置目录同样生成 备份/（原版 + backup.json）")
        check(store.modcfg_has_preset("预设甲") and store.modcfg_active() == "预设甲",
              "模组配置也登记预设甲")
        check(not any("Logs" in f for f in snapshots.iter_modcfg_files(exp)),
              "模组配置只跟踪 Market/Traders/Loadouts/AI/Settings（Logs 不进备份）")

        # 手动切换（第一次）：磁盘切到 预设甲（此时它的备份为空 → 与原版一致）
        r = store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check(r.ok and store.applied_preset("chernarus") == "预设甲", "apply_preset 后磁盘对应预设=预设甲")

        # 在 预设甲 下改：修改 2 / 新增 1 / 删除 1（地图）+ 修改 1 / 新增 1（模组）
        (mission / "cfggameplay.json").write_text('{"v":2}', encoding="utf-8")
        (mission / "cfgenvironment.xml").write_text(
            '<env><territories><file path="env/zombie_territories.xml" />'
            '<file path="env/dog_territories.xml" /></territories></env>', encoding="utf-8")
        (mission / "MOD_events" / "events.xml").unlink()
        (mission / "MOD_types" / "new.xml").write_text("<new/>", encoding="utf-8")
        (exp / "Market" / "m.json").write_text(EXP_M2, encoding="utf-8")
        (exp / "Market" / "New.json").write_text('{"n":1}', encoding="utf-8")
        lines = store.sync_active("chernarus", mission, exp)
        check(bool(lines), f"sync_active 更新预设备份（{len(lines)} 行）")

        pdir = broot / "预设甲"
        pfiles = sorted(p.relative_to(pdir).as_posix() for p in pdir.rglob("*") if p.is_file())
        check(pfiles == ["MOD_types/new.xml", "cfgenvironment.xml", "cfggameplay.json"],
              f"备份/预设甲/ 只存改动过的文件、每个文件一份 ({pfiles})")
        check(not (pdir / "cfgeventspawns.xml").exists() and not (pdir / "cfgeconomycore.xml").exists(),
              "未改动的文件不复制进预设备份")
        check(not (pdir / "MOD_events" / "events.xml").exists(), "被删除的文件不在预设备份里（记在 deleted）")
        man = json.loads((broot / "backup.json").read_text(encoding="utf-8"))
        e = man["presets"]["预设甲"]
        check(e["modified"] == ["cfgenvironment.xml", "cfggameplay.json"]
              and e["added"] == ["MOD_types/new.xml"] and e["deleted"] == ["MOD_events/events.xml"],
              f"backup.json 记录 修改/新增/删除 ({e['modified']}, {e['added']}, {e['deleted']})")
        mp = exp / "备份" / "预设甲"
        mfiles = sorted(p.relative_to(mp).as_posix() for p in mp.rglob("*") if p.is_file())
        check(mfiles == ["Market/New.json", "Market/m.json"],
              f"模组配置 备份/预设甲/ 只存改动文件 ({mfiles})")
        check(len(list(broot.rglob("*.bak*"))) == 0 and len(list(exp.rglob("*.bak*"))) == 0,
              "配置目录里不再散落 .bak 备份（都收进 备份/）")

        d = store.diff_map("chernarus", mission)
        check(d["count"] == 4 and d["modified"] == ["cfgenvironment.xml", "cfggameplay.json"]
              and d["added"] == ["MOD_types/new.xml"] and d["removed"] == ["MOD_events/events.xml"],
              f"diff_map 相对原版识别修改/新增/删除 ({d})")
        check("修改 2" in snapshots.diff_text(d) and "新增 1" in snapshots.diff_text(d),
              "diff_text 输出可读说明")

        # 绑定并切到 预设乙：甲先存回，乙从原版开始
        r = store.activate("chernarus", mission, "预设乙", exp_dir=exp, bind=True)
        check(r.ok and r.bound and store.active_preset("chernarus") == "预设乙", "绑定 预设乙 为当前绑定预设")
        check(read(mission, "cfggameplay.json") == '{"v":2}', "activate 不自动改磁盘（仍是甲的改动）")
        r = store.apply_preset("chernarus", mission, "预设乙", exp_dir=exp)
        check(r.ok and store.applied_preset("chernarus") == "预设乙", "手动切到 预设乙 成功")
        check(read(mission, "cfggameplay.json") == '{"v":1}', "切到预设乙后地图配置回到原版（乙没改过）")
        check(read(mission, "cfgenvironment.xml")
              == '<env><territories><file path="env/zombie_territories.xml" /></territories></env>',
              "切到预设乙后 cfgenvironment.xml 复原原版（甲的 dog 引入被撤掉）")
        check(read(mission, "MOD_events/events.xml") == "<events></events>", "甲删掉的 events.xml 复原原版")
        check(not (mission / "MOD_types" / "new.xml").exists(), "甲新增的 new.xml 切走后被清掉")
        check(read(exp, "Market/m.json") == EXP_M1 and not (exp / "Market" / "New.json").exists(),
              "模组配置同步切回原版")
        check(store.diff_map("chernarus", mission)["count"] == 0, "预设乙 刚切换后相对原版无改动")
        check(sorted(store.bound_presets("chernarus")) == ["预设乙", "预设甲"],
              f"已绑定两个预设 ({store.bound_presets('chernarus')})")

        # 预设乙 的改动
        (mission / "cfgeventspawns.xml").write_text("<eventposdef>B</eventposdef>", encoding="utf-8")
        (exp / "Market" / "m.json").write_text(EXP_MB, encoding="utf-8")
        store.sync_active("chernarus", mission, exp)
        check((broot / "预设乙" / "cfgeventspawns.xml").is_file()
              and (exp / "备份" / "预设乙" / "Market" / "m.json").is_file(),
              "预设乙 的改动存进 备份/预设乙/")

        # 切回 预设甲：乙存回，甲整套还原
        r = store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check(r.ok and store.applied_preset("chernarus") == "预设甲" and not r.bound, "切回已绑定预设 预设甲")
        check(read(mission, "cfggameplay.json") == '{"v":2}', "预设甲的 cfggameplay 改动被套用")
        check(read(mission, "MOD_types/new.xml") == "<new/>", "预设甲新增的文件被套用")
        check(not (mission / "MOD_events" / "events.xml").exists(), "预设甲删除的文件被删掉")
        check(read(mission, "cfgeventspawns.xml") == "<eventposdef></eventposdef>",
              "预设乙的坐标改动不会串到预设甲")
        check(read(exp, "Market/m.json") == EXP_M2 and (exp / "Market" / "New.json").is_file(),
              "预设甲的模组配置被套用")

        # 再切 预设乙
        store.apply_preset("chernarus", mission, "预设乙", exp_dir=exp)
        check(read(mission, "cfgeventspawns.xml") == "<eventposdef>B</eventposdef>"
              and read(mission, "cfggameplay.json") == '{"v":1}'
              and not (mission / "MOD_types" / "new.xml").exists(),
              "预设乙 的改动还原，甲的改动全部撤掉")
        check(read(exp, "Market/m.json") == EXP_MB and not (exp / "Market" / "New.json").exists(),
              "预设乙 的模组配置还原")

        # 第三个预设：从原版开始，不破坏其它备份
        r = store.activate("chernarus", mission, "预设丙", exp_dir=exp, bind=True)
        check(r.ok and r.bound, "第三个预设 预设丙 绑定成功")
        store.apply_preset("chernarus", mission, "预设丙", exp_dir=exp)
        check(read(mission, "cfgeventspawns.xml") == "<eventposdef></eventposdef>"
              and read(exp, "Market/m.json") == EXP_M1,
              "制作第三个预设时地图/模组配置从原版开始")
        check(len(store.bound_presets("chernarus")) == 3, "同一地图可绑定 3 个预设")

        # 解绑当前磁盘对应的 预设丙 → 复原原版、删它的文件夹
        r = store.unbind("chernarus", "预设丙", mission=mission, exp_dir=exp)
        check(r.ok and not store.has_preset("chernarus", "预设丙")
              and not (broot / "预设丙").exists(), "解绑 预设丙：删除 备份/预设丙/ 与登记")
        check(store.active_preset("chernarus") == "" and store.applied_preset("chernarus") == "",
              "解绑后 当前绑定预设/磁盘预设 清空")
        check(store.modcfg_has_preset("预设甲") and store.modcfg_has_preset("预设乙"),
              "预设甲/乙 仍绑定地图 → 保留模组配置备份")
        check(not store.modcfg_has_preset("预设丙") and not (exp / "备份" / "预设丙").exists(),
              "预设丙 不再绑定任何地图 → 清理它的模组配置备份")

        # 拆除全部链接（deactivate）：现状存回它对应的预设备份 → 磁盘复原原版
        store.unbind("chernarus", "预设乙", mission=mission, exp_dir=exp)  # 删掉乙，只剩甲
        store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        r = store.deactivate("chernarus", mission, exp_dir=exp)
        check(r.ok and read(mission, "cfggameplay.json") == '{"v":1}'
              and (mission / "MOD_events" / "events.xml").is_file()
              and not (mission / "MOD_types" / "new.xml").exists(),
              "deactivate：拆除后地图配置复原原版")
        check(read(exp, "Market/m.json") == EXP_M1 and not (exp / "Market" / "New.json").exists(),
              "deactivate：模组配置也复原原版")
        check(store.active_preset("chernarus") == "" and store.applied_preset("chernarus") == "",
              "deactivate 清空 当前/磁盘预设")
        check((broot / "预设甲" / "cfggameplay.json").is_file(),
              "deactivate 保留各预设备份文件夹（之后还能切回来）")
        check(read(mission, "cfggameplay.json") == '{"v":1}', "原版文件未被破坏")
        print("[PASS] backup layout/manual apply: 原版 + 预设备份 + 手动切换")


# ---------------------------------------------------------------- 3) 加载预设不自动替换
def test_prepare_no_auto_replace():
    with tempfile.TemporaryDirectory(prefix="dzc_snap_prep_") as t:
        t = Path(t)
        mission = t / "mission"
        build_mission(mission)
        exp = t / "profiles" / "ExpansionMod"
        build_exp(exp)
        store = make_store(t / "data", {"chernarus": mission}, exp)

        store.activate("chernarus", mission, "预设甲", exp_dir=exp, bind=True)
        store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        (mission / "cfggameplay.json").write_text('{"v":"A"}', encoding="utf-8")
        store.sync_active("chernarus", mission, exp)

        # 挂载 未绑定的 预设X：不弹窗、不绑定、不动磁盘
        r = store.prepare_for_preset("chernarus", mission, "预设X", exp_dir=exp)
        check(r.ok and not r.bound and not r.needs_confirm, "prepare_for_preset 未绑定预设：不弹窗不绑定")
        check(store.active_preset("chernarus") == "" and not store.has_preset("chernarus", "预设X"),
              "未绑定预设挂载后 当前绑定预设清空、不产生绑定")
        check(read(mission, "cfggameplay.json") == '{"v":"A"}', "挂载未绑定预设不替换磁盘配置")
        check(store.has_preset("chernarus", "预设甲"), "甲的备份还在")

        # 挂回 预设甲：只更新当前绑定预设，不改磁盘
        r = store.prepare_for_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check(r.ok and store.active_preset("chernarus") == "预设甲", "挂载已绑定预设 → 当前绑定预设=预设甲")
        check(read(mission, "cfggameplay.json") == '{"v":"A"}'
              and store.applied_preset("chernarus") == "预设甲",
              "挂载已绑定预设不再自动替换（applied 仍为预设甲）")

        # 磁盘被人改乱后：只有手动 apply_preset 才复原
        (mission / "cfggameplay.json").write_text('{"v":"dirty"}', encoding="utf-8")
        r = store.prepare_for_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check(read(mission, "cfggameplay.json") == '{"v":"dirty"}', "prepare_for_preset 不修复磁盘")
        r = store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check(r.ok and read(mission, "cfggameplay.json") == '{"v":"A"}', "apply_preset 才把备份套回磁盘")

        # leave_map 只存回、不改磁盘；enter_map 不自动替换
        (mission / "cfggameplay.json").write_text('{"v":"A2"}', encoding="utf-8")
        lines = store.leave_map("chernarus", mission, exp_dir=exp)
        check(bool(lines) and read(mission, "cfggameplay.json") == '{"v":"A2"}', "leave_map 存回当前预设备份")
        (mission / "cfggameplay.json").write_text('{"v":"keep"}', encoding="utf-8")
        lines = store.enter_map("chernarus", mission)
        check(lines == [] and read(mission, "cfggameplay.json") == '{"v":"keep"}',
              "enter_map 不自动替换磁盘配置")
        other = t / "mission2"
        build_mission(other)
        check(store.enter_map("enoch", other) == [], "没有备份的地图 enter_map 不动文件")

        # activate(bind=None) 未绑定：只返回 needs_confirm，不动文件
        r = store.activate("chernarus", mission, "预设Z")
        check(r.needs_confirm and not store.has_preset("chernarus", "预设Z"), "未绑定 activate 默认只返回 needs_confirm")
        print("[PASS] prepare/leave/enter: 加载预设不自动替换，手动切换才应用")


# ---------------------------------------------------------------- 4) 写前检查（prepare_write / 写前备份登记）
def test_write_guard_logic():
    with tempfile.TemporaryDirectory(prefix="dzc_snap_guard_") as t:
        t = Path(t)
        mission = t / "mission"
        build_mission(mission)
        exp = t / "profiles" / "ExpansionMod"
        build_exp(exp)
        store = make_store(t / "data", {"chernarus": mission}, exp)

        # 写前检查：自动绑定 + 记录原版 + 把磁盘切到该预设备份
        r = store.prepare_write("chernarus", mission, "预设甲", exp_dir=exp)
        check(r.ok and store.has_preset("chernarus", "预设甲")
              and store.active_preset("chernarus") == "预设甲"
              and store.applied_preset("chernarus") == "预设甲",
              "prepare_write：自动绑定预设、置为当前、磁盘切到它")
        check((mission / "备份" / "原版").is_dir() and (exp / "备份" / "原版").is_dir(),
              "prepare_write：地图与模组配置都记录原版")
        # 写配置 → 写后同步
        (mission / "cfggameplay.json").write_text('{"v":"W"}', encoding="utf-8")
        (exp / "Market" / "m.json").write_text(json.dumps({"v": "W"}, indent=4) + "\n", encoding="utf-8")
        lines = store.sync_active("chernarus", mission, exp)
        check(bool(lines) and (mission / "备份" / "预设甲" / "cfggameplay.json").is_file()
              and (exp / "备份" / "预设甲" / "Market" / "m.json").is_file(),
              "写入后的改动自动同步进 备份/<预设>/")
        # 第二次写前检查：已是当前预设 → 不再切换文件
        r2 = store.prepare_write("chernarus", mission, "预设甲", exp_dir=exp)
        check(read(mission, "cfggameplay.json") == '{"v":"W"}'
              and not any("切到预设" in ln for ln in r2.lines),
              "已是当前预设时 prepare_write 不再切换磁盘")

        # 写前登记（snapshot_before_write）：配置目录内 → 原版只存一次、不产生 .bak
        snapshots.register_config_roots(mission, exp)
        try:
            n0 = len(list((mission / "备份" / "原版").rglob("*.*")))
            p = mission / "cfgeconomycore.xml"
            p.write_text(CE_XML + "<!-- changed -->\n", encoding="utf-8")
            bak = snapshots.snapshot_before_write(p, tag="T9")
            check(bak is None and not (mission / "cfgeconomycore.xml.bak_T9").exists(),
                  "配置目录内写前登记不再生成旁路 .bak_T9")
            check(len(list((mission / "备份" / "原版").rglob("*.*"))) == n0,
                  "原版只存一份（已有原版时不再改写）")
            # 非配置目录 / 未登记目录 → 沿用旧行为 .bak
            other = t / "outside.txt"
            other.write_text("x", encoding="utf-8")
            b2 = snapshots.snapshot_before_write(other)
            check(b2 is not None and b2.is_file() and b2.name == "outside.txt.bak",
                  "配置目录外的文件仍留同名 .bak（旧行为不变）")
        finally:
            snapshots.clear_config_roots()
        print("[PASS] write guard: prepare_write / sync_active / snapshot_before_write")


# ---------------------------------------------------------------- 5) 旧版 data/snapshots 迁移
def test_migrate_legacy():
    with tempfile.TemporaryDirectory(prefix="dzc_snap_mig_") as t:
        t = Path(t)
        mission = t / "mission"
        build_mission(mission)
        exp = t / "profiles" / "ExpansionMod"
        build_exp(exp)
        data = t / "data"
        old = data / "snapshots"

        def skey(name: str) -> str:
            s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).rstrip(" .") or "unnamed"
            return f"{s[:48]}_{hashlib.md5(name.encode('utf-8')).hexdigest()[:8]}"

        # 旧格式：初始档 + 预设甲档（甲改了 cfggameplay）
        init_dir = old / "maps" / skey("chernarus") / "_initial"
        init_dir.mkdir(parents=True)
        for rel, p in snapshots.iter_mission_files(mission).items():
            dst = init_dir.joinpath(*rel.split("/"))
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
        (init_dir / "_meta.json").write_text(json.dumps({
            "map": "chernarus", "key": "_initial", "saved_at": "2026-12-01 10:00:00",
            "files": sorted(snapshots.iter_mission_files(mission).keys())}, ensure_ascii=False),
            encoding="utf-8")
        pdir = old / "maps" / skey("chernarus") / "presets" / skey("预设甲")
        pdir.mkdir(parents=True)
        for rel, p in snapshots.iter_mission_files(mission).items():
            dst = pdir.joinpath(*rel.split("/"))
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
        (pdir / "cfggameplay.json").write_text('{"v":"legacyA"}', encoding="utf-8")
        (pdir / "_meta.json").write_text(json.dumps({
            "map": "chernarus", "key": "预设甲", "saved_at": "2026-12-01 11:00:00",
            "files": sorted(snapshots.iter_mission_files(mission).keys())}, ensure_ascii=False),
            encoding="utf-8")
        minit = old / "modcfg" / "_initial"
        minit.mkdir(parents=True)
        for rel, p in snapshots.iter_modcfg_files(exp).items():
            dst = minit.joinpath(*rel.split("/"))
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())
        (minit / "_meta.json").write_text(json.dumps({
            "key": "_initial", "saved_at": "2026-12-01 10:00:00",
            "files": sorted(snapshots.iter_modcfg_files(exp).keys())}, ensure_ascii=False),
            encoding="utf-8")
        (old / "index.json").write_text(json.dumps({
            "version": 1,
            "maps": {"chernarus": {"active_preset": "预设甲", "presets": {"预设甲": {"bound_at": "x"}}}},
            "modcfg": {"active_preset": "预设甲", "presets": {"预设甲": {"bound_at": "x"}}}},
            ensure_ascii=False), encoding="utf-8")

        store = make_store(data, {"chernarus": mission}, exp)
        lines = store.migrate_legacy()
        check(bool(lines), f"migrate_legacy 返回迁移日志 ({lines})")
        broot = mission / "备份"
        check((broot / "原版" / "cfggameplay.json").is_file()
              and read(broot / "原版", "cfggameplay.json") == '{"v":1}',
              "旧初始档迁移为 备份/原版/")
        check((broot / "预设甲" / "cfggameplay.json").is_file()
              and read(broot / "预设甲", "cfggameplay.json") == '{"v":"legacyA"}',
              "旧预设档迁移为 备份/预设甲/（只存改动文件）")
        check(store.active_preset("chernarus") == "预设甲" and store.applied_preset("chernarus") == "预设甲",
              "迁移后保留当前预设与磁盘对应关系")
        man = json.loads((broot / "backup.json").read_text(encoding="utf-8"))
        check(man["presets"]["预设甲"]["modified"] == ["cfggameplay.json"],
              f"迁移后改动登记正确 ({man['presets']['预设甲']['files']})")
        check((exp / "备份" / "原版" / "Market" / "m.json").is_file(), "模组配置初始档也迁移进 备份/原版/")
        # 二次迁移不重复/不覆盖
        lines2 = store.migrate_legacy()
        check(lines2 == [], "已迁移过就不再执行")
        print("[PASS] migrate: 旧 data/snapshots 迁移到配置目录 备份/")


# ---------------------------------------------------------------- 6) 核心文件概览 + 写入守卫
def test_summary_and_guard():
    with tempfile.TemporaryDirectory(prefix="dzc_snap_sum_") as t:
        mission = Path(t) / "mission"
        build_mission(mission)
        s = snapshots.core_summary(mission)
        check(s["exists"] and s["ce"] and s["ce_files"] == 2, f"core_summary 读到 CE 与 2 个登记文件 ({s['ce_files']})")
        names = [n for n, _c in s["mod_dirs"]]
        check("MOD_types" in names and "MOD_events" in names, f"core_summary 列出 MOD 目录 ({names})")
        check(s["expansion_files"] == 1 and s["gameplay"] and s["spawns"] and s["globals"]
              and s["environment"], "core_summary 统计 expansion/核心文件（含 cfgenvironment.xml）")
        txt = snapshots.format_core_summary(s)
        check("cfgeconomycore.xml" in txt and "MOD_types" in txt and "载具事件" in txt,
              "format_core_summary 输出核心文件与载具事件行")
        check("不存在" in snapshots.format_core_summary(snapshots.core_summary(None)), "目录不存在时给出提示")

        seen: list[str] = []
        snapshots.set_write_guard(lambda action: (seen.append(action), True)[1])
        try:
            ok = snapshots.request_write_permission("扫描模组")
            check(ok and seen == ["扫描模组"], "request_write_permission 调到注入的守卫并带回动作名")
            snapshots.set_write_guard(lambda action: False)
            check(snapshots.request_write_permission("x") is False, "守卫返回 False 时透传 False")
        finally:
            snapshots.set_write_guard(None)
        check(snapshots.request_write_permission("无守卫") is True, "未注入守卫时直接放行")
        print("[PASS] summary/guard: 地图概览与写入前检查")


# ---------------------------------------------------------------- 7) 界面：绑定 / 切换按钮置灰与手动切换
def test_ui():
    tmp = Path(tempfile.mkdtemp(prefix="dzc_snap_ui_"))
    data = tmp / "data"
    data.mkdir()
    srv = tmp / "DayZServer"
    srv.mkdir()
    (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
    cfg_text = (
        'hostname = "t";\n'
        'class Missions {\n'
        '    template="dayzOffline.chernarusplus";\n'
        '};\n'
    )
    (srv / "serverDZ.cfg").write_text(cfg_text, encoding="utf-8")
    mission = srv / "mpmissions" / "dayzOffline.chernarusplus"
    build_mission(mission)
    exp = srv / "A_Profiles" / "ExpansionMod"
    build_exp(exp)
    repo = tmp / "repo"
    repo.mkdir()
    for m in ("@A", "@B"):
        (repo / m / "addons").mkdir(parents=True)
    store = core.PresetStore(data)
    store.upsert("预设甲", ["@A"], [])
    store.upsert("预设乙", ["@B"], [])
    (data / core.SETTINGS_JSON).write_text(json.dumps({
        "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
    }), encoding="utf-8")

    win = window_v2.MainWindow(data)
    try:
        check(getattr(win, "snap_store", None) is not None, "MainWindow 初始化了 snap_store")
        pm = win.page_map
        check(not hasattr(pm, "tbl_links") and not hasattr(pm, "cb_preset"),
              "更换地图页已删除「链接」面板控件，模组预设改为表格（无下拉）")
        check(hasattr(pm, "list_bound") and not hasattr(pm, "btn_bind_preset")
              and not hasattr(pm, "btn_unbind_preset"),
              "绑定信息里有模组预设表；绑定/删除按钮已移除（改右键菜单 + Delete）")
        from PySide6.QtWidgets import QAbstractItemView
        check(pm.list_bound.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
              and pm.list_bound.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
              and hasattr(pm, "_on_bound_context_menu"),
              "模组预设表支持 Shift/Ctrl 多选 + 右键菜单")

        def _select_preset(pm, name):
            for i in range(pm.list_bound.count()):
                if pm.list_bound.item(i).data(Qt.ItemDataRole.UserRole) == name:
                    pm.list_bound.setCurrentRow(i)
                    return True
            return False

        def _row_text(pm, name):
            for i in range(pm.list_bound.count()):
                if pm.list_bound.item(i).data(Qt.ItemDataRole.UserRole) == name:
                    return pm.list_bound.item(i).text()
            return ""
        pd0 = win.page_dirs
        check(not hasattr(pm, "lbl_core") and hasattr(pm, "lbl_snap"),
              "更换地图页已去掉核心文件卡片，只留改动统计")
        check(hasattr(pd0, "lbl_core") and hasattr(pd0, "lbl_registry"),
              "「当前绑定的文件夹」页有地图核心文件/载具事件与改动登记汇总")
        check(pm.list_bound.minimumHeight() >= 200,
              f"模组预设表已拉长（最小高 {pm.list_bound.minimumHeight()}）")

        win._select_func("map")
        pm.refresh_list()
        item = None
        for i in range(pm.list_maps.count()):
            it = pm.list_maps.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == "dayzOffline.chernarusplus":
                item = it
                break
        check(item is not None, "地图列表含 dayzOffline.chernarusplus")
        pm._on_map_clicked(item)
        pd0._refresh_core_summary("dayzOffline.chernarusplus")
        check("cfgeconomycore.xml" in pd0.lbl_core.text() and "载具事件" in pd0.lbl_core.text(),
              "绑定文件夹页显示当前地图核心文件与载具事件")
        check("未绑定" in pm.lbl_bound.text(), f"初始显示未绑定 ({pm.lbl_bound.text()})")

        # 没有预设时：「切换至当前预设」置灰（地图配置页 / 模组配置页）
        win.page_mapcfg.bind(win.ws)
        win.page_modcfg.bind(win.ws)
        check(hasattr(win.page_mapcfg, "btn_switch")
              and win.page_mapcfg.btn_switch.text() == "切换至当前预设",
              "地图配置页顶部有「切换至当前预设」按钮")
        check(not win.page_mapcfg.btn_switch.isEnabled(),
              "没有绑定预设时 地图配置页「切换至当前预设」置灰")
        check(hasattr(win.page_modcfg, "btn_switch")
              and win.page_modcfg.btn_switch.text() == "切换至当前预设",
              "模组配置页顶部有「切换至当前预设」按钮")
        check(not win.page_modcfg.btn_switch.isEnabled(),
              "没有绑定预设时 模组配置页「切换至当前预设」置灰")

        # 预设表列出全部预设（未绑定态）→ 选预设甲 → 绑定所选预设（弹窗 Yes）
        check(pm.list_bound.count() == 2, f"模组预设表列出全部预设 ({pm.list_bound.count()})")
        check("未绑定" in _row_text(pm, "预设甲") and "未绑定" in _row_text(pm, "预设乙"),
              f"未绑定预设显示「未绑定」({_row_text(pm, '预设甲')})")
        check(_select_preset(pm, "预设甲"), "模组预设表含 预设甲")
        check(bool(pm._bound_state.get("can_bind")), "选好预设后可绑定（右键菜单可用状态）")
        orig_q = window_v2.QMessageBox.question
        window_v2.QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.StandardButton.Yes)
        try:
            pm._bind_selected_preset()
            ss = win.snap_store
            mname = "dayzOffline.chernarusplus"
            bdir = mission / "备份"
            check((bdir / "backup.json").is_file() and (bdir / "原版").is_dir()
                  and (bdir / "预设甲").is_dir(),
                  "界面绑定预设 → 配置目录内建 备份/（原版 + 预设甲 + backup.json）")
            check(ss.active_preset(mname) == "预设甲", "界面绑定后 预设甲 为当前绑定预设")
            check(not ss.applied_preset(mname) and (srv / "A_Profiles" / "ExpansionMod" / "备份").is_dir(),
                  "绑定不自动替换磁盘（applied 为空）；模组配置也建 备份/")
            check("●" in _row_text(pm, "预设甲") and "当前档" in _row_text(pm, "预设甲"),
                  f"预设表显示 ● 预设甲（当前档）({_row_text(pm, '预设甲')})")
            check("未绑定" in _row_text(pm, "预设乙") and not pm._bound_state.get("can_bind"),
                  f"已是当前档时不能再绑定（右键无绑定项）({_row_text(pm, '预设乙')})")

            # 绑定后：两个页面的「切换至当前预设」变可用
            win.page_mapcfg.bind(win.ws)
            check("预设甲" in win.page_mapcfg.lbl_snap.text() and "当前绑定预设" in win.page_mapcfg.lbl_snap.text(),
                  f"地图配置页顶部显示当前绑定预设 ({win.page_mapcfg.lbl_snap.text()[:40]})")
            check(win.page_mapcfg.btn_switch.isEnabled(), "绑定后 地图配置页「切换至当前预设」可用")
            win.page_modcfg.bind(win.ws)
            check("当前绑定预设" in win.page_modcfg.lbl_snap.text(), "模组配置页顶部有当前绑定预设栏")
            check(win.page_modcfg.btn_switch.isEnabled(), "绑定后 模组配置页「切换至当前预设」可用")
            # 模组配置目录还没生成（如 ExpansionMod 首次启动服务端才建）时：
            # 模组配置页不能显示「未绑定」，当前绑定预设要沿用地图配置的绑定（预设甲）
            _orig_exp = win.page_modcfg._exp_dir
            win.page_modcfg._exp_dir = srv / "A_Profiles" / "ExpansionMod_不存在"
            win.page_modcfg.refresh_snapshot_label()
            check("预设甲" in win.page_modcfg.lbl_snap.text()
                  and "未绑定" not in win.page_modcfg.lbl_snap.text(),
                  f"模组配置目录未生成时当前绑定预设沿用地图配置 ({win.page_modcfg.lbl_snap.text()})")
            check("沿用地图配置" in win.page_modcfg.lbl_snap.toolTip()
                  and not win.page_modcfg.btn_switch.isEnabled(),
                  "模组配置目录未生成：悬停提示沿用地图绑定，切换按钮置灰")
            win.page_modcfg._exp_dir = _orig_exp
            win.page_modcfg.refresh_snapshot_label()
            check(win.page_modcfg.btn_switch.isEnabled(), "模组配置目录存在时恢复正常显示与按钮")

            # 手动切换：点按钮 → 磁盘切到 预设甲的备份（此时=原版）→ applied=预设甲
            check(win.switch_to_current_preset("map"),
                  "点「切换至当前预设」→ 手动切换成功")
            check(ss.applied_preset(mname) == "预设甲"
                  and ss.modcfg_applied() == "预设甲",
                  "手动切换后 地图配置/模组配置 的磁盘预设=预设甲")

            # 写入守卫（ensure_binding_for_write）：不弹窗，直接记录原版并保证磁盘已切到当前预设
            subdir = mission / "MOD_types"
            (mission / "cfggameplay.json").write_text('{"v":"UI"}', encoding="utf-8")
            called = []
            window_v2.QMessageBox.question = staticmethod(
                lambda *a, **k: (called.append(1), QMessageBox.StandardButton.No)[1])
            before = set(x.name for x in subdir.glob("*.bak*"))
            ok = win.ensure_binding_for_write("保存 cfggameplay")
            win._backup_sync_active()
            check(ok and not called, "写配置前检查不再弹窗")
            check((bdir / "预设甲" / "cfggameplay.json").is_file()
                  and read(bdir / "预设甲", "cfggameplay.json") == '{"v":"UI"}',
                  "界面保存后 cfggameplay 改动自动进入 备份/预设甲/")
            after = set(x.name for x in subdir.glob("*.bak*"))
            check(before == after, "配置目录内没有新增 .bak* 备份文件")

            # 切换按钮在磁盘对应预设被清空（解绑当前）后置灰
            window_v2.QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
            _select_preset(pm, "预设甲")
            check(bool(pm._bound_state.get("can_unbind")), "选中已绑定预设后可删除档位（右键菜单可用状态）")
            pm._unbind_selected_preset()
            check(ss.active_preset(mname) == "" and not ss.has_preset(mname, "预设甲")
                  and not (bdir / "预设甲").exists(),
                  "界面删除选中档位 → 解绑并删除 备份/预设甲/")
            check(read(mission, "cfggameplay.json") == '{"v":1}',
                  "删除当前磁盘对应的预设备份 → 地图配置复原原版")

            # 批量：Shift/Ctrl 多选 → 批量绑定（最后一个成为当前档）→ 批量删除 → Delete 键删除
            pm.refresh_list(keep=mname)
            pm._bind_presets_to_map(["预设甲", "预设乙"], confirm=True)
            check(ss.has_preset(mname, "预设甲") and ss.has_preset(mname, "预设乙"),
                  "批量绑定两个预设成功")
            check(ss.active_preset(mname) == "预设乙", "批量绑定最后一个预设成为当前档")
            pm.refresh_list(keep=mname)
            pm.list_bound.clearSelection()
            picked = []
            for i in range(pm.list_bound.count()):
                it = pm.list_bound.item(i)
                if it.data(Qt.ItemDataRole.UserRole) in ("预设甲", "预设乙"):
                    it.setSelected(True)
                    picked.append(str(it.data(Qt.ItemDataRole.UserRole)))
            check(set(picked) == {"预设甲", "预设乙"}
                  and set(pm._selected_bound_presets()) == {"预设甲", "预设乙"},
                  f"多选可取到所选预设 ({pm._selected_bound_presets()})")
            pm._unbind_presets(pm._selected_bound_presets(), confirm=True)
            check(not ss.has_preset(mname, "预设甲") and not ss.has_preset(mname, "预设乙")
                  and ss.active_preset(mname) == "",
                  "批量删除档位 → 两预设都解绑且无当前档")
            # Delete 键删除已绑定档位
            pm._bind_presets_to_map(["预设甲"], confirm=False)
            pm.refresh_list(keep=mname)
            _select_preset(pm, "预设甲")
            check(bool(pm._bound_state.get("can_unbind")), "预设甲重新绑定后可删")
            from PySide6.QtTest import QTest
            QTest.keyClick(pm.list_bound, Qt.Key.Key_Delete)
            check(not ss.has_preset(mname, "预设甲"),
                  "模组预设表选中已绑定档位后按 Delete 键删除")
            win._refresh_snapshot_labels()
            win.page_mapcfg.bind(win.ws)
            check(not win.page_mapcfg.btn_switch.isEnabled(),
                  "解绑后（无绑定预设）「切换至当前预设」重新置灰")

            # 换地图（保存并立即生效）：新地图记原版 + 绑定预设，不自动替换配置
            mission2 = srv / "mpmissions" / "dayzOffline.enoch"
            build_mission(mission2)
            pm.refresh_list(keep=mname)
            win._select_func("map")
            pm.refresh_list()
            enoch_item = None
            for i in range(pm.list_maps.count()):
                it = pm.list_maps.item(i)
                if it.data(Qt.ItemDataRole.UserRole) == "dayzOffline.enoch":
                    enoch_item = it
                    break
            check(enoch_item is not None, "地图列表出现 dayzOffline.enoch")
            pm._on_map_clicked(enoch_item)
            check(_select_preset(pm, "预设乙"), "enoch 预设表含 预设乙")
            pm._save_apply()
            check(ss.active_preset("dayzOffline.enoch") == "预设乙"
                  and ss.has_preset("dayzOffline.enoch", "预设乙")
                  and ss.has_initial("dayzOffline.enoch"),
                  "换到 enoch + 预设乙：新地图记原版并绑定预设乙")
            (mission2 / "cfggameplay.json").write_text('{"v":"enoch-mod"}', encoding="utf-8")
            check(ss.applied_preset("dayzOffline.enoch") == "",
                  "换图不自动替换磁盘配置（applied 为空，等手动切换/首次写入）")
            ss.prepare_write("dayzOffline.enoch", mission2, "预设乙")
            (mission2 / "cfggameplay.json").write_text('{"v":"enoch-mod"}', encoding="utf-8")
            ss.sync_active("dayzOffline.enoch", mission2)
            check(read(mission2 / "备份" / "预设乙", "cfggameplay.json") == '{"v":"enoch-mod"}',
                  "enoch 的 预设乙 改动进入 enoch/备份/预设乙/")
            check(core.map_template(win.ws) == "dayzOffline.enoch", "CFG template 切到 enoch")

            # 「创建链接」用当前预设挂载 = 把地图的绑定预设切到它（绑定到当前地图并设为当前档）
            win._select_func("mods")
            _it_a = None
            for i in range(win.list_presets.count()):
                it = win.list_presets.item(i)
                if it.data(Qt.ItemDataRole.UserRole) == "预设甲":
                    _it_a = it
                    break
            check(_it_a is not None, "模组管理预设表含 预设甲")
            win._on_preset_clicked(_it_a)
            win._link_preset()
            for _ in range(240):
                app.processEvents()
                if win._linked_preset_name() == "预设甲":
                    break
                time.sleep(0.05)
            check(win._linked_preset_name() == "预设甲",
                  f"创建链接完成（linked=预设甲）({win._linked_preset_name()})")
            pm.refresh_list(keep="dayzOffline.enoch")
            check(ss.active_preset("dayzOffline.enoch") == "预设甲"
                  and ss.has_preset("dayzOffline.enoch", "预设甲")
                  and ss.has_preset("dayzOffline.enoch", "预设乙"),
                  "创建链接后地图绑定预设切到当前预设：预设甲 绑定并成为当前档，预设乙 仍保留已绑定")
            check("当前档" in _row_text(pm, "预设甲") and "已绑定" in _row_text(pm, "预设乙")
                  and "未绑定" not in _row_text(pm, "预设甲"),
                  f"更换地图绑定表切到当前链接的预设 ({_row_text(pm, '预设甲')} / {_row_text(pm, '预设乙')})")
        finally:
            window_v2.QMessageBox.question = orig_q
    finally:
        snapshots.set_write_guard(None)
        try:
            win.close()
        except Exception:
            pass
    print("[PASS] ui: 绑定 / 切换按钮置灰 / 手动切换 / 写入不弹窗")


# ---------------------------------------------------------------- 7) 绑定后才生成模组配置目录（自愈）
def test_bind_before_exp_exists():
    # 场景复现：绑定地图预设时 ExpansionMod 目录还不存在（服务端首次启动才生成）→
    # 地图配置有绑定、模组配置没登记；模组配置目录出现后要自动补登记并同步当前绑定预设。
    with tempfile.TemporaryDirectory(prefix="dzc_snap_bindexp_") as t:
        t = Path(t)
        mission = t / "mission"
        build_mission(mission)
        exp = t / "profiles" / "ExpansionMod"  # 先不创建
        store = make_store(t / "data", {"chernarus": mission}, exp)

        r = store.activate("chernarus", mission, "预设甲", exp_dir=exp, bind=True)
        check(r.ok and store.active_preset("chernarus") == "预设甲"
              and store.has_preset("chernarus", "预设甲"),
              "目录不存在时绑定：地图配置正常绑定预设甲")
        check(not exp.exists() and store.modcfg_active() == ""
              and not store.modcfg_has_preset("预设甲"),
              "目录不存在时绑定：模组配置未登记（复现问题现场）")

        # 服务端首次启动生成 ExpansionMod（此时记原版），之后改了一次模组配置
        build_exp(exp)
        store.capture_original("chernarus", mission, exp)
        check((exp / "备份" / "原版" / "Market" / "m.json").is_file(),
              "模组配置目录出现后记录原版备份")
        (exp / "Market" / "m.json").write_text(EXP_MB, encoding="utf-8")

        # 路径 A：挂载已绑定预设（prepare_for_preset）→ 补登记 + 同步
        r = store.prepare_for_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check(r.ok and store.modcfg_active() == "预设甲" and store.modcfg_has_preset("预设甲"),
              "挂载已绑定预设：模组配置补登记预设甲并设当前绑定预设")
        check(store.modcfg_applied() == "预设甲", "补登记后 模组配置磁盘预设=预设甲")
        check(read(exp / "备份" / "预设甲", "Market/m.json") == EXP_MB,
              "补登记时把当前模组配置改动写进 备份/预设甲/")
        check((exp / "备份" / "原版" / "Market" / "m.json").is_file()
              and read(exp / "备份" / "原版", "Market/m.json") == EXP_M1,
              "补登记时模组配置原版仍是改动前状态")

        # 路径 B：启动后界面刷新（sync_modcfg_binding）自愈；重复调用幂等
        t2 = t / "b"
        mission2 = t2 / "mission"
        build_mission(mission2)
        exp2 = t2 / "profiles" / "ExpansionMod"
        store2 = make_store(t2 / "data", {"chernarus": mission2}, exp2)
        store2.activate("chernarus", mission2, "预设甲", exp_dir=exp2, bind=True)
        build_exp(exp2)
        store2.capture_original("chernarus", mission2, exp2)
        (exp2 / "Market" / "m.json").write_text(EXP_MB, encoding="utf-8")
        lines = store2.sync_modcfg_binding("chernarus", mission2, exp2)
        check(bool(lines) and store2.modcfg_active() == "预设甲"
              and store2.modcfg_has_preset("预设甲") and store2.modcfg_applied() == "预设甲",
              "sync_modcfg_binding：地图已绑定时补登记模组配置并同步当前绑定预设")
        check(read(exp2 / "备份" / "预设甲", "Market/m.json") == EXP_MB
              and read(exp2 / "备份" / "原版", "Market/m.json") == EXP_M1,
              "sync_modcfg_binding：当前改动进 备份/预设甲/，原版不变")
        check(store2.sync_modcfg_binding("chernarus", mission2, exp2) == [],
              "sync_modcfg_binding 幂等（已登记后不再写盘）")
        check((exp2 / "备份" / "预设甲").is_dir(), "生成 备份/预设甲/ 目录")
        print("[PASS] bind before exp: 模组配置目录晚于绑定时自动补登记")



# ---------------------------------------------------------------- VPP 管理并入模组配置备份
def build_vpp(vpp: Path) -> None:
    (vpp / "Permissions" / "SuperAdmins").mkdir(parents=True, exist_ok=True)
    (vpp / "ConfigurablePlugins" / "TimeManager").mkdir(parents=True, exist_ok=True)
    (vpp / "Permissions" / "credentials.txt").write_text("oldpw\r\n//comment\r\n", encoding="utf-8")
    (vpp / "Permissions" / "credentials.txt.bak").write_text("bak", encoding="utf-8")
    (vpp / "Permissions" / "SuperAdmins" / "SuperAdmins.txt").write_text("76561198000000001\n", encoding="utf-8")
    (vpp / "ConfigurablePlugins" / "TimeManager" / "t.json").write_text('{"t":1}', encoding="utf-8")
    (vpp / "BanList.json").write_text("[]", encoding="utf-8")
    for d in ("Logging", "Backups", "Exports"):
        (vpp / d).mkdir(exist_ok=True)
        (vpp / d / "runtime.txt").write_text("runtime", encoding="utf-8")


def test_vpp_in_modcfg_backup():
    with tempfile.TemporaryDirectory(prefix="dzc_snap_vpp_") as t:
        t = Path(t)
        mission = t / "mission"
        build_mission(mission)
        exp = t / "profiles" / "ExpansionMod"
        build_exp(exp)
        vpp = t / "profiles" / "VPPAdminTools"
        build_vpp(vpp)
        store = make_store(t / "data", {"chernarus": mission}, exp)

        # 1) 范围：VPP 的 Permissions / ConfigurablePlugins / 顶层 json 纳入，运行时目录与 .bak 排除
        keys = set(snapshots.iter_modcfg_files(exp))
        for want in ("VPPAdminTools/Permissions/credentials.txt",
                     "VPPAdminTools/Permissions/SuperAdmins/SuperAdmins.txt",
                     "VPPAdminTools/ConfigurablePlugins/TimeManager/t.json",
                     "VPPAdminTools/BanList.json",
                     "Market/m.json"):
            check(want in keys, f"模组配置备份包含 VPP 文件 {want}")
        check(not any(k.startswith("VPPAdminTools/Logging/") for k in keys)
              and not any(k.startswith("VPPAdminTools/Backups/") for k in keys)
              and not any(k.startswith("VPPAdminTools/Exports/") for k in keys),
              "VPP 运行时目录 Logging / Backups / Exports 不进备份")
        check(not any(k.endswith(".bak") for k in keys), "VPP 的 .bak 文件不进备份")

        # 2) 绑定：原版一起记下 VPP 文件（备份/原版/VPPAdminTools/...）
        r = store.activate("chernarus", mission, "预设甲", exp_dir=exp, bind=True)
        check(r.ok and r.bound, "绑定预设甲成功（含 VPP 文件）")
        od = exp / "备份" / "原版"
        check((od / "VPPAdminTools" / "Permissions" / "credentials.txt").is_file()
              and (od / "VPPAdminTools" / "BanList.json").is_file(),
              "备份/原版/ 留存 VPPAdminTools 原始文件")
        check(not (od / "VPPAdminTools" / "Logging").exists(), "原版不含 VPP 运行时日志")

        # 3) 在预设甲下改 VPP（改密码 + 改名单 + 新增文件）→ 记入 备份/预设甲/VPPAdminTools/...
        store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        (vpp / "Permissions" / "credentials.txt").write_text("newpwA\r\n//comment\r\n", encoding="utf-8")
        (vpp / "BanList.json").write_text('[{"id":1}]', encoding="utf-8")
        (vpp / "Permissions" / "extra.txt").write_text("extra", encoding="utf-8")
        store.sync_active("chernarus", mission, exp)
        pdir = exp / "备份" / "预设甲"
        check((pdir / "VPPAdminTools" / "Permissions" / "credentials.txt").is_file()
              and (pdir / "VPPAdminTools" / "BanList.json").is_file()
              and (pdir / "VPPAdminTools" / "Permissions" / "extra.txt").is_file(),
              "备份/预设甲/VPPAdminTools/ 存下改动过的 VPP 文件")
        check(not (pdir / "VPPAdminTools" / "Permissions" / "SuperAdmins" / "SuperAdmins.txt").exists(),
              "未改动的 VPP 文件不复制进预设备份")

        # 4) 切到预设乙：VPP 全部复原原版，甲新增的 VPP 文件被清掉
        store.activate("chernarus", mission, "预设乙", exp_dir=exp, bind=True)
        store.apply_preset("chernarus", mission, "预设乙", exp_dir=exp)
        check((vpp / "Permissions" / "credentials.txt").read_text(encoding="utf-8").startswith("oldpw"),
              "切到预设乙：VPP 密码凭证复原原版")
        check((vpp / "BanList.json").read_text(encoding="utf-8") == "[]", "切到预设乙：VPP 封禁名单复原原版")
        check(not (vpp / "Permissions" / "extra.txt").exists(), "切到预设乙：预设甲新增的 VPP 文件被清掉")

        # 5) 预设乙 改 VPP，再切回预设甲：甲改动回来、乙改动撤掉
        (vpp / "Permissions" / "SuperAdmins" / "SuperAdmins.txt").write_text(
            "76561198000000002\n", encoding="utf-8")
        store.sync_active("chernarus", mission, exp)
        store.apply_preset("chernarus", mission, "预设甲", exp_dir=exp)
        check((vpp / "Permissions" / "credentials.txt").read_text(encoding="utf-8").startswith("newpwA")
              and (vpp / "Permissions" / "extra.txt").is_file(),
              "切回预设甲：VPP 密码与新增文件按甲的备份套用")
        check((vpp / "Permissions" / "SuperAdmins" / "SuperAdmins.txt").read_text(encoding="utf-8")
              == "76561198000000001\n", "切回预设甲：乙对 SuperAdmins 的改动不会串档")

        # 6) 写前登记：VPP 文件路径能被 find_config_root 识别（归属模组配置），首次自动记原版且不散落 .bak
        with tempfile.TemporaryDirectory(prefix="dzc_snap_vpp2_") as t2:
            t2 = Path(t2)
            m2 = t2 / "mission"
            build_mission(m2)
            e2 = t2 / "profiles" / "ExpansionMod"
            build_exp(e2)
            v2 = t2 / "profiles" / "VPPAdminTools"
            build_vpp(v2)
            snapshots.clear_config_roots()
            snapshots.register_config_roots(m2, e2)
            cred = v2 / "Permissions" / "credentials.txt"
            hit = snapshots.find_config_root(cred)
            check(hit is not None and hit[0] == e2 and hit[1] == "modcfg",
                  f"find_config_root 识别 VPP 文件归属模组配置目录 ({hit})")
            bak = snapshots.snapshot_before_write(cred, "vpp")
            check(bak is None, "VPP 文件写前走 备份/原版（不生成旁路 .bak）")
            od2 = e2 / "备份" / "原版"
            check((od2 / "VPPAdminTools" / "Permissions" / "credentials.txt").is_file(),
                  "写前登记把 VPP 目录纳入 备份/原版/")
            cred.write_text("changed\r\n", encoding="utf-8")
            check(snapshots.snapshot_before_write(cred, "vpp") is None,
                  "再次写前检查仍走存档点（幂等）")
            check((od2 / "VPPAdminTools" / "Permissions" / "credentials.txt").read_text(
                encoding="utf-8").startswith("oldpw"),
                "写前自动登记的原版包含 VPP 文件的改动前内容")
            check(not (v2 / "Permissions" / "credentials.txt.bak_vpp").exists(),
                  "不额外生成 .bak_vpp")
            snapshots.clear_config_roots()
        print("[PASS] vpp: VPPAdminTools 纳入模组配置备份（原版 / 预设备份 / 切换还原 / 写前登记）")


if __name__ == "__main__":
    test_scope()
    test_backup_layout_and_manual_apply()
    test_prepare_no_auto_replace()
    test_write_guard_logic()
    test_migrate_legacy()
    test_summary_and_guard()
    test_ui()
    test_bind_before_exp_exists()
    test_vpp_in_modcfg_backup()
    if FAILS:
        print(f"结果：{len(FAILS)} 项未通过")
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("结果：全部通过")
