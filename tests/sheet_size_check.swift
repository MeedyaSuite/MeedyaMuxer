// Runs the sizing rules of src/ResizableSheet.swift without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/ResizableSheet.swift by test_resizable_sheets.py. Prints "FAIL ..." for each wrong answer and "DONE" at the end.

// Why Swift: SheetSizing (src/ResizableSheet.swift) decides how big every resizable sheet window opens and where it is
// placed. These are pure sums on sizes, so the check needs no window. A failure means a sheet could open bigger than the
// screen, below its minimum, or off-screen. test_resizable_sheets.py compiles and runs it and looks for "FAIL".
import AppKit

@main
struct SheetSizeCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() {
        // Three sample screens (width x height in points, after the menu bar and Dock): a large display, a laptop and a tiny one.
        let big = CGSize(width: 2560, height: 1415), laptop = CGSize(width: 1440, height: 875), tiny = CGSize(width: 900, height: 600)
        // A typical sheet minimum.
        let minimum = CGSize(width: 1000, height: 760)
        // In-memory settings (tests/memory_settings.swift) so no real preference is read or written.
        let defaults = MemorySettings()

        // About 80% of the screen, up to the largest size, never below the old size.
        // share() takes a fraction of the screen, never above "largest" and never below "floor". 80 percent of 2560 x 1415 is 2048 x 1132.
        let wide = SheetSizing.share(0.8, of: big, largest: CGSize(width: 2800, height: 1700), floor: CGSize(width: 1100, height: 760))
        expect(wide == CGSize(width: 2048, height: 1132), "share on a large display is \(wide)")
        // On a 4K screen 80 percent exceeds the largest allowed size, so the cap wins.
        let huge4k = SheetSizing.share(0.8, of: CGSize(width: 3840, height: 2160), largest: CGSize(width: 2800, height: 1700), floor: CGSize(width: 1100, height: 760))
        expect(huge4k == CGSize(width: 2800, height: 1700), "share on a 4K display is \(huge4k)")
        // On the laptop 80 percent of the width (1152) is above the floor, but 80 percent of the height is below it, so the floor height 760 is used.
        let small = SheetSizing.share(0.8, of: laptop, largest: CGSize(width: 2800, height: 1700), floor: CGSize(width: 1100, height: 760))
        expect(small == CGSize(width: 1152, height: 760), "share on a laptop is \(small)")

        // The opening size never leaves the screen, and the minimum gives way on a screen that cannot hold it.
        // fit() cuts a size that is too big to the screen less a 24-point margin on each axis (1440 - 24 = 1416, 875 - 24 = 851).
        let fitted = SheetSizing.fit(CGSize(width: 3000, height: 2000), minimum: minimum, on: laptop)
        expect(fitted == CGSize(width: 1416, height: 851), "too big is cut to the screen, got \(fitted)")
        // A size below the minimum is raised to the minimum.
        let low = SheetSizing.fit(CGSize(width: 10, height: 10), minimum: minimum, on: big)
        expect(low == minimum, "too small is raised to the minimum, got \(low)")
        // On a screen smaller than the minimum, the screen wins (900 - 24, 600 - 24), because a window that does not fit cannot be used.
        let cramped = SheetSizing.fit(CGSize(width: 1100, height: 760), minimum: minimum, on: tiny)
        expect(cramped == CGSize(width: 876, height: 576), "on a tiny screen the window fits it, got \(cramped)")
        expect(SheetSizing.minimum(minimum, on: tiny) == CGSize(width: 876, height: 576), "minimum on a tiny screen")
        expect(SheetSizing.minimum(minimum, on: big) == minimum, "minimum on a large screen is unchanged")

        // Remembering: saved sizes are used again, bad ones are ignored.
        expect(SheetSizing.remembered("a", defaults: defaults) == nil, "nothing saved yet")
        // Fractions are rounded to whole points when saved.
        SheetSizing.remember(CGSize(width: 1300.4, height: 900), as: "a", defaults: defaults)
        expect(SheetSizing.remembered("a", defaults: defaults) == CGSize(width: 1300, height: 900), "saved size comes back rounded")
        // Stored junk (zero width, wrong shape, not-a-number, negative) must be ignored rather than used.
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
        // Remembered size (from "a" above) wins over share and ideal, and fits the screen.
        let saved = SheetSizing.start(name: "a", minimum: minimum, ideal: nil, share: 0.8, largest: cap, on: big, defaults: defaults)
        expect(saved == CGSize(width: 1300, height: 900), "remembered size wins, got \(String(describing: saved))")
        // On a smaller screen the remembered size is cut to fit (1200 - 24, 800 - 24).
        let onLaptop = SheetSizing.start(name: "a", minimum: minimum, ideal: nil, share: nil, largest: cap, on: CGSize(width: 1200, height: 800), defaults: defaults)
        expect(onLaptop == CGSize(width: 1176, height: 776), "remembered size is cut to a smaller screen, got \(String(describing: onLaptop))")
        // Nothing saved under this name, so the screen share is used (same as "wide").
        let fresh = SheetSizing.start(name: "new", minimum: minimum, ideal: CGSize(width: 1100, height: 760), share: 0.8, largest: cap, on: big, defaults: defaults)
        expect(fresh == wide, "share is used when nothing is saved")
        // With no share, the sheet's own ideal size is used.
        let ideal = SheetSizing.start(name: "new", minimum: CGSize(width: 720, height: 600), ideal: CGSize(width: 900, height: 720), share: nil, largest: cap, on: big, defaults: defaults)
        expect(ideal == CGSize(width: 900, height: 720), "ideal is used without a share")
        // With no saved size, share or ideal the result is nil, meaning the content decides.
        let none = SheetSizing.start(name: "new", minimum: CGSize(width: 440, height: 320), ideal: nil, share: nil, largest: cap, on: big, defaults: defaults)
        expect(none == nil, "no size asked for leaves it to the content")

        // The three sheets that ask for no opening size (black bars, file options, bulk changes) open at their minimum, which on
        // every screen the reviewer measured is within the screen's limit, so the content never decides the opening size.
        // Regression: sheets that ask for no opening size must still open inside the smallest screens the owner's reviewer measured, so the content never decides an oversize window.
        let screens = [CGSize(width: 1280, height: 632), CGSize(width: 1280, height: 695), CGSize(width: 1440, height: 800),
                       CGSize(width: 1440, height: 875), CGSize(width: 1024, height: 743)]
        // The three such sheets and their minimum sizes.
        let plain = [("blackBars", CGSize(width: 780, height: 560)), ("fileOptions", CGSize(width: 560, height: 680)),
                     ("bulk", CGSize(width: 440, height: 320))]
        for screen in screens {
            let room = SheetSizing.largest(on: screen)
            for (label, wanted) in plain {
                // Either the start size or, when nil, the minimum cut to the screen.
                let opens = SheetSizing.start(name: "none-\(label)", minimum: wanted, ideal: nil, share: nil, largest: cap, on: screen, defaults: defaults)
                    ?? SheetSizing.minimum(wanted, on: screen)
                expect(opens.width <= room.width && opens.height <= room.height, "\(label) opens at \(opens) on \(screen), more than \(room)")
            }
        }

        // Placing a window: inside the visible area, top-left kept when possible, never taller or wider than the area.
        // Placement: a visible area 1440 x 800 whose bottom is 25 points above the origin (a menu bar/Dock offset).
        let area = CGRect(x: 0, y: 25, width: 1440, height: 800)
        let fine = CGRect(x: 100, y: 100, width: 900, height: 700)
        // A window already inside the area is left exactly where it is.
        expect(SheetSizing.place(fine, in: area) == fine, "a window already inside stays where it is")
        // A window below the bottom edge is moved up to the area's bottom (y 25), keeping x.
        let lifted = SheetSizing.place(CGRect(x: 100, y: -200, width: 900, height: 700), in: area)
        expect(lifted == CGRect(x: 100, y: 25, width: 900, height: 700), "a window below the screen bottom is lifted, got \(lifted)")
        // A window past the right edge is moved left so its right edge touches the area's edge (1440 - 900 = 540).
        let right = SheetSizing.place(CGRect(x: 1300, y: 100, width: 900, height: 700), in: area)
        expect(right == CGRect(x: 540, y: 100, width: 900, height: 700), "a window past the right edge is moved left, got \(right)")
        let above = SheetSizing.place(CGRect(x: 100, y: 500, width: 900, height: 700), in: area)
        // A window above the top is lowered so its top edge matches the area's top.
        expect(above.maxY == area.maxY, "a window above the top is lowered, got \(above)")
        // A window bigger than the area is cut to it (24-point margins) and placed inside.
        let huge = SheetSizing.place(CGRect(x: 100, y: 0, width: 4000, height: 3000), in: area)
        expect(huge.width == 1416 && huge.height == 776 && huge.minX >= 0 && huge.minY >= 25 && huge.maxY <= 825, "a huge window is cut and placed, got \(huge)")

        print(failed ? "FAILED" : "DONE")
        exit(failed ? 1 : 0)
    }
}
