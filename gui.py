#!/usr/bin/env python3
"""
SteamUnlocker GUI — One-click game unlock installer.
Your own SteamDaddy-lite: Contrary API + Steam protocol fallback.
"""

import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from pathlib import Path
import threading
import sys

from core import SteamUnlocker


class SteamUnlockerGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("SteamUnlocker — Your Own Steam Tool")
        self.root.geometry("800x600")

        self.unlocker = SteamUnlocker()
        self.search_results = []
        self.build_ui()

    def build_ui(self):
        # Title
        ttk.Label(
            self.root,
            text="SteamUnlocker",
            font=("Segoe UI", 16, "bold")
        ).pack(pady=10)

        # App ID input
        frame = ttk.Frame(self.root, padding="10")
        frame.pack(fill=tk.X)

        ttk.Label(frame, text="Steam App ID:").pack(side=tk.LEFT)
        self.app_id_var = tk.StringVar()
        self.app_id_entry = ttk.Entry(frame, textvariable=self.app_id_var, width=15)
        self.app_id_entry.pack(side=tk.LEFT, padx=5)
        ttk.Button(frame, text="Unlock", command=self.on_unlock).pack(side=tk.LEFT, padx=5)
        ttk.Button(frame, text="Search by Name", command=self.on_search).pack(side=tk.LEFT, padx=5)

        # Steam path
        path_frame = ttk.Frame(self.root, padding="10")
        path_frame.pack(fill=tk.X)
        ttk.Label(path_frame, text="Steam path:").pack(side=tk.LEFT)
        self.path_var = tk.StringVar(value=str(self.unlocker.steam_root))
        self.path_entry = ttk.Entry(path_frame, textvariable=self.path_var, width=50)
        self.path_entry.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        ttk.Button(path_frame, text="Detect Steam", command=self.on_detect_steam).pack(side=tk.LEFT, padx=5)

        # Steam status
        self.steam_status_var = tk.StringVar(value="")
        ttk.Label(path_frame, textvariable=self.steam_status_var, foreground="green").pack(side=tk.LEFT, padx=10)

        # Search results section
        search_frame = ttk.LabelFrame(self.root, text="Search Results", padding="10")
        search_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.results_listbox = tk.Listbox(search_frame, height=6)
        self.results_listbox.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        self.results_listbox.bind("<<ListboxSelect>>", self.on_result_select)

        results_scroll = ttk.Scrollbar(search_frame, orient=tk.VERTICAL, command=self.results_listbox.yview)
        results_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.results_listbox.config(yscrollcommand=results_scroll.set)

        ttk.Button(search_frame, text="Select → Unlock", command=self.on_select_unlock).pack(side=tk.BOTTOM, pady=5)

        # Log area
        self.log_area = scrolledtext.ScrolledText(self.root, height=12, wrap=tk.WORD)
        self.log_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Status
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W).pack(
            fill=tk.X, padx=5, pady=2
        )

    def log(self, text):
        self.log_area.insert(tk.END, text + "\n")
        self.log_area.see(tk.END)

    def on_unlock(self):
        app_id_str = self.app_id_var.get().strip()
        if not app_id_str.isdigit():
            messagebox.showerror("Error", "Please enter a valid numeric App ID")
            return

        app_id = int(app_id_str)
        self.status_var.set(f"Unlocking app {app_id}...")
        self.log(f"[>] Starting unlock for App ID {app_id}...")

        thread = threading.Thread(target=self._unlock_thread, args=(app_id,), daemon=True)
        thread.start()

    def _unlock_thread(self, app_id):
        try:
            result = self.unlocker.unlock(app_id)

            if result.success:
                self.log(f"[✓] Success via {result.source}!")
                if result.lua_file:
                    self.log(f"    Lua: {result.lua_file}")
                for m in result.manifests:
                    self.log(f"    Manifest: {m}")
                self.status_var.set(f"App {app_id} unlocked — restart Steam to apply")
                self.root.after(0, lambda: messagebox.showinfo(
                    "Success",
                    f"App {app_id} unlocked via {result.source}!\n\n"
                    f"Lua: {result.lua_file or '(none)'}\n"
                    f"Manifests: {len(result.manifests)}\n\n"
                    f"Restart Steam to apply changes."
                ))
            else:
                self.log(f"[✗] Failed: {result.error}")
                self.status_var.set("Failed")
                self.root.after(0, lambda: messagebox.showerror("Error", result.error))

        except Exception as e:
            self.log(f"[✗] Exception: {e}")
            self.status_var.set("Error")
            self.root.after(0, lambda: messagebox.showerror("Error", str(e)))

    def on_detect_steam(self):
        """Auto-detect Steam installation and update the path field."""
        self.status_var.set("Detecting Steam...")
        self.log("[>] Detecting Steam installation...")

        from core import detect_steam_path
        detected = detect_steam_path()

        if detected:
            self.path_var.set(detected)
            self.unlocker.steam_root = Path(detected)
            self.unlocker.lua_dir = self.unlocker.steam_root / "config" / "stplug-in"
            self.unlocker.depotcache = self.unlocker.steam_root / "depotcache"
            self.unlocker.sd_depotcache = self.unlocker.steam_root / "steamdaddy" / "depotcache"
            self.steam_status_var.set(f"✓ Found: {detected}")
            self.status_var.set("Steam detected")
            self.log(f"[✓] Steam detected at: {detected}")
        else:
            self.steam_status_var.set("✗ Steam not found")
            self.status_var.set("Steam not detected")
            self.log("[✗] Steam not found — enter path manually")

    # ── Search by Game Name ──────────────────────────────────────────────

    def on_search(self):
        query = self.app_id_var.get().strip()
        if not query:
            messagebox.showinfo("Info", "Type a game name first (e.g., 'Chained Together')")
            return
        self.status_var.set(f"Searching for '{query}'...")
        self.log(f"[>] Searching Steam for: {query}")
        thread = threading.Thread(target=self._search_thread, args=(query,), daemon=True)
        thread.start()

    def _search_thread(self, query):
        try:
            results = self.unlocker.search_games(query)
            self.search_results = results

            self.root.after(0, self._show_search_results, results)
        except Exception as e:
            self.log(f"[✗] Search failed: {e}")
            self.status_var.set("Search failed")

    def _show_search_results(self, results):
        self.results_listbox.delete(0, tk.END)
        if not results:
            self.results_listbox.insert(tk.END, "No results found")
            self.status_var.set("No results found")
            return

        for app_id, name in results:
            self.results_listbox.insert(tk.END, f"{app_id} — {name}")
        self.status_var.set(f"Found {len(results)} result(s)")

    def on_result_select(self, event):
        selection = self.results_listbox.curselection()
        if not selection:
            return
        index = selection[0]
        if index < len(self.search_results):
            app_id, name = self.search_results[index]
            self.app_id_var.set(str(app_id))
            self.log(f"Selected: {name} (App ID: {app_id})")

    def on_select_unlock(self):
        selection = self.results_listbox.curselection()
        if not selection:
            messagebox.showinfo("Info", "Select a game from the search results first")
            return
        index = selection[0]
        if index >= len(self.search_results):
            return
        app_id, name = self.search_results[index]
        self.app_id_var.set(str(app_id))
        self.on_unlock()


def main():
    root = tk.Tk()
    app = SteamUnlockerGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()