// A check program for src/apple/DiscModel.swift: reads real engine output (files given as arguments) and the fixed cases of the pure rules.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Built by tests/test_disc_model.py together with DiscModel.swift and OutputName.swift only (no window, no disc is touched).
// Modes (first argument):
//   contract DVD.json BLURAY.json DVDISO.json PROTECTED_DVD.json PROTECTED_BLURAY.json  decode and check real listings; prints FAIL lines, then OK
//   pure                                                                                the fixed cases of the pure rules; prints FAIL lines, then OK
//   texts                                                                               prints the repeated engine sentences as JSON
//   problems LISTING.json VERSION PICKS.json                                            prints the local problems of a path as a JSON list
//   versionjob LISTING.json VERSION ANGLE DESTINATION                                   prints the second argument of the version job
//   pathjob LISTING.json VERSION PICKS.json EVERY(0/1) DESTINATION                      prints the second argument of the path job
//   pathrows LISTING.json VERSION                                                       prints startFrom(version) as JSON
import Foundation

var failures = 0
// Prints one failure line and counts it.
func check(_ good: Bool, _ what: String) {
    if !good { failures += 1; print("FAIL: \(what)") }
}

// Reads a listing file whose content is the JSON after MEEDYA_DISC=.
func listing(_ path: String) -> DiscListing {
    do { return try JSONDecoder().decode(DiscListing.self, from: Data(contentsOf: URL(fileURLWithPath: path))) }
    catch { print("FAIL: cannot decode \(path): \(error)"); exit(1) }
}

// Reads a list of picks from a file.
func picks(_ path: String) -> [DiscScenePick] {
    ((try? JSONDecoder().decode([DiscScenePick].self, from: Data(contentsOf: URL(fileURLWithPath: path)))) ?? [])
}

// Prints a value as sorted JSON on one line.
func emit<T: Encodable>(_ value: T) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    print(String(decoding: (try? encoder.encode(value)) ?? Data(), as: UTF8.self))
}

// A row type for the order check.
struct Row: DiscSceneRow, Equatable { var sceneId: String; var tag: Int }

// The checks on the four real listings.
func contract(_ args: [String]) {
    let dvd = listing(args[0]), bluray = listing(args[1]), iso = listing(args[2]), protectedDvd = listing(args[3]), protectedBluray = listing(args[4])
    // DVD: two rows (the other two titles are copies of title 1), with the reasons of both copies.
    let rows = DiscRules.versionRows(dvd)
    check(rows.map(\.id) == ["title01", "title02"], "DVD rows are title01 and title02, got \(rows.map(\.id))")
    check(rows.map(\.number) == [1, 2], "numbers from 1")
    check(rows.first?.discLabel == "Title 1", "DVD label")
    check(rows.first?.duplicates == ["Title 3", "Title 4"], "duplicates of row 1: \(rows.first?.duplicates ?? [])")
    check(rows.first?.mayChoose == true, "row 1 may choose scenes (through its copies)")
    check((rows.first?.mayChooseReasons.count ?? 0) >= 2, "both reasons listed: \(rows.first?.mayChooseReasons ?? [])")
    check(rows.first?.angles == 3, "three angles")
    check(rows.first?.hasPictureSubtitles == true, "rich DVD has picture subtitles")
    check(rows.first?.canSaveAsListed == true && rows.first?.vts == 1, "row 1 can be saved, title set 1")
    check(rows.first?.shares.first?.hasPrefix("Shares 0:00:03 with Version 2; differs at 0:00:03 for 0:00:01") == true, "shares line: \(rows.first?.shares ?? [])")
    check(DiscRules.defaultTicks(rows) == ["title01": [1]], "default ticks")
    check(dvd.outputs.count == 6 && dvd.outputs.allSatisfy { $0.suggestedName.hasSuffix(".mkv") }, "six outputs, all .mkv")
    check(DiscRules.refusal(dvd) == nil && DiscRules.refusal(iso) == nil, "no refusal for the plain discs")
    // The scene pool.
    check(dvd.scenePool.offered && dvd.scenePool.groups.map(\.id) == ["vts01"], "pool group vts01")
    check(dvd.scenePool.groups.first?.sections.count == 5, "five sections, got \(dvd.scenePool.groups.first?.sections.count ?? -1)")
    let start = DiscRules.startFrom(pool: dvd.scenePool, versionId: "title02")
    check(start.map(\.id) == ["vts01-vob1-cell1", "vts01-vob1-cell2", "vts01-vob1-cell5", "vts01-vob1-cell7"], "startFrom title02: \(start.map(\.id))")
    check(start.allSatisfy { ($0.expect ?? "").isEmpty == false }, "expect filled in")
    check(DiscRules.sceneNumber(group: dvd.scenePool.groups[0], id: "vts01-vob1-cell5") == 3, "scene number")
    check(DiscRules.alsoIn(pool: dvd.scenePool, sceneId: "vts01-vob1-cell7", rows: rows) == [2], "alsoIn")
    check(DiscRules.pathSeconds(pool: dvd.scenePool, picks: start) == 4.0, "path seconds")
    // The job arguments round-trip through the keys the engine reads.
    if let version = dvd.version("title01") {
        let version2 = DiscRules.versionJob(listing: dvd, version: version, angle: 2, destination: URL(fileURLWithPath: "/tmp/out/x.mkv"))
        check(version2.first == "--save-disc", "job starts with --save-disc")
        let object = (try? JSONSerialization.jsonObject(with: Data(version2[1].utf8))) as? [String: Any]
        check(Set(object?.keys.map { $0 } ?? []) == ["source", "version", "angle", "destination", "expect"], "version job keys: \(object?.keys.sorted() ?? [])")
        check((object?["angle"] as? Int) == 2 && (object?["version"] as? String) == "title01" && (object?["destination"] as? String) == "/tmp/out/x.mkv", "version job values")
        check(((object?["source"] as? [String: Any])?["type"] as? String) == "folder", "folder spec")
        check(((object?["expect"] as? [String: Any])?["items"] as? Int) == version.items.count, "expect items")
    } else { check(false, "title01 exists") }
    // The DVD picture subtitle choice is frozen into the job when given, and left out when not (D-547).
    if let version = dvd.version("title01") {
        for choice in ["both", "text", "keep"] {
            let frozen = DiscRules.versionJob(listing: dvd, version: version, angle: 1, destination: URL(fileURLWithPath: "/tmp/o.mp4"), dvdSubtitles: choice)
            let object = (try? JSONSerialization.jsonObject(with: Data(frozen[1].utf8))) as? [String: Any]
            check((object?["dvdSubtitlesMP4"] as? String) == choice, "version job carries \(choice)")
        }
        let own = DiscRules.pathJob(listing: dvd, version: version, picks: DiscRules.startFrom(pool: dvd.scenePool, versionId: "title02"), everyScene: false,
                                    destination: URL(fileURLWithPath: "/tmp/p.mp4"), dvdSubtitles: "keep")
        check(((try? JSONSerialization.jsonObject(with: Data(own[1].utf8))) as? [String: Any])?["dvdSubtitlesMP4"] as? String == "keep", "path job carries keep")
    }
    // The ISO listing keeps the image path and never a mount path.
    if case .iso(let path) = iso.source { check(!path.hasPrefix("/Volumes"), "ISO source is the image path") } else { check(false, "ISO spec is iso") }
    check(iso.defaultFolder != nil && !(iso.defaultFolder ?? "").hasPrefix("/Volumes"), "ISO default folder is beside the image")
    let isoJob = DiscRules.versionJob(listing: iso, version: iso.description.versions[0], angle: 1, destination: URL(fileURLWithPath: "/tmp/o.mkv"))
    check(!isoJob[1].contains("/Volumes"), "no /Volumes in the ISO job")
    // Blu-ray.
    let bdRows = DiscRules.versionRows(bluray)
    check(bdRows.map(\.id) == ["00000", "00001"], "Blu-ray rows: \(bdRows.map(\.id))")
    check(bdRows.first?.discLabel == "Playlist 00000" && bdRows.first?.vts == nil && bdRows.first?.hasPictureSubtitles == false, "Blu-ray label")
    check(bluray.scenePool.groups.map(\.id) == ["disc"], "Blu-ray pool group")
    // Protected discs: the engine's sentence, nothing offered.
    check(DiscRules.refusal(protectedDvd) == DiscTexts.protected, "protected DVD refusal: \(DiscRules.refusal(protectedDvd) ?? "nil")")
    check(DiscRules.refusal(protectedBluray) == DiscTexts.protected, "protected Blu-ray refusal: \(DiscRules.refusal(protectedBluray) ?? "nil")")
    check(!protectedDvd.scenePool.offered && DiscRules.versionRows(protectedDvd).isEmpty == true || protectedDvd.description.versions.isEmpty, "protected: no versions or pool")
}

// The fixed cases of the pure rules.
func pure() {
    // classify
    func c(_ path: String, dir: Bool = false, _ children: [String] = [], volume: Bool = false) -> DiscSourceSpec? {
        DiscRules.classify(path: path, isDirectory: dir, childNames: children, parentChildNames: [], isVolumeRoot: volume)
    }
    check(c("/a/Film.ISO") == .iso("/a/Film.ISO"), "ISO any case")
    check(c("/a/Film.iso") == .iso("/a/Film.iso"), "iso")
    check(c("/a/Film.mkv") == nil, "plain file")
    check(c("/a/Disc/VIDEO_TS", dir: true, ["VTS_01_0.IFO"]) == .folder("/a/Disc"), "VIDEO_TS points at its parent")
    check(c("/a/Disc/bdmv", dir: true) == .folder("/a/Disc"), "bdmv any case")
    check(c("/a/Disc", dir: true, ["VIDEO_TS", "AUDIO_TS"]) == .folder("/a/Disc"), "folder holding VIDEO_TS")
    check(c("/a/Disc", dir: true, ["BDMV"]) == .folder("/a/Disc"), "folder holding BDMV")
    check(c("/a/Disc", dir: true, ["AUDIO_TS"]) == .folder("/a/Disc"), "AUDIO_TS alone is passed on")
    check(c("/a/Empty", dir: true, []) == nil, "empty folder")
    check(c("/Volumes/MYDISC", dir: true, ["VIDEO_TS"], volume: true) == .volume("MYDISC"), "volume root under /Volumes")
    check(c("/Volumes/MYDISC/VIDEO_TS", dir: true, [], volume: true) == .volume("MYDISC"), "VIDEO_TS of a volume")
    check(c("/Users/x/disc", dir: true, ["VIDEO_TS"], volume: true) == .folder("/Users/x/disc"), "a volume root elsewhere is a folder")
    // the spec's own words
    check(DiscSourceSpec.volume("A").inputURL.path == "/Volumes/A" && DiscSourceSpec.volume("A").displayName == "A (disc in a drive)", "volume words")
    check(DiscSourceSpec.iso("/x/Film.iso").displayName == "Film.iso" && DiscSourceSpec.folder("/x/Disc").displayName == "Disc", "display names")
    let roundTrip = (try? JSONDecoder().decode(DiscSourceSpec.self, from: JSONEncoder().encode(DiscSourceSpec.volume("V")))) ?? .iso("")
    check(roundTrip == .volume("V"), "spec round trip")
    // A queued disc in a drive keeps its NAME in a token path, never the mount path.
    check(DiscSourceSpec.volume("A B").queueURL.path == "/disc-volume:A B" && DiscSourceSpec.iso("/x/y.iso").queueURL.path == "/x/y.iso", "queue paths")
    check(DiscRules.shownName(ofInput: "/disc-volume:A B") == "A B" && DiscRules.shownName(ofInput: "/x/y.iso") == "y.iso", "shown names")
    // folderProblem
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("disc-model-\(UUID().uuidString)", isDirectory: true)
    let disc = root.appendingPathComponent("Disc", isDirectory: true), video = disc.appendingPathComponent("VIDEO_TS", isDirectory: true)
    let discsibling = root.appendingPathComponent("DiscSibling", isDirectory: true), link = root.appendingPathComponent("Link")
    try? FileManager.default.createDirectory(at: video, withIntermediateDirectories: true)
    try? FileManager.default.createDirectory(at: discsibling, withIntermediateDirectories: true)
    try? FileManager.default.createSymbolicLink(at: link, withDestinationURL: disc)
    let exists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }
    let spec = DiscSourceSpec.folder(disc.path)
    check(DiscRules.folderProblem(folder: nil, spec: spec, writable: { _ in true }, exists: exists) == "Choose a folder to save the files in.", "no folder")
    check(DiscRules.folderProblem(folder: root.appendingPathComponent("gone"), spec: spec, writable: { _ in true }, exists: exists) == "The folder gone is no longer there. Choose another folder.", "missing folder")
    check(DiscRules.folderProblem(folder: disc, spec: spec, writable: { _ in true }, exists: exists) == DiscTexts.inside, "the disc folder itself")
    check(DiscRules.folderProblem(folder: video, spec: spec, writable: { _ in true }, exists: exists) == DiscTexts.inside, "inside VIDEO_TS")
    check(DiscRules.folderProblem(folder: link, spec: spec, writable: { _ in true }, exists: exists) == DiscTexts.inside, "a link to the disc folder")
    check(DiscRules.folderProblem(folder: discsibling, spec: spec, writable: { _ in true }, exists: exists) == nil, "a folder whose name starts like the disc's is fine")
    check(DiscRules.folderProblem(folder: root, spec: spec, writable: { _ in false }, exists: exists) == "MeedyaMuxer cannot save in \(root.lastPathComponent). Choose another folder.", "not writable")
    check(DiscRules.folderProblem(folder: root, spec: .iso("/x/a.iso"), writable: { _ in true }, exists: exists) == nil, "beside an image")
    check(DiscRules.folderProblem(folder: URL(fileURLWithPath: "/Volumes/D/sub"), spec: .volume("D"), writable: { _ in true }, exists: { _ in true }) == DiscTexts.inside, "inside a disc in a drive")
    try? FileManager.default.removeItem(at: root)
    // names
    check(DiscRules.outputStem(suggested: "Film (Version 1).MKV") == "Film (Version 1)" && DiscRules.outputStem(suggested: "a.mp4") == "a.mp4", "stem")
    let folder = URL(fileURLWithPath: "/tmp/names")
    let taken = DiscRules.plannedNames(stems: ["Film"], ext: "mkv", folder: folder, fat: false, taken: { $0 == "Film.mkv" })
    check(taken.first?.name == "Film 2.mkv", "a taken name gets 2: \(taken.first?.name ?? "")")
    let twice = DiscRules.plannedNames(stems: ["Film", "Film"], ext: "mp4", folder: folder, fat: false, taken: { _ in false })
    check(twice.map(\.name) == ["Film.mp4", "Film 2.mp4"], "two equal stems differ: \(twice.map(\.name))")
    // outcome
    func okLine(_ lines: [String], _ status: Int32 = 0) -> String {
        switch DiscRules.outcome(prefix: "MEEDYA_DISC=", status: status, lines: lines) {
        case .success(let data): return "OK:" + String(decoding: data, as: UTF8.self)
        case .failure(let failure): return "FAIL:" + failure.message
        }
    }
    check(okLine(["noise", "MEEDYA_DISC={\"a\":1}"]) == "OK:{\"a\":1}", "the answer")
    check(okLine(["Disc: The disc is not a DVD."], 1) == "FAIL:The disc is not a DVD.", "a Disc: line")
    check(okLine(["Stopped at your request."], 130) == "FAIL:Stopped at your request.", "a stop")
    check(okLine(["  trace", "MEEDYA_PROGRESS=1", "Something plain"], 1) == "FAIL:Something plain", "last plain line")
    check(okLine([], 1) == "FAIL:The disc could not be read.", "nothing printed")
    check(okLine(["MEEDYA_DISC={\"a\":1}"], 1) == "FAIL:The disc could not be read.", "an answer with a bad exit is not an answer")
    // discOrder, clock, sharesLine
    let group = try? JSONDecoder().decode(DiscSceneGroup.self, from: Data("{\"id\":\"disc\",\"label\":\"All\",\"order\":[\"a\",\"b\",\"c\"],\"sections\":[],\"scenes\":[]}".utf8))
    if let group {
        let ordered = DiscRules.discOrder(rows: [Row(sceneId: "c", tag: 1), Row(sceneId: "a", tag: 2), Row(sceneId: "c", tag: 3), Row(sceneId: "z", tag: 4), Row(sceneId: "b", tag: 5)], group: group)
        check(ordered.map(\.tag) == [2, 5, 1, 3, 4], "disc order is stable with repeats: \(ordered.map(\.tag))")
    } else { check(false, "group decodes") }
    check(DiscRules.clock(0) == "0:00:00" && DiscRules.clock(59.5) == "0:01:00" && DiscRules.clock(3725) == "1:02:05" && DiscRules.clock(2.5) == "0:00:02", "clock")
    let share = DiscShare.make(with: "title02", shared: 3725, differences: [(3, 1), (10, 2), (20, 2)])
    check(DiscRules.sharesLine(share, numberOf: { $0 == "title02" ? 2 : nil }) == "Shares 1:02:05 with Version 2; differs at 0:00:03 for 0:00:01; and 2 more places", "shares line")
    check(DiscRules.sharesLine(share, numberOf: { _ in nil }, labelOf: { _ in "Title 4" }).hasPrefix("Shares 1:02:05 with Title 4;"), "shares line by label")
    check(DiscRules.sharesLine(DiscShare.make(with: "x", shared: 4, differences: []), numberOf: { _ in 3 }) == "Shares 0:00:04 with Version 3", "identical shares")
    // local problems on a hand-made pool: another title set, tracks, empty, too many
    let poolJSON = """
    {"offered":true,"groups":[
     {"id":"vts01","label":"Title set 1","order":["s1","s2"],"sections":[],"scenes":[
       {"id":"s1","seconds":1,"angles":3,"angleSeconds":[1,1,1],"streams":"vts01","expect":"e1","missing":false},
       {"id":"s2","seconds":1,"angles":1,"angleSeconds":[1],"streams":"vts01","expect":"e2","missing":true}]},
     {"id":"vts02","label":"Title set 2","order":["t1"],"sections":[],"scenes":[
       {"id":"t1","seconds":2,"angles":1,"angleSeconds":[2],"streams":"vts02","expect":"e3","missing":false}]}],"versionPaths":{}}
    """
    let pool = (try? JSONDecoder().decode(DiscScenePool.self, from: Data(poolJSON.utf8))) ?? DiscScenePool.none
    let version = try? JSONDecoder().decode(DiscVersion.self, from: Data("{\"id\":\"title01\",\"vts\":1}".utf8))
    if let version {
        func p(_ id: String, _ angle: Int = 1, _ expect: String? = nil) -> DiscScenePick { DiscScenePick(id: id, angle: angle, expect: expect) }
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: []) == [DiscTexts.empty], "empty")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: Array(repeating: p("s1"), count: 501)) == [DiscTexts.tooMany], "501")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("s1"), p("s1")]) == [DiscTexts.repeated(2)], "repeat")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("s1"), p("s1", 2)]).isEmpty, "a repeat at another angle is allowed")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("s1", 5)]) == [DiscTexts.angle(1, has: 3, wanted: 5)], "angle 5")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("s1"), p("s2")]) == [DiscTexts.missing(2)], "missing")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("s1"), p("t1")]) == [DiscTexts.otherSet(2, set: 2)], "another title set")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("nope")]).isEmpty, "an unknown scene is the engine's to report")
        check(DiscRules.localProblems(pool: pool, version: version, kind: "dvd", picks: [p("s1", 1, "different")]).isEmpty, "a changed scene is the engine's to report")
        let blu = try? JSONDecoder().decode(DiscVersion.self, from: Data("{\"id\":\"00000\"}".utf8))
        if let blu { check(DiscRules.localProblems(pool: pool, version: blu, kind: "bluray", picks: [p("s1"), p("t1")]) == [DiscTexts.tracks(2)], "different tracks") }
    } else { check(false, "version decodes") }
}

// What the engine's sentences look like with sample numbers, for the Python side to compare with its own constants.
func texts() {
    emit(["protected": DiscTexts.protected, "inside": DiscTexts.inside, "empty": DiscTexts.empty, "tooMany": DiscTexts.tooMany,
          "missing": DiscTexts.missing(7), "angle": DiscTexts.angle(7, has: 3, wanted: 5), "repeated": DiscTexts.repeated(7),
          "otherSet": DiscTexts.otherSet(7, set: 2), "tracks": DiscTexts.tracks(7)])
}

extension DiscShare {
    // Builds a share for the cases above (the real one is decoded from the engine's JSON).
    static func make(with: String, shared: Double, differences: [(Double, Double)]) -> DiscShare {
        let list = differences.map { "{\"start_seconds\":\($0.0),\"seconds\":\($0.1)}" }.joined(separator: ",")
        let json = "{\"with\":\"\(with)\",\"shared_seconds\":\(shared),\"different_here\":[\(list)]}"
        return (try? JSONDecoder().decode(DiscShare.self, from: Data(json.utf8))) ?? DiscShare.empty
    }
    // A harmless value if the JSON above ever failed to decode (the check then fails on its own).
    static let empty = (try? JSONDecoder().decode(DiscShare.self, from: Data("{}".utf8)))!
}

@main
struct DiscModelCheck {
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        switch args.first ?? "" {
        case "contract": contract(Array(args.dropFirst()))
        case "pure": pure()
        case "texts": texts(); return
        case "problems":
            let l = listing(args[1])
            guard let version = l.version(args[2]) else { print("FAIL: no version"); exit(1) }
            emit(DiscRules.localProblems(pool: l.scenePool, version: version, kind: l.kind, picks: picks(args[3]))); return
        case "versionjob":
            let l = listing(args[1])
            guard let version = l.version(args[2]), let angle = Int(args[3]) else { print("FAIL: no version"); exit(1) }
            print(DiscRules.versionJob(listing: l, version: version, angle: angle, destination: URL(fileURLWithPath: args[4]))[1]); return
        case "pathjob":
            let l = listing(args[1])
            guard let version = l.version(args[2]) else { print("FAIL: no version"); exit(1) }
            print(DiscRules.pathJob(listing: l, version: version, picks: picks(args[3]), everyScene: args[4] == "1", destination: URL(fileURLWithPath: args[5]))[1]); return
        case "pathrows":
            let l = listing(args[1]); emit(DiscRules.startFrom(pool: l.scenePool, versionId: args[2])); return
        default: print("FAIL: unknown mode"); exit(2)
        }
        print(failures == 0 ? "OK" : "\(failures) FAILED")
        exit(failures == 0 ? 0 : 1)
    }
}
