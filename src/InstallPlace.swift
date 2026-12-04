// Move the app into the MeedyaSuite folder in Applications, when the person asks for it (D-140).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The rules, the move and the order of the questions are here, with no window, so that a test can run them on a made-up
// Applications folder. What is never done: write over anything without the person's choice, delete an app (an old copy
// goes to the Trash, and only after a yes), change a folder the app did not make, or follow a link named MeedyaSuite.
// Every function is given the Applications folder; only the running app passes the real one.

import AppKit
import Darwin
import Foundation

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

    static var live: InstallSystem {
        InstallSystem(
            rename: { from, to, flags in renamex_np(from, to, flags) == 0 ? 0 : errno },
            trash: { try FileManager.default.trashItem(at: $0, resultingItemURL: nil) },
            isRunning: { url in
                let wanted = url.resolvingSymlinksInPath().path
                return InstallPlace.identifiers.flatMap { NSRunningApplication.runningApplications(withBundleIdentifier: $0) }
                    .contains { $0.processIdentifier != getpid() && $0.bundleURL?.resolvingSymlinksInPath().path == wanted }
            })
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
        let place = target(in: applications)
        guard look(place) != nil else { return .move }
        guard let there = read(place), let here = read(bundle), let newer = isNewer(there, than: here) else {
            return .refuse(.somethingElseThere(path(place)))
        }
        return newer ? .newer(there) : .older(there)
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
        let situation = plan(bundle: bundle, applications: applications)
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
    }

    /// Ask, move as agreed, then ask about other copies. `asked` is true when the person asked for the move (Settings),
    /// so "Don't ask again" does not stop it.
    @MainActor
    static func run(bundle: URL, applications: URL, asked: Bool, store: SettingsStore, system: InstallSystem,
                    questions: InstallQuestions) -> Outcome {
        let declined = store.object(forKey: InstallPlace.declinedKey) as? Bool ?? false
        guard InstallPlace.offer(bundle: bundle, applications: applications, declined: declined && !asked),
              let running = InstallPlace.read(bundle) else {
            if asked { questions.report(.notOffered, bundle: bundle) }
            return Outcome()
        }
        let target = InstallPlace.target(in: applications)
        let answer = questions.offerMove(to: target, mayStopAsking: !asked)
        if answer.stopAsking { store.set(true, forKey: InstallPlace.declinedKey) }
        var open: URL?
        var moved = false
        if answer.move {
            var replacing: InstallCopy?
            var go = true
            switch InstallPlace.plan(bundle: bundle, applications: applications) {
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
                switch InstallPlace.move(bundle: bundle, applications: applications, replacing: replacing, system: system) {
                case .moved:
                    moved = true
                case .replaced(let left):
                    moved = true
                    if let left { questions.reportOldCopyLeft(at: left) }
                case .needsChoice:
                    questions.report(.changed, bundle: bundle)
                case .newer(let there):
                    if questions.newerCopyThere(there) { open = target }
                case .failed(let reason):
                    questions.report(reason, bundle: bundle)
                }
                if moved { open = target }
            }
        }
        // Other copies, such as one under an earlier name. Asked one by one; keeping is the answer unless they say yes.
        let here = moved ? target : bundle
        for copy in InstallPlace.oldCopies(in: applications, otherThan: here) where questions.trashOtherCopy(copy) {
            if let reason = InstallPlace.trashOldCopy(copy, applications: applications, running: here, system: system) {
                questions.report(reason, bundle: copy.url)
            }
        }
        return Outcome(open: open, moved: moved)
    }
}
