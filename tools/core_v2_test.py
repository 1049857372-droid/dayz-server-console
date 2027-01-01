"""v2 核心逻辑自检（纯 Python，无需 PySide6）。

覆盖：双模式工作区 / 模组源探测 / 预设挂载 / 任务复制 / 启动参数铁律。
运行：python tools/core_v2_test.py
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import core  # noqa: E402


def make_env(tmp: Path):
    data = tmp / "software" / "data"
    data.mkdir(parents=True)
    srv = tmp / "DayZServer"
    srv.mkdir()
    (srv / core.SERVER_EXE_NAME).write_text("exe")
    (srv / "serverDZ.cfg").write_text('hostname="test";\ntemplate="dayzOffline.chernarusplus";\n')
    ms = srv / "mpmissions" / "dayzOffline.chernarusplus"
    (ms / "db").mkdir(parents=True)
    (ms / "db" / "types.xml").write_text("<types/>")
    repo = srv.parent / "DayZ" / "!Workshop"
    repo.mkdir(parents=True)
    for n in ("@BMWP", "@EXP", "@CF", "@ServerOnly"):
        (repo / n).mkdir()
    s = core.Settings(data)
    s.set("server_root", str(srv))
    return s, data, srv, repo


def test_internal_mode():
    with tempfile.TemporaryDirectory(prefix="dzc_int_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        assert ws.mode == core.MODE_INTERNAL
        assert str(ws.mods_dir).startswith(str(s.app_root)), ws.mods_dir
        ws.ensure_dirs()
        for d in (ws.mods_dir, ws.server_mods_dir, ws.profiles_dir, ws.cfg_dir, ws.missions_dir):
            assert d.is_dir(), d

        # 模组源探测（优先 DayZ/!Workshop）
        assert core.detect_mod_repo(srv) == repo

        # 预设 + 挂载：★ 服务端模组不再走预设，只挂客户端模组
        store = core.PresetStore(data)
        store.upsert("主预设", ["BMWP", "@EXP"], ["@ServerOnly"])
        r = core.apply_preset(ws, repo, store.get("主预设"))
        assert set(core.links_in(ws.mods_dir)) == {"@BMWP", "@EXP"}, r.summary()
        assert core.links_in(ws.server_mods_dir) == {}, "预设的 server_mods 不应再挂到服务端目录"
        assert not r.errors, r.errors

        # 服务端模组：纯手动加/删链接
        ra = core.add_server_links(ws, repo, ["@ServerOnly"])
        assert set(core.list_server_links(ws)) == {"@ServerOnly"}, ra.summary()
        assert not ra.errors, ra.errors

        # 启动参数：独立模式未准备任务前不应有 -mission
        cmd = core.build_server_cmd(ws, "2302")
        assert not any("-mission" in x.lower() for x in cmd), cmd
        assert any(x.startswith("-mod=") for x in cmd)
        assert any(x.startswith("-serverMod=") for x in cmd)
        assert any(x.startswith("-config=") for x in cmd)
        assert any(x.startswith("-profiles=") for x in cmd)

        # 切预设：客户端目录移除旧的建新的；手动服务端链接必须保留
        store.upsert("备用", ["@CF"], [])
        r2 = core.apply_preset(ws, repo, store.get("备用"), server_extras=core.list_server_links(ws))
        assert set(core.links_in(ws.mods_dir)) == {"@CF"}
        assert set(core.list_server_links(ws)) == {"@ServerOnly"}, "切预设不能删手动服务端模组"
        assert len(r2.removed) >= 2, r2.summary()

        # 手动删除服务端链接
        core.remove_server_links(ws, ["@ServerOnly"])
        assert core.list_server_links(ws) == []

        # 任务：工作区空 → 自动从服务器复制；软件自己的 备份/、_ce_backups 不复制
        src_ms = srv / "mpmissions" / "dayzOffline.chernarusplus"
        (src_ms / "备份" / "测试").mkdir(parents=True)
        (src_ms / "备份" / "backup.json").write_text("{}", encoding="utf-8")
        (src_ms / "_ce_backups").mkdir()
        (src_ms / "_ce_backups" / "x.xml").write_text("<x/>", encoding="utf-8")
        (src_ms / "expansion").mkdir()
        (src_ms / "expansion" / "settings.json").write_text("{}", encoding="utf-8")
        assert not core.list_mission_folders(ws, "internal")
        r3 = core.prepare_internal_missions(ws)
        dst_ms = ws.missions_dir / "dayzOffline.chernarusplus"
        assert (dst_ms / "db" / "types.xml").is_file()
        assert not (dst_ms / "备份").exists(), "复制任务不能带走 备份/（否则新工作区冒出旧预设）"
        assert not (dst_ms / "_ce_backups").exists(), "复制任务不能带走 _ce_backups"
        assert (dst_ms / "expansion" / "settings.json").is_file(), "任务里的其它文件应照常复制"
        assert any("复制任务" in x for x in r3.created), r3.summary()
        assert not core.is_link(dst_ms), "工作区地图应是复制出来的真实目录"
        assert not core.is_link(src_ms), "不能改动服务器 mpmissions（不建 junction）"
        assert (src_ms / "db" / "types.xml").is_file(), "服务器原任务目录应保持原样"
        # ★ 独立模式：-mission 指向工作区副本，存档就写在工作区 mpmissions 里
        cmd2 = core.build_server_cmd(ws, "2302")
        assert f"-mission={dst_ms}" in cmd2, cmd2
    print("[PASS] internal mode: dirs / repo / preset mount / switch / copy missions / -mission workspace")


def test_internal_missing_mission_task():
    """独立模式：地图在服务器和工作区都没有任务文件 → report.missing（界面弹窗提醒），不建链接。"""
    with tempfile.TemporaryDirectory(prefix="dzc_miss_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        ws.ensure_dirs()
        # CFG template 换成一张两边都没有的地图
        ws.cfg_path.write_text('hostname="test";\ntemplate="dayzOffline.custom";\n', encoding="utf-8")
        r = core.prepare_internal_missions(ws)
        assert r.missing == ["dayzOffline.custom"], r.missing
        assert any("地图任务缺失" in c for c in r.changes), r.changes
        assert "dayzOffline.custom" in core.missing_mission_message(ws, "dayzOffline.custom")
        cmd = core.build_server_cmd(ws, "2302")
        assert not any(x.startswith("-mission=") for x in cmd), "缺任务时不能传 -mission 指向不存在的目录"
        assert not any(core.is_link(p) for p in (srv / "mpmissions").iterdir()), "不得建 junction"
    print("[PASS] internal missing mission: report.missing + message, no link, no -mission")


def test_internal_missions_no_link_keep_storage():
    """独立模式：服务器已有同名实体地图目录时保持原样，不备份/不链接；工作区副本单独存在。"""
    with tempfile.TemporaryDirectory(prefix="dzc_msn_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        ws.ensure_dirs()
        src_ms = srv / "mpmissions" / "dayzOffline.chernarusplus"
        dst_ms = ws.missions_dir / "dayzOffline.chernarusplus"
        # 工作区任务副本
        shutil.copytree(src_ms, dst_ms)
        # 服务器地图目录里有一份旧存档（不应被搬走或删除）
        (src_ms / "storage_3" / "data").mkdir(parents=True)
        (src_ms / "storage_3" / "data" / "types.bin").write_text("server-save")
        r = core.prepare_internal_missions(ws)
        assert not r.errors, r.summary()
        assert not r.missing
        assert not core.is_link(src_ms), "服务器地图目录不能被改成 junction"
        assert (src_ms / "storage_3" / "data" / "types.bin").read_text() == "server-save"
        assert not (dst_ms / "storage_3").exists(), "工作区存档必须由工作区地图自己生成"
        assert not (srv / "_mpmissions_server_backup").exists(), "不再改名备份服务器地图目录"
        cmd = core.build_server_cmd(ws, "2302")
        assert f"-mission={dst_ms}" in cmd, cmd
    print("[PASS] internal missions: no junction / server dir untouched / -mission workspace")


def test_server_mode():
    with tempfile.TemporaryDirectory(prefix="dzc_srv_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_SERVER)
        ws = core.build_workspace(s)
        assert ws.mode == core.MODE_SERVER
        assert ws.shared_mods_dir, "server 模式两模组目录应合一"
        # ★ server 模式：模组直接挂服务器根目录，不建 A_Mods / A_ServerMods
        assert ws.mods_dir == srv
        assert ws.server_mods_dir == srv
        assert ws.profiles_dir == srv / "A_Profiles"
        assert ws.cfg_path == srv / "serverDZ.cfg"
        assert ws.missions_dir == srv / "mpmissions"
        # 服务器模式不复制任务
        r = core.copy_server_missions_to_workspace(ws)
        assert not r.created
        # 挂载：客户端预设模组 + 手动服务端模组 合并到根目录，不被互相删除
        store = core.PresetStore(data)
        store.upsert("主预设", ["@BMWP"], [])
        core.add_server_links(ws, repo, ["@ServerOnly"])  # 服务端模组纯手动
        ar = core.apply_preset(ws, repo, store.get("主预设"), server_extras=core.list_server_links(ws))
        assert set(core.links_in(srv)) == {"@BMWP", "@ServerOnly"}, ar.summary()
        assert not ar.errors, ar.errors
        # 启动参数：全部走 -mod=，没有 -serverMod=，且无 -mission
        cmd = core.build_server_cmd(ws, "2302")
        assert not any("-mission" in x.lower() for x in cmd), cmd
        assert not any(x.startswith("-serverMod=") for x in cmd), cmd
        assert any(x.startswith("-mod=") for x in cmd)
    print("[PASS] server mode: mods at server root / merged mount / single -mod= / no mission copy")


def test_deploy_workspace():
    with tempfile.TemporaryDirectory(prefix="dzc_dep_") as t:
        # 独立模式：部署到软件工作区，复制 CFG + 地图任务
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        # 用临时造的「独立版正式 CFG」作为来源，验证按 cfg_source 复制
        indep_cfg = Path(t) / "indep_serverDZ.cfg"
        indep_cfg.write_text('hostname = "BM生存";\n', encoding="utf-8")
        rep = core.deploy_workspace(ws, cfg_source=str(indep_cfg))
        assert set(rep.dirs) == {"模组挂载目录", "服务端模组目录", "模组存档目录", "地图任务目录"}, rep.summary()
        assert ws.cfg_path == ws.work_dir / "serverDZ.cfg", f"serverDZ.cfg 应直接放根目录 ({ws.cfg_path})"
        assert not (ws.work_dir / "CFG").exists(), "不应再建 CFG 子目录"
        assert ws.cfg_path.is_file() and "BM生存" in ws.cfg_path.read_text(encoding="utf-8"), "应从 cfg_source 复制"
        assert (ws.missions_dir / "dayzOffline.chernarusplus" / "db" / "types.xml").is_file()
        assert "dayzOffline.chernarusplus" in rep.missions, rep.summary()
        # 幂等：再部署一次不报错、不重复复制
        rep2 = core.deploy_workspace(ws)
        assert not rep2.errors, rep2.errors
        assert not rep2.missions, rep2.summary()

    with tempfile.TemporaryDirectory(prefix="dzc_deps_") as t:
        # 服务器模式：模组挂服务器根目录，不建 A_Mods/A_ServerMods，只建 A_Profiles
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_SERVER)
        ws = core.build_workspace(s)
        rep = core.deploy_workspace(ws)
        assert set(rep.dirs) == {"模组存档目录"}, rep.summary()
        assert not (srv / "A_Mods").exists() and not (srv / "A_ServerMods").exists()
        assert not rep.cfg and not rep.missions
    print("[PASS] deploy_workspace: internal copies cfg+missions / server only A_Profiles / idempotent")


def test_overrides():
    with tempfile.TemporaryDirectory(prefix="dzc_ovr_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_SERVER)
        custom = Path(t) / "自定义Mods"
        custom_s = Path(t) / "自定义ServerMods"
        s.set("path_mods", str(custom))
        s.set("path_server_mods", str(custom_s))
        ws = core.build_workspace(s)
        assert ws.mods_dir == custom
        assert ws.server_mods_dir == custom_s
        assert not ws.shared_mods_dir, "两个不同覆盖路径时不应共享"
    print("[PASS] path overrides (two distinct mod dirs => not shared)")


def test_builtin_cfg_template():
    with tempfile.TemporaryDirectory(prefix="dzc_bcfg_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        assert s.get("cfg_source") is None, "设置默认不应再有外部 CFG 来源路径"
        tpl = core.builtin_cfg_template(s.app_root)
        tpl.parent.mkdir(parents=True, exist_ok=True)
        tpl.write_text('hostname = "内置模板";\n', encoding="utf-8")
        ws = core.build_workspace(s)
        rep = core.deploy_workspace(ws)  # 不传 cfg_source：默认用软件内置模板写入
        assert not rep.errors, rep.errors
        assert ws.cfg_path.is_file(), "应把内置模板写入工作区"
        assert "内置模板" in ws.cfg_path.read_text(encoding="utf-8"), "CFG 应来自内置模板而非服务器 cfg"
    print("[PASS] builtin cfg template: deploy writes bundled default CFG without cfg_source")


def test_preset_import():
    with tempfile.TemporaryDirectory(prefix="dzc_imp_") as t:
        s, data, srv, repo = make_env(Path(t))
        store = core.PresetStore(data)
        # 真实 DayZ Launcher 格式：显示名 + steam id；模组源里实体目录按 id 命名
        html = Path(t) / "p.html"
        html.write_text(
            '<html><head><meta name="dayz:PresetName" content="车臣"/></head><body>'
            '<tr data-type="ModContainer"><td data-type="DisplayName">CF</td>'
            '<td><a href="filedetails/?id=1559212036">x</a></td></tr>'
            '<tr data-type="ModContainer"><td data-type="DisplayName">Dabs Framework</td>'
            '<td><a href="filedetails/?id=2545327648">x</a></td></tr>'
            '</body></html>', encoding="utf-8")
        # 模组源里放两个实体：一个按 id，一个按名字
        (repo / "1559212036").mkdir(exist_ok=True)
        (repo / "@DabsFramework").mkdir(exist_ok=True)
        result = core.resolve_html_preset(html, repo)
        assert result.preset_name == "车臣", result.preset_name
        assert len(result.entries) == 2
        found = {e.name: e.resolved for e in result.found}
        # CF：名字命中夹具里的 @CF；Dabs Framework：宽松名匹配到 @DabsFramework
        assert found["CF"] in ("@CF", "1559212036"), found
        assert found["Dabs Framework"] == "@DabsFramework", found
        p = store.import_html(html, repo=repo)
        assert "@DabsFramework" in p.normalized_mods(), p.normalized_mods()
        assert len(result.found) == 2 and not result.missing
        lc = Path(t) / "launcher_config.json"
        lc.write_text(json.dumps({"mods": ["E:\\x\\@A"], "server_mods": ["@B"]}), encoding="utf-8")
        p2 = store.import_launcher_json(lc)
        assert p2.normalized_mods() == ["@A"]
        assert p2.normalized_server_mods() == ["@B"]
    print("[PASS] preset import: html(id+name resolve) + launcher.json")


def test_server_links_direct_paths():
    """服务端模组：可直接链接模组源以外的任意文件夹（链接名自动补 @）。"""
    with tempfile.TemporaryDirectory(prefix="dzc_smod_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        ext = Path(t) / "外部模组"
        (ext / "@Outside").mkdir(parents=True)
        (ext / "@Outside" / "addons").mkdir()
        (ext / "PlainMod").mkdir()
        r = core.add_server_links_paths(ws, [("@Outside", ext / "@Outside"), ("PlainMod", ext / "PlainMod")])
        assert not r.errors, r.errors
        assert set(r.created) == {"@Outside", "@PlainMod"}, r.summary()
        assert set(core.list_server_links(ws)) == {"@Outside", "@PlainMod"}
        assert core._same_dir(core.link_target_real(ws.server_mods_dir / "@PlainMod"), (ext / "PlainMod").resolve())
        assert (ext / "PlainMod").is_dir(), "不能动源目录"
        # 重复链接同一来源：保留不重建
        r2 = core.add_server_links_paths(ws, [("@Outside", ext / "@Outside")])
        assert r2.kept == ["@Outside"] and not r2.errors, r2.summary()
        # 不存在的来源：记 missing，不残留链接
        r3 = core.add_server_links_paths(ws, [("@Ghost", ext / "@Ghost")])
        assert r3.missing == ["@Ghost"] and not (ws.server_mods_dir / "@Ghost").exists()
        # 拆除只拆链接，源目录仍在
        rr = core.remove_server_links(ws, ["@PlainMod"])
        assert rr.removed == ["@PlainMod"]
        assert (ext / "PlainMod").is_dir()
    print("[PASS] server mods: direct arbitrary folder links (auto @ prefix, kept/missing/remove)")


if __name__ == "__main__":
    test_internal_mode()
    test_internal_missing_mission_task()
    test_internal_missions_no_link_keep_storage()
    test_server_mode()
    test_deploy_workspace()
    test_overrides()
    test_builtin_cfg_template()
    test_preset_import()
    test_server_links_direct_paths()
    print("ALL CORE V2 TESTS PASSED")
