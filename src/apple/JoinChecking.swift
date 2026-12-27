// The join check in three parts: the request, the check itself, and finishing the job (build 102, step J2, decision D-522).
// Copyright © 2026 MWBM Partners. All rights reserved.

// What used to be one 360-line function (`checkJoin`) is now:
//   1. `JoinRequest`   everything the check needs, copied when the person presses Join, so later edits to the list cannot change it.
//   2. `runJoinCheck`  asks the worker how the clips differ, and says: refused, review (questions to ask) or ready.
//   3. `finishJoin`    turns the request and the answers into the frozen job.
// The windows that ask the questions stay in the app; this file has no windows, so its rules can be tested without one.
import Foundation // URL, UUID, Process, JSONSerialization

/// A Start and an End typed or chosen for one section: one clip of the Joining list, or one file of the Remux list.
struct ClipRange: Equatable {
    // Start text; empty means from the beginning.
    var start = ""
    // End text; empty means to the end.
    var end = ""
    /// How this section is asked to start: "" for what Settings say, or "lead-in", "recompress" or "keyframe".
    var method = ""
}


/// The worker's comparison of the Joining clips.
struct JoinCheck: Decodable {
    /// One way the worker offers to reconcile clips whose audio differs.
    struct Option: Decodable {
        // Index of the clip used as the reference.
        let reference: Int
        // Radio button title.
        let title: String
        // One-line summary.
        let summary: String
        // Label for the action button when this option is selected.
        let button: String
        // Longer explanation.
        let detail: String
        // True for the option the worker recommends.
        let recommended: Bool
        /// The details this choice cannot keep, which the person agrees to (or not) before it is used (D-113, D-486). Absent from an
        /// older worker, which put them all in the join's own list.
        let losses: Lenient<[LossItem]>?
        /// The drifts above the person's limit this answer would leave, each with its figure (D-497). Absent from an older worker, and when none.
        let drift: Lenient<[JoinSoundDrift.Item]>?
    }

    /// One differing output track and the answers offered for it (D-487, D-494). Absent from an older worker.
    struct TrackChoice: Decodable {
        // The joined file's track number, counted from 1 (the key of `convertAudioTracks`).
        let output: Int
        // The track's name for the box, for example "Audio track 2 · English · 5.1".
        let label: String
        // The answers for this track, in the worker's order; each carries the number that goes into the job.
        let options: [Option]
        // The reasons other answers are not offered, each starting "Not offered: ".
        let notOffered: [String]?
    }

    /// The suggested track pairing, sent when clips do not hold one obvious partner for every track.
    struct Pairing: Decodable {
        struct Choice: Decodable {
            let index: Int
            let label: String
        }
        struct Cell: Decodable {
            let selected: Int
            let choices: [Choice]
        }
        struct Row: Decodable {
            let type: String
            let label: String
            let template: [Int]
            let cells: [Cell]
            // Facts for the review window's cards (b110, W4). A worker without them sends none and the window works them out.
            /// This track's place in the joined file, counting the video as track 1, and how many tracks the file has.
            let outputNumber: Int?
            let outputCount: Int?
            /// The track number (from 1) in the clip the row is modelled on.
            let sourceTrack: Int?
            /// The language in full ("Hebrew").
            let languageName: String?
            let isDefault: Bool?
            let isForced: Bool?
            /// The track's own title.
            let title: String?
            /// How many subtitles the file's own statistics say the track holds.
            let subtitleCount: Int?
            /// The worker's own sentence for a row that needs a look; the window words its own from the answers now chosen, so it moves with them.
            let check: String?
        }

        // Clip names across the top of the pairing table.
        let clips: [String]
        // One row per track type and label.
        let rows: [Row]
    }

    // True when the clips can be joined without asking anything.
    let ready: Bool
    // Plain-English list of what differs.
    let differences: [String]
    // Choices to offer when clips differ.
    let options: [Option]
    // Suggested track pairing, when needed.
    let pairing: Pairing?
    // Whether the app must ask what to do about speaker layouts.
    let askSpeakers: Bool?
    /// One entry for each output track whose sound differs; two or more make the box ask once for each track (D-487). Absent from an older worker.
    let tracks: Lenient<[TrackChoice]>?
    /// The stereo tracks that hold folded-in surround and would get more speakers (clip, track and kind), for the speaker question (D-488).
    let matrixStereo: [String]?
    /// The plain words for a join that cannot be made, grouped so each reason is said once: a short `summary` for the status line and the
    /// `report` lines for the Run Log (D-512). Absent from an older worker, which gets the earlier flat list.
    struct Refusal: Decodable {
        let summary: String
        let report: [String]
    }
    let refusal: Lenient<Refusal>?
    /// What one clip's chosen start will do. The join reads the whole video and has the last word.
    struct Start: Decodable {
        let clip: Int
        let frame: Int?
        let method: String?
        let frames: Int?
        let extraBytes: Int64?
        let message: String
        /// An exact start was expected and cannot be made, so the app asks before joining from the keyframe (D-144).
        let ask: Bool?
    }

    /// The free space the join needs where it will be saved, and the sentence that says so (D-142). Sizes in bytes.
    struct Space: Decodable {
        let needed: Int64
        let free: Int64
        let finished: Int64
        let enough: Bool
        let message: String
    }

    // Free-space check, absent from an older worker.
    let space: Space?
    // Plain-English notices.
    let notices: [String]?
    /// Every detail the joined file would not keep, as items (D-113). Absent from an older worker, which sends only
    /// `notices`.
    let losses: Lenient<[LossItem]>?
    /// Drifts above the person's limit of a join that needs no conversion, with the choice and limit used (D-497). Absent unless there are some.
    let drift: Lenient<JoinSoundDrift.Offer>?
    /// The other join formats that keep every detail of these clips. Absent from an older worker: nothing is said.
    let keepsAll: [String]?
    // Extra information lines.
    let information: [String]?
    // Per-clip start plans.
    let starts: [Start]?
    /// For each clip, the tracks the comparison detected as Auro-3D and those it could not check.
    let auroDetected: [[Int]]?
    let auroUnchecked: [[Int]]?
}


// MARK: 1. The request

/// A join as it was when the person pressed Join (a value, so a later change to the list, the ranges or the settings cannot touch it).
struct JoinRequest {
    // The clips, in order.
    let clips: [JoinClip]
    // Start and End typed for each clip, and the unit they were typed in.
    let ranges: [UUID: ClipRange]
    let unit: String
    // The Auro-3D tracks the person ticked, for each clip.
    let auro: [UUID: [Int: String]]
    // Output format ("mkv", "mp4", ...), the chosen folder (nil: beside the first clip) and the typed name.
    let format: String
    let folder: URL?
    let typedName: String?
    // Where the joined file goes: the planned folder and the collision-free name.
    let outputFolder: URL
    let outputName: String
    // True for a check made beside a running queue: its own process, nothing shared with the running job.
    let beside: Bool
    // The Auro "protect tracks that cannot be checked" setting as it was when Join was pressed (D-315, #506).
    let protectsUnchecked: Bool
    // The options handed to the worker (sources, destination, trims, settings and the Auro-3D findings), before any answer.
    let options: [String: Any]

    /// The clips' files, in order.
    var sources: [URL] { clips.map(\.url) }
    /// The full path of the joined file.
    var output: URL { outputFolder.appendingPathComponent(outputName) }

    /// One trim dictionary (start, end, unit and, when chosen, method) for each clip, in the clips' order. A clip with no stored
    /// range gets an empty one, meaning "use the whole clip".
    static func trims(clips: [JoinClip], ranges: [UUID: ClipRange], unit: String) -> [[String: String]] {
        clips.map { clip in
            let range = ranges[clip.id] ?? ClipRange()
            var trim = ["start": range.start, "end": range.end, "unit": unit]
            // Only send a method when the person chose one; otherwise the worker decides.
            if !range.method.isEmpty { trim["method"] = range.method }
            return trim
        }
    }

    /// The trims of this request.
    var trims: [[String: String]] { Self.trims(clips: clips, ranges: ranges, unit: unit) }

    /// JSON text for the worker's command line; nil when the dictionary holds a value JSON cannot hold.
    static func jsonText(_ object: [String: Any]) -> String? {
        guard let data = try? JSONSerialization.data(withJSONObject: object) else { return nil }
        return String(data: data, encoding: .utf8)
    }
}

/// The answers given so far, and what the check has already asked. It starts as a copy of the request's options and collects the
/// worker's findings and the person's answers; `finishJoin` turns it into the job.
struct JoinAnswers {
    /// The options as they stand: the request's, plus Auro-3D findings and every answer given.
    var options: [String: Any]
    /// The clips (counted from 0) whose start the person agreed to move to a keyframe.
    var keyframeClips: [Int] = []
    /// How many times the worker has been asked.
    var compares = 0
    /// Whether the track pairing and the speaker question have been put to the person (each is asked once).
    var pairingAsked = false
    var speakersAsked = false

    /// Starts from the request's options.
    init(for request: JoinRequest) { options = request.options }

    /// Adds what a comparison found to what later comparisons and the join are given, so that none of them treats a track as less
    /// protected: per clip, the union of the tracks found Auro-3D and of those that could not be checked. A worker that sent nothing,
    /// or a different number of clips, changes nothing rather than risk crossing clips.
    mutating func rememberAuro(_ check: JoinCheck) {
        for (key, found) in [("auroDetected", check.auroDetected), ("auroUnchecked", check.auroUnchecked)] {
            guard let found, let shown = options[key] as? [[Int]], shown.count == found.count else { continue }
            options[key] = zip(shown, found).map { Set($0).union($1).sorted() }
        }
    }
}

// MARK: Running the worker

/// What one run of the worker gave back.
struct JoinWorkerResult {
    // True when the worker exited with status 0.
    let succeeded: Bool
    // Its lines, in order (result lines start with "MEEDYA_").
    let lines: [String]
}

/// The way the check reaches the worker: the arguments and a name for the log go in, the lines come out. The app supplies one that
/// runs the worker in its own process; tests supply canned lines.
typealias JoinWorkerRunner = @MainActor (_ arguments: [String], _ name: String) async -> JoinWorkerResult

/// A Stop button's hold on a check that runs in its own process. `request()` marks the check as stopped and ends the process if it
/// is already running; a process attached afterwards is ended at once, so a Stop pressed before the worker starts is never lost.
final class SeparateStop: @unchecked Sendable {
    // Guards the two fields below: Stop is pressed on the main thread while the worker is attached or let go on another.
    private let lock = NSLock()
    // The worker, once started.
    private var process: Process?
    // True once Stop was pressed.
    private var wasRequested = false

    /// True once Stop was pressed.
    var requested: Bool { lock.lock(); defer { lock.unlock() }; return wasRequested }

    /// Presses Stop: ends the worker if it is running.
    func request() {
        lock.lock()
        wasRequested = true
        let running = process
        lock.unlock()
        if let running, running.isRunning { running.terminate() }
    }

    /// Hands over the started worker; ends it at once if Stop was already pressed.
    func attach(_ worker: Process) {
        lock.lock()
        process = worker
        let stopNow = wasRequested
        lock.unlock()
        if stopNow, worker.isRunning { worker.terminate() }
    }

    /// Lets go of the worker once it has ended.
    func detach() { lock.lock(); process = nil; lock.unlock() }
}

// MARK: The worker's lines

/// Why a join cannot go ahead, and what to say about it.
struct JoinRefusal: Equatable {
    /// What kind of trouble it is: the format cannot keep something, the drive is too full, the clips differ, or anything else.
    enum Kind: String, Equatable { case format, space, clips, other }

    // The reason in plain words.
    let reason: String
    let kind: Kind
    /// True when saving as MKV would make the join possible (said by the worker's refusal line).
    let useMKV: Bool
    /// Lines to show in the join information area and the Run Log first (the worker's information, the space sentence).
    var shown: [String] = []
    /// Notes about a clip's start (clip number counted from 0, and the sentence), shown against the clip and in the Run Log.
    var startNotes: [(clip: Int, message: String)] = []
    /// Text for the Run Log after those lines (empty when the worker's own lines already said it).
    var log = ""
    /// The status line the person sees.
    var status: String

    static func == (lhs: JoinRefusal, rhs: JoinRefusal) -> Bool {
        lhs.reason == rhs.reason && lhs.kind == rhs.kind && lhs.useMKV == rhs.useMKV && lhs.shown == rhs.shown
            && lhs.log == rhs.log && lhs.status == rhs.status && lhs.startNotes.map { "\($0.clip):\($0.message)" } == rhs.startNotes.map { "\($0.clip):\($0.message)" }
    }

    /// The sentence used when the comparison itself could not be made.
    static let notCompared = "The clips could not be compared. See the Run Log."
    /// The sentence used when the drive is too full.
    static let noSpace = "Not enough free space to join. Nothing was written."
}

/// Reading the worker's lines.
enum JoinCheckLines {
    /// The marks the worker puts before its result lines.
    static let checkMark = "MEEDYA_JOIN_CHECK="
    static let refusedMark = "MEEDYA_JOIN_REFUSED="

    /// What the lines said.
    enum Parsed {
        // The comparison.
        case check(JoinCheck)
        // The check could not be made, and why.
        case refused(JoinRefusal)
    }

    /// Reads the worker's lines. A worker that did not succeed, or sent no readable comparison, gives a refusal: the one on its
    /// MEEDYA_JOIN_REFUSED line ({"reason","kind","useMKV"}) when there is one, else the last ordinary line it printed (an older
    /// worker says only that) and kind "other". The last comparison line wins, as in a normal run.
    static func parse(_ lines: [String], succeeded: Bool) -> Parsed {
        if succeeded,
           let line = lines.last(where: { $0.hasPrefix(checkMark) }),
           let check = try? JSONDecoder().decode(JoinCheck.self, from: Data(line.dropFirst(checkMark.count).utf8)) {
            return .check(check)
        }
        if let line = lines.last(where: { $0.hasPrefix(refusedMark) }),
           let found = try? JSONDecoder().decode(RefusedLine.self, from: Data(line.dropFirst(refusedMark.count).utf8)) {
            return .refused(JoinRefusal(reason: found.reason, kind: JoinRefusal.Kind(found.kind), useMKV: found.useMKV ?? false,
                                        status: JoinRefusal.notCompared))
        }
        let last = lines.last(where: { !$0.hasPrefix("MEEDYA_") && !$0.trimmingCharacters(in: .whitespaces).isEmpty })
        return .refused(JoinRefusal(reason: last ?? "The clips could not be compared.", kind: .other, useMKV: false,
                                    status: JoinRefusal.notCompared))
    }

    /// The JSON on a MEEDYA_JOIN_REFUSED line.
    private struct RefusedLine: Decodable {
        let reason: String
        let kind: String?
        let useMKV: Bool?
    }
}

/// The refusal line a join JOB sends when it fails (b110, W3 and A1): `MEEDYA_JOIN_REFUSED=<run token>:<json>`. The token is what stops
/// a file's own text posing as the worker's line, as for the drift line. (The check's own line has no token and is read by `JoinCheckLines`.)
enum JoinRefusalLine {
    /// Reads one output line of a running job.
    /// - Parameters:
    ///   - line: one line of the worker's output.
    ///   - token: this run's token.
    /// - Returns: the refusal, or nil when the line is not the worker's own or cannot be read.
    static func parse(_ line: String, token: String) -> JoinRefusal? {
        let prefix = JoinCheckLines.refusedMark + token + ":"
        guard !token.isEmpty, line.hasPrefix(prefix) else { return nil }
        struct Found: Decodable { let reason: String; let kind: String?; let useMKV: Bool? }
        guard let found = try? JSONDecoder().decode(Found.self, from: Data(line.dropFirst(prefix.count).utf8)) else { return nil }
        return JoinRefusal(reason: found.reason, kind: JoinRefusal.Kind(found.kind), useMKV: found.useMKV ?? false, status: found.reason)
    }
}

extension JoinRefusal.Kind {
    /// The kind named on a refusal line; anything unknown, or missing, is `other`.
    init(_ name: String?) { self = JoinRefusal.Kind(rawValue: name ?? "") ?? .other }
}

// MARK: 2. The check

/// A question the person must answer, after which the worker is asked again.
enum JoinQuestion {
    // Which track of each clip makes up each output track.
    case pairing(JoinCheck.Pairing)
    // How to share one track between different speaker layouts (the stereo tracks that hold folded-in surround are named).
    case speakers(matrix: [String])
}

/// The questions that follow the last comparison, in the order they are asked. Which of them is really put depends on the answers
/// before it (the details lost depend on the audio answer chosen), so these say what MAY be asked.
enum JoinFinalQuestion: Equatable {
    case audio, losses, drift, keyframe
}

/// What the worker found, with the rules that read it.
struct JoinReview {
    /// The worker's comparison.
    let check: JoinCheck
    /// The question to put first, after which the worker is asked again; nil when the comparison is the last one.
    let pending: JoinQuestion?
    /// How many clips there are (an index outside them is ignored, never trusted).
    let clipCount: Int

    /// One menu for each differing sound track when two or more differ (D-487); empty for a single differing track or an older worker.
    var menus: [JoinCheck.TrackChoice] {
        JoinAudioChoice.usesPerTrack(trackCount: check.tracks?.value?.count ?? 0) ? (check.tracks?.value ?? []) : []
    }

    /// The notices that say a track is left out, which are said in the loss list's dialog.
    var leftOut: [String] { (check.notices ?? []).filter { $0.hasSuffix(" is left out.") } }

    /// The starts that were moved to a keyframe and need the person's approval.
    var movedStarts: [JoinCheck.Start] { (check.starts ?? []).filter { $0.ask == true && $0.clip >= 0 && $0.clip < clipCount } }

    /// The information lines the join shows: the worker's, then the space sentence.
    var shown: [String] { (check.information ?? []) + [check.space?.message].compactMap { $0 } }

    /// The notes about clip starts that have a sentence and a clip that exists.
    var startNotes: [(clip: Int, message: String)] {
        (check.starts ?? []).filter { $0.clip >= 0 && $0.clip < clipCount && !$0.message.isEmpty }.map { ($0.clip, $0.message) }
    }

    /// The questions that may follow, in order. Empty when nothing needs asking (the join is ready as it stands).
    var questions: [JoinFinalQuestion] {
        var asked: [JoinFinalQuestion] = []
        if !check.ready { asked.append(.audio) }
        let optionLosses = check.options.contains { !($0.losses?.value ?? []).isEmpty }
            || menus.contains { $0.options.contains { !($0.losses?.value ?? []).isEmpty } }
        if !(check.losses?.value ?? []).isEmpty || !leftOut.isEmpty || optionLosses || (check.losses?.value == nil && !(check.notices ?? []).isEmpty) {
            asked.append(.losses)
        }
        let optionDrift = check.options.contains { !($0.drift?.value ?? []).isEmpty }
            || menus.contains { $0.options.contains { !($0.drift?.value ?? []).isEmpty } }
        if !(check.drift?.value?.items ?? []).isEmpty || optionDrift { asked.append(.drift) }
        if !movedStarts.isEmpty { asked.append(.keyframe) }
        return asked
    }

    /// Why the join cannot be made even by converting the sound (a track with no answer at all), or nil. The lines it carries are
    /// shown in this order: the information, the start notes, then the grouped reasons (D-512) or the flat list of differences.
    var cannotBeJoined: JoinRefusal? {
        guard !check.ready, menus.isEmpty ? check.options.isEmpty : menus.contains(where: { $0.options.isEmpty }) else { return nil }
        if let refusal = check.refusal?.value {
            return JoinRefusal(reason: refusal.summary, kind: .clips, useMKV: false, shown: shown, startNotes: startNotes,
                               log: refusal.report.joined(separator: "\n"), status: refusal.summary)
        }
        let lines = check.differences + menus.flatMap { track in
            JoinAudioChoice.notOffered(from: track.notOffered ?? []).map { "\(track.label): \($0)" } }
        return JoinRefusal(reason: "These clips cannot be joined.", kind: .clips, useMKV: false, shown: shown, startNotes: startNotes,
                           log: "These clips cannot be joined:\n" + lines.joined(separator: "\n"),
                           status: "These clips cannot be joined. See the Run Log.")
    }

    /// The details the joined file would not keep and the person must agree to: the join's own plus those of the answer chosen
    /// (D-113, D-486). `chosenAnswer` is the answer of a single differing track, `chosenAnswers` the places of the answers of
    /// several (see `JoinAudioChoice.lossesToAgree`). Nil from an older worker, which sends only notices.
    func lossesToAgree(chosenAnswer: Int?, chosenAnswers: Set<Int>) -> [LossItem]? {
        guard let everything = check.losses?.value else { return nil }
        let offered = check.options.map { $0.losses?.value ?? [] } + menus.flatMap { $0.options.map { $0.losses?.value ?? [] } }
        return menus.isEmpty
            ? JoinAudioChoice.lossesToAgree(all: everything, answers: offered, chosen: chosenAnswer)
            : JoinAudioChoice.lossesToAgree(all: everything, answers: offered, chosen: chosenAnswers)
    }

    /// The sound drifts above the person's limit that the join as chosen would leave (D-497): from the join as it stands when
    /// nothing is converted, else from the answer chosen. With two or more differing tracks each answer's figures assume the OTHER
    /// tracks take their recommended answers, so they are the figures of the join only when every track is on its recommended
    /// answer; for any other combination nothing is returned (a figure for a different join would be wrong).
    func driftOffered(chosenAnswer: Int?, chosenReferences: [(track: Int, answer: Int)]) -> [JoinSoundDrift.Item] {
        if check.ready { return check.drift?.value?.items ?? [] }
        if menus.isEmpty {
            return chosenAnswer.flatMap { check.options.indices.contains($0) ? check.options[$0].drift?.value : nil } ?? []
        }
        guard let first = menus.first, let pickedFirst = chosenReferences.first(where: { $0.track == first.output }),
              menus.allSatisfy({ menu in menu.options.first { $0.recommended }?.reference == chosenReferences.first { $0.track == menu.output }?.answer }),
              let option = first.options.first(where: { $0.reference == pickedFirst.answer }) else { return [] }
        return option.drift?.value ?? []
    }
}

/// What the check found.
enum JoinCheckOutcome {
    /// The join cannot be made (or the check could not be made), and why.
    case refused(JoinRefusal)
    /// There are questions to ask: `pending` first, after which the check is run again, then the rest in `questions`.
    case review(JoinReview)
    /// Nothing to ask: the join goes ahead as it stands.
    case ready(JoinReview)
}

/// Asks the worker how the clips differ and says what to do next. One call is one comparison (the only place that starts
/// `--join-check`; nothing is written). The first call returns `review` with a `pending` question when the clips need pairing
/// or a speaker choice; the caller asks it, stores the answer in `answers.options` ("layout" or "speakers") and calls again.
/// Order, as it always was: the free-space result of the first comparison comes before any question (asking would be pointless if
/// there is no room); the Auro-3D findings are remembered before the speaker question and after the last comparison; the space is
/// checked again on the last comparison, because pairing or converting only needs more room.
/// - Parameters: the frozen request, the answers so far (updated), and the way to reach the worker.
func runJoinCheck(_ request: JoinRequest, answers: inout JoinAnswers, runner: JoinWorkerRunner) async -> JoinCheckOutcome {
    // Options that JSON cannot hold: nothing can be asked.
    guard let json = JoinRequest.jsonText(answers.options) else {
        return .refused(JoinRefusal(reason: "The join options could not be written.", kind: .other, useMKV: false,
                                    status: JoinRefusal.notCompared))
    }
    // `--join-check` is the dry run: nothing is written and the result arrives as a MEEDYA_JOIN_CHECK line.
    let result = await runner(["--join-check", json], request.outputName)
    answers.compares += 1
    let check: JoinCheck
    switch JoinCheckLines.parse(result.lines, succeeded: result.succeeded) {
    case .check(let found): check = found
    case .refused(let refusal): return .refused(refusal)
    }
    let first = answers.compares == 1
    let count = request.clips.count
    // A drive too full is said before any question, on the first comparison.
    if first, let space = check.space, !space.enough { return .refused(spaceRefusal(space)) }
    // The clips hold different track sets: the person pairs them, then the worker is asked again.
    if first, let pairing = check.pairing {
        answers.pairingAsked = true
        return .review(JoinReview(check: check, pending: .pairing(pairing), clipCount: count))
    }
    // Clips with different speaker layouts: ask once (keep speakers or up/downmix), after remembering the Auro-3D findings.
    if check.askSpeakers == true, !answers.speakersAsked {
        answers.rememberAuro(check)
        answers.speakersAsked = true
        return .review(JoinReview(check: check, pending: .speakers(matrix: check.matrixStereo ?? []), clipCount: count))
    }
    // The last comparison. Remember the Auro-3D findings, then check the space again now that every choice is known.
    answers.rememberAuro(check)
    return settled(JoinReview(check: check, pending: nil, clipCount: count))
}

/// The end of a comparison: a drive that is too full or a join that cannot be made is a refusal; otherwise the review, or `ready` when
/// nothing needs asking. Used for the last comparison, and by the review window for a comparison that still carries the (unasked)
/// speaker question, whose findings are complete (the worker assumed "keep").
/// - Parameter review: what the worker found.
/// - Returns: the outcome, with `pending` cleared.
func settled(_ found: JoinReview) -> JoinCheckOutcome {
    if let space = found.check.space, !space.enough { return .refused(spaceRefusal(space)) }
    let review = JoinReview(check: found.check, pending: nil, clipCount: found.clipCount)
    if let refusal = review.cannotBeJoined { return .refused(refusal) }
    return review.questions.isEmpty ? .ready(review) : .review(review)
}

/// The refusal for a drive that is too full: the worker's sentence goes in the join information and the Run Log.
private func spaceRefusal(_ space: JoinCheck.Space) -> JoinRefusal {
    JoinRefusal(reason: space.message, kind: .space, useMKV: false, shown: [space.message], status: JoinRefusal.noSpace)
}

// MARK: 3. Finishing

/// Everything a checked join is made into: the job's arguments and the pieces of the set-up it keeps.
struct JoinReady {
    // The worker's `--join` options as JSON text.
    let json: String
    // The one-line summary for the queue row.
    let summary: String
    // How many details the person agreed the join may leave out.
    let agreed: Int
    // The files, the planned folder and the name.
    let sources: [URL]
    let outputFolder: URL
    let outputName: String
    // The set-up as it was checked.
    let clips: [JoinClip]
    let ranges: [UUID: ClipRange]
    let unit: String
    let auro: [UUID: [Int: String]]
    let format: String
    let folder: URL?
    let typedName: String?
    // What the check said, said again when the join runs.
    let notes: [String]
    let protectsUnchecked: Bool
}

/// Turns the request and the answers into the frozen job. Starts the person agreed to move to a keyframe are written into the
/// trims (the keyframe way, marked approved, so the worker neither asks nor changes its mind). Returns nil when the options cannot
/// be written as JSON. `notes` are the lines the check showed, kept so the join can say them again.
func finishJoin(_ request: JoinRequest, answers: JoinAnswers, notes: [String]) -> JoinReady? {
    var options = answers.options
    if !answers.keyframeClips.isEmpty {
        var chosen = options["trims"] as? [[String: String]] ?? []
        for clip in answers.keyframeClips where chosen.indices.contains(clip) {
            chosen[clip]["method"] = "keyframe"
            chosen[clip]["approvedKeyframe"] = "1"
        }
        options["trims"] = chosen
    }
    guard let json = JoinRequest.jsonText(options) else { return nil }
    let agreed = (options["acceptedLosses"] as? [String])?.count ?? 0
    let cut = request.trims.filter { !($0["start"] ?? "").isEmpty || !($0["end"] ?? "").isEmpty }.count
    let count = request.clips.count
    let summary = ["Join", count == 1 ? "1 clip" : "\(count) clips", request.format.uppercased(),
                   cut == 0 ? nil : "\(cut) trimmed",
                   options["lookup"] as? Bool == true ? "catalog lookup" : nil,
                   agreed == 0 ? nil : LossNotice.agreedLine(agreed)].compactMap { $0 }.joined(separator: " · ")
    return JoinReady(json: json, summary: summary, agreed: agreed, sources: request.sources, outputFolder: request.outputFolder,
                     outputName: request.outputName, clips: request.clips, ranges: request.ranges, unit: request.unit,
                     auro: request.auro, format: request.format, folder: request.folder, typedName: request.typedName,
                     notes: notes, protectsUnchecked: request.protectsUnchecked)
}
