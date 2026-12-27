# Yiqikan · 一起看

[简体中文](README.md) · [Download for Windows x64](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-v0.12.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-v0.12.0-Win64-Online.zip.sha256) · [Release notes and upgrade guide](docs/TEST18_HALL.md) · [All release files](https://github.com/shui-suan/yiqikan/releases/tag/v0.12.0)

Yiqikan is a Windows video player built on mpv. Watch a film with friends, chat and share a queue. Missed a line? Hold `Shift` and drag the timeline to replay it on your own, then click **回到房间** to catch up with the room.

Each computer plays its own copy or opens the source URL independently. The room synchronizes playback without relaying video. Your personal queue stays on your device.

**v0.12.0 (Test18) is a preview release.** The video and the side panel open in separate windows by default. The interface is in Chinese. The steps below include the button labels you’ll see on screen.

> [!IMPORTANT]
> **Run `Setup.cmd` before opening `Yiqikan.exe` for the first time.** If you see a missing `mpv.exe` message, run setup in the extracted folder and wait for **准备完成** (Setup complete).

[First run](#first-run) · [Watch with friends](#try-a-watch-party-on-your-lan) · [Playback controls](#using-the-player) · [Plugin settings](#plugin-settings) · [Upgrading](#upgrading)

## First run

1. Use Windows 10 or 11 x64 with the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Extract the entire `Win64-Online.zip` download to a new, writable folder. The desktop app includes Python.
2. Run **`Setup.cmd`** once to download and verify mpv and yt-dlp. Then open **`Yiqikan.exe`**. You can launch the executable directly on subsequent runs.
3. The small panel appears first. Click **打开文件** (Open file) and choose `media/SyncCheck.mkv`. The player window opens with color bars and a moving counter. The clip is silent. You can watch on your own without joining a room.

For an offline computer, run setup on a connected PC using the same ZIP. Copy only the verified `app/mpv.exe` and `app/yt-dlp.exe` into the offline copy’s `app/` folder. Run `Setup.cmd` there to check both files. Keep the original folder when upgrading and never share a used `data/` directory.

<details>
<summary>Download, verify and extract v0.12.0 with PowerShell</summary>

Open PowerShell in an empty folder and run the whole block. It checks the SHA-256 digest before extracting the ZIP.

```powershell
& {
    $zip = 'Yiqikan-v0.12.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '3e4ca99ee9e6ba5949b20158b94d98aae94920acad2afa68aa8997e790f8fbf8') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

Open the resulting `Yiqikan-v0.12.0-Win64-Online` folder and follow steps 2 and 3 above.

</details>

## Pixel cinema in v0.12.0

![Two seats below the screen with bilingual subtitles and a timeline preview](docs/images/test18-pixel-hall.png)

Press `H` while watching alone to bring in a cat. In a room, friends sit together automatically. Press `1` through `8` to react, point at a friend and press `5` to pass popcorn, or hold `Q` to point at the movie. Hold and drag across a friend's head to pet them. Press `C` on the end ticket to copy a group picture.

The timeline sits below the seats. Showing controls keeps seats clear of the subtitles. Press `H` again for a closer view, or turn off **放映厅** under **插件市场 → 内置**. Update both clients and the host or standalone server for interactions. Older versions can still play and chat.

Try on a character in **我的衣柜** (Wardrobe). Once you confirm an outfit and enable the cinema in a shared room, other members can receive its image. The [plugin kit](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip) includes an offline pixel editor at `tools/avatar_studio.html`. See the [avatar guide](docs/AVATAR.md).

## Update notifications

If you use a public build of v0.10.0 or earlier, download this version manually. From v0.10.1 onward, [更新 (Update)](docs/images/test18-update.png) appears in the lower-right corner of the side panel when a newer Windows build is available. Click it to view that release on GitHub. You choose when to download and install it.

The app checks GitHub for public releases, including previews, by default. GitHub sees your IP address and the app name. The request omits your version, queue, file paths and room details. Turn off **自动检查更新** in **偏好设置** (Preferences) to disable checks.

## Middle-click and dual windows

**Middle-click to switch screens.** Pick a card or press its number to open a queue, room, settings or the plugin market while playback continues. Press `Esc` to return. Choose **自定义** (Customize) to add, remove or reorder cards.

<p align="center">
  <a href="docs/images/test18-cards.png"><img src="docs/images/test18-cards.png" width="760" alt="Middle-click switcher with eight cards and a Customize button. Titles and times are preview examples."></a>
</p>

In dual-window mode, the playback controls hide after about 2.5 seconds of inactivity. Press `W` or click the pin to keep them visible. The two edge arrows now line up, and you can collapse the player while browsing plugins.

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

The [network guide](docs/GUIDE.md#联机方式) also covers virtual networks, TCP forwarding and self-hosting. The [Test18 standalone server](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Server-Test18.zip) ([SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Server-Test18.zip.sha256)) needs Python 3.13+ with TLS 1.3 and TLS-PSK support. The server can read chat and room state. An invitation for a standalone server grants access across that instance. Use a separate instance for each trusted group. [Security and reporting](SECURITY.md#reporting-a-security-issue)

## Using the player

- **Watch independently.** Click **自己看** to play on your own. When replaying the same film, the upper timeline tracks the room and the lower one tracks your position. Hover to see the target time and who a seek will affect. Choose **追赶** to catch up gradually or **回到房间** to jump back into sync.
- **Control playback.** Click to pause, double-click for fullscreen, press `J` for subtitles, `P` for picture-in-picture or `L` to lock the controls. Use `Ctrl+F` to search your personal queue or trash.
- **Show or hide a window.** The triangle on each window toggles the other window. Hiding the player keeps playback going. Closing the player pauses your own playback. Closing the panel exits the app.

## Plugin settings

Click the puzzle icon at the bottom of the panel. The public v0.12.0 package includes 14 offline plugins with five avatars. Browse **发现** (Discover) by category and click a plugin name to check permissions. Plugins use a restricted JSON format and cannot run third-party scripts.

- **荒野血条** (Wave timeline) reacts as you approach it. Hover to preview the target time. Try **试跳转** in the plugin details before installing.

![Wave timeline at 21 seconds with a preview at 35 seconds](docs/images/test18-wave.png)

Open **已安装** (Installed) and click **设置** (Settings) next to a plugin to adjust it. Click **保存设置** (Save settings) or press `Ctrl+S`.

- **观影休息提醒** (Break reminder) counts 45 minutes of actual viewing by default. Pausing or buffering stops the timer. The reminder appears locally and leaves room playback running. Click **重新计时** to restart the timer.
- **弹幕舒适预设** (On-screen comment preset) keeps Bilibili comments in the top 40% of the picture. Click **开启内置弹幕** in the plugin details to enable the built-in Bilibili comment feature if needed.

All four themes adapt to light and dark mode. This v0.9.0 preview uses example titles and chat messages.

<p align="center">
  <a href="docs/TEST18_HALL.md"><img src="docs/images/test16-themes.png" width="720" alt="Night, green, pink and monochrome themes in light and dark mode"></a>
</p>

## Local development build

These instructions apply to [builds from the current source](packaging/BUILD.md). The Windows download above still points to the public v0.12.0 release. [Development notes in Chinese](docs/TEST18_NEXT.md)

- **Select episodes.** In **链接** (Link), paste a Bilibili video, series or collection, or a public YouTube playlist. Click **选集…** to fetch the episode list in mpv mode. Pick up to 200 episodes and choose **加入我的片单** (My queue) or **加入房间** (Room). Neither starts playback. Press `Ctrl+F` and choose **整理** to group and tag entries locally or export a public list.
- **Adjust playback.** In **插件市场 → 外观** (Appearance), choose picture, audio and text subtitle presets for mpv. Use **调整** to edit the current preset or the sliders next to a feature switch to edit that plugin. If automatic encoding detection gets a local subtitle file wrong, press `J` and choose **字幕 → 换编码** (Change encoding). Your original file stays intact.
- **Cinema styles.** Choose **银幕金线** for a gold room progress bar and a blue marker for personal playback. **后排轻语** keeps scrolling comments near the top so subtitles stay clear.
- **Watch with a friend on your own schedule.** Click the flag next to the time and choose **陪看票** to open a friend’s `.yqk-replay.json`. Comments and quizzes appear as you watch. Click **存回执…** to save your reactions before changing videos. The [offline editor](docs/REPLAY_STUDIO.md) lets you create and preview tickets.
- **Try an avatar.** The **形象** (Avatars) tab has seven characters, including 橘子水豚 (capybara) and 小宇航员 (astronaut). Toggle the cinema under **功能** (Features). Open `像素工坊.html` in the portable folder and choose **图片转像素** to turn a local image into a starting frame. [Avatar guide](docs/AVATAR.md)
- **Check or back up your installation.** Run [`tools\诊断与修复.cmd`](docs/DOCTOR.md) for offline checks and plugin downgrade options. Close Yiqikan, linked players and the browser sidebar before running [`tools\备份个人资料.cmd`](docs/PROFILE_BACKUP.md). Keep the unencrypted ZIP private.

The backend supports [screening routes](docs/BRIDGE_PROTOCOL.md#放映路线) (放映路线), [blind reviews and relay picks](docs/BRIDGE_PROTOCOL.md#散场盲评与观影接龙) (散场盲评 and 观影接龙). Desktop controls for all three are pending.

## Upgrading

When upgrading an older public release to v0.12.0, close both versions and keep the old folder as a backup. Before the first launch, copy any existing `queue.json`, `history.json`, `plugins.json`, `window.json`, `plugins/` and `market/installed.json` from the old `data/` into the new empty `data/`, preserving the folder structure. Leave the old `app/` and `runtime.json` behind. Share only the original ZIP or download link with friends.

When copying only those files, set up your middle-click shortcuts and light or dark mode again. To return to v0.11.0, restore your backup or uninstall all avatar plugins in the new version before moving the plugin file back. To return to v0.9.0, use your backup or uninstall all wave timeline plugins in the newer app before moving the plugin file back. Disabling them alone leaves a file format v0.9.0 cannot read.

## Help test or contribute

Reports from separate networks, long sessions, mixed-DPI monitors and cross-window drag and drop are especially helpful. [Open an issue](https://github.com/shui-suan/yiqikan/issues/new/choose) with your versions, connection type and steps. Remove invitations, signed URLs and private paths first.

For a quick local check, use Python 3.13+ in the repository root. The first command checks filename privacy using temporary data. The second validates the plugin catalog. Neither needs a desktop build.

```sh
python -B -X utf8 acceptance/test_privacy.py
python -B -X utf8 tools/build_market.py --check
```

Most detailed guides are in Chinese.

- [Contributing](CONTRIBUTING.md) · [Build instructions](packaging/BUILD.md) · [Tests](tests/README.md) · [Release notes](docs/TEST18_HALL.md)
- [mpv script](docs/mpv-plugin.md) · [Chrome and Edge extension](extension/README.md) · [Local bridge](docs/BRIDGE_PROTOCOL.md) · [Room protocol](docs/PROTOCOL.md)
- [Plugin kit](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip.sha256) · [Plugin API](docs/MARKET.md) · [Examples](market/packages/)
- [Danmaku Studio](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Danmaku-Studio.zip) ([SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Danmaku-Studio.zip.sha256)) is a separate offline editor for on-screen comments. It includes two presets for two-row and large-text layouts. Both also work with v0.8.0.

Yiqikan’s own code is licensed under the [GNU GPL v3.0](LICENSE). See [third-party notices](packaging/THIRD_PARTY.md) for the bundled and downloaded components.
