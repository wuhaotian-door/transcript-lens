# -*- coding: utf-8 -*-
"""模型下载器多镜像回退回归：复用 core.updater，模型模块仍保持零 HTTP import。"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import http.server
import re
import threading
from pathlib import Path

from core import updater as U
from core.ai import model_downloader as MD

REPO_ROOT = Path(__file__).resolve().parents[1]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@contextlib.contextmanager
def serve(files: dict[str, bytes]):
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            hits.append(self.path)
            body = files.get(self.path)
            if body is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", hits
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_model_downloader_has_no_http_imports() -> None:
    source = (REPO_ROOT / "core" / "ai" / "model_downloader.py").read_text(encoding="utf-8")
    hits = re.findall(
        r"^\s*(?:import|from)\s+(urllib|requests|httpx|socket|http)\b",
        source,
        re.MULTILINE,
    )
    assert hits == []
    ast.parse(source)


def test_catalog_from_release_keeps_mirror_sources_and_prefers_domestic() -> None:
    github_1 = "https://github.com/example/qwen/releases/download/v1/qwen-1.5b.gguf"
    github_2 = "https://github.com/example/qwen-mirror/releases/download/v1/qwen-1.5b.gguf"
    body = (
        "AI模型-1.5B\n"
        f"{github_1}\n"
        f"{github_2}\n"
        "sha256: " + "A1" * 32 + "\n"
    )
    parsed = U.parse_release_body(body)
    raw = parsed["ai_models"]["1.5B"]
    assert isinstance(raw, U.DownloadSource)
    assert raw.urls == (github_1, github_2)

    catalog = MD.catalog_from_release(body)
    by_name = {info.name: info for info in catalog}
    info = by_name["1.5B"]
    assert info.url == github_1
    assert info.download_urls == (github_1, github_2)
    assert info.as_source() is not None


def test_catalog_from_release_prefers_gitee_when_both_mirrors_declared() -> None:
    github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/qwen-1.5b.gguf"
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/qwen-1.5b.gguf"
    body = f"AI模型-1.5B\n{github}\n{gitee}\n"
    info = {i.name: i for i in MD.catalog_from_release(body)}["1.5B"]
    assert info.download_urls[0] == gitee
    assert github in info.download_urls


def test_stage_model_falls_back_to_mirror_and_verifies_checksum(tmp_path: Path) -> None:
    body = b"GGUF" + bytes((i * 13 + 5) % 251 for i in range(MD.MIN_MODEL_BYTES + 64))
    with serve({"/ok/qwen-test.gguf": body}) as (base, hits):
        primary = f"{base}/missing/qwen-test.gguf"
        mirror = f"{base}/ok/qwen-test.gguf"
        final = MD.stage_model(
            [primary, mirror],
            "qwen-test",
            tmp_path,
            expected_sha256=sha(body),
            retry_delay=0,
        )
        assert final.read_bytes() == body
        assert final.parent == MD.model_dir("qwen-test", tmp_path)
        assert final.name.endswith("qwen-test.gguf")
        assert hits == ["/missing/qwen-test.gguf", "/ok/qwen-test.gguf"]
        assert MD.installed_models(tmp_path)
        assert MD.ModelDownloader.is_installed("qwen-test", tmp_path) is True


def test_stage_model_rejects_mirror_with_bad_checksum_then_uses_next(tmp_path: Path) -> None:
    body = b"GGUF" + b"\x01" * (MD.MIN_MODEL_BYTES + 256)
    with serve({"/bad/qwen-check.gguf": b"X" * len(body), "/good/qwen-check.gguf": body}) as (base, hits):
        final = MD.stage_model(
            [f"{base}/bad/qwen-check.gguf", f"{base}/good/qwen-check.gguf"],
            "qwen-check",
            tmp_path,
            expected_sha256=sha(body),
            retry_delay=0,
        )
        assert final.read_bytes() == body
        assert hits == ["/bad/qwen-check.gguf", "/good/qwen-check.gguf"]


def test_stage_model_without_url_raises_download_error(tmp_path: Path) -> None:
    import pytest

    with pytest.raises(MD.DownloadError):
        MD.stage_model([], "empty-model", tmp_path)


def test_model_registry_parses_urls_mirrors_and_prefers_domestic() -> None:
    from core.ai import model_registry as MR

    github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/qwen-1.5b.gguf"
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/qwen-1.5b.gguf"
    payload = {
        "schema": 1,
        "models": [
            {
                "id": "qwen-1.5b",
                "label": "Qwen 1.5B",
                "file": "qwen-1.5b.gguf",
                "url": github,
                "mirrors": [gitee],
                "size": 123456789,
                "sha256": "A1" * 32,
            },
            {
                "id": "mirror-only",
                "label": "Mirror Only",
                "file": "m.gguf",
                "urls": [
                    "https://example.com/m.gguf",
                    "https://modelscope.cn/models/x/resolve/m.gguf",
                ],
                "size": 1024,
                "sha256": "B2" * 32,
            },
        ],
    }
    models, warnings = MR.parse_model_list(payload)
    assert warnings == []
    by_id = {model.id: model for model in models}

    first = by_id["qwen-1.5b"]
    assert isinstance(first.url, U.DownloadSource)
    assert first.url == gitee
    assert first.download_urls[0] == gitee and github in first.download_urls

    second = by_id["mirror-only"]
    assert second.download_urls[0] == "https://modelscope.cn/models/x/resolve/m.gguf"
    assert "https://example.com/m.gguf" in second.download_urls
