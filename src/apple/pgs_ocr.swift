// Use Apple Vision to read subtitle images and report recognized text and colors.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: remux_helper.py compiles this file with swiftc into a scratch folder and runs it as a command-line tool
// when the OCR option is on. Argument 1 is a folder of PNG images (made by pgs_images.c from picture subtitles).
// Optional argument 2 is a comma-separated list of Vision language codes, for example "en-US" or "fr-FR,en-US"; without it
// Vision detects the language itself. For each image, in file-name order, it prints one JSON line to standard output:
// {"file": name, "lines": [{"text", "confidence", "x", "y", "w", "h", "color", "alternatives"}], "error": optional message}
// x, y, w and h are fractions (0 to 1) of the ORIGINAL image, with y measured from the TOP edge; color is "#RRGGBB".
// A line the music-note matcher (D-300 step 4) changed also has "vision_text" (what Vision read) and "matcher" (the steps taken); the
// matcher is off when MEEDYA_OCR_CLEANUP=0, like the correction table.
// alternatives lists Vision's other readings of the same line, [{"text", "confidence"}], best first (may be empty); "text"
// is always Vision's first choice. The picture is prepared before reading (D-300 step 2); the boxes are mapped back.
// With the environment switch PGS_OCR_WORDS=1 (the sing-along path, D-447) every line also carries "words": [{"text", "x0", "x1"}],
// the left and right edge of each word as fractions (0 to 1) of the ORIGINAL image width, so the worker can match each word
// to the word its pixels were measured for. Without the switch the output is exactly as before.
// Foundation: URL, FileManager, JSON, FileHandle (https://developer.apple.com/documentation/foundation).
import Foundation
// Vision: Apple's text recognition (https://developer.apple.com/documentation/vision/vnrecognizetextrequest).
import Vision
// ImageIO: loads a PNG as a CGImage (https://developer.apple.com/documentation/imageio/cgimagesource).
import ImageIO
// CoreGraphics: CGImage, CGContext and CGRect for reading pixels (https://developer.apple.com/documentation/coregraphics).
import CoreGraphics

/// Estimate subtitle foreground color from the recognized image region.
///
/// - Parameters:
///   - image: The whole subtitle picture.
///   - bounds: The recognised text box as Vision gives it: fractions of the image, origin at the BOTTOM left.
/// - Returns: The most common fully opaque colour in the box as "#RRGGBB", ignoring dark pixels (outlines and
///   shadows are usually dark), or nil when the box is empty or no bright opaque pixel exists.
func foregroundColor(_ image: CGImage, in bounds: CGRect) -> String? {
    // Image size in pixels.
    let width = image.width
    // Image height in pixels.
    let height = image.height
    // Left edge in pixels, rounded outwards and kept inside the image.
    let left = max(0, Int(floor(bounds.minX * CGFloat(width))))
    // Right edge in pixels.
    let right = min(width, Int(ceil(bounds.maxX * CGFloat(width))))
    // Top edge in pixels. Vision's y runs upwards from the bottom, CGImage rows run downwards, so flip with (1 - maxY).
    let top = max(0, Int(floor((1 - bounds.maxY) * CGFloat(height))))
    // Bottom edge in pixels.
    let bottom = min(height, Int(ceil((1 - bounds.minY) * CGFloat(height))))
    // Give up when the box is empty or the crop fails (guard-let exits early).
    guard left < right, top < bottom,
          let crop = image.cropping(to: CGRect(x: left, y: top, width: right - left, height: bottom - top))
    else { return nil }
    // Bytes per row: 4 bytes (red, green, blue, alpha) per pixel.
    let stride = crop.width * 4
    // A zero-filled pixel buffer for the crop.
    var pixels = [UInt8](repeating: 0, count: stride * crop.height)
    // Gives the closure raw access to the buffer so a CGContext can draw into it.
    return pixels.withUnsafeMutableBytes { buffer in
        // A drawing context over the buffer: 8 bits per channel, sRGB, alpha last, big-endian byte order, so bytes come out as R,G,B,A.
        guard let context = CGContext(data: buffer.baseAddress, width: crop.width, height: crop.height,
                                      bitsPerComponent: 8, bytesPerRow: stride,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue |
                                          CGBitmapInfo.byteOrder32Big.rawValue)
        else { return nil }
        // Copy the cropped image into the buffer.
        context.draw(crop, in: CGRect(x: 0, y: 0, width: crop.width, height: crop.height))
        // Count of pixels for each colour, with the colour packed as 0xRRGGBB.
        var colors: [Int: Int] = [:]
        // Visit each pixel (4 bytes apart). Swift.stride is written in full because a local constant named `stride` hides the function.
        for index in Swift.stride(from: 0, to: buffer.count, by: 4) {
            // Only fully opaque pixels count; anti-aliased edge pixels would give false colours.
            guard buffer[index + 3] == 255 else { continue }
            // Red byte.
            let red = Int(buffer[index])
            // Green byte.
            let green = Int(buffer[index + 1])
            // Blue byte.
            let blue = Int(buffer[index + 2])
            // Ignore the dark outlines typically used by bitmap subtitles.
            // Sum below 240 (about 80 per channel) is treated as dark.
            guard red + green + blue >= 240 else { continue }
            // Pack the three bytes into one number and add one to that colour's count (the default: 0 starts an unseen key at zero).
            colors[(red << 16) | (green << 8) | blue, default: 0] += 1
        }
        // The most frequent colour; ties go to the larger colour value so the answer is repeatable.
        guard let color = colors.max(by: { ($0.value, $0.key) < ($1.value, $1.key) }) else { return nil }
        // Format as "#" and six upper-case hex digits.
        return String(format: "#%06X", color.key)
    }
}

/// How a picture is prepared before Vision reads it, and where the original sits inside the prepared picture.
struct Preparation {
    /// Enlargement factor (1 means the original size).
    var scale: CGFloat = 1
    /// Blank border added on every side, in pixels of the PREPARED picture.
    var margin: Int = 0
    /// Flatten the transparent picture onto a solid background chosen so the text stands out.
    var solid: Bool = false
    /// Turn the picture into plain dark text on white, dropping the outline (implies a solid background).
    var threshold: Bool = false
}

/// Change a box that Vision found in the PREPARED picture into a box in the ORIGINAL picture.
///
/// This is pure arithmetic so it can be checked on its own: positioned captions depend on it being exact.
/// - Parameters:
///   - box: Vision's box as fractions of the prepared picture, origin at the BOTTOM left.
///   - originalSize: Width and height of the original picture in pixels.
///   - preparedSize: Width and height of the prepared picture in pixels.
///   - prep: The scale and margin that made the prepared picture.
/// - Returns: The box as fractions of the original picture, origin at the BOTTOM left, kept inside 0...1.
func boxInOriginal(_ box: CGRect, originalSize: CGSize, preparedSize: CGSize, prep: Preparation) -> CGRect {
    // Left edge in prepared pixels, then in original pixels (take off the margin, undo the enlargement).
    let left = (box.minX * preparedSize.width - CGFloat(prep.margin)) / prep.scale
    // Right edge, the same way.
    let right = (box.maxX * preparedSize.width - CGFloat(prep.margin)) / prep.scale
    // Vision's y runs from the bottom, so the bottom edge is minY. The margin is the same at the bottom as at the top.
    let bottom = (box.minY * preparedSize.height - CGFloat(prep.margin)) / prep.scale
    // Top edge, counted from the bottom.
    let top = (box.maxY * preparedSize.height - CGFloat(prep.margin)) / prep.scale
    // Convert to fractions of the original and clamp, because a box may reach into the added margin.
    let x0 = min(max(left / originalSize.width, 0), 1)
    // Right edge as a fraction.
    let x1 = min(max(right / originalSize.width, 0), 1)
    // Bottom edge as a fraction.
    let y0 = min(max(bottom / originalSize.height, 0), 1)
    // Top edge as a fraction.
    let y1 = min(max(top / originalSize.height, 0), 1)
    // Assemble the rectangle.
    return CGRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
}

/// Make the picture Vision will read, and say how it was made.
///
/// - Parameters:
///   - image: The original picture (usually transparent, light text with a dark outline).
///   - options: The wanted preparation; the margin and scale in it are filled in here from the picture's size.
/// - Returns: The prepared picture and the preparation actually used, or nil when nothing needs doing or drawing fails.
func prepare(_ image: CGImage, _ options: Preparation) -> (CGImage, Preparation)? {
    // The settings actually used, adjusted below.
    let prep = options
    // The original size in pixels.
    let width = image.width, height = image.height
    // The prepared size.
    let preparedWidth = Int((CGFloat(width) * prep.scale).rounded()) + 2 * prep.margin
    // Height of the prepared picture.
    let preparedHeight = Int((CGFloat(height) * prep.scale).rounded()) + 2 * prep.margin
    // Nothing to do when no change was asked for.
    if prep.scale == 1 && prep.margin == 0 && !prep.solid && !prep.threshold { return nil }
    // A drawing context for the prepared picture: 8 bits per channel, RGBA premultiplied.
    guard let context = CGContext(data: nil, width: preparedWidth, height: preparedHeight, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    else { return nil }
    // Smooth, high-quality enlargement rather than blocky pixels.
    context.interpolationQuality = .high
    // Where the original goes: inside the margin, enlarged.
    let target = CGRect(x: CGFloat(prep.margin), y: CGFloat(prep.margin),
                        width: CGFloat(width) * prep.scale, height: CGFloat(height) * prep.scale)
    if prep.solid || prep.threshold {
        // Choose the background from the picture: light text gets black, dark text gets white.
        let background: CGFloat = lightText(image) ? 0 : 1
        // Paint it over the whole prepared picture, margin included.
        context.setFillColor(red: background, green: background, blue: background, alpha: 1)
        // Fill everything.
        context.fill(CGRect(x: 0, y: 0, width: preparedWidth, height: preparedHeight))
    }
    // Draw the original on top (transparent parts stay clear or show the background).
    context.draw(image, in: target)
    // Plain dark text on white: keep only pixels that are clearly text-coloured and drop the outline.
    if prep.threshold, let data = context.data {
        // Raw access to the pixels.
        let bytes = data.bindMemory(to: UInt8.self, capacity: preparedWidth * preparedHeight * 4)
        // The row length in bytes may include padding.
        let rowBytes = context.bytesPerRow
        // The background was black exactly when the text is light.
        let lightOnDark = bytes[0] < 128
        // Every row.
        for row in 0..<preparedHeight {
            // Every column.
            for column in 0..<preparedWidth {
                // Index of this pixel's red byte.
                let index = row * rowBytes + column * 4
                // Brightness 0...255 (the picture is opaque now, so no alpha maths is needed).
                let level = (Int(bytes[index]) + Int(bytes[index + 1]) + Int(bytes[index + 2])) / 3
                // How "text-like" the pixel is: far from the background, in the text's direction.
                let ink = lightOnDark ? max(0, min(255, (level - 90) * 255 / 100)) : max(0, min(255, (170 - level) * 255 / 100))
                // Black ink on white paper.
                let out = UInt8(255 - ink)
                // Write the grey value to all three colour bytes.
                bytes[index] = out; bytes[index + 1] = out; bytes[index + 2] = out
            }
        }
    }
    // Take the finished picture out of the context.
    guard let result = context.makeImage() else { return nil }
    // Hand back the picture and what was done to it.
    return (result, prep)
}

/// Decide whether the text in a subtitle picture is light (true) or dark (false).
///
/// Looks at the opaque pixels: when most are bright the text is light (the usual case, with a dark outline).
/// - Parameter image: The original picture.
/// - Returns: true for light text.
func lightText(_ image: CGImage) -> Bool {
    // Read the pixels into a buffer.
    let stride = image.width * 4
    // The buffer.
    var pixels = [UInt8](repeating: 0, count: stride * image.height)
    // Count bright and dark opaque pixels.
    var bright = 0, dark = 0
    // Raw access for drawing.
    pixels.withUnsafeMutableBytes { buffer in
        // A context over the buffer.
        guard let context = CGContext(data: buffer.baseAddress, width: image.width, height: image.height, bitsPerComponent: 8,
                                      bytesPerRow: stride, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return }
        // Copy the picture in.
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        // Each pixel.
        for index in Swift.stride(from: 0, to: buffer.count, by: 4) {
            // Only mostly opaque pixels.
            guard buffer[index + 3] > 128 else { continue }
            // Premultiplied colour back to plain brightness.
            let level = (Int(buffer[index]) + Int(buffer[index + 1]) + Int(buffer[index + 2])) / 3 * 255 / Int(buffer[index + 3])
            // Count it.
            if level > 128 { bright += 1 } else { dark += 1 }
        }
    }
    // Light text when the bright pixels are at least as many as the dark ones.
    return bright >= dark
}

// Command line: args[0] is the program; args[1] must be the image folder.
// ---- Music-note matcher (D-300 step 4) ----
// Vision often drops a music note or reads it as a letter or sign. This part looks at the picture itself: it finds the light
// shapes (connected specks of text colour), and for each shape at the very start or end of a row of text it compares a
// 16 by 16 copy of the shape with small templates of the music-note glyphs from open-licence fonts.
// Licences of those fonts: third_party/ocr-note-glyphs/NOTICE.txt. Rebuild the list with tools/ocr_eval/make_note_templates.swift.

/// One music-note template: the symbol, the glyph's width over height, and 16 x 16 ink levels (one hex digit each, 0 = none, f = full).
struct NoteTemplate {
    // The note this template stands for.
    let symbol: String
    // Width divided by height of the glyph's tight box.
    let aspect: Double
    // 256 hex digits, row by row from the top.
    let levels: String
}

/// Side length of the square a shape is squeezed into; must match `grid` in tools/ocr_eval/make_note_templates.swift.
let noteGrid = 16

/// The templates: the glyphs for U+266A and U+266B from DejaVu Sans, DejaVu Sans Mono (Bitstream Vera licence) and Noto Music (SIL OFL 1.1).
let noteTemplates: [NoteTemplate] = [
    // ♪ from DejaVuSans-Book.
    NoteTemplate(symbol: "♪", aspect: 0.641, levels: "0000001a600000000000002fe83000000000002ffffda6100000002fa6aeffd20000002f90003af60000002f900005e20000002f900008200000002f900000000000002f900000000000002f900000000000002f900000000000002f900000000489975f90000000bfffffff90000000bffffffe4000000004dfff6100000000"),
    // ♫ from DejaVuSans-Book.
    NoteTemplate(symbol: "♫", aspect: 0.636, levels: "0000036310000000000005ffeca74200000005fcefffffda000005d01369cefe000005d0000001ae000005d00000009e000005d00000009e000005d00000009e000005d00000009e000005d00000009e001205d00000009e5cefecd00000009effffffa00024429e29bcb7100afffffe000000000cfffff600000000018fffff"),
    // ♪ from DejaVuSansMono-Book.
    NoteTemplate(symbol: "♪", aspect: 0.641, levels: "00000018500000000000002ff83000000000002ffffea6100000002fb6aeffe50000002fa00039fc0000002fa00003f30000002fa00007400000002fa00000000000002fa00000000000002fa00000000000002fa00000000000001fa00000000489975fa0000000cfffffffa0000000bffffffe4000000004dffe6100000000"),
    // ♫ from DejaVuSansMono-Book.
    NoteTemplate(symbol: "♫", aspect: 0.636, levels: "0000047310000000000006ffeca74200000006ecefffffd7000006c01369cefa000006c0000001ba000006c0000000aa000006c0000000aa000006c0000000aa000006c0000000aa000006c0000000aa001206c0000000aa6cefddc0000000aaffffff90002441ba39ccb7100afffffa000000000efffff40000000002afffff"),
    // ♪ from NotoMusic-Regular.
    NoteTemplate(symbol: "♪", aspect: 0.561, levels: "0000000df20000000000000df30000000000000dfd4000000000000dfff800000000000dffffc2000000000df58efe200000000df202dfc00000000df2003ff30000000df2000cf60000000df2000cf40000000df2002fd00014665df200ae3018efffffe1005200dfffffff80000000ffffffe70000000029ffa41000000000"),
    // ♫ from NotoMusic-Regular.
    NoteTemplate(symbol: "♫", aspect: 0.825, levels: "000039542100000000004fffffecb97300004facdefffff900004e00012346e900004e00000000ca00004e00000000ca00004e00000000ca00004e00000000ca00004e00000000ca00004e00000000ca00347e00000000ca1bfffd00000022cadffff900004cfff8efffb10001effff31663000002ffff6000000000007faaaa"),
    // ♪ from LiberationSans-Regular.
    NoteTemplate(symbol: "♪", aspect: 0.561, levels: "0000000df20000000000000df30000000000000dfd4000000000000dfff800000000000dffffc2000000000df58efd200000000df102dfb00000000df2003ff30000000df2000cf50000000df2000cf40000000df2002fc00014665df200ae2019efffffe1005200dfffffff80000000ffffffe70000000028ffa41000000000"),
    // ♫ from LiberationSans-Regular.
    NoteTemplate(symbol: "♫", aspect: 0.824, levels: "000000000000025900000000248beffc000017adffffc9dc00003ffea74100bd00003f30000000bd00004e10000000bd00004e10000000bd00004e10000000bd00004e10000000bd00004e10000000bd00003e10000144cd00125e10005efff908effe1001effff3affffb0001effe60ffffd200003651002cf7100000000000"),
    // ♪ from LiberationMono-Regular.
    NoteTemplate(symbol: "♪", aspect: 0.594, levels: "000000049000000000000006f300000000000005fd30000000000005ffe6000000000005ffffb20000000005f79efe3000000005f302bfd100000005f3001df700000005f30006fd00000005f30004f800000005f30009e100035547f3005e3018dffffff3004200effffffff3000000cffffffe7000000004dffe6100000000"),
    // ♫ from LiberationMono-Regular.
    NoteTemplate(symbol: "♫", aspect: 0.809, levels: "0000000000012459000002679bdeffff00000affffedb9bf00000ab53210006f00000a600000007f00000a700000007f00000a700000007f00000a700000007f00000a700000007f00000a700000007f00000a700000328f00011b70007dffff07dfef6005fffffebfffff6004ffffc2cffffc100037740007ff600000000000"),
]

/// The templates with their levels turned into numbers between 0 and 1, built once.
let noteTemplateValues: [(symbol: String, aspect: Double, levels: [Double])] = noteTemplates.map { template in
    // Each hex digit becomes a level from 0 to 1.
    (template.symbol, template.aspect, template.levels.map { Double(Int(String($0), radix: 16) ?? 0) / 15 })
}

/// A shape found in the picture: its box in pixels and how many pixels it holds.
struct Blob {
    // Left, top, right and bottom pixel of the box (right and bottom are the last pixel inside).
    var left: Int, top: Int, right: Int, bottom: Int
    // Number of ink pixels.
    var pixels: Int
    // Width of the box in pixels.
    var width: Int { right - left + 1 }
    // Height of the box in pixels.
    var height: Int { bottom - top + 1 }
}

/// A music note found in the picture.
struct NoteHit {
    // "♪" or "♫".
    let symbol: String
    // How well it matched, from -1 to 1 (1 = identical).
    let score: Double
    // The note's box as fractions of the picture, y measured from the TOP.
    let box: CGRect
    // True when no other shape lies to its left on the same row, and the next one is a clear gap away.
    let atStart: Bool
    // True when no other shape lies to its right on the same row, and the next one is a clear gap away.
    let atEnd: Bool
}

/// Lowest match score accepted as a music note. Chosen from the evaluation set (the best non-note shape scored 0.64, the
/// notes found scored 0.66 and up; 0.70 keeps a margin and loses no note on either set): see tools/ocr_eval/STEP4.md. Raising it misses more notes, lowering it invents some.
let noteMinScore = 0.70

/// Mark the pixels that belong to the text: every mostly opaque pixel, so a glyph's fill and its outline form one shape.
///
/// - Returns: the picture's pixels as a flat mask (row by row) with its width and height, or nil when the picture cannot be read.
func inkMask(_ image: CGImage) -> (mask: [Bool], width: Int, height: Int)? {
    // Picture size in pixels.
    let width = image.width, height = image.height
    // Bytes per row: four per pixel (red, green, blue, alpha).
    let stride = width * 4
    // A zero-filled buffer for the pixels.
    var pixels = [UInt8](repeating: 0, count: stride * height)
    // The mask to fill in.
    var mask = [Bool](repeating: false, count: width * height)
    // Draw the picture into the buffer; the closure returns false when no context could be made.
    let drawn = pixels.withUnsafeMutableBytes { buffer -> Bool in
        // A drawing context over the buffer, same format as lightText uses.
        guard let context = CGContext(data: buffer.baseAddress, width: width, height: height, bitsPerComponent: 8,
                                      bytesPerRow: stride, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
        // Copy the picture in.
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        // Visit every pixel.
        for index in 0..<(width * height) {
            // Alpha of the pixel; mostly see-through pixels are background.
            let alpha = Int(buffer[index * 4 + 3])
            guard alpha >= 128 else { continue }
            // Fill and outline together: at subtitle sizes the fill alone is only a pixel or two wide and falls apart.
            // Words stay joined into one wide shape; a note, with a space either side, stands alone.
            mask[index] = true
        }
        return true
    }
    // Hand back the mask, or nothing when drawing failed.
    return drawn ? (mask, width, height) : nil
}

/// Find the connected shapes (8 neighbours) of the mask.
///
/// - Returns: the shapes, and for every pixel the number of the shape it belongs to (-1 for none), as a flat list.
func findBlobs(_ mask: [Bool], width: Int, height: Int) -> (blobs: [Blob], labels: [Int32]) {
    // Shape number of each pixel; -1 means no shape yet.
    var labels = [Int32](repeating: -1, count: width * height)
    // The shapes found.
    var blobs: [Blob] = []
    // Look at every pixel in reading order.
    for start in 0..<(width * height) where mask[start] && labels[start] < 0 {
        // The number the new shape gets.
        let number = Int32(blobs.count)
        // A fresh shape whose box starts as this pixel.
        var blob = Blob(left: start % width, top: start / width, right: start % width, bottom: start / width, pixels: 0)
        // Pixels still to visit (a flood fill with an explicit stack, so a big shape cannot overflow the call stack).
        var stack = [start]
        labels[start] = number
        while let index = stack.popLast() {
            // This pixel's column and row.
            let x = index % width, y = index / width
            // Grow the box and the count.
            blob.left = min(blob.left, x); blob.right = max(blob.right, x)
            blob.top = min(blob.top, y); blob.bottom = max(blob.bottom, y)
            blob.pixels += 1
            // The eight neighbours.
            for dy in -1...1 {
                for dx in -1...1 {
                    // The neighbour's position; skip ones outside the picture.
                    let nx = x + dx, ny = y + dy
                    guard nx >= 0, nx < width, ny >= 0, ny < height else { continue }
                    // Add it when it is ink that has not been claimed yet.
                    let neighbour = ny * width + nx
                    if mask[neighbour] && labels[neighbour] < 0 { labels[neighbour] = number; stack.append(neighbour) }
                }
            }
        }
        // Keep the finished shape.
        blobs.append(blob)
    }
    // Done.
    return (blobs, labels)
}

/// Pearson correlation of two equally long lists of numbers: 1 for the same pattern, 0 for unrelated, below 0 for opposite.
func correlation(_ a: [Double], _ b: [Double]) -> Double {
    // Means of both lists.
    let meanA = a.reduce(0, +) / Double(a.count), meanB = b.reduce(0, +) / Double(b.count)
    // Covariance and the two variances, without the common divisor.
    var covariance = 0.0, varianceA = 0.0, varianceB = 0.0
    for index in 0..<a.count {
        let x = a[index] - meanA, y = b[index] - meanB
        covariance += x * y; varianceA += x * x; varianceB += y * y
    }
    // A flat list has no variance and cannot match anything.
    guard varianceA > 0, varianceB > 0 else { return 0 }
    return covariance / (varianceA * varianceB).squareRoot()
}

/// Make a template's strokes a little thicker, as an outline does: each cell takes 70% of its brightest neighbour above, below, left or right.
func thickened(_ levels: [Double]) -> [Double] {
    // The result starts as a copy.
    var result = levels
    // Visit each cell.
    for y in 0..<noteGrid {
        for x in 0..<noteGrid {
            // The cell's own level.
            var level = levels[y * noteGrid + x]
            // The four neighbours that exist.
            for (dx, dy) in [(1, 0), (-1, 0), (0, 1), (0, -1)] {
                let nx = x + dx, ny = y + dy
                if nx >= 0, nx < noteGrid, ny >= 0, ny < noteGrid { level = max(level, 0.7 * levels[ny * noteGrid + nx]) }
            }
            result[y * noteGrid + x] = level
        }
    }
    return result
}

/// Compare one shape with the note templates.
///
/// - Returns: the best symbol and its score from -1 to 1 (correlation of the 16 x 16 pictures), or nil when the shape
///   is too small or the wrong proportions for a note.
func bestNote(_ blob: Blob, number: Int32, labels: [Int32], width: Int) -> (symbol: String, score: Double)? {
    // Too small to judge (specks, dots of i): fewer than 6 pixels across or high.
    guard blob.width >= 6, blob.height >= 6 else { return nil }
    // Width over height; music notes are narrower than tall (about 0.55 to 0.85, a little wider when slanted).
    let aspect = Double(blob.width) / Double(blob.height)
    guard aspect >= 0.35, aspect <= 1.2 else { return nil }
    // How much of each grid cell is covered by this shape, and how many source pixels fall in each cell.
    var covered = [Double](repeating: 0, count: noteGrid * noteGrid)
    var total = [Double](repeating: 0, count: noteGrid * noteGrid)
    // Every pixel of the shape's box goes into one cell.
    for y in blob.top...blob.bottom {
        for x in blob.left...blob.right {
            // The cell: the box is stretched over the grid.
            let cell = ((y - blob.top) * noteGrid / blob.height) * noteGrid + (x - blob.left) * noteGrid / blob.width
            total[cell] += 1
            if labels[y * width + x] == number { covered[cell] += 1 }
        }
    }
    // Coverage per cell from 0 to 1.
    let picture = (0..<covered.count).map { total[$0] > 0 ? covered[$0] / total[$0] : 0 }
    // The best result so far.
    var best: (symbol: String, score: Double)? = nil
    // Try each template.
    for template in noteTemplateValues {
        // Proportions must be near the template's (a slanted note is a little wider).
        let ratio = aspect / template.aspect
        guard ratio >= 0.65, ratio <= 1.5 else { continue }
        // The shape includes its outline, so it is compared with the template thickened by about the outline's width.
        let score = correlation(picture, thickened(template.levels))
        // Keep the best.
        if best == nil || score > best!.score { best = (template.symbol, score) }
    }
    return best
}

/// Find the music notes drawn in a picture, at the start or end of a row of text or on their own.
///
/// - Returns: the notes found (possibly none). Needs only the picture.
func findNotes(_ image: CGImage) -> [NoteHit] {
    // The ink mask and its shapes.
    guard let (mask, width, height) = inkMask(image) else { return [] }
    let (blobs, labels) = findBlobs(mask, width: width, height: height)
    // Shapes that count as part of text when looking for neighbours: not single-pixel specks.
    let solid = blobs.indices.filter { blobs[$0].pixels >= 4 }
    // The notes found.
    var hits: [NoteHit] = []
    // Test each shape.
    for index in solid {
        let blob = blobs[index]
        // Compare with the templates; give up on shapes that cannot be notes.
        guard let (symbol, score) = bestNote(blob, number: Int32(index), labels: labels, width: width), score >= noteMinScore else { continue }
        // Nearest neighbour on each side among shapes on the same row (their vertical range overlaps this one's by at least a third).
        var leftGap = Int.max, rightGap = Int.max
        for other in solid where other != index {
            // The other shape.
            let b = blobs[other]
            // Vertical overlap in pixels.
            let overlap = min(blob.bottom, b.bottom) - max(blob.top, b.top) + 1
            guard overlap * 3 >= blob.height else { continue }
            // Distance between boxes when the other lies wholly to the left or right; boxes that cross count as touching (0).
            if b.right < blob.left { leftGap = min(leftGap, blob.left - b.right) }
            else if b.left > blob.right { rightGap = min(rightGap, b.left - blob.right) }
            else { leftGap = 0; rightGap = 0 }
        }
        // A clear gap is at least a fifth of the note's height; nothing at all counts as clear.
        let clear = blob.height / 5
        // The note's box as fractions of the picture, y from the top.
        let box = CGRect(x: Double(blob.left) / Double(width), y: Double(blob.top) / Double(height),
                         width: Double(blob.width) / Double(width), height: Double(blob.height) / Double(height))
        hits.append(NoteHit(symbol: symbol, score: score, box: box, atStart: leftGap >= clear, atEnd: rightGap >= clear))
    }
    return hits
}

/// Read a number out of a line's dictionary: Vision's boxes are stored there as CGFloat and ours as Double. Missing means 0.
func number(_ value: Any?) -> Double {
    // CGFloat and Double are different types inside `Any`, so both are tried.
    if let double = value as? Double { return double }
    if let float = value as? CGFloat { return Double(float) }
    return 0
}

/// Put the notes found in the picture into the lines Vision read.
///
/// A line's `text` may change (a lookalike at the edge becomes the note, or the note is added); the text Vision gave is kept in
/// `vision_text` and `matcher` lists what was done, so the review file shows every change. A note on its own row becomes a new line.
///
/// - Parameters:
///   - lines: Vision's lines as the output builds them (x, y, w, h are fractions, y from the top).
///   - hits: the notes `findNotes` found.
///   - image: the picture, used to find the colour of a new line.
func applyNotes(_ lines: inout [[String: Any]], hits: [NoteHit], image: CGImage) {
    // Handle the notes from left to right so two notes on one row go in order.
    for hit in hits.sorted(by: { $0.box.minX < $1.box.minX }) {
        // Only a note at the start or end of its row is trusted.
        guard hit.atStart || hit.atEnd else { continue }
        // Vertical centre of the note.
        let centre = Double(hit.box.midY)
        // The line whose box (a little taller each way) holds that centre, nearest first.
        let owner = lines.indices.filter { index in
            let y = number(lines[index]["y"]), h = number(lines[index]["h"])
            return centre >= y - 0.3 * h && centre <= y + 1.3 * h
        }.min { first, second in
            abs((number(lines[first]["y"])) + (number(lines[first]["h"])) / 2 - centre)
                < abs((number(lines[second]["y"])) + (number(lines[second]["h"])) / 2 - centre)
        }
        // No line on that row: Vision dropped the note and everything else, so the note becomes its own line.
        guard let index = owner else {
            // A new line holding just the note; its colour is looked up the same way as for Vision's lines.
            var line: [String: Any] = ["text": hit.symbol, "confidence": Float(hit.score), "x": Double(hit.box.minX), "y": Double(hit.box.minY),
                                       "w": Double(hit.box.width), "h": Double(hit.box.height), "alternatives": [[String: Any]](),
                                       "vision_text": "", "matcher": ["note_alone"]]
            // Colour search wants the box with y from the BOTTOM.
            if let color = foregroundColor(image, in: CGRect(x: hit.box.minX, y: 1 - hit.box.maxY, width: hit.box.width, height: hit.box.height)) {
                line["color"] = color
            }
            lines.append(line)
            continue
        }
        // Vision's text for the line, with surrounding spaces trimmed.
        let original = (lines[index]["text"] as? String ?? "").trimmingCharacters(in: .whitespaces)
        // The line's box.
        let lineLeft = number(lines[index]["x"]), lineWidth = number(lines[index]["w"])
        // How much of the note's width lies inside Vision's box: if most does, Vision tried to read it and the lookalike is replaced.
        let inside = min(Double(hit.box.maxX), lineLeft + lineWidth) - max(Double(hit.box.minX), lineLeft)
        let readIt = inside > 0.5 * Double(hit.box.width)
        // The new text, and what was done.
        var text = original
        var step = ""
        // Which end of the line the note is on: the left half of the line's box or the right half.
        let atLeft = Double(hit.box.midX) < lineLeft + lineWidth / 2
        // Words of the line.
        var words = original.split(separator: " ", omittingEmptySubsequences: true).map(String.init)
        if words.isEmpty {
            // Vision read nothing useful in this row; the note stands alone.
            text = hit.symbol; step = "note_alone"
        } else if atLeft && hit.atStart && !original.hasPrefix("♪") && !original.hasPrefix("♫") {
            // Replace a one-character lookalike that Vision read where the note is, otherwise add the note in front.
            if readIt && words[0].count == 1 && words[0] != "♪" && words[0] != "♫" { words[0] = hit.symbol } else { words.insert(hit.symbol, at: 0) }
            text = words.joined(separator: " "); step = "note_start"
        } else if !atLeft && hit.atEnd && !original.hasSuffix("♪") && !original.hasSuffix("♫") {
            // The same at the end of the line.
            if readIt && words[words.count - 1].count == 1 && words.count > 1 { words[words.count - 1] = hit.symbol } else { words.append(hit.symbol) }
            text = words.joined(separator: " "); step = "note_end"
        }
        // Nothing to change: the line already has the note there.
        guard !step.isEmpty, text != original else { continue }
        // Keep what Vision said the first time the line is changed, then record the step.
        if lines[index]["vision_text"] == nil { lines[index]["vision_text"] = lines[index]["text"] }
        lines[index]["text"] = text
        lines[index]["matcher"] = (lines[index]["matcher"] as? [String] ?? []) + [step]
        // Stretch the line's box to include the note so the position stays right.
        let left = min(lineLeft, Double(hit.box.minX)), right = max(lineLeft + lineWidth, Double(hit.box.maxX))
        lines[index]["x"] = left; lines[index]["w"] = right - left
    }
}

let args = CommandLine.arguments
// Without the folder, say how to use the program and stop with a failure code (2) instead of crashing on a missing argument.
guard args.count == 2 || args.count == 3 else {
    // Standard error, so nothing reaches the JSON lines on standard output.
    FileHandle.standardError.write(Data("usage: pgs_ocr <folder of PNG images> [language codes, comma separated]\n".utf8))
    exit(2)
}
// The folder as a URL.
let directory = URL(fileURLWithPath: args[1], isDirectory: true)
// All .png files in the folder, sorted by name so output order is stable (the names are zero-padded frame numbers). `try` without a catch at top level ends the program on error.
let images = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
    .filter { $0.pathExtension == "png" || $0.pathExtension == "bmp" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
// One recognition request reused for every image.
let request = VNRecognizeTextRequest()
// .accurate is slower but better at small subtitle text than .fast.
request.recognitionLevel = .accurate
// The languages the caller named (argument 2), kept only when this Mac's Vision can read them.
var wanted: [String] = []
// Argument 2 is optional.
if args.count == 3 {
    // What this Vision version supports (the list is empty if the question fails).
    let supported = (try? request.supportedRecognitionLanguages()) ?? []
    // Keep the supported codes, in the caller's order.
    wanted = args[2].split(separator: ",").map(String.init).filter { supported.contains($0) }
}
// With a usable language list, read in those languages; otherwise let Vision guess.
if !wanted.isEmpty {
    // Fix the language list, so Vision does not have to guess.
    request.recognitionLanguages = wanted
// Language detection exists only from macOS 13; older systems skip it.
} else if #available(macOS 13.0, *) {
    // Let Vision guess the language instead of assuming English.
    request.automaticallyDetectsLanguage = true
}
// Measuring switch, OFF by default (D-300 step 2 measured every one of these and none helped on the synthetic set, see
// tools/ocr_eval/STEP2.md): PGS_OCR_PREP="margin=0.15,solid,threshold,scale=2:100" prepares each picture before reading.
// It exists so the owner's real discs can be measured the same way. The app never sets it.
var wantedPrep = Preparation()
// Fraction of the picture height used as the margin (0 = none); the margin is never under 16 pixels.
var marginFraction: CGFloat = 0
// Enlarge pictures shorter than this many pixels (0 = never) by the factor below.
var enlargeBelow = 0
// The enlargement factor.
var enlarge: CGFloat = 1
// Read the switch: comma-separated words, each "name" or "name=value" ("scale=2:100" is factor 2 below 100 pixels).
for part in (ProcessInfo.processInfo.environment["PGS_OCR_PREP"] ?? "").split(separator: ",") {
    // Split name=value.
    let pair = part.split(separator: "=").map(String.init)
    // An empty piece (for example from ",,") has no name and is skipped.
    guard let name = pair.first else { continue }
    // Apply it.
    switch name {
    // A word that needs a value but has none ("margin" without "=value") is ignored, never a crash.
    case "margin": if pair.count > 1 { marginFraction = CGFloat(Double(pair[1]) ?? 0) }
    case "solid": wantedPrep.solid = true
    case "threshold": wantedPrep.threshold = true
    case "scale":
        // Needs a value; without one it is ignored.
        if pair.count < 2 { break }
        // "2:60" means factor 2 for pictures under 60 pixels high; "2" alone means under 100.
        let halves = pair[1].split(separator: ":").map(String.init)
        enlarge = CGFloat(Double(halves[0]) ?? 1)
        enlargeBelow = halves.count > 1 ? Int(halves[1]) ?? 100 : 100
    default: break
    }
}
// The sing-along path asks for a box for every word (D-447); everything else gets the output it always had.
let wantWords = ProcessInfo.processInfo.environment["PGS_OCR_WORDS"] == "1"
// Use the language model to correct likely misreadings.
request.usesLanguageCorrection = true
// One image at a time.
for image in images {
    // Frees the temporary Objective-C objects of each image straight away, keeping memory flat over thousands of images.
    autoreleasepool {
        // The image decoded as a CGImage; nil if it cannot be loaded (then Vision is given the file and reports the error).
        let bitmap = CGImageSourceCreateWithURL(image as CFURL, nil)
            .flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
        // The picture as Vision will see it, and how it was prepared (nil when it is used as it is).
        var prepared: (CGImage, Preparation)? = nil
        // Work out this picture's preparation from its size.
        if let bitmap {
            // Start from the wanted switches.
            var prep = wantedPrep
            // Margin: a fraction of the height, but at least 16 pixels.
            if marginFraction > 0 { prep.margin = max(16, Int(CGFloat(bitmap.height) * marginFraction)) }
            // Small pictures are enlarged.
            if enlargeBelow > 0 && bitmap.height < enlargeBelow { prep.scale = enlarge }
            // Draw it.
            prepared = prepare(bitmap, prep)
        }
        // Vision handler: for the prepared picture when there is one, else for the file itself.
        let handler = prepared.map { VNImageRequestHandler(cgImage: $0.0, options: [:]) }
            ?? VNImageRequestHandler(url: image, options: [:])
        // Recognised lines for this image.
        var lines: [[String: Any]] = []
        // Error text if recognition fails.
        var failure: String? = nil
        // Errors from perform() are caught below and reported in the JSON instead of stopping the program.
        do {
            // Run the recognition; results appear in request.results.
            try handler.perform([request])
            // Each observation is one recognised text region.
            for observation in request.results ?? [] {
                // Up to three readings of the region, best first; skip regions with none.
                let candidates = observation.topCandidates(3)
                // The best candidate is the text; the others are only reported as alternatives.
                guard let candidate = candidates.first else { continue }
                // Box in Vision's normalised, bottom-left coordinates, mapped back onto the ORIGINAL picture.
                var b = observation.boundingBox
                // Only when the picture was changed before reading.
                if let (preparedImage, prep) = prepared, let bitmap {
                    // Undo the margin and enlargement.
                    b = boxInOriginal(b, originalSize: CGSize(width: bitmap.width, height: bitmap.height),
                                      preparedSize: CGSize(width: preparedImage.width, height: preparedImage.height), prep: prep)
                }
                // One JSON line object. y is flipped (1 - maxY) so it measures from the top edge, as the Python side expects.
                var line: [String: Any] = ["text": candidate.string, "confidence": candidate.confidence,
                                           "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height,
                                           "alternatives": candidates.dropFirst().map { ["text": $0.string, "confidence": $0.confidence] }]
                // Per-word boxes, only when asked for (the sing-along path). Words are the space-separated parts of Vision's text.
                if wantWords {
                    // The words found so far.
                    var found: [[String: Any]] = []
                    // The text and where the next search starts.
                    let text = candidate.string
                    var cursor = text.startIndex
                    // Each part between spaces.
                    for part in text.split(separator: " ") {
                        // Where this part sits in the text, searching on from the end of the last one.
                        guard let range = text.range(of: part, range: cursor..<text.endIndex) else { continue }
                        cursor = range.upperBound
                        // Vision's box for the range, in the same bottom-left normalised space as the line's box.
                        guard var wb = (try? candidate.boundingBox(for: range))?.boundingBox else { continue }
                        // Undo the margin and enlargement when the picture was changed before reading.
                        if let (preparedImage, prep) = prepared, let bitmap {
                            wb = boxInOriginal(wb, originalSize: CGSize(width: bitmap.width, height: bitmap.height),
                                               preparedSize: CGSize(width: preparedImage.width, height: preparedImage.height), prep: prep)
                        }
                        // The word's own box: its width, but the line's height, so a colour change inside one line is seen (D-456).
                        var word: [String: Any] = ["text": String(part), "x0": wb.minX, "x1": wb.maxX]
                        // The word's own colour, when the bitmap loaded and a bright pixel was found in that box.
                        if let bitmap, let wordColor = foregroundColor(bitmap, in: CGRect(x: wb.minX, y: b.minY, width: wb.width, height: b.height)) {
                            // Keep it beside the word.
                            word["color"] = wordColor
                        }
                        found.append(word)
                    }
                    // Attach them to the line.
                    line["words"] = found
                }
                // Add the colour when the bitmap loaded and a bright pixel was found.
                if let bitmap, let color = foregroundColor(bitmap, in: b) {
                    // Store it.
                    line["color"] = color
                }
                // Keep this line.
                lines.append(line)
            }
        // Remember the error text; lines found so far are still reported.
        } catch { failure = error.localizedDescription }
        // Music-note matcher (D-300 step 4): look at the picture itself for notes Vision dropped or misread. On unless the
        // same switch as the correction table (MEEDYA_OCR_CLEANUP=0) turns the clean-up off; a failed read is left alone.
        if let bitmap, failure == nil, ProcessInfo.processInfo.environment["MEEDYA_OCR_CLEANUP"] != "0" {
            // Change the lines in place; Vision's own text stays in each changed line's "vision_text".
            applyNotes(&lines, hits: findNotes(bitmap), image: bitmap)
        }
        // The JSON object for this image.
        var result: [String: Any] = ["file":image.lastPathComponent,"lines":lines]
        // Add the error text only when there was one.
        if let failure { result["error"] = failure }
        // Serialise with sorted keys so output is the same every run. try! stops the program if it fails, which cannot happen for these plain values.
        var json = try! JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
        // Byte 10 is a newline, so each image is one line.
        json.append(10)
        // Write straight to standard output, where the Python code reads it.
        FileHandle.standardOutput.write(json)
    }
}
