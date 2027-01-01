import AppKit
import ApplicationServices

// Only inspect Chrome's own toolbar and media dialog on an explicit cast.
// Never traverse page content, inject scripts, activate a tab or send keystrokes.
enum ChromePiP {
  static func supports(_ bundle: String) -> Bool {
    ["com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.canary"].contains(bundle)
  }

  static func normalize(_ value: String) -> String {
    value.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
  }

  // Chrome's en and en_GB builds differ in punctuation. Match complete
  // Chrome UI labels only, never text from a webpage or a tab title.
  static func mediaButton(_ label: String) -> Bool {
    switch normalize(label).lowercased() {
    case "control your music, videos, and more", "control your music, videos and more",
         "media controls", "global media controls": return true
    default: return false
    }
  }

  struct Card {
    var labels = [String]()
    var enter = [Int]()
    var otherPlayers = 0

    func target(_ title: String) -> Int? {
      guard enter.count == 1, otherPlayers == 0,
        labels.contains(normalize(title)),
        labels.contains(where: { ["youtube.com", "www.youtube.com", "m.youtube.com"].contains($0.lowercased()) })
      else { return nil }
      return enter.first
    }
  }

  private static func attribute(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
    return value
  }

  private static func text(_ element: AXUIElement, _ key: String) -> String {
    normalize(attribute(element, key) as? String ?? "")
  }

  private static func inspect(_ root: AXUIElement, toolbar: Bool) -> (Card, [AXUIElement]) {
    var result = Card(), buttons = [AXUIElement]()
    var budget = 500
    let deadline = ProcessInfo.processInfo.systemUptime + 0.45
    func visit(_ item: AXUIElement, _ depth: Int) {
      guard depth < 20, budget > 0, ProcessInfo.processInfo.systemUptime < deadline else {
        budget = 0
        return
      }
      budget -= 1
      let role = text(item, kAXRoleAttribute)
      switch role {
      case "AXStaticText" where !toolbar:
        let value = text(item, kAXValueAttribute)
        result.labels.append(value.isEmpty ? text(item, kAXTitleAttribute) : value)
      case "AXButton", "AXPopUpButton", "AXMenuButton":
        let labels = [kAXTitleAttribute, kAXDescriptionAttribute, kAXHelpAttribute].map {
          text(item, $0).lowercased()
        }
        let matched = toolbar ? labels.contains(where: mediaButton) :
          labels.contains("enter picture-in-picture") || labels.contains("enter picture in picture")
        if matched {
          result.enter.append(buttons.count)
          buttons.append(item)
        } else if labels.contains("exit picture-in-picture") || labels.contains("exit picture in picture") {
          result.otherPlayers += 1
        }
      case "AXWebArea", "AXTextField", "AXTextArea", "AXLink", "AXTabGroup", "AXMenuBar", "AXMenu",
           "AXStaticText", "AXImage", "AXRadioButton", "AXList", "AXTable", "AXOutline":
        return
      default:
        let children = attribute(item, kAXChildrenAttribute) as? [AXUIElement] ?? []
        for child in children where budget > 0 { visit(child, depth + 1) }
      }
    }
    visit(root, 0)
    return budget > 0 ? (result, buttons) : (Card(), [])
  }

  static func open(_ player: YouTubeControl) async -> Bool {
    guard supports(player.bundle), AXIsProcessTrusted(), CGPreflightScreenCaptureAccess(),
      NSRunningApplication(processIdentifier: player.pid)?.bundleIdentifier == player.bundle
    else { return false }
    let chrome = AXUIElementCreateApplication(player.pid)
    AXUIElementSetMessagingTimeout(chrome, 0.15)
    func windows() -> [AXUIElement] {
      attribute(chrome, kAXWindowsAttribute) as? [AXUIElement] ?? []
    }
    let initial = windows()
    guard let main = initial.first(where: { attribute($0, kAXMainAttribute) as? Bool == true })
      ?? initial.first else { return false }
    let (_, buttons) = inspect(main, toolbar: true)
    guard buttons.count == 1,
      AXUIElementPerformAction(buttons[0], kAXPressAction as CFString) == .success else { return false }
    for _ in 0..<6 {
      try? await Task.sleep(for: .milliseconds(80))
      guard !Task.isCancelled else { return false }
      let dialogs = windows().filter { candidate in !initial.contains(where: { CFEqual($0, candidate) }) }
      guard dialogs.count <= 1 else { return false }
      let (card, controls) = inspect(dialogs.first ?? main, toolbar: false)
      guard let index = card.target(player.title) else {
        if controls.count > 1 { return false }
        continue
      }
      guard let fresh = await YouTubeControl.current(), player.sameItem(as: fresh),
        !Task.isCancelled else { return false }
      return AXUIElementPerformAction(controls[index], kAXPressAction as CFString) == .success
    }
    return false
  }
}
