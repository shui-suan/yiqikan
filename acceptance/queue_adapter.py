"""验收专用。用真实 QueueStore 处理一条临时队列请求，不启动原生宿主或播放器。"""
import json
import os
from pathlib import Path
import sys

SRC = Path(os.environ.get("YQK_SOURCE") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(SRC / "scripts" / "yiqikan"))

from yqk import queue_store
from yqk.common import BridgeError


def main():
    root = Path(sys.argv[1]).resolve(strict=True)
    if not root.name.startswith("yqk-accept-"):
        raise ValueError("仅可对验收临时目录运行")
    os.environ["YQK_RUNTIME_DIR"] = str(root)
    message = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    result = dict(v=1, kind="res", id=message["id"], ok=True, data=None, error=None)
    try:
        store = queue_store.QueueStore(str(root))
        result["data"] = queue_store.handle(store, message["type"], message["payload"])
    except BridgeError as exc:
        result.update(ok=False, error=exc.as_dict())
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
