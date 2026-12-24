// Runs the rules of src/apple/OutputName.swift against the shared table, without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/OutputName.swift, src/apple/SettingsStore.swift and tests/memory_settings.swift by test_output_names.py,
// which passes tests/output_name_cases.json and a scratch folder. Prints "FAIL ..." for each wrong answer and "DONE".

// Why this is a Swift program and not a Python test: the naming rules live in Swift (src/apple/OutputName.swift) and the
// app has no other way to run them outside its window. test_output_names.py compiles this file, runs it and fails
// if "FAIL" appears in the output or the exit status is not 0. The rules and the expected answers are kept in one
// JSON table (tests/output_name_cases.json) so the cases are data, not code.
// Foundation gives Data, URL, FileManager and JSONSerialization.
import Foundation  // Foundation supplies Data, URL, FileManager and JSONSerialization.

// @main marks the program entry point (the compiler calls the static main() below); needed because several source files are compiled together.
@main
/// Holds the whole check: a failure flag, an assertion helper and main(). It protects the output-file naming rules
/// (clash detection, extension handling, length limits, saved patterns) from silent regressions.
struct OutputNameCheck {
    // Set to true by the first wrong answer so main() can exit with status 1 at the end.
    static var failed = false

    /// Records one assertion: when ok is false it flags the run as failed and prints a "FAIL <what>" line the Python test searches for.
    static func expect(_ ok: Bool, _ what: String) {
        // Print the failure only when the condition is false; test_output_names.py searches the output for "FAIL".
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Runs every group of checks in order. Arguments: [1] path to the JSON case table, [2] a scratch folder on a real drive. Throws if the table cannot be read.
    static func main() throws {
        // Read the whole JSON case table into memory; argument 1 is its path.
        let data = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
        // Decode the JSON into a dictionary; the force-cast is acceptable because a malformed table should crash the test loudly.
        let table = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        // First group: each "names" row says whether a given file name, folder, list of derived names and FAT flag should give errors or warnings.
        for item in table["names"] as! [[String: Any]] {
            // Ask the production rules for the problems with this name; "fat" says the destination drive is FAT-formatted (stricter limits).
            let found = OutputNameRules.problems(item["name"] as! String, folder: item["folder"] as! String,
                                                 derived: item["derived"] as! [String], fat: item["fat"] as! Bool)
            // The row's "errors" flag must agree with whether any blocking error was returned; the label names the failing row.
            expect(!found.errors.isEmpty == (item["errors"] as! Bool), "\(item["label"]!): errors \(found.errors)")
            // Same comparison for warnings, which do not block saving but are shown to the person.
            expect(!found.warnings.isEmpty == (item["warning"] as! Bool), "\(item["label"]!): warnings \(found.warnings)")
        }
        // Second group: pairs of names plus whether they must count as the same file on a case- and accent-insensitive drive.
        for pair in table["keys"] as! [[Any]] {
            // key() folds capitals and Unicode normalisation so a decomposed accent equals the precomposed form.
            let same = OutputNameRules.key(pair[0] as! String) == OutputNameRules.key(pair[1] as! String)
            // The computed sameness must match the table's expected third value.
            expect(same == (pair[2] as! Bool), "keys of \(pair[0]) and \(pair[1])")
        }

        // Patterns: safe defaults, a saved one that works is used, one that cannot work is not.
        // An in-memory settings store (tests/memory_settings.swift), so the real preferences domain is never touched (see tests/preference_guard.py).
        let store = MemorySettings()
        // Collect the default pattern of every workflow (join, remux, and so on) from an empty store.
        let defaults = OutputWorkflow.allCases.map { $0.pattern(in: store) }
        // Pins the shipped default patterns; a change here changes the names users get without asking.
        expect(defaults == ["{name}_joined", "{name}_remux", "{name}", "{name}", "{name}_trimmed"], "defaults \(defaults)")
        // Save a valid custom pattern for the join workflow.
        store.set("{name} - mine", forKey: OutputWorkflow.join.settingsKey)
        // A valid saved pattern must be returned instead of the default.
        expect(OutputWorkflow.join.pattern(in: store) == "{name} - mine", "a saved pattern is used")
        // Patterns that cannot work: no {name} placeholder, a path separator, a colon, or empty.
        for bad in ["fixed", "{name}/x", "a:{name}", ""] {
            // patternProblem must report a reason for each bad pattern.
            expect(OutputWorkflow.patternProblem(bad) != nil, "pattern \(bad) is refused")
            // Store the bad pattern as if an old or hand-edited preference file held it.
            store.set(bad, forKey: OutputWorkflow.join.settingsKey)
            // Even when stored, a bad pattern must be ignored and the default used, so a damaged setting can never produce unusable names.
            expect(OutputWorkflow.join.pattern(in: store) == "{name}_joined", "a bad saved pattern gives the default")
        }

        // The extension follows the format and keeps the typed part, typed with or without the extension.
        // Scratch folder passed as argument 2; real files are created in it so clash checks see a real drive.
        let folder = URL(fileURLWithPath: CommandLine.arguments[2])
        // A "taken" test that says nothing is taken, for cases that are not about clashes.
        let free: (String) -> Bool = { _ in false }
        // Each output container the app writes.
        for ext in ["mkv", "mp4", "mov"] {
            // typedPlan handles a name the person typed: the extension is added from the chosen format.
            let typed = OutputNamer.typedPlan("Evening at home", extension: ext, folder: folder.path, taken: free)
            // The typed text is kept as typed and the plan is usable.
            expect(typed.name == "Evening at home.\(ext)" && typed.canUse, "typed part kept for \(ext)")
        }
        // Typing the extension too (in capitals, with spaces around) must not double it.
        expect(OutputNamer.typedPlan(" My film.MKV ", extension: "mkv", folder: folder.path, taken: free).name
               == "My film.mkv", "a typed extension is not doubled")
        // A dot inside the name is not an extension: "v1.5" becomes "v1.5.mkv".
        expect(OutputNamer.typedPlan("v1.5", extension: "mkv", folder: folder.path, taken: free).name == "v1.5.mkv",
               "another dot is part of the name")
        // A blank name cannot be used.
        expect(!OutputNamer.typedPlan("  ", extension: "mkv", folder: folder.path, taken: free).canUse, "blank")

        // Clashes against the drive and the queue, ignoring capitals and normalisation.
        // Create a real file with an accented name (precomposed e-acute) on the scratch drive so the drive-listing check has something to find.
        FileManager.default.createFile(atPath: folder.appendingPathComponent("Caf\u{e9}_joined.mkv").path,
                                       contents: Data())
        // A name already reserved by a queued job; reservationKey folds case and normalisation like the drive check does.
        let reserved: Set<String> = [OutputNamer.reservationKey(folder: folder, name: "Caf\u{e9}_joined 2.mkv")]
        // Run both ways of checking the drive: asking per name (false) and reading the folder listing once (true); both must agree.
        for listing in [false, true] {
            // Build the "is this name taken" test over the drive folder plus the queue reservations.
            let taken = OutputNamer.taken(in: folder, reserved: reserved, listing: listing)
            // Different capitals and a decomposed accent (e + combining acute) must still match the file on the drive.
            expect(taken("cafe\u{301}_JOINED.mkv"), "the file on the drive, listing \(listing)")
            // The queued name must also count as taken, ignoring capitals and accent form.
            expect(taken("CAFE\u{301}_joined 2.mkv"), "the queued name, listing \(listing)")
            // Build the automatic name from the pattern; it should step past both taken names.
            let plan = OutputNamer.defaultPlan(pattern: "{name}_joined", source: "Caf\u{e9}", extension: "mkv",
                                               folder: folder.path, taken: taken)
            // The first free number is 3 (the plain name and " 2" are taken), the plan is usable and carries a note explaining the change.
            expect(plan.name == "Caf\u{e9}_joined 3.mkv" && plan.canUse && plan.note != nil, "default numbered \(plan)")
            // Now a typed name that clashes with the drive file.
            let typed = OutputNamer.typedPlan("caf\u{e9}_joined", extension: "mkv", folder: folder.path, taken: taken)
            // A clashing typed name cannot be used, but a free alternative is offered as a suggestion.
            expect(!typed.canUse && typed.suggestion == "caf\u{e9}_joined 3", "typed clash offers \(typed)")
            // The typed name itself is never silently changed; only the suggestion differs.
            expect(typed.name == "caf\u{e9}_joined.mkv", "a typed name is never changed by itself")
        }

        // A source name too long for the pattern is shortened on a whole character; a typed one is refused.
        // 127 two-byte characters = 254 bytes in UTF-8, longer than the 250-byte limit once the pattern and extension are added.
        let long = String(repeating: "\u{e9}", count: 127)
        // The automatic plan must shorten the source part to fit, cutting on a whole character.
        let plan = OutputNamer.defaultPlan(pattern: "{name}_joined", source: long, extension: "mkv",
                                           folder: folder.path, taken: free)
        // The result must fit in 250 bytes, still end with the pattern suffix and extension, and say it was shortened.
        expect(plan.canUse && plan.name.utf8.count <= 250 && plan.name.hasSuffix("_joined.mkv") && plan.note != nil,
               "long default \(plan.name.utf8.count) \(plan.errors)")
        // A typed name that is too long is refused rather than cut, because the person chose those characters.
        expect(!OutputNamer.typedPlan(long + "_joined", extension: "mkv", folder: folder.path, taken: free).canUse,
               "long typed name refused")
        // Sanity check of the test setup: the scratch folder must not be on a FAT drive, or the other expectations would differ.
        expect(!OutputNameRules.isFAT(folder.path), "the scratch drive is not FAT")

        // When every number is taken, the name is an error, never a taken name given back as free.
        // A "taken" test that says every name is taken.
        let everything: (String) -> Bool = { _ in true }
        // nextFree must give up (nil) rather than return a name that is taken.
        expect(OutputNamer.nextFree("x", extension: "mkv", taken: everything) == nil, "nothing free")
        // With nothing free, the automatic plan is an error, not a usable name.
        expect(!OutputNamer.defaultPlan(pattern: "{name}", source: "x", extension: "mkv", folder: folder.path, taken: everything).canUse, "default is an error")
        // A 3D word is kept whole when the source's name is shortened (#451): only the source's own name is cut.
        let tagged = OutputNamer.defaultPlan(pattern: "{name}_remux", source: String(repeating: "a", count: 300), extension: "mkv",
                                             folder: folder.path, tag: ".3D.HSBS", taken: { _ in false })
        expect(tagged.name.hasSuffix(".3D.HSBS_remux.mkv") && tagged.canUse, "3D word survives a shortened name")
        expect(OutputNamer.defaultPlan(pattern: "{name}_remux", source: "Film", extension: "mkv", folder: folder.path,
                                       tag: ".3D.MVC", taken: { _ in false }).name == "Film.3D.MVC_remux.mkv", "3D word placed after the name")
        // MKV to MKV with replace the original when the format stays the same off (D-519): the copy gets a new free name, so the source's own name is never taken.
        let sourceTaken: (String) -> Bool = { $0 == "Film.mkv" }
        let freshCopy = OutputNamer.defaultPlan(pattern: "{name}_remux", source: "Film", extension: "mkv", folder: folder.path, taken: sourceTaken)
        expect(freshCopy.name == "Film_remux.mkv" && freshCopy.canUse, "a same-format copy is a new name beside the source")
        let nextCopy = OutputNamer.defaultPlan(pattern: "{name}_remux", source: "Film", extension: "mkv", folder: folder.path,
                                               taken: { $0 == "Film.mkv" || $0 == "Film_remux.mkv" })
        expect(nextCopy.name != "Film.mkv" && nextCopy.name != "Film_remux.mkv" && nextCopy.canUse, "a taken copy name gets the next free name")
        // Same for a typed name.
        let exhausted = OutputNamer.typedPlan("x", extension: "mkv", folder: folder.path, taken: everything)
        // An unusable typed plan must also have no suggestion to offer.
        expect(!exhausted.canUse && exhausted.suggestion == nil, "typed is an error with no suggestion")
        // Boundary: only number 10000 is free, and it must still be found, so the search limit is not off by one.
        expect(OutputNamer.nextFree("x", extension: "mkv", taken: { $0 != "x 10000.mkv" }) == "x 10000", "the last number is still tried")

        // Printed last so the Python test can tell the program ran to the end.
        print("DONE")
        // Exit status 1 makes the Python test fail even if it only checked the exit code.
        if failed { exit(1) }
    }
}
