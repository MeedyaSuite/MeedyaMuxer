// Ask macOS (AVFoundation) what it makes of the 3D (stereo) video in one or more files, and print the answer as plain lines.
// Usage: stereocheck <file> [<file> ...]. It only reads; it writes nothing and plays nothing.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Fit in the project: this is a developer and test tool, not part of the app. tests/test_two_view_fixtures.py builds it with
// swiftc and runs it to learn whether the Mac itself treats a file as stereo multiview video (two eye views in one track),
// which is the question FFprobe cannot answer. Later work packages (#445 to #448) use the same lines to check the copies
// the app writes. The output is one block per video track:
//   track N stereoMultiview=true|false
//   format M width=W height=H cleanAperture=WxH leftEye=true|false|missing rightEye=true|false|missing
//   packing M SideBySide|OverUnder|none|unavailable   (one line after each format line: how two eyes share one picture)
// Exit code 0 when every file could be read, 1 when one could not (the line says which and why), 2 for no file named.
// AVFoundation is Apple's media framework: https://developer.apple.com/documentation/avfoundation
import AVFoundation // AVFoundation opens the file and reads its tracks.
// CoreMedia reads the picture descriptions (sizes, apertures, eye flags).
import CoreMedia

// The files to look at are the command-line arguments after the program name.
let paths = Array(CommandLine.arguments.dropFirst())
// With no file named there is nothing to do; say how to call the tool.
if paths.isEmpty {
    // The usage line goes to the normal output so a test can show it.
    print("usage: stereocheck <file> [<file> ...]")
    // Wrong command line.
    exit(2)
}
// The asynchronous AVFoundation calls run in a task; this semaphore lets the top-level code wait for them to finish.
let finished = DispatchSemaphore(value: 0)
// Set to 1 when any file cannot be read.
var status: Int32 = 0

/// Prints the frame-packing word (how two eyes share one picture) the Mac reads from a picture description.
/// SideBySide and OverUnder come from a 'pack' box in the file; none means the file states nothing; unavailable means this macOS is older than 15.
func packingWord(_ description: CMFormatDescription) -> String {
    // The frame-packing key was added in macOS 15, so an older system cannot answer.
    guard #available(macOS 15.0, *) else { return "unavailable" }
    // The extension is a string such as SideBySide when the file states it, and absent when it does not.
    guard let value = CMFormatDescriptionGetExtension(description, extensionKey: kCMFormatDescriptionExtension_ViewPackingKind) else { return "none" }
    // Print the word the Mac gives, or none when it is not text.
    return (value as? String) ?? "none"
}

/// Prints a yes/no/missing word for one boolean format-description extension (HasLeftStereoEyeView and its pair).
func eyeWord(_ description: CMFormatDescription, _ key: CFString) -> String {
    // The extension is a CFBoolean when present and absent when the file does not say.
    guard let value = CMFormatDescriptionGetExtension(description, extensionKey: key) else { return "missing" }
    // CFBoolean prints as true or false through NSNumber.
    return (value as? NSNumber)?.boolValue == true ? "true" : "false"
}

// Runs the checks for every file, then lets the program end.
Task {
    // One file at a time, in the order given.
    for path in paths {
        // Open the file as an asset.
        let asset = AVURLAsset(url: URL(fileURLWithPath: path))
        // Reading can throw when the file is damaged or not a movie.
        do {
            // The video tracks of the file.
            let tracks = try await asset.loadTracks(withMediaType: .video)
            // The file's name, so output from several files stays readable.
            print("file \(URL(fileURLWithPath: path).lastPathComponent) videoTracks=\(tracks.count)")
            // Each video track, counted from 1.
            for (number, track) in tracks.enumerated() {
                // The characteristics AVFoundation derives (stereo multiview is one of them).
                let characteristics = try await track.load(.mediaCharacteristics)
                // True when the Mac treats the track as holding two eye views.
                let stereo = characteristics.contains(.containsStereoMultiviewVideo)
                // One line per track.
                print("track \(number + 1) stereoMultiview=\(stereo)")
                // The sample descriptions of the track (an MV-HEVC file may have more than one).
                let descriptions = try await track.load(.formatDescriptions)
                // Each description, counted from 1.
                for (index, description) in descriptions.enumerated() {
                    // The picture size from the description.
                    let size = CMVideoFormatDescriptionGetDimensions(description)
                    // The clean aperture (the part of the picture meant to be shown), measured from the top left.
                    let aperture = CMVideoFormatDescriptionGetCleanAperture(description, originIsAtTopLeft: true)
                    // The two eye-view flags the file records.
                    let left = eyeWord(description, kCMFormatDescriptionExtension_HasLeftStereoEyeView)
                    // The right eye's flag.
                    let right = eyeWord(description, kCMFormatDescriptionExtension_HasRightStereoEyeView)
                    // One line per description; with no aperture box in the file, the whole picture size is printed.
                    print("format \(index + 1) width=\(size.width) height=\(size.height) cleanAperture=\(Int(aperture.width))x\(Int(aperture.height)) leftEye=\(left) rightEye=\(right)")
                    // One more line for the frame-packing word, so the format line above keeps its shape for older tests.
                    print("packing \(index + 1) \(packingWord(description))")
                }
            }
        } catch { // The file is damaged or not a movie.
            // Say which file failed and why, then remember it for the exit code.
            print("file \(path) error: \(error.localizedDescription)")
            // A failed read is a non-zero exit.
            status = 1
        }
    }
    // Wake the waiting top-level code.
    finished.signal()
}
// Wait until the task has printed everything.
finished.wait()
// Leave with the status the loop set.
exit(status)
