import AppKit
import Security
import SystemConfiguration

// The contact file is a bearer secret. Only load it from a user-selected URL.
// Each role has its own key. The receiving Mac can never re-share remote cards.
struct Contact: Codable {
  let host: String
  let port: Int
  let key: String
  let only: String?

  init(only: String? = nil) throws {
    guard let name = SCDynamicStoreCopyLocalHostName(nil) as String? else {
      throw Failure("Set a local hostname in System Settings and try again.")
    }
    var bytes = [UInt8](repeating: 0, count: 32)
    guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
      throw Failure("Could not create a private link.")
    }
    key = bytes.map { String(format: "%02x", $0) }.joined()
    port = 41745
    host = name + ".local"
    self.only = only
  }

  static func load(_ url: URL) throws -> Contact {
    let attrs = try url.resourceValues(forKeys: [
      .fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey,
    ])
    guard attrs.isRegularFile == true, attrs.isSymbolicLink != true,
      (attrs.fileSize ?? 4097) <= 4096,
      let value = try? JSONDecoder().decode(Contact.self, from: Data(contentsOf: url)),
      value.port == 41745,
      value.host.range(of: #"\A[A-Za-z0-9-]{1,63}\.local\z"#, options: .regularExpression) != nil,
      value.key.range(of: #"\A[0-9a-f]{64}\z"#, options: .regularExpression) != nil,
      value.only == nil
        || value.only?.range(of: #"\Aagent:[0-9a-f]{24}\z"#, options: .regularExpression) != nil
    else { throw Failure("Select the original .dashlink file from the sharing Mac.") }
    return value
  }
}

@MainActor
final class AgentLink {
  private var process: Process?
  private var input: Pipe?
  private var task: Task<Void, Never>?
  private var config: URL?
  private var snapshot: URL?
  var active: Bool { process?.isRunning == true }

  func start(_ rt: Runtime, sending: Bool, update: @escaping (String) -> Void) throws {
    stop()
    let settings = rt.home.appendingPathComponent(sending ? "share.json" : "peer.json")
    let contact = try Contact.load(settings)
    let pipe = Pipe()
    let output = Pipe()
    let proc = rt.task("dash-share", [sending ? "serve" : "receive"])
    proc.standardInput = pipe
    proc.standardOutput = output
    try proc.run()
    input = pipe
    process = proc
    config = settings
    if !sending { snapshot = rt.home.appendingPathComponent("remote-agents.json") }
    task = Task { [self] in
      do {
        for try await line in output.fileHandleForReading.bytes.lines {
          if Task.isCancelled || proc !== process { return }
          switch line {
          case "READY" where sending:
            update(contact.only == nil ? "Sharing local agents" : "Sharing one thread")
          case "CONNECTED": update(sending ? "Mac connected" : "Receiving agents")
          case "DISCONNECTED": update("Waiting for peer")
          default: break
          }
        }
      } catch {}
      if !Task.isCancelled && proc === process { update("Link unavailable") }
    }
  }

  func stop(forget: Bool = false) {
    task?.cancel()
    task = nil
    input?.fileHandleForWriting.closeFile()
    input = nil
    if let process, process.isRunning { process.terminate() }
    process = nil
    if let snapshot { try? FileManager.default.removeItem(at: snapshot) }
    snapshot = nil
    if forget, let config { try? FileManager.default.removeItem(at: config) }
    config = nil
  }
}
