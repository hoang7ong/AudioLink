# AudioLink privacy policy

Last updated: December 26, 2026

AudioLink sends audio between two of your own PCs on your local network. It has no accounts, ads, analytics or tracking, and there is no AudioLink server. The developer does not receive any of your data.

## What AudioLink accesses

- **PC audio:** the sound from all apps, or only from the apps you choose.
- **Microphone:** only if you choose one. Select **No microphone** to turn it off.

Audio is sent live to the other PC you paired. AudioLink does not record it or save it.

## What is sent on your network

- While it looks for the other PC, AudioLink announces this PC's name and a random ID on your local network. Devices on the same network can see them.
- After pairing, the two PCs exchange audio, their names, the names of the apps you chose, and the names of the microphone and output device.
- Audio is signed so that other devices cannot insert sound into it. **It is not encrypted**, so use AudioLink on a network you trust.

## What is stored on your PC

Settings, the paired PC's name, ID, local IP address and pairing key, and a log file for troubleshooting. The log can contain device names, app names and local IP addresses. It stays on your PC unless you share it yourself.

To remove the pairing, open Settings and choose to forget the paired PC. Uninstalling the Microsoft Store version removes all of these files. For the version from GitHub, delete the folder `%LOCALAPPDATA%\AudioLink` after uninstalling.

## Internet connections

- **Microsoft Store version:** AudioLink itself does not connect to the internet. Microsoft delivers updates.
- **GitHub version:** AudioLink asks GitHub every 6 hours whether a new version is available, and downloads it. You can turn off **Update automatically** in settings; AudioLink then asks only while its window is open, and downloads only when you choose to update. GitHub receives your IP address, as with any website. See the [GitHub privacy statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement).

The window is drawn with Microsoft Edge WebView2, a Windows component covered by the [Microsoft privacy statement](https://privacy.microsoft.com/privacystatement).

## Children

AudioLink does not collect personal information from anyone, including children.

## Changes and contact

Changes to this policy are published on this page. For questions, open an issue at [github.com/hoang7ong/AudioLink/issues](https://github.com/hoang7ong/AudioLink/issues).
