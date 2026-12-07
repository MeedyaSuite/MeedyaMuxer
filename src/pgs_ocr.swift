// Use Apple Vision to read subtitle images and report recognized text and colors.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: remux_helper.py compiles this file with swiftc into a scratch folder and runs it as a command-line tool
// when the OCR option is on. Argument 1 is a folder of PNG images (made by pgs_images.c from picture subtitles). For
// each image, in file-name order, it prints one JSON line to standard output:
// {"file": name, "lines": [{"text", "confidence", "x", "y", "w", "h", "color"}], "error": optional message}
// x, y, w and h are fractions (0 to 1) of the image, with y measured from the TOP edge; color is "#RRGGBB".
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

// Command line: args[0] is the program; args[1] must be the image folder.
let args = CommandLine.arguments
// Without the folder, say how to use the program and stop with a failure code (2) instead of crashing on a missing argument.
guard args.count == 2 else {
    // Standard error, so nothing reaches the JSON lines on standard output.
    FileHandle.standardError.write(Data("usage: pgs_ocr <folder of PNG images>\n".utf8))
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
// Language detection exists only from macOS 13; older systems skip it.
if #available(macOS 13.0, *) {
    // Let Vision guess the language instead of assuming English.
    request.automaticallyDetectsLanguage = true
}
// Use the language model to correct likely misreadings.
request.usesLanguageCorrection = true
// One image at a time.
for image in images {
    // Frees the temporary Objective-C objects of each image straight away, keeping memory flat over thousands of images.
    autoreleasepool {
        // Vision handler for this one file.
        let handler = VNImageRequestHandler(url: image, options: [:])
        // Recognised lines for this image.
        var lines: [[String: Any]] = []
        // Error text if recognition fails.
        var failure: String? = nil
        // Errors from perform() are caught below and reported in the JSON instead of stopping the program.
        do {
            // Run the recognition; results appear in request.results.
            try handler.perform([request])
            // The image decoded again as a CGImage, for colour reading; nil if it cannot be loaded.
            let bitmap = CGImageSourceCreateWithURL(image as CFURL, nil)
                .flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
            // Each observation is one recognised text region.
            for observation in request.results ?? [] {
                // The best candidate string; skip regions with none.
                guard let candidate = observation.topCandidates(1).first else { continue }
                // Box in Vision's normalised, bottom-left coordinates.
                let b = observation.boundingBox
                // One JSON line object. y is flipped (1 - maxY) so it measures from the top edge, as the Python side expects.
                var line: [String: Any] = ["text": candidate.string, "confidence": candidate.confidence,
                                           "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height]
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
