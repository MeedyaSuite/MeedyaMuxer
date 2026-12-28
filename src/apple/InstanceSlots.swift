// Separate copies of MeedyaMuxer: each copy's number, the setting that allows more than one, and the Settings lock.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits (D-324, D-325, D-326): every copy takes the first free "slot" file at launch and keeps it locked until it
// ends, so the system frees the number even after a crash. The slot is the copy number shown in the window title. When
// the setting is off, a copy that finds another one open hands over its files and quits. MacRemuxHelperApp.swift calls
// all of this; src/apple/FileClaims.swift keeps the copies off each other's files.

// Foundation for files and JSON; Darwin's flock, open and close come with it.
import Foundation

/// A lock file held by `flock`. The system drops the lock when the process ends, however it ends.
final class LockFile {
    private let descriptor: Int32

    private init(_ descriptor: Int32) { self.descriptor = descriptor }

    /// How a try at the lock ended. `unusable`: the file cannot be made or the disk cannot lock it, which is not the
    /// same as another holding it.
    enum Attempt { case held(LockFile), busy, unusable }

    /// Takes the lock without waiting.
    /// O_CLOEXEC keeps the programs this app starts from holding the lock after the app has ended.
    static func attempt(_ place: URL) -> Attempt {
        let descriptor = open(place.path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard descriptor >= 0 else { return .unusable }
        guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else {
            let busy = errno == EWOULDBLOCK
            close(descriptor)
            return busy ? .busy : .unusable
        }
        return .held(LockFile(descriptor))
    }

    /// Whether another holder has the lock on this file. A missing file is not locked.
    static func isHeld(_ place: URL) -> Bool {
        let descriptor = open(place.path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
        guard descriptor >= 0 else { return false }
        defer { close(descriptor) }
        // A shared try fails only while someone holds the exclusive lock; closing lets it go again.
        return flock(descriptor, LOCK_SH | LOCK_NB) != 0 && errno == EWOULDBLOCK
    }

    /// Replaces the file's content.
    func write(_ data: Data) {
        ftruncate(descriptor, 0)
        _ = data.withUnsafeBytes { pwrite(descriptor, $0.baseAddress, $0.count, 0) }
    }

    deinit { close(descriptor) }
}

/// The copy numbers.
final class InstanceSlots {
    /// The most copies that can be open.
    static let maximum = 9
    /// The setting "Allow more than one copy of MeedyaMuxer to be open at a time". Off unless the person turns it on.
    static let settingKey = "allowMoreThanOneCopy"
    /// A key this build writes in its Info.plist. A running copy without it takes no slot (build 81 and older).
    static let infoKey = "MeedyaTakesCopySlot"

    /// The app's own folder, `~/Library/Application Support/MacRemuxHelper`, which the worker uses too.
    static var supportFolder: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/MacRemuxHelper", isDirectory: true)
    }

    /// What a slot file holds.
    struct Record: Codable, Equatable {
        var launch: String
        var pid: Int32
        var copy: Int
        var build: String
        var bundle: String
        /// When the copy started to take its slot, in seconds since 1970.
        var since: Double
    }

    let folder: URL
    private(set) var record: Record
    /// This copy's number, or nil when every slot is taken.
    private(set) var number: Int?
    private var held: LockFile?
    /// The process that installed or opened this copy and is quitting; it is not counted as another copy.
    let replacing: Int32?

    /// The installing copy's process number from the environment it gave this one.
    static func replacedProcess(_ environment: [String: String]) -> Int32? {
        environment["MEEDYA_INSTALLED_BY"].flatMap { Int32($0) }
    }

    /// The install markers (InstallPlace's variables), set empty for a copy opened with New Instance: it would otherwise
    /// inherit them from an installed copy and do the after-install steps again.
    static let newInstanceEnvironment = ["MEEDYA_INSTALLED_TO": "", "MEEDYA_INSTALLED_BY": "", "MEEDYA_EJECT": ""]

    /// Whether an install has just opened this copy: the marker is there and not empty.
    static func justInstalled(_ environment: [String: String]) -> Bool {
        !(environment["MEEDYA_INSTALLED_TO"] ?? "").isEmpty
    }

    /// Takes the first free slot in `folder`.
    init(folder: URL, build: String, bundle: String, pid: Int32 = getpid(), launch: String = UUID().uuidString,
         now: Double = Date().timeIntervalSince1970, replacing: Int32? = nil) {
        self.folder = folder
        self.replacing = replacing
        record = Record(launch: launch, pid: pid, copy: 0, build: build, bundle: bundle, since: now)
        take()
    }

    /// Takes the first free slot. Where slot files cannot be made or locked, this copy is copy 1 and nothing is held:
    /// the app must not refuse to start for that.
    func take() {
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for slot in 1...Self.maximum {
            switch LockFile.attempt(Self.place(folder, slot)) {
            case .busy:
                continue
            case .unusable:
                number = 1
                return
            case .held(let lock):
                // Emptied at once, so an earlier holder's record is never read as this one's.
                lock.write(Data())
                number = slot
                held = lock
                record.copy = slot
                if let data = try? JSONEncoder().encode(record) { lock.write(data) }
                return
            }
        }
        number = nil
    }

    /// Lets the slot go ahead of quitting, so a copy this one is about to open can take it.
    func release() {
        held?.write(Data())
        held = nil
    }

    private static func place(_ folder: URL, _ slot: Int) -> URL { folder.appendingPathComponent("slot-\(slot).lock") }

    /// The other copies open now. A slot just taken and not yet written gives a record with only its number.
    func others() -> [Record] {
        (1...Self.maximum).compactMap { slot in
            guard held == nil || slot != number, LockFile.isHeld(Self.place(folder, slot)) else { return nil }
            if let data = try? Data(contentsOf: Self.place(folder, slot)),
               let found = try? JSONDecoder().decode(Record.self, from: data), found.copy == slot {
                return found.pid == replacing ? nil : found
            }
            return Record(launch: "", pid: 0, copy: slot, build: "", bundle: "", since: 0)
        }
    }

    /// The copies that were open before this one. An unwritten record counts only below this copy's number, so that two
    /// copies launched at the same moment never both give way.
    func earlier() -> [Record] {
        others().filter { other in
            if other.since == 0 { return other.copy < (number ?? Int.max) }
            return other.since < record.since || (other.since == record.since && other.copy < (number ?? Int.max))
        }
    }

    /// Whether a launching copy hands over to an open one and quits. With every slot taken it always does.
    /// - Parameters: allowed the setting; number this copy's slot; earlierOpen a copy with a slot was open first;
    ///   olderOpen a copy that takes no slots (build 81 or older) is running.
    static func stepsAside(allowed: Bool, number: Int?, earlierOpen: Bool, olderOpen: Bool) -> Bool {
        number == nil || (!allowed && (earlierOpen || olderOpen))
    }

    /// The copy a launch hands over to: the one that started first.
    static func target(_ open: [(pid: Int32, since: Double)]) -> Int32? {
        open.min { ($0.since, $0.pid) < ($1.since, $1.pid) }?.pid
    }

    /// Why the Mac is left alone after the queue while other copies are open, or nil. The words end "because ...".
    static func finishBlocker(others: [Int], olderOpen: Bool) -> String? {
        if let number = others.min() { return "another copy of MeedyaMuxer (copy \(number)) is open" }
        return olderOpen ? "another copy of MeedyaMuxer is open" : nil
    }

    /// The window title: unchanged for copy 1, numbered from copy 2.
    static func windowTitle(_ name: String, number: Int?) -> String {
        guard let number, number > 1 else { return name }
        return "\(name) — copy \(number)"
    }

    /// The start of a notification from copy 2 and up, so it can be told from copy 1's.
    static func notificationPrefix(number: Int?) -> String {
        guard let number, number > 1 else { return "" }
        return "Copy \(number): "
    }

    /// What every worker is told about this copy: which launch holds its claims, its number, and whether another copy
    /// is open (src/engine/file_claims.py and src/engine/leftovers.py read these).
    static func workerEnvironment(launch: String, number: Int?, otherOpen: Bool) -> [String: String] {
        ["MEEDYA_INSTANCE": launch, "MEEDYA_COPY": String(number ?? 0), "MEEDYA_OTHER_COPIES": otherOpen ? "1" : "0"]
    }
}

/// Only one copy at a time may change settings: the one whose Settings window holds `settings.lock`.
final class SettingsLock: ObservableObject {
    private let place: URL
    private var held: LockFile?
    /// True while this copy holds the lock, so its controls are live.
    @Published private(set) var mine = false

    init(folder: URL) {
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        place = folder.appendingPathComponent("settings.lock")
    }

    /// When the Settings window opens or comes to the front.
    func take() {
        var allowed = held != nil
        if !allowed {
            switch LockFile.attempt(place) {
            case .held(let lock): held = lock; allowed = true
            // Where it cannot be locked at all, settings stay usable.
            case .unusable: allowed = true
            case .busy: break
            }
        }
        if mine != allowed { mine = allowed }
    }

    /// When the Settings window closes.
    func release() {
        held = nil
        if mine { mine = false }
    }
}
