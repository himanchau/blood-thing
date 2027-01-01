import AppKit

@main
@MainActor
final class Dash: NSObject, NSApplicationDelegate {
  static func main() {
    umask(0o077)
    let app = NSApplication.shared
    let delegate = Dash()
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
  }

  private var isConnected = false
  private var runtime: Runtime!
  private var host, worker, viewer: Process?
  private var input: Pipe?
  private var serial = ""
  private var scan: Task<Void, Never>?
  private var epoch = 0
  private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
  private let status = NSMenuItem(title: "Starting", action: nil, keyEquivalent: "")
  private let mirror = NSMenuItem(
    title: "Open Mirror", action: #selector(openMirror), keyEquivalent: "m")
  private let retry = NSMenuItem(title: "Connect…", action: #selector(connect), keyEquivalent: "")
  private let forget = NSMenuItem(
    title: "Forget Car Thing…", action: #selector(unpair), keyEquivalent: "")
  private var transaction = false
  private let sender = AgentLink(), receiver = AgentLink()
  private let send = NSMenuItem(
    title: "Share Local Agents…", action: #selector(shareAgents), keyEquivalent: "")
  private let receive = NSMenuItem(
    title: "Link Another Mac…", action: #selector(linkMac), keyEquivalent: "")
  private var spotify: SpotifyAccount!
  private let favorite = NSMenuItem(
    title: "Add Spotify Favorite…", action: #selector(addFavorite), keyEquivalent: "")
  private let pair = NSMenuItem(
    title: "Pair Bluetooth…", action: #selector(pairRadio), keyEquivalent: "")
  private let preferUSB = NSMenuItem(
    title: "Prefer USB", action: #selector(toggleUSB), keyEquivalent: "")
  private let compat = NSMenuItem(
    title: "USB Compatibility…", action: #selector(compatibility), keyEquivalent: "")
  private let verifyBackup = NSMenuItem(
    title: "Verify Firmware Backup…", action: #selector(checkBackup), keyEquivalent: "")
  private let title = NSTextField(labelWithString: "")
  private let detail = NSTextField(wrappingLabelWithString: "")
  private let panelActions = NSStackView()
  private let primary = NSButton(title: "Connect", target: nil, action: nil)
  private var action: (() -> Void)?
  private let panel = NSPanel(
    contentRect: NSRect(x: 0, y: 0, width: 410, height: 290),
    styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: false)

  func applicationDidFinishLaunching(_ notification: Notification) {
    do { runtime = try Runtime() } catch {
      NSAlert(error: error).runModal()
      NSApp.terminate(nil)
      return
    }
    item.button?.image = Mark.menu()
    let main = NSMenu()
    let edit = NSMenu(title: "Edit")
    let editItem = NSMenuItem(title: "Edit", action: nil, keyEquivalent: "")
    editItem.submenu = edit
    main.addItem(editItem)
    edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
    edit.addItem(
      withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
    NSApp.mainMenu = main
    let menu = NSMenu()
    menu.autoenablesItems = false
    let quit = NSMenuItem(
      title: "Quit Dash", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    for (row, symbol) in [
      (send, "square.and.arrow.up"), (receive, "desktopcomputer"),
      (favorite, "star"),
      (pair, "antenna.radiowaves.left.and.right"), (compat, "cable.connector"),
      (verifyBackup, "checkmark.shield"), (mirror, "rectangle.on.rectangle"),
      (retry, "arrow.clockwise"), (forget, "cable.connector.slash"),
    ] {
      row.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
      row.target = self
    }
    status.isEnabled = false
    preferUSB.target = self
    preferUSB.state = UserDefaults.standard.bool(forKey: "USBOnly") ? .on : .off
    let device = NSMenuItem(title: "Device", action: nil, keyEquivalent: "")
    device.submenu = NSMenu()
    device.submenu?.autoenablesItems = false
    device.submenu?.items = [pair, preferUSB, compat, .separator(), verifyBackup, forget]
    spotify = SpotifyAccount(home: runtime.home, window: panel, favorite: favorite)
    spotify.didDisconnect = { [weak self] in
      guard let self, self.host != nil, !self.transaction else { return }
      self.stop()
      self.begin()
    }
    menu.items = [
      .sectionHeader(title: "Dash"), status, .separator(), mirror, spotify.menu, .separator(), receive,
      send, .separator(), device, retry, quit,
    ]
    item.menu = menu
    DistributedNotificationCenter.default().addObserver(
      self, selector: #selector(heardTrack(_:)),
      name: Notification.Name("com.spotify.client.PlaybackStateChanged"), object: nil)
    panel.title = "Dash"
    panel.titleVisibility = .hidden
    panel.titlebarAppearsTransparent = true
    panel.isReleasedWhenClosed = false
    panel.hidesOnDeactivate = false
    panel.appearance = NSAppearance(named: .darkAqua)
    panel.backgroundColor = NSColor(white: 0.055, alpha: 1)
    panel.center()
    let icon = NSImageView(image: Mark.dial(60))
    title.font = NSFont.systemFont(ofSize: 23, weight: .bold)
    detail.alignment = .center
    detail.font = NSFont.systemFont(ofSize: 14)
    detail.textColor = .secondaryLabelColor
    detail.preferredMaxLayoutWidth = 345
    primary.bezelStyle = .rounded
    primary.controlSize = .large
    primary.bezelColor = Mark.accent
    primary.target = self
    primary.action = #selector(advance)
    primary.keyEquivalent = "\r"
    panelActions.orientation = .horizontal
    panelActions.alignment = .centerY
    panelActions.addArrangedSubview(primary)
    let stack = NSStackView(views: [icon, title, detail, panelActions])
    stack.orientation = .vertical
    stack.alignment = .centerX
    stack.spacing = 13
    stack.setCustomSpacing(20, after: detail)
    stack.translatesAutoresizingMaskIntoConstraints = false
    let content = panel.contentView!
    content.addSubview(stack)
    NSLayoutConstraint.activate([
      stack.centerXAnchor.constraint(equalTo: content.centerXAnchor),
      stack.centerYAnchor.constraint(equalTo: content.centerYAnchor, constant: 5),
      detail.widthAnchor.constraint(equalToConstant: 345),
      primary.widthAnchor.constraint(greaterThanOrEqualToConstant: 146),
    ])
    if FileManager.default.fileExists(atPath: rtFile("peer.json").path) { startLink(false) }
    if CommandLine.arguments.contains("--share-only")
      && FileManager.default.fileExists(atPath: rtFile("share.json").path)
    {
      screen("Agent sharing", "Use the Dash menu to stop sharing.")
      startLink(true)
    } else {
      begin()
    }
  }

  func application(_ application: NSApplication, open urls: [URL]) {
    guard urls.count == 1 else { return }
    spotify?.receive(urls[0])
  }

  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool
  {
    showPanel()
    return true
  }

  private func showPanel() {
    NSApp.activate(ignoringOtherApps: true)
    panel.makeKeyAndOrderFront(nil)
  }

  private func screen(
    _ heading: String, _ text: String, _ button: String = "", _ click: (() -> Void)? = nil
  ) {
    status.title = heading
    item.button?.toolTip = "Dash · " + heading
    title.stringValue = heading
    detail.stringValue = text
    primary.title = button
    primary.isHidden = button.isEmpty
    action = click
    let usb = heading == "Connected via USB"
    let radio = heading == "Connected via Bluetooth"
    panelActions.isHidden = button.isEmpty
    if usb || radio {
      if !panelActions.arrangedSubviews.contains(spotify.connectButton) {
        panelActions.insertArrangedSubview(spotify.connectButton, at: 0)
      }
    } else if panelActions.arrangedSubviews.contains(spotify.connectButton) {
      panelActions.removeArrangedSubview(spotify.connectButton)
      spotify.connectButton.removeFromSuperview()
    }
    mirror.isEnabled = (usb && !runtime.usesDirectUSB) || radio
    isConnected = usb || radio
    pair.isEnabled = usb || radio
    compat.isEnabled = runtime.usesDirectUSB && !transaction
    preferUSB.isEnabled = !serial.isEmpty && !transaction
    retry.isEnabled = !transaction
    retry.title = worker == nil ? "Connect…" : "Restart Bridge"
    forget.isEnabled = !serial.isEmpty && !transaction
  }

  @objc private func advance() { action?() }
  @objc private func openMirror() {
    guard let adb = runtime.adb, !serial.isEmpty else { return }
    if let p = viewer, p.isRunning {
      NSRunningApplication(processIdentifier: p.processIdentifier)?.activate()
      return
    }
    let p = runtime.task("dash-viewer", [adb.path, serial])
    do {
      try p.run()
      viewer = p
    } catch { NSAlert(error: error).runModal() }
  }

  @objc private func unpair() {
    let alert = NSAlert()
    alert.messageText = "Forget this Car Thing?"
    alert.informativeText =
      "This stops the bridge and removes the local USB and Bluetooth pairing. Your Car Thing stays unchanged."
    alert.addButton(withTitle: "Forget")
    alert.addButton(withTitle: "Cancel")
    guard alert.runModal() == .alertFirstButtonReturn else { return }
    do {
      for file in [runtime.radio, runtime.clip]
      where FileManager.default.fileExists(atPath: file.path) {
        try FileManager.default.removeItem(at: file)
      }
      if FileManager.default.fileExists(atPath: runtime.pairing.path) {
        try FileManager.default.removeItem(at: runtime.pairing)
      }
      serial = ""
      connect()
    } catch { NSAlert(error: error).runModal() }
  }

  private func stop() {
    epoch += 1
    scan?.cancel()
    scan = nil
    input?.fileHandleForWriting.closeFile()
    input = nil
    for p in [viewer, worker, host] { if let p, p.isRunning { p.terminate() } }
    host = nil
    worker = nil
    viewer = nil
  }
  func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
    if transaction {
      showPanel()
      return .terminateCancel
    }
    return .terminateNow
  }
  func applicationWillTerminate(_ n: Notification) {
    sender.stop()
    receiver.stop()
    stop()
  }

  @objc private func connect() {
    stop()
    showPanel()
    begin()
  }

  private func failed(_ message: String) {
    stop()
    screen("Connection paused", message, "Try Again") { [weak self] in self?.connect() }
    showPanel()
  }

  private func begin() {
    let rt = runtime!
    serial = (try? String(contentsOf: rt.pairing, encoding: .utf8)) ?? ""
    if serial.isEmpty { showPanel() }
    if !serial.isEmpty && FileManager.default.fileExists(atPath: rt.radio.path)
      && preferUSB.state != .on
    {
      attach(serial, pairedRadio: true)
      return
    }
    if rt.adb == nil {
      showPanel()
      screen(
        "Set up USB",
        "Dash uses Google’s Android Platform Tools. Download the USB helper for this Mac and accept Google’s SDK terms.",
        "Review Terms…"
      ) { [weak self] in self?.tools() }
      return
    }
    watch()
  }

  @objc private func compatibility() {
    stop()
    showPanel()
    screen(
      "USB Compatibility",
      "Google’s optional Platform Tools enable mirror over USB, Bluetooth pairing and first-time installation.",
      "Review Terms…"
    ) { [weak self] in self?.tools() }
  }

  private func tools() {
    NSWorkspace.shared.open(URL(string: "https://developer.android.com/studio/terms")!)
    screen(
      "Android Platform Tools",
      "After reviewing Google’s SDK terms in your browser, accept them to download the verified USB helper.",
      "Accept & Download"
    ) { [weak self] in
      guard let self else { return }
      self.screen("Setting up USB", "Downloading and checking Android Platform Tools…")
      self.retry.isEnabled = false
      self.compat.isEnabled = false
      self.forget.isEnabled = false
      let rt = self.runtime!
      self.scan = Task { [self] in
        defer { self.retry.isEnabled = true }
        do {
          try await Task.detached { try rt.downloadTools() }.value
          if !Task.isCancelled { self.watch() }
        } catch { if !Task.isCancelled { self.failed(error.localizedDescription) } }
      }
    }
  }

  private func watch() {
    let rt = runtime!
    screen(
      "Connect Car Thing",
      "Plug in your Car Thing with a USB data cable. Leave the buttons free and wait for the Dash grid."
    )
    scan = Task { [self] in
      do {
        while !Task.isCancelled {
          let candidate = try await Task.detached { try rt.discover() }.value
          if Task.isCancelled { return }
          if candidate.isEmpty {
            try await Task.sleep(for: .seconds(2))
            continue
          }
          if !serial.isEmpty && candidate != serial {
            failed(
              "A different Car Thing is paired. Use Forget Car Thing in the menu bar before switching."
            )
          } else if serial.isEmpty {
            screen(
              "Trust this Car Thing?",
              "USB ending in \(candidate.suffix(4)) · Share live agent activity and enable Mac and playback controls on this device.",
              "Trust & Connect"
            ) { [weak self] in self?.attach(candidate) }
            showPanel()
          } else {
            attach(candidate)
          }
          return
        }
      } catch { if !Task.isCancelled { failed(error.localizedDescription) } }
    }
  }

  private func attach(_ id: String, pairedRadio: Bool = false) {
    let rt = runtime!
    let first = serial.isEmpty
    screen(
      "Checking Dash",
      pairedRadio
        ? "Looking for your paired Car Thing…"
        : "Verifying the installed apps without changing your Car Thing…")
    scan = Task { [self] in
      do {
        if !pairedRadio {
          if first && !rt.usesDirectUSB {
            let fresh = try await Task.detached { try rt.standaloneAvailable(id) }.value
            if Task.isCancelled { return }
            if fresh {
              offerInstall(id)
              return
            }
          }
          try await Task.detached { try rt.verify(id) }.value
        }
        if Task.isCancelled { return }
        if first { try Data(id.utf8).write(to: rt.pairing, options: .atomic) }
        serial = id
        let p = rt.task("dash-host")
        let run = epoch
        p.terminationHandler = { [weak self] _ in
          DispatchQueue.main.async {
            guard let self, self.epoch == run else { return }
            self.failed(
              "The local Blood host stopped. Quit any previous Dash bridge on port 8174, then try again."
            )
          }
        }
        try p.run()
        host = p
        try await Task.sleep(for: .milliseconds(400))
        if !Task.isCancelled && p.isRunning { try startWorker() }
      } catch {
        if !Task.isCancelled {
          if rt.usesDirectUSB && !pairedRadio {
            screen(
              "Check USB",
              "If Dash is already running, reconnect the cable. For a first installation or an incompatible USB interface, use USB Compatibility.",
              "USB Compatibility…"
            ) { [weak self] in self?.compatibility() }
            showPanel()
          } else {
            failed(error.localizedDescription)
          }
        }
      }
    }
  }

  private func startWorker() throws {
    let p = runtime.task("dash-session", ["--menu"], serial: serial)
    let control = Pipe()
    let output = Pipe()
    p.standardInput = control
    p.standardOutput = output
    try p.run()
    worker = p
    input = control
    let run = epoch
    screen("Starting bridge", "Looking for your Car Thing…")
    scan = Task { [self] in
      do {
        for try await line in output.fileHandleForReading.bytes.lines {
          if Task.isCancelled || epoch != run { return }
          switch line {
          case "DASH\towned\tUSB":
            screen(
              "Connected via USB",
              "Dash is in your menu bar. Press preset 1 for Agents and turn the dial to switch sessions.",
              "Done"
            ) { [weak self] in self?.panel.orderOut(nil) }
          case "DASH\towned\toffline":
            screen(
              "Waiting for Car Thing",
              "Reconnect your paired Car Thing. Dash will resume automatically.")
          case "DASH\towned\tBluetooth":
            screen(
              "Connected via Bluetooth", "Press preset 1 for Agents. Use USB to open Mirror.",
              "Done"
            ) { [weak self] in self?.panel.orderOut(nil) }
          default: break
          }
        }
      } catch {}
      if !Task.isCancelled && epoch == run {
        failed("Dash lost its USB helper. Reconnect your device and try again.")
      }
    }
  }
}

extension Dash {
  private func rtFile(_ name: String) -> URL { runtime.home.appendingPathComponent(name) }

  @discardableResult private func alert(
    _ caption: String, _ message: String, _ buttons: [String] = ["OK"]
  ) -> Int {
    let a = NSAlert()
    a.messageText = caption
    a.informativeText = message
    for title in buttons { a.addButton(withTitle: title) }
    NSApp.activate(ignoringOtherApps: true)
    return a.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
  }

  private func startLink(_ sending: Bool) {
    let link = sending ? sender : receiver
    let item = sending ? send : receive
    let verb = sending ? "Stop Sharing" : "Unlink Mac"
    item.title = verb
    do {
      try link.start(runtime, sending: sending) { state in item.title = "\(verb) · \(state)" }
    } catch {
      item.title = sending ? "Share Local Agents…" : "Link Another Mac…"
      _ = alert("Cannot start agent link", error.localizedDescription)
    }
  }

  @objc private func shareAgents() {
    if send.title.hasPrefix("Stop Sharing") {
      sender.stop(forget: true)
      send.title = "Share Local Agents…"
      return
    }
    let rt = runtime!
    send.isEnabled = false
    Task {
      defer { send.isEnabled = true }
      do {
        let data = try await Task.detached {
          try rt.output("dash-agents", ["local"])
        }.value
        guard
          let rows = try JSONSerialization.jsonObject(with: Data(data.utf8)) as? [[String: Any]],
          !rows.isEmpty
        else {
          alert(
            "No recent local agents",
            "Start a local Codex, Claude Code or OpenCode session and try again.")
          return
        }
        let chooser = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 360, height: 28))
        for (n, row) in rows.enumerated() {
          let name = row["title"] as? String ?? "Session"
          let provider = row["label"] as? String ?? "Agent"
          chooser.addItem(withTitle: "\(n+1). \(provider) · \(name)")
        }
        chooser.menu?.addItem(.separator())
        chooser.addItem(withTitle: "All recent local agents")
        chooser.selectItem(at: 0)
        let confirm = NSAlert()
        confirm.messageText = "Share agent activity?"
        confirm.informativeText =
          "Anyone on this local network with the link can see the selected project, branch, activity and usage while sharing is on. Prompts and controls stay here. Transfer the file privately, then delete it."
        confirm.accessoryView = chooser
        confirm.addButton(withTitle: "Save Private Link…")
        confirm.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard confirm.runModal() == .alertFirstButtonReturn else { return }
        let n = chooser.indexOfSelectedItem
        if n == chooser.numberOfItems - 1 {
          exportContact(nil)
        } else if rows.indices.contains(n), let id = rows[n]["id"] as? String {
          exportContact(id)
        }
      } catch { NSAlert(error: error).runModal() }
    }
  }

  private func exportContact(_ scope: String?) {
    let chooser = NSSavePanel()
    chooser.nameFieldStringValue = "Dash.dashlink"
    guard chooser.runModal() == .OK, let url = chooser.url else { return }
    do {
      let data = try JSONEncoder().encode(Contact(only: scope))
      try data.write(to: rtFile("share.json"), options: .atomic)
      try data.write(to: url, options: .atomic)
      startLink(true)
    } catch { NSAlert(error: error).runModal() }
  }

  @objc private func linkMac() {
    if receive.title.hasPrefix("Unlink Mac") {
      receiver.stop(forget: true)
      receive.title = "Link Another Mac…"
      return
    }
    let panel = NSOpenPanel()
    panel.message = "Select the private .dashlink file you created on your other Mac."
    guard panel.runModal() == .OK, let url = panel.url else { return }
    do {
      let contact = try Contact.load(url)
      guard
        alert(
          "Link to \(contact.host)?",
          "Dash will display read-only agent cards from this Mac on your dial. You can unlink at any time.",
          ["Link Mac", "Cancel"]) == 0
      else { return }
      try JSONEncoder().encode(contact).write(to: rtFile("peer.json"), options: .atomic)
      startLink(false)
    } catch { NSAlert(error: error).runModal() }
  }

  @objc private func checkBackup() {
    let chooser = NSOpenPanel()
    chooser.canChooseFiles = false
    chooser.canChooseDirectories = true
    chooser.message = "Choose your full firmware backup folder containing SHA256SUMS."
    guard chooser.runModal() == .OK, let url = chooser.url else { return }
    verifyBackup.title = "Checking backup…"
    verifyBackup.isEnabled = false
    let rt = runtime!
    Task {
      defer {
        verifyBackup.title = "Verify Firmware Backup…"
        verifyBackup.isEnabled = true
      }
      do {
        let text = try await Task.detached { try rt.output("dash-verify", ["--backup", url.path]) }
          .value
        _ = alert(
          "Integrity check passed", text + " Verify the physical unit separately before recovery.")
      } catch {
        _ = alert(
          "Backup could not be verified",
          "Keep your original copy. Check that all files are present and match their checksums.")
      }
    }
  }

  @objc private func heardTrack(_ event: Notification) {
    guard isConnected, worker?.isRunning == true, let data = event.userInfo,
      data["Player State"] as? String == "Playing", let uri = data["Track ID"] as? String,
      let title = data["Name"] as? String,
      let entry = SpotifyLibrary.Entry(uri, title, data["Artist"] as? String ?? "") else { return }
    _ = try? SpotifyLibrary.update(runtime.home) { $0.heard(entry) }
  }

  @objc private func addFavorite() {
    let a = NSAlert()
    a.messageText = "Add Spotify Favorite"
    a.informativeText = "Paste a Spotify track, album or playlist link. Turn the dial in Spotify’s library to find it."
    let link = NSTextField(frame: NSRect(x: 0, y: 34, width: 340, height: 24))
    link.placeholderString = "https://open.spotify.com/…"
    let title = NSTextField(frame: NSRect(x: 0, y: 0, width: 340, height: 24))
    title.placeholderString = "Name on Car Thing"
    let box = NSView(frame: NSRect(x: 0, y: 0, width: 340, height: 58))
    box.addSubview(link)
    box.addSubview(title)
    link.nextKeyView = title
    a.accessoryView = box
    a.window.initialFirstResponder = link
    a.addButton(withTitle: "Add Favorite")
    a.addButton(withTitle: "Cancel")
    NSApp.activate(ignoringOtherApps: true)
    guard a.runModal() == .alertFirstButtonReturn else { return }
    guard let entry = SpotifyLibrary.Entry(link.stringValue, title.stringValue, "Spotify") else {
      _ = alert("Check the link and name", "Use Copy Link in Spotify, then choose a short name.")
      return
    }
    do { _ = try SpotifyLibrary.update(runtime.home) { try $0.pin(entry) } }
    catch SpotifyLibrary.Issue.full {
      _ = alert("Favorites is full", "Hold the dial on a favorite to remove it.")
    } catch { _ = alert("Couldn’t save favorite", "Check the Dash folder in Application Support.") }
  }

  @objc private func toggleUSB() {
    UserDefaults.standard.set(preferUSB.state != .on, forKey: "USBOnly")
    preferUSB.state = preferUSB.state == .on ? .off : .on
    connect()
  }

  @objc private func pairRadio() {
    let index = alert(
      "Set up Bluetooth",
      "Import a pairing from this Mac’s existing Dash checkout, or pair over USB. A new pairing replaces the previous Bluetooth key on the device and restarts its display. Other Macs keep USB access.",
      ["Import Pairing…", "New Pairing…", "Cancel"])
    if index == 0 {
      let chooser = NSOpenPanel()
      chooser.showsHiddenFiles = true
      chooser.message = "Select .local/radio.json from your existing paired checkout."
      guard chooser.runModal() == .OK, let url = chooser.url else { return }
      do {
        try runtime.importPairing(url, for: serial)
        UserDefaults.standard.set(false, forKey: "USBOnly")
        preferUSB.state = .off
        connect()
      } catch { NSAlert(error: error).runModal() }
    } else if index == 1 {
      if runtime.usesDirectUSB {
        compatibility()
        return
      }
      guard
        alert(
          "Replace Bluetooth pairing?",
          "Keep this Car Thing connected by USB until complete. This will disconnect previous Bluetooth clients.",
          ["Pair This Mac", "Cancel"]) == 0
      else { return }
      let id = serial
      let rt = runtime!
      maintain("Pairing Bluetooth") {
        try rt.pairBluetooth(id)
      } done: { [self] in
        UserDefaults.standard.set(false, forKey: "USBOnly")
        self.preferUSB.state = .off
        self.begin()
      }
    }
  }

  private func maintain(
    _ heading: String, operation: @escaping @Sendable () throws -> Void, done: @escaping () -> Void
  ) {
    stop()
    transaction = true
    showPanel()
    screen(
      heading, "Leave the data cable connected and keep your Mac awake until verification finishes."
    )
    Task {
      do {
        try await Task.detached { try operation() }.value
        transaction = false
        done()
      } catch {
        transaction = false
        failed(error.localizedDescription)
      }
    }
  }

  private func offerInstall(_ id: String) {
    screen(
      "Install Dash?",
      "This Car Thing is running compatible firmware. Review installation and backup details before continuing.",
      "Review Installation…"
    ) { [weak self] in
      guard let self else { return }
      guard
        alert(
          "Install standalone Dash?",
          "Keep your original full firmware backup. Dash will verify an additional 516 MiB system snapshot on this Mac before adding a startup file. An interrupted system write could affect boot. Keep USB connected throughout.",
          ["Install Dash", "Cancel"]) == 0
      else { return }
      let rt = runtime!
      maintain("Backing up and installing") {
        try rt.installStandalone(id)
      } done: { [self] in
        self.screen(
          "Dash installed",
          "Unplug and reconnect with no buttons held. Once Dash appears, connect to pair this Mac.",
          "Connect"
        ) { [weak self] in self?.connect() }
      }
    }
    showPanel()
  }
}
