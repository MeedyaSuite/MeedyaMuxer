// What Apple's readers say about a change of picture shape inside one video track, for tests (P32, D-087).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
//   swiftc -O shapecheck.swift -o shapecheck
//   shapecheck FILE
// Prints the track's sample descriptions, then runs of samples with the same description as a passthrough read
// gives them, then runs of decoded pictures with the pixel shape each carries. Nothing is played.
// How it fits: a developer or test tool, not shipped in the app. tests/test_picture_shapes.py and tests/test_shape_joins.py
// compile it with swiftc and run it on files the joiner made, to prove that Apple's own reader sees a consistent picture
// shape (size, pixel aspect ratio, field count) across a join (decisions P32 and D-087, as named in the title above).
// Output on standard output: first the track's format descriptions (the stored codec settings) and its natural size; then, for
// a passthrough read, runs of consecutive samples that share one format description; then, for a decoded read, runs of
// decoded pictures that share one pixel size and pixel aspect ratio. A run line reads "N samples: <key>". A
// change of key inside one track is exactly the picture-shape change being tested for. Frameworks: AVFoundation
// (https://developer.apple.com/documentation/avfoundation/media-reading-and-writing) and CoreMedia.
// Limits: takes the first command-line word as the file with no check, so a missing argument crashes it (acceptable for a test tool).
import AVFoundation
// CoreMedia: format descriptions, sample buffers and time types.
import CoreMedia
// Foundation: URL, DispatchSemaphore and string helpers.
import Foundation

/// Summarise a video format description as one line of text, so two samples can be compared by comparing their lines.
/// - Parameter d: The sample or track format description.
/// - Returns: "WxH codec=<fourcc> pixelAspect=<value or none> fields=<count or ->".
func describe(_ d: CMFormatDescription) -> String {
    // Stored picture width and height in pixels.
    let dim = CMVideoFormatDescriptionGetDimensions(d)
    // All extension entries (the extra settings stored with the codec); empty if they cannot be read as a dictionary.
    let ext = CMFormatDescriptionGetExtensions(d) as? [String: Any] ?? [:]
    // The pixel aspect ratio extension (shape of one pixel), printed on one line; the word none when the file does not say.
    let par = ext["CVPixelAspectRatio"].map { "\($0)".replacingOccurrences(of: "\n", with: " ") } ?? "none"
    // CVFieldCount: 1 for progressive pictures and 2 for interlaced; a dash when absent. (The variable is called clean, though it holds the field count.)
    let clean = ext["CVFieldCount"].map { "\($0)" } ?? "-"
    // Build the line: size, the codec's four-character code, pixel aspect and field count.
    return "\(dim.width)x\(dim.height) codec=\(fourcc(CMFormatDescriptionGetMediaSubType(d))) pixelAspect=\(par) fields=\(clean)"
}
/// Turn a 32-bit FourCC code (for example 'avc1') into its four letters, taking each byte from most to least significant and reading them as Mac OS Roman text; a question mark when that fails.
func fourcc(_ v: FourCharCode) -> String { String(bytes: [UInt8((v >> 24) & 255), UInt8((v >> 16) & 255), UInt8((v >> 8) & 255), UInt8(v & 255)], encoding: .macOSRoman) ?? "?" }

// The file to inspect: the first command-line word (no check that it exists).
let path = CommandLine.arguments[1]
// Open it as an AVFoundation asset; it is only read when a track is loaded.
let asset = AVURLAsset(url: URL(fileURLWithPath: path))
// A semaphore lets the plain top-level script wait for the async Task below to finish.
let sem = DispatchSemaphore(value: 0)
// Run the async work in a Task, because loading tracks needs await.
Task {
    do {
        // Load the video tracks.
        let tracks = try await asset.loadTracks(withMediaType: .video)
        // Use the first track; with none, say so and release the waiting main thread before returning.
        guard let t = tracks.first else { print("no video track"); sem.signal(); return }
        // Every format description attached to the track (a track can hold several, which is what a join with changing shape produces).
        let descs = try await t.load(.formatDescriptions)
        // Report how many there are.
        print("track formatDescriptions (\(descs.count)):")
        // Print each, indented.
        for d in descs { print("  ", describe(d)) }
        // The track's presentation size as Apple reports it.
        print("naturalSize", try await t.load(.naturalSize))
        // passthrough read: format description per sample
        // Do two reads: passthrough (settings nil: the stored samples exactly as they are) and decoded (8-bit 4:2:0 pictures).
        for (label, settings) in [("passthrough", nil as [String: Any]?), ("decoded", [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])] {
            // A reader that decodes the asset in order.
            let reader = try AVAssetReader(asset: asset)
            // A track output with those settings (nil settings mean no decoding).
            let out = AVAssetReaderTrackOutput(track: t, outputSettings: settings)
            // Connect the output to the reader.
            reader.add(out)
            // If reading cannot start, print why and go on to the other read.
            guard reader.startReading() else { print(label, "cannot start", reader.error as Any); continue }
            // Run-length list: (key text, how many samples in a row had it).
            var runs: [(String, Int)] = []
            // Pull each sample in order until the track ends.
            while let s = out.copyNextSampleBuffer() {
                // The text that identifies this sample's shape.
                var key = ""
                // Passthrough read: the key is the sample's own format description text.
                if label == "passthrough" {
                    // A sample with no description leaves the key empty (counted as its own run).
                    if let d = CMSampleBufferGetFormatDescription(s) { key = describe(d) }
                // Decoded read: the key is the decoded picture's pixel size and pixel aspect ratio.
                } else if let img = CMSampleBufferGetImageBuffer(s) {
                    // Pixel size of the decoded picture.
                    let w = CVPixelBufferGetWidth(img), h = CVPixelBufferGetHeight(img)
                    // The picture's pixel aspect ratio attachment, on one line, or none.
                    let par = CVBufferCopyAttachment(img, kCVImageBufferPixelAspectRatioKey, nil).map { "\($0)".replacingOccurrences(of: "\n", with: " ") } ?? "none"
                    // Build the key text compared from one picture to the next.
                    key = "\(w)x\(h) pixelAspect=\(par)"
                }
                // Extend the last run when the key is unchanged, else start a new run.
                if let last = runs.last, last.0 == key { runs[runs.count - 1].1 += 1 } else { runs.append((key, 1)) }
            }
            // Show how the reader finished (status code and any error).
            print("\(label): status=\(reader.status.rawValue) error=\(String(describing: reader.error))")
            // One line per run: how many samples and what shape.
            for r in runs { print("  \(r.1) samples: \(r.0)") }
        }
    // Any error thrown in the Task is printed.
    } catch { print("error", error) }
    // Let the waiting main thread continue.
    sem.signal()
}
// Block until the Task has signalled, so the program does not exit early.
sem.wait()
