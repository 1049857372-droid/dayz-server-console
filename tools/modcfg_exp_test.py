"""模组配置（EXP 商店）+ 商店检测修复 自测（不碰真实配置，全部在临时副本上写）。"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SRC_PROFILES = Path("E:/games/DAYZ1.30/DayZServer/A_Profiles")
SRC_MISSION = Path("E:/games/DAYZ1.30/DayZServer/mpmissions/dayzOffline.chernarusplus")
SRC_CFG = Path("E:/games/DAYZ1.30/DayZServer/serverDZ.cfg")
SRC_EXP = SRC_PROFILES / "ExpansionMod"

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QCursor, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QDialog, QDoubleSpinBox, QHeaderView, QLabel, QLineEdit,
    QPlainTextEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from app import ai_panels, core, exp_ai, exp_cfg, exp_fix, exp_world  # noqa: E402
from app.exp_fix_dialog import ExpFixDialog  # noqa: E402
from app.exp_action_pages import ExpFixPage  # noqa: E402
from app.mod_cfg_page import ModCfgPage, TypesImportDialog  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  ({detail})" if detail else ""))


def main() -> int:
    print("== 1) exp_world 真实数据关系（只读） ==")
    w = exp_world.load_world(SRC_PROFILES, SRC_MISSION)
    check("traders=17", len(w.traders) == 17, str(len(w.traders)))
    base_market_n = len(w.markets)
    check(f"markets={base_market_n}（与源目录同步，>=171）", base_market_n >= 171, str(len(w.markets)))
    check("map_files=4", len(w.map_files) == 4, str(len(w.map_files)))
    check("points=31", len(w.points) == 31, str(len(w.points)))
    check("zones=4", len(w.zones) == 4, str(len(w.zones)))
    food_m = w.traders_of_market("Food_Drink")
    check("Food_Drink 挂 Trader_Food", "Trader_Food" in food_m, str(food_m))
    check("Aircraft 未挂载", w.traders_of_market("Aircraft") == [], str(w.traders_of_market("Aircraft")))
    tpts = w.points_of_trader("Trader_Food")
    check("Trader_Food 4 个坐标点", len(tpts) == 4, str(len(tpts)))
    zc: dict[str, int] = {}
    for p in tpts:
        z = w.zone_of_point(p)
        if z:
            zc[z[0].stem] = zc.get(z[0].stem, 0) + 1
    check("Trader_Food 坐标分布 2 个安全区（各 2 点）", len(zc) == 2 and zc.get("GreenMountain") == 2 and zc.get("Krasnostav") == 2, str(zc))
    missing_keys = sorted({p.trader_key for p in w.points} - set(w.traders))
    check("所有 .map 点位商人配置都能匹配到 Traders", not missing_keys, str(missing_keys))
    check("错目录不兜底（不读旧硬编码路径）", exp_world.profile_exp_dir("Z:/no_such_prof") == Path("Z:/no_such_prof/ExpansionMod"))
    check("检测引擎为内置实现（无外部 exe 依赖）",
          hasattr(exp_fix, "run_check") and not hasattr(exp_fix, "TOOL_NAME")
          and not hasattr(exp_fix, "find_tool") and not hasattr(exp_fix, "run_tool"))
    names = exp_cfg.parse_types_names(
        '<types><!-- <type name="Commented"/> -->'
        '<type name="AK101" lifetime="7200"/><type name="Bandage">x</type><type name="AK101"/>'
    )
    check("types 类名解析（去重/忽略注释）", names == ["AK101", "Bandage"], str(names))

    print("== 2) 临时副本：.map / traderzones 写回 + 检测修复 + 页面 ==")
    fx = ROOT / "_fixture_exp"
    if fx.exists():
        shutil.rmtree(fx)
    fx.mkdir(parents=True)
    exp_copy = fx / "A_Profiles" / "ExpansionMod"
    shutil.copytree(SRC_EXP, exp_copy)
    mission_dir = fx / "mpmissions" / "dayzOffline.chernarusplus"
    shutil.copytree(SRC_MISSION, mission_dir)
    cfg = fx / "serverDZ.cfg"
    shutil.copy2(SRC_CFG, cfg)

    # 2.1 .map 写回：只改一行，其余逐字节保留
    map_file = mission_dir / "expansion" / "traders" / "GreenMountain_Traders.map"
    before_lines = map_file.read_text(encoding="utf-8-sig").splitlines()
    exp_dir = mission_dir / "expansion"
    pts, _files, _errs = exp_world.read_map_points(exp_dir)
    p0 = next(p for p in pts if p.path == map_file)
    written, backups = exp_world.save_map_updates([(p0, {"x": p0.x + 10.0})])
    after_lines = map_file.read_text(encoding="utf-8-sig").splitlines()
    changed = [i for i, (a, b) in enumerate(zip(before_lines, after_lines)) if a != b]
    check(".map 写回只改 1 行", changed == [p0.line_index] and len(before_lines) == len(after_lines), str(changed))
    check(".map 写前有 .bak", backups and backups[0].is_file(), str(backups))
    check(".map 未改行逐字节相同",
          all(before_lines[i] == after_lines[i] for i in range(len(before_lines)) if i != p0.line_index))
    pts2, _f, _e = exp_world.read_map_points(exp_dir)
    p0b = next(p for p in pts2 if p.path == map_file and p.line_index == p0.line_index)
    check(".map 新 X 生效", abs(p0b.x - (p0.x + 10.0)) < 1e-6, f"{p0b.x}")
    check(".map 其他分量不变", p0b.y == p0.y and p0b.z == p0.z and p0b.yaw == p0.yaw)

    # 2.2 zone 写回
    zones, _zerr = exp_world.load_safe_zones(exp_dir)
    gz = next(z for z in zones if z.stem == "GreenMountain")
    gz.doc.data["Radius"] = 450.0
    bk = exp_world.save_safe_zone(gz)
    z2 = {z.stem: z for z in exp_world.load_safe_zones(exp_dir)[0]}["GreenMountain"]
    check("zone 写回 Radius=450", z2.radius == 450.0, str(z2.radius))
    check("zone 有 .bak", bk is not None and bk.is_file(), str(bk))
    gtxt = gz.path.read_text(encoding="utf-8-sig")
    check("zone 保留 4 空格缩进", '\n    "m_Version"' in gtxt and '"Stock"' in gtxt)

    # 2.2b 清空安全区库存：Stock -> {}，其余字段/排版不变；zip 快照备份，最多保留 2 份
    zones_dir = mission_dir / "expansion" / "traderzones"
    before_zones = {p.name: json.loads(p.read_text(encoding="utf-8-sig"))
                    for p in sorted(zones_dir.glob("*.json"))}
    before_stock_total = sum(len(d.get("Stock") or {}) for d in before_zones.values())
    before_baks = {p.name for p in zones_dir.glob("*.bak*")}
    cbdir = fx / "clear_backups"
    c1 = exp_world.clear_zone_stock(mission_dir / "expansion", stamp="20261219_180500",
                                    backup_dir=cbdir, keep_backups=2)
    check("清空安全区库存覆盖 4 个文件/0 错误",
          len(c1.cleared) == 4 and not c1.errors and c1.total_cleared == before_stock_total
          and c1.scanned == 4,
          f"cleared={[(p.name, n) for p, n in c1.cleared]} err={c1.errors}")
    after_zones = {p.name: json.loads(p.read_text(encoding="utf-8-sig"))
                   for p in sorted(zones_dir.glob("*.json"))}
    check("清空后所有 Stock 均为空对象",
          all(d.get("Stock") == {} for d in after_zones.values()),
          str({k: len(v.get("Stock") or {}) for k, v in after_zones.items()}))
    check("清空只动 Stock（其余字段一致）",
          all({k: v for k, v in before_zones[n].items() if k != "Stock"} ==
              {k: v for k, v in after_zones[n].items() if k != "Stock"} for n in before_zones))
    zip_ok = False
    if c1.backup is not None and c1.backup.is_file() and c1.backup.suffix == ".zip":
        with zipfile.ZipFile(c1.backup) as zf:
            zip_ok = (all(json.loads(zf.read(n).decode("utf-8-sig")) == before_zones[n]
                          for n in before_zones))
    check("清空前生成 1 份 zip 快照且内容为原文件",
          zip_ok and c1.backup_files == sorted(before_zones.keys()), str(c1.backup))
    check("清空不再在 traderzones 里堆积 .bak 文件",
          {p.name for p in zones_dir.glob("*.bak*")} == before_baks)
    check("清空后仍为 4 空格 JSON 且无 ASCII 转义",
          any('"m_DisplayName": "绿山交易区"' in p.read_text(encoding="utf-8-sig") for p in zones_dir.glob("*.json")))
    c2 = exp_world.clear_zone_stock(mission_dir / "expansion", backup_dir=cbdir)
    check("库存已空时再清空不写盘/不产生新备份",
          not c2.cleared and not c2.errors and c2.backup is None and len(list(cbdir.glob("traderzones_*.zip"))) == 1,
          str(c2))
    # 备份最多保留 2 份（多次清理后仅保留最近 2 个 zip）
    for i, st in enumerate(("20261219_180502", "20261219_180503"), start=2):
        zf_path = zones_dir / "KamenkaBoats.json"
        zd = json.loads(zf_path.read_text(encoding="utf-8-sig"))
        zd["Stock"] = {"Bandage": i}
        zf_path.write_text(json.dumps(zd, ensure_ascii=False, indent=4), encoding="utf-8")
        ci = exp_world.clear_zone_stock(mission_dir / "expansion", stamp=st, backup_dir=cbdir, keep_backups=2)
        assert len(ci.cleared) == 1 and ci.total_cleared == 1
        if i == 2:
            check("第 2 次清理后正好 2 份备份", len(list(cbdir.glob("traderzones_*.zip"))) == 2,
                  str(sorted(p.name for p in cbdir.glob("traderzones_*.zip"))))
        else:
            zips = sorted(p.name for p in cbdir.glob("traderzones_*.zip"))
            check("第 3 次清理后仍只保留 2 份备份（最旧被清理）",
                  len(zips) == 2 and "traderzones_20261219_180500.zip" not in zips
                  and any(p.name == "traderzones_20261219_180500.zip" for p in ci.pruned),
                  f"{zips} pruned={[p.name for p in ci.pruned]}")

    # 2.3 内置检测 / 修复（在副本上）
    import hashlib

    def _digest(root: Path) -> dict[str, str]:
        return {x.relative_to(root).as_posix(): hashlib.md5(x.read_bytes()).hexdigest()
                for x in sorted(root.rglob("*")) if x.is_file()}

    before = _digest(exp_copy)
    r = exp_fix.run_check(exp_copy, fix=False)
    check("检测只读：发现 20 个问题", r.ok and r.issues == 20 and r.issue_files == 4,
          f"ok={r.ok} issues={r.issues} files={r.issue_files} err={r.error}")
    check("检测纯只读（不改任何文件）", _digest(exp_copy) == before)
    check("检测详情含重复商品/缺失附件/缺失分类",
          "重复商品" in r.output and "在商店里不存在" in r.output and "缺少经营分类" in r.output)
    snap = exp_fix.snapshot_exp_config(exp_copy, fx / "backups")
    check("修复前 zip 快照生成", snap is not None and snap.is_file(), str(snap))
    r2 = exp_fix.run_check(exp_copy, fix=True)
    check("一键修复成功（20/20）", r2.ok and r2.fixed == 20 and r2.fixed_total == 20,
          f"ok={r2.ok} fixed={r2.fixed}/{r2.fixed_total} err={r2.error}")
    check("修复新建 Missing_Attachments_1.json（17 个附件）",
          (exp_copy / "Market" / "Missing_Attachments_1.json").is_file()
          and len(exp_cfg.load_doc(exp_copy / "Market" / "Missing_Attachments_1.json").data["Items"]) == 17,
          str(r2.created))
    check("修复写回保留 .bak 备份", all(
        list((exp_copy / "Market").glob(n + ".bak_*")) or list((exp_copy / "Traders").glob(n + ".bak_*"))
        for n in ("MOD_CP.json", "MOD_Aircraft.json")))
    check("未被改动的 Aircraft.json 保持原样", _digest(exp_copy)["Market/Aircraft.json"] == before["Market/Aircraft.json"])
    r3 = exp_fix.run_check(exp_copy, fix=False)
    check("修复后复检 0 问题", r3.ok and r3.issues == 0, f"issues={r3.issues} err={r3.error}")
    bad = exp_fix.run_check(fx / "no_such", fix=False)
    check("目录不存在给出明确错误", (not bad.ok) and "不存在" in bad.error, bad.error)

    # 2.4 干净副本上做 UI 测试（修复后的配置）
    app = QApplication.instance() or QApplication(sys.argv)
    ws = SimpleNamespace(
        profiles_dir=fx / "A_Profiles",
        missions_dir=fx / "mpmissions",
        server_root=fx,
        cfg_path=cfg,
    )
    logs: list[tuple[str, str]] = []
    win = SimpleNamespace(
        ws=ws, settings=None, data_dir=fx / "data",
        log=lambda text, level="info": logs.append((text, level)),
    )
    page = ModCfgPage(win)
    page.bind(ws)
    check(f"UI 绑定后加载 {base_market_n + 1} 商品（修复新增 Missing_Attachments_1）",
          len(page.world.markets) == base_market_n + 1, str(len(page.world.markets)))
    check(f"UI 中栏列表={base_market_n + 1}", page.list_w.count() == base_market_n + 1, str(page.list_w.count()))
    check("UI 默认选中商品并显示编辑页", page.stack.currentIndex() == 1 and page.doc is not None)
    page._jump_to("market", "Food_Drink")
    check("UI 商品链含挂载商人跳转", 'href="trader:' in page.lbl_chain.text(),
          re.sub(r"<[^>]+>", "", page.lbl_chain.text())[:120])
    page._jump_to("market", sorted(page.world.markets, key=str.lower)[0])
    func_rows = [(page.func_list.item(i).data(Qt.ItemDataRole.UserRole), page.func_list.item(i).text())
                 for i in range(page.func_list.count())]
    check("功能栏分组：商人功能(3功能+2动作) / AI 配置(3功能)",
          func_rows == [
              (None, "商人功能"),
              ("market", "商品配置"), ("trader", "商人配置"), ("coord", "商人坐标"),
              ("action:fix", "商店检测"), ("action:clearzone", "清空库存"),
              (None, "AI 配置"),
              ("loadout", "装备配置"), ("drop", "掉落配置"), ("aisettings", "AI 数值"),
          ], str(func_rows))
    check("动作项均为四字且从顶栏移入功能列表（顶栏仅路径+重新加载）",
          not hasattr(page, "btn_fix_tool") and not hasattr(page, "btn_clear_zone")
          and page.btn_refresh_top.isVisibleTo(page) and func_rows[4][0] == "action:fix"
          and len(func_rows[4][1]) == 4 and len(func_rows[5][1]) == 4,
          str([func_rows[4], func_rows[5]]))
    coord_row = next(i for i in range(page.func_list.count())
                     if page.func_list.item(i).data(Qt.ItemDataRole.UserRole) == "coord")
    check("功能项悬停提示含坐标 31 个", "31 个坐标" in page.func_list.item(coord_row).toolTip(),
          page.func_list.item(coord_row).toolTip())
    check("商品列表只显示文件名（不重复显示名）", page.list_w.item(0).text().splitlines()[0] ==
          sorted(page.world.markets, key=str.lower)[0], page.list_w.item(0).text().replace("\n", " | "))
    check("商品链路只到商人（无安全区文案/链接）",
          "安全区" not in page.lbl_chain.text() and 'href="zone:' not in page.lbl_chain.text())
    check("保存按钮与标题同一行", page.btn_save.parent() is page.lbl_status.parent())
    check("商品表「类名」列自适应填满宽度（右侧无空白）",
          page.mk_table.horizontalHeader().sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
          and page.mk_table.horizontalHeader().sectionResizeMode(1) == QHeaderView.ResizeMode.Fixed)
    check("工具条已移除「编辑」按钮（改双击行编辑）",
          not hasattr(page, "btn_mk_edit") and
          page.mk_table.itemDoubleClicked is not None)
    # 动作项不再点一下直接执行/弹窗，而是切到工作区独立日志页
    cur_kind_before = page.kind
    cur_sel_before = page.sel_key
    cz_item = next(page.func_list.item(i) for i in range(page.func_list.count())
                   if page.func_list.item(i).text() == "清空库存")
    kp = zones_dir / "KamenkaBoats.json"
    kd_before = json.loads(kp.read_text(encoding="utf-8-sig"))
    page._on_func_item_clicked(cz_item)
    check("点击「清空库存」进入工作区日志页（不自动执行、不弹窗）",
          page.action == "clearzone" and page.stack.currentIndex() == 8
          and page.lbl_title.text() == "清空库存"
          and page.panel_list.isHidden() and page.btn_save.isHidden()
          and page.clear_page.output.toPlainText() == ""
          and json.loads(kp.read_text(encoding="utf-8-sig")) == kd_before
          and page._func_key(page.func_list.currentRow()) == "action:clearzone"
          and page.lbl_status.text() == "○ 就绪",
          f"action={page.action} stack={page.stack.currentIndex()} row={page._func_key(page.func_list.currentRow())}")
    check("动作页有独立操作按钮（开始清理/开始扫描）",
          page.clear_page.btn_clear.text() == "开始清理"
          and page.fix_page.btn_scan.text() == "开始扫描"
          and not page.fix_page.btn_fix.isEnabled())
    # 库存为空时点击开始清理：日志记录空库存，不产生备份
    bdir_ui = fx / "data" / "exp_backups"
    zips_before_ui = list(bdir_ui.glob("traderzones_*.zip")) if bdir_ui.is_dir() else []
    page.clear_page.btn_clear.click()
    out_empty = page.clear_page.output.toPlainText()
    check("空库存点击开始清理：日志说明无需清理",
          "库存已经是空的" in out_empty and page.lbl_status.text() == "✓ 已是空库存"
          and zips_before_ui == [],
          out_empty[:120])
    # 给安全区塞回 Stock，点击开始清理：统计 + 明细 + 备份位置写入日志
    kd = json.loads(kp.read_text(encoding="utf-8-sig")); kd["Stock"] = {"Bandage": 5}
    kp.write_text(json.dumps(kd, ensure_ascii=False, indent=4), encoding="utf-8")
    logs.clear()
    page.clear_page.btn_clear.click()
    kd2 = json.loads(kp.read_text(encoding="utf-8-sig"))
    out_clear = page.clear_page.output.toPlainText().split("[清理]")[-1]
    zips_ui = list((fx / "data" / "exp_backups").glob("traderzones_*.zip"))
    check("工作区点开始清理：Stock 清空 + 日志统计/文件/备份 + 世界刷新",
          kd2.get("Stock") == {} and "KamenkaBoats.json" in out_clear
          and "共 1 条" in out_clear and "已清空 1 个安全区" in out_clear
          and "备份：" in out_clear and len(zips_ui) == 1
          and page.action == "clearzone" and page.stack.currentIndex() == 8
          and page.lbl_status.text() == "✓ 清理完成：1 条"
          and page.world.zones["KamenkaBoats"].stock_count == 0
          and any("清空安全区库存" in t for t, _lv in logs),
          f"{out_clear[:180]} zips={[p.name for p in zips_ui]}")
    # 重新清理仍保留日志历史；只保留最近 2 份备份
    for i in range(2):
        kd = json.loads(kp.read_text(encoding="utf-8-sig")); kd["Stock"] = {"Bandage": i + 2}
        kp.write_text(json.dumps(kd, ensure_ascii=False, indent=4), encoding="utf-8")
        page.clear_page.btn_clear.click()
    out_after = page.clear_page.output.toPlainText()
    check("多次清理后操作日志累积、备份文件最多 2 个且自动清理旧备份",
          out_after.count("[清理]") >= 3 and "已清理旧备份" in out_after
          and len(list((fx / "data" / "exp_backups").glob("traderzones_*.zip"))) == 2,
          f"logs={out_after.count('[清理]')} zips={len(list((fx / 'data' / 'exp_backups').glob('traderzones_*.zip')))}")
    # 点击市场功能回到详情页（动作页退出，未保存编辑不丢）
    mk_item = next(page.func_list.item(i) for i in range(page.func_list.count())
                   if page.func_list.item(i).data(Qt.ItemDataRole.UserRole) == cur_kind_before)
    page._on_func_changed(page.func_list.row(mk_item))
    check("从动作工作区点回原功能：恢复详情页与列表",
          page.action is None and page.stack.currentIndex() in (1, 2, 3, 4, 5, 6)
          and not page.panel_list.isHidden() and not page.btn_save.isHidden()
          and page.sel_key == cur_sel_before,
          f"action={page.action} stack={page.stack.currentIndex()} sel={page.sel_key}")
    # 商店检测工作区页：点进去不自动扫描，点「开始扫描」后日志列出结果
    fix_item = next(page.func_list.item(i) for i in range(page.func_list.count())
                    if page.func_list.item(i).text() == "商店检测")
    page._on_func_item_clicked(fix_item)
    check("点击「商店检测」进入工作区日志页（无弹窗、初始未扫描）",
          page.action == "fix" and page.stack.currentIndex() == 7
          and page.lbl_title.text() == "商店检测"
          and page.fix_page.output.toPlainText() == ""
          and page.panel_list.isHidden()
          and page._func_key(page.func_list.currentRow()) == "action:fix",
          f"action={page.action} stack={page.stack.currentIndex()}")
    logs.clear()
    page.fix_page.btn_scan.click()
    out_scan = page.fix_page.output.toPlainText()
    check("点开始扫描：日志显示扫描文件数/无问题 + 状态更新",
          "✓ 检查通过" in out_scan and f"扫描文件：{exp_fix.run_check(exp_copy).total_files} 个" in out_scan
          and "配置目录：" in out_scan and page.lbl_status.text() == "✓ 检查通过"
          and not page.fix_page.btn_fix.isEnabled()
          and any("EXP 商店检测" in t for t, _lv in logs),
          out_scan[:180])
    # 从检测页退出回原功能
    page._on_func_changed(page.func_list.row(mk_item))
    check("从商店检测工作区返回详情页", page.action is None and page.stack.currentIndex() in (1, 2, 3, 4, 5, 6))

    # 商店检测工作区页：发现问题 -> 点修复 -> 日志含快照/写回/复检 + 回调刷新
    fix_src = fx / "fix_ui_exp"
    shutil.copytree(SRC_EXP, fix_src)
    fpage = ExpFixPage(None, log=lambda *_a, **_k: None)
    done_calls: list[int] = []
    fpage.on_done = lambda: done_calls.append(1)
    fpage.set_target(fix_src, fx / "fix_ui_backups")
    fpage.btn_scan.click()
    out_fscan = fpage.output.toPlainText()
    check("检测工作区扫描到问题：明细 + 启用修复按钮",
          "发现 20 个问题" in out_fscan and "问题明细" in out_fscan
          and "Market/MOD_CP.json" in out_fscan and fpage.btn_fix.isEnabled()
          and fpage.status_text().startswith("⚠"),
          out_fscan[:160])
    fpage.btn_fix.click()
    out_fix = fpage.output.toPlainText()
    snaps = list((fx / "fix_ui_backups").glob("exp_config_*.zip"))
    check("检测工作区点修复：快照/修复/复检统计写入日志 + 完成后回调刷新",
          "已修复 20/20 个问题" in out_fix and "修复前快照" in out_fix
          and "修复后复检" in out_fix and "✓ 复检通过" in out_fix
          and "写回文件" in out_fix and len(snaps) == 1
          and done_calls == [1] and fpage.status_text().startswith("✓")
          and not fpage.btn_fix.isEnabled(),
          f"{out_fix[-180:]} snaps={len(snaps)} done={done_calls}")
    fpage.deleteLater()

    # 滚轮保护：只有鼠标点进数值框后滚轮才改值；只是划过（哪怕焦点残留在它上面）只滚页面
    check("已安装全局滚轮保护", getattr(app, "_wheel_guard", None) is not None)

    def _wheel_to(w, dy=-120):  # noqa: ANN001, ANN202
        gp = w.mapToGlobal(QPoint(5, 5))
        ev = QWheelEvent(QPointF(5, 5), QPointF(gp), QPoint(0, 0), QPoint(0, dy),
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(w, ev)

    def _press(w):  # noqa: ANN001, ANN202
        gp = w.mapToGlobal(QPoint(5, 5))
        QCursor.setPos(gp)
        QApplication.sendEvent(w, QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(gp),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        QApplication.sendEvent(w, QMouseEvent(
            QEvent.Type.MouseButtonRelease, QPointF(5, 5), QPointF(gp),
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        # 离线平台不会因合成点击自动激活窗口，补上真实点击会带来的聚焦
        w.setFocus()

    hw = QWidget(); hw.resize(360, 200); hw.move(0, 0)
    hl = QVBoxLayout(hw)
    hscroll = QScrollArea(); hscroll.setWidgetResizable(True)
    hinner = QWidget(); hv = QVBoxLayout(hinner)
    hspin = QSpinBox(); hspin.setRange(0, 100); hspin.setValue(10); hv.addWidget(hspin)
    for _i in range(40):
        hv.addWidget(QLabel(f"row {_i}"))
    hscroll.setWidget(hinner); hl.addWidget(hscroll)
    hw.show(); app.processEvents()
    hbar = hscroll.verticalScrollBar()
    hspin.clearFocus(); app.processEvents()
    QCursor.setPos(700, 500)
    wv_old = hspin.value()
    hbar.setValue(0)
    _wheel_to(hspin); app.processEvents()
    check("未选中时滚轮不改数值、只滚动页面", hspin.value() == wv_old and hbar.value() > 0,
          f"v={hspin.value()} sb={hbar.value()}")
    # 焦点残留在数值框上（Tab / 程序自动焦点，非鼠标点入）：滚轮仍只滚页面，不改值
    hw.activateWindow(); hspin.setFocus(); app.processEvents()
    sb_res = hbar.value()
    _wheel_to(hspin); app.processEvents()
    check("焦点残留但非点击进入：滚轮不改数值、继续滚动页面",
          hspin.hasFocus() and hspin.value() == wv_old and hbar.value() > sb_res,
          f"focus={hspin.hasFocus()} v={hspin.value()} sb={hbar.value()} before={sb_res}")
    # 鼠标点进数值框后：滚轮才改值，页面不跟着滚
    hbar.setValue(60); app.processEvents()
    _press(hspin.lineEdit()); app.processEvents()
    sb_before = hbar.value()
    _wheel_to(hspin); app.processEvents()
    check("点击选中后滚轮才改数值（页面不跟着滚）",
          hspin.value() == wv_old - 1 and hbar.value() == sb_before,
          f"v={hspin.value()} sb={hbar.value()} before={sb_before} focused={hspin.hasFocus()}")
    # 鼠标移出（焦点还在）：再划过不再改值，只滚页面
    QCursor.setPos(700, 500)
    QApplication.sendEvent(hspin.lineEdit(), QEvent(QEvent.Type.Leave)); app.processEvents()
    sb_before = hbar.value()
    _wheel_to(hspin); app.processEvents()
    check("移出后焦点残留不再改数值、只滚动页面",
          hspin.value() == wv_old - 1 and hbar.value() > sb_before,
          f"v={hspin.value()} sb={hbar.value()} before={sb_before}")
    # 重新点进数值框 → 改值；再点别的控件（空白）→ 滚轮不改值
    _press(hspin.lineEdit()); app.processEvents()
    _wheel_to(hspin); app.processEvents()
    changed = hspin.value()
    check("重新点进可继续滚轮改值", changed == wv_old - 2, f"v={changed}")
    QCursor.setPos(hscroll.viewport().mapToGlobal(QPoint(5, hscroll.viewport().height() - 5)))
    QApplication.sendEvent(hscroll.viewport(), QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(5, 5),
        QPointF(QCursor.pos()), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier)); app.processEvents()
    sb_before = hbar.value()
    _wheel_to(hspin); app.processEvents()
    check("点击别处解除后滚轮不改数值、只滚动页面",
          hspin.value() == changed and hbar.value() > sb_before,
          f"v={hspin.value()} sb={hbar.value()} before={sb_before}")
    # 点进后再失焦（程序/Tab 移走焦点）→ 滚轮不改值
    _press(hspin.lineEdit()); app.processEvents()
    hspin.clearFocus(); app.processEvents()
    sb_before = hbar.value()
    _wheel_to(hspin); app.processEvents()
    check("失焦后滚轮不改数值", hspin.value() == changed and hbar.value() > sb_before,
          f"v={hspin.value()} sb={hbar.value()}")
    hw.close(); hw.deleteLater()

    # 滚轮落在 spinbox 内部编辑框（真实鼠标命中 QLineEdit）也同样受保护
    hd = QWidget(); hd.resize(360, 200); hd.move(0, 0)
    dl = QVBoxLayout(hd)
    dscroll = QScrollArea(); dscroll.setWidgetResizable(True)
    dinner = QWidget(); dv = QVBoxLayout(dinner)
    dspin = QDoubleSpinBox(); dspin.setRange(0, 1.0); dspin.setDecimals(2); dspin.setSingleStep(0.05)
    dspin.setValue(0.50); dv.addWidget(dspin)
    for _i in range(40):
        dv.addWidget(QLabel(f"row {_i}"))
    dscroll.setWidget(dinner); dl.addWidget(dscroll)
    hd.show(); app.processEvents()
    ded = dspin.findChild(QLineEdit)
    dbar = dscroll.verticalScrollBar()
    dspin.clearFocus(); app.processEvents()
    QCursor.setPos(700, 500)
    dbar.setValue(0)
    _wheel_to(ded); app.processEvents()
    check("滚轮落在数值框内部编辑框且未选中：不改值、滚动页面",
          ded is not None and dspin.value() == 0.50 and dbar.value() > 0,
          f"v={dspin.value()} sb={dbar.value()}")
    dbar.setValue(0); app.processEvents()
    _press(ded); app.processEvents()
    _wheel_to(dspin); app.processEvents()
    check("点击选中后滚轮正常改值（内部编辑框不拦截已点入的数值框）",
          dspin.value() == 0.45 and dbar.value() == 0,
          f"v={dspin.value()} sb={dbar.value()}")
    hd.close(); hd.deleteLater()
    QCursor.setPos(700, 500)

    # 商品 → 商人 链路跳转
    page._jump_to("trader", "Trader_Food")
    check("跳转 Trader_Food", page.kind == "trader" and page.sel_key == "Trader_Food" and page.stack.currentIndex() == 2,
          f"{page.kind}/{page.sel_key}/{page.stack.currentIndex()}")
    chain = page.lbl_chain.text()
    cplain = re.sub(r"<[^>]+>", "", chain)
    check("商人链=经营分类 + 坐标安全区位置（无编号/无安全区入口）",
          "经营分类（4）" in cplain and "坐标（4）" in cplain
          and "绿山交易区" in cplain and "克拉斯诺斯塔夫交易区" in cplain
          and 'href="coord:' in chain and 'href="zone:' not in chain,
          cplain[:240])
    tf_cats = len(page.world.traders["Trader_Food"].categories)
    check("商人列表行=文件名 + 分类/坐标数", page.list_w.currentItem().text() == f"Trader_Food\n{tf_cats} 分类 · 4 坐标",
          page.list_w.currentItem().text().replace("\n", " | "))
    check("商人标题只显示文件名", page.lbl_title.text() == "Trader_Food", page.lbl_title.text())

    # 商人 → 坐标 链路跳转并改坐标保存
    tpts = page.world.points_of_trader("Trader_Food")
    ck = tpts[0].key
    page._jump_to("coord", ck)
    check("跳转坐标点", page.kind == "coord" and page.point is not None and page.stack.currentIndex() == 3,
          f"{page.kind}/{page.sel_key}")
    old_x = page.point.x
    page.co_spins["x"].setValue(old_x + 20.0)
    check("改坐标后进入未保存状态", page._is_dirty() and page.btn_save.isEnabled())
    ok_save = page._save()
    check("坐标保存成功", ok_save and not page._is_dirty() and abs(page.point.x - (old_x + 20.0)) < 1e-6,
          f"saved={ok_save} x={page.point.x if page.point else None}")
    check("坐标保存刷新 .map 副本", ".bak_" in " ".join(f.name for f in map_file.parent.glob("GreenMountain_Traders.map.bak_*")))

    # 坐标列表：按 .map 文件分组（组 = 文件 + 商人数量，子项 = 商人位置）
    page._jump_to("coord", ck)
    check("坐标链只指向所属商人", 'href="trader:' in page.lbl_chain.text()
          and 'href="zone:' not in page.lbl_chain.text(), re.sub(r"<[^>]+>", "", page.lbl_chain.text()))
    tree = page.coord_tree

    def _lines(item):  # noqa: ANN001, ANN202
        return (item.text(0) or "").splitlines()

    heads = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    head_names = [_lines(h)[0] for h in heads]
    check("坐标按 .map 文件分 4 组（显示文件名）",
          head_names == ["BoatsFishingSvetloyarsk.map", "BoatsKamenka_Traders.map",
                         "GreenMountain_Traders.map", "KrasnostavAirstrip_Traders.map"], str(head_names))
    counts = {_lines(h)[0]: h.childCount() for h in heads}
    check("各组商人数量（2/1/12/16，共 31）",
          counts == {"BoatsFishingSvetloyarsk.map": 2, "BoatsKamenka_Traders.map": 1,
                     "GreenMountain_Traders.map": 12, "KrasnostavAirstrip_Traders.map": 16}
          and sum(counts.values()) == 31, str(counts))
    check("组标题含安全区名与商人数量",
          _lines(heads[2])[1] == "绿山交易区 · 12 个商人", str(_lines(heads[2])))
    check("组头不可选中（只展开/折叠）", not (heads[0].flags() & Qt.ItemFlag.ItemIsSelectable))
    check("跳转后选中对应子项且展开所在组",
          tree.currentItem() is not None and tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == ck
          and tree.currentItem().parent() is heads[2] and heads[2].isExpanded(),
          str(tree.currentItem().data(0, Qt.ItemDataRole.UserRole) if tree.currentItem() else None))
    kids0 = [_lines(heads[2].child(j))[0] for j in range(heads[2].childCount())]
    check("绿山组下列出该文件的商人", "MOD_Weapon" in kids0 and "Trader_Food" in kids0, str(kids0[:5]))
    page._jump_to("zone", "GreenMountain")
    check("安全区入口已移除（跳转被忽略）", page.kind == "coord" and page.sel_key == ck,
          f"{page.kind}/{page.sel_key}")

    # 穿着服装字段：对象类名下面，长条一格；保存只改该行（点号自动归一为英文逗号）
    check("坐标页有穿着服装输入框", hasattr(page, "co_clothes") and page.co_clothes.text() == "")
    before_clothes = map_file.read_text(encoding="utf-8-sig").splitlines()
    page.co_clothes.setText("BallisticHelmet_Black.GorkaEJacket_Flat")
    check("改穿着服装进入未保存", page._is_dirty() and page._coord_changes().get("clothes")
          == "BallisticHelmet_Black,GorkaEJacket_Flat", str(page._coord_changes()))
    check("穿着服装保存成功", page._save() and not page._is_dirty())
    after_clothes = map_file.read_text(encoding="utf-8-sig").splitlines()
    p_line = page.point.line_index
    changed_lines = [i for i, (a, b) in enumerate(zip(before_clothes, after_clothes)) if a != b]
    check("穿着服装写回仅改该行且格式为英文逗号", changed_lines == [p_line]
          and after_clothes[p_line].endswith("|BallisticHelmet_Black,GorkaEJacket_Flat"),
          after_clothes[p_line][-80:])
    pts_cl = exp_world.read_map_points(exp_dir)[0]
    pb = next(p for p in pts_cl if p.key == ck)
    check("重新读取服装字段生效", pb.clothes == "BallisticHelmet_Black,GorkaEJacket_Flat", pb.clothes)

    # 商品字段修改保存
    page._jump_to("market", "Food_Drink")
    check("跳转 Food_Drink", page.kind == "market" and page.sel_key == "Food_Drink" and page.stack.currentIndex() == 1)
    page.mk_name.setText(page.mk_name.text() + "·测")
    check("改商品名后未保存", page._is_dirty())
    check("商品保存成功", page._save() and not page._is_dirty())
    reloaded = exp_cfg.load_doc(page.doc.path, exp_cfg.MARKET)
    check("商品名已落盘", reloaded.data.get("DisplayName", "").endswith("·测"), reloaded.data.get("DisplayName", ""))

    # 商店检测弹窗（只读检测）
    dlg = ExpFixDialog(page, exp_dir=exp_copy, backup_dir=fx / "data" / "exp_backups")
    dlg._on_check()
    check("弹窗检测通过（修复后副本 0 问题）", dlg._last_issues == 0 and "检查通过" in dlg.lbl_status.text(),
          dlg.lbl_status.text())
    dlg.deleteLater()

    # 新建商品分类（空白文件） + 从 types 导入
    ok_new = page._create_market_category("New_Cat_Test", "测试分类")
    new_path = exp_copy / "Market" / "New_Cat_Test.json"
    check("新建商品分类成功并切到该分类",
          ok_new and new_path.is_file() and page.kind == "market" and page.sel_key == "New_Cat_Test"
          and page.doc is not None and page.stack.currentIndex() == 1,
          f"ok={ok_new} sel={page.sel_key}")
    check("新分类默认 Items 为空", page._mk_items_list() == [] and page.doc.data.get("DisplayName") == "测试分类")
    types_xml = fx / "types_sample.xml"
    types_xml.write_text(
        '<types><type name="AK101"/><type name="Bandage"/><type name="NewItemX"/></types>',
        encoding="utf-8",
    )
    td = TypesImportDialog(page, start_dir=fx, existing=[])
    check("types 对话框加载文件", td.load_file(types_xml) and td._names == ["AK101", "Bandage", "NewItemX"],
          str(td._names))
    check("types 对话框默认勾选数为 0", td._checked_names() == [], str(td._checked_names()))
    td._check_all(True)
    check("全选 3 个", len(td._checked_names()) == 3, str(td._checked_names()))
    td._ok()
    got = td.result_items()
    check("types 导入条目字段齐全", len(got) == 3 and got[0]["MinPriceThreshold"] == 100
          and got[0]["MaxPriceThreshold"] == 200 and got[0]["SellPricePercent"] == 10)
    added = page._import_types_items(got)
    check("导入 3 件到当前分类（未保存状态）", added == 3 and page._is_dirty() and page.mk_table.rowCount() == 3,
          f"added={added} rows={page.mk_table.rowCount()}")
    again = page._import_types_items(got)
    check("重复导入自动跳过", again == 0)
    check("导入后保存写盘", page._save() and not page._is_dirty())
    saved_cat = exp_cfg.load_doc(new_path, exp_cfg.MARKET)
    cats = [it.get("ClassName") for it in saved_cat.data["Items"]]
    check("落盘商品类名正确", cats == ["AK101", "Bandage", "NewItemX"], str(cats))
    td.deleteLater()

    # ================= 2.5 AI 配置：装备 / 掉落 / AI 数值 =================
    import copy
    from app import mod_cfg_page as M  # noqa: E402

    check("AI 配置加载：45 装备 / 30 掉落 / AISettings 存在",
          len(page.world.loadouts) == 45 and len(page.world.drops) == 30
          and exp_ai.settings_path(exp_copy).is_file(),
          f"loadouts={len(page.world.loadouts)} drops={len(page.world.drops)}")
    bad_dirty = 0
    for _f in list((exp_copy / "Loadouts").glob("*.json")) + list((exp_copy / "AI" / "LootDrops").glob("*.json")):
        if ".bak" in _f.name.lower():
            continue
        if exp_ai.load_any_doc(_f).is_dirty():
            bad_dirty += 1
    check("AI 文件加载后不误报未保存（浮点尾数基准归一）", bad_dirty == 0, str(bad_dirty))

    # ---- 装备配置 UI
    page._jump_to("loadout", "YellowKingLoadout")
    check("装备配置页：14 张部位卡 + 统计 + 链路",
          page.kind == "loadout" and page.stack.currentIndex() == 4 and page.sel_key == "YellowKingLoadout"
          and len(page.lo_panel.cards) == 14 and page.lo_panel.lbl_stats.text() == "7 个部位 · 7 件"
          and 'href="ai_slot:Headgear' in page.lbl_chain.text() and "未配掉落" in page.lbl_chain.text(),
          f"stack={page.stack.currentIndex()} cards={len(page.lo_panel.cards)} {page.lo_panel.lbl_stats.text()}")
    pos_ok = all(page.lo_panel.cards_grid.getItemPosition(
        page.lo_panel.cards_grid.indexOf(page.lo_panel.cards[s]))[:2] == (i // 2, i % 2)
        for i, s in enumerate(exp_ai.ordered_slots(page.doc.data)))
    check("部位卡按两列网格排列（两两往下）", pos_ok and page.lo_panel.cards_grid.columnCount() == 2)
    hc = page.lo_panel.cards["Headgear"]
    hc.set_expanded(True)
    check("部位卡展开显示物品明细（类名/概率/数量/耐久/配件/物品栏）",
          not hc.body.isHidden() and len(hc.item_rows) == 1
          and hc.item_rows[0]["cls"].text() == "DarkMotoHelmet_YellowScarred"
          and hc.item_rows[0]["chance"].text() == "概率 1"
          and hc.item_rows[0]["meta"].text() == "数量 0–0 · 耐久 0.7–1"
          and hc.item_rows[0]["att"].text() == "配件：无"
          and hc.item_rows[0]["cargo"].text() == "物品栏：无",
          f"{[(k, w.text()) for k, w in hc.item_rows[0].items() if isinstance(w, QLabel)]}")
    check("折叠后仅显示头部摘要", (hc.set_expanded(False), hc.body.isHidden(), hc.lbl_prev.text().startswith("DarkMoto"))[1])
    hc.set_expanded(True)

    # 直接填写卡片表单添加（无需弹窗）+ 表单复位
    hc.ed_cls.setText("TestHelmet_A")
    hc.sp_chance.setValue(0.5)
    hc.sp_qmin.setValue(1); hc.sp_qmax.setValue(2)
    hc.sp_hmin.setValue(0.5); hc.sp_hmax.setValue(0.9)
    hc.sp_achance.setValue(0.4)
    hc.sp_cchance.setValue(0.6)
    hc.ed_attach.setPlainText("Glass|GorkaHelmetVisor")
    hc.ed_cargo.setPlainText("Bandage")
    hc.btn_add.click()
    new_lo = page.lo_panel.items("Headgear")[-1]
    check("卡片表单添加物品：行数/统计/状态/附件/物品栏写入",
          len(hc.item_rows) == 2 and page.lo_panel.lbl_stats.text() == "7 个部位 · 8 件"
          and page._is_dirty() and "● 已修改" in page.lbl_status.text()
          and new_lo["ClassName"] == "TestHelmet_A" and new_lo["Chance"] == 0.5
          and new_lo["Quantity"] == {"Min": 1.0, "Max": 2.0}
          and new_lo["Health"] == [{"Min": 0.5, "Max": 0.9, "Zone": ""}]
          and new_lo["InventoryAttachments"][0]["SlotName"] == "Glass"
          and new_lo["InventoryAttachments"][0]["Items"][0]["ClassName"] == "GorkaHelmetVisor"
          and new_lo["InventoryAttachments"][0]["Items"][0]["Chance"] == 0.4
          and new_lo["InventoryCargo"][0]["ClassName"] == "Bandage"
          and new_lo["InventoryCargo"][0]["Chance"] == 0.6,
          f"rows={len(hc.item_rows)} {page.lo_panel.lbl_stats.text()} {json.dumps(new_lo, ensure_ascii=False)[:120]}")
    check("添加后表单自动复位",
          hc.ed_cls.text() == "" and hc.ed_attach.toPlainText() == "" and hc.ed_cargo.toPlainText() == ""
          and hc.sp_chance.value() == 1.0 and hc.sp_hmin.value() == 0.7 and hc.sp_hmax.value() == 1.0)
    check("明细逐条显示配件/物品栏及其概率",
          hc.item_rows[1]["att"].text() == "配件：Glass|GorkaHelmetVisor（概率 0.4）"
          and hc.item_rows[1]["cargo"].text() == "物品栏：Bandage（概率 0.6）",
          f"{hc.item_rows[1]['att'].text()} / {hc.item_rows[1]['cargo'].text()}")
    check("空类名点击添加被拦截（不报错、标红边框）",
          (hc.ed_cls.setText(""), hc.btn_add.click(), len(page.lo_panel.items("Headgear")))[-1] == 2
          and "border" in hc.ed_cls.styleSheet())
    hc._move(1, -1)
    moved = [it["ClassName"] for it in page.lo_panel.items("Headgear")]
    check("部位行上移生效", moved == ["TestHelmet_A", "DarkMotoHelmet_YellowScarred"], str(moved))
    hc._move(0, 1)
    check("部位行下移恢复", [it["ClassName"] for it in page.lo_panel.items("Headgear")]
          == ["DarkMotoHelmet_YellowScarred", "TestHelmet_A"])
    # 弹窗编辑仍可用（改概率后明细同步）
    _orig_lo_exec = ai_panels.LoadoutItemDialog.exec

    def _fake_lo_edit(self):  # noqa: ANN001, ANN202
        self.sp_chance.setValue(0.35)
        self._ok()
        return QDialog.DialogCode.Accepted

    ai_panels.LoadoutItemDialog.exec = _fake_lo_edit
    try:
        hc._edit(0)
    finally:
        ai_panels.LoadoutItemDialog.exec = _orig_lo_exec
    check("明细编辑弹窗改概率后卡片同步刷新",
          hc.item_rows[0]["chance"].text() == "概率 0.35"
          and page.lo_panel.items("Headgear")[0]["Chance"] == 0.35)
    check("装备保存写盘+备份", page._save() and not page._is_dirty() and page.lbl_status.text() == "✓ 已保存")
    saved_lo = json.loads((exp_copy / "Loadouts" / "YellowKingLoadout.json").read_text(encoding="utf-8-sig"))
    hc_saved = next(g for g in saved_lo["InventoryAttachments"] if g["SlotName"] == "Headgear")
    check("保存后装备 JSON 含新增物品且保留原物品 + .bak",
          [it["ClassName"] for it in hc_saved["Items"]]
          == ["DarkMotoHelmet_YellowScarred", "TestHelmet_A"]
          and list((exp_copy / "Loadouts").glob("YellowKingLoadout.json.bak_*")),
          str([it["ClassName"] for it in hc_saved["Items"]]))

    # 复杂物品（带嵌套配件）只改用户动过的字段
    cdoc = exp_ai.load_any_doc(exp_copy / "Loadouts" / "BMAIBoss_GhostBlackGold.json")
    nested_it = next(it for sl in exp_ai.ordered_slots(cdoc.data)
                     for it in exp_ai.items_of(cdoc.data, sl) if exp_ai.item_counts(it)[0] > 0)
    before_nested = copy.deepcopy(nested_it)
    _dlg_same = ai_panels.LoadoutItemDialog(None, nested_it)
    _dlg_same._ok()
    check("物品弹窗未改动时对象完全不变（含嵌套配件）", nested_it == before_nested)
    _dlg_chg = ai_panels.LoadoutItemDialog(None, nested_it)
    _dlg_chg.sp_chance.setValue(0.42)
    _dlg_chg._ok()
    check("只改概率保留原有嵌套配件/物品栏",
          nested_it["Chance"] == 0.42 and nested_it["InventoryAttachments"] == before_nested["InventoryAttachments"]
          and nested_it["InventoryCargo"] == before_nested["InventoryCargo"])

    # ---- 掉落配置 UI
    page._jump_to("drop", "BMAIBoss_Jagger_Drop")
    check("掉落配置页：14 条 + 对应装备链路",
          page.kind == "drop" and page.stack.currentIndex() == 5 and page.sel_key == "BMAIBoss_Jagger_Drop"
          and page.drop_editor.table.rowCount() == 14
          and 'href="loadout:BMAIBoss_Jagger' in page.lbl_chain.text(),
          f"rows={page.drop_editor.table.rowCount()} chain={page.lbl_chain.text()[:70]}")
    page.drop_editor.ed_search.setText("Candy")
    check("掉落搜索过滤", page.drop_editor.table.rowCount() < 14
          and "匹配" in page.drop_editor.lbl_count.text(), page.drop_editor.lbl_count.text())
    page.drop_editor.ed_search.setText("")
    _orig_drop_exec = ai_panels.DropItemDialog.exec

    def _fake_drop_add(self):  # noqa: ANN001, ANN202
        self.ed_cls.setText("TestBandage_A")
        self.sp_chance.setValue(0.35)
        self._ok()
        return QDialog.DialogCode.Accepted

    ai_panels.DropItemDialog.exec = _fake_drop_add
    try:
        page.drop_editor._add()
    finally:
        ai_panels.DropItemDialog.exec = _orig_drop_exec
    check("掉落添加物品并标记未保存",
          page.drop_editor.table.rowCount() == 15 and page._is_dirty()
          and page.drop_editor.table.item(14, 0).text() == "TestBandage_A",
          page.drop_editor.table.item(14, 0).text())
    check("掉落保存写盘+备份", page._save() and not page._is_dirty())
    saved_drop = json.loads((exp_copy / "AI" / "LootDrops" / "BMAIBoss_Jagger_Drop.json").read_text(encoding="utf-8-sig"))
    check("掉落 JSON 为数组、新增项在末尾且原第一项不变 + .bak",
          isinstance(saved_drop, list) and saved_drop[-1] == {"ClassName": "TestBandage_A", "Chance": 0.35}
          and saved_drop[0]["ClassName"] == "AmmoBox_556x45_20Rnd" and len(saved_drop) == 15
          and list((exp_copy / "AI" / "LootDrops").glob("BMAIBoss_Jagger_Drop.json.bak_*")),
          str(saved_drop[-1]))
    page._on_link("loadout:BMAIBoss_Jagger")
    check("掉落链路跳转到对应装备",
          page.kind == "loadout" and page.sel_key == "BMAIBoss_Jagger", f"{page.kind}/{page.sel_key}")

    # ---- AI 数值 UI
    page._jump_to("aisettings", "AISettings")
    check("AI 数值页：30 个字段 + 只读版本字段隐藏",
          page.kind == "aisettings" and page.stack.currentIndex() == 6 and page.sel_key == "AISettings"
          and len(page.ai_panel.fields) == 30 and "m_Version" not in page.ai_panel.fields
          and "30 项设置" in page.lbl_chain.text(),
          f"fields={len(page.ai_panel.fields)}")
    ed_acc = page.ai_panel.fields["AccuracyMin"]
    chk_vault = page.ai_panel.fields["Vaulting"]
    check("字段控件类型：数值 QLineEdit / 开关 QCheckBox / 列表 QPlainTextEdit",
          ed_acc.text() == "0.35" and page.doc.data["AccuracyMin"] == 0.3499999940395355
          and isinstance(chk_vault, QCheckBox)
          and isinstance(page.ai_panel.fields["Admins"], QPlainTextEdit)
          and isinstance(page.ai_panel.fields["LightingConfigMinNightVisibilityMeters"], QPlainTextEdit),
          f"acc={ed_acc.text()}")
    _sp_min = exp_ai.SettingSpec("AccuracyMin", "最低命中率", "number", "战斗与感知")
    page.ai_panel._on_num(_sp_min, "0.25", ed_acc)
    chk_vault.setChecked(False)
    page.ai_panel.fields["PlayerFactions"].setPlainText("Red\nBlue")
    check("修改数值/开关/列表写入内存并标记未保存",
          page.doc.data["AccuracyMin"] == 0.25 and page.doc.data["Vaulting"] == 0
          and page.doc.data["PlayerFactions"] == ["Red", "Blue"] and page._is_dirty(),
          f"vault={page.doc.data['Vaulting']} factions={page.doc.data['PlayerFactions']} dirty={page._is_dirty()}")
    page.ai_panel.fields["LightingConfigMinNightVisibilityMeters"].setPlainText("0 = 120\n1 = 15")
    check("夜间能见度（字典）解析为数值映射",
          page.doc.data["LightingConfigMinNightVisibilityMeters"] == {"0": 120.0, "1": 15.0},
          str(page.doc.data["LightingConfigMinNightVisibilityMeters"]))
    check("AI 数值保存写盘+备份", page._save() and not page._is_dirty())
    saved_ai = json.loads((exp_copy / "Settings" / "AISettings.json").read_text(encoding="utf-8-sig"))
    check("AI 数值只改目标字段，其余原精度/键数不变 + .bak",
          saved_ai["AccuracyMin"] == 0.25 and saved_ai["Vaulting"] == 0
          and saved_ai["PlayerFactions"] == ["Red", "Blue"]
          and saved_ai["AccuracyMax"] == 0.949999988079071 and len(saved_ai) == 31
          and saved_ai["m_Version"] == 20
          and list((exp_copy / "Settings").glob("AISettings.json.bak_*")),
          str(saved_ai.get("AccuracyMin")))

    # ---- 新建 AI 文件
    _orig_nf_exec, _orig_nf_res = M.NewSimpleFileDialog.exec, M.NewSimpleFileDialog.result_stem

    def _fake_nf_loadout(self):  # noqa: ANN001, ANN202
        self._result = "TestAI_Loadout"
        return QDialog.DialogCode.Accepted

    M.NewSimpleFileDialog.exec = _fake_nf_loadout
    M.NewSimpleFileDialog.result_stem = lambda self: self._result
    try:
        page._new_ai_file("loadout")
    finally:
        M.NewSimpleFileDialog.exec, M.NewSimpleFileDialog.result_stem = _orig_nf_exec, _orig_nf_res
    new_lo_path = exp_copy / "Loadouts" / "TestAI_Loadout.json"
    check("新建装备配置：生成骨架并选中",
          page.kind == "loadout" and page.sel_key == "TestAI_Loadout" and new_lo_path.is_file()
          and list(json.loads(new_lo_path.read_text(encoding="utf-8-sig")).keys())[:3]
          == ["ClassName", "Include", "Chance"],
          str(page.sel_key))

    def _fake_nf_drop(self):  # noqa: ANN001, ANN202
        self._result = "TestAI_Drop"
        return QDialog.DialogCode.Accepted

    M.NewSimpleFileDialog.exec = _fake_nf_drop
    M.NewSimpleFileDialog.result_stem = lambda self: self._result
    try:
        page._new_ai_file("drop")
    finally:
        M.NewSimpleFileDialog.exec, M.NewSimpleFileDialog.result_stem = _orig_nf_exec, _orig_nf_res
    new_dp_path = exp_copy / "AI" / "LootDrops" / "TestAI_Drop.json"
    check("新建掉落配置：生成数组文件并选中",
          page.kind == "drop" and page.sel_key == "TestAI_Drop" and new_dp_path.is_file()
          and json.loads(new_dp_path.read_text(encoding="utf-8-sig")) == [],
          str(page.sel_key))

    app.processEvents()
    shutil.rmtree(fx, ignore_errors=True)

    print()
    bad_n = sum(1 for _n, ok, _d in RESULTS if not ok)
    print(f"结果：{len(RESULTS) - bad_n}/{len(RESULTS)} 通过")
    return 1 if bad_n else 0


if __name__ == "__main__":
    raise SystemExit(main())
