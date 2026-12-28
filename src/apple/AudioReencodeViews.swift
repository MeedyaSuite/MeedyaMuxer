// The optional re-encode of sound tracks that may be larger than needed (#512, D-323, D-327).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// The worker (src/engine/audio_reencode.py and remux_helper.py) decides which tracks may be re-encoded, to which formats and
// bit rates, and what each choice loses. This file only shows that and sends back what the person chose. Nothing is
// chosen unless the person chooses it: "Keep" is always the starting point.

import SwiftUI

/// One thing a re-encode cannot carry over, as the worker words it.
struct ReencodeLoss: Decodable, Hashable {
    let heading: String
    let effect: String
}

/// One format a track can be re-encoded to.
struct ReencodeFormat: Decodable {
    /// The worker's name: "ac3", "eac3" or "aac".
    let codec: String
    /// The name shown.
    let name: String
    /// The rate picked at first, in kb/s.
    let defaultRate: Int
    /// The rates offered, in kb/s; all are below the track's own rate.
    let rates: [Int]
    /// Rates (as text) that are allowed but not recommended, with the reason.
    let notRecommended: [String: String]
    /// What this format cannot carry over.
    let losses: [ReencodeLoss]

    private enum CodingKeys: String, CodingKey {
        case codec, name, rates, notRecommended, losses
        case defaultRate = "default"
    }
}

/// A sound track the person may choose to re-encode.
struct ReencodeTrack: Decodable {
    /// The stream index in the file.
    let stream: Int
    /// The track number as people count it.
    let track: Int
    /// Language, format, speakers and rate.
    let label: String
    /// Whether it may use more data than it needs (a hint only).
    let oversized: Bool
    /// The rate that is usual for these speakers, in words.
    let usual: String
    /// The formats offered.
    let formats: [ReencodeFormat]
}

/// What the person chose for one track.
struct ReencodeChoice: Equatable {
    var codec: String
    var rate: Int
}

/// One entry of the job's `audio_reencode` list; the names are the worker's.
struct AudioReencodeJob: Encodable {
    let stream: Int
    let codec: String
    /// In kb/s.
    let bit_rate: Int
}

enum AudioReencode {
    /// Settings, Audio: "Suggest sound tracks that may be larger than needed". On unless switched off; it only hints.
    static let suggestKey = "suggestOversizedAudio"

    static var suggests: Bool { UserDefaults.standard.object(forKey: suggestKey) as? Bool ?? true }

    /// The outputs that can hold a re-encoded track.
    static let formats: Set<String> = ["MKV", "MP4", "MOV"]

    /// The choices that still match what the worker offers, in track order.
    static func jobs(_ tracks: [ReencodeTrack], _ choices: [Int: ReencodeChoice]) -> [AudioReencodeJob] {
        tracks.compactMap { track in
            guard let choice = choices[track.stream],
                  track.formats.contains(where: { $0.codec == choice.codec && $0.rates.contains(choice.rate) })
            else { return nil }
            return AudioReencodeJob(stream: track.stream, codec: choice.codec, bit_rate: choice.rate)
        }
    }

    /// The queue row's phrases, for example "Track 2 re-encoded to Dolby Digital 192 kb/s".
    static func rowPhrases(_ tracks: [ReencodeTrack], _ choices: [Int: ReencodeChoice]) -> [String] {
        jobs(tracks, choices).compactMap { job in
            guard let track = tracks.first(where: { $0.stream == job.stream }),
                  let format = track.formats.first(where: { $0.codec == job.codec }) else { return nil }
            return "Track \(track.track) re-encoded to \(format.name) \(job.bit_rate) kb/s"
        }
    }
}

/// The part of a file's options where each eligible track is kept or re-encoded.
struct AudioReencodeSection: View {
    let tracks: [ReencodeTrack]
    @Binding var choices: [Int: ReencodeChoice]
    /// Whether to show the "may use more data than it needs" hint.
    let suggests: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(suggests && tracks.contains(where: \.oversized)
                 ? "Sound tracks that may be larger than needed" : "Re-encode sound tracks (optional)")
                .font(.headline)
            Text("Keep copies the track exactly. Re-encoding replaces it in the new file with a smaller one and loses some "
                 + "quality for good. A new file is made: the original is not changed, replaced or moved to the Trash.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            ForEach(tracks, id: \.stream) { track in
                VStack(alignment: .leading, spacing: 4) {
                    Text("Track \(track.track): \(track.label)").font(.callout)
                    if suggests && track.oversized {
                        Text("May use more data than it needs; \(track.usual) is usual.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    controls(for: track)
                }
            }
        }
    }

    @ViewBuilder private func controls(for track: ReencodeTrack) -> some View {
        // Keep or a format; picking a format starts at its default rate.
        Picker("Track \(track.track)", selection: Binding(
            get: { choices[track.stream]?.codec ?? "" },
            set: { codec in
                if let format = track.formats.first(where: { $0.codec == codec }) {
                    choices[track.stream] = ReencodeChoice(codec: codec, rate: format.defaultRate)
                } else {
                    choices[track.stream] = nil
                }
            })) {
            Text("Keep (default)").tag("")
            ForEach(track.formats, id: \.codec) { format in
                Text("Re-encode to \(format.name)").tag(format.codec)
            }
        }
        .frame(maxWidth: 320)
        if let choice = choices[track.stream], let format = track.formats.first(where: { $0.codec == choice.codec }) {
            Picker("Bit rate", selection: Binding(
                get: { choice.rate },
                set: { choices[track.stream] = ReencodeChoice(codec: choice.codec, rate: $0) })) {
                ForEach(format.rates, id: \.self) { rate in
                    Text("\(rate) kb/s" + (format.notRecommended[String(rate)] == nil ? "" : " (not recommended)"))
                        .tag(rate)
                }
            }
            .frame(maxWidth: 320)
            if let why = format.notRecommended[String(choice.rate)] {
                Text(why).font(.caption).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            }
            // What is lost, shown before the job is queued; choosing the re-encode is the agreement.
            Text("This will not be kept:").font(.caption).bold()
            ForEach(format.losses, id: \.self) { loss in
                Text("• \(loss.heading): \(loss.effect)")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
