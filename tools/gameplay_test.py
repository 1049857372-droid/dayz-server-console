#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cfggameplay 字段表 + 自定义初始装备的纯逻辑自检（不依赖 Qt）。

覆盖：
  1. gameplay_schema：解析真实 cfggameplay.json 样本、拍平、只写改过的字段、
     表外键原样保留、改过名的键（disableColdAreaBuildingCheck）来回兼容；
  2. 代码提示文字 / tooltip 里带 JSON 路径；
  3. equip_ops：一键建档（目录 + 模板 + 登记）、幂等、.bak、异常输入不写盘；
  4. 插槽 / 随身物品的增删改只动对应字段，其它内容原样保留。
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import equip_ops as E  # noqa: E402
from app import gameplay_schema as S  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  ({detail})" if detail else ""))


SAMPLE = """{
\t"version": 123,
\t"GeneralData":
\t{
\t\t"disableBaseDamage": false,
\t\t"disableContainerDamage": false,
\t\t"disableRespawnDialog": false,
\t\t"disableRespawnInUnconsciousness": false
\t},
\t"PlayerData":
\t{
\t\t"disablePersonalLight": false,
\t\t"StaminaData":
\t\t{
\t\t\t"sprintStaminaModifierErc": 1.0,
\t\t\t"staminaWeightLimitThreshold": 6000.0,
\t\t\t"staminaMax": 100.0,
\t\t\t"staminaKgToStaminaPercentPenalty": 1.75,
\t\t\t"staminaMinCap": 5.0
\t\t},
\t\t"MovementData":
\t\t{
\t\t\t"timeToStrafeJog": 0.1,
\t\t\t"rotationSpeedJog": 0.15,
\t\t\t"allowStaminaAffectInertia": true
\t\t},
\t\t"WeaponObstructionData":
\t\t{
\t\t\t"staticMode": 1,
\t\t\t"dynamicMode": 2
\t\t}
\t},
\t"WorldsData":
\t{
\t\t"lightingConfig": 0,
\t\t"objectSpawnersArr": [],
\t\t"environmentMinTemps": [-3, -2, 0, 4, 9, 14, 18, 17, 13, 11, 9, 0],
\t\t"environmentMaxTemps": [3, 5, 7, 14, 19, 24, 26, 25, 18, 14, 10, 5],
\t\t"wetnessWeightModifiers": [1.0, 1.0, 1.33, 1.66, 2.0]
\t},
\t"BaseBuildingData":
\t{
\t\t"HologramData":
\t\t{
\t\t\t"disableColdAreaBuildingCheck": true,
\t\t\t"disallowedTypesInUnderground": ["FenceKit","TerritoryFlagKit","WatchtowerKit"],
\t\t\t"someFutureKey": {"a": 1}
\t\t}
\t},
\t"VehicleData":
\t{
\t\t"boatDecayMultiplier": 1,
\t\t"canDetachAttachedCarWheels": true
\t}
}"""


def test_schema() -> None:
    print("\n[1] gameplay_schema · 字段表 / 只写改动 / 保留未知键")
    data, err = S.parse(SAMPLE)
    check("样本能解析", data is not None, err)
    if data is None:
        return

    check("字段表规模合理（>= 70 项）", len(S.FIELDS) >= 70, str(len(S.FIELDS)))
    check("分组数量合理（>= 14 组）", len(S.GROUPS) >= 14, str(len(S.GROUPS)))

    flat = S.flatten(data)
    check("拍平后能读到 staminaMax=100", flat["PlayerData.StaminaData.staminaMax"] == 100.0,
          str(flat["PlayerData.StaminaData.staminaMax"]))
    check("整数数组保持数值类型",
          flat["WorldsData.environmentMinTemps"][:3] == [-3.0, -2.0, 0.0],
          str(flat["WorldsData.environmentMinTemps"][:3]))
    check("表外分组里的未知键不出现在拍平结果",
          "BaseBuildingData.HologramData.someFutureKey" not in flat)

    # 改过名的键：文件里写的是 disableColdAreaBuildingCheck
    grp = next(g for g in S.GROUPS if g.dotted == "BaseBuildingData.HologramData")
    fld = next(f for f in grp.fields if f.key == "disableColdAreaPlacementCheck")
    key, value = S.find_field(data, grp, fld)
    check("★ 改过名的键能按别名读到（disableColdAreaBuildingCheck）",
          key == "disableColdAreaBuildingCheck" and value is True, f"{key}={value}")

    original = json.dumps(data, sort_keys=True)
    # 只改一个字段
    out = json.loads(json.dumps(data))
    n = S.apply_values(out, {"PlayerData.StaminaData.staminaMax": 150.0})
    check("apply_values 只写命中的 1 个字段", n == 1, str(n))
    check("改的值写进去了", out["PlayerData"]["StaminaData"]["staminaMax"] == 150.0)
    check("★ 未知键 someFutureKey 原样保留",
          out["BaseBuildingData"]["HologramData"].get("someFutureKey") == {"a": 1})
    check("★ 别名键没有被改成官方名（保持文件原样）",
          "disableColdAreaBuildingCheck" in out["BaseBuildingData"]["HologramData"]
          and "disableColdAreaPlacementCheck" not in out["BaseBuildingData"]["HologramData"])

    # 表外的键一律不写
    n = S.apply_values(out, {"NotAField.x": 1})
    check("★ 表外路径被忽略", n == 0)

    # 改别名键：应写回它原来用的名字
    S.apply_values(out, {"BaseBuildingData.HologramData.disableColdAreaPlacementCheck": False})
    check("别名键写回原键名",
          out["BaseBuildingData"]["HologramData"]["disableColdAreaBuildingCheck"] is False)

    # 新增字段（文件里没有的）写到官方名下
    S.apply_values(out, {"PlayerData.StaminaData.staminaMinCap": 3.0})
    check("已有字段可更新", out["PlayerData"]["StaminaData"]["staminaMinCap"] == 3.0)
    S.apply_values(out, {"MapData.displayNavInfo": True})
    check("★ 缺的中间层自动补出来", out.get("MapData", {}).get("displayNavInfo") is True)

    # 提示文字
    hint = S.hint_text(grp, fld, True)
    check("代码提示带完整 JSON 路径", '"BaseBuildingData.HologramData.disableColdAreaPlacementCheck"' in hint,
          hint)
    tip = S.tooltip(grp, fld)
    check("tooltip 带中文标签 + JSON 路径 + 别名说明",
          "关闭寒冷区检查" in tip and "BaseBuildingData.HologramData" in tip
          and "disableColdAreaBuildingCheck" in tip, tip[:80])

    bad, err = S.parse('{"GeneralData": {"disableBaseDamage": true,}}')
    check("坏 JSON 给中文错误", bad is None and "格式错误" in err, err)

    text = S.dumps(data)
    check("dumps 用 Tab 缩进且保留中文可回读", S.parse(text)[0] is not None and "\t" in text)


def test_equip(tmp: Path) -> None:
    print("\n[2] equip_ops · 一键建档 / 幂等 / 登记")
    mission = tmp / "mpmissions" / "dayzOffline.chernarusplus"
    (mission / "db").mkdir(parents=True)
    (mission / "db" / "types.xml").write_text("<types/>", encoding="utf-8")
    # 一份「有其它配置」的 cfggameplay.json：建档时不许把这些丢了
    gp = mission / "cfggameplay.json"
    gp.write_text(SAMPLE, encoding="utf-8")

    ok, report, rels = E.create(mission)
    check("一键创建成功", ok, report)
    check("建出 SpawnGear 目录", (mission / "SpawnGear").is_dir(), str(mission / "SpawnGear"))
    preset = mission / "SpawnGear" / "AllCharacter.json"
    check("写出模板 AllCharacter.json", preset.is_file())
    check("返回的登记列表含 SpawnGear/AllCharacter.json",
          rels == ["SpawnGear/AllCharacter.json"], str(rels))

    data, err = E.load(gp)
    check("cfggameplay.json 仍能解析", data is not None, err)
    reg = (data or {}).get("PlayerData", {}).get("spawnGearPresetFiles")
    check("★ 登记写在 PlayerData.spawnGearPresetFiles",
          isinstance(reg, list) and reg == ["SpawnGear/AllCharacter.json"], str(reg))
    check("★ 原有段落没被动过",
          (data or {}).get("WorldsData", {}).get("lightingConfig") == 0
          and (data or {}).get("VehicleData", {}).get("boatDecayMultiplier") == 1)
    check("写前留了 cfggameplay.json.bak", (mission / "cfggameplay.json.bak").is_file())

    first = gp.read_text(encoding="utf-8")
    ok2, report2, _ = E.create(mission)
    check("★ 重复创建不报错", ok2, report2)
    check("★ 重复创建不再写盘（内容不变）", gp.read_text(encoding="utf-8") == first)
    check("重复创建提示已登记过", "已登记过" in report2 or "已存在" in report2, report2)

    # 模板可再用：读回预设结构
    tpl, terr = E.load(preset)
    check("模板是合法预设", tpl is not None, terr)
    check("模板带 5 个插槽", len(E.slots(tpl or {})) == 5, str(len(E.slots(tpl or {}))))
    check("模板带 1 组随身物品", len(E.cargo(tpl or {})) == 1, str(len(E.cargo(tpl or {}))))
    check("模板 spawnWeight >= 1", E.preset_weight(tpl or {}) >= 1)

    # -- 插槽 / 物品的增删改 -----------------------------------------
    data2 = tpl or {}
    name_before = E.preset_name(data2)
    E.set_slot(data2, 0, item="AK101", children=["AK_Suppressor"])
    view = E.slots(data2)[0]
    check("改插槽物品 + 子物品", view.item == "AK101" and view.children == ["AK_Suppressor"],
          f"{view.item} / {view.children}")
    check("改插槽不影响预设名", E.preset_name(data2) == name_before)

    idx = E.add_slot(data2, "Headgear", "Ushanka")
    check("加插槽后数量 +1", len(E.slots(data2)) == 6, str(len(E.slots(data2))))
    check("新插槽中文标签可查", E.slots(data2)[idx].label == "头盔", E.slots(data2)[idx].label)
    check("删插槽成功", E.remove_slot(data2, idx) and len(E.slots(data2)) == 5)

    ci = E.add_cargo(data2, "弹药", ["Mag_STANAG_30Rnd"])
    check("加分组后数量 +1", len(E.cargo(data2)) == 2)
    E.set_cargo(data2, ci, items=E.split_items("A, B，C"), weight=3)
    check("分组物品按中英文逗号拆分", E.cargo(data2)[ci].simple == ["A", "B", "C"],
          str(E.cargo(data2)[ci].simple))
    check("分组权重写入", E.cargo(data2)[ci].weight == 3)

    # 未知字段保留：给插槽塞一个自定义键，再改别的字段
    data2["attachmentSlotItemSets"][0]["myExtra"] = {"keep": True}
    E.set_slot(data2, 0, children=[])
    check("★ 插槽里的未知键仍然保留",
          data2["attachmentSlotItemSets"][0].get("myExtra") == {"keep": True})

    text = E.dumps(data2)
    check("预设能序列化回 JSON", E.parse_text(text)[0] is not None)
    check("spawnWeight 下限被夹到 1", _min_weight_clamped(data2))

    # -- 异常输入 -----------------------------------------------------
    broken = mission / "SpawnGear" / "Broken.json"
    broken.write_text("{ this is not json ", encoding="utf-8")

    st = E.status(mission)
    check("状态：目录存在", st["dir_exists"])
    check("状态：列出 2 个预设文件", len(st["files"]) == 2, str(st["files"]))
    check("★ 状态标出未登记的 Broken.json", st["unregistered"] == ["Broken.json"],
          str(st["unregistered"]))

    # 坏掉的 cfggameplay.json：宁可不登记，也不能把原文件写坏
    good_text = gp.read_text(encoding="utf-8")
    gp.write_text('{"PlayerData": {', encoding="utf-8")
    before = gp.read_bytes()
    added, err = E.ensure_registration(mission, ["SpawnGear/Broken.json"])
    check("★ cfggameplay.json 坏掉时拒绝登记（不写盘）", bool(err) and gp.read_bytes() == before, err)
    check("拒绝时没有多写 .bak", not (mission / "cfggameplay.json.bak.bak").exists())
    gp.write_text(good_text, encoding="utf-8")

    miss = tmp / "nope"
    ok3, msg3, _ = E.create(miss)
    check("地图目录不存在时直接报错", not ok3 and "不存在" in msg3, msg3)

    check("状态查询回到干净状态", E.status(mission)["unregistered"] == ["Broken.json"])

    cfg = tmp / "serverDZ.cfg"
    cfg.write_text('enableCfgGameplayFile = 1;   // 使用json配置\n', encoding="utf-8")
    check("读到 enableCfgGameplayFile = 1", E.gameplay_enabled(cfg) is True)
    cfg.write_text('enableCfgGameplayFile = 0;\n', encoding="utf-8")
    check("读到 enableCfgGameplayFile = 0", E.gameplay_enabled(cfg) is False)
    check("读不到时返回 None", E.gameplay_enabled(tmp / "none.cfg") is None)

    # 空 cfggameplay.json 也能建档（只补最小骨架）
    mission2 = tmp / "m2"
    mission2.mkdir()
    ok4, msg4, _ = E.create(mission2)
    check("没有 cfggameplay.json 时也能建档", ok4, msg4)
    g2, _err = E.load(mission2 / "cfggameplay.json")
    check("新建的骨架只在 PlayerData 下登记",
          (g2 or {}).get("version") == E.DEFAULT_VERSION
          and (g2 or {}).get("PlayerData", {}).get("spawnGearPresetFiles")
          == ["SpawnGear/AllCharacter.json"], str(g2)[:120])


def _min_weight_clamped(data: dict) -> bool:
    E.set_preset_weight(data, 0)
    return E.preset_weight(data) == 1


def test_preset_files(tmp: Path) -> None:
    """多预设：文件名清洗 + 新建命名预设 + 重名拒绝 + 自动登记。"""
    print("\n[3] 源码级 · 新建命名预设（clean_name / create_preset）")
    mission = tmp / "mission"
    (mission / "SpawnGear").mkdir(parents=True, exist_ok=True)

    check("文件名去掉路径与非法字符",
          E.clean_name("../Bad/Name:1.json") == "BadName1.json",
          E.clean_name("../Bad/Name:1.json"))
    check("前导点被清掉（不会跳出目录）",
          E.clean_name("..\\evil.json") == "evil.json", E.clean_name("..\\evil.json"))
    check("自动补 .json 后缀", E.clean_name("Sniper") == "Sniper.json", E.clean_name("Sniper"))
    check("空名字被拒", E.clean_name("   ") == "" and E.clean_name("///") == "")
    check("保留原有 .json 不重复加",
          E.clean_name("A.json") == "A.json", E.clean_name("A.json"))

    ok, msg, path = E.create_preset(mission, "Sniper Set")
    check("新建预设成功", ok and path is not None, msg)
    target = mission / "SpawnGear" / "SniperSet.json"
    check("文件名按清洗规则落地", target.is_file(), str(target))
    data = json.loads(target.read_text(encoding="utf-8"))
    check("★ 预设 name 默认取文件名", data.get("name") == "SniperSet",
          str(data.get("name")))
    check("模板结构完整（插槽 + 随身物品）",
          len(data.get("attachmentSlotItemSets") or []) == 5
          and len(data.get("discreteUnsortedItemSets") or []) == 1)
    reg = json.loads((mission / "cfggameplay.json").read_text(
        encoding="utf-8"))["PlayerData"]["spawnGearPresetFiles"]
    check("★ 新建后自动登记到 spawnGearPresetFiles",
          reg == ["SpawnGear/SniperSet.json"], str(reg))

    ok2, msg2, _ = E.create_preset(mission, "SniperSet")
    check("★ 重名被拒绝，不覆盖", not ok2 and "已经存在" in msg2, msg2)
    check("重名时文件内容没被改",
          json.loads(target.read_text(encoding="utf-8"))["name"] == "SniperSet")

    ok3, _msg3, path3 = E.create_preset(mission, "Rifle")
    check("再建一份能成功", ok3 and path3 is not None)
    reg2 = json.loads((mission / "cfggameplay.json").read_text(
        encoding="utf-8"))["PlayerData"]["spawnGearPresetFiles"]
    check("★ 登记是追加而不是覆盖",
          reg2 == ["SpawnGear/SniperSet.json", "SpawnGear/Rifle.json"], str(reg2))

    bad_ok, bad_msg, _ = E.create_preset(mission, "   ")
    check("非法名字不写盘", not bad_ok and "不合法" in bad_msg, bad_msg)


def test_candidates() -> None:
    """候选物品（权重 / 耐久 / 数量 / 配件）与「中文解读」。"""
    print("\n[4] 源码级 · 候选物品与中文解读")
    data = E.template_data()
    slot_list = E.slots(data)
    check("模板有 5 个插槽", len(slot_list) == 5, str(len(slot_list)))
    check("★ 每个插槽都能取到候选（不再只看第一个）",
          all(len(x.candidates) == 1 for x in slot_list),
          str([len(x.candidates) for x in slot_list]))
    cand = slot_list[0].candidates[0]
    check("候选带权重 / 耐久 / 数量",
          cand.weight == 1 and cand.health == (1.0, 1.0) and cand.quantity == (1.0, 1.0),
          str(cand))
    check("摘要含三要素",
          "权重 1" in cand.summary and "耐久 100%" in cand.summary, cand.summary)

    first = slot_list[0].index
    idx = E.add_candidate(data, first, "AK101")
    check("加一件候选", idx == 1 and len(E.slots(data)[0].candidates) == 2)
    check("新候选默认权重 1 / 满耐久",
          E.slots(data)[0].candidates[1].weight == 1
          and E.slots(data)[0].candidates[1].health == (1.0, 1.0))
    check("加候选不影响原来那件",
          E.slots(data)[0].candidates[0].item == "HuntingJacket_Autumn")

    ok = E.set_candidate(data, first, 1, weight=5, health=(0.5, 0.8),
                         quantity=(0.0, 1.0), children=["Mag_AK101_30Rnd"])
    c = E.slots(data)[0].candidates[1]
    check("改候选的权重 / 耐久 / 数量 / 配件", ok)
    check("★ 属性写进 attributes.healthMin/Max（0~1）",
          c.weight == 5 and c.health == (0.5, 0.8) and c.quantity == (0.0, 1.0),
          str((c.weight, c.health, c.quantity)))
    check("配件写进 simpleChildrenTypes", c.children == ["Mag_AK101_30Rnd"])
    check("★ 没传的键不动（quickBarSlot 还是 -1）", c.quickbar == -1, str(c.quickbar))

    E.set_candidate(data, first, 1, health=(1.4, -0.2))
    c = E.slots(data)[0].candidates[1]
    check("★ 越界的耐久被夹到 0~1 且 min ≤ max", c.health == (0.0, 1.0), str(c.health))

    check("删候选", E.remove_candidate(data, first, 1))
    check("删完只剩 1 件", len(E.slots(data)[0].candidates) == 1)
    check("★ 删空后插槽标记为「不生成」",
          E.remove_candidate(data, first, 0) and E.slots(data)[0].empty)

    text = E.describe(E.template_data())
    check("★ 解读开头说清这份文件是什么", "出生装备预设" in text, text[:30])
    check("解读把 spawnWeight 翻成白话",
          "spawnWeight    = 1" in text and "抽签" in text)
    check("解读逐个列出插槽中文名",
          "上衣（Body）" in text and "背包（Back）" in text)
    check("解读列出随身物品与具体物品",
          "随身物品" in text and "Apple" in text)
    check("解读带上生效条件（enableCfgGameplayFile）",
          "enableCfgGameplayFile" in text)
    check("★ 空预设也能解读（不炸）",
          "没有配置任何身体插槽" in E.describe({}))
    check("坏输入不炸", "不是一个 JSON 对象" in E.describe([]))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="dayz_gp_"))
    try:
        test_schema()
        test_equip(tmp)
        test_preset_files(tmp)
        test_candidates()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = sum(1 for _, good, _ in RESULTS if good)
    print(f"\n结果：{ok}/{len(RESULTS)} 通过")
    for name, good, detail in RESULTS:
        if not good:
            print("  FAILED:", name, detail)
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
