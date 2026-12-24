# -*- coding: utf-8 -*-
"""Standalone encrypted room server, packaged as a standard-library zipapp."""
import argparse
import asyncio
import os
from pathlib import Path
import sys

from yqk.common import APP_VERSION, BridgeError
from yqk.room_transport import context, new_key, port_number
from yqk.server import Server


SERVICE = "一起看 v" + APP_VERSION + " 加密房间服务"


def load_code(path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_text(encoding="ascii").strip()
    code = new_key()
    with os.fdopen(fd, "w", encoding="ascii") as out:
        out.write(code + "\n")
    return code


async def run(options):
    port = port_number(options.port)
    tls = context(load_code(options.key_file), server=True)
    server = Server()
    await server.start(host=options.host, port=port, tls=tls)
    print(SERVICE + "已启动  %s  TCP %d" % (options.host, port), flush=True)
    print("连接码文件  %s  请保管好，仅发给可信的观影成员。" % options.key_file.resolve(), flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        server.say_goodbye("服务器关闭了房间")
        await server.stop()


def main():
    ap = argparse.ArgumentParser(description=SERVICE)
    ap.add_argument("--host", default="127.0.0.1", help="监听地址，默认只在本机运行")
    ap.add_argument("--port", default=8999, type=int, help="TCP 监听端口，默认 8999")
    ap.add_argument("--key-file", type=Path, default=Path("yiqikan-room.key"), help="连接码文件，首次启动自动生成")
    options = ap.parse_args()
    try:
        asyncio.run(run(options))
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, BridgeError) as exc:
        sys.exit("未能启动服务。%s" % exc)


if __name__ == "__main__":
    main()
