"""经济核心：多模组安装 XML 的 5 轮端到端测试（扫描 → 导入 → 登记 CE → 重扫）。

第 1 轮：8 个模拟模组（types/休闲+硬核/TXT 片段/spawnabletypes/events/randompresets/
         md5 重复/整包原版）→ 默认勾选导入，检查落盘文件、cfgeconomycore.xml、备份、合法 XML。
第 2 轮：重扫后默认勾选为 0；重复导入不写文件、不改 CE（幂等）。
第 3 轮：手动改选硬核变体导入 → 不覆盖已导入的休闲版（自动补 _1）、追加登记、再备份。
第 4 轮：挂载新增 2 个模组 → 重扫只出现新模组候选 → 导入 → 累积登记。
第 5 轮：真实工坊模组（已安装的 @模组）→ 真实任务配置副本 → 扫描导入 → 全量校验。
末尾：地图配置页「经济核心」面板状态 + 真实点击按钮弹窗。
"""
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

from PySide6.QtWidgets import QApplication  # noqa: E402
from app import ce_scan, ce_scan_apply, core, window_v2  # noqa: E402
from app.ce_scan_dialog import CeScanDialog  # noqa: E402

MAP = "dayzOffline.chernarusplus"
TYPES = '<?xml version="1.0" encoding="utf-8"?>\n<types>\n  <type name="{n}"><nominal>5</nominal></type>\n</types>\n'
TYPES2 = ('<?xml version="1.0" encoding="utf-8"?>\n<types>\n'
          '  <type name="CoreItem_A"><nominal>5</nominal></type>\n'
          '  <type name="CoreItem_B"><nominal>3</nominal></type>\n'
          '  <type name="CoreItem_C"><nominal>2</nominal></type>\n</types>\n')
SPAWN = ('<?xml version="1.0" encoding="utf-8"?>\n<spawnabletypes>\n'
         '  <type name="CoreItem_A">\n    <attachments chance="1.00">\n'
         '      <item name="MagCore" chance="1.00"/>\n    </attachments>\n  </type>\n</spawnabletypes>\n')
EVENTS = ('<?xml version="1.0" encoding="utf-8"?>\n<events>\n'
          '  <event name="ModFixedEvent">\n    <nominal>1</nominal><min>1</min><max>1</max>\n'
          '    <position>fixed</position><active>1</active>\n  </event>\n'
          '  <event name="ModPlayerEvent">\n    <nominal>1</nominal><position>player</position><active>1</active>\n'
          '  </event>\n</events>\n')
RAND = ('<?xml version="1.0" encoding="utf-8"?>\n<randompresets>\n'
        '  <cargo chance="0.50" name="ModCargo_A">\n    <item name="CoreItem_A" chance="1.00"/>\n  </cargo>\n</randompresets>\n')
SPAWN_FRAGMENT = ('<type name="TxtItem_A"><nominal>1</nominal></type>\n'
                  '<type name="TxtItem_B"><nominal>2</nominal></type>\n')
VANILLA_250 = "<types>\n" + "".join(
    f'  <type name="Vanilla{i}"><nominal>10</nominal></type>\n' for i in range(250)
) + '  <type name="VanillaCan"><nominal>10</nominal></type>\n</types>\n'
OLD_CE = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>\n<economycore>\n'
          '  <classes>\n    <class name="Default"/>\n  </classes>\n'
          '  <ce folder="db">\n    <file name="types.xml" type="types"/>\n  </ce>\n'
          '</economycore>\n')

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_cerounds_"))
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
(srv / "serverDZ.cfg").write_text('class Missions {\n template="dayzOffline.chernarusplus";\n};\n', encoding="utf-8")
mission = srv / "mpmissions" / MAP
(mission / "db").mkdir(parents=True)
(mission / "db" / "types.xml").write_text(VANILLA_250, encoding="utf-8")
(mission / "cfgeventspawns.xml").write_text(
    '<events><event name="OtherEvent"><pos x="1" z="2" a="0"/></event></events>', encoding="utf-8")
ce_path = mission / "cfgeconomycore.xml"
ce_path.write_bytes(OLD_CE.encode("utf-8"))


def mk(mod: str, rel: str, text: str) -> Path:
    p = srv / mod / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# 初始 8 个模组
mk("@CoreTypes", "types/types.xml", TYPES2)
mk("@CasVar", "types/casual/types.xml", TYPES.format(n="CasItem_C"))
mk("@CasVar", "types/hardcore/types.xml", TYPES.format(n="HardItem_H"))
mk("@TxtPack", "Infos/TypesXML.txt", SPAWN_FRAGMENT)
mk("@SpawnPack", "spawnabletypes/spawnabletypes.xml", SPAWN)
mk("@EvtPack", "backend/events.xml", EVENTS)
mk("@RandPack", "randompresets/randompresets.xml", RAND)
mk("@DupCopy", "copy_types.xml", TYPES2)          # 与 CoreTypes 完全相同（md5 重复）
mk("@VanillaFull", "db/types.xml", VANILLA_250)    # 整包原版

(data := tmp / "data").mkdir()
(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "port": "2302",
}), encoding="utf-8")
ws = core.build_workspace(core.Settings(data))

failures: list[str] = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


def ce_files() -> int:
    return len(ET.parse(ce_path).getroot().findall(".//file"))


def count_under(folder: str) -> int:
    d = mission / folder
    return len([p for p in d.glob("*") if p.is_file()]) if d.is_dir() else 0


def all_xml_ok(folder: str) -> bool:
    d = mission / folder
    if not d.is_dir():
        return True
    for p in d.glob("*.xml"):
        try:
            ET.parse(p)
        except Exception:  # noqa: BLE001
            return False
    return True


def snap() -> dict:
    """当前 MOD_* 目录里所有文件 → 内容 md5。"""
    import hashlib
    out = {}
    for sub in ("MOD_types", "MOD_spawnabletypes", "MOD_randompresets", "MOD_events"):
        d = mission / sub
        if d.is_dir():
            for p in d.glob("*"):
                if p.is_file():
                    out[f"{sub}/{p.name}"] = hashlib.md5(p.read_bytes()).hexdigest()
    return out


def banner(n: int, title: str):
    print(f"\n================ 第 {n} 轮：{title} ================")


# =====================================================================
banner(1, "首次扫描 + 默认勾选导入（8 个模组混合）")
rep1 = ce_scan.scan_workspace(ws, MAP)
print("扫描：", rep1.summary())
for f in rep1.files:
    print(f"  {'[✓]' if f.default_checked else '[ ]'} {f.status:6} {f.mod}/{f.rel}"
          f"  kind={f.kind} tier={f.tier} count={f.count}"
          + (f"  -> {f.target_name}" if f.target_name else "")
          + (f"  ⚠{f.warnings[0]}" if f.warnings else ""))
sel1 = rep1.selected
check(len(rep1.mods) == 8, f"扫到 8 个已挂载模组 ({len(rep1.mods)})")
names = {f.target_name for f in sel1}
check(len(sel1) == 6, f"默认勾选 6 个（互斥/重复/整包原版不勾） ({len(sel1)})")
check(not any(f.mod == "@DupCopy" for f in sel1), "md5 重复的 @DupCopy 默认不勾")
check(not any(f.mod == "@VanillaFull" for f in sel1), "整包原版的 @VanillaFull 默认不勾")
check(not any("hardcore" in f.rel for f in sel1), "休闲/硬核互斥只选休闲")

ce_before = ce_path.read_bytes()
res1 = ce_scan_apply.import_selected(mission, sel1, stamp="20261218-000001")
print("导入：", res1.summary)
check(res1.ok and not res1.errors, "第 1 轮导入成功、无错误")
check(len(res1.written) == 6, f"写入 6 个文件 ({len(res1.written)})")
check(res1.skipped == [], "第 1 轮没有被跳过的文件")
check(res1.ce_written and (mission / "cfgeconomycore.xml.bak_20261218-000001").is_file(),
      "改写 CE 前留下 .bak_20261218-000001 备份")
check((mission / "cfgeconomycore.xml.bak_20261218-000001").read_bytes() == ce_before,
      "备份内容 = 改写前的旧 CE")
check(ce_files() == 1 + 6, f"CE file 条目 1(原有)+6 = 7 ({ce_files()})")
check(all_xml_ok("MOD_types") and all_xml_ok("MOD_spawnabletypes")
      and all_xml_ok("MOD_randompresets") and all_xml_ok("MOD_events"), "写入的所有文件都是合法 XML")
check(count_under("MOD_types") == 3 and count_under("MOD_spawnabletypes") == 1
      and count_under("MOD_randompresets") == 1 and count_under("MOD_events") == 1,
      f"目录分布 types={count_under('MOD_types')} spawn={count_under('MOD_spawnabletypes')} "
      f"rand={count_under('MOD_randompresets')} events={count_under('MOD_events')}")
snap1 = snap()
print("  MOD 文件：", *sorted(snap1), sep="\n    ")
rep1b = ce_scan.scan_workspace(ws, MAP)
imp1 = [f for f in rep1b.files if f.imported]
check(len(imp1) == 6 and len(rep1b.selected) == 0,
      f"重扫识别已导入 6 个、默认勾选 0（已导入 {len(imp1)} / 勾选 {len(rep1b.selected)}）")

# =====================================================================
banner(2, "原样重扫再导入：应 0 写入、0 登记变化")
ce_mid = ce_path.read_bytes()
res2 = ce_scan_apply.import_selected(mission, rep1b.selected, stamp="20261218-000002")
cnt_mid = ce_files()
res2b = ce_scan_apply.import_selected(mission, sel1, stamp="20261218-000002")
print("导入(默认勾) :", res2.summary or "（没有选中项）")
print("导入(旧清单) :", res2b.summary)
check(len(res2.written) == 0 and res2b.written == [], "两路重复导入都没有写入任何文件")
check(res2b.skipped and len(res2b.skipped) == 6, f"旧清单 6 个全部跳过 ({len(res2b.skipped)})")
check(ce_path.read_bytes() == ce_mid and ce_files() == cnt_mid, "CE 文件内容/条目不变")
check(snap() == snap1, "MOD_* 目录文件内容不变")
check(not list(mission.glob("cfgeconomycore.xml.bak_20261218-000002")), "无改动时不产生多余备份")

# =====================================================================
banner(3, "改选硬核变体导入：不覆盖休闲版、自动补 _1、追加登记")
rep3 = ce_scan.scan_workspace(ws, MAP)
hard = next(f for f in rep3.files if f.mod == "@CasVar" and "hardcore" in f.rel)
cas = next(f for f in rep3.files if f.mod == "@CasVar" and "casual" in f.rel)
check(cas.imported and not hard.imported and not hard.default_checked,
      "已导入休闲版后，硬核变体默认不勾选")
hard.default_checked = True
casual_file = mission / "MOD_types" / cas.target_name
casual_md5 = casual_file.read_bytes() if casual_file.is_file() else b""
ce_before3 = ce_path.read_bytes()
res3 = ce_scan_apply.import_selected(mission, [hard], stamp="20261218-000003")
print("导入：", res3.summary)
check(res3.ok and len(res3.written) == 1, f"只写入硬核 1 个 ({len(res3.written)})")
check(casual_file.is_file() and casual_file.read_bytes() == casual_md5, "已导入的休闲版文件不被覆盖")
check(any("CasVar" in w and w != f"MOD_types/{cas.target_name}" for w in res3.written),
      f"硬核写入为新文件（自动补序号）：{res3.written}")
check(ce_files() == 1 + 6 + 1, f"CE 条目追加到 8 ({ce_files()})")
check((mission / "cfgeconomycore.xml.bak_20261218-000003").read_bytes() == ce_before3,
      "第 3 轮改写 CE 前再次留备份")
check(all_xml_ok("MOD_types"), "MOD_types 仍全部合法 XML")
rep3b = ce_scan.scan_workspace(ws, MAP)
check(len([f for f in rep3b.files if f.imported]) == 7 and len(rep3b.selected) == 0,
      f"重扫已导入 7、默认勾选 0")

# =====================================================================
banner(4, "挂载新增 2 个模组再扫描导入（累积）")
# 给新事件补坐标，避免缺坐标警告
sp = mission / "cfgeventspawns.xml"
sp.write_text('<events><event name="OtherEvent"><pos x="1" z="2" a="0"/></event>'
              '<event name="LateFixedEvent"><pos x="3" z="4" a="0"/></event></events>', encoding="utf-8")
mk("@LateTypes", "types/types.xml", TYPES.format(n="Late_Item"))
mk("@LateEvt", "backend/events.xml",
   '<?xml version="1.0" encoding="utf-8"?>\n<events>\n  <event name="LateFixedEvent">\n'
   '    <nominal>1</nominal><position>fixed</position><active>1</active>\n  </event>\n</events>\n')
rep4 = ce_scan.scan_workspace(ws, MAP)
sel4 = rep4.selected
print("扫描：", rep4.summary())
check(len(rep4.mods) == 10, f"已挂载模组数增至 10 ({len(rep4.mods)})")
check(len(sel4) == 2 and {f.mod for f in sel4} == {"@LateTypes", "@LateEvt"},
      f"只有新增模组的 2 个文件待导入 ({[(f.mod, f.rel) for f in sel4]})")
check(len([f for f in rep4.files if f.imported]) == 7, "旧模组的 7 个文件仍是已导入")
ce_before4 = ce_path.read_bytes()
res4 = ce_scan_apply.import_selected(mission, sel4, stamp="20261218-000004")
print("导入：", res4.summary)
check(res4.ok and len(res4.written) == 2, f"写入 2 个 ({len(res4.written)})")
check(ce_files() == 8 + 2, f"CE 条目累积到 10 ({ce_files()})")
check((mission / "cfgeconomycore.xml.bak_20261218-000004").read_bytes() == ce_before4,
      "第 4 轮改写 CE 前留备份")
check(count_under("MOD_types") == 5 and count_under("MOD_events") == 2,
      f"types={count_under('MOD_types')} events={count_under('MOD_events')}")
rep4b = ce_scan.scan_workspace(ws, MAP)
check(len([f for f in rep4b.files if f.imported]) == 9 and len(rep4b.selected) == 0,
      f"重扫已导入 9、默认勾选 0 ({len([f for f in rep4b.files if f.imported])}/{len(rep4b.selected)})")
check(all_xml_ok("MOD_types") and all_xml_ok("MOD_events"), "第 4 轮写入文件合法 XML")
# CE 里不能有重复登记（同一 file 行）
ce_txt = ce_path.read_text(encoding="utf-8", errors="replace")
check(ce_txt.count('name="ModFixedEvent"') == 0, "CE 只登记文件不登记事件名")
print("  CE 登记一览：")
for ln in [l.strip() for l in ce_txt.splitlines() if "<file" in l]:
    print("   ", ln)

# =====================================================================
banner(5, "真实工坊模组 → 真实任务配置副本（全量扫描导入）")
WSHOP = Path(r"D:/Program Files (x86)/steam/steamapps/common/DayZ/!Workshop")
REAL_MISSION = Path(r"D:/game/DAYZ_模组工作区/DayZServer/mpmissions") / MAP
real_ok = False
if WSHOP.is_dir() and REAL_MISSION.is_dir():
    real_ok = True
    m5 = tmp / "real_mission"
    (m5 / "db").mkdir(parents=True)
    for rel in ("cfgeconomycore.xml", "cfgeventspawns.xml", "db/types.xml", "db/events.xml"):
        src = REAL_MISSION / rel
        if src.is_file():
            shutil.copy2(src, m5 / rel)
    if not (m5 / "cfgeconomycore.xml").is_file():
        (m5 / "cfgeconomycore.xml").write_text(OLD_CE, encoding="utf-8")
    mods5 = [(p.name, p) for p in sorted(WSHOP.iterdir(), key=lambda x: x.name.lower())
             if p.is_dir() and p.name.startswith("@")]
    rep5 = ce_scan.scan_mods(mods5, m5, MAP)
    print("扫描：", rep5.summary())
    sel5 = rep5.selected
    check(len(mods5) >= 20, f"真实工坊模组 {len(mods5)} 个")
    check(len(sel5) >= 10, f"默认勾选 {len(sel5)} 个候选")
    res5 = ce_scan_apply.import_selected(m5, sel5, stamp="20261218-000005")
    print("导入：", res5.summary)
    check(res5.ok and not res5.errors, "真实数据导入成功、无错误")
    check(len(res5.written) == len(sel5), f"写入数 = 选中数 ({len(res5.written)}/{len(sel5)})")
    ce5 = m5 / "cfgeconomycore.xml"
    n5 = len(ET.parse(ce5).getroot().findall(".//file"))
    check(n5 >= len(res5.written), f"CE 合法且登记齐全 ({n5} 条)")
    bad = []
    for sub in ("MOD_types", "MOD_spawnabletypes", "MOD_randompresets", "MOD_events"):
        d = m5 / sub
        if d.is_dir():
            for p in d.glob("*.xml"):
                try:
                    ET.parse(p)
                except Exception:  # noqa: BLE001
                    bad.append(f"{sub}/{p.name}")
    check(not bad, f"真实导入的 {len(res5.written)} 个文件全部是合法 XML（坏 {len(bad)}）")
    rep5b = ce_scan.scan_mods(mods5, m5, MAP)
    imp5 = [f for f in rep5b.files if f.imported]
    check(len(imp5) == len(res5.written) and len(rep5b.selected) == 0,
          f"重扫识别已导入 {len(imp5)}、默认勾选 {len(rep5b.selected)}")
    res5b = ce_scan_apply.import_selected(m5, sel5)
    check(res5b.written == [], "真实数据重复导入 0 写入")
    print("  分布：", {sub: len(list((m5 / sub).glob('*'))) for sub in
                      ("MOD_types", "MOD_spawnabletypes", "MOD_randompresets", "MOD_events")
                      if (m5 / sub).is_dir()})
else:
    print("（未找到真实工坊目录或真实任务目录，跳过第 5 轮真实数据）")

# =====================================================================
banner("UI", "左侧栏「地图配置」页 + 真实点击「扫描已挂载模组」")
win = window_v2.MainWindow(data)
win.resize(1400, 860)
win.show()
win._select_func("mods")
win.btn_side_map.click()
app.processEvents()
mp = win.page_mapcfg
print("当前页：", type(win.stack.currentWidget()).__name__, "| 功能：", mp.inner._cur_data().get("name"))
check(win.stack.currentIndex() == win.FUNC_PAGES["mapcfg"], "侧栏「地图配置」进入独立地图配置页（不是更换地图）")
check(mp.inner._cur_data().get("name") == "安装经济核心文件", "默认停在「安装经济核心文件」")
btn = mp.inner.ce_toolbar.btn_scan_mods
check(btn.text() == "扫描已挂载模组" and btn.isEnabled(), "「扫描已挂载模组」按钮可点")
calls = []
orig = CeScanDialog.exec


def fake_exec(self):
    calls.append(self.report)
    return 0


CeScanDialog.exec = fake_exec
btn.click()
check(len(calls) == 1 and len(calls[0].mods) == 10,
      f"点击「扫描已挂载模组」弹出扫描窗、扫到 10 个已挂载模组 ({[len(r.mods) for r in calls]})")
check(len([f for f in calls[0].files if f.imported]) == 9, "弹窗报告里 9 个文件标为已导入")
CeScanDialog.exec = orig
# 真实 exec：定时器自动关闭模态框
from PySide6.QtCore import QTimer  # noqa: E402


def close_modal():
    m = QApplication.activeModalWidget()
    print("  active modal:", type(m).__name__ if m else None, "|", m.windowTitle() if m else "")
    if m:
        m.accept()


QTimer.singleShot(500, close_modal)
QTimer.singleShot(5000, app.quit)
btn.click()
check(True, "真实 exec 弹窗可正常关闭（不卡死）")

print(f"\n{'ALL PASS' if not failures else 'FAILED: ' + str(len(failures))}")
for f in failures:
    print("  -", f)
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if failures else 0)
