// Read-only check (tests/test_audio_companions_219.py): open FILE with AVFoundation, report the chosen audio track's (counted from 0) format, channel count and
// channel layout, then decode it to 32-bit signed interleaved PCM in the file's own channel order and
// write the raw samples to OUT. Nothing is played.
import AVFoundation
import AudioToolbox
import Foundation

func fourcc(_ v: UInt32) -> String {
    let bytes = [24, 16, 8, 0].map { UInt8((v >> UInt32($0)) & 0xff) }
    return String(bytes: bytes, encoding: .ascii) ?? String(v)
}

func layoutName(_ layout: UnsafePointer<AudioChannelLayout>, size: Int) -> String {
    var name: Unmanaged<CFString>?
    var nameSize = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    let status = AudioFormatGetProperty(kAudioFormatProperty_ChannelLayoutName, UInt32(size), layout, &nameSize, &name)
    return status == noErr ? (name?.takeRetainedValue() as String? ?? "?") : "name error \(status)"
}

func describeLayout(_ layout: UnsafePointer<AudioChannelLayout>, size: Int) -> String {
    let tag = layout.pointee.mChannelLayoutTag
    var parts = ["tag=\(tag) (high16=\(tag >> 16), channels=\(tag & 0xffff))", "bitmap=\(layout.pointee.mChannelBitmap.rawValue)",
                 "descriptions=\(layout.pointee.mNumberChannelDescriptions)"]
    if layout.pointee.mNumberChannelDescriptions > 0 {
        let descs = withUnsafePointer(to: layout.pointee.mChannelDescriptions) { first in
            UnsafeBufferPointer(start: first, count: Int(layout.pointee.mNumberChannelDescriptions)).map { $0.mChannelLabel }
        }
        parts.append("labels=\(descs)")
    }
    parts.append("name=\"\(layoutName(layout, size: size))\"")
    return parts.joined(separator: " ")
}

@main struct AudioReadCheck {
    static func main() async {
        let args = CommandLine.arguments
        guard args.count >= 4 && args.count <= 5 else { print("Use: AudioReadCheck FILE OUT AUDIO_TRACK_NUMBER [TAG_HEX]"); exit(2) }
        guard let which = Int(args[3]), which >= 0 else { print("bad track number"); exit(2) }
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        do {
            let playable = try await asset.load(.isPlayable)
            let tracks = try await asset.loadTracks(withMediaType: .audio)
            print("isPlayable=\(playable) audioTracks=\(tracks.count)")
            guard which < tracks.count else { print("no such audio track"); exit(1) }
            let track = tracks[which]
            for desc in try await track.load(.formatDescriptions) {
                if let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(desc)?.pointee {
                    print("format=\(fourcc(asbd.mFormatID)) rate=\(asbd.mSampleRate) channels=\(asbd.mChannelsPerFrame) flags=\(asbd.mFormatFlags)")
                }
                var size = 0
                if let layout = CMAudioFormatDescriptionGetChannelLayout(desc, sizeOut: &size) {
                    print("layout: " + describeLayout(layout, size: size))
                } else {
                    print("layout: none in format description")
                }
            }
            let reader = try AVAssetReader(asset: asset)
            var settings: [String: Any] = [
                AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMBitDepthKey: 32,
                AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false, AVLinearPCMIsNonInterleaved: false]
            if args.count == 5, let tag = UInt32(args[4], radix: 16) {
                var layout = AudioChannelLayout(); layout.mChannelLayoutTag = tag
                settings[AVChannelLayoutKey] = Data(bytes: &layout, count: MemoryLayout<AudioChannelLayout>.size)
                settings[AVNumberOfChannelsKey] = Int(tag & 0xffff)
            }
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: settings)
            reader.add(output)
            guard reader.startReading() else { print("startReading failed: \(String(describing: reader.error))"); exit(1) }
            FileManager.default.createFile(atPath: args[2], contents: nil)
            let handle = try FileHandle(forWritingTo: URL(fileURLWithPath: args[2]))
            var frames = 0
            var printedOut = false
            while let sample = output.copyNextSampleBuffer() {
                if !printedOut, let fd = CMSampleBufferGetFormatDescription(sample) {
                    printedOut = true
                    var size = 0
                    if let layout = CMAudioFormatDescriptionGetChannelLayout(fd, sizeOut: &size) {
                        print("decoded layout: " + describeLayout(layout, size: size))
                    }
                    if let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(fd)?.pointee {
                        print("decoded channels=\(asbd.mChannelsPerFrame) bits=\(asbd.mBitsPerChannel)")
                    }
                }
                guard let block = CMSampleBufferGetDataBuffer(sample) else { continue }
                var length = 0
                var pointer: UnsafeMutablePointer<CChar>?
                CMBlockBufferGetDataPointer(block, atOffset: 0, lengthAtOffsetOut: nil, totalLengthOut: &length, dataPointerOut: &pointer)
                var data = Data(count: length)
                data.withUnsafeMutableBytes { _ = CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: length, destination: $0.baseAddress!) }
                handle.write(data)
                frames += CMSampleBufferGetNumSamples(sample)
            }
            try handle.close()
            print("status=\(reader.status.rawValue) error=\(String(describing: reader.error)) frames=\(frames)")
        } catch {
            print("error: \(error)")
            exit(1)
        }
    }
}
