// Settings held in memory for the Swift checks, so that no check writes a preference file anywhere.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits the project: the app reads and writes user preferences through the SettingsStore protocol (normally
// backed by UserDefaults, which writes a plist on disk). The Swift check programs compile this file with the app
// source and pass a MemorySettings instead, so a test run can never change the real preferences.

// Import Foundation for the Any/dictionary types used here.
import Foundation  // Foundation supplies the dictionary and Any types used here

/// An in-memory stand-in for the app's preference store. final: nothing subclasses it. Conforms to SettingsStore,
/// so it must offer object(forKey:), set(_:forKey:) and removeObject(forKey:) exactly as UserDefaults does.
final class MemorySettings: SettingsStore {
    // The stored values, keyed by preference name. private(set): checks may read it to assert on contents but only this class writes it.
    private(set) var values: [String: Any] = [:]
    /// Read a preference: returns the stored value or nil when the key was never set (UserDefaults behaves the same).
    func object(forKey key: String) -> Any? { values[key] }
    /// Write a preference; passing nil as the value clears it, because assigning nil to a dictionary key removes the entry.
    func set(_ value: Any?, forKey key: String) { values[key] = value }
    /// Remove a preference so later reads return nil.
    func removeObject(forKey key: String) { values[key] = nil }
}
