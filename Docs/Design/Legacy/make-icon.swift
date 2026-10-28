import AppKit

// An authored vector mark: a voice ribbon resting in a luminous dock.
let size = 1024.0
let image = NSImage(size: NSSize(width: size, height: size))
func color(_ hex: UInt32, _ alpha: CGFloat = 1) -> NSColor {
  NSColor(srgbRed: CGFloat((hex >> 16) & 255) / 255, green: CGFloat((hex >> 8) & 255) / 255,
          blue: CGFloat(hex & 255) / 255, alpha: alpha)
}
func gradient(_ colors: [NSColor], _ path: NSBezierPath, _ angle: CGFloat) {
  NSGradient(colors: colors)!.draw(in: path, angle: angle)
}
func stroke(_ path: NSBezierPath, _ width: CGFloat, _ shade: NSColor) {
  path.lineWidth = width
  path.lineCapStyle = .round
  path.lineJoinStyle = .round
  shade.setStroke()
  path.stroke()
}
image.lockFocus()
let tile = NSBezierPath(roundedRect: NSRect(x: 46, y: 46, width: 932, height: 932), xRadius: 211, yRadius: 211)
NSGraphicsContext.saveGraphicsState()
let tileShadow = NSShadow()
tileShadow.shadowColor = color(0x001A28, 0.24)
tileShadow.shadowBlurRadius = 24
tileShadow.shadowOffset = NSSize(width: 0, height: -13)
tileShadow.set()
color(0x08636D).setFill()
tile.fill()
NSGraphicsContext.restoreGraphicsState()
gradient([color(0x073D50), color(0x087E86), color(0x68D6D0)], tile, 72)
NSGraphicsContext.saveGraphicsState()
tile.addClip()
let context = NSGraphicsContext.current!.cgContext
let colorSpace = CGColorSpaceCreateDeviceRGB()
let glow = CGGradient(colorsSpace: colorSpace, colors: [color(0xC0FFF0, 0.28).cgColor, color(0xC0FFF0, 0).cgColor] as CFArray, locations: [0, 1])!
context.drawRadialGradient(glow, startCenter: CGPoint(x: 740, y: 990), startRadius: 0, endCenter: CGPoint(x: 740, y: 990), endRadius: 900, options: [])
let bloom = CGGradient(colorsSpace: colorSpace, colors: [color(0x00BBAE, 0.18).cgColor, color(0x00BBAE, 0).cgColor] as CFArray, locations: [0, 1])!
context.drawRadialGradient(bloom, startCenter: CGPoint(x: 140, y: 80), startRadius: 0, endCenter: CGPoint(x: 140, y: 80), endRadius: 700, options: [])
NSGraphicsContext.restoreGraphicsState()
stroke(NSBezierPath(roundedRect: NSRect(x: 48, y: 48, width: 928, height: 928), xRadius: 209, yRadius: 209), 2, color(0xD4FFF5, 0.26))

// A single continuous ceramic ribbon gives the mark its V silhouette.
let ribbon = NSBezierPath()
ribbon.move(to: NSPoint(x: 278, y: 675))
ribbon.curve(to: NSPoint(x: 413, y: 389), controlPoint1: NSPoint(x: 330, y: 587), controlPoint2: NSPoint(x: 363, y: 459))
ribbon.curve(to: NSPoint(x: 519, y: 389), controlPoint1: NSPoint(x: 444, y: 344), controlPoint2: NSPoint(x: 489, y: 344))
ribbon.curve(to: NSPoint(x: 695, y: 711), controlPoint1: NSPoint(x: 581, y: 478), controlPoint2: NSPoint(x: 624, y: 626))
NSGraphicsContext.saveGraphicsState()
let cast = NSShadow()
cast.shadowColor = color(0x002E40, 0.45)
cast.shadowBlurRadius = 24
cast.shadowOffset = NSSize(width: 9, height: -18)
cast.set()
stroke(ribbon, 113, color(0xC3E8E3))
NSGraphicsContext.restoreGraphicsState()
NSGraphicsContext.saveGraphicsState()
ribbon.lineWidth = 109
ribbon.lineCapStyle = .round
ribbon.lineJoinStyle = .round
let ribbonOutline = ribbon.cgPath.copy(strokingWithWidth: 109, lineCap: .round, lineJoin: .round, miterLimit: 10)
NSGraphicsContext.current!.cgContext.addPath(ribbonOutline)
NSGraphicsContext.current!.cgContext.clip()
NSGradient(colors: [color(0xA8D8D5), color(0xF7FFFB), color(0xFFFFFF)])!.draw(in: NSRect(x: 0, y: 0, width: 1024, height: 1024), angle: 76)
NSGraphicsContext.restoreGraphicsState()
// Two small sonic echoes preserve legibility at Dock size.
for (x, y, height) in [(748.0, 418.0, 124.0), (823.0, 450.0, 60.0)] {
  let echo = NSBezierPath(roundedRect: NSRect(x: x, y: y, width: 35, height: height), xRadius: 17.5, yRadius: 17.5)
  gradient([color(0xC5F5EB, 0.82), color(0xFFFFFF)], echo, 90)
}
let dock = NSBezierPath()
dock.move(to: NSPoint(x: 295, y: 251))
dock.curve(to: NSPoint(x: 729, y: 251), controlPoint1: NSPoint(x: 407, y: 219), controlPoint2: NSPoint(x: 615, y: 219))
stroke(dock, 13, color(0xB7FFF0, 0.40))
image.unlockFocus()
let representation = NSBitmapImageRep(data: image.tiffRepresentation!)!
let png = representation.representation(using: .png, properties: [:])!
try png.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
