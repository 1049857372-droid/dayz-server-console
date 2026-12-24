"""回归：地图配置 ·「动物事件」（animal_event 纯逻辑 + AnimalEventPage 界面 + 配置页接入）。

运行：python tools/animal_event_test.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app import animal_event as AE  # noqa: E402
from app import animal_page as AP  # noqa: E402
from app import core, snapshots, theme_v2 as T, vehicle_event as VE, window_v2  # noqa: E402

app = QApplication.instance() or QApplication([])
FAILS: list[str] = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


DOG = Path("D:/Program Files (x86)/steam/steamapps/common/DayZ/!Workshop/@DayZ-Dog")
HAS_DOG = (DOG / "dog_territories" / "events.xml").is_file()

CE_TEXT = (
    '\ufeff<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\r\n'
    '<economycore>\r\n'
    '\t<classes>\r\n'
    '\t\t<rootclass name="DZ_LightAI" act="character" />\r\n'
    '\t</classes>\r\n'
    '\t<ce folder="MOD_types">\r\n'
    '\t\t<file name="x.xml" type="types" />\r\n'
    '\t</ce>\r\n'
    '</economycore>\r\n'
)
EVENTS_TEXT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\r\n'
    '<events>\r\n'
    '\t<event name="AnimalWolf">\r\n'
    '\t\t<nominal>3</nominal>\r\n'
    '\t\t<min>1</min>\r\n'
    '\t\t<max>3</max>\r\n'
    '\t\t<children>\r\n'
    '\t\t\t<child lootmax="0" lootmin="0" max="2" min="1" type="Animal_CanisLupus" />\r\n'
    '\t\t</children>\r\n'
    '\t</event>\r\n'
    '</events>\r\n'
)
COORDS_TEXT = (
    '\ufeff<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\r\n'
    '<eventposdef>\r\n'
    '\t<!-- 原有事件 -->\r\n'
    '\t<event name="AnimalWolf">\r\n'
    '\t\t<pos x="100" z="200" a="0" />\r\n'
    '\t</event>\r\n'
    '</eventposdef>\r\n'
)
ENV_TEXT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\r\n'
    '<env>\r\n'
    '\t<territories>\r\n'
    '\t\t<!-- 原版领地 -->\r\n'
    '\t\t<file path="env/vanilla_territories.xml" />\r\n'
    '\t\t<territory type="Herd" name="Wolf" behavior="DZWolfGroupBeh">\r\n'
    '\t\t\t<file usable="vanilla_territories" />\r\n'
    '\t\t</territory>\r\n'
    '\t</territories>\r\n'
    '</env>\r\n'
)


def make_mission(mission: Path) -> None:
    mission.mkdir(parents=True, exist_ok=True)
    (mission / "db").mkdir(exist_ok=True)
    (mission / "env").mkdir(exist_ok=True)
    (mission / "db" / "events.xml").write_bytes(EVENTS_TEXT.encode("utf-8"))
    (mission / "cfgeconomycore.xml").write_bytes(CE_TEXT.encode("utf-8"))
    (mission / "cfgeventspawns.xml").write_bytes(COORDS_TEXT.encode("utf-8"))
    (mission / "cfgenvironment.xml").write_bytes(ENV_TEXT.encode("utf-8"))
    (mission / "env" / "vanilla_territories.xml").write_text(
        "<?xml version='1.0' encoding='UTF-8'?>\n<territory-type>\n</territory-type>\n",
        encoding="utf-8")


def snapshot_bytes(mission: Path) -> dict:
    return {r: (mission / r).read_bytes()
            for r in ("cfgeconomycore.xml", "cfgeventspawns.xml", "cfgenvironment.xml")}


def dog_payload(map_name: str = "dayzOffline.chernarusplus") -> dict:
    info = AE.resolve_dog_dir(DOG, map_name)
    return {"name": "WildDog", "info": info}


# ---------------------------------------------------------------- 1) 解析（真实模组）
def test_parse():
    if not HAS_DOG:
        print("[SKIP] @DayZ-Dog 不存在，跳过真实模组解析断言")
        return
    info = AE.resolve_dog_dir(DOG, "dayzOffline.chernarusplus")
    check(info is not None and info["base"].name == "dog_territories",
          f"resolve_dog_dir 识别 @DayZ-Dog/dog_territories ({info and info['base']})")
    check(info["events"] is not None and info["coords"] is not None and info["env"] is not None,
          "识别 events.xml / cfgeventspawns.xml / cfgenvironment.xml")
    tname = info["territory"].name if info["territory"] is not None else ""
    check(tname == "dog_territories_Cherno.xml" and info["territories"][0][2],
          f"活动区域优先匹配当前地图：{tname} ({[x[0] for x in info['territories'][:3]]})")
    check(AE.resolve_dog_dir(Path("Z:/no/such/dir"), "x") is None, "非模组目录返回 None")

    evs = AE.parse_event_defs(AE._read_text(info["events"]))
    check(len(evs) == 1 and evs[0].name == "AnimalWildDog", f"events.xml 解析 1 个事件 ({[d.name for d in evs]})")
    d = evs[0]
    check(len(d.children) == 35 and d.children[0].cls == "Doggo_Wild1",
          f"35 个 child 动物（{len(d.children)}，首项 {d.children[0].cls if d.children else ''}）")
    check((d.nominal, d.mn, d.mx, d.lifetime, d.restock, d.saferadius, d.distanceradius,
           d.cleanupradius) == (6, 1, 5, 180, 0, 350, 0, 0),
          f"事件标量字段 (nominal={d.nominal} min={d.mn} max={d.mx} lifetime={d.lifetime})")
    check((d.deletable, d.init_random, d.remove_damaged, d.position, d.limit, d.active)
          == (0, 0, 0, "fixed", "mixed", 1), "flags / position / limit / active")

    ttext = AE._read_text(info["territory"])
    terrs = AE.parse_territories(ttext)
    n_z = sum(len(t.zones) for t in terrs)
    check(len(terrs) == 127 and n_z == 355, f"Cherno 活动区域 127 领地 / 355 区域 ({len(terrs)}/{n_z})")
    check(AE.build_territory_file(terrs).rstrip("\n") == ttext.rstrip("\n"),
          "build_territory_file 与原文件逐行一致（roundtrip；仅补一个结尾换行）")

    files, terrs_snip = AE.parse_env_snippet(AE._read_text(info["env"]))
    check(len(files) == 1 and files[0].path == "env/dog_territories.xml",
          f"cfgenvironment 片段：file env/dog_territories.xml ({files})")
    check(len(terrs_snip) == 1 and terrs_snip[0].name == "WildDog"
          and terrs_snip[0].typ == "Herd" and terrs_snip[0].behavior == "DZWolfGroupBeh"
          and terrs_snip[0].usable == "dog_territories",
          f"cfgenvironment 片段：领地 WildDog/Herd/DZWolfGroupBeh/dog_territories ({terrs_snip})")

    coords = AE.parse_coord_snippet(AE._read_text(info["coords"]))
    check(len(coords) == 1 and coords[0].name == "AnimalWildDog" and coords[0].self_closing,
          f"cfgeventspawns 片段：<event name=\"AnimalWildDog\" /> ({coords})")

    check(AE.suggest_territory_rel(info["territory"]) == "env/dog_territories.xml",
          "suggest_territory_rel：dog_territories_Cherno.xml → env/dog_territories.xml")
    check(AE.suggest_territory_name(["AnimalWildDog"], "") == "WildDog",
          "suggest_territory_name：AnimalWildDog → WildDog")
    t = AE.env_territory_defaults(["AnimalWildDog"], "env/dog_territories.xml", "WildDog")
    check(t.name == "WildDog" and t.usable == "dog_territories" and t.behavior == "DZWolfGroupBeh",
          f"env_territory_defaults ({t})")


# ---------------------------------------------------------------- 2) 规划 / 写入 / 逐字节保留
def test_plans():
    tmp = Path(tempfile.mkdtemp(prefix="dzc_animal_plan_"))
    try:
        mission = tmp / "dayzOffline.chernarusplus"
        make_mission(mission)
        orig = snapshot_bytes(mission)

        drafts = [AE.EventDraft(
            name="AnimalWildDog",
            children=[AE.AnimalPick("Doggo_Wild1", 0, 1), AE.AnimalPick("Doggo_Wild2", 0, 1)],
            nominal=6, mn=1, mx=5, lifetime=180, restock=0, saferadius=350,
            distanceradius=0, cleanupradius=0)]
        plan = AE.plan_save_events(mission, drafts, bundle_name="WildDog")
        labels = [e.label for e in plan.edits]
        check(plan.ok and "MOD_events/BM_animal_events.xml" in labels
              and "cfgeconomycore.xml" in labels,
              f"plan_save_events：新建托管事件文件 + 登记 CE ({labels})")
        check(plan.edits[0].creates_file, "托管事件文件标记为新建")
        res = VE.apply_plan(plan)
        check(res.ok, f"apply_plan 写入事件 ({res.errors})")
        managed = AE.managed_events_path(mission)
        mtxt = managed.read_text(encoding="utf-8")
        check("<event name=\"AnimalWildDog\">" in mtxt and mtxt.count("<child ") == 2
              and "<nominal>6</nominal>" in mtxt and "<saferadius>350</saferadius>" in mtxt,
              "托管事件文件内容：事件块 / 2 个 child / 标量")
        ce_txt = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
        check('folder="MOD_events"' in ce_txt and 'name="BM_animal_events.xml" type="events"' in ce_txt,
              "cfgeconomycore.xml 登记 MOD_events/BM_animal_events.xml")
        check((mission / "cfgeconomycore.xml").read_bytes().startswith(b"\xef\xbb\xbf")
              and b"\r\n" in (mission / "cfgeconomycore.xml").read_bytes(),
              "cfgeconomycore.xml 保留 BOM 与 CRLF")

        p2 = AE.plan_save_events(mission, drafts, bundle_name="WildDog")
        check(p2.ok and not p2.edits and any("没有变化" in n for n in p2.notes),
              f"同名同内容再保存：无改动 ({p2.notes})")

        drafts[0].nominal = 9
        p3 = AE.plan_save_events(mission, drafts, bundle_name="WildDog")
        check(p3.ok and len(p3.edits) == 1 and p3.edits[0].label == "MOD_events/BM_animal_events.xml"
              and "<nominal>9</nominal>" in p3.edits[0].new_text,
              "已登记事件改名外参数：原地替换托管文件里的同名块")
        VE.apply_plan(p3)
        check(AE.parse_event_defs(AE._read_text(managed))[0].nominal == 9, "更新后 nominal=9")

        # 事件的引入（写入型合并）
        p = AE.plan_save_coords(mission, [AE.CoordEntry("AnimalWildDog", True)])
        check(p.ok and len(p.edits) == 1 and p.edits[0].label == "cfgeventspawns.xml",
              "plan_save_coords：写入 cfgeventspawns.xml")
        new_txt = p.edits[0].new_text
        check(new_txt.count('<event name="AnimalWildDog" />') == 1
              and new_txt.index("AnimalWildDog") < new_txt.index("</eventposdef>")
              and "<!-- 原有事件 -->" in new_txt and '<event name="AnimalWolf">' in new_txt,
              "事件的引入：追加在 </eventposdef> 前，原注释 / 原事件保留")
        check(new_txt.count("<!-- 动物事件：AnimalWildDog -->") == 1
              and new_txt.index("<!-- 动物事件：AnimalWildDog -->") < new_txt.index('\t<event name="AnimalWildDog" />'),
              "事件的引入：新增 <event> 上方写入事件名注释")
        VE.apply_plan(p)
        raw = (mission / "cfgeventspawns.xml").read_bytes()
        cmt_c = "\t<!-- 动物事件：AnimalWildDog -->\r\n".encode("utf-8")
        check(raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw
              and cmt_c in raw
              and b'\t<event name="AnimalWildDog" />\r\n' in raw
              and raw.replace(cmt_c, b"").replace(b'\t<event name="AnimalWildDog" />\r\n', b"") == orig["cfgeventspawns.xml"],
              "cfgeventspawns.xml 逐字节保留：去掉注释与新增一行后与原文件完全一致（BOM/CRLF/缩进）")
        p2 = AE.plan_save_coords(mission, [AE.CoordEntry("AnimalWildDog", True)])
        check(p2.ok and not p2.edits and any("已存在" in n for n in p2.notes),
              f"同名事件引入已存在：跳过不重复写 ({p2.notes})")
        p3 = AE.plan_save_coords(mission, [AE.CoordEntry("AnimalWildDog", True), AE.CoordEntry("AnimalFox", True)])
        check(p3.ok and len(p3.edits) == 1
              and p3.edits[0].summary.count("AnimalFox") == 1
              and "跳过 1 个" in p3.edits[0].summary,
              f"混写：新事件追加、已存在跳过 ({p3.edits[0].summary if p3.edits else p3.errors})")

        # 文件的引入（写入型合并）
        p = AE.plan_save_env(mission, [AE.EnvFile("env/dog_territories.xml")],
                             [AE.EnvTerritory(name="WildDog", typ="Herd",
                                              behavior="DZWolfGroupBeh", usable="dog_territories")])
        check(p.ok and len(p.edits) == 1 and p.edits[0].label == "cfgenvironment.xml",
              "plan_save_env：写入 cfgenvironment.xml")
        nt = p.edits[0].new_text
        check('\t\t<file path="env/dog_territories.xml" />' in nt
              and '\t\t<territory type="Herd" name="WildDog" behavior="DZWolfGroupBeh">' in nt
              and '\t\t\t<file usable="dog_territories" />' in nt
              and nt.index("env/dog_territories.xml") < nt.index('name="WildDog"') < nt.index("</territories>")
              and "<!-- 原版领地 -->" in nt and 'name="Wolf"' in nt,
              "文件的引入：file 行在已有 file 后、领地在 </territories> 前，原注释 / 原领地保留")
        check(nt.count("<!-- 动物事件：env/dog_territories.xml -->") == 1
              and nt.count("<!-- 动物事件：WildDog -->") == 1,
              "文件的引入：新增 file 行 / 领地类别上方写入注释")
        VE.apply_plan(p)
        raw = (mission / "cfgenvironment.xml").read_bytes()
        cmt_f = "\t\t<!-- 动物事件：env/dog_territories.xml -->\r\n".encode("utf-8")
        cmt_t = "\t\t<!-- 动物事件：WildDog -->\r\n".encode("utf-8")
        ins_file = b'\t\t<file path="env/dog_territories.xml" />\r\n'
        ins_terr = (b'\t\t<territory type="Herd" name="WildDog" behavior="DZWolfGroupBeh">\r\n'
                    b'\t\t\t<file usable="dog_territories" />\r\n'
                    b'\t\t</territory>\r\n')
        check(cmt_f in raw and cmt_t in raw and ins_file in raw and ins_terr in raw
              and raw.replace(cmt_f, b"").replace(cmt_t, b"").replace(ins_file, b"").replace(ins_terr, b"") == orig["cfgenvironment.xml"],
              "cfgenvironment.xml 逐字节保留：去掉注释、新增 file 行与领地块后与原文件完全一致（含 CRLF）")
        p2 = AE.plan_save_env(mission, [AE.EnvFile("env/dog_territories.xml")],
                              [AE.EnvTerritory(name="WildDog", typ="Herd",
                                               behavior="DZWolfGroupBeh", usable="dog_territories")])
        check(p2.ok and not p2.edits, f"同内容再保存：无改动 ({p2.notes})")
        p3 = AE.plan_save_env(mission, [AE.EnvFile("env/dog_territories.xml")],
                              [AE.EnvTerritory(name="WildDog", typ="Herd",
                                               behavior="DZDeerGroupBeh", usable="dog_territories")])
        nt3 = p3.edits[0].new_text if p3.edits else ""
        check(p3.ok and len(p3.edits) == 1 and nt3.count('name="WildDog"') == 1
              and nt3.count('behavior="DZDeerGroupBeh"') == 1
              and nt3.count('behavior="DZWolfGroupBeh"') == 1
              and "文件引入已存在跳过 1" in p3.edits[0].summary,
              f"同名领地原地替换、同 path file 跳过 ({p3.edits[0].summary if p3.edits else p3.notes})")

        # 活动区域整份写入
        terrs = [AE.Territory(color="3556750600",
                              zones=[AE.Zone(x="100", z="200", r="50"), AE.Zone(x="300", z="400", r="80")])]
        p = AE.plan_save_territory(mission, "env/dog_territories.xml", terrs)
        check(p.ok and p.edits[0].creates_file and p.edits[0].summary == "写入 1 个领地 / 2 个区域",
              "plan_save_territory：新建 env/dog_territories.xml")
        VE.apply_plan(p)
        tf = mission / "env" / "dog_territories.xml"
        check(tf.is_file() and AE.read_territories(tf)[0].zones[1].r == "80",
              "活动区域文件写盘并可读回")
        p2 = AE.plan_save_territory(mission, "env/dog_territories.xml", terrs)
        check(p2.ok and not p2.edits and any("没有变化" in n for n in p2.notes), "同内容再保存：无改动")
        bad = [
            ("xx/dog.xml", terrs, "必须放在 env/"),
            ("env/dog.txt", terrs, ".xml"),
            ("env/dog.xml", [], "至少添加 1 个领地"),
            ("env/dog.xml", [AE.Territory(zones=[AE.Zone(x="a", z="1", r="1")])], "必须是数字"),
            ("env/dog.xml", [AE.Territory(zones=[AE.Zone(x="1", z="1", r="0")])], "半径要大于 0"),
            ("env/dog.xml", [AE.Territory(zones=[AE.Zone(x="1", z="", r="1")])], "都要填"),
        ]
        for rel, ts, key in bad:
            pe = AE.plan_save_territory(mission, rel, ts)
            check(not pe.ok and any(key in e for e in pe.errors),
                  f"校验拦截：{key} ({pe.errors[:1]})")

        # 事件校验
        pe = AE.plan_save_events(mission, [AE.EventDraft(name="AnimalBad", children=[])])
        check(not pe.ok and any("至少要添加 1 种动物" in e for e in pe.errors), "校验：事件没有动物被拦下")
        pe = AE.plan_save_events(mission, [AE.EventDraft(name="1Bad", children=[AE.AnimalPick("Doggo_Wild1")])])
        check(not pe.ok and any("事件名只能用" in e for e in pe.errors), "校验：事件名不合法被拦下")
        pe = AE.plan_save_events(mission, [AE.EventDraft(name="AnimalBad", children=[AE.AnimalPick("Doggo_Wild1", 5, 2)])])
        check(not pe.ok and any("最少数量不能大于最多数量" in e for e in pe.errors), "校验：child 最少 > 最多被拦下")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] plans: 事件 / 活动区域 / 事件的引入 / 文件的引入 规划与写入")


# ---------------------------------------------------------------- 3) 状态 / 描述
def test_status():
    tmp = Path(tempfile.mkdtemp(prefix="dzc_animal_st_"))
    try:
        mission = tmp / "dayzOffline.chernarusplus"
        make_mission(mission)
        d = AE.EventDraft(name="AnimalWildDog", children=[AE.AnimalPick("Doggo_Wild1")])
        VE.apply_plan(AE.plan_save_events(mission, [d]))
        terrs = [AE.Territory(zones=[AE.Zone(x="1", z="2", r="3")])]
        VE.apply_plan(AE.plan_save_territory(mission, "env/dog_territories.xml", terrs))
        AE.upsert_bundle(mission, name="WildDog", events=["AnimalWildDog"],
                         event_file="MOD_events/BM_animal_events.xml",
                         territory_file="env/dog_territories.xml", territories=["WildDog"])
        st = AE.installed_bundles(mission)[0]
        check(not st.complete and st.missing_events == [] and st.territory_ok
              and st.coords_missing == ["AnimalWildDog"] and len(st.env_missing) == 2,
              f"缺事件引入 / 文件引入时 complete=False ({AE.describe_bundle(st)})")
        check(not AE.managed_events_path(mission).with_name("BM_animal_events.json").exists()
              and (mission / "BM_animal_events.json").is_file(), "清单写在包根 BM_animal_events.json")

        VE.apply_plan(AE.plan_save_coords(mission, [AE.CoordEntry("AnimalWildDog")]))
        VE.apply_plan(AE.plan_save_env(mission, [AE.EnvFile("env/dog_territories.xml")],
                                       [AE.EnvTerritory(name="WildDog", usable="dog_territories")]))
        st = AE.installed_bundles(mission)[0]
        check(st.complete and "完整" in AE.describe_bundle(st),
              f"四块齐了 complete=True ({AE.describe_bundle(st)})")
        check(AE.animal_suggestions_all(mission) and "Doggo_Wild1" in AE.animal_suggestions_all(mission),
              "动物类名建议含 Doggo_Wild1")
        defs = AE.event_defs_from_disk(mission)
        check("AnimalWildDog" in defs and defs["AnimalWildDog"][1] == "managed"
              and defs["AnimalWildDog"][0] == "MOD_events/BM_animal_events.xml",
              f"event_defs_from_disk 读到托管事件 ({defs.get('AnimalWildDog', ('', '', None))[:2]})")
        check(AE.animal_suggestions_all(mission).count("Animal_CanisLupus") == 1,
              "动物类名建议含原版 AnimalWolf 用过的 Animal_CanisLupus")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] status: 清单 / 状态 / 描述 / 建议")


# ---------------------------------------------------------------- 4) 多动物事件共用区域文件 + 删除逐字节还原
def test_share_and_delete():
    tmp = Path(tempfile.mkdtemp(prefix="dzc_animal_del_"))
    try:
        mission = tmp / "dayzOffline.chernarusplus"
        make_mission(mission)
        orig = snapshot_bytes(mission)
        terrs = [AE.Territory(zones=[AE.Zone(x="10", z="20", r="30")])]
        rel = "env/dog_territories.xml"

        def install(name: str, ev: str, terr_name: str, src: str = "") -> None:
            d = AE.EventDraft(name=ev, children=[AE.AnimalPick("Doggo_Wild1")])
            VE.apply_plan(AE.plan_save_events(mission, [d], bundle_name=name, source=src))
            VE.apply_plan(AE.plan_save_territory(mission, rel, terrs))
            VE.apply_plan(AE.plan_save_coords(mission, [AE.CoordEntry(ev)]))
            VE.apply_plan(AE.plan_save_env(mission, [AE.EnvFile(rel)],
                                           [AE.EnvTerritory(name=terr_name, usable="dog_territories")]))
            AE.upsert_bundle(mission, name=name, events=[ev], event_file="MOD_events/BM_animal_events.xml",
                             territory_file=rel, territories=[terr_name], source=src)

        install("A组", "AnimalWildDog", "WildDog", src="@DayZ-Dog")
        install("B组", "AnimalWildDogTwo", "WildDog2")
        sts = AE.installed_bundles(mission)
        check(len(sts) == 2 and all(s.complete for s in sts), "两组动物事件都装完整")
        mtxt = AE._read_text(AE.managed_events_path(mission))
        check(mtxt.count("<event ") == 2 and 'name="AnimalWildDog"' in mtxt
              and 'name="AnimalWildDogTwo"' in mtxt, "两个事件都在托管事件文件里")

        r1 = AE.delete_bundle(mission, "A组")
        check(r1.ok, f"delete_bundle A组 成功 ({r1.errors})")
        check(AE.managed_events_path(mission).is_file()
              and 'name="AnimalWildDog"' not in AE._read_text(AE.managed_events_path(mission))
              and 'name="AnimalWildDogTwo"' in AE._read_text(AE.managed_events_path(mission)),
              "A组 事件块剪掉，托管文件还在（B组 还在）")
        ce_txt = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
        check('name="BM_animal_events.xml"' in ce_txt, "托管文件没删空：CE 登记保留")
        check((mission / rel).is_file(), "活动区域文件被 B组 共用：不删")
        env_txt = (mission / "cfgenvironment.xml").read_text(encoding="utf-8-sig")
        check('name="WildDog"' not in env_txt and 'name="WildDog2"' in env_txt
              and 'path="env/dog_territories.xml"' in env_txt,
              "A组 领地块剪掉；file 行与 B组 领地保留")
        c_txt = (mission / "cfgeventspawns.xml").read_text(encoding="utf-8-sig")
        check('name="AnimalWildDog"' not in c_txt and 'name="AnimalWildDogTwo"' in c_txt,
              "A组 事件引入剪掉，B组 保留")
        check([s.name for s in AE.installed_bundles(mission)] == ["B组"]
              and AE.installed_bundles(mission)[0].complete,
              "清单只剩 B组 且仍完整")
        check(not any(e.name == "AnimalWildDog" for e in []) and r1.backups,
              "删除写入前有备份")

        r2 = AE.delete_bundle(mission, "B组")
        check(r2.ok, f"delete_bundle B组 成功 ({r2.errors})")
        now = snapshot_bytes(mission)
        check(now["cfgeventspawns.xml"] == orig["cfgeventspawns.xml"],
              "全部删除后 cfgeventspawns.xml 逐字节还原")
        check(now["cfgenvironment.xml"] == orig["cfgenvironment.xml"],
              "全部删除后 cfgenvironment.xml 逐字节还原")
        check(now["cfgeconomycore.xml"] == orig["cfgeconomycore.xml"],
              "全部删除后 cfgeconomycore.xml 逐字节还原（CE 块与登记一并去掉）")
        check(not AE.managed_events_path(mission).exists(), "托管事件文件删空后移除")
        check(not (mission / rel).exists(), "活动区域文件没人共用后移除（有备份）")
        check(AE.load_manifest(mission)["bundles"] == [], "清单清空")
        check(any(".bak_" in b.name for b in r2.backups), f"删除前备份 ({[b.name for b in r2.backups][:3]})")
        check(AE.delete_bundle(mission, "不存在").ok is False, "删除不存在的组返回失败")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] share/delete: 共用不误删 + 删除逐字节还原")


# ---------------------------------------------------------------- 6) 识别预设模组（狗狗事件）
MINI_TERR = (
    "<?xml version='1.0' encoding='UTF-8'?>\n"
    "<territory-type>\n"
    '    <territory color="3556750600">\n'
    '        <zone name="Zone_dog" smin="0" smax="0" dmin="0" dmax="0" x="100" z="200" r="30" />\n'
    "    </territory>\n"
    "</territory-type>\n"
)
MINI_EVENTS = (
    '<events>\n'
    '    <event name="AnimalWildDog">\n'
    '        <nominal>6</nominal>\n'
    '        <children>\n'
    '            <child lootmax="0" lootmin="0" max="1" min="0" type="Doggo_Wild1"/>\n'
    '        </children>\n'
    '    </event>\n'
    '    <event name="AnimalCar">\n'
    '        <nominal>1</nominal>\n'
    '        <children>\n'
    '            <child lootmax="0" lootmin="0" max="1" min="0" type="OffroadHatchback"/>\n'
    '        </children>\n'
    '    </event>\n'
    '</events>\n'
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_preset_identify():
    if not HAS_DOG:
        print("[SKIP] @DayZ-Dog 不存在，跳过识别预设模组断言")
        return
    tmp = Path(tempfile.mkdtemp(prefix="dzc_animal_preset_"))
    try:
        # ---- 1) 真实模组识别（Cherno 匹配 / 别名 / 未知地图跳过）
        found, skipped = AE.scan_preset_dog_mods([("@DayZ-Dog", DOG)], "dayzOffline.chernarusplus", {})
        check(len(found) == 1 and not skipped and found[0].ok, "识别 @DayZ-Dog：1 个候选")
        c = found[0]
        check(c.event_names == ["AnimalWildDog"] and [x.name for x in c.coords] == ["AnimalWildDog"],
              f"只识别到狗事件 AnimalWildDog ({c.event_names})")
        check(c.territory_path.name == "dog_territories_Cherno.xml" and c.map_matched
              and c.territory_rel == "env/dog_territories.xml" and c.n_territories == 127 and c.n_zones == 355,
              "活动区域：匹配当前地图 dog_territories_Cherno.xml → env/dog_territories.xml（127 领地 / 355 区域）")
        check([f.path for f in c.env_files] == ["env/dog_territories.xml"]
              and [(t.name, t.typ, t.behavior, t.usable) for t in c.env_terrs]
              == [("WildDog", "Herd", "DZWolfGroupBeh", "dog_territories")],
              "文件的引入只取引用活动区域的那一条 file + territory")
        check(c.missing_events == ["AnimalWildDog"] and c.disk_event_file == "",
              "经济核心里还没有该事件 → 标记为将写入")
        desc = AE.describe_dog_candidate(c)
        check("未在经济核心" in desc and "dog_territories_Cherno.xml" in desc and "WildDog" in desc,
              "识别说明包含事件 / 活动区域 / 两处引入")
        f2, _s2 = AE.scan_preset_dog_mods([("@DayZ-Dog", DOG)], "dayzOffline.enoch", {})
        check(len(f2) == 1 and f2[0].territory_path.name == "dog_territories_Livonia.xml",
              "地图别名：dayzOffline.enoch → dog_territories_Livonia.xml")
        f3, s3 = AE.scan_preset_dog_mods([("@DayZ-Dog", DOG)], "dayzOffline.custommap", {})
        check(not f3 and len(s3) == 1 and "没有匹配当前地图" in s3[0].reason,
              f"未知地图不硬套：跳过并说明原因 ({s3[0].reason[:24]})")

        # ---- 2) 诱饵模组：不是狗狗那一套的都不识别
        mods_root = tmp / "mods"
        weather = mods_root / "@Weather"
        _write(weather / "cfgenvironment.xml", ENV_TEXT)
        _write(weather / "events.xml", MINI_EVENTS)
        _write(weather / "cfgeventspawns.xml", '<eventposdef><event name="AnimalWildDog" /></eventposdef>')
        fake = mods_root / "@FakeDog"
        _write(fake / "dog_territories" / "dog_territories_Cherno.xml", MINI_TERR)
        _write(fake / "dog_territories" / "events.xml", MINI_EVENTS)
        _write(fake / "dog_territories" / "cfgeventspawns.xml",
               '<eventposdef><event name="AnimalWildDog" /></eventposdef>')
        _write(fake / "dog_territories" / "cfgenvironment.xml",
               '<env><territories><file path="env/other.xml" />'
               '<territory type="Herd" name="Other" behavior="DZWolfGroupBeh">'
               '<file usable="other" /></territory></territories></env>')
        mixed = mods_root / "@MixedDog"
        _write(mixed / "dog_territories" / "dog_territories_Cherno.xml", MINI_TERR)
        _write(mixed / "dog_territories" / "events.xml", MINI_EVENTS)
        _write(mixed / "dog_territories" / "cfgeventspawns.xml",
               '<eventposdef>\n\t<event name="AnimalWildDog" />\n\t<event name="CarThing" />\n'
               '</eventposdef>\n')
        _write(mixed / "dog_territories" / "cfgenvironment.xml",
               '<env><territories>\n'
               '\t<file path="env/dog_territories.xml" />\n'
               '\t<file path="env/weather.xml" />\n'
               '\t<territory type="Herd" name="WildDog" behavior="DZWolfGroupBeh">'
               '<file usable="dog_territories" /></territory>\n'
               '\t<territory type="Herd" name="Weather" behavior="DZDeerGroupBeh">'
               '<file usable="weather" /></territory>\n'
               '</territories></env>')
        found2, skipped2 = AE.scan_preset_dog_mods(
            [("@Weather", weather), ("@FakeDog", fake), ("@MixedDog", mixed)],
            "dayzOffline.chernarusplus", {})
        sk = {s.mod: s.reason for s in skipped2}
        check(len(found2) == 1 and found2[0].mod == "@MixedDog",
              f"只识别 @MixedDog，诱饵都跳过 ({[f.mod for f in found2]})")
        check("没有 dog_territories" in sk.get("@Weather", ""), "@Weather 跳过：没有 dog_territories 那一套")
        check("没有引用 env/dog_territories.xml" in sk.get("@FakeDog", ""),
              "@FakeDog 跳过：cfgenvironment 没引用活动区域")
        m = found2[0]
        check(m.event_names == ["AnimalWildDog"] and [x.name for x in m.coords] == ["AnimalWildDog"],
              f"混合模组只取动物事件，不取 AnimalCar / CarThing ({m.event_names})")
        check([f.path for f in m.env_files] == ["env/dog_territories.xml"]
              and [t.name for t in m.env_terrs] == ["WildDog"],
              "混合 cfgenvironment 只取 dog_territories 的 file 行与领地（不取 weather）")

        # ---- 3) 一键添加：事件不在经济核心 → 四块一起写，删除逐字节还原
        mission = tmp / "mp1"
        make_mission(mission)
        orig = snapshot_bytes(mission)
        plan, meta = AE.plan_import_dog_mod(mission, c, bundle_name="WildDog")
        check(plan.ok and meta["events"] == ["AnimalWildDog"] and meta["territory_file"] == "env/dog_territories.xml"
              and meta["territories"] == ["WildDog"],
              "一键添加计划：事件 / 活动区域 / 领地清单正确")
        kinds = sorted(e.label for e in plan.edits)
        check(kinds == sorted(["MOD_events/BM_animal_events.xml", "cfgeconomycore.xml",
                               "env/dog_territories.xml", "cfgeventspawns.xml", "cfgenvironment.xml"]),
              f"一键添加写入 5 个文件 ({kinds})")
        res = VE.apply_plan(plan)
        check(res.ok and (mission / "env" / "dog_territories.xml").is_file()
              and (mission / "MOD_events" / "BM_animal_events.xml").is_file(),
              "一键添加写入成功")
        AE.upsert_bundle(mission, name="WildDog", events=meta["events"], event_file="MOD_events/BM_animal_events.xml",
                         territory_file=meta["territory_file"], territories=meta["territories"],
                         source=meta["source"])
        st = AE.installed_bundles(mission)
        check(len(st) == 1 and st[0].complete and st[0].event_file == "MOD_events/BM_animal_events.xml",
              f"一键添加后清单状态完整 ({AE.describe_bundle(st[0]) if st else '无'})")
        env_txt = (mission / "cfgenvironment.xml").read_text(encoding="utf-8-sig")
        check('path="env/dog_territories.xml"' in env_txt and 'name="WildDog"' in env_txt
              and 'name="Wolf"' in env_txt,
              "cfgenvironment.xml 写入 file + 领地且保留原版 Wolf")
        del_res = AE.delete_bundle(mission, "WildDog")
        check(del_res.ok and snapshot_bytes(mission) == orig
              and not (mission / "env" / "dog_territories.xml").exists()
              and not (mission / "MOD_events" / "BM_animal_events.xml").exists()
              and AE.load_manifest(mission)["bundles"] == [],
              "删除后三份写入型文件逐字节还原、活动区域 / 托管事件文件 / 清单清掉")

        # ---- 4) 事件已由「安装经济核心文件」配好 → 不重写事件文件，只复制活动区域 + 两处引入
        mission2 = tmp / "mp2"
        make_mission(mission2)
        orig2 = snapshot_bytes(mission2)
        ep = AE.plan_save_events(mission2, c.event_defs, bundle_name="预装", source="CE 预装")
        eres = VE.apply_plan(ep)
        managed = mission2 / "MOD_events" / "BM_animal_events.xml"
        managed_before = managed.read_bytes()
        ce_before = (mission2 / "cfgeconomycore.xml").read_bytes()
        defs2 = AE.event_defs_from_disk(mission2)
        check(eres.ok and "AnimalWildDog" in defs2, "预装事件：经济核心已登记并读到 AnimalWildDog")
        f4, _s4 = AE.scan_preset_dog_mods([("@DayZ-Dog", DOG)], "dayzOffline.chernarusplus", defs2)
        c4 = f4[0]
        check(not c4.missing_events and c4.disk_event_file == "MOD_events/BM_animal_events.xml"
              and "已在经济核心" in AE.describe_dog_candidate(c4),
              "识别结果：事件已在经济核心，直接关联不重写")
        plan2, meta2 = AE.plan_import_dog_mod(mission2, c4, bundle_name="WildDog")
        labels2 = sorted(e.label for e in plan2.edits)
        check(plan2.ok and labels2 == sorted(["env/dog_territories.xml", "cfgeventspawns.xml",
                                              "cfgenvironment.xml"]),
              f"已配好事件时只写活动区域 + 两处引入（不碰事件文件 / CE）({labels2})")
        res2 = VE.apply_plan(plan2)
        AE.upsert_bundle(mission2, name="WildDog", events=meta2["events"], event_file=meta2["event_file"],
                         territory_file=meta2["territory_file"], territories=meta2["territories"],
                         source=meta2["source"])
        st2 = AE.installed_bundles(mission2)
        check(res2.ok and st2[0].complete and managed.read_bytes() == managed_before
              and (mission2 / "cfgeconomycore.xml").read_bytes() == ce_before,
              "事件文件与 CE 逐字节未动，清单状态完整")
        del2 = AE.delete_bundle(mission2, "WildDog")
        check(del2.ok and snapshot_bytes(mission2) == orig2 and not managed.exists()
              and not (mission2 / "env" / "dog_territories.xml").exists(),
              "删除后经济核心 / 坐标 / 环境逐字节还原，托管事件文件与活动区域清掉")

        # ---- 5) 不勾选安装事件文件 → 只写活动区域 + 两处引入，清单标记事件缺失
        mission3 = tmp / "mp3"
        make_mission(mission3)
        orig3 = snapshot_bytes(mission3)
        plan3, meta3 = AE.plan_import_dog_mod(mission3, c, bundle_name="NoEv", install_event=False)
        labels3 = sorted(e.label for e in plan3.edits)
        check(plan3.ok and meta3["install_event"] is False
              and labels3 == sorted(["env/dog_territories.xml", "cfgeventspawns.xml", "cfgenvironment.xml"]),
              f"不安装事件文件：只写活动区域 + 两处引入 ({labels3})")
        check("未勾选安装事件文件" in " ".join(plan3.notes) and "不安装，仅关联" in AE.describe_dog_candidate(c, False),
              "不安装事件文件：说明与提示写明未安装")
        res3 = VE.apply_plan(plan3)
        AE.upsert_bundle(mission3, name="NoEv", events=meta3["events"], event_file=meta3["event_file"],
                         territory_file=meta3["territory_file"], territories=meta3["territories"],
                         source=meta3["source"])
        st3 = AE.installed_bundles(mission3)
        check(res3.ok and not (mission3 / "MOD_events" / "BM_animal_events.xml").exists()
              and st3 and st3[0].missing_events == ["AnimalWildDog"] and not st3[0].complete,
              "不安装事件文件：事件未写入经济核心，清单标记缺失")
        del3 = AE.delete_bundle(mission3, "NoEv")
        check(del3.ok and snapshot_bytes(mission3) == orig3,
              "不安装事件文件后删除同样逐字节还原")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] preset: 识别预设模组 / 诱饵跳过 / 一键添加 / 已配好事件不重写 / 删除还原")


# ---------------------------------------------------------------- 5) 界面 + 配置页接入
def test_ui():
    if not HAS_DOG:
        print("[SKIP] @DayZ-Dog 不存在，跳过界面断言")
        return
    tmp = Path(tempfile.mkdtemp(prefix="dzc_animal_ui_"))
    try:
        data = tmp / "data"
        data.mkdir()
        srv = tmp / "DayZServer"
        srv.mkdir()
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        (srv / "serverDZ.cfg").write_text(
            'hostname = "t";\nclass Missions {\n    template="dayzOffline.chernarusplus";\n};\n',
            encoding="utf-8")
        mission = srv / "mpmissions" / "dayzOffline.chernarusplus"
        make_mission(mission)
        # 已挂载（预设）模组：真实 @DayZ-Dog 的 dog_territories + 一个诱饵 @NotDog
        shutil.copytree(DOG / "dog_territories", srv / "@DayZ-Dog" / "dog_territories")
        _write(srv / "@NotDog" / "cfgenvironment.xml", ENV_TEXT)
        orig = snapshot_bytes(mission)
        (data / core.SETTINGS_JSON).write_text(json.dumps({
            "server_root": str(srv), "workspace_mode": "server", "port": "2302",
        }), encoding="utf-8")

        orig_q = QMessageBox.question
        orig_warn = QMessageBox.warning
        win = window_v2.MainWindow(data)
        notices: list[tuple] = []
        changed: list[int] = []
        try:
            snapshots.set_write_guard(None)
            QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
            QMessageBox.warning = staticmethod(lambda *a, **k: 0)
            win._select_func("map")
            pmc = win.page_mapcfg
            pmc.bind(win.ws)
            inner = pmc.inner
            lst = inner.list
            row = -1
            for i in range(lst.count()):
                d = lst.item(i).data(Qt.ItemDataRole.UserRole) or {}
                if d.get("kind") == "feature" and d.get("name") == "动物事件":
                    row = i
                    break
            check(row >= 0, "地图配置功能列表含「动物事件」")
            names = [lst.item(i).text() for i in range(lst.count())]
            check("动物事件" in names and "载具事件" in names and "EXP 安装" in names,
                  f"功能列表同时保留载具事件 / 动物事件 / EXP 安装 ({names})")
            lst.setCurrentRow(row)
            page = inner.animal_page
            page.notice.connect(lambda lv, tx: notices.append((lv, tx)))
            page.filesChanged.connect(lambda: changed.append(1))
            check(inner.is_animal_item(), "选中「动物事件」后 is_animal_item() = True")
            check(inner.stack.currentWidget() is page, "工作区切到 AnimalEventPage")
            check(inner.btn_save.isHidden() and inner.modes.isHidden()
                  and inner.ce_toolbar.isHidden() and inner.search_bar.isHidden()
                  and inner.vehicle_page.head.isHidden(),
                  "动物事件页隐藏模式栏 / 保存按钮 / 经济核心工具行 / 搜索栏 / 载具事件文件条")
            check(inner.p_detail.hint_label.text() == "动物事件 · 事件 → 活动区域 → 引入",
                  f"详情标题提示 ({inner.p_detail.hint_label.text()})")
            check(page.tabs.buttons[0].text() == "动物事件" and page.tabs.buttons[1].text() == "动物活动区域"
                  and page.tabs.buttons[2].text() == "事件的引入" and page.tabs.buttons[3].text() == "文件的引入"
                  and page.stack.count() == 4,
                  "四个选项卡：动物事件 / 动物活动区域 / 事件的引入 / 文件的引入")
            check(page.table_title.text() == "动物事件表" and page.event_list.count() == 0,
                  "左侧动物事件表初始为空")
            check(page.btn_new_event.text() == "新建" and page.btn_delete_event.text() == "删除",
                  "动物事件表底部有「新建」「删除」")

            # 关联 @DayZ-Dog → 载入四页签（内存，不写盘）
            page._start_link_import(dog_payload())
            check(page.event_list.count() == 1 and page.event_list.item(0).text() == "WildDog",
                  f"关联后动物事件表出现 WildDog ({page.event_list.count()})")
            check(len(page.event_cards) == 1 and page.event_cards[0].mini.text().startswith("动物 35 种"),
                  f"第 1 页：1 张事件卡片，动物 35 种 ({page.event_cards[0].mini.text()})")
            check(len(page.terr_cards) == 127
                  and sum(c.filled_zone_count() for c in page.terr_cards) == 355
                  and page.ed_territory_rel.text() == "env/dog_territories.xml",
                  "第 2 页：127 个领地 / 355 个区域，写入路径 env/dog_territories.xml")
            check([r["edit"].text() for r in page.coord_rows] == ["AnimalWildDog"]
                  and page.coord_rows[0]["tag"].text() == "将追加",
                  "第 3 页：事件引入 AnimalWildDog（将追加）")
            check([r["edit"].text() for r in page.env_file_rows] == ["env/dog_territories.xml"]
                  and [(r["name"].text(), r["typ"].text(), r["behavior"].text(), r["usable"].text())
                       for r in page.env_terr_rows] == [("WildDog", "Herd", "DZWolfGroupBeh", "dog_territories")],
                  "第 4 页：文件引入 env/dog_territories.xml + 领地 WildDog")
            check(page.env_file_rows[0]["tag"].text() == "将追加"
                  and page.env_terr_rows[0]["tag"].text() == "将追加",
                  "第 4 页状态标签：将追加")
            check(page._active.origin == "draft" and not changed
                  and any("已关联载入" in tx for _lv, tx in notices),
                  "关联只是载入内存：草稿行、没有写盘（只有载入通知）")
            check(not (mission / "env" / "dog_territories.xml").exists()
                  and snapshot_bytes(mission) == orig, "关联后磁盘未变")

            # 展开 / 折叠卡片
            card = page.terr_cards[0]
            card.set_expanded(True)
            check(len(card.zone_rows) == len(card._seed.zones) and card.zone_rows[0]["x"].text() != "",
                  f"领地卡片展开建出区域行 ({len(card.zone_rows)})")
            card.set_expanded(False)
            ec = page.event_cards[0]
            ec.set_expanded(True)
            check(ec.ed_name.text() == "AnimalWildDog" and len(ec.animal_rows) == 35
                  and ec.animal_rows[0]["combo"].currentText() == "Doggo_Wild1",
                  "事件卡片展开：事件名与 35 种动物")
            ec.set_expanded(0)

            # 四页逐项保存
            page._click_save_events()
            check(page._active is not None and page._active.origin == "saved"
                  and page._active.name == "WildDog" and page.tabs.current_index() == 1,
                  "第 1 页保存后登记成已保存行并切到「动物活动区域」")
            check((mission / "MOD_events" / "BM_animal_events.xml").is_file()
                  and page._active.event_file == "MOD_events/BM_animal_events.xml",
                  "事件写进 MOD_events/BM_animal_events.xml")
            check(len(page.terr_cards) == 127,
                  "第 1 页保存后第 2 页仍保留关联载入的 127 个领地（暂存内容没丢）")
            page._click_save_territory()
            check((mission / "env" / "dog_territories.xml").is_file()
                  and page._active.status.territory_ok
                  and page._active.status.n_territories == 127 and page._active.status.n_zones == 355,
                  "第 2 页保存：活动区域 127 领地 / 355 区域")
            page._click_save_coords()
            check(not page._active.status.coords_missing, "第 3 页保存：事件引入完整")
            page._click_save_env()
            check(page._active.complete and page._row_color(page._active).name().lower() == T.TEXT.lower(),
                  f"第 4 页保存：四块齐全 complete=True，行标正文色 ({AE.describe_bundle(page._active.status)})")
            check(not page._active.status.env_missing, "文件引入完整")
            check(len(changed) >= 4 and any(lv == "ok" and "已保存" in tx for lv, tx in notices),
                  f"保存触发 filesChanged 与通知 ({len(changed)} / {len(notices)})")
            ce_txt = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
            check('name="BM_animal_events.xml" type="events"' in ce_txt, "CE 已登记动物事件文件")
            env_txt = (mission / "cfgenvironment.xml").read_text(encoding="utf-8-sig")
            check('path="env/dog_territories.xml"' in env_txt and 'name="WildDog"' in env_txt
                  and 'name="Wolf"' in env_txt, "cfgenvironment.xml 已引入文件与领地且保留原版领地")

            # 再次保存（同内容）→ 无改动提示
            page.tabs.set_current(1)
            page._click_save_territory()
            check("无需写入" in page.status2.text() or "没有变化" in page.status2.text(),
                  f"同内容再保存：提示无需写入 ({page.status2.text()[:40]})")

            # 删除（整组清理，逐字节还原）
            page.tabs.set_current(0)
            page._on_delete_clicked()
            check(page.event_list.count() == 0, "删除后动物事件表清空")
            check(snapshot_bytes(mission) == orig,
                  "删除后 cfgeconomycore / cfgeventspawns / cfgenvironment 逐字节还原")
            check(not (mission / "env" / "dog_territories.xml").exists()
                  and not (mission / "MOD_events" / "BM_animal_events.xml").exists()
                  and AE.load_manifest(mission)["bundles"] == [],
                  "删除后活动区域文件 / 托管事件文件 / 清单记录全部清掉")

            # 新建空白 → 手工填 → 保存 → 删除
            page._start_new_event("测试组")
            check(page.event_list.count() == 1 and page._active.origin == "draft"
                  and len(page.event_cards) == 1 and page.event_cards[0].expanded,
                  "新建空白动物事件：草稿行 + 展开第一张事件卡片")
            c = page.event_cards[0]
            c.ed_name.setText("AnimalTestX")
            c.animal_rows[0]["combo"].setEditText("Doggo_Wild1")
            c.animal_rows[0]["min"].setValue(0)
            c.animal_rows[0]["max"].setValue(2)
            page._click_save_events()
            check(page._active is not None and page._active.origin == "saved"
                  and page._active.events == ["AnimalTestX"],
                  "新建保存：AnimalTestX 进清单")
            mtxt = AE._read_text(AE.managed_events_path(mission))
            check('name="AnimalTestX"' in mtxt and 'max="2" min="0" type="Doggo_Wild1"' in mtxt,
                  "新建保存：事件块写进托管事件文件（child max=2 min=0）")
            check(bool(page.event_cards) and page.event_cards[0].saved
                  and page.event_cards[0].tag.text() == "已写入",
                  "保存后卡片变为「已写入」")
            page._on_delete_clicked()
            check(page.event_list.count() == 0 and snapshot_bytes(mission) == orig,
                  "新建组删除后同样逐字节还原")

            # 识别预设模组：扫描已挂载模组 → 弹窗识别 → 添加（一键写盘）→ 删除还原
            mods = page._preset_mod_dirs()
            check([m for m, _p in mods] == ["@DayZ-Dog", "@NotDog"],
                  f"识别扫描当前已挂载（预设）模组 ({[m for m, _p in mods]})")
            dlg = AP._PresetDogDialog(page, page._map_name, mods, {})
            check(len(dlg.found) == 1 and dlg.found[0].mod == "@DayZ-Dog"
                  and len(dlg.skipped) == 1 and dlg.skipped[0].mod == "@NotDog",
                  "识别弹窗：只认出 @DayZ-Dog，@NotDog 跳过")
            check(dlg.cmb_mod.count() == 1 and dlg.ed_name.text() == "WildDog"
                  and dlg.btn_ok.isEnabled() and "未在经济核心" in dlg.lbl_info.text()
                  and "dog_territories_Cherno.xml" in dlg.lbl_info.text(),
                  "识别弹窗：自动填组名 WildDog、按钮可用、说明含活动区域与事件状态")
            check(dlg.cb_event.isEnabled() and dlg.cb_event.isChecked()
                  and "安装事件文件" in dlg.cb_event.text()
                  and "@NotDog" not in dlg.lbl_info.text()
                  and "其它未识别" not in dlg.lbl_info.text(),
                  "识别弹窗：事件未在经济核心 → 勾选框可用且默认勾选；不逐个列出未识别模组")
            dlg.cb_event.setChecked(False)
            check("不安装，仅关联" in dlg.lbl_info.text(), "取消勾选 → 说明改为不安装")
            dlg.cb_event.setChecked(True)
            dlg._on_ok()
            payload = dlg.payload
            check(payload is not None and payload["name"] == "WildDog" and payload["cand"].ok
                  and payload["install_event"] is True,
                  "识别弹窗点「添加」→ 返回组名 + 识别结果 + 安装事件文件")
            dlg_none = AP._PresetDogDialog(page, page._map_name, [mods[1]], {})
            check(not dlg_none.found and dlg_none.cb_event.isHidden()
                  and "未在当前已挂载的" in dlg_none.lbl_info.text()
                  and "@NotDog" not in dlg_none.lbl_info.text() and "没有 dog_territories" not in dlg_none.lbl_info.text(),
                  "识别弹窗：没识别到只给通用提示，不点名具体模组")
            md = AP._NewModeDialog(page)
            check(md.opt_new is not None and md.opt_preset is not None and md.opt_link is not None,
                  "新建模式弹窗：新建 / 识别预设模组 / 关联模组目录 三选一")
            orig_choose, orig_ask = page._choose_new_mode, page._ask_preset_dog
            try:
                page._choose_new_mode = lambda: "preset"
                page._ask_preset_dog = lambda: payload
                page._on_new_clicked()
            finally:
                page._choose_new_mode, page._ask_preset_dog = orig_choose, orig_ask
            check(page.event_list.count() == 1 and page._active is not None
                  and page._active.origin == "saved" and page._active.name == "WildDog"
                  and page._active.complete,
                  "识别添加后：动物事件表出现 WildDog 且四块齐全")
            check((mission / "env" / "dog_territories.xml").is_file()
                  and len(page.terr_cards) == 127 and page._active.status.n_zones == 355,
                  "识别添加：活动区域已复制到 env/dog_territories.xml（127 领地 / 355 区域）")
            env_txt2 = (mission / "cfgenvironment.xml").read_text(encoding="utf-8-sig")
            coords_txt2 = (mission / "cfgeventspawns.xml").read_text(encoding="utf-8-sig")
            check('path="env/dog_territories.xml"' in env_txt2 and 'name="WildDog"' in env_txt2
                  and 'name="Wolf"' in env_txt2 and '<event name="AnimalWildDog" />' in coords_txt2,
                  "识别添加：事件引入 / 文件引入写进对应文件，原版领地保留")
            check(any(lv == "ok" and "已识别并添加" in tx for lv, tx in notices),
                  "识别添加触发通知")
            dlg_done = AP._PresetDogDialog(page, page._map_name, mods, AE.event_defs_from_disk(mission))
            check(not dlg_done.cb_event.isEnabled() and dlg_done.cb_event.isChecked()
                  and "无需安装" in dlg_done.cb_event.text()
                  and "已在经济核心" in dlg_done.lbl_info.text(),
                  "事件已在经济核心：勾选框置灰且显示无需安装")
            page._on_delete_clicked()
            check(page.event_list.count() == 0 and snapshot_bytes(mission) == orig
                  and not (mission / "env" / "dog_territories.xml").exists(),
                  "识别添加的动物事件删除后逐字节还原")
        finally:
            QMessageBox.question = orig_q
            QMessageBox.warning = orig_warn
            snapshots.set_write_guard(None)
            try:
                win.close()
            except Exception:
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] ui: 功能列表 / 四页签 / 关联载入 / 四页保存 / 删除 / 新建")


def test_comments():
    """事件名 / 组名注释：只写我们自己起的名，开头一行、写入条目上方一行。"""
    check(VE.event_comment(["PuppyEvent"], "动物事件", group="小狗事件")
          == "<!-- 动物事件：小狗事件（PuppyEvent） -->", "注释：组名 + 事件名")
    check(VE.event_comment(["小狗事件"], "动物事件") == "<!-- 动物事件：小狗事件 -->",
          "注释：自己起的名就是事件名时直接写")
    head = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
            "<events>\n</events>\n")
    cmt = "<!-- 动物事件：小狗事件（PuppyEvent） -->"
    h1 = VE.apply_header_comment(head, cmt)
    h2 = VE.apply_header_comment(h1, cmt)
    check(h1.splitlines()[:2] == [head.splitlines()[0], cmt] and h2 == h1,
          "开头注释：放在 XML 声明之后，重复保存不叠加")
    check(VE.apply_header_comment(h1, "") == head, "开头注释：事件删空后可去掉注释行")

    tmp = Path(tempfile.mkdtemp(prefix="dzc_animal_cmt_"))
    try:
        m = tmp / "mp"
        m.mkdir()
        (m / "cfgeventspawns.xml").write_bytes(
            ('\ufeff<?xml version="1.0" encoding="UTF-8"?>\r\n<eventposdef>\r\n'
             '\t<event name="Other">\r\n\t\t<pos x="1" z="2" a="0"/>\r\n\t</event>\r\n'
             '</eventposdef>\r\n').encode("utf-8"))
        p = AE.plan_save_events(m, [AE.EventDraft(name="PuppyEvent", children=[AE.AnimalPick("Doggo_Wild1")])],
                                bundle_name="小狗事件")
        check(p.ok and any(e.kind == "events" for e in p.edits), f"注释测试：计划写事件 ({p.errors[:1]})")
        VE.apply_plan(p)
        ev = (m / "MOD_events" / "BM_animal_events.xml").read_text(encoding="utf-8-sig").splitlines()
        check(ev[0].startswith("<?xml") and ev[1].strip() == cmt,
              f"事件文件开头注释放在声明之后：{ev[:2]}")
        ce = (m / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
        check(cmt in ce and 'name="BM_animal_events.xml"' in ce,
              "cfgeconomycore 登记条目上方也有事件注释")
        p2 = AE.plan_save_events(m, [AE.EventDraft(name="PuppyEvent", children=[AE.AnimalPick("Doggo_Wild1")], nominal=9)],
                                 bundle_name="小狗事件")
        VE.apply_plan(p2)
        ev2 = (m / "MOD_events" / "BM_animal_events.xml").read_text(encoding="utf-8-sig")
        check(ev2.count("<!-- 动物事件：") == 1 and cmt in ev2,
              "重复保存：开头注释原地更新不叠加")

        pc = AE.plan_save_coords(m, [AE.CoordEntry("PuppyEvent", True)], group="小狗事件")
        VE.apply_plan(pc)
        raw = (m / "cfgeventspawns.xml").read_bytes()
        cfmt = ("\t" + cmt + "\r\n").encode("utf-8")
        check(raw.startswith(b"\xef\xbb\xbf") and cfmt in raw
              and b'\t<event name="PuppyEvent" />\r\n' in raw,
              "cfgeventspawns 条目上方带组名注释，BOM/CRLF 不变")

        pe = AE.plan_save_env(m, [AE.EnvFile("env/dog_territories.xml")],
                              [AE.EnvTerritory(name="WildDog", usable="dog_territories")],
                              events=["PuppyEvent"], group="小狗事件")
        VE.apply_plan(pe)
        env = (m / "cfgenvironment.xml").read_text(encoding="utf-8-sig")
        check(env.count(cmt) == 2, f"cfgenvironment 的 file 行与领地类别上方都有注释 ({env.count(cmt)})")

        ty = AE.plan_save_territory(m, "env/dog_territories.xml",
                                    [AE.Territory(zones=[AE.Zone(x="1", z="2", r="3", name="PuppyEvent")])],
                                    events=["PuppyEvent"], group="小狗事件")
        VE.apply_plan(ty)
        tl = (m / "env" / "dog_territories.xml").read_text(encoding="utf-8").splitlines()
        check(tl[0].startswith("<?xml") and tl[1].strip() == cmt,
              f"活动区域文件开头也有事件注释：{tl[:2]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] comments: 事件文件开头 / 写入型条目注释（只写我们的事件名 / 组名）")


if __name__ == "__main__":
    test_parse()
    test_plans()
    test_status()
    test_share_and_delete()
    test_preset_identify()
    test_ui()
    test_comments()
    if FAILS:
        print(f"结果：{len(FAILS)} 项未通过")
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("结果：全部通过")
