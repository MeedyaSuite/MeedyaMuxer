// The HDR operation toggles of the options panel.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1); `private` became internal where other files use it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Shows the HDR operations that fit the file and explains the ones that fit but cannot run (D-549, D-552). An operation that
/// cannot apply to this kind of file is hidden (HDRShown), never greyed.
struct HDRToggles: View {
    // HDR choices owned by the parent view.
    @Binding var choices: HDRChoices
    // Whether an operation (by worker name, or "dv-add") is eligible.
    let available: (String) -> Bool
    // Why an operation is unavailable, or nil.
    let reason: (String) -> String?
    // Inspected videos: they decide which options are shown and how the removal is labelled.
    let videos: [VideoHDRInspection]
    /// Adds reach every video track (the Settings choice, D-362) instead of the main video only; removals always reach every track.
    var everyTrack = false
    /// The setting that measures every scene when Dolby Vision is added to HDR10 (D-552); only changes the note under the option.
    var measureEveryScene = false
    /// A short line to show under a toggle (the Batch Defaults panel, #388). Nil shows no lines.
    var caption: ((String) -> String?)? = nil

    /// Bind a toggle without carrying an inapplicable selection into the display.
    private func checked(_ key: WritableKeyPath<HDRChoices, Bool>, _ action: String) -> Binding<Bool> {
        // Read: show ticked only when applicable. Write: store directly.
        Binding(get: { choices[keyPath: key] && available(action) },
                set: { choices.set(key, to: $0) }) // one rule keeps "change 7 to 8.1" and add/remove Dolby Vision apart (D-429)
    }

    /// The line under one toggle, when the caller gave one for it.
    @ViewBuilder private func line(_ action: String) -> some View {
        // Only draw a line when the caller supplied text.
        if let text = caption?(action) {
            // Small grey text, wrapping, indented under the toggle label.
            Text(text).font(.caption).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true).padding(.leading, OptionLayout.captionInset)
        }
    }

    /// One option: the tick box with its 'i' note, then its optional line.
    @ViewBuilder private func row(_ title: String, _ key: WritableKeyPath<HDRChoices, Bool>, _ action: String,
                                  _ entry: OptionTextEntry, help: String) -> some View {
        // Same row layout as every other option: the 'i' in the shared right-hand column.
        OptionRowLine(control: {
            Toggle(title, isOn: checked(key, action))
                .disabled(!available(action))
                .help(reason(action) ?? help)
        }, info: { OptionInfoButton(entry: entry) })
        // The optional line under it.
        line(action)
    }

    /// The short note shown under an option that measures the picture (D-552).
    static let measuredNote = "Measures the brightness of each scene yourself; takes about 20 minutes for a 2-hour 4K film. Measured by MeedyaMuxer, not the film-maker's own data."

    /// The options that fit these videos, or the one line that says there is nothing to do.
    var body: some View {
        let facts = videos.map(\.facts) // the rules read plain facts
        let shown = HDRShown.of(facts, everyTrack: everyTrack) // what to show
        // Stack the toggles and their optional lines.
        VStack(alignment: .leading, spacing: 5) {
            // Two views (3D): every HDR switch is hidden and one line says so.
            if let line = shown.twoViewLine {
                Text(line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            // A plain picture: one line.
            if shown.notHDR {
                Text("This video is not HDR.").font(.caption).foregroundStyle(.secondary)
            } else if !shown.hasOptions && !shown.keptReasons.isEmpty {
                // Left as it is, with the reason.
                ForEach(shown.keptReasons, id: \.self) { why in
                    Text("Kept as it is. " + why).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            // The one Add Dolby Vision switch, named for the kind of each file.
            if !shown.addKinds.isEmpty {
                row(shown.addLabel, \.addDolbyVision, OptionRules.addDolbyVisionAction, OptionText.addDolbyVision,
                    help: "Adds Dolby Vision without re-encoding the picture. Needs dovi_tool (and hdr10plus_tool for HDR10+).")
                // The measuring note, when the measured route will be used for an HDR10 picture: its quick route is not allowed, the
                // setting asks for it, or HDR10+ is added in the same job.
                if facts.contains(where: { $0.addAction == "dv-from-measured" })
                    || (shown.addKinds.contains("hdr10") && (measureEveryScene || (choices.addHDR10Plus && shown.addHDR10Plus)))
                    && facts.contains(where: { $0.eligible.contains("dv-from-measured") }) {
                    Text(Self.measuredNote).font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true).padding(.leading, OptionLayout.captionInset)
                }
            }
            // Change Dolby Vision profile 7 to 8.1 (#582, D-429): off by default; needs dovi_tool. The greyed reason is the worker's own.
            if shown.change7 {
                row(OptionText.changeDolbyVision7.title, \.dolbyVision7To81, "dv-to-81", OptionText.changeDolbyVision7,
                    help: "Rewrites a Dolby Vision 7 video's Dolby Vision data to profile 8.1, which most players and phones can play. The picture is not re-encoded and your original file is not changed. A video with a minimal second layer loses nothing you can see; a full second layer loses its extra detail, and you are asked to agree to that for each file. Cannot be combined with adding or removing Dolby Vision. Needs dovi_tool.")
            }
            // Remove Dolby Vision; the title tells what stays. Profile 7 enhancement layers are discarded.
            if !shown.removeBases.isEmpty {
                row(shown.removeLabel(keepsHDR10Plus: removalKeepsHDR10Plus(facts)), \.removeDolbyVision, "strip-dv",
                    OptionText.removeDolbyVision,
                    help: "Keeps the picture underneath and any HDR10+ data. To keep only the HDR10 base, also select Remove HDR10+. Dolby Vision profile 7 second layers are discarded.")
            }
            // Add HDR10+ made by measuring the picture (D-552); greyed with its reason until the worker offers it.
            if shown.addHDR10Plus {
                row(OptionText.addHDR10Plus.title, \.addHDR10Plus, OptionRules.addHDR10PlusAction, OptionText.addHDR10Plus,
                    help: "Measures each scene's brightness and adds HDR10+ data. The picture is not re-encoded and any Dolby Vision is kept.")
                // HDR10+ is always made by measuring.
                Text(Self.measuredNote).font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true).padding(.leading, OptionLayout.captionInset)
            }
            // Strip HDR10+ dynamic metadata.
            if shown.removeHDR10Plus {
                row(OptionText.removeHDR10Plus.title, \.removeHDR10Plus, "strip-hdr10plus", OptionText.removeHDR10Plus,
                    help: "Keeps the HDR10 base and any Dolby Vision data unless you also select Remove Dolby Vision.")
            }
        }
    }

    /// Whether the removal keeps HDR10+: every track that can lose Dolby Vision also has HDR10+ and the person is not removing it.
    private func removalKeepsHDR10Plus(_ facts: [HDRFacts]) -> Bool {
        let removable = facts.filter { $0.eligible.contains("strip-dv") } // the tracks the removal works on
        guard !removable.isEmpty, !choices.removeHDR10Plus else { return false }
        return removable.allSatisfy { $0.eligible.contains("strip-hdr10plus") } // all of them keep HDR10+
    }
}
