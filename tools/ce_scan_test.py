"""回归：地图配置 → 经济核心扫描（只扫当前已挂载模组、按内容识别、变体互斥、只读）。"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QLabel, QMessageBox  # noqa: E402
from app import ce_scan, ce_scan_apply, core, window_v2  # noqa: E402
from app.ce_scan_dialog import CeScanDialog  # noqa: E402

TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<types>
  <type name="{name}"><nominal>5</nominal></type>
</types>
"""
SPAWN_FRAGMENT = """<type name="TxtItem_A"><nominal>1</nominal></type>
<type name="TxtItem_B"><nominal>2</nominal></type>
"""
EVENTS_XML = """<events>
  <event name="ModFixedEvent">
    <nominal>1</nominal><min>1</min><max>1</max>
    <position>fixed</position><active>1</active>
  </event>
  <event name="ModPlayerEvent">
    <nominal>1</nominal><position>player</position><active>1</active>
  </event>
</events>
"""
VEH_EVENTS_XML = """<events>
  <event name="VehicleModSedan">
    <nominal>2</nominal><min>1</min><max>2</max>
    <position>fixed</position><active>1</active>
    <children>
      <child lootmax="0" lootmin="0" max="1" min="1" type="CivilianSedan"/>
      <child lootmax="0" lootmin="0" max="1" min="1" type="Hatchback02"/>
    </children>
  </event>
</events>
"""
VEH_SPAWN_XML = """<spawnabletypes>
  <type name="CivilianSedan"><attachments chance="1"><item name="Wheel" chance="1" /></attachments></type>
</spawnabletypes>
"""
# 动物 / 领地类事件（类似 @DayZ-Dog）：名称不像载具 → 只做「识别」说明，不提示「有可能是载具事件」
DOG_EVENTS_XML = """<events>
  <event name="AnimalWildDog">
    <nominal>6</nominal><min>1</min><max>5</max>
    <position>fixed</position><active>1</active>
    <children>
      <child lootmax="0" lootmin="0" max="1" min="0" type="Doggo_Wild1"/>
      <child lootmax="0" lootmin="0" max="1" min="0" type="Doggo_Wild2"/>
    </children>
  </event>
</events>
"""
DOG_SPAWN_XML = """<spawnabletypes>
  <type name="Doggo_Wild1"><attachments chance="1"><item name="DogFood" chance="1" /></attachments></type>
</spawnabletypes>
"""
VANILLA = "<types>\n" + "".join(
    f'  <type name="Vanilla{i}"><nominal>10</nominal></type>\n' for i in range(250)
) + '  <type name="VanillaCan"><nominal>10</nominal></type>\n</types>\n'

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_cescan_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
(srv / "serverDZ.cfg").write_text('class Missions {\n template="dayzOffline.chernarusplus";\n};\n', encoding="utf-8")
mission = srv / "mpmissions" / "dayzOffline.chernarusplus"
(mission / "db").mkdir(parents=True)
(mission / "db" / "types.xml").write_text(VANILLA, encoding="utf-8")
(mission / "cfgeventspawns.xml").write_text('<events><event name="OtherEvent"><pos x="1" z="2" a="0"/></event></events>', encoding="utf-8")

# 模组源（只存在于仓库、未挂载）
repo = tmp / "repo"; repo.mkdir()
(repo / "@NotMounted").mkdir()
(repo / "@NotMounted" / "types.xml").write_text(TYPES_XML.format(name="ShouldNotAppear"), encoding="utf-8")
(repo / "@ModA").mkdir()
(repo / "@ModA" / "addons").mkdir()

# 已挂载模组（server 模式：@ 目录在服务器根即已挂载）
mod_a = srv / "@ModA"; (mod_a / "types").mkdir(parents=True)
(mod_a / "types" / "types.xml").write_text(TYPES_XML.format(name="ModA_Item"), encoding="utf-8")
# 变体：休闲 / 硬核
mod_b = srv / "@ModB"
(mod_b / "types" / "casual").mkdir(parents=True)
(mod_b / "types" / "hardcore").mkdir(parents=True)
(mod_b / "types" / "casual" / "types.xml").write_text(TYPES_XML.format(name="ModB_Casual"), encoding="utf-8")
(mod_b / "types" / "hardcore" / "types.xml").write_text(TYPES_XML.format(name="ModB_Hardcore"), encoding="utf-8")
# TXT 片段（无根标签）
mod_c = srv / "@ModC"; (mod_c / "Infos").mkdir(parents=True)
(mod_c / "Infos" / "TypesXML.txt").write_text(SPAWN_FRAGMENT, encoding="utf-8")
# md5 重复（与 ModA 完全相同）
mod_d = srv / "@ModD"; (mod_d / "Extras").mkdir(parents=True)
(mod_d / "Extras" / "copy_types.xml").write_text(TYPES_XML.format(name="ModA_Item"), encoding="utf-8")
# 事件（缺坐标）
mod_e = srv / "@ModE"; (mod_e / "backend").mkdir(parents=True)
(mod_e / "backend" / "events.xml").write_text(EVENTS_XML, encoding="utf-8")
# 整包原版
mod_f = srv / "@ModF"; (mod_f / "db").mkdir(parents=True)
(mod_f / "db" / "types.xml").write_text("<types>" + "".join(
    f'<type name="Vanilla{i}"><nominal>1</nominal></type>' for i in range(250)
) + "</types>", encoding="utf-8")
# 疑似载具事件模组（events + spawnabletypes）
mod_v = srv / "@ModVehicle"; (mod_v / "backend").mkdir(parents=True)
(mod_v / "backend" / "events.xml").write_text(VEH_EVENTS_XML, encoding="utf-8")
(mod_v / "spawnabletypes.xml").write_text(VEH_SPAWN_XML, encoding="utf-8")
# 动物 / 领地事件模组（类似 @DayZ-Dog）
mod_dog = srv / "@ModDog"; (mod_dog / "dog_territories").mkdir(parents=True)
(mod_dog / "dog_territories" / "events.xml").write_text(DOG_EVENTS_XML, encoding="utf-8")
(mod_dog / "spawnabletypes.xml").write_text(DOG_SPAWN_XML, encoding="utf-8")

(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(repo), "port": "2302",
}), encoding="utf-8")
ws = core.build_workspace(core.Settings(data))

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


# ---------- 1) 只扫已挂载模组 ----------
mods = ce_scan.linked_mod_dirs(ws)
names = [n for n, _ in mods]
check("@ModA" in names and "@ModB" in names, f"列出当前已挂载模组 ({names})")
check("@NotMounted" not in names, "未挂载的模组源目录不进入扫描列表")

rep = ce_scan.scan_workspace(ws, "dayzOffline.chernarusplus")
check(all("NotMounted" not in f.rel and f.mod != "@NotMounted" for f in rep.files),
      "扫描结果不含模组源里的未挂载模组")
check(rep.mission == "dayzOffline.chernarusplus", "报告记录当前地图")
check(ce_scan.mission_dir(ws, "dayzOffline.chernarusplus") == mission, "定位到当前地图任务目录")
check(len(rep.mods) == 8, f"扫描 8 个已挂载模组 ({len(rep.mods)})")


def find(mod, rel_part):
    for f in rep.files:
        if f.mod == mod and rel_part in f.rel:
            return f
    return None


# ---------- 2) 按内容识别 / TXT 片段包根 ----------
f_c = find("@ModC", "TypesXML.txt")
check(f_c is not None and f_c.kind == "types" and f_c.wrapped, "TXT 片段按内容识别为 types 并自动包根")
check(f_c is not None and f_c.count == 2 and "TxtItem_A" in f_c.names, "TXT 片段能解析出全部条目")
check(f_c is not None and f_c.target_name.startswith("ModC__"), f"TXT 片段生成规范导入名 ({getattr(f_c, 'target_name', '')})")
check(f_c is not None and f_c.text.lstrip().startswith("<?xml") and "<types>" in f_c.text,
      "包根后的文本是合法 XML（可直接写盘）")

# ---------- 3) 休闲 / 硬核 互斥 ----------
f_cas = find("@ModB", "casual")
f_hard = find("@ModB", "hardcore")
check(f_cas is not None and f_hard is not None, "识别休闲 / 硬核两份 types")
check(f_cas.tier == "休闲" and f_hard.tier == "硬核", "按目录名标注休闲 / 硬核档位")
check(f_cas.default_checked and not f_hard.default_checked, "默认只选休闲，硬核不勾")
check(bool(f_cas.cluster) and f_cas.cluster == f_hard.cluster, "两份文件属于同一互斥变体簇")

# ---------- 4) md5 重复 / 整包原版 ----------
f_a = find("@ModA", "types.xml")
f_d = find("@ModD", "copy_types.xml")
check(f_a.default_checked and not f_d.default_checked and f_d.md5_dup_of.endswith("@ModA/types/types.xml"),
      "内容相同的文件默认不重复勾选")
f_f = find("@ModF", "db/types.xml")
check(f_f.status == "red" and not f_f.default_checked, "整包原版 types 标红且默认不勾")
check(any(f_f.warnings), "整包原版给出原因提示")

# ---------- 5) events 缺坐标 ----------
f_e = find("@ModE", "events.xml")
check(f_e is not None and f_e.kind == "events", "识别 events 配置")
check(any("ModFixedEvent" in w for w in f_e.warnings), "fixed 事件缺刷新坐标给出警告")
check(not any("ModPlayerEvent" in w for w in f_e.warnings), "player 事件不误报缺坐标")
check(any("@ModE" in w for w in rep.event_warnings), "事件警告汇总到报告")

# ---------- 5b) 疑似载具事件小探测（只提示，不影响勾选 / 安装） ----------
f_v = find("@ModVehicle", "events.xml")
check(f_v is not None and f_v.kind == "events" and f_v.ok, "载具事件文件被识别为 events")
check(f_v is not None and f_v.vehicle_hint is True
      and "有可能是载具事件" in f_v.vehicle_note
      and "VehicleModSedan" in f_v.vehicle_note
      and "CivilianSedan" in f_v.vehicle_note and "Hatchback02" in f_v.vehicle_note
      and "可在「载具事件」里" in f_v.vehicle_note,
      f"载具事件提示：{getattr(f_v, 'vehicle_note', '')}")
check(f_v is not None and f_v.default_checked and f_v.status != "red",
      "疑似载具事件仍然照常默认勾选、状态不变（人工确认后再去配置）")
f_vs = find("@ModVehicle", "spawnabletypes.xml")
check(f_vs is not None and not f_vs.vehicle_hint and f_vs.vehicle_related
      and "同模组含疑似载具事件" in f_vs.vehicle_note
      and "载具事件" in f_vs.vehicle_note and "配置对应的配件概率" in f_vs.vehicle_note,
      f"同模组配件文件提示：{getattr(f_vs, 'vehicle_note', '')}")
f_dog = find("@ModDog", "events.xml")
check(f_dog is not None and f_dog.kind == "events" and f_dog.vehicle_hint is False
      and f_dog.vehicle_note.startswith("事件文件")
      and "AnimalWildDog" in f_dog.vehicle_note and "不像载具" in f_dog.vehicle_note
      and "动物" in f_dog.vehicle_note,
      f"动物事件只做识别说明：{getattr(f_dog, 'vehicle_note', '')}")
f_ds = find("@ModDog", "spawnabletypes.xml")
check(f_ds is not None and not f_ds.vehicle_hint and f_ds.vehicle_note == "",
      f"动物模组的配件文件不带载具提示：{getattr(f_ds, 'vehicle_note', '')}")
f_other = find("@ModE", "events.xml")
check(f_other is not None and not f_other.vehicle_hint and f_other.vehicle_note == "",
      "没有携带实体的事件文件不误标载具（也不显示无关识别文字）")

# ---------- 6) 对话框：只读预览与互斥切换 ----------
_popups: list[str] = []
_o_q, _o_i, _o_w = QMessageBox.question, QMessageBox.information, QMessageBox.warning
QMessageBox.question = staticmethod(lambda *a, **k: _popups.append("question") or QMessageBox.StandardButton.No)
QMessageBox.information = staticmethod(lambda *a, **k: _popups.append("information") or QMessageBox.StandardButton.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: _popups.append("warning") or QMessageBox.StandardButton.Ok)
try:
    dlg = CeScanDialog(None, rep)
    notes = dlg.findChildren(QLabel, "ceNote")
    note_txt = [n.text() for n in notes]
    acc = [n for n in notes if n.property("level") == "accent"]
    mut = [n for n in notes if n.property("level") == "muted"]
    check(any(t.startswith("提示：有可能是载具事件") for t in note_txt),
          "扫描对话框行内提示「提示：有可能是载具事件」（不是弹窗）")
    check(any(n.text().startswith("提示：同模组含疑似载具事件") for n in acc)
          and all(n.text().startswith("提示：") for n in acc)
          and any(n.text().startswith("识别：") and "AnimalWildDog" in n.text() for n in mut),
          f"疑似提示用 accent 高亮；动物事件只显示「识别：」说明（{len(acc)} 条提示 / {len(mut)} 条说明）")
    check(not _popups, f"打开扫描对话框与渲染提示全程不弹窗（popups={_popups}）")
finally:
    QMessageBox.question, QMessageBox.information, QMessageBox.warning = _o_q, _o_i, _o_w
check(dlg.findChild(QCheckBox, "ceCheck") is not None, "弹窗渲染出候选勾选框")
check("仅当前已挂载的模组" in dlg.lbl_sub.text(), "弹窗标明只扫当前已挂载的模组")
check(dlg.btn_import.isHidden(), "未接入导入回调时隐藏「导入所选」按钮")
cb_cas = dlg._checks.get(id(f_cas))
cb_hard = dlg._checks.get(id(f_hard))
check(cb_cas is not None and cb_hard is not None, "变体文件都有对应勾选框")
if cb_cas is not None and cb_hard is not None:
    cb_hard.setChecked(True)   # 用户改选硬核
    check((not f_cas.default_checked) and f_hard.default_checked, "改选硬核后休闲自动取消（互斥）")
    check(not cb_cas.isChecked(), "互斥取消反映到复选框状态")

# ---------- 7) 左侧栏「地图配置」→ 独立新页面 ----------
win = window_v2.MainWindow(data)
win._select_func("mods")
win.btn_side_map.click()
check(win.stack.currentIndex() == win.FUNC_PAGES["mapcfg"], "侧栏「地图配置」按钮切到独立的「地图配置」页（不再是更换地图）")
check(win.btn_side_map.isChecked() and not win.btn_home.isChecked(), "地图配置按钮点亮、主页不抢高亮")
check(type(win.stack.currentWidget()).__name__ == "MapCfgPage", "当前页是 MapCfgPage")
mp = win.page_mapcfg
names = [mp.inner.list.item(i).text() for i in range(mp.inner.list.count())]
check(any("安装经济核心文件" in n for n in names), "功能列表含「安装经济核心文件」")
check([n.replace("▸ ", "").replace("▾ ", "").strip() for n in names] == ["安装经济核心文件", "types 编辑", "globals 编辑", "载具事件", "动物事件", "丧尸事件", "EXP 安装"],
      f"功能列表只保留「安装经济核心文件」「types 编辑」「globals 编辑」「载具事件」「动物事件」「丧尸事件」「EXP 安装」({names})")
check(not any(k in n for n in names for k in ("spawnabletypes", "events 编辑", "cfggameplay")),
      "功能列表已移除 spawnabletypes / events / cfggameplay 编辑")
check(mp.inner._cur_data().get("name") == "安装经济核心文件", "默认停在「安装经济核心文件」")
# 双击展开 types 编辑后功能行仍只有这两项
from PySide6.QtCore import Qt as _Qt  # noqa: E402
mp.inner._on_func_double_clicked(mp.inner.list.item(1))
_feat = [mp.inner.list.item(i).text().replace("▸ ", "").replace("▾ ", "").strip()
         for i in range(mp.inner.list.count())
         if mp.inner.list.item(i).data(_Qt.ItemDataRole.UserRole).get("kind") == "feature"]
check(_feat == ["安装经济核心文件", "types 编辑", "globals 编辑", "载具事件", "动物事件", "丧尸事件", "EXP 安装"], f"展开 types 编辑后功能行仍是这七项 ({_feat})")
_all_txt = [mp.inner.list.item(i).text() for i in range(mp.inner.list.count())]
check(not any(k in n for n in _all_txt for k in ("spawnabletypes 编辑", "events 编辑", "cfggameplay 编辑")),
      "展开 types 编辑后也不出现已删功能行")
mp.inner._on_func_double_clicked(mp.inner.list.item(1))
mp.inner.list.setCurrentRow(0)
btn_scan = mp.inner.ce_toolbar.btn_scan_mods
check(btn_scan.text() == "扫描已挂载模组" and btn_scan.isEnabled(),
      "「安装经济核心文件」工具行只保留可点的「扫描已挂载模组」按钮")
check(all(b.isHidden() for b in (mp.inner.ce_toolbar.btn_new, mp.inner.ce_toolbar.btn_clear,
                                 mp.inner.ce_toolbar.btn_scan_map, mp.inner.ce_toolbar.btn_install)),
      "新建CE / 一键清除 / 扫描地图 / 安装文件 按钮已隐藏")
check(not mp.inner.ce_toolbar.btn_open.isHidden(), "打开地图目录按钮保留")
# v2 设计语言：不再局部套旧版主题；面板是 v2 圆角卡片；按钮不低于 v2 规格 32px
from app import widgets as _W1  # noqa: E402
check(mp.inner.styleSheet() == "", "地图配置页不再局部套用旧版主题样式表")
_panels = mp.inner.findChildren(_W1.Panel)
check(bool(_panels) and all(not p._corners for p in _panels),
      "旧版面板全部去掉四角括角（改为 v2 圆角卡片）")
check(mp.inner.list.font().families()[0] == "Microsoft YaHei UI", "功能列表改用 v2 无衬线字体")
check(all(b.height() >= 32 for b in mp.inner.ce_toolbar.buttons() if not b.isHidden()),
      "经济核心工具行可见按钮高度 >= 32px（不被压扁）")
check(mp.inner.btn_save.height() >= 32 and mp.inner.btn_create_equip.height() >= 32,
      "保存 / 创建自定义初始装备按钮高度 >= 32px")
check("QPushButton#subTab" in window_v2.T.build_qss() and "#gpInput" in window_v2.T.build_qss(),
      "v2 主题已补旧配置控件的兼容样式（模式胶囊 / cfggameplay 输入框）")
win.btn_side_mods.click()
check(win.stack.currentIndex() == win.FUNC_PAGES["modcfg"]
      and type(win.stack.currentWidget()).__name__ == "ModCfgPage",
      "侧栏「模组配置」按钮点击切到 EXP 商店模组配置页（ModCfgPage）")
check(win.btn_side_mods.isChecked() and not win.btn_home.isChecked(),
      "侧栏「模组配置」点亮时主页图标不再同时亮着")
win.btn_home.click()
check(win.btn_home.isChecked() and not win.btn_side_mods.isChecked(),
      "点侧栏「主页」只亮主页，模组配置图标熄灭")
win._select_func("map")
check(win.stack.currentIndex() == win.FUNC_PAGES["map"], "顶部「更换地图」仍切回更换地图页")
win._select_func("mapcfg")

# ---------- 8) 导入所选：复制 + 登记 cfgeconomycore.xml + 备份 ----------
mod_a_src = mod_a / "types" / "types.xml"
mod_a_before = mod_a_src.read_bytes()
sel = rep.selected
check(len(sel) >= 3, f"默认勾选若干可导入文件 ({len(sel)})")
plan = ce_scan_apply.plan_import(mission, sel)
check(plan.mission == mission and plan.ce_path == mission / "cfgeconomycore.xml",
      "规划定位到当前地图的 cfgeconomycore.xml")
check(len(plan.todo) == len([f for f in sel if f.kind in ce_scan_apply.IMPORT_KINDS]),
      "所选文件全部进入导入清单")
check(plan.ce_text.count("<file ") == len(plan.todo), "cfgeconomycore.xml 为每个导入文件登记一条")
check(all(it.dest.parent.name.startswith("MOD_") for it in plan.todo),
      "目标目录都是 MOD_* 规范目录")
check(any(it.file.wrapped and it.payload.decode("utf-8").lstrip().startswith("<?xml")
          for it in plan.todo), "TXT 片段以包根后的合法 XML 写入")
res = ce_scan_apply.apply_plan(plan, stamp="20261218-000000")
check(res.ok and len(res.written) == len(plan.todo), f"apply_plan 成功写入 {len(res.written)} 个文件")
for it in plan.todo:
    check(it.dest.is_file() and it.dest.read_bytes() == it.payload, f"写入内容一致：{it.label}")
ce_text = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8")
check("<economycore" in ce_text and all(it.name in ce_text for it in plan.todo),
      "cfgeconomycore.xml 含全部登记项")
try:
    ET.fromstring(ce_text)
    valid = True
except ET.ParseError:
    valid = False
check(valid, "生成的 cfgeconomycore.xml 是合法 XML")
check(mod_a_src.read_bytes() == mod_a_before, "模组源文件保持原样（未移动/未改动）")
check((mission / "MOD_types" / "ModA__types.xml").is_file(), "types 进入 MOD_types 并使用规范导入名")

# 再次导入同一批：全部跳过，不重复写
plan2 = ce_scan_apply.plan_import(mission, sel)
check(all(it.skip for it in plan2.items) and not plan2.todo, "再次导入同一批全部跳过（不重复写入）")
res2 = ce_scan_apply.apply_plan(plan2)
check(res2.ok and not res2.written, "重复导入不写任何文件")

# 重新扫描：已导入的文件自动标「已导入」且不再默认勾选
rep_after = ce_scan.scan_mods(ce_scan.linked_mod_dirs(ws), mission, "dayzOffline.chernarusplus")
imp = [f for f in rep_after.files if f.imported]
check(len(imp) == len(plan.todo), f"重新扫描识别出 {len(imp)} 个已导入文件")
check(all(not f.default_checked for f in imp), "已导入文件不再默认勾选")
check(all(any("已导入" in n for n in f.notes) for f in imp), "已导入文件带「已导入」说明")
check("已导入" in rep_after.summary(), f"汇总显示已导入数量（{rep_after.summary()}）")
cas_after = next((f for f in rep_after.files if f.mod == "@ModB" and "casual" in f.rel), None)
check(cas_after is not None and not cas_after.default_checked,
      "同组变体（硬核）已导入时，另一套（休闲）不再默认勾选")

# 再导入一个未选文件：追加登记 + 写前备份
plan3 = ce_scan_apply.plan_import(mission, [f_d])
orig_dir = mission / "备份" / "原版"
orig_ce = orig_dir / "cfgeconomycore.xml"
orig_spawns = orig_dir / "cfgeventspawns.xml"
check(orig_spawns.is_file() and not (orig_dir / "MOD_types").exists()
      and not orig_ce.exists(),
      "原版备份是首次导入前的状态（含原有文件，不含导入新建的文件）")
res3 = ce_scan_apply.apply_plan(plan3, stamp="20261218-000001")
# 窗口已登记配置目录：写前备份统一进 配置目录/备份/原版/（首次改动前的原始内容）
check(res3.ok and res3.ce_written and res3.ce_backup == "备份/原版", "二次导入写入前已归入 备份/ 原版备份")
check(orig_spawns.is_file() and not orig_ce.exists() and not (orig_dir / "MOD_types").exists()
      and "OtherEvent" in orig_spawns.read_text(encoding="utf-8")
      and orig_spawns.read_bytes() == (mission / "cfgeventspawns.xml").read_bytes()
      and not list(mission.glob("cfgeconomycore.xml.bak_*")),
      "备份/原版/ 保留最早的原版内容，配置目录不再散落 .bak_<时间戳>")
new_text = (mission / "cfgeconomycore.xml").read_text(encoding="utf-8")
check(new_text.count("<file ") == len(plan.todo) + 1, "追加登记不丢失原有条目")

# 同名但内容不同：自动补序号，不覆盖已有文件
fa_item = next(it for it in plan.todo if it.file is f_a)
fa_item.dest.write_text("<types></types>", encoding="utf-8")
plan4 = ce_scan_apply.plan_import(mission, [f_a])
check(len(plan4.todo) == 1 and plan4.todo[0].name != fa_item.name
      and plan4.todo[0].name.endswith("_1.xml"), f"同名但内容不同：自动补序号 ({plan4.todo[0].name if plan4.todo else '无'})")
ce_scan_apply.apply_plan(plan4, stamp="20261218-000002")
check(fa_item.dest.read_text(encoding="utf-8") == "<types></types>", "已有同名文件不被覆盖")

# ---------- 9) 弹窗：导入按钮把当前勾选交给回调 ----------
calls: list[int] = []
dlg2 = CeScanDialog(None, rep, on_import=lambda fs: calls.append(len(fs)) or ce_scan_apply.ImportResult(ok=True))
check(not dlg2.btn_import.isHidden() and dlg2.btn_import.isEnabled(), "提供导入回调时显示「导入所选」按钮")
dlg2._do_import()
check(calls == [len(dlg2._selected_files())], "点击导入把当前勾选的可用文件交给回调")

# ---------- 10) 全新地图目录导入：自动新建四个 MOD_* 文件夹并补齐 CE 块 ----------
fresh = tmp / "fresh_mission"
fresh.mkdir(parents=True, exist_ok=True)
f_fresh = ce_scan.ScanFile(
    mod="@ModA", path=Path("types.xml"), rel="types.xml", kind="types", ok=True,
    status="green", text='<types><type name="FreshItem"/></types>',
    target_name="ModA__types.xml")
res_fresh = ce_scan_apply.import_selected(fresh, [f_fresh], stamp="20261218-000003")
_four = ("MOD_types", "MOD_spawnabletypes", "MOD_randompresets", "MOD_events")
check(res_fresh.ok and all((fresh / n).is_dir() for n in _four),
      "全新目录导入后四个 MOD_* 文件夹全部新建")
_ce_fresh = (fresh / "cfgeconomycore.xml").read_text(encoding="utf-8")
check(all(f'<ce folder="{n}">' in _ce_fresh for n in _four),
      "全新目录导入后 cfgeconomycore.xml 补齐四个 CE 块")
check('<file name="ModA__types.xml" type="types"' in _ce_fresh, "全新目录导入的文件登记进 CE 块")
check("新建文件夹" in res_fresh.summary, "导入结果摘要提示新建了文件夹")

print(f"\n{'ALL PASS' if not failures else 'FAILED: ' + str(len(failures))}")
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if failures else 0)
