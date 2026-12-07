// Print the cover picture Apple's reader (AVFoundation) finds in a file: its size in bytes and a SHA-256.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// cover_check FILE   prints "COUNT SIZE SHA256" for the artwork items of the file's common metadata, one line per item.
// Used by tests/test_cover_limits.py on generated files only. Nothing is played.
//
// How it fits the project: the cover tests build MP4/M4A files with embedded artwork and need an independent
// witness that Apple's own reader can still see that artwork (and that it is byte-for-byte the picture that went in).
// This tiny command-line tool is that witness. It is compiled by the test with swiftc and run once per file.
// Output format: first a line "COUNT n", then one "ITEM <bytes> <sha256-hex>" line per artwork item.
// Exit status: 0 on success, 1 on a usage error or when AVFoundation throws.
// Import the framework that reads media files and their metadata.
import AVFoundation
// Import Apple's CryptoKit so SHA256 is available without a third-party library.
import CryptoKit
// Import Foundation for URL, FileHandle, Data and CommandLine.
import Foundation

/// The program entry point: the @main attribute makes this struct's static main() the start of the tool.
/// It prints one COUNT line then one ITEM line per cover; any failure writes to standard error and exits 1.
@main struct CoverCheck {
    /// Async entry point (AVFoundation's load(...) calls are async); no inputs besides the command line.
    static func main() async {
        // The raw command-line words: element 0 is the tool's own path, element 1 should be the media file.
        let args = CommandLine.arguments
        // guard-else exits early on wrong usage: print the usage hint to stderr (not stdout, so output stays parseable) and exit 1.
        guard args.count == 2 else { FileHandle.standardError.write(Data("Use: cover_check FILE\n".utf8)); exit(1) }
        // Open the file as an AVURLAsset (nothing is decoded or played; it only reads the container's metadata).
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        // do-catch because the async load can throw (unreadable or corrupt file).
        do {
            // Load the "common" metadata (the format-neutral title/artist/artwork set) asynchronously.
            let items = try await asset.load(.commonMetadata)
            // Keep only items whose identifier is the common artwork identifier, so text tags are ignored.
            let art = AVMetadataItem.metadataItems(from: items, filteredByIdentifier: .commonIdentifierArtwork)
            // First output line: how many artwork items Apple's reader found (a test may expect 0 when a cover is too large).
            print("COUNT \(art.count)")
            // Visit each artwork item in file order.
            for item in art {
                // Load the item's raw bytes; the optional is nil if the item has no data payload, in which case it is skipped.
                if let data = try await item.load(.dataValue) {
                    // Print byte size and the SHA-256 as lowercase hex (map each byte to two hex digits, then join them).
                    print("ITEM \(data.count) \(SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined())")
                }
            }
        // Any thrown error lands here.
        } catch {
            // Report the error text on stderr so the Python test can show why it failed.
            FileHandle.standardError.write(Data("\(error)\n".utf8))
            // Non-zero exit tells the calling test that the check could not run.
            exit(1)
        }
    }
}
