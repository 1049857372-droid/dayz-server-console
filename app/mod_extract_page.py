"""服务器功能 · 提取模组配置。

扫描模组目录（默认 ``<脚本目录>/A_Mods``），按内容把文件分成三级，把「可直接
安装」的 xml 复制到一个中转目录；类名清单只列出来给人看，不生成任何文件。
复制完再去「地图配置 → 安装经济核心文件 → 导入文件夹」选中转目录，由那边负责
校验、分流与登记——识别与安装分开，判错时最多多几个文件，不会污染服务器。

为什么不做成「一键装进服务器」见 ``mod_extract`` 模块开头的说明。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme as T
from .filedialogs import pick_dir
from .mod_extract import (
    LEVEL_CLASSLIST,
    LEVEL_INSTALL,
    LEVEL_LABEL,
    LEVEL_OTHER,
    ModFile,
    ScanResult,
    extract,
    scan,
    summarize,
)
from .tasks import Task
from .utils import open_in_explorer
from .widgets import Btn, LogConsole, Panel

ROLE_FILE = Qt.ItemDataRole.UserRole   # 子项上挂 ModFile


class ModExtractPage(QWidget):
    """扫描模组目录 → 分级 → 复制可安装文件到中转目录。"""

    def __init__(self, cfg=None, parent: QWidget | None = None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._cfg = cfg
        self._script_root: Path | None = None
        self._result: ScanResult | None = None
        self._task: Task | None = None
        self._auto_out = True          # 用户没手动改输出目录前，跟着脚本目录走

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        head = QLabel("提取模组配置")
        head.setObjectName("cfgGroup")
        head.setFont(T.mono_font(9, True))
        lay.addWidget(head)

        hint = QLabel(
            "扫描模组目录里的经济文件，按内容分三级：可直接安装的 xml（勾选后复制到中转目录）、"
            "只有类名的清单（列出数量与样例，不生成文件）、其余（交易配置 / 更新日志 / 说明书，仅列出）。\n"
            "通用名（types.xml 等）或跨模组同名会自动加模组前缀；提取完到「地图配置 → "
            "安装经济核心文件 → ＋导入文件夹」选中转目录，由那边校验并登记。"
        )
        hint.setObjectName("hintText")
        hint.setFont(T.mono_font(8))
        hint.setWordWrap(True)
        lay.addWidget(hint)

        # -- 模组目录 -------------------------------------------------
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row1.addWidget(QLabel("模组目录"))
        self.edit_src = QLineEdit()
        self.edit_src.setFont(T.mono_font(9))
        self.edit_src.setPlaceholderText("选择包含 @模组 文件夹的目录（通常就是 A_Mods）")
        row1.addWidget(self.edit_src, 1)
        self.btn_pick = Btn("选择目录")
        self.btn_scan = Btn("开始扫描", "primary")
        row1.addWidget(self.btn_pick)
        row1.addWidget(self.btn_scan)
        lay.addLayout(row1)

        # -- 结果树 ---------------------------------------------------
        self.tree = QTreeWidget()
        self.tree.setObjectName("modTree")
        self.tree.setFont(T.mono_font(9))
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["文件", "判定", "条目", "说明"])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 340)
        self.tree.setColumnWidth(1, 130)
        self.tree.setColumnWidth(2, 56)
        self.tree.header().setStretchLastSection(True)
        lay.addWidget(self.tree, 4)

        # -- 输出目录 -------------------------------------------------
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel("输出目录"))
        self.edit_out = QLineEdit()
        self.edit_out.setFont(T.mono_font(9))
        self.edit_out.setPlaceholderText("提取到这里，再从安装经济核心导入")
        self.edit_out.textEdited.connect(self._on_out_edited)
        row2.addWidget(self.edit_out, 1)
        self.btn_out = Btn("更改")
        self.btn_open = Btn("打开目录")
        row2.addWidget(self.btn_out)
        row2.addWidget(self.btn_open)
        lay.addLayout(row2)

        # -- 操作行 ---------------------------------------------------
        row3 = QHBoxLayout()
        row3.setSpacing(8)
        self.btn_all = Btn("全选可安装")
        self.btn_none = Btn("全不选")
        self.btn_do = Btn("提取选中", "primary")
        row3.addWidget(self.btn_all)
        row3.addWidget(self.btn_none)
        row3.addWidget(self.btn_do)
        row3.addStretch(1)
        self.lbl_count = QLabel("")
        self.lbl_count.setFont(T.mono_font(8))
        self.lbl_count.setStyleSheet(f"color:{T.MUTED};")
        row3.addWidget(self.lbl_count)
        lay.addLayout(row3)

        panel = Panel("操作记录", "")
        self.log = LogConsole()
        self.log.setPlaceholderText("// 点「开始扫描」…")
        panel.body.addWidget(self.log, 1)
        panel.setMinimumHeight(120)
        lay.addWidget(panel, 1)

        self.btn_pick.clicked.connect(self.choose_dir)
        self.btn_scan.clicked.connect(self.rescan)
        self.btn_out.clicked.connect(self.choose_out)
        self.btn_open.clicked.connect(self.open_out)
        self.btn_all.clicked.connect(lambda: self._set_all(True))
        self.btn_none.clicked.connect(lambda: self._set_all(False))
        self.btn_do.clicked.connect(self.do_extract)
        self.tree.itemChanged.connect(lambda *_: self._update_count())

        # 上次用过的目录优先（换了机器 / 删了目录就当没有）
        if self._cfg is not None:
            src = str(self._cfg.get("extract_mods_dir") or "")
            out = str(self._cfg.get("extract_out_dir") or "")
            if src and Path(src).is_dir():
                self.edit_src.setText(src)
            if out:
                self.edit_out.setText(out)
                self._auto_out = False

    def _remember(self) -> None:
        """把两个路径写回配置，下次打开不用重选。"""
        if self._cfg is None:
            return
        self._cfg.set("extract_mods_dir", self.edit_src.text().strip())
        self._cfg.set("extract_out_dir", self.edit_out.text().strip())
        try:
            self._cfg.save()
        except OSError:
            pass

    # -- 外部接口 -----------------------------------------------------
    def set_script_root(self, root: str | Path | None) -> None:
        """脚本目录变化时更新默认路径（用户已手改过就不覆盖）。"""
        self._script_root = Path(root) if root else None
        mods = self._default_mods_dir()
        if mods is not None and not self.edit_src.text().strip():
            self.edit_src.setText(str(mods))
        if self._auto_out and mods is not None:
            self.edit_out.setText(str(self._default_out(mods)))

    def _default_mods_dir(self) -> Path | None:
        """脚本目录可能是 dayz_server 也可能是它的外层，两个位置都试一下。"""
        if self._script_root is None:
            return None
        cands = (
            self._script_root / "A_Mods",
            self._script_root / "dayz_server" / "A_Mods",
            self._script_root.parent / "A_Mods",
        )
        for c in cands:
            if c.is_dir():
                return c
        return None

    def _default_out(self, mods_dir: Path) -> Path:
        """中转目录：优先 <脚本目录父级>/配置文件/CE_提取，其次 A_Mods 同级。"""
        if self._script_root is not None:
            conf = self._script_root.parent / "配置文件"
            if conf.is_dir():
                return conf / "CE_提取"
        return mods_dir.parent / "CE_提取"

    def _on_out_edited(self, _text: str) -> None:
        self._auto_out = False

    # -- 扫描 ---------------------------------------------------------
    def choose_dir(self) -> None:
        folder = pick_dir(self.window(), "选择模组目录（含 @模组 文件夹）", self.edit_src.text())
        if folder:
            self.edit_src.setText(folder)
            if self._auto_out:
                self.edit_out.setText(str(self._default_out(Path(folder))))
            self._remember()

    def rescan(self) -> None:
        if self._task is not None:
            return
        raw = self.edit_src.text().strip()
        if not raw:
            self.log.log("先选择模组目录（一般是脚本目录下的 A_Mods）", "warn")
            return
        root = Path(raw)
        if not root.is_dir():
            self.log.log(f"目录不存在：{root}", "error")
            return
        if self._auto_out and not self.edit_out.text().strip():
            self.edit_out.setText(str(self._default_out(root)))
        self._remember()

        self._set_busy(True)
        self.tree.clear()
        self.log.rule("扫描模组目录")
        self.log.log(f"开始扫描 {root}", "sys")
        self._task = Task(lambda progress=None: scan(root, progress), self)
        self._task.progress.connect(self._on_progress)
        self._task.done.connect(self._on_scanned)
        self._task.error.connect(self._on_error)
        self._task.start()

    def _on_progress(self, done, total, text: str) -> None:  # noqa: ANN001
        try:
            pct = int(float(done) / float(total) * 100) if total else 0
        except (TypeError, ValueError, ZeroDivisionError):
            pct = 0
        self.lbl_count.setText(f"扫描中 {max(0, min(pct, 100))}% · {text}")

    def _on_scanned(self, result) -> None:  # noqa: ANN001
        self._task = None
        self._set_busy(False)
        if not isinstance(result, ScanResult):
            self.log.log("扫描没有返回结果", "error")
            return
        self._result = result
        for line in summarize(result):
            self.log.log(line, "warn" if line.startswith("⚠") else "info")
        self._fill(result)
        n_inst = len(result.by_level(LEVEL_INSTALL))
        if result.mods == 0:
            self.log.log(
                "这个目录里没有 @模组 文件夹。选到放模组的那一层——通常是 A_Mods，"
                "或者它上一级的开服脚本目录",
                "warn",
            )
        elif n_inst:
            self.log.log(f"勾选需要的文件后点「提取选中」（默认已全选 {n_inst} 个）", "dim")
        else:
            self.log.log("没有找到可直接安装的经济文件", "warn")

    def _on_error(self, message: str) -> None:
        self._task = None
        self._set_busy(False)
        self.log.log(f"扫描失败：{message}", "error")

    def _set_busy(self, on: bool) -> None:
        for b in (self.btn_scan, self.btn_pick, self.btn_do, self.btn_all, self.btn_none):
            b.setEnabled(not on)

    # -- 结果树 -------------------------------------------------------
    def _fill(self, res: ScanResult) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        by_mod: dict[str, list[ModFile]] = {name: [] for name in (res.mod_names or [])}
        for f in res.files:
            by_mod.setdefault(f.mod, []).append(f)

        for mod in sorted(by_mod, key=str.lower):
            files = by_mod[mod]
            n_inst = sum(1 for f in files if f.level == LEVEL_INSTALL)
            n_list = sum(1 for f in files if f.level == LEVEL_CLASSLIST)
            if files:
                brief = f"{n_inst} 可装"
                if n_list:
                    brief += f" · {n_list} 清单"
            else:
                brief = "无可读文件"
            top = QTreeWidgetItem([mod, brief, "", ""])
            top.setFont(0, T.mono_font(9, True))
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable
                         | Qt.ItemFlag.ItemIsAutoTristate)
            top.setCheckState(0, Qt.CheckState.Checked if n_inst else Qt.CheckState.Unchecked)
            if not n_inst:
                top.setForeground(0, QBrush(QColor(T.MUTED)))
                top.setForeground(1, QBrush(QColor(T.MUTED)))
            if not files:
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                top.setToolTip(0, "这个模组里只有 pbo / 贴图 / 脚本，没有可读的 xml 或 txt")

            for f in sorted(files, key=lambda x: (x.level != LEVEL_INSTALL, x.rel.lower())):
                child = QTreeWidgetItem([
                    Path(f.rel).name, LEVEL_LABEL.get(f.level, f.level),
                    str(f.items or ""), f.reason,
                ])
                child.setData(0, Qt.ItemDataRole.UserRole, f)
                if f.level == LEVEL_INSTALL:
                    child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0, Qt.CheckState.Checked)
                    child.setToolTip(
                        0, f"{f.path}\n\n落盘名：{f.target or f.path.name}"
                        + ("\n（导入时会自动修复格式问题）" if f.fixable else "")
                    )
                else:
                    child.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    if f.level == LEVEL_OTHER:
                        for col in range(4):
                            child.setForeground(col, QBrush(QColor(T.MUTED)))
                    tip = str(f.path)
                    if f.samples:
                        tip += "\n\n前几个类名：\n" + "\n".join(f"  {s}" for s in f.samples)
                    child.setToolTip(0, tip)
                top.addChild(child)

            self.tree.addTopLevelItem(top)
            top.setExpanded(n_inst > 0 or n_list > 0)

        # 「说明」列内容可能很长，给个最小宽度
        self.tree.setColumnWidth(3, 260)
        self.tree.blockSignals(False)
        self._update_count()

    def _set_all(self, on: bool) -> None:
        self.tree.blockSignals(True)
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                f = ch.data(0, Qt.ItemDataRole.UserRole)
                if isinstance(f, ModFile) and f.level == LEVEL_INSTALL:
                    ch.setCheckState(0, state)
        self.tree.blockSignals(False)
        self._update_count()

    def _checked(self) -> list[ModFile]:
        out: list[ModFile] = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                f = ch.data(0, Qt.ItemDataRole.UserRole)
                if (isinstance(f, ModFile) and f.level == LEVEL_INSTALL
                        and ch.checkState(0) == Qt.CheckState.Checked):
                    out.append(f)
        return out

    def _update_count(self) -> None:
        total = len(self._result.by_level(LEVEL_INSTALL)) if self._result else 0
        self.lbl_count.setText(f"已选 {len(self._checked())} / {total} 个可安装文件")

    # -- 提取 ---------------------------------------------------------
    def choose_out(self) -> None:
        folder = pick_dir(self.window(), "选择输出目录", self.edit_out.text())
        if folder:
            self.edit_out.setText(folder)
            self._auto_out = False

    def open_out(self) -> None:
        raw = self.edit_out.text().strip()
        if raw and Path(raw).is_dir():
            open_in_explorer(Path(raw))
        else:
            self.log.log("输出目录还不存在，先提取一次", "dim")

    def do_extract(self) -> None:
        files = self._checked()
        if not files:
            self.log.log("没有勾选任何可安装文件", "warn")
            return
        raw = self.edit_out.text().strip()
        if not raw:
            self.log.log("先指定输出目录", "warn")
            return
        out = Path(raw)
        self.log.rule("提取选中文件")
        res = extract(files, out)
        for src, dest in res.copied:
            self.log.log(f"复制 {src.name} → {dest.relative_to(out)}", "ok")
        for s in res.skipped:
            self.log.log(f"跳过 {s}", "dim")
        for e in res.errors:
            self.log.log(f"失败 {e}", "error")
        if res.copied:
            self._remember()
            self.log.log(f"完成：复制 {len(res.copied)} 个文件 → {out}", "ok")
            self.log.log(
                "下一步：地图配置 → 安装经济核心文件 → ＋导入文件夹 → 选上面这个目录",
                "sys",
            )
            self._auto_out = False
