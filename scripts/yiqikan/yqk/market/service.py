"""Local marketplace commands. No player objects, network tokens or video data."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from .. import avatar
from ..common import MAX_LINE, BridgeError
from . import schema as s
from .catalog import Catalog
from .state import BLOCKED, LocalState, enable, make_release, metadata, options

PAGE = 12
THEME_PRESETS = ("yiqikan.night", "yiqikan.matcha", "yiqikan.sakura", "yiqikan.ink", "yiqikan.velvet")
ACTIONS = ("activate", "install", "update", "toggle", "permissions", "settings", "configure",
           "rollback", "uninstall", "repair")


def bad(text="插件请求无效"):
    raise BridgeError("BAD_REQUEST", text)


def conflict():
    raise BridgeError("STALE", "插件信息有变，请重新查看详情")


def _check_local(item, catalog):
    group = catalog.get(item["id"])
    if group and (item["version"] not in group or s.digest(group[item["version"]]) != s.digest(item)):
        raise BridgeError("CONFLICT", "该标识已在市场中使用，离线包与市场版本不一致")


def _package(data, catalog):
    item = s.package(data)
    _check_local(item, catalog)
    return item


def _versions(group):
    return sorted(group.values(), key=lambda obj: s.version(obj["version"]), reverse=True)


def _group(pid, catalog, row):
    """An offline-only install never inherits the identity of a new feed entry."""
    group = catalog.get(pid, {})
    if row:
        item = metadata(row)
        local = group.get(item["version"])
        if ((row["source"] == "local" and local is None)
                or (local is not None and row["release"]["sha256"] != s.digest(local))
                or any(obj["kind"] != item["kind"] or obj["author"] != item["author"]
                       for obj in group.values())):
            return {}
    return group


def _latest(group):
    ordered = _versions(group)
    return next((it for it in ordered if s.compatible(it)), ordered[0] if ordered else None)


def _summary(pid, catalog, row):
    latest = _latest(_group(pid, catalog, row))
    installed = metadata(row) if row else None
    item = installed or latest
    update = (installed and latest and s.compatible(latest)
              and s.version(latest["version"]) > s.version(installed["version"]))
    return dict(id=pid, kind=item["kind"], name=item["name"], author=item["author"],
                **s.placement(item["kind"]),
                sha256=row["release"]["sha256"] if row else s.digest(item),
                permissions=item["permissions"],
                description=item["description"], version=item["version"],
                compatible=s.compatible(item), installed=bool(row),
                enabled=bool(row and row["enabled"] and s.compatible(item)),
                needs_grant=bool(row and set(row["grants"]) != set(item["permissions"])),
                source=row["source"] if row else "catalog",
                update=latest["version"] if update else None)


def _fold(value):
    import unicodedata
    return unicodedata.normalize("NFKC", value).casefold()


def _preset_settings(info, catalog, installed):
    """An offline lookalike must not acquire the built-in label by ID alone."""
    pid = info["id"]
    if pid not in THEME_PRESETS or info["kind"] != "theme" or info["author"] != "一起看":
        return None
    item = catalog.get(pid, {}).get(info["version"])
    if not item or (pid in installed and s.digest(item) != info["sha256"]):
        return None
    return options(installed[pid]) if pid in installed else item["defaults"]


def _theme_card(items, settings):
    # Use the earliest result's position even when an update belongs to a
    # different preset. Switching the active color should not move the card.
    members = {row["id"]: row for row in items if row["id"] in settings}
    ordered = [members[pid] for pid in THEME_PRESETS if pid in members]
    primary = max(ordered, key=lambda row: (row["enabled"], bool(row["update"]),
                                            row["installed"], row["compatible"]))
    presets = [dict(row, settings=settings[row["id"]]) for row in ordered]
    first = next(iter(members))
    result = []
    for row in items:
        if row["id"] == first:
            result.append(dict(primary, presets=presets))
        elif row["id"] not in members:
            result.append(row)
    return result


@lru_cache(maxsize=32)
def _thumbnail(png, edge):
    return avatar.inspect(png, preview_edge=edge)["thumbnail"]


def _portraits(result, installed, catalog):
    # One page per bridge message. A 48x48 indexed PNG with at most 65
    # palette entries takes < 3700 base64 bytes even with incompressible
    # pixels. Keep room for the response envelope and worst-case UTF-8.
    page = result["items"]
    count = sum(info["kind"] == "avatar" for info in page)
    if not count:
        return
    edge = 48 if len(s.encode(result)) + count * 3700 < MAX_LINE - 1024 else 40
    for i, info in enumerate(page):
        if info["kind"] != "avatar":
            continue
        pid = info["id"]
        item = metadata(installed[pid]) if pid in installed else catalog[pid][info["version"]]
        # Never mutate a cached summary. Installed offline copies may have
        # the same ID as an unrelated entry on a newer public feed.
        page[i] = dict(info, thumbnail=_thumbnail(item["png"], edge))


def _list(payload, state, catalog, summaries):
    query, category = payload.get("query", ""), payload.get("category", "all")
    only, offset = payload.get("filter", "all"), payload.get("offset", 0)
    section = payload.get("section", "all")
    group_themes = payload.get("group_themes", False)
    thumbnails = payload.get("thumbnails", False)
    settings = payload.get("settings", False)
    if (not isinstance(query, str) or len(query) > 128 or type(offset) is not int or offset < 0
            or type(group_themes) is not bool or type(thumbnails) is not bool or type(settings) is not bool
            or section not in ("all", *s.SECTIONS)
            or category not in ("all", *s.PERMISSIONS)
            or only not in ("all", "installed", "enabled", "disabled", "updates")):
        bad()
    terms = _fold(query).split() if query else ()
    installed = state["installed"]
    items = []
    presets = {}
    updates = 0
    # Always describe the whole inventory, even on a search result or a
    # later page. Do not expose images, filenames or settings in the overview.
    sections = {key: dict(total=0, installed=0, enabled=0, updates=0) for key in s.SECTIONS}
    active, slots = {}, {}
    for pid in sorted(catalog.keys() | installed.keys()):
        searchable = None
        if pid in installed:
            info = _summary(pid, catalog, installed[pid])
        else:
            if pid not in summaries:
                summaries[pid] = (_summary(pid, catalog, None), None)
            info, searchable = summaries[pid]
        counts = sections[info["section"]]
        counts["total"] += 1
        counts["installed"] += int(info["installed"])
        counts["enabled"] += int(info["enabled"])
        counts["updates"] += int(bool(info["update"]))
        updates += int(bool(info["update"]))
        if info["enabled"] and info["slot"] is not None:
            active[info["kind"]] = info["name"]
            slots[info["slot"]] = {k: info[k] for k in ("id", "kind", "name")}
        if (section not in ("all", info["section"])
                or (only == "installed" and not info["installed"])
                or (only == "updates" and not info["update"])
                or (only == "enabled" and not info["enabled"])
                or (only == "disabled" and (not info["installed"] or info["enabled"]))
                or category not in ("all", info["kind"], info["slot"])):
            continue
        colors = _preset_settings(info, catalog, installed) if group_themes else None
        if terms:
            # Normalize display text for searching only. Do not change IDs,
            # manifests, or the spelling that the author published.
            if searchable is None:
                searchable = _fold(" ".join(info[k] for k in ("id", "author", "name", "description")))
                if pid not in installed:
                    summaries[pid] = (info, searchable)
            if colors is not None:
                searchable += " 内置主题配色"
            if any(term not in searchable for term in terms):
                continue
        if colors is not None:
            presets[pid] = colors
        items.append(info)
    items.sort(key=lambda row: (not row["update"], not row["compatible"], row["id"]))
    if presets:
        items = _theme_card(items, presets)
    avatars = sections["avatars"]["installed"]
    capacity = dict(plugins=dict(used=len(installed) - avatars, limit=s.MAX_INSTALLED),
                    avatars=dict(used=avatars, limit=s.MAX_AVATARS))
    result = dict(items=items[offset:offset + PAGE], total=len(items), offset=offset, page_size=PAGE, active=active,
                  installed=len(installed), updates=updates, sections=sections, slots=slots, capacity=capacity)
    if settings:
        # Use the version actually shown, including local and rolled-back
        # copies. Only enrich this page, never the shared summary cache.
        for i, info in enumerate(result["items"]):
            pid = info["id"]
            values = (options(installed[pid]) if pid in installed
                      else catalog[pid][info["version"]]["defaults"])
            result["items"][i] = dict(info, settings=values)
    if thumbnails:
        _portraits(result, installed, catalog)
    return result


def _detail(pid, state, catalog, payload, local=None):
    row = state["installed"].get(pid)
    group = dict(_group(pid, catalog, row))
    if not group and not row and not local:
        raise BridgeError("NOT_FOUND", "找不到插件")
    current = metadata(row) if row else None
    if local and current and (current["author"] != local["author"] or current["kind"] != local["kind"]):
        raise BridgeError("CONFLICT", "已安装同名插件，请核对作者和类别")
    # A local or rolled-back release may no longer exist in the feed. Prefer
    # the exact stored bytes for review and never show a different manifest
    # under the version of an installed or restorable package.
    saved = {}
    if row:
        for copy in (row, row["previous"]):
            if copy:
                obj = metadata(copy)
                saved[obj["version"]] = copy
                group[obj["version"]] = obj
        if local and local["version"] in saved and s.digest(local) != saved[local["version"]]["release"]["sha256"]:
            raise BridgeError("CONFLICT", "同版本内容与本机记录不一致，请核对来源或使用新版本号")
    ver = payload.get("version")
    if ver is not None:
        s.version(ver)
    if local:
        target = local
    elif ver is not None:
        target = group.get(ver)
    else:
        target = current or _latest(group)
    if not target:
        conflict()
    stored = saved.get(target["version"])
    effective = dict(target["defaults"])
    if stored:
        effective = options(stored)
    elif row and s.version(target["version"]) > s.version(current["version"]):
        effective.update(row["overrides"])
    info = _summary(pid, catalog, row) if row or group else None
    slot = s.slot(target["kind"])
    active = next((metadata(r)["name"] for i, r in state["installed"].items()
                   if slot is not None and i != pid and r["enabled"] and s.slot(metadata(r)["kind"]) == slot), None)
    return dict(
        manifest=target, sha256=s.digest(target), compatible=s.compatible(target),
        installed=current["version"] if current else None,
        installed_settings=options(row) if row else None,
        previous_settings=options(row["previous"]) if row and row["previous"] else None,
        enabled=bool(info and info["enabled"]), update=info["update"] if info else None,
        needs_grant=bool(row and set(row["grants"]) != set(target["permissions"])),
        source="local" if local else (stored["source"] if stored else "catalog"),
        grants=row["grants"] if row else [], settings=effective,
        active_other=active, **s.placement(target["kind"]),
        previous=metadata(row["previous"])["version"] if row and row["previous"] else None,
        releases=[{"version": obj["version"], "compatible": s.compatible(obj)}
                  for obj in _versions(group)])


def _install(action, pid, payload, catalog, state):
    rows = state["installed"]
    row = rows.get(pid)
    if (action == "install") == bool(row):
        conflict()
    ver = payload.get("version")
    s.version(ver)
    local = "package" in payload
    target = (_package(payload["package"], catalog) if local else
              _group(pid, catalog, row).get(ver))
    if (not target or target["id"] != pid or target["version"] != ver
            or s.digest(target) != payload.get("sha256")):
        conflict()
    s.require_compatible(target)
    item = make_release(target, "local" if local and pid not in catalog else "catalog")
    if row:
        current = metadata(row)
        if (current["kind"] != target["kind"] or current["author"] != target["author"]
                or s.version(ver) <= s.version(current["version"])):
            conflict()
        previous = make_release(current, row["source"], row["overrides"])
        item.update(previous=previous, grants=row["grants"], enabled=row["enabled"],
                    overrides=row["overrides"])
    else:
        grants = s.permissions(target["kind"], payload.get("grants"), required=True)
        item.update(previous=None, grants=grants, enabled=True)
    rows[pid] = item
    enable(state, pid, item["enabled"])


def _activate(pid, payload, catalog, state):
    """Commit exactly one reviewed release and its grants under the store lock."""
    required = {"id", "version", "sha256", "grants", "revision"}
    if (set(payload) - {"package"} != required or type(payload["revision"]) is not int
            or ("package" in payload and not isinstance(payload["package"], str))):
        bad("请重新查看插件和所需权限")
    row = state["installed"].get(pid)
    if row is None:
        _install("install", pid, payload, catalog, state)
    else:
        # A newer catalog entry, a previous release, or a same-ID offline package
        # cannot turn an enable request into an implicit upgrade or replacement.
        current = metadata(row)
        if payload["version"] != current["version"] or payload["sha256"] != row["release"]["sha256"]:
            conflict()
        if "package" in payload and s.digest(_package(payload["package"], catalog)) != payload["sha256"]:
            conflict()
        row["grants"] = s.permissions(current["kind"], payload["grants"], required=True)
        enable(state, pid, True)
    return {"id": pid, "added": row is None, "enabled": True}


def _change(action, payload, catalog, state):
    if action == "repair":
        if payload.get("confirm") is not True:
            bad("请确认备份并修复插件存档")
        return
    pid = s.identifier(payload.get("id"))
    rows = state["installed"]
    if action == "activate":
        return _activate(pid, payload, catalog, state)
    if action in ("install", "update"):
        _install(action, pid, payload, catalog, state)
        return
    if pid not in rows:
        bad("请先安装插件")
    row = rows[pid]
    item = metadata(row)
    kind = item["kind"]
    if action == "toggle":
        if type(payload.get("enabled")) is not bool:
            bad()
        enable(state, pid, payload["enabled"])
    elif action in ("permissions", "settings", "configure"):
        # Both forms can be edited at once. Validate in one revision-checked
        # transaction so a re-render cannot silently discard a revocation.
        if action == "configure" and type(payload.get("revision")) is not int:
            bad("请重新打开插件详情后保存")
        if action != "permissions":
            values = s.settings(kind, payload.get("settings"))
            row["overrides"] = {k: v for k, v in values.items() if v != item["defaults"][k]}
        if action != "settings":
            row["grants"] = s.permissions(kind, payload.get("grants"))
            if set(row["grants"]) != set(item["permissions"]):
                row["enabled"] = False
    elif action == "rollback":
        prev = row["previous"]
        if not prev:
            bad("没有可回退的版本")
        s.require_compatible(metadata(prev))
        # Never restore revoked permissions or turn a disabled plugin back on.
        row.update(prev, previous=None)
    elif action == "uninstall":
        del rows[pid]
    else:
        bad()


def _wardrobe(state, pid=None):
    # A list stays small even with 32 costumes. Read a single selected
    # sprite only after checking the current grants and installed version.
    items = []
    seen = set()
    for name, row in sorted(state["installed"].items()):
        obj = metadata(row)
        if not row["enabled"] or obj["kind"] != "avatar" or not s.compatible(obj):
            continue
        key = s.art_id(obj)
        if pid == name:
            return dict(id=name, art=key, name=obj["name"], png=obj["png"])
        if key not in seen:
            items.append(dict(id=name, art=key, name=obj["name"], author=obj["author"]))
            seen.add(key)
    if pid is not None:
        raise BridgeError("NOT_FOUND", "形象已停用或卸载")
    return dict(items=items)


class Market:
    """Synchronous bounded operations. Run off the serialized player queue."""

    def __init__(self, data_dir, bundled=None):
        root = Path(data_dir) / "market"
        self.local = LocalState(root)
        self.catalog = Catalog(root, bundled)
        self.summaries = (None, {})

    def release_cache(self):
        _thumbnail.cache_clear()
        self.local.release_cache()
        self.catalog.snapshot = None
        self.summaries = (None, {})

    def dispatch(self, action, payload):
        if not isinstance(payload, dict):
            bad()
        if action == "refresh":
            return self.catalog.refresh(), None
        if action not in (*ACTIONS, "list", "detail", "inspect", "avatars", "avatar"):
            bad("没有这个插件市场操作")
        if action in ("avatars", "avatar"):
            # The hall opens on playback, independent of the online catalog.
            state, issue = self.local.load(reuse=True)
            result = _wardrobe(state, s.identifier(payload.get("id")) if action == "avatar" else None)
            result.update(revision=state["revision"], issue=issue)
            return result, state
        catalog, warnings = self.catalog.load()
        if action in ACTIONS:
            result = {}

            def change(data):
                result.update(_change(action, payload, catalog, data) or {})

            state = self.local.transaction(change, payload.get("revision"), repair=action == "repair")
            return dict(result, revision=state["revision"]), state
        state, issue = self.local.load(reuse=True)
        if action == "list":
            if self.summaries[0] is not catalog:
                self.summaries = (catalog, {})
            result = _list(payload, state, catalog, self.summaries[1])
        elif action == "inspect":
            local = _package(payload.get("package"), catalog)
            result = _detail(local["id"], state, catalog, payload, local)
        else:
            result = _detail(s.identifier(payload.get("id")), state, catalog, payload)
        result.update(revision=state["revision"], api=s.API, can_activate=True, damaged=bool(issue),
                      issue=issue, blocked=BLOCKED.get(issue), warnings=warnings)
        # The response must not give the caller a mutable reference into a
        # previously verified package, including the nested permission array.
        return deepcopy(result), state
