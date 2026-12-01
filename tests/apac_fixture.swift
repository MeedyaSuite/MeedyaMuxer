// Make a short first-order ambisonic Apple spatial audio (APAC) file with a language, a regional language and two
// chapters, using AVAssetWriter as in #59. Usage: apac_fixture <output.mov|output.mp4>. It writes one file and plays nothing.
// Copyright © 2026 MWBM Partners. All rights reserved.
import AVFoundation

let out = URL(fileURLWithPath: CommandLine.arguments[1])
try? FileManager.default.removeItem(at: out)
let type: AVFileType = out.pathExtension == "mov" ? .mov : .mp4
let writer = try AVAssetWriter(outputURL: out, fileType: type)
var layout = AudioChannelLayout()
layout.mChannelLayoutTag = kAudioChannelLayoutTag_HOA_ACN_SN3D | 4
let layoutData = Data(bytes: &layout, count: MemoryLayout<AudioChannelLayout>.size)
let settings: [String: Any] = [AVFormatIDKey: kAudioFormatAPAC, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 4,
                               AVChannelLayoutKey: layoutData, AVEncoderBitRateKey: 384000]
let input = AVAssetWriterInput(mediaType: .audio, outputSettings: settings)
input.languageCode = "eng"
input.extendedLanguageTag = "en-GB"
input.expectsMediaDataInRealTime = false
guard writer.canAdd(input) else { print("cannot add"); exit(2) }
writer.add(input)
var textFormat: CMFormatDescription?
let entryHex = "000000547478336700000000000000010000000001ff000000ff00000000000000000000000000010010ffffffff00000012667461620001000105417269616c0000001462747274000000000000026500000265"
var entry = Data()
var cursor = entryHex.startIndex
while cursor < entryHex.endIndex { let next = entryHex.index(cursor, offsetBy: 2); entry.append(UInt8(entryHex[cursor..<next], radix: 16)!); cursor = next }
let textMade: OSStatus = entry.withUnsafeBytes { raw in
    CMTextFormatDescriptionCreateFromBigEndianTextDescriptionData(allocator: nil, bigEndianTextDescriptionData: raw.baseAddress!.assumingMemoryBound(to: UInt8.self), size: entry.count, flavor: nil, mediaType: kCMMediaType_Text, formatDescriptionOut: &textFormat)
}
guard textMade == 0 else { print("text format", textMade); exit(7) }
let chapterInput = AVAssetWriterInput(mediaType: .text, outputSettings: nil, sourceFormatHint: textFormat)
chapterInput.expectsMediaDataInRealTime = false
guard writer.canAdd(chapterInput) else { print("cannot add chapters"); exit(4) }
writer.add(chapterInput)
guard input.canAddTrackAssociation(withTrackOf: chapterInput, type: AVAssetTrack.AssociationType.chapterList.rawValue) else { print("cannot associate"); exit(5) }
input.addTrackAssociation(withTrackOf: chapterInput, type: AVAssetTrack.AssociationType.chapterList.rawValue)
writer.startWriting()
writer.startSession(atSourceTime: .zero)

var asbd = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM,
    mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, mBytesPerPacket: 16, mFramesPerPacket: 1,
    mBytesPerFrame: 16, mChannelsPerFrame: 4, mBitsPerChannel: 32, mReserved: 0)
var format: CMAudioFormatDescription?
let made: OSStatus = layoutData.withUnsafeBytes { raw in
    let pointer = raw.baseAddress!.assumingMemoryBound(to: AudioChannelLayout.self)
    return CMAudioFormatDescriptionCreate(allocator: nil, asbd: &asbd, layoutSize: layoutData.count, layout: pointer,
                                          magicCookieSize: 0, magicCookie: nil, extensions: nil, formatDescriptionOut: &format)
}
guard made == 0, let format else { print("format", made); exit(3) }
let frames = 48000 * 2
var samples = [Float](repeating: 0, count: frames * 4)
for n in 0..<frames {
    let v = Float(sin(Double(n) * 2 * Double.pi * 440 / 48000)) * 0.1
    samples[n * 4] = v
    samples[n * 4 + 1] = v * 0.5
}
let bytes = samples.count * 4
var block: CMBlockBuffer?
CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes, blockAllocator: nil,
                                   customBlockSource: nil, offsetToData: 0, dataLength: bytes, flags: 0, blockBufferOut: &block)
samples.withUnsafeBytes { _ = CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: block!, offsetIntoDestination: 0, dataLength: bytes) }
var sample: CMSampleBuffer?
CMAudioSampleBufferCreateReadyWithPacketDescriptions(allocator: nil, dataBuffer: block!, formatDescription: format,
    sampleCount: frames, presentationTimeStamp: .zero, packetDescriptions: nil, sampleBufferOut: &sample)
func chapter(_ name: String, at seconds: Double, length: Double) -> CMSampleBuffer {
    var bytes = Data()
    let text = Data(name.utf8)
    bytes.append(contentsOf: [UInt8(text.count >> 8), UInt8(text.count & 255)])
    bytes.append(text)
    var buffer: CMBlockBuffer?
    CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes.count, blockAllocator: nil, customBlockSource: nil, offsetToData: 0, dataLength: bytes.count, flags: 0, blockBufferOut: &buffer)
    bytes.withUnsafeBytes { _ = CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: buffer!, offsetIntoDestination: 0, dataLength: bytes.count) }
    var timing = CMSampleTimingInfo(duration: CMTime(seconds: length, preferredTimescale: 600), presentationTimeStamp: CMTime(seconds: seconds, preferredTimescale: 600), decodeTimeStamp: .invalid)
    var size = bytes.count
    var result: CMSampleBuffer?
    let status = CMSampleBufferCreateReady(allocator: nil, dataBuffer: buffer, formatDescription: textFormat, sampleCount: 1, sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleSizeEntryCount: 1, sampleSizeArray: &size, sampleBufferOut: &result)
    if status != 0 { print("chapter sample", status); exit(6) }
    return result!
}
let chapters = [chapter("One", at: 0, length: 1), chapter("Two", at: 1, length: 1)]
let done = DispatchSemaphore(value: 0)
nonisolated(unsafe) var sent = false
input.requestMediaDataWhenReady(on: DispatchQueue(label: "w")) {
    while input.isReadyForMoreMediaData && !sent {
        sent = true
        input.append(sample!)
        input.markAsFinished()
        for item in chapters { while !chapterInput.isReadyForMoreMediaData { usleep(1000) }; chapterInput.append(item) }
        chapterInput.markAsFinished()
        writer.finishWriting { done.signal() }
    }
}
done.wait()
print("status", writer.status.rawValue, writer.error as Any)
