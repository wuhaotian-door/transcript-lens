# -*- coding: utf-8 -*-
"""更新清单多镜像字段、双源优先级、下载回退与有限重试回归（全程只打本机服务器）。"""

from __future__ import annotations

import contextlib
import hashlib
import http.server
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from core import updater as U


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def seed_part(part: Path, data: bytes, url: str, expected_sha256: str) -> None:
    """预置一份属于指定源的半截断点（含 ``.part.src`` 来源记录）。"""
    part.write_bytes(data)
    part.with_name(part.name + ".src").write_text(
        json.dumps({"url": url, "sha256": expected_sha256}, ensure_ascii=False),
        encoding="utf-8",
    )


@contextlib.contextmanager
def serve(
    files: dict[str, bytes],
    *,
    fail_first: dict[str, int] | None = None,
    truncate_first: dict[str, int] | None = None,
):
    """本机 HTTP 服务器：支持 Range；可让指定路径先返回若干次 503 或发半截后断流。"""
    hits: list[tuple[str, str]] = []
    failures = dict(fail_first or {})
    truncations = dict(truncate_first or {})

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            hits.append((self.path, self.headers.get("Range", "")))
            remaining = failures.get(self.path, 0)
            if remaining > 0:
                failures[self.path] = remaining - 1
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = files.get(self.path)
            if body is None:
                self.send_error(404)
                return
            cut_left = truncations.get(self.path, 0)
            if cut_left > 0:
                # 声明完整 Content-Length，却只发一半就断流：模拟下载中途掉线
                truncations[self.path] = cut_left - 1
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.close_connection = True
                return
            raw = self.headers.get("Range", "")
            start = 0
            if raw.startswith("bytes="):
                head = raw[len("bytes="):].split("-", 1)[0]
                if head.isdigit():
                    start = int(head)
            chunk = body[start:]
            self.send_response(206 if start else 200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(chunk)))
            if start:
                self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
            self.end_headers()
            self.wfile.write(chunk)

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


class _Net:
    def __init__(self, table: dict[str, tuple[int | None, Any]]) -> None:
        self.table = table
        self.calls: list[str] = []

    def __call__(self, url: str, timeout: float) -> tuple[int | None, Any]:
        self.calls.append(url)
        return self.table.get(url, (None, None))


def _manifest(url: str = "", *, urls: list[str] | None = None, parts: list[dict] | None = None) -> dict:
    app: dict[str, Any] = {
        "version": "2.5.0",
        "size": 2048,
        "sha256": "A1" * 32,
        "notes": "",
    }
    if url:
        app["url"] = url
    if urls is not None:
        app["urls"] = urls
    if parts is not None:
        app["parts"] = parts
    return {"schema": 1, "version": "2.5.0", "app": app}


def test_manifest_urls_keep_primary_then_backup_order(monkeypatch: pytest.MonkeyPatch) -> None:
    github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/app.exe"
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe"
    payload = _manifest(github, urls=[gitee])
    app, problem = U.parse_manifest(payload)
    assert app is not None and app.usable and problem == ""
    # 应用更新保持清单声明的主/备顺序：app.url（GitHub）在前，备用 Gitee 在后。
    assert app.download_urls == (github, gitee)

    net = _Net({U.GITHUB_RAW_MANIFEST: (200, payload)})
    monkeypatch.setattr(U, "_get_json", net)
    check = U.check_for_update(current="2.0.0")
    assert check.status == U.STATUS_NEWER
    assert isinstance(check.url, U.DownloadSource)
    assert check.url == github
    assert check.urls == (github, gitee)
    assert check.url.mirrors == (gitee,)
    assert U.download_source_urls(check.url) == (github, gitee)
    assert check.has_direct_link is True
    assert net.calls == [U.GITHUB_RAW_MANIFEST]


def test_manifest_part_mirrors_keep_primary_then_backup_order() -> None:
    github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/app.exe.part1"
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe.part1"
    payload = _manifest(parts=[{
        "url": github,
        "urls": [gitee],
        "size": 2048,
        "sha256": "A1" * 32,
    }])
    app, problem = U.parse_manifest(payload)
    assert app is not None and app.usable and problem == ""
    assert app.multi_part is True
    part = app.parts[0]
    assert part.download_urls == (github, gitee)
    assert part.explicit_urls == (github, gitee)


def test_manifest_mirrors_alias_and_part_mirrors_parse() -> None:
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe"
    github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/app.exe"
    part_gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe.part1"
    part_github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/app.exe.part1"
    payload = _manifest(
        urls=[github],
        parts=[{
            "url": part_gitee,
            "urls": [part_github],
            "size": 2048,
            "sha256": "A1" * 32,
        }],
    )
    payload["app"]["mirrors"] = [gitee]
    app, problem = U.parse_manifest(payload)
    assert app is not None and app.usable, problem
    assert app.multi_part is True
    # 无 app.url 时以首个声明的 urls[0] 为主地址，mirrors 依次作为备用。
    assert app.download_urls == (github, gitee)
    part = app.parts[0]
    assert part.url == part_gitee
    assert part.urls == (part_github,)
    assert part.download_urls == (part_gitee, part_github)


def test_manifest_falls_back_to_single_file_when_parts_invalid() -> None:
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe"
    bad_parts = [{"url": "https://example.com/p1.bin", "size": 10, "sha256": "B2" * 32}]
    app, problem = U.parse_manifest(_manifest(gitee, parts=bad_parts))
    assert app is not None
    assert app.usable is True
    assert app.multi_part is False
    assert problem == ""


def test_manifest_single_gitee_over_limit_is_not_usable_without_mirror() -> None:
    limit = U.ATTACHMENT_LIMIT_BYTES
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe"
    data = _manifest(gitee)
    data["app"]["size"] = limit + 1
    app, problem = U.parse_manifest(data)
    assert app is not None and app.usable is False
    assert "没写全" in problem or "上限" in problem


def test_download_sources_use_only_declared_urls_and_never_invent_gitee() -> None:
    github = "https://github.com/wuhaotian-door/transcript-lens/releases/download/v2.5.0/app.exe"
    gitee = "https://gitee.com/wuhaotiansystem/transcript-lens/releases/download/v2.5.0/app.exe"
    # 只声明 GitHub 时，不得在运行期凭空推一个 Gitee 同名单文件地址
    # （Gitee 社区版单附件上限 100MB，这种大包的同名链接根本不存在）。
    assert U.download_source_urls(github) == (github,)
    source = U.DownloadSource([github])
    assert isinstance(source, str) and source == github
    assert source.mirrors == ()

    # 显式声明多个源时保持声明顺序（主源在前、备用源依次在后）。
    both = U.download_source_urls([github, gitee])
    assert both == (github, gitee)
    assert U.DownloadSource([github, gitee]).mirrors == (gitee,)
    # 只有模型下载源策略在构造时显式选择国内可达源优先。
    assert U.DownloadSource([github, gitee], prefer_domestic=True).urls == (gitee, github)


def test_download_exe_falls_back_to_second_mirror_on_404(tmp_path: Path) -> None:
    body = bytes((i * 17 + 3) % 251 for i in range(4096))
    with serve({"/good.bin": body}) as (base, hits):
        dest = tmp_path / "out.bin"
        path = U.download_exe(
            [f"{base}/missing.bin", f"{base}/good.bin"],
            dest,
            expected_sha256=sha(body),
            min_bytes=0,
            retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == body
        assert [path for path, _ in hits] == ["/missing.bin", "/good.bin"]
        assert not dest.with_name(dest.name + ".part").exists()


def test_download_exe_retries_transient_503_with_resume(tmp_path: Path) -> None:
    body = bytes((i * 29 + 11) % 251 for i in range(4096))
    with serve({"/flaky.bin": body}, fail_first={"/flaky.bin": 2}) as (base, hits):
        url = f"{base}/flaky.bin"
        dest = tmp_path / "retry.bin"
        part = dest.with_name(dest.name + ".part")
        seed_part(part, body[:512], url, sha(body))  # 同源已有半截：重试必须带 Range 续传
        U.download_exe(
            url,
            dest,
            expected_sha256=sha(body),
            min_bytes=0,
            retries=2,
            retry_delay=0,
        )
        assert dest.read_bytes() == body
        assert len(hits) == 3
        assert hits[0][1] == "bytes=512-"
        assert all(range_header == "bytes=512-" for _, range_header in hits)
        assert not part.exists() and not part.with_name(part.name + ".src").exists()


def test_download_exe_ignores_part_without_source_record(tmp_path: Path) -> None:
    """归属不明（无来源记录的老 .part）一律从零偏移重下，不能盲目续传。"""
    body = b"N" * 4096
    with serve({"/unknown.bin": body}) as (base, hits):
        dest = tmp_path / "unknown.bin"
        part = dest.with_name(dest.name + ".part")
        part.write_bytes(b"X" * 2048)
        U.download_exe(
            f"{base}/unknown.bin",
            dest,
            expected_sha256=sha(body),
            min_bytes=0,
            retry_delay=0,
        )
        assert dest.read_bytes() == body
        assert hits == [("/unknown.bin", "")]


def test_download_exe_does_not_resume_part_left_by_previous_source(tmp_path: Path) -> None:
    """跨调用回归：上次在备用源中途中断留下的半截 .part，本次主源恢复后必须从零重下。"""
    primary = b"A" * 4096
    backup = b"C" * (300 * 1024)
    with serve(
        {"/primary.bin": primary, "/backup.bin": backup},
        fail_first={"/primary.bin": 1},
    ) as (base, hits):
        urls = [f"{base}/primary.bin", f"{base}/backup.bin"]
        dest = tmp_path / "cross-call.bin"
        part = dest.with_name(dest.name + ".part")
        meta = part.with_name(part.name + ".src")
        cut = {"now": False}

        def on_progress(done: int, _total: int | None) -> None:
            if done >= U.CHUNK_SIZE:
                cut["now"] = True

        with pytest.raises(U.DownloadCancelled):
            U.download_exe(
                urls, dest, on_progress,
                expected_sha256=sha(primary),
                min_bytes=0,
                retries=0,
                retry_delay=0,
                cancel=lambda: cut["now"],
            )
        # 上一次：主源 503 失败；备用源写下一块后中断，留下属于备用源的半截 .part
        assert part.exists() and 0 < part.stat().st_size < len(backup)
        assert "backup.bin" in meta.read_text(encoding="utf-8")
        hits.clear()
        path = U.download_exe(
            urls, dest, expected_sha256=sha(primary),
            min_bytes=0, retries=0, retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == primary
        assert hits[0] == ("/primary.bin", "")
        assert all(range_header == "" for _, range_header in hits)
        assert not part.exists() and not meta.exists()


def test_download_exe_keeps_backup_part_when_primary_stays_unreachable(
    tmp_path: Path,
) -> None:
    """主源持续不可达：备用源的 .part 必须保留，下一次回退到同一备用源要带 Range 续传。"""
    primary = b"A" * 4096
    backup = b"C" * (300 * 1024)
    with serve(
        {"/primary.bin": primary, "/backup.bin": backup},
        fail_first={"/primary.bin": 50},
    ) as (base, hits):
        urls = [f"{base}/primary.bin", f"{base}/backup.bin"]
        dest = tmp_path / "keep-backup.bin"
        part = dest.with_name(dest.name + ".part")
        cut = {"now": False}

        def on_progress(done: int, _total: int | None) -> None:
            if done >= U.CHUNK_SIZE:
                cut["now"] = True

        # 第一次：主源 503；备用源写下一块后中断，留下可续传的半截 .part
        with pytest.raises(U.DownloadCancelled):
            U.download_exe(
                urls, dest, on_progress,
                expected_sha256=sha(backup),
                min_bytes=0,
                retries=0,
                retry_delay=0,
                cancel=lambda: cut["now"],
            )
        assert part.exists() and part.stat().st_size == U.CHUNK_SIZE
        hits.clear()

        # 第二次：主源仍不可达；备用源必须拿回自己的断点，带 Range 续传完成
        path = U.download_exe(
            urls, dest, expected_sha256=sha(backup),
            min_bytes=0, retries=0, retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == backup
        assert hits == [
            ("/primary.bin", ""),
            ("/backup.bin", f"bytes={U.CHUNK_SIZE}-"),
        ]
        assert not list(tmp_path.glob("keep-backup.bin.part*"))


def test_download_exe_stale_part_cleanup_failure_blocks_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """旧断点删不掉时必须停用该源并报错，绝不带着归属不明的旧字节续传。"""
    body = b"Z" * 2048
    dest = tmp_path / "locked.bin"
    part = dest.with_name(dest.name + ".part")
    part.write_bytes(b"FOREIGN" * 100)

    def boom(_part: Path) -> None:
        raise OSError("文件被占用")

    monkeypatch.setattr(U, "_discard_part", boom)
    with serve({"/file.bin": body}) as (base, hits):
        with pytest.raises(U.DownloadError) as info:
            U.download_exe(
                f"{base}/file.bin", dest, expected_sha256=sha(body),
                min_bytes=0, retries=0, retry_delay=0,
            )
        assert "无法清理旧断点" in str(info.value)
        assert hits == []
        assert part.read_bytes() == b"FOREIGN" * 100
        assert not dest.exists()


def test_download_exe_switches_source_on_sha_mismatch(tmp_path: Path) -> None:
    body = b"GOOD-CONTENT" * 256
    with serve({"/bad.bin": b"X" * len(body), "/good.bin": body}) as (base, hits):
        dest = tmp_path / "switch.bin"
        U.download_exe(
            [f"{base}/bad.bin", f"{base}/good.bin"],
            dest,
            expected_sha256=sha(body),
            min_bytes=0,
            retry_delay=0,
        )
        assert dest.read_bytes() == body
        assert [path for path, _ in hits] == ["/bad.bin", "/good.bin"]


def test_download_exe_reports_each_failed_source_and_keeps_existing_file(tmp_path: Path) -> None:
    body = b"REAL-PAYLOAD" * 128
    target = tmp_path / "existing.exe"
    target.write_bytes(b"PRECIOUS")
    with serve({"/bad.bin": b"X" * len(body)}) as (base, _):
        first = f"{base}/missing.bin"
        second = f"{base}/bad.bin"
        with pytest.raises(U.DownloadError) as info:
            U.download_exe(
                [first, second],
                target,
                expected_sha256=sha(body),
                min_bytes=0,
                retry_delay=0,
            )
    message = str(info.value)
    assert first in message and "HTTP 404" in message
    assert second in message and "SHA256" in message
    assert target.read_bytes() == b"PRECIOUS"


def test_download_exe_clears_foreign_part_when_switching_source(tmp_path: Path) -> None:
    """主源断流留下的半截 .part 不能续给备用源 —— 切源必须清空 .part 从零偏移重下。"""
    primary = b"P" * 4096
    backup = b"B" * 4096
    with serve(
        {"/primary.bin": primary, "/backup.bin": backup},
        truncate_first={"/primary.bin": 1},
    ) as (base, hits):
        dest = tmp_path / "switch-clean.bin"
        path = U.download_exe(
            [f"{base}/primary.bin", f"{base}/backup.bin"],
            dest,
            expected_sha256=sha(backup),
            min_bytes=0,
            retries=0,
            retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == backup
        # 主源先试一次并断流；备用源必须不带 Range 从零偏移开始。
        assert hits == [
            ("/primary.bin", ""),
            ("/backup.bin", ""),
        ]
        assert not dest.with_name(dest.name + ".part").exists()


def test_download_parts_uses_per_part_mirrors(tmp_path: Path) -> None:
    p1 = b"PART-ONE" * 500
    p2 = b"PART-TWO" * 300
    original = p1 + p2
    with serve({"/p1-good.bin": p1, "/p2-good.bin": p2}) as (base, hits):
        parts = (
            U.ManifestPart(
                url=f"{base}/p1-missing.bin",
                urls=(f"{base}/p1-good.bin",),
                size=len(p1),
                sha256=sha(p1),
            ),
            U.ManifestPart(
                url=f"{base}/p2-missing.bin",
                urls=(f"{base}/p2-good.bin",),
                size=len(p2),
                sha256=sha(p2),
            ),
        )
        dest = tmp_path / "joined.exe"
        U.download_parts(
            parts,
            dest,
            expected_sha256=sha(original),
            expected_size=len(original),
            min_bytes=0,
            retry_delay=0,
        )
        assert dest.read_bytes() == original
        assert [path for path, _ in hits] == [
            "/p1-missing.bin",
            "/p1-good.bin",
            "/p2-missing.bin",
            "/p2-good.bin",
        ]


def test_download_exe_cleanup_keeps_unrelated_neighbor_files(tmp_path: Path) -> None:
    """成功落位后只清下载器自己创建的断点 / 来源记录，相邻的无关文件必须保留。"""
    body = b"P" * 4096
    with serve({"/file.bin": body}) as (base, _):
        dest = tmp_path / "app.exe"
        part = dest.with_name(dest.name + ".part")
        notes = dest.with_name(dest.name + ".part.notes")
        deep_notes = dest.with_name(dest.name + ".part.0123456789abcdef.notes")
        notes.write_text("keep me", encoding="utf-8")
        deep_notes.write_text("keep me too", encoding="utf-8")
        managed = U._stash_path(part, U._source_key(f"{base}/old.bin", "AB" * 32))
        managed.write_bytes(b"OLD")
        U._part_meta_path(managed).write_text("{}", encoding="utf-8")

        path = U.download_exe(
            f"{base}/file.bin", dest,
            expected_sha256=sha(body),
            min_bytes=0,
            retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == body
        assert notes.read_text(encoding="utf-8") == "keep me"
        assert deep_notes.read_text(encoding="utf-8") == "keep me too"
        assert not managed.exists() and not U._part_meta_path(managed).exists()
        assert not part.exists() and not U._part_meta_path(part).exists()


def test_download_parts_cleanup_keeps_unrelated_neighbor_files(tmp_path: Path) -> None:
    """分片拼接成功后的清理同样不能误删相邻的无关文件。"""
    p1 = b"PART-ONE" * 500
    with serve({"/p1.bin": p1}) as (base, _):
        parts = (
            U.ManifestPart(url=f"{base}/p1.bin", size=len(p1), sha256=sha(p1)),
        )
        dest = tmp_path / "joined.exe"
        notes = dest.with_name(dest.name + ".part.notes")
        notes.write_text("keep", encoding="utf-8")
        path = U.download_parts(
            parts, dest,
            expected_sha256=sha(p1),
            expected_size=len(p1),
            min_bytes=0,
            retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == p1
        assert notes.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("meta", [None, "{not-json", "other-source"])
def test_download_exe_discards_isolated_part_with_unusable_source_record(
    tmp_path: Path, meta: str | None
) -> None:
    """隔离断点缺来源记录 / 记录损坏 / 记录指向别的源时，必须丢弃并从零下载。"""
    body = b"G" * 4096
    with serve(
        {"/primary.bin": body, "/backup.bin": body},
        fail_first={"/primary.bin": 50},
    ) as (base, hits):
        urls = [f"{base}/primary.bin", f"{base}/backup.bin"]
        dest = tmp_path / "no-meta-stash.bin"
        part = dest.with_name(dest.name + ".part")
        stash = U._stash_path(part, U._source_key(urls[1], sha(body)))
        stash.write_bytes(b"X" * 1024)
        if meta == "other-source":
            U._part_meta_path(stash).write_text(
                json.dumps(
                    {"url": f"{base}/elsewhere.bin", "sha256": sha(body)},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        elif meta is not None:
            U._part_meta_path(stash).write_text(meta, encoding="utf-8")

        path = U.download_exe(
            urls, dest,
            expected_sha256=sha(body),
            min_bytes=0,
            retries=0,
            retry_delay=0,
        )
        assert path == dest and dest.read_bytes() == body
        assert hits == [("/primary.bin", ""), ("/backup.bin", "")]
        assert not stash.exists()


def test_move_part_rolls_back_source_record_when_data_move_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """来源记录先挪、本体改名失败时必须把记录挪回去，不留下分步移动的半成品。"""
    src = tmp_path / "a.part"
    dst = tmp_path / "b.part"
    src.write_bytes(b"DATA")
    U._part_meta_path(src).write_text(
        json.dumps({"url": "http://example.invalid/a", "sha256": sha(b"DATA")}),
        encoding="utf-8",
    )
    real_replace = U.os.replace

    def flaky(a: Any, b: Any) -> None:
        if Path(a) == src and Path(b) == dst:
            raise OSError("模拟数据改名失败")
        real_replace(a, b)

    monkeypatch.setattr(U.os, "replace", flaky)
    with pytest.raises(OSError):
        U._move_part(src, dst)
    assert src.read_bytes() == b"DATA"
    assert U._part_meta_path(src).exists()
    assert not U._part_meta_path(dst).exists()
    assert not dst.exists()
