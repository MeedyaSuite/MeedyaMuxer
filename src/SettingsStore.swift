// The small part of the app's settings that rules needing a test read and write.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// Where a rule keeps its settings. The app uses its own settings (`UserDefaults`); a test uses a dictionary in memory,
/// because macOS writes a preference file into the real home folder for every named settings domain, whatever HOME says.
protocol SettingsStore: AnyObject {
    func object(forKey key: String) -> Any?
    func set(_ value: Any?, forKey key: String)
    func removeObject(forKey key: String)
}

extension UserDefaults: SettingsStore {}

/// Keeps the Mac from sleeping while any work is running (D-148). One assertion, taken when the first piece of work
/// starts and ended when the last one ends, is stopped, fails or the app quits. The display may still turn off and the
/// screen may still lock: only the Mac's own sleep, and the disks', are held off.
final class AwakeKeeper: @unchecked Sendable {
    struct System {
        var begin: (_ reason: String) -> Any
        var end: (Any) -> Void

        static let live = System(
            begin: {
                ProcessInfo.processInfo.beginActivity(
                    options: [.idleSystemSleepDisabled, .automaticTerminationDisabled, .suddenTerminationDisabled],
                    reason: $0)
            },
            end: { ProcessInfo.processInfo.endActivity($0 as! NSObjectProtocol) })
    }

    /// One piece of work that needs the Mac awake. It is let go by `release()`, or when it goes out of use.
    final class Hold {
        private weak var keeper: AwakeKeeper?
        private let id = UUID()
        fileprivate init(_ keeper: AwakeKeeper, _ why: String) { self.keeper = keeper; keeper.add(id, why) }
        func release() { keeper?.remove(id) }
        deinit { release() }
    }

    static let key = "keepAwake"
    static let shared = AwakeKeeper(store: UserDefaults.standard, system: .live)

    private let store: SettingsStore
    private let system: System
    private let lock = NSLock()
    private var holds: [UUID: String] = [:]
    private var activity: Any?
    /// Told, in words, when the assertion is taken and when it is let go.
    var say: ((String) -> Void)?

    init(store: SettingsStore, system: System) {
        self.store = store
        self.system = system
    }

    /// The setting: on unless the person turned it off.
    var enabled: Bool { store.object(forKey: Self.key) as? Bool ?? true }
    var isActive: Bool { lock.lock(); defer { lock.unlock() }; return activity != nil }
    var holding: Int { lock.lock(); defer { lock.unlock() }; return holds.count }

    func hold(_ why: String) -> Hold { Hold(self, why) }

    /// After the setting changes.
    func settingChanged() { update() }

    /// For quitting: nothing stays held.
    func releaseAll() {
        lock.lock(); holds = [:]; lock.unlock()
        update()
    }

    fileprivate func add(_ id: UUID, _ why: String) { lock.lock(); holds[id] = why; lock.unlock(); update() }
    fileprivate func remove(_ id: UUID) {
        lock.lock(); let had = holds.removeValue(forKey: id) != nil; lock.unlock()
        if had { update() }
    }

    private func update() {
        lock.lock()
        let wanted = enabled && !holds.isEmpty
        var message: String?
        if wanted, activity == nil {
            let reasons = Set(holds.values).sorted().joined(separator: ", ")
            activity = system.begin("MeedyaMuxer is working (\(reasons)); the Mac is kept awake until it has finished")
            message = "Keeping the Mac awake"
        } else if !wanted, let current = activity {
            system.end(current)
            activity = nil
            message = "No longer keeping the Mac awake"
        }
        lock.unlock()
        if let message { say?(message) }
    }
}

