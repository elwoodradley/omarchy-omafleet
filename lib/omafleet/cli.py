"""omafleet command line."""

import argparse
import difflib
import json
import os
import shlex
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import apply, capture, facts, plan, remote, repo, util
from .util import Fail, call, clean, collapse, paint, run, say, warn

TITLES = {
    "omarchy": "Omarchy", "plugins": "Plugins", "packages.repo": "Packages", "packages.aur": "AUR packages",
    "dotfiles": "Dotfiles", "system": "System files", "services": "Services", "browser": "Browser",
}
MARK = {"ok": ("✓", "green"), "missing": ("✗", "red"), "different": ("≠", "yellow"), "blocked": ("!", "red"),
        "held": ("…", "blue"), "na": ("–", "dim"), "skipped": ("–", "dim"), "unknown": ("?", "dim")}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def confirm(prompt, default=False):
    if not interactive():
        return False
    if util.have("gum"):
        return call(["gum", "confirm", f"--default={'true' if default else 'false'}", prompt]) == 0
    try:
        ans = input(f"{prompt} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ("y", "yes") or (default and ans == "")


def mark(status):
    sym, color = MARK.get(status, MARK["unknown"])
    return paint(sym, color)


# -------------------------------------------------------------------- shared

def load_all(src=None, pull=True):
    machine = util.load_machine()
    if src is None:
        note = repo.pull() if pull else ("" if repo.exists() else None)
        if note is None:
            raise Fail("no fleet repo yet; run: omafleet init [git-url]")
        if note:
            warn(note)
        src = util.REPO_DIR
    baseline = capture.load_baseline(src)
    local = capture.Local()
    return machine, baseline, local, plan.build(baseline, local, machine), src


def save_snapshot(results, baseline, local, machine, sync_by=None):
    """Report this machine to the fleet: item states, a few facts, and who last synced it."""
    snap = plan.snapshot(results, baseline, local, machine, now())
    snap["facts"] = facts.collect(local)
    old = next((s for s in repo.read_snapshots(util.REPO_DIR) if s["machine"] == machine.name), None)
    snap["last_sync"] = {"when": now(), "by": sync_by} if sync_by else (old or {}).get("last_sync")
    repo.write_snapshot(snap)


def print_summary(results, baseline, machine):
    say(paint(f"{machine.name} vs baseline from {baseline['machine']} ({baseline['captured']})", "bold"))
    say(f"  {'':14} {'here':>6} {'missing':>8} {'different':>10} {'other':>6}")
    for section in util.SECTIONS:
        rs = [r for r in results if r["section"] == section]
        if not rs:
            continue
        c = plan.counts(rs)
        other = c["blocked"] + c["held"] + c["na"] + c["skipped"]
        say(f"  {TITLES[section]:14} {c['ok']:>6} {c['missing']:>8} {c['different']:>10} {other:>6}")


def print_items(results, statuses, heading):
    rs = [r for r in results if r["status"] in statuses]
    if not rs:
        return
    say(paint(f"\n{heading}", "bold"))
    for r in rs:
        detail = f"  {paint(clean(r['detail'], 90), 'dim')}" if r["detail"] else ""
        say(f"  {mark(r['status'])} {TITLES[r['section']]}: {clean(r['name'], 80)}{detail}")


# ---------------------------------------------------------------------- init

def link_cli():
    target = Path(__file__).resolve().parents[2] / "bin" / "omafleet"
    link = util.HOME / ".local/bin/omafleet"
    if link.is_symlink() and link.resolve() == target:
        return f"{collapse(link)} already in place"
    if link.exists() or link.is_symlink():
        return f"{collapse(link)} exists and is something else; left alone"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)
    return f"linked {collapse(link)}"


def cmd_init(a):
    machine = util.load_machine(required=False)
    if machine is None:
        name = a.name or util.default_name()
        if not util.NAME_RE.match(name):
            raise Fail("machine name must be letters, digits, dot, dash or underscore")
        tags = [t.strip() for t in a.tags.split(",") if t.strip()] if a.tags is not None else util.detect_tags()
        util.write_machine(name, tags)
        machine = util.load_machine()
        say(f"Machine profile: {collapse(util.MACHINE_FILE)} (name {name}, tags {', '.join(tags) or 'none'})")
    else:
        say(f"Machine profile: {collapse(util.MACHINE_FILE)} (name {machine.name}; unchanged)")
    say(f"Fleet repo: {repo.init(a.url, machine)} at {collapse(util.REPO_DIR)}")
    fleet = util.REPO_DIR / "fleet.toml"
    if not fleet.exists() and not (util.REPO_DIR / "baseline.json").exists():
        fleet.write_text(capture.FLEET_TEMPLATE)
        say(f"Wrote a starter {collapse(fleet)}")
    say(f"Command: {link_cli()}")
    say("\nNext:")
    if (util.REPO_DIR / "baseline.json").exists():
        say("  omafleet import --dry-run   see what this machine is missing")
        say("  omafleet import             review and apply it")
    else:
        say(f"  edit {collapse(fleet)} to choose dotfiles, system files and services")
        say("  omafleet baseline           make this machine the baseline")
    return 0


# ------------------------------------------------------------------ baseline

IGNORE_FILE = "packages-ignore.txt"


def review_packages(local, fleet, src, old, review_all, yes):
    """Choose which explicitly installed packages belong in the baseline.

    New packages are offered once; unticked ones are remembered in the fleet
    repo so they are not asked about, or shared, again.
    """
    f = Path(src) / IGNORE_FILE
    ignored = {l.strip() for l in f.read_text().splitlines() if util.PKG_RE.match(l.strip())} if f.is_file() else set()
    listed = (fleet.get("packages") or {}).get("ignore") or []
    hidden = local.default_pkgs() | {x for x in listed if isinstance(x, str)}
    known = ignored | {i.get("name") for i in (old or {}).get("items", [])
                       if isinstance(i, dict) and str(i.get("section", "")).startswith("packages.")}
    if not review_all:
        return ignored
    share_hw = bool((fleet.get("packages") or {}).get("include_hardware", False))
    for title, names in (("Packages", local.explicit_repo() - hidden), ("AUR packages", local.explicit_aur() - hidden)):
        ask = sorted(n for n in names if util.PKG_RE.match(n)
                     and (share_hw or not (util.is_hardware(n) or n in local.kernel_pkgs())))
        if not ask:
            continue
        if yes or not interactive() or not util.have("gum"):
            raise Fail("--review-packages needs a terminal with gum")
        header = f"{title} for the baseline: untick what should stay on this machine only. Space ticks, enter continues."
        picked = set(gum_choose(header, ask, [n for n in ask if n not in ignored]))
        ignored = (ignored - picked) | (set(ask) - picked)
    if ignored or f.exists():
        f.write_text("".join(n + "\n" for n in sorted(ignored)))
    return ignored


def cmd_baseline(a):
    if a.on:
        return remote.remote_call(find_machine(a.on)["target"], ["baseline"])
    machine = util.load_machine()
    note = repo.pull()
    if note:
        warn(note)
    src = util.REPO_DIR
    fleet_file = src / "fleet.toml"
    if not fleet_file.exists():
        fleet_file.write_text(capture.FLEET_TEMPLATE)
    old = None
    if (src / "baseline.json").is_file():
        try:
            old = json.loads((src / "baseline.json").read_text())
        except ValueError:
            old = None
    if old and old.get("machine") != machine.name and not a.yes:
        if not confirm(f"The baseline currently comes from '{clean(old.get('machine'), 64)}'. "
                       f"Make '{machine.name}' the baseline instead?"):
            raise Fail("baseline unchanged")
    local = capture.Local()
    fleet = dict(capture.load_fleet(src))
    kept_local = review_packages(local, fleet, src, old, a.review_packages, a.yes)
    pk = dict(fleet.get("packages") or {})
    pk["ignore"] = sorted({x for x in pk.get("ignore") or [] if isinstance(x, str)} | kept_local)
    fleet["packages"] = pk
    manifest, files, notes = capture.build_baseline(local, machine, fleet)
    for n in notes:
        warn(clean(n))
    shutil.rmtree(src / "files", ignore_errors=True)
    for store, data in files.items():
        p = src / store
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (src / "baseline.json").write_text(json.dumps(manifest, indent=1) + "\n")
    baseline = capture.load_baseline(src)
    results = plan.build(baseline, local, machine)
    save_snapshot(results, baseline, local, machine)
    say(paint(f"Baseline captured from {machine.name}", "bold"))
    for section in util.SECTIONS:
        n = sum(1 for i in baseline["items"] if i["section"] == section)
        if n:
            say(f"  {TITLES[section]:14} {n}")
    changed = repo.commit(f"baseline from {machine.name}")
    say("\n" + (repo.push(machine) if changed or repo.remote_url() else "nothing changed"))
    return 0


# -------------------------------------------------------------------- import

def gum_choose(header, options, preselected):
    cmd = ["gum", "choose", "--no-limit", "--height", "15", "--header", header]
    if preselected:
        cmd += ["--selected", ",".join(preselected)]
    import subprocess
    try:
        p = subprocess.run(cmd + ["--"] + options, stdout=subprocess.PIPE, text=True, env=util._env())
    except KeyboardInterrupt:
        raise Fail("cancelled; nothing was changed")
    if p.returncode != 0:
        raise Fail("cancelled; nothing was changed")
    return [line for line in p.stdout.splitlines() if line]


def pick_one(question, options):
    """One choice from a short list; returns its index."""
    if util.have("gum"):
        got = gum_choose_one(question, options)
        return options.index(got) if got in options else len(options) - 1
    say(question)
    for i, o in enumerate(options, 1):
        say(f"  {i}. {o}")
    try:
        ans = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        return len(options) - 1
    return int(ans) - 1 if ans.isdigit() and 1 <= int(ans) <= len(options) else len(options) - 1


def gum_choose_one(header, options):
    import subprocess
    try:
        p = subprocess.run(["gum", "choose", "--header", header, "--"] + options, stdout=subprocess.PIPE, text=True, env=util._env())
    except KeyboardInterrupt:
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def is_default(r):
    """What a plain import does without being asked item by item: add what is missing, match theme and font."""
    return (r["status"] == "missing" or r.get("default")) and not r["item"].get("sudo")


def choose(results, yes, tick=False, replace=False):
    todo = [r for r in results if r["actionable"] and r["status"] in ("missing", "different")]
    if replace:
        # A new machine being set up to match: the person already agreed, on the sending machine,
        # to everything a plain import does plus replacing its stock config files (backups are kept).
        picked = []
        for r in todo:
            if is_default(r):
                picked.append(r)
            elif r["item"]["kind"] == "file" and r["status"] == "different" and not r["item"].get("sudo"):
                r["confirmed"] = True
                picked.append(r)
        return picked
    if yes:
        skipped = [r for r in todo if not is_default(r)]
        if skipped:
            say(f"\n--yes adds what is missing and matches theme and font; {len(skipped)} other item(s) left for a reviewed import.")
        return [r for r in todo if is_default(r)]
    if not interactive():
        raise Fail("import needs a terminal to review the plan; use --dry-run to only look, or --yes for missing items")
    if not todo:
        return []
    if not tick:
        auto = [r for r in todo if is_default(r)]
        differ = [r for r in todo if r["item"]["kind"] == "file" and r["status"] == "different" and not r["item"].get("sudo")]
        system = [r for r in todo if r["item"].get("sudo")]
        other = [r for r in todo if r not in auto and r not in differ and r not in system]
        say(paint("\nThis import will", "bold"))
        for section in util.SECTIONS:
            rs = [r for r in auto if r["section"] == section]
            if not rs:
                continue
            names = ", ".join("bar layout" if r["item"]["kind"] == "bar" else clean(r["item"].get("value") or r["name"], 28) for r in rs[:5]) + (f" and {len(rs) - 5} more" if len(rs) > 5 else "")
            verb = "set" if section == "omarchy" and all(r.get("default") for r in rs) else "add"
            say(f"  {verb} {len(rs)} in {TITLES[section]}: {names}")
        if differ:
            say(f"  ask about {len(differ)} config file(s) that already exist here with different content")
        if system:
            say(f"  ask about {len(system)} system file(s), one at a time, with sudo")
        if other:
            say(paint(f"  leave {len(other)} other difference(s) alone (plugins or services switched differently here)", "dim"))
        answer = pick_one("Go ahead?", ["Apply", "Let me choose item by item", "Cancel"])
        if answer == 2:
            raise Fail("cancelled; nothing was changed")
        if answer == 0:
            picked = auto + system
            if differ:
                say(paint(f"\n{len(differ)} config file(s) differ here:", "bold"))
                for r in differ[:20]:
                    say(f"  {clean(r['name'], 90)}")
                how = pick_one("Replace them with the baseline's? A backup of each is kept.",
                               ["Replace all", "Show me each one", "Keep mine"])
                if how == 0:
                    for r in differ:
                        r["confirmed"] = True
                if how in (0, 1):
                    picked += differ
            return picked
    picked = []
    for section in util.SECTIONS:
        rs = [r for r in todo if r["section"] == section]
        if not rs:
            continue
        if util.have("gum"):
            labels = {}
            for r in rs:
                label = clean(r["name"], 70).replace(",", ";") + ("" if r["status"] == "missing" else "  ≠ " + clean(r["detail"], 60).replace(",", ";"))
                while label in labels:
                    label += " "
                labels[label] = r
            pre = [l for l, r in labels.items() if is_default(r)]
            header = f"{TITLES[section]}: space ticks, enter continues. Missing is ticked; different is not."
            picked += [labels[l] for l in gum_choose(header, list(labels), pre) if l in labels]
        else:
            miss = [r for r in rs if r["status"] == "missing"]
            if miss and confirm(f"{TITLES[section]}: add {len(miss)} missing ({', '.join(clean(r['name'], 30) for r in miss[:6])}{'…' if len(miss) > 6 else ''})?", True):
                picked += miss
            for r in rs:
                if r["status"] == "different" and confirm(f"{TITLES[section]}: change {clean(r['name'], 60)} ({clean(r['detail'], 60)})?"):
                    picked.append(r)
    return picked


def show_diff(res, src, local):
    item = res["item"]
    new = (Path(src) / item["store"]).read_bytes()
    old = local.file_bytes(item)
    old = old if isinstance(old, bytes) else b""
    try:
        a, b = old.decode("utf-8").splitlines(), new.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        say("  (binary content differs)")
        return
    lines = list(difflib.unified_diff(a, b, "here", "baseline", lineterm="", n=2))
    if not old:
        lines = ["+" + l for l in b]
    for line in lines[:120]:
        color = "green" if line.startswith("+") else "red" if line.startswith("-") else "dim"
        say("  " + paint(clean(line, 200), color))
    if len(lines) > 120:
        say(f"  … {len(lines) - 120} more lines")


def review_files(todo, src, local):
    """Different files and every system file are confirmed one at a time, with a diff."""
    kept = []
    for r in todo:
        item = r["item"]
        if item["kind"] == "file" and (r["status"] == "different" or item.get("sudo")) and not r.get("confirmed"):
            where = "with sudo" if item.get("sudo") else "a backup is kept"
            say(paint(f"\n{clean(item['path'], 120)}", "bold") + f"  ({'new file' if r['status'] == 'missing' else clean(r['detail'])}; {where})")
            show_diff(r, src, local)
            if not confirm(f"Write {clean(item['path'], 80)}?"):
                continue
        kept.append(r)
    return kept


def add_requirements(todo, local):
    """Offer to install what a chosen plugin needs alongside it."""
    names = {t["name"] for t in todo if t["item"]["kind"] == "pkg.repo"}
    for r in [t for t in todo if t["item"]["kind"] == "plugin"]:
        for group in r.get("requires_missing", []):
            alts = [x for x in group.split("|") if util.PKG_RE.match(x)]
            pkg = next((x for x in alts if x in local.in_repos()), None)
            hint = plan.REQUIRE_HINTS.get(r["name"])
            if pkg in names:
                continue
            if pkg and confirm(f"Plugin {clean(r['name'], 60)} needs {pkg}. Install it too?", True):
                names.add(pkg)
                todo.append({"key": f"packages.repo:{pkg}", "section": "packages.repo", "name": pkg, "status": "missing",
                             "detail": "", "actionable": True,
                             "item": {"key": f"packages.repo:{pkg}", "section": "packages.repo", "name": pkg, "kind": "pkg.repo"}})
            elif not pkg:
                warn(f"plugin {clean(r['name'], 60)} needs {clean(group, 80)}, which is not in the package repos" + (f"; {hint}" if hint else ""))
    return todo


def cmd_import(a):
    if a.pushed_by and not util.NAME_RE.match(a.pushed_by):
        raise Fail("--pushed-by needs a machine name")
    src = repo.unpack(a.bundle) if a.bundle else None
    try:
        machine, baseline, local, results, src = load_all(src)
        print_summary(results, baseline, machine)
        print_items(results, ("held",), "Waiting for upgrade")
        print_items(results, ("blocked",), "Cannot be applied here")
        if a.dry_run:
            print_items(results, ("missing",), "Missing (would be added)")
            print_items(results, ("different",), "Different (you are asked before any of these change)")
            say("\nDry run: nothing was changed.")
            return 0
        failed = []
        todo = choose(results, a.yes, a.choose, a.replace)
        if not a.yes:
            todo = review_files(todo, src, local)
            todo = add_requirements(todo, local)
        if not todo:
            say("\nNothing to apply.")
        else:
            run_ = apply.run_plan(todo, src, local, baseline)
            say(f"\nBackup and journal: {collapse(run_.dir)}  (undo files with: omafleet rollback)")
            failed = run_.failed
            if failed:
                warn(f"{len(failed)} step(s) failed; run omafleet import again after fixing them")
        if a.bundle and a.adopt:
            adopt(src, baseline, machine, a.pushed_by)
        if not a.bundle:
            fresh = capture.Local()
            after = plan.build(baseline, fresh, machine)
            save_snapshot(after, baseline, fresh, machine, sync_by=a.pushed_by or machine.name)
            if repo.commit(f"import on {machine.name}" + (f", pushed by {a.pushed_by}" if a.pushed_by else "")):
                say(repo.push(machine))
        return 1 if failed else 0
    finally:
        if a.bundle and src:
            shutil.rmtree(src, ignore_errors=True)


def adopt(src, baseline, machine, sync_by):
    """Keep a bundle's baseline as this machine's own copy, so the widget can compare against it.

    Only for a machine that has no baseline and no remote of its own yet.
    """
    if not repo.exists() or repo.remote_url() or (util.REPO_DIR / "baseline.json").exists():
        return
    for name in ("baseline.json", "fleet.toml", IGNORE_FILE, "files"):
        s, d = Path(src) / name, util.REPO_DIR / name
        if s.is_dir():
            shutil.copytree(s, d, dirs_exist_ok=True)
        elif s.is_file():
            shutil.copy2(s, d)
    fresh = capture.Local()
    save_snapshot(plan.build(baseline, fresh, machine), baseline, fresh, machine, sync_by=sync_by or machine.name)
    repo.commit(f"import on {machine.name}" + (f", sent by {sync_by}" if sync_by else ""))


# ------------------------------------------------------------ status/compare

def status_json(pull=False):
    out = {"configured": False, "reason": "", "machine": "", "baseline": {}, "counts": {}, "drift": 0,
           "sections": {}, "remote": "", "error": ""}
    try:
        machine = util.load_machine(required=False)
        if machine is None:
            out["reason"] = "no-machine"
            return out
        out["machine"] = machine.name
        if not repo.exists():
            out["reason"] = "no-repo"
            return out
        out["remote"] = repo.remote_url()
        if not (util.REPO_DIR / "baseline.json").is_file():
            out["reason"] = "no-baseline"
            return out
        _, baseline, local, results, _ = load_all(pull=pull)
        out["configured"] = True
        out["baseline"] = {"machine": baseline["machine"], "captured": baseline["captured"]}
        out["counts"] = plan.counts(results)
        out["drift"] = plan.drifted(results)
        for r in results:
            row = {"name": r["name"], "status": r["status"], "detail": r["detail"]}
            if r.get("requires_missing"):
                row["needs"] = r["requires_missing"]
            out["sections"].setdefault(r["section"], []).append(row)
    except Fail as e:
        out["error"] = str(e)
    return out


def cmd_status(a):
    if a.machine and a.machine != util.load_machine().name:
        return remote.remote_call(find_machine(a.machine)["target"], ["status"] + (["--json"] if a.json else []), tty=False)
    if a.json:
        say(json.dumps(status_json()))
        return 0
    machine, baseline, local, results, _ = load_all(pull=False)
    print_summary(results, baseline, machine)
    n = plan.drifted(results)
    say("\n" + (paint("In sync with the baseline.", "green") if n == 0 else paint(f"{n} item(s) differ; see: omafleet import --dry-run", "yellow")))
    return 0


def compare_data(pull, everything):
    machine, baseline, local, results, src = load_all(pull=pull)
    snaps = [s for s in repo.read_snapshots(src) if s["machine"] != machine.name]
    snaps.append(plan.snapshot(results, baseline, local, machine, now()))
    machines, rows = plan.compare_table(baseline, snaps, only_differences=not everything)
    return baseline, machines, rows, len(baseline["items"])


def cmd_compare(a):
    baseline, machines, rows, total = compare_data(not a.no_pull, a.all)
    if a.json:
        say(json.dumps({"baseline": {"machine": baseline["machine"], "captured": baseline["captured"]},
                        "machines": machines, "rows": rows[:2000], "total": total}))
        return 0
    names = [m["name"] + ("*" if m["stale"] else "") for m in machines]
    width = max([len(clean(r["name"], 46)) for r in rows] + [10])
    cols = [max(len(n), 3) for n in names]
    say(paint(f"Fleet vs baseline from {baseline['machine']} ({baseline['captured']})", "bold"))
    say("  " + " " * width + "  " + "  ".join(n.center(c) for n, c in zip(names, cols)))
    section = None
    for r in rows:
        if r["section"] != section:
            section = r["section"]
            say(paint(f"{TITLES[section]}", "bold"))
        cells = "  ".join(" " * ((c - 1) // 2) + mark(s) + " " * (c - 1 - (c - 1) // 2) for s, c in zip(r["cells"], cols))
        say(f"  {clean(r['name'], 46):<{width}}  {cells}")
    if not rows:
        say("  Every machine matches the baseline." if not a.all else "  The baseline is empty.")
    say(paint(f"\n✓ same  ✗ missing  ≠ different  ! cannot apply  … waiting for upgrade  – not for this machine  ? not reported", "dim"))
    if not a.all:
        say(paint(f"{total - len(rows)} of {total} items match everywhere (show them with --all).", "dim"))
    if any(m["stale"] for m in machines):
        say(paint("* last reported against an older baseline; run omafleet checkin on that machine.", "dim"))
    return 0


def cmd_checkin(a):
    machine, baseline, local, results, _ = load_all()
    save_snapshot(results, baseline, local, machine)
    changed = repo.commit(f"checkin from {machine.name}")
    say(repo.push(machine) if changed else "already up to date")
    return 0


# ------------------------------------------------------------------ machines

def fleet_view(fetch=False):
    """Every machine that has reported, plus this one live, with reachability from Tailscale."""
    machine = util.load_machine()
    if not repo.exists():
        raise Fail("no fleet repo yet; run: omafleet init [git-url]")
    if fetch:
        note = repo.pull()
        if note:
            warn(note)
    baseline = capture.load_baseline(util.REPO_DIR) if (util.REPO_DIR / "baseline.json").is_file() else None
    ts = facts.tailscale_status()
    peer_list = remote.peers(ts)
    local = capture.Local()
    mine = {"machine": machine.name, "tags": machine.tags, "when": now(), "facts": facts.sanitize(facts.collect(local)),
            "baseline_captured": baseline["captured"] if baseline else "", "status": {}, "last_sync": None}
    snaps = repo.read_snapshots(util.REPO_DIR)
    old = next((s for s in snaps if s["machine"] == machine.name), None)
    mine["last_sync"] = old["last_sync"] if old else None
    if baseline:
        mine["status"] = {r["key"]: r["status"] for r in plan.build(baseline, local, machine)}
    rows = []
    for s in [mine] + [x for x in snaps if x["machine"] != machine.name]:
        is_self = s["machine"] == machine.name
        peer = None if is_self else remote.match_peer(s["machine"], s["facts"], peer_list)
        try:
            target = "" if is_self else remote.target_for(s["machine"], s["facts"], peer, machine)
        except Fail:
            target = ""
        states = list(s["status"].values())
        rows.append({
            "name": s["machine"], "self": is_self, "baseline": bool(baseline) and s["machine"] == baseline["machine"],
            "tags": s.get("tags", []), "online": True if is_self else (peer["online"] if peer else None),
            "ip": s["facts"].get("tailscale_ip", ""), "last_seen": "" if is_self or not peer else peer["last_seen"],
            "when": s["when"], "stale": bool(baseline) and s["baseline_captured"] != baseline["captured"],
            "drift": {k: states.count(k) for k in plan.DRIFT} if baseline else None,
            "last_sync": s["last_sync"], "facts": s["facts"], "target": target,
        })
    rows.sort(key=lambda r: (not r["baseline"], not r["self"], r["name"]))
    return machine, baseline, rows, peer_list, ts is not None


def find_machine(name, rows=None):
    if not util.NAME_RE.match(name or ""):
        raise Fail("that is not a machine name")
    if rows is None:
        rows = fleet_view()[2]
    row = next((r for r in rows if r["name"] == name), None)
    if row is None:
        known = ", ".join(r["name"] for r in rows if not r["self"]) or "none have reported yet"
        raise Fail(f"no fleet machine called '{name}' (known: {known}). A machine appears after its first omafleet checkin.")
    if row["self"]:
        raise Fail(f"'{name}' is this machine; run the command here without the name")
    if not row["target"]:
        raise Fail(f"no usable ssh destination for {name}; set one under [remotes] in {collapse(util.MACHINE_FILE)}")
    return row


def drift_text(row):
    d = row["drift"]
    if d is None:
        return "no baseline"
    parts = [f"{d[k]} {word}" for k, word in (("missing", "missing"), ("different", "different"), ("blocked", "blocked")) if d[k]]
    return (" / ".join(parts) if parts else "in sync") + ("*" if row["stale"] else "")


def cmd_machines(a):
    machine, baseline, rows, peer_list, have_ts = fleet_view(fetch=a.fetch)
    found = []
    if a.discover:
        known = {r["target"] for r in rows} | {ip for r in rows for ip in [r["ip"]] if ip}
        for p in peer_list:
            t = p["dns"] or (p["ips"] or [""])[0]
            if not p["online"] or p["os"] != "linux" or not t or t in known or any(ip in known for ip in p["ips"]):
                continue
            if not remote.TARGET_RE.match(t):
                continue
            code, out, _ = remote.remote_capture(t, ["whoami"])
            try:
                who = json.loads(out) if code == 0 else None
            except ValueError:
                who = None
            if isinstance(who, dict) and who.get("omafleet"):
                name = who.get("machine") if util.NAME_RE.match(str(who.get("machine") or "")) else ""
                found.append({"host": clean(p["host"], 64), "target": t, "machine": name})
    if a.json:
        say(json.dumps({"self": machine.name, "baseline": baseline["machine"] if baseline else "",
                        "tailscale": have_ts, "machines": rows[:64], "discovered": found}))
        return 0
    say(paint(f"{'machine':22} {'state':9} {'tailscale':16} {'drift':38} {'omarchy':10} last report", "bold"))
    for r in rows:
        state = "this one" if r["self"] else "online" if r["online"] else "offline" if r["online"] is False else "unknown"
        color = "green" if r["online"] else "red" if r["online"] is False else "dim"
        name = r["name"] + (" (baseline)" if r["baseline"] else "")
        say(f"{clean(name, 22):22} {paint(f'{state:9}', color)} {r['ip'] or '-':16} {drift_text(r):38} {r['facts'].get('omarchy', '-'):10} {r['when']}")
    if not have_ts:
        say(paint("\nTailscale is not running here, so online/offline is unknown; ssh uses each machine's name or [remotes].", "dim"))
    if any(r["stale"] for r in rows):
        say(paint("* reported against an older baseline", "dim"))
    for f in found:
        joined = f"reports as '{f['machine']}'" if f["machine"] else "not set up yet (run omafleet init there)"
        say(f"Found omafleet on {f['host']} ({f['target']}): {joined}")
    if a.discover and not found:
        say("No other online Tailscale machine answered with omafleet installed.")
    return 0


def cmd_push(a):
    me, _, rows, _, _ = fleet_view()
    if a.all == bool(a.machine):
        raise Fail("name one machine, or use --all")
    targets = [r for r in rows if not r["self"]] if a.all else [find_machine(a.machine, rows)]
    if not targets:
        say("No other machine has reported to the fleet yet.")
        return 0
    args = ["import"] + (["--dry-run"] if a.dry_run else []) + ["--pushed-by", me.name]
    skipped, failed = [], []
    for r in targets:
        if r["online"] is False or not r["target"]:
            skipped.append(r["name"])
            continue
        say(paint(f"\n=== {r['name']} ({r['target']}) ===", "bold"))
        code = remote.remote_call(r["target"], args)
        if code == 130:
            raise Fail("interrupted")
        if code != 0:
            failed.append(r["name"])
    if not a.dry_run:
        repo.pull()
    if skipped:
        say(paint(f"\nSkipped, offline: {', '.join(skipped)}", "yellow"))
    if failed:
        warn(f"did not finish on: {', '.join(failed)}")
    return 1 if failed else 0


def step(n, total, text):
    say(paint(f"\nStep {n} of {total}  {text}", "bold"))


def cmd_send(a):
    """Set up a new machine from this one: Omarchy and Tailscale are all it needs."""
    me = util.load_machine()
    if not repo.exists():
        raise Fail("this machine is not set up yet; run: omafleet init")
    if a.user and not remote.USER_RE.match(a.user):
        raise Fail("--user needs a plain login name")
    new_help = ("On the new machine, open a terminal and run these two commands, then try again:\n"
                "  omarchy install service tailscale\n"
                "  sudo tailscale set --ssh")
    ts = facts.tailscale_status()
    if not ts:
        raise Fail("Tailscale is not running on this machine. Start it with: omarchy install service tailscale")
    known = [s["machine"] for s in repo.read_snapshots(util.REPO_DIR)] + [me.name]
    found = remote.new_candidates(ts, [] if a.host else known)
    if a.host:
        want = a.host.lower()
        found = [p for p in found if want in (p["host"].lower(), p["dns"].lower(), p["dns"].lower().split(".")[0]) or want in p["ips"]]
        if not found:
            raise Fail(f"'{clean(a.host, 60)}' is not online in your Tailscale network.\n{new_help}")
    if not found:
        raise Fail(f"No new machine is online in your Tailscale network yet.\n{new_help}")
    peer = found[0]
    if len(found) > 1:
        if not interactive():
            raise Fail("more than one new machine is online; name one: omafleet send <name>")
        labels = [f"{p['host']}  ({(p['ips'] or ['?'])[0]})" for p in found]
        i = pick_one("Which machine do you want to set up?", labels + ["Cancel"])
        if i >= len(found):
            raise Fail("cancelled; nothing was sent")
        peer = found[i]
    new = clean(peer["host"], 60)
    target = (a.user + "@" if a.user else "") + peer["dns"]

    # Can the new machine get its own, repo-only key to the private setup repo? Then it stays in sync afterwards.
    url = repo.remote_url()
    slug = remote.github_repo(url)
    link = bool(slug) and not a.no_link and remote.gh_ready()

    say(paint(f"Set up {new} to match this machine", "bold"))
    say(f"\n  {new} will get your apps, plugins, bar, theme, font and config.")
    say("  Config files it already has are replaced with yours; a backup of each is kept there.")
    say("  Drivers and other hardware packages are left alone.")
    if link:
        say(f"  It also gets its own key to your private setup repo ({slug}), so it can pull later changes.")
    say(f"\n  Connection: {target} ({(peer['ips'] or ['?'])[0]}), inside your Tailscale network.")
    say(f"  You will be asked for {new}'s password once, and to approve each third-party plugin.")
    if not a.yes and not confirm("\nStart?", default=True):
        raise Fail("cancelled; nothing was sent")

    total = 4
    step(1, total, "Getting your setup ready")
    current = None
    if (util.REPO_DIR / "baseline.json").is_file():
        try:
            current = json.loads((util.REPO_DIR / "baseline.json").read_text()).get("machine")
        except ValueError:
            current = None
    if current in (None, me.name):
        cmd_baseline(argparse.Namespace(on=None, yes=True, review_packages=False))   # send what this machine is right now
    else:
        say(f"  Using the setup captured from {clean(current, 64)} (this machine follows it).")

    step(2, total, f"Connecting to {new}")
    code = remote.new_run(target, "command -v omarchy >/dev/null 2>&1")
    if code == 255:
        raise Fail(f"could not log in to {new}.\n{new_help}\n"
                   "If your user name there is different, add: --user <name>")
    if code != 0:
        raise Fail(f"{new} does not have Omarchy installed")
    q = shlex.quote
    code = remote.new_run(target, f"if [ -x {remote.PLUGIN_CLI} ]; then omarchy plugin update {remote.PLUGIN_ID} --yes; "
                                  f"else omarchy plugin add {q(remote.PLUGIN_URL)} --enable; fi", tty=True)
    if code != 0 and remote.new_run(target, f"test -x {remote.PLUGIN_CLI}") != 0:
        raise Fail(f"the omafleet plugin was not installed on {new}; nothing else was changed there")
    say(f"  omafleet is installed on {new}.")

    step(3, total, "Sending your setup")
    cli = remote.PLUGIN_CLI
    linked = False
    if link:
        key = remote.new_repo_key(target)
        if key and remote.grant_repo_key(slug, key, f"omafleet: {new}"):
            ssh_url = f"git@github.com:{slug}.git"
            code = remote.new_run(target,
                f"export GIT_SSH_COMMAND={q(remote.REPO_SSH)}; r=.local/share/omafleet/repo; "
                f"if [ -d $r/.git ] && ! git -C $r remote get-url origin >/dev/null 2>&1; then mv $r $r.local-$(date +%s); fi; "
                f"{cli} init {q(ssh_url)} >/dev/null && git -C $r config core.sshCommand \"$GIT_SSH_COMMAND\"")
            linked = code == 0
        if linked:
            say(f"  {new} is connected to your private setup repo.")
        else:
            warn(f"could not connect {new} to {slug}; copying your setup directly instead")
    if not linked:
        (util.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
        bundle = util.DATA_DIR / "tmp" / f"send-{os.getpid()}.tar.gz"
        try:
            repo.export(bundle)
            if remote.new_upload(target, bundle) != 0:
                raise Fail(f"could not copy your setup to {new}")
        finally:
            bundle.unlink(missing_ok=True)
        if remote.new_run(target, f"{cli} init >/dev/null") != 0:
            raise Fail(f"could not prepare omafleet on {new}")
        say(f"  Copied to {new}.")

    step(4, total, f"Installing on {new}")
    say(paint("  This is the long part: apps download now. Answer any prompts below.", "dim"))
    if linked:
        script = f"{cli} import --replace --pushed-by {q(me.name)}"
    else:
        script = (f"{cli} import --from {remote.INBOX} --adopt --replace --pushed-by {q(me.name)}; "
                  f"rc=$?; rm -f {remote.INBOX}; exit $rc")
    code = remote.new_run(target, script, tty=True)
    if code == 130:
        raise Fail(f"stopped. Run it again any time to finish: omafleet send {peer['host']}")

    # Bring its report home, so it shows up as a card here.
    name = ""
    if linked:
        repo.pull()
    else:
        c, out, _ = remote.new_capture(target, f"{cli} whoami")
        try:
            name = str(json.loads(out).get("machine", "")) if c == 0 else ""
        except (ValueError, AttributeError):
            name = ""
        if util.NAME_RE.match(name) and name != me.name:
            c, out, _ = remote.new_capture(target, f"cat .local/share/omafleet/repo/machines/{name}.json")
            try:
                snap = json.loads(out) if c == 0 and len(out) < 4 * 1024 * 1024 else None
            except ValueError:
                snap = None
            if isinstance(snap, dict) and snap.get("machine") == name and isinstance(snap.get("status"), dict):
                repo.write_snapshot(snap)
                if repo.commit(f"import on {name}, sent by {me.name}"):
                    repo.push(me)

    if code != 0:
        warn(f"some steps on {new} did not finish (see above). Run this again to retry just those: omafleet send {peer['host']}")
        return 1
    say(paint(f"\n✓ Done. {new} now matches this machine.", "green"))
    say(f"  Log out and back in on {new} for everything to take effect.")
    say(f"  To undo the config changes there: omafleet rollback (on {new}).")
    if not linked and url:
        say(f"  {new} has a copy of your setup but is not connected to your setup repo; "
            f"to update it later, run omafleet send {peer['host']} again.")
    return 0


def cmd_ssh(a):
    return remote.shell(find_machine(a.machine)["target"])


def cmd_ssh_key(a):
    machine = util.load_machine()
    if not repo.exists():
        raise Fail("no fleet repo yet; run: omafleet init [git-url]")
    line = remote.ensure_key(machine)
    note = repo.pull()
    if note:
        warn(note)
    d = util.REPO_DIR / "keys"
    d.mkdir(exist_ok=True)
    (d / f"{machine.name}.pub").write_text(line + "\n")
    say(f"Fleet key: {collapse(remote.KEY)}")
    say(f"  {remote.fingerprint(line)}")
    say(repo.push(machine) if repo.commit(f"fleet key for {machine.name}") else "public key already shared with the fleet")
    say(f"\nOn each machine {machine.name} should be able to drive, run:\n  omafleet authorize {machine.name}")
    return 0


def cmd_authorize(a):
    if a.key:
        line = a.key.strip()
    else:
        if not util.NAME_RE.match(a.machine or ""):
            raise Fail("name the machine whose fleet key to accept, or pass --key '<public key>'")
        note = repo.pull()
        if note:
            warn(note)
        f = util.REPO_DIR / "keys" / f"{a.machine}.pub"
        if f.is_symlink() or not f.is_file():
            raise Fail(f"{a.machine} has not shared a fleet key yet; run omafleet ssh-key on {a.machine} first")
        line = f.read_text().strip()
    fp = remote.fingerprint(line)
    if not fp:
        raise Fail("that is not a valid ssh public key")
    say(f"Key: {clean(fp, 200)}")
    say("It will be able to " + ("run only omafleet on this machine (import, baseline, status, checkin)."
                                 if not a.unlocked else paint("log in to this machine with a full shell.", "yellow")))
    say("Check the fingerprint against the one omafleet ssh-key printed on the other machine.")
    if not a.yes and not confirm("Add this key to ~/.ssh/authorized_keys?"):
        say("Nothing was changed.")
        return 0
    say("Added." if remote.authorize(line, locked=not a.unlocked) else "That key is already authorized; nothing was changed.")
    if run(["systemctl", "is-active", "sshd"])[1].strip() != "active":
        warn("sshd is not running here, so nothing can connect yet: sudo systemctl enable --now sshd")
    return 0


def cmd_whoami(a):
    machine = util.load_machine(required=False)
    say(json.dumps({"omafleet": util.VERSION, "machine": machine.name if machine else ""}))
    return 0


def cmd_ssh_gate(a):
    return main(remote.gate_args(os.environ.get("SSH_ORIGINAL_COMMAND", "")))


# ------------------------------------------------------------------- doctor

def cmd_doctor(a):
    bad = 0

    def check(ok, text, hint=""):
        nonlocal bad
        level = "ok" if ok is True else "warn" if ok is None else "fail"
        bad += level == "fail"
        sym = {"ok": paint("✓", "green"), "warn": paint("!", "yellow"), "fail": paint("✗", "red")}[level]
        say(f"  {sym} {clean(text, 200)}" + (paint(f"  ({clean(hint, 200)})", "dim") if hint and level != "ok" else ""))

    say(paint("Setup", "bold"))
    machine = None
    try:
        machine = util.load_machine()
        check(True, f"machine profile: {machine.name} [{', '.join(machine.tags)}]" + (f", held at Omarchy {machine.hold}" if machine.hold else ""))
    except Fail as e:
        check(False, str(e))
    check(True if util.have("omafleet") else None, "omafleet command on PATH", "run omafleet init to link it into ~/.local/bin")
    check(util.have("git"), "git installed")
    check(True if util.have("gum") else None, "gum installed", "import falls back to plain yes/no questions")
    check(True if util.have("yay") else None, "yay installed", "needed for AUR packages")
    if not repo.exists():
        check(False, "fleet repo", "run omafleet init [git-url]")
    else:
        url = repo.remote_url()
        if not url:
            check(None, "fleet repo has no remote", "other machines cannot pull; add one with omafleet init <git-url>, or use omafleet export")
        else:
            v = repo.visibility(url)
            check(False if v == "public" else None if v == "unknown" else True, f"fleet repo remote is {v}: {url}",
                  "it must be private" if v == "public" else "could not confirm it is private")
    results, local = [], capture.Local()
    if machine and (util.REPO_DIR / "baseline.json").is_file():
        try:
            _, baseline, local, results, _ = load_all(pull=False)
            n = plan.drifted(results)
            check(True if n == 0 else None, f"baseline from {baseline['machine']}: {n} item(s) differ here", "see omafleet import --dry-run")
        except Fail as e:
            check(False, str(e))
    else:
        check(None, "no baseline yet", "run omafleet baseline on the machine the fleet should match")

    say(paint("\nPlugin dependencies", "bold"))
    declared = {r["name"]: r["item"] for r in results if r["item"]["kind"] == "plugin"}
    any_dep = False
    for pid, p in sorted(local.plugins().items()):
        item = declared.get(pid, {"name": pid, "requires": []})
        groups = plan.requires_of(item)
        if not groups or p["first_party"]:
            continue
        any_dep = True
        miss = plan.missing_requires(item, local)
        check(True if not miss else False, f"{pid} needs {', '.join(groups)}" + (f": missing {', '.join(miss)}" if miss else ""),
              plan.REQUIRE_HINTS.get(pid, "install it, then rerun doctor"))
    if not any_dep:
        say("  no installed plugin declares a dependency")

    say(paint("\nServices", "bold"))
    for scope, extra in (("system", []), ("user", ["--user"])):
        code, out, _ = run(["systemctl"] + extra + ["--failed", "--no-legend", "--plain"])
        units = [line.split()[0] for line in out.splitlines() if line.split()]
        check(True if not units else False, f"{scope} units failed: {', '.join(units[:8]) if units else 'none'}",
              f"systemctl {'--user ' if extra else ''}status <unit>")
    return 1 if bad else 0


# ----------------------------------------------------------- rollback/export

def cmd_rollback(a):
    d, journal = apply.last_journal()
    if not d:
        say("No import to roll back.")
        return 0
    files = [x for x in journal["actions"] if x.get("type") == "file"]
    say(paint(f"Last import: {journal['when']} (baseline from {clean(journal.get('baseline_machine'), 64)})", "bold"))
    say(f"  {len(files)} file(s) to restore" + (", some with sudo" if any(f.get("sudo") for f in files) else ""))
    if not a.yes and not confirm("Restore these files to how they were before that import?"):
        say("Nothing was changed.")
        return 0
    return 1 if apply.rollback(d, journal) else 0


def cmd_export(a):
    out = repo.export(a.output)
    say(f"Wrote {out}. Apply it on another machine with: omafleet import --from {out.name}")
    return 0


# --------------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(prog="omafleet", description="Keep every Omarchy machine you own matched to one baseline.")
    p.add_argument("--version", action="version", version=f"omafleet {util.VERSION}")
    sub = p.add_subparsers(dest="cmd", metavar="command")

    s = sub.add_parser("init", help="set up this machine and the fleet repo")
    s.add_argument("url", nargs="?", help="private git repo that holds the fleet baseline")
    s.add_argument("--name", help="this machine's name (default: hostname)")
    s.add_argument("--tags", help="comma-separated tags (default: detected, e.g. laptop,intel)")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("baseline", help="capture this machine as the baseline, commit and push")
    s.add_argument("--yes", action="store_true", help="replace another machine's baseline without asking")
    s.add_argument("--on", metavar="MACHINE", help="make another fleet machine the baseline, over ssh")
    s.add_argument("--review-packages", action="store_true", help="choose again which packages are part of the baseline")
    s.set_defaults(fn=cmd_baseline)

    s = sub.add_parser("import", help="plan, review and apply what this machine is missing")
    s.add_argument("--dry-run", action="store_true", help="plan only, change nothing")
    s.add_argument("--yes", action="store_true", help="add what is missing and match theme and font, without questions")
    s.add_argument("--from", dest="bundle", metavar="FILE", help="use an offline export instead of the fleet repo")
    s.add_argument("--choose", action="store_true", help="tick items one by one instead of the short summary")
    s.add_argument("--adopt", action="store_true", help=argparse.SUPPRESS)
    s.add_argument("--replace", action="store_true",
                   help="no questions: also replace config files that differ here (a backup of each is kept)")
    s.add_argument("--pushed-by", metavar="MACHINE", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("compare", help="read-only table of every machine against the baseline")
    s.add_argument("--all", action="store_true", help="include items that match everywhere")
    s.add_argument("--no-pull", action="store_true", help="do not contact the fleet repo")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("status", help="how this machine, or another one over ssh, differs from the baseline")
    s.add_argument("machine", nargs="?", help="another fleet machine (default: this one, no network)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("checkin", help="report this machine's state to the fleet without changing it")
    s.set_defaults(fn=cmd_checkin)

    s = sub.add_parser("machines", help="list fleet machines and whether they are online (via Tailscale)")
    s.add_argument("--fetch", action="store_true", help="pull the fleet repo first")
    s.add_argument("--discover", action="store_true", help="also ask other online Tailscale machines over ssh whether they have omafleet")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_machines)

    s = sub.add_parser("push", help="run omafleet import on another machine over ssh")
    s.add_argument("machine", nargs="?")
    s.add_argument("--all", action="store_true", help="every online machine, one at a time")
    s.add_argument("--dry-run", action="store_true", help="show that machine's plan without changing anything")
    s.set_defaults(fn=cmd_push)

    s = sub.add_parser("send", help="set up a new machine from this one, over Tailscale")
    s.add_argument("host", nargs="?", help="its Tailscale name; left out, new devices in your tailnet are offered")
    s.add_argument("--user", help="login name there, when it differs from yours")
    s.add_argument("--yes", action="store_true", help="skip the confirmation")
    s.add_argument("--no-link", action="store_true", help="copy the setup only; do not connect the new machine to the setup repo")
    s.set_defaults(fn=cmd_send)

    s = sub.add_parser("ssh", help="open a shell on another fleet machine")
    s.add_argument("machine")
    s.set_defaults(fn=cmd_ssh)

    s = sub.add_parser("ssh-key", help="create this fleet's dedicated ssh key and share its public half")
    s.set_defaults(fn=cmd_ssh_key)

    s = sub.add_parser("authorize", help="let another machine's fleet key drive this one")
    s.add_argument("machine", nargs="?", help="the machine that ran omafleet ssh-key")
    s.add_argument("--key", help="a public key line, instead of one shared through the fleet repo")
    s.add_argument("--unlocked", action="store_true", help="allow a full shell instead of only omafleet")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_authorize)

    s = sub.add_parser("whoami")
    s.set_defaults(fn=cmd_whoami)
    s = sub.add_parser("ssh-gate")
    s.set_defaults(fn=cmd_ssh_gate)

    s = sub.add_parser("doctor", help="check setup, plugin dependencies and failed services")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("rollback", help="restore the files the last import changed")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_rollback)

    s = sub.add_parser("export", help="write an offline bundle instead of using git")
    s.add_argument("-o", "--output", default="omafleet-export.tar.gz")
    s.set_defaults(fn=cmd_export)

    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 2
    try:
        return a.fn(a)
    except Fail as e:
        print(paint(f"omafleet: {e}", "red"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nomafleet: interrupted", file=sys.stderr)
        return 130
