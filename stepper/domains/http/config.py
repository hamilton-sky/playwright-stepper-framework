"""
domains/http/config.py — Where the app under test answers, and how long to wait.

Deliberately not under poms/, for the reason domains/db/config.py gives: an API
has no pages, so a `poms/http/` would be named after a layer it is not in. The
loader is the shared one in `poms.shared.config` (DEFAULTS → config.yaml →
environment), which is browser-free.

    STEPPER_HTTP_BASE_URL   http://127.0.0.1:3000 — every request path is
                            appended to it. No default: there is no app a
                            default could name.
    STEPPER_HTTP_TIMEOUT    seconds to wait for one answer, default 10.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from poms.shared.config import load_config_data

_THIS_DIR = Path(__file__).resolve().parent          # stepper/domains/http/

BASE_URL_VAR = "STEPPER_HTTP_BASE_URL"
TIMEOUT_VAR = "STEPPER_HTTP_TIMEOUT"


@dataclass(frozen=True)
class Settings:
    #: The app's root URL, without a trailing slash. "" when none is configured.
    base_url: str
    #: Seconds to wait for one answer before the request fails.
    timeout_s: float = 10.0


DEFAULTS: dict = {
    "base_url":  "",
    "timeout_s": Settings.timeout_s,
}

ENV_MAP: dict[str, str] = {
    BASE_URL_VAR: "base_url",
    TIMEOUT_VAR:  "timeout_s",
}


def load_settings(config_path: str | Path | None = None) -> Settings:
    """
    The domain's settings, merged from defaults, config.yaml and the environment.

    Raises ValueError naming STEPPER_HTTP_TIMEOUT when the timeout is not a
    positive number of seconds: a typo there would otherwise surface as a
    request that waits forever, or one that never waits at all.
    """
    data = load_config_data(
        DEFAULTS,
        ENV_MAP,
        config_path=config_path if config_path is not None
        else _THIS_DIR / "config" / "config.yaml",
    )
    raw_timeout = data["timeout_s"]
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError):
        timeout = math.nan
    if not (math.isfinite(timeout) and timeout > 0):
        raise ValueError(
            f"{TIMEOUT_VAR}={raw_timeout!r} is not a positive number of seconds")

    base_url = str(data["base_url"] or "").strip().rstrip("/")
    return Settings(base_url=base_url, timeout_s=timeout)


def base_url_problem(base_url: str) -> str:
    """
    What is wrong with a base URL, or "" when it can be used.

    The one place a base URL is judged. `HttpClient` asks it once, when it is
    built, and keeps the answer; preflight asks it before a run. An unset URL
    is a problem too — it is preflight that chooses to leave that one to the
    first `http_request`, so the failure names the step.
    """
    if not base_url:
        return f"{BASE_URL_VAR} is not set, so there is no app to send requests to"
    try:
        parts = urlsplit(base_url)
    except ValueError as exc:
        return f"{BASE_URL_VAR}={base_url!r} is not a URL: {exc}"
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return (f"{BASE_URL_VAR}={base_url!r} is not an http(s) URL "
                f"(for example http://127.0.0.1:3000)")
    if parts.query or parts.fragment:
        return f"{BASE_URL_VAR}={base_url!r} must not carry a query or a fragment"
    return ""
