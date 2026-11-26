// Move the confirmed source to the system Trash and return the resulting Trash path.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

// Require one source path. The caller interprets exit 2 as incorrect usage.
guard CommandLine.arguments.count == 2 else {
    exit(2)
}
do {
    // Capture the actual system Trash path because it can differ from the source filename.
    var trashed: NSURL?
    try FileManager.default.trashItem(
        at: URL(fileURLWithPath: CommandLine.arguments[1]),
        resultingItemURL: &trashed
    )
    // Publish nothing when Foundation cannot identify the moved item.
    guard let path = trashed?.path else {
        throw CocoaError(.fileNoSuchFile)
    }
    // The worker uses this path to locate the old file if replacement fails.
    print(path)
} catch {
    // Keep errors on stderr so stdout contains only the moved path.
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}
