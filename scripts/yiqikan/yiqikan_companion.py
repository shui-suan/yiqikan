# -*- coding: utf-8 -*-
"""Companion process started by main.lua. Not meant to be run by hand."""
import argparse
import asyncio
import logging
import logging.handlers
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

if sys.version_info < (3, 8):
    if sys.stderr:
        sys.stderr.write("yiqikan 需要 Python 3.8 或更新版本，当前是 %s\n" % sys.version.split()[0])
    sys.exit(2)

from yqk.config import Config  # noqa: E402
from yqk.bridge import Bridge  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ipc", required=True)
    ap.add_argument("--conf", default="")
    ap.add_argument("--lua", default="yiqikan")
    ap.add_argument("--script-dir", default=HERE)
    ap.add_argument("--log", default="")
    ap.add_argument("--external", choices=("vlc", "mpc-hc", "mpc-be"))
    ap.add_argument("--recover", action="store_true")
    args = ap.parse_args()

    log_path = args.log or os.path.join(args.script_dir, "yiqikan.log")
    handler = logging.handlers.RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=1,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    from yqk import winapi
    winapi.set_dpi_aware()

    cfg = Config.load(args.conf)
    if args.recover:
        # The old room session is gone. Never assume the current media is shared.
        for key in ("auto_connect", "server_autostart", "share_opened_files"):
            cfg.set(key, "no")
    logging.getLogger("yiqikan").info("companion start, python %s, ipc %s, conf %s",
                                      sys.version.split()[0], args.ipc, args.conf)

    async def amain():
        # built inside the running loop (Python 3.8/3.9 bind asyncio objects
        # to the loop that exists when they are created)
        adapter = None
        if args.external:
            import threading
            from yqk.player_adapter import ExternalAdapter
            from yqk.remote_players import create_remote
            path = os.environ.pop("YQK_EXTERNAL_PLAYER")
            adapter = ExternalAdapter(args.ipc, args.external, lambda: create_remote(args.external, path))
            loop = asyncio.get_running_loop()

            def watch_parent():
                # The owning host alone has the write handle. EOF also closes
                # the player after a host crash, without polling process IDs.
                try:
                    os.read(sys.stdin.fileno(), 1)
                finally:
                    if not loop.is_closed():
                        loop.call_soon_threadsafe(adapter.close)

            threading.Thread(target=watch_parent, daemon=True).start()
        try:
            await Bridge(args.ipc, cfg, lua_name=args.lua, script_dir=args.script_dir,
                         control=True, adapter=adapter).run()
        finally:
            if adapter:
                await adapter.shutdown()

    try:
        asyncio.run(amain())
    except ConnectionError as e:
        logging.getLogger("yiqikan").error("%s", e)
        if sys.stderr:
            sys.stderr.write("%s\n" % e)
        sys.exit(1)
    except Exception:
        if args.external:
            logging.getLogger("yiqikan").error("external playback unavailable")
            sys.exit(2)
        logging.getLogger("yiqikan").exception("companion crashed")
        raise


if __name__ == "__main__":
    main()
