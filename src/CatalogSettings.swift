// Present catalog settings and credits, and store provider credentials in the macOS Keychain.
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import Security
import SwiftUI

/// Stores catalog secrets in the macOS Keychain and separates them by provider account.
struct TVDBCredentials: Codable {
    var key = ""
    var pin = ""

    /// Describe the service and account for a generic-password Keychain lookup.
    private static func query(_ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            // Keep the service stable across bundle ID upgrades.
            kSecAttrService as String: AppIdentity.legacyBundleID,
            kSecAttrAccount as String: account
        ]
    }

    /// Read stored catalog settings without placing secrets in preferences.
    static func load(account: String = "TheTVDB") throws -> Self {
        var request = query(account)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return Self() }
        try check(status)
        guard let data = result as? Data else { throw CocoaError(.fileReadCorruptFile) }
        return try JSONDecoder().decode(Self.self, from: data)
    }

    /// Update the account’s Keychain item, or remove it when settings are cleared.
    func save(account: String = "TheTVDB") throws {
        let query = Self.query(account)
        let trimmed = Self(key: key.trimmingCharacters(in: .whitespacesAndNewlines),
                           pin: pin.trimmingCharacters(in: .whitespacesAndNewlines))
        if trimmed.key.isEmpty {
            let status = SecItemDelete(query as CFDictionary)
            if status != errSecItemNotFound { try Self.check(status) }
            return
        }
        let attributes: [String: Any] = [kSecValueData as String: try JSONEncoder().encode(trimmed)]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            try Self.check(SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil))
        } else {
            try Self.check(status)
        }
    }

    /// Translate a failed Keychain status into a caller-visible error.
    private static func check(_ status: OSStatus) throws {
        if status != errSecSuccess {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
        }
    }
}

/// Bridges catalog preferences and Keychain operations to the Settings form.
@MainActor
private final class CatalogSettingsModel: ObservableObject {
    @Published var credentials = TVDBCredentials()
    @Published private(set) var status = ""
    @Published private(set) var loaded = false
    @Published var tmdb = TVDBCredentials()
    @Published private(set) var tmdbLoaded = false
    @Published private(set) var tmdbStatus = ""

    /// Load the TMDB credential into the temporary Settings model.
    func loadTMDB() {
        guard !tmdbLoaded else { return }
        do {
            tmdb = try TVDBCredentials.load(account: "TMDB")
            tmdbLoaded = true
        } catch {
            tmdbStatus = "Could not read TMDB settings from Keychain."
        }
    }

    /// Save or clear the TMDB credential through its own Keychain account.
    func saveTMDB() {
        do {
            try tmdb.save(account: "TMDB")
            tmdbStatus = tmdb.key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                ? "TMDB lookup disabled." : "TMDB settings saved."
        } catch {
            tmdbStatus = "Could not save TMDB settings to Keychain."
        }
    }

    /// Read TheTVDB’s Keychain settings into the temporary form model.
    func load() {
        guard !loaded else { return }
        do {
            credentials = try TVDBCredentials.load()
            loaded = true
            status = ""
        } catch {
            status = "Could not read TheTVDB settings from Keychain."
        }
    }

    /// Validate and save the provider settings from the form.
    func save() {
        do {
            try credentials.save()
            let enabled = !credentials.key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            if !enabled { credentials = TVDBCredentials() }
            status = enabled ? "TheTVDB settings saved." : "TheTVDB lookup disabled."
        } catch {
            status = "Could not save TheTVDB settings to Keychain."
        }
    }
}

/// Presents provider configuration and the local IMDb dataset location.
struct CatalogSettings: View {
    @StateObject private var model = CatalogSettingsModel()
    @AppStorage("imdbDatasetDirectory") private var imdbDirectory = ""

    var body: some View {
        Form {
            SecureField("TheTVDB API Key", text: $model.credentials.key)
            SecureField("Subscriber PIN (Optional)", text: $model.credentials.pin)
            Text("Enter your key to enable TheTVDB lookups. Save with an empty key to disable them.")
                .font(.callout)
                .foregroundStyle(.secondary)
            Button("Save TheTVDB Settings", action: model.save).disabled(!model.loaded)
            if !model.status.isEmpty {
                Text(model.status).font(.callout)
            }
            Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!)
            SecureField("TMDB Read Access Token", text: $model.tmdb.key)
            Button("Save TMDB Settings", action: model.saveTMDB).disabled(!model.tmdbLoaded)
            if !model.tmdbStatus.isEmpty {
                Text(model.tmdbStatus).font(.callout)
            }
            HStack {
                TextField("IMDb Dataset Folder", text: $imdbDirectory)
                Button("Choose…") {
                    let panel = NSOpenPanel()
                    panel.canChooseFiles = false
                    panel.canChooseDirectories = true
                    if panel.runModal() == .OK, let folder = panel.url {
                        imdbDirectory = folder.path
                    }
                }
            }
            Text("IMDb uses local title.basics and title.episode TSV or TSV.GZ datasets.")
                .font(.callout)
                .foregroundStyle(.secondary)
            Link("Download IMDb datasets", destination: URL(string: "https://developer.imdb.com/non-commercial-datasets/")!)
        }
        .padding(20)
        .frame(width: 420)
        .onAppear {
            model.load()
            model.loadTMDB()
        }
    }
}

/// Displays catalog attribution, including the complete required TMDB notice.
struct CatalogCredits: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!)
            Link(destination: URL(string: "https://www.themoviedb.org/")!) {
                if let path = Bundle.main.url(forResource: "TMDB-Approved", withExtension: "png"),
                   let logo = NSImage(contentsOf: path) {
                    Image(nsImage: logo).resizable().scaledToFit().frame(width: 72).accessibilityLabel("TMDB")
                } else {
                    Text("The Movie Database")
                }
            }
            Text("This product uses the TMDB API but is not endorsed or certified by TMDB.")
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Link("IMDb non-commercial datasets", destination: URL(string: "https://developer.imdb.com/non-commercial-datasets/")!)
        }
        .padding(20)
        .frame(width: 420, alignment: .leading)
    }
}
