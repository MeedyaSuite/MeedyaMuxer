// Fixed cases for the saved queue (src/apple/QueueStore.swift). Everything happens in a scratch folder named by the first argument;
// the real Application Support folder is never touched and no job is run.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

@main
struct QueueStoreCheck {
    static func main() throws {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        // The scratch folder comes from the command line; nothing outside it is used.
        let scratch = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let fm = FileManager.default

        // Two real small files, so the disk facts are real.
        let data = scratch.appendingPathComponent("data", isDirectory: true)
        try fm.createDirectory(at: data, withIntermediateDirectories: true)
        let a = data.appendingPathComponent("a.mkv"), b = data.appendingPathComponent("b.mkv")
        try Data("aaaa".utf8).write(to: a)
        try Data("bbbbbb".utf8).write(to: b)
        let facts = FileFacts.live
        func job(_ file: URL, name: String, kind: String = "remux", trash: Bool = false) -> SavedJob {
            SavedJob(kind: kind, inputs: [facts.saved(file.path)], folder: data.path, destinationKey: data.path + "/" + name,
                     trashesSource: trash, replacesOriginal: false, settingsSummary: "MKV", arguments: ["--job", "{\"x\":1}"],
                     agreedCount: 2, outputName: name, typedName: "typed", timeMachineAnswer: "leave", metadataEdits: nil,
                     protectsUnchecked: false)
        }

        // 1. A first launch has no file; a saved queue reads back exactly as written (answers included, D-350).
        let store = QueueStore(folder: scratch.appendingPathComponent("queue", isDirectory: true))
        check(store.load() == .none, "no file at first")
        let one = job(a, name: "a-out.mkv"), two = job(b, name: "b-out.mkv")
        try store.save(waiting: [one, two], running: nil)
        if case .loaded(let queue) = store.load() {
            check(queue.waiting == [one, two], "the waiting jobs read back in order with their answers")
            check(queue.version == 1, "a queue with no D-400 field is still written as version 1")
            check(queue.waiting[0].agreedCount == 2 && queue.waiting[0].typedName == "typed", "answers kept")
        } else { check(false, "a saved queue loads") }
        // The file is JSON with a version number.
        let text = try String(contentsOf: store.file, encoding: .utf8)
        check(text.contains("\"version\"") && text.contains("\"waiting\""), "readable JSON with a version")

        // 2. An empty queue is written, the file is not deleted.
        try store.save(waiting: [], running: nil)
        check(fm.fileExists(atPath: store.file.path), "an empty queue leaves the file")
        if case .loaded(let queue) = store.load() { check(queue.waiting.isEmpty, "empty queue reads back empty") } else { check(false, "empty loads") }

        // 3. A damaged file is ignored with a message and kept beside, renamed; never deleted.
        try Data("this is not json {".utf8).write(to: store.file)
        if case .ignored(let message, let kept) = store.load() {
            check(message.lowercased().contains("damaged"), "plain message for a damaged file")
            check(kept != nil && fm.fileExists(atPath: kept!.path), "damaged file kept beside")
            check(!fm.fileExists(atPath: store.file.path), "the damaged file no longer sits under the live name")
            check((try? String(contentsOf: kept!, encoding: .utf8)) == "this is not json {", "the kept file is unchanged")
        } else { check(false, "damaged file is ignored") }
        check(store.load() == .none, "after renaming, the next launch starts clean")

        // 4. A file from a newer version is ignored and kept too.
        try Data("{\"version\": 99, \"waiting\": [], \"future\": true}".utf8).write(to: store.file)
        if case .ignored(let message, let kept) = store.load() {
            check(message.contains("newer"), "plain message for a newer version")
            check(kept != nil && fm.fileExists(atPath: kept!.path), "newer file kept")
        } else { check(false, "newer file is ignored") }
        // Two unusable files in the same second never replace each other.
        try Data("broken".utf8).write(to: store.file)
        if case .ignored(_, let kept) = store.load() { check(kept != nil, "second unusable file kept under another name") } else { check(false, "second ignored") }
        let kept = (try fm.contentsOfDirectory(atPath: store.folder.path)).filter { $0.hasPrefix("queue.unusable-") }
        check(kept.count == 3, "all three unusable files are still there (\(kept.count))")

        // 5. Settling: jobs whose file is there wait; a missing file is a clear failure row; nothing is dropped.
        let gone = data.appendingPathComponent("gone.mkv")
        let missing = SavedJob(kind: "remux", inputs: [SavedFile(path: gone.path, size: 1, modified: 1)], folder: data.path,
                               destinationKey: data.path + "/gone-out.mkv", trashesSource: false, replacesOriginal: false,
                               settingsSummary: "", arguments: [], agreedCount: 0, outputName: "gone-out.mkv", typedName: nil,
                               timeMachineAnswer: nil, metadataEdits: nil, protectsUnchecked: true)
        let running = job(b, name: "run-out.mkv")
        let settled = QueueRestore.settle(SavedQueue(version: 1, waiting: [one, missing, two], running: running), facts: facts)
        check(settled.waiting == [one, two], "present jobs wait, in order")
        check(settled.failed.count == 2, "the missing job and the running job are failures (\(settled.failed.count))")
        check(settled.failed.first?.job == running && settled.failed.first?.canPutBack == true, "the running job offers Put Back (D-378)")
        check(settled.failed.first?.sentence.contains("closed while this job was running") == true, "the crash row says what happened")
        let missingRow = settled.failed.first { $0.job == missing }
        check(missingRow?.sentence.contains("Source missing: gone.mkv") == true, "a clear source-missing sentence")
        check(missingRow?.canPutBack == false, "a missing source cannot be put back")
        // The same name twice: the second is a failure with a reason, not silently dropped.
        let twin = job(b, name: "a-out.mkv")
        let twins = QueueRestore.settle(SavedQueue(version: 1, waiting: [one, twin], running: nil), facts: facts)
        check(twins.waiting == [one] && twins.failed.count == 1 && twins.failed[0].sentence.contains("same name"), "same output name refused with a reason")
        // A job that reads a file an earlier job moves to the Trash is refused: the earlier one would have taken it first.
        let trashA = job(a, name: "t-out.mkv", trash: true)
        let clashing = QueueRestore.settle(SavedQueue(version: 1, waiting: [trashA, one], running: nil), facts: facts)
        check(clashing.waiting == [trashA] && clashing.failed.count == 1, "a reader after a trash job is a failure row")
        // The other way round (reader first, then the job that trashes the file) is a safe order, so both wait. This replaces the
        // old expectation that [one, trashA] fails: the saved order is the approved one, and only a later reader is a problem.
        let readThenTrash = QueueRestore.settle(SavedQueue(version: 1, waiting: [one, trashA], running: nil), facts: facts)
        check(readThenTrash.waiting == [one, trashA] && readThenTrash.failed.isEmpty, "a reader before the trash job restores both")
        // An IAMF copy queued just before its file's own (trashing) job comes back with both waiting, the order kept.
        let copy = job(a, name: "a-iamf.iamf", kind: "iamfCopy")
        let iamf = QueueRestore.settle(SavedQueue(version: 1, waiting: [copy, trashA], running: nil), facts: facts)
        check(iamf.waiting == [copy, trashA] && iamf.failed.isEmpty, "an IAMF copy then the remux that trashes the file both wait")

        // Chapter pictures: the folder is read from the saved request, and a job whose folder is gone fails with a plain sentence.
        let pics = data.appendingPathComponent("remux-pics", isDirectory: true)
        try fm.createDirectory(at: pics, withIntermediateDirectories: true)
        func withPictures(_ folder: URL) -> SavedJob {
            var made = job(b, name: "p-out.mkv")
            made.arguments = ["--job", "{\"chapters\":{\"pictureFolder\":\"\(folder.path)\"}}"]
            return made
        }
        check(QueueRestore.pictureFolder(of: withPictures(pics)) == pics.path, "the picture folder is read from the request")
        check(QueueRestore.pictureFolder(of: one) == nil, "a job without chapters has no picture folder")
        let held = QueueRestore.settle(SavedQueue(version: 1, waiting: [withPictures(pics)], running: nil), facts: facts)
        check(held.waiting.count == 1 && held.failed.isEmpty, "a job whose picture folder exists waits")
        let lost = QueueRestore.settle(SavedQueue(version: 1, waiting: [withPictures(data.appendingPathComponent("remux-gone"))], running: nil), facts: facts)
        check(lost.waiting.isEmpty && lost.failed.first?.sentence == QueueRestore.picturesGoneSentence && lost.failed.first?.canPutBack == false,
              "a job whose pictures are gone fails with the plain sentence")

        // 6. The re-check when a job runs: unchanged passes; changed, missing and taken output are refused.
        check(QueueRestore.recheck(one, facts: facts) == nil, "an unchanged job may run")
        try Data("aaaaaaaa".utf8).write(to: a)
        check(QueueRestore.recheck(one, facts: facts)?.contains("has changed") == true, "a changed file is refused")
        try fm.removeItem(at: b)
        check(QueueRestore.recheck(two, facts: facts)?.contains("Source missing") == true, "a missing file is refused")
        // A disc in a drive is kept by its name (a token, never its mount path) and found again only when the job is checked.
        check(FileFacts.resolved("/disc-volume:MYDISC") == "/Volumes/MYDISC" && FileFacts.resolved("/a/b.mkv") == "/a/b.mkv", "a disc token resolves only when asked")
        var volumeJob = job(b, name: "disc.mkv", kind: "discSave")
        volumeJob.inputs = [SavedFile(path: "/disc-volume:NoSuchDiscForTests", size: 0, modified: 0)]
        check(QueueRestore.recheck(volumeJob, facts: .live) == "Failed. Source missing: NoSuchDiscForTests is no longer where it was, so the job was not run.",
              "a disc job whose disc is gone names the disc")
        try Data("bbbbbb".utf8).write(to: b)
        let fresh = job(b, name: "taken.mkv")
        check(QueueRestore.recheck(fresh, facts: facts) == nil, "name free")
        try Data("x".utf8).write(to: data.appendingPathComponent("taken.mkv"))
        check(QueueRestore.recheck(fresh, facts: facts)?.contains("already in the output folder") == true, "a taken output name is refused")
        // A metadata save's name is its own file's, so it is not checked as an output.
        let meta = job(b, name: "taken.mkv", kind: "metadataSave")
        check(QueueRestore.recheck(meta, facts: facts) == nil, "a metadata save skips the name check")

        // 8. D-400: jobs stopped for review and failed jobs that offer Put Back are kept, and an older file without them still reads.
        let reviewed = SavedReview(job: job(a, name: "r-out.mkv"), items: "[]")
        let backed = SavedPutBack(job: job(b, name: "pb-out.mkv"), note: "Failed. Something broke.")
        try store.save(waiting: [], running: nil, review: [reviewed], putBack: [backed])
        if case .loaded(let queue) = store.load() {
            check(queue.review == [reviewed] && queue.putBack == [backed], "review and put-back jobs read back as written")
        } else { check(false, "a queue with review rows loads") }
        // Empty lists are left out of the file, so a queue without them looks as it always did.
        try store.save(waiting: [one], running: nil)
        let plain = try String(contentsOf: store.file, encoding: .utf8)
        check(!plain.contains("\"review\"") && !plain.contains("\"putBack\""), "empty review and put-back lists are not written")
        // A file from the build before this one (no such keys, no sound settings in the job) reads, with nothing invented.
        let oldJob = "{\"kind\":\"remux\",\"inputs\":[],\"folder\":\"/x\",\"destinationKey\":\"/x/o.mkv\",\"trashesSource\":false,\"replacesOriginal\":false,\"settingsSummary\":\"\",\"arguments\":[],\"agreedCount\":0,\"outputName\":\"o.mkv\",\"protectsUnchecked\":true}"
        try Data("{\"version\":1,\"waiting\":[\(oldJob)]}".utf8).write(to: store.file)
        if case .loaded(let queue) = store.load() {
            check(queue.review == nil && queue.putBack == nil, "an older file has no review or put-back jobs")
            check(queue.waiting.count == 1 && FrozenAudio(queue.waiting[0]) == nil, "an older job has no frozen sound settings: it reads them when it runs")
        } else { check(false, "an older file loads") }

        // 9. D-400: the sound settings a job keeps, and the worker variables they give.
        var withAudio = job(a, name: "au-out.mkv")
        withAudio.opusLevel = 4; withAudio.aacEncoder = "aac_at"; withAudio.aacLevel = 2
        check(FrozenAudio(withAudio) == FrozenAudio(opusLevel: 4, aacEncoder: "aac_at", aacLevel: 2), "frozen sound settings read from a record")
        withAudio.aacLevel = nil
        check(FrozenAudio(withAudio) == nil, "one missing part means none are taken as frozen")
        let environment = FrozenAudio(opusLevel: 9, aacEncoder: "aac_at", aacLevel: 2).environment
        check(environment["MEEDYA_OPUS_LEVEL"] == "3" && environment["MEEDYA_AAC_ENCODER"] == "aac_at" && environment["MEEDYA_FDK_VBR"] == "2",
              "worker variables, a level outside 1 to 5 reads as 3")

        // 9b. D-400: any field only this build knows makes the file version 2, so an older build sets it aside; this build reads 1 and 2.
        func versionWritten(waiting: [SavedJob], review: [SavedReview] = [], putBack: [SavedPutBack] = []) throws -> Int? {
            try store.save(waiting: waiting, running: nil, review: review, putBack: putBack)
            if case .loaded(let queue) = store.load() { return queue.version }
            return nil
        }
        var audioJob = job(a, name: "v-out.mkv")
        audioJob.opusLevel = 3; audioJob.aacEncoder = "libfdk_aac"; audioJob.aacLevel = 3
        check(try versionWritten(waiting: [audioJob]) == 2, "a job with sound settings makes version 2")
        check(try versionWritten(waiting: [one], review: [reviewed]) == 2, "review rows make version 2")
        check(try versionWritten(waiting: [one], putBack: [backed]) == 2, "put-back rows make version 2")
        check(try versionWritten(waiting: [one]) == 1, "a queue with none of them stays version 1")
        try Data("{\"version\":2,\"waiting\":[]}".utf8).write(to: store.file)
        if case .loaded = store.load() {} else { check(false, "version 2 is read") }
        // D-527: a failed row keeps its log path, and a file from an older build (no such key) reads with none, in the same version.
        let loggedBack = SavedPutBack(job: job(b, name: "pb2-out.mkv"), note: "Failed.", logPath: "/Logs/x.log")
        check(try versionWritten(waiting: [one], putBack: [loggedBack]) == 2, "a put-back row with a log path stays version 2")
        if case .loaded(let queue) = store.load() { check(queue.putBack?.first?.logPath == "/Logs/x.log", "the log path reads back") }
        else { check(false, "a queue with a logged put-back row loads") }
        check(backed.logPath == nil, "a put-back row made without a log path has none")
        // D-518: a job that holds its frozen Settings makes version 3; versions 1 and 2 are still read, and the values come back whole.
        var frozenJob = one
        frozenJob.frozenEnvironment = ["MEEDYA_WEB_OPTIMISED": "1", "MEEDYA_TITLE_DEFAULTS": "video"]
        check(try versionWritten(waiting: [frozenJob]) == 3, "a job with frozen Settings makes version 3")
        if case .loaded(let queue) = store.load() {
            check(queue.waiting.first?.frozenEnvironment == ["MEEDYA_WEB_OPTIMISED": "1", "MEEDYA_TITLE_DEFAULTS": "video"], "the frozen Settings read back unchanged")
        } else { check(false, "a version 3 file is read") }
        check(try versionWritten(waiting: [one]) == 1 && QueueStore.currentVersion == 3, "a queue with no frozen Settings stays version 1")
        try Data("{\"version\":1,\"waiting\":[]}".utf8).write(to: store.file)
        if case .loaded = store.load() {} else { check(false, "version 1 is read") }

        // 10. D-400: a job restored beside jobs added during launch is checked against them.
        try Data("aaaa".utf8).write(to: a) // the file as the saved jobs saw it
        let launchTrash = QueueFiles(inputs: [a], removes: [a])
        let beside = QueueRestore.settle(SavedQueue(version: 1, waiting: [one], running: nil), facts: facts, existing: [launchTrash])
        check(beside.waiting.isEmpty && beside.failed.count == 1 && beside.failed[0].canPutBack, "a clash with a launch-time job is a failed row that offers Put Back")
        let sameName = QueueRestore.settle(SavedQueue(version: 1, waiting: [one, two], running: nil), facts: facts, reserved: [one.destinationKey])
        check(sameName.waiting == [two] && sameName.failed.first?.sentence.contains("added since MeedyaMuxer opened") == true, "a name taken at launch is a failed row")
        let free = QueueRestore.settle(SavedQueue(version: 1, waiting: [one, two], running: nil), facts: facts, existing: [QueueFiles(inputs: [a])], reserved: ["/other"])
        check(free.waiting == [one, two] && free.failed.isEmpty, "a launch-time job that clashes with nothing changes nothing")

        // 11. D-400: a kept job whose file is gone, or whose pictures are gone, says so; otherwise it comes back as it was.
        check(QueueRestore.keptProblem(one, facts: facts) == nil, "a kept job with its file comes back")
        check(QueueRestore.keptProblem(missing, facts: facts)?.contains("Source missing") == true, "a kept job with no file says so")
        check(QueueRestore.keptProblem(withPictures(data.appendingPathComponent("remux-gone")), facts: facts) == QueueRestore.picturesGoneSentence, "a kept job with no pictures says so")

        // 12. D-401: a queued look-up job makes version 2; a job of an unknown kind never becomes a remux.
        let lookup = job(a, name: "a - library package", kind: "lookupTag")
        check(try versionWritten(waiting: [lookup]) == 2, "a look-up job makes version 2")
        check(try versionWritten(waiting: [one], review: [], putBack: [SavedPutBack(job: lookup, note: "x")]) == 2, "a put-back look-up job makes version 2")
        // D-469: a queued disc job makes version 2 too (an older build would run it as a remux), and it restores as a disc job.
        let disc = job(a, name: "disc-out.mkv", kind: "discSave")
        check(try versionWritten(waiting: [disc]) == 2, "a disc job makes version 2")
        check(try versionWritten(waiting: [one], putBack: [SavedPutBack(job: disc, note: "x")]) == 2, "a put-back disc job makes version 2")
        try store.save(waiting: [disc], running: nil)
        if case .loaded(let reread) = store.load() { check(reread.waiting.first?.kind == "discSave", "a disc job is read back as a disc job") }
        else { check(false, "the disc queue is read back") }
        // D-596: a Fix Streaming Layout job makes version 2, reads back with its file list, protects all its files in the clash rules,
        // and a changed or missing file does not block its restore (the worker judges each file again when it reaches it).
        var layout = job(a, name: "Films", kind: "layoutFix")
        layout.inputs = [facts.saved(a.path), facts.saved(b.path)]
        layout.metadataEdits = LayoutFix.request([a, b])
        check(try versionWritten(waiting: [layout]) == 2, "a layout job makes version 2")
        check(try versionWritten(waiting: [one], putBack: [SavedPutBack(job: layout, note: "x")]) == 2, "a put-back layout job makes version 2")
        try store.save(waiting: [layout], running: nil)
        if case .loaded(let reread) = store.load() {
            check(reread.waiting.first?.kind == "layoutFix" && reread.waiting.first == layout, "a layout job is read back whole")
            check(LayoutFix.files(inRequest: reread.waiting.first?.metadataEdits) == [a, b], "its file list reads back in order")
        } else { check(false, "the layout queue is read back") }
        let layoutFiles = QueueRestore.files(layout)
        check(layoutFiles.inputs == [a, b] && layoutFiles.removes == [a, b], "every file of a layout job is both read and replaced")
        check(QueueJobRules.clash(new: QueueFiles(inputs: [b]), existing: [layoutFiles]) == b, "a reader of its second file is refused")
        try Data("changed contents".utf8).write(to: b)
        check(QueueRestore.recheck(layout, facts: facts) == nil, "a changed file does not stop a layout job from running")
        let keptChanged = QueueRestore.settle(SavedQueue(version: 2, waiting: [layout], running: nil), facts: facts)
        check(keptChanged.waiting == [layout] && keptChanged.failed.isEmpty, "a layout job whose file changed is still waiting after a restore")
        try fm.removeItem(at: b)
        let keptGone = QueueRestore.settle(SavedQueue(version: 2, waiting: [layout], running: nil), facts: facts)
        check(keptGone.waiting == [layout] && keptGone.failed.isEmpty, "a layout job whose file has gone is still waiting after a restore")
        try Data("bbbbbb".utf8).write(to: b)
        let alien = job(a, name: "alien-out.mkv", kind: "somethingNew")
        let strange = QueueRestore.settle(SavedQueue(version: 2, waiting: [alien, two], running: alien), facts: facts)
        check(strange.waiting == [two], "an unknown kind does not wait")
        check(strange.failed.count == 2 && strange.failed.allSatisfy { $0.sentence == QueueRestore.unknownKindSentence && !$0.canPutBack },
              "an unknown kind, waiting or running, is a failed row with no Put Back")
        check(QueueRestore.keptProblem(alien, facts: facts) == QueueRestore.unknownKindSentence, "a kept job of an unknown kind says so")
        let packageFolder = data.appendingPathComponent("a - library package", isDirectory: true)
        check(QueueRestore.recheck(lookup, facts: facts) == nil, "a look-up job whose package folder is free may run")
        try fm.createDirectory(at: packageFolder, withIntermediateDirectories: true)
        check(QueueRestore.recheck(lookup, facts: facts)?.contains("already in the output folder") == true, "a look-up job fails when its package folder exists")
        try fm.removeItem(at: packageFolder)

        // 7. A write that cannot happen throws instead of replacing anything.
        let blocked = QueueStore(folder: URL(fileURLWithPath: "/dev/null/queue"))
        var threw = false
        do { try blocked.save(waiting: [], running: nil) } catch { threw = true }
        check(threw, "an impossible folder throws")

        // A job queued before the surround mix existed keeps the plain mix it was queued with (#793).
        let live = ["MEEDYA_DOWNMIX_STYLE": "surround", "OTHER": "live"]
        let older = OlderQueue.settings(["OTHER": "frozen"], live: live)
        check(older["MEEDYA_DOWNMIX_STYLE"] == "plain" && older["MEEDYA_DOWNMIX_BEFORE_CHOICE"] == "1" && older["OTHER"] == "frozen",
              "an older job's frozen settings get the plain mix")
        let oldest = OlderQueue.settings(nil, live: live)
        check(oldest["MEEDYA_DOWNMIX_STYLE"] == "plain" && oldest["OTHER"] == "live", "a job with no frozen settings gets it too")
        let current = ["MEEDYA_DOWNMIX_STYLE": "surround"]
        check(OlderQueue.settings(current, live: live) == current, "a job added now keeps its own choice")

        if failures == 0 { print("OK") } else { print("\(failures) failed"); exit(1) }
    }
}
