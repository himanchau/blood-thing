import CryptoKit
import Foundation

// Existing Dash installs are attach-only. This transaction is limited to a
// new compatibility installation on the stock 8.9.2 Supervisor layout.
private struct StandalonePackage {
  let root: URL
  let conf, script, link, release, probe: String
  let files = [
    "blood-thing", "libwave.so", "blood-radio", "catalog.tsv", "standalone-service.sh",
    "dash-healthy",
  ]
  let tools = [
    "standalone.conf", "standalone-install.sh", "dash-release-link", "status.sh", "SHA256SUMS",
  ]

  static func digest(_ data: Data) -> String {
    SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
  }

  init(_ resources: URL) throws {
    let dir = resources.appendingPathComponent("device")
    root = dir
    func read(_ name: String) throws -> Data {
      let url = dir.appendingPathComponent(name)
      let info = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
      guard info.isRegularFile == true, info.isSymbolicLink == false else {
        throw Failure("Unsafe device package file.")
      }
      return try Data(contentsOf: url)
    }
    func verify(_ names: [String], _ file: String) throws {
      let manifest = try names.map { name in
        try Self.digest(read(name)) + "  " + name + "\n"
      }.joined()
      guard try read(file) == Data(manifest.utf8) else {
        throw Failure("The device package checksum failed. Reinstall Dash.app.")
      }
    }
    try verify(files, "SHA256SUMS")
    try verify(tools, "package.sha256")
    conf = try Self.digest(read("standalone.conf"))
    script = try Self.digest(read("standalone-install.sh"))
    link = try Self.digest(read("dash-release-link"))
    release = try Self.digest(read("SHA256SUMS"))
    probe = "set -- status \(conf) -\n" + (try String(decoding: read("status.sh"), as: UTF8.self))
  }

  var payload: [String] { files + tools.filter { $0 != "status.sh" } }
}

private struct StandaloneInstall {
  let runtime: Runtime
  let serial, adb: String
  let package: StandalonePackage

  init(_ runtime: Runtime, _ serial: String) throws {
    guard let tool = runtime.adb,
      serial.range(of: #"\A[A-Za-z0-9][A-Za-z0-9._-]{0,95}\z"#, options: .regularExpression) != nil,
      try runtime.discover() == serial
    else {
      throw Failure("Connect only the Car Thing you selected.")
    }
    self.runtime = runtime
    self.serial = serial
    adb = tool.path
    package = try StandalonePackage(runtime.resources)
  }

  func shell(_ script: String) throws -> String {
    try runtime.output(adb, ["-s", serial, "shell", script]).replacingOccurrences(
      of: "\r\n", with: "\n")
  }

  func freshSlot() throws -> String? {
    let status = try shell(package.probe)
    for slot in ["system_a", "system_b"] {
      if status == "STATUS 0 0 0 - -\nFRESH /dev/\(slot)" { return slot }
    }
    return nil
  }

  // Only the active, read-only system image receives a new drop-in. The data
  // directory must be entirely absent. This snapshot supplements the owner's
  // full firmware backup and never includes a radio key from another Mac.
  func backup(_ slot: String) throws {
    let dir = runtime.home.appendingPathComponent("Backups/\(UUID().uuidString)")
    let fm = FileManager.default
    try fm.createDirectory(
      at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    let image = dir.appendingPathComponent(slot + ".img")
    let fail = Failure(
      "Could not verify the read-only system backup. No installation was attempted.")
    guard fm.createFile(atPath: image.path, contents: nil, attributes: [.posixPermissions: 0o600])
    else {
      throw fail
    }
    let out = try FileHandle(forWritingTo: image)
    let process = runtime.task(
      adb,
      [
        "-s", serial, "exec-out",
        "dd if=/dev/\(slot) bs=4096 count=132107 2>/dev/null",
      ])
    let pipe = Pipe()
    process.standardOutput = pipe
    var verified = false
    defer {
      if process.isRunning { process.terminate() }
      try? out.close()
      if !verified { try? fm.removeItem(at: dir) }
    }
    try process.run()
    let deadline = DispatchWorkItem { if process.isRunning { process.terminate() } }
    DispatchQueue.global().asyncAfter(deadline: .now() + 300, execute: deadline)
    defer { deadline.cancel() }
    #if DASH_INSTALL_FIXTURE
      let expected = 4096
    #else
      let expected = 1_056_856 * 512
    #endif
    var count = 0
    while let chunk = try pipe.fileHandleForReading.read(upToCount: 1024 * 1024), !chunk.isEmpty {
      try Task.checkCancellation()
      count += chunk.count
      guard count <= expected else { throw fail }
      try out.write(contentsOf: chunk)
    }
    process.waitUntilExit()
    try out.synchronize()
    try out.close()
    guard count == expected, process.terminationStatus == 0 else { throw fail }
    let stored = try Data(contentsOf: image, options: .alwaysMapped)
    guard stored.count == expected else { throw fail }
    let digest = StandalonePackage.digest(stored)
    let remote = try shell("sha256sum /dev/\(slot)")
    guard
      remote.split(whereSeparator: { $0.isWhitespace }).map(String.init) == [
        digest, "/dev/" + slot,
      ]
    else {
      throw fail
    }
    let manifest = Data("\(digest)  \(slot).img\n".utf8)
    let sums = dir.appendingPathComponent("SHA256SUMS")
    try manifest.write(to: sums, options: .atomic)
    guard try Data(contentsOf: sums) == manifest else { throw fail }
    verified = true
  }

  func install() throws {
    guard let slot = try freshSlot() else {
      throw Failure("This Car Thing is not eligible for first-time setup.")
    }
    try backup(slot)
    guard try runtime.discover() == serial, try freshSlot() == slot else {
      throw Failure("The connected device or active system changed during backup.")
    }
    try Task.checkCancellation()
    let stage = try shell("umask 077; mktemp -d /var/blood-stage-XXXXXX")
    guard
      stage.range(of: #"\A/var/blood-stage-[A-Za-z0-9]{6}\z"#, options: .regularExpression) != nil
    else {
      throw Failure("The device could not reserve a private installation folder.")
    }
    let cleanup = """
      cd -P \(stage) && test "$PWD" = \(stage) && test "$(stat -c '%u:%a' .)" = 0:700 &&
      rm -f \(package.payload.joined(separator: " ")) link-current app-[0-9]*.ppm menu.ppm settings.ppm dash-boot.ppm dash-spin.ppm dash-grid.ppm &&
      cd /var && rmdir \(stage)
      """
    var cleaned = false
    defer { if !cleaned { _ = try? shell(cleanup) } }
    let paths = package.payload.map { package.root.appendingPathComponent($0).path }
    _ = try runtime.output(adb, ["-s", serial, "push"] + paths + [stage + "/"])
    let checks = """
      set -eu
      cd -P \(stage)
      test "$PWD" = \(stage)
      test "$(stat -c '%u:%a' .)" = 0:700
      sha() { sha256sum "$1" | cut -d' ' -f1; }
      test "$(sha standalone-install.sh)" = \(package.script)
      test "$(sha standalone.conf)" = \(package.conf)
      test "$(sha dash-release-link)" = \(package.link)
      test "$(sha SHA256SUMS)" = \(package.release)
      sha256sum -cs SHA256SUMS
      chmod 700 blood-thing dash-release-link
      """
    let gpu = try shell(
      checks + """

        ulimit -c 0
        XDG_RUNTIME_DIR=/run/wayland WAYLAND_DISPLAY=wayland-0 LD_LIBRARY_PATH=. timeout 25 ./blood-thing --check
        """)
    guard gpu.hasSuffix("CHECKED\nCLOSED") else {
      throw Failure("The offscreen display check failed. Startup is unchanged.")
    }
    try Task.checkCancellation()
    do {
      let result = try shell(
        checks
          + "\n/bin/sh standalone-install.sh install \(package.conf) \(package.release) /dev/\(slot)"
      )
      guard result == "COMMITTED",
        try shell(package.probe) == "STATUS 1 0 0 \(package.release) -",
        try shell("cd -P /var/blood-thing/current && sha256sum -cs SHA256SUMS && echo VERIFIED")
          == "VERIFIED"
      else { throw Failure("Installation could not be verified.") }
      _ = try shell(cleanup)
      cleaned = true
    } catch {
      throw Failure(
        "Installation could not be confirmed. Keep USB power connected and check standalone status and the read-only system mount before restarting."
      )
    }
  }
}

extension Runtime {
  func standaloneAvailable(_ serial: String) throws -> Bool {
    try StandaloneInstall(self, serial).freshSlot() != nil
  }

  func installStandalone(_ serial: String) throws {
    try StandaloneInstall(self, serial).install()
  }
}
