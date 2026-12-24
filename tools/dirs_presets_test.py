"""回归：目录解析（A_Profiles / CFG template 地图目录）+ 预设表切换链接。"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from app import core, window_v2

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_dirs_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
(srv / "serverDZ.cfg").write_text(
    'hostname = "t";\nclass Missions {\n    template="dayzOffline.chernarusplus";\n};\n',
    encoding="utf-8",
)
map_real = srv / "mpmissions" / "dayzOffline.chernarusplus"
map_real.mkdir(parents=True)
repo = tmp / "repo"; repo.mkdir()
for m in ("@A", "@B", "@S"):
    (repo / m).mkdir()
    (repo / m / "addons").mkdir()

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


# 1) server 模式：A_Profiles + CFG 指定地图目录
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
}), encoding="utf-8")
ws = core.build_workspace(core.Settings(data))
check(ws.profiles_dir.name == "A_Profiles", f"模组配置目录 = A_Profiles ({ws.profiles_dir})")
check(core.map_template(ws) == "dayzOffline.chernarusplus", "读取 CFG template")
check(core.map_dir(ws) == map_real, f"地图目录跟随 CFG template ({core.map_dir(ws)})")

# 2) 独立模式：工作区无地图时回退到服务器同名地图目录
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "internal", "mod_repo": str(repo), "port": "2302",
    "work_dir": str(tmp / "work"),
}), encoding="utf-8")
ws_i = core.build_workspace(core.Settings(data))
check(core.map_dir(ws_i) == map_real, "独立模式未复制地图时回退到服务器地图目录")
check(ws_i.profiles_dir == tmp / "work" / "A_Profiles", "独立模式 A_Profiles 在工作区内")
check(ws_i.profiles_dir.name == "A_Profiles", "独立模式模组配置目录 = A_Profiles")

# 3) 预设切换 → 模组链接切换
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
}), encoding="utf-8")
store = core.PresetStore(data)
store.upsert("预设甲", ["@A"], [])
store.upsert("预设乙", ["@B"], [])
ws = core.build_workspace(core.Settings(data))
r1 = core.apply_preset(ws, repo, store.get("预设甲"), server_extras=[])
check(set(core.links_in(ws.mods_dir)) == {"@A"}, f"预设甲 → 模组链接 @A ({r1.summary()})")
r2 = core.apply_preset(ws, repo, store.get("预设乙"), server_extras=[])
check(set(core.links_in(ws.mods_dir)) == {"@B"}, f"切换预设乙 → 模组链接变为 @B ({r2.summary()})")
core.unmount_all(ws)

# 4) UI：预设表列出两个预设，点预设乙行切换；手动服务端模组 @S 被保留
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo),
    "port": "2302", "active_preset": "预设甲",
}), encoding="utf-8")
win = window_v2.MainWindow(data)
win._save_manual_server_mods(["@S"])
core.add_server_links(win.ws, repo, ["@S"])
core.apply_preset(win.ws, repo, store.get("预设甲"), server_extras=["@S"])
win.settings.set("linked_preset", "预设甲"); win.settings.save()
win._refresh()
win._refresh_preset()
check(win.list_presets.count() == 2, f"预设表 2 行 (实际 {win.list_presets.count()})")
check(win._selected_preset_name() == "预设甲", f"默认选中激活预设 ({win._selected_preset_name()})")
check(set(core.links_in(ws.mods_dir)) == {"@A", "@S"}, "当前链接 = 预设模组 @A + 手动服务端模组 @S")
# 目录行文本（已移到顶栏下方横条）
check(list(win._dir_rows.keys()) == ["root", "mods", "profiles", "cfg", "map"],
      f"目录条固定 5 项且从左到右 root/mods/profiles/cfg/map ({list(win._dir_rows.keys())})")
key_texts = [lb.text() for lb in win.page_dirs.findChildren(window_v2.QLabel, "dirKey")]
check(key_texts == ["服务端根目录", "模组目录", "模组存档目录", "CFG设置目录", "地图目录"],
      f"目录条标签固定为：服务端根目录/模组目录/模组存档目录/CFG设置目录/地图目录 ({key_texts})")
check(str(srv) in win.page_dirs.rows["root"].text().replace("\u200b", ""),
      f"server 模式服务端根目录 = 服务器目录 ({win._dir_rows['root'].text()})")
check(str(srv) in win._dir_rows["mods"].text().replace("\u200b", ""),
      f"server 模式模组目录 = 服务器根目录 ({win._dir_rows['mods'].text()})")
check("A_Profiles" in win._dir_rows["profiles"].text(), f"目录栏模组存档目录文本 ({win._dir_rows['profiles'].text()})")
check(str(srv) in win._dir_rows["cfg"].text().replace("\u200b", ""),
      f"server 模式 CFG设置目录 = 服务器目录 ({win._dir_rows['cfg'].text()})")
check("dayzOffline.chernarusplus" in win._dir_rows["map"].text(), f"目录栏地图目录文本 ({win._dir_rows['map'].text()})")
# 独立模式：第一项服务端根目录 = 软件创建的目录（work_dir）
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "internal", "mod_repo": str(repo),
    "port": "2302", "work_dir": str(tmp / "work"),
}), encoding="utf-8")
win_i = window_v2.MainWindow(data)
root_i = win_i._dir_rows["root"].text().replace("\u200b", "")
check(str(srv) in root_i.replace("\u200b", "") and str(tmp / "work") not in root_i,
      f"独立模式服务端根目录仍 = 第一步选择的服务器根目录 ({root_i})")
check("A_Mods" in win_i._dir_rows["mods"].text(), f"独立模式模组目录 = work/A_Mods ({win_i._dir_rows['mods'].text()})")
check(str(tmp / "work") in win_i._dir_rows["cfg"].text().replace("\u200b", ""),
      f"独立模式 CFG设置目录 = work 工作目录 ({win_i._dir_rows['cfg'].text()})")
# CFG设置目录跟随设置变化：设置里「覆盖 CFG 路径」→ 目录页随之更新
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "internal", "mod_repo": str(repo),
    "port": "2302", "work_dir": str(tmp / "work"),
    "path_cfg": str(tmp / "custom_cfg" / "serverDZ.cfg"),
}), encoding="utf-8")
win_cfg = window_v2.MainWindow(data)
check(str(tmp / "custom_cfg") in win_cfg._dir_rows["cfg"].text().replace("\u200b", ""),
      f"覆盖 CFG 路径后 CFG设置目录跟随设置变化 ({win_cfg._dir_rows['cfg'].text()})")
# 恢复 server 模式配置，继续后面的预设测试
(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo),
    "port": "2302", "active_preset": "预设甲",
}), encoding="utf-8")
win = window_v2.MainWindow(data)
win._save_manual_server_mods(["@S"])
core.add_server_links(win.ws, repo, ["@S"])
core.apply_preset(win.ws, repo, store.get("预设甲"), server_extras=["@S"])
win.settings.set("linked_preset", "预设甲"); win.settings.save()
win._refresh()
win._refresh_preset()
# 找到「预设乙」行并模拟点击：只选中 → 右侧模组清单更替，不自动建链接
item_b = None
for i in range(win.list_presets.count()):
    it = win.list_presets.item(i)
    if it.data(window_v2.Qt.ItemDataRole.UserRole) == "预设乙":
        item_b = it
        break
check(item_b is not None, "在预设表中找到「预设乙」行")
win._on_preset_clicked(item_b)
check(win._selected_preset_name() == "预设乙", f"点击预设表行 → 选中预设切到预设乙 ({win._selected_preset_name()})")
mod_texts = [win.list_preset.item(i).text() for i in range(win.list_preset.count())]
check("@B" in mod_texts and "@A" not in mod_texts, f"点击预设行 → 模组列表显示预设乙的模组 ({mod_texts})")
check(set(core.links_in(ws.mods_dir)) == {"@A", "@S"},
      f"仅点击预设行不自动改链接 (实际 {sorted(core.links_in(ws.mods_dir))})")
check(win._linked_preset_name() == "预设甲", "点击预设行后 linked_preset 仍为预设甲")
# 点「创建链接」→ 替换为预设乙的模组链接，保留手动服务端模组 @S
win._link_preset()
for _ in range(120):
    app.processEvents()
    if win._linked_preset_name() == "预设乙" and set(core.links_in(ws.mods_dir)) == {"@B", "@S"}:
        break
    time.sleep(0.05)
check(set(core.links_in(ws.mods_dir)) == {"@B", "@S"},
      f"点「创建链接」→ 链接变为 @B + 保留 @S (实际 {sorted(core.links_in(ws.mods_dir))})")
check(win._linked_preset_name() == "预设乙", f"linked_preset 更新为预设乙 ({win._linked_preset_name()})")
check(win._manual_server_mods() == ["@S"], f"手动服务端模组仍为 @S ({win._manual_server_mods()})")

if failures:
    print("DIRS/PRESETS TEST FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("DIRS/PRESETS TESTS PASSED")
