// Native macOS data source for apps/agents/app.blood. Only selected Channel
// fields leave this process. No message bodies, argv or absolute paths.
import Foundation
import CryptoKit
import SQLite3

typealias Row = [String: Any]
let env = ProcessInfo.processInfo.environment
let home = env["HOME"] ?? NSHomeDirectory()
let local = env["DASH_HOME"] ?? (FileManager.default.currentDirectoryPath + "/.local")
let now = Int(Date().timeIntervalSince1970 * 1000)
let labels = ["codex": "Codex", "claude": "Claude Code", "opencode": "OpenCode"]
let activity = ["Read":"Reading files", "Edit":"Editing files", "Write":"Writing files",
                "Bash":"Running a command", "Grep":"Searching code", "Glob":"Finding files",
                "WebSearch":"Searching the web", "Agent":"Delegating work",
                "apply_patch":"Editing files", "exec_command":"Running a command",
                "exec":"Using tools", "spawn_agent":"Delegating work"]

func string(_ x: Any?) -> String { x as? String ?? "" }
func row(_ x: Any?) -> Row { x as? Row ?? [:] }
func number(_ x: Any?) -> Int? {
    guard let n = x as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
          let i = x as? Int, i >= 0, i < (1 << 53) else { return nil }
    return i
}
func matches(_ s: String, _ pattern: String) -> Bool {
    s.range(of: pattern, options: .regularExpression) != nil
}
func safe(_ s: String, _ limit: Int) -> String {
    guard s.utf8.count <= 1024, !matches(s, #"(?i)https?:|Bearer |\bsk-|[\w-]{48}|/Users/|/home/"#) else { return "" }
    let clean = s.replacingOccurrences(of: #"[\x00-\x1F\x7F\u202A-\u202E\u2066-\u2069]"#,
                                       with: " ", options: .regularExpression)
    return String(clean.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(limit))
}
func basename(_ path: String) -> String { (path as NSString).lastPathComponent }
func tokenID(_ provider: String, _ raw: String) -> String {
    let digest = SHA256.hash(data: Data((provider + raw).utf8))
    return "agent:" + digest.prefix(12).map { String(format: "%02x", $0) }.joined()
}
func compact(_ n: Int?) -> String {
    guard let n else { return "—" }
    guard n >= 1000 else { return String(n) }
    let step = Int(pow(10.0, Double(String(n).count - 4)))
    let rounded = ((n + step/2) / step) * step
    var scale = 1
    var unit = ""
    for suffix in ["K","M","B","T"] where rounded >= scale * 1000 {
        unit = suffix
        scale *= 1000
    }
    return String(format: "%.4g", Double(rounded) / Double(scale)) + unit
}
func grouped(_ n: Int) -> String { n.formatted(.number.locale(Locale(identifier: "en_US"))) }

// Only read regular files. Never follow the final symlink or parse a
// partial first record. Reject stale, world-readable terminal registrations.
func readFile(_ path: String, limit: Int, tail: Bool = false, ownerOnly: Bool = false) -> Data? {
    guard !path.utf8.contains(0) else { return nil }
    let fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW)
    guard fd >= 0 else { return nil }
    defer { close(fd) }
    var st = stat()
    guard fstat(fd, &st) == 0, (st.st_mode & S_IFMT) == S_IFREG,
          tail || st.st_size <= limit,
          !ownerOnly || (st.st_uid == getuid() && st.st_mode & 0o077 == 0) else { return nil }
    let offset = max(0, Int(st.st_size) - limit)
    var data = Data(count: min(limit, Int(st.st_size)))
    let size = data.withUnsafeMutableBytes { pread(fd, $0.baseAddress, $0.count, off_t(offset)) }
    guard size == data.count else { return nil }
    if offset == 0 { return data }
    guard let newline = data.firstIndex(of: 10) else { return nil }
    return data[(newline + 1)...]
}
func parse(_ data: Data?) -> Row {
    guard let data, let json = try? JSONSerialization.jsonObject(with: data) else { return [:] }
    return row(json)
}
func privateJSON(_ path: String) -> Row { parse(readFile(path, limit: 4096, ownerOnly: true)) }

func events(_ root: String, _ path: String, consume: (Row) -> Bool) {
    guard path.hasPrefix("/"), path.hasSuffix(".jsonl"), !path.utf8.contains(0),
          (path as NSString).resolvingSymlinksInPath.hasPrefix((root as NSString).resolvingSymlinksInPath + "/"),
          let bytes = readFile(path, limit: 512 * 1024, tail: true) else { return }
    for line in bytes.split(separator: 10).reversed() {
        if consume(parse(line)) { break }
    }
}

// Read the worktree's HEAD without launching Git or running any repo hooks.
func branch(_ cwd: String) -> String {
    guard cwd.hasPrefix("/"), !cwd.utf8.contains(0) else { return "" }
    var dir = URL(fileURLWithPath: cwd, isDirectory: true).standardizedFileURL
    for _ in 0..<32 {
        let base = dir.appendingPathComponent(".git", isDirectory: true)
        var git = base
        if let data = readFile(base.path, limit: 4096),
           let pointer = String(data: data, encoding: .utf8), pointer.hasPrefix("gitdir: ") {
            let value = pointer.dropFirst(8).trimmingCharacters(in: .whitespacesAndNewlines)
            git = URL(fileURLWithPath: value, isDirectory: true, relativeTo: dir)
        }
        if let data = readFile(git.appendingPathComponent("HEAD").path, limit: 1024) {
            let head = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            if head.hasPrefix("ref: refs/heads/") { return safe(String(head.dropFirst(16)), 36) }
            if matches(head, #"^[a-f0-9]{40,64}$"#) { return "Detached " + head.prefix(7) }
            return ""
        }
        guard dir.path != "/" else { break }
        dir.deleteLastPathComponent()
    }
    return ""
}

// Read-only SQLite allows WAL visibility. Bound the selected rows, columns,
// lock wait and value sizes. Schema changes leave the provider unavailable.
func query(_ path: String, _ sql: String, since: Int) -> [Row] {
    var st = stat()
    guard lstat(path, &st) == 0, (st.st_mode & S_IFMT) == S_IFREG else { return [] }
    var db: OpaquePointer?
    defer { sqlite3_close(db) }
    guard let canonical = realpath(path,nil) else { return [] }
    defer { free(canonical) }
    guard sqlite3_open_v2(canonical, &db, SQLITE_OPEN_READONLY | SQLITE_OPEN_NOFOLLOW, nil) == SQLITE_OK else { return [] }
    sqlite3_busy_timeout(db, 75)
    sqlite3_limit(db, SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024)
    var stmt: OpaquePointer?
    defer { sqlite3_finalize(stmt) }
    guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else { return [] }
    sqlite3_bind_int64(stmt, 1, Int64(since))
    var result: [Row] = []
    while sqlite3_step(stmt) == SQLITE_ROW {
        var values: Row = [:]
        for i in 0..<sqlite3_column_count(stmt) {
            let key = String(cString: sqlite3_column_name(stmt, i))
            switch sqlite3_column_type(stmt, i) {
            case SQLITE_INTEGER: values[key] = Int(sqlite3_column_int64(stmt, i))
            case SQLITE_TEXT:
                if sqlite3_column_bytes(stmt, i) <= 8192, let value = sqlite3_column_text(stmt, i) {
                    values[key] = String(cString: value)
                }
            default: break
            }
        }
        result.append(values)
    }
    return result
}

struct Session {
    let provider: String, id: String, cwd: String, updated: Int
    var status: String
    var name = "", recorded = "", action = ""
    var context: Int?, limit: Int?, output: Int?, total: Int?, lastTurn: Int?

    func channel() -> Row {
        let opaque = tokenID(provider, id)
        let label = safe(string(privateJSON(local + "/projects/" + opaque.dropFirst(6) + ".json")["label"]), 18)
        let folder = label.isEmpty ? safe(basename(cwd), 18) : label
        let live = branch(label.isEmpty ? cwd : FileManager.default.currentDirectoryPath)
        let old = label.isEmpty ? safe(recorded, 32) : ""
        let subtitle = !live.isEmpty ? "Branch · " + live : !old.isEmpty ? "Last branch · " + old : "No Git branch"
        let title = [safe(name, 48), folder, provider].first { !$0.isEmpty } ?? provider
        let percentage: String
        if let context, let limit, limit > 0 {
            percentage = "\((200 * context + limit) / (2 * limit))% context"
        } else { percentage = compact(context) + " ctx" }
        let amount = total.map { compact($0) + " tokens" } ?? (compact(lastTurn) + " last turn")
        let detail = limit.map { compact(context) + " / " + compact($0) } ?? (compact(output) + " output")
        let description = total.map { grouped($0) + " tokens total" }
            ?? lastTurn.map { grouped($0) + " tokens last turn" }
            ?? context.map { grouped($0) + " input tokens incl. cache" } ?? "Usage pending"
        return ["id": opaque, "label": provider, "title": title, "subtitle": subtitle, "command": false,
                "status": [status, action, folder].filter { !$0.isEmpty }.joined(separator: "   ·   "),
                "description": description, "metrics": [percentage, amount, detail]]
    }
}

func codex() -> [Session] {
    let base = env["CODEX_HOME"].flatMap { $0.hasPrefix("/") ? $0 : nil } ?? home + "/.codex"
    let versions = ((try? FileManager.default.contentsOfDirectory(atPath:base)) ?? [])
        .compactMap { matches($0, #"\Astate_[0-9]{1,4}\.sqlite\z"#) ? Int($0.dropFirst(6).dropLast(7)) : nil }
    guard let version = versions.max() else { return [] }
    let book = base + "/state_\(version).sqlite"
    let fields = Set(query(book, "PRAGMA table_info(threads)", since:0).map { string($0["name"]) })
    guard fields.isSuperset(of:["id","archived","source","updated_at"]) else { return [] }
    // Some desktop revisions lack name or counters. Never substitute a raw prompt.
    let selected = ["id","name","cwd","rollout_path","updated_at","tokens_used","git_branch"]
        .filter { fields.contains($0) }.joined(separator:",")
    let sql = """
    SELECT \(selected) FROM threads
    WHERE archived=0 AND source IN ('vscode','cli','app-server','desktop','app_server') AND updated_at>=?
    ORDER BY updated_at DESC LIMIT 8
    """
    return query(book, sql, since: now / 1000 - 86400).compactMap { r in
        let id = string(r["id"])
        guard !id.isEmpty, let at = number(r["updated_at"]), at <= now / 1000 + 300 else { return nil }
        var state: String?, action: String?
        var info: Row = [:]
        events(base + "/sessions", string(r["rollout_path"])) { event in
            let payload = row(event["payload"])
            let kind = string(payload["type"])
            if string(event["type"]) == "event_msg" {
                if kind == "token_count" && info.isEmpty { info = row(payload["info"]) }
                if state == nil {
                    state = ["task_started":"Working", "task_complete":"Complete", "turn_aborted":"Stopped"][kind]
                }
            } else if string(event["type"]) == "response_item", state == nil, action == nil,
                      kind == "function_call" || kind == "custom_tool_call" {
                action = activity[string(payload["name"])] ?? ""
            }
            return state != nil && !info.isEmpty
        }
        let status = state ?? (now - at * 1000 < 120000 ? "Active" : "Recent")
        let last = row(info["last_token_usage"])
        return Session(provider: "Codex", id: id, cwd: string(r["cwd"]), updated: at * 1000,
                       status: status, name: string(r["name"]), recorded: string(r["git_branch"]),
                       action: ["Working","Active"].contains(status) ? (action ?? "") : "",
                       context: number(last["total_tokens"]), limit: number(info["model_context_window"]),
                       output: number(last["output_tokens"]),
                       total: number(row(info["total_token_usage"])["total_tokens"]) ?? number(r["tokens_used"]))
    }
}

// The executable and AppleScript constants are fixed. Only validated pane
// identities go into argv. No process arguments, environment or window titles.
func capture(_ command: String, _ arguments: [String], seconds: Double = 0.25) -> String? {
    let proc = Process(), pipe = Pipe()
    proc.executableURL = URL(fileURLWithPath: command)
    proc.arguments = arguments
    proc.standardOutput = pipe
    proc.standardInput = FileHandle.nullDevice
    proc.standardError = FileHandle.nullDevice
    if command == "/bin/ps" { proc.environment = ["TZ":"UTC", "LC_ALL":"C"] }
    do { try proc.run() } catch { return nil }
    DispatchQueue.global().asyncAfter(deadline: .now() + seconds) {
        if proc.isRunning { proc.terminate() }
    }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    proc.waitUntilExit()
    guard proc.terminationStatus == 0, data.count <= 262144 else { return nil }
    return String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
}

func live(_ pid: Int, _ started: String) -> Bool {
    guard pid > 0, pid <= Int(Int32.max), kill(Int32(pid), 0) == 0 else { return false }
    guard !started.isEmpty else { return true }
    guard let actual = capture("/bin/ps", ["-p", String(pid), "-o", "lstart="]) else { return false }
    if started == actual { return true }
    let parser = DateFormatter()
    parser.locale = Locale(identifier: "en_US_POSIX")
    parser.timeZone = TimeZone(secondsFromGMT: 0)
    parser.dateFormat = "EEE MMM d HH:mm:ss yyyy"
    guard let date = parser.date(from: actual) else { return false }
    return date == ISO8601DateFormatter().date(from: started)
}

func jsonFiles(_ dir: String) -> [String] {
    let names = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
    return Array(names.filter { $0.hasSuffix(".json") }.sorted().prefix(256))
}

func claude() -> [Session] {
    let base = home + "/.claude"
    let statuses = ["idle":"Idle", "working":"Working", "busy":"Working", "running":"Working",
                    "waiting":"Waiting", "blocked":"Waiting", "waiting_for_input":"Waiting"]
    let sessions = jsonFiles(base + "/sessions").compactMap { name -> Session? in
        let item = parse(readFile(base + "/sessions/" + name, limit: 32768))
        let id = string(item["sessionId"]), cwd = string(item["cwd"])
        guard cwd.hasPrefix("/"), matches(id, #"\A[0-9a-fA-F-]{36}\z"#),
              let pid = number(item["pid"]), live(pid, string(item["procStart"])) else { return nil }
        return Session(provider: "Claude Code", id: id, cwd: cwd, updated: number(item["updatedAt"]) ?? 0,
                       status: statuses[string(item["status"])] ?? "Open", name: string(item["name"]))
    }.sorted { $0.updated > $1.updated }
    return sessions.prefix(12).map { initial in
        var s = initial, snapshot = false
        let folder = s.cwd.replacingOccurrences(of: "[^a-zA-Z0-9]", with: "-", options: .regularExpression)
        let root = base + "/projects"
        events(root, root + "/" + folder + "/" + s.id + ".jsonl") { event in
            let kind = string(event["type"])
            if kind == "cost-state" && !snapshot {
                snapshot = true
                var total = 0
                for model in row(event["modelUsage"]).values {
                    for key in ["inputTokens","outputTokens","cacheReadInputTokens","cacheCreationInputTokens"] {
                        total += number(row(model)[key]) ?? 0
                        if total >= (1 << 53) { return false }
                    }
                }
                if total > 0 { s.total = total }
            }
            let message = row(event["message"]), usage = row(message["usage"])
            guard kind == "assistant", !usage.isEmpty else { return false }
            let keys = ["input_tokens","cache_creation_input_tokens","cache_read_input_tokens"]
            let inputs = keys.compactMap { number(usage[$0]) }
            if !inputs.isEmpty { s.context = inputs.reduce(0, +) }
            s.output = number(usage["output_tokens"])
            if let input = s.context, let output = s.output { s.lastTurn = input + output }
            s.recorded = string(event["gitBranch"])
            if s.status == "Working", let parts = message["content"] as? [Row],
               let part = parts.last(where: { string($0["type"]) == "tool_use" }) {
                s.action = activity[string(part["name"])] ?? ""
            }
            return true
        }
        return s
    }
}

func openCodeTotal(_ tokens: Row) -> Int? {
    if let total = number(tokens["total"]) { return total }
    let cache = row(tokens["cache"])
    let parts = [tokens["input"],tokens["output"],tokens["reasoning"],cache["read"],cache["write"]]
    let counts = parts.compactMap(number)
    return counts.count == parts.count ? counts.reduce(0, +) : nil
}

// OpenCode's local SQLite layout. Only pull counters for the last assistant
// message. It does not publish a window limit or cumulative token total here.
func opencode() -> [Session] {
    let sql = """
    WITH recent AS (SELECT id, directory, time_updated FROM session
                    WHERE time_archived IS NULL AND parent_id IS NULL AND time_updated >= ?
                    ORDER BY time_updated DESC LIMIT 8)
    SELECT id, directory, time_updated,
      (SELECT json_extract(data, '$.tokens') FROM message WHERE session_id = recent.id
        AND json_valid(data) AND json_extract(data,'$.role') = 'assistant'
        ORDER BY time_created DESC, id DESC LIMIT 1) AS counters
    FROM recent
    """
    let path = (env["XDG_DATA_HOME"] ?? (home + "/.local/share")) + "/opencode/opencode.db"
    return query(path, sql, since: now - 86400000).compactMap { r in
        let id = string(r["id"])
        guard !id.isEmpty, let at = number(r["time_updated"]) else { return nil }
        let tokens = parse(Data(string(r["counters"]).utf8)), cache = row(tokens["cache"])
        let input = number(tokens["input"]).map {
            $0 + (number(cache["read"]) ?? 0) + (number(cache["write"]) ?? 0)
        }
        return Session(provider: "OpenCode", id: id, cwd: string(r["directory"]), updated: at,
                       status: now - at < 120000 ? "Active" : "Recent",
                       context: input, output: number(tokens["output"]), lastTurn: openCodeTotal(tokens))
    }
}

let listScript = """
set separatorChar to ASCII character 9
if application "Ghostty" is not running then return ""
tell application "Ghostty"
  set resultText to ""
  repeat with pane in terminals
    try
      set sid to id of pane as text
      set processID to pid of pane as text
      set ttyName to tty of pane as text
      set cwd to working directory of pane as text
      if cwd contains linefeed or cwd contains return or cwd contains tab then set cwd to ""
      set resultText to resultText & sid & separatorChar & processID & separatorChar & ttyName & separatorChar & cwd & linefeed
    end try
  end repeat
  return resultText
end tell
"""

let ghosttyScript = """
on run argv
  set targetID to item 1 of argv
  set expectedPID to item 2 of argv
  if application "Ghostty" is not running then error "Session closed"
  tell application "Ghostty"
    set targetPane to terminal id targetID
    if (id of targetPane as text) is not targetID then error "Session closed"
    if (pid of targetPane as text) is not expectedPID then error "Session changed"
    focus targetPane
    activate
  end tell
end run
"""

let terminalScript = """
on run argv
  set targetTTY to item 1 of argv
  if application "Terminal" is not running then error "Session closed"
  tell application "Terminal"
    repeat with win in windows
      repeat with pane in tabs of win
        if tty of pane is targetTTY then
          set selected tab of win to pane
          set miniaturized of win to false
          set index of win to 1
          activate
          return
        end if
      end repeat
    end repeat
  end tell
  error "Session closed"
end run
"""

let ttyPattern = #"\A/dev/ttys[0-9]{1,6}\z"#
let surfacePattern = #"\A[a-zA-Z0-9_-]{1,75}\z"#
func pidValue(_ text: String) -> Int? {
    guard let n = Int32(text), n > 0, String(n) == text else { return nil }
    return Int(n)
}

struct Pane {
    let id: String, tty: String, pid: Int, project: String
    var cwd = "", agent = ""
    var ghostty: Bool { id.hasPrefix("g:") }
}

func panes() -> [Pane] {
    var list: [Pane] = []
    if env["BLOOD_THING_GHOSTTY"] == "1",
       capture("/usr/bin/pgrep", ["-x", "ghostty"]) != nil,
       let raw = capture("/usr/bin/osascript", ["-e", listScript], seconds: 0.85) {
        for line in raw.split(separator: "\n").prefix(64) {
            let fields = line.split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
            guard (3...4).contains(fields.count), matches(fields[0], surfacePattern),
                  let pid = pidValue(fields[1]), matches(fields[2], ttyPattern) else { continue }
            let cwd = fields.count == 4 ? fields[3] : ""
            list.append(Pane(id: "g:" + fields[0] + ":" + fields[1], tty: fields[2],
                             pid: pid, project: basename(cwd), cwd: cwd))
        }
    }
    for name in jsonFiles(local + "/sessions") where matches(name, #"\A[0-9]+\.json\z"#) {
        guard list.count < 64 else { break }
        let data = privateJSON(local + "/sessions/" + name)
        let tty = string(data["tty"]), agent = string(data["command"])
        guard matches(tty, ttyPattern), labels[agent] != nil, let pid = number(data["pid"]),
              pid > 0, pid <= Int(Int32.max) else { continue }
        list.append(Pane(id: "t:" + basename(tty) + ":\(pid)", tty: tty, pid: pid,
                         project: string(data["project"]), agent: agent))
    }
    return list
}

struct TaskInfo {
    let pid: Int, parent: Int, tty: String, name: String
}
func processes(_ ttys: [String]) -> [Int:TaskInfo] {
    let names = Set(ttys.map(basename)).sorted().joined(separator: ",")
    guard !names.isEmpty, let lines = capture("/bin/ps", ["-t", names, "-o", "pid=,ppid=,tty=,comm="]) else { return [:] }
    var table: [Int:TaskInfo] = [:]
    for line in lines.split(separator: "\n") {
        let fields = line.split(separator: " ", maxSplits: 3).map(String.init)
        guard fields.count == 4, let pid = pidValue(fields[0]), let parent = Int(fields[1]) else { continue }
        let name = basename(fields[3].trimmingCharacters(in: .whitespaces)).lowercased()
        table[pid] = TaskInfo(pid: pid, parent: parent, tty: "/dev/" + fields[2], name: name)
    }
    return table
}
func ancestors(_ table: [Int:TaskInfo], _ child: Int, _ tty: String) -> [TaskInfo] {
    var current = child, chain: [TaskInfo] = []
    while chain.count < 12, let item = table[current], item.tty == tty {
        chain.append(item)
        current = item.parent
    }
    return chain
}

func terminals() -> [Row] {
    let list = panes(), table = processes(list.map(\.tty))
    var seen = Set<String>()
    return list.compactMap { pane -> Row? in
        guard seen.insert(pane.id).inserted, pane.ghostty || table[pane.pid]?.tty == pane.tty else { return nil }
        let agent = table.values.first { proc in
            labels[proc.name] != nil && proc.tty == pane.tty &&
            ancestors(table, proc.pid, pane.tty).contains { $0.pid == pane.pid }
        }
        let host = pane.ghostty ? "Ghostty" : "Terminal", ref = branch(pane.cwd)
        let name = safe(pane.project, 38)
        let shortTTY = basename(pane.tty)
        var metrics = [shortTTY]
        if let agent {
            let data = privateJSON(local + "/relay/" + shortTTY + ".json")
            if number(data["pid"]) == agent.pid, string(data["provider"]) == agent.name,
               let stamp = number(data["at"]), (0...300000).contains(now - stamp) {
                if let pct = number(data["context"]), pct <= 100 { metrics.append("\(pct)% context") }
                if let count = number(data["tokens"]) { metrics.append(grouped(count) + " tokens") }
            }
        }
        return ["id":pane.id, "label":labels[agent?.name ?? pane.agent] ?? host,
                "title": name.isEmpty ? host : name, "command":true, "status": host,
                "subtitle":ref.isEmpty ? host + " · " + shortTTY : "Branch · " + ref,
                "description":"\(host) · \(shortTTY) · PID \(pane.pid)", "metrics":metrics]
    }
}

func focus(_ id: String) -> Bool {
    let fields = id.components(separatedBy: ":")
    guard fields.count == 3, matches(fields[1], surfacePattern), let pid = pidValue(fields[2]) else { return false }
    if fields[0] == "g", env["BLOOD_THING_GHOSTTY"] == "1" {
        return capture("/usr/bin/osascript", ["-e", ghosttyScript, fields[1], fields[2]], seconds: 1) != nil
    }
    let tty = "/dev/" + fields[1]
    guard fields[0] == "t", matches(tty, ttyPattern), panes().contains(where: { $0.id == id }),
          processes([tty])[pid]?.tty == tty else { return false }
    return capture("/usr/bin/osascript", ["-e", terminalScript, tty], seconds: 1) != nil
}

// Receive display-only cards. The relay cannot register a terminal or make
// the local Mac execute anything. Stop showing cards if its heartbeat stops.
func remoteAgents() -> [Row] {
    guard env["DASH_LOCAL_ONLY"] != "1" else { return [] }
    let path = local + "/remote-agents.json"
    var st = stat()
    guard lstat(path, &st) == 0, (0...10).contains(now / 1000 - Int(st.st_mtimespec.tv_sec)),
          let bytes = readFile(path, limit: 65536, ownerOnly: true),
          let data = try? JSONSerialization.jsonObject(with: bytes) as? [Row] else { return [] }
    return data.prefix(24).compactMap { item -> Row? in
        let raw = string(item["id"]), provider = string(item["label"])
        guard matches(raw, #"\Aagent:[a-f0-9]{24}\z"#),
              ["Codex", "Claude Code", "OpenCode"].contains(provider),
              item["command"] as? Bool == false else { return nil }
        let metrics = (item["metrics"] as? [String] ?? []).prefix(3).map { safe($0, 18) }
        return ["id":tokenID("peer",raw), "command":false, "label":provider,
                "title":safe(string(item["title"]),48), "metrics":metrics,
                "status":"Remote · " + safe(string(item["status"]),54),
                "subtitle":safe(string(item["subtitle"]),52),
                "description":safe(string(item["description"]),56)]
    }
}

func channels(_ includeTerminals: Bool, localOnly: Bool = false) -> [Row] {
    var items: [Row] = []
    if env["BLOOD_THING_AGENTS"] == "1" {
        if !localOnly { items += remoteAgents() }
        let all = (codex() + claude() + opencode()).sorted { $0.updated > $1.updated }
        var seen = Set<String>()
        for session in all where seen.insert(tokenID(session.provider, session.id)).inserted {
            items.append(session.channel())
        }
    }
    if includeTerminals {
        items += terminals()
        if items.isEmpty {
            items.append(["id":"empty", "label":"Agent sessions", "command":false, "metrics":[String](),
                          "title":"No sessions", "subtitle":"Open a terminal to begin"])
        }
    }
    return Array(items.prefix(64))
}

func main(_ args: [String]) -> Int32 {
    guard let action = args.first, local.hasPrefix("/"), home.hasPrefix("/") else { return 2 }
    switch action {
    case "agents", "list", "local":
        guard args.count == 1,
              let data = try? JSONSerialization.data(withJSONObject: channels(action == "list", localOnly:action == "local")) else { return 1 }
        FileHandle.standardOutput.write(data)
        return 0
    case "focus":
        return args.count == 2 && focus(args[1]) ? 0 : 1
    default: return 2
    }
}

umask(0o077)
exit(main(Array(CommandLine.arguments.dropFirst())))
