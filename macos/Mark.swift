import AppKit

enum Mark {
  static let accent = NSColor(srgbRed: 1, green: 0.22, blue: 0.24, alpha: 1)
  static func eyes(_ rect: NSRect, color: NSColor) {
    color.setFill()
    for i in [0.0, 0.46] {
      let path = NSBezierPath()
      let x = rect.minX + i * rect.width
      path.move(to: NSPoint(x: x, y: rect.minY))
      path.line(to: NSPoint(x: x + rect.width * 0.29, y: rect.maxY))
      path.line(to: NSPoint(x: x + rect.width * 0.54, y: rect.maxY))
      path.line(to: NSPoint(x: x + rect.width * 0.25, y: rect.minY))
      path.close()
      path.fill()
    }
  }
  static func menu() -> NSImage {
    let icon = NSImage(size: NSSize(width: 16, height: 16), flipped: false) { _ in
      eyes(NSRect(x: 0, y: 2, width: 16, height: 12), color: .black)
      return true
    }
    icon.isTemplate = true
    return icon
  }
  static func dial(_ size: CGFloat, tile: Bool = false) -> NSImage {
    NSImage(size: NSSize(width: size, height: size), flipped: false) { r in
      if tile {
        let box = r.insetBy(dx: size * 0.085, dy: size * 0.085)
        let path = NSBezierPath(roundedRect: box, xRadius: size * 0.18, yRadius: size * 0.18)
        NSGradient(
          starting: NSColor(white: 0.155, alpha: 1), ending: NSColor(white: 0.025, alpha: 1))?.draw(
            in: path, angle: -90)
      }
      let d = size * (tile ? 0.61 : 0.91)
      let ring = NSBezierPath(
        ovalIn: NSRect(x: (size - d) / 2, y: (size - d) / 2, width: d, height: d))
      accent.setStroke()
      ring.lineWidth = d * 0.074
      ring.stroke()
      eyes(
        NSRect(x: size / 2 - d * 0.275, y: size / 2 - d * 0.175, width: d * 0.55, height: d * 0.35),
        color: .white)
      return true
    }
  }
}
