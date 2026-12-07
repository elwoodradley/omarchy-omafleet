"""Probe this machine, and build a baseline from it."""

import configparser
import json
import os
import re
import stat
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import util
from .util import Fail, collapse, expand, run

FLEET_TEMPLATE = """\
# omafleet: what the baseline machine shares with the fleet.
#
# You do not need to edit this file. Without changes a baseline shares your
# apps (never drivers or other hardware packages), plugins, bar layout, theme,
# font, and the usual config: shell, terminal, Hyprland keybindings, look and
# input.
#
# Everything below is for when you want more. After editing, on the baseline
# machine run: omafleet baseline

[dotfiles]
defaults = true              # the usual config listed above
# More files or folders under your home. Secrets (~/.ssh, keyrings, tokens,
# .env, browser profiles) are refused even if listed.
paths = [
  # "~/.config/omarchy/shell.json",   # bar layout
  # "~/.config/hypr/autostart.lua",
]

[system]
# Files outside your home, written with sudo on import after showing a diff.
paths = [
  # "/etc/bluetooth/main.conf",
]

[services]
system = [
  # "sshd.service",
]
user = [
  # "syncthing.service",
]

[bar]
sync = true                  # same widgets in the same places, same plugins switched on

[packages]
# Packages you installed that should stay on the baseline machine only.
# `omafleet baseline --review-packages` lets you tick them instead; what you
# untick there is remembered in packages-ignore.txt, next to this file.
ignore = []
include_hardware = false     # true also shares drivers, kernels, firmware

[browser]
# Settings and extension lists only; never history, cookies, logins or profiles.
firefox_policies = false     # /etc/firefox/policies/policies.json
firefox_userjs = false       # user.js in the default Firefox profile
librewolf_overrides = false  # ~/.librewolf/librewolf.overrides.cfg
chromium_policies = []       # file names in /etc/chromium/policies/managed/
brave_policies = []          # file names in /etc/brave/policies/managed/

[rules]
# Per-item rules, keyed section:name.
#   only / except  machine tags (a machine's name counts as a tag)
#   min_omarchy    wait on machines running or held at an older Omarchy
#   requires       packages or commands a plugin needs; "a|b" means either
# "packages.repo:rocm-smi-lib" = { only = ["amd"] }
# "plugins:acme.weather" = { min_omarchy = "4.6", requires = ["curl"] }
"""

BROWSER_SYSTEM = {
    "firefox_policies": "/etc/firefox/policies/policies.json",
}
POLICY_DIRS = {
    "chromium_policies": "/etc/chromium/policies/managed",
    "brave_policies": "/etc/brave/policies/managed",
}
LIBREWOLF_OVERRIDES = "~/.librewolf/librewolf.overrides.cfg"
FIREFOX_USERJS = "firefox-profile:user.js"


BAR_SECTIONS = ("left", "centerBegin", "center", "centerEnd", "right", "tray")


def bar_state(obj):
    """The part of shell.json that says which widgets and plugins are on, and where."""
    bar = obj.get("bar") if isinstance(obj.get("bar"), dict) else {}
    layout = bar.get("layout") if isinstance(bar.get("layout"), dict) else {}
    return {
        "layout": {s: [e for e in layout.get(s, []) if isinstance(e, dict) and isinstance(e.get("id"), str)]
                   for s in BAR_SECTIONS if isinstance(layout.get(s), list)},
        "plugins": [e for e in obj.get("plugins", []) if isinstance(e, dict) and isinstance(e.get("id"), str)]
                   if isinstance(obj.get("plugins"), list) else [],
        "disabledPlugins": [e for e in obj.get("disabledPlugins", []) if isinstance(e, str)]
                           if isinstance(obj.get("disabledPlugins"), list) else [],
    }


def bar_filter(state, known):
    """Drop widgets and plugins this machine does not have, so a skipped plugin is not a permanent difference."""
    return {
        "layout": {s: [e for e in entries if e["id"] in known] for s, entries in state["layout"].items()},
        "plugins": [e for e in state["plugins"] if e["id"] in known],
        "disabledPlugins": [e for e in state["disabledPlugins"] if e in known],
    }


def bar_canon(state):
    return json.dumps(util._scrub(state), sort_keys=True)


def load_fleet(repo):
    f = Path(repo) / "fleet.toml"
    if not f.is_file():
        return {}
    try:
        return tomllib.loads(f.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Fail(f"cannot read fleet.toml: {e}")


def _strlist(value, what):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise Fail(f"fleet.toml: {what} must be a list of strings")
    return value


def read_file(path, limit=util.MAX_FILE_BYTES):
    """Bytes of a regular file within the size limit, 'unreadable', or None when absent."""
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return "unreadable"
        with open(path, "rb") as fh:
            return fh.read(limit + 1)
    except FileNotFoundError:
        return None
    except (NotADirectoryError, IsADirectoryError):
        return None
    except OSError:
        return "unreadable"


def file_mode(path):
    try:
        return stat.S_IMODE(os.stat(path).st_mode) & 0o777
    except OSError:
        return None


class Local:
    """Lazy, cached view of this machine. Tests replace the probes."""

    def __init__(self):
        self._cache = {}

    def _once(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    # -- omarchy
    def omarchy_version(self):
        return self._once("ver", lambda: run(["omarchy", "version"])[1].strip())

    def theme(self):
        return self._once("theme", lambda: run(["omarchy", "theme", "current"])[1].strip())

    def font(self):
        return self._once("font", lambda: run(["omarchy", "font", "current"])[1].strip())

    def theme_dir(self):
        """The current theme's folder when it is user-installed, else None (stock themes ship with Omarchy)."""
        try:
            slug = (util.HOME / ".local/state/omarchy/current/theme.name").read_text().strip()
        except OSError:
            return None
        d = util.HOME / ".config/omarchy/themes" / slug
        return d if re.fullmatch(r"[A-Za-z0-9._-]{1,100}", slug) and d.is_dir() and not d.is_symlink() else None

    def shell_obj(self):
        """Parsed shell.json, or None when it is missing or not JSON."""
        try:
            obj = json.loads(util.SHELL_JSON.read_text())
        except (OSError, ValueError):
            return None
        return obj if isinstance(obj, dict) else None

    def has_theme(self, name):
        slug = name.lower().replace(" ", "-")
        if not re.fullmatch(r"[a-z0-9._-]{1,100}", slug):
            return False
        stock = Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "themes" / slug
        return (util.HOME / ".config/omarchy/themes" / slug).is_dir() or stock.is_dir()

    # -- plugins
    def plugins(self):
        return self._once("plugins", self._probe_plugins)

    def _probe_plugins(self):
        code, out, _ = run(["omarchy", "plugin", "list", "--json"])
        try:
            rows = json.loads(out) if code == 0 else []
        except ValueError:
            rows = []
        sections = {}
        try:
            layout = json.loads(util.SHELL_JSON.read_text()).get("bar", {}).get("layout", {})
            for section, entries in layout.items():
                for e in entries if isinstance(entries, list) else []:
                    if isinstance(e, dict) and isinstance(e.get("id"), str):
                        sections.setdefault(e["id"], section)
        except (OSError, ValueError, AttributeError):
            pass
        found = {}
        for r in rows if isinstance(rows, list) else []:
            pid = r.get("id") if isinstance(r, dict) else None
            if not isinstance(pid, str) or not util.PLUGIN_ID_RE.match(pid):
                continue
            first = bool(r.get("firstParty"))
            url = None
            if not first:
                d = util.PLUGINS_DIR / pid
                if (d / ".git").exists():
                    c, o, _ = run(["git", "-C", str(d), "remote", "get-url", "origin"])
                    if c == 0 and o.strip():
                        url = re.sub(r"^(https?://)[^/@]+@", r"\1", o.strip())
            found[pid] = {"enabled": bool(r.get("enabled")), "first_party": first,
                          "url": url, "section": sections.get(pid, "")}
        return found

    # -- packages
    def _pkgs(self, key, args):
        return self._once(key, lambda: set(run(["pacman"] + args)[1].split()))

    def installed(self):
        return self._pkgs("installed", ["-Qq"])

    def explicit_repo(self):
        return self._pkgs("qen", ["-Qqen"])

    def explicit_aur(self):
        return self._pkgs("qem", ["-Qqem"])

    def in_repos(self):
        return self._pkgs("sl", ["-Slq"])

    def default_pkgs(self):
        """Everything Omarchy itself installs on some machine: its default set and every list its installer ships."""
        def probe():
            names = set(run(["omarchy-pkg-defaults"])[1].split())
            lists = Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "install"
            for f in sorted(lists.glob("*.packages")):
                try:
                    for line in f.read_text().splitlines():
                        line = line.split("#", 1)[0].strip()
                        if line:
                            names.add(line)
                except OSError:
                    pass
            return names
        return self._once("defaults", probe)

    def kernel_pkgs(self):
        """Installed kernels, whatever they are called, and their headers."""
        def probe():
            images = [str(p) for p in Path("/usr/lib/modules").glob("*/vmlinuz")]
            names = set(run(["pacman", "-Qqo"] + images)[1].split()) if images else set()
            return names | {n + "-headers" for n in names}
        return self._once("kernels", probe)

    def has_command(self, name):
        return util.have(name)

    # -- services
    def service_state(self, unit, scope):
        def probe():
            cmd = ["systemctl"] + (["--user"] if scope == "user" else []) + ["is-enabled", "--", unit]
            out = run(cmd)[1].strip().splitlines()
            word = out[0] if out else ""
            if word.startswith("enabled") or word in ("alias", "linked"):
                return "enabled"
            if word in ("", "not-found"):
                return "absent"
            return "disabled"
        return self._once(("svc", unit, scope), probe)

    # -- files
    def firefox_profile(self):
        return self._once("ffprofile", self._probe_firefox_profile)

    def _probe_firefox_profile(self):
        for base in (util.HOME / ".config/mozilla/firefox", util.HOME / ".mozilla/firefox"):
            rel = None
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read(base / "installs.ini")
                rel = next((cp.get(s, "Default") for s in cp.sections() if cp.get(s, "Default", fallback="")), None)
            except configparser.Error:
                pass
            if not rel:
                cp = configparser.ConfigParser(interpolation=None)
                try:
                    cp.read(base / "profiles.ini")
                    profs = [s for s in cp.sections() if s.lower().startswith("profile")]
                    chosen = [s for s in profs if cp.get(s, "Default", fallback="") == "1"] or profs
                    rel = cp.get(chosen[0], "Path", fallback=None) if chosen else None
                except configparser.Error:
                    pass
            if rel:
                p = Path(rel) if os.path.isabs(rel) else base / rel
                if p.is_dir() and util.inside(p, util.HOME):
                    return p
        return None

    def target(self, item):
        """Where a file item lives on this machine, or None if it has no home here yet."""
        p = item["path"]
        if p.startswith("firefox-profile:"):
            prof = self.firefox_profile()
            return prof / p.split(":", 1)[1] if prof else None
        return expand(p)

    def file_bytes(self, item):
        dest = self.target(item)
        if dest is None:
            return None
        data = read_file(dest, util.MAX_ASSET_BYTES)
        if isinstance(data, bytes) and item.get("scrub"):
            data = util.scrub_json(data) or data
        return data

    def file_mode(self, item):
        dest = self.target(item)
        return file_mode(dest) if dest else None


# ------------------------------------------------------------------ baseline

def _rule(rules, key):
    r = rules.get(key, {})
    if not isinstance(r, dict):
        raise Fail(f"fleet.toml: rule for {key} must be a table")
    out = {}
    for k in ("only", "except", "requires"):
        if k in r:
            out[k] = _strlist(r[k], f"rules.{key}.{k}")
    if "min_omarchy" in r:
        out["min_omarchy"] = str(r["min_omarchy"])
    return out


def build_baseline(local, machine, fleet):
    """Returns (manifest dict, {store path: bytes}, [warnings])."""
    rules = fleet.get("rules", {}) or {}
    items, files, notes = [], {}, []

    def add(section, name, kind, **payload):
        key = f"{section}:{name}"
        item = {"key": key, "section": section, "name": name, "kind": kind}
        item.update(payload)
        item.update(_rule(rules, key))
        items.append(item)
        return item

    # omarchy
    add("omarchy", "version", "omarchy.version", value=local.omarchy_version())
    theme_dir = local.theme_dir()
    if local.theme():
        url = None
        if theme_dir and (theme_dir / ".git").exists():
            c, o, _ = run(["git", "-C", str(theme_dir), "remote", "get-url", "origin"])
            url = re.sub(r"^(https?://)[^/@]+@", r"\1", o.strip()) if c == 0 and o.strip() else None
        add("omarchy", "theme", "omarchy.theme", value=local.theme(), **({"theme_url": url} if url else {}))
    if local.font():
        add("omarchy", "font", "omarchy.font", value=local.font())

    # which widgets are on the bar, in what order, and which plugins are switched on
    shell = local.shell_obj()
    if shell is not None and (fleet.get("bar", {}) or {}).get("sync", True):
        add("omarchy", "bar", "bar", data=util._scrub(bar_state(shell)))

    # plugins
    for pid, p in sorted(local.plugins().items()):
        if p["first_party"]:
            add("plugins", pid, "plugin", first_party=True, enabled=p["enabled"])
        else:
            if not p["url"]:
                notes.append(f"plugin {pid} has no git remote; other machines cannot install it")
            add("plugins", pid, "plugin", first_party=False, enabled=p["enabled"],
                url=p["url"], bar_section=p["section"])

    # packages
    pk = fleet.get("packages", {}) or {}
    ignore = set(_strlist(pk.get("ignore"), "packages.ignore")) | local.default_pkgs()
    hardware = 0
    for section, kind, names in (("packages.repo", "pkg.repo", local.explicit_repo()), ("packages.aur", "pkg.aur", local.explicit_aur())):
        for name in sorted(names - ignore):
            if not util.PKG_RE.match(name):
                continue
            if (util.is_hardware(name) or name in local.kernel_pkgs()) and not pk.get("include_hardware", False):
                hardware += 1
                continue
            add(section, name, kind)
    if hardware:
        notes.append(f"{hardware} hardware package(s) (drivers, kernel, firmware) stay on this machine")

    def add_file(section, shown, src, store, sudo, scrub=False, limit=util.MAX_FILE_BYTES):
        data = read_file(src, limit)
        if data is None:
            return False
        if data == "unreadable":
            notes.append(f"{shown}: not a readable regular file under {limit // (1024 * 1024)} MiB; skipped")
            return False
        why = util.secret_content(data)
        if why:
            notes.append(f"{shown}: {why}; skipped")
            return False
        if scrub:
            data = util.scrub_json(data) or data
        files[store] = data
        add(section, shown, "file", path=shown, store=store, sha256=util.sha256(data),
            mode=file_mode(src) or 0o644, sudo=sudo, scrub=scrub)
        return True

    # a custom theme travels with the baseline: by its git URL, or as files when it is local
    if theme_dir and not (theme_dir / ".git").exists():
        total = 0
        for f in sorted(p for p in theme_dir.rglob("*") if p.is_file() and not p.is_symlink())[: util.MAX_DIR_FILES]:
            shown = collapse(f)
            total += f.stat().st_size
            if total > util.MAX_THEME_BYTES:
                notes.append(f"theme {local.theme()}: larger than {util.MAX_THEME_BYTES // (1024 * 1024)} MiB; the rest of its files stay here")
                break
            add_file("omarchy", shown, f, "files/home/" + shown[2:], False, util.wants_scrub(shown), util.MAX_ASSET_BYTES)

    # dotfiles
    df = fleet.get("dotfiles", {}) or {}
    listed = _strlist(df.get("paths"), "dotfiles.paths")
    wanted = [p for p in (util.DEFAULT_DOTFILES if df.get("defaults", True) else []) if p not in listed] + listed
    for raw in wanted:
        root = expand(raw)
        if not util.inside(root, util.HOME) or ".." in Path(raw).parts:
            notes.append(f"{raw}: dotfiles must live under your home; skipped")
            continue
        if root.is_dir():
            found = sorted(p for p in root.rglob("*") if p.is_file())[: util.MAX_DIR_FILES + 1]
            if len(found) > util.MAX_DIR_FILES:
                notes.append(f"{raw}: more than {util.MAX_DIR_FILES} files; only the first {util.MAX_DIR_FILES} are captured")
                found = found[: util.MAX_DIR_FILES]
        else:
            found = [root]
        for f in found:
            shown = collapse(f)
            why = util.secret_reason(f) or util.secret_reason(f.resolve())
            if why:
                notes.append(f"{shown}: {why}; secrets never travel, skipped")
                continue
            if shown in util.MACHINE_LOCAL and f"dotfiles:{shown}" not in rules:
                rules = dict(rules)
                rules[f"dotfiles:{shown}"] = {"only": [machine.name]}
                notes.append(f"{shown}: describes this machine's hardware; kept to '{machine.name}' only")
            if not add_file("dotfiles", shown, f, "files/home/" + shown[2:], False, util.wants_scrub(shown)):
                if not f.exists() and raw in listed:
                    notes.append(f"{shown}: listed in fleet.toml but not found here")

    # system files
    sy = fleet.get("system", {}) or {}
    for raw in _strlist(sy.get("paths"), "system.paths"):
        p = Path(raw)
        if not p.is_absolute() or ".." in p.parts or util.inside(p, util.HOME):
            notes.append(f"{raw}: system paths must be absolute and outside your home; skipped")
            continue
        if not add_file("system", raw, p, "files/root" + raw, True) and not p.exists():
            notes.append(f"{raw}: listed in fleet.toml but not found here")

    # services
    sv = fleet.get("services", {}) or {}
    for scope in ("system", "user"):
        for unit in _strlist(sv.get(scope), f"services.{scope}"):
            unit = unit if "." in unit else unit + ".service"
            if not util.UNIT_RE.match(unit):
                notes.append(f"{unit}: not a valid unit name; skipped")
                continue
            name = unit if scope == "system" else "user/" + unit
            add("services", name, "service", unit=unit, scope=scope,
                state=local.service_state(unit, scope))

    # browser
    br = fleet.get("browser", {}) or {}
    for flag, path in BROWSER_SYSTEM.items():
        if br.get(flag, False):
            add_file("browser", path, Path(path), "files/root" + path, True)
    for flag, d in POLICY_DIRS.items():
        for fname in _strlist(br.get(flag), f"browser.{flag}"):
            if not util.POLICY_NAME_RE.match(fname):
                notes.append(f"browser.{flag}: {fname} is not a plain .json file name; skipped")
                continue
            path = f"{d}/{fname}"
            if not add_file("browser", path, Path(path), "files/root" + path, True):
                notes.append(f"{path}: listed in fleet.toml but not found here")
    if br.get("librewolf_overrides", False):
        add_file("browser", LIBREWOLF_OVERRIDES, expand(LIBREWOLF_OVERRIDES),
                 "files/home/.librewolf/librewolf.overrides.cfg", False)
    if br.get("firefox_userjs", False):
        prof = local.firefox_profile()
        if prof:
            add_file("browser", FIREFOX_USERJS, prof / "user.js", "files/firefox/user.js", False)

    manifest = {
        "schema": 1,
        "machine": machine.name,
        "captured": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items": items,
    }
    return manifest, files, notes


# -------------------------------------------------------------------- loading

def _valid_item(it, src):
    """Reject anything a baseline from another machine should never contain."""
    if not isinstance(it, dict):
        return "not an object"
    section, name, kind = it.get("section"), it.get("name"), it.get("kind")
    if section not in util.SECTIONS or not isinstance(name, str) or not name or len(name) > 400:
        return "bad section or name"
    if it.get("key") != f"{section}:{name}":
        return "key does not match section and name"
    for k in ("only", "except", "requires"):
        if k in it and not (isinstance(it[k], list) and all(isinstance(v, str) for v in it[k])):
            return f"bad {k}"
    if kind in ("omarchy.version", "omarchy.theme", "omarchy.font"):
        v = it.get("value")
        url = it.get("theme_url")
        if url is not None and (kind != "omarchy.theme" or not isinstance(url, str) or url.startswith("-")
                                or len(url) > 500 or any(c.isspace() or not c.isprintable() for c in url)):
            return "bad theme url"
        return None if isinstance(v, str) and v and len(v) < 200 and not v.startswith("-") else "bad value"
    if kind == "bar":
        d = it.get("data")
        if name != "bar" or not isinstance(d, dict) or len(json.dumps(d)) > 300000:
            return "bad bar layout"
        layout, plugins, off = d.get("layout"), d.get("plugins"), d.get("disabledPlugins")
        entry_ok = lambda e: isinstance(e, dict) and isinstance(e.get("id"), str) and bool(util.PLUGIN_ID_RE.match(e["id"]))
        if (not isinstance(layout, dict) or any(s not in BAR_SECTIONS or not isinstance(v, list) or not all(map(entry_ok, v))
                                                for s, v in layout.items())
                or not isinstance(plugins, list) or not all(map(entry_ok, plugins))
                or not isinstance(off, list) or not all(isinstance(e, str) and util.PLUGIN_ID_RE.match(e) for e in off)):
            return "bad bar layout"
        return None
    if kind == "plugin":
        if not util.PLUGIN_ID_RE.match(name) or ".." in name:
            return "bad plugin id"
        first = bool(it.get("first_party"))
        if first != name.startswith("omarchy."):
            return "first-party flag does not match the id"
        url = it.get("url")
        if url is not None and (not isinstance(url, str) or url.startswith("-") or len(url) > 500
                                or any(c.isspace() or not c.isprintable() for c in url)):
            return "bad plugin url"
        if it.get("bar_section", "") not in ("", "left", "centerBegin", "center", "centerEnd", "tray", "right"):
            return "bad bar section"
        return None
    if kind in ("pkg.repo", "pkg.aur"):
        return None if util.PKG_RE.match(name) else "bad package name"
    if kind == "service":
        ok = (util.UNIT_RE.match(str(it.get("unit", ""))) and it.get("scope") in ("system", "user")
              and it.get("state") in ("enabled", "disabled", "absent"))
        return None if ok else "bad service"
    if kind == "file":
        path, store = it.get("path"), it.get("store")
        if not isinstance(path, str) or path != name or not isinstance(store, str):
            return "bad file entry"
        if not isinstance(it.get("sha256"), str) or not isinstance(it.get("mode"), int):
            return "bad file entry"
        sp = Path(src) / store
        if (".." in Path(store).parts or not store.startswith("files/") or sp.is_symlink()
                or not sp.is_file() or not util.inside(sp, Path(src) / "files")):
            return "stored copy missing or outside the bundle"
        sudo = bool(it.get("sudo"))
        if path.startswith("firefox-profile:"):
            return None if path == FIREFOX_USERJS and not sudo else "unsupported profile file"
        p = expand(path)
        if not p.is_absolute() or ".." in p.parts:
            return "bad path"
        if sudo:
            return "system file inside a home directory" if util.inside(p, util.HOME) or str(p).startswith("/home/") else None
        if not path.startswith("~/"):
            return "home file outside home"
        if path == LIBREWOLF_OVERRIDES:
            return None
        why = util.secret_reason(p)
        return f"secret path ({why})" if why else None
    return "unknown kind"


def load_baseline(src):
    f = Path(src) / "baseline.json"
    if not f.is_file():
        raise Fail("no baseline yet; on the machine the fleet should match, run: omafleet baseline")
    try:
        m = json.loads(f.read_text())
    except (OSError, ValueError) as e:
        raise Fail(f"cannot read baseline.json: {e}")
    if not isinstance(m, dict) or m.get("schema") != 1 or not isinstance(m.get("items"), list):
        raise Fail("baseline.json is not an omafleet baseline this version understands")
    good, seen = [], set()
    for it in m["items"][:20000]:
        why = _valid_item(it, src)
        if why or it["key"] in seen:
            util.warn(f"ignoring baseline entry {util.clean(it.get('key') if isinstance(it, dict) else it, 80)}: {why or 'duplicate'}")
            continue
        seen.add(it["key"])
        if it["kind"] == "file":
            it["mode"] = it["mode"] & 0o777
        good.append(it)
    m["items"] = good
    m["machine"] = m["machine"] if util.NAME_RE.match(str(m.get("machine", ""))) else "unknown"
    m["captured"] = util.clean(m.get("captured", ""), 40)
    return m
