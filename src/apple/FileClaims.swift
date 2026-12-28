// The app's side of the shared file claims, so separate copies of MeedyaMuxer never work on the same file (D-326).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits: the same claim files, keys and content as src/engine/file_claims.py, which the worker uses. The app claims a
// job's files when it is queued and the file an editor has open; the worker it then starts sees its own launch ID in
// the claim and carries on. tests/test_instance_copies.py runs both key rules over the same paths.

// CryptoKit for SHA-256, the claim file's name.
import CryptoKit
import Foundation

/// Claims this copy of the app holds, counted so that two jobs on one file share a claim.
final class FileClaims {
    /// What a claimed path is for.
    enum Role: String { case source, output, editor }

    /// One file or output name to claim.
    struct Want {
        var path: String
        var role: Role
        var what: String
    }

    /// What a claim file holds.
    struct Holder: Codable, Equatable {
        var launch: String
        var copy: Int
        var pid: Int32
        var role: String
        var path: String
        var what: String
    }

    private struct Held { var descriptor: Int32; var place: URL }

    let folder: URL
    let launch: String
    let copy: Int
    private var held: [String: Held] = [:]

    init(folder: URL, launch: String, copy: Int) {
        self.folder = folder
        self.launch = launch
        self.copy = copy
    }

    /// The key of a file or of a name that does not exist yet: the real parent folder's device and inode, and the name
    /// with capitals and Unicode form ignored. The same answer as `file_claims.key` in Python.
    static func key(_ path: String) -> String {
        let real = realPath(path)
        let parent = (real as NSString).deletingLastPathComponent
        let name = (real as NSString).lastPathComponent
        var found = stat()
        let text = stat(parent, &found) == 0
            ? "\(UInt32(bitPattern: found.st_dev)):\(found.st_ino)/\(OutputNameRules.key(name))"
            : "path:\(OutputNameRules.key(real))"
        return SHA256.hash(data: Data(text.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// The path with links followed. For a file that does not exist yet, its folder's real path and the name.
    private static func realPath(_ path: String) -> String {
        var buffer = [CChar](repeating: 0, count: Int(PATH_MAX))
        if realpath(path, &buffer) != nil { return String(cString: buffer) }
        let parent = (path as NSString).deletingLastPathComponent
        guard !parent.isEmpty, parent != path else { return path }
        return (realPath(parent) as NSString).appendingPathComponent((path as NSString).lastPathComponent)
    }

    private func place(_ key: String) -> URL { folder.appendingPathComponent("\(key).claim") }

    /// Makes the held claims exactly those wanted: lets go of the rest and takes what is new. Returns one sentence for
    /// each file another copy holds.
    @discardableResult
    func hold(_ wanted: [Want]) -> [String] {
        var unique: [String: Want] = [:]
        for want in wanted where unique[Self.key(want.path)] == nil { unique[Self.key(want.path)] = want }
        for (key, claim) in held where unique[key] == nil {
            // Removed while still locked, so nobody can lock the old file and think it holds the claim.
            unlink(claim.place.path)
            close(claim.descriptor)
            held[key] = nil
        }
        if !unique.isEmpty { try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) }
        var refusals: [String] = []
        for (key, want) in unique.sorted(by: { $0.key < $1.key }) where held[key] == nil {
            let record = Holder(launch: launch, copy: copy, pid: getpid(), role: want.role.rawValue, path: want.path,
                                what: want.what)
            let place = place(key)
            while true {
                let descriptor = open(place.path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
                // The claims folder cannot be written: the worker meets the same fault and refuses the job.
                guard descriptor >= 0 else { break }
                if flock(descriptor, LOCK_EX | LOCK_NB) != 0 {
                    // A disk that cannot lock: carry on unclaimed (the worker says so in the Run Log).
                    if errno != EWOULDBLOCK { close(descriptor); break }
                    let holder = Self.read(descriptor)
                    close(descriptor)
                    // This launch's own worker holds it.
                    if holder?.launch != launch { refusals.append(Self.refusal(want.path, holder)) }
                    break
                }
                var opened = stat(), named = stat()
                // A holder removes its file before it lets go: open again when this is the removed file.
                if fstat(descriptor, &opened) != 0 || lstat(place.path, &named) != 0 || opened.st_ino != named.st_ino {
                    close(descriptor)
                    continue
                }
                ftruncate(descriptor, 0)
                if let data = try? JSONEncoder().encode(record) {
                    _ = data.withUnsafeBytes { pwrite(descriptor, $0.baseAddress, $0.count, 0) }
                }
                // A worker of a copy that has since died may still be working on the file.
                if let other = worker(key, path: want.path) {
                    unlink(place.path)
                    close(descriptor)
                    refusals.append(Self.refusal(want.path, other.pid == 0 ? nil : other))
                    break
                }
                held[key] = Held(descriptor: descriptor, place: place)
                break
            }
        }
        return refusals
    }

    /// The sentences for the wanted files another copy holds now. Takes nothing.
    func refusals(_ wanted: [Want]) -> [String] {
        var seen: Set<String> = []
        return wanted.compactMap { want in
            guard seen.insert(Self.key(want.path)).inserted, let holder = heldByOther(want.path) else { return nil }
            return Self.refusal(want.path, holder.pid == 0 ? nil : holder)
        }
    }

    /// Who else holds the path, or nil when it is free or held by this launch. A held claim that cannot be read gives a
    /// holder with process ID 0.
    func heldByOther(_ path: String) -> Holder? {
        let key = Self.key(path)
        guard held[key] == nil else { return nil }
        return holder(place(key), path: path) ?? worker(key, path: path)
    }

    /// Another launch's holder of one claim file, or nil.
    private func holder(_ place: URL, path: String) -> Holder? {
        let descriptor = open(place.path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
        guard descriptor >= 0 else { return nil }
        defer { close(descriptor) }
        guard flock(descriptor, LOCK_SH | LOCK_NB) != 0, errno == EWOULDBLOCK else { return nil }
        let found = Self.read(descriptor)
        if found?.launch == launch { return nil }
        return found ?? Holder(launch: "", copy: 0, pid: 0, role: "", path: path, what: "")
    }

    /// Another launch's running worker on this key (`<key>.<process>.worker.claim`), or nil. An empty one belongs to a
    /// worker still claiming, which looks at the main claim again before it starts.
    private func worker(_ key: String, path: String) -> Holder? {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
        for name in names where name.hasPrefix("\(key).") && name.hasSuffix(".worker.claim") {
            let place = folder.appendingPathComponent(name)
            let size = (try? FileManager.default.attributesOfItem(atPath: place.path))?[.size] as? Int ?? 0
            if size > 0, let found = holder(place, path: path) { return found }
        }
        return nil
    }

    /// The holder's content, or nil when it cannot be read or was left by a process that has ended.
    private static func read(_ descriptor: Int32) -> Holder? {
        var bytes = [UInt8](repeating: 0, count: 65_536)
        let count = pread(descriptor, &bytes, bytes.count, 0)
        guard count > 0, let found = try? JSONDecoder().decode(Holder.self, from: Data(bytes[0..<count])),
              found.pid > 0, kill(found.pid, 0) == 0 else { return nil }
        return found
    }

    /// The same words as `file_claims.refusal` in Python.
    static func refusal(_ path: String, _ holder: Holder?) -> String {
        let name = (path as NSString).lastPathComponent
        let number = holder?.copy ?? 0
        if holder?.role == Role.output.rawValue {
            let owner = number > 0 ? "copy \(number)'s job" : "another MeedyaMuxer job"
            return "The name \(name) is being used by \(owner). Nothing was changed. Choose another name."
        }
        let who = number > 0 ? "MeedyaMuxer copy \(number)" : "another MeedyaMuxer job"
        let what = (holder?.what).map { $0.isEmpty ? "" : " (\($0))" } ?? ""
        return "This file (\(name)) is being used by \(who)\(what). Nothing was changed. Try again when that job has finished."
    }
}
