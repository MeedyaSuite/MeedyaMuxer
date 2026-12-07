# The DMG window: the app on the left, Applications on the right, an instruction behind them (D-145).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Read by dmgbuild, which gives `defines`: app (the stapled app) and background (the picture drawn for this build).

# How this file fits: tools/make_dmg.zsh runs the vendored dmgbuild (third_party/dmgbuild, through tools/run_dmgbuild.py)
# with `-D app=<stapled app> -D background=<png>`; dmgbuild executes this file as Python and reads the plain variables below
# (dmgbuild documentation: https://dmgbuild.readthedocs.io/en/latest/). tools/dmg_background.swift draws the picture, so the
# icon positions here and the arrow in that picture must agree (icon row y = 150, app x = 170, Applications x = 490).
# Disk image format: UDZO is a read-only, zlib-compressed image (see the hdiutil man page,
# https://keith.github.io/xcode-man-pages/hdiutil.1.html).
# Image format: UDZO, read-only and zlib-compressed.
format = 'UDZO'
# The disk image's file system: HFS+ (Mac OS Extended), readable by every macOS version the app supports.
filesystem = 'HFS+'
# One file is copied into the image: the stapled app given on the command line, shown under the name MeedyaMuxer.app. (`defines` and the flake8 F821 note: dmgbuild supplies it, it is not defined in this file.)
files = [(defines['app'], 'MeedyaMuxer.app')]  # noqa: F821
# A shortcut named Applications that points to /Applications, so the person can drag the app onto it.
symlinks = {'Applications': '/Applications'}
# Where each icon's centre sits in the window, in points from the top-left: the app on the left, Applications on the right, both on the row the arrow is drawn on.
icon_locations = {'MeedyaMuxer.app': (170, 150), 'Applications': (490, 150)}
# The picture shown behind the icons (660 x 400); dmgbuild looks for a matching @2x file beside it for Retina screens.
background = defines['background']  # noqa: F821 - dmgbuild pairs it with the @2x picture beside it
# The picture is 660 x 400. The window frame is 28 points taller because the frame includes the title bar, so the
# visible area is the whole picture; the text ends at least 40 points above the bottom of even a smaller area (D-170).
window_rect = ((200, 200), (660, 428))
# Open the window in icon view (not list or columns).
default_view = 'icon-view'
# Icons are drawn 128 points wide.
icon_size = 128
# Icon label text size in points.
text_size = 13
# Hide the Finder status bar so only the picture and icons show.
show_status_bar = False
# Hide the tab bar.
show_tab_view = False
# Hide the toolbar, so the window is just a title bar and the picture.
show_toolbar = False
# Hide the path bar.
show_pathbar = False
# Hide the sidebar.
show_sidebar = False
