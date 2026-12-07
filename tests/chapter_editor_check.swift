// Checks the chapter editor's data model against what the worker really prints, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/ChapterModel.swift and src/LossNotice.swift by tests/test_chapter_editor_contract.py. Nothing is
// launched and nothing is played.
//
//   rules                     fixed checks of times, adding, removing, copying, sorting and the nesting limit
//   echo REPLY.json           the document of a --read-chapters reply, read and written back, as JSON on standard output
//   summary REPLY.json        what the app reads from a --read-chapters reply
//   edit REPLY.json OUTPUT    a --check-chapters job made from the reply after the changes the editor would make
//   checked CHECK.json        what the app reads from a --check-chapters reply
//   savejob CHECK.json SOURCE REVISIONFROM.json   the --save-chapters job the editor sends after the checks
//   times CASES.json          the shared chapter time cases (tests/chapter_time_cases.json): what the editor shows, what is saved (#390)
//   editionrules              fixed checks of the Generate Edition rule tree, its preset and the ordered set's clock (#392)
//   presets FILE.json         the built-in preset as the app writes it, and the worker's presets read and written back
//   filterjob DOC.json        the --generate-edition job the sheet sends for the Songs preset on a document, as JSON
//   filterreply REPLY.json    what the app reads from a --generate-edition reply: the preview written back, and the set

import Foundation

@main
struct ChapterEditorCheck {
    static var failures = 0

    static func expect(_ ok: Bool, _ what: String) {
        if !ok {
            failures += 1
            print("FAIL: \(what)")
        }
    }

    static func read(_ path: String) -> Data { try! Data(contentsOf: URL(fileURLWithPath: path)) }

    static func show(_ value: Encodable) {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        print(String(decoding: try! encoder.encode(AnyEncodable(value)), as: UTF8.self))
    }

    struct AnyEncodable: Encodable {
        let value: Encodable
        init(_ value: Encodable) { self.value = value }
        func encode(to encoder: Encoder) throws { try value.encode(to: encoder) }
    }

    static func main() {
        let arguments = CommandLine.arguments
        switch arguments.count > 1 ? arguments[1] : "" {
        case "rules": rules()
        case "echo": echo(arguments[2])
        case "summary": summary(arguments[2])
        case "edit": edit(arguments[2], arguments[3])
        case "checked": checked(arguments[2])
        case "savejob": savejob(arguments[2], arguments[3], arguments[4])
        case "languages": languages(arguments[2])
        case "pictures": pictures()
        case "times": times(arguments[2])
        case "editionrules": editionRules()
        case "presets": presets(arguments[2])
        case "filterjob": filterJob(arguments[2])
        case "filterreply": filterReply(arguments[2])
        default:
            print("FAIL: unknown mode")
            failures += 1
        }
        print(failures == 0 ? "PASSED" : "FAILED")
        exit(failures == 0 ? 0 : 1)
    }

    static func echo(_ path: String) {
        let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: read(path))
        show(reply.document)
    }

    static func summary(_ path: String) {
        let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: read(path))
        let object: [String: Any] = [
            "editions": reply.document.editions.count, "chapters": reply.document.chapterCount,
            "format": reply.info.format, "hasVideo": reply.info.hasVideo, "revision": reply.info.revision,
            "duration": reply.info.duration as Any? ?? NSNull(), "readOnly": reply.info.readOnly,
            "problems": reply.problems.map(\.code), "losses": reply.losses.map(\.kind),
            "readOnlySets": reply.document.editions.filter(\.readOnly).count]
        print(String(decoding: try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]), as: UTF8.self))
    }

    /// What the editor does to a list: renames the first chapter, adds a chapter at 3.25 s (given as milliseconds), adds a
    /// chapter at picture 2, adds a sub-chapter, and adds a new set.
    static func edit(_ path: String, _ output: String) {
        let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: read(path))
        var document = reply.document
        guard let number = document.editions.firstIndex(where: { !$0.readOnly }) else {
            print("FAIL: no editable set")
            failures += 1
            return
        }
        let first = ChapterPath(edition: number, chapter: [0])
        document.update(first) { $0.names[0].name = "Renamed in the app" }
        let one = document.makeChapter(start: .milliseconds(3250), name: "Added at 3.25 s")
        document.insert(one, into: ChapterPath(edition: number), at: 99)
        let two = document.makeChapter(start: .frame(2), name: "Added at picture 3")
        document.insert(two, into: ChapterPath(edition: number), at: 99)
        let parentStart = document.chapter(at: first)?.start.knownNanoseconds ?? 0
        let sub = document.makeChapter(start: .nanoseconds(parentStart + 100_000_000), name: "Sub-chapter from the app")
        document.update(first) { $0.end = $0.end ?? .nanoseconds(parentStart + 900_000_000) }
        document.insert(sub, into: first, at: 0)
        let made = document.addEdition(at: document.editions.count)
        document.insert(document.makeChapter(start: .nanoseconds(0), name: "In the new set"), into: made, at: 0)
        let job = ChapterCheckJob(source: "", document: document, output: output, checkFrames: false)
        show(job)
    }

    static func checked(_ path: String) {
        let reply = try! JSONDecoder().decode(ChapterCheckReply.self, from: read(path))
        let times = reply.document.allPaths.compactMap { reply.document.chapter(at: $0)?.start.knownNanoseconds }
        let object: [String: Any] = ["hasErrors": reply.hasErrors, "problems": reply.problems.map(\.code),
                                     "times": times, "losses": reply.losses.map(\.kind), "chapters": reply.document.chapterCount]
        print(String(decoding: try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]), as: UTF8.self))
    }

    static func savejob(_ checkPath: String, _ source: String, _ readPath: String) {
        let reply = try! JSONDecoder().decode(ChapterCheckReply.self, from: read(checkPath))
        let before = try! JSONDecoder().decode(ChapterReadReply.self, from: read(readPath))
        show(ChapterSaveJob(source: source, document: reply.document, revision: before.info.revision, replaceOriginal: true))
    }

    // MARK: Fixed rules

    /// The picker's rules against the lists the worker really prints (`--language-tags`).
    static func languages(_ path: String) {
        let lists = try! JSONDecoder().decode(LanguageTagLists.self, from: read(path))
        expect(lists.languages.count > 7000 && lists.scripts.count > 100 && lists.regions.count > 200, "the lists are decoded")
        typealias C = LanguageTagComposer
        expect(C.compose(language: "EN", region: "za") == "en-ZA", "language and region")
        expect(C.compose(language: "zh", script: "hANT", region: "tw") == "zh-Hant-TW", "language, script and region")
        expect(C.compose(language: "es", region: "419") == "es-419", "a number region")
        expect(C.compose(language: "de", region: "ch", variant: "1996") == "de-CH-1996", "a variant")
        expect(C.compose(language: "sr", script: "Latn") == "sr-Latn", "language and script")
        let zh = C.split("zh-Hant-TW")
        expect(zh.language == "zh" && zh.script == "Hant" && zh.region == "TW" && zh.variant == "" && zh.rest.isEmpty, "split script and region")
        let de = C.split("de-CH-1996")
        expect(de.region == "CH" && de.variant == "1996", "split region and variant")
        let es = C.split("es-419")
        expect(es.region == "419" && es.script == "", "split a number region")
        expect(!C.fitsTheMenus("en-u-ca-gregory") && !C.fitsTheMenus("x-private") && C.fitsTheMenus("en-ZA"), "which tags the menus can show")
        let english = C.search(lists, "english")
        expect(english.first?.subtag == "en", "searching by name finds English first")
        expect(C.search(lists, "ENG").contains { $0.subtag == "en" }, "case does not matter")
        expect(C.search(lists, "fr").first?.subtag == "fr", "an exact code comes first")
        expect(C.search(lists, "français").contains { $0.subtag == "fr" }, "a native name finds French, accents ignored")
        expect(C.search(lists, "zzzzzzzz").isEmpty, "no match gives nothing")
        expect(C.search(lists, "a", limit: 5).count == 5, "the limit applies")
        let scripts = C.scripts(lists, for: "zh")
        expect(scripts.first.contains { $0.subtag == "Hant" } && scripts.first.contains { $0.subtag == "Hans" }, "Chinese scripts come first")
        expect(!scripts.others.contains { $0.subtag == "Hant" } && !scripts.others.isEmpty, "other scripts follow")
        let regions = C.regions(lists, for: "en")
        expect(regions.first.contains { $0.subtag == "ZA" } && regions.others.contains { $0.subtag == "KP" }, "English regions first")
        let variants = C.variants(lists, after: "de-CH")
        expect(variants.contains { $0.subtag == "1996" } && !variants.contains { $0.subtag == "rozaj" }, "variants follow their prefix")
        expect(C.remember("en-ZA", in: ["fr", "EN-za", "de"]) == ["en-ZA", "fr", "de"], "recent tags move to the top")
        expect(C.remember("und", in: ["fr"]) == ["fr"], "und is not remembered")
        expect(C.remember("a", in: (0..<8).map { "x\($0)" }).count == 8, "recent tags are limited")
        let check = try! JSONDecoder().decode(LanguageCheck.self, from: Data(#"{"valid": true, "tag": "en-ZA", "name": "English (South Africa)", "legacyCode": "eng", "mp4Code": "eng", "script": "", "region": "ZA", "variants": []}"#.utf8))
        expect(check.valid && check.tag == "en-ZA" && check.reason == nil, "a check reply is decoded")
        let bad = try! JSONDecoder().decode(LanguageCheck.self, from: Data(#"{"valid": false, "reason": "\"WW\" is not a registered region."}"#.utf8))
        expect(!bad.valid && bad.reason?.contains("WW") == true, "a refusal is decoded")
    }

    /// The chapter picture rules: the field survives the JSON, and the chapter that gets a grabbed frame.
    static func pictures() {
        func chapter(_ start: Int64, end: Int64? = nil) -> Chapter {
            var c = Chapter(); c.start = .nanoseconds(start); c.end = end.map { .nanoseconds($0) }
            c.names = [ChapterName(name: "c\(start)")]; return c
        }
        let second: Int64 = 1_000_000_000
        var document = ChapterDocument()
        var edition = ChapterEdition()
        var parent = chapter(0, end: 10 * second)
        parent.children = [chapter(2 * second, end: 4 * second), chapter(4 * second, end: 6 * second)]
        edition.chapters = [parent, chapter(10 * second, end: 20 * second), chapter(20 * second)]
        document.editions = [edition]
        let end: Int64? = 30 * second
        // the selected chapter wins when the time is inside it, even a sub-chapter
        expect(document.pictureTarget(atNanoseconds: 3 * second, selected: ChapterPath(edition: 0, chapter: [0, 0]), endOfFile: end)
               == ChapterPath(edition: 0, chapter: [0, 0]), "the selected sub-chapter gets a frame inside it")
        // otherwise the top-level chapter that holds the time
        expect(document.pictureTarget(atNanoseconds: 12 * second, selected: ChapterPath(edition: 0, chapter: [0]), endOfFile: end)
               == ChapterPath(edition: 0, chapter: [1]), "a time outside the selected chapter goes to the one that holds it")
        expect(document.pictureTarget(atNanoseconds: 25 * second, selected: nil, endOfFile: end)
               == ChapterPath(edition: 0, chapter: [2]), "the last chapter runs to the end of the file")
        expect(document.pictureTarget(atNanoseconds: 31 * second, selected: nil, endOfFile: end) == nil, "nothing holds a time after the end")
        expect(document.pictureTarget(atNanoseconds: 10 * second, selected: ChapterPath(edition: 0, chapter: [0]), endOfFile: end)
               == ChapterPath(edition: 0, chapter: [1]), "a chapter's end is exclusive")
        // a picture round-trips through the JSON, and a chapter with none has no key
        var withPicture = chapter(0)
        withPicture.picture = ChapterPicture(sha256: String(repeating: "a", count: 64), width: 1280, height: 720, bytes: 154_000, origin: "frame", label: "picture 12")
        let data = try! JSONEncoder().encode(withPicture)
        let back = try! JSONDecoder().decode(Chapter.self, from: data)
        expect(back.picture == withPicture.picture && back.picture?.sizeText == "1280 by 720, 150 KB", "a picture survives the JSON")
        expect(String(decoding: try! JSONEncoder().encode(chapter(0)), as: UTF8.self).contains("picture") == false, "no picture, no key")
        expect(back.picture?.spoken == "Chapter picture, 1280 by 720, taken from the video", "VoiceOver text of a grabbed frame")
        var chosen = withPicture.picture!; chosen.origin = "file"; chosen.label = "holiday.jpg"
        expect(chosen.spoken == "Chapter picture, 1280 by 720, chosen from holiday.jpg", "VoiceOver text of a chosen file")
        expect(document.pictureCount == 0, "no pictures yet")
        _ = document.update(ChapterPath(edition: 0, chapter: [1])) { $0.picture = withPicture.picture }
        expect(document.pictureCount == 1, "one picture counted")
        let copy = document.chapter(at: ChapterPath(edition: 0, chapter: [1]))!
        expect(copy.picture != nil, "a copied chapter carries its picture")
        // a worker reply with the field decodes into the typed value
        let reply = try! JSONDecoder().decode(ChapterPictureReply.self, from: Data(#"{"picture": {"sha256": "\#(String(repeating: "b", count: 64))", "width": 10, "height": 5, "bytes": 99, "origin": "file", "label": "x.png"}}"#.utf8))
        expect(reply.picture.width == 10 && reply.picture.label == "x.png", "a picture reply is decoded")
        for (fix, title) in [("first-frames", "Use First Frame for the Others"), ("remove-pictures", "Remove All Pictures"), ("remove-picture", "Remove Picture")] {
            let problem = try! JSONDecoder().decode(ChapterProblem.self, from: Data(#"{"level": "error", "code": "x", "message": "m", "path": [], "fix": "\#(fix)"}"#.utf8))
            expect(problem.fixTitle == title, "the fix button words for \(fix)")
        }
    }

    /// The shared time cases of the worker (#390, D-235): the same input must mean the same nanoseconds, the output must
    /// save the same nanoseconds, and the editor must show the same text, as the worker's `chapters` functions do.
    static func times(_ path: String) {
        let file = try! JSONSerialization.jsonObject(with: read(path)) as! [String: Any]
        let cases = file["cases"] as! [[String: Any]]
        for entry in cases {
            let name = entry["name"] as! String, input = entry["input"] as! String, output = entry["output"] as! String
            let ns = (entry["ns"] as! NSNumber).int64Value, saved = (entry["savedNs"] as! NSNumber).int64Value
            let nine = entry["alwaysNine"] as! Bool, shown = entry["shown"] as! String
            expect(ChapterClock.parse(input) == ns, "\(name): \(input) means \(ns) ns, got \(String(describing: ChapterClock.parse(input)))")
            expect(ChapterClock.saved(ns, output: output) == saved, "\(name): saved \(ChapterClock.saved(ns, output: output)), wanted \(saved)")
            // The editor always shows nine places (D-278); the 'shown' text is what the "saved as" note says is saved, or
            // the exact time when the case has alwaysNine set.
            expect(ChapterClock.shown(ns) == ChapterClock.label(ns, places: 9), "\(name): the editor shows nine places")
            let savedText = nine ? ChapterClock.label(ns, places: 9)
                : ChapterClock.label(saved, places: ChapterClock.savedPlaces(for: output))
            expect(savedText == shown, "\(name): saved text \(savedText), wanted \(shown)")
        }
        expect(cases.count >= 13, "the shared case file has its cases")
        // Places, and the typing rules of D-235 point 3: fewer digits fill from the left, a point or a comma both work.
        expect(ChapterClock.savedPlaces(for: "mkv") == 9 && ChapterClock.savedPlaces(for: "m4a") == 9, "nine saved places for MKV and MP4 family")
        expect(ChapterClock.savedPlaces(for: "mp3") == 3 && ChapterClock.savedPlaces(for: "flac") == 3
               && ChapterClock.savedPlaces(for: "ogg") == 3, "three saved places for MP3, FLAC and Ogg")
        expect(ChapterClock.shown(41_174_499_999) == "0:00:41.174499999", "the editor shows nine places for any output")
        expect(ChapterClock.parse("0:41.5") == 41_500_000_000 && ChapterClock.parse("0:41,1745") == 41_174_500_000, "fewer digits fill from the left")
        // The rounding note says what is saved, and says nothing when nothing moves.
        expect(ChapterClock.roundingNote(41_174_500_000, output: "mp3")
               == "MP3 files keep thousandths of a second, so this is saved as 0:00:41.175 (exactly 0:00:41.174500000).", "the MP3 note")
        expect(ChapterClock.roundingNote(41_708_041_666, output: "mp4")
               == "MP4 files keep 1/90,000 of a second, so this is saved as 0:00:41.708044444 (exactly 0:00:41.708041666).", "the MP4 note")
        expect(ChapterClock.roundingNote(41_174_000_000, output: "mp3") == nil && ChapterClock.roundingNote(41_174_000_123, output: "mkv") == nil, "no note when nothing moves")
        // A long time must not overflow: 30 hours in the MP4 family is a whole number of ticks.
        expect(ChapterClock.saved(108_000_000_000_000, output: "mp4") == 108_000_000_000_000, "30 hours does not overflow")
        expect(ChapterClock.label(41_174_000_123, places: 9) == "0:00:41.174000123" && ChapterClock.label(41_174_000_123, places: 0) == "0:00:41", "label places")
    }

    static func rules() {
        // Times
        expect(ChapterClock.label(3_723_456_789_000) == "1:02:03.456", "label cuts to milliseconds")
        expect(ChapterClock.parse("1:02:03.456") == 3_723_456_000_000, "parse h:mm:ss.mmm")
        expect(ChapterClock.parse("02:03,5") == 123_500_000_000 - 0 || ChapterClock.parse("02:03,5") == 123_500_000_000, "parse mm:ss with a comma")
        expect(ChapterClock.parse("0:00:01.123456789") == 1_123_456_789, "nine decimals")
        for bad in ["", "1", "1:2", "1:60", "1:75:00", "a:bc", "1:02:03.", "1:02:03.1234567890", "-1:00"] {
            expect(ChapterClock.parse(bad) == nil, "refuses \(bad)")
        }
        expect(ChapterClock.parse("75:30") == 4_530_000_000_000, "minutes over 59 without hours")
        // Time coding
        let times: [ChapterTime] = [.nanoseconds(1_500_000_000), .frame(7), .milliseconds(1250.5)]
        for time in times {
            let data = try! JSONEncoder().encode([time])
            expect(try! JSONDecoder().decode([ChapterTime].self, from: data) == [time], "time round trip \(time)")
        }
        expect(String(decoding: try! JSONEncoder().encode(ChapterTime.frame(3)), as: UTF8.self) == "{\"frame\":3}", "frame form")
        expect((try? JSONDecoder().decode(ChapterTime.self, from: Data("{\"x\":1}".utf8))) == nil, "a bad time is refused")
        // Unknown fields travel
        let text = "{\"origin\":\"mkv\",\"future\":[1,{\"a\":null}],\"editions\":[{\"uid\":18446744073709551615,\"newField\":true,"
            + "\"chapters\":[{\"uid\":5,\"start\":0,\"end\":null,\"extra\":[\"<X/>\"],\"mystery\":\"m\","
            + "\"names\":[{\"name\":\"A\",\"language\":\"en\",\"country\":\"GB\",\"more\":1}],\"children\":[]}]}]}"
        let document = try! JSONDecoder().decode(ChapterDocument.self, from: Data(text.utf8))
        expect(document.editions[0].uid == UInt64.max, "a 64-bit UID survives")
        let again = String(decoding: try! JSONEncoder().encode(document), as: UTF8.self)
        for piece in ["\"future\"", "\"newField\"", "\"mystery\"", "\"more\"", "\"country\":\"GB\"", "18446744073709551615"] {
            expect(again.contains(piece), "keeps \(piece)")
        }
        let reread = try! JSONDecoder().decode(ChapterDocument.self, from: Data(again.utf8))
        expect(reread == document && reread.editions[0].chapters[0].extra == ["<X/>"], "decoding what was written gives the same document")
        // Editing
        var doc = ChapterDocument()
        let edition = doc.addEdition(at: 0)
        expect(doc.editions[0].isDefault && doc.editions[0].uid != 0, "the first set is the default and has a UID")
        doc.addEdition(at: 1)
        expect(!doc.editions[1].isDefault, "only one default set")
        let a = doc.makeChapter(start: .nanoseconds(2_000_000_000), name: "A")
        let b = doc.makeChapter(start: .nanoseconds(1_000_000_000), name: "B")
        doc.insert(a, into: edition, at: 0)
        doc.insert(b, into: edition, at: 1)
        doc.sortByTime { $0.knownNanoseconds }
        expect(doc.editions[0].chapters.map(\.firstName) == ["B", "A"], "sorted by time")
        let sub = doc.makeChapter(start: .nanoseconds(2_100_000_000), name: "A1")
        let placed = doc.insert(sub, into: ChapterPath(edition: 0, chapter: [1]), at: 0)
        expect(placed == ChapterPath(edition: 0, chapter: [1, 0]), "sub-chapter path")
        expect(doc.chapterCount == 3, "count")
        expect(Set(doc.allPaths.map(\.id)).count == doc.allPaths.count, "paths are unique")
        expect(doc.path(ofChapter: sub.uid) == ChapterPath(edition: 0, chapter: [1, 0]), "found by UID")
        // The nesting limit
        var deep = ChapterPath(edition: 0)
        for level in 0..<ChapterDocument.deepest {
            let node = doc.makeChapter(start: .nanoseconds(0), name: "L\(level)")
            if let next = doc.insert(node, into: deep, at: 0) { deep = next } else { break }
        }
        expect(deep.depth == ChapterDocument.deepest, "nests to \(ChapterDocument.deepest) levels")
        expect(doc.insert(doc.makeChapter(start: .nanoseconds(0), name: "x"), into: deep, at: 0) == nil, "one level too deep is refused")
        // Copy gets new UIDs; pasting a set never makes a second default
        let clip = doc.copy(of: ChapterPath(edition: 0))
        if case .edition(let copy)? = clip {
            expect(copy.uid != doc.editions[0].uid && !copy.isDefault, "a copied set has a new UID and is not default")
            expect(doc.usedUIDs.isDisjoint(with: Set(copy.chapters.map(\.uid))), "copied chapters have new UIDs")
        } else {
            expect(false, "copy of a set")
        }
        // A copy of an MP3 chapter loses the frame id (so it never takes the original's picture) but keeps its parts list
        var framed = ChapterDocument()
        framed.addEdition(at: 0)
        var original = framed.makeChapter(start: .nanoseconds(0), name: "Framed")
        original.rest["id3Element"] = .string("chp0")
        original.rest["id3"] = .array([.string("APIC")])
        framed.insert(original, into: ChapterPath(edition: 0), at: 0)
        if case .chapter(let copied)? = framed.copy(of: ChapterPath(edition: 0, chapter: [0])) {
            expect(copied.rest["id3Element"] == nil, "a copied chapter has no MP3 frame id")
            expect(copied.rest["id3"] == .array([.string("APIC")]), "a copied chapter keeps its parts list for the checks")
            var target = framed
            target.paste(.chapter(copied))
            expect(target.editions[0].chapters.count == 2 && target.editions[0].chapters[0].rest["id3Element"] != nil, "the original keeps its frame id")
        } else {
            expect(false, "copy of a framed chapter")
        }
        var other = ChapterDocument()
        if let clip { other.paste(clip) }
        expect(other.editions.count == 1 && other.editions[0].isDefault, "pasted into an empty list, it is the default")
        if let one = doc.copy(of: ChapterPath(edition: 0, chapter: [0])) {
            var empty = ChapterDocument()
            expect(empty.paste(one) != nil && empty.editions.count == 1, "a pasted chapter makes a set when there is none")
        }
        // Removing
        var removing = doc
        expect(removing.remove(ChapterPath(edition: 0)) && removing.editions[0].isDefault, "removing the default hands the flag on")
        // A read-only set cannot be changed
        var locked = ChapterDocument()
        locked.addEdition(at: 0)
        locked.editions[0].readOnly = true
        expect(!locked.isEditable(ChapterPath(edition: 0)), "read-only")
        expect(locked.insert(locked.makeChapter(start: .nanoseconds(0), name: "x"), into: ChapterPath(edition: 0), at: 0) == nil, "no insert into a read-only set")
        expect(!locked.remove(ChapterPath(edition: 0)), "no removal of a read-only set")
        expect(locked.copy(of: ChapterPath(edition: 0)) == nil, "a read-only set is never copied (the copy would lose its links)")
        // An ordered set (D-238): it keeps its stored order, its copy stays ordered, and its chapters can be moved
        var playlist = ChapterDocument()
        playlist.addEdition(at: 0)
        playlist.editions[0].ordered = true
        let late = playlist.makeChapter(start: .nanoseconds(5_000_000_000), name: "Late")
        let early = playlist.makeChapter(start: .nanoseconds(1_000_000_000), name: "Early")
        playlist.insert(late, into: ChapterPath(edition: 0), at: 0)
        playlist.insert(early, into: ChapterPath(edition: 0), at: 1)
        playlist.sortByTime { $0.knownNanoseconds }
        expect(playlist.editions[0].chapters.map(\.firstName) == ["Late", "Early"], "an ordered set is never sorted by time")
        if case .edition(let twin)? = playlist.copy(of: ChapterPath(edition: 0)) {
            expect(twin.ordered && !twin.readOnly, "the copy of an ordered set stays ordered and editable")
            expect(twin.chapters.map(\.firstName) == ["Late", "Early"], "the copy keeps the stored order")
        } else {
            expect(false, "copy of an ordered set")
        }
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [1]), by: -1) == ChapterPath(edition: 0, chapter: [0]), "Move Up in an ordered set")
        expect(playlist.editions[0].chapters.map(\.firstName) == ["Early", "Late"], "the chapters changed places")
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [0]), by: -1) == nil, "the first chapter cannot move up")
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [1]), by: 1) == nil, "the last chapter cannot move down")
        let nested = playlist.makeChapter(start: .nanoseconds(0), name: "Inner")
        playlist.insert(nested, into: ChapterPath(edition: 0, chapter: [0]), at: 0)
        playlist.insert(playlist.makeChapter(start: .nanoseconds(1), name: "Inner2"), into: ChapterPath(edition: 0, chapter: [0]), at: 1)
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [0, 1]), by: -1) == ChapterPath(edition: 0, chapter: [0, 0]), "a nested chapter moves too")
        expect(playlist.chapter(at: ChapterPath(edition: 0, chapter: [0, 0]))?.firstName == "Inner2", "the nested chapter moved")
        var simple = ChapterDocument()
        simple.addEdition(at: 0)
        simple.insert(simple.makeChapter(start: .nanoseconds(0), name: "One"), into: ChapterPath(edition: 0), at: 0)
        simple.insert(simple.makeChapter(start: .nanoseconds(1), name: "Two"), into: ChapterPath(edition: 0), at: 1)
        expect(simple.moveChapter(ChapterPath(edition: 0, chapter: [1]), by: -1) == nil, "a simple set stays in time order, so no chapter moves")
        // Times taken from a checked reply
        var pending = doc
        pending.update(ChapterPath(edition: 0, chapter: [0])) { $0.start = .frame(4) }
        var exact = pending
        exact.update(ChapterPath(edition: 0, chapter: [0])) { $0.start = .nanoseconds(160_000_000) }
        expect(pending.takingTimes(from: exact)?.chapter(at: ChapterPath(edition: 0, chapter: [0]))?.start == .nanoseconds(160_000_000), "times adopted")
        expect(pending.takingTimes(from: ChapterDocument()) == nil, "a differently shaped reply is not adopted")
        // What an output cannot hold
        expect(ChapterOutput.leftOut(doc, ChapterPath(edition: 1), output: "mp4") != nil, "second set is left out of MP4")
        expect(ChapterOutput.leftOut(doc, ChapterPath(edition: 0, chapter: [1, 0]), output: "mov") != nil, "sub-chapter left out of MOV")
        expect(ChapterOutput.leftOut(doc, ChapterPath(edition: 0, chapter: [1, 0]), output: "mkv") == nil, "kept in MKV")
        expect(ChapterOutput.workerName(forFormat: "MP4") == "mp4" && ChapterOutput.workerName(forFormat: "M4B") == "m4a", "worker names")
    }

    // MARK: Generate Edition from Chapter Filter (#392)

    /// Fixed checks of the rule tree, the built-in preset and the clock of an ordered set, with no window and no worker.
    static func editionRules() {
        // A group with a nested group and every kind of condition survives a write and a read unchanged.
        var length = EditionRule(kind: .length)
        length.op = "atMost"
        length.number = 90_000_000_001
        var flagged = EditionRule(kind: .hidden)
        flagged.flag = false
        var range = EditionRule(kind: .start)
        range.from = 5
        range.to = 6_000_000_000_001
        var named = EditionRule(kind: .name)
        named.op = "regex"
        named.text = "^Song [0-9]+"
        named.caseSensitive = true
        named.languages = ["en", "fr"]
        var skipped = EditionRule(kind: .skipType)
        skipped.op = "isNot"
        skipped.number = 2
        let tree = EditionRule(group: .all, items: [named, EditionRule(group: .not, items: [length, flagged]), range, skipped, EditionRule(kind: .depth)])
        let data = try! JSONEncoder().encode(tree)
        let again = try! JSONDecoder().decode(EditionRule.self, from: data)
        expect(again == tree, "a rule tree written and read is the same tree")
        expect(tree.nodeCount == 8, "the tree holds eight nodes")
        // The JSON has the worker's key names, and only the fields a kind uses.
        let object = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
        let items = object["items"] as! [[String: Any]]
        expect(object["op"] as? String == "all" && object["kind"] == nil, "a group is op and items")
        expect(Set(items[0].keys) == ["kind", "op", "text", "caseSensitive", "languages"], "a name condition's fields")
        expect(Set(items[2].keys) == ["kind", "op", "from", "to"], "a start condition's fields")
        expect((items[1]["items"] as! [[String: Any]])[1]["value"] as? Bool == false, "a flag condition's value is a boolean")
        expect((items[1]["items"] as! [[String: Any]])[0]["value"] as? Int == 90_000_000_001, "a length is whole nanoseconds")
        // A group with an unknown joining word, or a condition of an unknown kind, is refused.
        expect((try? JSONDecoder().decode(EditionRule.self, from: Data(#"{"op":"xor","items":[]}"#.utf8))) == nil, "an unknown group word is refused")
        expect((try? JSONDecoder().decode(EditionRule.self, from: Data(#"{"kind":"colour","op":"is"}"#.utf8))) == nil, "an unknown kind is refused")
        // The tests each kind offers are never empty for the kinds that have a choice.
        for kind in EditionRule.Kind.allCases where ![.hidden, .enabled, .start].contains(kind) {
            expect(!EditionRule.operations(for: kind).isEmpty, "the \(kind) kind offers a test")
        }
        // The built-in preset: one condition for the music note, and three with the extra symbols on.
        expect(EditionPreset.songs().rules.items.count == 1 && EditionPreset.songs(extraSymbols: true).rules.items.count == 3, "the preset's symbols")
        expect(EditionPreset.songs().rules.items[0].text == "\u{266B}", "the preset looks for U+266B")
        // The clock of an ordered set: leaves play, a chapter with no end plays nothing, a parent starts where its first leaf does.
        var document = ChapterDocument()
        document.addEdition(at: 0)
        document.editions[0].ordered = true
        func chapter(_ start: Int64, _ end: Int64?, _ name: String) -> Chapter {
            var made = Chapter()
            made.start = .nanoseconds(start)
            made.end = end.map { .nanoseconds($0) }
            made.names = [ChapterName(name: name)]
            return made
        }
        var parent = chapter(100, 400, "Parent")
        parent.children = [chapter(100, 150, "A"), chapter(300, 400, "B")]
        document.editions[0].chapters = [chapter(1_000, 1_500, "One"), parent, chapter(5_000, nil, "No end")]
        let clock = document.orderedTimeline(of: 0) { $0.knownNanoseconds }!
        expect(clock.starts[[0]] == 0 && clock.starts[[1]] == 500 && clock.starts[[1, 0]] == 500 && clock.starts[[1, 1]] == 550, "chapters play at the sum of what comes before")
        expect(clock.starts[[2]] == 650 && clock.total == 650, "a chapter with no end adds nothing")
        expect(!clock.complete, "a chapter with no end marks the total as possibly short")
        document.editions[0].ordered = false
        expect(document.orderedTimeline(of: 0) { $0.knownNanoseconds } == nil, "a set that is not ordered has no clock")
        expect(document.orderedTimeline(of: 4) { $0.knownNanoseconds } == nil, "a set that does not exist has no clock")
    }

    /// The built-in preset as the app writes it, and the worker's presets read and written back: both must be the same JSON.
    static func presets(_ path: String) {
        // The worker's `builtin_presets()` is {"songs": {...}}; decode each preset and write it back.
        let workers = try! JSONDecoder().decode([String: EditionPreset].self, from: read(path))
        expect(workers["songs"] == EditionPreset.songs(), "the app's Songs preset equals the worker's")
        // Print both in one object so the test can compare them with the worker's own JSON.
        struct Both: Encodable { var app: EditionPreset; var worker: [String: EditionPreset] }
        show(Both(app: EditionPreset.songs(), worker: workers))
    }

    /// The job the sheet sends for the Songs preset on a document: the Songs rules, the outermost strategy, one hand
    /// override (to include chapter UID 103), and the default names.
    static func filterJob(_ path: String) {
        let document = try! JSONDecoder().decode(ChapterDocument.self, from: read(path))
        let preset = EditionPreset.songs()
        var request = EditionFilterRequest(rules: preset.rules)
        request.source = 0
        request.strategy = preset.strategy
        request.cutInner = preset.cutInner
        request.overrides = ["103": "include"]
        request.names = [ChapterName(name: "Songs Only", language: "en")]
        show(EditionFilterJob(document: document, request: request, source: nil, duration: 899_960_000_000))
    }

    /// What the app reads from a --generate-edition reply: the preview written back (it must equal the worker's), the set's
    /// chapter count, the problem codes and whether the set is ordered and not default.
    static func filterReply(_ path: String) {
        let reply = try! JSONDecoder().decode(EditionFilterReply.self, from: read(path))
        struct Seen: Encodable {
            var preview: EditionPreview
            var chapters: Int
            var ordered: Bool
            var isDefault: Bool
            var problems: [String]
            var firstUID: UInt64
        }
        show(Seen(preview: reply.preview, chapters: reply.edition?.chapters.count ?? -1, ordered: reply.edition?.ordered ?? false,
                  isDefault: reply.edition?.isDefault ?? true, problems: reply.problems.map(\.code), firstUID: reply.edition?.chapters.first?.uid ?? 0))
    }
}
