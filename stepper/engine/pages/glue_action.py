"""Deprecated alias of ``stepper.engine.glue.glue_action``; see the package docstring."""
import importlib
import sys

sys.modules[__name__] = importlib.import_module("stepper.engine.glue.glue_action")
