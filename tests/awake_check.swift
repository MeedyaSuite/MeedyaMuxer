// Runs src/apple/SettingsStore.swift's AwakeKeeper: with a stand-in system for the lifecycle, and with the real one, read back
// with pmset, for the assertion itself (D-148). The display is never held awake. Settings are held in memory only.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the keep-awake feature (D-148). While a join, save, remux or editor is working, the Mac must not go to
// sleep, but the display may. The test checks that many holds share one assertion, that releasing is harmless to repeat,
// that an abandoned hold lets go by itself, that the setting switches it on and off at once, and that the system really lists
// (then drops) the assertion. A failure prints 'FAIL <what>' and the program exits 1; 'DONE' means it ran to the end.
// AwakeKeeper hands out Hold objects; System is its seam to the operating system (begin and end of an assertion).
// Built with src/apple/SettingsStore.swift and tests/memory_settings.swift by test_completion_action.py.

import Foundation  // Foundation supplies the basic types

/// Test program: a struct of static helpers and the main function. @main marks it as the entry point (Swift runs its static main()).
@main
struct AwakeCheck {
    // Set to true by the first failed check, so main can exit with status 1 at the end.
    static var failed = false

    /// Records one check: prints FAIL with the description when ok is false and remembers that something failed.
    static func expect(_ ok: Bool, _ what: String) {
        // Only failures print; passing checks are silent.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Stand-in for the operating system: counts how often an assertion was begun and ended and keeps the reasons given.
    final class Fake {
        // Counters (begun, ended) and the list of reasons passed to begin.
        var begun = 0, ended = 0, reasons: [String] = []
        // The AwakeKeeper.System value built from this object: begin counts and returns a fresh token (the running begin count); end counts.
        /// The System seam built from this recorder: begin counts and returns an id, end counts.
        var system: AwakeKeeper.System {
            // Closures that capture self; begin records the reason text ($0) and returns the count as the assertion id; end ignores its id.
            AwakeKeeper.System(begin: { self.begun += 1; self.reasons.append($0); return self.begun }, end: { _ in self.ended += 1 })
        }
    }

    /// Asks the real system what sleep assertions exist by running /usr/bin/pmset -g assertions and returns its text.
    /// Used to check the real assertion appears while held and is gone afterwards. Spawns a process; reads all output.
    static func assertions() -> String {
        // A child process and the pipe that carries its output back.
        let task = Process(), pipe = Pipe()
        // pmset is Apple's power management tool.
        task.executableURL = URL(fileURLWithPath: "/usr/bin/pmset")
        // Argument -g assertions lists the current power assertions.
        task.arguments = ["-g", "assertions"]
        // Send the child's output into the pipe.
        task.standardOutput = pipe
        // Run it; try? ignores a failure to start (the result is then empty text and the checks fail visibly).
        try? task.run()
        // Read until the child closes its output (so the pipe cannot fill up and block it).
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        // Wait for the child to finish.
        task.waitUntilExit()
        // Turn the bytes into text; invalid UTF-8 becomes replacement characters.
        return String(decoding: data, as: UTF8.self)
    }

    /// Runs every check in order, prints DONE at the end and exits with status 1 if any check failed.
    static func main() {
        // The lifecycle: one assertion for any number of holds, taken first and ended last.
        // The lifecycle: one assertion for any number of holds, taken first and ended last.
        // Repeat the whole scenario four times, changing only how the last hold ends: success, failure and stop release it one by one, 'quit' releases everything at once.
        for ending in ["success", "failure", "stop", "quit"] {
            // A fresh fake system and in-memory settings per round, so rounds cannot affect each other.
            let fake = Fake(), store = MemorySettings()
            // Collects what the keeper writes to its log.
            var said: [String] = []
            // The object under test, using the fake system instead of the real one.
            let keeper = AwakeKeeper(store: store, system: fake.system)
            // Capture log messages (say is the keeper's log hook).
            keeper.say = { said.append($0) }
            // Take a first hold (optional variable so it can be dropped later).
            var first: AwakeKeeper.Hold? = keeper.hold("a join")
            // Take a second hold.
            var second: AwakeKeeper.Hold? = keeper.hold("a save")
            // Two holds must cause exactly one begin (assertion) and the keeper must report two holds.
            expect(fake.begun == 1 && keeper.isActive && keeper.holding == 2, "one assertion for two holds (\(ending))")
            // Release the second hold.
            second?.release()
            // Drop the reference as well, so the object can be freed.
            second = nil
            // With one hold left the assertion must stay and not have been ended.
            expect(keeper.isActive && fake.ended == 0, "still held while one is left (\(ending))")
            // Now end it the way this round says.
            switch ending {
            // Release the first hold normally and drop it.
            case "success", "failure", "stop": first?.release(); first = nil
            // The 'quit' path: release every hold at once, as quitting the app does.
            default: keeper.releaseAll()
            }
            // Everything released: inactive, assertion ended exactly once, no holds counted.
            expect(!keeper.isActive && fake.ended == 1 && keeper.holding == 0, "released at the end (\(ending))")
            // Release the already released first hold again (a no-op by contract; in the quit round it was never released through the hold).
            first?.release()
            // A second release must not end the assertion a second time.
            expect(fake.ended == 1, "releasing twice is harmless (\(ending))")
            // The log must say it started and stopped, once each, in that wording.
            expect(said == ["Keeping the Mac awake", "No longer keeping the Mac awake"], "the log says so: \(said)")
        }
        // A hold that goes out of use, as a closed editor does, lets go by itself.
        do {
            // A hold that goes out of use, as a closed editor does, lets go by itself.
            // Fresh fake and keeper for this scenario.
            let fake = Fake(), keeper = AwakeKeeper(store: MemorySettings(), system: fake.system)
            // autoreleasepool makes the hold object be freed at the end of the closure; the hold is not kept anywhere.
            autoreleasepool { _ = keeper.hold("an editor"); expect(fake.begun == 1 || fake.ended == 1, "taken") }
            // After the pool the abandoned hold must have been released: not active and begins equal ends.
            expect(!keeper.isActive && fake.begun == fake.ended, "an unused hold is let go")
        }
        do {
            // The setting: on by default, and a change takes effect at once.
            // The setting: on by default, and a change takes effect at once.
            // Fresh fake, store and keeper.
            let fake = Fake(), store = MemorySettings(), keeper = AwakeKeeper(store: store, system: fake.system)
            // With nothing stored the setting must read as on.
            expect(keeper.enabled, "on by default")
            // Take a hold while the setting is on.
            let hold = keeper.hold("a remux")
            // Switch the setting off in the store.
            store.set(false, forKey: AwakeKeeper.key)
            // Tell the keeper the setting changed (the app calls this when the user changes it).
            keeper.settingChanged()
            // The assertion must be ended even though the hold is still held.
            expect(!keeper.isActive && fake.ended == 1, "turned off while working")
            // Switch the setting back on.
            store.set(true, forKey: AwakeKeeper.key)
            // Tell the keeper again.
            keeper.settingChanged()
            // The assertion must begin again (second begin) because a hold is still held.
            expect(keeper.isActive && fake.begun == 2, "turned on while working")
            // Release the hold.
            hold.release()
            // Turn the setting off again.
            store.set(false, forKey: AwakeKeeper.key)
            // Take another hold while off; the result is deliberately ignored.
            _ = keeper.hold("a join")
            // Nothing must be held and no new assertion begun while the setting is off.
            expect(!keeper.isActive && fake.begun == 2, "off: nothing is held")
            // Every reason text given to the system must name the app, as macOS shows it to the user.
            expect(fake.reasons.allSatisfy { $0.contains("MeedyaMuxer") }, "the reason names the app")
        }

        // The real assertion, read back from the system: ours appears while held and is gone afterwards. It stops the Mac's
        // idle sleep; it does not hold the display on.
        // The real system (.live), not the fake; the in-memory store keeps the user's real settings untouched.
        let real = AwakeKeeper(store: MemorySettings(), system: .live)
        // The text the real assertion carries; pmset prints it, so the test can find ours among all others.
        let marker = "MeedyaMuxer is working (awake-check)"
        // Take a real hold.
        let hold = real.hold("awake-check")
        // Ask pmset what is listed now.
        let during = assertions()
        // Our assertion must be listed while held.
        expect(during.contains(marker), "the assertion is listed while held")
        // Keep only the lines of pmset output that mention our assertion.
        let ours = during.components(separatedBy: "\n").filter { $0.contains(marker) }
        // It must be the kind that stops idle system sleep.
        expect(ours.contains { $0.contains("PreventUserIdleSystemSleep") }, "it prevents idle system sleep: \(ours)")
        // It must not be the kind that keeps the display on.
        expect(!ours.contains { $0.contains("PreventUserIdleDisplaySleep") }, "it does not hold the display on")
        // Release the real hold.
        hold.release()
        // Becomes true once the assertion is no longer listed.
        var gone = false
        // Poll up to 20 times, 0.25 s apart (5 s in all): the system can take a moment to drop it.
        for _ in 0..<20 where !gone { Thread.sleep(forTimeInterval: 0.25); gone = !assertions().contains(marker) }
        // If it never went away the test fails.
        expect(gone, "the assertion is gone after release")
        // The marker the calling test looks for.
        print("DONE")
        // Exit status 1 tells the calling test at least one check failed.
        if failed { exit(1) }
    }
}
