// Fixed cases for the join check's three parts (src/apple/JoinChecking.swift): the frozen request, the check, finishing the job. No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with JoinChecking.swift, JoinAudioChoice.swift, JoinSoundDrift.swift, LossNotice.swift and SettingsStore.swift by
// tests/test_join_checking.py. Prints FAILED lines, then DONE.
import Foundation

/// The same shape as the app's entry in TrimPlayer.swift (that file needs the whole window code, so the check declares its own).
struct JoinClip: Identifiable, Hashable {
    let id = UUID()
    let url: URL
}

/// Canned worker answers: each call to the runner takes the next one and remembers the arguments it was given.
@MainActor final class Script {
    var replies: [JoinWorkerResult]
    var calls: [[String]] = []
    init(_ replies: [JoinWorkerResult]) { self.replies = replies }
    var runner: JoinWorkerRunner { { [self] arguments, _ in calls.append(arguments); return replies.isEmpty ? JoinWorkerResult(succeeded: false, lines: []) : replies.removeFirst() } }
}

@main
struct JoinCheckingCheck {
    /// Runs every case and exits non-zero when one failed.
    @MainActor static func main() async {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }
        /// A worker reply holding one comparison line.
        func answer(_ json: String) -> JoinWorkerResult { JoinWorkerResult(succeeded: true, lines: ["Comparing…", "MEEDYA_JOIN_CHECK=" + json]) }
        let readyJSON = #"{"ready":true,"differences":[],"options":[]}"#
        let pairingJSON = #"{"ready":true,"differences":[],"options":[],"pairing":{"clips":["a","b"],"rows":[{"type":"audio","label":"x","template":[0,0],"cells":[{"selected":0,"choices":[{"index":0,"label":"t"}]}]}]}}"#
        let spaceShort = #""space":{"needed":10,"free":1,"finished":5,"enough":false,"message":"There is not enough room."}"#
        let option = #"{"reference":0,"title":"t","summary":"s","button":"b","detail":"d","recommended":true}"#

        // 1. A request is a frozen copy.
        var clips = [JoinClip(url: URL(fileURLWithPath: "/a.mkv")), JoinClip(url: URL(fileURLWithPath: "/b.mkv"))]
        var ranges: [UUID: ClipRange] = [clips[0].id: ClipRange(start: "0:10", end: "", method: "keyframe")]
        var unit = "time"
        var options: [String: Any] = ["destination": "/out/j.mkv", "auroDetected": [[1], []], "auroUnchecked": [[], []], "lookup": true]
        let folder = URL(fileURLWithPath: "/out")
        let request = JoinRequest(clips: clips, ranges: ranges, unit: unit, auro: [:], format: "mkv", folder: nil, typedName: nil,
                                  outputFolder: folder, outputName: "j.mkv", beside: false, protectsUnchecked: true,
                                  options: ["trims": JoinRequest.trims(clips: clips, ranges: ranges, unit: unit)].merging(options) { a, _ in a })
        clips.removeAll(); ranges = [:]; unit = "frames"; options["destination"] = "/elsewhere"
        check(request.clips.count == 2, "a later change to the list does not change the request")
        check(request.ranges.count == 1 && request.unit == "time", "ranges and unit are copied")
        check(request.options["destination"] as? String == "/out/j.mkv", "options are copied")
        check(request.sources.map(\.path) == ["/a.mkv", "/b.mkv"], "sources in order")
        check(request.output.path == "/out/j.mkv", "output path")
        check(request.trims == [["start": "0:10", "end": "", "unit": "time", "method": "keyframe"], ["start": "", "end": "", "unit": "time"]],
              "trims: method only when chosen, an empty range for a clip with none")

        // 2. Reading the worker's lines.
        if case .refused(let refusal) = JoinCheckLines.parse(
            ["Some text", #"MEEDYA_JOIN_REFUSED={"reason":"MP4 cannot hold this","kind":"format","useMKV":true}"#], succeeded: false) {
            check(refusal.reason == "MP4 cannot hold this" && refusal.kind == .format && refusal.useMKV, "the refusal line is read")
            check(refusal.status == JoinRefusal.notCompared, "the status line is the fixed sentence")
        } else { check(false, "the refusal line gives a refusal") }
        // The blockers of a refusal line (D-566): read in both forms, unknown fixes dropped, an older line has none.
        let listed = #"{"reason":"2 things","kind":"format","useMKV":true,"blockers":[{"reason":"A","kind":"format","clip":2,"track":null,"fixes":["useMKV","somethingNew"]},{"reason":"B","kind":"clips","clip":1,"track":3,"fixes":["useWholeClip","leaveOutTrack"]}]}"#
        if case .refused(let refusal) = JoinCheckLines.parse(["MEEDYA_JOIN_REFUSED=" + listed], succeeded: false) {
            check(refusal.blockers.count == 2 && refusal.blockers[0].fixes == [.useMKV] && refusal.blockers[0].clip == 2 && refusal.blockers[0].track == nil, "blockers: first")
            check(refusal.blockers[1].fixes == [.useWholeClip, .leaveOutTrack] && refusal.blockers[1].track == 3, "blockers: second")
            check(refusal.box(format: "mov").items.count == 2 && refusal.box(format: "mov").items[1].buttons == [.useWholeClip(clip: 1)], "box: leaveOutTrack has no button yet")
            check(refusal.box(format: "mkv").items[0].buttons.isEmpty, "box: no Use MKV when already MKV")
        } else { check(false, "a refusal line with blockers is read") }
        if let job = JoinRefusalLine.parse("MEEDYA_JOIN_REFUSED=tok:" + listed, token: "tok") { check(job.blockers.count == 2, "job form has blockers") } else { check(false, "job form is read") }
        if case .refused(let refusal) = JoinCheckLines.parse([#"MEEDYA_JOIN_REFUSED={"reason":"x","kind":"clips","useMKV":false}"#], succeeded: false) {
            check(refusal.blockers.isEmpty && refusal.box(format: "mov").items.isEmpty, "an older line has no blockers and gives the box as before")
        } else { check(false, "an older line is read") }
        if case .refused(let refusal) = JoinCheckLines.parse([#"MEEDYA_JOIN_REFUSED={"reason":"x","kind":"strange"}"#], succeeded: false) {
            check(refusal.kind == .other && !refusal.useMKV, "an unknown kind is other and useMKV defaults to false")
        } else { check(false, "an unknown kind still refuses") }
        for kind in ["format", "space", "clips", "other"] {
            if case .refused(let refusal) = JoinCheckLines.parse([#"MEEDYA_JOIN_REFUSED={"reason":"r","kind":"\#(kind)","useMKV":false}"#], succeeded: false) {
                check(refusal.kind.rawValue == kind, "kind \(kind)")
            } else { check(false, "kind \(kind) refuses") }
        }
        if case .refused(let refusal) = JoinCheckLines.parse(["Starting", "The join failed: ValueError: bad", ""], succeeded: false) {
            check(refusal.reason == "The join failed: ValueError: bad" && refusal.kind == .other, "an older worker: its last line is the reason")
        } else { check(false, "plain lines give a refusal") }
        if case .check(let found) = JoinCheckLines.parse(["x", "MEEDYA_JOIN_CHECK=" + readyJSON], succeeded: true) { check(found.ready, "a comparison is read") } else { check(false, "a comparison line gives a check") }
        if case .refused = JoinCheckLines.parse(["MEEDYA_JOIN_CHECK=" + readyJSON], succeeded: false) { } else { check(false, "a failed worker is a refusal even with a comparison line") }
        if case .refused = JoinCheckLines.parse(["MEEDYA_JOIN_CHECK={not json"], succeeded: true) { } else { check(false, "an unreadable comparison is a refusal") }
        if case .refused = JoinCheckLines.parse([], succeeded: true) { } else { check(false, "no comparison is a refusal") }

        // 3. The check.
        // Ready.
        var answers = JoinAnswers(for: request)
        var script = Script([answer(readyJSON)])
        var outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .ready = outcome { } else { check(false, "a ready comparison is ready") }
        check(script.calls.count == 1 && script.calls[0].first == "--join-check" && script.calls[0].count == 2, "one --join-check call with the options as JSON")
        check((try? JSONSerialization.jsonObject(with: Data(script.calls[0][1].utf8))) != nil, "the options are JSON")
        // The worker failed.
        answers = JoinAnswers(for: request)
        script = Script([JoinWorkerResult(succeeded: false, lines: ["boom"])])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .refused(let refusal) = outcome { check(refusal.status == JoinRefusal.notCompared && refusal.reason == "boom", "a failed worker refuses with the fixed status") } else { check(false, "a failed worker refuses") }
        // Space comes first, even when a pairing is also waiting.
        answers = JoinAnswers(for: request)
        script = Script([answer(String(pairingJSON.dropLast()) + "," + spaceShort + "}")])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .refused(let refusal) = outcome {
            check(refusal.kind == .space && refusal.status == JoinRefusal.noSpace && refusal.shown == ["There is not enough room."], "no room: refused before the pairing question")
        } else { check(false, "no room is refused first") }
        // Pairing: asked first, the check is run again, and a second pairing is not asked again.
        answers = JoinAnswers(for: request)
        script = Script([answer(pairingJSON), answer(pairingJSON)])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .review(let asking) = outcome, case .pairing(let pairing)? = asking.pending { check(pairing.clips == ["a", "b"], "the pairing question holds the worker's table") } else { check(false, "a pairing is asked first") }
        answers.options["layout"] = [["type": "audio"]]
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .ready(let last) = outcome { check(last.pending == nil, "the last comparison has nothing pending") } else { check(false, "the pairing is not asked a second time") }
        check(script.calls.count == 2 && script.calls[1][1].contains("layout"), "the second call carries the answer")
        // Speakers: asked once, the Auro-3D findings are remembered before the question.
        answers = JoinAnswers(for: request)
        let speakersJSON = #"{"ready":true,"differences":[],"options":[],"askSpeakers":true,"matrixStereo":["a.mkv, audio track 1"],"auroDetected":[[2],[3]],"auroUnchecked":[[],[]]}"#
        script = Script([answer(speakersJSON), answer(speakersJSON)])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .review(let asking) = outcome, case .speakers(let matrix)? = asking.pending { check(matrix == ["a.mkv, audio track 1"], "the speaker question names the tracks") } else { check(false, "speakers are asked") }
        check((answers.options["auroDetected"] as? [[Int]]) == [[1, 2], [3]], "Auro-3D findings are remembered as a union per clip")
        answers.options["speakers"] = "keep"
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .ready = outcome { } else { check(false, "speakers are not asked a second time") }
        // Remembering ignores a different number of clips.
        var short = JoinAnswers(for: request)
        if case .check(let odd) = JoinCheckLines.parse(["MEEDYA_JOIN_CHECK=" + #"{"ready":true,"differences":[],"options":[],"auroDetected":[[9]]}"#], succeeded: true) {
            short.rememberAuro(odd)
            check((short.options["auroDetected"] as? [[Int]]) == [[1], []], "a worker with the wrong number of clips changes nothing")
        }
        // No room found only on the last comparison (after pairing): refused then.
        answers = JoinAnswers(for: request)
        script = Script([answer(pairingJSON), answer(String(readyJSON.dropLast()) + "," + spaceShort + "}")])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        answers.options["layout"] = []
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .refused(let refusal) = outcome { check(refusal.kind == .space, "the space is checked again on the last comparison") } else { check(false, "the last comparison checks the space") }
        // The audio differs and there is a way to make it match: review with the audio question.
        answers = JoinAnswers(for: request)
        script = Script([answer(#"{"ready":false,"differences":["Audio differs"],"options":[\#(option)]}"#)])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .review(let asking) = outcome { check(asking.pending == nil && asking.questions == [.audio], "different audio: the audio question") } else { check(false, "different audio is a review") }
        // The audio differs and nothing can fix it: refused, with the lines in the order they are shown.
        answers = JoinAnswers(for: request)
        script = Script([answer(#"{"ready":false,"differences":["Audio differs","Frame rate differs"],"options":[],"information":["Info line"],"starts":[{"clip":1,"message":"Starts at a keyframe"},{"clip":7,"message":"stray"}]}"#)])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .refused(let refusal) = outcome {
            check(refusal.kind == .clips && refusal.status == "These clips cannot be joined. See the Run Log.", "cannot be joined: kind and status")
            check(refusal.shown == ["Info line"] && refusal.startNotes.map(\.clip) == [1], "the information first, a stray clip number ignored")
            check(refusal.log == "These clips cannot be joined:\nAudio differs\nFrame rate differs", "the differences go to the Run Log")
        } else { check(false, "no way to join is refused") }
        // The same, with the worker's grouped reasons (D-512).
        answers = JoinAnswers(for: request)
        script = Script([answer(#"{"ready":false,"differences":["x"],"options":[],"refusal":{"summary":"Short summary","report":["one","two"]}}"#)])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .refused(let refusal) = outcome { check(refusal.status == "Short summary" && refusal.log == "one\ntwo", "grouped reasons") } else { check(false, "grouped refusal") }
        // Moved starts and the review's helpers.
        answers = JoinAnswers(for: request)
        script = Script([answer(#"{"ready":true,"differences":[],"options":[],"starts":[{"clip":0,"message":"moved","ask":true},{"clip":5,"message":"stray","ask":true}],"notices":["Track 2 is left out."]}"#)])
        outcome = await runJoinCheck(request, answers: &answers, runner: script.runner)
        if case .review(let asking) = outcome {
            check(asking.movedStarts.map(\.clip) == [0], "moved starts keep only clips that exist")
            check(asking.questions == [.losses, .keyframe], "notices and moved starts are questions")
            check(asking.leftOut == ["Track 2 is left out."], "left-out notices")
            check(asking.lossesToAgree(chosenAnswer: nil, chosenAnswers: []) == nil, "an older worker has no loss list")
        } else { check(false, "moved starts are a review") }

        // 4. Finishing.
        answers = JoinAnswers(for: request)
        answers.options["acceptedLosses"] = ["a", "b"]
        answers.keyframeClips = [0, 9]
        if let ready = finishJoin(request, answers: answers, notes: ["note"]) {
            check(ready.summary == "Join · 2 clips · MKV · 1 trimmed · catalog lookup · Agreed: 2 details not kept", "summary: \(ready.summary)")
            check(ready.agreed == 2 && ready.notes == ["note"] && ready.outputName == "j.mkv" && ready.sources.count == 2, "ready fields")
            let object = try? JSONSerialization.jsonObject(with: Data(ready.json.utf8)) as? [String: Any]
            let trims = object?["trims"] as? [[String: String]]
            check(trims?[0]["method"] == "keyframe" && trims?[0]["approvedKeyframe"] == "1" && trims?[1]["approvedKeyframe"] == nil, "approved keyframe starts are written into the trims")
        } else { check(false, "finishJoin gives a job") }

        // 5. The Stop handle.
        let late = Process()
        late.executableURL = URL(fileURLWithPath: "/bin/sleep"); late.arguments = ["30"]
        let stop = SeparateStop()
        stop.request()
        try? late.run()
        stop.attach(late)
        late.waitUntilExit()
        check(stop.requested && late.terminationReason == .uncaughtSignal, "a Stop pressed before the worker starts ends it at once")
        let running = Process()
        running.executableURL = URL(fileURLWithPath: "/bin/sleep"); running.arguments = ["30"]
        let again = SeparateStop()
        try? running.run()
        again.attach(running)
        again.request()
        running.waitUntilExit()
        check(running.terminationReason == .uncaughtSignal, "a Stop pressed while it runs ends it")

        if failures > 0 { print("\(failures) check(s) failed"); exit(1) }
        // b110 A1: the refusal line a join JOB sends carries the run token; a line without it, or with another token, is a file's own text.
        let runLine = #"MEEDYA_JOIN_REFUSED=T0K:{"reason":"UB2_t103.mkv, track 2 has a gap. Choose MKV output.","kind":"format","useMKV":true}"#
        let parsedRun = JoinRefusalLine.parse(runLine, token: "T0K")
        check(parsedRun?.useMKV == true && parsedRun?.kind == .format && parsedRun?.reason.hasPrefix("UB2_t103.mkv") == true, "a job's refusal line is read")
        check(JoinRefusalLine.parse(runLine, token: "OTHER") == nil, "another run's token is not the worker's")
        check(JoinRefusalLine.parse(runLine, token: "") == nil, "an empty token never matches")
        check(JoinRefusalLine.parse(#"MEEDYA_JOIN_REFUSED={"reason":"x"}"#, token: "T0K") == nil, "the check's own tokenless line is not a job line")
        check(JoinRefusalLine.parse("MEEDYA_JOIN_REFUSED=T0K:not json", token: "T0K") == nil, "an unreadable line is ignored")
        print("DONE")
    }
}
