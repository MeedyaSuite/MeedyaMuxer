// Runs the install-folder rules, the move and the order of the questions on a made-up Applications folder.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/AppIdentity.swift, src/apple/SettingsStore.swift, src/apple/InstallPlace.swift and tests/memory_settings.swift by
// tests/test_install_place.py. Arguments: the test's scratch folder, and the mode. Everything happens inside a folder
// made there; the program refuses to start if that folder would be anywhere else, and every rename and trash the move
// asks for is checked to stay inside it. The real Applications folder, the real Trash and real settings are never used.

// How it fits the project: the app offers to move itself into /Applications/MeedyaSuite (InstallPlace in
// src/apple/InstallPlace.swift). Getting that wrong could delete or damage a person's app, so this program drives the real
// logic against a made-up Applications folder, Trash and Temporary folder, injects faults (copy fails, rename refused,
// disk full style errors) through a fake InstallSystem, and checks that after every failure the files are exactly as
// they were. It prints "FAIL ..." for each failed expectation and ends with a PASSED or FAILED style line by mode.
// Import AppKit for the app types that InstallPlace touches (NSWorkspace and friends).
import AppKit  // NSWorkspace and the other app types come from here
// Import Darwin for the raw system calls used here: lstat, stat, renamex_np, getxattr, setxattr.
import Darwin

// @main marks the struct's static main() as the program entry point.
@main
/// The check program; every function is static because there is no state besides the counters below.
struct InstallPlaceCheck {
    // Set to true by the first failed expectation; decides the exit status.
    static var failed = false
    // The scratch folder given on the command line; everything is built inside it.
    static var scratch = ""
    // Counter that gives every made-up world its own numbered folder.
    static var number = 0

    /// Record one expectation: ok = the condition, what = the message shown if it is false.
    static func expect(_ ok: Bool, _ what: String) {
        // On failure remember it and print a FAIL line the Python test looks for.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// True when a path is inside the scratch folder: standardizedFileURL resolves ".." and symlinks-by-name so tricks cannot escape; the "/" avoids matching a sibling folder with the same prefix.
    static func inside(_ path: String) -> Bool { URL(fileURLWithPath: path).standardizedFileURL.path.hasPrefix(scratch + "/") }

    /// Safety gate: stop the whole program (exit 2) if any path the checks are about to touch is outside the scratch folder, so a bug can never touch the real Applications folder or Trash.
    static func demand(_ path: String) {
        // guard-else: if the path is not inside, print why and exit with status 2.
        guard inside(path) else { print("FAIL refused: \(path) is outside the scratch folder"); exit(2) }
    }

    // MARK section: the helpers that build a made-up world.
    // MARK: A made-up world

    /// A made-up machine: one root folder holding its own Applications, Trash and so on.
    struct World {
        // The world's root folder inside the scratch folder.
        let root: URL
        // The made-up Applications folder.
        var applications: URL { root.appendingPathComponent("Applications", isDirectory: true) }
        // The made-up Trash folder.
        var trash: URL { root.appendingPathComponent("Trash", isDirectory: true) }
        // The shared MeedyaSuite folder inside Applications, as InstallPlace computes it.
        var suite: URL { InstallPlace.folder(in: applications) }
        // Where InstallPlace wants the app to end up.
        var target: URL { InstallPlace.target(in: applications) }
    }

    /// Create a new numbered world and make its Applications and Trash folders.
    static func world() -> World {
        // Next world number.
        number += 1
        // Build the World value for folder world<number> inside the scratch folder.
        let made = World(root: URL(fileURLWithPath: scratch).appendingPathComponent("world\(number)", isDirectory: true))
        // Check the path is allowed before creating anything.
        demand(made.applications.path)
        // Create the Applications folder.
        mkdirs(made.applications)
        // Create the Trash folder.
        mkdirs(made.trash)
        // Return the world.
        return made
    }

    /// Make a folder and any missing parents, after the safety gate.
    static func mkdirs(_ url: URL) {
        // Safety gate.
        demand(url.path)
        // Create the folder; withIntermediateDirectories also creates parents and tolerates an existing folder; try! crashes on failure, acceptable in a check tool.
        try! FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    }

    /// Write a small text file, after the safety gate.
    static func write(_ text: String, _ url: URL) {
        // Safety gate.
        demand(url.path)
        // Encode the text as UTF-8 bytes and write them to the URL.
        try! Data(text.utf8).write(to: url)
    }

    // The result may be ignored (no compiler warning) because callers often only want the side effect.
    @discardableResult
    /// Make a fake app bundle at a URL: bundle identifier, version, build number and a "mark" text that identifies which copy is which.
    static func app(_ url: URL, identifier: String = AppIdentity.bundleID, version: String = "0.22.0", build: String = "70",
                    mark: String = "new") -> URL {
        // Create the Contents folder (the Info.plist and payload go there).
        mkdirs(url.appendingPathComponent("Contents", isDirectory: true))
        // The three Info.plist keys the install rules read: identifier, short version string, build number.
        let list: [String: Any] = ["CFBundleIdentifier": identifier, "CFBundleShortVersionString": version, "CFBundleVersion": build]
        // Serialise to an XML property list.
        try! PropertyListSerialization.data(fromPropertyList: list, format: .xml, options: 0)
            // Write it to Contents/Info.plist.
            .write(to: url.appendingPathComponent("Contents/Info.plist"))
        // Write the mark into Contents/payload so tests can tell original from copy.
        write(mark, url.appendingPathComponent("Contents/payload"))
        // The sealed bundle's resource list, which the install check compares as the notarisation ticket: every fake app
        // holds the same bytes, so a faithful copy matches and only a test that changes it makes the ticket differ.
        write("sealed resources", url.appendingPathComponent("Contents/CodeResources"))
        // Return the bundle's URL for chaining.
        return url
    }

    /// Read the mark back from a bundle's payload file; an empty string if unreadable (try? gives nil on error).
    static func mark(_ url: URL) -> String { (try? String(contentsOf: url.appendingPathComponent("Contents/payload"))) ?? "" }
    /// Does anything exist at the path, including a broken symlink? lstat does not follow links, unlike FileManager.fileExists.
    static func exists(_ url: URL) -> Bool { var found = stat(); return lstat(url.path, &found) == 0 }
    /// The permission bits (low 12 bits of st_mode) of a path, or 0 if it does not exist.
    static func mode(_ url: URL) -> mode_t { var found = stat(); return lstat(url.path, &found) == 0 ? found.st_mode & 0o7777 : 0 }

    /// Everything under a folder: kind, permissions and bytes, so that "nothing changed" can be said exactly.
    /// Record every item under a folder as a string (file kind and permissions, plus content for files and target for links), so two snapshots can be compared to prove nothing changed.
    static func snapshot(_ root: URL) -> [String: String] {
        // The result, name -> description.
        var seen: [String: String] = [:]
        // enumerator(atPath:) walks the tree; "for case let name as String" keeps only String entries (the enumerator is untyped).
        for case let name as String in FileManager.default.enumerator(atPath: root.path)! {
            // Full path of the entry.
            let path = root.path + "/" + name
            // An empty stat buffer for lstat to fill.
            var found = stat()
            // Fill it without following symlinks (so a link is recorded as a link).
            lstat(path, &found)
            // Start the description with the raw mode, which holds file type and permission bits.
            var what = "\(found.st_mode)"
            // For regular files append the file's bytes in base64, so a one-byte change is noticed.
            if found.st_mode & S_IFMT == S_IFREG { what += " " + (try! Data(contentsOf: URL(fileURLWithPath: path))).base64EncodedString() }
            // For symbolic links append where they point.
            if found.st_mode & S_IFMT == S_IFLNK { what += " -> " + (try! FileManager.default.destinationOfSymbolicLink(atPath: path)) }
            // Store it under the relative name.
            seen[name] = what
        }
        // Hand back the snapshot.
        return seen
    }

    /// A test double: carries the fault switches and hands InstallPlace a fake "system" (rename, trash, copy...) that works inside the made-up world.
    final class Fake {
        // The world it acts in.
        let world: World
        // If non-zero, the next rename returns this error number instead of renaming (simulates EEXIST, EXDEV, EACCES).
        var renameError: Int32 = 0
        // A hook run just before a rename, so a test can change the world at the exact moment (a race).
        var beforeRename: (() -> Void)?
        // When true, moving to the Trash fails.
        var trashFails = false
        // Paths the fake reports as "app is running".
        var running: Set<String> = []
        // The flags passed to every rename, so tests can check that an atomic no-replace flag was used.
        var renames: [UInt32] = []
        // For installs: what the checks and the copy do.
        // Whether a given app counts as correctly code-signed; default no.
        var signed: (URL) -> Bool = { _ in false }
        // Pretend the source is on a read-only volume such as a disk image.
        var readOnly = false
        // Make the copy step throw after copying.
        var copyFails = false
        // A hook run after a copy completes, so a test can change the copy (for example to another build).
        var afterCopy: ((URL) -> Void)?
        // Make releasing the quarantine flag fail.
        var releaseFails = false
        // The temporary staging folders handed out, so tests can verify they were cleaned up.
        var stages: [URL] = []

        // Store the world.
        /// Keeps the World this fake system works on.
        init(_ world: World) { self.world = world }

        // The InstallSystem value: a set of closures InstallPlace calls instead of the real system.
        /// The InstallSystem value: closures that InstallPlace calls instead of the real operating system.
        var system: InstallSystem {
            // Build the InstallSystem from closures.
            InstallSystem(
                // rename: from path, to path, flags; returns 0 or an errno value.
                rename: { from, to, flags in
                    // Safety gate for both paths.
                    demand(from); demand(to)
                    // Record the flags used.
                    self.renames.append(flags)
                    // Run the one-time hook, if set.
                    self.beforeRename?()
                    // Clear it so it only fires once.
                    self.beforeRename = nil
                    // Injected failure takes priority.
                    if self.renameError != 0 { return self.renameError }
                    // Otherwise do the real rename with renamex_np (macOS rename with flags such as RENAME_EXCL); return 0 or errno.
                    return renamex_np(from, to, flags) == 0 ? 0 : errno
                },
                // trash: move an item to the world's Trash folder instead of the real Trash.
                trash: { url in
                    // Safety gate.
                    demand(url.path)
                    // Injected failure.
                    if self.trashFails { throw CocoaError(.fileWriteNoPermission) }
                    // Start with the item's own name in the made-up Trash.
                    var place = self.world.trash.appendingPathComponent(url.lastPathComponent)
                    // If that name is taken, add ".again" until free (the real Trash also renames).
                    while exists(place) { place = place.appendingPathExtension("again") }
                    // Move without replacing (RENAME_EXCL); any failure becomes a thrown error.
                    guard renamex_np(url.path, place.path, UInt32(RENAME_EXCL)) == 0 else { throw CocoaError(.fileWriteUnknown) }
                },
                // isRunning: reports whether the app at a path is in the fake running set.
                isRunning: { self.running.contains($0.standardizedFileURL.path) },
                // signed: calls the test's current signature rule.
                signed: { self.signed($0) },
                // readOnly: returns the test's read-only switch.
                readOnly: { _ in self.readOnly },
                // copy: really copies, then lets faults happen.
                copy: { from, to in
                    // Safety gate for both ends.
                    demand(from.path); demand(to.path)
                    // Do the real copy with the app's own ditto helper (Apple's tool for copying bundles with metadata).
                    try InstallPlace.ditto(from, to)
                    // Injected failure after the copy exists.
                    if self.copyFails { throw CocoaError(.fileReadUnknown) }
                    // Optional hook that may alter the finished copy.
                    self.afterCopy?(to)
                },
                // stageFolder: hands out a fresh temporary folder inside the world.
                stageFolder: { _ in
                    // Folder named by how many have been handed out.
                    let folder = self.world.root.appendingPathComponent("Temporary/\(self.stages.count)", isDirectory: true)
                    // Create it.
                    mkdirs(folder)
                    // Remember it so cleanup can be verified.
                    self.stages.append(folder)
                    // Return it.
                    return folder
                },
                // releaseQuarantine: clears the download quarantine flag, with a switch to fail.
                releaseQuarantine: { url in
                    // Safety gate.
                    demand(url.path)
                    // Injected failure.
                    if self.releaseFails { throw CocoaError(.fileWriteNoPermission) }
                    // Otherwise run the app's real release code.
                    try InstallPlace.releaseFromQuarantine(url)
                })
        }
    }

    // A shared-folder app belonging to another product (MeedyaDL), built so a test can prove the installer never touches it. Returns its snapshot.
    /// The same suite app in the shared folder, checked to be untouched.
    static func sibling(_ world: World) -> [String: String] {
        // Make the other app with its own identifier and a mark that says it is not ours.
        app(world.suite.appendingPathComponent("MeedyaDL.app"), identifier: "com.MeedyaSuite.MeedyaDL", mark: "someone else")
        // Return its full snapshot for later comparison.
        return snapshot(world.suite.appendingPathComponent("MeedyaDL.app"))
    }

    // MARK section: when the install offer is shown.
    // MARK: When it is offered

    /// Checks the rules for offering to move the app.
    static func offering() {
        // A fresh world.
        let w = world()
        // A copy of this app directly in Applications.
        let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
        // It must be offered when the person has not declined.
        expect(InstallPlace.offer(bundle: here, applications: w.applications, declined: false), "offered directly in Applications")
        // It must not be offered after "Don't ask again".
        expect(!InstallPlace.offer(bundle: here, applications: w.applications, declined: true), "not after Don't ask again")
        // But Settings may still offer it manually (canOffer ignores the decline).
        expect(InstallPlace.canOffer(bundle: here, applications: w.applications), "Settings may still offer it")
        // For every earlier bundle identifier the app has had...
        for identifier in AppIdentity.previousBundleIDs {
            // ...make an old-name copy with that identifier...
            let old = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: identifier)
            // ...Settings must still offer it, so renamed apps can be moved.
            expect(InstallPlace.canOffer(bundle: old, applications: w.applications), "offered for an old-name copy (\(identifier))")
        }
        /// Local helper: assert an app at a location is NOT offered, with a reason for the message.
        func refused(_ url: URL, _ applications: URL, _ what: String) {
            // canOffer must be false.
            expect(!InstallPlace.canOffer(bundle: url, applications: applications), "not offered \(what)")
        }
        // Already in the MeedyaSuite folder: nothing to do.
        refused(app(w.suite.appendingPathComponent("MeedyaMuxer.app")), w.applications, "from MeedyaSuite")
        // In another Applications subfolder: not offered.
        refused(app(w.applications.appendingPathComponent("Utilities/MeedyaMuxer.app")), w.applications, "from another subfolder")
        // In a per-user Applications folder: not offered.
        refused(app(w.root.appendingPathComponent("Home/Applications/MeedyaMuxer.app")), w.applications, "from ~/Applications")
        // In an App Translocation path (macOS runs quarantined apps from a random read-only copy): not offered.
        refused(app(w.root.appendingPathComponent("AppTranslocation/ABC/d/MeedyaMuxer.app")), w.applications, "from a translocated path")
        // A folder whose own path says AppTranslocation.
        let moved = w.root.appendingPathComponent("AppTranslocation/ABC")
        // Not offered when that folder is passed as the Applications folder.
        refused(app(moved.appendingPathComponent("MeedyaMuxer.app")), moved, "when the path says AppTranslocation")
        // On a mounted disk image (/Volumes/...): not offered (the offer to copy comes from elsewhere).
        refused(URL(fileURLWithPath: "/Volumes/MeedyaMuxer/MeedyaMuxer.app"), URL(fileURLWithPath: "/Volumes/MeedyaMuxer"),
                "from a disk image")
        // Another product's app (different identifier): not offered.
        refused(app(w.applications.appendingPathComponent("Other.app"), identifier: "com.example.other"), w.applications, "for another app")
        // A symbolic link inside Applications...
        let link = w.applications.appendingPathComponent("Linked.app")
        // ...pointing at the real copy.
        try! FileManager.default.createSymbolicLink(at: link, withDestinationURL: here)
        // A link is never offered, so nothing is moved through it.
        refused(link, w.applications, "for a link")
    }

    // MARK section: installing from elsewhere (decision D-145).
    // MARK: Installing from elsewhere (D-145)

    // The extended attribute macOS adds to downloaded files.
    static let quarantine = "com.apple.quarantine"

    /// Is the quarantine attribute present on a path? getxattr with XATTR_NOFOLLOW does not follow symlinks; a result of 0 or more means present.
    static func quarantined(_ url: URL) -> Bool { getxattr(url.path, quarantine, nil, 0, 0, XATTR_NOFOLLOW) >= 0 }

    /// Put the quarantine attribute on a path, as a download would.
    static func mark(quarantine url: URL) {
        // Safety gate.
        demand(url.path)
        // A typical quarantine value (flags;time;agent;id).
        let value = "0083;00000000;;"
        // setxattr needs a C string; withCString provides one for the closure; the result is deliberately ignored.
        _ = value.withCString { setxattr(url.path, quarantine, $0, strlen($0), 0, XATTR_NOFOLLOW) }
    }

    // Build the common "downloaded app on a disk image" situation: returns the world, the fake and the quarantined source.
    /// A world with the app on a stand-in disk image, quarantined as a download is.
    static func downloaded() -> (World, Fake, URL) {
        // New world and fake.
        let w = world(), fake = Fake(w)
        // The source volume is read-only.
        fake.readOnly = true
        // Every app counts as signed.
        fake.signed = { _ in true }
        // An app inside a made-up Volumes folder, like a disk image.
        let here = app(w.root.appendingPathComponent("Volumes/MeedyaMuxer 1/MeedyaMuxer.app"))
        // Quarantine the app folder.
        mark(quarantine: here)
        // And a file inside it (a download quarantines files individually).
        mark(quarantine: here.appendingPathComponent("Contents/payload"))
        // Return all three.
        return (w, fake, here)
    }

    /// True when every temporary folder the fake handed out has been removed.
    static func nothingLeft(_ fake: Fake) -> Bool { fake.stages.allSatisfy { !exists($0) } }

    /// The installing scenarios.
    static func installing() {
        // First scenario block: where an app is judged to be (place classification).
        do {
            // World and fake.
            let w = world(), fake = Fake(w)
            // Every app counts as signed.
            fake.signed = { _ in true }
            /// Local helper: ask InstallPlace what to do with an app at a URL.
            func place(_ url: URL) -> InstallPlace.Where {
                // Call the real classifier with the fake system.
                InstallPlace.place(of: url, applications: w.applications, system: fake.system)
            }
            // Inside the MeedyaSuite folder it is already in place.
            expect(place(app(w.suite.appendingPathComponent("MeedyaMuxer.app"))) == .suite, "in MeedyaSuite")
            // Directly in Applications it is in place too.
            expect(place(app(w.applications.appendingPathComponent("MeedyaMuxer.app"))) == .applications, "in Applications")
            // From a downloads folder, the user Applications, or an Applications subfolder...
            for folder in ["Home/Downloads", "Home/Applications", "Applications/Utilities"] {
                // ...the answer is "move from there".
                expect(place(app(w.root.appendingPathComponent("\(folder)/MeedyaMuxer.app"))) == .moveFrom, "moved from \(folder)")
            }
            // A build inside a source checkout (release folder)...
            let source = app(w.root.appendingPathComponent("Repository/build/release/MeedyaMuxer.app"))
            // ...whose parent holds a .git folder.
            mkdirs(w.root.appendingPathComponent("Repository/.git"))
            // Must be classified as development and never offered to install.
            expect(place(source) == .development, "a build in a checkout is never offered")
            // Now pretend the volume is read-only.
            fake.readOnly = true
            // An app on a read-only volume is copied rather than moved.
            expect(place(app(w.root.appendingPathComponent("Image/MeedyaMuxer.app"))) == .copyFrom, "copied from read only")
            // Now pretend signatures fail.
            fake.signed = { _ in false }
            // An unsigned app is not offered (treated as development).
            expect(place(app(w.root.appendingPathComponent("Image2/MeedyaMuxer.app"))) == .development, "unsigned is not offered")
        }
        // Second scenario block: a normal install from a disk image.
        do {
            // A world with a quarantined source on a pretend disk image.
            let (w, fake, here) = downloaded()
            // Add a sibling suite app and note its state.
            let other = sibling(w)
            // Snapshot of the source before the install.
            let before = snapshot(here)
            // Run the real install.
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // It must report that the app was moved/copied into place.
            expect(got == .moved, "installed: \(got)")
            // The installed copy must equal the source exactly, and the source must remain.
            expect(snapshot(w.target) == before && snapshot(here) == before, "a complete copy; the source stays")
            // The installed folder's own quarantine flag is released so Gatekeeper does not re-check it.
            expect(!quarantined(w.target), "the copy's folder is released")
            // Files inside keep their flag (Gatekeeper still checks them).
            expect(quarantined(w.target.appendingPathComponent("Contents/payload")), "the files inside keep their quarantine")
            // The source keeps its quarantine.
            expect(quarantined(here), "the source keeps its quarantine")
            // Exactly one rename with the no-replace flag happened and no temporary folder is left.
            expect(fake.renames == [UInt32(RENAME_EXCL)] && nothingLeft(fake), "one rename, nothing left: \(fake.renames)")
            // The other suite app was untouched.
            expect(snapshot(w.suite.appendingPathComponent("MeedyaDL.app")) == other, "the other suite app is untouched")
        }
        // Third scenario block: permissions of the new suite folder.
        do {
            // World with quarantined source.
            let (w, fake, here) = downloaded()
            // Install.
            _ = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // The new folder must be mode 0775 (owner and group can write, as the suite shares it).
            expect(mode(w.suite) == 0o775, "the new folder is 0775")
        }
        // Table of fault injections: a label and a function that sabotages the fake.
        let broken: [(String, (Fake) -> Void)] = [
            // Copy throws.
            ("the copy fails", { $0.copyFails = true }),
            // The signature check fails only for files in the temporary folder, so the verification of the copy fails.
            ("the signature of the copy fails", { fake in fake.signed = { !$0.path.contains("/Temporary/") } }),
            // The copy turns out to be another build (999) than the source.
            ("the copy is another build", { fake in fake.afterCopy = { app($0, build: "999") } }),
            // The copy's resource list holds other bytes than the running app's, so the notarisation ticket differs.
            ("the copy's ticket differs", { fake in fake.afterCopy = { write("other resources", $0.appendingPathComponent("Contents/CodeResources")) } }),
            // The copy has no resource list at all while the source has one: one side unreadable is not a match either.
            ("the copy's ticket is missing", { fake in fake.afterCopy = { try? FileManager.default.removeItem(at: $0.appendingPathComponent("Contents/CodeResources")) } }),
            // Releasing the quarantine flag fails.
            ("the release fails", { $0.releaseFails = true }),
            // Something already exists at the destination (EEXIST).
            ("something appeared", { $0.renameError = EEXIST }),
            // Source and destination are on different volumes (EXDEV).
            ("another disk", { $0.renameError = EXDEV }),
            // No permission (EACCES).
            ("no permission", { $0.renameError = EACCES }),
        ]
        // For each fault...
        for (what, spoil) in broken {
            // ...a fresh world...
            let (w, fake, here) = downloaded()
            // ...with a sibling app...
            _ = sibling(w)
            // ...snapshot of everything in Applications beforehand...
            let before = snapshot(w.applications)
            // ...apply the fault...
            spoil(fake)
            // ...and run the install.
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // Expected: it fails with a reason.
            if case .failed(let reason) = got {
                // If the copy is incomplete the reason must carry the advice text pointing at the usual way to install.
                if case .copyIncomplete = reason { expect(reason.message.contains(InstallPlace.usualWay), "\(what): advice") }
            } else {
                // If it did not fail at all, that is a failure of the test.
                expect(false, "\(what): \(got)")
            }
            // After every fault the whole Applications folder must be exactly as before and no temporary folder may remain.
            expect(snapshot(w.applications) == before && nothingLeft(fake), "\(what): something changed or was left")
        }
        // Both resource lists unreadable: two missing files must not count as "the same ticket" (nil == nil).
        do {
            // A world with a quarantined source.
            let (w, fake, here) = downloaded()
            // Take the resource list away from the source; the copy is made from it, so the copy has none either.
            try? FileManager.default.removeItem(at: here.appendingPathComponent("Contents/CodeResources"))
            // Install.
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // It must fail, not pass.
            if case .failed = got {} else { expect(false, "both tickets missing must fail: \(got)") }
        }
        // Fourth block: replacing an older copy.
        do {
            // An older copy is replaced only by choice, and goes to the Trash.
            // World with a quarantined source.
            let (w, fake, here) = downloaded()
            // The suite folder exists already.
            mkdirs(w.suite)
            // An older installed copy (0.21.0 build 69) marked "old".
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            // A first install with no choice made must stop and ask (needsChoice) and tell us which copy is there.
            guard case .needsChoice(let there) = InstallPlace.install(bundle: here, applications: w.applications,
                                                                      replacing: nil, system: fake.system) else {
                // If it did not ask, fail the test and leave this function (the guard needs an exit).
                expect(false, "an older copy needs a choice"); return
            }
            // Install again, this time choosing to replace that copy.
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: there, system: fake.system)
            // It must report replaced, and the target must now hold the new app.
            expect(got == .replaced(leftAt: nil) && mark(w.target) == "new", "replaced: \(got)")
            // The old copy must be in the Trash and nothing may be left in temporary folders.
            expect(mark(w.trash.appendingPathComponent("MeedyaMuxer.app")) == "old" && nothingLeft(fake), "old in the Trash")
        }
        // Fifth block: a newer installed copy must never be replaced.
        do {
            // World with quarantined source.
            let (w, fake, here) = downloaded()
            // Suite folder.
            mkdirs(w.suite)
            // An installed copy that is newer than the source (0.30.0 build 99).
            app(w.target, version: "0.30.0", build: "99", mark: "newer")
            // Try to replace it, passing the copy as the one chosen.
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: InstallPlace.read(w.target),
                                           system: fake.system)
            // It must report "newer"; otherwise a test failure.
            if case .newer = got {} else { expect(false, "never replace a newer copy: \(got)") }
            // The newer copy is still there.
            expect(mark(w.target) == "newer", "the newer copy stays")
        }
        // Sixth block: clean-up after a failure must remove only the copy this run made.
        do {
            // Clean-up removes only the very copy this run made.
            // World with quarantined source.
            let (w, fake, here) = downloaded()
            // Make the final rename fail with a permission error.
            fake.renameError = EACCES
            // Will hold the stranger's app created in the hook.
            var swapped: URL?
            // Just before the rename, swap the staged app for something else.
            fake.beforeRename = {
                // Where the install staged its copy.
                let staged = fake.stages[0].appendingPathComponent("MeedyaMuxer.app")
                // Move the real staged copy aside (no-replace rename).
                _ = renamex_np(staged.path, fake.stages[0].appendingPathComponent("aside.app").path, UInt32(RENAME_EXCL))
                // Put another app with a different mark at the staged path, as if somebody else had written there.
                swapped = app(staged, mark: "someone else's")
            }
            // Run the install; it fails at the rename and cleans up.
            _ = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // The stranger's app must still be there: clean-up may not delete things it did not create.
            expect(swapped.map { mark($0) == "someone else's" } ?? false, "another item at the staged path is not removed")
        }
        // Seventh block: which disk image to eject after installing.
        do {
            // The disk image to eject: only a disk image under Volumes holding the same build.
            // World and the quarantined source (the fake is not needed).
            let (w, _, here) = downloaded()
            // The Volumes folder.
            let volumes = w.root.appendingPathComponent("Volumes", isDirectory: true)
            // The volume holding the source app.
            let volume = volumes.appendingPathComponent("MeedyaMuxer 1", isDirectory: true)
            /// Local helper: ask for the eject candidate and return only its name.
            func candidate(_ bundle: URL, from: String? = nil, image: Bool = true) -> String? {
                // Calls the real rule with a fake "is it a disk image" answer.
                InstallPlace.ejectCandidate(bundle: bundle, mountedFrom: from, volumes: volumes, isDiskImage: { _ in image })?.lastPathComponent
            }
            // Normally the image the app is running from.
            expect(candidate(here) == volume.lastPathComponent, "the image it runs from")
            // Not offered when the volume is not a disk image.
            expect(candidate(here, image: false) == nil, "not a disk image")
            // An app in a translocated path (macOS copy run from a random place).
            let mirror = app(w.root.appendingPathComponent("AppTranslocation/x/d/MeedyaMuxer.app"))
            // Found through the mount hint (where it was mounted from).
            expect(candidate(mirror, from: volume.path + "/MeedyaMuxer.app") == volume.lastPathComponent, "by the mount's hint")
            // Without a hint nothing is offered.
            expect(candidate(mirror) == nil, "no hint, no offer")
            // An app not on a Volumes path, with a /dev hint, is not offered.
            expect(candidate(app(w.root.appendingPathComponent("Home/Downloads/MeedyaMuxer.app")), from: "/dev/disk1") == nil, "not under Volumes")
            // Change the mirror copy to a different build.
            app(mirror, build: "999")
            // A different build means the image is not the one the app came from, so no offer.
            expect(candidate(mirror, from: volume.path + "/x") == nil, "the image holds another build")
        }
        // Eighth block: what the new copy does after launch (arrival).
        do {
            // A world.
            let w = world()
            // With no environment variables the app was not started by an install.
            expect(InstallPlace.arrival(bundle: w.target, environment: [:]) == .none, "not opened by an install")
            // The two variables an install sets: where it installed and what to eject.
            let environment = [InstallPlace.installedToVariable: w.target.path, InstallPlace.ejectVariable: "/Volumes/x"]
            // Run from the new place with them: it is the installed copy; it should eject the volume.
            expect(InstallPlace.arrival(bundle: w.target, environment: environment)
                   == .installed(eject: URL(fileURLWithPath: "/Volumes/x", isDirectory: true)), "installed")
            // Run from somewhere else with them: it tells the person where the app was installed.
            expect(InstallPlace.arrival(bundle: w.root.appendingPathComponent("elsewhere.app"), environment: environment)
                   == .elsewhere(installedAt: w.target.path), "run from elsewhere")
            // The words tell the person to drag the app onto Applications to finish.
            expect(InstallPlace.elsewhereWords(installedAt: "X").contains("drag MeedyaMuxer onto Applications"), "the way to finish")
        }
    }

    // This function drives main-thread code, hence @MainActor.
    @MainActor
    /// Checks the whole flow: questions to the person, install, and what is passed on.
    static func installFlow() {
        // From a disk image: asked once, installed, the new copy told what to do.
        // Three combinations of answer: install and eject; install and keep the image; decline.
        for (accept, eject) in [(true, true), (true, false), (false, true)] {
            // World with quarantined source.
            let (w, fake, here) = downloaded()
            // A scripted stand-in that answers questions and records them.
            let script = Script()
            // Whether the person says yes to installing.
            script.move = accept
            // Whether they tick eject.
            script.eject = eject
            // The disk image folder.
            let volume = here.deletingLastPathComponent()
            // Run the real flow with the scripted answers.
            let outcome = InstallFlow.run(bundle: here, applications: w.applications, asked: false, store: MemorySettings(),
                                          system: fake.system, questions: script, eject: volume)
            // It must have asked exactly one question, the install question.
            expect(script.asked == ["install"], "asked once to install: \(script.asked)")
            // The outcome: not "moved itself", and the app to open is the new copy only if the answer was yes.
            expect(!outcome.moved && outcome.open == (accept ? w.target : nil), "outcome \(outcome)")
            // The new copy is told where it was installed, only when accepted.
            expect(outcome.environment[InstallPlace.installedToVariable] == (accept ? w.target.path : nil), "told where")
            // The eject variable is set only when installing and ticked.
            expect((outcome.environment[InstallPlace.ejectVariable] != nil) == (accept && eject), "eject only when ticked")
        }
        // From Downloads on the same disk.
        do {
            // From Downloads on the same disk: moved, nothing left behind.
            // World, fake and script.
            let w = world(), fake = Fake(w), script = Script()
            // Signed.
            fake.signed = { _ in true }
            // App in a Downloads folder.
            let here = app(w.root.appendingPathComponent("Home/Downloads/MeedyaMuxer.app"))
            // Run the flow.
            let outcome = InstallFlow.run(bundle: here, applications: w.applications, asked: false, store: MemorySettings(),
                                          system: fake.system, questions: script)
            // It must have moved, installed with the new mark and removed the old one.
            expect(outcome.moved && mark(w.target) == "new" && !exists(here), "moved from Downloads: \(outcome)")
        }
        // Old-name copies inside the MeedyaSuite folder.
        do {
            // From inside MeedyaSuite old copies are asked about, and a kept one not again until its build changes.
            // World, fake and in-memory settings (remember "kept").
            let w = world(), fake = Fake(w), store = MemorySettings()
            // This app inside the suite folder.
            let here = app(w.suite.appendingPathComponent("MeedyaMuxer.app"))
            // An old-name copy in Applications.
            let old = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID)
            /// Local helper: run the flow and return the questions asked.
            func run(asked: Bool) -> [String] {
                // New script.
                let script = Script()
                // Run it with the given "asked by the person" flag and the shared store.
                _ = InstallFlow.run(bundle: here, applications: w.applications, asked: asked, store: store,
                                    system: fake.system, questions: script)
                // The questions asked.
                return script.asked
            }
            // The first run asks whether to trash the old-name copy.
            expect(run(asked: false) == ["trash Meedya Remux Helper"], "asked from the suite folder")
            // The second run does not ask again (the person kept it).
            expect(run(asked: false).isEmpty, "a kept copy is not asked about again")
            // Choosing Look for Other Copies asks again.
            expect(run(asked: true) == ["trash Meedya Remux Helper"], "Look for Other Copies asks again")
            // A new build of the old copy appears.
            app(old, identifier: AppIdentity.legacyBundleID, build: "71")
            // A different build is asked about again.
            expect(run(asked: false) == ["trash Meedya Remux Helper"], "another build is asked about")
        }
    }

    // MARK section: moving an app in place.
    // MARK: The move

    /// Checks the move itself, including every way it must change nothing.
    static func moving() {
        // Set a strict umask (default permission mask) so the test proves the new folder gets 0775 anyway.
        _ = umask(0o077)   // the new folder must still be 0775
        // First block: the plain move.
        do {
            // World and fake.
            let w = world(), fake = Fake(w)
            // The app directly in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Snapshot of it.
            let before = snapshot(here)
            // The plan for this app is to move.
            expect(InstallPlace.plan(bundle: here, applications: w.applications) == .move, "plan: move")
            // Performing the move reports moved.
            expect(InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system) == .moved, "moved")
            // The source is gone and the target is a byte-for-byte copy.
            expect(!exists(here) && snapshot(w.target) == before, "the whole app is at the new place, byte for byte")
            // The new suite folder is mode 0775.
            expect(mode(w.suite) == 0o775, "the new folder is 0775, got \(String(mode(w.suite), radix: 8))")
            // One rename that never overwrites.
            expect(fake.renames == [UInt32(RENAME_EXCL)], "moved with a rename that never overwrites: \(fake.renames)")
        }
        // Second block: an old-name copy.
        do {
            // An old-name copy takes the current name; an existing folder and its other apps are not touched.
            // World and fake.
            let w = world(), fake = Fake(w)
            // A sibling app and its snapshot.
            let other = sibling(w)
            // Pre-existing folder with tight permissions.
            chmod(w.suite.path, 0o750)
            // An old-name app in Applications.
            let here = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID)
            // Moves fine.
            expect(InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system) == .moved, "old name moved")
            // Under the current name and old one gone.
            expect(mark(w.target) == "new" && !exists(here), "under the current name")
            // The existing folder's mode is not changed.
            expect(mode(w.suite) == 0o750, "an existing folder's mode is not changed")
            // The sibling is untouched.
            expect(snapshot(w.suite.appendingPathComponent("MeedyaDL.app")) == other, "the other suite app is untouched")
        }
        /// Everything that must change nothing at all.
        /// Helper: set up a situation, run the move and require both a particular result and that nothing at all changed.
        func unchanged(_ what: String, _ result: (InstallResult) -> Bool, prepare: (World, URL, Fake) -> InstallCopy? = { _, _, _ in nil }) {
            // World and fake.
            let w = world(), fake = Fake(w)
            // Add a sibling.
            _ = sibling(w)
            // App in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Let the caller prepare things (and optionally pick a copy to replace).
            let replacing = prepare(w, here, fake)
            // Snapshot the whole world.
            let before = snapshot(w.root)
            // Run the move.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: replacing, system: fake.system)
            // Check the result.
            expect(result(got), "\(what): \(got)")
            // Nothing changed.
            expect(snapshot(w.root) == before, "\(what): something changed")
        }
        /// Helper: build a result checker that wants a failure with a specific reason.
        func failing(_ wanted: @escaping (InstallProblem) -> Bool) -> (InstallResult) -> Bool {
            // Closure that returns true only for a failed result whose reason passes the test.
            { if case .failed(let reason) = $0 { return wanted(reason) }; return false }
        }
        // A checker for the "something else is at the new place" reason.
        let somethingElse = failing { if case .somethingElseThere = $0 { return true }; return false }
        // Another app already at the new place.
        unchanged("another app at the new place", somethingElse) { w, _, _ in
            // Make it and return no chosen copy.
            app(w.target, identifier: "com.example.other", mark: "not ours"); return nil
        }
        // A plain file at the new place.
        unchanged("a file at the new place", somethingElse) { w, _, _ in write("x", w.target); return nil }
        // A link at the new place.
        unchanged("a link at the new place", somethingElse) { w, _, _ in
            // Link target.
            let elsewhere = app(w.root.appendingPathComponent("elsewhere/MeedyaMuxer.app"))
            // Create the link.
            try! FileManager.default.createSymbolicLink(at: w.target, withDestinationURL: elsewhere); return nil
        }
        // An unreadable version string at the new place.
        unchanged("an unreadable version there", somethingElse) { w, _, _ in app(w.target, version: "next", mark: "?"); return nil }
        // An older copy there without a choice must ask for one (needsChoice with build 69).
        unchanged("an older copy without a choice", { if case .needsChoice(let c) = $0 { return c.build == "69" }; return false }) { w, _, _ in
            // Make the older copy.
            app(w.target, version: "0.21.0", build: "69", mark: "old"); return nil
        }
        // A choice about a copy that has since changed (different version and build) must fail with "changed".
        unchanged("a choice about a copy that is no longer there", failing { $0 == .changed }) { w, _, _ in
            // Make the older copy.
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            // The choice the person made earlier, now stale.
            return InstallCopy(url: w.target, identifier: AppIdentity.bundleID, version: "0.20.0", build: "60")
        }
        // A choice when nothing is at the new place fails the same way.
        unchanged("a choice when nothing is there", failing { $0 == .changed }) { w, _, _ in
            // The stale choice.
            InstallCopy(url: w.target, identifier: AppIdentity.bundleID, version: "0.20.0", build: "60")
        }
        // Newer-or-equal copies must never be replaced, whatever the choice.
        for (version, build) in [("0.22.0", "71"), ("0.23.0", "1"), ("1.0", "2")] {
            // Run it for each version/build.
            unchanged("a newer copy \(version) \(build), even if chosen", { if case .newer = $0 { return true }; return false }) { w, _, _ in
                // Make the newer copy and choose it.
                app(w.target, version: version, build: build, mark: "newer"); return InstallPlace.read(w.target)
            }
        }
        // If the older copy is open it must refuse (running).
        unchanged("the older copy is open", failing { if case .running = $0 { return true }; return false }) { w, _, fake in
            // Make the older copy.
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            // Tell the fake it is running.
            fake.running = [w.target.standardizedFileURL.path]
            // Choose it.
            return InstallPlace.read(w.target)
        }
        // If this app is open a second time it must refuse.
        unchanged("this app is open a second time", failing { if case .running = $0 { return true }; return false }) { _, here, fake in
            // Mark this app as running.
            fake.running = [here.standardizedFileURL.path]; return nil
        }
        // A rename across disks fails with "other disk".
        unchanged("another disk", failing { $0 == .otherDisk }) { _, _, fake in fake.renameError = EXDEV; return nil }
        // Permission errors EACCES and EPERM...
        for error in [EACCES, EPERM] {
            // ...both map to "no permission".
            unchanged("no permission", failing { $0 == .noPermission }) { _, _, fake in fake.renameError = error; return nil }
        }
        // Replacing with a permission error also maps to no permission.
        unchanged("no permission to replace", failing { $0 == .noPermission }) { w, _, fake in
            // Make the older copy, set the error, choose it.
            app(w.target, version: "0.21.0", build: "69", mark: "old"); fake.renameError = EACCES; return InstallPlace.read(w.target)
        }
        // Third block: clean up an empty folder.
        do {
            // A folder that was made for a move that then failed is removed again.
            // World and fake.
            let w = world(), fake = Fake(w)
            // App in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Rename fails.
            fake.renameError = EXDEV
            // Snapshot.
            let before = snapshot(w.root)
            // Try the move.
            _ = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // The empty suite folder made for the move is removed again.
            expect(snapshot(w.root) == before && !exists(w.suite), "the new empty folder is taken away again")
        }
        // Fourth block: Applications is not writable.
        do {
            // A folder that cannot be made: the account may not change Applications.
            // World and fake.
            let w = world(), fake = Fake(w)
            // App in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Make Applications read-only (0555).
            chmod(w.applications.path, 0o555)
            // Snapshot.
            let before = snapshot(w.root)
            // Move.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // Reports no permission.
            expect(got == .failed(.noPermission), "read-only Applications: \(got)")
            // Nothing changed.
            expect(snapshot(w.root) == before, "read-only Applications: something changed")
            // Restore the folder so the scratch folder can be cleaned up later.
            chmod(w.applications.path, 0o775)
        }
        // For a link and a plain file standing where the folder should go.
        for kind in ["link", "file"] {
            // World and fake.
            let w = world(), fake = Fake(w)
            // App in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // For the link case...
            if kind == "link" {
                // ...another folder...
                let elsewhere = w.root.appendingPathComponent("elsewhere")
                // ...created...
                mkdirs(elsewhere)
                // ...and a link to it at the suite folder's place.
                try! FileManager.default.createSymbolicLink(at: w.suite, withDestinationURL: elsewhere)
            // Otherwise...
            } else {
                // ...a plain file stands there.
                write("x", w.suite)
            }
            // Snapshot of everything before trying.
            let before = snapshot(w.root)
            // Settings must not offer the move while the suite place is a link or a plain file.
            expect(!InstallPlace.canOffer(bundle: here, applications: w.applications), "MeedyaSuite is a \(kind): not offered")
            // Try the move anyway.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // It must fail with folderIsNotAFolder.
            if case .failed(.folderIsNotAFolder) = got {} else { expect(false, "MeedyaSuite is a \(kind): \(got)") }
            // Nothing changed and no rename was even attempted.
            expect(snapshot(w.root) == before && fake.renames.isEmpty, "MeedyaSuite is a \(kind): something changed")
        }
        // Race-condition block: something appears at the new place after the plan was made. The rename is the no-replace kind, so it must refuse and both items must survive.
        // Something appears at the new place between the look and the move: the rename refuses, nothing is lost.
        // Three things that might appear: a file, an empty folder, an app.
        for kind in ["file", "empty folder", "app"] {
            // World and fake.
            let w = world(), fake = Fake(w)
            // Suite folder exists.
            mkdirs(w.suite)
            // App in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Just before the rename, create the intruder.
            fake.beforeRename = {
                // Create it according to the kind.
                if kind == "file" { write("late", w.target) } else if kind == "app" { app(w.target, mark: "late") } else { mkdirs(w.target) }
            }
            // Try the move.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            // It must fail with "appeared".
            if case .failed(.appeared) = got {} else { expect(false, "late \(kind): \(got)") }
            // Our app is untouched and the intruder exists.
            expect(mark(here) == "new" && exists(w.target), "late \(kind): both are still there")
            // For the app case, the intruder's mark is unchanged.
            if kind == "app" { expect(mark(w.target) == "late", "the late app is untouched") }
        }
    }

    // MARK section: replacing an older copy.
    // MARK: Replacing an older copy

    /// Checks the swap-based replacement and its failure paths.
    static func replacing() {
        // Three older copies: older version, same version/build, and a short version string.
        for (version, build) in [("0.21.0", "69"), ("0.22.0", "70"), ("0.22", "7")] {
            // World and fake.
            let w = world(), fake = Fake(w)
            // A sibling app.
            let other = sibling(w)
            // The new app in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // The installed copy of that version marked old.
            app(w.target, version: version, build: build, mark: "old")
            // Snapshot of it for comparison later.
            let oldBytes = snapshot(w.target)
            // The plan must say "older" and hand over the copy.
            guard case .older(let there) = InstallPlace.plan(bundle: here, applications: w.applications) else {
                // If not, record a failure and go to the next case.
                expect(false, "\(version) \(build) is older or the same"); continue
            }
            // Do the move, replacing that copy.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: there, system: fake.system)
            // It must report replaced with nothing left behind.
            expect(got == .replaced(leftAt: nil), "replaced \(version): \(got)")
            // The new copy is in place and the source is gone.
            expect(mark(w.target) == "new" && !exists(here), "the new copy is in place")
            // The old copy is in the Trash, byte for byte.
            expect(snapshot(w.trash.appendingPathComponent("MeedyaMuxer.app")) == oldBytes, "the old copy is in the Trash, whole")
            // The replacement used one atomic swap (RENAME_SWAP exchanges two paths in one step).
            expect(fake.renames == [UInt32(RENAME_SWAP)], "one swap")
            // The sibling is untouched.
            expect(snapshot(w.suite.appendingPathComponent("MeedyaDL.app")) == other, "the other suite app is untouched")
        }
        // Trash fails.
        do {
            // World and fake.
            let w = world(), fake = Fake(w)
            // New app.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Older installed copy.
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            // Make the Trash step fail.
            fake.trashFails = true
            // Move, replacing it.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: InstallPlace.read(w.target), system: fake.system)
            // Reports replaced, and says the old copy was left at the source path (so it is not lost).
            expect(got == .replaced(leftAt: here), "Trash failed: \(got)")
            // The new copy is in place and the old one is kept, not deleted.
            expect(mark(w.target) == "new" && mark(here) == "old", "the old copy is not deleted")
        }
        // The installed copy changes just before the swap.
        do {
            // The copy there changes just before the swap: the swap is undone.
            // World and fake.
            let w = world(), fake = Fake(w)
            // New app.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // Older installed copy.
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            // Read its details as the person saw them.
            let there = InstallPlace.read(w.target)
            // Before the rename, replace it with a newer copy made by somebody else.
            fake.beforeRename = { app(w.target, version: "0.30.0", build: "99", mark: "someone else's update") }
            // Move.
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: there, system: fake.system)
            // It must fail with "changed" and undo the swap.
            expect(got == .failed(.changed), "changed under us: \(got)")
            // Both apps are back where they were.
            expect(mark(here) == "new" && mark(w.target) == "someone else's update", "both are back where they were")
            // Nothing was put in the Trash.
            expect((try! FileManager.default.contentsOfDirectory(atPath: w.trash.path)).isEmpty, "nothing was trashed")
        }
    }

    // MARK section: other copies.
    // MARK: Other copies

    /// Checks finding and trashing old-name copies.
    static func others() {
        // World and fake.
        let w = world(), fake = Fake(w)
        // This app.
        let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
        // An old-name copy.
        let old = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID, mark: "old")
        // A copy with a previous identifier but another name.
        let renamed = app(w.applications.appendingPathComponent("Anything.app"), identifier: AppIdentity.previousBundleIDs[0], mark: "old2")
        // A lookalike with a different identifier (must be ignored).
        app(w.applications.appendingPathComponent("MeedyaMuxer Lookalike.app"), identifier: "com.example.lookalike")
        // An old-name copy in a subfolder (must be ignored: top level only).
        app(w.applications.appendingPathComponent("Utilities/MeedyaMuxer.app"), identifier: AppIdentity.legacyBundleID)
        // An app at the target place (must be ignored).
        app(w.target)
        // A link to the old copy (must be ignored).
        try! FileManager.default.createSymbolicLink(at: w.applications.appendingPathComponent("Link.app"), withDestinationURL: old)
        // Find the old copies.
        let found = InstallPlace.oldCopies(in: w.applications, otherThan: here)
        // Exactly the two proper ones, in name order.
        expect(found.map(\.url.lastPathComponent) == ["Anything.app", "Meedya Remux Helper.app"],
               "top level only, by identifier: \(found.map(\.url.lastPathComponent))")
        // Stop if the list is wrong (later lines index into it).
        guard found.count == 2 else { return }
        // Mark the renamed copy as running.
        fake.running = [renamed.standardizedFileURL.path]
        // Try to trash it.
        let running = InstallPlace.trashOldCopy(found[0], applications: w.applications, running: here, system: fake.system)
        // It must refuse (running).
        if case .running = running {} else { expect(false, "a running copy is not trashed: \(String(describing: running))") }
        // And it must still be there.
        expect(exists(renamed), "still there")
        // A copy outside the top level (the target) must not be trashed: reports "changed".
        expect(InstallPlace.trashOldCopy(InstallCopy(url: w.target, identifier: AppIdentity.bundleID, version: "0.22.0", build: "70"),
                                         applications: w.applications, running: here, system: fake.system) == .changed,
               "nothing outside the top level is trashed")
        // The running app itself must never be trashed.
        expect(InstallPlace.trashOldCopy(InstallPlace.read(here)!, applications: w.applications, running: here, system: fake.system) == .changed,
               "never the running app")
        // A stale description of the old copy (different version and build).
        let stale = InstallCopy(url: old, identifier: AppIdentity.legacyBundleID, version: "0.1", build: "1")
        // A copy that changed since it was listed is not trashed.
        expect(InstallPlace.trashOldCopy(stale, applications: w.applications, running: here, system: fake.system) == .changed,
               "a copy that changed is not trashed")
        // Now make the Trash fail.
        fake.trashFails = true
        // Try to trash the second.
        let stuck = InstallPlace.trashOldCopy(found[1], applications: w.applications, running: here, system: fake.system)
        // It must report notTrashed.
        if case .notTrashed = stuck {} else { expect(false, "Trash refused: \(String(describing: stuck))") }
        // It must not have been deleted instead.
        expect(mark(old) == "old", "not deleted instead")
        // Let the Trash work again.
        fake.trashFails = false
        // Now trashing succeeds (nil means no problem).
        expect(InstallPlace.trashOldCopy(found[1], applications: w.applications, running: here, system: fake.system) == nil, "trashed")
        // It is gone and sits in the Trash.
        expect(!exists(old) && mark(w.trash.appendingPathComponent("Meedya Remux Helper.app")) == "old", "in the Trash")
    }

    // MARK section: the questions, in order.
    // MARK: The questions, in order

    // Main-thread class.
    @MainActor
    /// A scripted stand-in for the app's dialogs: it answers from fields and records what was asked.
    final class Script: InstallQuestions {
        // Answers: move, stop asking, the choice for an older copy, whether to open a newer one, whether to trash others.
        var move = true, stopAsking = false, older = InstallFlow.OlderChoice.cancel, openNewer = false, trashOthers = false
        // The questions asked, in order.
        var asked: [String] = []
        // Whether the app is idle (no jobs running).
        var idle = true
        // Whether the person ticks eject.
        var eject = true
        /// Asked when the app is on a disk image: install here?
        func offerInstall(to target: URL, mayStopAsking: Bool, eject: URL?) -> (install: Bool, stopAsking: Bool, eject: Bool) {
            // Record the question and answer.
            asked.append("install"); return (move, stopAsking && mayStopAsking, self.eject && eject != nil)
        }
        /// Asked before moving: is it safe now (no work running)?
        func mayMoveNow() -> Bool { idle }
        // Problems reported to the person.
        var problems: [InstallProblem] = []
        /// Asked when the app can be moved: move?
        func offerMove(to target: URL, mayStopAsking: Bool) -> (move: Bool, stopAsking: Bool) {
            // Record it ("offer" or "offer without tick" when the stop-asking tick is not available).
            asked.append("offer\(mayStopAsking ? "" : " without tick")"); return (move, stopAsking && mayStopAsking)
        }
        /// Asked when an older copy is there: replace, open or cancel.
        func olderCopyThere(_ there: InstallCopy, running: InstallCopy) -> InstallFlow.OlderChoice { asked.append("older"); return older }
        /// Asked when a newer copy is there: open it?
        func newerCopyThere(_ there: InstallCopy) -> Bool { asked.append("newer"); return openNewer }
        /// Asked about trashing an old-name copy.
        func trashOtherCopy(_ copy: InstallCopy) -> Bool { asked.append("trash \(copy.name)"); return trashOthers }
        /// A problem report.
        func report(_ problem: InstallProblem, bundle: URL) { problems.append(problem) }
        /// Told that an old copy was left in place.
        func reportOldCopyLeft(at url: URL) { asked.append("left") }
    }

    // Main-thread function.
    @MainActor
    /// Checks the whole flow with scripted answers.
    static func flow() {
        /// Helper that builds the scene, runs the flow and passes the result to a checking closure.
        func go(_ setUp: (World, Fake) -> Void = { _, _ in }, asked: Bool = false, declined: Bool = false,
                answers: (Script) -> Void = { _ in }, _ check: (World, Script, MemorySettings, URL?, URL) -> Void) {
            // World, fake, script, settings store.
            let w = world(), fake = Fake(w), script = Script(), store = MemorySettings()
            // App in Applications.
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            // If declined, store the "don't ask again" flag.
            if declined { store.set(true, forKey: InstallPlace.declinedKey) }
            // Let the test prepare the world.
            setUp(w, fake)
            // Let the test set the answers.
            answers(script)
            // Run the real flow.
            let outcome = InstallFlow.run(bundle: here, applications: w.applications, asked: asked, store: store, system: fake.system,
                                          questions: script)
            // Moved may be reported only when this copy really moved.
            expect(outcome.moved == (mark(w.target) == "new"), "moved is said only when this copy moved: \(outcome)")
            // Hand details to the check.
            check(w, script, store, outcome.open, here)
        }
        // Declined: no question, nothing opened, source stays.
        go(declined: true) { _, s, _, open, here in expect(s.asked.isEmpty && open == nil && exists(here), "declined: \(s.asked)") }
        // Settings forced (asked: true) while declined: moves, without a tick option.
        go(asked: true, declined: true) { w, s, _, open, _ in
            // The offer carried no tick option, the app opens from the target, and the target holds the new copy.
            expect(s.asked == ["offer without tick"] && open == w.target && mark(w.target) == "new", "Settings moves it: \(s.asked)")
        }
        // Keep Here: asked once, nothing moved or created, no setting stored.
        go(answers: { $0.move = false }) { w, s, store, open, here in
            // Kept in place: one offer, nothing opened, no suite folder made and nothing stored.
            expect(s.asked == ["offer"] && open == nil && exists(here) && !exists(w.suite) && store.values.isEmpty, "Keep Here: \(s.asked)")
        }
        // Keep Here with Don't ask again: the decline is stored.
        go(answers: { $0.move = false; $0.stopAsking = true }) { _, _, store, _, _ in
            // The declined flag is stored when the person ticks Do not ask again.
            expect(store.values[InstallPlace.declinedKey] as? Bool == true, "Don't ask again is kept")
        }
        // Plain yes: moved, opened, no problems.
        go { w, s, _, open, here in expect(open == w.target && !exists(here) && s.problems.isEmpty, "Move") }
        // With an older copy there and the answer cancel or open...
        for choice in [InstallFlow.OlderChoice.cancel, .open] {
            // ...set up an older copy and answer.
            go({ w, _ in app(w.target, version: "0.21.0", build: "69", mark: "old") }, answers: { $0.older = choice }) { w, s, _, open, here in
                // The older copy is never replaced without the choice.
                expect(mark(here) == "new" && mark(w.target) == "old", "never replaced without the choice (\(choice))")
                // Open opens the existing one, cancel opens nothing; the question was asked.
                expect(open == (choice == .open ? w.target : nil) && s.asked.contains("older"), "\(choice): \(String(describing: open))")
            }
        }
        // Choosing replace: new in place and old in the Trash.
        go({ w, _ in app(w.target, version: "0.21.0", build: "69", mark: "old") }, answers: { $0.older = .replace }) { w, s, _, open, _ in
            // The new copy is at the target, and the old one is in the Trash.
            expect(open == w.target && mark(w.target) == "new" && mark(w.trash.appendingPathComponent("MeedyaMuxer.app")) == "old", "replace")
        }
        // Replace with a failing Trash: old copy left, and the person is told.
        go({ w, fake in app(w.target, version: "0.21.0", build: "69", mark: "old"); fake.trashFails = true }, answers: { $0.older = .replace }) { w, s, _, open, here in
            // The app opens from the target, the person was told the old copy was left, and the file at the original place is still the old one.
            expect(open == w.target && s.asked.contains("left") && mark(here) == "old", "old copy left is said: \(s.asked)")
        }
        // A newer copy there, answer open or not.
        for yes in [false, true] {
            // Set up a newer copy.
            go({ w, _ in app(w.target, version: "0.23.0", build: "80", mark: "newer") }, answers: { $0.openNewer = yes }) { w, s, _, open, here in
                // Nothing replaced; open follows the answer.
                expect(open == (yes ? w.target : nil) && mark(here) == "new" && mark(w.target) == "newer", "newer \(yes)")
                // Questions: offer then newer.
                expect(s.asked == ["offer", "newer"], "newer asks: \(s.asked)")
            }
        }
        // No permission: nothing opened, source stays, problem reported.
        go({ _, fake in fake.renameError = EACCES }) { _, s, _, open, here in
            // Nothing opened, the source stays where it was, and the no-permission problem is reported.
            expect(open == nil && exists(here) && s.problems == [.noPermission], "no permission: \(s.problems)")
        }
        // For each combination of trashing others and moving...
        for yes in [false, true] {
            // ...of moving yes and no.
            for move in [false, true] {
                // Set up an old-name copy.
                go({ w, _ in app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID, mark: "old") },
                   // Set answers.
                   answers: { $0.trashOthers = yes; $0.move = move }) { w, s, _, _, _ in
                    // The old copy's path.
                    let old = w.applications.appendingPathComponent("Meedya Remux Helper.app")
                    // The old copy is asked about separately after the offer.
                    expect(s.asked == ["offer", "trash Meedya Remux Helper"], "old copy asked separately: \(s.asked)")
                    // Trashed only after yes.
                    expect(exists(old) != yes, "trashed only after yes (\(yes))")
                    // And it goes to the Trash.
                    if yes { expect(mark(w.trash.appendingPathComponent("Meedya Remux Helper.app")) == "old", "to the Trash") }
                }
            }
        }
        // When work is running nothing moves and the problem "busy" is reported.
        go(answers: { $0.idle = false }) { w, s, _, open, here in
            // Nothing opened or created, the source stays, and the busy problem is reported.
            expect(open == nil && exists(here) && !exists(w.suite) && s.problems == [.busy], "never moved while work runs: \(s.problems)")
        }
        // Declined: no offer and no old-copy question either.
        go(declined: true, answers: { $0.trashOthers = true }) { _, s, _, _, _ in expect(s.asked.isEmpty, "no offer, no old-copy question") }
        // Block: the app is somewhere else.
        do {
            // World and script.
            let w = world(), script = Script()
            // An app in Downloads.
            let away = app(w.root.appendingPathComponent("Downloads/MeedyaMuxer.app"))
            // Run the flow.
            let outcome = InstallFlow.run(bundle: away, applications: w.applications, asked: false, store: MemorySettings(),
                                          system: Fake(w).system, questions: script)
            // Nothing is asked and nothing reported.
            expect(outcome == InstallFlow.Outcome() && script.asked.isEmpty && script.problems.isEmpty, "elsewhere nothing is asked at launch")
        }
    }

    // Entry point on the main thread.
    @MainActor
    /// Runs every group and sets the exit status.
    static func main() {
        // The command line: [1] is the scratch folder.
        let arguments = CommandLine.arguments
        // The guard: a scratch folder, resolved, that is not and is not inside the Applications folder.
        // Resolve symlinks so a link cannot disguise the real Applications folder.
        let resolved = URL(fileURLWithPath: arguments[1]).resolvingSymlinksInPath().path
        // Refuse a very shallow path, /Applications or anything under it, or the user's own Applications folder.
        guard resolved.split(separator: "/").count >= 3, resolved != "/Applications", !resolved.hasPrefix("/Applications/"),
              // The second half of the guard: the path must also not be under the user home Applications folder.
              !resolved.hasPrefix(NSHomeDirectory() + "/Applications") else {
            // Report and exit with status 2 (a refusal, distinct from a test failure).
            print("FAIL refused scratch folder \(resolved)"); exit(2)
        }
        // Remember the scratch folder in standard form.
        scratch = URL(fileURLWithPath: arguments[1]).standardizedFileURL.path
        // Run the offer checks.
        offering()
        // Run the move checks.
        moving()
        // Run the replace checks.
        replacing()
        // Run the other-copy checks.
        others()
        // Run the question flow checks.
        flow()
        // Run the install checks.
        installing()
        // Run the install flow checks.
        installFlow()
        // Print the verdict.
        print(failed ? "FAILED" : "DONE")
        // Exit 0 or 1.
        exit(failed ? 1 : 0)
    }
}
