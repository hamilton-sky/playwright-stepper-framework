"""
actions/seo.py: can a search engine find this page?

seo_probes.js reads the open page, _crawler.py asks the server for it again the
way a crawler does, and this module compares both with the rules. Code decides:
the same page gets the same answer, with no model.

It says that nothing blocks the page. It says nothing about how the page ranks.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import unquote, urljoin, urlsplit

from stepper.engine.actions._crawler import (
    Robots, Source, crawl, format_report, is_loopback, show_url, skip_rule, status_problem,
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
    "hidden-from-search": "Remove the noindex, or the Disallow rule in robots.txt. On a test site that is hidden "
                          "on purpose, put this rule under skip in the step.",
    "title": "Give the page a <title> that says what it is about.",
    "canonical": "Add one <link rel=\"canonical\"> in the <head> with this page's own full public address.",
    "robots-txt": "Correct the line in robots.txt. With no rules to give, answer 404 instead.",
    "links": "Give the link an href with the address it opens, or make it a <button> if it opens nothing.",
}

#: The rules that only advise.
ADVISES = {
    "description": "Add a <meta name=\"description\"> with a sentence or two about this page.",
    "title-length": "Put what matters first and shorten the title.",
    "title-repeated": "Give each page a title of its own.",
    "language-links": "List every language version with its full address, this page included, "
                      "and use codes such as en, en-GB or x-default.",
}

_LONG_TITLE = 70

#: Country codes often used where a language code belongs.
_NOT_LANGUAGES = {"cn": "zh", "cz": "cs", "dk": "da", "gr": "el", "jp": "ja", "ua": "uk"}
_LANGUAGE = re.compile(r"[a-z]{2,3}(-[a-z]{4})?(-([a-z]{2}|\d{3}))?")

#: Robots rules that hold a colon of their own, so what stands before it is no crawler's name.
_WITH_VALUE = ("unavailable_after", "max-snippet", "max-image-preview", "max-video-preview")

#: Where a run keeps the titles it has seen: {title: page}.
_SEEN_TITLES = "_seo_titles"


def _says_noindex(content: str) -> bool:
    return bool({"noindex", "none"} & {w.strip().lower() for w in content.split(",")})


def _header_hides(value: str) -> bool:
    """One X-Robots-Tag header. `otherbot: noindex` is about that crawler only."""
    name, colon, rest = value.partition(":")
    if colon and "," not in name and name.strip().lower() not in _WITH_VALUE:
        return name.strip().lower() == "googlebot" and _says_noindex(rest)
    return _says_noindex(value)


def _place(url: str) -> str:
    """An address's path, with the spellings that open the same page made equal."""
    path = re.sub(r"/index\.html?$", "/", unquote(urlsplit(url).path))
    return path.rstrip("/") or "/"


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def _header_canonicals(source: Source, url: str) -> list[dict]:
    found = [m[1] for value in source.links
             for m in re.finditer(r"<([^>]*)>([^<]*)", value)
             if re.search(r"rel\s*=\s*\"?[^\";,]*\bcanonical\b", m[2], re.IGNORECASE)]
    return [{"href": href, "url": urljoin(url, href), "in_head": True} for href in found]


def _canonical_problem(found: list[dict], page: str, site: str | None) -> str | None:
    """Why the canonical link does not name this page, or None."""
    in_head = [c for c in found if c["in_head"]]
    if not in_head:
        return ("the canonical link is outside the <head>, where search engines ignore it" if found
                else "the page has no canonical link")
    if len({c["url"] for c in in_head}) > 1:
        return f"the page has {len(in_head)} canonical links that name different addresses"
    href, url = in_head[0]["href"], in_head[0]["url"]
    if not href or urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        return "the canonical link has no usable address"
    if _place(url) != _place(page):
        return f"the canonical link names another page, {show_url(url)}, so this one is left out"
    if site and _origin(url) != _origin(site):
        return f"the canonical link is on {_origin(url)}, not on {_origin(site)}"
    if not site and is_loopback(url) and not is_loopback(page):
        return f"the canonical link names a developer's own computer, {show_url(url)}"
    return None


def _language_problems(languages: list[dict], page: str, canonicals: list[dict]) -> list[tuple[str, str]]:
    """(language code, what is wrong) for the hreflang links."""
    out, urls = [], {}
    for link in languages:
        lang = link["lang"].lower()
        base = lang.split("-")[0]
        if lang != "x-default" and not _LANGUAGE.fullmatch(lang):
            out.append((lang, "this is not a language code"))
        elif base in _NOT_LANGUAGES:
            out.append((lang, f"{base} is a country; the language is {_NOT_LANGUAGES[base]}"))
        elif lang.endswith("-uk"):
            out.append((lang, "the code for the United Kingdom is GB"))
        if urlsplit(link["href"]).scheme not in ("http", "https"):
            out.append((lang, "the link needs its whole address, starting with https://"))
        if urls.setdefault(lang, link["url"]) != link["url"]:
            out.append((lang, "two different pages are given for this language"))
    own = {_place(u) for u in (page, *(c["url"] for c in canonicals))}
    if languages and not any(_place(link["url"]) in own for link in languages):
        out.append(("", "the language links leave out this page itself"))
    return out


def find_problems(seen: dict, source: Source, robots: Robots, site: str | None,
                  titles: dict) -> tuple[list[dict], list[dict]]:
    """What fails and what is only advice. `selector` says where, and is what a comparison matches on."""
    page = seen["url"]
    out: dict[str, list[dict]] = {"fail": [], "advise": []}

    def add(rule: str, selector: str, detail: str, text: str = "") -> None:
        fix = FAILS.get(rule) or ADVISES[rule]
        out["fail" if rule in FAILS else "advise"].append(
            {"rule": rule, "selector": selector, "text": text, "detail": detail, "fix": fix})

    wrong_status = status_problem(source, seen["status"], page)
    if wrong_status:
        add("page-status", "the page's address", wrong_status)

    tags = [(name, content, "") for name, content in seen["robots"]]
    if not wrong_status:
        tags += [(name, content, " before its JavaScript runs") for name, content in source.robots_tags]
        for value in source.robots_headers:
            if _header_hides(value):
                add("hidden-from-search", "X-Robots-Tag header", "the server tells search engines to leave this page out (noindex)", value[:80])
                break
    for name, content, when in tags:
        if _says_noindex(content):
            add("hidden-from-search", f'meta[name="{name}"]', f"the page tells search engines to leave it out (noindex){when}", content[:80])
            break
    blocked = robots.blocking("Googlebot", page)
    if blocked and not robots.unreachable:
        add("hidden-from-search", "robots.txt", "robots.txt keeps Google off this page", blocked)
    for line, why in robots.problems:
        add("robots-txt", f"robots.txt: {line}" if line else "robots.txt", why)

    title = seen["title"]
    if not title:
        add("title", "head > title", "the page has no title")
    else:
        if len(title) > _LONG_TITLE:
            add("title-length", "head > title",
                f"the title is {len(title)} characters long; results usually cut it off", title[:80])
        first = titles.setdefault(title, page)
        if _place(first) != _place(page):
            add("title-repeated", "head > title", f"{show_url(first)} has the same title", title[:80])
    if not seen["description"]:
        add("description", 'meta[name="description"]', "the page has no description")

    canonicals = seen["canonicals"] + ([] if wrong_status else _header_canonicals(source, page))
    problem = _canonical_problem(canonicals, page, site)
    if problem:
        add("canonical", 'link[rel="canonical"]', problem)
    for lang, why in _language_problems(seen["languages"], page, canonicals):
        add("language-links", f'link[hreflang="{lang}"]' if lang else "link[hreflang]", why)
    for link in seen["links"]:
        add("links", link["selector"], f"a crawler cannot follow this link: {link['why']}", link["text"])
    return out["fail"], out["advise"]


def _site_rule(value) -> str | None:
    parts = urlsplit(value)
    ok = parts.scheme in ("http", "https") and parts.hostname and parts.path in ("", "/") and not parts.query
    return None if ok else "must be only the start of an address, like https://www.example.com"


_skip_rule = skip_rule(FAILS, ADVISES)


class AssertSeoAction(ActionStrategy):
    """
    Fail the step when something keeps search engines from finding this page.

    Put it after the step that opens a public page. It reads the open page, and
    asks the server for the page again with no cookies, as a crawler does.

    Rules that fail the step:

        page-status         an error, or a visitor with no cookies is sent elsewhere
        hidden-from-search  a noindex, or robots.txt keeps Google off the page
        title               the page has no title
        canonical           the canonical link is missing or names another page
        robots-txt          robots.txt has a mistake or answers with an error
        links               a link has no address, or JavaScript for one

    Rules that only advise:

        description         the page has no description
        title-length        the title is longer than 70 characters
        title-repeated      an earlier page of this run has the same title
        language-links      a wrong hreflang code or address, or this page left out

    Put a rule in `skip` to leave it out: `hidden-from-search` on a test site that
    is hidden from Google on purpose, `canonical` on a page that is meant to be a
    copy of another. A page behind a sign-in has nothing to gain from this step.

    A pass means nothing blocks the page. It does not predict its ranking, and a
    firewall that turns Google away is not seen. A handler added by a script to
    an <a> with no address shows only by its hand cursor. Text inside an iframe
    or a shadow root is not read.

    It never resolves an element, so the fuzzy cascade cannot make it pass by
    finding some other element. A page that is not http(s), or a server that
    gives no answer, fails the step.
    """
    action_name = "assert_seo"
    params = (
        Param("site", "text", rule=_site_rule,
              rule_doc="be only the start of an address, like https://www.example.com",
              doc="The public address of the site. The canonical link must then be on it, "
                  "also when the flow runs against a test or local copy."),
        Param("skip", "text_list", rule=_skip_rule,
              rule_doc="be rule names from the lists above, and leave one that can fail",
              doc="Rules to leave out."),
        Param("ignore", "selector_list",
              doc="CSS selector or selectors; links inside a match are not checked."),
        Param("timeout_s", "number", default=10,
              rule=_positive_rule, rule_doc="be greater than 0",
              doc="Longest wait for each answer from the server."),
    )
    example = {"action": "assert_seo", "description": "Google can find the page",
               "extra": {"site": "https://www.example.com"}}
    domain      = "web"
    read_only   = True

    def __init__(self, transport: Transport | None = None) -> None:
        self._transport = transport or UrllibTransport()

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        extra = step.extra

        def fail(why: str) -> StepResult:
            return StepResult(step=step, status="failed", error=f"assert_seo: {why}")

        skip, site = extra.get("skip") or [], extra.get("site")
        if not isinstance(skip, list):
            return fail("extra.skip must be a list of rule names")
        for name, problem in (("skip", _skip_rule(skip)), ("site", site and _site_rule(str(site)))):
            if problem:
                return fail(f"extra.{name} {problem}")
        if urlsplit(page.url).scheme not in ("http", "https"):
            return fail("the open page has no http(s) address, so no search engine could reach it")
        try:
            seen = await run_probe(page, "seo_probes.js", extra.get("ignore"))
        except Exception as exc:
            return fail(f"the page could not be read: {reason(exc)}")
        address = seen["url"].split("#")[0]
        try:
            source, robots = await crawl(self._transport, address, seen["user_agent"], extra.get("timeout_s", 10))
        except (OSError, ValueError) as exc:
            return fail(f"the server gave no answer to a plain request: {reason(exc)}")

        titles = context.get(_SEEN_TITLES)
        if titles is None:
            titles = {}
            context.store(_SEEN_TITLES, titles)
        found = find_problems({**seen, "url": address}, source, robots, site, titles)
        violations, advice = ([p for p in some if p["rule"] not in skip] for some in found)
        output = {"url": show_url(address), "violations": violations, "advice": advice}
        report = format_report("assert_seo", output["url"], violations, advice)
        if violations:
            return StepResult(step=step, status="failed", output=output, error=report)
        if advice:
            logger.warning(report)
        else:
            logger.info("assert_seo: nothing keeps search engines from %s", output["url"])
        return StepResult(step=step, status="passed", output=output)
