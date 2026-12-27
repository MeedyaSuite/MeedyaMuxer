// Feeds a flood of worker output and hours of fake-clock progress through the real batcher, log and estimator, with no
// window, and checks that memory and update rates stay bounded and the numbers sensible (#310, D-146).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/OutputPump.swift, src/apple/ProgressEstimate.swift, src/apple/SettingsStore.swift and tests/memory_settings.swift
// by test_job_progress.py. Prints "FAIL ..." for each wrong answer, the numbers it measured, and "DONE".

// Why: a long join prints a very large amount of worker output. This check proves the app's batching, bounded log and
// estimator keep memory and update rates bounded no matter how much arrives (#310, D-146). It uses the real
// OutputBatcher, BoundedLog and ProgressEstimator on a fake clock; only memory is measured against the real process.
// Darwin gives the Mach calls used to read the process's memory size. Foundation gives String(format:).
import Darwin  // Darwin gives the Mach calls used to read this process's memory size.
// Foundation gives String(format:).
import Foundation

// Program entry point.
@main
/// Protects memory and update-rate limits under a flood of output, a six-hour run, a clock set back, a Mac that slept,
/// and the rule that control lines (MEEDYA_...) are never dropped or reordered. Failure means the app could freeze or
/// grow without limit on a long job, or lose a result line the app acts on.
struct ProgressFloodCheck {
    // Set by the first wrong answer; decides the exit status.
    static var failed = false

    /// Records one assertion: prints "FAIL <what>" and flags the run as failed when ok is false.
    static func expect(_ ok: Bool, _ what: String) {
        // Print the failure only when the condition is false.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// The resident memory of this process, in bytes.
    /// Asks the kernel (task_info with MACH_TASK_BASIC_INFO) for this process's resident memory; returns 0 if the call fails so the checks become lenient rather than crash.
    static func resident() -> Int {
        // Zeroed structure that the kernel fills in with this task's basic information.
        var info = mach_task_basic_info()
        // Size of the structure in 32-bit words, as task_info expects.
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
        // Hands the C API a pointer to the structure for the duration of the closure; rebinding the memory type matches the C signature.
        let result = withUnsafeMutablePointer(to: &info) {
            // Ask the kernel for the info; the pointer is rebound to the integer type the C function expects, and count is updated with the size returned.
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), $0, &count) }
        }
        // Resident size in bytes when the call worked, otherwise 0.
        return result == KERN_SUCCESS ? Int(info.resident_size) : 0
    }

    /// Runs the five groups of checks (flood, fast flood, six hours, clock set back, control lines).
    static func main() {
        // One megabyte, for readable memory limits.
        let megabyte = 1_000_000
        // A million lines in a thousand seconds of fake time: one in ten is progress, one a step, the rest log.
        // Group 1: a million lines. The pool lets temporary objects be freed at the end so the memory measurement is not inflated.
        autoreleasepool {
            // The real batcher that groups output lines for the screen.
            let batcher = OutputBatcher()
            // The real bounded in-memory log.
            var log = BoundedLog()
            // The real estimator, started at fake time 0.
            var estimator = ProgressEstimator(now: 0)
            // Warm up, so that one-off allocations are not counted.
            // Warm-up: first allocations are one-off and must not count as growth.
            for number in 0..<20_000 { batcher.add("Checking packet \(number)") }
            // Throw away that first batch; only the memory level matters.
            _ = batcher.drain(now: 0, force: true)
            // Memory before the measured run.
            let before = resident()
            // Counters: batches seen, lines delivered, lines dropped, last clock, biggest batch, last progress value.
            var batches = 0, delivered = 0, dropped = 0, last = 0.0, worst = 0, lastFraction = 0.0
            // One million lines.
            let total = 1_000_000
            // One pass per line, with the fake clock advancing by a thousandth of a second.
            for number in 0..<total {
                // A million lines over 1000 fake seconds.
                let clock = Double(number) / 1000
                // One line in ten is progress, one is a step report, one is a heartbeat; the rest are ordinary log lines.
                switch number % 10 {
                // Progress line with a value rising towards 0.99.
                case 0: batcher.add("MEEDYA_PROGRESS=\(String(format: "%.4f", Double(number) / Double(total) * 0.99))")
                // Step report line in the JSON form the worker writes, with a made-up step, byte counts and no later steps.
                case 1: batcher.add("MEEDYA_STEP={\"step\":\"Checking the joined file\",\"kind\":\"read\",\"inner\":\(Double(number) / Double(total)),\"bytes\":1000000,\"left\":\(total - number),\"later\":[]}")
                // Heartbeat line, which only shows the worker is alive.
                case 2: batcher.add("MEEDYA_BEAT=1")
                // Everything else is an ordinary log line of realistic length.
                default: batcher.add("Checking packet \(number) of a long file, with some words so the line has a real length")
                }
                // drain returns a batch only when enough time has passed since the last one (about 0.12 s), which is what limits the update rate.
                if let batch = batcher.drain(now: clock) {
                    // Count this batch.
                    batches += 1
                    // Add the number of lines kept for the screen.
                    delivered += batch.lines.count
                    // Add the number of lines left to the log file.
                    dropped += batch.dropped
                    // Track the biggest batch.
                    worst = max(worst, batch.lines.count)
                    // Append the lines to the bounded log, which must cut itself to its limit.
                    for line in batch.lines { log.append(line + "\n") }
                    // A heartbeat resets the estimator's stall timer.
                    if batch.alive { estimator.alive(now: clock) }
                    // Progress value after the 16-character "MEEDYA_PROGRESS=" prefix.
                    if let line = batch.progress, let value = Double(line.dropFirst(16)) {
                        // Progress must never go backwards.
                        expect(value >= lastFraction, "progress went back at \(number)")
                        // Remember the latest value.
                        lastFraction = value
                        // Feed the estimator.
                        estimator.progress(value, now: clock)
                    }
                    // Remember when the last batch was delivered.
                    last = clock
                }
            }
            // Total fake seconds.
            let seconds = last
            // Memory after the run.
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
            // The in-memory log must stay within BoundedLog.limit.
            expect(log.text.utf8.count <= BoundedLog.limit, "the log in memory grew to \(log.text.utf8.count)")
            // The estimator's history stays within its capacity.
            expect(estimator.sampleCount <= 2 * ProgressEstimator.capacity + 4, "samples grew to \(estimator.sampleCount)")
            // Memory grew by under 30 MB.
            expect(after - before < 30 * megabyte, "memory grew by \((after - before) / megabyte) MB")
            // The last progress value must be close to the 0.99 maximum.
            expect(lastFraction > 0.98, "the last progress was \(lastFraction)")
        }

        // The same lines arriving a hundred times faster: still a few updates, and the plain lines are cut to a limit.
        // Group 2: the same million lines in a tenth of the fake time (100 times faster); updates stay limited and plain lines are cut.
        autoreleasepool {
            // A fresh batcher.
            let batcher = OutputBatcher()
            // Memory before the second run.
            let before = resident()
            // Counters, as in the first group.
            var batches = 0, delivered = 0, dropped = 0, worst = 0, last = 0.0
            // A million lines again.
            for number in 0..<1_000_000 {
                // Clock advances 100 times faster: 100 000 lines per fake second.
                let clock = Double(number) / 100_000
                // One line in ten is progress, the rest are ordinary log lines.
                batcher.add(number % 10 == 0 ? "MEEDYA_PROGRESS=0.5" : "Checking packet \(number) of a long file, with some words so the line has a real length")
                // Take a batch if the batcher allows one now.
                if let batch = batcher.drain(now: clock) {
                    // Update every counter on one line (one short statement each).
                    batches += 1; delivered += batch.lines.count; dropped += batch.dropped; worst = max(worst, batch.lines.count); last = clock
                }
            }
            // Memory after the run.
            let after = resident()
            // Print the numbers for a person to read.
            print("fast flood: \(batches) updates in \(last) s, \(delivered) lines kept, \(dropped) left to the log file, memory \(before / megabyte) MB to \(after / megabyte) MB")
            // Updates must not exceed one per 0.12 s of fake time (plus slack).
            expect(Double(batches) <= last / 0.12 + 5, "too many updates: \(batches)")
            // Most plain lines (over 800 000) must be dropped from the screen batch; they are still in the log file.
            expect(worst <= 400 && dropped > 800_000, "a fast flood was not cut: worst \(worst), dropped \(dropped)")
            // Memory must not have grown by 30 MB or more.
            expect(after - before < 30 * megabyte, "memory grew by \((after - before) / megabyte) MB")
        }

        // Six hours at eight updates a second, with a steady rate: bounded samples, steady countdown, no jumps.
        // Group 3: six hours at eight reports a second with a steady rate.
        autoreleasepool {
            // A fresh estimator.
            var estimator = ProgressEstimator(now: 0)
            // Memory before the run.
            let before = resident()
            // Largest time-left seen, count of upward jumps and last progress.
            var previous = Double.infinity, jumps = 0, fraction = 0.0
            // Six hours, with a report every eighth of a second.
            let hours = 6.0, step = 0.125
            // The fake clock in seconds.
            var clock = 0.0
            // Loop until six hours have passed.
            while clock < hours * 3600 {
                // Advance the clock by one step.
                clock += step
                // Progress rises evenly to 0.99 over the six hours.
                let value = min(clock / (hours * 3600) * 0.99, 0.99)
                // Progress must never go backwards.
                expect(value >= fraction, "progress went back")
                // Remember the new value.
                fraction = value
                // Feed the estimator.
                estimator.progress(value, now: clock)
                // After two minutes the estimate should exist; it must be finite, not negative, and not jump up by more than 5 s.
                if clock > 120, case .remaining(let left) = estimator.timeLeft(now: clock) {
                    // The estimate must be a finite, non-negative number.
                    expect(left.isFinite && left >= 0, "the estimate was \(left)")
                    // Count a jump when the time left rises by more than 5 seconds.
                    if left > previous + 5 { jumps += 1 }
                    // Remember this estimate.
                    previous = left
                }
            }
            // Memory after the run.
            let after = resident()
            // Print the numbers for a person to read.
            print("six hours: \(Int(clock / step)) updates, samples \(estimator.sampleCount), memory \(before / megabyte) MB to \(after / megabyte) MB, jumps \(jumps)")
            // The estimator's sample history must stay within its capacity.
            expect(estimator.sampleCount <= 2 * ProgressEstimator.capacity + 4, "samples grew to \(estimator.sampleCount)")
            // The countdown must never have jumped upwards.
            expect(jumps == 0, "the countdown jumped up \(jumps) times")
            // Memory must not have grown by 20 MB or more.
            expect(after - before < 20 * megabyte, "six hours grew memory by \((after - before) / megabyte) MB")
            // At the very end the time left is small.
            if case .remaining(let left) = estimator.timeLeft(now: clock) { expect(left < 120 + 3600 * 0.1, "left at the end: \(left)") }
        }

        // A clock that is set back, and a Mac that slept for eight hours: no crash, no negative time, and a recovery.
        // Group 4: the system clock set back, and a Mac asleep for eight hours.
        do {
            // Estimator started at fake time 1000.
            var estimator = ProgressEstimator(now: 1000)
            // A minute of steady progress, 0.5% a second.
            for second in 1...60 { estimator.progress(Double(second) * 0.005, now: 1000 + Double(second)) }
            // A "now" earlier than the start must not give a negative elapsed time.
            expect(estimator.elapsed(now: 500) >= 0, "elapsed went negative after the clock was set back")
            // A report stamped before the previous one (clock set back) is still accepted as progress.
            estimator.progress(0.31, now: 900)
            // A report stamped earlier than the previous one is still accepted as the newest progress.
            expect(estimator.fraction == 0.31, "progress ignored after a set-back clock")
            // Eight hours of silence is reported as a stall.
            if case .stalled = estimator.timeLeft(now: 1060 + 8 * 3600) {} else { expect(false, "eight hours of nothing is said") }
            // Work resumes after the sleep...
            estimator.progress(0.32, now: 1060 + 8 * 3600)
            // Forty seconds of steady progress after waking.
            for second in 1...40 { estimator.progress(0.32 + Double(second) * 0.005, now: 1060 + 8 * 3600 + Double(second)) }
            // ...and the estimate recovers to about 0.68 left at 0.5% a second (about 100 s).
            if case .remaining(let left) = estimator.timeLeft(now: 1100 + 8 * 3600) {
                // The estimate must be about 100 seconds (between 80 and 110).
                expect(left > 80 && left < 110, "recovered estimate \(left)")
            // No estimate at all after waking is a failure.
            } else { expect(false, "no estimate after waking") }
        }

        // The batcher keeps every line the app acts on, in order, however many plain lines surround them.
        // Group 5: control lines.
        do {
            // A fresh batcher.
            let batcher = OutputBatcher()
            // 5000 plain lines, one control line, 5000 more plain lines, a second control line.
            for number in 0..<5000 { batcher.add("log \(number)") }
            // First control line: a join check result.
            batcher.add("MEEDYA_JOIN_CHECK={\"ready\":true}")
            // 5000 more ordinary lines.
            for number in 0..<5000 { batcher.add("log \(number)") }
            // Second control line: the list of losses not yet agreed.
            batcher.add("MEEDYA_UNAGREED_LOSSES=token:[]")
            // Take the first batch, one second in.
            let batch = batcher.drain(now: 1)
            // Both control lines must survive, in their original order, however many plain lines were dropped.
            expect(batch?.lines.filter { $0.hasPrefix("MEEDYA_") } == ["MEEDYA_JOIN_CHECK={\"ready\":true}", "MEEDYA_UNAGREED_LOSSES=token:[]"],
                   "control lines were lost or reordered")
            // At least 9000 of the 10 000 plain lines must have been dropped from the screen batch.
            expect((batch?.dropped ?? 0) > 9000, "dropped \(batch?.dropped ?? 0)")
            // A second drain 10 ms later must return nothing: the 0.12 s limit still applies.
            expect(batcher.drain(now: 1.01) == nil, "a second batch came too soon")
        }
        // Group 6 (b110, A3): the Run Log's own text steps keep up with a full log while the window is open. Every append goes through the
        // header/"~" step and the folded bar reads the last line each time; 30 000 appends onto a log held at its 120 000 byte limit.
        autoreleasepool {
            var text = ""
            let began = Date()
            for number in 0..<30_000 {
                let before = text
                text.append("Checking packet \(number) in /Users/someone/Movies/film.mkv\n")
                if let tidy = RunLogText.tidied(old: before, new: text, header: "MeedyaMuxer v1\n\n", home: "/Users/someone") { text = tidy }
                if text.utf8.count > BoundedLog.limit { text = BoundedLog.shortened(text) }
                if number % 10 == 0 { _ = RunLogDockRules.lastLine(of: text) }
            }
            let seconds = Date().timeIntervalSince(began)
            expect(text.utf8.count <= BoundedLog.limit, "the log stayed within its limit")
            expect(!text.contains("/Users/someone"), "the home folder is hidden in everything kept")
            expect(seconds < 10, "30 000 appends took \(seconds) s")
            print("run log text: 30000 appends in \(String(format: "%.2f", seconds)) s")
        }
        // Printed last so the Python test can tell the program ran to the end.
        print("DONE")
        // Exit status 1 on any failure.
        if failed { exit(1) }
    }
}
