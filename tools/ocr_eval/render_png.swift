// Draw synthetic subtitle pictures (light text, dark outline, transparent background) for the OCR measuring set.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: make_set.py compiles this file with swiftc and runs it as: render_png <spec.json> <output folder>.
// The spec is a JSON list of {"file", "lines": [text, ...], "font": PostScript name, "size": points, "palette": bool}.
// Each picture is cropped tight around its text with a small margin, as pgs_images.c crops real subtitles. With palette
// true the picture is reduced to four flat colours (clear, white, grey, black) like a DVD subtitle; otherwise it keeps
// smooth anti-aliased edges like a Blu-ray one. It prints one JSON object {"fonts": {requested name: family used}}.
// This tool is for measuring only; it is never part of the app (decision D-300 step 1).
// Foundation: JSON and file handling (https://developer.apple.com/documentation/foundation).
import Foundation
// CoreGraphics: bitmap drawing (https://developer.apple.com/documentation/coregraphics).
import CoreGraphics
// CoreText: lays out and draws the text, and finds a substitute font for symbols such as the music note.
import CoreText
// ImageIO: writes the PNG file (https://developer.apple.com/documentation/imageio/cgimagedestination).
import ImageIO
// UniformTypeIdentifiers: the PNG type name for the image writer.
import UniformTypeIdentifiers

// Margin in pixels kept around the text, about what the real extractor leaves.
let margin = 3

/// Reduce an RGBA buffer (premultiplied) to four flat colours: clear, white, grey, black. Opaque pixels only.
/// - Parameter pixels: the buffer, 4 bytes per pixel, changed in place.
func quantise(_ pixels: inout [UInt8]) {
    // Visit each pixel (4 bytes apart).
    for index in stride(from: 0, to: pixels.count, by: 4) {
        // Alpha of this pixel.
        let alpha = Int(pixels[index + 3])
        // Mostly clear pixels become fully clear.
        if alpha < 64 {
            pixels[index] = 0; pixels[index + 1] = 0; pixels[index + 2] = 0; pixels[index + 3] = 0
            continue
        }
        // Premultiplied colour back to plain brightness (the text is grey scale, so red alone is enough).
        let brightness = Int(pixels[index]) * 255 / max(alpha, 1)
        // Pick the nearest of white, grey and black.
        let level: UInt8 = brightness > 180 ? 255 : (brightness > 90 ? 128 : 0)
        // Write the flat opaque colour.
        pixels[index] = level; pixels[index + 1] = level; pixels[index + 2] = level; pixels[index + 3] = 255
    }
}

// The spec file and output folder come from the command line.
let args = CommandLine.arguments
// Stop with a usage message when they are missing.
guard args.count == 3 else {
    // To standard error so standard output stays clean JSON.
    FileHandle.standardError.write(Data("usage: render_png <spec.json> <output folder>\n".utf8))
    exit(2)
}
// Read and parse the spec; try! is fine for a throwaway tool that make_set.py feeds.
let items = try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: args[1]))) as! [[String: Any]]
// Output folder as a URL.
let outDir = URL(fileURLWithPath: args[2], isDirectory: true)
// Which family each requested font name really resolved to (a wrong name silently falls back, so this is reported).
var resolved: [String: String] = [:]
// Colour space for drawing.
let space = CGColorSpaceCreateDeviceRGB()

// Draw one picture per spec item.
for item in items {
    // Fields of the item.
    let file = item["file"] as! String, lines = item["lines"] as! [String]
    let fontName = item["font"] as! String, size = CGFloat(item["size"] as! Double), palette = item["palette"] as! Bool
    // The font; CoreText substitutes a default if the name is unknown.
    let font = CTFontCreateWithName(fontName as CFString, size, nil)
    // Remember the family actually used.
    resolved[fontName] = CTFontCopyFamilyName(font) as String
    // Outline thickness grows with text size (about one sixteenth of the size, at least 1.5 px).
    let outline = max(1.5, size / 16)
    // Build one CTLine per text line. The attribute asking CoreText to use the context's colours is essential; without it text always draws black.
    let ctLines = lines.map { CTLineCreateWithAttributedString(NSAttributedString(string: $0, attributes: [NSAttributedString.Key(kCTFontAttributeName as String): font,
                                                                                                     NSAttributedString.Key(kCTForegroundColorFromContextAttributeName as String): true]) as CFAttributedString) }
    // Width of each line using glyph outlines (exact ink width), then the widest.
    let widths = ctLines.map { CTLineGetBoundsWithOptions($0, .useGlyphPathBounds).width }
    // Line spacing: the font's ascent plus descent plus leading.
    let lineHeight = CTFontGetAscent(font) + CTFontGetDescent(font) + CTFontGetLeading(font)
    // Picture size in pixels, with room for the outline and margin.
    let width = Int(ceil((widths.max() ?? 0) + 2 * outline)) + 2 * margin
    let height = Int(ceil(lineHeight * CGFloat(lines.count) + 2 * outline)) + 2 * margin
    // Pixel buffer, starting fully clear.
    var pixels = [UInt8](repeating: 0, count: width * height * 4)
    // Draw inside the buffer, then copy it out.
    pixels.withUnsafeMutableBytes { raw in
        // A context over the buffer, premultiplied alpha as PNG writers expect.
        let ctx = CGContext(data: raw.baseAddress, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                            space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        // Smooth text; the palette pass flattens it afterwards.
        ctx.setShouldAntialias(true)
        // Round joins keep the outline neat at corners.
        ctx.setLineJoin(.round)
        // Stroke width is twice the visible outline because half of it is hidden under the fill.
        ctx.setLineWidth(outline * 2)
        // Draw each line, first line at the top (the origin is the bottom left).
        for (row, line) in ctLines.enumerated() {
            // Centre the line horizontally.
            let bounds = CTLineGetBoundsWithOptions(line, .useGlyphPathBounds)
            // Baseline height from the bottom for this row.
            let baseline = CGFloat(height) - CGFloat(margin) - outline - CGFloat(row) * lineHeight - CTFontGetAscent(font)
            // Left edge so the line is centred and its ink starts inside the margin.
            let x = (CGFloat(width) - bounds.width) / 2 - bounds.minX
            // First pass: the dark outline, drawn as a stroke.
            ctx.setTextDrawingMode(.stroke); ctx.setStrokeColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
            ctx.textPosition = CGPoint(x: x, y: baseline); CTLineDraw(line, ctx)
            // Second pass: the light fill on top.
            ctx.setTextDrawingMode(.fill); ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
            ctx.textPosition = CGPoint(x: x, y: baseline); CTLineDraw(line, ctx)
        }
    }
    // The four-colour DVD look, when asked for.
    if palette { quantise(&pixels) }
    // Wrap the buffer in a CGImage and write the PNG.
    let provider = CGDataProvider(data: Data(pixels) as CFData)!
    let image = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: width * 4, space: space,
                        bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue), provider: provider,
                        decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
    // Destination file.
    let dest = CGImageDestinationCreateWithURL(outDir.appendingPathComponent(file) as CFURL, UTType.png.identifier as CFString, 1, nil)!
    // Add and finish.
    CGImageDestinationAddImage(dest, image, nil)
    CGImageDestinationFinalize(dest)
}
// Report the fonts used.
print(String(data: try! JSONSerialization.data(withJSONObject: ["fonts": resolved], options: [.sortedKeys]), encoding: .utf8)!)
