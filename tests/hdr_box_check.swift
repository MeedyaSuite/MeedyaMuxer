// Say what Apple's AVFoundation reads as the HDR10 details of a file's first video track (#193).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by test_hdr10_193.py. "hdr_box_check FILE" prints one line, "mastering HEX light HEX", with the bytes of the
// format description's mastering display and content light level extensions, or "none" for a missing one.
import AVFoundation
import CoreMedia

@main
struct HdrBoxCheck {
    static func hex(_ value: Any?) -> String {
        guard let data = value as? Data else { return "none" }
        return data.map { String(format: "%02x", $0) }.joined()
    }

    static func main() async throws {
        let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
        let tracks = try await asset.loadTracks(withMediaType: .video)
        guard let track = tracks.first else { print("no video track"); exit(1) }
        let descriptions = try await track.load(.formatDescriptions)
        guard let description = descriptions.first else { print("no format description"); exit(1) }
        let extensions = CMFormatDescriptionGetExtensions(description) as? [String: Any] ?? [:]
        print("mastering \(hex(extensions["MasteringDisplayColorVolume"])) light \(hex(extensions["ContentLightLevelInfo"]))")
    }
}
