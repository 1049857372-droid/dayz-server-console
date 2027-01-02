"""回归：模组管理页改版 —— 仅服务端右键合并 / 备注栏 / 右键新增删除 / 自定义模组源设置。"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from app import core, window_v2

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_mods_ui_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
(srv / "serverDZ.cfg").write_text(
    'hostname = "t";\nclass Missions {\n    template="dayzOffline.chernarusplus";\n};\n',
    encoding="utf-8",
)
(srv / "mpmissions" / "dayzOffline.chernarusplus" / "db").mkdir(parents=True)
repo = tmp / "repo"; repo.mkdir()
for m in ("@A", "@B", "@S"):
    (repo / m / "addons").mkdir(parents=True)
custom = tmp / "自定义模组"; custom.mkdir()
(custom / "@BM_CAJAN" / "addons").mkdir(parents=True)
work = tmp / "work"

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


(data / "console_v2.json").write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "internal", "mod_repo": str(repo),
    "mod_repo_custom": str(custom), "port": "2302", "work_dir": str(work),
    "active_preset": "预设甲",
}), encoding="utf-8")
store = core.PresetStore(data)
store.upsert("预设甲", ["@A", "@B"], [])
store.upsert("预设乙", ["@B"], ["@S"])

win = window_v2.MainWindow(data)
win._refresh()
win._refresh_preset()

# 1) 首次设置向导：有「自定义模组源（选填）」输入框，默认空也能通过
wiz = window_v2.ModeWizard(core.Settings(data), win)
check(hasattr(wiz, "ed_repo_custom") and hasattr(wiz, "lbl_repo_custom_found"),
      "首次设置向导有自定义模组源输入框与提示标签")
wiz.ed_repo_custom.setText(str(custom))
wiz._check_repo_custom()
check("自定义模组源" in wiz.lbl_repo_custom_found.text() and "1 个 @ 模组" in wiz.lbl_repo_custom_found.text(),
      f"自定义模组源填写后显示识别结果 ({wiz.lbl_repo_custom_found.text()})")
wiz.ed_repo_custom.setText("")
wiz._check_repo_custom()
check("选填" in wiz.lbl_repo_custom_found.text(), "自定义模组源留空也可以（提示选填）")
wiz.deleteLater()
check("mod_repo_custom" in core.Settings.defaults(), "设置默认项含 mod_repo_custom")
check(core.Settings(data).get("mod_repo_custom") == str(custom), "设置已保存自定义模组源")

# 2) 界面结构：服务端模组面板已删、下一步提示框已删、模组页右侧是预设
check(not hasattr(win, "list_server"), "服务端模组面板已删除（无 list_server）")
check(not hasattr(win, "guide") and not hasattr(win, "guide_sub"), "左下「下一步」提示框已删除")
check(hasattr(win, "list_preset") and hasattr(win, "list_presets"), "模组表与预设表都在")
check(win.repos == [repo, custom] and win.repo_custom == custom,
      f"主模组源 + 自定义模组源都生效 ({win.repos})")

# 3) 模组表：每行是「模组名 + 备注输入框」；仅服务端显示（仅服务端）且变色
items = [win.list_preset.item(i) for i in range(win.list_preset.count())]
check([it.text() for it in items] == ["@A", "@B"], f"预设甲模组表 2 行 ({[it.text() for it in items]})")
row0 = win.list_preset.itemWidget(items[0])
check(row0 is not None and hasattr(row0, "note_edit") and hasattr(row0, "name_label"),
      "模组行带备注输入框（modNoteEdit）")
win._on_preset_clicked(win.list_presets.item(0))
win._refresh_preset()
# 切到预设乙（@B + 仅服务端 @S）
for i in range(win.list_presets.count()):
    it = win.list_presets.item(i)
    if it.data(Qt.ItemDataRole.UserRole) == "预设乙":
        win._on_preset_clicked(it)
        break
win._refresh_preset()
texts = [win.list_preset.item(i).text() for i in range(win.list_preset.count())]
check(texts == ["@B", "@S（仅服务端）"], f"仅服务端模组带括号标注 ({texts})")

# 3.1) 模组页为主：点击切换预设 → 地图的当前绑定预设自动跟着换（未绑定过的自动绑定）
_ss = win.snap_store
_mname = "dayzOffline.chernarusplus"
check(_ss.active_preset(_mname) == "预设乙" and _ss.has_preset(_mname, "预设乙"),
      f"切换预设自动更换地图当前绑定预设 ({_ss.active_preset(_mname)})")
check(win._bind_map_to_preset("预设乙") is False, "已是地图当前档的预设不重复写盘")
for i in range(win.list_presets.count()):
    it = win.list_presets.item(i)
    if it.data(Qt.ItemDataRole.UserRole) == "预设甲":
        win._on_preset_clicked(it, bind_map=False)
        break
check(_ss.active_preset(_mname) == "预设乙", "右键选中（不触发切换绑定）不会改动地图绑定预设")
for i in range(win.list_presets.count()):
    it = win.list_presets.item(i)
    if it.data(Qt.ItemDataRole.UserRole) == "预设甲":
        win._on_preset_clicked(it)
        break
check(_ss.active_preset(_mname) == "预设甲", f"切到 预设甲 → 地图当前绑定预设更换为 预设甲 ({_ss.active_preset(_mname)})")
for i in range(win.list_presets.count()):
    it = win.list_presets.item(i)
    if it.data(Qt.ItemDataRole.UserRole) == "预设乙":
        win._on_preset_clicked(it)
        break
check(_ss.active_preset(_mname) == "预设乙" and win._selected_preset_name() == "预设乙",
      "切回 预设乙 → 地图当前绑定预设同步为 预设乙")
it_s = win.list_preset.item(1)
from app import theme_v2 as T
check(it_s.foreground().color().name().lower() == T.INFO.lower(), "仅服务端行颜色用 INFO 强调色")
row_s = win.list_preset.itemWidget(it_s)
check(row_s.name_label.objectName() == "modNameServer", "仅服务端模组名标签用 modNameServer 样式")

# 4) 右键切换「仅服务端」→ 同步写回预设（presets_v2.json）
win._toggle_server_only("@B")
p_b = core.PresetStore(data).get("预设乙")
check("@B" in p_b.normalized_server_mods() and "@B" not in p_b.normalized_mods(),
      f"右键设为仅服务端已同步预设 ({p_b.normalized_mods()} / {p_b.normalized_server_mods()})")
check(win.list_preset.item(1).text() == "@B（仅服务端）", "设为仅服务端后列表标注更新")
win._toggle_server_only("@B")
p_b = core.PresetStore(data).get("预设乙")
check("@B" in p_b.normalized_mods() and "@B" not in p_b.normalized_server_mods(),
      "再次切换取消仅服务端并同步预设")

# 5) 右键删除模组 → 同步写回预设
win._remove_mod_from_preset("@B")
p_b = core.PresetStore(data).get("预设乙")
check(p_b.normalized_mods() == [] and p_b.normalized_server_mods() == ["@S"],
      f"删除模组同步预设 ({p_b.normalized_mods()} / {p_b.normalized_server_mods()})")
check([win.list_preset.item(i).text() for i in range(win.list_preset.count())] == ["@S（仅服务端）"],
      "删除后列表只剩仅服务端模组")

# 6) 备注：双击才进入编辑（平时只读）→ 无右键菜单（右键吞掉）→ 键盘复制/粘贴/退格 → 保存到 mod_notes.json
row = win.list_preset.itemWidget(win.list_preset.item(0))
ed0 = row.note_edit
check(isinstance(ed0, window_v2.ModNoteEdit) and ed0.isReadOnly() and not ed0.is_editing(),
      "备注框默认只读（单击不进入编辑）")
from PySide6.QtCore import QEvent, QPoint, QPointF
from PySide6.QtGui import QContextMenuEvent, QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
_md = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(4, 4), QPointF(4, 4),
                  Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
ed0.mouseDoubleClickEvent(_md)
check(ed0.is_editing() and not ed0.isReadOnly(), "双击备注框进入可编辑状态")
check(not hasattr(ed0, "build_context_menu"), "备注框不再提供右键菜单")
_cme = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4))
ed0.contextMenuEvent(_cme)
check(_cme.isAccepted() and ed0.is_editing() and not ed0.isReadOnly(),
      "右键被吞掉（不弹菜单、不退出编辑）")
# 键盘操作：Ctrl+C 复制、Ctrl+V 粘贴、退格删除
QApplication.clipboard().setText("")
ed0.setText("备注ABC")
ed0.selectAll()
QTest.keyClick(ed0, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
check(QApplication.clipboard().text() == "备注ABC", "Ctrl+C 复制备注文本")
ed0.setText("")
QTest.keyClick(ed0, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
check(ed0.text() == "备注ABC", "Ctrl+V 粘贴到备注框")
QTest.keyClick(ed0, Qt.Key.Key_Backspace)
check(ed0.text() == "备注AB", f"退格删除一个字符 ({ed0.text()!r})")
ed0.setText("临时内容")
ed0.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
check((not ed0.is_editing()) and ed0.isReadOnly() and ed0.text() == "",
      "按 Esc 退出编辑并还原原备注")
_md2 = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(4, 4), QPointF(4, 4),
                   Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
ed0.mouseDoubleClickEvent(_md2)
ed0.setText("只给服务端用的测试模组")
win._save_mod_note("@S", ed0)
check(core.ModNoteStore(data).get("@S") == "只给服务端用的测试模组", "备注写入 mod_notes.json")
win._refresh_preset()
row2 = win.list_preset.itemWidget(win.list_preset.item(0))
check(row2.note_edit.text() == "只给服务端用的测试模组", "刷新后备注仍在输入框里")

# 7) 「添加模组」/ 空白处右键「新增模组」：直接弹系统文件夹选择框，只接受模组源 / 自定义模组源里的路径
check(not hasattr(window_v2, "AddModsDialog"),
      "新增模组不再弹自绘勾选对话框（直接用系统文件夹选择框）")
check(win._mod_source_of(custom / "@BM_CAJAN") == custom, "自定义模组源里的文件夹判定为源内")
check(win._mod_source_of(repo / "@A") == repo, "主模组源里的文件夹判定为源内")
outside = tmp / "源外模组" / "@Out"; outside.mkdir(parents=True)
check(win._mod_source_of(outside) is None, "源外文件夹判定为不在模组源（会弹窗提醒）")
not_at = repo / "NotAtFolder"; not_at.mkdir()
_orig_getdir = window_v2.QFileDialog.getExistingDirectory
_orig_warn = window_v2.QMessageBox.warning
_orig_info = window_v2.QMessageBox.information
_warns, _infos = [], []
window_v2.QMessageBox.warning = staticmethod(lambda *a, **k: _warns.append(str(a[1])))
window_v2.QMessageBox.information = staticmethod(lambda *a, **k: _infos.append(str(a[1])))
try:
    window_v2.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(outside))
    win._add_mods_dialog()
    check(bool(_warns) and _warns[-1] == "不在模组源里", f"选源外文件夹被拒绝并弹窗 ({_warns})")
    window_v2.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(not_at))
    win._add_mods_dialog()
    check(_warns[-1] == "不是 @ 模组文件夹", f"选非 @ 文件夹被拒绝 ({_warns})")
    window_v2.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(custom / "@BM_CAJAN"))
    win._add_mods_dialog()
    p_b = win.store.get("预设乙")
    check("@BM_CAJAN" in p_b.normalized_mods(),
          f"文件夹选择框选中 @BM_CAJAN 直接加入预设 ({p_b.normalized_mods()})")
    win._add_mods_dialog()
    check(bool(_infos) and _infos[-1] == "已在预设里", f"已在预设里的模组再次添加弹提示 ({_infos})")
    before = list(win.store.get("预设乙").normalized_mods())
    window_v2.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
    win._add_mods_dialog()
    check(win.store.get("预设乙").normalized_mods() == before, "取消文件夹选择不写入预设")
finally:
    window_v2.QFileDialog.getExistingDirectory = _orig_getdir
    window_v2.QMessageBox.warning = _orig_warn
    window_v2.QMessageBox.information = _orig_info

# 新增接口本身（文件选择框由人点，这里再直接验证同步逻辑）
win._add_mods_to_current(["@BM_CAJAN"])
p_b = core.PresetStore(data).get("预设乙")
check("@BM_CAJAN" in p_b.normalized_mods(), "新增模组同步写回预设")
check("@BM_CAJAN（仅服务端）" not in [win.list_preset.item(i).text() for i in range(win.list_preset.count())],
      "新增的客户端模组不带仅服务端标注")

# 8) 创建链接：客户端进 A_Mods，仅服务端进 A_ServerMods
win._link_preset()
for _ in range(240):
    app.processEvents()
    if win._linked_preset_name() == "预设乙":
        break
    time.sleep(0.05)
check(win._linked_preset_name() == "预设乙", f"创建链接完成 ({win._linked_preset_name()})")
mods_dir = win.ws.mods_dir
smods_dir = win.ws.server_mods_dir
check(set(core.links_in(mods_dir)) == {"@BM_CAJAN"}, f"客户端模组目录 ({sorted(core.links_in(mods_dir))})")
check(set(core.links_in(smods_dir)) == {"@S"}, f"服务端模组目录只放仅服务端 ({sorted(core.links_in(smods_dir))})")
check(not hasattr(win, "_add_server_mods"), "旧的服务端模组手动链接入口已移除")

# 9) 预设栏改版：去掉添加/删除按钮，改为右键菜单 + Shift/Ctrl 多选 + 双击空白添加
from PySide6.QtCore import QPointF, QEvent, QItemSelectionModel
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QAbstractItemView

check(not hasattr(win, "btn_del_preset"), "预设栏底部「删除预设」按钮已移除")
check(win.list_presets.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection,
      "预设表支持 Shift 连选 / Ctrl 多选")
check(win.list_presets.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
      and hasattr(win, "_on_preset_context_menu"), "预设表为右键菜单操作")
check(win._preset_viewport is win.list_presets.viewport(), "已监听预设表空白区域双击")

# 多选：加入「预设丙」后选中两项 → _selected_preset_names 返回两个
win.store.upsert("预设丙", ["@A"], [])
win._build_preset_items()
row_of = {}
for i in range(win.list_presets.count()):
    it = win.list_presets.item(i)
    nm = it.data(Qt.ItemDataRole.UserRole)
    if nm:
        row_of[str(nm)] = it
win.list_presets.clearSelection()
row_of["预设乙"].setSelected(True)
row_of["预设丙"].setSelected(True)
check(win._selected_preset_names() == ["预设乙", "预设丙"],
      f"多选后能取到所选预设名 ({win._selected_preset_names()})")

# 双击空白处 → 触发添加预设（用桩替代文件对话框）
called = []
orig_add = win._add_preset
win._add_preset = lambda: called.append("add")
vp = win._preset_viewport
blank = QPointF(4, max(4, vp.height() - 4))
check(win.list_presets.itemAt(blank.toPoint()) is None, "所选位置是预设表空白处")
ev = QMouseEvent(QEvent.Type.MouseButtonDblClick, blank, blank, Qt.MouseButton.LeftButton,
                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
win.eventFilter(vp, ev)
win._add_preset = orig_add
check(called == ["add"], "双击预设表空白处触发添加预设")

# 右键批量删除：确认后删除所有所选预设，激活预设切到剩余第一个
orig_q = window_v2.QMessageBox.question
window_v2.QMessageBox.question = staticmethod(lambda *a, **k: window_v2.QMessageBox.StandardButton.Yes)
try:
    win._delete_presets(["预设乙", "预设丙"])
finally:
    window_v2.QMessageBox.question = orig_q
left = win.store.names()
check("预设乙" not in left and "预设丙" not in left and "预设甲" in left,
      f"右键删除所选预设生效 ({left})")
check(win._selected_preset_name() == "预设甲",
      f"删除激活预设后自动切到剩余第一个 ({win._selected_preset_name()})")

# 10) 模组表：Shift/Ctrl 多选 + 批量编辑/删除 + Delete 快捷键 + 「添加模组」按钮在「创建链接」前
win.show()
win._select_func("mods")
for _ in range(10):
    app.processEvents()
check(win.list_preset.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection,
      "模组表支持 Shift 连选 / Ctrl 多选")
check(hasattr(win, "btn_add_mod") and win.btn_add_mod.text() == "添加模组",
      "底部按钮栏新增「添加模组」")
_p_add = win.btn_add_mod.mapTo(win, QPoint(0, 0))
_p_link = win.btn_link.mapTo(win, QPoint(0, 0))
check(_p_add.x() < _p_link.x(), f"「添加模组」位于「创建链接」左侧 ({_p_add.x()} < {_p_link.x()})")
_clicked = []
_orig_dlg = win._add_mods_dialog
win._add_mods_dialog = lambda: _clicked.append("add")
try:
    win.btn_add_mod.click()
finally:
    win._add_mods_dialog = _orig_dlg
check(_clicked == ["add"], "点「添加模组」调起新增模组入口（系统文件夹选择框）")

# 当前激活预设甲（@A、@B）
win._refresh_preset()
check([win.list_preset.item(i).text() for i in range(win.list_preset.count())] == ["@A", "@B"],
      "预设甲含 @A / @B 两行")

# 真实鼠标点击（发到模组表 viewport，与鼠标实际落点一致）：
# 点模组名选区选中；点只读备注框区域也选中（备注框与名称标签鼠标穿透）；Shift 点击连选
vp_mod = win.list_preset.viewport()
win.list_preset.clearSelection()
row0 = win.list_preset.itemWidget(win.list_preset.item(0))
lbl0 = row0.name_label
_p_lbl0 = lbl0.mapTo(vp_mod, QPoint(lbl0.width() // 2, lbl0.height() // 2))
QTest.mouseClick(vp_mod, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _p_lbl0)
for _ in range(5):
    app.processEvents()
check(win.list_preset.item(0).isSelected(), "点击模组名区域可选中该行")
row1 = win.list_preset.itemWidget(win.list_preset.item(1))
ed1 = row1.note_edit
_p_ed1 = ed1.mapTo(vp_mod, QPoint(ed1.width() // 2, ed1.height() // 2))
QTest.mouseClick(vp_mod, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _p_ed1)
for _ in range(5):
    app.processEvents()
check(win.list_preset.item(1).isSelected() and not win.list_preset.item(0).isSelected(),
      "点击只读备注框区域也能选中该行（鼠标事件穿透到列表）")
check(lbl0.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
      and ed1.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents),
      "只读备注框与模组名标签鼠标穿透")
QTest.mouseClick(vp_mod, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, _p_lbl0)
for _ in range(5):
    app.processEvents()
check([m for m, _ in win._selected_mod_items()] == ["@A", "@B"],
      f"Shift 点击连选两行 ({win._selected_mod_items()})")
# 双击备注框区域 → 进入编辑；Esc 退出后恢复穿透
QTest.mouseDClick(vp_mod, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _p_ed1)
for _ in range(5):
    app.processEvents()
check(ed1.is_editing() and not ed1.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents),
      "双击备注框区域进入编辑状态")
ed1.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
check((not ed1.is_editing()) and ed1.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents),
      "Esc 退出编辑后恢复只读并鼠标穿透")

# 批量设为仅服务端 → 一次写回预设，刷新后保持多选
win._set_mods_server_only(["@A", "@B"], True)
p_a = win.store.get("预设甲")
check(set(p_a.normalized_server_mods()) == {"@A", "@B"} and p_a.normalized_mods() == [],
      f"批量设为仅服务端同步预设 ({p_a.normalized_mods()} / {p_a.normalized_server_mods()})")
check(win._selected_mod_items() == [("@A", True), ("@B", True)],
      f"批量操作后仍保持多选 ({win._selected_mod_items()})")
# 批量取消仅服务端
win._set_mods_server_only(["@A", "@B"], False)
p_a = win.store.get("预设甲")
check(set(p_a.normalized_mods()) == {"@A", "@B"} and p_a.normalized_server_mods() == [],
      f"批量取消仅服务端同步预设 ({p_a.normalized_mods()} / {p_a.normalized_server_mods()})")

# 批量编辑备注（统一写入同一条）
_orig_get = window_v2.QInputDialog.getText
window_v2.QInputDialog.getText = staticmethod(lambda *a, **k: ("批量备注内容", True))
try:
    win._edit_mods_note(["@A", "@B"])
finally:
    window_v2.QInputDialog.getText = _orig_get
check(win.mod_notes.get("@A") == "批量备注内容" and win.mod_notes.get("@B") == "批量备注内容",
      "批量编辑备注写入所选模组")
check([win.list_preset.itemWidget(win.list_preset.item(i)).note_edit.text() for i in range(2)]
      == ["批量备注内容", "批量备注内容"], "批量编辑后备注框同步显示")
check([m for m, _ in win._selected_mod_items()] == ["@A", "@B"], "批量编辑后备注多选保持")

# 批量删除（确认后一次删除全部所选）
_orig_q2 = window_v2.QMessageBox.question
window_v2.QMessageBox.question = staticmethod(lambda *a, **k: window_v2.QMessageBox.StandardButton.Yes)
try:
    win._remove_mods_from_preset(["@A", "@B"])
finally:
    window_v2.QMessageBox.question = _orig_q2
p_a = win.store.get("预设甲")
check(p_a.normalized_mods() == [] and p_a.normalized_server_mods() == [],
      "批量删除模组同步预设")
check(win.list_preset.item(0).data(Qt.ItemDataRole.UserRole) is None, "删空后显示占位行")

# Delete 键删除所选（键盘批量删除）
win._add_mods_to_current(["@A", "@B"])
win._refresh_preset()
win.list_preset.clearSelection()
win.list_preset.item(0).setSelected(True)
win.list_preset.item(1).setSelected(True)
window_v2.QMessageBox.question = staticmethod(lambda *a, **k: window_v2.QMessageBox.StandardButton.Yes)
try:
    QTest.keyClick(win.list_preset, Qt.Key.Key_Delete)
finally:
    window_v2.QMessageBox.question = _orig_q2
p_a = win.store.get("预设甲")
check(p_a.normalized_mods() == [] and p_a.normalized_server_mods() == [],
      f"选中后按 Delete 键批量删除模组 ({p_a.normalized_mods()} / {p_a.normalized_server_mods()})")

# 电源按钮：启动/关闭合并为一颗，随运行状态切换文案、图标、配色与键帽
check(hasattr(win, "btn_power") and not hasattr(win, "btn_start") and not hasattr(win, "btn_stop"),
      "左栏只有一颗电源按钮（btn_power），启动/关闭二合一")
pb = win.btn_power
_orig_pids = core.running_pids
_orig_stop = win._stop
_orig_start = win._start
try:
    core.running_pids = lambda: []
    win._status_tick()
    check((pb.text(), pb.glyph, pb.variant, pb.hint) == ("启动服务器", "play", "primary", "Enter"),
          f"未运行时按钮为「启动服务器」+ Enter 键帽 ({pb.text()}/{pb.glyph}/{pb.variant}/{pb.hint})")
    check(pb.toolTip() == "启动服务器（Enter）", f"未运行时按钮提示 ({pb.toolTip()})")
    core.running_pids = lambda: [4321]
    win._status_tick()
    check((pb.text(), pb.glyph, pb.variant, pb.hint) == ("关闭服务器", "stop", "danger", ""),
          f"运行中按钮切换为「关闭服务器」({pb.text()}/{pb.glyph}/{pb.variant}/{pb.hint})")
    check(pb.toolTip() == "关闭服务器", f"运行中按钮提示为关闭服务器 ({pb.toolTip()})")
    calls = []
    win._stop = lambda: calls.append("stop")
    win._start = lambda: calls.append("start")
    pb.click()
    core.running_pids = lambda: []
    win._status_tick()
    pb.click()
    check(calls == ["stop", "start"], f"同一按钮运行中点击走关闭、停止后点击走启动 ({calls})")
finally:
    win._stop, win._start = _orig_stop, _orig_start
    core.running_pids = _orig_pids
    win._status_tick()
check((pb.text(), pb.glyph, pb.variant, pb.hint) == ("启动服务器", "play", "primary", "Enter"),
      "测试后按钮恢复未运行形态")

if failures:
    print("MODS UI TEST FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("MODS UI TESTS PASSED")
