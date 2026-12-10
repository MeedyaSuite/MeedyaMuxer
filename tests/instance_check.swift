// A command-line stand-in for one copy of the app, for tests/test_instance_copies.py (D-324, D-325, D-326).
// Copyright © 2026 MWBM Partners. All rights reserved.
// Built with src/InstanceSlots.swift, src/FileClaims.swift and src/OutputName.swift (and SettingsStore.swift). It opens no window and starts
// no app; every folder it uses is given on the command line.

import Foundation

@main
struct InstanceCheck {
    static func require(_ condition: Bool, _ words: String) {
        if !condition { print("FAILED: \(words)"); exit(1) }
    }

    /// Prints a line at once, so the test can read it while this process stays alive.
    static func say(_ words: String) {
        print(words)
        fflush(stdout)
    }

    static func main() {
        let arguments = Array(CommandLine.arguments.dropFirst())
        switch arguments.first {
        // slot <folder> <allowed 0 or 1>: take a slot, say "number stepsAside others", live until stdin closes.
        case "slot":
            let slots = InstanceSlots(folder: URL(fileURLWithPath: arguments[1]), build: "81", bundle: "/tmp/x.app")
            let aside = InstanceSlots.stepsAside(allowed: arguments[2] == "1", number: slots.number,
                                                 earlierOpen: !slots.earlier().isEmpty, olderOpen: false)
            say("\(slots.number ?? 0) \(aside) \(slots.others().count)")
            _ = readLine()
        // keys <path>...: the claim key of each path.
        case "keys":
            for path in arguments.dropFirst() { say(FileClaims.key(path)) }
        // hold <folder> <launch> <copy> <path> <role>: claim, say the refusal (or "held"), live until stdin closes.
        case "hold":
            let claims = FileClaims(folder: URL(fileURLWithPath: arguments[1]), launch: arguments[2],
                                    copy: Int(arguments[3])!)
            let want = FileClaims.Want(path: arguments[4], role: FileClaims.Role(rawValue: arguments[5])!, what: "a join")
            let refused = claims.hold([want, want])
            require(claims.refusals([want]) == refused, "the look and the take say the same")
            say(refused.first ?? "held")
            // "release" lets go while staying alive.
            if readLine() == "release" {
                claims.hold([])
                say("released")
                _ = readLine()
            }
        case "rules":
            for allowed in [false, true] {
                require(InstanceSlots.stepsAside(allowed: allowed, number: nil, earlierOpen: false, olderOpen: false),
                        "no slot left always gives way")
                require(!InstanceSlots.stepsAside(allowed: allowed, number: 1, earlierOpen: false, olderOpen: false),
                        "alone, it stays")
                require(InstanceSlots.stepsAside(allowed: allowed, number: 2, earlierOpen: true, olderOpen: false) == !allowed,
                        "with a copy already open, only the setting lets it stay")
                require(InstanceSlots.stepsAside(allowed: allowed, number: 1, earlierOpen: false, olderOpen: true) == !allowed,
                        "a running older build counts")
            }
            require(InstanceSlots.windowTitle("MeedyaMuxer", number: 1) == "MeedyaMuxer", "copy 1 keeps its title")
            require(InstanceSlots.windowTitle("MeedyaMuxer", number: 2) == "MeedyaMuxer — copy 2", "copy 2 is numbered")
            require(InstanceSlots.notificationPrefix(number: 1) == "", "copy 1 notifications are unchanged")
            require(InstanceSlots.notificationPrefix(number: 3) == "Copy 3: ", "copy 3 notifications are numbered")
            require(InstanceSlots.finishBlocker(others: [], olderOpen: false) == nil, "alone, nothing blocks")
            require(InstanceSlots.finishBlocker(others: [3, 2], olderOpen: true)
                    == "another copy of MeedyaMuxer (copy 2) is open", "another copy blocks")
            require(InstanceSlots.finishBlocker(others: [], olderOpen: true) == "another copy of MeedyaMuxer is open",
                    "an older build blocks")
            require(InstanceSlots.workerEnvironment(launch: "x", number: 2, otherOpen: true)
                    == ["MEEDYA_INSTANCE": "x", "MEEDYA_COPY": "2", "MEEDYA_OTHER_COPIES": "1"], "worker environment")
            say("ok")
        // settings <folder>: only one holder of the Settings lock at a time.
        case "settings":
            let first = SettingsLock(folder: URL(fileURLWithPath: arguments[1]))
            let second = SettingsLock(folder: URL(fileURLWithPath: arguments[1]))
            first.take(); second.take()
            require(first.mine && !second.mine, "the first takes it")
            first.release(); second.take()
            require(!first.mine && second.mine, "it is free once released")
            say("ok")
        default:
            require(false, "unknown mode")
        }
    }
}
