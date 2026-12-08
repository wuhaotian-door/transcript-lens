"""把辅导员粘贴的党组织文本离线解析成待确认的支部草稿。

纯函数模块：零 Qt、零网络、零落盘，只把文本变成 ``BranchDraft`` 列表交给确认弹窗。

识别规则（黑板 v43 §3.1.2）：

* 层级线索按优先级：缩进 / 树形符（├ └ │ ─ 等）所在列 → 多级编号样式
  （一、 / （一） / 1. / 1.1 / (1) / ① / 项目符号）→ 同层时按名称语义
  （党委 > 党总支 > 党支部）推断上下级。
* 党委 / 党总支只作为上级层级标签写进 ``org_path``，不生成支部草稿；
  只有末级基层组织（党支部 / 联合党支部 / 临时党支部，或有上级的树形叶子）
  才生成可勾选的草稿。
* 孤立党委、上下级颠倒、支部套支部、疑似循环、缩进不对齐、重复行、
  名称无法识别等节点一律 ``ambiguous=True`` 且 ``default_checked=False``，
  原因写进 ``ambiguous_reason``，由人工确认后才落盘。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

ORG_PATH_SEPARATOR = " / "
MAX_LINES = 5000
MAX_NAME_LENGTH = 64

KIND_COMMITTEE = "committee"   # 党委 / 党工委 / 党组
KIND_GENERAL = "general"       # 党总支
KIND_BRANCH = "branch"         # 党支部 / 联合党支部 / 临时党支部
KIND_GROUP = "group"           # 党小组
KIND_UNKNOWN = "unknown"

# 语义层级：数字越小越靠上；未知名称不参与语义推断。
_SEMANTIC_LEVEL = {KIND_COMMITTEE: 0, KIND_GENERAL: 1, KIND_BRANCH: 2, KIND_GROUP: 3}

_TREE_GLYPHS = frozenset("├└│─┌┐┘┬┴┼┣┗┃━┏┓┛┳┻╋╰╭╮╯┊┆┄┈╠╚║═")
_BULLET_GLYPHS = frozenset("-*•·+●○■□◆◇▪▫►▶")
_INVISIBLE = dict.fromkeys(map(ord, "\ufeff\u200b\u200c\u200d\u2060"), None)
_CN_NUM = "一二三四五六七八九十百零〇两"

_NUMBERING_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"^[（(]\s*[{_CN_NUM}]+\s*[)）]\s*"), "cn_paren"),
    (re.compile(r"^[（(]\s*\d+\s*[)）]\s*"), "arabic_paren"),
    (re.compile(rf"^[{_CN_NUM}]+\s*[、.．]\s*"), "cn"),
    (re.compile(r"^[①-⑳⑴-⒇]\s*"), "circled"),
    (re.compile(r"^\d+(?:[.．]\d+)+[.．、]?\s*"), "dotted"),
    (re.compile(r"^\d+\s*[.．、]\s*"), "dotted"),
    (re.compile(r"^\d+\s*[)）]\s*"), "arabic_paren"),
)
_INLINE_PATH_SPLIT = re.compile(r"\s*(?:>|＞|→|/|／|»|》)\s*")
_TRAILING_PUNCT = "：:；;，,。、"


@dataclass(frozen=True)
class BranchDraft:
    """确认弹窗里的一行支部草稿（字段已冻结，见黑板 v43 §3.1.2）。"""

    temp_id: str
    name: str
    org_path: str
    parent_org: str
    ambiguous: bool
    ambiguous_reason: str
    default_checked: bool


@dataclass(eq=False)
class _Node:
    line_no: int
    name: str
    kind: str
    column: int
    style: tuple[str, int]
    parent: _Node | None = None
    children: list[_Node] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    has_structural_child: bool = False

    def ancestors(self) -> list[_Node]:
        chain: list[_Node] = []
        node = self.parent
        while node is not None:
            chain.append(node)
            node = node.parent
        chain.reverse()
        return chain


def classify_org_name(name: str) -> str:
    """按名称判断组织类别（党委 / 党总支 / 党支部 / 党小组 / 未知）。"""
    text = re.sub(r"\s+", "", name)
    if "党小组" in text or text.endswith("小组"):
        return KIND_GROUP
    if "总支" in text:
        return KIND_GENERAL
    if "支部" in text or re.search(r"(?:党|联合|临时)支$", text):
        return KIND_BRANCH
    if any(word in text for word in ("党委", "党工委", "党组", "委员会")):
        return KIND_COMMITTEE
    return KIND_UNKNOWN


def _char_width(char: str) -> int:
    if char == "\t":
        return 4
    return 2 if unicodedata.east_asian_width(char) in ("F", "W") else 1


def _normalize_line(raw: str) -> str:
    line = raw.translate(_INVISIBLE).replace("\u00a0", " ").rstrip()
    return line


def _split_prefix(line: str) -> tuple[int, str, bool]:
    """拆出缩进/树形符所在列，返回 (列宽, 余下文本, 是否含树形符)。"""
    column = 0
    has_tree = False
    index = 0
    while index < len(line):
        char = line[index]
        if char.isspace():
            column += _char_width(char)
        elif char in _TREE_GLYPHS:
            column += 1
            has_tree = True
        else:
            break
        index += 1
    return column, line[index:], has_tree


def _strip_numbering(text: str) -> tuple[str, tuple[str, int]]:
    """剥掉编号或项目符号，返回 (正文, 编号样式)。"""
    if text and text[0] in _BULLET_GLYPHS:
        return text.lstrip("".join(_BULLET_GLYPHS)).lstrip(), ("bullet", 0)
    for pattern, style in _NUMBERING_PATTERNS:
        match = pattern.match(text)
        if match is None:
            continue
        rest = text[match.end():]
        if style == "dotted":
            segments = len(re.findall(r"\d+", match.group(0)))
            return rest, ("dotted", segments)
        return rest, (style, 0)
    return text, ("none", 0)


def _clean_name(text: str) -> str:
    name = re.sub(r"\s+", " ", text).strip().rstrip(_TRAILING_PUNCT).strip()
    return name


def _name_key(name: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name))


class _Builder:
    def __init__(self) -> None:
        self.nodes: list[_Node] = []
        self.stack: list[_Node] = []
        self.style_order: dict[tuple[str, int], int] = {}
        self.columns_seen: set[int] = set()

    def _style_rank(self, style: tuple[str, int]) -> int:
        if style not in self.style_order:
            self.style_order[style] = len(self.style_order)
        return self.style_order[style]

    def _is_ancestor(self, entry: _Node, node: _Node) -> bool:
        if entry.column != node.column:
            return entry.column < node.column
        entry_rank, node_rank = self._style_rank(entry.style), self._style_rank(node.style)
        if entry_rank != node_rank:
            return entry_rank < node_rank
        # 结构完全同层：只在名称语义明确上级时才挂到它下面。
        entry_level = _SEMANTIC_LEVEL.get(entry.kind)
        node_level = _SEMANTIC_LEVEL.get(node.kind)
        if entry_level is None or node_level is None:
            return False
        # 入口已经用缩进/编号挂过下级，说明原文层级是显式的，同层就是兄弟。
        if entry.has_structural_child:
            return False
        return entry.kind in (KIND_COMMITTEE, KIND_GENERAL) and entry_level < node_level

    def add_line(self, line_no: int, column: int, style: tuple[str, int], names: list[str]) -> None:
        self._style_rank(style)
        first = _Node(line_no, names[0], classify_org_name(names[0]), column, style)
        misaligned = False
        while self.stack and not self._is_ancestor(self.stack[-1], first):
            popped = self.stack.pop()
            if popped.column > column and (not self.stack or self.stack[-1].column < column):
                misaligned = column not in self.columns_seen
        self.columns_seen.add(column)
        parent = self.stack[-1] if self.stack else None
        if parent is not None and (parent.column, parent.style) != (column, style):
            parent.has_structural_child = True
        if misaligned and parent is not None:
            first.reasons.append("缩进与上方各级都不对齐，归属不明")
        self._attach(first, parent)
        last = first
        for extra in names[1:]:
            node = _Node(line_no, extra, classify_org_name(extra), column, style)
            self._attach(node, last)
            last = node
        self.stack.append(last)

    def _attach(self, node: _Node, parent: _Node | None) -> None:
        node.parent = parent
        if parent is not None:
            parent.children.append(node)
        self.nodes.append(node)


def _structure_reasons(node: _Node) -> list[str]:
    reasons = list(node.reasons)
    parent = node.parent
    if parent is not None:
        if parent.kind == KIND_BRANCH and node.kind == KIND_BRANCH:
            reasons.append(f"支部下又嵌套支部（上级为「{parent.name}」），归属不明")
        elif parent.kind in (KIND_BRANCH, KIND_GROUP) and node.kind in (KIND_COMMITTEE, KIND_GENERAL):
            reasons.append(f"上下级颠倒：党委或党总支挂在「{parent.name}」之下")
        elif parent.kind == KIND_GENERAL and node.kind == KIND_COMMITTEE:
            reasons.append(f"上下级颠倒：党委挂在党总支「{parent.name}」之下")
        elif parent.kind == KIND_GROUP:
            reasons.append(f"上级「{parent.name}」是党小组，不能下设组织")
    ancestor_keys = {_name_key(item.name) for item in node.ancestors()}
    if _name_key(node.name) in ancestor_keys:
        reasons.append("与上级组织同名，疑似循环归属")
    return reasons


def _draft_reasons(node: _Node) -> list[str] | None:
    """返回该节点生成草稿时的歧义原因；None 表示它只是层级标签，不生成草稿。"""
    leaf = not node.children
    if node.kind == KIND_BRANCH:
        return []
    if node.kind == KIND_GROUP:
        return ["党小组不是基层党支部，请确认是否单独建为支部"]
    if node.kind in (KIND_COMMITTEE, KIND_GENERAL):
        if leaf:
            label = "党总支" if node.kind == KIND_GENERAL else "党委"
            return [f"孤立{label}：下方未识别到任何支部，默认只作上级层级"]
        return None
    if leaf:
        if node.parent is None:
            return ["名称未含“支部”字样且没有上级组织，无法确认是否为党支部"]
        return []
    return None


def parse_branch_text(raw_text: str | None) -> list[BranchDraft]:
    """把粘贴文本解析成支部草稿列表（按原文行序）；空输入返回空列表。"""
    if raw_text is None:
        return []
    if not isinstance(raw_text, str):
        raise TypeError("组织文本须为字符串。")
    lines = raw_text.splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f"粘贴内容超过 {MAX_LINES} 行，请分批粘贴。")

    builder = _Builder()
    for line_no, raw in enumerate(lines, start=1):
        line = _normalize_line(raw)
        if not line.strip():
            continue
        column, body, _ = _split_prefix(line)
        body, style = _strip_numbering(body.strip())
        parts = [_clean_name(part) for part in _INLINE_PATH_SPLIT.split(body)]
        names = [part for part in parts if part and not re.fullmatch(r"[\d\W_]+", part)]
        if not names:
            continue
        builder.add_line(line_no, column, style, names)

    drafts: list[BranchDraft] = []
    seen: dict[tuple[str, str], int] = {}
    flagged: set[int] = set()
    for node in builder.nodes:
        if _structure_reasons(node):
            flagged.add(id(node))
    for node in builder.nodes:
        draft_reasons = _draft_reasons(node)
        if draft_reasons is None:
            continue
        ancestors = node.ancestors()
        reasons = _structure_reasons(node) + draft_reasons
        for ancestor in ancestors:
            if id(ancestor) in flagged:
                reasons.append(f"上级组织「{ancestor.name}」层级待确认")
                break
        if len(node.name) > MAX_NAME_LENGTH:
            reasons.append(f"名称超过 {MAX_NAME_LENGTH} 字，疑似整段文字误粘")
        org_path = ORG_PATH_SEPARATOR.join(item.name for item in ancestors)
        key = (ORG_PATH_SEPARATOR.join(_name_key(item.name) for item in ancestors), _name_key(node.name))
        if key in seen:
            reasons.append(f"与第 {seen[key]} 行同一上级下的同名支部重复")
        else:
            seen[key] = node.line_no
        ambiguous = bool(reasons)
        drafts.append(
            BranchDraft(
                temp_id=f"draft-{len(drafts) + 1:03d}",
                name=node.name,
                org_path=org_path,
                parent_org=node.parent.name if node.parent is not None else "",
                ambiguous=ambiguous,
                ambiguous_reason="；".join(dict.fromkeys(reasons)),
                default_checked=not ambiguous,
            )
        )
    return drafts
