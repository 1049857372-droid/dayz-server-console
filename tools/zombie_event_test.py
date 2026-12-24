"""回归：地图配置 ·「丧尸事件」（zombie_event 纯逻辑 + ZombieEventPage 界面 + 配置页接入）。

运行：python tools/zombie_event_test.py
"""
import copy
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

from app import core, snapshots, theme_v2 as T, vehicle_event as VE, window_v2  # noqa: E402
from app import zombie_event as ZE  # noqa: E402
from app import zombie_page as ZP  # noqa: E402
from app.animal_event import CoordEntry, EnvFile, EnvTerritory, EventDraft, Zone  # noqa: E402

app = QApplication.instance() or QApplication([])
FAILS: list[str] = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


REAL_MAP = Path("D:/game/DAYZ_模组工作区/DayZServer/mpmissions/dayzOffline.chernarusplus")
MAP_FILES = ("db/events.xml", "cfgeventspawns.xml", "cfgenvironment.xml",
             "cfgeconomycore.xml", "env/zombie_territories.xml")
HAS_REAL = all((REAL_MAP / r).is_file() for r in MAP_FILES)
REL = ZE.DEFAULT_TERRITORY_REL


def make_mission(mission: Path) -> None:
    """只拷这 5 个地图文件（真实原版内容），不拷整个地图目录。"""
    for rel in MAP_FILES:
        dst = mission.joinpath(*rel.split("/"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REAL_MAP.joinpath(*rel.split("/")), dst)


def snapshot_bytes(mission: Path) -> dict:
    """地图目录逐文件字节（排除丧尸事件清单与所有 .bak_ 备份）。"""
    out: dict = {}
    for p in sorted(mission.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(mission).parts
        if (".bak_" in p.name or p.name == ZE.MANIFEST_FILE
                or (rel_parts and rel_parts[0] == "备份")):
            continue
        out[p.relative_to(mission).as_posix()] = p.read_bytes()
    return out


# ---------------------------------------------------------------- 1) 纯逻辑：真实原版地图往返
def test_logic():
    if not HAS_REAL:
        print("[SKIP] 真实地图不存在，跳过纯逻辑断言")
        return
    tmp = Path(tempfile.mkdtemp(prefix="dzc_zombie_logic_"))
    try:
        m = tmp / "mp"
        make_mission(m)
        orig = snapshot_bytes(m)

        # 列表 / 建议 / env 默认
        lst = ZE.list_zombie_events(m)
        names = [s.name for s in lst]
        check(len(lst) >= 17 and "InfectedVillage" in names and "InfectedVillageTier1" in names,
              f"识别原版 Infected* 事件（{len(lst)} 个）")
        v = next(s for s in lst if s.name == "InfectedVillage")
        check(v.n_zones > 0 and v.n_children > 0 and v.origin in ("db", "MOD_events"),
              f"InfectedVillage 摘要：{ZE.describe_summary(v)}")
        sugs = ZE.zombie_suggestions(m)
        check(len(sugs) > 5 and len(set(sugs)) == len(sugs)
              and any(x.startswith("ZmbM_") for x in sugs),
              f"僵尸类名建议来自现役事件且不重复（{len(sugs)} 个）")
        envt = ZE.env_territory_defaults(m, REL)
        check(len(envt) == 1 and envt[0].name == "ZombieTest" and envt[0].typ == "Herd"
              and envt[0].behavior == ZE.ZOMBIE_BEHAVIOR and envt[0].usable == "zombie_territories",
              f"cfgenvironment.xml 已有领地原文取回 ({envt[0].name} / {envt[0].behavior})")

        # 活动区域：无改动零 edit；改 1 个区域只动 zombie_territories.xml 且往返还原
        zs = ZE.read_zone_state(m, REL)
        check(zs["exists"] and zs["counts"].get("InfectedVillage", 0) == v.n_zones,
              f"zone 统计按 name 归到事件（InfectedVillage {zs['counts'].get('InfectedVillage')}）")
        zt = ZE.read_event_zones(m, ["InfectedVillage"], REL)
        check(len(zt) >= 1 and sum(len(t.zones) for t in zt) == v.n_zones
              and all(t.orig_color for t in zt),
              f"read_event_zones：{len(zt)} 个领地 / {sum(len(t.zones) for t in zt)} 个区域，带 orig_color")
        p0 = ZE.plan_save_zones(m, REL, ["InfectedVillage"], zt)
        check(p0.ok and not p0.edits, "区域无改动：plan 成功且零编辑")

        cap_z = ZE.capture_zones_orig(m, ["InfectedVillage"], REL)
        zt2 = copy.deepcopy(zt)
        first_x = zt2[0].zones[0].x
        zt2[0].zones[0].x = str(int(float(first_x)) + 7)
        p1 = ZE.plan_save_zones(m, REL, ["InfectedVillage"], zt2)
        check(p1.ok and len(p1.edits) == 1 and p1.edits[0].label == REL,
              f"改 1 个区域只写 {REL}：{[e.label for e in p1.edits]}")
        r1 = VE.apply_plan(p1)
        check(r1.ok, "写入活动区域成功")
        now = snapshot_bytes(m)
        changed = [k for k in orig if now[k] != orig[k]]
        check(changed == [REL], f"只有活动区域文件变化 ({changed})")
        raw = (m / REL).read_bytes()
        check(raw.count(b"\r\n") == orig[REL].count(b"\r\n") + 1
              and not raw.startswith(b"\xef\xbb\xbf")
              and raw.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\r\n<territory-type>')
              and "<!-- 丧尸事件：InfectedVillage -->".encode("utf-8") in raw,
              "活动区域文件 CRLF / 无 BOM / 文件头保持（新增一行事件注释）")
        back = ZE.restore_zones_text(now[REL].decode("utf-8").replace("\r\n", "\n"),
                                     ["InfectedVillage"], cap_z)
        check(back.encode("utf-8").replace(b"\n", b"\r\n") == orig[REL],
              "restore_zones_text 把改过的区域逐字节还原回原文")
        # 其它事件区域没被动
        check(b'<zone name="InfectedCity"' in raw and b'<zone name="InfectedVillage"' in raw,
              "其它事件的 <zone> 行未被破坏")

        # 校验拦截
        bad_ev = ZE.plan_save_zones(m, REL, ["InfectedVillage"],
                                    [ZE.ZTerritory(color="0", zones=[
                                        Zone(x="1", z="2", r="0", name="InfectedVillage")])])
        check(not bad_ev.ok and any("半径" in e for e in bad_ev.errors),
              f"半径 0 被拦截 ({bad_ev.errors[:1]})")
        bad_nm = ZE.plan_save_zones(m, REL, ["InfectedVillage"],
                                    [ZE.ZTerritory(color="0", zones=[
                                        Zone(x="1", z="2", r="30", name="InfectedCity")])])
        check(not bad_nm.ok and any("InfectedCity" in e for e in bad_nm.errors),
              f"区域事件名不属于本组被拦截 ({bad_nm.errors[:1]})")

        # 事件：原版就地更新 → 清单 + 删除逐字节还原
        defs = ZE.all_event_defs(m)
        d = copy.deepcopy(defs["InfectedVillage"][2])
        d.nominal = int(d.nominal) + 13 if str(d.nominal).lstrip("+-").isdigit() else 60
        p2 = ZE.plan_save_events(m, [d], bundle_name="Village", source="编辑丧尸事件")
        check(p2.ok and len(p2.edits) == 1 and p2.edits[0].label == "db/events.xml",
              f"原版事件就地更新 db/events.xml：{[e.label for e in p2.edits]}")
        r2 = VE.apply_plan(p2)
        check(r2.ok and b"<nominal>%d</nominal>" % d.nominal in (m / "db/events.xml").read_bytes(),
              "事件新 nominal 已落盘")
        p2b = ZE.plan_save_events(m, [d], bundle_name="Village", source="编辑丧尸事件")
        check(p2b.ok and not p2b.edits, "同内容再保存：零编辑（无需写入）")

        # 先把上面两处合法改动回滚，新事件测试从干净基线开始
        (m / REL).write_bytes(back.encode("utf-8").replace(b"\n", b"\r\n"))
        (m / "db" / "events.xml").write_bytes(orig["db/events.xml"])
        check(snapshot_bytes(m) == orig, "logic: 回滚后地图文件回到初始字节")
        # 新事件：写 MOD_events/BM_zombie_events.xml + 登记 CE；校验拦截
        bad_d = EventDraft(name="InfectedTestA", children=[], nominal=10)
        pbad = ZE.plan_save_events(m, [bad_d], bundle_name="T", source="新建丧尸事件")
        check(not pbad.ok and pbad.errors, f"没有僵尸的事件被拦截 ({pbad.errors[:1]})")
        from app.animal_event import AnimalPick
        nd = EventDraft(name="InfectedTestA",
                        children=[AnimalPick(cls="ZmbM_CitizenASkinny_Base", mn=5, mx=0,
                                             lootmin=0, lootmax=0)],
                        nominal=50, mn=25, mx=250, lifetime=3, saferadius=100, distanceradius=50,
                        cleanupradius=100, remove_damaged=1, position="player", limit="custom")
        cap_e = ZE.capture_events_orig(m, ["InfectedTestA"])
        p3 = ZE.plan_save_events(m, [nd], bundle_name="TestA", source="新建丧尸事件")
        labels = sorted(e.label for e in p3.edits)
        check(p3.ok and "MOD_events/BM_zombie_events.xml" in labels
              and "cfgeconomycore.xml" in labels
              and any(e.creates_file for e in p3.edits),
              f"新事件：新建托管事件文件 + 登记经济核心 ({labels})")
        r3 = VE.apply_plan(p3)
        check(r3.ok and (m / "MOD_events" / ZE.MANAGED_EVENTS_FILE).is_file()
              and b"InfectedTestA" in (m / "MOD_events" / ZE.MANAGED_EVENTS_FILE).read_bytes(),
              "事件写进 MOD_events/BM_zombie_events.xml")
        check(b"InfectedTestA" not in (m / "db" / "events.xml").read_bytes(),
              "新事件没有污染原版 db/events.xml")
        ce_txt = (m / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
        check(f'name="{ZE.MANAGED_EVENTS_FILE}"' in ce_txt, "cfgeconomycore.xml 已登记托管事件文件")
        p3b = ZE.plan_save_events(m, [nd], bundle_name="TestA", source="编辑丧尸事件")
        check(p3b.ok and not p3b.edits, "新事件同内容再保存：零编辑")

        # 新区域（新领地块）
        zone = Zone(x="4500", z="4600", r="120", name="InfectedTestA",
                    smin="0", smax="0", dmin="0", dmax="0")
        p4 = ZE.plan_save_zones(m, REL, ["InfectedTestA"],
                                [ZE.ZTerritory(color="3556750600", zones=[zone], orig_color="")])
        check(p4.ok and len(p4.edits) == 1 and p4.edits[0].label == REL,
              f"新事件区域：追加新领地块只写 {REL}")
        r4 = VE.apply_plan(p4)
        check(r4.ok, "写入新领地成功")

        # 事件引入（新）
        p5 = ZE.plan_save_coords(m, [CoordEntry(name="InfectedTestA", self_closing=True)])
        check(p5.ok and len(p5.edits) == 1 and p5.edits[0].label == "cfgeventspawns.xml",
              f"新事件引入追加 cfgeventspawns.xml：{[e.label for e in p5.edits]}")
        r5 = VE.apply_plan(p5)
        check(r5.ok and b'<event name="InfectedTestA"' in (m / "cfgeventspawns.xml").read_bytes(),
              "cfgeventspawns.xml 追加 <event name=\"InfectedTestA\" />")

        # 环境引入：语义去重（已有 file + ZombieTest 块 → 零编辑，原版块格式不动）
        env_t = ZE.env_territory_defaults(m, REL)
        p6 = ZE.plan_save_env(m, [EnvFile(path=REL)], env_t)
        check(p6.ok and not p6.edits, f"env 引入语义去重：零编辑 ({p6.notes[:1]})")
        bad_env = ZE.plan_save_env(m, [EnvFile(path="../evil.xml")], [])
        check(not bad_env.ok and bad_env.errors, f"env 路径越界被拦截 ({bad_env.errors[:1]})")

        # 清单状态 + 删除逐字节还原
        env_cap = ZE.capture_env_orig(m, [REL], ["ZombieTest"])
        orig_all = {"events": cap_e, "zones": [], "coords": {"InfectedTestA": False},
                    "env_files": env_cap["env_files"], "env_terrs": env_cap["env_terrs"]}
        ZE.upsert_bundle(m, name="TestA", events=["InfectedTestA"],
                         event_file="MOD_events/BM_zombie_events.xml", territory_file=REL,
                         territories=["ZombieTest"], source="新建丧尸事件", orig=orig_all)
        sts = ZE.installed_bundles(m)
        st = next(s for s in sts if s.name == "TestA")
        check(st.complete and st.n_territories == 1 and st.n_zones == 1,
              f"清单状态完整：{ZE.describe_bundle(st)}")
        res = ZE.delete_bundle(m, "TestA")
        check(res.ok, f"删除新事件成功 ({res.errors[:1]})")
        after = snapshot_bytes(m)
        diff = [k for k in set(orig) | set(after) if orig.get(k) != after.get(k)]
        check(not diff, f"删除新事件后 5 个地图文件逐字节还原 ({diff})")
        check(not (m / "MOD_events" / ZE.MANAGED_EVENTS_FILE).exists(),
              "托管事件文件删空后移除")
        check(not ZE.installed_bundles(m), "清单已清空")

        # 原版事件：按 orig 快照还原（上面改过的 db/events.xml 先回滚点）
        check(json.dumps(ZE.load_manifest(m), ensure_ascii=False).find("bundles") > 0,
              "清单结构仍合法")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] logic: 列表/建议/env 默认、区域写入往返、事件就地更新、新事件托管+删除还原、校验拦截")


# ---------------------------------------------------------------- 2) 界面 + 配置页接入
def test_ui():
    if not HAS_REAL:
        print("[SKIP] 真实地图不存在，跳过界面断言")
        return
    tmp = Path(tempfile.mkdtemp(prefix="dzc_zombie_ui_"))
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
        orig = snapshot_bytes(mission)
        (data / core.SETTINGS_JSON).write_text(json.dumps({
            "server_root": str(srv), "workspace_mode": "server", "port": "2302",
        }), encoding="utf-8")

        orig_q = QMessageBox.question
        orig_warn = QMessageBox.warning
        win = window_v2.MainWindow(data)
        notices: list = []
        changed: list = []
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
                if d.get("kind") == "feature" and d.get("name") == "丧尸事件":
                    row = i
                    break
            check(row >= 0, "地图配置功能列表含「丧尸事件」")
            names = [lst.item(i).text() for i in range(lst.count())]
            check(names.index("动物事件") + 1 == names.index("丧尸事件"),
                  f"「丧尸事件」紧跟在「动物事件」之后 ({names})")
            lst.setCurrentRow(row)
            page = inner.zombie_page
            page.notice.connect(lambda lv, tx: notices.append((lv, tx)))
            page.filesChanged.connect(lambda: changed.append(1))
            check(inner.is_zombie_item(), "选中「丧尸事件」后 is_zombie_item() = True")
            check(inner.stack.currentWidget() is page, "工作区切到 ZombieEventPage")
            check(inner.btn_save.isHidden() and inner.modes.isHidden()
                  and inner.ce_toolbar.isHidden() and inner.search_bar.isHidden()
                  and inner.vehicle_page.head.isHidden(),
                  "丧尸事件页隐藏模式栏 / 保存按钮 / 经济核心工具行 / 搜索栏 / 载具事件文件条")
            check(inner.p_detail.hint_label.text() == "丧尸事件 · 事件 → 活动区域 → 引入",
                  f"详情标题提示 ({inner.p_detail.hint_label.text()})")
            check(page.tabs.buttons[0].text() == "丧尸事件" and page.tabs.buttons[1].text() == "丧尸活动区域"
                  and page.tabs.buttons[2].text() == "事件的引入" and page.tabs.buttons[3].text() == "文件的引入"
                  and page.stack.count() == 4,
                  "四个选项卡：丧尸事件 / 丧尸活动区域 / 事件的引入 / 文件的引入")
            check(page.table_title.text() == "丧尸事件表" and page.event_list.count() == 0,
                  "左侧丧尸事件表初始为空")
            check(page.btn_new_event.text() == "新建" and page.btn_delete_event.text() == "删除",
                  "丧尸事件表底部有「新建」「删除」")

            # ---- A) 载入原版 InfectedVillage，四页签保存，再删除 → 逐字节还原
            page._start_load_events({"name": "Village", "events": ["InfectedVillage"]})
            check(page.event_list.count() == 1 and page.event_list.item(0).text() == "Village",
                  "载入后丧尸事件表出现草稿行 Village")
            check(len(page.event_cards) == 1 and page.event_cards[0].mini.text().startswith("僵尸 "),
                  f"第 1 页：1 张事件卡片 ({page.event_cards[0].mini.text()})")
            n_ct = len(ZE.read_event_zones(mission, ["InfectedVillage"], REL))
            n_cz = sum(len(t.zones) for t in ZE.read_event_zones(mission, ["InfectedVillage"], REL))
            check(len(page.terr_cards) == n_ct
                  and sum(c.filled_zone_count() for c in page.terr_cards) == n_cz
                  and page.ed_territory_rel.text() == REL,
                  f"第 2 页：{n_ct} 个领地 / {n_cz} 个区域，写入路径 {REL}")
            check([r["edit"].text() for r in page.coord_rows] == ["InfectedVillage"]
                  and page.coord_rows[0]["tag"].text() == "已存在（跳过）",
                  "第 3 页：事件引入 InfectedVillage（已存在，保存跳过）")
            check([r["edit"].text() for r in page.env_file_rows] == [REL]
                  and page.env_file_rows[0]["tag"].text() == "已存在（跳过）"
                  and [(r["name"].text(), r["behavior"].text(), r["usable"].text())
                       for r in page.env_terr_rows] == [("ZombieTest", ZE.ZOMBIE_BEHAVIOR,
                                                         "zombie_territories")]
                  and page.env_terr_rows[0]["tag"].text() == "已存在（跳过）",
                  "第 4 页：文件 env/zombie_territories.xml + 领地 ZombieTest（均跳过）")
            check(page._active.origin == "draft" and not changed
                  and snapshot_bytes(mission) == orig,
                  "载入只是内存草稿：没有写盘")

            # 展开事件卡片
            ec = page.event_cards[0]
            ec.set_expanded(True)
            check(ec.ed_name.text() == "InfectedVillage" and len(ec.zombie_rows) ==
                  len(ec._seed.children) and ec.zombie_rows[0]["combo"].currentText() != "",
                  "事件卡片展开：事件名与僵尸列表")
            # 保存第 1 页（事件没改动 → 登记不写盘）
            page._click_save_events()
            check(page._active is not None and page._active.origin == "saved"
                  and page._active.name == "Village" and page.tabs.current_index() == 1,
                  "第 1 页保存：登记为已保存行并切到「丧尸活动区域」")
            check(snapshot_bytes(mission) == orig and (mission / ZE.MANIFEST_FILE).is_file(),
                  "事件无改动：地图文件未变，只写清单")
            # 展开首个领地卡片并改 1 个区域 X
            check(len(page.terr_cards) == n_ct, "保存后第 2 页仍载入原版领地")
            card = page.terr_cards[0]
            card.set_expanded(True)
            check(len(card.zone_rows) == len(card._seed.zones) and card.zone_rows[0]["x"].text() != "",
                  f"领地卡片展开建出区域行 ({len(card.zone_rows)})")
            old_x = card.zone_rows[0]["x"].text()
            card.zone_rows[0]["x"].setText(str(int(float(old_x)) + 9))
            # 第 2 页：写入型合并只动 zombie_territories.xml
            before_t = snapshot_bytes(mission)
            page._click_save_territory()
            after_t = snapshot_bytes(mission)
            diff_t = [k for k in orig if before_t.get(k) != after_t.get(k)]
            check(page._active.status.territory_ok and page._active.status.n_territories == n_ct
                  and page._active.status.n_zones == n_cz,
                  f"第 2 页保存：活动区域 {n_ct} 领地 / {n_cz} 区域")
            check(diff_t == [REL], f"只改活动区域文件 ({diff_t})")
            _raw_t = (mission / REL).read_bytes()
            check(_raw_t.count(b"\r\n") == orig[REL].count(b"\r\n") + 1
                  and "<!-- 丧尸事件：Village（InfectedVillage） -->".encode("utf-8") in _raw_t,
                  "只替换目标 zone 行（新增一行事件注释）")
            # 第 3 页（已存在 → 无需写入）
            page.tabs.set_current(2)
            page._click_save_coords()
            check("无需写入" in page.status3.text() and not page._active.status.coords_missing,
                  f"第 3 页保存：事件引入已存在，无需写入 ({page.status3.text()[:24]})")
            # 第 4 页（语义去重 → 无需写入）
            page.tabs.set_current(3)
            page._click_save_env()
            check("无需写入" in page.status4.text() and not page._active.status.env_missing,
                  f"第 4 页保存：文件引入已存在，无需写入 ({page.status4.text()[:24]})")
            check(page._active.complete and page._row_color(page._active).name().lower()
                  == T.TEXT.lower(),
                  f"四块齐全 complete=True ({ZE.describe_bundle(page._active.status)})")
            check(len(changed) >= 4 and any(lv == "ok" and "已保存" in tx
                                            for lv, tx in notices),
                  f"保存触发 filesChanged 与通知 ({len(changed)} / {len(notices)})")

            # 删除 → 逐字节还原
            page.tabs.set_current(0)
            page._on_delete_clicked()
            check(page.event_list.count() == 0 and page._active is None,
                  "删除后丧尸事件表清空")
            back = snapshot_bytes(mission)
            diff_d = [k for k in set(orig) | set(back) if orig.get(k) != back.get(k)]
            check(not diff_d, f"删除 Village：5 个地图文件逐字节还原 ({diff_d})")
            check(not ZE.installed_bundles(mission), "删除后清单为空")

            # ---- B) 新建空白事件 → 四页保存 → 删除 → 逐字节还原
            page._start_new_event("TestA")
            check(page.event_list.count() == 1, "新建草稿行 TestA")
            card = page.event_cards[0]
            card.set_expanded(True)
            card.ed_name.setText("InfectedTestA")
            card.sp_nominal.setValue(80)
            # 清空默认空行类名再填
            zr = card.zombie_rows[0]
            zr["combo"].setCurrentIndex(-1)
            zr["combo"].setEditText("ZmbM_CitizenASkinny_Base")
            zr["min"].setValue(5)
            page._click_save_events()
            check(page._active is not None and page._active.origin == "saved"
                  and (mission / "MOD_events" / ZE.MANAGED_EVENTS_FILE).is_file()
                  and page._active.event_file == "MOD_events/BM_zombie_events.xml",
                  "新事件写进 MOD_events/BM_zombie_events.xml 并登记成已保存行")
            ce_txt = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
            check(f'name="{ZE.MANAGED_EVENTS_FILE}" type="events"' in ce_txt,
                  "CE 已登记托管事件文件")
            check(b"InfectedTestA" not in (mission / "db" / "events.xml").read_bytes(),
                  "原版 db/events.xml 未被改动")

            # 第 2 页：空区域保存被拦截 → 填 1 个区域再保存
            page._click_save_territory()
            check(not page._active.status.territory_ok or "还没有" in page.status2.text()
                  or "至少" in page.status2.text() or "区域" in page.status2.text(),
                  f"空区域保存被拦截 ({page.status2.text()[:36]})")
            assert page.terr_cards, "新事件第 2 页应有 1 张默认领地卡片"
            card_t = page.terr_cards[0]
            card_t.set_expanded(True)
            rz = card_t.zone_rows[0]
            rz["name"].setCurrentIndex(-1)
            rz["name"].setEditText("InfectedTestA")
            rz["x"].setText("4500")
            rz["z"].setText("4600")
            rz["r"].setText("120")
            before_z = snapshot_bytes(mission)
            page._click_save_territory()
            after_z = snapshot_bytes(mission)
            check(page._active.status.territory_ok and page._active.status.n_zones == 1,
                  f"新事件第 2 页保存：1 个区域 ({page.status2.text()[:40]!r})")
            check([k for k in before_z if before_z[k] != after_z.get(k)] == [REL],
                  "只追加进 zombie_territories.xml")
            raw = (mission / REL).read_bytes()
            check(raw.count(b'<zone name="InfectedTestA"') == 1
                  and raw.count(b"<territory ") == orig[REL].count(b"<territory ") + 1
                  and b'\r\n    <!-- ' + "丧尸事件：TestA（InfectedTestA）".encode("utf-8") + b' -->\r\n'
                  b'    <territory color="3556750600">\r\n'
                  b'        <zone name="InfectedTestA" smin="0" smax="0" dmin="0" dmax="0" '
                  b'x="4500" z="4600" r="120"/>\r\n    </territory>\r\n' in raw,
                  "新领地块追加在 </territory-type> 前、上方带事件名注释、4 空格缩进")
            # 第 3 页：追加事件引入
            page.tabs.set_current(2)
            check([r["edit"].text() for r in page.coord_rows] == ["InfectedTestA"]
                  and page.coord_rows[0]["tag"].text() == "将追加",
                  "第 3 页：InfectedTestA 将追加")
            page._click_save_coords()
            check(not page._active.status.coords_missing
                  and b'<event name="InfectedTestA"' in (mission / "cfgeventspawns.xml").read_bytes(),
                  "第 3 页保存：cfgeventspawns.xml 追加事件引入")
            # 第 4 页：文件 / 领地已存在 → 无需写入
            page.tabs.set_current(3)
            check([r["edit"].text() for r in page.env_file_rows] == [REL]
                  and page.env_file_rows[0]["tag"].text() == "已存在（跳过）",
                  "第 4 页：文件已存在（跳过）")
            page._click_save_env()
            check("无需写入" in page.status4.text(), "第 4 页：无需写入")
            check(page._active.complete,
                  f"新事件四块齐全 complete=True ({ZE.describe_bundle(page._active.status)})")
            st = ZE.installed_bundles(mission)
            check(len(st) == 1 and st[0].name == "TestA" and st[0].complete,
                  "清单显示 TestA 完整")

            # 删除 → 逐字节还原（托管文件 / CE 登记 / 区域 / 坐标引入 全撤）
            page.tabs.set_current(0)
            page._on_delete_clicked()
            back2 = snapshot_bytes(mission)
            diff2 = [k for k in set(orig) | set(back2) if orig.get(k) != back2.get(k)]
            check(not diff2, f"删除 TestA：5 个地图文件逐字节还原 ({diff2})")
            check(not (mission / "MOD_events" / ZE.MANAGED_EVENTS_FILE).exists(),
                  "托管事件文件移除")
            ce_txt = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8-sig")
            check(ZE.MANAGED_EVENTS_FILE not in ce_txt, "CE 登记已移除")
            check(not ZE.installed_bundles(mission) and page.event_list.count() == 0,
                  "清单清空 / 表清空")

            # ---- 存档点摘要含丧尸事件行
            summ = snapshots.core_summary(mission)
            txt = snapshots.format_core_summary(summ)
            check("zombie_bundles" in summ and "丧尸事件：未安装" in txt,
                  "绑定信息摘要多出「丧尸事件」行")
        finally:
            QMessageBox.question = orig_q
            QMessageBox.warning = orig_warn
            try:
                win.close()
            except Exception:  # noqa: BLE001
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] ui: 功能列表 / 四页签 / 载入原版四页保存删除还原 / 新建空白四页保存删除还原")


def main():
    test_logic()
    test_ui()
    if FAILS:
        print(f"\n共 {len(FAILS)} 项失败：")
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("\nALL PASS")


if __name__ == "__main__":
    main()
