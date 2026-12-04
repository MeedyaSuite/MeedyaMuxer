// Runs the sizing rules of src/ResizableSheet.swift without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/ResizableSheet.swift by test_resizable_sheets.py. Prints "FAIL ..." for each wrong answer and "DONE" at the end.

import AppKit

@main
struct SheetSizeCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() {
        let big = CGSize(width: 2560, height: 1415), laptop = CGSize(width: 1440, height: 875), tiny = CGSize(width: 900, height: 600)
        let minimum = CGSize(width: 1000, height: 760)
        let defaults = MemorySettings()

        // About 80% of the screen, up to the largest size, never below the old size.
        let wide = SheetSizing.share(0.8, of: big, largest: CGSize(width: 2800, height: 1700), floor: CGSize(width: 1100, height: 760))
        expect(wide == CGSize(width: 2048, height: 1132), "share on a large display is \(wide)")
        let huge4k = SheetSizing.share(0.8, of: CGSize(width: 3840, height: 2160), largest: CGSize(width: 2800, height: 1700), floor: CGSize(width: 1100, height: 760))
        expect(huge4k == CGSize(width: 2800, height: 1700), "share on a 4K display is \(huge4k)")
        let small = SheetSizing.share(0.8, of: laptop, largest: CGSize(width: 2800, height: 1700), floor: CGSize(width: 1100, height: 760))
        expect(small == CGSize(width: 1152, height: 760), "share on a laptop is \(small)")

        // The opening size never leaves the screen, and the minimum gives way on a screen that cannot hold it.
        let fitted = SheetSizing.fit(CGSize(width: 3000, height: 2000), minimum: minimum, on: laptop)
        expect(fitted == CGSize(width: 1416, height: 851), "too big is cut to the screen, got \(fitted)")
        let low = SheetSizing.fit(CGSize(width: 10, height: 10), minimum: minimum, on: big)
        expect(low == minimum, "too small is raised to the minimum, got \(low)")
        let cramped = SheetSizing.fit(CGSize(width: 1100, height: 760), minimum: minimum, on: tiny)
        expect(cramped == CGSize(width: 876, height: 576), "on a tiny screen the window fits it, got \(cramped)")
        expect(SheetSizing.minimum(minimum, on: tiny) == CGSize(width: 876, height: 576), "minimum on a tiny screen")
        expect(SheetSizing.minimum(minimum, on: big) == minimum, "minimum on a large screen is unchanged")

        // Remembering: saved sizes are used again, bad ones are ignored.
        expect(SheetSizing.remembered("a", defaults: defaults) == nil, "nothing saved yet")
        SheetSizing.remember(CGSize(width: 1300.4, height: 900), as: "a", defaults: defaults)
        expect(SheetSizing.remembered("a", defaults: defaults) == CGSize(width: 1300, height: 900), "saved size comes back rounded")
        defaults.set([0.0, 50.0], forKey: SheetSizing.key("b"))
        expect(SheetSizing.remembered("b", defaults: defaults) == nil, "a zero width is ignored")
        defaults.set(["x"], forKey: SheetSizing.key("c"))
        expect(SheetSizing.remembered("c", defaults: defaults) == nil, "a wrong shape is ignored")
        defaults.set([Double.nan, 50.0], forKey: SheetSizing.key("d"))
        expect(SheetSizing.remembered("d", defaults: defaults) == nil, "not-a-number is ignored")
        SheetSizing.remember(CGSize(width: -5, height: 10), as: "e", defaults: defaults)
        expect(SheetSizing.remembered("e", defaults: defaults) == nil, "a negative size is not saved")

        // The opening size: remembered first (and cut to this screen), then the share, then the ideal, else the content decides.
        let cap = CGSize(width: 2800, height: 1700)
        let saved = SheetSizing.start(name: "a", minimum: minimum, ideal: nil, share: 0.8, largest: cap, on: big, defaults: defaults)
        expect(saved == CGSize(width: 1300, height: 900), "remembered size wins, got \(String(describing: saved))")
        let onLaptop = SheetSizing.start(name: "a", minimum: minimum, ideal: nil, share: nil, largest: cap, on: CGSize(width: 1200, height: 800), defaults: defaults)
        expect(onLaptop == CGSize(width: 1176, height: 776), "remembered size is cut to a smaller screen, got \(String(describing: onLaptop))")
        let fresh = SheetSizing.start(name: "new", minimum: minimum, ideal: CGSize(width: 1100, height: 760), share: 0.8, largest: cap, on: big, defaults: defaults)
        expect(fresh == wide, "share is used when nothing is saved")
        let ideal = SheetSizing.start(name: "new", minimum: CGSize(width: 720, height: 600), ideal: CGSize(width: 900, height: 720), share: nil, largest: cap, on: big, defaults: defaults)
        expect(ideal == CGSize(width: 900, height: 720), "ideal is used without a share")
        let none = SheetSizing.start(name: "new", minimum: CGSize(width: 440, height: 320), ideal: nil, share: nil, largest: cap, on: big, defaults: defaults)
        expect(none == nil, "no size asked for leaves it to the content")

        // The three sheets that ask for no opening size (black bars, file options, bulk changes) open at their minimum, which on
        // every screen the reviewer measured is within the screen's limit, so the content never decides the opening size.
        let screens = [CGSize(width: 1280, height: 632), CGSize(width: 1280, height: 695), CGSize(width: 1440, height: 800),
                       CGSize(width: 1440, height: 875), CGSize(width: 1024, height: 743)]
        let plain = [("blackBars", CGSize(width: 780, height: 560)), ("fileOptions", CGSize(width: 560, height: 680)),
                     ("bulk", CGSize(width: 440, height: 320))]
        for screen in screens {
            let room = SheetSizing.largest(on: screen)
            for (label, wanted) in plain {
                let opens = SheetSizing.start(name: "none-\(label)", minimum: wanted, ideal: nil, share: nil, largest: cap, on: screen, defaults: defaults)
                    ?? SheetSizing.minimum(wanted, on: screen)
                expect(opens.width <= room.width && opens.height <= room.height, "\(label) opens at \(opens) on \(screen), more than \(room)")
            }
        }

        // Placing a window: inside the visible area, top-left kept when possible, never taller or wider than the area.
        let area = CGRect(x: 0, y: 25, width: 1440, height: 800)
        let fine = CGRect(x: 100, y: 100, width: 900, height: 700)
        expect(SheetSizing.place(fine, in: area) == fine, "a window already inside stays where it is")
        let lifted = SheetSizing.place(CGRect(x: 100, y: -200, width: 900, height: 700), in: area)
        expect(lifted == CGRect(x: 100, y: 25, width: 900, height: 700), "a window below the screen bottom is lifted, got \(lifted)")
        let right = SheetSizing.place(CGRect(x: 1300, y: 100, width: 900, height: 700), in: area)
        expect(right == CGRect(x: 540, y: 100, width: 900, height: 700), "a window past the right edge is moved left, got \(right)")
        let above = SheetSizing.place(CGRect(x: 100, y: 500, width: 900, height: 700), in: area)
        expect(above.maxY == area.maxY, "a window above the top is lowered, got \(above)")
        let huge = SheetSizing.place(CGRect(x: 100, y: 0, width: 4000, height: 3000), in: area)
        expect(huge.width == 1416 && huge.height == 776 && huge.minX >= 0 && huge.minY >= 25 && huge.maxY <= 825, "a huge window is cut and placed, got \(huge)")

        print(failed ? "FAILED" : "DONE")
        exit(failed ? 1 : 0)
    }
}
