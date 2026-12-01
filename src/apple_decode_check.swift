// Show which pictures Apple's own decoder gives from a time on, so that a join can check them.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// AppleDecodeCheck FILE SECONDS COUNT
// Prints one line for each of the first COUNT pictures shown at or after SECONDS: its time and the MD5
// of the whole picture, decoded as 8-bit 4:2:0. Nothing is played and nothing is written. The worker
// limits how long a run may take (docs/plans/exact-starts.md 4.12, check 5).

import AVFoundation
import CryptoKit
import Foundation

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

func md5(_ image: CVPixelBuffer) -> String {
    CVPixelBufferLockBaseAddress(image, .readOnly); defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    var hash = Insecure.MD5()
    for plane in 0..<CVPixelBufferGetPlaneCount(image) {
        let base = CVPixelBufferGetBaseAddressOfPlane(image, plane)!
        let stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane)
        let bytes = CVPixelBufferGetWidthOfPlane(image, plane) * (plane == 0 ? 1 : 2)
        for row in 0..<CVPixelBufferGetHeightOfPlane(image, plane) {
            hash.update(bufferPointer: UnsafeRawBufferPointer(start: base + row * stride, count: bytes))
        }
    }
    return hash.finalize().map { String(format: "%02x", $0) }.joined()
}

@main struct AppleDecodeCheck {
    static func main() async {
        let args = CommandLine.arguments
        guard args.count == 4, let start = Double(args[2]), let count = Int(args[3]), count > 0 else {
            fail("Use: AppleDecodeCheck FILE SECONDS COUNT")
        }
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        do {
            guard let track = try await asset.loadTracks(withMediaType: .video).first else { fail("No video track.") }
            let reader = try AVAssetReader(asset: asset)
            // Reading begins a second early, so that it crosses into the pictures asked for as playback does.
            // A decoder that stalls where a section starts is likelier to be caught that way.
            reader.timeRange = CMTimeRange(start: CMTime(seconds: max(start - 1, 0), preferredTimescale: 1_000_000),
                                           duration: .positiveInfinity)
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
                kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])
            reader.add(output)
            guard reader.startReading() else {
                fail("Reading could not start: \(reader.error?.localizedDescription ?? "unknown")")
            }
            var found = 0
            while found < count, let sample = output.copyNextSampleBuffer() {
                guard let image = CMSampleBufferGetImageBuffer(sample) else { continue }
                let time = CMSampleBufferGetPresentationTimeStamp(sample).seconds
                // Pictures from before the start are decoded and passed over.
                if time < start - 0.001 { continue }
                print(String(format: "%.6f", time), md5(image))
                found += 1
            }
            if found < count && reader.status != .completed {
                fail("Video could not be decoded: \(reader.error?.localizedDescription ?? "unknown")")
            }
            reader.cancelReading()
        } catch {
            fail("The file could not be read: \(error.localizedDescription)")
        }
    }
}
