// Publish a staged, signed application bundle using macOS file replacement.
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import Darwin

let source = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let destination = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let replace = CommandLine.arguments[3] == "replace"

/// Report why signed app publication could not continue and exit unsuccessfully.
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

guard Bundle(url: source)?.bundleIdentifier == AppIdentity.bundleID else {
    fail("The new app has an unexpected bundle identifier.")
}

var flags = UInt32(RENAME_EXCL)
if replace && FileManager.default.fileExists(atPath: destination.path) {
    guard let values = try? destination.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey]),
          values.isDirectory == true, values.isSymbolicLink == false,
          let existing = Bundle(url: destination),
          let identifier = existing.bundleIdentifier,
          ([AppIdentity.bundleID] + AppIdentity.previousBundleIDs).contains(identifier),
          let executable = existing.executableURL?.lastPathComponent,
          ["MeedyaMuxer", "MeedyaRemuxHelper"].contains(executable) else {
        fail("The build destination is occupied by something other than MeedyaMuxer.")
    }

    let path = destination.resolvingSymlinksInPath().path
    if NSRunningApplication.runningApplications(withBundleIdentifier: identifier)
        .contains(where: { $0.bundleURL?.resolvingSymlinksInPath().path == path }) {
        fail("Quit MeedyaMuxer before rebuilding this copy.")
    }
    flags = UInt32(RENAME_SWAP)
}

// Swap complete bundles on the same filesystem. The build script cleans up
// the old bundle at the temporary path once the swap succeeds.
guard renamex_np(source.path, destination.path, flags) == 0 else {
    fail("Could not install the built app: \(String(cString: strerror(errno)))")
}
