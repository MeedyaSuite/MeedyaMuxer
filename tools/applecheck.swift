// Show what Apple's own frameworks decode from a file, for tests.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// The dump tool of docs/plans/exact-starts.md 9.8 (#45, #72). Nothing is played.
//   swiftc -parse-as-library -O applecheck.swift -o applecheck
//   applecheck FILE PREFIX [SOUND]
// SOUND picks the sound track to dump, counted from 0; without it the first is dumped.
// PREFIX.frames: for every decoded picture (8-bit 4:2:0): its time, the MD5 of the whole picture and
// the MD5 of its brightness plane alone. Apple's colour planes need not match other decoders' byte for
// byte, so compare whole pictures only between Apple decodes.
// PREFIX.pcm: the chosen sound track (the first without SOUND), mono 16-bit at the track's own rate.
// PREFIX.blocks: for each decoded block of sound, its time and its number of samples, so that sound
// can be placed where the file says it belongs.
// PREFIX.chapters: every chapter AVFoundation reads: its start, its end and its name, with tabs between.
// PREFIX.meta: every whole-file tag AVFoundation reads, as identifier, tab, value, and the recording
// date it reports, as creationDate, tab, seconds since 1970.
//   applecheck --tag IN OUT mov|mp4
// writes a copy of IN carrying Apple's named camera tags, as an iPhone recording does (#104).
// How it fits: tests/apple_check.py builds this program with swiftc and runs it, then compares what Apple's decoders produce
// with what FFmpeg and the app's own code produce (exact starts, chapters, tags), so a difference is found by measurement. It is a
// developer test tool only: it is not part of the app and is not in BuildApp.command's compile list. It reads a file and writes
// result files beside PREFIX; it never plays anything and never changes the input file (only --tag writes a new copy).
// AVFoundation is Apple's media framework (https://developer.apple.com/documentation/avfoundation); AVAsset gives tracks and
// metadata (https://developer.apple.com/documentation/avfoundation/avasset) and AVMetadataItem one tag value
// (https://developer.apple.com/documentation/avfoundation/avmetadataitem).

// AVFoundation: opening the file as an asset, reading decoded frames and sound, chapters, tags and the passthrough export.
import AVFoundation
// CryptoKit: provides Insecure.MD5, used only as a fingerprint of decoded pictures, never for security (https://developer.apple.com/documentation/cryptokit).
import CryptoKit
// Foundation: URL, FileHandle, Data, Locale and exit (https://developer.apple.com/documentation/foundation).
import Foundation

/// Fingerprints one decoded picture.
///
/// Reads the picture's pixel planes row by row (skipping the padding at the end of each memory row) and hashes the bytes,
/// so two decodes compare equal only when every picture byte is equal.
/// - Parameters:
///   - image: a decoded frame; the code assumes 8-bit 4:2:0 in two planes (brightness, then interleaved colour).
///   - planes: how many planes to hash: 1 gives the brightness plane alone, 2 the whole picture.
/// - Returns: the MD5 digest as 32 lower-case hexadecimal characters.
func md5(_ image: CVPixelBuffer, planes: Int) -> String {
    // Lock the pixel memory so it can be read (read-only is cheaper and allowed); defer unlocks it however the function leaves.
    CVPixelBufferLockBaseAddress(image, .readOnly); defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    // A running MD5 hash; Insecure.MD5 is fine for a fingerprint.
    var hash = Insecure.MD5()
    // One pass per plane.
    for plane in 0..<planes {
        // Start of this plane's memory, and the number of bytes between the starts of consecutive rows (the stride, which can be larger than the visible width).
        let base = CVPixelBufferGetBaseAddressOfPlane(image, plane)!, stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane)
        // Visible bytes per row: the brightness plane has one byte per pixel; the colour plane holds interleaved Cb and Cr, so two bytes per colour sample.
        let bytes = CVPixelBufferGetWidthOfPlane(image, plane) * (plane == 0 ? 1 : 2)
        // One pass per row of this plane.
        for row in 0..<CVPixelBufferGetHeightOfPlane(image, plane) {
            // Hash exactly the visible bytes of this row, not the padding after them.
            hash.update(bufferPointer: UnsafeRawBufferPointer(start: base + row * stride, count: bytes))
        }
    }
    // Finish the hash and print it as hex: each byte as two lower-case hex digits, joined into one string.
    return hash.finalize().map { String(format: "%02x", $0) }.joined()
}

/// Prints an error message to standard error and ends the program with exit status 1; never returns (type Never).
/// - Parameter message: the sentence to show.
func fail(_ message: String) -> Never {
    // Write the message and a newline to standard error.
    FileHandle.standardError.write(Data((message + "\n").utf8))
    // Stop with a failure status so the calling test sees it.
    exit(1)
}

// The camera tags the tests write and expect to read back by name: (QuickTime metadata key name, value) pairs, as an iPhone recording carries them.
// The camera tags the tests write and expect to read back by name.
let cameraTags = [("make", "Apple"), ("model", "iPhone 99"), ("software", "17.0"),
                  ("creationdate", "2024-05-06T07:08:09+0100"),
                  ("location.ISO6709", "+51.5074-000.1278+010.000/"), ("title", "Holiday")]

/// Writes a copy of a file carrying the camera tags above, without re-encoding.
/// - Parameters:
///   - input: path of the source file.
///   - output: path of the copy to write.
///   - type: the container, .mov or .mp4.
/// - Throws: whatever the export throws; a missing export session ends the program through `fail`.
func tag(_ input: String, _ output: String, _ type: AVFileType) async throws {
    // Open the source as an asset.
    let asset = AVURLAsset(url: URL(fileURLWithPath: input))
    // The passthrough preset copies the tracks as they are (no re-encode) and only changes the metadata.
    guard let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetPassthrough) else {
        // Cannot make a session: stop.
        fail("No export session.")
    }
    // Build one QuickTime metadata item per camera tag.
    session.metadata = cameraTags.map { name, value in
        // A mutable item to fill in.
        let item = AVMutableMetadataItem()
        // The QuickTime metadata key space (the tags an iPhone writes).
        item.keySpace = .quickTimeMetadata
        // The key is com.apple.quicktime.<name>.
        item.key = "com.apple.quicktime.\(name)" as NSString
        // The value as text.
        item.value = value as NSString
        // Hand the item to map.
        return item
    }
    // Run the export and wait for it.
    try await session.export(to: URL(fileURLWithPath: output), as: type)
}

/// Lists the whole-file tags AVFoundation can read, one per line.
/// - Parameter asset: the opened file.
/// - Returns: lines of `identifier<TAB>value`, then `creationDate<TAB>seconds since 1970` when the file reports a recording date.
func tags(_ asset: AVURLAsset) async throws -> String {
    // Collected text.
    var lines = ""
    // Every metadata format the asset offers (QuickTime, iTunes and so on); the load calls are asynchronous in the current AVFoundation.
    for format in try await asset.load(.availableMetadataFormats) {
        // Every tag of that format.
        for item in try await asset.loadMetadata(for: format) {
            // Only tags whose value is text; try? turns a failure into nil so that one unreadable tag does not stop the dump.
            if let value = try? await item.load(.stringValue) {
                // Identifier such as a QuickTime or iTunes key, a tab, then the value; '?' when it has no identifier.
                lines += "\(item.identifier?.rawValue ?? "?")\t\(value)\n"
            }
        }
    }
    // The recording date, when the file has one, as whole seconds since 1970.
    if let created = try await asset.load(.creationDate), let date = try await created.load(.dateValue) {
        // Add it as the last line.
        lines += "creationDate\t\(Int(date.timeIntervalSince1970))\n"
    }
    // Hand back the text.
    return lines
}

/// Lists the chapters AVFoundation reads from a file.
/// - Parameter asset: the opened file.
/// - Returns: lines of `start<TAB>end<TAB>name`, times in seconds with six decimals.
func chapters(_ asset: AVURLAsset) async throws -> String {
    // Ask for chapters in every language the file has, then the user's preferred languages, then 'und' (undetermined).
    var languages = try await asset.load(.availableChapterLocales).map { $0.identifier }
    // Add the preferred and fallback languages.
    languages += Locale.preferredLanguages + ["und"]
    // Collected text.
    var lines = ""
    // One metadata group per chapter.
    for group in try await asset.loadChapterMetadataGroups(bestMatchingPreferredLanguages: languages) {
        // The chapter name starts empty.
        var name = ""
        // Take the first title item of the group.
        for item in AVMetadataItem.metadataItems(from: group.items, filteredByIdentifier: .commonIdentifierTitle) {
            // The first title that loads is the name; stop looking.
            if let value = try? await item.load(.stringValue) { name = value; break }
        }
        // Start and end times, then the name; the name is added on the next line.
        lines += String(format: "%.6f\t%.6f\t", group.timeRange.start.seconds, group.timeRange.end.seconds)
            + name + "\n"
    // End the line.
    }
    // Hand back the text.
    return lines
}

/// The program entry point. Command lines: `applecheck --tag IN OUT mov|mp4` or `applecheck FILE PREFIX [SOUND]` (see the header).
/// Writes the PREFIX.meta, .chapters, .frames, .pcm and .blocks files and prints a line for each decoded track.
/// Does nothing when no video track or sound track exists for that part.
@main struct Dump {
    // Asynchronous main so the await calls below can be used.
    static func main() async {
        // The command line: args[0] is the program name.
        let args = CommandLine.arguments
        // Tag mode.
        if args.count == 5 && args[1] == "--tag" {
            // Pick the container from the last argument and write the copy.
            do { try await tag(args[2], args[3], args[4] == "mov" ? .mov : .mp4) }
            // Report the failure and stop.
            catch { fail("The tagged copy could not be written: \(error.localizedDescription)") }
            // Done with tag mode.
            return
        }
        // Dump mode needs FILE and PREFIX, and optionally the sound track number.
        guard args.count == 3 || args.count == 4 else { fail("Use: applecheck FILE PREFIX [SOUND]") }
        // Which sound track to dump, counted from 0; a SOUND value that is not a whole number of 0 or more is refused rather than read as 0.
        var wanted = 0
        if args.count == 4 {
            guard let number = Int(args[3]), number >= 0 else { fail("SOUND must be a track number counted from 0, not \(args[3])") }
            wanted = number
        }
        // Open the file as an asset.
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        // Any failure below ends the program through `fail`.
        do {
            // The tags file.
            try await tags(asset).write(toFile: args[2] + ".meta", atomically: true, encoding: .utf8)
            // The chapters file.
            try await chapters(asset).write(toFile: args[2] + ".chapters", atomically: true, encoding: .utf8)
            // The first video track, if any.
            if let track = try await asset.loadTracks(withMediaType: .video).first {
                // A reader decodes the track to pixel buffers.
                let reader = try AVAssetReader(asset: asset)
                // Ask for 8-bit 4:2:0 in two planes (brightness, then interleaved colour), the format the header says is compared.
                let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
                    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])
                // Attach the output to the reader.
                reader.add(output)
                // Collected text for the frames file.
                var lines = ""
                // Start decoding; a false return is caught by the status check below.
                if reader.startReading() {
                    // Take decoded pictures one at a time until none are left.
                    while let sample = output.copyNextSampleBuffer() {
                        // Skip samples with no picture.
                        if let image = CMSampleBufferGetImageBuffer(sample) {
                            // A line per picture: its presentation time in seconds, the MD5 of the whole picture and the MD5 of the brightness plane alone.
                            lines += String(format: "%.6f ", CMSampleBufferGetPresentationTimeStamp(sample).seconds)
                                + md5(image, planes: CVPixelBufferGetPlaneCount(image)) + " "
                                + md5(image, planes: 1) + "\n"
                        }
                    }
                }
                // A reader that did not run to the end means the video could not be decoded; stop with the reason.
                guard reader.status == .completed else {
                    fail("Video could not be decoded: \(reader.error?.localizedDescription ?? "unknown")")
                }
                // Write the frames file.
                try lines.write(toFile: args[2] + ".frames", atomically: true, encoding: .utf8)
                // Say it worked.
                print("video completed")
            }
            // The chosen sound track (the first when SOUND is not given), if any.
            if let track = try await asset.loadTracks(withMediaType: .audio).dropFirst(wanted).first {
                // A reader for the sound.
                let reader = try AVAssetReader(asset: asset)
                // The track's own sample rate from its format description; 48000 if it states none.
                let rate = try await track.load(.formatDescriptions).first
                    .flatMap { CMAudioFormatDescriptionGetStreamBasicDescription($0)?.pointee.mSampleRate } ?? 48000
                // Ask for decoded sound as mono, 16-bit, little-endian, integer PCM at the track's own rate.
                let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
                    AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false,
                    AVLinearPCMIsBigEndianKey: false, AVNumberOfChannelsKey: 1, AVSampleRateKey: rate])
                // Attach the output to the reader.
                reader.add(output)
                // The raw sound bytes and the text for the blocks file.
                var data = Data(), blocks = ""
                // Start decoding.
                if reader.startReading() {
                    // Take decoded blocks of sound one at a time until none are left.
                    while let sample = output.copyNextSampleBuffer() {
                        // The block's bytes; skip a block with none.
                        guard let buffer = CMSampleBufferGetDataBuffer(sample) else { continue }
                        // Size in bytes.
                        let length = CMBlockBufferGetDataLength(buffer)
                        // An empty block carries nothing.
                        if length == 0 { continue }
                        // A buffer to copy into.
                        var bytes = [UInt8](repeating: 0, count: length)
                        // Copy the block's bytes out.
                        CMBlockBufferCopyDataBytes(buffer, atOffset: 0, dataLength: length, destination: &bytes)
                        // Append them to the sound.
                        data.append(contentsOf: bytes)
                        // A line per block: its presentation time in seconds and its number of samples (two bytes each).
                        blocks += String(format: "%.9f %d\n",
                                         CMSampleBufferGetPresentationTimeStamp(sample).seconds, length / 2)
                    }
                }
                // A reader that did not run to the end means the sound could not be decoded.
                guard reader.status == .completed else {
                    fail("Sound could not be decoded: \(reader.error?.localizedDescription ?? "unknown")")
                }
                // Write the raw sound file.
                try data.write(to: URL(fileURLWithPath: args[2] + ".pcm"))
                // Write the blocks file.
                try blocks.write(toFile: args[2] + ".blocks", atomically: true, encoding: .utf8)
                // Report the rate and the number of samples written.
                print("audio rate", Int(rate), "samples", data.count / 2)
            }
        // A file that cannot be opened or written ends the program here.
        } catch {
            fail("The file could not be read: \(error.localizedDescription)")
        }
    }
}
