"""Local sync health. No media, identities, endpoints, raw logs or room events."""
from .common import as_number, now


def _ms(value, low, high):
    number = as_number(value)
    return round(number * 1000) if number is not None and low <= number <= high else None


def _show(number):
    return "未测得" if number is None else f"{number} ms"


class SyncDiagnostics:
    """Counters follow this room through reconnects. RTT history belongs to the socket."""
    def __init__(self):
        self.stalls = self.jumps = self.trims = self.reconnects = 0
        self.retrying = False

    def snapshot(self, plugin, export):
        net = plugin.net
        connected = bool(plugin._in_room())
        phase = ("connected" if connected else "offline" if net is None else
                 "reconnecting" if self.retrying else "connecting")
        buffering = bool(connected and plugin._on_current() and not plugin._between_files
                         and (plugin.m.get("paused-for-cache") or plugin.bridge.seek_stalled is True))
        age = offset = rtt = jitter = None
        samples = ()
        if connected:
            samples = net.round_trips
            rtt = _ms(net.rtt, 0, 10)
            offset = _ms(net.offset, -1e12, 1e12)
            if len(samples) > 1:
                delta = sum(abs(b - a) for a, b in zip(samples, samples[1:]))
                jitter = _ms(delta / (len(samples) - 1), 0, 10)
            if plugin._room_clock_at is not None:
                age = _ms(now() - plugin._room_clock_at, 0, 86400)
        if not connected:
            hint = ("offline", "加入房间后可测量。") if net is None else ("waiting", "等待房间连接完成。")
        elif age is None or age > 5000:
            hint = ("stale", "房间时钟未更新，请检查网络，等连接恢复。")
        elif buffering:
            hint = ("buffering", "本机正在缓冲，持续卡顿可尝试降低画质。")
        elif jitter is None:
            hint = ("sampling", "正在测量往返时间。")
        elif jitter >= 60:
            hint = ("jitter", "网络时延波动较大，建议暂停后台下载或使用有线网络。")
        elif rtt is not None and rtt >= 250:
            hint = ("latency", "往返时间偏长，可尝试距离更近的房间服务器。")
        else:
            hint = ("normal", "暂未发现明显网络异常。")
        # Explicit allowlist only, including for the user-copyable summary.
        data = dict(v=1, status=phase, samples=len(samples), rtt_ms=rtt, jitter_ms=jitter,
                    clock_offset_ms=offset, clock_age_ms=age, buffering=buffering,
                    stalls=self.stalls, corrections=self.jumps + self.trims,
                    seek_corrections=self.jumps, rate_corrections=self.trims, reconnects=self.reconnects,
                    advice_code=hint[0], advice=hint[1])
        if export:
            data["text"] = (
                f"一起看 · 本机同步诊断（{phase}）\n"
                f"往返 {_show(rtt)}，抖动 {_show(jitter)}，样本 {len(samples)} 个\n"
                f"时钟差 {_show(offset)}，上次更新距今 {_show(age)}\n"
                f"缓冲中 {'是' if buffering else '否'}，缓冲 {self.stalls} 次，重连 {self.reconnects} 次\n"
                f"自动定位 {self.jumps} 次，调速 {self.trims} 次\n{hint[1]}")
        return data
