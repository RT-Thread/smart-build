"""Network policy for downloads staged and verified by the calling domain."""

import os
import shutil
import time
import urllib.request
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from .errors import SmartBuildError


def download_timeout() -> int:
    """Connection and read timeout in seconds, also used for curl stalls."""
    value = os.environ.get("SMART_BUILD_DOWNLOAD_TIMEOUT", "30")
    try:
        seconds = int(value)
        if 0 < seconds <= 86400:
            return seconds
    except ValueError:
        pass
    raise SmartBuildError("CONFIG", "SMART_BUILD_DOWNLOAD_TIMEOUT must be 1 to 86400 seconds")


def _retryable(error: OSError | IncompleteRead) -> bool:
    if isinstance(error, HTTPError):
        return error.code == 429 or 500 <= error.code < 600
    return isinstance(error, (TimeoutError, ConnectionError, URLError, IncompleteRead))


def download_file(url: str, destination: Path, *, code: str, description: str) -> None:
    local = urlsplit(url).scheme == "file"
    attempts = 1 if local else 3
    timeout = None if local else download_timeout()
    for attempt in range(attempts):
        try:
            # urlopen uses the standard environment proxy and no_proxy settings.
            with (
                urllib.request.urlopen(url, timeout=timeout) as response,
                Path(destination).open("wb") as output,
            ):
                shutil.copyfileobj(response, output)
            return
        except (OSError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError):
                exc.close()
            if attempt + 1 == attempts or not _retryable(exc):
                raise SmartBuildError(code, f"failed to download {description} {url}: {exc}") from exc
            time.sleep(2 ** attempt)
