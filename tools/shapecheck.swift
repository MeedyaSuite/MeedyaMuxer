// What Apple's readers say about a change of picture shape inside one video track, for tests (P32, D-087).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
//   swiftc -O shapecheck.swift -o shapecheck
//   shapecheck FILE
// Prints the track's sample descriptions, then runs of samples with the same description as a passthrough read
// gives them, then runs of decoded pictures with the pixel shape each carries. Nothing is played.
import AVFoundation
import CoreMedia
import Foundation

func describe(_ d: CMFormatDescription) -> String {
    let dim = CMVideoFormatDescriptionGetDimensions(d)
    let ext = CMFormatDescriptionGetExtensions(d) as? [String: Any] ?? [:]
    let par = ext["CVPixelAspectRatio"].map { "\($0)".replacingOccurrences(of: "\n", with: " ") } ?? "none"
    let clean = ext["CVFieldCount"].map { "\($0)" } ?? "-"
    return "\(dim.width)x\(dim.height) codec=\(fourcc(CMFormatDescriptionGetMediaSubType(d))) pixelAspect=\(par) fields=\(clean)"
}
func fourcc(_ v: FourCharCode) -> String { String(bytes: [UInt8((v >> 24) & 255), UInt8((v >> 16) & 255), UInt8((v >> 8) & 255), UInt8(v & 255)], encoding: .macOSRoman) ?? "?" }

let path = CommandLine.arguments[1]
let asset = AVURLAsset(url: URL(fileURLWithPath: path))
let sem = DispatchSemaphore(value: 0)
Task {
    do {
        let tracks = try await asset.loadTracks(withMediaType: .video)
        guard let t = tracks.first else { print("no video track"); sem.signal(); return }
        let descs = try await t.load(.formatDescriptions)
        print("track formatDescriptions (\(descs.count)):")
        for d in descs { print("  ", describe(d)) }
        print("naturalSize", try await t.load(.naturalSize))
        // passthrough read: format description per sample
        for (label, settings) in [("passthrough", nil as [String: Any]?), ("decoded", [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])] {
            let reader = try AVAssetReader(asset: asset)
            let out = AVAssetReaderTrackOutput(track: t, outputSettings: settings)
            reader.add(out)
            guard reader.startReading() else { print(label, "cannot start", reader.error as Any); continue }
            var runs: [(String, Int)] = []
            while let s = out.copyNextSampleBuffer() {
                var key = ""
                if label == "passthrough" {
                    if let d = CMSampleBufferGetFormatDescription(s) { key = describe(d) }
                } else if let img = CMSampleBufferGetImageBuffer(s) {
                    let w = CVPixelBufferGetWidth(img), h = CVPixelBufferGetHeight(img)
                    let par = CVBufferCopyAttachment(img, kCVImageBufferPixelAspectRatioKey, nil).map { "\($0)".replacingOccurrences(of: "\n", with: " ") } ?? "none"
                    key = "\(w)x\(h) pixelAspect=\(par)"
                }
                if let last = runs.last, last.0 == key { runs[runs.count - 1].1 += 1 } else { runs.append((key, 1)) }
            }
            print("\(label): status=\(reader.status.rawValue) error=\(String(describing: reader.error))")
            for r in runs { print("  \(r.1) samples: \(r.0)") }
        }
    } catch { print("error", error) }
    sem.signal()
}
sem.wait()
