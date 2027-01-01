import AppKit
import AuthenticationServices
import CryptoKit
import Security
import LocalAuthentication

// A public native client. Spotify handles consent in the system browser.
// Only the one-time challenge and random state travel in the sign-in URL.
struct SpotifyLogin {
  static let scheme = "org.blood-thing.dash.spotify"
  static let redirect = scheme + "://callback"
  static let scopes = "user-read-recently-played user-library-read playlist-read-private playlist-read-collaborative"
  let client: String
  let verifier: String
  let state: String

  init?(_ id: String) {
    guard id.range(of: #"\A[0-9a-fA-F]{32}\z"#, options: .regularExpression) != nil else { return nil }
    client = id
    func random() -> String {
      var generator = SystemRandomNumberGenerator()
      return (0..<32).map { _ in String(format: "%02x", UInt8.random(in: 0...255, using: &generator)) }.joined()
    }
    verifier = random()
    state = random()
  }

  var url: URL {
    let hash = Data(SHA256.hash(data: Data(verifier.utf8))).base64EncodedString()
      .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
      .replacingOccurrences(of: "=", with: "")
    var parts = URLComponents(string: "https://accounts.spotify.com/authorize")!
    parts.queryItems = [
      URLQueryItem(name: "client_id", value: client),
      URLQueryItem(name: "response_type", value: "code"),
      URLQueryItem(name: "redirect_uri", value: Self.redirect),
      URLQueryItem(name: "code_challenge_method", value: "S256"),
      URLQueryItem(name: "code_challenge", value: hash),
      URLQueryItem(name: "state", value: state),
      URLQueryItem(name: "scope", value: Self.scopes)
    ]
    return parts.url!
  }

  // A browser can serialize the authority with a root slash and Spotify
  // may end a code redirect with an empty fragment. Neither changes the
  // callback endpoint. Reject any other authority, path or fragment.
  func authorizationCode(_ url: URL) throws -> String {
    guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
      parts.fragment?.isEmpty != false else {
      throw Failure("Spotify returned an unexpected address fragment. Reconnect in Dash.")
    }
    let query = parts.queryItems ?? []
    parts.query = nil
    parts.fragment = nil
    guard parts.string == Self.redirect || parts.string == Self.redirect + "/" else {
      throw Failure("Spotify returned a different callback address. Expected " + Self.redirect + ".")
    }
    guard query.filter({ $0.name == "state" }) == [URLQueryItem(name: "state", value: state)] else {
      throw Failure("Spotify returned a missing or mismatched sign-in state. Close older Spotify sign-in tabs and reconnect.")
    }
    if let error = query.first(where: { $0.name == "error" }) {
      switch error.value {
      case "access_denied": throw Failure("Spotify access was declined. Connect again to allow read-only library access.")
      case "invalid_scope": throw Failure("Spotify rejected the requested library permissions. Check your Web API app scopes.")
      default: throw Failure("Spotify declined the authorization request. Check this app’s Spotify user access.")
      }
    }
    let codes = query.filter { $0.name == "code" }
    guard codes.count == 1, let code = codes.first?.value, !code.isEmpty else {
      throw Failure("Spotify didn’t return a single authorization code. Connect again from Dash.")
    }
    return code
  }

  func code(_ url: URL) -> String? { try? authorizationCode(url) }
}

enum SpotifyKey {
  enum Issue: Error { case approval }
  // A local preview can change signing identity on every rebuild. Avoid
  // touching its previous Keychain item until the user chooses Sync.
  static var build: Data? {
    var code: SecCode?
    var identity: SecStaticCode?
    var info: CFDictionary?
    guard SecCodeCopySelf([], &code) == errSecSuccess, let code,
      SecCodeCopyStaticCode(code, [], &identity) == errSecSuccess, let identity,
      SecCodeCopySigningInformation(identity, [], &info) == errSecSuccess,
      let values = info as? [String: Any] else { return nil }
    if let team = values[kSecCodeInfoTeamIdentifier as String] as? String {
      return Data(team.utf8)
    }
    return values[kSecCodeInfoUnique as String] as? Data
  }

  static func options(manual: Bool) -> [String: Any] {
    let context = LAContext()
    context.interactionNotAllowed = !manual
    context.localizedReason = "Sync your library with the Spotify sign-in saved by Dash."
    return query.merging([kSecUseAuthenticationContext as String: context]) { _, b in b }
  }

  static func check(_ status: OSStatus) throws {
    if [errSecInteractionNotAllowed, errSecUserCanceled, errSecAuthFailed].contains(status) {
      throw Issue.approval
    }
  }

  static var query: [String: Any] {
    [kSecClass as String: kSecClassGenericPassword,
     kSecAttrService as String: "org.blood-thing.Dash.spotify",
     kSecAttrAccount as String: "refresh"]
  }
  static func get(manual: Bool) throws -> String {
    var q = options(manual: manual)
    q[kSecReturnData as String] = true
    var found: CFTypeRef?
    let status = SecItemCopyMatching(q as CFDictionary, &found)
    try check(status)
    guard status == errSecSuccess,
      let data = found as? Data, let value = String(data: data, encoding: .utf8), !value.isEmpty
    else { throw Failure("Reconnect Spotify to allow Keychain access.") }
    return value
  }
  static func set(_ token: String, manual: Bool) throws {
    let q = options(manual: manual)
    let attributes: [String: Any] = [
      kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
      kSecAttrLabel as String: "Dash Spotify library sign-in",
      kSecValueData as String: Data(token.utf8)]
    var result = SecItemUpdate(q as CFDictionary, attributes as CFDictionary)
    if result == errSecItemNotFound {
      result = SecItemAdd(q.merging(attributes) { _, b in b } as CFDictionary, nil)
    }
    try check(result)
    guard result == errSecSuccess else { throw Failure("Couldn’t save Spotify access in Keychain.") }
  }
  static func remove() throws {
    let result = SecItemDelete(query as CFDictionary)
    guard result == errSecSuccess || result == errSecItemNotFound else {
      throw Failure("Couldn’t remove Spotify access from Keychain.")
    }
  }
}

@MainActor
final class SpotifyAccount: NSObject, ASWebAuthenticationPresentationContextProviding {
  private let home: URL
  private weak var window: NSWindow?
  private var auth: ASWebAuthenticationSession?
  private var pending: SpotifyLogin?
  let connectButton = NSButton(title: "Connect Spotify…", target: nil, action: nil)
  private var job: Task<Void, Never>?
  private var timer: Timer?
  private let build = SpotifyKey.build
  private var access: String?
  private var expires = Date.distantPast
  private var retryAfter = Date.distantPast
  private let defaults = UserDefaults.standard
  private var client: String? { defaults.string(forKey: "SpotifyClientID") }
  let menu = NSMenuItem(title: "Spotify", action: nil, keyEquivalent: "")
  private let login = NSMenuItem(title: "Connect Spotify…", action: #selector(connect), keyEquivalent: "")
  private let update = NSMenuItem(title: "Sync Library Now", action: #selector(syncNow), keyEquivalent: "")
  private let unlink = NSMenuItem(title: "Disconnect Spotify", action: #selector(disconnect), keyEquivalent: "")
  private let status = NSMenuItem(title: "", action: nil, keyEquivalent: "")
  var didDisconnect: (() -> Void)?

  init(home: URL, window: NSWindow, favorite: NSMenuItem) {
    self.home = home
    self.window = window
    super.init()
    menu.image = NSImage(systemSymbolName: "music.note.list", accessibilityDescription: nil)
    menu.submenu = NSMenu()
    menu.submenu?.autoenablesItems = false
    menu.submenu?.items = [status, login, update, unlink, .separator(), favorite]
    for row in [login, update, unlink] { row.target = self }
    connectButton.target = self
    connectButton.action = #selector(connect)
    connectButton.bezelStyle = .rounded
    status.isEnabled = false
    display(client == nil ? "Local library" : "Connecting…")
    if client != nil { sync(manual: false) }
    timer = Timer.scheduledTimer(withTimeInterval: 900, repeats: true) { [weak self] _ in
      Task { @MainActor in self?.sync(manual: false) }
    }
  }

  private func display(_ text: String) {
    status.title = text
    login.title = client == nil ? "Connect Spotify…" : "Reconnect Spotify…"
    login.isEnabled = job == nil && auth == nil
    connectButton.isEnabled = login.isEnabled
    connectButton.isHidden = client != nil
    connectButton.title = login.isEnabled ? "Connect Spotify…" : text
    update.isHidden = client == nil
    update.subtitle = access == nil || expires < Date()
      ? "Uses only Dash’s saved Spotify sign-in in Keychain." : nil
    update.isEnabled = login.isEnabled
    unlink.isHidden = client == nil
    unlink.isEnabled = auth == nil
  }

  func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
    window ?? NSWindow()
  }

  private func alert(_ text: String) {
    let a = NSAlert()
    a.messageText = "Spotify Library"
    a.informativeText = text
    NSApp.activate(ignoringOtherApps: true)
    a.runModal()
  }

  @objc private func connect() {
    guard auth == nil && job == nil else { return }
    let a = NSAlert()
    a.messageText = "Connect your Spotify library"
    a.informativeText = """
      Register the redirect below in your Spotify Web API app. Paste its public Client ID to connect recent tracks, Liked Songs and playlists. Keep Soloist keys and client secrets private.

      Dash saves a Spotify access token in Keychain. Your password stays with Spotify. Playback uses Spotify Desktop. Personal apps require Premium.
      """
    let box = NSStackView()
    box.orientation = .vertical
    box.alignment = .leading
    box.spacing = 10
    let link = NSTextField(labelWithString: SpotifyLogin.redirect)
    link.isSelectable = true
    let field = NSTextField(string: client ?? "")
    field.placeholderString = "Spotify Client ID"
    for row in [link, field] {
      box.addArrangedSubview(row)
      row.widthAnchor.constraint(equalToConstant: 340).isActive = true
    }
    box.addArrangedSubview(NSButton(title: "Open Spotify Dashboard", target: self, action: #selector(dashboard)))
    box.frame.size = box.fittingSize
    a.accessoryView = box
    a.window.initialFirstResponder = field
    a.addButton(withTitle: "Continue")
    a.addButton(withTitle: "Cancel")
    NSApp.activate(ignoringOtherApps: true)
    guard a.runModal() == .alertFirstButtonReturn else { return }
    guard let attempt = SpotifyLogin(field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines))
    else { alert("Enter the 32-character public Client ID from your Spotify app settings."); return }
    // The status panel is normally hidden after setup. A hidden anchor can
    // leave the web sign-in sheet behind other windows.
    NSApp.activate(ignoringOtherApps: true)
    window?.makeKeyAndOrderFront(nil)
    pending = attempt
    let session = ASWebAuthenticationSession(url: attempt.url, callbackURLScheme: SpotifyLogin.scheme) {
      [weak self] url, _ in
      Task { @MainActor in
        guard let self, self.pending?.state == attempt.state else { return }
        if let url, self.receive(url) { return }
        self.auth = nil
        self.pending = nil
        self.display("Sign-in incomplete")
        if let url {
          do { _ = try attempt.authorizationCode(url) }
          catch { self.alert(error.localizedDescription) }
        } else {
          self.alert("Sign-in closed before Dash received approval. Select Connect Spotify to try again.")
        }
      }
    }
    session.presentationContextProvider = self
    auth = session
    if session.start() { display("Waiting for Spotify…") }
    else {
      auth = nil
      pending = nil
      display("Couldn’t start sign-in")
      alert("Check your default browser and try again.")
    }
  }

  // Some browsers hand the registered URL to the application delegate.
  // Accept only the active PKCE attempt and consume it before any work
  // that could deliver the same callback a second time.
  @discardableResult
  func receive(_ url: URL) -> Bool {
    guard let attempt = pending, let code = attempt.code(url) else { return false }
    pending = nil
    let session = auth
    auth = nil
    session?.cancel()
    sync(manual: true, signIn: (attempt, code))
    return true
  }

  @objc private func dashboard() {
    NSWorkspace.shared.open(URL(string: "https://developer.spotify.com/dashboard")!)
  }

  @objc private func disconnect() {
    job?.cancel()
    job = nil
    access = nil
    expires = .distantPast
    do {
      try SpotifyKey.remove()
      try clearCache()
      defaults.removeObject(forKey: "SpotifyClientID")
      defaults.removeObject(forKey: "SpotifySyncBuild")
      display("Local library")
    } catch { alert(error.localizedDescription) }
  }

  private func clearCache() throws {
    let file = SpotifySnapshot.file(home)
    if FileManager.default.fileExists(atPath: file.path) { try FileManager.default.removeItem(at: file) }
    didDisconnect?()
  }

  @objc private func syncNow() { sync(manual: true) }

  private func sync(manual: Bool, signIn: (SpotifyLogin, String)? = nil) {
    guard auth == nil, job == nil, let id = signIn?.0.client ?? client else { return }
    if !manual && (build == nil || defaults.data(forKey: "SpotifySyncBuild") != build) {
      display("Choose Sync Library Now to resume updates")
      return
    }
    guard retryAfter <= Date() else {
      if manual { alert("Spotify asked Dash to wait until " + retryAfter.formatted() + ".") }
      return
    }
    job = Task {
      var stage = signIn == nil ? "Library refresh" : "Spotify authorization"
      defer { if !Task.isCancelled { job = nil; display(status.title) } }
      do {
        if let (attempt, code) = signIn {
          let token = try await SpotifyAPI.exchange(client: id, code: code, verifier: attempt.verifier,
            redirect: SpotifyLogin.redirect)
          try Task.checkCancellation()
          guard token.refresh != nil else { throw SpotifyAPI.Issue.invalid }
          stage = "Saving sign-in"
          if client != nil { try clearCache() }
          try save(token, manual: manual)
          defaults.set(id, forKey: "SpotifyClientID")
        }
        stage = "Library sync"
        let snapshot: SpotifySnapshot
        do {
          snapshot = try await fetch(id, manual: manual)
        } catch SpotifyAPI.Issue.unauthorized {
          try Task.checkCancellation()
          access = nil
          snapshot = try await fetch(id, manual: manual)
        }
        try Task.checkCancellation()
        stage = "Saving library"
        try JSONEncoder().encode(snapshot).write(to: SpotifySnapshot.file(home), options: .atomic)
        let counts = "\(snapshot.recent.count) recent · \(snapshot.liked.count) liked · \(snapshot.playlists.count) playlists"
        display(counts)
      } catch SpotifyKey.Issue.approval {
        guard !Task.isCancelled else { return }
        defaults.removeObject(forKey: "SpotifySyncBuild")
        display("Sync paused · Choose Sync Library Now to retry")
      } catch {
        guard !Task.isCancelled else { return }
        let reason: String
        switch error {
        case SpotifyAPI.Issue.limited(let seconds):
          retryAfter = Date().addingTimeInterval(TimeInterval(max(1, seconds)))
          reason = "Spotify rate limit. Retry after " + retryAfter.formatted()
        case SpotifyAPI.Issue.denied, SpotifyAPI.Issue.unauthorized:
          reason = stage + " denied. Check your app’s Spotify user access and redirect URI, then reconnect."
        case let failure as Failure: reason = failure.text
        case let failure as URLError: reason = stage + " failed. Network error " + String(failure.errorCode) + "."
        default: reason = stage + " failed. Check your Spotify app settings and try again."
        }
        display(reason)
        if manual { alert(reason) }
      }
    }
    display("Syncing library…")
  }

  private func save(_ token: SpotifyAPI.Token, manual: Bool) throws {
    if let refresh = token.refresh { try SpotifyKey.set(refresh, manual: manual) }
    if manual { defaults.set(build, forKey: "SpotifySyncBuild") }
    access = token.access
    expires = Date().addingTimeInterval(TimeInterval(token.expires) - 60)
  }

  private func fetch(_ id: String, manual: Bool) async throws -> SpotifySnapshot {
    try Task.checkCancellation()
    if access == nil || expires < Date() {
      // Keychain may wait for user approval after a new build. Let the
      // bridge connect and the existing library remain usable meanwhile.
      let refresh = try await Task.detached { try SpotifyKey.get(manual: manual) }.value
      try Task.checkCancellation()
      let token = try await SpotifyAPI.refresh(client: id, token: refresh)
      try Task.checkCancellation()
      try save(token, manual: manual)
    }
    guard let access else { throw SpotifyAPI.Issue.unauthorized }
    return try await SpotifyAPI.library(access: access)
  }
}
