# Google AI Pro Free Trial Stacking

## What This Does

Scans your Google account for all eligible Google AI Pro free trial offers, sorts them by duration (shortest first, longest last), bundles them into a single Google Play checkout session, and activates them together.

**Due Today: US$0.00**

**15-month Pro trial tiers are automatically excluded** — that tier fails when launching the checkout sheet and would cause the entire order to fail if included.

---

## First-Time Setup: Run Environment Self-Check

Double-click **`00_env_check_and_fix.bat`**

It automatically checks and fixes:

```text
1. Python version (requires 3.9+)
2. Whether frida is installed (auto-installs frida==16.5.9 if missing)
3. adb location (auto-downloads platform-tools if not found)
4. Connected emulator device + signed-in Google account
5. Root privileges
6. Play Store / Google One / Google Play Services installation status
7. Billing module module_910.apk presence
```

Proceed once you see **`[OK] Environment check passed`**.

**If it reports "No Google account detected"**, troubleshoot in this order:

```text
1) Verify a Google account is signed in on the emulator (Settings -> Accounts)
2) Verify Play Services / Play Store are installed and open normally
3) Verify the emulator has internet access (open www.google.com in browser)
4) If the emulator just booted, wait 30 seconds for accounts to load and re-run
```

---

## Activate: Run the Main Script

Double-click **`activate_pro_trial_stack.bat`**

The script automatically:

```text
1. Runs an environment self-check
2. Detects the emulator and signed-in Google account (no serial needed)
3. Scans 18 candidate SKUs
4. Filters for free trials + excludes 15-month tiers + sorts by duration
5. Launches the Play checkout sheet with all eligible offers bundled
```

**Then complete these steps manually in the emulator:**

```text
1. Verify the checkout sheet shows "Due today: US$0.00"
2. Tap [Subscribe]
3. On the final confirmation screen (showing durations + "Cancel before XX"),
4. Tap [Subscribe] a second time
5. Wait for "Processing" to finish — do NOT disconnect the network during these 15 seconds
```

To inspect available trials without opening checkout, double-click **`scan_only_no_checkout.bat`**.

---

## Verified Test Result (2026-12-04, US Account)

```text
g1.play.2tb.ai.student   Expires 2027-12-04   12 months
g1.2tb.ai.6months_eft    Expires 2027-06-04    6 months
g1.2tb.ai.4months_eft    Expires 2027-04-04    4 months
g1.play.2tb.ai           Expires 2027-03-04    3 months
g1.2tb.ai.2months_eft    Expires 2027-02-04    2 months
────────────────────────────────────────────────────────
Charged today            US$0.00
Google One current plan  Google AI Pro (5 TB)
Storage quota            5 TB (up from 15 GB)
```

---

## How It Works

Google Play's `BillingFlowParams.setProductDetailsParamsList()` accepts **multiple** `ProductDetailsParams` entries in a single flow.

Passing multiple free-trial SKUs together causes Play Store to accept all of them at a $0.00 total, activating multiple trial entitlements simultaneously.

```python
items = [
    {"product": "g1.2tb.ai.2months_eft",  "offerToken": T1, "keep": False},
    {"product": "g1.play.2tb.ai",         "offerToken": T2, "keep": False},
    {"product": "g1.2tb.ai.4months_eft",  "offerToken": T3, "keep": False},
    {"product": "g1.2tb.ai.6months_eft",  "offerToken": T4, "keep": False},
    {"product": "g1.play.2tb.ai.student", "offerToken": T5, "keep": False},
]
bridge.launch({"action": "launch", "items": items, ...})
```

### Trial Offer Selection Rule

Free trial offers contain **two pricing phases** (free trial period + recurring paid period), not one:

```python
phases = row.get("phases")
if phases and int(phases[0].get("micros") or -1) == 0:
    # phases[0] is the free trial phase; phases[1] is the recurring $19.99 phase
    picked.append(...)
```

Checking `len(phases) == 1` will filter out every valid free trial.

---

## Troubleshooting & Common Pitfalls

| Symptom | Cause | Solution |
|---|---|---|
| "No Google account detected" | Not signed in / missing Play Services / no network | Check account sign-in, Play Services, and internet |
| Checkout shows "and N more" | Normal UI behavior (only expands first 3 items) | Safe to ignore; all items are already included |
| Tapping Subscribe prompts Subscribe again | Final confirmation screen | Tap Subscribe again |
| "Processing" -> "No internet connection" | **Network dropped during transaction; order voided** | Re-run and ensure stable connection for 15 seconds |
| "Something went wrong on our end" | Leftover dialog from a previously failed attempt | Press Back to dismiss and retry |
| Subscriptions page shows "Cancel before XX" | Displays the cancellation deadline of the **shortest** trial | Normal behavior |
| Google One home still shows "15 GB total" | Local app cache | Force-stop Google One, clear `StorageDetailsCache`, and reopen |

---

## Managing Subscriptions Afterward

Each stacked trial **renews independently** on its own expiration date. Example:

```text
2027-02-04  g1.2tb.ai.2months_eft     ->  bills $19.99/mo
2027-03-04  g1.play.2tb.ai            ->  bills $19.99/mo
2027-04-04  g1.2tb.ai.4months_eft     ->  bills $19.99/mo
2027-06-04  g1.2tb.ai.6months_eft     ->  bills $19.99/mo
2027-12-04  g1.play.2tb.ai.student    ->  bills $19.99/mo
```

To avoid future charges, open `Play Store -> Payments & subscriptions -> Subscriptions` and cancel each subscription individually before its renewal date.

**Canceling a subscription does NOT immediately revoke benefits** — access remains active until that specific trial's expiration date.

---

## Prerequisites

```text
Windows + Python 3.9+
Android emulator (MuMu / LDPlayer / BlueStacks) with ROOT enabled
Google account signed in on the emulator
Play Store + Google One installed on the emulator
Stable internet access to Google (especially during the 15-second checkout confirmation)
Account must NOT have any active Google One subscription
```

---

## Directory Structure

```text
Pro/
  00_env_check_and_fix.bat       Run this first
  activate_pro_trial_stack.bat   Main launcher
  scan_only_no_checkout.bat      Scan eligible trials only
  one_click_install_env.bat      Standalone environment installer (entry point for setup_env.py)
  pro_trials.py                  Core trial scanner/stacker + environment check
  setup_env.py                   Automated adb / frida installer
  README.md                      Documentation
  _plan_a_lib/                   Frida billing bridge library (do not modify)
    multiline_ultra.py
    plan_a_device.py
    plan_a_envcheck.py
    modules/module_910.apk       Billing 9.1.0 library (required)
```

---

## Verified Trial SKU List

```text
g1.2tb.ai.18months_eft      18 months
g1.2tb.ai.12months_eft      12 months
g1.2tb.ai.9months_eft        9 months
g1.2tb.ai.6months_eft        6 months
g1.2tb.ai.4months_eft        4 months
g1.2tb.ai.3months_eft        3 months
g1.2tb.ai.2months_eft        2 months
g1.2tb.ai.1month_eft         1 month
g1.2tb.ai.subs_variant      12 months
g1.play.2tb.ai               3 months
g1.play.2tb.ai.student      12 months
g1.5tb.ai.12months_eft      12 months
g1.5tb.ai.6months_eft        6 months
g1.30tb.ai.12months_eft     12 months
```

**Excluded: 15-month tier** (`g1.2tb.ai.15months_eft`) — launching checkout for this tier fails.

Available combinations vary per account — offers already redeemed on an account will not be returned and are skipped automatically.
