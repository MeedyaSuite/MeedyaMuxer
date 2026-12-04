// Draw the DMG window's background: an arrow from the app to Applications and two lines of text (D-145).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Run at build time by tools/make_dmg.zsh: swift tools/dmg_background.swift FOLDER. It draws into bitmaps and opens no
// window. Writes background.png (660 x 400) and background@2x.png.

import AppKit

let words = "Drag MeedyaMuxer onto Applications, then open it.\n"
    + "It offers to move into the MeedyaSuite folder in Applications. You can also open it here: it offers to install itself."

func draw(scale: CGFloat, to path: String) throws {
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(660 * scale), pixelsHigh: Int(400 * scale),
                                        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else {
        throw CocoaError(.fileWriteUnknown)
    }
    bitmap.size = NSSize(width: 660, height: 400)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    NSColor(calibratedWhite: 0.97, alpha: 1).setFill()
    NSRect(x: 0, y: 0, width: 660, height: 400).fill()
    // The icons sit at 200 points from the top, which is 200 from the bottom of a 400 point window.
    let arrow = NSBezierPath()
    arrow.lineWidth = 6
    arrow.lineCapStyle = .round
    arrow.move(to: NSPoint(x: 262, y: 200))
    arrow.line(to: NSPoint(x: 398, y: 200))
    arrow.move(to: NSPoint(x: 380, y: 216))
    arrow.line(to: NSPoint(x: 398, y: 200))
    arrow.line(to: NSPoint(x: 380, y: 184))
    NSColor(calibratedWhite: 0.45, alpha: 1).setStroke()
    arrow.stroke()
    let style = NSMutableParagraphStyle()
    style.alignment = .center
    style.paragraphSpacing = 4
    (words as NSString).draw(in: NSRect(x: 40, y: 20, width: 580, height: 74), withAttributes: [
        .font: NSFont.systemFont(ofSize: 13, weight: .medium),
        .foregroundColor: NSColor(calibratedWhite: 0.15, alpha: 1), .paragraphStyle: style])
    NSGraphicsContext.restoreGraphicsState()
    guard let png = bitmap.representation(using: .png, properties: [:]) else { throw CocoaError(.fileWriteUnknown) }
    try png.write(to: URL(fileURLWithPath: path))
}

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write(Data("Usage: dmg_background.swift FOLDER\n".utf8))
    exit(2)
}
let folder = CommandLine.arguments[1]
try draw(scale: 1, to: folder + "/background.png")
try draw(scale: 2, to: folder + "/background@2x.png")
