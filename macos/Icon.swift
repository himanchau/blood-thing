// Build tool only. Generate the Finder icon at Retina and standard sizes.
import AppKit

@main enum Icon {
  static func main() throws {
    for size in [16, 32, 128, 256, 512] {
      for scale in [1, 2] {
        let w = size * scale
        let image = Mark.dial(CGFloat(w), tile: true)
        let bitmap = NSBitmapImageRep(
          bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: w, bitsPerSample: 8,
          samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
          bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        image.draw(in: NSRect(x: 0, y: 0, width: w, height: w))
        NSGraphicsContext.restoreGraphicsState()
        let path =
          CommandLine.arguments[1] + "/icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        try bitmap.representation(using: .png, properties: [:])!.write(
          to: URL(fileURLWithPath: path))
      }
    }
  }
}
