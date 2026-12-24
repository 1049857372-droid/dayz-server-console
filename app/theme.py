"""全局视觉主题：调色板、字体、QSS 样式表。

设计基调：暗色 + 荧光绿，等宽字体，细边框与四角括角，终端质感。
"""
from __future__ import annotations

from string import Template

from PySide6.QtGui import QColor, QFont

# ---------------------------------------------------------------- 调色板
BG = "#040705"
BG_DEEP = "#020402"
PANEL = "#08110B"
PANEL_ALT = "#0B1710"
PANEL_HEAD = "#0E1D14"
HOVER = "#12281B"
SEL = "#17402A"

BORDER = "#12341F"
BORDER_HI = "#1E7A48"
GRID = "#0C1F14"

ACCENT = "#3BFF8B"
ACCENT_DIM = "#1E9A58"
ACCENT_DARK = "#0F4A2A"

TEXT = "#B7F5CE"
TEXT_DIM = "#6BAF88"
MUTED = "#4C8064"          # 原来 #3F6E55 对照度不足，注释/提示类文字看不清

DANGER = "#FF4D62"
DANGER_DIM = "#8C2130"
WARN = "#FFC24B"
INFO = "#5AD8FF"

LEVEL_COLORS = {
    "info": TEXT_DIM,
    "ok": ACCENT,
    "warn": WARN,
    "error": DANGER,
    "sys": INFO,
    "dim": MUTED,
}


def qc(name: str, alpha: int = 255) -> QColor:
    c = QColor(name)
    c.setAlpha(alpha)
    return c


# ---------------------------------------------------------------- 字体
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "JetBrains Mono", "Microsoft YaHei UI"]


def mono_font(size: int = 10, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setPointSize(size)
    f.setBold(bold)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def disp_font(size: int = 11, bold: bool = True) -> QFont:
    """标题类字体：略收紧字距，增强"仪表盘"观感。"""
    f = mono_font(size, bold)
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
    return f


# ---------------------------------------------------------------- QSS
_QSS = Template(
    """
* {
    outline: 0;
}
QWidget {
    color: $TEXT;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI";
    font-size: 10pt;
}
QMainWindow, #root, QDialog {
    background: $BG;
}
QToolTip {
    background: $PANEL_ALT;
    color: $ACCENT;
    border: 1px solid $BORDER_HI;
    padding: 4px 8px;
}

/* ---------------- 面板 ---------------- */
#panel {
    background: $PANEL;
    border: 1px solid $BORDER;
}
#panel:hover {
    border: 1px solid #175332;
}
#panelHead {
    background: $PANEL_HEAD;
    border: 0px;
    border-bottom: 1px solid $BORDER;
}
#panelTitle {
    color: $ACCENT;
    font-weight: bold;
    letter-spacing: 1px;
}
#panelHint {
    color: $MUTED;
    font-size: 9pt;
}
#panelBody { background: transparent; border: 0px; }

/* ---------------- 顶栏 ---------------- */
#topBar {
    background: $BG_DEEP;
    border-bottom: 1px solid $BORDER;
}
#brand {
    color: $ACCENT;
    font-weight: bold;
    letter-spacing: 2px;
}
#brandSub {
    color: $MUTED;
    font-size: 8pt;
    letter-spacing: 1px;
}

/* 顶栏版本号后面的分辨率下拉：小号、贴着徽标，不抢视线 */
QComboBox#resPick {
    background: #08170E;
    border: 1px solid $ACCENT_DARK;
    color: $ACCENT;
    padding: 0 2px 0 6px;
    min-height: 18px;
}
QComboBox#resPick:hover { border: 1px solid $ACCENT_DIM; color: $TEXT; }
QComboBox#resPick::drop-down { border: 0px; width: 0px; }
QPushButton#resCaret {
    border: 1px solid $ACCENT_DARK;
    border-left: 0px;
    color: $ACCENT;
    padding: 0px;
    font-size: 7pt;
}
QPushButton#resCaret:hover { border-color: $ACCENT_DIM; color: $TEXT; background: $HOVER; }
QComboBox#resPick QAbstractItemView {
    background: $PANEL_ALT;
    border: 1px solid $BORDER_HI;
    color: $TEXT;
    selection-background-color: $SEL;
    selection-color: $ACCENT;
    padding: 2px;
}

/* ---------------- 按钮 ---------------- */
QPushButton {
    background: transparent;
    border: 1px solid $BORDER;
    color: $TEXT_DIM;
    padding: 6px 12px;
}
QPushButton:hover {
    background: $HOVER;
    border: 1px solid $BORDER_HI;
    color: $ACCENT;
}
QPushButton:pressed { background: $SEL; }
QPushButton:checked {
    background: $SEL;
    border: 1px solid $ACCENT_DIM;
    color: $ACCENT;
}
QPushButton:disabled { color: #2A4A38; border-color: #0D2317; }

QPushButton#btnPrimary {
    background: #0B2917;
    border: 1px solid $ACCENT_DIM;
    color: $ACCENT;
    font-weight: bold;
    letter-spacing: 1px;
}
QPushButton#btnPrimary:hover {
    background: #123A21;
    border: 1px solid $ACCENT;
}
QPushButton#btnDanger {
    background: #2A0E13;
    border: 1px solid $DANGER_DIM;
    color: $DANGER;
    font-weight: bold;
}
QPushButton#btnDanger:hover {
    background: #3A1219;
    border: 1px solid $DANGER;
}
QPushButton#btnPrimary:disabled {
    color: #2C5A42;
    border-color: #123322;
    background: #08150E;
}
QPushButton#btnDanger:disabled {
    color: #5A2730;
    border-color: #3A1A20;
    background: #150A0C;
}
QPushButton#btnGhost {
    border: 1px solid transparent;
    color: $MUTED;
    padding: 4px 8px;
}
QPushButton#btnGhost:hover {
    border: 1px solid $BORDER;
    color: $ACCENT;
    background: $HOVER;
}
QPushButton#btnOutline {
    background: #060F0A;
    border: 1px solid $ACCENT_DARK;
    color: $TEXT_DIM;
    padding: 6px 12px;
}
QPushButton#btnOutline:hover {
    background: $HOVER;
    border: 1px solid $ACCENT_DIM;
    color: $ACCENT;
}
QPushButton#btnOutline:disabled { color: #2A4A38; border-color: #0D2317; background: #050907; }
QPushButton#btnMini {
    background: $PANEL_ALT;
    border: 1px solid $BORDER;
    color: $TEXT_DIM;
    padding: 0px;
    font-size: 9pt;
}
QPushButton#btnMini:hover {
    background: $HOVER;
    border: 1px solid $ACCENT_DIM;
    color: $ACCENT;
}
QPushButton#winBtn {
    border: 1px solid transparent;
    color: $MUTED;
    padding: 0px;
    font-size: 11pt;
}
QPushButton#winBtn:hover { background: $HOVER; color: $ACCENT; border: 1px solid $BORDER; }
QPushButton#winClose:hover { background: #3A1219; color: $DANGER; border: 1px solid $DANGER_DIM; }

QPushButton#menuBtn {
    border: 1px solid transparent;
    color: $TEXT_DIM;
    padding: 4px 10px;
    letter-spacing: 1px;
}
QPushButton#menuBtn:hover { color: $ACCENT; background: $HOVER; border: 1px solid $BORDER; }

/* ---------------- 页面页签 ---------------- */
#pageTabs {
    background: $BG_DEEP;
    border-bottom: 1px solid $BORDER;
}
QPushButton#pageTab {
    background: transparent;
    border: 1px solid $BORDER;
    color: $MUTED;
    padding: 7px 28px;
    font-weight: bold;
    letter-spacing: 2px;
}
QPushButton#pageTab:hover {
    background: $HOVER;
    border: 1px solid $BORDER_HI;
    color: $TEXT;
}
QPushButton#pageTab:checked {
    background: #0A2415;
    border: 1px solid $ACCENT_DIM;
    color: $ACCENT;
}
QPushButton#subTab {
    background: transparent;
    border: 1px solid $BORDER;
    color: $TEXT_DIM;
    padding: 6px 20px;
    letter-spacing: 1px;
}
QPushButton#subTab:hover { background: $HOVER; border: 1px solid $BORDER_HI; color: $TEXT; }
/* 不可用的子页签（如 spawnabletypes / events 编辑第一版的可视化）要明显变暗，
   否则 #subTab 的 color 会盖过 QPushButton:disabled，看起来像可点 */
QPushButton#subTab:disabled {
    background: transparent;
    border: 1px solid #0D2317;
    color: #2A4A38;
}
QPushButton#subTab:checked {
    background: $SEL;
    border: 1px solid $ACCENT_DIM;
    color: $ACCENT;
    font-weight: bold;
}
#subTabs { background: transparent; }
#configEmpty { color: $MUTED; font-size: 10pt; }
#configKicker { color: $MUTED; font-size: 8pt; letter-spacing: 4px; }
#configEmptyTitle { color: $ACCENT_DIM; font-size: 12pt; letter-spacing: 2px; }
#docState { color: $MUTED; font-size: 8pt; letter-spacing: 1px; }

/* 通用文本域：表单里没单独设 objectName 的 QPlainTextEdit 也必须是深色，
   否则 Qt 默认白底 + 本主题浅色字 = 看不见内容（VPP 管理的 ID 框踩过） */
QPlainTextEdit {
    background: $BG_DEEP;
    border: 1px solid $BORDER;
    color: $TEXT;
    padding: 4px 6px;
    selection-background-color: $SEL;
    selection-color: $ACCENT;
}

/* 文档模式编辑器 */
QPlainTextEdit#docEditor {
    background: $BG_DEEP;
    border: 1px solid $BORDER;
    color: $TEXT;
    padding: 6px 8px;
    selection-background-color: $SEL;
    selection-color: $ACCENT;
}
QPlainTextEdit#docEditor:focus { border: 1px solid $BORDER_HI; }

/* 结果报告弹窗里的只读文本区 */
QPlainTextEdit#reportText {
    background: $BG_DEEP;
    border: 1px solid $BORDER;
    color: $TEXT;
    padding: 8px 10px;
    selection-background-color: $SEL;
    selection-color: $ACCENT;
}

/* 可视化模式表单 */
QLineEdit#cfgSearch {
    background: $BG_DEEP;
    border: 1px solid $ACCENT_DARK;
    color: $TEXT;
    padding: 0 10px;
}
QLineEdit#cfgSearch:hover { border: 1px solid $BORDER_HI; }
QLineEdit#cfgSearch:focus { border: 1px solid $ACCENT; background: #05100A; }

QLineEdit#cfgInput,
QSpinBox#cfgInput,
QDoubleSpinBox#cfgInput,
QComboBox#cfgInput {
    background: $BG_DEEP;
    border: 1px solid $ACCENT_DARK;
    color: $TEXT;
    padding: 2px 8px;
    min-height: 20px;
}
QLineEdit#cfgInput:hover,
QSpinBox#cfgInput:hover,
QDoubleSpinBox#cfgInput:hover,
QComboBox#cfgInput:hover { border: 1px solid $BORDER_HI; }
QLineEdit#cfgInput:focus,
QSpinBox#cfgInput:focus,
QDoubleSpinBox#cfgInput:focus,
QComboBox#cfgInput:focus { border: 1px solid $ACCENT; background: #05100A; }
QLineEdit#cfgInput:disabled,
QSpinBox#cfgInput:disabled,
QDoubleSpinBox#cfgInput:disabled,
QComboBox#cfgInput:disabled {
    color: #52836A;                 /* 禁用可读：太暗会看不出里面填的是 0.00 还是 1.00 */
    border: 1px solid #0D2317;
    background: #060C08;
}

/* 紧凑输入框：cfggameplay 可视化用（2026-11-10 用户要求行高缩短）
   高度 = min-height 18 + padding 1×2 + border 1×2 = 22px，正好一行 */
QLineEdit#gpInput,
QSpinBox#gpInput,
QDoubleSpinBox#gpInput,
QComboBox#gpInput {
    background: $BG_DEEP;
    border: 1px solid $ACCENT_DARK;
    color: $TEXT;
    padding: 1px 6px;
    min-height: 18px;
    max-height: 18px;
}
QLineEdit#gpInput:hover,
QSpinBox#gpInput:hover,
QDoubleSpinBox#gpInput:hover,
QComboBox#gpInput:hover { border: 1px solid $BORDER_HI; }
QLineEdit#gpInput:focus,
QSpinBox#gpInput:focus,
QDoubleSpinBox#gpInput:focus,
QComboBox#gpInput:focus { border: 1px solid $ACCENT; background: #05100A; }

QPushButton#cfgChoice {
    background: $BG_DEEP;
    border: 1px solid $ACCENT_DARK;
    color: $TEXT;
    padding: 0 12px;
    text-align: left;
}
QPushButton#cfgChoice:hover {
    border: 1px solid $BORDER_HI;
    background: #05100A;
    color: $ACCENT;
}
QPushButton#cfgChoice:pressed { background: $SEL; border: 1px solid $ACCENT; }

#cfgGroup { color: $ACCENT_DIM; letter-spacing: 2px; }
#cfgLabel { color: $TEXT; }
#cfgKey { color: $MUTED; }
#cfgUnit { color: $MUTED; }
#cfgNote { color: $WARN; }

/* 经济核心（CE）安装列表 */
#ceBlock {
    background: $PANEL_ALT;
    border: 1px solid $BORDER;
    border-radius: 2px;
}
#ceBlockHead {
    background: $PANEL_HEAD;
    border-bottom: 1px solid $BORDER;
}
#ceFolder { color: $ACCENT; }
#ceCount { color: $MUTED; }
#ceFileRow {
    background: transparent;
    border: 0;
    border-bottom: 1px solid $GRID;
}
#ceFileRow:hover { background: $HOVER; }
#ceFileName { color: $TEXT; }
#ceChip {
    background: $SEL;
    border: 1px solid $ACCENT_DARK;
    color: $ACCENT_DIM;
    padding: 1px 7px;
    border-radius: 2px;
}
#ceState { color: $TEXT_DIM; }
#ceHint { color: $MUTED; }
#ceEmpty { color: $MUTED; }


/* 左栏大按钮 */
QPushButton#railBtn {
    text-align: left;
    padding: 12px 14px;
    border: 1px solid $BORDER;
    background: $PANEL;
    color: $TEXT;
    font-weight: bold;
    letter-spacing: 2px;
}
QPushButton#railBtn:hover {
    border: 1px solid $BORDER_HI;
    background: #0D2016;
    color: $ACCENT;
}
QPushButton#railBtn[variant="primary"] {
    border: 1px solid $ACCENT_DIM;
    background: #0A2415;
    color: $ACCENT;
}
QPushButton#railBtn[variant="primary"]:hover { border: 1px solid $ACCENT; background: #10321D; }
QPushButton#railBtn[variant="danger"] {
    border: 1px solid $DANGER_DIM;
    background: #210C10;
    color: #FF8A97;
}
QPushButton#railBtn[variant="danger"]:hover { border: 1px solid $DANGER; background: #300F15; color: $DANGER; }
QPushButton#railBtn:disabled { color: #2A4A38; border-color: #0D2317; background: #060C08; }

/* ---------------- 列表 ---------------- */
QListWidget {
    background: $BG_DEEP;
    border: 1px solid $GRID;
    padding: 4px;
    color: $TEXT;
}
QListWidget::item {
    padding: 7px 8px;
    border-left: 2px solid transparent;
}
QListWidget::item:hover { background: $HOVER; }
QListWidget::item:selected {
    background: $SEL;
    color: $ACCENT;
    border-left: 2px solid $ACCENT;
}
QListWidget#dropZone {
    border: 1px dashed #1B5535;
    background: #040A06;
}
QListWidget#dropZone[dragOver="true"] {
    border: 1px dashed $ACCENT;
    background: #0A1B11;
}

/* ---------------- 滚动条 ---------------- */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #17452B;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover { background: $ACCENT_DIM; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0px; width: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal { background: #17452B; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: $ACCENT_DIM; }

/* ---------------- 日志 ---------------- */
QPlainTextEdit#logConsole {
    background: $BG_DEEP;
    border: 1px solid $GRID;
    color: $TEXT_DIM;
    selection-background-color: #1D5C36;
    selection-color: $ACCENT;
}

/* ---------------- 输入控件 ---------------- */
QLineEdit, QSpinBox, QComboBox {
    background: $BG_DEEP;
    border: 1px solid $BORDER;
    padding: 6px 8px;
    color: $TEXT;
    placeholder-text-color: #5E9179;
    selection-background-color: #1D5C36;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border: 1px solid $ACCENT_DIM; }
QLineEdit:disabled { background: #050A07; color: #5F9179; border: 1px solid #0D2317; }
QLineEdit[invalid="true"] { border: 1px solid $DANGER_DIM; }
QComboBox::drop-down { border: 0px; width: 18px; }
QComboBox QAbstractItemView {
    background: $PANEL_ALT;
    border: 1px solid $BORDER_HI;
    selection-background-color: $SEL;
    selection-color: $ACCENT;
    color: $TEXT;
}
QSpinBox::up-button, QSpinBox::down-button { width: 14px; background: $PANEL_HEAD; border: 0px; }

QCheckBox { color: $TEXT_DIM; spacing: 8px; }
QCheckBox::indicator {
    width: 13px; height: 13px;
    border: 1px solid $BORDER_HI;
    background: $BG_DEEP;
}
QCheckBox::indicator:checked { background: $ACCENT_DIM; border: 1px solid $ACCENT; }
QCheckBox::indicator:indeterminate { background: #0B1A12; border: 1px dashed $BORDER_HI; }
QDialog QCheckBox#useField::indicator { width: 15px; height: 15px; }
QDialog QCheckBox#useField::indicator:checked { background: $ACCENT; border: 1px solid $ACCENT; }

QRadioButton { color: $TEXT_DIM; spacing: 8px; }
QRadioButton::indicator {
    width: 12px; height: 12px; border-radius: 6px;
    border: 1px solid $BORDER_HI; background: $BG_DEEP;
}
QRadioButton::indicator:checked { background: $ACCENT; border: 1px solid $ACCENT; }

/* ---------------- 菜单 ---------------- */
QMenu {
    background: $PANEL_ALT;
    border: 1px solid $BORDER_HI;
    padding: 4px;
}
QMenu::item { padding: 7px 26px 7px 14px; color: $TEXT_DIM; }
QMenu::item:selected { background: $SEL; color: $ACCENT; }
QMenu::item:disabled { color: #2A4A38; }
QMenu::separator { height: 1px; background: $BORDER; margin: 4px 8px; }

/* ---------------- 告警横幅 / 摘要块 ---------------- */
#banner {
    background: #1A1206;
    border: 1px solid #6B4C12;
    border-left: 3px solid $WARN;
}
#bannerText { color: $WARN; font-size: 8pt; }
#banner QPushButton {
    background: #241A08;
    border: 1px solid #6B4C12;
    color: $WARN;
    padding: 4px 10px;
}
#banner QPushButton:hover { border: 1px solid $WARN; color: #FFE0A3; }
#summaryBox { background: $PANEL; border: 1px solid $BORDER; }

/* ---------------- 分隔线 / 标签 ---------------- */
#hline { background: $BORDER; max-height: 1px; min-height: 1px; border: 0px; }#vline { background: $BORDER; max-width: 1px; min-width: 1px; border: 0px; }
#chipKey { color: $MUTED; font-size: 8pt; letter-spacing: 1px; }
#chipVal { color: $TEXT; }
#chipVal[missing="true"] { color: $DANGER; }
#statLabel { color: $MUTED; font-size: 9pt; }
#statValue { color: $TEXT; }
#hintText { color: $MUTED; font-size: 9pt; }
#dangerText { color: $DANGER; font-size: 9pt; }
#warnText { color: $WARN; font-size: 9pt; }
#stepNum { color: $ACCENT_DIM; font-size: 9pt; letter-spacing: 2px; }
#stepTitle { color: $ACCENT; font-weight: bold; letter-spacing: 1px; }

QTabWidget::pane { border: 1px solid $BORDER; background: $PANEL; top: -1px; }
QTabBar::tab {
    background: transparent;
    color: $MUTED;
    padding: 6px 14px;
    border: 1px solid transparent;
    border-bottom: 1px solid $BORDER;
}
QTabBar::tab:selected { color: $ACCENT; border-bottom: 1px solid $ACCENT; }
QTabBar::tab:hover { color: $TEXT; }

QProgressBar {
    background: $BG_DEEP;
    border: 1px solid $BORDER;
    height: 6px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk { background: $ACCENT_DIM; }

QSplitter::handle { background: $BORDER; }

/* ---------------- 对话框 / 滚动区 ---------------- */
QMessageBox { background: $PANEL; }
QMessageBox QLabel { color: $TEXT; font-size: 10pt; }
QMessageBox QPushButton { min-width: 92px; padding: 6px 14px; }
QScrollArea { background: transparent; border: 0px; }
QScrollArea > QWidget > QWidget { background: transparent; }
QStackedWidget { background: transparent; }
QDialog QLabel { color: $TEXT; }

/* ---------------- types 编辑：来源树 / 表格 / 字段面板 ---------------- */
QListWidget#funcList::item {
    padding: 1px 4px;
    border-left: 2px solid transparent;
}
QListWidget#funcList::item:hover { background: $HOVER; }
QListWidget#funcList::item:selected {
    background: $SEL;
    color: $ACCENT;
    border-left: 2px solid $ACCENT;
}

QTableView#typesTable {
    background: $BG_DEEP;
    alternate-background-color: $PANEL;
    border: 1px solid $BORDER;
    color: $TEXT_DIM;
    gridline-color: $GRID;
    selection-background-color: $SEL;
    selection-color: $ACCENT;
    outline: 0;
}
QTableView#typesTable::item {
    padding: 0px 8px;
    border: 0px;
}
QTableView#typesTable::item:selected { background: $SEL; color: $ACCENT; }
QHeaderView::section {
    background: $PANEL_HEAD;
    color: $TEXT_DIM;
    border: 0px;
    border-right: 1px solid $BORDER;
    border-bottom: 1px solid $BORDER;
    padding: 4px 8px;
}
QHeaderView::section:hover { color: $ACCENT; }
QTableCornerButton::section { background: $PANEL_HEAD; border: 0px; }

/* 配件表弹窗里的两层树（组 → item）；模组提取页复用同一套配色 */
QTreeWidget#spawnTree, QTreeWidget#modTree {
    background: $BG_DEEP;
    border: 1px solid $BORDER;
    color: $TEXT;
    outline: 0;
    show-decoration-selected: 1;
}
QTreeWidget#spawnTree::item, QTreeWidget#modTree::item {
    padding: 1px 6px;
    border: 0px;
    min-height: 20px;
}
QTreeWidget#spawnTree::item:hover, QTreeWidget#modTree::item:hover { color: $ACCENT; }
QTreeWidget#spawnTree::item:selected, QTreeWidget#modTree::item:selected {
    background: $SEL;
    color: $ACCENT;
}
/* 就地编辑的输入框：不改的话选中态是系统深蓝，字与底几乎同色 */
QTreeWidget#spawnTree QLineEdit {
    background: #05100A;
    color: $ACCENT;
    border: 1px solid $ACCENT;
    padding: 0px 4px;
    selection-background-color: #2A6B45;
    selection-color: #EAFFF2;
}
QTreeWidget#spawnTree QLineEdit:focus { border: 1px solid $ACCENT; }

#typesLabel { color: $MUTED; font-size: 8pt; letter-spacing: 1px; }

/* ---------------- 弹窗表单（types 编辑 / 批量 / 整体调整） ---------------- */
QSlider { min-height: 20px; background: transparent; }
QSlider::groove:horizontal {
    height: 4px;
    background: #0B1A12;
    border: 1px solid $BORDER;
    border-radius: 2px;
}
QSlider::sub-page:horizontal { background: $ACCENT_DIM; height: 4px; border-radius: 2px; }
QSlider::handle:horizontal {
    background: $ACCENT;
    width: 10px;
    margin: -6px 0;
    border-radius: 5px;
}
QSlider::handle:horizontal:hover { background: #8CFFC0; }
QDialog QPushButton:checked {
    border: 1px solid $ACCENT;
    color: $ACCENT;
    background: $SEL;
}
/* 弹窗里的一键填充小芯片：默认太素看不出能点，给个边框 + 内边距 */
QDialog QPushButton#btnMini {
    background: #07130D;
    border: 1px solid $BORDER_HI;
    color: $TEXT_DIM;
    padding: 0px 9px;
    min-width: 22px;
    font-size: 8pt;
}
QDialog QPushButton#btnMini:hover {
    background: $HOVER;
    border: 1px solid $ACCENT;
    color: $ACCENT;
}
QDialog QPushButton#btnMini:pressed { background: $SEL; }
"""
)


def build_qss() -> str:
    return _QSS.substitute(
        BG=BG,
        BG_DEEP=BG_DEEP,
        PANEL=PANEL,
        PANEL_ALT=PANEL_ALT,
        PANEL_HEAD=PANEL_HEAD,
        HOVER=HOVER,
        SEL=SEL,
        BORDER=BORDER,
        BORDER_HI=BORDER_HI,
        GRID=GRID,
        ACCENT=ACCENT,
        ACCENT_DIM=ACCENT_DIM,
        ACCENT_DARK=ACCENT_DARK,
        TEXT=TEXT,
        TEXT_DIM=TEXT_DIM,
        MUTED=MUTED,
        DANGER=DANGER,
        DANGER_DIM=DANGER_DIM,
        WARN=WARN,
        INFO=INFO,
    )
