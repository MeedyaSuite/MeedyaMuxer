// Draw the DMG window's background: an arrow from the app to Applications and two lines of text (D-145).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Run at build time by tools/make_dmg.zsh: swift tools/dmg_background.swift FOLDER. It draws into bitmaps and opens no
// window. Writes background.png (660 x 400) and background@2x.png.
// How it fits: tools/make_dmg.zsh calls this once per release build before dmgbuild runs; tools/dmg_settings.py then
// names background.png as the window picture (dmgbuild pairs it with background@2x.png for Retina screens) and places the
// app icon and the Applications shortcut at the same y position as the arrow drawn here (icon_locations y = 150).
// Keep the 660 x 400 size, the icon row and the arrow's x range (262 to 398, between the two icons at x 170 and 490)
// in step with dmg_settings.py. Exit status 2 means a wrong command line; a drawing or write error is thrown and ends
// the script with a non-zero status. AppKit drawing and bitmaps: https://developer.apple.com/documentation/appkit

// AppKit supplies NSBitmapImageRep, NSBezierPath, NSColor, NSFont and string drawing; no window is ever shown.
import AppKit

// Section: layout numbers in points (the picture is 660 x 400 points; the @2x file has twice the pixels).
// Measured from the TOP of the picture. The window frame is taller than the picture (dmg_settings.py) because the
// frame includes the title bar, so the text must end well above the bottom of the visible area (D-170).
// Vertical centre of the two icons, measured down from the top edge of the picture.
let iconRow: CGFloat = 150
// Distance from the top edge to the top of the text block.
let textTop: CGFloat = 262
// Height of the box the two lines of text are drawn in.
let textHeight: CGFloat = 90

// Section: the instruction text, two lines separated by a newline (the paragraph style spaces them). Joined with + across two lines of source.
let words = "Drag MeedyaMuxer onto Applications, then open it.\n"
    // Second line of the instruction: what the app offers on first launch.
    + "It offers to move into the MeedyaSuite folder in Applications. You can also open it here: it offers to install itself."

/// Draw the whole background once and save it as a PNG.
/// - Parameter scale: 1 for the normal file, 2 for the Retina file: the bitmap gets scale times as many pixels but keeps the same size in points, so the same drawing code serves both.
/// - Parameter path: Where to write the PNG file.
/// - Throws: CocoaError(.fileWriteUnknown) when the bitmap cannot be made or PNG encoding fails, or the error from writing the file.
func draw(scale: CGFloat, to path: String) throws {
    // Make an empty 8-bit RGBA bitmap at scale x 660 by scale x 400 pixels; bytesPerRow and bitsPerPixel 0 let AppKit choose them. The initialiser returns nil if it cannot, hence the guard.
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(660 * scale), pixelsHigh: Int(400 * scale),
                                        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else {
        // Give up with a throw when the bitmap could not be created.
        throw CocoaError(.fileWriteUnknown)
    }
    // Declare the bitmap's size in points (660 x 400); at scale 2 this makes it 144 dpi, which is how Finder knows to use it for Retina.
    bitmap.size = NSSize(width: 660, height: 400)
    // Save the current drawing state so it can be put back after drawing into the bitmap.
    NSGraphicsContext.saveGraphicsState()
    // Direct all following AppKit drawing into this bitmap instead of a window.
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    // Pick a very light grey (calibrated white 0.97) as the fill colour.
    NSColor(calibratedWhite: 0.97, alpha: 1).setFill()
    // Fill the whole picture with it.
    NSRect(x: 0, y: 0, width: 660, height: 400).fill()
    // The icons sit `iconRow` points from the top; AppKit counts y from the bottom.
    // AppKit counts y upward from the bottom, so convert the top-based iconRow to a bottom-based y.
    let rowY = 400 - iconRow
    // A path object that will hold the arrow's strokes.
    let arrow = NSBezierPath()
    // A thick line (6 points) so the arrow is visible at Finder's icon-view size.
    arrow.lineWidth = 6
    // Round line ends look softer than the default flat ones.
    arrow.lineCapStyle = .round
    // The shaft starts at x 262, just right of the app icon.
    arrow.move(to: NSPoint(x: 262, y: rowY))
    // The shaft ends at x 398, the arrow tip, just left of the Applications icon.
    arrow.line(to: NSPoint(x: 398, y: rowY))
    // Start the arrow head's upper stroke 18 points back from the tip and 16 points above the shaft.
    arrow.move(to: NSPoint(x: 380, y: rowY + 16))
    // Draw it to the tip.
    arrow.line(to: NSPoint(x: 398, y: rowY))
    // Continue from the tip back down to 16 points below the shaft, making a chevron head.
    arrow.line(to: NSPoint(x: 380, y: rowY - 16))
    // Mid-grey stroke colour.
    NSColor(calibratedWhite: 0.45, alpha: 1).setStroke()
    // Draw the arrow outline (strokes only, no fill).
    arrow.stroke()
    // A paragraph style for the text block.
    let style = NSMutableParagraphStyle()
    // Centre each line horizontally in the box.
    style.alignment = .center
    // A little space between the two lines.
    style.paragraphSpacing = 4
    // Draw the text into a box 580 wide and textHeight tall, 40 points in from the left; y is converted from the top-based textTop to AppKit's bottom-based y. The attributes (medium 15 point system font, near-black, centred) follow.
    (words as NSString).draw(in: NSRect(x: 40, y: 400 - textTop - textHeight, width: 580, height: textHeight), withAttributes: [
        .font: NSFont.systemFont(ofSize: 15, weight: .medium),
        .foregroundColor: NSColor(calibratedWhite: 0.15, alpha: 1), .paragraphStyle: style])
    // Put the drawing state back (the bitmap now holds the finished picture).
    NSGraphicsContext.restoreGraphicsState()
    // Encode the bitmap as PNG data; nil means encoding failed.
    guard let png = bitmap.representation(using: .png, properties: [:]) else { throw CocoaError(.fileWriteUnknown) }
    // Write the PNG to disk; this throws on a file error.
    try png.write(to: URL(fileURLWithPath: path))
}

// Top-level script code: exactly one argument (the output folder) is required.
guard CommandLine.arguments.count == 2 else {
    // Tell the user how to run it, on standard error.
    FileHandle.standardError.write(Data("Usage: dmg_background.swift FOLDER\n".utf8))
    // Exit status 2 means wrong usage.
    exit(2)
}
// The folder where both PNG files go (it must already exist).
let folder = CommandLine.arguments[1]
// Normal-resolution picture.
try draw(scale: 1, to: folder + "/background.png")
// Retina picture; the @2x name is what Finder and dmgbuild look for beside the first file.
try draw(scale: 2, to: folder + "/background@2x.png")
