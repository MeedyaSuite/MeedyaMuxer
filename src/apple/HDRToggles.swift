// The HDR operation toggles of the options panel.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1); `private` became internal where other files use it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Shows independent HDR operations and explains disabled choices.
struct HDRToggles: View {
    // HDR choices owned by the parent view.
    @Binding var choices: HDRChoices
    // Whether an operation (by worker name) is eligible.
    let available: (String) -> Bool
    // Why an operation is unavailable, or nil.
    let reason: (String) -> String?
    // Inspected videos, used for the removal label.
    let videos: [VideoHDRInspection]
    // When true, ticks for unavailable operations are hidden rather than shown.
    var showsApplicableChecksOnly = false
    /// A short line to show under a toggle (the Batch Defaults panel, #388). Nil shows no lines.
    var caption: ((String) -> String?)? = nil

    /// Bind a toggle without carrying an inapplicable selection into the per-track display.
    private func checked(_ key: WritableKeyPath<HDRChoices, Bool>, _ action: String) -> Binding<Bool> {
        // Read: show ticked only when applicable (if that mode is on). Write: store directly.
        Binding(get: { choices[keyPath: key] && (!showsApplicableChecksOnly || available(action)) },
                set: { choices.set(key, to: $0) }) // one rule keeps "change 7 to 8.1" and add/remove Dolby Vision apart (D-429)
    }

    /// The line under one toggle, when the caller gave one for it.
    @ViewBuilder private func line(_ action: String) -> some View {
        // Only draw a line when the caller supplied text.
        if let text = caption?(action) {
            // Small grey text, wrapping, indented under the toggle label.
            Text(text).font(.caption).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true).padding(.leading, 20)
        }
    }

    /// Five toggles: Dolby Vision from HDR10+, from HDR10, change 7 to 8.1, remove Dolby Vision, remove HDR10+. The change and the
    /// three other Dolby Vision choices turn each other off.
    var body: some View {
        // Stack the toggles and their optional captions.
        VStack(alignment: .leading, spacing: 5) {
            // Build DV profile 8.1 from HDR10+ dynamic metadata, keeping HDR10+; needs the dovi_tool and hdr10plus_tool programs.
            Toggle("Add Dolby Vision 8.1 from HDR10+", isOn: checked(\.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"))
                .disabled(!available("dv-from-hdr10plus"))
                .help(reason("dv-from-hdr10plus") ?? "Generate Dolby Vision Profile 8.1 metadata from HDR10+ and keep HDR10+. The video is not re-encoded. Needs dovi_tool and hdr10plus_tool.")
            // Optional caption for the toggle above.
            line("dv-from-hdr10plus")
            // Build DV 8.1 from static HDR10 values; needs dovi_tool.
            Toggle("Add Dolby Vision 8.1 from HDR10", isOn: checked(\.dolbyVisionFromHDR10, "dv-from-hdr10"))
                .disabled(!available("dv-from-hdr10"))
                .help(reason("dv-from-hdr10") ?? "Generate Dolby Vision Profile 8.1 metadata from static HDR10 values. The video is not re-encoded. Needs dovi_tool.")
            // Optional caption.
            line("dv-from-hdr10")
            // Change Dolby Vision profile 7 to 8.1 (#582, D-429): off by default; needs dovi_tool. The greyed reason is the worker's own.
            Toggle("Change Dolby Vision 7 to 8.1", isOn: checked(\.dolbyVision7To81, "dv-to-81"))
                .disabled(!available("dv-to-81"))
                .help(reason("dv-to-81") ?? "Rewrites a Dolby Vision 7 video's Dolby Vision data to profile 8.1, which most players and phones can play. The picture is not re-encoded and your original file is not changed. A video with a minimal second layer loses nothing you can see; a full second layer loses its extra detail, and you are asked to agree to that for each file. Cannot be combined with adding or removing Dolby Vision. Needs dovi_tool.")
            // Optional caption.
            line("dv-to-81")
            // Remove Dolby Vision; the title tells what stays. Profile 7 enhancement layers are discarded.
            Toggle(dolbyVisionRemovalLabel(for: videos, alsoRemovingHDR10Plus: choices.removeHDR10Plus),
                   isOn: checked(\.removeDolbyVision, "strip-dv"))
                .disabled(!available("strip-dv"))
                .help(reason("strip-dv") ?? "Keeps the HDR10 base and any HDR10+ metadata. To keep only the HDR10 base, also select Remove HDR10+ Metadata. Dolby Vision Profile 7 enhancement layers are discarded.")
            // Optional caption.
            line("strip-dv")
            // Strip HDR10+ dynamic metadata.
            Toggle("Remove HDR10+ Metadata", isOn: checked(\.removeHDR10Plus, "strip-hdr10plus"))
                .disabled(!available("strip-hdr10plus"))
                .help(reason("strip-hdr10plus") ?? "Keeps the HDR10 base and any Dolby Vision metadata unless you also select Remove Dolby Vision.")
            // Optional caption.
            line("strip-hdr10plus")
        }
    }
}
