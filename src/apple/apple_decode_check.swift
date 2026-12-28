// Show which pictures Apple's own decoder gives from a time on, so that a join can check them.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// AppleDecodeCheck FILE SECONDS COUNT
// Prints one line for each of the first COUNT pictures shown at or after SECONDS: its time and the MD5
// of the whole picture, decoded as 8-bit 4:2:0. Nothing is played and nothing is written. The worker
// limits how long a run may take (docs/plans/exact-starts.md 4.12, check 5).
// How it fits: BuildApp.command compiles this file into a separate helper program, AppleDecodeCheck, inside the app's
// Contents/MacOS folder, and signs it. src/engine/lead_in_checks.py runs it (the MEEDYA_APPLE_DECODE variable can name another
// build for tests) on both the source and the joined result, then compares the lines. Apple's decoder is the one a
// person's QuickTime Player and Finder preview use, so a join that FFmpeg accepts but Apple cannot decode is caught here.
// Output: one line per picture, "<presentation time in seconds, 6 decimals> <32 hex characters of MD5>", in display
// order. Errors go to standard error with exit status 1 (a bad command line, no video track, a read that cannot start or
// a decode that fails before COUNT pictures were found). Nothing is written to disk and nothing is played.
// Frameworks: AVFoundation reads and decodes the file (https://developer.apple.com/documentation/avfoundation/media-reading-and-writing),
// CryptoKit supplies the MD5 (https://developer.apple.com/documentation/cryptokit), Foundation supplies files and errors.

// AVFoundation: AVURLAsset, AVAssetReader and the track output that decode the video.
import AVFoundation
// CryptoKit: Insecure.MD5, used only as a picture fingerprint (not for security).
import CryptoKit
// Foundation: URL, FileHandle, Data, String(format:) and exit().
import Foundation

/// Print `message` on standard error and end the program with exit status 1.
/// Never returns (the `Never` result type), so callers may use it inside `guard ... else` blocks.
/// - Parameter message: The plain-English reason, without a trailing newline.
func fail(_ message: String) -> Never {
    // Standard error keeps the reason apart from the picture lines on standard output; the newline is added here.
    FileHandle.standardError.write(Data((message + "\n").utf8))
    // Exit status 1 tells the Python caller the check could not run (it is not a mismatch).
    exit(1)
}

/// Fingerprint one decoded picture as 32 lowercase hex characters (MD5 of its visible bytes, plane after plane).
/// Rows are hashed one at a time and only up to the visible width, so the padding bytes that end each row in memory
/// (the stride is larger than the row) never change the answer, and the same picture always gives the same text.
/// - Parameter image: A decoded frame in 8-bit 4:2:0 bi-planar form (plane 0 is brightness, plane 1 is Cb and Cr interleaved).
/// - Returns: The MD5 digest as hex text.
func md5(_ image: CVPixelBuffer) -> String {
    // Pin the pixel memory for reading; the deferred unlock runs when the function ends, however it ends.
    CVPixelBufferLockBaseAddress(image, .readOnly); defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    // Start an MD5 hash that can be fed in pieces (Insecure: MD5 is only a comparison fingerprint here).
    var hash = Insecure.MD5()
    // A 4:2:0 bi-planar picture has two planes: brightness, then colour.
    for plane in 0..<CVPixelBufferGetPlaneCount(image) {
        // Address of the first byte of this plane (force-unwrapped: a locked buffer always has one).
        let base = CVPixelBufferGetBaseAddressOfPlane(image, plane)!
        // Bytes from the start of one row to the start of the next, including padding.
        let stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane)
        // Visible bytes per row: plane 0 holds one byte per pixel; plane 1 holds interleaved Cb,Cr pairs, so two bytes per colour sample.
        let bytes = CVPixelBufferGetWidthOfPlane(image, plane) * (plane == 0 ? 1 : 2)
        // Visit every row of the plane.
        for row in 0..<CVPixelBufferGetHeightOfPlane(image, plane) {
            // Feed exactly the visible bytes of this row into the hash, skipping the padding.
            hash.update(bufferPointer: UnsafeRawBufferPointer(start: base + row * stride, count: bytes))
        }
    }
    // Finish the hash and write each of its 16 bytes as two hex digits.
    return hash.finalize().map { String(format: "%02x", $0) }.joined()
}

/// The command-line program: AppleDecodeCheck FILE SECONDS COUNT.
/// `@main` marks this as the entry point; `main()` is async because loading tracks is an async AVFoundation call.
@main struct AppleDecodeCheck {
    /// Entry point; ends by returning (success) or through fail() (exit status 1).
    static func main() async {
        // All command-line words; index 0 is the program path.
        let args = CommandLine.arguments
        // Need exactly FILE SECONDS COUNT, a real number of seconds and a positive whole COUNT.
        guard args.count == 4, let start = Double(args[2]), let count = Int(args[3]), count > 0 else {
            // A usage message and exit 1 when the arguments are wrong.
            fail("Use: AppleDecodeCheck FILE SECONDS COUNT")
        }
        // Open the file as an AVFoundation asset; nothing is read until a track or reader asks.
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        // A do-block so that any error thrown below reaches the catch at the end.
        do {
            // Load the first video track (an async load); a file with no video stops here.
            guard let track = try await asset.loadTracks(withMediaType: .video).first else { fail("No video track.") }
            // AVAssetReader decodes the asset's samples in order, without playing them; the initialiser can throw.
            let reader = try AVAssetReader(asset: asset)
            // Reading begins a second early, so that it crosses into the pictures asked for as playback does.
            // A decoder that stalls where a section starts is likelier to be caught that way.
            // Start one second early (never before 0) so the decoder runs into the first wanted picture as playback would, using a 1,000,000 timescale for microsecond precision. The end is open (positive infinity).
            reader.timeRange = CMTimeRange(start: CMTime(seconds: max(start - 1, 0), preferredTimescale: 1_000_000),
                                           duration: .positiveInfinity)
            // Ask for decoded 8-bit 4:2:0 bi-planar pictures (video range) rather than the stored compressed samples, so every file is compared in the same form.
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
                kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])
            // Attach the track output to the reader.
            reader.add(output)
            // startReading() returns false when decoding cannot begin; the reader's error is shown if there is one.
            guard reader.startReading() else {
                // Report the reader's own reason (or "unknown") and exit 1.
                fail("Reading could not start: \(reader.error?.localizedDescription ?? "unknown")")
            }
            // Number of pictures printed so far.
            var found = 0
            // Pull decoded samples until COUNT pictures were printed or the track ends (copyNextSampleBuffer returns nil).
            while found < count, let sample = output.copyNextSampleBuffer() {
                // A sample with no picture (for example a marker) is skipped.
                guard let image = CMSampleBufferGetImageBuffer(sample) else { continue }
                // The picture's presentation (display) time in seconds.
                let time = CMSampleBufferGetPresentationTimeStamp(sample).seconds
                // Pictures from before the start are decoded and passed over.
                // Skip pictures before the asked time; 0.001 s of slack stops a time stored with rounding from being missed.
                if time < start - 0.001 { continue }
                // Print the time (6 decimals) and the picture fingerprint on one line.
                print(String(format: "%.6f", time), md5(image))
                // Count it.
                found += 1
            }
            // Fewer pictures than asked and the reader did not finish normally means a decode fault, not a short file, so fail.
            if found < count && reader.status != .completed {
                // Stopping early without finishing: report the decoder's reason and exit 1.
                fail("Video could not be decoded: \(reader.error?.localizedDescription ?? "unknown")")
            }
            // Stop the reader and release the decoder.
            reader.cancelReading()
        // Any error thrown above: report it in words and exit 1.
        } catch {
            // Include the thrown error's description so the Python caller can show it.
            fail("The file could not be read: \(error.localizedDescription)")
        }
    }
}
