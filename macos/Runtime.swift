import CryptoKit
import Foundation

struct Failure: Error, LocalizedError {
  let text: String
  init(_ text: String) { self.text = text }
  var errorDescription: String? { text }
}

// The only persistent files are in the user's own Application Support.
// Helpers execute from the signed bundle, even if the checkout moves.
struct Runtime {
  let home: URL
  let bin: URL
  let resources: URL
  var tool: URL { home.appendingPathComponent("platform-tools/adb") }
  var pairing: URL { home.appendingPathComponent("paired-device") }
  static let digest = "df21339b9371fef9b19264404338dc686f59a88a1dce634b963da344909001d6"
  static let download = "https://dl.google.com/android/repository/platform-tools_r37.0.3-darwin.zip"

  init(bundle: Bundle = .main, directory: URL? = nil) throws {
    guard let executable = bundle.executableURL, let resources = bundle.resourceURL else {
      throw Failure("Move Dash.app to Applications and reopen it.")
    }
    bin = executable.deletingLastPathComponent()
    self.resources = resources
    home =
      try directory
      ?? FileManager.default.url(
        for: .applicationSupportDirectory,
        in: .userDomainMask, appropriateFor: nil, create: true
      ).appendingPathComponent("Dash")
    try FileManager.default.createDirectory(
      at: home, withIntermediateDirectories: true,
      attributes: [.posixPermissions: 0o700])
  }

  var adb: URL? {
    let paths = [
      tool.path, "/opt/homebrew/bin/adb", "/usr/local/bin/adb",
      NSHomeDirectory() + "/Library/Android/sdk/platform-tools/adb",
      bin.appendingPathComponent("dash-usb").path,
    ]
    return paths.first(where: { FileManager.default.isExecutableFile(atPath: $0) })
      .map { URL(fileURLWithPath: $0) }
  }

  func task(_ name: String, _ args: [String] = [], serial: String? = nil) -> Process {
    let p = Process()
    p.executableURL =
      name.hasPrefix("/") ? URL(fileURLWithPath: name) : bin.appendingPathComponent(name)
    p.arguments = args
    p.currentDirectoryURL = name == "dash-session" ? home : resources
    p.standardInput = FileHandle.nullDevice
    p.standardOutput = FileHandle.nullDevice
    p.standardError = FileHandle.nullDevice
    var env = [
      "HOME": NSHomeDirectory(),
      "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin",
      "TMPDIR": NSTemporaryDirectory(), "LANG": "en_US.UTF-8",
      "DASH_HOME": home.path, "DASH_AGENT_PROVIDER": bin.appendingPathComponent("dash-agents").path,
      "DASH_MAC_HELPER": bin.appendingPathComponent("dash-mac").path,
      "DASH_CATALOG": resources.appendingPathComponent("catalog.tsv").path,
      "BLOOD_THING_AGENTS": "1", "BLOOD_THING_GHOSTTY": "1",
      "BLOOD_THING_MAC": "1", "BLOOD_THING_SPOTIFY": "1",
    ]
    env["DASH_SPOTIFY_LIBRARY"] = bin.appendingPathComponent("dash-library").path
    if name == "dash-session" {
      env["DASH_PIP"] = bin.appendingPathComponent("dash-pip").path
      env["DASH_HANDOFF"] = bin.appendingPathComponent("dash-handoff").path
    }
    env["DASH_FFMPEG"] = bin.appendingPathComponent("dash-ffmpeg").path
    env["DASH_MEDIA_CONTROL"] = resources.appendingPathComponent("media/bin/media-control").path
    env["DASH_RADIO"] = bin.appendingPathComponent("dash-radio").path
    if UserDefaults.standard.bool(forKey: "USBOnly") { env["BLOOD_THING_TRANSPORT"] = "usb" }
    env["ADB"] = adb?.path
    env["DASH_SERIAL"] = serial
    p.environment = env
    return p
  }

  // Run short-lived probes off the main thread. Blood limits each ADB operation.
  func output(_ name: String, _ args: [String]) throws -> String {
    let p = task(name, args)
    let pipe = Pipe()
    p.standardOutput = pipe
    try p.run()
    let timeout = DispatchWorkItem { if p.isRunning { p.terminate() } }
    DispatchQueue.global().asyncAfter(deadline: .now() + 180, execute: timeout)
    defer { timeout.cancel() }
    let bytes = pipe.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    guard p.terminationStatus == 0 else {
      throw Failure("USB check failed. Wait for the Dash grid and reconnect with a data cable.")
    }
    return String(decoding: bytes, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
  }

  func installTools(archive: URL) throws {
    let hash = SHA256.hash(data: try Data(contentsOf: archive, options: .mappedIfSafe))
    guard hash.map({ String(format: "%02x", $0) }).joined() == Self.digest else {
      throw Failure("The Android Platform Tools checksum did not match. Nothing was installed.")
    }
    let stage = home.appendingPathComponent(UUID().uuidString)
    let fm = FileManager.default
    try fm.createDirectory(at: stage, withIntermediateDirectories: false)
    defer { try? fm.removeItem(at: stage) }
    _ = try output(
      "/usr/bin/unzip",
      [
        "-qq", archive.path, "platform-tools/adb",
        "platform-tools/NOTICE.txt", "platform-tools/source.properties", "-d", stage.path,
      ])
    let folder = stage.appendingPathComponent("platform-tools")
    let executable = folder.appendingPathComponent("adb")
    try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: executable.path)
    guard try output(executable.path, ["version"]).contains("Android Debug Bridge version") else {
      throw Failure("The downloaded USB helper could not start.")
    }
    try fm.moveItem(at: folder, to: tool.deletingLastPathComponent())
  }

  func downloadTools() throws {
    let archive = home.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: archive) }
    do {
      _ = try output(
        "/usr/bin/curl",
        [
          "-q", "--fail", "--silent", "--location", "--proto", "=https",
          "--proto-redir", "=https", "--max-filesize", "115343360", "--max-time", "90",
          "--output", archive.path, Self.download,
        ])
    } catch {
      throw Failure("Could not download Android Platform Tools. Check your connection and retry.")
    }
    try installTools(archive: archive)
  }

  func discover() throws -> String {
    let result = try output("dash-host", ["usb-list"])
    switch result {
    case "multiple": throw Failure("Connect just one Car Thing.")
    case "offline": throw Failure("USB is offline. Reconnect the data cable and wait for the grid.")
    case "waiting": return ""
    default:
      guard result.hasPrefix("device ") else { throw Failure("Unexpected USB status.") }
      return String(result.dropFirst(7))
    }
  }

  func verify(_ serial: String) throws {
    guard try output("dash-host", ["usb-verify", serial]) == "verified" else {
      throw Failure("Dash could not verify the installed release.")
    }
  }
}
