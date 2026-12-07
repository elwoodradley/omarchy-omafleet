.pragma library

// Pure helpers, kept free of QML so tests/model.test.js can run them in node.
// Everything here treats the CLI's JSON as untrusted: it carries names and
// details that came from files and from other machines.

var MAX_ROWS = 400
var MAX_MACHINES = 6
var STATUSES = ["ok", "missing", "different", "blocked", "held", "na", "skipped", "unknown"]
var REASONS = ["no-machine", "no-repo", "no-baseline"]
var TABS = ["overview", "machines", "plugins", "packages", "dotfiles", "system", "browser", "fleet"]
var TAB_SECTIONS = {
  plugins: ["plugins"],
  packages: ["packages.repo", "packages.aur"],
  dotfiles: ["dotfiles"],
  system: ["system", "services"],
  browser: ["browser"]
}
var SECTIONS = ["omarchy", "plugins", "packages.repo", "packages.aur", "dotfiles", "system", "services", "browser"]
var MARKS = { ok: "✓", missing: "✗", different: "≠", blocked: "!", held: "…", na: "–", skipped: "–", unknown: "?" }
var DRIFT = ["missing", "different", "blocked"]
var ACTIONS = { "import": "import", importDry: "import --dry-run", baseline: "baseline", doctor: "doctor", init: "init", checkin: "checkin" }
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

function tabDrift(status, tab) {
  var secs = TAB_SECTIONS[tab] || []
  var n = 0
  for (var i = 0; i < secs.length; i++) {
    var rows = status.sections[secs[i]] || []
    for (var j = 0; j < rows.length; j++) if (DRIFT.indexOf(rows[j].status) >= 0) n++
  }
  return n
}

// Rows for one tab: everything that is not simply in sync, drift first.
function tabRows(status, tab) {
  var secs = tab === "overview" ? ["omarchy"] : (TAB_SECTIONS[tab] || [])
  var order = { missing: 0, different: 1, blocked: 2, held: 3, na: 4, skipped: 4, unknown: 5 }
  var out = []
  for (var i = 0; i < secs.length; i++) {
    var rows = status.sections[secs[i]] || []
    for (var j = 0; j < rows.length; j++) if (rows[j].status !== "ok") out.push(rows[j])
  }
  out.sort(function(a, b) { return order[a.status] - order[b.status] })
  return out.slice(0, MAX_ROWS)
}

function tabOk(status, tab) {
  var secs = TAB_SECTIONS[tab] || []
  var n = 0
  for (var i = 0; i < secs.length; i++) {
    var rows = status.sections[secs[i]] || []
    for (var j = 0; j < rows.length; j++) if (rows[j].status === "ok") n++
  }
  return n
}

// One line per section for the overview.
function summary(status) {
  var out = []
  for (var i = 0; i < SECTIONS.length; i++) {
    var rows = status.sections[SECTIONS[i]] || []
    if (rows.length === 0) continue
    var line = { section: SECTIONS[i], ok: 0, missing: 0, different: 0, other: 0 }
    for (var j = 0; j < rows.length; j++) {
      var st = rows[j].status
      if (st === "ok" || st === "missing" || st === "different") line[st]++
      else line.other++
    }
    out.push(line)
  }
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
      model: clip(f.model, 80), cpu: clip(f.cpu, 80),
      gpu: Array.isArray(f.gpu) ? clip(f.gpu.slice(0, 4).join(", "), 160) : "",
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

// 197473 -> { days: 2, hours: 6, minutes: 51 }
function uptimeParts(seconds) {
  var s = Math.max(0, Math.floor(seconds))
  return { days: Math.floor(s / 86400), hours: Math.floor((s % 86400) / 3600), minutes: Math.floor((s % 3600) / 60) }
}

function shellQuote(value) {
  return "'" + String(value).replace(/'/g, "'\\''") + "'"
}
