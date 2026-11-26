// Use Apple Vision to read subtitle images and report recognized text and colors.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation
import Vision
import ImageIO
import CoreGraphics

/// Estimate subtitle foreground color from the recognized image region.
func foregroundColor(_ image: CGImage, in bounds: CGRect) -> String? {
    let width = image.width
    let height = image.height
    let left = max(0, Int(floor(bounds.minX * CGFloat(width))))
    let right = min(width, Int(ceil(bounds.maxX * CGFloat(width))))
    let top = max(0, Int(floor((1 - bounds.maxY) * CGFloat(height))))
    let bottom = min(height, Int(ceil((1 - bounds.minY) * CGFloat(height))))
    guard left < right, top < bottom,
          let crop = image.cropping(to: CGRect(x: left, y: top, width: right - left, height: bottom - top))
    else { return nil }
    let stride = crop.width * 4
    var pixels = [UInt8](repeating: 0, count: stride * crop.height)
    return pixels.withUnsafeMutableBytes { buffer in
        guard let context = CGContext(data: buffer.baseAddress, width: crop.width, height: crop.height,
                                      bitsPerComponent: 8, bytesPerRow: stride,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue |
                                          CGBitmapInfo.byteOrder32Big.rawValue)
        else { return nil }
        context.draw(crop, in: CGRect(x: 0, y: 0, width: crop.width, height: crop.height))
        var colors: [Int: Int] = [:]
        for index in Swift.stride(from: 0, to: buffer.count, by: 4) {
            guard buffer[index + 3] == 255 else { continue }
            let red = Int(buffer[index])
            let green = Int(buffer[index + 1])
            let blue = Int(buffer[index + 2])
            // Ignore the dark outlines typically used by bitmap subtitles.
            guard red + green + blue >= 240 else { continue }
            colors[(red << 16) | (green << 8) | blue, default: 0] += 1
        }
        guard let color = colors.max(by: { ($0.value, $0.key) < ($1.value, $1.key) }) else { return nil }
        return String(format: "#%06X", color.key)
    }
}

let args = CommandLine.arguments
let directory = URL(fileURLWithPath: args[1], isDirectory: true)
let images = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
    .filter { $0.pathExtension == "png" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
if #available(macOS 13.0, *) {
    request.automaticallyDetectsLanguage = true
}
request.usesLanguageCorrection = true
for image in images {
    autoreleasepool {
        let handler = VNImageRequestHandler(url: image, options: [:])
        var lines: [[String: Any]] = []
        var failure: String? = nil
        do {
            try handler.perform([request])
            let bitmap = CGImageSourceCreateWithURL(image as CFURL, nil)
                .flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
            for observation in request.results ?? [] {
                guard let candidate = observation.topCandidates(1).first else { continue }
                let b = observation.boundingBox
                var line: [String: Any] = ["text": candidate.string, "confidence": candidate.confidence,
                                           "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height]
                if let bitmap, let color = foregroundColor(bitmap, in: b) {
                    line["color"] = color
                }
                lines.append(line)
            }
        } catch { failure = error.localizedDescription }
        var result: [String: Any] = ["file":image.lastPathComponent,"lines":lines]
        if let failure { result["error"] = failure }
        var json = try! JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
        json.append(10)
        FileHandle.standardOutput.write(json)
    }
}
