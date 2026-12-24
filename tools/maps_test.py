"""回归：更换地图（地图绑定预设/配置文件夹/CFG + 立即生效 + 链接表记录）。"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402
from app import core, window_v2  # noqa: E402
from app.cfg_doc import load as load_cfg  # noqa: E402

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_maps_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
CFG_TEXT = (
    'hostname = "t";\n'
    'class Missions {\n'
    '    template="dayzOffline.chernarusplus";\n'
    '};\n'
)
(srv / "serverDZ.cfg").write_text(CFG_TEXT, encoding="utf-8")
for m in ("dayzOffline.chernarusplus", "dayzOffline.enoch", "dayzOffline.nasdara"):
    (srv / "mpmissions" / m / "db").mkdir(parents=True)
(srv / "mpmissions" / "dayzOffline.enoch" / "db" / "marker.txt").write_text("enoch", encoding="utf-8")

repo = tmp / "repo"; repo.mkdir()
for m in ("@A", "@B", "@S"):
    (repo / m).mkdir()
    (repo / m / "addons").mkdir()

store = core.PresetStore(data)
store.upsert("预设甲", ["@A"], [])
store.upsert("预设乙", ["@B"], [])

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


def write_cfg(p: Path, template: str = "dayzOffline.chernarusplus") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(CFG_TEXT.replace("dayzOffline.chernarusplus", template), encoding="utf-8")


def cfg_template(p: Path) -> str:
    doc = load_cfg(p)
    return str(doc.value("template") or "")


# ---------- 1) MapStore 长期保存 ----------
ms = core.MapStore(data)
ms.set_binding(core.MapBinding("dayzOffline.enoch", "预设甲", "", ""))
ms.set_links([core.MapLink("地图下载", "https://example.com/enoch"),
              core.MapLink("另一个", "https://example.com/x")])
ms2 = core.MapStore(data)
check(ms2.get("dayzOffline.enoch").preset == "预设甲", "MapStore 绑定写入后重读保留")
check(len(ms2.links) == 2 and ms2.links[0].name == "地图下载", "MapStore 链接表写入后重读保留")
ms2.set_binding(core.MapBinding("dayzOffline.enoch", "", "", ""))
check(core.MapStore(data).get("dayzOffline.enoch").is_empty(), "清空绑定后移除记录")
check("dayzOffline.enoch" not in core.MapStore(data).bindings, "空绑定不保存")

# ---------- 2) list_maps 并集 ----------
(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
}), encoding="utf-8")
ws = core.build_workspace(core.Settings(data))
maps = core.list_maps(ws)
check(maps == ["dayzOffline.chernarusplus", "dayzOffline.enoch", "dayzOffline.nasdara"],
      f"server 模式地图列表读取 mpmissions ({maps})")

# ---------- 3) apply_map：预设 + template + 保留手动服务端模组 ---
settings = core.Settings(data)
b1 = core.MapBinding("dayzOffline.enoch", "预设甲", "", "")
rep, preset = core.apply_map(settings, store, "dayzOffline.enoch", b1, repo, server_extras=["@S"])
check(not rep.errors, f"应用地图绑定无错误 ({rep.summary()})")
join_ch = "\n".join(rep.changes)
check(any("CFG 地图信息（template）已更新" in c and "dayzOffline.chernarusplus → dayzOffline.enoch" in c
          for c in rep.changes), f"变更明细含 CFG 地图信息更新 ({rep.changes})")
check(any("模组配置文件夹：" in c and "未变" in c for c in rep.changes),
      f"变更明细含模组配置文件夹（未变）({rep.changes})")
check(any("模组预设：已套用「预设甲」" in c for c in rep.changes), f"变更明细含套用预设 ({rep.changes})")
check(any("模组链接：新建" in c for c in rep.changes), f"变更明细含模组链接统计 ({rep.changes})")
check(preset is not None and preset.name == "预设甲", "返回套用的预设")
s1 = core.Settings(data)
check(cfg_template(srv / "serverDZ.cfg") == "dayzOffline.enoch", "CFG template 已切到所选地图")
check((srv / "serverDZ.cfg.bak").is_file(), "改 CFG 前保留 .bak 备份")
check(s1.get("path_cfg") == "" and s1.get("path_profiles") == "", "绑定留空 → 路径覆盖保持默认")
check(s1.get("active_preset") == "预设甲" and s1.get("linked_preset") == "预设甲",
      f"active/linked 预设已更新 ({s1.get('active_preset')}/{s1.get('linked_preset')})")
ws = core.build_workspace(s1)
check(set(core.links_in(ws.mods_dir)) == {"@A", "@S"},
      f"按预设重建链接并保留手动服务端模组 ({sorted(core.links_in(ws.mods_dir))})")

# ---------- 4) 指定模组配置文件夹 + 指定 CFG 文件 ----------
my_cfg = tmp / "cfg" / "enoch_serverDZ.cfg"
write_cfg(my_cfg)
my_profiles = tmp / "profiles_enoch"
b2 = core.MapBinding("dayzOffline.nasdara", "预设乙", str(my_profiles), str(my_cfg))
rep2, preset2 = core.apply_map(core.Settings(data), store, "dayzOffline.nasdara", b2, repo,
                               server_extras=["@S"])
check(not rep2.errors, f"指定配置文件夹与 CFG 应用无错误 ({rep2.summary()})")
check(any("CFG 文件已更换" in c and "enoch_serverDZ.cfg" in c for c in rep2.changes),
      f"变更明细含 CFG 文件更换 ({rep2.changes})")
check(any("模组配置文件夹已更换" in c and "profiles_enoch" in c for c in rep2.changes),
      f"变更明细含配置文件夹更换 ({rep2.changes})")
s2 = core.Settings(data)
check(s2.get("path_cfg") == str(my_cfg) and s2.get("path_profiles") == str(my_profiles),
      f"路径覆盖写入设置 ({s2.get('path_cfg')} / {s2.get('path_profiles')})")
check(core.build_workspace(s2).cfg_path == my_cfg, "工作区 CFG 路径跟随绑定")
check(cfg_template(my_cfg) == "dayzOffline.nasdara", "指定 CFG 的 template 更新为目标地图")
check(cfg_template(srv / "serverDZ.cfg") == "dayzOffline.enoch", "未指定的旧 CFG 不被改动")
check(my_profiles.is_dir(), "模组配置文件夹不存在时自动创建")
check(set(core.links_in(core.build_workspace(s2).mods_dir)) == {"@B", "@S"},
      "切换预设链接为 @B 并保留 @S")
check(s2.get("linked_preset") == "预设乙", "linked_preset 更新为预设乙")

# ---------- 5) 无预设的绑定：只切地图/路径，不动模组链接 ----------
plain = tmp / "plain.cfg"
write_cfg(plain)
b3 = core.MapBinding("dayzOffline.chernarusplus", "", "", str(plain))
rep3, p3 = core.apply_map(core.Settings(data), store, "dayzOffline.chernarusplus", b3, repo)
check(not rep3.errors and p3 is None, f"不切换预设的绑定无错误 ({rep3.summary()})")
s3 = core.Settings(data)
check(s3.get("path_profiles") == "", "profiles 留空 → 清除覆盖回到默认")
check(core.build_workspace(s3).profiles_dir.name == "A_Profiles", "profiles 回到默认 A_Profiles")
check(set(core.links_in(core.build_workspace(s3).mods_dir)) == {"@B", "@S"},
      "未指定预设 → 现有模组链接不动")
check(s3.get("linked_preset") == "预设乙", "未指定预设 → linked_preset 保持")
check(cfg_template(plain) == "dayzOffline.chernarusplus", "自定义 CFG template 更新")

# ---------- 6) 校验失败不改任何东西 ----------
before = core.Settings(data).data.copy()
bad_preset = core.MapBinding("dayzOffline.enoch", "不存在的预设", "", "")
rep4, _ = core.apply_map(core.Settings(data), store, "dayzOffline.enoch", bad_preset, repo)
check(bool(rep4.errors) and "预设不存在" in rep4.errors[0], f"预设不存在报错 ({rep4.errors})")
check(core.Settings(data).data == before, "预设不存在时设置未被改动")
bad_cfg = core.MapBinding("dayzOffline.enoch", "", "", str(tmp / "missing.cfg"))
rep5, _ = core.apply_map(core.Settings(data), store, "dayzOffline.enoch", bad_cfg, repo)
check(bool(rep5.errors) and "CFG" in rep5.errors[0], f"CFG 不存在报错 ({rep5.errors})")
check(core.Settings(data).data == before, "CFG 不存在时设置未被改动")

# ---------- 7) 独立模式：工作区缺地图从服务器复制 ----------
work = tmp / "work"
(work / "mpmissions" / "dayzOffline.chernarusplus" / "db").mkdir(parents=True)
write_cfg(work / "serverDZ.cfg")
(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "internal", "work_dir": str(work),
    "mod_repo": str(repo), "port": "2302",
}), encoding="utf-8")
s_i = core.Settings(data)
b_i = core.MapBinding("dayzOffline.enoch", "预设甲", "", "")
rep_i, _ = core.apply_map(s_i, store, "dayzOffline.enoch", b_i, repo)
check(not rep_i.errors, f"独立模式应用地图无错误 ({rep_i.summary()})")
check((work / "mpmissions" / "dayzOffline.enoch" / "db" / "marker.txt").is_file(),
      "独立模式：工作区缺少的地图任务已从服务器复制")
check(cfg_template(work / "serverDZ.cfg") == "dayzOffline.enoch", "独立模式工作区 CFG template 更新")
ws_i = core.build_workspace(core.Settings(data))
check(set(core.links_in(ws_i.mods_dir)) == {"@A"}, "独立模式预设链接建立在工作区 A_Mods")

# ---------- 8) UI：更换地图页 ----------
(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
}), encoding="utf-8")
# 重置被前面测试改过的服务器 cfgs
write_cfg(srv / "serverDZ.cfg")
core.MapStore(data).set_links([])  # 清掉前面 MapStore 用例留下的链接
win = window_v2.MainWindow(data)
check("map" in win._func_items and win._func_items["map"].text() == "更换地图",
      "顶栏导航出现「更换地图」胶囊")
keys = [win._func_items[k].text() for k in ("mods", "map", "cfg", "logs", "vpp")]
check(keys == ["模组管理", "更换地图", "CFG 设置", "日志管理", "VPP 配置"], f"导航顺序 ({keys})")
win._select_func("map")
pm = win.page_map
check(win.stack.currentWidget() is pm, "切换倒更换地图页")
check(pm.list_maps.count() == 3, f"地图列表列出 3 张地图 ({pm.list_maps.count()})")
row_items = {pm.list_maps.item(i).data(window_v2.Qt.ItemDataRole.UserRole): pm.list_maps.item(i).text()
             for i in range(pm.list_maps.count())}
check(row_items["dayzOffline.chernarusplus"].startswith("●"), f"当前地图带 ● 标记 ({row_items})")
check(row_items["dayzOffline.enoch"].startswith("○"), "非当前地图带 ○ 标记")

# 模拟点击 enoch 行 → 回填（无绑定）
item_enoch = None
for i in range(pm.list_maps.count()):
    if pm.list_maps.item(i).data(window_v2.Qt.ItemDataRole.UserRole) == "dayzOffline.enoch":
        item_enoch = pm.list_maps.item(i)
        break
pm._on_map_clicked(item_enoch)
def_p, def_c = core.default_binding_paths(win.ws)
check(pm.ed_profiles.text() == str(def_p) and pm.ed_cfg.text() == str(def_c),
      f"无绑定地图默认填入 A_Profiles 与当前 CFG ({pm.ed_profiles.text()} | {pm.ed_cfg.text()})")
check(str(def_p) == str(srv / "A_Profiles") and str(def_c) == str(srv / "serverDZ.cfg"),
      f"服务器模式默认 = srv/A_Profiles + srv/serverDZ.cfg ({def_p} | {def_c})")
check(pm.cb_preset.currentData() == "" and "不选预设" in pm.cb_preset.currentText(),
      f"预设可选可不选，默认不选 ({pm.cb_preset.currentText()})")

# 设置绑定并保存立即生效
cb_idx = pm.cb_preset.findData("预设甲")
check(cb_idx >= 0, "预设下拉列出预设甲")
pm.cb_preset.setCurrentIndex(cb_idx)
ui_cfg = tmp / "ui_custom.cfg"; write_cfg(ui_cfg)
ui_profiles = tmp / "ui_profiles"
pm.ed_profiles.setText(str(ui_profiles))
pm.ed_cfg.setText(str(ui_cfg))
win._save_manual_server_mods(["@S"])
core.add_server_links(win.ws, repo, ["@S"])
pm._save_apply()

saved_maps = json.loads((data / core.MAPS_JSON).read_text(encoding="utf-8"))
b_saved = saved_maps["bindings"].get("dayzOffline.enoch", {})
check(b_saved.get("preset") == "预设甲" and b_saved.get("profiles") == str(ui_profiles)
      and b_saved.get("cfg") == str(ui_cfg), f"地图绑定已保存到 maps_v2.json ({b_saved})")
s_ui = core.Settings(data)
check(s_ui.get("path_cfg") == str(ui_cfg) and s_ui.get("path_profiles") == str(ui_profiles),
      "UI 保存后路径覆盖生效")
check(cfg_template(ui_cfg) == "dayzOffline.enoch", "UI 保存后目标 CFG template 已切换")
check(ui_profiles.is_dir(), "UI 保存后模组配置文件夹已创建")
check(set(core.links_in(core.build_workspace(s_ui).mods_dir)) == {"@A", "@S"},
      f"UI 保存后套用预设链接并保留 @S ({sorted(core.links_in(core.build_workspace(s_ui).mods_dir))})")
check(win._linked_preset_name() == "预设甲", "UI 保存后 linked_preset=预设甲")
log_txt = win.log_view.toPlainText()
check("变更明细" in log_txt and "地图已更换：dayzOffline.chernarusplus → dayzOffline.enoch" in log_txt,
      f"操作记录含地图更换明细 ({log_txt[-400:]!r})")
check("CFG 文件已更换" in log_txt and str(ui_cfg) in log_txt, "操作记录含 CFG 文件更换明细")
check("模组配置文件夹已更换" in log_txt and str(ui_profiles) in log_txt, "操作记录含配置文件夹更换明细")
check("CFG 地图信息（template）已更新" in log_txt and "模组预设：已套用「预设甲」" in log_txt,
      "操作记录含 CFG 地图信息与预设明细")
check(win.st_map.text() == "enoch" and "dayzOffline.enoch" in win.st_map.toolTip(),
      f"左栏状态「当前地图」= enoch（完整名在 tooltip）({win.st_map.text()} | {win.st_map.toolTip()!r})")
check(win.st_profiles.text() == "ui_profiles", f"左栏状态「当前模组配置」= ui_profiles ({win.st_profiles.text()})")
check(pm._selected_map() == "dayzOffline.enoch", f"保存后仍选中 enoch ({pm._selected_map()})")
cur_item_text = pm.list_maps.currentItem().text()
check(cur_item_text.startswith("●"), f"保存后 enoch 行标记为当前地图 ({cur_item_text})")

# 链接表：新增 / 编辑自动保存 / 删除
pm._add_link_row()
check(pm.tbl_links.rowCount() == 1, f"添加链接行 ({pm.tbl_links.rowCount()})")
pm.tbl_links.item(0, 0).setText("Enoch 地图包")
pm.tbl_links.item(0, 1).setText("https://example.com/enoch")
links_saved = json.loads((data / core.MAPS_JSON).read_text(encoding="utf-8")).get("links", [])
check(links_saved == [{"name": "Enoch 地图包", "link": "https://example.com/enoch"}],
      f"链接表编辑后自动长期保存 ({links_saved})")
pm.tbl_links.selectRow(0)
pm._remove_link_rows()
check(pm.tbl_links.rowCount() == 0, "删除链接行")
check(json.loads((data / core.MAPS_JSON).read_text(encoding="utf-8")).get("links") == [],
      "删除链接后落盘为空")

# 再存一条链接，重建窗口验证长期保留
pm._add_link_row()
pm.tbl_links.item(0, 0).setText("Nasdara 地图")
pm.tbl_links.item(0, 1).setText("https://example.com/nasdara")
win2 = window_v2.MainWindow(data)
pm2 = win2.page_map
win2._select_func("map")
check(pm2.tbl_links.rowCount() == 1 and pm2.tbl_links.item(0, 0).text() == "Nasdara 地图",
      "重启后链接表仍在")
check(win2.map_store.get("dayzOffline.enoch").preset == "预设甲",
      "重启后地图绑定仍在")
check(win2.st_map.text() == "enoch" and win2.st_profiles.text() == "ui_profiles",
      f"重启后状态栏仍显示当前地图/当前模组配置 ({win2.st_map.text()} / {win2.st_profiles.text()})")
enoch_item2 = None
for i in range(pm2.list_maps.count()):
    if pm2.list_maps.item(i).data(window_v2.Qt.ItemDataRole.UserRole) == "dayzOffline.enoch":
        enoch_item2 = pm2.list_maps.item(i)
        break
pm2._on_map_clicked(enoch_item2)
check(pm2.cb_preset.currentData() == "预设甲" and pm2.ed_cfg.text() == str(ui_cfg),
      "点击地图行回填已保存绑定")
cur_txt = pm2.list_maps.currentItem().text()
tip_txt = pm2.list_maps.currentItem().toolTip()
check("●" in cur_txt and "dayzOffline.enoch" in cur_txt and "已绑定" in cur_txt
      and "预设 预设甲" in tip_txt and "配置文件夹" in tip_txt and "CFG" in tip_txt,
      f"当前地图行显示 ● / 已绑定，tooltip 显示绑定摘要 ({cur_txt} | {tip_txt!r})")

# ---------- 9) 默认绑定（车臣等）：A_Profiles + 当前 CFG、不选预设 → 不产生绑定记录 ----------
item_ch = None
for i in range(pm2.list_maps.count()):
    if pm2.list_maps.item(i).data(window_v2.Qt.ItemDataRole.UserRole) == "dayzOffline.chernarusplus":
        item_ch = pm2.list_maps.item(i)
        break
pm2._on_map_clicked(item_ch)
check(pm2.ed_profiles.text() == str(def_p) and pm2.ed_cfg.text() == str(def_c),
      f"车臣等无绑定地图默认显示 A_Profiles 与当前 CFG ({pm2.ed_profiles.text()} | {pm2.ed_cfg.text()})")
pm2.cb_preset.setCurrentIndex(0)
pm2._save_apply()
raw_after = json.loads((data / core.MAPS_JSON).read_text(encoding="utf-8"))
check("dayzOffline.chernarusplus" not in raw_after.get("bindings", {}),
      f"默认项不落绑定记录（跟随默认）({raw_after.get('bindings', {}).keys()})")
check(raw_after["bindings"].get("dayzOffline.enoch", {}).get("cfg") == str(ui_cfg),
      "其它地图的自定义绑定不受影响")
s_def = core.Settings(data)
check(s_def.get("path_cfg") == "" and s_def.get("path_profiles") == "",
      f"默认绑定保存后清除路径覆盖回到默认 ({s_def.get('path_cfg')!r}/{s_def.get('path_profiles')!r})")
check(core.build_workspace(s_def).profiles_dir == srv / "A_Profiles"
      and core.build_workspace(s_def).cfg_path == srv / "serverDZ.cfg",
      "保存后工作区回到默认 A_Profiles / serverDZ.cfg")
check(cfg_template(srv / "serverDZ.cfg") == "dayzOffline.chernarusplus", "保存后默认 CFG template 切回车臣")
# 换绑后仍可保存为自定义
pm2.ed_profiles.setText(str(tmp / "other_profiles"))
pm2._save_apply()
raw_re = json.loads((data / core.MAPS_JSON).read_text(encoding="utf-8"))
check(raw_re["bindings"].get("dayzOffline.chernarusplus", {}).get("profiles") == str(tmp / "other_profiles")
      and raw_re["bindings"].get("dayzOffline.chernarusplus", {}).get("cfg", "") == "",
      f"车臣换绑配置文件夹后保存：profiles 落自定义、cfg 仍跟随默认 ({raw_re['bindings'].get('dayzOffline.chernarusplus')})")

if failures:
    print("MAPS TEST FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("MAPS TESTS PASSED")
