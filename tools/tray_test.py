"""回归：应用图标 + 单实例 + 关闭提示 / 系统托盘（2026-12-23）。

覆盖：
  1) 图标资源：app/assets/app.ico 结构（多尺寸 PNG 条目）/ QIcon 可加载 / main_v2 取图路径；
  2) 单实例：首个实例监听成功、第二个实例连上即触发 activated、通知不到返回 False；
  3) 托盘控制器：菜单项（显示主界面 / 更改关闭方式… / 退出程序 / 默认动作）、单击双击触发显示、
     右键不触发、「更改关闭方式…」触发 closeModeRequested；
  4) 主窗口：未启用托盘时关闭直接退出；启用后首次关闭三选一（取消 / 最小化到托盘 / 退出程序）
     并长期记住（写入 console_v2.json 的 close_action，重启仍有效）；记住后点 X 不再询问；
     服务器运行中：退出路径弹出「当前服务器还在运行中，是否关闭本软件？」确认，收进托盘不弹；
     托盘右键「更改关闭方式…」可重选（托盘 / 退出 / 每次询问）；bring_to_front 从托盘恢复、
     quit_from_tray 隐藏托盘并置强制退出标记、enable_tray 关掉「最后窗口关闭即退出」；
     _relaunch_with_scale 给新进程带 DSC_RELAUNCH 标志。

运行：python tools/tray_test.py
"""
import json
import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtNetwork import QLocalServer  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

import main_v2  # noqa: E402
from app import core, single_instance as SI, tray as TR, window_v2  # noqa: E402

app = QApplication.instance() or QApplication([])
FAILS: list[str] = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


def _pump(n: int = 12) -> None:
    for _ in range(n):
        app.processEvents()


# ---------------------------------------------------------------- 1) 图标
def test_icon():
    ico = ROOT / "app" / "assets" / "app.ico"
    png = ROOT / "app" / "assets" / "app_256.png"
    check(ico.is_file() and png.is_file(), "内置图标资源存在（app/assets/app.ico + app_256.png）")
    raw = ico.read_bytes()
    reserved, typ, count = struct.unpack_from("<HHH", raw, 0)
    sizes = []
    for i in range(count):
        w, h, _c, _r, _p, bpp, _size, _off = struct.unpack_from("<BBBBHHII", raw, 6 + i * 16)
        sizes.append((256 if w == 0 else w, bpp))
    check(reserved == 0 and typ == 1 and count >= 7
          and {s for s, _ in sizes} >= {16, 24, 32, 48, 64, 128, 256}
          and all(bpp == 32 for _, bpp in sizes),
          f"ICO 结构：{count} 个尺寸（16~256，32 位）{sorted(s for s, _ in sizes)}")
    first_off = struct.unpack_from("<I", raw, 6 + 12)[0]
    check(raw[first_off:first_off + 4] == b"\x89PNG",
          f"ICO 条目内嵌 PNG（偏移 {first_off}，Vista+ / PyInstaller 兼容）")
    ic = QIcon(str(ico))
    check(not ic.isNull() and not ic.pixmap(32, 32).isNull(),
          "QIcon 能加载 app.ico 并取到 32px 位图")
    check(not ic.pixmap(16, 16).isNull() and not ic.pixmap(256, 256).isNull(),
          "16px / 256px 位图都可取（窗口 / 托盘 / 任务栏共用）")
    p = main_v2._icon_path()
    check(p is not None and p.name == "app.ico", f"main_v2._icon_path 找到图标 ({p})")
    check(not main_v2.make_icon().isNull(), "main_v2.make_icon 返回可用图标（不再走手绘兜底）")
    spec = ROOT.parent / "_开发产物" / "exe_v2" / "app.ico"
    check(spec.is_file() and spec.read_bytes() == raw,
          "打包目录 exe_v2/app.ico 与源码内图标一致（PyInstaller spec 用）")
    print("[PASS] icon: ico 结构 / QIcon 加载 / main_v2 路径 / 打包目录同步")


# ---------------------------------------------------------------- 2) 单实例
def test_single_instance():
    name = f"DSC_test_{os.getpid()}"
    si = SI.SingleInstance(name)
    hit: list[int] = []
    si.activated.connect(lambda: hit.append(1))
    try:
        check(SI.instance_name().startswith("DayZServerConsole_v2_"),
              f"实例名按用户派生 ({SI.instance_name()})")
        check(si.acquire(), "首个实例 acquire 成功（抢到锁并开始监听）")
        check(si.is_listening(), "首个实例监听激活通道")
        check(si.acquire() is True, "同一实例重复 acquire 幂等")
        check(SI.SingleInstance.notify_existing(name, 500), "notify_existing 连上首个实例")
        _pump()
        check(len(hit) == 1, f"首个实例收到 activated 信号 ({len(hit)} 次)")
        si2 = SI.SingleInstance(name)
        check(not si2.acquire(), "同名第二个实例 acquire 失败（已有实例在跑 → 走单实例退出）")
        check(not si2.is_listening(), "第二个实例不建监听（不抢通道）")
        check(not SI.SingleInstance.notify_existing(f"DSC_none_{os.getpid()}", 120),
              "没有实例在跑时 notify_existing 返回 False")
        si.release()
        si3 = SI.SingleInstance(name)
        check(si3.acquire(), "首个实例释放后，新实例可重新抢到锁")
        si3.release()
    finally:
        si.release()
        QLocalServer.removeServer(name)
    print("[PASS] single_instance: 抢锁 / 通知激活 / 第二实例被拒 / 释放后可再抢")


# ---------------------------------------------------------------- 3) 托盘控制器
def test_tray_controller():
    icon = QIcon(str(ROOT / "app" / "assets" / "app.ico"))
    tc = TR.TrayController(icon, "DayZ 服务器控制台 · 测试")
    shows: list[int] = []
    quits: list[int] = []
    modes: list[int] = []
    tc.showRequested.connect(lambda: shows.append(1))
    tc.quitRequested.connect(lambda: quits.append(1))
    tc.closeModeRequested.connect(lambda: modes.append(1))
    texts = [a.text() for a in tc.menu.actions() if not a.isSeparator()]
    check(texts == ["显示主界面", "更改关闭方式…", "退出程序"],
          f"右键菜单三项：显示主界面 / 更改关闭方式… / 退出程序 ({texts})")
    check(tc.menu.defaultAction() is tc.act_show, "默认动作（粗体）= 显示主界面")
    check(tc._tray.toolTip() == "DayZ 服务器控制台 · 测试", "托盘悬停提示已设置")
    tc.act_show.trigger()
    check(len(shows) == 1 and not quits and not modes, "菜单「显示主界面」→ showRequested")
    tc.act_close_mode.trigger()
    check(len(modes) == 1 and not quits, "菜单「更改关闭方式…」→ closeModeRequested")
    tc.act_quit.trigger()
    check(len(quits) == 1, "菜单「退出程序」→ quitRequested")
    tc._on_activated(QSystemTrayIcon.ActivationReason.DoubleClick)
    tc._on_activated(QSystemTrayIcon.ActivationReason.Trigger)
    check(len(shows) == 3, "单击 / 双击托盘图标都触发显示")
    tc._on_activated(QSystemTrayIcon.ActivationReason.Context)
    check(len(shows) == 3 and len(quits) == 1, "右键（Context）不触发显示（交给菜单）")
    tc.notify_minimized()   # 离屏环境不弹气泡，但不应抛异常
    check(tc._hint_shown, "首次最小化提示只弹一次（已置标记）")
    tc.notify("标题", "内容")  # 离屏静默，不应抛异常
    print("[PASS] tray: 菜单 / 默认动作 / 提示 / 单击双击显示 / 右键不触发 / 更改关闭方式")


# ---------------------------------------------------------------- 4) 主窗口关闭行为 + 启用托盘
class _FakeMsgBox:
    """拦截 QMessageBox：记录最后一次 setText/setInformativeText，clickedButton 按 pick 返回。"""
    pick = "取消"
    last_text = ""
    last_info = ""
    last_title = ""

    class Icon:
        Warning = Question = Information = Critical = None

    class ButtonRole:
        AcceptRole = DestructiveRole = RejectRole = ActionRole = None

    def __init__(self, *a, **k):
        self._btns: dict[str, object] = {}
        type(self).last_text = ""
        type(self).last_info = ""
        type(self).last_title = ""

    def setIcon(self, *a):
        pass

    def setWindowTitle(self, t):
        type(self).last_title = t

    def setText(self, t):
        type(self).last_text = t

    def setInformativeText(self, t):
        type(self).last_info = t

    def addButton(self, label, role):
        obj = object()
        self._btns[label] = obj
        return obj

    def setDefaultButton(self, b):
        pass

    def setEscapeButton(self, b):
        pass

    def exec(self):
        pass

    def clickedButton(self):
        return self._btns.get(type(self).pick)


def test_window_close():
    tmp = Path(tempfile.mkdtemp(prefix="dzc_tray_ui_"))
    orig_rp = core.running_pids
    running = {"v": []}
    core.running_pids = lambda: list(running["v"])
    try:
        data = tmp / "data"
        data.mkdir()
        srv = tmp / "DayZServer"
        srv.mkdir()
        (srv / core.SERVER_EXE_NAME).write_text("exe", encoding="utf-8")
        (srv / "serverDZ.cfg").write_text(
            'hostname = "t";\nclass Missions {\n    template="dayzOffline.chernarusplus";\n};\n',
            encoding="utf-8")
        (data / core.SETTINGS_JSON).write_text(json.dumps({
            "server_root": str(srv), "workspace_mode": "server", "port": "2302",
        }), encoding="utf-8")
        icon = QIcon(str(ROOT / "app" / "assets" / "app.ico"))
        win = window_v2.MainWindow(data)
        try:
            # (a) 未启用托盘：关闭 = 直接关掉，不弹提示
            asked: list[int] = []
            win.ask_close_action = lambda: (asked.append(1) or "cancel")
            win.show()
            _pump(4)
            win.close()
            _pump(4)
            check(not asked and not win.isVisible() and win._tray is None,
                  "未启用托盘：关闭窗口直接退出、不弹提示")

            # (b) 启用托盘（离屏环境模拟系统托盘可用）
            orig_avail = QSystemTrayIcon.isSystemTrayAvailable
            QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
            try:
                ok = win.enable_tray(icon)
                check(ok and win._tray is not None and win._tray.is_visible(),
                      "enable_tray 创建并显示托盘图标")
                check(win.enable_tray(icon) is True, "enable_tray 幂等（不重复建托盘）")
                check(app.quitOnLastWindowClosed() is False,
                      "启用托盘后 quitOnLastWindowClosed=False（关窗只是隐藏，不带走程序）")
            finally:
                QSystemTrayIcon.isSystemTrayAvailable = orig_avail
            win.show()
            _pump(4)

            # (c) 首次关闭 → 取消：窗口保持可见、不写入记忆（下次仍会询问）
            check(win.close_mode() == "", "未选择过关闭方式时 close_mode() 为空（每次询问）")
            win.ask_close_action = lambda: "cancel"
            win.close()
            _pump(4)
            check(win.isVisible() and not win._force_quit and win.close_mode() == "",
                  "首次关闭选「取消」：窗口保持显示、不记忆")

            # (d) 首次关闭 → 最小化到托盘：隐藏并记住 tray（落盘 console_v2.json）
            win.ask_close_action = lambda: "tray"
            win.close()
            _pump(4)
            check(not win.isVisible() and not win._force_quit and win.close_mode() == "tray",
                  "首次关闭选「最小化到托盘」：隐藏并记住 tray")
            saved = json.loads((data / core.SETTINGS_JSON).read_text(encoding="utf-8"))
            check(saved.get("close_action") == "tray",
                  "关闭行为写入 console_v2.json 的 close_action（长期记忆）")
            check(core.Settings(data).get("close_action") == "tray",
                  "重新加载设置（模拟重启）仍是 tray")

            # (e) 已记住 tray：再次点 X 不再询问，直接进托盘
            win.bring_to_front()
            _pump(4)
            asked2: list[int] = []
            win.ask_close_action = lambda: (asked2.append(1) or "cancel")
            win.close()
            _pump(4)
            check(not win.isVisible() and not asked2,
                  "已记住 tray：再次点关闭不再询问、直接隐藏到托盘")

            # (f) 已记住 tray 且服务器运行中：收进托盘不关软件，不弹确认
            running["v"] = [4321]
            win.bring_to_front()
            _pump(4)
            cfm: list[int] = []
            win.confirm_quit_while_running = lambda: (cfm.append(1) or False)
            win.close()
            _pump(4)
            check(not win.isVisible() and not asked2 and not cfm,
                  "已记住 tray + 服务器运行中：点关闭直接收进托盘，不弹「是否关闭本软件」")
            running["v"] = []
            win.confirm_quit_while_running = lambda: True

            # (g) 托盘右键「更改关闭方式…」→ 选「退出程序」：记住 quit
            win.bring_to_front()
            win.ask_close_mode = lambda: "quit"
            win.change_close_mode()
            _pump(4)
            check(win.close_mode() == "quit", "更改关闭方式选「退出程序」：记忆改为 quit")

            # (h) 已记住 quit + 服务器运行中：点 X 弹「是否关闭本软件」；取消则窗口保留
            running["v"] = [4321]
            cfm.clear()
            win.confirm_quit_while_running = lambda: (cfm.append(1) or False)
            qhit: list[int] = []
            orig_qft = win.quit_from_tray
            win.quit_from_tray = lambda: qhit.append(1)
            win.close()
            _pump(4)
            check(cfm == [1] and not qhit and win.isVisible(),
                  "记住 quit + 服务器运行中：先确认「是否关闭本软件」，取消则保持打开")
            win.confirm_quit_while_running = lambda: (cfm.append(2) or True)
            win.close()
            _pump(4)
            check(qhit == [1] and cfm == [1, 2],
                  "确认框选「关闭本软件」→ 调 quit_from_tray 退出")
            win.quit_from_tray = orig_qft

            # (i) 已记住 quit 且服务器未运行：直接退出（不弹确认）
            running["v"] = []
            qhit.clear()
            win.quit_from_tray = lambda: qhit.append(1)
            win.show()
            _pump(4)
            cfm.clear()
            win.confirm_quit_while_running = lambda: (cfm.append(1) or False)
            win.close()
            _pump(4)
            check(qhit == [1] and not cfm, "记住 quit + 服务器未运行：点关闭直接退出、不弹确认")
            win.quit_from_tray = orig_qft

            # (j) 托盘右键「退出程序」：服务器运行中先确认
            running["v"] = [4321]
            qhit.clear()
            win.quit_from_tray = lambda: qhit.append(1)
            win.confirm_quit_while_running = lambda: False
            win._tray_quit_requested()
            check(not qhit, "托盘菜单退出：服务器运行中且取消确认 → 不退出")
            win.confirm_quit_while_running = lambda: True
            win._tray_quit_requested()
            check(qhit == [1], "托盘菜单退出：确认后调 quit_from_tray")
            win.quit_from_tray = orig_qft
            running["v"] = []

            # (k) 关闭提示 / 确认框真实文案（用 FakeMsgBox 拦截 QMessageBox）
            win.ask_close_action = window_v2.MainWindow.ask_close_action.__get__(win)
            win.confirm_quit_while_running = window_v2.MainWindow.confirm_quit_while_running.__get__(win)
            win.ask_close_mode = window_v2.MainWindow.ask_close_mode.__get__(win)
            orig_mb = window_v2.QMessageBox
            window_v2.QMessageBox = _FakeMsgBox
            try:
                running["v"] = [4321]
                _FakeMsgBox.pick = "取消"
                act = win.ask_close_action()
                check(act == "cancel" and "当前服务器还在运行中，是否关闭本软件？" in _FakeMsgBox.last_text
                      and "更改关闭方式" in _FakeMsgBox.last_info,
                      "关闭提示（服务器运行中）文案含「当前服务器还在运行中，是否关闭本软件？」并说明会记住")
                _FakeMsgBox.pick = "最小化到托盘"
                check(win.ask_close_action() == "tray", "关闭提示按钮：最小化到托盘 → tray")
                _FakeMsgBox.pick = "退出程序"
                check(win.ask_close_action() == "quit", "关闭提示按钮：退出程序 → quit")
                running["v"] = []
                _FakeMsgBox.pick = "取消"
                win.ask_close_action()
                check("最小化到系统托盘" in _FakeMsgBox.last_text and "本次选择会被记住" in _FakeMsgBox.last_info,
                      "关闭提示（服务器未运行）沿用原问法并说明会记住")
                _FakeMsgBox.pick = "取消"
                check(win.confirm_quit_while_running() is False, "确认框选取消 → False")
                check("当前服务器还在运行中，是否关闭本软件？" in _FakeMsgBox.last_text,
                      "退出确认框文案：当前服务器还在运行中，是否关闭本软件？")
                _FakeMsgBox.pick = "关闭本软件"
                check(win.confirm_quit_while_running() is True, "确认框选「关闭本软件」→ True")
                _FakeMsgBox.pick = "每次询问"
                check(win.ask_close_mode() == "", "更改关闭方式选「每次询问」→ 空（恢复每次询问）")
                _FakeMsgBox.pick = "最小化到托盘"
                check(win.ask_close_mode() == "tray", "更改关闭方式选「最小化到托盘」→ tray")
                _FakeMsgBox.pick = "取消"
                check(win.ask_close_mode() is None, "更改关闭方式选「取消」→ None（不改）")
            finally:
                window_v2.QMessageBox = orig_mb

            # (l) 「每次询问」：清空记忆后，点 X 重新弹出选择框并再次记住
            win._remember_close_mode("")
            check(win.close_mode() == "", "更改关闭方式选「每次询问」：清空记忆")
            _FakeMsgBox_pick = "退出程序"
            asked3: list[int] = []
            win.ask_close_action = lambda: (asked3.append(1) or "quit")
            qhit.clear()
            win.quit_from_tray = lambda: qhit.append(1)
            win.show()
            _pump(4)
            win.close()
            _pump(4)
            check(asked3 == [1] and qhit == [1] and win.close_mode() == "quit",
                  "恢复「每次询问」后：点关闭重新询问，选退出 → 退出并重新记住 quit")
            win.quit_from_tray = orig_qft

            # (m) 托盘右键「退出程序」/强制退出：隐藏托盘 + 强制退出标记
            win.show()
            win.quit_from_tray()
            _pump(4)
            check(win._force_quit and not win._tray.is_visible(),
                  "quit_from_tray：隐藏托盘图标并置 _force_quit（不走关闭提示）")
            asked.clear()
            win.close()
            _pump(4)
            check(not asked, "强制退出状态下 close() 不再弹关闭提示")
        finally:
            win._force_quit = True
            if win._tray is not None:
                win._tray.hide()
            try:
                win.close()
            except Exception:  # noqa: BLE001
                pass
            app.setQuitOnLastWindowClosed(True)
    finally:
        core.running_pids = orig_rp
        shutil.rmtree(tmp, ignore_errors=True)
    print("[PASS] window: 无托盘直接关 / 首次询问并记住 / tray 静默 / quit 运行中确认 / 托盘改状态 / 托盘退出")


def main():
    test_icon()
    test_single_instance()
    test_tray_controller()
    test_window_close()
    if FAILS:
        print(f"\n共 {len(FAILS)} 项失败：")
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("\nALL PASS")


if __name__ == "__main__":
    main()
