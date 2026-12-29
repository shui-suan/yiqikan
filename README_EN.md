<h1 align="center">Yiqikan · 一起看</h1>

<p align="center"><strong>Watch in sync on Windows. Rewind on your own. Take turns picking the next film.</strong></p>

<p align="center">
  <a href="https://github.com/shui-suan/yiqikan/releases/tag/v0.16.1"><img src="docs/images/v0161-platform.svg" width="634" alt="v0.16.1 preview · Windows 10/11 x64 · GPL-3.0 · TLS 1.3 · Script-free plugins"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip">↓ Download for Windows x64</a></strong> ·
  <a href="https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip.sha256">SHA-256</a> ·
  <a href="#quick-start">Quick&nbsp;start</a> ·
  <a href="docs/TEST18_0161.md">What’s new</a> ·
  <a href="README.md">简体中文</a>
</p>

<p align="center">
  <img src="docs/images/v015-spotlight.png" width="100%" alt="Two friends shine lights on different posters. One draws a blue heart over the night train."><br>
  <sub>Spotlight · Aim at a poster to vote or drag to draw. The posters here use frames from local test clips.</sub>
</p>

**Yiqikan** is a watch-party player for Windows with a Chinese interface. Each viewer plays their own copy while the room keeps playback in sync. Missed a line? Hold **Shift** and drag the seek bar to rewind privately. Click **回到房间** to catch up with friends.

> **v0.16.1**　The [end card](docs/GUIDE.md#放完以后) gives you four seconds before autoplay or three before the video window folds away. Press Esc to hold the last frame. If playback stalls, press J and open **声音** to switch the mpv audio output.
>
> **First run**　Extract the entire ZIP and open `Yiqikan.exe`. Choose **下载内置播放器** to download mpv or **选择已有播放器…** to use an existing player. Try the included clip, `media/SyncCheck.mkv`.
>
> **Upgrading**　On v0.14.0 through v0.16.0, choose **下载并重启** when notified. On v0.13.0 or earlier, [migrate manually once](docs/TEST18_014.md#升级与兼容).

## Pick the next film or plan an evening

**Movie Relay (观影接龙).** The host starts a round below the member list. Unplayed films become a hand of cards. Take turns playing one card each to build a queue after the current film. Playback continues and the other titles keep their places.

**Afterglow (散场短评).** When the credits roll, pick a mood and leave a one-line review. The cards stay face down until everyone has responded or the host flips them. Choose **复制成散场纪念** to copy just the moods and comments.

<p align="center">
  <a href="docs/GUIDE.md#观影接龙"><img src="docs/images/v016-relay.png" width="49%" alt="Two friends have played a card each. A pixel astronaut marks the next turn."></a>
  <a href="docs/GUIDE.md#散场短评"><img src="docs/images/v016-afterglow.png" width="49%" alt="Revealed cards show one viewer piecing together a clue and the other laughing at the cat."></a>
</p>

**Spotlight (打光选片)** gives everyone 10 seconds to shine a light on a poster. Add at least two other films to the room playlist. The host can start a round below the member list while playback is paused or schedule one for the end of the film. Click a friend’s avatar to invite them over. Only they can change their vote. When everyone agrees, the beams merge. If votes split, a 1.8-second draw picks a winner, with odds proportional to votes.

Say you’re on episode 1 and the room wants to skip ahead to 4. With autoplay on, playback goes **1 → 4 → 2 → 3 → 5**. The playlist stays in order and episode 4 plays once.

**Tonight’s Line (今晚专线)** turns a room playlist with at least two unwatched titles into a transit map. The host can add a mystery stop or an intermission, then click **发车** to share the line. When a film ends, click a station to vote, drag to draw, or right-click to ping a friend. Your solo playlist keeps its usual order.

[![A friend’s cat avatar waits at the upper station while the lower line leads to a lighthouse film.](docs/images/v015-metro.png)](docs/GUIDE.md#今晚专线)

Use a custom avatar in the mpv pixel cinema and it follows you into Spotlight and Tonight’s Line. With the cinema off or an external player selected, the main view uses built-in characters.

Both modes can display public Bilibili and YouTube covers. With mpv, a local video frame can double as a poster. That frame stays on your device. Titles stand in for missing artwork.

[Spotlight](docs/GUIDE.md#打光选片) · [Tonight’s Line](docs/GUIDE.md#今晚专线) · [Room setup](docs/GUIDE.md#联机方式) · [Release notes](docs/TEST18_0161.md)

## Pick a player

| Player | Window | What you can do |
| --- | --- | --- |
| Bundled mpv or local mpv 0.38+ | Embedded video | Play local files, links, live streams and private libraries. Use dual subtitles, the pixel cinema and audiovisual presets. |
| VLC | Separate window and companion panel | Sync local files, switch embedded subtitles and adjust audio and subtitle timing independently. |
| MPC-HC / MPC-BE | Separate window and companion panel | Switch audio tracks and embedded subtitles on the panel. A separate player profile means personal filters and shortcuts may differ. |

Select a player under **偏好设置 → 播放器** and restart Yiqikan. Choosing an existing player skips the mpv download. For external players, open the film from Yiqikan and use shortcuts in the companion panel.

- **Continue a series.** While watching a local file on your own, press `N` to play the next episode detected in the same folder. All four players support this. Drop a folder or a local `.m3u` or `.m3u8` playlist to queue a whole season.
- **Pick episodes.** With mpv, paste a share message or a Bilibili BV code, check the link and click **选集…**. Select up to 200 episodes from supported Bilibili collections or public YouTube playlists.
- **Study a scene.** With mpv, press `S` to copy the video frame or `Shift+S` to save a PNG without subtitles, scrolling comments or controls. Switch to individual playback and open the speed menu for frame stepping and A–B loops.

<p align="center">
  <img src="docs/images/v015-subtitles.png" width="49%" alt="Japanese subtitles above the picture and Chinese subtitles below">
  <img src="docs/images/v015-audio.png" width="49%" alt="Audio menu showing local filenames for a dub and director commentary, with night listening on">
</p>

**Fine-tune mpv.** Open the brightness menu to adjust contrast, saturation, gamma, cropping and zoom. Yiqikan remembers audio delay and both subtitle selections for each film.

**Press `J` with mpv.** Under **字幕**, choose **放上方** for the second subtitle track. Turn off scrolling comments first, as they share that track. **换编码** fixes garbled text without editing the original. Under **声音**, load external audio and tell tracks apart by filename. Turn on **夜里小声看** to soften sudden loud sounds.

[Playback controls](docs/GUIDE.md#播放操作) · [Browser extension](extension/README.md) · [Script for an existing mpv installation](docs/mpv-plugin.md)

## Find a room and connect your library

**Build a playlist from chat.** With mpv, paste up to 50 public video links or Bilibili BV codes. Pick which ones to add to your own playlist or the room. The preview removes duplicates, keeps separate parts and preserves supported start times. The Chrome and Edge extension can also collect videos from multiple tabs in the current window.

<p align="center">
  <img src="docs/images/v016-links.png" width="36%" alt="Two of four pasted links selected, with part numbers, start times and a short link">
  <img src="docs/images/v016-library.png" width="36%" alt="A private library filtered by keyword, sorted by name and ready to queue multiple episodes">
</p>

**Nearby rooms** are opt-in. On a LAN or virtual network the host can enable **允许在附近找到这间房**. People on the network can see the room name, host nickname, version, IPv4 address and port. Under **加入房间**, click **查找附近房间**, select a room and enter the 22-character code shared privately by the host. Paste a full invitation if the network blocks multicast.

**WebDAV / AList.** With mpv, open **私有片库** in the add-video panel and sign in through the native dialog. Prefer HTTPS. Save a site without storing your username or password, filter and sort a folder, then select across pages. Matching subtitles are detected alongside videos and in `Subs` and `Subtitles` folders. The room receives a placeholder and playback state. Friends match it to a copy in their own library or on disk. Credentials and paths stay local. Enable server-side proxying for AList and make sure the server supports range requests.

[Nearby rooms and private libraries](docs/GUIDE.md#附近房间与私有片库)

## Watch together or leave a replay ticket

- **Same time.** Different intros? Pause on the same shot and align your copies under `J` → **校准**. Hold `G` together for 2× playback. One release restores normal speed. The moon button sets a personal sleep timer.
- **Different schedules.** Press `B` to bookmark or `Shift+B` to mark a highlight. Choose **导出陪看票** in the flag menu to share those markers. Notes are off by default. In **安利票根工坊.html**, shift every timestamp together, add a quiz or turn a friend’s reply into a side-by-side keepsake. Tickets contain no video. Check the plain-text comments and answers before sharing.
- **Pixel cinema.** With mpv, press `H` for a back-row seat. Hold `Q` to point at the screen, then move down to tease the cat. Rub a friend’s head or point at their seat and press `5` to pass popcorn. Watching solo? Tuanzi the cat keeps you company.

Use the puzzle icon to install a player or video resolver, or connect a browser. Explore **28 script-free plugins**, including **seven avatars** and presets for picture, sound and subtitles. Review permissions and click **允许并使用**. Make your own character in **像素工坊.html** from a local picture, recolor a frame, action or entire sprite sheet, then import the exported `.yqk.json` file in the marketplace.

[Replay tickets](docs/REPLAY_STUDIO.md) · [Avatar format](docs/AVATAR.md) · [Marketplace](market/README.md) · [Components](docs/GUIDE.md#管理组件) · [Build a plugin](docs/MARKET.md)

## Quick start

1. **Extract and set up.** [Download the Windows 10 / 11 x64 ZIP](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip) and unpack it into a new writable folder. Open `Yiqikan.exe` and choose a trusted local player or download mpv. Leave yt-dlp selected if you plan to open video pages. WebView2 Runtime is required. Python is included.
2. **Try the same clip.** Both viewers should play the included silent test clip, `media/SyncCheck.mkv`. For local films, put matching copies with the same name and size in each viewer's `media` folder, or pick a local substitute when prompted.
3. **Invite a friend.** The host chooses **房间 → 创建房间**. The other viewer chooses **加入房间** and pastes the invitation. Connect over a LAN, an existing virtual network, a forwarded port or a standalone server. Update the host or standalone server to use new room features.

**Privacy and connectivity.** Rooms use TLS 1.3. Each device plays its own media. File names appear locally and are hidden from the room by default. Sharing an online source sends its URL to the room. Keep invitations, URLs with private parameters and your working `data` folder private. Native IPv6 connectivity could not be verified on the Windows test machine. Try IPv4 if the connection fails.

<details>
<summary>Verify and extract the ZIP with PowerShell</summary>

Run in an empty folder. After extraction, run `Yiqikan.exe` from the new folder.

```powershell
& {
    $zip = 'Yiqikan-v0.16.1-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '30c909114246ea1823e34963c8d2d26ac3e6f25f4332981b6930f0498feaf43a') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

</details>

<details>
<summary>Upgrade, offline setup and rollback</summary>

- Keep the old folder. Close both clients before [migrating records](docs/TEST18_014.md#升级与兼容). Keep media and subtitles separately.
- In `tools`, use **备份个人资料.cmd** to create a profile backup. Backups are unencrypted and may contain paths and viewing history. **诊断与修复.cmd** starts in read-only mode. Before moving a plugin profile back to v0.12.0, check compatibility with format 5. Uninstall audio, subtitle and picture plugins. Disabling them leaves their records in place.
- [Offline setup](packaging/online/first-run.txt) · [Profile backups](docs/PROFILE_BACKUP.md) · [Diagnostics and downgrade](docs/DOCTOR.md) · [Troubleshooting](docs/GUIDE.md#常见问题)

</details>

| [v0.16.1 · All downloads](https://github.com/shui-suan/yiqikan/releases/tag/v0.16.1) | Checksum | Guide |
| --- | --- | --- |
| [Windows x64 client](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip.sha256) | [User guide](docs/GUIDE.md) |
| [Standalone room server](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Server-Test18.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Server-Test18.zip.sha256) | [Server operations](docs/SERVER_OPERATIONS.md) |
| [Plugin kit · API 1](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Plugin-Kit-API1.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Plugin-Kit-API1.zip.sha256) | [Plugin format](docs/MARKET.md) |
| [Danmaku Studio](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Danmaku-Studio.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Danmaku-Studio.zip.sha256) | [Offline import](market/README.md#弹幕工坊) |

[Documentation index (中文)](docs/README.md) · [Build from source](packaging/BUILD.md) · [Contribute](CONTRIBUTING.md) · [Run tests](acceptance/README.md) · [Previous release notes](docs/TEST18_015.md) · [Past releases](https://github.com/shui-suan/yiqikan/releases)

When [reporting a bug](https://github.com/shui-suan/yiqikan/issues/new/choose), include both versions, how you connected and steps to reproduce. Remove personal information. Please report security issues privately through the [security policy](SECURITY.md). Project code is licensed under [GPL-3.0](LICENSE). See [third-party components](packaging/THIRD_PARTY.md) for redistribution details.
