// The finished, stopped, held and waiting lists of the Remuxing queue, plus the editable output name.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1): members of the app's window moved into an extension; `private` became internal where the extension needs it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

extension MacRemuxHelperApp {
    /// The jobs that have finished, each with its result, kept until Clear Finished is pressed (#404).
    var finishedJobsList: some View {
        VStack(alignment: .leading, spacing: 4) {
            // Heading row.
            HStack {
                // Heading with count.
                Text("Finished Jobs · \(FinishedRows.others(workflow.finishedJobs).count)").font(.headline)
                // Gap.
                Spacer()
                // Empties the finished list (does not delete any files).
                Button("Clear Finished", action: workflow.clearFinished)
                    // VoiceOver label.
                    .accessibilityLabel("Clear the finished jobs list")
            }
            // One entry per finished job; entries are Identifiable.
            ForEach(FinishedRows.others(workflow.finishedJobs)) { finished in
                finishedRow(finished)
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    /// The failed jobs, in their own section above the waiting jobs (D-632).
    var failedJobsList: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("Failed Jobs · \(FinishedRows.failed(workflow.finishedJobs).count)").font(.headline)
                Spacer()
                Button("Clear Failed", action: workflow.clearFailed)
                    .help("Forget the failed jobs. They can no longer be put back in the queue. Your files are not changed.")
                    .accessibilityLabel("Clear the failed jobs list")
            }
            ForEach(FinishedRows.failed(workflow.finishedJobs)) { finished in
                finishedRow(finished)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
    }

    /// One ended job: its badge, name, reason and buttons.
    func finishedRow(_ finished: FinishedJob) -> some View {
        // Top aligned row.
        HStack(alignment: .top) {
            // Coloured badge for the job's result (done, failed, ...), fixed width so names line up.
            JobStateBadge(state: finished.state).frame(width: 90, alignment: .leading)
            // Name and note column.
            VStack(alignment: .leading, spacing: 1) {
                // Job name on one line, middle cut so the extension shows.
                Text(finished.name).lineLimit(1).truncationMode(.middle)
                // The result note (for example output size or reason), small and grey.
                Text(finished.note).font(.caption).foregroundStyle(.secondary)
                // "12 details were not kept" with Show (b110 A6).
                AgreedDetailsLine(items: finished.agreedItems, name: finished.name)
            }
            // Gap.
            Spacer()
            // A finished job shows its saved file in Finder (D-527).
            if finished.canShowInFinder {
                Button("Show in Finder") { workflow.showInFinder(finished) }
                    .help("Show the saved file in Finder.")
                    .accessibilityLabel("Show \(finished.name) in Finder")
            }
            // A failed job opens its run log (D-527).
            if finished.canShowLog {
                Button("Show Log") { workflow.showLog(finished) }
                    .help("Open the run log of this job.")
                    .accessibilityLabel("Show the run log of \(finished.name)")
            }
            // A failed MP4 or MOV join that MKV would fix goes back to the Joining tab as MKV (b110; D-523).
            if workflow.canPutBackAsMKV(row: finished.id) {
                Button("Put Back as MKV") { workflow.putBackAsMKV(row: finished.id) }
                    .disabled(workflow.running)
                    .help("Put this join back in the Joining tab as MKV, which keeps the sound exact, and check it again. Your clips, trims and name are kept.")
                    .accessibilityLabel("Put \(finished.name) back as MKV")
            }
            // A failed job can go back in the waiting list; nothing runs until Run Queue is pressed (D-378).
            if workflow.failedJobShelf.canPutBack(row: finished.id) {
                Button("Put Back in Queue") { workflow.putBackInQueue(row: finished.id) }
                    // Greyed out only when waiting jobs cannot be changed (a single job is running alone).
                    .disabled(!workflow.canChangeWaitingJobs)
                    .help("Add this job to the waiting list again, with the answers it was added with. Nothing runs until you press Run Queue.")
                    .accessibilityLabel("Put \(finished.name) back in the queue")
            }
        }
        // VoiceOver reads each entry as one item instead of three pieces.
        .accessibilityElement(children: .combine)
    }

    /// Jobs that stopped after their copy for a detail that was not on the agreed list. The row offers Review….
    var stoppedJobs: some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 4) {
            // Heading with count.
            Text("Stopped for review · \(workflow.stoppedReviews.count)").font(.headline)
            // Reassurance: stopped jobs saved no output and changed no original.
            Text("Nothing was saved and the originals are not changed. Review the details, then run the job again without them if you wish.")
                // Caption.
                .font(.caption)
                // Grey.
                .foregroundStyle(.secondary)
            // One row per stopped review.
            ForEach(workflow.stoppedReviews) { stopped in
                // Name on the left, buttons on the right.
                HStack {
                    // Job name, middle cut.
                    Text(stopped.job.name).lineLimit(1).truncationMode(.middle)
                    // Gap.
                    Spacer()
                    // Opens the review of the details that stopped the job.
                    Button("Review…") { workflow.review(stopped.id) }
                        // Not while another job runs.
                        .disabled(workflow.running)
                        // VoiceOver label naming the job.
                        .accessibilityLabel("Review the details that stopped \(stopped.job.name)")
                    // Button with an icon label (dismiss).
                    Button {
                        // Removes this review from the list.
                        workflow.dismissReview(stopped.id)
                    } label: {
                        // Icon for the dismiss button.
                        Image(systemName: "xmark.circle")
                    }
                    // Borderless so the icon looks like a plain symbol.
                    .buttonStyle(.borderless)
                    // VoiceOver label naming the job.
                    .accessibilityLabel("Remove \(stopped.job.name) from the stopped list")
                }
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    /// Files whose catalog lookup was not sure and was held for review: pick a match, search another name, or skip.
    var heldLookups: some View {
        // Vertical stack: heading, explanation, then one row per held file.
        VStack(alignment: .leading, spacing: 4) {
            // Heading with the count; the ternary picks singular or plural wording.
            Text("Needs review · \(workflow.heldLookups.count) \(workflow.heldLookups.count == 1 ? "file" : "files")")
                // Headline font.
                .font(.headline)
            // Explanation: these files were finished with their existing tags because the catalog (online database) match was uncertain; adjacent literals are joined with +.
            Text("These files were finished with the tags they already had, because the catalog lookup was not sure. "
                 + "Resolve opens the file in Metadata, where you can pick a match, search another name or enter an ID.")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
            // One row per held lookup (HeldLookup is Identifiable).
            ForEach(workflow.heldLookups) { held in
                // Row: description on the left, buttons on the right.
                HStack {
                    // File name and reason column.
                    VStack(alignment: .leading, spacing: 1) {
                        // File name, one line, middle cut.
                        Text(held.file).lineLimit(1).truncationMode(.middle)
                        // Why the lookup was held (for example several close matches), small and grey.
                        Text(held.reason).font(.caption).foregroundStyle(.secondary)
                    }
                    // Gap pushing the buttons right.
                    Spacer()
                    // Opens the file in the Metadata tab so the user can pick a match.
                    Button("Resolve…") { workflow.resolveHeld(held) }
                        // Not while a job runs, because the Metadata tab would compete with it.
                        .disabled(workflow.running)
                        // VoiceOver label naming the file.
                        .accessibilityLabel("Resolve the catalog lookup for \(held.file)")
                    // Skip drops the entry and keeps the tags the file already has.
                    Button("Skip") { workflow.dismissHeld(held.id) }
                        // VoiceOver label naming the file.
                        .accessibilityLabel("Skip the catalog lookup for \(held.file)")
                }
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    /// The name a file in the list will be saved under, editable unless it replaces its original.
    /// Parameters: source is the listed input file; output is its planned output (name, extension, errors, and whether it replaces the original). Shows fixed text for replacements, or an editable name field otherwise.
    @ViewBuilder func outputName(of source: URL, _ output: PlannedOutput) -> some View {
        // When the output replaces the original, the name cannot be edited, so show it as plain text.
        if output.replaces {
            // States the name that will replace the original.
            Text("Replaces the original: \(output.plan.name)")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
                // One line.
                .lineLimit(1)
                // Middle cut so the extension shows.
                .truncationMode(.middle)
            // Show each planning error (such as an invalid or clashing name) with a warning icon; id: \.self uses the text as identity.
            ForEach(output.plan.errors, id: \.self) { Label($0, systemImage: "exclamationmark.triangle").font(.caption) }
        } else {
            // Otherwise show an editable name field.
            OutputNameField(subject: source.lastPathComponent,
                            // typed is a hand-made Binding to the custom name stored per source (nil means use the default name).
                            typed: Binding(get: { workflow.customNames[source] },
                                           set: { workflow.customNames[source] = $0 }),
                            // defaultStem is the default name without extension; plan validates the typed name; fileExtension is appended.
                            defaultStem: output.defaultStem, plan: output.plan, fileExtension: output.fileExtension)
                // Not while this file is still being read (a finished file can be edited while others are read, D-526).
                .disabled(workflow.isUnsettled(source))
        }
    }

    /// Show waiting jobs with each job’s saved settings and removal action.
    /// Parameter expanded: true lets the list take the height of all rows; false shows a short window of one or two rows (see the frame below).
    /// Parameter inList: true inside the Queue tab's one scrolling list, which does the scrolling itself, so this list adds no scroller of its own (D-527).
    func pendingQueue(expanded: Bool = false, inList: Bool = false) -> some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 4) {
            // Heading with how many jobs wait.
            Text("Queued Jobs · \(workflow.pendingJobs.count) waiting" + (workflow.activeJob == nil ? "" : ", 1 processing"))
                // Headline font.
                .font(.headline)
            // Reminder that options are saved at the moment of queueing.
            Text("Each job keeps the options it had when queued.")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
            // Scrolls when there are more jobs than the window shows; inside the Queue tab's list the whole list scrolls instead.
            queueRowsScroller(inList: inList, expanded: expanded) {
                // Lazy: rows are only built when they scroll into view, so long queues stay fast.
                LazyVStack(alignment: .leading, spacing: 4) {
                    // Section headers inside the Queue tab's one list.
                    if inList, workflow.activeJob != nil { Text("Processing").font(.subheadline.weight(.semibold)).padding(.top, 2) }
                    // The job being processed now stays first in the list. It cannot be removed, edited or moved: it shows a
                    // "Processing…" badge in place of the buttons. Stop (above) is the way to end it.
                    if let running = workflow.activeJob {
                        HStack {
                            JobStateBadge(state: .running).frame(width: 90, alignment: .leading)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(running.rowTitle).lineLimit(1).truncationMode(.middle)
                                    .accessibilityLabel(running.spokenTitle)
                                Text(running.settingsSummary).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .help("Being processed now. Use Stop to end it.")
                            Spacer()
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityHint("Being processed now; it cannot be removed")
                    }
                    if inList, !workflow.pendingJobs.isEmpty {
                        Text("Waiting · \(workflow.pendingJobs.count)").font(.subheadline.weight(.semibold)).padding(.top, 4)
                    }
                    // One row per waiting job.
                    ForEach(workflow.pendingJobs) { job in
                        // Row.
                        HStack {
                            // Fixed-width Waiting badge, so names line up with the finished list.
                            JobStateBadge(state: .waiting).frame(width: 90, alignment: .leading)
                            // Name and settings column.
                            VStack(alignment: .leading, spacing: 2) {
                                // 'source name → output name', one line, middle cut.
                                Text(job.rowTitle).lineLimit(1).truncationMode(.middle)
                                    // VoiceOver reads it in words, since the arrow symbol is not spoken well.
                                    .accessibilityLabel(job.spokenTitle)
                                // Short summary of the settings stored with this job.
                                Text(job.settingsSummary).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                // "12 details were not kept" with Show; read from the saved arguments, so an older saved queue also shows it (b110 A6).
                                AgreedDetailsLine(items: LossNotice.agreedItems(inArguments: job.arguments), name: job.name, waiting: true)
                            }
                            // Tooltip shows the full source path, output name and settings.
                            .help(job.inputs.map { $0.path.hasPrefix(FileFacts.volumeToken) ? DiscRules.shownName(ofInput: $0.path) : $0.path }.joined(separator: "\n") + "\nSaved as " + job.outputName + "\n" + job.settingsSummary)
                            // Gap.
                            Spacer()
                            // Back to its tab (locked while a run is active), up and down (the running job stays first).
                            if job.jobKind != .iamfCopy && job.jobKind != .lookupTag && job.jobKind != .discSave && job.jobKind != .layoutFix {
                                Button { workflow.editPendingJob(job.id) } label: { Image(systemName: "pencil") }
                                    .buttonStyle(.borderless)
                                    .help("Take this job back to its tab to change it")
                                    .accessibilityLabel("Edit \(job.name)")
                                    .disabled(workflow.running || workflow.inspecting)
                            }
                            Button { workflow.movePendingJob(job.id, by: -1) } label: { Image(systemName: "arrow.up") }
                                .buttonStyle(.borderless)
                                .help("Move up")
                                .accessibilityLabel("Move \(job.name) up")
                                .disabled(!workflow.canMovePendingJob(job.id, by: -1))
                            Button { workflow.movePendingJob(job.id, by: 1) } label: { Image(systemName: "arrow.down") }
                                .buttonStyle(.borderless)
                                .help("Move down")
                                .accessibilityLabel("Move \(job.name) down")
                                .disabled(!workflow.canMovePendingJob(job.id, by: 1))
                            // Button with an icon label.
                            Button {
                                // Removes the job from the queue (the source file is untouched).
                                workflow.removePendingJob(job.id, undoable: true)
                            } label: {
                                // Minus-in-circle icon.
                                Image(systemName: "minus.circle")
                            }
                            // Borderless so only the icon shows.
                            .buttonStyle(.borderless)
                            // VoiceOver label naming the job.
                            .accessibilityLabel("Remove \(job.name) from queue")
                            // A waiting job may be removed while a queue runs; only the job that is running cannot.
                            .disabled(!workflow.canChangeWaitingJobs)
                        }
                        // Drag a waiting job onto another to move it there (D-527); the Up and Down buttons stay for the keyboard and VoiceOver.
                        // A move the rules refuse goes as far as it legally can, and the status line says when it cannot go at all.
                        .draggable(job.id.uuidString)
                        .dropDestination(for: String.self) { dropped, _ in
                            guard let first = dropped.first, let moving = UUID(uuidString: first) else { return false }
                            workflow.movePendingJob(moving, onto: job.id)
                            return true
                        }
                    }
                }
            }
            // VoiceOver label for the scrolling list.
            .accessibilityLabel("Waiting jobs")
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }
}

extension MacRemuxHelperApp {
    /// The rows of the waiting list in a scroller of their own (Remuxing tab: a short window, or full height when `expanded`), or as they
    /// are when the Queue tab's one list already scrolls (D-527).
    @ViewBuilder func queueRowsScroller<Content: View>(inList: Bool, expanded: Bool, @ViewBuilder _ content: () -> Content) -> some View {
        if inList {
            // The whole Queue tab list scrolls; nothing here does.
            content()
        } else {
            // Window height: nil (natural height) when expanded; otherwise 31 points for one job or 66 for several.
            ScrollView { content() }
                .frame(height: expanded ? nil : workflow.pendingJobs.count == 1 ? 31 : 66)
        }
    }
}
