// Feeds a flood of worker output and hours of fake-clock progress through the real batcher, log and estimator, with no
// window, and checks that memory and update rates stay bounded and the numbers sensible (#310, D-146).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/OutputPump.swift, src/ProgressEstimate.swift, src/SettingsStore.swift and tests/memory_settings.swift
// by test_job_progress.py. Prints "FAIL ..." for each wrong answer, the numbers it measured, and "DONE".

import Darwin
import Foundation

@main
struct ProgressFloodCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// The resident memory of this process, in bytes.
    static func resident() -> Int {
        var info = mach_task_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
        let result = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), $0, &count) }
        }
        return result == KERN_SUCCESS ? Int(info.resident_size) : 0
    }

    static func main() {
        let megabyte = 1_000_000
        // A million lines in a thousand seconds of fake time: one in ten is progress, one a step, the rest log.
        autoreleasepool {
            let batcher = OutputBatcher()
            var log = BoundedLog()
            var estimator = ProgressEstimator(now: 0)
            // Warm up, so that one-off allocations are not counted.
            for number in 0..<20_000 { batcher.add("Checking packet \(number)") }
            _ = batcher.drain(now: 0, force: true)
            let before = resident()
            var batches = 0, delivered = 0, dropped = 0, last = 0.0, worst = 0, lastFraction = 0.0
            let total = 1_000_000
            for number in 0..<total {
                let clock = Double(number) / 1000
                switch number % 10 {
                case 0: batcher.add("MEEDYA_PROGRESS=\(String(format: "%.4f", Double(number) / Double(total) * 0.99))")
                case 1: batcher.add("MEEDYA_STEP={\"step\":\"Checking the joined file\",\"kind\":\"read\",\"inner\":\(Double(number) / Double(total)),\"bytes\":1000000,\"left\":\(total - number),\"later\":[]}")
                case 2: batcher.add("MEEDYA_BEAT=1")
                default: batcher.add("Checking packet \(number) of a long file, with some words so the line has a real length")
                }
                if let batch = batcher.drain(now: clock) {
                    batches += 1
                    delivered += batch.lines.count
                    dropped += batch.dropped
                    worst = max(worst, batch.lines.count)
                    for line in batch.lines { log.append(line + "\n") }
                    if batch.alive { estimator.alive(now: clock) }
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
            print("flood: \(total) lines, \(batches) updates in \(Int(seconds)) s, \(delivered) lines kept, \(dropped) left to the log file, "
                  + "memory \(before / megabyte) MB to \(after / megabyte) MB, log \(log.text.utf8.count) bytes, samples \(estimator.sampleCount)")
            expect(Double(batches) <= seconds / 0.12 + 5, "too many updates: \(batches)")
            expect(batches >= Int(seconds / 0.12) - 30, "too few updates: \(batches)")
            expect(worst <= 400, "a batch held \(worst) lines")
            expect(log.text.utf8.count <= BoundedLog.limit, "the log in memory grew to \(log.text.utf8.count)")
            expect(estimator.sampleCount <= 2 * ProgressEstimator.capacity + 4, "samples grew to \(estimator.sampleCount)")
            expect(after - before < 30 * megabyte, "memory grew by \((after - before) / megabyte) MB")
            expect(lastFraction > 0.98, "the last progress was \(lastFraction)")
        }

        // The same lines arriving a hundred times faster: still a few updates, and the plain lines are cut to a limit.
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
            expect(worst <= 400 && dropped > 800_000, "a fast flood was not cut: worst \(worst), dropped \(dropped)")
            expect(after - before < 30 * megabyte, "memory grew by \((after - before) / megabyte) MB")
        }

        // Six hours at eight updates a second, with a steady rate: bounded samples, steady countdown, no jumps.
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
            if case .remaining(let left) = estimator.timeLeft(now: clock) { expect(left < 120 + 3600 * 0.1, "left at the end: \(left)") }
        }

        // A clock that is set back, and a Mac that slept for eight hours: no crash, no negative time, and a recovery.
        do {
            var estimator = ProgressEstimator(now: 1000)
            for second in 1...60 { estimator.progress(Double(second) * 0.005, now: 1000 + Double(second)) }
            expect(estimator.elapsed(now: 500) >= 0, "elapsed went negative after the clock was set back")
            estimator.progress(0.31, now: 900)
            expect(estimator.fraction == 0.31, "progress ignored after a set-back clock")
            if case .stalled = estimator.timeLeft(now: 1060 + 8 * 3600) {} else { expect(false, "eight hours of nothing is said") }
            estimator.progress(0.32, now: 1060 + 8 * 3600)
            for second in 1...40 { estimator.progress(0.32 + Double(second) * 0.005, now: 1060 + 8 * 3600 + Double(second)) }
            if case .remaining(let left) = estimator.timeLeft(now: 1100 + 8 * 3600) {
                expect(left > 80 && left < 110, "recovered estimate \(left)")
            } else { expect(false, "no estimate after waking") }
        }

        // The batcher keeps every line the app acts on, in order, however many plain lines surround them.
        do {
            let batcher = OutputBatcher()
            for number in 0..<5000 { batcher.add("log \(number)") }
            batcher.add("MEEDYA_JOIN_CHECK={\"ready\":true}")
            for number in 0..<5000 { batcher.add("log \(number)") }
            batcher.add("MEEDYA_UNAGREED_LOSSES=token:[]")
            let batch = batcher.drain(now: 1)
            expect(batch?.lines.filter { $0.hasPrefix("MEEDYA_") } == ["MEEDYA_JOIN_CHECK={\"ready\":true}", "MEEDYA_UNAGREED_LOSSES=token:[]"],
                   "control lines were lost or reordered")
            expect((batch?.dropped ?? 0) > 9000, "dropped \(batch?.dropped ?? 0)")
            expect(batcher.drain(now: 1.01) == nil, "a second batch came too soon")
        }
        print("DONE")
        if failed { exit(1) }
    }
}
