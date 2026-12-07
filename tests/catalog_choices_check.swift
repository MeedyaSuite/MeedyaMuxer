// Runs the settings and message rules of src/CatalogChoices.swift with a settings store held in memory.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/CatalogChoices.swift, src/SettingsStore.swift and tests/memory_settings.swift by
// test_catalog_choices.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

@main
struct CatalogChoicesCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() {
        let store = MemorySettings()
        expect(CatalogChoices.mode(in: store) == .automatic, "the default mode is automatic")
        expect(CatalogChoices.uncertain(in: store) == .ask, "the default for an unsure lookup is to ask and wait")
        expect(CatalogChoices.providers(episode: true, in: store) == nil, "no choice means every configured catalog")
        store.set("nonsense", forKey: CatalogChoices.modeKey)
        store.set("nonsense", forKey: CatalogChoices.uncertainKey)
        expect(CatalogChoices.mode(in: store) == .automatic && CatalogChoices.uncertain(in: store) == .ask, "damaged values fall back")
        store.set("hold", forKey: CatalogChoices.uncertainKey)
        var payload = CatalogChoices.workerPayload(in: store, skipAll: false)
        expect(payload["uncertain"] as? String == "hold" && payload["episode"] == nil, "the payload carries the choices")
        CatalogChoices.setProviders([.tmdb, .apple], episode: true, in: store)
        payload = CatalogChoices.workerPayload(in: store, skipAll: true)
        expect((payload["episode"] as? [String]) == ["apple", "tmdb"] && payload["skipAll"] as? Bool == true, "order and skip-all")

        // MusicBrainz is ticked until the person unticks it, and the worker is always told which.
        expect(CatalogChoices.musicBrainzOn(in: store), "MusicBrainz is ticked by default")
        expect((payload["music"] as? [String]) == ["musicbrainz"], "the payload names MusicBrainz when ticked")
        CatalogChoices.setMusicBrainz(false, in: store)
        expect(!CatalogChoices.musicBrainzOn(in: store), "unticking MusicBrainz is remembered")
        expect((CatalogChoices.workerPayload(in: store, skipAll: false)["music"] as? [String]) == [], "the payload is empty when unticked")
        store.set(["junk"], forKey: CatalogChoices.musicKey)
        expect(!CatalogChoices.musicBrainzOn(in: store), "a list without musicbrainz means off")
        CatalogChoices.setMusicBrainz(true, in: store)
        expect(CatalogChoices.musicBrainzOn(in: store), "ticking it again is remembered")

        // "Always Use These" is accepted only with this run's token.
        let line = "MEEDYA_REMEMBER_CATALOGS=TOKEN:{\"episode\": [\"tvdb\", \"apple\"]}"
        expect(!CatalogChoices.remember(line: line, token: "OTHER", in: store), "a wrong token is refused")
        expect(!CatalogChoices.remember(line: "MEEDYA_REMEMBER_CATALOGS={\"episode\": [\"tvdb\"]}", token: "TOKEN", in: store),
               "a line with no token is refused")
        expect(CatalogChoices.providers(episode: true, in: store) == [.apple, .tmdb], "a refused line changed nothing")
        store.set("ask", forKey: CatalogChoices.modeKey)
        expect(CatalogChoices.remember(line: line, token: "TOKEN", in: store), "the right token is accepted")
        expect(CatalogChoices.providers(episode: true, in: store) == [.apple, .tvdb], "the chosen catalogs are ticked")
        expect(CatalogChoices.mode(in: store) == .automatic, "and the mode becomes automatic")
        expect(!CatalogChoices.remember(line: "MEEDYA_REMEMBER_CATALOGS=TOKEN:{\"episode\": [\"bogus\"]}", token: "TOKEN", in: store),
               "an unknown catalog is not a choice")

        // The other lines.
        let held = "MEEDYA_CATALOG_REVIEW=TOKEN:{\"file\": \"a.mkv\", \"path\": \"/out/a.mkv\", \"kind\": \"episode\", \"reason\": \"2 close matches\", \"name\": \"Ghosts\"}"
        expect(CatalogChoices.held(from: held, token: "TOKEN")?.file == "a.mkv", "a held file is read")
        expect(CatalogChoices.held(from: held, token: "NOPE") == nil, "a held line without the token is ignored")
        expect(CatalogChoices.held(from: "MEEDYA_CATALOG_REVIEW={}", token: "TOKEN") == nil, "a tokenless held line is ignored")
        expect(CatalogChoices.skipAll(line: "MEEDYA_CATALOG_SKIP_ALL=TOKEN:true", token: "TOKEN"), "skip all is read")
        expect(!CatalogChoices.skipAll(line: "MEEDYA_CATALOG_SKIP_ALL=TOKEN:true", token: "X"), "skip all needs the token")

        print(failed ? "FAILED" : "DONE")
        if failed { exit(1) }
    }
}
