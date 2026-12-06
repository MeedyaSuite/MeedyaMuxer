// The File name field shown before a job, and the Output names settings.
// Copyright © 2026 MWBM Partners. All rights reserved.

import SwiftUI

/// A labelled field for the name of an output file, with the whole resulting name, what stands in its way and the way
/// back to the default. Nothing is said by colour alone: a problem has a symbol and words.
struct OutputNameField: View {
    /// What the file is, for VoiceOver: "the joined file", or the source's name.
    let subject: String
    /// What the person typed, or nil for the default.
    @Binding var typed: String?
    /// The default name without its extension.
    let defaultStem: String
    let plan: OutputNamePlan
    let fileExtension: String

    private var text: Binding<String> {
        Binding(get: { typed ?? defaultStem },
                set: { value in
                    // A field writes back what it shows when it gains focus; that is not a change.
                    if value != (typed ?? defaultStem) { typed = value }
                })
    }

    /// The state of the name in words, read by VoiceOver after the full name.
    private var state: String {
        if let first = plan.errors.first { return "Cannot be used. " + first }
        return ([plan.note] + plan.warnings).compactMap { $0 }.joined(separator: " ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 6) {
                Text("File name").font(.caption).foregroundStyle(.secondary).accessibilityHidden(true)
                TextField("File name", text: text)
                    .labelsHidden()
                    .textFieldStyle(.roundedBorder)
                    .accessibilityLabel("File name for \(subject), without its extension")
                    .accessibilityValue("\(typed ?? defaultStem). Full name \(plan.name). \(state)")
                Text(".\(fileExtension)").font(.caption).monospaced()
                Button("Back to Default") { typed = nil }
                    .disabled(typed == nil)
                    .accessibilityLabel("Back to the default name for \(subject)")
            }
            Text("Will be saved as \(plan.name)")
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .truncationMode(.middle)
                .textSelection(.enabled)
                .help(plan.name)
            ForEach(plan.errors, id: \.self) { line in
                Label(line, systemImage: "exclamationmark.triangle")
                    .font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Name problem: \(line)")
            }
            if let free = plan.suggestion {
                Button("Use \(free).\(fileExtension)") { typed = free }
                    .accessibilityLabel("Use the next free name, \(free).\(fileExtension)")
            }
            ForEach([plan.note].compactMap { $0 } + plan.warnings, id: \.self) { line in
                Label(line, systemImage: "info.circle")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// Settings, Output names: the pattern of each workflow's default name. A change applies to jobs added afterwards.
struct OutputNameSettings: View {
    @State private var patterns: [OutputWorkflow: String] = Dictionary(
        uniqueKeysWithValues: OutputWorkflow.allCases.map { ($0, $0.pattern(in: UserDefaults.standard)) })

    var body: some View {
        SettingsPage(title: SettingsSection.outputNames.title) {
            ForEach(OutputWorkflow.allCases) { workflow in
                TextField(workflow.title, text: Binding(
                    get: { patterns[workflow] ?? workflow.defaultPattern },
                    set: { value in
                        patterns[workflow] = value
                        if value == workflow.defaultPattern {
                            UserDefaults.standard.removeObject(forKey: workflow.settingsKey)
                        } else if OutputWorkflow.patternProblem(value) == nil {
                            UserDefaults.standard.set(value, forKey: workflow.settingsKey)
                        }
                    }))
                .help("{name} stands for the source's name. Example: \(workflow.defaultPattern)")
                if let problem = OutputWorkflow.patternProblem(patterns[workflow] ?? workflow.defaultPattern) {
                    Label("\(problem) The last pattern that worked stays in use.",
                          systemImage: "exclamationmark.triangle")
                        .font(.callout)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Button("Restore Defaults") {
                for workflow in OutputWorkflow.allCases {
                    UserDefaults.standard.removeObject(forKey: workflow.settingsKey)
                    patterns[workflow] = workflow.defaultPattern
                }
            }
            SettingNote(summary: "{name} stands for the name of the source file. A name that is already taken gets a number.",
                        detail: "{name} stands for the name of the source file, or of the first clip for a join. The extension "
                        + "follows the output format. A name that is already taken gets a number, and nothing is ever "
                        + "replaced. Jobs already queued keep their names.")
        }
    }
}
