// Fixed cases for the option resolver (src/apple/OptionResolver.swift, D-518, D-548). A small stand-in struct plays the part of
// QueueOptions; nothing of the app is used and no file is touched.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// The stand-in options: a format, two yes/no choices and a list.
struct Toy: Equatable {
    var format = "MP4"
    var keep = true
    var replace = false
    var tracks: [Int] = []
}

@main
struct OptionResolverCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        let fields: [OptionField<Toy>] = [OptionField("format", \.format), OptionField("keep", \.keep),
                                          OptionField("replace", \.replace), OptionField("tracks", \.tracks)]

        // 1. The order of D-518: file, then Batch Defaults, then Settings, then built-in.
        check(OptionResolver.layered(file: 1, batch: 2, setting: 3, builtIn: 4) == 1, "the file's own choice wins")
        check(OptionResolver.layered(file: nil, batch: 2, setting: 3, builtIn: 4) == 2, "Batch Defaults come next")
        check(OptionResolver.layered(file: nil, batch: nil, setting: 3, builtIn: 4) == 3, "Settings come next")
        check(OptionResolver.layered(file: nil, batch: nil, setting: nil, builtIn: 4) == 4, "the built-in value is last")

        // 2. A limit in Settings (D-548) cannot be overridden by a file or by Batch Defaults.
        check(OptionResolver.layered(file: true, batch: true, setting: nil, builtIn: true, limit: false, whenLimited: false) == false,
              "a switched-off limit beats the file's choice")
        check(OptionResolver.layered(file: true, batch: nil, setting: nil, builtIn: false, limit: true, whenLimited: false) == true,
              "a switched-on limit leaves the order alone")

        // 3. A file with no record follows Batch Defaults; a record holds only what was changed.
        var batch = Toy()
        check(OptionResolver.resolve(batch: batch, override: nil, fields: fields) == batch, "no record: the batch")
        let edited = Toy(format: "MKV", keep: true, replace: true, tracks: [1])
        let record = OptionResolver.recorded(earlier: nil, before: batch, after: Toy(format: "MP4", keep: true, replace: true, tracks: []), fields: fields)
        check(record?.changed == ["replace"], "only the option changed in the sheet is recorded")
        _ = edited

        // 4. A later change to Batch Defaults reaches every option the file did not change (deviation a).
        batch.format = "MOV"
        batch.keep = false
        let later = OptionResolver.resolve(batch: batch, override: record, fields: fields)
        check(later.format == "MOV" && later.keep == false, "a later default reaches an option the file left alone")
        check(later.replace == true, "the option the file changed keeps its value")

        // 5. Saving the sheet again keeps the earlier changes and adds the new ones.
        let before = later
        var after = before
        after.tracks = [2, 3]
        let second = OptionResolver.recorded(earlier: record, before: before, after: after, fields: fields)
        check(second?.changed == ["replace", "tracks"], "earlier changes are kept and the new one added")
        check(OptionResolver.resolve(batch: batch, override: second, fields: fields).tracks == [2, 3], "the new value applies")
        // An earlier change edited again takes the sheet's new value.
        var flipped = after
        flipped.replace = false
        let third = OptionResolver.recorded(earlier: second, before: after, after: flipped, fields: fields)
        check(OptionResolver.resolve(batch: batch, override: third, fields: fields).replace == false, "an earlier change can be changed again")

        // 6. A sheet saved with nothing changed leaves no record.
        check(OptionResolver.recorded(earlier: nil, before: batch, after: batch, fields: fields) == nil, "nothing changed: no record (not Custom)")

        // 7. An automatic format applies, never makes a record, and a format the person chose beats it (deviation e).
        let auto: (inout Toy) -> Void = { $0.format = "MKV" }
        let withAuto = OptionResolver.resolve(batch: batch, override: nil, automatic: auto, fields: fields)
        check(withAuto.format == "MKV" && withAuto.keep == batch.keep, "the automatic format applies and nothing else changes")
        var chosen = batch
        chosen.format = "WEBM"
        let own = OptionResolver.recorded(earlier: nil, before: batch, after: chosen, fields: fields)
        check(OptionResolver.resolve(batch: batch, override: own, automatic: auto, fields: fields).format == "WEBM",
              "the person's own format beats the automatic one")
        // The automatic format later changed in the batch does not turn into a record.
        check(OptionResolver.recorded(earlier: nil, before: withAuto, after: withAuto, fields: fields) == nil, "an automatic format is not a change")

        // 8. A full set from a restored job records only what differs from the batch.
        let restored = OptionResolver.recorded(full: Toy(format: "MOV", keep: false, replace: true, tracks: []), against: batch, fields: fields)
        check(restored?.changed == ["replace"], "a restored job records only the differences")

        // 9. Copying one file's changes onto another file (D-532): only the person's own changes travel, a skipped one is named,
        // the other file's own earlier changes stay unless replaced, and nothing changed leaves no record.
        let mine = OptionResolver.recorded(earlier: nil, before: batch,
                                           after: Toy(format: "MKV", keep: batch.keep, replace: true, tracks: [4]), fields: fields)!
        check(OptionResolver.changedNames(mine, fields: fields) == ["format", "replace", "tracks"], "changed names come in field-table order")
        let skipTracks: (String, Toy) -> Bool = { name, _ in name == "tracks" }
        let carried = OptionResolver.carried(from: mine, onto: nil, fields: fields, skip: skipTracks)
        check(carried.record?.changed == ["format", "replace"], "a choice that cannot be copied is not carried")
        check(carried.leftOut == ["tracks"], "the skipped choice is named")
        let others = OptionResolver.recorded(earlier: nil, before: batch, after: Toy(format: batch.format, keep: !batch.keep, replace: batch.replace, tracks: []), fields: fields)
        let merged = OptionResolver.carried(from: mine, onto: others, fields: fields, skip: skipTracks)
        check(merged.record?.changed == ["format", "keep", "replace"], "the other file's own change stays")
        check(merged.record.map { OptionResolver.resolve(batch: batch, override: $0, fields: fields).keep == !batch.keep } == true, "its own value stays")
        check(merged.record.map { OptionResolver.resolve(batch: batch, override: $0, fields: fields).format == "MKV" } == true, "the copied value applies")
        check(OptionResolver.carried(from: mine, onto: nil, fields: fields, skip: { _, _ in true }).record == nil, "everything skipped: no record")
        // The source record is not changed by the copy.
        check(mine.changed == ["format", "replace", "tracks"], "the source record is left as it was")

        if failures == 0 { print("OK") } else { print("\(failures) failed"); exit(1) }
    }
}
