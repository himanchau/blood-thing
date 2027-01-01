// Live Picture in Picture, including YouTube in a browser. The Mac player
// owns its stream and audio. Only a single window's BGRA pixels leave here.
import AppKit
import ScreenCaptureKit

private func report(_ status: String) {
  try? FileHandle.standardError.write(contentsOf: Data((status + "\n").utf8))
}

private func finish(_ status: String) -> Never {
  report(status)
  exit(status == "ERROR" ? 1 : 0)
}

private enum Source {
  // Never infer a video window from a foreground app or a YouTube page title.
  // Ordinary browser windows can change tabs while a stream is running.
  static func isPiP(bundle: String, title: String?, layer: Int) -> Bool {
    guard layer > 0 else { return false }
    if bundle == "com.apple.PIPAgent" { return true }
    guard YouTubeControl.browsers.contains(bundle), let title else { return false }
    switch title.lowercased() {
    case "picture in picture", "picture-in-picture", "picture-in-picture window":
      return true
    default: return false
    }
  }

  // Status codes contain no player metadata or window titles. All fallback
  // cases still open the system picker for a one-window grant.
  static func fallback(capture: Bool, bundle: String?, accessibility: Bool) -> String {
    guard capture else { return "NEED_CAPTURE" }
    guard let bundle else { return "NO_PLAYER" }
    if ChromePiP.supports(bundle) && !accessibility { return "NEED_AX" }
    return "NO_PIP"
  }

  static func automatic(_ player: YouTubeControl, allowOpen: Bool = true) async -> SCWindow? {
    // Do not request global Screen Recording permission. If permission
    // isn't already available, the system picker grants window-only access.
    guard CGPreflightScreenCaptureAccess(),
      let content = try? await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
    else { return nil }
    let candidates = content.windows.filter { window in
      guard let app = window.owningApplication,
        window.isOnScreen, window.frame.width >= 120, window.frame.height >= 68 else { return false }
      return isPiP(bundle: app.bundleIdentifier, title: window.title, layer: window.windowLayer)
    }
    if candidates.isEmpty && allowOpen && !Task.isCancelled, await ChromePiP.open(player) {
      for _ in 0..<10 {
        try? await Task.sleep(for: .milliseconds(80))
        guard !Task.isCancelled else { return nil }
        if let window = await automatic(player, allowOpen: false) {
          guard let fresh = await YouTubeControl.current(), player.sameItem(as: fresh) else { return nil }
          return window
        }
      }
      return nil
    }
    guard candidates.count == 1, let window = candidates.first, let owner = window.owningApplication,
      player.matches(pid: owner.processID, bundle: owner.bundleIdentifier,
        windowTitle: window.title, pictureInPicture: true)
    else { return nil }
    return window
  }
}

// A slow encoder must never accumulate a queue of old frames. One writer
// owns stdout. Replace the waiting sample on each callback, keeping only
// the newest picture while the encoder or paired link is backpressured.
private final class Frames: NSObject, SCStreamOutput, SCStreamDelegate {
  let width, height, fps: Int
  let samples = DispatchQueue(label: "Dash.PiP.frames")
  private let output = DispatchQueue(label: "Dash.PiP.writer")
  private let lock = NSLock()
  private var pending: CVPixelBuffer?
  private var writing = false
  private var ready = false
  private var suspended: DispatchWorkItem?

  init(wireless: Bool) {
    width = wireless ? 384 : 640
    height = wireless ? 216 : 360
    fps = wireless ? 20 : 24
  }

  var config: SCStreamConfiguration {
    let c = SCStreamConfiguration()
    c.streamName = "Dash PiP"
    c.width = width
    c.height = height
    c.minimumFrameInterval = CMTime(value: 1, timescale: Int32(fps))
    c.queueDepth = 3
    c.pixelFormat = kCVPixelFormatType_32BGRA
    c.preservesAspectRatio = true
    c.scalesToFit = true
    c.ignoreShadowsSingleWindow = true
    c.includeChildWindows = false
    c.showsCursor = false
    c.capturesAudio = false
    c.captureMicrophone = false
    c.backgroundColor = CGColor.black
    return c
  }

  func stream(_ stream: SCStream, didStopWithError error: Error) {
    finish("ENDED")
  }

  func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
    guard type == .screen, sample.isValid,
      let dict = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
        as? [[SCStreamFrameInfo: Any]],
      let value = dict.first?[.status] as? Int, let status = SCFrameStatus(rawValue: value)
    else { return }
    // A live window can suspend briefly while being resized. A closed
    // one can remain suspended forever without invoking the stop delegate.
    if status == .suspended {
      if suspended == nil {
        let deadline = DispatchWorkItem { finish("ENDED") }
        suspended = deadline
        samples.asyncAfter(deadline: .now() + 1, execute: deadline)
      }
      return
    }
    suspended?.cancel()
    suspended = nil
    switch status {
    case .complete, .started: break
    case .idle, .suspended: return
    case .blank, .stopped: finish("ENDED")
    @unknown default: return
    }
    guard let image = sample.imageBuffer else { return }
    lock.lock()
    pending = image
    let start = !writing
    writing = true
    lock.unlock()
    if start { output.async { self.drain() } }
  }

  private func take() -> CVPixelBuffer? {
    lock.lock()
    defer { lock.unlock() }
    let image = pending
    pending = nil
    if image == nil { writing = false }
    return image
  }

  private func drain() {
    while let image = take() {
      autoreleasepool {
        guard let data = pixels(image) else { finish("ERROR") }
        if !ready {
          ready = true
          report("READY")
        }
        do { try FileHandle.standardOutput.write(contentsOf: data) }
        catch { finish("ENDED") }
      }
    }
  }

  func pixels(_ image: CVPixelBuffer) -> Data? {
    let stride = CVPixelBufferGetBytesPerRow(image)
    let row = width * 4
    guard CVPixelBufferGetWidth(image) == width, CVPixelBufferGetHeight(image) == height,
      CVPixelBufferGetPixelFormatType(image) == kCVPixelFormatType_32BGRA, stride >= row,
      CVPixelBufferLockBaseAddress(image, .readOnly) == kCVReturnSuccess else { return nil }
    defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    guard let source = CVPixelBufferGetBaseAddress(image) else { return nil }
    if stride == row { return Data(bytes: source, count: row * height) }
    var data = Data(count: row * height)
    data.withUnsafeMutableBytes { raw in
      guard let dest = raw.baseAddress else { return }
      for y in 0..<height { memcpy(dest + y * row, source + y * stride, row) }
    }
    return data
  }
}

// Accumulate adjacent detents while a control request is waiting. Never
// move a scrub across a pause/resume, and bound queued input on slow Macs.
private struct Controls {
  enum Action: Equatable { case toggle, seek(Int) }
  private var pending = [Action]()

  mutating func add(_ input: String) -> Bool {
    if input == "toggle" {
      guard pending.count < 6 else { return false }
      pending.append(.toggle)
      return true
    }
    guard input.hasPrefix("seek "), let seconds = Int(input.dropFirst(5)),
      (-30...30).contains(seconds), seconds != 0, seconds % 5 == 0 else { return false }
    var sum = seconds
    if case .seek(let previous) = pending.last {
      pending.removeLast()
      sum = max(-30, min(30, previous + seconds))
    }
    guard pending.count < 6 else { return false }
    if sum != 0 { pending.append(.seek(sum)) }
    return true
  }

  mutating func take() -> Action? {
    pending.isEmpty ? nil : pending.removeFirst()
  }
}

@MainActor
private final class PiP: NSObject, SCContentSharingPickerObserver {
  private let frames: Frames
  private var stream: SCStream?
  private var controls: YouTubeControl?
  private var commands = Controls()
  private var acting = false
  private var picking = false

  init(wireless: Bool) { frames = Frames(wireless: wireless) }

  func start() async {
    let capture = CGPreflightScreenCaptureAccess()
    let player = capture ? await YouTubeControl.current() : nil
    if let player, let window = await Source.automatic(player) {
      controls = player
      await begin(SCContentFilter(desktopIndependentWindow: window))
      return
    }
    picking = true
    report(Source.fallback(capture: capture, bundle: player?.bundle,
      accessibility: capture && player != nil && AXIsProcessTrusted()))
    let picker = SCContentSharingPicker.shared
    var config = SCContentSharingPickerConfiguration()
    config.allowedPickerModes = .singleWindow
    config.allowsChangingSelectedContent = false
    picker.defaultConfiguration = config
    picker.maximumStreamCount = 1
    picker.add(self)
    picker.isActive = true
    picker.present(using: .window)
  }

  nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
    finish("CANCEL")
  }

  nonisolated func contentSharingPickerStartDidFailWithError(_ error: Error) {
    finish("ERROR")
  }

  nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker,
      didUpdateWith filter: SCContentFilter, for stream: SCStream?) {
    Task { @MainActor in
      guard self.picking, self.stream == nil, stream == nil, filter.style == .window
      else { finish("ERROR") }
      self.picking = false
      if #available(macOS 15.2, *) {
        guard filter.includedWindows.count == 1, let window = filter.includedWindows.first,
          let owner = window.owningApplication else { finish("ERROR") }
        if YouTubeControl.browsers.contains(owner.bundleIdentifier), window.windowLayer <= 0 {
          finish("ERROR")
        }
        let pip = Source.isPiP(bundle: owner.bundleIdentifier, title: window.title, layer: window.windowLayer)
        if let player = await YouTubeControl.current(),
          player.matches(pid: owner.processID, bundle: owner.bundleIdentifier,
                         windowTitle: window.title, pictureInPicture: pip) {
          self.controls = player
        }
      }
      await self.begin(filter)
    }
  }

  private func begin(_ filter: SCContentFilter) async {
    guard filter.style == .window, stream == nil else { finish("ERROR") }
    let capture = SCStream(filter: filter, configuration: frames.config, delegate: frames)
    stream = capture
    do {
      try capture.addStreamOutput(frames, type: .screen, sampleHandlerQueue: frames.samples)
      try await capture.startCapture()
    } catch { finish("ERROR") }
  }

  func command(_ input: String) async {
    guard let controls, commands.add(input) else { report("CONTROL"); return }
    guard !acting else { return }
    acting = true
    defer { acting = false }
    while let action = commands.take() {
      let accepted: Bool
      switch action {
      case .toggle: accepted = await controls.perform("toggle")
      case .seek(let amount): accepted = await controls.perform("seek", seconds: amount)
      }
      if !accepted {
        commands = Controls()
        report("CONTROL")
        return
      }
    }
  }
}

@main
private enum DashPiP {
  private static func check() {
    precondition(Source.isPiP(bundle: "com.google.Chrome", title: "Picture in Picture", layer: 3))
    precondition(!Source.isPiP(bundle: "com.google.Chrome", title: "Picture in Picture", layer: 0))
    precondition(!Source.isPiP(bundle: "com.google.Chrome", title: "A video - YouTube", layer: 3))
    precondition(!Source.isPiP(bundle: "other", title: "Picture in Picture", layer: 3))
    let chrome = "com.google.Chrome"
    precondition(Source.fallback(capture: false, bundle: nil, accessibility: false) == "NEED_CAPTURE")
    precondition(Source.fallback(capture: true, bundle: nil, accessibility: false) == "NO_PLAYER")
    precondition(Source.fallback(capture: true, bundle: chrome, accessibility: false) == "NEED_AX")
    precondition(Source.fallback(capture: true, bundle: chrome, accessibility: true) == "NO_PIP")
    precondition(Source.fallback(capture: true, bundle: "com.apple.Safari", accessibility: false) == "NO_PIP")
    precondition(ChromePiP.mediaButton("Control your music, videos, and more"))
    precondition(ChromePiP.mediaButton("Control your music, videos and more"))
    precondition(ChromePiP.mediaButton("Global Media Controls"))
    precondition(!ChromePiP.mediaButton("Click on Media Controls"))
    var card = ChromePiP.Card(labels: ["youtube.com", "Title"], enter: [1])
    precondition(card.target(" Title ") == 1)
    precondition(card.target("Some other video") == nil)
    card.labels[0] = "youtube.com.example.org"
    precondition(card.target("Title") == nil)
    card.labels[0] = "www.youtube.com"
    card.enter.append(2)
    precondition(card.target("Title") == nil)
    precondition(!ChromePiP.supports("other"))
    var commands = Controls()
    precondition(!commands.add("seek 999") && !commands.add("seek 4"))
    for _ in 0..<10 { precondition(commands.add("seek 5")) }
    precondition(commands.add("toggle") && commands.add("seek -5") && commands.add("seek 5"))
    precondition(commands.take() == .seek(30) && commands.take() == .toggle && commands.take() == nil)
    for wireless in [false, true] {
      let frames = Frames(wireless: wireless)
      var image: CVPixelBuffer?
      let attrs = [kCVPixelBufferBytesPerRowAlignmentKey: 1024] as CFDictionary
      guard CVPixelBufferCreate(nil, frames.width, frames.height, kCVPixelFormatType_32BGRA,
        attrs, &image) == kCVReturnSuccess, let image,
        let data = frames.pixels(image), data.count == frames.width * frames.height * 4
      else { exit(1) }
    }
    print("OK")
  }

  @MainActor
  static func main() {
    let args = CommandLine.arguments
    guard args.count == 2 else { exit(2) }
    if args[1] == "check" { check(); return }
    guard args[1] == "USB" || args[1] == "Bluetooth", readLine() == "active" else { exit(2) }
    signal(SIGPIPE, SIG_IGN)
    let parent = getppid()
    ProcessInfo.processInfo.processName = "Dash PiP"
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let pip = PiP(wireless: args[1] == "Bluetooth")
    Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in
      if parent <= 1 || parent != getppid() { finish("ENDED") }
    }
    DispatchQueue.global().async {
      while let command = readLine(), command != "stop" {
        Task { @MainActor in await pip.command(command) }
      }
      finish("ENDED")
    }
    Task { await pip.start() }
    app.run()
  }
}
