"""Tkinter GUI for the DJ Set Builder BPM analyzer.

Pick a music folder, choose where to save the CSV (pre-filled with the
"<folder name>-BPM List.csv" naming convention), and watch a live progress
bar while the tracks are analyzed. The analysis runs on a background thread
so the window stays responsive.
"""

import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from process_music import analyze_music_library


class BPMAnalyzerApp:
    POLL_MS = 100  # how often the main thread drains the worker queue

    def __init__(self, root):
        self.root = root
        self.folder = None
        self.queue = queue.Queue()

        root.title("DJ Set Builder — BPM Analyzer")
        root.minsize(520, 220)

        main = ttk.Frame(root, padding=16)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)

        # --- Folder selection ---
        self.folder_var = tk.StringVar(value="No folder selected.")
        ttk.Label(main, text="Music folder to analyze:").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(main, textvariable=self.folder_var, foreground="#555").grid(
            row=1, column=0, sticky="w", pady=(0, 8)
        )
        self.choose_btn = ttk.Button(
            main, text="Choose Music Folder…", command=self.choose_folder
        )
        self.choose_btn.grid(row=2, column=0, sticky="w")

        # --- Analyze ---
        self.analyze_btn = ttk.Button(
            main, text="Analyze", command=self.start_analysis, state="disabled"
        )
        self.analyze_btn.grid(row=3, column=0, sticky="w", pady=(12, 8))

        # --- Progress ---
        self.progress = ttk.Progressbar(main, mode="determinate", maximum=100)
        self.progress.grid(row=4, column=0, sticky="ew", pady=(4, 4))

        self.status_var = tk.StringVar(value="")
        ttk.Label(main, textvariable=self.status_var, foreground="#555").grid(
            row=5, column=0, sticky="w"
        )

    # ---- UI actions (main thread) ----
    def choose_folder(self):
        folder = filedialog.askdirectory(title="Select the folder of music to analyze")
        if not folder:
            return
        self.folder = folder
        self.folder_var.set(folder)
        self.analyze_btn.config(state="normal")
        self.status_var.set("")
        self.progress["value"] = 0

    def start_analysis(self):
        if not self.folder:
            messagebox.showwarning("No folder", "Choose a music folder first.")
            return

        default_name = f"{os.path.basename(os.path.normpath(self.folder))}-BPM List.csv"
        out_path = filedialog.asksaveasfilename(
            title="Save BPM list as…",
            initialdir=self.folder,
            initialfile=default_name,
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not out_path:  # user cancelled the Save dialog
            return

        self._set_running(True)
        self.progress["value"] = 0
        self.status_var.set("Scanning for audio files…")

        worker = threading.Thread(
            target=self._run_analysis, args=(self.folder, out_path), daemon=True
        )
        worker.start()
        self.root.after(self.POLL_MS, self._poll_queue)

    # ---- Background worker (no widget access here) ----
    def _run_analysis(self, folder, out_path):
        try:
            count, path = analyze_music_library(
                folder,
                out_path,
                progress_callback=lambda i, total, name: self.queue.put(
                    ("progress", i, total, name)
                ),
            )
            self.queue.put(("done", count, path))
        except Exception as e:  # surface any unexpected failure to the UI
            self.queue.put(("error", str(e)))

    # ---- Queue drain (main thread) ----
    def _poll_queue(self):
        finished = False
        try:
            while True:
                msg = self.queue.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    _, i, total, name = msg
                    self.progress["maximum"] = total
                    self.progress["value"] = i
                    self.status_var.set(f"Analyzing {i} of {total}: {name}")
                elif kind == "done":
                    _, count, path = msg
                    finished = True
                    self._on_done(count, path)
                elif kind == "error":
                    _, err = msg
                    finished = True
                    self._on_error(err)
        except queue.Empty:
            pass

        if not finished:
            self.root.after(self.POLL_MS, self._poll_queue)

    def _on_done(self, count, path):
        self._set_running(False)
        if count > 0:
            self.status_var.set(f"Done — {count} songs saved.")
            messagebox.showinfo(
                "Analysis complete",
                f"Analyzed {count} songs.\n\nSaved to:\n{path}",
            )
        else:
            self.status_var.set("Done — no songs analyzed.")
            messagebox.showwarning(
                "No songs analyzed",
                "No supported audio files could be analyzed in that folder.",
            )

    def _on_error(self, err):
        self._set_running(False)
        self.status_var.set("Failed.")
        messagebox.showerror("Analysis failed", err)

    def _set_running(self, running):
        state = "disabled" if running else "normal"
        self.choose_btn.config(state=state)
        self.analyze_btn.config(state=state)


def main():
    root = tk.Tk()
    BPMAnalyzerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
