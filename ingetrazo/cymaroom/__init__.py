# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Acoustic.gr - P. Karampatzakis
"""CymaRoom: acoustic materials for IngeTrazo, by position and category, sent to CymaRoom for analysis."""
__version__ = "0.15.0"


def setup(app):
    from .panel import Panel
    panel = Panel(app)
    dock = app.add_panel("Acoustic materials (CymaRoom)", panel)
    app.on_document_changed(panel.changed)
    menu = app.add_menu("CymaRoom")
    if menu is not None:
        menu.addAction("Acoustic materials", lambda: app.show_panel(dock))
        menu.addAction("Analyse in CymaRoom", lambda: panel.safely(panel.send))
        menu.addAction("Update material colours", lambda: panel.safely(panel.repair))
    app.cymaroom_panel = panel
