// Checks the chapter editor's data model against what the worker really prints, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the chapter editor's data model (src/ChapterModel.swift) against the real worker's JSON. The app and the Python
// worker (src/remux_helper.py) pass chapter documents to each other as JSON, so the Swift types must read what the worker prints,
// write it back without losing unknown fields, and apply the same time rules. A failure here means saved chapters could be lost
// or shown wrongly. Each mode below is one scenario; tests/test_chapter_editor_contract.py runs the worker, then this program.
// Modes 'languages' and 'pictures' (language tag picker rules and chapter picture rules) are also available but not listed here.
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

// Foundation: JSON encoding and decoding, URL, Data and exit().
import Foundation  // JSON, URL, Data and exit() come from here

/// @main marks the struct as the program entry point; the modes are chosen by the first command-line word.
@main
struct ChapterEditorCheck {
    // Number of failed checks; the run ends with exit status 1 when it is not zero.
    static var failures = 0

    /// Records one check: counts a failure and prints FAIL with the description when ok is false.
    /// - Parameters: ok is the condition that must be true; what says what was being checked.
    static func expect(_ ok: Bool, _ what: String) {
        // Only a failed check does anything.
        if !ok {
            // Count the failure so main can exit non-zero.
            failures += 1
            // Print a line the Python test looks for.
            print("FAIL: \(what)")
        }
    }

    /// Reads a whole file as bytes. try! stops the program if it cannot, which is right for a test whose input files are made by the calling test.
    static func read(_ path: String) -> Data { try! Data(contentsOf: URL(fileURLWithPath: path)) }

    /// Prints any Encodable value as JSON on one line with the keys sorted, so the calling test can compare it with the worker's JSON exactly.
    /// - Parameter value: the value to print.
    static func show(_ value: Encodable) {
        // The JSON writer.
        let encoder = JSONEncoder()
        // Sort the keys: Swift dictionaries have no fixed order, so without this two runs could print differently.
        encoder.outputFormatting = [.sortedKeys]
        // Encode (try! because encoding these plain types cannot fail), turn the bytes into text and print.
        print(String(decoding: try! encoder.encode(AnyEncodable(value)), as: UTF8.self))
    }

    /// Wraps any Encodable so it can be passed to JSONEncoder (which needs a concrete type, not the protocol itself).
    struct AnyEncodable: Encodable {
        // The wrapped value.
        let value: Encodable
        // Store it.
        /// Store the wrapped value so it can be encoded later.
        init(_ value: Encodable) { self.value = value }
        /// Encode by asking the wrapped value to encode itself.
        func encode(to encoder: Encoder) throws { try value.encode(to: encoder) }
    }

    /// Entry point: picks the scenario from the first command-line word, runs it, and prints PASSED or FAILED. Exit status is 0 when
    /// no check failed and 1 otherwise.
    static func main() {
        // All command-line words: program name, mode, then the mode's own arguments.
        let arguments = CommandLine.arguments
        // No mode word gives empty text, which falls to the default case.
        switch arguments.count > 1 ? arguments[1] : "" {
        // Fixed checks that need no files.
        case "rules": rules()
        // Read a reply file and print its document as read and written back.
        case "echo": echo(arguments[2])
        // Print what the app reads from a read reply.
        case "summary": summary(arguments[2])
        // Make the check job the editor would send after some edits.
        case "edit": edit(arguments[2], arguments[3])
        // Print what the app reads from a check reply.
        case "checked": checked(arguments[2])
        // Make the save job the editor would send.
        case "savejob": savejob(arguments[2], arguments[3], arguments[4])
        // The language tag picker rules.
        case "languages": languages(arguments[2])
        // The chapter picture rules.
        case "pictures": pictures()
        // The shared time cases file.
        case "times": times(arguments[2])
        // The Generate Edition rule checks.
        case "editionrules": editionRules()
        // The built-in presets as written by the app and read from the worker.
        case "presets": presets(arguments[2])
        // The generate-edition job.
        case "filterjob": filterJob(arguments[2])
        // The generate-edition reply.
        case "filterreply": filterReply(arguments[2])
        // An unknown mode is itself a failure.
        default:
            // Tell the calling test why.
            print("FAIL: unknown mode")
            // Count it as a failure.
            failures += 1
        }
        // Print the verdict the calling test looks for.
        print(failures == 0 ? "PASSED" : "FAILED")
        // Exit status 1 when anything failed.
        exit(failures == 0 ? 0 : 1)
    }

    /// Mode echo: reads a read-chapters reply, then prints its chapter document as JSON again. The calling test compares this with the
    /// worker's own JSON to prove nothing (not even unknown fields) is lost passing through the Swift types.
    /// - Parameter path: the reply file.
    static func echo(_ path: String) {
        // Decode the reply into the app's types.
        let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: read(path))
        // Print the document part only.
        show(reply.document)
    }

    /// Mode summary: prints the facts the app takes from a read reply (counts, format, revision, duration, problem codes, kinds of loss).
    /// - Parameter path: the reply file.
    static func summary(_ path: String) {
        // Decode the reply.
        let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: read(path))
        // Collect the facts as a dictionary so they can be printed as JSON.
        let object: [String: Any] = [
            "editions": reply.document.editions.count, "chapters": reply.document.chapterCount,
            "format": reply.info.format, "hasVideo": reply.info.hasVideo, "revision": reply.info.revision,
            // Duration is optional: 'as Any? ?? NSNull()' turns a missing value into JSON null.
            "duration": reply.info.duration as Any? ?? NSNull(), "readOnly": reply.info.readOnly,
            "problems": reply.problems.map(\.code), "losses": reply.losses.map(\.kind),
            // Count the sets (editions) that are read-only, for example because they link to other files.
            "readOnlySets": reply.document.editions.filter(\.readOnly).count]
        // Print it as JSON with sorted keys.
        print(String(decoding: try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]), as: UTF8.self))
    }

    /// What the editor does to a list: renames the first chapter, adds a chapter at 3.25 s (given as milliseconds), adds a
    /// chapter at picture 2, adds a sub-chapter, and adds a new set.
    /// Mode edit: do the same edits as above to the document, then wrap it in a check job and print the job as JSON.
    static func edit(_ path: String, _ output: String) {
        // Decode the reply.
        let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: read(path))
        // Work on a copy of its document.
        var document = reply.document
        // Find the first set that can be edited.
        guard let number = document.editions.firstIndex(where: { !$0.readOnly }) else {
            // Without one there is nothing to do: report and stop.
            print("FAIL: no editable set")
            // Count the failure.
            failures += 1
            // Give up.
            return
        }
        // The first chapter of that set (the path is set number plus chapter index list).
        let first = ChapterPath(edition: number, chapter: [0])
        // Rename it.
        document.update(first) { $0.names[0].name = "Renamed in the app" }
        // Make a chapter starting 3.25 seconds in (given as 3250 milliseconds).
        let one = document.makeChapter(start: .milliseconds(3250), name: "Added at 3.25 s")
        // Add it at the end of the set (index 99 is past the end, so it is placed last).
        document.insert(one, into: ChapterPath(edition: number), at: 99)
        // Make a chapter given as picture number 2 (a frame time, which the worker turns into exact time).
        let two = document.makeChapter(start: .frame(2), name: "Added at picture 3")
        // Add it at the end too.
        document.insert(two, into: ChapterPath(edition: number), at: 99)
        // Where the first chapter starts, in nanoseconds (0 if unknown).
        let parentStart = document.chapter(at: first)?.start.knownNanoseconds ?? 0
        // A sub-chapter starting 0.1 s after its parent.
        let sub = document.makeChapter(start: .nanoseconds(parentStart + 100_000_000), name: "Sub-chapter from the app")
        // Make sure the parent has an end time (0.9 s after its start) so the sub-chapter sits inside it.
        document.update(first) { $0.end = $0.end ?? .nanoseconds(parentStart + 900_000_000) }
        // Insert the sub-chapter as the parent's first child.
        document.insert(sub, into: first, at: 0)
        // Add a new empty set at the end.
        let made = document.addEdition(at: document.editions.count)
        // Put a chapter at time 0 into that new set.
        document.insert(document.makeChapter(start: .nanoseconds(0), name: "In the new set"), into: made, at: 0)
        // The check job: the document with its output name, with no source file and frame checking off.
        let job = ChapterCheckJob(source: "", document: document, output: output, checkFrames: false)
        // Print the job as JSON.
        show(job)
    }

    /// Mode checked: prints what the app takes from a check reply (error flag, problem codes, all start times, losses and chapter count).
    static func checked(_ path: String) {
        // Decode the check reply.
        let reply = try! JSONDecoder().decode(ChapterCheckReply.self, from: read(path))
        // The start time of every chapter in the document, where known.
        let times = reply.document.allPaths.compactMap { reply.document.chapter(at: $0)?.start.knownNanoseconds }
        // Put the facts in a dictionary.
        let object: [String: Any] = ["hasErrors": reply.hasErrors, "problems": reply.problems.map(\.code),
                                     "times": times, "losses": reply.losses.map(\.kind), "chapters": reply.document.chapterCount]
        // Print it as JSON with sorted keys.
        print(String(decoding: try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]), as: UTF8.self))
    }

    /// Mode savejob: builds the save job the editor sends after the checks, from the check reply and the earlier read reply (for the file revision).
    static func savejob(_ checkPath: String, _ source: String, _ readPath: String) {
        // Decode the check reply: it holds the document as the worker checked it.
        let reply = try! JSONDecoder().decode(ChapterCheckReply.self, from: read(checkPath))
        // Decode the earlier read reply: it holds the file's revision at the time of reading.
        let before = try! JSONDecoder().decode(ChapterReadReply.self, from: read(readPath))
        // Print the save job, which replaces the original file.
        show(ChapterSaveJob(source: source, document: reply.document, revision: before.info.revision, replaceOriginal: true))
    }

    // MARK: Fixed rules

    /// The picker's rules against the lists the worker really prints (`--language-tags`).
    static func languages(_ path: String) {
        // Decode the worker's lists of languages, scripts and regions.
        let lists = try! JSONDecoder().decode(LanguageTagLists.self, from: read(path))
        // The lists must be full ones: over 7,000 languages, over 100 scripts and over 200 regions.
        expect(lists.languages.count > 7000 && lists.scripts.count > 100 && lists.regions.count > 200, "the lists are decoded")
        // Short name for the tag-building helper.
        typealias C = LanguageTagComposer
        // Case is fixed: language lower case, region upper case.
        expect(C.compose(language: "EN", region: "za") == "en-ZA", "language and region")
        // Script gets a capital first letter and the others lower case; the order is language, script, region.
        expect(C.compose(language: "zh", script: "hANT", region: "tw") == "zh-Hant-TW", "language, script and region")
        // A region may be a three-digit number (419 is Latin America).
        expect(C.compose(language: "es", region: "419") == "es-419", "a number region")
        // A variant (1996 spelling reform) comes last.
        expect(C.compose(language: "de", region: "ch", variant: "1996") == "de-CH-1996", "a variant")
        // Language and script without a region.
        expect(C.compose(language: "sr", script: "Latn") == "sr-Latn", "language and script")
        // Split a full tag into its parts.
        let zh = C.split("zh-Hant-TW")
        // Every part must be found, and nothing is left over (rest is empty).
        expect(zh.language == "zh" && zh.script == "Hant" && zh.region == "TW" && zh.variant == "" && zh.rest.isEmpty, "split script and region")
        // Split a tag with region and variant.
        let de = C.split("de-CH-1996")
        // Both found.
        expect(de.region == "CH" && de.variant == "1996", "split region and variant")
        // Split a tag with a number region.
        let es = C.split("es-419")
        // Region is 419 and the script is empty.
        expect(es.region == "419" && es.script == "", "split a number region")
        // Tags with extensions (en-u-...) or private use (x-...) do not fit the menus; plain tags do.
        expect(!C.fitsTheMenus("en-u-ca-gregory") && !C.fitsTheMenus("x-private") && C.fitsTheMenus("en-ZA"), "which tags the menus can show")
        // Search by name.
        let english = C.search(lists, "english")
        // English must come first.
        expect(english.first?.subtag == "en", "searching by name finds English first")
        // Search ignores case.
        expect(C.search(lists, "ENG").contains { $0.subtag == "en" }, "case does not matter")
        // An exact code ranks first.
        expect(C.search(lists, "fr").first?.subtag == "fr", "an exact code comes first")
        // A native name with an accent finds French, and accents are ignored.
        expect(C.search(lists, "français").contains { $0.subtag == "fr" }, "a native name finds French, accents ignored")
        // Nonsense finds nothing.
        expect(C.search(lists, "zzzzzzzz").isEmpty, "no match gives nothing")
        // The result count is capped by the limit.
        expect(C.search(lists, "a", limit: 5).count == 5, "the limit applies")
        // Scripts for Chinese, in two groups: likely ones first, then others.
        let scripts = C.scripts(lists, for: "zh")
        // Traditional (Hant) and Simplified (Hans) come first.
        expect(scripts.first.contains { $0.subtag == "Hant" } && scripts.first.contains { $0.subtag == "Hans" }, "Chinese scripts come first")
        // They are not repeated in the others group, and the others group is not empty.
        expect(!scripts.others.contains { $0.subtag == "Hant" } && !scripts.others.isEmpty, "other scripts follow")
        // Regions for English in two groups.
        let regions = C.regions(lists, for: "en")
        // South Africa is in the first group, North Korea (KP) in the others.
        expect(regions.first.contains { $0.subtag == "ZA" } && regions.others.contains { $0.subtag == "KP" }, "English regions first")
        // Variants allowed after de-CH.
        let variants = C.variants(lists, after: "de-CH")
        // 1996 is offered but rozaj (a Resian variant) is not.
        expect(variants.contains { $0.subtag == "1996" } && !variants.contains { $0.subtag == "rozaj" }, "variants follow their prefix")
        // Remembering a tag moves it to the top (case fixed) and removes the duplicate.
        expect(C.remember("en-ZA", in: ["fr", "EN-za", "de"]) == ["en-ZA", "fr", "de"], "recent tags move to the top")
        // The 'undetermined' tag und is not remembered.
        expect(C.remember("und", in: ["fr"]) == ["fr"], "und is not remembered")
        // The recent list never grows past 8.
        expect(C.remember("a", in: (0..<8).map { "x\($0)" }).count == 8, "recent tags are limited")
        // A reply from the worker's language check, decoded.
        let check = try! JSONDecoder().decode(LanguageCheck.self, from: Data(#"{"valid": true, "tag": "en-ZA", "name": "English (South Africa)", "legacyCode": "eng", "mp4Code": "eng", "script": "", "region": "ZA", "variants": []}"#.utf8))
        // A valid reply has the tag and no reason.
        expect(check.valid && check.tag == "en-ZA" && check.reason == nil, "a check reply is decoded")
        // A reply that refuses a tag.
        let bad = try! JSONDecoder().decode(LanguageCheck.self, from: Data(#"{"valid": false, "reason": "\"WW\" is not a registered region."}"#.utf8))
        // It is invalid and its reason names the bad region.
        expect(!bad.valid && bad.reason?.contains("WW") == true, "a refusal is decoded")
    }

    /// The chapter picture rules: the field survives the JSON, and the chapter that gets a grabbed frame.
    static func pictures() {
        /// Helper: a chapter starting at a given nanosecond, optionally with an end time and a name made from its start.
        func chapter(_ start: Int64, end: Int64? = nil) -> Chapter {
            // Create it and set its times (nanoseconds, optional end).
            var c = Chapter(); c.start = .nanoseconds(start); c.end = end.map { .nanoseconds($0) }
            // Name it and return it.
            c.names = [ChapterName(name: "c\(start)")]; return c
        }
        // One second in nanoseconds.
        let second: Int64 = 1_000_000_000
        // An empty document.
        var document = ChapterDocument()
        // An empty set.
        var edition = ChapterEdition()
        // A parent chapter from 0 to 10 s.
        var parent = chapter(0, end: 10 * second)
        // Two sub-chapters, 2-4 s and 4-6 s.
        parent.children = [chapter(2 * second, end: 4 * second), chapter(4 * second, end: 6 * second)]
        // Three chapters: the parent, 10-20 s, and 20 s with no end.
        edition.chapters = [parent, chapter(10 * second, end: 20 * second), chapter(20 * second)]
        // Put the set into the document.
        document.editions = [edition]
        // The file is 30 seconds long.
        let end: Int64? = 30 * second
        // the selected chapter wins when the time is inside it, even a sub-chapter
        // At 3 s with the sub-chapter selected, the answer is that sub-chapter.
        expect(document.pictureTarget(atNanoseconds: 3 * second, selected: ChapterPath(edition: 0, chapter: [0, 0]), endOfFile: end)
               == ChapterPath(edition: 0, chapter: [0, 0]), "the selected sub-chapter gets a frame inside it")
        // otherwise the top-level chapter that holds the time
        // At 12 s with the first chapter selected, the answer is the second chapter (the one that holds 12 s).
        expect(document.pictureTarget(atNanoseconds: 12 * second, selected: ChapterPath(edition: 0, chapter: [0]), endOfFile: end)
               == ChapterPath(edition: 0, chapter: [1]), "a time outside the selected chapter goes to the one that holds it")
        // At 25 s with nothing selected, the last chapter, which has no end, runs to the end of the file.
        expect(document.pictureTarget(atNanoseconds: 25 * second, selected: nil, endOfFile: end)
               == ChapterPath(edition: 0, chapter: [2]), "the last chapter runs to the end of the file")
        // At 31 s, past the end of the file, nothing holds the time.
        expect(document.pictureTarget(atNanoseconds: 31 * second, selected: nil, endOfFile: end) == nil, "nothing holds a time after the end")
        // At exactly 10 s with the first chapter selected, the answer is the second chapter: the first chapter's end is exclusive.
        expect(document.pictureTarget(atNanoseconds: 10 * second, selected: ChapterPath(edition: 0, chapter: [0]), endOfFile: end)
               == ChapterPath(edition: 0, chapter: [1]), "a chapter's end is exclusive")
        // a picture round-trips through the JSON, and a chapter with none has no key
        // A chapter with a picture attached.
        var withPicture = chapter(0)
        // Picture data: hash, size in pixels and bytes, where it came from and its label.
        withPicture.picture = ChapterPicture(sha256: String(repeating: "a", count: 64), width: 1280, height: 720, bytes: 154_000, origin: "frame", label: "picture 12")
        // Write the chapter to JSON.
        let data = try! JSONEncoder().encode(withPicture)
        // Read it back.
        let back = try! JSONDecoder().decode(Chapter.self, from: data)
        // The picture survives, and its size text is '1280 by 720, 150 KB'.
        expect(back.picture == withPicture.picture && back.picture?.sizeText == "1280 by 720, 150 KB", "a picture survives the JSON")
        // A chapter with no picture has no 'picture' key in its JSON at all.
        expect(String(decoding: try! JSONEncoder().encode(chapter(0)), as: UTF8.self).contains("picture") == false, "no picture, no key")
        // The spoken text for VoiceOver (macOS screen reader) says the picture was taken from the video.
        expect(back.picture?.spoken == "Chapter picture, 1280 by 720, taken from the video", "VoiceOver text of a grabbed frame")
        // Change it to a chosen file called holiday.jpg.
        var chosen = withPicture.picture!; chosen.origin = "file"; chosen.label = "holiday.jpg"
        // The spoken text says it was chosen from that file.
        expect(chosen.spoken == "Chapter picture, 1280 by 720, chosen from holiday.jpg", "VoiceOver text of a chosen file")
        // No pictures yet in the document.
        expect(document.pictureCount == 0, "no pictures yet")
        // Attach the picture to the second chapter; the returned value is not needed.
        _ = document.update(ChapterPath(edition: 0, chapter: [1])) { $0.picture = withPicture.picture }
        // The count is now one.
        expect(document.pictureCount == 1, "one picture counted")
        // Read the chapter back out of the document.
        let copy = document.chapter(at: ChapterPath(edition: 0, chapter: [1]))!
        // It carries its picture.
        expect(copy.picture != nil, "a copied chapter carries its picture")
        // a worker reply with the field decodes into the typed value
        // A worker reply holding a picture, decoded.
        let reply = try! JSONDecoder().decode(ChapterPictureReply.self, from: Data(#"{"picture": {"sha256": "\#(String(repeating: "b", count: 64))", "width": 10, "height": 5, "bytes": 99, "origin": "file", "label": "x.png"}}"#.utf8))
        // The fields are read.
        expect(reply.picture.width == 10 && reply.picture.label == "x.png", "a picture reply is decoded")
        // Each fix code the worker may send must map to the button words below.
        for (fix, title) in [("first-frames", "Use First Frame for the Others"), ("remove-pictures", "Remove All Pictures"), ("remove-picture", "Remove Picture")] {
            // A problem message with that fix code, decoded.
            let problem = try! JSONDecoder().decode(ChapterProblem.self, from: Data(#"{"level": "error", "code": "x", "message": "m", "path": [], "fix": "\#(fix)"}"#.utf8))
            // The button title must match.
            expect(problem.fixTitle == title, "the fix button words for \(fix)")
        }
    }

    /// The shared time cases of the worker (#390, D-235): the same input must mean the same nanoseconds, the output must
    /// save the same nanoseconds, and the editor must show the same text, as the worker's `chapters` functions do.
    /// Mode times (#390, D-235): runs the shared time cases (parse, save and show a time) against the app's ChapterClock.
    static func times(_ path: String) {
        // Read the cases file.
        let file = try! JSONSerialization.jsonObject(with: read(path)) as! [String: Any]
        // The list of cases.
        let cases = file["cases"] as! [[String: Any]]
        // For each case:
        for entry in cases {
            // Its name, the text typed in and the output type.
            let name = entry["name"] as! String, input = entry["input"] as! String, output = entry["output"] as! String
            // Expected nanoseconds when parsing, and the nanoseconds expected when saved.
            let ns = (entry["ns"] as! NSNumber).int64Value, saved = (entry["savedNs"] as! NSNumber).int64Value
            // Whether the exact text is always nine places, and the text expected to be shown.
            let nine = entry["alwaysNine"] as! Bool, shown = entry["shown"] as! String
            // Parsing the typed text must give the expected nanoseconds.
            expect(ChapterClock.parse(input) == ns, "\(name): \(input) means \(ns) ns, got \(String(describing: ChapterClock.parse(input)))")
            // Saving for that output must round to the expected nanoseconds.
            expect(ChapterClock.saved(ns, output: output) == saved, "\(name): saved \(ChapterClock.saved(ns, output: output)), wanted \(saved)")
            // The editor always shows nine places (D-278); the 'shown' text is what the "saved as" note says is saved, or
            // the exact time when the case has alwaysNine set.
            // The editor's own display always uses nine places.
            expect(ChapterClock.shown(ns) == ChapterClock.label(ns, places: 9), "\(name): the editor shows nine places")
            // The text the 'saved as' note would show: nine places if the case says so, otherwise the places that output keeps.
            let savedText = nine ? ChapterClock.label(ns, places: 9)
                // Otherwise the places that output format keeps are used.
                : ChapterClock.label(saved, places: ChapterClock.savedPlaces(for: output))
            // It must equal the expected text.
            expect(savedText == shown, "\(name): saved text \(savedText), wanted \(shown)")
        }
        // The shared file must have at least 13 cases (guards against an emptied file).
        expect(cases.count >= 13, "the shared case file has its cases")
        // Places, and the typing rules of D-235 point 3: fewer digits fill from the left, a point or a comma both work.
        // MKV and the MP4 family keep nine decimal places.
        expect(ChapterClock.savedPlaces(for: "mkv") == 9 && ChapterClock.savedPlaces(for: "m4a") == 9, "nine saved places for MKV and MP4 family")
        // MP3, FLAC and Ogg keep three (milliseconds).
        expect(ChapterClock.savedPlaces(for: "mp3") == 3 && ChapterClock.savedPlaces(for: "flac") == 3
               && ChapterClock.savedPlaces(for: "ogg") == 3, "three saved places for MP3, FLAC and Ogg")
        // A time is shown to nine places whatever the output.
        expect(ChapterClock.shown(41_174_499_999) == "0:00:41.174499999", "the editor shows nine places for any output")
        // '0:41.5' is 41.5 s, and '0:41,1745' (comma) is 41.1745 s: fewer digits fill from the left.
        expect(ChapterClock.parse("0:41.5") == 41_500_000_000 && ChapterClock.parse("0:41,1745") == 41_174_500_000, "fewer digits fill from the left")
        // The rounding note says what is saved, and says nothing when nothing moves.
        // The MP3 note says milliseconds are kept and shows the rounded and the exact time.
        expect(ChapterClock.roundingNote(41_174_500_000, output: "mp3")
               == "MP3 files keep thousandths of a second, so this is saved as 0:00:41.175 (exactly 0:00:41.174500000).", "the MP3 note")
        // The MP4 note says 1/90,000 of a second is kept (the MP4 time scale).
        expect(ChapterClock.roundingNote(41_708_041_666, output: "mp4")
               == "MP4 files keep 1/90,000 of a second, so this is saved as 0:00:41.708044444 (exactly 0:00:41.708041666).", "the MP4 note")
        // No note when the time is already exact for the output.
        expect(ChapterClock.roundingNote(41_174_000_000, output: "mp3") == nil && ChapterClock.roundingNote(41_174_000_123, output: "mkv") == nil, "no note when nothing moves")
        // A long time must not overflow: 30 hours in the MP4 family is a whole number of ticks.
        // 30 hours in the MP4 family does not overflow the 64-bit arithmetic.
        expect(ChapterClock.saved(108_000_000_000_000, output: "mp4") == 108_000_000_000_000, "30 hours does not overflow")
        // The label function with nine places and with none.
        expect(ChapterClock.label(41_174_000_123, places: 9) == "0:00:41.174000123" && ChapterClock.label(41_174_000_123, places: 0) == "0:00:41", "label places")
    }

    /// Fixed checks that need no files: time text, time coding, unknown fields, editing, nesting, copying, ordered sets, moving, adopted times and what outputs cannot hold.
    static func rules() {
        // Times
        // Time text is cut to milliseconds by default.
        expect(ChapterClock.label(3_723_456_789_000) == "1:02:03.456", "label cuts to milliseconds")
        // Parse hours, minutes, seconds and milliseconds.
        expect(ChapterClock.parse("1:02:03.456") == 3_723_456_000_000, "parse h:mm:ss.mmm")
        // A comma works as the decimal mark. NOTE: the check's first comparison (value - 0) is the same as the second, so the 'or' adds nothing.
        expect(ChapterClock.parse("02:03,5") == 123_500_000_000 - 0 || ChapterClock.parse("02:03,5") == 123_500_000_000, "parse mm:ss with a comma")
        // Nine decimals are kept exactly.
        expect(ChapterClock.parse("0:00:01.123456789") == 1_123_456_789, "nine decimals")
        // Texts that must be refused: empty, no colon, minutes or seconds of 60 or more, a trailing point, ten decimals, a minus sign.
        for bad in ["", "1", "1:2", "1:60", "1:75:00", "a:bc", "1:02:03.", "1:02:03.1234567890", "-1:00"] {
            // Each of those must parse to nil.
            expect(ChapterClock.parse(bad) == nil, "refuses \(bad)")
        }
        // 75 minutes with no hours is allowed (75:30 means 1 h 15 min 30 s).
        expect(ChapterClock.parse("75:30") == 4_530_000_000_000, "minutes over 59 without hours")
        // Time coding
        // Three ways to say a time: nanoseconds, a frame number and milliseconds with a fraction.
        let times: [ChapterTime] = [.nanoseconds(1_500_000_000), .frame(7), .milliseconds(1250.5)]
        // Each must survive writing to JSON and reading back unchanged.
        for time in times {
            // Wrapped in an array because JSON fragments need a container.
            let data = try! JSONEncoder().encode([time])
            // Equal after the round trip.
            expect(try! JSONDecoder().decode([ChapterTime].self, from: data) == [time], "time round trip \(time)")
        }
        // A frame time is written as {"frame":3}.
        expect(String(decoding: try! JSONEncoder().encode(ChapterTime.frame(3)), as: UTF8.self) == "{\"frame\":3}", "frame form")
        // A time object with an unknown key is refused (decode fails, giving nil).
        expect((try? JSONDecoder().decode(ChapterTime.self, from: Data("{\"x\":1}".utf8))) == nil, "a bad time is refused")
        // Unknown fields travel
        // A document with fields this version does not know (future, newField, mystery, more, a country on a name) and a UID of the maximum 64-bit value.
        let text = "{\"origin\":\"mkv\",\"future\":[1,{\"a\":null}],\"editions\":[{\"uid\":18446744073709551615,\"newField\":true,"
            // Second part of the JSON text: one chapter with unknown members and an extra XML piece.
            + "\"chapters\":[{\"uid\":5,\"start\":0,\"end\":null,\"extra\":[\"<X/>\"],\"mystery\":\"m\","
            // Third part: the name with an unknown member, then the closing brackets.
            + "\"names\":[{\"name\":\"A\",\"language\":\"en\",\"country\":\"GB\",\"more\":1}],\"children\":[]}]}]}"
        // Decode it.
        let document = try! JSONDecoder().decode(ChapterDocument.self, from: Data(text.utf8))
        // A 64-bit UID survives (it is larger than a double can hold exactly).
        expect(document.editions[0].uid == UInt64.max, "a 64-bit UID survives")
        // Write it back.
        let again = String(decoding: try! JSONEncoder().encode(document), as: UTF8.self)
        // Every unknown field must still be present.
        for piece in ["\"future\"", "\"newField\"", "\"mystery\"", "\"more\"", "\"country\":\"GB\"", "18446744073709551615"] {
            // Check each one.
            expect(again.contains(piece), "keeps \(piece)")
        }
        // Read the written text again.
        let reread = try! JSONDecoder().decode(ChapterDocument.self, from: Data(again.utf8))
        // The second document equals the first and the chapter's extra XML is kept.
        expect(reread == document && reread.editions[0].chapters[0].extra == ["<X/>"], "decoding what was written gives the same document")
        // Editing
        // Editing: a new document.
        var doc = ChapterDocument()
        // Add the first set.
        let edition = doc.addEdition(at: 0)
        // The first set is the default and has a UID.
        expect(doc.editions[0].isDefault && doc.editions[0].uid != 0, "the first set is the default and has a UID")
        // Add a second set.
        doc.addEdition(at: 1)
        // Only one default: the second is not.
        expect(!doc.editions[1].isDefault, "only one default set")
        // A chapter at 2 s.
        let a = doc.makeChapter(start: .nanoseconds(2_000_000_000), name: "A")
        // A chapter at 1 s.
        let b = doc.makeChapter(start: .nanoseconds(1_000_000_000), name: "B")
        // Insert the 2 s chapter first.
        doc.insert(a, into: edition, at: 0)
        // Then the 1 s chapter after it.
        doc.insert(b, into: edition, at: 1)
        // Sort by start time.
        doc.sortByTime { $0.knownNanoseconds }
        // B (1 s) must now come before A (2 s).
        expect(doc.editions[0].chapters.map(\.firstName) == ["B", "A"], "sorted by time")
        // A sub-chapter for A.
        let sub = doc.makeChapter(start: .nanoseconds(2_100_000_000), name: "A1")
        // Insert it under the second top-level chapter (now A); the call returns where it went.
        let placed = doc.insert(sub, into: ChapterPath(edition: 0, chapter: [1]), at: 0)
        // The path is set 0, chapter 1, child 0.
        expect(placed == ChapterPath(edition: 0, chapter: [1, 0]), "sub-chapter path")
        // Three chapters in total.
        expect(doc.chapterCount == 3, "count")
        // Every path in the document is unique.
        expect(Set(doc.allPaths.map(\.id)).count == doc.allPaths.count, "paths are unique")
        // A chapter can be found by its UID.
        expect(doc.path(ofChapter: sub.uid) == ChapterPath(edition: 0, chapter: [1, 0]), "found by UID")
        // The nesting limit
        // The path of the deepest chapter so far, starting at the set itself.
        var deep = ChapterPath(edition: 0)
        // Keep inserting a chapter inside the previous one until the limit.
        for level in 0..<ChapterDocument.deepest {
            // A new chapter.
            let node = doc.makeChapter(start: .nanoseconds(0), name: "L\(level)")
            // Insert it one level down; stop when the model refuses.
            if let next = doc.insert(node, into: deep, at: 0) { deep = next } else { break }
        }
        // The nesting reached exactly the limit.
        expect(deep.depth == ChapterDocument.deepest, "nests to \(ChapterDocument.deepest) levels")
        // One more level is refused (nil).
        expect(doc.insert(doc.makeChapter(start: .nanoseconds(0), name: "x"), into: deep, at: 0) == nil, "one level too deep is refused")
        // Copy gets new UIDs; pasting a set never makes a second default
        // Copy a whole set.
        let clip = doc.copy(of: ChapterPath(edition: 0))
        // It is a set copy.
        if case .edition(let copy)? = clip {
            // The copy has a new UID and is not the default, so pasting never makes a second default.
            expect(copy.uid != doc.editions[0].uid && !copy.isDefault, "a copied set has a new UID and is not default")
            // The copied chapters have new UIDs, none used elsewhere in the document.
            expect(doc.usedUIDs.isDisjoint(with: Set(copy.chapters.map(\.uid))), "copied chapters have new UIDs")
        } else {
            // Anything else is a failure.
            expect(false, "copy of a set")
        }
        // A copy of an MP3 chapter loses the frame id (so it never takes the original's picture) but keeps its parts list
        // A document with one chapter carrying MP3 frame data.
        var framed = ChapterDocument()
        // Add a set.
        framed.addEdition(at: 0)
        // A chapter called Framed.
        var original = framed.makeChapter(start: .nanoseconds(0), name: "Framed")
        // It has an id3Element (the ID3 frame id, chp0).
        original.rest["id3Element"] = .string("chp0")
        // It has an id3 parts list naming the APIC (picture) frame.
        original.rest["id3"] = .array([.string("APIC")])
        // Insert it.
        framed.insert(original, into: ChapterPath(edition: 0), at: 0)
        // Copy that chapter.
        if case .chapter(let copied)? = framed.copy(of: ChapterPath(edition: 0, chapter: [0])) {
            // The copy has no frame id, so it cannot take over the original's picture.
            expect(copied.rest["id3Element"] == nil, "a copied chapter has no MP3 frame id")
            // But it keeps the parts list for the worker's checks.
            expect(copied.rest["id3"] == .array([.string("APIC")]), "a copied chapter keeps its parts list for the checks")
            // Work on a copy of the document.
            var target = framed
            // Paste the copy in.
            target.paste(.chapter(copied))
            // Two chapters now, and the original still has its frame id.
            expect(target.editions[0].chapters.count == 2 && target.editions[0].chapters[0].rest["id3Element"] != nil, "the original keeps its frame id")
        } else {
            // Anything else is a failure.
            expect(false, "copy of a framed chapter")
        }
        // An empty document.
        var other = ChapterDocument()
        // Paste the copied set into it.
        if let clip { other.paste(clip) }
        // It has one set and it is the default.
        expect(other.editions.count == 1 && other.editions[0].isDefault, "pasted into an empty list, it is the default")
        // A chapter copy.
        if let one = doc.copy(of: ChapterPath(edition: 0, chapter: [0])) {
            // An empty document.
            var empty = ChapterDocument()
            // Pasting a chapter creates a set for it.
            expect(empty.paste(one) != nil && empty.editions.count == 1, "a pasted chapter makes a set when there is none")
        }
        // Removing
        // Remove the default set from a copy of the document.
        var removing = doc
        // The removal works and the next set takes the default flag.
        expect(removing.remove(ChapterPath(edition: 0)) && removing.editions[0].isDefault, "removing the default hands the flag on")
        // A read-only set cannot be changed
        // A document with one set.
        var locked = ChapterDocument()
        // Add it.
        locked.addEdition(at: 0)
        // Mark it read-only.
        locked.editions[0].readOnly = true
        // It is not editable.
        expect(!locked.isEditable(ChapterPath(edition: 0)), "read-only")
        // Inserting into it is refused.
        expect(locked.insert(locked.makeChapter(start: .nanoseconds(0), name: "x"), into: ChapterPath(edition: 0), at: 0) == nil, "no insert into a read-only set")
        // Removing it is refused.
        expect(!locked.remove(ChapterPath(edition: 0)), "no removal of a read-only set")
        // Copying it is refused, since a copy would lose its links.
        expect(locked.copy(of: ChapterPath(edition: 0)) == nil, "a read-only set is never copied (the copy would lose its links)")
        // An ordered set (D-238): it keeps its stored order, its copy stays ordered, and its chapters can be moved
        // An ordered set (D-238).
        var playlist = ChapterDocument()
        // Add a set.
        playlist.addEdition(at: 0)
        // Mark it ordered.
        playlist.editions[0].ordered = true
        // A chapter at 5 s called Late.
        let late = playlist.makeChapter(start: .nanoseconds(5_000_000_000), name: "Late")
        // A chapter at 1 s called Early.
        let early = playlist.makeChapter(start: .nanoseconds(1_000_000_000), name: "Early")
        // Insert Late first.
        playlist.insert(late, into: ChapterPath(edition: 0), at: 0)
        // Then Early.
        playlist.insert(early, into: ChapterPath(edition: 0), at: 1)
        // Sort by time.
        playlist.sortByTime { $0.knownNanoseconds }
        // An ordered set is not sorted: order is Late, Early.
        expect(playlist.editions[0].chapters.map(\.firstName) == ["Late", "Early"], "an ordered set is never sorted by time")
        // Copy the ordered set.
        if case .edition(let twin)? = playlist.copy(of: ChapterPath(edition: 0)) {
            // The copy is ordered and editable.
            expect(twin.ordered && !twin.readOnly, "the copy of an ordered set stays ordered and editable")
            // The copy keeps the order.
            expect(twin.chapters.map(\.firstName) == ["Late", "Early"], "the copy keeps the stored order")
        } else {
            // Anything else is a failure.
            expect(false, "copy of an ordered set")
        }
        // Moving the second chapter up works and returns its new place.
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [1]), by: -1) == ChapterPath(edition: 0, chapter: [0]), "Move Up in an ordered set")
        // The chapters swapped.
        expect(playlist.editions[0].chapters.map(\.firstName) == ["Early", "Late"], "the chapters changed places")
        // The first chapter cannot move up.
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [0]), by: -1) == nil, "the first chapter cannot move up")
        // The last chapter cannot move down.
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [1]), by: 1) == nil, "the last chapter cannot move down")
        // A chapter to nest.
        let nested = playlist.makeChapter(start: .nanoseconds(0), name: "Inner")
        // Nest it in the first chapter.
        playlist.insert(nested, into: ChapterPath(edition: 0, chapter: [0]), at: 0)
        // A second nested chapter.
        playlist.insert(playlist.makeChapter(start: .nanoseconds(1), name: "Inner2"), into: ChapterPath(edition: 0, chapter: [0]), at: 1)
        // A nested chapter moves up too.
        expect(playlist.moveChapter(ChapterPath(edition: 0, chapter: [0, 1]), by: -1) == ChapterPath(edition: 0, chapter: [0, 0]), "a nested chapter moves too")
        // The nested chapter is in its new place.
        expect(playlist.chapter(at: ChapterPath(edition: 0, chapter: [0, 0]))?.firstName == "Inner2", "the nested chapter moved")
        // A simple (not ordered) set.
        var simple = ChapterDocument()
        // Add it.
        simple.addEdition(at: 0)
        // A chapter One.
        simple.insert(simple.makeChapter(start: .nanoseconds(0), name: "One"), into: ChapterPath(edition: 0), at: 0)
        // A chapter Two.
        simple.insert(simple.makeChapter(start: .nanoseconds(1), name: "Two"), into: ChapterPath(edition: 0), at: 1)
        // Moving a chapter in a simple set is refused, because order follows time.
        expect(simple.moveChapter(ChapterPath(edition: 0, chapter: [1]), by: -1) == nil, "a simple set stays in time order, so no chapter moves")
        // Times taken from a checked reply
        // A copy of the document.
        var pending = doc
        // Give the first chapter a frame time.
        pending.update(ChapterPath(edition: 0, chapter: [0])) { $0.start = .frame(4) }
        // Another copy.
        var exact = pending
        // Give it an exact time of 0.16 s.
        exact.update(ChapterPath(edition: 0, chapter: [0])) { $0.start = .nanoseconds(160_000_000) }
        // Taking times from the exact copy gives the first chapter the exact time.
        expect(pending.takingTimes(from: exact)?.chapter(at: ChapterPath(edition: 0, chapter: [0]))?.start == .nanoseconds(160_000_000), "times adopted")
        // A differently shaped document is not adopted (nil).
        expect(pending.takingTimes(from: ChapterDocument()) == nil, "a differently shaped reply is not adopted")
        // What an output cannot hold
        // MP4 cannot hold a second set, so it is left out.
        expect(ChapterOutput.leftOut(doc, ChapterPath(edition: 1), output: "mp4") != nil, "second set is left out of MP4")
        // MOV cannot hold a sub-chapter.
        expect(ChapterOutput.leftOut(doc, ChapterPath(edition: 0, chapter: [1, 0]), output: "mov") != nil, "sub-chapter left out of MOV")
        // MKV keeps it.
        expect(ChapterOutput.leftOut(doc, ChapterPath(edition: 0, chapter: [1, 0]), output: "mkv") == nil, "kept in MKV")
        // Format names map to the worker's names (M4B is an m4a-family file).
        expect(ChapterOutput.workerName(forFormat: "MP4") == "mp4" && ChapterOutput.workerName(forFormat: "M4B") == "m4a", "worker names")
    }

    // MARK: Generate Edition from Chapter Filter (#392)

    /// Fixed checks of the rule tree, the built-in preset and the clock of an ordered set, with no window and no worker.
    static func editionRules() {
        // A group with a nested group and every kind of condition survives a write and a read unchanged.
        // A length condition.
        var length = EditionRule(kind: .length)
        // At most.
        length.op = "atMost"
        // A number just over 90 s in nanoseconds.
        length.number = 90_000_000_001
        // A hidden-flag condition.
        var flagged = EditionRule(kind: .hidden)
        // It is false.
        flagged.flag = false
        // A start-time range condition.
        var range = EditionRule(kind: .start)
        // From 5.
        range.from = 5
        // To just over 6000 s.
        range.to = 6_000_000_000_001
        // A name condition.
        var named = EditionRule(kind: .name)
        // A regular expression.
        named.op = "regex"
        // Matches titles starting 'Song ' and a number.
        named.text = "^Song [0-9]+"
        // Case sensitive.
        named.caseSensitive = true
        // For English and French names.
        named.languages = ["en", "fr"]
        // A skip-type condition.
        var skipped = EditionRule(kind: .skipType)
        // It is not.
        skipped.op = "isNot"
        // The type number 2.
        skipped.number = 2
        // A group of all: the name, a not group of length and flag, the range, the skip, and a depth condition.
        let tree = EditionRule(group: .all, items: [named, EditionRule(group: .not, items: [length, flagged]), range, skipped, EditionRule(kind: .depth)])
        // Write it as JSON.
        let data = try! JSONEncoder().encode(tree)
        // Read it back.
        let again = try! JSONDecoder().decode(EditionRule.self, from: data)
        // It equals the original.
        expect(again == tree, "a rule tree written and read is the same tree")
        // Eight nodes in all (groups count too).
        expect(tree.nodeCount == 8, "the tree holds eight nodes")
        // The JSON has the worker's key names, and only the fields a kind uses.
        // The JSON as a dictionary.
        let object = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
        // Its items list.
        let items = object["items"] as! [[String: Any]]
        // A group is written with 'op' and 'items' and no 'kind'.
        expect(object["op"] as? String == "all" && object["kind"] == nil, "a group is op and items")
        // A name condition has just those fields.
        expect(Set(items[0].keys) == ["kind", "op", "text", "caseSensitive", "languages"], "a name condition's fields")
        // A start condition has just those fields.
        expect(Set(items[2].keys) == ["kind", "op", "from", "to"], "a start condition's fields")
        // A flag condition holds a boolean value.
        expect((items[1]["items"] as! [[String: Any]])[1]["value"] as? Bool == false, "a flag condition's value is a boolean")
        // A length is held as whole nanoseconds.
        expect((items[1]["items"] as! [[String: Any]])[0]["value"] as? Int == 90_000_000_001, "a length is whole nanoseconds")
        // A group with an unknown joining word, or a condition of an unknown kind, is refused.
        // An unknown group word is refused.
        expect((try? JSONDecoder().decode(EditionRule.self, from: Data(#"{"op":"xor","items":[]}"#.utf8))) == nil, "an unknown group word is refused")
        // An unknown kind is refused.
        expect((try? JSONDecoder().decode(EditionRule.self, from: Data(#"{"kind":"colour","op":"is"}"#.utf8))) == nil, "an unknown kind is refused")
        // The tests each kind offers are never empty for the kinds that have a choice.
        // For the kinds that offer a choice of test...
        for kind in EditionRule.Kind.allCases where ![.hidden, .enabled, .start].contains(kind) {
            // ...the list of tests is not empty.
            expect(!EditionRule.operations(for: kind).isEmpty, "the \(kind) kind offers a test")
        }
        // The built-in preset: one condition for the music note, and three with the extra symbols on.
        // The Songs preset has one rule, or three with the extra symbols on.
        expect(EditionPreset.songs().rules.items.count == 1 && EditionPreset.songs(extraSymbols: true).rules.items.count == 3, "the preset's symbols")
        // That one rule looks for the music note character U+266B.
        expect(EditionPreset.songs().rules.items[0].text == "\u{266B}", "the preset looks for U+266B")
        // The clock of an ordered set: leaves play, a chapter with no end plays nothing, a parent starts where its first leaf does.
        // An empty document.
        var document = ChapterDocument()
        // Add a set.
        document.addEdition(at: 0)
        // Make it ordered.
        document.editions[0].ordered = true
        /// Helper: a chapter with a start, end and name.
        func chapter(_ start: Int64, _ end: Int64?, _ name: String) -> Chapter {
            // A new chapter.
            var made = Chapter()
            // Start.
            made.start = .nanoseconds(start)
            // End (optional).
            made.end = end.map { .nanoseconds($0) }
            // Name.
            made.names = [ChapterName(name: name)]
            // Return it.
            return made
        }
        // A parent chapter with two children.
        var parent = chapter(100, 400, "Parent")
        // The children play 50 and 100 units.
        parent.children = [chapter(100, 150, "A"), chapter(300, 400, "B")]
        // Three top-level chapters: 500 long, the parent, and one with no end.
        document.editions[0].chapters = [chapter(1_000, 1_500, "One"), parent, chapter(5_000, nil, "No end")]
        // Ask for the play clock of the set.
        let clock = document.orderedTimeline(of: 0) { $0.knownNanoseconds }!
        // Each chapter starts at the total of what plays before it: 0, 500, 500 (first child) and 550 (second child).
        expect(clock.starts[[0]] == 0 && clock.starts[[1]] == 500 && clock.starts[[1, 0]] == 500 && clock.starts[[1, 1]] == 550, "chapters play at the sum of what comes before")
        // The last starts at 650 and, having no end, adds nothing, so the total is 650.
        expect(clock.starts[[2]] == 650 && clock.total == 650, "a chapter with no end adds nothing")
        // The total is flagged as possibly short.
        expect(!clock.complete, "a chapter with no end marks the total as possibly short")
        // Make the set not ordered.
        document.editions[0].ordered = false
        // A set that is not ordered has no clock.
        expect(document.orderedTimeline(of: 0) { $0.knownNanoseconds } == nil, "a set that is not ordered has no clock")
        // A set that does not exist has no clock.
        expect(document.orderedTimeline(of: 4) { $0.knownNanoseconds } == nil, "a set that does not exist has no clock")
    }

    /// The built-in preset as the app writes it, and the worker's presets read and written back: both must be the same JSON.
    static func presets(_ path: String) {
        // The worker's `builtin_presets()` is {"songs": {...}}; decode each preset and write it back.
        // Read the worker's presets.
        let workers = try! JSONDecoder().decode([String: EditionPreset].self, from: read(path))
        // The Songs preset in the app must equal the worker's.
        expect(workers["songs"] == EditionPreset.songs(), "the app's Songs preset equals the worker's")
        /// Print both in one object so the test can compare them with the worker's own JSON.
        /// A small type to print both presets together.
        struct Both: Encodable { var app: EditionPreset; var worker: [String: EditionPreset] }
        // Print them for the calling test to compare.
        show(Both(app: EditionPreset.songs(), worker: workers))
    }

    /// The job the sheet sends for the Songs preset on a document: the Songs rules, the outermost strategy, one hand
    /// override (to include chapter UID 103), and the default names.
    static func filterJob(_ path: String) {
        // Read the document.
        let document = try! JSONDecoder().decode(ChapterDocument.self, from: read(path))
        // The Songs preset.
        let preset = EditionPreset.songs()
        // A request with its rules.
        var request = EditionFilterRequest(rules: preset.rules)
        // Source set 0.
        request.source = 0
        // The preset's strategy.
        request.strategy = preset.strategy
        // The preset's inner-cut choice.
        request.cutInner = preset.cutInner
        // One hand override: include chapter 103.
        request.overrides = ["103": "include"]
        // Name for the new set.
        request.names = [ChapterName(name: "Songs Only", language: "en")]
        // Print the job with a 899.96 s duration.
        show(EditionFilterJob(document: document, request: request, source: nil, duration: 899_960_000_000))
    }

    /// What the app reads from a --generate-edition reply: the preview written back (it must equal the worker's), the set's
    /// chapter count, the problem codes and whether the set is ordered and not default.
    static func filterReply(_ path: String) {
        // Decode the reply.
        let reply = try! JSONDecoder().decode(EditionFilterReply.self, from: read(path))
        /// The facts to print.
        struct Seen: Encodable {
            // The preview of the edition the worker made.
            var preview: EditionPreview
            // How many chapters it holds.
            var chapters: Int
            // Whether it is an ordered edition.
            var ordered: Bool
            // Whether it carries the default flag.
            var isDefault: Bool
            // The problems found, as text.
            var problems: [String]
            // The unique id of its first chapter.
            var firstUID: UInt64
        }
        // Print the preview, chapter count (-1 if no set), ordered flag, default flag, problem codes and first chapter UID.
        show(Seen(preview: reply.preview, chapters: reply.edition?.chapters.count ?? -1, ordered: reply.edition?.ordered ?? false,
                  isDefault: reply.edition?.isDefault ?? true, problems: reply.problems.map(\.code), firstUID: reply.edition?.chapters.first?.uid ?? 0))
    }
}
