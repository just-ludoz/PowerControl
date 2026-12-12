r"""
PowerControl 3.4 - Monitor hardware + ottimizzazione di Windows + overclock GPU (NVIDIA / AMD) e ventole
Hardware monitor + Windows optimization + GPU overclock / fan control for Windows.

Novita' 3.4 / What's new
  - Nuova interfaccia: barra laterale con icone, schede arrotondate, indicatori animati, grafici con
    sfumature e cursore, interruttori e cursori personalizzati, editor grafico della curva ventola
    (trascina i punti), mappa termica dei core CPU, logo del programma.
  - Nuova pagina IMPOSTAZIONI: soglie di allarme, suono di avviso, frequenza di aggiornamento,
    overlay personalizzabile (trasparenza e righe), avvio con Windows, esportazione di un report
    completo del sistema, informazioni sul programma.
  - Stato di salute del sistema nella panoramica, ricerca nella pagina Sensori.
  - Lettura della GPU NVIDIA direttamente da NVML (niente piu' nvidia-smi ogni secondo: meno CPU
    e meno processi avviati), dati salvati in %APPDATA% quando si usa l'exe a file singolo.

Novita' 3.3 / What's new
  - Menu OTTIMIZZAZIONE: tasto "Ottimizza ora" (impostazioni sicure e reversibili), piano energetico,
    USB / PCI Express / dischi in alimentazione di rete, Modalita' Gioco, registrazione Xbox,
    HAGS, accelerazione mouse, effetti visivi, app all'avvio, pulizia file temporanei, cestino, DNS, RAM.
    I valori originali vengono salvati: "Ripristina originali" annulla tutto.

Novita' 3.0 / What's new
  - Menu OVERCLOCK (GPU NVIDIA via NVML, AMD via ADL): power limit, offset clock core e memoria,
    ventole manuali o con CURVA personalizzata, profili salvabili, reset sicuro.
    Protezioni: conferma prima di applicare, minimo ventola in base alla temperatura,
    ripristino automatico all'uscita e in caso di temperatura critica.
  - Pagina SENSORI: tutti i sensori di LibreHardwareMonitor con min / max / media.

Funzioni / Features
  - CPU, GPU NVIDIA e AMD / Intel (contatori Windows + sensori*), RAM, paging, processi, dischi, rete, batteria
  - FPS in gioco (PresentMon opzionale), 1% low, frame time
  - Overlay sempre in primo piano, registrazione CSV, avvisi temperatura, IT / EN
  - Scorciatoie: Ctrl+1 ... Ctrl+9 e Ctrl+0 per cambiare pagina

  * Temperature CPU, sensori AMD/Intel GPU, ventole e dischi richiedono che
    LibreHardwareMonitor sia in esecuzione (come amministratore).

ATTENZIONE: l'overclock puo' causare instabilita' e danni all'hardware. Uso a proprio rischio.
WARNING: overclocking can cause instability and hardware damage. Use at your own risk.

EXE E WINDOWS DEFENDER (falsi positivi)
  Il programma e' open source (MIT) ma fa cose che anche i malware fanno (carica DLL dei driver,
  scrive clock/ventole/registro). Per ridurre le segnalazioni questo file non usa PowerShell
  con comandi codificati o -ExecutionPolicy Bypass e legge i contatori con le API Windows.
  Exe a FILE SINGOLO (si sposta ovunque, es. sul Desktop; dati in %APPDATA%\PowerControl):
    python -m pip install pyinstaller psutil
    python -m PyInstaller --noconfirm --clean --onefile --windowed --noupx --uac-admin ^
        --name PowerControl powercontrol.py
  Per un exe portatile con i dati accanto al programma crea un file "portable.txt" vicino all'exe.
  Meno segnalazioni con --onedir (ma serve tenere la cartella _internal accanto all'exe).
  Poi firma l'exe e invialo a Microsoft come falso positivo:
  https://www.microsoft.com/wdsi/filesubmission   (Sicurezza di Windows > Cronologia protezione)

Dipendenze / Requirements:  pip install psutil   (tkinter incluso in Python per Windows)
Overclock: GPU NVIDIA (driver recente, nvml.dll, avvio come amministratore) oppure AMD Radeon
  Vega/RDNA (driver Adrenalin con Tuning abilitato, atiadlxx.dll).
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
import tempfile
import math
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

import psutil

APP_NAME = "PowerControl"
APP_VERSION = "3.4"
BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
IS_WIN = platform.system() == "Windows"


def _writable(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".pc_write_test")
        with open(probe, "w"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


# impostazioni e log accanto al programma; se la cartella non e' scrivibile (es. Program Files) in %APPDATA%
FROZEN = bool(getattr(sys, "frozen", False))
_PORTABLE = os.path.isfile(os.path.join(BASE, "settings.json")) or os.path.isfile(os.path.join(BASE, "portable.txt"))
DATA_DIR = BASE if ((not FROZEN or _PORTABLE) and _writable(BASE)) else os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"), "PowerControl")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
LOG_DIR = os.path.join(DATA_DIR, "logs")
ERROR_LOG = os.path.join(DATA_DIR, "powercontrol_error.log")
NO_WINDOW = 0x08000000 if IS_WIN else 0

CPU_TEMP_WARN = 90   # gradi C: avviso visivo
GPU_TEMP_WARN = 85
GPU_TEMP_CRIT = 92   # con overclock attivo: ripristino automatico dei valori

LUID_RE = re.compile(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)", re.I)
ENG_RE = re.compile(r"engtype_([A-Za-z0-9]+)", re.I)
CORE_RE = re.compile(r"core #(\d+)")

DEFAULT_CURVE = [(40, 30), (55, 40), (65, 55), (75, 75), (85, 100)]

# ------------------------------------------------------------------ tema
C = dict(bg="#060a14", side="#080d1a", panel="#0d1424", card="#0e1627", card2="#0a1120", panel2="#0a1120",
         line="#1a2842", line2="#243556", text="#eaf2ff", dim="#7f93b8", mute="#51628a",
         blue="#1e90ff", cyan="#19d3ff", violet="#a78bfa", green="#34e27a", amber="#ffb938",
         red="#ff4d6a", pink="#ff5ca8")
FONT = "Segoe UI"
F_TITLE = (FONT + " Semibold", 11)
F_SMALL = (FONT, 9)
F_TINY = (FONT, 8)
F_MONO = ("Consolas", 10)
F_BTN = (FONT + " Semibold", 9)
F_BIG = (FONT + " Semibold", 20)
F_H1 = (FONT + " Semibold", 20)
F_H2 = (FONT + " Semibold", 13)
F_NUM = (FONT + " Semibold", 24)


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def blend(c1, c2, a):
    """Colore tra c1 (a=0) e c2 (a=1)."""
    a = 0.0 if a < 0 else 1.0 if a > 1 else a
    r1, r2 = hex2rgb(c1), hex2rgb(c2)
    return "#%02x%02x%02x" % tuple(int(r1[i] + (r2[i] - r1[i]) * a) for i in range(3))


def rrect(cv, x1, y1, x2, y2, r, **kw):
    """Rettangolo con angoli arrotondati su un Canvas."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


_FONTS = {}


def ft(spec):
    """Oggetto Font in cache (serve per misurare il testo)."""
    if spec not in _FONTS:
        _FONTS[spec] = tkfont.Font(font=spec)
    return _FONTS[spec]

# ------------------------------------------------------------------ lingue
TR = {
    "it": {
        "app_sub": "MONITOR HARDWARE  //  OVERCLOCK & VENTOLE",
        "nav_dash": "Panoramica", "nav_cpu": "CPU", "nav_gpu": "GPU", "nav_ram": "Memoria",
        "nav_io": "Dischi e rete", "nav_fps": "Gioco / FPS", "nav_sens": "Sensori",
        "nav_oc": "Overclock",
        "overlay": "Overlay", "rec": "REC", "admin": "Avvia come admin", "admin_ok": "ADMIN",
        "cpu_load": "Carico CPU", "gpu_load": "Carico GPU", "ram_usage": "RAM", "vram": "VRAM",
        "temps": "Temperature", "loads": "Carichi", "details": "Dettagli",
        "name": "Nome", "cores": "Core / Thread", "freq": "Frequenza", "load": "Carico",
        "temp": "Temperatura", "power": "Potenza", "uptime": "Uptime", "processes": "Processi",
        "per_core": "Utilizzo e temperatura per core", "top_cpu": "Processi piu' pesanti (CPU)",
        "top_mem": "Processi piu' pesanti (RAM)", "driver": "Driver",
        "clock_core": "Clock core", "clock_mem": "Clock memoria", "fan": "Ventola",
        "vram_used": "VRAM usata", "no_gpu": "Nessuna GPU rilevata",
        "gpu_hint": "Per temperatura, clock e potenza delle GPU AMD/Intel, per la temperatura CPU, "
                    "le ventole e i dischi avvia LibreHardwareMonitor come amministratore: "
                    "PowerControl lo leggera' da solo.",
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
        "alert_crit": "TEMPERATURA CRITICA: overclock ripristinato",
        "rec_saved": "Registrazione salvata in:\n", "none": "n/d",
        # monitoraggio esteso
        "hotspot": "GPU hotspot", "memjunc": "Temp. VRAM", "disk_temp": "Temp. disco",
        "fan_rpm": "Ventole (max)", "mobo_temp": "Scheda madre", "engines": "Motori GPU",
        "stat_temp": "Temp. min/max/media", "stat_load": "Carico min/max/media",
        "stat_power": "Potenza min/max/media",
        # sensori
        "sensors": "Tutti i sensori", "sens_name": "Sensore", "sens_type": "Tipo",
        "sens_val": "Valore", "sens_min": "Min", "sens_max": "Max", "sens_avg": "Media",
        "sens_reset": "Azzera min/max/media",
        "sens_none": "Nessun sensore disponibile. Avvia LibreHardwareMonitor come amministratore "
                     "e tienilo aperto: PowerControl leggera' tutti i suoi sensori.",
        "src_lhm": "Sorgente: LibreHardwareMonitor", "src_acpi": "Sorgente: ACPI (solo temperatura)",
        "src_none": "Sorgente: nessuna",
        # overclock
        "oc_warn": "ATTENZIONE: l'overclock puo' causare instabilita', crash e, in casi estremi, danni "
                   "all'hardware e decadimento della garanzia. Procedi a piccoli passi (es. +25 MHz), "
                   "controlla le temperature e usalo a tuo rischio. Se l'app si chiude in modo anomalo "
                   "la ventola puo' restare in manuale: riavvia PowerControl e premi Ripristina.",
        "oc_need_admin": "Servono i permessi di amministratore per modificare clock, potenza e ventole. "
                         "Usa il pulsante 'Avvia come admin'.",
        "oc_no_nvml": "Overclock non disponibile: serve una GPU NVIDIA (driver recente, nvml.dll) oppure una AMD Radeon Vega/RDNA con driver Adrenalin e Tuning abilitato. ",
        "oc_power_w": "Limite di potenza (W)", "oc_power_pct": "Limite di potenza (% rispetto al default)",
        "oc_fan_note_hw": "Su AMD la curva viene scritta nel firmware della scheda: resta attiva anche se chiudi PowerControl, finche' non premi Ripristina o riavvii il PC. L'ultimo punto e' sempre al 100% per sicurezza.",
        "oc_amd_tuning": "Tuning non abilitato nel driver AMD: attivalo in Radeon Software > Prestazioni > Ottimizzazione, poi riavvia PowerControl. ",
        "oc_ready": "Overclock pronto (NVIDIA NVML). ",
        "oc_gpu": "GPU (NVIDIA / AMD)",
        "oc_core": "Offset clock core (MHz)", "oc_mem": "Offset clock memoria (MHz)",
        "oc_fan": "Ventole GPU", "oc_fan_auto": "Automatico (driver)", "oc_fan_manual": "Manuale",
        "oc_fan_curve": "Curva", "oc_fan_pct": "Velocita' manuale (%)",
        "oc_curve": "Curva ventola:  temperatura (C)  ->  velocita' (%)",
        "oc_apply": "Applica", "oc_reset": "Ripristina tutto", "oc_confirm": "Applicare queste impostazioni?",
        "oc_applied": "Impostazioni applicate.", "oc_reset_done": "Valori di fabbrica ripristinati.",
        "oc_profile_load": "Carica profilo", "oc_profile_save": "Salva profilo",
        "oc_profile_loaded": "Profilo caricato: premi Applica per usarlo.",
        "oc_profile_empty": "Profilo vuoto.", "oc_profile_saved": "Profilo salvato.",
        "oc_reset_exit": "Ripristina i valori di fabbrica all'uscita",
        "oc_cpu": "CPU", "oc_cpu_max": "Stato massimo processore (%)", "oc_cpu_apply": "Applica limite CPU",
        "oc_cpu_note": "L'overclock della CPU (moltiplicatore/voltaggio) non si puo' controllare in modo "
                       "sicuro da questa app: usa BIOS/UEFI, Intel XTU o AMD Ryzen Master. Qui puoi solo "
                       "limitare lo stato massimo del processore (riduce calore e consumi).",
        "oc_sysfans": "Ventole di sistema (sola lettura)",
        "oc_sysfans_note": "Le ventole della scheda madre/CPU non sono controllabili da qui: usa BIOS/UEFI "
                           "o il software del produttore.",
        "oc_status": "Stato", "oc_error": "Errore: ", "oc_fan_err": "Controllo ventola disattivato: ",
        "oc_none_applied": "nessuna modifica applicata", "oc_live": "Live",
        "oc_conf_power": "Potenza", "oc_conf_core": "Offset core", "oc_conf_mem": "Offset memoria",
        "oc_conf_fan": "Ventole",
    },
    "en": {
        "app_sub": "HARDWARE MONITOR  //  OVERCLOCK & FANS",
        "nav_dash": "Overview", "nav_cpu": "CPU", "nav_gpu": "GPU", "nav_ram": "Memory",
        "nav_io": "Storage & Network", "nav_fps": "Game / FPS", "nav_sens": "Sensors",
        "nav_oc": "Overclock",
        "overlay": "Overlay", "rec": "REC", "admin": "Run as admin", "admin_ok": "ADMIN",
        "cpu_load": "CPU load", "gpu_load": "GPU load", "ram_usage": "RAM", "vram": "VRAM",
        "temps": "Temperatures", "loads": "Loads", "details": "Details",
        "name": "Name", "cores": "Cores / Threads", "freq": "Frequency", "load": "Load",
        "temp": "Temperature", "power": "Power", "uptime": "Uptime", "processes": "Processes",
        "per_core": "Per-core usage and temperature", "top_cpu": "Top processes (CPU)",
        "top_mem": "Top processes (RAM)", "driver": "Driver",
        "clock_core": "Core clock", "clock_mem": "Memory clock", "fan": "Fan",
        "vram_used": "VRAM used", "no_gpu": "No GPU detected",
        "gpu_hint": "For AMD/Intel GPU temperature, clocks and power, and for CPU temperature, fans "
                    "and drives, run LibreHardwareMonitor as administrator: PowerControl will read "
                    "it automatically.",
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
        "alert_crit": "CRITICAL TEMPERATURE: overclock reverted",
        "rec_saved": "Recording saved to:\n", "none": "n/a",
        "hotspot": "GPU hotspot", "memjunc": "VRAM temp", "disk_temp": "Drive temp",
        "fan_rpm": "Fans (max)", "mobo_temp": "Motherboard", "engines": "GPU engines",
        "stat_temp": "Temp min/max/avg", "stat_load": "Load min/max/avg",
        "stat_power": "Power min/max/avg",
        "sensors": "All sensors", "sens_name": "Sensor", "sens_type": "Type",
        "sens_val": "Value", "sens_min": "Min", "sens_max": "Max", "sens_avg": "Avg",
        "sens_reset": "Reset min/max/avg",
        "sens_none": "No sensors available. Run LibreHardwareMonitor as administrator and keep it "
                     "open: PowerControl will read all of its sensors.",
        "src_lhm": "Source: LibreHardwareMonitor", "src_acpi": "Source: ACPI (temperature only)",
        "src_none": "Source: none",
        "oc_warn": "WARNING: overclocking can cause instability, crashes and, in extreme cases, "
                   "hardware damage and void your warranty. Go in small steps (e.g. +25 MHz), watch "
                   "temperatures and use it at your own risk. If the app closes abnormally the fan "
                   "may stay in manual mode: restart PowerControl and press Reset.",
        "oc_need_admin": "Administrator rights are required to change clocks, power and fans. "
                         "Use the 'Run as admin' button.",
        "oc_no_nvml": "Overclock unavailable: an NVIDIA GPU (recent driver, nvml.dll) or an AMD Radeon Vega/RDNA with Adrenalin driver and Tuning enabled is required. ",
        "oc_power_w": "Power limit (W)", "oc_power_pct": "Power limit (% vs default)",
        "oc_fan_note_hw": "On AMD the curve is written to the card's firmware: it stays active even if you close PowerControl, until you press Reset or reboot. The last point is always at 100% for safety.",
        "oc_amd_tuning": "Tuning is not enabled in the AMD driver: enable it in Radeon Software > Performance > Tuning, then restart PowerControl. ",
        "oc_ready": "Overclock ready (NVIDIA NVML). ",
        "oc_gpu": "GPU (NVIDIA / AMD)",
        "oc_core": "Core clock offset (MHz)", "oc_mem": "Memory clock offset (MHz)",
        "oc_fan": "GPU fans", "oc_fan_auto": "Automatic (driver)", "oc_fan_manual": "Manual",
        "oc_fan_curve": "Curve", "oc_fan_pct": "Manual speed (%)",
        "oc_curve": "Fan curve:  temperature (C)  ->  speed (%)",
        "oc_apply": "Apply", "oc_reset": "Reset everything", "oc_confirm": "Apply these settings?",
        "oc_applied": "Settings applied.", "oc_reset_done": "Factory values restored.",
        "oc_profile_load": "Load profile", "oc_profile_save": "Save profile",
        "oc_profile_loaded": "Profile loaded: press Apply to use it.",
        "oc_profile_empty": "Empty profile.", "oc_profile_saved": "Profile saved.",
        "oc_reset_exit": "Restore factory values on exit",
        "oc_cpu": "CPU", "oc_cpu_max": "Maximum processor state (%)", "oc_cpu_apply": "Apply CPU limit",
        "oc_cpu_note": "CPU overclocking (multiplier/voltage) cannot be controlled safely from this "
                       "app: use BIOS/UEFI, Intel XTU or AMD Ryzen Master. Here you can only cap the "
                       "maximum processor state (lowers heat and power).",
        "oc_sysfans": "System fans (read only)",
        "oc_sysfans_note": "Motherboard/CPU fans cannot be controlled from here: use BIOS/UEFI or the "
                           "vendor software.",
        "oc_status": "Status", "oc_error": "Error: ", "oc_fan_err": "Fan control disabled: ",
        "oc_none_applied": "no changes applied", "oc_live": "Live",
        "oc_conf_power": "Power", "oc_conf_core": "Core offset", "oc_conf_mem": "Memory offset",
        "oc_conf_fan": "Fans",
    },
}
# ---- 3.3: testi della pagina Ottimizzazione
TR["it"].update({
    "app_sub": "MONITOR  //  OTTIMIZZAZIONE  //  OVERCLOCK",
    "nav_opt": "Ottimizzazione",
    "opt_auto_title": "Ottimizzazione automatica",
    "opt_auto_btn": "OTTIMIZZA ORA",
    "opt_auto_desc": "Con un clic applica solo impostazioni sicure e reversibili: piano energetico Prestazioni "
                     "elevate (solo se il PC e' alimentato dalla rete), niente sospensione di USB, PCI Express e "
                     "dischi in alimentazione di rete, Modalita' Gioco attiva, registrazione in background di "
                     "Xbox disattivata e pulizia dei file temporanei vecchi. Prima di cambiare qualcosa salva "
                     "i valori originali: con 'Ripristina originali' torni com'eri in qualsiasi momento.",
    "opt_restore": "Ripristina originali", "opt_scan": "Aggiorna stato",
    "opt_score": "Impostazioni ottimizzate", "opt_not_win": "L'ottimizzazione e' disponibile solo su Windows.",
    "opt_admin_note": "Le voci [ADMIN] richiedono l'avvio come amministratore.",
    "opt_g_power": "Alimentazione e prestazioni", "opt_g_gaming": "Gaming",
    "opt_g_visual": "Effetti visivi e mouse", "opt_g_startup": "App all'avvio di Windows",
    "opt_g_clean": "Pulizia e memoria",
    "opt_tag_admin": "ADMIN", "opt_tag_reboot": "RIAVVIO", "opt_tag_logout": "NUOVO ACCESSO",
    "opt_tag_med": "EFFETTO VARIABILE",
    # impostazioni
    "opt_t_power_plan": "Piano energetico Prestazioni elevate",
    "opt_d_power_plan": "Evita che CPU e GPU abbassino la frequenza quando servono. Aumenta consumi e calore a "
                        "riposo: su un portatile usalo con il caricabatterie.",
    "opt_t_usb_suspend": "Niente sospensione selettiva USB (rete)",
    "opt_d_usb_suspend": "Evita disconnessioni e ritardi di mouse, tastiere e cuffie USB. Vale solo con "
                         "alimentazione di rete.",
    "opt_t_pcie_aspm": "Risparmio energetico PCI Express spento (rete)",
    "opt_d_pcie_aspm": "Riduce la latenza di scheda video e SSD NVMe. Vale solo con alimentazione di rete.",
    "opt_t_disk_sleep": "Dischi sempre attivi (rete)",
    "opt_d_disk_sleep": "Non spegne i dischi per inattivita': niente pause quando vengono riaccesi. Vale solo "
                        "con alimentazione di rete.",
    "opt_t_power_throttle": "Disattiva Power Throttling",
    "opt_d_power_throttle": "Impedisce a Windows di limitare le app in background per risparmiare energia. Su "
                            "portatile riduce l'autonomia.",
    "opt_t_game_mode": "Modalita' Gioco di Windows",
    "opt_d_game_mode": "Da' priorita' al gioco ed evita che Windows installi aggiornamenti o driver mentre giochi.",
    "opt_t_game_dvr": "Disattiva registrazione in background (Xbox Game Bar)",
    "opt_d_game_dvr": "Ferma la cattura video in background, che consuma CPU, GPU e disco durante i giochi.",
    "opt_t_hags": "Pianificazione GPU con accelerazione hardware (HAGS)",
    "opt_d_hags": "Su GPU recenti puo' ridurre la latenza; su alcune configurazioni peggiora. Richiede il "
                  "riavvio: se noti problemi, deselezionala.",
    "opt_t_mouse_accel": "Disattiva precisione puntatore (accelerazione mouse)",
    "opt_d_mouse_accel": "Movimento del mouse 1:1, utile nei giochi di mira. Richiede un nuovo accesso a Windows.",
    "opt_t_transparency": "Disattiva trasparenze di Windows",
    "opt_d_transparency": "Alleggerisce il desktop, soprattutto con GPU integrate.",
    "opt_t_animations": "Disattiva animazioni di finestre e barra delle applicazioni",
    "opt_d_animations": "Finestre piu' reattive. Richiede un nuovo accesso a Windows.",
    # avvio
    "opt_startup_empty": "Nessuna app all'avvio trovata.",
    "opt_startup_note": "Disattivare un'app non la disinstalla: puoi riattivarla qui quando vuoi. Lascia attivi "
                        "antivirus e driver.",
    "opt_startup_more": "... e altre ",
    # pulizia
    "opt_clean_temp": "Pulisci file temporanei",
    "opt_clean_temp_d": "Elimina i file temporanei piu' vecchi di 24 ore (cartella Temp dell'utente e, se admin, "
                        "quella di Windows).",
    "opt_clean_recycle": "Svuota cestino", "opt_clean_recycle_d": "Elimina definitivamente i file nel cestino.",
    "opt_clean_dns": "Svuota cache DNS",
    "opt_clean_dns_d": "Utile se alcuni siti non si aprono dopo un cambio di rete; la cache si ricostruisce da sola.",
    "opt_clean_ram": "Libera RAM",
    "opt_clean_ram_d": "Chiede ai processi di rilasciare la memoria inutilizzata. L'effetto e' temporaneo: "
                       "Windows gestisce gia' la RAM da solo.",
    "opt_freed": "liberati", "opt_done": "Fatto.", "opt_working": "Operazione in corso...",
    "opt_recycle_confirm": "Svuotare definitivamente il cestino?",
    # messaggi
    "opt_need_admin": "Per questa impostazione serve avviare PowerControl come amministratore.",
    "opt_confirm_med": "Questa impostazione ha effetti che dipendono dal PC. Applicarla comunque? Potrai "
                       "annullarla deselezionandola.",
    "opt_reboot": "Riavvia il PC perche' la modifica abbia effetto.",
    "opt_logout": "Esci e rientra in Windows perche' la modifica abbia effetto.",
    "opt_err": "Errore: ",
    "opt_auto_confirm": "Verranno applicate queste ottimizzazioni:",
    "opt_auto_already": "Gia' attive:", "opt_auto_skipped": "Saltate:",
    "opt_auto_none": "Tutte le ottimizzazioni automatiche sono gia' attive.",
    "opt_auto_ask": "I valori originali vengono salvati. Continuare?",
    "opt_report": "Ottimizzazione completata", "opt_r_ok": "Applicate", "opt_r_fail": "Non riuscite",
    "opt_r_batt": "il PC funziona a batteria", "opt_r_admin": "serve l'amministratore",
    "opt_r_temp": "File temporanei eliminati",
    "opt_restore_confirm": "Ripristinare ai valori originali tutte le impostazioni modificate da PowerControl?",
    "opt_restore_done": "Impostazioni originali ripristinate.",
    "opt_restore_none": "Nessuna modifica da ripristinare.",
})
TR["en"].update({
    "app_sub": "MONITOR  //  OPTIMIZATION  //  OVERCLOCK",
    "nav_opt": "Optimization",
    "opt_auto_title": "Automatic optimization",
    "opt_auto_btn": "OPTIMIZE NOW",
    "opt_auto_desc": "One click applies only safe, reversible settings: High performance power plan (only "
                     "when the PC runs on mains power), no USB, PCI Express or disk sleep on mains power, "
                     "Game Mode on, Xbox background recording off and cleanup of old temporary files. "
                     "Original values are saved first: 'Restore originals' brings everything back at any time.",
    "opt_restore": "Restore originals", "opt_scan": "Refresh status",
    "opt_score": "Optimized settings", "opt_not_win": "Optimization is only available on Windows.",
    "opt_admin_note": "[ADMIN] items require running as administrator.",
    "opt_g_power": "Power and performance", "opt_g_gaming": "Gaming",
    "opt_g_visual": "Visual effects and mouse", "opt_g_startup": "Windows startup apps",
    "opt_g_clean": "Cleanup and memory",
    "opt_tag_admin": "ADMIN", "opt_tag_reboot": "REBOOT", "opt_tag_logout": "RE-LOGIN",
    "opt_tag_med": "RESULTS VARY",
    "opt_t_power_plan": "High performance power plan",
    "opt_d_power_plan": "Stops the CPU and GPU from lowering clocks when needed. Raises idle power and heat: "
                        "on a laptop use it while plugged in.",
    "opt_t_usb_suspend": "No USB selective suspend (mains)",
    "opt_d_usb_suspend": "Avoids disconnects and lag on USB mice, keyboards and headsets. Mains power only.",
    "opt_t_pcie_aspm": "PCI Express power saving off (mains)",
    "opt_d_pcie_aspm": "Lowers latency of the graphics card and NVMe SSDs. Mains power only.",
    "opt_t_disk_sleep": "Drives always on (mains)",
    "opt_d_disk_sleep": "Never spins down drives when idle: no pauses when they wake up. Mains power only.",
    "opt_t_power_throttle": "Disable Power Throttling",
    "opt_d_power_throttle": "Stops Windows from throttling background apps to save power. Reduces battery "
                            "life on laptops.",
    "opt_t_game_mode": "Windows Game Mode",
    "opt_d_game_mode": "Prioritizes the game and keeps Windows from installing updates or drivers while you play.",
    "opt_t_game_dvr": "Disable background recording (Xbox Game Bar)",
    "opt_d_game_dvr": "Stops background video capture, which uses CPU, GPU and disk while gaming.",
    "opt_t_hags": "Hardware-accelerated GPU scheduling (HAGS)",
    "opt_d_hags": "On recent GPUs it can lower latency; on some setups it makes things worse. Needs a "
                  "reboot: if you notice problems, untick it.",
    "opt_t_mouse_accel": "Disable pointer precision (mouse acceleration)",
    "opt_d_mouse_accel": "1:1 mouse movement, useful in aiming games. Requires signing out of Windows.",
    "opt_t_transparency": "Disable Windows transparency",
    "opt_d_transparency": "Lightens the desktop, especially on integrated GPUs.",
    "opt_t_animations": "Disable window and taskbar animations",
    "opt_d_animations": "More responsive windows. Requires signing out of Windows.",
    "opt_startup_empty": "No startup apps found.",
    "opt_startup_note": "Disabling an app does not uninstall it: you can turn it back on here at any time. "
                        "Keep antivirus and drivers enabled.",
    "opt_startup_more": "... and more: ",
    "opt_clean_temp": "Clean temporary files",
    "opt_clean_temp_d": "Deletes temporary files older than 24 hours (user Temp folder and, if admin, the "
                        "Windows one).",
    "opt_clean_recycle": "Empty recycle bin", "opt_clean_recycle_d": "Permanently deletes files in the recycle bin.",
    "opt_clean_dns": "Flush DNS cache",
    "opt_clean_dns_d": "Helps if some sites fail to load after a network change; the cache rebuilds itself.",
    "opt_clean_ram": "Free RAM",
    "opt_clean_ram_d": "Asks processes to release unused memory. The effect is temporary: Windows already "
                       "manages RAM on its own.",
    "opt_freed": "freed", "opt_done": "Done.", "opt_working": "Working...",
    "opt_recycle_confirm": "Permanently empty the recycle bin?",
    "opt_need_admin": "This setting requires running PowerControl as administrator.",
    "opt_confirm_med": "This setting's effect depends on your PC. Apply it anyway? You can undo it by "
                       "unticking it.",
    "opt_reboot": "Restart the PC for the change to take effect.",
    "opt_logout": "Sign out and back in to Windows for the change to take effect.",
    "opt_err": "Error: ",
    "opt_auto_confirm": "These optimizations will be applied:",
    "opt_auto_already": "Already on:", "opt_auto_skipped": "Skipped:",
    "opt_auto_none": "All automatic optimizations are already active.",
    "opt_auto_ask": "Original values are saved first. Continue?",
    "opt_report": "Optimization complete", "opt_r_ok": "Applied", "opt_r_fail": "Failed",
    "opt_r_batt": "the PC is on battery", "opt_r_admin": "administrator required",
    "opt_r_temp": "Temporary files deleted",
    "opt_restore_confirm": "Restore every setting changed by PowerControl to its original value?",
    "opt_restore_done": "Original settings restored.",
    "opt_restore_none": "Nothing to restore.",
})

# ---- 3.4: nuova interfaccia
TR["it"].update({
    "app_sub": "MONITOR  //  OTTIMIZZAZIONE  //  OVERCLOCK",
    "nav_settings": "Impostazioni", "nav_g_monitor": "MONITOR", "nav_g_tools": "STRUMENTI", "nav_g_app": "PROGRAMMA",
    "admin_howto": "Chiudi PowerControl, fai clic destro sul programma e scegli 'Esegui come amministratore'.",
    "pt_dash": "Panoramica", "ps_dash": "Lo stato del tuo PC in tempo reale",
    "pt_cpu": "Processore", "ps_cpu": "Carico, frequenza, temperature e core",
    "pt_gpu": "Scheda video", "ps_gpu": "Carico, VRAM, clock, potenza e temperature",
    "pt_ram": "Memoria", "ps_ram": "RAM, file di paging e processi piu' pesanti",
    "pt_io": "Dischi e rete", "ps_io": "Spazio, velocita' di lettura / scrittura e traffico",
    "pt_fps": "Gioco / FPS", "ps_fps": "FPS, 1% low e frame time in gioco",
    "pt_sens": "Sensori", "ps_sens": "Tutti i sensori con minimo, massimo e media",
    "pt_opt": "Ottimizzazione", "ps_opt": "Rendi Windows piu' veloce in modo sicuro e reversibile",
    "pt_oc": "Overclock", "ps_oc": "Clock, potenza e ventole della GPU",
    "pt_settings": "Impostazioni", "ps_settings": "Allarmi, overlay, avvio e informazioni",
    "hl_ok": "Sistema in ottima salute", "hl_ok_s": "Temperature e carichi nella norma.",
    "hl_warn": "Attenzione", "hl_bad": "Problema rilevato",
    "hl_cpu_hot": "CPU molto calda", "hl_cpu_warm": "CPU calda", "hl_gpu_hot": "GPU molto calda",
    "hl_gpu_warm": "GPU calda", "hl_ram_full": "RAM quasi piena", "hl_ram_high": "RAM molto usata",
    "hl_disk_full": "Disco quasi pieno", "hl_batt_low": "Batteria quasi scarica",
    "st_general": "Generali", "st_lang": "Lingua", "st_refresh": "Frequenza di aggiornamento",
    "st_alerts": "Allarmi temperatura", "st_cpu_warn": "Avviso temperatura CPU", "st_gpu_warn": "Avviso temperatura GPU",
    "st_beep": "Suono di avviso (ogni 30 secondi)",
    "st_overlay": "Overlay in gioco", "st_alpha": "Trasparenza",
    "st_ov_fps": "Mostra FPS", "st_ov_cpu": "Mostra CPU", "st_ov_gpu": "Mostra GPU", "st_ov_ram": "Mostra RAM",
    "st_system": "Sistema e dati", "st_autostart": "Avvia PowerControl con Windows",
    "st_autostart_d": "Aggiunge PowerControl all'avvio dell'utente corrente. Si disattiva da qui o da Gestione attivita'.",
    "st_autostart_confirm": "Avviare PowerControl automaticamente all'accesso a Windows?",
    "st_report": "Esporta report", "st_open_data": "Apri cartella dati", "st_open_log": "Apri log errori",
    "st_report_d": "Il report e' un file di testo con CPU, RAM, GPU, dischi e sensori: utile da allegare a una richiesta di aiuto.",
    "st_saved_report": "Report salvato in: ", "st_no_log": "Nessun errore registrato.",
    "st_tag": "Piu' controllo. Piu' risultati.",
    "st_license": "Open source, licenza MIT. L'overclock e le ottimizzazioni si usano a proprio rischio.",
})
TR["en"].update({
    "app_sub": "MONITOR  //  OPTIMIZATION  //  OVERCLOCK",
    "nav_settings": "Settings", "nav_g_monitor": "MONITOR", "nav_g_tools": "TOOLS", "nav_g_app": "APP",
    "admin_howto": "Close PowerControl, right-click the program and choose 'Run as administrator'.",
    "pt_dash": "Overview", "ps_dash": "Your PC's status in real time",
    "pt_cpu": "Processor", "ps_cpu": "Load, frequency, temperatures and cores",
    "pt_gpu": "Graphics card", "ps_gpu": "Load, VRAM, clocks, power and temperatures",
    "pt_ram": "Memory", "ps_ram": "RAM, page file and heaviest processes",
    "pt_io": "Storage & Network", "ps_io": "Space, read / write speed and traffic",
    "pt_fps": "Game / FPS", "ps_fps": "In-game FPS, 1% low and frame time",
    "pt_sens": "Sensors", "ps_sens": "Every sensor with min, max and average",
    "pt_opt": "Optimization", "ps_opt": "Make Windows faster, safely and reversibly",
    "pt_oc": "Overclock", "ps_oc": "GPU clocks, power and fans",
    "pt_settings": "Settings", "ps_settings": "Alerts, overlay, startup and about",
    "hl_ok": "System in great shape", "hl_ok_s": "Temperatures and loads are normal.",
    "hl_warn": "Attention", "hl_bad": "Problem detected",
    "hl_cpu_hot": "CPU running very hot", "hl_cpu_warm": "CPU running warm", "hl_gpu_hot": "GPU running very hot",
    "hl_gpu_warm": "GPU running warm", "hl_ram_full": "RAM almost full", "hl_ram_high": "RAM heavily used",
    "hl_disk_full": "Drive almost full", "hl_batt_low": "Battery almost empty",
    "st_general": "General", "st_lang": "Language", "st_refresh": "Refresh rate",
    "st_alerts": "Temperature alerts", "st_cpu_warn": "CPU temperature warning", "st_gpu_warn": "GPU temperature warning",
    "st_beep": "Warning sound (every 30 seconds)",
    "st_overlay": "In-game overlay", "st_alpha": "Opacity",
    "st_ov_fps": "Show FPS", "st_ov_cpu": "Show CPU", "st_ov_gpu": "Show GPU", "st_ov_ram": "Show RAM",
    "st_system": "System and data", "st_autostart": "Start PowerControl with Windows",
    "st_autostart_d": "Adds PowerControl to the current user's startup. Turn it off here or in Task Manager.",
    "st_autostart_confirm": "Start PowerControl automatically when you sign in to Windows?",
    "st_report": "Export report", "st_open_data": "Open data folder", "st_open_log": "Open error log",
    "st_report_d": "The report is a text file with CPU, RAM, GPU, drives and sensors: handy to attach to a support request.",
    "st_saved_report": "Report saved to: ", "st_no_log": "No errors logged.",
    "st_tag": "More control. More results.",
    "st_license": "Open source, MIT license. Overclocking and optimizations are used at your own risk.",
})

LANG = "it"
REG = []  # (widget, key): widget di testo da ritradurre al cambio lingua


def t(key):
    return TR[LANG].get(key) or TR["en"].get(key, key)


def lbl(parent, key, **kw):
    kw.setdefault("bg", parent.cget("bg"))
    kw.setdefault("fg", C["text"])
    kw.setdefault("font", F_SMALL)
    w = tk.Label(parent, text=t(key), **kw)
    REG.append((w, key))
    return w


def retranslate():
    for w, key in list(REG):
        try:
            if hasattr(w, "retext"):
                w.retext()
            else:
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


def _wmi_query(namespace, wql):
    """Query WMI di sola lettura tramite COM (win32com.client se disponibile, senza avviare powershell.exe)."""
    if not IS_WIN:
        return []
    try:
        import win32com.client  # type: ignore
        svc = win32com.client.GetObject(f"winmgmts:{namespace}")
        return list(svc.ExecQuery(wql))
    except Exception:  # noqa: BLE001
        return []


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


def frange(st, suf=""):
    """(min, max, media) -> 'min/max/media' oppure n/d."""
    if not st:
        return t("none")
    return f"{st[0]:.0f}/{st[1]:.0f}/{st[2]:.0f}{suf}"


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def save_settings(s):
    tmp = SETTINGS_FILE + ".tmp"
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:   # scrittura atomica: niente file a meta' se si chiude di colpo
            json.dump(s, f, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    except OSError:
        pass


def log_exc(text=None):
    """Scrive l'errore corrente in powercontrol_error.log (con --windowed la console non esiste)."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + APP_VERSION + "\n" + (text or traceback.format_exc()) + "\n")
    except OSError:
        pass


def resource_path(name):
    for base in (getattr(sys, "_MEIPASS", None), BASE, os.path.join(BASE, "assets")):
        if base and os.path.isfile(os.path.join(base, name)):
            return os.path.join(base, name)
    return None


# logo (PNG con sfondo trasparente, incorporato)
LOGO_B64_48 = (
    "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"
)
LOGO_B64_128 = (
    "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"
)


_LOGO_CACHE = {}


def logo_image(size=48):
    """Logo PowerControl (PNG trasparente incorporato). size: 48 o 128 (px). None se non disponibile."""
    try:
        if size not in _LOGO_CACHE:
            key = LOGO_B64_128 if size > 48 else LOGO_B64_48
            _LOGO_CACHE[size] = tk.PhotoImage(data=key)
        return _LOGO_CACHE[size]
    except tk.TclError:
        return None


def logo_scaled(size):
    """Logo ridimensionato con numeri interi (zoom/subsample) per mostrarlo a ~size px."""
    img = logo_image(128 if size > 64 else 48)
    if img is None:
        return None
    base = img.width()
    if size >= base:
        return img
    k = max(1, round(base / size))
    return img.subsample(k, k)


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


class Stats:
    """Minimo / massimo / media di ogni grandezza dall'avvio (o dall'ultimo azzeramento)."""

    def __init__(self):
        self.d, self.lock = {}, threading.Lock()

    def add(self, key, v):
        if v is None:
            return
        with self.lock:
            e = self.d.get(key)
            if e is None:
                self.d[key] = [v, v, v, 1]
            else:
                e[0], e[1], e[2], e[3] = min(e[0], v), max(e[1], v), e[2] + v, e[3] + 1

    def export(self):
        with self.lock:
            return {k: (e[0], e[1], e[2] / e[3]) for k, e in self.d.items()}

    def reset(self):
        with self.lock:
            self.d.clear()


# ------------------------------------------------------------------ lettura hardware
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


def gpu_names_registry():
    """Nomi delle schede video dal registro (nessun processo esterno)."""
    names = []
    if not IS_WIN:
        return names
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11cd-be10-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sk:
                        d = str(winreg.QueryValueEx(sk, "DriverDesc")[0]).strip()
                        if d and d not in names:
                            names.append(d)
                except OSError:
                    continue
    except OSError:
        pass
    return names


def gpu_names():
    names = gpu_names_registry()
    if names:
        return names
    rows = _wmi_query("root/cimv2", "SELECT Name FROM Win32_VideoController")
    return [str(getattr(r, "Name", "")).strip() for r in rows if getattr(r, "Name", "")]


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


_NVR = {"obj": None, "bad": False}


def nvidia_info():
    """Metriche GPU NVIDIA: prima direttamente da NVML, altrimenti con nvidia-smi."""
    if IS_WIN and not _NVR["bad"]:
        try:
            if _NVR["obj"] is None:
                _NVR["obj"] = NvmlReader()
            r = _NVR["obj"].read()
            if r:
                return r
        except Exception:  # noqa: BLE001
            pass
        _NVR["bad"] = True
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
            "fan_rpm": None, "driver": v[10], "hotspot": None, "memjunc": None, "eng": None}


def _build_adapters(eng_items, mem_items):
    """[(nome istanza, %)] e [(nome istanza, byte)] -> {luid: {util, vram, eng}}."""
    eng = {}
    for name, util in eng_items:
        a, b = LUID_RE.search(name or ""), ENG_RE.search(name or "")
        if a and b:
            slot = eng.setdefault(a.group(1).lower(), {})
            k = b.group(1).lower()
            slot[k] = slot.get(k, 0.0) + (util or 0.0)
    ad = {k: {"util": min(100.0, max(v.values())), "vram": 0.0,
              "eng": {n: min(100.0, x) for n, x in v.items()}} for k, v in eng.items()}
    for name, used in mem_items:
        a = LUID_RE.search(name or "")
        if a:
            ad.setdefault(a.group(1).lower(), {"util": 0.0, "vram": 0.0, "eng": {}})["vram"] = used or 0.0
    return ad


class _PdhFmt(ctypes.Structure):  # PDH_FMT_COUNTERVALUE (formato double)
    _fields_ = [("CStatus", ctypes.c_ulong), ("value", ctypes.c_double)]


class _PdhItem(ctypes.Structure):  # PDH_FMT_COUNTERVALUE_ITEM_W
    _fields_ = [("szName", ctypes.c_wchar_p), ("fmt", _PdhFmt)]


class PdhGpu:
    """Contatori prestazioni GPU di Windows via pdh.dll (nomi inglesi, qualsiasi lingua, nessun
    processo esterno). Genera un'eccezione se non disponibili: il chiamante usa il fallback."""
    MORE_DATA = 0x800007D2

    def __init__(self):
        self.lib = ctypes.WinDLL("pdh.dll")
        for fn in ("PdhOpenQueryW", "PdhAddEnglishCounterW", "PdhCollectQueryData",
                   "PdhGetFormattedCounterArrayW", "PdhCloseQuery"):
            getattr(self.lib, fn).restype = ctypes.c_ulong
        self.q, self.he, self.hm = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        if self.lib.PdhOpenQueryW(None, 0, ctypes.byref(self.q)) != 0:
            raise OSError("PdhOpenQuery")
        if self.lib.PdhAddEnglishCounterW(self.q, r"\GPU Engine(*)\Utilization Percentage", 0,
                                          ctypes.byref(self.he)) != 0 or \
           self.lib.PdhAddEnglishCounterW(self.q, r"\GPU Adapter Memory(*)\Dedicated Usage", 0,
                                          ctypes.byref(self.hm)) != 0:
            self.close()
            raise OSError("GPU counters not available")
        self.lib.PdhCollectQueryData(self.q)

    def close(self):
        try:
            self.lib.PdhCloseQuery(self.q)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def parse_items(buf, count):
        items = (_PdhItem * count).from_buffer(buf)
        return [(it.szName or "", it.fmt.value) for it in items if it.fmt.CStatus <= 1]

    def _array(self, handle):
        size, cnt = ctypes.c_ulong(0), ctypes.c_ulong(0)
        rc = self.lib.PdhGetFormattedCounterArrayW(handle, 0x200, ctypes.byref(size), ctypes.byref(cnt), None)
        if rc != self.MORE_DATA or not size.value:
            return []
        buf = ctypes.create_string_buffer(size.value)
        rc = self.lib.PdhGetFormattedCounterArrayW(handle, 0x200, ctypes.byref(size), ctypes.byref(cnt), buf)
        return self.parse_items(buf, cnt.value) if rc == 0 and cnt.value else []

    def read(self):
        if self.lib.PdhCollectQueryData(self.q) != 0:
            return None
        return _build_adapters(self._array(self.he), self._array(self.hm))


_PDH = {"obj": None, "bad": False, "empty": 0}


def read_gpu_counters():
    """Utilizzo (totale e per motore) e VRAM per adattatore. Prima le API Windows (pdh.dll),
    se non funzionano il vecchio metodo via PowerShell/WMI."""
    if IS_WIN and not _PDH["bad"]:
        try:
            if _PDH["obj"] is None:
                _PDH["obj"] = PdhGpu()
            r = _PDH["obj"].read()
            if r is not None:
                _PDH["empty"] = 0 if r else _PDH["empty"] + 1
                if r or _PDH["empty"] < 6:   # i primi campioni dei contatori a tasso sono vuoti
                    return r
        except Exception:  # noqa: BLE001
            pass
        _PDH["bad"] = True
        if _PDH["obj"]:
            _PDH["obj"].close()
    eng_rows = _wmi_query("root/cimv2",
                          "SELECT Name, UtilizationPercentage FROM Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine")
    mem_rows = _wmi_query("root/cimv2",
                          "SELECT Name, DedicatedUsage FROM Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory")
    if not eng_rows and not mem_rows:
        return None
    return _build_adapters(
        [(getattr(e, "Name", None), num(getattr(e, "UtilizationPercentage", None))) for e in eng_rows],
        [(getattr(m, "Name", None), num(getattr(m, "DedicatedUsage", None))) for m in mem_rows],
    )


def match_nv_luid(adapters, nv_used_mb):
    """Adattatore piu' simile alla GPU NVIDIA (VRAM usata piu' vicina)."""
    if not adapters:
        return None
    if nv_used_mb is None:
        return max(adapters.items(), key=lambda kv: (kv[1]["vram"], kv[1]["util"]))[0]
    return min(adapters.items(), key=lambda kv: abs(kv[1]["vram"] / 1048576 - nv_used_mb))[0]


def pick_luid(adapters, used):
    items = [(k, v) for k, v in adapters.items() if k not in used]
    if not items:
        return None
    return max(items, key=lambda kv: (kv[1]["vram"], kv[1]["util"]))[0]


ENG_LABEL = {"3d": "3D", "compute": "Compute", "copy": "Copy", "videodecode": "Decode",
             "videoencode": "Encode", "videoprocessing": "VideoProc", "vr": "VR", "security": "Sec"}


def fmt_engines(eng):
    if not eng:
        return t("none")
    top = sorted(((ENG_LABEL.get(k, k), v) for k, v in eng.items() if v >= 1), key=lambda x: -x[1])[:4]
    return "  ".join(f"{n} {v:.0f}%" for n, v in top) if top else "idle"


# ---- sensori LibreHardwareMonitor
GROUPS = (("CPU", ("/intelcpu", "/amdcpu")),
          ("GPU", ("/gpu-nvidia", "/gpu-amd", "/gpu-intel", "/nvidiagpu", "/atigpu")),
          ("Memory", ("/ram", "/memory", "/vram")),
          ("Mainboard", ("/lpc", "/motherboard", "/mainboard", "/ec")),
          ("Storage", ("/nvme", "/hdd", "/ssd", "/storage")),
          ("Network", ("/nic",)), ("Battery", ("/battery",)))
GROUP_ORDER = [g for g, _ in GROUPS] + ["Other"]
UNITS = {"temperature": " C", "load": " %", "clock": " MHz", "power": " W", "fan": " RPM",
         "voltage": " V", "control": " %", "level": " %", "data": " GB", "smalldata": " MB",
         "throughput": " B/s", "frequency": " Hz", "current": " A", "noise": " dBA"}


def sensor_group(ident):
    for g, pref in GROUPS:
        if ident.startswith(pref):
            return g
    return "Other"


def fmt_sensor(typ, v):
    if v is None:
        return t("none")
    dec = 2 if typ in ("voltage", "current", "data") else 1 if typ in ("temperature", "power") else 0
    return f"{v:.{dec}f}{UNITS.get(typ, '')}"


def parse_sensors(items):
    r = {"all": [], "fans": []}
    cpu_t, core_t, clocks, mobo, disk = [], {}, [], [], []
    for s in items:
        ident = (s.get("Identifier") or "").lower()
        typ = (s.get("SensorType") or "").lower()
        name = s.get("Name") or ""
        ln = name.lower()
        val = num(s.get("Value"))
        if val is None:
            continue
        group = sensor_group(ident)
        r["all"].append((group, name, typ, val, ident))
        if typ == "fan":
            r["fans"].append((name, val))
        if group == "CPU":
            if typ == "temperature" and "distance" not in ln:
                m = CORE_RE.search(ln)
                if m and "max" not in ln and "average" not in ln:
                    core_t[int(m.group(1)) - 1] = val
                cpu_t.append((ln, val))
            elif typ == "power" and "package" in ln:
                r["cpu_power"] = val
            elif typ == "clock" and "core #" in ln:
                clocks.append(val)
            continue
        if group == "Mainboard" and typ == "temperature" and 0 < val < 150:
            mobo.append(val)
        if group == "Storage" and typ == "temperature" and 0 < val < 150:
            disk.append(val)
        vend = ("amd" if ("gpu-amd" in ident or "atigpu" in ident) else
                "nvidia" if ("gpu-nvidia" in ident or "nvidiagpu" in ident) else
                "intel" if "gpu-intel" in ident else None)
        if not vend:
            continue
        g = r.setdefault("gpu_" + vend, {})
        if typ == "temperature":
            if "hot" in ln and "spot" in ln:
                g["hotspot"] = val
            elif "junction" in ln or "memory" in ln:
                g["memjunc"] = val
            elif "core" in ln or "temp" not in g:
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
        elif typ == "control" and "fan" in ln:
            g["fan"] = val
        elif typ == "smalldata" and "memory used" in ln:
            g["vram_used"] = val
        elif typ == "data" and "memory used" in ln:
            g["vram_used"] = val * 1024
    if cpu_t:
        pref = [v for n, v in cpu_t if any(k in n for k in ("package", "tdie", "tctl", "cpu"))]
        r["cpu_temp"] = max(pref) if pref else max(v for _, v in cpu_t)
    if core_t:
        r["core_temps"] = [core_t[k] for k in sorted(core_t)]
    if clocks:
        r["cpu_clock"], r["cpu_clock_max"] = sum(clocks) / len(clocks), max(clocks)
    if mobo:
        r["mobo_temp"] = max(mobo)
    if disk:
        r["disk_temp"] = max(disk)
    r["all"].sort(key=lambda x: (GROUP_ORDER.index(x[0]), x[2], x[1]))
    return r


def lhm_running():
    """True se LibreHardwareMonitor / OpenHardwareMonitor e' in esecuzione (evita PowerShell inutili)."""
    try:
        return any((p.info["name"] or "").lower().startswith(("librehardwaremonitor", "openhardwaremonitor"))
                   for p in psutil.process_iter(["name"]))
    except Exception:  # noqa: BLE001
        return True


def read_lhm():
    for ns in ("root/LibreHardwareMonitor", "root/OpenHardwareMonitor"):
        rows = _wmi_query(ns, "SELECT Name, SensorType, Value, Identifier FROM Sensor")
        if rows:
            data = [{"Name": getattr(r, "Name", None),
                     "SensorType": getattr(r, "SensorType", None),
                     "Value": getattr(r, "Value", None),
                     "Identifier": getattr(r, "Identifier", None)} for r in rows]
            parsed = parse_sensors(data)
            if parsed["all"]:
                return parsed
    return {}


def read_acpi_temp():
    rows = _wmi_query("root/wmi", "SELECT CurrentTemperature FROM MSAcpi_ThermalZoneTemperature")
    vals = []
    for r in rows:
        raw = num(getattr(r, "CurrentTemperature", None))
        if raw is not None:
            c = round((raw / 10.0) - 273.15, 1)
            if 0 < c < 120:
                vals.append(c)
    return max(vals) if vals else None


# ------------------------------------------------------------------ overclock (NVIDIA NVML)
class Nvml:
    """Wrapper minimale di nvml.dll (installata col driver NVIDIA).
    Tutti i metodi 'set_*' restituiscono "" se riusciti, altrimenti il testo dell'errore."""

    vendor, label, software_fan, needs_admin = "nvidia", "NVIDIA NVML", True, True
    power_unit, core_limits, mem_limits, gpu_name = "W", (-200, 300), (-500, 1000), ""

    PATHS = (r"C:\Windows\System32\nvml.dll",
             r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll", "nvml.dll")

    def __init__(self):
        self.lib, self.h, self.fans, self.err, self.ready = None, None, 0, "", False

    def load(self):
        if not IS_WIN:
            self.err = "Windows only"
            return False
        for p in self.PATHS:
            try:
                self.lib = ctypes.CDLL(p)
                break
            except OSError:
                self.lib = None
        if self.lib is None:
            self.err = "nvml.dll not found"
            return False
        try:
            self.lib.nvmlErrorString.restype = ctypes.c_char_p
            if self.lib.nvmlInit_v2() != 0:
                raise OSError("nvmlInit failed")
            h = ctypes.c_void_p()
            if self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) != 0:
                raise OSError("no NVIDIA device")
            self.h = h
            n = ctypes.c_uint()
            f = getattr(self.lib, "nvmlDeviceGetNumFans", None)
            if f and f(self.h, ctypes.byref(n)) == 0:
                self.fans = n.value
        except Exception as e:  # noqa: BLE001
            self.err = str(e)
            return False
        self.ready = True
        return True

    def _do(self, name, *args):
        f = getattr(self.lib, name, None) if self.lib else None
        if f is None:
            return "unsupported by driver/GPU (" + name + ")"
        try:
            rc = f(self.h, *args)
        except Exception as e:  # noqa: BLE001
            return str(e)
        if rc == 0:
            return ""
        try:
            msg = self.lib.nvmlErrorString(rc).decode(errors="replace")
        except Exception:  # noqa: BLE001
            msg = f"NVML error {rc}"
        return msg + (" - run as administrator" if rc == 4 else "")

    def power_range(self):
        """dict(min,max,default,cur) in watt oppure None."""
        if not self.ready:
            return None
        lo, hi, df, cur = (ctypes.c_uint() for _ in range(4))
        try:
            if self._do("nvmlDeviceGetPowerManagementLimitConstraints", ctypes.byref(lo), ctypes.byref(hi)):
                return None
            self._do("nvmlDeviceGetPowerManagementDefaultLimit", ctypes.byref(df))
            self._do("nvmlDeviceGetPowerManagementLimit", ctypes.byref(cur))
        except Exception:  # noqa: BLE001
            return None
        return {"min": lo.value // 1000, "max": hi.value // 1000,
                "default": (df.value or cur.value) // 1000, "cur": cur.value // 1000}

    def set_power(self, watt):
        return self._do("nvmlDeviceSetPowerManagementLimit", ctypes.c_uint(int(watt * 1000)))

    def set_core_offset(self, mhz):
        return self._do("nvmlDeviceSetGpcClkVfOffset", ctypes.c_int(int(mhz)))

    def set_mem_offset(self, mhz):
        return self._do("nvmlDeviceSetMemClkVfOffset", ctypes.c_int(int(mhz)))

    def set_fan(self, pct):
        pct = int(clamp(pct, 30, 100))
        for i in range(max(1, self.fans)):
            err = self._do("nvmlDeviceSetFanSpeed_v2", ctypes.c_uint(i), ctypes.c_uint(pct))
            if err:
                return err
        return ""

    def fan_auto(self):
        for i in range(max(1, self.fans)):
            err = self._do("nvmlDeviceSetDefaultFanSpeed_v2", ctypes.c_uint(i))
            if err:
                return err
        return ""

    def reset_all(self):
        """Valori di fabbrica: offset a 0, potenza di default, ventole al driver."""
        rng = self.power_range()
        errs = [self.set_core_offset(0), self.set_mem_offset(0), self.fan_auto()]
        if rng:
            errs.append(self.set_power(rng["default"]))
        return [e for e in errs if e]

    def emergency(self):
        self.set_fan(100)
        self.set_core_offset(0)
        self.set_mem_offset(0)


class _NvUtil(ctypes.Structure):  # nvmlUtilization_t
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _NvMem(ctypes.Structure):  # nvmlMemory_t
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class NvmlReader:
    """Lettura delle metriche della GPU NVIDIA direttamente da nvml.dll (senza avviare nvidia-smi).
    Genera un'eccezione se non disponibile: il chiamante usa il vecchio metodo."""

    def __init__(self):
        self.lib = None
        for p in Nvml.PATHS:
            try:
                self.lib = ctypes.CDLL(p)
                break
            except OSError:
                self.lib = None
        if self.lib is None:
            raise OSError("nvml.dll not found")
        if self.lib.nvmlInit_v2() != 0:
            raise OSError("nvmlInit failed")
        h = ctypes.c_void_p()
        if self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) != 0:
            raise OSError("no NVIDIA device")
        self.h = h
        self.name = self._text("nvmlDeviceGetName", 96) or "NVIDIA GPU"
        self.driver = self._text("nvmlSystemGetDriverVersion", 80, dev=False)

    def _text(self, fn, size, dev=True):
        f = getattr(self.lib, fn, None)
        if not f:
            return None
        buf = ctypes.create_string_buffer(size)
        rc = f(self.h, buf, size) if dev else f(buf, size)
        return buf.value.decode(errors="replace") if rc == 0 else None

    def _u(self, fn, *pre):
        f = getattr(self.lib, fn, None)
        if not f:
            return None
        v = ctypes.c_uint()
        try:
            return v.value if f(self.h, *pre, ctypes.byref(v)) == 0 else None
        except Exception:  # noqa: BLE001
            return None

    def read(self):
        temp = self._u("nvmlDeviceGetTemperature", ctypes.c_int(0))
        util = _NvUtil()
        ok_util = self.lib.nvmlDeviceGetUtilizationRates(self.h, ctypes.byref(util)) == 0
        mem = _NvMem()
        ok_mem = self.lib.nvmlDeviceGetMemoryInfo(self.h, ctypes.byref(mem)) == 0
        if temp is None and not ok_util:
            return None
        pw, lim = self._u("nvmlDeviceGetPowerUsage"), self._u("nvmlDeviceGetEnforcedPowerLimit")
        core, mclk = self._u("nvmlDeviceGetClockInfo", ctypes.c_int(0)), self._u("nvmlDeviceGetClockInfo", ctypes.c_int(2))
        fan = self._u("nvmlDeviceGetFanSpeed")
        return {"name": self.name, "vendor": "nvidia", "temp": None if temp is None else float(temp),
                "util": float(util.gpu) if ok_util else None,
                "core": None if core is None else float(core), "mem": None if mclk is None else float(mclk),
                "power": None if pw is None else pw / 1000.0, "limit": None if lim is None else lim / 1000.0,
                "vram_used": mem.used / 1048576.0 if ok_mem else None,
                "vram_total": mem.total / 1048576.0 if ok_mem else None,
                "fan": None if fan is None else float(fan), "fan_rpm": None, "driver": self.driver,
                "hotspot": None, "memjunc": None, "eng": None}


class FanCurve:
    def __init__(self, points=None):
        pts = sorted((int(a), int(b)) for a, b in (points or DEFAULT_CURVE))
        out, top = [], 0
        for tp, pc in pts:  # la velocita' non puo' mai diminuire all'aumentare della temperatura
            top = max(top, int(clamp(pc, 30, 100)))
            out.append((tp, top))
        self.points = out

    def target(self, temp):
        p = self.points
        if temp <= p[0][0]:
            return p[0][1]
        for (t0, v0), (t1, v1) in zip(p, p[1:]):
            if temp <= t1:
                return v0 + (v1 - v0) * (temp - t0) / max(1, t1 - t0)
        return p[-1][1]


def safe_fan(temp, pct):
    """Minimi di sicurezza: anche in manuale la ventola non scende troppo se la GPU e' calda."""
    pct = int(clamp(pct, 30, 100))
    if temp >= 85:
        return 100
    if temp >= 75:
        return max(pct, 70)
    if temp >= 65:
        return max(pct, 40)
    return pct


# ------------------------------------------------------------------ overclock (AMD ADL, Overdrive8)
class _AdapterInfo(ctypes.Structure):  # AdapterInfo (adl_structures.h), ADL_MAX_PATH = 256
    _fields_ = [("iSize", ctypes.c_int), ("iAdapterIndex", ctypes.c_int), ("strUDID", ctypes.c_char * 256),
                ("iBusNumber", ctypes.c_int), ("iDeviceNumber", ctypes.c_int),
                ("iFunctionNumber", ctypes.c_int), ("iVendorID", ctypes.c_int),
                ("strAdapterName", ctypes.c_char * 256), ("strDisplayName", ctypes.c_char * 256),
                ("iPresent", ctypes.c_int), ("iExist", ctypes.c_int),
                ("strDriverPath", ctypes.c_char * 256), ("strDriverPathExt", ctypes.c_char * 256),
                ("strPNPString", ctypes.c_char * 256), ("iOSDisplayIndex", ctypes.c_int)]


class _OD8Init(ctypes.Structure):  # ADLOD8SingleInitSetting: featureID, minValue, maxValue, defaultValue
    _fields_ = [("featureID", ctypes.c_int), ("minValue", ctypes.c_int),
                ("maxValue", ctypes.c_int), ("defaultValue", ctypes.c_int)]


# indici di ADLOD8SettingId (adl_defines.h)
OD8_GFX_MAX, OD8_UCLK_MAX, OD8_POWER = 0, 8, 9
OD8_FAN_T = (19, 21, 23, 25, 27)   # OD8_FAN_CURVE_TEMPERATURE_1..5
OD8_FAN_S = (20, 22, 24, 26, 28)   # OD8_FAN_CURVE_SPEED_1..5
ADL_ERRORS = {-1: "generic error", -2: "ADL not initialised", -3: "invalid parameter",
              -4: "invalid parameter size", -8: "not supported", -9: "null pointer",
              -10: "adapter disabled", -20: "set incomplete (some values refused)",
              -23: "administrator rights required", -27: "GPU in use"}


class AmdOd8:
    """Overclock AMD Radeon (Vega / RDNA) tramite ADL Overdrive8 (atiadlxx.dll, installata dal driver).
    Stessa interfaccia di Nvml. La curva ventola viene scritta nel firmware della scheda."""

    vendor, label, software_fan, needs_admin = "amd", "AMD ADL Overdrive8", False, False
    power_unit = "%"

    def __init__(self):
        self.lib = self.ctx = self.idx = self._libc = self._cb = None
        self.err, self.ready, self.gpu_name, self.od_enabled = "", False, "", True
        self.core_limits, self.mem_limits, self.fans = (-200, 200), (-200, 200), 0
        self._init, self._caps = [], 0

    def load(self):
        if not IS_WIN:
            self.err = "Windows only"
            return False
        root = os.environ.get("SystemRoot", r"C:\Windows")
        for dll in (os.path.join(root, "System32", "atiadlxx.dll"), "atiadlxx.dll", "atiadlxy.dll"):
            try:
                self.lib = ctypes.CDLL(dll)
                break
            except OSError:
                self.lib = None
        if self.lib is None:
            self.err = "atiadlxx.dll not found (no AMD driver)"
            return False
        try:
            self._libc = ctypes.cdll.msvcrt
            self._libc.malloc.restype, self._libc.malloc.argtypes = ctypes.c_void_p, [ctypes.c_size_t]
            self._libc.free.argtypes = [ctypes.c_void_p]
            self._cb = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_int)(lambda size: self._libc.malloc(size))
            ctx = ctypes.c_void_p()
            rc = self.lib.ADL2_Main_Control_Create(self._cb, 1, ctypes.byref(ctx))
            if rc != 0:
                raise OSError("ADL init failed: " + self._msg(rc))
            self.ctx = ctx
            n = ctypes.c_int()
            self.lib.ADL2_Adapter_NumberOfAdapters_Get(ctx, ctypes.byref(n))
            if n.value <= 0:
                raise OSError("no AMD adapters")
            arr = (_AdapterInfo * n.value)()
            self.lib.ADL2_Adapter_AdapterInfo_Get(ctx, arr, ctypes.sizeof(arr))
            cands, seen = [], set()
            for a in arr:
                if a.iVendorID != 0x1002 or a.iBusNumber < 0 or a.iBusNumber in seen:
                    continue
                seen.add(a.iBusNumber)
                sup, en, ver = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
                if self.lib.ADL2_Overdrive_Caps(ctx, a.iAdapterIndex, ctypes.byref(sup), ctypes.byref(en),
                                                ctypes.byref(ver)) != 0:
                    continue
                if ver.value == 8 and sup.value:
                    name = a.strAdapterName.decode(errors="replace").strip("\x00 ")
                    cands.append(("graphics" in name.lower(), a.iAdapterIndex, name, bool(en.value)))
            if not cands:
                raise OSError("no Radeon with Overdrive8 (Vega/RDNA) found")
            cands.sort()  # le schede dedicate prima delle iGPU
            _, self.idx, self.gpu_name, self.od_enabled = cands[0]
            self._init, _cur, self._caps = self._read()
            g = self._get(OD8_GFX_MAX)
            if g:
                self.core_limits = (max(g[1] - g[3], -300), min(g[2] - g[3], 300))
            m = self._get(OD8_UCLK_MAX)
            if m:
                self.mem_limits = (max(m[1] - m[3], -300), min(m[2] - m[3], 500))
            self.fans = 1 if self._get(OD8_FAN_T[0]) else 0
        except Exception as e:  # noqa: BLE001
            self.err = str(e)
            self.close()
            return False
        self.ready = True
        return True

    def close(self):
        try:
            if self.lib and self.ctx:
                self.lib.ADL2_Main_Control_Destroy(self.ctx)
        except Exception:  # noqa: BLE001
            pass
        self.ctx = None

    @staticmethod
    def _msg(rc):
        return ADL_ERRORS.get(rc, f"ADL error {rc}")

    def _free(self, ptr):
        try:
            self._libc.free(ctypes.cast(ptr, ctypes.c_void_p).value)
        except Exception:  # noqa: BLE001
            pass

    def _read(self):
        """(tabella init [(featureID,min,max,default)], valori correnti, capabilities)."""
        caps, n = ctypes.c_int(), ctypes.c_int(128)
        ptr = ctypes.POINTER(_OD8Init)()
        rc = self.lib.ADL2_Overdrive8_Init_SettingX2_Get(self.ctx, self.idx, ctypes.byref(caps),
                                                         ctypes.byref(n), ctypes.byref(ptr))
        if rc != 0 or not ptr:
            raise OSError(self._msg(rc))
        k = n.value
        if not 0 < k <= 512:
            self._free(ptr)
            raise OSError("unexpected Overdrive8 table size")
        init = [(ptr[i].featureID, ptr[i].minValue, ptr[i].maxValue, ptr[i].defaultValue) for i in range(k)]
        self._free(ptr)
        n2, p2 = ctypes.c_int(128), ctypes.POINTER(ctypes.c_int)()
        rc = self.lib.ADL2_Overdrive8_Current_SettingX2_Get(self.ctx, self.idx, ctypes.byref(n2), ctypes.byref(p2))
        if rc != 0 or not p2:
            raise OSError(self._msg(rc))
        if not 0 < n2.value <= 512:
            self._free(p2)
            raise OSError("unexpected Overdrive8 table size")
        cur = [p2[i] for i in range(n2.value)]
        self._free(p2)
        return init, cur, caps.value

    def _get(self, i):
        """(featureID,min,max,default) se la funzione e' supportata dalla scheda, altrimenti None."""
        if i >= len(self._init):
            return None
        f = self._init[i]
        return f if f[0] and (self._caps & f[0]) and f[2] > f[1] else None

    def _write(self, changes):
        """changes: {indice: (valore, reset)}. Invia l'intera tabella con i valori correnti, come fa
        l'esempio ufficiale AMD, modificando solo le voci richieste. Restituisce "" o l'errore."""
        try:
            _i, cur, _c = self._read()
        except OSError as e:
            return str(e)
        n = len(cur)
        buf = (ctypes.c_int * (1 + 3 * n))()
        buf[0] = n
        for i in range(n):
            buf[1 + 3 * i], buf[2 + 3 * i], buf[3 + 3 * i] = 1, 0, cur[i]
        done = 0
        for i, (v, reset) in changes.items():
            if i < n and self._get(i):
                buf[2 + 3 * i], buf[3 + 3 * i] = (1 if reset else 0), int(v)
                done += 1
        if not done:
            return "not supported by this GPU/driver"
        out = (ctypes.c_int * (1 + n))()
        out[0] = n
        rc = self.lib.ADL2_Overdrive8_Setting_Set(self.ctx, self.idx, buf, out)
        return "" if rc >= 0 else self._msg(rc)

    def _current(self, i):
        try:
            cur = self._read()[1]
            return cur[i] if i < len(cur) else None
        except OSError:
            return None

    # ---- interfaccia comune
    def power_range(self):
        f = self._get(OD8_POWER)
        if not f:
            return None
        cur = self._current(OD8_POWER)
        return {"min": f[1], "max": f[2], "default": f[3], "cur": f[3] if cur is None else cur}

    def set_power(self, pct):
        f = self._get(OD8_POWER)
        if not f:
            return "not supported by this GPU/driver"
        v = int(clamp(pct, f[1], f[2]))
        return self._write({OD8_POWER: (v, v == f[3])})

    def _offset(self, idx, off):
        f = self._get(idx)
        if not f:
            return "not supported by this GPU/driver"
        return self._write({idx: (int(clamp(f[3] + off, f[1], f[2])), off == 0)})

    def set_core_offset(self, mhz):
        return self._offset(OD8_GFX_MAX, mhz)

    def set_mem_offset(self, mhz):
        return self._offset(OD8_UCLK_MAX, mhz)

    def _fan_changes(self, pts):
        ch, prev = {}, -1
        for k, (tp, sp) in enumerate(pts[:5]):
            ft, fs = self._get(OD8_FAN_T[k]), self._get(OD8_FAN_S[k])
            if not ft or not fs:
                return None
            tv = int(clamp(max(tp, prev + 1), ft[1], ft[2]))
            prev = tv
            ch[OD8_FAN_T[k]], ch[OD8_FAN_S[k]] = (tv, False), (int(clamp(sp, fs[1], fs[2])), False)
        return ch

    def apply_fan(self, mode, manual, points):
        """Scrive nella scheda una curva a 5 punti (manuale = curva piatta). Minimi di sicurezza
        come per NVIDIA e ultimo punto sempre al 100%: oltre l'ultima temperatura la scheda
        mantiene la velocita' dell'ultimo punto."""
        base = [(40, manual), (55, manual), (65, manual), (75, manual), (85, manual)] if mode == "manual" \
            else sorted((int(a), int(b)) for a, b in points)
        if len(base) < 5:
            return "fan curve needs 5 points"
        pts = [(tp, safe_fan(tp, sp)) for tp, sp in base[:5]]
        pts[-1] = (pts[-1][0], 100)
        ch = self._fan_changes(pts)
        return "fan curve not supported by this GPU/driver" if ch is None else self._write(ch)

    def _reset_changes(self, with_fan=True):
        idxs = (OD8_GFX_MAX, OD8_UCLK_MAX, OD8_POWER) + (OD8_FAN_T + OD8_FAN_S if with_fan else ())
        return {i: (self._get(i)[3], True) for i in idxs if self._get(i)}

    def fan_auto(self):
        ch = {i: v for i, v in self._reset_changes().items() if i in OD8_FAN_T + OD8_FAN_S}
        return self._write(ch) if ch else ""

    def reset_all(self):
        ch = self._reset_changes()
        err = self._write(ch) if ch else ""
        return [err] if err else []

    def emergency(self):
        ch = self._reset_changes(with_fan=False)
        fan = self._fan_changes([(40, 100), (55, 100), (65, 100), (75, 100), (85, 100)])
        if fan:
            ch.update(fan)
        if ch:
            self._write(ch)


def set_cpu_max_state(pct):
    """Limita lo stato massimo del processore nel piano energetico attivo (powercfg)."""
    errs = []
    for flag in ("/setacvalueindex", "/setdcvalueindex"):
        rc, out = sh(["powercfg", flag, "SCHEME_CURRENT", "SUB_PROCESSOR", "PROCTHROTTLEMAX", str(int(pct))])
        if rc != 0:
            errs.append(out)
    rc, out = sh(["powercfg", "/setactive", "SCHEME_CURRENT"])
    if rc != 0:
        errs.append(out)
    return " ".join(errs)


# ------------------------------------------------------------------ ottimizzazione di sistema (3.3)
# Tutte le modifiche sono reversibili: prima di cambiare un valore ne viene salvato l'originale in
# settings.json. Si usano solo powercfg, il registro (winreg) e API Windows: nessun PowerShell, nessun
# download, nessuna chiave di servizio/driver toccata.
HIGH_PERF = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"
BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
GUID_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
HEX_RE = re.compile(r"0x[0-9a-fA-F]{1,8}")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
REG_SZ, REG_BINARY, REG_DWORD = 1, 3, 4
KIND = {"dword": REG_DWORD, "sz": REG_SZ}
OPT_LOCK = threading.Lock()


def bg(widget, fn, cb):
    """Esegue fn in un thread e chiama cb(risultato | eccezione) nel thread dell'interfaccia."""
    box = []

    def work():
        try:
            box.append(fn())
        except Exception as e:  # noqa: BLE001
            log_exc()
            box.append(e)

    th = threading.Thread(target=work, daemon=True)
    th.start()

    def poll():
        if th.is_alive():
            widget.after(120, poll)
        else:
            cb(box[0] if box else None)

    widget.after(120, poll)


def on_battery():
    try:
        b = psutil.sensors_battery()
        return bool(b and not b.power_plugged)
    except Exception:  # noqa: BLE001
        return False


# ---- registro
def _hkey(name):
    import winreg
    return winreg.HKEY_CURRENT_USER if name == "HKCU" else winreg.HKEY_LOCAL_MACHINE


def reg_read(hive, path, name):
    """(esiste, valore, tipo)"""
    import winreg
    try:
        with winreg.OpenKey(_hkey(hive), path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            v, typ = winreg.QueryValueEx(k, name)
            return True, v, typ
    except OSError:
        return False, None, None


def reg_write(hive, path, name, value, typ):
    import winreg
    with winreg.CreateKeyEx(_hkey(hive), path, 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
        winreg.SetValueEx(k, name, 0, typ, value)


def reg_delete(hive, path, name):
    import winreg
    try:
        with winreg.OpenKey(_hkey(hive), path, 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass


def oserr(e):
    if isinstance(e, PermissionError):
        return t("opt_need_admin")
    return str(e)


# ---- powercfg
def pc_active():
    rc, out = sh(["powercfg", "/getactivescheme"], timeout=8)
    m = GUID_RE.search(out) if rc == 0 else None
    return m.group(0).lower() if m else None


def pc_set_active(guid):
    rc, out = sh(["powercfg", "/setactive", guid], timeout=8)
    return "" if rc == 0 else (out or "powercfg error")


def pc_ac(sub, setting):
    """Valore corrente (rete) di un'impostazione del piano attivo, oppure None."""
    rc, out = sh(["powercfg", "/query", "SCHEME_CURRENT", sub, setting], timeout=8)
    vals = HEX_RE.findall(out) if rc == 0 else []
    if len(vals) < 2:
        return None
    try:
        return int(vals[-2], 16)   # ultimi due valori: indice CA, indice CC
    except ValueError:
        return None


def pc_set_ac(sub, setting, value):
    rc, out = sh(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", sub, setting, str(int(value))], timeout=8)
    if rc != 0:
        return out or "powercfg error"
    return pc_set_active("SCHEME_CURRENT")


# ---- impostazioni
class Tweak:
    id = group = ""
    admin = reboot = logout = auto = False
    risk = "safe"

    def state(self):        # True = ottimizzata, False = no, None = non leggibile
        return None

    def snapshot(self):     # valori originali (serializzabili in JSON)
        return None

    def apply(self):        # "" se ok, altrimenti il testo dell'errore
        return ""

    def restore(self, snap):  # snap None = valori predefiniti di Windows
        return ""


class RegTweak(Tweak):
    """entries: (hive, percorso, nome, 'dword'|'sz', valore ottimizzato, valore predefinito|None=elimina)."""

    def __init__(self, id_, group, entries, admin=False, reboot=False, logout=False, auto=False, risk="safe"):
        self.id, self.group, self.entries = id_, group, entries
        self.admin, self.reboot, self.logout, self.auto, self.risk = admin, reboot, logout, auto, risk

    def state(self):
        if not IS_WIN:
            return None
        for h, path, name, kind, on, _off in self.entries:
            ok, v, _ = reg_read(h, path, name)
            if not ok or str(v) != str(on):
                return False
        return True

    def snapshot(self):
        return [list(reg_read(h, p, n)) for h, p, n, _k, _on, _off in self.entries]

    def apply(self):
        errs = []
        for h, path, name, kind, on, _off in self.entries:
            try:
                reg_write(h, path, name, on, KIND[kind])
            except OSError as e:
                errs.append(oserr(e))
        return "; ".join(dict.fromkeys(errs))

    def restore(self, snap):
        errs = []
        for i, (h, path, name, kind, _on, off) in enumerate(self.entries):
            try:
                if snap and i < len(snap):
                    existed, val, typ = snap[i]
                    if existed:
                        reg_write(h, path, name, val, typ)
                    else:
                        reg_delete(h, path, name)
                elif off is None:
                    reg_delete(h, path, name)
                else:
                    reg_write(h, path, name, off, KIND[kind])
            except OSError as e:
                errs.append(oserr(e))
        return "; ".join(dict.fromkeys(errs))


class PowerPlanTweak(Tweak):
    id, group, auto = "power_plan", "power", True

    def __init__(self, fast_plans):
        self.fast = fast_plans   # GUID dei piani ad alte prestazioni creati da PowerControl (lista in settings)

    def _is_fast(self, guid):
        return guid in (HIGH_PERF, ULTIMATE) or guid in self.fast

    def state(self):
        g = pc_active() if IS_WIN else None
        return None if g is None else self._is_fast(g)

    def snapshot(self):
        return {"guid": pc_active()}

    def apply(self):
        err = pc_set_active("SCHEME_MIN")
        if not err:
            return ""
        # su alcuni portatili il piano Prestazioni elevate non esiste: lo si crea copiandolo
        for src in (HIGH_PERF, ULTIMATE):
            rc, out = sh(["powercfg", "/duplicatescheme", src], timeout=8)
            m = GUID_RE.search(out) if rc == 0 else None
            if m:
                new = m.group(0).lower()
                err2 = pc_set_active(new)
                if not err2:
                    self.fast.append(new)
                    return ""
                err = err2
        return err

    def restore(self, snap):
        guid = (snap or {}).get("guid") or BALANCED
        err = pc_set_active(guid)
        return err if not err else (pc_set_active(BALANCED) if guid != BALANCED else err)


class PowercfgTweak(Tweak):
    """Impostazione del piano attivo, solo con alimentazione di rete."""

    def __init__(self, id_, sub, setting, on, off, auto=True):
        self.id, self.group, self.auto = id_, "power", auto
        self.sub, self.setting, self.on, self.off = sub, setting, on, off

    def state(self):
        v = pc_ac(self.sub, self.setting) if IS_WIN else None
        return None if v is None else v == self.on

    def snapshot(self):
        return {"ac": pc_ac(self.sub, self.setting)}

    def apply(self):
        return pc_set_ac(self.sub, self.setting, self.on)

    def restore(self, snap):
        v = (snap or {}).get("ac")
        return pc_set_ac(self.sub, self.setting, self.off if v is None else v)


def build_tweaks(fast_plans):
    D = "dword"
    return [
        PowerPlanTweak(fast_plans),
        PowercfgTweak("usb_suspend", "2a737441-1930-4402-8d77-b2bebba308a3",
                      "48e6b7a6-50f5-4782-a5d4-53bb8f07e226", 0, 1),
        PowercfgTweak("pcie_aspm", "501a4d13-42af-4429-9fd1-a8218c268e20",
                      "ee12f906-d277-404b-b6da-e5fa1a576df5", 0, 1),
        PowercfgTweak("disk_sleep", "0012ee47-9041-4b5d-9b77-535fba8b1442",
                      "6738e2c4-e8a5-4a42-b16a-e040e769756e", 0, 1200),
        RegTweak("power_throttle", "power",
                 [("HKLM", r"SYSTEM\CurrentControlSet\Control\Power\PowerThrottling", "PowerThrottlingOff",
                   D, 1, None)], admin=True, risk="med"),
        RegTweak("game_mode", "gaming",
                 [("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled", D, 1, None),
                  ("HKCU", r"Software\Microsoft\GameBar", "AllowAutoGameMode", D, 1, None)], auto=True),
        RegTweak("game_dvr", "gaming",
                 [("HKCU", r"System\GameConfigStore", "GameDVR_Enabled", D, 0, None),
                  ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", D, 0,
                   None)], auto=True),
        RegTweak("hags", "gaming",
                 [("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode", D, 2, None)],
                 admin=True, reboot=True, risk="med"),
        RegTweak("mouse_accel", "visual",
                 [("HKCU", r"Control Panel\Mouse", "MouseSpeed", "sz", "0", "1"),
                  ("HKCU", r"Control Panel\Mouse", "MouseThreshold1", "sz", "0", "6"),
                  ("HKCU", r"Control Panel\Mouse", "MouseThreshold2", "sz", "0", "10")], logout=True),
        RegTweak("transparency", "visual",
                 [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                   "EnableTransparency", D, 0, 1)]),
        RegTweak("animations", "visual",
                 [("HKCU", r"Control Panel\Desktop\WindowMetrics", "MinAnimate", "sz", "0", "1"),
                  ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
                   "TaskbarAnimations", D, 0, 1)], logout=True),
    ]


class OptEngine:
    """Applica / ripristina le impostazioni tenendo i valori originali in settings['opt']."""

    def __init__(self, settings):
        self.settings = settings
        o = settings.setdefault("opt", {})
        if not isinstance(o.get("backup"), dict):
            o["backup"] = {}
        if not isinstance(o.get("fast_plans"), list):
            o["fast_plans"] = []
        self.tweaks = build_tweaks(o["fast_plans"])
        self.by_id = {tw.id: tw for tw in self.tweaks}

    @property
    def backup(self):
        return self.settings["opt"]["backup"]

    def state(self, tw):
        try:
            return tw.state()
        except Exception:  # noqa: BLE001
            return None

    def apply(self, tw):
        created = False
        with OPT_LOCK:
            if tw.id not in self.backup:
                try:
                    self.backup[tw.id] = tw.snapshot()
                    created = True
                    save_settings(self.settings)
                except Exception as e:  # noqa: BLE001
                    return str(e)
        try:
            err = tw.apply()
        except Exception as e:  # noqa: BLE001
            err = oserr(e) if isinstance(e, OSError) else str(e)
        with OPT_LOCK:
            if err and created:
                self.backup.pop(tw.id, None)
            save_settings(self.settings)
        return err

    def revert(self, tw):
        try:
            err = tw.restore(self.backup.get(tw.id))
        except Exception as e:  # noqa: BLE001
            err = oserr(e) if isinstance(e, OSError) else str(e)
        if not err:
            with OPT_LOCK:
                self.backup.pop(tw.id, None)
                save_settings(self.settings)
        return err

    def restore_all(self):
        """Ripristina tutte le voci salvate. Restituisce (numero ripristinate, errori)."""
        done, errs = 0, []
        for tw in reversed(self.tweaks):
            if tw.id in self.backup:
                err = self.revert(tw)
                if err:
                    errs.append(f"{t('opt_t_' + tw.id)}: {err}")
                else:
                    done += 1
        return done, errs

    def auto_plan(self):
        """(da applicare, gia' attive, saltate[(impostazione, chiave motivo)])."""
        todo, already, skipped = [], [], []
        batt = on_battery()
        for tw in self.tweaks:
            if not tw.auto:
                continue
            if tw.id == "power_plan" and batt:
                skipped.append((tw, "opt_r_batt"))
            elif tw.admin and IS_WIN and not is_admin():
                skipped.append((tw, "opt_r_admin"))
            elif self.state(tw):
                already.append(tw)
            else:
                todo.append(tw)
        return todo, already, skipped

    def auto_run(self, todo):
        ok, fail = [], []
        for tw in todo:
            err = self.apply(tw)
            if err:
                fail.append((tw, err))
            else:
                ok.append(tw)
        try:
            freed = clean_temp()
        except Exception:  # noqa: BLE001
            freed = 0
        return {"ok": ok, "fail": fail, "freed": freed}


# ---- app all'avvio (come Gestione attivita': StartupApproved)
def startup_list():
    out = []
    if not IS_WIN:
        return out
    import winreg
    for hive in ("HKCU", "HKLM"):
        try:
            with winreg.OpenKey(_hkey(hive), RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                i = 0
                while True:
                    try:
                        name, val, _typ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    ok, b, _ = reg_read(hive, APPROVED_KEY, name)
                    off = ok and isinstance(b, (bytes, bytearray)) and len(b) > 0 and bool(b[0] & 1)
                    out.append({"hive": hive, "name": name, "cmd": str(val), "enabled": not off})
        except OSError:
            continue
    return out


def startup_set(hive, name, enabled):
    try:
        reg_write(hive, APPROVED_KEY, name, bytes([2 if enabled else 3]) + bytes(11), REG_BINARY)
    except OSError as e:
        return oserr(e)
    return ""


# ---- pulizia
def clean_temp():
    """Elimina i file temporanei piu' vecchi di 24 ore. Restituisce i byte liberati."""
    if not IS_WIN:
        return 0
    freed, cutoff = 0, time.time() - 86400
    dirs = [tempfile.gettempdir()]
    if is_admin():
        dirs.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp"))
    for base in dirs:
        if os.path.basename(os.path.normpath(base)).lower() not in ("temp", "tmp"):
            continue   # sicurezza: pulisce solo cartelle chiamate Temp
        for root, _dirs, files in os.walk(base, topdown=False):
            for f in files:
                p = os.path.join(root, f)
                try:
                    st = os.lstat(p)
                    if st.st_mtime < cutoff:
                        os.remove(p)
                        freed += st.st_size
                except OSError:
                    pass
            if os.path.normpath(root) != os.path.normpath(base):
                try:
                    os.rmdir(root)   # solo se vuota
                except OSError:
                    pass
    return freed


def empty_recycle():
    if not IS_WIN:
        return ""
    try:
        rc = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7) & 0xFFFFFFFF   # senza conferme/suoni
    except Exception as e:  # noqa: BLE001
        return str(e)
    return "" if rc in (0, 1, 0x8000FFFF) else f"0x{rc:08X}"   # 0x8000FFFF: cestino gia' vuoto


def flush_dns():
    rc, out = sh(["ipconfig", "/flushdns"], timeout=15)
    return "" if rc == 0 else out


def trim_ram():
    """Libera la memoria interna inutilizzata dell'applicazione (gc.collect).
    Restituisce (byte liberati, oggetti raccolti)."""
    import gc
    before = psutil.virtual_memory().available
    collected = gc.collect()
    return max(0, psutil.virtual_memory().available - before), collected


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
        self.stats = Stats()
        self.interval = 1.0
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
            self.rec_w.writerow(["time", "cpu_pct", "cpu_temp_c", "cpu_freq_mhz", "cpu_power_w", "ram_pct",
                                 "ram_used_gb", "gpu_name", "gpu_util_pct", "gpu_temp_c", "gpu_hotspot_c",
                                 "gpu_power_w", "gpu_fan_pct", "vram_used_mb", "fps"])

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
                                 c["power"], r["pct"], round(r["used"] / 2 ** 30, 2), g.get("name"),
                                 g.get("util"), g.get("temp"), g.get("hotspot"), g.get("power"),
                                 g.get("fan"), g.get("vram_used"), d["fps"].get("fps")])
            self.rec_f.flush()

    # ---- thread secondari (lenti)
    def _sensor_loop(self):
        acpi, last_acpi = None, 0.0
        while self.running:
            s = read_lhm() if (not IS_WIN or lhm_running()) else {}
            if s:
                s["source"] = "lhm"
                for _g, _n, _typ, val, ident in s["all"]:
                    if _typ != "temperature" or val > 0:
                        self.stats.add("s:" + ident, val)
            else:
                if IS_WIN and time.time() - last_acpi > 30:   # query ACPI rara: raramente disponibile
                    acpi, last_acpi = read_acpi_temp(), time.time()
                s = {"cpu_temp": acpi, "source": "acpi" if acpi else None, "all": [], "fans": []}
            self.sensors = s
            time.sleep(3 if s.get("source") == "lhm" else 5)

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
                "vram_total": vt / 1048576 if vt else None, "fan": s.get("fan"),
                "fan_rpm": s.get("fan_rpm"), "driver": None,
                "hotspot": s.get("hotspot"), "memjunc": s.get("memjunc"),
                "eng": a.get("eng") if a else None}

    def _build_gpus(self):
        nv = nvidia_info()
        names = [n for n in self.names if not re.search(r"basic display|remote|virtual|indirect|parsec", n, re.I)]
        gpus, used = [], set()
        if nv:
            s = self.sensors.get("gpu_nvidia", {})
            for k in ("hotspot", "memjunc"):
                nv[k] = s.get(k)
            if nv["fan_rpm"] is None:
                nv["fan_rpm"] = s.get("fan_rpm")
            luid = match_nv_luid(self.adapters, nv["vram_used"])
            if luid:
                used.add(luid)
                nv["eng"] = self.adapters[luid].get("eng")
            gpus.append(nv)
        others = [(n, vendor_of(n)) for n in names if nv is None or vendor_of(n) != "nvidia"]
        others.sort(key=lambda x: -self.vram_reg.get(x[0], 0))
        for n, v in others:
            luid = pick_luid(self.adapters, used)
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
                log_exc()
            n += 1
            time.sleep(max(0.1, self.interval - (time.time() - t0)))

    def _collect(self, n):
        now = time.time()
        d = {"t": now}
        cores = psutil.cpu_percent(percpu=True)
        pct = sum(cores) / len(cores) if cores else 0.0
        f = psutil.cpu_freq()
        sn = self.sensors
        # psutil su Windows spesso riporta la frequenza base: se disponibili usa i clock reali dei core
        freq = sn.get("cpu_clock") or (f.current if f else None)
        d["cpu"] = {"name": self.cpu_name, "pct": pct, "cores": cores,
                    "freq": freq, "fmax": sn.get("cpu_clock_max") or (f.max if f else None),
                    "phys": psutil.cpu_count(logical=False), "log": psutil.cpu_count(),
                    "temp": sn.get("cpu_temp"), "power": sn.get("cpu_power"),
                    "core_temps": sn.get("core_temps"),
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
        fg = foreground_process()
        d["fps"] = self.fps.stats(fg)
        d["fg"] = fg
        d["source"] = sn.get("source")
        d["sens"] = {"all": sn.get("all") or [], "fans": sn.get("fans") or [],
                     "mobo_temp": sn.get("mobo_temp"), "disk_temp": sn.get("disk_temp"),
                     "source": sn.get("source")}

        # min / max / media
        st = self.stats
        st.add("cpu_load", pct)
        st.add("ram", vm.percent)
        for key, v in (("cpu_temp", d["cpu"]["temp"]), ("cpu_power", d["cpu"]["power"])):
            if v:
                st.add(key, v)
        for i, g in enumerate(d["gpus"]):
            st.add(f"g{i}_util", g.get("util"))
            for key in ("temp", "hotspot", "memjunc", "power"):
                if g.get(key):
                    st.add(f"g{i}_{key}", g[key])
        d["stats"] = st.export()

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
            h[f"g{i}_hot"].append(g.get("hotspot") or 0)
            h[f"g{i}_vram"].append(100 * vu / vt if vt and vu is not None else 0)
        h["fps"].append(d["fps"]["fps"] or 0)
        h["ft"].append(d["fps"]["ft"] or 0)
        h["disk_r"].append(io["r"] / 1e6)
        h["disk_w"].append(io["w"] / 1e6)
        h["net_dn"].append(io["dn"] / 1e6)
        h["net_up"].append(io["up"] / 1e6)

        self._record(d)
        self.snapshot = (d, {k: list(v) for k, v in h.items()})

# ------------------------------------------------------------------ widget grafici (3.4)
def nice_ceil(x):
    if x <= 0:
        return 1.0
    e = 10 ** math.floor(math.log10(x))
    for m in (1, 2, 2.5, 5, 10):
        if x <= m * e:
            return m * e
    return 10 * e


def level_color(v, warn=60, crit=85):
    if v is None:
        return C["mute"]
    return C["cyan"] if v < warn else C["amber"] if v < crit else C["red"]


class RoundCard(tk.Canvas):
    """Scheda con angoli arrotondati: i contenuti vanno inseriti in self.body (self.b)."""

    def __init__(self, master, key=None, pad=14, radius=16, fill=None, stripe=None, title=True):
        super().__init__(master, bg=master.cget("bg"), highlightthickness=0, height=30)
        self.pad, self.r = pad, radius
        self.fill, self.stripe = fill or C["card"], stripe
        self.body = tk.Frame(self, bg=self.fill)
        self.b = self.body
        self.win = self.create_window(pad, pad - 2, window=self.body, anchor="nw")
        self.bind("<Configure>", self._on_cfg)
        self.body.bind("<Configure>", self._on_body)
        self.title = None
        if key:
            self.title = lbl(self.body, key, fg=C["text"], font=F_TITLE, anchor="w")
            self.title.pack(anchor="w", pady=(0, 6))

    def _on_body(self, _e=None):
        h = self.body.winfo_reqheight() + 2 * self.pad - 4
        if int(float(self.cget("height"))) != h:
            self.configure(height=h)

    def _on_cfg(self, e):
        self.itemconfigure(self.win, width=max(10, e.width - 2 * self.pad))
        self._draw(e.width, e.height)

    def set_stripe(self, color):
        if color != self.stripe:
            self.stripe = color
            self._draw(self.winfo_width(), self.winfo_height())

    def _draw(self, w, h):
        self.delete("bg")
        if w < 20 or h < 20:
            return
        rrect(self, 1, 1, w - 1, h - 1, self.r, fill=self.fill, outline=C["line"], width=1, tags="bg")
        self.create_line(self.r + 2, 2, w - self.r - 2, 2, fill=blend(self.fill, C["cyan"], 0.12), tags="bg")
        if self.stripe:
            rrect(self, 3, self.r, 7, h - self.r, 2, fill=self.stripe, outline="", tags="bg")
        self.tag_lower("bg")


class Tag(tk.Label):
    """Etichetta piccola colorata (es. [ADMIN])."""

    def __init__(self, master, text, color=None):
        color = color or C["dim"]
        super().__init__(master, text=text, bg=blend(master.cget("bg"), color, 0.16), fg=color, font=F_TINY,
                         padx=6, pady=1)


class DarkScroll(tk.Canvas):
    """Barra di scorrimento scura e sottile (compatibile con yscrollcommand)."""

    def __init__(self, master, command=None, width=10):
        super().__init__(master, width=width, bg=master.cget("bg"), highlightthickness=0)
        self.cmd, self.lo, self.hi, self.off = command, 0.0, 1.0, None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "off", None))

    def set(self, lo, hi):
        self.lo, self.hi = float(lo), float(hi)
        self.redraw()

    def _thumb(self):
        h = max(1, self.winfo_height())
        y1, y2 = self.lo * h, self.hi * h
        if y2 - y1 < 28:
            y2 = y1 + 28
        return y1, min(y2, h)

    def redraw(self):
        self.delete("all")
        if self.hi - self.lo >= 0.999:
            return
        y1, y2 = self._thumb()
        w = int(float(self.cget("width")))
        rrect(self, 2, y1 + 1, w - 2, y2 - 1, 3, fill=C["line2"], outline="")

    def _press(self, e):
        y1, y2 = self._thumb()
        if y1 <= e.y <= y2:
            self.off = e.y - y1
        elif self.cmd:
            self.cmd("scroll", -1 if e.y < y1 else 1, "pages")

    def _move(self, e):
        if self.off is not None and self.cmd:
            self.cmd("moveto", max(0.0, (e.y - self.off) / max(1, self.winfo_height())))


class ScrollFrame(tk.Frame):
    """Contenitore verticale con scorrimento (rotellina del mouse e barra scura)."""

    def __init__(self, master, bg=None):
        super().__init__(master, bg=bg or master.cget("bg"))
        self.cv = tk.Canvas(self, bg=self.cget("bg"), highlightthickness=0)
        self.sb = DarkScroll(self, command=self.cv.yview)
        self.cv.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y", padx=(2, 0))
        self.cv.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.cv, bg=self.cget("bg"))
        self.win = self.cv.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.cv.bind_all("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, e):
        if self.winfo_ismapped() and self.inner.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")


class Btn(tk.Canvas):
    """Pulsante arrotondato. kind: 'ghost' (contorno), 'solid' (pieno). set_active() lo riempie."""

    def __init__(self, master, key=None, text=None, command=None, accent=None, kind="ghost", height=34,
                 font=None, padx=16, width=None):
        self.key, self.font, self.kind, self.padx = key, font or F_BTN, kind, padx
        self.accent, self.cmd = accent or C["cyan"], command
        self.active = self.hover = False
        self.enabled = True
        self._txt = t(key) if key else (text or "")
        self.fixed_w = width
        self._pbg = master.cget("bg")
        w = width or ft(self.font).measure(self._txt) + 2 * padx
        super().__init__(master, width=w, height=height, bg=self._pbg, highlightthickness=0, cursor="hand2")
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        if key:
            REG.append((self, key))
        self._paint()

    def _click(self, _e):
        if self.enabled and self.cmd:
            self.cmd()

    def _set_hover(self, on):
        self.hover = on
        self._paint()

    def retext(self):
        if self.key:
            self.set_text(t(self.key))

    def set_text(self, s):
        self._txt = s
        if not self.fixed_w:
            super().configure(width=ft(self.font).measure(s) + 2 * self.padx)
        self._paint()

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self.set_text(kw.pop("text"))
        if cnf or kw:
            return super().configure(cnf, **kw)
        return None

    config = configure

    def set_active(self, on):
        self.active = on
        self._paint()

    def set_enabled(self, on):
        self.enabled = on
        super().configure(cursor="hand2" if on else "arrow")
        self._paint()

    def _paint(self):
        self.delete("all")
        w, h = int(float(self.cget("width"))), int(float(self.cget("height")))
        pbg, a = self._pbg, self.accent
        if not self.enabled:
            fill, line, fg = blend(pbg, C["dim"], 0.08), blend(pbg, C["dim"], 0.12), C["mute"]
        elif self.kind == "solid" or self.active:
            fill = blend(a, "#ffffff", 0.16) if self.hover else a
            line, fg = fill, C["bg"]
        else:
            fill = blend(pbg, a, 0.18) if self.hover else blend(pbg, C["text"], 0.045)
            line = a if self.hover else C["line2"]
            fg = C["text"]
        rrect(self, 1, 1, w - 1, h - 1, min(12, h / 2), fill=fill, outline=line, width=1)
        self.create_text(w / 2, h / 2, text=self._txt, fill=fg, font=self.font)


class Toggle(tk.Canvas):
    """Interruttore on/off. Collegato a una BooleanVar."""

    def __init__(self, master, variable, command=None, accent=None):
        self.var, self.cmd, self.accent = variable, command, accent or C["green"]
        self.enabled, self._pos = True, 1.0 if variable.get() else 0.0
        self._pbg = master.cget("bg")
        super().__init__(master, width=46, height=24, bg=self._pbg, highlightthickness=0, cursor="hand2")
        self.bind("<Button-1>", self._click)
        self.var.trace_add("write", lambda *a: self._animate())
        self._paint()

    def _click(self, _e):
        if not self.enabled:
            return
        self.var.set(not self.var.get())
        if self.cmd:
            self.cmd()

    def set_enabled(self, on):
        self.enabled = on
        self._paint()

    def _animate(self):
        target = 1.0 if self.var.get() else 0.0
        if abs(self._pos - target) < 0.05:
            self._pos = target
        else:
            self._pos += (target - self._pos) * 0.5
            self.after(25, self._animate)
        try:
            self._paint()
        except tk.TclError:
            pass

    def _paint(self):
        self.delete("all")
        on = self._pos
        track = blend(C["line2"], self.accent, on)
        if not self.enabled:
            track = blend(self._pbg, track, 0.45)
        rrect(self, 1, 3, 45, 21, 9, fill=track, outline="")
        x = 12 + 22 * on
        self.create_oval(x - 8, 4, x + 8, 20, fill="#ffffff" if self.enabled else C["dim"], outline="")


class Segmented(tk.Canvas):
    """Selettore a segmenti. options: [(valore, chiave testo)]. Collegato a una StringVar."""

    def __init__(self, master, options, variable, command=None, accent=None, height=32):
        self.options, self.var, self.cmd = options, variable, command
        self.accent, self.enabled = accent or C["cyan"], True
        self._pbg = master.cget("bg")
        self._regions = []
        super().__init__(master, height=height, width=10, bg=self._pbg, highlightthickness=0, cursor="hand2")
        self.var.trace_add("write", lambda *a: self._paint())
        self.bind("<Button-1>", self._click)
        REG.append((self, "segmented"))
        self.retext()

    def _label(self, key):
        return t(key) if key in TR["en"] else key

    def retext(self):
        w = sum(ft(F_BTN).measure(self._label(k)) + 28 for _v, k in self.options) + 6
        super().configure(width=w)
        self._paint()

    def _click(self, e):
        if not self.enabled:
            return
        for x1, x2, val in self._regions:
            if x1 <= e.x <= x2:
                self.var.set(val)
                if self.cmd:
                    self.cmd()
                return

    def set_enabled(self, on):
        self.enabled = on
        self._paint()

    def _paint(self):
        self.delete("all")
        h = int(float(self.cget("height")))
        w = int(float(self.cget("width")))
        rrect(self, 1, 1, w - 1, h - 1, h / 2 - 1, fill=blend(self._pbg, C["text"], 0.05), outline=C["line"])
        self._regions, x = [], 4
        for val, key in self.options:
            text = self._label(key)
            tw = ft(F_BTN).measure(text) + 28
            sel = self.var.get() == val
            if sel:
                rrect(self, x, 4, x + tw, h - 4, (h - 8) / 2, fill=self.accent if self.enabled else C["line2"], outline="")
            self.create_text(x + tw / 2, h / 2, text=text, font=F_BTN,
                             fill=C["bg"] if sel else (C["dim"] if self.enabled else C["mute"]))
            self._regions.append((x, x + tw, val))
            x += tw


class Slider(tk.Canvas):
    """Cursore orizzontale con valore a destra. Collegato a una IntVar/DoubleVar."""

    def __init__(self, master, variable, lo, hi, step=1, fmt="{:.0f}", accent=None, command=None, height=34):
        self.var, self.lo, self.hi, self.step, self.fmt = variable, lo, hi, step, fmt
        self.accent, self.cmd, self.enabled = accent or C["cyan"], command, True
        self._pbg = master.cget("bg")
        super().__init__(master, height=height, bg=self._pbg, highlightthickness=0, cursor="hand2")
        self.bind("<Configure>", lambda e: self._paint())
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.var.trace_add("write", lambda *a: self._paint())

    def configure(self, cnf=None, **kw):
        if "state" in kw:
            self.enabled = kw.pop("state") != "disabled"
            super().configure(cursor="hand2" if self.enabled else "arrow")
            self._paint()
        if cnf or kw:
            return super().configure(cnf, **kw)
        return None

    config = configure

    def set_range(self, lo, hi):
        self.lo, self.hi = lo, hi
        self._paint()

    def _geom(self):
        w = self.winfo_width()
        return 10, max(20, w - 92)

    def _drag(self, e):
        if not self.enabled or self.hi <= self.lo:
            return
        x0, x1 = self._geom()
        frac = min(1.0, max(0.0, (e.x - x0) / max(1, x1 - x0)))
        v = self.lo + frac * (self.hi - self.lo)
        v = round(v / self.step) * self.step
        v = int(clamp(v, self.lo, self.hi)) if isinstance(self.step, int) else clamp(v, self.lo, self.hi)
        if v != self.var.get():
            self.var.set(v)
            if self.cmd:
                self.cmd()

    def _paint(self):
        self.delete("all")
        w, h = self.winfo_width(), int(float(self.cget("height")))
        if w < 60:
            return
        x0, x1 = self._geom()
        cy = h / 2
        try:
            v = float(self.var.get())
        except (tk.TclError, ValueError):
            v = self.lo
        frac = 0.0 if self.hi <= self.lo else clamp((v - self.lo) / (self.hi - self.lo), 0, 1)
        col = self.accent if self.enabled else C["mute"]
        rrect(self, x0, cy - 3, x1, cy + 3, 3, fill=C["line2"], outline="")
        if frac > 0:
            rrect(self, x0, cy - 3, x0 + max(6, (x1 - x0) * frac), cy + 3, 3, fill=col, outline="")
        kx = x0 + (x1 - x0) * frac
        self.create_oval(kx - 9, cy - 9, kx + 9, cy + 9, fill=blend(self._pbg, col, 0.25), outline="")
        self.create_oval(kx - 6, cy - 6, kx + 6, cy + 6, fill="#ffffff" if self.enabled else C["dim"], outline=col, width=2)
        try:
            txt = self.fmt.format(v)
        except (ValueError, TypeError):
            txt = str(v)
        self.create_text(w - 6, cy, text=txt, anchor="e", font=F_BTN, fill=C["text"] if self.enabled else C["mute"])


class Bar(tk.Canvas):
    """Barra di avanzamento arrotondata."""

    def __init__(self, master, height=8, color_fn=None):
        super().__init__(master, height=height, bg=master.cget("bg"), highlightthickness=0)
        self.p, self.color, self.color_fn = 0, None, color_fn
        self.bind("<Configure>", lambda e: self.set(self.p, self.color))

    def set(self, p, color=None):
        self.p, self.color = p, color
        self.delete("all")
        w, h = self.winfo_width(), int(float(self.cget("height")))
        if w < 4:
            return
        rrect(self, 0, 0, w, h, h / 2, fill=C["line"], outline="")
        fw = w * clamp(p, 0, 100) / 100
        if fw >= 2:
            col = color or (self.color_fn(p) if self.color_fn else lvl(p, 70, 90))
            rrect(self, 0, 0, max(fw, h), h, h / 2, fill=col, outline="")


class ScoreBar(Bar):
    """Barra dove 'piu' alto' significa 'meglio'."""

    def __init__(self, master, height=8):
        super().__init__(master, height, color_fn=lambda p: C["green"] if p >= 70 else C["amber"] if p >= 35 else C["red"])


class Gauge(tk.Canvas):
    """Indicatore ad anello con gradiente e animazione fluida."""
    SEG = 40

    def __init__(self, master, key, size=170, unit="%", vmax=100, thick=14):
        self._pbg = master.cget("bg")
        super().__init__(master, width=size, height=size, bg=self._pbg, highlightthickness=0)
        self.key, self.unit, self.vmax, self.size, self.thick = key, unit, vmax, size, thick
        self._cur = self._tgt = 0.0
        self._none, self._color, self._anim = True, C["cyan"], False
        self._sub = self._valtxt = ""
        p = thick / 2 + 8
        self.cx = self.cy = size / 2
        self.R = size / 2 - p
        box = (p, p, size - p, size - p)
        ip = p + thick + 4
        self.create_oval(ip, ip, size - ip, size - ip, fill=blend(self._pbg, C["bg"], 0.35), outline=blend(self._pbg, C["line"], 0.6))
        self.create_arc(*box, start=225, extent=-270, style="arc", outline=C["line"], width=thick)
        self.step = 270.0 / self.SEG
        self.segs = [self.create_arc(*box, start=225 - i * self.step, extent=-0.01, style="arc", outline=C["cyan"],
                                     width=thick, state="hidden") for i in range(self.SEG)]
        self.knob = self.create_oval(0, 0, 0, 0, fill="#ffffff", outline="", state="hidden")
        self.val = self.create_text(self.cx, self.cy - size * 0.05, text="--", fill=C["text"],
                                    font=(FONT + " Semibold", max(12, int(size / 5.8))))
        self.unit_t = self.create_text(self.cx, self.cy + size * 0.17, text="", fill=C["dim"], font=F_SMALL)
        self.lab = self.create_text(self.cx, size - 6, text="", fill=C["dim"], font=F_TINY)

    def set(self, value, sub="", color=None):
        self.itemconfig(self.lab, text=t(self.key) if self.key else "")
        self.itemconfig(self.unit_t, text=sub)
        if value is None:
            self._none = True
            self._tgt = 0.0
        else:
            self._none = False
            self._tgt = clamp(value, 0, self.vmax)
            self._color = color or level_color(100 * self._tgt / self.vmax)
            self._valtxt = f"{value:.0f}{self.unit}"
        if not self._anim:
            self._anim = True
            self._tick()

    def _tick(self):
        diff = self._tgt - self._cur
        if abs(diff) < self.vmax * 0.002:
            self._cur, self._anim = self._tgt, False
        else:
            self._cur += diff * 0.28
        try:
            self._paint()
            if self._anim:
                self.after(30, self._tick)
        except tk.TclError:
            self._anim = False

    def _paint(self):
        if self._none:
            self.itemconfig(self.val, text="--", fill=C["mute"])
            for s in self.segs:
                self.itemconfig(s, state="hidden")
            self.itemconfig(self.knob, state="hidden")
            return
        frac = self._cur / self.vmax
        deg = frac * 270.0
        c0 = blend(self._color, C["blue"], 0.55)
        for i, s in enumerate(self.segs):
            rem = deg - i * self.step
            if rem <= 0.05:
                self.itemconfig(s, state="hidden")
                continue
            self.itemconfig(s, state="normal", extent=-min(self.step + 0.9, rem + 0.9),
                            outline=blend(c0, self._color, i / (self.SEG - 1)))
        a = math.radians(225 - deg)
        kx, ky = self.cx + self.R * math.cos(a), self.cy - self.R * math.sin(a)
        r = self.thick / 2 - 2
        self.coords(self.knob, kx - r, ky - r, kx + r, ky + r)
        self.itemconfig(self.knob, state="normal" if deg > 6 else "hidden")
        self.itemconfig(self.val, text=self._valtxt, fill=C["text"])


class Graph(tk.Canvas):
    """Grafico ad area con sfumatura, legenda con valori e cursore (passa il mouse)."""
    N = 120

    def __init__(self, master, unit="%", vmax=100, height=150, dec=0):
        self._pbg = master.cget("bg")
        super().__init__(master, height=height, bg=blend(self._pbg, C["bg"], 0.45), highlightthickness=0)
        self.unit, self.vmax, self.dec, self.series = unit, vmax, dec, []
        self._hx, self._geo = None, None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._motion(None))

    def set(self, series):
        self.series = series
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 60 or h < 40:
            return
        top, bot, left, right = 30, 6, 6, 6
        ch = h - top - bot
        base = self.cget("bg")
        vmax = self.vmax or nice_ceil(max([max(d) for _, d, _ in self.series if d] + [0]) * 1.15) or 1
        for i in range(0, 5):
            y = top + ch * i / 4
            self.create_line(left, y, w - right, y, fill=blend(base, C["line2"], 0.55 if i in (0, 4) else 0.3), dash=(2, 5))
        self.create_text(w - right - 2, top + 1, anchor="ne", text=f"{vmax:g}{self.unit.strip()}", fill=C["mute"], font=F_TINY)
        step = (w - left - right) / (self.N - 1)
        self._geo = {"top": top, "bot": h - bot, "step": step, "right": w - right, "pts": []}
        x_off = left + 4
        for name, data, col in self.series:
            if not data:
                self._geo["pts"].append(None)
                continue
            n = len(data)
            xs = [w - right - (n - 1 - i) * step for i in range(n)]
            ys = [top + ch * (1 - clamp(v or 0, 0, vmax) / vmax) for v in data]
            self._geo["pts"].append((xs, ys, data))
            if n > 1:
                # area sfumata: colonne verticali con 3 fasce di intensita' decrescente
                bands = (blend(base, col, 0.30), blend(base, col, 0.17), blend(base, col, 0.07))
                yb = h - bot
                x = xs[0]
                j = 0
                while x <= xs[-1]:
                    while j < n - 2 and xs[j + 1] < x:
                        j += 1
                    span = xs[j + 1] - xs[j] or 1
                    y = ys[j] + (ys[j + 1] - ys[j]) * (x - xs[j]) / span
                    hh = yb - y
                    if hh > 1:
                        self.create_line(x, y, x, y + hh * 0.34, fill=bands[0], width=3)
                        self.create_line(x, y + hh * 0.34, x, y + hh * 0.67, fill=bands[1], width=3)
                        self.create_line(x, y + hh * 0.67, x, yb, fill=bands[2], width=3)
                    x += 3
                pts = [c for xy in zip(xs, ys) for c in xy]
                self.create_line(*pts, fill=col, width=2, smooth=True)
            self.create_oval(x_off, 10, x_off + 8, 18, fill=col, outline="")
            txt = f"{name}  {data[-1]:.{self.dec}f}{self.unit}"
            self.create_text(x_off + 13, 14, anchor="w", text=txt, fill=C["text"], font=F_SMALL)
            x_off += 13 + ft(F_SMALL).measure(txt) + 18
        self._motion(None, keep=True)

    def _motion(self, e, keep=False):
        if not keep:
            self._hx = None if e is None else e.x
        self.delete("hv")
        g = self._geo
        if self._hx is None or not g or not g["pts"]:
            return
        rows, xline = [], None
        for (name, _d, col), pts in zip(self.series, g["pts"]):
            if not pts:
                continue
            xs, ys, data = pts
            i = min(range(len(xs)), key=lambda k: abs(xs[k] - self._hx))
            xline = xs[i]
            self.create_oval(xs[i] - 4, ys[i] - 4, xs[i] + 4, ys[i] + 4, fill=col, outline=C["bg"], width=2, tags="hv")
            rows.append((f"{name} {data[i]:.{self.dec}f}{self.unit}", col))
        if xline is None:
            return
        self.create_line(xline, g["top"], xline, g["bot"], fill=C["line2"], tags="hv")
        w = max(ft(F_SMALL).measure(r[0]) for r in rows) + 16
        hh = 8 + 16 * len(rows)
        x = xline + 10 if xline + 10 + w < self.winfo_width() else xline - 10 - w
        rrect(self, x, g["top"] + 4, x + w, g["top"] + 4 + hh, 6, fill=C["bg"], outline=C["line2"], tags="hv")
        for k, (txt, col) in enumerate(rows):
            self.create_text(x + 8, g["top"] + 14 + 16 * k, anchor="w", text=txt, fill=col, font=F_SMALL, tags="hv")


class CoreGrid(tk.Canvas):
    """Mappa termica dei core: ogni riquadro mostra carico e temperatura."""

    def __init__(self, master):
        super().__init__(master, bg=master.cget("bg"), highlightthickness=0, height=60)
        self.vals, self.temps = [], None
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, vals, temps=None):
        self.vals, self.temps = list(vals), temps
        self.redraw()

    def redraw(self):
        self.delete("all")
        n, w = len(self.vals), self.winfo_width()
        if not n or w < 60:
            return
        cols = 4 if n <= 8 else 6 if n <= 24 else 8
        rows = -(-n // cols)
        gap = 6
        tw, th = (w - gap * (cols - 1)) / cols, 54
        need = rows * (th + gap)
        if int(float(self.cget("height"))) != need:
            self.configure(height=need)
        tmp = self.temps
        for i, v in enumerate(self.vals):
            r, c = divmod(i, cols)
            x, y = c * (tw + gap), r * (th + gap)
            heat = clamp(v / 100, 0, 1)
            col = lvl(v, 70, 92)
            fill = blend(C["card2"], col, 0.10 + 0.45 * heat)
            rrect(self, x, y, x + tw, y + th, 9, fill=fill, outline=blend(C["line"], col, 0.25 + 0.5 * heat))
            self.create_text(x + 8, y + 9, anchor="w", text=f"#{i}", fill=C["dim"], font=F_TINY)
            self.create_text(x + tw / 2, y + 27, text=f"{v:.0f}%", fill=C["text"], font=(FONT + " Semibold", 12))
            if tmp:
                ti = int(clamp(i // max(1, len(self.vals) // len(tmp)), 0, len(tmp) - 1))
                self.create_text(x + tw - 7, y + 9, anchor="e", text=f"{tmp[ti]:.0f}\u00b0",
                                 fill=lvl(tmp[ti], 70, 85) if tmp[ti] >= 60 else C["dim"], font=F_TINY)
            bw = tw - 16
            rrect(self, x + 8, y + th - 11, x + 8 + bw, y + th - 7, 2, fill=C["line"], outline="")
            if v >= 2:
                rrect(self, x + 8, y + th - 11, x + 8 + max(4, bw * v / 100), y + th - 7, 2, fill=col, outline="")


class Tile(RoundCard):
    """Riquadro con un valore grande (es. temperatura) e un testo secondario."""

    def __init__(self, master, key):
        super().__init__(master, pad=12, radius=14, stripe=C["mute"])
        self.cap = lbl(self.b, key, fg=C["dim"], font=F_SMALL, anchor="w")
        self.cap.pack(anchor="w")
        self.v = tk.Label(self.b, text="--", bg=self.fill, fg=C["text"], font=F_NUM, anchor="w")
        self.v.pack(anchor="w")
        self.s = tk.Label(self.b, text=" ", bg=self.fill, fg=C["mute"], font=F_TINY, anchor="w")
        self.s.pack(anchor="w")

    def set(self, text, color=None, sub=""):
        self.v.config(text=text, fg=color or C["text"])
        self.s.config(text=sub or " ")
        self.set_stripe(color or C["mute"])


class RowList(tk.Frame):
    """Elenco di righe 'nome ... valore' con barra (processi, dischi)."""

    def __init__(self, master, rows=6, bar_color=None):
        super().__init__(master, bg=master.cget("bg"))
        self.rows = []
        bg_ = self.cget("bg")
        for _ in range(rows):
            r = tk.Frame(self, bg=bg_)
            r.pack(fill="x", pady=3)
            top = tk.Frame(r, bg=bg_)
            top.pack(fill="x")
            n = tk.Label(top, text="", bg=bg_, fg=C["text"], font=F_SMALL, anchor="w")
            n.pack(side="left")
            v = tk.Label(top, text="", bg=bg_, fg=C["dim"], font=F_SMALL, anchor="e")
            v.pack(side="right")
            b = Bar(r, 5, color_fn=(lambda p, c=bar_color: c or C["cyan"]))
            b.pack(fill="x", pady=(2, 0))
            self.rows.append((n, v, b))

    def set(self, items):
        """items: [(nome, testo valore, percentuale 0-100)]"""
        for i, (n, v, b) in enumerate(self.rows):
            if i < len(items):
                n.config(text=items[i][0][:30])
                v.config(text=items[i][1])
                b.set(items[i][2])
            else:
                n.config(text="")
                v.config(text="")
                b.set(0)


class CurveEditor(tk.Canvas):
    """Editor grafico della curva ventola: trascina i 5 punti (temperatura -> velocita')."""
    TMIN, TMAX, PMIN, PMAX = 20, 100, 30, 100

    def __init__(self, master, points, height=230):
        self._pbg = master.cget("bg")
        super().__init__(master, height=height, bg=blend(self._pbg, C["bg"], 0.45), highlightthickness=0, cursor="hand2")
        self.points = [(int(a), int(b)) for a, b in points]
        self.enabled, self.live, self._drag, self._hover = True, None, None, None
        self.bind("<Configure>", lambda e: self._paint())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))
        self.bind("<Motion>", self._motion)

    def get(self):
        return list(self.points)

    def set(self, points):
        self.points = [(int(a), int(b)) for a, b in points]
        self._paint()

    def set_enabled(self, on):
        self.enabled = on
        self._paint()

    def set_live(self, temp, pct):
        self.live = None if temp is None else (temp, pct)
        self._paint()

    def _xy(self, tp, pc):
        w, h = self.winfo_width(), self.winfo_height()
        x = 46 + (w - 60) * (tp - self.TMIN) / (self.TMAX - self.TMIN)
        y = 14 + (h - 40) * (1 - (pc - self.PMIN) / (self.PMAX - self.PMIN))
        return x, y

    def _inv(self, x, y):
        w, h = self.winfo_width(), self.winfo_height()
        tp = self.TMIN + (x - 46) / max(1, w - 60) * (self.TMAX - self.TMIN)
        pc = self.PMIN + (1 - (y - 14) / max(1, h - 40)) * (self.PMAX - self.PMIN)
        return tp, pc

    def _near(self, e):
        best, bd = None, 18
        for i, (tp, pc) in enumerate(self.points):
            x, y = self._xy(tp, pc)
            d = math.hypot(x - e.x, y - e.y)
            if d < bd:
                best, bd = i, d
        return best

    def _press(self, e):
        if self.enabled:
            self._drag = self._near(e)

    def _motion(self, e):
        i = self._near(e) if self.enabled else None
        if i != self._hover:
            self._hover = i
            self._paint()

    def _move(self, e):
        i = self._drag
        if i is None or not self.enabled:
            return
        tp, pc = self._inv(e.x, e.y)
        lo_t = self.points[i - 1][0] + 1 if i > 0 else self.TMIN
        hi_t = self.points[i + 1][0] - 1 if i < len(self.points) - 1 else self.TMAX
        lo_p = self.points[i - 1][1] if i > 0 else self.PMIN
        hi_p = self.points[i + 1][1] if i < len(self.points) - 1 else self.PMAX
        self.points[i] = (int(clamp(round(tp), lo_t, hi_t)), int(clamp(round(pc), lo_p, hi_p)))
        self._paint()

    def _paint(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 120 or h < 80:
            return
        base = self.cget("bg")
        col = C["cyan"] if self.enabled else C["mute"]
        for pc in (30, 50, 70, 100):
            _x, y = self._xy(self.TMIN, pc)
            self.create_line(46, y, w - 14, y, fill=blend(base, C["line2"], 0.4), dash=(2, 5))
            self.create_text(38, y, anchor="e", text=f"{pc}%", fill=C["mute"], font=F_TINY)
        for tp in (20, 40, 60, 80, 100):
            x, _y = self._xy(tp, self.PMIN)
            self.create_line(x, 14, x, h - 26, fill=blend(base, C["line2"], 0.25), dash=(2, 5))
            self.create_text(x, h - 12, text=f"{tp}\u00b0", fill=C["mute"], font=F_TINY)
        pts = [self._xy(tp, pc) for tp, pc in self.points]
        x0, y0 = self._xy(self.TMIN, self.points[0][1])
        x1, y1 = self._xy(self.TMAX, self.points[-1][1])
        line = [x0, y0] + [c for p in pts for c in p] + [x1, y1]
        yb = h - 26
        # area sotto la curva
        for xx in range(int(x0), int(x1), 4):
            yy = self._curve_y(xx, line)
            self.create_line(xx, yy, xx, yb, fill=blend(base, col, 0.14), width=4)
        self.create_line(*line, fill=col, width=3, smooth=False)
        if self.live and self.enabled:
            lx, _ = self._xy(clamp(self.live[0], self.TMIN, self.TMAX), 50)
            self.create_line(lx, 14, lx, yb, fill=C["amber"], dash=(4, 3))
            _x, ly = self._xy(self.TMIN, clamp(self.live[1], self.PMIN, self.PMAX))
            self.create_oval(lx - 5, ly - 5, lx + 5, ly + 5, fill=C["amber"], outline=C["bg"], width=2)
            self.create_text(lx + 8, 22, anchor="w", text=f"{self.live[0]:.0f}\u00b0 \u2192 {self.live[1]:.0f}%",
                             fill=C["amber"], font=F_SMALL)
        for i, (x, y) in enumerate(pts):
            act = i in (self._drag, self._hover)
            r = 8 if act else 6
            self.create_oval(x - r - 3, y - r - 3, x + r + 3, y + r + 3, fill=blend(base, col, 0.25 if act else 0.0), outline="")
            self.create_oval(x - r, y - r, x + r, y + r, fill="#ffffff" if self.enabled else C["dim"], outline=col, width=2)
            if act:
                tp, pc = self.points[i]
                self.create_text(x, y - 18, text=f"{tp}\u00b0 / {pc}%", fill=C["text"], font=F_BTN)

    @staticmethod
    def _curve_y(x, line):
        for k in range(0, len(line) - 2, 2):
            xa, ya, xb, yb = line[k], line[k + 1], line[k + 2], line[k + 3]
            if xa <= x <= xb:
                return ya + (yb - ya) * (x - xa) / ((xb - xa) or 1)
        return line[-1]



# ------------------------------------------------------------------ pagine (3.4)
CFG = {"cpu_warn": CPU_TEMP_WARN, "gpu_warn": GPU_TEMP_WARN, "gpu_crit": GPU_TEMP_CRIT,
       "beep": False, "interval": 1.0}


def kvrow(parent, key, mono=True):
    bg_ = parent.cget("bg")
    row = tk.Frame(parent, bg=bg_)
    row.pack(fill="x", pady=2)
    lbl(row, key, fg=C["dim"], bg=bg_).pack(side="left")
    v = tk.Label(row, text="--", bg=bg_, fg=C["text"], font=F_MONO if mono else F_BTN, anchor="e")
    v.pack(side="right")
    return v


def kv2(parent, keys):
    """Elenco chiave/valore su due colonne. Restituisce {chiave: Label del valore}."""
    bg_ = parent.cget("bg")
    fr = tk.Frame(parent, bg=bg_)
    fr.pack(fill="x")
    half = -(-len(keys) // 2)
    out = {}
    for i, chunk in enumerate((keys[:half], keys[half:])):
        col = tk.Frame(fr, bg=bg_)
        col.pack(side="left", fill="both", expand=True, padx=(0, 18) if i == 0 else 0)
        for k in chunk:
            out[k] = kvrow(col, k)
    return out


def grid_cols(frame, n, uniform="c"):
    for i in range(n):
        frame.grid_columnconfigure(i, weight=1, uniform=uniform)


def small_dim(parent, text="", **kw):
    kw.setdefault("bg", parent.cget("bg"))
    return tk.Label(parent, text=text, fg=C["dim"], font=F_SMALL, **kw)


class Page(tk.Frame):
    """Pagina scorrevole: i contenuti vanno in self.body."""

    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        self.sf = ScrollFrame(self)
        self.sf.pack(fill="both", expand=True)
        self.body = self.sf.inner

    def refresh(self, d, h):
        pass


def health(d):
    """(livello 0=ok 1=attenzione 2=problema, [chiavi dei messaggi])."""
    lvl_, msgs = 0, []

    def add(level, key):
        nonlocal lvl_
        lvl_ = max(lvl_, level)
        msgs.append(key)
    ct = d["cpu"]["temp"]
    if ct and ct >= CFG["cpu_warn"]:
        add(2, "hl_cpu_hot")
    elif ct and ct >= CFG["cpu_warn"] - 10:
        add(1, "hl_cpu_warm")
    for g in d["gpus"]:
        gt = g.get("temp")
        if gt and gt >= CFG["gpu_warn"]:
            add(2, "hl_gpu_hot")
            break
        if gt and gt >= CFG["gpu_warn"] - 10:
            add(1, "hl_gpu_warm")
            break
    if d["ram"]["pct"] >= 92:
        add(2, "hl_ram_full")
    elif d["ram"]["pct"] >= 85:
        add(1, "hl_ram_high")
    if any(x["pct"] >= 95 for x in d["disks"]):
        add(1, "hl_disk_full")
    b = d.get("batt")
    if b and not b["plugged"] and b["pct"] <= 15:
        add(1, "hl_batt_low")
    return lvl_, msgs


class DashboardPage(Page):
    def __init__(self, master):
        super().__init__(master)
        b = self.body
        self.hb = RoundCard(b, radius=14, stripe=C["green"], pad=14)
        self.hb.pack(fill="x", padx=4, pady=(2, 4))
        top = tk.Frame(self.hb.b, bg=self.hb.fill)
        top.pack(fill="x")
        self.h_title = tk.Label(top, text="", bg=self.hb.fill, fg=C["text"], font=F_H2, anchor="w")
        self.h_title.pack(side="left")
        self.h_sys = tk.Label(top, text="", bg=self.hb.fill, fg=C["dim"], font=F_SMALL, anchor="e")
        self.h_sys.pack(side="right")
        self.h_sub = tk.Label(self.hb.b, text="", bg=self.hb.fill, fg=C["dim"], font=F_SMALL, anchor="w")
        self.h_sub.pack(anchor="w")

        gr = tk.Frame(b, bg=C["bg"])
        gr.pack(fill="x")
        grid_cols(gr, 4, "g")
        self.g, self.sub = {}, {}
        for i, (k, key) in enumerate((("cpu", "cpu_load"), ("gpu", "gpu_load"), ("ram", "ram_usage"), ("vram", "vram"))):
            card = RoundCard(gr, key, pad=12)
            card.grid(row=0, column=i, sticky="nsew", padx=4, pady=4)
            self.g[k] = Gauge(card.b, None, size=172)
            self.g[k].pack()
            self.sub[k] = tk.Label(card.b, text=" ", bg=card.fill, fg=C["dim"], font=F_SMALL)
            self.sub[k].pack(pady=(0, 2))
        self.tile = {}
        for r, row in enumerate((("ct", "gt", "gp", "fps"), ("hs", "mj", "dt", "fn"))):
            fr = tk.Frame(b, bg=C["bg"])
            fr.pack(fill="x")
            grid_cols(fr, 4, "t")
            keys = {"ct": "nav_cpu", "gt": "nav_gpu", "gp": "power", "fps": "fps_title",
                    "hs": "hotspot", "mj": "memjunc", "dt": "disk_temp", "fn": "fan_rpm"}
            for i, k in enumerate(row):
                tl = Tile(fr, keys[k])
                tl.grid(row=0, column=i, sticky="nsew", padx=4, pady=3)
                self.tile[k] = tl
        gp = tk.Frame(b, bg=C["bg"])
        gp.pack(fill="x")
        grid_cols(gp, 2, "p")
        c1, c2 = RoundCard(gp, "loads"), RoundCard(gp, "temps")
        c1.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        c2.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        self.gl, self.gt = Graph(c1.b, height=170), Graph(c2.b, unit=" C", height=170)
        self.gl.pack(fill="x")
        self.gt.pack(fill="x")

    def refresh(self, d, h):
        cpu, ram, st = d["cpu"], d["ram"], d.get("stats", {})
        g = d["gpus"][0] if d["gpus"] else {}
        lv, msgs = health(d)
        col = (C["green"], C["amber"], C["red"])[lv]
        self.hb.set_stripe(col)
        self.h_title.config(text=t(("hl_ok", "hl_warn", "hl_bad")[lv]), fg=col)
        self.h_sub.config(text=" \u2022 ".join(t(m) for m in msgs) if msgs else t("hl_ok_s"))
        gname = g.get("name", t("no_gpu"))
        self.h_sys.config(text=f"{cpu['name'][:34]}  \u2022  {gname[:30]}  \u2022  {ram['total'] / 2 ** 30:.0f} GB  \u2022  {fdur(cpu['uptime'])}")
        self.g["cpu"].set(cpu["pct"], fv(cpu["freq"], "{:.0f}", " MHz"), color=C["cyan"])
        self.g["gpu"].set(g.get("util"), "", color=C["violet"])
        self.g["ram"].set(ram["pct"], "", color=level_color(ram["pct"], 75, 90))
        vu, vt = g.get("vram_used"), g.get("vram_total")
        vpct = 100 * vu / vt if vu is not None and vt else None
        self.g["vram"].set(vpct, "", color=level_color(vpct, 75, 92))
        self.sub["cpu"].config(text=f"{cpu['phys'] or '?'} / {cpu['log']} core  \u2022  {fv(cpu['power'], '{:.0f}', ' W')}")
        self.sub["gpu"].config(text=gname[:28])
        self.sub["ram"].config(text=f"{ram['used'] / 2 ** 30:.1f} / {ram['total'] / 2 ** 30:.1f} GB")
        self.sub["vram"].config(text=f"{vu / 1024:.1f} / {vt / 1024:.1f} GB" if vu is not None and vt else t("none"))
        T = self.tile
        T["ct"].set(fv(cpu["temp"], "{:.0f}", "\u00b0C"), level_color(cpu["temp"], 70, 85) if cpu["temp"] else None,
                    frange(st.get("cpu_temp")) if cpu["temp"] else "")
        T["gt"].set(fv(g.get("temp"), "{:.0f}", "\u00b0C"), level_color(g.get("temp"), 70, 85) if g.get("temp") else None,
                    frange(st.get("g0_temp")) if g.get("temp") else "")
        T["gp"].set(fv(g.get("power"), "{:.0f}", " W"), C["violet"] if g.get("power") else None,
                    frange(st.get("g0_power")) if g.get("power") else "")
        T["fps"].set(fv(d["fps"].get("fps")), C["green"] if d["fps"].get("fps") else None)
        T["hs"].set(fv(g.get("hotspot"), "{:.0f}", "\u00b0C"), level_color(g.get("hotspot"), 80, 95) if g.get("hotspot") else None)
        T["mj"].set(fv(g.get("memjunc"), "{:.0f}", "\u00b0C"), level_color(g.get("memjunc"), 80, 100) if g.get("memjunc") else None)
        sn = d.get("sens", {})
        T["dt"].set(fv(sn.get("disk_temp"), "{:.0f}", "\u00b0C"), level_color(sn.get("disk_temp"), 50, 65) if sn.get("disk_temp") else None)
        rpm = [v for _, v in sn.get("fans", []) if v]
        if rpm:
            T["fn"].set(f"{max(rpm):.0f} RPM", C["cyan"])
        elif g.get("fan") is not None:
            T["fn"].set(f"{g['fan']:.0f} %", C["cyan"])
        elif g.get("fan_rpm") is not None:
            T["fn"].set(f"{g['fan_rpm']:.0f} RPM", C["cyan"])
        else:
            T["fn"].set(t("none"))
        self.gl.set([("CPU", h.get("cpu", []), C["cyan"]), ("GPU", h.get("g0_util", []), C["violet"]),
                     ("RAM", h.get("ram", []), C["pink"])])
        self.gt.set([("CPU", h.get("cpu_temp", []), C["amber"]), ("GPU", h.get("g0_temp", []), C["red"]),
                     ("HS", h.get("g0_hot", []), C["pink"])])


class CpuPage(Page):
    def __init__(self, master):
        super().__init__(master)
        b = self.body
        wrap = tk.Frame(b, bg=C["bg"])
        wrap.pack(fill="x")
        wrap.grid_columnconfigure(0, weight=3, uniform="c")
        wrap.grid_columnconfigure(1, weight=2, uniform="c")
        left = tk.Frame(wrap, bg=C["bg"])
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(wrap, bg=C["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        info = RoundCard(left, "details")
        info.pack(fill="x", padx=4, pady=4)
        top = tk.Frame(info.b, bg=info.fill)
        top.pack(fill="x", pady=(0, 6))
        self.g = Gauge(top, None, size=150)
        self.g.pack(side="left", padx=(0, 14))
        txt = tk.Frame(top, bg=info.fill)
        txt.pack(side="left", fill="both", expand=True)
        self.name = tk.Label(txt, text="", bg=info.fill, fg=C["cyan"], font=F_H2, wraplength=380, justify="left", anchor="w")
        self.name.pack(anchor="w", pady=(34, 4))
        self.summary = tk.Label(txt, text="", bg=info.fill, fg=C["dim"], font=F_SMALL, justify="left", anchor="w")
        self.summary.pack(anchor="w")
        self.v = kv2(info.b, ["cores", "freq", "load", "stat_load", "temp", "stat_temp", "power", "stat_power", "uptime", "processes"])
        gc = RoundCard(left, "cpu_load")
        gc.pack(fill="x", padx=4, pady=4)
        self.gl, self.gt = Graph(gc.b, height=130), Graph(gc.b, unit=" C", height=130)
        self.gl.pack(fill="x", pady=(0, 6))
        self.gt.pack(fill="x")
        cc = RoundCard(right, "per_core")
        cc.pack(fill="x", padx=4, pady=4)
        self.cores = CoreGrid(cc.b)
        self.cores.pack(fill="x")
        tp = RoundCard(right, "top_cpu")
        tp.pack(fill="x", padx=4, pady=4)
        self.top = RowList(tp.b, 6, C["cyan"])
        self.top.pack(fill="x")

    def refresh(self, d, h):
        c, st = d["cpu"], d.get("stats", {})
        self.g.set(c["pct"], fv(c["freq"], "{:.0f}", " MHz"), color=C["cyan"])
        self.name.config(text=c["name"])
        self.summary.config(text=f"{c['phys'] or '?'} core / {c['log']} thread  \u2022  {fv(c['temp'], '{:.0f}', '\u00b0C')}  \u2022  {fv(c['power'], '{:.0f}', ' W')}")
        self.v["cores"].config(text=f"{c['phys'] or '?'} / {c['log']}")
        self.v["freq"].config(text=fv(c["freq"], "{:.0f}", " MHz") + (f" (max {c['fmax']:.0f})" if c["fmax"] else ""))
        self.v["load"].config(text=f"{c['pct']:.0f} %", fg=lvl(c["pct"]))
        self.v["stat_load"].config(text=frange(st.get("cpu_load"), " %"))
        self.v["temp"].config(text=fv(c["temp"], "{:.0f}", " C"), fg=level_color(c["temp"], 70, 85) if c["temp"] else C["text"])
        self.v["stat_temp"].config(text=frange(st.get("cpu_temp"), " C"))
        self.v["power"].config(text=fv(c["power"], "{:.0f}", " W"))
        self.v["stat_power"].config(text=frange(st.get("cpu_power"), " W"))
        self.v["uptime"].config(text=fdur(c["uptime"]))
        self.v["processes"].config(text=str(c["procs"]))
        self.gl.set([("CPU", h.get("cpu", []), C["cyan"])])
        self.gt.set([("CPU", h.get("cpu_temp", []), C["amber"])])
        self.cores.set(c["cores"], c.get("core_temps"))
        self.top.set([(n, f"{v:.1f} %", min(100, v * 2)) for n, v in d["procs"]["cpu"]])


class GpuPanel(RoundCard):
    def __init__(self, master, idx):
        super().__init__(master, pad=14)
        self.idx = idx
        head = tk.Frame(self.b, bg=self.fill)
        head.pack(fill="x", pady=(0, 6))
        self.name = tk.Label(head, text="", bg=self.fill, fg=C["cyan"], font=F_H2, anchor="w")
        self.name.pack(side="left")
        self.vend = Tag(head, "GPU", C["violet"])
        self.vend.pack(side="left", padx=10)
        mid = tk.Frame(self.b, bg=self.fill)
        mid.pack(fill="x")
        gg = tk.Frame(mid, bg=self.fill)
        gg.pack(side="left")
        self.g = {}
        for k, key in (("util", "gpu_load"), ("vram", "vram"), ("temp", "temp")):
            col = tk.Frame(gg, bg=self.fill)
            col.pack(side="left", padx=4)
            self.g[k] = Gauge(col, None, size=138, unit="%" if k != "temp" else "\u00b0")
            self.g[k].pack()
            lbl(col, key, fg=C["dim"], font=F_SMALL, bg=self.fill).pack()
        info = tk.Frame(mid, bg=self.fill)
        info.pack(side="left", fill="both", expand=True, padx=(18, 0))
        self.v = kv2(info, ["driver", "clock_core", "clock_mem", "power", "fan", "hotspot", "memjunc",
                            "stat_temp", "vram_used"])
        eng = tk.Frame(info, bg=self.fill)
        eng.pack(fill="x")
        self.v["engines"] = kvrow(eng, "engines")
        self.graph = Graph(self.b, height=120)
        self.graph.pack(fill="x", pady=(8, 0))

    def refresh(self, g, h, st):
        i = self.idx
        self.name.config(text=g["name"])
        self.vend.config(text=g.get("vendor", "gpu").upper())
        self.g["util"].set(g.get("util"), "", color=C["violet"])
        vu, vt = g.get("vram_used"), g.get("vram_total")
        vpct = 100 * vu / vt if vu is not None and vt else None
        self.g["vram"].set(vpct, f"{vu / 1024:.1f}/{vt / 1024:.1f} GB" if vu is not None and vt else "", color=level_color(vpct, 75, 92))
        self.g["temp"].set(g.get("temp"), "", color=level_color(g.get("temp"), 70, 85) if g.get("temp") else None)
        self.v["driver"].config(text=g.get("driver") or t("none"))
        self.v["clock_core"].config(text=fv(g.get("core"), "{:.0f}", " MHz"))
        self.v["clock_mem"].config(text=fv(g.get("mem"), "{:.0f}", " MHz"))
        self.v["power"].config(text=fv(g.get("power"), "{:.0f}", " W") + (f" / {g['limit']:.0f} W" if g.get("limit") else ""))
        fan = f"{g['fan']:.0f} %" if g.get("fan") is not None else ""
        if g.get("fan_rpm") is not None:
            fan = (fan + " / " if fan else "") + f"{g['fan_rpm']:.0f} RPM"
        self.v["fan"].config(text=fan or t("none"))
        self.v["hotspot"].config(text=fv(g.get("hotspot"), "{:.0f}", " C"), fg=level_color(g.get("hotspot"), 80, 95) if g.get("hotspot") else C["text"])
        self.v["memjunc"].config(text=fv(g.get("memjunc"), "{:.0f}", " C"), fg=level_color(g.get("memjunc"), 80, 100) if g.get("memjunc") else C["text"])
        self.v["stat_temp"].config(text=frange(st.get(f"g{i}_temp"), " C"))
        self.v["vram_used"].config(text=f"{vu:.0f} MB" if vu is not None else t("none"))
        self.v["engines"].config(text=fmt_engines(g.get("eng")))
        self.graph.set([("GPU", h.get(f"g{i}_util", []), C["violet"]), ("VRAM", h.get(f"g{i}_vram", []), C["pink"]),
                        ("\u00b0C", h.get(f"g{i}_temp", []), C["red"])])


class GpuPage(Page):
    def __init__(self, master):
        super().__init__(master)
        self.panels = [GpuPanel(self.body, 0), GpuPanel(self.body, 1)]
        self.empty = RoundCard(self.body, radius=14, stripe=C["mute"])
        lbl(self.empty.b, "no_gpu", fg=C["dim"], font=F_H2).pack(anchor="w")
        self.hint = RoundCard(self.body, radius=14, stripe=C["amber"])
        lbl(self.hint.b, "gpu_hint", fg=C["amber"], wraplength=900, justify="left").pack(anchor="w")
        self.sig = None

    def refresh(self, d, h):
        gpus = d["gpus"]
        hint = bool(gpus) and any(g.get("temp") is None or d["cpu"]["temp"] is None for g in gpus)
        sig = (len(gpus), hint)
        if sig != self.sig:
            self.sig = sig
            for p in self.panels + [self.empty, self.hint]:
                p.pack_forget()
            if not gpus:
                self.empty.pack(fill="x", padx=4, pady=4)
            for p in self.panels[:len(gpus)]:
                p.pack(fill="x", padx=4, pady=4)
            if hint:
                self.hint.pack(fill="x", padx=4, pady=4)
        for p, g in zip(self.panels, gpus):
            p.refresh(g, h, d.get("stats", {}))


class RamPage(Page):
    def __init__(self, master):
        super().__init__(master)
        wrap = tk.Frame(self.body, bg=C["bg"])
        wrap.pack(fill="x")
        wrap.grid_columnconfigure(0, weight=3, uniform="c")
        wrap.grid_columnconfigure(1, weight=2, uniform="c")
        left = tk.Frame(wrap, bg=C["bg"])
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(wrap, bg=C["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        gc = RoundCard(left, "details")
        gc.pack(fill="x", padx=4, pady=4)
        row = tk.Frame(gc.b, bg=gc.fill)
        row.pack(fill="x")
        c1, c2 = tk.Frame(row, bg=gc.fill), tk.Frame(row, bg=gc.fill)
        c1.pack(side="left", padx=4)
        c2.pack(side="left", padx=4)
        self.g1, self.g2 = Gauge(c1, None, size=160), Gauge(c2, None, size=160)
        self.g1.pack()
        self.g2.pack()
        lbl(c1, "ram_usage", fg=C["dim"], bg=gc.fill).pack()
        lbl(c2, "swap", fg=C["dim"], bg=gc.fill).pack()
        det = tk.Frame(row, bg=gc.fill)
        det.pack(side="left", fill="both", expand=True, padx=(16, 0))
        self.v = {k: kvrow(det, k) for k in ("ram_used", "ram_free", "ram_total", "swap", "stat_load")}
        gh = RoundCard(left, "ram_usage")
        gh.pack(fill="x", padx=4, pady=4)
        self.graph = Graph(gh.b, height=190)
        self.graph.pack(fill="x")
        tp = RoundCard(right, "top_mem")
        tp.pack(fill="x", padx=4, pady=4)
        self.top = RowList(tp.b, 6, C["pink"])
        self.top.pack(fill="x")

    def refresh(self, d, h):
        r = d["ram"]
        self.g1.set(r["pct"], f"{r['used'] / 2 ** 30:.1f} / {r['total'] / 2 ** 30:.1f} GB", color=level_color(r["pct"], 75, 90))
        self.g2.set(r["swap_pct"] if r["swap_total"] else None, fbytes(r["swap_used"]), color=level_color(r["swap_pct"], 50, 80))
        self.v["ram_used"].config(text=fbytes(r["used"]))
        self.v["ram_free"].config(text=fbytes(r["avail"]))
        self.v["ram_total"].config(text=fbytes(r["total"]))
        self.v["swap"].config(text=f"{fbytes(r['swap_used'])} / {fbytes(r['swap_total'])}")
        self.v["stat_load"].config(text=frange(d.get("stats", {}).get("ram"), " %"))
        self.graph.set([("RAM", h.get("ram", []), C["pink"])])
        mem = d["procs"]["mem"]
        mx = max([v for _, v in mem] + [1])
        self.top.set([(n, fbytes(v), 100 * v / mx) for n, v in mem])


class IoPage(Page):
    def __init__(self, master):
        super().__init__(master)
        self.dc = RoundCard(self.body, "disks")
        self.dc.pack(fill="x", padx=4, pady=4)
        self.rows, self.sig = [], None
        self.batt = RoundCard(self.body, radius=14, stripe=C["green"], pad=12)
        self.batt_l = tk.Label(self.batt.b, text="", bg=self.batt.fill, fg=C["text"], font=F_BTN)
        self.batt_l.pack(anchor="w")
        wrap = tk.Frame(self.body, bg=C["bg"])
        wrap.pack(fill="x")
        grid_cols(wrap, 2, "i")
        c1, c2 = RoundCard(wrap, "disk_rw"), RoundCard(wrap, "net")
        c1.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        c2.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        self.g1 = Graph(c1.b, unit=" MB/s", vmax=None, dec=1, height=170)
        self.g2 = Graph(c2.b, unit=" MB/s", vmax=None, dec=2, height=170)
        self.g1.pack(fill="x")
        self.g2.pack(fill="x")
        self.tot = tk.Label(c2.b, text="", bg=c2.fill, fg=C["dim"], font=F_SMALL)
        self.tot.pack(anchor="w", pady=(6, 0))

    def _rebuild(self, disks):
        for r in self.rows:
            r[0].destroy()
        self.rows = []
        for _ in disks:
            fr = tk.Frame(self.dc.b, bg=self.dc.fill)
            fr.pack(fill="x", pady=4)
            top = tk.Frame(fr, bg=self.dc.fill)
            top.pack(fill="x")
            a = tk.Label(top, text="", bg=self.dc.fill, fg=C["text"], font=F_BTN, anchor="w")
            a.pack(side="left")
            p = tk.Label(top, text="", bg=self.dc.fill, fg=C["dim"], font=F_SMALL, anchor="e")
            p.pack(side="right")
            bar = Bar(fr, 8)
            bar.pack(fill="x", pady=(3, 0))
            self.rows.append((fr, a, p, bar))

    def refresh(self, d, h):
        sig = tuple(x["mp"] for x in d["disks"])
        if sig != self.sig:
            self.sig = sig
            self._rebuild(d["disks"])
        dtemp = d.get("sens", {}).get("disk_temp")
        for (_fr, a, p, bar), x in zip(self.rows, d["disks"]):
            a.config(text=x["mp"])
            p.config(text=f"{fbytes(x['used'])} / {fbytes(x['total'])}  ({x['pct']:.0f}%)")
            bar.set(x["pct"])
        bt = d["batt"]
        if bt:
            if not self.batt.winfo_ismapped():
                self.batt.pack(fill="x", padx=4, pady=4, after=self.dc)
            self.batt.set_stripe(C["green"] if bt["plugged"] else C["amber"])
            self.batt_l.config(text=f"{t('battery')}: {bt['pct']:.0f}% - " + (t("charging") if bt["plugged"] else t("on_batt")))
        else:
            self.batt.pack_forget()
        self.g1.set([(t("read"), h.get("disk_r", []), C["cyan"]), (t("write"), h.get("disk_w", []), C["pink"])])
        self.g2.set([(t("down"), h.get("net_dn", []), C["green"]), (t("up"), h.get("net_up", []), C["amber"])])
        io = d["io"]
        self.tot.config(text=f"{t('down')}: {fbytes(io['recv'])}    {t('up')}: {fbytes(io['sent'])}" +
                        (f"    {t('disk_temp')}: {dtemp:.0f} C" if dtemp else ""))


class FpsPage(Page):
    def __init__(self, master, mon):
        super().__init__(master)
        self.mon = mon
        top = tk.Frame(self.body, bg=C["bg"])
        top.pack(fill="x")
        top.grid_columnconfigure(1, weight=1)
        c1 = RoundCard(top, "fps_title")
        c1.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self.g = Gauge(c1.b, None, size=230, unit="", vmax=240, thick=18)
        self.g.pack()
        c2 = RoundCard(top, "details")
        c2.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        self.v = {k: kvrow(c2.b, k) for k in ("game", "fg", "fps_avg", "fps_low", "frametime")}
        self.btn = Btn(c2.b, text="", command=self.toggle, kind="solid", accent=C["green"])
        self.btn.pack(anchor="w", pady=10)
        self.status = tk.Label(c2.b, text="", bg=c2.fill, fg=C["amber"], font=F_SMALL, wraplength=560, justify="left")
        self.status.pack(anchor="w")
        wrap = tk.Frame(self.body, bg=C["bg"])
        wrap.pack(fill="x")
        grid_cols(wrap, 2, "f")
        c3, c4 = RoundCard(wrap, "fps_graph"), RoundCard(wrap, "ft_graph")
        c3.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        c4.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        self.g1 = Graph(c3.b, unit="", vmax=None, height=170)
        self.g2 = Graph(c4.b, unit=" ms", vmax=None, dec=1, height=170)
        self.g1.pack(fill="x")
        self.g2.pack(fill="x")

    def toggle(self):
        if self.mon.fps.active:
            self.mon.fps.stop()
        else:
            self.mon.fps.start()

    def refresh(self, d, h):
        f = d["fps"]
        self.g.set(f["fps"], f["proc"] or "", color=C["green"])
        self.v["game"].config(text=f["proc"] or t("none"))
        self.v["fg"].config(text=d.get("fg") or t("none"))
        self.v["fps_avg"].config(text=fv(f["avg"]))
        self.v["fps_low"].config(text=fv(f["low"]))
        self.v["frametime"].config(text=fv(f["ft"], "{:.1f}", " ms"))
        self.btn.config(text=t("fps_stop") if f["active"] else t("fps_start"))
        self.btn.accent = C["red"] if f["active"] else C["green"]
        self.btn._paint()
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


class SensorsPage(Page):
    """Tutti i sensori di LibreHardwareMonitor con valore attuale, minimo, massimo e media."""

    def __init__(self, master, mon):
        super().__init__(master)
        self.mon, self.sig, self._last = mon, None, None
        bar = tk.Frame(self.body, bg=C["bg"])
        bar.pack(fill="x", padx=4, pady=(2, 4))
        Btn(bar, "sens_reset", command=mon.stats.reset, accent=C["amber"]).pack(side="right")
        self.filter = tk.StringVar()
        ef = tk.Frame(bar, bg=C["line2"])
        ef.pack(side="left", padx=(0, 10))
        self.entry = tk.Entry(ef, textvariable=self.filter, width=28, bg=C["card2"], fg=C["text"], insertbackground=C["text"],
                              relief="flat", font=F_SMALL, highlightthickness=0, bd=6)
        self.entry.pack(padx=1, pady=1)
        self.filter.trace_add("write", lambda *a: self._refilter())
        self.src = tk.Label(bar, text="", bg=C["bg"], fg=C["dim"], font=F_SMALL)
        self.src.pack(side="left")
        card = RoundCard(self.body, "sensors", pad=12)
        card.pack(fill="x", padx=4, pady=4)
        wrap = tk.Frame(card.b, bg=card.fill)
        wrap.pack(fill="x")
        self.txt = tk.Text(wrap, bg=C["card2"], fg=C["text"], font=F_MONO, bd=0, highlightthickness=0, wrap="none",
                           state="disabled", cursor="arrow", height=26, padx=8, pady=6)
        sb = DarkScroll(wrap, command=self.txt.yview)
        self.txt.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="x", expand=True)
        for tag, col in (("hdr", C["cyan"]), ("cool", C["text"]), ("warm", C["amber"]), ("hot", C["red"]), ("dim", C["dim"])):
            self.txt.tag_config(tag, foreground=col)

    def _refilter(self):
        self.sig = None
        if self._last:
            self.refresh(*self._last)

    def refresh(self, d, h):
        self._last = (d, h)
        sn, st = d.get("sens", {}), d.get("stats", {})
        src = sn.get("source")
        self.src.config(text=t("src_lhm") if src == "lhm" else t("src_acpi") if src == "acpi" else t("src_none"))
        q = self.filter.get().strip().lower()
        rows = [(f"{t('sens_name'):<34}{t('sens_type'):<13}{t('sens_val'):>12}{t('sens_min'):>12}{t('sens_max'):>12}{t('sens_avg'):>12}", "dim")]
        allv = sn.get("all") or []
        if not allv:
            rows += [("", "dim"), (t("sens_none"), "warm")]
        last = None
        for group, name, typ, val, ident in allv:
            if q and q not in name.lower() and q not in group.lower() and q not in typ:
                continue
            if group != last:
                rows += [("", "dim"), (f"[ {group} ]", "hdr")]
                last = group
            s = st.get("s:" + ident)
            tag = "cool"
            if typ == "temperature":
                tag = "hot" if val >= 85 else "warm" if val >= 70 else "cool"
            rows.append((f"  {name[:32]:<32}{typ:<13}{fmt_sensor(typ, val):>12}"
                         f"{fmt_sensor(typ, s[0]) if s else '':>12}{fmt_sensor(typ, s[1]) if s else '':>12}"
                         f"{fmt_sensor(typ, s[2]) if s else '':>12}", tag))
        sig = hash(tuple(rows))
        if sig == self.sig:
            return
        self.sig = sig
        y = self.txt.yview()[0]
        self.txt.config(state="normal")
        self.txt.delete("1.0", "end")
        for text, tag in rows:
            self.txt.insert("end", text + "\n", tag)
        self.txt.config(state="disabled")
        self.txt.yview_moveto(y)



def tweak_tags(tw):
    tags = [t("opt_tag_admin")] if tw.admin else []
    if tw.reboot:
        tags.append(t("opt_tag_reboot"))
    if tw.logout:
        tags.append(t("opt_tag_logout"))
    if tw.risk == "med":
        tags.append(t("opt_tag_med"))
    return tags


class OptPage(Page):
    """Ottimizzazione di Windows per le prestazioni: automatica con un clic oppure voce per voce."""

    def __init__(self, master, app):
        super().__init__(master)
        self.app, self.eng = app, app.opt
        self.vars, self.tagbox = {}, []
        self.need_scan, self.scanning, self.busy, self._lang = True, False, False, LANG
        b = self.body

        # ---- ottimizzazione automatica
        hero = RoundCard(b, pad=18, radius=18, stripe=C["green"])
        hero.pack(fill="x", padx=4, pady=4)
        row = tk.Frame(hero.b, bg=hero.fill)
        row.pack(fill="x")
        self.gauge = Gauge(row, None, size=170, unit="%")
        self.gauge.pack(side="left", padx=(0, 20))
        txt = tk.Frame(row, bg=hero.fill)
        txt.pack(side="left", fill="both", expand=True)
        lbl(txt, "opt_auto_title", fg=C["text"], font=F_H1, bg=hero.fill, anchor="w").pack(anchor="w")
        lbl(txt, "opt_auto_desc", fg=C["dim"], wraplength=700, justify="left", bg=hero.fill).pack(anchor="w", pady=(4, 10))
        btns = tk.Frame(txt, bg=hero.fill)
        btns.pack(anchor="w")
        self.b_auto = Btn(btns, "opt_auto_btn", command=self.auto, accent=C["green"], kind="solid", height=46,
                          font=(FONT + " Semibold", 12), padx=30)
        self.b_auto.pack(side="left")
        Btn(btns, "opt_restore", command=self.restore_all, accent=C["amber"], height=46).pack(side="left", padx=10)
        Btn(btns, "opt_scan", command=self.rescan, height=46).pack(side="left")
        self.status = tk.Label(txt, text="", bg=hero.fill, fg=C["amber"], font=F_SMALL, wraplength=700, justify="left")
        self.status.pack(anchor="w", pady=(8, 0))
        self.score_t = tk.Label(txt, text="", bg=hero.fill, fg=C["dim"], font=F_SMALL)
        self.score_t.pack(anchor="w")
        if not IS_WIN:
            lbl(txt, "opt_not_win", fg=C["red"], bg=hero.fill).pack(anchor="w")
        elif not is_admin():
            lbl(txt, "opt_admin_note", fg=C["dim"], bg=hero.fill).pack(anchor="w")

        # ---- impostazioni singole
        for group, key in (("power", "opt_g_power"), ("gaming", "opt_g_gaming"), ("visual", "opt_g_visual")):
            c = RoundCard(b, key)
            c.pack(fill="x", padx=4, pady=4)
            for tw in self.eng.tweaks:
                if tw.group == group:
                    self._row(c, tw)

        # ---- app all'avvio
        sc = RoundCard(b, "opt_g_startup")
        sc.pack(fill="x", padx=4, pady=4)
        lbl(sc.b, "opt_startup_note", fg=C["dim"], wraplength=900, justify="left", bg=sc.fill).pack(anchor="w", pady=(0, 6))
        self.su_box = tk.Frame(sc.b, bg=sc.fill)
        self.su_box.pack(fill="x")
        self.su_items = None

        # ---- pulizia e memoria
        cc = RoundCard(b, "opt_g_clean")
        cc.pack(fill="x", padx=4, pady=4)
        grid = tk.Frame(cc.b, bg=cc.fill)
        grid.pack(fill="x")
        grid_cols(grid, 2, "cl")
        for i, kind in enumerate(("temp", "recycle", "dns", "ram")):
            cell = tk.Frame(grid, bg=blend(cc.fill, C["bg"], 0.35), highlightbackground=C["line"], highlightthickness=1)
            cell.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
            inner = tk.Frame(cell, bg=cell.cget("bg"))
            inner.pack(fill="both", expand=True, padx=12, pady=10)
            Btn(inner, "opt_clean_" + kind, command=lambda k=kind: self.clean(k), accent=C["cyan"]).pack(anchor="w")
            lbl(inner, f"opt_clean_{kind}_d", fg=C["dim"], wraplength=380, justify="left", bg=cell.cget("bg")).pack(anchor="w", pady=(6, 0))

    # ---- costruzione righe
    def _row(self, card, tw):
        var = tk.BooleanVar(value=False)
        self.vars[tw.id] = var
        bg_ = card.fill
        row = tk.Frame(card.b, bg=bg_)
        row.pack(fill="x", pady=6)
        Toggle(row, var, command=lambda tw=tw: self.toggle(tw), accent=C["green"]).pack(side="left", padx=(0, 12), anchor="n")
        col = tk.Frame(row, bg=bg_)
        col.pack(side="left", fill="x", expand=True)
        top = tk.Frame(col, bg=bg_)
        top.pack(fill="x")
        lbl(top, "opt_t_" + tw.id, fg=C["text"], font=F_BTN, bg=bg_, anchor="w").pack(side="left")
        tagbox = tk.Frame(top, bg=bg_)
        tagbox.pack(side="left", padx=8)
        self.tagbox.append((tagbox, tw))
        lbl(col, "opt_d_" + tw.id, fg=C["dim"], wraplength=820, justify="left", bg=bg_).pack(anchor="w")
        self._fill_tags(tagbox, tw)

    def _fill_tags(self, box, tw):
        for w in box.winfo_children():
            w.destroy()
        for x in tweak_tags(tw):
            Tag(box, x, C["amber"] if tw.risk == "med" and x == t("opt_tag_med") else C["dim"]).pack(side="left", padx=(0, 4))

    def _retag(self):
        self._lang = LANG
        for box, tw in self.tagbox:
            self._fill_tags(box, tw)
        self._startup(self.su_items)

    # ---- stato
    def rescan(self):
        self.need_scan = True

    def _scan(self):
        return {tw.id: self.eng.state(tw) for tw in self.eng.tweaks}, startup_list()

    def _scanned(self, res):
        self.scanning = False
        if not isinstance(res, tuple):
            return
        states, items = res
        for tid, st in states.items():
            if tid in self.vars and st is not None:
                self.vars[tid].set(bool(st))
        known = [s for s in states.values() if s is not None]
        on = sum(1 for s in known if s)
        pct = 100 * on / len(known) if known else None
        col = C["green"] if pct is not None and pct >= 70 else C["amber"] if pct is not None and pct >= 35 else C["red"]
        self.gauge.set(pct, f"{on} / {len(known)}", color=col)
        self.score_t.config(text=f"{t('opt_score')}: {on} / {len(known)}" if known else "")
        self._startup(items)

    def _startup(self, items):
        self.su_items = items
        bg_ = self.su_box.cget("bg")
        for w in self.su_box.winfo_children():
            w.destroy()
        if not items:
            tk.Label(self.su_box, text=t("opt_startup_empty"), bg=bg_, fg=C["dim"], font=F_SMALL).pack(anchor="w")
            return
        for it in items[:14]:
            var = tk.BooleanVar(value=it["enabled"])
            cmd = it["cmd"] if len(it["cmd"]) <= 80 else it["cmd"][:77] + "..."
            r = tk.Frame(self.su_box, bg=bg_)
            r.pack(fill="x", pady=3)
            Toggle(r, var, command=lambda it=it, var=var: self._toggle_startup(it, var), accent=C["cyan"]).pack(side="left", padx=(0, 12))
            tk.Label(r, text=it["name"], bg=bg_, fg=C["text"], font=F_BTN).pack(side="left")
            if it["hive"] == "HKLM" and not is_admin():
                Tag(r, "ADMIN", C["amber"]).pack(side="left", padx=6)
            tk.Label(r, text=cmd, bg=bg_, fg=C["mute"], font=F_SMALL).pack(side="left", padx=8)
        if len(items) > 14:
            tk.Label(self.su_box, text=t("opt_startup_more") + str(len(items) - 14), bg=bg_, fg=C["dim"], font=F_SMALL).pack(anchor="w")

    def _toggle_startup(self, it, var):
        err = startup_set(it["hive"], it["name"], var.get())
        if err:
            var.set(not var.get())
            messagebox.showwarning(APP_NAME, t("opt_err") + err)
        else:
            it["enabled"] = var.get()

    def _set_busy(self, on, text=None):
        self.busy = on
        self.status.config(text=(text or t("opt_working")) if on else (text or ""), fg=C["amber"] if on else C["green"])

    def _fail(self, err):
        self._set_busy(False)
        messagebox.showwarning(APP_NAME, t("opt_err") + (str(err) or "?"))

    def refresh(self, d, h):
        if self._lang != LANG:
            self._retag()
        if self.need_scan and not self.scanning and IS_WIN:
            self.need_scan, self.scanning = False, True
            bg(self, self._scan, self._scanned)

    # ---- singola impostazione
    def toggle(self, tw):
        var = self.vars[tw.id]
        want = var.get()
        if self.busy or not IS_WIN:
            var.set(not want)
            return
        if tw.admin and not is_admin():
            var.set(not want)
            messagebox.showwarning(APP_NAME, t("opt_need_admin"))
            return
        if want and tw.risk == "med" and not messagebox.askokcancel(
                APP_NAME, t("opt_t_" + tw.id) + "\n\n" + t("opt_d_" + tw.id) + "\n\n" + t("opt_confirm_med")):
            var.set(False)
            return
        self._set_busy(True)
        bg(self, lambda: self.eng.apply(tw) if want else self.eng.revert(tw),
           lambda res, tw=tw, want=want: self._toggled(tw, want, res))

    def _toggled(self, tw, want, res):
        if isinstance(res, Exception) or res:
            self.vars[tw.id].set(not want)
            self._fail(res)
        else:
            self._set_busy(False, t("opt_done"))
            if tw.reboot:
                messagebox.showinfo(APP_NAME, t("opt_reboot"))
            elif tw.logout:
                messagebox.showinfo(APP_NAME, t("opt_logout"))
        self.rescan()

    # ---- automatica
    def auto(self):
        if self.busy or not IS_WIN:
            return
        self._set_busy(True)
        bg(self, self.eng.auto_plan, self._auto_confirm)

    def _auto_confirm(self, plan):
        self._set_busy(False)
        if not isinstance(plan, tuple):
            self._fail(plan)
            return
        todo, already, skipped = plan
        lines = [t("opt_auto_confirm")] + [f"  - {t('opt_t_' + tw.id)}" for tw in todo] + [f"  - {t('opt_clean_temp')}"]
        if already:
            lines += ["", t("opt_auto_already")] + [f"  - {t('opt_t_' + tw.id)}" for tw in already]
        if skipped:
            lines += ["", t("opt_auto_skipped")] + [f"  - {t('opt_t_' + tw.id)} ({t(why)})" for tw, why in skipped]
        if not messagebox.askokcancel(APP_NAME, "\n".join(lines) + "\n\n" + t("opt_auto_ask")):
            return
        self._set_busy(True)
        bg(self, lambda: self.eng.auto_run(todo), self._auto_done)

    def _auto_done(self, res):
        self.rescan()
        if not isinstance(res, dict):
            self._fail(res)
            return
        self._set_busy(False, t("opt_done"))
        lines = []
        if res["ok"]:
            lines += [t("opt_r_ok") + ":"] + [f"  - {t('opt_t_' + tw.id)}" for tw in res["ok"]]
        if res["fail"]:
            lines += [t("opt_r_fail") + ":"] + [f"  - {t('opt_t_' + tw.id)}: {err}" for tw, err in res["fail"]]
        lines.append(f"{t('opt_r_temp')}: {fbytes(res['freed'])}")
        (messagebox.showwarning if res["fail"] else messagebox.showinfo)(APP_NAME, t("opt_report") + "\n\n" + "\n".join(lines))

    def restore_all(self):
        if self.busy or not IS_WIN:
            return
        if not self.eng.backup:
            messagebox.showinfo(APP_NAME, t("opt_restore_none"))
            return
        if not messagebox.askokcancel(APP_NAME, t("opt_restore_confirm")):
            return
        self._set_busy(True)
        bg(self, self.eng.restore_all, self._restored)

    def _restored(self, res):
        self.rescan()
        if not isinstance(res, tuple):
            self._fail(res)
            return
        _n, errs = res
        self._set_busy(False, t("opt_done"))
        if errs:
            messagebox.showwarning(APP_NAME, t("opt_err") + "\n".join(errs))
        else:
            messagebox.showinfo(APP_NAME, t("opt_restore_done"))

    # ---- pulizia
    def clean(self, kind):
        if self.busy or not IS_WIN:
            return
        if kind == "recycle" and not messagebox.askokcancel(APP_NAME, t("opt_recycle_confirm")):
            return
        self._set_busy(True)
        fn = {"temp": clean_temp, "recycle": empty_recycle, "dns": flush_dns, "ram": trim_ram}[kind]
        bg(self, fn, lambda res, kind=kind: self._cleaned(kind, res))

    def _cleaned(self, kind, res):
        if isinstance(res, Exception) or (isinstance(res, str) and res):
            self._fail(res)
            return
        text = t("opt_done")
        if kind == "temp":
            text = f"{t('opt_clean_temp')}: {fbytes(res)} {t('opt_freed')}"
        elif kind == "ram":
            text = f"{t('opt_clean_ram')}: {fbytes(res[0])} {t('opt_freed')} ({res[1]})"
        self._set_busy(False, text)


class OcPage(Page):
    """Overclock GPU (NVIDIA NVML / AMD ADL), ventole con curva grafica, limite CPU, profili."""

    def __init__(self, master, app):
        super().__init__(master)
        self.app, self.be = app, app.be
        o = app.settings.setdefault("oc", {})
        self.rng = self.be.power_range() if self.be.ready else None
        self.applied = {}
        b = self.body

        self.banner = RoundCard(b, radius=14, stripe=C["amber"], pad=12)
        self.banner.pack(fill="x", padx=4, pady=(2, 4))
        self.status = tk.Label(self.banner.b, text="", bg=self.banner.fill, fg=C["amber"], font=F_BTN, wraplength=980, justify="left", anchor="w")
        self.status.pack(anchor="w")
        lbl(self.banner.b, "oc_warn", fg=C["dim"], wraplength=980, justify="left", bg=self.banner.fill).pack(anchor="w", pady=(4, 0))

        row = tk.Frame(b, bg=C["bg"])
        row.pack(fill="x")
        grid_cols(row, 2, "o")
        left, right = RoundCard(row, "oc_gpu"), RoundCard(row, "oc_fan")
        left.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        right.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)

        pmin, pmax = (self.rng["min"], self.rng["max"]) if self.rng else (50, 450)
        pdef = o.get("power") if o.get("power") is not None else (self.rng["cur"] if self.rng else 100)
        clo, chi = self.be.core_limits
        mlo, mhi = self.be.mem_limits
        self.v_power = tk.IntVar(value=int(clamp(pdef, pmin, pmax)))
        self.v_core = tk.IntVar(value=int(clamp(o.get("core", 0), clo, chi)))
        self.v_mem = tk.IntVar(value=int(clamp(o.get("mem", 0), mlo, mhi)))
        pkey = "oc_power_pct" if self.be.power_unit == "%" else "oc_power_w"
        unit = "%" if self.be.power_unit == "%" else " W"
        self.sliders = []
        for key, var, lo, hi, step, fmt, col in (
                (pkey, self.v_power, pmin, pmax, 1, "{:.0f}" + unit, C["violet"]),
                ("oc_core", self.v_core, clo, chi, 5, "{:+.0f} MHz", C["cyan"]),
                ("oc_mem", self.v_mem, mlo, mhi, 5 if self.be.vendor == "amd" else 10, "{:+.0f} MHz", C["pink"])):
            lbl(left.b, key, fg=C["dim"], bg=left.fill).pack(anchor="w", pady=(8, 0))
            s = Slider(left.b, var, lo, hi, step, fmt, accent=col)
            s.pack(fill="x")
            self.sliders.append(s)
        if not self.be.ready:
            for s in self.sliders:
                s.config(state="disabled")
        elif not self.rng:
            self.sliders[0].config(state="disabled")

        btns = tk.Frame(left.b, bg=left.fill)
        btns.pack(fill="x", pady=(14, 6))
        Btn(btns, "oc_apply", command=self.apply_gpu, accent=C["amber"], kind="solid", height=38).pack(side="left", padx=(0, 8))
        Btn(btns, "oc_reset", command=self.reset_all, accent=C["red"], height=38).pack(side="left")
        rx = tk.Frame(left.b, bg=left.fill)
        rx.pack(fill="x", pady=4)
        self.v_rexit = tk.BooleanVar(value=bool(o.get("reset_exit", True)))
        Toggle(rx, self.v_rexit, accent=C["green"]).pack(side="left", padx=(0, 10))
        lbl(rx, "oc_reset_exit", fg=C["text"], bg=left.fill).pack(side="left")
        for key, fn in (("oc_profile_load", self.load_profile), ("oc_profile_save", self.save_profile)):
            pr = tk.Frame(left.b, bg=left.fill)
            pr.pack(fill="x", pady=(8, 0))
            lbl(pr, key, fg=C["dim"], bg=left.fill).pack(side="left", padx=(0, 10))
            for n in (1, 2, 3):
                Btn(pr, text=str(n), command=lambda n=n, fn=fn: fn(n), height=30, padx=12).pack(side="left", padx=2)

        # ---- ventole
        self.v_mode = tk.StringVar(value=o.get("fan_mode", "auto"))
        Segmented(right.b, [("auto", "oc_fan_auto"), ("manual", "oc_fan_manual"), ("curve", "oc_fan_curve")],
                  self.v_mode, accent=C["cyan"]).pack(anchor="w")
        self.v_mode.trace_add("write", lambda *a: self._mode_changed())
        self.v_fan = tk.IntVar(value=int(o.get("fan_manual", 50)))
        lbl(right.b, "oc_fan_pct", fg=C["dim"], bg=right.fill).pack(anchor="w", pady=(10, 0))
        self.s_fan = Slider(right.b, self.v_fan, 30, 100, 1, "{:.0f} %", accent=C["green"])
        self.s_fan.pack(fill="x")
        lbl(right.b, "oc_curve", fg=C["dim"], bg=right.fill).pack(anchor="w", pady=(8, 2))
        self.curve = CurveEditor(right.b, o.get("curve") or DEFAULT_CURVE)
        self.curve.pack(fill="x")
        if not self.be.software_fan:
            lbl(right.b, "oc_fan_note_hw", fg=C["dim"], wraplength=470, justify="left", bg=right.fill).pack(anchor="w", pady=(6, 0))
        self.live = tk.Label(right.b, text="", bg=right.fill, fg=C["green"], font=F_MONO, justify="left")
        self.live.pack(anchor="w", pady=(8, 0))
        self._mode_changed()

        # ---- CPU e ventole di sistema
        row2 = tk.Frame(b, bg=C["bg"])
        row2.pack(fill="x")
        grid_cols(row2, 2, "o2")
        cc, fc = RoundCard(row2, "oc_cpu"), RoundCard(row2, "oc_sysfans")
        cc.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        fc.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        self.v_cpu = tk.IntVar(value=int(o.get("cpu_max", 100)))
        lbl(cc.b, "oc_cpu_max", fg=C["dim"], bg=cc.fill).pack(anchor="w")
        Slider(cc.b, self.v_cpu, 50, 100, 1, "{:.0f} %", accent=C["amber"]).pack(fill="x")
        Btn(cc.b, "oc_cpu_apply", command=self.apply_cpu).pack(anchor="w", pady=8)
        lbl(cc.b, "oc_cpu_note", fg=C["dim"], wraplength=470, justify="left", bg=cc.fill).pack(anchor="w")
        self.fans = tk.Label(fc.b, text="", bg=fc.fill, fg=C["text"], font=F_MONO, justify="left", anchor="w")
        self.fans.pack(anchor="w", pady=(0, 6))
        lbl(fc.b, "oc_sysfans_note", fg=C["dim"], wraplength=470, justify="left", bg=fc.fill).pack(anchor="w")

    def _mode_changed(self):
        m = self.v_mode.get()
        self.s_fan.config(state="normal" if (m == "manual" and self.be.ready) else "disabled")
        self.curve.set_enabled(m == "curve" and self.be.ready)

    def gather(self):
        return {"power": self.v_power.get() if self.rng else None, "core": self.v_core.get(),
                "mem": self.v_mem.get(), "fan_mode": self.v_mode.get(), "fan_manual": self.v_fan.get(),
                "curve": self._curve(), "cpu_max": self.v_cpu.get(), "reset_exit": self.v_rexit.get()}

    def _curve(self):
        return FanCurve(self.curve.get() or DEFAULT_CURVE).points

    def _set_vars(self, p):
        if p.get("power") is not None and self.rng:
            self.v_power.set(int(clamp(p["power"], self.rng["min"], self.rng["max"])))
        self.v_core.set(int(p.get("core", 0)))
        self.v_mem.set(int(p.get("mem", 0)))
        self.v_mode.set(p.get("fan_mode", "auto"))
        self.v_fan.set(int(p.get("fan_manual", 50)))
        self.curve.set(p.get("curve") or DEFAULT_CURVE)
        self.v_cpu.set(int(p.get("cpu_max", 100)))

    # ---- profili
    def save_profile(self, n):
        o = self.app.settings.setdefault("oc", {})
        o.setdefault("profiles", {})[str(n)] = self.gather()
        save_settings(self.app.settings)
        messagebox.showinfo(APP_NAME, f"{t('oc_profile_saved')} ({n})")

    def load_profile(self, n):
        p = self.app.settings.get("oc", {}).get("profiles", {}).get(str(n))
        if not p:
            messagebox.showinfo(APP_NAME, t("oc_profile_empty"))
            return
        self._set_vars(p)
        messagebox.showinfo(APP_NAME, f"{t('oc_profile_loaded')} ({n})")

    # ---- applicazione
    def _precheck(self):
        if not self.be.ready:
            messagebox.showerror(APP_NAME, t("oc_no_nvml") + self.be.err)
            return False
        if IS_WIN and self.be.needs_admin and not is_admin():
            messagebox.showwarning(APP_NAME, t("oc_need_admin"))
            return False
        if not getattr(self.be, "od_enabled", True):
            messagebox.showwarning(APP_NAME, t("oc_amd_tuning"))
            return False
        return True

    def apply_gpu(self):
        if not self._precheck():
            return
        p = self.gather()
        fan = {"auto": t("oc_fan_auto"), "manual": f"{t('oc_fan_manual')} {p['fan_manual']}%",
               "curve": t("oc_fan_curve") + " " + " ".join(f"{a}C:{b}%" for a, b in p["curve"])}[p["fan_mode"]]
        lines = ([f"{t('oc_conf_power')}: {p['power']} {self.be.power_unit}"] if p["power"] is not None else []) + [
            f"{t('oc_conf_core')}: {p['core']:+d} MHz", f"{t('oc_conf_mem')}: {p['mem']:+d} MHz", f"{t('oc_conf_fan')}: {fan}"]
        if not messagebox.askokcancel(APP_NAME, t("oc_warn") + "\n\n" + "\n".join(lines) + "\n\n" + t("oc_confirm")):
            return
        errs = []
        if p["power"] is not None:
            errs.append(self.be.set_power(p["power"]))
        errs.append(self.be.set_core_offset(p["core"]))
        errs.append(self.be.set_mem_offset(p["mem"]))
        self.app.set_fan_mode(p["fan_mode"], p["fan_manual"], p["curve"], errs)
        errs = [e for e in errs if e]
        o = self.app.settings.setdefault("oc", {})
        o.update({k: v for k, v in p.items() if k != "cpu_max"})
        save_settings(self.app.settings)
        self.app.oc_dirty = True
        self.applied = {"power": p["power"], "core": p["core"], "mem": p["mem"], "fan": fan}
        if errs:
            messagebox.showwarning(APP_NAME, t("oc_error") + "\n".join(errs))
        else:
            messagebox.showinfo(APP_NAME, t("oc_applied"))

    def apply_cpu(self):
        if IS_WIN and not is_admin():
            messagebox.showwarning(APP_NAME, t("oc_need_admin"))
            return
        err = set_cpu_max_state(self.v_cpu.get())
        self.app.settings.setdefault("oc", {})["cpu_max"] = self.v_cpu.get()
        save_settings(self.app.settings)
        self.app.oc_dirty = self.app.oc_dirty or self.v_cpu.get() < 100
        if err:
            messagebox.showwarning(APP_NAME, t("oc_error") + err)
        else:
            messagebox.showinfo(APP_NAME, t("oc_applied"))

    def reset_all(self, silent=False):
        errs = self.app.reset_hw()
        self.v_core.set(0)
        self.v_mem.set(0)
        self.v_mode.set("auto")
        self.v_cpu.set(100)
        if self.rng:
            self.v_power.set(self.rng["default"])
        self.applied = {}
        if not silent:
            if errs:
                messagebox.showwarning(APP_NAME, t("oc_error") + "\n".join(errs))
            else:
                messagebox.showinfo(APP_NAME, t("oc_reset_done"))

    # ---- aggiornamento live
    def refresh(self, d, h):
        col = C["amber"]
        if not self.be.ready:
            msg = t("oc_no_nvml") + self.be.err
        elif IS_WIN and self.be.needs_admin and not is_admin():
            msg = t("oc_need_admin")
        elif not getattr(self.be, "od_enabled", True):
            msg = t("oc_amd_tuning")
        elif self.app.fan_err:
            msg, col = t("oc_fan_err") + self.app.fan_err, C["red"]
        else:
            a = self.applied
            pw = a.get("power") if a.get("power") is not None else "-"
            txt = f"{pw} {self.be.power_unit} | {a['core']:+d} / {a['mem']:+d} MHz | {a['fan']}" if a else t("oc_none_applied")
            gn = f" - {self.be.gpu_name}" if getattr(self.be, "gpu_name", "") else ""
            msg, col = f"{t('oc_ready')}[{self.be.label}{gn}] {t('oc_status')}: {txt}", C["green"]
        self.status.config(text=msg, fg=col)
        self.banner.set_stripe(col)
        g = d["gpus"][0] if d["gpus"] else {}
        st = d.get("stats", {})
        self.live.config(text=(
            f"{t('oc_live')}: {fv(g.get('temp'), '{:.0f}', ' C')}  {fv(g.get('power'), '{:.0f}', ' W')}"
            + (f" / {g['limit']:.0f} W" if g.get("limit") else "") + "\n"
            f"{t('clock_core')}: {fv(g.get('core'), '{:.0f}', ' MHz')}  {t('clock_mem')}: {fv(g.get('mem'), '{:.0f}', ' MHz')}\n"
            f"{t('fan')}: {fv(g.get('fan'), '{:.0f}', ' %')}  {t('stat_temp')}: {frange(st.get('g0_temp'), ' C')}"))
        temp = g.get("temp")
        if temp is not None:
            self.curve.set_live(temp, safe_fan(temp, FanCurve(self.curve.get()).target(temp)))
        fans = d.get("sens", {}).get("fans") or []
        self.fans.config(text="\n".join(f"{n[:30]:<30} {v:6.0f} RPM" for n, v in fans[:10]) or t("none"))



# ------------------------------------------------------------------ funzioni di sistema (impostazioni)
def autostart_enabled():
    if not IS_WIN:
        return False
    return reg_read("HKCU", RUN_KEY, "PowerControl")[0]


def autostart_set(on):
    """Avvia PowerControl con Windows (chiave Run dell'utente). Restituisce "" o l'errore."""
    try:
        if on:
            if FROZEN:
                cmd = f'"{sys.executable}"'
            else:
                py = sys.executable
                pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
                cmd = f'"{pyw if os.path.isfile(pyw) else py}" "{os.path.abspath(__file__)}"'
            reg_write("HKCU", RUN_KEY, "PowerControl", cmd, REG_SZ)
        else:
            reg_delete("HKCU", RUN_KEY, "PowerControl")
    except OSError as e:
        return oserr(e)
    return ""


def open_path(path):
    try:
        if IS_WIN:
            os.startfile(path)  # noqa: S606
            return True
    except OSError:
        pass
    return False


def build_report(app):
    """Testo con tutte le informazioni correnti del sistema (da allegare a una richiesta di supporto)."""
    d = app.mon.snapshot[0] or {}
    L = [f"{APP_NAME} {APP_VERSION} - report {time.strftime('%Y-%m-%d %H:%M:%S')}",
         f"OS: {platform.platform()}   Python: {platform.python_version()}   Admin: {is_admin() if IS_WIN else 'n/a'}", ""]
    if d:
        c, r = d["cpu"], d["ram"]
        L += ["[CPU]", f"  {c['name']}  ({c['phys']}C/{c['log']}T)",
              f"  load {c['pct']:.0f}%  freq {fv(c['freq'], '{:.0f}', ' MHz')}  temp {fv(c['temp'], '{:.0f}', ' C')}  power {fv(c['power'], '{:.0f}', ' W')}",
              "", "[RAM]", f"  {fbytes(r['used'])} / {fbytes(r['total'])} ({r['pct']:.0f}%)   swap {fbytes(r['swap_used'])} / {fbytes(r['swap_total'])}", "", "[GPU]"]
        for g in d["gpus"]:
            L.append(f"  {g['name']} ({g.get('vendor')}) util {fv(g.get('util'), '{:.0f}', '%')} temp {fv(g.get('temp'), '{:.0f}', ' C')} "
                     f"hotspot {fv(g.get('hotspot'), '{:.0f}', ' C')} power {fv(g.get('power'), '{:.0f}', ' W')} "
                     f"core {fv(g.get('core'), '{:.0f}', ' MHz')} mem {fv(g.get('mem'), '{:.0f}', ' MHz')} "
                     f"vram {fv(g.get('vram_used'), '{:.0f}', ' MB')}/{fv(g.get('vram_total'), '{:.0f}', ' MB')} driver {g.get('driver')}")
        L += ["", "[DISKS]"] + [f"  {x['mp']} {fbytes(x['used'])} / {fbytes(x['total'])} ({x['pct']:.0f}%)" for x in d["disks"]]
        sens = d.get("sens", {}).get("all") or []
        if sens:
            L += ["", "[SENSORS]"] + [f"  [{g}] {n}: {fmt_sensor(ty, v)}" for g, n, ty, v, _i in sens]
    L += ["", "[OVERCLOCK]", f"  backend: {app.be.label} ready={app.be.ready} {app.be.err}",
          f"  applied/dirty: {app.oc_dirty}   fan mode: {app.fan_mode}", "", "[OPTIMIZATION]"]
    for tw in app.opt.tweaks:
        L.append(f"  {tw.id}: {app.opt.state(tw) if IS_WIN else 'n/a'}")
    return "\n".join(L) + "\n"


class SettingsPage(Page):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        ui = app.ui
        b = self.body
        wrap = tk.Frame(b, bg=C["bg"])
        wrap.pack(fill="x")
        grid_cols(wrap, 2, "s")
        left, right = tk.Frame(wrap, bg=C["bg"]), tk.Frame(wrap, bg=C["bg"])
        left.grid(row=0, column=0, sticky="nsew")
        right.grid(row=0, column=1, sticky="nsew")

        # ---- lingua e aggiornamento
        c = RoundCard(left, "st_general")
        c.pack(fill="x", padx=4, pady=4)
        lbl(c.b, "st_lang", fg=C["dim"], bg=c.fill).pack(anchor="w")
        Segmented(c.b, [("it", "Italiano"), ("en", "English")], app.v_lang, command=lambda: app.set_lang(app.v_lang.get())).pack(anchor="w", pady=(4, 10))
        lbl(c.b, "st_refresh", fg=C["dim"], bg=c.fill).pack(anchor="w")
        self.v_int = tk.StringVar(value=str(ui.get("interval", 1.0)))
        Segmented(c.b, [("0.5", "0.5 s"), ("1.0", "1 s"), ("2.0", "2 s"), ("5.0", "5 s")], self.v_int, command=self._interval).pack(anchor="w", pady=(4, 4))

        # ---- allarmi
        c = RoundCard(left, "st_alerts")
        c.pack(fill="x", padx=4, pady=4)
        self.v_cw, self.v_gw = tk.IntVar(value=CFG["cpu_warn"]), tk.IntVar(value=CFG["gpu_warn"])
        lbl(c.b, "st_cpu_warn", fg=C["dim"], bg=c.fill).pack(anchor="w")
        Slider(c.b, self.v_cw, 60, 105, 1, "{:.0f}\u00b0C", accent=C["amber"], command=self._alerts).pack(fill="x")
        lbl(c.b, "st_gpu_warn", fg=C["dim"], bg=c.fill).pack(anchor="w", pady=(6, 0))
        Slider(c.b, self.v_gw, 60, 105, 1, "{:.0f}\u00b0C", accent=C["red"], command=self._alerts).pack(fill="x")
        row = tk.Frame(c.b, bg=c.fill)
        row.pack(fill="x", pady=(8, 0))
        self.v_beep = tk.BooleanVar(value=bool(ui.get("beep", False)))
        Toggle(row, self.v_beep, command=self._alerts, accent=C["green"]).pack(side="left", padx=(0, 10))
        lbl(row, "st_beep", fg=C["text"], bg=c.fill).pack(side="left")

        # ---- overlay
        c = RoundCard(left, "st_overlay")
        c.pack(fill="x", padx=4, pady=4)
        ov = ui.setdefault("overlay", {})
        self.v_alpha = tk.IntVar(value=int(ov.get("alpha", 85)))
        lbl(c.b, "st_alpha", fg=C["dim"], bg=c.fill).pack(anchor="w")
        Slider(c.b, self.v_alpha, 30, 100, 5, "{:.0f} %", accent=C["violet"], command=self._overlay).pack(fill="x")
        self.v_ov = {}
        for k in ("fps", "cpu", "gpu", "ram"):
            r = tk.Frame(c.b, bg=c.fill)
            r.pack(fill="x", pady=2)
            self.v_ov[k] = tk.BooleanVar(value=bool(ov.get(k, True)))
            Toggle(r, self.v_ov[k], command=self._overlay, accent=C["violet"]).pack(side="left", padx=(0, 10))
            lbl(r, "st_ov_" + k, fg=C["text"], bg=c.fill).pack(side="left")

        # ---- sistema
        c = RoundCard(right, "st_system")
        c.pack(fill="x", padx=4, pady=4)
        r = tk.Frame(c.b, bg=c.fill)
        r.pack(fill="x")
        self.v_auto = tk.BooleanVar(value=autostart_enabled())
        Toggle(r, self.v_auto, command=self._autostart, accent=C["green"]).pack(side="left", padx=(0, 10), anchor="n")
        col = tk.Frame(r, bg=c.fill)
        col.pack(side="left", fill="x", expand=True)
        lbl(col, "st_autostart", fg=C["text"], font=F_BTN, bg=c.fill).pack(anchor="w")
        lbl(col, "st_autostart_d", fg=C["dim"], wraplength=420, justify="left", bg=c.fill).pack(anchor="w")
        bt = tk.Frame(c.b, bg=c.fill)
        bt.pack(fill="x", pady=(12, 2))
        Btn(bt, "st_report", command=self.export_report, accent=C["cyan"]).pack(side="left", padx=(0, 8))
        Btn(bt, "st_open_data", command=lambda: open_path(DATA_DIR)).pack(side="left", padx=(0, 8))
        Btn(bt, "st_open_log", command=self.open_log).pack(side="left")
        lbl(c.b, "st_report_d", fg=C["dim"], wraplength=440, justify="left", bg=c.fill).pack(anchor="w", pady=(8, 0))
        self.rep = tk.Label(c.b, text="", bg=c.fill, fg=C["green"], font=F_SMALL, wraplength=440, justify="left")
        self.rep.pack(anchor="w")

        # ---- informazioni
        c = RoundCard(right, pad=18, radius=18, stripe=C["cyan"])
        c.pack(fill="x", padx=4, pady=4)
        row = tk.Frame(c.b, bg=c.fill)
        row.pack(fill="x")
        self.logo = logo_image(128)
        if self.logo:
            tk.Label(row, image=self.logo, bg=c.fill).pack(side="left", padx=(0, 16))
        col = tk.Frame(row, bg=c.fill)
        col.pack(side="left", fill="both", expand=True)
        nm = tk.Frame(col, bg=c.fill)
        nm.pack(anchor="w")
        tk.Label(nm, text="Power", bg=c.fill, fg=C["text"], font=(FONT + " Semibold", 22)).pack(side="left")
        tk.Label(nm, text="Control", bg=c.fill, fg=C["cyan"], font=(FONT + " Semibold", 22)).pack(side="left")
        tk.Label(col, text=f"v{APP_VERSION}", bg=c.fill, fg=C["green"], font=F_BTN).pack(anchor="w")
        lbl(col, "st_tag", fg=C["dim"], font=F_SMALL, bg=c.fill).pack(anchor="w", pady=(2, 8))
        self.sysinfo = tk.Label(col, text="", bg=c.fill, fg=C["dim"], font=F_SMALL, justify="left", anchor="w", wraplength=330)
        self.sysinfo.pack(anchor="w")
        lbl(c.b, "st_license", fg=C["mute"], font=F_TINY, bg=c.fill).pack(anchor="w", pady=(10, 0))

    def _interval(self):
        v = float(self.v_int.get())
        self.app.ui["interval"] = v
        CFG["interval"] = v
        self.app.mon.interval = v
        save_settings(self.app.settings)

    def _alerts(self):
        CFG["cpu_warn"], CFG["gpu_warn"], CFG["beep"] = self.v_cw.get(), self.v_gw.get(), self.v_beep.get()
        ui = self.app.ui
        ui["cpu_warn"], ui["gpu_warn"], ui["beep"] = CFG["cpu_warn"], CFG["gpu_warn"], CFG["beep"]
        save_settings(self.app.settings)

    def _overlay(self):
        ov = self.app.ui.setdefault("overlay", {})
        ov["alpha"] = self.v_alpha.get()
        for k, v in self.v_ov.items():
            ov[k] = v.get()
        save_settings(self.app.settings)
        if self.app.overlay:
            self.app.overlay.apply_cfg()

    def _autostart(self):
        want = self.v_auto.get()
        if want and not messagebox.askokcancel(APP_NAME, t("st_autostart_confirm")):
            self.v_auto.set(False)
            return
        err = autostart_set(want)
        if err:
            self.v_auto.set(not want)
            messagebox.showwarning(APP_NAME, t("opt_err") + err)

    def export_report(self):
        try:
            folder = os.path.join(DATA_DIR, "reports")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, time.strftime("PowerControl_report_%Y%m%d_%H%M%S.txt"))
            with open(path, "w", encoding="utf-8") as f:
                f.write(build_report(self.app))
        except OSError as e:
            messagebox.showwarning(APP_NAME, t("opt_err") + str(e))
            return
        self.rep.config(text=t("st_saved_report") + path)
        open_path(folder)

    def open_log(self):
        if os.path.isfile(ERROR_LOG):
            open_path(ERROR_LOG)
        else:
            self.rep.config(text=t("st_no_log"))

    def refresh(self, d, h):
        c, r = d["cpu"], d["ram"]
        g = d["gpus"][0]["name"] if d["gpus"] else t("no_gpu")
        self.sysinfo.config(text=f"{platform.system()} {platform.release()}\n{c['name']}\n{g}\nRAM {r['total'] / 2 ** 30:.0f} GB   Python {platform.python_version()}")


# ------------------------------------------------------------------ overlay
class Overlay(tk.Toplevel):
    COLORS = {"fps": "green", "cpu": "cyan", "gpu": "violet", "ram": "pink"}

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.key = "#010203"
        try:
            self.attributes("-transparentcolor", self.key)
            bgc = self.key
        except tk.TclError:
            bgc = C["bg"]
        self.configure(bg=bgc)
        self.cv = tk.Canvas(self, bg=bgc, highlightthickness=0, width=220, height=60)
        self.cv.pack()
        pos = app.ui.get("overlay", {}).get("pos") or ""
        self._placed = bool(re.fullmatch(r"\+-?\d+\+-?\d+", pos))
        self.geometry(pos if self._placed else "+20+20")
        self.apply_cfg()
        for w in (self, self.cv):
            w.bind("<ButtonPress-1>", self._start)
            w.bind("<B1-Motion>", self._move)
            w.bind("<ButtonRelease-1>", self._save)
            w.bind("<Button-3>", lambda e: app.toggle_overlay())

    def apply_cfg(self):
        try:
            self.attributes("-alpha", self.app.ui.get("overlay", {}).get("alpha", 85) / 100)
        except tk.TclError:
            pass

    def _start(self, e):
        self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _move(self, e):
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _save(self, _e):
        self.app.ui.setdefault("overlay", {})["pos"] = f"+{self.winfo_x()}+{self.winfo_y()}"
        save_settings(self.app.settings)

    def update_text(self, d):
        ov = self.app.ui.get("overlay", {})
        rows = []
        f = d["fps"]
        if ov.get("fps", True) and f.get("fps"):
            rows.append(("fps", "FPS", f"{f['fps']:.0f}" + (f"   1% {f['low']:.0f}" if f.get("low") else "")))
        c = d["cpu"]
        if ov.get("cpu", True):
            rows.append(("cpu", "CPU", f"{c['pct']:3.0f}%" + (f"  {c['temp']:.0f}\u00b0" if c["temp"] else "") +
                         (f"  {c['freq'] / 1000:.1f}GHz" if c["freq"] else "")))
        if ov.get("gpu", True) and d["gpus"]:
            g = d["gpus"][0]
            rows.append(("gpu", "GPU", f"{g.get('util') or 0:3.0f}%" + (f"  {g['temp']:.0f}\u00b0" if g.get("temp") else "") +
                         (f"  {g['power']:.0f}W" if g.get("power") else "") + (f"  {g['fan']:.0f}%" if g.get("fan") is not None else "")))
        r = d["ram"]
        if ov.get("ram", True):
            rows.append(("ram", "RAM", f"{r['used'] / 2 ** 30:.1f}/{r['total'] / 2 ** 30:.0f} GB"))
        fn, fb = ("Consolas", 12, "bold"), ("Consolas", 11, "bold")
        w = max([ft(fn).measure(f"{a} {b}") for _k, a, b in rows] + [90]) + 44
        h = 14 + 24 * len(rows)
        self.cv.configure(width=w, height=h)
        if not self._placed:   # prima volta: in alto a destra dello schermo
            self._placed = True
            self.geometry(f"+{max(0, self.winfo_screenwidth() - w - 24)}+24")
        self.cv.delete("all")
        rrect(self.cv, 1, 1, w - 1, h - 1, 12, fill=C["bg"], outline=C["line2"])
        for i, (k, a, b) in enumerate(rows):
            y = 19 + 24 * i
            col = C[self.COLORS[k]]
            self.cv.create_oval(12, y - 4, 20, y + 4, fill=col, outline="")
            self.cv.create_text(28, y, anchor="w", text=a, fill=col, font=fn)
            self.cv.create_text(28 + ft(fn).measure(a + " "), y, anchor="w", text=b, fill=C["text"], font=fb)


# ------------------------------------------------------------------ barra laterale
def draw_icon(cv, name, cx, cy, col):
    w = 1.7
    if name == "dash":
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            rrect(cv, cx + dx * 5 - 4, cy + dy * 5 - 4, cx + dx * 5 + 4, cy + dy * 5 + 4, 2, fill=col, outline="")
    elif name == "cpu":
        cv.create_rectangle(cx - 6, cy - 6, cx + 6, cy + 6, outline=col, width=w)
        cv.create_rectangle(cx - 2, cy - 2, cx + 2, cy + 2, outline=col, width=w)
        for o in (-3, 3):
            cv.create_line(cx + o, cy - 9, cx + o, cy - 6, fill=col, width=w)
            cv.create_line(cx + o, cy + 6, cx + o, cy + 9, fill=col, width=w)
            cv.create_line(cx - 9, cy + o, cx - 6, cy + o, fill=col, width=w)
            cv.create_line(cx + 6, cy + o, cx + 9, cy + o, fill=col, width=w)
    elif name == "gpu":
        cv.create_rectangle(cx - 9, cy - 6, cx + 9, cy + 4, outline=col, width=w)
        cv.create_oval(cx - 3, cy - 4, cx + 5, cy + 2, outline=col, width=w)
        cv.create_line(cx - 8, cy + 4, cx - 8, cy + 8, fill=col, width=w)
        cv.create_line(cx - 8, cy + 8, cx - 1, cy + 8, fill=col, width=w)
    elif name == "ram":
        cv.create_rectangle(cx - 9, cy - 5, cx + 9, cy + 3, outline=col, width=w)
        for o in (-5, 0, 5):
            cv.create_line(cx + o, cy - 2, cx + o, cy + 1, fill=col, width=w)
        for o in (-6, -2, 2, 6):
            cv.create_line(cx + o, cy + 3, cx + o, cy + 7, fill=col, width=w)
    elif name == "io":
        cv.create_oval(cx - 7, cy - 8, cx + 7, cy - 3, outline=col, width=w)
        cv.create_line(cx - 7, cy - 5, cx - 7, cy + 5, fill=col, width=w)
        cv.create_line(cx + 7, cy - 5, cx + 7, cy + 5, fill=col, width=w)
        cv.create_arc(cx - 7, cy + 2, cx + 7, cy + 8, start=180, extent=180, style="arc", outline=col, width=w)
        cv.create_arc(cx - 7, cy - 3, cx + 7, cy + 3, start=180, extent=180, style="arc", outline=col, width=w)
    elif name == "fps":
        rrect(cv, cx - 9, cy - 5, cx + 9, cy + 6, 5, fill="", outline=col, width=w)
        cv.create_line(cx - 5, cy - 1, cx - 5, cy + 3, fill=col, width=w)
        cv.create_line(cx - 7, cy + 1, cx - 3, cy + 1, fill=col, width=w)
        cv.create_oval(cx + 3, cy - 1, cx + 5, cy + 1, fill=col, outline="")
        cv.create_oval(cx + 6, cy + 1, cx + 8, cy + 3, fill=col, outline="")
    elif name == "sens":
        rrect(cv, cx - 2, cy - 9, cx + 2, cy + 3, 2, fill="", outline=col, width=w)
        cv.create_oval(cx - 5, cy, cx + 5, cy + 10, outline=col, width=w, fill=col)
    elif name == "opt":
        cv.create_polygon(cx + 3, cy - 10, cx - 6, cy + 1, cx - 1, cy + 1, cx - 3, cy + 10, cx + 6, cy - 2, cx + 1, cy - 2,
                          fill=col, outline="")
    elif name == "oc":
        cv.create_arc(cx - 10, cy - 9, cx + 10, cy + 11, start=-30, extent=240, style="arc", outline=col, width=w)
        cv.create_line(cx, cy + 1, cx + 5, cy - 5, fill=col, width=w + 0.5)
        cv.create_oval(cx - 2, cy - 1, cx + 2, cy + 3, fill=col, outline="")
    elif name == "settings":
        cv.create_oval(cx - 5, cy - 5, cx + 5, cy + 5, outline=col, width=w)
        cv.create_oval(cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5, fill=col, outline="")
        for k in range(8):
            a = math.radians(k * 45)
            cv.create_line(cx + 6.5 * math.cos(a), cy + 6.5 * math.sin(a), cx + 9 * math.cos(a), cy + 9 * math.sin(a), fill=col, width=w + 0.6)


class NavItem(tk.Canvas):
    def __init__(self, master, key, icon, command, accent=None):
        super().__init__(master, width=210, height=40, bg=C["side"], highlightthickness=0, cursor="hand2")
        self.key, self.icon, self.cmd = key, icon, command
        self.accent, self.active, self.hover = accent or C["cyan"], False, False
        self.bind("<Button-1>", lambda e: self.cmd())
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False))
        REG.append((self, key))
        self._paint()

    def retext(self):
        self._paint()

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self._paint()

    def set_active(self, on):
        self._set(active=on)

    def _paint(self):
        self.delete("all")
        if self.active:
            rrect(self, 2, 2, 208, 38, 11, fill=blend(C["side"], self.accent, 0.15), outline=blend(C["side"], self.accent, 0.3))
            rrect(self, 2, 11, 6, 29, 2, fill=self.accent, outline="")
        elif self.hover:
            rrect(self, 2, 2, 208, 38, 11, fill=blend(C["side"], C["text"], 0.05), outline="")
        col = self.accent if self.active else (C["text"] if self.hover else C["dim"])
        draw_icon(self, self.icon, 28, 20, col)
        self.create_text(50, 20, anchor="w", text=t(self.key), fill=C["text"] if (self.active or self.hover) else C["dim"],
                         font=F_BTN if not self.active else (FONT + " Semibold", 10))


NAV = [("dash", "dash", None), ("cpu", "cpu", None), ("gpu", "gpu", None), ("ram", "ram", None), ("io", "io", None),
       ("fps", "fps", None), ("sens", "sens", None), ("opt", "opt", C["green"]), ("oc", "oc", C["amber"]),
       ("settings", "settings", C["violet"])]


# ------------------------------------------------------------------ applicazione
class App(tk.Tk):
    def __init__(self):
        global LANG
        super().__init__()
        self.settings = load_settings()
        self.ui = self.settings.setdefault("ui", {})
        LANG = self.settings.get("lang") or default_lang()
        self.v_lang = tk.StringVar(value=LANG)
        for k, kk in (("cpu_warn", "cpu_warn"), ("gpu_warn", "gpu_warn"), ("beep", "beep"), ("interval", "interval")):
            if k in self.ui:
                CFG[kk] = self.ui[k]
        self.title(f"{APP_NAME} {APP_VERSION}")
        geo = str(self.settings.get("geometry") or "")
        self.geometry(geo if re.fullmatch(r"\d+x\d+(\+-?\d+\+-?\d+)?", geo) else "1340x880")
        self.minsize(1180, 740)
        self.configure(bg=C["bg"])
        dark_titlebar(self)
        self._set_icon()
        self.opt = OptEngine(self.settings)
        # overclock / ventole
        nv = Nvml()
        if nv.load():
            self.be = nv
        else:
            amd = AmdOd8()
            if amd.load():
                self.be = amd
            else:
                self.be = nv
                nv.err = f"NVIDIA: {nv.err} | AMD: {amd.err}"
        self.fan_mode, self.fan_manual, self.curve = "auto", 50, FanCurve()
        self.last_fan, self.fan_err, self.oc_dirty, self.crit_done = None, "", False, False
        self.last_beep = 0.0
        self.mon = Monitor()
        self.mon.interval = float(CFG["interval"])
        self.mon.start()
        self.overlay = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        last = self.ui.get("last_page")
        self.show(last if last in self.pages else "dash")
        self.after(800, self.tick)

    def _set_icon(self):
        try:
            self.icon_img = logo_image(128)
            if self.icon_img:
                self.iconphoto(True, self.icon_img)
        except tk.TclError:
            pass

    def report_callback_exception(self, exc, val, tb):   # errori dell'interfaccia nel file di log
        log_exc("".join(traceback.format_exception(exc, val, tb)))

    def _build(self):
        side = tk.Frame(self, bg=C["side"], width=232)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(self, bg=C["line"], width=1).pack(side="left", fill="y")
        head = tk.Frame(side, bg=C["side"])
        head.pack(fill="x", padx=14, pady=(18, 14))
        self.logo48 = logo_image(48)
        if self.logo48:
            tk.Label(head, image=self.logo48, bg=C["side"]).pack(side="left", padx=(0, 8))
        col = tk.Frame(head, bg=C["side"])
        col.pack(side="left")
        nm = tk.Frame(col, bg=C["side"])
        nm.pack(anchor="w")
        tk.Label(nm, text="Power", fg=C["text"], bg=C["side"], font=(FONT + " Semibold", 15)).pack(side="left")
        tk.Label(nm, text="Control", fg=C["cyan"], bg=C["side"], font=(FONT + " Semibold", 15)).pack(side="left")
        tk.Label(col, text=f"v{APP_VERSION}", fg=C["mute"], bg=C["side"], font=F_TINY).pack(anchor="w")

        self.nav = {}
        groups = {"dash": "nav_g_monitor", "opt": "nav_g_tools", "settings": "nav_g_app"}
        for key, icon, acc in NAV:
            if key in groups:
                lbl(side, groups[key], bg=C["side"], fg=C["mute"], font=(FONT + " Semibold", 8)).pack(anchor="w", padx=20, pady=(12, 4))
            n = NavItem(side, "nav_" + key, icon, lambda k=key: self.show(k), acc)
            n.pack(padx=11, pady=1)
            self.nav[key] = n

        bottom = tk.Frame(side, bg=C["side"])
        bottom.pack(side="bottom", fill="x", padx=14, pady=14)
        Segmented(bottom, [("it", "IT"), ("en", "EN")], self.v_lang, command=lambda: self.set_lang(self.v_lang.get())).pack(anchor="w")
        if IS_WIN:
            if is_admin():
                a = Tag(bottom, t("admin_ok"), C["green"])
                REG.append((a, "admin_ok"))
                a.pack(anchor="w", pady=(10, 0))
            else:
                Btn(bottom, "admin", command=self.relaunch_admin, accent=C["amber"], height=30).pack(anchor="w", pady=(10, 0))

        main = tk.Frame(self, bg=C["bg"])
        main.pack(side="left", fill="both", expand=True)
        bar = tk.Frame(main, bg=C["bg"])
        bar.pack(fill="x", padx=22, pady=(16, 6))
        tl = tk.Frame(bar, bg=C["bg"])
        tl.pack(side="left")
        self.title_l = tk.Label(tl, text="", bg=C["bg"], fg=C["text"], font=F_H1, anchor="w")
        self.title_l.pack(anchor="w")
        self.sub_l = tk.Label(tl, text="", bg=C["bg"], fg=C["dim"], font=F_SMALL, anchor="w")
        self.sub_l.pack(anchor="w")
        acts = tk.Frame(bar, bg=C["bg"])
        acts.pack(side="right")
        self.b_ov = Btn(acts, "overlay", command=self.toggle_overlay, accent=C["violet"])
        self.b_rec = Btn(acts, "rec", command=self.toggle_rec, accent=C["red"])
        self.b_rec.pack(side="right", padx=(8, 0))
        self.b_ov.pack(side="right", padx=(8, 0))
        self.alert = tk.Label(acts, text="", bg=C["bg"], fg=C["red"], font=F_BTN)
        self.alert.pack(side="right", padx=14)
        tk.Frame(main, bg=C["line"], height=1).pack(fill="x", padx=22)
        self.body = tk.Frame(main, bg=C["bg"])
        self.body.pack(fill="both", expand=True, padx=18, pady=(8, 10))
        self.pages = {"dash": DashboardPage(self.body), "cpu": CpuPage(self.body), "gpu": GpuPage(self.body),
                      "ram": RamPage(self.body), "io": IoPage(self.body), "fps": FpsPage(self.body, self.mon),
                      "sens": SensorsPage(self.body, self.mon), "opt": OptPage(self.body, self),
                      "oc": OcPage(self.body, self), "settings": SettingsPage(self.body, self)}
        self.cur = None
        order = [k for k, _i, _a in NAV]
        for i, k in enumerate(order, 1):   # Ctrl+1 ... Ctrl+9, Ctrl+0
            self.bind(f"<Control-Key-{i % 10}>", lambda e, k=k: self.show(k))

    def _titles(self):
        if self.cur:
            self.title_l.config(text=t("pt_" + self.cur))
            self.sub_l.config(text=t("ps_" + self.cur))

    def show(self, key):
        if self.cur:
            self.pages[self.cur].pack_forget()
            self.nav[self.cur].set_active(False)
        self.cur = key
        self.ui["last_page"] = key
        self.pages[key].pack(fill="both", expand=True)
        self.nav[key].set_active(True)
        self._titles()
        d, h = self.mon.snapshot
        if d:
            self.pages[key].refresh(d, h)

    def set_lang(self, lang):
        global LANG
        LANG = lang
        self.v_lang.set(lang)
        self.settings["lang"] = lang
        save_settings(self.settings)
        retranslate()
        self._titles()
        d, h = self.mon.snapshot
        if d:
            self.pages[self.cur].refresh(d, h)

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
        messagebox.showinfo(APP_NAME, t("admin_howto"))

    # ---- ventole / overclock
    def set_fan_mode(self, mode, manual, points, errs):
        """Imposta la modalita' ventola (auto / manual / curve). Aggiunge eventuali errori a errs."""
        self.fan_err = ""
        self.fan_manual, self.curve, self.last_fan = int(manual), FanCurve(points), None
        if mode == "auto" or not self.be.ready:
            self.fan_mode = "auto"
            errs.append(self.be.fan_auto() if self.be.ready else "")
        elif not self.be.software_fan:  # AMD: la curva e' eseguita dal firmware della scheda
            errs.append(self.be.apply_fan(mode, manual, points))
            self.fan_mode = "auto"
        else:
            self.fan_mode = mode
            if mode == "manual":  # applicazione immediata (con i minimi di sicurezza)
                g = self.mon.snapshot[0].get("gpus") if self.mon.snapshot[0] else None
                temp = (g[0].get("temp") if g and g[0].get("vendor") == "nvidia" else None) or 0
                want = safe_fan(temp, manual)
                err = self.be.set_fan(want)
                errs.append(err)
                if err:
                    self.fan_mode = "auto"
                else:
                    self.last_fan = want

    def fan_step(self, d):
        """Chiamata a ogni aggiornamento: regola la velocita' ventola in modalita' manuale / curva."""
        if self.fan_mode == "auto" or not self.be.ready or not self.be.software_fan:
            return
        g = d["gpus"][0] if d["gpus"] else {}
        temp = g.get("temp") if g.get("vendor") == "nvidia" else None
        if temp is None:  # senza temperatura non si pilota la ventola: torna al driver
            self.fan_err = "no GPU temperature"
            self.fan_mode, self.last_fan = "auto", None
            self.be.fan_auto()
            return
        want = self.curve.target(temp) if self.fan_mode == "curve" else self.fan_manual
        want = safe_fan(temp, want)
        if self.fan_mode == "curve" and self.last_fan is not None and want < self.last_fan:
            want = max(want, self.last_fan - 3)  # discesa graduale
        if self.last_fan is None or abs(want - self.last_fan) >= 2 or (want == 100 and self.last_fan != 100):
            err = self.be.set_fan(want)
            if err:
                self.fan_err = err
                self.fan_mode, self.last_fan = "auto", None
                self.be.fan_auto()
            else:
                self.last_fan = want

    def reset_hw(self):
        """Riporta tutto ai valori di fabbrica. Restituisce la lista degli errori."""
        errs = []
        self.fan_mode, self.last_fan, self.fan_err = "auto", None, ""
        if self.be.ready:
            errs += self.be.reset_all()
        if self.oc_dirty and IS_WIN and self.settings.get("oc", {}).get("cpu_max", 100) < 100:
            errs.append(set_cpu_max_state(100))
            self.settings.setdefault("oc", {})["cpu_max"] = 100
        self.oc_dirty = False
        return [e for e in errs if e]

    def _beep(self):
        if not CFG["beep"] or time.time() - self.last_beep < 30:
            return
        self.last_beep = time.time()
        try:
            import winsound
            winsound.Beep(880, 220)
        except Exception:  # noqa: BLE001
            self.bell()

    def tick(self):
        try:
            d, h = self.mon.snapshot
            if d:
                self.pages[self.cur].refresh(d, h)
                if self.overlay:
                    self.overlay.update_text(d)
                warn = []
                if d["cpu"]["temp"] and d["cpu"]["temp"] >= CFG["cpu_warn"]:
                    warn.append(t("alert_cpu"))
                if any(g.get("temp") and g["temp"] >= CFG["gpu_warn"] for g in d["gpus"]):
                    warn.append(t("alert_gpu"))
                g0 = d["gpus"][0] if d["gpus"] else {}
                temp0 = g0.get("temp")
                # protezione: temperatura critica con overclock attivo -> valori di fabbrica
                if self.oc_dirty and temp0 and temp0 >= CFG["gpu_crit"] and not self.crit_done and self.be.ready:
                    self.crit_done = True
                    self.be.emergency()
                    if self.be.software_fan:
                        self.fan_mode, self.last_fan = "curve", 100
                    warn.append(t("alert_crit"))
                elif self.crit_done and temp0 and temp0 < 80:
                    self.crit_done = False
                if self.crit_done:
                    warn.append(t("alert_crit"))
                if warn:
                    self._beep()
                self.alert.config(text="\u26a0  " + "  |  ".join(dict.fromkeys(warn)) if warn else "")
                self.fan_step(d)
        except Exception:  # noqa: BLE001
            log_exc()
        finally:
            self.after(int(max(0.5, float(CFG["interval"])) * 1000), self.tick)

    def _close(self):
        try:
            if self.state() == "normal":
                self.settings["geometry"] = self.geometry()
            save_settings(self.settings)
        except tk.TclError:
            pass
        self.mon.running = False
        self.mon.fps.stop()
        self.mon.stop_rec()
        try:
            if self.be.ready and (self.oc_dirty or self.fan_mode != "auto") and self.pages["oc"].v_rexit.get():
                self.reset_hw()
        except Exception:  # noqa: BLE001
            log_exc()
        self.destroy()


def main():
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PowerControl.App")   # icona corretta nella barra
    except Exception:  # noqa: BLE001
        pass
    sys.excepthook = lambda *a: log_exc("".join(traceback.format_exception(*a)))
    threading.excepthook = lambda a: log_exc("".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
    try:
        App().mainloop()
    except Exception:  # noqa: BLE001
        log_exc()
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_NAME, "Errore di avvio / Startup error.\n" + ERROR_LOG)
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
