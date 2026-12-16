// Draw the music-note glyphs of open-licence fonts into small grey pictures and print them as text (D-300 step 4).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: run by hand when the template list in src/apple/pgs_ocr.swift needs rebuilding:
//   swiftc tools/ocr_eval/make_note_templates.swift -o /tmp/make_note_templates
//   /tmp/make_note_templates DejaVuSans.ttf DejaVuSans-Bold.ttf DejaVuSerif.ttf NotoSansSymbols2-Regular.ttf
// Each argument is a font FILE (DejaVu: Bitstream Vera licence; Noto Sans Symbols 2: SIL Open Font License 1.1; see
// third_party/ocr-note-glyphs/NOTICE.txt). Only fonts that really hold the glyph are used: a font that lacks it is skipped,
// so a fallback font (whose licence we do not know) can never leak in. Output: one line per glyph, "symbol|font|aspect|levels".
// Foundation: command line arguments and printing.
import Foundation
// CoreText: loads a font from a file and draws glyphs (https://developer.apple.com/documentation/coretext).
import CoreText
// CoreGraphics: the bitmap the glyph is drawn into.
import CoreGraphics

// Side length, in pixels, of the square every glyph is squeezed into. Must match `noteGrid` in src/apple/pgs_ocr.swift.
let grid = 16
// The two symbols: the single note and the beamed pair.
let symbols: [(String, UniChar)] = [("\u{266A}", 0x266A), ("\u{266B}", 0x266B)]
// Each font file named on the command line.
for path in CommandLine.arguments.dropFirst() {
    // Load the font descriptors held in the file; skip the file when it cannot be read.
    guard let descriptors = CTFontManagerCreateFontDescriptorsFromURL(URL(fileURLWithPath: path) as CFURL) as? [CTFontDescriptor],
          let descriptor = descriptors.first else { continue }
    // A large size so the outline is drawn smoothly before it is shrunk.
    let font = CTFontCreateWithFontDescriptor(descriptor, 200, nil)
    // The font's own family and style name, written beside the glyph so the table says where each came from.
    let name = (CTFontCopyFamilyName(font) as String).replacingOccurrences(of: " ", with: "") + "-"
        + ((CTFontCopyName(font, kCTFontStyleNameKey) as String?) ?? "")
    // Each symbol in turn.
    for (symbol, code) in symbols {
        // Ask the font for the glyph; false means the font does not hold it, so it is skipped.
        var character = code
        var glyph = CGGlyph()
        guard CTFontGetGlyphsForCharacters(font, &character, &glyph, 1), glyph != 0 else { continue }
        // The glyph's tight box.
        var box = CGRect.zero
        CTFontGetBoundingRectsForGlyphs(font, .horizontal, &glyph, &box, 1)
        // Skip an empty glyph.
        guard box.width > 1, box.height > 1 else { continue }
        // The box size in whole pixels.
        let boxWidth = Int(box.width.rounded(.up)), boxHeight = Int(box.height.rounded(.up))
        // A canvas with a margin of 10 pixels around the glyph.
        let width = boxWidth + 20, height = boxHeight + 20
        // Grey drawing context, ink drawn black on white.
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) else { continue }
        // White paper.
        context.setFillColor(gray: 1, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        // Black ink.
        context.setFillColor(gray: 0, alpha: 1)
        // Move so the glyph's box starts at (10, 10), then draw it.
        var position = CGPoint(x: 10 - box.minX, y: 10 - box.minY)
        CTFontDrawGlyphs(font, &glyph, &position, 1, context)
        // Cut out the tight box (without the margin); the crop's rows count from the top, so y is flipped.
        guard let whole = context.makeImage(),
              let crop = whole.cropping(to: CGRect(x: 10, y: height - 10 - boxHeight, width: boxWidth, height: boxHeight)),
              let small = CGContext(data: nil, width: grid, height: grid, bitsPerComponent: 8, bytesPerRow: 0,
                                    space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) else { continue }
        // Squeeze the crop into the grid with high-quality averaging.
        small.interpolationQuality = .high
        small.draw(crop, in: CGRect(x: 0, y: 0, width: grid, height: grid))
        // Raw bytes of the small picture.
        guard let data = small.data else { continue }
        let bytes = data.bindMemory(to: UInt8.self, capacity: grid * small.bytesPerRow)
        // The pixels as one hex digit each (0 = no ink, f = full ink), top row first.
        var text = ""
        for row in 0..<grid {
            for column in 0..<grid { text += String(15 - Int(bytes[row * small.bytesPerRow + column]) / 16, radix: 16) }
        }
        // One line: symbol, font, width over height of the glyph, then the levels.
        print("\(symbol)|\(name)|\(String(format: "%.3f", box.width / box.height))|\(text)")
    }
}
