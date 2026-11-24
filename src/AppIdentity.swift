import Foundation

enum AppIdentity {
    static let bundleID = "com.MeedyaSuite.MeedyaMuxer"
    static let legacyBundleID = "org.meedyasuite.MacRemuxHelper"
    static let previousBundleIDs = [
        "com.MeedyaSuite.RemuxHelper.Mac",
        "com.MeedyaSuite.RemuxHelper.mac",
        "com.MeedyaSuite.RemuxHelper",
        legacyBundleID
    ]
    private static let migrationKey = "didMigrateMeedyaMuxerPreferences"

    static func migratePreferences(
        defaults: UserDefaults = .standard,
        from previousIDs: [String] = previousBundleIDs,
        to newID: String = bundleID
    ) {
        var preferences = defaults.persistentDomain(forName: newID) ?? [:]
        guard preferences[migrationKey] as? Bool != true else { return }
        for previousID in previousIDs {
            let previous = defaults.persistentDomain(forName: previousID) ?? [:]
            preferences.merge(previous) { current, _ in current }
        }
        preferences[migrationKey] = true
        defaults.setPersistentDomain(preferences, forName: newID)
    }
}
