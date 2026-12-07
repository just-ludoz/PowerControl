"""
PowerControl - pannello di controllo per prestazioni e consumi (Windows).

NON e' un overclock a livello di voltaggi/moltiplicatori: usa strumenti
ufficiali (nvidia-smi, powercfg, RyzenAdj opzionale) con limiti di sicurezza.
Licenza: MIT
"""
CODICE: 
"""
PowerControl 2.0 - Monitor hardware per Windows / Hardware monitor for Windows.

SOLO MONITORAGGIO: nessun overclock, nessuna modifica a clock, voltaggi,
limiti di potenza o piani di alimentazione. L'app legge soltanto.
MONITORING ONLY: no overclocking, nothing is ever written to the hardware.

Funzioni / Features
  - CPU: carico totale e per core, frequenza, temperatura*, potenza*
  - GPU NVIDIA (nvidia-smi) e AMD / Intel (contatori Windows + sensori*)
  - RAM, file di paging, processi piu' pesanti
  - Dischi, rete, batteria
  - FPS in gioco (richiede PresentMon, opzionale), 1% low, frame time
  - Overlay sempre in primo piano, registrazione CSV, avvisi temperatura
  - Italiano / English

  * La temperatura CPU e i sensori AMD/Intel GPU richiedono che
    LibreHardwareMonitor sia in esecuzione (come amministratore).

Dipendenze / Requirements:  pip install psutil
Licenza / License: MIT
"""
import collections
import csv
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
import traceback
import tkinter as tk
from tkinter import messagebox

import psutil

APP_NAME = "PowerControl"
APP_VERSION = "2.0"
BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE, "settings.json")
LOG_DIR = os.path.join(BASE, "logs")
IS_WIN = platform.system() == "Windows"
NO_WINDOW = 0x08000000 if IS_WIN else 0

CPU_TEMP_WARN = 90   # gradi C: solo avviso visivo
GPU_TEMP_WARN = 85

LUID_RE = re.compile(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)")
ENG_RE = re.compile(r"engtype_([A-Za-z0-9]+)")

# ------------------------------------------------------------------ tema
C = dict(bg="#070b14", panel="#0e1524", panel2="#0a101d", line="#1d2a45",
         text="#e6f1ff", dim="#7d8fb3", cyan="#00e5ff", violet="#a855f7",
         green="#39ff88", amber="#ffb020", red="#ff3b5c", pink="#ff2e97")
F_TITLE = ("Segoe UI Semibold", 11)
F_SMALL = ("Segoe UI", 9)
F_MONO = ("Consolas", 10)
F_BTN = ("Segoe UI Semibold", 9)
F_BIG = ("Segoe UI Semibold", 20)

# ------------------------------------------------------------------ lingue
TR = {
    "it": {
        "app_sub": "MONITOR HARDWARE  //  SOLO MONITORAGGIO",
        "nav_dash": "Panoramica", "nav_cpu": "CPU", "nav_gpu": "GPU", "nav_ram": "Memoria",
        "nav_io": "Dischi e rete", "nav_fps": "Gioco / FPS",
        "overlay": "Overlay", "rec": "REC", "admin": "Avvia come admin", "admin_ok": "ADMIN",
        "cpu_load": "Carico CPU", "gpu_load": "Carico GPU", "ram_usage": "RAM", "vram": "VRAM",
        "temps": "Temperature", "loads": "Carichi", "details": "Dettagli",
        "name": "Nome", "cores": "Core / Thread", "freq": "Frequenza", "load": "Carico",
        "temp": "Temperatura", "power": "Potenza", "uptime": "Uptime", "processes": "Processi",
        "per_core": "Utilizzo per core", "top_cpu": "Processi piu' pesanti (CPU)",
        "top_mem": "Processi piu' pesanti (RAM)", "driver": "Driver",
        "clock_core": "Clock core", "clock_mem": "Clock memoria", "fan": "Ventola",
        "vram_used": "VRAM usata", "no_gpu": "Nessuna GPU rilevata",
        "gpu_hint": "Per temperatura, clock e potenza delle GPU AMD/Intel e per la temperatura CPU "
                    "avvia LibreHardwareMonitor come amministratore: PowerControl lo leggera' da solo.",
        "ram_used": "In uso", "ram_free": "Disponibile", "ram_total": "Totale", "swap": "File di paging",
        "disks": "Dischi", "disk_rw": "Lettura / Scrittura disco", "net": "Rete (download / upload)",
        "battery": "Batteria", "charging": "in carica", "on_batt": "a batteria",
        "read": "Lettura", "write": "Scrittura", "down": "Download", "up": "Upload",
        "fps_title": "FPS in gioco", "fps_start": "Avvia cattura FPS", "fps_stop": "Ferma cattura FPS",
        "fps_avg": "FPS medio (5 s)", "fps_low": "1% low (30 s)", "frametime": "Frame time",
        "game": "Applicazione", "fg": "Finestra attiva", "fps_graph": "Cronologia FPS",
        "ft_graph": "Frame time (ms)",
        "fps_missing": "PresentMon non trovato. Scarica PresentMon (gratuito, Intel) da "
                       "github.com/GameTechDev/PresentMon e copia l'exe nella cartella di PowerControl, "
                       "poi premi Avvia. Servono i permessi di amministratore.",
        "fps_wait": "In attesa di un'app 3D in esecuzione... (servono i permessi di amministratore)",
        "fps_error": "Errore PresentMon: ",
        "alert_cpu": "ATTENZIONE: temperatura CPU alta", "alert_gpu": "ATTENZIONE: temperatura GPU alta",
        "rec_saved": "Registrazione salvata in:\n", "none": "n/d",
    },
    "en": {
        "app_sub": "HARDWARE MONITOR  //  MONITORING ONLY",
        "nav_dash": "Overview", "nav_cpu": "CPU", "nav_gpu": "GPU", "nav_ram": "Memory",
        "nav_io": "Storage & Network", "nav_fps": "Game / FPS",
        "overlay": "Overlay", "rec": "REC", "admin": "Run as admin", "admin_ok": "ADMIN",
        "cpu_load": "CPU load", "gpu_load": "GPU load", "ram_usage": "RAM", "vram": "VRAM",
        "temps": "Temperatures", "loads": "Loads", "details": "Details",
        "name": "Name", "cores": "Cores / Threads", "freq": "Frequency", "load": "Load",
        "temp": "Temperature", "power": "Power", "uptime": "Uptime", "processes": "Processes",
        "per_core": "Per-core usage", "top_cpu": "Top processes (CPU)",
        "top_mem": "Top processes (RAM)", "driver": "Driver",
        "clock_core": "Core clock", "clock_mem": "Memory clock", "fan": "Fan",
        "vram_used": "VRAM used", "no_gpu": "No GPU detected",
        "gpu_hint": "For AMD/Intel GPU temperature, clocks and power, and for CPU temperature, "
                    "run LibreHardwareMonitor as administrator: PowerControl will read it automatically.",
        "ram_used": "Used", "ram_free": "Available", "ram_total": "Total", "swap": "Page file",
        "disks": "Drives", "disk_rw": "Disk read / write", "net": "Network (download / upload)",
        "battery": "Battery", "charging": "charging", "on_batt": "on battery",
        "read": "Read", "write": "Write", "down": "Download", "up": "Upload",
        "fps_title": "In-game FPS", "fps_start": "Start FPS capture", "fps_stop": "Stop FPS capture",
        "fps_avg": "Average FPS (5 s)", "fps_low": "1% low (30 s)", "frametime": "Frame time",
        "game": "Application", "fg": "Active window", "fps_graph": "FPS history",
        "ft_graph": "Frame time (ms)",
        "fps_missing": "PresentMon not found. Download PresentMon (free, by Intel) from "
                       "github.com/GameTechDev/PresentMon and copy the exe into the PowerControl "
                       "folder, then press Start. Administrator rights are required.",
        "fps_wait": "Waiting for a running 3D app... (administrator rights are required)",
        "fps_error": "PresentMon error: ",
        "alert_cpu": "WARNING: high CPU temperature", "alert_gpu": "WARNING: high GPU temperature",
        "rec_saved": "Recording saved to:\n", "none": "n/a",
    },
}
LANG = "it"
REG = []  # (widget, key): widget di testo da ritradurre al cambio lingua


def t(key):
    return TR[LANG].get(key) or TR["en"].get(key, key)


def lbl(parent, key, **kw):
    kw.setdefault("bg", C["panel"])
    kw.setdefault("fg", C["text"])
    kw.setdefault("font", F_SMALL)
    w = tk.Label(parent, text=t(key), **kw)
    REG.append((w, key))
    return w


def retranslate():
    for w, key in REG:
        try:
            w.config(text=t(key))
        except tk.TclError:
            pass


# ------------------------------------------------------------------ utilita'
def sh(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           creationflags=NO_WINDOW, errors="replace")
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def ps(command, timeout=15):
    return sh(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-Command", command], timeout)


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


def fv(v, f="{:.0f}", suf=""):
    return t("none") if v is None else f.format(v) + suf


def fbytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def fdur(s):
    d, r = divmod(int(s), 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    return (f"{d}d " if d else "") + f"{h:02d}:{m:02d}:{s:02d}"


def lvl(v, warn=60, crit=85):
    if v is None:
        return C["dim"]
    return C["cyan"] if v < warn else C["amber"] if v < crit else C["red"]


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def save_settings(s):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except OSError:
        pass


def default_lang():
    try:
        return "it" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0xFF) == 0x10 else "en"
    except Exception:  # noqa: BLE001
        return "it"


def dark_titlebar(win):
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        v = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:  # noqa: BLE001
        pass


def foreground_process():
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return psutil.Process(pid.value).name()
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ lettura hardware (sola lettura)
def cpu_name():
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or "CPU"


def gpu_names():
    rc, out = ps("Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }")
    return [x.strip() for x in out.splitlines() if x.strip()] if rc == 0 else []


def vram_registry():
    """VRAM dedicata per scheda (il valore WMI e' limitato a 4 GB, il registro no)."""
    out = {}
    if not IS_WIN:
        return out
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11cd-be10-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    with winreg.OpenKey(k, winreg.EnumKey(k, i)) as s:
                        desc = winreg.QueryValueEx(s, "DriverDesc")[0]
                        mem = winreg.QueryValueEx(s, "HardwareInformation.qwMemorySize")[0]
                        if isinstance(mem, (bytes, bytearray)):
                            mem = int.from_bytes(mem, "little")
                        out[desc] = int(mem)
                except OSError:
                    continue
    except OSError:
        pass
    return out


def vendor_of(name):
    n = name.lower()
    if any(x in n for x in ("nvidia", "geforce", "quadro")):
        return "nvidia"
    if any(x in n for x in ("amd", "radeon", "ati ")):
        return "amd"
    if "intel" in n:
        return "intel"
    return "other"


NV_Q = ("name,temperature.gpu,utilization.gpu,clocks.gr,clocks.mem,power.draw,power.limit,"
        "memory.used,memory.total,fan.speed,driver_version")


def nvidia_smi_path():
    p = shutil.which("nvidia-smi")
    if p:
        return p
    alt = r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"
    return alt if os.path.isfile(alt) else None


def nvidia_info():
    exe = nvidia_smi_path()
    if not exe:
        return None
    rc, out = sh([exe, f"--query-gpu={NV_Q}", "--format=csv,noheader,nounits"])
    if rc != 0 or not out:
        return None
    v = [x.strip() for x in out.splitlines()[0].split(",")]
    if len(v) < 11:
        return None
    return {"name": v[0], "vendor": "nvidia", "temp": num(v[1]), "util": num(v[2]),
            "core": num(v[3]), "mem": num(v[4]), "power": num(v[5]), "limit": num(v[6]),
            "vram_used": num(v[7]), "vram_total": num(v[8]), "fan": num(v[9]),
            "fan_rpm": None, "driver": v[10]}


def read_gpu_counters():
    """Utilizzo e VRAM per adattatore via contatori prestazioni di Windows
    (classi WMI con nomi inglesi: funzionano con qualsiasi lingua e GPU)."""
    cmd = ("$e = Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine "
           "| Select-Object Name,UtilizationPercentage; "
           "$m = Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory "
           "| Select-Object Name,DedicatedUsage; "
           "[pscustomobject]@{e=@($e);m=@($m)} | ConvertTo-Json -Compress -Depth 4")
    rc, out = ps(cmd, timeout=20)
    if rc != 0 or not out.startswith("{"):
        return None
    try:
        j = json.loads(out)
    except ValueError:
        return None
    eng = {}
    for e in j.get("e") or []:
        name = e.get("Name") or ""
        a, b = LUID_RE.search(name), ENG_RE.search(name)
        if a and b:
            slot = eng.setdefault(a.group(1), {})
            slot[b.group(1).lower()] = slot.get(b.group(1).lower(), 0.0) + (num(e.get("UtilizationPercentage")) or 0.0)
    ad = {k: {"util": min(100.0, max(v.values())), "vram": 0.0} for k, v in eng.items()}
    for m in j.get("m") or []:
        a = LUID_RE.search(m.get("Name") or "")
        if a:
            ad.setdefault(a.group(1), {"util": 0.0, "vram": 0.0})["vram"] = num(m.get("DedicatedUsage")) or 0.0
    return ad


def pick_luid(adapters, nv_used_mb, used):
    items = [(k, v) for k, v in adapters.items() if k not in used]
    if nv_used_mb is not None and len(adapters) > 1 and items:
        # scarta l'adattatore che corrisponde alla GPU NVIDIA (VRAM usata simile)
        items.sort(key=lambda kv: abs(kv[1]["vram"] / 1048576 - nv_used_mb))
        items = items[1:]
    if not items:
        return None
    return max(items, key=lambda kv: (kv[1]["vram"], kv[1]["util"]))[0]


def parse_sensors(items):
    r, cpu_t = {}, []
    for s in items:
        ident = (s.get("Identifier") or "").lower()
        typ = (s.get("SensorType") or "").lower()
        name = s.get("Name") or ""
        ln = name.lower()
        val = num(s.get("Value"))
        if val is None:
            continue
        if ident.startswith(("/intelcpu", "/amdcpu")):
            if typ == "temperature":
                cpu_t.append((ln, val))
            elif typ == "power" and "package" in ln:
                r["cpu_power"] = val
            continue
        vend = ("amd" if ("gpu-amd" in ident or "atigpu" in ident) else
                "nvidia" if ("gpu-nvidia" in ident or "nvidiagpu" in ident) else
                "intel" if "gpu-intel" in ident else None)
        if not vend:
            continue
        g = r.setdefault("gpu_" + vend, {})
        if typ == "temperature" and ("core" in ln or "temp" not in g):
            g["temp"] = val
        elif typ == "load" and "core" in ln:
            g["load"] = val
        elif typ == "clock" and "core" in ln:
            g["core"] = val
        elif typ == "clock" and "memory" in ln:
            g["mem"] = val
        elif typ == "power" and ("package" in ln or "total" in ln or "power" not in g):
            g["power"] = val
        elif typ == "fan":
            g["fan_rpm"] = val
        elif typ == "smalldata" and "memory used" in ln:
            g["vram_used"] = val
        elif typ == "data" and "memory used" in ln:
            g["vram_used"] = val * 1024
    if cpu_t:
        pref = [v for n, v in cpu_t if any(k in n for k in ("package", "tdie", "tctl", "cpu"))]
        r["cpu_temp"] = max(pref) if pref else max(v for _, v in cpu_t)
    return r


def read_lhm():
    for ns in ("root/LibreHardwareMonitor", "root/OpenHardwareMonitor"):
        rc, out = ps(f"Get-CimInstance -Namespace {ns} -ClassName Sensor -ErrorAction Stop "
                     "| Select-Object Name,SensorType,Value,Identifier | ConvertTo-Json -Compress")
        if rc == 0 and out[:1] in "[{":
            try:
                data = json.loads(out)
            except ValueError:
                continue
            if isinstance(data, dict):
                data = [data]
            parsed = parse_sensors(data)
            if parsed:
                return parsed
    return {}


def read_acpi_temp():
    rc, out = ps("Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature "
                 "-ErrorAction Stop | ForEach-Object { [math]::Round(($_.CurrentTemperature/10)-273.15,1) }")
    if rc != 0:
        return None
    vals = [num(x) for x in out.splitlines()]
    vals = [v for v in vals if v is not None and 0 < v < 120]
    return max(vals) if vals else None


# ------------------------------------------------------------------ FPS (PresentMon, opzionale)
class FpsMonitor:
    IGNORE = {"dwm.exe", "explorer.exe", "searchhost.exe", "startmenuexperiencehost.exe",
              "shellexperiencehost.exe", "applicationframehost.exe", "textinputhost.exe",
              "taskmgr.exe", "presentmon.exe", "powercontrol.exe", "python.exe", "pythonw.exe"}

    def __init__(self):
        self.proc = None
        self.frames = collections.deque()
        self.lock = threading.Lock()
        self.active = False
        self.error = ""

    @staticmethod
    def find_exe():
        try:
            for f in os.listdir(BASE):
                if f.lower().startswith("presentmon") and f.lower().endswith(".exe"):
                    return os.path.join(BASE, f)
        except OSError:
            pass
        return shutil.which("PresentMon")

    def available(self):
        return IS_WIN and self.find_exe() is not None

    def start(self):
        exe = self.find_exe()
        if not IS_WIN or not exe:
            self.error = "missing"
            return False
        if self.active:
            return True
        self.active, self.error = True, ""
        threading.Thread(target=self._worker, args=(exe,), daemon=True).start()
        return True

    def stop(self):
        self.active = False
        p, self.proc = self.proc, None
        if p:
            try:
                p.terminate()
            except Exception:  # noqa: BLE001
                pass
        with self.lock:
            self.frames.clear()

    def _worker(self, exe):
        variants = (["--output_stdout", "--stop_existing_session"],
                    ["-output_stdout", "-stop_existing_session"],
                    ["--output_stdout"])
        for args in variants:
            if not self.active:
                return
            if self._run(exe, args):
                if self.active:  # PresentMon e' terminato da solo
                    self.error = self.error or "PresentMon stopped"
                    self.active = False
                return
        if self.active:
            self.error = self.error or "start failed"
            self.active = False

    def _run(self, exe, args):
        try:
            p = subprocess.Popen([exe, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, bufsize=1, errors="replace", creationflags=NO_WINDOW)
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False
        self.proc = p
        cols, tail = None, []
        for line in p.stdout:
            if not self.active:
                break
            line = line.strip()
            if not line:
                continue
            if cols is None:
                try:
                    low = [c.strip().lower() for c in next(csv.reader([line]))]
                except Exception:  # noqa: BLE001
                    low = []
                if ("msbetweenpresents" in low or "frametime" in low) and ("processname" in low or "application" in low):
                    pi = low.index("application") if "application" in low else low.index("processname")
                    fi = low.index("msbetweenpresents") if "msbetweenpresents" in low else low.index("frametime")
                    cols = (pi, fi)
                else:
                    tail = (tail + [line])[-3:]
                continue
            try:
                row = next(csv.reader([line]))
                ms, name = num(row[cols[1]]), row[cols[0]]
            except Exception:  # noqa: BLE001
                continue
            if ms and ms > 0:
                now = time.time()
                with self.lock:
                    self.frames.append((now, name, ms))
                    while self.frames and self.frames[0][0] < now - 30:
                        self.frames.popleft()
        try:
            p.terminate()
        except Exception:  # noqa: BLE001
            pass
        if cols is None:
            self.error = " | ".join(tail)
            return False
        return True

    def stats(self, fg):
        out = {"active": self.active, "error": self.error, "proc": None,
               "fps": None, "avg": None, "low": None, "ft": None}
        if not self.active:
            return out
        now = time.time()
        with self.lock:
            fr = list(self.frames)
        cnt = collections.Counter(n for ts, n, ms in fr if now - ts <= 1.0 and n.lower() not in self.IGNORE)
        if not cnt:
            return out
        fgl = (fg or "").lower()
        proc = next((n for n in cnt if n.lower() == fgl), None) or cnt.most_common(1)[0][0]
        mine = [(ts, ms) for ts, n, ms in fr if n == proc]
        last = [ms for ts, ms in mine if now - ts <= 1.0]
        recent = [ms for ts, ms in mine if now - ts <= 5.0]
        allv = sorted(ms for ts, ms in mine)
        out["proc"] = proc
        out["fps"] = float(len(last))
        if recent:
            out["avg"] = 1000.0 / (sum(recent) / len(recent))
        if allv:
            out["low"] = 1000.0 / allv[min(len(allv) - 1, int(len(allv) * 0.99))]
        if last:
            out["ft"] = sum(last) / len(last)
        return out


# ------------------------------------------------------------------ raccolta dati (thread)
class Monitor(threading.Thread):
    HIST = 120

    def __init__(self):
        super().__init__(daemon=True)
        self.running = True
        self.hist = collections.defaultdict(lambda: collections.deque(maxlen=self.HIST))
        self.snapshot = ({}, {})
        self.sensors, self.adapters = {}, {}
        self.names, self.vram_reg, self.cpu_name = [], {}, "CPU"
        self.procs = {"cpu": [], "mem": []}
        self.disks = []
        self.fps = FpsMonitor()
        self._last_io = None
        self.rec_lock = threading.Lock()
        self.rec_f = self.rec_w = None
        self.rec_path = ""

    # ---- registrazione CSV
    @property
    def recording(self):
        return self.rec_w is not None

    def start_rec(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.rec_path = os.path.join(LOG_DIR, time.strftime("PowerControl_%Y%m%d_%H%M%S.csv"))
        with self.rec_lock:
            self.rec_f = open(self.rec_path, "w", newline="", encoding="utf-8")
            self.rec_w = csv.writer(self.rec_f)
            self.rec_w.writerow(["time", "cpu_pct", "cpu_temp_c", "cpu_freq_mhz", "ram_pct", "ram_used_gb",
                                 "gpu_name", "gpu_util_pct", "gpu_temp_c", "gpu_power_w", "vram_used_mb", "fps"])

    def stop_rec(self):
        with self.rec_lock:
            if self.rec_f:
                self.rec_f.close()
            self.rec_f = self.rec_w = None
        return self.rec_path

    def _record(self, d):
        with self.rec_lock:
            if not self.rec_w:
                return
            g = d["gpus"][0] if d["gpus"] else {}
            c, r = d["cpu"], d["ram"]
            self.rec_w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), round(c["pct"], 1), c["temp"], c["freq"],
                                 r["pct"], round(r["used"] / 2 ** 30, 2), g.get("name"), g.get("util"),
                                 g.get("temp"), g.get("power"), g.get("vram_used"), d["fps"].get("fps")])
            self.rec_f.flush()

    # ---- thread secondari (lenti)
    def _sensor_loop(self):
        while self.running:
            s = read_lhm()
            if s:
                s["source"] = "lhm"
            else:
                tmp = read_acpi_temp()
                s = {"cpu_temp": tmp, "source": "acpi" if tmp else None}
            self.sensors = s
            time.sleep(3 if s.get("source") == "lhm" else 10)

    def _gpu_counter_loop(self):
        while self.running:
            a = read_gpu_counters()
            if a is not None:
                self.adapters = a
            time.sleep(1.5)

    # ---- GPU
    def _generic_gpu(self, name, vendor, luid):
        a = self.adapters.get(luid) if luid else None
        s = self.sensors.get("gpu_" + vendor, {}) if vendor in ("amd", "intel", "nvidia") else {}
        vt = self.vram_reg.get(name)
        return {"name": name, "vendor": vendor, "temp": s.get("temp"),
                "util": a["util"] if a else s.get("load"), "core": s.get("core"), "mem": s.get("mem"),
                "power": s.get("power"), "limit": None,
                "vram_used": (a["vram"] / 1048576) if a else s.get("vram_used"),
                "vram_total": vt / 1048576 if vt else None, "fan": None,
                "fan_rpm": s.get("fan_rpm"), "driver": None}

    def _build_gpus(self):
        nv = nvidia_info()
        names = [n for n in self.names if not re.search(r"basic display|remote|virtual|indirect|parsec", n, re.I)]
        gpus = [nv] if nv else []
        others = [(n, vendor_of(n)) for n in names if nv is None or vendor_of(n) != "nvidia"]
        others.sort(key=lambda x: -self.vram_reg.get(x[0], 0))
        used = set()
        for n, v in others:
            luid = pick_luid(self.adapters, nv["vram_used"] if nv else None, used)
            if luid:
                used.add(luid)
            gpus.append(self._generic_gpu(n, v, luid))
        return gpus[:2]

    # ---- ciclo principale
    def run(self):
        self.cpu_name = cpu_name()
        self.names = gpu_names()
        self.vram_reg = vram_registry()
        threading.Thread(target=self._sensor_loop, daemon=True).start()
        threading.Thread(target=self._gpu_counter_loop, daemon=True).start()
        psutil.cpu_percent(percpu=True)
        n = 0
        while self.running:
            t0 = time.time()
            try:
                self._collect(n)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            n += 1
            time.sleep(max(0.1, 1.0 - (time.time() - t0)))

    def _collect(self, n):
        now = time.time()
        d = {"t": now}
        cores = psutil.cpu_percent(percpu=True)
        pct = sum(cores) / len(cores) if cores else 0.0
        f = psutil.cpu_freq()
        d["cpu"] = {"name": self.cpu_name, "pct": pct, "cores": cores,
                    "freq": f.current if f else None, "fmax": f.max if f else None,
                    "phys": psutil.cpu_count(logical=False), "log": psutil.cpu_count(),
                    "temp": self.sensors.get("cpu_temp"), "power": self.sensors.get("cpu_power"),
                    "uptime": now - psutil.boot_time(), "procs": len(psutil.pids())}
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        d["ram"] = {"pct": vm.percent, "used": vm.total - vm.available, "total": vm.total,
                    "avail": vm.available, "swap_pct": sw.percent, "swap_used": sw.used, "swap_total": sw.total}

        # I/O disco e rete (velocita' = differenza tra due letture)
        dio, nio = psutil.disk_io_counters(), psutil.net_io_counters()
        io = {"r": 0.0, "w": 0.0, "dn": 0.0, "up": 0.0, "sent": nio.bytes_sent, "recv": nio.bytes_recv}
        if self._last_io and dio:
            lt, ld, ln = self._last_io
            dt = max(now - lt, 0.001)
            io.update(r=(dio.read_bytes - ld.read_bytes) / dt, w=(dio.write_bytes - ld.write_bytes) / dt,
                      dn=(nio.bytes_recv - ln.bytes_recv) / dt, up=(nio.bytes_sent - ln.bytes_sent) / dt)
        self._last_io = (now, dio, nio)
        d["io"] = io

        if n % 5 == 0:
            ds = []
            for p in psutil.disk_partitions(all=False):
                if "cdrom" in p.opts or not p.fstype:
                    continue
                try:
                    u = psutil.disk_usage(p.mountpoint)
                except OSError:
                    continue
                ds.append({"mp": p.mountpoint, "used": u.used, "total": u.total, "pct": u.percent})
            self.disks = ds
        d["disks"] = self.disks

        if n % 3 == 0:
            ac, am = collections.defaultdict(float), collections.defaultdict(float)
            for p in psutil.process_iter(["name", "memory_info", "cpu_percent"]):
                i = p.info
                nm = i.get("name") or "?"
                if nm == "System Idle Process":
                    continue
                ac[nm] += i.get("cpu_percent") or 0.0
                mi = i.get("memory_info")
                am[nm] += mi.rss if mi else 0
            ncpu = psutil.cpu_count() or 1
            self.procs = {"cpu": sorted(((k, v / ncpu) for k, v in ac.items()), key=lambda x: -x[1])[:6],
                          "mem": sorted(am.items(), key=lambda x: -x[1])[:6]}
        d["procs"] = self.procs

        try:
            b = psutil.sensors_battery()
        except Exception:  # noqa: BLE001
            b = None
        d["batt"] = {"pct": b.percent, "plugged": b.power_plugged} if b else None

        d["gpus"] = self._build_gpus()
        d["fps"] = self.fps.stats(foreground_process())
        d["fg"] = foreground_process()
        d["source"] = self.sensors.get("source")

        # storico per i grafici
        h = self.hist
        h["cpu"].append(pct)
        h["ram"].append(vm.percent)
        h["cpu_temp"].append(d["cpu"]["temp"] or 0)
        h["freq"].append(d["cpu"]["freq"] or 0)
        for i in range(2):
            g = d["gpus"][i] if i < len(d["gpus"]) else {}
            vt, vu = g.get("vram_total"), g.get("vram_used")
            h[f"g{i}_util"].append(g.get("util") or 0)
            h[f"g{i}_temp"].append(g.get("temp") or 0)
            h[f"g{i}_vram"].append(100 * vu / vt if vt and vu is not None else 0)
        h["fps"].append(d["fps"]["fps"] or 0)
        h["ft"].append(d["fps"]["ft"] or 0)
        h["disk_r"].append(io["r"] / 1e6)
        h["disk_w"].append(io["w"] / 1e6)
        h["net_dn"].append(io["dn"] / 1e6)
        h["net_up"].append(io["up"] / 1e6)

        self._record(d)
        self.snapshot = (d, {k: list(v) for k, v in h.items()})


# ------------------------------------------------------------------ widget grafici
class Card(tk.Frame):
    def __init__(self, master, key=None, **kw):
        super().__init__(master, bg=C["panel"], highlightbackground=C["line"], highlightthickness=1, **kw)
        if key:
            lbl(self, key, fg=C["cyan"], font=F_TITLE).pack(anchor="w", padx=10, pady=(8, 2))


def kv(parent, key):
    row = tk.Frame(parent, bg=C["panel"])
    row.pack(fill="x", padx=10, pady=1)
    lbl(row, key, fg=C["dim"]).pack(side="left")
    v = tk.Label(row, text="--", bg=C["panel"], fg=C["text"], font=F_MONO, anchor="e")
    v.pack(side="right")
    return v


class Btn(tk.Label):
    def __init__(self, master, key=None, text=None, command=None, accent=None):
        super().__init__(master, text=t(key) if key else text, bg=C["panel"], fg=C["text"], font=F_BTN,
                         padx=12, pady=5, cursor="hand2", highlightthickness=1, highlightbackground=C["line"])
        if key:
            REG.append((self, key))
        self.cmd, self.accent, self.active = command, accent or C["cyan"], False
        self.bind("<Button-1>", lambda e: self.cmd() if self.cmd else None)
        self.bind("<Enter>", lambda e: self._paint(True))
        self.bind("<Leave>", lambda e: self._paint(False))

    def set_active(self, on):
        self.active = on
        self._paint(False)

    def _paint(self, hover):
        if self.active:
            self.config(bg=self.accent, fg=C["bg"], highlightbackground=self.accent)
        else:
            self.config(bg=C["line"] if hover else C["panel"], fg=C["text"],
                        highlightbackground=self.accent if hover else C["line"])


class Gauge(tk.Canvas):
    def __init__(self, master, key, size=160, unit="%", vmax=100):
        super().__init__(master, width=size, height=size, bg=C["panel"], highlightthickness=0)
        self.key, self.unit, self.vmax = key, unit, vmax
        p = 14
        box = (p, p, size - p, size - p)
        self.create_arc(*box, start=225, extent=-270, style="arc", outline=C["line"], width=10)
        self.arc = self.create_arc(*box, start=225, extent=-0.01, style="arc", outline=C["cyan"], width=10)
        self.val = self.create_text(size / 2, size / 2 - 4, text="--", fill=C["text"],
                                    font=("Segoe UI Semibold", max(12, int(size / 6.5))))
        self.sub = self.create_text(size / 2, size / 2 + size / 6, text="", fill=C["dim"], font=F_SMALL)
        self.lab = self.create_text(size / 2, size - 9, text="", fill=C["dim"], font=F_SMALL)

    def set(self, value, sub="", color=None):
        self.itemconfig(self.lab, text=t(self.key))
        self.itemconfig(self.sub, text=sub)
        if value is None:
            self.itemconfig(self.arc, extent=-0.01)
            self.itemconfig(self.val, text="--")
            return
        v = clamp(value, 0, self.vmax)
        self.itemconfig(self.arc, extent=-270 * v / self.vmax - 0.01,
                        outline=color or lvl(100 * v / self.vmax))
        self.itemconfig(self.val, text=f"{value:.0f}{self.unit}")


class Graph(tk.Canvas):
    N = 120

    def __init__(self, master, unit="%", vmax=100, height=130, dec=0):
        super().__init__(master, height=height, bg=C["panel2"], highlightthickness=0)
        self.unit, self.vmax, self.dec, self.series = unit, vmax, dec, []
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, series):
        self.series = series
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 20:
            return
        for i in range(1, 4):
            self.create_line(0, h * i / 4, w, h * i / 4, fill=C["line"], dash=(2, 4))
        vmax = self.vmax or (max([max(d) for _, d, _ in self.series if d] + [0]) * 1.25) or 1
        step, x_off = w / (self.N - 1), 8
        for name, data, col in self.series:
            if not data:
                continue
            n, pts = len(data), []
            for i, v in enumerate(data):
                pts += [w - (n - 1 - i) * step, h - 4 - (h - 26) * clamp(v or 0, 0, vmax) / vmax]
            if n > 1:
                self.create_polygon([pts[0], h] + pts + [pts[-2], h], fill=col, stipple="gray12", outline="")
                self.create_line(*pts, fill=col, width=2)
            self.create_text(x_off, 6, anchor="nw", fill=col, font=F_SMALL,
                             text=f"{name} {data[-1]:.{self.dec}f}{self.unit}")
            x_off += 115


class Bar(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, height=10, bg=C["panel"], highlightthickness=0)
        self.p = 0
        self.bind("<Configure>", lambda e: self.set(self.p))

    def set(self, p):
        self.p = p
        self.delete("all")
        w = self.winfo_width()
        self.create_rectangle(0, 2, w, 8, fill=C["line"], outline="")
        self.create_rectangle(0, 2, w * clamp(p, 0, 100) / 100, 8, fill=lvl(p, 70, 90), outline="")


class CoreBars(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, bg=C["panel"], highlightthickness=0)
        self.vals = []
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, vals):
        self.vals = list(vals)
        self.redraw()

    def redraw(self):
        self.delete("all")
        n, w, h = len(self.vals), self.winfo_width(), self.winfo_height()
        if not n or w < 50:
            return
        cols = 2 if n > 8 else 1
        rows = -(-n // cols)
        cw, rh = w / cols, min(26, h / rows)
        for i, v in enumerate(self.vals):
            c, r = divmod(i, rows)
            x0, y = c * cw + 8, r * rh + rh / 2 + 4
            self.create_text(x0, y, text=str(i), anchor="w", fill=C["dim"], font=F_SMALL)
            bx0, bx1 = x0 + 26, (c + 1) * cw - 52
            self.create_rectangle(bx0, y - 4, bx1, y + 4, fill=C["line"], outline="")
            self.create_rectangle(bx0, y - 4, bx0 + (bx1 - bx0) * v / 100, y + 4, fill=lvl(v), outline="")
            self.create_text(bx1 + 6, y, text=f"{v:.0f}%", anchor="w", fill=C["text"], font=F_SMALL)


class Chip(tk.Frame):
    def __init__(self, master, key):
        super().__init__(master, bg=C["panel"], highlightbackground=C["line"], highlightthickness=1)
        self.v = tk.Label(self, text="--", bg=C["panel"], fg=C["text"], font=F_BIG)
        self.v.pack(padx=14, pady=(6, 0))
        lbl(self, key, fg=C["dim"]).pack(pady=(0, 6))

    def set(self, text, color=None):
        self.v.config(text=text, fg=color or C["text"])


# ------------------------------------------------------------------ pagine
class DashboardPage(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        row = tk.Frame(self, bg=C["bg"])
        row.pack(fill="x")
        self.g = {}
        for k, key in (("cpu", "cpu_load"), ("gpu", "gpu_load"), ("ram", "ram_usage"), ("vram", "vram")):
            card = Card(row)
            card.pack(side="left", expand=True, fill="both", padx=4, pady=4)
            self.g[k] = Gauge(card, key, size=170)
            self.g[k].pack(padx=8, pady=8)
        chips = tk.Frame(self, bg=C["bg"])
        chips.pack(fill="x")
        self.chip = {}
        for k, key in (("ct", "nav_cpu"), ("gt", "nav_gpu"), ("gp", "power"), ("fps", "fps_title")):
            c = Chip(chips, key)
            c.pack(side="left", expand=True, fill="both", padx=4, pady=4)
            self.chip[k] = c
        gr = tk.Frame(self, bg=C["bg"])
        gr.pack(fill="both", expand=True)
        c1, c2 = Card(gr, "loads"), Card(gr, "temps")
        c1.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        c2.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.gl, self.gt = Graph(c1, height=150), Graph(c2, unit=" C", height=150)
        self.gl.pack(fill="both", expand=True, padx=8, pady=8)
        self.gt.pack(fill="both", expand=True, padx=8, pady=8)

    def update(self, d, h):
        cpu, ram = d["cpu"], d["ram"]
        g = d["gpus"][0] if d["gpus"] else {}
        self.g["cpu"].set(cpu["pct"], fv(cpu["freq"], "{:.0f}", " MHz"))
        self.g["gpu"].set(g.get("util"), g.get("name", t("no_gpu"))[:26])
        self.g["ram"].set(ram["pct"], f"{ram['used'] / 2 ** 30:.1f} / {ram['total'] / 2 ** 30:.1f} GB")
        vu, vt = g.get("vram_used"), g.get("vram_total")
        self.g["vram"].set(100 * vu / vt if vu is not None and vt else None,
                           f"{vu / 1024:.1f} / {vt / 1024:.1f} GB" if vu is not None and vt else "")
        self.chip["ct"].set(fv(cpu["temp"], "{:.0f}", " C"), lvl(cpu["temp"], 70, 85))
        self.chip["gt"].set(fv(g.get("temp"), "{:.0f}", " C"), lvl(g.get("temp"), 70, 85))
        self.chip["gp"].set(fv(g.get("power"), "{:.0f}", " W"))
        self.chip["fps"].set(fv(d["fps"].get("fps")), C["green"] if d["fps"].get("fps") else None)
        self.gl.set([("CPU", h.get("cpu", []), C["cyan"]), ("GPU", h.get("g0_util", []), C["violet"]),
                     ("RAM", h.get("ram", []), C["pink"])])
        self.gt.set([("CPU", h.get("cpu_temp", []), C["amber"]), ("GPU", h.get("g0_temp", []), C["red"])])


class CpuPage(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        left = tk.Frame(self, bg=C["bg"])
        left.pack(side="left", fill="both", expand=True)
        info = Card(left, "details")
        info.pack(fill="x", padx=4, pady=4)
        self.name = tk.Label(info, text="", bg=C["panel"], fg=C["text"], font=F_TITLE,
                             wraplength=480, justify="left")
        self.name.pack(anchor="w", padx=10, pady=(0, 4))
        self.v = {k: kv(info, k) for k in ("cores", "freq", "load", "temp", "power", "uptime", "processes")}
        tk.Frame(info, bg=C["panel"], height=6).pack()
        gc = Card(left, "cpu_load")
        gc.pack(fill="both", expand=True, padx=4, pady=4)
        self.gl, self.gt = Graph(gc, height=90), Graph(gc, unit=" C", height=90)
        self.gl.pack(fill="both", expand=True, padx=8, pady=(6, 3))
        self.gt.pack(fill="both", expand=True, padx=8, pady=(3, 8))
        tp = Card(left, "top_cpu")
        tp.pack(fill="x", padx=4, pady=4)
        self.top = tk.Label(tp, text="", bg=C["panel"], fg=C["text"], font=F_MONO, justify="left", anchor="w")
        self.top.pack(fill="x", padx=10, pady=(0, 8))
        right = Card(self, "per_core")
        right.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.cores = CoreBars(right)
        self.cores.pack(fill="both", expand=True, padx=4, pady=4)

    def update(self, d, h):
        c = d["cpu"]
        self.name.config(text=c["name"])
        self.v["cores"].config(text=f"{c['phys'] or '?'} / {c['log']}")
        self.v["freq"].config(text=fv(c["freq"], "{:.0f}", " MHz") +
                              (f"  (max {c['fmax']:.0f})" if c["fmax"] else ""))
        self.v["load"].config(text=f"{c['pct']:.0f} %", fg=lvl(c["pct"]))
        self.v["temp"].config(text=fv(c["temp"], "{:.0f}", " C"), fg=lvl(c["temp"], 70, 85))
        self.v["power"].config(text=fv(c["power"], "{:.0f}", " W"))
        self.v["uptime"].config(text=fdur(c["uptime"]))
        self.v["processes"].config(text=str(c["procs"]))
        self.gl.set([("CPU", h.get("cpu", []), C["cyan"])])
        self.gt.set([("CPU", h.get("cpu_temp", []), C["amber"])])
        self.cores.set(c["cores"])
        self.top.config(text="\n".join(f"{n[:26]:<26} {v:5.1f} %" for n, v in d["procs"]["cpu"]))


class GpuPanel(Card):
    def __init__(self, master, idx):
        super().__init__(master)
        self.idx = idx
        top = tk.Frame(self, bg=C["panel"])
        top.pack(fill="x")
        gg = tk.Frame(top, bg=C["panel"])
        gg.pack(side="left", padx=6, pady=6)
        self.g = {}
        for k, key in (("util", "gpu_load"), ("vram", "vram"), ("temp", "temp")):
            self.g[k] = Gauge(gg, key, size=138, unit="%" if k != "temp" else "C")
            self.g[k].pack(side="left", padx=2)
        info = tk.Frame(top, bg=C["panel"])
        info.pack(side="left", fill="both", expand=True, pady=6)
        self.name = tk.Label(info, text="", bg=C["panel"], fg=C["cyan"], font=F_TITLE,
                             wraplength=380, justify="left")
        self.name.pack(anchor="w", padx=10, pady=(0, 4))
        self.v = {k: kv(info, k) for k in ("driver", "clock_core", "clock_mem", "power", "fan", "vram_used")}
        self.graph = Graph(self, height=110)
        self.graph.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def update(self, g, h):
        i = self.idx
        self.name.config(text=g["name"])
        self.g["util"].set(g.get("util"), "")
        vu, vt = g.get("vram_used"), g.get("vram_total")
        self.g["vram"].set(100 * vu / vt if vu is not None and vt else None,
                           f"{vu / 1024:.1f}/{vt / 1024:.1f} GB" if vu is not None and vt else "")
        self.g["temp"].set(g.get("temp"), "", color=lvl(g.get("temp"), 70, 85))
        self.v["driver"].config(text=g.get("driver") or t("none"))
        self.v["clock_core"].config(text=fv(g.get("core"), "{:.0f}", " MHz"))
        self.v["clock_mem"].config(text=fv(g.get("mem"), "{:.0f}", " MHz"))
        pw = fv(g.get("power"), "{:.0f}", " W") + (f" / {g['limit']:.0f} W" if g.get("limit") else "")
        self.v["power"].config(text=pw)
        fan = (f"{g['fan']:.0f} %" if g.get("fan") is not None else
               f"{g['fan_rpm']:.0f} RPM" if g.get("fan_rpm") is not None else t("none"))
        self.v["fan"].config(text=fan)
        self.v["vram_used"].config(text=f"{vu:.0f} MB" if vu is not None else t("none"))
        self.graph.set([("GPU", h.get(f"g{i}_util", []), C["violet"]),
                        ("VRAM", h.get(f"g{i}_vram", []), C["pink"]),
                        ("C", h.get(f"g{i}_temp", []), C["red"])])


class GpuPage(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        self.panels = [GpuPanel(self, 0), GpuPanel(self, 1)]
        self.empty = lbl(self, "no_gpu", bg=C["bg"], fg=C["dim"], font=F_TITLE)
        self.hint = lbl(self, "gpu_hint", bg=C["bg"], fg=C["amber"], wraplength=980, justify="left")

    def update(self, d, h):
        gpus = d["gpus"]
        for p in self.panels:
            p.pack_forget()
        self.empty.pack_forget()
        self.hint.pack_forget()
        if not gpus:
            self.empty.pack(pady=40)
            return
        for p, g in zip(self.panels, gpus):
            p.pack(fill="both", expand=True, padx=4, pady=4)
            p.update(g, h)
        if any(g.get("temp") is None or d["cpu"]["temp"] is None for g in gpus):
            self.hint.pack(anchor="w", padx=8, pady=4)


class RamPage(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        left = tk.Frame(self, bg=C["bg"])
        left.pack(side="left", fill="both", expand=True)
        gc = Card(left)
        gc.pack(fill="x", padx=4, pady=4)
        gg = tk.Frame(gc, bg=C["panel"])
        gg.pack(side="left", padx=8, pady=8)
        self.g1, self.g2 = Gauge(gg, "ram_usage", size=170), Gauge(gg, "swap", size=170)
        self.g1.pack(side="left", padx=4)
        self.g2.pack(side="left", padx=4)
        det = tk.Frame(gc, bg=C["panel"])
        det.pack(side="left", fill="both", expand=True, pady=8)
        self.v = {k: kv(det, k) for k in ("ram_used", "ram_free", "ram_total", "swap")}
        gh = Card(left, "ram_usage")
        gh.pack(fill="both", expand=True, padx=4, pady=4)
        self.graph = Graph(gh, height=160)
        self.graph.pack(fill="both", expand=True, padx=8, pady=8)
        right = Card(self, "top_mem")
        right.pack(side="left", fill="y", padx=4, pady=4)
        self.top = tk.Label(right, text="", bg=C["panel"], fg=C["text"], font=F_MONO, justify="left", anchor="nw")
        self.top.pack(fill="both", expand=True, padx=10, pady=(0, 8))

    def update(self, d, h):
        r = d["ram"]
        self.g1.set(r["pct"], f"{r['used'] / 2 ** 30:.1f} / {r['total'] / 2 ** 30:.1f} GB")
        self.g2.set(r["swap_pct"] if r["swap_total"] else None, fbytes(r["swap_used"]))
        self.v["ram_used"].config(text=fbytes(r["used"]))
        self.v["ram_free"].config(text=fbytes(r["avail"]))
        self.v["ram_total"].config(text=fbytes(r["total"]))
        self.v["swap"].config(text=f"{fbytes(r['swap_used'])} / {fbytes(r['swap_total'])}")
        self.graph.set([("RAM", h.get("ram", []), C["pink"])])
        self.top.config(text="\n".join(f"{n[:24]:<24} {fbytes(v):>10}" for n, v in d["procs"]["mem"]))


class IoPage(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        self.dc = Card(self, "disks")
        self.dc.pack(fill="x", padx=4, pady=4)
        self.rows, self.sig = [], None
        self.batt = tk.Label(self, text="", bg=C["bg"], fg=C["dim"], font=F_SMALL)
        c1, c2 = Card(self, "disk_rw"), Card(self, "net")
        c1.pack(fill="both", expand=True, padx=4, pady=4)
        c2.pack(fill="both", expand=True, padx=4, pady=4)
        self.g1 = Graph(c1, unit=" MB/s", vmax=None, dec=1, height=110)
        self.g2 = Graph(c2, unit=" MB/s", vmax=None, dec=2, height=110)
        self.g1.pack(fill="both", expand=True, padx=8, pady=8)
        self.g2.pack(fill="both", expand=True, padx=8, pady=8)
        self.tot = tk.Label(c2, text="", bg=C["panel"], fg=C["dim"], font=F_SMALL)
        self.tot.pack(anchor="w", padx=10, pady=(0, 6))

    def _rebuild(self, disks):
        for a, b in self.rows:
            a.destroy()
            b.destroy()
        self.rows = []
        for _ in disks:
            a = tk.Label(self.dc, text="", bg=C["panel"], fg=C["text"], font=F_MONO, anchor="w")
            a.pack(fill="x", padx=10, pady=(4, 0))
            b = Bar(self.dc)
            b.pack(fill="x", padx=10, pady=(0, 4))
            self.rows.append((a, b))

    def update(self, d, h):
        sig = tuple(x["mp"] for x in d["disks"])
        if sig != self.sig:
            self.sig = sig
            self._rebuild(d["disks"])
        for (a, b), x in zip(self.rows, d["disks"]):
            a.config(text=f"{x['mp']:<5} {fbytes(x['used'])} / {fbytes(x['total'])}  ({x['pct']:.0f}%)")
            b.set(x["pct"])
        bt = d["batt"]
        if bt:
            self.batt.pack(anchor="w", padx=8)
            self.batt.config(text=f"{t('battery')}: {bt['pct']:.0f}% - " + (t("charging") if bt["plugged"] else t("on_batt")))
        else:
            self.batt.pack_forget()
        self.g1.set([(t("read"), h.get("disk_r", []), C["cyan"]), (t("write"), h.get("disk_w", []), C["pink"])])
        self.g2.set([(t("down"), h.get("net_dn", []), C["green"]), (t("up"), h.get("net_up", []), C["amber"])])
        io = d["io"]
        self.tot.config(text=f"{t('down')}: {fbytes(io['recv'])}   {t('up')}: {fbytes(io['sent'])}")


class FpsPage(tk.Frame):
    def __init__(self, master, mon):
        super().__init__(master, bg=C["bg"])
        self.mon = mon
        top = tk.Frame(self, bg=C["bg"])
        top.pack(fill="x")
        c1 = Card(top)
        c1.pack(side="left", fill="y", padx=4, pady=4)
        self.g = Gauge(c1, "fps_title", size=230, unit="", vmax=240)
        self.g.pack(padx=10, pady=10)
        c2 = Card(top, "details")
        c2.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.v = {k: kv(c2, k) for k in ("game", "fg", "fps_avg", "fps_low", "frametime")}
        self.btn = Btn(c2, text="", command=self.toggle)
        self.btn.pack(anchor="w", padx=10, pady=8)
        self.status = tk.Label(c2, text="", bg=C["panel"], fg=C["amber"], font=F_SMALL,
                               wraplength=560, justify="left")
        self.status.pack(anchor="w", padx=10, pady=(0, 8))
        c3, c4 = Card(self, "fps_graph"), Card(self, "ft_graph")
        c3.pack(fill="both", expand=True, padx=4, pady=4)
        c4.pack(fill="both", expand=True, padx=4, pady=4)
        self.g1 = Graph(c3, unit="", vmax=None, height=110)
        self.g2 = Graph(c4, unit=" ms", vmax=None, dec=1, height=110)
        self.g1.pack(fill="both", expand=True, padx=8, pady=8)
        self.g2.pack(fill="both", expand=True, padx=8, pady=8)

    def toggle(self):
        if self.mon.fps.active:
            self.mon.fps.stop()
        else:
            self.mon.fps.start()

    def update(self, d, h):
        f = d["fps"]
        self.g.set(f["fps"], f["proc"] or "", color=C["green"])
        self.v["game"].config(text=f["proc"] or t("none"))
        self.v["fg"].config(text=d.get("fg") or t("none"))
        self.v["fps_avg"].config(text=fv(f["avg"]))
        self.v["fps_low"].config(text=fv(f["low"]))
        self.v["frametime"].config(text=fv(f["ft"], "{:.1f}", " ms"))
        self.btn.config(text=t("fps_stop") if f["active"] else t("fps_start"))
        self.btn.set_active(f["active"])
        if f["error"] and f["error"] != "missing":
            msg = t("fps_error") + f["error"]
        elif not self.mon.fps.available():
            msg = t("fps_missing")
        elif f["active"] and not f["proc"]:
            msg = t("fps_wait")
        else:
            msg = ""
        self.status.config(text=msg)
        self.g1.set([("FPS", h.get("fps", []), C["green"])])
        self.g2.set([("ms", h.get("ft", []), C["amber"])])


# ------------------------------------------------------------------ overlay
class Overlay(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.85)
        self.configure(bg=C["bg"], highlightbackground=C["cyan"], highlightthickness=1)
        self.label = tk.Label(self, text="...", bg=C["bg"], fg=C["cyan"], font=("Consolas", 12, "bold"),
                              justify="left", anchor="w", padx=10, pady=6)
        self.label.pack()
        self.geometry("+20+20")
        for w in (self, self.label):
            w.bind("<ButtonPress-1>", self._start)
            w.bind("<B1-Motion>", self._move)
            w.bind("<Button-3>", lambda e: app.toggle_overlay())

    def _start(self, e):
        self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _move(self, e):
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def update_text(self, d):
        lines = []
        f = d["fps"]
        if f.get("fps"):
            lines.append(f"FPS {f['fps']:.0f}" + (f"  (1% {f['low']:.0f})" if f.get("low") else ""))
        c = d["cpu"]
        lines.append(f"CPU {c['pct']:3.0f}%" + (f"  {c['temp']:.0f}C" if c["temp"] else ""))
        if d["gpus"]:
            g = d["gpus"][0]
            lines.append(f"GPU {g.get('util') or 0:3.0f}%" + (f"  {g['temp']:.0f}C" if g.get("temp") else "") +
                         (f"  {g['power']:.0f}W" if g.get("power") else ""))
        r = d["ram"]
        lines.append(f"RAM {r['used'] / 2 ** 30:.1f}/{r['total'] / 2 ** 30:.0f} GB")
        self.label.config(text="\n".join(lines))


# ------------------------------------------------------------------ applicazione
class App(tk.Tk):
    def __init__(self):
        global LANG
        super().__init__()
        self.settings = load_settings()
        LANG = self.settings.get("lang") or default_lang()
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("1120x800")
        self.minsize(980, 700)
        self.configure(bg=C["bg"])
        dark_titlebar(self)
        self.mon = Monitor()
        self.mon.start()
        self.overlay = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.show("dash")
        self.after(800, self.tick)

    def _build(self):
        head = tk.Frame(self, bg=C["bg"])
        head.pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(head, text="POWER", fg=C["cyan"], bg=C["bg"], font=("Bahnschrift SemiBold", 22)).pack(side="left")
        tk.Label(head, text="CONTROL", fg=C["text"], bg=C["bg"], font=("Bahnschrift Light", 22)).pack(side="left")
        lbl(head, "app_sub", bg=C["bg"], fg=C["dim"]).pack(side="left", padx=14, pady=(10, 0))
        self.b_en = Btn(head, text="EN", command=lambda: self.set_lang("en"))
        self.b_it = Btn(head, text="IT", command=lambda: self.set_lang("it"))
        self.b_en.pack(side="right", padx=2)
        self.b_it.pack(side="right", padx=2)
        self.b_rec = Btn(head, "rec", command=self.toggle_rec, accent=C["red"])
        self.b_rec.pack(side="right", padx=(2, 12))
        self.b_ov = Btn(head, "overlay", command=self.toggle_overlay, accent=C["violet"])
        self.b_ov.pack(side="right", padx=2)
        if IS_WIN:
            if is_admin():
                lbl(head, "admin_ok", bg=C["bg"], fg=C["green"], font=F_BTN).pack(side="right", padx=10)
            else:
                Btn(head, "admin", command=self.relaunch_admin, accent=C["amber"]).pack(side="right", padx=10)
        self.alert = tk.Label(head, text="", bg=C["bg"], fg=C["red"], font=F_BTN)
        self.alert.pack(side="right", padx=10)
        tk.Frame(self, bg=C["cyan"], height=2).pack(fill="x", padx=14)

        navf = tk.Frame(self, bg=C["bg"])
        navf.pack(fill="x", padx=10, pady=8)
        self.body = tk.Frame(self, bg=C["bg"])
        self.body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.pages = {"dash": DashboardPage(self.body), "cpu": CpuPage(self.body), "gpu": GpuPage(self.body),
                      "ram": RamPage(self.body), "io": IoPage(self.body), "fps": FpsPage(self.body, self.mon)}
        self.nav, self.cur = {}, None
        for k in self.pages:
            b = Btn(navf, "nav_" + k, command=lambda k=k: self.show(k))
            b.pack(side="left", padx=3)
            self.nav[k] = b
        self._paint_lang()

    def show(self, key):
        if self.cur:
            self.pages[self.cur].pack_forget()
            self.nav[self.cur].set_active(False)
        self.cur = key
        self.pages[key].pack(fill="both", expand=True)
        self.nav[key].set_active(True)
        d, h = self.mon.snapshot
        if d:
            self.pages[key].update(d, h)

    def _paint_lang(self):
        self.b_it.set_active(LANG == "it")
        self.b_en.set_active(LANG == "en")

    def set_lang(self, lang):
        global LANG
        LANG = lang
        self.settings["lang"] = lang
        save_settings(self.settings)
        retranslate()
        self._paint_lang()
        d, h = self.mon.snapshot
        if d:
            self.pages[self.cur].update(d, h)

    def toggle_rec(self):
        if self.mon.recording:
            path = self.mon.stop_rec()
            self.b_rec.set_active(False)
            messagebox.showinfo(APP_NAME, t("rec_saved") + path)
        else:
            try:
                self.mon.start_rec()
                self.b_rec.set_active(True)
            except OSError as e:
                messagebox.showerror(APP_NAME, str(e))

    def toggle_overlay(self):
        if self.overlay:
            self.overlay.destroy()
            self.overlay = None
            self.b_ov.set_active(False)
        else:
            self.overlay = Overlay(self)
            self.b_ov.set_active(True)

    def relaunch_admin(self):
        try:
            if getattr(sys, "frozen", False):
                params = " ".join(f'"{a}"' for a in sys.argv[1:])
            else:
                params = " ".join([f'"{os.path.abspath(__file__)}"'] + [f'"{a}"' for a in sys.argv[1:]])
            ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
            self._close()
        except Exception:  # noqa: BLE001
            pass

    def tick(self):
        try:
            d, h = self.mon.snapshot
            if d:
                self.pages[self.cur].update(d, h)
                if self.overlay:
                    self.overlay.update_text(d)
                warn = []
                if d["cpu"]["temp"] and d["cpu"]["temp"] >= CPU_TEMP_WARN:
                    warn.append(t("alert_cpu"))
                if any(g.get("temp") and g["temp"] >= GPU_TEMP_WARN for g in d["gpus"]):
                    warn.append(t("alert_gpu"))
                self.alert.config(text="  |  ".join(warn))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        finally:
            self.after(1000, self.tick)

    def _close(self):
        self.mon.running = False
        self.mon.fps.stop()
        self.mon.stop_rec()
        self.destroy()


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    App().mainloop()
