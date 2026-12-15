"""
JSON as numbered, highlighted, foldable lines, for the flow and step views.

`json_lines` turns a value into one dict per line, the way `json.dumps(indent=2)`
would lay it out; `code_html` renders those lines as the `pre.code` viewer that
static/codeview.js folds, reveals and copies. Every string is escaped here, so a
description holding `<script>` is shown as text.

Secrets (stepper.engine.reporter.redact) are rendered as a masked string with a
Show button. The button reads the real value from the page's embedded JSON, so
the highlighted text itself never holds it. A value already masked on disk (a
run's flow.json) is shown masked with no button: there is nothing to reveal.
"""
from __future__ import annotations

import json
from typing import Callable

from markupsafe import Markup

from stepper.engine.reporter.redact import MASK, is_secret

_EYE = Markup('<svg class="icon" aria-hidden="true"><use href="#i-eye"/></svg>')
_CHEV = Markup('<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5 9 4.5" '
               'fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" '
               'stroke-linejoin="round"/></svg>')


def _q(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _prim(v) -> Markup:
    if isinstance(v, str):
        return Markup('<span class="s">%s</span>') % _q(v)
    if isinstance(v, bool) or v is None:
        return Markup('<span class="l">%s</span>') % _q(v)
    if isinstance(v, (int, float)):
        return Markup('<span class="n">%s</span>') % _q(v)
    return Markup('<span class="s">%s</span>') % _q(str(v))


def _indent(level: int) -> Markup:
    return Markup("%s") % ("  " * level)


def _p(text: str) -> Markup:
    return Markup('<span class="p">%s</span>') % text


def _secret(key: str, value: str, path: list) -> Markup:
    if value == MASK:
        return Markup('<span class="secret"><span class="s">"%s"</span></span>') % MASK
    return (Markup('<span class="secret" data-path="%s"><span class="s" data-mask>"%s"</span>'
                   '<button type="button" class="reveal" aria-pressed="false" '
                   'aria-label="Show the %s value">%s<span>Show</span></button></span>')
            % (_q(path), MASK, key, _EYE))


def json_lines(value, *, steps_at: bool = False) -> list[dict]:
    """
    One dict per line: `html` (Markup), and when it applies `step` (the 1-based
    step number on a step's opening line), `in_step` (on every line of a step),
    and `fold` = {"end": index, "html": the folded summary}.

    `steps_at` marks the objects of a top-level `steps` list as steps.
    """
    lines: list[dict] = []

    def emit(v, ind: int, prefix: Markup, comma: Markup, path: list) -> None:
        pad = _indent(ind)
        if isinstance(v, (dict, list)):
            is_list = isinstance(v, list)
            keys = list(range(len(v))) if is_list else list(v.keys())
            o, c = ("[", "]") if is_list else ("{", "}")
            if not keys:
                lines.append({"html": pad + prefix + _p(o + c) + comma})
                return
            num = path[1] + 1 if (steps_at and len(path) == 2 and path[0] == "steps"
                                  and isinstance(path[1], int)) else None
            start = len(lines)
            line = {"html": pad + prefix + _p(o), "step": num}
            lines.append(line)
            for i, k in enumerate(keys):
                cm = _p(",") if i < len(keys) - 1 else Markup("")
                pre = Markup("") if is_list else (
                    Markup('<span class="k">%s</span>') % _q(str(k)) + _p(": "))
                item = v[k]
                if not is_list and is_secret(k, item, v):
                    lines.append({"html": _indent(ind + 1) + pre
                                  + _secret(str(k), item, path + [k]) + cm})
                    continue
                emit(item, ind + 1, pre, cm, path + [k])
            lines.append({"html": pad + _p(c) + comma})
            end = len(lines) - 1
            if num is not None:
                for j in range(start, end + 1):
                    lines[j]["in_step"] = num
            if path and end - start >= 2:
                lead = Markup("")
                if num is not None and isinstance(v, dict) and "action" in v:
                    lead = (Markup('<span class="k">"action"</span>') + _p(": ")
                            + _prim(v["action"]) + Markup(" "))
                line["fold"] = {"end": end, "html": Markup(" ") + lead + Markup(
                    '<button type="button" class="folded" tabindex="-1" aria-hidden="true">'
                    '… %d lines</button> ') % (end - start - 1) + _p(c) + comma}
        else:
            lines.append({"html": pad + prefix + _prim(v) + comma})

    emit(value, 0, Markup(""), Markup(""), [])
    return lines


def code_html(lines: list[dict], *, label: str, anchor_prefix: str | None = None,
              tag: Callable[[int], Markup] | None = None, small: bool = False) -> Markup:
    """The `pre.code` viewer for `lines`. A small one has no fold buttons."""
    rows = []
    for i, ln in enumerate(lines):
        attrs = Markup(' data-i="%d"') % i
        if ln.get("in_step"):
            attrs += Markup(' data-step="%d"') % ln["in_step"]
        if ln.get("step") and anchor_prefix:
            attrs += Markup(' id="%s%d"') % (anchor_prefix, ln["step"])
        fold = ln.get("fold") if not small else None
        if fold:
            gut_btn = (Markup('<button type="button" class="fold" aria-expanded="true" '
                              'aria-label="Fold lines %d to %d" data-end="%d">%s</button>')
                       % (i + 1, fold["end"] + 1, fold["end"], _CHEV))
            tail = Markup('<span class="fold-tail" hidden>%s</span>') % fold["html"]
        else:
            gut_btn = Markup("") if small else Markup('<span class="fold-pad"></span>')
            tail = Markup("")
        if ln.get("step") and tag:
            tail += tag(ln["step"])
        rows.append(Markup('<span class="ln-row"%s><span class="gut"><span class="ln" '
                           'aria-hidden="true">%d</span>%s</span><span class="lc">%s%s</span>'
                           '</span>') % (attrs, i + 1, gut_btn, ln["html"], tail))
    return (Markup('<pre class="code%s" tabindex="0" role="region" aria-label="%s"><code>')
            % (" code--small" if small else "", label)
            + Markup("").join(rows) + Markup("</code></pre>"))
