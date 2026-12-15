"""stepper ui --install-launcher: the files built for each platform, the icons, and a safe
install and uninstall on Linux inside a fake home."""
from __future__ import annotations

import os
import plistlib
import re
import shlex
import struct
import sys
from pathlib import Path

import pytest

from stepper import cli
from stepper.ui import launcher

STATIC = Path(launcher.__file__).parent / "static"
LINUX = sys.platform.startswith("linux")


def test_darwin_bundle(tmp_path):
    work = tmp_path / "my project"
    work.mkdir()
    made = launcher.build_launcher("Darwin", tmp_path / "out", python="/opt/py thon/bin/python3",
                                   workdir=work)
    assert all(p.exists() for p in made)
    plist = tmp_path / "out" / "Stepper.app" / "Contents" / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    assert info["CFBundleName"] == "Stepper"
    assert info["CFBundleIdentifier"] == "io.github.hamilton-sky.stepper"
    assert info["CFBundlePackageType"] == "APPL"
    assert info["CFBundleExecutable"] == "Stepper"
    assert info["CFBundleIconFile"] == "Stepper"
    exe = plist.parent / "MacOS" / "Stepper"
    assert os.access(exe, os.X_OK)
    script = exe.read_text()
    assert shlex.quote("/opt/py thon/bin/python3") in script
    assert "-m stepper ui --open" in script
    assert shlex.quote(str(work)) in script
    assert (plist.parent / "Resources" / "icon-1024.png").is_file()


def test_linux_desktop_entry_quotes_a_space_and_a_dollar(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    py = "/opt/my py/$HOME/bin/python3"
    launcher.build_launcher("Linux", tmp_path / "applications", python=py, workdir=work,
                            icon=tmp_path / "stepper" / "icon-1024.png")
    lines = (tmp_path / "applications" / "stepper.desktop").read_text().splitlines()
    assert lines[0] == "[Desktop Entry]"
    fields = dict(x.split("=", 1) for x in lines if "=" in x)
    assert fields["Type"] == "Application" and fields["Name"] == "Stepper"
    assert fields["Exec"].startswith('"/opt/my py/\\$HOME/bin/python3"')
    first, rest = fields["Exec"].split('" ', 1)
    assert re.sub(r"\\([\"`$\\])", r"\1", first[1:]) == py
    assert rest == "-m stepper ui --open"
    assert fields["Path"] == str(work)
    assert Path(fields["Icon"]).is_absolute()
    assert fields["Terminal"] == "false" and fields["Categories"] == "Development;"
    assert fields["X-Stepper-Launcher"] == "1"


def test_windows_script(tmp_path):
    work = tmp_path / "it's"
    work.mkdir()
    made = launcher.build_launcher("Windows", tmp_path / "out", python=r"C:\Py\python.exe",
                                   workdir=work)
    names = {p.name for p in made}
    assert names == {"stepper.ico", "install-shortcut.ps1"}
    text = (tmp_path / "out" / "install-shortcut.ps1").read_text()
    assert "pythonw.exe" in text and "-m stepper ui --open" in text
    assert "stepper.ico" in text and ",0" in text
    assert str(work).replace("'", "''") in text
    assert "Stepper.lnk" in text


def test_icons():
    png = (STATIC / "icon-1024.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height, depth, colour = struct.unpack(">IIBB", png[16:26])
    assert (width, height, colour) == (1024, 1024, 6)
    ico = (STATIC / "stepper.ico").read_bytes()
    count = struct.unpack("<H", ico[4:6])[0]
    sizes = {(ico[6 + 16 * i] or 256) for i in range(count)}
    assert sizes == {16, 32, 48, 256}


def _tree(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


@pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
def test_install_then_uninstall_leaves_the_home_as_it_was(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    data = tmp_path / "data"
    (data / "applications").mkdir(parents=True)
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    before = _tree(tmp_path)
    assert launcher.install_launcher() == 0
    entry = data / "applications" / "stepper.desktop"
    assert "X-Stepper-Launcher=1" in entry.read_text()
    assert (data / "stepper" / "icon-1024.png").is_file()
    assert "stepper.desktop" in capsys.readouterr().out
    assert launcher.install_launcher() == 0
    assert launcher.uninstall_launcher() == 0
    assert _tree(tmp_path) == before


@pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
def test_a_foreign_desktop_file_is_left_alone(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    (data / "applications").mkdir(parents=True)
    foreign = data / "applications" / "stepper.desktop"
    foreign.write_text("[Desktop Entry]\nName=Mine\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    assert launcher.install_launcher() == 1
    assert launcher.uninstall_launcher() == 1
    assert foreign.read_text() == "[Desktop Entry]\nName=Mine\n"
    assert not (data / "stepper").exists()
    assert "not made by Stepper" in capsys.readouterr().err


@pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
def test_the_cli_flags_run_the_launcher(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    for flag, code in (("--install-launcher", 0), ("--uninstall-launcher", 0)):
        args = cli.build_parser().parse_args(["ui", flag])
        assert args.func(args, None) == code
    assert not (tmp_path / "data" / "applications" / "stepper.desktop").exists()
