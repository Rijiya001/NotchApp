import ctypes
import os
import subprocess
import threading

from PyQt6.QtCore import Qt, QFileInfo, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFileIconProvider,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from constants import BLUE, DARK, GRAY, G
from ui import Bar
from utils import icon_font


def _clean_app_name(exe_name):
    stem = exe_name.rsplit(".", 1)[0] if "." in exe_name else exe_name
    return stem[:1].upper() + stem[1:] if stem.islower() else stem


class _TileButton(QPushButton):
    """Compact Control Center toggle tile with icon, title, and subtitle."""

    def __init__(self, glyph, title, sub, cb):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(52)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(8)

        self.ic = QLabel(glyph)
        self.ic.setFont(icon_font(16))
        self.ic.setFixedSize(26, 26)
        self.ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.ic)

        col = QVBoxLayout()
        col.setSpacing(0)
        self.t_lbl = QLabel(title)
        self.t_lbl.setStyleSheet("font-size:12px;font-weight:700;color:#fff;background:transparent")
        self.t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.s_lbl = QLabel(sub)
        self.s_lbl.setStyleSheet(f"font-size:10px;font-weight:600;color:{GRAY};background:transparent")
        self.s_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        col.addWidget(self.t_lbl)
        col.addWidget(self.s_lbl)
        lay.addLayout(col, 1)

        self.set_state(False, sub)
        self.clicked.connect(cb)

    def set_state(self, active, sub_text=None, accent=BLUE):
        if sub_text is not None:
            self.s_lbl.setText(sub_text)
        if active:
            self.setStyleSheet(
                f"QPushButton{{background:{accent};border:none;border-radius:12px}}"
                f"QPushButton:hover{{background:{accent}}}"
            )
            self.ic.setStyleSheet("color:#fff;background:rgba(255,255,255,0.18);border-radius:13px")
            self.s_lbl.setStyleSheet("font-size:10px;font-weight:600;color:rgba(255,255,255,0.85);background:transparent")
        else:
            self.setStyleSheet(
                "QPushButton{background:#1c1c1e;border:1px solid #2c2c2e;border-radius:12px}"
                "QPushButton:hover{background:#252528;border-color:#3a3a3c}"
            )
            self.ic.setStyleSheet("color:#fff;background:#2c2c2e;border-radius:13px")
            self.s_lbl.setStyleSheet(f"font-size:10px;font-weight:600;color:{GRAY};background:transparent")


class AppVolumeCard(QFrame):
    """Per-app volume slider card with app icon, mute toggle, and percentage."""

    def __init__(self, name, exe_path, sessions, icon_provider):
        super().__init__()
        self.sessions = sessions
        self.setObjectName("AppVolCard")
        self.setStyleSheet(
            "#AppVolCard{background:#1c1c1e;border:1px solid #2c2c2e;border-radius:12px}"
            "#AppVolCard:hover{border-color:#3a3a3c}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)

        ic = QLabel()
        ic.setFixedSize(24, 24)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if exe_path and os.path.exists(exe_path):
            ic.setPixmap(icon_provider.icon(QFileInfo(exe_path)).pixmap(20, 20))
        else:
            ic.setText(G["music"])
            ic.setFont(icon_font(12))
            ic.setStyleSheet("background:#2c2c2e;border-radius:6px;color:#fff")
        top.addWidget(ic)

        lbl = QLabel(_clean_app_name(name))
        lbl.setStyleSheet("font-size:13px;font-weight:600;color:#fff")
        top.addWidget(lbl, 1)

        cur_vol = sessions[0].GetMasterVolume()
        cur_mute = bool(sessions[0].GetMute())

        self.pct = QLabel(f"{int(round(cur_vol * 100))}%")
        self.pct.setFixedWidth(36)
        self.pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pct.setStyleSheet(f"font-size:11px;font-weight:600;color:{GRAY}")
        top.addWidget(self.pct)

        self.mute_btn = QPushButton()
        self.mute_btn.setFixedSize(24, 24)
        self.mute_btn.setFont(icon_font(11))
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.clicked.connect(self.toggle_mute)
        top.addWidget(self.mute_btn)
        root.addLayout(top)

        self.bar = Bar(BLUE, 8, live=True)
        self.bar.set(cur_vol)
        self.bar.changed.connect(self.set_vol)
        root.addWidget(self.bar)

        self._sync_mute_visual(cur_mute)

    def _sync_mute_visual(self, muted):
        self.mute_btn.setText(G["mute"] if muted else G["vol"])
        bg = "#ff453a" if muted else "#2c2c2e"
        self.mute_btn.setStyleSheet(
            f"QPushButton{{background:{bg};color:#fff;border:none;border-radius:12px}}"
            "QPushButton:hover{opacity:0.9}"
        )

    def set_vol(self, f):
        f = max(0.0, min(1.0, float(f)))
        for s in self.sessions:
            try:
                s.SetMasterVolume(f, None)
            except Exception:
                pass
        self.bar.set(f)
        self.pct.setText(f"{int(round(f * 100))}%")

    def toggle_mute(self):
        try:
            muted = not bool(self.sessions[0].GetMute())
        except Exception:
            muted = False
        for s in self.sessions:
            try:
                s.SetMute(muted, None)
            except Exception:
                pass
        self._sync_mute_visual(muted)


class ControlCenterPage(QWidget):
    """Organized 2-column Windows Control Center & Per-App Volume Mixer."""

    _brightness_read = pyqtSignal(int)

    def __init__(self, icon_provider=None, on_toggle_mute=None, on_set_volume=None, on_open_bookmarks=None, on_lock=None):
        super().__init__()
        self.icons = icon_provider or QFileIconProvider()
        self.on_toggle_mute = on_toggle_mute or (lambda: None)
        self.on_set_volume = on_set_volume or (lambda _: None)
        self.on_open_bookmarks = on_open_bookmarks or (lambda: None)
        self.on_lock = on_lock or (lambda: None)
        self.awake = False
        self._pending_bright = None

        self.bright_timer = QTimer(self)
        self.bright_timer.setSingleShot(True)
        self.bright_timer.setInterval(90)
        self.bright_timer.timeout.connect(self._apply_brightness)

        self._brightness_read.connect(self._on_brightness_loaded)
        self._build_ui()
        self.refresh_brightness()

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # ----- Left Column: Quick Controls & System Sliders -----
        left_card = QFrame()
        left_card.setObjectName("CCLeft")
        left_card.setFixedWidth(240)
        left_card.setStyleSheet("#CCLeft{background:#121214;border:1px solid #242426;border-radius:14px}")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(8)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.tile_mute = _TileButton(G["vol"], "Sound", "Active", self._handle_mute_click)
        self.tile_awake = _TileButton(G["eye"], "Awake", "Off", self.toggle_awake)
        self.tile_wifi = _TileButton(G["wifi"], "Wi-Fi", "Settings", lambda: os.startfile("ms-settings:network-wifi"))
        self.tile_bt = _TileButton(G["bt"], "Bluetooth", "Settings", lambda: os.startfile("ms-settings:bluetooth"))
        grid.addWidget(self.tile_mute, 0, 0)
        grid.addWidget(self.tile_awake, 0, 1)
        grid.addWidget(self.tile_wifi, 1, 0)
        grid.addWidget(self.tile_bt, 1, 1)
        ll.addLayout(grid)

        # Volume Slider Card
        vol_box = QFrame()
        vol_box.setStyleSheet("background:#1c1c1e;border:1px solid #2c2c2e;border-radius:12px")
        vl = QVBoxLayout(vol_box)
        vl.setContentsMargins(10, 7, 10, 8)
        vl.setSpacing(5)
        vh = QHBoxLayout()
        vh.setSpacing(6)
        self.mvol_ic = QLabel(G["vol"])
        self.mvol_ic.setFont(icon_font(12))
        self.mvol_ic.setStyleSheet("border:none;color:#fff")
        vt = QLabel("Master Volume")
        vt.setStyleSheet("border:none;font-size:11px;font-weight:700;color:#fff")
        self.mvol_pct = QLabel("--%")
        self.mvol_pct.setStyleSheet(f"border:none;font-size:11px;font-weight:600;color:{GRAY}")
        vh.addWidget(self.mvol_ic)
        vh.addWidget(vt, 1)
        vh.addWidget(self.mvol_pct)
        vl.addLayout(vh)
        self.mvol_bar = Bar(BLUE, 8, live=True)
        self.mvol_bar.changed.connect(self._on_master_slider)
        vl.addWidget(self.mvol_bar)
        ll.addWidget(vol_box)

        # Brightness Slider Card
        self.bright_box = QFrame()
        self.bright_box.setStyleSheet("background:#1c1c1e;border:1px solid #2c2c2e;border-radius:12px")
        bl = QVBoxLayout(self.bright_box)
        bl.setContentsMargins(10, 7, 10, 8)
        bl.setSpacing(5)
        bh = QHBoxLayout()
        bh.setSpacing(6)
        bi = QLabel(G["bright"])
        bi.setFont(icon_font(12))
        bi.setStyleSheet("border:none;color:#ffd60a")
        bt = QLabel("Brightness")
        bt.setStyleSheet("border:none;font-size:11px;font-weight:700;color:#fff")
        self.bright_pct = QLabel("--%")
        self.bright_pct.setStyleSheet(f"border:none;font-size:11px;font-weight:600;color:{GRAY}")
        bh.addWidget(bi)
        bh.addWidget(bt, 1)
        bh.addWidget(self.bright_pct)
        bl.addLayout(bh)
        self.bright_bar = Bar("#ffd60a", 8, live=True)
        self.bright_bar.changed.connect(self._on_bright_slider)
        bl.addWidget(self.bright_bar)
        ll.addWidget(self.bright_box)

        ll.addStretch()

        # Bottom utility buttons
        bot = QHBoxLayout()
        bot.setSpacing(6)
        for glyph, label, cb in (
            (G["web"], "Bookmarks", self.on_open_bookmarks),
            (G["lock"], "Lock PC", self.on_lock),
        ):
            b = QPushButton(label)
            b.setFixedHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:10px;font-size:11px;font-weight:600}"
                "QPushButton:hover{background:#2c2c2e}"
            )
            b.clicked.connect(cb)
            bot.addWidget(b, 1)
        ll.addLayout(bot)
        root.addWidget(left_card)

        # ----- Right Column: Per-App Audio Mixer -----
        right_card = QFrame()
        right_card.setObjectName("CCRight")
        right_card.setStyleSheet("#CCRight{background:#121214;border:1px solid #242426;border-radius:14px}")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(12, 10, 12, 10)
        rl.setSpacing(8)

        rh = QHBoxLayout()
        rh.setSpacing(8)
        rtitle = QLabel("App Volume")
        rtitle.setStyleSheet("font-size:15px;font-weight:700;color:#fff")
        rh.addWidget(rtitle)

        self.app_count = QLabel("0")
        self.app_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.app_count.setStyleSheet(
            f"background:{DARK};color:{GRAY};border-radius:9px;padding:1px 7px;font-size:11px;font-weight:600"
        )
        rh.addWidget(self.app_count)
        rh.addStretch()

        ref_btn = QPushButton(G["refresh"])
        ref_btn.setFont(icon_font(12))
        ref_btn.setFixedSize(26, 26)
        ref_btn.setToolTip("Refresh active audio apps")
        ref_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ref_btn.setStyleSheet(
            "QPushButton{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:13px}"
            "QPushButton:hover{background:#2c2c2e}"
        )
        ref_btn.clicked.connect(self.refresh_mixer)
        rh.addWidget(ref_btn)
        rl.addLayout(rh)

        self.empty_lbl = QLabel("No apps currently playing audio")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setStyleSheet(f"color:{GRAY};font-size:13px;padding:40px")
        rl.addWidget(self.empty_lbl)

        self.mix_scroll = QScrollArea()
        self.mix_scroll.setWidgetResizable(True)
        self.mix_scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.mix_content = QWidget()
        self.mix_content.setStyleSheet("background:transparent")
        self.mix_v = QVBoxLayout(self.mix_content)
        self.mix_v.setContentsMargins(0, 0, 0, 0)
        self.mix_v.setSpacing(6)
        self.mix_scroll.setWidget(self.mix_content)
        rl.addWidget(self.mix_scroll, 1)

        root.addWidget(right_card, 1)

    def _handle_mute_click(self):
        self.on_toggle_mute()

    def _on_master_slider(self, f):
        self.mvol_pct.setText(f"{int(round(f * 100))}%")
        self.on_set_volume(f)

    def sync_master(self, vol_obj):
        if not vol_obj:
            return
        try:
            level = float(vol_obj.GetMasterVolumeLevelScalar())
            muted = bool(vol_obj.GetMute())
            self.mvol_bar.set(level)
            self.mvol_pct.setText(f"{int(round(level * 100))}%")
            self.mvol_ic.setText(G["mute"] if muted else G["vol"])
            self.tile_mute.ic.setText(G["mute"] if muted else G["vol"])
            self.tile_mute.set_state(muted, "Muted" if muted else "Active", "#ff453a")
        except Exception:
            pass

    def toggle_awake(self):
        self.awake = not self.awake
        try:
            flags = 0x80000003 if self.awake else 0x80000000  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass
        self.tile_awake.set_state(self.awake, "Screen On" if self.awake else "Off", "#34c759")

    def cleanup(self):
        if self.awake:
            self.awake = False
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                pass

    def refresh_brightness(self):
        def _worker():
            val = -1
            try:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                out = subprocess.check_output(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-Command",
                        "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue | Select-Object -First 1).CurrentBrightness",
                    ],
                    text=True,
                    creationflags=flags,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                ).strip()
                if out.isdigit():
                    val = int(out)
            except Exception:
                pass
            self._brightness_read.emit(val)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_brightness_loaded(self, val):
        if 0 <= val <= 100:
            self.bright_box.show()
            self.bright_bar.set(val / 100.0)
            self.bright_pct.setText(f"{val}%")
        else:
            self.bright_box.hide()

    def _on_bright_slider(self, f):
        val = max(0, min(100, int(round(f * 100))))
        self.bright_pct.setText(f"{val}%")
        self._pending_bright = val
        self.bright_timer.start()

    def _apply_brightness(self):
        val = self._pending_bright
        if val is None:
            return
        self._pending_bright = None

        def _worker():
            try:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-Command",
                        f"Invoke-CimMethod -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={int(val)}}} | Out-Null",
                    ],
                    creationflags=flags,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                )
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_mixer(self):
        while self.mix_v.count():
            item = self.mix_v.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        grouped = {}
        try:
            from pycaw.pycaw import AudioUtilities

            for s in AudioUtilities.GetAllSessions():
                if s.Process:
                    name = s.Process.name()
                    exe_path = ""
                    try:
                        exe_path = s.Process.exe()
                    except Exception:
                        pass
                    if name not in grouped:
                        grouped[name] = {"exe": exe_path, "vols": []}
                    grouped[name]["vols"].append(s.SimpleAudioVolume)
        except Exception:
            pass

        self.app_count.setText(str(len(grouped)))
        has_apps = len(grouped) > 0
        self.empty_lbl.setVisible(not has_apps)
        self.mix_scroll.setVisible(has_apps)

        for name, info in grouped.items():
            self.mix_v.addWidget(AppVolumeCard(name, info["exe"], info["vols"], self.icons))
        self.mix_v.addStretch()

