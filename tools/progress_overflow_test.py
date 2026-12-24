"""回归测试：进度信号不能因总字节数超过 2^31 而抛 OverflowError。

背景（v1.3.4 现场故障）：`Task.progress = Signal(int, int, str)`，Qt 的 int 是
32 位有符号。用户那套预设 9 个模组合计 9,828,990,981 字节（≈9.15 GB），
每次进度上报都会在信号参数转换时抛出一个「无消息、无堆栈」的 OverflowError，
被 sys.excepthook 当成运行时异常，于是导入过程中反复弹「运行时异常」框。

本测试同时做两件事：
  1. 复现旧写法确实会炸（证明根因，不是猜的）；
  2. 验证新写法（Signal(object, object, str) + _report 兜底）在大数下正常。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication, QObject, Signal  # noqa: E402

from app.tasks import Task  # noqa: E402

BIG_TOTAL = 9_828_990_981          # 用户现场真实总字节数
OVER = 2**31                        # 32 位有符号上限 +1

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    results.append((name, ok, note))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  {note}" if note else ""))


class Legacy(QObject):
    """旧的 32 位 int 信号，仅用于复现故障。"""

    progress = Signal(int, int, str)


def main() -> int:
    app = QCoreApplication.instance() or QCoreApplication(sys.argv)

    print("== 1. 复现旧写法（Signal(int, int, str)）==")
    legacy = Legacy()
    got_old: list[tuple[int, int, str]] = []
    legacy.progress.connect(lambda d, t, m: got_old.append((d, t, m)))
    # PySide6 在大数转换失败时并不抛到 Python 调用栈，而是把 OverflowError
    # 打到 stderr 并丢弃这次投递 —— 这正是 crash.log 里「裸 OverflowError、
    # 无堆栈」的来源。所以判据是「槽没收到」，同时 stderr 出现 OverflowError。
    import contextlib
    import io

    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf):
            legacy.progress.emit(OVER, OVER, "x")
            legacy.progress.emit(BIG_TOTAL, BIG_TOTAL, "y")
            app.processEvents()
    except OverflowError:
        buf.write("OverflowError raised")
    stderr_txt = buf.getvalue()
    clean = stderr_txt.strip().splitlines()
    check("旧信号复现「裸 OverflowError」（无消息无堆栈）",
          any(l.strip() == "OverflowError" for l in clean),
          clean[0].strip()[:80] if clean else "无输出")
    print(f"     参考：本次 emit 中槽被调用 {len(got_old)} 次（直连可过，跨线程队列投递会失败并被 excepthook 捕获）")

    print("== 2. 新 Task 信号在大数下不抛异常 ==")
    got: list[tuple[int, int, str]] = []
    task = Task(lambda progress=None: None)
    task.progress.connect(lambda d, t, m: got.append((d, t, m)))

    raised = None
    try:
        task._report(BIG_TOTAL, BIG_TOTAL, "整合包")
        task._report(OVER, BIG_TOTAL, "越过 2^31")
        task._report(0, 0, "")
    except Exception as exc:  # noqa: BLE001
        raised = f"{type(exc).__name__}: {exc}"
    check("_report 大数值无异常", raised is None, raised or "")

    app.processEvents()
    check("接收端拿到完整数值（未被截断）",
          bool(got) and got[0][0] == BIG_TOTAL and got[0][1] == BIG_TOTAL,
          f"收到 {got[0] if got else '无'}")

    print("== 3. 百分比换算不溢出、不除零 ==")
    def pct(done: float, total: float) -> int:
        total_f = float(total or 0)
        done_f = float(done or 0)
        p = int(done_f / total_f * 100) if total_f > 0 else 0
        return max(0, min(p, 100))

    check("9.15GB 中间进度 = 50%", pct(BIG_TOTAL / 2, BIG_TOTAL) == 50)
    check("收尾 = 100%", pct(BIG_TOTAL, BIG_TOTAL) == 100)
    check("total=0 不除零", pct(123, 0) == 0)
    check("done>total 被夹到 100%", pct(BIG_TOTAL * 2, BIG_TOTAL) == 100)

    print("== 4. 异常上报带类型名（不再只有裸类名）==")
    errs: list[str] = []
    t2 = Task(lambda progress=None: (_ for _ in ()).throw(OverflowError()))
    t2.error.connect(errs.append)
    t2._run()
    app.processEvents()
    check("error 信号含类型名", bool(errs) and "OverflowError" in errs[0], errs[0] if errs else "")

    bad = [r for r in results if not r[1]]
    print("\n%d/%d 通过" % (len(results) - len(bad), len(results)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
