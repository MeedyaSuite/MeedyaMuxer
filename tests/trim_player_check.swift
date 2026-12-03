// Run the trim player's model without a window and check that no FFmpeg process is left behind.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/TrimPlayer.swift by test_trim_player.py.
// Arguments: two clips with silent sound, and a named pipe that no one writes to, so reading it never ends.
// With a fourth argument, "quit", it quits in the middle of playing and reading.

import AppKit

@main
struct TrimPlayerCheck {
    static var failed = false

    /// FFmpeg and ffprobe processes that are children of this check, and no others.
    static func helpers() -> [Int32] {
        let list = Process(), pipe = Pipe()
        list.executableURL = URL(fileURLWithPath: "/bin/ps")
        list.arguments = ["-A", "-o", "pid=,ppid=,comm="]
        list.standardOutput = pipe
        try! list.run()
        try? pipe.fileHandleForWriting.close()
        let text = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        list.waitUntilExit()
        return text.split(separator: "\n").compactMap { line in
            let fields = line.split(separator: " ", maxSplits: 2)
            guard fields.count == 3, Int32(fields[1]) == getpid(),
                  fields[2].hasSuffix("ffmpeg") || fields[2].hasSuffix("ffprobe") else { return nil }
            return Int32(fields[0])
        }
    }

    static func wait(_ seconds: Double) async { try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9)) }

    static func fail(_ message: String) {
        print("FAILED: \(message)")
        failed = true
    }

    /// Every helper must be gone shortly. Any left over is ended here, so a failing check leaves nothing behind.
    static func expectNone(_ step: String) async {
        var left = helpers()
        for _ in 0..<40 where !left.isEmpty {
            await wait(0.05)
            left = helpers()
        }
        if !left.isEmpty { fail("\(step): \(left.count) helper(s) still running") }
        left.forEach { kill($0, SIGKILL) }
    }

    @MainActor static func main() async {
        setvbuf(stdout, nil, _IOLBF, 0)
        let arguments = CommandLine.arguments
        let one = URL(fileURLWithPath: arguments[1]), two = URL(fileURLWithPath: arguments[2])
        let endless = URL(fileURLWithPath: arguments[3])
        let model = TrimModel()
        func shown(_ step: String) async {
            for _ in 0..<200 where model.picture == nil { await wait(0.05) }
            if model.picture == nil { fail("\(step): no picture was shown") }
        }

        if arguments.count > 4 && arguments[4] == "television" {
            // A television recording (transport stream): the first argument is one. It opens, lists its pictures
            // from the first picture on, and shows one.
            model.load(one)
            await shown("television recording")
            guard let timeline = model.timeline, timeline.count > 10 else { fail("no pictures were listed"); exit(1) }
            model.show(5)
            await wait(0.5)
            if abs(timeline.time(of: 0)) > 0.0005 { fail("the first picture is not at 0") }
            if model.picture == nil { fail("no picture at frame 5") }
            print("PICTURES \(timeline.count)")
            model.close()
            await expectNone("closing a television recording")
            print(failed ? "FAILED" : "PASSED")
            exit(failed ? 1 : 0)
        }

        if arguments.count > 4 {
            model.muted = false
            model.load(one)
            await shown("before quitting")
            model.togglePlay()
            let other = TrimModel()
            other.load(endless)
            await wait(1)
            let started = helpers()
            if started.count < 3 { fail("expected playback and a reading in progress, found \(started.count)") }
            HelperGroup.quit()
            // Nothing new may start once quitting has begun.
            TrimModel().load(endless)
            await wait(0.2)
            print("QUIT \(helpers().map(String.init).joined(separator: " "))")
            print("STARTED \(started.map(String.init).joined(separator: " "))")
            exit(failed ? 1 : 0)
        }

        for muted in [true, false] {
            let sound = muted ? "muted" : "with sound"
            model.muted = muted
            model.load(one)
            await shown("first load, \(sound)")
            model.togglePlay()
            await wait(1.5)
            if helpers().isEmpty { fail("playing \(sound) started no helper") }
            model.togglePlay()
            await expectNone("stop, \(sound)")
            // Stop at many different moments, including while the tools are still starting.
            for pause in 0..<20 {
                model.togglePlay()
                await wait(Double(pause) * 0.004)
                model.togglePlay()
            }
            await expectNone("repeated play and stop, \(sound)")
            model.togglePlay()
            await wait(1)
            model.load(two)
            await expectNone("switching clips while playing, \(sound)")
            await shown("after switching clips, \(sound)")
            model.togglePlay()
            await wait(1)
            model.close()
            await expectNone("closing while playing, \(sound)")
        }

        model.load(one)
        await shown("before switching during decoding")
        model.show(500)
        model.load(two)
        await wait(0.01)
        await shown("switching while a still picture was decoding")
        await expectNone("switching while a still picture was decoding")

        model.load(endless)
        await wait(0.5)
        if helpers().isEmpty { fail("reading the endless clip started no helper") }
        model.close()
        await expectNone("closing during a reading")

        model.load(endless)
        await wait(0.5)
        model.load(two)
        await shown("switching during a reading")
        await expectNone("switching during a reading")
        model.close()

        print(failed ? "FAILED" : "PASSED")
        exit(failed ? 1 : 0)
    }
}
