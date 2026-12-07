// Runs the rules of src/PropertiesModel.swift without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/PropertiesModel.swift by tests/test_properties_view.py. Arguments: the folder of stored cases
// (tests/fixtures/properties), and "write" to rewrite the stored text reports. Prints "FAIL ..." for each wrong answer and
// "PASSED" at the end.

import Foundation

@main
struct PropertiesModelCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func load(_ folder: URL, _ name: String) throws -> PropertiesModel {
        try PropertiesModel.decode(Data(contentsOf: folder.appendingPathComponent(name).appendingPathComponent("expected.json")))
    }

    static func count(_ sections: [PropSection]) -> Int { sections.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.facts.count } } }

    static func main() throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        let writing = CommandLine.arguments.count > 2 && CommandLine.arguments[2] == "write"
        for name in ["mkv_hdr10", "mkv_lang", "mp4_hlg"] {
            let model = try load(folder, name)
            expect(model.schema == 1 && !model.sections.isEmpty, "\(name) decodes")
            let key = count(model.visible(level: .key)), standard = count(model.visible(level: .standard)),
                everything = count(model.visible(level: .everything))
            print("DECODED \(name) key \(key) standard \(standard) everything \(everything)")
            expect(key > 0 && key < standard && standard < everything, "\(name) levels grow: \(key) \(standard) \(everything)")
            for section in model.visible(level: .key) {
                for group in section.groups { for fact in group.facts { expect(PropertiesLevel.rank(of: fact.level) == 0, "key level holds only key facts: \(fact.id)") } }
            }
            // Search ignores case and accents and opens only what matches.
            let english = model.matchCount(level: .standard, search: "english")
            expect(english == model.matchCount(level: .standard, search: "ENGLISH"), "search ignores case")
            expect(PropertiesModel.fold("Café") == PropertiesModel.fold("cafe"), "search ignores accents")
            expect(model.matchCount(level: .standard, search: "zzzz-not-there") == 0, "no match is zero")
            expect(model.matchCount(level: .standard, search: "") >= standard, "empty search shows everything at the level")
            // Only where sources differ.
            let differing = model.visible(level: .everything, show: .differences)
            expect(count(differing) == model.differenceCount, "\(name) only-differences count equals the marks")
            for section in differing { for group in section.groups { for fact in group.facts { expect(fact.differs != nil, "only differences: \(fact.id)") } } }
            // A fact is never lost by the model: every fact in the source is in the Everything view.
            let total = model.sections.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.facts.count } }
            expect(total == everything, "\(name) everything shows all \(total) facts, not \(everything)")
            // The text report, kept as a golden file.
            for level in PropertiesLevel.allCases {
                let text = model.reportText(level: level, appVersion: "0.24.0 (build test)", date: "2026-12-06 12:00")
                let slug = level == .key ? "key" : level == .standard ? "standard" : "everything"
                let stored = folder.appendingPathComponent(name).appendingPathComponent("report-\(slug).txt")
                if writing { try text.write(to: stored, atomically: true, encoding: .utf8) }
                let expected = (try? String(contentsOf: stored, encoding: .utf8)) ?? ""
                expect(text == expected, "\(name) text report at \(level.rawValue) matches \(stored.lastPathComponent)")
                expect(text.hasPrefix("MeedyaMuxer file properties"), "report heading")
                expect(!text.contains("\u{202e}"), "no text direction override in a report")
            }
            let key_text = model.reportText(level: .key), everything_text = model.reportText(level: .everything)
            expect(!key_text.contains("Setup data hash"), "key report leaves out everything-level facts")
            expect(everything_text.contains("Setup data hash") || name == "mp4_hlg", "everything report has them (\(name))")
            // The JSON export decodes back to the same model.
            let again = try PropertiesModel.decode(model.jsonExport())
            expect(again == model, "\(name) JSON export round-trips")
            expect(model.statusLine().contains("FFprobe"), "status line names sources")
            for source in model.sources { expect(["done", "failed", "timedOut", "notRun", "missing", "running"].contains(source.state), "state \(source.state)") }
        }

        // Sources that differ are spoken and listed.
        let lang = try load(folder, "mkv_lang")
        let differing = lang.sections.flatMap(\.groups).flatMap(\.facts).filter { $0.differs != nil }
        expect(differing.contains { $0.id == "audio.language" && $0.spoken.hasSuffix("sources differ") }, "difference is spoken")
        expect(lang.reportText(level: .standard).contains("sources differ"), "report lists differences")

        // Notices and the raw views.
        let hdr = try load(folder, "mkv_hdr10")
        expect(hdr.fileName == "mkv_hdr10.bin", "file name decoded: \(hdr.fileName)")
        expect(!hdr.ffprobeText.isEmpty || hdr.raw["ffprobeJSON"] == .bool(true), "raw view text")

        // Whole-file measurements are put into the right track and checked.
        let scan = """
        {"stage": "loudness", "sections": [{"streamIndex": 1, "group": "Loudness and peaks", "facts": [
          {"id": "loudness.true_peak", "label": "True peak", "value": "0.5 dBFS", "number": 0.5, "level": "standard"}]},
          {"streamIndex": "file", "group": "Measured across the whole file", "facts": [
          {"id": "scan.duration", "label": "Measured duration", "value": "0:00:09.000", "number": 9.0}]}]}
        """
        let document = try JSONDecoder().decode(PropScanDocument.self, from: Data(scan.utf8))
        let measured = hdr.applying(scan: [document])
        let stream = measured.sections.first { $0.streamIndex == 1 }
        expect(stream?.groups.contains { $0.title == "Loudness and peaks" && $0.facts.first?.sources == ["scan"] } == true, "loudness group in stream 1")
        expect(measured.notices.contains { $0.text.contains("clip") }, "true peak notice")
        expect(measured.notices.contains { $0.text.contains("duration") }, "duration notice")
        expect(measured.applying(scan: [document]).notices.filter { $0.text.contains("clip") }.count == 1, "measuring again replaces, never repeats")
        expect(measured.sections.first { $0.id == "file" }?.groups.contains { $0.title == "Measured across the whole file" } == true, "file-level group")

        // Newer schema, damaged JSON and missing fields never crash.
        expect((try? PropertiesModel.decode(Data(#"{"schema": 2}"#.utf8))) == nil, "a newer schema is refused in words")
        expect((try? PropertiesModel.decode(Data("{ nope".utf8))) == nil, "damaged JSON is an error, not a crash")
        let bare = try PropertiesModel.decode(Data("{}".utf8))
        expect(bare.sections.isEmpty && bare.reportText(level: .standard).contains("MeedyaMuxer"), "an empty model still reports")
        let odd = try PropertiesModel.decode(Data(#"{"sections": [{"id": 5, "groups": "x", "badges": [1]}], "sources": [null], "notices": [{"text": 4}]}"#.utf8))
        expect(odd.sections.count == 1, "odd field types decode as empty values")

        // Random damage to a real model must give a model or an error, never a crash.
        let original = try Data(contentsOf: folder.appendingPathComponent("mkv_hdr10").appendingPathComponent("expected.json"))
        var generator = SystemRandomNumberGenerator()
        var decoded = 0
        for _ in 0..<200 {
            var bytes = [UInt8](original)
            for _ in 0..<Int.random(in: 1...20, using: &generator) { bytes[Int.random(in: 0..<bytes.count, using: &generator)] = UInt8.random(in: 0...255, using: &generator) }
            if let model = try? PropertiesModel.decode(Data(bytes)) {
                decoded += 1
                _ = model.reportText(level: .everything)
                _ = model.visible(level: .standard, search: "e")
            }
        }
        print("DECODED-AFTER-DAMAGE \(decoded) of 200")

        print(failed ? "FAILED" : "PASSED")
        if failed { exit(1) }
    }
}
