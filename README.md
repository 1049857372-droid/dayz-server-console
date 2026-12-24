# DayZ Server Console v2（独立版）

> 当前版本：**测试版 0.2**（`v0.2.0-beta`）。Windows 64 位可执行版（目录模式：`DayZServerConsole_v0.2.0-beta.exe` + `_internal/`）见 [Releases](../../releases/tag/v0.2.0-beta) 的 `DayZServerConsole_v0.2.0-beta_win64.zip`（[直接下载](../../releases/download/v0.2.0-beta/DayZServerConsole_v0.2.0-beta_win64.zip)），解压后双击 exe 即可，exe 与 `_internal/` 必须放在同一目录。

现代风格的 DayZ 私服开服控制台（PySide6），面向 DayZ 独立服 / 社区服的日常运维：
换地图、模组预设、CFG / 地图配置 / 模组配置可视化编辑、事件管理、存档点备份还原、VPP 权限管理等。
仓库只包含 v2 独立版（旧版 v1 已归档，不在此仓库）。

## 启动

- 双击 **`启动控制台_v2.bat`**（或同目录的 `启动控制台.bat`，等价转发）。
- 调试 / 排查双击 **`诊断启动.bat`**（控制台模式运行 `diagnose.bat`，打印环境自检）。
- 自检双击 **`一键自检.bat`**（运行 `tools\dev_suite.py` 全部 v2 回归用例）。

不要直接双击 `.py`：本机 `.py` 关联的可能是微软商店占位程序。

## 首次运行

首次启动（或清零设置后）会自动弹出 6 步设置向导：

1. 欢迎
2. 选择服务器目录（含 `DayZServer_x64.exe`）——自动从 Steam 识别填入（注册表 + `libraryfolders.vdf`），
   带「自动识别」按钮，识别不对可手动改
3. 选择工作模式：`server` 直接使用服务器文件 / `internal` 在软件目录建 `DAYZ_start`
4. 部署工作文件夹（`A_Mods` / `A_ServerMods` / `A_Profiles` / `mpmissions` / `serverDZ.cfg`）
5. 模组源（自动识别 Steam 客户端 `DayZ\!Workshop`，或含 `@XXX` 的目录）
6. 完成

默认 CFG 统一为内置「全面汉化版」`data/defaults/serverDZ.cfg`（打包版已内嵌 exe 兜底）：
缺文件则写入，官方示例（`EXAMPLE NAME`）先备份成 `*.bak_official_*` 再替换，自定义 CFG 不覆盖。
服务器无 `mpmissions` 或其中无地图任务时，向导与主界面 banner 均提示「需手动配置」；
任务目录缺失时不会把 `mpmissions` 根当成任务目录（避免误建 `MOD_types`）。

## 地图配置存档点 / 回档点位（地图为大）

- 每张地图一份「初始档」，每个绑定到该地图的预设一份「预设档」（同一地图可绑定多个预设，
  每个预设相当于一个存档进度）；模组配置（ExpansionMod 的 Market/Traders/Loadouts/AI/Settings）
  同样按预设各存一份。存储于 `data/snapshots/`（`index.json` + `maps/<地图>/_initial|presets/<预设>` +
  `modcfg/_initial|presets/<预设>`）。
- 纳入地图存档点的文件：`cfgeconomycore.xml`、`cfggameplay.json`、`cfgeventspawns.xml`、
  `db/globals.xml`、`_exp_install.json`、`BM_animal_events.json`、`BM_zombie_events.json`、`MOD_*` 目录、
  `expansion/`、动物事件 / 丧尸事件清单里登记的活动区域文件（`env/*.xml`）以及 `cfgeconomycore.xml`
  登记的自定义 CE 目录（含 EXP 安装的 `expansion_ce/`；排除 `MOD_types/_ce_backups` 与 `.bak`）。
- 加载/挂载预设本身不弹窗：已绑定预设直接还原它的档；未绑定预设把地图配置回到初始档；
  真正修改地图配置（保存地图配置 / 扫描已挂载模组 / 导入经济核心文件 / 载具事件保存 /
  动物事件保存 / 丧尸事件保存 / 新建初始装备预设、模组配置保存等）时，若当前预设未绑定该地图 → 弹窗提醒绑定（建立回档点）。
- 「更换地图」页绑定信息：删除旧「链接」面板，加高为整列；「模组预设」表列出全部预设
  （● 当前档 / ○ 已绑定 / ○ 未绑定，选中后「绑定所选预设」/「设为当前档」/「删除选中档位」，双击已绑定行切换）；
  下方为「模组配置」「CFG 文件」绑定路径与当前地图核心文件 / 载具事件卡片；
  「保存并立即生效」固定在绑定信息框右下角。
- 「绑定信息」标题行右侧「详细信息」按钮：跳到「当前绑定的文件夹」页，并聚焦「模组预设」表里选中的预设
  （没选预设时只提示不跳页）。
- 「当前绑定的文件夹」页（侧栏文件夹图标）按三大分类：
  1. **当前绑定的文件夹**：5 个目录（同前，单击打开 / 复制）；
  2. **绑定预设**：当前挂载预设（或从更换地图「详细信息」点进来的选中预设）｜地图｜模组配置档 / 地图配置档
     状态（当前档 / 已登记 / 未登记与登记文件数）；查看其它预设时右侧「回到当前预设」恢复，切到其它页面自动清除；
  3. **配置改动登记**：地图配置文件夹 / 模组配置文件夹 —— 列出该预设档相对初始档的改动文件
     （`+` 新增 / `~` 修改 / `-` 删除，通过软件保存后登记；无改动 / 未绑定给出说明，不列空表）。
- 「地图配置」页顶部「数据来源」行右侧、「模组配置」页顶部两条路径同一行只显示
  「● 当前绑定预设：xxx」（未绑定显示「未绑定」）；改动文件数 / 清单等详情放悬停提示。
- 绑定登记自愈（地图已绑定 / 模组配置漏登记）：两份 `备份/backup.json` 分别存地图配置与模组配置。
  若绑定时 `A_Profiles/ExpansionMod` 还不存在（该目录由服务端首次启动才生成），模组配置侧不会被登记，
  之后目录出现也只补记原版、没补预设 → 地图配置显示已绑定、模组配置显示未绑定。
  现在：`SnapshotStore.sync_modcfg_binding()` 在地图已绑定激活预设、模组配置缺该预设时自动补登记
  （`备份/<预设>/` + 同步当前改动 + `active_preset`/`applied_preset`）；`prepare_for_preset`（挂载/启动预设）、
  `MainWindow._refresh_snapshot_labels()` 与模组配置页 `refresh_snapshot_label()` 都会调用，已存在的数据打开即自愈。
  模组配置备份范围是 `ExpansionMod/{Market,Traders,Loadouts,AI,Settings}`，以及同级的
  `A_Profiles/VPPAdminTools`（VPP 管理放在首页但属于模组配置：`Permissions` 权限凭证与超管名单、
  `ConfigurablePlugins`、`BanList.json` 等；排除运行时目录 `Logging`/`Backups`/`Exports` 与 `.bak`）。
  VPP 文件在备份里以 `VPPAdminTools/...` 为键（物理位于 `ExpansionMod` 上级），
  套用/还原由 `_live_target()` 写回；VPP 配置页保存前走 `request_write_permission` +
  `snapshot_before_write`，保存后刷新并同步进当前绑定预设备份，切预设/解绑时一起还原。
- 换地图：离开前存回旧地图当前档，进入新地图还原它的当前档/初始档。

## 动物事件（地图配置 · 功能列表：载具事件 之后）

- 与「载具事件」同一套框架（左侧动物事件表 + 新建 / 删除 + 右侧页签），一条动物事件 =
  四块内容合一的内部索引（清单 `BM_animal_events.json` 记在包根，初始为空，不读原版事件）：
  1. **动物事件**：事件卡片（事件名 / 目标数 / 最少 / 最多 / 生命期 / 安全半径 / 距离半径 /
     清理半径 / 刷新间隔 / flags / 启用 + 动物列表：类名 + 最少 / 最多）；
     保存 → 新事件写 `MOD_events/BM_animal_events.xml` 并登记 `cfgeconomycore.xml`
     （已在别处登记的同名事件就地更新原文件，先备份）；
  2. **动物活动区域**：`dog_territories_<地图>.xml` 的领地 / 区域（X / Z / 半径 + 颜色），
     整份写入 `env/dog_territories.xml`（可改写入路径，必须在 `env/` 下；写前备份）；
  3. **事件的引入**：`cfgeventspawns.xml` 的 `<event name="…" />` —— **写入型合并**：
     追加到 `</eventposdef>` 之前（同名已存在跳过），原文件 BOM / 换行 / 注释 / 缩进 /
     其余事件逐字节保留；
  4. **文件的引入**：`cfgenvironment.xml` 的 `<file path="env/dog_territories.xml" />` +
     `<territory type="Herd" name="WildDog" behavior="DZWolfGroupBeh">…</territory>` ——
     **写入型合并**：file 行加在 `<territories>` 里已有 file 行之后（同 path 跳过）、
     同名 territory 原地替换（没有就追加到 `</territories>` 之前），其余内容逐字节保留。
- 「新建」三选一：
  - **新建**：先起组名再空白建，四页签逐项填、逐项保存；
  - **识别预设模组**：扫描当前已挂载（预设）模组（与「安装经济核心文件 → 扫描已挂载模组」同一口径），
    只认带 `dog_territories` 配置的动物事件模组，只取匹配当前地图的 `dog_territories_<地图>.xml`
    以及引用它的那一条事件引入 / file 行 / territory 块（其它事件与配置不识别；未识别到只给通用提示，
    不逐个点名模组）；起组名后点「添加」：活动区域复制到 `env/dog_territories.xml`，事件引入写进
    `cfgeventspawns.xml`，文件引入写进 `cfgenvironment.xml`；事件文件有勾选框：事件已在经济核心
    （安装经济核心文件导入过）时置灰并标注「无需安装」，添加时直接关联；未在时可勾选（默认勾选），
    勾选则写入 `MOD_events/BM_animal_events.xml` 并登记，取消则只写活动区域与两处引入；
    确认 + 备份后一次写完，直接登记进动物事件表（四页签随即载入，可继续检查 / 修改）；
  - **关联**：先起组名，选 `@DayZ-Dog` 根目录或它的 `dog_territories` 目录，自动识别
    `events.xml` / `cfgeventspawns.xml` / `cfgenvironment.xml` 与 `dog_territories_<地图>.xml`
    （优先匹配当前地图，可改选），只载入内存，四页签逐项检查后保存；第 1 页保存后登记进动物事件表，
    第 1 页保存时暂存的活动区域 / 引入内容不会丢，写盘后自动清掉暂存。
- 左侧动物事件表：灰色 = 草稿，黄色 = 缺项（缺事件定义 / 活动区域 / 事件引入 / 文件引入），
  正文色 = 完整；悬停看详情，双击跳到第 1 页。
- 「删除」按清单清理：剪事件块（托管事件文件删空则连文件与 CE 登记一起去掉）、
  剪 `cfgeventspawns.xml` 同名项、剪 `cfgenvironment.xml` 领地块与 file 行（别的动物事件共用则保留）、
  删活动区域文件（没有别的动物事件共用时，先备份）、移出清单；全部删除后三份原文件逐字节还原。

## 丧尸事件（地图配置 · 功能列表：动物事件 之后）

- 布局与「动物事件」一致（左侧丧尸事件表 + 新建 / 删除 + 右侧四页签），差别是**直接改原版内容**：
  原版地图的 `db/events.xml`（`Infected*` 共 19 个事件）、`env/zombie_territories.xml`（18 个领地 /
  768 个 `<zone>`，`zone` 的 `name` = 事件名）、`cfgeventspawns.xml` 的事件引入、`cfgenvironment.xml`
  的 `file` 行与 `ZombieTest` 领地。清单 `BM_zombie_events.json` 记在包根，每条记录首次保存前的
  原样快照 `orig`（事件原块 / 本组 `<zone>` 原始行 / 引入是否原本存在 / 领地原块）。
- 四个页签：
  1. **丧尸事件**：事件卡片（事件名 / 目标数 / 最少 / 最多 / 生命期 / 安全半径 / 距离半径 / 清理半径 /
     刷新间隔 / flags / 启用 + 僵尸列表：类名（`Zmb*` 下拉，取自现役事件）+ 权重（`min`）/ 上限（`max`））。
     原版 child 的 `min`/`max` 是「权重 / 0」，所以**不校验 最少数 ≤ 最多数**；
     保存 → 原版已有事件**就地更新** `db/events.xml`（先备份 `.bak_*`），新事件写
     `MOD_events/BM_zombie_events.xml` 并登记 `cfgeconomycore.xml`；
  2. **丧尸活动区域**：只显示 / 编辑本组事件的 `<zone>`（`env/zombie_territories.xml` 是原版多个事件
     共用的文件），写入型合并：只换 / 加 / 删本组事件的 `<zone>` 行，其它事件的区域、注释、缩进、
     CRLF 换行逐字节保留；新领地追加在 `</territory-type>` 之前（4 空格缩进）；
  3. **事件的引入**：`cfgeventspawns.xml` 的 `<event name="…" />`，同名已存在跳过；
  4. **文件的引入**：`cfgenvironment.xml` 的 `<file path="env/zombie_territories.xml" />` 与领地
     `ZombieTest`（`Herd` / `DZdomesticGroupBeh` / `usable="zombie_territories"`）——**语义去重**：
     已存在同路径 `file` 行、或内容一致的同名领地块直接跳过，原版 `ZombieTest` 块（含注释 / `<agent>`）
     原样不动。
- 「新建」二选一：**新建**（先起组名空白建）/ **载入地图丧尸事件**（列出 `db/events.xml` + 已登记
  事件文件里的丧尸类事件，可多选，自动给组名；事件定义、对应的区域、引入一起带进四页签，只载入内存，
  逐页保存）；左侧表：灰色 = 草稿，黄色 = 缺项，正文色 = 完整。
- 「删除」：本软件新增的事件 / 区域 / 引入撤掉（托管事件文件删空则连文件与 CE 登记一起去掉），
  改过的原版内容按 `orig` 还原（事件原块换回、本组 `<zone>` 原始行换回、原本没有的引入剪掉、
  领地原块换回），移出清单；整组删除后地图文件逐字节还原。

## 事件注释（载具 / 动物 / 丧尸事件共用）

- 软件写事件时自动在关联文件开头（XML 声明之后）与对应条目上方写一行单行注释，方便看代码时快速定位；
  注释只写**我们自己的事件名 / 你给这组起的组名**，不列文件里其它第三方事件。
  格式：`<!-- 动物事件：小狗事件（PuppyEvent） -->`（组名与单个事件名相同时只写组名）、
  `<!-- 载具事件：A、B -->`、`<!-- 丧尸事件：Village（InfectedVillage） -->`；超过 40 个截断为「…等共 N 个」。
- 写入位置：托管/独立事件文件开头；`cfgeconomycore.xml` 里登记的 `<file>` 上方；`cfgeventspawns.xml`
  每个 `<eventposdef>` 上方；`cfgenvironment.xml` 的 `<file>` 行与领地块上方；活动区域文件开头 /
  每个 `<territory>` / 每组 `<zone>` 上方。
- 不占位：只加整行注释，原文件 BOM / CRLF / 缩进 / 其它内容逐字节保留；重复保存原地更新同一行不叠加；
  删除事件后注释一并剪掉，删空整文件还原时不留注释行。

## 启动提速 / 防闪（首启优化）

- 独立模式复制服务器地图任务进工作区时，跳过软件自己的 `备份/` 与 `_ce_backups`（它们属于原配置目录；
  以前整目录复制会把上次的备份清单/原版带进新工作区，表现是全新软件首次启动就冒出旧预设）。
- 重页面首次点开：真实窗口先用占位页显示「正在加载…」，下一拍再构建（点击立即响应，不再整窗卡住）；
  另修复动物/丧尸页占位标签先 `setVisible(True)` 后入布局造成顶层小窗闪现（「跳了多个窗口」的根因）。
- 「地图配置」数据来源行加高到 36px 容纳 32px 按钮；「模组配置」顶栏最终整理成单行（见下条）。
- 重子页全部懒构建：`ConfigPage` 只先建轻量的 CE 旧页 + 载具事件页，类型表 / 文件校验 / 动物 / 丧尸 /
  EXP 安装 / 全局参数 / 装备 / 示例等 11 个子页按需构造（首次访问对应属性或切到对应功能时才建）；
  `ModCfgPage` 的 8 个详情子页（商品 / 商人 / 坐标 / 装备 / 掉落 / AI / 商店检测 / 清空库存）同样首次显示才建。
  实测首次点击「地图配置」构造 ~0.95s → ~0.27s、「模组配置」~0.34s → ~0.03s。
- 修掉全局 QSS 里 `QWidget { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }` 的字体族回退列表：
  该写法在 Fusion 风格下会让首个 QTreeWidget / QTableWidget 初始化时卡 ~0.4s；改为单一字体族
  （主程序已用 `QFont.setFamilies` 设好回退链），树表首次构造 0.43s → 0.02s。
- 「模组配置」顶栏整理成一行：两条路径框（等宽拉伸，最小 150px 可收窄）+ 「● 当前绑定预设」+
  「切换至当前预设」+「重新加载」，按钮统一 32px 高、垂直居中，窄窗口下文字也不被裁切。
- 重页面懒构建：CFG / 地图配置 / 模组配置三页（合计约 1.5s）启动时只放占位控件，首次点开时再构建
  （构建期间光标显示忙碌）；`page_cfg` / `page_mapcfg` / `page_modcfg` 仍可按属性直接访问（首次访问即构建）。
- 启动不再把磁盘现状回写进备选项（`_refresh_snapshot_labels(sync=False)`）：备份只在软件写配置后同步。
- 深色调色板（Fusion 默认浅色，首帧/原生窗口建立瞬间不再闪浅灰底）+ 状态栏文字/样式仅在变化时更新
  （不再每 1.5 秒重设 `setStyleSheet` 触发重绘），`_set_guide_state` 状态不变不重复 polish。
- 实测：`MainWindow` 构造约 2.4s → 约 0.7s（源码，真实桌面平台）。

## EXP 安装（地图配置 · 功能列表最后一项）

- 「地图配置 → EXP 安装」：顶部只有「选择 EXP 当前地图配置文件…」按钮，选当前地图对应的
  Expansion 官方地图模板（`DayZ-Expansion-Missions/Template/<地图>`，也可选包根 / `Template`
  目录，多个模板时弹下拉选，匹配当前地图的排第一并标 ★），**选完立即安装**：
  1. 模板 `expansion/`、`expansion_ce/` 复制到地图任务目录（已有同名文件默认跳过，可勾选
     「覆盖已存在的同名文件」——覆盖前备份到 `_exp_install_backup/<时间>/`，卸载时还原）；
  2. 模板 `cfgeconomycore.xml` 只取 `<ce folder="expansion_ce">…</ce>` 块写入地图的
     `cfgeconomycore.xml`（已有同名块不重复写，原文件先备份 `.bak`）；
  3. 模板 `cfgeventspawns.xml` 的 `<event name="…">` 坐标块追加到地图的 `cfgeventspawns.xml`
     （同名事件已存在则跳过，不覆盖原有坐标）。
- 安装后在地图目录写安装清单 `_exp_install.json`（安装时间 / 模板 / 文件 / CE / 事件），
  状态行显示「已安装（时间）· 文件 N 个 · CE 登记已写入 · 追加事件 M 个」，按钮变为
  「已安装 EXP 地图文件」（重装需先删除）；清单随地图配置存档点一起回档。
- 工作区四个选项卡：`EXP CE`（`expansion_ce/` 那几个文件 + 登记类型）、`地图配置文件夹`
  （`expansion/` 全部文件：安装的 + EXP 运行后生成的，区分标记）、`经济核心文件`
  （`cfgeconomycore.xml` 里的 `<ce folder="expansion_ce">` 引入块）、`事件关联`
  （`cfgeventspawns.xml` 里追加的 EXP 坐标事件）；右上「刷新」重新读盘，底部显示最近一次报告。
- 「删除已安装的 EXP 文件」严格按清单清理：删新增文件 / 还原被覆盖文件、移除 CE 块、删除追加的
  坐标事件、清空目录与备份、删清单；地图原有内容不动（运行生成的非安装文件也保留）。
- `expansion_ce` 是 EXP 独立 CE 目录：`ce_doc` / `ce_ops` 视为受保护目录，「安装经济核心文件」的
  扫描 / 整理 / 一键清除都不碰它，也不会并进 `MOD_types` / `MOD_events` 等统一目录。

## 友情链接

- 顶栏导航最右侧「友情链接」页（底栏右下角「＋」常用链接弹窗已删除）。
- 内置链接写死在 `core.BUILTIN_FRIEND_LINKS`（目前 B站主页 / 请喝咖啡），不可删除、不可修改；
  以后新增内置链接只需往该元组追加 `("名称", "网址")`。
- 自定义链接存 `data/links_v2.json`，可在页面添加 / 编辑 / 删除（网址可省略 `https://`）。

## 单实例 / 系统托盘 / 应用图标

- **单实例**：同一用户只允许运行一份控制台（Windows 命名互斥体 `Local\DayZServerConsole_v2_<用户哈希>`）。
  再次双击 exe / 启动脚本时，新进程会通过本地管道通知已在运行的实例把主界面拎到前台（从托盘里也会
  重新显示），自己直接退出；锁随进程退出由内核自动释放，崩溃不会留下「打不开」的残留。
  界面缩放触发自动重载时新进程带 `DSC_RELAUNCH` 跳过拦截并重试抢锁，不会重载失败。
  同一用户下开发目录与 release 版算同一份；`--shot` 截图模式不抢锁。
- **关闭行为（首次选择后长期记住）**：首次点窗口右上角关闭（或 Alt+F4）时弹出三选一：
  「最小化到托盘」/「退出程序」/「取消」；选定后写入 `data/console_v2.json` 的 `close_action`
  （`tray` / `quit`）永久记住，以后点 X 直接按所选执行、不再询问：
  - `tray`：点 X 静默隐藏到托盘，弹一次托盘气泡提示（服务器继续在后台运行，不弹确认）；
  - `quit`：点 X 直接退出；若 `DayZServer_x64` 还在运行，先弹
    「当前服务器还在运行中，是否关闭本软件？」确认（取消则保持打开；说明关闭软件不会结束服务器进程）；
  - `""`（每次询问）：每次点 X 都弹选择框。服务器运行中时选择框文字为
    「当前服务器还在运行中，是否关闭本软件？」并说明本次选择会被记住。
- **系统托盘**：右下角托盘图标（悬停提示「DayZ 服务器控制台」）——
  单击 / 双击图标 = 重新显示主界面并抢到前台；右键菜单 =「显示主界面」/「更改关闭方式…」/「退出程序」：
  退出程序在服务器运行中也会先确认；「更改关闭方式…」可选 最小化到托盘 / 退出程序 / 每次询问，
  立即生效并写入 `close_action`（选「每次询问」写回空值）。
  Windows 11 默认会把新托盘图标收进「^」溢出区，拖到任务栏上即可常显。
  系统托盘不可用（无桌面环境）时自动退回「关闭 = 直接退出」。
- **应用图标**：`app/assets/app.ico`（16/20/24/32/40/48/64/128/256 共 9 个尺寸，内嵌 PNG），
  exe 图标（PyInstaller spec 用 `_开发产物/exe_v2/app.ico`，与源码内同一份）、窗口图标、任务栏图标、
  托盘图标共用。图形取自 `@ServerIcons` 模组的 `server-rack.paa`（服务器机架，来源 game-icons.net，CC BY 3.0），
  叠在控制台主题色（深色圆角方砖 + 雾蓝描边）上；打包后在 exe 内 `assets/app.ico`，文件缺失时回退手绘图标。

## 目录说明

| 路径 | 说明 |
|------|------|
| `main_v2.py` | v2 程序入口（图标加载 / 单实例 / 托盘接线） |
| `app/single_instance.py` | 单实例锁（Windows 命名互斥体 + 本地管道唤醒已有实例） |
| `app/tray.py` | 系统托盘（图标 / 菜单「显示主界面 / 更改关闭方式… / 退出程序」/ 气泡提示 `notify`） |
| `app/assets/app.ico` | 应用图标（exe / 窗口 / 任务栏 / 托盘共用，多尺寸） |
| `app/window_v2.py` | 主窗口（模组管理 / 更换地图 / CFG / 日志 / 目录 / VPP / 地图配置 / 模组配置 / 友情链接） |
| `app/theme_v2.py` | 现代主题 |
| `app/core.py` | 工作区、Junction 链接、预设库、地图绑定、CFG、启动参数 |
| `app/mod_cfg_page.py` + `ai_panels.py` + `exp_*.py` | EXP 商店 / AI 配置（商人、商品、坐标、检测修复、装备、掉落、AI 数值） |
| `app/vehicle_page.py` + `vehicle_event.py` | 载具事件 |
| `app/animal_page.py` + `animal_event.py` | 动物事件（地图配置 · 事件 / 活动区域 / 事件引入 / 文件引入；可识别预设模组里的狗狗事件一键添加，或关联 @DayZ-Dog） |
| `app/zombie_page.py` + `zombie_event.py` | 丧尸事件（地图配置 · 事件 / 活动区域 / 事件引入 / 文件引入；可载入原版 Infected* 事件修改，删除按首次保存前快照逐字节还原） |
| `app/exp_install.py` + `app/exp_install_page.py` | EXP 安装（地图配置 · 模板识别 / 安装 / 卸载 / 四个选项卡） |
| `app/map_cfg_page.py` 等 | 地图配置（types / globals / 经济核心 / 载具事件 / 动物事件 / 丧尸事件 / EXP 安装） |
| `app/snapshots.py` | 地图 / 模组（含 VPPAdminTools）配置存档点（原版 + 各预设档、切换、差异、写入守卫） |
| `data/console_v2.json` | 设置（路径、模式、端口、当前/已链接预设、界面缩放） |
| `data/presets_v2.json` | 预设库 |
| `data/maps_v2.json` | 地图绑定（地图 / 预设 / 模组配置文件夹 / CFG） |
| `data/links_v2.json` | 自定义友情链接（内置链接不落盘） |
| `data/snapshots/` | 存档点数据（`index.json` + 各档文件副本） |
| `data/defaults/serverDZ.cfg` | 独立模式内置 CFG 模板（勿删） |
| `DAYZ_start/` | 独立模式工作文件夹（首次向导部署时生成） |
| `data/crash_v2.log` | 崩溃日志（没有就是正常） |
| `_shots/` | 界面截图 |

数据文件均为 UTF-8 JSON；清零设置/重置数据前会自动备份到 `data/backup/`。

## 环境 / 依赖

- Python 3.10+ 与 `PySide6`（开发机使用 WorkBuddy 自带的 Python 3.13；也可自行安装系统 Python 后 `pip install PySide6`）。
- 缺依赖时：`python -m pip install PySide6-Essentials -i https://mirrors.aliyun.com/pypi/simple/`
- 启动脚本按 `DAYZ_CONSOLE_PYTHON` → WorkBuddy Python → 系统 `python` 的顺序查找解释器。

## 回归自检

```bat
python tools\dev_suite.py
python tools\dev_suite.py --only vehicle_event_test.py,modcfg_exp_test.py
```

`tools/` 下为 v2 自检脚本；`maps_test.py` 为历史遗留脚本（界面文案已变更，未纳入默认列表）。

## 打包（目录模式 onedir）

`_开发产物/exe_v2/DayZServerConsole_v0.2.0-beta.spec` 使用 `EXE(..., exclude_binaries=True)` + `COLLECT(...)`
产出 `dist/DayZServerConsole_v0.2.0-beta/`（`DayZServerConsole_v0.2.0-beta.exe` + `_internal/`），release zip 同步打包
exe、`_internal/**`、`使用说明.txt` 与 `data/defaults/serverDZ.cfg`。
不用 PyInstaller 单文件（onefile）：onefile 每次启动解压到 `%TEMP%\_MEIxxxxxx`，退出时若
`VCRUNTIME140*.dll` 被安全软件扫描占用，引导程序清理失败会弹
「Failed to remove temporary directory」并在 `%TEMP%` 留下 `_MEI` 残留；目录模式不解压不清理，启动也更快。
部署时 exe 与 `_internal/` 必须放在同一目录一起复制。
