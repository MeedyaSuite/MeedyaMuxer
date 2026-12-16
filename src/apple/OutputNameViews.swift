// The File name field shown before a job, and the Output names settings.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: the naming rules and the OutputNamePlan result live in OutputName.swift (the same rules the worker
// repeats in output_names.py). This file only draws the field and the settings page. OutputNameField appears beside
// each queued job; OutputNameSettings is the Output names page of Settings.
// SwiftUI: https://developer.apple.com/documentation/swiftui/view
import SwiftUI

/// A labelled field for the name of an output file, with the whole resulting name, what stands in its way and the way
/// back to the default. Nothing is said by colour alone: a problem has a symbol and words.
///
/// The person edits only the part before the extension; the extension follows the output format and is shown beside it.
struct OutputNameField: View {
    /// What the file is, for VoiceOver: "the joined file", or the source's name.
    let subject: String // what the file is, spoken by VoiceOver
    /// What the person typed, or nil for the default.
    // Two-way link to the job's typed name; assigning nil goes back to the default. https://developer.apple.com/documentation/swiftui/binding
    @Binding var typed: String?
    /// The default name without its extension.
    let defaultStem: String // the stem is shown in the box when nothing was typed
    /// The checked result for the current name: full name, errors, warnings, a note and a suggested free name.
    let plan: OutputNamePlan // the checked result for the current name
    /// The extension without its dot, for example "mkv".
    let fileExtension: String // shown after the name, for example "mkv"

    // Adapts the optional `typed` to a plain String binding for the text field: it shows the default when nothing was typed.
    /// A text binding for the box: the typed text, or the default stem when nothing was typed.
    private var text: Binding<String> {
        // get: what the field shows.
        Binding(get: { typed ?? defaultStem },
                // set: runs on every edit.
                set: { value in
                    // A field writes back what it shows when it gains focus; that is not a change.
                    // Only an actual change counts as typing, so just focusing the field does not turn the default into a typed name.
                    if value != (typed ?? defaultStem) { typed = value }
                })
    }

    /// The state of the name in words, read by VoiceOver after the full name.
    // One sentence used for VoiceOver: either "Cannot be used" plus the first error, or the note and warnings.
    /// The name's status in one sentence for VoiceOver.
    private var state: String {
        // Errors win; only the first is read to keep it short.
        if let first = plan.errors.first { return "Cannot be used. " + first }
        // The optional note followed by the warnings; compactMap drops a nil note; joined with spaces.
        return ([plan.note] + plan.warnings).compactMap { $0 }.joined(separator: " ")
    }

    // Layout: field row, full-name line, error lines, a "use free name" button, then notes and warnings.
    /// The layout: the field row, the full name, errors, a "use free name" button, then notes and warnings.
    var body: some View {
        // Everything stacked, left aligned, tightly spaced.
        VStack(alignment: .leading, spacing: 3) {
            // Row: caption, text field, extension, reset button.
            HStack(spacing: 6) {
                // A visible caption; hidden from VoiceOver because the field has its own label.
                Text("File name").font(.caption).foregroundStyle(.secondary).accessibilityHidden(true)
                // The editable name without extension.
                TextField("File name", text: text)
                    // The caption above is the visible label, so the field draws none of its own.
                    .labelsHidden()
                    // Standard bordered field.
                    .textFieldStyle(.roundedBorder)
                    // Spoken label naming the file the field belongs to.
                    .accessibilityLabel("File name for \(subject), without its extension")
                    // Spoken value: what was typed, the full resulting name and the state in words.
                    .accessibilityValue("\(typed ?? defaultStem). Full name \(plan.name). \(state)")
                // The fixed extension, in a monospaced font.
                Text(".\(fileExtension)").font(.caption).monospaced()
                // Clears the typed name so the default pattern is used again.
                Button("Back to Default") { typed = nil }
                    // Nothing to reset while the default is in use.
                    .disabled(typed == nil)
                    // Spoken label naming the file.
                    .accessibilityLabel("Back to the default name for \(subject)")
            }
            // The full file name that will be written, so the person can see the extension and any added number.
            Text("Will be saved as \(plan.name)")
                .font(.caption) // small text
                .foregroundStyle(.secondary) // grey, so it reads as secondary information
                // At most two lines; a very long name is shortened in the middle so both its start and its ending show.
                .lineLimit(2)
                .truncationMode(.middle) // when shortened, the middle is replaced with an ellipsis so the start and the ending both show
                // Lets the person copy the name.
                .textSelection(.enabled)
                // Hover tooltip with the whole name.
                .help(plan.name)
            // One line per error; the text itself is the identity (an error text appears once).
            ForEach(plan.errors, id: \.self) { line in
                // A warning triangle with the words, so a problem is not shown by colour alone.
                Label(line, systemImage: "exclamationmark.triangle")
                    .font(.caption) // small text
                    .fixedSize(horizontal: false, vertical: true) // wraps onto more lines instead of being cut off
                    // Spoken with a prefix so VoiceOver says it is a problem.
                    .accessibilityLabel("Name problem: \(line)")
            }
            // A typed name that is taken comes with the next free name.
            if let free = plan.suggestion {
                // One click puts the free name into the field.
                Button("Use \(free).\(fileExtension)") { typed = free }
                    // Spoken description of the button.
                    .accessibilityLabel("Use the next free name, \(free).\(fileExtension)")
            }
            // The optional note first, then the warnings, each with an information symbol.
            ForEach([plan.note].compactMap { $0 } + plan.warnings, id: \.self) { line in
                // Information, not an error.
                Label(line, systemImage: "info.circle")
                    .font(.caption) // small text
                    .foregroundStyle(.secondary) // grey text for information
                    .fixedSize(horizontal: false, vertical: true) // wraps onto more lines instead of being cut off
            }
        }
    }
}

/// Settings, Output names: the pattern of each workflow's default name. A change applies to jobs added afterwards.
///
/// Each workflow (join, remux, convert, audio, trim) has its own pattern text, where {name} stands for the source name.
struct OutputNameSettings: View {
    // The pattern text for each workflow as shown in the fields, read once from the saved settings when the page is made.
    @State private var patterns: [OutputWorkflow: String] = Dictionary(
        // Builds a dictionary workflow -> its saved (or default) pattern.
        uniqueKeysWithValues: OutputWorkflow.allCases.map { ($0, $0.pattern(in: UserDefaults.standard)) })

    // A settings page with one text field per workflow, a Restore Defaults button and a note.
    /// The Output names settings page: one pattern box per workflow, a Restore Defaults button and a note.
    var body: some View {
        // Common page frame (SettingsLayout.swift) with the section title.
        SettingsPage(title: SettingsSection.outputNames.title) {
            // One field per workflow.
            ForEach(OutputWorkflow.allCases) { workflow in
                // The pattern field; its binding is built by hand below.
                TextField(workflow.title, text: Binding(
                    // Show the pending text, or the default if absent.
                    get: { patterns[workflow] ?? workflow.defaultPattern },
                    // On each edit: keep the text on screen, then save it only if it is sensible.
                    set: { value in
                        // Always update what is shown.
                        patterns[workflow] = value
                        // Back to the default: remove the saved setting instead of storing a copy of the default.
                        if value == workflow.defaultPattern {
                            // Forget the saved pattern.
                            UserDefaults.standard.removeObject(forKey: workflow.settingsKey)
                        // Save only a valid pattern, so a half-typed bad one never takes effect ("the last pattern that worked stays in use").
                        } else if OutputWorkflow.patternProblem(value) == nil {
                            // Save the pattern under this workflow's key.
                            UserDefaults.standard.set(value, forKey: workflow.settingsKey)
                        }
                    }))
                // Tooltip explaining the placeholder, with an example.
                .help("{name} stands for the source's name. Example: \(workflow.defaultPattern)")
                // Show the reason when the pattern shown is not valid.
                if let problem = OutputWorkflow.patternProblem(patterns[workflow] ?? workflow.defaultPattern) {
                    // Warning with the reason.
                    Label("\(problem) The last pattern that worked stays in use.",
                          systemImage: "exclamationmark.triangle")
                        .font(.callout) // medium-small text
                        .fixedSize(horizontal: false, vertical: true) // wraps onto more lines instead of being cut off
                }
            }
            // Resets every workflow.
            Button("Restore Defaults") {
                // Each workflow in turn.
                for workflow in OutputWorkflow.allCases {
                    // Remove the saved pattern.
                    UserDefaults.standard.removeObject(forKey: workflow.settingsKey)
                    // Show the default in the field.
                    patterns[workflow] = workflow.defaultPattern
                }
            }
            // A one-line note with a longer explanation in a popover (SettingsLayout.swift).
            SettingNote(summary: "{name} stands for the name of the source file. A name that is already taken gets a number.",
                        detail: "{name} stands for the name of the source file, or of the first clip for a join. The extension "
                        + "follows the output format. A name that is already taken gets a number, and nothing is ever "
                        + "replaced. Jobs already queued keep their names.")
        }
    }
}
