"""Desktop routes. Drafts and reports are local even when playing in a room."""
from . import spire_map
from .common import BridgeError


def plan(ids, items, *, local):
    """Use a short opening, one or two forks, a blind draw and optional finale."""
    id_type = str if local else int
    if (not isinstance(ids, list) or not 3 <= len(ids) <= 12
            or not all(type(i) is id_type for i in ids)
            or len(set(ids)) != len(ids)):
        raise BridgeError("BAD_REQUEST", "请选择 3 至 12 部不同的影片")
    if not set(ids).issubset(item["id"] for item in items):
        raise BridgeError("SPIRE_MISSING", "影片已离开片单，请重新选择")
    layers = [{"kind": "watch", "ids": ids[:1]}]
    n = len(ids)
    first = 1
    for threshold in (4, 7):
        if n >= threshold:
            layers.append({"kind": "fork", "ids": ids[first:first + 2]})
            first += 2
    finale = n == 3 or n >= 6
    layers.append({"kind": "blind", "ids": ids[first:-1] if finale else ids[first:]})
    if finale:
        layers.append({"kind": "watch", "ids": ids[-1:]})
    return {"layers": layers}


def query(command, state, items, *, local):
    if command == {"op": "get"}:
        return state
    if command == {"op": "report"}:
        return {"markdown": spire_map.report(state, items)}
    if command.get("op") == "plan" and command.keys() == {"op", "ids"}:
        return plan(command["ids"], items, local=local)
    return None


def solo(bridge, command):
    if bridge._spire is None:
        bridge._spire = spire_map.Spire()
    before = bridge._spire.state()
    if command == {"op": "get"}:
        return before
    items = bridge.store.load()["items"]
    answer = query(command, before, items, local=True)
    if answer is not None:
        return answer
    result = bridge._spire.solo(command, items)
    if before != result:
        bridge.emit_entry("spire.updated", result)
    return result
