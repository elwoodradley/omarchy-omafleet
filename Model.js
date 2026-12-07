.pragma library

// Pure helpers, kept free of QML so tests/model.test.js can run them in node.
// Everything here treats the CLI's JSON as untrusted: it carries names and
// details that came from files and from other machines.

var MAX_ROWS = 400
var MAX_MACHINES = 6
var STATUSES = ["ok", "missing", "different", "blocked", "held", "na", "skipped", "unknown"]
var REASONS = ["no-machine", "no-repo", "no-baseline"]
var TABS = ["machines", "differences"]
var SECTIONS = ["omarchy", "plugins", "packages.repo", "packages.aur", "dotfiles", "system", "services", "browser"]
var MARKS = { ok: "✓", missing: "✗", different: "≠", blocked: "!", held: "…", na: "–", skipped: "–", unknown: "?" }
var DRIFT = ["missing", "different", "blocked"]
var ACTIONS = { "import": "import", importDry: "import --dry-run", baseline: "baseline", doctor: "doctor", init: "init", checkin: "checkin", send: "send" }
// Actions on another machine; %s is replaced by its validated name.
var MACHINE_ACTIONS = { push: "push %s", pushDry: "push %s --dry-run", ssh: "ssh %s", baselineOn: "baseline --on %s" }
var NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
var COLOR_RE = /^#[0-9a-fA-F]{6}$/
var MAX_CARDS = 24

function clip(text, max) {
  var s = String(text === undefined || text === null ? "" : text)
  s = s.replace(/[\u0000-\u001f\u007f]/g, " ")
  return s.length > max ? s.substring(0, max - 1) + "…" : s
}

// Machine names reach Omarchy-owned tooltips whose text format this plugin
// cannot set, so they are reduced to the characters a name may contain.
function machineName(value, max) {
  return clip(String(value === undefined || value === null ? "" : value).replace(/[^A-Za-z0-9._-]/g, ""), max)
}

function count(value) {
  var n = Math.floor(Number(value))
  return n >= 0 && n <= 1000000 ? n : 0
}

function statusOf(value) {
  return STATUSES.indexOf(value) >= 0 ? value : "unknown"
}

function emptyStatus() {
  return {
    configured: false, reason: "", machine: "", remote: "", baselineMachine: "", captured: "",
    counts: { ok: 0, missing: 0, different: 0, blocked: 0, held: 0, na: 0, skipped: 0 },
    drift: 0, sections: {}, error: ""
  }
}

function emptyFleet() {
  return { machines: [], rows: [], total: 0, hiddenMachines: 0 }
}

function parseJson(text) {
  try {
    var v = JSON.parse(String(text || ""))
    return v && typeof v === "object" && !Array.isArray(v) ? v : null
  } catch (e) {
    return null
  }
}

// `omafleet status --json` -> a bounded, fully typed object.
function parseStatus(text) {
  var out = emptyStatus()
  var raw = parseJson(text)
  if (!raw) { out.error = "unreadable"; return out }
  out.configured = raw.configured === true
  out.reason = REASONS.indexOf(raw.reason) >= 0 ? raw.reason : ""
  out.machine = machineName(raw.machine, 64)
  out.remote = clip(raw.remote, 200)
  out.error = clip(raw.error, 300)
  var b = raw.baseline && typeof raw.baseline === "object" ? raw.baseline : {}
  out.baselineMachine = machineName(b.machine, 64)
  out.captured = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(String(b.captured || "")) ? String(b.captured) : ""
  var c = raw.counts && typeof raw.counts === "object" ? raw.counts : {}
  for (var k in out.counts) out.counts[k] = count(c[k])
  var s = raw.sections && typeof raw.sections === "object" ? raw.sections : {}
  var total = 0
  var drift = 0
  for (var i = 0; i < SECTIONS.length; i++) {
    var list = Array.isArray(s[SECTIONS[i]]) ? s[SECTIONS[i]] : []
    var rows = []
    for (var j = 0; j < list.length; j++) {
      var r = list[j]
      if (!r || typeof r !== "object") continue
      var st = statusOf(r.status)
      if (DRIFT.indexOf(st) >= 0) drift++
      if (total >= 20000) continue
      total++
      rows.push({
        name: clip(r.name, 160), status: st, detail: clip(r.detail, 200),
        needs: Array.isArray(r.needs) ? clip(r.needs.slice(0, 6).join(", "), 160) : ""
      })
    }
    out.sections[SECTIONS[i]] = rows
  }
  out.drift = drift
  return out
}

// `omafleet compare --json` -> machines (capped) and rows with one cell each.
function parseCompare(text) {
  var out = emptyFleet()
  var raw = parseJson(text)
  if (!raw || !Array.isArray(raw.machines) || !Array.isArray(raw.rows)) return out
  var all = raw.machines.length
  var n = Math.min(all, MAX_MACHINES)
  for (var i = 0; i < n; i++) {
    var m = raw.machines[i] || {}
    out.machines.push({ name: machineName(m.name, 24), stale: m.stale === true, baseline: m.baseline === true })
  }
  out.hiddenMachines = Math.max(0, Math.min(all, 1000) - n)
  var section = ""
  for (var j = 0; j < raw.rows.length && out.rows.length < MAX_ROWS; j++) {
    var r = raw.rows[j]
    if (!r || typeof r !== "object" || !Array.isArray(r.cells)) continue
    var sec = SECTIONS.indexOf(r.section) >= 0 ? r.section : ""
    if (sec !== section) {
      section = sec
      out.rows.push({ header: true, section: sec, name: "", cells: [] })
    }
    var cells = []
    for (var k = 0; k < n; k++) cells.push(statusOf(r.cells[k]))
    out.rows.push({ header: false, section: sec, name: clip(r.name, 160), cells: cells })
  }
  out.total = count(raw.total)
  return out
}

function mark(status) {
  return MARKS[statusOf(status)]
}

function capturedDate(iso) {
  var d = new Date(iso)
  return iso !== "" && !isNaN(d.getTime()) ? d : null
}

// Only fixed, known sub-commands ever reach the terminal, and a machine name
// only when it is made of the characters a name may contain.
function terminalArgs(action, machine) {
  if (Object.prototype.hasOwnProperty.call(ACTIONS, action)) return ACTIONS[action]
  if (Object.prototype.hasOwnProperty.call(MACHINE_ACTIONS, action) && NAME_RE.test(String(machine || "")))
    return MACHINE_ACTIONS[action].replace("%s", String(machine))
  return ""
}

function emptyMachines() {
  return { self: "", baseline: "", tailscale: false, machines: [], othersDrift: 0, hidden: 0 }
}

function isoTime(value) {
  var s = String(value || "")
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/.test(s)) return ""
  return Number(s.substring(0, 4)) >= 2000 ? s : ""   // Tailscale reports year 1 for "never"
}

function num(value, max) {
  var n = Number(value)
  return typeof value === "number" && isFinite(n) && n >= 0 && n <= max ? n : -1
}

function color(value) {
  return COLOR_RE.test(String(value || "")) ? String(value) : ""
}

// `omafleet machines --json` -> bounded, typed cards.
function parseMachines(text) {
  var out = emptyMachines()
  var raw = parseJson(text)
  if (!raw || !Array.isArray(raw.machines)) return out
  out.self = machineName(raw.self, 64)
  out.baseline = machineName(raw.baseline, 64)
  out.tailscale = raw.tailscale === true
  out.hidden = Math.max(0, Math.min(raw.machines.length, 1000) - MAX_CARDS)
  for (var i = 0; i < raw.machines.length && out.machines.length < MAX_CARDS; i++) {
    var m = raw.machines[i]
    if (!m || typeof m !== "object" || !NAME_RE.test(String(m.name || ""))) continue
    var f = m.facts && typeof m.facts === "object" ? m.facts : {}
    var c = f.colors && typeof f.colors === "object" ? f.colors : {}
    var b = f.battery && typeof f.battery === "object" ? f.battery : {}
    var d = m.drift && typeof m.drift === "object" ? m.drift : null
    var ls = m.last_sync && typeof m.last_sync === "object" ? m.last_sync : {}
    var card = {
      name: String(m.name), self: m.self === true, baseline: m.baseline === true,
      online: m.online === true ? "online" : m.online === false ? "offline" : "unknown",
      reachable: typeof m.target === "string" && m.target !== "",
      ip: /^[0-9a-fA-F.:]{3,45}$/.test(String(m.ip || "")) ? String(m.ip) : "",
      lastSeen: isoTime(m.last_seen), when: isoTime(m.when), stale: m.stale === true,
      hasBaseline: d !== null,
      missing: d ? count(d.missing) : 0, different: d ? count(d.different) : 0, blocked: d ? count(d.blocked) : 0,
      syncWhen: isoTime(ls.when), syncBy: machineName(ls.by, 64),
      host: clip(f.hostname, 64), model: modelName(f.model), cpu: cpuName(f.cpu),
      gpu: Array.isArray(f.gpu) ? f.gpu.slice(0, 4).map(gpuName).filter(function(g) { return g !== "" }).join(" + ") : "",
      threads: num(f.threads, 4096), packages: num(f.packages, 1e6),
      display: /^\d{3,5}x\d{3,5} @ \d{1,4} Hz$/.test(String(f.display || "")) ? String(f.display) : "",
      palette: (Array.isArray(f.palette) ? f.palette.slice(0, 8) : []).map(color).filter(function(c) { return c !== "" }),
      memoryGib: num(f.memory_kib, 1e12) >= 0 ? f.memory_kib / 1048576 : -1,
      diskTotalGib: num(f.disk_total, 1e18) >= 0 ? f.disk_total / 1073741824 : -1,
      diskFreeGib: num(f.disk_free, 1e18) >= 0 ? f.disk_free / 1073741824 : -1,
      omarchy: clip(f.omarchy, 32), kernel: clip(f.kernel, 64), theme: clip(f.theme, 64),
      uptime: num(f.uptime_s, 1e10),
      battery: num(b.percent, 100), batteryHealth: num(b.health, 100),
      updates: num(f.updates, 1e6), failedUnits: num(f.failed_units, 1e6),
      accent: color(c.accent), background: color(c.background), foreground: color(c.foreground)
    }
    card.drift = card.missing + card.different + card.blocked
    if (!card.self && card.drift > 0) out.othersDrift++
    out.machines.push(card)
  }
  return out
}

// Hardware names as the kernel and lspci report them are long and full of
// legal decoration; these keep the part a person would say out loud.
function tidy(text, max) {
  return clip(String(text === undefined || text === null ? "" : text).replace(/\s+/g, " ").replace(/^[\s,]+|[\s,]+$/g, ""), max)
}

// "Intel(R) Core(TM) i7-8665U CPU @ 1.90GHz" -> "Intel Core i7-8665U"
function cpuName(raw) {
  return tidy(clip(raw, 200).replace(/\((R|TM|C)\)/gi, "").replace(/\s@\s.*$/, "").replace(/\s+\d+-Core Processor\s*$/i, "")
    .replace(/\s+(CPU|Processor)\b/gi, "").replace(/\s+w(ith|\/)\s+Radeon.*$/i, ""), 60)
}

// "Advanced Micro Devices, Inc. [AMD/ATI] Navi 44 [Radeon RX 9060 XT]" -> "AMD Radeon RX 9060 XT"
function gpuName(raw) {
  var s = clip(raw, 200)
  var vendor = /nvidia/i.test(s) ? "NVIDIA" : /advanced micro devices|\bAMD\b|\bATI\b/i.test(s) ? "AMD" : /\bintel\b/i.test(s) ? "Intel" : ""
  var marketed = s.match(/\[([^\[\]]+)\]\s*$/)
  var name = tidy(marketed ? marketed[1]
    : s.replace(/^(Intel Corporation|NVIDIA Corporation|Advanced Micro Devices, Inc\.(\s*\[AMD\/ATI\])?)/i, ""), 80)
  if (name !== "" && vendor !== "" && name.toLowerCase().indexOf(vendor.toLowerCase()) !== 0) name = vendor + " " + name
  return clip(name, 60)
}

// "Dell Inc. XPS 14 DA14260" -> "Dell XPS 14 DA14260"
function modelName(raw) {
  return tidy(clip(raw, 200).replace(/,?\s*\b(Inc\.?|Corporation|Corp\.?|Co\.,?\s*Ltd\.?|COMPUTER INC\.?)(?=\s|$)/gi, "")
    .replace(/System Product Name|System manufacturer|To Be Filled By O\.E\.M\.|Default string/gi, ""), 60)
}

// The Omarchy mark ships as block-character art. Turn it into runs of filled
// cells so it can be drawn crisply in any color: { cols, rows, runs: [{x, y, w}] }.
function parseLogo(text) {
  var out = { cols: 0, rows: 0, runs: [] }
  var lines = String(text || "").split("\n").slice(0, 64)
  while (lines.length > 0 && lines[lines.length - 1].trim() === "") lines.pop()
  for (var y = 0; y < lines.length; y++) {
    var chars = Array.from(lines[y]).slice(0, 128)
    var start = -1
    for (var x = 0; x <= chars.length; x++) {
      var filled = x < chars.length && chars[x] !== " " && chars[x] !== "\t" && chars[x] !== "\r"
      if (filled && start < 0) start = x
      if (!filled && start >= 0) {
        out.runs.push({ x: start, y: y, w: x - start })
        out.cols = Math.max(out.cols, x)
        start = -1
      }
    }
  }
  out.rows = out.runs.length > 0 ? lines.length : 0
  return out
}

// 197473 -> { days: 2, hours: 6, minutes: 51 }
function uptimeParts(seconds) {
  var s = Math.max(0, Math.floor(seconds))
  return { days: Math.floor(s / 86400), hours: Math.floor((s % 86400) / 3600), minutes: Math.floor((s % 3600) / 60) }
}

function shellQuote(value) {
  return "'" + String(value).replace(/'/g, "'\\''") + "'"
}
