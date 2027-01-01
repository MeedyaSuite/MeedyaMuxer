// Which FFmpeg the trim and chapter players use: the app's own LGPL pair or the installed pair (D-432, D-434, #590).
// Copyright © 2026 MWBM Partners. All rights reserved.

// This is the Swift mirror of decide() in src/engine/ffmpeg_choice.py, which the worker uses. Keep the two in step:
// tests/test_ffmpeg_automatic_choice.py runs both on the same inputs and compares the side they pick.
import Foundation  // Process, Pipe, URL and FileManager

/// The rule that picks the installed or the bundled FFmpeg pair. Pure: it takes the abilities of each pair, so it can be tested.
/// FFmpegSide holds the choice between the two FFmpeg pairs and the lookup of what each pair can do.
/// It is only a namespace (an enum with no cases), so nothing can create one by mistake.
enum FFmpegSide {
    /// The abilities that decide the general choice (the same names as DECIDING in src/engine/ffmpeg_choice.py).
    /// The abilities compared when the setting is automatic; a list so the order and names are in one place.
    static let deciding = ["libfdk_aac", "libx265", "av1_software"]

    /// Input: the abilities of the installed pair and of the bundled pair (nil when that pair is missing or incomplete), the
    /// Settings value ("automatic", "bundled" or "installed") and the abilities a feature needs (empty for general use).
    /// Output: "installed" or "bundled". The pair is never split: the answer applies to ffmpeg and ffprobe together.
    /// decide() is the whole rule. It never runs a program, so a test can feed it any abilities and check the answer.
    static func decide(installed: Set<String>?, bundled: Set<String>?, choice: String, needs: Set<String> = []) -> String {
        // Only one complete pair (or none): that one.
        // If the installed pair is missing, answer with the bundled pair, or installed when neither exists.
        // (`mine` names the installed pair's abilities, `theirs` below the bundled pair's.)
        guard let mine = installed else { return bundled == nil ? "installed" : "bundled" }
        // If the bundled pair is missing, the installed pair is the only choice.
        guard let theirs = bundled else { return "installed" }
        // Which side the setting or the automatic rule picks first.
        // The side picked so far; the needs check below may still swap it.
        var side: String
        // An explicit setting wins; anything else falls into the automatic rule in the braces.
        if choice == "bundled" { side = "bundled" } else if choice == "installed" { side = "installed" } else {
            // Automatic: the installed pair when it has any deciding ability that the bundled pair lacks.
            // True when one deciding ability exists only on the installed side.
            side = deciding.contains(where: { mine.contains($0) && !theirs.contains($0) }) ? "installed" : "bundled"
        }
        // A feature that needs an ability the chosen side lacks uses the other side when that has it.
        // The abilities of the side picked so far.
        let have = side == "installed" ? mine : theirs
        // The abilities of the other side, used only if the feature cannot run on the picked side.
        let otherHave = side == "installed" ? theirs : mine
        // Swap only when the picked side lacks a needed ability and the other side has all of them.
        if !needs.isEmpty && !needs.isSubset(of: have) && needs.isSubset(of: otherHave) {
            // Flip to the other side.
            side = side == "installed" ? "bundled" : "installed"
        }
        // Hand back the final side.
        return side
    }

    /// True when `folder` (Contents/MacOS) holds both ffmpeg-fdk and ffprobe-fdk as runnable files: the private Plus
    /// pair, which then is the bundled side (D-436; mirrors plus_pair_present in src/engine/ffmpeg_choice.py).
    static func plusSuffix(inFolder folder: URL) -> Bool {
        // Both programs must be there; one alone does not make a pair.
        ["ffmpeg-fdk", "ffprobe-fdk"].allSatisfy { FileManager.default.isExecutableFile(atPath: folder.appendingPathComponent($0).path) }
    }

    /// Cache of abilities, by path, modification time and size, so each program is asked once while it is unchanged.
    /// The cache itself; unsafe-marked for the compiler, but every use below holds the lock.
    private nonisolated(unsafe) static var cache: [String: Set<String>] = [:]
    /// Protects the cache, because players ask from background threads.
    /// The lock that guards the cache.
    private static let lock = NSLock()

    /// The deciding abilities of the ffmpeg at `url`, read from its own encoder and decoder lists (empty when it cannot run).
    /// abilities(of:) runs the program twice (encoders, decoders) and keeps the answer in the cache.
    static func abilities(of url: URL) -> Set<String> {
        // A file's identity.
        // Ask the file system for the file's modification date and size (nil if it cannot be read).
        let attributes = try? FileManager.default.attributesOfItem(atPath: url.path)
        // The cache key: path, modified time and size, so a replaced program is asked again.
        let key = "\(url.path)|\((attributes?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)|\((attributes?[.size] as? Int) ?? 0)"
        // Take the lock now and release it when the function ends, however it ends.
        lock.lock(); defer { lock.unlock() }
        // A known answer is returned without running anything.
        if let known = cache[key] { return known }
        // Run `ffmpeg -hide_banner <list>` and return its text.
        /// list() runs the program with one listing option and returns what it printed.
        func list(_ option: String) -> String {
            // A child process to run, and a pipe to catch its output.
            let process = Process(), pipe = Pipe()
            // The program to run.
            process.executableURL = url
            // Hide the banner and ask for the listing.
            process.arguments = ["-hide_banner", option]
            // Send the listing into the pipe.
            process.standardOutput = pipe
            // Throw away error text.
            process.standardError = FileHandle.nullDevice
            // Give it no input, so it can never wait for typing.
            process.standardInput = FileHandle.nullDevice
            // If the program cannot start, the listing is empty.
            guard (try? process.run()) != nil else { return "" }
            // Read everything it prints.
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            // Wait for it to finish.
            process.waitUntilExit()
            // Turn the bytes into text.
            return String(decoding: data, as: UTF8.self)
        }
        // True when a listing line has `name` as its second word (flags, then the name).
        /// has() says whether any line of a listing names one of the wanted encoders or decoders.
        func has(_ text: String, _ names: [String]) -> Bool {
            // Look at each line of the listing.
            text.split(separator: "\n").contains { line in
                // Split the line into words.
                let words = line.split(separator: " ", omittingEmptySubsequences: true)
                // The name is the second word; the first word is the flags.
                return words.count >= 2 && names.contains(String(words[1]))
            }
        }
        // Run both listings.
        let encoders = list("-encoders"), decoders = list("-decoders")
        // The abilities found so far.
        var found = Set<String>()
        // FDK AAC encoder present.
        if has(encoders, ["libfdk_aac"]) { found.insert("libfdk_aac") }
        // x265 encoder present.
        if has(encoders, ["libx265"]) { found.insert("libx265") }
        // A software AV1 decoder (dav1d or libaom) present.
        if has(decoders, ["libdav1d", "libaom-av1"]) { found.insert("av1_software") }
        // Remember the answer for next time.
        cache[key] = found
        // Hand back what was found.
        return found
    }
}

/// "FFmpeg to use" (Settings, Remuxing; D-432). Automatic unless changed: the installed FFmpeg is used first only when it has FDK AAC,
/// libx265 or a software AV1 decoder that the app's own copy lacks (D-434); otherwise the app's own copy. Every worker launch passes it as MEEDYA_FFMPEG_CHOICE.
/// The setting is only read, never created, so it is an enum used as a namespace.
enum FFmpegChoiceSetting {
    // The UserDefaults key.
    static let key = "ffmpegChoice"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_FFMPEG_CHOICE"
    // The three values, in the order the picker shows them.
    static let all = ["automatic", "bundled", "installed"]
    // The stored value, or automatic when nothing or something unknown is stored.
    /// selected is the stored choice, always one of the three known values.
    static var selected: String {
        // Read the text; a value outside the three counts as automatic.
        let stored = UserDefaults.standard.string(forKey: key) ?? "automatic"
        // Known values pass through; anything else becomes automatic.
        return all.contains(stored) ? stored : "automatic"
    }
    // The words shown for each value.
    /// title() gives the plain-English label for a stored value.
    static func title(_ value: String) -> String {
        // Pick the words for the value.
        switch value {
        // The app's own copy.
        case "bundled": return "The one inside the app"
        // The copy installed on this Mac.
        case "installed": return "The one installed on this Mac"
        // Automatic, and the fallback.
        default: return "Automatic (Default)"
        }
    }
    // The one-entry environment to merge into a worker's environment.
    /// environment is the single environment entry the worker reads.
    static var environment: [String: String] { [environmentKey: selected] }
    // The app's environment with the setting added: every launch of the worker uses this (D-434), so none can miss it.
    /// workerBase() returns the environment every worker launch starts from, with the setting included.
    static func workerBase(_ base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        // Copy, then add the one key; a dictionary merge keeps the new value.
        base.merging(environment) { _, new in new }.merging(ClearableSpace.environment()) { _, new in new }
    }
}

/// "When the drive is short of free space" (D-633). Finder counts space macOS can clear (old local backup snapshots,
/// caches, local copies of iCloud files); by default the app counts on it too. It is about this Mac, not one file, so it
/// is read when a job runs and has no per-file choice.
enum ClearableSpace {
    static let key = "useClearableSpace"
    /// The worker counts only free space when this is "0".
    static let environmentKey = "MEEDYA_CLEARABLE_SPACE"
    static let title = "When the drive is short of free space"

    /// On unless switched off.
    static func isOn(_ defaults: UserDefaults = .standard) -> Bool { defaults.object(forKey: key) as? Bool ?? true }

    /// "Make macOS clear space before a job starts" (D-634): off unless switched on.
    static let clearFirstKey = "clearSpaceFirst"
    static let clearFirstEnvironmentKey = "MEEDYA_CLEAR_FIRST"
    static let clearFirstTitle = "Make macOS clear space before a job starts"

    /// Nothing to pass for the defaults. Clearing first means nothing when only free space is used.
    static func environment(_ defaults: UserDefaults = .standard) -> [String: String] {
        guard isOn(defaults) else { return [environmentKey: "0"] }
        return defaults.bool(forKey: clearFirstKey) ? [clearFirstEnvironmentKey: "1"] : [:]
    }

    /// The label beside a folder: both figures when macOS expects to clear more than 1 GB.
    static func words(free: Int64, important: Int64, use: Bool) -> String {
        func size(_ bytes: Int64) -> String { ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file) }
        guard use, important - free > 1_000_000_000 else { return size(free) + " free" }
        return "\(size(important)) available (\(size(free)) free now)"
    }

    /// Reads the drive holding `path`; nil on any failure. Call it away from the main thread.
    static func label(forPath path: String) -> String? {
        guard let bytes = (try? FileManager.default.attributesOfFileSystem(forPath: path))?[.systemFreeSize] as? NSNumber
        else { return nil }
        let values = try? URL(fileURLWithPath: path).resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return words(free: bytes.int64Value, important: values?.volumeAvailableCapacityForImportantUsage ?? 0, use: isOn())
    }
}
