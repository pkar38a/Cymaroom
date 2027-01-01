# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""The shared material library, from the IngeTrazo plugin folder."""
import importlib.util
import os

_p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ingetrazo", "cymaroom", "acoustics.py")
_s = importlib.util.spec_from_file_location("cymaroom_lib", _p)
lib = importlib.util.module_from_spec(_s); _s.loader.exec_module(lib)
