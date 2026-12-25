// Reads the worker's answer lines: only a line that carries this run's secret token is believed (D-216).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: EngineCall.swift starts the worker; this file reads what it printed. It has no window or process code, so a
// test can run it with canned lines. A line without the token is ordinary text (it may come from a file's own names or tags)
// and can never be taken for an answer.

// Foundation: Data and strings (https://developer.apple.com/documentation/foundation).
import Foundation

/// Reading a worker run's lines.
enum EngineLines {
    /// The text after `NAME=<token>:` of a line, only when the token is this run's; nil for any other line.
    /// - Parameters:
    ///   - line: one line of worker output.
    ///   - name: the marker, for example "MEEDYA_CATALOG_SEARCH".
    ///   - token: the random token this run's worker was given.
    static func body(of line: String, name: String, token: String) -> Data? {
        // The exact start the line must have.
        let prefix = "\(name)=\(token):"
        guard !token.isEmpty, line.hasPrefix(prefix) else { return nil }
        return Data(line.dropFirst(prefix.count).utf8)
    }

    /// The JSON of the last answer line called `name` that carries this run's token, or nil when there is none.
    /// - Parameters:
    ///   - name: the marker, for example "MEEDYA_CATALOG_SEARCH".
    ///   - token: this run's token.
    ///   - lines: what the worker printed.
    static func answer(_ name: String, token: String, in lines: [String]) -> Data? {
        // The last matching line wins; a line from a file's own text lacks the token and is skipped.
        for line in lines.reversed() {
            if let body = body(of: line, name: name, token: token) { return body }
        }
        return nil
    }

    /// The plain sentence that explains a failed run: the worker's last un-indented `<step> failed: <Type>: <reason>` line gives
    /// the reason; otherwise the last plain line it printed; otherwise nil. Lines of the technical trace are indented and never used.
    static func failureReason(in lines: [String]) -> String? {
        // The worker's own failure line.
        for line in lines.reversed() where !line.hasPrefix(" ") && !line.hasPrefix("\t") {
            if let range = line.range(of: " failed: ") {
                let rest = String(line[range.upperBound...])
                // "Type: reason" keeps the reason only.
                if let colon = rest.range(of: ": ") { return String(rest[colon.upperBound...]).trimmingCharacters(in: .whitespaces) }
                return rest.trimmingCharacters(in: .whitespaces)
            }
        }
        return nil
    }
}
