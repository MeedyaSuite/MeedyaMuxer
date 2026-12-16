// Move the confirmed source to the system Trash and return the resulting Trash path.
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: BuildApp.command compiles this into a separate helper, TrashOriginal, in Contents/MacOS of the app (and signs
// it). The Python worker (src/engine/remux_helper.py, the function that moves one file to the Trash) runs it with the file's path
// when the person has chosen to replace the original, and reads the Trash path from standard output so it can put the file
// back if replacing fails. Using Foundation's trashItem gives the same result as Finder's "Move to Trash" (Put Back works).
// Exit status: 0 moved (the new Trash path is printed); 1 failure (reason on standard error); 2 wrong number of arguments.
// FileManager: https://developer.apple.com/documentation/foundation/filemanager

// Foundation: FileManager.trashItem, URL, CocoaError, FileHandle.
import Foundation

// Require one source path. The caller interprets exit 2 as incorrect usage.
// Exactly one argument is expected.
guard CommandLine.arguments.count == 2 else {
    // Exit 2 without a message; the worker treats it as a usage mistake.
    exit(2)
}
// Do the move in a do-block so any thrown error reaches the catch below.
do {
    // Capture the actual system Trash path because it can differ from the source filename.
    var trashed: NSURL?
    // Move the file to the user's Trash; the system chooses the final name (it may differ from the original if one already exists there) and returns it through `trashed`.
    try FileManager.default.trashItem(
        at: URL(fileURLWithPath: CommandLine.arguments[1]),
        resultingItemURL: &trashed
    )
    // Publish nothing when Foundation cannot identify the moved item.
    // Without a path there is nothing to report, so treat it as a failure.
    guard let path = trashed?.path else {
        // Throw a 'no such file' error for the catch block to print.
        throw CocoaError(.fileNoSuchFile)
    }
    // The worker uses this path to locate the old file if replacement fails.
    // Print the path to standard output (only this line goes there).
    print(path)
// The catch clause receives whichever error trashItem or the guard above threw.
} catch {
    // Any error: print it in words.
    // Keep errors on stderr so stdout contains only the moved path.
    // Write the message to standard error.
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    // Exit 1: failure.
    exit(1)
}
