import AppKit
import Foundation
let directory=URL(fileURLWithPath:CommandLine.arguments[1])
try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:true)
for index in 0..<3 {
  let bitmap=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:1280,pixelsHigh:720,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
  let context=NSGraphicsContext(bitmapImageRep:bitmap)!
  NSGraphicsContext.saveGraphicsState();NSGraphicsContext.current=context
  NSColor(calibratedRed:0.07,green:0.13,blue:0.2,alpha:1).setFill();NSRect(x:0,y:0,width:1280,height:720).fill()
  let texts=["Hello, welcome to VoiceDock.","这是本地画面字幕识别测试。","Series video subtitle review."]
  let text=texts[index] as NSString
  let attrs:[NSAttributedString.Key:Any]=[.font:NSFont.systemFont(ofSize:42,weight:.semibold),.foregroundColor:NSColor.white]
  let width=text.size(withAttributes:attrs).width
  text.draw(at:NSPoint(x:(1280-width)/2,y:65),withAttributes:attrs)
  ("TEST FIXTURE · EPISODE \(index+1)" as NSString).draw(at:NSPoint(x:80,y:560),withAttributes:[.font:NSFont.systemFont(ofSize:30),.foregroundColor:NSColor.cyan])
  NSGraphicsContext.restoreGraphicsState()
  try bitmap.representation(using:.png,properties:[:])!.write(to:directory.appendingPathComponent("frame-\(index).png"))
  try bitmap.representation(using:.jpeg,properties:[.compressionFactor:0.98])!.write(to:directory.appendingPathComponent("frame-\(index).jpg"))
}
