"""Deprecated alias of ``stepper.engine.glue.base_page_module``; see the package docstring."""
import importlib
import sys

sys.modules[__name__] = importlib.import_module("stepper.engine.glue.base_page_module")
