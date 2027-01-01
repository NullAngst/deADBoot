# Changelog

Format: [Better Changelogs](https://github.com/NullAngst/Better_Changelogs)

## 2027.01.01 - v1.9.0 - Root steps that reboot the phone themselves, reasons on grey buttons - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.9.0)

* Fixed the Root steps getting stuck after Pull patched image. Test boot, Flash patched image and Restore stock image only lit up with the phone in the bootloader, and pulling the image needs it booted. They work from the booted phone now and reboot it to the bootloader themselves. The confirmation shows that reboot too.
* Fixed Flash patched image going grey again after a test boot, which ends with the phone booted.
* Fixed Flash patched image accepting an image that was patched for an earlier nightly. Nightlies can share a build ID, and then the old patched image passed the size check. Get stock image now deletes it, so the new one has to be patched first.
* Added the reason to the tooltip of every button that's greyed out because of the phone's mode, like "Needs the phone in the bootloader. It is booted now."
* Added what to do next to the message after Pull patched image.
* Added a hint about the fastboot driver when a phone reaches the bootloader and deADBoot can't see it there. On Windows adb can work fine without that driver, so this is often the first time it's missed.
* Added a check that stops those three steps on a phone connected over Wi-Fi, since the bootloader only talks over USB.
* Fixed a test that could fail at random and leave a release without its files. Nothing in the app was wrong.
* Changed this file, README.md and maintenance.md to the Better Changelogs layout.

Why: Someone rooting a Pixel 6 Pro had a good patched image and a grey step 6, and nothing on the screen said the phone had to be rebooted first.

## 2026.12.26 - Releases get their files

* A release no longer waits for the emulator tests. They depend on an emulator booting and on GitHub and F-Droid answering, and a bad day there left v1.7.0 and v1.8.0 without files even though both builds were fine. The tests still run on every pull request, on main and next to a release build
* The build signs in to GitHub's API with its own token. Without one GitHub allows 60 lookups an hour per address, and its runners share theirs with other people's builds
* When GitHub refuses a lookup because of that limit, deADBoot says so and when to try again. It used to show only "HTTP Error 403"

## 2026.12.26 - v1.8.0 - Android TV - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.8.0)

* New Android TV tab (Ctrl+8) that pushes and installs APKs on an ONN box, a Chromecast, another Android TV or a Fire TV over the network. It has the steps to get each kind ready, connects by IP address or pairing code, waits for you to press Allow on the TV, and opens the app there afterwards
* It checks that an APK fits the device's CPU before sending it. Most streaming boxes run 32-bit apps only, and Android only says no after the whole file went over Wi-Fi
* It tells you when an app has no TV launcher entry, since the TV's home screen won't list it
* An install that takes longer than 45 seconds tells you to look at the device's screen. Play Protect can hold one up there without adb saying anything
* You can install several apps at once, in the Apps tab too. They used to go to adb as parts of one app, and Android refused them
* TVs are marked as TVs in the device panel. Devices on the network get advice that fits when they go offline, instead of being told to replug a cable
* README has a section on getting an ONN, Google TV, Android TV or Fire TV ready
* CI installs and opens apps on an Android TV emulator. That job doesn't hold back a release
* Fixed the test that kept v1.7.0 from getting its files. It failed when Android ended the test's log stream early. Nothing in the app was wrong

## 2026.12.23 - v1.7.0 - Safety and bug fixes - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.7.0)

* A command now goes to the phone you confirmed. With two phones plugged in, if the first one dropped off USB while the confirmation was open, the list moved on to the other one and the command went there. Flashes are refused in that case. Everything else is sent to the confirmed phone's serial
* "Show me the commands" changes nothing in the phone's record. A dry run of a verified ROM used to mark it as installed, and the real relock was then allowed on whatever was really on the phone, which can brick it
* A dry run goes straight through. It used to wait 4 minutes for a reboot that never happened and then stop
* A ROM flash or sideload that stops halfway counts as not relockable. So do an add-on zip and a slot switch on top of a relockable ROM. Before, the last finished flash still counted
* A verification result is dropped if you pick another package while it runs. It used to be shown for the new one
* A paused recipe keeps its own list of verified files. Planning another recipe in between used to replace it
* One flash or recipe per phone at a time. Closing the window during one asks first, since it stops the flash partway
* Sideloads that end with "failed to read command: Success", "No error" or "Undefined error: 0" count as done. LineageOS documents these endings as normal, and deADBoot stopped the recipe there. The log says to check the phone for status 0
* Files written into a recipe get the same device check as files picked as inputs
* OTA zips made for several phones are matched against each of them instead of being blocked for all
* The heimdall confirmation no longer shows the name of whichever phone is selected in the list
* flash-all.bat runs from folders with a space and a bracket in the name, like "caiman-install (1)"
* Pull patched image takes the newest patched file, and never one from before the stock image was pushed. It used to sort by name, and the names end in random letters, so after an update it could pick the image patched for the old build
* A patched image read back from a rooted phone is no longer saved as the stock one. Recipes use the package you gave them, also when the phone is rooted
* The root steps start over when another phone is selected, instead of using the first phone's build and slot
* Images are written under a temporary name first, so a dropped cable or a full disk can't leave half an image to flash later
* The magisk_root recipe step works on phones without A/B slots
* The window no longer freezes for good at random while a command runs in the background. Commands ran through a Qt object that could lock up against the window when it was cleaned up
* A second transfer in the Files tab no longer ends the program
* The program no longer ends when a phone is off USB at the end of a sideload or flash. The flash wasn't recorded either
* Closing the "Recipe waiting" window with the X stops the recipe. It used to wait for good, and Stop didn't reach it
* One mistake in a recipe or ROM profile file no longer keeps deADBoot from starting. The message names the file, and for recipes the line
* An unexpected error is written to the log and deADBoot keeps running
* A program that fails to start (scrcpy, logcat) is reported. Start pressed twice in logcat no longer leaves one running that Stop can't reach
* File names with characters like ü or 日 survive long listings. Those split between two reads came out garbled, and that file's pull failed
* Timeouts count seconds. Every bit of output used to count as 0.2 seconds, so a long file listing could be cut off, and the files after that were left out of a rescue without a word
* One file that can't be written no longer stops the rest of the queue. Clear done during a transfer no longer skips files. Files stay with the phone they were queued for
* Folder listings work on Android 5 and older, and the installed apps list on Android 7 and older. Both came up empty
* Running a debloat list again skips what is already removed instead of failing on it. If the phone doesn't answer, it says so instead of reporting success
* Extracting an .ab file skips entries it can't write, lists them in the log and carries on. It used to stop at the first one. On Windows, names Windows refuses are rewritten. The temporary copy of the backup is deleted also when it fails
* Pull APKs, OBB data and adb tcpip report failures. The recipe editor can turn reinstall off. New recipe no longer replaces an earlier one called New recipe
* The udev rules file from USB help works. Every rule in it had a comment at the end of the line, which udev doesn't allow, so it dropped all of them. On openSUSE the group is adbusers
* A download that breaks off is an error. Updating platform-tools keeps the old copy until the new one is in place, and stops adb first, since Windows can't replace a running program
* The Download cache setting is used. Log retention applies without a restart
* The AppImage no longer hands its own older libraries to the programs it starts. bash, xz and others on newer distros complained or refused to start
* The title bar shows the version of the release. It said 2026.11.12 in every build since then
* Releases are built by running the Build workflow by hand on the release's tag, which attaches the files to that release. Pushing a tag no longer builds or publishes. Pushes to main and pull requests only run the checks. README has the steps under Making a release
* changes.md is now CHANGELOG.md, with each release's version in its heading
* 86 new tests

Why: A review of the whole code base. The worst finds were the wrong phone getting the command, a dry run that allowed a real relock, and the crash on the second file transfer.

## 2026.12.18 - v1.6.0 - UX overhaul - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.6.0)

* New "Do this on the phone" window. It lists what to press while a job waits on the phone, closes by itself when the phone gets there, and has a Stop button. Used for the unlock and relock prompts, sideloads, and recovery reboots. Recipes and the Flashing tab both get it
* Sideload waits for the phone to finish installing and leave sideload mode (up to 15 minutes) before the next step. adb finishes as soon as the phone stops reading, often around 47%, while the phone is still installing
* Reboot to recovery no longer waits for adb to see recovery, since Lineage Recovery keeps adb off on its main menu. Once the phone has gone down, the reboot counts even if recovery never shows up to adb. It still fails if the phone never went down
* A recipe reboot to recovery with the phone invisible (sitting on the recovery main menu) shows numbered instructions for Advanced, Reboot to recovery, and continues on Continue
* Wait windows explain what they are waiting for and how to get there, for example "Apply update, then Apply from ADB" for sideload. A wait for recovery also accepts sideload mode
* Shipped recipes: wait messages rewritten as numbered taps (factory reset and format data, Apply from ADB, the MindTheGapps signature warning, OEM unlocking). GrapheneOS drops the separate waits after unlock and relock, since those steps wait for the phone themselves now
* Unedited copies of the shipped recipes are updated on start, as before
* Recipe editor: the message field is a multi-line box. Step lists show long messages on one line, shortened
* Plan window keeps line breaks in notes and wait messages

Why: After the ROM sideload, a LineageOS recipe sent adb reboot recovery while the phone was still installing, then waited for adb to see recovery. Lineage Recovery keeps adb off on its main menu, so it only went on after ADB was turned on by hand under Advanced. Nothing on screen said so, and the instructions that were there were too short.

## 2026.12.18 - v1.5.0 - Bug fix - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.5.0)

* deADBoot never runs two fastboot commands at once. Device polls skip fastboot while a job is using it, and for 10 seconds after its last fastboot command, so a poll can't land between two steps and grab the phone
* With a phone sitting in fastboot, the poller checks fastboot every 5th poll (about 10 s) instead of every poll, and asks getvar is-userspace once per appearance instead of every 2 seconds. fastboot run outside deADBoot can reach the phone again
* A fastboot phone the poller skipped stays in the device list instead of dropping off and coming back
* Reboot waits up to 30 s for a phone that isn't showing up yet, instead of assuming it is booted and sending adb reboot to a phone in fastboot ("error: device ... not found")
* fastboot reboot that fails because the phone dropped off USB (AdbWriteEndpointSync, semaphore timeout and similar on Windows) counts as done once the phone is seen going down. If the phone never went down, the command is tried once more
* Rebooting into the mode the phone is already in (bootloader to bootloader) waits for the phone to go down before waiting for it to come back. Before, the wait passed at once and the next step found no phone
* 2 s pause after a phone reappears in fastboot, before the next command
* Unlock and relock wait up to 5 minutes for the answer on the phone, checking the lock state every 3 s, then fail with what to do (answer the prompt and Resume, or Abandon). Unlock is skipped when already unlocked and relock when already locked, so Resume after a late answer works
* README notes the one-program-at-a-time fastboot limit on Windows. maintenance.md has a check for it

Why: On Windows a recipe failed at reboot steps with AdbWriteEndpointSync semaphore timeouts and "device not found", ran the steps after flashing unlock before the prompt on the phone could be answered, and fastboot outside deADBoot couldn't see the phone while deADBoot was open. Polls running fastboot every 2 seconds collided with the recipe's own commands and with outside fastboot, since only one process can hold the fastboot USB interface.

## 2026.12.16 - v1.4.0 - Bug fix - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.4.0)

* The recipe editor kept only id, label and kind for each input and dropped everything else on save. A recipe saved from the editor lost `optional = true`, so the empty extra images in the LineageOS recipes blocked the run with "no file chosen". It also dropped a stored hash
* Inputs box now reads and writes a fourth column: `id | label | kind | optional`. Stored hashes are carried over by input id
* Parsing moved to recipes.py (`format_input_line`, `parse_input_lines`) with tests, so the editor no longer does it by hand
* Inputs box is taller, since the LineageOS recipes now have eight inputs

Why: A recipe built from the LineageOS one in the editor refused to run on a Pixel 6 Pro without vendor_kernel_boot.img, an image raven's install page doesn't list. Recipes already saved from the editor keep the lost flags until they are edited again: add `| optional` to each extra image line and save.

## 2026.12.15 - v1.3.0 - Bug fix - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/v1.3.0)

* LineageOS recipes and the Flashing tab now handle A/B phones with no recovery partition (Pixels such as the Pixel 6 Pro raven and Pixel 9 Pro caiman, and many other A/B phones). Lineage ships no recovery.img for these. The recovery is boot.img or vendor_boot.img, and the install page says to flash it, not boot it
* New recipe action install_recovery: boots the image once if the phone has a recovery partition (the old behavior), otherwise flashes it to the active slot and reboots to recovery. A vendor_boot.img goes to vendor_boot, a boot.img or recovery.img to boot. The target comes from the image header, not the filename
* Asks the bootloader for has-slot:recovery, partition-size:recovery and partition-type:recovery to tell whether a recovery partition exists
* An image with no ANDROID! or VNDRBOOT header is refused before anything is written, and recipe precheck refuses it too
* Recipe inputs marked optional can be left empty. Any step that uses an empty optional input is skipped, with a note in the plan and the log
* LineageOS + MindTheGapps and LineageOS for microG gain optional extra images (boot, dtbo, vendor_boot, vendor_kernel_boot, vbmeta), flashed before the recovery, matching "Flashing additional partitions" on Lineage's install pages
* Flashing tab: "Boot recovery image once" is now "Start recovery image". It says up front whether it will boot or flash, using the getvar all already read, and records the flash so relocking is refused afterwards
* Shipped recipe copies in the recipes folder that were never edited are replaced with the new versions on next start. Edited copies are left alone
* The LineageOS profile checklist names all three recovery file types

Why: deADBoot required a recovery image to boot with fastboot boot. On A/B devices without a recovery partition, Lineage provides boot.img or vendor_boot.img instead, and a vendor_boot image can't be started with fastboot boot at all, so the Lineage recipes could not install on a Pixel 6 or newer. See https://wiki.lineageos.org/devices/raven/install/ and https://wiki.lineageos.org/devices/caiman/install/.

## 2026.11.12 - V1.2.0 - Build fix - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/V1.2.0)

* The window-width test measures in characters of real text: it times a sample sentence in the font in use and divides by that. Limits: 300 characters for the window, 250 for any tab
* When it fails, it prints the font in use and every tab's width, so the log shows which tab grew

Why: The new window-width test broke both builds. A pixel limit failed on Windows, where the offscreen platform draws text about 1.5x wider (1456 px there, 930 px on Linux). Switching to Qt's "average character width" then failed on Linux: that number is read from the font file, and the runner's font said 6 px where the same-named font here says 8 px, so a fine 952 px window counted as too wide. Measured on real text across seven fonts from 6.3pt to 14.4pt, the fixed build is at most 176 characters per tab and 255 for the window, and the original bug is at least 367 and 395. The limits sit between the two.

## 2026.11.12 - UX overhaul, bug fixes

* Main window no longer opens across several monitors. Long help lines in the Files, Apps and Backup tabs were not word-wrapped, so the Apps tab alone demanded 2161 px; it now needs under 700 and the whole window under 950. The window opens at 1360x880 or 92% of the screen it starts on, whichever is smaller, centered. A safety net wraps any long label, and a new test fails if any tab grows past 820 px
* Recipes, Install and Debloat button rows split into two rows
* Obtainium: Check status said "not installed" right after installing it. Obtainium's GitHub releases ship F-Droid-flavor APKs (package dev.imranr.obtainium.fdroid) next to the normal ones, and deADBoot picked the F-Droid one. sources.toml gains asset_exclude (Obtainium skips anything named fdroid) and alt_packages (either build counts as installed, so a second copy is never installed next to the first)
* F-Droid Setup tab rebuilt as a guided page: what Shizuku is, that setup needs no Wireless debugging, steps 1 to 3 with a line on what each does, then what to press on the phone in Droid-ify and in Obtainium, how apps get into Shizuku's list (they ask; you never add them in Shizuku), how to install apps in each client, reboots, and the optional cable-free restart with the pairing steps in order
* New buttons: Open Shizuku on the phone, Open the client on the phone
* Get Shizuku with Play present now waits for the Play install to finish (up to five minutes) instead of stopping at "the listing is open". The recipe step does the same instead of asking you to click Continue
* Debloat: Mark common bloat ticks every loaded package on the new data/debloat-common.txt list and never removes anything. Ticked rows sort to the top with their group in a Note column, a counter shows how many are ticked, and Show ticked only filters to them. You add your own entries in debloat-common.txt in the data folder
* Debloat: user-installed packages now show when they are on the common bloat list or in the device's debloat record, since carrier setup installers drop TikTok and games in as user apps. New Type column
* Debloat: ticks were stored only in the table, so changing the vendor filter or the search box cleared them. They are kept separately now
* Debloat: Restore reports which packages could not come back instead of counting them silently as failures
* Flashing: the loose-image partition mapping was rebuilt on every device refresh (every reboot, every Read state), throwing away what you had mapped. It is now filled only when a package is loaded
* Flashing: flash-all, fastboot update and sideload buttons were visible before any package was chosen, and fastboot update and Sideload crashed with no package. They stay hidden until a matching package is loaded
* Flashing: fastboot update refuses a folder (it needs a zip) and points at the loose image table
* Flashing: --disable-verity and --disable-verification are only passed for vbmeta partitions
* Flashing: when a bootloader doesn't answer getvar is-logical, the usual logical partitions (system, vendor, product and friends) are treated as logical if the device has a super partition, so they get flashed from fastbootd
* Flashing: the multi-GB folder a factory image is unpacked into is deleted after flash-all, pass or fail
* Flashing: after sideloading a ROM on an A/B device, the result and the add-on confirmation say to reboot to recovery first so add-ons land on the new slot
* Flashing: heimdall asks for the partition name before opening the file picker
* Root: step 2 reads the partition list over adb when the phone allows it, which skips the reboot to the bootloader and back. Reading a partition as root also checks /dev/block/bootdevice/by-name for older devices
* Zip extraction (factory images, platform-tools, scrcpy) compared paths as strings, which let a "../dest-evil" entry through. It now checks real path containment
* Self-test checks debloat-common.txt is bundled

Why: The window was unusable on a three-monitor desktop; the Shizuku guide left you guessing whether pairing was needed and how a client gets Shizuku access; Obtainium was installed under a package name the status check didn't know; you asked for a common-bloat preset that only marks; and the flashing review turned up the mapping wipe, the no-package crash and the smaller issues above.

## 2026.11.11 - V1.0.0 - CI hardening - Release [here](https://github.com/NullAngst/deADBoot/releases/tag/V1.0.0)

* New build/apt-install.sh retries apt up to five times with growing waits; the Linux job uses it for the Qt runtime libraries
* The emulator job no longer installs any apt packages, since its tests only use QtCore
* build/apt-install.sh added to the shellcheck step

Why: A release run failed in the Linux and emulator jobs because GitHub's runners could not resolve Ubuntu's package mirrors during apt-get. Nothing in deADBoot was at fault, but the emulator job did not need apt at all and the Linux job can ride out a short outage.

## 2026.11.11 - Emulator test hardening

* tests/emulator/run.sh waits until shared storage is usable and adb has answered ten checks in a row before starting, and prints adb devices, the crash log and adbd/storage log lines when a test fails
* Every emulator test now waits for the device to be online first, so one dropped connection can't fail the test after it
* test_push_pull retries once and reports which case it hit: the emulator dropping out (passes, with a note), pull -a failing repeatedly while plain pull works (fails), or pull failing outright (fails)
* More candidate system apps for the remove-and-restore test, which was skipped on the newest image

Why: The first emulator run in Actions lost its adb connection for a moment. A pull exited 1 with no output, the next test got "device offline", and the three tests after that passed. The log could not say whether the new image was still settling or whether pull -a caused it, so the test now tells those apart.

## 2026.11.11 - Build fix

* build/appimage.sh makes the AppDir world-readable (chmod -R a+rX) before packing
* The AppImage icon is now a 256x256 PNG rendered from data/deadboot.svg with the bundled Qt; the SVG .DirIcon is gone
* Desktop entry lists one main category (Utility)

Why: The first AppImage build in Actions failed. mktemp creates the build folder with mode 0700 and the current appimagetool refuses to pack an AppDir other users can't read. It also warned that an SVG .DirIcon will become an error in a future release.

## 2026.11.11 - Initial release

* PyQt6 desktop app wrapping adb, fastboot, heimdall and scrcpy, with one runner that every command goes through: argument lists only, serial always added, live log pane, daily action log kept 30 days, dry-run mode
* Device panel with live adb and fastboot detection, USB hotplug on Linux, per-device details, guidance for unauthorized, no-permissions and offline, wireless debugging pairing, mDNS discovery and tcpip 5555
* Files tab: remote browser, push/pull queue with per-file retry and skip-if-already-there, rescue pulls, timestamp preservation, Windows filename rules with renamed-files.txt
* Apps tab: installed apps, install of single, split and .apks/.xapk bundles with decoded INSTALL_FAILED_* errors and offered fixes (low-target-SDK bypass, downgrade, uninstall-then-install), quick installs of Shizuku, Droid-ify, Obtainium, Install With Options and Magisk with hash checks
* Debloat: disable or remove for user 0, do-not-touch list plus the live launcher and keyboard, per-device record with restore, re-apply, export and import
* F-Droid Setup tab: Shizuku via Play or GitHub, client install, Shizuku start using its own starter, root mode when root is granted
* Backup tab: adb backup builder, .ab extraction (built in, abe for encrypted), rescue sets
* Flashing & Root tab behind an acknowledgement: package detection by contents, device match from package metadata with hard block, bootloader/radio and rollback warnings, SHA-256 plus ssh-keygen, gpg and minisign verification, factory image, fastboot update, recovery sideload with ordered add-ons and loose-image flows, fastbootd split, slots, unlock with code, relock rule, Magisk patched-image round trip with restore stock, heimdall for Samsung
* ROM profiles for Stock, GrapheneOS, LineageOS and Generic as plain TOML
* Recipes: TOML step lists with inputs, prechecks, full plan view, one typed confirmation, stop and resume; editor, duplicate, shipped examples
* Diagnostics tab: filtered live logcat, getprop, getvar all, battery and storage, bug report
* Settings, tool resolution (PATH, settings, fetched platform-tools), version check against Google's repository, udev and Windows driver guidance shown as commands only
* Five themes (normal light, normal dark, verdigris, Kawaii Light, Kawaii Dark) with danger styling in each
* GitHub Actions: unit tests, AppImage on the oldest Ubuntu LTS runner, emulator tests on the newest system image, Windows one-file EXE with a self-test smoke check, release only when all pass

Why: First complete build from the deADBoot build spec. Developer verification wording in the README follows Google's current page (Indonesia, Singapore and Thailand from 2026-09-30, global in 2027) instead of the spec's earlier list.
