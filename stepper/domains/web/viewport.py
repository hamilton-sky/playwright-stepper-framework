"""
domains/web/viewport.py — the size of the browser window a run drives.

A run used to open every context at 1280x800, so nothing could check a phone
layout: a flow that clicked "Menu" on a 390px screen had no way to get one.

    STEPPER_VIEWPORT=390x844            a 390x844 desktop-style window
    STEPPER_VIEWPORT=390x844@mobile     the same, as a phone: touch events and a
                                        mobile viewport, so `(max-width: 767px)`
                                        and `(pointer: coarse)` rules apply
    python stepper/main.py run <workflow> --viewport 390x844@mobile
    python stepper/main.py run <workflow> --viewports phone,tablet,desktop
                                        once per size, each in its own context

One environment variable rather than a field on every site's Settings, for the
reason `STEPPER_ELECTRON_CDP_PORT` is one: how big the window is describes the
*invocation*, not SauceDemo. `run --viewport` sets this variable, so both spellings
reach the session through the same code.

Stdlib only, and no Playwright import: preflight and `validate` read it.
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass

VIEWPORT_VAR = "STEPPER_VIEWPORT"
#: Set by a caller that starts one process per size, so the runs count as one set.
SIZE_GROUP_VAR = "STEPPER_SIZE_GROUP"
DEFAULT_SIZE = (1280, 800)

_SHAPE = re.compile(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*(?:@\s*(mobile)\s*)?$")
_MIN, _MAX = 200, 10_000


@dataclass(frozen=True)
class Viewport:
    width: int
    height: int
    #: Emulate a phone: `is_mobile` and touch. The device scale factor stays 1,
    #: so a screenshot's pixels are CSS pixels.
    mobile: bool = False

    def as_size(self) -> dict:
        return {"width": self.width, "height": self.height}

    def context_kwargs(self) -> dict:
        kwargs: dict = {"viewport": self.as_size()}
        if self.mobile:
            kwargs.update(is_mobile=True, has_touch=True, device_scale_factor=1)
        return kwargs

    def __str__(self) -> str:
        return f"{self.width}x{self.height}" + ("@mobile" if self.mobile else "")


def parse_viewport(raw: str) -> Viewport:
    """`390x844` or `390x844@mobile` as a Viewport; ValueError says what is wrong."""
    m = _SHAPE.match(raw or "")
    if not m:
        raise ValueError(f"{VIEWPORT_VAR}={raw!r} is not <width>x<height>[@mobile], e.g. 390x844@mobile")
    width, height = int(m.group(1)), int(m.group(2))
    if not (_MIN <= width <= _MAX and _MIN <= height <= _MAX):
        raise ValueError(f"{VIEWPORT_VAR}={raw!r}: width and height must be between {_MIN} and {_MAX}")
    return Viewport(width, height, mobile=bool(m.group(3)))


#: The sizes `run --viewports` knows by name: the ones the UI's Settings page offers.
PRESETS = {
    "phone":   Viewport(390, 844, mobile=True),
    "tablet":  Viewport(768, 1024, mobile=True),
    "desktop": Viewport(1440, 900),
}


def parse_viewports(raw: str) -> list[tuple[str, Viewport]]:
    """`phone,1024x768` as (name, Viewport) pairs, in order; ValueError says what is wrong."""
    sizes: list[tuple[str, Viewport]] = []
    for part in (p.strip() for p in raw.split(",")):
        size = PRESETS.get(part.lower())
        if size is None:
            try:
                size = parse_viewport(part)
            except ValueError as exc:
                raise ValueError(f"{part!r} is not a screen size; use {', '.join(PRESETS)} or "
                                 f"<width>x<height>[@mobile], each side {_MIN} to {_MAX}, "
                                 "separated by commas") from exc
        if any(size == seen for _, seen in sizes):
            raise ValueError(f"{part!r} is listed twice")
        sizes.append((part.lower() if part.lower() in PRESETS else str(size), size))
    return sizes


@contextmanager
def viewport_scope(size: Viewport | None):
    """Open sessions at `size` inside the block, then put the variable back. None changes nothing."""
    if size is None:
        yield
        return
    before = os.environ.get(VIEWPORT_VAR)
    os.environ[VIEWPORT_VAR] = str(size)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(VIEWPORT_VAR, None)
        else:
            os.environ[VIEWPORT_VAR] = before


def viewport_from_env() -> Viewport | None:
    """The viewport the environment asks for, or None for the default window. Raises ValueError when malformed."""
    raw = os.environ.get(VIEWPORT_VAR, "").strip()
    return parse_viewport(raw) if raw else None


def default_viewport() -> Viewport:
    return Viewport(*DEFAULT_SIZE)
