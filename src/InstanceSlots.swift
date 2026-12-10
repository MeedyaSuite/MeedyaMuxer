// Separate copies of MeedyaMuxer: each copy's number, the setting that allows more than one, and the Settings lock.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits (D-324, D-325, D-326): every copy takes the first free "slot" file at launch and keeps it locked until it
// ends, so the system frees the number even after a crash. The slot is the copy number shown in the window title. When
// the setting is off, a copy that finds another one open hands over its files and quits. MacRemuxHelperApp.swift calls
// all of this; src/FileClaims.swift keeps the copies off each other's files.

// Foundation for files and JSON; Darwin's flock, open and close come with it.
import Foundation

/// A lock file held by `flock`. The system drops the lock when the process ends, however it ends.
final class LockFile {
    private let descriptor: Int32

    private init(_ descriptor: Int32) { self.descriptor = descriptor }

    /// Takes the lock without waiting. Nil when another holds it or the file cannot be opened.
    /// O_CLOEXEC keeps the programs this app starts from holding the lock after the app has ended.
    static func take(_ place: URL) -> LockFile? {
        let descriptor = open(place.path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard descriptor >= 0 else { return nil }
        guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else { close(descriptor); return nil }
        return LockFile(descriptor)
    }

    /// Whether another holder has the lock on this file. A missing file is not locked.
    static func isHeld(_ place: URL) -> Bool {
        let descriptor = open(place.path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
        guard descriptor >= 0 else { return false }
        defer { close(descriptor) }
        // A shared try fails only while someone holds the exclusive lock; closing lets it go again.
        return flock(descriptor, LOCK_SH | LOCK_NB) != 0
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
    let record: Record
    /// This copy's number, or nil when every slot is taken.
    let number: Int?
    private let held: LockFile?

    /// Takes the first free slot in `folder`.
    init(folder: URL, build: String, bundle: String, pid: Int32 = getpid(), launch: String = UUID().uuidString,
         now: Double = Date().timeIntervalSince1970) {
        self.folder = folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var taken: (Int, LockFile)?
        for slot in 1...Self.maximum {
            if let lock = LockFile.take(Self.place(folder, slot)) { taken = (slot, lock); break }
        }
        number = taken?.0
        held = taken?.1
        record = Record(launch: launch, pid: pid, copy: taken?.0 ?? 0, build: build, bundle: bundle, since: now)
        if let held, let data = try? JSONEncoder().encode(record) { held.write(data) }
    }

    private static func place(_ folder: URL, _ slot: Int) -> URL { folder.appendingPathComponent("slot-\(slot).lock") }

    /// The other copies open now. A slot just taken and not yet written gives a record with only its number.
    func others() -> [Record] {
        (1...Self.maximum).compactMap { slot in
            guard slot != number, LockFile.isHeld(Self.place(folder, slot)) else { return nil }
            if let data = try? Data(contentsOf: Self.place(folder, slot)),
               let found = try? JSONDecoder().decode(Record.self, from: data), found.copy == slot { return found }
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
    /// is open (src/file_claims.py and src/leftovers.py read these).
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
        if held == nil { held = LockFile.take(place) }
        if mine != (held != nil) { mine = held != nil }
    }

    /// When the Settings window closes.
    func release() {
        held = nil
        if mine { mine = false }
    }
}
