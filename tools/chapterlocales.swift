// Lists every chapter language Apple's reader finds in a file, with each language's chapter names (read only).
// Copyright © 2026 MWBM Partners. All rights reserved.
// Usage: chapterlocales FILE            Prints one line per chapter: LOCALE, start seconds, name, separated by tabs.
//        chapterlocales --artwork FILE  Adds the chapter picture Apple returns: TYPE, size in bytes and SHA-256 (or "none").
import AVFoundation
import CryptoKit
import Foundation

let arguments = CommandLine.arguments
let artwork = arguments.count > 2 && arguments[1] == "--artwork"
let url = URL(fileURLWithPath: arguments[artwork ? 2 : 1])
let asset = AVURLAsset(url: url)
let done = DispatchSemaphore(value: 0)
var failed = false
Task {
    do {
        for locale in try await asset.load(.availableChapterLocales) {
            let keys: [AVMetadataKey] = artwork ? [.commonKeyArtwork] : []
            let groups = try await asset.loadChapterMetadataGroups(withTitleLocale: locale, containingItemsWithCommonKeys: keys)
            for group in groups {
                var title = ""
                var matched = false
                var picture = "none"
                for item in group.items {
                    // A group for a bare language (en) holds the title of every track of that language (en, en-US):
                    // the title is the one whose own locale is the one asked for, else the first one found.
                    if item.commonKey == .commonKeyTitle || (item.commonKey == nil && title.isEmpty) {
                        let text = try await item.load(.stringValue) ?? ""
                        if item.locale?.identifier == locale.identifier { title = text; matched = true }
                        else if !matched && title.isEmpty { title = text }
                    }
                    if artwork && item.commonKey == .commonKeyArtwork {
                        let data = try await item.load(.dataValue) ?? Data()
                        let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                        picture = "\(item.dataType ?? "?")\t\(data.count)\t\(digest)"
                    }
                }
                print("\(locale.identifier)\t\(group.timeRange.start.seconds)\t\(title)" + (artwork ? "\t\(picture)" : ""))
            }
        }
    } catch {
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        failed = true
    }
    done.signal()
}
done.wait()
exit(failed ? 1 : 0)
