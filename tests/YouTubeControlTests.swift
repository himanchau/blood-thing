// swiftc apps/video/YouTubeControl.swift tests/YouTubeControlTests.swift -o "$tmp/check"
import Foundation

@main
enum YouTubeControlTests {
  static func main() async throws {
    let video: [String: Any] = [
      "processIdentifier": 456, "bundleIdentifier": "com.google.Chrome",
      "title": "Example", "contentItemIdentifier": "first",
      "mediaType": "kMRMediaRemoteNowPlayingInfoTypeVideo", "playing": true,
      "elapsedTimeNowMicros": 2_200_000, "durationMicros": 600_000_000,
      "supportedCommands": [["id": 2, "enabled": true], ["id": 24, "enabled": true]]
    ]
    func data(_ changes: [String: Any] = [:]) -> Data {
      try! JSONSerialization.data(withJSONObject: video.merging(changes) { _, new in new })
    }
    func item(_ changes: [String: Any] = [:]) -> YouTubeControl {
      YouTubeControl(data: data(changes))!
    }
    let pinned = item()
    precondition(pinned.matches(pid: 456, bundle: "com.google.Chrome"))
    precondition(!pinned.matches(pid: 457, bundle: "com.google.Chrome"))
    precondition(!pinned.matches(pid: 456, bundle: "com.apple.Safari"))
    precondition(!pinned.matches(pid: 123, bundle: "com.apple.PIPAgent"))
    precondition(!pinned.matches(pid: 123, bundle: "com.apple.PIPAgent",
      windowTitle: "Picture in Picture", pictureInPicture: true))
    precondition(pinned.matches(pid: 123, bundle: "com.apple.PIPAgent",
      windowTitle: "Example", pictureInPicture: true))
    precondition(!pinned.matches(pid: 0, bundle: "com.apple.PIPAgent"))
    precondition(!item(["bundleIdentifier": "test.other"]).matches(pid: 123, bundle: "com.apple.PIPAgent"))
    let audio = "kMRMediaRemoteNowPlayingInfoTypeAudio"
    precondition(YouTubeControl(data: data(["mediaType": audio, "bundleIdentifier": "com.spotify.client"])) == nil)
    let chrome = item(["mediaType": audio])
    precondition(!chrome.matches(pid: 456, bundle: "com.google.Chrome"))
    precondition(chrome.matches(pid: 456, bundle: "com.google.Chrome", pictureInPicture: true))
    precondition(!chrome.matches(pid: 123, bundle: "com.apple.PIPAgent",
      windowTitle: "Example", pictureInPicture: true))
    precondition(pinned.arguments("toggle", seconds: 0, fresh: chrome) == nil)
    precondition(YouTubeControl(data: data(["processIdentifier": "456"])) == nil)
    precondition(YouTubeControl(data: data(["title": " "])) == nil)
    precondition(YouTubeControl(data: Data(repeating: 0, count: 65537)) == nil)
    for change in [["processIdentifier": 457], ["title": "Another"], ["bundleIdentifier": "test.other"],
                   ["contentItemIdentifier": "second"], ["supportedCommands": []]] as [[String: Any]] {
      precondition(pinned.arguments("toggle", seconds: 0, fresh: item(change)) == nil)
    }
    let sparse = item(["supportedCommands": [["name": "Unknown"], ["id": 2], ["enabled": true]]])
    precondition(pinned.sameItem(as: sparse))
    precondition(pinned.arguments("toggle", seconds: 0, fresh: sparse) == nil)
    let pause = item(["supportedCommands": [["id": 1, "enabled": true]]])
    precondition(pinned.arguments("toggle", seconds: 0, fresh: pause) == ["pause"])
    precondition(pinned.arguments("seek", seconds: 5, fresh: pause) == nil)
    precondition(pinned.arguments("seek", seconds: -5, fresh: pinned) == ["seek", "--micros", "0"])
    let end = item(["elapsedTimeNowMicros": 599_000_000])
    precondition(pinned.arguments("seek", seconds: 500, fresh: end) == ["seek", "--micros", "600000000"])
    for invalid in [-505, 0, 7, 505, Int.max] {
      precondition(pinned.arguments("seek", seconds: invalid, fresh: pinned) == nil)
    }
    precondition(pinned.arguments("pause", seconds: 0, fresh: pinned) == nil)
    // No system media or network access. Wire commands go only to this fixture.
    let fm = FileManager.default
    let tmp = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try fm.createDirectory(at: tmp, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
    defer { try? fm.removeItem(at: tmp) }
    let mock = tmp.appendingPathComponent("media-control")
    let fixture = mock.appendingPathExtension("json")
    let log = mock.appendingPathExtension("log")
    try """
      #!/bin/sh
      if [ "$1" = get ]; then
        /bin/cat "$0.json"
      else
        echo "$@" >> "$0.log"
      fi
      """.write(to: mock, atomically: true, encoding: .utf8)
    try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: mock.path)
    try data().write(to: fixture)
    guard setenv("DASH_MEDIA_CONTROL", mock.path, 1) == 0,
      ProcessInfo.processInfo.environment["DASH_MEDIA_CONTROL"] == mock.path else {
      fatalError("Missing isolated test tool")
    }
    let toggled = await pinned.perform("toggle")
    let sought = await pinned.perform("seek", seconds: 5)
    try data(["processIdentifier": 789]).write(to: fixture)
    let stale = await pinned.perform("toggle")
    let sent = try String(contentsOf: log, encoding: .utf8)
    precondition(toggled && sought && !stale && sent == "toggle-play-pause\nseek --micros 7200000\n")
    print("Video source checks and guarded media controls passed")
  }
}
