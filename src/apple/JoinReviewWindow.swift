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
    init(first: JoinReviewCheck, fileName: String, confirmTitle: String,
         recheck: @escaping (_ answers: [String: Int]) async -> JoinReviewDriver.Rechecked,
         endWorker: @escaping () -> Void, stopWasPressed: @escaping () -> Bool) {
        state = JoinReviewState(first: first)
        self.fileName = fileName
        self.confirmTitle = confirmTitle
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

    /// The words of an answer, with "(Recommended)" on the one the worker recommends.
    func label(_ question: ReviewQuestion, _ position: Int) -> String {
        question.options[position].label + (question.recommended == position ? " (Recommended)" : "")
    }
}

/// The review window (a sheet of the main window).
struct JoinReviewSheet: View {
    /// The model that holds the state and takes the answers.
    @ObservedObject var model: JoinReviewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Review before joining").font(.title3.bold()).accessibilityAddTraits(.isHeader)
            Text("\(model.fileName): your clips are not changed. The recommended answers are already chosen.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    ForEach(model.state.sections, id: \.rawValue) { section in sectionView(section) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, 4)
            }
            // While a check runs the answers are shown but cannot be agreed to; this keeps the person from reading stale figures as final.
            .opacity(model.state.isChecking ? 0.6 : 1)
            Divider()
            footer
        }
        .padding(20)
        // A resizable sheet with a remembered size, cut to a small screen, as the other sheets are.
        .resizableSheet(minWidth: 600, minHeight: 380, idealWidth: 660, idealHeight: 560, autosaveName: "joinReview")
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

    // MARK: Sections

    /// One section: its heading and what it holds.
    @ViewBuilder
    private func sectionView(_ section: JoinReviewSection) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(section.title).font(.headline).accessibilityAddTraits(.isHeader)
            switch section {
            case .pairing, .speakers, .sound: questionsView(model.state.questions(in: section))
            case .lostDetails: lostDetailsView
            case .drift: driftView
            case .starts: startsView
            }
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

    /// The agree tick, with its words.
    private func tickView(_ tick: JoinReviewTick) -> some View {
        Toggle(tick.label, isOn: Binding(get: { model.state.ticks.contains(tick) }, set: { model.setTick(tick, on: $0) }))
            .disabled(model.state.isChecking)
            .accessibilityHint("Joining stays off until this box is ticked.")
    }

    /// The details that will not be kept, with their agree tick (or, when one can never be agreed to, the reason Join stays off).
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
        } else {
            tickView(.lostDetails)
        }
    }

    /// The sound that may drift against its pictures: the figures, the tick (or the warning), and "Use MKV".
    @ViewBuilder
    private var driftView: some View {
        let state = model.state
        ForEach(state.driftToAgree, id: \.id) { Text("• " + $0.text).font(.callout).fixedSize(horizontal: false, vertical: true) }
        ForEach(state.driftWarnings, id: \.self) { Text($0).font(.callout).fixedSize(horizontal: false, vertical: true) }
        if !state.driftToAgree.isEmpty {
            Text("Choosing MKV keeps the sound exact. Nothing is saved until you press \(model.confirmTitle).")
                .font(.caption).foregroundStyle(.secondary)
            tickView(.drift)
        }
        if state.driftOffersUseMKV {
            Button("Use MKV") { model.useMKV() }
                .accessibilityHint("Changes the output to MKV, which keeps the sound exact, and checks the clips again.")
        }
    }

    /// The starts that move to an earlier keyframe, with their agree tick.
    @ViewBuilder
    private var startsView: some View {
        let state = model.state
        ForEach(state.check.keyframeStarts, id: \.self) { Text($0).font(.callout).fixedSize(horizontal: false, vertical: true) }
        tickView(.starts)
    }

    // MARK: Buttons

    /// The bottom row: what is happening or why Join is off, then Cancel (Stop during a check) and Join.
    private var footer: some View {
        HStack {
            if model.state.isChecking {
                ProgressView().controlSize(.small).accessibilityLabel("Checking the clips")
                Text("Checking the clips…")
            } else if let blocker = model.state.joinBlocker {
                Text(blocker).foregroundStyle(.secondary)
            }
            Spacer()
            Button(model.state.isChecking ? "Stop" : "Cancel") { model.cancel() }
                .keyboardShortcut(.cancelAction)
                .accessibilityLabel(model.state.isChecking ? "Stop checking and cancel" : "Cancel the join")
                .accessibilityHint(model.state.isChecking ? "Ends the check and cancels. Nothing is written." : "Closes this window. Nothing is written or queued.")
            joinButton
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
