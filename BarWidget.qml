import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Bar icon for omafleet: a dot appears when this machine has drifted from the
// fleet baseline. Click for the panel. Nothing here changes the system or
// touches the network; every apply runs `omafleet` in a floating terminal so
// sudo and Omarchy's own plugin warning are visible.
Panel {
  id: root
  moduleName: "io.github.elwoodradley.omafleet"
  ipcTarget: "omafleet"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  readonly property string glyph: ""   // nf-fa-sitemap
  readonly property bool vertical: bar ? bar.vertical : false
  readonly property int barSize: bar ? bar.barSize : Style.bar.sizeHorizontal
  readonly property string pluginDir: String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "").replace(/\/+$/, "")
  readonly property string cli: pluginDir + "/bin/omafleet"
  readonly property int refreshMinutes: Math.max(5, Math.min(240, Number(setting("refreshMinutes", 30)) || 30))
  // Off by default: the only background network use, and only to the user's own fleet repo.
  readonly property bool fetchFleet: setting("fetchFleet", false) === true

  // The Omarchy mark, read from where Omarchy ships it, for the machine cards.
  FileView {
    id: logoFile
    path: "/usr/share/omarchy/icon.txt"
    printErrors: false
    blockLoading: true
  }
  readonly property var logo: Model.parseLogo(String(logoFile.text() || "").substring(0, 16384))

  property var status: Model.emptyStatus()
  property var fleet: Model.emptyFleet()
  property var machines: Model.emptyMachines()
  property bool loading: false
  readonly property int drift: status.configured ? status.drift : 0
  readonly property int othersDrift: machines.othersDrift

  implicitWidth: vertical ? barSize : Style.bar.iconSlot
  implicitHeight: vertical ? Style.bar.iconSlot : barSize

  // Local and read-only: compares the baseline already on disk with this machine.
  function refresh() {
    if (!statusProc.running) {
      loading = true
      statusProc.running = true
    }
  }

  function refreshFleet() {
    if (!compareProc.running) compareProc.running = true
  }

  // Reads the other machines' last reports from disk; pulls them first only if the user turned that on.
  // `pull` is true only when the user pressed Refresh: an explicit request to fetch the fleet repo.
  function refreshMachines(pull) {
    if (machinesProc.running) return
    machinesProc.command = fetchFleet || pull === true ? [cli, "machines", "--json", "--fetch"] : [cli, "machines", "--json"]
    machinesProc.running = true
  }

  // Called by the base Panel's IPC and by the bar for summon/toggle.
  function open() {
    refreshMachines()
    controller.show()
  }

  function runInTerminal(action, machine) {
    var args = Model.terminalArgs(action, machine)
    if (args === "") return
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation", Model.shellQuote(cli) + " " + args])
    close()
  }

  Component.onCompleted: refreshMachines()

  Timer {
    interval: root.refreshMinutes * 60000
    repeat: true
    running: true
    onTriggered: root.refreshMachines()
  }

  Process {
    id: statusProc
    command: [root.cli, "status", "--json"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        root.status = Model.parseStatus(String(text || "").substring(0, 4194304))
        root.loading = false
      }
    }
    onExited: function(code) { if (code !== 0) root.loading = false }
  }

  Process {
    id: compareProc
    command: [root.cli, "compare", "--json", "--no-pull"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.fleet = Model.parseCompare(String(text || "").substring(0, 4194304))
    }
  }

  Process {
    id: machinesProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.machines = Model.parseMachines(String(text || "").substring(0, 4194304))
    }
    // The other views read the same repo, so they follow once any pull is done.
    onExited: { root.refresh(); root.refreshFleet() }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.glyph
    dimmed: !root.status.configured
    tooltipText: root.opened ? ""
      : !root.status.configured ? strings.t("tooltip.setup")
      : root.drift > 0 ? strings.tn("tooltip.drift", root.drift).arg(Commons.I18n.formatNumber(root.drift, 0))
      : root.othersDrift > 0 ? strings.tn("tooltip.others", root.othersDrift).arg(Commons.I18n.formatNumber(root.othersDrift, 0))
      : strings.t("tooltip.synced").arg(root.status.baselineMachine)
    onPressed: function(b) {
      if (b === Qt.LeftButton) {
        if (root.opened) root.close()
        else root.open()
      } else if (b === Qt.RightButton) {
        root.refresh()
      }
    }

    // The drift badge: urgent when this machine has drifted, accent when only another one has.
    Rectangle {
      visible: root.drift > 0 || root.othersDrift > 0
      width: Style.space(6)
      height: width
      radius: width / 2
      color: root.drift > 0 ? (root.bar ? root.bar.urgent : Commons.Color.urgent) : Commons.Color.accent
      anchors.horizontalCenter: parent.horizontalCenter
      anchors.verticalCenter: parent.verticalCenter
      anchors.horizontalCenterOffset: Style.space(7)
      anchors.verticalCenterOffset: -Style.space(6)
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: detail
    contentWidth: fittedContentWidth(Style.space(640))
    contentHeight: fittedContentHeight(detail.implicitHeight, Style.space(820))

    Detail {
      id: detail
      anchors.left: parent.left
      anchors.right: parent.right
      strings: strings
      status: root.status
      fleet: root.fleet
      machines: root.machines
      logo: root.logo
      // Room the screen leaves for the panel's content, so the lists scroll inside it instead of being cut off.
      roomHeight: Math.min(Style.space(820), panel.availableCardHeight > 0 ? panel.availableCardHeight : Style.space(820)) - panel.verticalContentInset
      loading: root.loading

      onCloseRequested: root.close()
      onRunRequested: function(action, machine) { root.runInTerminal(action, machine) }
      onRefreshRequested: root.refreshMachines(true)
    }
  }
}
