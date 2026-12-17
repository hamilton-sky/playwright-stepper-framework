"""stepper ui --install-launcher: the files built for each platform, the icons, and a safe
install and uninstall on Linux inside a fake home."""
from __future__ import annotations

import os
import plistlib
import re
import shlex
import struct
from pathlib import Path

from stepper import cli
from stepper.ui import launcher

STATIC = Path(launcher.__file__).parent / "static"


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
    assert "-m stepper ui --open --foreground" in script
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
    # Desktop-entry values escape a backslash, which a Windows temp path has.
    assert re.sub(r"\\(.)", r"\1", fields["Path"]) == str(work)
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


def test_install_then_uninstall_leaves_the_home_as_it_was(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Linux")
    home = tmp_path / "home"
    data = tmp_path / "data"
    (data / "applications").mkdir(parents=True)
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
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


def test_a_foreign_desktop_file_is_left_alone(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Linux")
    data = tmp_path / "data"
    (data / "applications").mkdir(parents=True)
    foreign = data / "applications" / "stepper.desktop"
    foreign.write_text("[Desktop Entry]\nName=Mine\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    assert launcher.install_launcher() == 1
    assert launcher.uninstall_launcher() == 1
    assert foreign.read_text() == "[Desktop Entry]\nName=Mine\n"
    assert not (data / "stepper").exists()
    assert "not made by Stepper" in capsys.readouterr().err


def test_the_cli_flags_run_the_launcher(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Linux")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    for flag, code in (("--install-launcher", 0), ("--uninstall-launcher", 0)):
        args = cli.build_parser().parse_args(["ui", flag])
        assert args.func(args, None) == code
    assert not (tmp_path / "data" / "applications" / "stepper.desktop").exists()


def test_windows_script_doubles_curly_quotes_and_has_a_bom(tmp_path):
    work = "C:\\a\u2019; calc; \u2018b\u201a\u201b"
    launcher.build_launcher("Windows", tmp_path / "out", python=r"C:\Py\python.exe", workdir=work)
    raw = (tmp_path / "out" / "install-shortcut.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    line = [x for x in raw.decode("utf-8-sig").splitlines() if "WorkingDirectory" in x][0]
    body = line.split("= ", 1)[1]
    assert body == "'C:\\a\u2019\u2019; calc; \u2018\u2018b\u201a\u201a\u201b\u201b'"


def test_linux_entry_cannot_gain_a_key_from_a_newline(tmp_path):
    work = "/tmp/x\nExec=/bin/evil"  # nosec B108 - a path string the test never creates
    launcher.build_launcher("Linux", tmp_path / "applications", python="/usr/bin/python3",
                            workdir=work, icon=tmp_path / "i\nj.png")
    lines = (tmp_path / "applications" / "stepper.desktop").read_text().splitlines()
    assert [x for x in lines if x.startswith("Exec=")] == [
        "Exec=/usr/bin/python3 -m stepper ui --open"]
    assert "Path=/tmp/x\\nExec=/bin/evil" in lines
    try:
        launcher.build_launcher("Linux", tmp_path / "b", python="/usr/bin/py\nthon", workdir="/w")
    except ValueError:
        pass
    else:
        raise AssertionError("a newline in python must be refused")


def _linux_home(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Linux")
    data = tmp_path / "data"
    (data / "applications").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    return data


def test_a_users_own_icon_is_neither_overwritten_nor_removed(tmp_path, monkeypatch):
    data = _linux_home(tmp_path, monkeypatch)
    (data / "stepper").mkdir()
    mine = data / "stepper" / "icon-1024.png"
    mine.write_bytes(b"my own picture")
    assert launcher.install_launcher() == 1
    assert mine.read_bytes() == b"my own picture"
    assert launcher.uninstall_launcher() == 0
    assert mine.read_bytes() == b"my own picture"


def test_a_mac_app_that_is_not_ours_or_is_a_symlink_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    apps = tmp_path / "Applications"
    foreign = apps / "Stepper.app" / "Contents"
    foreign.mkdir(parents=True)
    (foreign / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.other"}))
    assert launcher.install_launcher() == 1
    assert launcher.uninstall_launcher() == 1
    assert (foreign / "Info.plist").is_file()
    real = tmp_path / "real"
    real.mkdir()
    (apps / "Stepper.app").rename(tmp_path / "moved")
    (apps / "Stepper.app").symlink_to(real)
    assert launcher.install_launcher() == 1
    assert launcher.uninstall_launcher() == 1
    assert real.is_dir() and not list(real.iterdir())


def test_a_mac_app_of_ours_is_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    launcher.build_launcher("Darwin", tmp_path / "Applications", python="/p", workdir="/w")
    assert launcher.uninstall_launcher() == 0
    assert not (tmp_path / "Applications" / "Stepper.app").exists()


def test_a_windows_shortcut_that_is_not_ours_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Windows")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    lnk = tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Stepper.lnk"
    lnk.parent.mkdir(parents=True)
    lnk.write_bytes(b"theirs")
    assert launcher.install_launcher() == 1
    assert launcher.uninstall_launcher() == 1
    assert lnk.read_bytes() == b"theirs"


def test_a_failed_windows_install_leaves_no_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.platform, "system", lambda: "Windows")
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert launcher.install_launcher() == 1
    assert not (tmp_path / "Stepper").exists()


def test_a_relative_appdata_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", "relative/dir")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    folder, lnk = launcher._windows_dirs()
    assert folder.is_absolute() and lnk.is_absolute()
