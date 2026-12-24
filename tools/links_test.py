"""回归：友情链接（顶栏「友情链接」页：内置不可删 + 自定义可增删改 / 底栏加号已删除 / 赞赏弹窗）。"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402
from app import core, window_v2  # noqa: E402

app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="dzc_links_"))
data = tmp / "data"; data.mkdir()
srv = tmp / "DayZServer"; srv.mkdir()
(srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
(data / core.SETTINGS_JSON).write_text(json.dumps({
    "server_root": str(srv), "workspace_mode": "server", "mod_repo": str(tmp / "repo"), "port": "2302",
}), encoding="utf-8")

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


# 1) LinkStore：内置链接写死不可删改；自定义链接存 data/links_v2.json 可增删改
ls = core.LinkStore(data)
names = [l.name for l in ls.items()]
check(names == ["B站主页", "请喝咖啡"], f"内置两项 B站主页 + 请喝咖啡 ({names})")
check(all(l.builtin for l in ls.items()), "内置链接 builtin=True")
check(ls.get("B站主页").url == core.BILIBILI_URL,
      f"B站主页内置固定网址 ({ls.get('B站主页').url})")
check(core.BILIBILI_URL == "https://space.bilibili.com/1886027?spm_id_from=333.788.0.0",
      "B站主页网址正确")
check(not ls.path.exists(), "还没自定义链接时不生成 links_v2.json")

ok1, msg1 = ls.remove("B站主页")
check(not ok1 and "不可删除" in msg1, f"内置链接不可删除 ({msg1})")
ok2, msg2 = ls.set_url("B站主页", "https://x.com")
check(not ok2 and "不可修改" in msg2, f"内置链接不可修改 ({msg2})")
check(ls.get("B站主页").url == core.BILIBILI_URL, "内置链接网址保持不变")

ok3, msg3 = ls.add("模组社区", "example.com/forum")
check(ok3, f"可添加自定义链接 ({msg3})")
check(ls.get("模组社区").url == "https://example.com/forum", "没有协议头自动补 https://")
ok4, msg4 = ls.add("模组社区", "https://other.com")
check(not ok4 and "已存在" in msg4, f"同名自定义链接拒绝重复添加 ({msg4})")
ok5, msg5 = ls.add("B站主页", "https://dup.com")
check(not ok5, "不能添加与内置同名的自定义链接")
ok6, msg6 = ls.add("空网址", "")
check(not ok6, "网址为空拒绝添加")
check((data / core.LINKS_JSON).is_file(), "添加自定义链接后写入 links_v2.json")
raw = json.loads((data / core.LINKS_JSON).read_text(encoding="utf-8"))
check(raw.get("links") == [{"name": "模组社区", "url": "https://example.com/forum"}],
      f"links_v2.json 只存自定义链接 ({raw})")

ls2 = core.LinkStore(data)
check([l.name for l in ls2.items()] == ["B站主页", "请喝咖啡", "模组社区"],
      f"重启后内置 + 自定义链接都在 ({[l.name for l in ls2.items()]})")
check(ls2.get("模组社区").builtin is False, "重启后自定义链接仍标记为非内置")

ok7, msg7 = ls2.set_url("模组社区", "https://new.example.com", new_name="模组论坛")
check(ok7 and ls2.get("模组论坛") is not None and ls2.get("模组社区") is None,
      f"自定义链接可改名+改网址 ({msg7})")
ok8, msg8 = ls2.remove("模组论坛")
check(ok8 and ls2.get("模组论坛") is None, f"自定义链接可删除 ({msg8})")
check([l.name for l in core.LinkStore(data).items()] == ["B站主页", "请喝咖啡"],
      "删除后 links_v2.json 同步（只剩内置）")
ls2.remove("B站主页")
check(ls2.get("B站主页") is not None, "remove 内置链接无效")

# 2) UI：底栏加号已删除；顶栏出现「友情链接」胶囊；点开进入友情链接页
win = window_v2.MainWindow(data)
check(not hasattr(win, "btn_add_link") and not hasattr(win, "links_popup"),
      "底栏右下角加号与常用链接弹窗已删除")
check(not hasattr(window_v2, "QuickLinksPopup"), "QuickLinksPopup 类已删除")
check(len(win.findChildren(QPushButton, "footPlus")) == 0, "底栏不再有 footPlus 加号按钮")
check("links" in win._func_items and win._func_items["links"].text() == "友情链接",
      "顶栏导航出现「友情链接」")
nav_lay = win.nav_bar.layout()
last_w = nav_lay.itemAt(nav_lay.count() - 1).widget()
check(last_w is win._func_items["links"], "「友情链接」位于导航栏最右侧（VPP 配置之后）")
order = [win._func_items[k].text() for k in ("mods", "map", "cfg", "logs", "vpp", "links")]
check(order == ["模组管理", "更换地图", "CFG 设置", "日志管理", "VPP 配置", "友情链接"],
      f"导航顺序 ({order})")
check(window_v2.MainWindow.HERO["links"][0].startswith("友情链接"), "友情链接页有主标题文案")

win._select_func("links")
lp = win.page_links
check(win.stack.currentWidget() is lp, "切到友情链接页")
check(not win.nav_bar.isHidden() and win._func_items["links"].isChecked(),
      "友情链接页保留导航栏且胶囊点亮")
check([r["name"] for r in lp.rows] == ["B站主页", "请喝咖啡"],
      f"页面列出内置链接 ({[r['name'] for r in lp.rows]})")
check(all(r["builtin"] for r in lp.rows), "内置链接标记 builtin")

def _row_btn_texts(row_widget):
    return [b.text() for b in row_widget.findChildren(QPushButton)]

for r in lp.rows:
    texts = _row_btn_texts(r["widget"])
    check("删除" not in texts and "编辑" not in texts and "打开" in texts,
          f"内置链接「{r['name']}」只有「打开」按钮，没有删除/编辑 ({texts})")

# 添加自定义链接 → 页面出现「自定义」行，带编辑/删除按钮
ok_add, msg_add = win.links.add("模组社区", "example.com/forum")
lp.refresh()
check(ok_add and [r["name"] for r in lp.rows] == ["B站主页", "请喝咖啡", "模组社区"],
      f"添加自定义链接后页面刷新出该行 ({[r['name'] for r in lp.rows]})")
row_c = next(r for r in lp.rows if r["name"] == "模组社区")
texts_c = _row_btn_texts(row_c["widget"])
check("删除" in texts_c and "编辑" in texts_c and "打开" in texts_c,
      f"自定义链接行带打开/编辑/删除按钮 ({texts_c})")
check("自定义 1 条" in lp.lbl_hint.text() and "内置 2 条" in lp.lbl_hint.text(),
      f"页面底部统计内置/自定义数量 ({lp.lbl_hint.text()})")
check(win.links.path.name == core.LINKS_JSON and str(win.links.path) in lp.lbl_hint.text(),
      "页面底部显示自定义链接保存位置")

# 删除内置链接：方法直接拒绝；删除自定义链接：弹窗 Yes 后删除
win.links.remove("B站主页")
check(win.links.get("B站主页") is not None, "界面层删除内置链接无效")
orig_q = window_v2.QMessageBox.question
window_v2.QMessageBox.question = staticmethod(lambda *a, **k: window_v2.QMessageBox.StandardButton.Yes)
try:
    lp._remove_link("B站主页")
    check(win.links.get("B站主页") is not None, "点内置链接删除被拒绝")
    lp._remove_link("模组社区")
    check(win.links.get("模组社区") is None and [r["name"] for r in lp.rows] == ["B站主页", "请喝咖啡"],
          "弹窗确认后删除自定义链接并刷新")
finally:
    window_v2.QMessageBox.question = orig_q

# 编辑弹窗：两栏（名称 + 网址）
dlg = window_v2.LinkEditDialog(lp, title="编辑友情链接", name="模组社区", url="https://example.com")
check(dlg.values() == ("模组社区", "https://example.com"), "编辑弹窗回填名称与网址")
check(hasattr(dlg, "ed_name") and hasattr(dlg, "ed_url"), "编辑弹窗有名称/网址输入框")

# 3) 底栏「作者：BM博铭」带 B 站主页链接
foot_links = [lb.text() for lb in win.findChildren(window_v2.QLabel, "footMuted")]
check(any(core.BILIBILI_URL in t and "作者：BM博铭" in t for t in foot_links),
      f"底栏作者名带内置 B 站链接 ({foot_links})")

# 4) 点击 B站主页 → 浏览器打开内置网址；请喝咖啡 → 赞赏弹窗
opened = []
win_bb = window_v2.webbrowser
window_v2.webbrowser = type("WB", (), {"open": staticmethod(lambda u: opened.append(u) or True)})()
try:
    lp._open_link("B站主页")
    check(opened == [core.BILIBILI_URL], f"点击 B站主页 → 浏览器打开内置网址 ({opened})")
    opened.clear()

    dlg2 = window_v2.SponsorDialog(win, data)
    check(len(dlg2.slots) == 1 and set(dlg2.slots) == {"wechat"},
          f"赞赏弹窗只保留微信一张图位 ({list(dlg2.slots)})")
    check("alipay" not in dlg2.slots, "支付宝图位/文案已移除")
    check(all(not dlg2.slots[k].pixmap().isNull() for k in dlg2.slots),
          "微信图位显示内置真图")
    # 内置 B 站主页按钮
    check(hasattr(dlg2, "btn_bilibili") and dlg2.btn_bilibili.toolTip() == core.BILIBILI_URL,
          "赞赏弹窗内置 B 站主页按钮")
    dlg2._open_bilibili()
    check(opened == [core.BILIBILI_URL], f"赞赏弹窗 B 站按钮 → 打开内置网址 ({opened})")
    opened.clear()
    # 收款码写死在代码里：没有选择/替换入口、不读外部目录
    check(not hasattr(dlg2, "_choose_image") and not hasattr(dlg2, "_apply_image")
          and not hasattr(dlg2, "_find_image") and not hasattr(dlg2, "coffee_dir"),
          "没有选择/更换收款码的方法，也不绑定外部目录")
    hints_txt = [dlg2.hints[k].text() for k in dlg2.hints]
    check(not any("点击" in t or "选择" in t or "更换" in t for t in hints_txt),
          f"图位下方不再提示点击更换 ({hints_txt})")
    check(all("点击" not in dlg2.slots[k].toolTip() for k in dlg2.slots),
          "图片 tooltip 不含点击提示")
    # 微信写死内置真图
    check(dlg2._builtin_pixmap("wechat") is not None and dlg2.hints["wechat"].text() == "扫码赞赏",
          "微信收款码写死内置并正常显示")
    all_txt = [lb.text() for lb in dlg2.findChildren(window_v2.QLabel)]
    check(not any("支付宝" in t for t in all_txt), f"弹窗内不再出现支付宝任何文案 ({all_txt})")
    # 即使外部 data/coffee 放了别人的图片也不生效
    fake_dir = data / "coffee"; fake_dir.mkdir(exist_ok=True)
    from PySide6.QtGui import QImage, QColor
    fake = QImage(64, 64, QImage.Format.Format_RGB32); fake.fill(QColor("#FF0000")); fake.save(str(fake_dir / "wechat.png"))
    dlg_ign = window_v2.SponsorDialog(win, data)
    check(not hasattr(dlg_ign, "coffee_dir") and dlg_ign._builtin_pixmap("wechat") is not None,
          "外部 data/coffee 图片被忽略（写死内置不可替换）")

    calls = []
    real_exec = window_v2.SponsorDialog.exec
    window_v2.SponsorDialog.exec = lambda self: (calls.append(self), 0)[1]
    try:
        win._coffee_about()
        win._about_dialog()
        check(len(calls) == 2 and len(calls[0].slots) == 1, "侧栏咖啡 → 打开微信赞赏码弹窗")
    finally:
        window_v2.SponsorDialog.exec = real_exec
    check(opened == [], "点请喝咖啡不走网页链接")
finally:
    window_v2.webbrowser = win_bb

# 5) 收款码来源：代码内置 Base64 资源，不依赖 data/coffee 外部文件
from app import coffee_assets  # noqa: E402
check(bool(coffee_assets.QR_PNG_B64.get("wechat")) and coffee_assets.png_bytes("wechat")[:8] == b"\x89PNG\r\n\x1a\n",
      "微信收款码以 PNG Base64 写死在 app/coffee_assets.py")
check("alipay" not in coffee_assets.QR_PNG_B64 and coffee_assets.png_bytes("alipay") is None,
      "支付宝渠道已移除")
check(not (ROOT / "data" / "coffee").exists(), "不再使用 data/coffee 外部目录")

if failures:
    print("LINKS TEST FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("LINKS TESTS PASSED")
