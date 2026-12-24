"""统一的目录 / 文件选择器（自绘，不依赖 Windows 外壳）。

**为什么不用系统对话框**
--------------------------
2026-11-04 在本机复现了「向导第 1 步点浏览就卡死」：

* 系统对话框（窗口类 `#32770`）被创建出来，但 ``IsWindowVisible`` 一直是 0
  ——窗口从来没显示过；
* 同一进程主线程被这条 COM 调用堵死（`IsHungAppWindow=1`），向导整窗变灰、
  标题栏出现「未响应」；
* Qt 自带 QFileDialog（``DontUseNativeDialog``）能正常显示，但要 10 秒才可交互：
  它内部用 QFileSystemModel 逐个查询 Windows 外壳图标，本机装了 360 主动防御，
  每次外壳查询都要过一遍，侧边栏十来个图标就吃掉 5~10 秒。

所以这里既不用系统对话框，也不用 QFileDialog，而是自己列目录：
`os.scandir` 取名字 + Qt 自带标准图标，全程不碰 Shell，打开即用。
需要对比排查时设 ``DAYZ_NATIVE_DIALOG=1`` 可退回系统对话框。

每次打开都会往 ``data/logs/ui_trace.log`` 写一行（耗时 / 结果），
万一还有卡顿，看这个文件就能定位是哪个选择器、卡了多久。
"""
from __future__ import annotations

import fnmatch
import os
import time
from pathlib import Path

from PySide6.QtCore import QDir, QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .config import LOG_DIR
from .widgets import Btn, hline

TRACE_PATH = LOG_DIR / "ui_trace.log"
_TRACE_LIMIT = 512 * 1024
_MAX_ITEMS = 3000          # 单层最多列这么多条，防止超大目录把界面拖住


# ---------------------------------------------------------------- 记录
def trace(kind: str, detail: str, elapsed_ms: float | None = None) -> None:
    """记录一次选择器调用，供事后排查卡顿。"""
    try:
        if TRACE_PATH.exists() and TRACE_PATH.stat().st_size > _TRACE_LIMIT:
            TRACE_PATH.replace(TRACE_PATH.with_suffix(".log.1"))
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        cost = f"{elapsed_ms:8.1f} ms  " if elapsed_ms is not None else " " * 13
        with open(TRACE_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {cost}{kind:<10} {detail}\n")
    except OSError:
        pass


def native_enabled() -> bool:
    """是否允许使用 Windows 系统对话框（默认不允许，见模块说明）。"""
    return os.environ.get("DAYZ_NATIVE_DIALOG", "").strip().lower() in ("1", "true", "yes", "on")


def _start_dir(start: str | Path | None) -> Path:
    """把起始路径收敛成一个真实存在的目录。"""
    raw = str(start or "").strip()
    if raw:
        try:
            p = Path(raw)
            if p.is_file():
                return p.parent
            if p.is_dir():
                return p
        except OSError:
            pass
    home = Path.home()
    return home if home.is_dir() else Path.cwd()


def _drives() -> list[Path]:
    """列出可用的盘符（只用 os.path，不查外壳）。"""
    out: list[Path] = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZAB":
        p = Path(f"{letter}:/")
        try:
            if p.is_dir():
                out.append(p)
        except OSError:
            continue
    return out


def _places() -> list[tuple[str, Path]]:
    """常用位置：家目录 / 桌面 / 下载 / 文档 + 各盘符。"""
    home = Path.home()
    named = [
        ("主目录", home),
        ("桌面", home / "Desktop"),
        ("下载", home / "Downloads"),
        ("文档", home / "Documents"),
    ]
    out = [(name, p) for name, p in named if p.is_dir()]
    for d in _drives():
        out.append((str(d).replace("/", "\\").rstrip("\\") + "\\", d))
    return out


# ---------------------------------------------------------------- 选择器
class PickerDialog(QDialog):
    """自绘的目录 / 文件选择器。

    mode: ``dir`` 选目录；``file`` 单选文件；``files`` 多选文件。
    """

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        start: str | Path | None = "",
        mode: str = "dir",
        name_filter: str = "",
        multi: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.mode = mode
        self.multi = multi or mode == "files"
        self.picked: str = ""
        self._patterns = [p.strip() for p in name_filter.replace(";", " ").split() if p.strip()]
        self._cur = _start_dir(start)
        self._ic_dir = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._ic_file = self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        self._ic_drive = self.style().standardIcon(QStyle.StandardPixmap.SP_DriveHDIcon)

        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.resize(940, 620)
        self.setMinimumSize(760, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QLabel(title)
        head.setFont(T.mono_font(11, True))
        head.setStyleSheet(f"color:{T.ACCENT}; letter-spacing:1px;")
        root.addWidget(head)
        root.addWidget(hline())

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.btn_up = Btn("上一级", "plain")
        self.btn_up.setFixedWidth(84)
        self.btn_up.clicked.connect(self._up)
        self.path = QLineEdit()
        self.path.setFont(T.mono_font(9))
        self.path.returnPressed.connect(self._on_path_entered)
        bar.addWidget(self.btn_up)
        bar.addWidget(self.path, 1)
        root.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(10)
        self.places = QListWidget()
        self.places.setFixedWidth(196)
        self.places.setFont(T.mono_font(9))
        self.places.itemActivated.connect(self._on_place)
        self.places.itemClicked.connect(self._on_place)
        body.addWidget(self.places)

        self.list = QListWidget()
        self.list.setFont(T.mono_font(9))
        self.list.setSelectionMode(
            QListWidget.SelectionMode.ExtendedSelection if self.multi else QListWidget.SelectionMode.SingleSelection
        )
        self.list.setIconSize(QSize(16, 16))
        self.list.itemDoubleClicked.connect(self._on_double)
        self.list.itemSelectionChanged.connect(self._sync_buttons)
        body.addWidget(self.list, 1)
        root.addLayout(body, 1)

        root.addWidget(hline())
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status = QLabel("")
        self.status.setFont(T.mono_font(8))
        self.status.setStyleSheet(f"color:{T.MUTED};")
        foot.addWidget(self.status, 1)
        self.btn_mkdir = Btn("新建文件夹", "ghost")
        self.btn_mkdir.setVisible(self.mode == "dir")
        self.btn_mkdir.clicked.connect(self._mkdir)
        self.btn_cancel = Btn("取消")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_ok = Btn("选择此目录" if self.mode == "dir" else "选择", "primary")
        self.btn_ok.clicked.connect(self._ok)
        foot.addWidget(self.btn_mkdir)
        foot.addWidget(self.btn_cancel)
        foot.addWidget(self.btn_ok)
        root.addLayout(foot)

        self._fill_places()
        self._navigate(self._cur)

    # -- 内部 ---------------------------------------------------------
    def _fill_places(self) -> None:
        for name, path in _places():
            item = QListWidgetItem(name)
            item.setIcon(self._ic_drive if str(path).rstrip("\\/").endswith(":") else self._ic_dir)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.places.addItem(item)

    def _mark_place(self) -> None:
        key = str(self._cur).rstrip("\\/").lower()
        for i in range(self.places.count()):
            it = self.places.item(i)
            hit = str(it.data(Qt.ItemDataRole.UserRole)).rstrip("\\/").lower() == key
            it.setSelected(hit)

    def _on_place(self, item: QListWidgetItem) -> None:
        target = item.data(Qt.ItemDataRole.UserRole)
        if target:
            self._navigate(Path(str(target)))

    def _up(self) -> None:
        parent = self._cur.parent
        if parent != self._cur and parent.is_dir():
            self._navigate(parent)

    def _on_path_entered(self) -> None:
        raw = self.path.text().strip().strip('"')
        if not raw:
            return
        p = Path(raw)
        if p.is_file() and self.mode != "dir":
            self.picked = str(p)
            self._accept()
            return
        if p.is_dir():
            self._navigate(p)

    def _accept(self) -> None:
        self.accept()

    def _cancel(self) -> None:
        self.picked = ""
        self.reject()

    def _navigate(self, path: Path) -> None:
        try:
            path = path.resolve()
        except OSError:
            pass
        if not path.is_dir():
            return
        self._cur = path
        self.path.setText(str(path))
        self.list.clear()

        folders: list[Path] = []
        files: list[Path] = []
        truncated = False
        try:
            with os.scandir(path) as it:
                for n, entry in enumerate(it):
                    if n >= _MAX_ITEMS * 4:
                        truncated = True
                        break
                    name = entry.name
                    if name.startswith("."):
                        continue
                    try:
                        is_dir = entry.is_dir()
                    except OSError:
                        continue
                    if is_dir:
                        folders.append(Path(entry.path))
                    elif self.mode != "dir" and self._match(name):
                        files.append(Path(entry.path))
        except OSError as exc:
            self.status.setText(f"无法读取：{exc.strerror or exc}")
            self._sync_buttons()
            return

        folders.sort(key=lambda p: p.name.lower())
        files.sort(key=lambda p: p.name.lower())
        parent = path.parent
        if parent != path:
            up = QListWidgetItem(self._ic_dir, "..")
            up.setData(Qt.ItemDataRole.UserRole, str(parent))
            up.setToolTip(f"返回 {parent}")
            self.list.addItem(up)
        for f in folders[:_MAX_ITEMS]:
            it = QListWidgetItem(self._ic_dir, f.name)
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            self.list.addItem(it)
        for f in files[:_MAX_ITEMS - min(len(folders), _MAX_ITEMS):]:
            it = QListWidgetItem(self._ic_file, f.name)
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            self.list.addItem(it)

        total = len(folders) + len(files)
        if 0 < total <= _MAX_ITEMS and not truncated:
            self.status.setText(f"{len(folders)} 个文件夹" + (f"，{len(files)} 个文件" if self.mode != "dir" else ""))
        elif total:
            self.status.setText(f"共 {total} 项，只列出前 {_MAX_ITEMS} 项（可直接在上方输入路径）")
        else:
            self.status.setText("这个目录是空的" if self.mode == "dir" else "没有匹配的文件")
        self._mark_place()
        self.btn_up.setEnabled(parent != path)
        self._sync_buttons()

    def _match(self, name: str) -> bool:
        if not self._patterns:
            return True
        low = name.lower()
        return any(fnmatch.fnmatch(low, pat.lower()) for pat in self._patterns)

    def _selected_paths(self) -> list[Path]:
        out: list[Path] = []
        for it in self.list.selectedItems():
            raw = it.data(Qt.ItemDataRole.UserRole)
            if raw:
                out.append(Path(str(raw)))
        return out

    def _on_double(self, item: QListWidgetItem) -> None:
        raw = item.data(Qt.ItemDataRole.UserRole)
        if not raw:
            return
        p = Path(str(raw))
        if p.is_dir():
            self._navigate(p)
        elif not self.multi:
            self.picked = str(p)
            self._accept()

    def _sync_buttons(self) -> None:
        if self.mode == "dir":
            self.btn_ok.setText("选择此目录")
            self.btn_ok.setEnabled(True)
            self.btn_ok.setToolTip("选择上方针显示的目录；在列表里选中子目录则选择那个子目录")
            return
        n = len(self.list.selectedItems())
        self.btn_ok.setEnabled(n > 0)
        self.btn_ok.setText(f"选择（{n}）" if self.multi and n > 1 else "选择")

    def _mkdir(self) -> None:
        name, ok = QInputDialog.getText(self, "新建文件夹", "文件夹名称：")
        if not ok or not name.strip():
            return
        target = self._cur / name.strip()
        try:
            target.mkdir()
        except OSError as exc:
            self.status.setText(f"创建失败：{exc.strerror or exc}")
            return
        self._navigate(self._cur)
        for i in range(self.list.count()):
            if self.list.item(i).text() == target.name:
                self.list.setCurrentRow(i)
                break

    def _ok(self) -> None:
        if self.mode == "dir":
            sel = [p for p in self._selected_paths() if p.is_dir()]
            base = sel[0] if sel else self._cur
            # 选中 ".." 时按当前目录处理，避免选择结果跳到上级
            self.picked = str(base)
        else:
            sel = [p for p in self._selected_paths() if p.is_file()]
            if not sel:
                return
            self.picked = "\n".join(str(p) for p in sel) if self.multi else str(sel[0])
        self._accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._cancel()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.path.hasFocus():
            item = self.list.currentItem()
            if item is not None and self.mode != "file":
                raw = item.data(Qt.ItemDataRole.UserRole)
                if raw:
                    p = Path(str(raw))
                    if p.is_dir():
                        self._navigate(p)
                        return
            self._ok()
            return
        if key == Qt.Key.Key_Backspace and not self.path.hasFocus():
            self._up()
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------- 对外接口
def _run(dlg: PickerDialog, kind: str, t0: float) -> str:
    """显示选择器（模态），返回结果并把耗时写进日志。"""
    dlg.raise_()
    dlg.activateWindow()
    dlg.exec()
    out = dlg.picked
    trace(kind, f"ok={bool(out)} result={(out or '-').replace(chr(10), ' | ')}", (time.perf_counter() - t0) * 1000)
    return out


def pick_dir(parent: QWidget | None, title: str, start: str | Path | None = "") -> str:
    """选择目录；取消返回空字符串。"""
    t0 = time.perf_counter()
    if native_enabled():
        out = QFileDialog.getExistingDirectory(parent, title, str(_start_dir(start)))
        trace("native_dir", f"result={out or '-'}", (time.perf_counter() - t0) * 1000)
        return out
    dlg = PickerDialog(parent, title, start, mode="dir")
    return _run(dlg, "pick_dir", t0)


def pick_file(
    parent: QWidget | None,
    title: str,
    start: str | Path | None = "",
    name_filter: str = "",
) -> str:
    """选择单个文件；取消返回空字符串。"""
    t0 = time.perf_counter()
    if native_enabled():
        out, _ = QFileDialog.getOpenFileName(parent, title, str(_start_dir(start)), name_filter or "所有文件 (*.*)")
        trace("native_file", f"result={out or '-'}", (time.perf_counter() - t0) * 1000)
        return out
    dlg = PickerDialog(parent, title, start, mode="file", name_filter=name_filter)
    return _run(dlg, "pick_file", t0)


def pick_files(
    parent: QWidget | None,
    title: str,
    start: str | Path | None = "",
    name_filter: str = "",
) -> list[str]:
    """选择多个文件；取消返回空列表。"""
    t0 = time.perf_counter()
    if native_enabled():
        files, _ = QFileDialog.getOpenFileNames(parent, title, str(_start_dir(start)), name_filter or "所有文件 (*.*)")
        trace("native_files", f"count={len(files)}", (time.perf_counter() - t0) * 1000)
        return list(files)
    dlg = PickerDialog(parent, title, start, mode="files", name_filter=name_filter)
    out = _run(dlg, "pick_files", t0)
    return [p for p in out.split("\n") if p]


def to_native(path: str | Path) -> str:
    """规范化成 Windows 反斜杠写法，写进配置更符合用户习惯。"""
    return QDir.toNativeSeparators(str(path))
