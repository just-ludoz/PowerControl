"""
PowerControl - pannello di controllo per prestazioni e consumi (Windows).

NON e' un overclock a livello di voltaggi/moltiplicatori: usa strumenti
ufficiali (nvidia-smi, powercfg, RyzenAdj opzionale) con limiti di sicurezza.
Licenza: MIT
"""
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

import psutil

BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
PROFILES_FILE = os.path.join(BASE, "profiles.json")
IS_WIN = platform.system() == "Windows"
GUID_RE = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")

# Limiti di sicurezza (non superabili dall'interfaccia)
CPU_MAX_MIN, CPU_MAX_MAX = 50, 100        # % stato massimo processore
RYZEN_W_MIN, RYZEN_W_MAX = 10, 65         # watt
RYZEN_T_MIN, RYZEN_T_MAX = 60, 95         # gradi C
WATCHDOG_DEFAULT = 85                     # gradi C GPU

DEFAULT_PROFILES = {
    "Silenzioso":  {"gpu_pct": 70,  "cpu_max": 80,  "boost": 0},
    "Bilanciato":  {"gpu_pct": 100, "cpu_max": 100, "boost": 1},
    "Prestazioni": {"gpu_pct": 110, "cpu_max": 100, "boost": 2},
}
BOOST_MODES = {"Disattivato": 0, "Attivo": 1, "Aggressivo": 2}


# ---------------------------------------------------------------- utilita'
def run(cmd, timeout=10):
    flags = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           creationflags=flags)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def load_profiles():
    try:
        with open(PROFILES_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return dict(DEFAULT_PROFILES)


def save_profiles(p):
    with open(PROFILES_FILE, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- GPU NVIDIA
def gpu_info():
    if not shutil.which("nvidia-smi"):
        return None
    q = ("name,temperature.gpu,utilization.gpu,clocks.gr,clocks.mem,power.draw,"
         "power.limit,power.default_limit,power.min_limit,power.max_limit")
    rc, out = run(["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits"])
    if rc != 0 or not out:
        return None
    v = [x.strip() for x in out.splitlines()[0].split(",")]
    if len(v) < 10:
        return None
    return {"name": v[0], "temp": num(v[1]), "util": num(v[2]), "core": num(v[3]),
            "mem": num(v[4]), "draw": num(v[5]), "limit": num(v[6]),
            "default": num(v[7]), "min": num(v[8]), "max": num(v[9])}


def set_gpu_power(watts, info):
    lo, hi = info.get("min"), info.get("max")
    if lo is None or hi is None:
        return False, "Limiti di potenza GPU non disponibili."
    w = int(clamp(watts, lo, hi))
    rc, out = run(["nvidia-smi", "-pl", str(w)])
    return rc == 0, out


# ---------------------------------------------------------------- CPU (powercfg)
class CpuPlan:
    """Usa un piano di alimentazione dedicato: quello originale non viene toccato."""

    def __init__(self):
        self.original = self._active()
        self.own = None

    @staticmethod
    def _active():
        rc, out = run(["powercfg", "/getactivescheme"])
        m = GUID_RE.search(out) if rc == 0 else None
        return m.group(0) if m else None

    def _ensure(self):
        if self.own:
            return True
        rc, out = run(["powercfg", "/duplicatescheme", "SCHEME_BALANCED"])
        m = GUID_RE.search(out) if rc == 0 else None
        if not m:
            return False
        self.own = m.group(0)
        run(["powercfg", "/changename", self.own, "PowerControl"])
        return True

    def apply(self, max_pct, boost):
        if not IS_WIN:
            return False, "Disponibile solo su Windows."
        if not self._ensure():
            return False, "Impossibile creare il piano di alimentazione."
        max_pct = int(clamp(max_pct, CPU_MAX_MIN, CPU_MAX_MAX))
        for kind in ("/setacvalueindex", "/setdcvalueindex"):
            run(["powercfg", kind, self.own, "SUB_PROCESSOR", "PROCTHROTTLEMAX", str(max_pct)])
            run(["powercfg", kind, self.own, "SUB_PROCESSOR", "PERFBOOSTMODE", str(int(boost))])
        rc, out = run(["powercfg", "/setactive", self.own])
        return rc == 0, out

    def reset(self):
        if self.original:
            run(["powercfg", "/setactive", self.original])
        if self.own:
            run(["powercfg", "/delete", self.own])
            self.own = None


# ---------------------------------------------------------------- RyzenAdj (opzionale)
def ryzenadj_path():
    p = os.path.join(BASE, "ryzenadj.exe")
    return p if os.path.isfile(p) else shutil.which("ryzenadj")


def apply_ryzenadj(stapm, fast, slow, temp):
    path = ryzenadj_path()
    if not path:
        return False, "ryzenadj.exe non trovato (mettilo nella cartella del programma)."
    w = lambda x: int(clamp(x, RYZEN_W_MIN, RYZEN_W_MAX) * 1000)  # noqa: E731
    t = int(clamp(temp, RYZEN_T_MIN, RYZEN_T_MAX))
    rc, out = run([path, f"--stapm-limit={w(stapm)}", f"--fast-limit={w(fast)}",
                   f"--slow-limit={w(slow)}", f"--tctl-temp={t}"])
    return rc == 0, out


# ---------------------------------------------------------------- Applicazione
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PowerControl")
        self.geometry("760x720")
        self.profiles = load_profiles()
        self.cpu = CpuPlan()
        self.gpu = gpu_info()
        self.stats = {}
        self.watchdog_on = tk.BooleanVar(value=True)
        self.watchdog_temp = tk.IntVar(value=WATCHDOG_DEFAULT)
        self.tripped = False
        self.running = True
        self._build()
        threading.Thread(target=self._poll, daemon=True).start()
        self.after(1000, self._refresh)
        self.protocol("WM_DELETE_WINDOW", self._close)
        if IS_WIN and not is_admin():
            self.log("ATTENZIONE: non sei amministratore. Le modifiche potrebbero fallire.")
        if not IS_WIN:
            self.log("Sistema non Windows: solo monitoraggio disponibile.")

    # ---- interfaccia
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        mon = ttk.LabelFrame(self, text="Monitoraggio")
        mon.pack(fill="x", **pad)
        self.lbl = {}
        for i, k in enumerate(["CPU", "RAM", "GPU", "Potenza GPU"]):
            ttk.Label(mon, text=k + ":").grid(row=i, column=0, sticky="w", padx=8)
            self.lbl[k] = ttk.Label(mon, text="...")
            self.lbl[k].grid(row=i, column=1, sticky="w")

        prof = ttk.LabelFrame(self, text="Profili")
        prof.pack(fill="x", **pad)
        self.prof_var = tk.StringVar(value="Bilanciato")
        self.prof_box = ttk.Combobox(prof, textvariable=self.prof_var, state="readonly",
                                     values=list(self.profiles))
        self.prof_box.grid(row=0, column=0, padx=8, pady=6)
        ttk.Button(prof, text="Applica profilo", command=self.apply_profile).grid(row=0, column=1)
        ttk.Button(prof, text="Salva impostazioni come profilo", command=self.save_profile).grid(row=0, column=2, padx=8)

        gpu = ttk.LabelFrame(self, text="GPU NVIDIA - limite di potenza (W)")
        gpu.pack(fill="x", **pad)
        self.gpu_w = tk.DoubleVar(value=self.gpu["default"] if self.gpu and self.gpu["default"] else 100)
        lo = self.gpu["min"] if self.gpu and self.gpu["min"] else 50
        hi = self.gpu["max"] if self.gpu and self.gpu["max"] else 300
        self.gpu_scale = ttk.Scale(gpu, from_=lo, to=hi, variable=self.gpu_w, length=360)
        self.gpu_scale.grid(row=0, column=0, padx=8, pady=6)
        self.gpu_txt = ttk.Label(gpu, text="")
        self.gpu_txt.grid(row=0, column=1)
        self.gpu_w.trace_add("write", lambda *_: self.gpu_txt.config(text=f"{self.gpu_w.get():.0f} W"))
        self.gpu_w.set(self.gpu_w.get())
        ttk.Button(gpu, text="Applica", command=self.apply_gpu).grid(row=0, column=2, padx=8)
        if not self.gpu:
            self.gpu_scale.state(["disabled"])
            ttk.Label(gpu, text="nvidia-smi non trovato: GPU non supportata.").grid(row=1, column=0, columnspan=3)

        cpu = ttk.LabelFrame(self, text="CPU - piano di alimentazione")
        cpu.pack(fill="x", **pad)
        ttk.Label(cpu, text="Stato massimo (%)").grid(row=0, column=0, padx=8)
        self.cpu_max = tk.IntVar(value=100)
        ttk.Scale(cpu, from_=CPU_MAX_MIN, to=CPU_MAX_MAX, variable=self.cpu_max, length=260).grid(row=0, column=1)
        self.cpu_txt = ttk.Label(cpu, text="100 %")
        self.cpu_txt.grid(row=0, column=2)
        self.cpu_max.trace_add("write", lambda *_: self.cpu_txt.config(text=f"{int(float(self.cpu_max.get()))} %"))
        ttk.Label(cpu, text="Boost").grid(row=1, column=0, padx=8)
        self.boost = tk.StringVar(value="Attivo")
        ttk.Combobox(cpu, textvariable=self.boost, state="readonly", values=list(BOOST_MODES), width=14).grid(row=1, column=1, sticky="w")
        ttk.Button(cpu, text="Applica", command=self.apply_cpu).grid(row=1, column=2, padx=8, pady=6)

        ry = ttk.LabelFrame(self, text="AMD Ryzen (richiede ryzenadj.exe) - potenza in W, temperatura in C")
        ry.pack(fill="x", **pad)
        self.ry = {}
        for i, (k, d) in enumerate([("STAPM", 25), ("Fast", 30), ("Slow", 28), ("Temp", 90)]):
            ttk.Label(ry, text=k).grid(row=0, column=i * 2, padx=(8, 2))
            v = tk.IntVar(value=d)
            ttk.Spinbox(ry, from_=10, to=95, textvariable=v, width=5).grid(row=0, column=i * 2 + 1)
            self.ry[k] = v
        ttk.Button(ry, text="Applica", command=self.apply_ryzen).grid(row=0, column=8, padx=8, pady=6)

        sf = ttk.LabelFrame(self, text="Sicurezza")
        sf.pack(fill="x", **pad)
        ttk.Checkbutton(sf, text="Watchdog termico GPU: ripristina i valori di fabbrica sopra", variable=self.watchdog_on).grid(row=0, column=0, padx=8)
        ttk.Spinbox(sf, from_=70, to=95, textvariable=self.watchdog_temp, width=5).grid(row=0, column=1)
        ttk.Label(sf, text="C").grid(row=0, column=2)
        ttk.Button(sf, text="RIPRISTINA TUTTO", command=self.reset_all).grid(row=0, column=3, padx=16, pady=6)

        self.logbox = tk.Text(self, height=9, state="disabled")
        self.logbox.pack(fill="both", expand=True, **pad)

    def log(self, msg):
        self.logbox.config(state="normal")
        self.logbox.insert("end", time.strftime("[%H:%M:%S] ") + msg + "\n")
        self.logbox.see("end")
        self.logbox.config(state="disabled")

    # ---- azioni
    def apply_gpu(self):
        if not self.gpu:
            return
        ok, out = set_gpu_power(self.gpu_w.get(), self.gpu)
        self.tripped = False
        self.log(("GPU: limite impostato a %d W." % self.gpu_w.get()) if ok else f"GPU errore: {out}")

    def apply_cpu(self):
        ok, out = self.cpu.apply(self.cpu_max.get(), BOOST_MODES[self.boost.get()])
        self.log(f"CPU: stato max {int(self.cpu_max.get())}%, boost {self.boost.get()}." if ok else f"CPU errore: {out}")

    def apply_ryzen(self):
        ok, out = apply_ryzenadj(self.ry["STAPM"].get(), self.ry["Fast"].get(), self.ry["Slow"].get(), self.ry["Temp"].get())
        self.log("Ryzen: limiti applicati." if ok else f"Ryzen errore: {out}")

    def apply_profile(self):
        p = self.profiles.get(self.prof_var.get())
        if not p:
            return
        if self.gpu and self.gpu["default"]:
            self.gpu_w.set(self.gpu["default"] * p["gpu_pct"] / 100)
            self.apply_gpu()
        self.cpu_max.set(p["cpu_max"])
        self.boost.set({v: k for k, v in BOOST_MODES.items()}.get(p["boost"], "Attivo"))
        self.apply_cpu()
        self.log(f"Profilo '{self.prof_var.get()}' applicato.")

    def save_profile(self):
        name = self.prof_var.get().strip()
        if not name or not self.gpu or not self.gpu["default"]:
            messagebox.showinfo("Profilo", "Seleziona o scrivi un nome profilo (serve una GPU NVIDIA).")
            return
        self.profiles[name] = {"gpu_pct": round(self.gpu_w.get() / self.gpu["default"] * 100),
                               "cpu_max": int(self.cpu_max.get()),
                               "boost": BOOST_MODES[self.boost.get()]}
        save_profiles(self.profiles)
        self.prof_box.config(values=list(self.profiles))
        self.log(f"Profilo '{name}' salvato.")

    def reset_all(self, silent=False):
        if self.gpu and self.gpu["default"]:
            set_gpu_power(self.gpu["default"], self.gpu)
            self.gpu_w.set(self.gpu["default"])
        self.cpu.reset()
        if not silent:
            self.log("Tutto ripristinato ai valori originali (RyzenAdj: riavvia il PC per annullare).")

    # ---- monitoraggio
    def _poll(self):
        psutil.cpu_percent()
        while self.running:
            s = {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent}
            f = psutil.cpu_freq()
            s["freq"] = f.current if f else None
            self.gpu_now = gpu_info()
            s["gpu"] = self.gpu_now
            self.stats = s
            g = self.gpu_now
            if (self.watchdog_on.get() and g and g["temp"] is not None and not self.tripped
                    and g["temp"] >= self.watchdog_temp.get()):
                self.tripped = True
                set_gpu_power(g["default"], g)
                self.after(0, lambda t=g["temp"]: self.log(f"WATCHDOG: GPU a {t:.0f} C, ripristinato limite di fabbrica."))
            time.sleep(2)

    def _refresh(self):
        s = self.stats
        if s:
            freq = f" - {s['freq']:.0f} MHz" if s.get("freq") else ""
            self.lbl["CPU"].config(text=f"{s['cpu']:.0f}%{freq}")
            self.lbl["RAM"].config(text=f"{s['ram']:.0f}%")
            g = s.get("gpu")
            if g:
                self.lbl["GPU"].config(text=f"{g['name']} - {g['temp']:.0f} C - {g['util']:.0f}% - {g['core']:.0f}/{g['mem']:.0f} MHz")
                self.lbl["Potenza GPU"].config(text=f"{g['draw']:.0f} W (limite {g['limit']:.0f} W)")
            else:
                self.lbl["GPU"].config(text="non disponibile")
                self.lbl["Potenza GPU"].config(text="-")
        self.after(1000, self._refresh)

    def _close(self):
        self.running = False
        self.reset_all(silent=True)
        self.destroy()


if __name__ == "__main__":
    if IS_WIN and not is_admin():
        # richiede i permessi di amministratore e rilancia il programma
        try:
            params = " ".join(f'"{a}"' for a in sys.argv[1:]) if getattr(sys, "frozen", False) else \
                     " ".join([f'"{os.path.abspath(__file__)}"'] + [f'"{a}"' for a in sys.argv[1:]])
            ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
            sys.exit(0)
        except Exception:  # noqa: BLE001
            pass
    App().mainloop()
