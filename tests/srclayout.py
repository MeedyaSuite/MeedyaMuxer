# Which source folder a file under src/ lives in (D-440, docs/LAYOUT.md): 'apple' for the Swift app, the Mac helper programs and
# Apple-only build inputs, 'engine' for the Python worker, its C files and shared data. Used by tests that are handed a bare file name.
# How it fits: tests build paths as ROOT / 'src' / src_folder(name) / name so one list of names can mix Swift and Python files.


# Return 'apple' or 'engine' for a file name such as 'QueueStore.swift' or 'remux_helper.py'.
def src_folder(name):
    # Swift sources, entitlements, web credits, pictures and the icon builder are the Apple side; everything else is the engine.
    return 'apple' if str(name).endswith(('.swift', '.entitlements', '.html', '.svg', '.zsh', 'build_app_icon.py')) else 'engine'
