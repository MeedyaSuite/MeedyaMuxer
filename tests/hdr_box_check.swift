// Say what Apple's AVFoundation reads as the HDR10 details of a file's first video track (#193).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by test_hdr10_193.py. "hdr_box_check FILE" prints one line, "mastering HEX light HEX", with the bytes of the
// format description's mastering display and content light level extensions, or "none" for a missing one.
//
// How it fits the project: HDR10 files carry two small metadata boxes (mastering display colour volume, "mdcv",
// and content light level, "clli") inside the video sample description. The test writes those boxes and uses this
// tool as an independent check that Apple's own reader sees the same bytes. Exit status 1 with a message when
// the file has no video track or no format description.
// Import the framework that opens media files and loads their tracks.
import AVFoundation
// Import CoreMedia for CMFormatDescriptionGetExtensions, which exposes the sample description's extra boxes.
import CoreMedia

/// @main marks this struct's static main() as the program entry point.
@main
struct HdrBoxCheck {
    /// Turns an optional metadata value into lowercase hex text; input: the extension value (normally Data) or nil;
    /// output: hex digits, or the word "none" when the value is missing or not Data (so a missing box is visible in output).
    static func hex(_ value: Any?) -> String {
        // Conditional cast: anything that is not Data (including nil) means the box is absent.
        guard let data = value as? Data else { return "none" }
        // Format every byte as two hex digits ("%02x") and join them into one string.
        return data.map { String(format: "%02x", $0) }.joined()
    }

    /// Entry point: reads the file named on the command line (no usage check; the test always passes one path).
    /// Async and throwing because AVFoundation loads are async and may fail on a damaged file.
    static func main() async throws {
        // Open the file by path (argument 1) without decoding any media.
        let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
        // Load every video track; HDR10 information lives on video tracks only.
        let tracks = try await asset.loadTracks(withMediaType: .video)
        // Only the first video track is examined; print and exit 1 if there is none.
        guard let track = tracks.first else { print("no video track"); exit(1) }
        // Load the track's format descriptions (the sample-description entries from the stsd box).
        let descriptions = try await track.load(.formatDescriptions)
        // Use the first description; exit 1 if the track has none.
        guard let description = descriptions.first else { print("no format description"); exit(1) }
        // Fetch the description's extension dictionary (boxes such as mdcv and clli appear here); empty dictionary if absent.
        let extensions = CMFormatDescriptionGetExtensions(description) as? [String: Any] ?? [:]
        // Print both values on one line: the mastering display colour volume and the content light level, each as hex or "none".
        print("mastering \(hex(extensions["MasteringDisplayColorVolume"])) light \(hex(extensions["ContentLightLevelInfo"]))")
    }
}
