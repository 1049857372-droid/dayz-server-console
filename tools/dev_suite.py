#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DayZServerConsole v2 程序自检总入口（随源码走，唯一权威列表）。

用法（在 DayZServerConsole 目录下，或直接双击根目录的「一键自检.bat」）：
    python tools/dev_suite.py
    python tools/dev_suite.py --only logic_test.py,state_diff_test.py
    python tools/dev_suite.py --timeout 300

分工：
  - 本脚本  = 跑「程序逻辑」回归，全部用例都在本仓库 tools/ 内；
  - 环境探针 = A_A工作空间/DAYZ工具/environment_probe.py，只读体检服务器实体，
               不属于程序自检，需单独运行（DAYZ工具/一键体检.bat）。

新增自检脚本时，请把文件名加进下面的 DEFAULT_TESTS。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

DEFAULT_TESTS = [
    # —— v2 逻辑 / 界面 / 流程回归（tools/ 内现存测试）——
    "ce_events_test.py", "ce_ops_test.py", "ce_rounds_test.py", "ce_scan_test.py",
    "ce_swap_test.py", "cfg_visual_test.py", "core_v2_test.py", "dirs_presets_test.py",
    "gameplay_test.py", "globals_test.py", "links_test.py", "logs_clean_test.py",
    "mod_extract_test.py", "modcfg_exp_test.py", "progress_overflow_test.py",
    "spawn_test.py", "steam_detect_test.py", "vehicle_event_test.py", "vpp_page_test.py", "vpp_test.py",
    "snapshot_test.py", "exp_install_test.py", "animal_event_test.py", "zombie_event_test.py",
    "tray_test.py", "preset_detail_test.py", "mods_ui_test.py",
]


def main() -> int:
    ap = argparse.ArgumentParser(description="DayZServerConsole 全量自检")
    ap.add_argument("--only", default="", help="只跑指定脚本，逗号分隔")
    ap.add_argument("--timeout", type=int, default=180, help="单个脚本超时秒数")
    args = ap.parse_args()

    names = [x.strip() for x in args.only.split(",") if x.strip()] or DEFAULT_TESTS
    print(f"源码：{ROOT}")
    print(f"自检：{len(names)} 项（超时 {args.timeout}s/项）\n")

    rows: list[tuple[str, int, str]] = []
    for name in names:
        path = HERE / name
        if not path.is_file():
            rows.append((name, -2, "脚本不存在"))
            print(f"[SKIP ] {name:<28} 脚本不存在")
            continue
        try:
            p = subprocess.run(
                [sys.executable, str(path)], cwd=str(ROOT),
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=args.timeout,
            )
            out = (p.stdout or "") + (p.stderr or "")
            rc = p.returncode
        except subprocess.TimeoutExpired:
            rows.append((name, -1, f"超时 {args.timeout}s"))
            print(f"[TIME ] {name:<28} 超时")
            continue
        hits = [l.strip() for l in out.splitlines()
                if re.search(r"通过|结果：|合计|FAILED|Traceback|Error", l)]
        key = hits[-1] if hits else ""
        rows.append((name, rc, key[:110]))
        print(f"[{'OK   ' if rc == 0 else 'FAIL '}] {name:<28} rc={rc:<3} {key[:96]}")
        if rc != 0:
            for line in out.strip().splitlines()[-5:]:
                print("        | " + line[:150])

    ok = sum(1 for _n, rc, _k in rows if rc == 0)
    print(f"\n通过 {ok}/{len(rows)}")
    bad = [(n, rc, k) for n, rc, k in rows if rc != 0]
    if bad:
        print("未通过：")
        for n, rc, k in bad:
            print(f"  - {n} (rc={rc}) {k}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
