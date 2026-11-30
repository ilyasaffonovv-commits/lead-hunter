"""Lead Hunter window: the same steps as menu.py, with buttons. Standard library only (tkinter)."""
from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

ROOT = Path(__file__).resolve().parent
PY = sys.executable

T = {
    "ru": {
        "title": "Lead Hunter", "city": "Город", "count": "Сколько сайтов", "find": "1. Найти клиентов",
        "approve": "Одобрить", "skip": "Пропустить", "reload": "Обновить список", "write": "3. Писать одобренным",
        "inbox": "4. Забрать ответы", "status": "5. Состояние", "drafts": "2. Черновики",
        "none": "Черновиков пока нет. Нажми «1. Найти клиентов».", "busy": "Уже идёт, подожди...",
        "done": "Готово.", "approved": "Одобрено: {n}", "pick": "Выбери черновик в списке.",
        "write_note": "Откроется WhatsApp. Кнопку Send нажимаешь ты. Продолжить?",
    },
    "en": {
        "title": "Lead Hunter", "city": "City", "count": "How many sites", "find": "1. Find clients",
        "approve": "Approve", "skip": "Skip", "reload": "Reload list", "write": "3. Write to approved",
        "inbox": "4. Import replies", "status": "5. Status", "drafts": "2. Drafts",
        "none": "No drafts yet. Press \"1. Find clients\".", "busy": "Already running, wait...",
        "done": "Done.", "approved": "Approved: {n}", "pick": "Pick a draft in the list.",
        "write_note": "WhatsApp will open. You press Send yourself. Continue?",
    },
}


class App(tk.Tk):
    def __init__(self, lang: str) -> None:
        super().__init__()
        self.L = T[lang]
        self.title(self.L["title"])
        self.geometry("900x640")
        self.busy = False
        self.q: queue.Queue = queue.Queue()
        self.drafts: list[dict] = []
        self.skipped: set[str] = set()
        self._build()
        self.reload()
        self.after(100, self.pump)

    def pump(self) -> None:
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'say':
                    self.say(val)
                else:
                    self.finish(val)
        except queue.Empty:
            pass
        self.after(100, self.pump)

    def _build(self) -> None:
        L = self.L
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text=L["city"]).pack(side="left")
        self.city = tk.StringVar(value="Алматы")
        ttk.Entry(top, textvariable=self.city, width=16).pack(side="left", padx=4)
        ttk.Label(top, text=L["count"]).pack(side="left")
        self.n = tk.StringVar(value="20")
        ttk.Entry(top, textvariable=self.n, width=5).pack(side="left", padx=4)
        ttk.Button(top, text=L["find"], command=self.find).pack(side="left", padx=6)
        ttk.Button(top, text=L["write"], command=self.write).pack(side="left")
        ttk.Button(top, text=L["inbox"], command=lambda: self.run_bg([["inbox"]])).pack(side="left", padx=6)
        ttk.Button(top, text=L["status"], command=lambda: self.run_bg([["status"], ["report"]])).pack(side="left")

        mid = ttk.LabelFrame(self, text=L["drafts"], padding=6)
        mid.pack(fill="both", expand=True, padx=8)
        self.lb = tk.Listbox(mid, height=8, exportselection=False)
        self.lb.pack(fill="x")
        self.lb.bind("<<ListboxSelect>>", lambda e: self.show())
        self.text = scrolledtext.ScrolledText(mid, height=8, wrap="word")
        self.text.pack(fill="both", expand=True, pady=4)
        bt = ttk.Frame(mid)
        bt.pack(fill="x")
        ttk.Button(bt, text=L["approve"], command=self.approve).pack(side="left")
        ttk.Button(bt, text=L["skip"], command=self.skip).pack(side="left", padx=6)
        ttk.Button(bt, text=L["reload"], command=self.reload).pack(side="left")

        self.log = scrolledtext.ScrolledText(self, height=10, state="disabled", wrap="word")
        self.log.pack(fill="x", padx=8, pady=8)

    def say(self, s: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", s)
        self.log.see("end")
        self.log.configure(state="disabled")

    def run_bg(self, cmds: list[list[str]], after=None) -> None:
        if self.busy:
            self.say(self.L["busy"] + "\n")
            return
        self.busy = True

        def work() -> None:
            for c in cmds:
                self.q.put(("say", "\n$ run.py " + " ".join(c) + "\n"))
                p = subprocess.Popen([PY, str(ROOT / "run.py"), *c], cwd=ROOT, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                for line in p.stdout:  # type: ignore[union-attr]
                    self.q.put(("say", line))
                p.wait()
            self.q.put(("done", after))

        threading.Thread(target=work, daemon=True).start()

    def finish(self, after) -> None:
        self.busy = False
        self.say(self.L["done"] + "\n")
        if after:
            after()

    def find(self) -> None:
        n = self.n.get().strip() or "20"
        self.run_bg([["harvest", "--cities", self.city.get().strip() or "Алматы"],
                     ["audit", "--limit", n], ["draft", "--limit", n]], after=self.reload)

    def write(self) -> None:
        if messagebox.askyesno(self.L["title"], self.L["write_note"]):
            self.run_bg([["outreach"]])

    def data_dir(self) -> Path:
        out = subprocess.run([PY, "-c", "from autobot.datadir import data_dir; print(data_dir())"],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        return Path(out.stdout.strip().splitlines()[-1])

    def reload(self) -> None:
        self.drafts, seen = [], set()
        ledger = self.data_dir() / "queue" / "drafted.jsonl"
        if ledger.exists():
            for line in ledger.read_text(encoding="utf-8").splitlines():
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d["id"] not in seen and d["id"] not in self.skipped:
                    seen.add(d["id"])
                    self.drafts.append(d)
        self.lb.delete(0, "end")
        for d in self.drafts:
            self.lb.insert("end", f"{d['company']}  ({d.get('city', '')})  {d.get('website') or '-'}")
        self.text.delete("1.0", "end")
        if not self.drafts:
            self.text.insert("end", self.L["none"])

    def current(self) -> int | None:
        sel = self.lb.curselection()
        return sel[0] if sel else None

    def show(self) -> None:
        i = self.current()
        if i is None:
            return
        d = self.drafts[i]
        self.text.delete("1.0", "end")
        for p in d.get("problems", [])[:3]:
            self.text.insert("end", "- " + p + "\n")
        self.text.insert("end", "\n" + d["message"])

    def approve(self) -> None:
        i = self.current()
        if i is None:
            self.say(self.L["pick"] + "\n")
            return
        d = self.drafts[i]
        self.run_bg([["promote", d["id"]]], after=self.reload)
        self.say(self.L["approved"].format(n=1) + "\n")

    def skip(self) -> None:
        i = self.current()
        if i is None:
            self.say(self.L["pick"] + "\n")
            return
        self.skipped.add(self.drafts[i]["id"])
        self.reload()


def main() -> int:
    lang = "en"
    if "--lang" in sys.argv:
        i = sys.argv.index("--lang")
        if i + 1 < len(sys.argv) and sys.argv[i + 1] in T:
            lang = sys.argv[i + 1]
    App(lang).mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
