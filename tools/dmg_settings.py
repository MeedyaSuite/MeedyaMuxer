# The DMG window: the app on the left, Applications on the right, an instruction behind them (D-145).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Read by dmgbuild, which gives `defines`: app (the stapled app) and background (the picture drawn for this build).

format = 'UDZO'
filesystem = 'HFS+'
files = [(defines['app'], 'MeedyaMuxer.app')]  # noqa: F821
symlinks = {'Applications': '/Applications'}
icon_locations = {'MeedyaMuxer.app': (170, 150), 'Applications': (490, 150)}
background = defines['background']  # noqa: F821 - dmgbuild pairs it with the @2x picture beside it
# The picture is 660 x 400. The window frame is 28 points taller because the frame includes the title bar, so the
# visible area is the whole picture; the text ends at least 40 points above the bottom of even a smaller area (D-170).
window_rect = ((200, 200), (660, 428))
default_view = 'icon-view'
icon_size = 128
text_size = 13
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
