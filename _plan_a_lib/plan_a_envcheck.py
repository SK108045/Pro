#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Plan A environment self-check and auto-repair.

Called by 00_env_check_and_fix.bat. Checks:
  Python version, frida 16.x, adb, emulator/device connection, root, Play Store, Google One,
  local Billing 9.1.0 module, frida-server (optional prefetch), working directory write permissions.

Auto-repairs what it can: installs frida 16.x if mismatched (with PyPI mirror fallbacks),
registers ADB_PATH from common install locations if adb is missing, runs adb connect if disconnected,
and prefetches/pushes frida-server matching device ABI if missing.

Usage:
  python plan_a_envcheck.py            Check only
  python plan_a_envcheck.py --fix      Check and auto-repair
  python plan_a_envcheck.py --fix --prefetch-frida-server
"""

import argparse
import lzma
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPORT_DIR = BASE / "multiline-ultra-report"
RUNTIME_DIR = BASE / ".runtime"
ENV_LOCAL = BASE / "_env.local.bat"
MODULE_APK = BASE / "modules" / "module_910.apk"

PKG_ONE = "com.google.android.apps.subscriptions.red"
PKG_PLAY = "com.android.vending"
FRIDA_SPEC = "frida>=16,<17"
FRIDA_MAJOR = 16

EMULATOR_PORTS = ("16384", "7555", "16416", "62001", "21503", "5555")

ADB_CANDIDATES = [
    os.environ.get("ADB_PATH", ""),
    os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
    r"E:\MuMu\MuMuPlayer\nx_main\adb.exe",
    r"E:\MuMu\MuMuPlayer\nx_device\12.0\shell\adb.exe",
    r"E:\MuMu\MuMuPlayer\nx_device\15.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMu\emulator\nemu\vmonitor\bin\adb_server.exe",
    r"C:\Program Files\Netease\MuMu\nx_main\adb.exe",
    r"C:\Program Files (x86)\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\LDPlayer\LDPlayer4.0\adb.exe",
    r"C:\Program Files\Nox\bin\adb.exe",
    r"C:\Program Files (x86)\Nox\bin\adb.exe",
]

ADB = None
SERIAL = None
FAILS = []
WARNS = []


# --------------------------------------------------------------------------- Output

def ok(msg):
    print("   [OK] %s" % msg, flush=True)


def warn(msg):
    print("   [!]  %s" % msg, flush=True)
    WARNS.append(msg)


def bad(msg):
    print("   [X]  %s" % msg, flush=True)
    FAILS.append(msg)


def note(msg):
    print("   ... %s" % msg, flush=True)


def head(msg):
    print("\n== %s ==" % msg, flush=True)


# --------------------------------------------------------------------------- Utilities

def run(cmd, timeout=120):
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return (
            proc.returncode,
            proc.stdout.decode("utf-8", "ignore").strip(),
            proc.stderr.decode("utf-8", "ignore").strip(),
        )
    except FileNotFoundError:
        return 127, "", "Command not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "Command timed out: %s" % " ".join(cmd)
    except Exception as exc:  # noqa: BLE001
        return 1, "", str(exc)


def sh(*args, timeout=60):
    if not ADB:
        return ""
    cmd = [ADB] + (["-s", SERIAL] if SERIAL else []) + list(args)
    code, out, _err = run(cmd, timeout=timeout)
    return out if code == 0 else ""


# --------------------------------------------------------------------------- Checks

def check_python():
    head("Python")
    version = "%d.%d.%d" % sys.version_info[:3]
    if sys.version_info < (3, 9):
        bad("Python %s is too old (requires 3.9+): %s" % (version, sys.executable))
        return False
    ok("Python %s (%s)" % (version, sys.executable))
    if "WindowsApps" in sys.executable:
        warn("Currently using Microsoft Store stub Python; recommend switching to a standard local installation if frida fails to install")
    return True


def frida_version():
    code, out, _err = run([sys.executable, "-c", "import frida;print(frida.__version__)"], timeout=120)
    if code != 0 or not out:
        return ""
    return out.splitlines()[-1].strip()


def install_frida():
    spec = FRIDA_SPEC
    variants = [
        ([], "default PyPI"),
        (["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"], "Tsinghua mirror"),
        (["-i", "https://mirrors.aliyun.com/pypi/simple/"], "Aliyun mirror"),
    ]
    for extra, label in variants:
        note("pip install %s (%s)" % (spec, label))
        code, out, err = run(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"] + extra + [spec],
            timeout=1800,
        )
        if code == 0:
            ok("frida installed (%s)" % label)
            return True
        tail = (err or out).splitlines()[-3:]
        warn("Install failed (%s): %s" % (label, " / ".join(tail)))
    return False


def check_frida(fix):
    head("frida (Host)")
    version = frida_version()
    if version and version.split(".")[0] == str(FRIDA_MAJOR):
        ok("frida %s matches requirements (16.x)" % version)
        return version
    if version:
        bad("Current frida %s does not match (requires 16.x; device frida-server version must match host)" % version)

        if fix:
            if install_frida():
                version = frida_version()
                if version and version.split(".")[0] == str(FRIDA_MAJOR):
                    ok("Repaired to frida %s" % version)
                    return version
        return ""
    bad("frida is not installed (not found in pip)")
    if fix:
        if install_frida():
            version = frida_version()
            if version and version.split(".")[0] == str(FRIDA_MAJOR):
                ok("Installed frida %s" % version)
                return version
            bad("Installed version is not 16.x: %s" % (version or "unknown"))
            return ""
    return ""


def find_adb():
    global ADB
    head("adb")
    found = ""
    which = shutil.which("adb")
    if which and Path(which).is_file():
        code, _out, _err = run([which, "version"], timeout=20)
        if code == 0:
            found = which
    if not found:
        for candidate in ADB_CANDIDATES:
            if not candidate:
                continue
            path = Path(candidate)
            if not path.is_file():
                continue
            code, _out, _err = run([str(path), "version"], timeout=20)
            if code == 0:
                found = str(path)
                break
    if not found:
        bad("No usable adb.exe found; install Android platform-tools or use MuMu bundled adb")
        return ""
    ADB = found
    ok("adb: %s" % found)
    if "MuMu" in found:
        warn("Using MuMu bundled adb, which may conflict with built-in service ports on some machines; prefer platform-tools if available")
    run([ADB, "start-server"], timeout=60)
    return found


def pick_device(fix):
    global SERIAL
    head("Device Connection")
    out = sh("devices", timeout=30)
    lines = [line for line in out.splitlines()[1:] if "\tdevice" in line]
    if not lines and fix:
        for port in EMULATOR_PORTS:
            note("Trying adb connect 127.0.0.1:%s" % port)
            run([ADB, "connect", "127.0.0.1:%s" % port], timeout=15)
        out = sh("devices", timeout=30)
        lines = [line for line in out.splitlines()[1:] if "\tdevice" in line]
    if not lines:
        bad("No device detected: start MuMu first and enable 'ADB Debugging' and 'ROOT Permissions' in settings")
        return False
    serials = [line.split("\t")[0] for line in lines]
    SERIAL = serials[0]
    ok("Device: %s (total %d: %s)" % (SERIAL, len(serials), ", ".join(serials)))
    if len(serials) > 1:
        warn("Multiple devices detected; script will use the first one (%s). Keep only one active to avoid targeting the wrong instance" % SERIAL)
    return True


def check_root():
    head("ROOT Permissions")
    uid = sh("shell", "id", timeout=20)
    if "uid=0" not in uid:
        sh("root", timeout=25)
        time.sleep(2)
        uid = sh("shell", "id", timeout=20)
    if "uid=0" not in uid:
        uid = sh("shell", "su -c id", timeout=20)
    if "uid=0" in uid:
        ok("Root access obtained: %s" % uid.split(" ")[0])
        return True
    bad("Device lacks root access: MuMu Settings -> Other -> Enable ROOT, then restart emulator")
    return False


def check_packages():
    head("Play Store / Google One")
    have = sh("shell", "pm list packages", timeout=60)
    if PKG_PLAY in have:
        ok("Play Store %s installed" % PKG_PLAY)
    else:
        bad("Missing Play Store %s: requires a GMS-enabled system image to sign into Google accounts" % PKG_PLAY)
    if PKG_ONE in have:
        ok("Google One %s installed" % PKG_ONE)
    else:
        bad(
            "Missing Google One %s — the script launches this app and will fail without it; "
            "install 'Google One' from Play Store on the device first" % PKG_ONE
        )
        return False
    if sh("shell", "pidof %s" % PKG_PLAY, timeout=20):
        ok("Play Store process is running")
    else:
        warn("Play Store is not currently running; the script will launch it automatically, or open it manually once if needed")
    return True


def check_module():
    head("Billing 9.1.0 Module")
    if not MODULE_APK.is_file():
        bad("Local module missing: %s" % MODULE_APK)
        return False
    size = MODULE_APK.stat().st_size
    try:
        with zipfile.ZipFile(MODULE_APK) as archive:
            broken = archive.testzip()
        if broken:
            bad("Corrupted entry inside module APK: %s" % broken)
            return False
    except Exception as exc:  # noqa: BLE001
        bad("Unable to parse module APK: %s" % exc)
        return False
    ok("modules/module_910.apk verified (%d bytes)" % size)
    return True


def device_abi():
    abi = sh("shell", "getprop ro.product.cpu.abi", timeout=20).strip()
    return abi or "arm64-v8a"


def prefetch_frida_server(version):
    head("frida-server (Device, Optional Prefetch)")
    if not version or not ADB or not SERIAL:
        warn("Skipped: requires valid frida version and active device connection")
        return False
    remote = "/data/local/tmp/frida-server-%s" % version
    if sh("shell", "ls %s 2>/dev/null" % remote, timeout=20):
        ok("Device already has %s; download skipped" % remote)
        return True
    abi = device_abi()
    arch = {
        "arm64-v8a": "arm64",
        "armeabi-v7a": "arm",
        "armeabi": "arm",
        "x86_64": "x86_64",
        "x86": "x86",
    }.get(abi, "arm64")
    url = (
        "https://github.com/frida/frida/releases/download/%s/"
        "frida-server-%s-android-%s.xz" % (version, version, arch)
    )
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    packed = RUNTIME_DIR / ("frida-server-%s.xz" % version)
    raw = RUNTIME_DIR / ("frida-server-%s" % version)
    if not raw.is_file():
        note("Downloading %s" % url)
        try:
            with urllib.request.urlopen(url, timeout=180) as response, open(packed, "wb") as target:
                target.write(response.read())
            with lzma.open(packed, "rb") as source, open(raw, "wb") as target:
                target.write(source.read())
            packed.unlink(missing_ok=True)
            ok("Downloaded and extracted (%d bytes)" % raw.stat().st_size)
        except Exception as exc:  # noqa: BLE001
            bad("Download failed: %s (retry with proxy, or manually place frida-server at %s)" % (exc, remote))
            return False
    code, out, err = run([ADB, "-s", SERIAL, "push", str(raw), remote], timeout=180)
    if code != 0:
        bad("Failed to push to device: %s" % (err or out))
        return False
    sh("shell", "chmod 755 %s" % remote, timeout=30)
    ok("Pushed %s (%s / %s)" % (remote, abi, arch))
    return True


def check_dirs():
    head("Working Directory")
    try:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        probe = REPORT_DIR / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        ok("State directory writable: %s" % REPORT_DIR)
    except Exception as exc:  # noqa: BLE001
        bad("Working directory is not writable (%s): move the entire folder to Desktop or D: drive and retry" % exc)
        return False
    ok("Program directory: %s" % BASE)
    return True


def write_env_local(adb_path):
    if not adb_path:
        return
    try:
        content = (
            "@echo off\n"
            "rem generated by plan_a_envcheck.py - do not edit (ASCII only on purpose)\n"
            'set "ADB_PATH=%s"\n' % adb_path
        )
        # Use newline="\r\n" so cmd receives standard CRLF without doubling \n in text mode
        with open(ENV_LOCAL, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(content)
        ok("Wrote %s (other batch scripts will reuse this adb path)" % ENV_LOCAL.name)
    except Exception as exc:  # noqa: BLE001
        warn("Failed to write _env.local.bat: %s" % exc)


def check_pip_health():
    head("pip Availability")
    code, out, _err = run([sys.executable, "-m", "pip", "--version"], timeout=120)
    if code == 0:
        ok(out.splitlines()[0])
        return True
    warn("pip is unavailable; if frida fails to install, repair pip first: %s -m ensurepip --upgrade" % sys.executable)
    return False


# --------------------------------------------------------------------------- Main Flow

def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="Plan A environment self-check and repair")
    parser.add_argument("--fix", action="store_true", help="Automatically repair fixable issues")
    parser.add_argument("--prefetch-frida-server", action="store_true", help="Prefetch and push frida-server")
    parser.add_argument("--skip-device", action="store_true", help="Check host environment only without connecting device")
    args = parser.parse_args(argv)

    print("=" * 64)
    print("  Plan A Environment Self-Check%s" % (" (Auto-Repair Mode)" if args.fix else " (Check Only)"))
    print("=" * 64)

    check_python()
    check_pip_health()
    version = check_frida(args.fix)
    adb_path = find_adb()
    check_dirs()
    check_module()
    write_env_local(adb_path)

    if args.skip_device:
        warn("Skipped device checks (--skip-device)")
    elif adb_path and pick_device(args.fix):
        check_root()
        check_packages()
        if args.prefetch_frida_server:
            prefetch_frida_server(version)
        else:
            if version and not sh("shell", "ls /data/local/tmp/frida-server-%s 2>/dev/null" % version, timeout=20):
                note("Device does not have frida-server yet (it will auto-download ~15 MB on first run)")

    print("\n" + "=" * 64)
    if FAILS:
        print("  Failed %d check(s):" % len(FAILS))
        for item in FAILS:
            print("   - %s" % item)
        print("\n  Resolve the items above and re-run this check; proceed once all show [OK].")
        return 1
    if WARNS:
        print("  Passed with %d warning(s):" % len(WARNS))
        for item in WARNS:
            print("   - %s" % item)
    print("  Environment ready. Next step: run a read-only scan to verify your account's offers and subscriptions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
