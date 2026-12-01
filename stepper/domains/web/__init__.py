"""
The web domain: a browser launched by Playwright, or an Electron app attached
over CDP. The sites under ``stepper/sites/`` are apps on it.

    session.py         WebSession, ElectronSession; registers the "web" domain
    launch.py          launch a browser, attach over CDP, browser preflight
    hooks.py           CAPTCHA probe and auto-screenshot around each step
    conditions.py      url_contains, element_exists
    anti_detection.py  stealth patches and the CAPTCHA detector

``HumanBehaviour`` stays in ``stepper/engine/browser/``: it is part of the
action contract (every ``_execute`` takes ``behaviour``), so the engine needs it
and the engine does not import domains.
"""
