// The pure rules of the Metadata editor's sound marks and MeedyaMeta fields (D-317, D-318): the words a mark adds to a
// track name, tick lists held as one comma-separated text, and the words a queued save lists.
// Copyright © 2026 MWBM Partners. All rights reserved.

// No window is used here, so tests/metadata_marks_check.swift can check every rule on its own.

import Foundation // String methods

enum MetadataMarks {
    /// The word a mark adds to the track name, or nil for a mark that adds none.
    static func word(_ mark: String) -> String? {
        switch mark {
        case "binaural": return "Binaural"
        case "headphone": return "Headphone-processed"
        default: return nil
        }
    }

    /// The track name after the mark changes from `old` to `new`. `original` and `originalMark` are what the file holds.
    /// Only the exact word a mark added (or, for the file's own mark, the same word) is taken away again; a name is never
    /// left empty when the file's own name was not empty.
    static func title(_ current: String, original: String, originalMark: String, from old: String, to new: String) -> String {
        var title = current
        if let word = word(old) {
            let suffix = " (\(word))"
            if title.hasSuffix(suffix), old == originalMark || !original.hasSuffix(suffix) {
                title.removeLast(suffix.count)
            } else if title == word, original.isEmpty {
                title = ""
            }
        }
        if let word = word(new), title.range(of: word, options: .caseInsensitive) == nil {
            title = title.isEmpty ? word : "\(title) (\(word))"
        }
        return title
    }

    /// The parts of a comma-separated tick list.
    static func parts(_ value: String) -> [String] {
        value.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    /// The list with `choice` ticked or unticked, in the order of `order`. A part not in `order` is kept at the end.
    static func toggled(_ value: String, _ choice: String, on: Bool, order: [String]) -> String {
        var held = parts(value).filter { $0 != choice }
        if on { held.append(choice) }
        let known = order.filter { held.contains($0) }
        return (known + held.filter { !order.contains($0) }).joined(separator: ",")
    }

    /// What a queued save lists for these edits, or an empty string. Track ids count from 0; people count from 1.
    /// - Parameter coverNote: the words for a cover picture change (CoverRules.queueNote), or nil for none.
    static func summary(fieldCount: Int, marks: [String: String], coverNote: String? = nil) -> String {
        var lines = marks.sorted { (Int($0.key) ?? 0) < (Int($1.key) ?? 0) }.map { id, mark -> String in
            let number = (Int(id) ?? 0) + 1
            switch mark {
            case "binaural": return "Track \(number) marked binaural"
            case "headphone": return "Track \(number) marked headphone-processed"
            case "downmix": return "Track \(number) marked stereo fold-down"
            default: return "Track \(number) mark removed"
            }
        }
        if let coverNote { lines.append(coverNote) }
        if fieldCount > 0 { lines.append(fieldCount == 1 ? "1 tag change" : "\(fieldCount) tag changes") }
        return lines.joined(separator: ", ")
    }
}
