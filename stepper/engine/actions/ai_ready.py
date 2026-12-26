"""
actions/ai_ready.py: can an AI assistant find and read this page?

The crawlers behind ChatGPT, Claude and Perplexity answers obey robots.txt and
read the page's HTML without running its JavaScript. So this asks two things
that have an answer: is the crawler let in, and is the text there. Code decides:
the same page gets the same answer, with no model.

It says that nothing blocks the page. It cannot say that an AI will quote it.
"""

from __future__ import annotations

import html
import json
import logging
import re
from urllib.parse import urlsplit

from stepper.engine.actions._crawler import (
    Robots, Source, crawl, format_report, show_url, skip_rule, status_problem,
)
from stepper.engine.actions._probes import reason, run_probe
from stepper.engine.actions.measurement import _positive_rule
from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.params import Param
from stepper.engine.transport import Transport, UrllibTransport

logger = logging.getLogger(__name__)

#: The rules that fail the step, and how to fix each.
FAILS = {
    "page-status": "Make the address answer 200 to a visitor who is not signed in.",
    "crawler-blocked": "Allow this crawler in robots.txt. If you block it on purpose, name only the "
                       "crawlers you want under crawlers in the step.",
    "text-needs-javascript": "Send the main text in the page's HTML, with server rendering or a static build.",
}

#: The rules that only advise.
ADVISES = {
    "some-text-needs-javascript": "Send this text in the page's HTML too, if it matters to a reader.",
    "main-heading": "Give the page one <h1> that says what it is about.",
    "heading-order": "Go down one heading level at a time, so the parts of the page are clear.",
    "structured-data": "Correct the JSON-LD block, and describe only what the page shows.",
}

#: The crawlers that decide whether a page can appear in an assistant's search answers.
SEARCH_CRAWLERS = ("OAI-SearchBot", "Claude-SearchBot", "PerplexityBot")

#: Others a flow may name. A name nobody knows would pass on the general rules and check nothing.
_OTHER_CRAWLERS = (
    "Googlebot", "Bingbot", "Google-Extended", "GPTBot", "ChatGPT-User", "ClaudeBot", "Claude-User",
    "Perplexity-User", "Applebot", "Applebot-Extended", "Amazonbot", "CCBot", "DuckAssistBot",
    "Meta-ExternalAgent", "MistralAI-User",
)

#: Above this share of the text nothing is said: a date or a price often differs.
_ALL_THERE = 90

#: Things whose `name` a reader expects to see on the page.
_NAMED = {"Product", "Recipe", "Event", "Course", "Book", "Movie", "SoftwareApplication"}


# ── is the text there ─────────────────────────────────────────────────────────

def _key(text: str) -> str:
    """Letters and digits only, so markup, spacing and capitals make no difference."""
    return re.sub(r"[\W_]+", "", text).casefold()


def _share_found(text: str, haystack: str) -> float:
    """How much of `text` is in `haystack`, a `_key`: all, or the share of its runs of four words."""
    if _key(text) in haystack:
        return 1.0
    words = [w for w in map(_key, text.split()) if w]
    runs = ["".join(words[i:i + 4]) for i in range(len(words) - 3)]
    return sum(run in haystack for run in runs) / len(runs) if runs else 0.0


def text_found(blocks: list[dict], source: str) -> tuple[int, list[dict]]:
    """Percent of the page's main text that its HTML holds, and the blocks it lacks, longest first."""
    haystack = _key(source)
    total = there = 0.0
    missing = []
    for block in blocks:
        size, share = len(_key(block["text"])), _share_found(block["text"], haystack)
        total += size
        there += size * share
        if size and share < 0.5:
            missing.append(block)
    missing.sort(key=lambda b: -len(b["text"]))
    return (int(100 * there / total) if total else 0), missing


# ── structured data ───────────────────────────────────────────────────────────

def _list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _types(item: dict) -> set[str]:
    return {str(t).rsplit("/", 1)[-1] for t in _list(item.get("@type"))}


def _data_problems(raw: str, page_text: str) -> list[tuple[str, str]]:
    """(what it is about, what is wrong) for one JSON-LD block. `page_text` is a `_key`."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        return [("", f"this block is not valid JSON: {reason(exc)}")]
    out = []
    for item in _list(data):
        if not isinstance(item, dict):
            out.append(("", "this block holds a value that describes nothing"))
            continue
        if "schema.org" not in json.dumps(item.get("@context")):
            out.append((", ".join(sorted(_types(item))), "it does not name schema.org as its @context"))
        for part in _list(item["@graph"]) if "@graph" in item else [item]:
            if not isinstance(part, dict) or not _types(part):
                out.append(("", "an item has no @type, so nobody knows what it describes"))
                continue
            types = _types(part)
            said = [("headline", part.get("headline"))]
            if types & _NAMED:
                said.append(("name", part.get("name")))
            if "FAQPage" in types:
                said += [("question", q.get("name")) for q in _list(part.get("mainEntity")) if isinstance(q, dict)]
            for what, value in said:
                if isinstance(value, str) and value.strip():
                    plain = re.sub(r"<[^>]*>", " ", html.unescape(value))
                    if _share_found(plain, page_text) < 0.5:
                        out.append((", ".join(sorted(types)), f"the page does not show its {what}, \"{value[:80]}\""))
    return out


# ── the verdict ───────────────────────────────────────────────────────────────

def find_problems(seen: dict, source: Source, robots: Robots, crawlers: list[str],
                  min_text: float) -> tuple[list[dict], list[dict], int | None]:
    """What fails, what is only advice, and the percent of the text found without JavaScript."""
    out: dict[str, list[dict]] = {"fail": [], "advise": []}

    def add(rule: str, selector: str, detail: str, text: str = "") -> None:
        fix = FAILS.get(rule) or ADVISES[rule]
        out["fail" if rule in FAILS else "advise"].append(
            {"rule": rule, "selector": selector, "text": text, "detail": detail, "fix": fix})

    for crawler in crawlers:
        blocked = robots.blocking(crawler, seen["url"])
        if blocked:
            add("crawler-blocked", f"robots.txt: {crawler}", f"robots.txt keeps {crawler} off this page", blocked)

    percent = None
    wrong_status = status_problem(source, seen["status"], seen["url"])
    if wrong_status:
        add("page-status", "the page's address", wrong_status)
    else:
        percent, missing = text_found(seen["blocks"], source.text)
        if percent < min_text:
            add("text-needs-javascript", seen["root"],
                f"only {percent}% of the main text is there before JavaScript runs; "
                f"{min_text:g}% is asked", missing[0]["text"][:80] if missing else "")
        elif percent < _ALL_THERE:
            for block in missing[:3]:
                add("some-text-needs-javascript", block["selector"],
                    "this text is not there before JavaScript runs", block["text"][:80])

    headings = seen["headings"]
    tops = [h for h in headings if h["level"] == 1]
    if len(tops) != 1:
        add("main-heading", tops[1]["selector"] if tops else "h1",
            f"the page has {len(tops)} main headings (h1)" if tops else "the page has no main heading (h1)",
            tops[1]["text"] if tops else "")
    for above, heading in zip(headings, headings[1:]):
        if heading["level"] > above["level"] + 1:
            add("heading-order", heading["selector"],
                f"an h{heading['level']} follows an h{above['level']}, which skips a level", heading["text"])

    page_text = _key(seen["text"])
    for number, raw in enumerate(seen["data"], 1):
        for about, why in _data_problems(raw, page_text):
            add("structured-data", f"JSON-LD block {number}", why, about)
    return out["fail"], out["advise"], percent


def _crawlers_rule(value) -> str | None:
    known = {name.lower() for name in (*SEARCH_CRAWLERS, *_OTHER_CRAWLERS)}
    unknown = [name for name in value if str(name).lower() not in known]
    if not value:
        return "names no crawler; to leave them all out, put \"crawler-blocked\" in `skip`"
    return f"names a crawler Stepper does not know: {', '.join(map(str, unknown))}" if unknown else None


def _percent_rule(value) -> str | None:
    return None if 1 <= value <= 100 else "must be from 1 to 100"


_skip_rule = skip_rule(FAILS, ADVISES)


class AssertAiReadyAction(ActionStrategy):
    """
    Fail the step when something keeps AI assistants from finding or reading this page.

    Put it after the step that opens a public page. It asks the server for the
    page again with no cookies and no JavaScript, which is what the crawlers of
    AI assistants read, and compares that with the open page.

    Rules that fail the step:

        page-status            an error, or a visitor with no cookies is sent elsewhere
        crawler-blocked        robots.txt keeps out a crawler named in `crawlers`
        text-needs-javascript  less than `min_text` percent of the main text is
                               there before JavaScript runs

    Rules that only advise:

        some-text-needs-javascript  the longest texts that need JavaScript, when
                                    less than 90% is there without it
        main-heading                no h1, or more than one
        heading-order               a heading skips a level
        structured-data             a JSON-LD block that is not valid, or names a
                                    headline, product or question the page does not show

    `crawlers` are the ones you want to be read by. By default they are those that
    feed the search answers of ChatGPT, Claude and Perplexity. The ones that
    collect text to train models (GPTBot, ClaudeBot) are not on the list, so
    blocking them is no problem. Google's AI answers follow Googlebot, which
    `assert_seo` checks.

    A pass means nothing blocks the page. It does not say that an AI will quote
    it or that the text answers a question, and a firewall that turns a crawler
    away is not seen. The main text is what is inside <main>, or the page without
    its header, footer and side parts. Text inside an iframe or a shadow root is
    not read.

    It never resolves an element, so the fuzzy cascade cannot make it pass by
    finding some other element. A page that is not http(s) or has no main text,
    or a server that gives no answer, fails the step.
    """
    action_name = "assert_ai_ready"
    params = (
        Param("crawlers", "text_list", default=list(SEARCH_CRAWLERS),
              rule=_crawlers_rule, rule_severity="warning",
              rule_doc="be names of known crawlers, such as OAI-SearchBot",
              doc="The AI crawlers that must be able to read the page."),
        Param("min_text", "number", default=50, rule=_percent_rule, rule_doc="be from 1 to 100",
              doc="Percent of the main text that must be there without JavaScript."),
        Param("skip", "text_list", rule=_skip_rule,
              rule_doc="be rule names from the lists above, and leave one that can fail",
              doc="Rules to leave out."),
        Param("ignore", "selector_list",
              doc="CSS selector or selectors; what is inside a match is not checked "
                  "(for example comments that load later)."),
        Param("timeout_s", "number", default=10,
              rule=_positive_rule, rule_doc="be greater than 0",
              doc="Longest wait for each answer from the server."),
    )
    example = {"action": "assert_ai_ready", "description": "AI assistants can read the page",
               "extra": {"crawlers": ["OAI-SearchBot", "Claude-SearchBot"]}}
    domain      = "web"
    read_only   = True

    def __init__(self, transport: Transport | None = None) -> None:
        self._transport = transport or UrllibTransport()

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        extra = step.extra

        def fail(why: str) -> StepResult:
            return StepResult(step=step, status="failed", error=f"assert_ai_ready: {why}")

        skip, crawlers = extra.get("skip") or [], extra.get("crawlers", list(SEARCH_CRAWLERS))
        min_text = extra.get("min_text", 50)
        if not isinstance(skip, list):
            return fail("extra.skip must be a list of rule names")
        problem = _skip_rule(skip)
        if problem:
            return fail(f"extra.skip {problem}")
        if not isinstance(crawlers, list) or not crawlers:
            return fail("extra.crawlers must be a list of at least one crawler's name")
        if isinstance(min_text, bool) or not isinstance(min_text, (int, float)) or _percent_rule(min_text):
            return fail("extra.min_text must be a number from 1 to 100")
        if urlsplit(page.url).scheme not in ("http", "https"):
            return fail("the open page has no http(s) address, so no crawler could reach it")
        try:
            seen = await run_probe(page, "ai_ready_probes.js", extra.get("ignore"))
        except Exception as exc:
            return fail(f"the page could not be read: {reason(exc)}")
        if not any(_key(b["text"]) for b in seen["blocks"]):
            return fail("the page shows no main text, so nothing was checked")
        address = seen["url"].split("#")[0]
        try:
            source, robots = await crawl(self._transport, address, seen["user_agent"], extra.get("timeout_s", 10))
        except (OSError, ValueError) as exc:
            return fail(f"the server gave no answer to a plain request: {reason(exc)}")

        crawlers = [str(c).strip() for c in crawlers]
        *found, percent = find_problems({**seen, "url": address}, source, robots, crawlers, min_text)
        if percent is None and "page-status" in skip and "text-needs-javascript" not in skip:
            return fail(f"the main text could not be compared: {status_problem(source, seen['status'], address)}")
        violations, advice = ([p for p in some if p["rule"] not in skip] for some in found)
        output = {"url": show_url(address), "violations": violations, "advice": advice,
                  "text_without_javascript": percent,
                  "crawlers": {c: "blocked" if robots.blocking(c, address) else "allowed" for c in crawlers}}
        report = format_report("assert_ai_ready", output["url"], violations, advice)
        if violations:
            return StepResult(step=step, status="failed", output=output, error=report)
        if advice:
            logger.warning(report)
        else:
            logger.info("assert_ai_ready: nothing keeps AI crawlers from %s", output["url"])
        return StepResult(step=step, status="passed", output=output)
