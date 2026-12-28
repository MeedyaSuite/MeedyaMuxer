// ImagePrepare: reads one picture file in its own process and writes it as a bounded-size JPEG or PNG.
// Copyright © 2026 MWBM Partners. All rights reserved.
// File purpose: ImagePrepare, a small separate program (built from this one file by BuildApp.command into
// Contents/MacOS/ImagePrepare) that the Python worker starts for every picture it must read, so that a damaged or hostile
// picture can crash or be stopped here without touching the main worker. It reads a picture with ImageIO, shrinks it,
// flattens any transparency onto black, and writes a JPEG or PNG no larger than a byte limit.
// How it fits: the launcher is src/engine/image_rules.py (it sends the JSON request, enforces a time limit and watches resident
// memory from outside). Plan: docs/plans/image-limits-and-conversion.md. ImageIO: https://developer.apple.com/documentation/imageio
// Contract: exit 0 with one JSON object on success; exit 2 with {"error": "..."} for a plain-words refusal.
//
// docs/plans/image-limits-and-conversion.md section 5.1 (IR-4 to IR-11). One JSON object on standard input, one on standard
// output; exit 0 on success, exit 2 with {"error": "..."} for a plain refusal. Commands:
//   formats                                  what this macOS can read (asked at run time, never assumed)
//   inspect {path}                           the header only: type, frames, size after turning, alpha, colour, GPS
//   prepare {path, maxSide, format, qualities, maxBytes, out, index?, crop?, detectBars?}
//                                            decode-time downscale (ImageIO thumbnail), turn, flatten onto black, encode
//   svg {path, maxSide, format, qualities, maxBytes, out}
//                                            draw an already cleaned SVG with AppKit's own renderer (it fetches nothing)
//   textCheck {paths}                        how much printed text each picture shows (D-374): only {lines, area} per picture
//                                            leave this program; the words are never read out or logged (D-272)
// The big picture is never decoded at full size: ImageIO is asked for the thumbnail at the target size, so peak memory
// follows the OUTPUT size (measured: 132 MB for 2160 and 515 MB for 5000 from a 16000 by 16000 transparent PNG).

// AppKit: NSImage and NSBitmapImageRep draw SVG pictures (ImageIO cannot). https://developer.apple.com/documentation/appkit
import AppKit
// CoreGraphics: CGImage, CGContext and colour spaces. https://developer.apple.com/documentation/coregraphics
import CoreGraphics
// CryptoKit: SHA-256, to give the caller a checksum of the written file. https://developer.apple.com/documentation/cryptokit/sha256
import CryptoKit
// Foundation: files, JSON and process information. https://developer.apple.com/documentation/foundation
import Foundation
// ImageIO: reads and writes image files without a view. https://developer.apple.com/documentation/imageio
import ImageIO
// UniformTypeIdentifiers: UTType.png and UTType.jpeg give the file-type names ImageIO wants. https://developer.apple.com/documentation/uniformtypeidentifiers
import UniformTypeIdentifiers
// Vision: Apple's own on-device text recognition (no network). https://developer.apple.com/documentation/vision
import Vision
// Darwin: the C library (exit, usleep) and Mach calls for the memory reading.
import Darwin

/// A plain-words refusal. Thrown by every step below; `run`'s caller turns it into {"error": message} and exit code 2.
/// The message is shown to the user as it stands.
struct Refusal: Error { let message: String }

/// Write one JSON object and a new line on standard output, then end the process. Never returns.
/// - Parameters: object is the reply; code is the exit status (0 success, 2 refusal).
/// Keys are sorted so the output is stable for tests. If encoding fails the reply is an empty object, never a crash.
func emit(_ object: [String: Any], code: Int32 = 0) -> Never {
    // try? turns an encoding error into nil, and ?? then falls back to the two bytes of an empty JSON object.
    let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data("{}".utf8)
    // Write the JSON bytes to standard output (the pipe the Python launcher reads).
    FileHandle.standardOutput.write(data)
    // A trailing new line so the reader sees a complete line.
    FileHandle.standardOutput.write(Data("\n".utf8))
    // End the process now with the given status; the Never return type tells Swift nothing follows.
    exit(code)
}

/// Refuse with a message: emit {"error": message} and exit with status 2 (a plain refusal rather than a crash).
func refuse(_ message: String) -> Never { emit(["error": message], code: 2) }

/// This process's own memory in use (what Activity Monitor calls Memory), in bytes; 0 when it cannot be read.
/// Uses the Mach call task_info with the TASK_VM_INFO record, whose phys_footprint is the figure macOS bills to the process.
func footprint() -> UInt64 {
    // An empty (zeroed) record the kernel fills in.
    var info = task_vm_info_data_t()
    // The record's size counted in 32-bit words, as task_info wants (it updates this to the words it wrote).
    var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    // Temporarily view the record as raw memory so a C function can write to it.
    let result = withUnsafeMutablePointer(to: &info) {
        // Treat the same bytes as an array of integer_t, the type task_info expects.
        $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
            // Ask the kernel about this process (mach_task_self_) for the VM statistics flavour.
            task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
        }
    }
    // Return the footprint when the call succeeded, otherwise 0.
    return result == KERN_SUCCESS ? info.phys_footprint : 0
}

/// A hard memory ceiling. macOS does not enforce RLIMIT_AS or RLIMIT_DATA, and the cost of drawing an SVG cannot be
/// predicted (measured: a nest of repeated parts reached 12 GB in 9 seconds), so a watching thread checks every 20
/// milliseconds and ends the process with a plain refusal when it passes `megabytes`. This is a best effort only:
/// `phys_footprint` can miss memory held in the ImageIO and CoreSVG layers. The check that is relied on for those is the
/// launcher's resident-memory check from outside (`image_rules`, `_resident_mb`), which ends the helper at 1.3 times the ceiling.
/// - Parameter megabytes: the ceiling in MB; zero or less turns the watch off.
/// Side effects: starts a background thread that lives until the process ends.
func startMemoryWatch(megabytes: Int) {
    // No limit given: do nothing.
    guard megabytes > 0 else { return }
    // Megabytes to bytes (1,048,576 bytes per MB).
    let ceiling = UInt64(megabytes) * 1_048_576
    // A background thread running this closure.
    let watcher = Thread {
        // Loop forever; the process ends before the thread does.
        while true {
            // Over the ceiling?
            if footprint() > ceiling {
                // Refuse and exit; this ends the whole process, not only the thread.
                refuse("This picture needs more memory to read than the app allows, so it was stopped. Save it as a smaller PNG or JPEG and choose it again.")
            }
            // Sleep 20,000 microseconds (20 ms) between checks so the watcher uses almost no time.
            usleep(20_000)
        }
    }
    // A small 1 MiB stack is enough for this loop.
    watcher.stackSize = 1 << 20
    // Start the thread now.
    watcher.start()
}

// The one message used for any picture that cannot be read, so every failure reads the same to the user (and it says nothing was changed).
let damaged = "This picture could not be read (it may be damaged). Nothing was changed."

/// Open the picture file for ImageIO. Throws Refusal when it cannot be opened.
func source(_ path: String) throws -> CGImageSource {
    // shouldCache false: do not keep decoded pixels in memory.
    let options: [CFString: Any] = [kCGImageSourceShouldCache: false]
    // CGImageSourceCreateWithURL does not read the whole file; it opens a lazy source. Returns nil for an unreadable file.
    guard let found = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, options as CFDictionary) else {
        // Refuse in plain words.
        throw Refusal(message: damaged)
    }
    // Return the opened source.
    return found
}

/// Read an integer property from ImageIO's property dictionary (NSNumber cast to Int), or 0 when it is missing.
func number(_ properties: [CFString: Any], _ key: CFString) -> Int { (properties[key] as? NSNumber)?.intValue ?? 0 }

/// The facts read from a picture header: file type, number of frames, primary frame, size (after turning), turn code, whether it has an alpha channel, colour model, profile name, bit depth, whether it carries GPS data, and whether it carries a camera or lens serial number.
struct Facts {
    // Defaults are 'nothing known': orientation 1 means upright (EXIF orientation values run 1 to 8).
    var type = "", frames = 1, primary = 0, width = 0, height = 0, orientation = 1, hasAlpha = false
    // Colour model and profile name are text; the last two flags are privacy facts the app reports to the user.
    var colorModel = "", profile = "", depth = 0, location = false, serial = false
}

/// The header facts of picture `index` (the primary one when nil). Nothing is decoded.
/// - Parameters: found is the opened image source; index picks one frame (a multi-frame file), or nil for the primary one.
/// - Returns: the Facts. Width and height are the size after turning.
/// - Throws: Refusal when there are no frames or the header cannot be read.
func inspect(_ found: CGImageSource, index: Int?) throws -> Facts {
    // Start with defaults.
    var facts = Facts()
    // The type identifier of the file (such as public.png), or empty when unknown.
    facts.type = (CGImageSourceGetType(found) as String?) ?? ""
    // How many frames the file holds.
    facts.frames = CGImageSourceGetCount(found)
    // The file's own idea of its main frame.
    facts.primary = CGImageSourceGetPrimaryImageIndex(found)
    // No frames means damaged.
    guard facts.frames > 0 else { throw Refusal(message: damaged) }
    // Use the requested frame or, when none was asked for, the primary one.
    let at = index ?? facts.primary
    // Read that frame's properties without decoding (shouldCache false).
    guard let properties = CGImageSourceCopyPropertiesAtIndex(found, at, [kCGImageSourceShouldCache: false] as CFDictionary)
            // Throw if the properties cannot be read (the cast to a dictionary fails).
            as? [CFString: Any] else { throw Refusal(message: damaged) }
    // Pixel width and height as the header states them.
    var width = number(properties, kCGImagePropertyPixelWidth), height = number(properties, kCGImagePropertyPixelHeight)
    // EXIF orientation, with a missing or zero value taken as 1.
    facts.orientation = max(number(properties, kCGImagePropertyOrientation), 1)
    // Orientations 5 to 8 turn the picture by a quarter turn, so width and height swap to give the size as it will be seen.
    if (5...8).contains(facts.orientation) { swap(&width, &height) }
    // Store the width after turning.
    facts.width = width
    // Store the height after turning.
    facts.height = height
    // Whether the header says there is transparency.
    facts.hasAlpha = (properties[kCGImagePropertyHasAlpha] as? Bool) ?? false
    // The colour model such as RGB or Gray.
    facts.colorModel = (properties[kCGImagePropertyColorModel] as? String) ?? ""
    // The embedded colour profile name.
    facts.profile = (properties[kCGImagePropertyProfileName] as? String) ?? ""
    // Bits per colour channel.
    facts.depth = number(properties, kCGImagePropertyDepth)
    // A GPS dictionary means the picture carries a location; only its presence is reported, not the position.
    facts.location = properties[kCGImagePropertyGPSDictionary] != nil
    // Camera and lens serial numbers live in the EXIF dictionary.
    if let exif = properties[kCGImagePropertyExifDictionary] as? [CFString: Any] {
        // Either serial number present means true.
        facts.serial = exif[kCGImagePropertyExifBodySerialNumber] != nil || exif[kCGImagePropertyExifLensSerialNumber] != nil
    }
    // Return the facts.
    return facts
}

/// The standard sRGB colour space, shared by every canvas here. The force unwrap is safe because sRGB always exists.
func srgb() -> CGColorSpace { CGColorSpace(name: CGColorSpace.sRGB)! }

/// An 8-bit sRGB canvas (no alpha channel) filled with black, with `image` drawn onto it: transparency becomes black.
/// Also used to rescale and crop, since a draw into a new canvas resamples. Throws Refusal when the canvas cannot be made
/// (for example an absurd size).
func flatten(_ image: CGImage, width: Int, height: Int) throws -> CGImage {
    // Make a bitmap context: no pixel buffer given (nil, so Core Graphics owns it), 8 bits per channel, bytesPerRow 0 so it picks the row size.
    guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                  // noneSkipLast: four bytes per pixel with the last unused, so there is no alpha channel.
                                  space: srgb(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
        // Refuse in plain words when the context cannot be made.
        throw Refusal(message: damaged)
    }
    // Fill colour: opaque black.
    context.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
    // Fill the whole canvas, so any transparent part of the picture ends up black.
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    // High-quality resampling when the picture is scaled.
    context.interpolationQuality = .high
    // Draw the picture over the black.
    context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    // Take the finished picture out of the context.
    guard let made = context.makeImage() else { throw Refusal(message: damaged) }
    // Return it.
    return made
}

/// Encode one picture to JPEG or PNG bytes. Returns nil if the encoder fails.
/// - Parameters: format is "png" or anything else for JPEG; quality is 0 to 100 and only used for JPEG.
func encode(_ image: CGImage, format: String, quality: Int) -> Data? {
    // UTType gives the type identifier string ImageIO needs.
    let type = (format == "png" ? UTType.png : UTType.jpeg).identifier as CFString
    // A growable buffer ImageIO writes into.
    let data = NSMutableData()
    // A destination for one image of that type.
    guard let destination = CGImageDestinationCreateWithData(data, type, 1, nil) else { return nil }
    // No metadata is added: the picture carries its pixels only (the sRGB profile comes with the canvas).
    // The encoder options.
    var options: [CFString: Any] = [:]
    // JPEG only: set the compression quality as a number from 0 to 1.
    if format != "png" { options[kCGImageDestinationLossyCompressionQuality] = Double(quality) / 100.0 }
    // Add the picture to the destination.
    CGImageDestinationAddImage(destination, image, options as CFDictionary)
    // Finalize writes the file; success returns the bytes, failure nil.
    return CGImageDestinationFinalize(destination) ? data as Data : nil
}

/// Encode with the quality steps, then scale the picture down by 0.8, up to ten times (D-377: a raised ceiling can start from a very large picture), as IR-9 says.
/// - Parameters: qualities are the JPEG qualities tried in order (a PNG is tried once); maxBytes is the size limit.
/// - Returns: the bytes, the picture that was encoded, the quality used, and a note for each shrink.
/// - Throws: Refusal when even ten shrinks are not small enough.
func encodeWithin(_ start: CGImage, format: String, qualities: [Int], maxBytes: Int) throws -> (Data, CGImage, Int, [String]) {
    // The current picture, which may be replaced by a smaller one.
    var image = start
    // Plain-words notes of each shrink, for the log.
    var notes: [String] = []
    // How many shrinks so far.
    var shrinks = 0
    // Repeat until it fits or gives up.
    while true {
        // PNG has no quality, so one pass at 100; JPEG tries each quality in turn.
        for quality in (format == "png" ? [100] : qualities) {
            // Encode, or refuse when the encoder fails.
            guard let data = encode(image, format: format, quality: quality) else { throw Refusal(message: damaged) }
            // Fits: return it.
            if data.count <= maxBytes { return (data, image, quality, notes) }
        }
        // Nothing fitted: another shrink.
        shrinks += 1
        // An eleventh shrink is over the limit.
        if shrinks > 10 {
            // Refuse and say the size limit that could not be met.
            throw Refusal(message: "This picture cannot be made small enough (\(maxBytes / 1_000_000) MB) without becoming very small. Nothing was changed.")
        }
        // Each side is 80 percent of the last, rounded and never below 1 pixel.
        let width = max(1, Int((Double(image.width) * 0.8).rounded())), height = max(1, Int((Double(image.height) * 0.8).rounded()))
        // Draw the picture at the smaller size.
        image = try flatten(image, width: width, height: height)
        // Record the step in words.
        notes.append("shrunk to \(width) x \(height) to fit \(maxBytes / 1_000_000) MB")
    }
}

/// Bars (IR-11): from each edge, a row or column is bar when at least 98% of its pixels have every channel at most 24 and none
/// above 40 (the same test, so "at most 24" is the bar level and 40 the ceiling for a stray pixel).
/// - Returns: the number of bar rows at the top and bottom and bar columns at the left and right, for letterbox and pillarbox detection.
func bars(_ image: CGImage) -> [String: Int] {
    // Size in pixels.
    let width = image.width, height = image.height
    // A pixel buffer, four bytes per pixel (RGB plus one unused byte).
    var pixels = [UInt8](repeating: 0, count: width * height * 4)
    // Draw the picture into that buffer: the context writes straight into `pixels`.
    guard let context = CGContext(data: &pixels, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                                  // A failed context gives no bars.
                                  space: srgb(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return [:] }
    // The drawing fills the buffer with the picture's pixels.
    context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    /// A helper: for pixel (x, y), return (is dark, is not bright), where dark means the brightest channel is at most 24 and not bright means at most 40.
    func dark(_ x: Int, _ y: Int) -> (Bool, Bool) {
        // Position of the pixel in the buffer (four bytes each).
        let at = (y * width + x) * 4
        // The brightest of the red, green and blue values.
        let top = max(pixels[at], pixels[at + 1], pixels[at + 2])
        // The two thresholds as a pair.
        return (top <= 24, top <= 40)
    }
    /// A helper: whether a whole row (or a whole column) is a bar. Exactly one of the two arguments is given.
    func isBar(row: Int?, column: Int?) -> Bool {
        // Number of pixels along it: width for a row, height for a column.
        let count = row != nil ? width : height
        // low counts dark pixels; ok turns false at the first too-bright pixel.
        var low = 0, ok = true
        // Go along the row or column.
        for step in 0..<count {
            // Read each pixel of the row or column.
            let (a, b) = row != nil ? dark(step, row!) : dark(column!, step)
            // Count dark ones.
            if a { low += 1 }
            // One bright pixel disqualifies the line at once.
            if !b { ok = false; break }
        }
        // A bar when none is too bright and at least 98 percent are dark.
        return ok && Double(low) >= Double(count) * 0.98
    }
    // Bar sizes found, in pixels, by edge.
    var result = ["top": 0, "bottom": 0, "left": 0, "right": 0]
    // Top: count rows from the top while they are bars, always leaving at least one row.
    while result["top"]! < height - 1, isBar(row: result["top"]!, column: nil) { result["top"]! += 1 }
    // Bottom: the same upward from the bottom, never overlapping the top bars.
    while result["bottom"]! < height - 1 - result["top"]!, isBar(row: height - 1 - result["bottom"]!, column: nil) { result["bottom"]! += 1 }
    // Left: columns from the left.
    while result["left"]! < width - 1, isBar(row: nil, column: result["left"]!) { result["left"]! += 1 }
    // Right: columns from the right, never overlapping the left bars.
    while result["right"]! < width - 1 - result["left"]!, isBar(row: nil, column: width - 1 - result["right"]!) { result["right"]! += 1 }
    // Return the four counts.
    return result
}

/// Crop, check for bars, encode within the size limit, write the file and answer; never returns (ends the process through emit).
/// - Parameters: image is the flattened picture; request is the caller's JSON (out, format, qualities, maxBytes, crop, detectBars); extra is facts to add to the reply.
/// - Throws: Refusal for a missing output path or when the picture cannot be made small enough; or a file-writing error.
func finish(_ image: CGImage, request: [String: Any], extra: [String: Any]) throws -> Never {
    // The output path is required.
    guard let out = request["out"] as? String else { throw Refusal(message: "No output path was given.") }
    // Anything but "png" means JPEG.
    let format = (request["format"] as? String) == "png" ? "png" : "jpeg"
    // Quality steps, with defaults from the plan if the request has none.
    let qualities = (request["qualities"] as? [Int]) ?? [90, 82, 74, 66, 58]
    // Size limit in bytes (default 8 MB).
    let maxBytes = (request["maxBytes"] as? Int) ?? 8_000_000
    // A local mutable copy of the picture.
    var image = image
    // The reply starts with the facts the caller passed in.
    var reply = extra
    // A crop is applied only when all four numbers exist, are positive or not negative, and lie inside the picture.
    if let crop = request["crop"] as? [String: Int], let x = crop["x"], let y = crop["y"], let w = crop["w"], let h = crop["h"],
       w > 0, h > 0, x >= 0, y >= 0, x + w <= image.width, y + h <= image.height,
       let cropped = image.cropping(to: CGRect(x: x, y: y, width: w, height: h)) {
        // Cropping then flattening gives a fresh picture exactly w by h.
        image = try flatten(cropped, width: w, height: h)
        // Tell the caller the crop was applied.
        reply["cropped"] = true
    }
    // Bar detection is optional; it runs on the (cropped) picture.
    if (request["detectBars"] as? Bool) == true { reply["bars"] = bars(image) }
    // Encode, shrinking if needed.
    let (data, final, quality, notes) = try encodeWithin(image, format: format, qualities: qualities, maxBytes: maxBytes)
    // Write the bytes to the output file.
    try data.write(to: URL(fileURLWithPath: out))
    // Report the final size.
    reply["width"] = final.width
    reply["height"] = final.height
    // Report the file size in bytes.
    reply["bytes"] = data.count
    // A SHA-256 of the written bytes as lower-case hex, so the caller can check the file it reads.
    reply["sha256"] = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    // Report the quality used.
    reply["quality"] = quality
    // Report the shrink notes.
    reply["steps"] = notes
    // Send the reply and end the process.
    emit(reply)
}

/// Run one command from the JSON request: formats, inspect, prepare or svg. Never returns (each branch ends in emit or refuses).
func run(_ request: [String: Any]) throws -> Never {
    // Every request must name a command.
    guard let command = request["command"] as? String else { throw Refusal(message: "No command was given.") }
    // Choose the command.
    switch command {
    // formats: what this macOS can read, asked at run time.
    case "formats":
        // ImageIO's list of readable type identifiers.
        let read = (CGImageSourceCopyTypeIdentifiers() as? [String]) ?? []
        // Whether AppKit can read SVG on this macOS version.
        let svg = NSImage.imageTypes.contains("public.svg-image")
        // The macOS version, for the log.
        let version = ProcessInfo.processInfo.operatingSystemVersion
        emit(["read": read, "svg": svg, "macOS": "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)"])
    // inspect: header facts only.
    case "inspect":
        // A path is required.
        guard let path = request["path"] as? String else { throw Refusal(message: "No picture was given.") }
        // Open it and read the facts for the requested frame.
        let facts = try inspect(try source(path), index: request["index"] as? Int)
        // Reply with the facts as JSON values.
        emit(["type": facts.type, "frames": facts.frames, "primary": facts.primary, "width": facts.width, "height": facts.height,
              "orientation": facts.orientation, "hasAlpha": facts.hasAlpha, "colorModel": facts.colorModel,
              "profile": facts.profile, "depth": facts.depth, "location": facts.location, "serial": facts.serial])
    // prepare: decode at the target size and write the result.
    case "prepare":
        // A path and a positive size limit are required.
        guard let path = request["path"] as? String, let side = request["maxSide"] as? Int, side > 0 else {
            throw Refusal(message: "No picture or size was given.")
        }
        // Open the picture.
        let found = try source(path)
        // Read the header facts.
        let facts = try inspect(found, index: request["index"] as? Int)
        // A zero size means unreadable.
        guard facts.width > 0, facts.height > 0 else { throw Refusal(message: damaged) }
        // Never enlarged: the thumbnail size is the smaller of the limit and the picture's own longest side.
        // The longest side the thumbnail may have.
        let target = min(side, max(facts.width, facts.height))
        // ImageIO thumbnail options: always make a thumbnail, apply the turn code, set the longest side, and do not hold the decoded pixels.
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: target,
            kCGImageSourceShouldCacheImmediately: false,
        ]
        // Decode only at the target size, which keeps memory in proportion to the output.
        guard let small = CGImageSourceCreateThumbnailAtIndex(found, request["index"] as? Int ?? facts.primary, options as CFDictionary) else {
            throw Refusal(message: damaged)
        }
        // Flatten onto black.
        let flat = try flatten(small, width: small.width, height: small.height)
        // Write the file and answer, with the source's facts added.
        try finish(flat, request: request, extra: [
            "type": facts.type, "frames": facts.frames, "primary": facts.primary,
            "sourceWidth": facts.width, "sourceHeight": facts.height, "hasAlpha": facts.hasAlpha,
            "turned": facts.orientation != 1, "colorModel": facts.colorModel,
            "profile": facts.profile,
        ])
    // svg: draw an already cleaned SVG with AppKit's own renderer (it fetches nothing).
    case "svg":
        // A path and a positive size limit are required.
        guard let path = request["path"] as? String, let side = request["maxSide"] as? Int, side > 0 else {
            throw Refusal(message: "No picture or size was given.")
        }
        // The system must support SVG, and the file must load as an image.
        guard NSImage.imageTypes.contains("public.svg-image"), let image = NSImage(contentsOf: URL(fileURLWithPath: path)) else {
            throw Refusal(message: damaged)
        }
        // The SVG's own size in points.
        var width = Double(image.size.width), height = Double(image.size.height)
        // A missing or non-finite size is replaced by the limit.
        if width < 1 || height < 1 || !width.isFinite || !height.isFinite { width = Double(side); height = Double(side) }
        // A size no picture can have (1e38 and the like) would overflow the whole-number sizes below: refused, not crashed.
        // More than ten million points on a side is refused.
        guard width <= 1e7, height <= 1e7 else {
            throw Refusal(message: "This SVG picture is too large to draw. Save it as PNG and choose it again. Nothing was changed.")
        }
        // A drawing has no pixels of its own: it is drawn at its own size when that is between 1024 and the limit, larger
        // when it is smaller than 1024 (a vector loses nothing), and scaled down when it is larger than the limit.
        // The longest side.
        let longest = max(width, height)
        // Target longest side, clamped between 1024 (or the limit if smaller) and the limit.
        let wanted = min(Double(side), max(longest, min(1024, Double(side))))
        // The scale factor.
        let scale = wanted / longest
        // Pixel size, never below 1.
        let w = max(1, Int((width * scale).rounded())), h = max(1, Int((height * scale).rounded()))
        // A bitmap with an alpha channel to draw into.
        guard let representation = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h, bitsPerSample: 8,
                                                    samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                    colorSpaceName: .calibratedRGB, bytesPerRow: 0, bitsPerPixel: 32),
              let graphics = NSGraphicsContext(bitmapImageRep: representation) else { throw Refusal(message: damaged) }
        // Start a drawing session.
        NSGraphicsContext.saveGraphicsState()
        // Direct drawing to the bitmap.
        NSGraphicsContext.current = graphics
        // Draw the SVG across it, over transparent background.
        image.draw(in: NSRect(x: 0, y: 0, width: w, height: h), from: .zero, operation: .sourceOver, fraction: 1)
        // Restore the previous drawing state.
        NSGraphicsContext.restoreGraphicsState()
        // Turn the bitmap into a CGImage.
        guard let drawn = representation.cgImage else { throw Refusal(message: damaged) }
        // Flatten onto black.
        let flat = try flatten(drawn, width: w, height: h)
        // Write the file and answer with the SVG facts.
        try finish(flat, request: request, extra: ["type": "public.svg-image", "frames": 1, "primary": 0,
                                                   "sourceWidth": Int(width), "sourceHeight": Int(height),
                                                   "hasAlpha": true, "turned": false])
    // textCheck: count the lines of readable text in each picture and the share of the picture they cover (D-374).
    case "textCheck":
        // A short list of picture paths is required (a chapter has at most about 20 candidate pictures).
        guard let paths = request["paths"] as? [String], paths.count <= 64 else { throw Refusal(message: "No pictures were given.") }
        // One answer for each picture, in the order given.
        var answers: [[String: Any]] = []
        // Look at each picture on its own, so memory is released between pictures.
        for path in paths {
            // The answer for this picture: failed unless the check ran.
            var answer: [String: Any] = ["failed": true]
            // autoreleasepool frees the picture's memory at the end of each pass.
            autoreleasepool {
                // Open the picture and decode it (these are small, about 640 pixels wide).
                guard let found = try? source(path), let image = CGImageSourceCreateImageAtIndex(found, 0, nil) else { return }
                // The text request: quick recognition, no language correction, fixed version 3 (macOS 13) so the same picture always gives the same answer.
                let text = VNRecognizeTextRequest()
                // The fast level reads printed text only, which is what titles and credits are.
                text.recognitionLevel = .fast
                // Words are not corrected against a dictionary: only whether text is there matters.
                text.usesLanguageCorrection = false
                // A fixed revision keeps the answer the same on every Mac that has it.
                text.revision = VNRecognizeTextRequestRevision3
                // Text smaller than 3 percent of the picture's height is not worth finding.
                text.minimumTextHeight = 0.03
                // Run the request on this picture.
                let handler = VNImageRequestHandler(cgImage: image, options: [:])
                // A failure leaves the answer as failed.
                guard (try? handler.perform([text])) != nil else { return }
                // The lines counted, and the share of the picture they cover.
                var lines = 0
                var area = 0.0
                // Each recognised line.
                for observation in text.results ?? [] {
                    // The best reading of the line.
                    guard let best = observation.topCandidates(1).first, best.confidence >= 0.5 else { continue }
                    // At least two letters or digits, so a stray mark is not text.
                    let letters = best.string.unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) }.count
                    guard letters >= 2 else { continue }
                    // Count the line and add the box it covers (the words themselves are dropped here).
                    lines += 1
                    area += Double(observation.boundingBox.width * observation.boundingBox.height)
                }
                // Only the two numbers leave this block.
                answer = ["lines": lines, "area": min(area, 1.0)]
            }
            // Keep the answer.
            answers.append(answer)
        }
        // Reply with the answers only.
        emit(["results": answers])
    // Anything else is refused.
    default:
        // Refuse.
        throw Refusal(message: "Unknown command.")
    }
}

/// @main marks the program's entry point (Swift 5.3+): ImagePrepare.main runs when the program starts.
@main struct ImagePrepare {
    /// Read the request, run the command, and refuse politely on any error.
    static func main() {
        // Read the whole request from standard input.
        let input = FileHandle.standardInput.readDataToEndOfFile()
        // Reject a request over 100,000 bytes or one that is not a JSON object.
        guard input.count < 100_000, let parsed = try? JSONSerialization.jsonObject(with: input) as? [String: Any] else {
            // Plain-words refusal.
            refuse("The picture request was not understood.")
        }
        // Start the memory watch when the request asks for one.
        if let megabytes = parsed["memoryMB"] as? Int { startMemoryWatch(megabytes: megabytes) }
        // Run; a Refusal is shown as its message; any other error becomes the generic unreadable message.
        do { try run(parsed) } catch let error as Refusal { refuse(error.message) } catch { refuse(damaged) }
    }
}
