import AppKit

// media-control addresses the system player. Pin the player and item at
// selection time, then check both again immediately before each command.
struct YouTubeControl: Sendable {
  private struct Command: Decodable, Sendable {
    // Some media players omit optional fields on commands. Unknown or
    // incomplete entries must not disable capture or authorize an action.
    let id: Int?
    let enabled: Bool?
  }

  private struct Metadata: Decodable, Sendable {
    let processIdentifier: Int32
    let bundleIdentifier: String
    let parentApplicationBundleIdentifier: String?
    let mediaType: String?
    let title: String
    let artist: String?
    let contentItemIdentifier: String?
    let playing: Bool?
    let elapsedTimeNowMicros: Int64?
    let durationMicros: Int64?
    let supportedCommands: [Command]?
  }

  private let info: Metadata
  var pid: Int32 { info.processIdentifier }
  var bundle: String { info.bundleIdentifier }
  var title: String { info.title }

  private static let video = "kMRMediaRemoteNowPlayingInfoTypeVideo"
  static let browsers: Set<String> = [
    "com.apple.Safari", "com.apple.SafariTechnologyPreview", "com.google.Chrome",
    "com.google.Chrome.beta", "com.google.Chrome.canary", "com.microsoft.edgemac",
    "org.mozilla.firefox", "com.brave.Browser", "com.vivaldi.Vivaldi", "company.thebrowser.Browser",
    "com.openai.atlas", "com.operasoftware.Opera", "org.chromium.Chromium"
  ]

  init?(data: Data) {
    guard data.count <= 65536, let value = try? JSONDecoder().decode(Metadata.self, from: data),
      value.processIdentifier > 0, !value.bundleIdentifier.isEmpty,
      !value.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
      value.mediaType == Self.video ||
        (Self.browsers.contains(value.bundleIdentifier) &&
          (value.mediaType == "kMRMediaRemoteNowPlayingInfoTypeAudio" || value.mediaType == nil))
    else { return nil }
    info = value
  }

  func matches(pid owner: Int32, bundle app: String, windowTitle: String? = nil,
               pictureInPicture: Bool = false) -> Bool {
    guard owner > 0 else { return false }
    // Chromium can classify a video as audio. Accept that only for a
    // confirmed PiP window owned by the exact browser process.
    if info.mediaType != Self.video {
      return pictureInPicture && owner == pid && bundle == app
    }
    if owner == pid && bundle == app { return true }
    // Safari's media client can be its separate GPU process.
    let source = info.parentApplicationBundleIdentifier ?? bundle
    guard Self.browsers.contains(source) else { return false }
    // PIPAgent hosts windows on behalf of unrelated apps. A generic
    // "Picture in Picture" window cannot identify the playing item.
    if app == "com.apple.PIPAgent" {
      guard pictureInPicture, let windowTitle, windowTitle == title else { return false }
      return !["picture in picture", "picture-in-picture", "picture-in-picture window"]
        .contains(windowTitle.lowercased())
    }
    guard bundle == "com.apple.WebKit.GPU", app == source else { return false }
    let candidates = NSRunningApplication.runningApplications(withBundleIdentifier: app)
    return candidates.count == 1 && candidates[0].processIdentifier == owner
  }

  static func current() async -> Self? {
    guard let data = await run(["get", "--now", "--no-artwork", "--micros"]) else { return nil }
    return Self(data: data)
  }

  func perform(_ command: String, seconds: Int = 0) async -> Bool {
    guard !Task.isCancelled, let fresh = await Self.current(),
      let args = arguments(command, seconds: seconds, fresh: fresh), !Task.isCancelled
    else { return false }
    return await Self.run(args) != nil
  }

  func sameItem(as fresh: Self) -> Bool {
    let now = fresh.info
    return pid == fresh.pid && bundle == fresh.bundle && title == fresh.title &&
      info.parentApplicationBundleIdentifier == now.parentApplicationBundleIdentifier &&
      info.mediaType == now.mediaType && info.artist == now.artist &&
      info.contentItemIdentifier == now.contentItemIdentifier
  }

  func arguments(_ command: String, seconds: Int, fresh: Self) -> [String]? {
    guard sameItem(as: fresh) else { return nil }
    let now = fresh.info
    func supports(_ id: Int) -> Bool {
      now.supportedCommands?.contains { $0.id == id && $0.enabled == true } == true
    }
    switch command {
    case "toggle" where seconds == 0:
      if supports(2) { return ["toggle-play-pause"] }
      guard let playing = now.playing, supports(playing ? 1 : 0) else { return nil }
      return [playing ? "pause" : "play"]
    case "seek" where seconds != 0 && (-500...500).contains(seconds) && seconds % 5 == 0:
      guard supports(24), let duration = now.durationMicros, duration > 0,
        let position = now.elapsedTimeNowMicros, position >= 0 else { return nil }
      let (next, overflow) = position.addingReportingOverflow(Int64(seconds) * 1_000_000)
      guard !overflow else { return nil }
      return ["seek", "--micros", String(max(0, min(duration, next)))]
    default: return nil
    }
  }

  // Run outside the frame queue. The helper's stdin belongs to the bridge.
  private static func run(_ arguments: [String]) async -> Data? {
    guard let path = ProcessInfo.processInfo.environment["DASH_MEDIA_CONTROL"],
      path.hasPrefix("/") else { return nil }
    return await withCheckedContinuation { continuation in
      DispatchQueue.global(qos: .userInitiated).async {
        let process = Process()
        let output = Pipe()
        process.executableURL = URL(fileURLWithPath: path)
        process.arguments = arguments
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        let timeout = DispatchWorkItem { if process.isRunning { process.terminate() } }
        var result: Data?
        defer {
          timeout.cancel()
          continuation.resume(returning: result)
        }
        do {
          try process.run()
          DispatchQueue.global().asyncAfter(deadline: .now() + 2, execute: timeout)
          var bytes = Data()
          while let block = try output.fileHandleForReading.read(upToCount: 8192), !block.isEmpty {
            guard bytes.count + block.count <= 65536 else {
              if process.isRunning { process.terminate() }
              return
            }
            bytes.append(block)
          }
          process.waitUntilExit()
          if process.terminationStatus == 0 { result = bytes }
        } catch {
          if process.isRunning { process.terminate() }
        }
      }
    }
  }
}
