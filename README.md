<img src="docs/logo.png" width="72" alt="">

# AudioLink

Send game audio and your microphone from a gaming PC to a streaming PC over your local network, ready for OBS.

[**Download the latest version**](../../releases/latest) · [Hướng dẫn tiếng Việt](docs/huong-dan.md)

<img src="docs/screenshot.png" width="640" alt="AudioLink connected to a streaming PC">

## Features

- Uncompressed 48 kHz stereo audio over LAN
- Send all audio, or only the apps you pick (for example, without Discord)
- Finds the other PC automatically and pairs with a 6-digit code
- Reconnects on its own and can start with Windows
- English, Tiếng Việt, 简体中文, 日本語

## Install

1. On the **streaming PC**, install [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) and restart.
2. Run `AudioLink-Setup.exe` on **both PCs**. Installing for all users also opens the Windows firewall for you.
3. Open AudioLink on both PCs and press **Connect** on one of them.
4. Check that both PCs show the same code, then press **Confirm** on the other PC within 30 seconds.

You only pair once.

Closing the window keeps AudioLink running in the system tray. To quit, right-click the tray icon and choose **Exit**.

## Updates

When the window is open, AudioLink checks for a new version. Press **Update available** to install it, or keep the version you have. It never checks or notifies you while it is hidden in the tray.

## Set up OBS

1. Set **Settings → Audio → Sample Rate** to 48 kHz.
2. Add an **Audio Input Capture** source and choose **CABLE Output**.
3. Mute the capture card in the Audio Mixer so the sound isn't doubled.
4. If audio and video don't line up, adjust **Sync Offset** for CABLE Output.

## Games and anti-cheat

AudioLink uses the standard Windows audio APIs (WASAPI). It does not inject into games, hook them, read their memory or install a driver. VB-Cable is a driver, but it is only needed on the streaming PC, so don't install it on the gaming PC.

## Troubleshooting

| Problem | Try this |
|---|---|
| The other PC doesn't show up | Use the same network on both PCs, set it to **Private**, and allow AudioLink through the firewall (UDP 50554 and 50555). You can also enter the other PC's IP in settings. |
| CABLE Input is missing | Extract the VB-Cable zip, run `VBCABLE_Setup_x64.exe` as administrator, then restart the streaming PC. |
| Crackling | On the streaming PC, raise **Anti-crackle buffer** to 4 or 5 ms. |
| You hear yourself twice | In Windows, turn off **Listen to this device** for your microphone. |

## Build from source

Requires Windows and Python 3.13.

```
pip install -r tools/requirements.txt
python src/AudioLink.pyw      # run
python tools/build.py         # build Output\AudioLink-Setup.exe
```
