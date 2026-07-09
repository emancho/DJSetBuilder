"""DJ Set List Builder.

Uses a library CSV produced by the BPM analyzer GUI (columns: artist,title,bpm)
as the song database. Build a set incrementally and linearly — songs connect to
each other like a linked list — add/remove/reorder tracks, watch the BPM
transition between adjacent songs, and save/resume the session as JSON.

Standard library only: tkinter, csv, json, os.
"""

import csv
import json
import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

SESSION_VERSION = 1
REQUIRED_COLUMNS = {"artist", "title", "bpm"}


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
class SetList:
    """An ordered chain of songs with linked-list-style operations.

    Backed by a Python list; rows are identified by index. Duplicates are
    allowed (the same track may appear twice in a set).
    """

    def __init__(self, library_csv=None):
        self.songs = []          # list of {"artist": str, "title": str, "bpm": int}
        self.library_csv = library_csv

    # -- linked-list semantics ------------------------------------------------
    def append(self, song):
        """Connect a song to the end of the chain."""
        self.songs.append(dict(song))

    def insert(self, index, song):
        """Splice a song into the chain at ``index``."""
        self.songs.insert(index, dict(song))

    def remove(self, index):
        """Unlink and return the song at ``index``."""
        return self.songs.pop(index)

    def move(self, index, delta):
        """Swap the song at ``index`` with its neighbor (delta -1/+1).

        Clamps at the ends. Returns the song's new index.
        """
        new_index = index + delta
        if new_index < 0 or new_index >= len(self.songs):
            return index  # clamped — nothing to do
        self.songs[index], self.songs[new_index] = (
            self.songs[new_index],
            self.songs[index],
        )
        return new_index

    def transition(self, index):
        """BPM delta from the previous song; None for the first song."""
        if index <= 0:
            return None
        return self.songs[index]["bpm"] - self.songs[index - 1]["bpm"]

    def __len__(self):
        return len(self.songs)

    # -- session (de)serialization ---------------------------------------------
    def to_dict(self):
        return {
            "version": SESSION_VERSION,
            "library_csv": self.library_csv,
            "setlist": [dict(s) for s in self.songs],
        }

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            raise ValueError("Session data must be a JSON object.")
        for key in ("version", "setlist"):
            if key not in d:
                raise ValueError(f"Session file is missing the '{key}' field.")
        if not isinstance(d["setlist"], list):
            raise ValueError("'setlist' must be a list.")
        sl = cls(library_csv=d.get("library_csv"))
        for i, song in enumerate(d["setlist"]):
            try:
                sl.append(
                    {
                        "artist": str(song["artist"]),
                        "title": str(song["title"]),
                        "bpm": int(song["bpm"]),
                    }
                )
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError(f"Invalid song at setlist position {i + 1}: {e}")
        return sl


def load_library_csv(path):
    """Read a library CSV into a list of song dicts.

    Requires artist/title/bpm columns (extra columns — like the stray index
    column sort_csv.py writes — are tolerated). Malformed rows are skipped.

    Returns (songs, skipped_count).
    """
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = {(name or "").strip().lower() for name in (reader.fieldnames or [])}
        missing = REQUIRED_COLUMNS - fieldnames
        if missing:
            raise ValueError(
                f"CSV is missing required column(s): {', '.join(sorted(missing))}. "
                "Expected a library file with artist, title and bpm columns."
            )
        songs, skipped = [], 0
        for row in reader:
            # Normalize keys case-insensitively so 'BPM' etc. also work.
            normalized = {(k or "").strip().lower(): v for k, v in row.items()}
            try:
                songs.append(
                    {
                        "artist": (normalized["artist"] or "").strip(),
                        "title": (normalized["title"] or "").strip(),
                        "bpm": int(float(normalized["bpm"])),
                    }
                )
            except (KeyError, TypeError, ValueError):
                skipped += 1
        return songs, skipped


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
class SetListBuilderApp:
    BASE_TITLE = "DJ Set Builder — Set List Builder"

    def __init__(self, root):
        self.root = root
        self.library = []            # full library (list of song dicts)
        self.filtered = []           # library rows currently shown (after search)
        self.setlist = SetList()
        self.session_path = None     # last save path for quick "Save Session"
        self.dirty = False
        self._sort_state = {}        # column -> bool (descending?)

        root.minsize(900, 480)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._build_toolbar()
        self._build_panes()
        self._build_status_bar()
        self._refresh_title()

    # -- UI construction --------------------------------------------------------
    def _build_toolbar(self):
        bar = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        bar.pack(fill="x")
        ttk.Button(bar, text="Load Library CSV…", command=self.load_library).pack(
            side="left"
        )
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="Load Session…", command=self.load_session).pack(
            side="left"
        )
        ttk.Button(bar, text="Save Session", command=self.save_session).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(bar, text="Save Session As…", command=self.save_session_as).pack(
            side="left", padx=(6, 0)
        )
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="Export Set as CSV…", command=self.export_csv).pack(
            side="left"
        )

    def _build_panes(self):
        body = ttk.Frame(self.root, padding=8)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(2, weight=1)
        body.rowconfigure(0, weight=1)

        # --- Left pane: library ---
        left = ttk.LabelFrame(body, text="Library", padding=6)
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)

        search_row = ttk.Frame(left)
        search_row.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text="Search:").grid(row=0, column=0, padx=(0, 6))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._refresh_library())
        ttk.Entry(search_row, textvariable=self.search_var).grid(
            row=0, column=1, sticky="ew"
        )

        self.lib_tree = ttk.Treeview(
            left, columns=("artist", "title", "bpm"), show="headings", selectmode="extended"
        )
        for col, width in (("artist", 180), ("title", 220), ("bpm", 60)):
            self.lib_tree.heading(
                col, text=col.upper() if col == "bpm" else col.capitalize(),
                command=lambda c=col: self._sort_library(c),
            )
            self.lib_tree.column(col, width=width, anchor="w", stretch=(col != "bpm"))
        self.lib_tree.grid(row=1, column=0, sticky="nsew")
        lib_scroll = ttk.Scrollbar(left, orient="vertical", command=self.lib_tree.yview)
        self.lib_tree.configure(yscrollcommand=lib_scroll.set)
        lib_scroll.grid(row=1, column=1, sticky="ns")
        self.lib_tree.bind("<Double-1>", lambda e: self.add_selected())

        # --- Middle: action buttons ---
        mid = ttk.Frame(body, padding=(10, 0))
        mid.grid(row=0, column=1, sticky="ns")
        mid.rowconfigure(0, weight=1)
        mid.rowconfigure(5, weight=1)
        ttk.Button(mid, text="Add →", command=self.add_selected).grid(row=1, pady=4)
        ttk.Button(mid, text="← Remove", command=self.remove_selected).grid(row=2, pady=4)
        ttk.Button(mid, text="↑ Move Up", command=lambda: self.move_selected(-1)).grid(
            row=3, pady=4
        )
        ttk.Button(mid, text="↓ Move Down", command=lambda: self.move_selected(1)).grid(
            row=4, pady=4
        )

        # --- Right pane: set list ---
        right = ttk.LabelFrame(body, text="Set List", padding=6)
        right.grid(row=0, column=2, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)

        self.set_tree = ttk.Treeview(
            right,
            columns=("pos", "artist", "title", "bpm", "delta"),
            show="headings",
            selectmode="browse",
        )
        headings = (
            ("pos", "#", 36, "center"),
            ("artist", "Artist", 160, "w"),
            ("title", "Title", 200, "w"),
            ("bpm", "BPM", 56, "center"),
            ("delta", "Δ BPM", 64, "center"),
        )
        for col, text, width, anchor in headings:
            self.set_tree.heading(col, text=text)
            self.set_tree.column(
                col, width=width, anchor=anchor, stretch=(col in ("artist", "title"))
            )
        self.set_tree.grid(row=0, column=0, sticky="nsew")
        set_scroll = ttk.Scrollbar(right, orient="vertical", command=self.set_tree.yview)
        self.set_tree.configure(yscrollcommand=set_scroll.set)
        set_scroll.grid(row=0, column=1, sticky="ns")

    def _build_status_bar(self):
        self.status_var = tk.StringVar()
        ttk.Label(
            self.root, textvariable=self.status_var, padding=(8, 4), foreground="#555"
        ).pack(fill="x", side="bottom")
        self._refresh_status()

    # -- Library pane -----------------------------------------------------------
    def load_library(self, path=None):
        if path is None:
            path = filedialog.askopenfilename(
                title="Load library CSV",
                filetypes=[("CSV files", "*.csv"), ("All files", "*")],
            )
            if not path:
                return
        try:
            songs, skipped = load_library_csv(path)
        except (OSError, ValueError, csv.Error) as e:
            messagebox.showerror("Could not load library", str(e))
            return
        self.library = songs
        self.setlist.library_csv = path
        self._refresh_library()
        msg = f"Loaded {len(songs)} songs from {os.path.basename(path)}."
        if skipped:
            msg += f" Skipped {skipped} malformed row(s)."
        self._refresh_status(msg)

    @staticmethod
    def _song_key(song):
        return (song["artist"], song["title"], song["bpm"])

    def _refresh_library(self):
        """Re-apply the search filter and repopulate the library table.

        Songs currently in the set list are hidden from the library; they
        reappear when removed from the set.
        """
        in_set = {self._song_key(s) for s in self.setlist.songs}
        available = [s for s in self.library if self._song_key(s) not in in_set]
        query = self.search_var.get().strip().lower()
        if query:
            # Same semantics as search_music.py: case-insensitive substring
            # match on artist OR title.
            self.filtered = [
                s
                for s in available
                if query in s["artist"].lower() or query in s["title"].lower()
            ]
        else:
            self.filtered = available
        self.lib_tree.delete(*self.lib_tree.get_children())
        for i, s in enumerate(self.filtered):
            self.lib_tree.insert(
                "", "end", iid=str(i), values=(s["artist"], s["title"], s["bpm"])
            )

    def _sort_library(self, column):
        descending = self._sort_state.get(column, False)
        if column == "bpm":
            key = lambda s: s["bpm"]
        else:
            key = lambda s: s[column].lower()
        self.library.sort(key=key, reverse=descending)
        self._sort_state[column] = not descending
        self._refresh_library()

    # -- Set list operations ------------------------------------------------------
    def add_selected(self):
        """Insert the selected library song(s) after the selected set-list row
        (or append to the end if nothing is selected)."""
        selection = self.lib_tree.selection()
        if not selection:
            self._refresh_status("Select a song in the library first.")
            return
        songs = [self.filtered[int(iid)] for iid in selection]

        set_sel = self.set_tree.selection()
        if set_sel:
            insert_at = int(set_sel[0]) + 1  # after the selected row
            for offset, song in enumerate(songs):
                self.setlist.insert(insert_at + offset, song)
            focus_index = insert_at + len(songs) - 1
        else:
            for song in songs:
                self.setlist.append(song)
            focus_index = len(self.setlist) - 1

        self._mark_dirty()
        self._refresh_setlist(select_index=focus_index)

    def remove_selected(self):
        sel = self.set_tree.selection()
        if not sel:
            self._refresh_status("Select a song in the set list to remove.")
            return
        index = int(sel[0])
        self.setlist.remove(index)
        self._mark_dirty()
        # Keep selection on the row that slid into this slot (or the new last row).
        next_index = min(index, len(self.setlist) - 1)
        self._refresh_setlist(select_index=next_index if next_index >= 0 else None)

    def move_selected(self, delta):
        sel = self.set_tree.selection()
        if not sel:
            self._refresh_status("Select a song in the set list to move.")
            return
        index = int(sel[0])
        new_index = self.setlist.move(index, delta)
        if new_index != index:
            self._mark_dirty()
        self._refresh_setlist(select_index=new_index)

    def _refresh_setlist(self, select_index=None):
        # Set membership changed — re-filter the library so songs in the set
        # are hidden and removed songs reappear.
        self._refresh_library()
        self.set_tree.delete(*self.set_tree.get_children())
        for i, song in enumerate(self.setlist.songs):
            delta = self.setlist.transition(i)
            if delta is None:
                delta_text = "—"
            else:
                delta_text = f"{delta:+d}".replace("-", "−")  # typographic minus
            self.set_tree.insert(
                "",
                "end",
                iid=str(i),
                values=(i + 1, song["artist"], song["title"], song["bpm"], delta_text),
            )
        if select_index is not None and 0 <= select_index < len(self.setlist):
            iid = str(select_index)
            self.set_tree.selection_set(iid)
            self.set_tree.see(iid)
        self._refresh_status()

    # -- Session save / load -----------------------------------------------------
    def save_session(self):
        if self.session_path is None:
            self.save_session_as()
            return
        self._write_session(self.session_path)

    def save_session_as(self):
        path = filedialog.asksaveasfilename(
            title="Save session as…",
            defaultextension=".json",
            filetypes=[("Set list session", "*.json")],
            initialfile="setlist-session.json",
        )
        if not path:
            return
        self._write_session(path)

    def _write_session(self, path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.setlist.to_dict(), f, indent=2, ensure_ascii=False)
        except OSError as e:
            messagebox.showerror("Could not save session", str(e))
            return
        self.session_path = path
        self.dirty = False
        self._refresh_title()
        self._refresh_status(f"Session saved to {os.path.basename(path)}.")

    def load_session(self):
        if not self._confirm_discard_unsaved():
            return
        path = filedialog.askopenfilename(
            title="Load session",
            filetypes=[("Set list session", "*.json"), ("All files", "*")],
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            setlist = SetList.from_dict(data)
        except (OSError, json.JSONDecodeError, ValueError) as e:
            messagebox.showerror("Could not load session", str(e))
            return

        self.setlist = setlist
        self.session_path = path
        self.dirty = False

        # Try to restore the library the session was built from.
        lib = setlist.library_csv
        if lib and os.path.exists(lib):
            self.load_library(path=lib)
        elif lib:
            messagebox.showinfo(
                "Library not found",
                f"The session's library CSV was not found:\n{lib}\n\n"
                "Load a library manually to keep adding songs.",
            )
        self._refresh_title()
        self._refresh_setlist()
        self._refresh_status(f"Session loaded from {os.path.basename(path)}.")

    def export_csv(self):
        if not len(self.setlist):
            self._refresh_status("Set list is empty — nothing to export.")
            return
        path = filedialog.asksaveasfilename(
            title="Export set list as CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile="setlist.csv",
        )
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["position", "artist", "title", "bpm"])
                for i, song in enumerate(self.setlist.songs, 1):
                    writer.writerow([i, song["artist"], song["title"], song["bpm"]])
        except OSError as e:
            messagebox.showerror("Could not export CSV", str(e))
            return
        self._refresh_status(f"Set list exported to {os.path.basename(path)}.")

    # -- Dirty tracking / close ----------------------------------------------------
    def _mark_dirty(self):
        self.dirty = True
        self._refresh_title()

    def _confirm_discard_unsaved(self):
        """Returns True if it's OK to proceed (saved, or user chose to discard)."""
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel(
            "Unsaved changes",
            "The set list has unsaved changes.\n\nSave the session first?",
        )
        if answer is None:  # Cancel
            return False
        if answer:  # Yes → save
            self.save_session()
            return not self.dirty  # False if the save dialog was cancelled
        return True  # No → discard

    def on_close(self):
        if self._confirm_discard_unsaved():
            self.root.destroy()

    # -- Chrome ---------------------------------------------------------------------
    def _refresh_title(self):
        title = self.BASE_TITLE
        if self.session_path:
            title += f" — {os.path.basename(self.session_path)}"
        if self.dirty:
            title += " *"
        self.root.title(title)

    def _refresh_status(self, message=None):
        base = f"Library: {len(self.library)} songs · Set: {len(self.setlist)} songs"
        self.status_var.set(f"{base} — {message}" if message else base)


def main():
    root = tk.Tk()
    SetListBuilderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
