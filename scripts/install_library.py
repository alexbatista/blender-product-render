"""Install the skill's material library into Blender (copy + register in Preferences).

    blender --background --python <skill>/scripts/install_library.py            # install/update
    blender --background --python <skill>/scripts/install_library.py -- --force # reinstall

Also usable from Blender's Python console or the MCP: exec(open(path).read()).
The same check runs automatically the first time the skill asks for a material.
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpr_library as L

force = "--force" in sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else False
report = L.ensure_installed(force=force)
print("BPR_LIBRARY", json.dumps(report, default=str))
print("BPR_LIBRARY_STATUS", json.dumps(L.status(), default=str))
