"""v2 主题 —— unslop 重设计 + 双色收敛后的设计令牌与全局 QSS。

方向：
* 产品：DayZ 自建服的开服与维护控制台（挂模组 / 换地图 / 改 CFG / 清日志 / 装经济核心 / 启停）。
* 色彩纪律（用户反馈后收敛）：全界面只有「石墨灰阶 + 一种低饱和雾蓝强调色」。
  - 不再用骨白大色块做主按钮，主操作 = 雾蓝底 + 墨字；
  - 不再用柠绿；「就绪 / 成功 / 选中 / 焦点 / 主按钮」统统用同一个雾蓝；
  - 红色只在报错日志和危险操作悬停时出现，静态界面里不出现红色按钮。
  - 警告用低饱和琥珀；其余全是中性灰阶与柔和灰白文字。
"""
from __future__ import annotations

from string import Template

from PySide6.QtGui import QFont

# ---------------------------------------------------------------- 调色板（石墨 + 唯一雾蓝）
BG = "#0C0D0D"          # 窗口底（中性石墨，略冷）
BG_DEEP = "#080909"     # 井底：输入 / 控制台 / 列表
PANEL = "#131514"       # 卡片
PANEL_ALT = "#1A1C1B"   # 抬升控件 / 表头
PANEL_HEAD = "#151716"
HOVER = "#202322"
SEL = "#20282B"         # 选中行：极轻的雾蓝底

BORDER = "#272A29"      # 细线
BORDER_HI = "#383C3A"
GRID = "#1D201F"

ACCENT = "#9DB9C7"      # 唯一强调色：低饱和雾蓝（信号 / 选中刻度 / 焦点 / 主按钮）
ACCENT_HOVER = "#AFC8D4"
ACCENT_DIM = "#647E8B"
ACCENT_DARK = "#1F2C34"

PAPER = "#9DB9C7"       # 主操作 = 同一强调色（不再有骨白大块）
PAPER_HOVER = "#AFC8D4"
PAPER_PRESSED = "#86A2B0"
INK = "#0B1114"         # 强调色上的墨字

DATA = "#8E9A99"        # 系统消息：灰青
TEXT = "#E2E4E0"        # 柔和灰白（不是纯白）
TEXT_DIM = "#A8ADA8"
MUTED = "#787E79"

OK = "#9DB9C7"          # 就绪 / 成功 = 同一强调色（不再多一个绿）
WARN = "#C2A56B"        # 低饱和琥珀
DANGER = "#C58078"      # 低饱和砖红：只给报错与危险悬停
INFO = "#9DB9C7"

LEVEL_COLORS = {
    "info": TEXT_DIM,
    "ok": OK,
    "warn": WARN,
    "error": DANGER,
    "sys": DATA,
    "dim": MUTED,
}

SANS_FAMILIES = ["Microsoft YaHei UI", "Segoe UI", "PingFang SC", "Noto Sans SC"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "JetBrains Mono", "Microsoft YaHei UI"]


def sans_font(size: int = 10, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(SANS_FAMILIES)
    f.setPointSize(size)
    f.setBold(bold)
    return f


def mono_font(size: int = 10, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setPointSize(size)
    f.setBold(bold)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def disp_font(size: int = 11, bold: bool = True) -> QFont:
    """标题字：不再加宽字距（CJK 小字加字距读起来发虚）。"""
    return sans_font(size, bold)


# 旧版 QSS 里重复用到的半透明信号色（运行时由 $ 变量带入）
_QSS = Template(
    """
* { outline: 0; }
QWidget {
    color: $TEXT;
    font-family: "Microsoft YaHei UI";
    font-size: 10pt;
}
QMainWindow, #root, QDialog { background: $BG; }
QToolTip {
    background: $PANEL_ALT; color: $TEXT;
    border: 1px solid $BORDER_HI; border-radius: 6px; padding: 4px 8px;
}

/* 卡片：12px 圆角 + 发丝线；层次靠表面阶梯 */
#panel { background: $PANEL; border: 1px solid $BORDER; border-radius: 12px; }
#panelHead { background: transparent; border: 0px; }
#panelTitle { color: $TEXT; font-weight: 600; font-size: 11pt; border: 0px; padding-left: 0px; }
#panelHint { color: $MUTED; font-size: 8.5pt; padding-left: 0px; }
#panelBody { background: transparent; border: 0px; }

/* 顶栏：Logo 扁平单色 + 品牌 + 环境状态 + 窗口控制 */
#topBar { background: $BG_DEEP; border-bottom: 1px solid $BORDER; }
#logoMark { background: $ACCENT; color: $INK; border-radius: 8px; font-weight: 700; font-size: 10pt; }
#brand { color: $TEXT; font-weight: 700; letter-spacing: 0px; font-size: 12pt; }
#brandSub { color: $MUTED; font-size: 8.5pt; font-weight: 500; letter-spacing: 0px; }
#navBar { background: transparent; border: 0px; }
QPushButton#navPill {
    background: transparent; border: 0px; border-bottom: 2px solid transparent;
    border-radius: 0px; color: $TEXT_DIM; padding: 0px 2px;
    font-weight: 500; font-size: 10pt;
}
QPushButton#navPill:hover { color: $TEXT; }
QPushButton#navPill:checked { color: $TEXT; border-bottom: 2px solid $ACCENT; font-weight: 600; }

/* 旧 Hero 选择器保留（页面不再使用口号标题） */
#heroBar { background: transparent; border: 0px; }
#heroKicker { color: $MUTED; font-size: 8pt; font-weight: 500; }
#heroTitle { color: $TEXT; font-size: 17pt; font-weight: 600; }
#heroSub { color: $TEXT_DIM; font-size: 9.5pt; }
#badge { background: transparent; border: 1px solid $BORDER_HI; border-radius: 4px; color: $TEXT_DIM; padding: 2px 7px; font-size: 8pt; font-weight: 500; }
#envBadge { background: transparent; border: 0px; border-radius: 0px; color: $TEXT_DIM; padding: 0px 6px; font-size: 9pt; font-weight: 500; }
#versionPill { background: transparent; border: 0px; border-radius: 0px; color: $MUTED; padding: 0px 4px; font-size: 8.5pt; font-weight: 500; }

/* 左侧功能导航（旧版，保留兼容） */
#navPanel { background: $BG_DEEP; border-right: 1px solid $BORDER; }
QPushButton#navBtn {
    background: transparent; border: 0px; border-left: 2px solid transparent;
    color: $TEXT_DIM; text-align: left; padding: 8px 16px; font-weight: 500;
}
QPushButton#navBtn:hover { background: $HOVER; color: $TEXT; }
QPushButton#navBtn:checked { background: $SEL; color: $TEXT; border-left: 2px solid $ACCENT; }
#navSep { background: $BORDER; max-height: 1px; min-height: 1px; border: 0px; }
#navFoot { color: $MUTED; font-size: 9pt; padding: 6px 16px; }

/* 旧 tab 兼容保留 */
#pageTabs { background: transparent; border-bottom: 1px solid $BORDER; }
QPushButton#pageTab {
    background: transparent; border: 0px; border-bottom: 2px solid transparent;
    border-radius: 0px; color: $MUTED; padding: 9px 16px; font-weight: 500;
}
QPushButton#pageTab:hover { color: $TEXT; }
QPushButton#pageTab:checked { color: $TEXT; border-bottom: 2px solid $ACCENT; }

/* 按钮：默认次级（抬升表面 + 细线）；主操作 = 骨白底 + 墨色字（唯一主按钮） */
QPushButton {
    background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT; padding: 6px 12px; font-weight: 500;
}
QPushButton:hover { background: $HOVER; border: 1px solid $BORDER_HI; }
QPushButton:pressed { background: $SEL; }
QPushButton:disabled { color: $MUTED; border-color: $BORDER; background: $PANEL; }
QPushButton#btnPrimary {
    background: $PAPER; border: 1px solid $PAPER; color: $INK; font-weight: 600; border-radius: 8px;
}
QPushButton#btnPrimary:hover { background: $PAPER_HOVER; border-color: $PAPER_HOVER; }
QPushButton#btnPrimary:pressed { background: $PAPER_PRESSED; border-color: $PAPER_PRESSED; }
QPushButton#btnPrimary:disabled { background: $PANEL_ALT; border-color: $BORDER; color: $MUTED; }
QPushButton#btnDanger { background: transparent; border: 1px solid $BORDER_HI; color: $DANGER; border-radius: 8px; }
QPushButton#btnDanger:hover { background: rgba(197,128,120,0.12); border-color: $DANGER; }
QPushButton#btnDanger:disabled { color: $MUTED; border-color: $BORDER; background: transparent; }
QPushButton#btnGhost { background: transparent; border: 1px solid transparent; color: $TEXT_DIM; padding: 5px 10px; border-radius: 8px; }
QPushButton#btnGhost:hover { background: $HOVER; color: $TEXT; border: 1px solid $BORDER; }
QPushButton#panelAction { background: transparent; border: 0px; border-radius: 4px; color: $MUTED; padding: 2px 6px; font-size: 8.5pt; font-weight: 500; }
QPushButton#panelAction:hover { background: $HOVER; color: $TEXT; }
QPushButton#panelAction:disabled { color: $BORDER_HI; background: transparent; }
QPushButton#btnMini { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 6px; color: $TEXT_DIM; padding: 2px 8px; font-size: 8.5pt; }
QPushButton#btnMini:hover { border-color: $BORDER_HI; color: $TEXT; background: $HOVER; }
QPushButton#slotAddBtn { background: $ACCENT; border: 1px solid $ACCENT; border-radius: 6px; color: $INK; padding: 2px 10px; font-weight: 600; }
QPushButton#slotAddBtn:hover { background: $ACCENT_HOVER; border-color: $ACCENT_HOVER; }
QPushButton#slotAddBtn:pressed { background: $PAPER_PRESSED; border-color: $PAPER_PRESSED; }
QPushButton#winBtn { background: transparent; border: 0px; color: $MUTED; padding: 0px; font-size: 12pt; }
QPushButton#winBtn:hover { background: $HOVER; color: $TEXT; }
QPushButton#winClose { background: transparent; border: 0px; color: $MUTED; padding: 0px; font-size: 12pt; }
QPushButton#winClose:hover { background: $DANGER; color: #FFFFFF; }
QPushButton#linkPill {
    background: $PANEL; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT_DIM; padding: 0px 12px; font-size: 8.5pt; font-weight: 500;
}
QPushButton#linkPill:hover { border-color: $BORDER_HI; color: $TEXT; background: $PANEL_ALT; }

/* 左侧启动 / 状态栏 */
#railPanel { background: $PANEL; border: 1px solid $BORDER; border-radius: 12px; }
QPushButton#railBtn { text-align: center; padding: 0px 16px; border-radius: 10px; background: $PANEL_ALT; border: 1px solid $BORDER; color: $TEXT; font-weight: 600; font-size: 10.5pt; }
QPushButton#railBtn:hover { border-color: $BORDER_HI; background: $HOVER; }
QPushButton#railBtn[variant="primary"] { background: $PAPER; border: 1px solid $PAPER; color: $INK; font-weight: 600; }
QPushButton#railBtn[variant="primary"]:hover { background: $PAPER_HOVER; }
QPushButton#railBtn[variant="danger"] { background: transparent; border-color: $BORDER_HI; color: $DANGER; }
QPushButton#railBtn[variant="danger"]:hover { background: rgba(197,128,120,0.12); border-color: $DANGER; }
QPushButton#railBtn:disabled { color: $MUTED; border-color: $BORDER; background: $PANEL; }

/* 列表：8px 圆角、行距一致、选中 = 抬升底 + 柠绿左刻度 */
QListWidget { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; padding: 4px; color: $TEXT; }
QListWidget::item { padding: 7px 10px; border-radius: 6px; border-left: 2px solid transparent; margin: 2px 0px; }
QListWidget::item:hover { background: $HOVER; }
QListWidget::item:selected { background: $SEL; color: $TEXT; border-left: 2px solid $ACCENT; }
QListWidget::item:hover:!selected { background: $HOVER; border-left: 2px solid transparent; }
QListWidget:focus { border-color: $BORDER_HI; }
QTableView:focus { border-color: $BORDER_HI; }
QListWidget#funcList::item { padding: 3px 6px; margin: 1px 0px; border-radius: 6px; }
QListWidget#funcList::item:disabled { color: $MUTED; padding-top: 9px; font-size: 8pt; font-weight: 600; }
QFrame#slotCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px; }
QFrame#slotHead { background: transparent; border: 0px; border-radius: 6px; }
QFrame#slotHead:hover { background: $HOVER; }
QLabel#slotTitle { color: $TEXT; font-size: 9.5pt; font-weight: 600; }
QLabel#formLabel { color: $MUTED; font-size: 8pt; }
QLineEdit#slotInput { padding: 4px 8px; border-radius: 6px; }
QDoubleSpinBox#slotSpin { padding: 1px 4px; border-radius: 6px; }
QPlainTextEdit#slotArea { padding: 3px 6px; border-radius: 6px; font-size: 8.5pt; }
QFrame#poolItem { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; }
/* #cfgScroll 内后代 QWidget 统一透明，这里用更高优先级恢复装备卡片/表单的实际底色 */
QScrollArea#cfgScroll QFrame#slotCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px; }
QScrollArea#cfgScroll QFrame#poolItem { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; }
QScrollArea#cfgScroll QLineEdit#slotInput { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; padding: 4px 8px; }
QScrollArea#cfgScroll QLineEdit#slotInput:focus { border-color: $ACCENT_DIM; }
QScrollArea#cfgScroll QDoubleSpinBox#slotSpin { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; padding: 1px 4px; }
QScrollArea#cfgScroll QDoubleSpinBox#slotSpin:focus { border-color: $ACCENT_DIM; }
QScrollArea#cfgScroll QPlainTextEdit#slotArea { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; padding: 3px 6px; }
QScrollArea#cfgScroll QPlainTextEdit#slotArea:focus { border-color: $ACCENT_DIM; }
QScrollArea#cfgScroll QPushButton#slotAddBtn { background: $ACCENT; border: 1px solid $ACCENT; border-radius: 6px; color: $INK; padding: 2px 10px; font-weight: 600; }
QScrollArea#cfgScroll QPushButton#slotAddBtn:hover { background: $ACCENT_HOVER; border-color: $ACCENT_HOVER; }
QScrollArea#cfgScroll QPushButton#slotAddBtn:pressed { background: $PAPER_PRESSED; border-color: $PAPER_PRESSED; }
QLabel#poolTitle { color: $TEXT; font-weight: 600; }
QLabel#poolChance { color: $ACCENT; font-size: 8.5pt; font-weight: 600; }
QLabel#poolMeta { color: $TEXT_DIM; font-size: 8pt; }
QLabel#poolDetail { color: $MUTED; font-size: 8pt; }
QListWidget#modList { background: $PANEL; border: 1px solid $BORDER; border-radius: 8px; padding: 2px; }
QListWidget#modList::item { border-radius: 6px; min-height: 34px; padding: 0px; margin: 1px 0px; border-left: 2px solid transparent; }
QListWidget#modList::item:hover { background: $HOVER; }
QListWidget#modList::item:selected { background: $SEL; border-left: 2px solid $ACCENT; }
/* 模组行：模组名（仅服务端用强调色）+ 备注输入框 */
#modColHeader { background: transparent; }
#modColHead { color: $MUTED; font-size: 8.5pt; font-weight: 500; }
#modRow { background: transparent; }
#modName { color: $TEXT; font-size: 9.5pt; font-weight: 500; }
#modNameServer { color: $INFO; font-size: 9.5pt; font-weight: 600; }
QLineEdit#modNoteEdit { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 2px 6px; color: $TEXT_DIM; font-size: 9pt; }
QLineEdit#modNoteEdit:hover { border-color: $BORDER; }
QLineEdit#modNoteEdit:focus { background: $BG_DEEP; border-color: $ACCENT_DIM; color: $TEXT; }
QTreeWidget#ceCheckTree { background: $PANEL; alternate-background-color: $PANEL_ALT; color: $TEXT; border: 1px solid $BORDER; border-radius: 3px; }
QTreeWidget#ceCheckTree::item { padding: 3px 2px; }
QTreeWidget#ceCheckTree::item:selected { background: $SEL; color: $ACCENT; }
QTreeWidget#coordTree { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; padding: 4px; color: $TEXT; outline: 0; show-decoration-selected: 0; }
QTreeWidget#coordTree::item { padding: 3px 4px; border: 0px; border: 0px; border-left: 2px solid transparent; border-radius: 6px; margin: 2px 0px; }
QTreeWidget#coordTree::item:hover { background: $HOVER; border: 0px; border-left: 2px solid transparent; }
QTreeWidget#coordTree::item:selected { background: $SEL; color: $TEXT; border: 0px; border-left: 2px solid $ACCENT; }
QTreeWidget#coordTree::item:selected:!active { background: $SEL; color: $TEXT; border: 0px; border-left: 2px solid $ACCENT; }
QListWidget#presetList { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; padding: 3px; color: $TEXT; font-size: 9pt; }
QListWidget#presetList::item { padding: 6px 8px; border-radius: 6px; margin: 2px 0px; border-left: 2px solid transparent; min-height: 22px; }
QListWidget#presetList::item:hover { background: $HOVER; }
QListWidget#presetList::item:selected { background: $SEL; color: $TEXT; border-left: 2px solid $ACCENT; }

/* 路径条 */
#pathChip { background: $PANEL; border: 1px solid $BORDER; border-radius: 8px; }
#pathChip:hover { border-color: $BORDER_HI; }
#chipKey { color: $MUTED; font-size: 8.5pt; }
#cfgPath { color: $MUTED; font-size: 9pt; padding: 2px 0px; }
#cfgPath:hover { color: $TEXT; }
#chipVal { color: $TEXT; font-size: 9pt; }

/* 状态读数（仪表时刻）：等宽数字 + 右对齐 */
#statLabel { color: $MUTED; font-size: 8.5pt; padding: 2px 0px; }
#statValue { color: $TEXT; font-size: 9pt; font-weight: 600; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; }
#statValue[accent="true"] { color: $ACCENT; }

/* 输入 */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    padding: 6px 10px; color: $TEXT; selection-background-color: $SEL; selection-color: $TEXT;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: $ACCENT_DIM; }
QLineEdit:disabled, QComboBox:disabled { color: $MUTED; background: $PANEL; }
QComboBox { combobox-popup: 0; }
QComboBox::drop-down { border: 0px; width: 18px; }
QComboBox QAbstractItemView {
    background: $PANEL_ALT; color: $TEXT; border: 1px solid $BORDER_HI; border-radius: 8px;
    selection-background-color: $SEL; selection-color: $TEXT; outline: 0; padding: 4px;
}
QComboBox QAbstractItemView::item {
    background: $PANEL_ALT; color: $TEXT; padding: 6px 10px; min-height: 22px;
    border: 0px; border-radius: 4px;
}
QComboBox QAbstractItemView::item:selected, QComboBox QAbstractItemView::item:hover {
    background: $SEL; color: $TEXT;
}
QCheckBox { color: $TEXT_DIM; spacing: 8px; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid $BORDER_HI; background: $BG_DEEP; }
QCheckBox::indicator:checked { background: $ACCENT; border-color: $ACCENT; }
QRadioButton { color: $TEXT; spacing: 9px; }
QRadioButton::indicator { width: 15px; height: 15px; border-radius: 8px; border: 1px solid $BORDER_HI; background: $BG_DEEP; }
QRadioButton::indicator:checked { background: $ACCENT; border: 3px solid $BG_DEEP; }
QPlainTextEdit { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; color: $TEXT; padding: 6px 8px; selection-background-color: $SEL; selection-color: $TEXT; }
QPlainTextEdit:focus { border-color: $ACCENT_DIM; }

/* 控制台（第二时刻：夜间仪表读数） */
#logConsole { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; color: $TEXT_DIM; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; font-size: 8.5pt; padding: 4px 8px; }

/* 日志管理：页签改为底线式 */
QPushButton#logTab {
    background: transparent; border: 0px; border-bottom: 2px solid transparent; border-radius: 0px;
    color: $TEXT_DIM; padding: 6px 12px; font-weight: 500; font-size: 10pt;
}
QPushButton#logTab:hover { color: $TEXT; }
QPushButton#logTab:checked { color: $TEXT; border-bottom: 2px solid $ACCENT; font-weight: 600; }
#logPanel { background: $PANEL; border: 1px solid $BORDER; border-radius: 12px; }
#logTitle { color: $TEXT; font-size: 11pt; font-weight: 600; }
#logScope { color: $TEXT_DIM; font-size: 9pt; }
#logHint { color: $MUTED; font-size: 9pt; }

/* 横幅（兼容旧引用） */
#banner { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px; border-left: 2px solid $ACCENT; }
#bannerText { color: $TEXT_DIM; font-size: 9pt; }
#banner QPushButton { background: transparent; border: 1px solid $BORDER_HI; color: $TEXT; padding: 4px 12px; }

/* 下一步提示：发丝线分隔的一行安静说明，不再做成黄框卡片 */
#guideBar { background: transparent; border: 0px; border-top: 1px solid $BORDER; border-radius: 0px; }
#guideBar[state="go"], #guideBar[state="ok"], #guideBar[state="error"], #guideBar[state="warn"] {
    background: transparent; border: 0px; border-top: 1px solid $BORDER; border-radius: 0px;
}
#guideNum { color: $TEXT; font-size: 15pt; font-weight: 600; min-width: 28px; qproperty-alignment: AlignCenter; }
#guideText { color: $TEXT; font-size: 11pt; font-weight: 600; }
#guideSub { color: $TEXT_DIM; font-size: 8.5pt; }
#guideBtn { background: $PAPER; border: 1px solid $PAPER; color: $INK; font-weight: 600; padding: 7px 16px; border-radius: 8px; min-width: 112px; }
#guideBtn:hover { background: $PAPER_HOVER; }

/* 滚动条 */
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: $BORDER_HI; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: $MUTED; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0px; width: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
QScrollBar::handle:horizontal { background: $BORDER_HI; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: $MUTED; }
QScrollArea { background: transparent; border: 0px; }

/* 表格 / 表头 */
QHeaderView::section { background: $PANEL_HEAD; color: $MUTED; border: 0px; border-bottom: 1px solid $BORDER; padding: 6px 10px; font-weight: 500; font-size: 8.5pt; }
QTableView { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; gridline-color: $GRID; color: $TEXT; selection-background-color: $SEL; selection-color: $TEXT; }
QTableView::item:selected { background: $SEL; color: $TEXT; }

/* 弹窗 */
QMessageBox { background: $PANEL; }
QMessageBox QLabel { color: $TEXT; }
QMessageBox QPushButton { min-width: 88px; }
QDialog { background: $BG; }
QDialog QLabel { color: $TEXT; }
QScrollArea#dlgScroll, QScrollArea#dlgScroll > QWidget > QWidget#dlgBody { background: transparent; border: 0px; }

/* 其他 */
#hline { background: $BORDER; max-height: 1px; min-height: 1px; border: 0px; }
#hintText { color: $MUTED; font-size: 9pt; }
#dangerText { color: $DANGER; font-size: 9pt; }
#warnText { color: $WARN; font-size: 9pt; }
#sectionTitle { color: $TEXT; font-size: 12pt; font-weight: 600; }
QSplitter::handle { background: $BORDER; }
QProgressBar { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 4px; height: 6px; text-align: center; color: transparent; }
QProgressBar::chunk { background: $ACCENT; border-radius: 4px; }
#quickBar QPushButton { padding: 5px 11px; font-size: 9pt; }
QPushButton:focus-visible, QLineEdit:focus-visible, QComboBox:focus-visible { border: 1px solid $ACCENT_DIM; }
#kicker { color: $MUTED; font-size: 8.5pt; font-weight: 500; }

/* 首次设置向导 */
#wizHead { background: transparent; border: 0px; }
#stepIndicator { color: $TEXT; font-size: 11pt; font-weight: 600; }
#stepPct { color: $TEXT_DIM; font-size: 11pt; font-weight: 600; min-width: 44px; qproperty-alignment: AlignRight; }
QProgressBar#wizBar { background: $PANEL_ALT; border: 0px; border-radius: 2px; height: 4px; }
QProgressBar#wizBar::chunk { background: $ACCENT; border-radius: 2px; }
#wizardLead { color: $TEXT_DIM; font-size: 10pt; }
#wizardStepList { color: $TEXT_DIM; font-size: 9pt; }
#modeCard { background: $PANEL; border: 1px solid $BORDER; border-radius: 10px; }
#modeCardSel { background: $PANEL_ALT; border: 1px solid $ACCENT_DIM; border-radius: 10px; }
#modeTitle { color: $TEXT; font-weight: 600; font-size: 10.5pt; }
#modeDesc { color: $TEXT_DIM; font-size: 9pt; }
#modePro { color: $TEXT_DIM; font-size: 9pt; }
#modeNote { color: $MUTED; font-size: 9pt; }
#deployCard { background: $PANEL; border: 1px solid $BORDER; border-radius: 12px; }
#deployCardHead { color: $TEXT; font-size: 10.5pt; font-weight: 600; padding-bottom: 4px; }
QProgressBar#deployBar { background: $BG_DEEP; border: 0px; border-radius: 3px; height: 6px; margin-bottom: 6px; }
QProgressBar#deployBar::chunk { background: $ACCENT; border-radius: 3px; }
#deployStep { color: $MUTED; font-size: 9pt; padding: 3px 2px; }
#deployStepDone { color: $OK; font-size: 9pt; padding: 3px 2px; }
#deployDetail { color: $TEXT_DIM; font-size: 9pt; padding-top: 6px; }
#summaryBox { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; padding: 10px 12px; color: $TEXT_DIM; font-size: 9pt; }

/* CFG 可视化单列：搜索 + 分组 + 每行 中文名 / 键名 / 控件 / 单位 */
QScrollArea#cfgScroll { background: transparent; border: 0px; }
QScrollArea#cfgScroll QWidget { background: transparent; }
QScrollArea#cfgScroll QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 0px; }
QScrollArea#cfgScroll QScrollBar::handle:vertical { background: $BORDER_HI; border-radius: 4px; min-height: 30px; }
QScrollArea#cfgScroll QScrollBar::add-line:vertical, QScrollArea#cfgScroll QScrollBar::sub-line:vertical { height: 0px; }
#cfgBody { background: transparent; }
QFrame#cfgRow { background: transparent; border: 0px; border-left: 2px solid transparent; border-bottom: 1px solid rgba(226,228,224,0.05); }
QFrame#cfgRow:hover { background: $PANEL_ALT; }
QFrame#cfgRow[active="true"] { background: $SEL; border-left: 2px solid $ACCENT; }
#cfgLabel { color: $TEXT; font-size: 9.5pt; font-weight: 500; }
#cfgKey { color: $MUTED; font-size: 8.5pt; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; }
#cfgUnit { color: $MUTED; font-size: 8pt; }
#cfgBoolText { color: $MUTED; font-size: 9pt; }
#cfgBoolText[on="true"] { color: $TEXT; font-weight: 600; }
QLineEdit#cfgCtl, QComboBox#cfgCtl {
    background: $BG_DEEP; border: 1px solid $BORDER_HI; border-radius: 6px;
    padding: 3px 9px; color: $TEXT; font-size: 9.5pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QLineEdit#cfgCtl:focus, QComboBox#cfgCtl:focus { border-color: $ACCENT_DIM; }
QComboBox#cfgCtl { padding-right: 22px; }
QLineEdit#cfgSearch {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    padding: 6px 12px; color: $TEXT; font-size: 9.5pt;
}
QLineEdit#cfgSearch:focus { border-color: $ACCENT_DIM; }
#cfgState { color: $MUTED; background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 6px; padding: 3px 10px; font-size: 8.5pt; font-weight: 500; }
#cfgState[dirty="true"] { color: $INK; background: $ACCENT; border-color: $ACCENT; font-weight: 600; }
#cfgGroupHead { background: transparent; border: 0px; border-bottom: 1px solid $BORDER; }
#cfgGroupTitle { color: $TEXT; font-size: 9.5pt; font-weight: 600; }
#cfgGroupCount { color: $MUTED; font-size: 8.5pt; font-weight: 500; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; }
#cfgCount { color: $MUTED; font-size: 8.5pt; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; }
QPushButton#cfgModePill {
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: $TEXT_DIM; padding: 0px 10px; font-size: 8.5pt; font-weight: 500;
}
QPushButton#cfgModePill:hover { background: $HOVER; color: $TEXT; }
QPushButton#cfgModePill:checked { background: $SEL; color: $TEXT; border: 1px solid $BORDER_HI; }
QPlainTextEdit#cfgDocEditor {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT; padding: 10px 12px;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QPlainTextEdit#cfgDocEditor:focus { border-color: $ACCENT_DIM; }
#cfgEmpty { color: $MUTED; font-size: 9.5pt; }

/* 四栏主布局（兼容） */
#funcPanel { background: $PANEL; border: 1px solid $BORDER; border-radius: 12px; }
#funcHead { color: $TEXT; font-size: 10pt; font-weight: 600; padding: 12px 14px; border-bottom: 1px solid $BORDER; }
QTreeWidget#funcTree { background: transparent; border: 0px; padding: 6px; font-size: 10pt; show-decoration-selected: 0; outline: 0; }
QTreeWidget#funcTree::item { height: 32px; border-radius: 6px; border-left: 2px solid transparent; padding-left: 4px; }
QTreeWidget#funcTree::item:hover { background: $HOVER; }
QTreeWidget#funcTree::item:selected { background: $SEL; color: $TEXT; border-left: 2px solid $ACCENT; }
QTreeWidget#funcTree::branch { background: transparent; border-image: none; image: none; }
QTreeWidget#funcTree::branch:selected, QTreeWidget#funcTree::branch:hover { background: transparent; }

/* 底部作者 + 常用链接 */
#footerBar { background: $BG; border: 0px; }
#footMuted { color: $MUTED; font-size: 8.5pt; }
#footDot { color: $BORDER_HI; font-size: 8.5pt; }

/* 最左侧窄图标栏 */
#sideRail { background: $BG; border: 0px; }

/* 侧栏「目录」图标弹出的目录浮层 */
#dirsPopup { background: $PANEL; border: 1px solid $BORDER_HI; border-radius: 12px; }
QFrame#dirRow { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px; }
QFrame#dirRow:hover { background: $HOVER; border-color: $BORDER_HI; }
#dirKey { color: $TEXT_DIM; font-size: 9.5pt; font-weight: 500; }
#dirVal { color: $TEXT; font-size: 9pt; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; }
#dirOpenHint { color: $MUTED; font-size: 8.5pt; font-weight: 500; }
#mapState { color: $MUTED; font-size: 8.5pt; font-weight: 500; }
#mapState[dirty="true"] { color: $ACCENT; }
#guideTitle { color: $MUTED; font-size: 8.5pt; font-weight: 500; }
#panel QLabel#guideSub, #guideBar #guideSub { color: $TEXT_DIM; font-size: 8.5pt; }

/* 更换地图：链接表（名称 / 链接 两列，可直接编辑） */
QTableWidget#linkTable {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    gridline-color: $GRID; color: $TEXT;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QTableWidget#linkTable::item { padding: 4px 8px; }
QTableWidget#linkTable QHeaderView::section {
    background: $PANEL_HEAD; color: $MUTED; border: 0px;
    border-bottom: 1px solid $BORDER; padding: 6px 8px; font-weight: 500;
}

/* 弹窗（添加常用链接 / 请喝咖啡赞赏码） */
QDialog#appDialog { background: $PANEL; }
#dlgTitle { color: $TEXT; font-size: 12pt; font-weight: 600; }
#dlgSub { color: $TEXT_DIM; font-size: 9pt; }
#formLabel { color: $TEXT_DIM; font-size: 9pt; font-weight: 500; }
QLineEdit#formEdit {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    padding: 8px 10px; color: $TEXT; font-size: 10pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QLineEdit#formEdit:focus { border-color: $ACCENT_DIM; }
#sponsorCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 12px; }
#sponsorCard:hover { background: $HOVER; border-color: $BORDER_HI; }
#qrBox { background: #FFFFFF; border: 1px solid #E4E6E2; border-radius: 10px; }
#sponsorCard:hover #qrBox { border-color: #B9C6CC; }
#qrSlot { background: transparent; border: 0px; }
#sponsorCaption { color: $TEXT; font-size: 10pt; font-weight: 600; }
#sponsorHint { color: $MUTED; font-size: 8.5pt; }

/* 友情链接页（顶栏「友情链接」）：内置链接 + 自定义链接行 */
#linksScroll, #linksHost { background: transparent; border: 0px; }
QFrame#linkRow { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px; }
QFrame#linkRow:hover { background: $HOVER; border-color: $BORDER_HI; }
#linkBadge { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; color: $TEXT_DIM; font-size: 8.5pt; font-weight: 600; }
#linkName { color: $TEXT; font-size: 9.5pt; font-weight: 500; }
#linkMeta { color: $MUTED; font-size: 8.5pt; }

/* VPP 管理员页 */
QFrame#vppDir { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; }
#vppDirKey { color: $MUTED; font-size: 8.5pt; font-weight: 500; }
#vppDirVal { color: $TEXT_DIM; font-size: 8.5pt; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; }
#vppDirVal:hover { color: $TEXT; }
QFrame#vppCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 12px; }
#vppCardTitle { color: $TEXT; font-size: 10.5pt; font-weight: 600; }
#vppFieldLabel { color: $TEXT_DIM; font-size: 9pt; font-weight: 500; }
QLineEdit#vppInput, QPlainTextEdit#vppIds {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    padding: 7px 10px; color: $TEXT; font-size: 9.5pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QLineEdit#vppInput:focus, QPlainTextEdit#vppIds:focus { border-color: $ACCENT_DIM; }
#vppState { color: $MUTED; font-size: 8.5pt; font-weight: 500; }
#vppState[warn="true"] { color: $WARN; }
#vppHint { color: $MUTED; font-size: 8.5pt; }
#vppWarn { color: $WARN; font-size: 8.5pt; }

/* 经济核心扫描弹窗（地图配置 → 经济核心） */
#ceHost, QWidget#ceHost { background: transparent; }
#ceSummary { color: $TEXT_DIM; font-size: 9pt; }
QFrame#ceCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 12px; }
#ceMod { color: $TEXT; font-size: 9.5pt; font-weight: 600; }
#ceKind { background: $SEL; border: 1px solid $BORDER_HI; border-radius: 4px; color: $TEXT_DIM; padding: 1px 6px; font-size: 8pt; font-weight: 500; }
#ceMeta { color: $MUTED; font-size: 8.5pt; }
QFrame#ceRow { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 6px; }
QCheckBox#ceCheck { color: $TEXT; font-size: 9pt; spacing: 8px; }
#ceBadge { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 4px; color: $TEXT_DIM; padding: 1px 6px; font-size: 7.5pt; font-weight: 500; }
#ceBadge[tier="ok"] { color: $OK; border-color: rgba(157,185,199,0.35); }
#ceBadge[tier="warn"] { color: $WARN; border-color: rgba(194,165,107,0.35); }
#ceBadge[tier="danger"] { color: $DANGER; border-color: rgba(197,128,120,0.35); }
#ceBadge[tier="accent"] { color: $TEXT; border-color: $BORDER_HI; }
#ceBadge[tier="muted"] { color: $MUTED; }
#ceCount { color: $TEXT_DIM; font-size: 8.5pt; }
#ceStatus { font-size: 8.5pt; font-weight: 600; }
#ceStatus[level="green"] { color: $OK; }
#ceStatus[level="yellow"] { color: $WARN; }
#ceStatus[level="red"] { color: $DANGER; }
#ceStatus[level="muted"] { color: $MUTED; }
#ceNote { color: $MUTED; font-size: 8pt; }
#ceNote[level="accent"] { color: $ACCENT; }
#ceNote[level="warn"] { color: $WARN; }
#ceNote[level="red"] { color: $DANGER; }
#ceEmpty { color: $MUTED; font-size: 9.5pt; padding: 20px; }

/* 地图配置页（复用配置编辑内核）：旧控件命名统一到新设计语言 */
#subTabs { background: transparent; }
QPushButton#subTab {
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: $TEXT_DIM; padding: 0px 10px; min-height: 28px; font-size: 8.5pt; font-weight: 500;
}
QPushButton#subTab:hover { background: $HOVER; color: $TEXT; }
QPushButton#subTab:checked { background: $SEL; color: $TEXT; border: 1px solid $BORDER_HI; font-weight: 600; }
QPushButton#subTab:disabled { background: transparent; border: 1px solid transparent; color: $MUTED; }
QPushButton#btnOutline {
    background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT; padding: 7px 12px;
}
QPushButton#btnOutline:hover { background: $HOVER; border-color: $BORDER_HI; }
QPushButton#btnOutline:disabled { color: $MUTED; border-color: $BORDER; background: $PANEL; }
QPushButton#menuBtn {
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: $TEXT_DIM; padding: 5px 10px;
}
QPushButton#menuBtn:hover { color: $TEXT; background: $HOVER; border-color: $BORDER; }
QPlainTextEdit#docEditor {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT; padding: 10px 12px;
    font-family: "Consolas", "Courier New", "Microsoft YaHei UI"; font-size: 9pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QPlainTextEdit#docEditor:focus { border-color: $ACCENT_DIM; }
QPlainTextEdit#reportText {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT; padding: 10px 12px;
    selection-background-color: $SEL; selection-color: $TEXT;
}
#docState { color: $MUTED; font-size: 8.5pt; }
#configEmpty { color: $MUTED; font-size: 10pt; }
#configKicker { color: $MUTED; font-size: 8pt; }
#configEmptyTitle { color: $TEXT_DIM; font-size: 11pt; }
#vline { background: $BORDER; max-width: 1px; min-width: 1px; border: 0px; }
QLineEdit#cfgInput, QSpinBox#cfgInput, QDoubleSpinBox#cfgInput, QComboBox#cfgInput {
    background: $BG_DEEP; border: 1px solid $BORDER_HI; border-radius: 6px;
    color: $TEXT; padding: 3px 8px; min-height: 22px;
}
QLineEdit#cfgInput:hover, QSpinBox#cfgInput:hover, QDoubleSpinBox#cfgInput:hover, QComboBox#cfgInput:hover { border-color: $BORDER_HI; }
QLineEdit#cfgInput:focus, QSpinBox#cfgInput:focus, QDoubleSpinBox#cfgInput:focus, QComboBox#cfgInput:focus { border-color: $ACCENT_DIM; }
QLineEdit#cfgInput:disabled, QSpinBox#cfgInput:disabled, QDoubleSpinBox#cfgInput:disabled, QComboBox#cfgInput:disabled { color: $MUTED; border-color: $BORDER; background: $PANEL; }
QLineEdit#gpInput, QSpinBox#gpInput, QDoubleSpinBox#gpInput, QComboBox#gpInput {
    background: $BG_DEEP; border: 1px solid $BORDER_HI; border-radius: 6px;
    color: $TEXT; padding: 2px 7px; min-height: 33px; max-height: 33px;
}
QLineEdit#gpInput:hover, QSpinBox#gpInput:hover, QDoubleSpinBox#gpInput:hover, QComboBox#gpInput:hover { border-color: $BORDER_HI; }
QLineEdit#gpInput:focus, QSpinBox#gpInput:focus, QDoubleSpinBox#gpInput:focus, QComboBox#gpInput:focus { border-color: $ACCENT_DIM; }
QTableView#typesTable {
    background: $BG_DEEP; alternate-background-color: $PANEL; border: 1px solid $BORDER;
    border-radius: 8px; color: $TEXT_DIM; gridline-color: $GRID;
    selection-background-color: $SEL; selection-color: $TEXT; outline: 0;
}
QTableView#typesTable::item { padding: 0px 8px; border: 0px; }
QTableView#typesTable::item:selected { background: $SEL; color: $TEXT; }
QTreeWidget#spawnTree, QTreeWidget#modTree {
    background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px;
    color: $TEXT; outline: 0; show-decoration-selected: 1;
}
QTreeWidget#spawnTree::item, QTreeWidget#modTree::item { padding: 2px 6px; border: 0px; min-height: 22px; }
QTreeWidget#spawnTree::item:hover, QTreeWidget#modTree::item:hover { color: $TEXT; }
QTreeWidget#spawnTree::item:selected, QTreeWidget#modTree::item:selected { background: $SEL; color: $TEXT; }
QTreeWidget#spawnTree QLineEdit { background: $BG_DEEP; color: $TEXT; border: 1px solid $ACCENT_DIM; padding: 0px 4px; selection-background-color: $SEL; selection-color: $TEXT; }
QListWidget#dropZone { border: 1px dashed $BORDER_HI; background: $BG_DEEP; border-radius: 8px; }
QListWidget#dropZone[dragOver="true"] { border: 1px dashed $ACCENT_DIM; background: $PANEL; }
#ceBlock { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 8px; }
#ceBlockHead { background: $PANEL_HEAD; border-bottom: 1px solid $BORDER; }
#ceFolder { color: $TEXT_DIM; }
#ceFileRow { background: transparent; border: 0; border-bottom: 1px solid $GRID; }
#ceFileRow:hover { background: $HOVER; }
#ceFileName { color: $TEXT; }
#ceChip { background: $SEL; border: 1px solid $BORDER_HI; color: $TEXT_DIM; padding: 1px 6px; border-radius: 4px; }
#ceState { color: $TEXT_DIM; }
#ceHint { color: $MUTED; }

/* 地图配置 · globals.xml 可视化（中文表单：分组卡片 + 每项一行列表） */
QFrame#glHead { background: $PANEL; border: 1px solid $BORDER; border-radius: 8px; }
QLabel#glHeadKey { color: $ACCENT; font-size: 8.5pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#glHeadVal { color: $TEXT_DIM; font-size: 8.5pt; background: transparent; border: 0px; }
QFrame#glCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 10px; }
QFrame#glRow { background: transparent; border: 0px; border-bottom: 1px solid $BORDER; }
QFrame#glRow:hover { background: $HOVER; }
QLabel#glGroupTitle { color: $ACCENT; font-size: 9.5pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#glGroupCount { color: $MUTED; font-size: 8pt; background: transparent; border: 0px; }
QLabel#glName { color: $TEXT; font-size: 9pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#glUnit { color: $MUTED; font-size: 8pt; background: transparent; border: 0px; }
QLabel#glDesc { color: $MUTED; font-size: 8pt; background: transparent; border: 0px; }
QLabel#glOrig { color: $WARN; font-size: 8pt; background: transparent; border: 0px; }
QSpinBox#glInput, QDoubleSpinBox#glInput, QLineEdit#glInput {
    background: $BG_DEEP; border: 1px solid $BORDER_HI; border-radius: 6px;
    color: $TEXT; padding: 2px 7px; min-height: 25px; max-height: 25px; font-size: 9pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QSpinBox#glInput:hover, QDoubleSpinBox#glInput:hover, QLineEdit#glInput:hover { border-color: $BORDER_HI; }
QSpinBox#glInput:focus, QDoubleSpinBox#glInput:focus, QLineEdit#glInput:focus { border-color: $ACCENT_DIM; }
QCheckBox#glCheck { color: $TEXT_DIM; font-size: 9pt; spacing: 8px; background: transparent; }

/* 地图配置 · 添加载具事件（三步表单 → 一次写入三份文件） */
QFrame#veHead { background: transparent; border: 0px; }
QLabel#veHeadKey { color: $ACCENT; font-size: 8.5pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#veHeadVal { color: $TEXT_DIM; font-size: 8.5pt; background: transparent; border: 0px; }
QFrame#veCard { background: $PANEL_ALT; border: 1px solid $BORDER; border-radius: 10px; }
QLabel#veCardTitle { color: $ACCENT; font-size: 9.5pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#veSub { color: $MUTED; font-size: 8pt; background: transparent; border: 0px; }
QLabel#veFieldLab { color: $TEXT_DIM; font-size: 8.5pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#veMini { color: $MUTED; font-size: 8pt; background: transparent; border: 0px; }
QLabel#veHint { color: $MUTED; font-size: 8pt; background: transparent; border: 0px; }
QLabel#veSummary { color: $TEXT_DIM; font-size: 8.5pt; background: transparent; border: 0px; }
QLabel#veStatus { font-size: 8.5pt; background: transparent; border: 0px; }
QLineEdit#veInput, QComboBox#veInput, QLineEdit#veCoord, QSpinBox#veNum {
    background: $BG_DEEP; border: 1px solid $BORDER_HI; border-radius: 6px;
    color: $TEXT; padding: 2px 7px; min-height: 25px; max-height: 25px; font-size: 9pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QLineEdit#veInput:focus, QComboBox#veInput:focus, QLineEdit#veCoord:focus, QSpinBox#veNum:focus { border-color: $ACCENT_DIM; }
QLineEdit#veInput:disabled, QComboBox#veInput:disabled, QLineEdit#veCoord:disabled, QSpinBox#veNum:disabled { color: $MUTED; border-color: $BORDER; background: $PANEL; }
QPlainTextEdit#vePasteEdit {
    background: $BG_DEEP; border: 1px solid $BORDER_HI; border-radius: 8px;
    color: $TEXT; padding: 5px 8px; font-size: 8.5pt;
    selection-background-color: $SEL; selection-color: $TEXT;
}
QFrame#veFoot { background: $PANEL; border: 1px solid $BORDER; border-radius: 8px; }
QFrame#veSubCard { background: $PANEL; border: 1px solid $BORDER; border-radius: 8px; }
QFrame#veInstRow { background: $PANEL; border: 1px solid $BORDER; border-radius: 8px; }
QFrame#vePaste { background: $PANEL_ALT; border: 1px dashed $BORDER_HI; border-radius: 8px; }
QLabel#veVehName { color: $TEXT; font-size: 9pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#veEvName { color: $TEXT; font-size: 9pt; font-weight: 600; background: transparent; border: 0px; }
QLabel#veTag { font-size: 8pt; background: transparent; border: 0px; }
QLabel#veSec { color: $TEXT; font-size: 9pt; font-weight: 600; background: transparent; border: 0px; }
QFrame#veSep { background: $BORDER; border: 0px; }
/* 载具事件 · 左侧事件表 + 新建方式选项卡 */
QFrame#veTable { background: $PANEL; border: 1px solid $BORDER; border-radius: 10px; }
QLabel#veTableTitle { color: $TEXT; font-size: 9.5pt; font-weight: 600; background: transparent; border: 0px; }
QListWidget#veEventList { background: transparent; border: 0px; outline: 0; color: $TEXT_DIM; font-size: 8.5pt; }
QListWidget#veEventList::item { padding: 4px 5px; margin: 1px 0px; border-radius: 5px; }
QListWidget#veEventList::item:hover { background: $HOVER; color: $TEXT; }
QListWidget#veEventList::item:selected { background: $SEL; color: $TEXT; }
QFrame#veOption { background: $PANEL_ALT; border: 1px solid $BORDER_HI; border-radius: 8px; }
QFrame#veOption:hover { border-color: $ACCENT_DIM; background: $HOVER; }
QLabel#veOptionTitle { color: $ACCENT; font-size: 9.5pt; font-weight: 700; background: transparent; border: 0px; }
/* 当前绑定文件夹页（DirsPage）：绑定预设 / 配置改动登记 */
#dirsScroll, #dirsHost { background: transparent; border: 0px; }
QScrollArea#dirsScroll QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 0px; }
QScrollArea#dirsScroll QScrollBar::handle:vertical { background: $BORDER_HI; border-radius: 4px; min-height: 30px; }
QScrollArea#dirsScroll QScrollBar::add-line:vertical, QScrollArea#dirsScroll QScrollBar::sub-line:vertical { height: 0px; }
#detailTitle { color: $TEXT; font-size: 10pt; font-weight: 600; }
#detailCap { color: $TEXT_DIM; font-size: 9pt; font-weight: 500; }
QListWidget#detailList { background: $BG_DEEP; border: 1px solid $BORDER; border-radius: 8px; padding: 4px; font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI"; font-size: 8.5pt; }
QListWidget#detailList::item { padding: 3px 8px; margin: 1px 0px; border: 0px; border-radius: 4px; min-height: 18px; }
QListWidget#detailList::item:hover { background: transparent; }
"""

)


def build_qss() -> str:
    return _QSS.substitute(
        BG=BG, BG_DEEP=BG_DEEP, PANEL=PANEL, PANEL_ALT=PANEL_ALT,
        PANEL_HEAD=PANEL_HEAD, HOVER=HOVER, SEL=SEL, BORDER=BORDER,
        BORDER_HI=BORDER_HI, GRID=GRID, ACCENT=ACCENT, ACCENT_HOVER=ACCENT_HOVER,
        ACCENT_DIM=ACCENT_DIM, ACCENT_DARK=ACCENT_DARK, DATA=DATA,
        TEXT=TEXT, TEXT_DIM=TEXT_DIM, MUTED=MUTED,
        DANGER=DANGER, WARN=WARN, INFO=INFO, OK=OK,
        PAPER=PAPER, PAPER_HOVER=PAPER_HOVER, PAPER_PRESSED=PAPER_PRESSED, INK=INK,
    )
