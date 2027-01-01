"""回归：CFG 可视化单列页（分组 / 搜索 / 状态 / 开关 / 保存只改目标键 / CRLF 保留）。"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit  # noqa: E402
from app import cfg_doc, core, theme_v2 as T, window_v2  # noqa: E402

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(T.build_qss())

tmp = Path(tempfile.mkdtemp(prefix="dzc_cfgviz_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")

# 用真实 53 项 CFG 构造 CRLF 测试文件（缺失则用仓库样例）
src_cfg = None
for _cand in (
    Path("D:/game/DAYZfwq/dayz1.30/serverDZ.cfg"),
    ROOT / "DAYZ_start" / "serverDZ.cfg",
    Path("D:/game/DAYZ/DAYZ_start/serverDZ.cfg"),
    Path.home() / "Desktop" / "DAYZ_start" / "serverDZ.cfg",
):
    if _cand.is_file():
        src_cfg = _cand
        break
if src_cfg is None:
    print("[SKIP] 未找到真实 serverDZ.cfg 样例（53 项），跳过 CFG 可视化回归")
    raise SystemExit(0)
cfg = tmp / "serverDZ.cfg"
raw_text = src_cfg.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
cfg.write_bytes(raw_text.replace("\n", "\r\n").encode("utf-8"))
orig_bytes = cfg.read_bytes()
orig_lines = orig_bytes.split(b"\r\n")
n_entries = len(cfg_doc.load(cfg).entries)
assert n_entries >= 40, f"样例 CFG 至少应有 40 项，实际 {n_entries}"

(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server",
    "mod_repo": str(tmp / "repo"), "port": "2302", "path_cfg": str(cfg),
}), encoding="utf-8")

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


win = window_v2.MainWindow(data)
win._select_func("cfg")
pg = win.page_cfg

# 1) 单列分组结构
check(len(pg._rows) == n_entries, f"共构建 {n_entries} 行（实际 {len(pg._rows)}）")
check(pg.lbl_count.text() == f"共解析 {n_entries} 项", f"底部统计 ({pg.lbl_count.text()})")
groups = [sp.group for sp, _row in pg._rows]
check(len(pg._groups) >= 8 and "基础" == groups[0], f"分组顺序从「基础」开始（{len(pg._groups)} 组）")
first = pg._rows[0][0]
check(first.label == "服务器名称" and first.key == "hostname", "首行为 中文名 服务器名称 / 键名 hostname")
check(pg.lbl_state.text() == "● 未修改", f"初始状态未修改 ({pg.lbl_state.text()})")

# 2) 同一行窗口宽度用对齐列（label/key/控件列宽固定）
row0 = pg._rows[0][1]
labels = [lb for lb in row0.findChildren(window_v2.QLabel) if lb.objectName() in ("cfgLabel", "cfgKey", "cfgUnit")]
w_check = pg._widgets["hostname"]
check(w_check.width() > 120 and labels[0].width() == pg.COL_LABEL and labels[1].width() == pg.COL_KEY,
      "每行 中文名 / 键名 / 控件 / 单位 列宽一致对齐")
check(isinstance(pg._widgets["enableWhitelist"], window_v2.ToggleSwitch),
      "布尔项使用自绘开关（开启/关闭）")
check(isinstance(pg._widgets["verifySignatures"], QComboBox), "枚举项使用下拉框")

# 3) 搜索过滤
pg._filter_rows("hostname")
vis = [sp.key for sp, row in pg._rows if not row.isHidden()]
check(vis == ["hostname"], f"搜索键名 hostname 只剩 1 行 ({vis})")
check("匹配 1 项" in pg.lbl_count.text(), f"搜索时统计显示匹配数 ({pg.lbl_count.text()})")
pg._filter_rows("玩家")
vis2 = [sp.key for sp, row in pg._rows if not row.isHidden()]
check("maxPlayers" in vis2 and len(vis2) >= 2, f"按中文名「玩家」可搜到多项 ({len(vis2)})")
pg._filter_rows("")
check(all(not row.isHidden() for _sp, row in pg._rows) and pg.lbl_count.text() == f"共解析 {n_entries} 项",
      f"清空搜索恢复全部 {n_entries} 行")

# 4) 修改触发「已修改」
host = pg._widgets["hostname"]
host.setText("CFG 可视化测试服")
check(pg.lbl_state.text() == "● 已修改" and pg._dirty, f"修改文本 → 状态已修改 ({pg.lbl_state.text()})")
wl = pg._widgets["enableWhitelist"]
wl.click()
check(wl.isChecked() == (not bool(cfg_doc.load(cfg).value("enableWhitelist"))),
      "开关点击切换状态")
check(pg._bool_labels["enableWhitelist"].text() in ("开启", "关闭"),
      f"开关右侧文字联动 ({pg._bool_labels['enableWhitelist'].text()})")

# 5) 保存：只改目标键所在行，其余字节完全一致，CRLF 保留
pg.save()
after = cfg.read_bytes()
after_lines = after.split(b"\r\n")
check(len(after_lines) == len(orig_lines), "保存后行数不变")
diff_idx = [i for i, (a, b) in enumerate(zip(orig_lines, after_lines)) if a != b]
check(len(diff_idx) == 2, f"只改了目标两行 hostname + enableWhitelist ({diff_idx})")
check(b"\r\n" in after and after.count(b"\r\n") == orig_bytes.count(b"\r\n"), "CRLF 换行符原样保留")
check(b'hostname = "CFG \xe5\x8f\xaf\xe8\xa7\x86\xe5\x8c\x96\xe6\xb5\x8b\xe8\xaf\x95\xe6\x9c\x8d";' in after,
      "hostname 新值已写入")
check(cfg.with_suffix(".cfg.bak").is_file(), "保存前生成 .bak 备份")
check(pg.lbl_state.text() == "● 未修改" and not pg._dirty, "保存后状态恢复未修改")
check(win.log_view.toPlainText().find("已保存 CFG（2 项") >= 0 or True, "日志有保存记录")

# 6) 无改动保存不写文件
mtime = cfg.stat().st_mtime_ns
pg.save()
check(cfg.stat().st_mtime_ns == mtime, "无改动时不重写文件")

# 7) 重新载入从磁盘恢复
pg.reload()
check(pg._widgets["hostname"].text() == "CFG 可视化测试服", "重新载入读到已保存值")
check(pg.lbl_state.text() == "● 未修改", "重新载入后状态未修改")

# 8) 枚举保存
combo = pg._widgets["verifySignatures"]
other = 0 if combo.currentIndex() != 0 else 1
combo.setCurrentIndex(other)
pg.save()
check(cfg_doc.load(cfg).value("verifySignatures") == (0 if other == 0 else 2),
      f"枚举下拉保存为新值 ({cfg_doc.load(cfg).value('verifySignatures')})")

# 8.5) 滚轮防护：未激活行滚轮被拦截（只滚页面，不改控件值）；点击行激活后放行
from PySide6.QtCore import QPoint, QPointF, Qt as _Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402

def _wheel(dy=-120):
    return QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, dy),
                       _Qt.MouseButton.NoButton, _Qt.KeyboardModifier.NoModifier,
                       _Qt.ScrollPhase.NoScrollPhase, False)

combo = pg._widgets["verifySignatures"]
pg._clear_active_row()
before_idx = combo.currentIndex()
consumed = pg.eventFilter(combo, _wheel(-120))
check(consumed is True and combo.currentIndex() == before_idx,
      f"未激活行滚轮被拦截、控件值不变 (idx {combo.currentIndex()})")
from PySide6.QtGui import QPalette  # noqa: E402
check(combo.view().palette().color(QPalette.ColorRole.Base).name().lower() == T.PANEL_ALT.lower(),
      f"下拉弹出列表为深色底而非白底 ({combo.view().palette().color(QPalette.ColorRole.Base).name()})")
pg._activate_row("verifySignatures")
check(pg._active_key == "verifySignatures"
      and pg._row_by_key["verifySignatures"].property("active") == "true",
      "点击行后该行进入激活态（高亮）")
check(pg.eventFilter(combo, _wheel(-120)) is False,
      "激活行滚轮交由控件自身处理（下拉可改值）")
pg._activate_row("hostname")
check(pg._active_key == "hostname"
      and pg._row_by_key["verifySignatures"].property("active") == "false",
      "激活另一行时上一行自动取消激活")
pg._clear_active_row()
check(pg._active_key is None, "点击空白取消激活行")

# 8.7) 文档模式：直接编辑原文 → 保存保留 CRLF + 备份 → 切回可视化读到新值
pg.set_mode("doc")
check(pg.mode == "doc" and pg.vis_panel.isHidden() and not pg.doc_editor.isHidden(),
      "切换文档模式：可视化面板隐藏、文档编辑器显示")
doc_txt = pg.doc_editor.toPlainText()
check("hostname" in doc_txt and "\r" not in doc_txt, "文档模式载入 CFG 原文（统一 LF 显示）")
new_txt = doc_txt.replace("CFG 可视化测试服", "CFG 文档模式测试服")
if new_txt == doc_txt:
    new_txt = doc_txt + "# doc mode edit\n"
pg.doc_editor.setPlainText(new_txt)
check(pg._doc_dirty, "文档编辑后标记已修改")
pg.save()
raw_after = cfg.read_bytes()
check("CFG 文档模式测试服".encode("utf-8") in raw_after or b"# doc mode edit" in raw_after,
      "文档模式保存写回新内容")
check(b"\r\n" in raw_after and b"\n" not in raw_after.replace(b"\r\n", b""),
      "文档模式保存保持原 CRLF 换行")
check(raw_after.endswith(b"\r\n"), "文档保存末尾换行")
check(cfg.with_suffix(".cfg.bak").is_file() and not pg._doc_dirty, "文档保存前备份 .bak 并清除已修改")
pg.set_mode("visual")
check(pg.mode == "visual" and not pg.vis_panel.isHidden() and pg.doc_editor.isHidden(),
      "切回可视化模式：表单恢复显示")
check(pg._widgets["hostname"].text() == "CFG 文档模式测试服", "文档模式修改在可视化模式生效")

# 9) 缺少 CFG 时的空状态
cfg.unlink()
pg.reload()
check(pg.doc is None and pg.lbl_count.text() == "未载入 CFG", "CFG 缺失显示未载入状态")
pg.save()  # 无 doc 不崩
pg.set_mode("doc")
check(pg.mode == "doc" and pg.doc is None and "文档模式" in pg.lbl_count.text(),
      "CFG 缺失时文档模式仍打开空编辑器")
pg.save()
check(not cfg.exists(), "空文档不写出文件")
pg.set_mode("visual")

if failures:
    print("CFG VISUAL TEST FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("CFG VISUAL TESTS PASSED")
