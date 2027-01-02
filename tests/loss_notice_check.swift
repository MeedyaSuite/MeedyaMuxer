// Checks the pure rules of the loss notice and the companion wording, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/LossNotice.swift and src/apple/CompanionPlans.swift by tests/test_loss_notice_p1c.py. The dialogs
// (NSAlert and the SwiftUI list) are compiled but never run here.
//
//   rules                                  fixed checks of the rules (severity order, summary, remembered choice, ...)
//   items INSPECTION.json FORMAT           what the app reads from a worker inspection, as JSON on standard output
//   join CHECK.json                        what the app reads from a worker join check
//   unagreed FILE                          the stopped-job line of a worker run log
//   firstunagreed FILE                     the list the app keeps from a worker output with several such lines
//   joinkeeps CHECK.json                   the line a join dialog adds about formats that keep everything
//   echo ITEMS.json                        the items read and written back, as the app sends them to a job
//   companions INSPECTION.json FORMAT ALAC FLAC FALLBACK
//                                          the file row line and Edit Options lines from the worker's plan

// How it fits the project: a "loss notice" tells the person which details (cover art, chapters, HDR data, track names)
// a chosen output format cannot keep, and asks them to agree before the job runs. The wording and the rules (order,
// summary line, what may be remembered, what is sent back to the worker) are plain functions, so they are tested here
// without any window. Some modes print JSON on standard output for the Python test to compare with the worker's data;
// the others print "FAIL: ..." lines. Every mode ends with PASSED or FAILED and the exit status says which.
// Import Foundation for JSON coding, Data and URL.
import Foundation

// @main marks the struct's static main() as the program entry point.
@main
/// The check program: one struct of static functions, one per mode.
struct LossNoticeCheck {
    // Count of failed expectations (static: shared by every function, only touched on one thread).
    static var failures = 0

    /// Record one expectation: ok = the condition, what = the message shown when it is false.
    static func expect(_ ok: Bool, _ what: String) {
        // Only act on a failed expectation.
        if !ok {
            // Count it.
            failures += 1
            // Print a FAIL line (the Python test fails the run if it sees one).
            print("FAIL: \(what)")
        }
    }

    /// Print any JSON-compatible value as one line of JSON with sorted keys, so the Python test can compare it exactly.
    static func show(_ object: Any) {
        // Encode to JSON; try! stops the program on a programming error, which is acceptable in a check tool. Sorted keys keep output stable.
        let data = try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        // Print the bytes as UTF-8 text.
        print(String(decoding: data, as: UTF8.self))
    }

    /// Read a whole file as bytes (try! because a missing test file is a setup fault that should crash loudly).
    static func read(_ path: String) -> Data { try! Data(contentsOf: URL(fileURLWithPath: path)) }

    /// Build a sample LossItem: id, severity, optional file name, optional audio track number (nil = whole file) and kind (default "title").
    static func item(_ id: String, _ level: LossSeverity, file: String = "", track: Int? = nil,
                     kind: String = "title") -> LossItem {
        // Scope is "file" when no track is given, otherwise "track".
        LossItem(itemID: id, file: file, scope: track == nil ? "file" : "track", track: track,
                 // The track label mimics a real one ("Audio track 2 · English · AAC stereo"); a whole-file item is labelled "Whole file".
                 trackLabel: track.map { "Audio track \($0) · English · AAC stereo" } ?? "Whole file", kind: kind,
                 // The detail text is the id, the value is "v" and the effect is the standard "Not kept." sentence used by the tests below.
                 detail: id, value: "v", effect: "Not kept.", severity: level)
    }

    /// Entry point: choose a mode from the first command-line argument and run it.
    static func main() {
        // The command-line words; [0] is the program, [1] the mode, the rest are file paths.
        let arguments = CommandLine.arguments
        // Pick the mode name, or an empty string when none was given (which falls to the default case).
        switch arguments.count > 1 ? arguments[1] : "" {
        // Fixed checks of the rules.
        case "rules": rules()
        // Mode "items": inspection JSON and output format name.
        case "items": items(arguments[2], arguments[3])
        // Mode "join": a join-check JSON file.
        case "join": join(arguments[2])
        // Mode "unagreed": a worker log with the stopped-job line.
        case "unagreed": unagreed(arguments[2])
        // Mode "firstunagreed": a worker log with several stopped-job lines.
        case "firstunagreed": firstUnagreed(arguments[2])
        // Mode "joinkeeps": the formats that keep everything.
        case "joinkeeps": joinKeeps(arguments[2])
        // Mode "echo": read and write back items.
        case "echo": echo(arguments[2])
        // Mode "companions": the remaining arguments are passed on as a list.
        case "companions": companions(Array(arguments.dropFirst(2)))
        // Anything else is a usage error.
        default:
            // Report it as a failure line.
            print("FAIL: unknown mode")
            // And count it.
            failures += 1
        }
        // Print the verdict line.
        print(failures == 0 ? "PASSED" : "FAILED")
        // Exit status 0 only when no expectation failed.
        exit(failures == 0 ? 0 : 1)
    }

    /// Mode "rules": fixed checks of the pure rules of the notice (order, wording, remembered choice, grouping, job editing, older and newer workers).
    static func rules() {
        // A cosmetic item on audio track 2 (harmless: only looks or names are lost).
        let cosmetic = item("name", .cosmetic, track: 2)
        // A playback-affecting item on track 1 (colour data that changes how the picture plays).
        let playback = item("chroma", .playback, track: 1, kind: "chroma-location")
        // A whole-file item that cannot be recovered at all (a reel name).
        let lost = item("reel", .unrecoverable, kind: "reel-name")
        // One list holding all three severities.
        let mixed = [cosmetic, playback, lost]

        // Severity order: cannot be recovered, then playback, then cosmetic; by file and track inside a level.
        // Sorting must put unrecoverable first, then playback, then cosmetic.
        expect(LossNotice.sorted(mixed).map(\.itemID) == ["reel", "chroma", "name"], "severity order")
        // Three cosmetic items in mixed file and track order...
        let two = [item("b2", .cosmetic, file: "b.mkv", track: 2), item("a3", .cosmetic, file: "a.mkv", track: 3),
                   item("a1", .cosmetic, file: "a.mkv", track: 1)]
        // ...must sort by file name, then track number, inside the one level.
        expect(LossNotice.sorted(two).map(\.itemID) == ["a1", "a3", "b2"], "file then track inside a level")

        // The summary line, and the wording of the file row.
        // The summary line counts each level, most serious first.
        expect(LossNotice.summary(mixed) == "1 cannot be recovered · 1 affects playback or quality · 1 cosmetic",
               "summary of three levels: \(LossNotice.summary(mixed))")
        // A single level gives just that count.
        expect(LossNotice.summary([cosmetic, cosmetic]) == "2 cosmetic", "summary of one level")
        // No items gives an empty summary.
        expect(LossNotice.summary([]) == "", "summary of nothing")
        // The row warning for one detail is singular and names its level.
        expect(LossNotice.fileWarning(format: "MP4", items: [playback])
               == "MP4 cannot keep 1 detail (affects playback or quality).", "file warning of one detail")
        // With several details it is plural and names the most serious level.
        expect(LossNotice.fileWarning(format: "MP4", items: mixed)
               == "MP4 cannot keep 3 details (most serious: cannot be recovered).", "file warning of mixed levels")
        // No items means no warning at all (nil).
        expect(LossNotice.fileWarning(format: "MP4", items: []) == nil, "no warning without details")
        // The pending-job line says "Agreed: n detail(s) not kept" with the right plural.
        expect(LossNotice.agreedLine(1) == "Agreed: 1 detail not kept" && LossNotice.agreedLine(3) == "Agreed: 3 details not kept",
               "pending job summary")

        // The remembered choice: cosmetic only, and never when the job moves or replaces the original.
        // Only an all-cosmetic list counts as cosmetic-only (an empty list does not).
        expect(LossNotice.onlyCosmetic([cosmetic]) && !LossNotice.onlyCosmetic(mixed) && !LossNotice.onlyCosmetic([]),
               "only cosmetic")
        // With the setting "continue" and a cosmetic-only list the notice is agreed automatically.
        expect(LossNotice.agreedBySetting([cosmetic], choice: "continue", movesOriginal: false), "setting agrees cosmetic")
        // With the setting "ask" it never is.
        expect(!LossNotice.agreedBySetting([cosmetic], choice: "ask", movesOriginal: false), "ask means ask")
        // Never when the job moves or replaces the original file: a lost detail would then be lost for good.
        expect(!LossNotice.agreedBySetting([cosmetic], choice: "continue", movesOriginal: true),
               "never when the original is moved or replaced")
        // Never when a playback detail is present.
        expect(!LossNotice.agreedBySetting([cosmetic, playback], choice: "continue", movesOriginal: false),
               "never for a playback detail")
        // Never when an unrecoverable detail is present.
        expect(!LossNotice.agreedBySetting([cosmetic, lost], choice: "continue", movesOriginal: false),
               "never for a detail that cannot be recovered")
        // The "remember my choice" checkbox may be offered only for cosmetic-only lists that leave the original in place.
        expect(!LossNotice.mayRemember([playback], movesOriginal: false) && LossNotice.mayRemember([cosmetic], movesOriginal: false)
               && !LossNotice.mayRemember([cosmetic], movesOriginal: true), "checkbox rule")
        // An unknown severity from a newer worker is never cosmetic.
        // A severity name from a newer worker that this app does not know is treated as playback, so the person is asked.
        expect(LossSeverity(worker: "something-new") == .playback, "unknown severity is asked about")
        // An in-memory settings store so no preference file is written.
        let defaults = MemorySettings()
        // With nothing stored, the choice is "ask".
        expect(LossNotice.cosmeticChoice(defaults) == "ask", "default is ask")
        // Store "continue".
        defaults.set("continue", forKey: LossNotice.choiceKey)
        // It must be read back.
        expect(LossNotice.cosmeticChoice(defaults) == "continue", "stored continue")
        // Store a nonsense value.
        defaults.set("garbage", forKey: LossNotice.choiceKey)
        // An unknown value must be treated as "ask" (the safe default).
        expect(LossNotice.cosmeticChoice(defaults) == "ask", "unknown value is ask")
        // Mark the cosmetic item as agreed by the setting.
        let marked = LossNotice.markedAsAgreedBySetting([cosmetic])[0]
        // Its text must say so, and its id must be unchanged.
        expect(marked.text.hasSuffix("(agreed by your setting)") && marked.itemID == cosmetic.itemID, "marked text")

        // Grouping: file headings only for two or more files; tracks inside; whole file under its own heading.
        // With items from one file there is one section and no file heading.
        expect(LossNotice.sections(mixed).count == 1 && LossNotice.sections(mixed)[0].heading == nil, "one file, no heading")
        // Inside it, groups come in order: whole file first, then tracks by number.
        expect(LossNotice.sections(mixed)[0].groups.map(\.heading)
               == ["Whole file", "Audio track 1 · English · AAC stereo", "Audio track 2 · English · AAC stereo"],
               "groups: \(LossNotice.sections(mixed)[0].groups.map(\.heading))")
        // With two files, headings are used; a given heading text replaces the plain file name.
        let sections = LossNotice.sections(two, headings: ["a.mkv": "a.mkv → MP4"])
        // Two sections, the first with the supplied heading and the second with its file name.
        expect(sections.count == 2 && sections[0].heading == "a.mkv → MP4" && sections[1].heading == "b.mkv", "file headings")

        // Spoken order, the list label and the copied text.
        // The spoken form for VoiceOver reads track, severity, detail, value and effect in that order.
        expect(LossNotice.spoken(cosmetic) == "Audio track 2, English, AAC stereo. Cosmetic. name, v. Not kept.",
               "spoken: \(LossNotice.spoken(cosmetic))")
        // The list's accessibility label counts items, singular for one.
        expect(LossNotice.listLabel(mixed) == "Details that cannot be kept, 3 items"
               && LossNotice.listLabel([lost]) == "Details that cannot be kept, 1 item", "list label")
        // Build the copy-to-clipboard text for the list.
        let copy = LossNotice.copyText(title: "T", message: "M", items: mixed)
        // It starts with the title, message and summary, and each item line includes the group, the id, value, effect and severity in brackets.
        expect(copy.hasPrefix("T\nM\n1 cannot be recovered") && copy.contains("- Whole file — reel: v. Not kept. [Cannot be recovered]"),
               "copy text")
        // ids(...) lists each id once, in first-seen order.
        expect(LossNotice.ids([cosmetic, cosmetic, lost]) == ["name", "reel"], "ids once each")
        // A video-units loss can never be agreed to; a cosmetic one can.
        expect(!item("units", .unrecoverable, kind: "video-units").canBeAgreed && cosmetic.canBeAgreed, "never agreeable kinds")

        // The worker marks a loss it will never accept an agreement to; the app never offers to agree to it (#220 S1).
        // Decode a worker item that carries "approvable":false; try? turns a decoding error into nil, which the next line would catch.
        let refused = (try? JSONDecoder().decode(LossItem.self, from: Data(
            "{\"id\":\"video track 1: 2 parameter set(s) inside the video\",\"kind\":\"video-units\",\"approvable\":false}".utf8)))
        // It must decode, and must not be agreeable.
        expect(refused != nil && !refused!.canBeAgreed, "a refusal marked approvable false cannot be agreed")
        // Copy the cosmetic item...
        var refusedItem = cosmetic
        // ...and mark it not approvable.
        refusedItem.approvable = false
        // That flag alone must make it not agreeable.
        expect(!refusedItem.canBeAgreed, "approvable false alone is enough")
        // Add the refused item and a playback item to a job; only the agreeable one may be written.
        let kept = LossNotice.jobAdding([refusedItem, playback], to: ["--job", "{\"accept_metadata_loss\":[]}"])
        // Parse the job text back into a dictionary (as? gives nil if the shape is wrong).
        let keptJob = (try? JSONSerialization.jsonObject(with: Data((kept?[1] ?? "").utf8))) as? [String: Any]
        // Read the list of approved ids from it.
        let keptIds = keptJob?["accept_metadata_loss"] as? [String]
        // Only the playback item's id ("chroma") may be present.
        expect(keptIds == ["chroma"], "a refusal is never added to a job's approval")

        // Adding agreed details to a saved job: the ids once, the items once, everything else untouched.
        // A saved job as JSON: one id and an empty list already, plus an unrelated "aac" flag.
        let base = "{\"source\":\"/a.mkv\",\"accept_metadata_loss\":[\"name\"],\"accept_losses\":[],\"aac\":true}"
        // Add a cosmetic and a playback item to it.
        let changed = LossNotice.jobAdding([cosmetic, playback], to: ["--job", base])
        // Parse the changed job back.
        let job = (try? JSONSerialization.jsonObject(with: Data((changed?[1] ?? "").utf8))) as? [String: Any]
        // The argument list must keep its shape: "--job" then the JSON.
        expect(changed?.count == 2 && changed?[0] == "--job", "job arguments keep their shape")
        // The ids must be the old one plus the new one, each once.
        expect((job?["accept_metadata_loss"] as? [String]) == ["name", "chroma"], "ids added once: \(String(describing: job?["accept_metadata_loss"]))")
        // Two item objects must be added and unrelated keys (aac) left untouched.
        expect((job?["accept_losses"] as? [[String: Any]])?.count == 2 && (job?["aac"] as? Bool) == true, "items added, rest kept")
        // Arguments that are not a job (another option) are left alone, signalled by nil.
        expect(LossNotice.jobAdding([cosmetic], to: ["--auro-tracks", "x"]) == nil, "not a job")

        // b110 A6: the agreed details are read back from a job's arguments, for "N details were not kept".
        let keptJoin = LossNotice.jobAdding([cosmetic, playback], to: ["--join", "{\"sources\":[]}"]) ?? []
        expect(LossNotice.agreedItems(inArguments: keptJoin).count == 2, "a join's agreed details read back")
        expect(LossNotice.agreedItems(inArguments: ["--job", "{\"aac\":true}"]).isEmpty, "none agreed reads as empty")
        expect(LossNotice.agreedItems(inArguments: ["--auro-tracks", "x"]).isEmpty, "not a job reads as empty")
        expect(LossNotice.agreedItems(inArguments: ["--join", "not json"]).isEmpty, "bad JSON reads as empty")
        expect(LossNotice.keptLine(0) == "" && LossNotice.keptLine(1) == "1 detail was not kept"
               && LossNotice.keptLine(12) == "12 details were not kept", "the line's words")
        expect(LossNotice.waitingLine(0) == "" && LossNotice.waitingLine(1) == "1 detail will not be kept"
               && LossNotice.waitingLine(12) == "12 details will not be kept" && !LossNotice.waitingLine(3).contains("were not kept"), "a waiting job's words (#729)")

        // A join (D-313) keeps its agreed losses under its own keys, and the earlier ones stay.
        let joined = LossNotice.jobAdding([cosmetic, playback], to: ["--join", "{\"acceptedLosses\":[\"name\"],\"sources\":[]}"])
        let joinJob = (try? JSONSerialization.jsonObject(with: Data((joined?[1] ?? "").utf8))) as? [String: Any]
        expect(joined?.first == "--join", "a join keeps its shape")
        expect((joinJob?["acceptedLosses"] as? [String]) == ["name", "chroma"], "join ids added once")
        expect((joinJob?["acceptedLossItems"] as? [[String: Any]])?.count == 2, "join items added")
        expect((joinJob?["acceptDetailLoss"] as? Bool) == true && joinJob?["accept_metadata_loss"] == nil, "join keys only")

        // A disc save (D-469) uses the join's keys too, and keeps its own shape.
        let saved = LossNotice.jobAdding([cosmetic, playback], to: ["--save-disc", "{\"destination\":\"/x/a.mp4\",\"version\":\"title01\"}"])
        let savedJob = (try? JSONSerialization.jsonObject(with: Data((saved?[1] ?? "").utf8))) as? [String: Any]
        expect(saved?.first == "--save-disc", "a disc save keeps its shape")
        expect((savedJob?["acceptedLosses"] as? [String])?.contains("chroma") == true, "disc ids added")
        expect((savedJob?["acceptedLossItems"] as? [[String: Any]])?.count == 2 && (savedJob?["acceptDetailLoss"] as? Bool) == true
               && savedJob?["accept_metadata_loss"] == nil && (savedJob?["version"] as? String) == "title01", "disc save uses the join's keys only")

        // An older worker: plain names become items that are asked about and keep their names as ids.
        // An older worker gives only names; they become items keyed by name.
        let old = LossNotice.items(for: "MP4", lossItems: nil, detailLoss: ["MP4": ["video track 1: chroma location"]])
        // One item, with the name as its id, and not cosmetic (so the person is asked).
        expect(old.count == 1 && old[0].itemID == "video track 1: chroma location" && old[0].severity != .cosmetic,
               "older worker's names")
        // Names listed for another format (MP4 while asking about MOV) give nothing.
        expect(LossNotice.items(for: "MOV", lossItems: nil, detailLoss: ["MP4": ["x"]]).isEmpty, "no names for another format")
        // A newer worker that sends an empty list for a format means nothing is lost there.
        // A newer worker sending an empty item list for the format means "nothing lost", even if old names exist.
        expect(LossNotice.items(for: "MP4", lossItems: [:], detailLoss: ["MP4": ["x"]]).isEmpty, "items win over names")

        // A worker line that cannot be read does not become an empty list.
        // A stopped-job line that is not valid JSON must give nil, not an empty list.
        expect(LossNotice.parseUnagreed("MEEDYA_UNAGREED_LOSSES=not json") == nil, "unreadable stopped line")
        // A different line gives nil.
        expect(LossNotice.parseUnagreed("something else") == nil, "other line")
        // With the run's token, only a line that carries it is the worker's (R9).
        // A line carrying the run's token before the JSON.
        let tokenLine = "MEEDYA_UNAGREED_LOSSES=abc-123:[{\"id\":\"chapters\",\"kind\":\"chapters\"}]"
        // With the matching token it is read.
        expect(LossNotice.parseUnagreed(tokenLine, token: "abc-123") != nil, "tokened line is read")
        // With a different token it is refused (R9: another run's output).
        expect(LossNotice.parseUnagreed(tokenLine, token: "other") == nil, "another run's token is refused")
        // A line without the token is refused when a token is expected.
        expect(LossNotice.parseUnagreed("MEEDYA_UNAGREED_LOSSES=[]", token: "abc-123") == nil, "tokenless line refused")

        // Further rules from the later review, in a separate function.
        review22Rules(playback: playback, cosmetic: cosmetic)

        // Companions: the setting and its words.
        // In-memory settings for the speaker-layout fallback setting.
        let suite = MemorySettings()
        // The default fallback is "flac-and-alac-wide".
        expect(SpeakerFallback.setting(suite) == "flac-and-alac-wide", "default setting")
        // Store "skip".
        suite.set("skip", forKey: SpeakerFallback.key)
        // It must be read back.
        expect(SpeakerFallback.setting(suite) == "skip", "stored setting")
        // Store nonsense.
        suite.set("nonsense", forKey: SpeakerFallback.key)
        // It must fall back to the default.
        expect(SpeakerFallback.setting(suite) == "flac-and-alac-wide", "unknown setting is the default")
        // The setting's display title must read as the recommended option.
        expect(SpeakerFallback.title("flac-and-alac-wide") == "FLAC with the same speakers, and ALAC 7.1 wide (Recommended)",
               "setting wording")
        // Layout words: "7.1(wide)" reads "7.1 wide"; "5.1" stays.
        // Versions inside a Dolby TrueHD track (#812): what is stored, what is ticked and what is listed.
        expect(TrueHDVersions.list("fullest") == ["fullest"] && TrueHDVersions.list("ask") == ["fullest"]
               && TrueHDVersions.list("choose:7.1") == ["fullest"] && TrueHDVersions.list("choose:") == ["fullest"],
               "a missing, unanswered or damaged version choice is the fullest only")
        expect(TrueHDVersions.list("choose:stereo,fullest") == ["fullest", "stereo"], "the ticks are read in a fixed order")
        expect(TrueHDVersions.stored(TrueHDVersions.toggled(["stereo"], "stereo", on: false)) == "choose:stereo",
               "the last tick cannot be cleared")
        let full = CompanionAdd(codec: "alac", layout: "7.1(wide)", title: "t", encoder: "e", upToBytes: 10)
        let own = CompanionAdd(codec: "alac", layout: "stereo", title: "t", encoder: "e", upToBytes: 1, changes: nil, version: "stereo")
        let versioned = CompanionContainerPlans(
            alac: ["skip": [CompanionOutcome(track: 2, source: "TrueHD 7.1", adds: [full], skipped: [], truehd: true)]], flac: [],
            versions: ["alac": [CompanionOutcome(track: 2, source: "TrueHD 7.1", adds: [own],
                                                 skipped: [CompanionSkip(codec: "alac", reason: "Track 2 has no 5.1 version inside it.")],
                                                 truehd: true)]])
        func rows(_ versions: [String]) -> [CompanionOutcome] {
            CompanionRows.outcomes(versioned, wantALAC: true, wantFLAC: false, fallback: "skip", versions: versions) ?? []
        }
        expect(rows(["fullest"]).flatMap(\.adds).map(\.version) == [nil], "by default only the full copy")
        expect(rows(["fullest", "stereo"]).flatMap(\.adds).map(\.version) == [nil, "stereo"], "each ticked version is listed too")
        expect(rows(["stereo"]).flatMap(\.adds).map(\.version) == ["stereo"], "without the fullest only the version")
        expect(CompanionRows.addWords(own) == "ALAC stereo (own version)", "a stored version is named as the track's own")
        expect(CompanionRows.spaceNote(rows(["fullest", "stereo"])) == CompanionRows.spaceNote(
            [CompanionOutcome(track: 2, source: "", adds: [full, own], skipped: [])]), "the total counts every copy")
        expect(rows(["5.1"]).flatMap(CompanionRows.detailLines).contains { $0.contains("no 5.1 version inside it") },
               "a missing version is said")
        // DTS-HD Master Audio and Dolby Digital Plus (#812, D-648): saved settings read as before, a track as wide as a ticked
        // version keeps its full copy, and the exact Dolby Digital copy is listed only when 5.1 is ticked.
        expect(TrueHDVersions.list("choose:fullest,5.1") == ["fullest", "5.1"] && TrueHDVersions.title == "Copies of the versions inside Dolby and DTS tracks",
               "saved choices are read as before")
        let narrow = CompanionContainerPlans(
            alac: ["skip": [CompanionOutcome(track: 3, source: "DTS-HD MA 5.1", adds: [full], skipped: [], truehd: true, fullAs: "5.1")]],
            flac: [])
        expect(CompanionRows.outcomes(narrow, wantALAC: true, wantFLAC: false, fallback: "skip", versions: ["5.1"])?.flatMap(\.adds).count == 1,
               "a 5.1 track keeps its full copy when 5.1 is ticked")
        expect(CompanionRows.outcomes(narrow, wantALAC: true, wantFLAC: false, fallback: "skip", versions: ["stereo"])?.flatMap(\.adds).isEmpty == true,
               "and loses it when only stereo is ticked")
        let exact = CompanionAdd(codec: "ac3", layout: "5.1(side)", title: "t", encoder: "e", upToBytes: 7, changes: [], version: "5.1")
        let copyRow = CompanionOutcome(track: 4, source: "EAC3 7.1", adds: [exact], skipped: [], truehd: true)
        let plus = CompanionContainerPlans(alac: [:], flac: [], versions: ["copy": [], "copyAlone": [copyRow]])
        func copies(_ alac: Bool, _ versions: [String], allowed: Bool = true) -> [CompanionAdd] {
            CompanionRows.outcomes(plus, wantALAC: alac, wantFLAC: false, fallback: "skip", versions: versions, copies: allowed)?.flatMap(\.adds) ?? []
        }
        expect(copies(false, ["5.1"]).map(\.codec) == ["ac3"], "the copy needs no lossless switch")
        expect(copies(false, ["fullest"]).isEmpty, "no copy without the tick")
        expect(copies(true, ["5.1"]).isEmpty, "with a lossless copy on, the list that allows for it is used")
        expect(copies(false, ["5.1"], allowed: false).isEmpty, "a question about ALAC or FLAC alone leaves the copy out")
        expect(CompanionRows.addWords(exact) == "Dolby Digital 5.1 (own version)", "the copy is called Dolby Digital")
        expect(CompanionRows.rowLine([copyRow]) == "Added: track 4 → Dolby Digital 5.1 (own version)", "it is not called lossless")
        expect(CompanionRows.spaceNote([copyRow]) == "Together the copies add up to 1 MB.", "nor in the total")
        let older = CompanionContainerPlans(alac: ["skip": versioned.alac["skip"] ?? []], flac: [])
        expect((CompanionRows.outcomes(older, wantALAC: true, wantFLAC: false, fallback: "skip", versions: ["fullest", "stereo"]) ?? [])
            .flatMap(\.adds).count == 1, "an older worker without versions still lists the full copy")
        expect(CompanionRows.layoutWords("7.1(wide)") == "7.1 wide" && CompanionRows.layoutWords("5.1") == "5.1", "layout words")
        // Size words round to GB or MB with "up to".
        expect(CompanionRows.sizeWords(9_800_000_000) == "up to 9.8 GB" && CompanionRows.sizeWords(250_000_000) == "up to 250 MB",
               "size words")
    }

    // These checks came from the review of P1-C and P2-B.
    /// The fixes of the review of P1-C and P2-B (docs/plans/ux-design-217-219.md, #217, #219).
    /// Extra rules; inputs are a playback item and a cosmetic item made by rules().
    static func review22Rules(playback: LossItem, cosmetic: LossItem) {
        // The sentence about a format that keeps everything is said only for formats the worker named.
        // When no format keeps everything the sentence is not said (nil for nil and for empty).
        expect(LossNotice.joinSwitchLine(keepsAll: nil) == nil && LossNotice.joinSwitchLine(keepsAll: []) == nil,
               "no sentence when no format keeps everything")
        // One format that keeps everything gets the singular sentence with advice.
        expect(LossNotice.joinSwitchLine(keepsAll: ["MOV"]) == "MOV keeps all of them. To use it, cancel, choose MOV and join again.",
               "one format: \(LossNotice.joinSwitchLine(keepsAll: ["MOV"]) ?? "nil")")
        // Two formats get the plural "or" sentence.
        expect(LossNotice.joinSwitchLine(keepsAll: ["MP4", "MOV"])
               == "MP4 or MOV keep all of them. To use one, cancel, choose it and join again.", "two formats")
        // The remux line is "X keeps all of them."; an empty list gives nil.
        expect(LossNotice.keepsAllLine(["MOV"]) == "MOV keeps all of them." && LossNotice.keepsAllLine([]) == nil, "remux line")

        // Long values are cut for the row and kept whole by Copy List; reading-direction controls are never shown.
        // A 1200 character value.
        let long = String(repeating: "x", count: 1200)
        // A copy of the playback item...
        var bulky = playback
        // ...carrying that long value...
        bulky.value = long
        // ...and an empty text, so the text is rebuilt from the value.
        bulky.text = ""
        // The shown text is cut to the limit plus an ellipsis.
        expect(LossNotice.displayed(long).count == LossNotice.shownLimit + 1 && LossNotice.displayed(long).hasSuffix("…"), "cut at the limit")
        // Short text is untouched.
        expect(LossNotice.displayed("short") == "short", "short text is untouched")
        // Right-to-left override and direction isolates (invisible controls that can disguise text) are removed.
        expect(LossNotice.displayed("a\u{202E}b\u{2066}c\u{200F}") == "abc", "direction controls removed")
        // Copy List still includes the whole value.
        expect(LossNotice.copyText(title: "T", message: "M", items: [bulky]).contains(long), "Copy List keeps the whole value")
        // What is read aloud is cut as well.
        expect(!LossNotice.spoken(bulky).contains(long), "what is read aloud is cut too")

        // A detail that can never be agreed to is never sent, and never offers a way to go on.
        // A cosmetic item copy...
        var never = cosmetic
        // ...that is not approvable.
        never.approvable = false
        // Only agreeable items are sent.
        expect(LossNotice.agreeable([never, playback]).map(\.itemID) == ["chroma"], "only agreeable items are sent")
        // A refusal is never remembered.
        expect(!LossNotice.mayRemember([never], movesOriginal: false), "a refusal is never remembered")
        // Adding to a job skips the refusal.
        let sent = LossNotice.jobAdding([never, playback], to: ["--job", "{\"accept_losses\":[]}"])
        // Parse the job back.
        let sentJob = (try? JSONSerialization.jsonObject(with: Data((sent?[1] ?? "").utf8))) as? [String: Any]
        // Exactly one item was added.
        expect((sentJob?["accept_losses"] as? [[String: Any]])?.count == 1, "a refusal is not added to a job")

        // The stopped-job review says what Run Again does to the original, and where MKV helps.
        // The review message for a job that moves the original.
        let moved = LossNotice.reviewMessage(name: "a.mkv", format: "MP4", items: [playback], movesOriginal: true, replaces: false)
        // It must say the Trash would hold the only copy.
        expect(moved.contains(LossNotice.trashSentence(replaces: false)) && moved.contains("the Trash would hold the only copy of these details"),
               "review says the Trash would hold the only copy")
        // When the output replaces the original...
        let replaced = LossNotice.reviewMessage(name: "a.mp4", format: "MP4", items: [playback], movesOriginal: true, replaces: true)
        // ...the message says the old file goes to the Trash.
        expect(replaced.contains("replaces the original; the old file goes to the Trash"), "review says it replaces")
        // When the original stays...
        let kept = LossNotice.reviewMessage(name: "a.mkv", format: "MP4", items: [playback], movesOriginal: false, replaces: false)
        // ...there is no Trash sentence, and it says to add the file again.
        expect(!kept.contains("Trash") && kept.contains("add it again"), "no Trash sentence when the original stays")
        // When an item cannot be agreed to...
        let stuck = LossNotice.reviewMessage(name: "a.mkv", format: "MP4", items: [never], movesOriginal: true, replaces: false)
        // ...the message says so and suggests MKV, without the Trash sentence.
        expect(stuck.contains("cannot be agreed to") && stuck.contains("Choosing MKV") && !stuck.contains("Trash would hold"),
               "a review that cannot be agreed says to choose MKV")
        // If the format is already MKV...
        expect(!LossNotice.reviewMessage(name: "a.mkv", format: "MKV", items: [never], movesOriginal: false, replaces: false)
            // ...no MKV advice is given.
            .contains("Choosing MKV"), "no MKV advice when it is MKV already")

        // The queue's last line does not count a job stopped for review as finished.
        // With one job stopped for review out of three, two finished.
        expect(LossNotice.queueResult(count: 3, failures: 0, reviews: 1) == "Finished 2 jobs. 1 stopped for details to review.", "queue 3")
        // With one job and it stopped, none finished.
        expect(LossNotice.queueResult(count: 1, failures: 0, reviews: 1) == "No job finished. 1 stopped for details to review.", "queue 1")
        // With no reviews the line is plain.
        expect(LossNotice.queueResult(count: 2, failures: 0, reviews: 0) == "Finished 2 jobs.", "queue plain")
        // Failures and reviews are both reported.
        expect(LossNotice.queueResult(count: 3, failures: 1, reviews: 1) == "1 of 3 jobs failed. See the Run Log. 1 stopped for details to review.", "queue failed")

        // Files with the same name in different folders keep separate rows and say which folder.
        // Two items from files with the same name in different folders.
        var one = playback, two = playback
        // First: movie.mkv in Holiday.
        one.file = "movie.mkv"; one.path = "/a/Holiday/movie.mkv"
        // Second: movie.mkv in Work.
        two.file = "movie.mkv"; two.path = "/b/Work/movie.mkv"
        // Their ids must differ so the list keeps both rows.
        expect(one.id != two.id, "rows of same-named files have different ids")
        // The two paths.
        let paths = [one.path, two.path]
        // Headings for both, which must name the folder because the file names clash.
        let headings = [one.path: LossNotice.fileHeading(name: "movie.mkv", path: one.path, format: "MP4", among: paths),
                        two.path: LossNotice.fileHeading(name: "movie.mkv", path: two.path, format: "MP4", among: paths)]
        // They read "name (in folder) -> format".
        expect(headings[one.path] == "movie.mkv (in Holiday) → MP4" && headings[two.path] == "movie.mkv (in Work) → MP4",
               "headings name the folder: \(headings)")
        // Sections built from the two items and these headings.
        let split = LossNotice.sections([one, two], headings: headings)
        // Two sections, with those headings.
        expect(split.count == 2 && split.map(\.heading) == [headings[one.path], headings[two.path]], "two sections")
        // When names differ, no folder is added.
        expect(LossNotice.fileHeading(name: "a.mkv", path: "/a/a.mkv", format: "MP4", among: ["/a/a.mkv", "/b/c.mkv"]) == "a.mkv → MP4",
               "no folder when names differ")
        // When the immediate folder names also match, the longer folder path is used.
        expect(LossNotice.fileHeading(name: "m.mkv", path: "/a/x/m.mkv", format: "MP4", among: ["/a/x/m.mkv", "/b/x/m.mkv"])
               == "m.mkv (in /a/x) → MP4", "the whole folder when the folder names match too")
    }

    /// Mode "firstunagreed": prints how many stopped-job lines a worker output holds and the ids of the first.
    static func firstUnagreed(_ path: String) {
        // Read the file as lines, keeping empty ones.
        let lines = String(decoding: read(path), as: UTF8.self).split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        // Count the stopped-job lines.
        let all = lines.filter { $0.hasPrefix("MEEDYA_UNAGREED_LOSSES=") }
        // Ask the app for the list it would keep (the first).
        let first = LossNotice.firstUnagreed(in: lines)
        // Print both numbers as JSON for the Python test.
        show(["lines": all.count, "firstIds": (first ?? []).map(\.itemID)])
    }

    /// Mode "joinkeeps": prints what a join dialog adds about formats that keep everything.
    static func joinKeeps(_ path: String) {
        /// A tiny decodable shape for the one field of interest; an optional list.
        struct Check: Decodable { let keepsAll: [String]? }
        // Decode the check file.
        let check = try! JSONDecoder().decode(Check.self, from: read(path))
        // Print the list, whether the field was present at all, and the line.
        show(["keepsAll": check.keepsAll ?? [], "hasField": check.keepsAll != nil,
              "line": LossNotice.joinSwitchLine(keepsAll: check.keepsAll) ?? ""])
    }

    /// Mode "items": reads a worker inspection and prints what the app derives from it, as JSON.
    static func items(_ path: String, _ format: String) {
        // Decode the loss fields from the inspection file.
        let fields = try! JSONDecoder().decode(LossInspectionFields.self, from: read(path))
        // Items for the chosen format.
        let found = LossNotice.items(for: format, lossItems: fields.lossItems?.value, detailLoss: fields.detailLoss)
        // The worker must have sent an item list.
        expect(fields.lossItems?.value != nil, "the worker sent lossItems")
        // The items the app would build from the older plain names, to compare.
        let old = LossNotice.items(for: format, lossItems: nil, detailLoss: fields.detailLoss)
        // The rule the worker used for each line must match the app's rebuilt line.
        // The rule the worker used for the line must match the line the app would rebuild.
        for item in found { expect(LossNotice.textOf(item) == item.text, "text rebuilt: \(item.text) vs \(LossNotice.textOf(item))") }
        // Group the items for display.
        let sections = LossNotice.sections(found)
        // Encode and decode the items again (round trip) to see which ids survive.
        let round = (try? JSONSerialization.jsonObject(with: JSONEncoder().encode(found))) as? [[String: Any]] ?? []
        // Print everything for the Python test to compare with the worker's own data.
        show(["ids": found.map(\.itemID), "kinds": found.map(\.kind), "severities": found.map(\.severity.rawValue),
              "values": found.map(\.value), "labels": found.map(\.trackLabel), "summary": LossNotice.summary(found),
              "warning": LossNotice.fileWarning(format: format, items: found) ?? "",
              "spoken": found.first.map(LossNotice.spoken) ?? "", "groups": sections.flatMap { $0.groups.map(\.heading) },
              "legacyIds": old.map(\.itemID), "legacyAnyCosmetic": old.contains { $0.severity == .cosmetic },
              "roundTripIds": round.compactMap { $0["id"] as? String }, "cosmeticOnly": LossNotice.onlyCosmetic(found)])
    }

    /// Mode "join": reads a worker join check and prints the losses it carries.
    static func join(_ path: String) {
        /// The shape of the join check file, with a lenient list that tolerates bad entries.
        struct Check: Decodable {
            let losses: Lenient<[LossItem]>?
            let notices: [String]?
        }
        // Decode the check file.
        let check = try! JSONDecoder().decode(Check.self, from: read(path))
        // The list of losses, or nil when absent.
        let found = check.losses?.value
        // It must be present.
        expect(found != nil, "the join check carries losses")
        // Use an empty list if absent.
        let list = found ?? []
        // Group them.
        let sections = LossNotice.sections(list)
        // Print ids, files, severities, whether losses exist, headings, notices and how many would be sent.
        show(["ids": LossNotice.ids(list), "files": list.map(\.file), "severities": list.map(\.severity.rawValue),
              "hasLosses": found != nil, "fileHeadings": sections.compactMap(\.heading), "notices": check.notices ?? [],
              "sent": LossNotice.jsonObjects(list).count])
    }

    /// Mode "unagreed": reads the stopped-job line from a worker log and prints what it contained.
    static func unagreed(_ path: String) {
        // Read the log as text.
        let text = String(decoding: read(path), as: UTF8.self)
        // Find the first line that starts with the marker.
        let line = text.split(separator: "\n").map(String.init).first { $0.hasPrefix("MEEDYA_UNAGREED_LOSSES=") }
        // Parse it (nil when unreadable).
        let found = line.flatMap { LossNotice.parseUnagreed($0) }
        // It must be read.
        expect(found != nil, "the stopped-job line is read")
        // Print ids, kinds and whether all can be agreed to.
        show(["ids": (found ?? []).map(\.itemID), "kinds": (found ?? []).map(\.kind),
              "agreeable": (found ?? []).allSatisfy(\.canBeAgreed)])
    }

    /// Mode "echo": reads items and writes them back as the app sends them to a job.
    static func echo(_ path: String) {
        // Decode the items; an empty list on failure.
        let found = (try? JSONDecoder().decode([LossItem].self, from: read(path))) ?? []
        // There must be some.
        expect(!found.isEmpty, "items were read")
        // Encode them again.
        let sent = (try? JSONEncoder().encode(found)) ?? Data()
        // Print the JSON text.
        print(String(decoding: sent, as: UTF8.self))
    }

    /// Mode "companions": the file row line and Edit Options lines from the worker's companion-track plan. Arguments: inspection file, format, whether ALAC and FLAC are wanted (1 or 0), and the speaker fallback.
    static func companions(_ arguments: [String]) {
        // Decode the companion fields from the inspection file.
        let fields = try! JSONDecoder().decode(CompanionInspectionFields.self, from: read(arguments[0]))
        // The plan for the chosen format.
        let plans = fields.companionPlans?.value?[arguments[1]]
        // A plan must exist for it.
        expect(plans != nil, "the worker sent a plan for \(arguments[1])")
        // Work out the outcomes with the wanted codecs and the fallback.
        let outcomes = CompanionRows.outcomes(plans, wantALAC: arguments[2] == "1", wantFLAC: arguments[3] == "1",
                                              fallback: arguments[4])
        // Print the row line, detail lines, space note, track numbers and added codecs as JSON.
        show(["row": CompanionRows.rowLine(outcomes) ?? "", "lines": (outcomes ?? []).flatMap(CompanionRows.detailLines),
              "space": CompanionRows.spaceNote(outcomes) ?? "", "tracks": (outcomes ?? []).map(\.track),
              "addCodecs": (outcomes ?? []).map { $0.adds.map(\.codec) }])
    }
}
