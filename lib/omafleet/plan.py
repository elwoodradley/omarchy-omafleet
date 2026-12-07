"""Compare a baseline with this machine. Read-only."""

from . import capture, util

# Plugins whose manifest cannot say what else they need.
BUILTIN_REQUIRES = {
    "37signals.hey": ["hey-cli|hey"],
    "ninepointlabs.hey-calendar": ["hey-cli|hey"],
    "ninepointlabs.spotify": ["spotify|spotify-launcher"],
    "io.github.thisisgm.omapods": ["librepods|librepods-ctl"],
}
REQUIRE_HINTS = {
    "io.github.thisisgm.omapods": "run ~/.config/omarchy/plugins/io.github.thisisgm.omapods/setup",
}

# status: ok | missing | different | blocked | held | na | skipped
DRIFT = ("missing", "different", "blocked")


def requires_of(item):
    return list(item.get("requires") or []) + BUILTIN_REQUIRES.get(item["name"], [])


def missing_requires(item, local):
    out = []
    for group in requires_of(item):
        alts = [a for a in group.split("|") if a]
        if alts and not any(a in local.installed() or local.has_command(a) for a in alts):
            out.append(group)
    return out


def effective_version(local, machine):
    have = local.omarchy_version()
    if machine.hold and not util.version_ge(machine.hold, have):
        return machine.hold
    return have


def _gate(item, local, machine):
    if item["key"] in machine.skip:
        return "skipped", "in this machine's skip list"
    tags = machine.all_tags
    only, exc = item.get("only"), item.get("except")
    if only and not tags & set(only):
        return "na", "only for " + ", ".join(only)
    if exc and tags & set(exc):
        return "na", "not for " + ", ".join(sorted(tags & set(exc)))
    need = item.get("min_omarchy")
    if need and not util.version_ge(effective_version(local, machine), need):
        return "held", f"needs Omarchy {need}"
    return None


def _state(item, local, machine):
    """(status, detail, actionable)"""
    kind = item["kind"]
    if kind == "omarchy.version":
        have, want = local.omarchy_version(), item["value"]
        if have == want:
            return "ok", "", False
        if machine.hold and not util.version_ge(machine.hold, want):
            return "held", f"held at {machine.hold}; baseline is {want}", False
        if util.version_ge(have, want):
            return "different", f"here {have} is newer than the baseline's {want}; update the baseline machine", False
        return "different", f"here {have}, baseline {want}; run omarchy update", False
    if kind in ("omarchy.theme", "omarchy.font"):
        have = local.theme() if kind == "omarchy.theme" else local.font()
        return ("ok", "", False) if have == item["value"] else ("different", f"here {have}, baseline {item['value']}", True)
    if kind == "bar":
        obj = local.shell_obj()
        if obj is None:
            return "blocked", "this machine's shell.json cannot be read", False
        known = set(local.plugins())
        same = capture.bar_canon(capture.bar_filter(item["data"], known)) == capture.bar_canon(capture.bar_filter(capture.bar_state(obj), known))
        return ("ok", "", False) if same else ("different", "widgets, their order or their settings differ", True)
    if kind == "plugin":
        here = local.plugins().get(item["name"])
        want = "enabled" if item["enabled"] else "disabled"
        if here is None:
            if item["first_party"]:
                return "blocked", "not part of this Omarchy version", False
            if not item.get("url"):
                return "blocked", "no git URL on the baseline machine", False
            return "missing", want + " on baseline", True
        if here["enabled"] != item["enabled"]:
            return "different", f"{'enabled' if here['enabled'] else 'disabled'} here, {want} on baseline", True
        return "ok", "", False
    if kind == "pkg.repo":
        if item["name"] in local.installed():
            return "ok", "", False
        if item["name"] not in local.in_repos():
            return "blocked", "not in this machine's package repos", False
        return "missing", "", True
    if kind == "pkg.aur":
        return ("ok", "", False) if item["name"] in local.installed() else ("missing", "from the AUR", True)
    if kind == "service":
        here = local.service_state(item["unit"], item["scope"])
        if item["state"] == "enabled":
            if here == "enabled":
                return "ok", "", False
            if here == "absent":
                return "blocked", "unit is not installed here", False
            return "missing", "not enabled here", True
        return ("different", "enabled here, not on baseline", True) if here == "enabled" else ("ok", "", False)
    if kind == "file":
        if local.target(item) is None:
            return "blocked", "open Firefox once so it creates a profile", False
        data = local.file_bytes(item)
        if data is None:
            return "missing", "", True
        if data == "unreadable":
            return "different", "cannot be read here", True
        if util.sha256(data) != item["sha256"]:
            return "different", "content differs", True
        if item.get("sudo") and local.file_mode(item) != item["mode"]:
            return "different", f"permissions differ (baseline {item['mode']:o})", True
        return "ok", "", False
    return "blocked", "unknown item type", False


def build(baseline, local, machine):
    """One result per baseline item, in baseline order."""
    results = []
    for item in baseline["items"]:
        gate = _gate(item, local, machine)
        status, detail, actionable = (gate[0], gate[1], False) if gate else _state(item, local, machine)
        r = {"key": item["key"], "section": item["section"], "name": item["name"],
             "status": status, "detail": detail, "actionable": actionable, "item": item}
        # Matching the baseline's theme and font is part of a plain import.
        if item["kind"] in ("omarchy.theme", "omarchy.font", "bar") and status == "different":
            r["default"] = True
        if item["kind"] == "plugin" and status in ("ok", "missing", "different"):
            r["requires_missing"] = missing_requires(item, local)
        results.append(r)
    return results


def counts(results):
    c = {s: 0 for s in ("ok", "missing", "different", "blocked", "held", "na", "skipped")}
    for r in results:
        c[r["status"]] += 1
    return c


def drifted(results):
    return sum(1 for r in results if r["status"] in DRIFT)


def snapshot(results, baseline, local, machine, when):
    return {
        "schema": 1,
        "machine": machine.name,
        "tags": machine.tags,
        "omarchy": local.omarchy_version(),
        "hold": machine.hold,
        "when": when,
        "baseline_captured": baseline.get("captured", ""),
        "status": {r["key"]: r["status"] for r in results},
    }


CELL = {"ok": "✓", "missing": "✗", "different": "≠", "blocked": "!", "held": "…", "na": "–", "skipped": "–"}


def compare_table(baseline, snapshots, only_differences=True):
    """snapshots: list of snapshot dicts. Returns (machines, rows)."""
    snaps = sorted(snapshots, key=lambda s: (s["machine"] != baseline.get("machine"), s["machine"]))
    machines = [{"name": s["machine"], "when": s.get("when", ""), "omarchy": s.get("omarchy", ""),
                 "stale": s.get("baseline_captured") != baseline.get("captured"),
                 "baseline": s["machine"] == baseline.get("machine")} for s in snaps]
    rows = []
    for item in baseline["items"]:
        cells = [s.get("status", {}).get(item["key"], "unknown") for s in snaps]
        if only_differences and all(c in ("ok", "na", "skipped") for c in cells):
            continue
        rows.append({"key": item["key"], "section": item["section"], "name": item["name"], "cells": cells})
    rows.sort(key=lambda r: util.SECTIONS.index(r["section"]))
    return machines, rows
