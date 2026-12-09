import json
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from constants import BLUE, DARK, GRAY, G
from ui import Bar, ibtn
from utils import icon_font

NOTES_PATH = Path.home() / ".notch_notes.json"

_PRIORITIES = ("normal", "high", "low")
_PRIO_COLOR = {"high": "#ff453a", "normal": BLUE, "low": GRAY}
_PRIO_LABEL = {"high": "High", "normal": "Normal", "low": "Low"}


def _parse_lines_to_tasks(content):
    tasks = []
    for raw in (content or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^[-*]\s*\[([ xX])\]\s*(.+)$", line)
        if m:
            done = m.group(1).lower() == "x"
            title = m.group(2).strip()
        else:
            done = False
            title = re.sub(r"^[-*]\s+", "", line).strip()
        if not title:
            continue
        now = time.time()
        tasks.append(
            {
                "id": uuid.uuid4().hex[:8],
                "title": title,
                "done": done,
                "priority": "normal",
                "created_at": now,
                "done_at": now if done else None,
            }
        )
    return tasks


def _tasks_to_markdown(tasks):
    lines = []
    for t in tasks:
        mark = "x" if t.get("done") else " "
        prio = t.get("priority", "normal")
        tag = f" !{prio}" if prio == "high" else ""
        lines.append(f"- [{mark}] {t.get('title', '')}{tag}")
    return "\n".join(lines)


class _InlineEdit(QLineEdit):
    esc = pyqtSignal()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.esc.emit()
        else:
            super().keyPressEvent(e)


class TaskRow(QFrame):
    """Single interactive checklist item with checkbox, priority dot, inline edit, and focus trigger."""

    def __init__(self, task, on_toggle, on_cycle_prio, on_rename, on_delete, on_focus):
        super().__init__()
        self.task = task
        self.on_rename = on_rename
        self._editing = False
        done = bool(task.get("done"))
        prio = task.get("priority", "normal")
        pcol = _PRIO_COLOR.get(prio, BLUE)

        self.setObjectName("TaskRow")
        bg = "#161618" if done else "#1c1c1e"
        border = "#242426" if done else "#2c2c2e"
        self.setStyleSheet(
            f"#TaskRow{{background:{bg};border:1px solid {border};border-radius:10px}}"
            "#TaskRow:hover{border-color:#3a3a3c}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(8)

        chk = QPushButton(G["check"] if done else "")
        chk.setFixedSize(22, 22)
        chk.setFont(icon_font(12))
        chk.setCursor(Qt.CursorShape.PointingHandCursor)
        chk.setToolTip("Mark as pending" if done else "Mark as completed")
        if done:
            chk.setStyleSheet(
                "QPushButton{background:#34c759;color:#000;border:none;border-radius:6px;font-weight:700}"
                "QPushButton:hover{background:#30d158}"
            )
        else:
            chk.setStyleSheet(
                f"QPushButton{{background:transparent;border:2px solid {pcol};border-radius:6px}}"
                f"QPushButton:hover{{background:rgba(52,199,89,0.18);border-color:#34c759}}"
            )
        chk.clicked.connect(lambda: on_toggle(task["id"]))
        row.addWidget(chk)

        pbtn = QPushButton()
        pbtn.setFixedSize(10, 10)
        pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        pbtn.setToolTip(f"Priority: {_PRIO_LABEL.get(prio, 'Normal')} (click to cycle)")
        pbtn.setStyleSheet(
            f"QPushButton{{background:{pcol};border:none;border-radius:5px}}"
            "QPushButton:hover{border:1px solid #fff}"
        )
        pbtn.clicked.connect(lambda: on_cycle_prio(task["id"]))
        row.addWidget(pbtn)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        self.title_lbl = QLabel(task.get("title", ""))
        f = self.title_lbl.font()
        f.setPointSize(10)
        f.setStrikeOut(done)
        self.title_lbl.setFont(f)
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setStyleSheet(
            f"color:{GRAY if done else '#fff'};font-weight:{'400' if done else '600'}"
        )
        self.title_lbl.mouseDoubleClickEvent = lambda _: self.start_edit()
        text_col.addWidget(self.title_lbl)

        if done and task.get("done_at"):
            stamp = datetime.fromtimestamp(task["done_at"]).strftime("%I:%M %p").lstrip("0")
            sub = QLabel(f"Completed · {stamp}")
            sub.setStyleSheet("color:#34c759;font-size:10px;font-weight:600")
            text_col.addWidget(sub)

        self.edit_box = _InlineEdit(task.get("title", ""))
        self.edit_box.setStyleSheet(
            "QLineEdit{background:#2c2c2e;color:#fff;border:1px solid #0a84ff;border-radius:6px;padding:2px 6px;font-size:13px}"
        )
        self.edit_box.hide()
        self.edit_box.returnPressed.connect(self._commit_edit)
        self.edit_box.esc.connect(self._cancel_edit)
        self.edit_box.editingFinished.connect(self._commit_edit)
        text_col.addWidget(self.edit_box)

        row.addLayout(text_col, 1)

        if not done:
            fb = QPushButton(G["timer"])
            fb.setFont(icon_font(12))
            fb.setFixedSize(24, 24)
            fb.setToolTip("Start 25m Focus timer for this task")
            fb.setCursor(Qt.CursorShape.PointingHandCursor)
            fb.setStyleSheet(
                "QPushButton{background:#2c2c2e;color:#fff;border:none;border-radius:12px}"
                "QPushButton:hover{background:#0a84ff}"
            )
            fb.clicked.connect(lambda: on_focus(task.get("title", "Focus")))
            row.addWidget(fb)

        eb = QPushButton(G["edit"])
        eb.setFont(icon_font(11))
        eb.setFixedSize(24, 24)
        eb.setToolTip("Edit task")
        eb.setCursor(Qt.CursorShape.PointingHandCursor)
        eb.setStyleSheet(
            "QPushButton{background:#2c2c2e;color:#fff;border:none;border-radius:12px}"
            "QPushButton:hover{background:#3a3a3c}"
        )
        eb.clicked.connect(self.start_edit)
        row.addWidget(eb)

        db = QPushButton(G["x"])
        db.setFont(icon_font(11))
        db.setFixedSize(24, 24)
        db.setToolTip("Delete task")
        db.setCursor(Qt.CursorShape.PointingHandCursor)
        db.setStyleSheet(
            "QPushButton{background:#2c2c2e;color:#ff453a;border:none;border-radius:12px}"
            "QPushButton:hover{background:#3a3a3c}"
        )
        db.clicked.connect(lambda: on_delete(task["id"]))
        row.addWidget(db)

    def start_edit(self):
        if self._editing:
            return
        self._editing = True
        self.edit_box.setText(self.task.get("title", ""))
        self.title_lbl.hide()
        self.edit_box.show()
        self.edit_box.setFocus()
        self.edit_box.selectAll()

    def _commit_edit(self):
        if not self._editing:
            return
        self._editing = False
        txt = self.edit_box.text().strip()
        self.edit_box.hide()
        self.title_lbl.show()
        if txt and txt != self.task.get("title"):
            self.on_rename(self.task["id"], txt)

    def _cancel_edit(self):
        self._editing = False
        self.edit_box.hide()
        self.title_lbl.show()


class NotesPage(QWidget):
    """Multi-tab scratchpad and interactive task checklist manager."""

    def __init__(self, on_busy=None, on_pin_toggle=None, on_focus_task=None):
        super().__init__()
        self.on_busy = on_busy or (lambda _: None)
        self.on_pin_toggle = on_pin_toggle or (lambda: None)
        self.on_focus_task = on_focus_task or (lambda _: None)
        self.preview_mode = False
        self.task_filter = "all"
        self.new_prio = "normal"
        self.tabs = []
        self.active_id = None

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(self.flush_save)

        self._load()
        self._build_ui()
        self._render_tabs()
        self._load_active_tab()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.hdr_title = QLabel("Scratchpad")
        self.hdr_title.setStyleSheet("font-size:22px;font-weight:700")
        hdr.addWidget(self.hdr_title)

        self.status_lbl = QLabel("Saved")
        self.status_lbl.setStyleSheet(
            f"background:{DARK};color:#34c759;border-radius:9px;padding:2px 8px;font-size:11px;font-weight:600"
        )
        hdr.addWidget(self.status_lbl)
        hdr.addStretch()

        self.pin_btn = ibtn(G["pin"], 32, 14, DARK, "#fff", self.on_pin_toggle)
        self.pin_btn.setToolTip("Pin open (keep visible when clicking other apps)")
        hdr.addWidget(self.pin_btn)

        self.preview_btn = ibtn(G["eye"], 32, 14, DARK, "#fff", self.toggle_preview)
        self.preview_btn.setToolTip("Toggle Markdown preview")
        hdr.addWidget(self.preview_btn)

        copy_btn = ibtn(G["copy"], 32, 14, DARK, "#fff", self.copy_all)
        copy_btn.setToolTip("Copy to clipboard")
        hdr.addWidget(copy_btn)

        exp_btn = ibtn(G["save"], 32, 14, DARK, "#fff", self.export_note)
        exp_btn.setToolTip("Export as .md or .txt")
        hdr.addWidget(exp_btn)
        root.addLayout(hdr)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self.tab_scroll = QScrollArea()
        self.tab_scroll.setWidgetResizable(True)
        self.tab_scroll.setFixedHeight(30)
        self.tab_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tab_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tab_scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")

        self.tab_host = QWidget()
        self.tab_host.setStyleSheet("background:transparent")
        self.tab_h = QHBoxLayout(self.tab_host)
        self.tab_h.setContentsMargins(0, 0, 0, 0)
        self.tab_h.setSpacing(6)
        self.tab_scroll.setWidget(self.tab_host)
        tab_row.addWidget(self.tab_scroll, 1)

        add_tab = ibtn(G["add"], 28, 12, DARK, "#fff", self._new_tab_menu)
        add_tab.setToolTip("New note or task list tab")
        tab_row.addWidget(add_tab)
        root.addLayout(tab_row)

        # ----- Note Editor & Markdown Preview -----
        self.note_box = QWidget()
        nl = QVBoxLayout(self.note_box)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(6)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Jot down a quick note, checklist, or snippet... (auto-saved)")
        self.editor.setStyleSheet(
            "QPlainTextEdit{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:12px;"
            "padding:10px;font-size:13px;selection-background-color:#0a84ff}"
        )
        self.editor.textChanged.connect(self._on_text_changed)
        nl.addWidget(self.editor, 1)

        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.preview.setStyleSheet(
            "QTextBrowser{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:12px;"
            "padding:10px;font-size:13px}"
        )
        self.preview.hide()
        nl.addWidget(self.preview, 1)
        root.addWidget(self.note_box, 1)

        # ----- Interactive Tasks View -----
        self.tasks_box = QWidget()
        tl = QVBoxLayout(self.tasks_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(6)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.task_input = QLineEdit()
        self.task_input.setPlaceholderText("Add a new task... (Press Enter)")
        self.task_input.setFixedHeight(32)
        self.task_input.setStyleSheet(
            "QLineEdit{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;border-radius:10px;"
            "padding:0 10px;font-size:13px;selection-background-color:#0a84ff}"
            "QLineEdit:focus{border-color:#0a84ff}"
        )
        self.task_input.returnPressed.connect(self.add_task_from_input)
        add_row.addWidget(self.task_input, 1)

        self.prio_btn = QPushButton("Normal")
        self.prio_btn.setFixedHeight(32)
        self.prio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prio_btn.setToolTip("Click to cycle new task priority")
        self.prio_btn.clicked.connect(self._cycle_new_prio)
        self._update_prio_btn()
        add_row.addWidget(self.prio_btn)

        add_task_btn = QPushButton("Add")
        add_task_btn.setFixedHeight(32)
        add_task_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_task_btn.setStyleSheet(
            f"QPushButton{{background:{BLUE};color:#fff;border:none;border-radius:10px;padding:0 14px;font-size:12px;font-weight:700}}"
            "QPushButton:hover{background:#2997ff}"
        )
        add_task_btn.clicked.connect(self.add_task_from_input)
        add_row.addWidget(add_task_btn)
        tl.addLayout(add_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self.task_bar = Bar("#34c759", 4, ro=True)
        self.task_bar.setFixedWidth(90)
        meta_row.addWidget(self.task_bar)

        self.task_prog_lbl = QLabel("0 / 0 done")
        self.task_prog_lbl.setStyleSheet(f"color:{GRAY};font-size:11px;font-weight:600")
        meta_row.addWidget(self.task_prog_lbl)
        meta_row.addStretch()

        self.filter_btns = {}
        for key, label in (("all", "All"), ("active", "Active"), ("done", "Done")):
            fb = QPushButton(label)
            fb.setFixedHeight(22)
            fb.setCursor(Qt.CursorShape.PointingHandCursor)
            fb.clicked.connect(lambda _, k=key: self._set_filter(k))
            self.filter_btns[key] = fb
            meta_row.addWidget(fb)

        self.clear_done_btn = QPushButton("Clear Done")
        self.clear_done_btn.setFixedHeight(22)
        self.clear_done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_done_btn.setStyleSheet(
            f"QPushButton{{background:{DARK};color:#ff453a;border:none;border-radius:11px;padding:0 9px;font-size:11px;font-weight:600}}"
            "QPushButton:hover{background:#2c2c2e}"
        )
        self.clear_done_btn.clicked.connect(self.clear_done_tasks)
        meta_row.addWidget(self.clear_done_btn)
        tl.addLayout(meta_row)

        self.task_scroll = QScrollArea()
        self.task_scroll.setWidgetResizable(True)
        self.task_scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.task_list_host = QWidget()
        self.task_list_host.setStyleSheet("background:transparent")
        self.task_v = QVBoxLayout(self.task_list_host)
        self.task_v.setContentsMargins(0, 0, 0, 0)
        self.task_v.setSpacing(6)
        self.task_scroll.setWidget(self.task_list_host)
        tl.addWidget(self.task_scroll, 1)

        self.tasks_box.hide()
        root.addWidget(self.tasks_box, 1)

        foot = QHBoxLayout()
        self.stats_lbl = QLabel("0 chars · 0 words")
        self.stats_lbl.setStyleSheet(f"color:{GRAY};font-size:11px;font-weight:600")
        hint = QLabel("Right-click a tab to rename, convert, or delete")
        hint.setStyleSheet(f"color:{GRAY};font-size:11px")
        foot.addWidget(self.stats_lbl)
        foot.addStretch()
        foot.addWidget(hint)
        root.addLayout(foot)

    def set_pinned_visual(self, pinned):
        self.pin_btn.setText(G["pinned"] if pinned else G["pin"])
        bg = BLUE if pinned else DARK
        self.pin_btn.setStyleSheet(
            f"QPushButton{{background:{bg};color:#fff;border:none;border-radius:16px}}"
            f"QPushButton:hover{{background:{'#2997ff' if pinned else '#3a3a3c'}}}"
        )

    def _default_tabs(self):
        return [
            {
                "id": uuid.uuid4().hex[:8],
                "title": "Scratchpad",
                "kind": "note",
                "content": "",
                "updated_at": time.time(),
            },
            {
                "id": uuid.uuid4().hex[:8],
                "title": "Tasks",
                "kind": "tasks",
                "tasks": [],
                "updated_at": time.time(),
            },
        ]

    def _migrate_tabs(self, tabs):
        changed = False
        for t in tabs:
            if "kind" not in t:
                if t.get("title", "").strip().lower() == "tasks":
                    t["kind"] = "tasks"
                    t["tasks"] = _parse_lines_to_tasks(t.get("content", ""))
                else:
                    t["kind"] = "note"
                changed = True
            if t.get("kind") == "tasks" and "tasks" not in t:
                t["tasks"] = _parse_lines_to_tasks(t.get("content", ""))
                changed = True
        return changed

    def _load(self):
        try:
            if NOTES_PATH.exists():
                data = json.loads(NOTES_PATH.read_text(encoding="utf-8"))
                tabs = data.get("tabs", [])
                if tabs:
                    migrated = self._migrate_tabs(tabs)
                    self.tabs = tabs
                    self.active_id = data.get("active") or tabs[0]["id"]
                    if not any(t["id"] == self.active_id for t in self.tabs):
                        self.active_id = self.tabs[0]["id"]
                    if migrated:
                        try:
                            NOTES_PATH.write_text(
                                json.dumps({"active": self.active_id, "tabs": self.tabs}, indent=2),
                                encoding="utf-8",
                            )
                        except Exception:
                            pass
                    return
        except Exception:
            pass
        self.tabs = self._default_tabs()
        self.active_id = self.tabs[0]["id"]

    def _save_to_disk(self):
        try:
            payload = {"active": self.active_id, "tabs": self.tabs}
            NOTES_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            self.status_lbl.setText("Saved")
            self.status_lbl.setStyleSheet(
                f"background:{DARK};color:#34c759;border-radius:9px;padding:2px 8px;font-size:11px;font-weight:600"
            )
        except Exception:
            pass

    def _active_tab(self):
        for t in self.tabs:
            if t["id"] == self.active_id:
                return t
        return self.tabs[0]

    def is_tasks_tab(self, tab=None):
        t = tab or self._active_tab()
        return t.get("kind") == "tasks"

    def _load_active_tab(self):
        tab = self._active_tab()
        is_tasks = self.is_tasks_tab(tab)
        self.hdr_title.setText("Tasks" if is_tasks else "Scratchpad")
        self.preview_btn.setVisible(not is_tasks)
        self.note_box.setVisible(not is_tasks)
        self.tasks_box.setVisible(is_tasks)

        if is_tasks:
            self._render_tasks()
        else:
            self.editor.blockSignals(True)
            self.editor.setPlainText(tab.get("content", ""))
            self.editor.blockSignals(False)
            if self.preview_mode:
                self.preview.setMarkdown(tab.get("content", "") or "*Nothing to preview*")
        self._update_stats()

    def _render_tabs(self):
        while self.tab_h.count():
            child = self.tab_h.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        for tab in self.tabs:
            active = tab["id"] == self.active_id
            title = tab.get("title", "Note")
            if tab.get("kind") == "tasks":
                tasks = tab.get("tasks", [])
                pending = sum(1 for x in tasks if not x.get("done"))
                label = f"{title} ({pending})" if tasks else title
            else:
                label = title
            btn = QPushButton(label)
            btn.setFixedHeight(26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            bg = BLUE if active else DARK
            hov = "#2997ff" if active else "#3a3a3c"
            btn.setStyleSheet(
                f"QPushButton{{background:{bg};color:#fff;border:none;border-radius:13px;"
                f"padding:0 12px;font-size:12px;font-weight:600}}"
                f"QPushButton:hover{{background:{hov}}}"
            )
            btn.clicked.connect(lambda _, tid=tab["id"]: self.switch_tab(tid))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, tid=tab["id"]: self._tab_menu(b.mapToGlobal(pos), tid)
            )
            self.tab_h.addWidget(btn)
        self.tab_h.addStretch()

    def _new_tab_menu(self):
        self.on_busy(True)
        try:
            m = QMenu(self)
            m.setStyleSheet(
                "QMenu{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;padding:6px}"
                "QMenu::item{padding:6px 18px;border-radius:6px}QMenu::item:selected{background:#2c2c2e}"
            )
            a_note = m.addAction("New Note Tab")
            a_task = m.addAction("New Task List Tab")
            act = m.exec(self.cursor().pos())
            if act == a_note:
                self.add_tab("note")
            elif act == a_task:
                self.add_tab("tasks")
        finally:
            self.on_busy(False)

    def _tab_menu(self, gpos, tid):
        tab = next((t for t in self.tabs if t["id"] == tid), None)
        if not tab:
            return
        self.on_busy(True)
        try:
            m = QMenu(self)
            m.setStyleSheet(
                "QMenu{background:#1c1c1e;color:#fff;border:1px solid #2c2c2e;padding:6px}"
                "QMenu::item{padding:6px 18px;border-radius:6px}QMenu::item:selected{background:#2c2c2e}"
            )
            ren = m.addAction("Rename Tab")
            conv_label = "Convert to Note" if tab.get("kind") == "tasks" else "Convert to Task List"
            conv = m.addAction(conv_label)
            dele = m.addAction("Delete Tab")
            dele.setEnabled(len(self.tabs) > 1)
            act = m.exec(gpos)
            if act == ren:
                self._rename_tab(tid)
            elif act == conv:
                self._convert_tab(tid)
            elif act == dele:
                self._delete_tab(tid)
        finally:
            self.on_busy(False)

    def _rename_tab(self, tid):
        tab = next((t for t in self.tabs if t["id"] == tid), None)
        if not tab:
            return
        self.on_busy(True)
        try:
            name, ok = QInputDialog.getText(self, "Rename Tab", "Tab name:", text=tab.get("title", ""))
        finally:
            self.on_busy(False)
        if ok and name.strip():
            tab["title"] = name.strip()[:24]
            self._render_tabs()
            self._save_to_disk()

    def _convert_tab(self, tid):
        tab = next((t for t in self.tabs if t["id"] == tid), None)
        if not tab:
            return
        self.flush_save()
        if tab.get("kind") == "tasks":
            tab["content"] = _tasks_to_markdown(tab.get("tasks", []))
            tab["kind"] = "note"
        else:
            tab["tasks"] = _parse_lines_to_tasks(tab.get("content", ""))
            tab["kind"] = "tasks"
        tab["updated_at"] = time.time()
        self._render_tabs()
        if tid == self.active_id:
            self._load_active_tab()
        self._save_to_disk()

    def _delete_tab(self, tid):
        if len(self.tabs) <= 1:
            return
        self.tabs = [t for t in self.tabs if t["id"] != tid]
        if self.active_id == tid:
            self.active_id = self.tabs[0]["id"]
            self._load_active_tab()
        self._render_tabs()
        self._save_to_disk()

    def add_tab(self, kind="note"):
        self.flush_save()
        idx = len(self.tabs) + 1
        new_tab = {
            "id": uuid.uuid4().hex[:8],
            "title": f"Tasks {idx}" if kind == "tasks" else f"Note {idx}",
            "kind": kind,
            "content": "",
            "tasks": [],
            "updated_at": time.time(),
        }
        self.tabs.append(new_tab)
        self.active_id = new_tab["id"]
        self._render_tabs()
        self._load_active_tab()
        self._save_to_disk()
        if kind == "note":
            if self.preview_mode:
                self.toggle_preview()
            self.editor.setFocus()
        else:
            self.task_input.setFocus()

    def switch_tab(self, tid):
        if tid == self.active_id:
            return
        self.flush_save()
        self.active_id = tid
        self._render_tabs()
        self._load_active_tab()
        self._save_to_disk()

    # ----- Note editing -----
    def _on_text_changed(self):
        tab = self._active_tab()
        if self.is_tasks_tab(tab):
            return
        tab["content"] = self.editor.toPlainText()
        tab["updated_at"] = time.time()
        self._update_stats()
        self.status_lbl.setText("Saving...")
        self.status_lbl.setStyleSheet(
            f"background:{DARK};color:{GRAY};border-radius:9px;padding:2px 8px;font-size:11px;font-weight:600"
        )
        self.save_timer.start()

    def _update_stats(self):
        tab = self._active_tab()
        if self.is_tasks_tab(tab):
            tasks = tab.get("tasks", [])
            done = sum(1 for t in tasks if t.get("done"))
            pending = len(tasks) - done
            self.stats_lbl.setText(f"{pending} remaining · {done} completed")
        else:
            txt = self.editor.toPlainText()
            chars = len(txt)
            words = len(txt.split()) if txt.strip() else 0
            self.stats_lbl.setText(f"{chars} chars · {words} words")

    def flush_save(self):
        if self.save_timer.isActive():
            self.save_timer.stop()
        tab = self._active_tab()
        if not self.is_tasks_tab(tab):
            tab["content"] = self.editor.toPlainText()
        tab["updated_at"] = time.time()
        self._save_to_disk()

    def toggle_preview(self):
        if self.is_tasks_tab():
            return
        self.preview_mode = not self.preview_mode
        if self.preview_mode:
            self.flush_save()
            self.preview.setMarkdown(self.editor.toPlainText() or "*Nothing to preview*")
            self.editor.hide()
            self.preview.show()
        else:
            self.preview.hide()
            self.editor.show()
            self.editor.setFocus()
        bg = BLUE if self.preview_mode else DARK
        self.preview_btn.setStyleSheet(
            f"QPushButton{{background:{bg};color:#fff;border:none;border-radius:16px}}"
            f"QPushButton:hover{{background:{'#2997ff' if self.preview_mode else '#3a3a3c'}}}"
        )

    def _current_export_text(self):
        tab = self._active_tab()
        if self.is_tasks_tab(tab):
            return _tasks_to_markdown(tab.get("tasks", []))
        return self.editor.toPlainText()

    def copy_all(self):
        QApplication.clipboard().setText(self._current_export_text())
        self.status_lbl.setText("Copied")
        QTimer.singleShot(1200, lambda: self.status_lbl.setText("Saved"))

    def export_note(self):
        self.flush_save()
        tab = self._active_tab()
        default_name = f"{tab.get('title', 'note').replace(' ', '_').lower()}.md"
        self.on_busy(True)
        try:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export",
                str(Path.home() / "Desktop" / default_name),
                "Markdown (*.md);;Text File (*.txt)",
            )
        finally:
            self.on_busy(False)
        if path:
            try:
                Path(path).write_text(self._current_export_text(), encoding="utf-8")
            except Exception:
                pass

    # ----- Interactive Tasks -----
    def _update_prio_btn(self):
        col = _PRIO_COLOR[self.new_prio]
        lbl = _PRIO_LABEL[self.new_prio]
        self.prio_btn.setText(lbl)
        self.prio_btn.setStyleSheet(
            f"QPushButton{{background:{DARK};color:{col};border:1px solid {col};border-radius:10px;"
            "padding:0 10px;font-size:11px;font-weight:700}"
            "QPushButton:hover{background:#2c2c2e}"
        )

    def _cycle_new_prio(self):
        idx = (_PRIORITIES.index(self.new_prio) + 1) % len(_PRIORITIES)
        self.new_prio = _PRIORITIES[idx]
        self._update_prio_btn()

    def _set_filter(self, key):
        self.task_filter = key
        self._render_tasks()

    def add_task_from_input(self):
        txt = self.task_input.text().strip()
        if not txt:
            return
        self.task_input.clear()
        tab = self._active_tab()
        if not self.is_tasks_tab(tab):
            return
        tab.setdefault("tasks", []).insert(
            0,
            {
                "id": uuid.uuid4().hex[:8],
                "title": txt,
                "done": False,
                "priority": self.new_prio,
                "created_at": time.time(),
                "done_at": None,
            },
        )
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tabs()
        self._render_tasks()
        self._update_stats()

    def _toggle_task(self, tid):
        tab = self._active_tab()
        for t in tab.get("tasks", []):
            if t["id"] == tid:
                t["done"] = not t.get("done", False)
                t["done_at"] = time.time() if t["done"] else None
                break
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tabs()
        self._render_tasks()
        self._update_stats()

    def _cycle_task_prio(self, tid):
        tab = self._active_tab()
        for t in tab.get("tasks", []):
            if t["id"] == tid:
                cur = t.get("priority", "normal")
                t["priority"] = _PRIORITIES[(_PRIORITIES.index(cur) + 1) % len(_PRIORITIES)]
                break
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tasks()

    def _rename_task(self, tid, new_title):
        tab = self._active_tab()
        for t in tab.get("tasks", []):
            if t["id"] == tid:
                t["title"] = new_title
                break
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tasks()

    def _delete_task(self, tid):
        tab = self._active_tab()
        tab["tasks"] = [t for t in tab.get("tasks", []) if t["id"] != tid]
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tabs()
        self._render_tasks()
        self._update_stats()

    def clear_done_tasks(self):
        tab = self._active_tab()
        tasks = tab.get("tasks", [])
        kept = [t for t in tasks if not t.get("done")]
        if len(kept) == len(tasks):
            return
        tab["tasks"] = kept
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tabs()
        self._render_tasks()
        self._update_stats()

    def _render_tasks(self):
        tab = self._active_tab()
        tasks = tab.get("tasks", [])
        total = len(tasks)
        done_count = sum(1 for t in tasks if t.get("done"))
        pct = int(round((done_count / total) * 100)) if total else 0

        self.task_bar.set(done_count / total if total else 0)
        if total > 0 and done_count == total:
            self.task_prog_lbl.setText(f"{done_count} / {total} · All done!")
            self.task_prog_lbl.setStyleSheet("color:#34c759;font-size:11px;font-weight:700")
        else:
            self.task_prog_lbl.setText(f"{done_count} / {total} done ({pct}%)")
            self.task_prog_lbl.setStyleSheet(f"color:{GRAY};font-size:11px;font-weight:600")

        self.clear_done_btn.setVisible(done_count > 0)

        for key, fb in self.filter_btns.items():
            active = key == self.task_filter
            bg = BLUE if active else DARK
            fb.setStyleSheet(
                f"QPushButton{{background:{bg};color:#fff;border:none;border-radius:11px;padding:0 10px;font-size:11px;font-weight:600}}"
                f"QPushButton:hover{{background:{'#2997ff' if active else '#2c2c2e'}}}"
            )

        while self.task_v.count():
            child = self.task_v.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        prio_rank = {"high": 0, "normal": 1, "low": 2}
        visible = [
            t
            for t in tasks
            if self.task_filter == "all"
            or (self.task_filter == "active" and not t.get("done"))
            or (self.task_filter == "done" and t.get("done"))
        ]
        visible.sort(key=lambda t: (1 if t.get("done") else 0, prio_rank.get(t.get("priority", "normal"), 1)))

        if not visible:
            msg = (
                "No tasks yet — type one above and press Enter"
                if total == 0
                else ("No active tasks left!" if self.task_filter == "active" else "No completed tasks yet")
            )
            empty = QLabel(msg)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color:{GRAY};font-size:13px;padding:34px")
            self.task_v.addWidget(empty)
        else:
            for t in visible:
                self.task_v.addWidget(
                    TaskRow(
                        t,
                        self._toggle_task,
                        self._cycle_task_prio,
                        self._rename_task,
                        self._delete_task,
                        self.on_focus_task,
                    )
                )
        self.task_v.addStretch()

    # ----- Quick Capture helpers -----
    def append_quick_note(self, text):
        text = text.strip()
        if not text:
            return
        tab = next((t for t in self.tabs if not self.is_tasks_tab(t)), None)
        if not tab:
            self.add_tab("note")
            tab = self._active_tab()
        else:
            self.switch_tab(tab["id"])
        cur = tab.get("content", "")
        sep = "\n" if cur and not cur.endswith("\n") else ""
        updated = f"{cur}{sep}- {text}\n"
        tab["content"] = updated
        tab["updated_at"] = time.time()
        self.editor.blockSignals(True)
        self.editor.setPlainText(updated)
        self.editor.blockSignals(False)
        self._update_stats()
        if self.preview_mode:
            self.preview.setMarkdown(updated)
        self._save_to_disk()

    def append_quick_task(self, text, priority="normal"):
        text = text.strip()
        if not text:
            return
        tab = next((t for t in self.tabs if self.is_tasks_tab(t)), None)
        if not tab:
            self.add_tab("tasks")
            tab = self._active_tab()
        else:
            self.switch_tab(tab["id"])
        tab.setdefault("tasks", []).insert(
            0,
            {
                "id": uuid.uuid4().hex[:8],
                "title": text,
                "done": False,
                "priority": priority,
                "created_at": time.time(),
                "done_at": None,
            },
        )
        tab["updated_at"] = time.time()
        self._save_to_disk()
        self._render_tabs()
        self._render_tasks()
        self._update_stats()
