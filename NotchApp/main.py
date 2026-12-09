import sys, os, re, time, random, asyncio, threading, ctypes, subprocess, webbrowser, winsound
from collections import namedtuple
from ctypes import wintypes
from pathlib import Path
from urllib.parse import quote

from PyQt6.QtCore import (Qt, QTimer, QThread, QObject, pyqtSignal, QPropertyAnimation, QVariantAnimation,
                          QEasingCurve, QRect, QRectF, QPoint, QSize, QFileInfo, QEvent)
from PyQt6.QtGui import QPainter, QColor, QPen, QPainterPath, QPixmap, QFont, QFontMetrics, QRegion, QCursor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QLineEdit, QListWidget, QListWidgetItem, QMenu, QFileIconProvider,
                             QSizePolicy, QGraphicsOpacityEffect, QScrollArea, QFrame)

from constants import BLUE, GRAY, DARK, G
from utils import icon_font, rounded, mmss, force_focus, autostart, build_index, SETTINGS
from ui import ibtn, chip, Bar, Eq, Mascot, Input
from sys_media import get_volume, Media
from sys_hotkey import HotKey
from shelf import ShelfPage
from notes import NotesPage
from control_center import ControlCenterPage
from clipboard_page import ClipboardPage

R = namedtuple("R", "title sub path glyph fn")

NAV_ITEMS = [
    ("player",    "Media",  G["music"], "Now Playing (Ctrl+Alt+N · Ctrl+1)"),
    ("timer",     "Timer",  G["timer"], "Focus Timer (Ctrl+Alt+F · Ctrl+2)"),
    ("shelf",     "Shelf",  G["shelf"], "File Shelf (Ctrl+Alt+S · Ctrl+3)"),
    ("notes",     "Tasks",  G["tasks"], "Tasks & Scratchpad (Ctrl+Alt+T · Ctrl+4)"),
    ("mixer",     "Mixer",  G["mixer"], "Control Center (Ctrl+Alt+M · Ctrl+5)"),
    ("clipboard", "Clips",  G["clip"],  "Clipboard History (Ctrl+Alt+V · Ctrl+6)"),
    ("system",    "System", G["sys"],   "System Monitor (Ctrl+Alt+P · Ctrl+7)"),
]


class Notch(QWidget):
    W, H = 660, 470                      # fixed canvas (never resized -> no OS-level resize jitter)
    SIZES = {"collapsed": (300, 36), "collapsed_v": (36, 300), "orb": (52, 52), "player": (640, 385), "timer": (640, 385), "launcher": (620, 70), "system": (640, 385), "clipboard": (640, 385), "mixer": (640, 385), "bookmarks": (640, 385), "shelf": (640, 385), "notes": (640, 385)}

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("QLabel{background:transparent;color:#fff}")
        self.setFixedSize(self.W, self.H)
        scr = QApplication.primaryScreen().geometry()
        self.move(scr.x() + (scr.width() - self.W) // 2, scr.y())

        self.mode, self.m, self.m_ts, self.m_rx_ts, self.busy = "collapsed", None, 0, 0, False
        self.pinned = False
        self.dragging = False
        self._drag_auto_opened = False
        self.edge = "top"
        self.setAcceptDrops(True)
        self.apps, self.results, self.vol, self.icons = build_index(), [], get_volume(), QFileIconProvider()
        self.load_bookmarks()
        self.t_left = self.t_total = 0; self.t_run = False; self.t_label = "Timer"
        self.sw, self.sh = 300.0, 36.0; self.s0 = self.s1 = (300.0, 36.0); self.fades = {}
        self.media = Media(); self.media.updated.connect(self.on_media)

        self.shelf_page = ShelfPage(self.icons, on_busy=self.set_busy, on_pin_toggle=self.toggle_pin)
        self.notes_page = NotesPage(
            on_busy=self.set_busy,
            on_pin_toggle=self.toggle_pin,
            on_focus_task=lambda title: self.start_timer(1500, title[:28] or "Focus"),
        )
        self.control_page = ControlCenterPage(
            self.icons,
            on_toggle_mute=self.toggle_mute,
            on_set_volume=self.set_volume,
            on_open_bookmarks=lambda: self.go("bookmarks"),
            on_lock=lambda: subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"]),
        )
        self.clip_page = ClipboardPage(on_collapse=self.collapse)
        self.shelf_page.count_changed.connect(self.update_shelf_badge)

        self.content = QWidget(self); self.content.setGeometry(0, 0, self.W, self.H)
        self.pages = {"collapsed": self.page_collapsed(), "collapsed_v": self.page_collapsed_v(), "orb": self.page_collapsed_orb(), "player": self.shell(self.page_player(), "player"),
                      "timer": self.shell(self.page_timer(), "timer"), "launcher": self.page_launcher(),
                      "system": self.shell(self.page_system(), "system"), "clipboard": self.shell(self.clip_page, "clipboard"),
                      "mixer": self.shell(self.control_page, "mixer"), "bookmarks": self.shell(self.page_bookmarks(), "mixer"),
                      "shelf": self.shell(self.shelf_page, "shelf"), "notes": self.shell(self.notes_page, "notes")}
        for name, p in self.pages.items():
            p.setParent(self.content); w, h = self.SIZES[name]
            p.setFixedSize(w, h); p.move((self.W - w) // 2, 0); p.hide()
        self.pages["collapsed"].show()
        self.update_shelf_badge(len(self.shelf_page.items))

        self.sanim = QVariantAnimation(self); self.sanim.valueChanged.connect(self.step)
        self.sanim.finished.connect(self.settle)
        self.leave_t = QTimer(self, singleShot=True, interval=3000); self.leave_t.timeout.connect(self.auto_collapse)
        self._drag_leave_t = QTimer(self, singleShot=True, interval=450); self._drag_leave_t.timeout.connect(self._on_drag_leave_timeout)
        self._sys_net = None
        self._sys_ts = time.time()
        self._sys_cpu_ready = False
        try:
            import psutil
            psutil.cpu_percent(interval=None)
            self._sys_net = psutil.net_io_counters()
        except Exception:
            pass
        for fn, ms in ((self.tick_ui, 250), (self.tick_timer, 1000), (self.sync_volume, 1000), (self.sample_system, 1000)):
            t = QTimer(self); t.timeout.connect(fn); t.start(ms)
        self.sample_system()
        QApplication.instance().aboutToQuit.connect(self.notes_page.flush_save)
        QApplication.instance().aboutToQuit.connect(self.control_page.cleanup)
        QApplication.instance().aboutToQuit.connect(self.media.stop)
        self.hot = HotKey()
        self.hot.fired_launcher.connect(self.hotkey_launcher)
        self.hot.fired_notch.connect(self.hotkey_notch)
        self.hot.fired_mode.connect(self.hotkey_mode)
        self.hot.start()
        QApplication.instance().aboutToQuit.connect(self.hot.stop)
        for idx, (m_key, _, _, _) in enumerate(NAV_ITEMS, start=1):
            sc = QShortcut(QKeySequence(f"Ctrl+{idx}"), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(lambda m=m_key: self.mode != "collapsed" and self.go(m))
        sc_k = QShortcut(QKeySequence("Ctrl+K"), self)
        sc_k.setContext(Qt.ShortcutContext.WindowShortcut)
        sc_k.activated.connect(lambda: self.mode != "collapsed" and self.open_launcher(True))
        self.settle()

    # ----- animation engine -----
    def shape_rect(self):
        w, h = int(round(self.sw)), int(round(self.sh))
        if self.dragging or self.mode == "orb":
            return QRect((self.W - w) // 2, (self.H - h) // 2, w, h)
        if self.edge == "top": return QRect((self.W - w) // 2, 0, w, h)
        if self.edge == "bottom": return QRect((self.W - w) // 2, self.H - h, w, h)
        if self.edge == "left": return QRect(0, (self.H - h) // 2, w, h)
        return QRect(self.W - w, (self.H - h) // 2, w, h)

    def step(self, t):
        t = float(t)
        self.sw = min(max(self.s0[0] + (self.s1[0] - self.s0[0]) * t, 1), self.W - 2)
        self.sh = min(max(self.s0[1] + (self.s1[1] - self.s0[1]) * t, 1), self.H - 1)
        self.content.setMask(QRegion(self.shape_rect())); self.update()

    def settle(self):                    # animation done: clip content + make transparent area click-through
        self.content.setMask(QRegion(self.shape_rect())); self.setMask(QRegion(self.shape_rect())); self.update()

    def animate(self, tw, th, spring):
        self.sanim.stop(); self.clearMask()
        self.s0, self.s1 = (self.sw, self.sh), (float(tw), float(th))
        c = QEasingCurve(QEasingCurve.Type.OutBack if spring else QEasingCurve.Type.OutCubic)
        if spring: c.setOvershoot(0.9)
        self.sanim.setEasingCurve(c); self.sanim.setDuration(430 if spring else 280)
        self.sanim.setStartValue(0.0); self.sanim.setEndValue(1.0); self.sanim.start()

    def fade(self, page, a, b, ms, delay=0, then=None):
        old = self.fades.get(page)
        if old: old.stop()
        eff = QGraphicsOpacityEffect(page); eff.setOpacity(a); page.setGraphicsEffect(eff)
        an = QPropertyAnimation(eff, b"opacity", self); an.setDuration(ms)
        an.setStartValue(a); an.setEndValue(b); an.setEasingCurve(QEasingCurve.Type.OutQuad)
        def done():
            if b >= 1: page.setGraphicsEffect(None)
            if then: then()
        an.finished.connect(done); self.fades[page] = an
        if delay: QTimer.singleShot(delay, lambda: self.fades.get(page) is an and an.start())
        else: an.start()

    def go(self, mode, h=None):
        if mode == "player" and self.m is None:
            self.refresh_idle_summary()
        if mode == "mixer" and self.mode != "mixer":
            self.control_page.refresh_mixer()
            self.control_page.sync_master(self.vol)
            self.control_page.refresh_brightness()
        if mode == "bookmarks" and self.mode != "bookmarks": self.refresh_bookmarks_ui()
        prev_key = getattr(self, 'active_key', 'collapsed')
        if prev_key == "notes" and mode != "notes": self.notes_page.flush_save()
        if mode == "collapsed" and self.pinned:
            self.pinned = False
            self.shelf_page.set_pinned_visual(False)
            self.notes_page.set_pinned_visual(False)
        is_vert = (mode == "collapsed" and self.edge in ("left", "right"))
        m_key = mode + "_v" if is_vert else mode
        w, hh = self.SIZES[m_key]; hh = h or hh
        prev, page, changed = self.pages[prev_key], self.pages[m_key], m_key != prev_key
        self.mode = mode; self.active_key = m_key
        
        if self.dragging or mode == "orb":
            tx, ty = (self.W - w) // 2, (self.H - hh) // 2
        elif self.edge == "top": tx, ty = (self.W - w) // 2, 0
        elif self.edge == "bottom": tx, ty = (self.W - w) // 2, self.H - hh
        elif self.edge == "left": tx, ty = 0, (self.H - hh) // 2
        else: tx, ty = self.W - w, (self.H - hh) // 2
        
        page.setFixedSize(w, hh); page.move(tx, ty)
        grow = w * hh >= self.sw * self.sh
        if changed:
            prev.setEnabled(False)
            self.fade(prev, 1, 0, 90, then=lambda p=prev: None if self.pages.get(getattr(self, 'active_key', 'collapsed')) is p else p.hide())
            page.setEnabled(True); page.show(); self.fade(page, 0, 1, 200, delay=80 if grow else 40)
        self.animate(w, hh, grow and changed)
        if mode == "launcher":
            self.raise_(); force_focus(int(self.winId())); self.input.setFocus()
        elif mode == "notes":
            self.raise_(); force_focus(int(self.winId()))
            if self.notes_page.is_tasks_tab():
                self.notes_page.task_input.setFocus()
            elif not self.notes_page.preview_mode:
                self.notes_page.editor.setFocus()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sr = self.shape_rect()
        if self.dragging or self.mode == "orb":
            r = min(self.sw, self.sh) / 2.0
            p.setBrush(QColor("#000"))
            p.setPen(QPen(QColor("#3a3a3c"), 1.2))
            p.drawRoundedRect(QRectF(sr).adjusted(0.6, 0.6, -0.6, -0.6), r, r)
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000")); r = min(30.0, min(self.sw, self.sh) / 2)
        p.drawRoundedRect(QRectF(sr), r, r)
        if self.edge == "top": p.drawRect(sr.x(), sr.y(), sr.width(), int(r))
        elif self.edge == "bottom": p.drawRect(sr.x(), sr.bottom() - int(r) + 1, sr.width(), int(r))
        elif self.edge == "left": p.drawRect(sr.x(), sr.y(), int(r), sr.height())
        elif self.edge == "right": p.drawRect(sr.right() - int(r) + 1, sr.y(), int(r), sr.height())

    # ----- pages -----
    def _nav_pill(self, glyph, label, active, tip, cb):
        b = QPushButton()
        b.setFixedHeight(30)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        bg = BLUE if active else DARK
        hov = "#2997ff" if active else "#2c2c2e"
        b.setStyleSheet(
            f"QPushButton{{background:{bg};border:none;border-radius:15px}}"
            f"QPushButton:hover{{background:{hov}}}"
        )
        hl = QHBoxLayout(b)
        hl.setContentsMargins(9, 0, 10, 0)
        hl.setSpacing(5)
        ic = QLabel(glyph)
        ic.setFont(icon_font(12))
        ic.setStyleSheet("color:#fff;background:transparent")
        ic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        tx = QLabel(label)
        tx.setStyleSheet("color:#fff;background:transparent;font-size:12px;font-weight:600")
        tx.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        hl.addWidget(ic)
        hl.addWidget(tx)
        b.setFixedWidth(ic.sizeHint().width() + tx.sizeHint().width() + 25)
        b.clicked.connect(cb)
        return b

    def shell(self, inner, active_mode=None):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 12, 16, 16)
        v.setSpacing(10)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(5)
        for m_key, label, glyph, tip in NAV_ITEMS:
            nav.addWidget(
                self._nav_pill(
                    glyph,
                    label,
                    m_key == active_mode,
                    tip,
                    lambda _, m=m_key: self.go(m),
                )
            )
        nav.addStretch()
        sb = ibtn(G["search"], 30, 13, DARK, "#fff", lambda: self.open_launcher(True))
        sb.setToolTip("Quick Launcher (Ctrl+Alt+Space · Ctrl+K)")
        nav.addWidget(sb)
        cg = ibtn(G["cog"], 30, 13, DARK, "#fff", self.settings_menu)
        cg.setToolTip("Settings & Shortcuts")
        nav.addWidget(cg)
        v.addLayout(nav)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background:#1c1c1e")
        v.addWidget(sep)

        v.addWidget(inner, 1)
        return w

    def page_collapsed(self):
        w = QWidget(); w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h = QHBoxLayout(w); h.setContentsMargins(14, 0, 14, 0); h.setSpacing(8)
        h.addWidget(Mascot())
        self.shelf_badge = QLabel("")
        self.shelf_badge.setStyleSheet(f"background:{DARK};color:{GRAY};border-radius:9px;padding:2px 7px;font-size:11px;font-weight:600")
        self.shelf_badge.hide()
        h.addWidget(self.shelf_badge)
        h.addStretch()
        self.mini = QLabel(""); self.mini.setStyleSheet("color:#fff;font-weight:600;font-size:13px")
        self.eq = Eq(); h.addWidget(self.mini); h.addWidget(self.eq); return w

    def page_collapsed_v(self):
        w = QWidget(); w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        v = QVBoxLayout(w); v.setContentsMargins(0, 14, 0, 14)
        v.addWidget(Mascot(), 0, Qt.AlignmentFlag.AlignHCenter); v.addStretch()
        self.mini_v = QLabel(""); self.mini_v.setStyleSheet("color:#fff;font-weight:600;font-size:13px")
        self.mini_v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.mini_v, 0, Qt.AlignmentFlag.AlignHCenter); return w

    def page_collapsed_orb(self):
        w = QWidget(); w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(Mascot(28), 0, Qt.AlignmentFlag.AlignCenter)
        return w

    def page_player(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(10)
        self.player_hd = QLabel("Media Hub"); self.player_hd.setStyleSheet("font-size:22px;font-weight:700"); v.addWidget(self.player_hd)

        # ----- Active Now Playing view -----
        self.player_active = QWidget()
        mid = QHBoxLayout(self.player_active); mid.setContentsMargins(0, 0, 0, 0); mid.setSpacing(20)
        self.art = QLabel(); self.art.setFixedSize(150, 150); mid.addWidget(self.art, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout(); info.setSpacing(2)
        self.title = QLabel("Nothing playing"); self.title.setStyleSheet("font-size:24px;font-weight:700")
        self.artist = QLabel("Play something in any app"); self.artist.setStyleSheet(f"font-size:16px;color:{GRAY}")
        for l in (self.title, self.artist): l.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info.addWidget(self.title); info.addWidget(self.artist); info.addSpacing(8)
        self.prog = Bar(BLUE, 8); self.prog.changed.connect(lambda f: self.m and self.media.cmd("seek", f * self.m["end"]))
        info.addWidget(self.prog)
        tr = QHBoxLayout(); self.t0, self.t1 = QLabel("0:00"), QLabel("-0:00")
        for l in (self.t0, self.t1): l.setStyleSheet(f"color:{GRAY};font-size:12px;font-weight:600")
        tr.addWidget(self.t0); tr.addStretch(); tr.addWidget(self.t1); info.addLayout(tr)
        ct = QHBoxLayout(); ct.addStretch()
        ct.addWidget(ibtn(G["prev"], 48, 22, "transparent", cb=lambda: self.media.cmd("prev")))
        self.playb = ibtn(G["play"], 66, 26, "#fff", "#000", cb=lambda: self.media.cmd("toggle")); ct.addWidget(self.playb)
        ct.addWidget(ibtn(G["next"], 48, 22, "transparent", cb=lambda: self.media.cmd("next"))); ct.addStretch()
        info.addLayout(ct); mid.addLayout(info, 1)
        self.player_active.hide()
        v.addWidget(self.player_active, 1)

        # ----- Idle Media Hub view -----
        self.player_idle = QWidget()
        idl = QHBoxLayout(self.player_idle); idl.setContentsMargins(0, 0, 0, 0); idl.setSpacing(16)

        clock_card = QFrame()
        clock_card.setFixedWidth(188)
        clock_card.setStyleSheet("QFrame{background:#161618;border:1px solid #2c2c2e;border-radius:18px}")
        cc = QVBoxLayout(clock_card); cc.setContentsMargins(12, 14, 12, 14); cc.setSpacing(6)
        cc.addWidget(Mascot(34), 0, Qt.AlignmentFlag.AlignCenter)
        sb_pill = QLabel("STANDBY")
        sb_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_pill.setStyleSheet(f"border:none;background:#232326;color:{GRAY};border-radius:8px;padding:2px 8px;font-size:10px;font-weight:700;letter-spacing:1px")
        cc.addWidget(sb_pill, 0, Qt.AlignmentFlag.AlignCenter)
        cc.addStretch()
        self.idle_clock = QLabel("12:00 PM")
        self.idle_clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.idle_clock.setStyleSheet("border:none;font-size:24px;font-weight:700;color:#fff")
        self.idle_date = QLabel("")
        self.idle_date.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.idle_date.setStyleSheet(f"border:none;font-size:12px;font-weight:600;color:{GRAY}")
        cc.addWidget(self.idle_clock)
        cc.addWidget(self.idle_date)
        idl.addWidget(clock_card)

        rc = QVBoxLayout(); rc.setSpacing(10)
        rt = QLabel("Ready for Music"); rt.setStyleSheet("font-size:19px;font-weight:700;color:#fff")
        rs = QLabel("Jump back into a player or check your workspace"); rs.setStyleSheet(f"font-size:12px;color:{GRAY}")
        rc.addWidget(rt); rc.addWidget(rs)

        qrow = QHBoxLayout(); qrow.setSpacing(8)
        res_btn = QPushButton("Resume")
        res_btn.setFixedHeight(32)
        res_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        res_btn.setStyleSheet(
            f"QPushButton{{background:{BLUE};color:#fff;border:none;border-radius:16px;padding:0 14px;font-size:12px;font-weight:700}}"
            "QPushButton:hover{background:#2997ff}"
        )
        res_btn.clicked.connect(lambda: self.media.cmd("toggle"))
        qrow.addWidget(res_btn)

        for label, accent, url in (
            ("YT Music", "#ff453a", "https://music.youtube.com"),
            ("Spotify", "#1db954", "https://open.spotify.com"),
            ("YouTube", "#ff3b30", "https://youtube.com"),
        ):
            b = QPushButton(label)
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                f"QPushButton{{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:16px;padding:0 12px;font-size:12px;font-weight:600}}"
                f"QPushButton:hover{{border-color:{accent};background:#252528}}"
            )
            b.clicked.connect(lambda _, u=url: webbrowser.open(u))
            qrow.addWidget(b)
        qrow.addStretch()
        rc.addLayout(qrow)

        snap = QHBoxLayout(); snap.setSpacing(8)
        def make_stat_pill(cb):
            b = QPushButton("")
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton{background:#161618;color:#fff;border:1px solid #2c2c2e;border-radius:12px;padding:0 12px;font-size:12px;font-weight:600}"
                "QPushButton:hover{background:#232326;border-color:#3a3a3c}"
            )
            b.clicked.connect(cb)
            return b

        self.idle_tasks_btn = make_stat_pill(lambda: self.go("notes"))
        self.idle_shelf_btn = make_stat_pill(lambda: self.go("shelf"))
        focus_pill = make_stat_pill(lambda: self.start_timer(1500, "Focus"))
        focus_pill.setText("25m Focus")
        snap.addWidget(self.idle_tasks_btn)
        snap.addWidget(self.idle_shelf_btn)
        snap.addWidget(focus_pill)
        snap.addStretch()
        rc.addLayout(snap)
        rc.addStretch()
        idl.addLayout(rc, 1)
        v.addWidget(self.player_idle, 1)

        vr = QHBoxLayout(); self.vicon = QLabel(G["vol"]); self.vicon.setFont(icon_font(18)); vr.addWidget(self.vicon)
        self.vbar = Bar("#e5e5ea", 22, live=True); self.vbar.changed.connect(self.set_volume); vr.addWidget(self.vbar, 1)
        v.addLayout(vr); self.set_art(None); self.refresh_idle_summary(); return w

    def page_timer(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0)
        self.t_title = QLabel("Timer"); self.t_title.setStyleSheet("font-size:22px;font-weight:700"); v.addWidget(self.t_title)
        v.addStretch()
        self.t_big = QLabel("10:00"); self.t_big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.t_big.setStyleSheet("font-size:64px;font-weight:700"); v.addWidget(self.t_big)
        r = QHBoxLayout(); r.addStretch()
        for m in (5, 10, 25, 45): r.addWidget(chip(f"{m} min", lambda _, m=m: self.set_timer(m * 60)))
        r.addStretch(); v.addLayout(r); v.addSpacing(10)
        r = QHBoxLayout(); r.addStretch()
        r.addWidget(ibtn("\uE738", 44, 16, cb=lambda: self.adjust(-60)))
        self.t_btn = ibtn(G["play"], 66, 26, "#fff", "#000", cb=self.timer_toggle); r.addWidget(self.t_btn)
        r.addWidget(ibtn("\uE710", 44, 16, cb=lambda: self.adjust(60)))
        r.addWidget(ibtn("\uE72C", 44, 16, cb=lambda: self.set_timer(self.t_total or 600)))
        r.addStretch(); v.addLayout(r); v.addStretch(); self.set_timer(600); return w

    def page_launcher(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(18, 0, 18, 0); v.setSpacing(0)
        hd = QHBoxLayout(); hd.setContentsMargins(4, 0, 4, 0); hd.addWidget(Mascot(30))
        self.input = Input(); self.input.setPlaceholderText("Type what you want to do")
        self.input.setStyleSheet("QLineEdit{background:transparent;border:none;color:#fff;font-size:24px;padding:0 10px;"
                                 "selection-background-color:#0a84ff}")
        self.input.textChanged.connect(lambda t: self.populate(t)); self.input.nav.connect(self.nav)
        self.input.enter.connect(self.run_sel); self.input.esc.connect(lambda: self.go("collapsed"))
        hd.addWidget(self.input, 1)
        self.hint = QLabel("↓ Suggestions     Esc"); self.hint.setStyleSheet(f"color:{GRAY};font-size:14px;font-weight:600")
        hd.addWidget(self.hint); hd.setSpacing(8)
        hw = QWidget(); hw.setFixedHeight(70); hw.setLayout(hd); v.addWidget(hw)
        self.list = QListWidget(); self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setStyleSheet("QListWidget{background:transparent;border:none;border-top:1px solid #2c2c2e;outline:none}"
                                "QListWidget::item{border-radius:12px}QListWidget::item:selected{background:#06121f}")
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(lambda _: self.run_sel()); self.list.currentRowChanged.connect(self.mark_sel)
        v.addWidget(self.list, 1)
        self.foot = QLabel("↑↓ Navigate     ↵ Open     Esc"); self.foot.setFixedHeight(34)
        self.foot.setStyleSheet(f"color:{GRAY};font-size:12px;font-weight:600;border-top:1px solid #2c2c2e")
        self.foot.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter); v.addWidget(self.foot)
        self.list.hide(); self.foot.hide(); return w

    def page_system(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(8)
        hr = QHBoxLayout()
        hd = QLabel("System Monitor"); hd.setStyleSheet("font-size:22px;font-weight:700")
        self.sys_net_lbl = QLabel("↓ 0 KB/s · ↑ 0 KB/s")
        self.sys_net_lbl.setStyleSheet(f"background:{DARK};color:{GRAY};border-radius:10px;padding:4px 10px;font-size:11px;font-weight:600")
        hr.addWidget(hd); hr.addStretch(); hr.addWidget(self.sys_net_lbl)
        v.addLayout(hr)

        def make_stat(title, color):
            card = QFrame()
            card.setStyleSheet("background:#1c1c1e;border:1px solid #2c2c2e;border-radius:12px")
            cl = QVBoxLayout(card); cl.setContentsMargins(12, 8, 12, 9); cl.setSpacing(5)
            top = QHBoxLayout()
            lbl = QLabel(title); lbl.setStyleSheet("border:none;font-size:13px;font-weight:700;color:#fff")
            val = QLabel("--"); val.setAlignment(Qt.AlignmentFlag.AlignRight); val.setStyleSheet(f"border:none;font-size:12px;font-weight:600;color:{GRAY}")
            top.addWidget(lbl); top.addStretch(); top.addWidget(val)
            bar = Bar(color, 7, live=False, ro=True)
            cl.addLayout(top); cl.addWidget(bar)
            return card, bar, val

        self.sys_cpu_row, self.sys_cpu_bar, self.sys_cpu_val = make_stat("CPU", "#ff453a")
        self.sys_ram_row, self.sys_ram_bar, self.sys_ram_val = make_stat("Memory", BLUE)
        self.sys_disk_row, self.sys_disk_bar, self.sys_disk_val = make_stat("Disk (C:)", "#ffd60a")
        self.sys_bat_row, self.sys_bat_bar, self.sys_bat_val = make_stat("Battery", "#34c759")

        v.addWidget(self.sys_cpu_row)
        v.addWidget(self.sys_ram_row)
        v.addWidget(self.sys_disk_row)
        v.addWidget(self.sys_bat_row)
        v.addStretch()
        return w

    def load_bookmarks(self):
        try:
            import json
            if os.path.exists(str(Path.home() / ".notch_bookmarks.json")):
                with open(str(Path.home() / ".notch_bookmarks.json"), "r") as f: self.bmarks = json.load(f)
            else:
                self.bmarks = {
                    "yt": {"name": "YouTube", "url": "https://youtube.com", "app": "Default"},
                    "gm": {"name": "Gmail", "url": "https://mail.google.com", "app": "Default"}
                }
                self.save_bookmarks()
        except Exception: self.bmarks = {}
        
    def save_bookmarks(self):
        import json
        with open(str(Path.home() / ".notch_bookmarks.json"), "w") as f: json.dump(self.bmarks, f, indent=4)

    def page_bookmarks(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0)
        r = QHBoxLayout(); r.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton(G["back"]); btn.setFixedSize(32, 32); btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet("QPushButton{background:transparent;border:none;font-family:'Segoe MDL2 Assets';font-size:20px}")
        btn.clicked.connect(lambda: self.go("mixer"))
        hd = QLabel("Bookmarks"); hd.setStyleSheet("font-size:22px;font-weight:700")
        r.addWidget(btn); r.addWidget(hd); r.addStretch()
        v.addLayout(r)
        
        self.bm_scroll = QScrollArea(); self.bm_scroll.setWidgetResizable(True)
        self.bm_scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.bm_content = QWidget(); self.bm_content.setStyleSheet("background:transparent")
        self.bm_v = QVBoxLayout(self.bm_content); self.bm_v.setContentsMargins(0, 10, 0, 0)
        self.bm_scroll.setWidget(self.bm_content)
        v.addWidget(self.bm_scroll, 1)
        return w
        
    def refresh_bookmarks_ui(self):
        while self.bm_v.count():
            item = self.bm_v.takeAt(0)
            if item.widget(): item.widget().deleteLater()
            
        form = QWidget(); fh = QHBoxLayout(form); fh.setContentsMargins(0, 0, 0, 10)
        sc = QLineEdit(); sc.setPlaceholderText("Shortcut"); sc.setFixedWidth(80)
        nm = QLineEdit(); nm.setPlaceholderText("Name")
        ur = QLineEdit(); ur.setPlaceholderText("URL")
        ap = QLineEdit(); ap.setPlaceholderText("App (or Default)")
        for lw in (sc, nm, ur, ap): lw.setStyleSheet("background:#2c2c2e;border:none;padding:5px;border-radius:5px")
        
        save = QPushButton(G["play"]); save.setFixedSize(30, 30); save.setFont(icon_font(12))
        save.setStyleSheet("background:#34c759;border-radius:15px;color:#000")
        def do_save():
            if sc.text().strip() and ur.text().strip():
                self.bmarks[sc.text().strip()] = {
                    "name": nm.text().strip() or sc.text().strip(),
                    "url": ur.text().strip(),
                    "app": ap.text().strip() or "Default"
                }
                self.save_bookmarks(); self.refresh_bookmarks_ui()
        save.clicked.connect(do_save)
        
        for lw in (sc, nm, ur, ap, save): fh.addWidget(lw)
        self.bm_v.addWidget(form)
        
        for sc_key, bm in list(self.bmarks.items()):
            row = QWidget(); h = QHBoxLayout(row); h.setContentsMargins(0, 5, 0, 5)
            pill = QLabel(sc_key); pill.setFixedWidth(40); pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setStyleSheet("background:#0a84ff;border-radius:8px;font-weight:600;padding:2px;color:#fff")
            lbl = QLabel(f"{bm['name']} - {bm['app']}\n{bm['url']}"); lbl.setStyleSheet("font-size:13px;color:#fff")
            lbl.setWordWrap(True)
            delb = QPushButton(G["x"]); delb.setFixedSize(24, 24); delb.setFont(icon_font(12))
            delb.setStyleSheet("background:#ff3b30;border-radius:12px;color:#fff")
            delb.clicked.connect(lambda _, k=sc_key: self.delete_bookmark(k))
            h.addWidget(pill); h.addWidget(lbl, 1); h.addWidget(delb)
            self.bm_v.addWidget(row)
        self.bm_v.addStretch()
        
    def delete_bookmark(self, key):
        if key in self.bmarks:
            del self.bmarks[key]; self.save_bookmarks(); self.refresh_bookmarks_ui()

    # ----- window behaviour -----
    def set_busy(self, v):
        self.busy = bool(v)
        if not self.busy and self.mode != "collapsed" and not self.pinned:
            QTimer.singleShot(50, self._collapse_if_inactive)

    def _collapse_if_inactive(self):
        if self.mode != "collapsed" and not self.busy and not self.pinned and QApplication.activeWindow() is None:
            self.collapse()
    def toggle_pin(self):
        self.pinned = not self.pinned
        self.shelf_page.set_pinned_visual(self.pinned)
        self.notes_page.set_pinned_visual(self.pinned)
    def update_shelf_badge(self, count):
        if not hasattr(self, "shelf_badge"): return
        if count > 0:
            self.shelf_badge.setText(f"{count} shelf")
            self.shelf_badge.show()
        else:
            self.shelf_badge.hide()

    def dragEnterEvent(self, e):
        if self.shelf_page.can_accept(e.mimeData()):
            self._drag_leave_t.stop()
            e.acceptProposedAction()
            self.shelf_page.set_drag_highlight(True)
            if self.mode != "shelf":
                self._drag_auto_opened = (self.mode == "collapsed")
                self.go("shelf")
    def dragMoveEvent(self, e):
        if self.shelf_page.can_accept(e.mimeData()):
            self._drag_leave_t.stop()
            e.acceptProposedAction()
    def dragLeaveEvent(self, e):
        self.shelf_page.set_drag_highlight(False)
        if self._drag_auto_opened:
            self._drag_leave_t.start()
    def _on_drag_leave_timeout(self):
        if self._drag_auto_opened and self.mode == "shelf" and not self.pinned and not self.underMouse():
            self._drag_auto_opened = False
            self.collapse()
    def dropEvent(self, e):
        self._drag_leave_t.stop()
        self.shelf_page.set_drag_highlight(False)
        self._drag_auto_opened = False
        if self.shelf_page.ingest_mime(e.mimeData()):
            e.acceptProposedAction()
            if self.mode != "shelf":
                self.go("shelf")

    def collapse(self): self.go("collapsed")
    def auto_collapse(self):
        if self.mode in ("player", "timer") and not self.busy and not self.underMouse(): self.collapse()
    def enterEvent(self, e): self.leave_t.stop()
    def leaveEvent(self, e):
        if self.mode in ("player", "timer"): self.leave_t.start()
    def mousePressEvent(self, e):
        if self.mode == "collapsed" and e.button() == Qt.MouseButton.LeftButton:
            self.drag_start = e.globalPosition().toPoint()
            self.drag_pos0 = self.pos()
            self.dragged = False
    def mouseMoveEvent(self, e):
        if self.mode in ("collapsed", "orb") and hasattr(self, 'drag_start') and self.drag_start is not None:
            if self.dragged and not (e.buttons() & Qt.MouseButton.LeftButton):
                self._finish_drag()
                return
            gpos = e.globalPosition().toPoint()
            diff = gpos - self.drag_start
            if not self.dragged and diff.manhattanLength() > 5:
                self.dragged = True
                self.dragging = True
                self.grabMouse()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.go("orb")
            if self.dragged:
                self.move(gpos.x() - self.W // 2, gpos.y() - self.H // 2)
    def _finish_drag(self):
        if self.mouseGrabber() is self:
            self.releaseMouse()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.dragging = False
        cx, cy = self.x() + self.W // 2, self.y() + self.H // 2
        scr_obj = QApplication.screenAt(QPoint(cx, cy)) or QApplication.primaryScreen()
        scr = scr_obj.geometry()
        d_top, d_bottom = cy - scr.top(), scr.bottom() - cy
        d_left, d_right = cx - scr.left(), scr.right() - cx
        min_d = min(d_top, d_bottom, d_left, d_right)

        if min_d == d_top:
            self.edge = "top"
            nx = max(scr.left(), min(cx - self.W // 2, scr.right() - self.W + 1))
            ny = scr.top()
        elif min_d == d_bottom:
            self.edge = "bottom"
            nx = max(scr.left(), min(cx - self.W // 2, scr.right() - self.W + 1))
            ny = scr.bottom() - self.H + 1
        elif min_d == d_left:
            self.edge = "left"
            nx = scr.left()
            ny = max(scr.top(), min(cy - self.H // 2, scr.bottom() - self.H + 1))
        else:
            self.edge = "right"
            nx = scr.right() - self.W + 1
            ny = max(scr.top(), min(cy - self.H // 2, scr.bottom() - self.H + 1))
        self.move(nx, ny)
        self.go("collapsed")
        self.drag_start = None
        self.dragged = False
    def mouseReleaseEvent(self, e):
        if self.mode in ("collapsed", "orb"):
            if self.mouseGrabber() is self:
                self.releaseMouse()
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if not getattr(self, 'dragged', False):
                self.drag_start = None
                self.dragged = False
                self.go("timer" if self.t_run else "player")
            else:
                self._finish_drag()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape: self.collapse()
    def event(self, e):
        if e.type() == QEvent.Type.WindowDeactivate and self.mode not in ("collapsed", "orb") and not self.busy and not self.pinned:
            QTimer.singleShot(0, self.collapse)
        return super().event(e)

    def hotkey_launcher(self):
        if self.mode == "launcher": self.collapse()
        else: self.open_launcher()

    def hotkey_notch(self):
        if self.mode in ("player", "timer", "system", "clipboard", "mixer", "bookmarks", "shelf", "notes"): self.collapse()
        else: self.go("timer" if self.t_run else "player")

    def hotkey_mode(self, mode):
        if self.mode == mode:
            self.collapse()
        else:
            self.go(mode)
            self.raise_()
            force_focus(int(self.winId()))

    # ----- launcher -----
    def open_launcher(self, suggest=False):
        self.input.clear(); self.populate("", suggest, force_go=True)

    def copy_and_collapse(self, text):
        QApplication.clipboard().setText(text)
        self.collapse()

    def _quick_note(self, text):
        self.notes_page.append_quick_note(text)
        self.go("notes")

    def _quick_task(self, text):
        self.notes_page.append_quick_task(text)
        self.go("notes")

    def _match_score(self, ql, terms):
        best = None
        for t in terms:
            tl = t.lower()
            if tl.startswith(ql):
                s = 0
            elif any(w.startswith(ql) for w in re.split(r"\W+", tl) if w):
                s = 1
            elif len(ql) >= 2 and ql in tl:
                s = 2
            else:
                continue
            if best is None or s < best:
                best = s
        return best

    def results_for(self, q):
        ql = q.strip().lower(); out = []
        if not ql:
            return [R("Tasks & Scratchpad", "Notch · Ctrl+Alt+T", None, G["tasks"], lambda: self.go("notes")),
                    R("File Shelf", "Notch · Ctrl+Alt+S", None, G["shelf"], lambda: self.go("shelf")),
                    R("Control Center", "Notch · Ctrl+Alt+M", None, G["mixer"], lambda: self.go("mixer")),
                    R("Clipboard History", "Notch · Ctrl+Alt+V", None, G["clip"], lambda: self.go("clipboard")),
                    R("System Monitor", "Notch · Ctrl+Alt+P", None, G["sys"], lambda: self.go("system")),
                    R("Start 25 min focus", "Notch · Ctrl+Alt+F", None, G["timer"], lambda: self.start_timer(1500, "Focus"))]

        # 1. NotchApp instant commands (calculator, unit conversion, timers, quick add)
        try:
            if re.match(r'^[\d\.\+\-\*\/\(\)\s\%\^]+$', ql) and any(op in ql for op in "+-*/%^"):
                res = eval(ql.replace('^', '**'))
                val = f"{res:g}" if isinstance(res, float) else str(res)
                out.append(R(f"= {val}", "Notch · Calculator", None, "\uE8EF", lambda v=val: self.copy_and_collapse(v)))
        except Exception: pass

        m = re.match(r'^([\d\.]+)\s*(kg|lbs|c|f|km|mi|m|cm|in|ft)\s*(?:to|in)\s*(kg|lbs|c|f|km|mi|m|cm|in|ft)$', ql)
        if m:
            v, u1, u2 = float(m.group(1)), m.group(2), m.group(3)
            c_key = f"{u1}-{u2}"
            convs = {
                'kg-lbs': lambda x: x * 2.20462, 'lbs-kg': lambda x: x / 2.20462,
                'c-f': lambda x: (x * 9/5) + 32, 'f-c': lambda x: (x - 32) * 5/9,
                'km-mi': lambda x: x * 0.621371, 'mi-km': lambda x: x / 0.621371,
                'm-ft': lambda x: x * 3.28084, 'ft-m': lambda x: x / 3.28084,
                'cm-in': lambda x: x / 2.54, 'in-cm': lambda x: x * 2.54
            }
            if c_key in convs:
                ans = convs[c_key](v)
                val = f"{ans:.2f} {u2}"
                out.append(R(f"= {val}", "Notch · Unit Conversion", None, "\uE8EF", lambda v=val: self.copy_and_collapse(v)))

        m = re.match(r"^(timer|focus)\s*(\d+)?$", ql)
        if m:
            n = int(m.group(2) or (25 if m.group(1) == "focus" else 10))
            out.append(R(f"Start {n} min {m.group(1)}", "Notch · Timer", None, G["timer"],
                         lambda n=n, l=m.group(1).title(): self.start_timer(n * 60, l)))
        m = re.match(r"^(?:todo|task)\s+(.+)$", q.strip(), re.IGNORECASE)
        if m:
            ttxt = m.group(1).strip()
            out.append(R(f"Add task: {ttxt}", "Notch · Tasks", None, G["check"], lambda t=ttxt: self._quick_task(t)))
        m = re.match(r"^note\s+(.+)$", q.strip(), re.IGNORECASE)
        if m:
            ntxt = m.group(1).strip()
            out.append(R(f"Add note: {ntxt}", "Notch · Scratchpad", None, G["note"], lambda t=ntxt: self._quick_note(t)))

        # 2. NotchApp built-in features (always prioritized above laptop apps & files)
        notch_features = [
            ("File Shelf", "Notch · Utilities · Ctrl+Alt+S", G["shelf"], ("shelf", "file shelf", "drop", "park", "tray"), lambda: self.go("shelf")),
            ("Now Playing", "Notch · Media · Ctrl+Alt+N", G["music"], ("media", "music", "now playing", "player", "song", "audio"), lambda: self.go("player")),
            ("Tasks & Scratchpad", "Notch · Utilities · Ctrl+Alt+T", G["tasks"], ("tasks", "todo", "notes", "scratchpad", "checklist", "memo"), lambda: self.go("notes")),
            ("Focus Timer", "Notch · Timer · Ctrl+Alt+F", G["timer"], ("timer", "focus", "pomodoro", "countdown", "alarm"), lambda: self.go("timer")),
            ("Control Center & Mixer", "Notch · Utilities · Ctrl+Alt+M", G["mixer"], ("mixer", "control center", "volume", "sound mixer"), lambda: self.go("mixer")),
            ("Clipboard History", "Notch · Utilities · Ctrl+Alt+V", G["clip"], ("clipboard", "clips", "history", "paste", "copied"), lambda: self.go("clipboard")),
            ("System Monitor", "Notch · System · Ctrl+Alt+P", G["sys"], ("system monitor", "cpu", "ram", "memory", "battery", "stats"), lambda: self.go("system")),
            ("Bookmarks Manager", "Notch · Utilities", G["web"], ("bookmarks", "links", "urls", "favorites"), lambda: self.go("bookmarks")),
            ("Mute / Unmute All", "Notch · Quick Action", G["mute"], ("mute", "unmute", "silence"), self.toggle_mute),
            ("Lock PC", "Notch · System Action", G["lock"], ("lock pc", "lock screen"), lambda: subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])),
        ]
        feat_hits = []
        for idx, (title, sub, glyph, kws, fn) in enumerate(notch_features):
            sc = self._match_score(ql, (title,) + kws)
            if sc is not None:
                feat_hits.append((sc, idx, R(title, sub, None, glyph, fn)))
        feat_hits.sort(key=lambda x: (x[0], x[1]))
        for _, _, r in feat_hits:
            out.append(r)

        # 3. NotchApp saved bookmarks (also prioritized above laptop apps & files)
        bm_hits = []
        for sc_key, bm in getattr(self, "bmarks", {}).items():
            name, url, app = bm["name"], bm["url"], bm["app"]
            sc = self._match_score(ql, (sc_key, name))
            if sc is not None:
                def open_bm(u=url, a=app):
                    if a.lower() == "default": webbrowser.open(u)
                    else:
                        try: subprocess.Popen(f'start {a} "{u}"', shell=True)
                        except Exception: webbrowser.open(u)
                bm_hits.append((sc, len(name), R(f"Open {name}", f"Notch · Bookmark ({app})", None, G["web"], open_bm)))
        bm_hits.sort(key=lambda x: (x[0], x[1]))
        for _, _, r in bm_hits:
            out.append(r)

        # 4. Laptop apps & Windows Settings (lower priority than NotchApp features)
        cands = [(n, p, None) for n, p in self.apps] + [(n, None, u) for n, u in SETTINGS]
        ranked = []
        for n, p, u in cands:
            nl = n.lower()
            s = 0 if nl.startswith(ql) else 1 if any(x.startswith(ql) for x in re.split(r"\W+", nl)) else 2 if ql in nl else None
            if s is not None: ranked.append((s, len(n), n, p, u))
        ranked.sort()
        for s, _, n, p, u in ranked[:max(6 - len(out), 0)]:
            if p: out.append(R(n, "App", p, None, lambda p=p: os.startfile(p)))
            else: out.append(R(n, "System Settings", None, G["cog"], lambda u=u: os.startfile(u)))

        # 5. Laptop files on Desktop / Documents (lowest local priority)
        if len(ql) >= 3 and len(out) < 6:
            try:
                home = Path.home()
                for d in (home / 'Desktop', home / 'Documents'):
                    if not d.exists(): continue
                    for f in d.iterdir():
                        if ql in f.name.lower() and len(out) < 6:
                            out.append(R(f.name, f"File - {d.name}", str(f), None, lambda f=str(f): os.startfile(f)))
            except Exception: pass

        # 6. Web fallback (only when no NotchApp feature, app, setting, or file matched, or explicit domain)
        is_domain = bool(re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", ql))
        if is_domain and len(out) < 6:
            out.append(R(f"Open {q.strip()}", "Website", None, G["web"], lambda: webbrowser.open("https://" + q.strip())))
        if not out:
            out.append(R(f"Search Google for '{q.strip()}'", "Web Search", None, G["search"],
                         lambda: webbrowser.open("https://www.google.com/search?q=" + quote(q.strip()))))
        return out[:6]

    def populate(self, q, force=False, force_go=False):
        self.results = self.results_for(q) if (q.strip() or force) else []
        self.list.blockSignals(True); self.list.clear()
        for r in self.results:
            it = QListWidgetItem(); it.setSizeHint(QSize(0, 56)); self.list.addItem(it)
            self.list.setItemWidget(it, self.row(r))
        self.list.blockSignals(False)
        n = len(self.results); self.list.setVisible(n > 0); self.foot.setVisible(n > 0)
        self.hint.setVisible(not q.strip() and n == 0)
        if n: self.list.setCurrentRow(0); self.mark_sel(0)
        if self.mode == "launcher" or force_go: self.go("launcher", 70 + (n * 56 + 14 + 34 if n else 0))

    def row(self, r):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(12, 4, 12, 4); h.setSpacing(14)
        ic = QLabel(); ic.setFixedSize(38, 38); ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if r.path: ic.setPixmap(self.icons.icon(QFileInfo(r.path)).pixmap(32, 32))
        else:
            ic.setText(r.glyph); ic.setFont(icon_font(18)); ic.setStyleSheet(f"background:{DARK};border-radius:9px;color:#fff")
        v = QVBoxLayout(); v.setSpacing(0); w.t = QLabel(r.title); w.t.setStyleSheet("font-size:16px;font-weight:600")
        s = QLabel(r.sub); s.setStyleSheet(f"color:{GRAY};font-size:12px")
        v.addWidget(w.t); v.addWidget(s); h.addWidget(ic); h.addLayout(v, 1); return w

    def mark_sel(self, row):
        for i in range(self.list.count()):
            w = self.list.itemWidget(self.list.item(i))
            if w: w.t.setStyleSheet(f"font-size:16px;font-weight:600;color:{BLUE if i == row else '#fff'}")

    def nav(self, d):
        if not self.results:
            if d > 0 and not self.input.text().strip(): self.populate("", True)
            return
        self.list.setCurrentRow((self.list.currentRow() + d) % len(self.results))

    def run_sel(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.results):
            fn = self.results[i].fn; self.collapse()
            try: fn()
            except Exception: pass

    # ----- media / volume -----
    def refresh_idle_summary(self):
        if not hasattr(self, "idle_clock"):
            return
        from datetime import datetime
        now = datetime.now()
        self.idle_clock.setText(now.strftime("%I:%M %p").lstrip("0"))
        self.idle_date.setText(now.strftime("%a, %b %d"))
        pending = sum(
            sum(1 for x in t.get("tasks", []) if not x.get("done"))
            for t in self.notes_page.tabs
            if self.notes_page.is_tasks_tab(t)
        )
        shelf_n = len(self.shelf_page.items)
        self.idle_tasks_btn.setText(f"{pending} Task" + ("" if pending == 1 else "s"))
        self.idle_shelf_btn.setText(f"{shelf_n} Shelf File" + ("" if shelf_n == 1 else "s"))

    def on_media(self, d):
        if d.get("none"):
            self.m = None; self.title.setText("Nothing playing"); self.artist.setText("Play something in any app")
            self.eq.playing = False; self.playb.setText(G["play"]); self.set_art(None)
            self.player_hd.setText("Media Hub")
            self.player_active.hide()
            self.player_idle.show()
            self.refresh_idle_summary()
            return
        self.m_rx_ts = time.time()
        self.player_hd.setText("Now Playing")
        self.player_idle.hide()
        self.player_active.show()
        if not self.m or self.m["title"] != d["title"] or self.m["playing"] != d["playing"] or abs(self.m["pos"] - d["pos"]) > 3:
            self.m = d; self.m_ts = time.time()
        else:
            self.m["title"] = d["title"]; self.m["artist"] = d["artist"]
            if "thumb" in d: self.m["thumb"] = d["thumb"]
        fm = QFontMetrics(self.title.font())
        self.title.setText(fm.elidedText(self.m["title"] or "Unknown", Qt.TextElideMode.ElideRight, 420))
        self.artist.setText(self.m["artist"] or ""); self.eq.playing = self.m["playing"]
        self.playb.setText(G["pause"] if self.m["playing"] else G["play"])
        if "thumb" in d: self.set_art(d["thumb"])

    def set_art(self, data):
        pm = QPixmap()
        if data and pm.loadFromData(data): self.art.setPixmap(rounded(pm, 150, 22)); self.art.setStyleSheet(""); return
        self.art.setPixmap(QPixmap()); self.art.setText(G["music"]); self.art.setFont(icon_font(48))
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art.setStyleSheet(f"background:{DARK};border-radius:22px;color:{GRAY}")

    def sample_system(self):
        try:
            import psutil
            now = time.time()
            cpu = psutil.cpu_percent(interval=None)
            if not self._sys_cpu_ready:
                self._sys_cpu_ready = True
                cpu = 0.0
            freq = psutil.cpu_freq()
            vm = psutil.virtual_memory()
            dk = psutil.disk_usage("C:/")
            bat = psutil.sensors_battery()

            net_now = psutil.net_io_counters()
            dt = max(0.2, now - self._sys_ts)
            if self._sys_net and net_now:
                dl = max(0.0, (net_now.bytes_recv - self._sys_net.bytes_recv) / dt)
                ul = max(0.0, (net_now.bytes_sent - self._sys_net.bytes_sent) / dt)
            else:
                dl = ul = 0.0
            self._sys_net = net_now
            self._sys_ts = now

            def _fmt_rate(bps):
                if bps >= 1024 * 1024:
                    return f"{bps / (1024 * 1024):.1f} MB/s"
                return f"{bps / 1024:.0f} KB/s"

            self.sys_net_lbl.setText(f"↓ {_fmt_rate(dl)} · ↑ {_fmt_rate(ul)}")

            ghz = f" · {freq.current / 1000:.2f} GHz" if freq and freq.current else ""
            self.sys_cpu_val.setText(f"{cpu:.1f}%{ghz}")
            self.sys_cpu_bar.set(cpu / 100.0)

            gb = 1024 ** 3
            self.sys_ram_val.setText(f"{vm.used / gb:.1f} / {vm.total / gb:.1f} GB ({vm.percent:.0f}%)")
            self.sys_ram_bar.set(vm.percent / 100.0)

            self.sys_disk_val.setText(f"{dk.percent:.0f}% · {dk.free / gb:.0f} GB free")
            self.sys_disk_bar.set(dk.percent / 100.0)

            if bat:
                state = "Plugged in" if bat.power_plugged else "On battery"
                if not bat.power_plugged and bat.secsleft > 0:
                    mins = bat.secsleft // 60
                    state = f"{mins // 60}h {mins % 60:02d}m left"
                self.sys_bat_val.setText(f"{bat.percent}% · {state}")
                self.sys_bat_bar.set(bat.percent / 100.0)
            else:
                self.sys_bat_val.setText("N/A")
                self.sys_bat_bar.set(0)
        except Exception:
            pass

    def tick_ui(self):
        if self.m and self.m_rx_ts and (time.time() - self.m_rx_ts) > 5.0:
            self.on_media({"none": True})
        if self.mode == "player" and self.m is None:
            self.refresh_idle_summary()
        if self.mode != "player" and self.mode != "collapsed": return
        if self.m and self.m["end"] > 0:
            pos = self.m["pos"] + ((time.time() - self.m_ts) if self.m["playing"] else 0); pos = min(pos, self.m["end"])
            self.prog.set(pos / self.m["end"]); self.t0.setText(mmss(pos)); self.t1.setText("-" + mmss(self.m["end"] - pos))
        else: self.prog.set(0); self.t0.setText("0:00"); self.t1.setText("-0:00")

    def sync_volume(self):
        try:
            if not self.vol: self.vol = get_volume()
            if self.vol:
                self.vbar.set(self.vol.GetMasterVolumeLevelScalar())
                self.vicon.setText(G["mute"] if self.vol.GetMute() else G["vol"])
                self.control_page.sync_master(self.vol)
        except Exception: 
            self.vol = None

    def set_volume(self, f):
        try: 
            if not self.vol: self.vol = get_volume()
            if self.vol:
                self.vol.SetMasterVolumeLevelScalar(float(f), None)
                self.vbar.set(float(f))
                self.control_page.sync_master(self.vol)
        except Exception: 
            self.vol = None

    def toggle_mute(self):
        try:
            if not self.vol: self.vol = get_volume()
            if self.vol:
                self.vol.SetMute(not self.vol.GetMute(), None)
                self.sync_volume()
        except Exception: pass

    # ----- timer -----
    def set_timer(self, secs):
        self.t_total = self.t_left = secs; self.t_run = False; self.refresh_timer()
    def adjust(self, d):
        if not self.t_run: self.t_total = self.t_left = max(60, self.t_left + d); self.refresh_timer()
    def timer_toggle(self):
        if self.t_left <= 0: self.t_left = self.t_total
        self.t_run = not self.t_run; self.refresh_timer()
    def start_timer(self, secs, label="Timer"):
        self.t_label = label; self.t_total = self.t_left = secs; self.t_run = True; self.refresh_timer(); self.go("timer")
    def tick_timer(self):
        if self.t_run:
            self.t_left -= 1
            if self.t_left <= 0:
                self.t_left, self.t_run = 0, False
                try:
                    for f in (880, 1175, 1480): winsound.Beep(f, 180)
                except Exception: pass
                self.go("timer")
            self.refresh_timer()
    def refresh_timer(self):
        self.t_big.setText(f"{self.t_left // 60:02d}:{self.t_left % 60:02d}"); self.t_title.setText(self.t_label)
        self.t_btn.setText(G["pause"] if self.t_run else G["play"])
        t = f"{self.t_left // 60:02d}:{self.t_left % 60:02d}" if self.t_run else ""
        self.mini.setText(t)
        if hasattr(self, "mini_v"): self.mini_v.setText(t.replace(":", "\n"))

    # ----- settings -----
    def settings_menu(self):
        self.busy = True
        m = QMenu(self); m.setStyleSheet("QMenu{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;padding:6px}"
                                         "QMenu::item{padding:8px 22px;border-radius:6px}QMenu::item:selected{background:#2c2c2e}")
        sc = m.addMenu("Keyboard Shortcuts")
        sc.setStyleSheet(m.styleSheet())
        for label, cb in (
            ("Quick Launcher\tCtrl+Alt+Space", lambda: self.open_launcher(True)),
            ("Media / Toggle Notch\tCtrl+Alt+N", lambda: self.go("player")),
            ("Focus Timer\tCtrl+Alt+F", lambda: self.go("timer")),
            ("File Shelf\tCtrl+Alt+S", lambda: self.go("shelf")),
            ("Tasks && Scratchpad\tCtrl+Alt+T", lambda: self.go("notes")),
            ("Control Center / Mixer\tCtrl+Alt+M", lambda: self.go("mixer")),
            ("Clipboard History\tCtrl+Alt+V", lambda: self.go("clipboard")),
            ("System Monitor\tCtrl+Alt+P", lambda: self.go("system")),
        ):
            sc.addAction(label).triggered.connect(cb)
        sc.addSeparator()
        sc.addAction("Switch Tabs (Inside Notch)\tCtrl+1..7").setEnabled(False)
        sc.addAction("Open Launcher (Inside Notch)\tCtrl+K").setEnabled(False)
        sc.addAction("Collapse Notch\tEsc").setEnabled(False)
        m.addSeparator()
        a = m.addAction("Start with Windows"); a.setCheckable(True); a.setChecked(autostart())
        a.toggled.connect(lambda on: autostart(on)); m.addSeparator()
        quit_act = m.addAction("Quit Notch")
        quit_act.triggered.connect(QApplication.quit)
        act = m.exec(QCursor.pos())
        self.busy = False
        if act is not None and act is not quit_act:
            self.raise_()
            force_focus(int(self.winId()))
        elif act is None and not self.pinned and self.mode != "collapsed" and not self.isActiveWindow() and not self.underMouse():
            self.collapse()
        elif not self.pinned and self.mode != "collapsed":
            QTimer.singleShot(50, self._collapse_if_inactive)


if __name__ == "__main__":
    app = QApplication(sys.argv); app.setQuitOnLastWindowClosed(False); app.setFont(QFont("Segoe UI", 10))
    w = Notch(); w.show(); sys.exit(app.exec())
