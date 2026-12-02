// Copy tracks between QuickTime-family files with Apple's frameworks, which keep Apple spatial audio intact.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Usage:
//   AppleAudioCopy copy <source> <destination> audio   copies the audio tracks, the chapter list and the timed data not tied to the picture
//   AppleAudioCopy copy <source> <destination> all     copies every track
//   AppleAudioCopy decode <file>                       checks that every audio track decodes from start to end
// A destination ending in .mov is written as QuickTime. Any other name holds MPEG-4 data.
// Samples are copied, never re-encoded. Track flags, languages, alternate groups and track links are carried over.

import AVFoundation

struct Failure: Error { let message: String }

/// One source track and the pair of objects that copy it.
final class Lane: @unchecked Sendable {
    let track: AVAssetTrack
    let output: AVAssetReaderTrackOutput
    let input: AVAssetWriterInput
    var finished = false

    init(track: AVAssetTrack, output: AVAssetReaderTrackOutput, input: AVAssetWriterInput) {
        self.track = track
        self.output = output
        self.input = input
    }
}

@main
struct AppleAudioCopy {
    static func main() async {
        let arguments = Array(CommandLine.arguments.dropFirst())
        do {
            switch (arguments.first, arguments.count) {
            case ("copy", 4) where ["audio", "all"].contains(arguments[3]):
                try await copy(URL(fileURLWithPath: arguments[1]), to: URL(fileURLWithPath: arguments[2]),
                               everything: arguments[3] == "all")
            case ("decode", 2):
                try await decode(URL(fileURLWithPath: arguments[1]))
            default:
                throw Failure(message: "Use: copy <source> <destination> audio|all, or decode <file>.")
            }
        } catch let failure as Failure {
            FileHandle.standardError.write(Data((failure.message + "\n").utf8))
            exit(1)
        } catch {
            FileHandle.standardError.write(Data(("\(error.localizedDescription) \(error)\n").utf8))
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

    /// Audio tracks, plus timed data that describes them or the recording as a whole.
    private static func chosen(_ tracks: [AVAssetTrack], everything: Bool) async throws -> [AVAssetTrack] {
        if everything { return tracks }
        let audio = tracks.filter { $0.mediaType == .audio }
        let pictureIDs = Set(tracks.filter { $0.mediaType == .video }.map(\.trackID))
        var result = audio
        // The chapter list belongs to the file, whichever track points to it, so a sound-only copy keeps it too (P18).
        var chapterIDs = Set<CMPersistentTrackID>()
        for track in tracks {
            for target in try await track.loadAssociatedTracks(ofType: .chapterList) { chapterIDs.insert(target.trackID) }
        }
        for track in tracks where chapterIDs.contains(track.trackID) && !result.contains(where: { $0.trackID == track.trackID }) {
            result.append(track)
        }
        for track in tracks where track.mediaType == .metadata {
            var aboutPicture = false
            for kind in try await track.load(.availableTrackAssociationTypes) {
                let targets = try await track.loadAssociatedTracks(ofType: kind)
                if targets.contains(where: { pictureIDs.contains($0.trackID) }) { aboutPicture = true }
            }
            if !aboutPicture { result.append(track) }
        }
        return result
    }

    static func copy(_ source: URL, to destination: URL, everything: Bool) async throws {
        let movie = asset(source)
        let tracks = try await chosen(try await movie.load(.tracks), everything: everything)
        guard tracks.contains(where: { $0.mediaType == .audio }) else {
            throw Failure(message: "The file has no audio that macOS can read.")
        }
        let reader = try AVAssetReader(asset: movie)
        let type: AVFileType = destination.pathExtension.lowercased() == "mov" ? .mov : .mp4
        let writer = try AVAssetWriter(outputURL: destination, fileType: type)
        writer.metadata = try await movie.load(.metadata)

        var lanes: [Lane] = []
        for track in tracks {
            let formats = try await track.load(.formatDescriptions)
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
            output.alwaysCopiesSampleData = false
            guard reader.canAdd(output) else { throw Failure(message: "macOS cannot read track \(track.trackID).") }
            reader.add(output)
            let input = AVAssetWriterInput(mediaType: track.mediaType, outputSettings: nil,
                                           sourceFormatHint: formats.first)
            input.expectsMediaDataInRealTime = false
            input.languageCode = try await track.load(.languageCode)
            input.extendedLanguageTag = try await track.load(.extendedLanguageTag)
            input.marksOutputTrackAsEnabled = try await track.load(.isEnabled)
            input.metadata = try await track.load(.metadata)
            if track.mediaType == .video {
                input.transform = try await track.load(.preferredTransform)
                input.mediaTimeScale = try await track.load(.naturalTimeScale)
            }
            guard writer.canAdd(input) else {
                throw Failure(message: "This format cannot hold track \(track.trackID) (\(track.mediaType.rawValue)).")
            }
            writer.add(input)
            lanes.append(Lane(track: track, output: output, input: input))
        }

        // Alternate groups decide which of several tracks plays, such as spatial audio and its stereo fallback.
        for group in try await movie.load(.trackGroups) {
            let members = lanes.filter { lane in group.trackIDs.contains { $0.int32Value == lane.track.trackID } }
            guard members.count > 1 else { continue }
            var preferred: AVAssetWriterInput?
            for lane in members where try await lane.track.load(.isEnabled) { preferred = lane.input; break }
            let writerGroup = AVAssetWriterInputGroup(inputs: members.map(\.input), defaultInput: preferred)
            guard writer.canAdd(writerGroup) else { throw Failure(message: "A track group could not be kept.") }
            writer.add(writerGroup)
        }
        // Links between tracks, such as a fallback or timed data describing a track.
        var lost: [String] = []
        // Chapter lists that are copied and still have a link from a copied track (#195).
        var linkedChapters = Set<CMPersistentTrackID>()
        for lane in lanes {
            for kind in try await lane.track.load(.availableTrackAssociationTypes) {
                for target in try await lane.track.loadAssociatedTracks(ofType: kind) {
                    guard let other = lanes.first(where: { $0.track.trackID == target.trackID }) else { continue }
                    if lane.input.canAddTrackAssociation(withTrackOf: other.input, type: kind.rawValue) {
                        lane.input.addTrackAssociation(withTrackOf: other.input, type: kind.rawValue)
                        if kind == .chapterList { linkedChapters.insert(target.trackID) }
                    } else {
                        lost.append("\(kind.rawValue) link from track \(lane.track.trackID)")
                    }
                }
            }
        }
        // A chapter list that only a picture track pointed to (the picture is not copied) is pointed to again from
        // the first copied sound track, so the chapters stay chapters (#195).
        if let firstSound = lanes.first(where: { $0.track.mediaType == .audio }) {
            var wanted = Set<CMPersistentTrackID>()
            for track in try await movie.load(.tracks) {
                for target in try await track.loadAssociatedTracks(ofType: .chapterList) { wanted.insert(target.trackID) }
            }
            for lane in lanes where wanted.contains(lane.track.trackID) && !linkedChapters.contains(lane.track.trackID) {
                if firstSound.input.canAddTrackAssociation(withTrackOf: lane.input, type: AVAssetTrack.AssociationType.chapterList.rawValue) {
                    firstSound.input.addTrackAssociation(withTrackOf: lane.input, type: AVAssetTrack.AssociationType.chapterList.rawValue)
                }
            }
        }

        guard reader.startReading() else { throw reader.error ?? Failure(message: "macOS could not read the file.") }
        guard writer.startWriting() else { throw writer.error ?? Failure(message: "macOS could not write the file.") }
        writer.startSession(atSourceTime: .zero)
        await withTaskGroup(of: Void.self) { group in
            for (number, lane) in lanes.enumerated() {
                group.addTask {
                    await withCheckedContinuation { done in
                        let queue = DispatchQueue(label: "copy.\(number)")
                        lane.input.requestMediaDataWhenReady(on: queue) {
                            while !lane.finished && lane.input.isReadyForMoreMediaData {
                                guard let sample = lane.output.copyNextSampleBuffer(), lane.input.append(sample) else {
                                    lane.finished = true
                                    lane.input.markAsFinished()
                                    done.resume()
                                    return
                                }
                            }
                        }
                    }
                }
            }
        }
        guard reader.status == .completed else {
            writer.cancelWriting()
            throw reader.error ?? Failure(message: "macOS stopped reading before the end.")
        }
        await writer.finishWriting()
        guard writer.status == .completed else { throw writer.error ?? Failure(message: "macOS could not finish the file.") }
        print("copied \(lanes.count) track(s)")
        if !lost.isEmpty { print("not kept: " + lost.joined(separator: ", ")) }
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
