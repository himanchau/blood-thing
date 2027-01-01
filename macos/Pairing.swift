import CryptoKit
import Foundation
import Security

extension Runtime {
  var radio: URL { home.appendingPathComponent("radio.json") }
  var clip: URL { home.appendingPathComponent("cast.url") }
  var usesDirectUSB: Bool { adb?.lastPathComponent == "dash-usb" }
  private func hex(_ bytes: some Sequence<UInt8>) -> String {
    bytes.map { String(format: "%02x", $0) }.joined()
  }

  // Explicit local import is useful when upgrading a checkout on the same Mac.
  // Ignore legacy executable paths and never send a pairing over the network.
  func importPairing(_ file: URL, for serial: String) throws {
    let invalid = Failure("Choose a private radio.json from the checkout paired to this Car Thing.")
    let fd = open(file.path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK)
    guard fd >= 0 else { throw invalid }
    defer { close(fd) }
    var meta = stat()
    guard fstat(fd, &meta) == 0, (meta.st_mode & S_IFMT) == S_IFREG,
      meta.st_uid == getuid(), meta.st_mode & 0o077 == 0, meta.st_nlink == 1,
      meta.st_size > 0, meta.st_size <= 4096
    else { throw invalid }
    var bytes = [UInt8](repeating: 0, count: Int(meta.st_size))
    guard read(fd, &bytes, Int(meta.st_size)) == meta.st_size,
      let value = try? JSONSerialization.jsonObject(with: Data(bytes)) as? [String: Any],
      let unit = value["unit"] as? String, unit == hex(SHA256.hash(data: Data(serial.utf8))),
      let key = value["key"] as? String,
      key.range(of: #"\A[a-f0-9]{64}\z"#, options: .regularExpression) != nil,
      let address = value["address"] as? String, validAddress(address)
    else { throw invalid }
    try JSONSerialization.data(withJSONObject: ["unit": unit, "address": address, "key": key])
      .write(to: radio, options: .atomic)
  }

  private func validAddress(_ s: String) -> Bool {
    s.range(of: #"\A[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}\z"#, options: .regularExpression) != nil
      && s != "00:00:00:00:00:00" && s.uppercased() != "FF:FF:FF:FF:FF:FF"
  }

  // Pairing uses a new secret only after a separate, explicit user confirmation.
  // No secret in argv. Only the hash travels in shell commands.
  func pairBluetooth(_ id: String) throws {
    guard let adb, !usesDirectUSB else {
      throw Failure("Use USB Compatibility for Bluetooth setup.")
    }
    try verify(id)
    func usb(_ args: [String]) throws -> String {
      try output(adb.path, ["-s", id] + args)
    }
    func shell(_ cmd: String) throws -> String { try usb(["shell", cmd]) }
    let response = try shell(
      "gdbus call --system --dest org.bluez --object-path /org/bluez/hci0 --method org.freedesktop.DBus.Properties.Get org.bluez.Adapter1 Address"
    )
    let addresses = response.components(separatedBy: "'").filter(validAddress)
    guard addresses.count == 1 else {
      throw Failure("The Car Thing Bluetooth adapter is unavailable.")
    }
    var key = [UInt8](repeating: 0, count: 32)
    guard SecRandomCopyBytes(kSecRandomDefault, 32, &key) == errSecSuccess else {
      throw Failure("Bluetooth setup stopped.")
    }
    let temp = home.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(
      at: temp, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
    defer { try? FileManager.default.removeItem(at: temp) }
    let file = temp.appendingPathComponent("key")
    try Data(key).write(to: file, options: .atomic)
    let pending = temp.appendingPathComponent("radio.json")
    try JSONSerialization.data(withJSONObject: [
      "key": hex(key), "address": addresses[0].uppercased(),
      "unit": hex(SHA256.hash(data: Data(id.utf8))),
    ]).write(to: pending, options: .atomic)
    let base = """
      set -eu
      umask 077
      cd /var/blood-thing
      test ! -L /var/blood-thing
      test "$(stat -c '%u:%a' .)" = 0:700
      test ! -L bridge.key
      if test -e bridge.key; then
        test -f bridge.key && test "$(stat -c '%u:%a:%s:%h' bridge.key)" = 0:600:32:1 || exit 1
      fi
      """
    let stage = try shell(base + "\nmktemp -d /var/blood-thing/pair-XXXXXX")
    guard
      stage.range(of: #"\A/var/blood-thing/pair-[A-Za-z0-9]{6}\z"#, options: .regularExpression)
        != nil
    else {
      throw Failure("Could not create a private pairing directory.")
    }
    defer { _ = try? shell("rm -f \(stage)/key; rmdir \(stage)") }
    _ = try usb(["push", file.path, stage + "/key"])
    let digest = hex(SHA256.hash(data: Data(key)))
    let script = """
      \(base)
      test ! -L \(stage)/key
      test -f \(stage)/key
      chmod 600 \(stage)/key
      test "$(stat -c '%u:%a:%s:%h' \(stage)/key)" = 0:600:32:1
      test "$(sha256sum \(stage)/key | cut -d' ' -f1)" = \(digest)
      trap 'timeout 15 supervisorctl start blood-thing >/dev/null' EXIT
      timeout 15 supervisorctl stop blood-thing >/dev/null
      (
        exec 9>/run/blood-thing-service.lock
        flock -w 12 9
        mv -Tf \(stage)/key bridge.key
        sync
        test "$(sha256sum bridge.key | cut -d' ' -f1)" = \(digest)
      )
      echo PAIRED
      """
    guard try shell(script) == "PAIRED", rename(pending.path, radio.path) == 0 else {
      throw Failure("Could not confirm Bluetooth pairing. Reconnect over USB and try again.")
    }
  }
}
