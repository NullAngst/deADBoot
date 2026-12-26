"""Every word deADBoot says about getting an Android TV ready, connecting to it and installing on it.

Menu names move between Android versions. This file and the README section are the two places that carry them
(maintenance.md covers the check).
"""

INTRO = (
    "Installs APKs on an ONN box, a Chromecast with Google TV, an Android TV or a Fire TV over your network. No "
    "cable needed. You turn on debugging on the TV once, connect, and push the APK from here.")

GOOGLE_TV = (
    "<ol>"
    "<li>On the TV, open Settings (the gear, top right), then System, then About.</li>"
    "<li>Go down to Android TV OS build and press the center button seven times, until it says you are a "
    "developer.</li>"
    "<li>Go back to System and open Developer options at the bottom.</li>"
    "<li>Turn on USB debugging. Despite the name, on many boxes this is what opens adb on the network.</li>"
    "<li>Turn on Wireless debugging if it's there. Tick Always allow on this network and pick Allow, but only "
    "on your own network.</li>"
    "<li>Note the IP address. It's on the Wireless debugging screen, or under Settings, Network &amp; Internet, "
    "your network.</li></ol>")

OLDER_TV = (
    "<ol>"
    "<li>On the TV, open Settings, then Device Preferences, then About.</li>"
    "<li>Go down to Build and press the center button seven times, until it says you are a developer.</li>"
    "<li>Go back to Device Preferences and open Developer options.</li>"
    "<li>Turn on USB debugging. If there's also Network debugging or ADB debugging, turn that on too.</li>"
    "<li>Note the IP address under Settings, Network &amp; Internet, your network.</li></ol>"
    "These take a plain connection on port 5555. Skip the pairing row.")

FIRE_TV = (
    "<b>Newer Fire TV sticks can't run Android apps at all.</b> The Fire TV Stick 4K Select and the 2026 Fire TV "
    "Stick HD run Vega OS. Check first: Settings, My Fire TV, About. If the software version starts with 1, it's "
    "Vega OS, and no tool can put an APK on it."
    "<ol>"
    "<li>On the TV, open Settings, then My Fire TV (called Device on some).</li>"
    "<li>Open Developer Options. If it isn't there, open About, highlight the device's name and press the center "
    "button seven times.</li>"
    "<li>Turn on ADB Debugging.</li>"
    "<li>Note the IP address under My Fire TV, About, Network.</li></ol>"
    "Fire TVs take a plain connection on port 5555. Skip the pairing row.")

KINDS = (
    ("ONN, Chromecast and other Google TV", GOOGLE_TV),
    ("Android TV with Device Preferences in its settings", OLDER_TV),
    ("Fire TV", FIRE_TV),
)

CONNECT_HELP = (
    "Type the IP address and press Connect. The first time, the TV asks <b>Allow USB debugging?</b> Tick Always "
    "allow from this computer with the remote and pick Allow. deADBoot waits for that.")

PAIR_HELP = (
    "<b>If it says connection refused,</b> the TV wants pairing first, once per computer. On the TV open Wireless "
    "debugging, Pair device with pairing code, and leave that screen up. Type its address (with the port) and its "
    "6-digit code here, then press Pair. deADBoot connects by itself afterwards.")

INSTALL_HELP = (
    "Add APKs or .apks / .xapk bundles, or drop them on this tab. Several apps at once is fine. Updates keep "
    "their data. To see, remove or disable what's on the TV, use the Apps tab with the TV selected.")

TROUBLE = (
    "<b>The install never finishes, or Package verification rejected the app.</b> That's Play Protect. Look at the "
    "TV: pick Install anyway if it offers that. If it only says Got it, open the Play Store's settings on the TV, "
    "turn off Scan apps with Play Protect, install, then turn it back on."
    "<br><br><b>Wrong download for this device.</b> Most streaming boxes run 32-bit apps only, the ONN 4K, 4K Pro and "
    "stick included. Get the armeabi-v7a or universal APK, not arm64-v8a. deADBoot checks before it sends."
    "<br><br><b>Installed, but not on the home screen.</b> The app was made for phones and has no TV entry. Press "
    "Open it on the TV here, or on the TV go to Settings, Apps, See all apps."
    "<br><br><b>It worked yesterday.</b> The TV was asleep, got a new IP address, or restarted. Some boxes switch "
    "Wireless debugging off at every restart and pick a new port. Turn it back on and connect again. You don't "
    "have to pair again."
    "<br><br><b>Nothing answers.</b> The TV and this computer have to be on the same network. Guest Wi-Fi usually "
    "keeps devices apart.")

AFTERWARDS = (
    "<b>When you're done,</b> turn USB debugging and Wireless debugging off on the TV. While they're on, anyone on "
    "your network can knock, and one wrong press of Allow lets them in. NEVER forward port 5555 on your router.")

# ---------------------------------------------------------------- while connecting

CONNECTED = "Connected. The TV is selected in the device list."
ALLOW = ("Look at the TV: it's asking Allow USB debugging? Tick Always allow from this computer with the remote, then "
         "pick Allow. Waiting...")
PAIRED = "Paired. Connecting..."
STOPPED = "Stopped."
NOT_ALLOWED = ("The TV was reached, but nobody pressed Allow on it. Wake the TV and press Connect again. If no "
               "question shows up, open Developer options on the TV, Revoke USB debugging authorizations, and try "
               "again.")
DROPPED = ("The TV answered and then went quiet. Wake it up and press Connect again. If that doesn't help, turn "
           "debugging off and on again on the TV.")
REFUSED = ("{target} is reachable, but it refused the connection. Either USB debugging is still off on the TV, or it "
           "only takes Wireless debugging. In that case turn that on and pair below. If it's already paired, type "
           "the address with the port from the TV's Wireless debugging screen.")
NO_ANSWER = ("Nothing answered at {host}. Check the IP address on the TV, that the TV is awake, and that it's on the "
             "same network as this computer. Guest Wi-Fi usually keeps devices apart.")
NO_SUCH_NAME = "There is no {host} on this network. Use the IP address from the TV instead."
NOT_PAIRED = ("{target} didn't take the connection. If that port is from the Wireless debugging screen, pair below "
              "first. The port also changes whenever Wireless debugging is switched on, so check it again.\n\n"
              "adb said: {said}")

# ---------------------------------------------------------------- while pairing

PAIR_NEEDS_PORT = ("The pairing address needs its port, like 192.168.1.60:37811. Both are on the TV, on the Pair device "
                   "with pairing code screen.")
PAIR_NEEDS_CODE = "The pairing code is the 6 digits on the TV's Pair device with pairing code screen."
PAIR_FAILED = ("Pairing didn't work. The code and port change every time that screen opens, so check both again and "
               "leave the screen up on the TV. Pairing uses its own port, not the one on the main Wireless "
               "debugging screen.\n\nadb said: {said}")
PAIRED_NOT_CONNECTED = ("Paired, but this computer couldn't find the TV's connection port by itself. Go back one screen "
                        "on the TV to Wireless debugging, type the IP address and port it shows into the first row "
                        "and press Connect.")
ADB_TOO_OLD = ("This adb is too old to pair. Open Settings here and press Fetch / update platform-tools, then try "
               "again.")
NONE_FOUND = ("Nothing announced itself. That's normal for a TV that only has USB debugging, and some routers block "
              "these announcements. Type the IP address instead.")

# ---------------------------------------------------------------- while installing

STILL_INSTALLING = ("Still installing. A big app over Wi-Fi takes a few minutes. But look at the device's screen too: "
                    "Play Protect can hold an install up there, and adb doesn't say so.")
NOT_A_TV = "This device doesn't look like a TV. If you meant the TV, cancel and pick it in the device list."
IN_TV_LAUNCHER = "It's in the TV's app list."
NOT_IN_TV_LAUNCHER = ("It was made for phones, so the TV's home screen won't list it. Press Open it on the TV, or go to "
                      "Settings, Apps, See all apps on the TV. Parts of it may need a mouse.")
