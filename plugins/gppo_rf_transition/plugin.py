"""Register and open the native RF Designer in PCB Editor."""

import pcbnew
import wx

from .ui import RFDesignerDialog


class GPPORFTransitionDesignerPlugin(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = "GPPO RF Transition Designer"
        self.category = "Library authoring"
        self.description = "Author and save GPPO RF transition recipes and board geometry"
        self.show_toolbar_button = False

    def Run(self):
        parent = next((window for window in wx.GetTopLevelWindows() if 'PCB Editor' in window.GetTitle()), None)
        dialog = RFDesignerDialog(parent)
        try:
            dialog.ShowModal()
        finally:
            dialog.Destroy()
