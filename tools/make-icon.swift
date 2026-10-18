import AppKit
let size=1024.0
let image=NSImage(size:NSSize(width:size,height:size))
image.lockFocus()
NSColor(calibratedRed:0.16,green:0.37,blue:0.34,alpha:1).setFill()
NSBezierPath(roundedRect:NSRect(x:35,y:35,width:954,height:954),xRadius:220,yRadius:220).fill()
NSColor(calibratedRed:0.94,green:0.95,blue:0.91,alpha:1).setFill()
let heights:[Double]=[94,188,324,450,570,450,324,188,94]
for (i,height) in heights.enumerated(){NSBezierPath(roundedRect:NSRect(x:214+Double(i)*68,y:512-height/2,width:36,height:height),xRadius:18,yRadius:18).fill()}
image.unlockFocus()
let data=NSBitmapImageRep(data:image.tiffRepresentation!)!.representation(using:.png,properties:[:])!
try data.write(to:URL(fileURLWithPath:CommandLine.arguments[1]))
