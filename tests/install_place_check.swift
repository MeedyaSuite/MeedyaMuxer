// Runs the install-folder rules, the move and the order of the questions on a made-up Applications folder.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/AppIdentity.swift, src/SettingsStore.swift, src/InstallPlace.swift and tests/memory_settings.swift by
// tests/test_install_place.py. Arguments: the test's scratch folder, and the mode. Everything happens inside a folder
// made there; the program refuses to start if that folder would be anywhere else, and every rename and trash the move
// asks for is checked to stay inside it. The real Applications folder, the real Trash and real settings are never used.

import AppKit
import Darwin

@main
struct InstallPlaceCheck {
    static var failed = false
    static var scratch = ""
    static var number = 0

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func inside(_ path: String) -> Bool { URL(fileURLWithPath: path).standardizedFileURL.path.hasPrefix(scratch + "/") }

    static func demand(_ path: String) {
        guard inside(path) else { print("FAIL refused: \(path) is outside the scratch folder"); exit(2) }
    }

    // MARK: A made-up world

    struct World {
        let root: URL
        var applications: URL { root.appendingPathComponent("Applications", isDirectory: true) }
        var trash: URL { root.appendingPathComponent("Trash", isDirectory: true) }
        var suite: URL { InstallPlace.folder(in: applications) }
        var target: URL { InstallPlace.target(in: applications) }
    }

    static func world() -> World {
        number += 1
        let made = World(root: URL(fileURLWithPath: scratch).appendingPathComponent("world\(number)", isDirectory: true))
        demand(made.applications.path)
        mkdirs(made.applications)
        mkdirs(made.trash)
        return made
    }

    static func mkdirs(_ url: URL) {
        demand(url.path)
        try! FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    }

    static func write(_ text: String, _ url: URL) {
        demand(url.path)
        try! Data(text.utf8).write(to: url)
    }

    @discardableResult
    static func app(_ url: URL, identifier: String = AppIdentity.bundleID, version: String = "0.22.0", build: String = "70",
                    mark: String = "new") -> URL {
        mkdirs(url.appendingPathComponent("Contents", isDirectory: true))
        let list: [String: Any] = ["CFBundleIdentifier": identifier, "CFBundleShortVersionString": version, "CFBundleVersion": build]
        try! PropertyListSerialization.data(fromPropertyList: list, format: .xml, options: 0)
            .write(to: url.appendingPathComponent("Contents/Info.plist"))
        write(mark, url.appendingPathComponent("Contents/payload"))
        return url
    }

    static func mark(_ url: URL) -> String { (try? String(contentsOf: url.appendingPathComponent("Contents/payload"))) ?? "" }
    static func exists(_ url: URL) -> Bool { var found = stat(); return lstat(url.path, &found) == 0 }
    static func mode(_ url: URL) -> mode_t { var found = stat(); return lstat(url.path, &found) == 0 ? found.st_mode & 0o7777 : 0 }

    /// Everything under a folder: kind, permissions and bytes, so that "nothing changed" can be said exactly.
    static func snapshot(_ root: URL) -> [String: String] {
        var seen: [String: String] = [:]
        for case let name as String in FileManager.default.enumerator(atPath: root.path)! {
            let path = root.path + "/" + name
            var found = stat()
            lstat(path, &found)
            var what = "\(found.st_mode)"
            if found.st_mode & S_IFMT == S_IFREG { what += " " + (try! Data(contentsOf: URL(fileURLWithPath: path))).base64EncodedString() }
            if found.st_mode & S_IFMT == S_IFLNK { what += " -> " + (try! FileManager.default.destinationOfSymbolicLink(atPath: path)) }
            seen[name] = what
        }
        return seen
    }

    final class Fake {
        let world: World
        var renameError: Int32 = 0
        var beforeRename: (() -> Void)?
        var trashFails = false
        var running: Set<String> = []
        var renames: [UInt32] = []
        // For installs: what the checks and the copy do.
        var signed: (URL) -> Bool = { _ in false }
        var readOnly = false
        var copyFails = false
        var afterCopy: ((URL) -> Void)?
        var releaseFails = false
        var stages: [URL] = []

        init(_ world: World) { self.world = world }

        var system: InstallSystem {
            InstallSystem(
                rename: { from, to, flags in
                    demand(from); demand(to)
                    self.renames.append(flags)
                    self.beforeRename?()
                    self.beforeRename = nil
                    if self.renameError != 0 { return self.renameError }
                    return renamex_np(from, to, flags) == 0 ? 0 : errno
                },
                trash: { url in
                    demand(url.path)
                    if self.trashFails { throw CocoaError(.fileWriteNoPermission) }
                    var place = self.world.trash.appendingPathComponent(url.lastPathComponent)
                    while exists(place) { place = place.appendingPathExtension("again") }
                    guard renamex_np(url.path, place.path, UInt32(RENAME_EXCL)) == 0 else { throw CocoaError(.fileWriteUnknown) }
                },
                isRunning: { self.running.contains($0.standardizedFileURL.path) },
                signed: { self.signed($0) },
                readOnly: { _ in self.readOnly },
                copy: { from, to in
                    demand(from.path); demand(to.path)
                    try InstallPlace.ditto(from, to)
                    if self.copyFails { throw CocoaError(.fileReadUnknown) }
                    self.afterCopy?(to)
                },
                stageFolder: { _ in
                    let folder = self.world.root.appendingPathComponent("Temporary/\(self.stages.count)", isDirectory: true)
                    mkdirs(folder)
                    self.stages.append(folder)
                    return folder
                },
                releaseQuarantine: { url in
                    demand(url.path)
                    if self.releaseFails { throw CocoaError(.fileWriteNoPermission) }
                    try InstallPlace.releaseFromQuarantine(url)
                })
        }
    }

    /// The same suite app in the shared folder, checked to be untouched.
    static func sibling(_ world: World) -> [String: String] {
        app(world.suite.appendingPathComponent("MeedyaDL.app"), identifier: "com.MeedyaSuite.MeedyaDL", mark: "someone else")
        return snapshot(world.suite.appendingPathComponent("MeedyaDL.app"))
    }

    // MARK: When it is offered

    static func offering() {
        let w = world()
        let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
        expect(InstallPlace.offer(bundle: here, applications: w.applications, declined: false), "offered directly in Applications")
        expect(!InstallPlace.offer(bundle: here, applications: w.applications, declined: true), "not after Don't ask again")
        expect(InstallPlace.canOffer(bundle: here, applications: w.applications), "Settings may still offer it")
        for identifier in AppIdentity.previousBundleIDs {
            let old = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: identifier)
            expect(InstallPlace.canOffer(bundle: old, applications: w.applications), "offered for an old-name copy (\(identifier))")
        }
        func refused(_ url: URL, _ applications: URL, _ what: String) {
            expect(!InstallPlace.canOffer(bundle: url, applications: applications), "not offered \(what)")
        }
        refused(app(w.suite.appendingPathComponent("MeedyaMuxer.app")), w.applications, "from MeedyaSuite")
        refused(app(w.applications.appendingPathComponent("Utilities/MeedyaMuxer.app")), w.applications, "from another subfolder")
        refused(app(w.root.appendingPathComponent("Home/Applications/MeedyaMuxer.app")), w.applications, "from ~/Applications")
        refused(app(w.root.appendingPathComponent("AppTranslocation/ABC/d/MeedyaMuxer.app")), w.applications, "from a translocated path")
        let moved = w.root.appendingPathComponent("AppTranslocation/ABC")
        refused(app(moved.appendingPathComponent("MeedyaMuxer.app")), moved, "when the path says AppTranslocation")
        refused(URL(fileURLWithPath: "/Volumes/MeedyaMuxer/MeedyaMuxer.app"), URL(fileURLWithPath: "/Volumes/MeedyaMuxer"),
                "from a disk image")
        refused(app(w.applications.appendingPathComponent("Other.app"), identifier: "com.example.other"), w.applications, "for another app")
        let link = w.applications.appendingPathComponent("Linked.app")
        try! FileManager.default.createSymbolicLink(at: link, withDestinationURL: here)
        refused(link, w.applications, "for a link")
    }

    // MARK: Installing from elsewhere (D-145)

    static let quarantine = "com.apple.quarantine"

    static func quarantined(_ url: URL) -> Bool { getxattr(url.path, quarantine, nil, 0, 0, XATTR_NOFOLLOW) >= 0 }

    static func mark(quarantine url: URL) {
        demand(url.path)
        let value = "0083;00000000;;"
        _ = value.withCString { setxattr(url.path, quarantine, $0, strlen($0), 0, XATTR_NOFOLLOW) }
    }

    /// A world with the app on a stand-in disk image, quarantined as a download is.
    static func downloaded() -> (World, Fake, URL) {
        let w = world(), fake = Fake(w)
        fake.readOnly = true
        fake.signed = { _ in true }
        let here = app(w.root.appendingPathComponent("Volumes/MeedyaMuxer 1/MeedyaMuxer.app"))
        mark(quarantine: here)
        mark(quarantine: here.appendingPathComponent("Contents/payload"))
        return (w, fake, here)
    }

    static func nothingLeft(_ fake: Fake) -> Bool { fake.stages.allSatisfy { !exists($0) } }

    static func installing() {
        do {
            let w = world(), fake = Fake(w)
            fake.signed = { _ in true }
            func place(_ url: URL) -> InstallPlace.Where {
                InstallPlace.place(of: url, applications: w.applications, system: fake.system)
            }
            expect(place(app(w.suite.appendingPathComponent("MeedyaMuxer.app"))) == .suite, "in MeedyaSuite")
            expect(place(app(w.applications.appendingPathComponent("MeedyaMuxer.app"))) == .applications, "in Applications")
            for folder in ["Home/Downloads", "Home/Applications", "Applications/Utilities"] {
                expect(place(app(w.root.appendingPathComponent("\(folder)/MeedyaMuxer.app"))) == .moveFrom, "moved from \(folder)")
            }
            let source = app(w.root.appendingPathComponent("Repository/build/release/MeedyaMuxer.app"))
            mkdirs(w.root.appendingPathComponent("Repository/.git"))
            expect(place(source) == .development, "a build in a checkout is never offered")
            fake.readOnly = true
            expect(place(app(w.root.appendingPathComponent("Image/MeedyaMuxer.app"))) == .copyFrom, "copied from read only")
            fake.signed = { _ in false }
            expect(place(app(w.root.appendingPathComponent("Image2/MeedyaMuxer.app"))) == .development, "unsigned is not offered")
        }
        do {
            let (w, fake, here) = downloaded()
            let other = sibling(w)
            let before = snapshot(here)
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            expect(got == .moved, "installed: \(got)")
            expect(snapshot(w.target) == before && snapshot(here) == before, "a complete copy; the source stays")
            expect(!quarantined(w.target), "the copy's folder is released")
            expect(quarantined(w.target.appendingPathComponent("Contents/payload")), "the files inside keep their quarantine")
            expect(quarantined(here), "the source keeps its quarantine")
            expect(fake.renames == [UInt32(RENAME_EXCL)] && nothingLeft(fake), "one rename, nothing left: \(fake.renames)")
            expect(snapshot(w.suite.appendingPathComponent("MeedyaDL.app")) == other, "the other suite app is untouched")
        }
        do {
            let (w, fake, here) = downloaded()
            _ = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            expect(mode(w.suite) == 0o775, "the new folder is 0775")
        }
        let broken: [(String, (Fake) -> Void)] = [
            ("the copy fails", { $0.copyFails = true }),
            ("the signature of the copy fails", { fake in fake.signed = { !$0.path.contains("/Temporary/") } }),
            ("the copy is another build", { fake in fake.afterCopy = { app($0, build: "999") } }),
            ("the release fails", { $0.releaseFails = true }),
            ("something appeared", { $0.renameError = EEXIST }),
            ("another disk", { $0.renameError = EXDEV }),
            ("no permission", { $0.renameError = EACCES }),
        ]
        for (what, spoil) in broken {
            let (w, fake, here) = downloaded()
            _ = sibling(w)
            let before = snapshot(w.applications)
            spoil(fake)
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            if case .failed(let reason) = got {
                if case .copyIncomplete = reason { expect(reason.message.contains(InstallPlace.usualWay), "\(what): advice") }
            } else {
                expect(false, "\(what): \(got)")
            }
            expect(snapshot(w.applications) == before && nothingLeft(fake), "\(what): something changed or was left")
        }
        do {
            // An older copy is replaced only by choice, and goes to the Trash.
            let (w, fake, here) = downloaded()
            mkdirs(w.suite)
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            guard case .needsChoice(let there) = InstallPlace.install(bundle: here, applications: w.applications,
                                                                      replacing: nil, system: fake.system) else {
                expect(false, "an older copy needs a choice"); return
            }
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: there, system: fake.system)
            expect(got == .replaced(leftAt: nil) && mark(w.target) == "new", "replaced: \(got)")
            expect(mark(w.trash.appendingPathComponent("MeedyaMuxer.app")) == "old" && nothingLeft(fake), "old in the Trash")
        }
        do {
            let (w, fake, here) = downloaded()
            mkdirs(w.suite)
            app(w.target, version: "0.30.0", build: "99", mark: "newer")
            let got = InstallPlace.install(bundle: here, applications: w.applications, replacing: InstallPlace.read(w.target),
                                           system: fake.system)
            if case .newer = got {} else { expect(false, "never replace a newer copy: \(got)") }
            expect(mark(w.target) == "newer", "the newer copy stays")
        }
        do {
            // Clean-up removes only the very copy this run made.
            let (w, fake, here) = downloaded()
            fake.renameError = EACCES
            var swapped: URL?
            fake.beforeRename = {
                let staged = fake.stages[0].appendingPathComponent("MeedyaMuxer.app")
                _ = renamex_np(staged.path, fake.stages[0].appendingPathComponent("aside.app").path, UInt32(RENAME_EXCL))
                swapped = app(staged, mark: "someone else's")
            }
            _ = InstallPlace.install(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            expect(swapped.map { mark($0) == "someone else's" } ?? false, "another item at the staged path is not removed")
        }
        do {
            // The disk image to eject: only a disk image under Volumes holding the same build.
            let (w, _, here) = downloaded()
            let volumes = w.root.appendingPathComponent("Volumes", isDirectory: true)
            let volume = volumes.appendingPathComponent("MeedyaMuxer 1", isDirectory: true)
            func candidate(_ bundle: URL, from: String? = nil, image: Bool = true) -> String? {
                InstallPlace.ejectCandidate(bundle: bundle, mountedFrom: from, volumes: volumes, isDiskImage: { _ in image })?.lastPathComponent
            }
            expect(candidate(here) == volume.lastPathComponent, "the image it runs from")
            expect(candidate(here, image: false) == nil, "not a disk image")
            let mirror = app(w.root.appendingPathComponent("AppTranslocation/x/d/MeedyaMuxer.app"))
            expect(candidate(mirror, from: volume.path + "/MeedyaMuxer.app") == volume.lastPathComponent, "by the mount's hint")
            expect(candidate(mirror) == nil, "no hint, no offer")
            expect(candidate(app(w.root.appendingPathComponent("Home/Downloads/MeedyaMuxer.app")), from: "/dev/disk1") == nil, "not under Volumes")
            app(mirror, build: "999")
            expect(candidate(mirror, from: volume.path + "/x") == nil, "the image holds another build")
        }
        do {
            let w = world()
            expect(InstallPlace.arrival(bundle: w.target, environment: [:]) == .none, "not opened by an install")
            let environment = [InstallPlace.installedToVariable: w.target.path, InstallPlace.ejectVariable: "/Volumes/x"]
            expect(InstallPlace.arrival(bundle: w.target, environment: environment)
                   == .installed(eject: URL(fileURLWithPath: "/Volumes/x", isDirectory: true)), "installed")
            expect(InstallPlace.arrival(bundle: w.root.appendingPathComponent("elsewhere.app"), environment: environment)
                   == .elsewhere(installedAt: w.target.path), "run from elsewhere")
            expect(InstallPlace.elsewhereWords(installedAt: "X").contains("drag MeedyaMuxer onto Applications"), "the way to finish")
        }
    }

    @MainActor
    static func installFlow() {
        // From a disk image: asked once, installed, the new copy told what to do.
        for (accept, eject) in [(true, true), (true, false), (false, true)] {
            let (w, fake, here) = downloaded()
            let script = Script()
            script.move = accept
            script.eject = eject
            let volume = here.deletingLastPathComponent()
            let outcome = InstallFlow.run(bundle: here, applications: w.applications, asked: false, store: MemorySettings(),
                                          system: fake.system, questions: script, eject: volume)
            expect(script.asked == ["install"], "asked once to install: \(script.asked)")
            expect(!outcome.moved && outcome.open == (accept ? w.target : nil), "outcome \(outcome)")
            expect(outcome.environment[InstallPlace.installedToVariable] == (accept ? w.target.path : nil), "told where")
            expect((outcome.environment[InstallPlace.ejectVariable] != nil) == (accept && eject), "eject only when ticked")
        }
        do {
            // From Downloads on the same disk: moved, nothing left behind.
            let w = world(), fake = Fake(w), script = Script()
            fake.signed = { _ in true }
            let here = app(w.root.appendingPathComponent("Home/Downloads/MeedyaMuxer.app"))
            let outcome = InstallFlow.run(bundle: here, applications: w.applications, asked: false, store: MemorySettings(),
                                          system: fake.system, questions: script)
            expect(outcome.moved && mark(w.target) == "new" && !exists(here), "moved from Downloads: \(outcome)")
        }
        do {
            // From inside MeedyaSuite old copies are asked about, and a kept one not again until its build changes.
            let w = world(), fake = Fake(w), store = MemorySettings()
            let here = app(w.suite.appendingPathComponent("MeedyaMuxer.app"))
            let old = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID)
            func run(asked: Bool) -> [String] {
                let script = Script()
                _ = InstallFlow.run(bundle: here, applications: w.applications, asked: asked, store: store,
                                    system: fake.system, questions: script)
                return script.asked
            }
            expect(run(asked: false) == ["trash Meedya Remux Helper"], "asked from the suite folder")
            expect(run(asked: false).isEmpty, "a kept copy is not asked about again")
            expect(run(asked: true) == ["trash Meedya Remux Helper"], "Look for Other Copies asks again")
            app(old, identifier: AppIdentity.legacyBundleID, build: "71")
            expect(run(asked: false) == ["trash Meedya Remux Helper"], "another build is asked about")
        }
    }

    // MARK: The move

    static func moving() {
        _ = umask(0o077)   // the new folder must still be 0775
        do {
            let w = world(), fake = Fake(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            let before = snapshot(here)
            expect(InstallPlace.plan(bundle: here, applications: w.applications) == .move, "plan: move")
            expect(InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system) == .moved, "moved")
            expect(!exists(here) && snapshot(w.target) == before, "the whole app is at the new place, byte for byte")
            expect(mode(w.suite) == 0o775, "the new folder is 0775, got \(String(mode(w.suite), radix: 8))")
            expect(fake.renames == [UInt32(RENAME_EXCL)], "moved with a rename that never overwrites: \(fake.renames)")
        }
        do {
            // An old-name copy takes the current name; an existing folder and its other apps are not touched.
            let w = world(), fake = Fake(w)
            let other = sibling(w)
            chmod(w.suite.path, 0o750)
            let here = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID)
            expect(InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system) == .moved, "old name moved")
            expect(mark(w.target) == "new" && !exists(here), "under the current name")
            expect(mode(w.suite) == 0o750, "an existing folder's mode is not changed")
            expect(snapshot(w.suite.appendingPathComponent("MeedyaDL.app")) == other, "the other suite app is untouched")
        }
        // Everything that must change nothing at all.
        func unchanged(_ what: String, _ result: (InstallResult) -> Bool, prepare: (World, URL, Fake) -> InstallCopy? = { _, _, _ in nil }) {
            let w = world(), fake = Fake(w)
            _ = sibling(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            let replacing = prepare(w, here, fake)
            let before = snapshot(w.root)
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: replacing, system: fake.system)
            expect(result(got), "\(what): \(got)")
            expect(snapshot(w.root) == before, "\(what): something changed")
        }
        func failing(_ wanted: @escaping (InstallProblem) -> Bool) -> (InstallResult) -> Bool {
            { if case .failed(let reason) = $0 { return wanted(reason) }; return false }
        }
        let somethingElse = failing { if case .somethingElseThere = $0 { return true }; return false }
        unchanged("another app at the new place", somethingElse) { w, _, _ in
            app(w.target, identifier: "com.example.other", mark: "not ours"); return nil
        }
        unchanged("a file at the new place", somethingElse) { w, _, _ in write("x", w.target); return nil }
        unchanged("a link at the new place", somethingElse) { w, _, _ in
            let elsewhere = app(w.root.appendingPathComponent("elsewhere/MeedyaMuxer.app"))
            try! FileManager.default.createSymbolicLink(at: w.target, withDestinationURL: elsewhere); return nil
        }
        unchanged("an unreadable version there", somethingElse) { w, _, _ in app(w.target, version: "next", mark: "?"); return nil }
        unchanged("an older copy without a choice", { if case .needsChoice(let c) = $0 { return c.build == "69" }; return false }) { w, _, _ in
            app(w.target, version: "0.21.0", build: "69", mark: "old"); return nil
        }
        unchanged("a choice about a copy that is no longer there", failing { $0 == .changed }) { w, _, _ in
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            return InstallCopy(url: w.target, identifier: AppIdentity.bundleID, version: "0.20.0", build: "60")
        }
        unchanged("a choice when nothing is there", failing { $0 == .changed }) { w, _, _ in
            InstallCopy(url: w.target, identifier: AppIdentity.bundleID, version: "0.20.0", build: "60")
        }
        for (version, build) in [("0.22.0", "71"), ("0.23.0", "1"), ("1.0", "2")] {
            unchanged("a newer copy \(version) \(build), even if chosen", { if case .newer = $0 { return true }; return false }) { w, _, _ in
                app(w.target, version: version, build: build, mark: "newer"); return InstallPlace.read(w.target)
            }
        }
        unchanged("the older copy is open", failing { if case .running = $0 { return true }; return false }) { w, _, fake in
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            fake.running = [w.target.standardizedFileURL.path]
            return InstallPlace.read(w.target)
        }
        unchanged("this app is open a second time", failing { if case .running = $0 { return true }; return false }) { _, here, fake in
            fake.running = [here.standardizedFileURL.path]; return nil
        }
        unchanged("another disk", failing { $0 == .otherDisk }) { _, _, fake in fake.renameError = EXDEV; return nil }
        for error in [EACCES, EPERM] {
            unchanged("no permission", failing { $0 == .noPermission }) { _, _, fake in fake.renameError = error; return nil }
        }
        unchanged("no permission to replace", failing { $0 == .noPermission }) { w, _, fake in
            app(w.target, version: "0.21.0", build: "69", mark: "old"); fake.renameError = EACCES; return InstallPlace.read(w.target)
        }
        do {
            // A folder that was made for a move that then failed is removed again.
            let w = world(), fake = Fake(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            fake.renameError = EXDEV
            let before = snapshot(w.root)
            _ = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            expect(snapshot(w.root) == before && !exists(w.suite), "the new empty folder is taken away again")
        }
        do {
            // A folder that cannot be made: the account may not change Applications.
            let w = world(), fake = Fake(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            chmod(w.applications.path, 0o555)
            let before = snapshot(w.root)
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            expect(got == .failed(.noPermission), "read-only Applications: \(got)")
            expect(snapshot(w.root) == before, "read-only Applications: something changed")
            chmod(w.applications.path, 0o775)
        }
        for kind in ["link", "file"] {
            let w = world(), fake = Fake(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            if kind == "link" {
                let elsewhere = w.root.appendingPathComponent("elsewhere")
                mkdirs(elsewhere)
                try! FileManager.default.createSymbolicLink(at: w.suite, withDestinationURL: elsewhere)
            } else {
                write("x", w.suite)
            }
            let before = snapshot(w.root)
            expect(!InstallPlace.canOffer(bundle: here, applications: w.applications), "MeedyaSuite is a \(kind): not offered")
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            if case .failed(.folderIsNotAFolder) = got {} else { expect(false, "MeedyaSuite is a \(kind): \(got)") }
            expect(snapshot(w.root) == before && fake.renames.isEmpty, "MeedyaSuite is a \(kind): something changed")
        }
        // Something appears at the new place between the look and the move: the rename refuses, nothing is lost.
        for kind in ["file", "empty folder", "app"] {
            let w = world(), fake = Fake(w)
            mkdirs(w.suite)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            fake.beforeRename = {
                if kind == "file" { write("late", w.target) } else if kind == "app" { app(w.target, mark: "late") } else { mkdirs(w.target) }
            }
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: nil, system: fake.system)
            if case .failed(.appeared) = got {} else { expect(false, "late \(kind): \(got)") }
            expect(mark(here) == "new" && exists(w.target), "late \(kind): both are still there")
            if kind == "app" { expect(mark(w.target) == "late", "the late app is untouched") }
        }
    }

    // MARK: Replacing an older copy

    static func replacing() {
        for (version, build) in [("0.21.0", "69"), ("0.22.0", "70"), ("0.22", "7")] {
            let w = world(), fake = Fake(w)
            let other = sibling(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            app(w.target, version: version, build: build, mark: "old")
            let oldBytes = snapshot(w.target)
            guard case .older(let there) = InstallPlace.plan(bundle: here, applications: w.applications) else {
                expect(false, "\(version) \(build) is older or the same"); continue
            }
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: there, system: fake.system)
            expect(got == .replaced(leftAt: nil), "replaced \(version): \(got)")
            expect(mark(w.target) == "new" && !exists(here), "the new copy is in place")
            expect(snapshot(w.trash.appendingPathComponent("MeedyaMuxer.app")) == oldBytes, "the old copy is in the Trash, whole")
            expect(fake.renames == [UInt32(RENAME_SWAP)], "one swap")
            expect(snapshot(w.suite.appendingPathComponent("MeedyaDL.app")) == other, "the other suite app is untouched")
        }
        do {
            let w = world(), fake = Fake(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            fake.trashFails = true
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: InstallPlace.read(w.target), system: fake.system)
            expect(got == .replaced(leftAt: here), "Trash failed: \(got)")
            expect(mark(w.target) == "new" && mark(here) == "old", "the old copy is not deleted")
        }
        do {
            // The copy there changes just before the swap: the swap is undone.
            let w = world(), fake = Fake(w)
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            app(w.target, version: "0.21.0", build: "69", mark: "old")
            let there = InstallPlace.read(w.target)
            fake.beforeRename = { app(w.target, version: "0.30.0", build: "99", mark: "someone else's update") }
            let got = InstallPlace.move(bundle: here, applications: w.applications, replacing: there, system: fake.system)
            expect(got == .failed(.changed), "changed under us: \(got)")
            expect(mark(here) == "new" && mark(w.target) == "someone else's update", "both are back where they were")
            expect((try! FileManager.default.contentsOfDirectory(atPath: w.trash.path)).isEmpty, "nothing was trashed")
        }
    }

    // MARK: Other copies

    static func others() {
        let w = world(), fake = Fake(w)
        let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
        let old = app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID, mark: "old")
        let renamed = app(w.applications.appendingPathComponent("Anything.app"), identifier: AppIdentity.previousBundleIDs[0], mark: "old2")
        app(w.applications.appendingPathComponent("MeedyaMuxer Lookalike.app"), identifier: "com.example.lookalike")
        app(w.applications.appendingPathComponent("Utilities/MeedyaMuxer.app"), identifier: AppIdentity.legacyBundleID)
        app(w.target)
        try! FileManager.default.createSymbolicLink(at: w.applications.appendingPathComponent("Link.app"), withDestinationURL: old)
        let found = InstallPlace.oldCopies(in: w.applications, otherThan: here)
        expect(found.map(\.url.lastPathComponent) == ["Anything.app", "Meedya Remux Helper.app"],
               "top level only, by identifier: \(found.map(\.url.lastPathComponent))")
        guard found.count == 2 else { return }
        fake.running = [renamed.standardizedFileURL.path]
        let running = InstallPlace.trashOldCopy(found[0], applications: w.applications, running: here, system: fake.system)
        if case .running = running {} else { expect(false, "a running copy is not trashed: \(String(describing: running))") }
        expect(exists(renamed), "still there")
        expect(InstallPlace.trashOldCopy(InstallCopy(url: w.target, identifier: AppIdentity.bundleID, version: "0.22.0", build: "70"),
                                         applications: w.applications, running: here, system: fake.system) == .changed,
               "nothing outside the top level is trashed")
        expect(InstallPlace.trashOldCopy(InstallPlace.read(here)!, applications: w.applications, running: here, system: fake.system) == .changed,
               "never the running app")
        let stale = InstallCopy(url: old, identifier: AppIdentity.legacyBundleID, version: "0.1", build: "1")
        expect(InstallPlace.trashOldCopy(stale, applications: w.applications, running: here, system: fake.system) == .changed,
               "a copy that changed is not trashed")
        fake.trashFails = true
        let stuck = InstallPlace.trashOldCopy(found[1], applications: w.applications, running: here, system: fake.system)
        if case .notTrashed = stuck {} else { expect(false, "Trash refused: \(String(describing: stuck))") }
        expect(mark(old) == "old", "not deleted instead")
        fake.trashFails = false
        expect(InstallPlace.trashOldCopy(found[1], applications: w.applications, running: here, system: fake.system) == nil, "trashed")
        expect(!exists(old) && mark(w.trash.appendingPathComponent("Meedya Remux Helper.app")) == "old", "in the Trash")
    }

    // MARK: The questions, in order

    @MainActor
    final class Script: InstallQuestions {
        var move = true, stopAsking = false, older = InstallFlow.OlderChoice.cancel, openNewer = false, trashOthers = false
        var asked: [String] = []
        var idle = true
        var eject = true
        func offerInstall(to target: URL, mayStopAsking: Bool, eject: URL?) -> (install: Bool, stopAsking: Bool, eject: Bool) {
            asked.append("install"); return (move, stopAsking && mayStopAsking, self.eject && eject != nil)
        }
        func mayMoveNow() -> Bool { idle }
        var problems: [InstallProblem] = []
        func offerMove(to target: URL, mayStopAsking: Bool) -> (move: Bool, stopAsking: Bool) {
            asked.append("offer\(mayStopAsking ? "" : " without tick")"); return (move, stopAsking && mayStopAsking)
        }
        func olderCopyThere(_ there: InstallCopy, running: InstallCopy) -> InstallFlow.OlderChoice { asked.append("older"); return older }
        func newerCopyThere(_ there: InstallCopy) -> Bool { asked.append("newer"); return openNewer }
        func trashOtherCopy(_ copy: InstallCopy) -> Bool { asked.append("trash \(copy.name)"); return trashOthers }
        func report(_ problem: InstallProblem, bundle: URL) { problems.append(problem) }
        func reportOldCopyLeft(at url: URL) { asked.append("left") }
    }

    @MainActor
    static func flow() {
        func go(_ setUp: (World, Fake) -> Void = { _, _ in }, asked: Bool = false, declined: Bool = false,
                answers: (Script) -> Void = { _ in }, _ check: (World, Script, MemorySettings, URL?, URL) -> Void) {
            let w = world(), fake = Fake(w), script = Script(), store = MemorySettings()
            let here = app(w.applications.appendingPathComponent("MeedyaMuxer.app"))
            if declined { store.set(true, forKey: InstallPlace.declinedKey) }
            setUp(w, fake)
            answers(script)
            let outcome = InstallFlow.run(bundle: here, applications: w.applications, asked: asked, store: store, system: fake.system,
                                          questions: script)
            expect(outcome.moved == (mark(w.target) == "new"), "moved is said only when this copy moved: \(outcome)")
            check(w, script, store, outcome.open, here)
        }
        go(declined: true) { _, s, _, open, here in expect(s.asked.isEmpty && open == nil && exists(here), "declined: \(s.asked)") }
        go(asked: true, declined: true) { w, s, _, open, _ in
            expect(s.asked == ["offer without tick"] && open == w.target && mark(w.target) == "new", "Settings moves it: \(s.asked)")
        }
        go(answers: { $0.move = false }) { w, s, store, open, here in
            expect(s.asked == ["offer"] && open == nil && exists(here) && !exists(w.suite) && store.values.isEmpty, "Keep Here: \(s.asked)")
        }
        go(answers: { $0.move = false; $0.stopAsking = true }) { _, _, store, _, _ in
            expect(store.values[InstallPlace.declinedKey] as? Bool == true, "Don't ask again is kept")
        }
        go { w, s, _, open, here in expect(open == w.target && !exists(here) && s.problems.isEmpty, "Move") }
        for choice in [InstallFlow.OlderChoice.cancel, .open] {
            go({ w, _ in app(w.target, version: "0.21.0", build: "69", mark: "old") }, answers: { $0.older = choice }) { w, s, _, open, here in
                expect(mark(here) == "new" && mark(w.target) == "old", "never replaced without the choice (\(choice))")
                expect(open == (choice == .open ? w.target : nil) && s.asked.contains("older"), "\(choice): \(String(describing: open))")
            }
        }
        go({ w, _ in app(w.target, version: "0.21.0", build: "69", mark: "old") }, answers: { $0.older = .replace }) { w, s, _, open, _ in
            expect(open == w.target && mark(w.target) == "new" && mark(w.trash.appendingPathComponent("MeedyaMuxer.app")) == "old", "replace")
        }
        go({ w, fake in app(w.target, version: "0.21.0", build: "69", mark: "old"); fake.trashFails = true }, answers: { $0.older = .replace }) { w, s, _, open, here in
            expect(open == w.target && s.asked.contains("left") && mark(here) == "old", "old copy left is said: \(s.asked)")
        }
        for yes in [false, true] {
            go({ w, _ in app(w.target, version: "0.23.0", build: "80", mark: "newer") }, answers: { $0.openNewer = yes }) { w, s, _, open, here in
                expect(open == (yes ? w.target : nil) && mark(here) == "new" && mark(w.target) == "newer", "newer \(yes)")
                expect(s.asked == ["offer", "newer"], "newer asks: \(s.asked)")
            }
        }
        go({ _, fake in fake.renameError = EACCES }) { _, s, _, open, here in
            expect(open == nil && exists(here) && s.problems == [.noPermission], "no permission: \(s.problems)")
        }
        for yes in [false, true] {
            for move in [false, true] {
                go({ w, _ in app(w.applications.appendingPathComponent("Meedya Remux Helper.app"), identifier: AppIdentity.legacyBundleID, mark: "old") },
                   answers: { $0.trashOthers = yes; $0.move = move }) { w, s, _, _, _ in
                    let old = w.applications.appendingPathComponent("Meedya Remux Helper.app")
                    expect(s.asked == ["offer", "trash Meedya Remux Helper"], "old copy asked separately: \(s.asked)")
                    expect(exists(old) != yes, "trashed only after yes (\(yes))")
                    if yes { expect(mark(w.trash.appendingPathComponent("Meedya Remux Helper.app")) == "old", "to the Trash") }
                }
            }
        }
        go(answers: { $0.idle = false }) { w, s, _, open, here in
            expect(open == nil && exists(here) && !exists(w.suite) && s.problems == [.busy], "never moved while work runs: \(s.problems)")
        }
        go(declined: true, answers: { $0.trashOthers = true }) { _, s, _, _, _ in expect(s.asked.isEmpty, "no offer, no old-copy question") }
        do {
            let w = world(), script = Script()
            let away = app(w.root.appendingPathComponent("Downloads/MeedyaMuxer.app"))
            let outcome = InstallFlow.run(bundle: away, applications: w.applications, asked: false, store: MemorySettings(),
                                          system: Fake(w).system, questions: script)
            expect(outcome == InstallFlow.Outcome() && script.asked.isEmpty && script.problems.isEmpty, "elsewhere nothing is asked at launch")
        }
    }

    @MainActor
    static func main() {
        let arguments = CommandLine.arguments
        // The guard: a scratch folder, resolved, that is not and is not inside the Applications folder.
        let resolved = URL(fileURLWithPath: arguments[1]).resolvingSymlinksInPath().path
        guard resolved.split(separator: "/").count >= 3, resolved != "/Applications", !resolved.hasPrefix("/Applications/"),
              !resolved.hasPrefix(NSHomeDirectory() + "/Applications") else {
            print("FAIL refused scratch folder \(resolved)"); exit(2)
        }
        scratch = URL(fileURLWithPath: arguments[1]).standardizedFileURL.path
        offering()
        moving()
        replacing()
        others()
        flow()
        installing()
        installFlow()
        print(failed ? "FAILED" : "DONE")
        exit(failed ? 1 : 0)
    }
}
