// Feeds a flood of worker output and hours of fake-clock progress through the real batcher, log and estimator, with no
// window, and checks that memory and update rates stay bounded and the numbers sensible (#310, D-146).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/OutputPump.swift, src/ProgressEstimate.swift, src/SettingsStore.swift and tests/memory_settings.swift
// by test_job_progress.py. Prints "FAIL ..." for each wrong answer, the numbers it measured, and "DONE".

// Why: a long join prints a very large amount of worker output. This check proves the app's batching, bounded log and
// estimator keep memory and update rates bounded no matter how much arrives (#310, D-146). It uses the real
// OutputBatcher, BoundedLog and ProgressEstimator on a fake clock; only memory is measured against the real process.
// Darwin gives the Mach calls used to read the process's memory size. Foundation gives String(format:).
import Darwin
import Foundation

// Program entry point.
@main
// Protects memory and update-rate limits under a flood of output, a six-hour run, a clock set back, a Mac that slept,
// and the rule that control lines (MEEDYA_...) are never dropped or reordered. Failure means the app could freeze or
// grow without limit on a long job, or lose a result line the app acts on.
struct ProgressFloodCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// The resident memory of this process, in bytes.
    // Asks the kernel (task_info with MACH_TASK_BASIC_INFO) for this process's resident memory; returns 0 if the call fails so the checks become lenient rather than crash.
    static func resident() -> Int {
        var info = mach_task_basic_info()
        // Size of the structure in 32-bit words, as task_info expects.
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
        // Hands the C API a pointer to the structure for the duration of the closure; rebinding the memory type matches the C signature.
        let result = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), $0, &count) }
        }
        return result == KERN_SUCCESS ? Int(info.resident_size) : 0
    }

    static func main() {
        let megabyte = 1_000_000
        // A million lines in a thousand seconds of fake time: one in ten is progress, one a step, the rest log.
        // Group 1: a million lines. The pool lets temporary objects be freed at the end so the memory measurement is not inflated.
        autoreleasepool {
            let batcher = OutputBatcher()
            var log = BoundedLog()
            var estimator = ProgressEstimator(now: 0)
            // Warm up, so that one-off allocations are not counted.
            // Warm-up: first allocations are one-off and must not count as growth.
            for number in 0..<20_000 { batcher.add("Checking packet \(number)") }
            _ = batcher.drain(now: 0, force: true)
            let before = resident()
            var batches = 0, delivered = 0, dropped = 0, last = 0.0, worst = 0, lastFraction = 0.0
            let total = 1_000_000
            for number in 0..<total {
                // A million lines over 1000 fake seconds.
                let clock = Double(number) / 1000
                // One line in ten is progress, one is a step report, one is a heartbeat; the rest are ordinary log lines.
                switch number % 10 {
                case 0: batcher.add("MEEDYA_PROGRESS=\(String(format: "%.4f", Double(number) / Double(total) * 0.99))")
                case 1: batcher.add("MEEDYA_STEP={\"step\":\"Checking the joined file\",\"kind\":\"read\",\"inner\":\(Double(number) / Double(total)),\"bytes\":1000000,\"left\":\(total - number),\"later\":[]}")
                case 2: batcher.add("MEEDYA_BEAT=1")
                default: batcher.add("Checking packet \(number) of a long file, with some words so the line has a real length")
                }
                // drain returns a batch only when enough time has passed since the last one (about 0.12 s), which is what limits the update rate.
                if let batch = batcher.drain(now: clock) {
                    batches += 1
                    delivered += batch.lines.count
                    dropped += batch.dropped
                    worst = max(worst, batch.lines.count)
                    for line in batch.lines { log.append(line + "\n") }
                    if batch.alive { estimator.alive(now: clock) }
                    // Progress value after the 16-character "MEEDYA_PROGRESS=" prefix.
                    if let line = batch.progress, let value = Double(line.dropFirst(16)) {
                        expect(value >= lastFraction, "progress went back at \(number)")
                        lastFraction = value
                        estimator.progress(value, now: clock)
                    }
                    last = clock
                }
            }
            let seconds = last
            let after = resident()
            // Numbers printed for a person to see; they are not asserted exactly.
            print("flood: \(total) lines, \(batches) updates in \(Int(seconds)) s, \(delivered) lines kept, \(dropped) left to the log file, "
                  + "memory \(before / megabyte) MB to \(after / megabyte) MB, log \(log.text.utf8.count) bytes, samples \(estimator.sampleCount)")
            // No more than one update per 0.12 s (plus a little slack)...
            expect(Double(batches) <= seconds / 0.12 + 5, "too many updates: \(batches)")
            // ...and not far fewer, so the display does keep up.
            expect(batches >= Int(seconds / 0.12) - 30, "too few updates: \(batches)")
            // A batch never carries more than 400 lines.
            expect(worst <= 400, "a batch held \(worst) lines")
            expect(log.text.utf8.count <= BoundedLog.limit, "the log in memory grew to \(log.text.utf8.count)")
            // The estimator's history stays within its capacity.
            expect(estimator.sampleCount <= 2 * ProgressEstimator.capacity + 4, "samples grew to \(estimator.sampleCount)")
            // Memory grew by under 30 MB.
            expect(after - before < 30 * megabyte, "memory grew by \((after - before) / megabyte) MB")
            expect(lastFraction > 0.98, "the last progress was \(lastFraction)")
        }

        // The same lines arriving a hundred times faster: still a few updates, and the plain lines are cut to a limit.
        // Group 2: the same million lines in a tenth of the fake time (100 times faster); updates stay limited and plain lines are cut.
        autoreleasepool {
            let batcher = OutputBatcher()
            let before = resident()
            var batches = 0, delivered = 0, dropped = 0, worst = 0, last = 0.0
            for number in 0..<1_000_000 {
                let clock = Double(number) / 100_000
                batcher.add(number % 10 == 0 ? "MEEDYA_PROGRESS=0.5" : "Checking packet \(number) of a long file, with some words so the line has a real length")
                if let batch = batcher.drain(now: clock) {
                    batches += 1; delivered += batch.lines.count; dropped += batch.dropped; worst = max(worst, batch.lines.count); last = clock
                }
            }
            let after = resident()
            print("fast flood: \(batches) updates in \(last) s, \(delivered) lines kept, \(dropped) left to the log file, memory \(before / megabyte) MB to \(after / megabyte) MB")
            expect(Double(batches) <= last / 0.12 + 5, "too many updates: \(batches)")
            // Most plain lines (over 800 000) must be dropped from the screen batch; they are still in the log file.
            expect(worst <= 400 && dropped > 800_000, "a fast flood was not cut: worst \(worst), dropped \(dropped)")
            expect(after - before < 30 * megabyte, "memory grew by \((after - before) / megabyte) MB")
        }

        // Six hours at eight updates a second, with a steady rate: bounded samples, steady countdown, no jumps.
        // Group 3: six hours at eight reports a second with a steady rate.
        autoreleasepool {
            var estimator = ProgressEstimator(now: 0)
            let before = resident()
            var previous = Double.infinity, jumps = 0, fraction = 0.0
            let hours = 6.0, step = 0.125
            var clock = 0.0
            while clock < hours * 3600 {
                clock += step
                let value = min(clock / (hours * 3600) * 0.99, 0.99)
                expect(value >= fraction, "progress went back")
                fraction = value
                estimator.progress(value, now: clock)
                // After two minutes the estimate should exist; it must be finite, not negative, and not jump up by more than 5 s.
                if clock > 120, case .remaining(let left) = estimator.timeLeft(now: clock) {
                    expect(left.isFinite && left >= 0, "the estimate was \(left)")
                    if left > previous + 5 { jumps += 1 }
                    previous = left
                }
            }
            let after = resident()
            print("six hours: \(Int(clock / step)) updates, samples \(estimator.sampleCount), memory \(before / megabyte) MB to \(after / megabyte) MB, jumps \(jumps)")
            expect(estimator.sampleCount <= 2 * ProgressEstimator.capacity + 4, "samples grew to \(estimator.sampleCount)")
            expect(jumps == 0, "the countdown jumped up \(jumps) times")
            expect(after - before < 20 * megabyte, "six hours grew memory by \((after - before) / megabyte) MB")
            // At the very end the time left is small.
            if case .remaining(let left) = estimator.timeLeft(now: clock) { expect(left < 120 + 3600 * 0.1, "left at the end: \(left)") }
        }

        // A clock that is set back, and a Mac that slept for eight hours: no crash, no negative time, and a recovery.
        // Group 4: the system clock set back, and a Mac asleep for eight hours.
        do {
            var estimator = ProgressEstimator(now: 1000)
            for second in 1...60 { estimator.progress(Double(second) * 0.005, now: 1000 + Double(second)) }
            // A "now" earlier than the start must not give a negative elapsed time.
            expect(estimator.elapsed(now: 500) >= 0, "elapsed went negative after the clock was set back")
            // A report stamped before the previous one (clock set back) is still accepted as progress.
            estimator.progress(0.31, now: 900)
            expect(estimator.fraction == 0.31, "progress ignored after a set-back clock")
            // Eight hours of silence is reported as a stall.
            if case .stalled = estimator.timeLeft(now: 1060 + 8 * 3600) {} else { expect(false, "eight hours of nothing is said") }
            // Work resumes after the sleep...
            estimator.progress(0.32, now: 1060 + 8 * 3600)
            for second in 1...40 { estimator.progress(0.32 + Double(second) * 0.005, now: 1060 + 8 * 3600 + Double(second)) }
            // ...and the estimate recovers to about 0.68 left at 0.5% a second (about 100 s).
            if case .remaining(let left) = estimator.timeLeft(now: 1100 + 8 * 3600) {
                expect(left > 80 && left < 110, "recovered estimate \(left)")
            } else { expect(false, "no estimate after waking") }
        }

        // The batcher keeps every line the app acts on, in order, however many plain lines surround them.
        // Group 5: control lines.
        do {
            let batcher = OutputBatcher()
            // 5000 plain lines, one control line, 5000 more plain lines, a second control line.
            for number in 0..<5000 { batcher.add("log \(number)") }
            batcher.add("MEEDYA_JOIN_CHECK={\"ready\":true}")
            for number in 0..<5000 { batcher.add("log \(number)") }
            batcher.add("MEEDYA_UNAGREED_LOSSES=token:[]")
            let batch = batcher.drain(now: 1)
            // Both control lines must survive, in their original order, however many plain lines were dropped.
            expect(batch?.lines.filter { $0.hasPrefix("MEEDYA_") } == ["MEEDYA_JOIN_CHECK={\"ready\":true}", "MEEDYA_UNAGREED_LOSSES=token:[]"],
                   "control lines were lost or reordered")
            expect((batch?.dropped ?? 0) > 9000, "dropped \(batch?.dropped ?? 0)")
            // A second drain 10 ms later must return nothing: the 0.12 s limit still applies.
            expect(batcher.drain(now: 1.01) == nil, "a second batch came too soon")
        }
        print("DONE")
        if failed { exit(1) }
    }
}
