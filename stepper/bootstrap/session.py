"""
Deprecated: the web domain moved to ``stepper/domains/web/session.py`` and the
domain contract to ``stepper/engine/domain.py``.

For one release this module *is* ``stepper.domains.web.session`` (aliased in
``sys.modules``), so every name it used to export still imports from here,
importing it still registers the web domain, and a monkeypatch through either
path lands on the same module.
"""
import importlib
import sys

sys.modules[__name__] = importlib.import_module("stepper.domains.web.session")
