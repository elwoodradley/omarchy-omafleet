"""Apply chosen items, with a backup and a journal so the import can be rolled back."""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from . import capture, util
from .capture import read_file
from .util import call, collapse, paint, run, say


def _sudo_read(path):
    code, out, _ = run(["sudo", "cat", "--", str(path)])
    return out.encode() if code == 0 else None


def _sudo_install(data, dest, mode):
    (util.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=util.DATA_DIR / "tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return call(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", f"{mode:o}", "--", tmp, str(dest)]) == 0
    finally:
        os.unlink(tmp)


def _write_home(data, dest, mode):
    dest = Path(dest)
    if dest.is_symlink():
        dest = dest.resolve()
    if not util.inside(dest.parent, util.HOME) or util.secret_reason(dest):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".omafleet-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, dest)
        return True
    except OSError:
        if os.path.exists(tmp):
            os.unlink(tmp)
        return False


class Run:
    def __init__(self, src, local, baseline):
        self.src, self.local = Path(src), local
        self.stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = util.BACKUP_DIR / self.stamp
        (self.dir / "files").mkdir(parents=True, exist_ok=True)
        self.journal = {"when": self.stamp, "baseline_machine": baseline.get("machine", ""),
                        "baseline_captured": baseline.get("captured", ""), "actions": []}
        self.failed = []
        self._n = 0

    def log(self, **action):
        self.journal["actions"].append(action)
        (self.dir / "journal.json").write_text(json.dumps(self.journal, indent=1) + "\n")

    def step(self, label, ok):
        say((paint("  ✓ ", "green") if ok else paint("  ✗ ", "red")) + util.clean(label))
        if not ok:
            self.failed.append(label)
        return ok

    # -- kinds
    def packages(self, names, aur):
        if not names:
            return
        tool = ["yay", "-S", "--needed", "--"] if aur else ["sudo", "pacman", "-S", "--needed", "--"]
        say(paint(f"\nInstalling {len(names)} {'AUR ' if aur else ''}package(s)", "bold"))
        ok = call(tool + names) == 0
        installed = set(run(["pacman", "-Qq"])[1].split())
        done = [n for n in names if n in installed]
        if done:
            self.log(type="pkg", aur=aur, names=done)
        self.step(("yay -S " if aur else "pacman -S ") + " ".join(names), ok and len(done) == len(names))

    def plugin(self, res):
        item, pid = res["item"], res["name"]
        if res["status"] == "missing":
            # Always through `omarchy plugin add`, without --yes, so Omarchy's own
            # third-party warning is shown on this machine too.
            cmd = ["omarchy", "plugin", "add", item["url"]] + (["--enable"] if item["enabled"] else [])
            ok = call(cmd) == 0 and (util.PLUGINS_DIR / pid).is_dir()
            if ok:
                self.log(type="plugin", id=pid, action="add")
            self.step(f"plugin add {pid}", ok)
        elif item["enabled"]:
            place = ["--section", item["bar_section"]] if item.get("bar_section") else []
            ok = call(["omarchy", "plugin", "enable", pid] + place) == 0
            if ok:
                self.log(type="plugin", id=pid, action="enable")
            self.step(f"plugin enable {pid}", ok)
        else:
            ok = call(["omarchy", "plugin", "disable", pid]) == 0
            if ok:
                self.log(type="plugin", id=pid, action="disable")
            self.step(f"plugin disable {pid}", ok)

    def file(self, res):
        item = res["item"]
        dest = self.local.target(item)
        label = f"{item['path']}"
        if dest is None:
            return self.step(label + " (no place for it here)", False)
        data = read_file(self.src / item["store"], util.MAX_ASSET_BYTES)
        if not isinstance(data, bytes) or util.sha256(data) != item["sha256"]:
            return self.step(label + " (stored copy does not match the baseline)", False)
        sudo = bool(item.get("sudo"))
        existing = read_file(dest, util.MAX_ASSET_BYTES)
        if existing == "unreadable":
            existing = _sudo_read(dest) if sudo else None
            if existing is None:
                return self.step(label + " (cannot read the current file to back it up)", False)
        if item.get("scrub"):
            data = util.restore_secrets(data, existing)
        backup = None
        if existing is not None:
            self._n += 1
            backup = f"files/{self._n:04d}"
            p = self.dir / backup
            p.write_bytes(existing)
            p.chmod(0o600)
        old_mode = self.local.file_mode(item)
        ok = _sudo_install(data, dest, item["mode"]) if sudo else _write_home(data, dest, item["mode"])
        if ok:
            self.log(type="file", path=str(dest), sudo=sudo, backup=backup, mode=old_mode)
        self.step(("write " if backup is None else "update ") + label, ok)

    def bar(self, res):
        """Match the baseline's bar: same widgets, same places, same plugins on. Other shell.json settings stay."""
        obj = self.local.shell_obj()
        existing = read_file(util.SHELL_JSON)
        if obj is None or not isinstance(existing, bytes):
            return self.step("bar layout (this machine's shell.json cannot be read)", False)
        known = set(capture.Local().plugins())          # after any plugins this import just added
        want = capture.bar_filter(res["item"]["data"], known)
        have = capture.bar_state(obj)
        new = dict(obj)
        bar = dict(obj["bar"]) if isinstance(obj.get("bar"), dict) else {}
        # A widget keeps this machine's own token-like settings wherever it ends up on the bar.
        mine = {e["id"]: e for entries in list(have["layout"].values()) + [have["plugins"]] for e in entries}
        keep = lambda entries: [util._restore(e, mine.get(e["id"])) for e in entries]
        bar["layout"] = {section: keep(entries) for section, entries in want["layout"].items()}
        new["bar"] = bar
        if want["plugins"] or "plugins" in obj:
            new["plugins"] = keep(want["plugins"])
        if want["disabledPlugins"] or "disabledPlugins" in obj:
            new["disabledPlugins"] = want["disabledPlugins"]
        self._n += 1
        backup = f"files/{self._n:04d}"
        (self.dir / backup).write_bytes(existing)
        (self.dir / backup).chmod(0o600)
        mode = capture.file_mode(util.SHELL_JSON) or 0o644
        ok = _write_home((json.dumps(new, indent=2, ensure_ascii=False) + "\n").encode(), util.SHELL_JSON, mode)
        if ok:
            self.log(type="file", path=str(util.SHELL_JSON), sudo=False, backup=backup, mode=mode)
        self.step("bar layout", ok)

    def service(self, res):
        item = res["item"]
        verb = "enable" if item["state"] == "enabled" else "disable"
        base = ["systemctl", "--user"] if item["scope"] == "user" else ["sudo", "systemctl"]
        ok = call(base + [verb, "--now", "--", item["unit"]]) == 0
        if ok:
            self.log(type="service", unit=item["unit"], scope=item["scope"], action=verb)
        self.step(f"{verb} {res['name']}", ok)

    def omarchy(self, res):
        item = res["item"]
        what = "theme" if item["kind"] == "omarchy.theme" else "font"
        before = self.local.theme() if what == "theme" else self.local.font()
        if what == "theme" and item.get("theme_url") and not self.local.has_theme(item["value"]):
            if call(["omarchy", "theme", "install", item["theme_url"]]) != 0:
                return self.step(f"theme install {item['theme_url']}", False)
        if what == "theme" and not self.local.has_theme(item["value"]):
            return self.step(f"theme set {item['value']} (that theme is not installed here)", False)
        ok = call(["omarchy", what, "set", item["value"]]) == 0
        if ok:
            self.log(type="omarchy", what=what, previous=before)
        self.step(f"{what} set {item['value']}", ok)


def run_plan(todo, src, local, baseline):
    r = Run(src, local, baseline)
    by = lambda kind: [t for t in todo if t["item"]["kind"] == kind]
    r.packages([t["name"] for t in by("pkg.repo")], aur=False)
    r.packages([t["name"] for t in by("pkg.aur")], aur=True)
    # Theme and font go last, after a custom theme's own files have been written.
    late = ("bar", "omarchy.theme", "omarchy.font")
    rest = ([t for t in todo if t["item"]["kind"] not in ("pkg.repo", "pkg.aur") + late]
            + [t for t in todo if t["item"]["kind"] in late])
    if rest:
        say(paint("\nApplying", "bold"))
    for t in rest:
        kind = t["item"]["kind"]
        if kind == "plugin":
            r.plugin(t)
        elif kind == "file":
            r.file(t)
        elif kind == "service":
            r.service(t)
        elif kind == "bar":
            r.bar(t)
        elif kind in ("omarchy.theme", "omarchy.font"):
            r.omarchy(t)
    r.log(type="end", failed=r.failed)
    return r


# ------------------------------------------------------------------ rollback

def last_journal():
    if not util.BACKUP_DIR.is_dir():
        return None, None
    for d in sorted(util.BACKUP_DIR.iterdir(), reverse=True):
        f = d / "journal.json"
        if f.is_file():
            try:
                j = json.loads(f.read_text())
            except ValueError:
                continue
            if not j.get("rolled_back") and any(a.get("type") != "end" for a in j.get("actions", [])):
                return d, j
    return None, None


def rollback(d, journal):
    """Restore files; say how to undo the rest. Returns the number of failures."""
    bad = 0
    others = []
    for a in reversed(journal["actions"]):
        if a.get("type") != "file":
            if a.get("type") != "end":
                others.append(a)
            continue
        dest, sudo = Path(a["path"]), bool(a.get("sudo"))
        if a.get("backup"):
            data = (d / a["backup"]).read_bytes()
            mode = a.get("mode") or 0o644
            ok = _sudo_install(data, dest, mode) if sudo else _write_home(data, dest, mode)
            verb = "restored"
        else:
            if sudo:
                ok = call(["sudo", "rm", "-f", "--", str(dest)]) == 0
            else:
                try:
                    dest.unlink(missing_ok=True)
                    ok = True
                except OSError:
                    ok = False
            verb = "removed (it did not exist before the import)"
        say((paint("  ✓ ", "green") if ok else paint("  ✗ ", "red")) + f"{collapse(dest)} {verb}")
        bad += 0 if ok else 1
    if others:
        say("\nNot undone automatically; undo by hand if you want to:")
        for a in others:
            if a["type"] == "pkg":
                say(f"  {'yay' if a.get('aur') else 'sudo pacman'} -Rns {' '.join(a['names'])}")
            elif a["type"] == "plugin":
                undo = {"add": "remove", "enable": "disable", "disable": "enable"}[a["action"]]
                say(f"  omarchy plugin {undo} {a['id']}")
            elif a["type"] == "service":
                undo = "disable" if a["action"] == "enable" else "enable"
                pre = "systemctl --user" if a["scope"] == "user" else "sudo systemctl"
                say(f"  {pre} {undo} --now {a['unit']}")
            elif a["type"] == "omarchy":
                say(f"  omarchy {a['what']} set {json.dumps(a['previous'])}")
    if not bad:
        journal["rolled_back"] = True
        (d / "journal.json").write_text(json.dumps(journal, indent=1) + "\n")
    return bad
