"""VPPAdminTools 管理员凭证的读写（纯逻辑，不依赖 Qt）。

两个文件都在 ``<profiles>/VPPAdminTools/Permissions/`` 下：

- ``credentials.txt``：**第一行**就是管理员密码。VPP 自己的文件里写着
  "write a new password (32 Characters Maximum) on the very FIRST line"，
  所以这里按官方说明写**明文**，由服务器启动时自行转成摘要；下面那行
  ``//`` 开头的说明是 VPP 自带的注释，保存时必须原样留着。
  现有文件里常见的是 64 位十六进制（VPP 已哈希过的形态），这种情况**只读不回显**，
  密码框留空 = 不修改，绝不把摘要行清掉。
- ``SuperAdmins/SuperAdmins.txt``：**每行一个 Steam64 ID**。个人账号的
  Steam64 都是 17 位、以 ``7656119`` 开头（``76561197960265728 + accountid``），
  组 ID 是 ``1035827914…``，不能填进这里。

写入一律：先留同名 ``.bak``、保留原换行符、UTF-8（无 BOM，与原文件一致）。
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

PERMISSIONS = "Permissions"
CRED_NAME = "credentials.txt"
ADMIN_DIR = "SuperAdmins"
ADMIN_NAME = "SuperAdmins.txt"

MAX_PASSWORD = 32

# VPP 文件自带的说明行（新建 credentials.txt 时补上，保持与原版一致）
CRED_COMMENT = (
    "//**In case of lost password**, delete the content of THIS file you are "
    "reading, write a new password (32 Characters Maximum) on the very FIRST "
    "line, save file, restart DayZ Server."
)

# 个人账号 Steam64：7656119 + 10 位数字
STEAM_ID_RE = re.compile(r"7656119\d{10}")
_HEX64_RE = re.compile(r"[0-9a-fA-F]{64}")

STATE_MISSING = "missing"      # 文件不存在
STATE_EMPTY = "empty"          # 文件在，但没有任何内容行
STATE_HASH = "hash"            # 已设置，存的是 64 位摘要（无法回显明文）
STATE_PLAIN = "plain"          # 已设置，存的是明文
STATE_UNREADABLE = "unreadable"

STATE_CN = {
    STATE_MISSING: "文件尚未生成（服务器首次启动后由 VPP 创建）",
    STATE_EMPTY: "已存在但内容为空",
    STATE_HASH: "已设置（SHA256 摘要，无法回显）",
    STATE_PLAIN: "已设置（明文）",
    STATE_UNREADABLE: "无法读取",
}


def cred_path(root: Path) -> Path:
    return Path(root) / PERMISSIONS / CRED_NAME


def admin_path(root: Path) -> Path:
    return Path(root) / PERMISSIONS / ADMIN_DIR / ADMIN_NAME


def _newline(raw: bytes) -> str:
    """沿用原文件的换行符；文件里一行都没有时按 Windows 习惯写 CRLF。"""
    if b"\r\n" in raw:
        return "\r\n"
    if b"\n" in raw:
        return "\n"
    return "\r\n"


def _read(path: Path) -> tuple[bytes, str]:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", "ignore")
    return raw, text


def credential_state(path: Path) -> tuple[str, str]:
    """读凭证文件 → (状态, 首行内容)。摘要形态只返回摘要，明文也照实返回。"""
    path = Path(path)
    if not path.is_file():
        return STATE_MISSING, ""
    try:
        _raw, text = _read(path)
    except OSError:
        return STATE_UNREADABLE, ""
    first = ""
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        first = s
        break
    if not first:
        return STATE_EMPTY, ""
    if _HEX64_RE.fullmatch(first):
        return STATE_HASH, first
    return STATE_PLAIN, first


def valid_steam_id(value: str) -> bool:
    """是否是可填进 SuperAdmins 的个人账号 Steam64。"""
    return bool(STEAM_ID_RE.fullmatch(str(value or "").strip()))


def read_admins(path: Path) -> list[str]:
    """读 SuperAdmins.txt → 去空行、去重（保持原顺序）。"""
    path = Path(path)
    if not path.is_file():
        return []
    try:
        _raw, text = _read(path)
    except OSError:
        return []
    out: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s and s not in out:
            out.append(s)
    return out


def split_ids(text: str) -> list[str]:
    """把输入框的多行文本切成 ID 列表（去空、去重、保持顺序）。"""
    out: list[str] = []
    for line in str(text or "").splitlines():
        s = line.strip()
        if s and s not in out:
            out.append(s)
    return out


def bad_ids(ids: list[str]) -> list[str]:
    return [x for x in ids if not valid_steam_id(x)]


def _backup(path: Path) -> str:
    if not path.is_file():
        return ""
    bak = path.with_name(path.name + ".bak")
    try:
        shutil.copy2(path, bak)
    except OSError:
        return ""
    return str(bak)


def write_credential(path: Path, password: str) -> tuple[bool, str]:
    """把密码写到凭证文件第一行（明文），保留 VPP 的注释行与原换行符。"""
    path = Path(path)
    pw = str(password or "").strip()
    if not pw:
        return False, "密码为空，未修改"
    if len(pw) > MAX_PASSWORD:
        return False, f"密码最多 {MAX_PASSWORD} 个字符（当前 {len(pw)} 个）"
    if any(ch in pw for ch in "\r\n"):
        return False, "密码不能换行"

    raw = b""
    comments: list[str] = []
    nl = "\r\n"
    if path.is_file():
        try:
            raw, text = _read(path)
        except OSError as exc:
            return False, f"读取失败：{exc}"
        nl = _newline(raw)
        comments = [ln.strip() for ln in text.splitlines()
                    if ln.strip().startswith("//")]
    if not comments:
        comments = [CRED_COMMENT]

    body = [pw, *comments]
    payload = (nl.join(body) + nl).encode("utf-8")
    bak = _backup(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    except OSError as exc:
        return False, f"写入失败：{exc}"
    return True, ("已写入密码（明文，服务器下次启动后自动转摘要）"
                  + ("，原文件备份为 .bak" if bak else ""))


def write_admins(path: Path, ids: list[str]) -> tuple[bool, str]:
    """把 ID 列表写回 SuperAdmins.txt（每行一个）。``ids`` 为空 = 清空，调用方须拦截。"""
    path = Path(path)
    clean: list[str] = []
    for x in ids:
        s = str(x or "").strip()
        if s and s not in clean:
            clean.append(s)
    bad = bad_ids(clean)
    if bad:
        return False, "Steam64 ID 格式不对：" + "、".join(bad[:5])

    nl = "\r\n"
    if path.is_file():
        try:
            raw, _text = _read(path)
        except OSError as exc:
            return False, f"读取失败：{exc}"
        nl = _newline(raw)

    payload = (nl.join(clean) + nl).encode("utf-8") if clean else b""
    bak = _backup(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    except OSError as exc:
        return False, f"写入失败：{exc}"
    return True, (f"已写入 {len(clean)} 个管理员 ID"
                  + ("，原文件备份为 .bak" if bak else ""))


def save_all(root: Path, password: str, ids_text: str) -> tuple[bool, str]:
    """保存入口：密码留空则不动凭证文件；ID 一个都没有则拒绝写入。

    返回 (是否全部成功, 汇总说明)。任何一项失败都不影响已成功的那一项，
    失败原因会拼在说明里。
    """
    root = Path(root)
    perm = root / PERMISSIONS
    if not perm.is_dir():
        return False, f"VPPAdminTools 目录不完整（缺 {PERMISSIONS}）：{root}"

    # ★ 先校验 ID 再动手写：不能出现「密码写进去了、ID 却失败」的半吊子状态
    ids = split_ids(ids_text)
    bad = bad_ids(ids)
    if bad:
        return False, "Steam64 ID 格式不对：" + "、".join(bad[:5])
    if not ids:
        return False, "✗ 管理员 ID 不能为空（清空会导致没人能进 VPP）"

    notes: list[str] = []
    ok = True

    pw = str(password or "").strip()
    if pw:
        good, msg = write_credential(cred_path(root), pw)
        notes.append(("✓ " if good else "✗ ") + msg)
        ok = ok and good
    else:
        notes.append("· 密码未填写，保持原样")

    good, msg = write_admins(admin_path(root), ids)
    notes.append(("✓ " if good else "✗ ") + msg)
    ok = ok and good

    return ok, "；".join(notes)
