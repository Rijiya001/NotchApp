# DynamicNotch (NotchApp)

A lightweight, Apple Dynamic Island–style floating utility bar for Windows built with Python and PyQt6. It lives quietly at any edge of your screen, morphs into a round orb when dragged, and expands into a unified command hub for media, focus timers, drag-and-drop file parking, interactive tasks & notes, audio mixing, clipboard history, and live system monitoring.

---

## Direct Downloads

| Download | Description | Link |
|---|---|---|
| **Full Application (ZIP)** *(Recommended)* | Complete latest source + setup script (`setup.ps1`) + launcher | [Download DynamicNotch (main.zip)](https://github.com/Rijiya001/NotchApp/archive/refs/heads/main.zip) |
| **Desktop Shortcut (`DynamicNotch.lnk`)** | Pre-built Windows shortcut configured for `D:\QUICK TASKBAR` | [Download DynamicNotch.lnk](https://github.com/Rijiya001/NotchApp/raw/main/DynamicNotch.lnk) |
| **Standalone Executable (`DynamicNotch.exe`)** | Legacy standalone PyInstaller build *(may be blocked by Windows 11 Smart App Control)* | [Download DynamicNotch.exe](https://github.com/Rijiya001/NotchApp/raw/main/NotchApp/dist/DynamicNotch.exe) |

> [!NOTE]
> **Windows 11 Smart App Control Note:** Unsigned `.exe` files (such as PyInstaller builds) are often blocked by Windows Smart App Control. Deploying with the steps below uses Microsoft/PSF-signed `pythonw.exe` via a standard Windows `.lnk` shortcut, so it launches cleanly with **zero console window** and **no Smart App Control block**.

---

## Complete Deployment Guide (Windows 10 / 11)

### Prerequisites
- **Windows 10 or Windows 11**
- **Python 3.10 – 3.13** installed from [python.org](https://www.python.org/downloads/) *(during setup, check **"Add python.exe to PATH"**)*

---

### Option 1: One-Step Automatic Deployment (Recommended)

1. **Download the app** using the [Full Application ZIP](https://github.com/Rijiya001/NotchApp/archive/refs/heads/main.zip) (and extract it anywhere, e.g. `D:\QUICK TASKBAR` or `C:\Apps\NotchApp`), or clone with Git:
   ```powershell
   git clone https://github.com/Rijiya001/NotchApp.git
   cd NotchApp
   ```
2. **Run the setup script** in PowerShell inside the extracted folder:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```
   This automatically:
   - Creates a local `.venv` virtual environment
   - Installs all verified dependencies from `requirements.txt` (`PyQt6==6.8.1`, `psutil`, `pycaw`, `comtypes`)
   - Generates a working `DynamicNotch.lnk` shortcut **both in the project folder and on your Desktop** pointing to your exact install path
   - Launches **DynamicNotch** in the background immediately

3. **Open anytime**: Double-click **`DynamicNotch`** on your **Desktop** (or `DynamicNotch.lnk` in the project folder). You can also right-click `DynamicNotch.lnk` → **Pin to Start** or **Pin to taskbar**.

---

### Option 2: Manual Step-by-Step Deployment

If you prefer to set up the environment and shortcut manually:

1. **Open PowerShell** in the project folder and create a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. **Test run** (with console output):
   ```powershell
   .\.venv\Scripts\python.exe .\NotchApp\main.py
   ```
3. **Create a Desktop Shortcut** (so you can launch directly without opening a terminal):
   - Right-click your **Desktop** → **New → Shortcut**
   - Set **Target / Location** to (replace `<PATH_TO_APP>` with your folder, e.g. `D:\QUICK TASKBAR`):
     ```text
     "<PATH_TO_APP>\.venv\Scripts\pythonw.exe" "<PATH_TO_APP>\NotchApp\main.py"
     ```
   - Name it **`DynamicNotch`** and click **Finish**
   - Right-click the new shortcut → **Properties** → set **Start in** to:
     ```text
     <PATH_TO_APP>\NotchApp
     ```
4. *(Optional)* **If using the pre-made `DynamicNotch.lnk` file**:
   Place the extracted project at `D:\QUICK TASKBAR` so `D:\QUICK TASKBAR\.venv\Scripts\pythonw.exe` and `D:\QUICK TASKBAR\NotchApp\main.py` match the shortcut target, then copy `DynamicNotch.lnk` to your Desktop.

---

### Option 3: Enable Auto-Start with Windows

Once **DynamicNotch** is running:
1. Click the notch (or press `Ctrl + Alt + N`) to expand it.
2. Click the **Settings (⚙)** icon in the top-right corner.
3. Check **Start with Windows**.

---

### Option 4: Build a Standalone `.exe` Yourself (Optional)

If Smart App Control is off on your PC and you want to bundle your own `.exe`:
```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
cd NotchApp
..\.venv\Scripts\pyinstaller.exe DynamicNotch.spec
```
The compiled executable will be generated at `NotchApp\dist\DynamicNotch.exe`.

---

## Features

- **Edge-Dockable Notch & Orb Dragging**: Drag the collapsed notch anywhere on screen—it morphs into a floating round orb with an eye-tracking mascot and snaps cleanly to the nearest screen edge (`top`, `bottom`, `left`, or `right`) when released.
- **Now Playing (`Media`)**: Detects live Windows media sessions (title, artist, album art, seekable progress bar, play/pause/next/prev) using a signed PowerShell SMTC bridge.
- **Focus Timer (`Timer`)**: Presets (`5`, `10`, `25`, `45` min), +/- 1 min adjustment, live countdown in the collapsed pill, and completion chime.
- **Drag-and-Drop File Shelf (`Shelf`)**: Drag files, folders, URLs, or text onto the notch to park them; drag them back out into any app, copy file mime data, or pin the shelf open.
- **Interactive Tasks & Scratchpad (`Tasks`)**:
  - **Task Lists**: Checkboxes with green completion state, timestamps, priority levels (`High`, `Normal`, `Low`), inline editing, `All / Active / Done` filters, progress bar, and one-click 25-minute task Focus timer.
  - **Scratchpad Notes**: Multi-tab auto-saving notes with Markdown preview and `.md` / `.txt` export.
- **Control Center (`Mixer`)**: 2-column layout with **Sound Mute**, **Keep Awake** (prevents screen/PC sleep), **Wi-Fi / Bluetooth** quick links, **Master Volume**, **Screen Brightness** (WMI), **Bookmarks**, **Lock PC**, and a grouped **Per-App Volume Mixer** with app icons and per-app mute toggles.
- **Clipboard History (`Clips`)**: Captures text, links, and images; includes search filter, pinning, direct **`Copy`** button, and one-click **`Paste`** (`Ctrl+V` into your previous app).
- **System Monitor (`System`)**: Accurate 1-second **CPU % & GHz**, **Memory (GB & %)**, **Disk (`C:`)**, **Battery & charging status**, and live **Network upload/download speed**.
- **Notch-First Quick Launcher**: Searches NotchApp features and saved bookmarks first (even on partial queries like `shel`, `ta`, `cl`), followed by calculator, unit conversions, installed Windows apps, settings, and local files.

---

## Keyboard Shortcuts

| Feature | Global Shortcut (Anywhere) | Inside Notch |
|---|---|---|
| **Quick Launcher** | `Ctrl + Alt + Space` | `Ctrl + K` |
| **Media / Toggle Notch** | `Ctrl + Alt + N` | `Ctrl + 1` |
| **Focus Timer** | `Ctrl + Alt + F` | `Ctrl + 2` |
| **File Shelf** | `Ctrl + Alt + S` | `Ctrl + 3` |
| **Tasks & Scratchpad** | `Ctrl + Alt + T` | `Ctrl + 4` |
| **Control Center / Mixer** | `Ctrl + Alt + M` | `Ctrl + 5` |
| **Clipboard History** | `Ctrl + Alt + V` | `Ctrl + 6` |
| **System Monitor** | `Ctrl + Alt + P` | `Ctrl + 7` |
| **Collapse Notch** | Repeat active global shortcut | `Esc` |

### Launcher Quick Commands
- `todo <task>` / `task <task>` — Add a checkbox task directly to your Tasks tab
- `note <text>` — Append a bullet note directly to Scratchpad
- `timer 15` / `focus 25` — Start a countdown timer
- `125 * 4` / `10 kg to lbs` — Inline calculator & unit converter

---

## Local Data Files

All user data stays local in your Windows user profile (`%USERPROFILE%`):
- `~/.notch_shelf.json` — Parked File Shelf items
- `~/.notch_notes.json` — Scratchpad notes and Tasks
- `~/.notch_clipboard.json` — Saved text clipboard history and pins
- `~/.notch_bookmarks.json` — Custom launcher bookmarks

