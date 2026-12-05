# -*- coding: utf-8 -*-
"""
Pro Trial Stacking Activation Tool
--------------------------------------------------
1. Environment self-check (Python / adb / frida / device / root / Google One / Play Store / billing module)
2. Auto-fix missing environment items (install frida, push frida-server, write _env.local.bat)
3. Scan all known Google AI Pro free trial SKUs (automatically excluding the 15-month tier)
4. Sort trials by duration (shortest first, longest last)
5. Bundle all valid trials into a single Play Store checkout session so one tap activates them all

Usage:
    python pro_trials.py                    # Environment check + scan + launch checkout
    python pro_trials.py --scan             # Scan only, do not launch checkout
    python pro_trials.py --env              # Run environment self-check and repair only
    python pro_trials.py --serial 127.0.0.1:16448
    python pro_trials.py --list-devices
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path


# ---------------------------------------------------------------------------
# Candidate SKU List
# ---------------------------------------------------------------------------
# The "15-month" Pro trial is known to fail (rejected by Play when launching checkout),
# so exclude it up front. If any SKU resolves to 15 months during scanning, it is filtered out again.
EXCLUDED_MONTHS = 15.0

CANDIDATE_SKUS = [
    "g1.2tb.ai.18months_eft",
    "g1.2tb.ai.12months_eft",
    "g1.2tb.ai.9months_eft",
    "g1.2tb.ai.6months_eft",
    "g1.2tb.ai.4months_eft",
    "g1.2tb.ai.3months_eft",
    "g1.2tb.ai.2months_eft",
    "g1.2tb.ai.1month_eft",
    "g1.2tb.ai.subs_variant",
    "g1.5tb.ai.12months_eft",
    "g1.5tb.ai.6months_eft",
    "g1.30tb.ai.12months_eft",
    "g1.play.2tb.ai",
    "g1.play.2tb.ai.student",
    "g1.play.ai",
    "g1.ai.2tb.12months_eft",
    "g1.ai.5tb.12months_eft",
    "g1.gemini.2tb.12months_eft",
]

HERE = Path(__file__).resolve().parent
LIB_DIR = HERE / "_plan_a_lib"
MODULE_APK = LIB_DIR / "modules" / "module_910.apk"
REQUIRED_FRIDA = "16.5.9"

ADB_CANDIDATES = [
    str(HERE / "platform-tools" / "adb.exe"),
    r"C:\platform-tools\adb.exe",
    r"C:\adb\adb.exe",
    r"D:\platform-tools\adb.exe",
    r"D:\adb\adb.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
    os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
    r"C:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
    r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"D:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe",
]

EMU_PORTS = ("16384", "16416", "16448", "7555", "62001", "21503", "5555")

ADB = ""


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------
def ok(msg):
    print("   [OK] %s" % msg, flush=True)


def warn(msg):
    print("   [!]  %s" % msg, flush=True)


def bad(msg):
    print("   [X]  %s" % msg, flush=True)


def note(msg):
    print("   ... %s" % msg, flush=True)


def head(msg):
    print("\n== %s ==" % msg, flush=True)


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------
def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, p.stdout or "", p.stderr or ""
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as exc:
        return 1, "", str(exc)


def sh(*args, timeout=60):
    return run([ADB] + list(args), timeout=timeout)


# ---------------------------------------------------------------------------
# Environment self-check
# ---------------------------------------------------------------------------
def check_python():
    head("Python")
    ver = "%d.%d.%d" % sys.version_info[:3]
    if sys.version_info < (3, 9):
        bad("Python %s is too old (requires 3.9+): %s" % (ver, sys.executable))
        return False
    ok("Python %s" % ver)
    if "WindowsApps" in sys.executable:
        warn("Using Microsoft Store stub Python; frida may fail to install. Recommend standard local Python installation.")
    return True


def frida_version():
    code, out, _ = run([sys.executable, "-c", "import frida;print(frida.__version__)"], timeout=120)
    if code == 0:
        return out.strip()
    return ""


def check_frida(fix):
    head("frida (Host)")
    ver = frida_version()
    if ver:
        ok("frida %s" % ver)
        if not ver.startswith(REQUIRED_FRIDA):
            warn("Recommended version is %s, current is %s; device frida-server version must match host." % (REQUIRED_FRIDA, ver))
        return True
    bad("frida is not installed")
    if not fix:
        note("Run 00_env_check_and_fix.bat to install automatically")
        return False
    note("Installing frida==%s ..." % REQUIRED_FRIDA)
    code, out, err = run([sys.executable, "-m", "pip", "install",
                          "frida==%s" % REQUIRED_FRIDA, "-q"], timeout=900)
    if code == 0 and frida_version():
        ok("frida installed: %s" % frida_version())
        return True
    bad("Failed to install frida")
    if err:
        note(err.strip().splitlines()[-1] if err.strip() else "")
    note("Run manually: %s -m pip install frida==%s" % (sys.executable, REQUIRED_FRIDA))
    return False


def find_adb():
    global ADB
    head("adb")
    found = ""
    which = shutil.which("adb")
    if which and Path(which).is_file():
        code, _, _ = run([which, "version"], timeout=20)
        if code == 0:
            found = which
    if not found:
        for cand in ADB_CANDIDATES:
            if not cand:
                continue
            p = Path(cand)
            if not p.is_file():
                continue
            code, _, _ = run([str(p), "version"], timeout=20)
            if code == 0:
                found = str(p)
                break
    if not found:
        bad("adb.exe not found")
        note("Extract platform-tools into this directory, or install to one of:")
        note("  %s" % (HERE / "platform-tools" / "adb.exe"))
        note(r"  C:\platform-tools\adb.exe")
        note(r"  %LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
        note("Or start MuMu / LDPlayer to use their bundled adb")
        return ""
    ADB = found
    ok("adb: %s" % found)
    if "MuMu" in found or "Netease" in found:
        warn("Using emulator-bundled adb, which may conflict with built-in daemon ports on some machines; prefer platform-tools if available.")
    run([ADB, "start-server"], timeout=60)
    return found


def list_devices(connect_auto=True):
    if not ADB:
        return []
    if connect_auto:
        for port in EMU_PORTS:
            run([ADB, "connect", "127.0.0.1:%s" % port], timeout=8)
    code, out, _ = run([ADB, "devices"], timeout=20)
    if code != 0:
        return []
    devs = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "\t" not in line:
            continue
        serial, state = line.split("\t", 1)
        if state.strip() == "device":
            devs.append(serial.strip())
    return devs


def device_account(serial):
    """Read the logged-in Google account on the device; return empty string if unavailable."""
    code, out, _ = run([ADB, "-s", serial, "shell",
                        "dumpsys account 2>/dev/null | grep -o 'Account {[^}]*}'"], timeout=25)
    if code == 0 and out.strip():
        m = re.search(r"Account \{name=([^,]+), type=com\.google\}", out)
        if m:
            return m.group(1).strip()
    # Fallback: query GMS accounts database
    code, out, _ = run([ADB, "-s", serial, "shell",
                        "content query --uri content://com.google.android.gms.accounts/accounts "
                        "2>/dev/null"], timeout=25)
    if code == 0 and out.strip():
        m = re.search(r"name=([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+)", out)
        if m:
            return m.group(1).strip()
    return ""


def check_device():
    head("Emulator Device")
    devs = list_devices()
    if not devs:
        bad("No online devices detected")
        note("Please start your emulator first and enable 'ADB Debugging / Local Connection' in emulator settings")
        note("Tried auto-connecting ports: %s" % ", ".join(EMU_PORTS))
        return None

    ok("Online devices: %d" % len(devs))
    rows = []
    for d in devs:
        acct = device_account(d)
        code, boot, _ = run([ADB, "-s", d, "shell", "getprop sys.boot_completed"], timeout=15)
        booted = boot.strip() == "1"
        rows.append({"serial": d, "account": acct, "booted": booted})
        print("     %-22s %s  %s" % (d, "Booted" if booted else "Not booted",
                                     acct or "No Google account signed in"))

    # Use the first booted device with a signed-in Google account.
    good = [r for r in rows if r["booted"] and r["account"]]

    if not good:
        bad("No Google account detected — environment issue")
        note("Please check the following in order:")
        note("  1) A Google account is signed in on the emulator (Settings -> Accounts)")
        note("  2) Google Play Services / Play Store are installed and open properly")
        note("  3) The emulator has internet access (test www.google.com in browser)")
        note("  4) If the emulator just booted, wait 30 seconds for accounts to sync and retry")
        return None

    pick = good[0]
    ok("Account: %s" % pick["account"])
    return pick["serial"]


def check_root(serial):
    head("root Privileges")
    code, out, _ = sh("-s", serial, "shell", "id", timeout=20)
    out = (out or "").strip()
    if "uid=0" in out:
        ok("Root access confirmed")
        return True
    note("Attempting to elevate privileges ...")
    sh("-s", serial, "root", timeout=20)
    code, out, _ = sh("-s", serial, "shell", "id", timeout=20)
    if "uid=0" in (out or ""):
        ok("Root access confirmed")
        return True
    bad("No root privileges")
    note("Enable root in emulator settings (MuMu: Settings -> Other -> Root permissions)")
    return False


def check_packages(serial):
    head("Required Apps")
    ok_all = True
    code, out, _ = sh("-s", serial, "shell", "pm list packages", timeout=40)
    pkgs = out or ""
    for label, pkg in (("Play Store", "com.android.vending"),
                       ("Google One", "com.google.android.apps.subscriptions.red"),
                       ("Google Play Services", "com.google.android.gms")):
        if pkg in pkgs:
            ok("%s installed" % label)
        else:
            bad("%s not installed (%s)" % (label, pkg))
            ok_all = False
    if not ok_all:
        note("Install Play Store + Google One in the emulator and sign in before running")
    return ok_all


def check_module():
    head("Billing Module")
    if MODULE_APK.is_file():
        ok("module_910.apk found (%.0f KB)" % (MODULE_APK.stat().st_size / 1024))
        return True
    bad("Missing _plan_a_lib\\modules\\module_910.apk")
    note("This file is required (Billing 9.1.0); ensure the entire archive is extracted.")
    return False


def write_env_local():
    head("Environment Config")
    p = HERE / "_env.local.bat"
    try:
        p.write_text('@echo off\r\nrem generated by pro_trials.py - do not edit\r\n'
                     'set "ADB_PATH=%s"\r\n' % ADB, encoding="ascii")
        ok("Wrote %s" % p.name)
    except Exception as exc:
        warn("Failed to write _env.local.bat: %s" % exc)


def env_check(fix):
    print("=" * 64)
    print("  Pro Trial Stacking · Environment Check%s" % (" (Auto-Fix)" if fix else ""))
    print("=" * 64)
    py_ok = check_python()
    fr_ok = check_frida(fix)
    adb_ok = find_adb()
    if not adb_ok:
        print("\n[X] Incomplete environment, please resolve adb issue first\n")
        return None
    serial = check_device()
    if not serial:
        print("\n[X] Incomplete environment, please sign into a Google account on the emulator\n")
        return None
    root_ok = check_root(serial)
    pkg_ok = check_packages(serial)
    mod_ok = check_module()
    write_env_local()
    global ADB
    if adb_ok:
        pass
    if not (py_ok and fr_ok and root_ok and pkg_ok and mod_ok):
        print("\n[X] Environment check failed, follow the instructions above and retry\n")
        return None
    print("\n[OK] Environment check passed\n")
    return serial


# ---------------------------------------------------------------------------
# Period -> Months conversion
# ---------------------------------------------------------------------------
_PERIOD_RE = re.compile(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?")


def period_to_months(period):
    if not period:
        return 0.0
    m = _PERIOD_RE.fullmatch(str(period).strip())
    if not m:
        return 0.0
    years = int(m.group(1) or 0)
    months = int(m.group(2) or 0)
    weeks = int(m.group(3) or 0)
    days = int(m.group(4) or 0)
    return years * 12 + months + weeks * 7 / 30.0 + days / 30.0


def months_label(m):
    if m <= 0:
        return "?"
    if abs(m - round(m)) < 0.01:
        n = int(round(m))
        if n % 12 == 0 and n >= 12:
            return "%d months (%d yr)" % (n, n // 12)
        return "%d months" % n
    return "%.1f months" % m


# ---------------------------------------------------------------------------
# Load bridge library
# ---------------------------------------------------------------------------
def load_bridge(serial):
    for p in (str(LIB_DIR), str(HERE)):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import multiline_ultra as M
    except Exception as exc:
        bad("Failed to import billing bridge library: %s" % exc)
        note("Make sure the _plan_a_lib folder is in the same directory as this script")
        raise SystemExit(1)
    try:
        import plan_a_device as device
        device.SERIAL = serial
        device.pick_device = lambda: None
        device.ADB = ADB or device.find_adb()
    except Exception as exc:
        bad("Failed to import device module: %s" % exc)
        raise SystemExit(1)
    return M


# ---------------------------------------------------------------------------
# Scan trials
# ---------------------------------------------------------------------------
def scan_trials(bridge, candidates):
    print("[1/3] Querying %d candidate SKUs ..." % len(candidates))
    try:
        offers = bridge.query(candidates)
    except Exception as exc:
        print("      ❌ Query failed: %s" % exc)
        print("         Cause: Network dropped / Play Store not ready / frida disconnected")
        return None
    print("      Returned %d offers" % len(offers))

    trials, skipped = [], []
    seen = set()
    for row in offers:
        prod = row.get("product")
        token = row.get("token")
        if not prod or not token or prod in seen:
            continue
        phases = row.get("phases")
        if not isinstance(phases, list) or not phases:
            continue
        h = phases[0]
        try:
            micros = int(h.get("micros") or -1)
        except (TypeError, ValueError):
            continue
        if micros != 0:
            continue
        months = period_to_months(h.get("period"))
        if months <= 0:
            continue
        seen.add(prod)
        item = {"product": prod, "offerId": row.get("id") or "(base)",
                "token": token, "period": h.get("period"), "months": months}
        if abs(months - EXCLUDED_MONTHS) < 0.01:
            skipped.append(item)
            continue
        trials.append(item)

    trials.sort(key=lambda x: x["months"])
    if skipped:
        print("      Excluded %d 15-month tier(s) (known to fail at checkout):" % len(skipped))
        for s in skipped:
            print("        - %s" % s["product"])
    return trials


def print_trials(trials):
    if not trials:
        print("      ❌ No available free trials found")
        return
    print("\n[2/3] Available free trials (sorted by duration, longest last):")
    print("      %-3s %-32s %-16s %s" % ("#", "SKU", "Offer", "Duration"))
    print("      " + "-" * 70)
    for i, t in enumerate(trials, 1):
        print("      %-3d %-32s %-16s %s"
              % (i, t["product"], t["offerId"], months_label(t["months"])))
    print("      " + "-" * 70)
    print("      Total %d trial(s): longest %s, shortest %s"
          % (len(trials), months_label(trials[-1]["months"]),
             months_label(trials[0]["months"])))
    print("      Benefits remain active for ~%s (determined by the longest trial, not cumulative)"
          % months_label(trials[-1]["months"]))


def launch_stack(bridge, trials):
    if not trials:
        print("[X] No trials available to activate")
        return False
    items = [{"product": t["product"], "offerToken": t["token"], "keep": False}
             for t in trials]
    print("\n[3/3] Launching Play checkout with %d trial(s) ..." % len(items))
    try:
        bridge.launch({"action": "launch", "stage": "stack-trials", "oldToken": "",
                       "items": items,
                       "expectedProducts": [t["product"] for t in trials]})
    except Exception as exc:
        print("      ❌ Launch failed: %s" % exc)
        print("         Cause: Network dropped / previous order still processing / Play cache issue")
        return False
    print("      ✅ Checkout launched")
    return True


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    global ADB
    ap = argparse.ArgumentParser(description="Pro Trial Stacking Activation")
    ap.add_argument("--serial", default=None)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--env", action="store_true", help="Run environment self-check and repair only")
    ap.add_argument("--fix", action="store_true", help="Automatically install missing dependencies during check")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--skus", default=None)
    args = ap.parse_args()

    if args.list_devices:
        find_adb()
        devs = list_devices()
        if not devs:
            print("No online devices found")
            return 1
        for d in devs:
            print("%-22s %s" % (d, device_account(d) or "No Google account signed in"))
        return 0

    # Use the specified device directly, while still running basic environment checks
    if args.serial:
        if not find_adb():
            return 1
        ADB = ADB or ""
        if args.env:
            return 0 if env_check(args.fix) else 1
        check_python()
        if not frida_version():
            bad("frida is not installed")
            note("Run 00_env_check_and_fix.bat first or pass --fix in --env mode")
            return 1
        if not check_module():
            return 1
        serial = args.serial
        if serial not in list_devices():
            bad("Device %s is offline" % serial)
            run([ADB, "connect", serial], timeout=10)
            if serial not in list_devices():
                return 1
        acct = device_account(serial)
        if not acct:
            bad("No Google account detected on device %s — environment issue" % serial)
            note("Ensure emulator is signed into a Google account, Play Store and Google One are installed, and network works")
            return 1
        ok("Device %s (%s)" % (serial, acct))
    else:
        serial = env_check(args.fix)
        if not serial:
            return 1
        if args.env:
            return 0

    candidates = CANDIDATE_SKUS
    if args.skus:
        candidates = [s.strip() for s in args.skus.split(",") if s.strip()]

    M = load_bridge(serial)
    try:
        with M.FridaBridge() as bridge:
            trials = scan_trials(bridge, candidates)
            if trials is None:
                return 1
            print_trials(trials)
            if args.scan:
                print("\n(--scan mode: checkout will not be launched)")
                return 0
            if not trials:
                return 1
            if not launch_stack(bridge, trials):
                return 1
            print("""
---------------------------------------------------------------
Verify the checkout sheet in your emulator:

  • Title shows "Google AI Pro (5 TB) + N more"
  • Due today MUST be US$0.00
  • Showing "and N more" means collapsed display, not missing items

Once verified:
  1. Tap [Subscribe]
  2. On the final confirmation screen (durations + "Cancel before XX"),
  3. Tap [Subscribe] again
  4. Wait for "Processing" to finish — do NOT disconnect network for these 15 seconds

⚠ Disconnecting during those 15 seconds will void the order and require starting over.
---------------------------------------------------------------""")
            return 0
    except Exception as exc:
        print("\n[X] Runtime error: %s" % exc)
        print("    If this is a frida connection issue, restart Google One in the emulator and try again.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
