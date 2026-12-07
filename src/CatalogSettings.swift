// Present catalog settings and credits, and store provider credentials in the macOS Keychain.
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import Security
import SwiftUI

/// Reads and writes one secret in the Keychain, named by service and account.
struct SecretStore {
    var read: (_ service: String, _ account: String) throws -> Data?
    var write: (_ data: Data, _ service: String, _ account: String) throws -> Void
    var delete: (_ service: String, _ account: String) throws -> Void

    private static func query(_ service: String, _ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account
        ]
    }

    /// Translate a failed Keychain status into a caller-visible error.
    private static func check(_ status: OSStatus) throws {
        if status != errSecSuccess {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
        }
    }

    static let keychain = SecretStore(
        read: { service, account in
            var request = query(service, account)
            request[kSecReturnData as String] = true
            request[kSecMatchLimit as String] = kSecMatchLimitOne
            var result: CFTypeRef?
            let status = SecItemCopyMatching(request as CFDictionary, &result)
            if status == errSecItemNotFound { return nil }
            try check(status)
            guard let data = result as? Data else { throw CocoaError(.fileReadCorruptFile) }
            return data
        },
        write: { data, service, account in
            let item = query(service, account)
            let attributes: [String: Any] = [kSecValueData as String: data]
            let status = SecItemUpdate(item as CFDictionary, attributes as CFDictionary)
            if status == errSecItemNotFound {
                try check(SecItemAdd(item.merging(attributes) { _, new in new } as CFDictionary, nil))
            } else {
                try check(status)
            }
        },
        delete: { service, account in
            let status = SecItemDelete(query(service, account) as CFDictionary)
            if status != errSecItemNotFound { try check(status) }
        })
}

/// Stores catalog secrets in the macOS Keychain and separates them by provider account.
struct TVDBCredentials: Codable {
    var key = ""
    var pin = ""

    /// Marks an account whose item no longer needs to be looked for under the old name.
    private static func movedKey(_ account: String) -> String { "keychainMoved." + account }

    /// Read stored catalog settings without placing secrets in preferences.
    /// An item saved under the earliest app name is moved the first time. The old name is not read again.
    static func load(account: String = "TheTVDB", store: SecretStore = .keychain,
                     defaults: UserDefaults = .standard) throws -> Self {
        if let data = try store.read(AppIdentity.bundleID, account) {
            return try JSONDecoder().decode(Self.self, from: data)
        }
        guard !defaults.bool(forKey: Self.movedKey(account)) else { return Self() }
        // A refused or failed read throws here, so the move is tried again another time.
        guard let old = try store.read(AppIdentity.legacyBundleID, account) else {
            defaults.set(true, forKey: Self.movedKey(account))
            return Self()
        }
        let value = try JSONDecoder().decode(Self.self, from: old)
        do {
            try store.write(old, AppIdentity.bundleID, account)
            defaults.set(true, forKey: Self.movedKey(account))
        } catch {
            // The setting still works. The copy is tried again at the next read.
        }
        return value
    }

    /// Update the account’s Keychain item, or remove it when settings are cleared.
    func save(account: String = "TheTVDB", store: SecretStore = .keychain,
              defaults: UserDefaults = .standard) throws {
        let trimmed = Self(key: key.trimmingCharacters(in: .whitespacesAndNewlines),
                           pin: pin.trimmingCharacters(in: .whitespacesAndNewlines))
        if trimmed.key.isEmpty {
            // Clearing a setting removes the secret, including the copy under the old name, so it cannot return.
            try store.delete(AppIdentity.bundleID, account)
            try store.delete(AppIdentity.legacyBundleID, account)
        } else {
            try store.write(try JSONEncoder().encode(trimmed), AppIdentity.bundleID, account)
        }
        // The saved choice now replaces anything under the old name, including an empty one.
        defaults.set(true, forKey: Self.movedKey(account))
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

/// The words and web addresses for crediting MusicBrainz and the Cover Art Archive, in one place so Settings, Credits
/// and the Metadata tab say the same thing (D-243, D-246).
enum CatalogCredit {
    /// The credit line.
    static let musicLine = "Music data from MusicBrainz"
    /// MusicBrainz's home page.
    static let musicBrainzURL = URL(string: "https://musicbrainz.org/")!
    /// What the music lookup sends and under what terms, in plain words.
    static let musicCaption = "Looks up songs and albums in MusicBrainz, a free service that needs no key. Only the artist, title and album names "
        + "are sent, with the length, ISRC code or MusicBrainz ID when the file has them; never the file, its name or its folder. "
        + "The app makes at most one request a second, and MusicBrainz is used here for non-commercial use. Cover pictures come from the Cover Art Archive. "
        + "MusicBrainz data is public domain (CC0); cover art has its own licences. A music lookup is switched on for each audio export in the queue."
}

/// The choices for automatic lookup: how it starts, which catalogs it searches for episodes and for films, and what it
/// does when it is not sure (D-213 to D-217). A catalog without its key or data folder is dimmed with the reason.
private struct AutomaticLookupSettings: View {
    let configured: [CatalogProvider: Bool]
    @AppStorage(CatalogChoices.modeKey) private var mode = LookupMode.automatic.rawValue
    @AppStorage(CatalogChoices.uncertainKey) private var uncertain = UncertainChoice.ask.rawValue
    @State private var refresh = 0

    private var store: UserDefaults { .standard }

    /// Ticked unless the person has chosen: every configured catalog.
    private func ticked(_ provider: CatalogProvider, episode: Bool) -> Bool {
        _ = refresh
        guard configured[provider] == true else { return false }
        return CatalogChoices.providers(episode: episode, in: store).map { $0.contains(provider) } ?? true
    }

    private func toggle(_ provider: CatalogProvider, episode: Bool) -> Binding<Bool> {
        Binding(get: { ticked(provider, episode: episode) }, set: { on in
            var chosen = CatalogProvider.allCases.filter { ticked($0, episode: episode) }
            chosen.removeAll { $0 == provider }
            if on { chosen.append(provider) }
            CatalogChoices.setProviders(CatalogProvider.allCases.filter { chosen.contains($0) }, episode: episode, in: store)
            refresh += 1
        })
    }

    private func reason(_ provider: CatalogProvider) -> String {
        switch provider {
        case .apple: return ""
        case .tvdb: return "needs your TheTVDB key"
        case .tmdb: return "needs your TMDB token"
        case .imdb: return "needs the IMDb data folder"
        }
    }

    private func column(_ title: String, episode: Bool) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.headline)
            ForEach(CatalogProvider.allCases) { provider in
                let available = configured[provider] == true
                Toggle(available ? provider.title : "\(provider.title) (\(reason(provider)))",
                       isOn: toggle(provider, episode: episode))
                    .disabled(!available)
            }
        }
    }

    /// MusicBrainz for songs and albums: ticked unless the person unticks it (D-243). It needs no key.
    private var musicRow: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Music, search").font(.headline)
            Toggle("MusicBrainz (music)", isOn: Binding(get: { _ = refresh; return CatalogChoices.musicBrainzOn(in: store) },
                                                       set: { CatalogChoices.setMusicBrainz($0, in: store); refresh += 1 }))
            Text(CatalogCredit.musicCaption)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    var body: some View {
        Section("Automatic Lookup") {
            Picker("When a lookup runs", selection: $mode) {
                ForEach(LookupMode.allCases) { Text($0.title).tag($0.rawValue) }
            }
            .help("Automatic searches the catalogs ticked below on its own. The other asks which catalogs to search each time (it offers Always Use These).")
            Picker("When a lookup is not sure", selection: $uncertain) {
                ForEach(UncertainChoice.allCases) { Text($0.title).tag($0.rawValue) }
            }
            Text("A match is applied on its own only when it is clearly the right one. Otherwise the lookup waits and asks which entry the file is. "
                 + "If you leave a run unattended, choose Hold for review: the run carries on and the unsure files are listed in the Queue tab at the end.")
                .font(.callout)
                .foregroundStyle(.secondary)
            column("TV episodes, search", episode: true)
            column("Films, search", episode: false)
            musicRow
            Text("Order of precedence: Apple TV, TheTVDB, TMDB, IMDb. Apple TV's values win; the others fill gaps and add their IDs. "
                 + "Look Up & Tag in the Metadata tab always stays manual.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
    }
}

/// Presents provider configuration and the local IMDb dataset location.
struct CatalogSettings: View {
    @StateObject private var model = CatalogSettingsModel()
    @AppStorage("imdbDatasetDirectory") private var imdbDirectory = ""

    var body: some View {
        SettingsPage(title: SettingsSection.catalogs.title) {
            SecureField("TheTVDB API Key", text: $model.credentials.key)
            SecureField("Subscriber PIN (Optional)", text: $model.credentials.pin)
            SettingNote(summary: "Enter your key to enable TheTVDB lookups. Save with an empty key to disable them.")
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
            SettingNote(summary: "IMDb uses local title.basics and title.episode TSV or TSV.GZ datasets.")
            Link("Download IMDb datasets", destination: URL(string: "https://developer.imdb.com/non-commercial-datasets/")!)
            Link(CatalogCredit.musicLine, destination: CatalogCredit.musicBrainzURL)
            AutomaticLookupSettings(configured: [
                .apple: true,
                .tvdb: !model.credentials.key.trimmingCharacters(in: .whitespaces).isEmpty,
                .tmdb: !model.tmdb.key.trimmingCharacters(in: .whitespaces).isEmpty,
                .imdb: !imdbDirectory.trimmingCharacters(in: .whitespaces).isEmpty])
        }
        .onAppear {
            model.load()
            model.loadTMDB()
        }
    }
}

/// Displays catalog attribution, including the complete required TMDB notice.
struct CatalogCredits: View {
    var body: some View {
        SettingsPage(title: SettingsSection.credits.title) {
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
            Link(CatalogCredit.musicLine, destination: CatalogCredit.musicBrainzURL)
            Text("Cover pictures from the Cover Art Archive. MusicBrainz data is public domain (CC0); cover art has its own licences.")
                .font(.footnote)
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Link("IMDb non-commercial datasets", destination: URL(string: "https://developer.imdb.com/non-commercial-datasets/")!)
            Link("MKVToolNix, included in this app (GPL-2.0-or-later)", destination: URL(string: "https://mkvtoolnix.download/")!)
            Text("The licence, the Qt notice and where to get the source code are in the app's Resources folder, in MKVToolNix Notices. A newer MKVToolNix that you installed yourself is used instead when there is one.")
                .font(.footnote)
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
