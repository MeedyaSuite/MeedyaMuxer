// The ONE review window a join asks its questions in (D-522, #685).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The window is a sheet of the main window. It is driven by `JoinReviewState` (src/apple/JoinReview.swift): the state says which sections
// to show, which ticks are needed and whether Join is on. `JoinReviewModel` below is the glue: it hands each answer to the state, asks the
// `JoinReviewDriver` (src/apple/JoinReviewBuilder.swift) for the new check, and lets only the latest result in. The join starts, or is
// cancelled, only through `decision()`, which gives one answer once.
import SwiftUI
import AppKit

/// How the review ended.
enum JoinReviewDecision {
    /// Join (or Add to Queue) was pressed with everything agreed.
    case join
    /// "Use MKV" was pressed: Output becomes MKV and the clips are checked again.
    case useMKV
    /// Cancel or Escape (or a Stop pressed elsewhere): nothing is written or queued.
    case cancel
    /// A check made after an answer found the join cannot be made; the refusal box says why.
    case refused(JoinRefusal)
}

/// The model of the review window: the state, the checks it has asked for and the one decision.
@MainActor
final class JoinReviewModel: ObservableObject, Identifiable {
    /// A new value for every review, so the sheet is rebuilt for a new join.
    let id = UUID()
    /// What the window shows; the only thing that changes while it is open.
    @Published private(set) var state: JoinReviewState
    /// The joined file's name, for the heading.
    let fileName: String
    /// The words on the button that goes ahead: "Join" or "Add to Queue".
    let confirmTitle: String
    /// The output format named in the heading ("MOV"), or empty.
    let outputFormat: String
    /// The output tracks whose answer the person changed since the window opened; they stay under "Please check" until it closes (D-563).
    @Published private(set) var touchedRows: Set<Int> = []
    /// Whether the folded "Looks right" rows are shown.
    @Published var showsLooksRight = false
    /// Runs the check for the answers chosen (the app's wiring: the driver, and the stop handling).
    private let recheck: (_ answers: [String: Int]) async -> JoinReviewDriver.Rechecked
    /// Ends the worker that is running for this review, if any (a Stop or a Cancel).
    private let endWorker: () -> Void
    /// Whether a Stop was pressed elsewhere in the app.
    private let stopWasPressed: () -> Bool
    /// The one decision, once made.
    private(set) var decided: JoinReviewDecision?
    /// The caller waiting for the decision.
    private var waiting: CheckedContinuation<JoinReviewDecision, Never>?
    /// True while checks are being run.
    private var pumping = false

    /// Opens a review on the first check.
    /// - Parameters:
    ///   - first: what the first worker comparison found.
    ///   - fileName: the joined file's name.
    ///   - confirmTitle: the words on the button that goes ahead.
    ///   - recheck: runs one new check for the answers.
    ///   - endWorker: ends the worker if one is running.
    ///   - stopWasPressed: whether Stop was pressed meanwhile.
    ///   - outputFormat: the output format for the heading ("MOV"); empty when not known.
    init(first: JoinReviewCheck, fileName: String, confirmTitle: String, outputFormat: String = "",
         recheck: @escaping (_ answers: [String: Int]) async -> JoinReviewDriver.Rechecked,
         endWorker: @escaping () -> Void, stopWasPressed: @escaping () -> Bool) {
        state = JoinReviewState(first: first)
        self.fileName = fileName
        self.confirmTitle = confirmTitle
        self.outputFormat = outputFormat
        self.recheck = recheck
        self.endWorker = endWorker
        self.stopWasPressed = stopWasPressed
    }

    /// Waits for the person's decision. Returns at once when it has been made already; gives the same answer to a second call.
    func decision() async -> JoinReviewDecision {
        if let decided { return decided }
        return await withCheckedContinuation { waiting = $0 }
    }

    /// Records the decision. Only the first one counts, so a double press cannot start or queue a join twice.
    private func settle(_ decision: JoinReviewDecision) {
        guard decided == nil else { return }
        decided = decision
        if let waiting { self.waiting = nil; waiting.resume(returning: decision) }
    }

    // MARK: What the person does

    /// Chooses an answer; the check is run again (the window stays as it is until the new result arrives, and Join is off meanwhile).
    func choose(_ questionID: String, option: Int) {
        guard decided == nil, state.answer(questionID, option: option) != nil else { return }
        // The card the answer belongs to stays under "Please check" until the window closes (D-563).
        if let row = state.check.pairing.first(where: { $0.id == questionID })?.row { touchedRows.insert(row) }
        pump()
    }

    /// Switches an agree tick on or off.
    func setTick(_ tick: JoinReviewTick, on: Bool) {
        guard decided == nil else { return }
        state.setTick(tick, on: on)
    }

    /// Join (or Add to Queue). Does nothing while Join is off.
    func join() {
        guard decided == nil, state.joinEnabled else { return }
        settle(.join)
    }

    /// "Use MKV": nothing is made here; Output switches to MKV and the clips are checked again.
    func useMKV() {
        guard decided == nil, state.driftOffersUseMKV else { return }
        endWorker()
        settle(.useMKV)
    }

    /// Cancel, Escape, or Stop while a check runs: nothing is written or queued, and a worker still running is ended.
    func cancel() {
        guard decided == nil else { return }
        endWorker()
        settle(.cancel)
    }

    /// Runs the checks that are asked for, one at a time; an answer given meanwhile is checked next and the older result is dropped.
    private func pump() {
        guard !pumping else { return }
        pumping = true
        Task { [self] in
            while decided == nil, state.isChecking {
                let sequence = state.requested
                let sent = state.answers
                let result = await recheck(sent)
                guard decided == nil else { break }
                // A Stop pressed elsewhere ends the review quietly.
                if stopWasPressed() { settle(.cancel); break }
                switch result {
                case .refused(let refusal): settle(.refused(refusal))
                // A result that is not the latest asked for is ignored by the state (and the loop asks again for the latest).
                case .check(let check): _ = state.receive(check, sequence: sequence, sent: sent)
                }
            }
            pumping = false
        }
    }

    // MARK: Reading the state for the view

    /// The position chosen for a question.
    func selection(_ questionID: String) -> Int { state.selected(questionID) ?? 0 }

    /// The pairing questions by id, for the cards.
    var pairingByID: [String: ReviewQuestion] { Dictionary(uniqueKeysWithValues: state.check.pairing.map { ($0.id, $0) }) }

    /// The choice number (the clip's track, -1 for none) now chosen for a clip of an output track, or nil when there is no such menu.
    func pickedChoice(row: Int, clip: Int, in questions: [String: ReviewQuestion]) -> Int? {
        guard let question = questions[JoinReviewBuilder.pairingID(row: row, clip: clip)] else { return nil }
        let place = selection(question.id)
        return question.options.indices.contains(place) ? question.options[place].reference : nil
    }

    /// How the output tracks split into "Please check" and "Looks right" now.
    var groups: JoinReviewLayout.Groups {
        let questions = pairingByID
        return JoinReviewLayout.groups(rows: state.check.rows, picked: { [self] row, clip in pickedChoice(row: row, clip: clip, in: questions) },
                                       recommends: { row, clip in questions[JoinReviewBuilder.pairingID(row: row, clip: clip)]?.recommended != nil },
                                       touched: touchedRows)
    }

    /// The words of an answer, with "(Recommended)" on the one the worker recommends.
    func label(_ question: ReviewQuestion, _ position: Int) -> String {
        question.options[position].label + (question.recommended == position ? " (Recommended)" : "")
    }
}

/// The review window (a sheet of the main window): a heading, the sections, and a fixed footer with the agree ticks and the buttons (D-562, D-563).
struct JoinReviewSheet: View {
    /// The model that holds the state and takes the answers.
    @ObservedObject var model: JoinReviewModel

    var body: some View {
        ScrollViewReader { scroller in
            VStack(alignment: .leading, spacing: 12) {
                heading
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        ForEach(model.state.sections, id: \.rawValue) { section in sectionView(section).id(section.rawValue) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.vertical, 4)
                }
                // While a check runs the answers are shown but cannot be agreed to; this keeps the person from reading stale figures as final.
                .opacity(model.state.isChecking ? 0.6 : 1)
                Divider()
                footer(scroller)
            }
            .padding(20)
        }
        // A resizable sheet with a remembered size, cut to a small screen, as the other sheets are. It opens bigger than before (900 x 700).
        .resizableSheet(minWidth: 600, minHeight: 380, idealWidth: 900, idealHeight: 700, autosaveName: "joinReview")
        // Escape is Cancel; it must never dismiss the sheet any other way.
        .interactiveDismissDisabled(true)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Review before joining \(model.fileName)")
        // When a new check arrives, VoiceOver is told what it says about Join.
        .onChange(of: model.state.isChecking) { checking in
            guard !checking else { return }
            let words = model.state.joinBlocker ?? "Checked again. You can join."
            NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested,
                                 userInfo: [.announcement: words, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        }
    }

    /// The title, the file's name with the number of clips, and the output format, so a remembered format is seen before anything is agreed.
    private var heading: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Review before joining").font(.title3.bold()).accessibilityAddTraits(.isHeader)
                let clips = model.state.check.rows.first?.cells.count
                Text("\(model.fileName)" + (clips.map { " · \($0) clips" } ?? "") + " · your clips are not changed. The recommended answers are already chosen.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            if !model.outputFormat.isEmpty {
                Text("Output: \(model.outputFormat)").font(.headline).accessibilityLabel("Output format \(model.outputFormat)")
            }
        }
    }

    // MARK: Sections

    /// One section: its heading and what it holds.
    @ViewBuilder
    private func sectionView(_ section: JoinReviewSection) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if section != .pairing || model.state.check.rows.isEmpty {
                Text(section.title).font(.headline).accessibilityAddTraits(.isHeader)
            }
            switch section {
            case .pairing: pairingView
            case .speakers, .sound: questionsView(model.state.questions(in: section))
            case .lostDetails: lostDetailsView
            case .drift: driftView
            case .starts: startsView
            }
        }
    }

    // MARK: The tracks

    /// The output tracks: those to look at first and open, then the rest folded into one line with a Show button (D-563).
    @ViewBuilder
    private var pairingView: some View {
        if model.state.check.rows.isEmpty {
            questionsView(model.state.questions(in: .pairing))
        } else {
            let groups = model.groups
            let questions = model.pairingByID
            let rows = model.state.check.rows
            if !groups.pleaseCheck.isEmpty {
                Text("Please check (\(groups.pleaseCheck.count))").font(.headline).accessibilityAddTraits(.isHeader)
                ForEach(groups.pleaseCheck, id: \.self) { id in card(rows[id], questions: questions, rows: rows) }
            }
            if !groups.looksRight.isEmpty {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Looks right (\(groups.looksRight.count))").font(.headline).accessibilityAddTraits(.isHeader)
                        Text(JoinReviewLayout.foldedSummary(rows: groups.looksRight.map { rows[$0] },
                                                            picked: { model.pickedChoice(row: $0, clip: $1, in: questions) }))
                            .font(.callout).foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 8)
                    Button(model.showsLooksRight ? "Hide" : "Show") { model.showsLooksRight.toggle() }
                        .accessibilityLabel(model.showsLooksRight ? "Hide the \(groups.looksRight.count) tracks that look right" : "Show the \(groups.looksRight.count) tracks that look right")
                }
                if model.showsLooksRight {
                    ForEach(groups.looksRight, id: \.self) { id in card(rows[id], questions: questions, rows: rows) }
                }
            }
        }
    }

    /// One output track as a numbered card: its heading, where it comes from, what to check, and one menu for each clip.
    /// The clips sit side by side when each gets at least 200 points, one under another when not.
    private func card(_ row: ReviewRow, questions: [String: ReviewQuestion], rows: [ReviewRow]) -> some View {
        let picked: (Int, Int) -> Int? = { model.pickedChoice(row: $0, clip: $1, in: questions) }
        let sentence = JoinReviewLayout.check(row: row, picked: { picked(row.id, $0) })
        let notes = JoinReviewLayout.sharedNotes(rows: rows, row: row, picked: picked)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\(row.outputNumber)").font(.callout.monospacedDigit().bold()).frame(minWidth: 22)
                    .padding(.vertical, 1).background(Color.secondary.opacity(0.15), in: Capsule()).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(JoinReviewLayout.heading(row)).font(.subheadline.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                    Text(JoinReviewLayout.source(row)).font(.caption).foregroundStyle(.secondary)
                }
            }
            ViewThatFits(in: .horizontal) {
                // Side by side, when every clip gets the room it needs.
                HStack(alignment: .top, spacing: 12) {
                    ForEach(row.cells.indices, id: \.self) { clip in
                        VStack(alignment: .leading, spacing: 3) {
                            clipName(row, clip)
                            clipMenu(row, clip, questions: questions)
                        }
                        .frame(minWidth: JoinReviewLayout.sideBySideMinimum, maxWidth: .infinity, alignment: .leading)
                    }
                }
                // Otherwise one under another, every menu starting at the same place.
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(row.cells.indices, id: \.self) { clip in
                        HStack(spacing: 8) {
                            clipName(row, clip).frame(width: 210, alignment: .leading)
                            clipMenu(row, clip, questions: questions)
                        }
                    }
                }
            }
            if !sentence.isEmpty {
                Label(sentence, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true).accessibilityLabel("Please check. " + sentence)
            }
            ForEach(notes, id: \.self) { Text($0).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.07)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.secondary.opacity(0.25)))
        .accessibilityElement(children: .contain)
    }

    /// "Clip 3: Bonus feat…_t103.mkv", cut in the middle so the end of the name (its number) shows; the whole name is in the tooltip.
    private func clipName(_ row: ReviewRow, _ clip: Int) -> some View {
        let name = row.clipNames.indices.contains(clip) ? row.clipNames[clip] : "clip \(clip + 1)"
        return Text("Clip \(clip + 1): \(name)").font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle).help(name)
    }

    /// The menu of one clip for one output track. The closed menu shows short words; the open menu, the tooltip and VoiceOver have every word.
    @ViewBuilder
    private func clipMenu(_ row: ReviewRow, _ clip: Int, questions: [String: ReviewQuestion]) -> some View {
        if let question = questions[JoinReviewBuilder.pairingID(row: row.id, clip: clip)], row.cells.indices.contains(clip) {
            let chosen = model.selection(question.id)
            let choices = row.cells[clip].choices
            let current = question.options.indices.contains(chosen) ? choices.first { $0.index == question.options[chosen].reference } : nil
            let currentFull = current.map { JoinReviewLayout.fullWords($0, recommended: question.recommended == chosen) } ?? ""
            Menu {
                ForEach(question.options.indices, id: \.self) { place in
                    let choice = choices.first { $0.index == question.options[place].reference }
                    let words = choice.map { JoinReviewLayout.fullWords($0, recommended: question.recommended == place) } ?? model.label(question, place)
                    Button { model.choose(question.id, option: place) } label: {
                        if place == chosen { Label(words, systemImage: "checkmark") } else { Text(words) }
                    }
                }
            } label: {
                Text(current.map(JoinReviewLayout.shortWords) ?? model.label(question, chosen)).lineLimit(1).truncationMode(.tail)
            }
            .help(currentFull)
            .accessibilityLabel(JoinReviewLayout.spoken(row, clip: clip, chosen: current, recommended: question.recommended == chosen))
            .accessibilityHint("Choose which track of this clip makes up this output track.")
        } else {
            // A clip with nothing to choose from has no menu.
            Text("No track").font(.callout).foregroundStyle(.secondary)
        }
    }

    /// The questions of a question section, each with its menu; a heading is shown where a group of questions starts.
    @ViewBuilder
    private func questionsView(_ questions: [ReviewQuestion]) -> some View {
        ForEach(Array(questions.enumerated()), id: \.element.id) { index, question in
            if !question.group.isEmpty, index == 0 || questions[index - 1].group != question.group {
                Text(question.group).font(.subheadline.weight(.semibold)).padding(.top, index == 0 ? 0 : 4)
            }
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(question.prompt).fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    Picker(question.prompt, selection: Binding(get: { model.selection(question.id) },
                                                              set: { model.choose(question.id, option: $0) })) {
                        ForEach(question.options.indices, id: \.self) { Text(model.label(question, $0)).tag($0) }
                    }
                    .labelsHidden()
                    .fixedSize()
                    .accessibilityLabel(question.group.isEmpty ? question.prompt : "\(question.group), \(question.prompt)")
                }
                let chosen = model.selection(question.id)
                if question.options.indices.contains(chosen), !question.options[chosen].detail.isEmpty {
                    Text(question.options[chosen].detail).font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !question.note.isEmpty {
                    Text(question.note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    /// The details that will not be kept (the agree tick is in the footer), or, when one can never be agreed to, the reason Join stays off.
    @ViewBuilder
    private var lostDetailsView: some View {
        let state = model.state
        let items = state.lossesToAgree
        if !items.isEmpty {
            Text("The joined file would not keep \(LossNotice.detailsWord(items.count)): \(LossNotice.summary(items)).")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            LossListView(items: items, sections: LossNotice.sections(items),
                         copyText: LossNotice.copyText(title: "Some details cannot be kept", message: LossNotice.summary(items), items: items))
        }
        ForEach(state.check.leftOut, id: \.self) { Text($0).font(.callout).fixedSize(horizontal: false, vertical: true) }
        if !state.check.switchLine.isEmpty, !items.isEmpty || !state.check.leftOut.isEmpty {
            Text(state.check.switchLine).font(.callout).fixedSize(horizontal: false, vertical: true)
        }
        if !state.neverAgreeable.isEmpty {
            Text(LossNotice.notAgreeable).font(.callout).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The sound that may drift against its pictures: the figures (the tick is in the footer), the warning, and "Use MKV".
    @ViewBuilder
    private var driftView: some View {
        let state = model.state
        ForEach(state.driftToAgree, id: \.id) { Text("• " + $0.text).font(.callout).fixedSize(horizontal: false, vertical: true) }
        ForEach(state.driftWarnings, id: \.self) { Text($0).font(.callout).fixedSize(horizontal: false, vertical: true) }
        if !state.driftToAgree.isEmpty {
            Text("Choosing MKV keeps the sound exact. Nothing is saved until you press \(model.confirmTitle).")
                .font(.caption).foregroundStyle(.secondary)
        }
        if state.driftOffersUseMKV {
            Button("Use MKV") { model.useMKV() }
                .accessibilityHint("Changes the output to MKV, which keeps the sound exact, and checks the clips again.")
        }
    }

    /// The starts that move to an earlier keyframe (the agree tick is in the footer).
    @ViewBuilder
    private var startsView: some View {
        ForEach(model.state.check.keyframeStarts, id: \.self) { Text($0).font(.callout).fixedSize(horizontal: false, vertical: true) }
    }

    // MARK: The footer

    /// How many details, drifts or starts a tick covers, for its words.
    private func count(_ tick: JoinReviewTick) -> Int {
        let state = model.state
        switch tick {
        case .lostDetails: return state.lossesToAgree.count + state.check.leftOut.count
        case .drift: return state.driftToAgree.count
        case .starts: return state.check.keyframeStarts.count
        }
    }

    /// The fixed bottom: each agree tick with a short count and Show (which scrolls to its list), then the line saying why Join is grey, then
    /// Cancel (Stop during a check) and Join. The ticks are not repeated in the list above.
    private func footer(_ scroller: ScrollViewProxy) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(model.state.requiredTicks, id: \.self) { tick in
                HStack {
                    Toggle(JoinReviewLayout.tickWords(tick, count: count(tick)),
                           isOn: Binding(get: { model.state.ticks.contains(tick) }, set: { model.setTick(tick, on: $0) }))
                        .disabled(model.state.isChecking)
                        .accessibilityHint("Joining stays off until this box is ticked.")
                    Button("Show") { withAnimation { scroller.scrollTo(tick.section.rawValue, anchor: .top) } }
                        .buttonStyle(.link)
                        .accessibilityLabel("Show the list for: \(tick.label)")
                    Spacer()
                }
            }
            HStack {
                if model.state.isChecking {
                    ProgressView().controlSize(.small).accessibilityLabel("Checking the clips")
                    Text("Checking the clips…")
                } else if let blocker = model.state.joinBlocker {
                    Text(blocker).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                Button(model.state.isChecking ? "Stop" : "Cancel") { model.cancel() }
                    .keyboardShortcut(.cancelAction)
                    .accessibilityLabel(model.state.isChecking ? "Stop checking and cancel" : "Cancel the join")
                    .accessibilityHint(model.state.isChecking ? "Ends the check and cancels. Nothing is written." : "Closes this window. Nothing is written or queued.")
                joinButton
            }
        }
        .font(.callout)
    }

    /// The Join button. Return presses it only when no tick is needed and every answer is the recommended one (D-497).
    @ViewBuilder
    private var joinButton: some View {
        let button = Button(model.confirmTitle) { model.join() }
            .disabled(!model.state.joinEnabled)
            .accessibilityLabel(model.confirmTitle == "Join" ? "Join the clips" : "Add the join to the queue")
            .accessibilityHint(model.state.joinBlocker ?? "Starts with the answers shown.")
        if model.state.returnApproves {
            button.keyboardShortcut(.defaultAction)
        } else {
            button
        }
    }
}
