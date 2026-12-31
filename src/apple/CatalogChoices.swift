// The choices for automatic catalog lookup (Settings, Catalogs) and what the worker may tell the app about them
// (D-213 to D-217). No window code here, so a test can build it with a settings store held in memory.
// How it fits: the Catalogs pane of Settings reads and writes these choices through SettingsStore (a thin wrapper
// over UserDefaults), and the app sends the same choices to the Python worker as a small JSON payload
// (workerPayload) when a job starts. In the other direction the worker prints marker lines (MEEDYA_REMEMBER_CATALOGS,
// MEEDYA_CATALOG_REVIEW, MEEDYA_CATALOG_SKIP_ALL) that this file parses, but only when the line carries the secret
// per-run token, so text from a file's own tags can never change a setting.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Foundation: Data, UUID, JSON and the other basic types (https://developer.apple.com/documentation/foundation).
import Foundation

/// Whether a lookup also asks Wikidata for a missing EIDR (Settings, Catalogs; D-623). On unless switched off; it needs no key.
enum WikidataSetting {
    // The key the tick is stored under.
    static let key = "catalogWikidataEIDR"
    // A missing setting counts as on.
    static func isOn(in store: SettingsStore) -> Bool { store.object(forKey: key) as? Bool ?? true }
}

/// What happens to a file's EIDR when a lookup finds it is a different title (Settings, Catalogs; D-627).
enum EIDRChangeChoice: String, CaseIterable, Identifiable {
    // The raw values are stored and sent to the worker.
    case replace, keep, remove, ask
    var id: String { rawValue }
    // The key the choice is stored under.
    static let key = "catalogEIDRChange"
    // The wording beside the choice.
    var label: String {
        switch self {
        case .replace: return "Replace it only when a new one is found"
        case .keep: return "Keep it and warn"
        case .remove: return "Replace it, or remove it when none is found"
        case .ask: return "Ask which to keep when a new one is found"
        }
    }
    // A missing or damaged setting means the first choice.
    static func current(in store: SettingsStore) -> EIDRChangeChoice {
        (store.object(forKey: key) as? String).flatMap(Self.init(rawValue:)) ?? .replace
    }
}

/// How a lookup starts. Automatic is the default; asking each time is the older "Choose which catalogs" question.
///
/// The raw string value is what is stored in settings and sent to the worker, so do not rename the cases.
enum LookupMode: String, CaseIterable, Identifiable {
    // automatic: search every ticked catalog and ask only when a result is unclear. ask: show the catalog question each time.
    case automatic, ask
    // Identifiable lets SwiftUI pickers list the cases; the stored string is a stable id.
    var id: String { rawValue }
    // The wording shown beside the choice in Settings.
    /// The wording shown beside this lookup mode in Settings.
    var title: String {
        // One wording per mode, shown beside the choice in Settings.
        switch self {
        // automatic.
        case .automatic: return "Search automatically, and ask only when unsure"
        // ask.
        case .ask: return "Ask which catalogs to search each time"
        }
    }
}

/// What happens when a lookup is not sure which entry a file is (several close entries, or none found).
///
/// Raw values are stored in settings and sent to the worker as "uncertain".
enum UncertainChoice: String, CaseIterable, Identifiable {
    // ask: stop and put the question to the person. hold: carry on and list the file for review at the end.
    // skip: do not look the file up at all.
    case ask, hold, skip
    // Stable id for pickers.
    var id: String { rawValue }
    // The wording shown in Settings.
    /// The wording shown beside this choice in Settings.
    var title: String {
        // One wording per choice.
        switch self {
        // ask.
        case .ask: return "Ask me and wait"
        // hold.
        case .hold: return "Hold for review and carry on at the end"
        // skip.
        case .skip: return "Skip the lookup"
        }
    }
}

/// The catalogs, in the fixed order of precedence: Apple's values win and the others fill gaps and add their IDs.
///
/// allCases follows declaration order, and that order is used when the ticked providers are filtered below, so it is
/// the precedence order. The raw value is the name the worker uses for the catalog.
enum CatalogProvider: String, CaseIterable, Identifiable {
    // Apple TV, TheTVDB, TMDB (The Movie Database) and IMDb (read from IMDb's downloadable data files, not a web call).
    case apple, tvdb, tmdb, imdb
    // Stable id for lists and pickers.
    var id: String { rawValue }
    // The name shown to the person.
    /// The name shown to the person for this choice.
    var title: String {
        // The names people know the catalogs by.
        switch self {
        // Apple's catalog, which wins when values differ.
        case .apple: return "Apple TV"
        // TheTVDB, a TV episode database.
        case .tvdb: return "TheTVDB"
        // The Movie Database.
        case .tmdb: return "TMDB"
        // IMDb, read from its downloadable data files on this Mac.
        case .imdb: return "IMDb (local data)"
        }
    }
}

/// A file whose lookup was held for review, with where the finished file is.
///
/// Decoded from the JSON the worker prints on a MEEDYA_CATALOG_REVIEW line (see CatalogChoices.held).
/// Codable: https://developer.apple.com/documentation/swift/codable
struct HeldLookup: Identifiable, Codable, Equatable {
    // Made fresh on the app side for SwiftUI lists; it is not in the worker's JSON (see CodingKeys).
    var id = UUID()
    // The file's name, for display.
    let file: String
    // Where the finished file is on disk, so the review can open or reveal it.
    let path: String
    // What the file was taken to be, such as an episode or a movie (the worker decides the values).
    let kind: String
    // Why the lookup was not sure, in words for the person.
    let reason: String
    // The title the worker guessed, when it had one; nil otherwise.
    let name: String?

    // Leaving id out of the keys means JSON decoding neither needs nor writes it, so id keeps its default UUID.
    /// The JSON keys read and written; `id` is left out so decoding neither needs nor writes it.
    private enum CodingKeys: String, CodingKey { case file, path, kind, reason, name }
}

/// The one switch for looking a joined file up in the catalogs (D-218). Off by default, as for remuxing.
///
/// - Returns (isOn): true only when the person has ticked it; a missing setting counts as off.
enum JoinLookup {
    // The settings key holding a Bool.
    static let key = "join.lookup"
    // Reads the Bool; `as? Bool ?? false` gives false when nothing was saved or the saved value is another type.
    /// True when the "Look up catalog metadata when joining" setting is ticked; false when nothing (or something else) is saved.
    static func isOn(in store: SettingsStore) -> Bool { store.object(forKey: key) as? Bool ?? false }
}

/// The settings keys and the read, write and parse functions for catalog lookup choices.
///
/// An enum with no cases is used only as a namespace: it cannot be instantiated. Every function takes the
/// SettingsStore explicitly so tests can pass one that lives in memory.
enum CatalogChoices {
    // Settings key for the LookupMode raw string.
    static let modeKey = "catalog.mode"
    // Settings key for the UncertainChoice raw string.
    static let uncertainKey = "catalog.uncertain"
    // Settings key for the episode (TV) providers: an array of provider raw names.
    static let episodeKey = "catalog.episodeProviders"
    // Settings key for the movie providers: an array of provider raw names.
    static let movieKey = "catalog.movieProviders"
    /// The music catalogs the person ticked: a list of names, today only "musicbrainz" (#391, D-243, D-246).
    static let musicKey = "catalog.musicProviders" // settings key for the ticked music catalogs
    /// The one music catalog's name, as the worker reads it in `catalog_settings['music']`.
    static let musicBrainzName = "musicbrainz" // the name the worker reads

    /// The saved lookup mode.
    ///
    /// - Parameter store: Where settings are kept.
    /// - Returns: The saved mode, or `.automatic` when nothing valid is saved (the documented default).
    static func mode(in store: SettingsStore) -> LookupMode {
        // Saved string, if it is a String, turned into a case; nil at either step falls through to the default.
        (store.object(forKey: modeKey) as? String).flatMap(LookupMode.init(rawValue:)) ?? .automatic
    }

    /// What to do when a lookup is unsure.
    ///
    /// - Parameter store: Where settings are kept.
    /// - Returns: The saved choice, or `.ask` when nothing valid is saved.
    static func uncertain(in store: SettingsStore) -> UncertainChoice {
        // Same pattern as mode(in:): read the string, convert to a case, default to ask.
        (store.object(forKey: uncertainKey) as? String).flatMap(UncertainChoice.init(rawValue:)) ?? .ask
    }

    /// The providers the person ticked, or nil while they have not chosen (every configured one is then used).
    ///
    /// - Parameters:
    ///   - episode: true for TV episodes, false for movies.
    ///   - store: Where settings are kept.
    /// - Returns: The ticked providers in precedence order (not tick order), or nil when no choice was saved.
    ///   Unknown names in the saved list are ignored because filtering starts from the known cases.
    static func providers(episode: Bool, in store: SettingsStore) -> [CatalogProvider]? {
        // Nil (not an empty list) means "never chosen", which callers treat as "use every configured catalog".
        guard let names = store.object(forKey: episode ? episodeKey : movieKey) as? [String] else { return nil }
        // Filtering allCases (rather than mapping names) keeps the fixed precedence order.
        return CatalogProvider.allCases.filter { names.contains($0.rawValue) }
    }

    /// Saves the ticked providers for episodes or movies.
    ///
    /// - Parameters:
    ///   - providers: The chosen providers, or nil to forget the choice (back to "use every configured one").
    ///   - episode: true for TV episodes, false for movies.
    ///   - store: Where settings are kept.
    static func setProviders(_ providers: [CatalogProvider]?, episode: Bool, in store: SettingsStore) {
        // Pick the settings key for the kind.
        let key = episode ? episodeKey : movieKey
        // Store only the raw names (strings), which are stable and simple; nil removes the key.
        if let providers { store.set(providers.map(\.rawValue), forKey: key) } else { store.removeObject(forKey: key) }
    }

    /// Whether MusicBrainz is ticked. It needs no key, so it is ticked until the person unticks it (D-217, D-243).
    ///
    /// - Parameter store: Where settings are kept.
    /// - Returns: true when no choice was ever saved, otherwise whether the saved list contains "musicbrainz".
    static func musicBrainzOn(in store: SettingsStore) -> Bool {
        // No saved list: the default is ticked.
        guard let names = store.object(forKey: musicKey) as? [String] else { return true }
        // A saved empty list means the person unticked it.
        return names.contains(musicBrainzName)
    }

    /// Saves the MusicBrainz tick as a list: one name when on, an empty list when off.
    ///
    /// An empty list is stored (not removed) so that "unticked" differs from "never chosen" (which means on).
    ///
    /// - Parameters:
    ///   - on: The new tick state.
    ///   - store: Where settings are kept.
    static func setMusicBrainz(_ on: Bool, in store: SettingsStore) {
        // [String]() is an explicitly typed empty array, needed so both branches of ?: have the same type.
        store.set(on ? [musicBrainzName] : [String](), forKey: musicKey)
    }

    /// What the worker is sent (not secret: the keys stay in the Keychain). `skipAll` is true after the person chose
    /// "Skip all uncertain files in this run" for the run in progress.
    ///
    /// - Parameters:
    ///   - store: Where settings are kept.
    ///   - skipAll: true when the person has chosen to skip all uncertain files for this run.
    /// - Returns: A dictionary ready for JSON: mode, uncertain, skipAll, optionally episode and movie provider
    ///   lists (left out when never chosen so the worker uses everything configured), and always music.
    static func workerPayload(in store: SettingsStore, skipAll: Bool) -> [String: Any] {
        // The three values that are always present.
        var payload: [String: Any] = ["mode": mode(in: store).rawValue, "uncertain": uncertain(in: store).rawValue,
                                      "skipAll": skipAll]
        // Include the provider lists only when the person has chosen them.
        if let episode = providers(episode: true, in: store) { payload["episode"] = episode.map(\.rawValue) }
        // Same for movies.
        if let movie = providers(episode: false, in: store) { payload["movie"] = movie.map(\.rawValue) }
        // Always sent, so the worker never has to guess: ["musicbrainz"] when ticked, an empty list when not.
        payload["music"] = musicBrainzOn(in: store) ? [musicBrainzName] : [String]()
        // Whether a missing EIDR is asked of Wikidata (D-623); on unless switched off.
        payload["wikidata"] = WikidataSetting.isOn(in: store)
        // What to do with another title's EIDR (D-627).
        payload["eidrChange"] = EIDRChangeChoice.current(in: store).rawValue
        // The finished payload.
        return payload
    }

    /// The text after `NAME=<token>:` of a worker line, only when the token is this run's. A line without it is text
    /// from a file's own names or tags, so it can never change a setting or add to a list (R9, D-216).
    ///
    /// - Parameters:
    ///   - line: One line of worker output.
    ///   - name: The marker, for example "MEEDYA_CATALOG_REVIEW".
    ///   - token: The random per-run token that the app gave the worker; a different token means the line did not come
    ///     from the worker's own protocol.
    /// - Returns: The bytes of the text after the prefix (normally JSON), or nil when the line does not start with it.
    static func body(of line: String, name: String, token: String) -> Data? {
        // The exact start the line must have, such as "MEEDYA_CATALOG_REVIEW=abc123:".
        let prefix = "\(name)=\(token):"
        // Anything else is ordinary output and is ignored.
        guard line.hasPrefix(prefix) else { return nil }
        // Drop the prefix and turn the rest into UTF-8 bytes for the JSON parser.
        return Data(line.dropFirst(prefix.count).utf8)
    }

    /// "Always Use These": the providers the person chose in the question become the setting, and the mode becomes
    /// automatic. Returns whether the line was accepted.
    ///
    /// - Parameters:
    ///   - line: One line of worker output, expected as `MEEDYA_REMEMBER_CATALOGS=<token>:{"episode":[...],"movie":[...]}`.
    ///   - token: This run's token.
    ///   - store: Where settings are kept (written to).
    /// - Returns: true when at least one list was saved. Ignored lists: kinds other than episode or movie, and
    ///   lists with no known provider names.
    // @discardableResult lets callers ignore the Bool without a compiler warning.
    @discardableResult
    /// Reads the worker's "remember these catalogs" line and saves the chosen lists for episodes and films.
    static func remember(line: String, token: String, in store: SettingsStore) -> Bool {
        // Two steps in one guard: the line must carry the token, and its body must be a JSON object mapping
        // strings to string lists. Either failing returns false and changes nothing.
        guard let data = body(of: line, name: "MEEDYA_REMEMBER_CATALOGS", token: token),
              // The second condition of the guard: the body must decode as a dictionary of string lists.
              let found = try? JSONSerialization.jsonObject(with: data) as? [String: [String]] else { return false }
        // Tracks whether any setting was written.
        var changed = false
        // Only the two known kinds are accepted; the `where` clause skips everything else.
        for (kind, names) in found where kind == "episode" || kind == "movie" {
            // Keep only known providers, in precedence order.
            let chosen = CatalogProvider.allCases.filter { names.contains($0.rawValue) }
            // An empty choice would switch every catalog off, so it is skipped instead of saved.
            guard !chosen.isEmpty else { continue }
            // Save for the right kind.
            setProviders(chosen, episode: kind == "episode", in: store)
            // Remember that something was saved.
            changed = true
        }
        // "Always Use These" also means stop asking, so the mode becomes automatic.
        if changed { store.set(LookupMode.automatic.rawValue, forKey: modeKey) }
        // Tell the caller whether anything was saved.
        return changed
    }

    /// Reads a held-for-review line from the worker.
    ///
    /// - Parameters:
    ///   - line: One line of worker output.
    ///   - token: This run's token.
    /// - Returns: The decoded HeldLookup, or nil when the token or JSON does not match.
    static func held(from line: String, token: String) -> HeldLookup? {
        // Token check and prefix removal.
        guard let data = body(of: line, name: "MEEDYA_CATALOG_REVIEW", token: token) else { return nil }
        // try? turns any decoding error into nil.
        return try? JSONDecoder().decode(HeldLookup.self, from: data)
    }

    /// Reads the worker's "skip all uncertain files" notice.
    ///
    /// - Parameters:
    ///   - line: One line of worker output.
    ///   - token: This run's token.
    /// - Returns: true only when the line is this run's MEEDYA_CATALOG_SKIP_ALL line and its text is "true".
    static func skipAll(line: String, token: String) -> Bool {
        // Map the body bytes to a Bool; a missing or foreign line gives nil, and ?? false makes that false.
        body(of: line, name: "MEEDYA_CATALOG_SKIP_ALL", token: token).map { String(decoding: $0, as: UTF8.self) == "true" } ?? false
    }
}
