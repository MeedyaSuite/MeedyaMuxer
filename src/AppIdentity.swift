// Define MeedyaMuxer’s bundle identity and migrate older preference keys.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// Defines the bundle identity and previous preference domains for migration.
enum AppIdentity {
    // The current identifier is shared by the bundle, preferences and external integrations.
    static let bundleID = "com.MeedyaSuite.MeedyaMuxer"
    // The earliest preference domain remains a migration source.
    static let legacyBundleID = "org.meedyasuite.MacRemuxHelper"
    // Read older preference domains in order of priority.
    static let previousBundleIDs = [
        "com.MeedyaSuite.RemuxHelper.Mac",
        "com.MeedyaSuite.RemuxHelper.mac",
        "com.MeedyaSuite.RemuxHelper",
        legacyBundleID
    ]
    // Mark successful migration inside the destination domain.
    private static let migrationKey = "didMigrateMeedyaMuxerPreferences"

    /// Copy legacy preferences only where the current domain has no value.
    static func migratePreferences(
        defaults: UserDefaults = .standard,
        from previousIDs: [String] = previousBundleIDs,
        to newID: String = bundleID
    ) {
        // Start with the destination values so explicitly chosen settings take precedence.
        var preferences = defaults.persistentDomain(forName: newID) ?? [:]
        // An already migrated domain is authoritative.
        guard preferences[migrationKey] as? Bool != true else { return }
        for previousID in previousIDs {
            // Read each historical preference domain without modifying it.
            let previous = defaults.persistentDomain(forName: previousID) ?? [:]
            // Swift’s merge closure keeps the current value if several domains define a key.
            preferences.merge(previous) { current, _ in current }
        }
        // Set the completion marker in the dictionary that is being saved.
        preferences[migrationKey] = true
        // Write one merged destination snapshot after reading all source domains.
        defaults.setPersistentDomain(preferences, forName: newID)
    }
}
