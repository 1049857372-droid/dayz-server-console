"""回归：v2 新增「VPP 管理员」页（导航胶囊 + 目录解析 + 密码/超级管理员读写 + 校验 + .bak）。"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402
from app import core, vpp_doc as V, window_v2  # noqa: E402

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_vpp2_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
(srv / "serverDZ.cfg").write_text('hostname="t";\nclass Missions {\n template="dayzOffline.chernarusplus";\n};\n', encoding="utf-8")
(srv / "mpmissions" / "dayzOffline.chernarusplus").mkdir(parents=True)
(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(tmp / "repo"), "port": "2302",
}), encoding="utf-8")

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


# 1) 导航里有「VPP 配置」
win = window_v2.MainWindow(data)
check("vpp" in win._func_items and win._func_items["vpp"].text() == "VPP 配置",
      "导航胶囊出现「VPP 配置」")
keys = [win._func_items[k].text() for k in ("mods", "map", "cfg", "logs", "vpp")]
check(keys == ["模组管理", "更换地图", "CFG 设置", "日志管理", "VPP 配置"], f"导航顺序 ({keys})")
win._select_func("vpp")
pp = win.page_vpp
check(win.stack.currentWidget() is pp, "切到 VPP 配置页")
check(window_v2.MainWindow.HERO["vpp"][0].startswith("VPP 配置"),
      f"页配置标题 ({window_v2.MainWindow.HERO['vpp'][0]})")

# 2) 目录尚未生成：默认 = A_Profiles/VPPAdminTools
expect_root = srv / "A_Profiles" / "VPPAdminTools"
check(pp._root == expect_root, f"默认读取目录 = ws.profiles_dir/VPPAdminTools ({pp._root})")
check(not pp._perm_ok, "目录不存在时标记不可写")
check(pp.dir_hint.isVisibleTo(pp), "目录不存在时显示提示")
check(not pp.f_password.isEnabled() and not pp.f_ids.isEnabled() and not pp.btn_save.isEnabled(),
      "目录不存在时输入框与保存按钮禁用")
ok, msg = pp.save()
check(not ok and "Permissions" in msg, f"目录不存在时保存被拒绝 ({msg})")

# 3) 生成 VPP 文件（摘要形态 + 两个管理员 ID）
perm = expect_root / "Permissions"
(perm / "SuperAdmins").mkdir(parents=True)
(perm / "credentials.txt").write_bytes(
    (V.DEFAULT_HASH if hasattr(V, "DEFAULT_HASH") else "A" * 64 + "\n" + V.CRED_COMMENT).encode("utf-8"))
(perm / "SuperAdmins" / "SuperAdmins.txt").write_text("76561198137864659\n", encoding="utf-8")
win._select_func("vpp")
check(pp._perm_ok, "Permissions 存在后可写")
check(pp.dir_label.text() == str(expect_root), f"目录行显示实际路径 ({pp.dir_label.text()})")
check(pp.f_ids.toPlainText() == "76561198137864659", f"读回超级管理员 ID ({pp.f_ids.toPlainText()})")
check("摘要" in pp.pw_state.text(), f"摘要形态提示不回显 ({pp.pw_state.text()})")
check(pp.f_password.text() == "", "密码框为空（不回显）")
check(pp.btn_save.isEnabled(), "保存按钮可用")

# 4) 非法 ID 拦截
pp.f_ids.setPlainText("76561198137864659\n12345\nabc")
pp._sync_state()
check("格式不对" in pp.id_state.text(), f"非法 ID 实时提示 ({pp.id_state.text()})")
ok, msg = pp.save()
check(not ok and "格式不对" in msg, f"保存拦截非法 ID ({msg})")

# 5) 清空 ID 拦截
pp.f_ids.setPlainText("")
pp._sync_state()
check("至少" in pp.id_state.text(), f"清空 ID 实时提示 ({pp.id_state.text()})")
ok, msg = pp.save()
check(not ok and "至少" in msg, f"保存拦截空 ID ({msg})")

# 6) 正常保存：留空密码不改 credentials；新增 ID 写入 + 备份 .bak
cred_before = (perm / "credentials.txt").read_bytes()
pp.f_ids.setPlainText("76561198137864659\n76561198000000001")
pp._sync_state()
check("待保存" in pp.id_state.text(), f"修改 ID 后显示待保存 ({pp.id_state.text()})")
ok, msg = pp.save()
check(ok, f"合法输入保存成功 ({msg})")
check((perm / "credentials.txt").read_bytes() == cred_before, "密码留空时 credentials.txt 字节不变")
adm = perm / "SuperAdmins" / "SuperAdmins.txt"
check(V.read_admins(adm) == ["76561198137864659", "76561198000000001"],
      f"两个 ID 写入 SuperAdmins.txt ({V.read_admins(adm)})")
check((adm.with_name(adm.name + ".bak")).is_file(), "写前自动留 .bak")
check(pp.f_ids.toPlainText() == "76561198137864659\n76561198000000001", "保存后重读界面一致")

# 7) 写新密码（明文，保留 VPP 注释行，留 .bak）
pp.f_password.setText("MyPass12345")
pp._sync_state()
check("待保存" in pp.pw_state.text(), f"输入新密码显示待保存 ({pp.pw_state.text()})")
ok, msg = pp.save()
check(ok, f"保存新密码成功 ({msg})")
raw = (perm / "credentials.txt").read_bytes()
text = raw.decode("utf-8")
check(text.splitlines()[0] == "MyPass12345", f"首行为明文密码 ({text.splitlines()[0]})")
check("//**In case of lost password**" in text, "保留 VPP 自带注释行")
check("A" * 64 not in text, "旧摘要行已被新密码替换")
check(pp.f_password.text() == "", "保存后密码框清空")
check("明文" in pp.pw_state.text(), f"状态显示明文已设置 ({pp.pw_state.text()})")
check((perm / "credentials.txt.bak").is_file(), "credentials.txt 写前留 .bak")

# 8) 超长密码（32 字符上限）
pp.f_password.setText("x" * 40)
check(len(pp.f_password.text()) <= 32, f"密码框最多 32 字符 ({len(pp.f_password.text())})")
pp.f_password.setText("")

# 9) 占位说明行（含空格 / //）读取时过滤
adm.write_text("// put steam64 ids below\n76561198137864659\nnot an id line\n", encoding="utf-8")
win._select_func("vpp")
check(pp.f_ids.toPlainText() == "76561198137864659", f"过滤占位说明行 ({pp.f_ids.toPlainText()!r})")

# 10) 跟随「模组存档目录」绑定：不再有独立的更换目录/恢复默认按钮，覆盖 A_Profiles 后自动切换
check(not hasattr(pp, "btn_change") and not hasattr(pp, "btn_reset_dir"),
      "页面不再有独立的「更换目录 / 恢复默认」按钮")
other_profiles = tmp / "OtherProfile"
other = other_profiles / "VPPAdminTools"
(other / "Permissions" / "SuperAdmins").mkdir(parents=True)
(other / "Permissions" / "credentials.txt").write_text("", encoding="utf-8")
(other / "Permissions" / "SuperAdmins" / "SuperAdmins.txt").write_text("76561198000000002\n", encoding="utf-8")
win.settings.set("path_profiles", str(other_profiles))
win.ws = core.build_workspace(win.settings)
pp.bind(win.ws)
check(pp._root == other, f"覆盖 A_Profiles 后 VPP 目录自动跟随 ({pp._root})")
check(pp.f_ids.toPlainText() == "76561198000000002", "跟随绑定后读到新 ID")
win.settings.set("path_profiles", "")
win.ws = core.build_workspace(win.settings)
pp.bind(win.ws)
check(pp._root == expect_root, f"清除覆盖后回到默认 A_Profiles/VPPAdminTools ({pp._root})")
check("vpp_admin_dir" not in win.settings.data, "不再写入 vpp_admin_dir 单独设置")

# 11) 真实 A_Profiles 下的 VPP 文件（若存在）也能随绑定读到
for real_profiles in (Path("D:/game/DAYZfwq/dayz1.30/A_Profiles"), Path("E:/game/DAYZfwq/dayz1.30/A_Profiles")):
    real = real_profiles / "VPPAdminTools"
    if real.is_dir():
        win.settings.set("path_profiles", str(real_profiles))
        win.ws = core.build_workspace(win.settings)
        pp.bind(win.ws)
        check(pp._root == real and pp._perm_ok, f"真实 VPPAdminTools 目录随绑定可读 ({real})")
        break

if failures:
    print("VPP PAGE TEST FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("VPP PAGE TESTS PASSED")
