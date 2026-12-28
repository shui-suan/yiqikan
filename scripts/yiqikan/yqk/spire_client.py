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


def coop_query(command, state, items):
    """The default draft mirrors the selection. Only an explicit layout branches."""
    from . import coop_map
    if command == {"op": "get"}:
        return state
    if command == {"op": "report"}:
        return {"markdown": coop_map.report(state, items)}
    if command.get("op") != "plan":
        return None
    if command.keys() == {"op", "ids"} and isinstance(command["ids"], list) and len(command["ids"]) <= coop_map.MAX_LEVELS:
        rows = [dict(kind="watch", ids=[i]) for i in command["ids"]]
    elif command.keys() == {"op", "layers"}:
        rows = command["layers"]
    else:
        rows = None
    if not coop_map.valid_layers(rows):
        raise BridgeError("BAD_REQUEST", "请检查地图节点与影片编号")
    valid = {item["id"] for item in items}
    if any(i not in valid for row in rows for i in row["ids"]):
        raise BridgeError("COOP_MISSING", "影片已离开片单，请重新选择")
    return {"layers": rows}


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
