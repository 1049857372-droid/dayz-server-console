"""「示例参考」页的内置文本：types 标签注释 + 刷新位置清单（只读，不读任何外部文件）。"""
from __future__ import annotations

TITLE = "示例参考 · types 标签与刷新位置"

SUBTITLE = "只读示例：第一部分为 types 标签注释，第二部分为刷新位置可选值。"

SAMPLE_TEXT = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<types>

    <type name="AK101">                     物品类名（英文，查 ItemsExtractorData.csv）
        <nominal>5</nominal>                默认总量（地图上维持的目标数量）
        <lifetime>360</lifetime>            寿命（秒，未触碰多久后被清理）
        <restock>60</restock>               补货间隔（秒，被拿走后多久可再刷）
        <min>3</min>                        最少数量（低于此值开始补货）
        <quantmin>10</quantmin>             叠加物数量下限%（子弹/液体等；-1 = 不适用）
        <quantmax>90</quantmax>             叠加物数量上限%（0-100；-1 = 不适用）
        <cost>60</cost>                     刷新权重（越大越优先）
        <flags
            count_in_cargo="0"              载具/容器货物内计入总量
            count_in_hoarder="0"            储藏容器/藏匿处内计入总量
            count_in_map="1"                地图上已刷出的计入总量
            count_in_player="0"             玩家身上计入总量
            crafted="0"                     仅手工制作，不自然刷新
            deloot="0"                      仅动态事件刷新
            />
        <category name="weapons"/>          刷新品类（可选值见下方 categories）
        <tag name="shelves"/>               刷新位置（可选值见下方 tags）
        <usage name="Military"/>            刷新建筑群（可选值见下方 usageflags）
        <value name="Tier4"/>               刷新层级（可选值见下方 valueflags）
    </type>

</types>


刷新位置清单：cfglimitsdefinition.xml（category / tag / usage / value 只能填下面已有的名字）

<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<lists>

    <categories>                            刷新品类：对应 <category name="..."/>
        <category name="tools"/>            工具
        <category name="containers"/>       容器
        <category name="clothes"/>          衣服
        <category name="lootdispatch"/>     战利品调度（猎人/渔夫这类成套套装）
        <category name="food"/>             食物
        <category name="weapons"/>          武器
        <category name="books"/>            书
        <category name="explosives"/>       爆炸物
    </categories>

    <tags>                                  刷新位置：对应 <tag name="..."/>
        <tag name="floor"/>                 地板
        <tag name="shelves"/>               货架
        <tag name="ground"/>                地面
    </tags>

    <usageflags>                            刷新建筑群：对应 <usage name="..."/>
        <usage name="Military"/>            军营
        <usage name="Police"/>              警察局
        <usage name="Medic"/>               医院
        <usage name="Firefighter"/>         消防站
        <usage name="Industrial"/>          工业区
        <usage name="Farm"/>                农场
        <usage name="Coast"/>               海岸
        <usage name="Town"/>                城镇
        <usage name="Village"/>             乡村
        <usage name="Hunting"/>             狩猎小屋
        <usage name="Office"/>              办公楼
        <usage name="School"/>              学校
        <usage name="Prison"/>              监狱
        <usage name="Lunapark"/>            游乐场
        <usage name="SeasonalEvent"/>       季节性事件
        <usage name="ContaminatedArea"/>    污染区
        <usage name="Historical"/>          历史城堡
        <usage name="Underground"/>         地堡
    </usageflags>

    <valueflags>                            刷新层级：对应 <value name="..."/>
        <value name="Tier1"/>               一级区（沿海、内陆边缘）
        <value name="Tier2"/>               二级区
        <value name="Tier3"/>               三级区
        <value name="Tier4"/>               四级区（内陆深处、军营）
        <value name="Unique"/>              唯一点（不按层级调配，只按点名刷新）
    </valueflags>

</lists>
"""
