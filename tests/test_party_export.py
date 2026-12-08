"""v2.2.0 后端 B5 · 党建全量加密归档与脱敏汇总报表改造回归测试。"""

from __future__ import annotations

import json
import re

import pytest
from openpyxl import load_workbook

from core.crypto_store import CryptoStore
from core.database import StudentStore
from core.full_export import (
    ExportAccount,
    FullExportError,
    export_deidentified_report,
    export_encrypted_archive,
    read_encrypted_archive,
)
from core.party import (
    PARTY_BRANCHES_FILE,
    create_branches_and_migrate,
    load_party_roster,
    load_party_workspace,
    set_party_stage_bulk,
    student_party_memberships,
)
from core.party_branch_parser import parse_branch_text
from core.sensitive_vault import SensitiveVault
from core.user_store import save_user_json, user_file

USER = "party-export-teacher"
PASSWORD = "party-export-password"
PASSPHRASE = "party-archive-passphrase"
FAST = 1000
CODE_RE = re.compile(r"S-[0-9A-F]{6}")
BRANCH_CODE_RE = re.compile(r"^B-[0-9A-F]{6}$")


def _cells(path) -> dict[str, list[list]]:
    book = load_workbook(path, read_only=True)
    try:
        return {
            sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)]
            for sheet in book.worksheets
        }
    finally:
        book.close()


def _text(sheets) -> str:
    return "\n".join(
        str(cell)
        for rows in sheets.values()
        for row in rows
        for cell in row
        if cell is not None
    )


@pytest.fixture
def party_account(tmp_path):
    store = CryptoStore(root=tmp_path / "vault")
    session = store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2024101", "赵一明", "CS-1")
    roster.add("2024102", "钱二亮", "CS-1")
    roster.add("2024103", "孙三清", "EE-1")
    roster.add("2024104", "李四归", "EE-1")
    # 设旧主档字段用于验证历史迁入及脱敏报表不再逐生输出旧字段
    roster.update("2024101", party_stage="入党积极分子", party_year="2023-2024")
    roster.update("2024104", party_stage="中共党员", party_year="2022-2023")

    drafts = parse_branch_text(
        "计算机学院党委\n"
        "  本科生第一党支部\n"
        "电子工程学院党委\n"
        "  本科生第一党支部\n"
    )
    assert len(drafts) == 2
    cs_draft = next(d for d in drafts if "计算机学院党委" in d.org_path)
    ee_draft = next(d for d in drafts if "电子工程学院党委" in d.org_path)

    migration = create_branches_and_migrate(
        store,
        USER,
        drafts,
        migrate_to_branch_id=cs_draft.temp_id,
    )
    cs_branch_id = migration.migrated_branch_id
    ee_branch_id = next(bid for bid in migration.branch_ids if bid != cs_branch_id)

    set_party_stage_bulk(
        store,
        USER,
        ["2024102"],
        "预备党员",
        note="计算机支部谈话备注秘密",
        year="2024-2025",
        since="2025-05-01",
        branch_id=cs_branch_id,
    )
    set_party_stage_bulk(
        store,
        USER,
        ["2024103"],
        "发展对象",
        note="电子支部思想汇报备注秘密",
        year="2025-2026",
        since="2026-03-15",
        branch_id=ee_branch_id,
    )
    # 归档学生即使在支部名册中，也不应计入在册统计
    set_party_stage_bulk(
        store,
        USER,
        ["2024104"],
        "中共党员",
        note="归档学生支部备注秘密",
        year="2022-2023",
        since="2023-07-01",
        branch_id=ee_branch_id,
    )
    roster.archive("2024104")

    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    account = ExportAccount(store=store, username=USER, vault=vault, session=session)
    return account, cs_branch_id, ee_branch_id


def test_encrypted_archive_preserves_multi_branch_payload_roundtrip(party_account, tmp_path):
    account, cs_branch_id, ee_branch_id = party_account
    target = tmp_path / "party_full.enc"
    result = export_encrypted_archive(
        target,
        account_context=account,
        account_password=PASSWORD,
        export_passphrase=PASSPHRASE,
        iterations=FAST,
    )
    assert result.domain("other").records >= 2

    # 磁盘只存密文
    raw = target.read_bytes()
    for secret_text in (
        "计算机学院党委",
        "本科生第一党支部",
        "计算机支部谈话备注秘密",
        "赵一明",
        "2024101",
    ):
        assert secret_text.encode("utf-8") not in raw

    archive = read_encrypted_archive(target, PASSPHRASE)
    party_payload = archive["domains"]["other"]["data"][PARTY_BRANCHES_FILE]
    assert party_payload["legacy_migrated"] is True
    assert set(party_payload["branches"]) == {cs_branch_id, ee_branch_id}
    assert party_payload["branches"][cs_branch_id]["org_path"] == "计算机学院党委"
    assert party_payload["branches"][ee_branch_id]["org_path"] == "电子工程学院党委"
    assert party_payload["members"][cs_branch_id]["sid:2024102"]["note"] == "计算机支部谈话备注秘密"
    assert party_payload["members"][ee_branch_id]["sid:2024103"]["since"] == "2026-03-15"

    # 将归档内党建载荷重新加密恢复到独立测试账户，校验无损往返
    restored_store = CryptoStore(root=tmp_path / "restored")
    restored_store.register("restored-user", PASSWORD)
    restored_roster = StudentStore(store=restored_store, username="restored-user")
    restored_roster.add("2024101", "赵一明", "CS-1")
    restored_roster.add("2024102", "钱二亮", "CS-1")
    restored_roster.add("2024103", "孙三清", "EE-1")
    save_user_json(restored_store, "restored-user", PARTY_BRANCHES_FILE, party_payload)

    ws = load_party_workspace(restored_store, "restored-user")
    assert len(ws.branches) == 2
    assert {b.org_path for b in ws.branches} == {"计算机学院党委", "电子工程学院党委"}
    cs_members = load_party_roster(restored_store, "restored-user", branch_id=cs_branch_id)
    assert {m.student_id: (m.stage, m.note, m.year, m.since) for m in cs_members} == {
        "2024101": ("入党积极分子", "", "2023-2024", ""),
        "2024102": ("预备党员", "计算机支部谈话备注秘密", "2024-2025", "2025-05-01"),
    }
    memberships = student_party_memberships(restored_store, "restored-user", "2024103")
    assert len(memberships) == 1
    assert memberships[0].branch_id == ee_branch_id
    assert memberships[0].stage == "发展对象"
    assert memberships[0].since == "2026-03-15"


def test_deidentified_report_outputs_party_counts_only_and_drops_per_student_party_fields(
    party_account,
    tmp_path,
):
    account, _cs_id, _ee_id = party_account
    target = tmp_path / "party_report.xlsx"
    export_deidentified_report(target, account_context=account)
    sheets = _cells(target)

    # 1) 「学生概况」不再逐生输出旧党建阶段与年份
    student_header = sheets["学生概况"][0]
    assert student_header == ["代号", "班级", "性别", "在册状态"]
    assert "党员发展阶段" not in student_header
    assert "发展年份" not in student_header

    # 2) 新增「党建汇总」工作表，仅按匿名支部代号和全库输出在册各阶段统计数
    assert "党建汇总" in sheets
    party_header, *party_rows = sheets["党建汇总"]
    assert party_header == [
        "统计范围",
        "支部代号",
        "团员",
        "入党积极分子",
        "发展对象",
        "预备党员",
        "中共党员",
        "已标记合计（条）",
    ]
    branch_rows = [row for row in party_rows if row[0] == "党支部"]
    assert len(branch_rows) == 2
    assert len({row[1] for row in branch_rows}) == 2
    for row in branch_rows:
        assert BRANCH_CODE_RE.match(row[1]), row[1]
    assert sorted(tuple(row[2:]) for row in branch_rows) == [
        (0, 0, 1, 0, 0, 1),
        (0, 1, 0, 1, 0, 2),
    ]
    summary_rows = [row for row in party_rows if row[0] == "全库汇总"]
    assert summary_rows == [["全库汇总", "全部合计（成员记录数）", 0, 1, 1, 1, 0, 3]]
    assert not any(row[0] == "待迁入旧记录" for row in party_rows)
    notice_map = {row[0]: row[1] for row in sheets["说明"][1:]}
    assert "成员记录数（条）" in str(notice_map.get("党建汇总口径") or "")

    # 3) 脱敏红线：全报表无姓名、学号、支部名称/组织路径自由文本、备注、发展年份/日期，且党建汇总无学生代号
    full_text = _text(sheets)
    for forbidden in (
        "赵一明",
        "钱二亮",
        "孙三清",
        "李四归",
        "2024101",
        "2024102",
        "2024103",
        "2024104",
        "计算机学院党委",
        "电子工程学院党委",
        "本科生第一党支部",
        "计算机支部谈话备注秘密",
        "电子支部思想汇报备注秘密",
        "归档学生支部备注秘密",
        "2025-05-01",
        "2026-03-15",
        "2023-07-01",
    ):
        assert forbidden not in full_text, forbidden
    party_sheet_text = _text({"党建汇总": sheets["党建汇总"]})
    assert CODE_RE.search(party_sheet_text) is None


def test_deidentified_report_legacy_only_outputs_aggregate_counts(tmp_path):
    store = CryptoStore(root=tmp_path / "legacy_only")
    session = store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2024201", "周旧一", "M-1")
    roster.add("2024202", "吴旧二", "M-1")
    roster.update("2024201", party_stage="团员", party_year="2022-2023")
    roster.update("2024202", party_stage="入党积极分子", party_year="2023-2024")
    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    account = ExportAccount(store=store, username=USER, vault=vault, session=session)

    target = tmp_path / "legacy_report.xlsx"
    export_deidentified_report(target, account_context=account)
    sheets = _cells(target)

    assert sheets["学生概况"][0] == ["代号", "班级", "性别", "在册状态"]
    assert sheets["党建汇总"][1:] == [
        ["全库汇总", "未建支部（旧版字段记录数）", 1, 1, 0, 0, 0, 2],
    ]
    assert "2022-2023" not in _text(sheets)
    assert "2023-2024" not in _text(sheets)
    assert "周旧一" not in _text(sheets)


def test_deidentified_report_redacts_pii_in_branch_labels(tmp_path):
    """组织路径或支部名称中夹带学生姓名、学号时，脱敏报表绝不泄漏任何身份信息或自由文本。"""
    store = CryptoStore(root=tmp_path / "pii_branch")
    session = store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2024998", "欧阳泄密", "SE-1")

    drafts = parse_branch_text(
        "欧阳泄密负责的计算机学院党委\n"
        "  2024998专属第一党支部\n"
    )
    assert len(drafts) == 1
    result = create_branches_and_migrate(store, USER, drafts, migrate_to_branch_id="")
    branch_id = result.branch_ids[0]
    set_party_stage_bulk(store, USER, ["2024998"], "中共党员", branch_id=branch_id)

    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    account = ExportAccount(store=store, username=USER, vault=vault, session=session)

    target = tmp_path / "pii_branch_report.xlsx"
    export_deidentified_report(target, account_context=account)
    sheets = _cells(target)
    full_text = _text(sheets)
    for forbidden in ("欧阳泄密", "2024998", "欧阳泄密负责的计算机学院党委", "2024998专属第一党支部"):
        assert forbidden not in full_text, forbidden

    party_rows = sheets["党建汇总"][1:]
    assert len(party_rows) == 2
    assert party_rows[0][0] == "党支部"
    assert BRANCH_CODE_RE.match(party_rows[0][1])
    assert party_rows[0][2:] == [0, 0, 0, 0, 1, 1]
    assert party_rows[1] == ["全库汇总", "全部合计（成员记录数）", 0, 0, 0, 0, 1, 1]


def test_deidentified_report_tracks_unmigrated_legacy_records_with_dedup(tmp_path):
    """建支部后暂不迁入时，单列待迁入旧记录并按已入支部与迁入标记去重，全库汇总不丢数也不重复计数。"""
    store = CryptoStore(root=tmp_path / "unmigrated_legacy")
    session = store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2024301", "甲待迁", "AI-1")
    roster.add("2024302", "乙待迁", "AI-1")
    roster.add("2024303", "丙归档", "AI-1")
    roster.update("2024301", party_stage="入党积极分子", party_year="2024-2025")
    roster.update("2024302", party_stage="预备党员", party_year="2024-2025")
    roster.update("2024303", party_stage="中共党员", party_year="2023-2024")
    roster.archive("2024303")

    drafts = parse_branch_text("人工智能学院党委\n  本科生第一党支部\n")
    res = create_branches_and_migrate(store, USER, drafts, migrate_to_branch_id="")
    branch_id = res.branch_ids[0]

    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    account = ExportAccount(store=store, username=USER, vault=vault, session=session)

    # 1) 只建支部、暂不迁入：待迁入行反映 2 名在册旧记录（归档不计），全库汇总同步反映 2 条
    r1 = tmp_path / "step1.xlsx"
    export_deidentified_report(r1, account_context=account)
    rows1 = _cells(r1)["党建汇总"][1:]
    assert [row[0] for row in rows1] == ["党支部", "待迁入旧记录", "全库汇总"]
    assert rows1[0][2:] == [0, 0, 0, 0, 0, 0]
    assert rows1[1] == ["待迁入旧记录", "旧版字段（未迁入）", 0, 1, 0, 1, 0, 2]
    assert rows1[2] == ["全库汇总", "全部合计（成员记录数）", 0, 1, 0, 1, 0, 2]

    # 2) 手动把 2024301 加入支部后：该生计入支部且从待迁入行去重，全库汇总仍为 2 条
    set_party_stage_bulk(store, USER, ["2024301"], "发展对象", branch_id=branch_id)
    r2 = tmp_path / "step2.xlsx"
    export_deidentified_report(r2, account_context=account)
    rows2 = _cells(r2)["党建汇总"][1:]
    assert [row[0] for row in rows2] == ["党支部", "待迁入旧记录", "全库汇总"]
    assert rows2[0][2:] == [0, 0, 1, 0, 0, 1]
    assert rows2[1] == ["待迁入旧记录", "旧版字段（未迁入）", 0, 0, 0, 1, 0, 1]
    assert rows2[2] == ["全库汇总", "全部合计（成员记录数）", 0, 0, 1, 1, 0, 2]

    # 3) 完成正式迁入后：待迁入旧记录行消失，且已迁入学生只计一次
    create_branches_and_migrate(store, USER, [], migrate_to_branch_id=branch_id)
    r3 = tmp_path / "step3.xlsx"
    export_deidentified_report(r3, account_context=account)
    rows3 = _cells(r3)["党建汇总"][1:]
    assert [row[0] for row in rows3] == ["党支部", "全库汇总"]
    assert rows3[0][2:] == [0, 0, 1, 1, 0, 2]
    assert rows3[1] == ["全库汇总", "全部合计（成员记录数）", 0, 0, 1, 1, 0, 2]


def test_deidentified_report_cross_branch_student_counted_per_branch_record(tmp_path):
    """同一在册学生加入多个支部时，各支部与全库汇总均按支部成员记录数（条）统计，且说明页明示口径。"""
    store = CryptoStore(root=tmp_path / "cross_branch")
    session = store.register(USER, PASSWORD)
    roster = StudentStore(store=store, username=USER)
    roster.add("2024401", "周双枝", "CS-2")
    roster.add("2024402", "吴跨阶", "CS-2")

    drafts = parse_branch_text(
        "计算机学院党委\n"
        "  本科生第一党支部\n"
        "  研究生第二党支部\n"
    )
    assert len(drafts) == 2
    res = create_branches_and_migrate(store, USER, drafts, migrate_to_branch_id="")
    b1, b2 = res.branch_ids

    # 2024401 在两个支部均标为中共党员；2024402 在两支部处于不同阶段
    set_party_stage_bulk(store, USER, ["2024401"], "中共党员", branch_id=b1)
    set_party_stage_bulk(store, USER, ["2024401"], "中共党员", branch_id=b2)
    set_party_stage_bulk(store, USER, ["2024402"], "入党积极分子", branch_id=b1)
    set_party_stage_bulk(store, USER, ["2024402"], "预备党员", branch_id=b2)

    vault = SensitiveVault(store, USER)
    vault.unlock(PASSWORD)
    account = ExportAccount(store=store, username=USER, vault=vault, session=session)

    target = tmp_path / "cross_branch_report.xlsx"
    export_deidentified_report(target, account_context=account)
    sheets = _cells(target)

    header, *party_rows = sheets["党建汇总"]
    assert header[-1] == "已标记合计（条）"
    branch_rows = [row for row in party_rows if row[0] == "党支部"]
    assert len(branch_rows) == 2
    assert sorted(tuple(row[2:]) for row in branch_rows) == [
        (0, 0, 0, 1, 1, 2),
        (0, 1, 0, 0, 1, 2),
    ]
    summary_rows = [row for row in party_rows if row[0] == "全库汇总"]
    assert summary_rows == [["全库汇总", "全部合计（成员记录数）", 0, 1, 0, 1, 2, 4]]

    notice_map = {row[0]: row[1] for row in sheets["说明"][1:]}
    assert "成员记录数（条）" in str(notice_map.get("党建汇总口径") or "")
    assert "分别计 1 条" in str(notice_map.get("党建汇总口径") or "")
    full_text = _text(sheets)
    for forbidden in ("周双枝", "吴跨阶", "2024401", "2024402", "计算机学院党委", "本科生第一党支部", "研究生第二党支部"):
        assert forbidden not in full_text, forbidden


def test_corrupt_party_branches_aborts_archive_and_report(party_account, tmp_path):
    account, _cs_id, _ee_id = party_account
    path = user_file(account.store, USER, PARTY_BRANCHES_FILE)
    assert path is not None
    # 写入结构非法但可解密的党建载荷，验证结构校验中止导出并保护原目标文件
    save_user_json(account.store, USER, PARTY_BRANCHES_FILE, {"schema": 999, "branches": "bad"})

    enc_target = tmp_path / "keep.enc"
    enc_target.write_bytes(b"KEEP-ENC")
    with pytest.raises(FullExportError) as enc_err:
        export_encrypted_archive(
            enc_target,
            account_context=account,
            account_password=PASSWORD,
            export_passphrase=PASSPHRASE,
            iterations=FAST,
        )
    assert enc_err.value.domain == "other"
    assert enc_target.read_bytes() == b"KEEP-ENC"

    xlsx_target = tmp_path / "keep.xlsx"
    xlsx_target.write_bytes(b"KEEP-XLSX")
    with pytest.raises(FullExportError) as xlsx_err:
        export_deidentified_report(xlsx_target, account_context=account)
    assert xlsx_err.value.domain == "other"
    assert xlsx_target.read_bytes() == b"KEEP-XLSX"
