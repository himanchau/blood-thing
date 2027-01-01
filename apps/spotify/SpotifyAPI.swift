import Foundation

// A public PKCE client. Only the two fixed Spotify origins receive requests.
// Neither endpoint URLs nor pagination links come from the paired device.
struct SpotifyAPI {
  struct Token {
    let access: String
    let refresh: String?
    let expires: Int
  }

  enum Issue: Error {
    case unauthorized, denied, limited(Int), invalid
  }

  private typealias Object = [String: Any]
  private final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
      completionHandler(nil)
    }
  }

  private static let session: URLSession = {
    let config = URLSessionConfiguration.ephemeral
    config.httpCookieStorage = nil
    config.urlCredentialStorage = nil
    config.urlCache = nil
    config.timeoutIntervalForRequest = 15
    config.timeoutIntervalForResource = 30
    return URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
  }()

  private static func send(_ request: URLRequest) async throws -> Data {
    try Task.checkCancellation()
    let (data, response) = try await session.data(for: request)
    guard let http = response as? HTTPURLResponse else { throw Issue.invalid }
    switch http.statusCode {
    case 200:
      guard data.count <= 4 * 1024 * 1024 else { throw Issue.invalid }
      return data
    case 401: throw Issue.unauthorized
    case 400, 403: throw Issue.denied
    case 429:
      let seconds = Int(http.value(forHTTPHeaderField: "Retry-After") ?? "") ?? 60
      throw Issue.limited(max(1, seconds))
    default: throw Issue.invalid
    }
  }

  private static func token(_ fields: [String: String]) async throws -> Token {
    var request = URLRequest(url: URL(string: "https://accounts.spotify.com/api/token")!)
    request.httpMethod = "POST"
    request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
    let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-._~"))
    let form = try fields.map { key, value in
      guard !value.isEmpty, let escaped = value.addingPercentEncoding(withAllowedCharacters: allowed)
      else { throw Issue.invalid }
      return key + "=" + escaped
    }
    request.httpBody = Data(form.joined(separator: "&").utf8)
    let data = try await send(request)
    guard let body = try JSONSerialization.jsonObject(with: data) as? Object,
      let access = body["access_token"] as? String, !access.isEmpty,
      let expires = body["expires_in"] as? Int, expires > 0
    else { throw Issue.invalid }
    let refresh = body["refresh_token"] as? String
    return Token(access: access, refresh: refresh == "" ? nil : refresh, expires: expires)
  }

  static func exchange(client: String, code: String, verifier: String, redirect: String) async throws -> Token {
    try await token(["client_id": client, "grant_type": "authorization_code", "code": code,
                     "code_verifier": verifier, "redirect_uri": redirect])
  }

  static func refresh(client: String, token: String) async throws -> Token {
    try await self.token(["client_id": client, "grant_type": "refresh_token", "refresh_token": token])
  }

  static func parse(_ data: Data, playlists: Bool) throws -> (items: [SpotifyLibrary.Entry], more: Bool) {
    guard let page = try JSONSerialization.jsonObject(with: data) as? Object,
      let items = page["items"] as? [Any], items.count <= 50 else { throw Issue.invalid }
    var seen = Set<String>()
    var entries = [SpotifyLibrary.Entry]()
    for case let row as Object in items {
      guard let item = playlists ? row : row["track"] as? Object,
        let title = item["name"] as? String, item["is_local"] as? Bool != true,
        item["is_playable"] as? Bool != false else { continue }
      let prefix = playlists ? "spotify:playlist:" : "spotify:track:"
      let uri = item["uri"] as? String ?? prefix + (item["id"] as? String ?? "")
      guard uri.hasPrefix(prefix) else { continue }
      let subtitle: String
      if playlists {
        subtitle = (item["owner"] as? Object)?["display_name"] as? String ?? ""
      } else {
        let artists = item["artists"] as? [Object] ?? []
        subtitle = artists.compactMap { $0["name"] as? String }.joined(separator: ", ")
      }
      // Albums carry the track art. Playlists publish their own images.
      // Prefer the smallest source at least as large as the rendered sleeve.
      let source = playlists ? item : item["album"] as? Object
      let images = (source?["images"] as? [Object] ?? []).filter {
        SpotifyLibrary.Entry.isCover($0["url"] as? String ?? "")
      }
      let cover = images.min { a, b in
        func rank(_ image: Object) -> Int {
          let width = image["width"] as? Int ?? 0
          return width >= 208 ? min(width, 8192) : 9000 - max(0, width)
        }
        return rank(a) < rank(b)
      }
      guard let entry = SpotifyLibrary.Entry(uri, title, subtitle, cover?["url"] as? String ?? ""), seen.insert(entry.uri).inserted
      else { continue }
      entries.append(entry)
    }
    // Treat next solely as a continuation flag. Never follow a supplied URL.
    return (entries, (page["next"] as? String)?.isEmpty == false)
  }

  private static func read(_ path: String, access: String, pages: Int) async throws -> [SpotifyLibrary.Entry] {
    var entries = [SpotifyLibrary.Entry]()
    var seen = Set<String>()
    for index in 0..<pages {
      let offset = index == 0 ? "" : "&offset=\(index * 50)"
      let url = URL(string: "https://api.spotify.com/v1/me/\(path)?limit=50\(offset)")!
      var request = URLRequest(url: url)
      request.setValue("Bearer " + access, forHTTPHeaderField: "Authorization")
      let result = try parse(await send(request), playlists: path == "playlists")
      entries.append(contentsOf: result.items.filter { seen.insert($0.uri).inserted })
      if !result.more { break }
    }
    return entries
  }

  static func library(access: String) async throws -> SpotifySnapshot {
    guard !access.isEmpty else { throw Issue.unauthorized }
    // Respect throttling immediately and publish only a complete snapshot.
    let recent = try await read("player/recently-played", access: access, pages: 1)
    let liked = try await read("tracks", access: access, pages: 5)
    let playlists = try await read("playlists", access: access, pages: 5)
    try Task.checkCancellation()
    return SpotifySnapshot(recent: recent, liked: liked, playlists: playlists)
  }
}
