// Draw one subtitle-style picture (white text, black outline, transparent background) with the text at a KNOWN place.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: tests/test_ocr_step2.py compiles this and runs it as: make_picture <out.png> <width> <height> <left> <top> <size>
// It draws the words "Hello world" with their left edge at <left> pixels and the top of the letters at <top> pixels (counted
// from the top of the picture), then prints the drawn text box as JSON {"x","y","w","h"} in fractions of the picture, y from
// the TOP. The test then checks that the reader's box, after it prepares the picture, still lands on that place.
// Foundation: arguments and JSON (https://developer.apple.com/documentation/foundation).
import Foundation
// CoreGraphics: bitmap drawing (https://developer.apple.com/documentation/coregraphics).
import CoreGraphics
// CoreText: lays out and draws the text (https://developer.apple.com/documentation/coretext).
import CoreText
// ImageIO: writes the PNG (https://developer.apple.com/documentation/imageio/cgimagedestination).
import ImageIO
// UniformTypeIdentifiers: the PNG type name.
import UniformTypeIdentifiers

// Command line: program, output path, width, height, left, top, font size.
let args = CommandLine.arguments
// Stop with a usage line when the arguments are wrong.
guard args.count == 7, let width = Int(args[2]), let height = Int(args[3]),
      let left = Double(args[4]), let top = Double(args[5]), let size = Double(args[6]) else {
    // Standard error, so standard output stays clean JSON.
    FileHandle.standardError.write(Data("usage: make_picture out.png width height left top size\n".utf8))
    exit(2)
}
// A transparent RGBA bitmap.
let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
// Helvetica Neue Medium at the requested size. Real subtitles use a sturdy weight; the thin regular weight made macOS 27.3's
// Vision misread this short phrase at some sizes ("Hello word"), which says nothing about real subtitle pictures (issue #617).
let font = CTFontCreateWithName("HelveticaNeue-Medium" as CFString, CGFloat(size), nil)
// The words, as an attributed string using the font and the context's own fill colour.
let text = NSAttributedString(string: "Hello world", attributes: [
    NSAttributedString.Key(kCTFontAttributeName as String): font,
    NSAttributedString.Key(kCTForegroundColorFromContextAttributeName as String): true])
// A laid-out line of text.
let line = CTLineCreateWithAttributedString(text)
// Height of capital letters, so the top of "H" can be put exactly at <top>.
let capHeight = CTFontGetCapHeight(font)
// Baseline in bitmap coordinates (origin bottom left): top of the capitals is <top> from the top edge.
let baseline = CGFloat(height) - CGFloat(top) - capHeight
// Outline first: draw the text with a stroke in black.
context.setTextDrawingMode(.fillStroke)
// Black outline.
context.setStrokeColor(red: 0, green: 0, blue: 0, alpha: 1)
// Outline width in pixels.
context.setLineWidth(max(1, CGFloat(size) / 12))
// White fill.
context.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
// Where the line starts.
context.textPosition = CGPoint(x: CGFloat(left), y: baseline)
// Draw it.
CTLineDraw(line, context)
// Save as PNG.
let destination = CGImageDestinationCreateWithURL(URL(fileURLWithPath: args[1]) as CFURL, UTType.png.identifier as CFString, 1, nil)!
// Add the picture.
CGImageDestinationAddImage(destination, context.makeImage()!, nil)
// Write the file.
CGImageDestinationFinalize(destination)
// Width of the drawn line in pixels.
let drawnWidth = CTLineGetTypographicBounds(line, nil, nil, nil)
// The text box: left edge, top of capitals, line width, cap height plus the descender's depth (the "d" and "l" rise higher
// than capitals, so only the width and the left edge are used for strict checks; the vertical range is generous).
let box: [String: Double] = ["x": left / Double(width), "y": top / Double(height), "w": drawnWidth / Double(width),
                             "h": Double(capHeight) / Double(height)]
// Print it.
print(String(data: try! JSONSerialization.data(withJSONObject: box, options: [.sortedKeys]), encoding: .utf8)!)
