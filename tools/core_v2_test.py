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

        # 预设 + 挂载：客户端模组进模组目录，「仅服务端」(server_mods) 进服务端模组目录
        store = core.PresetStore(data)
        store.upsert("主预设", ["BMWP", "@EXP"], ["@ServerOnly"])
        r = core.apply_preset(ws, repo, store.get("主预设"))
        assert set(core.links_in(ws.mods_dir)) == {"@BMWP", "@EXP"}, r.summary()
        assert set(core.list_server_links(ws)) == {"@ServerOnly"}, "预设的「仅服务端」模组应挂到服务端模组目录"
        assert not r.errors, r.errors

        # 启动参数：独立模式未准备任务前不应有 -mission；客户端与仅服务端分开传
        cmd = core.build_server_cmd(ws, "2302")
        assert not any("-mission" in x.lower() for x in cmd), cmd
        assert any(x.startswith("-mod=") for x in cmd)
        assert any(x.startswith("-serverMod=") for x in cmd)
        assert any(x.startswith("-config=") for x in cmd)
        assert any(x.startswith("-profiles=") for x in cmd)

        # 切预设：客户端目录移除旧的建新的；新预设自己的「仅服务端」照旧挂服务端目录
        store.upsert("备用", ["@CF"], ["@ServerOnly"])
        r2 = core.apply_preset(ws, repo, store.get("备用"))
        assert set(core.links_in(ws.mods_dir)) == {"@CF"}
        assert set(core.list_server_links(ws)) == {"@ServerOnly"}, "新预设的仅服务端模组应保留"
        assert len(r2.removed) >= 2, r2.summary()
        # 预设没标仅服务端 → 服务端目录里的旧链接随之清掉
        store.upsert("备用", ["@CF"], [])
        core.apply_preset(ws, repo, store.get("备用"))
        assert core.list_server_links(ws) == [], "预设不再有仅服务端模组时服务端链接应清空"

        # 手动删除服务端链接（旧接口保留）
        core.add_server_links(ws, repo, ["@ServerOnly"])
        assert set(core.list_server_links(ws)) == {"@ServerOnly"}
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
        # 挂载：客户端预设模组 + 仅服务端模组 合并到根目录（同一目录，走一个 -mod=）
        store = core.PresetStore(data)
        store.upsert("主预设", ["@BMWP"], ["@ServerOnly"])
        ar = core.apply_preset(ws, repo, store.get("主预设"))
        assert set(core.links_in(srv)) >= {"@BMWP", "@ServerOnly"}, ar.summary()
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


def test_custom_mod_repo():
    """自定义模组源（选填）：主源找不到的本地模组（BM CAJAN Local @BM_CAJAN）去自定义源按同名找。"""
    with tempfile.TemporaryDirectory(prefix="dzc_cust_") as t:
        s, data, srv, repo = make_env(Path(t))
        custom = Path(t) / "自定义模组"
        (custom / "@BM_CAJAN").mkdir(parents=True)
        (custom / "@OnlyCustom").mkdir()
        # 主源里也放一个同名的 @BM_CAJAN → 主源优先
        (repo / "@BM_CAJAN").mkdir()
        s.set("mod_repo", str(repo))
        assert [p for p in core.mod_repos(s)] == [repo], "未填自定义源时只有主源"
        s.set("mod_repo_custom", str(custom))
        repos = core.mod_repos(s)
        assert repos == [repo, custom], repos
        s.set("mod_repo_custom", str(repo))
        assert core.mod_repos(s) == [repo], "自定义源与主源相同不重复追加"

        html = Path(t) / "p.html"
        html.write_text(
            '<html><head><meta name="dayz:PresetName" content="测试"/></head><body>'
            '<tr data-type="ModContainer"><td data-type="DisplayName">VPP</td>'
            '<td><span class="from-steam">Steam</span></td>'
            '<td><a href="filedetails/?id=2967825594">x</a></td></tr>'
            '<tr data-type="ModContainer"><td data-type="DisplayName">BM CAJAN</td>'
            '<td><span class="from-local">Local</span></td>'
            '<td><span class="whups" data-type="Link" data-meta="local:BM CAJAN|@BM_CAJAN|" /></td></tr>'
            '</body></html>', encoding="utf-8")
        (repo / "@VPP").mkdir()
        r_no = core.resolve_html_preset(html, repo)
        by_name = {e.name: e for e in r_no.entries}
        assert by_name["VPP"].resolved == "@VPP"
        # 主源有同名 @BM_CAJAN → 命中主源
        assert by_name["BM CAJAN"].resolved == "@BM_CAJAN"
        assert Path(by_name["BM CAJAN"].resolved_from) == repo

        # 主源没有 @BM_CAJAN 时 → 去自定义源找到（用户场景：BM CAJAN Local 在主源找不到）
        shutil.rmtree(repo / "@BM_CAJAN")
        r_yes = core.resolve_html_preset(html, repo, [custom])
        by2 = {e.name: e for e in r_yes.entries}
        assert by2["BM CAJAN"].resolved == "@BM_CAJAN", by2["BM CAJAN"]
        assert Path(by2["BM CAJAN"].resolved_from) == custom, "应标记来自自定义模组源"
        assert Path(by2["VPP"].resolved_from) == repo
        assert not r_yes.missing, [e.name for e in r_yes.missing]

        # 挂载：预设里 @BM_CAJAN 只在自定义源 → apply_preset 传 [主源, 自定义源] 能链接
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        store = core.PresetStore(data)
        store.upsert("测试", ["@VPP", "@BM_CAJAN"], [])
        ws.ensure_dirs()
        rr = core.apply_preset(ws, repos, store.get("测试"))
        assert not rr.errors, rr.summary()
        assert {"@VPP", "@BM_CAJAN"} <= set(core.links_in(ws.mods_dir)), rr.summary()
        assert core._same_dir(core.link_target_real(ws.mods_dir / "@BM_CAJAN"), custom / "@BM_CAJAN")

        # import_html 也支持 extra_repos
        p = store.import_html(html, name="导入自定义", repo=repo, extra_repos=[custom])
        assert "@BM_CAJAN" in p.normalized_mods(), p.normalized_mods()
    print("[PASS] custom mod repo: optional fallback by folder name + mount from custom repo")


def test_server_only_in_mods_and_notes():
    """预设「仅服务端」模组 + 模组备注存储。"""
    with tempfile.TemporaryDirectory(prefix="dzc_sonly_") as t:
        s, data, srv, repo = make_env(Path(t))
        s.set("workspace_mode", core.MODE_INTERNAL)
        ws = core.build_workspace(s)
        ws.ensure_dirs()
        store = core.PresetStore(data)
        # @ServerOnly 同时出现在 mods 与 server_mods → 只算仅服务端，不进客户端目录
        store.upsert("甲", ["@BMWP", "@ServerOnly"], ["@ServerOnly", "@EXP"], note="有备注的预设")
        r = core.apply_preset(ws, repo, store.get("甲"))
        assert not r.errors, r.summary()
        assert set(core.links_in(ws.mods_dir)) == {"@BMWP"}, "仅服务端模组不能进客户端模组目录"
        assert set(core.list_server_links(ws)) == {"@ServerOnly", "@EXP"}, "仅服务端模组挂服务端目录"
        cmd = core.build_server_cmd(ws, "2302")
        mod_arg = [x for x in cmd if x.startswith("-mod=")][0]
        smod_arg = [x for x in cmd if x.startswith("-serverMod=")][0]
        assert "@BMWP" in mod_arg and "@ServerOnly" not in mod_arg, mod_arg
        assert "@ServerOnly" in smod_arg and "@EXP" in smod_arg, smod_arg
        # 备注：upsert 不传 note 时保留原备注
        p = store.upsert("甲", ["@BMWP"], ["@ServerOnly", "@EXP"])
        assert p.note == "有备注的预设", p.note

        # 模组备注表
        notes = core.ModNoteStore(data)
        assert notes.get("@BMWP") == ""
        notes.set("@BMWP", "电池与武器模组")
        notes.set("@EXP", "  ")
        assert notes.get("@EXP") == "", "空白备注不保存"
        notes2 = core.ModNoteStore(data)
        assert notes2.get("@BMWP") == "电池与武器模组", notes2.notes
        notes2.set("@BMWP", "")
        assert core.ModNoteStore(data).get("@BMWP") == "", "清空备注要持久化"
    print("[PASS] server-only mods in preset + mod note store")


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
    test_custom_mod_repo()
    test_server_only_in_mods_and_notes()
    print("ALL CORE V2 TESTS PASSED")
