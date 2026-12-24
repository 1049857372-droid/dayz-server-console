"""地图配置 →「globals 编辑」自测：db/globals.xml 中文可视化 + 无损写回 + 保存/备份。

只读项目自带样例 ``DAYZ_start/.../db/globals.xml``，所有写操作都在临时目录的副本上进行。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QDoubleSpinBox, QLineEdit, QSpinBox,
)

from app import globals_schema as GS  # noqa: E402
from app import theme_v2 as T  # noqa: E402
from app.map_cfg_page import MapCfgPage  # noqa: E402

_WORK_XML = ROOT / "DAYZ_start" / "mpmissions" / "dayzOffline.chernarusplus" / "db" / "globals.xml"
_FIXTURE_XML = ROOT / "tools" / "_fixtures" / "dayzOffline.chernarusplus" / "db" / "globals.xml"
SRC_XML = _WORK_XML if _WORK_XML.is_file() else _FIXTURE_XML

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  ({detail})" if detail else ""))


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(T.build_qss())

    orig_xml = SRC_XML.read_text(encoding="utf-8")

    # ---------------- 1) 纯数据层：30 字段 / 分组 / 无损往返 ----------------
    print("== 1) globals_schema 数据层 ==")
    check("原版 30 个变量都有中文规格", len(GS.SPECS) == 30 and len(GS.SPEC_BY_NAME) == 30,
          f"{len(GS.SPECS)}")
    check("分组共 6 组且每组都有字段",
          len(GS.GROUP_ORDER) == 6 and
          all(any(s.group == g for s in GS.SPECS) for g in GS.GROUP_ORDER)
          and all(s.group in GS.GROUP_ORDER for s in GS.SPECS))
    check("每个变量都有中文名 / 说明 / 默认值",
          all(s.label and s.desc and s.default is not None for s in GS.SPECS))

    doc, err = GS.parse(orig_xml)
    check("解析样例 globals.xml：30 条全部识别、无未知",
          doc is not None and not err and len(doc.items) == 30
          and all(it.known for it in doc.items),
          f"err={err} n={len(doc.items) if doc else 0}")
    check("解析初始无改动、文本与原文一致",
          doc is not None and not doc.changed_names() and doc.text() == orig_xml.replace("\r\n", "\n"))

    assert doc is not None
    it = doc.get("ZombieMaxCount")
    assert it is not None and it.spec is not None
    check("字段类型：ZombieMaxCount=整数 / LootDamageMax=小数 / FoodDecay=开关",
          it.spec.kind == GS.KIND_INT and GS.SPEC_BY_NAME["LootDamageMax"].kind == GS.KIND_FLOAT
          and GS.SPEC_BY_NAME["FoodDecay"].kind == GS.KIND_BOOL
          and it.type_id == 0 and GS.SPEC_BY_NAME["LootDamageMax"].type_id == 1)
    doc.set_value(it, "777")
    lines = doc.text().split("\n")
    diff = [i for i, (a, b) in enumerate(zip(orig_xml.split("\n"), lines)) if a != b]
    check("改一个值只动它自己那一行的 value",
          len(diff) == 1 and lines[diff[0]] == '    <var name="ZombieMaxCount" type="0" value="777"/>',
          f"diff={diff} -> {lines[diff[0]] if diff else ''}")
    check("改动列表与 is_changed", doc.changed_names() == ["ZombieMaxCount"] and it.is_changed)
    doc.set_value(it, it.orig_value)
    check("改回原值 → 整份文本逐字节还原", doc.text() == orig_xml and not doc.changed_names())

    bad, berr = GS.parse("<variables><foo/></variables>")
    check("没有 <var> 时报错而不是崩", bad is None and bool(berr), berr)

    fl = GS.SPEC_BY_NAME["LootDamageMax"]
    check("浮点值写法：0.5→0.5 / 0→0.0 / 1→1.0",
          GS.value_to_text(fl, 0.5) == "0.5" and GS.value_to_text(fl, 0.0) == "0.0"
          and GS.value_to_text(fl, 1.0) == "1.0",
          f"{GS.value_to_text(fl, 0.5)} {GS.value_to_text(fl, 0.0)} {GS.value_to_text(fl, 1.0)}")

    # ---------------- 2) 地图配置页接入 ----------------
    print("== 2) 地图配置页：功能列表 / 文档模式 / 可视化 ==")
    fx = Path(tempfile.mkdtemp(prefix="dayz_globals_test_"))
    try:
        server = fx / "server"
        mp_root = server / "mpmissions"
        mission = mp_root / "dayzOffline.chernarusplus"
        db = mission / "db"
        db.mkdir(parents=True)
        target = db / "globals.xml"
        target.write_text(orig_xml, encoding="utf-8")
        (server / "serverDZ.cfg").write_text(
            'class Missions\n{\n    class DayZ\n    {\n'
            '        template = "dayzOffline.chernarusplus";\n    };\n};\n',
            encoding="utf-8")
        ws = SimpleNamespace(
            profiles_dir=server / "A_Profiles", missions_dir=mp_root,
            server_root=server, cfg_path=server / "serverDZ.cfg",
            mods_dir=server / "A_Mods",
        )
        win = SimpleNamespace(ws=ws, settings=None, data_dir=fx / "data",
                              log=lambda *a, **k: None)
        page = MapCfgPage(win)
        page.resize(1240, 880)
        page.bind(ws)
        page.show()
        app.processEvents()
        inner = page.inner
        gp = inner.globals_page

        names = [inner.list.item(i).text() for i in range(inner.list.count())]
        check("功能列表：安装经济核心文件 / types 编辑 / globals 编辑 / 载具事件 / 动物事件 / 丧尸事件 / EXP 安装",
              names == ["安装经济核心文件", "▸ types 编辑", "globals 编辑", "载具事件", "动物事件", "丧尸事件", "EXP 安装"], str(names))

        row = names.index("globals 编辑")
        inner.list.setCurrentRow(row)
        app.processEvents()
        check("选中 globals 编辑 → 默认文档模式显示 db/globals.xml 原文",
              inner._feature_name() == "globals 编辑"
              and inner._doc_path == target
              and inner.stack.currentWidget() is inner.editor
              and inner.editor.toPlainText() == orig_xml.replace("\r\n", "\n")
              and "globals 编辑 · db/globals.xml" in inner.p_detail.hint_label.text(),
              f"feature={inner._feature_name()} path={inner._doc_path} "
              f"hint={inner.p_detail.hint_label.text()}")
        check("globals 编辑：可视化按钮可用，自定义装备/示例参考不出现",
              inner.modes.buttons[1].isEnabled()
              and not inner.modes.buttons[1].toolTip()
              and inner.modes.buttons[2].isHidden()
              and inner.modes.buttons[3].isHidden())
        check("初始未修改、保存按钮禁用",
              not inner._needs_save() and not inner.btn_save.isEnabled()
              and "未修改" in inner.doc_state.text(), inner.doc_state.text())

        inner.modes.set_current(1)
        app.processEvents()
        check("切到可视化 → 显示 GlobalsPage 并绑定 30 个控件",
              inner.stack.currentWidget() is gp and gp.is_bound()
              and len(gp._widgets) == 30,
              f"stack={inner.stack.currentWidget().__class__.__name__} n={len(gp._widgets)}")
        check("头部统计：db/globals.xml + 30 项 · 未修改",
              gp.head_key.text() == "db/globals.xml" and gp.head_val.text() == "30 项 · 未修改",
              f"{gp.head_key.text()} | {gp.head_val.text()}")

        w_z = gp._widgets["ZombieMaxCount"]
        w_d = gp._widgets["LootDamageMax"]
        w_f = gp._widgets["FoodDecay"]
        w_p = gp._widgets["InitialSpawn"]
        w_u = gp._widgets["LootProxyPlacement"]
        check("控件类型正确：整数→SpinBox / 小数→DoubleSpinBox / 开关→CheckBox",
              isinstance(w_z, QSpinBox) and w_z.value() == 1000
              and isinstance(w_d, QDoubleSpinBox) and abs(w_d.value() - 0.82) < 1e-9
              and isinstance(w_f, QCheckBox) and w_f.isChecked() and w_f.text() == "开启"
              and isinstance(w_u, QCheckBox) and w_u.isChecked()
              and isinstance(w_p, QSpinBox) and w_p.maximum() == 100,
              f"{type(w_z).__name__} {w_z.value()} {w_d.value()} {w_f.isChecked()}")

        # 列表排布：每项一行（glRow），同宽同 x 自上而下；控件统一靠右对齐
        from PySide6.QtCore import QPoint
        row_list = []
        for w in gp._widgets.values():
            p = w
            while p is not None and p.objectName() != "glRow":
                p = p.parentWidget()
            row_list.append((p, w))
        row_geos = [(r.mapTo(gp.body, QPoint(0, 0)).x(), r.mapTo(gp.body, QPoint(0, 0)).y(), r.width())
                    if r is not None else None for r, _ in row_list]
        ys = [g[1] for g in row_geos if g is not None]
        right_ok = all(
            r is not None
            and w.mapTo(r, QPoint(w.width() - 1, 0)).x() >= int(r.width() * 0.6)
            for r, w in row_list)
        check("列表排布：30 项各占一行、同 x 同宽、自上而下依次排列、控件靠右",
              len(row_geos) == 30 and all(g is not None for g in row_geos)
              and len({g[0] for g in row_geos}) == 1
              and len({g[2] for g in row_geos}) == 1
              and all(b > a for a, b in zip(ys, ys[1:]))
              and right_ok,
              f"n={len(ys)} xs={len({g[0] for g in row_geos if g})} "
              f"ws={len({g[2] for g in row_geos if g})} right={right_ok}")

        # 滚轮保护：未点击的数值框滚轮只滚页面、不改值
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        bar = gp.scroll.verticalScrollBar()
        bar.setValue(0)
        app.processEvents()
        before_w = w_z.value()
        ev_w = QWheelEvent(QPointF(5, 5), QPointF(w_z.mapToGlobal(QPoint(5, 5))),
                           QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(w_z, ev_w)
        app.processEvents()
        check("未点击时滚轮只滚页面、不改数值（滚轮保护生效）",
              w_z.value() == before_w and bar.value() > 0,
              f"v={w_z.value()} bar={bar.value()}")
        bar.setValue(0)
        app.processEvents()

        # 改整数
        w_z.setValue(800)
        app.processEvents()
        check("改 ZombieMaxCount → 编辑器同步新值、标已修改、保存可用",
              inner.editor.toPlainText().count('name="ZombieMaxCount" type="0" value="800"') == 1
              and inner._needs_save() and inner.btn_save.isEnabled()
              and "已改 1 项" in gp.head_val.text()
              and "已修改" in inner.doc_state.text(),
              f"{gp.head_val.text()} / {inner.doc_state.text()}")
        cell = gp._cells["ZombieMaxCount"]
        check("改动字段标出原值（原 1000）", not cell["orig"].isHidden()
              and cell["orig"].text() == "原 1000", cell["orig"].text())
        # 只改一行
        ed_lines = inner.editor.toPlainText().split("\n")
        diff = [i for i, (a, b) in enumerate(zip(orig_xml.split("\n"), ed_lines)) if a != b]
        check("同步后的文本只有那一行不同", len(diff) == 1, str(diff))

        # 改小数、改完再改回原值
        w_d.setValue(0.5)
        app.processEvents()
        check("改 LootDamageMax → value=\"0.5\"",
              'name="LootDamageMax" type="1" value="0.5"' in inner.editor.toPlainText()
              and "已改 2 项" in gp.head_val.text())
        w_d.setValue(0.82)
        app.processEvents()
        check("小数改回原值 → 恢复原写法且不再算改动",
              'name="LootDamageMax" type="1" value="0.82"' in inner.editor.toPlainText()
              and "已改 1 项" in gp.head_val.text())

        # 开关
        w_f.setChecked(False)
        app.processEvents()
        check("关闭 FoodDecay → value=\"0\"、文字变关闭",
              'name="FoodDecay" type="0" value="0"' in inner.editor.toPlainText()
              and w_f.text() == "关闭")
        w_f.setChecked(True)
        app.processEvents()
        check("打开 FoodDecay → value=\"1\"、文字变开启",
              'name="FoodDecay" type="0" value="1"' in inner.editor.toPlainText()
              and w_f.text() == "开启")

        # 全部改回 → 文本 == 原文、未修改
        w_z.setValue(1000)
        app.processEvents()
        check("全部改回原值 → 编辑器文本逐字节等于原文、回到未修改",
              inner.editor.toPlainText() == orig_xml.replace("\r\n", "\n")
              and not inner._needs_save() and not inner.btn_save.isEnabled()
              and "未修改" in gp.head_val.text(),
              gp.head_val.text())

        # 再改一次并保存
        w_z.setValue(750)
        app.processEvents()
        ok, msg = inner.save_document()
        app.processEvents()
        saved = target.read_text(encoding="utf-8")
        bak = target.with_name(target.name + ".bak")
        check("保存写盘成功 + 留 .bak + 只有 ZombieMaxCount 变了",
              ok and 'name="ZombieMaxCount" type="0" value="750"' in saved
              and saved.count("\n") == orig_xml.count("\n")
              and sum(1 for a, b in zip(orig_xml.split("\n"), saved.split("\n")) if a != b) == 1
              and bak.is_file() and bak.read_text(encoding="utf-8") == orig_xml,
              f"ok={ok} msg={msg}")
        check("保存后状态回到未修改、保存按钮禁用、原值标签复位",
              not inner._needs_save() and not inner.btn_save.isEnabled()
              and "已保存" in inner.doc_state.text()
              and gp.head_val.text() == "30 项 · 未修改"
              and gp._cells["ZombieMaxCount"]["orig"].isHidden(),
              f"{inner.doc_state.text()} / {gp.head_val.text()}")

        # 保存后切回文档再回可视化：控件保留当前值（不重建）
        inner.modes.set_current(0)
        app.processEvents()
        check("切回文档模式：编辑器显示刚保存的 750",
              inner.stack.currentWidget() is inner.editor
              and 'name="ZombieMaxCount" type="0" value="750"' in inner.editor.toPlainText())
        inner.modes.set_current(1)
        app.processEvents()
        check("再切回可视化：同一文档不重建、值仍是 750",
              inner.stack.currentWidget() is gp
              and gp._widgets["ZombieMaxCount"].value() == 750)

        # 模组自定义（未知）变量：放到「其他变量」组里可编辑
        custom = orig_xml.replace(
            "</variables>",
            '    <var name="MyModCustomVar" type="0" value="7"/>\n</variables>')
        target.write_text(custom, encoding="utf-8")
        inner._load_document()
        app.processEvents()
        check("含模组变量时 30 个已知 + 1 个未知都能显示",
              len(gp._widgets) == 31 and isinstance(gp._widgets.get("MyModCustomVar"), QLineEdit)
              and gp._widgets["MyModCustomVar"].text() == "7",
              f"n={len(gp._widgets)}")
        u_edit = gp._widgets["MyModCustomVar"]
        u_edit.setText("9")
        u_edit.textEdited.emit("9")
        app.processEvents()
        check("改模组变量只动它那一行",
              'name="MyModCustomVar" type="0" value="9"' in inner.editor.toPlainText()
              and inner.editor.toPlainText().count("\n") == custom.count("\n")
              and all(a == b for a, b in zip(orig_xml.split("\n"),
                                             [ln for ln in inner.editor.toPlainText().split("\n")
                                              if "MyModCustomVar" not in ln])))

        # 文件缺失时的占位
        target.unlink()
        inner._load_document()
        app.processEvents()
        check("globals.xml 缺失时文档/可视化都给说明、不保存",
              inner.stack.currentWidget() is inner.vis_empty
              and "globals.xml" in inner.vis_empty.title.text()
              and not inner.btn_save.isEnabled(),
              f"{inner.stack.currentWidget().__class__.__name__} / {inner.vis_empty.title.text()}")

        # 坏文件：解析报错显示 WARN 文本
        target.write_text("<variables><oops></variables>", encoding="utf-8")
        inner._load_document()
        app.processEvents()
        check("坏文件：可视化给出解析失败提示（不崩）",
              inner.stack.currentWidget() is gp and not gp.is_bound()
              and "解析失败" in gp.head_val.text(), gp.head_val.text())
    finally:
        shutil.rmtree(fx, ignore_errors=True)

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
    for name, _ok, detail in failed:
        print("  FAIL:", name, "|", detail)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
