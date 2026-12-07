#!/usr/bin/python3 -I
"""Run: tests/test_omafleet.py   (standard library only; touches nothing outside a temp dir)"""
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="omafleet-test-")
os.environ["HOME"] = TMP + "/home"
os.environ["OMAFLEET_CONFIG"] = TMP + "/cfg"
os.environ["OMAFLEET_DATA"] = TMP + "/data"
os.makedirs(os.environ["HOME"])
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from omafleet import cli, apply, capture, facts, plan, remote, repo, util  # noqa: E402

HOME = Path(os.environ["HOME"])


class FakeLocal(capture.Local):
    def __init__(self, **kw):
        super().__init__()
        self.kw = kw

    def omarchy_version(self): return self.kw.get("version", "4.5.0-3")
    def theme(self): return self.kw.get("theme", "Tokyo Night")
    def font(self): return self.kw.get("font", "JetBrainsMono Nerd Font")
    def plugins(self): return self.kw.get("plugins", {})
    def installed(self): return set(self.kw.get("installed", []))
    def explicit_repo(self): return set(self.kw.get("repo", []))
    def explicit_aur(self): return set(self.kw.get("aur", []))
    def in_repos(self): return set(self.kw.get("in_repos", ["git", "htop", "hey-cli"]))
    def default_pkgs(self): return set(self.kw.get("defaults", []))
    def kernel_pkgs(self): return set(self.kw.get("kernels", []))
    def theme_dir(self): return None
    def has_command(self, name): return name in self.kw.get("commands", [])
    def service_state(self, unit, scope): return self.kw.get("services", {}).get((unit, scope), "absent")
    def firefox_profile(self): return self.kw.get("profile")


def item(section, name, kind, **kw):
    d = {"key": f"{section}:{name}", "section": section, "name": name, "kind": kind}
    d.update(kw)
    return d


def status(results):
    return {r["key"]: r["status"] for r in results}


class Versions(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(util.version_ge("4.5.0-3", "4.5"))
        self.assertTrue(util.version_ge("4.10", "4.9.2"))
        self.assertFalse(util.version_ge("4.5.0-3", "4.6"))
        self.assertFalse(util.version_ge("4.5", "4.5.1"))


class Secrets(unittest.TestCase):
    def test_paths(self):
        for p in ("~/.ssh/config", "~/.gnupg/pubring.kbx", "~/project/.env", "~/.config/gh/hosts.yml",
                  "~/.config/mozilla/firefox/x.default/prefs.js", "~/.config/chromium/Default/Cookies",
                  "~/.netrc", "~/keys/server.pem", "~/.config/app/api_token.txt", "~/.config/x/../../.ssh/id"):
            self.assertIsNotNone(util.secret_reason(p), p)
        for p in ("~/.bashrc", "~/.config/starship.toml", "~/.config/foot/foot.ini"):
            self.assertIsNone(util.secret_reason(p), p)

    def test_content(self):
        self.assertIsNotNone(util.secret_content(b"x\n-----BEGIN OPENSSH PRIVATE KEY-----\n"))
        self.assertIsNotNone(util.secret_content(b"export GH=ghp_" + b"a" * 36))
        self.assertIsNone(util.secret_content(b"alias ll='ls -l'\n"))

    def test_scrub_and_restore(self):
        local = {"bar": {"layout": {"left": [{"id": "a.b", "apiToken": "LOCAL", "size": 1}, {"id": "c.d"}]}},
                 "password": "pw"}
        scrubbed = json.loads(util.scrub_json(json.dumps(local).encode()))
        self.assertNotIn("password", scrubbed)
        self.assertNotIn("apiToken", scrubbed["bar"]["layout"]["left"][0])
        base = {"bar": {"layout": {"left": [{"id": "c.d"}, {"id": "a.b", "size": 2}]}}}
        merged = json.loads(util.restore_secrets(json.dumps(base).encode(), json.dumps(local).encode()))
        self.assertEqual(merged["bar"]["layout"]["left"][1], {"id": "a.b", "size": 2, "apiToken": "LOCAL"})
        self.assertEqual(merged["password"], "pw")
        self.assertIsNone(util.scrub_json(b"not json"))


class Planning(unittest.TestCase):
    def setUp(self):
        self.machine = util.Machine("lap", ["laptop", "intel"])

    def plan(self, items, local=None, machine=None):
        return plan.build({"items": items, "machine": "desk", "captured": "t"}, local or FakeLocal(), machine or self.machine)

    def test_packages(self):
        r = self.plan([item("packages.repo", "git", "pkg.repo"), item("packages.repo", "htop", "pkg.repo"),
                       item("packages.repo", "gone", "pkg.repo"), item("packages.aur", "yay-thing", "pkg.aur")],
                      FakeLocal(installed=["git"]))
        self.assertEqual(status(r), {"packages.repo:git": "ok", "packages.repo:htop": "missing",
                                     "packages.repo:gone": "blocked", "packages.aur:yay-thing": "missing"})

    def test_tags_skip_and_hold(self):
        m = util.Machine("lap", ["laptop", "intel"], hold="4.5", skip=["packages.repo:steam"])
        r = self.plan([item("packages.repo", "rocm", "pkg.repo", only=["amd"]),
                       item("packages.repo", "steam", "pkg.repo"),
                       item("packages.repo", "htop", "pkg.repo", **{"except": ["laptop"]}),
                       item("packages.repo", "git", "pkg.repo", only=["lap"]),
                       item("plugins", "acme.new", "plugin", first_party=False, enabled=True, url="https://x/y.git", min_omarchy="4.6"),
                       item("omarchy", "version", "omarchy.version", value="4.6.0-1")],
                      FakeLocal(version="4.5.0-3"), m)
        self.assertEqual(status(r), {"packages.repo:rocm": "na", "packages.repo:steam": "skipped", "packages.repo:htop": "na",
                                     "packages.repo:git": "missing", "plugins:acme.new": "held", "omarchy:version": "held"})
        self.assertEqual(plan.drifted(r), 1)

    def test_hold_never_raises_the_real_version(self):
        m = util.Machine("lap", hold="9.0")
        self.assertEqual(plan.effective_version(FakeLocal(version="4.5.0"), m), "4.5.0")

    def test_plugins_and_requires(self):
        base = [item("plugins", "37signals.hey", "plugin", first_party=False, enabled=True, url="https://x/hey.git"),
                item("plugins", "acme.local", "plugin", first_party=False, enabled=True, url=None),
                item("plugins", "omarchy.weather", "plugin", first_party=True, enabled=True),
                item("plugins", "acme.w", "plugin", first_party=False, enabled=False, url="https://x/w.git", requires=["curl"])]
        local = FakeLocal(plugins={"omarchy.weather": {"enabled": False, "first_party": True, "url": None, "section": ""},
                                   "acme.w": {"enabled": False, "first_party": False, "url": "u", "section": ""}},
                          commands=["curl"])
        r = self.plan(base, local)
        self.assertEqual(status(r), {"plugins:37signals.hey": "missing", "plugins:acme.local": "blocked",
                                     "plugins:omarchy.weather": "different", "plugins:acme.w": "ok"})
        self.assertEqual(r[0]["requires_missing"], ["hey-cli|hey"])
        self.assertEqual(r[3]["requires_missing"], [])

    def test_theme_and_font_are_part_of_a_plain_import(self):
        r = self.plan([item("omarchy", "theme", "omarchy.theme", value="Chromancer"), item("omarchy", "font", "omarchy.font", value="JetBrainsMono Nerd Font"),
                       item("plugins", "omarchy.weather", "plugin", first_party=True, enabled=True)],
                      FakeLocal(plugins={"omarchy.weather": {"enabled": False, "first_party": True, "url": None, "section": ""}}))
        self.assertTrue(r[0].get("default"))
        self.assertFalse(r[1].get("default"), "font already matches")
        self.assertFalse(r[2].get("default"), "a plugin switched off here on purpose is not flipped by default")

    def test_bar_layout_follows_the_baseline(self):
        util.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)
        local_shell = {"version": 1, "idle": {"lock": 300}, "bar": {"position": "top", "layout": {
            "left": [{"id": "omarchy.menu"}], "center": [{"id": "omarchy.clock"}, {"id": "omarchy.weather"}],
            "right": [{"id": "acme.music", "apiToken": "MINE"}, {"id": "omarchy.power"}]}}}
        util.SHELL_JSON.write_text(json.dumps(local_shell))
        base = {"layout": {"left": [{"id": "omarchy.menu"}, {"id": "acme.music", "clientId": "abc"}],
                           "center": [{"id": "gd.timepiece", "format": "HH:mm"}, {"id": "not.installed.here"}],
                           "right": [{"id": "omarchy.tailscale"}, {"id": "omarchy.power"}]},
                "plugins": [{"id": "acme.saver"}], "disabledPlugins": []}
        known = {k: {"enabled": True, "first_party": k.startswith("omarchy."), "url": None, "section": ""}
                 for k in ("omarchy.menu", "omarchy.clock", "omarchy.weather", "omarchy.power", "omarchy.tailscale", "acme.music", "gd.timepiece", "acme.saver")}
        local = FakeLocal(plugins=known)
        orig = capture.Local.plugins
        capture.Local.plugins = lambda self: known       # the fresh probe apply makes after installing plugins
        try:
            it = item("omarchy", "bar", "bar", data=base)
            r = self.plan([it], local)[0]
            self.assertEqual((r["status"], r.get("default")), ("different", True))
            sys.stdout = io.StringIO()
            try:
                run = apply.run_plan([r], Path(TMP), local, {"machine": "desk", "captured": "t"})
            finally:
                sys.stdout = sys.__stdout__
            self.assertEqual(run.failed, [])
            got = json.loads(util.SHELL_JSON.read_text())
            self.assertEqual(got["idle"], {"lock": 300}, "everything outside the bar is left alone")
            self.assertEqual(got["bar"]["position"], "top")
            self.assertEqual([e["id"] for e in got["bar"]["layout"]["center"]], ["gd.timepiece"], "stock clock and weather give way; unknown plugin is skipped")
            self.assertEqual(got["bar"]["layout"]["left"][1], {"id": "acme.music", "clientId": "abc", "apiToken": "MINE"})
            self.assertEqual(got["plugins"], [{"id": "acme.saver"}])
            self.assertNotIn("disabledPlugins", got)
            self.assertEqual(self.plan([it], FakeLocal(plugins=known))[0]["status"], "ok")
            d, journal = apply.last_journal()
            sys.stdout = io.StringIO()
            try:
                apply.rollback(d, journal)
            finally:
                sys.stdout = sys.__stdout__
            self.assertEqual(json.loads(util.SHELL_JSON.read_text()), local_shell)
        finally:
            capture.Local.plugins = orig

    def test_send_only_offers_new_linux_devices_in_the_tailnet(self):
        ts = {"Peer": {
            "a": {"HostName": "framework", "DNSName": "framework.t.ts.net.", "TailscaleIPs": ["100.9.9.9"], "Online": True, "OS": "linux"},
            "b": {"HostName": "phone", "DNSName": "phone.t.ts.net.", "TailscaleIPs": ["100.2.2.2"], "Online": True, "OS": "iOS"},
            "c": {"HostName": "oldbox", "DNSName": "oldbox.t.ts.net.", "TailscaleIPs": ["100.3.3.3"], "Online": False, "OS": "linux"},
            "d": {"HostName": "desk", "DNSName": "desk.t.ts.net.", "TailscaleIPs": ["100.4.4.4"], "Online": True, "OS": "linux"},
            "e": {"HostName": "evil", "DNSName": "-oProxyCommand=x", "TailscaleIPs": [], "Online": True, "OS": "linux"}}}
        self.assertEqual([p["host"] for p in remote.new_candidates(ts, ["desk", "xps"])], ["framework"])
        self.assertEqual(remote.new_candidates(None, []), [])
        self.assertEqual(remote.new_ssh("framework.t.ts.net", "true")[-3:], ["--", "framework.t.ts.net", "true"])
        self.assertNotIn("-i", remote.new_ssh("framework.t.ts.net", "true"), "a new machine is never reached with the fleet key")

    def test_setting_up_a_new_machine_replaces_stock_config_without_asking(self):
        results = [
            {"key": "a", "section": "packages.repo", "name": "git", "status": "missing", "actionable": True, "item": {"kind": "pkg.repo"}},
            {"key": "b", "section": "dotfiles", "name": "~/.bashrc", "status": "different", "actionable": True, "item": {"kind": "file"}},
            {"key": "c", "section": "system", "name": "/etc/x", "status": "different", "actionable": True, "item": {"kind": "file", "sudo": True}},
            {"key": "d", "section": "plugins", "name": "omarchy.clock", "status": "different", "actionable": True, "item": {"kind": "plugin"}},
            {"key": "e", "section": "omarchy", "name": "theme", "status": "different", "actionable": True, "default": True, "item": {"kind": "omarchy.theme"}},
        ]
        picked = cli.choose(results, False, False, True)
        self.assertEqual([r["key"] for r in picked], ["a", "b", "e"], "system files and plugin toggles are never taken without review")
        self.assertTrue(results[1]["confirmed"])

    def test_github_repo(self):
        self.assertEqual(remote.github_repo("git@github.com:me/fleet.git"), "me/fleet")
        self.assertEqual(remote.github_repo("https://github.com/me/fleet"), "me/fleet")
        for bad in ("git@gitlab.com:me/fleet.git", "git@github.com:me/a/b.git", "git@github.com:-x/b.git", "", None, "/srv/fleet.git"):
            self.assertEqual(remote.github_repo(bad), "", bad)

    def test_hardware_packages(self):
        for n in ("mesa", "vulkan-radeon", "lib32-vulkan-intel", "nvidia-open-dkms", "amd-ucode", "intel-ucode", "linux", "linux-lts-headers",
                  "linux-firmware-qcom", "sof-firmware", "xf86-video-amdgpu", "rocm-smi-lib", "limine", "lact"):
            self.assertTrue(util.is_hardware(n), n)
        for n in ("firefox", "steam", "linuxqq", "mesa-demos-extra", "nvtop", "obsidian", "vulkan-tools", "git", "limedb"):
            self.assertFalse(util.is_hardware(n), n)

    def test_services(self):
        base = [item("services", "sshd.service", "service", unit="sshd.service", scope="system", state="enabled"),
                item("services", "cups.service", "service", unit="cups.service", scope="system", state="enabled"),
                item("services", "user/sync.service", "service", unit="sync.service", scope="user", state="disabled")]
        local = FakeLocal(services={("sshd.service", "system"): "disabled", ("sync.service", "user"): "enabled"})
        self.assertEqual(status(self.plan(base, local)), {"services:sshd.service": "missing", "services:cups.service": "blocked",
                                                          "services:user/sync.service": "different"})

    def test_compare_table(self):
        base = {"machine": "desk", "captured": "t2", "items": [item("packages.repo", "git", "pkg.repo"), item("packages.repo", "htop", "pkg.repo")]}
        snaps = [{"machine": "lap", "baseline_captured": "t1", "status": {"packages.repo:git": "ok", "packages.repo:htop": "missing"}},
                 {"machine": "desk", "baseline_captured": "t2", "status": {"packages.repo:git": "ok", "packages.repo:htop": "ok"}}]
        machines, rows = plan.compare_table(base, snaps)
        self.assertEqual([m["name"] for m in machines], ["desk", "lap"])
        self.assertEqual([m["stale"] for m in machines], [False, True])
        self.assertEqual(rows, [{"key": "packages.repo:htop", "section": "packages.repo", "name": "htop", "cells": ["ok", "missing"]}])
        self.assertEqual(len(plan.compare_table(base, snaps, only_differences=False)[1]), 2)


class RoundTrip(unittest.TestCase):
    """Baseline one home, import into another, roll back."""

    def test_files(self):
        desk = util.Machine("desk", ["desktop"])
        (HOME / ".config/omarchy").mkdir(parents=True, exist_ok=True)
        (HOME / ".ssh").mkdir(exist_ok=True)
        (HOME / ".bashrc").write_text("alias a=b\n")
        (HOME / ".config/starship.toml").write_text("format = '$all'\n")
        (HOME / ".config/omarchy/shell.json").write_text(json.dumps({"bar": {"x": 1}, "apiToken": "DESK"}))
        (HOME / ".ssh/config").write_text("Host *\n")
        (HOME / ".leak").write_text("key=ghp_" + "b" * 36 + "\n")
        (HOME / ".librewolf").mkdir()
        (HOME / ".librewolf/librewolf.overrides.cfg").write_text('defaultPref("webgl.disabled", false);\n')
        fleet = {"dotfiles": {"paths": ["~/.config/omarchy/shell.json",
                                        "~/.ssh/config", "~/.leak", "/etc/passwd", "~/nope"]},
                 "browser": {"librewolf_overrides": True},
                 "packages": {"ignore": ["htop"]},
                 "rules": {"packages.repo:git": {"only": ["desktop"]}}}
        local = FakeLocal(repo=["git", "htop", "base", "vulkan-radeon", "linux-zen-headers", "amd-ucode"],
                          aur=["yay-thing", "nvidia-470xx-dkms", "linux-ptl"], defaults=["base"], kernels=["linux-ptl"])
        manifest, files, notes = capture.build_baseline(local, desk, fleet)
        keys = {i["key"]: i for i in manifest["items"]}
        self.assertIn("dotfiles:~/.bashrc", keys)
        self.assertIn("browser:~/.librewolf/librewolf.overrides.cfg", keys)
        self.assertNotIn("dotfiles:~/.ssh/config", keys)
        self.assertNotIn("dotfiles:~/.leak", keys)
        self.assertNotIn("dotfiles:/etc/passwd", keys)
        self.assertEqual(keys["packages.repo:git"]["only"], ["desktop"])
        self.assertNotIn("packages.repo:htop", keys)
        self.assertNotIn("packages.repo:base", keys)
        self.assertIn("packages.aur:yay-thing", keys)
        self.assertNotIn(b"DESK", files["files/home/.config/omarchy/shell.json"])
        for hw in ("packages.repo:vulkan-radeon", "packages.repo:linux-zen-headers", "packages.repo:amd-ucode", "packages.aur:nvidia-470xx-dkms", "packages.aur:linux-ptl"):
            self.assertNotIn(hw, keys)
        self.assertIn("dotfiles:~/.config/starship.toml", keys, "the usual config is shared without being listed")
        self.assertEqual(len(notes), 5)
        with_hw, _, _ = capture.build_baseline(local, desk, {"packages": {"include_hardware": True}, "dotfiles": {"defaults": False}})
        hw_keys = [i["key"] for i in with_hw["items"]]
        self.assertIn("packages.repo:vulkan-radeon", hw_keys)
        self.assertNotIn("dotfiles:~/.bashrc", hw_keys)

        src = Path(TMP) / "src"
        for store, data in files.items():
            (src / store).parent.mkdir(parents=True, exist_ok=True)
            (src / store).write_bytes(data)
        (src / "baseline.json").write_text(json.dumps(manifest))
        baseline = capture.load_baseline(src)
        self.assertEqual(len(baseline["items"]), len(manifest["items"]))

        # "Another machine": same home dir, different content.
        lap = util.Machine("lap", ["laptop"])
        (HOME / ".bashrc").unlink()
        (HOME / ".config/starship.toml").write_text("old\n")
        (HOME / ".config/omarchy/shell.json").write_text(json.dumps({"bar": {"x": 9}, "apiToken": "LAP"}))
        local = FakeLocal()
        results = plan.build(baseline, local, lap)
        st = status(results)
        self.assertEqual(st["dotfiles:~/.bashrc"], "missing")
        self.assertEqual(st["dotfiles:~/.config/starship.toml"], "different")
        self.assertEqual(st["dotfiles:~/.config/omarchy/shell.json"], "different")
        self.assertEqual(st["packages.repo:git"], "na")
        theme = next(r for r in results if r["key"] == "omarchy:theme")
        self.assertFalse(theme.get("default"), "same theme, nothing to do")

        todo = [r for r in results if r["item"]["kind"] == "file" and r["status"] in ("missing", "different")]
        out = io.StringIO()
        sys.stdout = out
        try:
            run = apply.run_plan(todo, src, local, baseline)
        finally:
            sys.stdout = sys.__stdout__
        self.assertEqual(run.failed, [])
        self.assertEqual((HOME / ".bashrc").read_text(), "alias a=b\n")
        merged = json.loads((HOME / ".config/omarchy/shell.json").read_text())
        self.assertEqual(merged, {"bar": {"x": 1}, "apiToken": "LAP"})
        again = status(plan.build(baseline, FakeLocal(), lap))
        self.assertTrue(all(again[r["key"]] == "ok" for r in todo), again)

        d, journal = apply.last_journal()
        self.assertEqual(d, run.dir)
        sys.stdout = out
        try:
            self.assertEqual(apply.rollback(d, journal), 0)
        finally:
            sys.stdout = sys.__stdout__
        self.assertFalse((HOME / ".bashrc").exists())
        self.assertEqual((HOME / ".config/starship.toml").read_text(), "old\n")
        self.assertEqual(json.loads((HOME / ".config/omarchy/shell.json").read_text())["bar"], {"x": 9})
        self.assertEqual(apply.last_journal(), (None, None))


class Validation(unittest.TestCase):
    def load(self, items, files=None):
        src = Path(tempfile.mkdtemp(dir=TMP))
        for store, data in (files or {}).items():
            (src / store).parent.mkdir(parents=True, exist_ok=True)
            (src / store).write_bytes(data)
        (src / "baseline.json").write_text(json.dumps({"schema": 1, "machine": "desk", "captured": "t", "items": items}))
        err = io.StringIO()
        sys.stderr = err
        try:
            return [i["key"] for i in capture.load_baseline(src)["items"]]
        finally:
            sys.stderr = sys.__stderr__

    def test_hostile_entries_are_dropped(self):
        f = {"files/a": b"x"}
        fi = lambda path, **kw: item(kw.pop("section", "dotfiles"), path, "file", path=path, store=kw.pop("store", "files/a"),
                                     sha256="0", mode=0o644, sudo=kw.pop("sudo", False))
        bad = [
            item("packages.repo", "--overwrite=*", "pkg.repo"),
            item("packages.repo", "a b", "pkg.repo"),
            item("plugins", "omarchy.fake", "plugin", first_party=False, enabled=True, url="https://x/y.git"),
            item("plugins", "acme.x", "plugin", first_party=False, enabled=True, url="--upload-pack=touch /tmp/x"),
            item("plugins", "acme.y", "plugin", first_party=False, enabled=True, url="https://x/y.git\n--evil"),
            item("services", "x", "service", unit="x; rm -rf ~", scope="system", state="enabled"),
            item("omarchy", "theme", "omarchy.theme", value="--help"),
            item("omarchy", "bar", "bar", data={"layout": {"left": [{"id": "../evil"}]}, "plugins": [], "disabledPlugins": []}),
            item("omarchy", "bar", "bar", data={"layout": {"middle": []}, "plugins": [], "disabledPlugins": []}),
            item("omarchy", "bar", "bar", data="x"),
            fi("~/.ssh/authorized_keys"),
            fi("~/.config/../.ssh/authorized_keys"),
            fi("/etc/sudoers.d/x"),                       # system path without sudo flag
            fi("~/.bashrc", sudo=True),                   # home path written as root
            fi("~/.bashrc", store="../outside"),
            fi("~/.bashrc", store="files/missing"),
            fi("firefox-profile:logins.json", section="browser"),
            {"key": "dotfiles:x", "section": "dotfiles", "name": "y", "kind": "file"},
        ]
        good = [item("packages.repo", "git", "pkg.repo"), fi("~/.bashrc"), fi("/etc/bluetooth/main.conf", section="system", sudo=True),
                fi("firefox-profile:user.js", section="browser")]
        self.assertEqual(self.load(bad + good, f), [g["key"] for g in good])

    def test_setuid_mode_is_masked(self):
        src = Path(tempfile.mkdtemp(dir=TMP))
        (src / "files").mkdir()
        (src / "files/a").write_bytes(b"x")
        it = item("system", "/usr/local/bin/x", "file", path="/usr/local/bin/x", store="files/a", sha256="0", mode=0o4755, sudo=True)
        (src / "baseline.json").write_text(json.dumps({"schema": 1, "machine": "d", "captured": "t", "items": [it]}))
        self.assertEqual(capture.load_baseline(src)["items"][0]["mode"], 0o755)


class Repo(unittest.TestCase):
    def test_https_form(self):
        self.assertEqual(repo.https_form("git@github.com:me/fleet.git"), "https://github.com/me/fleet.git")
        self.assertEqual(repo.https_form("ssh://git@host.tld:2222/me/fleet.git"), "https://host.tld/me/fleet.git")
        self.assertEqual(repo.https_form("https://user:tok@github.com/me/fleet"), "https://github.com/me/fleet")
        self.assertEqual(repo.https_form("/srv/git/fleet.git"), "")
        self.assertEqual(repo.https_form("../fleet.git"), "")
        self.assertEqual(repo.visibility("/srv/git/fleet.git"), "local")

    def test_unpack_ignores_strays_and_escapes(self):
        bundle = Path(TMP) / "b.tar.gz"
        with tarfile.open(bundle, "w:gz") as tar:
            for name, data in (("baseline.json", b"{}"), ("evil.sh", b"x"), ("files/../../escape", b"x")):
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                tar.addfile(ti, io.BytesIO(data))
        try:
            dest = repo.unpack(bundle)
        except util.Fail:
            return  # refusing the whole bundle is also fine
        self.assertTrue((dest / "baseline.json").is_file())
        self.assertFalse((dest / "evil.sh").exists())
        self.assertFalse((dest.parent / "escape").exists())


class Remote(unittest.TestCase):
    def test_gate_allows_only_omafleet_subcommands(self):
        ok = remote.gate_args
        self.assertEqual(ok(".local/bin/omafleet import --dry-run --pushed-by desk"), ["import", "--dry-run", "--pushed-by", "desk"])
        self.assertEqual(ok("omafleet status --json"), ["status", "--json"])
        self.assertEqual(ok("/home/x/.local/bin/omafleet baseline"), ["baseline"])
        for bad in ("", "bash", "bash -c 'omafleet import'", "omafleet", "omafleet rollback", "omafleet export -o /tmp/x",
                    "omafleet import --from /tmp/evil.tar.gz", "omafleet import --yes", "omafleet import; rm -rf ~",
                    "omafleet import --pushed-by", "omafleet import --pushed-by '$(id)'", "omafleet authorize x --unlocked",
                    "omafleet ssh-gate", "omafleet ssh desk", "omafleet push --all", "notomafleet import", "omafleet 'unterminated"):
            with self.assertRaises(util.Fail, msg=bad):
                ok(bad)

    def test_authorize_writes_a_locked_line_once(self):
        key = "ssh-ed25519 " + "A" * 68 + " omafleet@desk"
        self.assertTrue(remote.authorize(key))
        self.assertFalse(remote.authorize(key), "second time is a no-op")
        text = remote.AUTHORIZED.read_text()
        self.assertEqual(text.count("\n"), 1)
        self.assertTrue(text.startswith(f'command="{HOME}/.local/bin/omafleet ssh-gate",no-port-forwarding,no-X11-forwarding,no-agent-forwarding ssh-ed25519 '))
        self.assertEqual(remote.AUTHORIZED.stat().st_mode & 0o777, 0o600)
        other = "ssh-ed25519 " + "B" * 68
        self.assertTrue(remote.authorize(other, locked=False))
        self.assertTrue(remote.AUTHORIZED.read_text().splitlines()[1].startswith("ssh-ed25519 BBBB"))
        for bad in ("", "ssh-ed25519", 'command="sh" ssh-ed25519 ' + "C" * 68, "ssh-ed25519 " + "C" * 68 + "\nssh-ed25519 " + "D" * 68,
                    "ssh-ed25519 " + "C" * 68 + ' x" injected'):
            with self.assertRaises(util.Fail, msg=bad):
                remote.authorize(bad)
        self.assertEqual(len(remote.AUTHORIZED.read_text().splitlines()), 2)

    def test_peers_and_targets(self):
        ts = {"Peer": {"k1": {"HostName": "Desk", "DNSName": "desk.tail1.ts.net.", "TailscaleIPs": ["100.1.1.1"], "Online": True, "OS": "linux", "LastSeen": "2026-12-01T00:00:00Z"},
                       "k2": {"HostName": "phone", "DNSName": "phone.tail1.ts.net.", "TailscaleIPs": ["100.1.1.2"], "Online": False, "OS": "android"},
                       "k3": "junk"}}
        peers = remote.peers(ts)
        self.assertEqual(len(peers), 2)
        me = util.Machine("lap", remotes={"tower": "me@tower.lan", "bad": "-oProxyCommand=sh"})
        by_ip = remote.match_peer("workstation", {"tailscale_ip": "100.1.1.1"}, peers)
        self.assertEqual(by_ip["dns"], "desk.tail1.ts.net")
        self.assertEqual(remote.match_peer("desk", {}, peers)["host"], "Desk")
        self.assertIsNone(remote.match_peer("nas", {"hostname": "nas"}, peers))
        self.assertEqual(remote.target_for("desk", {}, by_ip, me), "desk.tail1.ts.net")
        self.assertEqual(remote.target_for("tower", {}, None, me), "me@tower.lan")
        self.assertEqual(remote.target_for("nas", {}, None, me), "nas")
        with self.assertRaises(util.Fail):
            remote.target_for("bad", {}, None, me)
        with self.assertRaises(util.Fail):
            remote.target_for("x", {"tailscale_name": "host;id"}, None, me)
        self.assertEqual(remote.peers(None), [])

    def test_facts_from_another_machine_are_bounded(self):
        f = facts.sanitize({"hostname": "desk\x1b[31m", "cpu": "x" * 500, "gpu": ["a", 5, "b"], "memory_kib": -1, "disk_total": 10,
                            "updates": True, "uptime_s": "9", "battery": {"percent": 150}, "evil": "x",
                            "colors": {"accent": "#ffc21a", "background": "url(x)", "other": "#000000"}})
        self.assertEqual(f["hostname"], "desk?[31m")
        self.assertEqual(len(f["cpu"]), 120)
        self.assertEqual(f["gpu"], ["a", "b"])
        self.assertEqual(f["disk_total"], 10)
        for k in ("memory_kib", "updates", "uptime_s", "battery", "evil"):
            self.assertNotIn(k, f)
        self.assertEqual(f["colors"], {"accent": "#ffc21a"})
        self.assertEqual(facts.sanitize("nope"), {})


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
