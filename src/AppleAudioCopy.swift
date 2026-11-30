// Copy a file's audio tracks into an M4A file with Apple's frameworks, which keep Apple spatial audio intact.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Usage:
//   AppleAudioCopy copy <source> <destination>   copies every audio track without re-encoding
//   AppleAudioCopy decode <file>                 checks that every audio track decodes from start to end
// The destination holds MPEG-4 data. An .m4a name is expected.

import AVFoundation

struct Failure: Error { let message: String }

@main
struct AppleAudioCopy {
    static func main() async {
        let arguments = Array(CommandLine.arguments.dropFirst())
        do {
            switch (arguments.first, arguments.count) {
            case ("copy", 3):
                try await copy(URL(fileURLWithPath: arguments[1]), to: URL(fileURLWithPath: arguments[2]))
            case ("decode", 2):
                try await decode(URL(fileURLWithPath: arguments[1]))
            default:
                throw Failure(message: "Use: copy <source> <destination>, or decode <file>.")
            }
        } catch let failure as Failure {
            FileHandle.standardError.write(Data((failure.message + "\n").utf8))
            exit(1)
        } catch {
            FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
            exit(1)
        }
    }

    /// QuickTime audio keeps its usual file type, whatever extension it carries.
    private static func asset(_ url: URL) -> AVURLAsset {
        if url.pathExtension.lowercased() == "qta", #available(macOS 14.0, *) {
            return AVURLAsset(url: url, options: [AVURLAssetOverrideMIMETypeKey: "video/quicktime"])
        }
        return AVURLAsset(url: url)
    }

    static func copy(_ source: URL, to destination: URL) async throws {
        let movie = asset(source)
        let tracks = try await movie.loadTracks(withMediaType: .audio)
        guard !tracks.isEmpty else { throw Failure(message: "The file has no audio that macOS can read.") }
        let composition = AVMutableComposition()
        for track in tracks {
            guard let target = composition.addMutableTrack(withMediaType: .audio,
                                                           preferredTrackID: kCMPersistentTrackID_Invalid) else {
                throw Failure(message: "macOS could not prepare an audio track.")
            }
            let range = try await track.load(.timeRange)
            try target.insertTimeRange(range, of: track, at: range.start)
            target.languageCode = try await track.load(.languageCode)
            target.extendedLanguageTag = try await track.load(.extendedLanguageTag)
        }
        guard let session = AVAssetExportSession(asset: composition, presetName: AVAssetExportPresetPassthrough) else {
            throw Failure(message: "macOS cannot copy this audio.")
        }
        session.metadata = try await movie.load(.metadata)
        // Apple's M4A file type cannot hold spatial audio, so write MPEG-4 under the chosen name.
        let working = destination.deletingPathExtension().appendingPathExtension("copy.mp4")
        session.outputURL = working
        session.outputFileType = .mp4
        await session.export()
        guard session.status == .completed else {
            throw Failure(message: session.error?.localizedDescription ?? "macOS could not copy the audio.")
        }
        try FileManager.default.moveItem(at: working, to: destination)
    }

    static func decode(_ url: URL) async throws {
        let movie = asset(url)
        let tracks = try await movie.loadTracks(withMediaType: .audio)
        guard !tracks.isEmpty else { throw Failure(message: "No audio track can be read.") }
        for (number, track) in tracks.enumerated() {
            let reader = try AVAssetReader(asset: movie)
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM])
            reader.add(output)
            guard reader.startReading() else { throw Failure(message: "Audio track \(number + 1) cannot be decoded.") }
            var frames = 0
            while let sample = output.copyNextSampleBuffer() { frames += CMSampleBufferGetNumSamples(sample) }
            guard reader.status == .completed, frames > 0 else {
                throw Failure(message: "Audio track \(number + 1) did not decode to the end.")
            }
            print("track \(number + 1): \(frames) frames")
        }
    }
}
