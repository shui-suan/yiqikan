<h1 align="center">Yiqikan · 一起看</h1>

<p align="center">
  <strong>Miles apart, still on the same couch.</strong><br>
  Play your own copy in sync. Missed a line? Hold <strong>Shift</strong> and drag the seek bar back—your friends keep watching.<br>
  Free, open source, no account required. Chinese interface on Windows 10/11 x64.
</p>

<p align="center">
  <a href="https://github.com/shui-suan/yiqikan/releases/tag/v0.23.0"><img src="docs/images/v023-platform.svg" width="634" alt="v0.23.0 preview · Windows 10/11 x64 · GPL-3.0 · TLS 1.3 · Script-free plugins"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip">↓ Download for Windows x64</a></strong> ·
  <a href="https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip.sha256">SHA-256</a> ·
  <a href="#quick-start">Quick&nbsp;start</a> ·
  <a href="docs/GUIDE.md">Guide</a> ·
  <a href="README.md">简体中文</a>
</p>

<p align="center">
  <img src="docs/images/v0161-hero-cinema.png" width="100%" alt="Two pixel avatars sit in front of the cinema screen while one rewinds 12 seconds independently and the dual progress bar tracks both room and personal time"><br>
  <sub>One viewer rewinds 12 seconds to catch a detail while the other keeps watching. The top bar shows the room’s progress; the bottom one shows yours. Click <strong>回到房间</strong> to jump back into sync, or <strong>追赶</strong> to catch up gradually.</sub>
</p>

> **Two things up front**
>
> Yiqikan syncs playback state, chat and controls—**it never sends video files between viewers**. Everyone needs their own copy or access to the same public link.
>
> There’s **no public relay**. To watch across different networks, use a mesh VPN such as Tailscale or ZeroTier, set up port forwarding, or run your own relay or standalone room server. [Compare connection options](docs/GUIDE.md#联机方式)

## Sound familiar?

| Usually | In Yiqikan |
| --- | --- |
| Missed a line, hate making everyone pause | Hold **Shift** and drag the seek bar back privately; jump back with **回到房间** or catch up with **追赶** |
| “Wait, what time are you at?” | Join one room; VOD play, pause and seeks stay in sync automatically |
| “We’re watching the same movie. Why is the picture so blurry?” | Everyone plays their own file or source link, so there’s no extra compression from screen sharing |
| One copy has a longer intro than the other | Pause on the same shot and use **校准** to align fixed intro offsets (repeat after any cuts) |
| You want dual subtitles; your friend wants quiet audio | With mpv, subtitles, audio tracks, volume, picture and night loudness stay personal |
| Half an hour stuck asking “what next?” | Shine a beam in Spotlight, take turns in Movie Relay, or map out Tonight’s Line |
| Want to share a favorite film, schedules don’t match | Export a replay ticket (check **带备注** to include notes) so reactions pop up on cue later |

<a id="find-a-room-and-connect-your-library"></a>

## What an evening looks like

**Starting up.** The host sends an invitation—paste it under **加入房间**, and if you are waiting when playback starts, click **加入同看**. On an IPv4 LAN or virtual network, the host can optionally allow nearby discovery so friends pick the room and enter the case-sensitive 22-character code shared privately. With mpv, watch parties start in the back row; press `H` to switch seats.

<p align="center">
  <img src="docs/images/v023-warm-cinema.png" width="100%" alt="Four friends waving glow sticks, sending hearts, sharing popcorn and peeking between their fingers in the pixel theater"><br>
  <sub>From left to right, Tuanzi, Fengtang, Rongqiu and Mixiong. Find them under <strong>形象</strong> by searching for <strong>暖光四小只</strong>. In the pixel theater, click the sofa and toggle <strong>暖光</strong> to dim the footlights.</sub>
</p>

**Count down together.** Once you’re ready and following a paused on-demand video, choose **3-2-1 开演** if you have playback control. You can still press Play to start immediately. Older clients join at playback without seeing the countdown.

**During the film.** While watching the same film in sync with mpv, hold `Q` to circle a detail in a window or full screen. The laser pointer stays on target across different aspect ratios. Release the key to clear the trail. In the pixel theater, point to a friend’s seat and press `5` to pass the popcorn. Hold `G` together for 2× speed until someone lets go.

**Bracing for a jump scare?** Press `X` to shrink your mpv picture and lower the volume. Your friends keep watching while your avatar covers its eyes. Press `X` again to restore your view.

**Give a character a new line.** Type `/dub I ordered that boat` in chat. Your caption (up to 40 characters) appears for about three seconds alongside the original subtitles. Anyone can hide these captions locally.

<p align="center">
  <picture><source media="(prefers-reduced-motion: reduce)" srcset="docs/images/v0161-rewind-still.png"><img src="docs/images/v0161-rewind-demo.webp" width="100%" alt="On the left, a friend keeps watching; on the right, you hold Shift to rewind privately and click 回到房间 to rejoin"></picture><br>
  <sub>Hold Shift and drag back to replay a moment. Your friend keeps watching; click <strong>回到房间</strong> to jump right back or <strong>追赶</strong> to catch up smoothly.</sub>
</p>

<a id="pick-the-next-film-or-plan-an-evening"></a>

**When the video ends.** VOD playback holds the final frame, controls fade back in, and an end card appears. Watching solo, you can set the player to start the next item after four seconds or hide the video window after three—press `Esc` to stay on the last frame. In a room, playback follows room rules, and you can jump straight into picking what’s next or trading reactions:

<table>
  <tr>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#打光选片"><img src="docs/images/v015-spotlight.png" width="100%" alt="Two viewers shine beams onto posters while drawing a glowing blue heart"></a><br><strong><a href="docs/GUIDE.md#打光选片">Spotlight (打光选片)</a></strong>　When the host starts a vote, the app offers 2–6 films. Everyone has 10 seconds to aim a beam. Invite a friend to join your pick—it’s up to them. Unanimous picks lock immediately; split votes settle with a 1.8-second weighted draw without reordering the queue.</td>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#今晚专线"><img src="docs/images/v015-metro.png" width="100%" alt="Tonight’s Line transit map with pixel avatars on station platforms"></a><br><strong><a href="docs/GUIDE.md#今晚专线">Tonight’s Line (今晚专线)</a></strong>　Map a marathon into a transit line with optional mystery stops and intermissions, then vote on each station between films.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#观影接龙"><img src="docs/images/v0161-relay.png" width="100%" alt="Movie Relay track with a played card and a hand waiting for your turn"></a><br><strong><a href="docs/GUIDE.md#观影接龙">Movie Relay (观影接龙)</a></strong>　Unwatched films become a hand of cards. Take turns playing one card after the current film while the rest keep their places.</td>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#散场短评"><img src="docs/images/v0161-afterglow.png" width="100%" alt="Two revealed afterglow cards showing moods and one-line reviews"></a><br><strong><a href="docs/GUIDE.md#散场短评">Afterglow (散场短评)</a></strong>　Pick a mood and write one line face down. Flip all cards together and copy a nickname-free keepsake.</td>
  </tr>
</table>

<sub>Spotlight and Tonight’s Line display public Bilibili/YouTube covers or a local video frame (never sent to friends). Custom or marketplace avatars worn in the mpv cinema carry over into both screens; built-in characters appear when the cinema is off or with external players.</sub>

**Did you both notice that?** Tap `E` within 2.5 seconds of each other and the screen edges glow gold. Gold ticks mark these moments on the seek bar alongside bookmarks, highlights and replay ticket cues. Click a tick or use `Ctrl + ← / →` to revisit a moment without moving anyone else.

**Know who did it?** Click the lock next to chat to seal your guess. Friends see it when they reach the scene or finish the film. Peeking early only opens your copy. The server and receiving apps can read the text, so keep secrets out of capsules.

**Someone buffering?** The member list shows who’s buffering, missing a file or rewinding. In on-demand rooms, hosts can opt to pause for anyone following along who buffers for about 2.5 seconds. Playback resumes when they’re ready or after 15 seconds, whichever comes first. The host can resume sooner.

**Time for a refill?** Call a [2, 5 or 10 minute intermission](docs/GUIDE.md#中场休息和看片宾果). If you have playback controls, the room pauses. A bell marks the end of the break. Resume when everyone’s ready. For a little competition, play movie bingo and see who spots three clichés in a row.

<p align="center">
  <img src="docs/images/v017-pulse.png" width="77%" alt="Two viewers react to the lighthouse scene at the same moment, lighting up the edge of the screen">
  <img src="docs/images/v017-diary.png" width="21%" alt="A calendar with seven movie nights and a ticket for the selected date">
</p>

**Where did we leave off?** Browse your [Ticket Book (票夹)](docs/GUIDE.md#心跳与观影票夹) by month or year, with stills from local videos or public cover art when available. Pick a highlight or a shared reaction and confirm to jump back if the original video can be matched in your queue or enabled watch history. Live streams, private libraries and temporary substitutes are excluded from covers and jumps. Tickets and covers stay on your device and are included in profile backups. You can turn off automatic saving. A familiar nickname in an empty room may trigger a private suggestion for the next episode. Save or copy a souvenir PNG with the film still and your shared highlights. Nicknames, reactions written after the film and private notes stay off the image.

<a id="pick-a-player"></a>

## Just as handy for a solo movie night

Yiqikan works just as well when you are watching on your own:

| Player | Window | What you can do |
| --- | --- | --- |
| **mpv** (download in the app or use a local 0.38+ build with JSON IPC) | Embedded stage | Full feature set: local files, links, live streams, WebDAV libraries, dual subtitles, cinema and presets |
| **VLC** | Separate window + panel | Sync local files, switch embedded subtitles and adjust audio and subtitle delay independently |
| **MPC-HC / MPC-BE** | Separate window + panel | Sync local files and switch audio tracks and embedded subtitles (uses a separate profile) |

- **Skip the intro.** No opening chapter? With mpv, mark where the episode starts and how many seconds of credits to skip. Later episodes prompt you before jumping. In a room, the jump is yours alone by default.
- **Effortless queueing.** Drop a season folder or a local `.m3u` / `.m3u8` playlist (paste URLs for online HLS). Watching a local file solo? Press `N` to play the next episode in the same folder (use Yiqikan’s companion panel with VLC or MPC). With mpv, paste 2–50 public links or Bilibili BV codes from chat to preview and batch-add, pick up to 200 episodes from Bilibili/YouTube collections, or install the [browser extension](extension/README.md) and register the native host to collect tabs from the current window.
- **Can’t decide?** With at least two unplayed titles besides the current one, click **随手抽一部** in either queue. **再抽一次** skips the last pick. Drawing leaves the order intact. Only members with playback control can play or queue the pick in a room.
- **Tidy your queue.** Choose **排到下一部** to move a title just after the current one in your queue or in a room you control. Check how many duplicates or played entries (including partial views) you can move to your personal recycle bin. The current film stays put, and you can undo the cleanup.
- **Skip your way.** Choose 3, 5 (default), 10 or 15 seconds under **偏好设置 → 播放**. The arrow keys, playback buttons and shortcut guide all follow that setting. Use `Shift + ← / →` to adjust only your own position.
- **Private libraries.** With mpv, sign in to **WebDAV / AList** through the native dialog (prefer HTTPS; enable server-side proxying and range support on AList). Save favorite sites without storing credentials and auto-detect matching subtitles alongside videos or in `Subs` / `Subtitles`.
- **Everyday playback tools.** With mpv, enjoy dual top/bottom subtitles (mutually exclusive with scrolling comments), one-click encoding fixes, filename-labeled external audio tracks, night loudness leveling, picture controls, clean frame captures without player overlays (`S` to copy, `Shift+S` to save PNG) and personal sleep timers—all under [playback features](docs/GUIDE.md#播放功能). With watch history on, mpv remembers audio delay and your second subtitle track per video (excluding live streams, temporary substitutes and private libraries; the track must be available and the second slot free). If playback appears stalled, a notice points you to switch mpv’s audio output under **声音** without changing Windows defaults.

<p align="center">
  <img src="docs/images/v0161-subtitles.png" width="49%" alt="Japanese subtitles above the picture and Chinese subtitles below">
  <img src="docs/images/v0161-audio.png" width="49%" alt="Audio menu showing filename-labeled external tracks and night listening enabled">
</p>

[Playback controls](docs/GUIDE.md#播放操作) · [Nearby rooms & libraries](docs/GUIDE.md#附近房间与私有片库) · [Browser extension](extension/README.md) · [Script for existing mpv setups](docs/mpv-plugin.md)

<a id="watch-together-or-leave-a-replay-ticket"></a>

## Can’t match schedules? Leave a replay ticket

In mpv, press `[` and `]` to loop a scene and save it from the speed menu. A thin line on the seek bar marks the clip. Replay tickets use its start time.

Press `B` to bookmark or `Shift+B` to mark a highlight, then export a `.yqk-replay.json` ticket. Check **带备注** when exporting if you want friends to see your notes. When they load the ticket later on the same film, your reactions appear on cue—remember to save the receipt before switching films.

Open tickets in the bundled **安利票根工坊.html** to shift timestamps together, add timed quizzes, and combine a friend’s reply alongside the original ticket to compare reactions. [How replay tickets work](docs/REPLAY_STUDIO.md)

## Make it yours

Click the puzzle icon at the bottom of the panel to manage players, resolvers and browser connections. The market offers **38 script-free JSON plugins**, including 15 pixel avatars, 7 themes and presets for video, audio, subtitles and danmaku. You can review permissions before installing.

Draw or recolor custom sprites offline from a local image in the bundled **像素工坊.html**, or download **Danmaku Studio** separately below to style scrolling comments. [Avatar studio](docs/AVATAR.md) · [Plugin marketplace](market/README.md) · [Components](docs/GUIDE.md#管理组件) · [Build a plugin](docs/MARKET.md)

## Quick start

1. **Extract and choose a player.** [Download the Windows 10 / 11 x64 online portable ZIP](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip) into a new writable folder and launch `Yiqikan.exe`. Choose **下载内置播放器** to download mpv or select a trusted local player; leave yt-dlp checked for online videos (some YouTube videos also need Deno under **组件**). Requires WebView2 Runtime; Python is included.

   > This preview of `Yiqikan.exe` is unsigned. If SmartScreen says “Windows protected your PC”, first verify that you downloaded the ZIP from this project’s release page and that its SHA-256 matches. Only then, if you trust the source, choose **More info → Run anyway**. Stop if Windows detects a threat or your device policy blocks the app.

2. **Test playback.** Open the included clip `media/SyncCheck.mkv`—it is silent by design; verify the video plays smoothly.
3. **Create a room.** Click **房间 → 创建房间** and share the invite to paste under **加入房间**. If waiting, the host clicks **一起播放** and friends click **加入同看**. For local films, place matching copies (same name and size) in `media` or pick a local copy when prompted. Update hosts and clients together for new room activities.

The first time you follow a room, a tip in the top bar shows how to rewind privately. Try it once or click **知道了** to dismiss it. You can bring it back with **重看私看提示** in preferences.

**Privacy & known limitations**

- Nearby discovery is off by default. When enabled, it advertises the room name, host nickname, version, IPv4 address and port on your network.
- New desktop invites (`YQK4-`) use **TLS 1.3**. Standalone room servers can see shared playlists, chat and sync state.
- Video plays locally. By default, the portable desktop app shares an alias and the file size with the room; sharing an online source sends its full URL, so avoid links with private parameters.
- WebDAV requests go directly to your chosen library server. Your credentials, paths and video are not sent to the room—only placeholders and sync state are shared.
- Replay tickets store comments and answers as plain text—review before sharing. Send invites only to people you trust, and never share your working `data` folder.
- Room tests used multiple clients on one Windows PC. Native IPv6 was restricted in the test environment. IPv6 between machines, Wi-Fi discovery across devices and physical NAS hardware remain unverified. We checked sound generation and volume controls. We haven’t listened to the intermission bell through speakers.
- Episode matching can share a temporary series identifier and episode number with the room. Your chosen local path stays private. A self-hosted relay can see connection metadata such as addresses and traffic volume.

<details>
<summary>v0.23.0 highlights & upgrading</summary>

- **v0.23.0**　Meet four new pixel avatars in a theater with velvet curtains, upholstered seats and optional warm lighting. Spotlight now keeps names apart when two friends point at the same spot. [Release notes](docs/TEST18_023.md) · [Previous v0.22.0](docs/TEST18_022.md) · [v0.21.0](docs/TEST18_021.md) · [v0.20.0](docs/TEST18_020.md) · [v0.19.0](docs/TEST18_019.md) · [v0.18.0](docs/TEST18_018.md) · [v0.17.0](docs/TEST18_017.md) · [v0.16.2](docs/TEST18_0162.md) · [v0.16.1](docs/TEST18_0161.md) · [v0.16.0](docs/TEST18_016.md) · [v0.15.0](docs/TEST18_015.md)
- **v0.14.0 – v0.22.0**　Clients can choose **下载并重启** to update in-app; update standalone room servers separately.
- **v0.13.0 or earlier**　[Migrate manually once](docs/TEST18_014.md#升级与兼容).

</details>

<details>
<summary>Verify SHA-256 and extract with PowerShell</summary>

Run inside an empty folder, then launch `Yiqikan.exe` from the extracted directory.

```powershell
& {
    $zip = 'Yiqikan-v0.23.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '024c0a7bb38274cebf7f287983988da3e195bbb6ac7850d7ee02f74e7df13f51') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

</details>

<details>
<summary>Migration, offline setup & downgrade tools</summary>

- Keep your old folder, close both versions, and follow [upgrading & compatibility](docs/TEST18_014.md#升级与兼容) to migrate records (keep media and subtitles separate).
- Run `tools/备份个人资料.cmd` for unencrypted personal backups (includes paths, history and library sites—keep private). `tools/诊断与修复.cmd` checks without replacing the client; before downgrading to v0.12.0, back up your profile, check compatibility with format 5, uninstall all audio, subtitle and video presets (even if disabled), and keep no more than 32 plugins.
- [Offline setup](packaging/online/first-run.txt) · [Profile backup](docs/PROFILE_BACKUP.md) · [Doctor & downgrade](docs/DOCTOR.md) · [FAQ](docs/GUIDE.md#常见问题)

</details>

| [v0.23.0 · All downloads](https://github.com/shui-suan/yiqikan/releases/tag/v0.23.0) | Checksum | Docs |
| --- | --- | --- |
| [Windows x64 · Online portable ZIP](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip.sha256) | [Guide](docs/GUIDE.md) |
| [Standalone room server](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Server-Test18.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Server-Test18.zip.sha256) | [Server ops](docs/SERVER_OPERATIONS.md) |
| [Plugin Kit · API 1](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Plugin-Kit-API1.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | [Plugin spec](docs/MARKET.md) |
| [Danmaku Studio](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Danmaku-Studio.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Danmaku-Studio.zip.sha256) | [Offline import](market/README.md#弹幕工坊) |

[Docs index](docs/README.md) · [Room setup](docs/GUIDE.md#联机方式) · [Build from source](packaging/BUILD.md) · [Contributing](CONTRIBUTING.md) · [Acceptance tests](acceptance/README.md) · [All releases](https://github.com/shui-suan/yiqikan/releases)

When [reporting an issue](https://github.com/shui-suan/yiqikan/issues/new/choose), include both versions, connection mode and reproduction steps, and redact private data. Report security issues privately per [SECURITY.md](SECURITY.md). Licensed under [GPL-3.0](LICENSE); bundled components are listed in [THIRD_PARTY.md](packaging/THIRD_PARTY.md).
