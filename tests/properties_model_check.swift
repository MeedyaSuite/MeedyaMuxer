// Runs the rules of src/apple/PropertiesModel.swift without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/PropertiesModel.swift by tests/test_properties_view.py. Arguments: the folder of stored cases
// (tests/fixtures/properties), and "write" to rewrite the stored text reports. Prints "FAIL ..." for each wrong answer and
// "PASSED" at the end.

// Why Swift: PropertiesModel is the Swift model behind the Properties window: it decodes the JSON the worker writes
// (schema version 1), filters facts by detail level and search, marks where sources disagree, and writes text and JSON
// reports. The stored cases in tests/fixtures/properties hold the JSON and the expected text reports ("golden files").
// Run with "write" as the second argument to regenerate the golden reports (a deliberate act; review the diff).
import Foundation  // Foundation supplies JSONDecoder, Data, URL and SystemRandomNumberGenerator.

// Program entry point.
@main
/// Protects the model rules: level counts grow, search ignores case and accents, difference filtering, nothing lost,
/// golden reports unchanged, JSON round trip, scan results merged into the right track, and decoding that survives damage.
struct PropertiesModelCheck {
    // Set by the first wrong answer; decides the exit status.
    static var failed = false

    /// Records one assertion: prints "FAIL <what>" and flags the run as failed when ok is false.
    static func expect(_ ok: Bool, _ what: String) {
        // Print the failure only when the condition is false.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Reads and decodes <folder>/<name>/expected.json.
    static func load(_ folder: URL, _ name: String) throws -> PropertiesModel {
        // Read expected.json from the named case folder and decode it with the app's own decoder.
        try PropertiesModel.decode(Data(contentsOf: folder.appendingPathComponent(name).appendingPathComponent("expected.json")))
    }

    /// Total number of facts across all sections and groups.
    static func count(_ sections: [PropSection]) -> Int { sections.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.facts.count } } }

    /// Runs every group of checks against the three stored cases and the damage tests.
    static func main() throws {
        // Argument 1 is the folder of stored cases.
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        // True when the second argument is "write": golden reports are then rewritten instead of only compared.
        let writing = CommandLine.arguments.count > 2 && CommandLine.arguments[2] == "write"
        // The three stored cases: an HDR10 MKV, an MKV with language data and an HLG MP4.
        for name in ["mkv_hdr10", "mkv_lang", "mp4_hlg"] {
            // Decode this case.
            let model = try load(folder, name)
            // Schema version 1 with at least one section.
            expect(model.schema == 1 && !model.sections.isEmpty, "\(name) decodes")
            // Fact counts at each level.
            let key = count(model.visible(level: .key)), standard = count(model.visible(level: .standard)),
                // Count facts at the Everything level.
                everything = count(model.visible(level: .everything))
            // Print the counts for people reading the log.
            print("DECODED \(name) key \(key) standard \(standard) everything \(everything)")
            // Each level must show strictly more than the one before.
            expect(key > 0 && key < standard && standard < everything, "\(name) levels grow: \(key) \(standard) \(everything)")
            // Key level must contain only key-ranked facts (rank 0).
            for section in model.visible(level: .key) {
                // Each fact at Key level must have rank 0.
                for group in section.groups { for fact in group.facts { expect(PropertiesLevel.rank(of: fact.level) == 0, "key level holds only key facts: \(fact.id)") } }
            }
            // Search ignores case and accents and opens only what matches.
            let english = model.matchCount(level: .standard, search: "english")
            // Upper-case search must find the same number of matches.
            expect(english == model.matchCount(level: .standard, search: "ENGLISH"), "search ignores case")
            // fold() lowercases and strips accents for matching.
            expect(PropertiesModel.fold("Café") == PropertiesModel.fold("cafe"), "search ignores accents")
            // A search for nonsense matches nothing.
            expect(model.matchCount(level: .standard, search: "zzzz-not-there") == 0, "no match is zero")
            // An empty search matches everything at the level.
            expect(model.matchCount(level: .standard, search: "") >= standard, "empty search shows everything at the level")
            // Only where sources differ.
            let differing = model.visible(level: .everything, show: .differences)
            // The number of facts shown must equal the number of difference marks the model counted.
            expect(count(differing) == model.differenceCount, "\(name) only-differences count equals the marks")
            // Every fact in the differences-only view must carry a difference mark.
            for section in differing { for group in section.groups { for fact in group.facts { expect(fact.differs != nil, "only differences: \(fact.id)") } } }
            // A fact is never lost by the model: every fact in the source is in the Everything view.
            let total = model.sections.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.facts.count } }
            // The Everything view must hold every fact in the model.
            expect(total == everything, "\(name) everything shows all \(total) facts, not \(everything)")
            // The text report, kept as a golden file.
            // Golden-file check of the text report at each level, with a fixed version and date so the text is repeatable.
            for level in PropertiesLevel.allCases {
                // Build the text report at this level, with a fixed version and date so the golden file stays the same.
                let text = model.reportText(level: level, appVersion: "0.24.0 (build test)", date: "2026-12-06 12:00")
                // Short file-name part for this level.
                let slug = level == .key ? "key" : level == .standard ? "standard" : "everything"
                // Path of the stored report.
                let stored = folder.appendingPathComponent(name).appendingPathComponent("report-\(slug).txt")
                // In write mode, save the generated text as the new golden file (an explicit act).
                if writing { try text.write(to: stored, atomically: true, encoding: .utf8) }
                // A missing golden file reads as empty, so the comparison below then fails.
                let expected = (try? String(contentsOf: stored, encoding: .utf8)) ?? ""
                // The generated text must match the stored report.
                expect(text == expected, "\(name) text report at \(level.rawValue) matches \(stored.lastPathComponent)")
                // Every report starts with the same heading.
                expect(text.hasPrefix("MeedyaMuxer file properties"), "report heading")
                // U+202E is the right-to-left override character; a report must not contain it because it can disguise file names.
                expect(!text.contains("\u{202e}"), "no text direction override in a report")
            }
            // The Key report and the Everything report.
            let key_text = model.reportText(level: .key), everything_text = model.reportText(level: .everything)
            // The Key report must not mention an Everything-level fact.
            expect(!key_text.contains("Setup data hash"), "key report leaves out everything-level facts")
            // The HLG MP4 case has no setup data hash, so it is exempt.
            expect(everything_text.contains("Setup data hash") || name == "mp4_hlg", "everything report has them (\(name))")
            // The JSON export decodes back to the same model.
            let again = try PropertiesModel.decode(model.jsonExport())
            // The re-decoded model must equal the original.
            expect(again == model, "\(name) JSON export round-trips")
            // The status line must name FFprobe, one of the sources.
            expect(model.statusLine().contains("FFprobe"), "status line names sources")
            // Every source's state must be one of the known words.
            for source in model.sources { expect(["done", "failed", "timedOut", "notRun", "missing", "running"].contains(source.state), "state \(source.state)") }
        }

        // Sources that differ are spoken and listed.
        let lang = try load(folder, "mkv_lang")
        // Facts whose sources disagree have a difference mark.
        let differing = lang.sections.flatMap(\.groups).flatMap(\.facts).filter { $0.differs != nil }
        // The audio language fact must be spoken as having sources that differ.
        expect(differing.contains { $0.id == "audio.language" && $0.spoken.hasSuffix("sources differ") }, "difference is spoken")
        // The text report must also list sources that differ.
        expect(lang.reportText(level: .standard).contains("sources differ"), "report lists differences")

        // Notices and the raw views.
        let hdr = try load(folder, "mkv_hdr10")
        // The file name was decoded.
        expect(hdr.fileName == "mkv_hdr10.bin", "file name decoded: \(hdr.fileName)")
        // The raw FFprobe view has text, or the model says the JSON was kept.
        expect(!hdr.ffprobeText.isEmpty || hdr.raw["ffprobeJSON"] == .bool(true), "raw view text")

        // Whole-file measurements are put into the right track and checked.
        // A made-up scan result: one loudness fact for stream 1 and one whole-file measurement. (This is a multi-line string literal, so no comment can go inside it.)
        let scan = """
        {"stage": "loudness", "sections": [{"streamIndex": 1, "group": "Loudness and peaks", "facts": [
          {"id": "loudness.true_peak", "label": "True peak", "value": "0.5 dBFS", "number": 0.5, "level": "standard"}]},
          {"streamIndex": "file", "group": "Measured across the whole file", "facts": [
          {"id": "scan.duration", "label": "Measured duration", "value": "0:00:09.000", "number": 9.0}]}]}
        """
        // Decode that JSON into the scan document type.
        let document = try JSONDecoder().decode(PropScanDocument.self, from: Data(scan.utf8))
        // Merge the scan into the HDR model.
        let measured = hdr.applying(scan: [document])
        // Find the track with stream index 1.
        let stream = measured.sections.first { $0.streamIndex == 1 }
        // The loudness group must be in stream 1, built from the scan source.
        expect(stream?.groups.contains { $0.title == "Loudness and peaks" && $0.facts.first?.sources == ["scan"] } == true, "loudness group in stream 1")
        // A true peak above zero must produce a notice mentioning clipping.
        expect(measured.notices.contains { $0.text.contains("clip") }, "true peak notice")
        // The measured duration must produce a notice about duration.
        expect(measured.notices.contains { $0.text.contains("duration") }, "duration notice")
        // Applying the same scan again must replace the notice, not repeat it.
        expect(measured.applying(scan: [document]).notices.filter { $0.text.contains("clip") }.count == 1, "measuring again replaces, never repeats")
        // A file-level group must exist for whole-file measurements.
        expect(measured.sections.first { $0.id == "file" }?.groups.contains { $0.title == "Measured across the whole file" } == true, "file-level group")

        // Newer schema, damaged JSON and missing fields never crash.
        expect((try? PropertiesModel.decode(Data(#"{"schema": 2}"#.utf8))) == nil, "a newer schema is refused in words")
        // Damaged JSON must be an error, not a crash.
        expect((try? PropertiesModel.decode(Data("{ nope".utf8))) == nil, "damaged JSON is an error, not a crash")
        // An empty JSON object must still decode.
        let bare = try PropertiesModel.decode(Data("{}".utf8))
        // An empty model must still produce a report.
        expect(bare.sections.isEmpty && bare.reportText(level: .standard).contains("MeedyaMuxer"), "an empty model still reports")
        // Wrong types for known fields (a number as an id, a string as a list, null in a list) must decode as empty values, not throw.
        let odd = try PropertiesModel.decode(Data(#"{"sections": [{"id": 5, "groups": "x", "badges": [1]}], "sources": [null], "notices": [{"text": 4}]}"#.utf8))
        // One section is made from the odd input.
        expect(odd.sections.count == 1, "odd field types decode as empty values")

        // Random damage to a real model must give a model or an error, never a crash.
        // Fuzz test: take the real JSON and overwrite 1 to 20 random bytes, 200 times. Each result must either decode (and then be usable) or give an error; a crash fails the run.
        let original = try Data(contentsOf: folder.appendingPathComponent("mkv_hdr10").appendingPathComponent("expected.json"))
        // The system's random number generator.
        var generator = SystemRandomNumberGenerator()
        // Counts how many damaged copies still decoded.
        var decoded = 0
        // Two hundred rounds.
        for _ in 0..<200 {
            // Take the original bytes as an array.
            var bytes = [UInt8](original)
            // Replace 1 to 20 random bytes with random values.
            for _ in 0..<Int.random(in: 1...20, using: &generator) { bytes[Int.random(in: 0..<bytes.count, using: &generator)] = UInt8.random(in: 0...255, using: &generator) }
            // A decoded model must be usable.
            if let model = try? PropertiesModel.decode(Data(bytes)) {
                // Count it.
                decoded += 1
                // Make its full report.
                _ = model.reportText(level: .everything)
                // Filter it by a search.
                _ = model.visible(level: .standard, search: "e")
            }
        }
        // The count is printed for information only; it is not asserted.
        print("DECODED-AFTER-DAMAGE \(decoded) of 200")

        // Final line for the Python test.
        print(failed ? "FAILED" : "PASSED")
        // Exit status 1 on any failure.
        if failed { exit(1) }
    }
}
