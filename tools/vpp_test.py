"""VPP 管理（vpp_doc.py）的纯逻辑自检，不需要 Qt。

覆盖：
  1. credentials.txt：首行凭证识别（摘要 / 明文 / 空 / 缺文件）、明文写入、
     保留 VPP 自带注释行与原换行符、`.bak` 备份、超长与空密码拒绝；
  2. SuperAdmins.txt：读取去空去重、每行一个写回、非法 ID（短号 / 群组号）拒绝、
     保存时先去重；
  3. save_all：密码留空 = 不动凭证文件、ID 清空 = 拒绝（不产生半吊子写入）、
     没有 Permissions 目录直接报错。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import vpp_doc as V  # noqa: E402

results: list[tuple[str, bool, str]] = []

HASH = "8667C3EC6A3E9BC25B2B8461C8962C8F788458CCB24676449A884A7F9B7A9580"
COMMENT = "//**In case of lost password**, write a new password on the very FIRST line."
STEAM_A = "76561198137864659"
STEAM_B = "76561198000000001"


def check(name: str, ok: bool, note: str = "") -> None:
    results.append((name, ok, note))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"  {note}" if note else ""))


def make_vpp(base: Path, cred: bytes | None, admins: bytes | None) -> Path:
    root = base / "VPPAdminTools"
    perm = root / V.PERMISSIONS / V.ADMIN_DIR
    perm.mkdir(parents=True)
    if cred is not None:
        (root / V.PERMISSIONS / V.CRED_NAME).write_bytes(cred)
    if admins is not None:
        (perm / V.ADMIN_NAME).write_bytes(admins)
    return root


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="vpp_test_"))

    print("\n[1] credentials.txt 读取")
    root = make_vpp(base / "a", (HASH + "\r\n" + COMMENT).encode(), (STEAM_A).encode())
    cred = V.cred_path(root)
    state, value = V.credential_state(cred)
    check("64 位十六进制识别为摘要", state == V.STATE_HASH, state)
    check("摘要值原样返回", value == HASH, value)
    check("缺文件 → missing", V.credential_state(base / "none.txt")[0] == V.STATE_MISSING)

    plain_root = make_vpp(base / "plain", b"MySecret\r\n" + COMMENT.encode(), b"")
    check("明文凭证识别为 plain",
          V.credential_state(V.cred_path(plain_root))[0] == V.STATE_PLAIN)
    empty_root = make_vpp(base / "empty", b"\r\n//only comment\r\n", b"")
    check("只有注释 → empty", V.credential_state(V.cred_path(empty_root))[0] == V.STATE_EMPTY)

    print("\n[2] 写密码")
    good, msg = V.write_credential(cred, "NewPass2026")
    raw = cred.read_bytes()
    check("写入成功", good, msg)
    check("★ 明文写在第一行", raw.splitlines()[0] == b"NewPass2026", str(raw[:24]))
    check("★ VPP 自带注释行保留", b"lost password" in raw, str(raw))
    check("★ 沿用原文件的 CRLF", b"\r\n" in raw)
    check("写前留 .bak", (cred.parent / (V.CRED_NAME + ".bak")).is_file())

    alt = make_vpp(base / "lf", b"Old\r\n", b"")
    alt_cred = V.cred_path(alt)
    (alt / V.PERMISSIONS / V.CRED_NAME).write_bytes(b"Old\n//c\n")
    V.write_credential(alt_cred, "Pw123456")
    check("原文件是 LF 就用 LF", b"\r\n" not in alt_cred.read_bytes(), str(alt_cred.read_bytes()))

    fresh = make_vpp(base / "fresh", None, None)
    good, _ = V.write_credential(V.cred_path(fresh), "BrandNew")
    check("文件不存在时能新建并补注释",
          good and b"//**In case of lost password**" in V.cred_path(fresh).read_bytes())

    check("空密码拒绝", not V.write_credential(cred, "   ")[0])
    check("超 32 字符拒绝", not V.write_credential(cred, "x" * 33)[0])
    check("刚好 32 字符可以", V.write_credential(cred, "y" * 32)[0])
    check("换行拒绝", not V.write_credential(cred, "a\nb")[0])

    print("\n[3] SuperAdmins.txt")
    adm = V.admin_path(root)
    V.write_admins(adm, [STEAM_A])
    check("单个 ID 写回", V.read_admins(adm) == [STEAM_A], str(V.read_admins(adm)))
    good, msg = V.write_admins(adm, [STEAM_A, STEAM_B])
    check("多个 ID 每行一个", good and adm.read_bytes().count(b"\n") >= 2, msg)
    check("读回两个", V.read_admins(adm) == [STEAM_A, STEAM_B], str(V.read_admins(adm)))
    V.write_admins(adm, [STEAM_A, STEAM_A, STEAM_B])
    check("★ 保存时去重", V.read_admins(adm) == [STEAM_A, STEAM_B], str(V.read_admins(adm)))
    check("短号拒绝", not V.write_admins(adm, ["12345"])[0])
    check("★ 群组 ID 拒绝（1035827914…）",
          not V.write_admins(adm, ["103582791429521412"])[0])
    check("17 位但前缀不对拒绝", not V.write_admins(adm, ["12345678901234567"])[0])
    V.write_admins(adm, [STEAM_B, STEAM_A])
    check("顺序按传入顺序", V.read_admins(adm) == [STEAM_B, STEAM_A], str(V.read_admins(adm)))
    adm.write_bytes(b"\r\n" + STEAM_A.encode() + b"\r\n\r\n")
    check("读文件时忽略空行", V.read_admins(adm) == [STEAM_A], str(V.read_admins(adm)))

    print("\n[4] save_all 组合")
    root2 = make_vpp(base / "combo", (HASH + "\r\n" + COMMENT).encode(), (STEAM_A).encode())
    cred2, adm2 = V.cred_path(root2), V.admin_path(root2)
    before = cred2.read_bytes()
    ok, msg = V.save_all(root2, "", STEAM_B)
    check("密码留空 → 凭证文件原样不动", cred2.read_bytes() == before, str(cred2.read_bytes()[:16]))
    check("密码留空仍算成功", ok, msg)
    check("ID 换成了新的", V.read_admins(adm2) == [STEAM_B], str(V.read_admins(adm2)))

    ok, msg = V.save_all(root2, "Pw2026", "")
    check("★ 清空 ID 被拒绝", not ok and "不能为空" in msg, msg)
    check("★ 拒绝时凭证文件没被提前改写", cred2.read_bytes() == before)
    check("★ 拒绝时 ID 文件仍保留", V.read_admins(adm2) == [STEAM_B], str(V.read_admins(adm2)))

    ok, msg = V.save_all(base / "nodir", "Pw2026", STEAM_A)
    check("没有 Permissions 目录直接报错", not ok and "Permissions" in msg, msg)

    ok, msg = V.save_all(root2, "Pw2026", f"{STEAM_A}\n{STEAM_B}")
    check("密码 + 多个 ID 一起写", ok, msg)
    check("凭证已更新", V.credential_state(cred2)[0] == V.STATE_PLAIN)
    check("两个 ID 都写进去", V.read_admins(adm2) == [STEAM_A, STEAM_B], str(V.read_admins(adm2)))

    print("\n[5] 兼容真实样本")
    real = Path(r"E:/game/dayz/DayZServerStart/A_A配置文件/A_Profiles/VPPAdminTools")
    if (real / V.PERMISSIONS).is_dir():
        st, val = V.credential_state(V.cred_path(real))
        check("本机真实 credentials.txt 能识别", st in (V.STATE_HASH, V.STATE_PLAIN), st)
        ids = V.read_admins(V.admin_path(real))
        check("本机真实 SuperAdmins.txt 能读出 ID",
              bool(ids) and all(V.valid_steam_id(x) for x in ids), str(ids))
    else:
        print("  (跳过：本机没有 A_Profiles/VPPAdminTools)")

    shutil.rmtree(base, ignore_errors=True)
    passed = sum(1 for _n, ok, _note in results if ok)
    print(f"\n合计：{passed}/{len(results)} 通过")
    for name, ok, note in results:
        if not ok:
            print(f"  FAILED: {name}  {note}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
