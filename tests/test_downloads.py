import hashlib
import io
import subprocess
import time
import urllib.request
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from smart_build.domains import busybox, package_sources, toolchain
from smart_build.errors import SmartBuildError


URL = "https://example.invalid/archive"


@pytest.mark.parametrize("module", [busybox, toolchain])
def test_retry_timeout_and_reset_before_success(tmp_path, monkeypatch, module):
    monkeypatch.setenv("SMART_BUILD_DOWNLOAD_TIMEOUT", "7")
    delays = []
    monkeypatch.setattr(time, "sleep", delays.append)
    opener = Mock(side_effect=[URLError(TimeoutError()), ConnectionResetError(), io.BytesIO(b"ok")])
    monkeypatch.setattr(urllib.request, "urlopen", opener)
    destination = tmp_path / "archive"
    module._download_file(URL, destination)
    assert destination.read_bytes() == b"ok"
    assert delays == [1, 2]
    assert [call.kwargs["timeout"] for call in opener.call_args_list] == [7, 7, 7]


@pytest.mark.parametrize(("status", "attempts"), [(429, 3), (503, 3), (404, 1)])
def test_http_error_retry_limit(tmp_path, monkeypatch, status, attempts):
    monkeypatch.delenv("SMART_BUILD_DOWNLOAD_TIMEOUT", raising=False)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    opener = Mock(side_effect=HTTPError(URL, status, "failed", {}, None))
    monkeypatch.setattr(urllib.request, "urlopen", opener)
    with pytest.raises(SmartBuildError, match="busybox") as error:
        busybox._download_file(URL, tmp_path / "archive")
    assert error.value.code == "SOURCE"
    assert opener.call_count == attempts
    opener.assert_called_with(URL, timeout=30)


def test_read_timeout_never_publishes_partial_archive(tmp_path, monkeypatch):
    class Interrupted(io.BytesIO):
        def read(self, size):
            if self.tell():
                raise TimeoutError()
            return super().read(size)

    monkeypatch.setattr(time, "sleep", lambda _: None)
    opener = Mock(side_effect=lambda *args, **kwargs: Interrupted(b"partial"))
    monkeypatch.setattr(urllib.request, "urlopen", opener)
    release = SimpleNamespace(url=URL, sha256=hashlib.sha256(b"ok").hexdigest())
    with pytest.raises(SmartBuildError, match="failed to download") as error:
        toolchain._ensure_toolchain_archive(release, tmp_path / "archive")
    assert error.value.code == "TOOLCHAIN"
    assert list(tmp_path.iterdir()) == []
    assert opener.call_count == 3


def test_file_url_works_offline(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"ok")
    destination = tmp_path / "archive"
    busybox._download_file(source.as_uri(), destination)
    assert destination.read_bytes() == b"ok"


def test_package_proxy_timeout_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.delenv("http_proxy", raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:8080")
    monkeypatch.delenv("REQUEST_METHOD", raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:8443")
    monkeypatch.setenv("NO_PROXY", "localhost")
    monkeypatch.setenv("SMART_BUILD_DOWNLOAD_TIMEOUT", "7")
    calls = []

    def runner(command, cwd, env):
        calls.append((command, env))
        (cwd / ".archive.download").write_bytes(b"partial")
        return subprocess.CompletedProcess(command, 56, stdout="connection reset")

    config = SimpleNamespace(archive=tmp_path / "archive", url=URL)
    with pytest.raises(SmartBuildError, match="failed to download"):
        package_sources._download_archive(config, runner, SimpleNamespace(log_path="log"), io.StringIO())
    assert list(tmp_path.iterdir()) == []
    assert len(calls) == 1
    command, env = calls[0]
    assert env["http_proxy"] == "http://proxy.invalid:8080"
    assert env["HTTPS_PROXY"] == "http://proxy.invalid:8443"
    assert env["NO_PROXY"] == "localhost"
    assert "--proxy" not in command
    assert command[command.index("--connect-timeout") + 1] == "7"
    assert command[command.index("--speed-time") + 1] == "7"
    assert "--max-time" in command


@pytest.mark.parametrize(
    ("host", "expected"), [("example.invalid", "proxy.invalid:8080"), ("local.invalid", "local.invalid")]
)
def test_urllib_proxy_and_bypass(tmp_path, monkeypatch, host, expected):
    monkeypatch.delenv("http_proxy", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("REQUEST_METHOD", raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:8080")
    monkeypatch.setenv("NO_PROXY", "local.invalid")

    def http_open(handler, request):
        assert request.host == expected
        response = urllib.request.addinfourl(io.BytesIO(b"ok"), {}, request.full_url, 200)
        response.msg = "OK"
        return response

    monkeypatch.setattr(urllib.request.HTTPHandler, "http_open", http_open)
    monkeypatch.setattr(urllib.request, "_opener", None)
    toolchain._download_file(f"http://{host}/archive", tmp_path / "archive")


@pytest.mark.parametrize("value", ["0", "invalid"])
def test_invalid_timeout_fails_before_network(tmp_path, monkeypatch, value):
    monkeypatch.setenv("SMART_BUILD_DOWNLOAD_TIMEOUT", value)
    monkeypatch.setattr(urllib.request, "urlopen", Mock(side_effect=AssertionError))
    with pytest.raises(SmartBuildError, match="SMART_BUILD_DOWNLOAD_TIMEOUT"):
        busybox._download_file(URL, tmp_path / "archive")
