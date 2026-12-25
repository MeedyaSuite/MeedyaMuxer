// Fixed cases for the review window's model (src/apple/JoinReviewWindow.swift): the one decision, stale results, Stop during a check.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with JoinReviewWindow.swift, JoinReviewBuilder.swift, JoinReview.swift, JoinChecking.swift, ResizableSheet.swift and the rule files by
// tests/test_join_review_model.py. No window is opened: only the model is used. Prints FAILED lines, then DONE.
import Foundation

/// The same shape as the app's entry in TrimPlayer.swift (that file needs the whole window code, so the check declares its own).
struct JoinClip: Identifiable, Hashable {
    let id = UUID()
    let url: URL
}

/// Counts what the model asked of its helpers.
@MainActor final class Probe {
    var rechecks: [[String: Int]] = []
    var workerEnded = 0
    var stopPressed = false
}

@main
struct JoinReviewModelCheck {
    /// A check with one pairing question of two answers, so answers can be given.
    static func base(_ starts: [String] = []) -> JoinReviewCheck {
        var made = JoinReviewCheck()
        made.pairing = [ReviewQuestion(id: "pair", prompt: "Clip 1", options: [ReviewOption(label: "a"), ReviewOption(label: "b")], recommended: 0, preselected: 0)]
        made.keyframeStarts = starts
        return made
    }

    @MainActor static func main() async {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // 1. A slow older check never overwrites a newer one; only the latest answer's check is taken, and the window waits for it.
        var probe = Probe()
        var model = JoinReviewModel(first: base(), fileName: "j.mkv", confirmTitle: "Join", recheck: { answers in
            probe.rechecks.append(answers)
            // The first check is slow, so the second answer arrives while it runs.
            if probe.rechecks.count == 1 { try? await Task.sleep(nanoseconds: 150_000_000) }
            return .check(base(probe.rechecks.count == 1 ? ["old"] : ["new"]))
        }, endWorker: { probe.workerEnded += 1 }, stopWasPressed: { probe.stopPressed })
        model.choose("pair", option: 1)
        check(model.state.isChecking && !model.state.joinEnabled, "Join is off while a check runs")
        model.join()
        check(model.decided == nil, "Join does nothing while a check runs")
        try? await Task.sleep(nanoseconds: 20_000_000)
        model.choose("pair", option: 0)
        try? await Task.sleep(nanoseconds: 500_000_000)
        check(!model.state.isChecking && model.state.check.keyframeStarts == ["new"], "the latest check is the one shown")
        check(probe.rechecks.count == 2 && probe.rechecks[0]["pair"] == 1 && probe.rechecks[1]["pair"] == 0, "each check is run with the answers given then")

        // 2. Join waits for the tick, then decides once; a second press or a Cancel afterwards changes nothing.
        check(model.state.requiredTicks == [.starts] && !model.state.joinEnabled, "the starts tick is needed")
        model.join()
        check(model.decided == nil, "Join does nothing until the tick is given")
        model.setTick(.starts, on: true)
        model.join(); model.join(); model.cancel(); model.useMKV()
        let decision = await model.decision()
        if case .join = decision { } else { check(false, "the decision is Join") }
        if case .join = await model.decision() { } else { check(false, "the same decision every time") }
        check(probe.workerEnded == 0, "Join ends no worker")
        model.choose("pair", option: 1)
        check(probe.rechecks.count == 2, "an answer after the decision does nothing")

        // 3. Cancel while a check runs ends the worker and the review, once.
        probe = Probe()
        model = JoinReviewModel(first: base(), fileName: "j.mkv", confirmTitle: "Join", recheck: { _ in
            try? await Task.sleep(nanoseconds: 300_000_000); return .check(base())
        }, endWorker: { probe.workerEnded += 1 }, stopWasPressed: { probe.stopPressed })
        model.choose("pair", option: 1)
        model.cancel(); model.cancel()
        if case .cancel = await model.decision() { } else { check(false, "Cancel decides Cancel") }
        check(probe.workerEnded == 1, "the running worker is ended once")
        try? await Task.sleep(nanoseconds: 400_000_000)
        check(model.decided != nil && model.state.isChecking, "a result after Cancel is ignored")

        // 4. A refusal from a check ends the review with the refusal.
        model = JoinReviewModel(first: base(), fileName: "j.mkv", confirmTitle: "Join", recheck: { _ in
            .refused(JoinRefusal(reason: "No room", kind: .space, useMKV: false, status: "x"))
        }, endWorker: { }, stopWasPressed: { false })
        model.choose("pair", option: 1)
        if case .refused(let refusal) = await model.decision() { check(refusal.reason == "No room", "the refusal reaches the caller") } else { check(false, "a refusal is the decision") }

        // 5. A Stop pressed elsewhere ends the review quietly.
        model = JoinReviewModel(first: base(), fileName: "j.mkv", confirmTitle: "Join", recheck: { _ in .check(base()) },
                                endWorker: { }, stopWasPressed: { true })
        model.choose("pair", option: 1)
        if case .cancel = await model.decision() { } else { check(false, "a Stop elsewhere cancels") }

        // 6. Use MKV is offered only for a drift on a non-MKV output.
        var drifting = base(); drifting.driftMode = "ask"; drifting.canUseMKV = true
        drifting.drift = [JoinSoundDrift.Item(id: "d", text: "t", ms: 30)]
        model = JoinReviewModel(first: drifting, fileName: "j.mp4", confirmTitle: "Join", recheck: { _ in .check(drifting) }, endWorker: { probe.workerEnded += 1 }, stopWasPressed: { false })
        model.useMKV()
        if case .useMKV = await model.decision() { } else { check(false, "Use MKV decides Use MKV") }
        let plain = JoinReviewModel(first: base(), fileName: "j.mp4", confirmTitle: "Join", recheck: { _ in .check(base()) }, endWorker: { }, stopWasPressed: { false })
        plain.useMKV()
        check(plain.decided == nil, "Use MKV does nothing without a drift")

        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
