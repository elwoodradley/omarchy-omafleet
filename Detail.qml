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
  property string view: "overview"

  readonly property color fg: Commons.Color.popups.text
  readonly property var rows: Model.tabRows(status, view)
  readonly property int okCount: Model.tabOk(status, view)
  readonly property var captured: Model.capturedDate(status.captured)
  readonly property real cellWidth: Style.space(68)

  signal runRequested(string action, string machine)
  signal refreshRequested()

  function t(key) { return strings ? strings.t(key) : key }
  function tn(key, n) { return strings ? strings.tn(key, n).arg(Commons.I18n.formatNumber(n, 0)) : key }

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
    if (m.drift === 0) return t("card.synced")
    var parts = []
    if (m.missing > 0) parts.push(t("card.missing").arg(Commons.I18n.formatNumber(m.missing, 0)))
    if (m.different > 0) parts.push(t("card.different").arg(Commons.I18n.formatNumber(m.different, 0)))
    if (m.blocked > 0) parts.push(t("card.blocked").arg(Commons.I18n.formatNumber(m.blocked, 0)))
    return parts.join(" / ")
  }

  // Label/value pairs for one machine card; empty values are left out.
  function cardRows(m) {
    var rows = []
    function add(key, value) { if (value !== "") rows.push({ label: t(key), value: value }) }
    add("card.model", m.model)
    add("card.cpu", m.cpu)
    add("card.gpu", m.gpu)
    add("card.memory", m.memoryGib >= 0 ? gib(m.memoryGib) : "")
    add("card.disk", m.diskTotalGib >= 0 && m.diskFreeGib >= 0
      ? t("card.diskValue").arg(gib(m.diskTotalGib - m.diskFreeGib)).arg(gib(m.diskFreeGib)) : "")
    add("card.omarchy", m.omarchy)
    add("card.kernel", m.kernel)
    add("card.theme", m.theme)
    add("card.uptime", m.uptime >= 0 ? uptime(m.uptime) : "")
    add("card.battery", m.battery < 0 ? ""
      : m.batteryHealth >= 0 ? t("card.batteryValue").arg(m.battery).arg(m.batteryHealth) : t("card.percent").arg(m.battery))
    add("card.tailscale", m.ip)
    add("card.lastSeen", m.self || m.online === "online" ? t("card.now") : when(m.lastSeen !== "" ? m.lastSeen : m.when))
    add("card.drift", driftLine(m) + (m.stale ? " *" : ""))
    add("card.lastSync", m.syncWhen === "" ? "" : t("card.syncValue").arg(when(m.syncWhen)).arg(m.syncBy))
    add("card.updates", m.updates >= 0 ? Commons.I18n.formatNumber(m.updates, 0) : "")
    add("card.failed", m.failedUnits >= 0 ? Commons.I18n.formatNumber(m.failedUnits, 0) : "")
    return rows
  }

  function markOpacity(status) {
    return status === "missing" || status === "blocked" || status === "different" ? 1 : 0.55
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
    opacity: root.markOpacity(status)
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    horizontalAlignment: Text.AlignHCenter
  }

  component Num: Text {
    property int value: 0
    property bool alert: false
    textFormat: Text.PlainText
    width: root.cellWidth
    horizontalAlignment: Text.AlignRight
    text: Commons.I18n.formatNumber(value, 0)
    color: alert && value > 0 ? Commons.Color.urgent : root.fg
    opacity: value > 0 ? 1 : 0.4
    font.family: Style.font.family
    font.pixelSize: Style.font.body
  }

  // One item: status mark, name, and why it differs.
  component ItemRow: Item {
    id: row
    property string status: "ok"
    property string name: ""
    property string detail: ""
    width: parent ? parent.width : 0
    implicitHeight: rowText.implicitHeight + Style.space(6)

    Mark {
      id: rowMark
      status: row.status
      width: Style.space(20)
      anchors.left: parent.left
      anchors.top: rowText.top
    }
    Column {
      id: rowText
      anchors.left: rowMark.right
      anchors.leftMargin: Style.space(4)
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: row.name
        color: root.fg
        font.family: Style.font.family
        font.pixelSize: Style.font.body
        elide: Text.ElideMiddle
      }
      Text {
        textFormat: Text.PlainText
        width: parent.width
        visible: row.detail !== ""
        text: row.detail
        color: root.fg
        opacity: 0.55
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.Wrap
        maximumLineCount: 2
        elide: Text.ElideRight
      }
    }
  }

  Column {
    id: column
    width: parent.width
    spacing: Style.space(10)

    Flow {
      width: parent.width
      spacing: Style.space(4)
      Repeater {
        model: Model.TABS
        Button {
          required property string modelData
          readonly property int drift: Model.tabDrift(root.status, modelData)
          text: drift > 0
            ? root.t("tab.withCount").arg(root.t("tab." + modelData)).arg(Commons.I18n.formatNumber(drift, 0))
            : root.t("tab." + modelData)
          selected: root.view === modelData
          onClicked: root.view = modelData
        }
      }
    }

    // ------------------------------------------------------- not set up yet
    Column {
      width: parent.width
      spacing: Style.space(10)
      visible: !root.status.configured && root.view !== "fleet" && root.view !== "machines"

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
          visible: root.status.error === "" && root.status.reason !== "no-baseline"
          onClicked: root.runRequested("init", "")
        }
        Button {
          text: root.t("action.baseline")
          bordered: true
          visible: root.status.reason === "no-baseline"
          onClicked: root.runRequested("baseline", "")
        }
        Button {
          text: root.t("action.doctor")
          bordered: true
          onClicked: root.runRequested("doctor", "")
        }
        Button {
          text: root.t("action.refresh")
          bordered: true
          onClicked: root.refreshRequested()
        }
      }
    }

    // ------------------------------------------------------------- overview
    Column {
      width: parent.width
      spacing: Style.space(10)
      visible: root.status.configured && root.view === "overview"

      Column {
        width: parent.width
        spacing: Style.space(2)
        Text {
          textFormat: Text.PlainText
          width: parent.width
          text: root.status.drift === 0 ? root.t("overview.synced") : root.tn("overview.drift", root.status.drift)
          color: root.status.drift === 0 ? root.fg : Commons.Color.urgent
          font.family: Style.font.family
          font.pixelSize: Style.font.body * 1.3
          wrapMode: Text.Wrap
        }
        Caption {
          width: parent.width
          wrapMode: Text.Wrap
          text: root.captured
            ? root.t("overview.baseline").arg(root.status.machine).arg(root.status.baselineMachine)
                .arg(root.captured.toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat))
            : root.t("overview.baselineNoDate").arg(root.status.machine).arg(root.status.baselineMachine)
        }
      }

      // Section | here | missing | different | other
      Column {
        width: parent.width
        spacing: Style.space(2)
        Row {
          width: parent.width
          Caption { width: parent.width - root.cellWidth * 4; text: "" }
          Caption { width: root.cellWidth; horizontalAlignment: Text.AlignRight; text: root.t("col.here") }
          Caption { width: root.cellWidth; horizontalAlignment: Text.AlignRight; text: root.t("col.missing") }
          Caption { width: root.cellWidth; horizontalAlignment: Text.AlignRight; text: root.t("col.different") }
          Caption { width: root.cellWidth; horizontalAlignment: Text.AlignRight; text: root.t("col.other") }
        }
        Repeater {
          model: Model.summary(root.status)
          Row {
            id: line
            required property var modelData
            width: parent.width
            Text {
              textFormat: Text.PlainText
              width: parent.width - root.cellWidth * 4
              text: root.t("section." + line.modelData.section)
              color: root.fg
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              elide: Text.ElideRight
            }
            Num { value: line.modelData.ok }
            Num { value: line.modelData.missing; alert: true }
            Num { value: line.modelData.different; alert: true }
            Num { value: line.modelData.other }
          }
        }
      }

      Column {
        width: parent.width
        visible: root.rows.length > 0
        Repeater {
          model: root.view === "overview" ? root.rows : []
          ItemRow {
            required property var modelData
            status: modelData.status
            name: modelData.name.charAt(0) === "~" ? modelData.name : root.t("omarchy." + modelData.name)
            detail: modelData.detail
          }
        }
      }

      PanelSeparator { width: parent.width }

      Flow {
        width: parent.width
        spacing: Style.space(6)
        Button {
          text: root.t("action.import")
          bordered: true
          onClicked: root.runRequested("import", "")
        }
        Button {
          text: root.t("action.refresh")
          bordered: true
          onClicked: root.refreshRequested()
        }
        Button {
          text: root.t("action.doctor")
          bordered: true
          onClicked: root.runRequested("doctor", "")
        }
        Button {
          text: root.t("action.checkin")
          tooltipText: root.t("action.checkinHint")
          bordered: true
          onClicked: root.runRequested("checkin", "")
        }
        Button {
          text: root.t("action.baseline")
          tooltipText: root.t("action.baselineHint")
          bordered: true
          onClicked: root.runRequested("baseline", "")
        }
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        text: root.t("overview.terminalNote")
      }
    }

    // --------------------------------- plugins, packages, dotfiles, system, browser
    Column {
      width: parent.width
      spacing: Style.space(8)
      visible: root.status.configured && root.view !== "overview" && root.view !== "fleet" && root.view !== "machines"

      Body {
        visible: root.rows.length === 0
        opacity: 0.6
        text: root.okCount > 0 ? root.tn("list.allSynced", root.okCount) : root.t("list.empty")
      }

      Flickable {
        id: listFlick
        width: parent.width
        height: Math.min(listColumn.implicitHeight, Style.space(400))
        contentHeight: listColumn.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        visible: root.rows.length > 0

        Column {
          id: listColumn
          width: listFlick.width
          Repeater {
            model: root.view !== "overview" && root.view !== "fleet" && root.view !== "machines" ? root.rows : []
            ItemRow {
              required property var modelData
              status: modelData.status
              name: modelData.name
              detail: modelData.needs !== ""
                ? (modelData.detail !== "" ? root.t("list.detailNeeds").arg(modelData.detail).arg(modelData.needs)
                                           : root.t("list.needs").arg(modelData.needs))
                : modelData.detail
            }
          }
        }
      }

      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.rows.length > 0 && root.okCount > 0
        text: root.tn("list.moreSynced", root.okCount)
      }

      Button {
        text: root.t("action.import")
        bordered: true
        visible: Model.tabDrift(root.status, root.view) > 0
        onClicked: root.runRequested("import", "")
      }
    }

    // ------------------------------------------------------------- machines
    Column {
      width: parent.width
      spacing: Style.space(8)
      visible: root.view === "machines"

      Body {
        visible: root.machines.machines.length === 0
        opacity: 0.6
        text: root.loading ? root.t("loading") : root.t("machines.none")
      }

      Flickable {
        id: cardFlick
        width: parent.width
        height: Math.min(cardFlow.implicitHeight, Style.space(520))
        contentHeight: cardFlow.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        visible: root.machines.machines.length > 0

        Flow {
          id: cardFlow
          width: cardFlick.width
          spacing: Style.space(8)

          Repeater {
            model: root.view === "machines" ? root.machines.machines : []

            // One machine, drawn in that machine's own theme colors.
            Rectangle {
              id: card
              required property var modelData
              readonly property var m: modelData
              readonly property color ink: m.foreground !== "" ? m.foreground : root.fg
              readonly property color tint: m.accent !== "" ? m.accent : Commons.Color.accent
              readonly property bool canReach: m.self || (m.reachable && m.online !== "offline")
              width: cardFlow.width >= Style.space(560) ? (cardFlow.width - cardFlow.spacing) / 2 : cardFlow.width
              implicitHeight: cardBody.implicitHeight + Style.space(20)
              height: implicitHeight
              color: m.background !== "" ? m.background : "transparent"
              border.width: Math.max(1, Style.space(1))
              border.color: Qt.rgba(tint.r, tint.g, tint.b, m.online === "offline" ? 0.3 : 0.9)
              radius: Style.space(4)

              Column {
                id: cardBody
                x: Style.space(10)
                y: Style.space(10)
                width: parent.width - Style.space(20)
                spacing: Style.space(6)

                Row {
                  width: parent.width
                  spacing: Style.space(6)
                  Rectangle {
                    width: Style.space(8)
                    height: width
                    radius: width / 2
                    anchors.verticalCenter: parent.verticalCenter
                    color: card.m.online === "online" ? card.tint : "transparent"
                    border.width: 1
                    border.color: card.m.online === "offline" ? Commons.Color.urgent : card.tint
                  }
                  Text {
                    textFormat: Text.PlainText
                    text: card.m.name
                    color: card.tint
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body * 1.15
                    font.bold: true
                  }
                  Text {
                    textFormat: Text.PlainText
                    anchors.verticalCenter: parent.verticalCenter
                    text: (card.m.baseline ? root.t("card.isBaseline") + "  " : "")
                      + (card.m.self ? root.t("card.isSelf") : root.t("card." + card.m.online))
                    color: card.ink
                    opacity: 0.6
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                  }
                }

                Column {
                  width: parent.width
                  Repeater {
                    model: root.cardRows(card.m)
                    Row {
                      id: fact
                      required property var modelData
                      width: parent.width
                      Text {
                        textFormat: Text.PlainText
                        width: Style.space(84)
                        text: fact.modelData.label
                        color: card.tint
                        opacity: 0.85
                        font.family: Style.font.family
                        font.pixelSize: Style.font.caption
                        elide: Text.ElideRight
                      }
                      Text {
                        textFormat: Text.PlainText
                        width: parent.width - Style.space(84)
                        text: fact.modelData.value
                        color: card.ink
                        font.family: Style.font.family
                        font.pixelSize: Style.font.caption
                        elide: Text.ElideRight
                      }
                    }
                  }
                }

                Flow {
                  width: parent.width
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
                    text: root.t("action.baseline")
                    bordered: true
                    foreground: card.ink
                    accent: card.tint
                    fontSize: Style.font.caption
                    visible: card.canReach && !card.m.baseline
                    onClicked: root.runRequested(card.m.self ? "baseline" : "baselineOn", card.m.name)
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
        text: root.machines.tailscale ? root.t("machines.note") : root.t("machines.noTailscale")
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.machines.hidden > 0
        text: root.tn("fleet.more", root.machines.hidden)
      }
    }

    // ---------------------------------------------------------------- fleet
    Column {
      width: parent.width
      spacing: Style.space(6)
      visible: root.view === "fleet"

      Body {
        visible: root.fleet.machines.length === 0
        opacity: 0.6
        text: root.t("fleet.none")
      }

      Row {
        width: parent.width
        visible: root.fleet.machines.length > 0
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
        height: Math.min(fleetColumn.implicitHeight, Style.space(400))
        contentHeight: fleetColumn.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        visible: root.fleet.rows.length > 0

        Column {
          id: fleetColumn
          width: fleetFlick.width
          Repeater {
            model: root.view === "fleet" ? root.fleet.rows : []
            Row {
              id: fleetRow
              required property var modelData
              width: fleetColumn.width
              topPadding: modelData.header ? Style.space(6) : 0
              Text {
                textFormat: Text.PlainText
                width: parent.width - root.cellWidth * root.fleet.machines.length
                text: fleetRow.modelData.header ? root.t("section." + fleetRow.modelData.section) : fleetRow.modelData.name
                color: root.fg
                opacity: fleetRow.modelData.header ? 0.6 : 1
                font.family: Style.font.family
                font.pixelSize: fleetRow.modelData.header ? Style.font.caption : Style.font.body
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
        visible: root.fleet.machines.length > 0 && root.fleet.rows.length === 0
        opacity: 0.6
        text: root.t("fleet.allSynced")
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.fleet.machines.length > 0
        text: root.t("fleet.legend")
      }
      Caption {
        width: parent.width
        wrapMode: Text.Wrap
        visible: root.fleet.hiddenMachines > 0
        text: root.tn("fleet.more", root.fleet.hiddenMachines)
      }
    }
  }
}
