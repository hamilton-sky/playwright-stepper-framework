# Search and AI readiness: can Google and AI assistants find and read this page?

## The choice that matters most

A release can hide a page from Google, or from the crawlers behind ChatGPT, Claude and Perplexity, and nobody sees it in the browser. Stepper can prove that nothing on the page blocks them. It cannot say how the page will rank or whether an AI will quote it, so there is no score and no promise.

This plan says: what blocks a page **fails** the step, and what only makes it harder to understand is **advice** that never fails it.

shammai approved the plan in the project chat on 2026-12-26 ("start implment all").

## Goal

Before a release, a flow says whether search engines and AI assistants can find and read each public page, how to fix what is wrong, and what a change added or fixed.

## Done when

1. `assert_seo` fails, naming the rule, when: the page answers with an error or sends a visitor without cookies elsewhere (`page-status`); a `noindex` or `robots.txt` hides it from Google (`hidden-from-search`); it has no title (`title`); its canonical link is missing or names another page (`canonical`); `robots.txt` is broken (`robots-txt`); a link has no address a crawler can follow (`links`). Test: `pytest stepper/tests/unit/test_assert_seo.py stepper/tests/test_seo_in_browser.py`
2. `assert_seo` only advises on a missing description, a very long title, a title another page of the same run has, and wrong language links. Same files.
3. `assert_ai_ready` fails when `robots.txt` blocks an AI search crawler the flow wants (`crawler-blocked`), or most of the main text is missing from the page's HTML before JavaScript runs (`text-needs-javascript`). Test: `pytest stepper/tests/unit/test_assert_ai_ready.py stepper/tests/test_ai_ready_in_browser.py`
4. `assert_ai_ready` only advises on the main heading, the order of headings, and structured data that is invalid or names something the page does not show. Same files.
5. A healthy page passes both steps with no advice, and each problem planted on that page is found alone. Same files.
6. `skip` switches a rule off, for a test site that is hidden on purpose. A misspelled rule, or skipping everything that can fail, is refused. Same files.
7. What could not be checked is never a pass: a page that is not http(s), a server that does not answer, a page with no text. Same files.
8. A run's page in `stepper ui` has a "Search and AI readiness" section: per page, what fails, the advice, and how to fix each. A run without these steps looks as before. Test: `pytest stepper/tests/unit/test_ui_readiness.py`
9. `stepper compare` and the Compare page list new and fixed problems of both steps. Advice is not compared. Test: `pytest stepper/tests/unit/test_compare_runs.py`
10. `pytest stepper/tests/unit/` has no failures and no new skips.

## Files

- `stepper/engine/actions/_crawler.py`: new, fetches the page as a visitor with no cookies and no JavaScript, and reads `robots.txt`
- `stepper/engine/actions/seo.py`: new, `assert_seo`
- `stepper/engine/actions/seo_probes.js`: new, what it reads in the page
- `stepper/engine/actions/ai_ready.py`: new, `assert_ai_ready`
- `stepper/engine/actions/ai_ready_probes.js`: new, what it reads in the page
- `stepper/engine/transport.py`: keeps every value of a header sent twice; two `X-Robots-Tag` headers are common
- `stepper/engine/actions/factory.py`, `stepper/engine/actions/strategies.py`: register the two steps
- `stepper/book/recipes/web_search_ready_check.json`: new, the recipe
- `stepper/book/chapters/rules.md`: when to use them
- `stepper/run_compare.py`: compares both steps
- `stepper/ui/readiness_view.py`: new, the section's data
- `stepper/ui/app.py`, `stepper/ui/templates/run.html`: show it
- `stepper/tests/unit/test_crawler.py`, `stepper/tests/unit/test_assert_seo.py`, `stepper/tests/unit/test_assert_ai_ready.py`, `stepper/tests/unit/test_ui_readiness.py`: new
- `stepper/tests/test_seo_in_browser.py`, `stepper/tests/test_ai_ready_in_browser.py`: new, in a real browser against a local server
- `stepper/tests/unit/test_compare_runs.py`: the two steps in a comparison
- `docs/search-ai-readiness.md`: new, what each rule means and what it does not prove
- `docs/compare-runs.md`: name the new steps
- `AGENTS.md`: name the new steps (protected file)
- `CHANGELOG.md`: an entry per part
- `stepper/tests/readiness_site.py`: new, the local site both browser tests use
- `stepper/engine/actions/_probes.py`, `stepper/engine/actions/probe_helpers.js`: their comments name the scripts that share them
- `pyproject.toml`: puts the two new scripts in the wheel (protected file)
- `.github/workflows/ci.yml`: runs the two new browser test files (protected file)
- `.claude/rules/design-patterns.md`: names the two new modules (protected file)

## Not included

- Ranking, a score out of 100, or whether an AI will quote the page.
- Whether the page answers certain questions (similarity). It can be added later.
- `llms.txt`: Google ignores it.
- A firewall that blocks a crawler `robots.txt` allows. That needs the crawler's own network addresses.
- Microdata and RDFa. Structured data is read as JSON-LD only.
- Stored data: nothing changes format.

## The way I chose

The page is requested a second time with no cookies and no JavaScript, through the transport the http domain already uses, because that is what a crawler gets. Rejected: reading only the open tab. It is signed in and has run its JavaScript, so it looks fine exactly when a crawler sees nothing.

Rejected: Python's own `urllib.robotparser`. It takes the first rule that matches, where Google and the standard (RFC 9309) take the longest.

One pull request with a commit per part, not three pull requests: this thread may push one branch only.
