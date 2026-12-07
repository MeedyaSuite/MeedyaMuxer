// The choices for automatic catalog lookup (Settings, Catalogs) and what the worker may tell the app about them
// (D-213 to D-217). No window code here, so a test can build it with a settings store held in memory.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// How a lookup starts. Automatic is the default; asking each time is the older "Choose which catalogs" question.
enum LookupMode: String, CaseIterable, Identifiable {
    case automatic, ask
    var id: String { rawValue }
    var title: String {
        switch self {
        case .automatic: return "Search automatically, and ask only when unsure"
        case .ask: return "Ask which catalogs to search each time"
        }
    }
}

/// What happens when a lookup is not sure which entry a file is (several close entries, or none found).
enum UncertainChoice: String, CaseIterable, Identifiable {
    case ask, hold, skip
    var id: String { rawValue }
    var title: String {
        switch self {
        case .ask: return "Ask me and wait"
        case .hold: return "Hold for review and carry on at the end"
        case .skip: return "Skip the lookup"
        }
    }
}

/// The catalogs, in the fixed order of precedence: Apple's values win and the others fill gaps and add their IDs.
enum CatalogProvider: String, CaseIterable, Identifiable {
    case apple, tvdb, tmdb, imdb
    var id: String { rawValue }
    var title: String {
        switch self {
        case .apple: return "Apple TV"
        case .tvdb: return "TheTVDB"
        case .tmdb: return "TMDB"
        case .imdb: return "IMDb (local data)"
        }
    }
}

/// A file whose lookup was held for review, with where the finished file is.
struct HeldLookup: Identifiable, Codable, Equatable {
    var id = UUID()
    let file: String
    let path: String
    let kind: String
    let reason: String
    let name: String?

    private enum CodingKeys: String, CodingKey { case file, path, kind, reason, name }
}

/// The one switch for looking a joined file up in the catalogs (D-218). Off by default, as for remuxing.
enum JoinLookup {
    static let key = "join.lookup"
    static func isOn(in store: SettingsStore) -> Bool { store.object(forKey: key) as? Bool ?? false }
}

enum CatalogChoices {
    static let modeKey = "catalog.mode"
    static let uncertainKey = "catalog.uncertain"
    static let episodeKey = "catalog.episodeProviders"
    static let movieKey = "catalog.movieProviders"
    /// The music catalogs the person ticked: a list of names, today only "musicbrainz" (#391, D-243, D-246).
    static let musicKey = "catalog.musicProviders"
    /// The one music catalog's name, as the worker reads it in `catalog_settings['music']`.
    static let musicBrainzName = "musicbrainz"

    static func mode(in store: SettingsStore) -> LookupMode {
        (store.object(forKey: modeKey) as? String).flatMap(LookupMode.init(rawValue:)) ?? .automatic
    }

    static func uncertain(in store: SettingsStore) -> UncertainChoice {
        (store.object(forKey: uncertainKey) as? String).flatMap(UncertainChoice.init(rawValue:)) ?? .ask
    }

    /// The providers the person ticked, or nil while they have not chosen (every configured one is then used).
    static func providers(episode: Bool, in store: SettingsStore) -> [CatalogProvider]? {
        guard let names = store.object(forKey: episode ? episodeKey : movieKey) as? [String] else { return nil }
        return CatalogProvider.allCases.filter { names.contains($0.rawValue) }
    }

    static func setProviders(_ providers: [CatalogProvider]?, episode: Bool, in store: SettingsStore) {
        let key = episode ? episodeKey : movieKey
        if let providers { store.set(providers.map(\.rawValue), forKey: key) } else { store.removeObject(forKey: key) }
    }

    /// Whether MusicBrainz is ticked. It needs no key, so it is ticked until the person unticks it (D-217, D-243).
    static func musicBrainzOn(in store: SettingsStore) -> Bool {
        guard let names = store.object(forKey: musicKey) as? [String] else { return true }
        return names.contains(musicBrainzName)
    }

    static func setMusicBrainz(_ on: Bool, in store: SettingsStore) {
        store.set(on ? [musicBrainzName] : [String](), forKey: musicKey)
    }

    /// What the worker is sent (not secret: the keys stay in the Keychain). `skipAll` is true after the person chose
    /// "Skip all uncertain files in this run" for the run in progress.
    static func workerPayload(in store: SettingsStore, skipAll: Bool) -> [String: Any] {
        var payload: [String: Any] = ["mode": mode(in: store).rawValue, "uncertain": uncertain(in: store).rawValue,
                                      "skipAll": skipAll]
        if let episode = providers(episode: true, in: store) { payload["episode"] = episode.map(\.rawValue) }
        if let movie = providers(episode: false, in: store) { payload["movie"] = movie.map(\.rawValue) }
        // Always sent, so the worker never has to guess: ["musicbrainz"] when ticked, an empty list when not.
        payload["music"] = musicBrainzOn(in: store) ? [musicBrainzName] : [String]()
        return payload
    }

    /// The text after `NAME=<token>:` of a worker line, only when the token is this run's. A line without it is text
    /// from a file's own names or tags, so it can never change a setting or add to a list (R9, D-216).
    static func body(of line: String, name: String, token: String) -> Data? {
        let prefix = "\(name)=\(token):"
        guard line.hasPrefix(prefix) else { return nil }
        return Data(line.dropFirst(prefix.count).utf8)
    }

    /// "Always Use These": the providers the person chose in the question become the setting, and the mode becomes
    /// automatic. Returns whether the line was accepted.
    @discardableResult
    static func remember(line: String, token: String, in store: SettingsStore) -> Bool {
        guard let data = body(of: line, name: "MEEDYA_REMEMBER_CATALOGS", token: token),
              let found = try? JSONSerialization.jsonObject(with: data) as? [String: [String]] else { return false }
        var changed = false
        for (kind, names) in found where kind == "episode" || kind == "movie" {
            let chosen = CatalogProvider.allCases.filter { names.contains($0.rawValue) }
            guard !chosen.isEmpty else { continue }
            setProviders(chosen, episode: kind == "episode", in: store)
            changed = true
        }
        if changed { store.set(LookupMode.automatic.rawValue, forKey: modeKey) }
        return changed
    }

    static func held(from line: String, token: String) -> HeldLookup? {
        guard let data = body(of: line, name: "MEEDYA_CATALOG_REVIEW", token: token) else { return nil }
        return try? JSONDecoder().decode(HeldLookup.self, from: data)
    }

    static func skipAll(line: String, token: String) -> Bool {
        body(of: line, name: "MEEDYA_CATALOG_SKIP_ALL", token: token).map { String(decoding: $0, as: UTF8.self) == "true" } ?? false
    }
}
