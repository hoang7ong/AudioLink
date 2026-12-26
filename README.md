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

1. Run `AudioLink-Setup.exe` on **both PCs**. Installing for all users also opens the Windows firewall for you.
2. Open AudioLink on both PCs and press **Connect** on one of them.
3. Check that both PCs show the same code, then press **Confirm** on the other PC within 30 seconds.

You only pair once.

Closing the window keeps AudioLink running in the system tray. To quit, right-click the tray icon and choose **Exit**.

## Updates

AudioLink updates itself by default. It checks GitHub every 6 hours and installs right after startup, or while the two PCs are not connected, so it does not interrupt a stream. If it is installed for all users, Windows needs your permission, so AudioLink shows a notification instead. You can turn off **Update automatically** in settings and use the **Update available** button.

## Startup

Turn on **Start with Windows** to open AudioLink when you sign in. It starts in the notification area. To see the window as well, turn on **Show window at startup**.

## Set up OBS

1. Set **Settings → Audio → Sample Rate** to 48 kHz.
2. Add an **Application Audio Capture** source and choose AudioLink. You will also hear the audio on the streaming PC.
   To keep it silent there, install [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) (optional), then add **Audio Input Capture** with **CABLE Output** instead.
3. Mute the capture card in the Audio Mixer so the sound isn't doubled.
4. If the sound comes before the picture, see below.

## Match sound and picture

Cameras and capture cards usually reach OBS later than audio. On the **streaming PC**, open Settings in AudioLink:

- **Microphone delay** matches your voice to your lips on camera.
- **App audio delay** matches game audio to the captured game picture.

Changes apply immediately. To find the value, record in OBS while you clap in front of the camera, then count the frames between the sound and the hands meeting. One frame is about 17 ms at 60 fps, or 33 ms at 30 fps.

If the sound comes *after* the picture, keep the delay at 0 and delay the camera instead: right-click it in OBS, **Filters → Video Delay (Async)**.

## Games and anti-cheat

AudioLink uses the standard Windows audio APIs (WASAPI). It does not inject into games, hook them, read their memory or install a driver. VB-Cable is a driver. It is optional and only useful on the streaming PC, so don't install it on the gaming PC.

## Troubleshooting

| Problem | Try this |
|---|---|
| The other PC doesn't show up | Use the same network on both PCs, set it to **Private**, and allow AudioLink through the firewall (UDP 50554 and 50555). You can also enter the other PC's IP in settings. |
| CABLE Input is missing | Extract the VB-Cable zip, run `VBCABLE_Setup_x64.exe` as administrator, then restart the streaming PC. |
| Crackling | On the streaming PC, raise **Anti-crackle buffer** to 4 or 5 ms. |
| You hear yourself twice | In Windows, turn off **Listen to this device** for your microphone. |

## Privacy

No accounts, analytics or servers. Audio stays on your local network. See the [privacy policy](docs/privacy.md).

## Build from source

Requires Windows and Python 3.13.

```
pip install -r tools/requirements.txt
python src/AudioLink.pyw      # run
python tools/build.py         # build Output\AudioLink-Setup.exe
```
