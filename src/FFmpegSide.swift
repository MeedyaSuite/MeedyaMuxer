// Which FFmpeg the trim and chapter players use: the app's own LGPL pair or the installed pair (D-432, D-434, #590).
// Copyright © 2026 MWBM Partners. All rights reserved.

// This is the Swift mirror of decide() in src/ffmpeg_choice.py, which the worker uses. Keep the two in step:
// tests/test_ffmpeg_automatic_choice.py runs both on the same inputs and compares the side they pick.
import Foundation  // Process, Pipe, URL and FileManager

/// The rule that picks the installed or the bundled FFmpeg pair. Pure: it takes the abilities of each pair, so it can be tested.
enum FFmpegSide {
    /// The abilities that decide the general choice (the same names as DECIDING in src/ffmpeg_choice.py).
    static let deciding = ["libfdk_aac", "libx265", "av1_software"]

    /// Input: the abilities of the installed pair and of the bundled pair (nil when that pair is missing or incomplete), the
    /// Settings value ("automatic", "bundled" or "installed") and the abilities a feature needs (empty for general use).
    /// Output: "installed" or "bundled". The pair is never split: the answer applies to ffmpeg and ffprobe together.
    static func decide(installed: Set<String>?, bundled: Set<String>?, choice: String, needs: Set<String> = []) -> String {
        // Only one complete pair (or none): that one.
        guard let mine = installed else { return bundled == nil ? "installed" : "bundled" }
        guard let theirs = bundled else { return "installed" }
        // Which side the setting or the automatic rule picks first.
        var side: String
        if choice == "bundled" { side = "bundled" } else if choice == "installed" { side = "installed" } else {
            // Automatic: the installed pair when it has any deciding ability that the bundled pair lacks.
            side = deciding.contains(where: { mine.contains($0) && !theirs.contains($0) }) ? "installed" : "bundled"
        }
        // A feature that needs an ability the chosen side lacks uses the other side when that has it.
        let have = side == "installed" ? mine : theirs
        let otherHave = side == "installed" ? theirs : mine
        if !needs.isEmpty && !needs.isSubset(of: have) && needs.isSubset(of: otherHave) {
            side = side == "installed" ? "bundled" : "installed"
        }
        return side
    }

    /// Cache of abilities, by path, modification time and size, so each program is asked once while it is unchanged.
    private nonisolated(unsafe) static var cache: [String: Set<String>] = [:]
    /// Protects the cache, because players ask from background threads.
    private static let lock = NSLock()

    /// The deciding abilities of the ffmpeg at `url`, read from its own encoder and decoder lists (empty when it cannot run).
    static func abilities(of url: URL) -> Set<String> {
        // A file's identity.
        let attributes = try? FileManager.default.attributesOfItem(atPath: url.path)
        let key = "\(url.path)|\((attributes?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)|\((attributes?[.size] as? Int) ?? 0)"
        lock.lock(); defer { lock.unlock() }
        if let known = cache[key] { return known }
        // Run `ffmpeg -hide_banner <list>` and return its text.
        func list(_ option: String) -> String {
            let process = Process(), pipe = Pipe()
            process.executableURL = url
            process.arguments = ["-hide_banner", option]
            process.standardOutput = pipe
            process.standardError = FileHandle.nullDevice
            process.standardInput = FileHandle.nullDevice
            guard (try? process.run()) != nil else { return "" }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            return String(decoding: data, as: UTF8.self)
        }
        // True when a listing line has `name` as its second word (flags, then the name).
        func has(_ text: String, _ names: [String]) -> Bool {
            text.split(separator: "\n").contains { line in
                let words = line.split(separator: " ", omittingEmptySubsequences: true)
                return words.count >= 2 && names.contains(String(words[1]))
            }
        }
        let encoders = list("-encoders"), decoders = list("-decoders")
        var found = Set<String>()
        if has(encoders, ["libfdk_aac"]) { found.insert("libfdk_aac") }
        if has(encoders, ["libx265"]) { found.insert("libx265") }
        if has(decoders, ["libdav1d", "libaom-av1"]) { found.insert("av1_software") }
        cache[key] = found
        return found
    }
}
