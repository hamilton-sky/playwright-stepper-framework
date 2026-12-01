"""Deprecated alias of ``stepper.domains.web.anti_detection``: the web domain's code lives there now."""
import importlib
import sys

sys.modules[__name__] = importlib.import_module("stepper.domains.web.anti_detection")
