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
// PREFIX.pcm: the first sound track, mono 16-bit at the track's own rate.
// PREFIX.blocks: for each decoded block of sound, its time and its number of samples, so that sound
// can be placed where the file says it belongs.
// PREFIX.chapters: every chapter AVFoundation reads: its start, its end and its name, with tabs between.
// PREFIX.meta: every whole-file tag AVFoundation reads, as identifier, tab, value, and the recording
// date it reports, as creationDate, tab, seconds since 1970.
//   applecheck --tag IN OUT mov|mp4
// writes a copy of IN carrying Apple's named camera tags, as an iPhone recording does (#104).

import AVFoundation
import CryptoKit
import Foundation

func md5(_ image: CVPixelBuffer, planes: Int) -> String {
    CVPixelBufferLockBaseAddress(image, .readOnly); defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    var hash = Insecure.MD5()
    for plane in 0..<planes {
        let base = CVPixelBufferGetBaseAddressOfPlane(image, plane)!, stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane)
        let bytes = CVPixelBufferGetWidthOfPlane(image, plane) * (plane == 0 ? 1 : 2)
        for row in 0..<CVPixelBufferGetHeightOfPlane(image, plane) {
            hash.update(bufferPointer: UnsafeRawBufferPointer(start: base + row * stride, count: bytes))
        }
    }
    return hash.finalize().map { String(format: "%02x", $0) }.joined()
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

// The camera tags the tests write and expect to read back by name.
let cameraTags = [("make", "Apple"), ("model", "iPhone 99"), ("software", "17.0"),
                  ("creationdate", "2024-05-06T07:08:09+0100"),
                  ("location.ISO6709", "+51.5074-000.1278+010.000/"), ("title", "Holiday")]

func tag(_ input: String, _ output: String, _ type: AVFileType) async throws {
    let asset = AVURLAsset(url: URL(fileURLWithPath: input))
    guard let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetPassthrough) else {
        fail("No export session.")
    }
    session.metadata = cameraTags.map { name, value in
        let item = AVMutableMetadataItem()
        item.keySpace = .quickTimeMetadata
        item.key = "com.apple.quicktime.\(name)" as NSString
        item.value = value as NSString
        return item
    }
    try await session.export(to: URL(fileURLWithPath: output), as: type)
}

func tags(_ asset: AVURLAsset) async throws -> String {
    var lines = ""
    for format in try await asset.load(.availableMetadataFormats) {
        for item in try await asset.loadMetadata(for: format) {
            if let value = try? await item.load(.stringValue) {
                lines += "\(item.identifier?.rawValue ?? "?")\t\(value)\n"
            }
        }
    }
    if let created = try await asset.load(.creationDate), let date = try await created.load(.dateValue) {
        lines += "creationDate\t\(Int(date.timeIntervalSince1970))\n"
    }
    return lines
}

func chapters(_ asset: AVURLAsset) async throws -> String {
    var languages = try await asset.load(.availableChapterLocales).map { $0.identifier }
    languages += Locale.preferredLanguages + ["und"]
    var lines = ""
    for group in try await asset.loadChapterMetadataGroups(bestMatchingPreferredLanguages: languages) {
        var name = ""
        for item in AVMetadataItem.metadataItems(from: group.items, filteredByIdentifier: .commonIdentifierTitle) {
            if let value = try? await item.load(.stringValue) { name = value; break }
        }
        lines += String(format: "%.6f\t%.6f\t", group.timeRange.start.seconds, group.timeRange.end.seconds)
            + name + "\n"
    }
    return lines
}

@main struct Dump {
    static func main() async {
        let args = CommandLine.arguments
        if args.count == 5 && args[1] == "--tag" {
            do { try await tag(args[2], args[3], args[4] == "mov" ? .mov : .mp4) }
            catch { fail("The tagged copy could not be written: \(error.localizedDescription)") }
            return
        }
        guard args.count == 3 || args.count == 4 else { fail("Use: applecheck FILE PREFIX [SOUND]") }
        let wanted = args.count == 4 ? Int(args[3]) ?? 0 : 0
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        do {
            try await tags(asset).write(toFile: args[2] + ".meta", atomically: true, encoding: .utf8)
            try await chapters(asset).write(toFile: args[2] + ".chapters", atomically: true, encoding: .utf8)
            if let track = try await asset.loadTracks(withMediaType: .video).first {
                let reader = try AVAssetReader(asset: asset)
                let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
                    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])
                reader.add(output)
                var lines = ""
                if reader.startReading() {
                    while let sample = output.copyNextSampleBuffer() {
                        if let image = CMSampleBufferGetImageBuffer(sample) {
                            lines += String(format: "%.6f ", CMSampleBufferGetPresentationTimeStamp(sample).seconds)
                                + md5(image, planes: CVPixelBufferGetPlaneCount(image)) + " "
                                + md5(image, planes: 1) + "\n"
                        }
                    }
                }
                guard reader.status == .completed else {
                    fail("Video could not be decoded: \(reader.error?.localizedDescription ?? "unknown")")
                }
                try lines.write(toFile: args[2] + ".frames", atomically: true, encoding: .utf8)
                print("video completed")
            }
            if let track = try await asset.loadTracks(withMediaType: .audio).dropFirst(wanted).first {
                let reader = try AVAssetReader(asset: asset)
                let rate = try await track.load(.formatDescriptions).first
                    .flatMap { CMAudioFormatDescriptionGetStreamBasicDescription($0)?.pointee.mSampleRate } ?? 48000
                let output = AVAssetReaderTrackOutput(track: track, outputSettings: [
                    AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false,
                    AVLinearPCMIsBigEndianKey: false, AVNumberOfChannelsKey: 1, AVSampleRateKey: rate])
                reader.add(output)
                var data = Data(), blocks = ""
                if reader.startReading() {
                    while let sample = output.copyNextSampleBuffer() {
                        guard let buffer = CMSampleBufferGetDataBuffer(sample) else { continue }
                        let length = CMBlockBufferGetDataLength(buffer)
                        if length == 0 { continue }
                        var bytes = [UInt8](repeating: 0, count: length)
                        CMBlockBufferCopyDataBytes(buffer, atOffset: 0, dataLength: length, destination: &bytes)
                        data.append(contentsOf: bytes)
                        blocks += String(format: "%.9f %d\n",
                                         CMSampleBufferGetPresentationTimeStamp(sample).seconds, length / 2)
                    }
                }
                guard reader.status == .completed else {
                    fail("Sound could not be decoded: \(reader.error?.localizedDescription ?? "unknown")")
                }
                try data.write(to: URL(fileURLWithPath: args[2] + ".pcm"))
                try blocks.write(toFile: args[2] + ".blocks", atomically: true, encoding: .utf8)
                print("audio rate", Int(rate), "samples", data.count / 2)
            }
        } catch {
            fail("The file could not be read: \(error.localizedDescription)")
        }
    }
}
