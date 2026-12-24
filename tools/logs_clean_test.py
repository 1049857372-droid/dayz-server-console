"""回归：日志管理三页签（客户端缓存 / 服务端日志 / 客户端日志）的收集、预演与清理。"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import log_tools  # noqa: E402

failures = []


def check(cond, msg):
    print(("[OK] " if cond else "[FAIL] ") + msg)
    if not cond:
        failures.append(msg)


tmp = Path(tempfile.mkdtemp(prefix="dzc_logclean_"))
client = tmp / "DayZ"


def mk(p: Path, text: str = "x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# 客户端目录样本
f_cache_ch = mk(client / "DataCache" / "cache.ch", "12345")
f_cache_deep = mk(client / "DataCache" / "sub" / "deep.log", "123")
f_cache_ch = mk(client / "cache" / "c.bin", "12")
f_kill = mk(client / "KillFeedClient.json", "{}")
f_mdmp = mk(client / "DayZ_x64_1.mdmp", "dump")
f_tmp = mk(client / "tmp_1.tmp", "t")
f_clog = mk(client / "crash_2026.log", "crashlog")
f_weblog = mk(client / "WebApiLog" / "WebApiLog_1.log", "weblog")
f_modlog = mk(client / "SomeMod" / "nested" / "mod.log", "modlog")
f_keep = mk(client / "Addons" / "keep.pak", "keep")

# 服务端 A_Profiles 样本
profiles = tmp / "A_Profiles"
f_slog = mk(profiles / "DayZServer_2026-12-18_01-00-00.log", "srvlog")
f_srpt = mk(profiles / "DayZServer_x64_2026-12-18.RPT", "srvrpt")
f_sadm = mk(profiles / "logs" / "admin.adm", "adm")
f_smdmp = mk(profiles / "crash" / "dump.mdmp", "mdmp")
f_skeep = mk(profiles / "keep.txt", "keep")

# 1) 收集范围互不重叠
cache_files = log_tools.collect_client_cache(client)
names_cache = {p.name for p in cache_files}
check(names_cache == {"cache.ch", "deep.log", "c.bin", "KillFeedClient.json",
                      "DayZ_x64_1.mdmp", "tmp_1.tmp"}, f"客户端缓存范围 ({sorted(names_cache)})")
client_logs = log_tools.collect_client_logs(client)
names_cl = {p.name for p in client_logs}
check(names_cl == {"crash_2026.log", "WebApiLog_1.log", "mod.log"},
      f"客户端日志范围（递归、跳过 DataCache/cache） ({sorted(names_cl)})")
check("deep.log" not in names_cl and "DayZ_x64_1.mdmp" not in names_cl,
      "客户端日志不含 DataCache 内文件与 mdmp（与缓存页互斥）")
server_logs = log_tools.collect_server_logs(profiles)
names_sv = {p.name for p in server_logs}
check(names_sv == {f_slog.name, f_srpt.name, "admin.adm", "dump.mdmp"},
      f"服务端日志范围（仅 A_Profiles 递归） ({sorted(names_sv)})")
check("keep.txt" not in names_sv and names_sv.isdisjoint(names_cl | names_cache),
      "三类范围互不重叠")

# 2) 预演：只列清单，不删除
rec = []
res = log_tools.clean(log_tools.KIND_CACHE, client, profiles, True, lambda l, t: rec.append((l, t)))
check(res[0] == 6 and res[2] == 0, f"预演匹配 6 个、删除 0 ({res})")
check(any("预演完成" in t for _l, t in rec), "预演输出预演完成汇总")
check(f_cache_ch.exists() and f_kill.exists(), "预演后文件仍在")

# 3) 实际清理客户端缓存：删文件、保留 DataCache 目录、不碰核心目录与日志
res = log_tools.clean(log_tools.KIND_CACHE, client, profiles, False, lambda l, t: None)
check(res[2] == 6, f"实际清理删除 6 个缓存文件 ({res})")
check((client / "DataCache").is_dir() and not f_cache_deep.exists(),
      "DataCache 目录保留、目录内文件已清")
check(f_clog.exists() and f_weblog.exists(), "客户端日志未被缓存清理误删")
check(f_keep.exists(), "Addons 等核心目录文件不动")

# 4) 清理客户端日志：跳过 DataCache；日志被删；缓存根不碰
rec = []
res = log_tools.clean(log_tools.KIND_CLIENT, client, profiles, False, lambda l, t: rec.append((l, t)))
check(res[2] == 3, f"客户端日志删除 3 个 ({res})")
check(not f_clog.exists() and not f_weblog.exists() and not f_modlog.exists(), "客户端日志全部删除")
check(f_kill.exists() is False and f_keep.exists(), "客户端日志清理不动核心文件")

# 5) 清理服务端日志：只删 A_Profiles 内日志
res = log_tools.clean(log_tools.KIND_SERVER, client, profiles, False, lambda l, t: None)
check(res[2] == 4, f"服务端日志删除 4 个 ({res})")
check(not f_slog.exists() and not f_sadm.exists() and not f_smdmp.exists(), "A_Profiles 日志已清")
check(f_skeep.exists(), "A_Profiles 非日志文件保留")

# 6) 目录不存在不报错
rec = []
res = log_tools.clean(log_tools.KIND_SERVER, client, tmp / "missing", False, lambda l, t: rec.append((l, t)))
check(res == (0, 0, 0, 0) and any(l == "warn" for l, _ in rec), "目录不存在给出警告且不崩溃")

# 7) UI：三页签构造 + 预演流程（线程 Task）
os.environ["LOCALAPPDATA"] = str(tmp)  # local_dayz_dir() -> tmp/DayZ
from PySide6.QtWidgets import QApplication  # noqa: E402
from app import window_v2  # noqa: E402

app = QApplication([])
logs = []
lp = window_v2.LogsPage(lambda t, lvl="info": logs.append((t, lvl)))
lp.bind(types.SimpleNamespace(profiles_dir=profiles))
labels = [lp.tab_buttons[k].text() for k in lp.KINDS]
check(labels == ["客户端缓存", "服务端日志", "客户端日志"], f"页签标签 ({labels})")
lp._switch("client")
check(lp.stack.currentIndex() == 2 and lp.tab_buttons["client"].isChecked(),
      "切换客户端日志页签")
# 造一个待清理的客户端日志，勾选预演后点开始清理
f_ui = mk(tmp / "DayZ" / "script_1.log", "ui")
lp.views["client"]["dry"].setChecked(True)
lp._start("client")
for _ in range(100):
    app.processEvents()
    if not lp._running["client"]:
        break
    time.sleep(0.03)
text = lp.views["client"]["out"].toPlainText()
check("预演完成" in text and "未删除" in text, "UI 预演输出汇总")
check(f_ui.exists(), "UI 预演不删除文件")
# 预演运行结束后按钮恢复
check(lp.views["client"]["btn"].isEnabled(), "运行结束后按钮恢复可用")

# 8) 主界面日志页绑定
win = window_v2.LogsPage(lambda t, lvl="info": None)
win.bind(types.SimpleNamespace(profiles_dir=profiles))
check("A_Profiles" in win.views["server"]["scope"].text(), "服务端日志页显示 A_Profiles 路径")

if failures:
    print("LOG CLEAN TESTS FAILED:")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("LOG CLEAN TESTS PASSED")
