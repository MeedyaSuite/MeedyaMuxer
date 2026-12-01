// Show what Apple's own frameworks decode from a file, for tests.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// The dump tool of docs/plans/exact-starts.md 9.8 (#45, #72). Nothing is played.
//   swiftc -parse-as-library -O applecheck.swift -o applecheck
//   applecheck FILE PREFIX
// PREFIX.frames: for every decoded picture (8-bit 4:2:0): its time, the MD5 of the whole picture and
// the MD5 of its brightness plane alone. Apple's colour planes need not match other decoders' byte for
// byte, so compare whole pictures only between Apple decodes.
// PREFIX.pcm: the first sound track, mono 16-bit at the track's own rate.
// PREFIX.blocks: for each decoded block of sound, its time and its number of samples, so that sound
// can be placed where the file says it belongs.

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

@main struct Dump {
    static func main() async {
        let args = CommandLine.arguments
        guard args.count == 3 else { fail("Use: applecheck FILE PREFIX") }
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        do {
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
            if let track = try await asset.loadTracks(withMediaType: .audio).first {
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
