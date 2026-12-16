// The small part of the app's settings that rules needing a test read and write.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: SettingsStore is the small interface that settings-reading rules (for example CatalogChoices) use, so
// tests can pass an in-memory dictionary instead of the real preferences. AwakeKeeper (below) uses it to read the
// "keepAwake" setting and is called by the job runner each time a piece of work starts or ends.
// Foundation: ProcessInfo, NSLock, UUID and UserDefaults (https://developer.apple.com/documentation/foundation).
import Foundation

/// Where a rule keeps its settings. The app uses its own settings (`UserDefaults`); a test uses a dictionary in memory,
/// because macOS writes a preference file into the real home folder for every named settings domain, whatever HOME says.
///
/// AnyObject limits the protocol to classes, so an in-memory test store is shared by reference and a change made by
/// one caller is seen by the others. The three methods deliberately match UserDefaults' own signatures.
protocol SettingsStore: AnyObject {
    // Read a saved value, or nil when nothing is saved under that key.
    /// Reads a saved value, or nil when nothing is saved under that key.
    func object(forKey key: String) -> Any?
    // Save a value (nil removes it) under a key.
    /// Saves a value under a key; nil removes it.
    func set(_ value: Any?, forKey key: String)
    // Forget a key, so reads return nil again.
    /// Forgets a key, so reads return nil again.
    func removeObject(forKey key: String)
}

// UserDefaults already has these three methods with exactly these signatures, so this empty extension is all it
// needs to be used as a SettingsStore. https://developer.apple.com/documentation/foundation/userdefaults
/// UserDefaults already has these three methods with exactly these signatures, so an empty extension makes it a SettingsStore.
extension UserDefaults: SettingsStore {}

/// Keeps the Mac from sleeping while any work is running (D-148). One assertion, taken when the first piece of work
/// starts and ended when the last one ends, is stopped, fails or the app quits. The display may still turn off and the
/// screen may still lock: only the Mac's own sleep, and the disks', are held off.
///
/// Several jobs may run at once, so each takes a Hold; the assertion lasts while at least one Hold exists and the
/// setting is on. @unchecked Sendable tells the compiler the class is safe to share between threads because every
/// access to its state goes through `lock` (the compiler cannot verify that itself).
/// ProcessInfo is part of Foundation: https://developer.apple.com/documentation/foundation
final class AwakeKeeper: @unchecked Sendable {
    /// The two operating-system calls, held as closures so a test can replace them and count calls without really
    /// stopping the Mac sleeping.
    struct System {
        // Starts an assertion with a reason; returns an opaque token that is later given to `end`.
        var begin: (_ reason: String) -> Any
        // Ends the assertion that `begin` returned the token for.
        var end: (Any) -> Void

        // The real implementation, used by the app.
        static let live = System(
            // A closure; $0 is the reason text.
            begin: {
                // Asks macOS not to idle-sleep the Mac, and not to terminate this app automatically or suddenly while work runs.
                ProcessInfo.processInfo.beginActivity(
                    // idleSystemSleepDisabled stops idle sleep only; the display may still sleep. The other two stop the app being quit by the system to save power.
                    options: [.idleSystemSleepDisabled, .automaticTerminationDisabled, .suddenTerminationDisabled],
                    reason: $0)
            },
            // Hands the token back; as! forces the cast because only this closure created it, so it is always an NSObjectProtocol.
            end: { ProcessInfo.processInfo.endActivity($0 as! NSObjectProtocol) })
    }

    /// One piece of work that needs the Mac awake. It is let go by `release()`, or when it goes out of use.
    ///
    /// Holds are reference-counted by Swift: when the last reference to one goes away, deinit releases it, so a Hold
    /// forgotten by an error path still ends.
    final class Hold {
        // weak: a Hold must not keep the AwakeKeeper alive (avoids a reference cycle).
        private weak var keeper: AwakeKeeper?
        // Unique key for this Hold in the keeper's dictionary.
        private let id = UUID()
        // Only AwakeKeeper itself (same file) can make a Hold; registers it straight away.
        /// Only AwakeKeeper itself (this file) can make a Hold; it registers the Hold at once.
        fileprivate init(_ keeper: AwakeKeeper, _ why: String) { self.keeper = keeper; keeper.add(id, why) }
        // Ends this Hold. Safe to call twice: the second call finds nothing to remove.
        /// Ends this Hold. Safe to call twice: the second call finds nothing to remove.
        func release() { keeper?.remove(id) }
        // Runs when the last reference to the Hold disappears.
        /// Runs when the last reference to the Hold disappears, which also releases it.
        deinit { release() }
    }

    // UserDefaults key for the "keep awake" setting.
    static let key = "keepAwake"
    // The one keeper the whole app uses, wired to the real settings and the real system calls.
    static let shared = AwakeKeeper(store: UserDefaults.standard, system: .live)

    // Where the setting is read from.
    private let store: SettingsStore
    // The operating-system calls.
    private let system: System
    // Guards `holds` and `activity`, which are touched from several threads.
    private let lock = NSLock()
    // Each live Hold and the reason it gave, for the assertion text.
    private var holds: [UUID: String] = [:]
    // The token of the running assertion, or nil when none is active.
    private var activity: Any?
    /// Told, in words, when the assertion is taken and when it is let go.
    /// Told, in words, when the assertion is taken and when it is let go.
    /// Called outside the lock, so it may call back into the keeper.
    var say: ((String) -> Void)? // optional, so a keeper with no listener says nothing

    // Inputs: the settings to read and the system calls to use (tests pass stand-ins).
    /// Keeps the settings store and the system calls (tests pass stand-ins).
    init(store: SettingsStore, system: System) {
        // Keep the settings.
        self.store = store
        // Keep the system calls.
        self.system = system
    }

    /// The setting: on unless the person turned it off.
    // Reads the Bool; `as? Bool ?? true` means a missing or wrongly typed value counts as on.
    var enabled: Bool { store.object(forKey: Self.key) as? Bool ?? true }
    // Whether an assertion is currently held. `defer` unlocks when the closure ends, after `return` has computed its value.
    var isActive: Bool { lock.lock(); defer { lock.unlock() }; return activity != nil }
    // How many Holds are live.
    var holding: Int { lock.lock(); defer { lock.unlock() }; return holds.count }

    /// Starts a Hold for one piece of work. `why` is a short label such as "Remux" shown in the assertion text.
    func hold(_ why: String) -> Hold { Hold(self, why) }

    /// After the setting changes.
    // Re-evaluates immediately so turning the setting off ends a running assertion and turning it on starts one.
    /// Re-evaluates at once, so turning the setting off ends a running assertion and turning it on starts one.
    func settingChanged() { update() }

    /// For quitting: nothing stays held.
    // Drops every Hold (the app is quitting) and ends the assertion.
    /// Drops every Hold (the app is quitting) and ends the assertion.
    func releaseAll() {
        // Empty the dictionary under the lock.
        lock.lock(); holds = [:]; lock.unlock()
        // Then end the assertion if it is running.
        update()
    }

    // Record a Hold and refresh the assertion. update() is called after unlocking because it takes the lock itself (NSLock is not re-entrant).
    /// Records a Hold and refreshes the assertion; update() is called after unlocking because it takes the lock itself (NSLock is not re-entrant).
    fileprivate func add(_ id: UUID, _ why: String) { lock.lock(); holds[id] = why; lock.unlock(); update() }
    // Forget a Hold. Only refreshes the assertion if the Hold was really present.
    /// Forgets a Hold; refreshes the assertion only if the Hold was really present.
    fileprivate func remove(_ id: UUID) {
        // removeValue returns the old value, or nil if the id was not there.
        lock.lock(); let had = holds.removeValue(forKey: id) != nil; lock.unlock()
        // Skip the refresh when nothing changed.
        if had { update() }
    }

    // Bring the assertion in line with the setting and the Holds: begin it when wanted and not running, end it when running
    // and not wanted. Sends a message to `say` after releasing the lock, so listeners cannot deadlock the keeper.
    /// Brings the assertion in line with the setting and the Holds, and tells `say` after releasing the lock so listeners cannot deadlock the keeper.
    private func update() {
        // Take the lock for the whole decision.
        lock.lock()
        // Work to protect and the person has not turned the setting off.
        let wanted = enabled && !holds.isEmpty
        // Text to announce, if the state changes.
        var message: String?
        // Needed but not yet running: start it.
        if wanted, activity == nil {
            // Distinct reasons, sorted for a stable message, joined with commas.
            let reasons = Set(holds.values).sorted().joined(separator: ", ")
            // Take the assertion; the stored token is needed to end it.
            activity = system.begin("MeedyaMuxer is working (\(reasons)); the Mac is kept awake until it has finished")
            // Words for the Run Log.
            message = "Keeping the Mac awake"
        // Running but no longer wanted: end it.
        } else if !wanted, let current = activity {
            // Release the assertion.
            system.end(current)
            // No assertion any more.
            activity = nil
            // Words for the Run Log.
            message = "No longer keeping the Mac awake"
        }
        // Release the lock before calling out.
        lock.unlock()
        // Announce only when something changed.
        if let message { say?(message) }
    }
}

