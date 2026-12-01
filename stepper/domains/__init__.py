"""
Domains: the kinds of session a run can act on, one folder each.

``web`` is the browser (and an Electron app over CDP); the sites under
``stepper/sites/`` are apps on it. ``db``, ``http`` and ``mac`` open something
else, and ``noop`` opens nothing at all. A domain folder holds its
``register.py`` (which registers the Domain and its actions), ``session.py``,
``actions.py`` and, where it has them, ``config.py`` and ``workflows/``.
"""
