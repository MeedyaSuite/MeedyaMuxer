// Settings held in memory for the Swift checks, so that no check writes a preference file anywhere.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

final class MemorySettings: SettingsStore {
    private(set) var values: [String: Any] = [:]
    func object(forKey key: String) -> Any? { values[key] }
    func set(_ value: Any?, forKey key: String) { values[key] = value }
    func removeObject(forKey key: String) { values[key] = nil }
}
