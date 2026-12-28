// Run the trim player's model without a window and check that no FFmpeg process is left behind.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: test_trim_player.py compiles this file together with TrimPlayer.swift,
// ResizableSheet.swift and SettingsStore.swift using swiftc and runs the result. The program
// exits 0 after printing PASSED if every check held, and exits 1 after printing FAILED lines
// if not. Three modes follow from the arguments: the default full run, "television" and "quit".
// Built with src/apple/TrimPlayer.swift by test_trim_player.py.
// Arguments: two clips with silent sound, and a named pipe that no one writes to, so reading it never ends.
// With a fourth argument, "quit", it quits in the middle of playing and reading.

// AppKit provides Process, Pipe and the main-thread types the trim player model needs; no window is created.
import AppKit  // AppKit also supplies the main-thread types; no window is made

// Marks the type below as the program's entry point (its static async main() is run).
@main
/// The check program: drives TrimModel (the trim player's model) through play, stop, switch and
/// close steps, and after each step verifies that no ffmpeg or ffprobe child process of this
/// program is left running. A leftover means the player leaks processes.
struct TrimPlayerCheck {
    /// Set to true by fail(_:) so the final exit code reports any failure, while still running later steps.
    // Starts false; fail(_:) sets it so the exit code reports any failure.
    static var failed = false

    /// FFmpeg and ffprobe processes that are children of this check, and no others.
    /// - Returns: the process ids of ffmpeg and ffprobe processes whose parent is this program.
    /// The parent test keeps other users' ffmpeg processes out of the result, so the check cannot
    /// fail because of unrelated work. Runs /bin/ps once per call.
    static func helpers() -> [Int32] {
        // A Process object to run ps, and a Pipe to read what it prints.
        let list = Process(), pipe = Pipe()
        // Run the system ps program by absolute path.
        list.executableURL = URL(fileURLWithPath: "/bin/ps")
        // List all processes (-A), printing only process id, parent process id and command name, with no header (the = after each name).
        list.arguments = ["-A", "-o", "pid=,ppid=,comm="]
        // Send ps's output into the pipe.
        list.standardOutput = pipe
        // Start ps; try! crashes the check if ps cannot start, which is acceptable in a test.
        try! list.run()
        // Close this program's copy of the write end, so reading ends when ps exits (otherwise it would wait for ever); errors are ignored.
        try? pipe.fileHandleForWriting.close()
        // Read everything ps wrote and turn the bytes into text.
        let text = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        // Wait for ps to finish so it is not left as a zombie process.
        list.waitUntilExit()
        // Split into lines and map each to a process id or nil; compactMap drops the nils.
        return text.split(separator: "\n").compactMap { line in
            // Split at spaces into at most three parts: pid, parent pid and the rest (the command name).
            let fields = line.split(separator: " ", maxSplits: 2)
            // Keep a line only if it has three parts and its parent pid equals this program's pid (getpid())...
            guard fields.count == 3, Int32(fields[1]) == getpid(),
                  // ...and the program is ffmpeg or ffprobe; anything else is not a helper this check started.
                  fields[2].hasSuffix("ffmpeg") || fields[2].hasSuffix("ffprobe") else { return nil }
            // Return the process id as a number.
            return Int32(fields[0])
        }
    }

    /// Pauses without blocking the thread. Task.sleep takes nanoseconds, so seconds are multiplied by 1e9;
    /// if the sleep is cancelled the error is ignored.
    static func wait(_ seconds: Double) async { try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9)) }

    /// Records a failure: prints it and sets the flag, but lets the run continue so every problem is shown.
    static func fail(_ message: String) {
        // Print the reason for the parent test to show.
        print("FAILED: \(message)")
        // Remember that the final result must be a failure.
        failed = true
    }

    /// Every helper must be gone shortly. Any left over is ended here, so a failing check leaves nothing behind.
    /// Checks that every helper process is gone soon after a step, polling up to 2 seconds (40 times
    /// every 50 ms) because ending a process takes a moment.
    /// - Parameter step: the name of the step, used in the failure message.
    static func expectNone(_ step: String) async {
        // Processes still running right now.
        var left = helpers()
        // Poll up to 40 times, but only while something is left; the where clause stops the loop early once empty.
        for _ in 0..<40 where !left.isEmpty {
            // Wait 50 ms.
            await wait(0.05)
            // Look again.
            left = helpers()
        }
        // Anything still running after 2 s is a leak, so report which step caused it.
        if !left.isEmpty { fail("\(step): \(left.count) helper(s) still running") }
        // Force-end any survivors so a failed check does not leave processes running; $0 is each process id.
        left.forEach { kill($0, SIGKILL) }
    }

    /// The program's entry point, run on the main actor because TrimModel is main-actor bound.
    /// It picks one of three scenarios from the number of command-line arguments.
    @MainActor static func main() async {
        // Make standard output line-buffered so the parent test sees each line even if this program is killed.
        setvbuf(stdout, nil, _IOLBF, 0)
        // All command-line arguments; element 0 is the program's own path.
        let arguments = CommandLine.arguments
        // The first two arguments are the two real clips.
        let one = URL(fileURLWithPath: arguments[1]), two = URL(fileURLWithPath: arguments[2])
        // The third is the named pipe that never delivers data, standing in for a source that reads for ever.
        let endless = URL(fileURLWithPath: arguments[3])
        // The trim player's model under test, created without a window.
        let model = TrimModel()
        // Local helper: waits up to 10 seconds (200 times 50 ms) for the model to have a picture, and fails the step if none appears.
        /// Waits for the model to show a picture and fails the step if none appears in time.
        func shown(_ step: String) async {
            // Poll every 50 ms while there is no picture.
            for _ in 0..<200 where model.picture == nil { await wait(0.05) }
            // Still no picture after the wait: record the failure.
            if model.picture == nil { fail("\(step): no picture was shown") }
        }

        // Mode 1: the fourth argument is "television".
        if arguments.count > 4 && arguments[4] == "television" {
            // A television recording (transport stream): the first argument is one. It opens, lists its pictures
            // from the first picture on, and shows one.
            // Open the first argument (here a transport stream recording).
            model.load(one)
            // Wait for the first picture.
            await shown("television recording")
            // The recording must have produced a list of pictures (frames with their times) of more than 10 entries; otherwise fail and stop at once because the rest depends on it.
            guard let timeline = model.timeline, timeline.count > 10 else { fail("no pictures were listed"); exit(1) }
            // Ask for the picture at index 5.
            model.show(5)
            // Give the still picture half a second to decode.
            await wait(0.5)
            // The first listed picture must be at time 0 (within half a millisecond), so the timeline starts from the first picture.
            if abs(timeline.time(of: 0)) > 0.0005 { fail("the first picture is not at 0") }
            // A picture must be shown for index 5.
            if model.picture == nil { fail("no picture at frame 5") }
            // Report how many pictures were listed; the parent test expects 75 (3 seconds at 25 per second).
            print("PICTURES \(timeline.count)")
            // Close the model, which should end its helper processes.
            model.close()
            // Check none are left.
            await expectNone("closing a television recording")
            // Print the overall verdict the parent test looks for.
            print(failed ? "FAILED" : "PASSED")
            // Exit with status 1 on failure, otherwise 0.
            exit(failed ? 1 : 0)
        }

        // Mode 2: any other fourth argument (the test passes "quit") means quit in the middle of playing and reading.
        if arguments.count > 4 {
            // Play with sound, so the audio helper process also starts.
            model.muted = false
            // Open the first clip.
            model.load(one)
            // Wait for its first picture.
            await shown("before quitting")
            // Start playing: this starts the decoder helpers.
            model.togglePlay()
            // A second model, to read the endless source at the same time.
            let other = TrimModel()
            // Start reading the pipe, which never ends, so a reading helper stays running.
            other.load(endless)
            // Let everything get going for a second.
            await wait(1)
            // Remember the helper processes that are running now.
            let started = helpers()
            // At least three should run (picture, sound and the reading); fewer means the scenario is not testing what it should.
            if started.count < 3 { fail("expected playback and a reading in progress, found \(started.count)") }
            // Call the player's app-quit routine, which must end every helper.
            HelperGroup.quit()
            // Try to start new work after quitting; the helper group must refuse it.
            // Nothing new may start once quitting has begun.
            // Create a throwaway model and open the pipe.
            TrimModel().load(endless)
            // Give any wrongly started helper time to appear.
            await wait(0.2)
            // Print the ids still running after quitting; the parent test requires this list to be empty.
            print("QUIT \(helpers().map(String.init).joined(separator: " "))")
            // Print the ids that were started, so the parent test can check none of them is still alive.
            print("STARTED \(started.map(String.init).joined(separator: " "))")
            // Exit with status 1 on failure, otherwise 0; the parent test reads the QUIT and STARTED lines above.
            exit(failed ? 1 : 0)
        }

        // Mode 3 (the default): run the whole set of steps twice, muted and with sound.
        for muted in [true, false] {
            // A label for failure messages.
            let sound = muted ? "muted" : "with sound"
            // Apply the sound setting.
            model.muted = muted
            // Open the first clip.
            model.load(one)
            // Wait for the first picture.
            await shown("first load, \(sound)")
            // Start playing.
            model.togglePlay()
            // Let it play for 1.5 seconds.
            await wait(1.5)
            // Playing must have started at least one helper, or the later checks prove nothing.
            if helpers().isEmpty { fail("playing \(sound) started no helper") }
            // Stop playing.
            model.togglePlay()
            // Stopping must end all helpers.
            await expectNone("stop, \(sound)")
            // Next: toggle play and stop again at 20 different delays, from 0 to 76 ms, including while helpers are still starting.
            // Stop at many different moments, including while the tools are still starting.
            // Twenty rounds.
            for pause in 0..<20 {
                // Start.
                model.togglePlay()
                // Wait 0, 4, 8 ... 76 ms (pause times 4 ms).
                await wait(Double(pause) * 0.004)
                // Stop quickly.
                model.togglePlay()
            }
            // After all of that, no helper may remain.
            await expectNone("repeated play and stop, \(sound)")
            // Start playing again.
            model.togglePlay()
            // Play for a second.
            await wait(1)
            // Switch to the second clip while playing.
            model.load(two)
            // The first clip's helpers must be ended by the switch.
            await expectNone("switching clips while playing, \(sound)")
            // The new clip must show a picture.
            await shown("after switching clips, \(sound)")
            // Play the second clip.
            model.togglePlay()
            // For a second.
            await wait(1)
            // Close while playing.
            model.close()
            // Closing must end every helper.
            await expectNone("closing while playing, \(sound)")
        }

        // After the loop: open the first clip again...
        model.load(one)
        // ...wait for its picture...
        await shown("before switching during decoding")
        // ...ask for the picture at index 500, which starts a slow still-picture decode...
        model.show(500)
        // ...and immediately switch clips mid-decode.
        model.load(two)
        // Wait only 10 ms, so the decode is still running.
        await wait(0.01)
        // The new clip must still show a picture.
        await shown("switching while a still picture was decoding")
        // The abandoned decode's helper must be ended.
        await expectNone("switching while a still picture was decoding")

        // Now open the never-ending pipe...
        model.load(endless)
        // ...give it half a second...
        await wait(0.5)
        // ...a reading helper must be running...
        if helpers().isEmpty { fail("reading the endless clip started no helper") }
        // ...and closing must end it, even though it is blocked waiting for data.
        model.close()
        // Check nothing is left.
        await expectNone("closing during a reading")

        // Open the pipe again...
        model.load(endless)
        // ...let the reading start...
        await wait(0.5)
        // ...then switch to a real clip while the reading is in progress.
        model.load(two)
        // The new clip must show a picture.
        await shown("switching during a reading")
        // The blocked reading must have been ended by the switch.
        await expectNone("switching during a reading")
        // Close the last model.
        model.close()

        // Print the overall verdict.
        print(failed ? "FAILED" : "PASSED")
        // Exit with the matching status.
        exit(failed ? 1 : 0)
    }
}
