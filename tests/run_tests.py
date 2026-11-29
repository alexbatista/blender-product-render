"""Regression tests for the bpr modules. Synthetic scenes only (no user files needed).

Run with Blender:   blender -b --factory-startup --python tests/run_tests.py [-- name_filter]
or with pip bpy:    python tests/run_tests.py [name_filter]
Each test_* function builds what it needs from an empty scene and asserts; the runner prints
PASS/FAIL per test and exits with status 1 if any failed.
"""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
sys.path.insert(0, HERE)

import bpy  # noqa: E402


def main():
    # Blender passes its own flags in sys.argv (-b, --python ...): script arguments follow "--".
    # Under pip bpy, sys.argv[0] is this script and the filter is sys.argv[1].
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1:]
    elif sys.argv and sys.argv[0].endswith(".py"):
        argv = sys.argv[1:]
    else:
        argv = []
    flt = argv[0] if argv else ""
    import importlib
    mods = [importlib.import_module(f[:-3]) for f in sorted(os.listdir(HERE))
            if f.startswith("test_") and f.endswith(".py")]
    failed = ran = 0
    for m in mods:
        for name in sorted(n for n in dir(m) if n.startswith("test_")):
            if flt and flt not in f"{m.__name__}.{name}":
                continue
            bpy.ops.wm.read_factory_settings(use_empty=True)
            ran += 1
            try:
                getattr(m, name)()
                print(f"PASS {m.__name__}.{name}")
            except Exception:
                failed += 1
                print(f"FAIL {m.__name__}.{name}")
                traceback.print_exc()
    if ran == 0:
        print(f"NO TESTS RAN (filter {flt!r})")
        sys.exit(1)
    print(f"{'ALL PASSED' if not failed else f'{failed} FAILED'} ({ran} tests)")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
