"""Build Test18 from a merged checkout or source archive. Never contacts GitHub."""
from __future__ import annotations

import argparse
import ast
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DESKTOP = ROOT / "desktop"
VERSION = "Test18"
APP = "Yiqikan-Win64-UI-" + VERSION
SERVER = "Yiqikan-Server-" + VERSION
PAGES = ("index.html", "client.js", "network.js", "network.css", "ui/comments.js", "ui/comments.css",
         "ui/market.js", "ui/market.css", "ui/library.js", "ui/series.js", "ui/ballot.js", "ui/kit.js", "ui/metro.js", "ui/metro.css",
         "ui/covers.js", "ui/spot-light.js", "ui/spot.js", "ui/spot.css", "ui/social.js", "ui/social.css", "ui/ending.js", "ui/ending.css", "ui/foley.js", "ui/shield.js", "ui/shield.css", "ui/pulse.js", "ui/pulse.css", "ui/laser.js", "ui/laser.css", "ui/live-room.js", "ui/live-room.css", "ui/presence.js", "ui/presence.css", "ui/spoiler.js", "ui/spoiler.css",
         "ui/countdown.js", "ui/countdown.css", "ui/intermission.js", "ui/intermission.css", "ui/bingo.js", "ui/bingo.css", "ui/ticket.js", "ui/diary.js", "ui/diary.css", "ui/nearby.js", "ui/vault.js", "ui/remote.css",
         "ui/updater.js", "ui/parts.js", "ui/library.css",
         "ui/theme.css", "ui/ui.css", "ui/icons.js", "ui/motion.js", "ui/controls.js", "ui/controls.css",
         "ui/appearance.js", "ui/appearance.css", "ui/wave.js", "ui/explode-fx.js", "ui/explode.js", "ui/explode.css", "ui/floats.js", "ui/seekbar.js", "ui/seekbar.css", "ui/links.js", "ui/keys.js", "ui/marks.js", "ui/footprints.js", "ui/footprints.css", "ui/organize.js", "ui/organize.css", "ui/chapters.js", "ui/tune.js", "ui/align.js", "ui/engine.js", "ui/langs.js", "ui/replay.js", "ui/jump.js", "ui/episode.js", "ui/nitro.js", "ui/netcheck.js", "ui/sleep.js", "ui/ui.js",
         "hall.html", "ui/hall.css", "ui/hall-cast.js", "ui/hall-doll.js", "ui/hall-sprites.js", "ui/hall-pixel.js",
         "ui/hall-closet.js", "ui/hall-stage.js", "ui/hall.js")
NOTICES = ("mpv-Copyright.txt", "GPLv2.txt", "GPLv3.txt", "LGPLv2.1.txt",
           "yt-dlp-COPYING.txt", "yt-dlp-notices.txt", "deno-LICENSE.txt",
           "WebView2-LICENSE.txt", "WebView2-NOTICE.txt")


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def edit(file, old, new):
    text = file.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise ValueError(f"{file.name} 的便携版适配位置已变动，请检查")
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def input_files(deps):
    files = {}
    for row in (HERE / "runtime.sha256").read_text(encoding="ascii").splitlines():
        expected, name = row.split()
        src = deps / name
        if not src.is_file():
            raise ValueError(f"缺少 {name}，详见 packaging/BUILD.md")
        if digest(src) != expected:
            raise ValueError(f"{name} SHA-256 不符，请检查依赖版本")
        files[name] = src
    return files


HOST = ("build.py", "src/app.manifest", "src/MainWindow.cs", "src/Native.cs", "src/Player.cs", "src/PlayerChoice.cs", "src/Program.cs",
        "src/ReplayFile.cs", "src/FolderPicker.cs", "src/LocalMedia.cs", "src/LibraryDialog.cs", "src/LibrarySites.cs",
        "src/FrameClipboard.cs", "src/TicketPng.cs",
        "src/Dual.cs", "src/Drawer.cs", "src/FloatButton.cs", "src/Hall.cs", "src/UpdateNotice.cs",
        "src/Components.cs", "src/ComponentFiles.cs", "src/BrowserLink.cs", "src/FirstPlayer.cs",
        "src/UpdateDownload.cs", "src/UpdateInstall.cs", "src/UpdateWorker.cs", "src/WindowPlacement.cs", "src/WindowLayout.cs")


def guide(path, desktop=False):
    text = path.read_text(encoding="utf-8-sig")
    if VERSION not in text.partition("\n")[0].split():
        raise ValueError(f"{path.name} 标题与构建版本不一致")
    if desktop and set(re.findall(r"Yiqikan-Server-[\w.-]+\.zip", text)) != {SERVER + ".zip"}:
        raise ValueError(f"{path.name} 引用了错误的服务端压缩包")
    return text


def check_pages(folder):
    def references(page):
        class References(HTMLParser):
            def handle_starttag(self, tag, attrs):
                key = {"script": "src", "link": "href"}.get(tag)
                if key:
                    urls.append(dict(attrs).get(key) or "")

        urls = []
        reader = References()
        reader.feed((folder / page).read_text(encoding="utf-8-sig"))
        reader.close()
        return urls

    for name in PAGES:
        if not (folder / name).is_file():
            raise ValueError(f"正式页面缺少 {name}")
    main, layer = references("index.html"), references("hall.html")
    if sorted(main) != sorted(name for name in PAGES if not name.endswith(".html")):
        raise ValueError("正式页面资源和打包清单不一致，请检查 index.html 与 PAGES")
    if len(set(layer)) != len(layer) or not set(layer) <= set(main):
        raise ValueError("放映厅透明层引用了打包清单以外的文件，请检查 hall.html")


def make_server(tmp, scripts):
    guide(HERE / "secure-server-guide.txt")
    pyz = tmp / "yiqikan-room.pyz"
    with ZipFile(pyz, "w", ZIP_DEFLATED) as z:
        z.write(scripts / "yiqikan_secure_server.py", "__main__.py")
        for name in ("__init__.py", "avatar.py", "ballot.py", "spire_map.py", "social.py", "spoiler.py", "party.py",
                     "coop_map.py", "map_signals.py", "spotlight.py",
                     "common.py", "room_transport.py", "room_interactions.py", "server.py"):
            z.write(scripts / "yqk" / name, "yqk/" + name)
    subprocess.run([sys.executable, "-I", "-B", str(pyz), "--help"], check=True, stdout=subprocess.DEVNULL)
    with ZipFile(tmp / (SERVER + ".zip"), "w", ZIP_DEFLATED) as z:
        z.write(pyz, pyz.name)
        z.write(HERE / "secure-server-guide.txt", "部署说明.txt")
        if (ROOT / "LICENSE").is_file():
            z.write(ROOT / "LICENSE", "LICENSE")


def app_version(scripts):
    tree = ast.parse((scripts / "yqk/common.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "APP_VERSION":
            version = ast.literal_eval(node.value)
            if isinstance(version, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}", version):
                return version
    raise ValueError("缺少有效的 APP_VERSION")


def online_name(tag):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise argparse.ArgumentTypeError("版本号格式应为 v主版本.次版本.修订号")
    return f"Yiqikan-{tag}-Win64-Online"


def prepare_online(folder, text):
    """Use the same tested inputs for the installer and the portable build."""
    source = HERE / "online"
    installer = ast.parse((source / "setup_media.py").read_text(encoding="utf-8"))
    pins = {item.targets[0].id: item.value.value for item in installer.body
            if isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name)
            and isinstance(item.value, ast.Constant)}
    for name, key in (("mpv.exe", "MPV_EXE"), ("yt-dlp.exe", "YTDLP_SHA")):
        if digest(folder / "app" / name) != pins.get(key):
            raise ValueError(f"准备脚本与构建用的 {name} 版本不同")
    copy(source / "setup_media.py", folder / "setup_media.py")
    (folder / "Setup.cmd").write_text((source / "Setup.cmd").read_text(encoding="ascii"),
                                      encoding="ascii", newline="\r\n")
    intro = (source / "first-run.txt").read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    steps = [i for i, line in enumerate(lines) if "双击根目录的 Yiqikan.exe" in line]
    if len(steps) != 1:
        raise ValueError("请检查联网版说明与原版的安装步骤")
    lines[0] = lines[0].replace("本地测试版", "联网便携版")
    lines[steps[0]] = intro.rstrip() + "\n"
    return "".join(lines)


def stage_tools(folder):
    # Deliberately exclude development assets, local profiles and build artifacts.
    dest = folder / "tools"
    for module, title, guide_name in (("backup_profile", "备份个人资料", "PROFILE_BACKUP.md"),
                                      ("doctor", "诊断与修复", "DOCTOR.md")):
        copy(ROOT / "tools" / (module + ".py"), dest / (module + ".py"))
        launcher = (HERE / (module + ".cmd")).read_text(encoding="ascii")
        (dest / (title + ".cmd")).write_text(launcher, encoding="ascii", newline="\r\n")
        copy(ROOT / "docs" / guide_name, dest / guide_name)
    copy(ROOT / "tools/avatar_studio.html", folder / "像素工坊.html")
    copy(ROOT / "tools/replay_studio.html", folder / "安利票根工坊.html")
    for name in ("manifest.json", "background.js", "protocol.js", "pages.js", "sidepanel.html",
                 "sidepanel.js", "sidepanel.css", "README.md"):
        copy(ROOT / "extension" / name, dest / "extension" / name)


def write_manifest(folder):
    """Inventory the staged tree only, before optional media binaries are stripped."""
    manifest = folder / "tools/managed.json"
    hashes = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if path == manifest or rel.parts[0].casefold() in {"data", "media", "backups"}:
            continue
        if path.is_symlink() or path.is_junction():
            raise ValueError("构建目录含链接")
        if path.is_file():
            hashes[rel.as_posix()] = digest(path)
    manifest.write_text(json.dumps({"version": 1, "sha256": hashes}, sort_keys=True,
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def stage_backend(scripts, dest):
    for name in (HERE / "backend-files.txt").read_text(encoding="utf-8").splitlines():
        rel = Path(name)
        if rel.drive or rel.root or ".." in rel.parts or rel.suffix not in {".py", ".lua", ".css", ".html", ".js"}:
            raise ValueError(f"无效源码路径 {name}")
        copy(scripts / rel, dest / rel)


def make_desktop(tmp, scripts, deps, dual=False, online=None):
    inputs = input_files(deps)
    folder = tmp / APP
    app = folder / "app"
    conf = app / "portable_config"
    dest = conf / "scripts/yiqikan"
    # Only these sources and the verified SDK enter the staged compiler directory.
    host = tmp / "host"
    for name in HOST:
        copy(DESKTOP / "host" / name, host / name)
    for name, path in inputs.items():
        if name.endswith(".dll"):
            copy(path, host / "lib" / name)
        elif name.endswith(".exe"):
            copy(path, app / name)
    subprocess.run([sys.executable, "-I", "-B", str(host / "build.py"), str(folder)], check=True)
    with ZipFile(inputs["python.zip"]) as z:
        z.extractall(app / "python")
    for name in PAGES:
        copy(DESKTOP / "app" / name, folder / "interface" / name)
    check_pages(folder / "interface")
    stage_backend(scripts, dest)
    stage_tools(folder)
    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools/build_market.py"), "--check"], check=True)
    copy(ROOT / "market/index.v3.json", dest / "yqk/market/index.v3.json")
    edit(dest / "main.lua", "if IS_WINDOWS then return { 'pythonw', 'pyw', 'python', 'py' } end",
         "if IS_WINDOWS then return { utils.join_path(mp.get_script_directory(), '../../../python/pythonw.exe') } end")
    edit(dest / "yiqikan_companion.py", "    cfg = Config.load(args.conf)",
         '    cfg = Config.load(args.conf)\n'
         '    media = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", "media"))\n'
         '    cfg.set("media_dirs", media + ";" + cfg.str("media_dirs"))')
    for source in dest.rglob("*.py"):
        ast.parse(source.read_text(encoding="utf-8"), str(source), feature_version=(3, 8))
    # Exercise the allow-listed package with its own interpreter. Syntax checks
    # on individual files do not catch a missing module or binary dependency.
    subprocess.run([str((app / "python/python.exe").resolve()), "-I", "-B", "-c",
                    "import sys, pkgutil, importlib\n"
                    "sys.path.insert(0, sys.argv[1])\n"
                    "import yiqikan_companion, yqk\n"
                    "for mod in pkgutil.walk_packages(yqk.__path__, 'yqk.'):\n"
                    "    importlib.import_module(mod.name)\n"
                    "from yqk.market import catalog, schema\n"
                    "index = schema.parse_index(catalog.bundled_index().read_bytes())\n"
                    "for pid in ('yiqikan.break', 'yiqikan.danmaku', 'yiqikan.hunter', 'yiqikan.slant',\n"
                    "            'yiqikan.night', 'yiqikan.matcha', 'yiqikan.sakura', 'yiqikan.ink', 'yiqikan.wilds',\n"
                    "            'yiqikan.conductor', 'yiqikan.rainy', 'yiqikan.toffee', 'yiqikan.petal', 'yiqikan.aurora',\n"
                    "            'yiqikan.capybara', 'yiqikan.astronaut', 'yiqikan.velvet', 'yiqikan.tide',\n"
                    "            'yiqikan.shiba', 'yiqikan.redpanda', 'yiqikan.penguin', 'yiqikan.wizard',\n"
                    "            'yiqikan.tuanzi', 'yiqikan.rongqiu', 'yiqikan.fengtang', 'yiqikan.mixiong',\n"
                    "            'yiqikan.amber-lounge', 'yiqikan.midnight-jazz',\n"
                    "            'yiqikan.quiet', 'yiqikan.dialogue', 'yiqikan.cinema', 'yiqikan.captions', 'yiqikan.large-text',\n"
                    "            'yiqikan.low-light', 'yiqikan.vivid', 'yiqikan.film',\n"
                    "            'yiqikan.marquee', 'yiqikan.whisper'):\n"
                    "    if not any(map(schema.compatible, index[pid].values())):\n"
                    "        raise ValueError('No compatible bundled release: ' + pid)\n",
                    str(dest.resolve())], check=True, timeout=20)
    (conf / "script-opts").mkdir()
    # Expose the individual DASH video tracks to the existing quality selector.
    # Bound per-transfer buffering and retry interrupted, seekable HTTP ranges.
    (conf / "mpv.conf").write_text("keep-open=yes\nsave-position-on-quit=no\nytdl=yes\n"
        "flatten-editions=yes\nnetwork-timeout=10\ncurl-buffer-size=1MiB\n"
        "curl-max-request-size=4MiB\ncurl-connect-timeout=5\ncurl-max-retries=2\n"
        "cache-secs=15\ndemuxer-max-bytes=64MiB\ndemuxer-max-back-bytes=8MiB\n"
        "script-opts=ytdl_hook-ytdl_path=./yt-dlp.exe,yiqikan-bili-tune=yes\n", encoding="utf-8")
    (conf / "script-opts/yiqikan.conf").write_text(
        "plugins=sync\nfilename_privacy=hash\ndesktop_filenames=yes\nshare_opened_files=no\nonly_trusted_domains=yes\n"
        "auto_connect=no\nserver_autostart=no\nroom=放映室\n", encoding="utf-8")
    settings = {"ui": "interface", "mpv": "app/mpv.exe", "mpv_config": "app/portable_config",
                "data": "data", "title": "一起看 · " + VERSION + " · 像素放映厅", "app_version": app_version(scripts)}
    if dual:
        settings["windows"] = "dual"
    (folder / "desktop.json").write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in NOTICES:
        copy(HERE / "notices" / name, folder / "licenses" / name)
    copy(HERE / "THIRD_PARTY.md", folder / "licenses/THIRD_PARTY.md")
    copy(HERE / "runtime.sha256", folder / "licenses/runtime.sha256")
    if (ROOT / "LICENSE").is_file():
        copy(ROOT / "LICENSE", folder / "LICENSE")
    (folder / "选择播放器.cmd").write_text(
        '@echo off\nstart "" "%~dp0Yiqikan.exe" --choose-player\n', encoding="ascii", newline="\r\n")
    text = guide(HERE / "desktop-network-guide.txt", desktop=True)
    if online:
        text = prepare_online(folder, text)
    (folder / "先读我.txt").write_text(text, encoding="utf-8-sig", newline="\r\n")
    write_manifest(folder)
    # Only synthetic frames. No personal media or configuration is read.
    clip = folder / "media/SyncCheck.mkv"
    clip.parent.mkdir()
    subprocess.run([str(app / "mpv.exe"), "--no-config", "--load-scripts=no", "--no-audio",
                    "--frames=900", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=27", "--of=matroska",
                    "--o=" + str(clip), "av://lavfi:testsrc=size=640x360:rate=15:duration=60"],
                   cwd=tmp, check=True, timeout=60, stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    if not clip.is_file() or clip.stat().st_size < 50000:
        raise ValueError("测试片生成失败")
    name = online or APP
    with ZipFile(tmp / (name + ".zip"), "w", ZIP_DEFLATED, compresslevel=5) as z:
        for file in sorted(folder.rglob("*")):
            if not file.is_file():
                continue
            rel = file.relative_to(folder)
            if online and file.name.lower() in {"mpv.exe", "yt-dlp.exe"}:
                continue
            if (set(rel.parts) & {".git", "data", "webview", "__pycache__", "tests", "yiqikan-browser"}
                    or file.suffix.lower() in {".log", ".pyc", ".key", ".bak"}
                    or file.name in {"profile.json", "queue.json", "history.json", "runtime.json", "mock-client.js", "preview.html"}):
                raise ValueError(f"意外的生成文件 {rel}")
            z.write(file, Path(name) / rel)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=ROOT / "scripts/yiqikan")
    parser.add_argument("--deps", type=Path, default=HERE / "deps")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--server-only", action="store_true")
    mode.add_argument("--online", type=online_name, metavar="vX.Y.Z", help="联网便携包，首次打开可选播放器，也可使用 Setup.cmd")
    parser.add_argument("--dual", action="store_true", help="桌面包默认启用独立面板和放映窗")
    args = parser.parse_args()
    if sys.version_info < (3, 13):
        parser.error("构建需要 Python 3.13 或更新版本")
    if not args.server_only and os.name != "nt":
        parser.error("桌面包需要 Windows，可用 --server-only 单独构建服务端")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not (ROOT / "LICENSE").is_file():
        print("提示：未找到项目 LICENSE，包中只包含相应的第三方许可。")
    with tempfile.TemporaryDirectory(prefix="yiqikan-build-", dir=out) as work:
        tmp = Path(work)
        try:
            make_server(tmp, args.scripts.resolve())
            if not args.server_only:
                make_desktop(tmp, args.scripts.resolve(), args.deps.resolve(), dual=args.dual, online=args.online)
            for name in ([SERVER] if args.server_only else [SERVER, args.online or APP]):
                archive = tmp / (name + ".zip")
                with ZipFile(archive) as z:
                    if z.testzip() is not None:
                        raise ValueError(f"{name} ZIP 校验失败")
                sha = digest(archive)
                sums = tmp / (archive.name + ".sha256")
                sums.write_text(sha + "  " + archive.name + "\n", encoding="ascii")
                os.replace(archive, out / archive.name)
                os.replace(sums, out / sums.name)
                print(out / archive.name, sha)
        except (ValueError, OSError) as err:
            parser.error(str(err))


if __name__ == "__main__":
    main()
