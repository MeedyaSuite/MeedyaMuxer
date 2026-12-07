// Lists every chapter language Apple's reader finds in a file, with each language's chapter names (read only).
// Copyright © 2026 MWBM Partners. All rights reserved.
// Usage: chapterlocales FILE            Prints one line per chapter: LOCALE, start seconds, name, separated by tabs.
//        chapterlocales --artwork FILE  Adds the chapter picture Apple returns: TYPE, size in bytes and SHA-256 (or "none").
// How it fits: a developer and test tool, not shipped in the app. tests/chapter_apple.py compiles it with swiftc and runs it on
// files the app wrote, to prove that Apple's own reader (AVFoundation, the one QuickTime Player and Finder use) finds every chapter
// language and its names, and the chapter picture when asked. Output goes to standard output, tab separated, one line per
// chapter. Errors go to standard error with exit status 1; success is 0. Limits: the first command-line word is read with no
// check, so a missing file argument crashes it (acceptable for a test tool). Chapter lists in QuickTime files:
// https://developer.apple.com/documentation/quicktime-file-format/chapter_lists ; AVFoundation:
// https://developer.apple.com/documentation/avfoundation/avasset
import AVFoundation
// AVFoundation: AVURLAsset and its chapter loading calls.
import CryptoKit
// CryptoKit: SHA256, used to fingerprint a chapter picture.
import Foundation
// Foundation: URL, Data, DispatchSemaphore, FileHandle and exit().

// All command-line words; index 0 is the program path.
let arguments = CommandLine.arguments
// True when the first word is --artwork and a file name follows it.
let artwork = arguments.count > 2 && arguments[1] == "--artwork"
// The file to read: word 2 with --artwork, otherwise word 1.
let url = URL(fileURLWithPath: arguments[artwork ? 2 : 1])
// Open it as an AVFoundation asset; nothing is read until a load call asks.
let asset = AVURLAsset(url: url)
// A semaphore so the plain top-level script can wait for the async Task below.
let done = DispatchSemaphore(value: 0)
// Set to true if any error was thrown, so the exit status can be 1.
var failed = false
// Run the async loading in a Task, because the load calls need await.
Task {
    // A do-block so any thrown error reaches the catch at the end.
    do {
        // Every chapter language (locale) the file offers, for example en, en-US, fr.
        for locale in try await asset.load(.availableChapterLocales) {
            // With --artwork also ask for groups that contain a picture (the common artwork key); otherwise no extra filter.
            let keys: [AVMetadataKey] = artwork ? [.commonKeyArtwork] : []
            // Load the chapters for this language: one group per chapter, holding its start and end time and its metadata items.
            let groups = try await asset.loadChapterMetadataGroups(withTitleLocale: locale, containingItemsWithCommonKeys: keys)
            // Visit each chapter.
            for group in groups {
                // The chapter name; empty until found.
                var title = ""
                // True once a title whose own locale equals the one asked for was found.
                var matched = false
                // The picture description for this chapter; the word none when there is no picture.
                var picture = "none"
                // Look at each metadata item of the chapter.
                for item in group.items {
                    // A group for a bare language (en) holds the title of every track of that language (en, en-US):
                    // the title is the one whose own locale is the one asked for, else the first one found.
                    // Take items that are the title, or untitled items when no title has been found yet (some files tag the name without the common key).
                    if item.commonKey == .commonKeyTitle || (item.commonKey == nil && title.isEmpty) {
                        // Read the text value; an item with no text gives an empty string.
                        let text = try await item.load(.stringValue) ?? ""
                        // An exact locale match is the best title and is final.
                        if item.locale?.identifier == locale.identifier { title = text; matched = true }
                        // Otherwise remember the first title found, unless an exact match was already taken.
                        else if !matched && title.isEmpty { title = text }
                    }
                    // With --artwork, take the picture item of this chapter.
                    if artwork && item.commonKey == .commonKeyArtwork {
                        // Load its bytes (empty when there are none).
                        let data = try await item.load(.dataValue) ?? Data()
                        // SHA-256 of the picture bytes as lowercase hex, so two readers can be compared without dumping the picture.
                        let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                        // Describe it as: type (for example a JPEG type string, or ? when unknown), size in bytes and the hash, tab separated.
                        picture = "\(item.dataType ?? "?")\t\(data.count)\t\(digest)"
                    }
                }
                // Print one tab-separated line: locale, chapter start in seconds, title, and (with --artwork) the picture description.
                print("\(locale.identifier)\t\(group.timeRange.start.seconds)\t\(title)" + (artwork ? "\t\(picture)" : ""))
            }
        }
    // Any error: print it to standard error and remember that the run failed.
    } catch {
        // Write the error text and a newline to standard error.
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        // Record the failure.
        failed = true
    }
    // Let the waiting main thread continue (reached on success and after a caught error).
    done.signal()
}
// Block until the Task has signalled, so the program does not exit early.
done.wait()
// Exit status 1 after any error, otherwise 0.
exit(failed ? 1 : 0)
