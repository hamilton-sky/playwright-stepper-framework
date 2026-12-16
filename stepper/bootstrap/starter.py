"""
The example `stepper init` gives every new project: a small page and a flow that drives it.

Standard library only. The page needs no network, so the flow passes on any machine
with a browser; `stepper init` writes both files into the project (bootstrap/project.py).
"""
from __future__ import annotations

HELLO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Hello Stepper</title>
</head>
<body>
  <h1>Hello Stepper</h1>
  <p>Type a name and press the button.</p>
  <label for="name">Your name</label>
  <input id="name" type="text">
  <button id="greet" type="button"
    onclick="document.getElementById('greeting').textContent = 'Hello, ' + document.getElementById('name').value + '!'">Say hello</button>
  <p id="greeting" role="status"></p>
</body>
</html>
"""


def hello_flow(page_url: str) -> dict:
    """The hello_stepper flow, pointed at the page at `page_url`."""
    return {
        "name": "Hello Stepper",
        "description": ("Opens a page in this project, types a name, presses a button and "
                        "checks the greeting. No network, no logins."),
        "variables": {"page_url": page_url, "name": "Ada"},
        "steps": [
            {"action": "navigate", "description": "Open the example page",
             "url": "{{page_url}}"},
            {"action": "fill", "description": "Type a name",
             "element": {"label": "Your name", "id": "name"}, "input_value": "{{name}}"},
            {"action": "click", "description": "Press Say hello",
             "element": {"role": "button", "name": "Say hello"}},
            {"action": "assert_text", "description": "The greeting shows",
             "element": {"id": "greeting"}, "extra": {"expected": "Hello, Ada!"}},
            {"action": "web_screenshot", "description": "Keep a picture of the page",
             "extra": {"name": "hello"}},
        ],
    }
