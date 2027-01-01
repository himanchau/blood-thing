import Foundation

// A small, per-Mac list. No account tokens, streaming URLs or Spotify databases.
struct SpotifyLibrary: Codable, Equatable {
  struct Entry: Codable, Equatable {
    let uri: String
    let title: String
    let subtitle: String
    let artwork: String

    static func isCover(_ url: String) -> Bool {
      url.range(of: #"\Ahttps://(?:(?:i\.scdn\.co|image-cdn-(?:ak|fa)\.spotifycdn\.com)/image/[0-9a-f]{40}|mosaic\.scdn\.co/(?:300|640)/(?:[0-9a-f]{160}|[0-9a-f]{40}(?:/[0-9a-f]{40}){3}))\z"#, options: .regularExpression) != nil
    }

    init?(_ link: String, _ name: String, _ artist: String = "", _ art: String = "") {
      let source = link.trimmingCharacters(in: .whitespacesAndNewlines)
      var id = source
      if let u = URLComponents(string: source), u.scheme == "https", u.host == "open.spotify.com",
        u.user == nil, u.password == nil, u.port == nil {
        id = "spotify:" + u.path.split(separator: "/").joined(separator: ":")
      }
      guard id.range(of: #"\Aspotify:(track|album|playlist):[A-Za-z0-9]{22}\z"#,
                     options: .regularExpression) != nil else { return nil }
      func clean(_ text: String) -> String {
        // The native protocol caps each text field at 240 UTF-8 bytes.
        var cleaned = ""
        for scalar in text.unicodeScalars where !CharacterSet.controlCharacters.contains(scalar) {
          if cleaned.utf8.count + scalar.utf8.count > 240 { break }
          cleaned.unicodeScalars.append(scalar)
        }
        return cleaned.trimmingCharacters(in: .whitespacesAndNewlines)
      }
      uri = id
      title = clean(name)
      if title.isEmpty { return nil }
      subtitle = clean(artist)
      artwork = Self.isCover(art) ? art : ""
    }
  }

  var favorites = [Entry]()
  var recent = [Entry]()

  mutating func heard(_ entry: Entry) {
    guard entry.uri.hasPrefix("spotify:track:") else { return }
    if let old = recent.first, old.uri == entry.uri, !old.artwork.isEmpty && entry.artwork.isEmpty { return }
    recent.removeAll { $0.uri == entry.uri }
    recent.insert(entry, at: 0)
    recent = Array(recent.prefix(24))
  }

  enum Issue: Error { case full, missing, invalid }
  mutating func pin(_ entry: Entry) throws {
    favorites.removeAll { $0.uri == entry.uri }
    guard favorites.count < 32 else { throw Issue.full }
    favorites.insert(entry, at: 0)
  }

  mutating func toggle(_ id: String) throws {
    if let index = favorites.firstIndex(where: { "pick:" + $0.uri == id }) {
      favorites.remove(at: index)
    } else if let item = recent.first(where: { "pick:" + $0.uri == id }) {
      try pin(item)
    } else { throw Issue.missing }
  }

  var rows: [[String: String]] {
    let pinned = Set(favorites.map(\.uri))
    return (favorites + recent.filter { !pinned.contains($0.uri) }).map { item in
      let saved = pinned.contains(item.uri)
      return ["id": "pick:" + item.uri, "title": item.title, "subtitle": item.subtitle,
              "artwork": item.artwork, "dial": "browse",
              "label": saved ? "Favorites" : "Recently played",
              "status": saved ? "Click to play  ·  Hold to remove" : "Click to play  ·  Hold to favorite"]
    }
  }

  // The menu and the Blood host can update the same file simultaneously.
  static func update(_ home: URL, _ change: (inout SpotifyLibrary) throws -> Void) throws -> SpotifyLibrary {
    let file = home.appendingPathComponent("spotify-library.json")
    let lock = open(home.appendingPathComponent("spotify.lock").path, O_RDWR | O_CREAT | O_NOFOLLOW, 0o600)
    guard lock >= 0 else { throw Issue.invalid }
    defer { close(lock) }
    guard flock(lock, LOCK_EX) == 0 else { throw Issue.invalid }
    var value = SpotifyLibrary()
    if FileManager.default.fileExists(atPath: file.path) {
      value = try JSONDecoder().decode(Self.self, from: Data(contentsOf: file))
    }
    let before = value
    try change(&value)
    if before != value { try JSONEncoder().encode(value).write(to: file, options: .atomic) }
    return value
  }
}

// Only display metadata crosses the helper boundary. Keep account data
// separate so disconnecting never removes local pins or playback history.
struct SpotifySnapshot: Codable {
  typealias Entry = SpotifyLibrary.Entry
  var updated = Date()
  var recent = [Entry]()
  var liked = [Entry]()
  var playlists = [Entry]()

  static func file(_ home: URL) -> URL { home.appendingPathComponent("spotify-account.json") }
  static func load(_ home: URL) -> Self? {
    guard let data = try? Data(contentsOf: file(home)),
      let snapshot = try? JSONDecoder().decode(Self.self, from: data),
      abs(snapshot.updated.timeIntervalSinceNow) < 86400 else { return nil }
    return snapshot
  }

  var groups: [(String, String, [Entry])] {
    [("section:recent", "Recently Played", recent), ("section:liked", "Liked Songs", liked),
     ("section:playlists", "Playlists", playlists)]
  }

  var menu: [[String: String]] {
    groups.map { id, title, items in
      let count = items.count
      let unit = id == "section:playlists" ? "playlist" : "track"
      return ["id": id, "label": "Your library", "title": title, "dial": "browse",
              "subtitle": "\(count) \(unit)\(count == 1 ? "" : "s")",
              "status": "Turn to browse  ·  Click to open"]
    }
  }

  func rows(_ section: String) throws -> [[String: String]] {
    guard let (_, name, items) = groups.first(where: { $0.0 == section }) else {
      throw SpotifyLibrary.Issue.invalid
    }
    return items.map { item in
      ["id": "pick:" + item.uri, "title": item.title, "subtitle": item.subtitle,
       "dial": "browse", "label": name, "artwork": item.artwork,
       "status": "Click to play  ·  Back for library"]
    }
  }
}

#if LIBRARY_TOOL
@main
enum LibraryTool {
  static func main() {
    umask(0o077)
    let args = CommandLine.arguments
    guard args.count == 7, let dir = ProcessInfo.processInfo.environment["DASH_HOME"],
      dir.hasPrefix("/") else { exit(1) }
    do { try run(args, dir) } catch { exit(1) }
  }

  static func run(_ args: [String], _ dir: String) throws {
    let home = URL(fileURLWithPath: dir)
    let snapshot = SpotifySnapshot.load(home)
    if args[1].hasPrefix("section:") {
      guard let snapshot else { throw SpotifyLibrary.Issue.missing }
      let rows = try snapshot.rows(args[1])
      FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: rows))
      return
    }
    let library = try SpotifyLibrary.update(home) { list in
      if args[1] == "favorite" {
        try list.toggle(args[2])
      } else if args[1] == "list" {
        let uri = args[3].count == 22 ? "spotify:track:" + args[3] : args[3]
        if let track = SpotifyLibrary.Entry(uri, args[4], args[5], args[6]) {
          list.heard(track)
        }
      } else { throw SpotifyLibrary.Issue.invalid }
    }
    var rows = library.rows
    if let snapshot {
      rows = snapshot.menu + rows.filter { $0["label"] == "Favorites" }
    }
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: rows))
  }
}
#endif
