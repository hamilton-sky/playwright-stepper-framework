"""The UI's stylesheet keeps to its own scale: 4px spacing steps and the declared text sizes."""
from __future__ import annotations

import re
from pathlib import Path

import stepper.ui

CSS = re.sub(r"/\*.*?\*/", "", (Path(stepper.ui.__file__).parent / "static" / "app.css").read_text(encoding="utf-8"),
             flags=re.S)
# The hidden text of a screen-reader label sits at -1px by convention; nobody sees it.
SPACING = re.compile(r"(?<![\w-])(?:(?:margin|padding)(?:-\w+)?|(?:row-|column-)?gap):\s*([^;}]+)")


def test_every_margin_padding_and_gap_is_a_multiple_of_4px():
    off = [value for value in SPACING.findall(CSS)
           if value.strip() != "-1px" and any(float(n) % 4 for n in re.findall(r"([\d.]+)px", value))]
    assert SPACING.findall(CSS) and off == []


def test_every_text_size_comes_from_the_scale():
    sizes = re.findall(r"font-size:\s*([^;}]+)", CSS)
    assert sizes and {s.strip() for s in sizes if not s.strip().startswith("var(--fs-")} <= {"inherit"}


def test_no_coloured_side_lines_on_cards_and_no_small_capitals():
    """The looks `check_ai_look` counts, which the UI had: a line on one side of a card, tiny capitals."""
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)
    assert rules and "text-transform: uppercase" not in CSS
    # The code viewer marks a found line in its gutter, as editors do.
    lined = [name.strip() for name, body in rules
             if re.search(r"inset (?:-?\d+px 0|0 -?\d+px) 0", body) and ".gut" not in name]
    assert lined == []
