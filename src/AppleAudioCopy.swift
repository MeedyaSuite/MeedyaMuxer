// Copy tracks between QuickTime-family files with Apple's frameworks, which keep Apple spatial audio intact.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: BuildApp.command compiles this file into the helper program AppleAudioCopy inside the app bundle.
// The Python worker runs it when an MP4 or QuickTime file's audio (or all tracks) must be copied through Apple's own
// frameworks, because other tools can drop the spatial-audio data; it reads the tool's standard output and its
// exit status (0 good, 1 failed, with the reason on standard error). `decode` is the matching check that every
// audio track of a file decodes to its end.

// Usage:
//   AppleAudioCopy copy <source> <destination> audio   copies the audio tracks, the chapter list and the timed data not tied to the picture
//   AppleAudioCopy copy <source> <destination> all     copies every track
//   AppleAudioCopy decode <file>                       checks that every audio track decodes from start to end
// A destination ending in .mov is written as QuickTime. Any other name holds MPEG-4 data.
// Samples are copied, never re-encoded. Track flags, languages, alternate groups and track links are carried over.

// AVFoundation is Apple's media framework. Its reader (AVAssetReader) and writer (AVAssetWriter) move whole samples between QuickTime-family files (.mov, .mp4, .m4a) without decoding them. Copying the samples exactly as stored is what keeps Apple spatial audio intact, as the file header says.
import AVFoundation

/// A plain-English failure that main() prints on standard error before exiting with status 1. Error is Swift's marker for types that can be thrown.
struct Failure: Error { let message: String }

/// One source track and the pair of objects that copy it.
// A class, not a struct, because the writer's callback queue changes `finished` while other code holds the same object. `@unchecked Sendable` tells the compiler we accept that responsibility: each lane is used by one queue at a time (its own copy queue), so there is no sharing of one lane between queues. A lane is one track going from the reader to the writer.
/// One source track with the reader output and writer input that copy it; a class because the writer's queue changes `finished`.
final class Lane: @unchecked Sendable {
    /// The source track.
    let track: AVAssetTrack // the AVFoundation track being copied
    /// The reader side: hands out the track's samples exactly as stored (outputSettings nil means no decoding).
    let output: AVAssetReaderTrackOutput // reads the samples exactly as stored
    /// The writer side: receives those samples into the new file.
    let input: AVAssetWriterInput // writes them into the new file
    /// Set when the track's samples have all been written (or something failed), so the copy loop stops.
    var finished = false // set to true when the track is done or failed

    // Plain member-wise initialiser; written out because the class is final and has no default one.
    /// Stores the three objects; `finished` starts false.
    init(track: AVAssetTrack, output: AVAssetReaderTrackOutput, input: AVAssetWriterInput) {
        self.track = track // keep the track
        self.output = output // keep the reader output
        self.input = input // keep the writer input
    }
}

// The program's entry point: the compiler runs AppleAudioCopy.main(). This tool is built by BuildApp.command into the app bundle and is called by the Python worker for MP4/QuickTime audio copies that must keep spatial audio.
@main
/// Command-line tool: `copy` writes a new file from the chosen tracks of a source; `decode` only proves the audio can be decoded.
struct AppleAudioCopy {
    /// Reads the command line, runs `copy` or `decode`, and exits with status 0 on success or 1 after printing the reason on standard error.
    static func main() async {
        // Drop the program's own name, keeping only the user's words.
        let arguments = Array(CommandLine.arguments.dropFirst())
        // do/catch turns any thrown error into a message and an exit status.
        do {
            // Match on the verb and the number of words together: copy needs 4 (copy, source, destination, audio|all), decode needs 2.
            switch (arguments.first, arguments.count) {
            // Only the two known scopes are accepted.
            case ("copy", 4) where ["audio", "all"].contains(arguments[3]):
                // Both `copy` arguments (source, destination) are file URLs; `everything` is true when the scope word is "all".
                try await copy(URL(fileURLWithPath: arguments[1]), to: URL(fileURLWithPath: arguments[2]),
                               everything: arguments[3] == "all")
            // Check every audio track decodes.
            case ("decode", 2):
                // `decode`: check that every audio track of the file decodes to the end.
                try await decode(URL(fileURLWithPath: arguments[1]))
            // Anything else is a usage error.
            default:
                // A wrong command line gets the usage message.
                throw Failure(message: "Use: copy <source> <destination> audio|all, or decode <file>.")
            }
        // Our own failures carry a ready message; print it as it is.
        } catch let failure as Failure {
            // Print the message on standard error with a line break.
            FileHandle.standardError.write(Data((failure.message + "\n").utf8))
            exit(1) // exit with status 1 so the caller sees the failure
        // Any other error (from AVFoundation) is printed with its description and its full value, which helps diagnosis.
        } catch {
            // Print the system's text and the full error value, which helps diagnosis.
            FileHandle.standardError.write(Data(("\(error.localizedDescription) \(error)\n").utf8))
            exit(1) // exit with status 1
        }
    }

    /// QuickTime audio keeps its usual file type, whatever extension it carries.
    /// - Parameter url: the media file.
    /// - Returns: an AVURLAsset. For a .qta file (QuickTime audio) on macOS 14 or later the MIME type is overridden to video/quicktime, so AVFoundation reads it as QuickTime whatever the extension suggests; other files are opened normally.
    private static func asset(_ url: URL) -> AVURLAsset {
        // `#available(macOS 14.0, *)` guards use of an option that older systems do not have.
        if url.pathExtension.lowercased() == "qta", #available(macOS 14.0, *) {
            // A .qta file (QuickTime audio) needs its MIME type set so AVFoundation reads it; macOS 14 and later only.
            return AVURLAsset(url: url, options: [AVURLAssetOverrideMIMETypeKey: "video/quicktime"])
        }
        // Everything else: open as given.
        return AVURLAsset(url: url)
    }

    /// Audio tracks, plus timed data that describes them or the recording as a whole.
    /// - Parameter tracks: all tracks of the source; `everything`: true to keep them all.
    /// - Returns: the tracks to copy. Throws if AVFoundation cannot load track links.
    private static func chosen(_ tracks: [AVAssetTrack], everything: Bool) async throws -> [AVAssetTrack] {
        // "all" mode copies every track unchanged.
        if everything { return tracks }
        // The audio tracks.
        let audio = tracks.filter { $0.mediaType == .audio }
        // The numbers of the picture tracks, used below to tell which timed data describes the picture.
        let pictureIDs = Set(tracks.filter { $0.mediaType == .video }.map(\.trackID))
        // The list being built, starting with the audio.
        var result = audio
        // The chapter list belongs to the file, whichever track points to it, so a sound-only copy keeps it too (P18).
        // Numbers of tracks that some track points to as its chapter list.
        var chapterIDs = Set<CMPersistentTrackID>()
        // Ask every track which chapter-list tracks it points to.
        for track in tracks {
            // Remember each target's number.
            for target in try await track.loadAssociatedTracks(ofType: .chapterList) { chapterIDs.insert(target.trackID) }
        }
        // Add each chapter-list track that is not already chosen.
        for track in tracks where chapterIDs.contains(track.trackID) && !result.contains(where: { $0.trackID == track.trackID }) {
            // Keep it.
            result.append(track)
        }
        // Timed metadata tracks: keep those that describe the audio or the whole recording, but not those tied to the picture (the picture is not copied in "audio" mode, so such data would point at nothing).
        for track in tracks where track.mediaType == .metadata {
            // Becomes true when this track is linked to a picture track.
            var aboutPicture = false
            // For each kind of link this track has...
            for kind in try await track.load(.availableTrackAssociationTypes) {
                // ...the tracks it points to.
                let targets = try await track.loadAssociatedTracks(ofType: kind)
                // Any link to a picture track marks the data as picture data.
                if targets.contains(where: { pictureIDs.contains($0.trackID) }) { aboutPicture = true }
            }
            // Keep data that is not about the picture.
            if !aboutPicture { result.append(track) }
        }
        // Audio, chapter lists and non-picture timed data.
        return result
    }

    /// Copies the chosen tracks, with their settings, links and groups, sample by sample (no re-encoding).
    /// - Parameter source: the file to read; `destination`: the file to write, QuickTime if it ends in .mov and MPEG-4 otherwise; `everything`: copy every track, not only audio.
    /// - Throws: Failure with a plain message, or an AVFoundation error, if there is no audio (only when `everything` is false), a track cannot be read or added, or reading or writing stops early. Prints how many tracks were copied and any links that could not be kept.
    static func copy(_ source: URL, to destination: URL, everything: Bool) async throws {
        // The source opened through the helper above.
        let movie = asset(source)
        // The tracks to copy, chosen from all the source's tracks.
        let tracks = try await chosen(try await movie.load(.tracks), everything: everything)
        // A sound-only copy with no audio would be pointless: refuse. A copy of every track needs no sound (3D video can come without any).
        guard everything || tracks.contains(where: { $0.mediaType == .audio }) else {
            // The helper cannot copy audio that is not there, so say so.
            throw Failure(message: "The file has no audio that macOS can read.")
        }
        // One reader for all tracks.
        let reader = try AVAssetReader(asset: movie)
        // The file type follows the destination's extension: .mov gives QuickTime, anything else MPEG-4.
        let type: AVFileType = destination.pathExtension.lowercased() == "mov" ? .mov : .mp4
        // The writer for the destination file.
        let writer = try AVAssetWriter(outputURL: destination, fileType: type)
        // Carry over the file-level tags (title, artist and so on).
        writer.metadata = try await movie.load(.metadata)

        // One lane per copied track.
        var lanes: [Lane] = []
        // Build the reader output and writer input for each track.
        for track in tracks {
            // The track's sample format descriptions; the first is given to the writer as a hint so it can write the right codec settings for samples it will not re-encode.
            let formats = try await track.load(.formatDescriptions)
            // outputSettings nil asks for the compressed samples exactly as stored.
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
            // Allow the reader to hand over its own buffers instead of copying each sample: faster and less memory.
            output.alwaysCopiesSampleData = false
            // The reader may refuse a track it cannot read; say which.
            guard reader.canAdd(output) else { throw Failure(message: "macOS cannot read track \(track.trackID).") }
            // Register the output with the reader.
            reader.add(output)
            // The writer input for the same kind of media; nil settings with a format hint means pass-through.
            let input = AVAssetWriterInput(mediaType: track.mediaType, outputSettings: nil,
                                           sourceFormatHint: formats.first)
            // This is a file copy, not a live capture, so the writer may buffer for efficiency.
            input.expectsMediaDataInRealTime = false
            // Carry over the track's language (old three-letter code) and the full language tag, its enabled flag and its own tags.
            input.languageCode = try await track.load(.languageCode)
            input.extendedLanguageTag = try await track.load(.extendedLanguageTag) // the full language tag, such as "en-GB"
            input.marksOutputTrackAsEnabled = try await track.load(.isEnabled) // whether the track is enabled
            input.metadata = try await track.load(.metadata) // the track's own metadata items
            // Only a picture track has a display transform and its own time scale.
            if track.mediaType == .video {
                // Keeps rotation and flip, so a portrait video still plays upright.
                input.transform = try await track.load(.preferredTransform)
                // Keeps the track's original time scale so timestamps are not rounded.
                input.mediaTimeScale = try await track.load(.naturalTimeScale)
            }
            // The chosen container may be unable to hold this track type; say which.
            guard writer.canAdd(input) else {
                // Name the track and its kind (such as "soun") so the failure can be traced.
                throw Failure(message: "This format cannot hold track \(track.trackID) (\(track.mediaType.rawValue)).")
            }
            // Register the input with the writer.
            writer.add(input)
            // Remember the pair for the copy loop.
            lanes.append(Lane(track: track, output: output, input: input))
        }

        // Alternate groups decide which of several tracks plays, such as spatial audio and its stereo fallback.
        // Copy each alternate group (see the comment above) the writer can hold.
        for group in try await movie.load(.trackGroups) {
            // The lanes whose track belongs to this group (trackIDs are NSNumbers, so int32Value is compared).
            let members = lanes.filter { lane in group.trackIDs.contains { $0.int32Value == lane.track.trackID } }
            // A group of one track decides nothing.
            guard members.count > 1 else { continue }
            // The member that plays by default: the first one that is enabled in the source.
            var preferred: AVAssetWriterInput?
            // Find it and stop.
            for lane in members where try await lane.track.load(.isEnabled) { preferred = lane.input; break }
            // Build the writer's group with that default.
            let writerGroup = AVAssetWriterInputGroup(inputs: members.map(\.input), defaultInput: preferred)
            // If the container cannot keep the group, fail loudly rather than lose which track plays.
            guard writer.canAdd(writerGroup) else { throw Failure(message: "A track group could not be kept.") }
            // Register the group.
            writer.add(writerGroup)
        }
        // Links between tracks, such as a fallback or timed data describing a track.
        var lost: [String] = []
        // Chapter lists that are copied and still have a link from a copied track (#195).
        var linkedChapters = Set<CMPersistentTrackID>()
        // For each copied track, copy its links to other copied tracks.
        for lane in lanes {
            // Each kind of link (fallback, chapter list, timed metadata, ...).
            for kind in try await lane.track.load(.availableTrackAssociationTypes) {
                // Each track it points to.
                for target in try await lane.track.loadAssociatedTracks(ofType: kind) {
                    // Skip links to tracks that are not being copied.
                    guard let other = lanes.first(where: { $0.track.trackID == target.trackID }) else { continue }
                    // The writer may refuse some link types.
                    if lane.input.canAddTrackAssociation(withTrackOf: other.input, type: kind.rawValue) {
                        // Recreate the link in the new file.
                        lane.input.addTrackAssociation(withTrackOf: other.input, type: kind.rawValue)
                        // Note which chapter lists kept their link.
                        if kind == .chapterList { linkedChapters.insert(target.trackID) }
                    } else {
                        // A link the writer refuses is reported at the end, never hidden.
                        lost.append("\(kind.rawValue) link from track \(lane.track.trackID)")
                    }
                }
            }
        }
        // A chapter list that only a picture track pointed to (the picture is not copied) is pointed to again from
        // the first copied sound track, so the chapters stay chapters (#195).
        // Only when there is a copied sound track to point from.
        if let firstSound = lanes.first(where: { $0.track.mediaType == .audio }) {
            // Chapter-list tracks that any source track points to.
            var wanted = Set<CMPersistentTrackID>()
            // Look through all source tracks, copied or not.
            for track in try await movie.load(.tracks) {
                // Collect each chapter-list target.
                for target in try await track.loadAssociatedTracks(ofType: .chapterList) { wanted.insert(target.trackID) }
            }
            // A copied chapter list that no copied track points to yet.
            for lane in lanes where wanted.contains(lane.track.trackID) && !linkedChapters.contains(lane.track.trackID) {
                // Add the chapter link from the first sound track, if the writer accepts it. (Both add and check use the raw text of the chapter-list type.)
                if firstSound.input.canAddTrackAssociation(withTrackOf: lane.input, type: AVAssetTrack.AssociationType.chapterList.rawValue) {
                    // Link the chapter track to the first sound track, as the source file had.
                    firstSound.input.addTrackAssociation(withTrackOf: lane.input, type: AVAssetTrack.AssociationType.chapterList.rawValue)
                }
            }
        }

        // Start the reader; `startReading()` is false on failure, and then reader.error says why.
        guard reader.startReading() else { throw reader.error ?? Failure(message: "macOS could not read the file.") }
        // Start the writer the same way.
        guard writer.startWriting() else { throw writer.error ?? Failure(message: "macOS could not write the file.") }
        // Samples keep their source timestamps, so the session begins at time zero.
        writer.startSession(atSourceTime: .zero)
        // Copy all tracks at once: one task per lane, each waiting until its writer input is ready. All finish before the next line runs.
        await withTaskGroup(of: Void.self) { group in
            // `number` makes each queue's name unique for debugging.
            for (number, lane) in lanes.enumerated() {
                // Start one task for this lane.
                group.addTask {
                    // Bridge the writer's callback style into async/await: the task waits here until done.resume() is called exactly once (the checked version traps if it is not).
                    await withCheckedContinuation { done in
                        // A private queue for this lane's callback.
                        let queue = DispatchQueue(label: "copy.\(number)")
                        // The writer calls this block whenever it can take more samples.
                        lane.input.requestMediaDataWhenReady(on: queue) {
                            // Keep feeding samples while the writer has room.
                            while !lane.finished && lane.input.isReadyForMoreMediaData {
                                // Take the next sample and append it. The guard fails at the end of the track (no sample) or if the writer refused it.
                                guard let sample = lane.output.copyNextSampleBuffer(), lane.input.append(sample) else {
                                    // Stop feeding this lane.
                                    lane.finished = true
                                    // Tell the writer no more samples will come for this track.
                                    lane.input.markAsFinished()
                                    // Release the waiting task.
                                    done.resume()
                                    return // leave the writer's callback; this lane is done
                                }
                            }
                        }
                    }
                }
            }
        }
        // If the reader did not reach the end, the output is incomplete: cancel and report.
        guard reader.status == .completed else {
            // Stop and discard the unfinished output.
            writer.cancelWriting()
            // Stop with the reader's own error if there is one, otherwise a fixed message.
            throw reader.error ?? Failure(message: "macOS stopped reading before the end.")
        }
        // Write the file's index and close it.
        await writer.finishWriting()
        // A writer failure (disk full, format problem) shows here.
        guard writer.status == .completed else { throw writer.error ?? Failure(message: "macOS could not finish the file.") }
        // Tell the caller (the Python worker reads this output) how many tracks were copied.
        print("copied \(lanes.count) track(s)")
        // And list any links that could not be kept.
        if !lost.isEmpty { print("not kept: " + lost.joined(separator: ", ")) }
    }

    /// Checks that every audio track can be decoded from start to end, as a test that the copy is playable.
    /// - Throws: Failure when there is no audio track, a track cannot start decoding, or it yields no frames or stops early. Prints the frame count of each track.
    static func decode(_ url: URL) async throws {
        // Open the file through the same helper.
        let movie = asset(url)
        // Only the audio tracks matter here.
        let tracks = try await movie.loadTracks(withMediaType: .audio)
        // A file with no audio fails the check.
        guard !tracks.isEmpty else { throw Failure(message: "No audio track can be read.") }
        // Number tracks from 0, shown to the person from 1.
        for (number, track) in tracks.enumerated() {
            // A separate reader per track.
            let reader = try AVAssetReader(asset: movie)
            // Ask for decoded linear PCM (kAudioFormatLinearPCM, uncompressed samples) instead of the stored format, which makes AVFoundation decode every sample.
            let output = AVAssetReaderTrackOutput(track: track, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM])
            // Register it (no canAdd check here: a failure shows at startReading).
            reader.add(output)
            // Decoding could not start.
            guard reader.startReading() else { throw Failure(message: "Audio track \(number + 1) cannot be decoded.") }
            // Count of audio frames decoded.
            var frames = 0
            // Read to the end, adding each buffer's frame count.
            while let sample = output.copyNextSampleBuffer() { frames += CMSampleBufferGetNumSamples(sample) }
            // Success means the reader reached the end and produced at least one frame.
            guard reader.status == .completed, frames > 0 else {
                // A track that stops early or yields no frame is reported by its number (counting from 1).
                throw Failure(message: "Audio track \(number + 1) did not decode to the end.")
            }
            // Report the track's frame count.
            print("track \(number + 1): \(frames) frames")
        }
    }
}
