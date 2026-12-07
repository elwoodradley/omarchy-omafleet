// Run: node tests/model.test.js
const fs = require("fs")
const path = require("path")
const assert = require("assert")

const src = fs.readFileSync(path.join(__dirname, "..", "Model.js"), "utf8").replace(/^\.pragma library\s*/, "")
const M = new Function(src + "\nreturn { clip, parseStatus, parseCompare, cpuName, gpuName, modelName, parseLogo, mark, capturedDate, terminalArgs, shellQuote, emptyStatus, parseMachines, uptimeParts, TABS, MAX_CARDS, MAX_ROWS, MAX_MACHINES }")()

// Garbage in, safe object out
for (const bad of ["", "nope", "[]", "null", "{\"sections\": 5, \"counts\": \"x\"}"]) {
  const s = M.parseStatus(bad)
  assert.strictEqual(s.configured, false)
  assert.strictEqual(s.drift, 0)
}
assert.strictEqual(M.parseStatus("nope").error, "unreadable")

// Markup-shaped and oversized input is carried as plain, bounded text
const hostile = '<img src="https://example.invalid/t">' + "x".repeat(5000)
const s = M.parseStatus(JSON.stringify({
  configured: true, reason: "bogus", machine: hostile,
  baseline: { machine: "desk", captured: "2026-12-06T19:35:52Z" },
  counts: { ok: 2, missing: -5, different: "many" }, drift: 99999,
  sections: {
    plugins: [
      { name: "a.ok", status: "ok", detail: "" },
      { name: hostile, status: "different", detail: "line1\nline2\u0007", needs: ["hey-cli|hey", "x"] },
      { name: "a.missing", status: "missing", detail: "" },
      { name: "a.weird", status: "<b>", detail: "" },
      "junk", null
    ],
    "packages.repo": [{ name: "git", status: "blocked", detail: "" }, { name: "htop", status: "held", detail: "" }],
    evil: [{ name: "x", status: "missing" }]
  }
}))
assert.strictEqual(s.reason, "")
assert.ok(s.machine.length <= 64)
assert.ok(!/[<>&"\s]/.test(s.machine), "machine names cannot carry markup into a tooltip")
assert.strictEqual(M.parseStatus(JSON.stringify({ baseline: { machine: "<b>desk</b>" } })).baselineMachine, "bdeskb")
assert.strictEqual(s.captured, "2026-12-06T19:35:52Z")
assert.strictEqual(s.counts.missing, 0)
assert.strictEqual(s.counts.different, 0)
assert.strictEqual(s.drift, 3, "drift is recounted from the rows, not trusted")
assert.strictEqual(s.sections.evil, undefined)
const rows = s.sections.plugins
assert.deepStrictEqual(rows.map(r => r.status), ["ok", "different", "missing", "unknown"])
assert.ok(rows[1].name.length <= 160)
assert.ok(rows[1].name.startsWith("<img"), "kept as text for a PlainText sink")
assert.strictEqual(rows[1].detail, "line1 line2 ")
assert.strictEqual(rows[1].needs, "hey-cli|hey, x")
assert.strictEqual(M.parseStatus(JSON.stringify({ baseline: { captured: "<script>" } })).captured, "")
assert.strictEqual(M.capturedDate(""), null)
assert.ok(M.capturedDate("2026-12-06T19:35:52Z") instanceof Date)

// Compare table
const machines = []
for (let i = 0; i < 9; i++) machines.push({ name: "m" + i, stale: i === 1, baseline: i === 0 })
const f = M.parseCompare(JSON.stringify({
  machines, total: 12,
  rows: [
    { section: "plugins", name: "a.b", cells: ["ok", "missing", "<x>", "ok", "ok", "ok", "ok", "ok", "ok"] },
    { section: "plugins", name: "c.d", cells: ["ok"] },
    { section: "nope", name: hostile, cells: ["ok", "different"] },
    { section: "dotfiles", name: "~/.bashrc" }
  ]
}))
assert.strictEqual(f.machines.length, M.MAX_MACHINES)
assert.strictEqual(f.hiddenMachines, 3)
assert.strictEqual(f.rows.length, 5, "two section headers and three rows")
assert.strictEqual(f.rows[0].header, true)
assert.deepStrictEqual(f.rows[1].cells, ["ok", "missing", "unknown", "ok", "ok", "ok"])
assert.deepStrictEqual(f.rows[2].cells, ["ok", "unknown", "unknown", "unknown", "unknown", "unknown"])
assert.strictEqual(f.rows[3].header, true)
assert.strictEqual(f.total, 12)
assert.deepStrictEqual(M.parseCompare("{}").machines, [])
const many = { machines: [{ name: "a" }], rows: [] }
for (let i = 0; i < 5000; i++) many.rows.push({ section: "plugins", name: "p" + i, cells: ["missing"] })
assert.strictEqual(M.parseCompare(JSON.stringify(many)).rows.length, M.MAX_ROWS)

// Marks and the terminal
assert.strictEqual(M.mark("different"), "≠")
assert.strictEqual(M.mark("anything else"), "?")
assert.strictEqual(M.terminalArgs("import"), "import")
assert.strictEqual(M.terminalArgs("import; rm -rf ~"), "")
assert.strictEqual(M.terminalArgs("constructor"), "")
assert.strictEqual(M.shellQuote("/home/o'brien/x y"), "'/home/o'\\''brien/x y'")

// Machine actions: a name only reaches the terminal if it is a plain name
assert.strictEqual(M.terminalArgs("push", "xps"), "push xps")
assert.strictEqual(M.terminalArgs("pushDry", "xps"), "push xps --dry-run")
assert.strictEqual(M.terminalArgs("baselineOn", "desk-2"), "baseline --on desk-2")
assert.strictEqual(M.terminalArgs("ssh", "a.b_c"), "ssh a.b_c")
for (const bad of ["xps; rm -rf ~", "$(id)", "-oProxyCommand=x", "a b", "", undefined, "x".repeat(65)])
  assert.strictEqual(M.terminalArgs("push", bad), "", String(bad))
assert.strictEqual(M.terminalArgs("importDry"), "import --dry-run")
assert.strictEqual(M.terminalArgs("send"), "send")
assert.deepStrictEqual(M.TABS, ["machines", "differences"])

// Machine cards
assert.deepStrictEqual(M.parseMachines("junk").machines, [])
const cards = M.parseMachines(JSON.stringify({
  self: "xps", baseline: "desk", tailscale: true,
  machines: [
    { name: "desk", self: false, baseline: true, online: true, target: "desk.ts.net", ip: "100.1.1.1", last_seen: "0001-01-01T00:00:00Z",
      when: "2026-12-06T19:35:52Z", drift: { missing: 0, different: 0, blocked: 0 }, last_sync: { when: "2026-12-05T10:00:00Z", by: "xps" },
      facts: { model: hostile, cpu: "Ryzen", gpu: ["RX 9070", "<b>"], memory_kib: 33554432, disk_total: 1073741824000, disk_free: 536870912000,
               uptime_s: 197473, battery: { percent: 58, health: 97 }, updates: 3, failed_units: 0,
               colors: { accent: "#ffc21a", background: "javascript:1", foreground: "#e6e4f7" } } },
    { name: "lap", self: false, online: false, target: "", ip: "<img>", drift: { missing: 3, different: 1, blocked: "x" }, last_sync: { by: "<b>" }, facts: "nope" },
    { name: "xps", self: true, online: true, drift: null, facts: {} },
    { name: "bad name; rm", facts: {} }, null
  ]
}))
assert.strictEqual(cards.machines.length, 3)
assert.strictEqual(cards.othersDrift, 1)
const desk = cards.machines[0]
assert.ok(desk.model.length <= 60)
assert.strictEqual(desk.gpu, "RX 9070 + <b>", "kept as text for a PlainText sink")
assert.strictEqual(desk.memoryGib, 32)
assert.strictEqual(desk.diskFreeGib, 500)
assert.strictEqual(desk.lastSeen, "", "Tailscale's year-1 'never' is not a date")
assert.strictEqual(desk.syncBy, "xps")
assert.strictEqual(desk.accent, "#ffc21a")
assert.strictEqual(desk.background, "", "only #rrggbb is accepted as a color")
assert.strictEqual(desk.batteryHealth, 97)
assert.strictEqual(desk.reachable, true)
const lap = cards.machines[1]
assert.strictEqual(lap.online, "offline")
assert.strictEqual(lap.ip, "")
assert.strictEqual(lap.drift, 4)
assert.strictEqual(lap.syncBy, "b")
assert.strictEqual(lap.memoryGib, -1)
assert.strictEqual(lap.reachable, false)
assert.strictEqual(cards.machines[2].hasBaseline, false)
const lots = { machines: [] }
for (let i = 0; i < 100; i++) lots.machines.push({ name: "m" + i, facts: {} })
assert.strictEqual(M.parseMachines(JSON.stringify(lots)).machines.length, M.MAX_CARDS)
assert.strictEqual(M.parseMachines(JSON.stringify(lots)).hidden, 100 - M.MAX_CARDS)
assert.deepStrictEqual(M.uptimeParts(197473), { days: 2, hours: 6, minutes: 51 })

// Hardware names are shortened to what a person would say
assert.strictEqual(M.cpuName("Intel(R) Core(TM) Ultra X7 358H"), "Intel Core Ultra X7 358H")
assert.strictEqual(M.cpuName("AMD Ryzen 7 5700X 8-Core Processor"), "AMD Ryzen 7 5700X")
assert.strictEqual(M.cpuName("Intel(R) Core(TM) i7-8665U CPU @ 1.90GHz"), "Intel Core i7-8665U")
assert.strictEqual(M.cpuName("AMD Ryzen 7 7840U w/ Radeon 780M Graphics"), "AMD Ryzen 7 7840U")
assert.strictEqual(M.gpuName("Intel Corporation Panther Lake [Arc B390]"), "Intel Arc B390")
assert.strictEqual(M.gpuName("Advanced Micro Devices, Inc. [AMD/ATI] Navi 44 [Radeon RX 9050 / 9060 XT]"), "AMD Radeon RX 9050 / 9060 XT")
assert.strictEqual(M.gpuName("Advanced Micro Devices, Inc. [AMD/ATI] Device 7590"), "AMD Device 7590")
assert.strictEqual(M.gpuName("NVIDIA Corporation AD104 [GeForce RTX 4070]"), "NVIDIA GeForce RTX 4070")
assert.strictEqual(M.gpuName("Intel Corporation WhiskeyLake-U GT2 [UHD Graphics 620]"), "Intel UHD Graphics 620")
assert.strictEqual(M.modelName("Dell Inc. XPS 14 DA14260"), "Dell XPS 14 DA14260")
assert.strictEqual(M.modelName("ASUS System Product Name"), "ASUS")
assert.strictEqual(M.modelName("ASUSTeK COMPUTER INC. ROG STRIX B550-F"), "ASUSTeK ROG STRIX B550-F")
assert.ok(M.cpuName("x".repeat(999)).length <= 60)
const rich = M.parseMachines(JSON.stringify({ machines: [{ name: "a", facts: {
  threads: 16, packages: 1073, display: "2880x1800 @ 120 Hz", palette: ["#ff0000", "red", "#00ff00", 5] } },
  { name: "b", facts: { threads: "16", display: "<b>", palette: "x" } }] })).machines
assert.deepStrictEqual([rich[0].threads, rich[0].packages, rich[0].display, rich[0].palette], [16, 1073, "2880x1800 @ 120 Hz", ["#ff0000", "#00ff00"]])
assert.deepStrictEqual([rich[1].threads, rich[1].display, rich[1].palette], [-1, "", []])

// The logo: block art becomes bounded runs of filled cells
assert.deepStrictEqual(M.parseLogo("██  █\n  ██\n\n"), { cols: 5, rows: 2, runs: [{ x: 0, y: 0, w: 2 }, { x: 4, y: 0, w: 1 }, { x: 2, y: 1, w: 2 }] })
assert.deepStrictEqual(M.parseLogo(""), { cols: 0, rows: 0, runs: [] })
assert.deepStrictEqual(M.parseLogo(undefined).runs, [])
const big = M.parseLogo(("█".repeat(500) + "\n").repeat(500))
assert.ok(big.rows <= 64 && big.cols <= 128)

console.log("model tests passed")
