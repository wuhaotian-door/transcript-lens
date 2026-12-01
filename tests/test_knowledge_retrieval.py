"""制度提示词的范围、来源、未命中和离线检索回归。"""

import builtins
from datetime import date, timedelta

import pytest

from core import knowledge
from core.crypto_store import CryptoStore
from core.knowledge import FILE, MODEL_ID, KnowledgeLibrary, build_policy_prompt
from core.user_store import save_user_json, user_file

USER = "合成制度账号"
SCOPE = {"school": "合成学校", "year": "2025-2026"}


@pytest.fixture
def store(tmp_path):
    store = CryptoStore(tmp_path, iterations=2000)
    store.register(USER, "Synthetic-policy-202!")
    return store


def _doc(title, text, **fields):
    return {
        "title": title, "source": "合成教务处", **SCOPE, "indexed": "2025-10-01",
        "chunks": [{"location": "第 1 段", "text": text}],
        **fields,
    }


def _seed(store, *docs):
    save_user_json(store, USER, FILE, {
        "scope": SCOPE,
        "documents": {str(number): doc for number, doc in enumerate(docs)},
    })


def _sections(prompt):
    head, rest = prompt.split("【与问题相关的制度摘录】\n")
    excerpts, rules = rest.split("\n【使用要求】\n")
    return head, excerpts, rules


def test_prompt_uses_effective_policy_versions_and_cites_excerpts(store):
    docs = [
        _doc("奖学金办法", "通用奖学金依据", year="通用"),
        _doc("奖学金办法", "旧奖学金依据", indexed="2025-09-01"),
        _doc("奖学金办法", "奖学金复核应提交书面申请。" + "正文" * 260),
        _doc("已过期规则", "奖学金过期内容", end="2001-01-01"),
        _doc("尚未生效规则", "奖学金未来内容", start=(date.today() + timedelta(days=1)).isoformat()),
        _doc("外校规则", "外校奖学金", school="另一所学校"),
        _doc("其他学年", "另一年奖学金", year="2023-2024"),
    ]
    _seed(store, *docs)
    directory, excerpts, rules = _sections(build_policy_prompt(store, USER, "奖学金复核", semantic=False))

    expected_text = docs[2]["chunks"][0]["text"]
    assert directory == "【本机制度库目录】\n《奖学金办法》（合成教务处 · 2025-2026）" + expected_text[:80] + "\n"
    assert excerpts == "[1] 《奖学金办法》第 1 段（合成教务处）\n" + expected_text[:420]
    assert "不得编造条款" in rules


def test_prompt_limits_directory_and_uses_weak_positive_lexical_fallback(store):
    _seed(store, *[_doc(f"测试条例{i:02d}", f"appeal article {i}") for i in range(15)])
    directory, excerpts, _ = _sections(build_policy_prompt(
        store, USER, "appeal grade deadline adviser form check submit", semantic=True,
    ))
    assert directory.count("《测试条例") == 12
    assert "[3]" in excerpts and "[4]" not in excerpts
    _, capped, _ = _sections(build_policy_prompt(
        store, USER, "appeal grade deadline adviser form check submit", semantic=False, limit=2,
    ))
    assert "[2]" in capped and "[3]" not in capped


def test_prompt_no_match_only_lists_documents_and_does_not_echo_student_input(store):
    _seed(store, _doc("奖学金办法", "可以在公布后申请复核。"))
    question = "王某某 24201409 robotics"
    prompt = build_policy_prompt(store, USER, question, semantic=False)
    directory, excerpts, rules = _sections(prompt)
    assert "《奖学金办法》" in directory
    assert excerpts == "未检索到直接相关条款。"
    assert "依据不足" in rules and "常规做法" in rules
    assert "王某某" not in prompt and "24201409" not in prompt


def test_lexical_retrieval_does_not_check_or_import_semantic_runtime(store, monkeypatch):
    _seed(store, _doc("就业指导", "就业手续详细流程", model=MODEL_ID))
    imported = []
    original_import = builtins.__import__

    def tracked_import(name, *args, **kwargs):
        if name == "onnxruntime" or name.startswith("onnxruntime."):
            imported.append(name)
        return original_import(name, *args, **kwargs)

    def runtime_check(*_args, **_kwargs):
        pytest.fail("词法检索不应检查或加载语义运行时")

    with monkeypatch.context() as scoped:
        scoped.setattr(builtins, "__import__", tracked_import)
        scoped.setattr(knowledge, "installed", runtime_check)
        assert KnowledgeLibrary(store, USER).search_lexical("就业")[0]["text"] == "就业手续详细流程"
        assert "[1] 《就业指导》" in build_policy_prompt(store, USER, "就业", semantic=False)
    assert not imported


def test_semantic_prompt_preserves_existing_vector_search(store, monkeypatch):
    _seed(store, _doc("申请援助", "", model=MODEL_ID, chunks=[
        {"location": "第 2 段", "text": "特殊困难可申请临时援助。", "vector": [1.0, 0.0]},
    ]))
    encoded = []

    class EmbeddedQuery:
        def __init__(self, _root):
            pass

        def encode(self, texts, *, query):
            assert query
            encoded.extend(texts)
            return [[1.0, 0.0]]

    monkeypatch.setattr(knowledge, "installed", lambda *_: True)
    monkeypatch.setattr(knowledge, "Embedder", EmbeddedQuery)
    question = "urgent hardship"
    assert "未检索到直接相关条款" in build_policy_prompt(store, USER, question, semantic=False)
    assert "[1] 《申请援助》第 2 段" in build_policy_prompt(store, USER, question)
    assert encoded == [question]


def test_empty_library_has_fixed_fallback(store):
    assert build_policy_prompt(store, USER, "制度") == (
        "【本机制度库目录】\n本机尚未导入学校规章，请明确说明依据不足，不要编造条款。"
    )


def test_damaged_registry_returns_fallback_without_private_query(store):
    _seed(store, _doc("一条制度", "合成内容"))
    user_file(store, USER, FILE).write_bytes(b"damaged encrypted file")
    for semantic in (True, False):
        prompt = build_policy_prompt(store, USER, "个人学号 24012345", semantic=semantic)
        assert "本机制度库暂时无法读取" in prompt and "依据不足" in prompt
        assert "24012345" not in prompt


def test_nonempty_library_reports_when_no_documents_apply_to_current_scope(store):
    _seed(store, _doc("外校办法", "奖学金规则。", school="外校"))
    directory, excerpts, _ = _sections(build_policy_prompt(store, USER, "奖学金", semantic=False))
    assert "当前学校和学年没有生效的学校规章。" in directory
    assert "《外校办法》" not in directory
    assert "未检索到直接相关条款" in excerpts
