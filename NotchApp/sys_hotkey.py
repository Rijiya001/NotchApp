import ctypes
from ctypes import wintypes
from PyQt6.QtCore import QThread, pyqtSignal


HOTKEY_MODES = {
    3: ("notes", 0x54),      # Ctrl+Alt+T -> Scratchpad & Tasks
    4: ("shelf", 0x53),      # Ctrl+Alt+S -> File Shelf
    5: ("clipboard", 0x56),  # Ctrl+Alt+V -> Clipboard History
    6: ("mixer", 0x4D),      # Ctrl+Alt+M -> Control Center / Mixer
    7: ("timer", 0x46),      # Ctrl+Alt+F -> Focus Timer
    8: ("system", 0x50),     # Ctrl+Alt+P -> System Monitor
}


class HotKey(QThread):
    fired_launcher = pyqtSignal()
    fired_notch = pyqtSignal()
    fired_mode = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._tid = None

    def run(self):
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        u = ctypes.windll.user32
        mod = 0x0002 | 0x0001 | 0x4000  # CTRL | ALT | NOREPEAT
        u.RegisterHotKey(None, 1, mod, 0x20)  # Ctrl+Alt+Space
        u.RegisterHotKey(None, 2, mod, 0x4E)  # Ctrl+Alt+N
        for hid, (_, vk) in HOTKEY_MODES.items():
            u.RegisterHotKey(None, hid, mod, vk)

        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:
                wp = msg.wParam
                if wp == 1:
                    self.fired_launcher.emit()
                elif wp == 2:
                    self.fired_notch.emit()
                elif wp in HOTKEY_MODES:
                    self.fired_mode.emit(HOTKEY_MODES[wp][0])

    def stop(self):
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
        self.wait(500)
