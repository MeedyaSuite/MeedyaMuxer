// Make a tiny generated two-view 3D video file (Apple spatial video, MV-HEVC) with no copyrighted material, for the tests of #448.
// Usage: mv_hevc_fixture <output.mp4|output.mov> <pictures> [--no-audio] [--no-meta]. It writes one file and plays nothing.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Fit in the project: this file is a test helper, not part of the app. tests/two_view_fixtures.py builds it with swiftc
// (-parse-as-library, so the @main type below is the entry point) and runs it to get a real MV-HEVC file: 320 by 180,
// 24 pictures a second, a left and a right eye picture in every frame, a sync (key) picture every 12 pictures, an
// optional silent AAC sound track and an optional timed-metadata (mebx) track linked to the video by a cdsc reference.
// The two eyes are flat grey of different brightness, so nothing here is, or looks like, a film.
// Exit codes: 2 this Mac has no MV-HEVC encoder (or the writer refuses it), 3 a track could not be added, 4 the sound or another input stopped taking data, 5 the file could not be finished, 6 wrong command line. A test treats 2 as "skip", never as a pass.
// VideoToolbox is the Mac's video encoder framework: https://developer.apple.com/documentation/videotoolbox
import AVFoundation // AVFoundation writes the movie file.
// CoreMedia holds the timing and the sample buffers.
import CoreMedia
// VideoToolbox names the MV-HEVC encoder settings.
import VideoToolbox

/// The program: parses the command line, writes the file, and exits with one of the codes above.
@main
struct MVHEVCFixture {
    /// One flat-colour 32-bit picture buffer of the given grey level, used for each eye of each frame.
    static func buffer(_ level: UInt8, _ width: Int, _ height: Int) -> CVPixelBuffer {
        // Will hold the new buffer.
        var made: CVPixelBuffer?
        // Ask CoreVideo for a BGRA buffer of the wanted size.
        CVPixelBufferCreate(nil, width, height, kCVPixelFormatType_32BGRA, nil, &made)
        // The buffer exists unless the machine is out of memory, which would end the program anyway.
        let pixels = made!
        // Lock the memory so the bytes can be written.
        CVPixelBufferLockBaseAddress(pixels, [])
        // Fill every byte with the grey level (a flat picture).
        memset(CVPixelBufferGetBaseAddress(pixels), Int32(level), CVPixelBufferGetDataSize(pixels))
        // Unlock again so the encoder may read it.
        CVPixelBufferUnlockBaseAddress(pixels, [])
        // Hand the buffer back.
        return pixels
    }

    /// Waits until a writer input can take more data, for at most about a minute (a busy Mac can hold Apple's writer for more than ten seconds); a stuck writer ends the program with code 4 so a test never hangs.
    static func ready(_ input: AVAssetWriterInput) {
        // How many milliseconds have been spent waiting.
        var waited = 0
        // Poll once a millisecond until the input is ready or the time is up.
        while !input.isReadyForMoreMediaData && waited < 60000 { usleep(1000); waited += 1 }
        // A stuck writer cannot finish the file.
        if waited >= 60000 { print("the writer stopped taking data"); exit(4) }
    }

    /// One block of silent 16-bit mono sound as a sample buffer, starting at the given sample number.
    static func silence(start: Int, count: Int, format: CMAudioFormatDescription, rate: Int32) -> CMSampleBuffer? {
        // Sixteen-bit mono: two bytes per sample, all zero (silence).
        let bytes = [UInt8](repeating: 0, count: count * 2)
        // The block buffer that owns the bytes.
        var block: CMBlockBuffer?
        // Make a block buffer of the right size, then copy the zeros into it.
        guard CMBlockBufferCreateWithMemoryBlock(allocator: nil, memoryBlock: nil, blockLength: bytes.count, blockAllocator: nil, customBlockSource: nil, offsetToData: 0, dataLength: bytes.count, flags: kCMBlockBufferAssureMemoryNowFlag, blockBufferOut: &block) == 0, let data = block else { return nil }
        // Copy the zero bytes into the block.
        guard CMBlockBufferReplaceDataBytes(with: bytes, blockBuffer: data, offsetIntoDestination: 0, dataLength: bytes.count) == 0 else { return nil }
        // The sample buffer that wraps the block with its timing.
        var sample: CMSampleBuffer?
        // Create it with `count` samples starting at the stated sample number.
        guard CMAudioSampleBufferCreateReadyWithPacketDescriptions(allocator: nil, dataBuffer: data, formatDescription: format, sampleCount: count, presentationTimeStamp: CMTime(value: CMTimeValue(start), timescale: rate), packetDescriptions: nil, sampleBufferOut: &sample) == 0 else { return nil }
        // Hand it back (nil if CoreMedia refused).
        return sample
    }

    /// Starts the work on a thread of its own and keeps the main thread free to run its queue, which AVFoundation needs to
    /// report that an input is ready for more data (blocking the main thread here made the writer stall after about 50 pictures).
    static func main() {
        // The worker thread runs everything below; it ends the whole program with exit() when it is done.
        Thread.detachNewThread { write() }
        // Hand the main thread to the dispatch system for ever; exit() on the worker thread stops it.
        dispatchMain()
    }

    /// Writes the file. Every failure ends the program with a number from the header, after saying why in plain words.
    static func write() {
        // The command line: program name, output path, picture count, then flags.
        let arguments = CommandLine.arguments
        // At least the path and the picture count are required.
        guard arguments.count >= 3, let frames = Int(arguments[2]), frames > 0 else {
            // Say how to call it.
            print("usage: mv_hevc_fixture <output.mp4|output.mov> <pictures> [--no-audio] [--no-meta]")
            // Wrong command line.
            exit(6)
        }
        // The two flags that leave a track out.
        let withAudio = !arguments.contains("--no-audio"), withMeta = !arguments.contains("--no-meta")
        // The output file; the container follows its extension.
        let out = URL(fileURLWithPath: arguments[1])
        // AVAssetWriter will not overwrite, so remove an earlier file (a missing file is fine).
        try? FileManager.default.removeItem(at: out)
        // Picture size and speed.
        let width = 320, height = 180, rate = 24
        // The writer; .mov gives QuickTime, anything else MP4.
        guard let writer = try? AVAssetWriter(outputURL: out, fileType: out.pathExtension == "mov" ? .mov : .mp4) else {
            // The folder does not exist or is not writable.
            print("cannot create the writer"); exit(3)
        }
        // The MV-HEVC settings: two layers (0 and 1), two views (0 and 1), view 0 is the left eye and view 1 the right.
        // A sync picture every 12 pictures lets the tests cut the file and switch descriptions at a sync picture.
        let compression: [String: Any] = [
            // Which video layers hold the pictures.
            kVTCompressionPropertyKey_MVHEVCVideoLayerIDs as String: [0, 1],
            // Which view each layer shows.
            kVTCompressionPropertyKey_MVHEVCViewIDs as String: [0, 1],
            // Which view ID is the left eye and which the right.
            kVTCompressionPropertyKey_MVHEVCLeftAndRightViewIDs as String: [0, 1],
            // The file says it has a left-eye view.
            kVTCompressionPropertyKey_HasLeftStereoEyeView as String: true,
            // And a right-eye view.
            kVTCompressionPropertyKey_HasRightStereoEyeView as String: true,
            // A key picture at least every 12 pictures (an extra safety for the sync-picture tests).
            AVVideoMaxKeyFrameIntervalKey: 12,
            // No picture reordering (no B pictures): every sync picture then starts a group that needs nothing before it, so a
            // file cut at a sync picture decodes completely (with reordering the first pictures after the cut were lost).
            AVVideoAllowFrameReorderingKey: false,
        ]
        // The video input's settings: HEVC at 320 by 180 with the settings above.
        let settings: [String: Any] = [AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: width, AVVideoHeightKey: height, AVVideoCompressionPropertiesKey: compression]
        // The video track input.
        let video = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        // The data is not live, so the writer may take it at its own pace.
        video.expectsMediaDataInRealTime = false
        // The adaptor that accepts a left and a right picture together (a tagged buffer group).
        let adaptor = AVAssetWriterInputTaggedPixelBufferGroupAdaptor(assetWriterInput: video, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: width, kCVPixelBufferHeightKey as String: height])
        // Without an MV-HEVC encoder on this Mac (Intel, or an old macOS) the writer cannot take the track.
        guard writer.canAdd(video) else { print("no MV-HEVC encoder available on this Mac"); exit(2) }
        // Attach the video track.
        writer.add(video)
        // The sound track input, only when wanted; AAC, mono, 44.1 kHz.
        var audio: AVAssetWriterInput?
        // The description of the silent sound that is fed in (16-bit mono PCM).
        var pcm: CMAudioFormatDescription?
        // Only when the sound is wanted.
        if withAudio {
            // The plain PCM format: 44100 samples a second, one channel, 16 bits.
            var description = AudioStreamBasicDescription(mSampleRate: 44100, mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked, mBytesPerPacket: 2, mFramesPerPacket: 1, mBytesPerFrame: 2, mChannelsPerFrame: 1, mBitsPerChannel: 16, mReserved: 0)
            // Turn it into a format description CoreMedia understands.
            CMAudioFormatDescriptionCreate(allocator: nil, asbd: &description, layoutSize: 0, layout: nil, magicCookieSize: 0, magicCookie: nil, extensions: nil, formatDescriptionOut: &pcm)
            // The encoder settings: AAC, 44.1 kHz, mono, 64 kbit/s.
            let aac: [String: Any] = [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 44100, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 64000]
            // The sound input; the format hint tells the writer what PCM will be appended.
            let input = AVAssetWriterInput(mediaType: .audio, outputSettings: aac, sourceFormatHint: pcm)
            // Not live.
            input.expectsMediaDataInRealTime = false
            // Add it, or stop.
            guard writer.canAdd(input) else { print("cannot add the sound track"); exit(3) }
            // Attach the sound track.
            writer.add(input)
            // Keep it for the loop below.
            audio = input
        }
        // The timed-metadata track input, and its adaptor, only when wanted.
        var meta: AVAssetWriterInput?
        // The adaptor that takes timed metadata groups.
        var metaAdaptor: AVAssetWriterInputMetadataAdaptor?
        // The key the metadata uses (the name Apple spatial video gives its parallax measurement).
        let key = "mdta/com.apple.quicktime.video.parallax-coverage.measured"
        // Only when the track is wanted.
        if withMeta {
            // The metadata description: one key whose value is raw bytes.
            let specification: [String: Any] = [kCMMetadataFormatDescriptionMetadataSpecificationKey_Identifier as String: key, kCMMetadataFormatDescriptionMetadataSpecificationKey_DataType as String: kCMMetadataBaseDataType_RawData as String]
            // Will hold the format description.
            var described: CMFormatDescription?
            // Create a boxed-metadata (mebx) description from it.
            CMMetadataFormatDescriptionCreateWithMetadataSpecifications(allocator: nil, metadataType: kCMMetadataFormatType_Boxed, metadataSpecifications: [specification] as CFArray, formatDescriptionOut: &described)
            // The metadata input with that description.
            let input = AVAssetWriterInput(mediaType: .metadata, outputSettings: nil, sourceFormatHint: described)
            // The adaptor.
            let adaptor = AVAssetWriterInputMetadataAdaptor(assetWriterInput: input)
            // Add the track.
            guard writer.canAdd(input) else { print("cannot add the metadata track"); exit(3) }
            // Attach it.
            writer.add(input)
            // Link it to the video track with a cdsc ("describes") reference, as Apple spatial video does.
            if input.canAddTrackAssociation(withTrackOf: video, type: AVAssetTrack.AssociationType.metadataReferent.rawValue) {
                // Make the link.
                input.addTrackAssociation(withTrackOf: video, type: AVAssetTrack.AssociationType.metadataReferent.rawValue)
            } else {
                // Without the link the test of it would fail, so say so now.
                print("cannot link the metadata track"); exit(3)
            }
            // Keep both for the loop below.
            meta = input; metaAdaptor = adaptor
        }
        // Start the file and its timeline at zero.
        guard writer.startWriting() else { print("cannot start writing", writer.error as Any); exit(2) }
        // The timeline starts at zero.
        writer.startSession(atSourceTime: .zero)
        // Position in the silence, counted in samples.
        var written = 0
        /// Writes silent sound up to the given sample number, in blocks of 1024, waiting (at most about a minute (a busy Mac can hold Apple's writer for more than ten seconds)) for room.
        func feed(_ upTo: Int) {
            // Only when a sound track exists.
            guard let input = audio, let format = pcm else { return }
            // Until the wanted position is reached.
            while written < upTo {
                // Wait for room, but not for ever.
                ready(input)
                // The last block may be shorter.
                let count = min(1024, upTo - written)
                // Make and append the block; a nil means CoreMedia refused.
                guard let block = silence(start: written, count: count, format: format, rate: 44100), input.append(block) else { print("cannot append sound", writer.error as Any); exit(4) }
                // Move on.
                written += count
            }
        }
        // Write every picture, with its metadata sample.
        for number in 0..<frames {
            // Wait until the encoder can take the next picture.
            ready(video)
            // This picture's time.
            let time = CMTime(value: CMTimeValue(number), timescale: CMTimeScale(rate))
            // The left-eye picture: grey level that changes with the picture number.
            let left = CMTaggedBuffer(tags: [.stereoView(.leftEye), .videoLayerID(0)], pixelBuffer: buffer(UInt8(number * 8 % 255), width, height))
            // The right-eye picture: a clearly different grey, so a test can tell the eyes apart.
            let right = CMTaggedBuffer(tags: [.stereoView(.rightEye), .videoLayerID(1)], pixelBuffer: buffer(UInt8((number * 8 + 60) % 255), width, height))
            // Append both eyes together as one frame.
            if !adaptor.appendTaggedBuffers([left, right], withPresentationTime: time) {
                // The encoder most likely refused MV-HEVC.
                print("cannot append a picture", writer.error as Any); exit(2)
            }
            // The metadata sample for this picture.
            if let input = meta, let adapt = metaAdaptor {
                // Wait for room.
                ready(input)
                // One item: four bytes whose first byte is the picture number.
                let item = AVMutableMetadataItem()
                // The key it belongs to.
                item.identifier = AVMetadataIdentifier(key)
                // Raw bytes.
                item.dataType = kCMMetadataBaseDataType_RawData as String
                // The value: picture number then 1, 2, 3.
                item.value = Data([UInt8(number % 256), 1, 2, 3]) as NSData
                // The item covers exactly this picture's time.
                let group = AVTimedMetadataGroup(items: [item], timeRange: CMTimeRange(start: time, duration: CMTime(value: 1, timescale: CMTimeScale(rate))))
                // Append it; failure would leave a short track, which the tests would notice.
                _ = adapt.append(group)
            }
            // Keep the sound about two seconds ahead of the pictures: the writer holds back pictures until the sound has
            // reached their time (measured: without a lead it stopped taking pictures at about 2 seconds).
            feed(min(frames, number + 1 + 2 * rate) * 44100 / rate)
        }
        // The video is complete.
        video.markAsFinished()
        // The metadata is complete.
        meta?.markAsFinished()
        // Write whatever sound is still missing, then close the sound track.
        if let input = audio {
            // Everything up to the very end of the pictures.
            feed(frames * 44100 / rate)
            // The sound is complete.
            input.markAsFinished()
        }
        // Finish the file; the semaphore turns the callback into a wait (this thread is not the main thread, so it may wait).
        let done = DispatchSemaphore(value: 0)
        // Ask the writer to finish and say when it has.
        writer.finishWriting { done.signal() }
        // Wait for it.
        done.wait()
        // A failed status means no usable file.
        guard writer.status == .completed else { print("cannot finish the file", writer.error as Any); exit(5) }
        // Say what was written, for the test's failure message.
        print("wrote \(out.path): \(frames) pictures")
        // End the program (the main thread is parked in dispatchMain).
        exit(0)
    }
}
