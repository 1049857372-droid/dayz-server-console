"""v2 入口：现代风格的预设驱动服务器控制台。

用法：
    python main_v2.py                 正常启动
    python main_v2.py --shot out.png  截图后退出（调试）
"""
from __future__ import annotations

import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller 打包后：__file__ 在临时解包目录（_MEIPASS），配置若跟着它走
    # 退出时会被清掉（表现为每次启动都要重新设置）。所以固定用 exe 同级目录。
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = ROOT / "data"
CRASH_LOG = DATA_DIR / "crash_v2.log"


def _write_log(title: str, detail: str) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(CRASH_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"\n{'=' * 60}\n[{stamp}] {title}\n{'=' * 60}\n{detail}\n")
    except OSError:
        pass


def _report(title: str, detail: str) -> None:
    _write_log(title, detail)
    body = f"{title}\n\n{detail.strip()[-1200:]}\n\n完整日志：{CRASH_LOG}"
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, body, "DayZ 服务器控制台", 0x10)
    except Exception:
        print(body, file=sys.stderr)


try:
    import PySide6  # noqa: F401
except ModuleNotFoundError:
    _report("缺少依赖 PySide6", f'请执行："{sys.executable}" -m pip install PySide6-Essentials')
    raise SystemExit(1)

from PySide6.QtCore import QTimer, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import theme_v2 as T  # noqa: E402
from app.single_instance import SingleInstance  # noqa: E402
from app.window_v2 import MainWindow, VERSION_LABEL  # noqa: E402


def _icon_path():
    """内置图标（app/assets/app.ico）：打包后在 _MEIPASS/assets，源码运行时在 app/assets。"""
    candidates = []
    if getattr(sys, "frozen", False):
        mei = getattr(sys, "_MEIPASS", None)
        if mei:
            candidates.append(Path(mei) / "assets" / "app.ico")
        candidates.append(ROOT / "assets" / "app.ico")
    candidates.append(ROOT / "app" / "assets" / "app.ico")
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            pass
    return None


def make_icon() -> QIcon:
    p = _icon_path()
    if p is not None:
        ico = QIcon(str(p))
        if not ico.isNull():
            return ico
    # 兜底：图标文件缺失时现画一个
    pm = QPixmap(64, 64)
    pm.fill(QColor(T.BG))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(T.ACCENT))
    pen.setWidth(3)
    p.setPen(pen)
    p.drawRoundedRect(5, 5, 54, 54, 10, 10)
    pen.setWidth(6)
    p.setPen(pen)
    p.drawLine(20, 44, 30, 20)
    p.drawLine(36, 44, 46, 20)
    p.end()
    return QIcon(pm)


def _ui_scale() -> float:
    """读取界面缩放（console_v2.json 的 ui_scale，默认 0.90 = 紧凑）。"""
    try:
        import json
        p = DATA_DIR / "console_v2.json"
        raw = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        val = float(raw.get("ui_scale", 0.90) or 0.90)
    except Exception:
        val = 0.90
    return max(0.70, min(1.25, val))


def main() -> int:
    # ★ QT_SCALE_FACTOR 必须在创建 QApplication 之前设置；启动时按保存的 ui_scale 初始化，
    #   之后在「设置 → 界面缩放」修改会由窗口自动重载（无需手动重启）。
    if "QT_SCALE_FACTOR" not in os.environ:
        sc = _ui_scale()
        if abs(sc - 1.0) > 1e-6:
            os.environ["QT_SCALE_FACTOR"] = f"{sc:g}"
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeMenuBar, True)
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(f"DayZServerConsole {VERSION_LABEL}")
    app.setStyle("Fusion")
    # ★ 深色调色板：窗口创建/首帧绘制早于 QSS 生效时也不会闪一下浅灰底（Fusion 默认浅色）
    try:
        pal = app.palette()
        for role, color in (
            (QPalette.ColorRole.Window, T.BG),
            (QPalette.ColorRole.WindowText, T.TEXT),
            (QPalette.ColorRole.Base, T.PANEL),
            (QPalette.ColorRole.AlternateBase, T.PANEL_ALT),
            (QPalette.ColorRole.Text, T.TEXT),
            (QPalette.ColorRole.Button, T.PANEL),
            (QPalette.ColorRole.ButtonText, T.TEXT),
            (QPalette.ColorRole.Highlight, T.SEL),
            (QPalette.ColorRole.HighlightedText, T.ACCENT),
            (QPalette.ColorRole.ToolTipBase, T.PANEL_ALT),
            (QPalette.ColorRole.ToolTipText, T.TEXT),
            (QPalette.ColorRole.PlaceholderText, T.MUTED),
        ):
            pal.setColor(role, QColor(color))
        app.setPalette(pal)
    except Exception:  # noqa: BLE001
        pass
    font = QFont()
    font.setFamilies(T.SANS_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(T.build_qss())
    icon = make_icon()
    app.setWindowIcon(icon)

    # 截图模式（--shot）不抢单实例锁，方便在控制台正开着时做冒烟
    shot = None
    if "--shot" in sys.argv:
        i = sys.argv.index("--shot")
        if i + 1 < len(sys.argv):
            shot = Path(sys.argv[i + 1])

    single = None
    if shot is None:
        relaunched = bool(os.environ.pop("DSC_RELAUNCH", ""))
        if not relaunched and SingleInstance.notify_existing():
            # 已有实例在跑：通知它把主界面拎到前台，本进程直接退出（单实例）
            return 0
        single = SingleInstance()
        if relaunched:
            # 界面缩放重载：旧进程马上退出，锁可能还占着 → 按重试抢锁（不阻塞界面启动）
            single.acquire(attempts=12, delay_ms=300)
        elif not single.acquire():
            # 极小概率竞态：刚通知时对方退出了、抢锁又被别人抢先 → 仍退出，保证只留一份
            return 0

    win = MainWindow(DATA_DIR)
    win.setWindowIcon(icon)
    # 允许在「设置 → 界面缩放」保存后自动重载窗口，使缩放立即生效（无需手动重启）
    win._can_relaunch = True
    relaunch = win._take_relaunch_state()
    if relaunch:
        geo = relaunch.get("geometry")
        if isinstance(geo, list) and len(geo) == 4:
            try:
                win.setGeometry(int(geo[0]), int(geo[1]), int(geo[2]), int(geo[3]))
            except (TypeError, ValueError):
                pass
    # 系统托盘：真实桌面环境才启用（离屏/无托盘环境自动退回直接关闭退出）
    if shot is None:
        win.enable_tray(icon)
        if single is not None:
            single.activated.connect(win.bring_to_front)
    win.show()
    if relaunch:
        if relaunch.get("maximized"):
            win.showMaximized()
        page = str(relaunch.get("page") or "")
        if page in MainWindow.FUNC_PAGES:
            win._select_func(page)

    if shot:
        def grab():
            win.grab().save(str(shot))
            app.quit()
        QTimer.singleShot(1400, grab)

    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001
        _report("程序启动失败", "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        sys.exit(1)
