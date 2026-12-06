// Move or install the app into the MeedyaSuite folder in Applications, when the person asks for it (D-140, D-145).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The rules, the move, the copy and the order of the questions are here, with no window, so that a test can run them on
// a made-up Applications folder. What is never done: write over anything without the person's choice, delete an app (an
// old copy goes to the Trash, and only after a yes; only this run's own unfinished copy is ever removed), change a folder
// the app did not make, follow a link named MeedyaSuite, or change quarantine anywhere but on the bundle folder of a
// copy that has been checked.
// Every function is given the Applications folder; only the running app passes the real one.

import AppKit
import Darwin
import DiskArbitration
import Foundation
import Security

/// A copy of the app found on disk, as its own Info.plist describes it.
struct InstallCopy: Equatable {
    let url: URL
    let identifier: String
    let version: String
    let build: String

    var name: String { url.deletingPathExtension().lastPathComponent }
    var versionWords: String { "\(version) (build \(build))" }
}

/// What stands in the way of a move, or how it ended badly. Nothing was changed unless the message says what was.
enum InstallProblem: Equatable {
    case notOffered
    case busy
    case folderIsNotAFolder(String)
    case somethingElseThere(String)
    case running(String)
    case appeared(String)
    case changed
    case otherDisk
    case noPermission
    case copyIncomplete(String)
    case swappedNotBack(String, String)
    case notTrashed(String, String)
    case failed(String)

    var message: String {
        switch self {
        case .notOffered:
            return "MeedyaMuxer can only move itself when it is opened from directly inside the Applications folder. Nothing was changed."
        case .busy:
            return "MeedyaMuxer has started other work meanwhile, so it was not moved. Nothing was changed."
        case .folderIsNotAFolder(let path):
            return "\(path) is not an ordinary folder (it is a file or a link, or on another disk). Nothing was changed."
        case .somethingElseThere(let path):
            return "Something other than MeedyaMuxer is already at \(path). Nothing was changed."
        case .running(let path):
            return "The copy at \(path) is open. Quit it and try again. Nothing was changed."
        case .appeared(let path):
            return "Something appeared at \(path) while the move was being made. Nothing was changed."
        case .changed:
            return "The copies changed while you were deciding. Nothing was changed. Try again."
        case .otherDisk:
            return "The MeedyaSuite folder is on another disk, so MeedyaMuxer cannot move itself there. Nothing was changed."
        case .noPermission:
            return "Your account cannot change the Applications folder. An administrator can move MeedyaMuxer into the "
                + "MeedyaSuite folder in the Finder. Nothing was changed."
        case .copyIncomplete(let reason):
            return "MeedyaMuxer could not be copied completely (\(reason)). Nothing was installed. " + InstallPlace.usualWay
        case .swappedNotBack(let first, let second):
            return "The copies at \(first) and \(second) changed places and could not be put back. Both are still there; "
                + "nothing was deleted."
        case .notTrashed(let name, let reason):
            return "\"\(name)\" could not be put in the Trash (\(reason)). It is where it was."
        case .failed(let reason):
            return "MeedyaMuxer could not be moved: \(reason). Nothing was changed."
        }
    }
}

/// What a move would meet.
enum InstallSituation: Equatable {
    /// Nothing is at the new place.
    case move
    /// An older copy, or the same version, is there. It is replaced only if the person chooses.
    case older(InstallCopy)
    /// A newer copy is there. It is never replaced.
    case newer(InstallCopy)
    case refuse(InstallProblem)
}

enum InstallResult: Equatable {
    case moved
    /// The older copy was replaced. When it could not be put in the Trash it is still on disk, at the URL given.
    case replaced(leftAt: URL?)
    /// An older copy is there and the person has not chosen to replace that one.
    case needsChoice(InstallCopy)
    case newer(InstallCopy)
    case failed(InstallProblem)
}

/// The parts of the system a move uses, so that a test can make them fail.
struct InstallSystem {
    /// `renamex_np`: 0, or the error number.
    var rename: (_ from: String, _ to: String, _ flags: UInt32) -> Int32
    /// Put an item in the Trash. It is never deleted.
    var trash: (URL) throws -> Void
    /// True when some other process is running the app at this place.
    var isRunning: (URL) -> Bool

    /// Whether the bundle is this team's notarised app, complete: every file sealed by the signature.
    var signed: (URL) -> Bool = { _ in false }
    /// Whether the volume holding a place cannot be written to (a disk image, or where macOS runs a download from).
    var readOnly: (URL) -> Bool = { _ in false }
    /// Copy a bundle as it is, with its links, permissions and attributes. The destination does not exist yet.
    var copy: (_ from: URL, _ to: URL) throws -> Void = { _, _ in throw CocoaError(.featureUnsupported) }
    /// A new, empty folder on the disk of `suite` to build a copy in, outside Applications where possible.
    var stageFolder: (_ suite: URL) throws -> URL = { _ in throw CocoaError(.featureUnsupported) }
    /// Remove the quarantine attribute from a bundle's folder, and from nothing inside it.
    var releaseQuarantine: (URL) throws -> Void = { _ in throw CocoaError(.featureUnsupported) }

    static var live: InstallSystem {
        InstallSystem(
            rename: { from, to, flags in renamex_np(from, to, flags) == 0 ? 0 : errno },
            trash: { try FileManager.default.trashItem(at: $0, resultingItemURL: nil) },
            isRunning: { url in
                let wanted = url.resolvingSymlinksInPath().path
                return InstallPlace.identifiers.flatMap { NSRunningApplication.runningApplications(withBundleIdentifier: $0) }
                    .contains { $0.processIdentifier != getpid() && $0.bundleURL?.resolvingSymlinksInPath().path == wanted }
            },
            signed: InstallPlace.isSignedAndNotarised,
            readOnly: { (try? $0.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true },
            copy: InstallPlace.ditto,
            stageFolder: { suite in
                try FileManager.default.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: suite,
                                            create: true)
            },
            releaseQuarantine: InstallPlace.releaseFromQuarantine)
    }
}

enum InstallPlace {
    /// The real Applications folder. Tests never use it.
    static let applications = URL(fileURLWithPath: "/Applications", isDirectory: true)
    static let folderName = "MeedyaSuite"
    static let appName = "MeedyaMuxer.app"
    /// The setting kept when the person ticks "Don't ask again".
    static let declinedKey = "install.dontOfferMove"
    static var identifiers: [String] { [AppIdentity.bundleID] + AppIdentity.previousBundleIDs }

    /// The team that signs the app, and what a copy must prove before it is installed or offered an install.
    static let requirement = "anchor apple generic and certificate leaf[subject.OU] = \"Y5XK559SV9\" and notarized"
    static let usualWay = "You can also install it the usual way: drag MeedyaMuxer onto Applications in the Finder, "
        + "open it from there, and it offers to move into the MeedyaSuite folder."
    /// The copies the person chose to keep in Applications, so that they are not asked about at every launch.
    static let keptKey = "install.keptCopies"

    static func isSignedAndNotarised(_ url: URL) -> Bool {
        var code: SecStaticCode?, wanted: SecRequirement?
        guard SecStaticCodeCreateWithPath(url as CFURL, [], &code) == errSecSuccess, let code,
              SecRequirementCreateWithString(requirement as CFString, [], &wanted) == errSecSuccess else { return false }
        let flags = SecCSFlags(rawValue: kSecCSStrictValidate | kSecCSCheckAllArchitectures | kSecCSCheckNestedCode)
        return SecStaticCodeCheckValidity(code, flags, wanted) == errSecSuccess
    }

    /// Remove the quarantine attribute from this folder and from nothing inside it, with the documented interface.
    static func releaseFromQuarantine(_ url: URL) throws {
        var place = url
        var values = URLResourceValues()
        values.quarantineProperties = nil
        try place.setResourceValues(values)
    }

    /// Apple's own copy tool for bundles. No option that would drop attributes: the copy starts as an exact copy.
    static func ditto(_ from: URL, _ to: URL) throws {
        let tool = Process()
        tool.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
        tool.arguments = [from.path, to.path]
        let errors = Pipe()
        tool.standardError = errors
        try tool.run()
        let said = errors.fileHandleForReading.readDataToEndOfFile()
        tool.waitUntilExit()
        guard tool.terminationStatus == 0 else {
            throw NSError(domain: "ditto", code: Int(tool.terminationStatus),
                          userInfo: [NSLocalizedDescriptionKey: String(decoding: said, as: UTF8.self)])
        }
    }

    /// Where this copy of the app is, which decides what can be offered.
    enum Where: Equatable {
        case suite
        /// Directly inside Applications: moved with a rename (D-140).
        case applications
        /// A build in a source checkout, or one that is not this team's notarised app: never offered anything.
        case development
        /// On a read-only volume or another disk: installed as a checked copy.
        case copyFrom
        /// Elsewhere on the same writable disk: moved with a rename.
        case moveFrom
    }

    static func place(of bundle: URL, applications: URL, system: InstallSystem) -> Where {
        let parent = path(bundle.deletingLastPathComponent())
        if parent == path(folder(in: applications)) { return .suite }
        if parent == path(applications), canOffer(bundle: bundle, applications: applications) { return .applications }
        guard read(bundle) != nil, !insideSource(bundle), system.signed(bundle) else { return .development }
        if system.readOnly(bundle) { return .copyFrom }
        var existing = applications
        if let suite = look(folder(in: applications)) {
            guard isFolder(suite) else { return .development }
            existing = folder(in: applications)
        }
        guard let here = look(bundle), let there = look(existing) else { return .development }
        if here.st_dev != there.st_dev { return .copyFrom }
        // A translocated or mounted place that is not read-only is still never moved out of.
        return parent == path(applications) || bundle.path.contains("/AppTranslocation/") || bundle.path.hasPrefix("/Volumes/")
            ? .copyFrom : .moveFrom
    }

    /// Whether some folder above the bundle holds a .git, as a source checkout and its build folder do.
    static func insideSource(_ bundle: URL) -> Bool {
        var folder = URL(fileURLWithPath: path(bundle)).deletingLastPathComponent()
        while folder.path != "/" {
            if look(folder.appendingPathComponent(".git")) != nil { return true }
            folder = folder.deletingLastPathComponent()
        }
        return false
    }

    static func folder(in applications: URL) -> URL { applications.appendingPathComponent(folderName, isDirectory: true) }
    static func target(in applications: URL) -> URL { folder(in: applications).appendingPathComponent(appName, isDirectory: true) }

    private static func path(_ url: URL) -> String {
        var text = url.standardizedFileURL.path
        while text.count > 1 && text.hasSuffix("/") { text.removeLast() }
        return text
    }

    /// What is at a place, without following a link. Nil when there is nothing.
    private static func look(_ url: URL) -> stat? {
        var found = stat()
        return lstat(path(url), &found) == 0 ? found : nil
    }

    private static func isFolder(_ found: stat) -> Bool { found.st_mode & S_IFMT == S_IFDIR }

    /// A copy of the app at a place: a real folder (not a link) whose Info.plist names the app, now or earlier. The
    /// file is read each time, as the answer must be about what is there now.
    static func read(_ url: URL) -> InstallCopy? {
        guard let found = look(url), isFolder(found),
              let data = try? Data(contentsOf: url.appendingPathComponent("Contents/Info.plist")),
              let list = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any],
              let identifier = list["CFBundleIdentifier"] as? String, identifiers.contains(identifier) else { return nil }
        return InstallCopy(url: url, identifier: identifier, version: list["CFBundleShortVersionString"] as? String ?? "",
                           build: list["CFBundleVersion"] as? String ?? "")
    }

    private static func numbers(_ copy: InstallCopy) -> [Int]? {
        let version = copy.version.split(separator: ".", omittingEmptySubsequences: false).map { Int($0) }
        guard !version.isEmpty, !version.contains(nil), let build = Int(copy.build) else { return nil }
        var parts = version.compactMap { $0 }
        while parts.count < 4 { parts.append(0) }
        return parts + [build]
    }

    /// Whether the first copy is newer than the second; nil when either does not say clearly.
    static func isNewer(_ first: InstallCopy, than second: InstallCopy) -> Bool? {
        guard let one = numbers(first), let two = numbers(second) else { return nil }
        return two.lexicographicallyPrecedes(one)
    }

    /// Whether the app at `bundle` may be moved: it is one of ours, directly inside the Applications folder (so the
    /// person put it there with the Finder), not run from a translocated path or a disk image, and the MeedyaSuite
    /// folder is an ordinary folder on the same disk, or is not there yet.
    static func canOffer(bundle: URL, applications: URL) -> Bool {
        let place = path(bundle)
        guard path(bundle.deletingLastPathComponent()) == path(applications), !place.contains("/AppTranslocation/"),
              !place.hasPrefix("/Volumes/"), read(bundle) != nil else { return false }
        guard let suite = look(folder(in: applications)) else { return true }
        return isFolder(suite) && suite.st_dev == look(bundle)?.st_dev
    }

    /// Whether to ask at launch.
    static func offer(bundle: URL, applications: URL, declined: Bool) -> Bool {
        !declined && canOffer(bundle: bundle, applications: applications)
    }

    static func plan(bundle: URL, applications: URL) -> InstallSituation {
        guard canOffer(bundle: bundle, applications: applications) else {
            if let suite = look(folder(in: applications)), !isFolder(suite) || suite.st_dev != look(bundle)?.st_dev {
                return .refuse(.folderIsNotAFolder(path(folder(in: applications))))
            }
            return .refuse(.notOffered)
        }
        return targetSituation(bundle: bundle, applications: applications)
    }

    /// What is at the new place.
    static func targetSituation(bundle: URL, applications: URL) -> InstallSituation {
        if let suite = look(folder(in: applications)), !isFolder(suite) {
            return .refuse(.folderIsNotAFolder(path(folder(in: applications))))
        }
        let place = target(in: applications)
        guard look(place) != nil else { return .move }
        guard let there = read(place), let here = read(bundle), let newer = isNewer(there, than: here) else {
            return .refuse(.somethingElseThere(path(place)))
        }
        return newer ? .newer(there) : .older(there)
    }

    /// The situation for whatever can be offered from where the app is.
    static func situation(bundle: URL, applications: URL, system: InstallSystem) -> InstallSituation {
        switch place(of: bundle, applications: applications, system: system) {
        case .applications: return plan(bundle: bundle, applications: applications)
        case .copyFrom, .moveFrom: return targetSituation(bundle: bundle, applications: applications)
        case .suite, .development: return .refuse(.notOffered)
        }
    }

    private static func problem(_ number: Int32, at place: URL) -> InstallProblem {
        switch number {
        case EEXIST, ENOTEMPTY: return .appeared(path(place))
        case EXDEV: return .otherDisk
        case EACCES, EPERM, EROFS: return .noPermission
        default: return .failed(String(cString: strerror(number)))
        }
    }

    /// Move the app into the MeedyaSuite folder. The situation is looked at again now. `replacing` is the older copy the
    /// person chose to replace; without it, or if another copy is there by now, nothing is replaced.
    static func move(bundle: URL, applications: URL, replacing: InstallCopy?, system: InstallSystem) -> InstallResult {
        let where_ = place(of: bundle, applications: applications, system: system)
        let situation = where_ == .moveFrom ? targetSituation(bundle: bundle, applications: applications)
            : plan(bundle: bundle, applications: applications)
        if case .refuse(let reason) = situation { return .failed(reason) }
        if case .newer(let copy) = situation { return .newer(copy) }
        if system.isRunning(bundle) { return .failed(.running(path(bundle))) }
        let suite = folder(in: applications), place = target(in: applications)

        if case .older(let there) = situation {
            guard let replacing else { return .needsChoice(there) }
            guard replacing == there else { return .failed(.changed) }
            if system.isRunning(place) { return .failed(.running(path(place))) }
            // The two change places in one step, so there is never a moment with only part of an app.
            let number = system.rename(path(bundle), path(place), UInt32(RENAME_SWAP))
            guard number == 0 else { return .failed(problem(number, at: place)) }
            let old = read(bundle)
            guard let old, old.identifier == there.identifier, old.version == there.version, old.build == there.build else {
                // Not what was agreed to: put both back.
                let back = system.rename(path(bundle), path(place), UInt32(RENAME_SWAP))
                return .failed(back == 0 ? .changed : .swappedNotBack(path(bundle), path(place)))
            }
            do {
                try system.trash(bundle)
                return .replaced(leftAt: nil)
            } catch {
                return .replaced(leftAt: bundle)
            }
        }

        guard replacing == nil else { return .failed(.changed) }
        var made = false
        if look(suite) == nil {
            if mkdir(path(suite), 0o775) == 0 {
                made = true
                // As the Applications folder is, so that other administrators can add suite apps. mkdir's mode is cut by
                // the umask. A folder that was already there is never changed.
                _ = chmod(path(suite), 0o775)
            } else if errno != EEXIST {
                return .failed(problem(errno, at: suite))
            }
        }
        // RENAME_EXCL: fails rather than writes over anything that appeared since the look.
        let number = system.rename(path(bundle), path(place), UInt32(RENAME_EXCL))
        guard number == 0 else {
            // Only an empty folder made a moment ago can be removed this way.
            if made { _ = rmdir(path(suite)) }
            return .failed(problem(number, at: place))
        }
        return .moved
    }

    private static func identity(_ url: URL) -> [String]? {
        guard let data = try? Data(contentsOf: url.appendingPathComponent("Contents/Info.plist")),
              let list = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any]
        else { return nil }
        return ["CFBundleIdentifier", "CFBundleShortVersionString", "CFBundleVersion", "MacRemuxBuildID"]
            .map { list[$0] as? String ?? "" }
    }

    /// Why the staged copy is not the running app, complete and signed, or nil.
    private static func whyNot(_ copy: URL, matches bundle: URL, system: InstallSystem) -> String? {
        guard system.signed(copy) else { return "the copy's signature or notarisation does not check" }
        guard let one = identity(copy), let two = identity(bundle), one == two else {
            return "the copy is not the same version and build"
        }
        let ticket = "Contents/CodeResources"
        guard (try? Data(contentsOf: copy.appendingPathComponent(ticket)))
                == (try? Data(contentsOf: bundle.appendingPathComponent(ticket))) else {
            return "the copy's notarisation ticket differs"
        }
        return nil
    }

    /// Remove this run's own unfinished copy, and nothing else: it must still be the very item that was staged.
    private static func removeOwnCopy(_ copy: URL, made: stat) {
        guard let there = look(copy), there.st_dev == made.st_dev, there.st_ino == made.st_ino else { return }
        try? FileManager.default.removeItem(at: copy)
    }

    /// Install by copying, where the app cannot simply be moved. The copy is made outside Applications, checked,
    /// released from quarantine on its bundle folder only, and renamed into place in one step.
    static func install(bundle: URL, applications: URL, replacing: InstallCopy?, system: InstallSystem) -> InstallResult {
        guard place(of: bundle, applications: applications, system: system) == .copyFrom else { return .failed(.notOffered) }
        let situation = targetSituation(bundle: bundle, applications: applications)
        if case .refuse(let reason) = situation { return .failed(reason) }
        if case .newer(let copy) = situation { return .newer(copy) }
        let suite = folder(in: applications), place = target(in: applications)
        var older: InstallCopy?
        if case .older(let there) = situation {
            guard let replacing else { return .needsChoice(there) }
            guard replacing == there else { return .failed(.changed) }
            if system.isRunning(place) { return .failed(.running(path(place))) }
            older = there
        } else if replacing != nil {
            return .failed(.changed)
        }

        var madeSuite = false
        if look(suite) == nil {
            if mkdir(path(suite), 0o775) == 0 {
                madeSuite = true
                _ = chmod(path(suite), 0o775)
            } else if errno != EEXIST {
                return .failed(problem(errno, at: suite))
            }
        }
        var stage: URL?
        var staged: (URL, stat)?
        /// Take away only what this run made: its unfinished copy, then its empty folders.
        func clean() {
            if let (copy, made) = staged { removeOwnCopy(copy, made: made) }
            if let stage { _ = rmdir(path(stage)) }
        }
        func fail(_ reason: InstallProblem) -> InstallResult {
            clean()
            if madeSuite { _ = rmdir(path(suite)) }
            return .failed(reason)
        }

        do {
            var folder = try system.stageFolder(suite)
            if look(folder)?.st_dev != look(suite)?.st_dev {
                _ = rmdir(path(folder))
                folder = suite.appendingPathComponent(".MeedyaMuxer-install-\(UUID().uuidString)", isDirectory: true)
                guard mkdir(path(folder), 0o700) == 0 else { return fail(problem(errno, at: folder)) }
            }
            stage = folder
        } catch {
            return fail(.failed(error.localizedDescription))
        }
        let copy = stage!.appendingPathComponent(appName, isDirectory: true)
        do {
            try system.copy(bundle, copy)
        } catch {
            // Whatever part was made is this run's own.
            if let made = look(copy) { staged = (copy, made) }
            return fail(.copyIncomplete(error.localizedDescription))
        }
        guard let made = look(copy) else { return fail(.copyIncomplete("it is not there")) }
        staged = (copy, made)
        if let why = whyNot(copy, matches: bundle, system: system) { return fail(.copyIncomplete(why)) }
        // Only now, and only on the copy's folder: without this macOS would run the copy from a temporary place each
        // time. The files inside keep their quarantine, as after a drag in the Finder.
        if getxattr(path(copy), "com.apple.quarantine", nil, 0, 0, XATTR_NOFOLLOW) >= 0 {
            do {
                try system.releaseQuarantine(copy)
            } catch {
                return fail(.copyIncomplete(error.localizedDescription))
            }
        }
        if let older {
            let number = system.rename(path(copy), path(place), UInt32(RENAME_SWAP))
            guard number == 0 else { return fail(problem(number, at: place)) }
            // The older copy is now at the staged path. It is never removed: it goes to the Trash, or stays.
            staged = nil
            guard let old = read(copy), old.identifier == older.identifier, old.version == older.version,
                  old.build == older.build else {
                let back = system.rename(path(copy), path(place), UInt32(RENAME_SWAP))
                guard back == 0 else { return .failed(.swappedNotBack(path(copy), path(place))) }
                staged = (copy, made)
                return fail(.changed)
            }
            do {
                try system.trash(copy)
                clean()
                return .replaced(leftAt: nil)
            } catch {
                return .replaced(leftAt: copy)
            }
        }
        let number = system.rename(path(copy), path(place), UInt32(RENAME_EXCL))
        guard number == 0 else { return fail(problem(number, at: place)) }
        staged = nil
        clean()
        return .moved
    }

    /// The disk image to offer to eject, or nil. `mountedFrom` is what the bundle's mount says it was made from (an
    /// unsupported hint for the place macOS runs a download from), so everything about it is checked again.
    static func ejectCandidate(bundle: URL, mountedFrom: String?, volumes: URL, isDiskImage: (URL) -> Bool) -> URL? {
        let root = path(volumes) + "/"
        let from = [path(bundle), mountedFrom ?? ""].first { $0.hasPrefix(root) }
        guard let from, let name = from.dropFirst(root.count).split(separator: "/").first, name != ".." else { return nil }
        let volume = URL(fileURLWithPath: root + name, isDirectory: true)
        let there = volume.appendingPathComponent(appName, isDirectory: true)
        guard let one = identity(there), let two = identity(bundle), one == two, read(there) != nil,
              isDiskImage(volume) else { return nil }
        return volume
    }

    static func mountedFrom(_ url: URL) -> String? {
        var found = statfs()
        guard statfs(url.path, &found) == 0 else { return nil }
        return withUnsafeBytes(of: &found.f_mntfromname) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }

    static func isDiskImage(_ volume: URL) -> Bool {
        guard let session = DASessionCreate(nil),
              let disk = DADiskCreateFromVolumePath(nil, session, volume as CFURL),
              let description = DADiskCopyDescription(disk) as? [String: Any] else { return false }
        return description[kDADiskDescriptionDeviceProtocolKey as String] as? String == "Disk Image"
    }

    /// What the copy just opened finds about itself, from what the copy that installed it passed on.
    enum Arrival: Equatable {
        /// Not opened by an install.
        case none
        /// Running from where it was installed; the disk image to eject, if the person left that ticked.
        case installed(eject: URL?)
        /// macOS ran it from somewhere else: say how to finish with the Finder, and offer no install.
        case elsewhere(installedAt: String)
    }

    static let installedToVariable = "MEEDYA_INSTALLED_TO"
    static let installedByVariable = "MEEDYA_INSTALLED_BY"
    static let ejectVariable = "MEEDYA_EJECT"

    static func arrival(bundle: URL, environment: [String: String]) -> Arrival {
        guard let wanted = environment[installedToVariable], !wanted.isEmpty else { return .none }
        guard path(URL(fileURLWithPath: wanted)) == path(bundle) else { return .elsewhere(installedAt: wanted) }
        return .installed(eject: environment[ejectVariable].map { URL(fileURLWithPath: $0, isDirectory: true) })
    }

    static func elsewhereWords(installedAt: String) -> String {
        "MeedyaMuxer is installed at \(installedAt), but macOS opened it from a temporary place. To finish, quit "
            + "MeedyaMuxer, open the MeedyaMuxer disk image (or your download) and drag MeedyaMuxer onto Applications in "
            + "the Finder; when you open it from there, it moves into the MeedyaSuite folder and replaces this copy (the "
            + "replaced copy goes to the Trash)."
    }

    private static func keptEntry(_ copy: InstallCopy) -> String { "\(path(copy.url))|\(copy.identifier)|\(copy.build)" }

    static func isKept(_ copy: InstallCopy, store: SettingsStore) -> Bool {
        (store.object(forKey: keptKey) as? [String] ?? []).contains(keptEntry(copy))
    }

    static func keep(_ copy: InstallCopy, store: SettingsStore) {
        let kept = store.object(forKey: keptKey) as? [String] ?? []
        if !kept.contains(keptEntry(copy)) { store.set(kept + [keptEntry(copy)], forKey: keptKey) }
    }

    /// Other copies of the app directly inside the Applications folder, found by what they are, not by their names.
    static func oldCopies(in applications: URL, otherThan running: URL) -> [InstallCopy] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: path(applications))) ?? []
        return names.sorted().filter { $0.hasSuffix(".app") }
            .map { applications.appendingPathComponent($0, isDirectory: true) }
            .filter { path($0) != path(running) }
            .compactMap(read)
    }

    /// Put another copy in the Trash, after the person said yes. It is checked again first.
    static func trashOldCopy(_ copy: InstallCopy, applications: URL, running: URL, system: InstallSystem) -> InstallProblem? {
        guard path(copy.url.deletingLastPathComponent()) == path(applications), path(copy.url) != path(running),
              read(copy.url) == copy else { return .changed }
        if system.isRunning(copy.url) { return .running(path(copy.url)) }
        do {
            try system.trash(copy.url)
            return nil
        } catch {
            return .notTrashed(copy.name, error.localizedDescription)
        }
    }
}

/// The questions the move asks. The app shows them as alerts; a test answers them from a list.
@MainActor
protocol InstallQuestions {
    /// Asked again just before anything is moved: false when the app has taken on work since the question was put.
    func mayMoveNow() -> Bool
    /// "Move" or "Keep Here", and whether "Don't ask again" was ticked.
    func offerMove(to target: URL, mayStopAsking: Bool) -> (move: Bool, stopAsking: Bool)
    /// "Install" or "Not Now", "Don't ask again", and, where a disk image can be ejected, whether to eject it.
    func offerInstall(to target: URL, mayStopAsking: Bool, eject: URL?) -> (install: Bool, stopAsking: Bool, eject: Bool)
    func olderCopyThere(_ there: InstallCopy, running: InstallCopy) -> InstallFlow.OlderChoice
    /// True to open the newer copy.
    func newerCopyThere(_ there: InstallCopy) -> Bool
    /// True to put the other copy in the Trash.
    func trashOtherCopy(_ copy: InstallCopy) -> Bool
    func report(_ problem: InstallProblem, bundle: URL)
    func reportOldCopyLeft(at url: URL)
}

enum InstallFlow {
    enum OlderChoice { case replace, open, cancel }

    struct Outcome: Equatable {
        /// The copy to open before quitting this one, or nil to carry on as before.
        var open: URL?
        /// True when this copy of the app is no longer where it was started from.
        var moved = false
        /// What the copy to open is told, after an install.
        var environment: [String: String] = [:]
    }

    /// Ask, move or install as agreed, then ask about other copies. `asked` is true when the person asked for it
    /// (Settings), so "Don't ask again" does not stop it. `eject` is the disk image that could be ejected afterwards.
    @MainActor
    static func run(bundle: URL, applications: URL, asked: Bool, store: SettingsStore, system: InstallSystem,
                    questions: InstallQuestions, eject: URL? = nil) -> Outcome {
        let declined = store.object(forKey: InstallPlace.declinedKey) as? Bool ?? false
        let place = InstallPlace.place(of: bundle, applications: applications, system: system)
        if place == .suite {
            // Nothing to move; copies left directly in Applications are still offered for the Trash.
            if asked { questions.report(.notOffered, bundle: bundle) }
            askAboutOtherCopies(here: bundle, applications: applications, ignoringKept: asked, store: store,
                                system: system, questions: questions)
            return Outcome()
        }
        guard place != .development, !declined || asked, let running = InstallPlace.read(bundle) else {
            if asked { questions.report(.notOffered, bundle: bundle) }
            return Outcome()
        }
        let target = InstallPlace.target(in: applications)
        var wanted = false, ejecting = false
        if place == .applications {
            let answer = questions.offerMove(to: target, mayStopAsking: !asked)
            if answer.stopAsking { store.set(true, forKey: InstallPlace.declinedKey) }
            wanted = answer.move
        } else {
            let answer = questions.offerInstall(to: target, mayStopAsking: !asked, eject: place == .copyFrom ? eject : nil)
            if answer.stopAsking { store.set(true, forKey: InstallPlace.declinedKey) }
            wanted = answer.install
            ejecting = answer.eject && place == .copyFrom && eject != nil
        }
        var open: URL?
        var moved = false
        var environment: [String: String] = [:]
        if wanted {
            var replacing: InstallCopy?
            var go = true
            switch InstallPlace.situation(bundle: bundle, applications: applications, system: system) {
            case .move:
                break
            case .older(let there):
                switch questions.olderCopyThere(there, running: running) {
                case .replace: replacing = there
                case .open: go = false; open = target
                case .cancel: go = false
                }
            case .newer(let there):
                go = false
                if questions.newerCopyThere(there) { open = target }
            case .refuse(let reason):
                go = false
                questions.report(reason, bundle: bundle)
            }
            if go && !questions.mayMoveNow() {
                go = false
                questions.report(.busy, bundle: bundle)
            }
            if go {
                let result = place == .copyFrom
                    ? InstallPlace.install(bundle: bundle, applications: applications, replacing: replacing, system: system)
                    : InstallPlace.move(bundle: bundle, applications: applications, replacing: replacing, system: system)
                var done = false
                switch result {
                case .moved:
                    done = true
                case .replaced(let left):
                    done = true
                    if let left { questions.reportOldCopyLeft(at: left) }
                case .needsChoice:
                    questions.report(.changed, bundle: bundle)
                case .newer(let there):
                    if questions.newerCopyThere(there) { open = target }
                case .failed(let reason):
                    questions.report(reason, bundle: bundle)
                }
                if done {
                    open = target
                    // A copy leaves this one where it was; a move does not.
                    moved = place != .copyFrom
                    if place != .applications {
                        environment = [InstallPlace.installedToVariable: target.path,
                                       InstallPlace.installedByVariable: String(getpid())]
                        if ejecting, let eject { environment[InstallPlace.ejectVariable] = eject.path }
                    }
                }
            }
        }
        // Other copies, such as one under an earlier name. From Applications, as D-140; elsewhere, the installed copy
        // asks when it opens.
        if place == .applications {
            askAboutOtherCopies(here: moved ? target : bundle, applications: applications, ignoringKept: asked,
                                store: store, system: system, questions: questions)
        }
        return Outcome(open: open, moved: moved, environment: environment)
    }

    /// Asked one by one; keeping is the answer unless they say yes, and a kept copy is not asked about again until a
    /// different build is at its place.
    @MainActor
    static func askAboutOtherCopies(here: URL, applications: URL, ignoringKept: Bool, store: SettingsStore,
                                    system: InstallSystem, questions: InstallQuestions) {
        for copy in InstallPlace.oldCopies(in: applications, otherThan: here)
        where ignoringKept || !InstallPlace.isKept(copy, store: store) {
            if questions.trashOtherCopy(copy) {
                if let reason = InstallPlace.trashOldCopy(copy, applications: applications, running: here, system: system) {
                    questions.report(reason, bundle: copy.url)
                }
            } else {
                InstallPlace.keep(copy, store: store)
            }
        }
    }
}
