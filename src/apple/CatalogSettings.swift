// File purpose: the Settings pages for the online catalogs the app can look films and episodes up in (TheTVDB, TMDB and
// IMDb), the Credits page that shows their required attribution, and the Keychain code that keeps the secret keys safe.
// How it fits: CatalogSettings and CatalogCredits are shown by the Settings window (SettingsPage and SettingsSection are
// defined elsewhere in src). The catalog lookups themselves read the same Keychain items through TVDBCredentials.
// Secrets (the TheTVDB key and PIN, the TMDB token) are never written to UserDefaults; only a "moved" flag is.
// Keychain Services: https://developer.apple.com/documentation/security/keychain-services
// Present catalog settings and credits, and store provider credentials in the macOS Keychain.
// Copyright © 2026 MWBM Partners. All rights reserved.

// AppKit is used for NSOpenPanel (folder chooser) and NSImage (the TMDB logo). https://developer.apple.com/documentation/appkit
import AppKit
// Security is the Keychain API (SecItemAdd, SecItemUpdate and so on). https://developer.apple.com/documentation/security
import Security
// SwiftUI draws the pages. https://developer.apple.com/documentation/swiftui
import SwiftUI

/// Reads, writes and deletes one secret in the macOS Keychain, identified by a service name and an account name.
/// It is a struct of three closures rather than a protocol so tests can pass a fake store and never touch the real Keychain.
/// Errors: any Keychain failure is thrown as an NSError in the OSStatus error domain (see `check`).
/// Side effects: only the `keychain` instance below talks to the real Keychain.
struct SecretStore {
    // Returns the stored bytes, or nil when no item exists for this service and account.
    var read: (_ service: String, _ account: String) throws -> Data?
    // Creates the item, or replaces its data if it already exists.
    var write: (_ data: Data, _ service: String, _ account: String) throws -> Void
    // Removes the item; a missing item is not an error (see the keychain instance).
    var delete: (_ service: String, _ account: String) throws -> Void

    /// The base Keychain query that names one generic-password item.
    /// - Parameters: service is the app's bundle id; account tells the providers apart (for example "TheTVDB" or "TMDB").
    /// - Returns: a dictionary of kSec... attributes, as the Keychain API wants (kSecClassGenericPassword is the item kind for app secrets).
    private static func query(_ service: String, _ account: String) -> [String: Any] {
        // A dictionary literal; the single expression is returned without `return` (implicit return, Swift 5.1+).
        [
            // The item class: a generic password (app-owned secret).
            kSecClass as String: kSecClassGenericPassword,
            // Which app or part of the app owns the item.
            kSecAttrService as String: service,
            // Which login or provider inside that service.
            kSecAttrAccount as String: account
        ]
    }

    /// Translate a failed Keychain status into a caller-visible error.
    private static func check(_ status: OSStatus) throws {
        // errSecSuccess is 0; any other value is a failure code.
        if status != errSecSuccess {
            // NSOSStatusErrorDomain lets callers see the original Keychain code (for example user cancelled, or access denied).
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
        }
    }

    /// The real store, backed by Keychain Services. Static so everyone shares the one implementation.
    /// Each closure maps to one SecItem call; errors are thrown, never swallowed.
    // The query for each Keychain call comes from `query(service, account)` above; the closures below are read, write and delete.
    static let keychain = SecretStore(
        // read: look the item up and return its data.
        read: { service, account in
            // Start from the identifying query.
            var request = query(service, account)
            // Ask the Keychain to return the item's data (not just attributes).
            request[kSecReturnData as String] = true
            // Only the first match; there should be only one anyway.
            request[kSecMatchLimit as String] = kSecMatchLimitOne
            // SecItemCopyMatching fills this reference with the result.
            var result: CFTypeRef?
            // Run the lookup; `&result` passes the address the API fills in.
            let status = SecItemCopyMatching(request as CFDictionary, &result)
            // Not found is a normal answer (nothing saved yet), so return nil rather than throwing.
            if status == errSecItemNotFound { return nil }
            // Any other failure is thrown.
            try check(status)
            // A found item that is not Data means the Keychain gave something unexpected; report it as corrupt.
            guard let data = result as? Data else { throw CocoaError(.fileReadCorruptFile) }
            // Return the stored secret bytes.
            return data
        },
        // write: update the item if it exists, otherwise add it.
        write: { data, service, account in
            // The query identifying the item.
            let item = query(service, account)
            // The new data to store (kSecValueData is the secret itself).
            let attributes: [String: Any] = [kSecValueData as String: data]
            // SecItemUpdate changes an existing item and returns errSecItemNotFound when there is none.
            let status = SecItemUpdate(item as CFDictionary, attributes as CFDictionary)
            // No item yet.
            if status == errSecItemNotFound {
                // Add one: merge the identifying attributes with the data (the closure keeps the new value on a clash), then check the status.
                try check(SecItemAdd(item.merging(attributes) { _, new in new } as CFDictionary, nil))
            // The item existed.
            } else {
                // Any update failure is thrown (including a refused access).
                try check(status)
            }
        },
        // delete: remove the item.
        delete: { service, account in
            // SecItemDelete removes it and returns a status.
            let status = SecItemDelete(query(service, account) as CFDictionary)
            // Already absent is fine; any other failure is thrown.
            if status != errSecItemNotFound { try check(status) }
        })
}

/// The secrets for one online catalog: an API key and an optional PIN, stored together as one JSON blob in the Keychain.
/// The name is historical (it began with TheTVDB); the same type also holds the TMDB token in `key` (see CatalogSettingsModel.tmdb).
/// Codable: https://developer.apple.com/documentation/swift/codable
struct TVDBCredentials: Codable {
    // The API key (for TMDB, the read access token). An empty string means the catalog is not set up.
    var key = ""
    // TheTVDB's optional subscriber PIN. Empty for catalogs that do not use one.
    var pin = ""

    /// The UserDefaults key that records an account no longer needs checking under the old app name.
    /// The value is only a yes/no flag; no secret is kept in preferences.
    // One-expression function: the account name prefixed by "keychainMoved.".
    /// The settings key of the yes/no "moved to Keychain" flag for an account.
    private static func movedKey(_ account: String) -> String { "keychainMoved." + account }

    /// Read the saved credentials for an account without putting secrets in preferences.
    /// An item saved under the earliest app name (AppIdentity.legacyBundleID) is copied to the current name the first time;
    /// after that the old name is not read again (the moved flag in `defaults`).
    /// - Parameters: account is the Keychain account name; store and defaults can be replaced by tests.
    /// - Returns: the stored credentials, or an empty value when nothing is saved.
    /// - Throws: a Keychain error from `store`, or a decoding error if the saved bytes are not valid JSON for this type.
    static func load(account: String = "TheTVDB", store: SecretStore = .keychain,
                     defaults: UserDefaults = .standard) throws -> Self {
        // Look under the current app name first; `if let` runs only when something was found.
        if let data = try store.read(AppIdentity.bundleID, account) {
            // Decode the JSON bytes into this type (Self is the type being defined).
            return try JSONDecoder().decode(Self.self, from: data)
        }
        // If the old name was already dealt with, there is nothing more to look for; guard exits early with an empty value.
        guard !defaults.bool(forKey: Self.movedKey(account)) else { return Self() }
        // A refused or failed read throws here, so the move is tried again another time.
        // Look under the old app name; guard-let leaves the else block with an empty value when nothing is there.
        guard let old = try store.read(AppIdentity.legacyBundleID, account) else {
            // Nothing under the old name either: remember that so the Keychain is not asked again.
            defaults.set(true, forKey: Self.movedKey(account))
            // Return empty credentials.
            return Self()
        }
        // Decode the old item.
        let value = try JSONDecoder().decode(Self.self, from: old)
        // Try to copy it to the current name.
        do {
            // Write it under the current bundle id.
            try store.write(old, AppIdentity.bundleID, account)
            // Remember the move only after the write succeeded.
            defaults.set(true, forKey: Self.movedKey(account))
        // A failed copy is not fatal.
        } catch {
            // The setting still works. The copy is tried again at the next read.
        }
        // Return what was read from the old name.
        return value
    }

    /// Save the credentials, or remove them when the key has been cleared.
    /// - Parameters: account, store and defaults as for `load`.
    /// - Throws: a Keychain error, or an encoding error.
    func save(account: String = "TheTVDB", store: SecretStore = .keychain,
              defaults: UserDefaults = .standard) throws {
        // Trim blanks and new lines from both fields, which a pasted key often carries.
        let trimmed = Self(key: key.trimmingCharacters(in: .whitespacesAndNewlines),
                           pin: pin.trimmingCharacters(in: .whitespacesAndNewlines))
        // An empty key means the user cleared the setting.
        if trimmed.key.isEmpty {
            // Clearing a setting removes the secret, including the copy under the old name, so it cannot return.
            // Delete the item under the current name.
            try store.delete(AppIdentity.bundleID, account)
            // And under the old name.
            try store.delete(AppIdentity.legacyBundleID, account)
        } else {
            // Otherwise store the trimmed values as JSON under the current name.
            try store.write(try JSONEncoder().encode(trimmed), AppIdentity.bundleID, account)
        }
        // The saved choice now replaces anything under the old name, including an empty one.
        // Set the moved flag so the old name is never read again.
        defaults.set(true, forKey: Self.movedKey(account))
    }
}

/// Holds the Settings form's working copy of the catalog credentials and the messages shown beside the buttons.
/// It exists so the form edits a temporary copy, and only a press of Save writes to the Keychain.
/// @MainActor: all of its work runs on the main thread, as SwiftUI requires.
/// ObservableObject: https://developer.apple.com/documentation/combine/observableobject
@MainActor
private final class CatalogSettingsModel: ObservableObject {
    // TheTVDB key and PIN being edited.
    @Published var credentials = TVDBCredentials()
    // The message under the TheTVDB Save button (private(set): only this class changes it).
    @Published private(set) var status = ""
    // Becomes true once the stored values have been read. The Save button is disabled until then (see CatalogSettings), which stops a failed read being followed by a save of blank fields over the stored key (inferred; reason not recorded).
    @Published private(set) var loaded = false
    // TMDB token being edited (uses the same two-field type; only `key` is shown).
    @Published var tmdb = TVDBCredentials()
    // As `loaded`, for TMDB.
    @Published private(set) var tmdbLoaded = false
    // The message under the TMDB Save button.
    @Published private(set) var tmdbStatus = ""

    /// Load the TMDB credential into the form, once.
    /// Side effects: reads the Keychain; sets `tmdbStatus` to a message if the read fails (then the Save button stays disabled).
    func loadTMDB() {
        // Do nothing if already loaded, so a returning view does not discard what was typed.
        guard !tmdbLoaded else { return }
        do {
            // Read the Keychain item for account TMDB.
            tmdb = try TVDBCredentials.load(account: "TMDB")
            // Mark it loaded.
            tmdbLoaded = true
        // The catch clause: the Keychain read threw an error.
        } catch {
            // On failure, say so in plain words instead of showing an empty field as if nothing were saved.
            tmdbStatus = "Could not read TMDB settings from Keychain."
        }
    }

    /// Save the TMDB credential, or remove it if the field is empty, and report the result.
    /// Side effects: writes or deletes the Keychain item.
    func saveTMDB() {
        do {
            // Trimming and the empty check happen inside save.
            try tmdb.save(account: "TMDB")
            // Message depends on whether the token is blank after trimming.
            tmdbStatus = tmdb.key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                // Blank means lookup is turned off.
                ? "TMDB lookup disabled." : "TMDB settings saved."
        // The catch clause: the Keychain write threw an error.
        } catch {
            // On a failed save, tell the user plainly.
            tmdbStatus = "Could not save TMDB settings to Keychain."
        }
    }

    /// Read TheTVDB's Keychain settings into the form, once. On failure, `status` says so and Save stays disabled.
    func load() {
        // Do nothing if already loaded.
        guard !loaded else { return }
        do {
            // Read the Keychain item for the default account (TheTVDB).
            credentials = try TVDBCredentials.load()
            // Mark it loaded.
            loaded = true
            // Clear any earlier error message.
            status = ""
        // The catch clause: the Keychain read threw an error.
        } catch {
            // Tell the user the read failed.
            status = "Could not read TheTVDB settings from Keychain."
        }
    }

    /// Save the TheTVDB settings from the form, or remove them when the key is blank, and report the result in `status`.
    func save() {
        do {
            // Trimmed and stored (or deleted when blank) by TVDBCredentials.save.
            try credentials.save()
            // Whether a non-blank key remains after trimming.
            let enabled = !credentials.key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            // A cleared form is reset to empty so no stale PIN stays on screen.
            if !enabled { credentials = TVDBCredentials() }
            // Choose the message to match.
            status = enabled ? "TheTVDB settings saved." : "TheTVDB lookup disabled."
        // The catch clause: the Keychain write threw an error.
        } catch {
            // A failed Keychain write is reported to the user.
            status = "Could not save TheTVDB settings to Keychain."
        }
    }
}

/// The words and web addresses for crediting MusicBrainz and the Cover Art Archive, in one place so Settings, Credits
/// and the Metadata tab say the same thing (D-243, D-246).
enum CatalogCredit {
    /// The credit line.
    static let musicLine = "Music data from MusicBrainz" // the line shown on the Credits page
    /// MusicBrainz's home page.
    static let musicBrainzURL = URL(string: "https://musicbrainz.org/")! // MusicBrainz's home page; the force-unwrap is safe because the text is a fixed valid URL
    /// What the music lookup sends and under what terms, in plain words.
    static let musicCaption = "Looks up songs and albums in MusicBrainz, a free service that needs no key. Only the artist, title and album, taken from the file's tags or its name, " // the first sentence of the caption; the next three lines are joined to it with +
        // The data sent: artist, title, album, and length, ISRC or MusicBrainz ID when present.
        + "are sent, with the length, ISRC (a recording's international code) or MusicBrainz ID when the file has them; never the file or its folder. "
        // The rate limit and the licence terms of the service.
        + "The app makes at most one request a second. MusicBrainz is free for non-commercial apps such as this one. Cover pictures come from the Cover Art Archive. "
        // The data licence and the per-file tick.
        + "MusicBrainz data is public domain (CC0); cover art has its own licences. Each audio file has its own Look Up Music tick, which starts ticked."
}

/// The Automatic Lookup choices of the Catalogs page: how a lookup starts, which catalogs it searches for episodes and for
/// films, and what it does when it is not sure (decisions D-213 to D-217). A catalog without its key or data folder is
/// dimmed with the reason. The choices are saved in UserDefaults through CatalogChoices (defined elsewhere in src).
private struct AutomaticLookupSettings: View {
    // Which catalogs are set up. The Catalogs page passes this in from the fields above.
    let configured: [CatalogProvider: Bool]
    // @AppStorage keeps the lookup mode in UserDefaults and redraws the view when it changes. https://developer.apple.com/documentation/swiftui/appstorage
    @AppStorage(CatalogChoices.modeKey) private var mode = LookupMode.automatic.rawValue
    // What to do when a match is not certain (ask, or hold for review).
    @AppStorage(CatalogChoices.uncertainKey) private var uncertain = UncertainChoice.ask.rawValue
    // A counter that only changes to make SwiftUI re-read the ticked state after CatalogChoices writes to UserDefaults. https://developer.apple.com/documentation/swiftui/state
    @State private var refresh = 0

    // The preferences store the choices are read from and written to.
    private var store: UserDefaults { .standard }

    /// Whether a catalog's box is ticked: it must be set up, and ticked unless the person has chosen their own list.
    /// - Parameters: provider is the catalog; episode is true for the TV list and false for the films list.
    private func ticked(_ provider: CatalogProvider, episode: Bool) -> Bool {
        // Reading `refresh` makes this function depend on it, so a change to it redraws the boxes.
        _ = refresh
        // A catalog that is not set up is never ticked.
        guard configured[provider] == true else { return false }
        // The stored list, if any, decides; with no stored list (nil) every set-up catalog is ticked. `.map { ... } ?? true` supplies that default.
        return CatalogChoices.providers(episode: episode, in: store).map { $0.contains(provider) } ?? true
    }

    /// A two-way Binding for one catalog's checkbox: reading asks `ticked`; writing stores the whole new list of chosen catalogs.
    /// Binding: https://developer.apple.com/documentation/swiftui/binding
    private func toggle(_ provider: CatalogProvider, episode: Bool) -> Binding<Bool> {
        // The getter and the setter closures of the Binding.
        Binding(get: { ticked(provider, episode: episode) }, set: { on in
            // Rebuild the current chosen list from what is ticked now.
            var chosen = CatalogProvider.allCases.filter { ticked($0, episode: episode) }
            // Remove this catalog from it.
            chosen.removeAll { $0 == provider }
            // Add it back if the box has just been ticked.
            if on { chosen.append(provider) }
            // Save in the fixed order of CatalogProvider.allCases, so the stored list is the same whichever order boxes were ticked.
            CatalogChoices.setProviders(CatalogProvider.allCases.filter { chosen.contains($0) }, episode: episode, in: store)
            // Bump the counter to redraw.
            refresh += 1
        })
    }

    /// The short reason shown in brackets beside a catalog that cannot be used yet. Apple TV needs nothing, so it has none.
    private func reason(_ provider: CatalogProvider) -> String {
        // One sentence per catalog; Apple TV needs nothing so its reason is empty.
        switch provider {
        // Always available, so no reason.
        case .apple: return ""
        // Needs the TheTVDB key typed above.
        case .tvdb: return "needs your TheTVDB key"
        // Needs the TMDB token typed above.
        case .tmdb: return "needs your TMDB token"
        // Needs the IMDb dataset folder chosen above.
        case .imdb: return "needs the IMDb data folder"
        }
    }

    /// One column of tick boxes (TV episodes or films). Unavailable catalogs are dimmed and named with their reason.
    private func column(_ title: String, episode: Bool) -> some View {
        // A vertical stack of the heading and the boxes. VStack: https://developer.apple.com/documentation/swiftui/vstack
        VStack(alignment: .leading, spacing: 2) {
            // The column heading.
            Text(title).font(.headline)
            // One toggle per catalog; CatalogProvider is Identifiable so ForEach can use it directly.
            ForEach(CatalogProvider.allCases) { provider in
                // Whether this catalog is set up.
                let available = configured[provider] == true
                // Label: plain name, or the name with the reason in brackets.
                Toggle(available ? provider.title : "\(provider.title) (\(reason(provider)))",
                       // The checkbox is bound to the stored choice for this list.
                       isOn: toggle(provider, episode: episode))
                    // Dim and block the box when the catalog is not set up.
                    .disabled(!available)
            }
        }
    }

    /// MusicBrainz for songs and albums: ticked unless the person unticks it (D-243). It needs no key.
    private var musicRow: some View {
        // A vertical stack: the heading, the tick box and the explanation of what the music lookup sends.
        VStack(alignment: .leading, spacing: 2) {
            // The heading of this column, in the same style as "TV episodes, search" above it.
            Text("Music, search").font(.headline)
            // One tick box. The Binding reads the saved choice (touching `refresh` first so the box redraws) and writes it back,
            // then bumps `refresh`. CatalogChoices.musicBrainzOn defaults to ticked, as the doc comment above says.
            Toggle("MusicBrainz (music)", isOn: Binding(get: { _ = refresh; return CatalogChoices.musicBrainzOn(in: store) },
                                                       set: { CatalogChoices.setMusicBrainz($0, in: store); refresh += 1 }))
            // The explanation, with secondary (grey) callout styling and room to grow taller instead of being cut off.
            Text(CatalogCredit.musicCaption)
                .font(.callout) // medium-small text
                .foregroundStyle(.secondary) // grey, as secondary text
                .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
        }
    }

    /// The Automatic Lookup section: two pickers, the explanation of an uncertain match, the two columns and the note on precedence.
    var body: some View {
        // A Form section with a title.
        Section("Automatic Lookup") {
            // Picker for when a lookup runs; the stored value is the enum's raw string.
            Picker("When a lookup runs", selection: $mode) {
                // One entry per LookupMode; the tag is the value stored when chosen.
                ForEach(LookupMode.allCases) { Text($0.title).tag($0.rawValue) }
            }
            // Help text shown as a tooltip.
            .help("Automatic searches the catalogs ticked below on its own. The other asks which catalogs to search each time (it offers Always Use These).")
            // Picker for the not-sure behaviour.
            Picker("When a lookup is not sure", selection: $uncertain) {
                // One entry per UncertainChoice.
                ForEach(UncertainChoice.allCases) { Text($0.title).tag($0.rawValue) }
            }
            // Explanation of an uncertain match: the lookup applies a match alone only when it is clearly right, otherwise it waits and asks.
            Text("A match is applied on its own only when it is clearly the right one. Otherwise the lookup waits and asks which entry the file is. "
                 + "If you leave a run unattended, choose Hold for review: the run carries on and the unsure files are listed in the Queue tab at the end.")
                // Smaller text.
                .font(.callout)
                // Grey, as secondary information.
                .foregroundStyle(.secondary)
            // The TV episodes column.
            column("TV episodes, search", episode: true)
            // The films column.
            column("Films, search", episode: false)
            // The music tick box, after the TV episodes and films columns.
            musicRow
            // The order in which catalogs win when they disagree: Apple TV first, the others fill gaps and add their IDs.
            Text("Order of precedence: Apple TV, TheTVDB, TMDB, IMDb. Apple TV's values win; the others fill gaps and add their IDs. "
                 + "Look Up & Tag in the Metadata tab always stays manual.")
                // Smaller text.
                .font(.callout)
                // Grey, as secondary information.
                .foregroundStyle(.secondary)
        }
    }
}

/// The Catalogs page of Settings: key fields for TheTVDB and TMDB, the IMDb dataset folder and the Automatic Lookup choices.
struct CatalogSettings: View {
    // The form's working copy, created once and kept for the life of the view (@StateObject). https://developer.apple.com/documentation/swiftui/stateobject
    @StateObject private var model = CatalogSettingsModel()
    // The folder holding the downloaded IMDb data files, kept in UserDefaults under this key.
    @AppStorage("imdbDatasetDirectory") private var imdbDirectory = ""
    // The second picture, named exactly after the video, that Plex and Infuse look for (D-616). On unless switched off.
    @AppStorage(VideoNamedPictureSetting.key) private var videoNamedPicture = true

    // The .nfo text file beside each video (D-622). On unless switched off.
    @AppStorage(SaveNfoSetting.key) private var saveNfo = true
    // Whether a lookup asks Wikidata for a missing EIDR (D-623). On unless switched off.
    @AppStorage(WikidataSetting.key) private var wikidata = true
    // What happens to another title's EIDR (D-627).
    @AppStorage(EIDRChangeChoice.key) private var eidrChange = EIDRChangeChoice.replace.rawValue

    // The page content.
    /// The page's content: credentials, the choice of catalogs and the lookup settings.
    var body: some View {
        // SettingsPage (defined elsewhere) wraps the rows with the section's title.
        SettingsPage(title: SettingsSection.catalogs.title) {
            // Secure field: the key is hidden as it is typed.
            SecureField("TheTVDB API Key", text: $model.credentials.key)
            // Optional PIN, also hidden.
            SecureField("Subscriber PIN (Optional)", text: $model.credentials.pin)
            // A short note below the fields.
            SettingNote(summary: "Enter your key to enable TheTVDB lookups. Save with an empty key to disable them.")
            // Save button, disabled until the stored value has been read (so it cannot overwrite it with a blank).
            Button("Save TheTVDB Settings", action: model.save).disabled(!model.loaded)
            // Show the result message only when there is one.
            if !model.status.isEmpty {
                // The message, in callout size.
                Text(model.status).font(.callout)
            }
            // Attribution link that TheTVDB's terms ask for.
            Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!)
            // TMDB read access token field (hidden).
            SecureField("TMDB Read Access Token", text: $model.tmdb.key)
            // Save button for TMDB, disabled until read.
            Button("Save TMDB Settings", action: model.saveTMDB).disabled(!model.tmdbLoaded)
            // Show the TMDB message only when there is one.
            if !model.tmdbStatus.isEmpty {
                // The message.
                Text(model.tmdbStatus).font(.callout)
            }
            // Row with the folder text and a Choose button.
            HStack {
                // The IMDb folder path, typed or chosen.
                TextField("IMDb Dataset Folder", text: $imdbDirectory)
                // Open a folder chooser.
                Button("Choose…") {
                    // NSOpenPanel is the system file chooser. https://developer.apple.com/documentation/appkit/nsopenpanel
                    let panel = NSOpenPanel()
                    // Folders only: not files.
                    panel.canChooseFiles = false
                    // Allow choosing a folder.
                    panel.canChooseDirectories = true
                    // runModal shows the panel and waits; if the user pressed OK and a folder came back, use it.
                    if panel.runModal() == .OK, let folder = panel.url {
                        // Store the chosen folder's path.
                        imdbDirectory = folder.path
                    }
                }
            }
            // What the IMDb datasets are: local title.basics and title.episode files, plain TSV or gzipped.
            SettingNote(summary: "IMDb uses local title.basics and title.episode TSV or TSV.GZ datasets.")
            // Link to the IMDb page where the data files can be downloaded.
            Link("Download IMDb datasets", destination: URL(string: "https://developer.imdb.com/non-commercial-datasets/")!)
            // Credit link for MusicBrainz, required where its data is used.
            Link(CatalogCredit.musicLine, destination: CatalogCredit.musicBrainzURL)
            // The Automatic Lookup section; it learns which catalogs are set up from the dictionary below.
            AutomaticLookupSettings(configured: [
                // Apple TV needs no setup.
                .apple: true,
                // TheTVDB: set up when the key field is not blank after trimming blanks.
                .tvdb: !model.credentials.key.trimmingCharacters(in: .whitespaces).isEmpty,
                // TMDB: set up when the token field is not blank.
                .tmdb: !model.tmdb.key.trimmingCharacters(in: .whitespaces).isEmpty,
                // IMDb: set up when a data folder is given.
                .imdb: !imdbDirectory.trimmingCharacters(in: .whitespaces).isEmpty])
            // Whether to ask Wikidata for the EIDR number (D-623).
            Toggle("Get EIDR numbers from Wikidata", isOn: $wikidata)
            // What is sent, and what to expect.
            SettingNote(summary: "After a lookup, asks Wikidata, a free public database, for the title's EIDR number.",
                        detail: "After a lookup, asks Wikidata, a free public database, for the title's EIDR number (an industry number "
                        + "for films and television). Only the title's IMDb, TMDB, TheTVDB or Apple number, and the app's name, "
                        + "version and the project's web address, are sent. Many films are found; many television episodes are not.")
            Link("EIDR numbers from Wikidata (CC0)", destination: URL(string: "https://www.wikidata.org/")!)
            // For a file looked up again and matched to a different title (D-627).
            Picker("When the title changes, an old EIDR number", selection: $eidrChange) {
                ForEach(EIDRChangeChoice.allCases) { Text($0.label).tag($0.rawValue) }
            }
            SettingNote(summary: "Queued and batch jobs never ask: they keep the old number and say so.",
                        detail: "Queued and batch jobs never ask: they keep the old number and say so. A replaced or removed number "
                        + "stays in the file as a former number. With Wikidata switched off, no new number is found.")
            // Whether to save the second picture for Plex and Infuse (D-616).
            Toggle("Also save the pictures Plex and Infuse look for", isOn: $videoNamedPicture)
            // Why there are two names, and when to switch it off.
            SettingNote(summary: "Plex and Infuse look for posters and episode pictures under different names from Kodi, Jellyfin and Emby.",
                        detail: "Plex and Infuse look for posters and episode pictures under different names from Kodi, Jellyfin and Emby. "
                        + "With this on, the app saves a second copy under the names Plex and Infuse use, so all five can find them. "
                        + "Switch it off if you use neither.")
            // Whether to write the .nfo file (D-622).
            Toggle("Save an .nfo file beside each video", isOn: $saveNfo)
            // What the file is for, and what switching it off does.
            SettingNote(summary: "A small text file with the title, cast and plot, which many media players read.",
                        detail: "A small text file with the title, cast and plot. Kodi, Jellyfin and Emby read it, as can Plex and Infuse in some "
                        + "cases. Switch it off if you do not want the extra file. An .nfo file already there is then left as it is.")
        }
        // When the page appears, read the saved values from the Keychain.
        .onAppear {
            // Load TheTVDB settings.
            model.load()
            // Load TMDB settings.
            model.loadTMDB()
        }
    }
}

/// The tools that are inside the app, for the Credits page's "Bundled tools" section (D-339, #531). A plain value list, so a
/// test can read it without a window. Each entry names the tool, what it is used for, its licence (only where the licence
/// file in the repository says so) and the folder inside the app's Resources folder that holds its licence and notices.
enum BundledTool {
    /// One bundled tool.
    struct Entry: Equatable {
        // The tool's name as shown.
        let name: String
        // What the app uses it for, in a few plain words.
        let use: String
        // The licence in short form, or the words "see the notices folder" where the repository does not state it.
        let licence: String
        // The folder in the app's Resources folder with its licence and notices.
        let notices: String
        // The file inside the app that must exist for the entry to be shown (nil: always shown). The file is what counts (D-339, D-409).
        var onlyWithFile: String? = nil
    }

    /// The tools every build contains.
    static let all: [Entry] = [
        Entry(name: "MKVToolNix", use: "reads and writes MKV files", licence: "GPL-2.0-or-later (Qt Core: LGPL-3.0)", notices: "MKVToolNix Notices"),
        Entry(name: "MediaInfo", use: "reads the facts about a file", licence: "BSD-2-Clause. This product uses MediaInfo library, Copyright (c) 2002-2025 MediaArea.net SARL.", notices: "MediaInfo Notices"),
        Entry(name: "IAMF reference decoder (libiamf)", use: "checks each Eclipsa Audio file the app makes", licence: "BSD-3-Clause-Clear, with the AOM patent licences, and others", notices: "IAMF Decoder Notices"),
        Entry(name: "HDR tools (dovi_tool and hdr10plus_tool)", use: "read and write Dolby Vision and HDR10+ information", licence: "MIT", notices: "HDR Tool Notices"),
        Entry(name: "Auro-3D detection", use: "spots Auro-3D sound so it is never damaged", licence: "MIT (rewritten from MIT-licensed code)", notices: "Auro-3D Detection Notices"),
        // The music-note shapes used to read subtitle pictures (D-391). The folder holds the Bitstream Vera licence, which asks for its notice to go with every copy.
        Entry(name: "Music-note shapes for reading subtitles", use: "made from the DejaVu Sans, Noto Music and Liberation fonts (shapes only, no font file is inside the app)", licence: "Bitstream Vera Fonts licence (DejaVu changes are public domain) and SIL Open Font License 1.1", notices: "OCR Note Glyph Notices"),
        // The analysis summary helper (D-389): our own program, with open-source Rust libraries inside it. Shown only when the helper file is in the app.
        Entry(name: "Analysis summary helper", use: "made by MWBM Partners from MeedyaSuite-core; it contains open-source Rust libraries", licence: "each library's own (MIT, Apache-2.0 and similar), listed in the notices folder", notices: "Analysis Helper Notices", onlyWithFile: analysisHelperFile),
        // The language list.
        Entry(name: "Language list", use: "the IANA Language Subtag Registry", licence: "CC0 (no conditions)", notices: "Language Registry Notices"),
        // Our own LGPL FFmpeg (D-403). Shown only when its file is in the app.
        Entry(name: "FFmpeg (our own LGPL build, with zimg and libopus)", use: "reads and copies files, and does the sound and picture work", licence: "FFmpeg LGPL-2.1-or-later; zimg WTFPL; libopus BSD-3-Clause", notices: "FFmpeg Notices", onlyWithFile: ownFFmpegFile),
    ]

    /// The analysis helper's file inside the app (D-389).
    static let analysisHelperFile = "Contents/MacOS/meedya-analysis-block"

    /// Our own LGPL FFmpeg's file inside the app (D-403, D-432); absent only from a build made without one.
    static let ownFFmpegFile = "Contents/MacOS/ffmpeg-lgpl"

    /// The entries to show: those with no file condition, and those whose file really is in this app.
    /// - Parameter bundle: the app (a test passes a folder that does or does not hold the files).
    static func shown(in bundle: URL = Bundle.main.bundleURL) -> [Entry] {
        // Keep an entry when it has no file condition or its file exists.
        all.filter { entry in
            guard let file = entry.onlyWithFile else { return true }
            return FileManager.default.fileExists(atPath: bundle.appendingPathComponent(file).path)
        }
    }

    /// The sentence about FFmpeg that is always shown: when an FFmpeg the person installed themselves is used instead of the app's own.
    static let ffmpegLine = "An FFmpeg you installed yourself (for example with Homebrew) is used only when it can do more than the one inside this app, or when you choose it in Settings, Remuxing. It is not part of this app, and its licence is the one chosen by whoever built it."

    /// The longer FDK line, shown with the marked line when the encoder file is in this copy (D-333).
    static let fdkLicenceLine = "FFmpeg with Fraunhofer FDK AAC. Licence: FFmpeg LGPL-2.1-or-later; FDK AAC: Fraunhofer's own licence, which does not allow it to be given to others. Licence texts: the FDK Licenses folder."

    /// The file with the exact FFmpeg version, the link to that release on ffmpeg.org and the build options, published with each FFmpeg build inside its notices folder (D-421, D-424).
    static let ffmpegOfferFile = "Contents/Resources/FFmpeg Notices/SOURCE-OFFER.txt"

    /// The written offer that goes with it (D-421): the source is unmodified upstream source and is available from the official FFmpeg website (D-430).
    static let ffmpegWrittenOffer = "The FFmpeg source code is the unmodified upstream release named above. You can get that source code from the official FFmpeg website: https://ffmpeg.org/download.html#releases"

    /// The FFmpeg source-offer text (version, link to the exact upstream release, build options, then the written offer), or nil when this app has no FFmpeg of its own or its offer file is missing.
    /// - Parameter bundle: the app (a test passes a folder that does or does not hold the files).
    static func ffmpegSourceOffer(in bundle: URL = Bundle.main.bundleURL) -> String? {
        // Only an app that really contains our FFmpeg has an offer to show.
        guard FileManager.default.fileExists(atPath: bundle.appendingPathComponent(ownFFmpegFile).path),
              // The text published with that build; without it the page shows nothing rather than a guess.
              let text = try? String(contentsOf: bundle.appendingPathComponent(ffmpegOfferFile), encoding: .utf8) else { return nil }
        // The published text, then the written offer.
        return text.trimmingCharacters(in: .whitespacesAndNewlines) + " " + ffmpegWrittenOffer
    }

    /// The plain statement that this screen is information, not legal advice (D-403).
    static let notLegalAdvice = "This list says what is inside the app and what each licence asks for, as read from the licence files. It is not legal advice."

    /// The encoder file that local builds carry inside the app (D-333). The standard build does not contain it.
    static let fdkFile = "Contents/MacOS/ffmpeg-fdk"

    /// True only when the FDK AAC encoder file is really inside this app, so the standard build never shows the FDK line (D-339).
    /// The file is what counts, not the kind of build: every local build that contains it shows the line too, and that is correct.
    /// - Parameter bundle: the app (a test passes a folder that does or does not hold the file).
    static func hasFDK(in bundle: URL = Bundle.main.bundleURL) -> Bool {
        // The file must exist at its place inside the app.
        FileManager.default.fileExists(atPath: bundle.appendingPathComponent(fdkFile).path)
    }

    /// The marked FDK line, shown only when the encoder file is in this copy.
    static let fdkLine = "This copy contains Fraunhofer FDK AAC for internal testing. It must not be distributed."
}

/// The Credits and Licences page: the attribution the catalog providers require (TheTVDB, the complete TMDB notice, IMDb) and the MKVToolNix licence note.
struct CatalogCredits: View {
    // The page content.
    /// The credits page's content: where each catalog's data comes from and its licence.
    var body: some View {
        // SettingsPage wraps the rows with the section's title.
        SettingsPage(title: SettingsSection.credits.title) {
            // TheTVDB attribution link.
            Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!)
            // TMDB link whose label is the approved logo.
            Link(destination: URL(string: "https://www.themoviedb.org/")!) {
                // Use the bundled logo image if it can be found in the app bundle.
                if let path = Bundle.main.url(forResource: "TMDB-Approved", withExtension: "png"),
                   // Load it as an NSImage; if either step fails, the else branch shows text instead.
                   let logo = NSImage(contentsOf: path) {
                    // Show the logo scaled to fit, 72 points wide, with an accessibility label for screen readers.
                    Image(nsImage: logo).resizable().scaledToFit().frame(width: 72).accessibilityLabel("TMDB")
                } else {
                    // Fallback text.
                    Text("The Movie Database")
                }
            }
            // The notice TMDB requires with its API.
            Text("This product uses the TMDB API but is not endorsed or certified by TMDB.")
                // No line limit: the whole notice must be shown.
                .lineLimit(nil)
                // Let the text grow taller instead of being cut off.
                .fixedSize(horizontal: false, vertical: true)
                // Fill the width and align to the left.
                .frame(maxWidth: .infinity, alignment: .leading)
            // Credit link for MusicBrainz, required where its data is used.
            Link(CatalogCredit.musicLine, destination: CatalogCredit.musicBrainzURL)
            // The Cover Art Archive credit and licence note that go with the MusicBrainz link, in small text with no line limit.
            Text("Cover pictures from the Cover Art Archive. MusicBrainz data is public domain (CC0); cover art has its own licences.")
                .font(.footnote) // small text
                .lineLimit(nil) // no limit on the number of lines
                .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
            // IMDb non-commercial datasets link.
            Link("IMDb non-commercial datasets", destination: URL(string: "https://developer.imdb.com/non-commercial-datasets/")!)
            // MKVToolNix is bundled and licensed GPL-2.0-or-later, so the app credits it.
            Link("MKVToolNix, included in this app (GPL-2.0-or-later)", destination: URL(string: "https://mkvtoolnix.download/")!)
            // Where the licence, the Qt notice and the source code are, and that a newer MKVToolNix installed by the user is used instead.
            Text("The licence, the Qt notice and where to get the source code are in the app's Resources folder, in MKVToolNix Notices. A newer MKVToolNix that you installed yourself is used instead when there is one.")
                // Smaller text.
                .font(.footnote)
                // No line limit: the whole notice must be shown.
                .lineLimit(nil)
                // Let the text grow taller instead of being cut off.
                .fixedSize(horizontal: false, vertical: true)
                // Fill the width and align to the left.
                .frame(maxWidth: .infinity, alignment: .leading)
            // The bundled tools, each with its licence and the folder that holds its notices (D-339, #531).
            Text("Bundled tools").font(.headline).accessibilityAddTraits(.isHeader)
            // One block of text per tool.
            ForEach(BundledTool.shown(), id: \.name) { tool in
                Text("\(tool.name): \(tool.use). Licence: \(tool.licence). Licence and notices: the \(tool.notices) folder in the app's Resources folder.")
                    .font(.footnote) // small text
                    .lineLimit(nil) // the whole line must be shown
                    .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                    .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
            }
            // The marked FDK line: only when the encoder file is really in this app.
            if BundledTool.hasFDK() {
                Text(BundledTool.fdkLine)
                    .font(.footnote.bold()) // bold so it is plainly marked
                    .lineLimit(nil) // the whole line must be shown
                    .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                    .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
                // The longer description with its licences.
                Text(BundledTool.fdkLicenceLine)
                    .font(.footnote) // small text
                    .lineLimit(nil) // the whole line must be shown
                    .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                    .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
            }
            // FFmpeg: when the person's own FFmpeg is used instead of the one inside the app.
            Text("FFmpeg").font(.headline).accessibilityAddTraits(.isHeader)
            Text(BundledTool.ffmpegLine)
                .font(.footnote) // small text
                .lineLimit(nil) // the whole line must be shown
                .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
            // Our own FFmpeg's source offer: exact release link, build options and written offer (D-421); only when this app has that FFmpeg.
            if let offer = BundledTool.ffmpegSourceOffer() {
                Text(offer)
                    .font(.footnote) // small text
                    .lineLimit(nil) // the whole line must be shown
                    .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                    .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
            }
            // Opens the Finder at the app's Resources folder, where every licence text is.
            Button("Show Licence Files") {
                // Select the Resources folder in a Finder window.
                NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.resourceURL ?? Bundle.main.bundleURL])
            }
            Text("Every licence text is in the app's Resources folder.")
                .font(.footnote) // small text
                .lineLimit(nil) // the whole line must be shown
                .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
            // The plain statement that this is not legal advice.
            Text(BundledTool.notLegalAdvice)
                .font(.footnote) // small text
                .lineLimit(nil) // the whole line must be shown
                .fixedSize(horizontal: false, vertical: true) // wraps onto as many lines as it needs
                .frame(maxWidth: .infinity, alignment: .leading) // fills the width, left aligned
        }
    }
}
