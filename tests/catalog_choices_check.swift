// Runs the settings and message rules of src/apple/CatalogChoices.swift with a settings store held in memory.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the rules in src/apple/CatalogChoices.swift that decide which online catalogs (Apple TV, TheTVDB, TMDB,
// MusicBrainz) the worker may search, what to do when a lookup is unsure, and which worker output lines the app trusts.
// A wrong default here would silently change which sites a user's file names are sent to, so the defaults, the fall-back
// from damaged settings and the per-run token check are all pinned. The settings store is the in-memory test one,
// so the user's real preferences are never read or changed.
// Built with src/apple/CatalogChoices.swift, src/apple/SettingsStore.swift and tests/memory_settings.swift by
// test_catalog_choices.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

/// @main marks the struct as the program entry point.
@main
struct CatalogChoicesCheck {
    // Set to true by the first failed check; main then exits with status 1.
    static var failed = false

    /// Records one check: prints FAIL with the description when ok is false, and remembers that something failed.
    static func expect(_ ok: Bool, _ what: String) {
        // Only failures print; passing checks are silent.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Runs every check in order and prints DONE or FAILED. Nothing here touches the real user settings.
    static func main() {
        // A fresh in-memory settings store, so every default seen below is the true first-run default.
        let store = MemorySettings()
        // With nothing saved the lookup mode must be automatic (search without asking first).
        expect(CatalogChoices.mode(in: store) == .automatic, "the default mode is automatic")
        // With nothing saved an unsure lookup must ask the person and wait (the safest choice: nothing is guessed).
        expect(CatalogChoices.uncertain(in: store) == .ask, "the default for an unsure lookup is to ask and wait")
        // No saved provider list means nil, which the worker reads as 'every configured catalog'.
        expect(CatalogChoices.providers(episode: true, in: store) == nil, "no choice means every configured catalog")
        // Store garbage under the mode key, to simulate a damaged or hand-edited settings file.
        store.set("nonsense", forKey: CatalogChoices.modeKey)
        // Same for the unsure-lookup key.
        store.set("nonsense", forKey: CatalogChoices.uncertainKey)
        // A garbage value must be ignored: both settings fall back to their defaults instead of crashing or turning a lookup off.
        expect(CatalogChoices.mode(in: store) == .automatic && CatalogChoices.uncertain(in: store) == .ask, "damaged values fall back")
        // Now store a valid, non-default choice: hold unsure files for review.
        store.set("hold", forKey: CatalogChoices.uncertainKey)
        // The settings as the app sends them to the worker (skip-all off).
        var payload = CatalogChoices.workerPayload(in: store, skipAll: false)
        // The payload must carry that choice, and must not list episode providers (none were chosen).
        expect(payload["uncertain"] as? String == "hold" && payload["episode"] == nil, "the payload carries the choices")
        // Choose TMDB then Apple for episodes (given in the wrong order on purpose).
        CatalogChoices.setProviders([.tmdb, .apple], episode: true, in: store)
        // Rebuild the payload, this time with 'skip all uncertain files' on.
        payload = CatalogChoices.workerPayload(in: store, skipAll: true)
        // The saved list must come out in the fixed precedence order (Apple before TMDB), whatever order it was chosen in, and skip-all must be true.
        expect((payload["episode"] as? [String]) == ["apple", "tmdb"] && payload["skipAll"] as? Bool == true, "order and skip-all")

        // MusicBrainz is ticked until the person unticks it, and the worker is always told which.
        // MusicBrainz is ticked until the person unticks it, and the worker is always told which.
        // No saved value means MusicBrainz is on.
        expect(CatalogChoices.musicBrainzOn(in: store), "MusicBrainz is ticked by default")
        // The payload (built before any change) must name musicbrainz in its music list.
        expect((payload["music"] as? [String]) == ["musicbrainz"], "the payload names MusicBrainz when ticked")
        expect(payload["wikidata"] as? Bool == true, "the Wikidata EIDR tick is on by default")
        // What happens to an old EIDR: replaced only when a new one is found, unless chosen otherwise (D-627).
        expect(payload["eidrChange"] as? String == "replace", "replace by default")
        store.set("ask", forKey: EIDRChangeChoice.key)
        expect(CatalogChoices.workerPayload(in: store, skipAll: false)["eidrChange"] as? String == "ask", "the stored choice is sent")
        store.set("junk", forKey: EIDRChangeChoice.key)
        expect(CatalogChoices.workerPayload(in: store, skipAll: false)["eidrChange"] as? String == "replace", "a damaged value means replace")
        // Untick MusicBrainz.
        CatalogChoices.setMusicBrainz(false, in: store)
        // The choice must be remembered.
        expect(!CatalogChoices.musicBrainzOn(in: store), "unticking MusicBrainz is remembered")
        // A new payload must carry an empty music list, not leave it out: the worker is always told, so it never has to guess.
        expect((CatalogChoices.workerPayload(in: store, skipAll: false)["music"] as? [String]) == [], "the payload is empty when unticked")
        // Store a music list that does not name MusicBrainz.
        store.set(["junk"], forKey: CatalogChoices.musicKey)
        // That must read as off, not as the default.
        expect(!CatalogChoices.musicBrainzOn(in: store), "a list without musicbrainz means off")
        // Tick it again.
        CatalogChoices.setMusicBrainz(true, in: store)
        // It must be remembered as on.
        expect(CatalogChoices.musicBrainzOn(in: store), "ticking it again is remembered")

        // "Always Use These" is accepted only with this run's token.
        // "Always Use These" is accepted only with this run's token.
        // A worker line that carries a token and a catalog choice (TheTVDB and Apple for episodes).
        let line = "MEEDYA_REMEMBER_CATALOGS=TOKEN:{\"episode\": [\"tvdb\", \"apple\"]}"
        // A line from a different run (wrong token) must be refused.
        expect(!CatalogChoices.remember(line: line, token: "OTHER", in: store), "a wrong token is refused")
        // A line with no token at all must also be refused (this and the next line check it).
        expect(!CatalogChoices.remember(line: "MEEDYA_REMEMBER_CATALOGS={\"episode\": [\"tvdb\"]}", token: "TOKEN", in: store),
               "a line with no token is refused")
        // Neither refused line may have changed anything: the list is still the Apple/TMDB one saved earlier.
        expect(CatalogChoices.providers(episode: true, in: store) == [.apple, .tmdb], "a refused line changed nothing")
        // Put the mode on 'ask', so the next check can see it switch to automatic.
        store.set("ask", forKey: CatalogChoices.modeKey)
        // The line with the right token is accepted.
        expect(CatalogChoices.remember(line: line, token: "TOKEN", in: store), "the right token is accepted")
        // The saved providers are now the chosen ones, in precedence order (Apple before TheTVDB).
        expect(CatalogChoices.providers(episode: true, in: store) == [.apple, .tvdb], "the chosen catalogs are ticked")
        // 'Always Use These' means stop asking, so the mode has become automatic.
        expect(CatalogChoices.mode(in: store) == .automatic, "and the mode becomes automatic")
        // A line naming a catalog that does not exist must not be taken as a choice (guards against a worker or injected line setting junk).
        expect(!CatalogChoices.remember(line: "MEEDYA_REMEMBER_CATALOGS=TOKEN:{\"episode\": [\"bogus\"]}", token: "TOKEN", in: store),
               "an unknown catalog is not a choice")

        // The other lines.
        // The other lines.
        // A worker line saying one file was held back for review, with the token.
        let held = "MEEDYA_CATALOG_REVIEW=TOKEN:{\"file\": \"a.mkv\", \"path\": \"/out/a.mkv\", \"kind\": \"episode\", \"reason\": \"2 close matches\", \"name\": \"Ghosts\"}"
        // With the right token the held file is read, and its file name is a.mkv.
        expect(CatalogChoices.held(from: held, token: "TOKEN")?.file == "a.mkv", "a held file is read")
        // With a different token the line is ignored (returns nil).
        expect(CatalogChoices.held(from: held, token: "NOPE") == nil, "a held line without the token is ignored")
        // A held line with no token and no body is ignored.
        expect(CatalogChoices.held(from: "MEEDYA_CATALOG_REVIEW={}", token: "TOKEN") == nil, "a tokenless held line is ignored")
        // The skip-all notice with the right token is read as true.
        expect(CatalogChoices.skipAll(line: "MEEDYA_CATALOG_SKIP_ALL=TOKEN:true", token: "TOKEN"), "skip all is read")
        // The same notice with the wrong token is not trusted.
        expect(!CatalogChoices.skipAll(line: "MEEDYA_CATALOG_SKIP_ALL=TOKEN:true", token: "X"), "skip all needs the token")

        // Print DONE or FAILED; the calling test looks for FAIL lines and for DONE.
        print(failed ? "FAILED" : "DONE")
        // Exit status 1 when anything failed.
        if failed { exit(1) }
    }
}
