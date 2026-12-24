"""回归：Steam 自动识别 / 内置 CFG 统一 / 无 mpmissions 提醒 / 地图任务目录防护。

运行：python tools/steam_detect_test.py
"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402
from app import core, window_v2  # noqa: E402
from app.config_page import ConfigPage  # noqa: E402

app = QApplication.instance() or QApplication([])
FAILS = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


def esc(p: Path) -> str:
    return str(p).replace("\\", "\\\\")


# ---------------------------------------------------------------- 1) Steam 自动识别
def test_steam_detect():
    with tempfile.TemporaryDirectory(prefix="dzc_steam_") as t:
        t = Path(t)
        steam = t / "Steam"
        (steam / "steamapps" / "common").mkdir(parents=True)
        lib2 = t / "SteamLibrary"
        # 服务器放第二库里；模组源（!Workshop）放 Steam 根库
        srv = lib2 / "steamapps" / "common" / "DayZServer"
        srv.mkdir(parents=True)
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        repo = steam / "steamapps" / "common" / "DayZ" / "!Workshop"
        (repo / "@CF").mkdir(parents=True)
        (repo / "@EXP").mkdir()
        vdf = steam / "steamapps" / "libraryfolders.vdf"
        vdf.write_text(
            '"libraryfolders"\n{\n'
            f'\t"0"\n\t{{\n\t\t"path"\t\t"{esc(steam)}"\n\t\t"apps"\n\t\t{{\n\t\t\t"221100"\t\t"100"\n\t\t}}\n\t}}\n'
            f'\t"1"\n\t{{\n\t\t"path"\t\t"{esc(lib2)}"\n\t}}\n'
            '}\n',
            encoding="utf-8",
        )
        a = core.detect_steam_assets(steam_roots=[steam])
        check(len(a.libraries) == 2, f"libraryfolders.vdf 解析出 2 个库（实际 {len(a.libraries)}）")
        check(a.server_dir is not None and a.server_dir == srv.resolve(),
              f"第二库找到 DayZServer（{a.server_dir}）")
        check(a.repo_dir is not None and a.repo_dir == repo.resolve(),
              f"找到 DayZ/!Workshop 模组源（{a.repo_dir}）")
        check(len(core.list_repo_mods(a.repo_dir)) == 2, "模组源可列出 @CF/@EXP")

        # 旧版 vdf（数字键直接映射路径）
        old = Path(t) / "old.vdf"
        old.write_text('"LibraryFolders"\n{\n\t"1"\t\t"%s"\n}\n' % esc(lib2), encoding="utf-8")
        paths = core._vdf_library_paths(old)
        check(len(paths) == 1 and paths[0] == lib2, f"旧版 libraryfolders.vdf 兼容（{paths}）")

        # 没有 Steam / 空目录
        empty = core.detect_steam_assets(steam_roots=[t / "not_exist"])
        check(empty.server_dir is None and empty.repo_dir is None, "找不到 Steam 时返回空")
    print("[PASS] steam detect: libraryfolders / server / workshop")


# ---------------------------------------------------------------- 2) 无 mpmissions 提醒
def test_mpmissions_notice():
    with tempfile.TemporaryDirectory(prefix="dzc_notice_") as t:
        t = Path(t)
        data = t / "soft" / "data"
        data.mkdir(parents=True)
        srv = t / "srv"
        srv.mkdir()
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        s = core.Settings(data)
        s.set("server_root", str(srv))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        check(ws.valid, "服务器无 mpmissions 时仍视为可用（valid=True）")
        check(any("服务器无 mpmissions" in n and "需手动配置" in n for n in ws.notices),
              f"internal 无 mpmissions → notices 提醒（{ws.notices}）")
        # mpmissions 存在但为空
        (srv / "mpmissions").mkdir()
        ws2 = core.build_workspace(s)
        check(any("没有地图任务" in n for n in ws2.notices), f"mpmissions 为空也提醒（{ws2.notices}）")
        # server 模式不产生这条提醒
        s.set("workspace_mode", core.MODE_SERVER)
        check(not core.build_workspace(s).notices, "server 模式不产生 mpmissions 提醒")
    print("[PASS] workspace notices: 服务器无 mpmissions 需手动配置")


# ---------------------------------------------------------------- 3) 内置 CFG 统一
def test_builtin_cfg_unified():
    with tempfile.TemporaryDirectory(prefix="dzc_cfg_") as t:
        t = Path(t)
        data = t / "soft" / "data"
        data.mkdir(parents=True)
        tpl = data / "defaults" / "serverDZ.cfg"
        tpl.parent.mkdir()
        tpl.write_text('hostname = "内置全面汉化版";\ntemplate = "dayzOffline.chernarusplus";\n', encoding="utf-8")

        srv = t / "srv"
        srv.mkdir()
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        (srv / "serverDZ.cfg").write_text('hostname = "EXAMPLE NAME";  // Server name\n', encoding="utf-8")
        (srv / "mpmissions" / "dayzOffline.chernarusplus" / "db").mkdir(parents=True)

        s = core.Settings(data)
        s.set("server_root", str(srv))

        # internal：工作区里是官方示例 CFG → 备份并换成内置全面版；不是示例则保留
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        ws.work_dir.mkdir(parents=True)
        ws.cfg_path.write_text('hostname = "EXAMPLE NAME";  // Server name\n', encoding="utf-8")
        rep = core.deploy_workspace(ws)
        txt = ws.cfg_path.read_text(encoding="utf-8")
        baks = list(ws.work_dir.glob("serverDZ.cfg.bak_official_*"))
        check("内置全面汉化版" in txt, "internal：官方示例 CFG 被内置模板替换")
        check(len(baks) == 1 and "EXAMPLE NAME" in baks[0].read_text(encoding="utf-8"),
              "internal：替换前官方示例已备份 (.bak_official_*)")
        check("替换" in rep.cfg, f"internal：部署报告说明已替换（{rep.cfg}）")
        check(not rep.warnings, f"服务器有 mpmissions 任务时不提醒（{rep.warnings}）")

        # internal：用户自己的 CFG 不覆盖
        ws.cfg_path.write_text('hostname = "我自己的服";\n', encoding="utf-8")
        rep_k = core.deploy_workspace(ws)
        check("我自己的服" in ws.cfg_path.read_text(encoding="utf-8"), "internal：用户自定义 CFG 不被覆盖")
        check("未覆盖" in rep_k.cfg, f"internal：报告注明未覆盖（{rep_k.cfg}）")

        # internal：服务器无 mpmissions → DeployReport warnings
        srv2 = t / "srv_nomp"; srv2.mkdir()
        (srv2 / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        (srv2 / "serverDZ.cfg").write_text('hostname = "EXAMPLE NAME";\n', encoding="utf-8")
        s.set("server_root", str(srv2)); s.set("workspace_mode", core.MODE_INTERNAL)
        s.set("work_dir", str(t / "work_nomp"))  # 独立工作目录，避免复用之前的 work_dir
        ws2 = core.build_workspace(s)
        rep2 = core.deploy_workspace(ws2)
        check(any("服务器无 mpmissions" in w for w in rep2.warnings), f"internal 无 mpmissions → warnings（{rep2.warnings}）")
        check("内置全面汉化版" in ws2.cfg_path.read_text(encoding="utf-8"), "internal：无 CFG 时写入内置模板")
        check("⚠ 提醒" in rep2.summary(), "部署摘要显示 ⚠ 提醒")

        # server 模式：官方示例 cfg → 备份后替换为内置；自定义 cfg 不动
        s.set("server_root", str(srv)); s.set("workspace_mode", core.MODE_SERVER)
        (srv / "serverDZ.cfg").write_text('hostname = "EXAMPLE NAME";\n', encoding="utf-8")
        ws3 = core.build_workspace(s)
        rep3 = core.deploy_workspace(ws3)
        check("内置全面汉化版" in (srv / "serverDZ.cfg").read_text(encoding="utf-8"),
              "server 模式：官方示例 CFG 被内置模板替换")
        check(len(list(srv.glob("serverDZ.cfg.bak_official_*"))) == 1, "server 模式：原示例已备份")
        (srv / "serverDZ.cfg").write_text('hostname = "服务器自己的";\n', encoding="utf-8")
        rep4 = core.deploy_workspace(ws3)
        check("服务器自己的" in (srv / "serverDZ.cfg").read_text(encoding="utf-8") and not rep4.cfg,
              "server 模式：非示例 CFG 不覆盖且 rep.cfg 为空")
    print("[PASS] builtin cfg: internal / server both default to bundled full-CN cfg")


# ---------------------------------------------------------------- 4) 任务目录防护
def test_active_mission_guard():
    with tempfile.TemporaryDirectory(prefix="dzc_mission_") as t:
        t = Path(t)
        data = t / "soft" / "data"; data.mkdir(parents=True)
        srv = t / "srv"; srv.mkdir()
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        s = core.Settings(data)
        s.set("server_root", str(srv)); s.set("workspace_mode", core.MODE_INTERNAL)

        # CFG 没有 template → active_mission_dir = None（绝不返回 mpmissions 根）
        (srv / "serverDZ.cfg").write_text('hostname = "无模板";\n', encoding="utf-8")
        ws = core.build_workspace(s)
        ws.work_dir.mkdir(parents=True)
        ws.missions_dir.mkdir()
        check(core.map_template(ws) == "", "CFG 无 template 时 map_template 为空")
        check(core.active_mission_dir(ws) is None, "无 template → active_mission_dir=None（不是 mpmissions 根）")

        # template 有但两处目录都不存在 → None
        (srv / "serverDZ.cfg").write_text('template = "dayzOffline.chernarusplus";\n', encoding="utf-8")
        check(core.active_mission_dir(ws) is None, "任务目录不存在 → active_mission_dir=None")

        # 只有服务器有 → 服务器目录；工作区也有 → 工作区优先
        real_srv = srv / "mpmissions" / "dayzOffline.chernarusplus"; (real_srv / "db").mkdir(parents=True)
        check(core.active_mission_dir(ws) == real_srv, "工作区无任务时回退服务器同名任务目录")
        real_ws = ws.missions_dir / "dayzOffline.chernarusplus"; (real_ws / "db").mkdir(parents=True)
        check(core.active_mission_dir(ws) == real_ws, "工作区有任务时优先工作区目录")

        # ConfigPage._mission_dir 拒绝 mpmissions 根（防 MOD_types 写进根目录）
        fake_root = SimpleNamespace(_sources={"map": str(ws.missions_dir)})
        check(ConfigPage._mission_dir(fake_root) is None, "ConfigPage 拒绝把 mpmissions 根当任务目录")
        fake_ok = SimpleNamespace(_sources={"map": str(real_ws)})
        check(ConfigPage._mission_dir(fake_ok) == real_ws, "ConfigPage 正常识别真实任务目录")
    print("[PASS] active mission guard: mpmissions 根不会被当任务目录")


# ---------------------------------------------------------------- 5) 向导自动识别 UI
def test_wizard_auto_detect():
    with tempfile.TemporaryDirectory(prefix="dzc_wiz_") as t:
        t = Path(t)
        data = t / "soft" / "data"; data.mkdir(parents=True)
        srv = t / "DayZServer"; srv.mkdir()
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        (srv / "serverDZ.cfg").write_text('hostname = "t";\n', encoding="utf-8")
        repo = t / "DayZ" / "!Workshop"; (repo / "@CF").mkdir(parents=True)
        other = t / "OtherServer"; other.mkdir()
        (other / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        (other / "mpmissions" / "dayzOffline.chernarusplus" / "db").mkdir(parents=True)

        orig = core.detect_steam_assets
        core.detect_steam_assets = lambda *a, **k: core.SteamAssets(
            server_dirs=[srv], repo_dirs=[repo])
        try:
            s = core.Settings(data)   # 空设置 → 向导自动识别填入
            wiz = window_v2.ModeWizard(s)
            check(wiz.ed_server.text() == str(srv), f"向导自动填入服务器目录（{wiz.ed_server.text()}）")
            check("Steam 自动识别" in wiz.lbl_server_check.text(), "向导显示『Steam 自动识别』标记")
            check("服务器无 mpmissions" in wiz.lbl_server_check.text(), "向导提示服务器无 mpmissions 需手动配置")
            check(wiz.ed_repo.text() == str(repo), f"向导自动填入模组源（{wiz.ed_repo.text()}）")
            check("Steam 自动识别" in wiz.lbl_repo_found.text() and "1 个 @ 模组" in wiz.lbl_repo_found.text(),
                  f"向导显示模组源已识别与模组数（{wiz.lbl_repo_found.text()}）")

            # 手动改回（自动识别不对时）：清掉自动标记，以手动路径为准
            wiz.ed_server.setText(str(other))
            wiz._auto_server_hint = False
            wiz._check_server()
            check("✘" not in wiz.lbl_server_check.text() and "服务器 mpmissions" not in wiz.lbl_server_check.text()
                  and "没有地图任务" not in wiz.lbl_server_check.text(),
                  "手动指向有地图任务的目录后不再报无地图任务")
            check("Steam 自动识别" not in wiz.lbl_server_check.text(), "手动修改后不显示自动识别标记")

            # 点「自动识别」会覆盖为 Steam 识别结果
            wiz._auto_detect_server(manual=True)
            check(wiz.ed_server.text() == str(srv), "点『自动识别』重新填入 Steam 识别结果")

            # 已有设置值不会被自动识别覆盖
            s2 = core.Settings(data)
            s2.set("server_root", str(other)); s2.set("mod_repo", str(repo))
            wiz2 = window_v2.ModeWizard(s2)
            check(wiz2.ed_server.text() == str(other), "已有服务器目录设置不被自动识别覆盖")
        finally:
            core.detect_steam_assets = orig

        # Steam 找不到 → 提示手动选择
        core.detect_steam_assets = lambda *a, **k: core.SteamAssets()
        try:
            s3 = core.Settings(t / "soft2" / "data")
            wiz3 = window_v2.ModeWizard(s3)
            check(wiz3.ed_server.text() == "" and "未在 Steam" in wiz3.lbl_server_check.text(),
                  "Steam 找不到时提示手动选择服务器目录")
            check(wiz3.ed_repo.text() == "" and "未在 Steam" in wiz3.lbl_repo_found.text(),
                  "Steam 找不到时提示手动选择模组源")
        finally:
            core.detect_steam_assets = orig
    print("[PASS] wizard auto detect: Steam 填充 / 手动改 / 提示手动选择")


if __name__ == "__main__":
    test_steam_detect()
    test_mpmissions_notice()
    test_builtin_cfg_unified()
    test_active_mission_guard()
    test_wizard_auto_detect()
    if FAILS:
        print(f"\n失败 {len(FAILS)} 项")
        sys.exit(1)
    print("\nALL STEAM DETECT TESTS PASSED")
