// Runs src/SettingsStore.swift's AwakeKeeper: with a stand-in system for the lifecycle, and with the real one, read back
// with pmset, for the assertion itself (D-148). The display is never held awake. Settings are held in memory only.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/SettingsStore.swift and tests/memory_settings.swift by test_completion_action.py.

import Foundation

@main
struct AwakeCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    final class Fake {
        var begun = 0, ended = 0, reasons: [String] = []
        var system: AwakeKeeper.System {
            AwakeKeeper.System(begin: { self.begun += 1; self.reasons.append($0); return self.begun }, end: { _ in self.ended += 1 })
        }
    }

    static func assertions() -> String {
        let task = Process(), pipe = Pipe()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/pmset")
        task.arguments = ["-g", "assertions"]
        task.standardOutput = pipe
        try? task.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        return String(decoding: data, as: UTF8.self)
    }

    static func main() {
        // The lifecycle: one assertion for any number of holds, taken first and ended last.
        for ending in ["success", "failure", "stop", "quit"] {
            let fake = Fake(), store = MemorySettings()
            var said: [String] = []
            let keeper = AwakeKeeper(store: store, system: fake.system)
            keeper.say = { said.append($0) }
            var first: AwakeKeeper.Hold? = keeper.hold("a join")
            var second: AwakeKeeper.Hold? = keeper.hold("a save")
            expect(fake.begun == 1 && keeper.isActive && keeper.holding == 2, "one assertion for two holds (\(ending))")
            second?.release()
            second = nil
            expect(keeper.isActive && fake.ended == 0, "still held while one is left (\(ending))")
            switch ending {
            case "success", "failure", "stop": first?.release(); first = nil
            default: keeper.releaseAll()
            }
            expect(!keeper.isActive && fake.ended == 1 && keeper.holding == 0, "released at the end (\(ending))")
            first?.release()
            expect(fake.ended == 1, "releasing twice is harmless (\(ending))")
            expect(said == ["Keeping the Mac awake", "No longer keeping the Mac awake"], "the log says so: \(said)")
        }
        do {
            // A hold that goes out of use, as a closed editor does, lets go by itself.
            let fake = Fake(), keeper = AwakeKeeper(store: MemorySettings(), system: fake.system)
            autoreleasepool { _ = keeper.hold("an editor"); expect(fake.begun == 1 || fake.ended == 1, "taken") }
            expect(!keeper.isActive && fake.begun == fake.ended, "an unused hold is let go")
        }
        do {
            // The setting: on by default, and a change takes effect at once.
            let fake = Fake(), store = MemorySettings(), keeper = AwakeKeeper(store: store, system: fake.system)
            expect(keeper.enabled, "on by default")
            let hold = keeper.hold("a remux")
            store.set(false, forKey: AwakeKeeper.key)
            keeper.settingChanged()
            expect(!keeper.isActive && fake.ended == 1, "turned off while working")
            store.set(true, forKey: AwakeKeeper.key)
            keeper.settingChanged()
            expect(keeper.isActive && fake.begun == 2, "turned on while working")
            hold.release()
            store.set(false, forKey: AwakeKeeper.key)
            _ = keeper.hold("a join")
            expect(!keeper.isActive && fake.begun == 2, "off: nothing is held")
            expect(fake.reasons.allSatisfy { $0.contains("MeedyaMuxer") }, "the reason names the app")
        }

        // The real assertion, read back from the system: ours appears while held and is gone afterwards. It stops the Mac's
        // idle sleep; it does not hold the display on.
        let real = AwakeKeeper(store: MemorySettings(), system: .live)
        let marker = "MeedyaMuxer is working (awake-check)"
        let hold = real.hold("awake-check")
        let during = assertions()
        expect(during.contains(marker), "the assertion is listed while held")
        let ours = during.components(separatedBy: "\n").filter { $0.contains(marker) }
        expect(ours.contains { $0.contains("PreventUserIdleSystemSleep") }, "it prevents idle system sleep: \(ours)")
        expect(!ours.contains { $0.contains("PreventUserIdleDisplaySleep") }, "it does not hold the display on")
        hold.release()
        var gone = false
        for _ in 0..<20 where !gone { Thread.sleep(forTimeInterval: 0.25); gone = !assertions().contains(marker) }
        expect(gone, "the assertion is gone after release")
        print("DONE")
        if failed { exit(1) }
    }
}
