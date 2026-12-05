#!/usr/bin/env python3
"""tests/apps.py's sections on the control panel's panes from Wallpaper on, run on their own.

    python3 tests/apps_panes.py [path-to-hibr]

The checks are written in tests/apps.py; tests/appslice.py says how a part
is cut from it.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appslice

appslice.run("panes")
