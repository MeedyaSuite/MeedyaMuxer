// A command-line stand-in for one copy of the app, for tests/test_instance_copies.py (D-324, D-325, D-326).
// Copyright © 2026 MWBM Partners. All rights reserved.
// Built with src/apple/InstanceSlots.swift, src/apple/FileClaims.swift and src/apple/OutputName.swift (and SettingsStore.swift). It opens no window and starts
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
        // replaced <folder> <pid>: a copy opened by process <pid>, which is quitting.
        case "replaced":
            let slots = InstanceSlots(folder: URL(fileURLWithPath: arguments[1]), build: "81", bundle: "/tmp/x.app",
                                      replacing: InstanceSlots.replacedProcess(["MEEDYA_INSTALLED_BY": arguments[2]]))
            let aside = InstanceSlots.stepsAside(allowed: false, number: slots.number,
                                                 earlierOpen: !slots.earlier().isEmpty, olderOpen: false)
            say("\(slots.number ?? 0) \(aside) \(slots.others().count)")
        // installer <folder>: take a slot, say its process number; on "release" let it go and stay alive.
        case "installer":
            let slots = InstanceSlots(folder: URL(fileURLWithPath: arguments[1]), build: "81", bundle: "/tmp/x.app")
            say("\(getpid())")
            if readLine() == "release" {
                slots.release()
                say("released")
                _ = readLine()
            }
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
            let inherited = ["MEEDYA_INSTALLED_TO": "/a", "MEEDYA_INSTALLED_BY": "7", "MEEDYA_EJECT": "/Volumes/x"]
            require(InstanceSlots.justInstalled(inherited), "an install's copy is seen")
            let given = inherited.merging(InstanceSlots.newInstanceEnvironment) { _, new in new }
            require(!InstanceSlots.justInstalled(given) && !InstanceSlots.justInstalled([:]), "empty is not installed")
            require(InstanceSlots.replacedProcess(given) == nil, "a new instance replaces nothing")
            require(given.values.allSatisfy(\.isEmpty), "every install marker is emptied")
            require(InstanceSlots.target([(pid: 5, since: 20), (pid: 9, since: 10)]) == 9, "the earliest start is chosen")
            require(InstanceSlots.target([]) == nil, "no copy, no target")
            require(InstanceSlots.replacedProcess([:]) == nil, "an ordinary launch replaces nothing")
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
        // unusable <folder>: where slot files cannot be made, this copy is copy 1 and Settings stays usable.
        case "unusable":
            let slots = InstanceSlots(folder: URL(fileURLWithPath: arguments[1]), build: "81", bundle: "/tmp/x.app")
            require(slots.number == 1 && slots.others().isEmpty, "copy 1")
            let lock = SettingsLock(folder: URL(fileURLWithPath: arguments[1]))
            lock.take()
            require(lock.mine, "settings usable")
            let claims = FileClaims(folder: URL(fileURLWithPath: arguments[1]), launch: "a", copy: 1)
            require(claims.hold([.init(path: "/tmp/x.mkv", role: .source, what: "a join")]).isEmpty, "no refusal")
            say("ok")
        default:
            require(false, "unknown mode")
        }
    }
}
