// Print the cover picture Apple's reader (AVFoundation) finds in a file: its size in bytes and a SHA-256.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// cover_check FILE   prints "COUNT SIZE SHA256" for the artwork items of the file's common metadata, one line per item.
// Used by tests/test_cover_limits.py on generated files only. Nothing is played.
import AVFoundation
import CryptoKit
import Foundation

@main struct CoverCheck {
    static func main() async {
        let args = CommandLine.arguments
        guard args.count == 2 else { FileHandle.standardError.write(Data("Use: cover_check FILE\n".utf8)); exit(1) }
        let asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
        do {
            let items = try await asset.load(.commonMetadata)
            let art = AVMetadataItem.metadataItems(from: items, filteredByIdentifier: .commonIdentifierArtwork)
            print("COUNT \(art.count)")
            for item in art {
                if let data = try await item.load(.dataValue) {
                    print("ITEM \(data.count) \(SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined())")
                }
            }
        } catch {
            FileHandle.standardError.write(Data("\(error)\n".utf8))
            exit(1)
        }
    }
}
