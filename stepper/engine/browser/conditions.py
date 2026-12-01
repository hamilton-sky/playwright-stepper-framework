"""Deprecated alias of ``stepper.domains.web.conditions``: the web domain's code lives there now."""
import importlib
import sys

sys.modules[__name__] = importlib.import_module("stepper.domains.web.conditions")
