#!/usr/bin/env python3
import sys

sys.dont_write_bytecode = True

if sys.version_info < (3, 10):
    sys.exit("ATLAS needs Python 3.10 or newer")

from atlas.main import run

sys.exit(run())
