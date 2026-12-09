// Use Apple Vision to read subtitle images and report recognized text and colors.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: remux_helper.py compiles this file with swiftc into a scratch folder and runs it as a command-line tool
// when the OCR option is on. Argument 1 is a folder of PNG images (made by pgs_images.c from picture subtitles).
// Optional argument 2 is a comma-separated list of Vision language codes, for example "en-US" or "fr-FR,en-US"; without it
// Vision detects the language itself. For each image, in file-name order, it prints one JSON line to standard output:
// {"file": name, "lines": [{"text", "confidence", "x", "y", "w", "h", "color", "alternatives"}], "error": optional message}
// x, y, w and h are fractions (0 to 1) of the ORIGINAL image, with y measured from the TOP edge; color is "#RRGGBB".
// alternatives lists Vision's other readings of the same line, [{"text", "confidence"}], best first (may be empty); "text"
// is always Vision's first choice. The picture is prepared before reading (D-300 step 2); the boxes are mapped back.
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
    .filter { $0.pathExtension == "png" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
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
