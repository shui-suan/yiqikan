<h1 align="center">Yiqikan · 一起看</h1>

<p align="center"><strong>Watch together on Windows. Rewind a scene without taking the whole room back.</strong></p>

<p align="center">
  <a href="https://github.com/shui-suan/yiqikan/releases/tag/v0.13.0"><img src="docs/images/v013-platform.svg" width="634" alt="v0.13.0 preview · Windows 10/11 x64 · GPL-3.0 · TLS 1.3 · Script-free plugins"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-v0.13.0-Win64-Online.zip">↓ Download for Windows x64</a></strong> ·
  <a href="https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-v0.13.0-Win64-Online.zip.sha256">SHA-256</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/TEST18_NEXT.md">What’s new</a> ·
  <a href="README.md">简体中文</a>
</p>

<p align="center">
  <img src="docs/images/v013-cinema.png" width="100%" alt="Three friends react together in the pixel cinema as a train crosses the night sky"><br>
  <sub>Pixel cinema · Three viewers, one perfectly timed reaction. Captured in an earlier Test18 build.</sub>
</p>

**Yiqikan** is a watch-party player for Windows. Each viewer plays their own copy while the room keeps playback in sync. Can't make movie night? Leave timed reactions and questions on a **replay ticket** for a friend to open later.

> **First run**　Extract the entire ZIP, run `Setup.cmd` to choose a player, then open `Yiqikan.exe`. For a quick tour, press Enter to use bundled mpv, play `media/SyncCheck.mkv` and press **H**. The desktop interface is in Chinese.

## Pick a player

| Player | Window | What you can do |
| --- | --- | --- |
| Bundled mpv or local mpv 0.38+ | Embedded video | Play local files, supported links and live streams. Use the pixel cinema, scrolling comments and picture, sound and subtitle presets. |
| VLC | Separate window and companion panel | Sync local files and fine-tune audio delay for Bluetooth headphones. |
| MPC-HC / MPC-BE | Separate window and companion panel | Keep your preferred video renderer and switch audio tracks for local files. |

Change players under **偏好设置 → 播放器** and restart Yiqikan. Selecting a local player skips the mpv download. Start playback from Yiqikan to use the companion panel.

**In a fresh build from this branch**, launch `Yiqikan.exe` to choose an existing player or install bundled mpv with optional yt-dlp. For the published v0.13.0 ZIP above, use `Setup.cmd` first.

- **Queue a season.** Drop a folder to add its videos in episode order. With mpv, paste a share message or a Bilibili BV code, check the link and click **选集…**. Pick up to 200 episodes from supported Bilibili collections or public YouTube playlists.
- **Catch a line.** Press `J` for audio tracks, audio delay and subtitle timing. If text looks garbled, choose **换编码** to change the encoding without editing the original file. Open the flag menu for chapters or use `PageUp` and `PageDown`.
- **Study a scene.** Open brightness for aspect ratio and rotation, or speed for frame stepping and A–B loops. Switch to individual playback first. If the picture turns green or black, try software decoding under player preferences.

[Playback controls](docs/GUIDE.md#播放操作) · [Browser extension](extension/README.md) · [Script for an existing mpv installation](docs/mpv-plugin.md)

## Share a screening or send a replay ticket

| Watching live with friends | Watching at different times |
| --- | --- |
| Hold **Shift** and drag the seek bar to replay a scene privately. Click **回到房间** to catch up. | Press **B** to bookmark or **Shift+B** to mark a highlight. Open **陪看票** in the flag menu to leave a comment at that moment. |
| Different intros? Pick your own local copy. Have a friend pause on a distinctive frame, find it in your copy and align the two under **J → 校准**. | Use the offline **安利票根工坊.html** editor to add a quiz and set a reveal time. Your friend can send their answers and reactions back. |
| Hold **G** together for 2× speed. One release restores normal playback. The moon button sets a sleep timer just for you. | Tickets contain no video. The UI waits to show answers, but the file stores them in plain text. Check the contents before sharing. |

**What should we watch?** Vote for the next film, or pick a route for the whole evening. Add **at least three titles** to one playlist to reveal **今晚怎么排** above it. Pick titles, click **排成路线**, then **出发**. In a room, the host starts the route. Vote at forks and add anonymous picks to mystery stops. **Routes are an initial release.** We're simplifying the steps and improving the layout for narrow panels.

[Route guide](docs/GUIDE.md#放映路线初版) · [Replay tickets](docs/REPLAY_STUDIO.md) · [Connecting a room](docs/GUIDE.md#联机方式)

## Take a seat in the pixel cinema

<p align="center">
  <img src="docs/images/v013-appearance.png" width="31%" alt="Picture & seek bar">
  <img src="docs/images/v013-route.png" width="31%" alt="Screening route">
  <img src="docs/images/v013-wardrobe.png" width="31%" alt="Pixel wardrobe">
</p>

<p align="center"><sub>Picture and seek bar presets, a five-stage screening route and the avatar wardrobe.</sub></p>

Press **H** for the back row. Hold **Q** to point at the screen, then move down to the seats to tease the cat. Rub a friend's head or point at their seat and press **5** to pass the popcorn. Watching solo? Tuanzi the cat keeps you company.

The marketplace includes **28 script-free plugins**. Choose a theme, seek bar, scrolling comments, picture, sound or subtitle preset under **外观**. Try on **seven avatars** under **形象**, including a capybara and a tiny astronaut. Open **像素工坊.html** to crop a local image, pick colors and preview gestures. Import the exported `.yqk.json` file in the marketplace.

[![Turning a local image into an avatar and previewing a head pat in the offline pixel editor](docs/images/v013-studio.png)](docs/AVATAR.md)

[Avatar format](docs/AVATAR.md) · [Marketplace and offline installation](market/README.md) · [Build a plugin](docs/MARKET.md)

## Quick start

1. **Extract and set up.** [Download the Windows 10 / 11 x64 ZIP](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-v0.13.0-Win64-Online.zip) and unpack it into a new writable folder. Run `Setup.cmd`. Only select a local program you trust. WebView2 Runtime is required. Python is included.
2. **Try the same clip.** Both viewers should open `Yiqikan.exe` and play the included silent test clip. For local films, put matching copies with the same name and size in each viewer's `media` folder, or pick a local substitute when prompted.
3. **Invite a friend.** The host chooses **房间 → 创建房间**. The other viewer chooses **加入房间** and pastes the invitation. Connect over a LAN, an existing virtual network, a forwarded port or a standalone server. Update the host or standalone server to use new room features.

**Privacy and connectivity.** Rooms use TLS 1.3. Each device plays its own media. File names appear locally and are hidden from the room by default. Sharing an online source sends its URL to the room. Keep invitations, URLs with private parameters and your working `data` folder private. Native IPv6 connectivity could not be verified on the Windows test machine. Try IPv4 if the connection fails.

<details>
<summary>Verify and extract the ZIP with PowerShell</summary>

Run in an empty folder. After extraction, run Setup.cmd from the new folder.

```powershell
& {
    $zip = 'Yiqikan-v0.13.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '606c903292f668e0073afa544bc785b862547570ec5e5d8e1421b4baafcc60b9') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

</details>

<details>
<summary>Upgrade, offline setup and rollback</summary>

- Keep the old folder. Close both clients before [migrating records](docs/TEST18_NEXT.md#升级与兼容). Keep media and subtitles separately.
- In `tools`, use **备份个人资料.cmd** to back up or restore a profile. Backups are unencrypted and may contain paths and viewing history. **诊断与修复.cmd** starts in read-only mode. Before moving a plugin profile back to v0.12.0, check compatibility with format 5. Uninstall audio, subtitle and picture plugins. Disabling them leaves their records in place.
- [Offline setup](packaging/online/first-run.txt) · [Profile backups](docs/PROFILE_BACKUP.md) · [Diagnostics and downgrade](docs/DOCTOR.md) · [Troubleshooting](docs/GUIDE.md#常见问题)

</details>

| [v0.13.0 · All downloads](https://github.com/shui-suan/yiqikan/releases/tag/v0.13.0) | Checksum | Guide |
| --- | --- | --- |
| [Windows x64 client](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-v0.13.0-Win64-Online.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-v0.13.0-Win64-Online.zip.sha256) | [User guide](docs/GUIDE.md) |
| [Standalone room server](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-Server-Test18.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-Server-Test18.zip.sha256) | [Server operations](docs/SERVER_OPERATIONS.md) |
| [Plugin kit · API 1](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-Plugin-Kit-API1.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | [Plugin format](docs/MARKET.md) |
| [Danmaku Studio](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-Danmaku-Studio.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.13.0/Yiqikan-Danmaku-Studio.zip.sha256) | [Offline import](market/README.md#弹幕工坊) |

[Documentation index (中文)](docs/README.md) · [Build from source](packaging/BUILD.md) · [Contribute](CONTRIBUTING.md) · [Run tests](acceptance/README.md) · [Past releases](https://github.com/shui-suan/yiqikan/releases)

When [reporting a bug](https://github.com/shui-suan/yiqikan/issues/new/choose), include both versions, how you connected and steps to reproduce. Remove personal information. Please report security issues privately through the [security policy](SECURITY.md). Project code is licensed under [GPL-3.0](LICENSE). See [third-party components](packaging/THIRD_PARTY.md) for redistribution details.
