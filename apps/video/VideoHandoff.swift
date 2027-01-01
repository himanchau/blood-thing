import AppKit
import ApplicationServices

// Resolve only on an explicit handoff. Never serialize a browser URL, tab
// title, playback identifier or other Now Playing metadata across the link.
struct VideoHandoff: Encodable, Equatable, Sendable {
  let id: String
  let position: Double
  let playing: Bool

  static func videoID(_ text: String) -> String? {
    guard text.utf8.count <= 4096, !text.contains("\\"),
      !text.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains),
      let url = URLComponents(string: text), url.scheme?.lowercased() == "https",
      url.user == nil, url.password == nil, url.port == nil,
      let host = url.host?.lowercased(), host == url.percentEncodedHost?.lowercased()
    else { return nil }
    let path = url.percentEncodedPath
    let id: String
    if host == "youtu.be" {
      id = String(path.dropFirst())
    } else if ["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"].contains(host) {
      if path == "/watch" {
        let keys = (url.queryItems ?? []).filter { $0.name == "v" }
        guard keys.count == 1, let value = keys[0].value else { return nil }
        id = value
      } else if let prefix = ["/shorts/", "/embed/", "/live/"].first(where: path.hasPrefix) {
        id = String(path.dropFirst(prefix.count))
      } else { return nil }
    } else { return nil }
    guard id.range(of: #"\A[A-Za-z0-9_-]{11}\z"#, options: .regularExpression) != nil else { return nil }
    return id
  }

  private struct Player: Decodable {
    let processIdentifier: Int32
    let bundleIdentifier: String
    let contentItemIdentifier: String?
    let title: String
    let artist: String?
    let elapsedTimeNowMicros: Int64?
    let elapsedTimeMicros: Int64?
    let durationMicros: Int64?
    let playing: Bool

    init?(_ data: Data) {
      guard data.count <= 65536, let item = try? JSONDecoder().decode(Self.self, from: data),
        item.processIdentifier > 0, !item.bundleIdentifier.isEmpty, !item.title.isEmpty,
        item.title.utf8.count <= 4096 else { return nil }
      self = item
    }

    func snapshot(_ id: String) -> VideoHandoff? {
      guard let elapsed = elapsedTimeNowMicros ?? elapsedTimeMicros, elapsed >= 0 else { return nil }
      let duration = durationMicros ?? 0
      let bounded = duration > 0 ? min(elapsed, duration) : elapsed
      return VideoHandoff(id: id, position: Double(bounded) / 1_000_000, playing: playing)
    }
  }

  static func resolve(now: () -> Data?, chrome: (Int32, String, String) -> String?) -> VideoHandoff? {
    guard let data = now(), let item = Player(data) else { return nil }
    if let source = item.contentItemIdentifier, let id = videoID(source) {
      return item.snapshot(id)
    }
    guard ["com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.canary"].contains(item.bundleIdentifier),
      let url = chrome(item.processIdentifier, item.bundleIdentifier, item.title), let id = videoID(url),
      let next = now(), let fresh = Player(next),
      fresh.processIdentifier == item.processIdentifier, fresh.bundleIdentifier == item.bundleIdentifier,
      fresh.title == item.title, fresh.artist == item.artist,
      fresh.contentItemIdentifier == item.contentItemIdentifier else { return nil }
    return fresh.snapshot(id)
  }

  static func current() async -> Self? {
    await withCheckedContinuation { continuation in
      DispatchQueue.global(qos: .userInitiated).async {
        continuation.resume(returning: resolve(now: readPlayer, chrome: Chrome.youtubeTab))
      }
    }
  }

  private static func readPlayer() -> Data? {
    guard let path = ProcessInfo.processInfo.environment["DASH_MEDIA_CONTROL"], path.hasPrefix("/")
    else { return nil }
    let process = Process(), pipe = Pipe()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = ["get", "--no-artwork", "--now", "--micros"]
    process.standardInput = FileHandle.nullDevice
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    let timeout = DispatchWorkItem { if process.isRunning { process.terminate() } }
    defer {
      timeout.cancel()
      if process.isRunning { process.terminate() }
    }
    do {
      try process.run()
      DispatchQueue.global().asyncAfter(deadline: .now() + 1.5, execute: timeout)
      var data = Data()
      while let block = try pipe.fileHandleForReading.read(upToCount: 8192), !block.isEmpty {
        guard data.count + block.count <= 65536 else { return nil }
        data.append(block)
      }
      process.waitUntilExit()
      return process.terminationStatus == 0 ? data : nil
    } catch { return nil }
  }

  static func titleMatches(_ tab: String, _ media: String) -> Bool {
    func clean(_ text: String) -> String {
      text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }
    let name = clean(tab), expected = clean(media)
    guard !expected.isEmpty else { return false }
    if name == expected || name == expected + " - YouTube" { return true }
    // YouTube can prepend an unread notification count to its document title.
    guard name.hasPrefix("(") else { return false }
    let stripped = name.replacingOccurrences(of: #"^\([0-9]{1,5}\+?\) "#, with: "", options: .regularExpression)
    return stripped == expected + " - YouTube"
  }

  // Read-only Chrome dictionary queries targeted at the existing process.
  // No scripting source, window activation, page content, or permission prompt.
  struct Chrome {
    typealias D = NSAppleEventDescriptor
    let target: D
    let deadline = ProcessInfo.processInfo.systemUptime + 1.5

    static func youtubeTab(_ pid: Int32, _ bundle: String, _ title: String) -> String? {
      guard NSRunningApplication(processIdentifier: pid)?.bundleIdentifier == bundle else { return nil }
      let browser = Self(target: D(processIdentifier: pid))
      return find(title, get: browser.get)
    }

    private func get(_ object: D) -> D? {
      let cls = AEEventClass(kAECoreSuite), event = AEEventID(kAEGetData)
      guard ProcessInfo.processInfo.systemUptime < deadline, let address = target.aeDesc,
        AEDeterminePermissionToAutomateTarget(address, cls, event, false) == noErr
      else { return nil }
      let request = D(eventClass: cls, eventID: event, targetDescriptor: target,
                      returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
      request.setParam(object, forKeyword: AEKeyword(keyDirectObject))
      guard let reply = try? request.sendEvent(options: [.waitForReply, .neverInteract, .dontRecord], timeout: 0.4),
        (reply.paramDescriptor(forKeyword: AEKeyword(keyErrorNumber))?.int32Value ?? 0) == 0
      else { return nil }
      return reply.paramDescriptor(forKeyword: AEKeyword(keyDirectObject))
    }

    private static func spec(_ type: String, _ container: D, property: String? = nil, index: Int? = nil) -> D? {
      func code(_ s: String) -> OSType { s.utf8.reduce(0) { $0 << 8 | OSType($1) } }
      let result = D.record()
      result.setDescriptor(D(typeCode: code(type)), forKeyword: AEKeyword(keyAEDesiredClass))
      result.setDescriptor(container, forKeyword: AEKeyword(keyAEContainer))
      let form = property == nil ? formAbsolutePosition : formPropertyID
      result.setDescriptor(D(enumCode: OSType(form)), forKeyword: AEKeyword(keyAEKeyForm))
      let key: D
      if let property { key = D(typeCode: code(property)) }
      else if let index { key = D(int32: Int32(index)) }
      else {
        var ordinal = OSType(kAEAll)
        guard let all = D(descriptorType: DescType(typeAbsoluteOrdinal), bytes: &ordinal, length: 4)
        else { return nil }
        key = all
      }
      result.setDescriptor(key, forKeyword: AEKeyword(keyAEKeyData))
      return result.coerce(toDescriptorType: DescType(typeObjectSpecifier))
    }

    static func find(_ title: String, get: (D) -> D?) -> String? {
      func field(_ name: String, _ object: D) -> D? {
        spec("prop", object, property: name).flatMap(get)
      }
      guard let specifier = spec("cwin", D.null()), let windows = get(specifier),
        windows.descriptorType == typeAEList, (1...32).contains(windows.numberOfItems)
      else { return nil }
      var match: D?
      for i in 1...windows.numberOfItems {
        guard let window = windows.atIndex(i), window.descriptorType == typeObjectSpecifier,
          let mode = field("mode", window)?.stringValue else { return nil }
        guard mode == "normal" else { continue }
        guard let tabs = spec("CrTb", window), let titles = field("pnam", tabs),
          titles.descriptorType == typeAEList, titles.numberOfItems <= 2048 else { return nil }
        for j in 0..<titles.numberOfItems {
          guard let name = titles.atIndex(j + 1)?.stringValue else { return nil }
          if !titleMatches(name, title) { continue }
          guard match == nil, let tab = spec("CrTb", window, index: j + 1),
            let stable = get(tab), stable.descriptorType == typeObjectSpecifier else { return nil }
          match = stable
        }
      }
      // Check both sides of the URL read in case the tab navigated.
      guard let tab = match, let before = field("pnam", tab)?.stringValue, titleMatches(before, title),
        field("ldng", tab)?.booleanValue == false, let url = field("URL ", tab)?.stringValue,
        field("pnam", tab)?.stringValue == before, field("ldng", tab)?.booleanValue == false
      else { return nil }
      return url
    }
  }
}

#if HANDOFF_TOOL
@main
enum HandoffTool {
  static func main() async {
    guard CommandLine.arguments.count == 1, let item = await VideoHandoff.current(),
      let data = try? JSONEncoder().encode(item) else { exit(1) }
    FileHandle.standardOutput.write(data + Data([10]))
  }
}
#endif
