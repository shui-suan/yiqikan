"""Map events stay bounded and cannot carry sender-controlled identity or markup."""
from copy import deepcopy
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import map_signals as signals
from yqk.common import BridgeError, encode


TURN = "2e90c297ec197aee"
LAYERS = [dict(kind="watch", ids=[11]), dict(kind="fork", ids=[7, 2, 5]),
          dict(kind="blind", ids=[]), dict(kind="rest", ids=[]), dict(kind="finale", ids=[1])]
STROKE = dict(op="stroke", round=TURN, points=[[0, .12567], [1, 0]])
PING = dict(op="ping", round=TURN, level=2, choice=3)
CLEAR = dict(op="clear", round=TURN)


class Signals(TestCase):
    def setUp(self):
        self.board = signals.Signals()

    def invalid(self, request, seat=1):
        with self.assertRaises(BridgeError) as raised:
            self.board.make(request, LAYERS, seat)
        self.assertEqual(raised.exception.code, "BAD_REQUEST")

    def test_minimum_stroke_and_no_mutable_reference(self):
        source = deepcopy(STROKE)
        event = self.board.make(source, LAYERS, 50)
        source["points"][0][1] = .9
        self.assertEqual(event, dict(op="stroke", round=TURN, points=[[0, .1257], [1, 0]],
                                     seat=50, color=1, ttl_ms=8000))
        parsed = signals.read_event(event, LAYERS, TURN)
        self.assertEqual(parsed, event)
        event["points"][0][0] = .1
        self.assertEqual(parsed["points"][0], [0, .1257])

    def test_payload_budget(self):
        points = [[.12345678912345678, .8765432123456789] for _ in range(signals.MAX_POINTS)]
        request = dict(STROKE, points=points)
        event = self.board.make(request, LAYERS, 50)
        self.assertLessEqual(len(encode(request)), signals.MAX_REQUEST)
        self.assertLessEqual(len(encode(event)), signals.MAX_EVENT)
        self.assertEqual(signals.read_event(event, LAYERS, TURN), event)
        self.invalid(dict(STROKE, points=points + [[0, 1]]))
        with patch.object(signals, "MAX_REQUEST", len(encode(request)) - 1):
            self.invalid(request)
        with patch.object(signals, "MAX_EVENT", len(encode(event)) - 1):
            self.assertIsNone(signals.read_event(event, LAYERS, TURN))
            self.assertIsNone(self.board.make(request, LAYERS, 50))

    def test_only_finite_unit_pairs(self):
        for coord in (False, -1, 1.00001, "0", None, [], {}, 10**4000, float("nan"),
                      float("inf"), float("-inf")):
            self.invalid(dict(STROKE, points=[[0, 1], [coord, 1]]))
        for points in (None, {}, [], [[1, 1]], [[0, 1], [1]], [[0, 1], [1, 2, 3]], "01", [0, 1]):
            self.invalid(dict(STROKE, points=points))

    def test_only_current_nodes_no_hidden_indices(self):
        for level, count in enumerate((1, 3, 1, 1, 1), 1):
            args = dict(PING, level=level, choice=count)
            self.assertEqual(signals.validate(args, LAYERS), "ping")
            self.invalid(dict(args, choice=count + 1))
        for key in ("level", "choice"):
            for v in (None, True, "1", 1.0, [], 0, -1, 6):
                self.invalid(dict(PING, **{key: v}))
        hidden = [dict(kind="blind", ids=[1, 2, 3])]
        self.assertRaises(BridgeError, signals.validate, dict(PING, level=1, choice=2), hidden)
        self.assertRaises(BridgeError, signals.validate, CLEAR, [])
        self.assertRaises(BridgeError, signals.validate, dict(PING, level=1), [None])

    def test_no_extra_or_spoofed_fields(self):
        for seat in (None, False, -1, 0, 51, 1., "2"):
            self.invalid(CLEAR, seat)
        for msg in (None, [], {}, dict(PING, op="vote"), dict(CLEAR, op=[]), dict(CLEAR, choice=1),
                    dict(PING, round="0"*15), dict(STROKE, round="X"*16), dict(STROKE, round=[])):
            self.invalid(msg)
        for field in ("seat", "color", "ttl_ms", "html", "script", "text", "sid"):
            for msg in (PING, CLEAR, STROKE):
                self.invalid(dict(msg, **{field: "<script>"}))
        self.assertEqual(self.board.seats, {})

    def test_receiver_drops_stale_or_malformed_wire(self):
        event = self.board.make(PING, LAYERS, 1)
        self.assertEqual(event, dict(PING, seat=1, color=0, ttl_ms=1500))
        self.assertEqual(signals.read_event(event, LAYERS, TURN), event)
        self.assertIsNone(signals.read_event(event, LAYERS, "0"*16))
        for change in (dict(color=False), dict(seat=True), dict(seat=0), dict(seat=51), dict(color=3),
                       dict(op="fake"), dict(ttl_ms=1500.), dict(ttl_ms=50000), dict(html="<i>"),
                       dict(level=1), dict(choice=4), dict(points=[])):
            self.assertIsNone(signals.read_event(dict(event, **change), LAYERS, TURN))
        stroke = self.board.make(STROKE, LAYERS, 1)
        self.assertIsNone(signals.read_event(dict(stroke, points=[[1., 0], [0, 1.5]]), LAYERS, TURN))
        self.assertIsNone(signals.read_event(dict(stroke, points=STROKE["points"]), LAYERS, TURN))
        self.assertIsNone(signals.read_event(None, LAYERS, TURN))

    @patch.object(signals, "now", return_value=20.)
    def test_rate_per_seat_per_kind_and_recovery(self, clock):
        for payload, burst in ((STROKE, 3), (PING, 2), (CLEAR, 2)):
            for _ in range(burst):
                self.assertIsNotNone(self.board.make(payload, LAYERS, 1))
            self.assertIsNone(self.board.make(payload, LAYERS, 1))
            self.assertIsNotNone(self.board.make(payload, LAYERS, 2))
        clock.return_value += .101
        self.assertIsNotNone(self.board.make(STROKE, LAYERS, 1))
        self.assertIsNone(self.board.make(PING, LAYERS, 1))
        clock.return_value += .9
        self.assertIsNotNone(self.board.make(PING, LAYERS, 1))
        self.assertEqual(self.board.make(CLEAR, LAYERS, 1), dict(CLEAR, seat=1, color=0, ttl_ms=0))

    @patch.object(signals, "now", return_value=10.)
    def test_room_fanout_budget_and_room_isolation(self, clock):
        for payload, burst in ((STROKE, 10), (PING, 8), (CLEAR, 8)):
            self.board.reset()
            sent = sum(self.board.make(payload, LAYERS, seat) is not None for seat in range(1, 51))
            self.assertEqual(sent, burst)
            self.assertIsNotNone(signals.Signals().make(payload, LAYERS, 1))
            clock.return_value += 1
            self.assertIsNotNone(self.board.make(payload, LAYERS, 1))


if __name__ == "__main__":
    main()
