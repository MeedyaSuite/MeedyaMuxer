// ImagePrepare: reads one picture file in its own process and writes it as a bounded-size JPEG or PNG.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// docs/plans/image-limits-and-conversion.md section 5.1 (IR-4 to IR-11). One JSON object on standard input, one on standard
// output; exit 0 on success, exit 2 with {"error": "..."} for a plain refusal. Commands:
//   formats                                  what this macOS can read (asked at run time, never assumed)
//   inspect {path}                           the header only: type, frames, size after turning, alpha, colour, GPS
//   prepare {path, maxSide, format, qualities, maxBytes, out, index?, crop?, detectBars?}
//                                            decode-time downscale (ImageIO thumbnail), turn, flatten onto black, encode
//   svg {path, maxSide, format, qualities, maxBytes, out}
//                                            draw an already cleaned SVG with AppKit's own renderer (it fetches nothing)
// The big picture is never decoded at full size: ImageIO is asked for the thumbnail at the target size, so peak memory
// follows the OUTPUT size (measured: 132 MB for 2160 and 515 MB for 5000 from a 16000 by 16000 transparent PNG).

import AppKit
import CoreGraphics
import CryptoKit
import Foundation
import ImageIO
import UniformTypeIdentifiers
import Darwin

struct Refusal: Error { let message: String }

func emit(_ object: [String: Any], code: Int32 = 0) -> Never {
    let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data("{}".utf8)
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write(Data("\n".utf8))
    exit(code)
}

func refuse(_ message: String) -> Never { emit(["error": message], code: 2) }

/// This process's own memory in use (what Activity Monitor calls Memory), in bytes; 0 when it cannot be read.
func footprint() -> UInt64 {
    var info = task_vm_info_data_t()
    var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let result = withUnsafeMutablePointer(to: &info) {
        $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
            task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
        }
    }
    return result == KERN_SUCCESS ? info.phys_footprint : 0
}

/// A hard memory ceiling. macOS does not enforce RLIMIT_AS or RLIMIT_DATA, and the cost of drawing an SVG cannot be
/// predicted (measured: a nest of repeated parts reached 12 GB in 9 seconds), so a watching thread checks every 20
/// milliseconds and ends the process with a plain refusal when it passes `megabytes`. This is a best effort only:
/// `phys_footprint` can miss memory held in the ImageIO and CoreSVG layers. The check that is relied on for those is the
/// launcher's resident-memory check from outside (`image_rules`, `_resident_mb`), which ends the helper at 1.3 times the ceiling.
func startMemoryWatch(megabytes: Int) {
    guard megabytes > 0 else { return }
    let ceiling = UInt64(megabytes) * 1_048_576
    let watcher = Thread {
        while true {
            if footprint() > ceiling {
                refuse("This picture needs more memory to read than the app allows, so it was stopped. Save it as a smaller PNG or JPEG and choose it again.")
            }
            usleep(20_000)
        }
    }
    watcher.stackSize = 1 << 20
    watcher.start()
}

let damaged = "This picture could not be read (it may be damaged). Nothing was changed."

func source(_ path: String) throws -> CGImageSource {
    let options: [CFString: Any] = [kCGImageSourceShouldCache: false]
    guard let found = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, options as CFDictionary) else {
        throw Refusal(message: damaged)
    }
    return found
}

func number(_ properties: [CFString: Any], _ key: CFString) -> Int { (properties[key] as? NSNumber)?.intValue ?? 0 }

struct Facts {
    var type = "", frames = 1, primary = 0, width = 0, height = 0, orientation = 1, hasAlpha = false
    var colorModel = "", profile = "", depth = 0, location = false, serial = false
}

/// The header facts of picture `index` (the primary one when nil). Nothing is decoded.
func inspect(_ found: CGImageSource, index: Int?) throws -> Facts {
    var facts = Facts()
    facts.type = (CGImageSourceGetType(found) as String?) ?? ""
    facts.frames = CGImageSourceGetCount(found)
    facts.primary = CGImageSourceGetPrimaryImageIndex(found)
    guard facts.frames > 0 else { throw Refusal(message: damaged) }
    let at = index ?? facts.primary
    guard let properties = CGImageSourceCopyPropertiesAtIndex(found, at, [kCGImageSourceShouldCache: false] as CFDictionary)
            as? [CFString: Any] else { throw Refusal(message: damaged) }
    var width = number(properties, kCGImagePropertyPixelWidth), height = number(properties, kCGImagePropertyPixelHeight)
    facts.orientation = max(number(properties, kCGImagePropertyOrientation), 1)
    if (5...8).contains(facts.orientation) { swap(&width, &height) }
    facts.width = width
    facts.height = height
    facts.hasAlpha = (properties[kCGImagePropertyHasAlpha] as? Bool) ?? false
    facts.colorModel = (properties[kCGImagePropertyColorModel] as? String) ?? ""
    facts.profile = (properties[kCGImagePropertyProfileName] as? String) ?? ""
    facts.depth = number(properties, kCGImagePropertyDepth)
    facts.location = properties[kCGImagePropertyGPSDictionary] != nil
    if let exif = properties[kCGImagePropertyExifDictionary] as? [CFString: Any] {
        facts.serial = exif[kCGImagePropertyExifBodySerialNumber] != nil || exif[kCGImagePropertyExifLensSerialNumber] != nil
    }
    return facts
}

func srgb() -> CGColorSpace { CGColorSpace(name: CGColorSpace.sRGB)! }

/// An 8-bit sRGB canvas (no alpha channel) filled with black, with `image` drawn onto it: transparency becomes black.
func flatten(_ image: CGImage, width: Int, height: Int) throws -> CGImage {
    guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: srgb(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
        throw Refusal(message: damaged)
    }
    context.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    context.interpolationQuality = .high
    context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    guard let made = context.makeImage() else { throw Refusal(message: damaged) }
    return made
}

func encode(_ image: CGImage, format: String, quality: Int) -> Data? {
    let type = (format == "png" ? UTType.png : UTType.jpeg).identifier as CFString
    let data = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(data, type, 1, nil) else { return nil }
    // No metadata is added: the picture carries its pixels only (the sRGB profile comes with the canvas).
    var options: [CFString: Any] = [:]
    if format != "png" { options[kCGImageDestinationLossyCompressionQuality] = Double(quality) / 100.0 }
    CGImageDestinationAddImage(destination, image, options as CFDictionary)
    return CGImageDestinationFinalize(destination) ? data as Data : nil
}

/// Encode with the quality steps, then scale the (already small) picture down by 0.8 up to six times, as IR-9 says.
func encodeWithin(_ start: CGImage, format: String, qualities: [Int], maxBytes: Int) throws -> (Data, CGImage, Int, [String]) {
    var image = start
    var notes: [String] = []
    var shrinks = 0
    while true {
        for quality in (format == "png" ? [100] : qualities) {
            guard let data = encode(image, format: format, quality: quality) else { throw Refusal(message: damaged) }
            if data.count <= maxBytes { return (data, image, quality, notes) }
        }
        shrinks += 1
        if shrinks > 6 {
            throw Refusal(message: "This picture cannot be made small enough (\(maxBytes / 1_000_000) MB) without becoming very small. Nothing was changed.")
        }
        let width = max(1, Int((Double(image.width) * 0.8).rounded())), height = max(1, Int((Double(image.height) * 0.8).rounded()))
        image = try flatten(image, width: width, height: height)
        notes.append("shrunk to \(width) x \(height) to fit \(maxBytes / 1_000_000) MB")
    }
}

/// Bars (IR-11): from each edge, a row or column is bar when at least 98% of its pixels have every channel at most 24 and none
/// above 40 (the same test, so "at most 24" is the bar level and 40 the ceiling for a stray pixel).
func bars(_ image: CGImage) -> [String: Int] {
    let width = image.width, height = image.height
    var pixels = [UInt8](repeating: 0, count: width * height * 4)
    guard let context = CGContext(data: &pixels, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                                  space: srgb(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return [:] }
    context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    func dark(_ x: Int, _ y: Int) -> (Bool, Bool) {
        let at = (y * width + x) * 4
        let top = max(pixels[at], pixels[at + 1], pixels[at + 2])
        return (top <= 24, top <= 40)
    }
    func isBar(row: Int?, column: Int?) -> Bool {
        let count = row != nil ? width : height
        var low = 0, ok = true
        for step in 0..<count {
            let (a, b) = row != nil ? dark(step, row!) : dark(column!, step)
            if a { low += 1 }
            if !b { ok = false; break }
        }
        return ok && Double(low) >= Double(count) * 0.98
    }
    var result = ["top": 0, "bottom": 0, "left": 0, "right": 0]
    while result["top"]! < height - 1, isBar(row: result["top"]!, column: nil) { result["top"]! += 1 }
    while result["bottom"]! < height - 1 - result["top"]!, isBar(row: height - 1 - result["bottom"]!, column: nil) { result["bottom"]! += 1 }
    while result["left"]! < width - 1, isBar(row: nil, column: result["left"]!) { result["left"]! += 1 }
    while result["right"]! < width - 1 - result["left"]!, isBar(row: nil, column: width - 1 - result["right"]!) { result["right"]! += 1 }
    return result
}

func finish(_ image: CGImage, request: [String: Any], extra: [String: Any]) throws -> Never {
    guard let out = request["out"] as? String else { throw Refusal(message: "No output path was given.") }
    let format = (request["format"] as? String) == "png" ? "png" : "jpeg"
    let qualities = (request["qualities"] as? [Int]) ?? [90, 82, 74, 66, 58]
    let maxBytes = (request["maxBytes"] as? Int) ?? 8_000_000
    var image = image
    var reply = extra
    if let crop = request["crop"] as? [String: Int], let x = crop["x"], let y = crop["y"], let w = crop["w"], let h = crop["h"],
       w > 0, h > 0, x >= 0, y >= 0, x + w <= image.width, y + h <= image.height,
       let cropped = image.cropping(to: CGRect(x: x, y: y, width: w, height: h)) {
        image = try flatten(cropped, width: w, height: h)
        reply["cropped"] = true
    }
    if (request["detectBars"] as? Bool) == true { reply["bars"] = bars(image) }
    let (data, final, quality, notes) = try encodeWithin(image, format: format, qualities: qualities, maxBytes: maxBytes)
    try data.write(to: URL(fileURLWithPath: out))
    reply["width"] = final.width
    reply["height"] = final.height
    reply["bytes"] = data.count
    reply["sha256"] = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    reply["quality"] = quality
    reply["steps"] = notes
    emit(reply)
}

func run(_ request: [String: Any]) throws -> Never {
    guard let command = request["command"] as? String else { throw Refusal(message: "No command was given.") }
    switch command {
    case "formats":
        let read = (CGImageSourceCopyTypeIdentifiers() as? [String]) ?? []
        let svg = NSImage.imageTypes.contains("public.svg-image")
        let version = ProcessInfo.processInfo.operatingSystemVersion
        emit(["read": read, "svg": svg, "macOS": "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)"])
    case "inspect":
        guard let path = request["path"] as? String else { throw Refusal(message: "No picture was given.") }
        let facts = try inspect(try source(path), index: request["index"] as? Int)
        emit(["type": facts.type, "frames": facts.frames, "primary": facts.primary, "width": facts.width, "height": facts.height,
              "orientation": facts.orientation, "hasAlpha": facts.hasAlpha, "colorModel": facts.colorModel,
              "profile": facts.profile, "depth": facts.depth, "location": facts.location, "serial": facts.serial])
    case "prepare":
        guard let path = request["path"] as? String, let side = request["maxSide"] as? Int, side > 0 else {
            throw Refusal(message: "No picture or size was given.")
        }
        let found = try source(path)
        let facts = try inspect(found, index: request["index"] as? Int)
        guard facts.width > 0, facts.height > 0 else { throw Refusal(message: damaged) }
        // Never enlarged: the thumbnail size is the smaller of the limit and the picture's own longest side.
        let target = min(side, max(facts.width, facts.height))
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: target,
            kCGImageSourceShouldCacheImmediately: false,
        ]
        guard let small = CGImageSourceCreateThumbnailAtIndex(found, request["index"] as? Int ?? facts.primary, options as CFDictionary) else {
            throw Refusal(message: damaged)
        }
        let flat = try flatten(small, width: small.width, height: small.height)
        try finish(flat, request: request, extra: [
            "type": facts.type, "frames": facts.frames, "primary": facts.primary,
            "sourceWidth": facts.width, "sourceHeight": facts.height, "hasAlpha": facts.hasAlpha,
            "turned": facts.orientation != 1, "colorModel": facts.colorModel,
            "profile": facts.profile,
        ])
    case "svg":
        guard let path = request["path"] as? String, let side = request["maxSide"] as? Int, side > 0 else {
            throw Refusal(message: "No picture or size was given.")
        }
        guard NSImage.imageTypes.contains("public.svg-image"), let image = NSImage(contentsOf: URL(fileURLWithPath: path)) else {
            throw Refusal(message: damaged)
        }
        var width = Double(image.size.width), height = Double(image.size.height)
        if width < 1 || height < 1 || !width.isFinite || !height.isFinite { width = Double(side); height = Double(side) }
        // A size no picture can have (1e38 and the like) would overflow the whole-number sizes below: refused, not crashed.
        guard width <= 1e7, height <= 1e7 else {
            throw Refusal(message: "This SVG picture is too large to draw. Save it as PNG and choose it again. Nothing was changed.")
        }
        // A drawing has no pixels of its own: it is drawn at its own size when that is between 1024 and the limit, larger
        // when it is smaller than 1024 (a vector loses nothing), and scaled down when it is larger than the limit.
        let longest = max(width, height)
        let wanted = min(Double(side), max(longest, min(1024, Double(side))))
        let scale = wanted / longest
        let w = max(1, Int((width * scale).rounded())), h = max(1, Int((height * scale).rounded()))
        guard let representation = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h, bitsPerSample: 8,
                                                    samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                    colorSpaceName: .calibratedRGB, bytesPerRow: 0, bitsPerPixel: 32),
              let graphics = NSGraphicsContext(bitmapImageRep: representation) else { throw Refusal(message: damaged) }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = graphics
        image.draw(in: NSRect(x: 0, y: 0, width: w, height: h), from: .zero, operation: .sourceOver, fraction: 1)
        NSGraphicsContext.restoreGraphicsState()
        guard let drawn = representation.cgImage else { throw Refusal(message: damaged) }
        let flat = try flatten(drawn, width: w, height: h)
        try finish(flat, request: request, extra: ["type": "public.svg-image", "frames": 1, "primary": 0,
                                                   "sourceWidth": Int(width), "sourceHeight": Int(height),
                                                   "hasAlpha": true, "turned": false])
    default:
        throw Refusal(message: "Unknown command.")
    }
}

@main struct ImagePrepare {
    static func main() {
        let input = FileHandle.standardInput.readDataToEndOfFile()
        guard input.count < 100_000, let parsed = try? JSONSerialization.jsonObject(with: input) as? [String: Any] else {
            refuse("The picture request was not understood.")
        }
        if let megabytes = parsed["memoryMB"] as? Int { startMemoryWatch(megabytes: megabytes) }
        do { try run(parsed) } catch let error as Refusal { refuse(error.message) } catch { refuse(damaged) }
    }
}
