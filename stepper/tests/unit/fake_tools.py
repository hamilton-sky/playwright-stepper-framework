"""Fake command-line tools for tests that must never reach a real scheduler."""
import sys
from pathlib import Path


def install_fake_tool(bindir: Path, name: str, source: str) -> Path:
    """Put a fake command-line tool, written in Python, first-callable in bindir.

    POSIX: an executable file named `name` with a shebang for this Python.
    Windows: `name.py` plus a `name.cmd` that runs it with this Python, which
    shutil.which() finds through PATHEXT; a shebang means nothing there. The
    script sees the tool's own name in sys.argv[0] either way, minus ".py".
    """
    import os
    import stat

    body = source.split("\n", 1)[1] if source.startswith("#!") else source
    if os.name == "nt":
        script = bindir / f"{name}.py"
        script.write_text(body, encoding="utf-8")
        wrapper = bindir / f"{name}.cmd"
        wrapper.write_text(f'@"{sys.executable}" "%~dp0{name}.py" %*\r\n@exit /b %errorlevel%\r\n',
                           encoding="ascii")
        return wrapper
    tool = bindir / name
    tool.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    return tool
