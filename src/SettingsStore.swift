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
