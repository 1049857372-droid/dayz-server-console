"""地图配置 ·「动物事件」可视化面板：左侧动物事件表 + 右侧四页签。

  动物事件表 每行 = 一条动物事件（组名：四块内容合一的软件内部索引），初始为空、
           不读原版事件；新建 / 关联时都要先给组名；
           行标颜色：缺项 = 黄，草稿 = 灰，完整 = 正文色；悬停看详情；
           底部「新建」三选一：新建（空白组）/ 识别预设模组（扫描已挂载的预设模组里的狗狗事件，
           起组名后点「添加」一键复制活动区域并写入两处引入）/ 关联（选 @DayZ-Dog 模组目录自动识别四块内容）
  ① 动物事件       事件卡片（可折叠）：事件名 / 目标数 / 最少 / 最多 / 生命期 / 半径 / flags /
                    动物列表（类名 + 最少 / 最多）；保存 → 新事件写 MOD_events/BM_animal_events.xml
                    并登记 cfgeconomycore.xml（已登记在别处的同名事件就地更新原文件）
  ② 动物活动区域   领地卡片（可折叠）：颜色 + 每个区域 X / Z / 半径；保存 → 整份写入
                    env/dog_territories.xml（写前备份）
  ③ 事件的引入     cfgeventspawns.xml 片段 <event name="…" />；保存 → **写入型合并**：
                    追加到 </eventposdef> 之前（同名已存在跳过），其余内容逐字节保留
  ④ 文件的引入     cfgenvironment.xml 片段 <file path="env/dog_territories.xml" /> +
                    <territory type="Herd" name="WildDog" behavior="DZWolfGroupBeh">…</territory>；
                    保存 → **写入型合并**：写进 <territories>（同 path 的 file 跳过，
                    同名 territory 原地替换，其余内容逐字节保留）

纯逻辑（解析 / 校验 / 生成文本 / 备份写盘 / 清单 / 删除）在 ``animal_event.py``。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import animal_event as AE
from . import snapshots
from . import theme_v2 as T
from . import vehicle_event as VE
from .vehicle_page import (
    _ClickLabel,
    _OptionCard,
    _SugCombo,
    _confirm_text,
    _errors_text,
    _make_tab_page,
)
from .wheel_guard import ensure_wheel_guard
from .widgets import Btn, TabStrip

TAB_LABELS = ["动物事件", "动物活动区域", "事件的引入", "文件的引入"]

_YES_NO = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No


def _copy_draft(d: AE.EventDraft) -> AE.EventDraft:
    return AE.EventDraft(
        name=str(d.name or ""),
        children=[AE.AnimalPick(c.cls, int(c.mn), int(c.mx), int(c.lootmin), int(c.lootmax))
                  for c in d.children],
        nominal=int(d.nominal), mn=int(d.mn), mx=int(d.mx),
        lifetime=int(d.lifetime), restock=int(d.restock),
        saferadius=int(d.saferadius), distanceradius=int(d.distanceradius),
        cleanupradius=int(d.cleanupradius),
        deletable=int(d.deletable), init_random=int(d.init_random),
        remove_damaged=int(d.remove_damaged),
        position=str(d.position or "fixed"), limit=str(d.limit or "mixed"),
        active=int(d.active), extra=list(d.extra or []))


def _copy_territories(terrs: list[AE.Territory]) -> list[AE.Territory]:
    return [AE.Territory(color=str(t.color or "3556750600"),
                         zones=[AE.Zone(**vars(z)) for z in t.zones]) for t in terrs]


# ------------------------------------------------------------------ 弹窗
class _NameDialog(QDialog):
    """新建动物事件前先起个组名（动物事件表里显示的组名，内部索引用）。"""

    def __init__(self, parent: QWidget | None = None, title: str = "新建动物事件",
                 initial: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.name = ""
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QLabel("给这个动物事件起个名字（组名）")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        tip = QLabel("一组动物事件（事件文件 + 动物活动区域 + 事件的引入 + 文件的引入）"
                     "在动物事件表里按组名显示；组名只记在软件内部索引（BM_animal_events.json），"
                     "不写进游戏文件。")
        tip.setObjectName("veMini")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.ed_name = QLineEdit(initial)
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 WildDog / 狗狗事件")
        self.ed_name.setToolTip("动物事件名称（组名，必填）")
        v.addWidget(self.ed_name)
        self.err = QLabel("")
        self.err.setObjectName("veMini")
        self.err.setStyleSheet(f"color:{T.WARN};")
        self.err.setVisible(False)
        v.addWidget(self.err)
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addStretch(1)
        cancel = Btn("取消", "plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.btn_ok = Btn("确定", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._on_ok)
        row.addWidget(self.btn_ok)
        v.addLayout(row)
        self.resize(440, 215)

    def _on_ok(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            self.err.setText("先填动物事件名称（组名，例如 WildDog），再点「确定」。")
            self.err.setVisible(True)
            self.ed_name.setFocus()
            return
        self.name = name
        self.accept()


class _NewModeDialog(QDialog):
    """点「新建」后先选：新建（空白）/ 识别预设模组 / 关联（选 @DayZ-Dog 模组目录自动识别）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新建动物事件")
        self.setModal(True)
        self.choice: str | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        head = QLabel("怎么建立这个动物事件？")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        self.opt_new = _OptionCard(
            "新建",
            "从空白开始：填事件名 / 动物列表 → 填动物活动区域 → 填事件的引入 → 填文件的引入，逐项保存。")
        self.opt_new.clicked.connect(lambda: self._pick("new"))
        v.addWidget(self.opt_new)
        self.opt_preset = _OptionCard(
            "识别预设模组",
            "扫描当前已挂载的模组，识别匹配当前地图的动物事件；起组名后点「添加」，"
            "事件文件可按需勾选安装。")
        self.opt_preset.clicked.connect(lambda: self._pick("preset"))
        v.addWidget(self.opt_preset)
        self.opt_link = _OptionCard(
            "关联模组目录",
            "手动选 @DayZ-Dog 模组根目录（或它的 dog_territories 目录）：自动识别事件文件、"
            "匹配当前地图的活动区域文件、事件引入与文件引入，载入四页签逐项检查后保存。")
        self.opt_link.clicked.connect(lambda: self._pick("link"))
        v.addWidget(self.opt_link)
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addStretch(1)
        cancel = Btn("取消", "plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        v.addLayout(row)
        self.resize(500, 340)

    def _pick(self, mode: str) -> None:
        self.choice = mode
        self.accept()


class _LinkDogDialog(QDialog):
    """「关联」：选 @DayZ-Dog 模组目录（或 dog_territories 目录），自动识别四块内容。"""

    def __init__(self, parent: QWidget | None = None, map_name: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("关联动物模组目录")
        self.setModal(True)
        self._map_name = map_name
        self._info: dict | None = None
        self._auto_name = ""
        self.payload: dict | None = None

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QLabel("关联已有动物模组（例如 @DayZ-Dog）")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        tip = QLabel("选模组根目录（里面有 dog_territories 子目录）或直接选 dog_territories 目录；"
                     "自动识别 events.xml（动物事件）、cfgeventspawns.xml（事件的引入）、"
                     "cfgenvironment.xml（文件的引入）和 dog_territories_<地图>.xml（动物活动区域，"
                     "优先匹配当前地图）。")
        tip.setObjectName("veMini")
        tip.setWordWrap(True)
        v.addWidget(tip)

        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(6)
        lab1 = QLabel("组名")
        lab1.setObjectName("veFieldLab")
        r1.addWidget(lab1)
        self.ed_name = QLineEdit()
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 WildDog")
        self.ed_name.setToolTip("动物事件表里显示的组名（只记在软件内部索引里）")
        r1.addWidget(self.ed_name, 1)
        v.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(6)
        lab2 = QLabel("模组目录")
        lab2.setObjectName("veFieldLab")
        r2.addWidget(lab2)
        self.ed_dir = QLineEdit()
        self.ed_dir.setObjectName("veInput")
        self.ed_dir.setPlaceholderText("例如 …/!Workshop/@DayZ-Dog 或 …/@DayZ-Dog/dog_territories")
        self.ed_dir.setToolTip("选 @DayZ-Dog 根目录或它的 dog_territories 目录")
        r2.addWidget(self.ed_dir, 1)
        self.btn_browse = Btn("浏览…", "plain")
        self.btn_browse.setToolTip("选择动物模组目录")
        self.btn_browse.clicked.connect(self._browse)
        r2.addWidget(self.btn_browse)
        v.addLayout(r2)

        r3 = QHBoxLayout()
        r3.setContentsMargins(0, 0, 0, 0)
        r3.setSpacing(6)
        lab3 = QLabel("活动区域文件")
        lab3.setObjectName("veFieldLab")
        r3.addWidget(lab3)
        self.cmb_terr = QComboBox()
        self.cmb_terr.setObjectName("veInput")
        self.cmb_terr.setEnabled(False)
        self.cmb_terr.setToolTip("dog_territories_<地图>.xml：优先自动选中匹配当前地图的那一份，可手动改选")
        r3.addWidget(self.cmb_terr, 1)
        v.addLayout(r3)

        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("veMini")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setMinimumHeight(84)
        self.lbl_info.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        v.addWidget(self.lbl_info)

        self.err = QLabel("")
        self.err.setObjectName("veMini")
        self.err.setStyleSheet(f"color:{T.WARN};")
        self.err.setVisible(False)
        v.addWidget(self.err)

        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addStretch(1)
        cancel = Btn("取消", "plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.btn_ok = Btn("确定", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.setEnabled(False)
        self.btn_ok.clicked.connect(self._on_ok)
        row.addWidget(self.btn_ok)
        v.addLayout(row)

        self.ed_dir.textChanged.connect(self._detect)
        self.cmb_terr.currentIndexChanged.connect(self._on_terr_changed)
        self.resize(600, 400)

    def _browse(self) -> None:
        start = self.ed_dir.text().strip()
        d = QFileDialog.getExistingDirectory(self, "选择动物模组目录（@DayZ-Dog 或其 dog_territories）", start)
        if d:
            self.ed_dir.setText(d)

    def _detect(self, *_a) -> None:
        text = self.ed_dir.text().strip()
        info = AE.resolve_dog_dir(text, self._map_name) if text else None
        self._info = info
        self.cmb_terr.blockSignals(True)
        self.cmb_terr.clear()
        if info is None:
            self.cmb_terr.setEnabled(False)
            self.btn_ok.setEnabled(False)
            self.lbl_info.setText(
                "没识别到动物模组目录：请选 @DayZ-Dog 根目录（里面应有 dog_territories 子目录），"
                "或它的 dog_territories 目录。" if text else "请选择模组目录（例如 @DayZ-Dog）。")
            self.cmb_terr.blockSignals(False)
            return
        cands = info.get("territories") or []
        for suffix, p, matched in cands:
            self.cmb_terr.addItem(p.name + ("（匹配当前地图）" if matched else ""), str(p))
        self.cmb_terr.setEnabled(bool(cands))
        if cands:
            self.cmb_terr.setCurrentIndex(0)
            info["territory"] = Path(cands[0][1])
        self.cmb_terr.blockSignals(False)
        if not self.ed_name.text().strip() and not self._auto_name:
            ev_names: list[str] = []
            if info.get("events") is not None:
                try:
                    ev_names = [d.name for d in AE.parse_event_defs(AE._read_text(info["events"]))]
                except (OSError, UnicodeDecodeError):
                    ev_names = []
            fallback = info["base"].parent.name.lstrip("@") or "WildDog"
            self._auto_name = AE.suggest_territory_name(ev_names, fallback)
            self.ed_name.setText(self._auto_name)
        self._refresh_info()

    def _on_terr_changed(self, *_a) -> None:
        if self._info is not None:
            p = self.cmb_terr.currentData()
            if p:
                self._info["territory"] = Path(str(p))
        self._refresh_info()

    def _refresh_info(self) -> None:
        info = self._info
        if info is None:
            return
        bits: list[str] = []
        has = False
        evs: list[AE.EventDraft] = []
        if info.get("events") is not None:
            try:
                evs = AE.parse_event_defs(AE._read_text(info["events"]))
            except (OSError, UnicodeDecodeError):
                evs = []
            has = has or bool(evs)
            bits.append(f"事件文件 {info['events'].name}：{len(evs)} 个事件"
                        + (f"（{'、'.join(d.name for d in evs[:4])}）" if evs else ""))
        else:
            bits.append("事件文件：未找到 events.xml")
        tp = info.get("territory")
        if tp is not None:
            ts = AE.read_territories(tp)
            has = has or bool(ts)
            bits.append(f"活动区域 {Path(tp).name}：{len(ts)} 个领地 / "
                        f"{sum(len(t.zones) for t in ts)} 个区域")
        else:
            bits.append("活动区域：没有 dog_territories_*.xml")
        if info.get("coords") is not None:
            try:
                coords = AE.parse_coord_snippet(AE._read_text(info["coords"]))
            except (OSError, UnicodeDecodeError):
                coords = []
            has = has or bool(coords)
            bits.append(f"事件的引入 {info['coords'].name}：{len(coords)} 条"
                        + (f"（{'、'.join(c.name for c in coords[:4])}）" if coords else ""))
        else:
            bits.append("事件的引入：未找到 cfgeventspawns.xml")
        if info.get("env") is not None:
            try:
                files, terrs = AE.parse_env_snippet(AE._read_text(info["env"]))
            except (OSError, UnicodeDecodeError):
                files, terrs = [], []
            has = has or bool(files or terrs)
            bits.append(f"文件的引入 {info['env'].name}：{len(files)} 个文件 + {len(terrs)} 个领地"
                        + (f"（{'、'.join(t.name for t in terrs[:3])}）" if terrs else ""))
        else:
            bits.append("文件的引入：未找到 cfgenvironment.xml")
        self.lbl_info.setText("\n".join("· " + b for b in bits))
        self.btn_ok.setEnabled(bool(has))

    def _on_ok(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            self.err.setText("先填组名（动物事件表里显示的名称，例如 WildDog）。")
            self.err.setVisible(True)
            self.ed_name.setFocus()
            return
        if self._info is None:
            self.err.setText("请先选择能识别的动物模组目录。")
            self.err.setVisible(True)
            return
        self.payload = {"name": name, "info": self._info}
        self.accept()


class _PresetDogDialog(QDialog):
    """「识别预设模组」：扫描当前已挂载（预设）模组里的狗狗类动物事件 → 起组名 → 点「添加」。

    只认 dog_territories 那一套（活动区域文件 + events.xml + cfgeventspawns.xml +
    cfgenvironment.xml 且 env 引用了这份活动区域）；只取与当前地图匹配的那一份，
    以及引用它的那一条事件引入 / 文件引入 / 领地。识别结果不完整或没识别到都不允许添加。
    """

    def __init__(self, parent: QWidget | None = None, map_name: str = "",
                 mods: list[tuple[str, Path]] | None = None,
                 disk_defs: dict | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("识别预设模组里的动物事件")
        self.setModal(True)
        self._map_name = map_name
        self._mods = list(mods or [])
        self._disk_defs = dict(disk_defs or {})
        self.found, self.skipped = AE.scan_preset_dog_mods(self._mods, map_name, self._disk_defs)
        self._auto_name = ""
        self.payload: dict | None = None

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QLabel("识别预设模组里的动物事件")
        head.setObjectName("veCardTitle")
        v.addWidget(head)
        tip = QLabel(
            "扫描当前已挂载的模组，只识别带 dog_territories 配置且匹配当前地图的动物事件；"
            "点「添加」写入活动区域与两处引入，事件文件按下方勾选决定是否安装。")
        tip.setObjectName("veMini")
        tip.setWordWrap(True)
        v.addWidget(tip)

        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(6)
        lab1 = QLabel("组名")
        lab1.setObjectName("veFieldLab")
        r1.addWidget(lab1)
        self.ed_name = QLineEdit()
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 WildDog")
        self.ed_name.setToolTip("动物事件表里显示的组名（只记在软件内部索引里）")
        r1.addWidget(self.ed_name, 1)
        v.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(6)
        lab2 = QLabel("识别结果")
        lab2.setObjectName("veFieldLab")
        r2.addWidget(lab2)
        self.cmb_mod = QComboBox()
        self.cmb_mod.setObjectName("veInput")
        self.cmb_mod.setToolTip("从当前已挂载（预设）模组里识别到的狗狗类动物事件；多个时可切换")
        r2.addWidget(self.cmb_mod, 1)
        v.addLayout(r2)

        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("veMini")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setMinimumHeight(140)
        self.lbl_info.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        v.addWidget(self.lbl_info, 1)

        self.cb_event = QCheckBox("安装事件文件（写入 MOD_events 并登记经济核心）")
        self.cb_event.setChecked(True)
        self.cb_event.toggled.connect(self._on_event_install_toggled)
        v.addWidget(self.cb_event)

        self.err = QLabel("")
        self.err.setObjectName("veMini")
        self.err.setStyleSheet(f"color:{T.WARN};")
        self.err.setVisible(False)
        v.addWidget(self.err)

        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addStretch(1)
        cancel = Btn("取消", "plain")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.btn_ok = Btn("添加", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.setEnabled(False)
        self.btn_ok.clicked.connect(self._on_ok)
        row.addWidget(self.btn_ok)
        v.addLayout(row)

        if self.found:
            for c in self.found:
                self.cmb_mod.addItem(
                    f"{c.mod} · {c.territory_path.name} · {'、'.join(c.event_names)}", c.mod)
            self.cmb_mod.setEnabled(len(self.found) > 1)
            self.cmb_mod.currentIndexChanged.connect(self._on_mod_changed)
        else:
            self.cmb_mod.addItem("（没有识别到）")
            self.cmb_mod.setEnabled(False)
        self._on_mod_changed()
        self.resize(640, 450)

    def _current(self) -> AE.DogModCandidate | None:
        if not self.found:
            return None
        idx = self.cmb_mod.currentIndex()
        return self.found[idx] if 0 <= idx < len(self.found) else None

    def _want_install_event(self) -> bool:
        """这次添加是否安装事件文件：已在经济核心的不用装；没装的看勾选。"""
        c = self._current()
        if c is None:
            return False
        if c.events_installed:
            return True
        return self.cb_event.isChecked()

    def _on_event_install_toggled(self, *_a) -> None:
        c = self._current()
        if c is None:
            return
        self.lbl_info.setText(AE.describe_dog_candidate(c, install_event=self._want_install_event()))

    def _on_mod_changed(self, *_a) -> None:
        c = self._current()
        if c is None:
            self.lbl_info.setText(
                f"未在当前已挂载的 {len(self._mods)} 个模组中识别到匹配当前地图的动物事件。\n"
                "请确认当前预设已套用，且模组带有 dog_territories 配置。")
            self.cb_event.setVisible(False)
            self.btn_ok.setEnabled(False)
            return
        self.cb_event.blockSignals(True)
        self.cb_event.setVisible(True)
        if c.events_installed:
            self.cb_event.setChecked(True)
            self.cb_event.setEnabled(False)
            self.cb_event.setStyleSheet(f"color:{T.TEXT_DIM};")
            self.cb_event.setText("安装事件文件（已在经济核心，无需安装）")
            self.cb_event.setToolTip(
                f"事件已在经济核心：{c.disk_event_file or '已登记'}；添加时直接关联，不重写事件文件")
        else:
            self.cb_event.setEnabled(True)
            self.cb_event.setStyleSheet("")
            self.cb_event.setChecked(True)
            self.cb_event.setText("安装事件文件（写入 MOD_events 并登记经济核心）")
            self.cb_event.setToolTip(
                "勾选：添加时把事件写入 MOD_events/BM_animal_events.xml 并登记经济核心；"
                "取消：只复制活动区域并写两处引入，不安装事件文件")
        self.cb_event.blockSignals(False)
        self.lbl_info.setText(AE.describe_dog_candidate(c, install_event=self._want_install_event()))
        self.btn_ok.setEnabled(True)
        if not self.ed_name.text().strip() and not self._auto_name:
            fallback = (c.mod or "").lstrip("@") or "WildDog"
            self._auto_name = AE.suggest_territory_name(c.event_names, fallback)
            self.ed_name.setText(self._auto_name)

    def _on_ok(self) -> None:
        c = self._current()
        if c is None:
            self.err.setText("没有识别到可添加的动物事件。")
            self.err.setVisible(True)
            return
        name = self.ed_name.text().strip()
        if not name:
            self.err.setText("先填组名（动物事件表里显示的名称，例如 WildDog）。")
            self.err.setVisible(True)
            self.ed_name.setFocus()
            return
        self.payload = {"name": name, "cand": c, "install_event": self._want_install_event()}
        self.accept()


# ------------------------------------------------------------------ 卡片：动物事件
class _AnimalEventCard(QFrame):
    """动物事件卡片：默认折叠（标题 + 摘要），点事件名 / 箭头才建编辑控件。

    saved=True：已写入事件文件（事件名只读、不能移除卡片，只可改数量 / 参数 / 动物）；
    saved=False：新建 / 关联载入 / 刚「添加事件」的事件（事件名可改，可移除卡片）。
    折叠时不建控件，数据以 to_draft() 为准（折叠时返回初始值）。
    """
    changed = Signal()
    removed = Signal(object)

    def __init__(self, page: "AnimalEventPage", draft: AE.EventDraft, saved: bool = False) -> None:
        super().__init__()
        self.setObjectName("veSubCard")
        self.page = page
        self.saved = bool(saved)
        self._loading = True
        self._built = False
        self.expanded = False
        self.body: QWidget | None = None
        self.animal_box: QVBoxLayout | None = None
        self.ed_name: QLineEdit | None = None
        self.sp_nominal: QSpinBox | None = None
        self.sp_min: QSpinBox | None = None
        self.sp_max: QSpinBox | None = None
        self.sp_life: QSpinBox | None = None
        self.sp_safe: QSpinBox | None = None
        self.sp_dist: QSpinBox | None = None
        self.sp_cleanup: QSpinBox | None = None
        self.sp_restock: QSpinBox | None = None
        self.cb_del: QCheckBox | None = None
        self.cb_rand: QCheckBox | None = None
        self.cb_dmg: QCheckBox | None = None
        self.cb_active: QCheckBox | None = None
        self.btn_del: Btn | None = None
        self.animal_rows: list[dict] = []
        self._seed = _copy_draft(draft)

        v = QVBoxLayout(self)
        self._vlay = v
        v.setContentsMargins(10, 6, 10, 7)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.btn_toggle = Btn("▾", "mini")
        self.btn_toggle.setFixedSize(24, 22)
        self.btn_toggle.setToolTip("展开 / 收起这个事件的编辑内容")
        self.btn_toggle.clicked.connect(self._toggle)
        head.addWidget(self.btn_toggle)
        self.lbl_title = _ClickLabel("")
        self.lbl_title.setObjectName("veVehName")
        self.lbl_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_title.setToolTip("点事件名展开 / 收起（事件名、数量、刷新参数、flags、动物列表）")
        self.lbl_title.clicked.connect(self._toggle)
        head.addWidget(self.lbl_title)
        self.tag = QLabel("已写入" if self.saved else "未写入")
        self.tag.setObjectName("veTag")
        self.tag.setStyleSheet(f"color:{T.TEXT_DIM if self.saved else T.ACCENT};")
        self.tag.setToolTip(
            "这个事件已写进事件文件：事件名不可改，改数量 / 参数 / 动物保存后原地更新"
            if self.saved else
            "这个事件还没写入：保存后新事件进 MOD_events/BM_animal_events.xml（已登记的同名事件就地更新）")
        head.addWidget(self.tag)
        head.addStretch(1)
        self.mini = QLabel("")
        self.mini.setObjectName("veMini")
        head.addWidget(self.mini)
        v.addLayout(head)

        self._loading = False
        self.refresh_mini()
        self.set_expanded(False)

    def _title(self) -> str:
        nm = self.ed_name.text().strip() if self.ed_name is not None else self._seed.name
        return f"动物事件 · {nm}" if nm else "动物事件 ·（未命名）"

    def _ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        self.setUpdatesEnabled(False)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 2, 0, 0)
        bv.setSpacing(6)
        pg = self.page

        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(5)
        r1.addWidget(pg._lab("事件名", "veFieldLab"))
        self.ed_name = QLineEdit(self._seed.name)
        self.ed_name.setObjectName("veInput")
        self.ed_name.setPlaceholderText("例如 AnimalWildDog")
        self.ed_name.setMinimumWidth(130)
        r1.addWidget(self.ed_name, 1)
        r1.addWidget(pg._lab("目标数", "veMini"))
        self.sp_nominal = pg._num_spin(self._seed.nominal, 0, 9999,
                                       "事件希望维持的刷新总数（nominal）", 58)
        r1.addWidget(self.sp_nominal)
        r1.addWidget(pg._lab("最少", "veMini"))
        self.sp_min = pg._num_spin(self._seed.mn, 0, 9999, "事件刷新数量下限（min）", 52)
        r1.addWidget(self.sp_min)
        r1.addWidget(pg._lab("最多", "veMini"))
        self.sp_max = pg._num_spin(self._seed.mx, 0, 9999, "事件刷新数量上限（max）", 52)
        r1.addWidget(self.sp_max)
        if self.saved:
            self.ed_name.setReadOnly(True)
            self.ed_name.setToolTip("已写入的事件名不可改（要换名请新建事件、删除旧事件）")
        else:
            self.ed_name.setToolTip(
                "事件名（只能用字母 / 数字 / 下划线）；已在事件文件里的同名事件会就地更新")
            self.btn_del = Btn("移除事件", "mini")
            self.btn_del.setToolTip("从这个动物事件里移除这个新事件（还没写入磁盘）")
            self.btn_del.clicked.connect(lambda: self.removed.emit(self))
            r1.addWidget(self.btn_del)
        bv.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(5)
        r2.addWidget(pg._lab("生命期", "veMini"))
        self.sp_life = pg._num_spin(self._seed.lifetime, 0, 99999999,
                                    "刷出来多久后清理（lifetime，秒）", 72)
        r2.addWidget(self.sp_life)
        r2.addWidget(pg._lab("安全半径", "veMini"))
        self.sp_safe = pg._num_spin(self._seed.saferadius, 0, 99999,
                                    "玩家安全距离（saferadius）", 64)
        r2.addWidget(self.sp_safe)
        r2.addWidget(pg._lab("距离半径", "veMini"))
        self.sp_dist = pg._num_spin(self._seed.distanceradius, 0, 99999,
                                    "刷新距离半径（distanceradius）", 64)
        r2.addWidget(self.sp_dist)
        r2.addWidget(pg._lab("清理半径", "veMini"))
        self.sp_cleanup = pg._num_spin(self._seed.cleanupradius, 0, 99999,
                                       "清理半径（cleanupradius）", 64)
        r2.addWidget(self.sp_cleanup)
        r2.addStretch(1)
        bv.addLayout(r2)

        r3 = QHBoxLayout()
        r3.setContentsMargins(0, 0, 0, 0)
        r3.setSpacing(8)
        r3.addWidget(pg._lab("刷新间隔", "veMini"))
        self.sp_restock = pg._num_spin(self._seed.restock, 0, 999999,
                                       "补刷间隔（restock，秒）", 64)
        r3.addWidget(self.sp_restock)
        self.cb_del = QCheckBox("可删除")
        self.cb_del.setObjectName("veChk")
        self.cb_del.setToolTip("flags deletable：玩家能否删除这个事件的实体")
        self.cb_del.setChecked(bool(self._seed.deletable))
        r3.addWidget(self.cb_del)
        self.cb_rand = QCheckBox("初始随机")
        self.cb_rand.setObjectName("veChk")
        self.cb_rand.setToolTip("flags init_random：刷新时是否随机位置")
        self.cb_rand.setChecked(bool(self._seed.init_random))
        r3.addWidget(self.cb_rand)
        self.cb_dmg = QCheckBox("移除损坏")
        self.cb_dmg.setObjectName("veChk")
        self.cb_dmg.setToolTip("flags remove_damaged：实体损坏后是否移除")
        self.cb_dmg.setChecked(bool(self._seed.remove_damaged))
        r3.addWidget(self.cb_dmg)
        self.cb_active = QCheckBox("启用")
        self.cb_active.setObjectName("veChk")
        self.cb_active.setToolTip("active：1 = 启用这个事件，0 = 停用")
        self.cb_active.setChecked(bool(self._seed.active))
        r3.addWidget(self.cb_active)
        r3.addStretch(1)
        bv.addLayout(r3)

        h2 = QHBoxLayout()
        h2.setContentsMargins(0, 2, 0, 0)
        h2.setSpacing(6)
        h2.addWidget(pg._lab("动物列表", "veFieldLab"))
        h2.addWidget(pg._lab("类名可下拉选现有动物，也可直接输入", "veMini"))
        h2.addStretch(1)
        self.btn_add_animal = Btn("＋ 添加动物", "plain")
        self.btn_add_animal.setToolTip("再加一种这个事件会刷的动物")
        self.btn_add_animal.clicked.connect(self._on_add_animal)
        h2.addWidget(self.btn_add_animal)
        bv.addLayout(h2)

        self.animal_box = QVBoxLayout()
        self.animal_box.setContentsMargins(0, 0, 0, 0)
        self.animal_box.setSpacing(4)
        bv.addLayout(self.animal_box)

        self.body = body
        self._vlay.addWidget(body)
        seeds = self._seed.children or [AE.AnimalPick("", 0, 1, 0, 0)]
        for c in seeds:
            self._add_animal_widget(c.cls, c.mn, c.mx, c.lootmin, c.lootmax)
        self.ed_name.textChanged.connect(self._on_name_changed)
        for sp in (self.sp_nominal, self.sp_min, self.sp_max, self.sp_life, self.sp_safe,
                   self.sp_dist, self.sp_cleanup, self.sp_restock):
            sp.valueChanged.connect(self._emit)
        for cb in (self.cb_del, self.cb_rand, self.cb_dmg, self.cb_active):
            cb.toggled.connect(self._emit)
        self.setUpdatesEnabled(True)

    def _add_animal_widget(self, cls: str = "", mn: int = 0, mx: int = 1,
                           lootmin: int = 0, lootmax: int = 0) -> dict:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(5)
        combo = _SugCombo(self.page._animal_model, "动物类名，例如 Doggo_Wild1")
        combo.setCurrentIndex(-1)
        combo.setEditText(cls)
        combo.setToolTip("动物类名；下拉里是现有动物事件用过的类名，也可直接输入新类名（如 Doggo_Wild1）")
        h.addWidget(combo, 1)
        h.addWidget(self.page._lab("最少", "veMini"))
        sp_min = self.page._num_spin(mn, 0, 999, "这种动物最少刷几只（child 的 min）", 52)
        h.addWidget(sp_min)
        h.addWidget(self.page._lab("最多", "veMini"))
        sp_max = self.page._num_spin(mx, 0, 999, "这种动物最多刷几只（child 的 max）", 52)
        h.addWidget(sp_max)

        row: dict = {"widget": w, "combo": combo, "min": sp_min, "max": sp_max,
                     "lootmin": int(lootmin), "lootmax": int(lootmax)}
        btn = self.page._del_btn("移除这种动物", lambda _=False, r=row: self._remove_animal(r))
        row["del"] = btn
        h.addWidget(btn)
        combo.editTextChanged.connect(self._emit)
        sp_min.valueChanged.connect(self._emit)
        sp_max.valueChanged.connect(self._emit)
        self.animal_box.addWidget(w)
        self.animal_rows.append(row)
        return row

    def _toggle(self) -> None:
        self.set_expanded(not self.expanded)

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on:
            self._ensure_built()
        self.expanded = on
        if self.body is not None:
            self.body.setVisible(on)
        self.btn_toggle.setText("▾" if on else "▸")
        self.mini.setVisible(not on)
        if not on:
            self.refresh_mini()

    def _emit(self, *_a) -> None:
        if self._loading:
            return
        self.refresh_mini()
        self.changed.emit()

    def _on_name_changed(self, _text: str) -> None:
        self._emit()

    def refresh_mini(self) -> None:
        d = self.to_draft()
        n = sum(1 for a in d.children if (a.cls or "").strip())
        self.lbl_title.setText(self._title())
        self.mini.setText(f"动物 {n} 种 · 目标 {d.nominal}（最少 {d.mn} ~ 最多 {d.mx}）")

    def _on_add_animal(self) -> None:
        if not self._built:
            self._ensure_built()
        self._add_animal_widget()
        self._emit()

    def _remove_animal(self, row: dict) -> None:
        if row not in self.animal_rows:
            return
        self.animal_rows.remove(row)
        self.animal_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self._emit()

    def apply_animal_suggestions(self, sugs: list[str]) -> None:
        # 建议项在共享模型里更新；这里只把各行已填的文本恢复
        for r in self.animal_rows:
            combo = r["combo"]
            text = combo.currentText()
            combo.blockSignals(True)
            combo.setCurrentIndex(-1)
            combo.setEditText(text)
            combo.blockSignals(False)

    def to_draft(self) -> AE.EventDraft:
        if not self._built or self.ed_name is None:
            return _copy_draft(self._seed)
        d = AE.EventDraft(
            name=self.ed_name.text().strip(),
            children=[],
            nominal=self.sp_nominal.value(), mn=self.sp_min.value(), mx=self.sp_max.value(),
            lifetime=self.sp_life.value(), restock=self.sp_restock.value(),
            saferadius=self.sp_safe.value(), distanceradius=self.sp_dist.value(),
            cleanupradius=self.sp_cleanup.value(),
            deletable=1 if self.cb_del.isChecked() else 0,
            init_random=1 if self.cb_rand.isChecked() else 0,
            remove_damaged=1 if self.cb_dmg.isChecked() else 0,
            position=self._seed.position, limit=self._seed.limit,
            active=1 if self.cb_active.isChecked() else 0,
            extra=list(self._seed.extra or []))
        for r in self.animal_rows:
            cls = r["combo"].currentText().strip()
            if cls:
                d.children.append(AE.AnimalPick(cls=cls, mn=r["min"].value(), mx=r["max"].value(),
                                                lootmin=r["lootmin"], lootmax=r["lootmax"]))
        return d


# ------------------------------------------------------------------ 卡片：领地
class _TerritoryCard(QFrame):
    """动物活动区域里的一个领地：默认折叠（标题 + 区域数），展开才建区域行控件。"""

    changed = Signal()
    removed = Signal(object)

    def __init__(self, page: "AnimalEventPage", territory: AE.Territory, index: int) -> None:
        super().__init__()
        self.setObjectName("veSubCard")
        self.page = page
        self.index = int(index)
        self._loading = True
        self._built = False
        self.expanded = False
        self.body: QWidget | None = None
        self.zone_box: QVBoxLayout | None = None
        self.ed_color: QLineEdit | None = None
        self.btn_add_zone: Btn | None = None
        self.btn_del: Btn | None = None
        self.zone_rows: list[dict] = []
        self._seed = AE.Territory(color=str(territory.color or "3556750600"),
                                  zones=[AE.Zone(**vars(z)) for z in territory.zones])

        v = QVBoxLayout(self)
        self._vlay = v
        v.setContentsMargins(10, 6, 10, 7)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.btn_toggle = Btn("▾", "mini")
        self.btn_toggle.setFixedSize(24, 22)
        self.btn_toggle.setToolTip("展开 / 收起这个领地的区域坐标")
        self.btn_toggle.clicked.connect(self._toggle)
        head.addWidget(self.btn_toggle)
        self.lbl_title = _ClickLabel("")
        self.lbl_title.setObjectName("veVehName")
        self.lbl_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_title.setToolTip("点领地标题展开 / 收起（颜色 + 区域坐标 X / Z / 半径）")
        self.lbl_title.clicked.connect(self._toggle)
        head.addWidget(self.lbl_title)
        head.addStretch(1)
        self.mini = QLabel("")
        self.mini.setObjectName("veMini")
        head.addWidget(self.mini)
        v.addLayout(head)

        self._loading = False
        self.set_index(index)
        self.set_expanded(False)

    def set_index(self, index: int) -> None:
        self.index = int(index)
        self.lbl_title.setText(f"领地 #{self.index}")

    def _ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        self.setUpdatesEnabled(False)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 2, 0, 0)
        bv.setSpacing(4)
        pg = self.page

        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(6)
        r1.addWidget(pg._lab("颜色", "veFieldLab"))
        self.ed_color = QLineEdit(self._seed.color)
        self.ed_color.setObjectName("veInput")
        self.ed_color.setFixedWidth(110)
        self.ed_color.setToolTip("领地的 color 属性（原模组里是 3556750600，一般不用改）")
        r1.addWidget(self.ed_color)
        self.btn_add_zone = Btn("＋ 添加区域", "plain")
        self.btn_add_zone.setToolTip("给这个领地再加一个刷新区域（X / Z / 半径）")
        self.btn_add_zone.clicked.connect(self._on_add_zone)
        r1.addWidget(self.btn_add_zone)
        r1.addStretch(1)
        self.btn_del = Btn("移除领地", "mini")
        self.btn_del.setToolTip("移除整个领地（它下面的全部区域一起删掉）")
        self.btn_del.clicked.connect(lambda: self.removed.emit(self))
        r1.addWidget(self.btn_del)
        bv.addLayout(r1)

        self.zone_box = QVBoxLayout()
        self.zone_box.setContentsMargins(0, 0, 0, 0)
        self.zone_box.setSpacing(3)
        bv.addLayout(self.zone_box)

        self.body = body
        self._vlay.addWidget(body)
        seeds = self._seed.zones or [AE.Zone()]
        for z in seeds:
            self._add_zone_widget(z)
        self.ed_color.textChanged.connect(self._emit)
        self.setUpdatesEnabled(True)

    def _add_zone_widget(self, z: AE.Zone | None = None) -> dict:
        z = z or AE.Zone()
        pg = self.page
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(5)
        h.addWidget(pg._lab("X", "veMini"))
        ed_x = QLineEdit(str(z.x or ""))
        ed_x.setObjectName("veInput")
        ed_x.setFixedWidth(92)
        ed_x.setPlaceholderText("例如 6543.2")
        ed_x.setToolTip("区域中心 X 坐标")
        h.addWidget(ed_x)
        h.addWidget(pg._lab("Z", "veMini"))
        ed_z = QLineEdit(str(z.z or ""))
        ed_z.setObjectName("veInput")
        ed_z.setFixedWidth(92)
        ed_z.setPlaceholderText("例如 3210.5")
        ed_z.setToolTip("区域中心 Z 坐标")
        h.addWidget(ed_z)
        h.addWidget(pg._lab("半径", "veMini"))
        ed_r = QLineEdit(str(z.r or ""))
        ed_r.setObjectName("veInput")
        ed_r.setFixedWidth(78)
        ed_r.setPlaceholderText("例如 120")
        ed_r.setToolTip("区域半径（必须大于 0）")
        h.addWidget(ed_r)
        row: dict = {"widget": w, "x": ed_x, "z": ed_z, "r": ed_r,
                     "name": str(z.name or "Zone_dog"), "smin": str(z.smin or "0"),
                     "smax": str(z.smax or "0"), "dmin": str(z.dmin or "0"),
                     "dmax": str(z.dmax or "0")}
        btn = pg._del_btn("移除这个区域", lambda _=False, r=row: self._remove_zone(r))
        row["del"] = btn
        h.addWidget(btn)
        h.addStretch(1)
        for ed in (ed_x, ed_z, ed_r):
            ed.textChanged.connect(self._emit)
        self.zone_box.addWidget(w)
        self.zone_rows.append(row)
        return row

    def _toggle(self) -> None:
        self.set_expanded(not self.expanded)

    def set_expanded(self, on: bool) -> None:
        on = bool(on)
        if on:
            self._ensure_built()
        self.expanded = on
        if self.body is not None:
            self.body.setVisible(on)
        self.btn_toggle.setText("▾" if on else "▸")
        self.mini.setVisible(not on)
        if not on:
            self.refresh_mini()

    def _emit(self, *_a) -> None:
        if self._loading:
            return
        self.refresh_mini()
        self.changed.emit()

    def refresh_mini(self) -> None:
        t = self.to_territory()
        self.mini.setText(f"color {t.color} · {len(t.zones)} 个区域")

    def filled_zone_count(self) -> int:
        if not self._built:
            return len(self._seed.zones)
        return sum(1 for r in self.zone_rows
                   if any(r[k].text().strip() for k in ("x", "z", "r")))

    def _on_add_zone(self) -> None:
        if not self._built:
            self._ensure_built()
        self._add_zone_widget()
        self._emit()

    def _remove_zone(self, row: dict) -> None:
        if row not in self.zone_rows:
            return
        self.zone_rows.remove(row)
        self.zone_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self._emit()

    def to_territory(self) -> AE.Territory:
        if not self._built or self.ed_color is None:
            return AE.Territory(color=self._seed.color,
                                zones=[AE.Zone(**vars(z)) for z in self._seed.zones])
        zones: list[AE.Zone] = []
        for r in self.zone_rows:
            x = r["x"].text().strip()
            z = r["z"].text().strip()
            rad = r["r"].text().strip()
            if not (x or z or rad):
                continue
            zones.append(AE.Zone(x=x, z=z, r=rad, name=r["name"], smin=r["smin"],
                                 smax=r["smax"], dmin=r["dmin"], dmax=r["dmax"]))
        return AE.Territory(color=self.ed_color.text().strip() or "3556750600", zones=zones)


# ------------------------------------------------------------------ 动物事件表行
@dataclass(eq=False)
class _AnimalRow:
    """动物事件表的一行 = 一条动物事件（组：四块内容合一的内部索引）。

    origin="draft"：新建 / 关联载入、还没写进内部索引（manifest）；
    origin="saved"：manifest.bundles 里已记录的动物事件。
    cards：这个组里的事件 [{"draft": EventDraft, "saved": bool}]；None = 还没从磁盘展开。
    """

    name: str = ""
    origin: str = "draft"
    events: list[str] = field(default_factory=list)
    event_file: str = ""
    territory_file: str = ""
    territories: list[str] = field(default_factory=list)
    source: str = ""
    status: AE.BundleStatus | None = None
    cards: list[dict] | None = None
    territories_seed: list[AE.Territory] | None = None
    coords_import: list[str] = field(default_factory=list)
    env_files_import: list[AE.EnvFile] = field(default_factory=list)
    env_terrs_import: list[AE.EnvTerritory] = field(default_factory=list)
    import_note: str = ""

    @property
    def label(self) -> str:
        return self.name or "（未命名动物事件）"

    @property
    def complete(self) -> bool:
        return (self.origin == "saved" and bool(self.events)
                and self.status is not None and self.status.complete)


class AnimalEventPage(QWidget):
    """「动物事件」：左侧动物事件表 + 右侧四页签（动物事件 / 活动区域 / 事件的引入 / 文件的引入）。

    * 动物事件表：每行一条动物事件（组名，四块内容合一的内部索引），初始为空；
    * 「新建」先二选一：新建（先起组名再空白建）或 关联（先起组名再选 @DayZ-Dog 模组目录自动识别）；
    * 第 1 页保存后才把这条动物事件写进内部索引（BM_animal_events.json）；其余三页保存先写文件，
      草稿行把内容记在内存里，等第 1 页登记后一起进清单；
    * 第 3、4 页（cfgeventspawns.xml / cfgenvironment.xml）是写入型合并：只加 / 换对应块，
      其余内容逐字节保留。
    """

    notice = Signal(str, str)      # (级别, 文本)
    filesChanged = Signal()        # 写入 / 删除改动了地图目录

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        ensure_wheel_guard()
        self._settings = None
        self._workspace = None
        self._mission: Path | None = None
        self._map_name = ""
        self._problems: list[str] = []
        self._had_problems = False

        # 缓存（_reload_meta 刷新）
        self._defs: dict[str, tuple[str, str, AE.EventDraft]] = {}
        self._animal_sugs: list[str] = []
        self._animal_model = QStringListModel(self)
        self._coord_names: set[str] = set()
        self._env_state: dict = {"exists": False, "text": "", "enc": "utf-8", "nl": "\n",
                                 "files": [], "territories": {}}
        self._meta_sig: tuple | None = None
        self._saved_bundles: list[_AnimalRow] = []

        # 动物事件表状态
        self._drafts: list[_AnimalRow] = []
        self._rows: list[_AnimalRow] = []
        self._active: _AnimalRow | None = None
        self._select_after_reload: str | None = None
        # 草稿行在第 1 页登记成已保存行时，把还没落盘的活动区域 / 引入内容按组名暂存，
        # 等第 2 / 4 页保存写盘后清掉（避免第 1 页一保存就把关联载入的 127 个领地弄丢）
        self._pending: dict[str, dict] = {}
        self._building = False
        self._rebuilding = False
        self._loading = False

        self.event_cards: list[_AnimalEventCard] = []
        self.terr_cards: list[_TerritoryCard] = []
        self.coord_rows: list[dict] = []
        self.env_file_rows: list[dict] = []
        self.env_terr_rows: list[dict] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---------------------------------------------------------- 左侧：动物事件表
        self.table_frame = QFrame()
        self.table_frame.setObjectName("veTable")
        self.table_frame.setFixedWidth(158)
        tv = QVBoxLayout(self.table_frame)
        tv.setContentsMargins(6, 6, 6, 6)
        tv.setSpacing(5)
        t_title = QLabel("动物事件表")
        t_title.setObjectName("veTableTitle")
        self.table_title = t_title
        t_title.setToolTip("动物事件索引：每行 = 一条动物事件（组名：事件 + 活动区域 + 事件引入 + 文件引入）\n"
                           "初始为空，不读取原版 / 其它已登记事件\n"
                           "黄色 = 还没装完整 · 灰色 = 草稿（未写入内部索引）\n"
                           "点选 / 双击一行 → 右侧显示这条动物事件的四块内容")
        tv.addWidget(t_title)
        self.event_list = QListWidget()
        self.event_list.setObjectName("veEventList")
        self.event_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.event_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.event_list.setToolTip("点一行查看 / 编辑这条动物事件（右侧四页签）\n"
                                   "黄色 = 还没装完整 · 灰色 = 草稿")
        self.event_list.currentRowChanged.connect(self._on_table_row_changed)
        self.event_list.itemDoubleClicked.connect(self._on_table_double_clicked)
        tv.addWidget(self.event_list, 1)
        btns = QHBoxLayout()
        btns.setContentsMargins(0, 0, 0, 0)
        btns.setSpacing(6)
        self.btn_new_event = Btn("新建", "primary")
        self.btn_new_event.setToolTip("新建动物事件（三选一）：新建（先起组名，空白组）/ "
                                      "识别预设模组（扫描已挂载模组里的狗狗事件，一键添加）/ "
                                      "关联（先起组名，选 @DayZ-Dog 模组目录自动识别四块内容）")
        self.btn_new_event.clicked.connect(self._on_new_clicked)
        btns.addWidget(self.btn_new_event, 1)
        self.btn_delete_event = Btn("删除", "plain")
        self.btn_delete_event.setToolTip("删除选中的动物事件：草稿直接移除；已保存的剪掉事件块 / 事件引入 / "
                                         "文件引入、删活动区域文件（先备份）并移出内部索引")
        self.btn_delete_event.clicked.connect(self._on_delete_clicked)
        btns.addWidget(self.btn_delete_event, 1)
        tv.addLayout(btns)
        root.addWidget(self.table_frame)

        # ---------------------------------------------------------- 右侧：四页签
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)
        root.addLayout(right, 1)

        self.tabs = TabStrip(TAB_LABELS, variant="tab")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        right.addWidget(self.tabs)

        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)

        self._build_tab_events()
        self._build_tab_territory()
        self._build_tab_coords()
        self._build_tab_env()

        self._on_tab_changed(0)
        self._reload_meta()

    # ------------------------------------------------------------------ 布局辅助
    @staticmethod
    def _lab(text: str, name: str) -> QLabel:
        lab = QLabel(text)
        lab.setObjectName(name)
        return lab

    def _card(self, title: str, sub: str) -> tuple[QFrame, QVBoxLayout]:
        """卡片：说明文字不占版面，悬停在标题 / 卡片上时以气泡显示。"""
        card = QFrame()
        card.setObjectName("veCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 8, 12, 9)
        v.setSpacing(6)
        t = QLabel(f"{title}  ⓘ")
        t.setObjectName("veCardTitle")
        tip = sub.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        t.setToolTip(tip)
        t.setCursor(Qt.CursorShape.WhatsThisCursor)
        card.setToolTip(tip)
        v.addWidget(t)
        return card, v

    def _num_spin(self, value: int, lo: int, hi: int, tip: str, width: int) -> QSpinBox:
        sp = QSpinBox()
        sp.setObjectName("veNum")
        sp.setRange(lo, hi)
        sp.setValue(max(lo, min(hi, int(value))))
        sp.setFixedWidth(width)
        sp.setToolTip(tip)
        return sp

    @staticmethod
    def _del_btn(tip: str, slot) -> QPushButton:
        b = Btn("×", "mini")
        b.setFixedSize(28, 26)
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def _tab_page(self, action_text: str, action_tip: str) -> tuple[
            QWidget, QVBoxLayout, QLabel, QLabel, Btn]:
        return _make_tab_page(action_text, action_tip)

    # ------------------------------------------------------------------ 页签 1：动物事件
    def _build_tab_events(self) -> None:
        page, lay, self.summary1, self.status1, self.btn_save_events = self._tab_page(
            "写入事件文件并登记经济核心",
            "校验 → 确认 → 备份原文件 → 写入事件（新事件写进 MOD_events/BM_animal_events.xml 并登记 "
            "cfgeconomycore.xml；已登记在别处的同名事件就地更新原文件），同时记进动物事件表（内部索引）")
        self.btn_save_events.clicked.connect(self._click_save_events)

        card, cv = self._card(
            "动物事件",
            "右侧显示左侧动物事件表选中的这条动物事件的「事件文件」部分：每个事件一张可折叠卡片"
            "（点事件名 / 箭头展开，收起时显示动物数与数量摘要）。"
            "点「＋ 添加事件」可再加一个事件；展开后填事件名、目标数 / 最少 / 最多、生命期 / 半径 / flags，"
            "再逐种添加动物（类名 + 最少 / 最多 = 这种动物的刷新数量范围）。"
            "保存时新事件写入 MOD_events/BM_animal_events.xml 并登记进 cfgeconomycore.xml；"
            "已在其它已登记事件文件里的同名事件就地更新那个文件（自动备份）。")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.btn_add_event = Btn("＋ 添加事件", "plain")
        self.btn_add_event.setToolTip("给当前动物事件再加一个事件（填事件名并添加动物）")
        self.btn_add_event.clicked.connect(self._on_add_event)
        row.addWidget(self.btn_add_event)
        self.btn_evt_collapse_all = Btn("全部折叠", "plain")
        self.btn_evt_collapse_all.setToolTip("把这条动物事件的所有事件卡片收起来，只看事件名与摘要")
        self.btn_evt_collapse_all.clicked.connect(lambda: self._set_all_events_expanded(False))
        row.addWidget(self.btn_evt_collapse_all)
        self.btn_evt_expand_all = Btn("展开全部", "plain")
        self.btn_evt_expand_all.setToolTip("展开所有事件卡片，逐个编辑事件名 / 数量 / 参数 / 动物")
        self.btn_evt_expand_all.clicked.connect(lambda: self._set_all_events_expanded(True))
        row.addWidget(self.btn_evt_expand_all)
        self.event_state = self._lab("", "veMini")
        self.event_state.setWordWrap(True)
        row.addWidget(self.event_state, 1)
        cv.addLayout(row)
        self.event_empty = QLabel("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
        self.event_empty.setObjectName("veMini")
        cv.addWidget(self.event_empty)          # 先入布局（绑定父控件）再显示，避免单独成为顶层窗口闪一下
        self.event_empty.setVisible(True)
        self.event_box = QVBoxLayout()
        self.event_box.setContentsMargins(0, 0, 0, 0)
        self.event_box.setSpacing(6)
        cv.addLayout(self.event_box)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 页签 2：动物活动区域
    def _build_tab_territory(self) -> None:
        page, lay, self.summary2, self.status2, self.btn_save_territory = self._tab_page(
            "保存动物活动区域文件",
            "校验 → 确认 → 备份原文件 → 整份写入活动区域文件（默认 env/dog_territories.xml）；"
            "其余文件不动")
        self.btn_save_territory.clicked.connect(self._click_save_territory)

        card, cv = self._card(
            "动物活动区域",
            "动物刷新的领地与区域（dog_territories_<地图>.xml 的内容）：整份写入地图任务目录的 "
            "env/dog_territories.xml（写前备份原文件）。"
            "每个领地一张可折叠卡片（点领地标题 / 箭头展开）：填颜色，再逐个填区域的 X / Z / 半径"
            "（半径必须大于 0）；可「＋ 添加区域」「＋ 添加领地」或移除。"
            "保存后到「文件的引入」页把 env/dog_territories.xml 引入 cfgenvironment.xml 才算完整。")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self._lab("写入路径", "veFieldLab"))
        self.ed_territory_rel = QLineEdit("")
        self.ed_territory_rel.setObjectName("veInput")
        self.ed_territory_rel.setPlaceholderText("env/dog_territories.xml")
        self.ed_territory_rel.setToolTip("活动区域文件写到地图任务目录的哪个位置（必须在 env/ 下、以 .xml 结尾）")
        self.ed_territory_rel.setMinimumWidth(170)
        self.ed_territory_rel.textChanged.connect(self._on_territory_rel_changed)
        row.addWidget(self.ed_territory_rel, 1)
        row.addWidget(self._lab("（相对地图目录，必须放 env/ 下）", "veMini"))
        self.btn_add_terr = Btn("＋ 添加领地", "plain")
        self.btn_add_terr.setToolTip("再加一个领地（一组区域）")
        self.btn_add_terr.clicked.connect(self._on_add_territory)
        row.addWidget(self.btn_add_terr)
        self.btn_terr_collapse_all = Btn("全部折叠", "plain")
        self.btn_terr_collapse_all.setToolTip("把全部领地卡片收起来，只看领地序号与区域数")
        self.btn_terr_collapse_all.clicked.connect(lambda: self._set_all_terr_expanded(False))
        row.addWidget(self.btn_terr_collapse_all)
        self.btn_terr_expand_all = Btn("展开全部", "plain")
        self.btn_terr_expand_all.setToolTip("展开所有领地卡片（领地很多时会一次建出全部区域行）")
        self.btn_terr_expand_all.clicked.connect(lambda: self._set_all_terr_expanded(True))
        row.addWidget(self.btn_terr_expand_all)
        cv.addLayout(row)
        self.terr_state = self._lab("", "veMini")
        self.terr_state.setWordWrap(True)
        cv.addWidget(self.terr_state)
        self.terr_empty = QLabel("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
        self.terr_empty.setObjectName("veMini")
        cv.addWidget(self.terr_empty)          # 先入布局（绑定父控件）再显示，避免单独成为顶层窗口闪一下
        self.terr_empty.setVisible(True)
        self.terr_box = QVBoxLayout()
        self.terr_box.setContentsMargins(0, 0, 0, 0)
        self.terr_box.setSpacing(6)
        cv.addLayout(self.terr_box)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 页签 3：事件的引入
    def _build_tab_coords(self) -> None:
        page, lay, self.summary3, self.status3, self.btn_save_coords = self._tab_page(
            "写入事件的引入",
            f"写入型合并：把 <event name=\"…\" /> 追加到 {AE.COORDS_FILE} 的 </eventposdef> 之前；"
            "同名事件已存在则跳过，原文件其余内容逐字节保留（写前备份）")
        self.btn_save_coords.clicked.connect(self._click_save_coords)

        card, cv = self._card(
            "事件的引入",
            f"让经济核心在 {AE.COORDS_FILE} 里认识这些动物事件（每行一个 <event name=\"…\" />）。"
            "「写入型合并」：只把新事件名追加到 </eventposdef> 之前，同名事件已存在则跳过，"
            "原文件的 BOM / 换行 / 注释 / 缩进 / 其余事件逐字节保留（写前备份为 .bak_<时间戳>）。"
            "一般不用手改：先在「动物事件」页填好事件名，这里会自动带上。")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.btn_add_coord = Btn("＋ 添加事件引入", "plain")
        self.btn_add_coord.setToolTip("再手动加一条 <event name=\"…\" />")
        self.btn_add_coord.clicked.connect(self._on_add_coord_row)
        row.addWidget(self.btn_add_coord)
        self.coord_state = self._lab("", "veMini")
        self.coord_state.setWordWrap(True)
        row.addWidget(self.coord_state, 1)
        cv.addLayout(row)
        self.coord_empty = QLabel("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
        self.coord_empty.setObjectName("veMini")
        cv.addWidget(self.coord_empty)          # 先入布局（绑定父控件）再显示，避免单独成为顶层窗口闪一下
        self.coord_empty.setVisible(True)
        self.coord_box = QVBoxLayout()
        self.coord_box.setContentsMargins(0, 0, 0, 0)
        self.coord_box.setSpacing(4)
        cv.addLayout(self.coord_box)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 页签 4：文件的引入
    def _build_tab_env(self) -> None:
        page, lay, self.summary4, self.status4, self.btn_save_env = self._tab_page(
            "写入文件的引入",
            f"写入型合并：把 <file path=\"…\" /> 与 <territory …> 写进 {AE.ENV_FILE} 的 <territories>；"
            "同 path 的 file 跳过、同名 territory 原地替换，其余内容逐字节保留（写前备份）")
        self.btn_save_env.clicked.connect(self._click_save_env)

        card, cv = self._card(
            "文件的引入",
            f"在 {AE.ENV_FILE} 里引入刚放进去的活动区域文件并声明领地："
            "① 文件引入 <file path=\"env/dog_territories.xml\" />；"
            "② 领地引入 <territory type=\"Herd\" name=\"WildDog\" behavior=\"DZWolfGroupBeh\">"
            "<file usable=\"dog_territories\" /></territory>。"
            "「写入型合并」：file 行加在 <territories> 里已有 file 行之后（同 path 已存在跳过）；"
            "同名 territory 原地替换、没有就追加到 </territories> 之前；"
            "原文件其余内容（含原版其它动物领地）逐字节保留，写前备份为 .bak_<时间戳>。")
        row_f = QHBoxLayout()
        row_f.setContentsMargins(0, 0, 0, 0)
        row_f.setSpacing(6)
        row_f.addWidget(self._lab("文件引入", "veFieldLab"))
        row_f.addWidget(self._lab("<file path=\"…\" />（活动区域文件路径）", "veMini"))
        row_f.addStretch(1)
        self.btn_add_env_file = Btn("＋ 添加文件引入", "plain")
        self.btn_add_env_file.setToolTip("再加一条 <file path=\"…\" />")
        self.btn_add_env_file.clicked.connect(self._on_add_env_file)
        row_f.addWidget(self.btn_add_env_file)
        cv.addLayout(row_f)
        self.env_file_box = QVBoxLayout()
        self.env_file_box.setContentsMargins(0, 0, 0, 0)
        self.env_file_box.setSpacing(4)
        cv.addLayout(self.env_file_box)

        row_t = QHBoxLayout()
        row_t.setContentsMargins(0, 4, 0, 0)
        row_t.setSpacing(6)
        row_t.addWidget(self._lab("领地引入", "veFieldLab"))
        row_t.addWidget(self._lab("名称 / 类型 / 行为 / usable", "veMini"))
        row_t.addStretch(1)
        self.btn_add_env_terr = Btn("＋ 添加领地引入", "plain")
        self.btn_add_env_terr.setToolTip("再加一个 <territory …> 领地引入")
        self.btn_add_env_terr.clicked.connect(self._on_add_env_terr)
        row_t.addWidget(self.btn_add_env_terr)
        cv.addLayout(row_t)
        self.env_terr_box = QVBoxLayout()
        self.env_terr_box.setContentsMargins(0, 0, 0, 0)
        self.env_terr_box.setSpacing(4)
        cv.addLayout(self.env_terr_box)

        self.env_empty = QLabel("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
        self.env_empty.setObjectName("veMini")
        cv.addWidget(self.env_empty)          # 先入布局（绑定父控件）再显示，避免单独成为顶层窗口闪一下
        self.env_empty.setVisible(True)
        self.env_state_lbl = self._lab("", "veMini")
        self.env_state_lbl.setWordWrap(True)
        cv.addWidget(self.env_state_lbl)
        lay.addWidget(card)
        lay.addStretch(1)

        self.stack.addWidget(page)

    # ------------------------------------------------------------------ 动物事件表
    def _ordered_rows(self) -> list[_AnimalRow]:
        return list(self._drafts) + list(self._saved_bundles)

    @staticmethod
    def _row_color(row: _AnimalRow) -> QColor:
        if row.origin == "draft":
            return QColor(T.TEXT_DIM)
        return QColor(T.TEXT) if row.complete else QColor(T.WARN)

    @staticmethod
    def _short_names(names: list[str], limit: int = 4) -> str:
        return "、".join(names[:limit]) + ("…" if len(names) > limit else "")

    def _row_tooltip(self, row: _AnimalRow) -> str:
        if row.origin == "draft":
            lines = [f"草稿动物事件「{row.label}」（还没写入内部索引，灰色）"]
            if row.import_note:
                lines.append("已关联载入：" + row.import_note)
            else:
                lines.append("新建，四页签填好后逐项保存")
            lines.append("第 1 步点「写入事件文件并登记经济核心」后才会生效")
            return "\n".join(lines)
        lines = [f"动物事件「{row.label}」（组名，软件内部索引）",
                 f"事件：{self._short_names(row.events, 5) or '（空）'}",
                 f"事件文件：{row.event_file or '—'}",
                 f"活动区域：{row.territory_file or '—'}",
                 f"领地引入：{self._short_names(row.territories, 4) or '—'}"]
        st = row.status
        if st is not None:
            lines.append("状态：" + AE.describe_bundle(st))
            if not st.complete:
                if st.missing_events:
                    lines.append("事件定义缺失：" + self._short_names(st.missing_events, 4))
                if not st.territory_ok:
                    lines.append("活动区域缺失（文件不存在或没有区域）")
                if st.coords_missing:
                    lines.append("缺事件引入：" + self._short_names(st.coords_missing, 4))
                if st.env_missing:
                    lines.append("缺文件引入：" + "、".join(st.env_missing[:4]))
                lines.append("（黄色 = 还没装完整）")
        if row.source:
            lines.append("来源：" + row.source)
        return "\n".join(lines)

    def _fill_table(self, select_row: _AnimalRow | None = None,
                    select_name: str | None = None) -> int:
        want_name = select_name if select_name is not None else self._select_after_reload
        self._select_after_reload = None
        self._rebuilding = True
        self.event_list.blockSignals(True)
        self.event_list.clear()
        ordered = self._ordered_rows()
        self._rows = ordered
        for row in ordered:
            it = QListWidgetItem(row.label)
            it.setForeground(QBrush(self._row_color(row)))
            it.setToolTip(self._row_tooltip(row))
            self.event_list.addItem(it)
        idx = -1
        if select_row is not None:
            idx = next((i for i, r in enumerate(ordered) if r is select_row), -1)
        if idx < 0 and want_name is not None:
            idx = next((i for i, r in enumerate(ordered) if r.name == want_name), -1)
        if idx < 0 and self._active is not None:
            if self._active.origin == "draft" and self._active in ordered:
                idx = ordered.index(self._active)
            elif self._active.name:
                idx = next((i for i, r in enumerate(ordered) if r.name == self._active.name), -1)
        if idx < 0 and ordered:
            idx = 0
        if idx >= 0:
            self.event_list.setCurrentRow(idx)
        self.event_list.blockSignals(False)
        self._rebuilding = False
        return idx

    def _rebuild_table(self, select_row: _AnimalRow | None = None,
                       select_name: str | None = None) -> None:
        idx = self._fill_table(select_row=select_row, select_name=select_name)
        self.btn_delete_event.setEnabled(bool(self._rows))
        if idx >= 0:
            self._active = None
            self._on_table_row_changed(idx)
        else:
            self._active = None
            self._load_active()

    def _update_row_item(self, row: _AnimalRow) -> None:
        try:
            idx = self._rows.index(row)
        except ValueError:
            return
        it = self.event_list.item(idx)
        if it is None:
            return
        it.setText(row.label)
        it.setForeground(QBrush(self._row_color(row)))
        it.setToolTip(self._row_tooltip(row))

    def _on_table_row_changed(self, idx: int) -> None:
        if self._rebuilding:
            return
        row = self._rows[idx] if 0 <= idx < len(self._rows) else None
        if row is self._active:
            return
        self._active = row
        self._load_active()

    def _on_table_double_clicked(self, _item: QListWidgetItem) -> None:
        self.tabs.set_current(0)
        row = self._active
        if row is None:
            return
        if row.origin == "draft":
            self._set_status(
                0, f"草稿动物事件「{row.label}」：{row.import_note or '新建，还没写入磁盘'}", ok=True)
            return
        st = row.status
        self._set_status(
            0, f"动物事件「{row.label}」：{AE.describe_bundle(st) if st is not None else '—'}", ok=True)

    # ------------------------------------------------------------------ 载入当前行
    def _load_active(self) -> None:
        self._build_event_cards()
        self._load_territory_tab()
        self._load_coords_tab()
        self._load_env_tab()
        for i in range(4):
            self._set_status(i, "", ok=True)
        self._apply_problems()
        self._update_event_summary()
        self._update_territory_summary()
        self._update_coord_summary()
        self._update_env_summary()
        self.btn_delete_event.setEnabled(self._active is not None)

    # ------------------------------------------------------------------ 第 1 页：事件卡片
    def _ensure_row_cards(self, row: _AnimalRow) -> None:
        if row.cards is not None:
            return
        cards: list[dict] = []
        if row.origin == "saved":
            for nm in row.events:
                hit = self._defs.get(nm)
                if hit is not None:
                    cards.append({"draft": _copy_draft(hit[2]), "saved": True})
                else:
                    cards.append({"draft": AE.EventDraft(name=nm, children=[]), "saved": False})
        row.cards = cards

    def _add_event_card(self, draft: AE.EventDraft, saved: bool) -> _AnimalEventCard:
        card = _AnimalEventCard(self, draft, saved=saved)
        card.changed.connect(lambda c=card: self._on_event_card_changed(c))
        card.removed.connect(self._on_event_card_removed)
        self.event_box.addWidget(card)
        self.event_cards.append(card)
        return card

    def _build_event_cards(self) -> None:
        self._building = True
        for card in self.event_cards:
            self.event_box.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.event_cards.clear()
        self._building = False
        row = self._active
        if row is not None:
            self._ensure_row_cards(row)
            for spec in row.cards or []:
                self._add_event_card(spec["draft"], bool(spec.get("saved")))
        if row is None:
            self.event_empty.setText("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
            self.event_empty.setVisible(True)
        else:
            self.event_empty.setText("这条动物事件还没有事件：点上方「＋ 添加事件」开始。")
            self.event_empty.setVisible(not self.event_cards)
        self._update_event_summary()

    def _on_add_event(self) -> None:
        row = self._active
        if row is None:
            self._set_status(0, "先在左侧动物事件表选一条动物事件，或点「新建」。", ok=False)
            return
        self._ensure_row_cards(row)
        assert row.cards is not None
        spec = {"draft": AE.EventDraft(name="", children=[], nominal=6, mn=1, mx=5), "saved": False}
        row.cards.append(spec)
        card = self._add_event_card(spec["draft"], False)
        card.set_expanded(True)
        if card.ed_name is not None:
            card.ed_name.setFocus()
        self._update_row_item(row)
        self._update_event_summary()
        self._set_status(
            0, f"已给动物事件「{row.label}」添加事件 #{len(row.cards)}：填事件名、目标数 / 最少 / 最多和动物列表，"
               "再点「写入事件文件并登记经济核心」。", ok=True)

    def _on_event_card_changed(self, card: _AnimalEventCard | None = None) -> None:
        if self._building:
            return
        row = self._active
        if row is None or row.cards is None or card is None:
            return
        try:
            idx = self.event_cards.index(card)
        except ValueError:
            return
        if 0 <= idx < len(row.cards):
            row.cards[idx]["draft"] = card.to_draft()
        self._update_row_item(row)
        self._update_event_summary()

    def _on_event_card_removed(self, card: _AnimalEventCard) -> None:
        row = self._active
        if row is None or row.cards is None:
            return
        try:
            idx = self.event_cards.index(card)
        except ValueError:
            return
        self._building = True
        self.event_cards.pop(idx)
        if 0 <= idx < len(row.cards):
            row.cards.pop(idx)
        self.event_box.removeWidget(card)
        card.hide()
        card.deleteLater()
        self._building = False
        self._update_row_item(row)
        self._update_event_summary()
        self._update_coord_summary()
        self.event_empty.setVisible(not self.event_cards)

    def _set_all_events_expanded(self, on: bool) -> None:
        for card in self.event_cards:
            card.set_expanded(on)
        self._update_event_summary()

    def _update_event_summary(self, *_a) -> None:
        if self._building:
            return
        row = self._active
        if row is None:
            self.event_state.setText("在左侧动物事件表选一条动物事件，或点「新建」。")
            self.summary1.setText("还没有动物事件 · 点左侧「新建」开始配置")
            self.btn_save_events.setEnabled(False)
            return
        cards = self.event_cards
        n_events = len(cards)
        n_animals = 0
        names: list[str] = []
        for c in cards:
            d = c.to_draft()
            n_animals += sum(1 for a in d.children if (a.cls or "").strip())
            nm = (d.name or "").strip()
            if nm and nm not in names:
                names.append(nm)
        self.event_state.setText(f"{n_events} 个事件 · 动物 {n_animals} 种")
        if n_events:
            self.summary1.setText(
                f"动物事件「{row.label}」：{n_events} 个事件（{'、'.join(names[:4]) or '未命名'}）"
                f"· 动物 {n_animals} 种")
        else:
            self.summary1.setText(f"动物事件「{row.label}」：还没有事件 · 点「＋ 添加事件」")
        self.btn_save_events.setEnabled(bool(cards))

    def _active_event_names(self) -> list[str]:
        out: list[str] = []
        for c in self.event_cards:
            nm = (c.to_draft().name or "").strip()
            if nm and nm not in out:
                out.append(nm)
        if not out and self._active is not None and self._active.origin == "saved":
            out = [n for n in self._active.events if n]
        return out

    # ------------------------------------------------------------------ 第 2 页：动物活动区域
    def _clear_territory_cards(self) -> None:
        for card in self.terr_cards:
            self.terr_box.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.terr_cards.clear()

    def _add_territory_card(self, territory: AE.Territory, index: int) -> _TerritoryCard:
        card = _TerritoryCard(self, territory, index)
        card.changed.connect(lambda c=card: self._on_territory_changed(c))
        card.removed.connect(self._on_territory_removed)
        self.terr_box.addWidget(card)
        self.terr_cards.append(card)
        return card

    def _load_territory_tab(self) -> None:
        row = self._active
        self._building = True
        rel = ""
        terrs: list[AE.Territory] = []
        if row is not None:
            if row.origin == "saved":
                rel = row.territory_file or AE.DEFAULT_TERRITORY_REL
                if row.territory_file and self._mission is not None:
                    terrs = AE.read_territories(self._mission / rel)
                pend = self._pending.get((row.name or "").lower()) or {}
                if not terrs and pend.get("territories"):
                    terrs = _copy_territories(pend["territories"])
            else:
                rel = row.territory_file or AE.DEFAULT_TERRITORY_REL
                terrs = _copy_territories(row.territories_seed or [])
        self._loading = True
        if self.ed_territory_rel.text() != rel:
            self.ed_territory_rel.setText(rel)
        self._loading = False
        self._clear_territory_cards()
        if row is not None:
            if not terrs:
                terrs = [AE.Territory(color="3556750600", zones=[])]
            for i, t in enumerate(terrs, 1):
                self._add_territory_card(t, i)
        self._building = False
        if row is None:
            self.terr_empty.setText("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
            self.terr_empty.setVisible(True)
        elif not self.terr_cards:
            self.terr_empty.setText("还没有领地：点「＋ 添加领地」开始。")
            self.terr_empty.setVisible(True)
        else:
            self.terr_empty.setVisible(False)
        self._update_territory_summary()

    def _on_territory_rel_changed(self, _text: str) -> None:
        if self._loading:
            return
        self._update_territory_summary()

    def _on_add_territory(self) -> None:
        row = self._active
        if row is None:
            self._set_status(1, "先在左侧动物事件表选一条动物事件，或点「新建」。", ok=False)
            return
        card = self._add_territory_card(AE.Territory(color="3556750600", zones=[]), len(self.terr_cards) + 1)
        card.set_expanded(True)
        self.terr_empty.setVisible(False)
        self._update_territory_summary()
        self._on_territory_changed(card)

    def _on_territory_changed(self, card: _TerritoryCard | None = None) -> None:
        if self._building:
            return
        self._update_territory_summary()

    def _on_territory_removed(self, card: _TerritoryCard) -> None:
        if card not in self.terr_cards:
            return
        self._building = True
        self.terr_cards.remove(card)
        self.terr_box.removeWidget(card)
        card.hide()
        card.deleteLater()
        for i, c in enumerate(self.terr_cards, 1):
            c.set_index(i)
        self._building = False
        self.terr_empty.setVisible(not self.terr_cards)
        self._update_territory_summary()

    def _set_all_terr_expanded(self, on: bool) -> None:
        for card in self.terr_cards:
            card.set_expanded(on)
        self._update_territory_summary()

    def _update_territory_summary(self, *_a) -> None:
        if self._building or self._loading:
            return
        row = self._active
        if row is None:
            self.terr_state.setText("")
            self.summary2.setText("还没有选中动物事件 · 点左侧「新建」开始配置")
            self.btn_save_territory.setEnabled(False)
            return
        n_t = len(self.terr_cards)
        n_z = sum(c.filled_zone_count() for c in self.terr_cards)
        rel = self.ed_territory_rel.text().strip() or AE.DEFAULT_TERRITORY_REL
        self.terr_state.setText(f"{n_t} 个领地 · {n_z} 个区域 → 写入 {rel}")
        self.summary2.setText(f"动物活动区域「{row.label}」：{n_t} 个领地 / {n_z} 个区域 → 写入 {rel}")
        self.btn_save_territory.setEnabled(bool(self.terr_cards))

    # ------------------------------------------------------------------ 第 3 页：事件的引入
    def _clear_coord_rows(self) -> None:
        for row in self.coord_rows:
            self.coord_box.removeWidget(row["widget"])
            row["widget"].hide()
            row["widget"].deleteLater()
        self.coord_rows.clear()

    def _add_coord_row(self, name: str = "") -> dict:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        ed = QLineEdit(name)
        ed.setObjectName("veInput")
        ed.setPlaceholderText("事件名，例如 AnimalWildDog")
        ed.setToolTip("事件的引入：<event name=\"…\" />（写进 cfgeventspawns.xml）")
        ed.setMinimumWidth(160)
        h.addWidget(ed, 1)
        tag = QLabel("")
        tag.setObjectName("veTag")
        h.addWidget(tag)
        row: dict = {"widget": w, "edit": ed, "tag": tag}
        btn = self._del_btn("移除这条事件引入", lambda _=False, r=row: self._remove_coord_row(r))
        row["del"] = btn
        h.addWidget(btn)
        ed.textChanged.connect(lambda _t, r=row: self._on_coord_row_changed(r))
        self.coord_box.addWidget(w)
        self.coord_rows.append(row)
        self._refresh_coord_row(row)
        return row

    def _refresh_coord_row(self, row: dict) -> None:
        nm = row["edit"].text().strip()
        tag = row["tag"]
        if not nm:
            tag.setText("—")
            tag.setStyleSheet(f"color:{T.MUTED};")
            tag.setToolTip("先填事件名")
        elif nm in self._coord_names:
            tag.setText("已存在（跳过）")
            tag.setStyleSheet(f"color:{T.TEXT_DIM};")
            tag.setToolTip(f"{AE.COORDS_FILE} 里已有同名事件引入：保存时跳过，不重复写")
        else:
            tag.setText("将追加")
            tag.setStyleSheet(f"color:{T.ACCENT};")
            tag.setToolTip(f"保存时追加到 {AE.COORDS_FILE} 的 </eventposdef> 之前")

    def _on_coord_row_changed(self, row: dict) -> None:
        self._refresh_coord_row(row)
        self._update_coord_summary()

    def _on_add_coord_row(self) -> None:
        if self._active is None:
            self._set_status(2, "先在左侧动物事件表选一条动物事件，或点「新建」。", ok=False)
            return
        row = self._add_coord_row("")
        self.coord_empty.setVisible(False)
        self._update_coord_summary()
        row["edit"].setFocus()

    def _remove_coord_row(self, row: dict) -> None:
        if row not in self.coord_rows:
            return
        self.coord_rows.remove(row)
        self.coord_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self.coord_empty.setVisible(not self.coord_rows)
        self._update_coord_summary()

    def _load_coords_tab(self) -> None:
        self._building = True
        self._clear_coord_rows()
        row = self._active
        names: list[str] = []
        if row is not None:
            if row.origin == "saved":
                names = list(row.events)
            elif row.coords_import:
                names = list(row.coords_import)
            else:
                names = self._active_event_names()
            for nm in names:
                self._add_coord_row(nm)
        self._building = False
        if row is None:
            self.coord_empty.setText("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
            self.coord_empty.setVisible(True)
        elif not self.coord_rows:
            self.coord_empty.setText("还没有事件引入：先在上方「动物事件」页填好事件名，或点「＋ 添加事件引入」。")
            self.coord_empty.setVisible(True)
        else:
            self.coord_empty.setVisible(False)
        self._update_coord_summary()

    def _update_coord_summary(self, *_a) -> None:
        if self._building:
            return
        row = self._active
        if row is None:
            self.coord_state.setText("")
            self.summary3.setText("还没有选中动物事件 · 点左侧「新建」开始配置")
            self.btn_save_coords.setEnabled(False)
            return
        names: list[str] = []
        for r in self.coord_rows:
            nm = r["edit"].text().strip()
            if nm and nm not in names:
                names.append(nm)
        n_new = sum(1 for n in names if n not in self._coord_names)
        n_old = len(names) - n_new
        state = f"{len(names)} 个事件引入（将追加 {n_new} · 已存在跳过 {n_old}）"
        self.coord_state.setText(state)
        self.summary3.setText(f"事件的引入（{AE.COORDS_FILE}）「{row.label}」：{state}")
        self.btn_save_coords.setEnabled(bool(names))

    # ------------------------------------------------------------------ 第 4 页：文件的引入
    def _clear_env_rows(self) -> None:
        for row in self.env_file_rows:
            self.env_file_box.removeWidget(row["widget"])
            row["widget"].hide()
            row["widget"].deleteLater()
        self.env_file_rows.clear()
        for row in self.env_terr_rows:
            self.env_terr_box.removeWidget(row["widget"])
            row["widget"].hide()
            row["widget"].deleteLater()
        self.env_terr_rows.clear()

    def _add_env_file_row(self, path: str = "") -> dict:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        ed = QLineEdit(path)
        ed.setObjectName("veInput")
        ed.setPlaceholderText("env/dog_territories.xml")
        ed.setToolTip("文件引入：<file path=\"…\" />（路径相对地图任务目录，必须放在 env/ 下）")
        ed.setMinimumWidth(160)
        h.addWidget(ed, 1)
        tag = QLabel("")
        tag.setObjectName("veTag")
        h.addWidget(tag)
        row: dict = {"widget": w, "edit": ed, "tag": tag}
        btn = self._del_btn("移除这条文件引入", lambda _=False, r=row: self._remove_env_file_row(r))
        row["del"] = btn
        h.addWidget(btn)
        ed.textChanged.connect(lambda _t, r=row: self._on_env_row_changed(r))
        self.env_file_box.addWidget(w)
        self.env_file_rows.append(row)
        self._refresh_env_file_row(row)
        return row

    def _refresh_env_file_row(self, row: dict) -> None:
        p = row["edit"].text().strip().replace("\\", "/")
        existing = {str(x).lower() for x in (self._env_state.get("files") or [])}
        tag = row["tag"]
        if not p:
            tag.setText("—")
            tag.setStyleSheet(f"color:{T.MUTED};")
            tag.setToolTip("先填文件路径")
        elif p.lower() in existing:
            tag.setText("已存在（跳过）")
            tag.setStyleSheet(f"color:{T.TEXT_DIM};")
            tag.setToolTip(f"{AE.ENV_FILE} 里已有同路径的 <file>：保存时跳过，不重复写")
        else:
            tag.setText("将追加")
            tag.setStyleSheet(f"color:{T.ACCENT};")
            tag.setToolTip(f"保存时追加到 {AE.ENV_FILE} 的 <territories> 里")

    def _on_env_row_changed(self, row: dict) -> None:
        if row in self.env_file_rows:
            self._refresh_env_file_row(row)
        elif row in self.env_terr_rows:
            self._refresh_env_terr_row(row)
        self._update_env_summary()

    def _on_add_env_file(self) -> None:
        if self._active is None:
            self._set_status(3, "先在左侧动物事件表选一条动物事件，或点「新建」。", ok=False)
            return
        rel = self.ed_territory_rel.text().strip() or AE.DEFAULT_TERRITORY_REL
        row = self._add_env_file_row(rel)
        self.env_empty.setVisible(False)
        self._update_env_summary()
        row["edit"].setFocus()

    def _remove_env_file_row(self, row: dict) -> None:
        if row not in self.env_file_rows:
            return
        self.env_file_rows.remove(row)
        self.env_file_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self.env_empty.setVisible(not self.env_file_rows and not self.env_terr_rows)
        self._update_env_summary()

    def _add_env_terr_row(self, t: AE.EnvTerritory | None = None) -> dict:
        t = t or AE.EnvTerritory(name="")
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(5)
        ed_name = QLineEdit(t.name)
        ed_name.setObjectName("veInput")
        ed_name.setPlaceholderText("领地名称（如 WildDog）")
        ed_name.setToolTip("领地引入 name：cfgenvironment.xml 里 <territory name=\"…\">")
        ed_name.setMinimumWidth(110)
        h.addWidget(ed_name, 1)
        ed_typ = QLineEdit(t.typ)
        ed_typ.setObjectName("veInput")
        ed_typ.setPlaceholderText("type（Herd）")
        ed_typ.setToolTip("领地类型 type（原模组是 Herd）")
        ed_typ.setFixedWidth(84)
        h.addWidget(ed_typ)
        ed_beh = QLineEdit(t.behavior)
        ed_beh.setObjectName("veInput")
        ed_beh.setPlaceholderText("behavior（DZWolfGroupBeh）")
        ed_beh.setToolTip("领地行为 behavior（狗狗模组是 DZWolfGroupBeh）")
        ed_beh.setFixedWidth(140)
        h.addWidget(ed_beh)
        ed_use = QLineEdit(t.usable)
        ed_use.setObjectName("veInput")
        ed_use.setPlaceholderText("usable（dog_territories）")
        ed_use.setToolTip("领地里 <file usable=\"…\" /> 指向的活动区域文件名（不带路径与 .xml）")
        ed_use.setFixedWidth(132)
        h.addWidget(ed_use)
        tag = QLabel("")
        tag.setObjectName("veTag")
        h.addWidget(tag)
        row: dict = {"widget": w, "name": ed_name, "typ": ed_typ, "behavior": ed_beh,
                     "usable": ed_use, "tag": tag}
        btn = self._del_btn("移除这个领地引入", lambda _=False, r=row: self._remove_env_terr_row(r))
        row["del"] = btn
        h.addWidget(btn)
        for ed in (ed_name, ed_typ, ed_beh, ed_use):
            ed.textChanged.connect(lambda _t, r=row: self._on_env_row_changed(r))
        self.env_terr_box.addWidget(w)
        self.env_terr_rows.append(row)
        self._refresh_env_terr_row(row)
        return row

    def _refresh_env_terr_row(self, row: dict) -> None:
        nm = row["name"].text().strip()
        existing = {str(k).lower() for k in (self._env_state.get("territories") or {})}
        tag = row["tag"]
        if not nm:
            tag.setText("—")
            tag.setStyleSheet(f"color:{T.MUTED};")
            tag.setToolTip("先填领地名称")
        elif nm.lower() in existing:
            tag.setText("已存在（原地替换）")
            tag.setStyleSheet(f"color:{T.INFO};")
            tag.setToolTip(f"{AE.ENV_FILE} 里已有同名领地：保存时原地替换那个 <territory> 块")
        else:
            tag.setText("将追加")
            tag.setStyleSheet(f"color:{T.ACCENT};")
            tag.setToolTip(f"保存时追加到 {AE.ENV_FILE} 的 </territories> 之前")

    def _on_add_env_terr(self) -> None:
        row = self._active
        if row is None:
            self._set_status(3, "先在左侧动物事件表选一条动物事件，或点「新建」。", ok=False)
            return
        rel = self.ed_territory_rel.text().strip() or AE.DEFAULT_TERRITORY_REL
        evs = self._active_event_names() or list(row.events)
        t = AE.env_territory_defaults(evs, rel, row.name)
        if not t.name:
            t.name = ""
        row_d = self._add_env_terr_row(t)
        self.env_empty.setVisible(False)
        self._update_env_summary()
        row_d["name"].setFocus()

    def _remove_env_terr_row(self, row: dict) -> None:
        if row not in self.env_terr_rows:
            return
        self.env_terr_rows.remove(row)
        self.env_terr_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self.env_empty.setVisible(not self.env_file_rows and not self.env_terr_rows)
        self._update_env_summary()

    def _load_env_tab(self) -> None:
        self._building = True
        self._clear_env_rows()
        row = self._active
        files: list[AE.EnvFile] = []
        terrs: list[AE.EnvTerritory] = []
        if row is not None:
            if row.origin == "saved":
                pend = self._pending.get((row.name or "").lower()) or {}
                if pend.get("env_files") or pend.get("env_terrs"):
                    files = [AE.EnvFile(path=f.path) for f in pend.get("env_files") or []]
                    terrs = [AE.EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                             usable=t.usable, extra=list(t.extra or []))
                             for t in pend.get("env_terrs") or []]
                else:
                    tfile = row.territory_file or AE.DEFAULT_TERRITORY_REL
                    files = [AE.EnvFile(path=tfile)]
                    names = [n for n in row.territories if n]
                    if not names:
                        names = [AE.suggest_territory_name(row.events, row.name)]
                    terrs = AE.env_territories_from_state(
                        self._mission, names, tfile, row.events, row.name)
            elif row.env_files_import or row.env_terrs_import:
                files = [AE.EnvFile(path=f.path) for f in row.env_files_import]
                terrs = [AE.EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                         usable=t.usable, extra=list(t.extra or []))
                         for t in row.env_terrs_import]
            else:
                rel = (row.territory_file
                       or self.ed_territory_rel.text().strip()
                       or AE.DEFAULT_TERRITORY_REL)
                files = [AE.EnvFile(path=rel)]
                evs = self._active_event_names() or list(row.events)
                terrs = [AE.env_territory_defaults(evs, rel, row.name)]
            for f in files:
                self._add_env_file_row(f.path)
            for t in terrs:
                self._add_env_terr_row(t)
        self._building = False
        if row is None:
            self.env_empty.setText("在左侧动物事件表选一条动物事件，或点「新建」开始配置。")
            self.env_empty.setVisible(True)
        elif not self.env_file_rows and not self.env_terr_rows:
            self.env_empty.setText("还没有引入内容：点「＋ 添加文件引入」/「＋ 添加领地引入」。")
            self.env_empty.setVisible(True)
        else:
            self.env_empty.setVisible(False)
        self._update_env_summary()

    def _update_env_summary(self, *_a) -> None:
        if self._building:
            return
        row = self._active
        if row is None:
            self.env_state_lbl.setText("")
            self.summary4.setText("还没有选中动物事件 · 点左侧「新建」开始配置")
            self.btn_save_env.setEnabled(False)
            return
        ex_files = {str(x).lower() for x in (self._env_state.get("files") or [])}
        ex_terrs = {str(k).lower() for k in (self._env_state.get("territories") or {})}
        files: list[str] = []
        for r in self.env_file_rows:
            p = r["edit"].text().strip().replace("\\", "/")
            if p and p.lower() not in [x.lower() for x in files]:
                files.append(p)
        terrs: list[str] = []
        for r in self.env_terr_rows:
            nm = r["name"].text().strip()
            if nm and nm.lower() not in [x.lower() for x in terrs]:
                terrs.append(nm)
        n_f_new = sum(1 for p in files if p.lower() not in ex_files)
        n_t_new = sum(1 for t in terrs if t.lower() not in ex_terrs)
        state = (f"文件引入 {len(files)} 条（将追加 {n_f_new}）· "
                 f"领地引入 {len(terrs)} 个（将追加 {n_t_new} · 原地替换 {len(terrs) - n_t_new}）")
        self.env_state_lbl.setText(state)
        self.summary4.setText(f"文件的引入（{AE.ENV_FILE}）「{row.label}」：{state}")
        self.btn_save_env.setEnabled(bool(files or terrs))

    # ------------------------------------------------------------------ 保存：事件
    def _click_save_events(self) -> None:
        if self._mission is None:
            self._set_status(0, "还没有地图配置目录，不能写入。", ok=False)
            return
        row = self._active
        if row is None:
            self._set_status(0, "还没有动物事件：先点左侧「新建」创建或关联一条动物事件。", ok=False)
            return
        if not self.event_cards:
            self._set_status(0, "这条动物事件还没有事件：先点「＋ 添加事件」并填事件名 / 动物，再保存。",
                             ok=False)
            return
        drafts: list[AE.EventDraft] = []
        for i, card in enumerate(self.event_cards, 1):
            d = card.to_draft()
            d.name = (d.name or "").strip()
            if not d.name:
                self._set_status(
                    0, f"第 {i} 个事件还没填事件名：先展开这张事件卡片填事件名（字母 / 数字 / 下划线）再保存。",
                    ok=False)
                if not card.expanded:
                    card.set_expanded(True)
                if card.ed_name is not None:
                    card.ed_name.setFocus()
                return
            if not d.children:
                self._set_status(
                    0, f"事件「{d.name}」还没有动物：先展开这张事件卡片点「＋ 添加动物」填至少 1 种动物，再保存。",
                    ok=False)
                if not card.expanded:
                    card.set_expanded(True)
                return
            drafts.append(d)
        seen_names: set[str] = set()
        for d in drafts:
            if d.name in seen_names:
                self._set_status(0, f"同一条动物事件里事件名「{d.name}」重复了，请改名或删掉重复的那张卡片。",
                                 ok=False)
                return
            seen_names.add(d.name)
        bundle_name = row.name.strip() or drafts[0].name
        src = "新建动物事件" if row.origin == "draft" else "编辑动物事件"
        if not snapshots.request_write_permission(f"保存动物事件「{bundle_name}」"):
            return
        plan = AE.plan_save_events(self._mission, drafts, bundle_name=bundle_name, source=src)
        if not plan.ok:
            self._set_status(0, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._after_events_saved(row, bundle_name, drafts, src, [], [],
                                     notes="；".join(plan.notes) or "没有可写入的改动。")
            return
        msg = self._confirm_text(
            f"将保存动物事件「{bundle_name}」的 {len(drafts)} 个事件"
            "（新事件写入 MOD_events/BM_animal_events.xml 并登记经济核心；"
            "同名已登记事件就地更新并先备份原文件）：", plan)
        ans = QMessageBox.question(
            self, "确认保存动物事件", msg, _YES_NO, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(0, "写入失败：" + "；".join(res.errors), ok=False)
            return
        self._after_events_saved(row, bundle_name, drafts, src, res.lines, res.backups)

    def _after_events_saved(self, row: _AnimalRow, bundle_name: str, drafts: list[AE.EventDraft],
                            src: str, res_lines: list[str], backups: list[Path],
                            notes: str = "") -> None:
        defs = AE.event_defs_from_disk(self._mission)
        labels: list[str] = []
        for d in drafts:
            hit = defs.get(d.name)
            if hit is not None and hit[0] not in labels:
                labels.append(hit[0])
        AE.upsert_bundle(
            self._mission, name=bundle_name, events=[d.name for d in drafts],
            event_file=labels[0] if labels else "",
            territory_file=row.territory_file or None,
            territories=list(row.territories) or None, source=src)
        if row.origin == "draft":
            pend: dict = {}
            if row.territories_seed:
                pend["territories"] = _copy_territories(row.territories_seed)
            if row.env_files_import or row.env_terrs_import:
                pend["env_files"] = [AE.EnvFile(path=f.path) for f in row.env_files_import]
                pend["env_terrs"] = [AE.EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                                     usable=t.usable, extra=list(t.extra or []))
                                     for t in row.env_terrs_import]
            if pend:
                self._pending[bundle_name.lower()] = pend
        lines = [f"✓ 已保存动物事件「{bundle_name}」（{len(drafts)} 个事件）："]
        if res_lines:
            lines += [f"  · {ln}" for ln in res_lines]
        else:
            lines.append(f"  · {notes}")
        if backups:
            lines.append("备份：" + "、".join(b.name for b in backups))
        lines.append("重启服务器后生效；已切到「动物活动区域」页，接着检查 / 保存活动区域。")
        self._drafts = [r for r in self._drafts if r is not row]
        self._select_after_reload = bundle_name
        self._reload_meta()
        self.tabs.set_current(1)
        self._set_status(0, "\n".join(lines), ok=True)
        self.filesChanged.emit()
        self.notice.emit("ok", f"动物事件「{bundle_name}」已保存（{len(drafts)} 个事件）")

    # ------------------------------------------------------------------ 保存：活动区域
    def _click_save_territory(self) -> None:
        if self._mission is None:
            self._set_status(1, "还没有地图配置目录，不能写入。", ok=False)
            return
        row = self._active
        if row is None:
            self._set_status(1, "还没有选中的动物事件：先在左侧动物事件表选一条，或点「新建」。", ok=False)
            return
        if not self.terr_cards:
            self._set_status(1, "还没有领地：先点「＋ 添加领地」。", ok=False)
            return
        rel = self.ed_territory_rel.text().strip()
        territories = [c.to_territory() for c in self.terr_cards]
        if not snapshots.request_write_permission(f"保存动物活动区域（{rel or AE.DEFAULT_TERRITORY_REL}）"):
            return
        evs = self._active_event_names() or list(row.events)
        plan = AE.plan_save_territory(self._mission, rel, territories,
                                      events=evs, group=row.name)
        if not plan.ok:
            self._set_status(1, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._after_territory_saved(row, rel, territories, ["活动区域没有变化，无需写入。"])
            return
        msg = self._confirm_text(
            f"将把动物活动区域整份写入 {rel}（写前备份原文件，其余文件不动）：", plan)
        ans = QMessageBox.question(
            self, "确认保存动物活动区域", msg, _YES_NO, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(1, "写入失败：" + "；".join(res.errors), ok=False)
            return
        lines = [f"✓ 已保存动物活动区域（{rel}）："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        self._after_territory_saved(row, rel, territories, lines)

    def _after_territory_saved(self, row: _AnimalRow, rel: str, territories: list[AE.Territory],
                               lines: list[str]) -> None:
        lines = list(lines)
        if row.origin == "saved":
            AE.upsert_bundle(self._mission, name=row.name, territory_file=rel)
            pend = self._pending.get((row.name or "").lower())
            if pend is not None:
                pend.pop("territories", None)
                if not pend:
                    self._pending.pop((row.name or "").lower(), None)
            self._select_after_reload = row.name
            self._reload_meta()
        else:
            row.territory_file = rel
            row.territories_seed = _copy_territories(territories)
            self._update_row_item(row)
            lines.append("这组动物事件还没写进事件文件：请到「动物事件」页点「写入事件文件并登记经济核心」完成登记。")
        self._set_status(1, "\n".join(lines), ok=True)
        self.filesChanged.emit()
        self.notice.emit("ok", f"动物活动区域已写入 {rel}")

    # ------------------------------------------------------------------ 保存：事件的引入
    def _click_save_coords(self) -> None:
        if self._mission is None:
            self._set_status(2, "还没有地图配置目录，不能写入。", ok=False)
            return
        row = self._active
        if row is None:
            self._set_status(2, "还没有选中的动物事件：先在左侧动物事件表选一条，或点「新建」。", ok=False)
            return
        entries: list[AE.CoordEntry] = []
        for r in self.coord_rows:
            nm = r["edit"].text().strip()
            if nm:
                entries.append(AE.CoordEntry(name=nm, self_closing=True))
        if not entries:
            self._set_status(2, "还没有事件引入：先填事件名（或在「动物事件」页填好事件名）再保存。",
                             ok=False)
            return
        if not snapshots.request_write_permission(f"保存事件的引入（{AE.COORDS_FILE}）"):
            return
        plan = AE.plan_save_coords(self._mission, entries, group=row.name)
        if not plan.ok:
            self._set_status(2, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._after_coords_saved(row, entries, [f"无需写入：{'；'.join(plan.notes) or '事件引入已存在。'}"])
            return
        msg = self._confirm_text(
            f"将把事件引入写入型合并进 {AE.COORDS_FILE}（只加 / 跳过 <event name=\"…\" />，"
            "原文件其余内容逐字节保留，写前备份）：", plan)
        ans = QMessageBox.question(
            self, "确认写入事件的引入", msg, _YES_NO, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(2, "写入失败：" + "；".join(res.errors), ok=False)
            return
        lines = [f"✓ 已写入事件的引入（{AE.COORDS_FILE}）："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        lines.append("重启服务器后生效；接着到「文件的引入」页把活动区域文件引入 cfgenvironment.xml。")
        self._after_coords_saved(row, entries, lines)

    def _after_coords_saved(self, row: _AnimalRow, entries: list[AE.CoordEntry],
                            lines: list[str]) -> None:
        names = [e.name for e in entries]
        lines = list(lines)
        if row.origin == "saved":
            AE.upsert_bundle(self._mission, name=row.name, events=names)
            self._select_after_reload = row.name
            self._reload_meta()
        else:
            row.coords_import = names
            self._update_row_item(row)
            lines.append("这组动物事件还没写进事件文件：请到「动物事件」页点「写入事件文件并登记经济核心」完成登记。")
        self._set_status(2, "\n".join(lines), ok=True)
        self.filesChanged.emit()
        self.notice.emit("ok", f"事件的引入已写入 {AE.COORDS_FILE}（{len(names)} 个）")

    # ------------------------------------------------------------------ 保存：文件的引入
    def _click_save_env(self) -> None:
        if self._mission is None:
            self._set_status(3, "还没有地图配置目录，不能写入。", ok=False)
            return
        row = self._active
        if row is None:
            self._set_status(3, "还没有选中的动物事件：先在左侧动物事件表选一条，或点「新建」。", ok=False)
            return
        files: list[AE.EnvFile] = []
        for r in self.env_file_rows:
            p = r["edit"].text().strip().replace("\\", "/")
            if p:
                files.append(AE.EnvFile(path=p))
        terrs: list[AE.EnvTerritory] = []
        for r in self.env_terr_rows:
            nm = r["name"].text().strip()
            if not nm:
                continue
            terrs.append(AE.EnvTerritory(
                name=nm,
                typ=r["typ"].text().strip() or "Herd",
                behavior=r["behavior"].text().strip() or "DZWolfGroupBeh",
                usable=r["usable"].text().strip()))
        if not files and not terrs:
            self._set_status(3, "还没有可写入的引入内容（至少填文件路径或领地）。", ok=False)
            return
        if not snapshots.request_write_permission(f"保存文件的引入（{AE.ENV_FILE}）"):
            return
        evs = self._active_event_names() or list(row.events)
        plan = AE.plan_save_env(self._mission, files, terrs, events=evs, group=row.name)
        if not plan.ok:
            self._set_status(3, self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._after_env_saved(row, files, terrs, [f"无需写入：{'；'.join(plan.notes) or '没有需要写入的改动。'}"])
            return
        msg = self._confirm_text(
            f"将把文件的引入写入型合并进 {AE.ENV_FILE}（只加 file 行 / 替换或追加领地，"
            "原文件其余内容逐字节保留，写前备份）：", plan)
        ans = QMessageBox.question(
            self, "确认写入文件的引入", msg, _YES_NO, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(3, "写入失败：" + "；".join(res.errors), ok=False)
            return
        lines = [f"✓ 已写入文件的引入（{AE.ENV_FILE}）："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        lines.append("重启服务器后生效；四块内容齐了，动物事件就装完整了。")
        self._after_env_saved(row, files, terrs, lines)

    def _after_env_saved(self, row: _AnimalRow, files: list[AE.EnvFile],
                         terrs: list[AE.EnvTerritory], lines: list[str]) -> None:
        lines = list(lines)
        tfile = files[0].path if files else ""
        tnames = [t.name for t in terrs]
        if row.origin == "saved":
            AE.upsert_bundle(self._mission, name=row.name,
                             territory_file=tfile or None, territories=tnames or None)
            pend = self._pending.get((row.name or "").lower())
            if pend is not None:
                pend.pop("env_files", None)
                pend.pop("env_terrs", None)
                if not pend:
                    self._pending.pop((row.name or "").lower(), None)
            self._select_after_reload = row.name
            self._reload_meta()
        else:
            if tfile:
                row.territory_file = tfile
            row.territories = tnames
            row.env_files_import = list(files)
            row.env_terrs_import = [AE.EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                                    usable=t.usable, extra=list(t.extra or []))
                                    for t in terrs]
            self._update_row_item(row)
            lines.append("这组动物事件还没写进事件文件：请到「动物事件」页点「写入事件文件并登记经济核心」完成登记。")
        self._set_status(3, "\n".join(lines), ok=True)
        self.filesChanged.emit()
        self.notice.emit("ok", f"文件的引入已写入 {AE.ENV_FILE}")

    # ------------------------------------------------------------------ 新建 / 关联 / 删除
    def _choose_new_mode(self) -> str | None:
        dlg = _NewModeDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.choice
        return None

    def _ask_link_dog(self) -> dict | None:
        dlg = _LinkDogDialog(self, self._map_name)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.payload
        return None

    def _preset_mod_dirs(self) -> list[tuple[str, Path]]:
        """当前已挂载（预设）模组目录：与「安装经济核心文件 → 扫描已挂载模组」同一口径。"""
        ws = self._workspace() if callable(self._workspace) else self._workspace
        if ws is None:
            return []
        try:
            from . import ce_scan
            return ce_scan.linked_mod_dirs(ws)
        except Exception:  # noqa: BLE001
            return []

    def _ask_preset_dog(self) -> dict | None:
        """「新建 → 识别预设模组」：扫描当前已挂载模组里的狗狗类动物事件。"""
        mods = self._preset_mod_dirs()
        if not mods:
            self._set_status(
                0, "没有已挂载的模组：先在主界面套用模组预设（或检查模组链接），"
                   "再回来点「新建 → 识别预设模组」。", ok=False)
            return None
        dlg = _PresetDogDialog(self, self._map_name, mods,
                               AE.event_defs_from_disk(self._mission))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.payload
        return None

    def _find_row_by_name(self, name: str) -> _AnimalRow | None:
        low = (name or "").strip().lower()
        if not low:
            return None
        for r in self._ordered_rows():
            if (r.name or "").strip().lower() == low:
                return r
        return None

    def _warn_duplicate_name(self, name: str) -> bool:
        hit = self._find_row_by_name(name)
        if hit is None:
            return False
        self._set_status(
            0, f"动物事件表里已经有同名动物事件「{hit.label}」：请换一个组名，"
               "或直接选中它继续编辑 / 删除。", ok=False)
        return True

    def _on_new_clicked(self) -> None:
        if self._mission is None or not self._mission.is_dir():
            self._set_status(0, "还没有地图配置目录（先在主界面绑定服务器），不能新建 / 关联动物事件。",
                             ok=False)
            return
        mode = self._choose_new_mode()
        if mode == "new":
            dlg = _NameDialog(self, "新建动物事件")
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            if self._warn_duplicate_name(dlg.name):
                return
            self._start_new_event(dlg.name)
        elif mode == "link":
            payload = self._ask_link_dog()
            if not payload:
                return
            self._start_link_import(payload)
        elif mode == "preset":
            payload = self._ask_preset_dog()
            if not payload:
                return
            self._start_preset_import(payload)

    def _start_new_event(self, bundle_name: str) -> None:
        row = _AnimalRow(
            name=bundle_name, origin="draft",
            territory_file=AE.DEFAULT_TERRITORY_REL,
            cards=[{"draft": AE.EventDraft(name="", children=[], nominal=6, mn=1, mx=5),
                    "saved": False}],
            territories_seed=[])
        self._drafts.append(row)
        self._rebuild_table(select_row=row)
        self.tabs.set_current(0)
        if self.event_cards:
            first = self.event_cards[0]
            first.set_expanded(True)
            if first.ed_name is not None:
                first.ed_name.setFocus()
        self._set_status(
            0, f"新建动物事件「{bundle_name}」：第 1 步填事件名、目标数 / 最少 / 最多和动物列表"
               "（点「＋ 添加动物」），再点「写入事件文件并登记经济核心」。"
               f"组名「{bundle_name}」只记在动物事件表（内部索引）里。", ok=True)

    def _start_link_import(self, payload: dict) -> None:
        name = str(payload.get("name") or "").strip()
        info = payload.get("info") or {}
        if not name:
            self._set_status(0, "关联载入前必须先给动物事件起组名。", ok=False)
            return
        if self._warn_duplicate_name(name):
            return
        problems: list[str] = []
        ev_defs: list[AE.EventDraft] = []
        if info.get("events") is not None:
            try:
                ev_defs = AE.parse_event_defs(AE._read_text(info["events"]))
            except (OSError, UnicodeDecodeError) as exc:
                problems.append(f"读取事件文件失败：{exc}")
            if not problems and not ev_defs:
                problems.append("事件文件里没有解析到动物事件（需要 <event name=…> 的 events XML）")
        tpath = info.get("territory")
        terrs: list[AE.Territory] = []
        if tpath is not None:
            terrs = AE.read_territories(tpath)
        coords: list[AE.CoordEntry] = []
        if info.get("coords") is not None:
            try:
                coords = AE.parse_coord_snippet(AE._read_text(info["coords"]))
            except (OSError, UnicodeDecodeError) as exc:
                problems.append(f"读取坐标片段失败：{exc}")
        env_files: list[AE.EnvFile] = []
        env_terrs: list[AE.EnvTerritory] = []
        if info.get("env") is not None:
            try:
                env_files, env_terrs = AE.parse_env_snippet(AE._read_text(info["env"]))
            except (OSError, UnicodeDecodeError) as exc:
                problems.append(f"读取环境片段失败：{exc}")
        if problems:
            self._set_status(0, "关联载入解析失败：" + "；".join(problems), ok=False)
            return
        if not ev_defs and not terrs and not coords and not env_files and not env_terrs:
            self._set_status(0, "没有可载入的内容：所选目录里没找到动物事件 / 活动区域 / 引入片段。",
                             ok=False)
            return
        cards: list[dict] = [{"draft": _copy_draft(d), "saved": False} for d in ev_defs]
        if not cards:
            cards = [{"draft": AE.EventDraft(name="", children=[], nominal=6, mn=1, mx=5),
                      "saved": False}]
        rel = AE.suggest_territory_rel(tpath) if tpath is not None else AE.DEFAULT_TERRITORY_REL
        if not env_files and (terrs or env_terrs):
            env_files = [AE.EnvFile(path=rel)]
        row = _AnimalRow(
            name=name, origin="draft",
            territory_file=rel,
            territories=[t.name for t in env_terrs],
            source=str(info.get("base") or ""),
            cards=cards,
            territories_seed=_copy_territories(terrs),
            coords_import=[c.name for c in coords],
            env_files_import=list(env_files),
            env_terrs_import=[AE.EnvTerritory(name=t.name, typ=t.typ, behavior=t.behavior,
                                              usable=t.usable, extra=list(t.extra or []))
                              for t in env_terrs],
        )
        bits: list[str] = []
        if ev_defs:
            bits.append(f"事件 {len(ev_defs)} 个（{'、'.join(d.name for d in ev_defs[:4])}）")
        if terrs:
            bits.append(f"活动区域 {len(terrs)} 领地 / {sum(len(t.zones) for t in terrs)} 区域")
        if coords:
            bits.append(f"事件引入 {len(coords)} 条")
        if env_files or env_terrs:
            bits.append(f"文件引入 {len(env_files)} 条 / 领地引入 {len(env_terrs)} 个")
        row.import_note = "、".join(bits) or "无内容"
        self._drafts.append(row)
        self._rebuild_table(select_row=row)
        self.tabs.set_current(0)
        msg = (f"已关联载入动物事件「{name}」（还没写入磁盘）：{row.import_note}。"
               "四个页签逐项检查后保存：① 动物事件 → ② 动物活动区域 → ③ 事件的引入 → ④ 文件的引入。")
        self._set_status(0, msg, ok=True)
        self.notice.emit("ok", f"已关联载入动物事件「{name}」：{row.import_note}")

    def _start_preset_import(self, payload: dict) -> None:
        """「识别预设模组」点「添加」：一次性把四块内容写进地图配置并登记到动物事件表。"""
        name = str(payload.get("name") or "").strip()
        cand: AE.DogModCandidate | None = payload.get("cand")
        install_event = bool(payload.get("install_event", True))
        if cand is None or not cand.ok:
            self._set_status(
                0, "识别结果不完整，不能添加："
                   + ((cand.reason if cand is not None else "") or "没有识别到动物事件"), ok=False)
            return
        if not name:
            self._set_status(0, "识别添加前必须先给动物事件起组名。", ok=False)
            return
        if self._mission is None or not self._mission.is_dir():
            self._set_status(0, "还没有地图配置目录（先在主界面绑定服务器），不能添加动物事件。", ok=False)
            return
        if self._warn_duplicate_name(name):
            return
        if not snapshots.request_write_permission(f"识别并添加动物事件「{name}」"):
            return
        plan, meta = AE.plan_import_dog_mod(self._mission, cand, bundle_name=name,
                                            install_event=install_event)
        if not plan.ok:
            self._set_status(0, "识别添加失败：" + self._errors_text(plan.errors), ok=False)
            return
        if not plan.edits:
            self._after_preset_import(name, cand, meta, [], [])
            return
        if not cand.missing_events:
            ev_line = f"  事件 {'、'.join(meta['events'])}（已在经济核心，直接关联）；\n"
        elif install_event:
            ev_line = f"  事件 {'、'.join(meta['events'])}（写入 MOD_events 并登记经济核心）；\n"
        else:
            ev_line = f"  事件 {'、'.join(meta['events'])}（未勾选安装：不写入经济核心）；\n"
        msg = self._confirm_text(
            f"将识别并添加动物事件「{name}」（来自 {cand.mod}）：\n"
            + ev_line +
            f"  活动区域 {cand.territory_path.name} → {meta['territory_file']}；\n"
            f"  事件引入写入 {AE.COORDS_FILE}；文件引入写入 {AE.ENV_FILE}。\n"
            "只动这几块，其余内容逐字节保留：", plan)
        ans = QMessageBox.question(
            self, "确认添加动物事件", msg, _YES_NO, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = VE.apply_plan(plan)
        if not res.ok:
            self._set_status(0, "写入失败：" + "；".join(res.errors), ok=False)
            return
        self._after_preset_import(name, cand, meta, res.lines, res.backups)

    def _after_preset_import(self, name: str, cand: AE.DogModCandidate, meta: dict,
                             res_lines: list[str], backups: list[Path]) -> None:
        defs = AE.event_defs_from_disk(self._mission)
        labels: list[str] = []
        for nm in meta.get("events") or []:
            hit = defs.get(nm)
            if hit is not None and hit[0] not in labels:
                labels.append(hit[0])
        AE.upsert_bundle(
            self._mission, name=name, events=list(meta.get("events") or []),
            event_file=labels[0] if labels else str(meta.get("event_file") or ""),
            territory_file=meta.get("territory_file") or None,
            territories=list(meta.get("territories") or []) or None,
            source=str(meta.get("source") or ""))
        self._pending.pop((name or "").strip().lower(), None)
        lines = [f"✓ 已识别并添加动物事件「{name}」（来自 {cand.mod}）："]
        if res_lines:
            lines += [f"  · {ln}" for ln in res_lines]
        else:
            lines.append("  · 四块内容都已存在且一致，没有写入文件（只登记到动物事件表）")
        if cand.missing_events and not meta.get("install_event", True):
            lines.append("  · 事件文件未安装：事件还没写入经济核心，可在第 1 页保存补上")
        if backups:
            lines.append("备份：" + "、".join(b.name for b in backups))
        lines.append("重启服务器后生效；四个页签已载入这条动物事件，可继续检查 / 修改。")
        self._select_after_reload = name
        self._reload_meta()
        self.tabs.set_current(0)
        self._set_status(0, "\n".join(lines), ok=True)
        self.filesChanged.emit()
        self.notice.emit("ok", f"已识别并添加动物事件「{name}」（{cand.mod}）")

    def _on_delete_clicked(self) -> None:
        row = self._active
        if row is None:
            self._set_status(0, "先在左侧动物事件表里选一条要删除的动物事件。", ok=False)
            return
        if row.origin == "draft":
            name = row.label
            self._drafts = [r for r in self._drafts if r is not row]
            self._active = None
            self._reload_meta()
            self._set_status(
                0, f"已移除草稿动物事件「{name}」（还没写入磁盘，不影响任何文件）。", ok=True)
            self.notice.emit("ok", f"已移除草稿动物事件「{name}」")
            return
        if self._mission is None:
            self._set_status(0, "还没有地图配置目录，不能删除。", ok=False)
            return
        name = row.name
        if not snapshots.request_write_permission(f"删除动物事件「{name}」"):
            return
        ev_txt = "、".join(row.events[:5]) or "无"
        msg = (
            f"将删除动物事件「{name}」：\n"
            f"· 从事件文件里剪掉事件块（{ev_txt}）；若托管事件文件 {AE.MANAGED_EVENTS_FILE} 删空，"
            "连文件与经济核心登记一起去掉；\n"
            f"· 从 {AE.COORDS_FILE} 里剪掉同名事件引入；\n"
            f"· 从 {AE.ENV_FILE} 里剪掉它的领地块与 file 行（别的动物事件共用则保留）；\n"
            f"· 删除活动区域文件 {row.territory_file or '（无）'}（没有别的动物事件共用时；先备份）；\n"
            f"· 从动物事件表内部索引（{AE.MANIFEST_FILE}）移除这条动物事件。\n\n"
            "写入前会备份原文件；重启服务器后生效。确定删除？")
        ans = QMessageBox.question(
            self, "确认删除动物事件", msg, _YES_NO, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = AE.delete_bundle(self._mission, name)
        if not res.ok:
            self._set_status(0, "删除失败：" + "；".join(res.errors or ["未知错误"]), ok=False)
            return
        lines = [f"✓ 已删除动物事件「{name}」："]
        lines += [f"  · {ln}" for ln in res.lines]
        if res.backups:
            lines.append("备份：" + "、".join(b.name for b in res.backups))
        self._active = None
        self._pending.pop((name or "").strip().lower(), None)
        self._reload_meta()
        self._set_status(0, "\n".join(lines), ok=True)
        self.filesChanged.emit()
        self.notice.emit("ok", f"已删除动物事件「{name}」")

    # ------------------------------------------------------------------ 状态 / 上下文
    def _set_status(self, idx: int, text: str, ok: bool = True) -> None:
        labels = [self.status1, self.status2, self.status3, self.status4]
        lab = labels[idx]
        lab.setText(text)
        lab.setVisible(bool(text))
        lab.setStyleSheet(f"color:{T.ACCENT if ok else T.WARN};")

    @staticmethod
    def _errors_text(errors: list[str], limit: int = 6) -> str:
        return _errors_text(errors, limit)

    @staticmethod
    def _confirm_text(head: str, plan: VE.Plan) -> str:
        return _confirm_text(head, plan)

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)

    def _apply_problems(self) -> None:
        if self._problems:
            msg = "缺少文件，暂时不能写入：" + "；".join(self._problems)
            for i in range(4):
                self._set_status(i, msg, ok=False)
            self._had_problems = True
        elif self._had_problems:
            for i in range(4):
                self._set_status(i, "", ok=True)
            self._had_problems = False

    def _mission_signature(self) -> tuple:
        """相关文件签名（路径 + mtime_ns + size）：文件没变就不用整页重读重建。"""
        m = self._mission
        if m is None or not m.is_dir():
            return ()
        paths: list[Path] = [
            m / "db" / AE.EVENTS_FILE,
            m / AE.COORDS_FILE,
            m / AE.ENV_FILE,
            m / AE.CE_CONFIG,
            AE.manifest_path(m),
            AE.managed_events_path(m),
        ]
        try:
            paths += [p for _l, p in VE.registered_event_files(m)]
        except Exception:  # noqa: BLE001
            pass
        try:
            env_dir = m / "env"
            if env_dir.is_dir():
                paths += sorted(env_dir.glob("*.xml"))
        except OSError:
            pass
        sig: list[tuple[str, int, int]] = []
        for p in paths:
            try:
                st = p.stat()
                sig.append((str(p).lower(), st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((str(p).lower(), 0, -1))
        return tuple(sig)

    def _reload_meta(self) -> None:
        """重读事件定义 / 坐标 / 环境引入 / 动物事件清单（保留草稿与关联载入内容）。"""
        self._problems = []
        self._defs = {}
        self._animal_sugs = []
        self._coord_names = set()
        self._env_state = {"exists": False, "text": "", "enc": "utf-8", "nl": "\n",
                           "files": [], "territories": {}}
        self._saved_bundles = []
        m = self._mission
        if m is None or not m.is_dir():
            self._problems.append("还没有地图配置目录（先在主界面绑定服务器）")
        else:
            if not (m / "db" / AE.EVENTS_FILE).is_file():
                self._problems.append(f"缺少 db/{AE.EVENTS_FILE}（经济核心事件文件）")
            self._defs = AE.event_defs_from_disk(m)
            self._animal_sugs = AE.animal_suggestions_all(m)
            self._coord_names = set(AE.read_coord_state(m).keys())
            self._env_state = AE.read_env_state(m)
            for st in AE.installed_bundles(m):
                self._saved_bundles.append(_AnimalRow(
                    name=st.name, origin="saved", events=list(st.events),
                    event_file=st.event_file, territory_file=st.territory_file,
                    territories=list(st.territories), source=st.source,
                    status=st, cards=None))
        if self._animal_model.stringList() != self._animal_sugs:
            self._animal_model.setStringList(self._animal_sugs)
        for c in self.event_cards:
            c.apply_animal_suggestions(self._animal_sugs)
        self._apply_problems()
        self._rebuild_table()
        self._meta_sig = self._mission_signature()

    def _reset_for_mission(self) -> None:
        self._drafts = []
        self._rows = []
        self._saved_bundles = []
        self._defs = {}
        self._select_after_reload = None
        self._pending = {}
        self._active = None
        for i in range(4):
            self._set_status(i, "", ok=True)
        self._had_problems = False
        self.tabs.set_current(0)
        self._on_tab_changed(0)
        self._loading = True
        self.ed_territory_rel.setText("")
        self._loading = False
        self._building = True
        for card in self.event_cards:
            self.event_box.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.event_cards.clear()
        self._clear_territory_cards()
        self._clear_coord_rows()
        self._clear_env_rows()
        self._building = False
        self._update_event_summary()
        self._update_territory_summary()
        self._update_coord_summary()
        self._update_env_summary()

    def set_settings(self, settings) -> None:
        """主窗口注入 settings 读取回调（保留接口，便于以后记住上次模组目录）。"""
        if settings is None:
            self._settings = None
        elif callable(settings):
            self._settings = settings
        else:
            self._settings = (lambda s=settings: s)

    def set_workspace(self, workspace) -> None:
        """地图配置页注入工作区读取回调（「识别预设模组」扫描已挂载模组用）。"""
        if workspace is None:
            self._workspace = None
        elif callable(workspace):
            self._workspace = workspace
        else:
            self._workspace = (lambda w=workspace: w)

    def set_context(self, mission: Path | None, map_name: str = "") -> None:
        """进入功能时调用：换了地图就重置；同一地图且磁盘没变只同步状态，不整页重读重建。"""
        p = Path(mission) if mission else None
        mn = (map_name or (p.name if p is not None else "")).strip()
        switched = False
        if p != self._mission:
            self._mission = p
            self._map_name = mn
            self._reset_for_mission()
            switched = True
        else:
            self._map_name = mn or self._map_name
        if not switched and p is not None and p.is_dir() \
                and self._meta_sig is not None and self._meta_sig == self._mission_signature():
            return
        self._reload_meta()

    def refresh(self) -> None:
        """强制重读（存档点回档后调用）。"""
        if self._mission is not None:
            self._meta_sig = None
            self._reload_meta()
