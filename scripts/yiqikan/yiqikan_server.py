# -*- coding: utf-8 -*-
"""Standalone yiqikan server, e.g. on a VPS:

    python3 yiqikan_server.py --port 8999 --password 你的密码

Only needs Python 3.8+ (standard library). Copy this file together with the
yqk folder.
"""
import argparse
import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from yqk.common import APP_VERSION, DEFAULT_PORT  # noqa: E402
from yqk.server import serve_forever  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="yiqikan server " + APP_VERSION)
    ap.add_argument("--host", default=None, help="listen address (default: all IPv4 and IPv6)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--password", default=os.environ.get("YIQIKAN_PASSWORD", ""),
                    help="server password (or env YIQIKAN_PASSWORD)")
    ap.add_argument("--motd", default="", help="message shown to people who join")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not args.password:
        logging.warning("no password set: anyone who knows the address can join")
    try:
        asyncio.run(serve_forever(args.host, args.port, args.password, args.motd))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
