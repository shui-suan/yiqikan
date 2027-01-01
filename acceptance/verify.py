"""Run selected Test18 checks from a clean tree. See acceptance/README.md.

Runs each program in a fresh process. Never registers an extension or sends
real mouse input. Only 'online' opts into live video sites.
Use only local archives built from trusted sources. SHA files detect mix-ups,
not an untrusted publisher.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-B", "-X", "utf8", "-u"]
DEFAULT_TIMEOUT = 900  # The desktop-ui browser suite alone can take more than five minutes.
GROUPS = ("core", "market", "room", "web", "player", "host", "single", "dual", "upgrade", "online")
CORE = """party series_memory spoiler room_live media_repair room_relay relay_service diary diary_posters diary_moments reunion episode_match presence watch_journal avatar ballot spire_map spire_client coop_map map_signals public_titles queue_titles social server_ops browser_send register_host local_tracks profile_backup doctor bili_parts bookmark_control bookmarks bridge buffered_until capacity catchup comments contention danmaku danmaku_session dock dock_loop
components flat_series history hold host_resume library live loading netclient packaging panel_events personal_trash queue_tidy room_next player_adapter preferences preview
spotlight posters public_posters
lan_rooms webdav private_library dav_queue dav_subtitles library_sites next_episode loudness
public_list queue_labels quality recovery replay replay_format replay_session series series_queue room_actions room_clock room_files room_hall room_reports seek_burst seek_undo nitro sync_resilience room_diagnostics clean_test_dirs sync_buffer server_perf shortlinks sleep_timer auto_next audio_stall subtitle_room slow_media source_offset start_alignment substitute tracks local_inputs playback_tools shield verify"""


def programs(group, env):
    def test(name, *args):
        return name, [*PY, "tests/test_" + name + ".py", *args], {}

    def accept(name, *args):
        return name, [*PY, "acceptance/test_" + name + ".py", *args], {}

    def desktop(name, *args):
        return accept("desktop_" + name, *args)

    if group == "core":
        for name in CORE.split():
            yield test(name)
        yield accept("privacy")
    if group == "market":
        yield "index", [*PY, "tools/build_market.py", "--check"], {}
        for name in ("market", "market_avatar", "market_tools", "market_transport", "market_seekbar", "market_presets"):
            yield test(name)
    if group == "room":
        yield accept("room_transport")
        yield test("integration")
        yield "lag120", test("integration")[1], {"YQK_LATENCY": "0.12"}
        yield test("multi", "--strict")
    if group == "web":
        for name in ("bridge.test.mjs", "browser-send.test.mjs", "browser-panel.cjs", "desktop-ui.cjs", "remote-ui.cjs", "avatar-market.cjs",
                     "avatar-studio.cjs", "wardrobe.cjs", "hall-deck.cjs", "hall-figures.cjs", "hall-scene.cjs", "together.cjs", "footprints.cjs", "organize.cjs", "shield.cjs", "mood.cjs", "foley.cjs", "spoiler.cjs", "bingo.cjs", "intermission.cjs", "countdown.cjs", "roll.cjs", "skip.cjs", "clips.cjs", "ticket.cjs", "diary-moments.cjs", "wave.cjs", "laser.cjs", "recap.cjs", "replay-studio.cjs"):
            yield name, ["node", "--test", "--test-reporter=spec", "acceptance/" + name], {}
    if group == "player":
        yield "lua", [env["YQK_MPV"], "--no-config", "--idle=yes", "--vo=null", "--ao=null",
                      "--script=tests/run_lua_in_mpv.lua"], {}
        yield test("native_host")
        yield accept("browser_portable")
        yield accept("room_stall")
        yield accept("sync_jitter")
        yield accept("seek_undo")
        yield accept("playback_tools")
        yield accept("nitro")
        yield accept("ballot")
        yield accept("spire")
        yield accept("spire_eof")
        yield accept("coop_map")
        yield accept("spotlight")
        yield accept("posters")
        yield accept("lan_join")
        yield accept("host_resume")
        yield accept("library_playback")
        yield accept("loudness")
        yield accept("social")
        yield accept("room_extras")
        yield accept("room_relay")
        yield accept("media_repair")
        yield accept("quality_network")
        yield accept("watch_cache")
        yield accept("sleep_timer")
        yield accept("auto_next")
        yield accept("bookmarks")
        yield accept("replay_playback")
        yield accept("series_room")
        yield accept("source_alignment")
        yield accept("tracks")
        yield accept("local_tracks")
        yield accept("room_live")
        yield accept("live_platforms")
        yield accept("market_playback")
        yield accept("video_presets")
        yield accept("hall_playback")
        yield accept("preview")
        yield "real_mpv", accept("player")[1], {"YQK_QUALITY_TEST": "1", "YQK_WATCH_TEST": "1"}
    if group == "host":
        yield "library_sites", [*PY, "desktop/host/tests/test_library_sites.py"], {}
        yield "frame_clipboard", [*PY, "desktop/host/tests/test_frame_clipboard.py"], {}
        yield "public_lists", [*PY, "desktop/host/tests/test_public_lists.py"], {}
        yield "folder_picker", [*PY, "desktop/host/tests/test_folder_picker.py"], {}
        yield "folder_drop", [*PY, "desktop/host/tests/test_folder_drop.py"], {}
        yield desktop("media_drop")
        yield "desktop_media_drop_dual", desktop("media_drop", "--dual")[1], {}
        yield "replay_files", [*PY, "desktop/host/tests/test_replay_files.py"], {}
        yield "player_choice", [*PY, "desktop/host/tests/test_player_choice.py"], {}
        yield "update_download", [*PY, "desktop/host/tests/test_update_download.py"], {}
        yield "update_worker", [*PY, "desktop/host/tests/test_update_worker.py"], {}
        yield "component_files", [*PY, "desktop/host/tests/test_component_files.py"], {}
        yield "browser_link", [*PY, "desktop/host/tests/test_browser_link.py"], {}
        yield "setup_engines", [*PY, "tests/test_setup_engines.py"], {"YIQIKAN_TEST_MPV": env["YQK_MPV"]}
        yield "window", [*PY, "desktop/host/tests/test_window.py"], {}
        yield accept("surface_input")
        yield desktop("controls")
        yield accept("desktop")
    if group == "dual":
        for name in ("launch", "dual", "market", "market_ux", "catalog", "seekbar", "preview", "hall", "library", "capacity", "share"):
            yield desktop(name)
        yield desktop("engine")
        yield desktop("drop")
        yield desktop("url", "--formats")
        yield desktop("recovery", "--limit")
        yield accept("hall_peers")
        yield accept("desktop_wardrobe")
        yield desktop("live")
        yield desktop("sleep")
        yield desktop("marks")
        yield desktop("align")
        yield desktop("replay")
        yield desktop("series")
        yield desktop("ballot")
        yield desktop("metro")
        yield desktop("social")
        yield desktop("together")
        yield desktop("wave")
        yield desktop("moments")
        yield desktop("ergonomics")
        yield desktop("capsules")
        yield desktop("premiere")
        yield desktop("party")
        yield desktop("cinema")
        yield desktop("relay")
        yield desktop("ending")
        yield desktop("spot")
        yield desktop("title")
        yield desktop("tools")
        yield desktop("links")
        yield desktop("local")
        yield desktop("subtitle_room")
    if group == "single":
        yield "desktop_premiere_single", desktop("premiere", "--single")[1], {}
        yield "desktop_party_single", desktop("party", "--single")[1], {}
        yield "desktop_capsules_single", desktop("capsules", "--single")[1], {}
        yield "desktop_cinema_single", desktop("cinema", "--single")[1], {}
        yield "desktop_ergonomics_single", desktop("ergonomics", "--single")[1], {}
        yield accept("server_package")
        yield accept("portable_doctor")
        yield desktop("browse", "--zip")
        yield desktop("drop")
        for args in ("--actions", "--hold", "--catchup", "--server", "--server --wrong-key", "--map --deferred"):
            yield "room " + args, desktop("room", "--zip", *args.split())[1], {}
        for args in ("--formats", "--interrupted", "--personal-retry", "--room --retry"):
            yield "url " + args, desktop("url", *args.split())[1], {}
    if group == "upgrade":
        yield desktop("upgrade")
    if group == "online":
        yield desktop("comments", "--online")
        yield desktop("url", "--bili", "--quality", "--preset", "--stress")


def check_zip(path):
    with path.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if path.with_suffix(".zip.sha256").read_text(encoding="ascii").split() != [actual, path.name]:
        raise ValueError(f"请检查 {path.name} 和对应 .sha256")
    return actual


def stage(folder, mode, work, hashes, tools=False):
    if not folder:
        raise ValueError("缺少 --" + mode + " 指向的本地 ZIP 目录")
    path = folder / "Yiqikan-Win64-UI-Test18.zip"
    hashes[mode] = check_zip(path)
    if mode == "single":
        hashes["server"] = check_zip(folder / "Yiqikan-Server-Test18.zip")
    with ZipFile(path) as z:
        config = json.loads(z.read(path.stem + "/desktop.json"))
        if (config.get("windows") == "dual") != (mode == "dual"):
            raise ValueError(f"{mode} 目录中的单双窗口配置不匹配")
        if tools:
            files = ("Yiqikan.exe", "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
                     "WebView2Loader.dll", "app/mpv.exe", "app/yt-dlp.exe", "media/SyncCheck.mkv")
            for rel in files:
                dest = work / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(path.stem + "/" + rel) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
    return str(folder)


def record(path, report):
    if not path:
        return
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        partial = Path(f.name)
        json.dump(report, f, indent=2)
        f.write("\n")
    try:
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def run_program(cmd, *, cwd, env, timeout, browser=False):
    if os.name == "nt":
        if __package__:
            from .windows_job import run as guarded_run
        else:
            from windows_job import run as guarded_run
        return guarded_run(cmd, cwd=cwd, env=env, timeout=timeout, browser=browser)
    return subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, timeout=timeout,
                          stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")


def run(args, temp, report):
    groups = set(args.groups)
    env = {k: v for k, v in os.environ.items() if not k.startswith("YQK_")}
    env.pop("PYTHONOPTIMIZE", None)
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", YQK_PYTHON=sys.executable)
    hashes = report["sha256"]
    # desktop_live generates its loopback HLS stream with the bundled mpv,
    # even when dual is run separately from the player and host suites.
    tools = bool(groups & {"host", "player", "dual"})
    dual = single = None
    if groups & {"dual", "upgrade"} or (tools and args.dual):
        dual = stage(args.dual, "dual", temp, hashes, tools)
    if groups & {"single", "online"} or (tools and not dual):
        single = stage(args.single, "single", temp, hashes, tools and not dual)
    if tools:
        env.update(YQK_TEST_BIN=str(temp), YQK_MPV=str(temp / "app/mpv.exe"),
                   YQK_CHECK_VIDEO=str(temp / "media/SyncCheck.mkv"))
    if "upgrade" in groups:
        if not args.previous:
            raise ValueError("升级测试需要 --previous 指向旧包目录")
        prior = args.previous / "Yiqikan-Win64-UI-Test15.zip"
        if (args.previous / "Yiqikan-Win64-UI-Test18.zip").exists():
            raise ValueError("旧包目录不应包含当前版 Test18")
        hashes["previous"] = check_zip(prior if prior.is_file() else args.previous / "Yiqikan-Win64-UI-Test14.zip")
        env["YQK_PREVIOUS"] = str(args.previous)
    for group in dict.fromkeys(args.groups):
        scope = env.copy()
        if group in ("single", "online"):
            scope["YQK_RELEASES"] = single
        if group in ("dual", "upgrade"):
            scope["YQK_RELEASES"] = dual
        for name, cmd, extra in programs(group, scope):
            report["running"] = dict(group=group, name=name)
            record(args.report, report)
            t = time.monotonic()
            print(f"{group}/{name}", end=" ", flush=True)
            limit = getattr(args, "timeout", DEFAULT_TIMEOUT)
            browser = (group, name) == ("player", "native_host")
            child_env = {**scope, **extra}
            if browser:
                # The native host test creates a portable mpv which can outlive
                # its browser. Let the outer driver clean it after job teardown.
                child_env.update(TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp))
            try:
                result = run_program(cmd, cwd=ROOT, env=child_env, timeout=limit, browser=browser)
            except subprocess.TimeoutExpired as err:
                report["results"].append(dict(group=group, name=name, status="timeout", exit=None,
                                              seconds=round(time.monotonic() - t, 3)))
                print("timeout", limit, "s", flush=True)
                if err.stdout:
                    print(err.stdout.decode("utf-8", "replace"), flush=True)
                continue
            elapsed = round(time.monotonic() - t, 3)
            skipped = re.search(r"OK \(skipped=[1-9]|^ℹ skipped [1-9]|mpv not found, second part skipped",
                                result.stdout, re.M)
            status = "failed" if result.returncode else "skipped" if skipped else "passed"
            print(status, elapsed, "s", flush=True)
            report["results"].append(dict(group=group, name=name, status=status,
                                          exit=result.returncode, seconds=elapsed))
            if args.verbose or status != "passed":
                print(result.stdout, flush=True)
    report.update(running=None, complete=True)
    record(args.report, report)
    return bool(report["results"]) and all(row["status"] == "passed" for row in report["results"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("groups", nargs="+", choices=GROUPS)
    for option in ("single", "dual", "previous"):
        parser.add_argument("--" + option, type=lambda s: Path(s).resolve(), help="含 ZIP 和校验文件的目录")
    parser.add_argument("--report", type=Path, help="新建不含路径和原始日志的 JSON 进度报告")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="单个测试程序超时秒数（默认 %(default)s）")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("超时秒数必须为正数")
    if sys.version_info < (3, 13):
        parser.error("验收工具需要 Python 3.13 或以上版本")
    report = dict(groups=list(dict.fromkeys(args.groups)), sha256={}, results=[], complete=False)
    try:
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.touch(exist_ok=False)
            record(args.report, report)
        with tempfile.TemporaryDirectory(prefix="yqk-check-") as work:
            # Make abandoned test fixtures distinguishable from user files.
            marker = Path(work) / ".yiqikan-verify-v1"
            marker.write_text(Path(work).name, encoding="ascii")
            success = run(args, Path(work), report)
    except (OSError, KeyError, ValueError, BadZipFile) as err:
        parser.error(str(err))
    print(len(report["results"]), "programs,", sum(r["status"] == "passed" for r in report["results"]), "passed")
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
