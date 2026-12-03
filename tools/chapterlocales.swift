// Lists every chapter language Apple's reader finds in a file, with each language's chapter names (read only).
// Copyright © 2026 MWBM Partners. All rights reserved.
// Usage: chapterlocales FILE    Prints one line per chapter: LOCALE, start seconds, name, separated by tabs.
import AVFoundation
import Foundation

let url = URL(fileURLWithPath: CommandLine.arguments[1])
let asset = AVURLAsset(url: url)
let done = DispatchSemaphore(value: 0)
var failed = false
Task {
    do {
        for locale in try await asset.load(.availableChapterLocales) {
            let groups = try await asset.loadChapterMetadataGroups(withTitleLocale: locale, containingItemsWithCommonKeys: [])
            for group in groups {
                let title = try await group.items.first?.load(.stringValue) ?? ""
                print("\(locale.identifier)\t\(group.timeRange.start.seconds)\t\(title)")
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
