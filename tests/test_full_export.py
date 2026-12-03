"""v2.1.0 · 一键导出全部数据（全量加密归档 + 脱敏汇总报表）回归。"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, time

import pytest
from openpyxl import load_workbook

from core.crypto_store import FILE_GRADES, FILE_SESSIONS, CryptoStore, default_root
from core.database import StudentStore
from core.exporter import export_deidentified_report as facade_report
from core.exporter import export_encrypted_archive as facade_archive
from core.full_export import (
    STATUS_EMPTY, STATUS_LOCKED, STATUS_OK, ExportAccount, ExportAuthError,
    ExportPassphraseError, FullExportError, classify, export_deidentified_report,
    export_encrypted_archive, read_encrypted_archive,
)
from core.lottery import LotteryService, TimeSlot
from core.sensitive_vault import SensitiveVault, sensitive_filename
from core.user_store import save_user_json, user_file

USER = "export-teacher"
PASSWORD = "export-password"
PASSPHRASE = "another-strong-phrase"
FAST = 1000  # 测试里把导出口令的 PBKDF2 迭代降下来，生产默认 600k

NAMES = ("张三丰", "李四光", "王五岳")
SIDS = ("2023001", "2023002", "2023003")
PHONE = "13800001111"
FREE_TEXTS = ("家庭困难自由文本", "心理个案自由文本", "谈话自由文本", "便签草稿自由文本")
SECRETS = ("sk-SECRETKEY123", "RECOVERYMATERIAL", "sk-NESTED-KEY", "TOKEN-VALUE-XYZ")


@pytest.fixture
def account(tmp_path):
    store = CryptoStore(root=tmp_path / "vault")
    session = store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    for sid, name, cls in zip(SIDS, NAMES, ("A-1", "A-1", "B-1")):
        roster.add(sid, name, cls)
    roster.update(SIDS[0], party_stage="入党积极分子", id_number="110101200001011234")

    save_user_json(store, USER, "grade_history.json.enc", {"table": "grade_history", "version": 1, "rows": [
        {"student_id": "sid:2023001", "semester": "2024-1", "course_name": "高等数学", "score": 91, "credit": 4},
        {"student_id": "sid:2023002", "semester": "2024-1", "course_name": "高等数学", "score": None, "credit": 4},
    ]})
    store.save(session, FILE_SESSIONS, {"entries": [{"semester": "2024-1", "rows": 2}]})
    save_user_json(store, USER, "gpa_settings.json.enc", {"scheme": "4.0", "api_key": SECRETS[2]})
    save_user_json(store, USER, "class_A-1_y1_moral.json.enc", {"scores": {"sid:2023001": 88.5, "name:无学号": 70}})
    save_user_json(store, USER, "class_A-1_y1_quota.json.enc", {"first": 1, "second": 2, "third": 3})
    save_user_json(store, USER, "intentions.json.enc", {"intentions": {
        "sid:2023001": "考研", "sid:2023002": f"想去{NAMES[0]}的公司"}})
    save_user_json(store, USER, "student_profiles.json.enc", {"rows": {
        "sid:2023001": {"side_text": FREE_TEXTS[0]}}})
    # 绝不能进入任何导出的东西
    save_user_json(store, USER, "ai_settings.json.enc", {"api_key": SECRETS[0]})
    save_user_json(store, USER, "recovery.json.enc", {"wrapped": SECRETS[1]})
    save_user_json(store, USER, "other_business.json.enc", {"rows": [1], "access_token": SECRETS[3]})

    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)

    def fill(data):
        data["psych_state"] = {"status": "重点关注", "note": FREE_TEXTS[1], "updated_at": "2026-01-01T00:00:00"}
        data["interviews"] = [{"id": "i1", "content": FREE_TEXTS[2]}]
        data["summary_draft"] = {"text": FREE_TEXTS[3]}
        data["counseling_records"] = {"r1": {"form": {"content": FREE_TEXTS[1]}}}
        data["contacts"] = {"student_phone": {"cipher": vault.seal_phone("sid:2023001", "student_phone", PHONE),
                                              "hint": "138****1111"}}

    vault.update("sid:2023001", fill)
    vault.update("sid:2023002", lambda data: data.update(psych_state={"status": "状态良好"}))

    lottery = LotteryService(store=store, username=USER)
    lottery.configure((TimeSlot("AM", time(9), time(10)),))
    lottery.draw(at=datetime.combine(date(2026, 1, 5), time(11)))
    return ExportAccount(store=store, username=USER, vault=vault, session=session)


def _archive(account, target, **kwargs):
    params = {"account_context": account, "account_password": PASSWORD,
              "export_passphrase": PASSPHRASE, "iterations": FAST, **kwargs}
    return export_encrypted_archive(target, **params)


def _cells(path) -> dict[str, list[list]]:
    book = load_workbook(path, read_only=True)
    try:
        return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets}
    finally:
        book.close()


def _text(sheets) -> str:
    return "\n".join(str(cell) for rows in sheets.values() for row in rows for cell in row if cell is not None)


# ---------------------------------------------------------------------------
# 全量加密归档
# ---------------------------------------------------------------------------


def test_archive_roundtrip_covers_all_domains_and_excludes_credentials(account, tmp_path):
    target = tmp_path / "out" / "全量归档.enc"
    result = facade_archive(target, account_context=account, account_password=PASSWORD,
                            export_passphrase=PASSPHRASE, iterations=FAST)

    raw = target.read_bytes()
    for needle in (*NAMES, *SIDS, PHONE, *FREE_TEXTS, *SECRETS):
        assert needle.encode("utf-8") not in raw  # 磁盘上只有密文

    archive = read_encrypted_archive(target, PASSPHRASE)
    dumped = json.dumps(archive, ensure_ascii=False)
    for secret in SECRETS:
        assert secret not in dumped
    assert "ai_settings" not in dumped and "recovery.json" not in dumped
    for needle in (*NAMES, PHONE, *FREE_TEXTS, "110101200001011234"):
        assert needle in dumped  # 全量：业务数据一样不少

    statuses = {item["key"]: item["status"] for item in archive["manifest"]}
    for key in ("students", "grades", "scholarship", "profiles", "sensitive", "lottery", "other"):
        assert statuses[key] == STATUS_OK, key
    assert statuses["chat"] == STATUS_EMPTY
    assert result.domain("students").records == 3
    assert result.domain("grades").records >= 2
    assert result.students == 3 and result.redacted_keys >= 2

    sensitive = archive["domains"]["sensitive"]["data"]["students"]
    assert sensitive["sid:2023001"]["contacts"]["student_phone"]["number"] == PHONE
    assert "cipher" not in sensitive["sid:2023001"]["contacts"]["student_phone"]
    assert "entries" in archive["domains"]["grades"]["data"][FILE_SESSIONS]  # 密码级载荷也读出

    with pytest.raises(FullExportError):
        read_encrypted_archive(target, "wrong-passphrase")


@pytest.mark.parametrize("case", ["wrong_password", "locked", "no_vault", "foreign_vault",
                                  "short_passphrase", "same_as_password"])
def test_archive_refuses_without_full_authentication(account, tmp_path, case):
    target = tmp_path / "refused.enc"
    kwargs = {}
    context = account
    expected = ExportAuthError
    if case == "wrong_password":
        kwargs["account_password"] = "not-the-password"
    elif case == "locked":
        account.vault.lock()
    elif case == "no_vault":
        context = ExportAccount(store=account.store, username=USER, vault=None)
    elif case == "foreign_vault":
        account.store.register("other-teacher", "other-password")
        other = SensitiveVault(account.store, "other-teacher")
        other.unlock("other-password")
        context = ExportAccount(store=account.store, username=USER, vault=other)
    elif case == "short_passphrase":
        kwargs["export_passphrase"], expected = "short", ExportPassphraseError
    else:
        kwargs["export_passphrase"], expected = PASSWORD, ExportPassphraseError
    with pytest.raises(expected):
        _archive(context, target, **kwargs)
    assert not target.exists()


def test_archive_rejects_non_enc_destination(account, tmp_path):
    with pytest.raises(ValueError):
        _archive(account, tmp_path / "plain.json")


def test_export_rejects_app_data_directory_and_symlink(account, tmp_path):
    uid = account.store.load_users().find(USER).uid
    user_dir = account.store.user_dir(uid)
    grades_path = user_dir / "grades.enc"
    grades_path.write_bytes(b"KEEP-GRADES-INTACT")

    # 拒绝写入账户库或数据根目录（含相对遍历路径与默认数据目录）
    for forbidden in (
        grades_path,
        account.store.root / "backup.enc",
        account.store.root / "sub" / ".." / "escape.enc",
        default_root() / "forbidden.enc",
    ):
        with pytest.raises(ValueError):
            _archive(account, forbidden)
    assert grades_path.read_bytes() == b"KEEP-GRADES-INTACT"

    for forbidden_report in (
        user_dir / "report.xlsx",
        account.store.root / "report.xlsx",
        default_root() / "report.xlsx",
    ):
        with pytest.raises(ValueError):
            export_deidentified_report(forbidden_report, account_context=account)

    # 若系统允许创建符号链接，也必须拒绝通过符号链接写入或覆盖
    link_target = tmp_path / "real_target.enc"
    link_target.write_bytes(b"KEEP-LINK-TARGET")
    link_path = tmp_path / "link_export.enc"
    try:
        link_path.symlink_to(link_target)
    except (OSError, NotImplementedError):
        pass
    else:
        with pytest.raises(ValueError):
            _archive(account, link_path)
        assert link_target.read_bytes() == b"KEEP-LINK-TARGET"


@pytest.mark.parametrize("victim, domain", [
    ("grade_history.json.enc", "grades"),
    (FILE_SESSIONS, "grades"),
    ("sensitive", "sensitive"),
    ("lottery.json.enc", "lottery"),
])
def test_corrupt_domain_aborts_and_keeps_existing_target(account, tmp_path, victim, domain):
    base = user_file(account.store, USER, "x").parent
    path = base / (sensitive_filename("sid:2023002") if victim == "sensitive" else victim)
    path.write_bytes(path.read_bytes()[:-7] + b"broken!")
    target = tmp_path / "keep.enc"
    target.write_bytes(b"OLD-ARCHIVE")

    with pytest.raises(FullExportError) as caught:
        _archive(account, target)
    assert caught.value.domain == domain
    assert target.read_bytes() == b"OLD-ARCHIVE"
    statuses = {item.key: item.status for item in caught.value.domains}
    assert statuses[domain] == "failed"
    assert not list(tmp_path.glob(".keep.enc.*"))  # 无残留临时文件

    report = tmp_path / "keep.xlsx"
    report.write_bytes(b"OLD-REPORT")
    with pytest.raises(FullExportError) as caught:
        export_deidentified_report(report, account_context=account)
    assert caught.value.domain == domain
    assert report.read_bytes() == b"OLD-REPORT"


# ---------------------------------------------------------------------------
# 脱敏汇总报表
# ---------------------------------------------------------------------------

CODE = re.compile(r"^S-[0-9A-F]{6}$")


def _codes(sheets, sheet) -> list[str]:
    header, *rows = sheets[sheet]
    column = header.index("代号")
    return [row[column] for row in rows]


def test_report_whitelists_fields_and_hides_identities(account, tmp_path):
    target = tmp_path / "脱敏.xlsx"
    result = facade_report(target, account_context=account)
    sheets = _cells(target)
    text = _text(sheets)

    for needle in (*NAMES, *SIDS, PHONE, *FREE_TEXTS, *SECRETS, "110101200001011234", "138****1111", "无学号"):
        assert needle not in text, needle

    roster_codes = _codes(sheets, "学生概况")
    assert len(roster_codes) == 3 and all(CODE.match(code) for code in roster_codes)
    for sheet in ("成绩明细", "德育分", "就业意愿", "抽签统计"):
        assert set(_codes(sheets, sheet)) <= set(roster_codes), sheet
    # 同一学生在不同表里是同一个代号
    grade_code = _codes(sheets, "成绩明细")[0]
    assert grade_code == _codes(sheets, "德育分")[0]
    intentions = dict(row for row in sheets["就业意愿"][1:])
    assert intentions[grade_code] == "考研"
    assert "其他" in intentions.values()  # 非选项的自由文本只留分类

    psych = {row[0]: row[1] for row in sheets["心理与谈话汇总"][1:]}
    assert psych["心理状态：重点关注"] == 1 and psych["心理状态：状态良好"] == 1
    assert psych["心理辅导记录总数"] == 1 and psych["谈话记录总数"] == 1
    assert len(_codes(sheets, "抽签统计")) == 1
    assert result.domain("sensitive").status == STATUS_OK
    assert result.students == 3
    assert "数据域清单" in sheets and "说明" in sheets


def test_report_codes_are_consistent_within_and_regenerated_across_exports(account, tmp_path):
    first = _cells(export_deidentified_report(tmp_path / "a.xlsx", account_context=account).path)
    second = _cells(export_deidentified_report(tmp_path / "b.xlsx", account_context=account).path)
    assert len(set(_codes(first, "学生概况"))) == 3
    assert set(_codes(first, "学生概况")).isdisjoint(_codes(second, "学生概况"))


def test_report_without_unlocked_vault_marks_sensitive_locked(account, tmp_path):
    account.vault.lock()
    result = export_deidentified_report(tmp_path / "locked.xlsx", account_context=account)
    assert result.domain("sensitive").status == STATUS_LOCKED
    sheets = _cells(result.path)
    assert "未解锁" in _text({"x": sheets["心理与谈话汇总"]})
    assert "重点关注" not in _text(sheets)


def test_report_without_session_skips_password_encrypted_payloads(account, tmp_path):
    """真实 UI 运行态（ExportAccount.session=None）下，存在密码级 PAYLOAD_FILES 时脱敏导出不中断。"""
    account.store.save(account.session, FILE_GRADES, {"rows": [{"student_id": "sid:2023001", "score": 91}]})
    ui_account = ExportAccount(store=account.store, username=USER, vault=account.vault)  # session=None
    target = tmp_path / "ui_no_session.xlsx"
    result = export_deidentified_report(target, account_context=ui_account)
    sheets = _cells(target)
    text = _text(sheets)

    for needle in (*NAMES, *SIDS, PHONE, *FREE_TEXTS, *SECRETS):
        assert needle not in text, needle
    assert result.domain("grades").status == STATUS_OK
    assert len(_codes(sheets, "成绩明细")) == 2
    assert result.students == 3


def test_report_without_session_marks_grades_locked_when_only_payload_files_exist(tmp_path):
    """仅存在密码级 sessions.json.enc 且无 grade_history 时，无 session 导出成功且成绩域标为未解锁。"""
    store = CryptoStore(root=tmp_path / "v")
    sess = store.register("u1", "p1234567")
    store.save(sess, FILE_SESSIONS, {"entries": []})
    vault = SensitiveVault(store, "u1")
    vault.unlock("p1234567")
    result = export_deidentified_report(tmp_path / "r.xlsx", account_context=ExportAccount(store, "u1", vault))
    assert result.domain("grades").status == STATUS_LOCKED
    assert result.path.exists()


def test_report_rejects_foreign_vault_and_wrong_suffix(account, tmp_path):
    other_session = account.store.register("other-teacher", "other-password")
    other = SensitiveVault(account.store, "other-teacher")
    other.unlock("other-password")
    with pytest.raises(ExportAuthError):
        export_deidentified_report(tmp_path / "x.xlsx",
                                   account_context=ExportAccount(account.store, USER, other, account.session))
    with pytest.raises(ExportAuthError):
        export_deidentified_report(tmp_path / "x.xlsx",
                                   account_context=ExportAccount(account.store, USER, account.vault, other_session))
    with pytest.raises(ValueError):
        export_deidentified_report(tmp_path / "x.csv", account_context=account)


def test_classify_never_exports_credentials():
    for name in ("recovery.json.enc", "email_code.json.enc", "ai_settings.json.enc", "session.enc",
                 "profile.json.enc", "roster_pending.enc", ".grades.enc.tmp", "api_key_backup.json.enc"):
        assert classify(name) is None, name
    assert classify("students.json.enc") == "students"
    assert classify("class_A-1_y2_moral.json.enc") == "scholarship"
    assert classify("sensitive/student_ab.enc") == "sensitive"
    assert classify("cache/chat_history_001.json.enc") == "chat"
    assert classify("lottery.json.enc") == "lottery"


def test_unconfirmed_export_aborts_when_target_appears_before_commit(account, tmp_path, monkeypatch):
    """未授权覆盖时，若后台导出提交前突然出现同名文件，.enc 与 .xlsx 均报错且保留原文件字节。"""
    import errno
    import os
    import core.full_export as full_export

    real_commit = full_export._commit_export_bytes  # noqa: SLF001

    enc_target = tmp_path / "race_backup.enc"
    enc_sentinel = b"CONCURRENT-ENC-SENTINEL"

    def inject_enc_before_commit(path, data, *, allow_overwrite):
        path.write_bytes(enc_sentinel)
        return real_commit(path, data, allow_overwrite=allow_overwrite)

    monkeypatch.setattr(full_export, "_commit_export_bytes", inject_enc_before_commit)
    with pytest.raises(FileExistsError):
        _archive(account, enc_target)
    assert enc_target.read_bytes() == enc_sentinel
    assert not list(tmp_path.glob(f".{enc_target.name}.*"))

    # 明确授权覆盖时，允许原子替换
    monkeypatch.setattr(full_export, "_commit_export_bytes", real_commit)
    res_enc = _archive(account, enc_target, allow_overwrite=True)
    assert res_enc.path == enc_target
    assert enc_target.read_bytes() != enc_sentinel
    assert read_encrypted_archive(enc_target, PASSPHRASE)["domains"]["students"]["status"] == STATUS_OK

    xlsx_target = tmp_path / "race_report.xlsx"
    xlsx_sentinel = b"CONCURRENT-XLSX-SENTINEL"

    def inject_xlsx_before_commit(path, data, *, allow_overwrite):
        path.write_bytes(xlsx_sentinel)
        return real_commit(path, data, allow_overwrite=allow_overwrite)

    monkeypatch.setattr(full_export, "_commit_export_bytes", inject_xlsx_before_commit)
    with pytest.raises(FileExistsError):
        export_deidentified_report(xlsx_target, account_context=account)
    assert xlsx_target.read_bytes() == xlsx_sentinel
    assert not list(tmp_path.glob(f".{xlsx_target.name}.*"))

    # 明确授权覆盖时，允许原子替换并生成合法工作簿
    monkeypatch.setattr(full_export, "_commit_export_bytes", real_commit)
    res_xlsx = export_deidentified_report(xlsx_target, account_context=account, allow_overwrite=True)
    assert res_xlsx.path == xlsx_target
    assert xlsx_target.read_bytes() != xlsx_sentinel
    assert "数据域清单" in _cells(xlsx_target)

    # 文件系统不支持硬链接时，保留已写完同步的临时文件走原子无覆盖重命名：
    # 1) 同名冲突严格防覆盖且无残留临时文件
    def no_hardlink(*_args, **_kwargs):
        raise OSError(errno.ENOTSUP, "hard links not supported")

    monkeypatch.setattr(os, "link", no_hardlink)
    fallback_existing = tmp_path / "fallback_existing.enc"
    fallback_existing.write_bytes(b"KEEP-FALLBACK")
    with pytest.raises(FileExistsError):
        _archive(account, fallback_existing, allow_overwrite=False)
    assert fallback_existing.read_bytes() == b"KEEP-FALLBACK"
    assert not list(tmp_path.glob(f".{fallback_existing.name}.*"))

    # 2) 最终目标路径只在完整文件原子提交时才出现（提交前目标不存在，临时文件已完整落盘）
    real_rename_noreplace = full_export._atomic_rename_noreplace  # noqa: SLF001
    observed_commits: list[tuple[bool, bool, int]] = []

    def spy_rename_noreplace(src, dst):
        dst_existed_before = dst.exists()
        src_existed_before = src.exists()
        src_size_before = src.stat().st_size if src_existed_before else 0
        observed_commits.append((dst_existed_before, src_existed_before, src_size_before))
        real_rename_noreplace(src, dst)
        assert dst.exists()
        assert not src.exists()
        assert dst.stat().st_size == src_size_before

    monkeypatch.setattr(full_export, "_atomic_rename_noreplace", spy_rename_noreplace)
    fallback_enc = tmp_path / "fallback_atomic.enc"
    res_fallback_enc = _archive(account, fallback_enc, allow_overwrite=False)
    assert res_fallback_enc.path == fallback_enc
    assert read_encrypted_archive(fallback_enc, PASSPHRASE)["domains"]["students"]["status"] == STATUS_OK
    assert not list(tmp_path.glob(f".{fallback_enc.name}.*"))

    fallback_fresh = tmp_path / "fallback_fresh.xlsx"
    res_fresh = facade_report(fallback_fresh, account_context=account, allow_overwrite=False)
    assert res_fresh.path == fallback_fresh
    assert "数据域清单" in _cells(fallback_fresh)
    assert not list(tmp_path.glob(f".{fallback_fresh.name}.*"))

    assert len(observed_commits) == 2
    for dst_existed_before, src_existed_before, src_size_before in observed_commits:
        assert dst_existed_before is False
        assert src_existed_before is True
        assert src_size_before > 0

    # 3) 目标文件系统既不支持硬链接也不支持原子无覆盖提交时直接报错，不留目标残片或临时文件
    def unsupported_atomic_commit(_src, dst):
        raise OSError(errno.ENOTSUP, f"目标文件系统不支持原子防覆盖提交：{dst}")

    monkeypatch.setattr(full_export, "_atomic_rename_noreplace", unsupported_atomic_commit)
    unsupported_target = tmp_path / "unsupported_fs.enc"
    with pytest.raises(OSError):
        _archive(account, unsupported_target, allow_overwrite=False)
    assert not unsupported_target.exists()
    assert not list(tmp_path.glob(f".{unsupported_target.name}.*"))
