"""回归：地图配置 ·「EXP 安装」（exp_install 纯逻辑 + ExpInstallPage 界面 + CE 保护）。

运行：python tools/exp_install_test.py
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

from app import ce_doc, ce_ops, core, exp_install as EI, snapshots, window_v2  # noqa: E402
from app import exp_install_page as EIP  # noqa: E402

app = QApplication.instance() or QApplication([])
FAILS: list[str] = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


# 本机真实 EXP 地图模板包（不存在时跳过模板相关断言）
PKG = Path("D:/game/DAYZ_模组工作区/A_A配置文件/地图文件/"
           "DayZ-Expansion-Missions-master/DayZ-Expansion-Missions-master")
TPL = PKG / "Template" / "Chernarus"
HAS_TPL = (TPL / "expansion_ce").is_dir()


def make_mission(mission: Path, *, ce_text: str | None = None, ev_text: str | None = None) -> None:
    mission.mkdir(parents=True, exist_ok=True)
    if ce_text is None:
        ce_text = (
            '\ufeff<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\r\n'
            '<economycore>\r\n'
            '\t<ce folder="MOD_types">\r\n'
            '\t\t<file name="x.xml" type="types" />\r\n'
            '\t</ce>\r\n'
            '</economycore>\r\n'
        )
    if ev_text is None:
        ev_text = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n'
            '<eventposdef>\n'
            '\t<event name="VehicleUAZ">\n'
            '\t\t<pos x="1" z="2" a="0"/>\n'
            '\t</event>\n'
            '</eventposdef>\n'
        )
    (mission / "cfgeconomycore.xml").write_bytes(ce_text.encode("utf-8"))
    (mission / "cfgeventspawns.xml").write_text(ev_text, encoding="utf-8")


def test_template():
    if not HAS_TPL:
        print("[SKIP] 模板包不存在，跳过模板识别断言")
        return
    info = EI.inspect_template(TPL, "Chernarus")
    check(info is not None, "inspect_template 识别 Template/Chernarus")
    check(len(info.expansion_files) == 14, f"expansion/ 文件数 14（{len(info.expansion_files)}）")
    check(len(info.ce_files) == 3, f"expansion_ce/ 文件数 3（{len(info.ce_files)}）")
    check(info.ce_entries == [
        ("expansion_types.xml", "types"),
        ("expansion_spawnabletypes.xml", "spawnabletypes"),
        ("expansion_events.xml", "events"),
    ], f"模板 CE 登记 3 条 ({info.ce_entries})")
    check(len(info.events) == 11 and "VehicleVodnik" in info.event_names,
          f"模板坐标事件 11 个 ({len(info.events)})")
    check(not info.warnings, f"Chernarus 模板无警告 ({info.warnings})")

    enoch = EI.inspect_template(PKG / "Template" / "Enoch", "Enoch")
    check(enoch is not None and not enoch.expansion_files
          and any("expansion/" in w for w in enoch.warnings),
          "Template/Enoch 没有 expansion/ 时给出警告")

    check(EI.is_template_dir(TPL), "is_template_dir(Chernarus) = True")
    check(not EI.is_template_dir(PKG / "Template"), "is_template_dir(Template 目录本身) = False")
    check(not EI.is_template_dir(PKG / "Template" / "0_INCOMPLETE"), "is_template_dir(0_INCOMPLETE) = False")

    keys = EI._map_keys("dayzOffline.chernarusplus")
    check("chernarusplus" in keys and "chernarus" in keys, f"_map_keys 含 chernarusplus/chernarus ({keys})")

    res = EI.resolve_templates(PKG, "dayzOffline.chernarusplus")
    check(bool(res) and res[0][1] == TPL and res[0][2],
          f"resolve_templates(包根) 首项 = Chernarus 且匹配当前地图 ({res[0] if res else None})")
    res = EI.resolve_templates(PKG / "Template", "dayzOffline.enoch")
    check(bool(res) and res[0][1].name == "Enoch" and res[0][2],
          f"resolve_templates(Template 目录, enoch) 首项 = Enoch ({res[0] if res else None})")
    res = EI.resolve_templates(TPL, "dayzOffline.chernarusplus")
    check(len(res) == 1 and res[0][1] == TPL and res[0][0] == "Chernarus",
          f"resolve_templates(直接选 Chernarus) 只返回它自己 ({res})")
    check(EI.resolve_templates(PKG / "不存在", "x") == [], "resolve_templates(不存在目录) = []")


def test_plan():
    if not HAS_TPL:
        return
    with tempfile.TemporaryDirectory(prefix="dzc_exp_plan_") as t:
        mission = Path(t) / "dayzOffline.chernarusplus"
        make_mission(mission)
        plan = EI.plan_install(mission, TPL, map_name="chernarus")
        check(plan["ok"] and not plan["errors"], "plan_install 成功")
        acts = {a: sum(1 for c in plan["copy"] if c["action"] == a)
                for a in ("copy", "overwrite", "skip_exist", "skip_same")}
        check(acts == {"copy": 17, "overwrite": 0, "skip_exist": 0, "skip_same": 0},
              f"全新地图：17 个文件全部新增 ({acts})")
        check(plan["ce"]["will_add"] and not plan["ce"]["exists"], "CE 登记待写入")
        check(len(plan["events"]["add"]) == 10 and plan["events"]["skip"] == ["VehicleUAZ"],
              f"坐标事件：新增 10 / 同名跳过 VehicleUAZ ({len(plan['events']['add'])}, {plan['events']['skip']})")
        text = EI.describe_plan(plan)
        check("expansion/ 14 个文件" in text and "expansion_ce/ 3 个文件" in text
              and "同名已存在跳过 1 个" in text, "describe_plan 预览文案完整")

        # 已有同名文件（内容不同）→ 默认跳过；勾选覆盖 → overwrite；内容相同 → skip_same
        first = plan["copy"][0]["rel"]
        dest = mission / first
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("OLD", encoding="utf-8")
        p2 = EI.plan_install(mission, TPL)
        act = {c["rel"]: c["action"] for c in p2["copy"]}
        check(act.get(first) == "skip_exist", f"已有同名文件默认跳过 ({act.get(first)})")
        p3 = EI.plan_install(mission, TPL, overwrite=True)
        act3 = {c["rel"]: c["action"] for c in p3["copy"]}
        check(act3.get(first) == "overwrite", f"勾选覆盖 → overwrite ({act3.get(first)})")
        shutil.copy2(TPL / first, dest)
        p4 = EI.plan_install(mission, TPL)
        act4 = {c["rel"]: c["action"] for c in p4["copy"]}
        check(act4.get(first) == "skip_same", f"同名同内容 → skip_same ({act4.get(first)})")

        # CE 块已存在 → 不重复写
        ce = (mission / "cfgeconomycore.xml").read_bytes()
        txt, enc = ce_doc.decode_bytes(ce)
        doc = ce_doc.CeDoc(txt)
        doc.add_block("expansion_ce")
        for nm, kd in [("expansion_types.xml", "types"),
                       ("expansion_spawnabletypes.xml", "spawnabletypes"),
                       ("expansion_events.xml", "events")]:
            doc.add_file("expansion_ce", nm, kd)
        (mission / "cfgeconomycore.xml").write_bytes(doc.render().encode(enc))
        p5 = EI.plan_install(mission, TPL)
        check(p5["ce"]["exists"] and not p5["ce"]["will_add"], "已有 expansion_ce 登记 → 不再重复写")

        # 地图目录不存在
        p6 = EI.plan_install(Path(t) / "nope", TPL)
        check(not p6["ok"] and p6["errors"], "地图目录不存在 → plan 报错")
        p7 = EI.plan_install(mission, None)
        check(not p7["ok"], "未选模板 → plan 报错")


def test_install_uninstall():
    if not HAS_TPL:
        return
    with tempfile.TemporaryDirectory(prefix="dzc_exp_inst_") as t:
        mission = Path(t) / "dayzOffline.chernarusplus"
        make_mission(mission)
        ce_orig = (mission / "cfgeconomycore.xml").read_bytes()
        ev_orig = (mission / "cfgeventspawns.xml").read_bytes()

        res = EI.install(mission, TPL, map_name="chernarus")
        check(res.ok and res.manifest is not None, "install 成功并返回清单")
        info = EI.inspect_template(TPL)
        for rel in [*info.expansion_files, *info.ce_files]:
            if not (mission / rel).is_file():
                check(False, f"缺少已安装文件 {rel}")
                break
        else:
            check(True, "expansion/ 14 + expansion_ce/ 3 全部复制到位")

        ce_bytes = (mission / "cfgeconomycore.xml").read_bytes()
        check(ce_bytes.startswith(b"\xef\xbb\xbf") and b"\r\n" in ce_bytes,
              "cfgeconomycore.xml 保留 BOM 与 CRLF")
        ce_text, _enc = ce_doc.decode_bytes(ce_bytes)
        doc = ce_doc.CeDoc(ce_text)
        blk = doc.block("expansion_ce")
        check(blk is not None and [(f.name, f.type) for f in blk.files] == [
            ("expansion_types.xml", "types"),
            ("expansion_spawnabletypes.xml", "spawnabletypes"),
            ("expansion_events.xml", "events"),
        ], "CE 写入 <ce folder=\"expansion_ce\"> 3 条登记")
        check(doc.block("MOD_types") is not None and "x.xml" in ce_text,
              "原 MOD_types 登记与其它内容原样保留")

        ev_text = (mission / "cfgeventspawns.xml").read_text(encoding="utf-8")
        ev_names = [n for n, _b in EI._events_from_text(ev_text)]
        check(len(ev_names) == 11 and "VehicleUAZ" in ev_names and "VehicleVodnik" in ev_names,
              f"坐标事件 11 个（原 VehicleUAZ + 新增 10）({len(ev_names)})")
        check(ev_text.count('<event name="VehicleUAZ">') == 1, "同名 VehicleUAZ 未重复追加")
        check(ev_text.rstrip().endswith("</eventposdef>"), "</eventposdef> 保持闭合在末尾")
        check("\t<event name=\"VehicleVodnik\">" in ev_text, "追加事件块缩进规范（一层 tab）")

        mpath = mission / EI.MANIFEST_NAME
        man = json.loads(mpath.read_text(encoding="utf-8"))
        check(len(man["files"]) == 17 and man["ce"]["added"] is True
              and len(man["events"]["added"]) == 10
              and man["events"]["skipped"] == ["VehicleUAZ"],
              "安装清单 _exp_install.json 记录完整")
        st = EI.read_status(mission)
        check(st.installed and st.n_files == 17 and st.ce_registered and st.n_events == 10,
              f"read_status 反映安装状态 ({EI.describe_status(st)})")
        check("已安装" in EI.describe_status(st) and "文件 17 个" in EI.describe_status(st),
              "describe_status 显示已安装与文件数")

        res2 = EI.install(mission, TPL)
        check(not res2.ok and "已经安装过" in res2.report, "已有安装记录 → 拒绝重复安装")

        # ---- 保护：expansion_ce 不被 CE 整理 / 扫描 / 一键清除碰 ----
        check(ce_doc.is_vanilla_ce_folder("expansion_ce"), "is_vanilla_ce_folder(expansion_ce) = True")
        check("expansion_ce" in ce_ops.PROTECTED_DIRS, "ce_ops.PROTECTED_DIRS 含 expansion_ce")
        check("expansion_ce" not in doc.removable_folders(), "removable_folders 不含 expansion_ce")
        check("expansion_ce" not in ce_doc.ce_candidate_folders(mission, doc),
              "ce_candidate_folders 不含 expansion_ce")
        clear_items = ce_doc.plan_clear(mission, doc)
        check(not any(i.folder == "expansion_ce" for i in clear_items),
              "plan_clear 不含 expansion_ce 文件")
        org_items = ce_doc.plan_organize(mission, doc)
        check(not any(getattr(i, "folder", "") == "expansion_ce"
                      or "expansion_ce" in str(getattr(i, "src", "")) for i in org_items),
              "plan_organize 不含 expansion_ce 文件")
        scan_items = ce_doc.scan_ce(mission, doc)
        check(not any("expansion_ce" in str(getattr(i, "folder", "")) for i in scan_items),
              "scan_ce 不含 expansion_ce 文件")
        tracked = snapshots.iter_mission_files(mission)
        check("expansion_ce/expansion_types.xml" in tracked and "_exp_install.json" in tracked,
              "存档点纳入 expansion_ce 与 _exp_install.json")

        # ---- 卸载：全部还原 ----
        res = EI.uninstall(mission)
        check(res.ok, "uninstall 成功")
        check(not (mission / "expansion_ce").exists(), "卸载后 expansion_ce 目录已删除")
        check(not (mission / "expansion").exists(), "卸载后新建的 expansion 目录已删除")
        check(not (mission / EI.MANIFEST_NAME).exists(), "卸载后安装清单已删除")
        check(not (mission / EI.BACKUP_DIR).exists(), "卸载后空备份目录已删除")
        check((mission / "cfgeconomycore.xml").read_bytes() == ce_orig,
              "卸载后 cfgeconomycore.xml 逐字节还原（含 BOM/CRLF）")
        check((mission / "cfgeventspawns.xml").read_bytes() == ev_orig,
              "卸载后 cfgeventspawns.xml 逐字节还原")
        st = EI.read_status(mission)
        check(not st.installed and not st.ce_registered and EI.describe_status(st) == "未安装",
              "卸载后状态回到未安装")
        res3 = EI.uninstall(mission)
        check(not res3.ok and "没有找到安装记录" in res3.report, "无安装记录时卸载报错")


def test_overwrite_and_restore():
    if not HAS_TPL:
        return
    with tempfile.TemporaryDirectory(prefix="dzc_exp_over_") as t:
        mission = Path(t) / "dayzOffline.chernarusplus"
        make_mission(mission)
        info = EI.inspect_template(TPL)
        rel = info.expansion_files[0]
        dest = mission / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("USER-OLD-CONTENT", encoding="utf-8")

        # 默认不覆盖：跳过，清单里不记它
        res = EI.install(mission, TPL)
        check(res.ok and dest.read_text(encoding="utf-8") == "USER-OLD-CONTENT",
              "默认不覆盖：已有同名文件保持原样")
        man = json.loads((mission / EI.MANIFEST_NAME).read_text(encoding="utf-8"))
        check(all(f["rel"] != rel for f in man["files"]), "被跳过的同名文件不写进安装清单")
        EI.uninstall(mission)
        check(dest.read_text(encoding="utf-8") == "USER-OLD-CONTENT" and dest.is_file(),
              "卸载不删原有文件（保留用户原文件）")
        # 清掉用户文件重来，测试覆盖 + 还原
        dest.unlink()
        dest.write_text("USER-OLD-CONTENT", encoding="utf-8")
        res = EI.install(mission, TPL, overwrite=True)
        check(res.ok and dest.read_bytes() == (TPL / rel).read_bytes(),
              "勾选覆盖：同名文件被模板覆盖")
        man = json.loads((mission / EI.MANIFEST_NAME).read_text(encoding="utf-8"))
        ent = next((f for f in man["files"] if f["rel"] == rel), None)
        check(ent is not None and ent["action"] == "overwritten" and ent.get("backup")
              and (mission / ent["backup"]).is_file(), "清单记录覆盖动作与原文件备份")
        res = EI.uninstall(mission)
        check(res.ok and dest.read_text(encoding="utf-8") == "USER-OLD-CONTENT",
              "卸载时从备份还原被覆盖的原文件")
        check(not (mission / EI.BACKUP_DIR).exists(), "还原后备份目录清理干净")


def test_ui():
    if not HAS_TPL:
        print("[SKIP] 模板包不存在，跳过界面断言")
        return
    tmp = Path(tempfile.mkdtemp(prefix="dzc_exp_ui_"))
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
        (data / core.SETTINGS_JSON).write_text(json.dumps({
            "server_root": str(srv), "workspace_mode": "server", "port": "2302",
        }), encoding="utf-8")

        snapshots.set_write_guard(None)
        win = window_v2.MainWindow(data)
        orig_pick = EIP.pick_dir
        orig_warn = QMessageBox.warning
        orig_info = QMessageBox.information
        orig_q = QMessageBox.question
        popups: list[str] = []
        try:
            win._select_func("map")
            pmc = win.page_mapcfg
            pmc.bind(win.ws)
            inner = pmc.inner
            lst = inner.list
            row = -1
            for i in range(lst.count()):
                d = lst.item(i).data(Qt.ItemDataRole.UserRole) or {}
                if d.get("kind") == "feature" and d.get("name") == "EXP 安装":
                    row = i
                    break
            check(row >= 0, "地图配置功能列表含「EXP 安装」")
            lst.setCurrentRow(row)
            page = inner.exp_install_page
            check(inner.is_exp_install_item(), "选中「EXP 安装」后 is_exp_install_item() = True")
            check(inner.stack.currentWidget() is page, "工作区切到 ExpInstallPage")
            check(inner.btn_save.isHidden() and inner.modes.isHidden()
                  and inner.ce_toolbar.isHidden() and inner.search_bar.isHidden(),
                  "EXP 安装页隐藏模式栏 / 保存按钮 / 经济核心工具行 / 搜索栏")
            check(page.tabs.buttons[0].text() == "EXP CE"
                  and page.tabs.buttons[1].text() == "地图配置文件夹"
                  and page.tabs.buttons[2].text() == "经济核心文件"
                  and page.tabs.buttons[3].text() == "事件关联",
                  "四个选项卡：EXP CE / 地图配置文件夹 / 经济核心文件 / 事件关联")
            check(page.lbl_state.text() == "未安装", f"初始状态未安装 ({page.lbl_state.text()})")
            check(page.btn_pick.isEnabled() and not page.btn_uninstall.isEnabled(),
                  "未安装：选择按钮可用、删除按钮置灰")

            # 点「选择 EXP 当前地图配置文件…」→ 选 Chernarus 模板 → 自动安装
            EIP.pick_dir = lambda *a, **k: str(TPL)
            QMessageBox.warning = staticmethod(lambda *a, **k: (popups.append(str(a[1])), 0)[1])
            QMessageBox.information = staticmethod(lambda *a, **k: (popups.append(str(a[1])), 0)[1])
            page._pick_and_install()
            check(not popups, f"安装成功无弹窗 ({popups})")
            st = EI.read_status(mission)
            check(st.installed and st.n_files == 17, f"界面安装后记录已安装 ({EI.describe_status(st)})")
            check("已安装" in page.lbl_state.text(), f"状态行显示已安装 ({page.lbl_state.text()})")
            check(not page.btn_pick.isEnabled() and page.btn_pick.text() == EIP.INSTALLED_TEXT,
                  "安装后选择按钮置灰并显示「已安装 EXP 地图文件」")
            check(page.btn_uninstall.isEnabled(), "安装后删除按钮可用")
            check("安装完成" in page.report.toPlainText(), "报告区显示安装完成报告")
            check((mission / "expansion_ce" / "expansion_types.xml").is_file()
                  and (mission / "expansion" / "traders").is_dir()
                  and EI.MANIFEST_NAME in [p.name for p in mission.iterdir()],
                  "磁盘：expansion_ce / expansion 已复制，安装清单已写")
            check(win.settings.get("exp_template_dir", "") == str(TPL),
                  "记住上次模板目录 exp_template_dir")

            # 选项卡 1：EXP CE
            check(page.tabs.current_index() == 0, "安装完成后停在「EXP CE」选项卡")
            ce_items = [page.list_ce.item(i).text() for i in range(page.list_ce.count())]
            check(any("expansion_types.xml" in t and "已登记（types）" in t for t in ce_items)
                  and any("expansion_events.xml" in t and "已登记（events）" in t for t in ce_items),
                  f"EXP CE 选项卡列出 3 个 CE 文件及登记类型 ({ce_items})")
            check("文件 3 个" in page.lbl_ce.text() and "CE 登记 3 条" in page.lbl_ce.text(),
                  f"EXP CE 表头含文件数/登记数 ({page.lbl_ce.text()[:80]})")

            # 选项卡 2：地图配置文件夹（含运行生成的文件）
            page.tabs.set_current(1)
            check(page.stack.currentIndex() == 1, "切到「地图配置文件夹」选项卡")
            map_items = [page.list_map.item(i).text() for i in range(page.list_map.count())]
            check(any("expansion/traders" in t and "安装" in t for t in map_items),
                  f"地图配置文件夹列出 expansion/ 已安装文件 ({len(map_items)})")
            (mission / "expansion" / "runtime_generated.json").write_text("{}", encoding="utf-8")
            page.refresh()
            map_items = [page.list_map.item(i).text() for i in range(page.list_map.count())]
            check(any("runtime_generated.json" in t and "运行生成" in t for t in map_items),
                  "运行后生成的文件在「地图配置文件夹」里显示为 运行生成")
            check("运行生成/原有 1" in page.lbl_mapdir.text() or "运行生成/原有 2" in page.lbl_mapdir.text()
                  or "运行生成/原有" in page.lbl_mapdir.text(),
                  f"地图配置文件夹表头统计运行生成 ({page.lbl_mapdir.text()[:90]})")

            # 选项卡 3：经济核心文件
            page.tabs.set_current(2)
            check(page.stack.currentIndex() == 2, "切到「经济核心文件」选项卡")
            core_txt = page.txt_core.toPlainText()
            check('<ce folder="expansion_ce">' in core_txt
                  and 'name="expansion_types.xml" type="types"' in core_txt
                  and "MOD_types" not in core_txt,
                  "经济核心文件选项卡显示 EXP 的 <ce folder=\"expansion_ce\"> 引入块")
            check("已写入" in page.lbl_core.text() and "3 条登记" in page.lbl_core.text(),
                  f"经济核心表头显示已写入 ({page.lbl_core.text()[:90]})")

            # 选项卡 4：事件关联
            page.tabs.set_current(3)
            check(page.stack.currentIndex() == 3, "切到「事件关联」选项卡")
            ev_txt = page.txt_events.toPlainText()
            check('<event name="VehicleVodnik">' in ev_txt and '<event name="VehicleUAZ">' not in ev_txt,
                  "事件关联选项卡显示安装追加的 EXP 坐标事件")
            check("追加 10 个" in page.lbl_events.text() and "跳过 1 个" in page.lbl_events.text(),
                  f"事件关联表头显示追加/跳过数 ({page.lbl_events.text()[-60:]})")

            # 已安装时再点选择按钮 → 提示先删除
            page._pick_and_install()
            check(any("已安装过" in p for p in popups), "已安装后再点选择按钮 → 提示先删除")

            # 删除已安装内容
            QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
            page._uninstall_clicked()
            check("卸载完成" in page.report.toPlainText(), "报告区显示卸载完成报告")
            st = EI.read_status(mission)
            check(not st.installed and not (mission / "expansion_ce").exists()
                  and not (mission / EI.MANIFEST_NAME).exists()
                  and (mission / "expansion" / "runtime_generated.json").is_file()
                  and not any((mission / "expansion").rglob("*.map")),
                  "界面删除后：安装文件 / CE 目录 / 清单清理，运行生成的文件保留")
            check(page.lbl_state.text() == "未安装" and page.btn_pick.isEnabled()
                  and not page.btn_uninstall.isEnabled(),
                  "界面删除后状态回到未安装、按钮恢复")
            check("尚未安装" in page.txt_events.toPlainText() or "尚未安装" in page.txt_core.toPlainText(),
                  "删除后选项卡回到未安装提示")
        finally:
            EIP.pick_dir = orig_pick
            QMessageBox.warning = orig_warn
            QMessageBox.information = orig_info
            QMessageBox.question = orig_q
            snapshots.set_write_guard(None)
            try:
                win.close()
            except Exception:
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] ui: EXP 安装页 / 四个选项卡 / 安装与删除")


if __name__ == "__main__":
    test_template()
    test_plan()
    test_install_uninstall()
    test_overwrite_and_restore()
    test_ui()
    if FAILS:
        print(f"结果：{len(FAILS)} 项未通过")
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("结果：全部通过")
