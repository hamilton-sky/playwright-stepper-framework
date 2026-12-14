"""
main.py — Entry point. The CLI lives in cli.py and the run pipeline in
bootstrap/pipeline.py; this file only makes `python stepper/main.py` work.

    python stepper/main.py run <workflow>
    python stepper/main.py --help
"""

from __future__ import annotations
import sys
from pathlib import Path

# Let `python stepper/main.py` work straight from a checkout, before anyone has
# run `pip install -e .`. Running it as a script puts stepper/ on the path, not
# the repo root — and the repo root is where both `stepper` and `poms` live, so
# it is the one entry that has to be added. Redundant once the package is
# installed, harmless when it is.
#
# This used to insert stepper/ as well, so that `engine`, `bootstrap` and
# `sites` resolved as top-level modules. They are `stepper.*` now and that
# entry is gone with them.
_repo_root = str(Path(__file__).resolve().parent.parent)
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)


def main() -> None:
    """Entry point — parse the command line (cli.py) and drive the pipeline."""
    from stepper import cli
    from stepper.bootstrap import pipeline
    raise SystemExit(cli.run_cli(pipeline))


if __name__ == "__main__":
    main()
