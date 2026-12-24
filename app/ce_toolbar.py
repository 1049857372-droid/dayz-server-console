"""「安装经济核心文件」的新工具行（重建版）。

六个动作，位置固定、不随栏位切换跳动：

    [＋ 新建CE] [一键清除] [扫描地图] [扫描模组] [＋ 安装文件] … [打开地图目录]

置灰规则（用户 2026-11-09 指定）：
* **没点过「新建 CE」时，除「新建 CE」和「打开地图目录」外的按钮全部置灰**；
* 判定由 ``ce_ops.ce_ready()`` 给出（四个空 CE 块 + 四个目录都在），
  配置页在文本变化 / 切页时调用 ``set_ready()`` 刷新。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from .widgets import Btn


class CeToolbar(QWidget):
    """只摆按钮、发信号；具体动作都在配置页 / ce_ops 里。"""

    newAsked = Signal()
    clearAsked = Signal()
    scanMapAsked = Signal()
    scanModsAsked = Signal()
    installAsked = Signal()
    openAsked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)

        self.btn_new = Btn("＋ 新建CE", "primary")
        self.btn_clear = Btn("一键清除", "danger")
        self.btn_scan_map = Btn("扫描地图", "plain")
        self.btn_scan_mods = Btn("扫描模组", "plain")
        self.btn_install = Btn("＋ 安装文件", "plain")
        self.btn_open = Btn("打开地图目录", "ghost")
        for b in self.buttons():
            b.setFixedHeight(26)

        self.btn_new.setToolTip(
            "立刻生效：在 cfgeconomycore.xml 里建好四个空的 <ce> 登记块，\n"
            "并在地图目录里建好 MOD_types / MOD_spawnabletypes /\n"
            "MOD_randompresets / MOD_events 四个文件夹。"
        )
        self.btn_clear.setToolTip(
            "删除操作：清掉 CE 引入的文件与文件夹、清空登记。\n"
            "会先弹二次确认；文件不硬删，移到 _ce_removed/ 可还原备份。"
        )
        self.btn_scan_map.setToolTip(
            "扫描地图目录：其它子文件夹里的经济文件按类型移动进统一目录，\n"
            "搬空的源文件夹删掉。db/ 与任务根目录的原版源文件不参与整理。\n"
            "改动需点「保存」才生效。"
        )
        self.btn_scan_mods.setToolTip(
            "扫描 A_Mods：遍历所有模组子文件夹，把扫描到的经济文件复制并归类。\n"
            "名称冲突用模组名做前缀；源模组目录不动。改动需点「保存」才生效。"
        )
        self.btn_install.setToolTip(
            "选择单个 .xml 文件或一个文件夹：按内容识别类型后复制归类并登记。\n"
            "改动需点「保存」才生效。"
        )
        self.btn_open.setToolTip("在资源管理器里打开地图配置目录")

        for b in (self.btn_new, self.btn_clear, self.btn_scan_map,
                  self.btn_scan_mods, self.btn_install):
            h.addWidget(b)
        h.addStretch(1)
        h.addWidget(self.btn_open)

        self.btn_new.clicked.connect(self.newAsked)
        self.btn_clear.clicked.connect(self.clearAsked)
        self.btn_scan_map.clicked.connect(self.scanMapAsked)
        self.btn_scan_mods.clicked.connect(self.scanModsAsked)
        self.btn_install.clicked.connect(self.installAsked)
        self.btn_open.clicked.connect(self.openAsked)
        self._usable = False
        self.set_ready(False)

    # -- 外部接口 -----------------------------------------------------
    def set_usable(self, usable: bool) -> None:
        """地图目录是否有效：决定「新建 CE」和「打开目录」是否可点。"""
        self._usable = bool(usable)
        self.btn_new.setEnabled(self._usable)
        self.btn_open.setEnabled(self._usable)
        self.btn_new.setToolTip(
            ("立刻生效：在 cfgeconomycore.xml 里建好四个空的 <ce> 登记块，\n"
             "并在地图目录里建好四个 MOD_* 文件夹。")
            if self._usable else "地图配置目录不存在，先到设置里指定"
        )

    def set_ready(self, ready: bool) -> None:
        """没新建 CE 时，五个功能按钮全部置灰。"""
        for b in (self.btn_clear, self.btn_scan_map, self.btn_scan_mods,
                  self.btn_install):
            b.setEnabled(bool(ready))

    def buttons(self) -> tuple[Btn, ...]:
        """按显示顺序返回全部按钮（自检脚本用）。"""
        return (self.btn_new, self.btn_clear, self.btn_scan_map,
                self.btn_scan_mods, self.btn_install, self.btn_open)
