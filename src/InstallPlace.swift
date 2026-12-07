// Move or install the app into the MeedyaSuite folder in Applications, when the person asks for it (D-140, D-145).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The rules, the move, the copy and the order of the questions are here, with no window, so that a test can run them on
// a made-up Applications folder. What is never done: write over anything without the person's choice, delete an app (an
// old copy goes to the Trash, and only after a yes; only this run's own unfinished copy is ever removed), change a folder
// the app did not make, follow a link named MeedyaSuite, or change quarantine anywhere but on the bundle folder of a
// copy that has been checked.
// Every function is given the Applications folder; only the running app passes the real one.
//
// How the file fits the project: MacRemuxHelperApp.swift builds an InstallSystem.live and an object that answers the
// InstallQuestions protocol (the alert windows), and calls InstallFlow.run at launch and from Settings. The file has
// four layers, from the bottom up: small value types (InstallCopy, InstallProblem, InstallSituation, InstallResult),
// InstallSystem (the operating-system services, replaceable by a test), InstallPlace (the rules and the two ways of
// putting the app in place: a rename-based move, and a checked copy), and InstallFlow (the order of the questions).
// tests/install_place_check.swift builds this very file against a made-up folder and a fake InstallSystem, and
// tests/test_install_place.py also reads this file as plain text and pins some wording and ordering, so the safety rules
// above cannot be loosened by accident.
// Decisions: D-140 (move into the MeedyaSuite folder from directly inside Applications) and D-145 (install from a disk
// image or another place by a checked copy). Language guide: https://docs.swift.org/swift-book/documentation/the-swift-programming-language/

// AppKit gives NSRunningApplication, used to see whether another process has a copy of the app open.
import AppKit
// Darwin is the C library: renamex_np, lstat, statfs, mkdir, chmod, rmdir, getxattr, strerror, getpid and the errno names.
import Darwin
// DiskArbitration tells what kind of disk a volume is, to recognise a mounted disk image.
// https://developer.apple.com/documentation/diskarbitration
import DiskArbitration
// Foundation gives URL, FileManager, Data, Process, Pipe and PropertyListSerialization.
import Foundation
// Security gives SecStaticCode, which checks a signature on disk without running the program.
import Security

/// A copy of the app found on disk, as its own Info.plist describes it.
///
/// Equatable, so "is this still the very copy the person was asked about?" is one `==` (the same bundle path, identifier,
/// version and build). Made only by `InstallPlace.read`.
struct InstallCopy: Equatable {
    // Where the .app folder is.
    let url: URL
    // CFBundleIdentifier from the Info.plist: the app's current bundle ID, or one of its earlier ones.
    let identifier: String
    // CFBundleShortVersionString, the marketing version such as 0.24.0; empty when the plist has none.
    let version: String
    // CFBundleVersion, the build number that only counts up (A18); empty when the plist has none.
    let build: String

    // The name the Finder shows: the file name with ".app" taken off. Used in messages.
    var name: String { url.deletingPathExtension().lastPathComponent }
    // Version and build in one phrase for the questions the person is asked.
    var versionWords: String { "\(version) (build \(build))" }
}

/// What stands in the way of a move, or how it ended badly. Nothing was changed unless the message says what was.
///
/// Each case is one reason; `message` gives the plain sentence shown to the person. Cases that carry text carry the path,
/// name or reason that goes into that sentence. See https://docs.swift.org/swift-book/documentation/the-swift-programming-language/enumerations/
enum InstallProblem: Equatable {
    // The app is not in a place it may offer to move itself from.
    case notOffered
    // The app has started other work meanwhile, so the move was held back.
    case busy
    // The MeedyaSuite place is a file, a link or on another disk; carries its path.
    case folderIsNotAFolder(String)
    // Something that is not this app is already at the destination; carries its path.
    case somethingElseThere(String)
    // A copy at this path is open in another process; carries the path.
    case running(String)
    // Something appeared at the destination between the check and the move; carries the path.
    case appeared(String)
    // The copy the person agreed to replace is no longer the one that is there.
    case changed
    // The destination is on a different disk, so a rename cannot be used.
    case otherDisk
    // The person's account may not change the Applications folder.
    case noPermission
    // The staged copy could not be completed or did not pass its checks; carries the reason.
    case copyIncomplete(String)
    // Two copies were swapped and could not be swapped back; carries both paths. Both are still on disk.
    case swappedNotBack(String, String)
    // The old copy could not be put in the Trash; carries its name and the reason.
    case notTrashed(String, String)
    // Any other error; carries the system's own wording.
    case failed(String)

    /// The plain sentence for this problem, for an alert or a report. Each says what state the person's folders were left in.
    var message: String {
        // One sentence per case; the compiler insists that every case is covered.
        switch self {
        // The app is not in a place from which it offers a move.
        case .notOffered:
            // Says where it may move itself from.
            return "MeedyaMuxer can only move itself when it is opened from directly inside the Applications folder. Nothing was changed."
        // Other work started while the question was on screen.
        case .busy:
            // Says it was held back.
            return "MeedyaMuxer has started other work meanwhile, so it was not moved. Nothing was changed."
        // The MeedyaSuite place is not an ordinary folder.
        case .folderIsNotAFolder(let path):
            // Names the path and why it is unusable.
            return "\(path) is not an ordinary folder (it is a file or a link, or on another disk). Nothing was changed."
        // Another app or file occupies the destination.
        case .somethingElseThere(let path):
            // Names the path.
            return "Something other than MeedyaMuxer is already at \(path). Nothing was changed."
        // The copy is open elsewhere.
        case .running(let path):
            // Asks the person to quit it first.
            return "The copy at \(path) is open. Quit it and try again. Nothing was changed."
        // Something appeared during the move.
        case .appeared(let path):
            // Names the path.
            return "Something appeared at \(path) while the move was being made. Nothing was changed."
        // The copy being replaced is not the one agreed.
        case .changed:
            // Asks the person to try again.
            return "The copies changed while you were deciding. Nothing was changed. Try again."
        // The suite folder is on another disk.
        case .otherDisk:
            // Explains why a rename is impossible.
            return "The MeedyaSuite folder is on another disk, so MeedyaMuxer cannot move itself there. Nothing was changed."
        // The account may not change the folder.
        case .noPermission:
            // The long sentence is joined with + across two lines only to keep the source lines short.
            return "Your account cannot change the Applications folder. An administrator can move MeedyaMuxer into the "
                + "MeedyaSuite folder in the Finder. Nothing was changed."
        // The staged copy failed.
        case .copyIncomplete(let reason):
            // usualWay points the person at the Finder route after a failed copy.
            return "MeedyaMuxer could not be copied completely (\(reason)). Nothing was installed. " + InstallPlace.usualWay
        // A swap could not be undone.
        case .swappedNotBack(let first, let second):
            // Names both paths and says both still exist.
            return "The copies at \(first) and \(second) changed places and could not be put back. Both are still there; "
                + "nothing was deleted."
        // The Trash refused the old copy.
        case .notTrashed(let name, let reason):
            // Names the copy; it stays where it was.
            return "\"\(name)\" could not be put in the Trash (\(reason)). It is where it was."
        // Any other error.
        case .failed(let reason):
            // Includes the system's reason.
            return "MeedyaMuxer could not be moved: \(reason). Nothing was changed."
        }
    }
}

/// What a move would meet.
///
/// The result of looking at the destination before acting. A decision is never made from this alone: the move looks again
/// at the moment it acts, because the folder can change while a question is on screen.
enum InstallSituation: Equatable {
    /// Nothing is at the new place.
    case move
    /// An older copy, or the same version, is there. It is replaced only if the person chooses.
    case older(InstallCopy)
    /// A newer copy is there. It is never replaced.
    case newer(InstallCopy)
    // The move is not allowed; carries the reason.
    case refuse(InstallProblem)
}

/// How an actual move or install ended: the situations above plus the outcomes that only exist after acting.
enum InstallResult: Equatable {
    // The app is now in the MeedyaSuite folder and nothing older was there.
    case moved
    /// The older copy was replaced. When it could not be put in the Trash it is still on disk, at the URL given.
    case replaced(leftAt: URL?)
    /// An older copy is there and the person has not chosen to replace that one.
    case needsChoice(InstallCopy)
    // A newer copy is already there, so nothing was done.
    case newer(InstallCopy)
    // Nothing was done, or it ended badly; carries the reason.
    case failed(InstallProblem)
}

/// The parts of the system a move uses, so that a test can make them fail.
///
/// A struct of closures (functions stored as values, https://docs.swift.org/swift-book/documentation/the-swift-programming-language/closures/).
/// The running app uses `InstallSystem.live`; tests pass fakes. The first three members have no default and must always
/// be given; the rest default to "no" or "throw", so a test that forgets one cannot pretend an action worked.
struct InstallSystem {
    /// `renamex_np`: 0, or the error number.
    // Takes two paths and a flags word, like the C call it wraps, and returns 0 or an errno value.
    var rename: (_ from: String, _ to: String, _ flags: UInt32) -> Int32
    /// Put an item in the Trash. It is never deleted.
    // May throw, so a Trash failure can be reported instead of hidden.
    var trash: (URL) throws -> Void
    /// True when some other process is running the app at this place.
    var isRunning: (URL) -> Bool

    /// Whether the bundle is this team's notarised app, complete: every file sealed by the signature.
    // Default answers no, so a fake system never says a copy is trusted by accident.
    var signed: (URL) -> Bool = { _ in false }
    /// Whether the volume holding a place cannot be written to (a disk image, or where macOS runs a download from).
    // Default answers "writable".
    var readOnly: (URL) -> Bool = { _ in false }
    /// Copy a bundle as it is, with its links, permissions and attributes. The destination does not exist yet.
    // Default throws, so a forgotten copier fails loudly.
    var copy: (_ from: URL, _ to: URL) throws -> Void = { _, _ in throw CocoaError(.featureUnsupported) }
    /// A new, empty folder on the disk of `suite` to build a copy in, outside Applications where possible.
    // Default throws, for the same reason.
    var stageFolder: (_ suite: URL) throws -> URL = { _ in throw CocoaError(.featureUnsupported) }
    /// Remove the quarantine attribute from a bundle's folder, and from nothing inside it.
    // Default throws, for the same reason.
    var releaseQuarantine: (URL) throws -> Void = { _ in throw CocoaError(.featureUnsupported) }

    /// The real system, used only by the running app. A source test checks that the test code never uses it.
    /// A computed property, so a fresh value is built on each use.
    static var live: InstallSystem {
        // Memberwise initialiser call with every closure filled in by the real function.
        InstallSystem(
            // renamex_np takes C strings (Swift turns the String values into them) and flags; it returns 0, or -1 with the reason in errno, which is turned into the error number here.
            rename: { from, to, flags in renamex_np(from, to, flags) == 0 ? 0 : errno },
            // FileManager.trashItem moves to the Trash and never deletes; $0 is the closure's one argument; the new Trash address is not needed (nil).
            trash: { try FileManager.default.trashItem(at: $0, resultingItemURL: nil) },
            // Asked whether some other process has the copy at this place open.
            isRunning: { url in
                // Resolve links first, so a link to the app and the app itself compare equal.
                let wanted = url.resolvingSymlinksInPath().path
                // For every bundle identifier the app has had, list the running apps that carry it...
                return InstallPlace.identifiers.flatMap { NSRunningApplication.runningApplications(withBundleIdentifier: $0) }
                    // ...and say yes if one is another process (not this one) whose bundle folder is the wanted place.
                    .contains { $0.processIdentifier != getpid() && $0.bundleURL?.resolvingSymlinksInPath().path == wanted }
            },
            // The signature check, defined below.
            signed: InstallPlace.isSignedAndNotarised,
            // Reads the volume's read-only flag; a failed read gives nil, and nil == true is false, so it counts as writable.
            readOnly: { (try? $0.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true },
            // The copier is Apple's ditto tool, wrapped below.
            copy: InstallPlace.ditto,
            // Makes a new empty folder on the same disk as the suite folder.
            stageFolder: { suite in
                // itemReplacementDirectory is the system's own temporary place for safe replacement; appropriateFor picks one on the same volume as `suite`, so the later rename stays on one disk.
                try FileManager.default.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: suite,
                                            create: true)
            },
            // The quarantine remover, defined below.
            releaseQuarantine: InstallPlace.releaseFromQuarantine)
    }
}

/// The rules and the steps of moving or installing the app, all as static functions (an enum with no cases is used only
/// as a name space, so it cannot be instantiated).
///
/// Every function takes the Applications folder as a parameter; only the running app passes the real one, so a test can
/// use a made-up folder. Never deletes an app: the only thing ever removed is this run's own unfinished copy.
enum InstallPlace {
    /// The real Applications folder. Tests never use it.
    // The one place the real folder is named; a source test counts that it appears exactly once in this file.
    static let applications = URL(fileURLWithPath: "/Applications", isDirectory: true)
    // The suite folder's name, which sits inside Applications.
    static let folderName = "MeedyaSuite"
    // The app's file name inside the suite folder.
    static let appName = "MeedyaMuxer.app"
    /// The setting kept when the person ticks "Don't ask again".
    static let declinedKey = "install.dontOfferMove"
    // The current bundle ID followed by earlier ones, so a copy under an earlier name is still recognised as ours.
    static var identifiers: [String] { [AppIdentity.bundleID] + AppIdentity.previousBundleIDs }

    /// The team that signs the app, and what a copy must prove before it is installed or offered an install.
    // A code-signing requirement in Apple's requirement language: an Apple-issued certificate, our team ID in the leaf
    // certificate's organisational unit, and notarisation. Team ID as in A16 of the owner's rules.
    static let requirement = "anchor apple generic and certificate leaf[subject.OU] = \"Y5XK559SV9\" and notarized"
    // A sentence added to a failed copy's message, pointing at the plain Finder route (two strings joined with +).
    static let usualWay = "You can also install it the usual way: drag MeedyaMuxer onto Applications in the Finder, "
        + "open it from there, and it offers to move into the MeedyaSuite folder."
    /// The copies the person chose to keep in Applications, so that they are not asked about at every launch.
    static let keptKey = "install.keptCopies"

    /// Whether the bundle at `url` is signed by this team and notarised, with every file sealed by the signature.
    ///
    /// Checks the code on disk without running it, using the Security framework
    /// (https://developer.apple.com/documentation/security/secstaticcode).
    /// - Parameter url: the app bundle to check.
    /// - Returns: true only if every step succeeds; any failure at any step counts as "not signed" (false).
    static func isSignedAndNotarised(_ url: URL) -> Bool {
        // Two optional slots that the Security calls fill in through pointers (the & marks an in-out argument).
        var code: SecStaticCode?, wanted: SecRequirement?
        // Make a static-code object for the bundle; a failure, or a missing object, ends in false. `let code` unwraps the optional.
        guard SecStaticCodeCreateWithPath(url as CFURL, [], &code) == errSecSuccess, let code,
              // Compile the requirement text into a requirement object; failing to compile also ends in false.
              SecRequirementCreateWithString(requirement as CFString, [], &wanted) == errSecSuccess else { return false }
        // Strict validation of every architecture and of nested code (helpers inside the bundle), so a bundle with one tampered inner file fails.
        let flags = SecCSFlags(rawValue: kSecCSStrictValidate | kSecCSCheckAllArchitectures | kSecCSCheckNestedCode)
        // Succeeds only when the code satisfies the requirement and every sealed file is intact.
        return SecStaticCodeCheckValidity(code, flags, wanted) == errSecSuccess
    }

    /// Remove the quarantine attribute from this folder and from nothing inside it, with the documented interface.
    ///
    /// - Parameter url: the bundle folder itself.
    /// - Throws: whatever Foundation throws when the attribute cannot be changed.
    /// Side effect: changes one extended attribute on that one folder; the files inside keep theirs (D-145). Without this
    /// macOS would run the installed copy from a temporary place on every launch.
    static func releaseFromQuarantine(_ url: URL) throws {
        // setResourceValues is a mutating method on URL (a value type), so it needs a variable copy.
        var place = url
        // A holder for the resource values to change.
        var values = URLResourceValues()
        // Setting the quarantine property to nil removes the attribute; this is the documented way and runs no program.
        values.quarantineProperties = nil
        // Write the change to disk; throws if it fails.
        try place.setResourceValues(values)
    }

    /// Apple's own copy tool for bundles. No option that would drop attributes: the copy starts as an exact copy.
    ///
    /// - Parameters: `from` the bundle to copy; `to` the new path, which must not exist yet.
    /// - Throws: an NSError in the domain "ditto" carrying the tool's exit status and what it printed on its error output;
    ///   also whatever starting the program throws.
    /// Side effect: runs one program, the one named below, and writes the copy at `to`.
    static func ditto(_ from: URL, _ to: URL) throws {
        // The one external program this file ever starts; a source test counts that there is exactly one.
        let tool = Process()
        // A fixed full path, so nothing on the search path can stand in for it.
        tool.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
        // Source then destination and no options, so nothing is dropped from the copy.
        tool.arguments = [from.path, to.path]
        // A pipe to catch what the tool says about errors.
        let errors = Pipe()
        // Send the tool's error output into the pipe.
        tool.standardError = errors
        // Start the program; throws if it cannot be started.
        try tool.run()
        // Read the error text to the end BEFORE waiting, so a full pipe cannot stall the tool and hang this call.
        let said = errors.fileHandleForReading.readDataToEndOfFile()
        // Wait for the tool to finish so that terminationStatus is valid.
        tool.waitUntilExit()
        // Exit status 0 means the copy succeeded.
        guard tool.terminationStatus == 0 else {
            // Any other status becomes an error whose readable description is the tool's own message (decoding as UTF-8 repairs bad bytes).
            throw NSError(domain: "ditto", code: Int(tool.terminationStatus),
                          userInfo: [NSLocalizedDescriptionKey: String(decoding: said, as: UTF8.self)])
        }
    }

    /// Where this copy of the app is, which decides what can be offered.
    enum Where: Equatable {
        // Already inside the MeedyaSuite folder: nothing to move.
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

    /// Works out where `bundle` is, and so what may be offered.
    ///
    /// - Parameters: `bundle` the running app; `applications` the Applications folder (a made-up one in tests); `system` the
    ///   services, used for the signature and read-only checks.
    /// - Returns: the `Where` case. Anything doubtful gives `.development`, which offers nothing.
    static func place(of bundle: URL, applications: URL, system: InstallSystem) -> Where {
        // The folder the app sits in, with dots and trailing slashes tidied so the text comparisons below are fair.
        let parent = path(bundle.deletingLastPathComponent())
        // Already in the MeedyaSuite folder.
        if parent == path(folder(in: applications)) { return .suite }
        // Directly in Applications and passing every check for a plain move.
        if parent == path(applications), canOffer(bundle: bundle, applications: applications) { return .applications }
        // From anywhere else it must be our app, outside a source checkout, and signed and notarised by us; otherwise nothing is offered.
        guard read(bundle) != nil, !insideSource(bundle), system.signed(bundle) else { return .development }
        // On a read-only volume (a disk image, or macOS's temporary run place) a rename is impossible, so a checked copy is used.
        if system.readOnly(bundle) { return .copyFrom }
        // `existing` is the folder the new copy would go into; start with Applications itself.
        var existing = applications
        // If a MeedyaSuite place already exists (looked at without following a link)...
        if let suite = look(folder(in: applications)) {
            // ...it must be an ordinary folder, otherwise nothing is offered...
            guard isFolder(suite) else { return .development }
            // ...and the disk comparison below is made against it.
            existing = folder(in: applications)
        }
        // Both the app and the target folder must exist to be compared.
        guard let here = look(bundle), let there = look(existing) else { return .development }
        // st_dev is the disk's number: a rename cannot cross disks, so a checked copy is used.
        if here.st_dev != there.st_dev { return .copyFrom }
        // A translocated or mounted place that is not read-only is still never moved out of.
        // Copy (never move) when the app is directly in Applications (where canOffer said no), in an AppTranslocation path, or under /Volumes/; otherwise a rename.
        return parent == path(applications) || bundle.path.contains("/AppTranslocation/") || bundle.path.hasPrefix("/Volumes/")
            ? .copyFrom : .moveFrom
    }

    /// Whether some folder above the bundle holds a .git, as a source checkout and its build folder do.
    ///
    /// - Returns: true when one is found on the way up to the root of the disk.
    static func insideSource(_ bundle: URL) -> Bool {
        // Start at the bundle's parent, from a tidied path.
        var folder = URL(fileURLWithPath: path(bundle)).deletingLastPathComponent()
        // Walk up until the root of the disk.
        while folder.path != "/" {
            // look uses lstat, so a link named .git counts as "something there", as a real folder does.
            if look(folder.appendingPathComponent(".git")) != nil { return true }
            // Go up one level.
            folder = folder.deletingLastPathComponent()
        }
        // No .git on the way up.
        return false
    }

    /// The MeedyaSuite folder inside the given Applications folder.
    static func folder(in applications: URL) -> URL { applications.appendingPathComponent(folderName, isDirectory: true) }
    /// The full path where the app should end up: the app inside the suite folder.
    static func target(in applications: URL) -> URL { folder(in: applications).appendingPathComponent(appName, isDirectory: true) }

    /// A tidy path string for comparing places: dots and double slashes resolved, trailing slashes removed (never the root's own).
    private static func path(_ url: URL) -> String {
        // standardizedFileURL resolves . and .. and doubled slashes without touching the disk; .path gives the text.
        var text = url.standardizedFileURL.path
        // Drop trailing slashes one at a time, but never reduce the text to nothing.
        while text.count > 1 && text.hasSuffix("/") { text.removeLast() }
        // The tidied text.
        return text
    }

    /// What is at a place, without following a link. Nil when there is nothing.
    ///
    /// Uses lstat, which describes a link itself instead of what it points to, so a link named MeedyaSuite is never trusted.
    private static func look(_ url: URL) -> stat? {
        // An empty stat record (the C struct) for lstat to fill in.
        var found = stat()
        // 0 means it exists and was read; anything else (missing, unreadable) is reported as nil.
        return lstat(path(url), &found) == 0 ? found : nil
    }

    /// True for a real folder: st_mode holds the type bits, and masking with S_IFMT then comparing to S_IFDIR is false for a link.
    private static func isFolder(_ found: stat) -> Bool { found.st_mode & S_IFMT == S_IFDIR }

    /// A copy of the app at a place: a real folder (not a link) whose Info.plist names the app, now or earlier. The
    /// file is read each time, as the answer must be about what is there now.
    ///
    /// - Parameter url: the place to read.
    /// - Returns: the copy, or nil when it is not a real folder, has no readable Info.plist, or names another app.
    static func read(_ url: URL) -> InstallCopy? {
        // A real folder, not a link or a file...
        guard let found = look(url), isFolder(found),
              // ...with an Info.plist we can read (try? turns a failure into nil, which the guard treats as a stop)...
              let data = try? Data(contentsOf: url.appendingPathComponent("Contents/Info.plist")),
              // ...that decodes as a property list holding a string-keyed dictionary...
              let list = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any],
              // ...whose bundle identifier is one of this app's names.
              let identifier = list["CFBundleIdentifier"] as? String, identifiers.contains(identifier) else { return nil }
        // Build the answer; ?? "" gives empty text when a version key is missing.
        return InstallCopy(url: url, identifier: identifier, version: list["CFBundleShortVersionString"] as? String ?? "",
                           build: list["CFBundleVersion"] as? String ?? "")
    }

    /// The copy's version and build as a list of whole numbers for comparing: the version parts padded with zeros to four,
    /// then the build. Nil when any part is not a whole number, so an unclear answer is never guessed.
    private static func numbers(_ copy: InstallCopy) -> [Int]? {
        // Split the version on dots, keeping empty pieces (so "1..2" fails instead of vanishing); each piece becomes an Int or nil.
        let version = copy.version.split(separator: ".", omittingEmptySubsequences: false).map { Int($0) }
        // Give up when there is nothing, any piece is not a number, or the build is not a number.
        guard !version.isEmpty, !version.contains(nil), let build = Int(copy.build) else { return nil }
        // Drop the optionals now that all are known to be numbers.
        var parts = version.compactMap { $0 }
        // Pad to four parts so 1.2 and 1.2.0.0 compare the same.
        while parts.count < 4 { parts.append(0) }
        // The build goes last, as the least significant part.
        return parts + [build]
    }

    /// Whether the first copy is newer than the second; nil when either does not say clearly.
    ///
    /// - Returns: true if `first` is newer; false if equal or older; nil when either copy's version cannot be read.
    static func isNewer(_ first: InstallCopy, than second: InstallCopy) -> Bool? {
        // Both must give number lists, otherwise nil.
        guard let one = numbers(first), let two = numbers(second) else { return nil }
        // Lexicographic order compares element by element: `two` sorts before `one` exactly when `one` is newer.
        return two.lexicographicallyPrecedes(one)
    }

    /// Whether the app at `bundle` may be moved: it is one of ours, directly inside the Applications folder (so the
    /// person put it there with the Finder), not run from a translocated path or a disk image, and the MeedyaSuite
    /// folder is an ordinary folder on the same disk, or is not there yet.
    ///
    /// - Parameters: `bundle` the app; `applications` the Applications folder.
    /// - Returns: true when a plain move is allowed.
    static func canOffer(bundle: URL, applications: URL) -> Bool {
        // The tidied text of the app's path.
        let place = path(bundle)
        // It must sit directly in Applications, and not in a translocated path (the temporary place macOS runs a quarantined download from)...
        guard path(bundle.deletingLastPathComponent()) == path(applications), !place.contains("/AppTranslocation/"),
              // ...nor on a mounted volume, and must read as our app.
              !place.hasPrefix("/Volumes/"), read(bundle) != nil else { return false }
        // If there is no MeedyaSuite place yet, a move is fine (the folder is made later).
        guard let suite = look(folder(in: applications)) else { return true }
        // If there is one, it must be a real folder on the same disk as the app (a rename cannot cross disks).
        return isFolder(suite) && suite.st_dev == look(bundle)?.st_dev
    }

    /// Whether to ask at launch.
    ///
    /// - Parameter declined: true when the person ticked "Don't ask again".
    /// - Returns: true when the question should be put.
    static func offer(bundle: URL, applications: URL, declined: Bool) -> Bool {
        // "Don't ask again" wins; otherwise the plain-move rules decide.
        !declined && canOffer(bundle: bundle, applications: applications)
    }

    /// What a move from directly inside Applications would meet, or why it is refused.
    ///
    /// - Returns: `.refuse` with a reason when the move is not allowed; otherwise what is at the destination.
    static func plan(bundle: URL, applications: URL) -> InstallSituation {
        // If the plain-move rules fail...
        guard canOffer(bundle: bundle, applications: applications) else {
            // ...and the cause is a MeedyaSuite place that is a file, a link or on another disk, say so precisely.
            if let suite = look(folder(in: applications)), !isFolder(suite) || suite.st_dev != look(bundle)?.st_dev {
                // A problem naming that path.
                return .refuse(.folderIsNotAFolder(path(folder(in: applications))))
            }
            // Otherwise the app is simply not somewhere that may be offered.
            return .refuse(.notOffered)
        }
        // The rules passed: look at the destination.
        return targetSituation(bundle: bundle, applications: applications)
    }

    /// What is at the new place.
    ///
    /// - Returns: `.move` when nothing is there; `.older` or `.newer` when another copy of this app is; `.refuse` when
    ///   something else is, or the MeedyaSuite place is not a folder. Only reads; changes nothing.
    static func targetSituation(bundle: URL, applications: URL) -> InstallSituation {
        // A MeedyaSuite place that is a file or a link cannot hold the app.
        if let suite = look(folder(in: applications)), !isFolder(suite) {
            // Say which path is in the way.
            return .refuse(.folderIsNotAFolder(path(folder(in: applications))))
        }
        // The full destination path.
        let place = target(in: applications)
        // Nothing there at all: free to move.
        guard look(place) != nil else { return .move }
        // Both copies must read as our app and have comparable versions; otherwise something else is there and it is left alone.
        guard let there = read(place), let here = read(bundle), let newer = isNewer(there, than: here) else {
            // Something else is at the destination: say where.
            return .refuse(.somethingElseThere(path(place)))
        }
        // Equal versions count as "not newer", so they come out as `.older` (replaced only if the person agrees).
        return newer ? .newer(there) : .older(there)
    }

    /// The situation for whatever can be offered from where the app is.
    ///
    /// - Returns: the full plain-move check from Applications, only the destination check from the copy or move cases, and a
    ///   refusal (`.notOffered`) where nothing is ever offered.
    static func situation(bundle: URL, applications: URL, system: InstallSystem) -> InstallSituation {
        // Choose by where the app is.
        switch place(of: bundle, applications: applications, system: system) {
        // Directly in Applications: the full plain-move checks.
        case .applications: return plan(bundle: bundle, applications: applications)
        // Copy or move from elsewhere: only the destination matters.
        case .copyFrom, .moveFrom: return targetSituation(bundle: bundle, applications: applications)
        // Already in the suite, or a development build: nothing is offered.
        case .suite, .development: return .refuse(.notOffered)
        }
    }

    /// Turns an errno number from a failed rename or mkdir into a problem the person can read.
    private static func problem(_ number: Int32, at place: URL) -> InstallProblem {
        // Pick the problem by the error number.
        switch number {
        // Something appeared at the destination (EEXIST, or a folder that is not empty).
        case EEXIST, ENOTEMPTY: return .appeared(path(place))
        // The destination is on another disk.
        case EXDEV: return .otherDisk
        // Not allowed, or a read-only disk.
        case EACCES, EPERM, EROFS: return .noPermission
        // Anything else: strerror gives the system's own wording.
        default: return .failed(String(cString: strerror(number)))
        }
    }

    /// Move the app into the MeedyaSuite folder. The situation is looked at again now. `replacing` is the older copy the
    /// person chose to replace; without it, or if another copy is there by now, nothing is replaced.
    ///
    /// - Parameters: `bundle` the app; `applications` the folder; `replacing` the copy the person agreed to replace, if any;
    ///   `system` the services.
    /// - Returns: how it ended. Side effects: one rename (atomic), may create the MeedyaSuite folder (mode 775), may put the
    ///   older copy in the Trash. Never removes an app. Never writes over anything: the rename fails if something is there.
    static func move(bundle: URL, applications: URL, replacing: InstallCopy?, system: InstallSystem) -> InstallResult {
        // Named with a trailing underscore because `where` is a Swift keyword.
        let where_ = place(of: bundle, applications: applications, system: system)
        // From elsewhere on the same disk only the destination is checked; from Applications the full rules apply.
        let situation = where_ == .moveFrom ? targetSituation(bundle: bundle, applications: applications)
            : plan(bundle: bundle, applications: applications)
        // A refusal ends it here, with nothing changed.
        if case .refuse(let reason) = situation { return .failed(reason) }
        // A newer copy at the destination is never replaced.
        if case .newer(let copy) = situation { return .newer(copy) }
        // Another process has this app open: moving it would pull it out from under that process.
        if system.isRunning(bundle) { return .failed(.running(path(bundle))) }
        // The suite folder and the full destination path, declared together.
        let suite = folder(in: applications), place = target(in: applications)

        // An older (or equal) copy is there: replacing is the only way forward.
        if case .older(let there) = situation {
            // No agreement to replace: hand the question back to the caller.
            guard let replacing else { return .needsChoice(there) }
            // The person agreed to replace one particular copy; if what is there now is not that one, stop.
            guard replacing == there else { return .failed(.changed) }
            // The copy being replaced must not be open either.
            if system.isRunning(place) { return .failed(.running(path(place))) }
            // The two change places in one step, so there is never a moment with only part of an app.
            // RENAME_SWAP exchanges the two paths in one atomic step.
            let number = system.rename(path(bundle), path(place), UInt32(RENAME_SWAP))
            // A failed swap changed nothing; turn the error number into a message.
            guard number == 0 else { return .failed(problem(number, at: place)) }
            // After the swap the old copy is at the app's former path; read what is there.
            let old = read(bundle)
            // It must be exactly the copy that was agreed to (identifier, version and build)...
            guard let old, old.identifier == there.identifier, old.version == there.version, old.build == there.build else {
                // Not what was agreed to: put both back.
                // Swap again to restore the original arrangement.
                let back = system.rename(path(bundle), path(place), UInt32(RENAME_SWAP))
                // Report "changed", or the stronger message when even swapping back failed.
                return .failed(back == 0 ? .changed : .swappedNotBack(path(bundle), path(place)))
            }
            // Put the old copy in the Trash (recoverable) and report success.
            do {
                // The Trash call, wrapped as system.trash so a test can make it fail.
                try system.trash(bundle)
                // Done, with nothing left behind.
                return .replaced(leftAt: nil)
            } catch {
                // The Trash failed: the old copy is still on disk at the app's former path; say where.
                return .replaced(leftAt: bundle)
            }
        }

        // Not replacing anything: a replace request here means the facts changed since the question.
        guard replacing == nil else { return .failed(.changed) }
        // Remembers whether this call made the suite folder, so it can be taken away again if the rename fails.
        var made = false
        // No MeedyaSuite place yet.
        if look(suite) == nil {
            // Make it with mode 775 (the C mkdir call).
            if mkdir(path(suite), 0o775) == 0 {
                // Remember that this run made it.
                made = true
                // As the Applications folder is, so that other administrators can add suite apps. mkdir's mode is cut by
                // the umask. A folder that was already there is never changed.
                _ = chmod(path(suite), 0o775)
            } else if errno != EEXIST {
                // EEXIST would mean another run made it first, which is fine; any other error stops here.
                return .failed(problem(errno, at: suite))
            }
        }
        // RENAME_EXCL: fails rather than writes over anything that appeared since the look.
        let number = system.rename(path(bundle), path(place), UInt32(RENAME_EXCL))
        // The rename failed: nothing moved.
        guard number == 0 else {
            // Only an empty folder made a moment ago can be removed this way.
            // rmdir only removes an EMPTY folder, so it cannot take anything that matters.
            if made { _ = rmdir(path(suite)) }
            // Explain why.
            return .failed(problem(number, at: place))
        }
        // The app now lives in the suite folder.
        return .moved
    }

    /// The four Info.plist values that make a copy "the same build": bundle ID, version, build number and the build ID
    /// (MacRemuxBuildID). Nil when the plist cannot be read; a missing key becomes empty text.
    private static func identity(_ url: URL) -> [String]? {
        // Read the Info.plist and decode it as a string-keyed dictionary, or stop with nil.
        guard let data = try? Data(contentsOf: url.appendingPathComponent("Contents/Info.plist")),
              let list = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any]
        else { return nil }
        // Pick the four keys in a fixed order, each as text (empty when missing), so two lists compare with ==.
        return ["CFBundleIdentifier", "CFBundleShortVersionString", "CFBundleVersion", "MacRemuxBuildID"]
            .map { list[$0] as? String ?? "" }
    }

    /// Why the staged copy is not the running app, complete and signed, or nil.
    ///
    /// - Parameters: `copy` the staged copy; `bundle` the running app; `system` for the signature check.
    /// - Returns: a short reason (put in the person's message), or nil when the copy passes all three checks.
    private static func whyNot(_ copy: URL, matches bundle: URL, system: InstallSystem) -> String? {
        // First the signature and notarisation must check out.
        guard system.signed(copy) else { return "the copy's signature or notarisation does not check" }
        // Then it must be the same bundle ID, version, build number and build ID as the running app.
        guard let one = identity(copy), let two = identity(bundle), one == two else {
            // Says the version or build differs.
            return "the copy is not the same version and build"
        }
        // The file where the sealed bundle keeps its resource list; the notarisation ticket is compared through it.
        let ticket = "Contents/CodeResources"
        // Both files must read the same bytes.
        // NOTE: if both files are unreadable, both reads give nil and nil == nil passes this check; the signed() check above
        // has already needed that file, so this is unlikely, but the comparison does not itself rule it out.
        guard (try? Data(contentsOf: copy.appendingPathComponent(ticket)))
                == (try? Data(contentsOf: bundle.appendingPathComponent(ticket))) else {
            // Says the ticket differs.
            return "the copy's notarisation ticket differs"
        }
        // All checks passed.
        return nil
    }

    /// Remove this run's own unfinished copy, and nothing else: it must still be the very item that was staged.
    ///
    /// - Parameters: `copy` the staged path; `made` the stat record taken just after it was made (disk and inode number).
    /// Side effect: deletes that one item, only when the disk and inode number still match; this is the only deletion of
    /// an app-sized item in the file.
    private static func removeOwnCopy(_ copy: URL, made: stat) {
        // Do nothing unless something is there and it has the same disk number and inode number as when staged, so a different
        // item put at that path by someone else is never removed.
        guard let there = look(copy), there.st_dev == made.st_dev, there.st_ino == made.st_ino else { return }
        // Remove it; try? ignores a failure, because a leftover unfinished copy in a temporary place is harmless.
        try? FileManager.default.removeItem(at: copy)
    }

    /// Install by copying, where the app cannot simply be moved. The copy is made outside Applications, checked,
    /// released from quarantine on its bundle folder only, and renamed into place in one step.
    ///
    /// - Parameters: as for `move`.
    /// - Returns: how it ended. Side effects: may create the suite folder, makes a temporary staging folder on the same disk
    ///   and a copy in it, and ends with one atomic rename (or swap, when replacing an older copy that goes to the Trash).
    ///   On any failure it removes only what this run made.
    static func install(bundle: URL, applications: URL, replacing: InstallCopy?, system: InstallSystem) -> InstallResult {
        // This route is only for apps that must be copied; anything else is not offered here.
        guard place(of: bundle, applications: applications, system: system) == .copyFrom else { return .failed(.notOffered) }
        // Look at the destination.
        let situation = targetSituation(bundle: bundle, applications: applications)
        // A refusal ends it with nothing changed.
        if case .refuse(let reason) = situation { return .failed(reason) }
        // A newer copy there is never replaced.
        if case .newer(let copy) = situation { return .newer(copy) }
        // The suite folder and the full destination path.
        let suite = folder(in: applications), place = target(in: applications)
        // The older copy that will be replaced, when there is one.
        var older: InstallCopy?
        // An older (or equal) copy is there...
        if case .older(let there) = situation {
            // ...and the person has not yet said whether to replace it.
            guard let replacing else { return .needsChoice(there) }
            // They agreed to replace a particular copy; it must still be that one.
            guard replacing == there else { return .failed(.changed) }
            // The copy being replaced must not be open.
            if system.isRunning(place) { return .failed(.running(path(place))) }
            // Remember it for the swap at the end.
            older = there
        } else if replacing != nil {
            // A replace was requested but nothing older is there now: the facts changed.
            return .failed(.changed)
        }

        // Whether this run made the suite folder, so a failure can take it away again if it is still empty.
        var madeSuite = false
        // No MeedyaSuite place yet.
        if look(suite) == nil {
            // Make it with mode 775.
            if mkdir(path(suite), 0o775) == 0 {
                // Remember that this run made it.
                madeSuite = true
                // The umask can cut mkdir's mode, so set it explicitly as the Applications folder is.
                _ = chmod(path(suite), 0o775)
            } else if errno != EEXIST {
                // Another run making it first is fine; any other error stops here.
                return .failed(problem(errno, at: suite))
            }
        }
        // The staging folder this run made, once there is one.
        var stage: URL?
        // The copy this run made and its stat record, kept so the cleaner removes exactly that item and nothing else.
        var staged: (URL, stat)?
        /// Take away only what this run made: its unfinished copy, then its empty folders.
        func clean() {
            // Remove the copy only if it is still the very item that was made.
            if let (copy, made) = staged { removeOwnCopy(copy, made: made) }
            // Remove the staging folder only if empty (rmdir refuses otherwise).
            if let stage { _ = rmdir(path(stage)) }
        }
        /// Clean up what this run made, then report the failure. Also takes the suite folder away if this run made it and it is empty.
        func fail(_ reason: InstallProblem) -> InstallResult {
            // Remove this run's own copy and staging folder.
            clean()
            // rmdir removes the suite folder only if it is empty, so nothing the person put there can go.
            if madeSuite { _ = rmdir(path(suite)) }
            // Hand the reason back as the result.
            return .failed(reason)
        }

        // Make the staging folder.
        do {
            // Ask the system for a new folder on the suite folder's disk, so the final rename stays on one disk.
            var folder = try system.stageFolder(suite)
            // If it landed on a different disk, a rename into place would fail...
            if look(folder)?.st_dev != look(suite)?.st_dev {
                // ...so give that folder back (empty, so rmdir is enough)...
                _ = rmdir(path(folder))
                // ...and use a uniquely named hidden folder inside the suite folder instead.
                folder = suite.appendingPathComponent(".MeedyaMuxer-install-\(UUID().uuidString)", isDirectory: true)
                // Make it private to the user (mode 700); failure ends the install.
                guard mkdir(path(folder), 0o700) == 0 else { return fail(problem(errno, at: folder)) }
            }
            // Remember it so that clean() can remove it.
            stage = folder
        } catch {
            // The system could not make a folder at all.
            return fail(.failed(error.localizedDescription))
        }
        // The path the copy will have: the app's name inside the staging folder. `stage!` is safe: it was just set above.
        let copy = stage!.appendingPathComponent(appName, isDirectory: true)
        // Copy the running app into the staging folder.
        do {
            // The copier is ditto in the live app.
            try system.copy(bundle, copy)
        } catch {
            // Whatever part was made is this run's own.
            // Record it so clean() can remove it, then report the failure.
            if let made = look(copy) { staged = (copy, made) }
            // The failure is shown with the tool's own message.
            return fail(.copyIncomplete(error.localizedDescription))
        }
        // The copy must now exist; take its stat record so removal is later tied to this exact item.
        guard let made = look(copy) else { return fail(.copyIncomplete("it is not there")) }
        // Remember it as this run's own copy.
        staged = (copy, made)
        // Check the signature, identity and ticket before it is trusted at all; any failure removes the copy.
        if let why = whyNot(copy, matches: bundle, system: system) { return fail(.copyIncomplete(why)) }
        // Only now, and only on the copy's folder: without this macOS would run the copy from a temporary place each
        // time. The files inside keep their quarantine, as after a drag in the Finder.
        // getxattr with size 0 asks only whether the attribute exists (>= 0 means yes); XATTR_NOFOLLOW looks at the folder itself.
        if getxattr(path(copy), "com.apple.quarantine", nil, 0, 0, XATTR_NOFOLLOW) >= 0 {
            // Remove the attribute from the bundle folder alone.
            do {
                // The remover; one level only.
                try system.releaseQuarantine(copy)
            } catch {
                // Could not release it: the copy is not usable as installed, so remove it and report.
                return fail(.copyIncomplete(error.localizedDescription))
            }
        }
        // Replacing an older copy: swap the two in one step.
        if let older {
            // After this the staged path holds the old copy and the destination holds the new one.
            let number = system.rename(path(copy), path(place), UInt32(RENAME_SWAP))
            // The swap failed: nothing changed, so clean up this run's copy and report why.
            guard number == 0 else { return fail(problem(number, at: place)) }
            // The older copy is now at the staged path. It is never removed: it goes to the Trash, or stays.
            // The staged path no longer holds this run's copy, so clean() must not delete it.
            staged = nil
            // Check that the item swapped out is exactly the older copy that was agreed to (identifier, version and build).
            guard let old = read(copy), old.identifier == older.identifier, old.version == older.version,
                  old.build == older.build else {
                // Not what was agreed to: swap back.
                let back = system.rename(path(copy), path(place), UInt32(RENAME_SWAP))
                // If even that failed both copies stay where they are and the person is told; nothing is deleted.
                guard back == 0 else { return .failed(.swappedNotBack(path(copy), path(place))) }
                // Swapped back: the staged path holds this run's copy again, so clean() may remove it.
                staged = (copy, made)
                // Report that the copies changed.
                return fail(.changed)
            }
            // Put the old copy in the Trash.
            do {
                // The Trash call, wrapped so a test can make it fail.
                try system.trash(copy)
                // The old copy is safely in the Trash; remove the empty staging folder.
                clean()
                // Done, nothing left behind.
                return .replaced(leftAt: nil)
            } catch {
                // The Trash failed: the old copy is left in the staging folder and its URL is given so the person can find it.
                return .replaced(leftAt: copy)
            }
        }
        // Nothing older there: rename into place, failing rather than writing over anything that appeared meanwhile.
        let number = system.rename(path(copy), path(place), UInt32(RENAME_EXCL))
        // On failure remove this run's copy and report why.
        guard number == 0 else { return fail(problem(number, at: place)) }
        // The copy has moved into place and is no longer this run's unfinished copy.
        staged = nil
        // Remove the now-empty staging folder.
        clean()
        // Installed.
        return .moved
    }

    /// The disk image to offer to eject, or nil. `mountedFrom` is what the bundle's mount says it was made from (an
    /// unsupported hint for the place macOS runs a download from), so everything about it is checked again.
    ///
    /// - Parameters: `bundle` the running app; `mountedFrom` the device or image path its mount reports, if any; `volumes`
    ///   the folder that holds mounted volumes (a made-up one in tests); `isDiskImage` asks whether a volume is a disk image.
    /// - Returns: the volume's folder, or nil when it is not clearly a disk image holding this same app.
    static func ejectCandidate(bundle: URL, mountedFrom: String?, volumes: URL, isDiskImage: (URL) -> Bool) -> URL? {
        // The volumes folder's path with a closing slash, for prefix tests.
        let root = path(volumes) + "/"
        // The app's own path, or else the mount's source, whichever starts under the volumes folder first.
        let from = [path(bundle), mountedFrom ?? ""].first { $0.hasPrefix(root) }
        // The volume's name is the first path piece after the root; a ".." piece is refused, because the mount text is not tidied.
        guard let from, let name = from.dropFirst(root.count).split(separator: "/").first, name != ".." else { return nil }
        // The volume's own folder.
        let volume = URL(fileURLWithPath: root + name, isDirectory: true)
        // Where this app should be at the top of that volume.
        let there = volume.appendingPathComponent(appName, isDirectory: true)
        // The app on the volume must be the same bundle ID, version, build and build ID as the running one, read as our app,
        guard let one = identity(there), let two = identity(bundle), one == two, read(there) != nil,
              // and the volume must really be a disk image (not a real disk).
              isDiskImage(volume) else { return nil }
        // Safe to offer to eject this volume.
        return volume
    }

    /// The device or image text the system reports for the mount that holds `url` (the "mounted from" name), or nil.
    ///
    /// - Returns: for a disk image this is the path of its device node; nil when statfs fails.
    static func mountedFrom(_ url: URL) -> String? {
        // An empty statfs record (the C struct) for the call to fill in.
        var found = statfs()
        // Ask the file system about the volume that holds this path; failure gives nil.
        guard statfs(url.path, &found) == 0 else { return nil }
        // f_mntfromname is a fixed C array of characters, seen by Swift as a tuple; read its bytes, stop at the first zero byte
        // (the C end-of-text marker) and decode them as text.
        return withUnsafeBytes(of: &found.f_mntfromname) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }

    /// Whether `volume` is a mounted disk image, asked of DiskArbitration (https://developer.apple.com/documentation/diskarbitration).
    ///
    /// - Returns: true when the device protocol is "Disk Image"; false for anything else or any failure.
    static func isDiskImage(_ volume: URL) -> Bool {
        // A session with the disk service, the disk behind the volume's path, and its description dictionary; any missing step gives false.
        guard let session = DASessionCreate(nil),
              let disk = DADiskCreateFromVolumePath(nil, session, volume as CFURL),
              let description = DADiskCopyDescription(disk) as? [String: Any] else { return false }
        // A disk image reports "Disk Image" as its device protocol; a real disk reports something like SATA or USB.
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

    // The environment variable that carries the installed path from the installing copy to the one it opens.
    static let installedToVariable = "MEEDYA_INSTALLED_TO"
    // The variable that carries the installing copy's process number.
    static let installedByVariable = "MEEDYA_INSTALLED_BY"
    // The variable that carries the disk image to eject, when the person asked for that.
    static let ejectVariable = "MEEDYA_EJECT"

    /// Works out whether this process was opened by an install, and whether it is running where it was installed.
    ///
    /// - Parameters: `bundle` the running app; `environment` the process's environment variables.
    /// - Returns: `.none` with no install marker; `.installed` when the marker names this bundle; `.elsewhere` when it names
    ///   another path (macOS ran a different place).
    static func arrival(bundle: URL, environment: [String: String]) -> Arrival {
        // No (or an empty) marker means this was not opened by an install.
        guard let wanted = environment[installedToVariable], !wanted.isEmpty else { return .none }
        // The marker names a different place than the one running: macOS opened it from somewhere else.
        guard path(URL(fileURLWithPath: wanted)) == path(bundle) else { return .elsewhere(installedAt: wanted) }
        // Running from the installed place; carry the disk image to eject, if one was passed.
        return .installed(eject: environment[ejectVariable].map { URL(fileURLWithPath: $0, isDirectory: true) })
    }

    /// The plain words shown when macOS ran the installed copy from a temporary place, saying how to finish with the Finder.
    static func elsewhereWords(installedAt: String) -> String {
        // One message, joined from several strings with + only to keep the source lines short.
        "MeedyaMuxer is installed at \(installedAt), but macOS opened it from a temporary place. To finish, quit "
            + "MeedyaMuxer, open the MeedyaMuxer disk image (or your download) and drag MeedyaMuxer onto Applications in "
            + "the Finder; when you open it from there, it moves into the MeedyaSuite folder and replaces this copy (the "
            + "replaced copy goes to the Trash)."
    }

    /// The text stored for a copy the person chose to keep: its path, bundle ID and build, so a different build is a new question.
    private static func keptEntry(_ copy: InstallCopy) -> String { "\(path(copy.url))|\(copy.identifier)|\(copy.build)" }

    /// Whether the person already chose to keep this copy, read from the settings store.
    static func isKept(_ copy: InstallCopy, store: SettingsStore) -> Bool {
        // The stored list of text entries (empty when nothing is stored yet), checked for this copy's entry.
        (store.object(forKey: keptKey) as? [String] ?? []).contains(keptEntry(copy))
    }

    /// Remember that the person chose to keep this copy. Side effect: writes the kept list in the settings store.
    static func keep(_ copy: InstallCopy, store: SettingsStore) {
        // The list so far.
        let kept = store.object(forKey: keptKey) as? [String] ?? []
        // Add this copy only if it is not already there, so the list does not grow on every launch.
        if !kept.contains(keptEntry(copy)) { store.set(kept + [keptEntry(copy)], forKey: keptKey) }
    }

    /// Other copies of the app directly inside the Applications folder, found by what they are, not by their names.
    ///
    /// - Parameters: `applications` the folder to list; `running` the copy that is running, which is left out.
    /// - Returns: the copies, in name order. A folder that cannot be listed gives an empty list.
    static func oldCopies(in applications: URL, otherThan running: URL) -> [InstallCopy] {
        // The names in the folder; a failure to list gives an empty list (try? then ?? []).
        let names = (try? FileManager.default.contentsOfDirectory(atPath: path(applications))) ?? []
        // Sorted, so the questions always come in the same order, and only .app items...
        return names.sorted().filter { $0.hasSuffix(".app") }
            // ...turned into full addresses...
            .map { applications.appendingPathComponent($0, isDirectory: true) }
            // ...without the running copy...
            .filter { path($0) != path(running) }
            // ...keeping only those whose Info.plist says they are this app (read returns nil for anything else).
            .compactMap(read)
    }

    /// Put another copy in the Trash, after the person said yes. It is checked again first.
    ///
    /// - Parameters: `copy` the copy chosen; `applications` the folder it must be directly in; `running` the running app, never
    ///   trashed; `system` the services.
    /// - Returns: nil when it was put in the Trash, otherwise the problem (`.changed`, `.running` or `.notTrashed`).
    static func trashOldCopy(_ copy: InstallCopy, applications: URL, running: URL, system: InstallSystem) -> InstallProblem? {
        // It must still be directly in Applications, not the running app, and still read exactly as it did when asked about.
        guard path(copy.url.deletingLastPathComponent()) == path(applications), path(copy.url) != path(running),
              read(copy.url) == copy else { return .changed }
        // An open copy is not trashed.
        if system.isRunning(copy.url) { return .running(path(copy.url)) }
        // The Trash is recoverable, so this is not a deletion.
        do {
            // Move it to the Trash.
            try system.trash(copy.url)
            // nil means success.
            return nil
        } catch {
            // Report which copy could not be trashed and why; it is left where it was.
            return .notTrashed(copy.name, error.localizedDescription)
        }
    }
}

/// The questions the move asks. The app shows them as alerts; a test answers them from a list.
///
/// A protocol (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/protocols/) marked `@MainActor`
/// because alerts are windows and must be shown on the main thread; the flow code below is therefore also main-actor.
@MainActor
protocol InstallQuestions {
    /// Asked again just before anything is moved: false when the app has taken on work since the question was put.
    func mayMoveNow() -> Bool
    /// "Move" or "Keep Here", and whether "Don't ask again" was ticked.
    func offerMove(to target: URL, mayStopAsking: Bool) -> (move: Bool, stopAsking: Bool)
    /// "Install" or "Not Now", "Don't ask again", and, where a disk image can be ejected, whether to eject it.
    func offerInstall(to target: URL, mayStopAsking: Bool, eject: URL?) -> (install: Bool, stopAsking: Bool, eject: Bool)
    /// An older (or equal) copy is at the destination: replace it, open it instead, or cancel.
    func olderCopyThere(_ there: InstallCopy, running: InstallCopy) -> InstallFlow.OlderChoice
    /// True to open the newer copy.
    func newerCopyThere(_ there: InstallCopy) -> Bool
    /// True to put the other copy in the Trash.
    func trashOtherCopy(_ copy: InstallCopy) -> Bool
    /// Tell the person about a problem (the app shows `problem.message`).
    func report(_ problem: InstallProblem, bundle: URL)
    /// Tell the person that the replaced older copy is still on disk at this address because the Trash failed.
    func reportOldCopyLeft(at url: URL)
}

/// The order of the questions and the actions that follow from the answers. A name space (an enum with no stored cases)
/// holding one entry point, `run`, and one helper.
enum InstallFlow {
    /// What the person chooses when an older copy is already at the destination.
    enum OlderChoice { case replace, open, cancel }

    /// What `run` tells the app to do next.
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
    ///
    /// - Parameters: `bundle` the running app; `applications` the Applications folder; `asked` true when started from Settings;
    ///   `store` the settings; `system` the services; `questions` how to ask; `eject` the disk image that may be ejected.
    /// - Returns: what the app should do next (open another copy, quit, what to pass on).
    /// Side effects: saves the "Don't ask again" choice and kept copies in `store`; may move or install the app and put old
    /// copies in the Trash, each only after a yes.
    @MainActor
    static func run(bundle: URL, applications: URL, asked: Bool, store: SettingsStore, system: InstallSystem,
                    questions: InstallQuestions, eject: URL? = nil) -> Outcome {
        // Has the person ticked "Don't ask again" before? Missing means no.
        let declined = store.object(forKey: InstallPlace.declinedKey) as? Bool ?? false
        // Where the app is decides which question, if any, applies.
        let place = InstallPlace.place(of: bundle, applications: applications, system: system)
        // Already in the suite folder.
        if place == .suite {
            // Nothing to move; copies left directly in Applications are still offered for the Trash.
            // When the person asked from Settings, tell them there is nothing to do.
            if asked { questions.report(.notOffered, bundle: bundle) }
            // Offer to tidy other copies; a Settings request overrides earlier "keep" choices.
            askAboutOtherCopies(here: bundle, applications: applications, ignoringKept: asked, store: store,
                                system: system, questions: questions)
            // Nothing to open, nothing moved.
            return Outcome()
        }
        // Stop quietly for a development build, or when the person declined and did not ask now, or when the app does not read as ours.
        guard place != .development, !declined || asked, let running = InstallPlace.read(bundle) else {
            // Only a person who asked is told that nothing can be done.
            if asked { questions.report(.notOffered, bundle: bundle) }
            // No change.
            return Outcome()
        }
        // The destination, used in the questions and as the app to open.
        let target = InstallPlace.target(in: applications)
        // What the person chose to do, and whether they chose to eject the disk image.
        var wanted = false, ejecting = false
        // From directly inside Applications the question is "Move".
        if place == .applications {
            // Ask; offer "Don't ask again" only when the person did not ask for this themselves.
            let answer = questions.offerMove(to: target, mayStopAsking: !asked)
            // Remember "Don't ask again".
            if answer.stopAsking { store.set(true, forKey: InstallPlace.declinedKey) }
            // Their choice.
            wanted = answer.move
        } else {
            // From elsewhere the question is "Install"; the eject option is offered only for a disk image copy.
            let answer = questions.offerInstall(to: target, mayStopAsking: !asked, eject: place == .copyFrom ? eject : nil)
            // Remember "Don't ask again".
            if answer.stopAsking { store.set(true, forKey: InstallPlace.declinedKey) }
            // Their choice.
            wanted = answer.install
            // Eject only if they ticked it, this is a copy install, and there is an image to eject.
            ejecting = answer.eject && place == .copyFrom && eject != nil
        }
        // The copy to open at the end, if any.
        var open: URL?
        // Whether this app has left where it started.
        var moved = false
        // What to tell the copy that gets opened.
        var environment: [String: String] = [:]
        // Only when the person said yes.
        if wanted {
            // The older copy the person agreed to replace, if one is chosen below.
            var replacing: InstallCopy?
            // Whether to go ahead after looking at what is at the destination.
            var go = true
            // Look again at the destination now, since time has passed since the app started.
            switch InstallPlace.situation(bundle: bundle, applications: applications, system: system) {
            // Nothing there: go ahead.
            case .move:
                // Nothing to do: the destination is free.
                break
            // An older copy is there: ask what to do.
            case .older(let there):
                // The person's choice about the older copy.
                switch questions.olderCopyThere(there, running: running) {
                // Replace it: pass it on so the move knows which copy was agreed to.
                case .replace: replacing = there
                // Open the one that is already there instead of moving.
                case .open: go = false; open = target
                // Do nothing.
                case .cancel: go = false
                }
            // A newer copy is there: never replaced; offer to open it.
            case .newer(let there):
                // Stop here.
                go = false
                // If the person wants the newer copy, open it.
                if questions.newerCopyThere(there) { open = target }
            // The move is not allowed now: tell the person why.
            case .refuse(let reason):
                // Stop here.
                go = false
                // Show the reason.
                questions.report(reason, bundle: bundle)
            }
            // Last check before acting: the app must not have taken on other work while the questions were on screen.
            if go && !questions.mayMoveNow() {
                // Stop here.
                go = false
                // Tell the person why nothing happened.
                questions.report(.busy, bundle: bundle)
            }
            // All clear.
            if go {
                // A copy install from a read-only or other-disk place; a rename move from everywhere else.
                let result = place == .copyFrom
                    ? InstallPlace.install(bundle: bundle, applications: applications, replacing: replacing, system: system)
                    : InstallPlace.move(bundle: bundle, applications: applications, replacing: replacing, system: system)
                // True when the app is now in place.
                var done = false
                // React to how it ended.
                switch result {
                // Done.
                case .moved:
                    // Mark success.
                    done = true
                // Done, with the old copy in the Trash, or left at `left` when the Trash failed.
                case .replaced(let left):
                    // Mark success.
                    done = true
                    // Tell the person where the old copy is.
                    if let left { questions.reportOldCopyLeft(at: left) }
                // A choice was still needed although it was asked: something changed, so say so.
                case .needsChoice:
                    // Something changed meanwhile.
                    questions.report(.changed, bundle: bundle)
                // A newer copy appeared meanwhile: offer to open it.
                case .newer(let there):
                    // Offer the newer copy.
                    if questions.newerCopyThere(there) { open = target }
                // It failed: tell the person why.
                case .failed(let reason):
                    // Show the reason.
                    questions.report(reason, bundle: bundle)
                }
                // Installed or moved.
                if done {
                    // Open the installed copy before quitting.
                    open = target
                    // A copy leaves this one where it was; a move does not.
                    moved = place != .copyFrom
                    // From outside Applications the opened copy is told where and by whom it was installed.
                    if place != .applications {
                        // The install path, and this process's number (getpid).
                        environment = [InstallPlace.installedToVariable: target.path,
                                       InstallPlace.installedByVariable: String(getpid())]
                        // Pass on the disk image to eject, if the person ticked that.
                        if ejecting, let eject { environment[InstallPlace.ejectVariable] = eject.path }
                    }
                }
            }
        }
        // Other copies, such as one under an earlier name. From Applications, as D-140; elsewhere, the installed copy
        // asks when it opens.
        if place == .applications {
            // Offer to tidy others; if the app just moved, the question is asked from the new place.
            askAboutOtherCopies(here: moved ? target : bundle, applications: applications, ignoringKept: asked,
                                store: store, system: system, questions: questions)
        }
        // Tell the app what to do next.
        return Outcome(open: open, moved: moved, environment: environment)
    }

    /// Asked one by one; keeping is the answer unless they say yes, and a kept copy is not asked about again until a
    /// different build is at its place.
    ///
    /// - Parameters: `here` the app that stays (never offered); `applications` the folder to look in; `ignoringKept` true to ask
    ///   about copies already kept; `store`, `system`, `questions` as for `run`.
    /// Side effects: may put copies in the Trash after a yes; records a "keep" answer in `store`.
    @MainActor
    static func askAboutOtherCopies(here: URL, applications: URL, ignoringKept: Bool, store: SettingsStore,
                                    system: InstallSystem, questions: InstallQuestions) {
        // Every other copy of this app in Applications, skipping any already kept unless the person asked from Settings.
        for copy in InstallPlace.oldCopies(in: applications, otherThan: here)
        where ignoringKept || !InstallPlace.isKept(copy, store: store) {
            // Ask whether to put this copy in the Trash.
            if questions.trashOtherCopy(copy) {
                // Yes: re-check it and trash it; a returned problem is shown to the person.
                if let reason = InstallPlace.trashOldCopy(copy, applications: applications, running: here, system: system) {
                    // Show why it could not be trashed.
                    questions.report(reason, bundle: copy.url)
                }
            } else {
                // No: remember the choice so it is not asked at every launch.
                InstallPlace.keep(copy, store: store)
            }
        }
    }
}
