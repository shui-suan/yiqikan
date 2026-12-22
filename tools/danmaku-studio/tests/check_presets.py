"""用本仓库的插件市场和 ASS 排版器验证随附插件或浏览器导出物，无需联网或启动播放器。"""
import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STUDIO.parents[1] / "scripts/yiqikan"))
from yqk.common import BridgeError
from yqk.danmaku import to_ass
from yqk.market.service import Market
from yqk.market.state import active

PRESETS = {
    "local-lab.duo": ("双行弹幕", dict(size=50, duration=9, area=.12, opacity=.80), [0, 60], 120),
    "local-lab.sofa": ("客厅大字", dict(size=72, duration=12, area=.25, opacity=.95), [0, 86, 172], 259),
}


def check_layout(settings, rows, bottom):
    # 同时出现的弹幕排满所有轨道后，超出的那条应被丢弃。
    burst = [(0, 1, 25, 0xffffff, str(i)) for i in range(len(rows) + 1)]
    ass, kept, dropped = to_ass(burst, **settings)
    assert (kept, dropped) == (len(rows), 1)
    assert [int(y) for y in re.findall(r"\\move\(1920,(\d+),", ass)] == rows
    assert ass.count(f",0:00:{settings['duration']:02d}.00,D,") == kept
    fixed, kept, _ = to_ass([(0, 4, 25, 0xffffff, "底部固定")], **settings)
    assert kept == 1 and rf"\an2\pos(960,{bottom})" in fixed


def install(market, package):
    info, before = market.dispatch("inspect", dict(package=package))
    obj = info["manifest"]
    assert info["compatible"] and obj["id"] not in before["installed"]
    assert obj["kind"] == "danmaku" and obj["permissions"] == ["danmaku.style"]
    assert obj["version"] == "1.0.0"
    _, state = market.dispatch("install", dict(id=obj["id"], version=obj["version"],
                                              sha256=info["sha256"], grants=["danmaku.style"],
                                              package=package, revision=info["revision"]))
    assert active(state) == {"danmaku": obj["defaults"]}
    return obj


def check_exports(profile):
    market = Market(profile)
    samples = json.loads(sys.stdin.buffer.read())
    assert samples
    for sample in samples:
        obj = install(market, sample["text"])
        assert obj["id"].startswith("local-mix.d")
        _, kept, _ = to_ass([(0, 1, 25, 0xffffff, "A")] * 50, **obj["defaults"])
        assert kept == sample["rows"], (obj["name"], kept, sample["rows"])
    print(f"{len(samples)} 份离线导出包均已安装，ASS 轨道数与预览一致。")


def check_presets(profile, directory):
    market = Market(profile)
    for pid, (name, expected, rows, bottom) in PRESETS.items():
        obj = install(market, (directory / f"{name}.yqk.json").read_text(encoding="utf-8"))
        assert obj["id"] == pid and obj["name"] == name
        assert obj["author"] == "一起看 · 本地试验"
        market = Market(profile)
        detail, state = market.dispatch("detail", dict(id=pid))
        assert detail["enabled"] and not detail["issue"] and detail["source"] == "local"
        effects = active(state)
        assert effects == {"danmaku": expected}
        check_layout(effects["danmaku"], rows, bottom)
        print(f"{name}  轨道 {rows}  底部固定弹幕位置 {bottom}  通过")

    def check_enabled(pid):
        enabled, _ = market.dispatch("list", dict(filter="enabled"))
        assert [item["id"] for item in enabled["items"]] == [pid]

    duo, sofa = PRESETS
    check_enabled(sofa)
    _, state = market.dispatch("toggle", dict(id=duo, enabled=True))
    check_enabled(duo)
    assert active(state) == {"danmaku": PRESETS[duo][1]}
    _, state = market.dispatch("permissions", dict(id=duo, grants=[]))
    assert not active(state)
    try:
        market.dispatch("toggle", dict(id=duo, enabled=True))
    except BridgeError as exc:
        assert exc.code == "PERMISSION_REQUIRED"
    else:
        raise AssertionError("撤权后仍能启用")
    for pid in PRESETS:
        market.dispatch("uninstall", dict(id=pid))
    result, _ = Market(profile).dispatch("list", dict(filter="installed"))
    assert not result["issue"] and result["total"] == 0
    print("同类互斥、撤权与卸载通过。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--directory", type=Path, default=STUDIO, help="解压后的工坊目录")
    target.add_argument("--exports", action="store_true", help="通过标准输入读取工坊测试导出物")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        if args.exports:
            check_exports(temp)
        else:
            check_presets(temp, args.directory)
