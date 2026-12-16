// Make a short first-order ambisonic Apple spatial audio (APAC) file with a language, a regional language and two
// chapters, using AVAssetWriter as in #59. Usage: apac_fixture <output.mov|output.mp4>. It writes one file and plays nothing.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Fit in the project: this file is a test helper, not part of the app. tests/test_apple_copy_details.py copies it to
// main.swift in a temporary folder, builds it with swiftc and runs it twice (once for .mov, once for .mp4) to get real
// APAC test files, which the Apple copy helper (src/apple/AppleAudioCopy.swift) is then asked to copy without losing the
// language tags and chapters. If this Mac cannot write APAC, the exit codes below make the test skip rather than fail.
// Exit codes: 2 audio track refused, 3 audio format description failed, 4 chapter track refused, 5 track association
// refused, 6 chapter sample failed, 7 text format description failed. Builds as a main program (top-level code).
// AVFoundation is Apple's media framework: https://developer.apple.com/documentation/avfoundation
import AVFoundation

// The output path is the first command-line argument (no check: the calling test always supplies one).
let out = URL(fileURLWithPath: CommandLine.arguments[1])
// Delete any earlier file so the writer can create a fresh one (AVAssetWriter refuses to overwrite); try? ignores a missing file.
try? FileManager.default.removeItem(at: out)
// The container follows the file extension: .mov gives QuickTime, anything else gives MP4.
let type: AVFileType = out.pathExtension == "mov" ? .mov : .mp4
// AVAssetWriter writes the media file; this call throws if the path or type is unusable, which ends the program with an error.
let writer = try AVAssetWriter(outputURL: out, fileType: type)
// An empty channel layout structure (a C struct from CoreAudio) that the next line fills in.
var layout = AudioChannelLayout()
// HOA_ACN_SN3D with 4 channels means first-order ambisonics (4 channels: W, Y, Z, X): the layout Apple spatial audio uses.
layout.mChannelLayoutTag = kAudioChannelLayoutTag_HOA_ACN_SN3D | 4
// Copy the layout struct into a Data value, because AVFoundation settings carry the layout as raw bytes.
let layoutData = Data(bytes: &layout, count: MemoryLayout<AudioChannelLayout>.size)
// Output settings for the audio track: APAC (Apple Positional Audio Codec), 48 kHz, 4 channels, 384 kbit/s, with the layout above.
let settings: [String: Any] = [AVFormatIDKey: kAudioFormatAPAC, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 4,
                               AVChannelLayoutKey: layoutData, AVEncoderBitRateKey: 384000]
// The audio track input of the writer, using those settings.
let input = AVAssetWriterInput(mediaType: .audio, outputSettings: settings)
// Three-letter (ISO 639-2) language stored in the track header: the test later expects 'eng'.
input.languageCode = "eng"
// A regional language tag (BCP 47) stored in the track's extended language box: the test later expects 'en-GB'.
input.extendedLanguageTag = "en-GB"
// Not real-time: the writer may take data at its own pace, which is right for a file made from memory.
input.expectsMediaDataInRealTime = false
// Stop with exit code 2 if the writer will not accept this audio track (for example APAC is unavailable on this Mac).
guard writer.canAdd(input) else { print("cannot add"); exit(2) }
// Attach the audio track to the writer.
writer.add(input)
// Will hold the description of the text (chapter) samples; filled in below.
var textFormat: CMFormatDescription?
// The tx3g (3GPP timed text) sample entry as hex: a ready-made QuickTime/MP4 text description with the font 'Arial'. Hex is
// used because AVFoundation has no simple builder for it, and the bytes are fed to CoreMedia as 'big-endian text description data'.
let entryHex = "000000547478336700000000000000010000000001ff000000ff00000000000000000000000000010010ffffffff00000012667461620001000105417269616c0000001462747274000000000000026500000265"
// Bytes decoded from the hex string.
var entry = Data()
// Position in the hex string, moving two characters (one byte) at a time.
var cursor = entryHex.startIndex
// Loop: take each pair of hex digits, parse it as a base-16 byte (UInt8(_, radix: 16)) and append it; the ! is safe because the string is fixed and valid.
while cursor < entryHex.endIndex { let next = entryHex.index(cursor, offsetBy: 2); entry.append(UInt8(entryHex[cursor..<next], radix: 16)!); cursor = next }
// Hand the bytes to CoreMedia, which builds the format description object for a text track; OSStatus 0 means success.
let textMade: OSStatus = entry.withUnsafeBytes { raw in
    // Create the text format description from the big-endian data; the result is stored in textFormat.
    CMTextFormatDescriptionCreateFromBigEndianTextDescriptionData(allocator: nil, bigEndianTextDescriptionData: raw.baseAddress!.assumingMemoryBound(to: UInt8.self), size: entry.count, flavor: nil, mediaType: kCMMediaType_Text, formatDescriptionOut: &textFormat)
}
// Stop with exit code 7 if CoreMedia rejected the text description.
guard textMade == 0 else { print("text format", textMade); exit(7) }
// The chapter track input: a text track, no re-encoding settings, described by the format made above.
let chapterInput = AVAssetWriterInput(mediaType: .text, outputSettings: nil, sourceFormatHint: textFormat)
// Not real-time, as for the audio input.
chapterInput.expectsMediaDataInRealTime = false
// Stop with exit code 4 if the writer refuses the chapter track.
guard writer.canAdd(chapterInput) else { print("cannot add chapters"); exit(4) }
// Attach the chapter track to the writer.
writer.add(chapterInput)
// Stop with exit code 5 if the audio track cannot be linked to the chapter track.
guard input.canAddTrackAssociation(withTrackOf: chapterInput, type: AVAssetTrack.AssociationType.chapterList.rawValue) else { print("cannot associate"); exit(5) }
// Link the text track to the audio track as its chapter list ('chap' track reference), which is how MP4 and QuickTime mark chapters.
input.addTrackAssociation(withTrackOf: chapterInput, type: AVAssetTrack.AssociationType.chapterList.rawValue)
// Begin writing: the file is opened and headers prepared.
writer.startWriting()
// Start the timeline at zero seconds; all samples are timed from here.
writer.startSession(atSourceTime: .zero)

// Describes the raw sound fed to the encoder: 48 kHz, 32-bit float, interleaved (packed), 4 channels, 16 bytes per frame (4 x 4 bytes).
var asbd = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM,
    mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, mBytesPerPacket: 16, mFramesPerPacket: 1,
    mBytesPerFrame: 16, mChannelsPerFrame: 4, mBitsPerChannel: 32, mReserved: 0)
// Will hold the audio format description for the PCM source samples.
var format: CMAudioFormatDescription?
// Build the description from the stream description plus the channel layout bytes.
let made: OSStatus = layoutData.withUnsafeBytes { raw in
    // View the layout bytes as an AudioChannelLayout pointer (unsafe pointer access; valid only inside this closure).
    let pointer = raw.baseAddress!.assumingMemoryBound(to: AudioChannelLayout.self)
    // Create the CoreMedia format description; the closure returns the status code, and the result is written into format.
    return CMAudioFormatDescriptionCreate(allocator: nil, asbd: &asbd, layoutSize: layoutData.count, layout: pointer,
                                          magicCookieSize: 0, magicCookie: nil, extensions: nil, formatDescriptionOut: &format)
}
// Stop with exit code 3 if the description could not be made; 'let format' also unwraps the optional for later use.
guard made == 0, let format else { print("format", made); exit(3) }
// Two seconds of audio at 48000 frames per second.
let frames = 48000 * 2
// All samples start as silence: 4 floats per frame, interleaved.
var samples = [Float](repeating: 0, count: frames * 4)
// For each frame number n, generate the tone.
for n in 0..<frames {
    // A 440 Hz sine wave (concert A) at 10 percent volume, so it is clearly not silence but never clips.
    let v = Float(sin(Double(n) * 2 * Double.pi * 440 / 48000)) * 0.1
    // Channel 0 (W, the omnidirectional channel) gets the full tone.
    samples[n * 4] = v
    // Channel 1 gets half the level, so the channels differ; channels 2 and 3 stay silent.
    samples[n * 4 + 1] = v * 0.5
}
// Total size in bytes: each Float is 4 bytes.
let bytes = samples.count * 4
// Will hold the memory block that wraps the samples.
var block: CMBlockBuffer?
// Allocate a CoreMedia block buffer of that size (CoreMedia owns the memory because memoryBlock is nil).
CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes, blockAllocator: nil,
                                   customBlockSource: nil, offsetToData: 0, dataLength: bytes, flags: 0, blockBufferOut: &block)
// Copy the sample bytes into the block buffer.
samples.withUnsafeBytes { _ = CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: block!, offsetIntoDestination: 0, dataLength: bytes) }
// Will hold the sample buffer that carries the sound and its timing.
var sample: CMSampleBuffer?
// Wrap the block as one audio sample buffer holding all frames, starting at time zero, with no packet descriptions (PCM has fixed-size frames).
CMAudioSampleBufferCreateReadyWithPacketDescriptions(allocator: nil, dataBuffer: block!, formatDescription: format,
    sampleCount: frames, presentationTimeStamp: .zero, packetDescriptions: nil, sampleBufferOut: &sample)
/// Make one chapter title sample: text samples in MP4 are a 2-byte big-endian length followed by UTF-8 text.
/// Inputs: the chapter name, its start time and its length in seconds. Returns a ready CMSampleBuffer. Exits with code 6
/// if CoreMedia refuses the sample.
func chapter(_ name: String, at seconds: Double, length: Double) -> CMSampleBuffer {
    // The sample payload being built.
    var bytes = Data()
    // The title as UTF-8 bytes.
    let text = Data(name.utf8)
    // Two length bytes first: high byte (count >> 8), then low byte (count & 255). Titles here are short, so 16 bits is enough.
    bytes.append(contentsOf: [UInt8(text.count >> 8), UInt8(text.count & 255)])
    // Then the text itself.
    bytes.append(text)
    // Block buffer to hold this payload.
    var buffer: CMBlockBuffer?
    // Allocate a block buffer of the payload size.
    CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes.count, blockAllocator: nil, customBlockSource: nil, offsetToData: 0, dataLength: bytes.count, flags: 0, blockBufferOut: &buffer)
    // Copy the payload bytes into the block buffer.
    bytes.withUnsafeBytes { _ = CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: buffer!, offsetIntoDestination: 0, dataLength: bytes.count) }
    // Timing: the sample lasts 'length' seconds and is shown at 'seconds', on a 600-per-second clock (a common QuickTime timescale); no decode time because text has no reordering.
    var timing = CMSampleTimingInfo(duration: CMTime(seconds: length, preferredTimescale: 600), presentationTimeStamp: CMTime(seconds: seconds, preferredTimescale: 600), decodeTimeStamp: .invalid)
    // The one sample's size in bytes, passed by pointer to the next call.
    var size = bytes.count
    // Will hold the finished sample buffer.
    var result: CMSampleBuffer?
    // Create the sample buffer from the block, the text format, one timing entry and one size entry.
    let status = CMSampleBufferCreateReady(allocator: nil, dataBuffer: buffer, formatDescription: textFormat, sampleCount: 1, sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleSizeEntryCount: 1, sampleSizeArray: &size, sampleBufferOut: &result)
    // Report a non-zero status and exit with code 6.
    if status != 0 { print("chapter sample", status); exit(6) }
    // Return the finished chapter sample (the ! is safe because the status was 0).
    return result!
}
// Two chapters: 'One' at 0 s and 'Two' at 1 s, each one second long, covering the two seconds of audio.
let chapters = [chapter("One", at: 0, length: 1), chapter("Two", at: 1, length: 1)]
// A semaphore the main thread waits on until the writer has finished.
let done = DispatchSemaphore(value: 0)
// Flag so the callback sends the data only once; nonisolated(unsafe) tells Swift 6 we accept the shared mutable global without compiler checking.
nonisolated(unsafe) var sent = false
// Ask the audio input to call this block on a background queue whenever it can take data.
input.requestMediaDataWhenReady(on: DispatchQueue(label: "w")) {
    // Only send once, and only when the input is ready for more data.
    while input.isReadyForMoreMediaData && !sent {
        // Mark as sent first, so a second callback does nothing.
        sent = true
        // Give the writer the one audio sample buffer holding all two seconds.
        input.append(sample!)
        // Tell the writer the audio track has no more data.
        input.markAsFinished()
        // Send each chapter, waiting in 1 ms sleeps until the chapter input is ready to accept it.
        for item in chapters { while !chapterInput.isReadyForMoreMediaData { usleep(1000) }; chapterInput.append(item) }
        // No more chapters.
        chapterInput.markAsFinished()
        // Close the file; the completion block wakes the main thread.
        writer.finishWriting { done.signal() }
    }
}
// Block the main thread until finishWriting has completed.
done.wait()
// Print the writer status (2 means completed, 3 failed) and any error: the calling test reads the file, not this text.
print("status", writer.status.rawValue, writer.error as Any)
