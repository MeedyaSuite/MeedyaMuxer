// TEST ORACLE (macOS only): write the same subtitle-only tx3g file with Apple's AVAssetWriter, to compare with src/engine/subtitle_writer (D-447, #598).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: the app does NOT use this file (the worker writes the track itself, portably, with subtitle_writer). tests/test_subtitle_writer_apple.py
// compiles it, when swiftc is there, and compares its output with ours. Usage: `tx3g_oracle SAMPLES.json OUT.mp4|OUT.mov [width height fontSize language]`. SAMPLES.json is the list that singalong.py's
// tx3g_samples() makes: [{"start": seconds, "end": seconds, "text": "...", "styles": [[firstChar, endChar, r, g, b], ...]}].
// Apple's AVAssetWriter is used because ffmpeg's mov_text writer throws the colours away; measured on macOS 27.2.1 that the
// colours and the swap times come back exact when the file is read with AVFoundation (tests/singalong_probe.swift). The worker
// then adds this track to the real output with ffmpeg `-c copy` (MOV also needs `-tag:s tx3g`).
// The program prints "ok <number of samples>" and exits 0, or prints the problem on standard error and exits 1 (2 for a
// wrong argument count).
// Foundation: files, JSON (https://developer.apple.com/documentation/foundation).
import Foundation
// AVFoundation: AVAssetWriter and its inputs (https://developer.apple.com/documentation/avfoundation/avassetwriter).
import AVFoundation

/// Two bytes, most significant first (the byte order of MP4 boxes).
func be16(_ value: Int) -> Data { Data([UInt8((value >> 8) & 0xff), UInt8(value & 0xff)]) }
/// Four bytes, most significant first.
func be32(_ value: Int) -> Data { Data([UInt8((value >> 24) & 0xff), UInt8((value >> 16) & 0xff), UInt8((value >> 8) & 0xff), UInt8(value & 0xff)]) }

/// The bytes of one tx3g sample: a two-byte text length, the text, then a 'styl' box with one colour run per word.
/// Input: the sample dictionary from the JSON and the font size. Output: the payload.
func payload(for sample: [String: Any], fontSize: Int) -> Data {
    // The text as UTF-8 bytes; the run positions in 'styl' count characters, which is what singalong.py wrote.
    let text = (sample["text"] as? String ?? "").data(using: .utf8)!
    var data = be16(text.count) + text
    // One run per word: first character, end character, font number 1, face 0, size, then red, green, blue, alpha.
    let styles = sample["styles"] as? [[Int]] ?? []
    if !styles.isEmpty {
        var box = be16(styles.count)
        for run in styles where run.count >= 5 {
            box += be16(run[0]) + be16(run[1]) + be16(1) + Data([0, UInt8(fontSize), UInt8(run[2]), UInt8(run[3]), UInt8(run[4]), 255])
        }
        data += be32(8 + box.count) + "styl".data(using: .ascii)! + box
    }
    return data
}

let arguments = CommandLine.arguments
guard arguments.count == 3 || arguments.count == 7 else {
    FileHandle.standardError.write(Data("usage: Tx3gWriter SAMPLES.json OUT.mp4|OUT.mov [width height fontSize language]\n".utf8))
    exit(2)
}
// Picture size the text box covers, the size of the letters, and the language of the track.
let width = arguments.count == 7 ? Int(arguments[3]) ?? 1920 : 1920
let height = arguments.count == 7 ? Int(arguments[4]) ?? 1080 : 1080
let fontSize = min(255, max(8, arguments.count == 7 ? Int(arguments[5]) ?? 48 : 48))
let language = arguments.count == 7 ? arguments[6] : "und"
let output = URL(fileURLWithPath: arguments[2])
try? FileManager.default.removeItem(at: output)

// The samples, read from the JSON file.
guard let raw = try? Data(contentsOf: URL(fileURLWithPath: arguments[1])),
      let samples = (try? JSONSerialization.jsonObject(with: raw)) as? [[String: Any]], !samples.isEmpty else {
    FileHandle.standardError.write(Data("cannot read samples from \(arguments[1])\n".utf8))
    exit(1)
}

// The sample description: the look of the track before any run changes it. The text colour is the colour of the first run of
// the first sample (so a player that ignores the runs still shows the disc colour), black transparent background, a box over
// the whole picture, centred across and at the bottom.
let first = (samples[0]["styles"] as? [[Int]])?.first
let defaultColour: [String: Int] = [kCMTextFormatDescriptionColor_Red as String: first?[2] ?? 255, kCMTextFormatDescriptionColor_Green as String: first?[3] ?? 255,
                                    kCMTextFormatDescriptionColor_Blue as String: first?[4] ?? 255, kCMTextFormatDescriptionColor_Alpha as String: 255]
let extensions: [String: Any] = [
    kCMTextFormatDescriptionExtension_DisplayFlags as String: 0,
    kCMTextFormatDescriptionExtension_BackgroundColor as String: [kCMTextFormatDescriptionColor_Red: 0, kCMTextFormatDescriptionColor_Green: 0,
                                                                  kCMTextFormatDescriptionColor_Blue: 0, kCMTextFormatDescriptionColor_Alpha: 0],
    kCMTextFormatDescriptionExtension_DefaultTextBox as String: [kCMTextFormatDescriptionRect_Top: 0, kCMTextFormatDescriptionRect_Left: 0,
                                                                 kCMTextFormatDescriptionRect_Bottom: height, kCMTextFormatDescriptionRect_Right: width],
    kCMTextFormatDescriptionExtension_DefaultStyle as String: [kCMTextFormatDescriptionStyle_StartChar: 0, kCMTextFormatDescriptionStyle_EndChar: 0,
                                                               kCMTextFormatDescriptionStyle_Font: 1, kCMTextFormatDescriptionStyle_FontFace: 0,
                                                               kCMTextFormatDescriptionStyle_FontSize: fontSize,
                                                               kCMTextFormatDescriptionStyle_ForegroundColor: defaultColour],
    kCMTextFormatDescriptionExtension_HorizontalJustification as String: 1,
    kCMTextFormatDescriptionExtension_VerticalJustification as String: -1,
    kCMTextFormatDescriptionExtension_FontTable as String: ["1": "Serif"],
]
var description: CMFormatDescription?
let made = CMFormatDescriptionCreate(allocator: nil, mediaType: kCMMediaType_Subtitle, mediaSubType: kCMTextFormatType_3GText,
                                     extensions: extensions as CFDictionary, formatDescriptionOut: &description)
guard made == 0, let description else {
    FileHandle.standardError.write(Data("cannot make the tx3g description (\(made))\n".utf8))
    exit(1)
}

// Build every sample buffer first.
var buffers: [CMSampleBuffer] = []
for sample in samples {
    let bytes = payload(for: sample, fontSize: fontSize)
    var block: CMBlockBuffer?
    CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes.count, blockAllocator: nil, customBlockSource: nil,
                                       offsetToData: 0, dataLength: bytes.count, flags: 0, blockBufferOut: &block)
    guard let block else { continue }
    _ = bytes.withUnsafeBytes { CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: block, offsetIntoDestination: 0, dataLength: bytes.count) }
    let start = sample["start"] as? Double ?? 0, end = sample["end"] as? Double ?? start
    var timing = CMSampleTimingInfo(duration: CMTime(seconds: end - start, preferredTimescale: 90000),
                                    presentationTimeStamp: CMTime(seconds: start, preferredTimescale: 90000), decodeTimeStamp: .invalid)
    var size = bytes.count
    var buffer: CMSampleBuffer?
    CMSampleBufferCreate(allocator: nil, dataBuffer: block, dataReady: true, makeDataReadyCallback: nil, refcon: nil, formatDescription: description,
                         sampleCount: 1, sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleSizeEntryCount: 1, sampleSizeArray: &size,
                         sampleBufferOut: &buffer)
    if let buffer { buffers.append(buffer) }
}

// Write them with AVAssetWriter.
let semaphore = DispatchSemaphore(value: 0)
var failure: String?
Task {
    do {
        let writer = try AVAssetWriter(outputURL: output, fileType: output.pathExtension.lowercased() == "mov" ? .mov : .mp4)
        let input = AVAssetWriterInput(mediaType: .subtitle, outputSettings: nil, sourceFormatHint: description)
        input.languageCode = language
        guard writer.canAdd(input) else { failure = "the writer cannot take a subtitle track"; semaphore.signal(); return }
        writer.add(input)
        writer.startWriting()
        // The session starts at time zero so every sample keeps its real time on the movie's clock (the track begins with an empty gap).
        writer.startSession(atSourceTime: .zero)
        var next = 0
        let queue = DispatchQueue(label: "tx3g")
        let group = DispatchGroup()
        group.enter()
        input.requestMediaDataWhenReady(on: queue) {
            while input.isReadyForMoreMediaData {
                if next >= buffers.count { input.markAsFinished(); group.leave(); return }
                input.append(buffers[next]); next += 1
            }
        }
        // Wait without blocking the task until every sample has been handed over.
        await withCheckedContinuation { continuation in group.notify(queue: queue) { continuation.resume() } }
        await writer.finishWriting()
        if writer.status != .completed { failure = "the writer ended with status \(writer.status.rawValue): \(String(describing: writer.error))" }
    } catch { failure = "\(error)" }
    semaphore.signal()
}
semaphore.wait()
if let failure {
    FileHandle.standardError.write(Data((failure + "\n").utf8))
    exit(1)
}
print("ok \(buffers.count)")
