import json
import os
import time
import uuid
import webbrowser
from pathlib import Path

from PyQt6.QtCore import Qt, QFileInfo, QMimeData, QPoint, QUrl, pyqtSignal
from PyQt6.QtGui import QDrag, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from constants import BLUE, DARK, GRAY, G
from ui import ibtn
from utils import icon_font

SHELF_PATH = Path.home() / ".notch_shelf.json"


def _fmt_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


class ShelfCard(QFrame):
    """Draggable shelf item supporting drag-out to external apps and quick actions."""

    def __init__(self, item, icon_provider, on_copy, on_open, on_remove, on_drag_state):
        super().__init__()
        self.item = item
        self.on_drag_state = on_drag_state
        self._drag_start = None
        self.setObjectName("ShelfCard")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setStyleSheet(
            "#ShelfCard{background:#1c1c1e;border:1px solid #2c2c2e;border-radius:12px}"
            "#ShelfCard:hover{background:#242426;border-color:#3a3a3c}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)

        ic = QLabel()
        ic.setFixedSize(34, 34)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kind = item.get("kind", "file")
        path = item.get("path", "")
        if kind in ("file", "folder") and path and os.path.exists(path):
            ic.setPixmap(icon_provider.icon(QFileInfo(path)).pixmap(28, 28))
        else:
            glyph = G["link"] if kind == "url" else (G["folder"] if kind == "folder" else G["doc"])
            ic.setText(glyph)
            ic.setFont(icon_font(16))
            ic.setStyleSheet("background:#2c2c2e;border-radius:8px;color:#fff")
        row.addWidget(ic)

        info = QVBoxLayout()
        info.setSpacing(1)
        title = QLabel(item.get("name", "Item"))
        title.setStyleSheet("font-size:13px;font-weight:600;color:#fff")
        title.setMaximumWidth(210)
        sub_txt = self._subtitle()
        sub = QLabel(sub_txt)
        sub.setStyleSheet(f"font-size:11px;color:{GRAY}")
        sub.setMaximumWidth(210)
        info.addWidget(title)
        info.addWidget(sub)
        row.addLayout(info, 1)

        for glyph, tip, cb in (
            (G["open"], "Open", lambda: on_open(item)),
            (G["copy"], "Copy", lambda: on_copy(item)),
            (G["x"], "Remove", lambda: on_remove(item["id"])),
        ):
            b = QPushButton(glyph)
            b.setFont(icon_font(12))
            b.setFixedSize(26, 26)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton{background:#2c2c2e;color:#fff;border:none;border-radius:13px}"
                "QPushButton:hover{background:#3a3a3c}"
            )
            b.clicked.connect(cb)
            row.addWidget(b)

    def _subtitle(self):
        kind = self.item.get("kind")
        if kind in ("file", "folder"):
            p = self.item.get("path", "")
            if not os.path.exists(p):
                return "Missing on disk"
            if kind == "folder":
                return f"Folder · {Path(p).parent.name or p}"
            return f"{_fmt_size(self.item.get('size', 0))} · {Path(p).parent.name}"
        if kind == "url":
            return self.item.get("url", "")[:42]
        preview = self.item.get("text", "").replace("\n", " ")
        return f"Text · {len(self.item.get('text', ''))} chars" if not preview else preview[:38]

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start = e.pos()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (
            self._drag_start is not None
            and (e.buttons() & Qt.MouseButton.LeftButton)
            and (e.pos() - self._drag_start).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._start_drag()
            self._drag_start = None
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag_start = None
        super().mouseReleaseEvent(e)

    def _start_drag(self):
        mime = QMimeData()
        kind = self.item.get("kind")
        if kind in ("file", "folder"):
            p = self.item.get("path", "")
            if not p or not os.path.exists(p):
                return
            mime.setUrls([QUrl.fromLocalFile(p)])
            mime.setText(p)
        elif kind == "url":
            u = self.item.get("url", "")
            mime.setUrls([QUrl(u)])
            mime.setText(u)
        else:
            mime.setText(self.item.get("text", ""))

        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self.grab()
        if not pm.isNull():
            drag.setPixmap(pm.scaledToWidth(min(220, pm.width()), Qt.TransformationMode.SmoothTransformation))
            drag.setHotSpot(QPoint(20, 16))

        self.on_drag_state(True)
        try:
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
        finally:
            self.on_drag_state(False)


class ShelfPage(QWidget):
    """Drag-and-drop file, link, and snippet shelf."""

    count_changed = pyqtSignal(int)

    def __init__(self, icon_provider=None, on_busy=None, on_pin_toggle=None):
        super().__init__()
        self.icons = icon_provider or QFileIconProvider()
        self.on_busy = on_busy or (lambda _: None)
        self.on_pin_toggle = on_pin_toggle or (lambda: None)
        self.items = []
        self._load()
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        title = QLabel("File Shelf")
        title.setStyleSheet("font-size:22px;font-weight:700")
        hdr.addWidget(title)

        self.count_pill = QLabel("0")
        self.count_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_pill.setStyleSheet(
            f"background:{DARK};color:{GRAY};border-radius:10px;padding:2px 8px;font-size:12px;font-weight:600"
        )
        hdr.addWidget(self.count_pill)
        hdr.addStretch()

        self.pin_btn = ibtn(G["pin"], 32, 14, DARK, "#fff", self.on_pin_toggle)
        self.pin_btn.setToolTip("Pin open (keep visible when clicking other apps)")
        hdr.addWidget(self.pin_btn)

        add_btn = ibtn(G["add"], 32, 14, DARK, "#fff", self.pick_files)
        add_btn.setToolTip("Add files to shelf")
        hdr.addWidget(add_btn)

        clr_btn = ibtn(G["trash"], 32, 14, DARK, "#ff453a", self.clear_all)
        clr_btn.setToolTip("Clear shelf")
        hdr.addWidget(clr_btn)
        root.addLayout(hdr)

        self.drop_frame = QFrame()
        self.drop_frame.setObjectName("DropZone")
        self._set_zone_style(False)
        zone_l = QVBoxLayout(self.drop_frame)
        zone_l.setContentsMargins(8, 8, 8, 8)
        zone_l.setSpacing(6)

        self.empty_lbl = QLabel(
            "Drag & drop files, folders, links, or text onto the notch\n"
            "Drag items back out into any app anytime"
        )
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet(f"color:{GRAY};font-size:13px;padding:30px")
        zone_l.addWidget(self.empty_lbl)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.list_host = QWidget()
        self.list_host.setStyleSheet("background:transparent")
        self.list_v = QVBoxLayout(self.list_host)
        self.list_v.setContentsMargins(0, 0, 0, 0)
        self.list_v.setSpacing(6)
        self.scroll.setWidget(self.list_host)
        zone_l.addWidget(self.scroll, 1)

        root.addWidget(self.drop_frame, 1)

    def _set_zone_style(self, active):
        border = BLUE if active else "#2c2c2e"
        bg = "rgba(10, 132, 255, 0.10)" if active else "transparent"
        self.drop_frame.setStyleSheet(
            f"#DropZone{{background:{bg};border:1.5px dashed {border};border-radius:14px}}"
        )

    def set_drag_highlight(self, active):
        self._set_zone_style(active)

    def set_pinned_visual(self, pinned):
        self.pin_btn.setText(G["pinned"] if pinned else G["pin"])
        bg = BLUE if pinned else DARK
        self.pin_btn.setStyleSheet(
            f"QPushButton{{background:{bg};color:#fff;border:none;border-radius:16px}}"
            f"QPushButton:hover{{background:{'#2997ff' if pinned else '#3a3a3c'}}}"
        )

    def _load(self):
        try:
            if SHELF_PATH.exists():
                data = json.loads(SHELF_PATH.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self.items = data
        except Exception:
            self.items = []

    def _save(self):
        try:
            SHELF_PATH.write_text(json.dumps(self.items, indent=2), encoding="utf-8")
        except Exception:
            pass

    def add_item(self, item):
        key = (item.get("kind"), item.get("path") or item.get("url") or item.get("text"))
        self.items = [
            it for it in self.items
            if (it.get("kind"), it.get("path") or it.get("url") or it.get("text")) != key
        ]
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("added_at", time.time())
        self.items.insert(0, item)
        self.items = self.items[:50]

    def can_accept(self, mime):
        return bool(mime and (mime.hasUrls() or (mime.hasText() and mime.text().strip())))

    def ingest_mime(self, mime):
        added = 0
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    p = url.toLocalFile()
                    if not p or not os.path.exists(p):
                        continue
                    is_dir = os.path.isdir(p)
                    size = 0
                    if not is_dir:
                        try:
                            size = os.path.getsize(p)
                        except OSError:
                            pass
                    self.add_item(
                        {
                            "kind": "folder" if is_dir else "file",
                            "path": p,
                            "name": os.path.basename(p) or p,
                            "size": size,
                        }
                    )
                    added += 1
                elif url.scheme() in ("http", "https"):
                    u = url.toString()
                    self.add_item({"kind": "url", "url": u, "name": url.host() or u})
                    added += 1
        elif mime.hasText():
            txt = mime.text().strip()
            if txt:
                if txt.startswith(("http://", "https://")) and "\n" not in txt:
                    u = QUrl(txt)
                    self.add_item({"kind": "url", "url": txt, "name": u.host() or txt})
                else:
                    first = txt.splitlines()[0].strip()[:40]
                    self.add_item({"kind": "text", "text": txt, "name": first or "Text snippet"})
                added += 1

        if added:
            self._save()
            self.refresh()
        return added

    def pick_files(self):
        self.on_busy(True)
        try:
            paths, _ = QFileDialog.getOpenFileNames(self, "Add Files to Shelf")
        finally:
            self.on_busy(False)
        if paths:
            for p in paths:
                if os.path.exists(p):
                    size = 0
                    try:
                        size = os.path.getsize(p)
                    except OSError:
                        pass
                    self.add_item(
                        {"kind": "file", "path": p, "name": os.path.basename(p) or p, "size": size}
                    )
            self._save()
            self.refresh()

    def remove_item(self, item_id):
        self.items = [it for it in self.items if it.get("id") != item_id]
        self._save()
        self.refresh()

    def clear_all(self):
        if not self.items:
            return
        self.items.clear()
        self._save()
        self.refresh()

    def _copy_item(self, item):
        cb = QApplication.clipboard()
        kind = item.get("kind")
        if kind in ("file", "folder"):
            p = item.get("path", "")
            if os.path.exists(p):
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(p)])
                mime.setText(p)
                cb.setMimeData(mime)
            else:
                cb.setText(p)
        elif kind == "url":
            cb.setText(item.get("url", ""))
        else:
            cb.setText(item.get("text", ""))

    def _open_item(self, item):
        kind = item.get("kind")
        if kind in ("file", "folder"):
            p = item.get("path", "")
            if os.path.exists(p):
                try:
                    os.startfile(p)
                except Exception:
                    pass
        elif kind == "url":
            webbrowser.open(item.get("url", ""))
        else:
            QApplication.clipboard().setText(item.get("text", ""))

    def refresh(self):
        while self.list_v.count():
            child = self.list_v.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        has_items = len(self.items) > 0
        self.empty_lbl.setVisible(not has_items)
        self.scroll.setVisible(has_items)
        self.count_pill.setText(str(len(self.items)))

        for item in self.items:
            card = ShelfCard(
                item,
                self.icons,
                self._copy_item,
                self._open_item,
                self.remove_item,
                self.on_busy,
            )
            self.list_v.addWidget(card)
        self.list_v.addStretch()
        self.count_changed.emit(len(self.items))

