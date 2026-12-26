# Search and AI readiness: can Google and AI assistants find and read a page?

Two steps check a public page before you release it. `assert_seo` is about search engines,
`assert_ai_ready` about the assistants that answer from the web, such as ChatGPT, Claude and
Perplexity. What blocks the page fails the step. The rest is advice and never does.

```json
{"name": "public_pages", "steps": [
  {"action": "navigate", "domain": "web", "description": "the shoes", "url": "{{base}}/shoes"},
  {"action": "assert_seo", "domain": "web", "description": "the shoes", "continue_on_failure": true,
   "extra": {"site": "https://www.example.com"}},
  {"action": "assert_ai_ready", "domain": "web", "description": "the shoes", "continue_on_failure": true}
]}
```

Repeat the three steps for each public page. A page behind a sign-in needs neither.

Both steps read the open page, then ask the server for it again with no cookies and without running
its JavaScript, because that is what a crawler gets. They also read `robots.txt`. The request says
who it is with the browser's own name, never with a crawler's.

## What fails

| Step | Rule | When |
|---|---|---|
| both | `page-status` | the page answers with an error, or a visitor with no cookies is sent elsewhere |
| `assert_seo` | `hidden-from-search` | a `noindex` in the page or in the server's answer, or `robots.txt` keeps Google off |
| | `title` | the page has no title |
| | `canonical` | the canonical link is missing, names another page, or is not on `site` |
| | `robots-txt` | `robots.txt` has a mistake, is a web page, or answers with an error |
| | `links` | a link has no address, or JavaScript for one |
| `assert_ai_ready` | `crawler-blocked` | `robots.txt` keeps out a crawler you want |
| | `text-needs-javascript` | less than half of the main text is there before JavaScript runs (`min_text`) |

## What is advice

| Step | Rule | When |
|---|---|---|
| `assert_seo` | `description` | the page has none |
| | `title-length` | the title is longer than 70 characters |
| | `title-repeated` | an earlier page of the same run has the same title |
| | `language-links` | a wrong language code or address, or this page is left out |
| `assert_ai_ready` | `some-text-needs-javascript` | the longest texts that are missing, when less than 90% is there |
| | `main-heading` | no `<h1>`, or more than one |
| | `heading-order` | a heading skips a level |
| | `structured-data` | JSON-LD that is not valid, or names something the page does not show |

## Settings

- **A test site hidden from Google on purpose:** `"skip": ["hidden-from-search"]` on `assert_seo`.
- **The public address:** `"site": "https://www.example.com"`. The canonical link must then be on it,
  also when the flow runs against a test copy.
- **Which AI crawlers you want:** `"crawlers"`. The default is `OAI-SearchBot`, `Claude-SearchBot` and
  `PerplexityBot`, which feed the search answers of [ChatGPT](https://developers.openai.com/docs/bots),
  [Claude](https://privacy.claude.com/en/articles/8896518-does-anthropic-crawl-data-from-the-web-and-how-can-site-owners-block-the-crawler)
  and [Perplexity](https://docs.perplexity.ai/docs/resources/perplexity-crawlers). Blocking the ones that
  collect text to train models, such as `GPTBot`, is no problem unless you name them.
- **A page that is a copy of another on purpose:** `"skip": ["canonical"]`.

## Where to see it

- The run's page in `stepper ui` has a **Search and AI readiness** section, with how to fix each problem.
- [Compare two runs](compare-runs.md) to see what a release changed, for example that a page is now
  hidden from Google. Advice is not compared.

## What it does not prove

- How the page will rank, or whether an AI will quote it. There is no score for that reason.
- That the text is correct, or answers what people ask.
- That a firewall lets the crawlers in. `robots.txt` can allow a crawler that a firewall turns away,
  and the opposite: a server that refuses programs can fail `page-status` although it lets Google in.
- Anything about text inside an iframe or a shadow root, or structured data other than JSON-LD.
