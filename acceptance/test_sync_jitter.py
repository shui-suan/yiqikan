"""Deterministic room jitter, decoder delays and policy races, no external sites.

Run python acceptance/test_sync_jitter.py. To compare an earlier checkout, copy
this file into its acceptance/ directory and run with --measure-only there.
All times are simulated. Polling uses the real desktop synchronizer, NetClient
pong filter and room clock. Decoder and wire delivery times are synthetic.
"""
import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
import random
import statistics
import sys
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.netclient import NetClient
from yqk.plugins.sync import SyncPlugin
from yqk.server import Room


class Decoder:
    path = ""

    def __init__(self, clock, rng):
        self.now = clock
        self.rng = rng
        self.pos = 30.0
        self.wait_until = self.moving = 0
        self.landings = 0
        self.props = {"speed": 1.0, "pause": False, "duration": 300, "paused-for-cache": False}

    async def command(self, cmd, position, mode):
        assert (cmd, mode) == ("seek", "absolute")
        self.pos = position
        self.wait_until = self.now() + self.rng.uniform(3.8, 4.2)
        self.landings += 1

    async def get(self, key):
        return self.pos if key == "time-pos" else self.props.get(key)

    async def set(self, key, value):
        self.props[key] = value
        return True


async def session(seed, base, spread):
    t = 1000.0
    start = t
    clock = lambda: t
    ctx = Mock()
    b = ctx.bridge
    b.cfg.str.return_value = "guest"
    b.cfg.bool.return_value = False
    b.cfg.list.return_value = []
    b.mpv = mpv = Decoder(clock, random.Random(seed))
    b.m = mpv.props
    b.sleep_timer.for_entry.return_value = b.is_substitute.return_value = False
    b._quality.active = b.loading = None
    b.live_window.live = b.seek_stalled = False
    rng = random.Random(seed + 100)
    shift = 7200.0
    room = Room("isolated")
    room.current = 1
    room.items = [{"kind": "file", "id": 1, "name": "test.mkv"}]
    room.pos, room.at, room.paused = mpv.pos, t + shift, False
    sync = SyncPlugin()
    with ExitStack() as stack:
        for name in ("plugins.sync", "netclient", "plugins.catchup"):
            stack.enter_context(patch("yqk." + name + ".now", new=clock))
        await sync.on_enable(ctx)
        sync._desktop = sync.joined = sync.entered = sync.synced = True
        sync.net = net = NetClient("", 0, "", "", "", "", None, None)
        net.connected = True
        sync.items = room.items
        sync.current = sync.loaded_item = 1
        sync.owner = "owner"
        sync._room_session = "first"
        def wire():
            # Independent uplink and downlink. Bound their sum as an RTT.
            return rng.uniform(base-spread, base+spread) * .0005
        def ping():
            up, down = wire(), wire()
            net._on_pong(dict(c=t-up-down, s=t+shift-down))
        for _ in range(5):
            ping()
        sync._take_state(room.state_msg(t + shift, "snapshot"))
        positions = []
        blocked = 0
        beat = 1 + wire()
        for step in range(1, 1801):
            t = start + step * .05
            previous = mpv.props["paused-for-cache"]
            if not previous and not mpv.props["pause"]:
                mpv.pos += .05 * mpv.props["speed"]
                mpv.moving += .05
            rel = t - start
            stalled = (3 <= rel < 7 or 50 <= rel < 54 or 35 <= rel < 35.8
                       or 78 <= rel < 78.8 or t < mpv.wait_until)
            if stalled != previous:
                mpv.props["paused-for-cache"] = stalled
                await sync._on_prop("paused-for-cache", stalled, previous)
                if not stalled:
                    await sync._on_restart()
            if step % 100 == 0:
                ping()
            if rel >= beat:
                sent = start + int(beat) + shift
                await sync._on_server(dict(room.state_msg(sent, "sync"), t="sync"))
                beat = int(beat) + 1 + wire()
            # A previously-authorized request reached the server just after
            # the room owner took control. No newer revision is forthcoming.
            if step == 600:
                sync.pending_ctl = (sync.rs["rev"], t + 3, 90)
                sync._on_members(dict(control_mode="host", owner=sync.owner, members=[]))
                await sync._on_server(dict(t="error", code="forbidden"))
            if 600 <= step < 660 and sync.pending_ctl and t < sync.pending_ctl[1]:
                blocked += .05
            if rel > 88:
                positions.append(abs(room.pos_now(t + shift) - mpv.pos))
        return mpv.landings, mpv.moving, statistics.mean(positions), blocked


async def measure():
    for base, spread in ((250, 80), (500, 160)):
        cases = [await session(i, base, spread) for i in range(12)]
        jumps, moving, drift, blocked = zip(*cases)
        print(json.dumps(dict(rtt_ms=[base-spread, base+spread], cases=len(cases), seconds=90,
                              mean_seeks=statistics.mean(jumps), max_seeks=max(jumps),
                              min_playing_seconds=round(min(moving), 2),
                              worst_final_mean_error_ms=round(max(drift)*1000, 1),
                              revoked_command_block_ms=round(max(blocked)*1000))))
        if "--measure-only" not in sys.argv:
            assert max(jumps) <= 2, jumps
            assert min(moving) >= 70, moving
            assert max(drift) < .30, drift
            assert not any(blocked), blocked


if __name__ == "__main__":
    asyncio.run(measure())
