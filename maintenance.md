# Maintenance

How to check deADBoot every couple of months. It pins nothing, so the risk is drift: a URL moves, a project changes its zip layout, a runner image retires. Most of it is click-and-look. Budget an hour, plus the Pixel 9 Pro section if you're doing a release.

Last checked: not yet

## Before you start

- A Linux box with the repo checked out and Python 3 with PyQt6 and pytest.
- The Pixel 9 Pro (`caiman`), charged above 50%, USB debugging on.
- Optional: a Windows machine for the last section.

## What can go stale

- The runner image in `.github/workflows/build.yml`. Once GitHub retires it, nothing builds.
- Download addresses and file names in `deadboot/downloads.py` and `data/sources.toml`. Fetching platform-tools, scrcpy, Magisk, Shizuku and the store clients fails.
- ROM pages and install steps in `data/roms/` and `data/recipes/`. Buttons open the wrong page, or a recipe follows steps the project dropped.
- Zip layouts that `deadboot/packages.py` knows. Packages stop being recognised.
- Recovery menu names in `deadboot/ops.py`, `deadboot/recipes.py` and `data/recipes/`. The instructions on screen name buttons that aren't there.
- Google's developer verification rules, described in README.md. They can take the adb install route away.
- TV menus and the texts adb prints, in `deadboot/tvguide.py` and `deadboot/tvconnect.py`. The Android TV steps stop matching, or a failed connection looks fine.
- Package lists in `data/debloat-protected.txt` and `data/debloat-common.txt`. Removing something new and important can bootloop a phone.
- Install errors in `deadboot/parsers.py`, and USB vendor IDs and rules packages in `deadboot/usbhelp.py`. Failures show as raw codes, and new phones get no USB access.

## Every couple of months

### 1. CI and builds

1. Open the Actions tab and run the Build workflow by hand on `main`. Linux, both emulators and Windows should be green, and the finished builds are under Artifacts. The release job fails with "no release to attach to". That's expected on a branch, since it only publishes from a tag.

   1.5. The emulator jobs don't hold a release back, so a red one is easy to miss. Look at both here.
2. Run the unit tests locally: `QT_QPA_PLATFORM=offscreen python -m pytest tests --ignore=tests/emulator`. Everything should pass, with a skip or two.

### 2. Download URLs and formats

Check these still resolve and return what `deadboot/downloads.py` expects:

1. Platform-tools zips: `https://dl.google.com/android/repository/platform-tools-latest-linux.zip` and `...-windows.zip`. The zip should still hold a single `platform-tools/` folder with `adb` and `fastboot`.
2. Google's SDK repository XML (`repository2-3.xml`, used by Check for tool updates) still lists a `platform-tools` package with a revision.
3. F-Droid index: `https://f-droid.org/repo/index-v2.json` still has `packages.com.looker.droidify.versions.*.file.sha256`. If F-Droid moves to a new index version, update `fetch_fdroid_apk`.
4. GitHub releases (`data/sources.toml`): Shizuku (RikkaApps/Shizuku), Obtainium (ImranR98/Obtainium), Install With Options (zacharee/InstallWithOptions), Magisk (topjohnwu/Magisk). Check each latest release still has an APK matching its `asset_regex`, and whether any project started publishing a checksum file (deADBoot picks it up automatically if it's named `*.sha256`, `SHA256SUMS` or `checksums.txt`). Obtainium ships F-Droid-flavor APKs in the same release; check their names still contain `fdroid` so `asset_exclude` keeps skipping them, and that `alt_packages` still lists the F-Droid package name (`dev.imranr.obtainium.fdroid` as of this build). The test `test_obtainium_never_picks_fdroid_flavor` uses a copy of the asset names: update it if the naming changes.
5. Windows scrcpy: the latest Genymobile/scrcpy release still has a `scrcpy-win64-*.zip`.
6. python-appimage still publishes `python3.N` releases with `manylinux_2_28_x86_64` (or `manylinux2014`) AppImages, and appimagetool's `continuous` release still has `appimagetool-x86_64.AppImage`.

### 3. ROM profiles and pages

1. For each file in `data/roms/`, open every URL with `<codename>` replaced by `caiman` and make sure it lands on the right device section. Same for Google's factory image and OTA pages (`https://developers.google.com/android/images#caiman`, `.../ota#caiman`).
2. Read each project's current install guide against its profile:
   - GrapheneOS (`https://grapheneos.org/install/cli`): minimum fastboot version, signing method, the `allowed_signers` URL, the expected "Good" line, relock advice.
   - LineageOS wiki: install flow (recovery, sideload, the reboot before add-ons). If Lineage Recovery renames a menu item (Apply update, Apply from ADB, Advanced, Reboot to recovery, Format data), update the wait messages in `data/recipes/` and the prompts in `deadboot/ops.py` (`RECOVERY_HIDDEN_PROMPT`, `SIDELOAD_PROMPT`) and `WAIT_HINTS` in `deadboot/recipes.py`. Also check whether caiman is official and which extra images it lists. For caiman the recovery is `vendor_boot.img` flashed to `vendor_boot`, with `boot.img`, `dtbo.img` and `vendor_kernel_boot.img` as extras. If Lineage starts listing an extra image the shipped recipes have no input for, add an optional `extra_<partition>` input and a `flash` step for it.
   - Google: factory image instructions and `flash-all` usage.
3. Re-test package detection on a current release of each profiled ROM: drop the zip on the Flashing tab and confirm the type and target device are right. Projects change zip layouts quietly. If one changed, add a fixture zip that copies the new layout to `tests/conftest.py` and fix `deadboot/packages.py`.
4. Re-check the shipped recipes in `data/recipes/` against the current LineageOS, GrapheneOS and MindTheGapps steps. If Lineage changes its recovery flow, the recipe changes with it.

### 4. Google developer verification

1. Read `https://support.google.com/android-developer-console/answer/16561738` and Google's developer verification guide.
2. Has it reached the US, or gone global? Is ADB still a supported path for unverified apps? Has Google documented how it detects ADB installs, and does that cover Shizuku-based installers (which may not set the internal from-ADB flag `pm install` uses)?
3. Update the "honest limits" section of README.md if anything changed. If the Shizuku path stops working for unverified apps, say so plainly and point people at the cable install.

### 4.5. Android TV

Menus on TVs move with every Android version. `deadboot/tvguide.py` holds every word the Android TV tab says, and the README section "Installing apps on an Android TV box" repeats the steps. Change both.

1. With an ONN or another Google TV box at hand, follow the README steps from the start and check each menu name. Then connect, install one TV app and one phone app, and press Open it on the TV.
2. Restart the box and press Connect again. If that needs something the tab doesn't mention, add it.
3. Read Android's page on wireless adb (`https://developer.android.com/tools/adb`): which Android version TVs need for pairing, and whether `adb pair` or `adb connect` changed what they print. `deadboot/tvconnect.py` reads those texts, because `adb connect` exits with 0 even when it failed.
4. Check which Fire TV models run Vega OS now, and whether its version still starts with 1. Update the Fire TV text in both places.
5. Check whether ONN has a box with a 64-bit system yet. If so, the "32-bit only" lines need the exception. The check before sending asks the box itself, so that part keeps working.

### 5. Device-side behavior

1. Shizuku: on the emulator or the Pixel, run Start Shizuku and confirm it still finds the starter (`libshizuku.so` in the package's lib folder, or `start.sh`). The emulator job covers this too.
2. Debloat do-not-touch list (`data/debloat-protected.txt`): skim release notes for current Pixel, Samsung and Android versions and add anything new that bootloops or locks you out when removed.

   2.5. Common bloat list (`data/debloat-common.txt`): add new preloads you run into (carrier apps, new silent installers) and drop anything that turned out to matter, like a carrier app a feature depends on. Prefix lines (`com.vendor.*`) are only for vendors where every package is junk. `test_shipped_common_list_never_touches_protected` fails if the list overlaps the do-not-touch list.

   2.6. Shizuku client settings: open Droid-ify and Obtainium and check the Shizuku switch is still where `deadboot/shizukuguide.py` says (`CLIENT_SETTING`). That file is the one place the in-app guide, the recipe step and the README steps take those names from, apart from the README itself.
3. Install failures: compare `INSTALL_FAILED_*` codes in the current AOSP `PackageManager.java` with `INSTALL_FAILURES` in `deadboot/parsers.py`. Add plain sentences for new ones worth decoding.
4. udev: check your distro's rules package name hasn't changed (`android-sdk-platform-tools-common` on Kubuntu, `android-udev-rules` on openSUSE) and update `RULES_PACKAGES` in `deadboot/usbhelp.py`. Add any new phone maker's USB vendor ID to `VENDORS`. If you change the rules file itself, save it and run `udevadm verify` on it (systemd 254 or newer), since udev drops a bad line without telling anyone.
5. Re-test install, push/pull and scrcpy against the Pixel or the emulator.

### 6. Release check on the Pixel 9 Pro

Only run a real unlock or full flash if you're planning one anyway. Otherwise tick "Show me the commands" and read the dry-run output.

1. Read state in the bootloader: unlock status, unlock ability, current slot, `has-slot:init_boot` should be `yes`.
2. Boot an image without flashing (`fastboot boot`), using the stock `boot.img` from the matching factory image. It should come up normally.
3. Magisk round trip on `init_boot`: read build, pick partition (expect `init_boot`), extract from the factory zip for the running build ID, push, patch in Magisk, pull, check passes. Leave the phone booted: 7 and Restore stock image should be lit, and the confirmation for 7 should start with the reboot to the bootloader. Flash only if you want root; otherwise cancel there.
4. Restore stock: dry-run it and confirm it targets `init_boot_<active slot>` with the saved image.
5. Dry-run the GrapheneOS recipe and the factory-image flow and read every command. It should go straight through without waiting for the phone, and the Flashing tab's relock line should say the same thing before and after.

### 7. Windows

1. Confirm the Windows platform-tools and scrcpy downloads, the Google USB Driver page (`https://developer.android.com/studio/run/win-usb`), Google's OEM driver list and Zadig (`https://zadig.akeo.ie/`) still load.
2. If a Windows machine is handy: download the release EXE, check its SHA-256, run it, connect the Pixel, and do one push, one pull and one APK install.
3. With the Pixel in the bootloader and deADBoot open, run `fastboot devices` in a terminal a few times. It should list the phone nearly every time.

### 8. Wrap up

1. Change the "Last checked" date at the top.

## If something is wrong

- **The Linux job fails at the runner itself.** GitHub has probably retired `ubuntu-22.04`. Change `runs-on` in `.github/workflows/build.yml` to the oldest Ubuntu LTS runner still offered, since an AppImage only runs on systems with a glibc at least as new as the one it was built on.
- **The emulator job fails while starting the emulator.** Check which API level `build/latest-api.sh` picked. A brand-new API sometimes isn't ready in the emulator runner for a few weeks. That's the price of not pinning. Wait, or temporarily hardcode the previous level in the workflow and leave yourself a note in `CHANGELOG.md` to remove it.
- **The Android TV job finds no image.** It picks the newest `android-tv` image for `x86`. If the script finds none, Google has moved the TV images to another arch. Run `sdkmanager --list` and look for `android-tv`, then change `android-tv x86` and `arch:` in the `tv` job.
- **The Windows job fails at the smoke test.** Read the printed self-test log. "module not found" or a missing data file means PyInstaller left something out; add it with `--hidden-import` or `--add-data` in `build/windows.ps1`.
- **`test_window_fits_one_ordinary_monitor` fails.** Some new help text or button row is too wide: build help text with `para()` from `deadboot/ui/common.py`, and split long button rows.
- **`fastboot devices` on Windows often misses the phone while deADBoot is open.** The device poller is holding the USB interface too often: raise `FASTBOOT_SLOW_POLLS` in `deadboot/ui/devicemodel.py`.
- **A recipe reboot fails on Windows with a new fastboot error that only means the phone dropped off USB.** Add its wording to `USB_DROPPED` in `deadboot/ops.py`.
- **A button is grey and shouldn't be.** Its tooltip names the modes it needs. They're the second argument of its `self.gate(...)` line in `deadboot/ui/tabs/`. Check which mode the step before it leaves the phone in.

## When you change something

1. Run the unit tests, as in section 1.
2. If you changed a shipped recipe, add the old file's SHA-256 (`git show HEAD:data/recipes/<file> | sha256sum`) to `SHIPPED_BEFORE` in `deadboot/recipes.py`. That is how unedited copies in users' recipes folders get updated; edited copies are never touched.
3. Add an entry to `CHANGELOG.md`, with the version in its heading if it's going out as a build.
4. Publish a build with the steps under Making a release in README.md. The version shown in the app comes from the tag, so there's nothing to bump in the code. The files get attached once the Linux and Windows jobs pass.
