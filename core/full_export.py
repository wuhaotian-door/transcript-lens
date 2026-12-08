"""当前账户业务数据的一键导出（v2.1.0 契约黑板第 2 节第 4 条）。

两种模式，共用同一次「逐域读取」：

* **全量加密归档** :func:`export_encrypted_archive`
  二次校验登录密码 + 敏感资料库必须已解锁且属于本账户 + 独立导出口令。
  明文只在内存里组装，用导出口令派生的密钥加密后**原子替换**目标文件；
  任何一个已存在的数据域读取 / 解密 / 解析失败，整次中止并指出数据域，
  原目标文件保持不变。
* **脱敏汇总报表** :func:`export_deidentified_report`
  逐域字段白名单；同一次导出内同一学号对应同一个随机代号，下次导出重新生成。
  不含姓名、学号、身份证、联系方式、照片与自由文本；心理只给汇总计数。

两种模式都**绝不**包含：账号凭据、会话令牌、找回材料、AI 接口密钥。
本模块只写用户选定的本地文件，不联网。
"""

from __future__ import annotations

import base64
import ctypes
import errno
import io
import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from core.crypto_store import (
    PAYLOAD_FILES,
    PBKDF2_ITERATIONS,
    CryptoError,
    CryptoStore,
    StoreCorruptError,
    UserSession,
    WrongPasswordError,
    _atomic_write_bytes,
    default_root,
    load_encrypted,
)
from core.version import CURRENT_VERSION

__all__ = [
    "ARCHIVE_FORMAT",
    "ARCHIVE_SUFFIX",
    "DOMAINS",
    "DomainSummary",
    "ExportAccount",
    "ExportAuthError",
    "ExportPassphraseError",
    "ExportResult",
    "FullExportError",
    "MODE_ENCRYPTED",
    "MODE_REPORT",
    "PASSPHRASE_MIN_LEN",
    "REPORT_SUFFIX",
    "STATUS_EMPTY",
    "STATUS_FAILED",
    "STATUS_LOCKED",
    "STATUS_OK",
    "classify",
    "export_deidentified_report",
    "export_encrypted_archive",
    "read_encrypted_archive",
    "validate_export_destination",
]

ARCHIVE_FORMAT = "zhaoxi-full-export"
ARCHIVE_VERSION = 1
ARCHIVE_SUFFIX = ".enc"
REPORT_SUFFIX = ".xlsx"
PASSPHRASE_MIN_LEN = 8

MODE_ENCRYPTED = "encrypted_archive"
MODE_REPORT = "deidentified_report"

STATUS_OK = "ok"            # 有数据且已读出
STATUS_EMPTY = "empty"      # 真实为空：本账户没有这一域的任何文件
STATUS_LOCKED = "locked"    # 敏感资料库未解锁，本次未读取（仅脱敏报表会出现）
STATUS_FAILED = "failed"    # 已有文件读取失败（整次导出随即中止）

#: 数据域（顺序即清单顺序）
DOMAINS: tuple[tuple[str, str], ...] = (
    ("students", "学生主档与归档"),
    ("grades", "历学期成绩与 GPA"),
    ("scholarship", "学年成绩、德育与奖学金"),
    ("profiles", "侧写与意愿"),
    ("sensitive", "谈话、心理辅导与便签草稿"),
    ("chat", "AI 谈话记录"),
    ("lottery", "课表与抽签历史"),
    ("knowledge", "政策知识库"),
    ("other", "其他业务数据"),
)
_DOMAIN_LABELS = dict(DOMAINS)

#: 绝不导出的文件：凭据、令牌、找回材料、接口密钥、账户设置与临时事务日志。
_EXCLUDED_FILES = frozenset({
    "recovery.json.enc",
    "email_code.json.enc",
    "ai_settings.json.enc",
    "session.enc",
    "profile.json.enc",
    "privacy_settings.json.enc",
    "first_run.json.enc",
    "roster_pending.enc",
})
_EXCLUDED_NAME_RE = re.compile(r"(recovery|token|credential|api[_-]?key|email|secret)", re.I)

#: 载荷里出现这些字段名一律剔除（纵深防御：防止将来有人把密钥塞进业务文件）
_SECRET_KEY_RE = re.compile(
    r"^(api[_-]?key|apikey|password|passwd|secret|client[_-]?secret|access[_-]?token|"
    r"refresh[_-]?token|session[_-]?token|auth[_-]?token|recovery[_-]?code|wrapped[_-]?key|verifier)$",
    re.I,
)

_STUDENT_FILES = {"students.json.enc", "student_imports.json.enc",
                  "roster_template.json.enc", "phone_template.json.enc"}
_GRADE_FILES = {"grade_history.json.enc", "grades.enc", "sessions.json.enc", "tags.json.enc",
                "gpa_settings.json.enc", "archive.json.enc", "audit/grade_changes.json.enc"}
_PROFILE_FILES = {"student_profiles.json.enc", "intentions.json.enc",
                  "profile_class_shortcuts.json.enc"}
_MORAL_RE = re.compile(r"^class_(?P<cls>[A-Za-z0-9][A-Za-z0-9-]{0,31})(?:_y(?P<year>[1-4]))?_moral\.json\.enc$")
_QUOTA_RE = re.compile(r"^class_(?P<cls>[A-Za-z0-9][A-Za-z0-9-]{0,31})(?:_y(?P<year>[1-4]))?_quota\.json\.enc$")


# ---------------------------------------------------------------------------
# 异常与结果
# ---------------------------------------------------------------------------


class FullExportError(CryptoError):
    """导出失败。``domain`` 指出出事的数据域，``domains`` 是截至出错时的清单。"""

    def __init__(self, message: str, *, domain: str = "", path: str = "",
                 domains: tuple["DomainSummary", ...] = ()) -> None:
        super().__init__(message)
        self.domain = domain
        self.path = path
        self.domains = domains


class ExportAuthError(FullExportError):
    """二次鉴权未通过：密码错误、敏感资料库锁定或不属于当前账户。"""


class ExportPassphraseError(FullExportError, ValueError):
    """导出口令不合规。"""


@dataclass(frozen=True)
class DomainSummary:
    key: str
    label: str
    status: str
    records: int = 0
    files: int = 0
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "status": self.status,
                "records": self.records, "files": self.files, "error": self.error}


@dataclass(frozen=True)
class ExportResult:
    path: Path
    mode: str
    domains: tuple[DomainSummary, ...]
    exported_at: str
    students: int = 0
    redacted_keys: int = 0

    @property
    def records(self) -> dict[str, int]:
        return {item.key: item.records for item in self.domains}

    def domain(self, key: str) -> DomainSummary:
        for item in self.domains:
            if item.key == key:
                return item
        raise KeyError(key)

    def as_dict(self) -> dict[str, Any]:
        return {"path": str(self.path), "mode": self.mode, "exported_at": self.exported_at,
                "students": self.students, "redacted_keys": self.redacted_keys,
                "domains": [item.as_dict() for item in self.domains]}


@dataclass(frozen=True)
class ExportAccount:
    """发起导出的账户上下文。``vault`` 为当前敏感资料库实例，``session`` 为当前登录会话。"""

    store: CryptoStore
    username: str
    vault: Any = None  # core.sensitive_vault.SensitiveVault
    session: UserSession | None = None


# ---------------------------------------------------------------------------
# 收集
# ---------------------------------------------------------------------------


def classify(relative: str) -> str | None:
    """把用户目录下的相对路径归到数据域；返回 ``None`` 表示绝不导出。"""
    rel = relative.replace("\\", "/")
    name = rel.rsplit("/", 1)[-1]
    if (rel in _EXCLUDED_FILES or name in _EXCLUDED_FILES or name.startswith(".")
            or not name.endswith(".enc") or _EXCLUDED_NAME_RE.search(name)):
        return None
    if rel in _STUDENT_FILES:
        return "students"
    if rel in _GRADE_FILES:
        return "grades"
    if rel.startswith("class_") or rel == "moral_batches.json.enc":
        return "scholarship"
    if rel in _PROFILE_FILES or rel.startswith("semester_side/"):
        return "profiles"
    if rel.startswith("sensitive/"):
        return "sensitive"
    if rel.startswith("cache/"):
        return "chat"
    if rel == "lottery.json.enc":
        return "lottery"
    if rel.startswith("knowledge/"):
        return "knowledge"
    return "other"


@dataclass
class _Collected:
    files: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    statuses: dict[str, str] = field(default_factory=dict)
    redacted: int = 0


def _record_of(store: CryptoStore, username: str):
    record = store.load_users().find(username)
    if record is None:
        raise ExportAuthError("当前账户不存在，无法导出。")
    return record


def _scrub(value: Any, counter: list[int]) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if _SECRET_KEY_RE.match(str(key)):
                counter[0] += 1
                continue
            out[key] = _scrub(item, counter)
        return out
    if isinstance(value, list):
        return [_scrub(item, counter) for item in value]
    return value


def _count_records(payload: Any) -> int:
    if not isinstance(payload, dict):
        return 1
    for key in ("rows", "scores", "events", "intentions", "entries", "documents", "messages", "branches"):
        value = payload.get(key)
        if isinstance(value, (list, dict)):
            return len(value)
    return 1


def _walk(base: Path) -> list[str]:
    if not base.is_dir():
        return []
    if base.is_symlink():
        raise FullExportError("账户数据目录存在重定向，已拒绝导出。")
    names = []
    for path in base.rglob("*"):
        if path.is_symlink():
            raise FullExportError(f"数据文件存在重定向：{path.name}", path=str(path))
        if path.is_file():
            names.append(path.relative_to(base).as_posix())
    return sorted(names)


def _collect(account: ExportAccount, *, session: UserSession | None,
             include_sensitive: bool) -> _Collected:
    """逐域读取当前账户的全部业务文件。任一已存在文件读不出 → 抛 :class:`FullExportError`。"""
    from core.user_store import ROSTER_WRITE_LOCK
    from core.workbench_journal import recover_import

    store, username = account.store, account.username
    record = _record_of(store, username)
    base = store.user_dir(record.uid)
    result = _Collected(files={key: {} for key, _ in DOMAINS})
    counter = [0]
    with ROSTER_WRITE_LOCK:
        recover_import(store, username)  # 先收尾半截导入，导出的是一份一致快照
        names = _walk(base)
        for rel in names:
            domain = classify(rel)
            if domain is None:
                continue
            if domain == "sensitive" and not include_sensitive:
                result.statuses["sensitive"] = STATUS_LOCKED
                continue
            if rel in PAYLOAD_FILES and session is None:
                try:
                    payload = load_encrypted(base / rel, root=account.store.root)
                except StoreCorruptError:
                    # 无密码级会话时无法解密库密钥加密的旧载荷，脱敏报表不依赖这些文件，记为未解锁并跳过
                    result.statuses.setdefault(domain, STATUS_LOCKED)
                    continue
                except (CryptoError, OSError, ValueError, TypeError, KeyError) as exc:
                    result.statuses[domain] = STATUS_FAILED
                    summaries = _summaries(result)
                    raise FullExportError(
                        f"「{_DOMAIN_LABELS[domain]}」中的数据文件无法读取，导出已中止：{rel}",
                        domain=domain, path=rel, domains=summaries,
                    ) from exc
                result.files[domain][rel] = _scrub(payload, counter)
                result.statuses[domain] = STATUS_OK
                continue
            try:
                payload = _read_one(account, base, rel, session)
            except (CryptoError, OSError, ValueError, TypeError, KeyError) as exc:
                result.statuses[domain] = STATUS_FAILED
                summaries = _summaries(result)
                raise FullExportError(
                    f"「{_DOMAIN_LABELS[domain]}」中的数据文件无法读取，导出已中止：{rel}",
                    domain=domain, path=rel, domains=summaries,
                ) from exc
            result.files[domain][rel] = _scrub(payload, counter)
            result.statuses[domain] = STATUS_OK
    result.redacted = counter[0]
    return result


def _read_one(account: ExportAccount, base: Path, rel: str,
              session: UserSession | None) -> dict[str, Any]:
    path = base / rel
    if rel.startswith("sensitive/"):
        return account.vault._read(rel)
    if rel in PAYLOAD_FILES and session is not None:
        try:
            return account.store.load(session, rel)
        except StoreCorruptError:
            pass  # 早期版本个别文件是应用级加密，下面再试一次；仍失败才算损坏
    payload = load_encrypted(path, root=account.store.root)
    if rel == "party_branches.json.enc":
        from core.party import _validated_payload
        from core.user_store import STAMP_KEY

        clean = {k: v for k, v in payload.items() if k != STAMP_KEY} if isinstance(payload, dict) else payload
        _validated_payload(clean)
    return payload


def _summaries(collected: _Collected) -> tuple[DomainSummary, ...]:
    out = []
    for key, label in DOMAINS:
        files = collected.files.get(key, {})
        status = collected.statuses.get(key, STATUS_EMPTY)
        records = sum(_count_records(item) for item in files.values())
        out.append(DomainSummary(key, label, status, records, len(files)))
    return tuple(out)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _norm_case_path(path: Path) -> Path:
    return Path(os.path.normcase(os.path.abspath(str(path.resolve()))))


def validate_export_destination(
    destination: str | Path,
    suffix: str,
    *,
    store: CryptoStore | None = None,
) -> Path:
    """校验导出目标文件合法性：必须为指定后缀的普通文件且严禁落入应用数据目录。"""
    raw = str(destination).strip() if destination is not None else ""
    if not raw:
        raise ValueError("导出目标路径不能为空。")
    target = Path(raw)
    if target.suffix.lower() != suffix:
        raise ValueError(f"导出文件必须以 {suffix} 结尾。")
    if target.is_symlink():
        raise ValueError("导出目标不能是符号链接。")
    if target.exists() and not target.is_file():
        raise ValueError("导出目标不是文件。")

    resolved_target = _norm_case_path(target)
    protected_roots: list[Path] = [default_root()]
    if store is not None and getattr(store, "root", None) is not None:
        protected_roots.append(Path(store.root))
    for root_path in protected_roots:
        resolved_root = _norm_case_path(root_path)
        if resolved_target == resolved_root or resolved_target.is_relative_to(resolved_root):
            raise ValueError("不能将导出文件保存到程序数据目录内，请选择其他文件夹。")
    return target


def _is_hardlink_unsupported(exc: OSError) -> bool:
    if exc.errno in {
        errno.EPERM,
        errno.EACCES,
        errno.EXDEV,
        getattr(errno, "ENOTSUP", -1),
        getattr(errno, "EOPNOTSUPP", -1),
    }:
        return True
    return getattr(exc, "winerror", None) in {1, 17, 50}


def _atomic_rename_noreplace(src: Path, dst: Path) -> None:
    """将已同步落盘的同目录临时文件原子重命名为目标路径，目标已存在时绝不覆盖。"""
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        move_file_ex = kernel32.MoveFileExW
        move_file_ex.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        move_file_ex.restype = ctypes.c_int
        if move_file_ex(str(src), str(dst), 0):
            return
        err = ctypes.get_last_error()
        if err in {80, 183}:  # ERROR_FILE_EXISTS / ERROR_ALREADY_EXISTS
            raise FileExistsError(f"目标文件已存在，未授权覆盖，导出已中止：{dst}")
        win_exc = ctypes.WinError(err)
        raise OSError(
            errno.ENOTSUP,
            f"目标文件系统不支持原子防覆盖提交，导出已中止：{dst}（错误码 {err}）",
            str(dst),
        ) from win_exc
    raise OSError(
        errno.ENOTSUP,
        f"目标文件系统不支持原子防覆盖提交，导出已中止：{dst}",
        str(dst),
    )


def _commit_export_bytes(path: Path, data: bytes, *, allow_overwrite: bool) -> None:
    """提交导出字节：已授权覆盖走原子替换；未授权覆盖走硬链接或原子无覆盖重命名，绝不覆盖且绝不落盘半成品。"""
    if allow_overwrite:
        _atomic_write_bytes(path, data)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError as exc:
            raise FileExistsError(f"目标文件已存在，未授权覆盖，导出已中止：{path}") from exc
        except OSError as exc:
            if not _is_hardlink_unsupported(exc):
                raise
            _atomic_rename_noreplace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _require_suffix(
    destination: str | Path,
    suffix: str,
    *,
    store: CryptoStore | None = None,
) -> Path:
    return validate_export_destination(destination, suffix, store=store)


def _require_vault(account: ExportAccount, uid: str) -> None:
    vault = account.vault
    if vault is None or not getattr(vault, "unlocked", False):
        raise ExportAuthError("学生敏感资料已锁定，请先解锁后再导出。")
    if getattr(vault, "username", None) != account.username or getattr(vault, "_uid", "") != uid:
        raise ExportAuthError("敏感资料库不属于当前账户，已拒绝导出。")


# ---------------------------------------------------------------------------
# 全量加密归档
# ---------------------------------------------------------------------------


def _passphrase_key(passphrase: str, salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def _check_passphrase(passphrase: Any, account_password: str) -> str:
    if not isinstance(passphrase, str) or len(passphrase) < PASSPHRASE_MIN_LEN:
        raise ExportPassphraseError(f"导出口令至少需要 {PASSPHRASE_MIN_LEN} 个字符。")
    if passphrase.strip() != passphrase:
        raise ExportPassphraseError("导出口令首尾不能有空格。")
    if passphrase == account_password:
        raise ExportPassphraseError("导出口令不能与登录密码相同。")
    return passphrase


def _reveal_contacts(vault: Any, sid: str, record: dict[str, Any]) -> None:
    """把电话的字段级密文换成号码：归档已整体加密，字段密钥离开本机就无法使用。"""
    from core.sensitive_vault import _derive, _open

    contacts = record.get("contacts")
    if not isinstance(contacts, dict):
        return
    for name, entry in contacts.items():
        if not isinstance(entry, dict) or "cipher" not in entry:
            continue
        cipher = entry.pop("cipher")
        if not sid:
            entry["number"] = None
            continue
        context = vault._phone_context(sid, name)
        raw = _open(_derive(vault._require_key(), context), base64.b64decode(cipher), context)
        entry["number"] = raw.decode("utf-8")


def _student_rows(collected: _Collected) -> dict[str, dict[str, Any]]:
    payload = collected.files["students"].get("students.json.enc") or {}
    rows = payload.get("rows")
    return rows if isinstance(rows, dict) else {}


def _rekey_sensitive(account: ExportAccount, collected: _Collected) -> dict[str, Any]:
    """敏感文件名是学号哈希；归档里按 ``sid:`` 重新组织，便于核对。"""
    from core.database import _student_id_of
    from core.sensitive_vault import sensitive_filename

    by_file = {sensitive_filename(_student_id_of(key)): _student_id_of(key)
               for key in _student_rows(collected)}
    students: dict[str, Any] = {}
    others: dict[str, Any] = {}
    for rel, payload in collected.files["sensitive"].items():
        sid = by_file.get(rel, "")
        if rel.startswith("sensitive/student_"):
            try:
                _reveal_contacts(account.vault, sid, payload)
            except (CryptoError, ValueError, KeyError, TypeError) as exc:
                raise FullExportError(
                    f"「{_DOMAIN_LABELS['sensitive']}」中的联系方式无法解密，导出已中止：{rel}",
                    domain="sensitive", path=rel, domains=_summaries(collected),
                ) from exc
            students[sid or rel] = payload
        else:
            others[rel] = payload
    return {"students": students, "files": others}


def export_encrypted_archive(
    destination: str | Path,
    *,
    account_context: ExportAccount,
    account_password: str,
    export_passphrase: str,
    iterations: int = PBKDF2_ITERATIONS,
    allow_overwrite: bool = False,
) -> ExportResult:
    """导出当前账户的全量业务数据，用独立口令加密后原子写入 ``destination``（``.enc``）。

    Raises:
        ExportAuthError: 密码错误 / 敏感资料库锁定 / 资料库不属于本账户。
        ExportPassphraseError: 导出口令过短、首尾有空格或与登录密码相同。
        FullExportError: 某个已存在的数据域读不出来（``.domain`` 指明是哪一域）。
        ValueError: 目标不是 ``.enc`` 文件。
    """
    target = _require_suffix(destination, ARCHIVE_SUFFIX, store=account_context.store)
    account = account_context
    passphrase = _check_passphrase(export_passphrase, account_password)
    record = _record_of(account.store, account.username)
    try:
        session = account.store.login(account.username, account_password)
    except WrongPasswordError as exc:
        raise ExportAuthError("登录密码不正确，未导出任何数据。") from exc
    if session.uid != record.uid:
        raise ExportAuthError("账户信息已变化，请重新登录后再导出。")
    _require_vault(account, record.uid)

    collected = _collect(account, session=session, include_sensitive=True)
    sensitive = _rekey_sensitive(account, collected)
    summaries = _summaries(collected)
    exported_at = _now()
    domains: dict[str, Any] = {}
    for item in summaries:
        files = sensitive if item.key == "sensitive" else collected.files[item.key]
        domains[item.key] = {**item.as_dict(), "data": files}
    archive = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "app_version": CURRENT_VERSION,
        "exported_at": exported_at,
        "manifest": [item.as_dict() for item in summaries],
        "domains": domains,
    }
    plain = json.dumps(archive, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    salt = os.urandom(16)
    token = Fernet(_passphrase_key(passphrase, salt, iterations)).encrypt(plain)
    del plain
    envelope = {
        "format": ARCHIVE_FORMAT,
        "version": ARCHIVE_VERSION,
        "kdf": "PBKDF2-HMAC-SHA256",
        "iterations": int(iterations),
        "salt": base64.b64encode(salt).decode("ascii"),
        "cipher": "Fernet",
        "payload": token.decode("ascii"),
    }
    validate_export_destination(target, ARCHIVE_SUFFIX, store=account.store)
    _commit_export_bytes(
        target,
        json.dumps(envelope, separators=(",", ":")).encode("ascii"),
        allow_overwrite=allow_overwrite,
    )
    try:
        account.vault.audit("full_export_archive")
    except (CryptoError, OSError, ValueError):
        pass  # 审计失败不影响已完成的导出
    students = len(_student_rows(collected))
    return ExportResult(target, MODE_ENCRYPTED, summaries, exported_at, students, collected.redacted)


def read_encrypted_archive(path: str | Path, export_passphrase: str) -> dict[str, Any]:
    """用导出口令解开归档（核对与后续恢复使用）。口令错误或文件损坏抛 :class:`FullExportError`。"""
    try:
        envelope = json.loads(Path(path).read_bytes().decode("ascii"))
        if envelope.get("format") != ARCHIVE_FORMAT:
            raise ValueError("format")
        salt = base64.b64decode(envelope["salt"])
        key = _passphrase_key(export_passphrase, salt, int(envelope["iterations"]))
        return json.loads(Fernet(key).decrypt(envelope["payload"].encode("ascii")).decode("utf-8"))
    except InvalidToken as exc:
        raise FullExportError("导出口令不正确，或归档文件已损坏。") from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FullExportError("这不是有效的全量导出归档。") from exc


# ---------------------------------------------------------------------------
# 脱敏汇总报表
# ---------------------------------------------------------------------------

REPORT_NOTICE = "本文件已脱敏：不含姓名、学号、身份证、联系方式、照片与自由文本，学生以本次导出随机生成的代号标识。"


class _Codes:
    """同一次导出内一致、跨次重新生成的随机代号。"""

    def __init__(self) -> None:
        self._codes: dict[str, str] = {}
        self._used: set[str] = set()

    def __call__(self, raw: Any) -> str | None:
        from core.database import _student_id_of

        key = _student_id_of(raw) if raw not in (None, "") else ""
        if not key.startswith("sid:") or not key[4:].strip():
            return None
        if key not in self._codes:
            while True:
                code = "S-" + secrets.token_hex(3).upper()
                if code not in self._used:
                    break
            self._used.add(code)
            self._codes[key] = code
        return self._codes[key]

    def __len__(self) -> int:
        return len(self._codes)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _branch_codes(count: int) -> list[str]:
    """为脱敏报表中的支部生成本次导出唯一、跨次重随机的匿名代号，避免自由文本标签泄密。"""
    used: set[str] = set()
    result: list[str] = []
    while len(result) < count:
        code = "B-" + secrets.token_hex(3).upper()
        if code not in used:
            used.add(code)
            result.append(code)
    return result


def _party_summary_rows(collected: _Collected, student_rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """仅输出党建汇总统计数（匿名支部代号/待迁入旧记录/全库分阶段成员记录数，单位：条），严禁泄露个人明细、备注、年份与自由文本标签。"""
    from core.party import PARTY_BRANCHES_FILE, PARTY_STAGES, _validated_payload
    from core.user_store import STAMP_KEY

    active_keys = {
        key for key, row in student_rows.items()
        if isinstance(row, dict) and not row.get("archived")
    }
    raw_party = collected.files["other"].get(PARTY_BRANCHES_FILE)
    if raw_party is not None:
        clean = {k: v for k, v in raw_party.items() if k != STAMP_KEY} if isinstance(raw_party, dict) else raw_party
        try:
            payload = _validated_payload(clean)
        except CryptoError as exc:
            raise FullExportError(
                "党建支部数据结构无法识别，导出已中止。",
                domain="other",
                path=PARTY_BRANCHES_FILE,
                domains=_summaries(collected),
            ) from exc
        branches = payload.get("branches") or {}
        members = payload.get("members") or {}
        if branches:
            out: list[dict[str, Any]] = []
            totals = dict.fromkeys(PARTY_STAGES, 0)
            assigned_active_keys: set[str] = set()
            # 乱序后分配随机匿名代号，不直接输出用户粘贴的 org_path / name 自由文本
            branch_list = list(branches.values())
            secrets.SystemRandom().shuffle(branch_list)
            codes = _branch_codes(len(branch_list))
            for branch_code, branch in zip(codes, branch_list):
                roster = members.get(branch["branch_id"]) or {}
                counts = dict.fromkeys(PARTY_STAGES, 0)
                for key in active_keys:
                    entry = roster.get(key)
                    if entry is not None and entry.get("stage") in counts:
                        counts[entry["stage"]] += 1
                        assigned_active_keys.add(key)
                subtotal = sum(counts.values())
                for stage, num in counts.items():
                    totals[stage] += num
                out.append({
                    "统计范围": "党支部",
                    "支部代号": branch_code,
                    **counts,
                    "已标记合计（条）": subtotal,
                })
            # 若尚有未迁入的在册旧记录，按迁入标记与已入支部去重后单列汇总并计入全库汇总
            if not payload.get("legacy_migrated"):
                migrated_keys = set(payload.get("migrated_legacy_keys") or ())
                pending_counts = dict.fromkeys(PARTY_STAGES, 0)
                for key in active_keys:
                    if key in migrated_keys or key in assigned_active_keys:
                        continue
                    stage = str((student_rows.get(key) or {}).get("party_stage") or "")
                    if stage in pending_counts:
                        pending_counts[stage] += 1
                pending_subtotal = sum(pending_counts.values())
                if pending_subtotal > 0:
                    for stage, num in pending_counts.items():
                        totals[stage] += num
                    out.append({
                        "统计范围": "待迁入旧记录",
                        "支部代号": "旧版字段（未迁入）",
                        **pending_counts,
                        "已标记合计（条）": pending_subtotal,
                    })
            out.append({
                "统计范围": "全库汇总",
                "支部代号": "全部合计（成员记录数）",
                **totals,
                "已标记合计（条）": sum(totals.values()),
            })
            return out

    # 未建立多支部时，仅按在册学生旧主档 party_stage 输出全库阶段汇总计数
    legacy_counts = dict.fromkeys(PARTY_STAGES, 0)
    for key in active_keys:
        stage = str((student_rows.get(key) or {}).get("party_stage") or "")
        if stage in legacy_counts:
            legacy_counts[stage] += 1
    return [{
        "统计范围": "全库汇总",
        "支部代号": "未建支部（旧版字段记录数）",
        **legacy_counts,
        "已标记合计（条）": sum(legacy_counts.values()),
    }]


def _report_tables(collected: _Collected, vault_unlocked: bool) -> tuple[dict[str, list[dict]], _Codes]:
    codes = _Codes()
    rows = _student_rows(collected)
    # 先在乱序里给在册学生发代号，避免代号顺序暴露名单顺序
    keys = list(rows)
    secrets.SystemRandom().shuffle(keys)
    for key in keys:
        codes(key)

    students = []
    for key, row in rows.items():
        code = codes(key)
        if code is None or not isinstance(row, dict):
            continue
        students.append({
            "代号": code, "班级": str(row.get("class_name") or ""), "性别": str(row.get("gender") or ""),
            "在册状态": "已归档" if row.get("archived") else "在册",
        })

    grades = []
    history = collected.files["grades"].get("grade_history.json.enc") or {}
    for row in history.get("rows") or []:
        if not isinstance(row, dict):
            continue
        code = codes(row.get("student_id"))
        if code is None:
            continue
        grades.append({"代号": code, "学期": str(row.get("semester") or ""),
                       "课程": str(row.get("course_name") or ""),
                       "成绩": _number(row.get("score")), "学分": _number(row.get("credit"))})

    moral, quotas = [], []
    for rel, payload in collected.files["scholarship"].items():
        if match := _MORAL_RE.match(rel):
            scores = payload.get("scores") if isinstance(payload, dict) else None
            for key, value in (scores or {}).items():
                code = codes(key)
                if code is not None:
                    moral.append({"代号": code, "班级": match["cls"], "年级": match["year"] or "",
                                  "学年": str(payload.get("school_year") or ""), "德育分": _number(value)})
        elif match := _QUOTA_RE.match(rel):
            entry = {"班级": match["cls"], "年级": match["year"] or ""}
            for key, value in (payload or {}).items():
                if key != "updated" and _number(value) is not None:
                    entry[str(key)] = _number(value)
            quotas.append(entry)

    intentions = []
    try:
        from ui.intentions import INTENTION_OPTIONS
    except ImportError:  # pragma: no cover - 打包裁剪时退回只给分类
        INTENTION_OPTIONS = ()
    raw_intentions = (collected.files["profiles"].get("intentions.json.enc") or {}).get("intentions") or {}
    for key, value in raw_intentions.items():
        code = codes(key)
        if code is not None:
            label = str(value) if str(value) in INTENTION_OPTIONS else "其他"
            intentions.append({"代号": code, "意愿": label})

    lottery = []
    raw_lottery = collected.files["lottery"].get("lottery.json.enc")
    if raw_lottery:
        from core.lottery import _decode

        snapshot = _decode(raw_lottery)
        for round_ in (*snapshot.history, snapshot.current_round):
            tally: dict[str, dict[str, int]] = {}
            for event in round_.events:
                code = codes(event.student_id)
                if code is None:
                    continue
                item = tally.setdefault(code, {"抽中次数": 0, "强制次数": 0, "撤回次数": 0})
                if event.withdrawn_at is not None:
                    item["撤回次数"] += 1
                else:
                    item["抽中次数"] += 1
                    item["强制次数"] += int(bool(event.forced))
            for code, item in sorted(tally.items()):
                lottery.append({"轮次": round_.number, "代号": code, **item})

    psych = []
    if vault_unlocked:
        from core.psych_counseling import PsychStatus

        counts = {status.value: 0 for status in PsychStatus}
        counseling = interviews = 0
        for rel, payload in collected.files["sensitive"].items():
            if not rel.startswith("sensitive/student_") or not isinstance(payload, dict):
                continue
            state = payload.get("psych_state") or {}
            status = state.get("status") if isinstance(state, dict) else None
            counts[status if status in counts else PsychStatus.UNMARKED.value] += 1
            counseling += len(payload.get("counseling_records") or {})
            interviews += len(payload.get("interviews") or [])
        psych = [{"项目": f"心理状态：{name}", "数量": value} for name, value in counts.items()]
        psych += [{"项目": "心理辅导记录总数", "数量": counseling},
                  {"项目": "谈话记录总数", "数量": interviews}]
    else:
        psych = [{"项目": "敏感资料库未解锁，本次未统计", "数量": None}]

    party_summary = _party_summary_rows(collected, rows)

    return {"学生概况": students, "成绩明细": grades, "德育分": moral, "奖学金名额": quotas,
            "就业意愿": intentions, "抽签统计": lottery, "党建汇总": party_summary,
            "心理与谈话汇总": psych}, codes


_SHEET_COLUMNS = {
    "学生概况": ("代号", "班级", "性别", "在册状态"),
    "成绩明细": ("代号", "学期", "课程", "成绩", "学分"),
    "德育分": ("代号", "班级", "年级", "学年", "德育分"),
    "奖学金名额": ("班级", "年级"),
    "就业意愿": ("代号", "意愿"),
    "抽签统计": ("轮次", "代号", "抽中次数", "强制次数", "撤回次数"),
    "党建汇总": ("统计范围", "支部代号", "团员", "入党积极分子", "发展对象", "预备党员", "中共党员", "已标记合计（条）"),
    "心理与谈话汇总": ("项目", "数量"),
}

_STATUS_TEXT = {STATUS_OK: "已导出", STATUS_EMPTY: "无数据", STATUS_LOCKED: "未解锁", STATUS_FAILED: "读取失败"}


def export_deidentified_report(
    destination: str | Path,
    *,
    account_context: ExportAccount,
    allow_overwrite: bool = False,
) -> ExportResult:
    """导出脱敏汇总报表（``.xlsx``）。敏感资料库未解锁时心理部分标为「未解锁」。

    Raises:
        FullExportError: 某个已存在的数据域读不出来（整次中止，原目标文件不变）。
        ValueError: 目标不是 ``.xlsx`` 文件。
    """
    import pandas as pd

    target = _require_suffix(destination, REPORT_SUFFIX, store=account_context.store)
    account = account_context
    record = _record_of(account.store, account.username)
    vault = account.vault
    unlocked = bool(vault is not None and getattr(vault, "unlocked", False))
    if unlocked and (getattr(vault, "username", None) != account.username
                     or getattr(vault, "_uid", "") != record.uid):
        raise ExportAuthError("敏感资料库不属于当前账户，已拒绝导出。")
    session = account.session
    if session is not None and (session.username != account.username or session.uid != record.uid):
        raise ExportAuthError("登录会话不属于当前账户，已拒绝导出。")
    collected = _collect(account, session=session, include_sensitive=unlocked)
    if not unlocked:
        collected.statuses["sensitive"] = STATUS_LOCKED
    try:
        tables, codes = _report_tables(collected, unlocked)
    except FullExportError:
        raise
    except (CryptoError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FullExportError("课表与抽签数据格式异常，导出已中止。", domain="lottery",
                              domains=_summaries(collected)) from exc
    summaries = _summaries(collected)
    exported_at = _now()

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame({"项目": ["文件性质", "导出时间", "学生代号数", "党建汇总口径", "生成方式"],
                      "说明": [REPORT_NOTICE, exported_at, len(codes),
                             "按支部成员记录数（条）统计；同一在册学生加入多个支部时，各支部与全库汇总分别计 1 条",
                             "本地离线生成，不经任何网络服务"]}).to_excel(writer, index=False, sheet_name="说明")
        for sheet, rows in tables.items():
            columns = list(_SHEET_COLUMNS[sheet])
            for row in rows:
                columns += [key for key in row if key not in columns]
            pd.DataFrame(rows, columns=columns).to_excel(writer, index=False, sheet_name=sheet)
        pd.DataFrame([{"数据域": item.label, "状态": _STATUS_TEXT[item.status], "记录数": item.records}
                      for item in summaries]).to_excel(writer, index=False, sheet_name="数据域清单")
    validate_export_destination(target, REPORT_SUFFIX, store=account.store)
    _commit_export_bytes(target, buffer.getvalue(), allow_overwrite=allow_overwrite)
    return ExportResult(target, MODE_REPORT, summaries, exported_at, len(codes), collected.redacted)
