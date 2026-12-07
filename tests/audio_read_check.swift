// Read-only check (tests/test_audio_companions_219.py): open FILE with AVFoundation, report the chosen audio track's (counted from 0) format, channel count and
// channel layout, then decode it to 32-bit signed interleaved PCM in the file's own channel order and
// write the raw samples to OUT. Nothing is played.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Fit in the project: a test helper, not shipped. tests/test_audio_companions_219.py builds it with swiftc and runs it on
// generated files to learn what Apple's own decoder sees (format, channel count, channel layout) and to get the raw
// decoded samples to compare with what this app's code expects. Output is a few text lines on standard output plus a
// raw sample file. Exit code 2 means bad arguments, 1 means the file or track could not be read.
// Arguments: FILE OUT AUDIO_TRACK_NUMBER [TAG_HEX]. TAG_HEX is an optional hexadecimal CoreAudio channel layout tag that
// asks the decoder for that layout instead of the file's own.
// AVFoundation: https://developer.apple.com/documentation/avfoundation
import AVFoundation
import AudioToolbox
import Foundation

/// Turns a 32-bit format code (for example 'lpcm') into its four-letter text.
/// - Parameter v: the code as an unsigned integer, first letter in the top byte.
/// - Returns: the four ASCII letters, or the number as text if they are not ASCII.
func fourcc(_ v: UInt32) -> String {
    // Shift each of the four bytes down in turn (24, 16, 8, 0 bits) and keep the low 8 bits of each, giving the letters in reading order.
    let bytes = [24, 16, 8, 0].map { UInt8((v >> UInt32($0)) & 0xff) }
    // Decode the bytes as ASCII; fall back to the plain number if that fails (?? supplies the default).
    return String(bytes: bytes, encoding: .ascii) ?? String(v)
}

/// Asks CoreAudio for the human-readable name of a channel layout (for example 'Ambisonic B-format').
/// - Parameters: layout is the channel layout structure; size is its size in bytes.
/// - Returns: the name, '?' if CoreAudio gave none, or 'name error N' with the status code.
func layoutName(_ layout: UnsafePointer<AudioChannelLayout>, size: Int) -> String {
    // Receives a retained CFString from the C call; Unmanaged because CoreFoundation, not Swift, owns the reference count.
    var name: Unmanaged<CFString>?
    // Tells CoreAudio how many bytes are available for the answer: the size of one pointer.
    var nameSize = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    // Query the channel-layout-name property; the status says whether it worked, and name is filled in.
    let status = AudioFormatGetProperty(kAudioFormatProperty_ChannelLayoutName, UInt32(size), layout, &nameSize, &name)
    // On success take ownership of the string (takeRetainedValue balances the retain from the C call) and convert it; otherwise describe the error.
    return status == noErr ? (name?.takeRetainedValue() as String? ?? "?") : "name error \(status)"
}

/// Describes a channel layout as one line of text for the test to compare: tag, bitmap, description count, labels and name.
/// - Parameters: layout is the channel layout structure; size is its size in bytes.
func describeLayout(_ layout: UnsafePointer<AudioChannelLayout>, size: Int) -> String {
    // The layout tag: the top 16 bits say which standard layout it is, the low 16 bits say how many channels.
    let tag = layout.pointee.mChannelLayoutTag
    // Start the output list with the tag split into its two halves and the speaker bitmap.
    var parts = ["tag=\(tag) (high16=\(tag >> 16), channels=\(tag & 0xffff))", "bitmap=\(layout.pointee.mChannelBitmap.rawValue)",
                 "descriptions=\(layout.pointee.mNumberChannelDescriptions)"]
    // Only when the layout lists individual channel descriptions (tag 'use channel descriptions') is there a label per channel to print.
    if layout.pointee.mNumberChannelDescriptions > 0 {
        // The descriptions are a variable-length array stored right after the fixed fields; take a pointer to its first element.
        let descs = withUnsafePointer(to: layout.pointee.mChannelDescriptions) { first in
            // Read as many labels as there are descriptions and keep just each channel's label code.
            UnsafeBufferPointer(start: first, count: Int(layout.pointee.mNumberChannelDescriptions)).map { $0.mChannelLabel }
        }
        // Add the label list to the output.
        parts.append("labels=\(descs)")
    }
    // Always add the layout's name from CoreAudio.
    parts.append("name=\"\(layoutName(layout, size: size))\"")
    // Join the pieces with single spaces into one line.
    return parts.joined(separator: " ")
}

/// The program itself: @main marks this type as the entry point, and main is async so AVFoundation's async loaders can be awaited.
/// Prints the track facts, decodes the chosen audio track to 32-bit integer PCM and writes the raw bytes to the OUT file.
/// Exits with code 2 for bad arguments and 1 when the file cannot be read.
@main struct AudioReadCheck {
    static func main() async {
        // All command-line words: program name first, then FILE, OUT, AUDIO_TRACK_NUMBER and optionally TAG_HEX.
        let args = CommandLine.arguments
        // Need 3 or 4 arguments after the program name; otherwise print usage and stop.
        guard args.count >= 4 && args.count <= 5 else { print("Use: AudioReadCheck FILE OUT AUDIO_TRACK_NUMBER [TAG_HEX]"); exit(2) }
        // The track number must be a non-negative integer.
        guard let which = Int(args[3]), which >= 0 else { print("bad track number"); exit(2) }
        // Open the file as an asset (AVFoundation's read-only handle for a media file).
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        // do-catch: any thrown error is printed and turns into exit code 1 at the end.
        do {
            // Ask AVFoundation whether the file can be played; await waits for the asynchronous load.
            let playable = try await asset.load(.isPlayable)
            // Load all audio tracks of the file, in file order.
            let tracks = try await asset.loadTracks(withMediaType: .audio)
            // Print both facts for the test to check.
            print("isPlayable=\(playable) audioTracks=\(tracks.count)")
            // A track number past the last audio track is a failure.
            guard which < tracks.count else { print("no such audio track"); exit(1) }
            // The chosen audio track.
            let track = tracks[which]
            // A track can have several format descriptions; print each one.
            for desc in try await track.load(.formatDescriptions) {
                // The basic stream description holds format code, sample rate, channel count and flags; nil for non-audio descriptions.
                if let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(desc)?.pointee {
                    // Print the four-letter format code, sample rate, channels per frame and format flags.
                    print("format=\(fourcc(asbd.mFormatID)) rate=\(asbd.mSampleRate) channels=\(asbd.mChannelsPerFrame) flags=\(asbd.mFormatFlags)")
                }
                // Filled in by the next call with the layout's size in bytes.
                var size = 0
                // Fetch the channel layout stored in the description, if there is one.
                if let layout = CMAudioFormatDescriptionGetChannelLayout(desc, sizeOut: &size) {
                    // Print the layout details.
                    print("layout: " + describeLayout(layout, size: size))
                } else {
                    // Some files (and formats) carry no layout in the description; say so rather than leaving it out.
                    print("layout: none in format description")
                }
            }
            // A reader that pulls decoded samples out of the file.
            let reader = try AVAssetReader(asset: asset)
            // Ask for linear PCM, 32 bits per sample, integer (not float), little-endian, interleaved: a fixed form the test can read with Python's array module.
            var settings: [String: Any] = [
                AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMBitDepthKey: 32,
                AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false, AVLinearPCMIsNonInterleaved: false]
            // If a layout tag was given in hexadecimal, request that layout from the decoder as well.
            if args.count == 5, let tag = UInt32(args[4], radix: 16) {
                // Build a channel layout that holds only the tag.
                var layout = AudioChannelLayout(); layout.mChannelLayoutTag = tag
                // Put the layout into the settings as raw bytes.
                settings[AVChannelLayoutKey] = Data(bytes: &layout, count: MemoryLayout<AudioChannelLayout>.size)
                // The channel count is the low 16 bits of the tag.
                settings[AVNumberOfChannelsKey] = Int(tag & 0xffff)
            }
            // Output that decodes the chosen track using these settings.
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: settings)
            // Connect the output to the reader.
            reader.add(output)
            // Start reading; if it fails print the reason and exit with code 1.
            guard reader.startReading() else { print("startReading failed: \(String(describing: reader.error))"); exit(1) }
            // Create an empty output file (overwriting an old one) so the file handle can open it.
            FileManager.default.createFile(atPath: args[2], contents: nil)
            // Open it for writing; throws on failure, which goes to the catch below.
            let handle = try FileHandle(forWritingTo: URL(fileURLWithPath: args[2]))
            // Running total of frames (samples per channel) decoded.
            var frames = 0
            // So the decoded layout is printed only once, for the first buffer.
            var printedOut = false
            // Loop until the reader returns nil (end of track); each pass is one buffer of decoded sound.
            while let sample = output.copyNextSampleBuffer() {
                // On the first buffer only, look at the format description of the decoded sound.
                if !printedOut, let fd = CMSampleBufferGetFormatDescription(sample) {
                    // Remember that it has been printed.
                    printedOut = true
                    // Filled in with the layout size.
                    var size = 0
                    // Fetch the decoded layout (what the decoder actually produced).
                    if let layout = CMAudioFormatDescriptionGetChannelLayout(fd, sizeOut: &size) {
                        // Print it, so the test can see whether the requested layout was honoured.
                        print("decoded layout: " + describeLayout(layout, size: size))
                    }
                    // Fetch the stream description of the decoded sound.
                    if let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(fd)?.pointee {
                        // Print the decoded channel count and bit depth.
                        print("decoded channels=\(asbd.mChannelsPerFrame) bits=\(asbd.mBitsPerChannel)")
                    }
                }
                // Get the raw bytes of this buffer; skip a buffer that has none.
                guard let block = CMSampleBufferGetDataBuffer(sample) else { continue }
                // The total byte count of the buffer (the block may be several pieces, so it is copied out below, not pointed at).
                let length = CMBlockBufferGetDataLength(block)
                // A Swift Data value of the right size to copy into.
                var data = Data(count: length)
                // The status of the copy; anything but noErr means the samples written would be wrong.
                var copied: OSStatus = noErr
                // Copy the bytes out of the block buffer, because the block may not be contiguous memory.
                data.withUnsafeMutableBytes { copied = CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: length, destination: $0.baseAddress!) }
                // A failed copy stops the check with a message, instead of writing silence or stale bytes.
                guard copied == noErr else { print("copying the sample bytes failed: \(copied)"); exit(1) }
                // Append the bytes to the output file.
                handle.write(data)
                // Add this buffer's frame count to the total.
                frames += CMSampleBufferGetNumSamples(sample)
            }
            // Flush and close the file.
            try handle.close()
            // Print the reader's final status and error (reader status 2 means completed) and the frame total, for the test to check.
            print("status=\(reader.status.rawValue) error=\(String(describing: reader.error)) frames=\(frames)")
        } catch {
            // Print the error and fail.
            print("error: \(error)")
            // Exit code 1 tells the calling test that the file could not be decoded.
            exit(1)
        }
    }
}
