import ctypes
import json
import time
import uuid
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QBuffer, QByteArray, QIODevice, QTimer
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from constants import BLUE, DARK, GRAY, G
from ui import ibtn
from utils import icon_font

CLIP_PATH = Path.home() / ".notch_clipboard.json"


def _clip_seq():
    try:
        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return 0


def _send_ctrl_v():
    try:
        u = ctypes.windll.user32
        VK_CONTROL, VK_V, KEYEVENTF_KEYUP = 0x11, 0x56, 0x0002
        u.keybd_event(VK_CONTROL, 0, 0, 0)
        u.keybd_event(VK_V, 0, 0, 0)
        u.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
        u.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass


class ClipCard(QFrame):
    """Single clipboard history card with preview, Copy, Paste, Pin, and Delete actions."""

    def __init__(self, item, on_copy, on_paste, on_pin, on_delete):
        super().__init__()
        self.item = item
        self.on_copy = on_copy
        self.setObjectName("ClipCard")
        pinned = bool(item.get("pinned"))
        border = BLUE if pinned else "#2c2c2e"
        self.setStyleSheet(
            f"#ClipCard{{background:#1c1c1e;border:1px solid {border};border-radius:12px}}"
            "#ClipCard:hover{background:#232326;border-color:#3a3a3c}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)

        kind = item.get("kind", "text")
        if kind == "image" and item.get("image"):
            thumb = QLabel()
            thumb.setFixedSize(46, 38)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pm = QPixmap.fromImage(item["image"]).scaled(
                46, 38, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            thumb.setPixmap(pm)
            thumb.setStyleSheet("background:#121214;border-radius:6px")
            row.addWidget(thumb)
        else:
            txt = item.get("text", "")
            is_url = txt.strip().startswith(("http://", "https://"))
            ic = QLabel(G["link"] if is_url else G["doc"])
            ic.setFixedSize(32, 32)
            ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic.setFont(icon_font(14))
            ic.setStyleSheet("background:#2c2c2e;border-radius:8px;color:#fff")
            row.addWidget(ic)

        info = QVBoxLayout()
        info.setSpacing(2)
        if kind == "image":
            img = item.get("image")
            title_txt = f"Image ({img.width()}×{img.height()})" if img else "Image"
        else:
            raw = item.get("text", "").strip().replace("\r\n", "\n")
            title_txt = " ".join(raw.splitlines())[:90]
            if len(raw) > 90:
                title_txt += "..."

        title = QLabel(title_txt)
        title.setStyleSheet("font-size:13px;font-weight:600;color:#fff")
        title.setWordWrap(False)
        info.addWidget(title)

        stamp = datetime.fromtimestamp(item.get("ts", time.time())).strftime("%I:%M %p").lstrip("0")
        meta = (
            f"Image · {stamp}"
            if kind == "image"
            else f"{len(item.get('text', ''))} chars · {stamp}"
        )
        sub = QLabel(meta)
        sub.setStyleSheet(f"font-size:11px;color:{GRAY}")
        info.addWidget(sub)
        row.addLayout(info, 1)

        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setFixedHeight(26)
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setToolTip("Copy back to clipboard")
        self.copy_btn.setStyleSheet(
            f"QPushButton{{background:{BLUE};color:#fff;border:none;border-radius:13px;padding:0 11px;font-size:11px;font-weight:700}}"
            "QPushButton:hover{background:#2997ff}"
        )
        self.copy_btn.clicked.connect(self._handle_copy)
        row.addWidget(self.copy_btn)

        paste_btn = QPushButton("Paste")
        paste_btn.setFixedHeight(26)
        paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        paste_btn.setToolTip("Copy and auto-paste into active app")
        paste_btn.setStyleSheet(
            "QPushButton{background:#2c2c2e;color:#fff;border:none;border-radius:13px;padding:0 11px;font-size:11px;font-weight:600}"
            "QPushButton:hover{background:#3a3a3c}"
        )
        paste_btn.clicked.connect(lambda: on_paste(item))
        row.addWidget(paste_btn)

        pin_btn = QPushButton(G["pinned"] if pinned else G["pin"])
        pin_btn.setFont(icon_font(11))
        pin_btn.setFixedSize(26, 26)
        pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pin_btn.setToolTip("Unpin" if pinned else "Pin to top")
        pin_btn.setStyleSheet(
            f"QPushButton{{background:{BLUE if pinned else '#2c2c2e'};color:#fff;border:none;border-radius:13px}}"
            "QPushButton:hover{background:#3a3a3c}"
        )
        pin_btn.clicked.connect(lambda: on_pin(item["id"]))
        row.addWidget(pin_btn)

        del_btn = QPushButton(G["x"])
        del_btn.setFont(icon_font(11))
        del_btn.setFixedSize(26, 26)
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.setToolTip("Remove from history")
        del_btn.setStyleSheet(
            "QPushButton{background:#2c2c2e;color:#ff453a;border:none;border-radius:13px}"
            "QPushButton:hover{background:#3a3a3c}"
        )
        del_btn.clicked.connect(lambda: on_delete(item["id"]))
        row.addWidget(del_btn)

    def _handle_copy(self):
        self.on_copy(self.item)
        self.copy_btn.setText("Copied!")
        self.copy_btn.setStyleSheet(
            "QPushButton{background:#34c759;color:#000;border:none;border-radius:13px;padding:0 11px;font-size:11px;font-weight:700}"
        )
        QTimer.singleShot(1200, self._reset_copy_btn)

    def _reset_copy_btn(self):
        try:
            self.copy_btn.setText("Copy")
            self.copy_btn.setStyleSheet(
                f"QPushButton{{background:{BLUE};color:#fff;border:none;border-radius:13px;padding:0 11px;font-size:11px;font-weight:700}}"
                "QPushButton:hover{background:#2997ff}"
            )
        except RuntimeError:
            pass

    def mouseDoubleClickEvent(self, e):
        self._handle_copy()


class ClipboardPage(QWidget):
    """Persistent clipboard history supporting text & images, search, pinning, Copy, and auto-Paste."""

    def __init__(self, on_collapse=None):
        super().__init__()
        self.on_collapse = on_collapse or (lambda: None)
        self.items = []
        self._last_seq = _clip_seq()
        self._self_copied_key = None

        self._load()
        self._build_ui()
        self.capture_current()
        self.refresh()

        cb = QApplication.clipboard()
        cb.dataChanged.connect(self._on_clip_signal)
        self.poll_t = QTimer(self)
        self.poll_t.timeout.connect(self._poll_clip)
        self.poll_t.start(500)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        title = QLabel("Clipboard History")
        title.setStyleSheet("font-size:22px;font-weight:700")
        hdr.addWidget(title)

        self.count_pill = QLabel("0")
        self.count_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_pill.setStyleSheet(
            f"background:{DARK};color:{GRAY};border-radius:10px;padding:2px 8px;font-size:12px;font-weight:600"
        )
        hdr.addWidget(self.count_pill)
        hdr.addStretch()

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Filter clips...")
        self.search_box.setFixedSize(180, 30)
        self.search_box.setStyleSheet(
            "QLineEdit{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:15px;"
            "padding:0 12px;font-size:12px;selection-background-color:#0a84ff}"
            "QLineEdit:focus{border-color:#0a84ff}"
        )
        self.search_box.textChanged.connect(self.refresh)
        hdr.addWidget(self.search_box)

        clr_btn = ibtn(G["trash"], 30, 13, DARK, "#ff453a", self.clear_unpinned)
        clr_btn.setToolTip("Clear unpinned history")
        hdr.addWidget(clr_btn)
        root.addLayout(hdr)

        self.empty_lbl = QLabel("Copy any text, link, or screenshot — it will appear here automatically")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet(f"color:{GRAY};font-size:13px;padding:40px")
        root.addWidget(self.empty_lbl)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.host = QWidget()
        self.host.setStyleSheet("background:transparent")
        self.list_v = QVBoxLayout(self.host)
        self.list_v.setContentsMargins(0, 0, 0, 0)
        self.list_v.setSpacing(6)
        self.scroll.setWidget(self.host)
        root.addWidget(self.scroll, 1)

    def _load(self):
        try:
            if CLIP_PATH.exists():
                data = json.loads(CLIP_PATH.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self.items = [it for it in data if it.get("kind") == "text" and it.get("text")]
        except Exception:
            self.items = []

    def _save(self):
        try:
            serializable = [
                {
                    "id": it["id"],
                    "kind": "text",
                    "text": it["text"],
                    "pinned": bool(it.get("pinned")),
                    "ts": it.get("ts", time.time()),
                }
                for it in self.items
                if it.get("kind") == "text" and it.get("text")
            ]
            CLIP_PATH.write_text(json.dumps(serializable[:40], indent=2), encoding="utf-8")
        except Exception:
            pass

    def _img_key(self, img):
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(ba)[:256] + len(ba).to_bytes(4, "big")

    def _poll_clip(self):
        seq = _clip_seq()
        if seq and seq != self._last_seq:
            self._last_seq = seq
            self.capture_current()

    def _on_clip_signal(self):
        self._last_seq = _clip_seq()
        self.capture_current()

    def capture_current(self):
        cb = QApplication.clipboard()
        mime = cb.mimeData()
        if not mime:
            return

        if mime.hasImage():
            img = cb.image()
            if not img.isNull():
                key = ("image", self._img_key(img))
                if key == self._self_copied_key:
                    self._self_copied_key = None
                    return
                if self.items and self.items[0].get("_key") == key:
                    return
                self._insert_item({"kind": "image", "image": img, "_key": key})
                return

        if mime.hasText():
            txt = cb.text()
            if txt and txt.strip():
                key = ("text", txt)
                if key == self._self_copied_key:
                    self._self_copied_key = None
                    return
                if self.items and self.items[0].get("kind") == "text" and self.items[0].get("text") == txt:
                    return
                self._insert_item({"kind": "text", "text": txt, "_key": key})

    def _insert_item(self, item):
        key = item.get("_key")
        was_pinned = False
        kept = []
        for it in self.items:
            it_key = it.get("_key") or (it.get("kind"), it.get("text"))
            if it_key == key:
                was_pinned = was_pinned or bool(it.get("pinned"))
            else:
                kept.append(it)
        item["id"] = uuid.uuid4().hex[:8]
        item["pinned"] = was_pinned
        item["ts"] = time.time()
        self.items = [item] + kept

        pinned = [it for it in self.items if it.get("pinned")]
        unpinned = [it for it in self.items if not it.get("pinned")][:30]
        self.items = pinned + unpinned
        self._save()
        self.refresh()

    def copy_item(self, item):
        cb = QApplication.clipboard()
        kind = item.get("kind")
        if kind == "image" and item.get("image"):
            img = item["image"]
            self._self_copied_key = ("image", self._img_key(img))
            for _ in range(3):
                try:
                    cb.setImage(img)
                    break
                except Exception:
                    time.sleep(0.02)
        else:
            txt = item.get("text", "")
            self._self_copied_key = ("text", txt)
            for _ in range(3):
                try:
                    cb.setText(txt)
                    break
                except Exception:
                    time.sleep(0.02)
        self._last_seq = _clip_seq()
        QApplication.processEvents()

    def paste_item(self, item):
        self.copy_item(item)
        self.on_collapse()
        QTimer.singleShot(160, _send_ctrl_v)

    def toggle_pin(self, item_id):
        for it in self.items:
            if it.get("id") == item_id:
                it["pinned"] = not it.get("pinned", False)
                break
        self._save()
        self.refresh()

    def delete_item(self, item_id):
        self.items = [it for it in self.items if it.get("id") != item_id]
        self._save()
        self.refresh()

    def clear_unpinned(self):
        self.items = [it for it in self.items if it.get("pinned")]
        self._save()
        self.refresh()

    def refresh(self):
        q = self.search_box.text().strip().lower() if hasattr(self, "search_box") else ""
        while self.list_v.count():
            child = self.list_v.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        ordered = sorted(self.items, key=lambda it: (0 if it.get("pinned") else 1, -it.get("ts", 0)))
        if q:
            ordered = [
                it
                for it in ordered
                if (it.get("kind") == "text" and q in it.get("text", "").lower())
                or (it.get("kind") == "image" and "image" in q)
            ]

        self.count_pill.setText(str(len(self.items)))
        has = len(ordered) > 0
        self.empty_lbl.setVisible(not has)
        self.scroll.setVisible(has)

        for it in ordered:
            self.list_v.addWidget(
                ClipCard(it, self.copy_item, self.paste_item, self.toggle_pin, self.delete_item)
            )
        self.list_v.addStretch()
