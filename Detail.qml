import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// The card. Every name and detail shown here came from a file, a package
// list, or another machine's report, so every Text is PlainText.
PanelKeyCatcher {
  id: root

  property var strings: null
  property var status: Model.emptyStatus()
  property var fleet: Model.emptyFleet()
  property var machines: Model.emptyMachines()
  property bool loading: false
  property var logo: ({ cols: 0, rows: 0, runs: [] })
  property string view: "machines"
  property real roomHeight: Style.space(760)
  // What is left for a scrolling list once the tabs, setup notice and footnotes have their space.
  readonly property real listRoom: Math.max(Style.space(160),
    roomHeight - header.implicitHeight - (setup.visible ? setup.implicitHeight + column.spacing : 0) - column.spacing)

  readonly property color fg: Commons.Color.popups.text
  readonly property var captured: Model.capturedDate(status.captured)
  readonly property real cellWidth: Math.min(Style.space(124), width * 0.6 / Math.max(1, fleet.machines.length))
  readonly property int px: Math.max(1, Math.round(Style.space(2)))   // one logo cell
  readonly property real labelWidth: Style.space(78)

  signal runRequested(string action, string machine)
  signal refreshRequested()

  function t(key) { return strings ? strings.t(key) : key }
  function tn(key, n) { return strings ? strings.tn(key, n).arg(Commons.I18n.formatNumber(n, 0)) : key }
  function n(value) { return Commons.I18n.formatNumber(value, 0) }

  function markColor(status) {
    if (status === "missing" || status === "blocked") return Commons.Color.urgent
    if (status === "different") return Commons.Color.accent
    return root.fg
  }

  function when(iso) {
    var d = Model.capturedDate(iso)
    return d ? d.toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat) : ""
  }

  function gib(value) { return t("unit.gib").arg(Commons.I18n.formatNumber(value, value < 100 ? 1 : 0)) }

  function uptime(seconds) {
    var p = Model.uptimeParts(seconds)
    return p.days > 0 ? t("uptime.days").arg(p.days).arg(p.hours) : t("uptime.hours").arg(p.hours).arg(p.minutes)
  }

  function driftLine(m) {
    if (!m.hasBaseline) return t("card.noBaseline")
    if (m.baseline) return t("card.isBaselineLine")
    if (m.drift === 0) return t("card.synced")
    var parts = []
    if (m.missing > 0) parts.push(t("card.missing").arg(n(m.missing)))
    if (m.different > 0) parts.push(t("card.different").arg(n(m.different)))
    if (m.blocked > 0) parts.push(t("card.blocked").arg(n(m.blocked)))
    return parts.join(" · ")
  }

  function reportLine(m) {
    var parts = []
    if (m.stale) parts.push(t("card.stale"))
    if (!m.self && m.when !== "") parts.push(t("card.reported").arg(when(m.when)))
    if (m.syncWhen !== "" && m.syncBy !== "") parts.push(t("card.syncedWhen").arg(when(m.syncWhen)).arg(m.syncBy))
    if (m.failedUnits > 0) parts.push(tn("card.failedUnits", m.failedUnits))
    return parts.join(" · ")
  }

  // The spec sheet for one machine. `level` (0..1) draws a meter; empty values are left out.
  function cardRows(m) {
    var rows = []
    function add(key, value, level, warn) {
      if (value !== "") rows.push({ label: t(key), value: value, level: level === undefined ? -1 : level, warn: warn === true })
    }
    add("card.host", m.model)
    add("card.cpu", m.cpu !== "" && m.threads > 0 ? t("card.cpuThreads").arg(m.cpu).arg(n(m.threads)) : m.cpu)
    add("card.gpu", m.gpu)
    add("card.display", m.display)
    add("card.memory", m.memoryGib >= 0 ? gib(m.memoryGib) : "")
    if (m.diskTotalGib > 0 && m.diskFreeGib >= 0) {
      var used = Math.max(0, m.diskTotalGib - m.diskFreeGib)
      add("card.disk", t("card.diskValue").arg(gib(used)).arg(gib(m.diskTotalGib)), used / m.diskTotalGib, used / m.diskTotalGib > 0.9)
    }
    if (m.battery >= 0)
      add("card.battery", m.batteryHealth >= 0 ? t("card.batteryValue").arg(m.battery).arg(m.batteryHealth) : t("card.percent").arg(m.battery),
          m.battery / 100, m.battery < 15)
    add("card.os", m.omarchy !== "" ? t("card.osValue").arg(m.omarchy) : "")
    add("card.kernel", m.kernel)
    add("card.packages", m.packages < 0 ? "" : m.updates > 0 ? tn("card.packagesUpdates", m.updates).arg(n(m.packages)) : n(m.packages))
    add("card.theme", m.theme)
    add("card.uptime", m.uptime >= 0 ? uptime(m.uptime) : "")
    add("card.network", m.ip)
    return rows
  }

  implicitHeight: column.implicitHeight

  onTabRequested: function(direction) {
    var i = Model.TABS.indexOf(view)
    view = Model.TABS[(i + direction + Model.TABS.length) % Model.TABS.length]
  }
  onTextKey: function(text, modifiers) {
    if (text === "r") refreshRequested()
    else if (text === "i" && status.configured) runRequested("import", "")
  }

  component Body: Text {
    textFormat: Text.PlainText
    width: parent ? parent.width : 0
    color: root.fg
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    wrapMode: Text.Wrap
  }

  component Caption: Text {
    textFormat: Text.PlainText
    color: root.fg
    opacity: 0.6
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  component Mark: Text {
    property string status: "ok"
    textFormat: Text.PlainText
    text: Model.mark(status)
    color: root.markColor(status)
    opacity: status === "missing" || status === "blocked" || status === "different" ? 1 : 0.45
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    horizontalAlignment: Text.AlignHCenter
  }

  // A small label in a box: BASELINE, ONLINE, ...
  component Pill: Rectangle {
    id: pill
    property string text: ""
    property color tone: root.fg
    property color ink: root.fg
    property bool filled: false
    implicitWidth: pillText.implicitWidth + Style.space(12)
    implicitHeight: pillText.implicitHeight + Style.space(4)
    radius: Style.space(3)
    color: filled ? tone : "transparent"
    border.width: 1
    border.color: tone
    Text {
      id: pillText
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: pill.text
      color: pill.filled ? pill.ink : pill.tone
      font.family: Style.font.family
      font.pixelSize: Style.font.caption * 0.85
      font.letterSpacing: Style.space(1)
      font.bold: true
    }
  }

  Column {
    id: column
    width: parent.width
    spacing: Style.space(12)

    Item {
      id: header
      width: parent.width
      implicitHeight: tabs.implicitHeight
      Row {
        id: tabs
        spacing: Style.space(4)
        Repeater {
          model: Model.TABS
          Button {
            required property string modelData
            readonly property int drift: modelData === "differences" && root.status.configured ? root.status.drift : 0
            text: drift > 0 ? root.t("tab.withCount").arg(root.t("tab." + modelData)).arg(root.n(drift)) : root.t("tab." + modelData)
            selected: root.view === modelData
            onClicked: root.view = modelData
          }
        }
      }
      Row {
        anchors.right: parent.right
        anchors.verticalCenter: tabs.verticalCenter
        spacing: Style.space(4)
        Button {
          text: root.t("action.send")
          tooltipText: root.t("action.sendHint")
          fontSize: Style.font.caption
          visible: root.status.configured
          onClicked: root.runRequested("send", "")
        }
        Button {
          text: root.t("action.doctor")
          fontSize: Style.font.caption
          onClicked: root.runRequested("doctor", "")
        }
        Button {
          text: root.t("action.checkin")
          tooltipText: root.t("action.checkinHint")
          fontSize: Style.font.caption
          visible: root.status.configured
          onClicked: root.runRequested("checkin", "")
        }
        Button {
          text: root.t("action.refresh")
          tooltipText: root.t("action.refreshHint")
          fontSize: Style.font.caption
          onClicked: root.refreshRequested()
        }
      }
    }

    // ------------------------------------------------------- not set up yet
    Column {
      id: setup
      width: parent.width
      spacing: Style.space(10)
      visible: !root.status.configured

      Body {
        text: root.status.error !== "" ? root.t("setup.error")
          : root.status.reason === "no-baseline" ? root.t("setup.noBaseline")
          : root.status.reason === "no-repo" ? root.t("setup.noRepo")
          : root.loading ? root.t("loading") : root.t("setup.noMachine")
      }
      Body {
        visible: root.status.error !== ""
        text: root.status.error
        color: Commons.Color.urgent
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.status.error === "" && !root.loading
        text: root.status.reason === "no-baseline" ? root.t("setup.noBaselineHint") : root.t("setup.hint")
      }
      Flow {
        width: parent.width
        spacing: Style.space(6)
        Button {
          text: root.t("action.init")
          bordered: true
          visible: root.status.error === "" && root.status.reason !== "no-baseline" && !root.loading
          onClicked: root.runRequested("init", "")
        }
        Button {
          text: root.t("action.baseline")
          bordered: true
          visible: root.status.reason === "no-baseline"
          onClicked: root.runRequested("baseline", "")
        }
      }
    }

    // ------------------------------------------------------------- machines
    Column {
      id: machinesView
      // Height of everything in this view except the scrolling list.
      readonly property real extras: {
        var h = 0
        for (var i = 0; i < children.length; i++)
          if (children[i] !== cardFlick && children[i].visible) h += children[i].implicitHeight + spacing
        return h
      }
      width: parent.width
      spacing: Style.space(8)
      visible: root.view === "machines"

      Body {
        visible: root.machines.machines.length === 0 && root.status.configured
        opacity: 0.6
        text: root.loading ? root.t("loading") : root.t("machines.none")
      }

      Flickable {
        id: cardFlick
        width: parent.width
        height: Math.min(cards.implicitHeight, root.listRoom - machinesView.extras)
        contentHeight: cards.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        visible: root.machines.machines.length > 0

        Column {
          id: cards
          width: cardFlick.width
          spacing: Style.space(10)

          Repeater {
            model: root.view === "machines" ? root.machines.machines : []

            // One machine as a spec sheet, drawn in that machine's own theme colors.
            Rectangle {
              id: card
              required property var modelData
              readonly property var m: modelData
              readonly property color ink: m.foreground !== "" ? m.foreground : root.fg
              readonly property color tint: m.accent !== "" ? m.accent : Commons.Color.accent
              readonly property color paper: m.background !== "" ? m.background : Commons.Color.popups.background
              readonly property bool away: m.online === "offline"
              readonly property bool canReach: m.self || (m.reachable && !away)
              readonly property real pad: Style.space(14)
              width: cards.width
              implicitHeight: sheet.implicitHeight + pad * 2
              height: implicitHeight
              color: paper
              border.width: 1
              border.color: Qt.rgba(tint.r, tint.g, tint.b, away ? 0.25 : 0.7)
              radius: Style.space(6)

              Column {
                id: sheet
                x: card.pad
                y: card.pad
                width: parent.width - card.pad * 2
                spacing: Style.space(12)

                Item {
                  width: parent.width
                  implicitHeight: Math.max(art.implicitHeight, specs.implicitHeight)

                  // The Omarchy mark in this machine's accent, with its palette underneath.
                  Column {
                    id: art
                    width: root.logo.cols * root.px
                    spacing: Style.space(10)
                    opacity: card.away ? 0.35 : 1
                    visible: root.logo.cols > 0
                    Item {
                      width: parent.width
                      height: root.logo.rows * root.px * 2
                      Repeater {
                        model: root.logo.runs
                        Rectangle {
                          required property var modelData
                          x: modelData.x * root.px
                          y: modelData.y * root.px * 2
                          width: modelData.w * root.px
                          height: root.px * 2
                          color: card.tint
                        }
                      }
                    }
                    Row {
                      id: swatches
                      readonly property int count: card.m.palette.length
                      spacing: Style.space(3)
                      visible: count > 0
                      Repeater {
                        model: card.m.palette
                        Rectangle {
                          required property string modelData
                          width: Math.floor((art.width - swatches.spacing * (swatches.count - 1)) / Math.max(1, swatches.count))
                          height: Style.space(8)
                          radius: Style.space(1)
                          color: modelData
                        }
                      }
                    }
                  }

                  Column {
                    id: specs
                    anchors.left: art.visible ? art.right : parent.left
                    anchors.leftMargin: art.visible ? Style.space(18) : 0
                    anchors.right: parent.right
                    spacing: Style.space(6)

                    Item {
                      width: parent.width
                      implicitHeight: Math.max(title.implicitHeight, pills.implicitHeight)
                      Text {
                        id: title
                        textFormat: Text.PlainText
                        anchors.left: parent.left
                        anchors.right: pills.left
                        anchors.rightMargin: Style.space(8)
                        anchors.verticalCenter: parent.verticalCenter
                        text: card.m.name
                        color: card.tint
                        font.family: Style.font.family
                        font.pixelSize: Style.font.body * 1.25
                        font.bold: true
                        elide: Text.ElideRight
                      }
                      Row {
                        id: pills
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Style.space(4)
                        Pill {
                          visible: card.m.baseline
                          text: root.t("card.isBaseline")
                          tone: card.tint
                          ink: card.paper
                          filled: true
                        }
                        Pill {
                          text: card.m.self ? root.t("card.isSelf") : root.t("card." + card.m.online)
                          tone: card.away ? Commons.Color.urgent : card.m.self || card.m.online === "online" ? card.tint : card.ink
                          opacity: card.m.self || card.m.online !== "unknown" ? 1 : 0.6
                        }
                      }
                    }

                    Rectangle {
                      width: parent.width
                      height: 1
                      color: card.tint
                      opacity: 0.35
                    }

                    Column {
                      width: parent.width
                      spacing: Style.space(1)
                      Repeater {
                        model: root.cardRows(card.m)
                        Item {
                          id: fact
                          required property var modelData
                          width: parent.width
                          implicitHeight: factValue.implicitHeight
                          Text {
                            textFormat: Text.PlainText
                            width: root.labelWidth
                            text: fact.modelData.label
                            color: card.tint
                            font.family: Style.font.family
                            font.pixelSize: Style.font.caption
                            font.bold: true
                            elide: Text.ElideRight
                          }
                          Rectangle {
                            id: meter
                            visible: fact.modelData.level >= 0
                            x: root.labelWidth
                            anchors.verticalCenter: parent.verticalCenter
                            width: visible ? Style.space(88) : 0
                            height: Style.space(6)
                            radius: height / 2
                            color: Qt.rgba(card.ink.r, card.ink.g, card.ink.b, 0.15)
                            Rectangle {
                              width: Math.max(parent.height, parent.width * Math.min(1, fact.modelData.level))
                              height: parent.height
                              radius: parent.radius
                              color: fact.modelData.warn ? Commons.Color.urgent : card.tint
                            }
                          }
                          Text {
                            id: factValue
                            textFormat: Text.PlainText
                            x: root.labelWidth + (meter.visible ? meter.width + Style.space(8) : 0)
                            width: parent.width - x
                            text: fact.modelData.value
                            color: card.ink
                            font.family: Style.font.family
                            font.pixelSize: Style.font.caption
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                          }
                        }
                      }
                    }
                  }
                }

                Rectangle {
                  width: parent.width
                  height: 1
                  color: card.ink
                  opacity: 0.12
                }

                // Where it stands against the baseline, and what can be done about it.
                Item {
                  width: parent.width
                  implicitHeight: Math.max(standing.implicitHeight, actions.implicitHeight)
                  Column {
                    id: standing
                    anchors.left: parent.left
                    anchors.right: actions.left
                    anchors.rightMargin: Style.space(10)
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                      textFormat: Text.PlainText
                      width: parent.width
                      text: (card.m.hasBaseline && card.m.drift === 0 ? "✓ " : card.m.drift > 0 ? "≠ " : "") + root.driftLine(card.m)
                      color: card.m.drift > 0 ? Commons.Color.urgent : card.ink
                      font.family: Style.font.family
                      font.pixelSize: Style.font.body
                      elide: Text.ElideRight
                    }
                    Text {
                      textFormat: Text.PlainText
                      width: parent.width
                      visible: text !== ""
                      text: root.reportLine(card.m)
                      color: card.ink
                      opacity: 0.55
                      font.family: Style.font.family
                      font.pixelSize: Style.font.caption * 0.9
                      wrapMode: Text.Wrap
                      maximumLineCount: 2
                      elide: Text.ElideRight
                    }
                  }
                  Row {
                    id: actions
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Style.space(4)
                    Button {
                      text: root.t("card.pull")
                      bordered: true
                      foreground: card.ink
                      accent: card.tint
                      fontSize: Style.font.caption
                      visible: card.canReach && card.m.hasBaseline && !card.m.baseline
                      onClicked: root.runRequested(card.m.self ? "import" : "push", card.m.name)
                    }
                    Button {
                      text: root.t("card.dryRun")
                      bordered: true
                      foreground: card.ink
                      accent: card.tint
                      fontSize: Style.font.caption
                      visible: card.canReach && card.m.hasBaseline && !card.m.baseline
                      onClicked: root.runRequested(card.m.self ? "importDry" : "pushDry", card.m.name)
                    }
                    Button {
                      text: root.t("card.ssh")
                      bordered: true
                      foreground: card.ink
                      accent: card.tint
                      fontSize: Style.font.caption
                      visible: !card.m.self && card.canReach
                      onClicked: root.runRequested("ssh", card.m.name)
                    }
                    Button {
                      text: card.m.baseline ? root.t("action.rebaseline") : root.t("action.baseline")
                      tooltipText: root.t("action.baselineHint")
                      bordered: true
                      foreground: card.ink
                      accent: card.tint
                      fontSize: Style.font.caption
                      visible: card.canReach && (card.m.self || !card.m.baseline)
                      onClicked: root.runRequested(card.m.self ? "baseline" : "baselineOn", card.m.name)
                    }
                  }
                }
              }
            }
          }
        }
      }

      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: !root.machines.tailscale && root.machines.machines.length > 1
        text: root.t("machines.noTailscale")
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.machines.hidden > 0
        text: root.tn("fleet.more", root.machines.hidden)
      }
    }

    // ---------------------------------------------------------- differences
    Column {
      id: differencesView
      readonly property real extras: {
        var h = 0
        for (var i = 0; i < children.length; i++)
          if (children[i] !== fleetFlick && children[i].visible) h += children[i].implicitHeight + spacing
        return h
      }
      width: parent.width
      spacing: Style.space(8)
      visible: root.view === "differences" && root.status.configured

      Column {
        width: parent.width
        spacing: Style.space(2)
        Text {
          textFormat: Text.PlainText
          width: parent.width
          text: root.status.drift === 0 ? root.t("overview.synced") : root.tn("overview.drift", root.status.drift)
          color: root.status.drift === 0 ? root.fg : Commons.Color.urgent
          font.family: Style.font.family
          font.pixelSize: Style.font.body * 1.25
          wrapMode: Text.Wrap
        }
        Caption {
          width: parent.width
          wrapMode: Text.Wrap
          text: root.captured
            ? root.t("diff.baseline").arg(root.status.baselineMachine)
                .arg(root.captured.toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat))
            : root.t("diff.baselineNoDate").arg(root.status.baselineMachine)
        }
      }

      Row {
        width: parent.width
        visible: root.fleet.rows.length > 0
        Item { width: parent.width - root.cellWidth * root.fleet.machines.length; height: 1 }
        Repeater {
          model: root.fleet.machines
          Caption {
            required property var modelData
            width: root.cellWidth
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            opacity: modelData.baseline ? 1 : 0.6
            text: modelData.stale ? root.t("fleet.stale").arg(modelData.name) : modelData.name
          }
        }
      }

      Flickable {
        id: fleetFlick
        width: parent.width
        height: Math.min(fleetColumn.implicitHeight, root.listRoom - differencesView.extras)
        contentHeight: fleetColumn.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        visible: root.fleet.rows.length > 0

        Column {
          id: fleetColumn
          width: fleetFlick.width
          Repeater {
            model: root.view === "differences" ? root.fleet.rows : []
            Row {
              id: fleetRow
              required property var modelData
              width: fleetColumn.width
              topPadding: modelData.header ? Style.space(8) : 0
              Text {
                textFormat: Text.PlainText
                width: parent.width - root.cellWidth * root.fleet.machines.length
                text: fleetRow.modelData.header ? root.t("section." + fleetRow.modelData.section)
                  : fleetRow.modelData.section === "omarchy" && fleetRow.modelData.name.charAt(0) !== "~"
                    ? root.t("omarchy." + fleetRow.modelData.name) : fleetRow.modelData.name
                color: fleetRow.modelData.header ? Commons.Color.accent : root.fg
                font.family: Style.font.family
                font.pixelSize: fleetRow.modelData.header ? Style.font.caption : Style.font.body
                font.bold: fleetRow.modelData.header
                elide: Text.ElideMiddle
              }
              Repeater {
                model: fleetRow.modelData.cells
                Mark {
                  required property string modelData
                  width: root.cellWidth
                  status: modelData
                }
              }
            }
          }
        }
      }

      Body {
        visible: root.fleet.rows.length === 0
        opacity: 0.6
        text: root.fleet.machines.length > 0 ? root.t("fleet.allSynced") : root.t("fleet.none")
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.fleet.rows.length > 0
        text: root.t("fleet.legend")
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.fleet.hiddenMachines > 0
        text: root.tn("fleet.more", root.fleet.hiddenMachines)
      }
      Button {
        text: root.t("action.import")
        bordered: true
        visible: root.status.drift > 0
        onClicked: root.runRequested("import", "")
      }
    }
  }
}
