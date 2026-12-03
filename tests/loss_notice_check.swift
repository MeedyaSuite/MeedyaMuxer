// Checks the pure rules of the loss notice and the companion wording, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/LossNotice.swift and src/CompanionPlans.swift by tests/test_loss_notice_p1c.py. The dialogs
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

import Foundation

@main
struct LossNoticeCheck {
    static var failures = 0

    static func expect(_ ok: Bool, _ what: String) {
        if !ok {
            failures += 1
            print("FAIL: \(what)")
        }
    }

    static func show(_ object: Any) {
        let data = try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        print(String(decoding: data, as: UTF8.self))
    }

    static func read(_ path: String) -> Data { try! Data(contentsOf: URL(fileURLWithPath: path)) }

    static func item(_ id: String, _ level: LossSeverity, file: String = "", track: Int? = nil,
                     kind: String = "title") -> LossItem {
        LossItem(itemID: id, file: file, scope: track == nil ? "file" : "track", track: track,
                 trackLabel: track.map { "Audio track \($0) · English · AAC stereo" } ?? "Whole file", kind: kind,
                 detail: id, value: "v", effect: "Not kept.", severity: level)
    }

    static func main() {
        let arguments = CommandLine.arguments
        switch arguments.count > 1 ? arguments[1] : "" {
        case "rules": rules()
        case "items": items(arguments[2], arguments[3])
        case "join": join(arguments[2])
        case "unagreed": unagreed(arguments[2])
        case "firstunagreed": firstUnagreed(arguments[2])
        case "joinkeeps": joinKeeps(arguments[2])
        case "echo": echo(arguments[2])
        case "companions": companions(Array(arguments.dropFirst(2)))
        default:
            print("FAIL: unknown mode")
            failures += 1
        }
        print(failures == 0 ? "PASSED" : "FAILED")
        exit(failures == 0 ? 0 : 1)
    }

    static func rules() {
        let cosmetic = item("name", .cosmetic, track: 2)
        let playback = item("chroma", .playback, track: 1, kind: "chroma-location")
        let lost = item("reel", .unrecoverable, kind: "reel-name")
        let mixed = [cosmetic, playback, lost]

        // Severity order: cannot be recovered, then playback, then cosmetic; by file and track inside a level.
        expect(LossNotice.sorted(mixed).map(\.itemID) == ["reel", "chroma", "name"], "severity order")
        let two = [item("b2", .cosmetic, file: "b.mkv", track: 2), item("a3", .cosmetic, file: "a.mkv", track: 3),
                   item("a1", .cosmetic, file: "a.mkv", track: 1)]
        expect(LossNotice.sorted(two).map(\.itemID) == ["a1", "a3", "b2"], "file then track inside a level")

        // The summary line, and the wording of the file row.
        expect(LossNotice.summary(mixed) == "1 cannot be recovered · 1 affects playback or quality · 1 cosmetic",
               "summary of three levels: \(LossNotice.summary(mixed))")
        expect(LossNotice.summary([cosmetic, cosmetic]) == "2 cosmetic", "summary of one level")
        expect(LossNotice.summary([]) == "", "summary of nothing")
        expect(LossNotice.fileWarning(format: "MP4", items: [playback])
               == "MP4 cannot keep 1 detail (affects playback or quality).", "file warning of one detail")
        expect(LossNotice.fileWarning(format: "MP4", items: mixed)
               == "MP4 cannot keep 3 details (most serious: cannot be recovered).", "file warning of mixed levels")
        expect(LossNotice.fileWarning(format: "MP4", items: []) == nil, "no warning without details")
        expect(LossNotice.agreedLine(1) == "Agreed: 1 detail not kept" && LossNotice.agreedLine(3) == "Agreed: 3 details not kept",
               "pending job summary")

        // The remembered choice: cosmetic only, and never when the job moves or replaces the original.
        expect(LossNotice.onlyCosmetic([cosmetic]) && !LossNotice.onlyCosmetic(mixed) && !LossNotice.onlyCosmetic([]),
               "only cosmetic")
        expect(LossNotice.agreedBySetting([cosmetic], choice: "continue", movesOriginal: false), "setting agrees cosmetic")
        expect(!LossNotice.agreedBySetting([cosmetic], choice: "ask", movesOriginal: false), "ask means ask")
        expect(!LossNotice.agreedBySetting([cosmetic], choice: "continue", movesOriginal: true),
               "never when the original is moved or replaced")
        expect(!LossNotice.agreedBySetting([cosmetic, playback], choice: "continue", movesOriginal: false),
               "never for a playback detail")
        expect(!LossNotice.agreedBySetting([cosmetic, lost], choice: "continue", movesOriginal: false),
               "never for a detail that cannot be recovered")
        expect(!LossNotice.mayRemember([playback], movesOriginal: false) && LossNotice.mayRemember([cosmetic], movesOriginal: false)
               && !LossNotice.mayRemember([cosmetic], movesOriginal: true), "checkbox rule")
        // An unknown severity from a newer worker is never cosmetic.
        expect(LossSeverity(worker: "something-new") == .playback, "unknown severity is asked about")
        let defaults = UserDefaults(suiteName: "loss-notice-check-\(getpid())")!
        expect(LossNotice.cosmeticChoice(defaults) == "ask", "default is ask")
        defaults.set("continue", forKey: LossNotice.choiceKey)
        expect(LossNotice.cosmeticChoice(defaults) == "continue", "stored continue")
        defaults.set("garbage", forKey: LossNotice.choiceKey)
        expect(LossNotice.cosmeticChoice(defaults) == "ask", "unknown value is ask")
        defaults.removePersistentDomain(forName: "loss-notice-check-\(getpid())")
        let marked = LossNotice.markedAsAgreedBySetting([cosmetic])[0]
        expect(marked.text.hasSuffix("(agreed by your setting)") && marked.itemID == cosmetic.itemID, "marked text")

        // Grouping: file headings only for two or more files; tracks inside; whole file under its own heading.
        expect(LossNotice.sections(mixed).count == 1 && LossNotice.sections(mixed)[0].heading == nil, "one file, no heading")
        expect(LossNotice.sections(mixed)[0].groups.map(\.heading)
               == ["Whole file", "Audio track 1 · English · AAC stereo", "Audio track 2 · English · AAC stereo"],
               "groups: \(LossNotice.sections(mixed)[0].groups.map(\.heading))")
        let sections = LossNotice.sections(two, headings: ["a.mkv": "a.mkv → MP4"])
        expect(sections.count == 2 && sections[0].heading == "a.mkv → MP4" && sections[1].heading == "b.mkv", "file headings")

        // Spoken order, the list label and the copied text.
        expect(LossNotice.spoken(cosmetic) == "Audio track 2, English, AAC stereo. Cosmetic. name, v. Not kept.",
               "spoken: \(LossNotice.spoken(cosmetic))")
        expect(LossNotice.listLabel(mixed) == "Details that cannot be kept, 3 items"
               && LossNotice.listLabel([lost]) == "Details that cannot be kept, 1 item", "list label")
        let copy = LossNotice.copyText(title: "T", message: "M", items: mixed)
        expect(copy.hasPrefix("T\nM\n1 cannot be recovered") && copy.contains("- Whole file — reel: v. Not kept. [Cannot be recovered]"),
               "copy text")
        expect(LossNotice.ids([cosmetic, cosmetic, lost]) == ["name", "reel"], "ids once each")
        expect(!item("units", .unrecoverable, kind: "video-units").canBeAgreed && cosmetic.canBeAgreed, "never agreeable kinds")

        // The worker marks a loss it will never accept an agreement to; the app never offers to agree to it (#220 S1).
        let refused = (try? JSONDecoder().decode(LossItem.self, from: Data(
            "{\"id\":\"video track 1: 2 parameter set(s) inside the video\",\"kind\":\"video-units\",\"approvable\":false}".utf8)))
        expect(refused != nil && !refused!.canBeAgreed, "a refusal marked approvable false cannot be agreed")
        var refusedItem = cosmetic
        refusedItem.approvable = false
        expect(!refusedItem.canBeAgreed, "approvable false alone is enough")
        let kept = LossNotice.jobAdding([refusedItem, playback], to: ["--job", "{\"accept_metadata_loss\":[]}"])
        let keptJob = (try? JSONSerialization.jsonObject(with: Data((kept?[1] ?? "").utf8))) as? [String: Any]
        let keptIds = keptJob?["accept_metadata_loss"] as? [String]
        expect(keptIds == ["chroma"], "a refusal is never added to a job's approval")

        // Adding agreed details to a saved job: the ids once, the items once, everything else untouched.
        let base = "{\"source\":\"/a.mkv\",\"accept_metadata_loss\":[\"name\"],\"accept_losses\":[],\"aac\":true}"
        let changed = LossNotice.jobAdding([cosmetic, playback], to: ["--job", base])
        let job = (try? JSONSerialization.jsonObject(with: Data((changed?[1] ?? "").utf8))) as? [String: Any]
        expect(changed?.count == 2 && changed?[0] == "--job", "job arguments keep their shape")
        expect((job?["accept_metadata_loss"] as? [String]) == ["name", "chroma"], "ids added once: \(String(describing: job?["accept_metadata_loss"]))")
        expect((job?["accept_losses"] as? [[String: Any]])?.count == 2 && (job?["aac"] as? Bool) == true, "items added, rest kept")
        expect(LossNotice.jobAdding([cosmetic], to: ["--auro-tracks", "x"]) == nil, "not a job")

        // An older worker: plain names become items that are asked about and keep their names as ids.
        let old = LossNotice.items(for: "MP4", lossItems: nil, detailLoss: ["MP4": ["video track 1: chroma location"]])
        expect(old.count == 1 && old[0].itemID == "video track 1: chroma location" && old[0].severity != .cosmetic,
               "older worker's names")
        expect(LossNotice.items(for: "MOV", lossItems: nil, detailLoss: ["MP4": ["x"]]).isEmpty, "no names for another format")
        // A newer worker that sends an empty list for a format means nothing is lost there.
        expect(LossNotice.items(for: "MP4", lossItems: [:], detailLoss: ["MP4": ["x"]]).isEmpty, "items win over names")

        // A worker line that cannot be read does not become an empty list.
        expect(LossNotice.parseUnagreed("MEEDYA_UNAGREED_LOSSES=not json") == nil, "unreadable stopped line")
        expect(LossNotice.parseUnagreed("something else") == nil, "other line")
        // With the run's token, only a line that carries it is the worker's (R9).
        let tokenLine = "MEEDYA_UNAGREED_LOSSES=abc-123:[{\"id\":\"chapters\",\"kind\":\"chapters\"}]"
        expect(LossNotice.parseUnagreed(tokenLine, token: "abc-123") != nil, "tokened line is read")
        expect(LossNotice.parseUnagreed(tokenLine, token: "other") == nil, "another run's token is refused")
        expect(LossNotice.parseUnagreed("MEEDYA_UNAGREED_LOSSES=[]", token: "abc-123") == nil, "tokenless line refused")

        review22Rules(playback: playback, cosmetic: cosmetic)

        // Companions: the setting and its words.
        let suite = UserDefaults(suiteName: "companion-check-\(getpid())")!
        expect(SpeakerFallback.setting(suite) == "flac-and-alac-wide", "default setting")
        suite.set("skip", forKey: SpeakerFallback.key)
        expect(SpeakerFallback.setting(suite) == "skip", "stored setting")
        suite.set("nonsense", forKey: SpeakerFallback.key)
        expect(SpeakerFallback.setting(suite) == "flac-and-alac-wide", "unknown setting is the default")
        suite.removePersistentDomain(forName: "companion-check-\(getpid())")
        expect(SpeakerFallback.title("flac-and-alac-wide") == "FLAC with the same speakers, and ALAC 7.1 wide (Recommended)",
               "setting wording")
        expect(CompanionRows.layoutWords("7.1(wide)") == "7.1 wide" && CompanionRows.layoutWords("5.1") == "5.1", "layout words")
        expect(CompanionRows.sizeWords(9_800_000_000) == "up to 9.8 GB" && CompanionRows.sizeWords(250_000_000) == "up to 250 MB",
               "size words")
    }

    /// The fixes of the review of P1-C and P2-B (docs/plans/ux-design-217-219.md, #217, #219).
    static func review22Rules(playback: LossItem, cosmetic: LossItem) {
        // The sentence about a format that keeps everything is said only for formats the worker named.
        expect(LossNotice.joinSwitchLine(keepsAll: nil) == nil && LossNotice.joinSwitchLine(keepsAll: []) == nil,
               "no sentence when no format keeps everything")
        expect(LossNotice.joinSwitchLine(keepsAll: ["MOV"]) == "MOV keeps all of them. To use it, cancel, choose MOV and join again.",
               "one format: \(LossNotice.joinSwitchLine(keepsAll: ["MOV"]) ?? "nil")")
        expect(LossNotice.joinSwitchLine(keepsAll: ["MP4", "MOV"])
               == "MP4 or MOV keep all of them. To use one, cancel, choose it and join again.", "two formats")
        expect(LossNotice.keepsAllLine(["MOV"]) == "MOV keeps all of them." && LossNotice.keepsAllLine([]) == nil, "remux line")

        // Long values are cut for the row and kept whole by Copy List; reading-direction controls are never shown.
        let long = String(repeating: "x", count: 1200)
        var bulky = playback
        bulky.value = long
        bulky.text = ""
        expect(LossNotice.displayed(long).count == LossNotice.shownLimit + 1 && LossNotice.displayed(long).hasSuffix("…"), "cut at the limit")
        expect(LossNotice.displayed("short") == "short", "short text is untouched")
        expect(LossNotice.displayed("a\u{202E}b\u{2066}c\u{200F}") == "abc", "direction controls removed")
        expect(LossNotice.copyText(title: "T", message: "M", items: [bulky]).contains(long), "Copy List keeps the whole value")
        expect(!LossNotice.spoken(bulky).contains(long), "what is read aloud is cut too")

        // A detail that can never be agreed to is never sent, and never offers a way to go on.
        var never = cosmetic
        never.approvable = false
        expect(LossNotice.agreeable([never, playback]).map(\.itemID) == ["chroma"], "only agreeable items are sent")
        expect(!LossNotice.mayRemember([never], movesOriginal: false), "a refusal is never remembered")
        let sent = LossNotice.jobAdding([never, playback], to: ["--job", "{\"accept_losses\":[]}"])
        let sentJob = (try? JSONSerialization.jsonObject(with: Data((sent?[1] ?? "").utf8))) as? [String: Any]
        expect((sentJob?["accept_losses"] as? [[String: Any]])?.count == 1, "a refusal is not added to a job")

        // The stopped-job review says what Run Again does to the original, and where MKV helps.
        let moved = LossNotice.reviewMessage(name: "a.mkv", format: "MP4", items: [playback], movesOriginal: true, replaces: false)
        expect(moved.contains(LossNotice.trashSentence(replaces: false)) && moved.contains("the Trash would hold the only copy of these details"),
               "review says the Trash would hold the only copy")
        let replaced = LossNotice.reviewMessage(name: "a.mp4", format: "MP4", items: [playback], movesOriginal: true, replaces: true)
        expect(replaced.contains("replaces the original; the old file goes to the Trash"), "review says it replaces")
        let kept = LossNotice.reviewMessage(name: "a.mkv", format: "MP4", items: [playback], movesOriginal: false, replaces: false)
        expect(!kept.contains("Trash") && kept.contains("add it again"), "no Trash sentence when the original stays")
        let stuck = LossNotice.reviewMessage(name: "a.mkv", format: "MP4", items: [never], movesOriginal: true, replaces: false)
        expect(stuck.contains("cannot be agreed to") && stuck.contains("Choosing MKV") && !stuck.contains("Trash would hold"),
               "a review that cannot be agreed says to choose MKV")
        expect(!LossNotice.reviewMessage(name: "a.mkv", format: "MKV", items: [never], movesOriginal: false, replaces: false)
            .contains("Choosing MKV"), "no MKV advice when it is MKV already")

        // The queue's last line does not count a job stopped for review as finished.
        expect(LossNotice.queueResult(count: 3, failures: 0, reviews: 1) == "Finished 2 job(s). 1 stopped for details to review.", "queue 3")
        expect(LossNotice.queueResult(count: 1, failures: 0, reviews: 1) == "No job finished. 1 stopped for details to review.", "queue 1")
        expect(LossNotice.queueResult(count: 2, failures: 0, reviews: 0) == "Finished 2 job(s).", "queue plain")
        expect(LossNotice.queueResult(count: 3, failures: 1, reviews: 1) == "1 of 3 jobs failed. See the log. 1 stopped for details to review.", "queue failed")

        // Files with the same name in different folders keep separate rows and say which folder.
        var one = playback, two = playback
        one.file = "movie.mkv"; one.path = "/a/Holiday/movie.mkv"
        two.file = "movie.mkv"; two.path = "/b/Work/movie.mkv"
        expect(one.id != two.id, "rows of same-named files have different ids")
        let paths = [one.path, two.path]
        let headings = [one.path: LossNotice.fileHeading(name: "movie.mkv", path: one.path, format: "MP4", among: paths),
                        two.path: LossNotice.fileHeading(name: "movie.mkv", path: two.path, format: "MP4", among: paths)]
        expect(headings[one.path] == "movie.mkv (in Holiday) → MP4" && headings[two.path] == "movie.mkv (in Work) → MP4",
               "headings name the folder: \(headings)")
        let split = LossNotice.sections([one, two], headings: headings)
        expect(split.count == 2 && split.map(\.heading) == [headings[one.path], headings[two.path]], "two sections")
        expect(LossNotice.fileHeading(name: "a.mkv", path: "/a/a.mkv", format: "MP4", among: ["/a/a.mkv", "/b/c.mkv"]) == "a.mkv → MP4",
               "no folder when names differ")
        expect(LossNotice.fileHeading(name: "m.mkv", path: "/a/x/m.mkv", format: "MP4", among: ["/a/x/m.mkv", "/b/x/m.mkv"])
               == "m.mkv (in /a/x) → MP4", "the whole folder when the folder names match too")
    }

    static func firstUnagreed(_ path: String) {
        let lines = String(decoding: read(path), as: UTF8.self).split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        let all = lines.filter { $0.hasPrefix("MEEDYA_UNAGREED_LOSSES=") }
        let first = LossNotice.firstUnagreed(in: lines)
        show(["lines": all.count, "firstIds": (first ?? []).map(\.itemID)])
    }

    static func joinKeeps(_ path: String) {
        struct Check: Decodable { let keepsAll: [String]? }
        let check = try! JSONDecoder().decode(Check.self, from: read(path))
        show(["keepsAll": check.keepsAll ?? [], "hasField": check.keepsAll != nil,
              "line": LossNotice.joinSwitchLine(keepsAll: check.keepsAll) ?? ""])
    }

    static func items(_ path: String, _ format: String) {
        let fields = try! JSONDecoder().decode(LossInspectionFields.self, from: read(path))
        let found = LossNotice.items(for: format, lossItems: fields.lossItems?.value, detailLoss: fields.detailLoss)
        expect(fields.lossItems?.value != nil, "the worker sent lossItems")
        let old = LossNotice.items(for: format, lossItems: nil, detailLoss: fields.detailLoss)
        // The rule the worker used for the line must match the line the app would rebuild.
        for item in found { expect(LossNotice.textOf(item) == item.text, "text rebuilt: \(item.text) vs \(LossNotice.textOf(item))") }
        let sections = LossNotice.sections(found)
        let round = (try? JSONSerialization.jsonObject(with: JSONEncoder().encode(found))) as? [[String: Any]] ?? []
        show(["ids": found.map(\.itemID), "kinds": found.map(\.kind), "severities": found.map(\.severity.rawValue),
              "values": found.map(\.value), "labels": found.map(\.trackLabel), "summary": LossNotice.summary(found),
              "warning": LossNotice.fileWarning(format: format, items: found) ?? "",
              "spoken": found.first.map(LossNotice.spoken) ?? "", "groups": sections.flatMap { $0.groups.map(\.heading) },
              "legacyIds": old.map(\.itemID), "legacyAnyCosmetic": old.contains { $0.severity == .cosmetic },
              "roundTripIds": round.compactMap { $0["id"] as? String }, "cosmeticOnly": LossNotice.onlyCosmetic(found)])
    }

    static func join(_ path: String) {
        struct Check: Decodable {
            let losses: Lenient<[LossItem]>?
            let notices: [String]?
        }
        let check = try! JSONDecoder().decode(Check.self, from: read(path))
        let found = check.losses?.value
        expect(found != nil, "the join check carries losses")
        let list = found ?? []
        let sections = LossNotice.sections(list)
        show(["ids": LossNotice.ids(list), "files": list.map(\.file), "severities": list.map(\.severity.rawValue),
              "hasLosses": found != nil, "fileHeadings": sections.compactMap(\.heading), "notices": check.notices ?? [],
              "sent": LossNotice.jsonObjects(list).count])
    }

    static func unagreed(_ path: String) {
        let text = String(decoding: read(path), as: UTF8.self)
        let line = text.split(separator: "\n").map(String.init).first { $0.hasPrefix("MEEDYA_UNAGREED_LOSSES=") }
        let found = line.flatMap { LossNotice.parseUnagreed($0) }
        expect(found != nil, "the stopped-job line is read")
        show(["ids": (found ?? []).map(\.itemID), "kinds": (found ?? []).map(\.kind),
              "agreeable": (found ?? []).allSatisfy(\.canBeAgreed)])
    }

    static func echo(_ path: String) {
        let found = (try? JSONDecoder().decode([LossItem].self, from: read(path))) ?? []
        expect(!found.isEmpty, "items were read")
        let sent = (try? JSONEncoder().encode(found)) ?? Data()
        print(String(decoding: sent, as: UTF8.self))
    }

    static func companions(_ arguments: [String]) {
        let fields = try! JSONDecoder().decode(CompanionInspectionFields.self, from: read(arguments[0]))
        let plans = fields.companionPlans?.value?[arguments[1]]
        expect(plans != nil, "the worker sent a plan for \(arguments[1])")
        let outcomes = CompanionRows.outcomes(plans, wantALAC: arguments[2] == "1", wantFLAC: arguments[3] == "1",
                                              fallback: arguments[4])
        show(["row": CompanionRows.rowLine(outcomes) ?? "", "lines": (outcomes ?? []).flatMap(CompanionRows.detailLines),
              "space": CompanionRows.spaceNote(outcomes) ?? "", "tracks": (outcomes ?? []).map(\.track),
              "addCodecs": (outcomes ?? []).map { $0.adds.map(\.codec) }])
    }
}
