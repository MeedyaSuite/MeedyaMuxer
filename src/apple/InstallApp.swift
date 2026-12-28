// Publish a staged, signed application bundle using macOS file replacement.
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: BuildApp.command copies this file to main.swift (a Swift program's entry file must have that name), compiles it
// together with src/apple/AppIdentity.swift, and runs it as the last build step:  install-app <staged .app> <destination .app> <replace|new>.
// It is a small stand-alone program, not part of the app. It refuses to touch anything that is not MeedyaMuxer, refuses a copy
// that is running, and then puts the new bundle in place with one atomic file-system call, so the destination is never
// seen half-written. Exit status 0 means installed; 1 means a refusal or failure, with the reason on standard error.
// Limits: the three command-line arguments are read without a count check (BuildApp.command always supplies them).

// AppKit: NSRunningApplication, used to see whether the destination copy is running.
import AppKit
// Darwin: the C library, for renamex_np, RENAME_EXCL, RENAME_SWAP, strerror and errno.
import Darwin

// Argument 1: the freshly built, signed app bundle (in a staging folder).
let source = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
// Argument 2: where the app should end up (for example in the Applications folder).
let destination = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
// Argument 3: the word replace means swap over an existing copy; anything else means install only if nothing is there.
let replace = CommandLine.arguments[3] == "replace"

/// Report why signed app publication could not continue and exit unsuccessfully.
func fail(_ message: String) -> Never {
    // Write the message and a newline to standard error, where BuildApp.command shows it.
    FileHandle.standardError.write(Data((message + "\n").utf8))
    // Exit status 1 makes the build script stop.
    exit(1)
}

// The staged app must carry the current MeedyaMuxer bundle identifier, so the wrong folder can never be installed by mistake.
guard Bundle(url: source)?.bundleIdentifier == AppIdentity.bundleID else {
    // Stop with a message when it does not.
    fail("The new app has an unexpected bundle identifier.")
}

// By default fail if the destination already exists (RENAME_EXCL), so a new install never overwrites anything.
var flags = UInt32(RENAME_EXCL)
// In replace mode with something already at the destination, check it is really an earlier MeedyaMuxer first.
if replace && FileManager.default.fileExists(atPath: destination.path) {
    // Read whether the destination is a folder and not a symbolic link (a link could point anywhere); try? turns an error into nil.
    guard let values = try? destination.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey]),
          // It must be a real folder (a bundle is a folder) and not a symbolic link, so nothing outside is ever swapped.
          values.isDirectory == true, values.isSymbolicLink == false,
          // It must open as a bundle (an app package) ...
          let existing = Bundle(url: destination),
          // ... with a bundle identifier ...
          let identifier = existing.bundleIdentifier,
          // ... that is this app's current identifier or one of its earlier ones ...
          ([AppIdentity.bundleID] + AppIdentity.previousBundleIDs).contains(identifier),
          // ... and whose program file has one of the two names the app has used.
          let executable = existing.executableURL?.lastPathComponent,
          // MeedyaRemuxHelper is the older program name; anything else means the folder is not ours, so it is never replaced.
          ["MeedyaMuxer", "MeedyaRemuxHelper"].contains(executable) else {
        // Refuse: replacing something that is not an earlier MeedyaMuxer could destroy another app or file.
        fail("The build destination is occupied by something other than MeedyaMuxer.")
    }

    // The destination's real location, with any links in its path resolved, for comparing with running programs.
    let path = destination.resolvingSymlinksInPath().path
    // Ask macOS for running programs with the same identifier; refuse if any of them is the copy about to be replaced.
    if NSRunningApplication.runningApplications(withBundleIdentifier: identifier)
        // True when any running copy lives at exactly this location.
        .contains(where: { $0.bundleURL?.resolvingSymlinksInPath().path == path }) {
        // Refuse: swapping the files under a running app would confuse it, so the person must quit it first.
        fail("Quit MeedyaMuxer before rebuilding this copy.")
    }
    // Swap the two folders atomically (RENAME_SWAP); the old copy ends up at the staged path for the build script to delete.
    flags = UInt32(RENAME_SWAP)
}

// Section: do the move. Both paths must be on the same volume, and the call is one step: no half-copied app is ever visible.
// Swap complete bundles on the same filesystem. The build script cleans up
// the old bundle at the temporary path once the swap succeeds.
// renamex_np returns 0 on success; on failure report the system's own error text (strerror of errno).
guard renamex_np(source.path, destination.path, flags) == 0 else {
    // Refuse with the operating system's own explanation (for example a different volume or no permission).
    fail("Could not install the built app: \(String(cString: strerror(errno)))")
}
