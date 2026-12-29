// The Fix Streaming Layout sheet: reading the folders, checking the files, and the question before anything is changed (D-596).
// Copyright © 2026 MWBM Partners. All rights reserved.

// SwiftUI sheet plus the small object that holds what it shows. The words come from LayoutFix.swift (pure, tested); the work is started
// by the Workflow in MacRemuxHelperApp.swift, which owns the queue. Nothing here writes to any file.
// See https://developer.apple.com/documentation/swiftui/view
import SwiftUI

/// What one open Fix Streaming Layout sheet is showing and holds: the stage, the files found, and the Stop for the check.
final class LayoutFixSession: ObservableObject, Identifiable {
    /// The stages of the sheet.
    enum Phase: Equatable {
        /// The folders are being read.
        case reading
        /// The files are being checked, `done` of `total`.
        case checking(done: Int, total: Int)
        /// The check is over and the sheet asks what to do.
        case ready(LayoutFix.Sheet)
        /// There is nothing to ask: no files, or the check failed. The sentence says why.
        case message(String)
    }

    // Identity for SwiftUI.
    let id = UUID()
    /// The stage now shown.
    @Published var phase = Phase.reading
    /// The quiet line about what the folder walk left out (links, hidden files, other disks), or nil.
    @Published var skippedNote: String?
    /// The files a fix would change, in order; filled when the check ends.
    var toFix: [URL] = []
    /// The Stop for the check's worker.
    let stop = SeparateStop()
    /// The name of the folder the files share, for the queue row.
    var folderName = ""
}

/// The sheet itself.
struct LayoutFixSheet: View {
    // What is shown.
    @ObservedObject var session: LayoutFixSession
    // True when the queue can take another job (it cannot while a single task holds the app).
    let canAdd: Bool
    // Ends the check (if it runs) and closes the sheet.
    let cancel: () -> Void
    // Adds the fix to the queue and leaves it waiting.
    let addToQueue: () -> Void
    // Adds the fix to the queue and starts the queue.
    let fixNow: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Fix Streaming Layout").font(.headline)
            switch session.phase {
            case .reading:
                // The folders are being read.
                HStack(spacing: 8) { ProgressView().controlSize(.small); Text("Looking for files…") }
                buttons(cancelTitle: "Cancel", actions: false)
            case .checking(let done, let total):
                // "Checking 30 of 52…" with a bar that moves.
                ProgressView(value: Double(min(done, total)), total: Double(max(total, 1)))
                    .accessibilityLabel("Checking files")
                    .accessibilityValue("\(min(done, total)) of \(total)")
                Text(LayoutFix.checkingWords(done: done, of: total))
                buttons(cancelTitle: "Cancel", actions: false)
            case .message(let words):
                Text(words).fixedSize(horizontal: false, vertical: true)
                if let note = session.skippedNote { Text(note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
                buttons(cancelTitle: "Done", actions: false)
            case .ready(let sheet):
                // The headline, then what changes and what does not.
                Text(sheet.headline).font(.title3).accessibilityAddTraits(.isHeader)
                if let promise = sheet.promise { Text(promise).fixedSize(horizontal: false, vertical: true) }
                if let safety = sheet.safety { Text(safety).fixedSize(horizontal: false, vertical: true) }
                // The two figures, read as one sentence by VoiceOver.
                if let space = sheet.space {
                    Text(space).font(.body.weight(.semibold))
                        .accessibilityLabel(sheet.spoken)
                }
                // A warning has a symbol and words, so it does not rely on colour.
                if let warning = sheet.spaceWarning {
                    Label(warning, systemImage: "exclamationmark.triangle").fixedSize(horizontal: false, vertical: true)
                }
                // Only the skip lines that apply.
                ForEach(sheet.skips, id: \.self) { line in
                    Text(line).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                if let note = session.skippedNote { Text(note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
                buttons(cancelTitle: sheet.canFix ? "Cancel" : "Done", actions: sheet.canFix)
            }
        }
        .padding(20)
        // Resizable with a remembered size, as every sheet is (D-136); the old fixed minimum of 460 wide is kept.
        .resizableSheet(minWidth: 460, minHeight: 280, idealWidth: 520, idealHeight: 380, autosaveName: "layoutFix")
    }

    /// The button row: Cancel (or Done), and for a question the two ways to go on.
    /// - Parameters: cancelTitle the first button's words; actions true to offer Add to Queue and Fix Now.
    private func buttons(cancelTitle: String, actions: Bool) -> some View {
        HStack {
            Spacer()
            Button(cancelTitle, action: cancel)
                .keyboardShortcut(actions || cancelTitle == "Cancel" ? .cancelAction : .defaultAction)
                .accessibilityLabel(cancelTitle == "Done" ? "Done" : "Cancel Fix Streaming Layout")
            if actions {
                Button("Add to Queue", action: addToQueue)
                    .disabled(!canAdd)
                    .help("Put the fix in the queue and leave it waiting. Nothing changes until you run the queue.")
                    .accessibilityLabel("Add the fix to the queue")
                Button("Fix Now", action: fixNow)
                    .keyboardShortcut(.defaultAction)
                    .disabled(!canAdd)
                    .help("Put the fix in the queue and start the queue now. Jobs already waiting run too.")
                    .accessibilityLabel("Fix the files now")
            }
        }
    }
}
