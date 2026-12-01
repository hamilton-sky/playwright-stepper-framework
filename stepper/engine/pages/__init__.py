"""
Deprecated: ``stepper.engine.pages`` is now ``stepper.engine.glue``.

Kept for one release so code written against the old path keeps importing.
Each submodule here is the new module itself (aliased in ``sys.modules``), so
module state such as the glue driver factory is shared, not copied.
"""
