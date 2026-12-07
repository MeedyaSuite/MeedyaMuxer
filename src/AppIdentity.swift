// Define MeedyaMuxer’s bundle identity and migrate older preference keys.
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: SettingsStore and the app start-up (MacRemuxHelperApp.swift calls migratePreferences() once at launch) read the
// bundle identifiers from here; InstallApp.swift and InstallPlace.swift use them to recognise an earlier copy of the app as
// "ours". The app has been renamed twice, and macOS stores preferences per bundle identifier (a "preference domain"),
// so without a copy step a person's settings would seem to vanish after an update. Nothing here reads or writes files directly:
// all storage goes through UserDefaults (https://developer.apple.com/documentation/foundation/userdefaults).

// Foundation: UserDefaults, which reads and writes preference domains.
import Foundation

/// Defines the bundle identity and previous preference domains for migration.
/// Used as a namespace (an enum with no cases cannot be created by mistake). Also lists the earlier identifiers so other
/// code can recognise an older install of this app.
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

    /// Copy older preference domains into the current one, once.
    /// Rules: a value already in the current domain always wins; among older domains the earlier one in `previousIDs` wins; the
    /// older domains are only read, never changed or removed; and a marker key is saved so the copy runs once. The result is
    /// written in one call after every source has been read.
    /// - Parameter defaults: The preference store; tests pass their own, the app uses the standard one.
    /// - Parameter previousIDs: Older domain names, highest priority first.
    /// - Parameter newID: The current domain to fill.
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
        // Go through the older domains from highest to lowest priority.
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
