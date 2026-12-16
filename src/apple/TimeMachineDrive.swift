// The pure rules for the Time Machine drive feature (D-342, issue #537): reading what `tmutil` and `diskutil` say, deciding
// whether a job's output is on the same physical disk as the Time Machine backups, and what to do about a running backup.
// Copyright © 2026 MWBM Partners. All rights reserved.

// No window is used here, so tests/time_machine_check.swift can check every rule on its own. The two tools are reached
// only through a `TimeMachineRunner`, a closure the tests replace with a fake, so a test never calls the real `tmutil`
// or `diskutil`. The app never turns Time Machine off and never needs a password or any special rights:
// the only thing it can do to a backup is end the one that is running now (`tmutil stopbackup`).

import Foundation // PropertyListSerialization, Process, URL

/// What one run of a command-line tool gave back.
struct TimeMachineToolResult {
    // The exit status of the tool; 0 means it worked.
    var status: Int32
    // Everything the tool printed on its standard output.
    var output: Data
}

/// Runs a command-line tool and returns what it printed, or nil when it could not be started or took too long.
/// The app uses `live`; a test passes a closure that answers from its fixtures.
struct TimeMachineRunner {
    // Runs `tool` (a full path) with `arguments`. nil means the tool could not be run or timed out ("cannot tell").
    var run: @Sendable (_ tool: String, _ arguments: [String]) -> TimeMachineToolResult?

    /// The real tools, each stopped after `timeout` seconds so a stuck disk can never hold up a job.
    static func live(timeout: TimeInterval = 5) -> TimeMachineRunner {
        TimeMachineRunner { tool, arguments in
            // Process starts the tool without a shell, so no text is ever read as a command.
            let process = Process()
            process.executableURL = URL(fileURLWithPath: tool)
            process.arguments = arguments
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = FileHandle.nullDevice
            let finished = DispatchSemaphore(value: 0)
            process.terminationHandler = { _ in finished.signal() }
            do { try process.run() } catch { return nil }
            // The output is read while the tool runs, so a long answer cannot fill the pipe and stall it.
            let box = TimeMachineDataBox()
            let read = DispatchSemaphore(value: 0)
            DispatchQueue.global().async {
                box.set(pipe.fileHandleForReading.readDataToEndOfFile())
                read.signal()
            }
            if finished.wait(timeout: .now() + timeout) == .timedOut {
                process.terminate()
                _ = finished.wait(timeout: .now() + 1)
                return nil
            }
            _ = read.wait(timeout: .now() + 1)
            return TimeMachineToolResult(status: process.terminationStatus, output: box.get())
        }
    }
}

/// A place the reading thread leaves the tool's output, safe to use from two threads.
final class TimeMachineDataBox: @unchecked Sendable {
    // Guards `data`.
    private let lock = NSLock()
    private var data = Data()
    func set(_ value: Data) { lock.lock(); data = value; lock.unlock() }
    func get() -> Data { lock.lock(); defer { lock.unlock() }; return data }
}

/// A place Time Machine backs up to, as `tmutil destinationinfo -X` lists it.
struct TimeMachineDestination: Equatable {
    // "Local" for a disk plugged into this Mac, "Network" for a share.
    var kind: String
    // The name the person gave it, shown in the dialog.
    var name: String
    // Where it is mounted now; a destination that is not plugged in or connected has none and is skipped.
    var mountPoint: String
}

/// How far a Time Machine backup has got, from `tmutil status -X`.
struct TimeMachineStatus: Equatable {
    // True while a backup is running.
    var running: Bool
}

/// What `diskutil info -plist` says about one volume or disk.
struct TimeMachineDiskInfo: Equatable {
    // The whole disk it sits on ("disk6"), or nil when the answer did not say.
    var parentWholeDisk: String?
    // For an APFS volume: the disks that hold its container ("disk6s2"). Empty for any other kind.
    var physicalStores: [String]
    // "USB", "Apple Fabric", "Disk Image" and so on.
    var busProtocol: String
    // The volume's name as the Finder shows it.
    var volumeName: String
}

/// Reading the plain-text property lists the two tools print.
enum TimeMachineParse {
    // The top-level dictionary of a property list, or nil when the bytes are not a property list of that shape.
    private static func dictionary(_ data: Data) -> [String: Any]? {
        (try? PropertyListSerialization.propertyList(from: data, options: [], format: nil)) as? [String: Any]
    }

    /// The destinations that are mounted now. nil when the text is not a property list (no destination, a quiet no-op);
    /// a destination with no mount point is left out.
    static func destinations(_ data: Data) -> [TimeMachineDestination]? {
        guard let top = dictionary(data) else { return nil }
        let list = top["Destinations"] as? [[String: Any]] ?? []
        return list.compactMap { entry in
            guard let mount = entry["MountPoint"] as? String, !mount.isEmpty else { return nil }
            return TimeMachineDestination(kind: entry["Kind"] as? String ?? "", name: entry["Name"] as? String ?? "",
                                          mountPoint: mount)
        }
    }

    /// Whether a backup is running. nil when the text is not a property list or has no `Running` answer.
    static func status(_ data: Data) -> TimeMachineStatus? {
        guard let top = dictionary(data), let running = top["Running"] as? Bool else { return nil }
        return TimeMachineStatus(running: running)
    }

    /// What `diskutil info -plist` printed. nil when it is not a property list.
    static func diskInfo(_ data: Data) -> TimeMachineDiskInfo? {
        guard let top = dictionary(data) else { return nil }
        let stores = (top["APFSPhysicalStores"] as? [[String: Any]] ?? []).compactMap { $0["APFSPhysicalStore"] as? String }
        return TimeMachineDiskInfo(parentWholeDisk: top["ParentWholeDisk"] as? String, physicalStores: stores,
                                   busProtocol: top["BusProtocol"] as? String ?? "",
                                   volumeName: top["VolumeName"] as? String ?? "")
    }
}

/// The volume a job's output folder is on, found without asking `diskutil` about a plain folder (it refuses those).
struct TimeMachineOutputVolume: Equatable {
    // The folder the volume is mounted at ("/Volumes/Test Output").
    var mountPoint: String
    // False for a network share.
    var isLocal: Bool
}

/// Finds the volume of a path.
struct TimeMachineVolumeLookup {
    // Returns the volume of a path, or nil when it could not be found.
    var volume: @Sendable (_ path: String) -> TimeMachineOutputVolume?

    /// The real lookup: walk up to the nearest folder that exists (the output folder may not be made yet), then ask for its volume.
    static let live = TimeMachineVolumeLookup { path in
        var url = URL(fileURLWithPath: path)
        while !FileManager.default.fileExists(atPath: url.path) && url.path != "/" {
            url = url.deletingLastPathComponent()
        }
        guard let values = try? url.resourceValues(forKeys: [.volumeURLKey, .volumeIsLocalKey]),
              let volume = values.volume else { return nil }
        return TimeMachineOutputVolume(mountPoint: volume.path, isLocal: values.volumeIsLocal ?? true)
    }
}

/// The answer to "is this job's output on the Time Machine disk?".
enum TimeMachineVerdict: Equatable {
    // There is no usable Time Machine destination (none set up, not plugged in, or `tmutil` said no): nothing to do, quietly.
    case noDestination
    // The output is on the same physical disk as the backups.
    case same
    // It is on a different disk.
    case different
    // The app cannot tell (network share on both sides, a disk image, a tool that failed or timed out): nothing is stopped or asked (S3).
    case unknown
}

/// The verdict and the facts the dialog and the Run Log need.
struct TimeMachineAssessment: Equatable {
    var verdict: TimeMachineVerdict
    // The Time Machine destination that shares the disk (or the one looked at), for the dialog.
    var backupName = ""
    // The name of the volume the job saves to, for the dialog.
    var volumeName = ""
}

/// The one question: is this output on the Time Machine disk?
enum TimeMachineCheck {
    static let tmutil = "/usr/bin/tmutil"
    static let diskutil = "/usr/sbin/diskutil"

    // How a volume's disks came out.
    private enum Disks {
        case found(Set<String>, name: String)
        case diskImage
        case failed
    }

    // The whole disks a mounted volume or disk identifier sits on. An APFS volume lives in a container whose real disk is
    // a "physical store", so each store is asked for its whole disk (a volume and a backup volume in one container are
    // then both found on that one disk).
    private static func disks(of target: String, runner: TimeMachineRunner) -> Disks {
        guard let first = runner.run(diskutil, ["info", "-plist", target]), first.status == 0,
              let info = TimeMachineParse.diskInfo(first.output) else { return .failed }
        if info.busProtocol == "Disk Image" { return .diskImage }
        if info.physicalStores.isEmpty {
            guard let whole = info.parentWholeDisk else { return .failed }
            return .found([whole], name: info.volumeName)
        }
        var found = Set<String>()
        for store in info.physicalStores {
            guard let result = runner.run(diskutil, ["info", "-plist", store]), result.status == 0,
                  let storeInfo = TimeMachineParse.diskInfo(result.output),
                  let whole = storeInfo.parentWholeDisk else { return .failed }
            found.insert(whole)
        }
        return .found(found, name: info.volumeName)
    }

    /// Whether the folder `outputPath` is on a disk Time Machine backs up to.
    static func assess(outputPath: String, runner: TimeMachineRunner, volumes: TimeMachineVolumeLookup) -> TimeMachineAssessment {
        // The backup places. A tool that exits with an error or prints no property list means "no destination".
        guard let listed = runner.run(tmutil, ["destinationinfo", "-X"]) else { return .init(verdict: .unknown) }
        guard listed.status == 0, let destinations = TimeMachineParse.destinations(listed.output),
              !destinations.isEmpty else { return .init(verdict: .noDestination) }
        guard let volume = volumes.volume(outputPath) else { return .init(verdict: .unknown) }
        // The output side is worked out once, and only when it is needed.
        var outputDisks: Disks?
        var cannotTell = false
        var sawDifferent = false
        for destination in destinations {
            // A network backup and a network output: nothing on this Mac says whether they are one machine.
            if destination.kind == "Network" {
                if volume.isLocal { sawDifferent = true } else { cannotTell = true }
                continue
            }
            // A network output can never be on a local backup disk.
            if !volume.isLocal { sawDifferent = true; continue }
            if outputDisks == nil { outputDisks = disks(of: volume.mountPoint, runner: runner) }
            let backup = disks(of: destination.mountPoint, runner: runner)
            switch (outputDisks!, backup) {
            case let (.found(mine, volumeName), .found(theirs, _)):
                if !mine.isDisjoint(with: theirs) {
                    return .init(verdict: .same, backupName: destination.name, volumeName: volumeName)
                }
                sawDifferent = true
            default:
                cannotTell = true
            }
        }
        // One place that cannot be told apart keeps the whole answer honest: unknown, never "different".
        if cannotTell { return .init(verdict: .unknown) }
        return .init(verdict: sawDifferent ? .different : .noDestination)
    }

    /// Whether a backup is running now. nil when `tmutil status` could not be read.
    static func isBackupRunning(runner: TimeMachineRunner) -> Bool? {
        guard let result = runner.run(tmutil, ["status", "-X"]), result.status == 0,
              let status = TimeMachineParse.status(result.output) else { return nil }
        return status.running
    }

    /// Ends the backup that is running now and waits up to `seconds` for it to stop. True when it stopped.
    /// `wait` pauses between looks (a test passes one that does nothing). Time Machine itself is left on.
    static func stopRunningBackup(runner: TimeMachineRunner, seconds: Int = 10, wait: (_ seconds: Double) -> Void) -> Bool {
        _ = runner.run(tmutil, ["stopbackup"])
        for _ in 0..<max(1, seconds) {
            if isBackupRunning(runner: runner) == false { return true }
            wait(1)
        }
        return isBackupRunning(runner: runner) == false
    }
}

/// What the person said about stopping a running backup for one job. It is frozen in the job when the question is asked.
enum TimeMachineAnswer: String, Equatable {
    case stop
    case leave
}

/// What to do about a running backup when a job is about to start.
enum TimeMachineAction: Equatable {
    // Nothing: a different disk, no backup running, or the person said to leave it.
    case nothing
    // Stop the running backup (permission was given by the setting or the job's own yes).
    case stop
    // Ask now (a job run straight away, with no answer yet).
    case ask
    // A queue is running unattended and nobody was asked: leave it and say so in the Run Log.
    case leaveAndSay
}

/// The decisions about asking and stopping.
enum TimeMachineRules {
    // The setting under Settings > General; off by default, so the person is asked.
    static let settingKey = "stopTimeMachineBackup"

    /// Whether the person gave standing permission to stop a running backup.
    static func permissionGiven(_ store: SettingsStore) -> Bool {
        (store.object(forKey: settingKey) as? Bool) ?? false
    }

    /// Whether a job being added to the queue should ask now: same disk, and no standing permission, and not asked already.
    static func asksWhenAdded(_ verdict: TimeMachineVerdict, permission: Bool) -> Bool {
        verdict == .same && !permission
    }

    /// What to do just before a job starts (S1, S2, S3).
    static func atJobStart(_ verdict: TimeMachineVerdict, backupRunning: Bool, permission: Bool,
                           answer: TimeMachineAnswer?, runNow: Bool) -> TimeMachineAction {
        guard verdict == .same, backupRunning else { return .nothing }
        if permission || answer == .stop { return .stop }
        if answer == .leave { return .nothing }
        return runNow ? .ask : .leaveAndSay
    }

    /// The Run Log line when a backup that was stopped is running again at the end of the job, or nil (S2).
    static func lineAtJobEnd(stoppedEarlier: Bool, backupRunningNow: Bool) -> String? {
        guard stoppedEarlier, backupRunningNow else { return nil }
        return "Time Machine started a backup again while this job ran. It was not stopped a second time."
    }

    /// The Run Log lines for what happened at the start of a job.
    static func lineAfterStop(stopped: Bool) -> String {
        stopped ? "Time Machine: the running backup was stopped. Time Machine is still on."
            : "Time Machine: the running backup did not stop. The job goes on."
    }
    static let lineLeftRunning = "Time Machine is backing up to the drive this job saves to. Nobody was asked, so the backup was left running."
    static let lineCannotTell = "Could not tell whether this job saves to the Time Machine drive, so no backup was stopped."
}

/// The words of the setting and the question.
enum TimeMachineText {
    static let settingTitle = "Stop a running Time Machine backup when a job saves to the Time Machine drive"
    static let settingHelp = "Off: you are asked each time. On: the backup running at the time is stopped without asking. "
        + "Time Machine stays on, and macOS may start another backup later. No administrator password is needed."
    static let dialogTitle = "Time Machine backs up to the drive this job saves to"
    static let leaveButton = "Leave It Running"
    static let stopButton = "Stop the Backup"
    static let alwaysBox = "Always do this (Settings, General)"

    /// The dialog's text. Several jobs are named together.
    static func dialogBody(jobNames: [String], volume: String, backup: String) -> String {
        let who = jobNames.count == 1 ? "“\(jobNames[0])” saves" : jobNames.map { "“\($0)”" }.joined(separator: ", ") + " save"
        return "\(who) to “\(volume)”, on the same disk as your Time Machine backups (“\(backup)”). "
            + "Running both at once slows each down. Stop the backup that is running when this job starts? "
            + "Time Machine stays on, your backups are not changed, and macOS may start another backup later."
    }
}
