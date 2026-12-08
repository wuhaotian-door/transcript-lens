"""党建多级组织离线文本解析器（v2.2.0 B1）的行为测试。"""

from __future__ import annotations

import dataclasses

import pytest

from core.party_branch_parser import (
    BranchDraft,
    ORG_PATH_SEPARATOR,
    classify_org_name,
    parse_branch_text,
)


def _by_name(drafts: list[BranchDraft]) -> dict[str, BranchDraft]:
    return {draft.name: draft for draft in drafts}


def _clean(drafts: list[BranchDraft]) -> list[BranchDraft]:
    return [draft for draft in drafts if not draft.ambiguous]


def test_branch_draft_fields_are_frozen_contract() -> None:
    names = [item.name for item in dataclasses.fields(BranchDraft)]
    assert names == [
        "temp_id", "name", "org_path", "parent_org",
        "ambiguous", "ambiguous_reason", "default_checked",
    ]
    draft = parse_branch_text("第一党支部")[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        draft.name = "x"  # type: ignore[misc]


@pytest.mark.parametrize("raw", [None, "", "   ", "\n\n\t\n", "\u3000\u3000\r\n  \r\n", "\ufeff\u200b\n", "├──\n│\n└─", "1.\n2、\n- \n*"])
def test_empty_and_blank_inputs_return_no_drafts(raw: str | None) -> None:
    assert parse_branch_text(raw) == []


def test_non_string_input_rejected() -> None:
    with pytest.raises(TypeError):
        parse_branch_text(123)  # type: ignore[arg-type]


def test_too_many_lines_rejected() -> None:
    with pytest.raises(ValueError):
        parse_branch_text("第一党支部\n" * 5001)


def test_indented_tree_committee_is_label_only() -> None:
    raw = (
        "计算机学院党委\n"
        "    本科生党总支\n"
        "        本科生第一党支部\n"
        "        本科生第二党支部\n"
        "    研究生党总支\n"
        "        研究生第一党支部\n"
        "    教工联合党支部\n"
    )
    drafts = parse_branch_text(raw)
    assert [d.name for d in drafts] == [
        "本科生第一党支部", "本科生第二党支部", "研究生第一党支部", "教工联合党支部",
    ]
    by_name = _by_name(drafts)
    assert by_name["本科生第一党支部"].org_path == f"计算机学院党委{ORG_PATH_SEPARATOR}本科生党总支"
    assert by_name["本科生第一党支部"].parent_org == "本科生党总支"
    assert by_name["教工联合党支部"].org_path == "计算机学院党委"
    assert by_name["教工联合党支部"].parent_org == "计算机学院党委"
    assert all(not d.ambiguous and d.default_checked and d.ambiguous_reason == "" for d in drafts)
    assert [d.temp_id for d in drafts] == ["draft-001", "draft-002", "draft-003", "draft-004"]


def test_box_drawing_tree() -> None:
    raw = (
        "信息学院党委\n"
        "├── 本科生党总支\n"
        "│   ├── 本科生第一党支部\n"
        "│   └── 本科生第二党支部\n"
        "└── 临时党支部\n"
    )
    by_name = _by_name(parse_branch_text(raw))
    assert set(by_name) == {"本科生第一党支部", "本科生第二党支部", "临时党支部"}
    assert by_name["本科生第二党支部"].org_path == f"信息学院党委{ORG_PATH_SEPARATOR}本科生党总支"
    assert by_name["临时党支部"].org_path == "信息学院党委"
    assert all(d.default_checked for d in by_name.values())


def test_tabs_and_fullwidth_spaces_indentation() -> None:
    raw = "经管学院党委\n\t会计党支部\n\u3000\u3000金融党支部\n"
    drafts = parse_branch_text(raw)
    assert [(d.name, d.org_path) for d in drafts] == [("会计党支部", "经管学院党委"), ("金融党支部", "经管学院党委")]


def test_chinese_and_arabic_multilevel_numbering() -> None:
    raw = (
        "一、机械学院党委\n"
        "（一）本科生党总支\n"
        "1. 机制第一党支部\n"
        "2. 机制第二党支部\n"
        "（二）研究生党总支\n"
        "1. 研究生党支部\n"
        "二、材料学院党委\n"
        "（一）材料党支部\n"
    )
    by_path = {(d.org_path, d.name): d for d in parse_branch_text(raw)}
    sep = ORG_PATH_SEPARATOR
    assert set(by_path) == {
        (f"机械学院党委{sep}本科生党总支", "机制第一党支部"),
        (f"机械学院党委{sep}本科生党总支", "机制第二党支部"),
        (f"机械学院党委{sep}研究生党总支", "研究生党支部"),
        ("材料学院党委", "材料党支部"),
    }
    assert all(not d.ambiguous for d in by_path.values())


def test_dotted_numbering_levels() -> None:
    raw = "1 化工学院党委\n1.1 化工党总支\n1.1.1 化工一支部\n1.1.2 化工二支部\n1.2 应化党支部\n2. 环境学院党委\n2.1 环境党支部\n"
    raw = raw.replace("1 化工学院党委", "1. 化工学院党委")
    by_name = _by_name(parse_branch_text(raw))
    sep = ORG_PATH_SEPARATOR
    assert by_name["化工一支部"].org_path == f"化工学院党委{sep}化工党总支"
    assert by_name["化工二支部"].parent_org == "化工党总支"
    assert by_name["应化党支部"].org_path == "化工学院党委"
    assert by_name["环境党支部"].org_path == "环境学院党委"
    assert all(not d.ambiguous for d in by_name.values())


def test_bullets_nest_under_plain_heading() -> None:
    raw = "外语学院党委\n- 英语党支部\n* 日语党支部\n• 法语党支部\n"
    drafts = parse_branch_text(raw)
    assert [(d.name, d.org_path) for d in drafts] == [
        ("英语党支部", "外语学院党委"), ("日语党支部", "外语学院党委"), ("法语党支部", "外语学院党委"),
    ]


def test_flat_lines_inferred_by_name_semantics() -> None:
    raw = "数学学院党委\n本科生党总支\n数学第一党支部\n数学第二党支部\n研究生党总支\n数学研究生党支部\n"
    by_name = _by_name(parse_branch_text(raw))
    sep = ORG_PATH_SEPARATOR
    assert by_name["数学第二党支部"].org_path == f"数学学院党委{sep}本科生党总支"
    assert by_name["数学研究生党支部"].org_path == f"数学学院党委{sep}研究生党总支"
    assert len(by_name) == 3 and all(d.default_checked for d in by_name.values())


def test_inline_path_separators() -> None:
    raw = "物理学院党委 > 本科生党总支 > 物理第一党支部\n物理学院党委／物理第二党支部\n"
    drafts = parse_branch_text(raw)
    sep = ORG_PATH_SEPARATOR
    assert [(d.name, d.org_path, d.parent_org) for d in drafts] == [
        ("物理第一党支部", f"物理学院党委{sep}本科生党总支", "本科生党总支"),
        ("物理第二党支部", "物理学院党委", "物理学院党委"),
    ]


def test_flat_branch_list_without_parent_is_checked() -> None:
    drafts = parse_branch_text("第一党支部\n第二党支部\n\n第三联合党支部\n")
    assert [d.name for d in drafts] == ["第一党支部", "第二党支部", "第三联合党支部"]
    assert all(d.org_path == "" and d.parent_org == "" and d.default_checked for d in drafts)


def test_same_name_under_different_parents_get_independent_drafts() -> None:
    raw = "文学院党委\n  本科生党支部\n历史学院党委\n  本科生党支部\n"
    drafts = parse_branch_text(raw)
    assert [(d.name, d.org_path) for d in drafts] == [("本科生党支部", "文学院党委"), ("本科生党支部", "历史学院党委")]
    assert drafts[0].temp_id != drafts[1].temp_id
    assert all(not d.ambiguous for d in drafts)


def test_duplicate_line_under_same_parent_is_flagged() -> None:
    raw = "艺术学院党委\n  美术党支部\n  美术 党支部\n"
    first, second = parse_branch_text(raw)
    assert not first.ambiguous and first.default_checked
    assert second.ambiguous and not second.default_checked
    assert "第 2 行" in second.ambiguous_reason and "重复" in second.ambiguous_reason


def test_isolated_committee_and_general_branch_flagged() -> None:
    (only,) = parse_branch_text("体育学院党委\n")
    assert only.ambiguous and not only.default_checked
    assert "孤立党委" in only.ambiguous_reason
    # 同层按语义把党总支挂到党委下：党委成为标签，党总支下无支部 → 孤立党总支。
    (general,) = parse_branch_text("体育学院党委\n音乐学院党总支\n")
    assert general.name == "音乐学院党总支" and general.org_path == "体育学院党委"
    assert general.ambiguous and "孤立党总支" in general.ambiguous_reason


def test_trailing_isolated_committee_after_tree() -> None:
    raw = "法学院党委\n  法学党支部\n马克思主义学院党委\n"
    by_name = _by_name(parse_branch_text(raw))
    assert by_name["法学党支部"].default_checked
    assert by_name["马克思主义学院党委"].ambiguous
    assert "孤立党委" in by_name["马克思主义学院党委"].ambiguous_reason


def test_branch_nested_under_branch_flagged() -> None:
    raw = "生命学院党委\n  生物党支部\n    生物第二党支部\n"
    by_name = _by_name(parse_branch_text(raw))
    child = by_name["生物第二党支部"]
    assert child.ambiguous and not child.default_checked
    assert "支部下又嵌套支部" in child.ambiguous_reason
    assert child.parent_org == "生物党支部"


def test_inverted_levels_flag_descendants() -> None:
    raw = "建筑党支部\n  建筑学院党委\n    建筑第一党支部\n"
    by_name = _by_name(parse_branch_text(raw))
    assert "上下级颠倒" in by_name["建筑第一党支部"].ambiguous_reason or "层级待确认" in by_name["建筑第一党支部"].ambiguous_reason
    assert not by_name["建筑第一党支部"].default_checked
    raw2 = "城建党总支\n  城建学院党委\n    城建党支部\n"
    leaf = _by_name(parse_branch_text(raw2))["城建党支部"]
    assert leaf.ambiguous and "层级待确认" in leaf.ambiguous_reason


def test_cycle_like_self_ancestor_flagged() -> None:
    raw = "能源学院党委\n  能源党总支\n    能源学院党委\n      能源党支部\n"
    drafts = parse_branch_text(raw)
    leaf = _by_name(drafts)["能源党支部"]
    assert leaf.ambiguous and not leaf.default_checked
    assert "层级待确认" in leaf.ambiguous_reason


def test_cycle_on_branch_itself_flagged() -> None:
    raw = "测绘党支部\n  测绘党支部\n"
    drafts = parse_branch_text(raw)
    assert drafts[1].ambiguous and "循环" in drafts[1].ambiguous_reason


def test_unknown_root_leaf_flagged_but_unknown_child_accepted() -> None:
    raw = "随便写的一行\n地理学院党委\n  地信一班\n"
    by_name = _by_name(parse_branch_text(raw))
    assert by_name["随便写的一行"].ambiguous
    assert "支部" in by_name["随便写的一行"].ambiguous_reason
    assert not by_name["地信一班"].ambiguous and by_name["地信一班"].org_path == "地理学院党委"


def test_unknown_intermediate_node_is_label() -> None:
    raw = "电子学院党委\n  本科生\n    电子第一党支部\n"
    drafts = parse_branch_text(raw)
    assert [(d.name, d.org_path) for d in drafts] == [("电子第一党支部", f"电子学院党委{ORG_PATH_SEPARATOR}本科生")]
    assert drafts[0].default_checked


def test_party_group_flagged() -> None:
    raw = "药学党支部\n  第一党小组\n"
    by_name = _by_name(parse_branch_text(raw))
    assert by_name["药学党支部"].default_checked
    assert by_name["第一党小组"].ambiguous and "党小组" in by_name["第一党小组"].ambiguous_reason


def test_misaligned_indentation_flagged() -> None:
    raw = "土木学院党委\n    结构党总支\n        结构党支部\n  岩土党支部\n"
    by_name = _by_name(parse_branch_text(raw))
    assert by_name["结构党支部"].default_checked
    rock = by_name["岩土党支部"]
    assert rock.ambiguous and "不对齐" in rock.ambiguous_reason
    assert rock.parent_org == "土木学院党委"


def test_overlong_name_flagged() -> None:
    long_name = "这是一段被误粘进来的很长很长的说明文字" * 4 + "党支部"
    draft = parse_branch_text(long_name)[0]
    assert draft.ambiguous and "超过" in draft.ambiguous_reason


def test_crlf_bom_zero_width_and_trailing_punctuation() -> None:
    raw = "\ufeff化学学院党委：\r\n  \u200b化学第一党支部；\r\n  化学第二党支部。\r\n"
    drafts = parse_branch_text(raw)
    assert [(d.name, d.org_path) for d in drafts] == [("化学第一党支部", "化学学院党委"), ("化学第二党支部", "化学学院党委")]


def test_ambiguous_always_unchecked_with_reason() -> None:
    raw = (
        "孤立学院党委\n"
        "某学院党委\n  甲党支部\n    乙党支部\n  甲党支部\n"
        "无名称一行\n"
    )
    drafts = parse_branch_text(raw)
    assert drafts
    for draft in drafts:
        assert draft.ambiguous == (not draft.default_checked)
        assert bool(draft.ambiguous_reason) == draft.ambiguous
        assert "\n" not in draft.ambiguous_reason


def test_parser_is_deterministic_and_pure() -> None:
    raw = "测试学院党委\n  测试党支部\n"
    assert parse_branch_text(raw) == parse_branch_text(raw)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("计算机学院党委", "committee"),
        ("校机关党工委", "committee"),
        ("本科生党总支", "general"),
        ("本科生第一党支部", "branch"),
        ("教工联合党支部", "branch"),
        ("临时党支部", "branch"),
        ("第一党小组", "group"),
        ("计算机学院", "unknown"),
    ],
)
def test_classify_org_name(name: str, kind: str) -> None:
    assert classify_org_name(name) == kind


def test_module_has_no_qt_or_network_imports() -> None:
    import core.party_branch_parser as module

    source = open(module.__file__, encoding="utf-8").read()
    for banned in ("PySide6", "requests", "httpx", "urllib", "socket", "open("):
        assert banned not in source
