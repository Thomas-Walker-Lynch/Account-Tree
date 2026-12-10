# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Version - the version of Account-Tree, and the pass mark

PASS is the pass mark: the number of the last pass applied to the project,
which each pass's patch sets to its own, and whose file's modification time
each pass program sets to the moment the pass ended. See Harmony's
handing-over-work_numbered-pass.html. The version Account-Tree prints is the
standard it keeps followed by PASS, so it says which pass is installed.
"""

PASS = 53
STANDARD = "5.0"
VERSION = f"v{STANDARD}.{PASS}"
