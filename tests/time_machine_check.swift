// Fixed cases for the Time Machine drive rules (src/apple/TimeMachineDrive.swift). No window; the real tmutil and diskutil are never
// called: a fake runner answers from the fixtures in tests/fixtures/time_machine. Settings use MemorySettings, never real preferences.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// Counts what the fake runner was asked, safely from any thread.
final class Calls: @unchecked Sendable {
    private let lock = NSLock()
    private var list: [String] = []
    func add(_ line: String) { lock.lock(); list.append(line); lock.unlock() }
    var all: [String] { lock.lock(); defer { lock.unlock() }; return list }
}

/// The bytes of one fixture file, found next to this check (tests/fixtures/time_machine).
func tmFixture(_ name: String) -> Data {
    let folder = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .appendingPathComponent("fixtures/time_machine", isDirectory: true)
    return (try? Data(contentsOf: folder.appendingPathComponent(name))) ?? Data()
}

@main
struct TimeMachineCheck_ {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        func fixture(_ name: String) -> Data { tmFixture(name) }

        // A runner that answers by the exact command line, from fixtures. A missing answer means the tool could not run.
        // `answers` maps "tool arg arg" to (exit status, fixture name).
        func fake(_ answers: [String: (Int32, String)], calls: Calls = Calls()) -> TimeMachineRunner {
            TimeMachineRunner { tool, arguments in
                let line = ([tool] + arguments).joined(separator: " ")
                calls.add(line)
                guard let found = answers[line] else { return nil }
                return TimeMachineToolResult(status: found.0, output: found.1.isEmpty ? Data() : tmFixture(found.1))
            }
        }
        let tm = TimeMachineCheck.tmutil, du = TimeMachineCheck.diskutil
        let destinfo = "\(tm) destinationinfo -X"
        func info(_ target: String) -> String { "\(du) info -plist \(target)" }
        let output = "/Volumes/Test Output"
        let backupMount = "/Volumes/Test Backup"
        func volumes(local: Bool = true, mount: String = output) -> TimeMachineVolumeLookup {
            TimeMachineVolumeLookup { _ in TimeMachineOutputVolume(mountPoint: mount, isLocal: local) }
        }
        let noVolume = TimeMachineVolumeLookup { _ in nil }

        // The measured case: the output volume (disk7s1) and the backup volume (disk7s3) share one APFS container whose
        // store is disk6s2, so both are on disk6.
        let apfsBoth: [String: (Int32, String)] = [
            destinfo: (0, "destinationinfo_local.plist"),
            info(output): (0, "diskutil_apfs_volume.plist"),
            info(backupMount): (0, "diskutil_apfs_backup_volume.plist"),
            info("disk6s2"): (0, "diskutil_apfs_store.plist"),
        ]
        let same = TimeMachineCheck.assess(outputPath: output + "/Films", runner: fake(apfsBoth), volumes: volumes())
        check(same.verdict == .same, "one APFS container: the same disk")
        check(same.backupName == "Test Backup" && same.volumeName == "Test Output", "names for the dialog")

        // An internal output against an external backup is a different disk.
        var internalCase = apfsBoth
        internalCase[info(output)] = (0, "diskutil_internal.plist")
        internalCase[info("disk0s2")] = (0, "diskutil_internal_store.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(internalCase), volumes: volumes()).verdict == .different,
              "internal output, external backup: different")

        // A plain HFS external disk against the backup: different; and an HFS output with no APFS stores uses its own whole disk.
        var hfs = apfsBoth
        hfs[info(output)] = (0, "diskutil_hfs_external.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(hfs), volumes: volumes()).verdict == .different,
              "HFS external disk: different")
        // The same HFS disk as the backup's whole disk is the same (a fixture pair that shares disk9 is built from two copies).
        var hfsSame = apfsBoth
        hfsSame[info(output)] = (0, "diskutil_hfs_external.plist")
        hfsSame[info(backupMount)] = (0, "diskutil_hfs_external.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(hfsSame), volumes: volumes()).verdict == .same,
              "two volumes on one plain disk: same")

        // A network destination with a local output is different; nothing about the disks is asked.
        let networkCalls = Calls()
        let network = TimeMachineCheck.assess(outputPath: output, runner: fake([destinfo: (0, "destinationinfo_network.plist")], calls: networkCalls),
                                              volumes: volumes())
        check(network.verdict == .different, "network backup, local output: different")
        check(!networkCalls.all.contains { $0.contains("diskutil") }, "no diskutil call for a network backup")
        // A network destination with a network output cannot be told.
        check(TimeMachineCheck.assess(outputPath: output, runner: fake([destinfo: (0, "destinationinfo_network.plist")]),
                                      volumes: volumes(local: false)).verdict == .unknown, "both on the network: unknown")
        // A network output against a local backup is different.
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(apfsBoth), volumes: volumes(local: false)).verdict == .different,
              "network output, local backup: different")

        // A disk image cannot be told, on either side.
        var imageOutput = apfsBoth
        imageOutput[info(output)] = (0, "diskutil_disk_image.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(imageOutput), volumes: volumes()).verdict == .unknown,
              "output on a disk image: unknown")
        var imageBackup = apfsBoth
        imageBackup[info(backupMount)] = (0, "diskutil_disk_image.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(imageBackup), volumes: volumes()).verdict == .unknown,
              "backup on a disk image: unknown")

        // Not mounted, none, and not a property list are quiet no-ops.
        check(TimeMachineCheck.assess(outputPath: output, runner: fake([destinfo: (0, "destinationinfo_not_mounted.plist")]),
                                      volumes: volumes()).verdict == .noDestination, "backup disk not mounted: nothing to do")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake([destinfo: (0, "destinationinfo_none.plist")]),
                                      volumes: volumes()).verdict == .noDestination, "no destination: nothing to do")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake([destinfo: (0, "destinationinfo_not_a_plist.txt")]),
                                      volumes: volumes()).verdict == .noDestination, "not a property list: nothing to do")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake([destinfo: (1, "destinationinfo_local.plist")]),
                                      volumes: volumes()).verdict == .noDestination, "tmutil exits with an error: nothing to do")

        // Two destinations: the local one is looked at, and a match on it is the answer.
        var two = apfsBoth
        two[destinfo] = (0, "destinationinfo_two.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(two), volumes: volumes()).verdict == .same,
              "two destinations, one on the same disk: same")

        // Tool failures are "cannot tell": the tool could not run, diskutil failed, the store is unreadable, the folder has no volume.
        check(TimeMachineCheck.assess(outputPath: output, runner: fake([:]), volumes: volumes()).verdict == .unknown,
              "tmutil could not run: unknown")
        var diskutilFails = apfsBoth
        diskutilFails[info(output)] = (1, "diskutil_apfs_volume.plist")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(diskutilFails), volumes: volumes()).verdict == .unknown,
              "diskutil exits with an error: unknown")
        var noStore = apfsBoth
        noStore[info("disk6s2")] = nil
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(noStore), volumes: volumes()).verdict == .unknown,
              "a store that cannot be read: unknown")
        check(TimeMachineCheck.assess(outputPath: output, runner: fake(apfsBoth), volumes: noVolume).verdict == .unknown,
              "no volume found for the folder: unknown")

        // Status: idle (measured) and running (not captured, written by hand).
        check(TimeMachineParse.status(fixture("status_idle.plist")) == TimeMachineStatus(running: false), "idle status")
        check(TimeMachineParse.status(fixture("status_running_NOT_CAPTURED.plist")) == TimeMachineStatus(running: true), "running status")
        check(TimeMachineParse.status(Data("nope".utf8)) == nil, "status that is not a property list")
        check(TimeMachineCheck.isBackupRunning(runner: fake([:])) == nil, "status unreadable when the tool cannot run")

        // Stopping: the backup stops after one look, the backup never stops, and the tool failing.
        let stopCalls = Calls()
        let running = fake(["\(tm) stopbackup": (0, ""), "\(tm) status -X": (0, "status_idle.plist")], calls: stopCalls)
        check(TimeMachineCheck.stopRunningBackup(runner: running, wait: { _ in }), "a backup that stops is reported as stopped")
        check(stopCalls.all.first == "\(tm) stopbackup", "stopbackup is the first call")
        var waits = 0
        let stubborn = fake(["\(tm) stopbackup": (0, ""), "\(tm) status -X": (0, "status_running_NOT_CAPTURED.plist")])
        check(!TimeMachineCheck.stopRunningBackup(runner: stubborn, seconds: 10, wait: { _ in waits += 1 }), "a backup that keeps running")
        check(waits == 10, "it looks for ten seconds, one look a second")
        check(!TimeMachineCheck.stopRunningBackup(runner: fake([:]), seconds: 2, wait: { _ in }), "status unreadable after the stop: not claimed as stopped")
        // Only stopbackup is ever used to end a backup.
        check(stopCalls.all.allSatisfy { $0.hasSuffix("stopbackup") || $0.hasSuffix("status -X") }, "no other tmutil command is used")

        // The rules for what to do at the start of a job.
        func start(_ verdict: TimeMachineVerdict = .same, running: Bool = true, permission: Bool = false,
                   answer: TimeMachineAnswer? = nil, runNow: Bool = false) -> TimeMachineAction {
            TimeMachineRules.atJobStart(verdict, backupRunning: running, permission: permission, answer: answer, runNow: runNow)
        }
        check(start(permission: true) == .stop, "the setting gives permission")
        check(start(answer: .stop) == .stop, "the job's own yes")
        check(start(answer: .leave) == .nothing, "the job's own no")
        check(start(runNow: true) == .ask, "a job run now with no answer asks")
        check(start() == .leaveAndSay, "a queued job with no answer is left running and said so")
        check(start(running: false, permission: true) == .nothing, "no backup running: nothing")
        check(start(.different, permission: true) == .nothing, "a different disk: nothing")
        check(start(.unknown, permission: true) == .nothing, "cannot tell: nothing is stopped")
        check(start(.unknown, runNow: true) == .nothing, "cannot tell: nothing is asked")
        check(start(.noDestination, runNow: true) == .nothing, "no destination: nothing is asked")
        // At add time.
        check(TimeMachineRules.asksWhenAdded(.same, permission: false), "a queued job on the backup disk asks")
        check(!TimeMachineRules.asksWhenAdded(.same, permission: true), "not when permission is given")
        check(!TimeMachineRules.asksWhenAdded(.unknown, permission: false), "not when it cannot be told")
        check(!TimeMachineRules.asksWhenAdded(.different, permission: false), "not on another disk")
        // At the end of a job.
        check(TimeMachineRules.lineAtJobEnd(stoppedEarlier: true, backupRunningNow: true) != nil, "a restarted backup is mentioned")
        check(TimeMachineRules.lineAtJobEnd(stoppedEarlier: false, backupRunningNow: true) == nil, "no line when nothing was stopped")
        check(TimeMachineRules.lineAtJobEnd(stoppedEarlier: true, backupRunningNow: false) == nil, "no line when it is not running")

        // The setting is off by default and is read from the store given (MemorySettings), never real preferences.
        let settings = MemorySettings()
        check(!TimeMachineRules.permissionGiven(settings), "off by default")
        settings.set(true, forKey: TimeMachineRules.settingKey)
        check(TimeMachineRules.permissionGiven(settings), "on once switched on")

        // The words.
        let body = TimeMachineText.dialogBody(jobNames: ["Film.mkv"], volume: "Test Output", backup: "Test Backup")
        check(body.hasPrefix("“Film.mkv” saves to “Test Output”, on the same disk as your Time Machine backups (“Test Backup”)."),
              "the dialog's first sentence")
        check(TimeMachineText.dialogBody(jobNames: ["A", "B"], volume: "V", backup: "T").hasPrefix("“A”, “B” save to"), "several jobs")

        if failures > 0 { print("\(failures) check(s) failed"); exit(1) }
        print("DONE")
    }
}
