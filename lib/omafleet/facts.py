"""A small, fastfetch-style description of this machine. Local reads only: no sudo, no network."""

import json
import os
import re
import tomllib
from pathlib import Path

from . import util
from .util import run

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _read(path):
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def _int(path):
    try:
        return int(_read(path))
    except ValueError:
        return None


def _cpu():
    for line in _read("/proc/cpuinfo").splitlines():
        if line.lower().startswith(("model name", "hardware")) and ":" in line:
            return re.sub(r"\s+", " ", line.split(":", 1)[1]).strip()
    return ""


def _gpus():
    out = []
    for line in run(["lspci"])[1].splitlines():
        m = re.search(r"(?:VGA compatible controller|3D controller|Display controller): (.+)", line)
        if m:
            out.append(re.sub(r"\s*\(rev [0-9a-f]+\)$", "", m.group(1)).strip())
    return out[:4]


def _memory_kib():
    m = re.search(r"^MemTotal:\s+(\d+) kB", _read("/proc/meminfo"), re.M)
    return int(m.group(1)) if m else None


def _battery():
    for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        percent = _int(bat / "capacity")
        health = None
        for kind in ("energy", "charge"):
            full, design = _int(bat / f"{kind}_full"), _int(bat / f"{kind}_full_design")
            if full and design:
                health = max(0, min(100, round(100 * full / design)))
                break
        if percent is not None:
            return {"percent": max(0, min(100, percent)), "health": health}
    return None


PALETTE = ("red", "orange", "yellow", "green", "cyan", "blue", "magenta", "bright_magenta")
PLACEHOLDER = re.compile(r"^(system product name|system manufacturer|to be filled by o\.e\.m\.|default string|not specified|none)?$", re.I)


def _theme():
    f = util.HOME / ".local/state/omarchy/current/theme/colors.toml"
    try:
        return tomllib.loads(f.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _colors():
    d = _theme()
    return {k: d[k] for k in ("accent", "background", "foreground") if isinstance(d.get(k), str) and COLOR_RE.match(d[k])}


def _palette():
    d = _theme()
    return [d[k] for k in PALETTE if isinstance(d.get(k), str) and COLOR_RE.match(d[k])]


def _model():
    """Vendor and product; a self-built desktop reports placeholders there, so its board is used instead."""
    dmi = lambda name: _read("/sys/devices/virtual/dmi/id/" + name)
    for vendor, product in ((dmi("sys_vendor"), dmi("product_name")), (dmi("board_vendor"), dmi("board_name"))):
        if not PLACEHOLDER.match(product):
            return " ".join(x for x in ("" if PLACEHOLDER.match(vendor) else vendor, product) if x)
    return ""


def _display():
    """Resolution and refresh rate of the first monitor, when a Hyprland session is reachable."""
    code, out, _ = run(["hyprctl", "monitors", "-j"], timeout=5)
    try:
        m = json.loads(out)[0] if code == 0 else None
        return f"{int(m['width'])}x{int(m['height'])} @ {round(float(m['refreshRate']))} Hz" if m else ""
    except (ValueError, KeyError, IndexError, TypeError):
        return ""


def _packages():
    try:
        return sum(1 for p in Path("/var/lib/pacman/local").iterdir() if p.is_dir())
    except OSError:
        return 0


def tailscale_status():
    """Parsed `tailscale status --json` from the local daemon, or None."""
    code, out, _ = run(["tailscale", "status", "--json"], timeout=10)
    if code != 0:
        return None
    try:
        st = json.loads(out)
    except ValueError:
        return None
    return st if isinstance(st, dict) and st.get("BackendState") == "Running" else None


def _failed_units():
    n = 0
    for extra in ([], ["--user"]):
        out = run(["systemctl"] + extra + ["--failed", "--no-legend", "--plain"])[1]
        n += sum(1 for line in out.splitlines() if line.strip())
    return n


def collect(local):
    """Everything is best effort; a missing value is simply left out."""
    f = {"hostname": _read("/etc/hostname")[:64], "kernel": os.uname().release, "omarchy": local.omarchy_version(),
         "theme": local.theme()}
    model = _model()
    if model:
        f["model"] = model
    if _cpu():
        f["cpu"] = _cpu()
    if os.cpu_count():
        f["threads"] = os.cpu_count()
    if _display():
        f["display"] = _display()
    if _packages():
        f["packages"] = _packages()
    if _palette():
        f["palette"] = _palette()
    if _gpus():
        f["gpu"] = _gpus()
    if _memory_kib():
        f["memory_kib"] = _memory_kib()
    try:
        st = os.statvfs("/")
        f["disk_total"] = st.f_blocks * st.f_frsize
        f["disk_free"] = st.f_bavail * st.f_frsize
    except OSError:
        pass
    try:
        f["uptime_s"] = int(float(_read("/proc/uptime").split()[0]))
    except (ValueError, IndexError):
        pass
    bat = _battery()
    if bat:
        f["battery"] = bat
    colors = _colors()
    if colors:
        f["colors"] = colors
    ts = tailscale_status()
    me = ts.get("Self") if ts else None
    if isinstance(me, dict):
        ips = [ip for ip in me.get("TailscaleIPs") or [] if isinstance(ip, str)]
        if ips:
            f["tailscale_ip"] = ips[0]
        if isinstance(me.get("DNSName"), str) and me["DNSName"]:
            f["tailscale_name"] = me["DNSName"].rstrip(".")
    # From the package database already on disk; no sync, so no network.
    f["updates"] = sum(1 for line in run(["pacman", "-Qu"])[1].splitlines() if line.strip())
    f["failed_units"] = _failed_units()
    return f


def sanitize(f):
    """Facts read back from another machine's report: keep known keys, typed and bounded."""
    if not isinstance(f, dict):
        return {}
    out = {}
    for k in ("hostname", "kernel", "omarchy", "theme", "model", "cpu", "display", "tailscale_ip", "tailscale_name"):
        if isinstance(f.get(k), str) and f[k]:
            out[k] = util.clean(f[k], 120)
    if isinstance(f.get("gpu"), list):
        out["gpu"] = [util.clean(g, 120) for g in f["gpu"][:4] if isinstance(g, str)]
    for k, top in (("memory_kib", 1 << 40), ("disk_total", 1 << 60), ("disk_free", 1 << 60),
                   ("uptime_s", 10 ** 10), ("updates", 10 ** 6), ("failed_units", 10 ** 6),
                   ("threads", 4096), ("packages", 10 ** 6)):
        v = f.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= top:
            out[k] = v
    b = f.get("battery")
    if isinstance(b, dict) and isinstance(b.get("percent"), int) and 0 <= b["percent"] <= 100:
        h = b.get("health")
        out["battery"] = {"percent": b["percent"], "health": h if isinstance(h, int) and 0 <= h <= 100 else None}
    if isinstance(f.get("palette"), list):
        out["palette"] = [v for v in f["palette"][:8] if isinstance(v, str) and COLOR_RE.match(v)]
    c = f.get("colors")
    if isinstance(c, dict):
        out["colors"] = {k: v for k, v in c.items() if k in ("accent", "background", "foreground")
                         and isinstance(v, str) and COLOR_RE.match(v)}
    return out
