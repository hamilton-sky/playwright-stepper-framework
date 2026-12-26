"""
actions/_crawler.py: a page as a crawler gets it, for assert_seo and assert_ai_ready.

The open tab is signed in and has run its JavaScript, so it can look fine when a
crawler sees nothing. This asks the server again with no cookies and no
JavaScript, and reads robots.txt the way RFC 9309 and Google do: the group for
the crawler's own name, else `*`, and in it the longest rule that matches.

It says who it is with the browser's own user agent, never with a crawler's name.
"""

from __future__ import annotations

import asyncio
import difflib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from stepper.engine.transport import LOOPBACK_HOSTS, Transport, TransportResponse

#: Google reads no more of robots.txt than this.
_ROBOTS_LIMIT = 500 * 1024
_FIELDS = ("user-agent", "allow", "disallow", "sitemap")
_HOPS = 5


def show_url(url: str) -> str:
    """An address for a report: no query and no password, because either can hold a secret."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


def is_loopback(url: str) -> bool:
    return urlsplit(url).hostname in LOOPBACK_HOSTS


# ── robots.txt ────────────────────────────────────────────────────────────────

def _octets(path: str) -> str:
    """One spelling for a path: `/é` and `/%c3%a9` are the same address."""
    return re.sub(r"%[0-9a-fA-F]{2}", lambda m: m[0].upper(), quote(path, safe="%/?#[]@!$&'()*+,;=:~"))


def _matches(pattern: str, path: str) -> bool:
    """`*` is any text and a final `$` is the end. Plain searching, so no pattern can make it slow."""
    ends = pattern.endswith("$")
    first, *rest = _octets(pattern[:-1] if ends else pattern).split("*")
    if not path.startswith(first):
        return False
    at = len(first)
    if not rest:
        return not ends or at == len(path)
    for part in rest[:-1]:
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    if ends:
        return len(path) - len(rest[-1]) >= at and path.endswith(rest[-1])
    return path.find(rest[-1], at) >= 0


@dataclass
class Robots:
    """What robots.txt answered: its rules, and what is wrong with it as (line, why)."""

    status: int
    groups: list[tuple[set[str], list[tuple[bool, str]]]] = field(default_factory=list)
    problems: list[tuple[str, str]] = field(default_factory=list)

    @property
    def unreachable(self) -> bool:
        """Crawlers stay away from the whole site while robots.txt answers like this."""
        return self.status >= 500 or self.status == 429

    def blocking(self, crawler: str, url: str) -> str | None:
        """The rule that keeps this crawler off this address, or None."""
        if self.unreachable:
            return f"robots.txt answers {self.status}"
        name = crawler.lower()
        rules = [r for names, found in self.groups if name in names for r in found]
        if not any(name in names for names, _ in self.groups):
            rules = [r for names, found in self.groups if "*" in names for r in found]
        parts = urlsplit(url)
        path = _octets((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        hits = [(len(_octets(p)), allow, p) for allow, p in rules if p and _matches(p, path)]
        if not hits:
            return None
        _, allow, pattern = max(hits)   # the longest; on a tie `allow` wins
        return None if allow else f"Disallow: {pattern}"


def parse_robots(status: int, text: str) -> Robots:
    robots = Robots(status)
    if 400 <= status < 500 and status != 429:
        return robots   # no file, so nothing is blocked
    if status >= 300:
        robots.problems.append(("", f"robots.txt answers {status}, so crawlers stay away from the whole site"
                                if robots.unreachable else f"robots.txt answers {status}"))
        return robots
    if re.match(r"\s*<(!doctype|html|head|body|!--)", text, re.IGNORECASE):
        robots.problems.append(("", "robots.txt is a web page, not rules; answer 404 if there are none"))
        return robots
    if len(text.encode()) > _ROBOTS_LIMIT:
        robots.problems.append(("", "robots.txt is larger than 500 KB; Google ignores the rest"))
        text = text.encode()[:_ROBOTS_LIMIT].decode("utf-8", "ignore")

    names: set[str] | None = None
    rules: list = []
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue

        def wrong(why: str, shown: str = line[:120]) -> None:
            robots.problems.append((shown, why))

        key, colon, value = (part.strip() for part in line.partition(":"))
        key = key.lower().replace(" ", "-")
        if not colon:
            wrong("this line is not \"name: value\"")
        elif key == "user-agent":
            if names is None or rules:
                names, rules = set(), []
                robots.groups.append((names, rules))
            token = re.match(r"\*|[A-Za-z_-]+", value)
            if token:
                names.add(token[0].lower())
            else:
                wrong("this line names no crawler")
        elif key in ("allow", "disallow"):
            if names is None:
                wrong("this rule comes before any User-agent line, so it is ignored")
            elif value and value[0] not in "/*":
                wrong("the path must start with / or *")
            else:
                if "$" in value[:-1]:
                    wrong("$ means \"the end\" and belongs only at the end of a path")
                rules.append((key == "allow", value))
        elif key == "sitemap":
            if urlsplit(value).scheme not in ("http", "https"):
                wrong("a sitemap needs its whole address, starting with https://")
        else:
            # Other names are extensions and ignored by the standard; a slip of the finger is not.
            near = difflib.get_close_matches(key, _FIELDS, n=1, cutoff=0.8)
            if near:
                wrong(f"unknown name; did you mean {near[0].capitalize()}?")
    return robots


# ── the page's own HTML ───────────────────────────────────────────────────────

class _Reader(HTMLParser):
    """The text of an HTML source and its robots tags, with nothing run."""

    _SILENT = ("script", "style")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.robots: list[tuple[str, str]] = []
        self._silent = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SILENT:
            self._silent += 1
        elif tag == "meta":
            got = {k: v or "" for k, v in attrs}
            if got.get("name", "").strip().lower() in ("robots", "googlebot"):
                self.robots.append((got["name"].strip().lower(), got.get("content", "")))

    def handle_startendtag(self, tag, attrs):
        if tag == "meta":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in self._SILENT and self._silent:
            self._silent -= 1

    def handle_data(self, data):
        if not self._silent:
            self.text.append(data)


@dataclass(frozen=True)
class Source:
    """The answer a visitor with no cookies gets, before any JavaScript."""

    status: int
    location: str = ""
    robots_headers: tuple[str, ...] = ()
    links: tuple[str, ...] = ()
    text: str = ""
    robots_tags: tuple[tuple[str, str], ...] = ()


def _decode(answer: TransportResponse) -> str:
    named = re.search(rb"""<meta[^>]+charset=["']?([\w-]+)""", answer.body[:2048], re.IGNORECASE)
    for charset in filter(None, (answer.charset, named and named[1].decode("ascii"), "utf-8")):
        try:
            return answer.body.decode(charset, "replace")
        except LookupError:
            continue
    return ""


def read_source(answer: TransportResponse, url: str) -> Source:
    def header(name: str) -> tuple[str, ...]:
        return tuple(v for k, v in answer.header_list if k.lower() == name)

    reader = _Reader()
    reader.feed(_decode(answer))
    reader.close()
    return Source(answer.status, "".join(urljoin(url, v) for v in header("location")[:1]),
                  header("x-robots-tag"), header("link"), "".join(reader.text), tuple(reader.robots))


async def crawl(transport: Transport, url: str, user_agent: str, timeout: float) -> tuple[Source, Robots]:
    """The page and the site's robots.txt. Raises OSError or ValueError when the server gives no answer."""
    def get(address: str) -> TransportResponse:
        return transport.send("GET", address, {"User-Agent": user_agent, "Accept": "text/html,*/*;q=0.8"},
                              None, timeout)

    def robots() -> Robots:
        address = urljoin(url, "/robots.txt")
        for _ in range(_HOPS + 1):
            answer = get(address)
            onward = next((v for k, v in answer.header_list if k.lower() == "location"), None)
            if not (300 <= answer.status < 400 and onward):
                return parse_robots(answer.status, answer.body.decode("utf-8", "replace"))
            address = urljoin(address, onward)
            if urlsplit(address).scheme not in ("http", "https"):
                break
        return parse_robots(404, "")   # Google gives up here and reads it as no file

    page, rules = await asyncio.gather(asyncio.to_thread(get, url), asyncio.to_thread(robots))
    return read_source(page, url), rules


# ── what both steps share ─────────────────────────────────────────────────────

def status_problem(source: Source, browser_status: int, url: str) -> str | None:
    """Why a visitor with no cookies does not get this page, or None."""
    if source.status == 200:
        return None
    if 300 <= source.status < 400:
        where = show_url(source.location) if source.location else "another address"
        return f"a visitor with no cookies is sent to {where} ({source.status})"
    if browser_status == 200:
        return (f"a visitor with no cookies gets {source.status}, though this browser got 200; "
                "the page needs a sign-in, or the server refuses programs")
    return f"the page answers {source.status}"


def skip_rule(fails: dict, advises: dict):
    """The check of a `skip` list: known rules only, and something left that can fail."""
    def check(value) -> str | None:
        known = [*fails, *advises]
        for name in value:
            if name not in known:
                near = difflib.get_close_matches(str(name), known, n=1)
                return f"names an unknown rule, {name!r}; " + (f"did you mean {near[0]!r}?" if near
                                                     else f"one of {', '.join(known)}")
        if not set(fails) - set(value):
            return "leaves out every rule that can fail, so the step could never fail"
        return None
    return check


def format_report(action: str, url: str, violations: list[dict], advice: list[dict]) -> str:
    """What fails, then the advice: one line each."""
    lines = [f"{action}: {len(violations)} problem(s) on {url}" if violations
             else f"{action}: nothing blocks {url}"]
    for title, found in ((None, violations), ("Advice, which does not fail the step:", advice)):
        if title and found:
            lines.append(title)
        for p in found:
            text = f' "{p["text"]}"' if p["text"] else ""
            lines.append(f"  [{p['rule']}] {p['selector']}{text}: {p['detail']}")
    return "\n".join(lines)
