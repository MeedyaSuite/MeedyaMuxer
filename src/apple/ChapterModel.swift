// The chapter list the editor works on, as plain data that is also the JSON the worker reads and writes.
// Copyright © 2026 MWBM Partners. All rights reserved.

// This file has no windows and runs no program, so tests/chapter_editor_check.swift can build it alone. It mirrors
// the model in src/engine/chapters.py (the contract is the last section of docs/PROJECT_PLAN.md): sets (editions) with
// chapters inside chapters, names in several languages, times in whole nanoseconds, and read-only sets that are
// kept exactly. Anything the app does not name travels in `rest` and is written back, so a newer worker cannot
// lose a detail by passing through the editor.
//
// How it fits the project: the Python worker (src/engine/chapters.py and src/engine/chapter_files.py) is the only code that reads
// and writes chapters in real files. The editor (ChapterEditor.swift, ChapterPlayer.swift, ChapterPictures.swift)
// holds a `ChapterDocument`, changes it a little at a time with the methods below, and sends it to the worker as
// JSON in the "job" structs near the end of this file. The worker answers with the "reply" structs, which this file
// also defines. The file has five parts, in order: loose JSON helpers (`JSONValue`, `AnyKey`), times
// (`ChapterTime`, `ChapterClock`), the data model (`ChapterName`, `ChapterPicture`, `Chapter`, `ChapterEdition`,
// `ChapterPath`, `ChapterDocument`), the worker's replies and the jobs the app sends, and the language-tag rules
// used by the language picker (`LanguageTagComposer`). Nothing here touches the disk, a process or the network.
//
// Decoding is deliberately forgiving: a missing or null field gets a default, and unknown fields are kept in `rest`
// and written back, because the worker may be newer than the app (see D-119 for read-only sets, D-126 for chapter
// pictures, D-123 for language tags). Swift Codable reference: https://developer.apple.com/documentation/swift/codable

// Foundation gives us Codable's JSON support, String(format:), trimming and folding of text.
import Foundation

// MARK: - JSON that the app does not interpret

/// Any JSON value, for the details the editor carries without understanding them.
///
/// The worker may add fields the app has never heard of. They are decoded into this enum and encoded back unchanged,
/// so a round trip through the editor never loses them. Used as the value type of every `rest` dictionary below.
enum JSONValue: Codable, Equatable {
    // JSON null.
    case null
    // JSON true or false.
    case bool(Bool)
    // A whole number that fits a signed 64-bit integer (tried before the unsigned and floating cases).
    case int(Int64)
    // A whole number too big for Int64 but valid as unsigned 64-bit (Matroska UIDs can be that large).
    case uint(UInt64)
    // Any other number (has a fraction or an exponent, or is too large for the integer cases).
    case double(Double)
    // A JSON string.
    case string(String)
    // A JSON array, whose items are themselves any JSON value.
    case array([JSONValue])
    // A JSON object, whose values are themselves any JSON value.
    case object([String: JSONValue])

    /// Reads one JSON value of any kind by trying each kind in turn.
    ///
    /// - Parameter decoder: the decoder positioned at the value.
    /// - Throws: whatever the final object attempt throws, when the value is none of the known kinds.
    init(from decoder: Decoder) throws {
        // A single-value container reads the value as one scalar or as a whole array/object, without naming keys.
        let single = try decoder.singleValueContainer()
        // The order matters: `try?` turns a type mismatch into nil, so the first kind that decodes wins.
        // JSON null first (decodeNil is true only for null).
        if single.decodeNil() { self = .null }
        // true/false before numbers, so a boolean is never read as 0 or 1.
        else if let value = try? single.decode(Bool.self) { self = .bool(value) }
        // Whole numbers before Double, so 5 stays an integer and is written back as 5, not 5.0.
        else if let value = try? single.decode(Int64.self) { self = .int(value) }
        // Whole numbers above Int64.max still keep every digit as unsigned.
        else if let value = try? single.decode(UInt64.self) { self = .uint(value) }
        // Any other number.
        else if let value = try? single.decode(Double.self) { self = .double(value) }
        // Text.
        else if let value = try? single.decode(String.self) { self = .string(value) }
        // A list, decoding each item with this same initialiser (recursion).
        else if let value = try? single.decode([JSONValue].self) { self = .array(value) }
        // Last resort: it must be an object; this `try` is not `try?`, so a truly unreadable value throws.
        else { self = .object(try single.decode([String: JSONValue].self)) }
    }

    /// Writes the value back as the same JSON it was read from.
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // A single-value container writes one JSON value (scalar, array or object) with no keys of its own.
        var single = encoder.singleValueContainer()
        // One case per kind, mirroring the decoder above.
        switch self {
        // Write JSON null.
        case .null: try single.encodeNil()
        // Write true or false.
        case .bool(let value): try single.encode(value)
        // Write a signed whole number.
        case .int(let value): try single.encode(value)
        // Write an unsigned whole number.
        case .uint(let value): try single.encode(value)
        // Write a floating-point number.
        case .double(let value): try single.encode(value)
        // Write a string.
        case .string(let value): try single.encode(value)
        // Write an array (each item encodes itself).
        case .array(let value): try single.encode(value)
        // Write an object (each value encodes itself).
        case .object(let value): try single.encode(value)
        }
    }
}

/// A coding key made from any text, so that fields the app does not name can be kept.
///
/// Swift's normal `CodingKeys` enum must list every field in advance. This type accepts any key string, which is
/// what lets `others(_:)` below find the fields the app has no property for.
struct AnyKey: CodingKey {
    // The JSON object key this value stands for.
    var stringValue: String
    // JSON objects here never use numeric keys, so there is no integer form.
    var intValue: Int? { nil }
    // The convenient form used throughout this file: AnyKey("uid").
    /// Makes a key from plain text; the convenient form used as AnyKey("uid").
    init(_ text: String) { stringValue = text }
    // Required by CodingKey: build from the key text the decoder found.
    /// Required by CodingKey: builds a key from the text the decoder found; never fails.
    init?(stringValue: String) { self.stringValue = stringValue }
    // Required by CodingKey: always fails, because integer keys are never used.
    /// Required by CodingKey: always fails, because integer keys are never used.
    init?(intValue: Int) { return nil }
}

/// Helpers for reading objects with any keys. `private` keeps them to this file.
private extension KeyedDecodingContainer where K == AnyKey {
    /// The value under a key, or a default when it is missing or null (the worker also treats both as unset).
    ///
    /// - Parameters:
    ///   - key: the JSON field name.
    ///   - fallback: the value to use when the field is absent or null.
    /// - Returns: the decoded value, or `fallback`.
    /// - Throws: a decoding error when the field is present but has the wrong shape.
    func value<T: Decodable>(_ key: String, _ fallback: T) throws -> T {
        // decodeIfPresent gives nil for a missing key and for null; `??` then supplies the default.
        (try decodeIfPresent(T.self, forKey: AnyKey(key))) ?? fallback
    }

    /// Every field whose key is not one the app names.
    ///
    /// - Parameter known: the field names the calling type has its own properties for.
    /// - Returns: the remaining fields as loose JSON, to be stored in the type's `rest`.
    /// - Throws: a decoding error if a leftover field cannot be read as JSON (not expected: any JSON is readable).
    func others(_ known: Set<String>) throws -> [String: JSONValue] {
        // The dictionary being built up.
        var rest: [String: JSONValue] = [:]
        // allKeys lists every key present in the object; skip the ones the app handles itself.
        for key in allKeys where !known.contains(key.stringValue) { rest[key.stringValue] = try decode(JSONValue.self, forKey: key) }
        // Hand back the unknown fields.
        return rest
    }
}

// MARK: - Times

/// A chapter time. The worker always returns whole nanoseconds. The editor may also hold a time as a picture number
/// or as milliseconds, which the worker turns into nanoseconds when it checks or saves (plan section 6.3); those two
/// are what the app sends, so that the exact time comes from the file's own picture times and not from the screen.
///
/// In JSON a time is either a bare integer (nanoseconds), `{"frame": N}` or `{"ms": T}`.
/// Matroska itself stores chapter times as nanoseconds (the ChapterTimeStart element).
enum ChapterTime: Equatable, Codable {
    // An exact time in nanoseconds from the start of the file (1 second = 1,000,000,000).
    case nanoseconds(Int64)
    /// Picture number, counted from 0 in the order the pictures are shown.
    case frame(Int) // the Int is the picture's number, counted from 0
    // A time typed or computed in milliseconds; fractions are allowed. Converted by the worker.
    case milliseconds(Double)

    /// Reads a time: a bare integer first, otherwise an object with a `frame` or `ms` key.
    ///
    /// - Parameter decoder: the decoder positioned at the time value.
    /// - Throws: `DecodingError.dataCorrupted` when the value is none of the three accepted shapes.
    init(from decoder: Decoder) throws {
        // First try the common case: the whole value is one integer. Both lookups use `try?` so a failure just falls through.
        if let single = try? decoder.singleValueContainer(), let value = try? single.decode(Int64.self) {
            // Store it as nanoseconds.
            self = .nanoseconds(value)
            // Done: skip the object cases.
            return
        }
        // Otherwise it must be an object such as {"frame": 12}; this throws if it is not an object at all.
        let keyed = try decoder.container(keyedBy: AnyKey.self)
        // A "frame" key means a picture number.
        if let frame = try keyed.decodeIfPresent(Int.self, forKey: AnyKey("frame")) {
            // Keep the picture number until the worker resolves it.
            self = .frame(frame)
        // An "ms" key means milliseconds.
        } else if let ms = try keyed.decodeIfPresent(Double.self, forKey: AnyKey("ms")) {
            // Keep the milliseconds until the worker converts them.
            self = .milliseconds(ms)
        } else {
            // Neither key: report the problem at the right place in the JSON, with a message the person can read.
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                    debugDescription: "A chapter time must be nanoseconds, {\"frame\": N} or {\"ms\": T}."))
        }
    }

    /// Writes a time in the same three shapes `init(from:)` accepts.
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Pick the JSON shape by case.
        switch self {
        case .nanoseconds(let value): // a time stored as exact nanoseconds is written as one plain integer
            // Exact times are written as a bare integer.
            var single = encoder.singleValueContainer()
            // Write the integer.
            try single.encode(value)
        case .frame(let number): // a time stored as a picture number is written as an object with a "frame" key
            // A picture number is written as {"frame": N}.
            var keyed = encoder.container(keyedBy: AnyKey.self)
            // Write the one key.
            try keyed.encode(number, forKey: AnyKey("frame"))
        case .milliseconds(let value): // a millisecond time is written as an object with its own key
            // Milliseconds are written as {"ms": T}.
            var keyed = encoder.container(keyedBy: AnyKey.self)
            // Write the one key.
            try keyed.encode(value, forKey: AnyKey("ms"))
        }
    }

    /// Nanoseconds when no picture table is needed to know them.
    ///
    /// - Returns: the time in nanoseconds, or nil for a picture number (only the file's picture times can convert it).
    var knownNanoseconds: Int64? {
        // Pick by case.
        switch self {
        // Already exact.
        case .nanoseconds(let value): return value
        // Milliseconds times one million is nanoseconds; `.rounded()` avoids cutting a value like 1.9999999 short.
        case .milliseconds(let value): return Int64((value * 1_000_000).rounded())
        // Unknown until the worker looks the picture up.
        case .frame: return nil
        }
    }
}

/// Showing and reading times the way the worker does: hours:minutes:seconds with up to nine decimal places (D-235).
///
/// The text forms must match `chapters.format_time` and `chapters.parse_time` in src/engine/chapters.py, so the app and the
/// worker agree about what a typed time means.
enum ChapterClock {
    // Nanoseconds in one second; the unit all chapter times are counted in.
    static let second: Int64 = 1_000_000_000

    /// "h:mm:ss.mmm", cut and not rounded, as `chapters.format_time` does.
    ///
    /// - Parameter nanoseconds: the time; a negative value is shown as zero.
    /// - Returns: the text, for example "1:02:03.456" (hours are not padded and may exceed 24).
    static func label(_ nanoseconds: Int64) -> String { label(nanoseconds, places: 3) }

    /// "h:mm:ss" with a number of decimal places, cut and not rounded, as `chapters.format_time(ns, places)` does (D-235).
    ///
    /// - Parameters:
    ///   - nanoseconds: the time; a negative value is shown as zero.
    ///   - places: decimal places from 0 to 9; a value outside that range is clamped.
    /// - Returns: the text, for example "1:02:03.456789012" for nine places (hours are not padded and may exceed 24).
    static func label(_ nanoseconds: Int64, places: Int) -> String {
        // A chapter cannot start before the file does, so clamp negatives to zero.
        let value = max(nanoseconds, 0)
        // Split into whole seconds and the leftover nanoseconds (integer division and remainder).
        let seconds = Int(value / second), rest = Int(value % second)
        // Hours are not padded; minutes and seconds take two digits.
        let clock = String(format: "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
        // The places wanted, kept between none and nine (a nanosecond is the finest unit).
        let kept = min(max(places, 0), 9)
        // No decimal places: just the clock.
        if kept == 0 { return clock }
        // The nanoseconds as nine digits with leading zeros, cut to the places wanted (cut, never rounded).
        return clock + "." + String(String(format: "%09d", rest).prefix(kept))
    }

    /// How many of the output's own time units make one second; mirrors `chapters.PER_SECOND` (D-235).
    ///
    /// - Parameter output: the worker's format name ("mkv", "webm", "mp4", "m4a", "mov", "mp3", "flac", "ogg").
    /// - Returns: a billion for Matroska (every nanosecond kept), 90,000 for the MP4 family, 1,000 for MP3, FLAC and Ogg;
    ///   nil for a name that is not a chapter output, so nothing is rounded for it.
    static func perSecond(_ output: String) -> Int64? {
        // Pick by format name.
        switch output.lowercased() {
        // Matroska stores whole nanoseconds.
        case "mkv", "webm", "mka": return second
        // The app's MP4 chapter track runs at 90,000 ticks a second (chapter_mp4.TICKS).
        case "mp4", "m4a", "m4b", "m4v", "mov": return 90_000
        // These keep thousandths of a second.
        case "mp3", "flac", "ogg", "ogm": return 1000
        // Anything else is unknown.
        default: return nil
        }
    }

    /// The whole units of 1/perSecond second nearest to a time; a time exactly halfway goes to the later unit, as
    /// `chapters.units` does (D-235). Integer arithmetic only, split so that a long time cannot overflow.
    ///
    /// - Parameters:
    ///   - nanoseconds: the time (not negative).
    ///   - perSecond: units in one second.
    static func units(_ nanoseconds: Int64, perSecond: Int64) -> Int64 {
        // Whole seconds are exact in any unit, so only the leftover part needs rounding.
        let whole = nanoseconds / second, rest = nanoseconds % second
        // floor((2 * rest * perSecond + second) / (2 * second)) is "nearest, halves later" without floats.
        return whole * perSecond + (2 * rest * perSecond + second) / (2 * second)
    }

    /// The time, in whole nanoseconds, that a file of this output holds for a chapter at `nanoseconds`; mirrors
    /// `chapters.saved_time` (D-235). The list being edited is never changed by this (D-119 point 4).
    ///
    /// - Parameters:
    ///   - nanoseconds: the exact stored time.
    ///   - output: the worker's format name; an unknown name leaves the time as it is.
    static func saved(_ nanoseconds: Int64, output: String) -> Int64 {
        // A negative time or an unknown output is left alone; Matroska keeps every nanosecond.
        guard nanoseconds > 0, let per = perSecond(output), per != second else { return nanoseconds }
        // Round to whole units, then turn the units back into nanoseconds with the same halves-later rule.
        let count = units(nanoseconds, perSecond: per)
        // Whole seconds first, so 2 * leftover * second cannot overflow.
        let whole = count / per, rest = count % per
        // Add half the divisor before dividing (2 * rest * second + per) / (2 * per), which rounds to nearest instead of cutting; the leftover is small, so nothing overflows.
        return whole * second + (2 * rest * second + per) / (2 * per)
    }

    /// How many decimal places the saved time is written with in the note under a time box (D-235, D-278): three for the
    /// formats that keep thousandths of a second, nine for the others.
    ///
    /// - Parameter output: the worker's format name.
    static func savedPlaces(for output: String) -> Int {
        // Three for the formats that keep thousandths, nine for the rest (an unknown output is shown in full).
        (perSecond(output) ?? second) > 1000 ? 9 : 3
    }

    /// A chapter time the way the editor always shows it: the exact stored time to nine decimal places, whatever the
    /// output keeps, as MKVToolNix does (D-278). Rounding to the output's unit happens only when a file is written.
    ///
    /// - Parameter nanoseconds: the exact stored time.
    static func shown(_ nanoseconds: Int64) -> String { label(nanoseconds, places: 9) }

    /// The note under a time box when the output would round the time, or nil when it would not (D-235 point 5).
    ///
    /// - Parameters:
    ///   - nanoseconds: the exact stored time.
    ///   - output: the worker's format name.
    /// - Returns: a sentence such as "MP3 files keep thousandths of a second, so this is saved as 0:00:41.175 (exactly 0:00:41.174500000)."
    static func roundingNote(_ nanoseconds: Int64, output: String) -> String? {
        // Rounding changes nothing for an exact unit, an unknown output or a negative time.
        let kept = saved(nanoseconds, output: output)
        // The rounding note is needed only when the saved time differs and the output has a known unit.
        guard kept != nanoseconds, let per = perSecond(output) else { return nil }
        // The format's name as the worker prints it in messages.
        let names = ["mp3": "MP3", "flac": "FLAC", "ogg": "Ogg", "ogm": "OGM", "mp4": "MP4", "m4a": "M4A", "m4b": "M4B",
                     "m4v": "M4V", "mov": "MOV"]
        // The output's display name, such as "MP3" or "Ogg"; an unknown output falls back to its upper-case text.
        let name = names[output.lowercased()] ?? output.uppercased()
        // The unit in words.
        let unit = per == 1000 ? "thousandths of a second" : "1/90,000 of a second"
        // The time as saved, to the places the output shows, and the stored time in full.
        let savedText = label(kept, places: savedPlaces(for: output))
        // The note: the output keeps the unit, so the stored time is saved as the rounded text (and the exact time is shown in full).
        return "\(name) files keep \(unit), so this is saved as \(savedText) (exactly \(label(nanoseconds, places: 9)))."
    }

    /// Nanoseconds from "h:mm:ss", "h:mm:ss.mmm" or "mm:ss.mmm" (a comma may stand for the point), as
    /// `chapters.parse_time` does. Nil when the text is not a time.
    ///
    /// The rules are strict: seconds are exactly two digits and at most 59, minutes are one or two digits (and at
    /// most 59 when hours are given), hours are one to four digits, the fraction is one to nine digits.
    ///
    /// - Parameter text: what the person typed.
    /// - Returns: the time in nanoseconds, or nil when the text does not fit those rules.
    static func parse(_ text: String) -> Int64? {
        // Ignore spaces at the ends and accept a European decimal comma by turning it into a point.
        let trimmed = text.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
        // Split at colons, keeping empty pieces so "1::2" is rejected rather than silently read as "1:2".
        let pieces = trimmed.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        // Only "mm:ss" (2 pieces) and "h:mm:ss" (3 pieces) are times; anything else is not.
        guard (2...3).contains(pieces.count) else { return nil }
        // Local helper: the number in `text` if it is all ASCII digits and has a permitted length.
        /// Local helper: the number in `text` if it is all ASCII digits and has a permitted length.
        func digits(_ text: String, _ counts: ClosedRange<Int>) -> Int64? {
            // `isASCII && isNumber` stops non-Western digits (for example Arabic-Indic) that Int64() would refuse anyway.
            guard counts.contains(text.count), text.allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
            // Convert the digit text to a number.
            return Int64(text)
        }
        // The last piece is "ss" or "ss.fraction"; split it at the point (keeping empties so "5." is rejected).
        let secondsText = pieces[pieces.count - 1].split(separator: ".", omittingEmptySubsequences: false).map(String.init)
        // Needs at most one point; seconds exactly two digits and below 60; minutes one or two digits.
        guard secondsText.count <= 2, let seconds = digits(secondsText[0], 2...2), seconds <= 59,
              // The second condition: the minutes piece, one or two digits.
              let minutes = digits(pieces[pieces.count - 2], 1...2) else { return nil }
        // Fraction of a second, in nanoseconds, zero when there is no point.
        var fraction: Int64 = 0
        // There is a point, so read the digits after it.
        if secondsText.count == 2 {
            // One to nine digits (nine is nanosecond precision).
            guard let value = digits(secondsText[1], 1...9) else { return nil }
            // Start with the digits as typed (for example "5" or "250").
            fraction = value
            // Scale up to nanoseconds: ".5" has 1 digit so multiply by ten eight times to reach 500,000,000.
            for _ in secondsText[1].count..<9 { fraction *= 10 }
        }
        // Hours default to zero for the "mm:ss" form.
        var hours: Int64 = 0
        // Three pieces: the first is hours.
        if pieces.count == 3 {
            // Hours one to four digits; with hours present, minutes must also be below 60.
            guard let value = digits(pieces[0], 1...4), minutes <= 59 else { return nil }
            // Keep the hours.
            hours = value
        }
        // Total whole seconds times a billion, plus the fraction.
        return (hours * 3600 + minutes * 60 + seconds) * second + fraction
    }
}

// MARK: - Names, chapters, sets and the document

/// A chapter or set name in one language. The language is a tag from the app's own list ("und" when none).
///
/// Matroska lets one chapter carry several names, each with a language (the ChapDisplay element). `rest` keeps any
/// other fields of the name unchanged.
struct ChapterName: Codable, Equatable {
    // The text shown for the chapter in this language.
    var name: String
    // A BCP 47 language tag such as "en" or "pt-BR"; "und" means undetermined.
    var language: String
    /// Kept as read (a Matroska country code); the editor does not change it.
    var country: String? // kept as read (a Matroska country code)
    // Fields of the name that the app does not know, kept for writing back.
    var rest: [String: JSONValue] = [:]

    // The JSON keys this type handles itself; everything else goes to `rest`.
    static let known: Set<String> = ["name", "language", "country"]

    /// Makes a name in code (for example for a new chapter).
    ///
    /// - Parameters:
    ///   - name: the text.
    ///   - language: the language tag; "und" when not given.
    ///   - country: an optional country code, kept as is.
    init(name: String, language: String = "und", country: String? = nil) {
        // Store each argument.
        self.name = name
        self.language = language // keep the language
        self.country = country // keep the country
    }

    /// Reads a name from the worker's JSON, with defaults for missing fields.
    ///
    /// - Parameter decoder: the decoder positioned at the name object.
    /// - Throws: a decoding error when a field has the wrong type.
    init(from decoder: Decoder) throws {
        // Open the JSON object with open-ended keys.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // A missing name becomes empty text.
        name = try c.value("name", "")
        // A missing language becomes "und".
        language = try c.value("language", "und")
        // The country stays nil when absent.
        country = try c.decodeIfPresent(String.self, forKey: AnyKey("country"))
        // Keep every field the app does not name.
        rest = try c.others(Self.known)
    }

    /// Writes the name, then the unknown fields.
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Open a JSON object with open-ended keys.
        var c = encoder.container(keyedBy: AnyKey.self)
        // The text.
        try c.encode(name, forKey: AnyKey("name"))
        // The language tag.
        try c.encode(language, forKey: AnyKey("language"))
        // Write the country only when there is one (nil is left out, not written as null).
        if let country { try c.encode(country, forKey: AnyKey("country")) }
        // Write back every unknown field exactly as read.
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }
}

/// A chapter's picture (D-126): the worker's description of a JPEG that sits in the session's picture folder as
/// `<sha256>.jpg`. The bytes never travel in the JSON.
struct ChapterPicture: Codable, Equatable {
    // SHA-256 of the picture bytes, in hex; also the file name in the picture folder.
    var sha256: String
    // Picture width in pixels.
    var width: Int
    // Picture height in pixels.
    var height: Int
    // Size of the picture file in bytes.
    var bytes: Int
    /// "kept" (read from the file), "file" (chosen by the person), "frame" (taken from the player) or "automatic".
    var origin: String // where the picture came from
    // A short text for where it came from (for example the chosen file's name); used in the spoken description.
    var label: String
    /// "jpeg" or "png": a picture already in a file is kept in the form it has (a PNG in a MOV stays a PNG).
    var format: String // the file format of the picture
    /// True when the colours were converted from HDR without the exact filter, so they are close but not exact (D-368). Written only when true.
    var approximate: Bool = false // false for every other picture

    /// Makes a picture description in code.
    ///
    /// - Parameters:
    ///   - sha256: hash of the bytes, also the file name stem.
    ///   - width: pixels across.
    ///   - height: pixels down.
    ///   - bytes: file size.
    ///   - origin: where it came from (see `origin`).
    ///   - label: a short note on its source.
    ///   - format: "jpeg" unless it is a PNG.
    ///   - approximate: true when the colours are an HDR approximation.
    init(sha256: String, width: Int, height: Int, bytes: Int, origin: String, label: String, format: String = "jpeg", approximate: Bool = false) {
        // Semicolons keep these one-line assignments together; each stores one argument.
        self.sha256 = sha256; self.width = width; self.height = height; self.bytes = bytes
        self.origin = origin; self.label = label; self.format = format // then the origin, label and format
        self.approximate = approximate // and the colour flag
    }

    /// Reads a picture description with defaults for anything missing.
    ///
    /// - Parameter decoder: the decoder positioned at the picture object.
    /// - Throws: a decoding error when a field has the wrong type.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // Empty hash if missing (the picture then simply cannot be found on disk).
        sha256 = try c.value("sha256", "")
        // Size fields default to zero.
        width = try c.value("width", 0)
        height = try c.value("height", 0) // height defaults to 0
        bytes = try c.value("bytes", 0) // byte count defaults to 0
        // A picture with no stated origin is treated as one chosen from a file.
        origin = try c.value("origin", "file")
        // No label by default.
        label = try c.value("label", "")
        // Older workers sent only JPEGs, so "jpeg" is the default.
        format = try c.value("format", "jpeg")
        // Pictures from older workers, and every picture that is not an HDR approximation, have no flag.
        approximate = try c.value("approximate", false)
    }

    /// Writes the picture description (there is no `rest` here: unknown picture fields are not kept).
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Open a JSON object.
        var c = encoder.container(keyedBy: AnyKey.self)
        // The hash.
        try c.encode(sha256, forKey: AnyKey("sha256"))
        // The format (jpeg or png).
        try c.encode(format, forKey: AnyKey("format"))
        // The pixel size.
        try c.encode(width, forKey: AnyKey("width"))
        try c.encode(height, forKey: AnyKey("height")) // and the height
        // The file size.
        try c.encode(bytes, forKey: AnyKey("bytes"))
        // Where it came from.
        try c.encode(origin, forKey: AnyKey("origin"))
        // The source note.
        try c.encode(label, forKey: AnyKey("label"))
        // The colour flag, only when true (so other pictures are written exactly as before).
        if approximate { try c.encode(true, forKey: AnyKey("approximate")) }
    }

    /// What VoiceOver reads for the picture.
    ///
    /// - Returns: for example "Chapter picture, 1280 by 720, taken from the video".
    var spoken: String {
        // Chained ternary: a chosen file with a label says where it was chosen from; a player frame says it came from the video; otherwise nothing is added.
        let from = origin == "file" && !label.isEmpty ? ", chosen from \(label)" : origin == "frame" ? ", taken from the video" : ""
        // Put the size and the optional source together.
        let colours = approximate ? ", colours approximate" : "" // HDR pictures say so
        // Put the size, the optional source and the colour note together.
        return "Chapter picture, \(width) by \(height)\(from)\(colours)"
    }

    /// "1280 by 720, 154 KB" for the details.
    ///
    /// The byte count is rounded to the nearest kilobyte (adding 512 before integer division by 1024) and never shown as less than 1 KB.
    var sizeText: String { "\(width) by \(height), \(max(1, (bytes + 512) / 1024)) KB" } // computed: "width by height, N KB"
}

/// One chapter: a start (and optional end) time, names, optional picture, and chapters nested inside it.
///
/// Matches the worker's chapter object (src/engine/chapters.py). The fields `uid`, `hidden`, `enabled`, `segmentUid` and
/// `segmentEditionUid` correspond to the Matroska ChapterUID, ChapterFlagHidden, ChapterFlagEnabled, ChapterSegmentUID
/// and ChapterSegmentEditionUID elements. Fields the app does not name are kept in `rest`.
struct Chapter: Codable, Equatable {
    // Unique id inside the file; 0 means "none yet" and is filled in by `fillUIDs()` or the worker at save.
    var uid: UInt64 = 0
    // When the chapter starts. Defaults to time zero.
    var start: ChapterTime = .nanoseconds(0)
    // When it ends; nil means "until the next chapter starts".
    var end: ChapterTime?
    // True when the chapter is hidden from the player's chapter menu.
    var hidden = false
    // False when the chapter is disabled (players skip it).
    var enabled = true
    // The chapter's names, one per language.
    var names: [ChapterName] = []
    // The segment (another file) this chapter links to, as lower-case hex text with spaces removed (the worker normalises it); nil when it links nowhere.
    var segmentUid: String?
    // Which edition of that other segment is meant.
    var segmentEditionUid: UInt64?
    // XML text of Matroska chapter child elements the worker does not model (src/engine/chapters.py reads them from the XML); kept and written back.
    var extra: [String] = []
    // Chapters nested inside this one (sub-chapters).
    var children: [Chapter] = []
    // The chapter's picture, if it has one (D-126).
    var picture: ChapterPicture?
    // Fields of the chapter that the app does not know, kept for writing back.
    var rest: [String: JSONValue] = [:]

    // The JSON keys this type handles itself; everything else goes to `rest`.
    static let known: Set<String> = ["uid", "start", "end", "hidden", "enabled", "names", "segmentUid",
                                     "segmentEditionUid", "extra", "children", "picture"]

    // An empty chapter at time zero, for `makeChapter` to fill in.
    /// An empty chapter at time zero, for `makeChapter` to fill in.
    init() {}

    /// Reads a chapter from the worker's JSON.
    ///
    /// - Parameter decoder: the decoder positioned at the chapter object.
    /// - Throws: `DecodingError.dataCorrupted` when there is no start time, or a decoding error for a bad field.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // No UID means 0, which later code treats as "not yet given".
        uid = try c.value("uid", 0)
        // A chapter without a start time is meaningless, so unlike other fields this one is required.
        guard c.contains(AnyKey("start")) else {
            // The error says the chapter has no start time, so the reply is rejected.
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "A chapter has no start time."))
        }
        // Decode the start (a bare integer, a frame or milliseconds).
        start = try c.decode(ChapterTime.self, forKey: AnyKey("start"))
        // The end is optional.
        end = try c.decodeIfPresent(ChapterTime.self, forKey: AnyKey("end"))
        // Not hidden unless the worker says so.
        hidden = try c.value("hidden", false)
        // Enabled unless the worker says otherwise.
        enabled = try c.value("enabled", true)
        // No names by default.
        names = try c.value("names", [])
        // Optional link to another segment.
        segmentUid = try c.decodeIfPresent(String.self, forKey: AnyKey("segmentUid"))
        segmentEditionUid = try c.decodeIfPresent(UInt64.self, forKey: AnyKey("segmentEditionUid")) // the link to another segment's edition, optional
        // No extra lines by default.
        extra = try c.value("extra", [])
        // Sub-chapters, decoded recursively.
        children = try c.value("children", [])
        // Optional picture.
        picture = try c.decodeIfPresent(ChapterPicture.self, forKey: AnyKey("picture"))
        // Keep every field the app does not name.
        rest = try c.others(Self.known)
    }

    /// Writes the chapter, then the unknown fields.
    ///
    /// Optional fields that are nil (`end`, `segmentUid`, `segmentEditionUid`) are written as JSON null, which the
    /// worker treats the same as missing. The picture is the exception and is left out when nil.
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Open a JSON object.
        var c = encoder.container(keyedBy: AnyKey.self)
        // Only write a picture when there is one.
        if let picture { try c.encode(picture, forKey: AnyKey("picture")) }
        // The id.
        try c.encode(uid, forKey: AnyKey("uid"))
        // The start time.
        try c.encode(start, forKey: AnyKey("start"))
        // The end time (null when nil).
        try c.encode(end, forKey: AnyKey("end"))
        // The two flags.
        try c.encode(hidden, forKey: AnyKey("hidden"))
        try c.encode(enabled, forKey: AnyKey("enabled")) // the enabled flag
        // The names.
        try c.encode(names, forKey: AnyKey("names"))
        // The segment link fields (null when nil).
        try c.encode(segmentUid, forKey: AnyKey("segmentUid"))
        try c.encode(segmentEditionUid, forKey: AnyKey("segmentEditionUid")) // the segment edition link, null when nil
        // The extra lines.
        try c.encode(extra, forKey: AnyKey("extra"))
        // The sub-chapters, each encoding itself.
        try c.encode(children, forKey: AnyKey("children"))
        // Write back every unknown field exactly as read.
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }

    /// The first name that has any text.
    ///
    /// - Returns: that name, or an empty string when every name is empty.
    var firstName: String { names.first { !$0.name.isEmpty }?.name ?? "" } // computed: the first name that is not empty, or ""

    /// This chapter and everything inside it, counted.
    ///
    /// - Returns: 1 plus the totals of all sub-chapters, at every depth (reduce adds up the children's own totals).
    var total: Int { 1 + children.reduce(0) { $0 + $1.total } } // computed: this chapter plus all of its descendants
}

/// One set of chapters, called an "edition" in Matroska (the EditionEntry element): a complete chapter list, of which
/// a file may hold several (for example a theatrical cut and a director's cut).
///
/// Matches the worker's edition object (src/engine/chapters.py). A set the editor cannot safely change is `readOnly` and is
/// written back from `raw` untouched (D-119).
struct ChapterEdition: Codable, Equatable {
    // Unique id inside the file; 0 means "none yet".
    var uid: UInt64 = 0
    // True for the one set players use when the person does not pick (JSON key "default"; `default` is a Swift keyword).
    var isDefault = false
    // True when the set is hidden from the player's menu.
    var hidden = false
    // True for an ordered set: its chapters are played in list order, possibly from other files.
    var ordered = false
    // Names for the set, one per language.
    var names: [ChapterName] = []
    // The set's top-level chapters.
    var chapters: [Chapter] = []
    /// A set that plays parts of the file, or of other files, in a set order: kept exactly, not editable (D-119).
    var readOnly = false // false for an ordinary editable set
    // A plain-English reason shown to the person for why the set is read-only.
    var readOnlyReason: String?
    /// The set's XML as it was read, written back unchanged when `readOnly` is true. Never shown or edited.
    var raw: String? // the set's XML kept so a save can write it back exactly
    // XML text of set-level child elements the worker does not model; kept and written back.
    var extra: [String] = []
    // Fields of the set that the app does not know, kept for writing back.
    var rest: [String: JSONValue] = [:]

    // The JSON keys this type handles itself; everything else goes to `rest`.
    static let known: Set<String> = ["uid", "default", "hidden", "ordered", "names", "chapters", "readOnly",
                                     "readOnlyReason", "raw", "extra"]

    // An empty set, for `addEdition` to fill in.
    /// An empty set, for `addEdition` to fill in.
    init() {}

    /// Reads a set from the worker's JSON, with defaults for missing fields.
    ///
    /// - Parameter decoder: the decoder positioned at the set object.
    /// - Throws: a decoding error when a field has the wrong type.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // UID 0 means "not given yet".
        uid = try c.value("uid", 0)
        // JSON key "default" maps to the property `isDefault`.
        isDefault = try c.value("default", false)
        // Plain flags default to false.
        hidden = try c.value("hidden", false)
        ordered = try c.value("ordered", false) // ordered sets play their chapters in the stored order
        // Names and chapters default to empty lists.
        names = try c.value("names", [])
        chapters = try c.value("chapters", []) // the set's chapters
        // Read-only information.
        readOnly = try c.value("readOnly", false)
        readOnlyReason = try c.decodeIfPresent(String.self, forKey: AnyKey("readOnlyReason")) // why the set is read-only, if it is
        raw = try c.decodeIfPresent(String.self, forKey: AnyKey("raw")) // the preserved XML
        // Unmodelled XML pieces.
        extra = try c.value("extra", [])
        // Keep every field the app does not name.
        rest = try c.others(Self.known)
    }

    /// Writes the set, then the unknown fields. Optional fields that are nil are written as JSON null.
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Open a JSON object.
        var c = encoder.container(keyedBy: AnyKey.self)
        // The id.
        try c.encode(uid, forKey: AnyKey("uid"))
        // The "default" flag under its JSON name.
        try c.encode(isDefault, forKey: AnyKey("default"))
        // The other flags.
        try c.encode(hidden, forKey: AnyKey("hidden"))
        try c.encode(ordered, forKey: AnyKey("ordered")) // the ordered flag
        // Names and chapters (each element encodes itself).
        try c.encode(names, forKey: AnyKey("names"))
        try c.encode(chapters, forKey: AnyKey("chapters")) // the chapters, each encoding itself
        // The read-only flag, its reason and the preserved XML (null when nil).
        try c.encode(readOnly, forKey: AnyKey("readOnly"))
        try c.encode(readOnlyReason, forKey: AnyKey("readOnlyReason")) // why the set is read-only, or null
        try c.encode(raw, forKey: AnyKey("raw")) // the preserved XML, or null
        // The unmodelled XML pieces.
        try c.encode(extra, forKey: AnyKey("extra"))
        // Write back every unknown field exactly as read.
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }

    /// The first name that has any text.
    ///
    /// - Returns: that name, or an empty string when every name is empty.
    var firstName: String { names.first { !$0.name.isEmpty }?.name ?? "" } // computed: the first name that is not empty, or ""
}

/// Where a row is: a set (empty `chapter`) or a chapter inside it, by position at each level.
///
/// Positions (not UIDs) are used because they are what the tree shows; they change when rows are added, removed or
/// sorted, which is why `ChapterDocument.path(ofChapter:)` exists to find a chapter again by UID.
struct ChapterPath: Hashable {
    // Position of the set in the document's list of sets.
    var edition: Int
    // Position at each level of nesting: [2, 0] is the first sub-chapter of the third top-level chapter. Empty means the set itself.
    var chapter: [Int] = []

    // True when this path names a set rather than a chapter.
    var isEdition: Bool { chapter.isEmpty }
    /// 0 for a set, 1 for a chapter at the top level of its set, and so on.
    var depth: Int { chapter.count } // computed: 0 for a set, 1 for a top-level chapter and so on
    // A text identifier such as "e0/2/1", stable for one position, for use as a SwiftUI row id.
    var id: String { "e\(edition)" + chapter.map { "/\($0)" }.joined() }

    /// The set or chapter that holds this one. Nil for a set.
    var parent: ChapterPath? {
        // A set has no parent; otherwise drop the last position to go up one level (a top-level chapter's parent is its set).
        isEdition ? nil : ChapterPath(edition: edition, chapter: Array(chapter.dropLast()))
    }

    /// The path of the child at `position` inside this row.
    ///
    /// - Parameter position: the child's place in this row's list.
    /// - Returns: this path with `position` added at the end.
    func child(_ position: Int) -> ChapterPath { ChapterPath(edition: edition, chapter: chapter + [position]) }

    /// True when `other` is this row or inside it.
    ///
    /// - Parameter other: the path to test.
    func contains(_ other: ChapterPath) -> Bool {
        // Same set, and this path's positions are the start of the other's positions (a path counts as containing itself).
        other.edition == edition && other.chapter.starts(with: chapter)
    }
}

/// A set or a chapter taken from one list, to be put into another (Copy to Another File).
enum ChapterClip: Equatable {
    // A whole set with all its chapters.
    case edition(ChapterEdition)
    // One chapter with its sub-chapters.
    case chapter(Chapter)
}

/// The whole chapter list of one file: every set, and where the chapters came from.
///
/// This is the value the editor edits and the exact JSON the worker reads and writes under its "document" key. It
/// holds the editing rules that need no window (finding, adding, removing, copying, sorting); bulk changes such as
/// shifting every time are done by the worker instead.
struct ChapterDocument: Codable, Equatable {
    // Which kind of source the chapters were read from (default "mkv"); set by the worker.
    var origin = "mkv"
    // The sets, in the order shown.
    var editions: [ChapterEdition] = []
    // Fields of the document that the app does not know, kept for writing back.
    var rest: [String: JSONValue] = [:]

    // The JSON keys this type handles itself; everything else goes to `rest`.
    static let known: Set<String> = ["origin", "editions"]

    /// The interface limit on nesting (the same as the worker's `MAX_DEPTH`).
    static let deepest = 8 // 8, the worker's MAX_DEPTH

    // An empty document, with no sets.
    /// An empty document with no sets.
    init() {}

    /// Reads the document from the worker's JSON.
    ///
    /// - Parameter decoder: the decoder positioned at the document object.
    /// - Throws: `DecodingError.dataCorrupted` when there is no "editions" key, or a decoding error for a bad field.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // A missing origin is assumed to be Matroska.
        origin = try c.value("origin", "mkv")
        // An absent list of sets is an error (an empty list is fine), because it means the reply is not a chapter document.
        guard c.contains(AnyKey("editions")) else {
            // The error says the document has no sets, so the reply is rejected.
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "The chapter document has no sets."))
        }
        // Decode every set.
        editions = try c.decode([ChapterEdition].self, forKey: AnyKey("editions"))
        // Keep every field the app does not name.
        rest = try c.others(Self.known)
    }

    /// Writes the document, then the unknown fields.
    ///
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Open a JSON object.
        var c = encoder.container(keyedBy: AnyKey.self)
        // The origin.
        try c.encode(origin, forKey: AnyKey("origin"))
        // The sets.
        try c.encode(editions, forKey: AnyKey("editions"))
        // Write back every unknown field exactly as read.
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }

    // MARK: Looking

    /// The set at a path.
    ///
    /// - Parameter path: a path; only its set position is used.
    /// - Returns: the set, or nil when the position is out of range.
    func edition(_ path: ChapterPath) -> ChapterEdition? {
        // `indices.contains` is the safe bounds check, so a stale path returns nil instead of crashing.
        editions.indices.contains(path.edition) ? editions[path.edition] : nil
    }

    /// The chapter at a path.
    ///
    /// - Parameter path: a path that names a chapter.
    /// - Returns: the chapter, or nil when the path names a set or any position is out of range.
    func chapter(at path: ChapterPath) -> Chapter? {
        // Need an existing set and a path that goes below it.
        guard let edition = edition(path), !path.isEdition else { return nil }
        // Start with the set's top-level chapters.
        var list = edition.chapters
        // The chapter reached so far.
        var found: Chapter?
        // Walk down one level for each position in the path.
        for position in path.chapter {
            // A position past the end of the current list means the path is stale.
            guard list.indices.contains(position) else { return nil }
            // Remember this chapter; the last one remembered is the answer.
            found = list[position]
            // Descend into its sub-chapters for the next position.
            list = list[position].children
        }
        // The chapter at the end of the path.
        return found
    }

    /// True when the path names a set or chapter that exists now.
    ///
    /// - Parameter path: the path to test.
    func exists(_ path: ChapterPath) -> Bool { path.isEdition ? edition(path) != nil : chapter(at: path) != nil }

    /// A set is editable unless it plays other parts in a set order (D-119).
    ///
    /// - Parameter path: any path; only its set is looked at.
    /// - Returns: false when the set is read-only or does not exist (a missing set is treated as not editable).
    func isEditable(_ path: ChapterPath) -> Bool { !(edition(path)?.readOnly ?? true) }

    /// Every chapter and set path, parents first, in the order the tree shows them.
    var allPaths: [ChapterPath] {
        // The list being built.
        var found: [ChapterPath] = []
        // Local recursive helper: add every chapter of `list` and then its sub-chapters, depth first.
        /// Local recursive helper: adds every chapter of `list` and then its sub-chapters, depth first.
        func visit(_ list: [Chapter], _ base: ChapterPath) {
            // enumerated() gives the position of each chapter.
            for (position, chapter) in list.enumerated() {
                // This chapter's own path.
                let here = base.child(position)
                // Parent before children.
                found.append(here)
                // Then everything inside it.
                visit(chapter.children, here)
            }
        }
        // Go through the sets in order.
        for (number, edition) in editions.enumerated() {
            // The set's own path has no chapter positions.
            let here = ChapterPath(edition: number)
            // The set comes before its chapters.
            found.append(here)
            // Then all its chapters.
            visit(edition.chapters, here)
        }
        // The complete list.
        return found
    }

    /// Where the chapter with this UID is now (UIDs, unlike positions, survive adding and sorting).
    ///
    /// - Parameter uid: the chapter's UID.
    /// - Returns: its current path, or nil when no chapter has that UID. UID 0 matches chapters that have no UID yet, so callers should not look up 0.
    func path(ofChapter uid: UInt64) -> ChapterPath? {
        // Scan every path in tree order, skipping sets, for the first chapter with a matching UID.
        allPaths.first { !$0.isEdition && chapter(at: $0)?.uid == uid }
    }

    /// The same document with every start and end time taken from `other`, which has the same sets and chapters with
    /// their times turned into nanoseconds by the worker. Nil when the two are not shaped the same.
    ///
    /// - Parameter other: the worker's checked copy of this document (same layout, times in nanoseconds).
    /// - Returns: this document with the times replaced, or nil when set counts or any chapter counts differ.
    func takingTimes(from other: ChapterDocument) -> ChapterDocument? {
        // Different numbers of sets cannot be matched up.
        guard editions.count == other.editions.count else { return nil }
        // Local recursive helper: copy times from `theirs` onto `mine`, level by level.
        /// Local recursive helper: copies the times of the worker's list onto ours, level by level.
        func copy(_ mine: [Chapter], _ theirs: [Chapter]) -> [Chapter]? {
            // Lists of different lengths cannot be paired.
            guard mine.count == theirs.count else { return nil }
            // The rebuilt list.
            var result: [Chapter] = []
            // zip pairs each of my chapters with the worker's chapter at the same position.
            for (a, b) in zip(mine, theirs) {
                // Start from my chapter so names, pictures and unsaved edits are kept.
                var chapter = a
                // Take only the times from the worker's copy.
                chapter.start = b.start
                chapter.end = b.end // and the end
                // Do the same for the sub-chapters; any mismatch below makes the whole result nil.
                guard let children = copy(a.children, b.children) else { return nil }
                // Store the sub-chapters with their new times.
                chapter.children = children
                // Add the finished chapter.
                result.append(chapter)
            }
            // The list with times replaced.
            return result
        }
        // Work on a copy of this document (structs are copied by value).
        var result = self
        // Handle each set in turn.
        for number in editions.indices {
            // Copy the times for this set's chapters, giving up if the shapes differ.
            guard let list = copy(editions[number].chapters, other.editions[number].chapters) else { return nil }
            // Put the updated chapters into the result.
            result.editions[number].chapters = list
        }
        // The document with exact times.
        return result
    }

    /// How many chapters the document has, at every depth, not counting sets.
    var chapterCount: Int { editions.reduce(0) { $0 + $1.chapters.reduce(0) { $0 + $1.total } } } // computed: counts chapters at every depth, not sets

    /// Every UID in use, so that a new one never clashes.
    ///
    /// - Returns: the non-zero UIDs of all sets and chapters (0 means "no UID yet" and is not counted).
    var usedUIDs: Set<UInt64> {
        // The set being built.
        var used = Set<UInt64>()
        // Local recursive helper: record each chapter's UID (when set) and then those of its sub-chapters.
        /// Local recursive helper: records each chapter's UID (when set) and then the UIDs of its sub-chapters.
        func visit(_ list: [Chapter]) { for chapter in list { if chapter.uid != 0 { used.insert(chapter.uid) }; visit(chapter.children) } }
        // Record each set's UID, then every chapter inside it.
        for edition in editions { if edition.uid != 0 { used.insert(edition.uid) }; visit(edition.chapters) }
        // All UIDs found.
        return used
    }

    /// A random non-zero 64-bit UID that is not in use. `used` gains it.
    ///
    /// - Parameter used: the UIDs already taken; the new one is added so the next call avoids it too.
    /// - Returns: the new UID. Matroska requires UIDs to be non-zero, hence the range starts at 1.
    static func newUID(avoiding used: inout Set<UInt64>) -> UInt64 {
        // Loop until an unused value turns up (a clash is astronomically unlikely, but possible).
        while true {
            // A random value from 1 to the largest 64-bit unsigned number.
            let value = UInt64.random(in: 1...UInt64.max)
            // `insert` reports whether the value was new; if so, it is now recorded and can be returned.
            if used.insert(value).inserted { return value }
        }
    }

    // MARK: Changing (the app's own changes; bulk changes are done by the worker)

    /// Change one chapter in place. False when there is no such chapter or its set cannot be edited.
    ///
    /// - Parameters:
    ///   - path: the chapter to change (a set path returns false).
    ///   - change: a closure that edits the chapter it is given.
    /// - Returns: true when the closure ran.
    @discardableResult
    mutating func update(_ path: ChapterPath, _ change: (inout Chapter) -> Void) -> Bool {
        // Refuse read-only or missing sets, and refuse set paths (use `updateEdition` for those).
        guard isEditable(path), !path.isEdition else { return false }
        // Local recursive helper: follow `positions` down through the lists and apply `change` at the end.
        /// Local recursive helper: follows `positions` down through the lists and applies `change` at the end.
        func apply(_ list: inout [Chapter], _ positions: ArraySlice<Int>) -> Bool {
            // Stop when there is no position left or it is out of range.
            guard let first = positions.first, list.indices.contains(first) else { return false }
            // Last position: this is the chapter to change; `&list[first]` passes it by reference so the edit sticks.
            if positions.count == 1 { change(&list[first]); return true }
            // Otherwise go one level down into its sub-chapters with the remaining positions.
            return apply(&list[first].children, positions.dropFirst())
        }
        // Start at the set's top-level list; `[...]` makes an ArraySlice of all positions.
        return apply(&editions[path.edition].chapters, path.chapter[...])
    }

    /// Change one set in place.
    ///
    /// - Parameters:
    ///   - number: the set's position.
    ///   - change: a closure that edits the set it is given.
    /// - Returns: false when there is no such set or it is read-only; true when the closure ran.
    @discardableResult
    mutating func updateEdition(_ number: Int, _ change: (inout ChapterEdition) -> Void) -> Bool {
        // Refuse a missing or read-only set.
        guard editions.indices.contains(number), !editions[number].readOnly else { return false }
        // Let the caller edit it in place.
        change(&editions[number])
        // Tell the caller it worked.
        return true
    }

    /// A new, empty set with its own UID. Exactly one set is the default, so the first one made is.
    ///
    /// - Parameter index: where to insert it; values outside the list are moved to the nearest end.
    /// - Returns: the new set's path.
    @discardableResult
    mutating func addEdition(at index: Int) -> ChapterPath {
        // UIDs already taken, so the new one is different.
        var used = usedUIDs
        // A blank set.
        var edition = ChapterEdition()
        // Give it a fresh UID.
        edition.uid = Self.newUID(avoiding: &used)
        // It becomes the default only when no existing set already is.
        edition.isDefault = !editions.contains { $0.isDefault }
        // Clamp the requested place to 0...count so `insert` cannot crash.
        let place = min(max(index, 0), editions.count)
        // Add it to the list.
        editions.insert(edition, at: place)
        // Tell the caller where it went.
        return ChapterPath(edition: place)
    }

    /// A chapter with one name, a UID of its own and a start time.
    ///
    /// The chapter is returned, not inserted; call `insert(_:into:at:)` to add it.
    ///
    /// - Parameters:
    ///   - start: when it starts.
    ///   - name: its name.
    ///   - language: the name's language tag ("und" by default).
    /// - Returns: the new chapter.
    func makeChapter(start: ChapterTime, name: String, language: String = "und") -> Chapter {
        // UIDs already taken.
        var used = usedUIDs
        // A blank chapter.
        var chapter = Chapter()
        // A fresh UID.
        chapter.uid = Self.newUID(avoiding: &used)
        // The start time.
        chapter.start = start
        // The one name.
        chapter.names = [ChapterName(name: name, language: language)]
        // The finished chapter.
        return chapter
    }

    /// Put a chapter in the list that `parent` names (a set, or a chapter for a sub-chapter) at `index`.
    /// Returns where it went, or nil when the set cannot be edited or the nesting would be too deep.
    ///
    /// - Parameters:
    ///   - chapter: the chapter to add.
    ///   - parent: a set path (add at top level) or a chapter path (add as its sub-chapter).
    ///   - index: where in that list; values outside the list are moved to the nearest end.
    /// - Returns: the new chapter's path, or nil on refusal.
    @discardableResult
    mutating func insert(_ chapter: Chapter, into parent: ChapterPath, at index: Int) -> ChapterPath? {
        // Refuse read-only sets and anything that would nest deeper than `deepest` (the worker's limit).
        guard isEditable(parent), parent.depth + 1 <= Self.deepest else { return nil }
        // Local helper: clamp the index, insert into the given list and report where it landed.
        /// Local helper: clamps the index, inserts into the given list and reports where it landed.
        func put(_ list: inout [Chapter]) -> Int {
            // Keep the index inside 0...count.
            let place = min(max(index, 0), list.count)
            // Insert the chapter.
            list.insert(chapter, at: place)
            // Tell the caller the final position.
            return place
        }
        // The position that was actually used.
        var place = 0
        // Parent is a set: insert into its top-level list.
        if parent.isEdition {
            place = put(&editions[parent.edition].chapters) // insert into the set's own chapter list
        } else {
            // Parent is a chapter: insert into its children through `update`, which also checks it exists.
            guard update(parent, { place = put(&$0.children) }) else { return nil }
        }
        // The new chapter is a child of `parent` at the position used.
        return parent.child(place)
    }

    /// Remove a set or chapter. A removed default set hands the flag to the first one left.
    ///
    /// - Parameter path: what to remove.
    /// - Returns: false when it is in a read-only or missing set, or the path is not valid; true when removed.
    @discardableResult
    mutating func remove(_ path: ChapterPath) -> Bool {
        // Refuse read-only or missing sets.
        guard isEditable(path) else { return false }
        // Removing a whole set.
        if path.isEdition {
            // Remember whether it carried the default flag.
            let wasDefault = editions[path.edition].isDefault
            // Take it out.
            editions.remove(at: path.edition)
            // Pass the default flag to the first remaining set that is not read-only (a read-only set cannot be changed, so it is skipped).
            if wasDefault, let first = editions.firstIndex(where: { !$0.readOnly }) { editions[first].isDefault = true }
            // Done.
            return true
        }
        // A chapter goes through the several-at-once path with a list of one, so the gap and numbering rules (D-346) apply.
        return removeChapters([path])
    }

    /// Remove one or more chapters. In a plain list the next chapter takes over the deleted chapter's start so no gap is
    /// left, and generated "Chapter N" names are counted again (D-346, `ChapterListRules.removing`). An ordered or linked
    /// list is only cut, never changed otherwise.
    ///
    /// - Parameter paths: the chapters to remove (a path inside another listed chapter is dropped with its parent).
    /// - Returns: false when any path is a set, in a read-only or missing set, or not valid (nothing changes then); true when all were removed.
    @discardableResult
    mutating func removeChapters(_ paths: [ChapterPath]) -> Bool {
        // Only valid, editable chapters; one bad path refuses the whole request so the list never half-changes.
        guard !paths.isEmpty, paths.allSatisfy({ !$0.isEdition && isEditable($0) && exists($0) }) else { return false }
        // A chapter inside another chosen chapter goes with it, and its position would shift, so it is left out.
        let wanted = Set(paths).filter { path in
            !paths.contains { $0 != path && $0.contains(path) }
        }
        // Group the positions by the list that holds them.
        var groups: [ChapterPath: Set<Int>] = [:]
        for path in wanted { if let parent = path.parent, let last = path.chapter.last { groups[parent, default: []].insert(last) } }
        // Deeper lists first: cutting a deeper list never moves a shallower position.
        for parent in groups.keys.sorted(by: { $0.depth > $1.depth }) {
            // The positions to remove from this list.
            let positions = groups[parent] ?? []
            // Whether the set is ordered (its order is the play order, so its times are left alone).
            let ordered = editions[parent.edition].ordered
            if parent.isEdition {
                editions[parent.edition].chapters = ChapterListRules.removing(positions, from: editions[parent.edition].chapters, plain: !ordered)
            } else {
                update(parent) { $0.children = ChapterListRules.removing(positions, from: $0.children, plain: !ordered) }
            }
        }
        return true
    }

    /// Count the generated names in one list again after a chapter was added (D-418, same rule as deleting, D-346).
    mutating func renumberGeneratedNames(in parent: ChapterPath) {
        guard editions.indices.contains(parent.edition) else { return }
        let plain = !editions[parent.edition].ordered
        if parent.isEdition {
            editions[parent.edition].chapters = ChapterListRules.renumbered(editions[parent.edition].chapters, plain: plain)
        } else {
            update(parent) { $0.children = ChapterListRules.renumbered($0.children, plain: plain) }
        }
    }

    /// Move a set up or down among the sets. Returns its new place.
    ///
    /// - Parameters:
    ///   - number: the set's position.
    ///   - step: -1 for up, 1 for down (any distance works, as long as the target exists).
    /// - Returns: the new position, or nil when either position is out of range.
    @discardableResult
    mutating func moveEdition(_ number: Int, by step: Int) -> Int? {
        // Where it would end up.
        let target = number + step
        // Both ends must exist.
        guard editions.indices.contains(number), editions.indices.contains(target) else { return nil }
        // Swap the two sets (note: with a step larger than 1 this swaps rather than shifts).
        editions.swapAt(number, target)
        // The set's new place.
        return target
    }

    /// Move a chapter up or down among its siblings. Only a chapter of an ordered set can be moved, because only there
    /// does the stored order mean something (the play order); a simple set stays in time order (D-278, #250).
    ///
    /// - Parameters:
    ///   - path: the chapter.
    ///   - step: -1 for up, 1 for down.
    /// - Returns: the chapter's new path, or nil when it is not in an editable ordered set or has nowhere to go.
    @discardableResult
    mutating func moveChapter(_ path: ChapterPath, by step: Int) -> ChapterPath? {
        // Only a chapter in an editable, ordered set.
        guard !path.isEdition, isEditable(path), editions[path.edition].ordered,
              // The second part of the guard: the chapter needs a parent and a position in it.
              let parent = path.parent, let position = path.chapter.last else { return nil }
        // Where it would end up.
        let target = position + step
        // Local helper: swap two neighbours in a list when both exist.
        /// Local helper: swaps two neighbours in a list when both exist.
        func swap(_ list: inout [Chapter]) -> Bool {
            // Both places must exist.
            guard list.indices.contains(position), list.indices.contains(target) else { return false }
            // Neighbours change places; a step of one is the only use.
            list.swapAt(position, target)
            return true // report that the swap happened
        }
        // The result, set inside the branch below.
        var moved = false
        // A top-level chapter lives in the set's list.
        if parent.isEdition {
            moved = swap(&editions[path.edition].chapters) // the chapter is at the top level of its set
        // A nested chapter lives in its parent's children.
        } else {
            // `update` finds the parent and lets the closure change its children; it returns false when the parent is missing.
            var done = false
            // `_ =` discards the result; the closure does the swap and records whether it happened.
            _ = update(parent) { done = swap(&$0.children) }
            moved = done // keep the outcome
        }
        // The new path, or nil when nothing moved.
        return moved ? parent.child(target) : nil
    }

    /// A deep copy of a set or chapter with new UIDs everywhere. A copy of a set is never the default one.
    ///
    /// - Parameter path: what to copy.
    /// - Returns: the copy as a `ChapterClip`, or nil when the path does not exist.
    func copy(of path: ChapterPath) -> ChapterClip? {
        // UIDs already taken; every UID handed out below is added to it so copies never clash with each other.
        var used = usedUIDs
        // Local recursive helper: copy a chapter and all its sub-chapters with new UIDs.
        /// Local recursive helper: copies a chapter and all its sub-chapters with new UIDs.
        func renew(_ chapter: Chapter) -> Chapter {
            // Structs are copied by value, so this is an independent copy.
            var clone = chapter
            // A fresh UID.
            clone.uid = Self.newUID(avoiding: &used)
            // A copy is not the chapter its MP3 frame belongs to: it loses the frame's id (so it never takes the
            // original's picture or link) but keeps the list of parts, so the checks can say it gets none.
            clone.rest.removeValue(forKey: "id3Element")
            // Renew the sub-chapters too (map passes each one to this function).
            clone.children = chapter.children.map(renew)
            // The renewed copy.
            return clone
        }
        // Copying a set.
        if path.isEdition {
            // A missing set gives nil.
            guard var clone = edition(path) else { return nil }
            // A set that links to other files or carries chapter commands is kept exactly as it is and is never copied:
            // a copy would have to be written from the model and would silently lose those links and commands. A
            // same-file ordered set is copied and stays ordered (D-278); its chapters keep their stored order.
            guard !clone.readOnly else { return nil }
            // New UID for the set.
            clone.uid = Self.newUID(avoiding: &used)
            // Two sets cannot both be the default, so the copy is not.
            clone.isDefault = false
            // The copy is an editable set, so drop the preserved XML (it holds none for an editable set, but be sure).
            clone.raw = nil
            // Renew every chapter inside.
            clone.chapters = clone.chapters.map(renew)
            // Wrap as a set clip.
            return .edition(clone)
        }
        // Copying a chapter: `Optional.map` gives nil when the chapter does not exist.
        return chapter(at: path).map { .chapter(renew($0)) }
    }

    /// Put a copied item in this list. A set goes after the last one; a chapter goes at the top level of the
    /// first editable set (a new set is made when there is none), in time order where the times are known.
    ///
    /// Unlike `copy(of:)`, a UID is kept when it is non-zero and not already used here, because a clip from another
    /// file normally has UIDs that do not clash.
    ///
    /// - Parameter clip: what to paste.
    /// - Returns: the pasted item's path, or nil when no place could be found.
    @discardableResult
    mutating func paste(_ clip: ChapterClip) -> ChapterPath? {
        // UIDs already taken in this document; each pasted UID is added.
        var used = usedUIDs
        // Local recursive helper: keep a chapter's UID unless it is missing or clashes, then do the same below it.
        /// Local recursive helper: keeps a chapter's UID unless it is missing or clashes, then does the same below it.
        func renew(_ chapter: Chapter) -> Chapter {
            // An independent copy.
            var clone = chapter
            // Replace a zero or already-used UID with a new one; otherwise keep it.
            clone.uid = clone.uid == 0 || used.contains(clone.uid) ? Self.newUID(avoiding: &used) : clone.uid
            // Record the UID so later chapters in the same clip cannot reuse it.
            used.insert(clone.uid)
            // Same treatment for the sub-chapters.
            clone.children = chapter.children.map(renew)
            // The renewed copy.
            return clone
        }
        // A clip is either a set or a chapter.
        switch clip {
        case .edition(var edition): // a clip holding a whole set
            // Same UID rule for the set itself.
            edition.uid = edition.uid == 0 || used.contains(edition.uid) ? Self.newUID(avoiding: &used) : edition.uid
            // Record it.
            used.insert(edition.uid)
            // Apply the rule to every chapter inside.
            edition.chapters = edition.chapters.map(renew)
            // It is the default only when this document has no default yet.
            edition.isDefault = !editions.contains { $0.isDefault }
            // Add it after the last set.
            editions.append(edition)
            // Its path is the last position.
            return ChapterPath(edition: editions.count - 1)
        case .chapter(let chapter): // a clip holding one chapter
            // The first set that is not read-only.
            var number = editions.firstIndex { !$0.readOnly }
            // None found (or no sets at all): make a new set at the end.
            if number == nil { number = addEdition(at: editions.count).edition }
            // `number` is set by now; the guard only unwraps it.
            guard let target = number else { return nil }
            // The chapter with its UIDs checked.
            let fresh = renew(chapter)
            // An ordered set plays in stored order, so the pasted chapter goes last rather than in time order (D-278).
            if editions[target].ordered { return insert(fresh, into: ChapterPath(edition: target), at: editions[target].chapters.count) }
            // Find the first top-level chapter that starts after the new one, so the new one goes before it; the `?? count` puts it last when none does.
            let place = editions[target].chapters.firstIndex {
                // If either time is a picture number (unknown), do not treat it as later: the new chapter then goes after it.
                guard let before = $0.start.knownNanoseconds, let mine = fresh.start.knownNanoseconds else { return false }
                // Later start means the new chapter belongs before this one.
                return before > mine
            } ?? editions[target].chapters.count
            // `insert` checks the set is editable and returns the new path.
            return insert(fresh, into: ChapterPath(edition: target), at: place)
        }
    }

    /// Put every list of every simple set in time order where the times are known, parents' children too. Ordered and
    /// read-only sets are left alone (see the loop below). Chapters whose time is a picture
    /// number keep their place until the worker has turned the number into a time (`nanoseconds` knows it when it can).
    ///
    /// The sort is stable: chapters with equal times keep their current order. A list in which any chapter has an
    /// unknown time is left as it is (only that list; its children are still sorted).
    ///
    /// - Parameter nanoseconds: a function that gives a chapter time in nanoseconds, or nil when it cannot be known yet.
    mutating func sortByTime(_ nanoseconds: (ChapterTime) -> Int64?) {
        // Local recursive helper: return `list` sorted, with every sub-list sorted first.
        /// Local recursive helper: returns `list` sorted, with every sub-list sorted first.
        func sorted(_ list: [Chapter]) -> [Chapter] {
            // Sort each chapter's children first (this one-line closure copies the chapter, replaces its children and returns it).
            let ordered = list.map { chapter -> Chapter in var copy = chapter; copy.children = sorted(chapter.children); return copy }
            // The start time of each chapter, in nanoseconds or nil.
            let keys = ordered.map { nanoseconds($0.start) }
            // If any time is unknown, keep this level's order.
            guard !keys.contains(where: { $0 == nil }) else { return ordered }
            // Pair each chapter with its key, number the pairs (enumerated) so ties break by original position, and sort by (time, position).
            return zip(ordered, keys).enumerated()
                // Tuple comparison: time first, then original position; `!` is safe because nil keys were excluded above.
                .sorted { ($0.element.1!, $0.offset) < ($1.element.1!, $1.offset) }
                // Drop the pairing and numbering, keeping the chapters.
                .map { $0.element.0 }
        }
        // Skip read-only sets (written back exactly as read) and ordered sets (the stored order is the play order, so
        // sorting would silently change what plays, D-278).
        for number in editions.indices where !editions[number].readOnly && !editions[number].ordered {
            // Replace the set's chapters with the sorted ones.
            editions[number].chapters = sorted(editions[number].chapters)
        }
    }

    /// Give every chapter and set with no UID one, as the worker does at save, so that the editor shows what is written.
    mutating func fillUIDs() {
        // UIDs already taken.
        var used = usedUIDs
        // Local recursive helper: give a UID to each chapter that has none, then to its sub-chapters.
        /// Local recursive helper: gives a UID to each chapter that has none, then to its sub-chapters.
        func fill(_ list: inout [Chapter]) {
            // Work by position so the changes are made in place.
            for position in list.indices {
                // Only chapters with UID 0 get a new one.
                if list[position].uid == 0 { list[position].uid = Self.newUID(avoiding: &used) }
                // Then the sub-chapters.
                fill(&list[position].children)
            }
        }
        // Go through every set, read-only ones included (Reason not recorded: a read-only set is written back from `raw`, so a UID given here may not reach the file).
        for number in editions.indices {
            // Give the set a UID when it has none.
            if editions[number].uid == 0 { editions[number].uid = Self.newUID(avoiding: &used) }
            // Then its chapters.
            fill(&editions[number].chapters)
        }
    }
}

// MARK: - What the worker says

/// One thing the checks found (plan section 6.5). Errors stop Save; warnings do not.
struct ChapterProblem: Decodable, Equatable, Identifiable {
    // "error" or "warning".
    var level: String
    // A short machine-readable name for the kind of problem.
    var code: String
    // The sentence shown to the person.
    var message: String
    // Position of the set the problem is in, when it names one.
    var edition: Int?
    // Chapter positions inside that set; empty when the problem is about the set itself.
    var path: [Int]
    // The name of a fix the editor can apply (see `fixTitle`), or nil when there is none.
    var fix: String?

    // A string unique enough to identify the problem in a SwiftUI list (level, code, place and message together).
    var id: String { "\(level)/\(code)/\(edition ?? -1)/\(path)/\(message)" }
    // True for problems that stop saving.
    var isError: Bool { level == "error" }

    /// Where the problem is, when it names a place.
    ///
    /// - Returns: a path to the set or chapter, or nil when the problem is about the whole document.
    var location: ChapterPath? {
        // No set number means no place.
        guard let edition else { return nil }
        // Combine the set and the chapter positions.
        return ChapterPath(edition: edition, chapter: path)
    }

    /// Reads a problem from the worker's JSON, with defaults for missing fields.
    ///
    /// - Parameter decoder: the decoder positioned at the problem object.
    /// - Throws: a decoding error when a field has the wrong type.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // An unlabelled problem counts as a warning, the safe choice because only errors block saving.
        level = try c.value("level", "warning")
        // Empty code and message when missing.
        code = try c.value("code", "")
        message = try c.value("message", "") // empty text when missing
        // Optional place.
        edition = try c.decodeIfPresent(Int.self, forKey: AnyKey("edition"))
        // No chapter positions by default.
        path = try c.value("path", [])
        // Optional fix name.
        fix = try c.decodeIfPresent(String.self, forKey: AnyKey("fix"))
    }

    /// The button's words for a fix the editor can apply (plan section 6.5), or nil.
    ///
    /// - Returns: the button title for a known fix name; nil for no fix or a name this app version does not know
    ///   (so a newer worker's new fix simply shows no button).
    var fixTitle: String? {
        // Pick by the worker's fix name.
        switch fix {
        // The chapter's end is set to the start of the next chapter.
        case "end-at-next-start": return "End Where the Next Starts"
        // A sub-chapter's times are trimmed to lie inside its parent.
        case "fit-in-parent": return "Fit Inside Parent"
        // Delete a set (for example one with no chapters).
        case "remove-edition": return "Remove Edition"
        // Give an unnamed chapter a name; \u{201C} and \u{201D} are the curly quotation marks.
        case "name-it": return "Name It \u{201C}Chapter NN\u{201D}"
        // Replace a UID that clashes with another.
        case "new-uid": return "New UID"
        // Move a time onto the nearest picture boundary of the video.
        case "snap-to-frame": return "Snap to Frame"
        // Remove one chapter's picture.
        case "remove-picture": return "Remove Picture"
        // Remove every chapter picture.
        case "remove-pictures": return "Remove All Pictures"
        // Use the first picture for the other chapters.
        case "first-frames": return "Add Pictures for the Others"
        // No fix, or one this app does not know.
        default: return nil
        }
    }
}

/// What the worker knows about the file: its kind, length and pictures, and the revision a save must match.
struct ChapterFileInfo: Decodable, Equatable {
    // The file's format name as the worker reports it (for example "mkv" or "mp3").
    var format: String
    // File length in nanoseconds, when known.
    var duration: Int64?
    // The video's frame rate as text (for example "24000/1001"), when known.
    var frameRate: String?
    // The length of one picture in nanoseconds, when known; used to snap times to pictures.
    var frameNs: Int64?
    // True when the file has a video track (so pictures can be taken from it).
    var hasVideo: Bool
    // Plain-English notes about the file for the person.
    var notes: [String]
    // File size in bytes, when known.
    var size: Int64?
    // A fingerprint of the file as read (the file's size and modified time as numbers, from the worker); a save sends it back and the worker refuses if the file has changed since.
    var revision: [Int64]
    // True when the whole file's chapters cannot be saved (the worker decides).
    var readOnly: Bool

    /// Reads the file information from the worker's JSON, with defaults for missing fields.
    ///
    /// - Parameter decoder: the decoder positioned at the info object.
    /// - Throws: a decoding error when a field has the wrong type.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // Empty format name when missing.
        format = try c.value("format", "")
        // Optional numbers and text stay nil when absent.
        duration = try c.decodeIfPresent(Int64.self, forKey: AnyKey("duration"))
        frameRate = try c.decodeIfPresent(String.self, forKey: AnyKey("frameRate")) // optional text, nil when absent
        frameNs = try c.decodeIfPresent(Int64.self, forKey: AnyKey("frameNs")) // optional frame length in nanoseconds
        // No video unless stated.
        hasVideo = try c.value("hasVideo", false)
        // No notes unless given.
        notes = try c.value("notes", [])
        // Optional size.
        size = try c.decodeIfPresent(Int64.self, forKey: AnyKey("size"))
        // An empty revision when missing.
        revision = try c.value("revision", [])
        // Writable unless stated.
        readOnly = try c.value("readOnly", false)
    }
}

/// The reply to `--read-chapters`.
struct ChapterReadReply: Decodable {
    // The file's chapters.
    var document: ChapterDocument
    // Facts about the file.
    var info: ChapterFileInfo
    // Checks run on the chapters as read.
    var problems: [ChapterProblem]
    // What the chosen output format would lose (the type is defined in LossNotice.swift).
    var losses: [LossItem]

    /// Reads the reply.
    ///
    /// - Parameter decoder: the decoder positioned at the reply object.
    /// - Throws: a decoding error when the document or info is missing or malformed.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // The document and info are required.
        document = try c.decode(ChapterDocument.self, forKey: AnyKey("document"))
        info = try c.decode(ChapterFileInfo.self, forKey: AnyKey("info")) // required: without the info the reply is rejected
        // No problems unless listed.
        problems = try c.value("problems", [])
        // Decode each loss through `Lenient` so one unreadable item is dropped (compactMap removes the nils) instead of failing the whole reply.
        losses = (try c.value("losses", [Lenient<LossItem>]())).compactMap(\.value)
    }
}

/// The reply to `--check-chapters`: the document with every time in nanoseconds, and what to tell the person.
struct ChapterCheckReply: Decodable {
    // The checked document, with picture numbers and milliseconds turned into nanoseconds.
    var document: ChapterDocument
    // Problems found, errors and warnings.
    var problems: [ChapterProblem]
    // What the chosen output format would lose.
    var losses: [LossItem]
    // Plain-English notes for the person.
    var notes: [String]
    // True when at least one problem is an error, so Save must be blocked.
    var hasErrors: Bool
    /// The tag frames (or parts of one) of an MP3 that saving would leave out; the save is sent this list back as the one
    /// the person agreed to, and refuses to leave out anything else.
    var tagLost: [String] // the lost tag frames the person agreed to

    /// Reads the reply.
    ///
    /// - Parameter decoder: the decoder positioned at the reply object.
    /// - Throws: a decoding error when the document is missing or malformed.
    init(from decoder: Decoder) throws {
        // Open the JSON object.
        let c = try decoder.container(keyedBy: AnyKey.self)
        // The document is required.
        document = try c.decode(ChapterDocument.self, forKey: AnyKey("document"))
        // Everything else defaults to empty or false.
        tagLost = try c.value("tagLost", [])
        problems = try c.value("problems", []) // problems default to an empty list
        // As in ChapterReadReply, unreadable loss items are dropped one by one.
        losses = (try c.value("losses", [Lenient<LossItem>]())).compactMap(\.value)
        notes = try c.value("notes", []) // notes default to an empty list
        hasErrors = try c.value("hasErrors", false) // hasErrors defaults to false
    }
}

// MARK: - The jobs the app sends

/// `--check-chapters`: resolve picture numbers and milliseconds, then check the list against an output.
struct ChapterCheckJob: Encodable {
    // The path of the file the chapters belong to.
    var source: String
    // The chapters to check.
    var document: ChapterDocument
    // The output format name (see `ChapterOutput.workerName(forFormat:)`).
    var output: String
    // True to also check that times fall on picture boundaries.
    var checkFrames: Bool
    /// The session's picture folder, and the setting that adds first-frame pictures at a save (D-127).
    var pictureFolder: String? // the folder the worker reads pictures from; nil when not used
    // Whether the "automatic pictures" setting is on; nil leaves the worker's own default.
    var automaticPictures: Bool?
}

/// `--save-chapters`: replace the file with a copy that has these chapters. Only after the person agrees.
struct ChapterSaveJob: Encodable {
    // The path of the file to change.
    var source: String
    // The chapters to write.
    var document: ChapterDocument
    // The revision read earlier; the worker refuses to save if the file has changed since.
    var revision: [Int64]
    // True to replace the original file, false to write a copy next to it (the worker's meaning of the flag).
    var replaceOriginal: Bool
    // The session's picture folder, used to find chapter pictures.
    var pictureFolder: String?
    // Whether the "automatic pictures" setting is on.
    var automaticPictures: Bool?
    // The MP3 tag parts the person agreed to lose (the `tagLost` list from the check reply); nil when none were offered.
    var agreedTagLoss: [String]?
}

/// `--import-chapters`.
struct ChapterImportJob: Encodable {
    // The chapter file (or media file) to read chapters from.
    var path: String
    // The kind of chapter file, or nil to let the worker work it out.
    var kind: String?
    // The language tag to give the imported names.
    var language: String
}

/// `--export-chapters`.
struct ChapterExportJob: Encodable {
    // The chapters to export.
    var document: ChapterDocument
    // The kind of chapter file to write.
    var kind: String
    // Where to write it.
    var path: String
}

/// `--modify-chapters`: one bulk change (shift, stretch, language, renumber, sort, generate). The fields not used by
/// an action are left out.
struct ChapterModifyJob: Encodable {
    // The chapters to change.
    var document: ChapterDocument
    // Which bulk change to make (the worker's action name).
    var action: String
    // The set the change applies to.
    var edition: Int
    // Chapter positions to limit the change to; empty for the whole set.
    var path: [Int]
    // Milliseconds to shift by, for a shift.
    var offsetMs: Double?
    // The stretch factor as text (kept as text so the worker parses it exactly).
    var factor: String?
    // The language tag to set, for a language change.
    var language: String?
    // The name pattern, for renumbering or generating.
    var pattern: String?
    // The distance between generated chapters in milliseconds.
    var stepMs: Double?
    // The number of equal parts, when generating by count.
    var parts: Int?
    /// For "first-frames": the file to take the frames from and the picture folder.
    var source: String?
    var pictureFolder: String? // the folder for new pictures
    /// For "blank-chapters" and "generate-pictures": the longest blank chapter to look for, in seconds (D-394); 0 or nil is off.
    var blankLimit: Int?
}

/// `--chapter-picture`: store a chapter picture from a picture number of the file, or from a picture file.
struct ChapterPictureJob: Encodable {
    // The media file (for a frame) or its path context.
    var path: String
    // The picture number to take from the file, or nil when an image file is given.
    var frame: Int?
    // The picture file to use, or nil when a frame is given.
    var image: String?
    // The folder to store the result in.
    var pictureFolder: String
    // Whether the file has video (a frame can only be taken when it does).
    var hasVideo: Bool
}

/// `details` are the plain lines that say what was done to a chosen picture (scaled, converted, transparency, location).
struct ChapterPictureReply: Decodable { var picture: ChapterPicture; var details: [String]? }

/// The rules of "which chapter gets the shown frame" and of the picture column, with no window.
extension ChapterDocument {
    /// The chapter that gets a picture taken at `time` (nanoseconds): the selected chapter when the time lies inside it
    /// (its end, or where the next chapter of its list starts, or the end of the file); otherwise the top-level chapter
    /// of the selected set that contains the time. Nil when nothing contains it.
    ///
    /// - Parameters:
    ///   - time: the player's time in nanoseconds.
    ///   - selected: the row selected in the tree, if any.
    ///   - endOfFile: the file's length, used as the end of the last chapter when it has no end.
    /// - Returns: the chosen chapter's path, or nil.
    func pictureTarget(atNanoseconds time: Int64, selected: ChapterPath?, endOfFile: Int64?) -> ChapterPath? {
        // Local helper: the time range chapter `position` of `list` covers, or nil when its start is a picture number.
        /// Local helper: the time range chapter `position` of `list` covers, or nil when its start is a picture number.
        func span(_ list: [Chapter], _ position: Int) -> Range<Int64>? {
            // The start must be known in nanoseconds.
            guard let start = list[position].start.knownNanoseconds else { return nil }
            // Prefer the chapter's own end.
            var end = list[position].end?.knownNanoseconds
            // Otherwise it runs until the next chapter in the same list starts.
            if end == nil && position + 1 < list.count { end = list[position + 1].start.knownNanoseconds }
            // Otherwise (the last chapter) until the end of the file.
            if end == nil { end = endOfFile }
            // With no usable end (or one not after the start) the range is open-ended, so the chapter covers every later time.
            guard let stop = end, stop > start else { return start..<Int64.max }
            // A normal half-open range: includes the start, excludes the end.
            return start..<stop
        }
        // Local helper: the list of chapters that contains the one at `path`.
        /// Local helper: the list of chapters that contains the one at `path`.
        func siblings(_ path: ChapterPath) -> [Chapter]? {
            // Needs an existing set and a path that goes below it.
            guard let holder = edition(path), !path.chapter.isEmpty else { return nil }
            // Start at the set's top-level chapters.
            var list = holder.chapters
            // Walk down all positions except the last, which is the chapter itself.
            for position in path.chapter.dropLast() {
                // A stale position gives nil.
                guard list.indices.contains(position) else { return nil }
                // Go into the sub-chapters.
                list = list[position].children
            }
            // The list holding the chapter.
            return list
        }
        // First choice: the selected chapter, when it exists and its range contains the time (a multi-line `if` condition; every clause must hold).
        if let selected, !selected.isEdition, let list = siblings(selected), let position = selected.chapter.last,
           // The remaining clauses: the position exists, a range could be worked out, and it contains the time.
           list.indices.contains(position), let range = span(list, position), range.contains(time) {
            // Keep the selection.
            return selected
        }
        // Otherwise search the selected set, or the first set when nothing is selected.
        let number = selected?.edition ?? 0
        // No such set means no answer.
        guard let chosen = edition(ChapterPath(edition: number)) else { return nil }
        // Look at top-level chapters that players would show (skip hidden and disabled ones).
        for position in chosen.chapters.indices where !chosen.chapters[position].hidden && chosen.chapters[position].enabled {
            // The first whose range contains the time wins.
            if let range = span(chosen.chapters, position), range.contains(time) {
                // Return its path (set, then one chapter position).
                return ChapterPath(edition: number, chapter: [position])
            }
        }
        // Nothing contains the time.
        return nil
    }

    /// How many chapters of the document hold a picture.
    var pictureCount: Int { allPaths.filter { chapter(at: $0)?.picture != nil }.count } // computed: counts chapters that have a picture
}

/// What each kind of output cannot hold, for the marks in the tree (plan section 6.1). The words of the loss list
/// come from the worker; these marks only say where to look.
enum ChapterOutput {
    /// The names the worker's checks use: mkv, webm, mp4, m4a, mov, mp3, ogg or flac.
    ///
    /// - Parameter format: a file extension or format name, in any case.
    /// - Returns: the worker's name for it; any unknown format is treated as "mp4".
    static func workerName(forFormat format: String) -> String {
        // Compare in lower case; each case lists the extensions that share one worker name.
        switch format.lowercased() {
        // Matroska video and audio.
        case "mkv", "mka": return "mkv"
        // WebM video and audio.
        case "webm", "weba": return "webm"
        // MPEG-4 audio and audiobooks.
        case "m4a", "m4b": return "m4a"
        // QuickTime movies.
        case "mov", "qt": return "mov"
        // MP3 audio.
        case "mp3": return "mp3"
        // FLAC audio.
        case "flac": return "flac"
        // The Ogg family (Opus is usually stored in Ogg).
        case "ogg", "oga", "opus": return "ogg"
        // Everything else (including mp4 itself) is checked as MP4.
        default: return "mp4"
        }
    }

    /// True when only the first set's top level is kept (MP4, M4A, MOV, MP3, Ogg, FLAC).
    ///
    /// - Parameter output: a worker name from `workerName(forFormat:)`.
    static func keepsFirstSetTopLevelOnly(_ output: String) -> Bool { !["mkv", "webm"].contains(output) }

    /// The short name used in the marks, such as "MP4 and MOV".
    ///
    /// - Parameter output: a worker name.
    /// - Returns: a display name; MP4, M4A and MOV share one because they keep chapters the same way.
    static func marksName(_ output: String) -> String {
        // Pick by worker name.
        switch output {
        // The three MP4-family formats share one wording.
        case "mp4", "m4a", "mov": return "MP4 and MOV"
        // Proper capitalisation for the others.
        case "mp3": return "MP3"
        case "ogg": return "Ogg" // Ogg is written with a lower-case "gg"
        case "flac": return "FLAC" // FLAC is written in capitals
        // Anything else is shown in capitals (for example "MKV").
        default: return output.uppercased()
        }
    }

    /// What is left out of `output` for one row, in words for a mark, or nil when it is kept.
    ///
    /// - Parameters:
    ///   - document: the chapters, to look up the row.
    ///   - path: the row.
    ///   - output: a worker name.
    /// - Returns: the words for the mark, or nil when the row is kept.
    static func leftOut(_ document: ChapterDocument, _ path: ChapterPath, output: String) -> String? {
        // Matroska and WebM keep everything, so there is nothing to mark.
        guard keepsFirstSetTopLevelOnly(output) else { return nil }
        // The format name for the message.
        let name = marksName(output)
        // A set other than the first is dropped; the first set is kept.
        if path.isEdition { return path.edition > 0 ? "other chapter set, left out of \(name)" : nil }
        // Chapters inside a later set go with that set.
        if path.edition > 0 { return "in another chapter set, left out of \(name)" }
        // Only the top level of the first set is kept.
        if path.depth > 1 { return "sub-chapter, left out of \(name)" }
        // A hidden or disabled top-level chapter is dropped as well (the `||` binds inside the pattern's where-clause).
        if let chapter = document.chapter(at: path), chapter.hidden || !chapter.enabled {
            return "hidden or disabled, left out of \(name)" // a chapter the saver would drop
        }
        // Otherwise the row is kept.
        return nil
    }
}

// MARK: - Language tags (D-123): the picker's data and rules, with no window

/// What `--language-tags` prints: the registry's languages, scripts, regions and variants, once per app run. The app
/// keeps no language rules of its own; every typed tag is checked by the worker.
///
/// The data comes from the IANA language subtag registry (the list behind BCP 47 / RFC 5646 language tags).
struct LanguageTagLists: Decodable {
    /// One language in the registry, with what the app knows about it.
    struct Language: Decodable, Identifiable {
        // The registered language code (for example "en").
        var subtag: String
        // Its English name.
        var name: String
        // Its name in its own language.
        var native: String
        // Script subtags usually used with it, if known.
        var scripts: [String]?
        // Region subtags usually used with it, if known.
        var regions: [String]?
        /// The old three-letter codes files store for a two-letter language ("eng", "chi" and "zho" for en and zh).
        var codes: [String]? // optional list of three-letter codes
        // The code identifies the row.
        var id: String { subtag }
    }
    /// A full tag the bundled display list names (pt-BR, zh-Hant, sr-Latn-RS), valid by the registry (#367).
    struct FullTag: Decodable, Identifiable {
        // The whole tag.
        var tag: String
        // Its English name.
        var name: String
        // Its name in its own language.
        var native: String
        // The tag identifies the row.
        var id: String { tag }
    }
    /// A script or region subtag with its name.
    struct Subtag: Decodable, Identifiable {
        // The registered code (for example "Latn" or "BR").
        var subtag: String
        // Its name.
        var name: String
        // The code identifies the row.
        var id: String { subtag }
    }
    /// A variant subtag, with the tags it may follow.
    struct Variant: Decodable, Identifiable {
        // The registered variant code.
        var subtag: String
        // Its name.
        var name: String
        // Tags it may be added to; empty means it fits any tag.
        var prefixes: [String]
        // The code identifies the row.
        var id: String { subtag }
    }
    // The date of the registry file the lists came from.
    var fileDate: String
    /// Absent from a worker that predates the suggestions; the picker then offers languages only.
    var tags: [FullTag]? // nil from an older worker
    // Every registered language.
    var languages: [Language]
    // Every registered script.
    var scripts: [Subtag]
    // Every registered region.
    var regions: [Subtag]
    // Every registered variant.
    var variants: [Variant]
}

/// What `--check-language` prints for one typed tag.
struct LanguageCheck: Decodable, Equatable {
    // True when the worker accepts the tag.
    var valid: Bool
    // Why not, when it is not valid.
    var reason: String?
    // The tag in its standard capitalisation.
    var tag: String?
    // The tag's name in words.
    var name: String?
    // The old three-letter code a Matroska file would store, if any.
    var legacyCode: String?
    // The code an MP4 file would store, if any.
    var mp4Code: String?
    // The tag's script part, if any.
    var script: String?
    // The tag's region part, if any.
    var region: String?
    // The tag's variant parts, if any.
    var variants: [String]?
}

/// Pure rules of the language picker: building a tag from its parts, taking one apart, and searching the lists.
///
/// An enum with no cases is used as a namespace, so nothing can create one by accident.
enum LanguageTagComposer {
    /// language, then script, region and variant, in the case RFC 5646 recommends (en-ZA, zh-Hant-TW, es-419).
    /// Empty parts are left out.
    ///
    /// - Parameters:
    ///   - language: the language code.
    ///   - script: a script code, or empty.
    ///   - region: a region code, or empty.
    ///   - variant: a variant code, or empty.
    /// - Returns: the joined tag.
    static func compose(language: String, script: String = "", region: String = "", variant: String = "") -> String {
        // The language is lower case.
        var parts = [language.lowercased()]
        // A script has a capital first letter and the rest lower case ("Hant").
        if !script.isEmpty { parts.append(script.prefix(1).uppercased() + script.dropFirst().lowercased()) }
        // A region is all capitals ("TW"; a numeric region such as "419" is unaffected).
        if !region.isEmpty { parts.append(region.uppercased()) }
        // A variant is lower case.
        if !variant.isEmpty { parts.append(variant.lowercased()) }
        // Join the parts with hyphens.
        return parts.joined(separator: "-")
    }

    /// A tag taken apart by the shape of its parts (a four-letter part is a script; two letters or three digits a
    /// region; five to eight characters a variant). Anything that does not fit stays in `rest` and the picker then
    /// treats the tag as custom.
    ///
    /// The checks are made in that order and each part is looked at only once, so the parts must come in the order language, script, region, variant.
    ///
    /// - Parameter tag: the tag to take apart.
    /// - Returns: the parts (empty when absent) and any leftover pieces.
    static func split(_ tag: String) -> (language: String, script: String, region: String, variant: String, rest: [String]) {
        // Cut at hyphens.
        var pieces = tag.split(separator: "-").map(String.init)
        // An empty tag has no parts.
        guard !pieces.isEmpty else { return ("", "", "", "", []) }
        // The first piece is the language; remove it from the list and normalise its case.
        let language = pieces.removeFirst().lowercased()
        // Parts not found stay empty.
        var script = "", region = "", variant = ""
        // Exactly four letters: a script (written with a capital first letter).
        if let first = pieces.first, first.count == 4, first.allSatisfy(\.isLetter) {
            // Script: first letter capital, the rest lower case; then take the piece off the list.
            script = first.prefix(1).uppercased() + first.dropFirst().lowercased(); pieces.removeFirst()
        }
        // Two letters, or three digits: a region (written in capitals).
        if let first = pieces.first, (first.count == 2 && first.allSatisfy(\.isLetter)) || (first.count == 3 && first.allSatisfy(\.isNumber)) {
            // Region: upper case; then take the piece off the list.
            region = first.uppercased(); pieces.removeFirst()
        }
        // Five to eight characters: a variant. The test is `>= 4`, which also lets a four-character piece through; four-letter pieces were already taken as scripts above, so this matters only for four-character pieces that start with a digit.
        if let first = pieces.first, first.count >= 4, first.count <= 8 {
            // The variant in lower case; then take the piece off the list.
            variant = first.lowercased(); pieces.removeFirst()
        }
        // Whatever remains in `pieces` did not fit.
        return (language, script, region, variant, pieces)
    }

    /// True when the picker's three menus can show this tag exactly (no extensions, no private use, one variant).
    ///
    /// - Parameter tag: the tag to test.
    static func fitsTheMenus(_ tag: String) -> Bool {
        // Take the tag apart.
        let parts = split(tag)
        // Nothing may be left over, the language must exist, must not be "x" (the private-use marker), and must be at most three letters.
        return parts.rest.isEmpty && !parts.language.isEmpty && parts.language != "x" && parts.language.count <= 3
    }

    /// Languages matching a search: an exact code, an exact name or a three-letter code a file stores first (so
    /// "English" comes before the English-based creoles), then names that start with the text, then names or native
    /// names that contain it. Text that looks like a tag ("pt-br") searches for its language ("pt"). Case and accents
    /// do not matter. At most `limit` are returned.
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - query: what the person typed.
    ///   - limit: the most rows to return.
    /// - Returns: matching languages, best matches first; the first `limit` languages when the query is empty.
    static func search(_ lists: LanguageTagLists, _ query: String, limit: Int = 80) -> [LanguageTagLists.Language] {
        // Trim, then fold: ignore case and accents (for example "é" matches "e").
        var needle = query.trimmingCharacters(in: .whitespacesAndNewlines).folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
        // For something like "pt-br", keep only the part before the first hyphen (but not when the hyphen is the first character).
        if let dash = needle.firstIndex(of: "-"), dash != needle.startIndex { needle = String(needle[..<dash]) }
        // An empty search shows the start of the whole list.
        if needle.isEmpty { return Array(lists.languages.prefix(limit)) }
        // Three buckets, in the order they are returned.
        var exact: [LanguageTagLists.Language] = [], starts: [LanguageTagLists.Language] = [], inside: [LanguageTagLists.Language] = []
        // Check every language once.
        for language in lists.languages {
            // The name and native name, folded the same way as the search text.
            let name = language.name.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            // The native name, folded the same way (case and accents ignored).
            let native = language.native.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            // Best: the code, the whole name, or an old three-letter code equals the text.
            if language.subtag == needle || name == needle || (language.codes ?? []).contains(needle) { exact.append(language) }
            // Next: the name or native name starts with the text.
            else if name.hasPrefix(needle) || native.hasPrefix(needle) { starts.append(language) }
            // Last: the text appears somewhere inside a name.
            else if name.contains(needle) || native.contains(needle) { inside.append(language) }
        }
        // Best matches first, cut to the limit.
        return Array((exact + starts + inside).prefix(limit))
    }

    /// One row of the suggestions under the Language box.
    struct Suggestion: Identifiable, Equatable {
        /// The tag the row puts in the box.
        var tag: String // the tag the row puts in the box
        /// The name in words ("Portuguese (Brazil)").
        var name: String // the name in words
        /// The language's own name for itself, empty when it is the same as `name`.
        var native: String // the language's own name for itself
        // The tag identifies the row.
        var id: String { tag }
        /// What the row shows on the left.
        var title: String { native.isEmpty ? name : "\(name) · \(native)" } // computed: "name · native", or just the name when they match
    }

    /// Trims and folds text for comparing (ignoring case and accents).
    ///
    /// - Parameter text: the text to fold.
    private static func fold(_ text: String) -> String {
        // Trim, then fold case and accents so "Francais" and "français" match.
        text.trimmingCharacters(in: .whitespacesAndNewlines).folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
    }

    /// The rows to suggest under the box for what has been typed (#367, D-220), at most `limit`. Nothing for an empty
    /// box. In order: the exact tag (or a three-letter code a file stores, "eng" for English), a name that is exactly
    /// what was typed, then tags that start
    /// with the text ("pt-" lists pt-BR, pt-PT and so on), then names that start with it, then names that contain it.
    /// Within each group the recently used tags come first, then by name, so "English" is before "English (Ghana)".
    /// A tag the worker has not listed is never invented: typing a custom tag simply shows no rows.
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - typed: what the person typed.
    ///   - recent: recently used tags, most recent first.
    ///   - limit: the most rows to return.
    /// - Returns: the suggestion rows, best first.
    static func suggestions(_ lists: LanguageTagLists, _ typed: String, recent: [String] = [], limit: Int = 12) -> [Suggestion] {
        // The typed text, folded.
        let needle = fold(typed)
        // Nothing typed, nothing suggested.
        if needle.isEmpty { return [] }
        // Recent tags in lower case, for quick lookup.
        let recentSet = Set(recent.map { $0.lowercased() })
        // A row plus the old three-letter codes that should also match it.
        /// A search row plus the old three-letter codes that should also match it.
        struct Candidate { var row: Suggestion; var codes: [String] }
        // Start the pool with "und", which the worker's lists do not include as a language.
        var pool: [Candidate] = [Candidate(row: Suggestion(tag: "und", name: "Undetermined", native: ""), codes: [])]
        // Add every registered language.
        for language in lists.languages {
            // The native name is dropped when it repeats the English one.
            pool.append(Candidate(row: Suggestion(tag: language.subtag, name: language.name,
                                                  native: language.native == language.name ? "" : language.native),
                                  codes: language.codes ?? []))
        }
        // Add the full tags (pt-BR and so on); `?? []` copes with a worker that does not send them.
        for full in lists.tags ?? [] {
            // Add a row; the native name is left empty when it equals the name.
            pool.append(Candidate(row: Suggestion(tag: full.tag, name: full.name, native: full.native == full.name ? "" : full.native), codes: []))
        }
        // Five buckets, one per match quality (0 best).
        var groups: [[Suggestion]] = [[], [], [], [], []]
        // Tags already used, so a tag listed twice appears once (the first listing wins).
        var seen = Set<String>()
        // Sort every candidate into a bucket.
        for item in pool {
            // Compare tags in lower case.
            let key = item.row.tag.lowercased()
            // Skip duplicates.
            if seen.contains(key) { continue }
            // Folded names for comparing.
            let name = fold(item.row.name), native = fold(item.row.native)
            // Which bucket this candidate belongs in.
            let group: Int
            // 0: the exact tag, or an old three-letter code.
            if key == needle || item.codes.contains(needle) { group = 0 }
            // 1: the whole name is what was typed.
            else if name == needle { group = 1 }
            // 2: the tag starts with the text.
            else if key.hasPrefix(needle) { group = 2 }
            // 3: a name starts with the text.
            else if name.hasPrefix(needle) || native.hasPrefix(needle) { group = 3 }
            // 4: a name contains the text.
            else if name.contains(needle) || native.contains(needle) { group = 4 }
            // No match: go to the next candidate.
            else { continue }
            // Remember the tag so it is not added again.
            seen.insert(key)
            // Put the row in its bucket.
            groups[group].append(item.row)
        }
        // Local helper: order one bucket, recently used tags first and then by name.
        /// Local helper: orders one bucket, recently used tags first and then by name.
        func ordered(_ rows: [Suggestion]) -> [Suggestion] {
            // enumerated() keeps the original position so equal names stay in their listed order (sorted(by:) is not guaranteed stable).
            rows.enumerated().sorted { a, b in
                // Whether each row's tag was used recently.
                let ra = recentSet.contains(a.element.tag.lowercased()), rb = recentSet.contains(b.element.tag.lowercased())
                // A recent one goes before a non-recent one.
                if ra != rb { return ra }
                // Otherwise compare the names in lower case.
                let na = a.element.name.lowercased(), nb = b.element.name.lowercased()
                // Equal names keep their listed order; different names go alphabetically.
                return na == nb ? a.offset < b.offset : na < nb
            }.map(\.element)
        }
        // Order each bucket, join them best first, and cut to the limit.
        return Array(groups.flatMap(ordered).prefix(limit))
    }

    /// The registered subtag for a typed language part: "eng" gives "en"; anything else is returned in lower case.
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - code: the typed language part.
    static func canonicalLanguage(_ lists: LanguageTagLists, _ code: String) -> String {
        // Compare in lower case.
        let lower = code.lowercased()
        // The first language that lists this as an old code, else the text itself.
        return lists.languages.first { $0.codes?.contains(lower) ?? false }?.subtag ?? lower
    }

    /// The full tags to list under a language in the picker (the common ones the display list names), narrowed by
    /// what was typed when that looks like a tag ("pt-b" keeps pt-BR). At most `limit`, in name order.
    ///
    /// The result keeps the order of the worker's list; the "name order" in the summary is not applied here (the worker's list is expected to arrive sorted).
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - language: the language code to list tags for.
    ///   - query: what was typed.
    ///   - limit: the most rows to return.
    static func tags(_ lists: LanguageTagLists, under language: String, matching query: String = "", limit: Int = 40) -> [LanguageTagLists.FullTag] {
        // The typed text, folded.
        let needle = fold(query)
        // Only narrow when the text contains a hyphen (looks like a tag, not just a language name).
        let narrow = needle.contains("-")
        // Keep full tags that begin with "<language>-" and, when narrowing, also begin with the typed text.
        return Array((lists.tags ?? []).filter { full in
            full.tag.lowercased().hasPrefix(language.lowercased() + "-") && (!narrow || full.tag.lowercased().hasPrefix(needle))
        }.prefix(limit))
    }

    /// The scripts to offer for a language: those the app's own list knows for it first, then the rest.
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - language: the language code.
    /// - Returns: the scripts known for the language, and all other scripts.
    static func scripts(_ lists: LanguageTagLists, for language: String) -> (first: [LanguageTagLists.Subtag], others: [LanguageTagLists.Subtag]) {
        // The script codes listed for this language, as a set for fast lookup.
        let known = Set(lists.languages.first { $0.subtag == language }?.scripts ?? [])
        // Split the registry's scripts into the two groups.
        return (lists.scripts.filter { known.contains($0.subtag) }, lists.scripts.filter { !known.contains($0.subtag) })
    }

    /// The regions to offer for a language: those the app's own list knows for it first, then the rest.
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - language: the language code.
    /// - Returns: the regions known for the language, and all other regions.
    static func regions(_ lists: LanguageTagLists, for language: String) -> (first: [LanguageTagLists.Subtag], others: [LanguageTagLists.Subtag]) {
        // The region codes listed for this language, as a set for fast lookup.
        let known = Set(lists.languages.first { $0.subtag == language }?.regions ?? [])
        // Split the registry's regions into the two groups.
        return (lists.regions.filter { known.contains($0.subtag) }, lists.regions.filter { !known.contains($0.subtag) })
    }

    /// The variants whose prefix fits the tag so far (a variant with no prefix fits any).
    ///
    /// - Parameters:
    ///   - lists: the registry data.
    ///   - tag: the tag typed so far.
    static func variants(_ lists: LanguageTagLists, after tag: String) -> [LanguageTagLists.Variant] {
        // Compare in lower case.
        let lower = tag.lowercased()
        // Keep a variant when it has no prefix rule, or the tag equals a prefix or continues one with a hyphen.
        return lists.variants.filter { variant in
            // The condition: no prefix rule, or the tag equals a prefix, or continues it with a hyphen.
            variant.prefixes.isEmpty || variant.prefixes.contains { lower == $0 || lower.hasPrefix($0 + "-") }
        }
    }

    /// The most recent tags first, without repeats (case-insensitive), at most `limit`.
    ///
    /// - Parameters:
    ///   - tag: the tag just used.
    ///   - recent: the existing list, most recent first.
    ///   - limit: the most tags to keep.
    /// - Returns: the new list. "und" and empty text are not remembered (the list comes back unchanged).
    static func remember(_ tag: String, in recent: [String], limit: Int = 8) -> [String] {
        // Ignore spaces at the ends.
        let trimmed = tag.trimmingCharacters(in: .whitespaces)
        // "und" says nothing about the person's habits, so it is not kept.
        guard !trimmed.isEmpty, trimmed.lowercased() != "und" else { return recent }
        // Put the new tag first, drop any earlier copy of it, and keep at most `limit`.
        return Array(([trimmed] + recent.filter { $0.lowercased() != trimmed.lowercased() }).prefix(limit))
    }
}


/// `--chapter-bars`: look for black bars on a stored picture and make the cropped picture for the sheet (D-133).
struct ChapterBarsJob: Encodable {
    // The folder holding the stored pictures.
    var pictureFolder: String
    // The picture to look at.
    var picture: ChapterPicture
}

/// The worker's answer to `--chapter-bars` when it found bars: a sentence, and the picture before and after cropping.
struct ChapterBarsOffer: Decodable {
    // The sentence shown to the person.
    var text: String
    // The picture as stored.
    var before: ChapterPicture
    // The cropped picture.
    var after: ChapterPicture
}

/// The reply to `--chapter-bars`: an offer, or nil when the picture has no bars to remove.
struct ChapterBarsReply: Decodable { var offer: ChapterBarsOffer? }

/// What the black-bars sheet shows. The chapter is found again by its UID when the person answers.
struct BarsPreview: Identifiable {
    // A fresh id for each preview so SwiftUI treats each as a new sheet.
    let id = UUID()
    // Where the chapter was when the offer was made (may be stale by the time the person answers, hence `uid`).
    let path: ChapterPath
    // The chapter's UID, used to find it again.
    let uid: UInt64
    // The worker's offer to show.
    let offer: ChapterBarsOffer
}

// MARK: - Generate Edition from Chapter Filter (#392; D-239, D-240)

/// One node of the rule tree of "Generate Edition from Chapter Filter": either a group (all of, any of, none of the
/// items inside it) or one condition (a test of a chapter's name, skip type, depth, length, hidden or enabled flag,
/// or start time). It is the same JSON the worker's `edition_filter.compile_rules` reads, so a rule that is saved as a
/// preset and a rule that is sent for a preview are one shape (D-239).
///
/// Group: `{"op": "all" | "any" | "not", "items": [...]}`. "all" is and, "any" is or, and "not" is true when none of its
/// items is. Condition: `{"kind": ..., "op": ..., ...}` with the fields each kind uses (see `encode`).
/// `id` is only for SwiftUI lists and is neither written nor compared.
struct EditionRule: Codable, Equatable, Identifiable {
    /// How a group joins its items.
    enum Combine: String, CaseIterable, Identifiable {
        // Every item must be true (and).
        case all
        // At least one item must be true (or).
        case any
        // No item may be true (not).
        case not
        // The raw text is the id, so a picker can list the cases.
        var id: String { rawValue }
    }

    /// What a condition looks at.
    enum Kind: String, CaseIterable, Identifiable {
        // The chapter's names (any language, or the chosen languages).
        case name
        // The chapter's ChapterSkipType (0 to 7).
        case skipType
        // How deep the chapter sits (1 is a top-level chapter).
        case depth
        // The chapter's length (end minus start).
        case length
        // The chapter's hidden flag.
        case hidden
        // The chapter's enabled flag.
        case enabled
        // Where the chapter starts, inside a time range.
        case start
        // The raw text is the id, so a picker can list the cases.
        var id: String { rawValue }
    }

    // A fresh id for each node so a list can tell nodes apart; never encoded and never compared.
    var id = UUID()
    // Non-nil for a group; nil for a condition.
    var combine: Combine?
    // The items of a group (empty for a condition).
    var items: [EditionRule] = []
    // What a condition looks at.
    var kind: Kind = .name
    // The worker's name for the test: contains, notContains, startsWith, endsWith, equals, regex (name); is, isNot, atMost, atLeast (numbers).
    var op = "contains"
    // The text a name condition looks for (or the pattern of a regular expression).
    var text = ""
    // True when capital letters must match too; off by default.
    var caseSensitive = false
    // The language tags a name condition is limited to; empty means every language.
    var languages: [String] = []
    // The number a skip type, depth or length condition compares with (length is whole nanoseconds).
    var number: Int64 = 0
    // The wanted value of a hidden or enabled condition.
    var flag = true
    // The earliest start (included) of a start condition, in nanoseconds; nil means no limit.
    var from: Int64?
    // The latest start (excluded) of a start condition, in nanoseconds; nil means no limit.
    var to: Int64?

    // The JSON keys this type writes and reads.
    /// The JSON keys this type writes and reads.
    private enum Keys: String, CodingKey { case op, items, kind, text, caseSensitive, languages, value, from, to }

    /// A group with these items.
    /// - Parameters:
    ///   - combine: how the items are joined.
    ///   - items: the items inside the group.
    init(group combine: Combine, items: [EditionRule] = []) {
        // Store both values.
        self.combine = combine
        self.items = items // store the items
    }

    /// A condition of this kind with the first test that kind offers and a sensible starting value.
    /// - Parameter kind: what the condition looks at.
    init(kind: Kind) {
        // Remember what it looks at.
        self.kind = kind
        // Start with the first test the kind offers, so the row is never in a state the worker would refuse.
        op = Self.operations(for: kind).first?.op ?? "is"
        // A depth starts at 1 (a top-level chapter) and a skip type at 1; a length starts at one minute.
        switch kind {
        case .depth: number = 1 // a depth starts at 1
        case .skipType: number = 1 // a skip type starts at 1
        case .length: number = 60 * ChapterClock.second // a length starts at one minute
        // The other kinds start from the defaults above.
        default: break
        }
    }

    /// Reads a node from JSON, telling a group from a condition by the absence of "kind".
    /// - Parameter decoder: the decoder positioned at the node.
    /// - Throws: a decoding error for a field of the wrong type or a kind this app does not know.
    init(from decoder: Decoder) throws {
        // Open the JSON object with the keys named above.
        let c = try decoder.container(keyedBy: Keys.self)
        // A node without "kind" is a group; its "op" is all, any or not.
        guard c.contains(.kind) else {
            // Read the joining word; anything else is not a group the worker would accept either.
            guard let word = Combine(rawValue: try c.decode(String.self, forKey: .op)) else {
                // The error says a group must be all, any or not.
                throw DecodingError.dataCorrupted(.init(codingPath: c.codingPath, debugDescription: "A rule group must be all, any or not."))
            }
            combine = word // the joining word
            // The items, each decoded recursively.
            items = try c.decodeIfPresent([EditionRule].self, forKey: .items) ?? []
            return // a group needs no more fields
        }
        // A condition: the kind and the test.
        guard let found = Kind(rawValue: try c.decode(String.self, forKey: .kind)) else {
            // The error says the kind is not known.
            throw DecodingError.dataCorrupted(.init(codingPath: c.codingPath, debugDescription: "This rule kind is not known."))
        }
        kind = found // the kind
        op = try c.decodeIfPresent(String.self, forKey: .op) ?? op // the test, keeping the default when absent
        text = try c.decodeIfPresent(String.self, forKey: .text) ?? "" // the text, empty when absent
        caseSensitive = try c.decodeIfPresent(Bool.self, forKey: .caseSensitive) ?? false // false unless the JSON says true
        languages = try c.decodeIfPresent([String].self, forKey: .languages) ?? [] // the languages, empty when absent
        // The value is a true or false for the two flag kinds and a whole number for the others.
        if found == .hidden || found == .enabled {
            flag = try c.decodeIfPresent(Bool.self, forKey: .value) ?? true // true unless the JSON says false
        } else {
            number = try c.decodeIfPresent(Int64.self, forKey: .value) ?? 0 // a whole number, 0 when absent
        }
        // The two limits of a start condition.
        from = try c.decodeIfPresent(Int64.self, forKey: .from)
        to = try c.decodeIfPresent(Int64.self, forKey: .to) // the upper limit, nil when absent
    }

    /// Writes exactly the fields the worker reads for this kind of node, and no others.
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        // Open a JSON object.
        var c = encoder.container(keyedBy: Keys.self)
        // A group is only "op" and "items".
        if let combine {
            try c.encode(combine.rawValue, forKey: .op) // the joining word
            try c.encode(items, forKey: .items) // the group's items
            return // a group needs no other fields
        }
        // A condition always has its kind and its test.
        try c.encode(kind.rawValue, forKey: .kind)
        try c.encode(op, forKey: .op) // the test
        // Only the fields that belong to the kind are written.
        switch kind {
        case .name: // a name test
            // The text; the case flag only when it is on (the worker's default is off, which keeps the preset JSON identical to the worker's).
            try c.encode(text, forKey: .text)
            if caseSensitive { try c.encode(true, forKey: .caseSensitive) } // written only when on
            // The language limit only when there is one.
            if !languages.isEmpty { try c.encode(languages, forKey: .languages) }
        case .skipType, .depth, .length: // numbers: skip type, depth and length
            // A whole number (nanoseconds for a length).
            try c.encode(number, forKey: .value)
        case .hidden, .enabled: // flags
            // A true or false value.
            try c.encode(flag, forKey: .value)
        case .start: // a start range
            // The limits that are set; nil means no limit on that side.
            if let from { try c.encode(from, forKey: .from) }
            if let to { try c.encode(to, forKey: .to) } // the upper limit
        }
    }

    /// Compares two nodes by what they say, not by their list ids.
    static func == (left: EditionRule, right: EditionRule) -> Bool {
        // Every field is compared; the list ids are left out on purpose.
        left.combine == right.combine && left.items == right.items && left.kind == right.kind && left.op == right.op
            // The text, case and languages.
            && left.text == right.text && left.caseSensitive == right.caseSensitive && left.languages == right.languages
            // The number, flag and the two limits.
            && left.number == right.number && left.flag == right.flag && left.from == right.from && left.to == right.to
    }

    /// The tests a kind offers, each as the worker's word and the plain words shown to the person.
    /// - Parameter kind: what the condition looks at.
    /// - Returns: the (worker word, shown words) pairs in menu order; empty for the flag kinds and the start range.
    static func operations(for kind: Kind) -> [(op: String, title: String)] {
        // One list of choices per kind.
        switch kind {
        case .name: // name tests
            // The six choices for a name test: the worker's word and the words the person sees.
            return [("contains", "contains"), ("notContains", "does not contain"), ("startsWith", "starts with"),
                    ("endsWith", "ends with"), ("equals", "is exactly"), ("regex", "matches the pattern")]
        case .skipType: // skip type tests
            return [("is", "is"), ("isNot", "is not")] // is, is not
        case .depth: // depth tests
            return [("is", "is"), ("atMost", "is at most"), ("atLeast", "is at least")] // is, at most, at least
        case .length: // length tests
            return [("atLeast", "is at least"), ("atMost", "is at most")] // at least, at most
        case .hidden, .enabled, .start: // flags and the start range offer no choice
            return [] // an empty list
        }
    }

    /// The plain words for each skip type number of the Matroska element list (ChapterSkipType), shown in the menu.
    static let skipTypes: [(number: Int64, title: String)] = [ // a list of (number, title) pairs for the menu
        (0, "Not skippable"), (1, "Opening credits"), (2, "End credits"), (3, "Recap"), (4, "Next-episode preview"),
        (5, "Preview"), (6, "Advertisement"), (7, "Intro")]

    /// How many conditions and groups this node holds, itself included. The worker refuses more than 200.
    var nodeCount: Int { 1 + items.reduce(0) { $0 + $1.nodeCount } } // computed: this node plus all nodes below it
}

/// A saved set of rules and settings that the sheet can load: the built-in "Songs" preset, and any the person saves.
/// The JSON is exactly what the worker's `edition_filter.builtin_presets` prints for one preset.
struct EditionPreset: Codable, Equatable {
    // The name shown in the preset menu.
    var title: String
    // The rule tree.
    var rules: EditionRule
    // "outermost" or "innermost".
    var strategy: String
    // True to cut unmatched inner parts out of a kept chapter (only with "outermost").
    var cutInner: Bool

    /// The built-in preset: a name that contains the music note symbol (U+266B) in any language, outermost match wins,
    /// inner parts kept. The same as the worker's `builtin_presets()["songs"]`, which a test compares.
    /// - Parameter extraSymbols: true to also match U+266A and U+1F3B5 (off by default, D-239).
    static func songs(extraSymbols: Bool = false) -> EditionPreset {
        // One "name contains" condition per symbol.
        let symbols = ["\u{266B}"] + (extraSymbols ? ["\u{266A}", "\u{1F3B5}"] : [])
        // Make one condition per symbol: a "name contains" test.
        let conditions = symbols.map { symbol -> EditionRule in
            var rule = EditionRule(kind: .name) // a new name condition
            rule.op = "contains" // the test is "contains"
            rule.text = symbol // the text is the symbol
            return rule // the finished condition
        }
        // Any of the symbols joins them with "or".
        return EditionPreset(title: "Songs", rules: EditionRule(group: .any, items: conditions), strategy: "outermost", cutInner: false)
    }
}

/// What the person asked the generator for. The same keys as the worker's `edition_filter.generate` request.
struct EditionFilterRequest: Encodable, Equatable {
    // The rule tree.
    var rules: EditionRule
    // Position of the set to take chapters from; nil lets the worker use the default set.
    var source: Int?
    // "outermost" (default) or "innermost".
    var strategy = "outermost"
    // True to cut parts that do not match out of a kept chapter.
    var cutInner = false
    // Chapter UID (as text, because JSON keys are text) to "include" or "exclude".
    var overrides: [String: String] = [:]
    // True when the person agreed to ends being worked out for chapters that have none.
    var workedOutEnds = false
    // Source chapter UIDs in the order the person dragged them to; nil keeps time order.
    var order: [UInt64]?
    // The names of the new set.
    var names: [ChapterName] = []
    // True to make the new set the default set (off by default, D-240).
    var makeDefault = false

    // The JSON keys; `makeDefault` is written as "default" (a Swift keyword cannot be a property name).
    /// The JSON keys; `makeDefault` is written as "default" because the Swift word `default` cannot be a property name.
    private enum Keys: String, CodingKey { case rules, source, strategy, cutInner, overrides, workedOutEnds, order, names, `default` }

    /// Writes the request with the worker's key names, leaving out the fields that are nil.
    /// - Parameter encoder: the encoder to write into.
    /// - Throws: whatever the underlying encoder throws.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self) // a keyed container for writing
        try c.encode(rules, forKey: .rules) // the rule tree
        try c.encodeIfPresent(source, forKey: .source) // the source set number, only when it is set
        try c.encode(strategy, forKey: .strategy) // the nesting strategy
        try c.encode(cutInner, forKey: .cutInner) // whether inner parts are cut out
        try c.encode(overrides, forKey: .overrides) // the hand-chosen chapters
        try c.encode(workedOutEnds, forKey: .workedOutEnds) // whether worked-out ends are allowed
        try c.encodeIfPresent(order, forKey: .order) // the play order, only when it is set
        try c.encode(names, forKey: .names) // the new set's names
        try c.encode(makeDefault, forKey: .default) // whether the new set is the default
    }
}

/// `--generate-edition`: the job the editor sends. The worker changes nothing on disk; the editor adds the answer's set
/// to the list only when the person presses Add.
struct EditionFilterJob: Encodable {
    // The checked chapter list (exact times).
    var document: ChapterDocument
    // The rules and settings.
    var request: EditionFilterRequest
    // The media file, so the worker can read its exact length and the numbers that tags point at.
    var source: String?
    // The file's length in nanoseconds when the app knows it; the worker's own exact reading wins.
    var duration: Int64?
}

/// One row of the preview: one range that will play, in the order it will play.
struct EditionPreviewRow: Codable, Equatable, Identifiable {
    // Position in the stored (play) order, from 1.
    var order: Int
    // The name shown, with "(part n)" when a chapter was cut into parts.
    var name: String
    // Where the source chapter is, as positions at each level of the source set.
    var path: [Int]
    // Where the range starts and ends in the file, and how long it is (all exact nanoseconds).
    var sourceStart: Int64
    var sourceEnd: Int64 // exact nanoseconds in the file
    var length: Int64 // exact nanoseconds
    // Where the range starts and ends on the new set's own clock (the sum of the lengths before it).
    var virtualStart: Int64
    var virtualEnd: Int64 // on the new set's own clock
    // Why the row is there: rule matched, always included, merged with, worked-out end, part n of a cut.
    var reasons: [String]
    // The row's number is its identity within one preview.
    var id: Int { order }
}

/// A chapter that matched but was not added, with the reason (for example "inside a chapter that already plays").
struct EditionNotAdded: Codable, Equatable, Identifiable {
    // Where the chapter is in the source set.
    var path: [Int]
    // Its name.
    var name: String
    // Why it was not added.
    var reason: String
    // Path and name together tell two entries apart.
    var id: String { "\(path)/\(name)" }
}

/// A chapter that was neither matched nor inside one that plays.
struct EditionLeftOut: Codable, Equatable, Identifiable {
    // Where the chapter is in the source set.
    var path: [Int]
    // Its name.
    var name: String
    // The path tells two entries apart.
    var id: String { "\(path)" }
}

/// The totals line of the preview: how many ranges, how long they play, and how that compares with the source set.
struct EditionTotals: Codable, Equatable {
    // The number of ranges.
    var count: Int
    // Their total length, exact nanoseconds.
    var length: Int64
    // The span the source set covers, exact nanoseconds.
    var sourceLength: Int64
    // The source's length minus the new set's length.
    var difference: Int64
}

/// What the worker says the new set would be, row by row. The app and the worker agree on this shape (a test runs the
/// worker and decodes its answer here).
struct EditionPreview: Codable, Equatable {
    // One row per range, in play order.
    var rows: [EditionPreviewRow]
    // Matched chapters that were not added, with reasons.
    var notAdded: [EditionNotAdded]
    // Chapters left out.
    var leftOut: [EditionLeftOut]
    // One sentence for each merge of overlapping ranges.
    var merged: [String]
    // The totals line.
    var totals: EditionTotals
}

/// The worker's answer to `--generate-edition`.
struct EditionFilterReply: Decodable {
    // The new ordered set, or nil when something blocks it (such as a chosen chapter with no end).
    var edition: ChapterEdition?
    // The preview, which is present even when the set is not.
    var preview: EditionPreview
    // Errors and warnings about the set (the ordered-set checks) and about chapters that were refused.
    var problems: [ChapterProblem]
}

/// Where each chapter of an ordered set plays on the set's own clock, worked out from the chapters' own times.
/// Only the chapters that play count: a chapter with sub-chapters plays its leaves (RFC 9559, section 20.1.3), and a chapter with no end
/// plays nothing (VLC) and is counted as zero long.
struct OrderedTimeline: Equatable {
    // Where each chapter starts on the set's clock, keyed by its positions in the set.
    var starts: [[Int]: Int64] = [:]
    // The total length of the set, exact nanoseconds.
    var total: Int64 = 0
    // False when a chapter that plays had no known end or start, so the total may be short.
    var complete = true
}

/// The clock of an ordered set (D-278), with no window.
extension ChapterDocument {
    /// The timeline of one set, or nil when it is not an ordered set.
    /// - Parameters:
    ///   - number: the set's position.
    ///   - resolve: turns a chapter time into exact nanoseconds, or nil when it cannot be (a picture number with no table).
    /// - Returns: where each chapter plays on the set's own clock and the total.
    func orderedTimeline(of number: Int, resolve: (ChapterTime) -> Int64?) -> OrderedTimeline? {
        // Only an existing, ordered set has a clock of its own.
        guard editions.indices.contains(number), editions[number].ordered else { return nil }
        // The result and the running total.
        var result = OrderedTimeline()
        var running: Int64 = 0 // the clock position, in nanoseconds, where the next range will start
        // Walk the chapters in stored order, visiting a chapter's children before the next sibling.
        /// Local recursive helper: visits a list of chapters in stored order, a chapter's children before the next sibling.
        func visit(_ list: [Chapter], _ base: [Int]) {
            // One pass per chapter, with its position in the list.
            for (position, chapter) in list.enumerated() {
                let here = base + [position] // this chapter's path
                // A chapter is at the clock where its first leaf starts, which is the running total now.
                result.starts[here] = running
                // A chapter with no children is a leaf and plays its own range.
                if chapter.children.isEmpty {
                    // A leaf plays from its start to its end; both must be known and the end must not be before the start.
                    if let start = resolve(chapter.start), let end = chapter.end.flatMap(resolve) {
                        running += max(end - start, 0) // add the leaf's length (never negative) to the running total
                    } else {
                        // No usable end: it plays nothing, and the total is marked as possibly short.
                        result.complete = false
                    }
                } else {
                    // A parent plays its children, not itself.
                    visit(chapter.children, here)
                }
            }
        }
        // Start the walk at the set's top-level chapters.
        visit(editions[number].chapters, [])
        result.total = running // the total length of the set
        return result // the finished clock
    }
}

/// The pure rules for taking chapters out of one list (D-346), with no window.
enum ChapterListRules {
    /// True when `name` is exactly "Chapter " and a number made of the digits 0 to 9.
    static func isGeneratedName(_ name: String) -> Bool {
        // The fixed first part.
        guard name.hasPrefix("Chapter ") else { return false }
        // What is left must be one or more plain digits.
        let rest = name.dropFirst("Chapter ".count)
        return !rest.isEmpty && rest.allSatisfy { $0 >= "0" && $0 <= "9" }
    }

    /// The default name for a new chapter numbered `number`, written in the style of the list it joins. A list whose
    /// generated names have no leading zero ("Chapter 1", "Chapter 2") gets "Chapter 2"; a list of padded names
    /// ("Chapter 01") or a list with no generated names gets two digits ("Chapter 02"). The first generated name found decides.
    static func defaultName(number: Int, among siblings: [Chapter]) -> String {
        // The first generated name in the list shows the style in use.
        let sample = siblings.lazy.map { $0.firstName }.first { isGeneratedName($0) }
        // Padded unless that name is plainly written without a leading zero.
        let padded = sample.map { $0.dropFirst("Chapter ".count).hasPrefix("0") } ?? true
        return String(format: padded ? "Chapter %02d" : "Chapter %d", number)
    }

    /// A generated name ("Chapter 7", "Chapter 07", "Chapter 007") counted again as `number`. The number keeps the width the
    /// old one had when it was zero-padded, so "Chapter 01" becomes "Chapter 02", not "Chapter 2". A name that is not
    /// generated is returned as it is. The words are kept as they are, not replaced by English.
    static func renumberedName(_ name: String, to number: Int) -> String {
        // Only an exact "Chapter N" is counted again.
        guard isGeneratedName(name) else { return name }
        // The old digits.
        let digits = name.dropFirst("Chapter ".count)
        // Padded only when the old number started with a zero.
        let width = digits.hasPrefix("0") ? digits.count : 1
        // The words as they were, then the new number at the old width.
        return String(name.prefix("Chapter ".count)) + String(format: "%0\(width)d", number)
    }

    /// The list with every generated name counted again by position, after a chapter was added. Like `removing`, it
    /// changes nothing unless the list is plain (not ordered or linked) and every chapter has only generated names, so a
    /// list with a name the person wrote is left as it is. Each name keeps its own width ("Chapter 2" stays plain).
    static func renumbered(_ list: [Chapter], plain: Bool) -> [Chapter] {
        guard plain, isPlain(list), list.allSatisfy({ !$0.names.isEmpty && $0.names.allSatisfy { isGeneratedName($0.name) } }) else { return list }
        var result = list
        for index in result.indices {
            for n in result[index].names.indices { result[index].names[n].name = renumberedName(result[index].names[n].name, to: index + 1) }
        }
        return result
    }

    /// The names after the main name is renamed from the chapter list (build 84, P16). The main name is the one the list
    /// shows: the first name that is not empty, or the first name when all are empty. Other names, and every language, stay
    /// as they are. A row with no names gets one. The text is kept as typed, the same as the name boxes in the details pane.
    /// - Parameters:
    ///   - names: the row's names now.
    ///   - text: the new main name.
    ///   - newLanguage: the language of the one name a row with no names gets (the caller passes the first common language).
    /// - Returns: the new names.
    static func renamed(_ names: [ChapterName], to text: String, newLanguage: String = "und") -> [ChapterName] {
        // No names yet: one new name in the language given.
        guard !names.isEmpty else { return [ChapterName(name: text, language: newLanguage)] }
        var result = names
        // The name the list shows, else the first.
        let index = result.firstIndex { !$0.name.isEmpty } ?? 0
        result[index].name = text
        return result
    }

    /// The list with each missing end set to the next chapter's start (D-369), so the chapters meet with no gap and no overlap.
    ///
    /// The rule, in one place: a chapter with no end, followed by a chapter whose start is later, ends where that next
    /// chapter starts. The same is done inside each chapter's sub-chapters, among the sub-chapters only (a sub-chapter never
    /// borrows from outside its parent). The last chapter of a list, and the last sub-chapter of a parent, take `lastEnd`
    /// when it is given and later than their start (D-382: the last chapter runs to the end of the file, and the last
    /// sub-chapter to the end of its parent); with no `lastEnd` they are left alone.
    /// A chapter that already has an end keeps it, whether it leaves a gap or overlaps. A chapter whose start or whose next
    /// start is a picture number the app cannot turn into a time yet is left alone. A list with a link to another file's
    /// segment is returned unchanged (an ordered set is skipped by `filledEnds(in:)`).
    /// - Parameters:
    ///   - list: one list of sibling chapters.
    ///   - lastEnd: the end to give the last chapter of the list when it has none, in nanoseconds, or nil to leave it.
    /// - Returns: the new list.
    static func fillingEnds(_ list: [Chapter], lastEnd: Int64? = nil) -> [Chapter] {
        // A linked list is not a plain one: leave it exactly as it is.
        guard isPlain(list) else { return list }
        // Work on a copy.
        var result = list
        // Visit every chapter.
        for position in result.indices {
            // Only a chapter with no end, and a chapter after it, can be filled from the next start.
            if result[position].end == nil, position + 1 < result.count,
               // Both starts must be exact times, and the next must come later, or the new end would be before the start.
               let mine = result[position].start.knownNanoseconds, let next = result[position + 1].start.knownNanoseconds, next > mine {
                // The end is exactly the next start, in nanoseconds.
                result[position].end = .nanoseconds(next)
            // The last chapter takes the given end (the file's end, or its parent's end), when that is later than its start.
            } else if result[position].end == nil, position + 1 == result.count, let limit = lastEnd,
                      let mine = result[position].start.knownNanoseconds, limit > mine {
                // It runs to the end.
                result[position].end = .nanoseconds(limit)
            }
            // Sub-chapters are matched among themselves; the last one ends where its parent ends, when the parent has an end.
            result[position].children = fillingEnds(result[position].children, lastEnd: lastEnd == nil ? nil : result[position].end.flatMap { $0.knownNanoseconds })
        }
        return result
    }

    /// The document with the missing ends filled in every plain, editable, not-ordered set (D-369). Ordered, linked and
    /// read-only sets are untouched.
    /// - Parameters:
    ///   - document: the document as the file holds it.
    ///   - fileEnd: the file's length in nanoseconds, given to the last chapter when it has no end (D-382), or nil.
    /// - Returns: the new document.
    static func filledEnds(in document: ChapterDocument, fileEnd: Int64? = nil) -> ChapterDocument {
        // Work on a copy.
        var result = document
        // Visit each set; only a plain editable set is changed.
        for number in result.editions.indices where !result.editions[number].ordered && !result.editions[number].readOnly {
            result.editions[number].chapters = fillingEnds(result.editions[number].chapters, lastEnd: fileEnd)
        }
        return result
    }

    /// True when the list is not a linked one: no chapter in it points at another file's segment.
    static func isPlain(_ list: [Chapter]) -> Bool { list.allSatisfy { $0.segmentUid == nil } }

    /// What `removingBlank` did: the new list and the chapters taken out (D-394).
    struct BlankRemoval: Equatable {
        // The list after the removal.
        var chapters: [Chapter]
        // The chapters that were taken out, in order, as they were.
        var removed: [Chapter]
        // Where each removed chapter ended (nanoseconds), in the same order.
        var removedEnds: [Int64] = []
    }

    /// Takes the very short, entirely blank chapters out of one list (D-394), so no gap is left and nothing the person made is lost.
    ///
    /// A chapter is removed only when ALL of these hold: its id is in `blankIds` (the worker found every picture in it blank);
    /// its length is known and no more than `limit` seconds; every name it has is a generated "Chapter N" name; it has no
    /// picture, or only an automatic one (never one the person chose); it has no sub-chapters; it is not hidden or disabled;
    /// its id is not in `keeping` (chapters the person added or edited by hand); and the list is a plain one (no link to
    /// another file's segment). Its time is not left as a gap: the chapter before it is lengthened to the removed chapter's
    /// end, or, for the first chapter, the next chapter starts at the removed chapter's start. If every chapter would go,
    /// nothing is removed. When every chapter in the old list had a generated name the names are counted again 1 to n.
    /// Chapters inside a parent are never looked at: this works on one list at a time, and sub-chapters are left alone.
    /// - Parameters:
    ///   - chapters: one list of sibling chapters (the top level of a set).
    ///   - blankIds: the ids (UIDs) of the chapters the worker found entirely blank.
    ///   - limit: the longest a removed chapter may be, in seconds; 0 or less removes nothing.
    ///   - keeping: ids of chapters the person added or edited, which are never removed.
    ///   - fileEnd: the file's length in nanoseconds, the end of the last chapter when it has none, or nil.
    /// - Returns: the new list and what was removed.
    static func removingBlank(chapters list: [Chapter], blankIds: Set<UInt64>, limit: Double, keeping: Set<UInt64> = [],
                              fileEnd: Int64? = nil) -> BlankRemoval {
        // Off, nothing found, or a linked list: nothing changes.
        guard limit > 0, !blankIds.isEmpty, isPlain(list) else { return BlankRemoval(chapters: list, removed: []) }
        // The longest allowed length in nanoseconds.
        let longest = Int64(limit * 1_000_000_000)
        // Where each chapter ends: its own end, else the next chapter's start, else the file's end.
        func endOf(_ index: Int) -> Int64? {
            // Its own end when it has one.
            if let own = list[index].end?.knownNanoseconds { return own }
            // The next chapter's start.
            if index + 1 < list.count { return list[index + 1].start.knownNanoseconds }
            // The last chapter: the file's end.
            return fileEnd
        }
        // Whether the chapter at `index` may be removed.
        func removable(_ index: Int) -> Bool {
            // The chapter to judge.
            let chapter = list[index]
            // Found blank, a real id, and not made or edited by hand.
            guard chapter.uid != 0, blankIds.contains(chapter.uid), !keeping.contains(chapter.uid) else { return false }
            // No sub-chapters, not hidden or disabled.
            guard chapter.children.isEmpty, !chapter.hidden, chapter.enabled else { return false }
            // Every name is a generated one, and there is at least one.
            guard !chapter.names.isEmpty, chapter.names.allSatisfy({ isGeneratedName($0.name) }) else { return false }
            // No picture, or an automatic one; a picture the person chose keeps the chapter.
            if let picture = chapter.picture, picture.origin != "automatic" { return false }
            // The length must be known, positive and within the limit.
            guard let start = chapter.start.knownNanoseconds, let end = endOf(index), end > start, end - start <= longest else { return false }
            return true
        }
        // The positions to take out.
        let positions = Set(list.indices.filter(removable))
        // Nothing qualifies, or everything would go: leave the list alone.
        guard !positions.isEmpty, positions.count < list.count else { return BlankRemoval(chapters: list, removed: []) }
        // What is left, with the time of each removed chapter given to its neighbour.
        var rebuilt: [Chapter] = []
        // The start of a removed run at the front, to give to the first chapter that stays.
        var carried: ChapterTime?
        // Walk the old list in order.
        for index in list.indices {
            // A removed chapter.
            if positions.contains(index) {
                // At the front: remember where the run started.
                if rebuilt.isEmpty {
                    if carried == nil { carried = list[index].start }
                // After a kept chapter that has an end: it is lengthened to the removed chapter's end (a chapter with no end already runs on).
                } else if rebuilt[rebuilt.count - 1].end != nil {
                    // The removed chapter's end; none when it was the last with no end (then the one before runs to the end of the file).
                    rebuilt[rebuilt.count - 1].end = endOf(index).map { .nanoseconds($0) }
                }
            // A kept chapter.
            } else {
                var chapter = list[index]
                // It starts where the removed run at the front started.
                if let carried { chapter.start = carried }
                carried = nil
                rebuilt.append(chapter)
            }
        }
        // The removed chapters, as they were, and where each ended (the guard above made every end known).
        let order = positions.sorted()
        // Count generated names again, only when every chapter in the old list had one.
        let allGenerated = list.allSatisfy { !$0.names.isEmpty && $0.names.allSatisfy { isGeneratedName($0.name) } }
        if allGenerated {
            for index in rebuilt.indices {
                for n in rebuilt[index].names.indices { rebuilt[index].names[n].name = renumberedName(rebuilt[index].names[n].name, to: index + 1) }
            }
        }
        return BlankRemoval(chapters: rebuilt, removed: order.map { list[$0] }, removedEnds: order.map { endOf($0) ?? 0 })
    }

    /// A short time for a sentence: "0:00", "0:01.6", "1:02:03.25" (hours only when there are some; up to three decimals, trailing zeros dropped).
    static func shortTime(_ nanoseconds: Int64) -> String {
        // Whole milliseconds, rounded.
        let totalMs = Int((Double(max(nanoseconds, 0)) / 1_000_000).rounded())
        let hours = totalMs / 3_600_000, minutes = totalMs / 60_000 % 60, seconds = totalMs / 1000 % 60, ms = totalMs % 1000
        // The fraction without trailing zeros.
        var fraction = ms == 0 ? "" : String(format: ".%03d", ms)
        while fraction.hasSuffix("0") { fraction.removeLast() }
        // With or without hours.
        return hours > 0 ? String(format: "%d:%02d:%02d", hours, minutes, seconds) + fraction : String(format: "%d:%02d", minutes, seconds) + fraction
    }

    /// The plain sentence said after a removal (D-394), for the editor and the Run Log.
    static func blankSentence(_ result: BlankRemoval) -> String {
        // One time range for each removed chapter.
        let ranges = zip(result.removed, result.removedEnds).map { chapter, end in
            shortTime(chapter.start.knownNanoseconds ?? 0) + " to " + shortTime(end)
        }
        // One chapter, or several.
        let count = result.removed.count
        let one = count == 1
        return "Removed \(count) blank chapter\(one ? "" : "s"), \(ranges.joined(separator: "; ")), because every picture in \(one ? "it was" : "them were") blank. Undo puts \(one ? "it" : "them") back."
    }

    /// The list with the chapters at `positions` taken out.
    ///
    /// In a plain list: the first chapter left after a removed run takes the removed run's first start, so there is no gap;
    /// if the last chapter is removed, the one before it loses its end and so runs to the end of the file; and when every
    /// chapter in the list was named exactly "Chapter N" the names are counted 1 to n again, otherwise no name changes.
    ///
    /// - Parameters:
    ///   - positions: places in `list` to remove; places outside it are ignored.
    ///   - list: one list of sibling chapters.
    ///   - plain: false for an ordered set, which is only cut and not changed in any other way.
    /// - Returns: the new list.
    static func removing(_ positions: Set<Int>, from list: [Chapter], plain: Bool) -> [Chapter] {
        // What stays, in order.
        var result = list.indices.filter { !positions.contains($0) }.map { list[$0] }
        // An ordered or linked list is only cut.
        guard plain, isPlain(list), result.count != list.count else { return result }
        // Close each gap: walk the old list and carry the start of a removed run to the chapter after it.
        var carried: ChapterTime?
        var rebuilt: [Chapter] = []
        for index in list.indices {
            if positions.contains(index) {
                // Keep the first start of a run of removed chapters.
                if carried == nil { carried = list[index].start }
            } else {
                var chapter = list[index]
                // The chapter after a removed run starts where the run started.
                if let carried { chapter.start = carried }
                carried = nil
                rebuilt.append(chapter)
            }
        }
        // A removed run at the end: the chapter before it runs to the end of the file.
        if carried != nil, !rebuilt.isEmpty { rebuilt[rebuilt.count - 1].end = nil }
        result = rebuilt
        // Count generated names again only when every chapter in the old list had one.
        let allGenerated = list.allSatisfy { !$0.names.isEmpty && $0.names.allSatisfy { isGeneratedName($0.name) } }
        if allGenerated {
            for index in result.indices {
                // Each name keeps its own pattern: only the number changes, and a zero-padded number stays padded.
                for n in result[index].names.indices { result[index].names[n].name = renumberedName(result[index].names[n].name, to: index + 1) }
            }
        }
        return result
    }
}
