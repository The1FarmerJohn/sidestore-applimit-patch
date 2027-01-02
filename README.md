# SideStore app-limit patch

Removes SideStore's free-account **3-active-app limit** so you can activate and
refresh up to the real ceiling (Apple's 10 App IDs / 7 days — this does **not**
raise that). Works whether SideStore is standalone or bundled inside
LiveContainer. The patch is applied to a released IPA; there is no source build.

See **WRITEUP.md** for exactly what it changes and why.

## What it does, in one line
Forces SideStore's `isAppLimitDisabled` flag to read `true` — the same flag the
hidden "Disable App Limit" toggle sets — by patching one getter in the compiled
binary. `activeAppsLimit` is deliberately left untouched (raising it crashes the
"My Apps" screen).

The patcher locates the getter **by Objective-C selector name**, not by address,
so it keeps working as offsets shift between nightly builds.

## Run it on demand (e.g. your own server)
Requirements: `bash curl unzip zip python3` + `pip install lief capstone`.

```bash
git clone <this repo> sidestore-nolimit && cd sidestore-nolimit
cp config.env.example config.env     # edit if you track a non-default IPA
./build.sh
# -> output/SideStore-nolimit-<timestamp>.ipa
```

The script itself runs on no schedule. Run `./build.sh` whenever you want to update:
it pulls the current upstream IPA, patches it, and writes a new file to `output/`.

Point it at a different upstream by editing `config.env` (standalone SideStore
nightly by default; set it to your LiveContainer+SideStore release, or a direct
URL).

## Automatic releases
`.github/workflows/nightly-release.yml` checks SideStore's nightly every 3 hours.
When its version has no release here yet, it patches the IPA and publishes it as
a release named after that version. If the patch fails, nothing is published.

## Run it on GitHub by hand (optional)
`.github/workflows/build.yml` is **manual only** (`workflow_dispatch`). Open the
Actions tab, pick "Build patched SideStore", click **Run workflow**, download the
IPA from the run's artifacts.

## After building
The output IPA is **unsigned**. Sideload it the usual way (SideStore / iloader /
LiveContainer) with the same Apple ID — it resigns on install, keeps the same
bundle ID + App ID, and preserves your data. Install it over the top; don't
delete the old one.
