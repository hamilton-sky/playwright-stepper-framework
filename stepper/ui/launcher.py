"""The "Stepper" app launcher: a macOS app, a Linux desktop entry or a Windows shortcut,
each running `<python> -m stepper ui --open` in the project folder."""
from __future__ import annotations

import os
import plistlib
import platform
import shlex
import shutil
import subprocess  # nosec B404 - runs the OS's own icon and shortcut tools, never user input
import sys
import tempfile
from pathlib import Path

STATIC = Path(__file__).parent / "static"
BUNDLE_ID = "io.github.hamilton-sky.stepper"
MARKER = "X-Stepper-Launcher=1"
ICONSET = (("16x16", 16), ("16x16@2x", 32), ("32x32", 32), ("32x32@2x", 64),
           ("128x128", 128), ("128x128@2x", 256), ("256x256", 256), ("256x256@2x", 512),
           ("512x512", 512), ("512x512@2x", 1024))
_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def _exec_arg(arg: str) -> str:
    arg = arg.replace("%", "%%")
    if not any(c in _RESERVED for c in arg):
        return arg
    for ch in ('\\', '"', "`", "$"):
        arg = arg.replace(ch, "\\" + ch)
    return f'"{arg}"'


def _ps(value) -> str:
    text = str(value)
    for quote in "'\u2018\u2019\u201a\u201b":
        text = text.replace(quote, quote * 2)
    return "'" + text + "'"


def _entry_value(value) -> str:
    return (str(value).replace("\\", "\\\\").replace("\n", "\\n")
            .replace("\r", "\\r").replace("\t", "\\t"))


def _write(path: Path, text: str, mode: int | None = None, encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    if mode is not None:
        path.chmod(mode)
    return path


def _copy(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def build_launcher(system: str, dest, *, python, workdir, icon=None) -> list[Path]:
    """Write the launcher's files for `system` into `dest`; run nothing."""
    dest, python, workdir = Path(dest), str(python), str(workdir)
    if system == "Darwin":
        contents = dest / "Stepper.app" / "Contents"
        plist = plistlib.dumps({
            "CFBundleName": "Stepper", "CFBundleIdentifier": BUNDLE_ID,
            "CFBundlePackageType": "APPL", "CFBundleExecutable": "Stepper",
            "CFBundleIconFile": "Stepper"})
        # --foreground: macOS ends what an app started once the app exits, so
        # the app has to be the server rather than start one and leave.
        script = (f"#!/bin/sh\ncd {shlex.quote(workdir)} || exit 1\n"
                  f"exec {shlex.quote(python)} -m stepper ui --open --foreground\n")
        return [_write(contents / "Info.plist", plist.decode()),
                _write(contents / "MacOS" / "Stepper", script, 0o755),
                _copy(STATIC / "icon-1024.png", contents / "Resources" / "icon-1024.png")]
    if system == "Linux":
        icon = Path(icon) if icon else dest.parent / "stepper" / "icon-1024.png"
        if any(c in python for c in "\n\r"):
            raise ValueError("the python path holds a line break")
        exec_line = " ".join(_exec_arg(a) for a in (python, "-m", "stepper", "ui", "--open"))
        entry = ("[Desktop Entry]\nType=Application\nName=Stepper\n"
                 f"Exec={exec_line}\nPath={_entry_value(workdir)}\nIcon={_entry_value(icon.absolute())}\n"
                 f"Terminal=false\nCategories=Development;\n{MARKER}\n")
        return [_write(dest / "stepper.desktop", entry)]
    if system == "Windows":
        ico = dest / "stepper.ico"
        script = "\n".join([
            "$ErrorActionPreference = 'Stop'",
            f"$python = {_ps(python)}",
            "$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'",
            "if (Test-Path $pythonw) { $target = $pythonw } else { $target = $python }",
            "$folder = Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'",
            "$shell = New-Object -ComObject WScript.Shell",
            "$link = $shell.CreateShortcut((Join-Path $folder 'Stepper.lnk'))",
            "$link.TargetPath = $target",
            "$link.Arguments = '-m stepper ui --open'",
            f"$link.WorkingDirectory = {_ps(workdir)}",
            f"$link.IconLocation = {_ps(str(ico) + ',0')}",
            "$link.Save()", ""])
        return [_copy(STATIC / "stepper.ico", ico),
                _write(dest / "install-shortcut.ps1", script, encoding="utf-8-sig")]
    raise ValueError(f"no launcher for {system}")


def _workdir() -> Path:
    from stepper.bootstrap.project import find_project
    return find_project() or Path.cwd()


def _data_home() -> Path:
    given = os.environ.get("XDG_DATA_HOME", "")
    return Path(given) if given and os.path.isabs(given) else Path.home() / ".local" / "share"


def _refuse(what: Path) -> int:
    print(f"error: {what} was not made by Stepper, so it was left alone", file=sys.stderr)
    return 1


def _mac_ours(app: Path) -> bool:
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return False
    return info.get("CFBundleIdentifier") == BUNDLE_ID


def _linux_ours(entry: Path) -> bool:
    try:
        return MARKER in entry.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False


def _same_icon(path: Path) -> bool:
    try:
        return path.read_bytes() == (STATIC / "icon-1024.png").read_bytes()
    except OSError:
        return False


def _windows_dirs() -> tuple[Path, Path]:
    given = os.environ.get("APPDATA", "")
    appdata = Path(given) if given and os.path.isabs(given) else Path.home() / "AppData" / "Roaming"
    return (appdata / "Stepper",
            appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Stepper.lnk")


def _make_icns(app: Path) -> bool:
    sips, iconutil = shutil.which("sips"), shutil.which("iconutil")
    if not (sips and iconutil):
        return False
    png = app / "Contents" / "Resources" / "icon-1024.png"
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Stepper.iconset"
        iconset.mkdir()
        for name, size in ICONSET:
            made = subprocess.run(  # nosec B603, B607 - sips from PATH, fixed arguments, our own PNG
                [sips, "-z", str(size), str(size), str(png), "--out",
                 str(iconset / f"icon_{name}.png")], capture_output=True)
            if made.returncode:
                return False
        out = app / "Contents" / "Resources" / "Stepper.icns"
        done = subprocess.run(  # nosec B603, B607 - iconutil from PATH, fixed arguments
            [iconutil, "-c", "icns", str(iconset), "-o", str(out)], capture_output=True)
        return done.returncode == 0


def install_launcher() -> int:
    system, python, workdir = platform.system(), sys.executable, _workdir()
    if system == "Darwin":
        dest = Path.home() / "Applications"
        app = dest / "Stepper.app"
        if app.is_symlink() or (app.exists() and not _mac_ours(app)):
            return _refuse(app)
        try:
            shutil.rmtree(app)
        except FileNotFoundError:
            pass
        except OSError as err:
            print(f"error: could not replace {app}: {err}", file=sys.stderr)
            return 1
        build_launcher(system, dest, python=python, workdir=workdir)
        icon = "with its icon" if _make_icns(app) else "without an icon (sips or iconutil missing)"
        print(f"installed {app} {icon}")
        return 0
    if system == "Linux":
        data = _data_home()
        entry, icon = data / "applications" / "stepper.desktop", data / "stepper" / "icon-1024.png"
        if entry.exists() and not _linux_ours(entry):
            return _refuse(entry)
        if icon.exists() and not _linux_ours(entry) and not _same_icon(icon):
            return _refuse(icon)
        try:
            build_launcher(system, entry.parent, python=python, workdir=workdir, icon=icon)
        except ValueError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        _copy(STATIC / "icon-1024.png", icon)
        print(f"installed {entry}")
        return 0
    if system == "Windows":
        folder, lnk = _windows_dirs()
        if lnk.exists() and not (folder / "install-shortcut.ps1").is_file():
            return _refuse(lnk)
        powershell = shutil.which("powershell")
        if not powershell:
            print("error: powershell was not found", file=sys.stderr)
            return 1
        made = build_launcher(system, folder, python=python, workdir=workdir)
        done = subprocess.run(  # nosec B603, B607 - powershell from PATH running the script we just wrote
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(made[1])])
        if done.returncode:
            return 1
        print(f"installed {lnk}")
        return 0
    print(f"error: no launcher for {system}", file=sys.stderr)
    return 1


def uninstall_launcher() -> int:
    system = platform.system()
    if system == "Darwin":
        app = Path.home() / "Applications" / "Stepper.app"
        if app.is_symlink():
            return _refuse(app)
        if app.exists():
            if not _mac_ours(app):
                return _refuse(app)
            try:
                shutil.rmtree(app)
            except OSError as err:
                print(f"error: could not remove {app}: {err}", file=sys.stderr)
                return 1
            print(f"removed {app}")
        else:
            print("nothing to remove")
        return 0
    if system == "Linux":
        data = _data_home()
        entry, folder = data / "applications" / "stepper.desktop", data / "stepper"
        ours = entry.exists() and _linux_ours(entry)
        if entry.exists():
            if not ours:
                return _refuse(entry)
            entry.unlink()
            print(f"removed {entry}")
        else:
            print("nothing to remove")
        if ours or _same_icon(folder / "icon-1024.png"):
            (folder / "icon-1024.png").unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass
        return 0
    if system == "Windows":
        folder, lnk = _windows_dirs()
        ours = (folder / "install-shortcut.ps1").is_file()
        if lnk.exists() and not ours:
            return _refuse(lnk)
        if ours:
            lnk.unlink(missing_ok=True)
            for name in ("install-shortcut.ps1", "stepper.ico"):
                (folder / name).unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass
            print(f"removed {lnk}")
        else:
            print("nothing to remove")
        return 0
    print(f"error: no launcher for {system}", file=sys.stderr)
    return 1
