"""当前绑定页「详细信息」回归：预设改动登记（模组配置文件夹 / 地图配置文件夹）。

覆盖：
  1) snapshots.diff_snapshots / preset_changes：改动 新增 / 修改 / 删除 分类、未绑定 preset、初始档缺失；
  2) 更换地图「绑定信息 · 详细信息」按钮 → 跳到「当前绑定的文件夹」页并聚焦选中预设；
  3) 文件夹页三大分类：当前绑定文件夹 / 绑定预设 / 配置改动登记（地图配置文件夹、模组配置文件夹）；
  4) 通过软件保存（save_map / save_modcfg）后改动的文件自动登记显示；「回到当前预设」；未选预设只提示不跳转。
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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from app import core, snapshots, window_v2

FAILS: list[str] = []


def check(cond, msg: str) -> None:
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


# ---------------------------------------------------------------- 1) 纯逻辑
def test_logic() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="dzc_detail_logic_"))
    try:
        store = snapshots.SnapshotStore(tmp / "data")
        mission = tmp / "mission"
        exp = tmp / "exp"
        store.set_resolver(lambda mn: ((mission if mn == "chernarus" else None), exp))
        store.set_maps_provider(lambda: ["chernarus"])
        (mission / "MOD_types").mkdir(parents=True)
        (mission / "MOD_events").mkdir()
        (mission / "db").mkdir()
        (exp / "Market").mkdir(parents=True)
        (exp / "Traders").mkdir()
        (mission / "cfggameplay.json").write_text('{"v":1}', encoding="utf-8")
        (mission / "MOD_types" / "a.xml").write_text("<a/>", encoding="utf-8")
        (mission / "MOD_types" / "keep.xml").write_text("<k/>", encoding="utf-8")
        (mission / "db" / "globals.xml").write_text("<globals/>", encoding="utf-8")
        (exp / "Market" / "Food.json").write_text('{"f":1}', encoding="utf-8")
        (exp / "Traders" / "TraderA.json").write_text('{"t":1}', encoding="utf-8")

        # 初始档
        store.save_map("chernarus", mission, snapshots.INITIAL_KEY)
        store.save_modcfg(snapshots.INITIAL_KEY, exp)
        # 预设甲：改 1 / 加 1 / 删 1（地图）；模组配置 改 1 / 加 1
        (mission / "cfggameplay.json").write_text('{"v":2}', encoding="utf-8")
        (mission / "MOD_events" / "new.xml").write_text("<new/>", encoding="utf-8")
        (mission / "MOD_types" / "a.xml").unlink()
        store.save_map("chernarus", mission, "预设甲")
        (exp / "Market" / "Food.json").write_text('{"f":2}', encoding="utf-8")
        (exp / "Market" / "New.json").write_text('{"n":1}', encoding="utf-8")
        store.save_modcfg("预设甲", exp)

        rep = snapshots.preset_changes(store, "chernarus", "预设甲")
        mc, mp = rep["modcfg"], rep["mapcfg"]
        check(mp["bound"] and mc["bound"], "预设甲 两类档案都已登记 (bound=True)")
        check(mp["diff"]["modified"] == ["cfggameplay.json"]
              and mp["diff"]["added"] == ["MOD_events/new.xml"]
              and mp["diff"]["removed"] == ["MOD_types/a.xml"]
              and mp["diff"]["count"] == 3,
              f"地图配置改动 = 修改 1 / 新增 1 / 删除 1 ({mp['diff']})")
        check(mc["diff"]["modified"] == ["Market/Food.json"]
              and mc["diff"]["added"] == ["Market/New.json"]
              and mc["diff"]["removed"] == []
              and mc["diff"]["count"] == 2,
              f"模组配置改动 = 修改 1 / 新增 1 ({mc['diff']})")
        check(mp["files"] == 3 and mc["files"] == 2,
              f"登记改动文件数 = 新增+修改+删除 (地图 {mp['files']} / 模组 {mc['files']})")

        # 未绑定预设：两个分类都未登记，diff 不报错
        rep2 = snapshots.preset_changes(store, "chernarus", "预设乙")
        check(not rep2["mapcfg"]["bound"] and not rep2["modcfg"]["bound"],
              "未绑定预设：bound=False（未登记）")
        check(rep2["mapcfg"]["diff"]["target_missing"] and rep2["modcfg"]["diff"]["target_missing"],
              "未绑定预设：diff 为 target_missing（不比较）")
        check(snapshots.preset_changes(store, "", "预设甲")["mapcfg"]["bound"] is False,
              "没有地图时地图配置档案不登记")

        # 无改动（同初始档）
        store.save_modcfg("预设乙", exp)  # 当前 exp 有改动：预设乙档 = 当前状态
        (exp / "Market" / "Food.json").write_text('{"f":1}', encoding="utf-8")
        (exp / "Market" / "New.json").unlink()
        store.save_modcfg("预设乙", exp)
        rep3 = snapshots.preset_changes(store, "chernarus", "预设乙")
        check(rep3["modcfg"]["bound"] and rep3["modcfg"]["diff"]["count"] == 0
              and rep3["modcfg"]["files"] == 0,
              f"预设乙模组配置与原版一致：改动 0、登记 0 个文件 ({rep3['modcfg']['diff']})")
        check(rep3["modcfg"]["active"] == (store.modcfg_active() == "预设乙"),
              "active 字段与 modcfg_active() 一致")
        # 初始档缺失
        tmp2 = Path(tempfile.mkdtemp(prefix="dzc_detail_logic2_"))
        try:
            st2 = snapshots.SnapshotStore(tmp2 / "data")
            m2 = tmp2 / "m"; m2.mkdir()
            (m2 / "cfggameplay.json").write_text("{}", encoding="utf-8")
            st2.set_resolver(lambda mn: ((m2 if mn == "x" else None), None))
            st2.save_map("x", m2, "预设甲")   # 没先记原版 → 自动以当前状态记录原版
            r4 = snapshots.preset_changes(st2, "x", "预设甲")["mapcfg"]
            check(r4["bound"] and r4["has_initial"] and r4["diff"]["count"] == 0,
                  "没先记原版时自动以当前状态记录原版（预设档无改动）")
            # 原版目录被删 → 标 base_missing
            shutil.rmtree(m2 / "备份" / "原版", ignore_errors=True)
            man = m2 / "备份" / "backup.json"
            man.write_text(man.read_text(encoding="utf-8").replace(
                '"saved_at": "', '"saved_at_x": "').replace('"saved_at_x": "', '"saved_at_x": "', 1),
                encoding="utf-8")
            import json as _json
            d = _json.loads(man.read_text(encoding="utf-8"))
            d["original"]["saved_at"] = ""
            man.write_text(_json.dumps(d, ensure_ascii=False), encoding="utf-8")
            r5 = snapshots.preset_changes(st2, "x", "预设甲")["mapcfg"]
            check(not r5["has_initial"] and r5["diff"]["base_missing"],
                  "原版缺失：diff 标 base_missing（界面提示无法对比）")
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)
        print("[PASS] logic: preset_changes / diff_snapshots")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 2) 界面
def test_ui() -> None:
    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="dzc_detail_ui_"))
    data = tmp / "data"; data.mkdir()
    srv = tmp / "DayZServer"; srv.mkdir()
    (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
    (srv / "serverDZ.cfg").write_text(
        'hostname = "t";\nclass Missions {\n    template="dayzOffline.chernarusplus";\n};\n',
        encoding="utf-8")
    mission = srv / "mpmissions" / "dayzOffline.chernarusplus"
    (mission / "MOD_types").mkdir(parents=True)
    (mission / "db").mkdir()
    (mission / "cfggameplay.json").write_text('{"v":1}', encoding="utf-8")
    (mission / "MOD_types" / "a.xml").write_text("<a/>", encoding="utf-8")
    (mission / "db" / "globals.xml").write_text("<globals/>", encoding="utf-8")
    exp = srv / "A_Profiles" / "ExpansionMod"
    (exp / "Market").mkdir(parents=True)
    (exp / "Market" / "Food.json").write_text('{"f":1}', encoding="utf-8")
    repo = tmp / "repo"; repo.mkdir()
    for m in ("@A", "@B"):
        (repo / m / "addons").mkdir(parents=True)
    store = core.PresetStore(data)
    store.upsert("预设甲", ["@A"], [])
    store.upsert("预设乙", ["@B"], [])
    (data / core.SETTINGS_JSON).write_text(json.dumps({
        "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
    }), encoding="utf-8")

    orig_q = window_v2.QMessageBox.question
    window_v2.QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    win = window_v2.MainWindow(data)
    try:
        pm = win.page_map
        pd = win.page_dirs
        check(hasattr(pm, "btn_detail") and pm.btn_detail.text() == "详细信息",
              "绑定信息里有「详细信息」按钮")
        panels = [p.title.text() for p in pd.findChildren(window_v2.Panel)]
        check(panels[:4] == ["当前绑定的文件夹", "绑定预设", "地图核心文件 · 载具事件", "配置改动登记"],
              f"文件夹页分类：当前绑定文件夹 / 绑定预设 / 地图核心文件·载具事件 / 配置改动登记 ({panels[:4]})")
        check("cfgeconomycore.xml" in pd.lbl_core.text() and "载具事件" in pd.lbl_core.text(),
              f"文件夹页显示地图核心文件与载具事件 ({pd.lbl_core.text()[:40]})")
        check(not hasattr(pm, "lbl_core"), "更换地图页不再显示核心文件卡片")
        check("地图配置文件夹" in pd.detail_caps["mapcfg"].text()
              and "模组配置文件夹" in pd.detail_caps["modcfg"].text(),
              f"第三分类含 地图配置文件夹 / 模组配置文件夹 两节 ({pd.detail_caps['mapcfg'].text()})")
        check(pd.btn_detail_reset.isHidden(), "默认（未聚焦其它预设）「回到当前预设」隐藏")

        # 未选择预设 → 点详细信息只提示、不跳页
        win._select_func("map")
        pm._show_bind_detail()
        check(win._current_page == "map", "没选预设时「详细信息」只提示，不跳页")

        # 选中地图 + 绑定 预设甲
        win._select_func("map")
        pm.refresh_list(keep="dayzOffline.chernarusplus")
        for i in range(pm.list_maps.count()):
            it = pm.list_maps.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == "dayzOffline.chernarusplus":
                pm._on_map_clicked(it)
                break

        def select_preset(name: str) -> bool:
            for i in range(pm.list_bound.count()):
                if pm.list_bound.item(i).data(Qt.ItemDataRole.UserRole) == name:
                    pm.list_bound.setCurrentRow(i)
                    app.processEvents()
                    return True
            return False

        check(select_preset("预设甲"), "模组预设表选中 预设甲")
        pm._bind_selected_preset()
        ss = win.snap_store
        check(ss.active_preset("dayzOffline.chernarusplus") == "预设甲"
              and ss.has_preset("dayzOffline.chernarusplus", "预设甲"),
              "预设甲 绑定成功并成为当前档")
        # 当前挂载预设（模组管理 settings）
        win.settings.set("active_preset", "预设甲"); win.settings.save()
        win._refresh()
        win._select_func("map")
        pm.refresh_list(keep="dayzOffline.chernarusplus")
        for i in range(pm.list_maps.count()):
            it = pm.list_maps.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == "dayzOffline.chernarusplus":
                pm._on_map_clicked(it)
                break
        check(select_preset("预设甲"), "预设甲 仍在表里可选")

        # 点「详细信息」→ 跳到文件夹页并聚焦 预设甲
        pm.btn_detail.click()
        app.processEvents()
        check(win._current_page == "dirs", "点「详细信息」→ 跳到「当前绑定的文件夹」页")
        check(pd.lbl_detail_title.text() == "查看预设：预设甲",
              f"详情标题聚焦选中预设 ({pd.lbl_detail_title.text()})")
        sub = pd.lbl_detail_sub.text()
        check("地图：dayzOffline.chernarusplus" in sub
              and "地图配置档：当前档" in sub and "模组配置档：" in sub,
              f"绑定预设信息：地图 + 两档状态 ({sub})")
        cap_map = pd.detail_caps["mapcfg"].text()
        cap_mod = pd.detail_caps["modcfg"].text()
        check("无改动" in cap_map and "登记" in cap_map,
              f"地图配置文件夹：绑定后与初始档一致 ({cap_map})")
        check("未登记" in cap_mod or "无改动" in cap_mod,
              f"模组配置文件夹：未建/无改动 ({cap_mod})")
        check(pd.detail_lists["mapcfg"].isHidden(), "无改动时地图配置列表隐藏")

        # 通过软件保存改动：改 1 / 加 1 / 删 1（地图），改 1 / 加 1（模组配置）
        (mission / "cfggameplay.json").write_text('{"v":2}', encoding="utf-8")
        (mission / "MOD_types" / "new.xml").write_text("<new/>", encoding="utf-8")
        (mission / "MOD_types" / "a.xml").unlink()
        ss.save_map("dayzOffline.chernarusplus", mission, "预设甲")
        (exp / "Market" / "Food.json").write_text('{"f":2}', encoding="utf-8")
        (exp / "Market" / "New.json").write_text('{"n":1}', encoding="utf-8")
        ss.save_modcfg("预设甲", exp)
        pd.refresh()
        cap_map = pd.detail_caps["mapcfg"].text()
        check("改动 3 个" in cap_map and "登记 3 个文件" in cap_map,
              f"地图配置文件夹登记 3 个改动 ({cap_map})")
        lst_m = pd.detail_lists["mapcfg"]
        rows_m = [lst_m.item(i).text() for i in range(lst_m.count())]
        check(not lst_m.isHidden() and len(rows_m) == 3
              and rows_m[0] == "+  MOD_types/new.xml"
              and rows_m[1] == "~  cfggameplay.json"
              and rows_m[2] == "-  MOD_types/a.xml",
              f"地图配置改动清单：+ 新增 / ~ 修改 / - 删除 ({rows_m})")
        cap_mod = pd.detail_caps["modcfg"].text()
        check("改动 2 个" in cap_mod, f"模组配置文件夹登记 2 个改动 ({cap_mod})")
        reg = pd.lbl_registry.text()
        check("共登记 5 个改动文件" in reg and "+2 新增" in reg and "~2 修改" in reg and "-1 删除" in reg
              and "备份还原" in reg,
              f"登记汇总：当前预设所有改动文件（地图+模组）用于备份还原 ({reg})")
        lst_c = pd.detail_lists["modcfg"]
        rows_c = [lst_c.item(i).text() for i in range(lst_c.count())]
        check(rows_c == ["+  Market/New.json", "~  Market/Food.json"],
              f"模组配置改动清单 ({rows_c})")
        check(lst_m.item(1).foreground().color().name().lower() == window_v2.T.WARN.lower(),
              "修改行用琥珀色（WARN）")

        # 选未绑定的 预设乙 → 详细信息 → 未登记提示
        win._select_func("map")
        pm.refresh_list(keep="dayzOffline.chernarusplus")
        for i in range(pm.list_maps.count()):
            it = pm.list_maps.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == "dayzOffline.chernarusplus":
                pm._on_map_clicked(it)
                break
        check(select_preset("预设乙"), "改选未绑定的 预设乙")
        pm.btn_detail.click()
        app.processEvents()
        check(pd.lbl_detail_title.text() == "查看预设：预设乙"
              and "未登记" in pd.detail_caps["mapcfg"].text()
              and "还没绑定到地图" in pd.detail_caps["mapcfg"].text(),
              f"未绑定预设：地图配置文件夹提示未登记 ({pd.detail_caps['mapcfg'].text()})")
        check("未登记" in pd.detail_caps["modcfg"].text(),
              f"未绑定预设：模组配置文件夹提示未登记 ({pd.detail_caps['modcfg'].text()})")
        check(not pd.btn_detail_reset.isHidden(), "查看非当前预设时出现「回到当前预设」")

        # 回到当前预设
        pd.btn_detail_reset.click()
        app.processEvents()
        check(pd._focus_preset == "" and pd.lbl_detail_title.text() == "当前预设：预设甲",
              f"「回到当前预设」→ 回到当前挂载预设 ({pd.lbl_detail_title.text()})")
        check("改动 3 个" in pd.detail_caps["mapcfg"].text(),
              "回到当前预设后仍显示它的登记改动")

        # 切到其它页面 → 静默清除查看状态
        pd.set_focus_preset("预设乙", "dayzOffline.chernarusplus")
        win._select_func("mods")
        check(pd._focus_preset == "", "切到其它页面后清除「查看指定预设」状态")
        print("[PASS] ui: 详细信息按钮 / 四大分类（含核心文件·载具事件）/ 改动登记汇总 / 回到当前预设")
    finally:
        window_v2.QMessageBox.question = orig_q
        try:
            win.close()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_logic()
    test_ui()
    if FAILS:
        print(f"结果：{len(FAILS)} 项未通过")
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("结果：全部通过")
