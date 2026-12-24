#!/usr/bin/env python3
"""TARGET Shop Manager: add an app with a name, an icon and a link. Units see it without an app update."""
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import shop_core as shop


class ShopManager(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("TARGET Shop Manager")
        self.geometry("980x620")
        self.minsize(860, 540)
        style = ttk.Style(self)
        style.configure(".", font=("Segoe UI", 11))
        style.configure("Treeview", rowheight=30)
        style.configure("Big.TButton", font=("Segoe UI", 12, "bold"), padding=8)
        self.name, self.link = tk.StringVar(), tk.StringVar()
        self.icon, self.category = tk.StringVar(), tk.StringVar()
        self.package = None                 # None = a new app
        self.busy = False
        self.calls = queue.Queue()          # work for the window, sent by the worker thread
        self._build()
        self.reload()
        self.after(80, self._drain)

    def _build(self):
        root = ttk.Frame(self, padding=16)
        root.pack(fill="both", expand=True)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        left = ttk.Frame(root)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 20))
        ttk.Label(left, text="In the shop now", font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(0, 6))
        self.list = ttk.Treeview(left, columns=("n", "k"), show="headings", selectmode="browse")
        self.list.heading("n", text="App")
        self.list.heading("k", text="Download")
        self.list.column("n", width=210)
        self.list.column("k", width=110)
        self.list.pack(fill="y", expand=True)
        self.list.bind("<<TreeviewSelect>>", self._select)
        self.del_btn = ttk.Button(left, text="Remove from shop", command=self._remove, state="disabled")
        self.del_btn.pack(fill="x", pady=(8, 0))

        f = ttk.Frame(root)
        f.grid(row=0, column=1, sticky="nsew")
        f.columnconfigure(1, weight=1)
        head = ttk.Frame(f)
        head.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        self.title_lbl = ttk.Label(head, font=("Segoe UI", 16, "bold"))
        self.title_lbl.pack(side="left")
        ttk.Button(head, text="New app", command=self.new).pack(side="right")

        self._row(f, 1, "Name", ttk.Entry(f, textvariable=self.name))
        self.link_hint = self._row(f, 2, "Link to the APK", ttk.Entry(f, textvariable=self.link), " ",
                                   lambda: self._pick(self.link, "Android app", "*.apk"))
        self._row(f, 3, "Icon", ttk.Entry(f, textvariable=self.icon),
                  "A picture file or a link. Leave empty to use the app's own icon.",
                  lambda: self._pick(self.icon, "Picture", "*.png *.jpg *.jpeg *.webp"))
        self.cat = ttk.Combobox(f, textvariable=self.category)
        self._row(f, 4, "Category", self.cat)
        self.go = ttk.Button(f, style="Big.TButton", command=self._save)
        self.go.grid(row=10, column=1, columnspan=2, sticky="ew", pady=(14, 8))
        self.bar = ttk.Progressbar(f, maximum=100)
        self.bar.grid(row=11, column=1, columnspan=2, sticky="ew")
        self.out = tk.Text(f, height=8, wrap="word", state="disabled", relief="flat",
                           background="#F3F5F5", font=("Segoe UI", 11), padx=10, pady=8)
        self.out.grid(row=12, column=0, columnspan=3, sticky="nsew", pady=(12, 0))
        f.rowconfigure(12, weight=1)

    def _row(self, f, n, text, widget, hint=None, browse=None):
        ttk.Label(f, text=text).grid(row=n * 2 - 1, column=0, sticky="w", padx=(0, 14), pady=(6, 0))
        widget.grid(row=n * 2 - 1, column=1, columnspan=1 if browse else 2, sticky="ew", pady=(6, 0), ipady=3)
        if browse:
            ttk.Button(f, text="Choose file", command=browse).grid(row=n * 2 - 1, column=2, padx=(8, 0), pady=(6, 0))
        if hint:
            label = ttk.Label(f, text=hint, foreground="#5A6668", font=("Segoe UI", 9))
            label.grid(row=n * 2, column=1, columnspan=2, sticky="w")
            return label

    # ---- the form
    def reload(self):
        self.items = {a["package"]: a for a in shop.apps() if a.get("package")}
        self.list.delete(*self.list.get_children())
        for p, a in self.items.items():
            self.list.insert("", "end", iid=p, values=(a["name"], "Direct" if a.get("url") else "Google Play"))
        self.cat["values"] = sorted({a["category"] for a in self.items.values() if a.get("category")})
        self.new()

    def new(self):
        self.package = None
        self.list.selection_remove(*self.list.selection())
        for v in (self.name, self.link, self.icon, self.category):
            v.set("")
        self.title_lbl["text"] = "Add a new app"
        self.go["text"] = "Add to shop"
        self.link_hint["text"] = "A Google Drive link, a direct link, or a file on this computer."
        self.del_btn["state"] = "disabled"

    def _select(self, _event=None):
        if self.busy or not self.list.selection():
            return
        self.package = self.list.selection()[0]
        a = self.items[self.package]
        self.name.set(a["name"])
        self.category.set(a.get("category", ""))
        self.link.set("")
        self.icon.set("")
        self.title_lbl["text"] = "Change this app"
        self.go["text"] = "Save changes"
        self.link_hint["text"] = "Only for a new version. Now in the shop: %s" % (a.get("versionName") or "Google Play link")
        self.del_btn["state"] = "normal"

    def _pick(self, var, kind, pattern):
        p = filedialog.askopenfilename(parent=self, filetypes=[(kind, pattern), ("All files", "*.*")])
        if p:
            var.set(os.path.normpath(p))

    # ---- actions
    def _save(self):
        args = dict(name=self.name.get(), source=self.link.get(), icon=self.icon.get(),
                    category=self.category.get(), package=self.package)
        self._run(lambda: shop.add_or_update(log=self.say, progress=self._progress,
                                             confirm=self._ask, **args)["name"] + " is in the shop.")

    def _remove(self):
        p = self.package
        if p and messagebox.askyesno("Remove app", "Remove %s from the shop?\n\nCustomers who already installed "
                                     "it keep it." % self.items[p]["name"], parent=self):
            self._run(lambda: shop.remove(p, log=self.say) or "Removed from the shop.")

    def _run(self, job):
        if self.busy:
            return
        self.busy = True
        self.go["state"] = self.del_btn["state"] = "disabled"
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.config(state="disabled")

        def work():
            try:
                done = job()
                self.say("Saved. Checking that units can see it...")
                live = shop.wait_live()
                self.say("DONE. " + done + (" Units see it now." if live else
                         " Units will see it when the download network refreshes: usually within the hour, "
                         "at most about 12 hours. You don't need to do anything."))
                self.calls.put(self.reload)
            except shop.ShopError as e:
                self.say("STOPPED: %s" % e)
            except Exception as e:
                self.say("STOPPED: something unexpected went wrong (%s: %s)." % (type(e).__name__, e))
            finally:
                self.calls.put(self._idle)
        threading.Thread(target=work, daemon=True).start()

    def _idle(self):
        self.busy = False
        self.bar["value"] = 0
        self.go["state"] = "normal"
        self.del_btn["state"] = "normal" if self.package else "disabled"

    # ---- called from the worker thread
    def _ask(self, question):
        answer, ready = [], threading.Event()

        def show():
            answer.append(messagebox.askyesno("Please check", question, parent=self))
            ready.set()
        self.calls.put(show)
        ready.wait()
        return answer[0]

    def _progress(self, pct):
        self.calls.put(lambda: self.bar.configure(value=pct))

    def say(self, text):
        def show():
            self.out.config(state="normal")
            self.out.insert("end", text + "\n")
            self.out.see("end")
            self.out.config(state="disabled")
        self.calls.put(show)

    def _drain(self):
        while not self.calls.empty():
            self.calls.get()()
        self.after(80, self._drain)


if __name__ == "__main__":
    ShopManager().mainloop()
