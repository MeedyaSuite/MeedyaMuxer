// The Look Up & Tag window's data and rules, with no window code (D-537, #493, J16b).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: the worker answers --catalog-search with the catalogue rows, the match candidates and every question as data
// (MEEDYA_CATALOG_SEARCH), --catalog-detail with what one chosen entry would write, and --catalog-picture with a small preview.
// This file decodes those answers leniently (an unreadable part is skipped, never fatal), keeps the person's choices in one value
// (LookUpChoices), builds the JSON requests and the save job from them, and says in plain words why Save is not yet possible.
// Everything here is pure, so tests/lookup_model_check.swift can run it without a window or a network. The window itself is
// LookUpWindow.swift and the code that runs the worker is LookUpSession.swift.

// Foundation: JSON and strings (https://developer.apple.com/documentation/foundation).
import Foundation

/// Any JSON value, kept exactly as the worker sent it. The chosen catalogue entry travels back to the save step untouched, so
/// the save applies exactly the entry that was shown without searching again.
indirect enum LookUpJSON: Codable, Equatable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([LookUpJSON])
    case object([String: LookUpJSON])

    /// Reads whichever kind of JSON value is next.
    init(from decoder: Decoder) throws {
        let single = try decoder.singleValueContainer()
        if single.decodeNil() { self = .null }
        else if let value = try? single.decode(Bool.self) { self = .bool(value) }
        else if let value = try? single.decode(Double.self) { self = .number(value) }
        else if let value = try? single.decode(String.self) { self = .string(value) }
        else if let value = try? single.decode([LookUpJSON].self) { self = .array(value) }
        else { self = .object(try single.decode([String: LookUpJSON].self)) }
    }

    /// Writes the value back as the same JSON.
    func encode(to encoder: Encoder) throws {
        var single = encoder.singleValueContainer()
        switch self {
        case .null: try single.encodeNil()
        case .bool(let value): try single.encode(value)
        case .number(let value): try single.encode(value)
        case .string(let value): try single.encode(value)
        case .array(let value): try single.encode(value)
        case .object(let value): try single.encode(value)
        }
    }

    /// The value as plain Foundation objects, for JSONSerialization.
    var any: Any {
        switch self {
        case .null: return NSNull()
        case .bool(let value): return value
        case .number(let value): return value == value.rounded() && abs(value) < 1e15 ? Int(value) as Any : value
        case .string(let value): return value
        case .array(let value): return value.map(\.any)
        case .object(let value): return value.mapValues(\.any)
        }
    }

    /// The text of a string value, or nil.
    var text: String? { if case .string(let value) = self { return value } else { return nil } }
}

/// A value that reads as nil instead of failing when its part of the answer is unreadable, so one bad entry cannot lose the list.
struct LookUpLenient<Value: Decodable>: Decodable {
    // The value, or nil when it could not be read.
    let value: Value?
    /// Swallows a decoding error and keeps nil.
    init(from decoder: Decoder) throws { value = try? Value(from: decoder) }
}

/// One catalogue's row in the search answer: whether it can be searched and how its search went.
struct LookUpCatalogueRow: Decodable, Equatable, Identifiable {
    // The catalogue's name for the worker: apple, tvdb, tmdb or imdb.
    let key: String
    // The name shown to the person.
    let label: String
    // False when the catalogue cannot be used now (no key, no data folder).
    let available: Bool
    // What is missing: "key", "token", "dataset" or nil.
    let needs: String?
    // The search words used if the person does not change them.
    let defaultPhrase: String
    // True when this catalogue was searched this time.
    let searched: Bool
    // The kind of fault when this catalogue's search failed (it never stops the others), or nil.
    let error: String?
    // How many entries it found.
    let count: Int
    // The words actually searched, when it was searched.
    let phrase: String?

    var id: String { key }

    // The worker's names for these keys.
    private enum Keys: String, CodingKey { case key, label, available, needs, defaultPhrase = "default_phrase", searched, error, count, phrase }

    /// Reads one row; a missing part takes a safe value.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        key = try box.decode(String.self, forKey: .key)
        label = (try? box.decode(String.self, forKey: .label)) ?? key
        available = (try? box.decode(Bool.self, forKey: .available)) ?? false
        needs = (try? box.decodeIfPresent(String.self, forKey: .needs)) ?? nil
        defaultPhrase = (try? box.decode(String.self, forKey: .defaultPhrase)) ?? ""
        searched = (try? box.decode(Bool.self, forKey: .searched)) ?? false
        error = (try? box.decodeIfPresent(String.self, forKey: .error)) ?? nil
        count = (try? box.decode(Int.self, forKey: .count)) ?? 0
        phrase = (try? box.decodeIfPresent(String.self, forKey: .phrase)) ?? nil
    }

    /// A row made by hand (tests).
    init(key: String, label: String, available: Bool = true, needs: String? = nil, defaultPhrase: String = "", searched: Bool = true,
         error: String? = nil, count: Int = 0, phrase: String? = nil) {
        self.key = key; self.label = label; self.available = available; self.needs = needs; self.defaultPhrase = defaultPhrase
        self.searched = searched; self.error = error; self.count = count; self.phrase = phrase
    }
}

/// One entry a catalogue found for the file.
struct LookUpCandidate: Decodable, Equatable, Identifiable {
    // The catalogue's name: apple, tvdb, tmdb or imdb.
    let provider: String
    // The catalogue's name for the person.
    let catalog: String
    // The entry's number or key in that catalogue.
    let entryID: String
    // Title (or show name) of the entry.
    let title: String
    // Year as text, or empty.
    let year: String
    // One line describing the entry.
    let label: String
    // "sure", "possible" or nil.
    let level: String?
    // Where the entry's poster is, or nil.
    let posterURL: String?
    // The whole entry, exactly as the worker sent it (for the save and the detail steps).
    let raw: LookUpJSON

    // Unique across catalogues.
    var id: String { provider + ":" + entryID }

    // The worker's names for these keys.
    private enum Keys: String, CodingKey { case provider, catalog, id, title, year, label, level, posterURL = "poster_url", candidate }

    /// Reads one entry; the provider and the entry itself are required, everything else may be missing.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        provider = try box.decode(String.self, forKey: .provider)
        raw = try box.decode(LookUpJSON.self, forKey: .candidate)
        catalog = (try? box.decode(String.self, forKey: .catalog)) ?? provider
        entryID = ((try? box.decodeIfPresent(QuestionText.self, forKey: .id)) ?? nil)?.text ?? ""
        title = (try? box.decode(String.self, forKey: .title)) ?? ""
        year = ((try? box.decodeIfPresent(QuestionText.self, forKey: .year)) ?? nil)?.text ?? ""
        label = (try? box.decode(String.self, forKey: .label)) ?? title
        level = (try? box.decodeIfPresent(String.self, forKey: .level)) ?? nil
        posterURL = (try? box.decodeIfPresent(String.self, forKey: .posterURL)) ?? nil
    }

    /// An entry made by hand (tests).
    init(provider: String, catalog: String = "", entryID: String, title: String = "", year: String = "", label: String = "",
         level: String? = nil, posterURL: String? = nil, raw: LookUpJSON = .object([:])) {
        self.provider = provider; self.catalog = catalog.isEmpty ? provider : catalog; self.entryID = entryID; self.title = title
        self.year = year; self.label = label.isEmpty ? title : label; self.level = level; self.posterURL = posterURL; self.raw = raw
    }
}

/// An ID the person may type, with the pattern it must match in full.
struct LookUpTypedID: Decodable, Equatable, Identifiable {
    // The catalogue's name: tmdb, imdb or tvdb.
    let provider: String
    // The regular expression the whole ID must match.
    let pattern: String
    // The ID the file holds now, or empty.
    let current: String
    var id: String { provider }
}

/// A picture role the person may choose a file for, with the formats it takes.
struct LookUpArtworkRole: Decodable, Equatable, Identifiable {
    // For example "poster", "fanart", "landscape", "clearlogo", "season01-poster".
    let role: String
    // Plain words naming the formats.
    let formats: String
    var id: String { role }
}

/// What the worker says about removing the one FLAC track of an MP4.
struct LookUpFlac: Decodable, Equatable {
    // The track number as people count it.
    let track: Int
    // True when removing it is offered.
    let offered: Bool
    // The reason when it is not offered.
    let reason: String?
    // False when Apple's developer tools, which the removal needs, are missing.
    let toolsReady: Bool
    private enum Keys: String, CodingKey { case track, offered, reason, toolsReady = "tools_ready" }
    /// Reads the answer; a missing part is the safe "not offered".
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        track = (try? box.decode(Int.self, forKey: .track)) ?? 0
        offered = (try? box.decode(Bool.self, forKey: .offered)) ?? false
        reason = (try? box.decodeIfPresent(String.self, forKey: .reason)) ?? nil
        toolsReady = (try? box.decode(Bool.self, forKey: .toolsReady)) ?? false
    }
}

/// What the worker's search found, as the window shows it.
struct LookUpSearchReply: Decodable, Equatable {
    // The file's name.
    let file: String
    // "movie" or "episode".
    let kind: String
    // What the lookup read from the file (show, title, year, season, episode).
    let read: CatalogQuestion.Read?
    // What the file's NAME says when it looks like an episode of a film-looking file, so the window can ask in place.
    let filenameEpisode: CatalogQuestion.Read?
    // The catalogue rows.
    let providers: [LookUpCatalogueRow]
    // Every entry found, in the worker's order.
    let candidates: [LookUpCandidate]
    // The IDs that may be typed.
    let typedIDs: [LookUpTypedID]
    // True when TheTVDB's credit line must be shown.
    let tvdbCredit: Bool
    // Pictures that sit beside the file already (names).
    let localArtwork: [String]
    // The picture roles a file may be chosen for.
    let artworkRoles: [LookUpArtworkRole]
    // The FLAC question, or nil when it does not arise.
    let flac: LookUpFlac?
    // Whether the seek-preview question is offered.
    let previewsOffered: Bool
    // The folder the package goes to unless the person chooses another.
    let defaultDestination: String
    // The name of the new package folder.
    let packageName: String
    // The catalogues worth remembering as "always use these".
    let rememberOffer: [String]

    private enum Keys: String, CodingKey {
        case file, kind, read, filenameEpisode = "filename_episode", providers, candidates, typedIDs = "typed_ids", tvdbCredit = "tvdb_credit",
             localArtwork = "local_artwork", artworkRoles = "artwork_roles", flac, previewsOffered = "previews_offered",
             defaultDestination = "default_destination", packageName = "package_name", rememberOffer = "remember_offer"
    }

    /// Reads the answer leniently: an unreadable entry or part is dropped, never the whole answer.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        file = (try? box.decode(String.self, forKey: .file)) ?? ""
        kind = (try? box.decode(String.self, forKey: .kind)) ?? "movie"
        read = (try? box.decodeIfPresent(CatalogQuestion.Read.self, forKey: .read)) ?? nil
        filenameEpisode = (try? box.decodeIfPresent(CatalogQuestion.Read.self, forKey: .filenameEpisode)) ?? nil
        providers = ((try? box.decode([LookUpLenient<LookUpCatalogueRow>].self, forKey: .providers)) ?? []).compactMap(\.value)
        candidates = ((try? box.decode([LookUpLenient<LookUpCandidate>].self, forKey: .candidates)) ?? []).compactMap(\.value)
        typedIDs = (try? box.decode([LookUpTypedID].self, forKey: .typedIDs)) ?? []
        tvdbCredit = (try? box.decode(Bool.self, forKey: .tvdbCredit)) ?? false
        localArtwork = (try? box.decode([String].self, forKey: .localArtwork)) ?? []
        artworkRoles = (try? box.decode([LookUpArtworkRole].self, forKey: .artworkRoles)) ?? []
        flac = (try? box.decodeIfPresent(LookUpFlac.self, forKey: .flac)) ?? nil
        previewsOffered = (try? box.decode(Bool.self, forKey: .previewsOffered)) ?? false
        defaultDestination = (try? box.decode(String.self, forKey: .defaultDestination)) ?? ""
        packageName = (try? box.decode(String.self, forKey: .packageName)) ?? ""
        rememberOffer = (try? box.decode([String].self, forKey: .rememberOffer)) ?? []
    }
}

/// What one chosen entry would write (the answer of --catalog-detail).
struct LookUpDetail: Decodable, Equatable {
    // The catalogue.
    let provider: String
    // The IDs the entry adds.
    let ids: [String: String]
    // The values it would change, as text.
    let fields: [String: String]
    // Role → address of each catalogue picture.
    let artwork: [String: String]
    // The TMDB age ratings that could be added next to the file's own (movies only), one plain line each.
    let ratings: [String]

    private enum Keys: String, CodingKey { case provider, ids, fields, artwork = "catalog_artwork", ratings }

    /// Reads the answer leniently; the ratings become short lines "GB: 15".
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        provider = (try? box.decode(String.self, forKey: .provider)) ?? ""
        ids = Self.texts(try? box.decode([String: LookUpJSON].self, forKey: .ids))
        fields = Self.texts(try? box.decode([String: LookUpJSON].self, forKey: .fields))
        artwork = Self.texts(try? box.decode([String: LookUpJSON].self, forKey: .artwork))
        let raw = (try? box.decode([LookUpJSON].self, forKey: .ratings)) ?? []
        ratings = raw.compactMap(Self.ratingLine)
    }

    /// A detail made by hand (tests).
    init(provider: String, ids: [String: String] = [:], fields: [String: String] = [:], artwork: [String: String] = [:], ratings: [String] = []) {
        self.provider = provider; self.ids = ids; self.fields = fields; self.artwork = artwork; self.ratings = ratings
    }

    // Every value as text (numbers and booleans as they read; anything deeper as nothing).
    private static func texts(_ found: [String: LookUpJSON]?) -> [String: String] {
        var result: [String: String] = [:]
        for (key, value) in found ?? [:] {
            switch value {
            case .string(let text): result[key] = text
            case .number(let number): result[key] = number == number.rounded() ? String(Int(number)) : String(number)
            case .bool(let flag): result[key] = flag ? "yes" : "no"
            default: break
            }
        }
        return result
    }

    // One rating as a short line, from the keys the worker uses (territory and rating); nil when it has neither.
    private static func ratingLine(_ value: LookUpJSON) -> String? {
        guard case .object(let box) = value else { return nil }
        let place = box["territory"]?.text ?? box["country"]?.text ?? ""
        let label = box["rating"]?.text ?? box["label"]?.text ?? box["certification"]?.text ?? ""
        if label.isEmpty { return nil }
        return place.isEmpty ? label : "\(place): \(label)"
    }
}

/// A small preview of one catalogue picture (the answer of --catalog-picture).
struct LookUpPicture: Decodable, Equatable {
    // The preview file inside the worker's temporary folder.
    let path: String
    // The temporary folder; the app deletes it as soon as the picture is loaded.
    let folder: String
    let width: Int?
    let height: Int?
    // "jpeg" or "png".
    let type: String?
    let bytes: Int?
}

/// Everything the person has chosen in the window. A plain value, so a test can build one and check the requests made from it.
struct LookUpChoices: Equatable {
    // "movie" or "episode"; nil lets the worker decide from the file.
    var kind: String?
    // The answer to "use the episode named in the file name?": true, false, or nil when not answered.
    var useFilenameEpisode: Bool?
    // The catalogues ticked for this search; nil means every one the worker offers.
    var ticked: Set<String>?
    // The search words per catalogue, when the person changed them.
    var phrases: [String: String] = [:]
    // The entry chosen per catalogue: provider → LookUpCandidate.id. A catalogue with no entry here is not used.
    var picks: [String: String] = [:]
    // IDs typed by the person: provider → text.
    var typedIDs: [String: String] = [:]
    // What to do with an old EIDR if the title changes, for this file only (nil means the Settings choice).
    var eidrChange: String?
    // Catalogues where the person chose "Use none", so a new search does not pick the sure entry again.
    var declined: Set<String> = []
    // Whether to add the TMDB age ratings next to the existing ones.
    var addRatings = false
    // Whether to download the catalogue pictures, and which roles (nil means all offered).
    var downloadArtwork = false
    var artworkRoles: Set<String>?
    // Pictures chosen from files: role → path.
    var localArtwork: [String: String] = [:]
    // Whether to remove the FLAC track.
    var removeFLAC = false
    // Whether to make seek previews.
    var previews = false
    // Whether to remember the chosen catalogues as "always use these".
    var rememberCatalogues = false
    // The folder the package goes to.
    var destination = ""
}

/// The rules of the window as plain functions.
enum LookUpRules {
    /// The most characters of a typed search shown or sent.
    static let longestPhrase = 200

    // MARK: Requests

    /// The text of one JSON object, with its keys in a fixed order.
    static func json(_ object: [String: Any]) -> String {
        guard JSONSerialization.isValidJSONObject(object),
              let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys, .withoutEscapingSlashes]) else { return "{}" }
        return String(decoding: data, as: UTF8.self)
    }

    /// The --catalog-search request.
    /// - Parameters:
    ///   - source: the file's path.
    ///   - choices: what the person chose so far.
    static func searchRequest(source: String, choices: LookUpChoices) -> String {
        var request: [String: Any] = ["source": source]
        if let kind = choices.kind { request["kind"] = kind }
        if let answer = choices.useFilenameEpisode { request["use_filename_episode"] = answer }
        if let ticked = choices.ticked { request["providers"] = ticked.sorted() }
        let phrases = choices.phrases.compactMapValues { text -> String? in
            let cut = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(longestPhrase))
            return cut.isEmpty ? nil : cut
        }
        if !phrases.isEmpty { request["phrases"] = phrases }
        return json(request)
    }

    /// The --catalog-detail request for one entry.
    static func detailRequest(source: String, candidate: LookUpCandidate, choices: LookUpChoices) -> String {
        var request: [String: Any] = ["source": source, "candidate": candidate.raw.any]
        if let kind = choices.kind { request["kind"] = kind }
        if let answer = choices.useFilenameEpisode { request["use_filename_episode"] = answer }
        return json(request)
    }

    /// The --catalog-save job.
    /// - Parameters:
    ///   - source: the file's path.
    ///   - reply: the search answer the choices were made against.
    ///   - choices: what the person chose.
    static func saveJob(source: String, reply: LookUpSearchReply, choices: LookUpChoices) -> String {
        var job: [String: Any] = ["source": source, "destination": choices.destination, "kind": choices.kind ?? reply.kind]
        if let answer = choices.useFilenameEpisode { job["use_filename_episode"] = answer }
        // The chosen entries, exactly as the search returned them, in the catalogues' own order.
        let picked = pickedCandidates(reply: reply, choices: choices)
        if !picked.isEmpty { job["picks"] = picked.map { ["provider": $0.provider, "candidate": $0.raw.any] } }
        // Typed IDs: only the ones the person changed. An ID already in the file is not sent, so it can never overwrite the ID
        // of the entry they picked.
        let ids = changedIDs(reply: reply, choices: choices)
        if !ids.isEmpty { job["ids"] = ids }
        if let change = choices.eidrChange { job["eidr_change"] = change }
        if choices.addRatings, picked.contains(where: { $0.provider == "tmdb" }), (choices.kind ?? reply.kind) == "movie" { job["add_tmdb_ratings"] = true }
        if choices.downloadArtwork {
            job["download_catalog_artwork"] = true
            if let roles = choices.artworkRoles { job["artwork_roles"] = roles.sorted() }
        }
        if !choices.localArtwork.isEmpty { job["local_artwork"] = choices.localArtwork }
        if choices.removeFLAC { job["remove_flac"] = true }
        if choices.previews { job["previews"] = true }
        if choices.rememberCatalogues && !picked.isEmpty { job["remember_catalogs"] = true }
        return json(job)
    }

    /// The IDs the person typed that differ from what the file already holds, for the IDs this kind offers. An ID left as it was is
    /// not the person's choice, and a picked entry's own ID wins over it.
    /// - Parameters:
    ///   - reply: the search answer (it names the IDs offered and what the file holds now).
    ///   - choices: what the person chose.
    /// - Returns: provider → trimmed text, only for non-empty changed IDs.
    static func changedIDs(reply: LookUpSearchReply, choices: LookUpChoices) -> [String: String] {
        var changed: [String: String] = [:]
        for item in reply.typedIDs {
            let typed = (choices.typedIDs[item.provider] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !typed.isEmpty && typed != item.current.trimmingCharacters(in: .whitespacesAndNewlines) { changed[item.provider] = typed }
        }
        return changed
    }

    /// The typed IDs to keep when a new search answer arrives: only the IDs the new kind offers (a film's TMDB ID does not stay
    /// after a switch to Episode, where there is no box to clear it), and the file's own value for any box not yet touched.
    /// - Parameters:
    ///   - typed: what is typed now.
    ///   - reply: the new search answer.
    static func typedIDsAfterSearch(_ typed: [String: String], reply: LookUpSearchReply) -> [String: String] {
        var kept: [String: String] = [:]
        for item in reply.typedIDs { kept[item.provider] = typed[item.provider] ?? item.current }
        return kept
    }

    /// The entries the person has chosen, one per catalogue, in the order the search listed them.
    static func pickedCandidates(reply: LookUpSearchReply, choices: LookUpChoices) -> [LookUpCandidate] {
        reply.candidates.filter { choices.picks[$0.provider] == $0.id }
    }

    /// The entry to start with in each catalogue: the first one the worker called "sure". A catalogue with none sure starts with
    /// no entry chosen, so nothing is written from a guess.
    static func defaultPicks(reply: LookUpSearchReply) -> [String: String] {
        var picks: [String: String] = [:]
        for candidate in reply.candidates where candidate.level == "sure" && picks[candidate.provider] == nil {
            picks[candidate.provider] = candidate.id
        }
        return picks
    }

    /// The catalogues to tick when a search comes back: the ones that were searched this time.
    static func tickedAfterSearch(reply: LookUpSearchReply) -> Set<String> {
        Set(reply.providers.filter { $0.searched && $0.available }.map(\.key))
    }

    // MARK: Plain words

    /// What to say beside a catalogue's row, or nil when there is nothing to add.
    static func rowNote(_ row: LookUpCatalogueRow) -> String? {
        if !row.available {
            switch row.needs {
            case "key": return "Needs a \(row.label) key. Add it in Settings, Catalogs."
            case "token": return "Needs a \(row.label) access token. Add it in Settings, Catalogs."
            case "dataset": return "Needs the IMDb data files. Choose their folder in Settings, Catalogs."
            default: return "Not available now."
            }
        }
        if row.error != nil { return "\(row.label) could not be searched just now. The other catalogues were not affected." }
        if row.searched { return row.count == 0 ? "Nothing found." : row.count == 1 ? "1 entry found." : "\(row.count) entries found." }
        return nil
    }

    /// The plain sentence for a search that failed as a whole.
    static func searchFailure(reason: String?) -> String {
        "The search could not be done. " + (reason ?? "Try again.")
    }

    /// The words for a level.
    static func levelWord(_ level: String?) -> String? {
        switch level {
        case "sure": return "Sure match"
        case "possible": return "Possible match"
        default: return nil
        }
    }

    // MARK: Typed IDs

    /// Why a typed ID cannot be used, or nil when it is empty or fine.
    /// - Parameters:
    ///   - text: what was typed.
    ///   - pattern: the regular expression the whole ID must match (from the worker).
    ///   - label: the catalogue's name for the sentence.
    static func typedIDProblem(_ text: String, pattern: String, label: String) -> String? {
        let cut = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if cut.isEmpty { return nil }
        guard cut.range(of: "^(?:" + pattern + ")$", options: .regularExpression) != nil else {
            return "That is not a \(label) ID. Check it and try again."
        }
        return nil
    }

    // MARK: Saving

    /// Whether the window may save now, and if not, why in plain words.
    enum SaveCheck: Equatable {
        case ready
        case blocked(String)
        /// The reason, or nil when ready.
        var reason: String? { if case .blocked(let words) = self { return words } else { return nil } }
    }

    /// Checks everything the save needs before it is offered.
    /// - Parameters:
    ///   - reply: the search answer.
    ///   - choices: what the person chose.
    ///   - exists: says whether a path exists (the real file system in the app, a fixed list in a test).
    static func canSave(reply: LookUpSearchReply?, choices: LookUpChoices, exists: (String) -> Bool) -> SaveCheck {
        guard let reply else { return .blocked("Search first.") }
        let nothing = pickedCandidates(reply: reply, choices: choices).isEmpty
            && changedIDs(reply: reply, choices: choices).isEmpty
            && choices.localArtwork.isEmpty && !choices.removeFLAC
        if nothing { return .blocked("Choose an entry, type an ID or choose a picture first.") }
        for item in reply.typedIDs {
            if let problem = typedIDProblem(choices.typedIDs[item.provider] ?? "", pattern: item.pattern, label: item.provider.uppercased()) {
                return .blocked(problem)
            }
        }
        if choices.destination.isEmpty { return .blocked("Choose the folder to save in.") }
        if !reply.packageName.isEmpty && exists((choices.destination as NSString).appendingPathComponent(reply.packageName)) {
            return .blocked("“\(reply.packageName)” is already in that folder. Choose another folder.")
        }
        return .ready
    }

    /// The catalogues the Settings ticks allow for a kind, in the worker's names. Nil (never chosen) means every catalogue.
    /// - Parameters:
    ///   - episode: true for an episode, false for a film.
    ///   - store: where Settings are kept.
    static func settingsTicks(episode: Bool, in store: SettingsStore) -> Set<String>? {
        CatalogChoices.providers(episode: episode, in: store).map { Set($0.map(\.rawValue)) }
    }

    /// Whether a catalogue may be searched under Settings: ticked there, or Settings never chose. MusicBrainz is separate: it
    /// is a limit, not a default, so a single window never overrides an untick (D-548); this window searches video catalogues only.
    static func settingsAllow(provider: String, episode: Bool, in store: SettingsStore) -> Bool {
        settingsTicks(episode: episode, in: store)?.contains(provider) ?? true
    }

    /// The names of the files shown by the window's title bar and Accessibility.
    static func windowTitle(file: String) -> String { "Look Up & Tag: \(file)" }
}
