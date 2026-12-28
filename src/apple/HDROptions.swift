// Which HDR options a file shows, and what they are called (D-549, D-552).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pure rules, no window and no settings. An option that cannot apply to a kind of file is HIDDEN, not greyed; greying is kept for an
// option that fits the file but cannot run (a missing tool, a scan that did not finish), with the worker's reason. Tested by
// tests/option_rules_check.swift (the file-kind table) and tests/test_hdr_options.py.
import Foundation

/// The kind of Dolby Vision removal a file offers, which names the picture that stays.
enum HDRBase: Equatable {
    /// An HDR10 (PQ) picture stays.
    case hdr10
    /// An HLG picture stays (Dolby Vision 8.4).
    case hlg
    /// A plain SDR picture stays (Dolby Vision 8.2).
    case sdr

    /// The words in the removal label: "Keep HDR10 Base" and so on.
    var keepWords: String {
        switch self {
        case .hdr10: return "Keep HDR10 Base" // the usual case
        case .hlg: return "Keep HLG Base" // Dolby Vision 8.4
        case .sdr: return "Keep SDR Base" // Dolby Vision 8.2
        }
    }
}

/// Which HDR options to show for one video track, or the union for several, and the one-line answer when there are none.
struct HDRShown: Equatable {
    /// Which kind "Add Dolby Vision" would use: "hdr10plus", "hdr10" or "hlg"; several kinds across files make `addMixed` true.
    var addKinds: Set<String> = []
    /// Remove Dolby Vision is offered, naming the picture kept.
    var removeBases: Set<HDRBase> = []
    /// Change Dolby Vision 7 to 8.1 is offered.
    var change7 = false
    /// Add HDR10+ (measured) is offered.
    var addHDR10Plus = false
    /// Remove HDR10+ is offered.
    var removeHDR10Plus = false
    /// Every track is plain SDR (or has no HDR): the one line "This video is not HDR." is shown.
    var notHDR = false
    /// The one line shown for two-view (3D) video, which has no HDR switches at all (D-552). Nil when no track is two-view.
    var twoViewLine: String?
    /// Why a track is kept as it is (Dolby Vision 5, 9, 10, 20, HDR in AV1 or VP9): shown as "Kept as it is" lines when no option is.
    var keptReasons: [String] = []

    /// The line for two-view video, for Dolby Vision profile 20 (with its Dolby Vision part) or for any other two-view video.
    static func twoViewText(dolbyVision20: Bool) -> String {
        dolbyVision20
            ? "Dolby Vision 20 (3D, two views). Both eyes and the Dolby Vision data are kept as they are in MP4 and MOV. HDR changes are not available for 3D video."
            : "Two views (3D). Both eyes are kept as they are in MP4 and MOV. HDR changes are not available for 3D video."
    }

    /// True when at least one option is shown.
    var hasOptions: Bool { !addKinds.isEmpty || !removeBases.isEmpty || change7 || addHDR10Plus || removeHDR10Plus }

    /// The reason a track is left as it is, for the line "Kept as it is." (Dolby Vision 5, 9, 10, 20, HDR in AV1 or VP9). The
    /// worker's own words, when it gave some, follow.
    static func keptReason(profile: Int?, codec: String?, worker: String?) -> String {
        let extra = worker.map { " " + $0 } ?? "" // the worker's sentence, if any
        if let profile, ![7, 8].contains(profile) { return "Dolby Vision profile \(profile) cannot be changed here." + extra } // 5, 9, 10, 20 and any other
        if let codec, !codec.isEmpty, codec != "hevc" { return "Only HEVC video can be changed; this is \(codec.uppercased())." + extra } // AV1, VP9, H.264
        return "The app cannot change this video." + extra // another blocker the worker named
    }

    /// What one video track shows. `formats` and `codec` come from the worker; an older worker that sends neither is read from
    /// its eligibility (a track that can add Dolby Vision is HDR10, HDR10+ or HLG).
    static func of(_ track: HDRFacts) -> HDRShown {
        var shown = HDRShown()
        let kinds = Set(track.formats ?? []) // what the picture carries
        let hasDV = kinds.contains("dolby-vision") || track.dolbyVision != nil // a Dolby Vision record is present
        let hasPlus = kinds.contains("hdr10plus") || track.eligible.contains("strip-hdr10plus") // HDR10+ present
        let isHDR = hasDV || hasPlus || !kinds.isDisjoint(with: ["hdr10", "pq", "hlg"]) || track.addAction != nil
        // Not HDR at all: one line.
        guard isHDR else { shown.notHDR = true; return shown }
        // Two views (3D, including Dolby Vision 20): no HDR switch at all, one line instead.
        if track.twoView == true {
            shown.twoViewLine = twoViewText(dolbyVision20: track.dolbyVision?.profile == 20)
            return shown
        }
        // Only HEVC can be changed: HDR in AV1, VP9 and the like is kept as it is.
        if let codec = track.codec, !codec.isEmpty, codec != "hevc" {
            shown.keptReasons = [keptReason(profile: nil, codec: codec, worker: nil)]
            return shown
        }
        if hasDV {
            let profile = track.dolbyVision?.profile
            let compat = track.dolbyVision?.compatibility
            switch profile {
            case 7?: // a disc profile: change to 8.1, or remove
                shown.change7 = true
                shown.removeBases = [.hdr10]
                shown.removeHDR10Plus = hasPlus
            case 8?:
                switch compat {
                case 4?: shown.removeBases = [.hlg] // 8.4: no HDR10+ on an HLG picture
                case 2?: shown.removeBases = [.sdr] // 8.2: no HDR10+ on an SDR picture
                default: // 8.1 and an unknown base: HDR10 stays; HDR10+ can be added or removed
                    shown.removeBases = [.hdr10]
                    shown.addHDR10Plus = !hasPlus
                    shown.removeHDR10Plus = hasPlus
                }
            default: // 5, 9, 10, 20 and anything else: left alone
                shown.keptReasons = [keptReason(profile: profile, codec: nil, worker: track.reasons["strip-dv"])]
            }
            return shown
        }
        // No Dolby Vision: the picture's own kind decides.
        if hasPlus {
            shown.addKinds = ["hdr10plus"]
            shown.removeHDR10Plus = true
        } else if kinds.contains("hlg") || track.addAction == "dv84-from-hlg" {
            shown.addKinds = ["hlg"]
        } else {
            shown.addKinds = ["hdr10"] // HDR10, and PQ with no mastering data (the add is then greyed with the worker's reason)
            shown.addHDR10Plus = true
        }
        return shown
    }

    /// What several tracks show together: the union of their options. Adds (Dolby Vision and HDR10+) look at the main video only
    /// unless `everyTrack` is true (D-362); removals look at every track. A line is shown only when no track offers an option.
    static func of(_ tracks: [HDRFacts], everyTrack: Bool) -> HDRShown {
        var all = HDRShown()
        var plain = 0 // tracks that are not HDR
        for (index, track) in tracks.enumerated() {
            let one = of(track)
            let reachedByAdds = everyTrack || index == 0 // the adds reach this track
            if reachedByAdds {
                all.addKinds.formUnion(one.addKinds)
                all.addHDR10Plus = all.addHDR10Plus || one.addHDR10Plus
            }
            all.removeBases.formUnion(one.removeBases)
            all.change7 = all.change7 || one.change7
            all.removeHDR10Plus = all.removeHDR10Plus || one.removeHDR10Plus
            if one.notHDR { plain += 1 }
            if all.twoViewLine == nil || one.twoViewLine?.hasPrefix("Dolby Vision 20") == true { all.twoViewLine = one.twoViewLine ?? all.twoViewLine }
            for reason in one.keptReasons where !all.keptReasons.contains(reason) { all.keptReasons.append(reason) }
        }
        all.notHDR = !tracks.isEmpty && plain == tracks.count // every track is plain
        if all.hasOptions { all.keptReasons = [] } // the lines are for when nothing else is shown
        return all
    }

    /// The label of the one Add Dolby Vision switch: the kind when the files agree, a combined wording when they differ.
    var addLabel: String {
        if addKinds == ["hdr10plus"] { return "Add Dolby Vision 8.1 (from HDR10+)" }
        if addKinds == ["hdr10"] { return "Add Dolby Vision 8.1 (from HDR10)" }
        if addKinds == ["hlg"] { return "Add Dolby Vision 8.4 (from HLG)" }
        return "Add Dolby Vision (8.1 or 8.4, to suit each file)" // files of different kinds
    }

    /// The label of Remove Dolby Vision: names the picture that stays, with the existing "Keep HDR10+" wording kept when every
    /// track that can lose Dolby Vision keeps HDR10+ (`keepsHDR10Plus`) and the person is not removing it too.
    func removeLabel(keepsHDR10Plus: Bool) -> String {
        guard removeBases.count == 1, let base = removeBases.first else { return "Remove Dolby Vision" } // mixed kinds
        if base == .hdr10 && keepsHDR10Plus { return "Remove Dolby Vision (Keep HDR10+)" }
        return "Remove Dolby Vision (\(base.keepWords))"
    }
}
