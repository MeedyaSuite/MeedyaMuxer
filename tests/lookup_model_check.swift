// Runs the rules of the Look Up & Tag window and the cover picture row without any window (D-537, D-544).
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the answers of the worker are read leniently (one bad entry never loses the list); only a line that carries
// this run's token is believed (D-216); the save job holds exactly the entries the person chose, as the worker sent them; Save is
// refused with a plain reason until it could work; the cover choice is sent only when it changes something; and a picture that
// cannot be a cover is refused in plain words. Built with src/apple/LookUpModel.swift, EngineLines.swift, CoverRules.swift,
// CatalogQuestion.swift, CatalogChoices.swift, SettingsStore.swift, ResizableSheet.swift and tests/memory_settings.swift by
// tests/test_lookup_model.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

@main
struct LookUpModelCheck {
    // Set by the first failed check; main then exits with status 1.
    static var failed = false

    /// Records one check: prints FAIL with the description when ok is false.
    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// A search answer as the worker prints it: two catalogues, three entries (one sure, one possible, one TheTVDB with a number id).
    static let searchJSON = """
    {"file":"Film.mkv","path":"/m/Film.mkv","kind":"movie","read":{"title":"Film","year":2022},"filename_episode":null,
     "providers":[{"key":"tmdb","label":"TMDB","available":true,"needs":null,"default_phrase":"Film","searched":true,"error":null,"count":2,"phrase":"Film"},
                  {"key":"tvdb","label":"TheTVDB","available":false,"needs":"key","default_phrase":"Film","searched":false,"error":null,"count":0},
                  {"key":"apple","label":"Apple TV","available":true,"needs":null,"default_phrase":"Film","searched":true,"error":"OSError","count":0,"phrase":"Film"}],
     "candidates":[{"provider":"tmdb","catalog":"TMDB","id":28,"title":"Film","year":"2022","label":"Film (2022) TMDB 28","level":"sure","poster_url":"https://image.tmdb.org/p.jpg","candidate":{"provider":"tmdb","id":28,"raw":{"id":28,"poster_path":"/p.jpg"}}},
                   {"provider":"tmdb","catalog":"TMDB","id":"29","title":"Film 2","year":2023,"label":"Film 2","level":"possible","candidate":{"provider":"tmdb","id":29,"raw":{"id":29}}},
                   {"catalog":"broken entry with no provider"}],
     "typed_ids":[{"provider":"tmdb","pattern":"[0-9]+","current":""},{"provider":"imdb","pattern":"tt[0-9]+","current":"tt1"}],
     "tvdb_credit":false,"local_artwork":["poster.jpg"],"artwork_roles":[{"role":"poster","formats":"PNG or JPEG"}],
     "flac":{"track":2,"offered":true,"reason":null,"tools_ready":true},"previews_offered":true,
     "default_destination":"/m","package_name":"Film - library package","remember_offer":["tmdb"]}
    """

    /// Decodes the sample search answer.
    static func sample() -> LookUpSearchReply? { try? JSONDecoder().decode(LookUpSearchReply.self, from: Data(searchJSON.utf8)) }

    static func main() {
        // MARK: reading the answers
        let reply = sample()
        expect(reply != nil, "the search answer decodes")
        guard let reply else { print("DONE"); exit(1) }
        expect(reply.candidates.count == 2, "an entry with no provider is dropped, the rest stay (\(reply.candidates.count))")
        expect(reply.candidates[0].entryID == "28" && reply.candidates[1].entryID == "29", "numbers and text read as ids")
        expect(reply.candidates[1].year == "2023", "a year given as a number reads as text")
        expect(reply.candidates[0].id == "tmdb:28", "an entry is identified by catalogue and id")
        expect(reply.providers.count == 3 && reply.providers[1].needs == "key", "three catalogue rows, the second needs a key")
        expect(reply.providers[2].error == "OSError", "a catalogue's own failure is on its own row")
        expect(reply.flac?.offered == true && reply.flac?.toolsReady == true, "the FLAC offer is read")
        expect(reply.packageName == "Film - library package" && reply.defaultDestination == "/m", "folder and package name are read")
        expect(reply.filenameEpisode == nil, "no file-name question when null")
        // An empty or odd answer still decodes to safe values.
        let bare = try? JSONDecoder().decode(LookUpSearchReply.self, from: Data("{}".utf8))
        expect(bare != nil && bare?.candidates.isEmpty == true && bare?.kind == "movie" && bare?.flac == nil, "an empty answer is safe")

        // MARK: defaults and the picks
        let picks = LookUpRules.defaultPicks(reply: reply)
        expect(picks == ["tmdb": "tmdb:28"], "only the sure entry starts chosen (\(picks))")
        expect(LookUpRules.tickedAfterSearch(reply: reply) == ["tmdb", "apple"], "ticked after a search = searched and available")

        // MARK: requests
        var choices = LookUpChoices()
        choices.destination = "/out"
        choices.picks = picks
        let search = LookUpRules.searchRequest(source: "/m/Film.mkv", choices: choices)
        expect(search == "{\"source\":\"/m/Film.mkv\"}", "a first search names only the file (\(search))")
        choices.kind = "episode"; choices.useFilenameEpisode = true; choices.ticked = ["tmdb", "apple"]
        choices.phrases = ["tmdb": "  New words  ", "apple": "   "]
        let search2 = LookUpRules.searchRequest(source: "/m/Film.mkv", choices: choices)
        let object = (try? JSONSerialization.jsonObject(with: Data(search2.utf8))) as? [String: Any] ?? [:]
        expect(object["kind"] as? String == "episode" && object["use_filename_episode"] as? Bool == true, "kind and answer are sent")
        expect((object["providers"] as? [String]) == ["apple", "tmdb"], "ticked catalogues are sent in a fixed order")
        expect((object["phrases"] as? [String: String]) == ["tmdb": "New words"], "words are trimmed and a blank one is not sent")
        choices.kind = "movie"; choices.useFilenameEpisode = nil

        // MARK: the save job
        choices.typedIDs = ["tmdb": " 28 ", "imdb": ""]
        choices.addRatings = true; choices.downloadArtwork = true; choices.artworkRoles = ["poster"]
        choices.localArtwork = ["fanart": "/p/f.jpg"]; choices.removeFLAC = true; choices.previews = true; choices.rememberCatalogues = true
        let job = (try? JSONSerialization.jsonObject(with: Data(LookUpRules.saveJob(source: "/m/Film.mkv", reply: reply, choices: choices).utf8))) as? [String: Any] ?? [:]
        expect(job["destination"] as? String == "/out" && job["source"] as? String == "/m/Film.mkv", "source and folder in the job")
        let sent = job["picks"] as? [[String: Any]] ?? []
        expect(sent.count == 1 && sent[0]["provider"] as? String == "tmdb", "only the chosen entry is sent")
        let candidate = sent.first?["candidate"] as? [String: Any]
        expect((candidate?["raw"] as? [String: Any])?["id"] as? Int == 28, "the entry goes back exactly as the worker sent it (whole numbers stay whole)")
        expect((job["ids"] as? [String: String]) == ["tmdb": "28"], "typed ids are trimmed and a blank one is left out")
        expect(job["add_tmdb_ratings"] as? Bool == true, "ratings asked for a TMDB film")
        expect(job["download_catalog_artwork"] as? Bool == true && (job["artwork_roles"] as? [String]) == ["poster"], "artwork choice")
        expect((job["local_artwork"] as? [String: String]) == ["fanart": "/p/f.jpg"], "chosen picture files")
        expect(job["remove_flac"] as? Bool == true && job["previews"] as? Bool == true && job["remember_catalogs"] as? Bool == true, "extras")
        // What to do with an old EIDR goes with the job only when the person chose it for this file (D-627).
        expect(job["eidr_change"] == nil, "nothing chosen, nothing sent")
        var eidrChoices = choices
        eidrChoices.eidrChange = "keep"
        expect(LookUpRules.saveJob(source: "/m/Film.mkv", reply: reply, choices: eidrChoices).contains("\"eidr_change\":\"keep\""), "the choice is sent")
        // Ratings are for films with a TMDB entry only; "remember" needs a chosen entry.
        choices.kind = "episode"
        let episodeJob = (try? JSONSerialization.jsonObject(with: Data(LookUpRules.saveJob(source: "/m/Film.mkv", reply: reply, choices: choices).utf8))) as? [String: Any] ?? [:]
        expect(episodeJob["add_tmdb_ratings"] == nil, "no ratings for an episode")
        choices.kind = "movie"; choices.picks = [:]
        let none = (try? JSONSerialization.jsonObject(with: Data(LookUpRules.saveJob(source: "/m/Film.mkv", reply: reply, choices: choices).utf8))) as? [String: Any] ?? [:]
        expect(none["picks"] == nil && none["remember_catalogs"] == nil && none["add_tmdb_ratings"] == nil, "no entry chosen: no picks, no remember, no ratings")

        // MARK: an ID already in the file never overwrites the entry the person picked (review S-1)
        var held = LookUpChoices(); held.destination = "/out"; held.kind = "movie"; held.picks = picks
        held.typedIDs = ["tmdb": "", "imdb": "tt1"]
        let heldJob = (try? JSONSerialization.jsonObject(with: Data(LookUpRules.saveJob(source: "/m/Film.mkv", reply: reply, choices: held).utf8))) as? [String: Any] ?? [:]
        expect(heldJob["ids"] == nil, "IDs left as the file has them are not sent, so the picked entry's ID wins (\(String(describing: heldJob["ids"])))")
        held.typedIDs = ["tmdb": "", "imdb": "tt9"]
        let heldJob2 = (try? JSONSerialization.jsonObject(with: Data(LookUpRules.saveJob(source: "/m/Film.mkv", reply: reply, choices: held).utf8))) as? [String: Any] ?? [:]
        expect((heldJob2["ids"] as? [String: String]) == ["imdb": "tt9"], "only the ID the person changed is sent")
        var untouched = LookUpChoices(); untouched.destination = "/out"; untouched.typedIDs = ["imdb": "tt1"]
        expect(LookUpRules.canSave(reply: reply, choices: untouched, exists: { _ in false }).reason?.hasPrefix("Choose an entry") == true, "an ID the file already had is not a choice")

        // MARK: a switch of kind drops the IDs the new kind has no box for (review S-2)
        let afterSwitch = LookUpRules.typedIDsAfterSearch(["tmdb": "999", "tvdb": "5"], reply: reply)
        expect(afterSwitch["tvdb"] == nil && afterSwitch["tmdb"] == "999" && afterSwitch["imdb"] == "tt1", "only IDs the reply offers stay; a missing box takes the file's own value (\(afterSwitch))")

        // MARK: a queued save lists the cover (review S-3)
        expect(CoverRules.queueNote(.keep) == nil && CoverRules.queueNote(.remove) == "Cover picture removed", "queue words for keep and remove")
        expect(CoverRules.queueNote(.replace(path: "/p/new.jpg")) == "Cover picture replaced by “new.jpg”", "queue words for a replacement name the file")

        // MARK: Save is refused until it could work
        var plain = LookUpChoices(); plain.kind = "movie"; plain.destination = "/out"
        expect(LookUpRules.canSave(reply: nil, choices: plain, exists: { _ in false }).reason == "Search first.", "no search yet")
        expect(LookUpRules.canSave(reply: reply, choices: plain, exists: { _ in false }).reason?.hasPrefix("Choose an entry") == true, "nothing chosen")
        plain.picks = picks
        expect(LookUpRules.canSave(reply: reply, choices: plain, exists: { _ in false }) == .ready, "ready with a sure entry and a folder")
        expect(LookUpRules.canSave(reply: reply, choices: plain, exists: { $0 == "/out/Film - library package" }).reason?.contains("already in that folder") == true, "the package folder exists")
        plain.destination = ""
        expect(LookUpRules.canSave(reply: reply, choices: plain, exists: { _ in false }).reason == "Choose the folder to save in.", "no folder")
        plain.destination = "/out"; plain.typedIDs = ["imdb": "12"]
        expect(LookUpRules.canSave(reply: reply, choices: plain, exists: { _ in false }).reason?.contains("IMDB ID") == true, "a wrong IMDb id is refused")
        plain.typedIDs = ["imdb": "tt123"]
        expect(LookUpRules.canSave(reply: reply, choices: plain, exists: { _ in false }) == .ready, "a right IMDb id is fine")
        var idOnly = LookUpChoices(); idOnly.destination = "/out"; idOnly.typedIDs = ["tmdb": "28"]
        expect(LookUpRules.canSave(reply: reply, choices: idOnly, exists: { _ in false }) == .ready, "a typed id alone is enough")
        expect(LookUpRules.typedIDProblem("", pattern: "[0-9]+", label: "TMDB") == nil, "an empty id is no problem")
        expect(LookUpRules.typedIDProblem("12a", pattern: "[0-9]+", label: "TMDB") != nil, "a partly matching id is refused (the whole id must match)")
        expect(LookUpRules.typedIDProblem("123", pattern: "[0-9]+", label: "TMDB") == nil, "a numeric id is fine")

        // MARK: plain words
        expect(LookUpRules.rowNote(reply.providers[1])?.contains("Needs a TheTVDB key") == true, "missing key says what to do")
        expect(LookUpRules.rowNote(reply.providers[2])?.contains("The other catalogues were not affected") == true, "a failed catalogue marks only itself")
        expect(LookUpRules.rowNote(reply.providers[0]) == "2 entries found.", "count of entries")
        expect(LookUpRules.levelWord("sure") == "Sure match" && LookUpRules.levelWord(nil) == nil, "level words")

        // MARK: only this run's token is believed (D-216)
        let lines = ["MEEDYA_CATALOG_SEARCH=OTHER:{\"forged\":true}", "MEEDYA_CATALOG_SEARCH=TOKEN:{\"a\":1}", "plain text",
                     "MEEDYA_CATALOG_SEARCH=TOKEN:{\"a\":2}", "MEEDYA_CATALOG_SEARCH={\"no\":\"token\"}"]
        expect(EngineLines.answer("MEEDYA_CATALOG_SEARCH", token: "TOKEN", in: lines).map { String(decoding: $0, as: UTF8.self) } == "{\"a\":2}", "the last line with the right token wins")
        expect(EngineLines.answer("MEEDYA_CATALOG_SEARCH", token: "NONE", in: lines) == nil, "no line with another token")
        expect(EngineLines.answer("MEEDYA_CATALOG_SEARCH", token: "", in: ["MEEDYA_CATALOG_SEARCH=:{}"]) == nil, "an empty token is never accepted")
        let failure = ["Run log: /x", "Catalog search failed: ValueError: Choose an existing MKV, MP4, M4V or MOV file.", "    Catalog search failed: Fake: trace line"]
        expect(EngineLines.failureReason(in: failure) == "Choose an existing MKV, MP4, M4V or MOV file.", "the reason comes from the worker's own line, not the trace")
        expect(EngineLines.failureReason(in: ["nothing useful"]) == nil, "no reason when none was given")

        // MARK: Settings ticks
        let store = MemorySettings()
        expect(LookUpRules.settingsAllow(provider: "tvdb", episode: true, in: store), "never chosen: every catalogue allowed")
        CatalogChoices.setProviders([.tmdb], episode: false, in: store)
        expect(LookUpRules.settingsAllow(provider: "tmdb", episode: false, in: store) && !LookUpRules.settingsAllow(provider: "apple", episode: false, in: store), "the Settings ticks decide per kind")
        expect(LookUpRules.settingsAllow(provider: "apple", episode: true, in: store), "the other kind is untouched")

        // MARK: the cover choice
        expect(CoverChoice.keep.request == nil && !CoverChoice.keep.isChange, "keep sends nothing")
        expect(CoverChoice.remove.request == CoverRequest(action: "remove", path: nil) && CoverChoice.remove.isChange, "remove")
        let replace = CoverChoice.replace(path: "/p/c.png")
        let encoded = (try? JSONEncoder().encode(replace.request)).map { String(decoding: $0, as: UTF8.self) } ?? ""
        expect(encoded.contains("\"action\":\"replace\"") && encoded.contains("c.png"), "replace carries the file (\(encoded))")
        let removed = (try? JSONEncoder().encode(CoverChoice.remove.request)).map { String(decoding: $0, as: UTF8.self) } ?? ""
        expect(!removed.contains("path"), "remove carries no path (\(removed))")
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0, 0])
        expect(CoverRules.problem(name: "c.png", header: png, size: (500, 700), byteCount: 100, limit: 5000) == nil, "a good PNG passes")
        expect(CoverRules.problem(name: "c.gif", header: png, size: (5, 5), byteCount: 100, limit: 5000)?.contains("not supported") == true, "another kind is unsupported")
        expect(CoverRules.problem(name: "c.png", header: Data([1, 2, 3]), size: (5, 5), byteCount: 100, limit: 5000)?.contains("damaged") == true, "wrong first bytes mean damaged")
        expect(CoverRules.problem(name: "c.jpg", header: Data([0xFF, 0xD8, 0xFF]), size: nil, byteCount: 100, limit: 5000)?.contains("damaged") == true, "no readable size means damaged")
        expect(CoverRules.problem(name: "c.jpg", header: Data([0xFF, 0xD8, 0xFF]), size: (6000, 100), byteCount: 100, limit: 5000)?.contains("too large (6000 × 100") == true, "too large says the size")
        expect(CoverRules.problem(name: "c.jpg", header: Data(), size: nil, byteCount: 0, limit: 5000) == "That file is empty.", "empty file")
        expect(CoverRules.summary(nil) == "Reading the cover picture…", "summary while reading")
        let reading = try? JSONDecoder().decode(CoverReading.self, from: Data("{\"present\":true,\"kind\":\"front picture\",\"count\":2,\"type\":\"jpeg\",\"width\":600,\"height\":900,\"bytes\":240000,\"path\":null,\"folder\":null,\"refused\":null}".utf8))
        expect(CoverRules.summary(reading) == "Front picture, 600 × 900, JPEG, 240 KB. The file holds 2 pictures; the first is shown.", "summary (\(CoverRules.summary(reading)))")
        let none2 = try? JSONDecoder().decode(CoverReading.self, from: Data("{\"present\":false,\"count\":0,\"bytes\":0}".utf8))
        expect(CoverRules.summary(none2) == "This file has no cover picture.", "no cover")
        expect(CoverRules.pendingNote(.keep) == nil && CoverRules.pendingNote(.remove)?.contains("removed") == true, "pending notes")
        expect(CoverRules.pendingNote(replace)?.contains("“c.png”") == true, "pending note names the file")
        let temp = URL(fileURLWithPath: "/tmp/x", isDirectory: true)
        expect(CoverRules.isOurPreviewFolder(URL(fileURLWithPath: "/tmp/x/meedya-preview-abc", isDirectory: true), temporary: temp), "our preview folder")
        expect(!CoverRules.isOurPreviewFolder(URL(fileURLWithPath: "/tmp/x/other", isDirectory: true), temporary: temp), "another folder is never deleted")
        expect(!CoverRules.isOurPreviewFolder(URL(fileURLWithPath: "/Users/me/meedya-preview-abc", isDirectory: true), temporary: temp), "a folder outside the temporary one is never deleted")
        expect(!CoverRules.isOurPreviewFolder(URL(fileURLWithPath: "/tmp/x/meedya-preview-abc/inner", isDirectory: true), temporary: temp), "a folder deeper inside is never deleted")

        print("DONE")
        if failed { exit(1) }
    }
}
