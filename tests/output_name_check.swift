// Runs the rules of src/OutputName.swift against the shared table, without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/OutputName.swift, src/SettingsStore.swift and tests/memory_settings.swift by test_output_names.py,
// which passes tests/output_name_cases.json and a scratch folder. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

@main
struct OutputNameCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() throws {
        let data = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
        let table = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        for item in table["names"] as! [[String: Any]] {
            let found = OutputNameRules.problems(item["name"] as! String, folder: item["folder"] as! String,
                                                 derived: item["derived"] as! [String], fat: item["fat"] as! Bool)
            expect(!found.errors.isEmpty == (item["errors"] as! Bool), "\(item["label"]!): errors \(found.errors)")
            expect(!found.warnings.isEmpty == (item["warning"] as! Bool), "\(item["label"]!): warnings \(found.warnings)")
        }
        for pair in table["keys"] as! [[Any]] {
            let same = OutputNameRules.key(pair[0] as! String) == OutputNameRules.key(pair[1] as! String)
            expect(same == (pair[2] as! Bool), "keys of \(pair[0]) and \(pair[1])")
        }

        // Patterns: safe defaults, a saved one that works is used, one that cannot work is not.
        let store = MemorySettings()
        let defaults = OutputWorkflow.allCases.map { $0.pattern(in: store) }
        expect(defaults == ["{name}_joined", "{name}_remux", "{name}", "{name}", "{name}_trimmed"], "defaults \(defaults)")
        store.set("{name} - mine", forKey: OutputWorkflow.join.settingsKey)
        expect(OutputWorkflow.join.pattern(in: store) == "{name} - mine", "a saved pattern is used")
        for bad in ["fixed", "{name}/x", "a:{name}", ""] {
            expect(OutputWorkflow.patternProblem(bad) != nil, "pattern \(bad) is refused")
            store.set(bad, forKey: OutputWorkflow.join.settingsKey)
            expect(OutputWorkflow.join.pattern(in: store) == "{name}_joined", "a bad saved pattern gives the default")
        }

        // The extension follows the format and keeps the typed part, typed with or without the extension.
        let folder = URL(fileURLWithPath: CommandLine.arguments[2])
        let free: (String) -> Bool = { _ in false }
        for ext in ["mkv", "mp4", "mov"] {
            let typed = OutputNamer.typedPlan("Evening at home", extension: ext, folder: folder.path, taken: free)
            expect(typed.name == "Evening at home.\(ext)" && typed.canUse, "typed part kept for \(ext)")
        }
        expect(OutputNamer.typedPlan(" My film.MKV ", extension: "mkv", folder: folder.path, taken: free).name
               == "My film.mkv", "a typed extension is not doubled")
        expect(OutputNamer.typedPlan("v1.5", extension: "mkv", folder: folder.path, taken: free).name == "v1.5.mkv",
               "another dot is part of the name")
        expect(!OutputNamer.typedPlan("  ", extension: "mkv", folder: folder.path, taken: free).canUse, "blank")

        // Clashes against the drive and the queue, ignoring capitals and normalisation.
        FileManager.default.createFile(atPath: folder.appendingPathComponent("Caf\u{e9}_joined.mkv").path,
                                       contents: Data())
        let reserved: Set<String> = [OutputNamer.reservationKey(folder: folder, name: "Caf\u{e9}_joined 2.mkv")]
        for listing in [false, true] {
            let taken = OutputNamer.taken(in: folder, reserved: reserved, listing: listing)
            expect(taken("cafe\u{301}_JOINED.mkv"), "the file on the drive, listing \(listing)")
            expect(taken("CAFE\u{301}_joined 2.mkv"), "the queued name, listing \(listing)")
            let plan = OutputNamer.defaultPlan(pattern: "{name}_joined", source: "Caf\u{e9}", extension: "mkv",
                                               folder: folder.path, taken: taken)
            expect(plan.name == "Caf\u{e9}_joined 3.mkv" && plan.canUse && plan.note != nil, "default numbered \(plan)")
            let typed = OutputNamer.typedPlan("caf\u{e9}_joined", extension: "mkv", folder: folder.path, taken: taken)
            expect(!typed.canUse && typed.suggestion == "caf\u{e9}_joined 3", "typed clash offers \(typed)")
            expect(typed.name == "caf\u{e9}_joined.mkv", "a typed name is never changed by itself")
        }

        // A source name too long for the pattern is shortened on a whole character; a typed one is refused.
        let long = String(repeating: "\u{e9}", count: 127)
        let plan = OutputNamer.defaultPlan(pattern: "{name}_joined", source: long, extension: "mkv",
                                           folder: folder.path, taken: free)
        expect(plan.canUse && plan.name.utf8.count <= 250 && plan.name.hasSuffix("_joined.mkv") && plan.note != nil,
               "long default \(plan.name.utf8.count) \(plan.errors)")
        expect(!OutputNamer.typedPlan(long + "_joined", extension: "mkv", folder: folder.path, taken: free).canUse,
               "long typed name refused")
        expect(!OutputNameRules.isFAT(folder.path), "the scratch drive is not FAT")

        // When every number is taken, the name is an error, never a taken name given back as free.
        let everything: (String) -> Bool = { _ in true }
        expect(OutputNamer.nextFree("x", extension: "mkv", taken: everything) == nil, "nothing free")
        expect(!OutputNamer.defaultPlan(pattern: "{name}", source: "x", extension: "mkv", folder: folder.path, taken: everything).canUse, "default is an error")
        let exhausted = OutputNamer.typedPlan("x", extension: "mkv", folder: folder.path, taken: everything)
        expect(!exhausted.canUse && exhausted.suggestion == nil, "typed is an error with no suggestion")
        expect(OutputNamer.nextFree("x", extension: "mkv", taken: { $0 != "x 10000.mkv" }) == "x 10000", "the last number is still tried")

        print("DONE")
        if failed { exit(1) }
    }
}
