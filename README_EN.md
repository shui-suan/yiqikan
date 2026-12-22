# Yiqikan · 一起看

[简体中文](README.md) · [Download for Windows x64](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip.sha256) · [Release notes and upgrade guide](docs/TEST16_RELEASE.md) · [All release files](https://github.com/shui-suan/yiqikan/releases/tag/v0.9.0)

Yiqikan is a Windows video player built on mpv. Watch a film with friends, chat and share a queue. Missed a line? Hold `Shift` and drag the timeline to replay it on your own, then click **回到房间** to catch up with the room.

Each computer plays its own copy or opens the source URL independently. The room synchronizes playback without relaying video. Your personal queue stays on your device.

**v0.9.0 (Test16) is a preview release.** The video and the side panel open in separate windows by default. The interface is in Chinese. The steps below include the button labels you’ll see on screen.

## First run

1. Use Windows 10 or 11 x64 with the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Extract the entire `Win64-Online.zip` download to a new, writable folder. The desktop app includes Python.
2. Run **`Setup.cmd`** once to download and verify mpv and yt-dlp. Then open **`Yiqikan.exe`**. You can launch the executable directly on subsequent runs.
3. Open `media/SyncCheck.mkv` from the panel. Look for color bars and a moving counter. The clip is silent.

For an offline computer, run setup on a connected PC using the same ZIP. Copy only the verified `app/mpv.exe` and `app/yt-dlp.exe` into the offline copy’s `app/` folder. Run `Setup.cmd` there to check both files. Keep the original folder when upgrading and never share a used `data/` directory.

<details>
<summary>Download and verify the desktop app with PowerShell</summary>

Open PowerShell in an empty folder. Both downloads go into the current directory.

```powershell
curl.exe -fL --retry 3 -O https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip
curl.exe -fL --retry 3 -O https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip.sha256
$zip = 'Yiqikan-v0.9.0-Win64-Online.zip'
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw -ErrorAction Stop) -split '\s+')[0]
(Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash -eq $expected
```

Proceed only if both downloads succeed and the last line returns `True`. Extract the ZIP into a new folder. Keep any existing installation intact. Run `Setup.cmd` once before opening `Yiqikan.exe`.

</details>

## Try a watch party on your LAN

Install the same version on both machines and use the bundled test clip first. The desktop client can host a room on its own.

| Who | What to do |
| --- | --- |
| Host | Open the clip. Choose **房间 → 创建房间 → 局域网** (Room → Create room → LAN). Enter a nickname and room name. Send the complete `YQK4-` invitation privately. |
| Guest | Choose **房间 → 加入房间** (Room → Join room), enter a nickname and paste the invitation. |
| Host | Choose **分享到房间 → 一起播放** (Share with room → Play together). Adding a clip to the room queue alone leaves playback unchanged. |
| Guest | Click **加入同看** (Watch together). Ask the host to pause and check that both players stop. |

For a **local film**, put identical copies in each participant’s `media/` folder. The file names and byte sizes must match. Click **重新扫描** (Rescan) if a file is missing. The desktop app hides the original file name by default.

For an **online video**, everyone needs access to the source. Room members receive the **full URL**, including query parameters. Use a public page and keep private tokens out of shared links. Approve an unfamiliar domain only if you trust it.

The [network guide](docs/GUIDE.md#联机方式) also covers virtual networks, TCP forwarding and self-hosting. The [Test16 standalone server](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Server-Test16.zip) ([SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Server-Test16.zip.sha256)) needs Python 3.13+ with TLS 1.3 and TLS-PSK support. The server can read chat and room state. An invitation for a standalone server grants access across that instance. Use a separate instance for each trusted group. [Security and reporting](SECURITY.md#reporting-a-security-issue)

## Using the player

- **Watch independently.** Click **自己看** to play on your own. When replaying the same film, the upper timeline tracks the room and the lower one tracks your position. Hover to see the target time and who a seek will affect. Choose **追赶** to catch up gradually or **回到房间** to jump back into sync.
- **Control playback.** Click to pause, double-click for fullscreen, press `J` for subtitles, `P` for picture-in-picture or `L` to lock the controls. Use `Ctrl+F` to search your personal queue or trash.
- **Add a plugin.** Click the puzzle icon to browse the eight offline plugins bundled with v0.9.0. Pair any of four color themes with either timeline style. The catalog also includes a break reminder and a Bilibili on-screen comment preset. Builds from the current source add a ninth plugin, 荒野血条, with an animated waveform. Preview a seek before installing, then open the plugin's settings to adjust the waves. Plugins use a restricted JSON format and cannot run third-party scripts.

All four themes adapt to light and dark mode. This preview uses example titles and chat messages.

<p align="center">
  <a href="docs/TEST16_RELEASE.md"><img src="docs/images/test16-themes.png" width="720" alt="Night, green, pink and monochrome themes in light and dark mode"></a>
</p>

## Help test or contribute

Reports from separate networks, long sessions, mixed-DPI monitors and cross-window drag and drop are especially helpful. [Open an issue](https://github.com/shui-suan/yiqikan/issues/new/choose) with your versions, connection type and steps. Remove invitations, signed URLs and private paths first.

For a quick local check, use Python 3.13+ in the repository root. The first command checks filename privacy using temporary data. The second validates the plugin catalog. Neither needs a desktop build.

```sh
python -B -X utf8 acceptance/test_privacy.py
python -B -X utf8 tools/build_market.py --check
```

Most detailed guides are in Chinese.

- [Contributing](CONTRIBUTING.md) · [Build instructions](packaging/BUILD.md) · [Tests](tests/README.md) · [Release notes](docs/TEST16_RELEASE.md)
- [mpv script](docs/mpv-plugin.md) · [Chrome and Edge extension](extension/README.md) · [Local bridge](docs/BRIDGE_PROTOCOL.md) · [Room protocol](docs/PROTOCOL.md)
- [Plugin kit](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Plugin-Kit-API1.zip.sha256) · [Plugin API](docs/MARKET.md) · [Examples](market/packages/)
- [Danmaku Studio](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Danmaku-Studio.zip) ([SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Danmaku-Studio.zip.sha256)) is a separate offline editor for on-screen comments. It includes two presets for two-row and large-text layouts. Both also work with v0.8.0.

Yiqikan’s own code is licensed under the [GNU GPL v3.0](LICENSE). See [third-party notices](packaging/THIRD_PARTY.md) for the bundled and downloaded components.
