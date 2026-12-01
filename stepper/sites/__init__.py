"""
Sites: web apps on the web domain, one folder each (glue + workflows).

The non-browser domains used to live here too and moved to ``stepper/domains/``.
For one release the old import paths still work: ``stepper.sites.db.config``
*is* ``stepper.domains.db.config`` (the same module object, not a copy, so a
domain never registers twice). There are no folders left under the old names,
so discovery does not see them as components.
"""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

#: Old package → new package. Longest prefix wins.
_MOVED = {
    "stepper.sites.db.pages.db_page": "stepper.domains.db.actions",
    "stepper.sites.http.pages.http_page": "stepper.domains.http.actions",
    "stepper.sites.mac.pages.mac_page": "stepper.domains.mac.actions",
    "stepper.sites._noop.pages.noop_page": "stepper.domains.noop.actions",
    "stepper.sites.db": "stepper.domains.db",
    "stepper.sites.http": "stepper.domains.http",
    "stepper.sites.mac": "stepper.domains.mac",
    "stepper.sites._noop": "stepper.domains.noop",
}


def _target(fullname: str) -> str | None:
    for old in sorted(_MOVED, key=len, reverse=True):
        if fullname == old:
            return _MOVED[old]
        if fullname.startswith(old + "."):
            rest = fullname[len(old) + 1:]
            if rest == "pages":            # the old glue package; nothing else lived in it
                return _MOVED[old]
            return f"{_MOVED[old]}.{rest}"
    return None


class _MovedDomainFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        new = _target(fullname)
        if new is None:
            return None
        return importlib.util.spec_from_loader(fullname, self, is_package=True)

    def create_module(self, spec):
        return importlib.import_module(_target(spec.name))

    def exec_module(self, module):
        pass


if not any(isinstance(f, _MovedDomainFinder) for f in sys.meta_path):
    sys.meta_path.insert(0, _MovedDomainFinder())
