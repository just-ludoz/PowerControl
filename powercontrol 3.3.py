"""
PowerControl 3.3 - Monitor hardware + ottimizzazione di Windows + overclock GPU (NVIDIA / AMD) e ventole
Hardware monitor + Windows optimization + GPU overclock / fan control for Windows.

Novita' 3.3 / What's new
  - Menu OTTIMIZZAZIONE: tasto "Ottimizza ora" (impostazioni sicure e reversibili), piano energetico,
    USB / PCI Express / dischi in alimentazione di rete, Modalita' Gioco, registrazione Xbox,
    HAGS, accelerazione mouse, effetti visivi, app all'avvio, pulizia file temporanei, cestino, DNS, RAM.
    I valori originali vengono salvati: "Ripristina originali" annulla tutto.
  - Logo e icona del programma, impostazioni salvate in %APPDATA% se la cartella non e' scrivibile,
    file di log degli errori, finestra che ricorda posizione e dimensione, scorciatoie Ctrl+1..9,
    meno sfarfallio nelle pagine GPU e Dischi.

Novita' 3.0 / What's new
  - Menu OVERCLOCK (GPU NVIDIA via NVML): power limit, offset clock core e memoria,
    ventole manuali o con CURVA personalizzata, profili salvabili, reset sicuro.
    Protezioni: conferma prima di applicare, minimo ventola in base alla temperatura,
    ripristino automatico all'uscita e in caso di temperatura critica.
  - Limite stato massimo CPU (powercfg) per ridurre calore e consumi.
  - Pagina SENSORI: tutti i sensori di LibreHardwareMonitor con min / max / media.
  - Monitoraggio migliorato: min/max/media di temperature e carichi, temperatura per core,
    hotspot e VRAM GPU, temperatura dischi e scheda madre, ventole (RPM), frequenza CPU reale,
    carico per motore GPU (3D, Compute, Copy, Video...).

Funzioni gia' presenti / Existing features
  - CPU, GPU NVIDIA (nvidia-smi) e AMD / Intel (contatori Windows + sensori*)
  - RAM, file di paging, processi piu' pesanti, dischi, rete, batteria
  - FPS in gioco (PresentMon opzionale), 1% low, frame time
  - Overlay sempre in primo piano, registrazione CSV, avvisi temperatura, IT / EN

  * Temperature CPU, sensori AMD/Intel GPU, ventole e dischi richiedono che
    LibreHardwareMonitor sia in esecuzione (come amministratore).

ATTENZIONE: l'overclock puo' causare instabilita' e danni all'hardware. Uso a proprio rischio.
WARNING: overclocking can cause instability and hardware damage. Use at your own risk.

WINDOWS DEFENDER / ANTIVIRUS (falsi positivi)
  Il programma e' open source (MIT) ma fa cose che anche i malware fanno (si rilancia come admin,
  carica DLL dei driver, scrive clock/ventole). Per ridurre le segnalazioni questo file:
    - non usa -ExecutionPolicy Bypass ne' comandi codificati, solo query PowerShell fisse di sola lettura
    - legge i contatori GPU con le API Windows (pdh.dll) invece che con PowerShell
    - avvia PowerShell solo se LibreHardwareMonitor e' in esecuzione (o per il fallback)
  Se generi un .exe con PyInstaller (cosi' e' meno sospetto):
    python -m pip install pyinstaller psutil
    python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --uac-admin ^
        --icon powercontrol.ico --add-data "powercontrol.ico;." --name PowerControl powercontrol.py
    (usa --onedir, NON --onefile; niente UPX; poi firma l'exe e invialo a Microsoft come falso
     positivo: https://www.microsoft.com/wdsi/filesubmission )
  Per capire cosa ha rilevato Defender: Sicurezza di Windows > Cronologia protezione.
  Eseguito da sorgente (python powercontrol.py) di solito non genera avvisi.

Dipendenze / Requirements:  pip install psutil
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
import tkinter as tk
from tkinter import messagebox

import psutil

APP_NAME = "PowerControl"
APP_VERSION = "3.3"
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
DATA_DIR = BASE if _writable(BASE) else os.path.join(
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
    # solo comandi di sola lettura e fissi (nessun -EncodedCommand, nessun -ExecutionPolicy Bypass)
    return sh(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], timeout)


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
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + APP_VERSION + "\n" + (text or traceback.format_exc()) + "\n")
    except OSError:
        pass


def resource_path(name):
    for base in (getattr(sys, "_MEIPASS", None), BASE, os.path.join(BASE, "assets")):
        if base and os.path.isfile(os.path.join(base, name)):
            return os.path.join(base, name)
    return None


def load_logo(data):
    try:
        return tk.PhotoImage(data=data)
    except tk.TclError:
        return None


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
    return _build_adapters([(e.get("Name"), num(e.get("UtilizationPercentage"))) for e in j.get("e") or []],
                           [(m.get("Name"), num(m.get("DedicatedUsage"))) for m in j.get("m") or []])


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
            if parsed["all"]:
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
    """Svuota il working set dei processi (memoria libera subito, ma l'effetto e' temporaneo).
    Restituisce (byte liberati, processi toccati)."""
    if not IS_WIN:
        return 0, 0
    k32 = ctypes.WinDLL("kernel32")
    psapi = ctypes.WinDLL("psapi")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
    skip = {"system", "registry", "memory compression", "smss.exe", "csrss.exe", "wininit.exe",
            "services.exe", "lsass.exe", "winlogon.exe", "fontdrvhost.exe", "dwm.exe"}
    before, n = psutil.virtual_memory().available, 0
    for p in psutil.process_iter(["pid", "name"]):
        pid, nm = p.info["pid"], (p.info["name"] or "").lower()
        if pid in (0, 4) or nm in skip:
            continue
        h = k32.OpenProcess(0x0500, 0, pid)   # PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA
        if not h:
            continue
        try:
            if psapi.EmptyWorkingSet(h):
                n += 1
        finally:
            k32.CloseHandle(h)
    time.sleep(1.0)
    return max(0, psutil.virtual_memory().available - before), n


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
            time.sleep(max(0.1, 1.0 - (time.time() - t0)))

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
        self.vals, self.temps = [], None
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, vals, temps=None):
        self.vals, self.temps = list(vals), temps
        self.redraw()

    def redraw(self):
        self.delete("all")
        n, w, h = len(self.vals), self.winfo_width(), self.winfo_height()
        if not n or w < 50:
            return
        cols = 2 if n > 8 else 1
        rows = -(-n // cols)
        cw, rh = w / cols, min(26, h / rows)
        tmp = self.temps
        right = 96 if tmp else 52
        for i, v in enumerate(self.vals):
            c, r = divmod(i, rows)
            x0, y = c * cw + 8, r * rh + rh / 2 + 4
            self.create_text(x0, y, text=str(i), anchor="w", fill=C["dim"], font=F_SMALL)
            bx0, bx1 = x0 + 26, (c + 1) * cw - right
            self.create_rectangle(bx0, y - 4, bx1, y + 4, fill=C["line"], outline="")
            self.create_rectangle(bx0, y - 4, bx0 + (bx1 - bx0) * v / 100, y + 4, fill=lvl(v), outline="")
            self.create_text(bx1 + 6, y, text=f"{v:.0f}%", anchor="w", fill=C["text"], font=F_SMALL)
            if tmp:
                ti = int(clamp(i // max(1, len(self.vals) // len(tmp)), 0, len(tmp) - 1))
                self.create_text(bx1 + 46, y, text=f"{tmp[ti]:.0f}C", anchor="w",
                                 fill=lvl(tmp[ti], 70, 85) if tmp[ti] >= 70 else C["dim"], font=F_SMALL)


class Chip(tk.Frame):
    def __init__(self, master, key):
        super().__init__(master, bg=C["panel"], highlightbackground=C["line"], highlightthickness=1)
        self.v = tk.Label(self, text="--", bg=C["panel"], fg=C["text"], font=F_BIG)
        self.v.pack(padx=14, pady=(6, 0))
        lbl(self, key, fg=C["dim"]).pack()
        self.s = tk.Label(self, text="", bg=C["panel"], fg=C["dim"], font=F_SMALL)
        self.s.pack(pady=(0, 6))

    def set(self, text, color=None, sub=""):
        self.v.config(text=text, fg=color or C["text"])
        self.s.config(text=sub)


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
            self.g[k] = Gauge(card, key, size=160)
            self.g[k].pack(padx=8, pady=6)
        self.chip = {}
        for chips_def in ((("ct", "nav_cpu"), ("gt", "nav_gpu"), ("gp", "power"), ("fps", "fps_title")),
                          (("hs", "hotspot"), ("mj", "memjunc"), ("dt", "disk_temp"), ("fn", "fan_rpm"))):
            chips = tk.Frame(self, bg=C["bg"])
            chips.pack(fill="x")
            for k, key in chips_def:
                c = Chip(chips, key)
                c.pack(side="left", expand=True, fill="both", padx=4, pady=3)
                self.chip[k] = c
        gr = tk.Frame(self, bg=C["bg"])
        gr.pack(fill="both", expand=True)
        c1, c2 = Card(gr, "loads"), Card(gr, "temps")
        c1.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        c2.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.gl, self.gt = Graph(c1, height=130), Graph(c2, unit=" C", height=130)
        self.gl.pack(fill="both", expand=True, padx=8, pady=8)
        self.gt.pack(fill="both", expand=True, padx=8, pady=8)

    def refresh(self, d, h):
        cpu, ram, st = d["cpu"], d["ram"], d.get("stats", {})
        g = d["gpus"][0] if d["gpus"] else {}
        self.g["cpu"].set(cpu["pct"], fv(cpu["freq"], "{:.0f}", " MHz"))
        self.g["gpu"].set(g.get("util"), g.get("name", t("no_gpu"))[:26])
        self.g["ram"].set(ram["pct"], f"{ram['used'] / 2 ** 30:.1f} / {ram['total'] / 2 ** 30:.1f} GB")
        vu, vt = g.get("vram_used"), g.get("vram_total")
        self.g["vram"].set(100 * vu / vt if vu is not None and vt else None,
                           f"{vu / 1024:.1f} / {vt / 1024:.1f} GB" if vu is not None and vt else "")
        self.chip["ct"].set(fv(cpu["temp"], "{:.0f}", " C"), lvl(cpu["temp"], 70, 85),
                            frange(st.get("cpu_temp")) if cpu["temp"] else "")
        self.chip["gt"].set(fv(g.get("temp"), "{:.0f}", " C"), lvl(g.get("temp"), 70, 85),
                            frange(st.get("g0_temp")) if g.get("temp") else "")
        self.chip["gp"].set(fv(g.get("power"), "{:.0f}", " W"), None,
                            frange(st.get("g0_power")) if g.get("power") else "")
        self.chip["fps"].set(fv(d["fps"].get("fps")), C["green"] if d["fps"].get("fps") else None)
        self.chip["hs"].set(fv(g.get("hotspot"), "{:.0f}", " C"), lvl(g.get("hotspot"), 80, 95))
        self.chip["mj"].set(fv(g.get("memjunc"), "{:.0f}", " C"), lvl(g.get("memjunc"), 80, 100))
        sn = d.get("sens", {})
        self.chip["dt"].set(fv(sn.get("disk_temp"), "{:.0f}", " C"), lvl(sn.get("disk_temp"), 50, 65))
        rpm = [v for _, v in sn.get("fans", []) if v]
        if rpm:
            self.chip["fn"].set(f"{max(rpm):.0f} RPM")
        elif g.get("fan") is not None:
            self.chip["fn"].set(f"{g['fan']:.0f} %")
        elif g.get("fan_rpm") is not None:
            self.chip["fn"].set(f"{g['fan_rpm']:.0f} RPM")
        else:
            self.chip["fn"].set(t("none"))
        self.gl.set([("CPU", h.get("cpu", []), C["cyan"]), ("GPU", h.get("g0_util", []), C["violet"]),
                     ("RAM", h.get("ram", []), C["pink"])])
        self.gt.set([("CPU", h.get("cpu_temp", []), C["amber"]), ("GPU", h.get("g0_temp", []), C["red"]),
                     ("HS", h.get("g0_hot", []), C["pink"])])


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
        self.v = {k: kv(info, k) for k in ("cores", "freq", "load", "stat_load", "temp", "stat_temp",
                                           "power", "stat_power", "uptime", "processes")}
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

    def refresh(self, d, h):
        c, st = d["cpu"], d.get("stats", {})
        self.name.config(text=c["name"])
        self.v["cores"].config(text=f"{c['phys'] or '?'} / {c['log']}")
        self.v["freq"].config(text=fv(c["freq"], "{:.0f}", " MHz") +
                              (f"  (max {c['fmax']:.0f})" if c["fmax"] else ""))
        self.v["load"].config(text=f"{c['pct']:.0f} %", fg=lvl(c["pct"]))
        self.v["stat_load"].config(text=frange(st.get("cpu_load"), " %"))
        self.v["temp"].config(text=fv(c["temp"], "{:.0f}", " C"), fg=lvl(c["temp"], 70, 85))
        self.v["stat_temp"].config(text=frange(st.get("cpu_temp"), " C"))
        self.v["power"].config(text=fv(c["power"], "{:.0f}", " W"))
        self.v["stat_power"].config(text=frange(st.get("cpu_power"), " W"))
        self.v["uptime"].config(text=fdur(c["uptime"]))
        self.v["processes"].config(text=str(c["procs"]))
        self.gl.set([("CPU", h.get("cpu", []), C["cyan"])])
        self.gt.set([("CPU", h.get("cpu_temp", []), C["amber"])])
        self.cores.set(c["cores"], c.get("core_temps"))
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
            self.g[k] = Gauge(gg, key, size=130, unit="%" if k != "temp" else "C")
            self.g[k].pack(side="left", padx=2)
        info = tk.Frame(top, bg=C["panel"])
        info.pack(side="left", fill="both", expand=True, pady=6)
        self.name = tk.Label(info, text="", bg=C["panel"], fg=C["cyan"], font=F_TITLE,
                             wraplength=380, justify="left")
        self.name.pack(anchor="w", padx=10, pady=(0, 2))
        self.v = {k: kv(info, k) for k in ("driver", "clock_core", "clock_mem", "power", "fan", "hotspot",
                                           "memjunc", "stat_temp", "vram_used", "engines")}
        self.graph = Graph(self, height=80)
        self.graph.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def refresh(self, g, h, st):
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
        fan = (f"{g['fan']:.0f} %" if g.get("fan") is not None else t("none"))
        if g.get("fan_rpm") is not None:
            fan = (fan if g.get("fan") is not None else "") + (" / " if g.get("fan") is not None else "") + \
                  f"{g['fan_rpm']:.0f} RPM"
        self.v["fan"].config(text=fan)
        self.v["hotspot"].config(text=fv(g.get("hotspot"), "{:.0f}", " C"), fg=lvl(g.get("hotspot"), 80, 95))
        self.v["memjunc"].config(text=fv(g.get("memjunc"), "{:.0f}", " C"), fg=lvl(g.get("memjunc"), 80, 100))
        self.v["stat_temp"].config(text=frange(st.get(f"g{i}_temp"), " C"))
        self.v["vram_used"].config(text=f"{vu:.0f} MB" if vu is not None else t("none"))
        self.v["engines"].config(text=fmt_engines(g.get("eng")))
        self.graph.set([("GPU", h.get(f"g{i}_util", []), C["violet"]),
                        ("VRAM", h.get(f"g{i}_vram", []), C["pink"]),
                        ("C", h.get(f"g{i}_temp", []), C["red"])])


class GpuPage(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        self.panels = [GpuPanel(self, 0), GpuPanel(self, 1)]
        self.empty = lbl(self, "no_gpu", bg=C["bg"], fg=C["dim"], font=F_TITLE)
        self.hint = lbl(self, "gpu_hint", bg=C["bg"], fg=C["amber"], wraplength=980, justify="left")
        self.sig = None

    def refresh(self, d, h):
        gpus = d["gpus"]
        hint = bool(gpus) and any(g.get("temp") is None or d["cpu"]["temp"] is None for g in gpus)
        sig = (len(gpus), hint)
        if sig != self.sig:   # ri-impagina solo se cambia qualcosa (evita lo sfarfallio)
            self.sig = sig
            for p in self.panels:
                p.pack_forget()
            self.empty.pack_forget()
            self.hint.pack_forget()
            if not gpus:
                self.empty.pack(pady=40)
            for p in self.panels[:len(gpus)]:
                p.pack(fill="both", expand=True, padx=4, pady=4)
            if hint:
                self.hint.pack(anchor="w", padx=8, pady=4)
        for p, g in zip(self.panels, gpus):
            p.refresh(g, h, d.get("stats", {}))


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
        self.v = {k: kv(det, k) for k in ("ram_used", "ram_free", "ram_total", "swap", "stat_load")}
        gh = Card(left, "ram_usage")
        gh.pack(fill="both", expand=True, padx=4, pady=4)
        self.graph = Graph(gh, height=160)
        self.graph.pack(fill="both", expand=True, padx=8, pady=8)
        right = Card(self, "top_mem")
        right.pack(side="left", fill="y", padx=4, pady=4)
        self.top = tk.Label(right, text="", bg=C["panel"], fg=C["text"], font=F_MONO, justify="left", anchor="nw")
        self.top.pack(fill="both", expand=True, padx=10, pady=(0, 8))

    def refresh(self, d, h):
        r = d["ram"]
        self.g1.set(r["pct"], f"{r['used'] / 2 ** 30:.1f} / {r['total'] / 2 ** 30:.1f} GB")
        self.g2.set(r["swap_pct"] if r["swap_total"] else None, fbytes(r["swap_used"]))
        self.v["ram_used"].config(text=fbytes(r["used"]))
        self.v["ram_free"].config(text=fbytes(r["avail"]))
        self.v["ram_total"].config(text=fbytes(r["total"]))
        self.v["swap"].config(text=f"{fbytes(r['swap_used'])} / {fbytes(r['swap_total'])}")
        self.v["stat_load"].config(text=frange(d.get("stats", {}).get("ram"), " %"))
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
        self.c1 = c1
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

    def refresh(self, d, h):
        sig = tuple(x["mp"] for x in d["disks"])
        if sig != self.sig:
            self.sig = sig
            self._rebuild(d["disks"])
        dtemp = d.get("sens", {}).get("disk_temp")
        for (a, b), x in zip(self.rows, d["disks"]):
            a.config(text=f"{x['mp']:<5} {fbytes(x['used'])} / {fbytes(x['total'])}  ({x['pct']:.0f}%)")
            b.set(x["pct"])
        bt = d["batt"]
        if bt:
            if not self.batt.winfo_ismapped():
                self.batt.pack(anchor="w", padx=8, before=self.c1)
            self.batt.config(text=f"{t('battery')}: {bt['pct']:.0f}% - " + (t("charging") if bt["plugged"] else t("on_batt")))
        else:
            self.batt.pack_forget()
        self.g1.set([(t("read"), h.get("disk_r", []), C["cyan"]), (t("write"), h.get("disk_w", []), C["pink"])])
        self.g2.set([(t("down"), h.get("net_dn", []), C["green"]), (t("up"), h.get("net_up", []), C["amber"])])
        io = d["io"]
        self.tot.config(text=f"{t('down')}: {fbytes(io['recv'])}   {t('up')}: {fbytes(io['sent'])}" +
                        (f"      {t('disk_temp')}: {dtemp:.0f} C" if dtemp else ""))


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

    def refresh(self, d, h):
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


class SensorsPage(tk.Frame):
    """Tutti i sensori di LibreHardwareMonitor con valore attuale, minimo, massimo e media."""

    def __init__(self, master, mon):
        super().__init__(master, bg=C["bg"])
        self.mon, self.sig = mon, None
        bar = tk.Frame(self, bg=C["bg"])
        bar.pack(fill="x")
        Btn(bar, "sens_reset", command=mon.stats.reset, accent=C["amber"]).pack(side="right", padx=4, pady=4)
        self.src = tk.Label(bar, text="", bg=C["bg"], fg=C["dim"], font=F_SMALL)
        self.src.pack(side="left", padx=8)
        card = Card(self, "sensors")
        card.pack(fill="both", expand=True, padx=4, pady=4)
        wrap = tk.Frame(card, bg=C["panel"])
        wrap.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.txt = tk.Text(wrap, bg=C["panel2"], fg=C["text"], font=F_MONO, bd=0, highlightthickness=0,
                           wrap="none", state="disabled", cursor="arrow")
        sb = tk.Scrollbar(wrap, command=self.txt.yview)
        self.txt.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        for tag, col in (("hdr", C["cyan"]), ("cool", C["text"]), ("warm", C["amber"]),
                         ("hot", C["red"]), ("dim", C["dim"])):
            self.txt.tag_config(tag, foreground=col)

    def refresh(self, d, h):
        sn, st = d.get("sens", {}), d.get("stats", {})
        src = sn.get("source")
        self.src.config(text=t("src_lhm") if src == "lhm" else t("src_acpi") if src == "acpi" else t("src_none"))
        rows = []
        head = (f"{t('sens_name'):<34}{t('sens_type'):<13}{t('sens_val'):>12}{t('sens_min'):>12}"
                f"{t('sens_max'):>12}{t('sens_avg'):>12}")
        rows.append((head, "dim"))
        allv = sn.get("all") or []
        if not allv:
            rows.append(("", "dim"))
            rows.append((t("sens_none"), "warm"))
        last = None
        for group, name, typ, val, ident in allv:
            if group != last:
                rows.append(("", "dim"))
                rows.append((f"[ {group} ]", "hdr"))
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


class OcPage(tk.Frame):
    """Overclock GPU NVIDIA (NVML), controllo ventole con curva, limite CPU, profili."""

    def __init__(self, master, app):
        super().__init__(master, bg=C["bg"])
        self.app, self.be = app, app.be
        o = app.settings.setdefault("oc", {})
        self.rng = self.be.power_range() if self.be.ready else None
        self.applied = {}

        self.status = tk.Label(self, text="", bg=C["bg"], fg=C["amber"], font=F_SMALL,
                               wraplength=1040, justify="left")
        self.status.pack(anchor="w", padx=6, pady=(0, 2))
        lbl(self, "oc_warn", bg=C["bg"], fg=C["red"], wraplength=1040, justify="left").pack(
            anchor="w", padx=6, pady=(0, 4))

        row = tk.Frame(self, bg=C["bg"])
        row.pack(fill="x")
        left, right = Card(row, "oc_gpu"), Card(row, "oc_fan")
        left.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        right.pack(side="left", fill="both", expand=True, padx=4, pady=4)

        # ---- GPU: potenza e offset
        pmin, pmax = (self.rng["min"], self.rng["max"]) if self.rng else (50, 450)
        pdef = o.get("power") if o.get("power") is not None else (self.rng["cur"] if self.rng else 100)
        clo, chi = self.be.core_limits
        mlo, mhi = self.be.mem_limits
        self.v_power = tk.IntVar(value=int(clamp(pdef, pmin, pmax)))
        self.v_core = tk.IntVar(value=int(clamp(o.get("core", 0), clo, chi)))
        self.v_mem = tk.IntVar(value=int(clamp(o.get("mem", 0), mlo, mhi)))
        pkey = "oc_power_pct" if self.be.power_unit == "%" else "oc_power_w"
        self.sliders = [self._slider(left, pkey, self.v_power, pmin, pmax, 1),
                        self._slider(left, "oc_core", self.v_core, clo, chi, 5),
                        self._slider(left, "oc_mem", self.v_mem, mlo, mhi, 5 if self.be.vendor == "amd" else 10)]
        if not self.be.ready:
            for s in self.sliders:
                s.config(state="disabled")
        elif not self.rng:
            self.sliders[0].config(state="disabled")

        btns = tk.Frame(left, bg=C["panel"])
        btns.pack(fill="x", padx=10, pady=(10, 4))
        Btn(btns, "oc_apply", command=self.apply_gpu, accent=C["amber"]).pack(side="left", padx=(0, 6))
        Btn(btns, "oc_reset", command=self.reset_all, accent=C["red"]).pack(side="left")
        self.v_rexit = tk.BooleanVar(value=bool(o.get("reset_exit", True)))
        cb = tk.Checkbutton(left, text=t("oc_reset_exit"), variable=self.v_rexit, bg=C["panel"], fg=C["text"],
                            selectcolor=C["panel2"], activebackground=C["panel"], activeforeground=C["text"],
                            font=F_SMALL, highlightthickness=0, bd=0, anchor="w")
        cb.pack(anchor="w", padx=10)
        REG.append((cb, "oc_reset_exit"))
        for key, fn in (("oc_profile_load", self.load_profile), ("oc_profile_save", self.save_profile)):
            pr = tk.Frame(left, bg=C["panel"])
            pr.pack(fill="x", padx=10, pady=(6, 0))
            lbl(pr, key, fg=C["dim"]).pack(side="left", padx=(0, 8))
            for n in (1, 2, 3):
                Btn(pr, text=str(n), command=lambda n=n, fn=fn: fn(n)).pack(side="left", padx=2)
        tk.Frame(left, bg=C["panel"], height=8).pack()

        # ---- Ventole
        self.v_mode = tk.StringVar(value=o.get("fan_mode", "auto"))
        modes = tk.Frame(right, bg=C["panel"])
        modes.pack(fill="x", padx=10, pady=(2, 0))
        for val, key in (("auto", "oc_fan_auto"), ("manual", "oc_fan_manual"), ("curve", "oc_fan_curve")):
            rb = tk.Radiobutton(modes, text=t(key), variable=self.v_mode, value=val, bg=C["panel"], fg=C["text"],
                                selectcolor=C["panel2"], activebackground=C["panel"],
                                activeforeground=C["text"], font=F_SMALL, highlightthickness=0, bd=0)
            rb.pack(side="left", padx=(0, 10))
            REG.append((rb, key))
        self.v_fan = tk.IntVar(value=int(o.get("fan_manual", 50)))
        self.s_fan = self._slider(right, "oc_fan_pct", self.v_fan, 30, 100, 1)
        lbl(right, "oc_curve", fg=C["dim"]).pack(anchor="w", padx=10, pady=(8, 2))
        self.curve_vars = []
        for tp, pc in (o.get("curve") or DEFAULT_CURVE):
            r = tk.Frame(right, bg=C["panel"])
            r.pack(anchor="w", padx=10, pady=1)
            vt, vp = tk.IntVar(value=int(tp)), tk.IntVar(value=int(pc))
            for var, lo, hi, w in ((vt, 20, 100, 5), (vp, 30, 100, 5)):
                tk.Spinbox(r, from_=lo, to=hi, textvariable=var, width=w, bg=C["panel2"], fg=C["text"],
                           buttonbackground=C["line"], insertbackground=C["text"], font=F_MONO, bd=0,
                           highlightthickness=1, highlightbackground=C["line"]).pack(side="left", padx=(0, 6))
                if var is vt:
                    tk.Label(r, text="C  ->", bg=C["panel"], fg=C["dim"], font=F_SMALL).pack(side="left", padx=(0, 6))
            tk.Label(r, text="%", bg=C["panel"], fg=C["dim"], font=F_SMALL).pack(side="left")
            self.curve_vars.append((vt, vp))
        if not self.be.ready:
            self.s_fan.config(state="disabled")
        if not self.be.software_fan:
            lbl(right, "oc_fan_note_hw", fg=C["dim"], wraplength=470, justify="left").pack(
                anchor="w", padx=10, pady=(6, 0))
        self.live = tk.Label(right, text="", bg=C["panel"], fg=C["green"], font=F_MONO, justify="left")
        self.live.pack(anchor="w", padx=10, pady=(8, 8))

        # ---- CPU e ventole di sistema
        row2 = tk.Frame(self, bg=C["bg"])
        row2.pack(fill="x")
        cc, fc = Card(row2, "oc_cpu"), Card(row2, "oc_sysfans")
        cc.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        fc.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        self.v_cpu = tk.IntVar(value=int(o.get("cpu_max", 100)))
        self._slider(cc, "oc_cpu_max", self.v_cpu, 50, 100, 1)
        Btn(cc, "oc_cpu_apply", command=self.apply_cpu).pack(anchor="w", padx=10, pady=6)
        lbl(cc, "oc_cpu_note", fg=C["dim"], wraplength=470, justify="left").pack(anchor="w", padx=10, pady=(0, 8))
        self.fans = tk.Label(fc, text="", bg=C["panel"], fg=C["text"], font=F_MONO, justify="left", anchor="w")
        self.fans.pack(anchor="w", padx=10, pady=(0, 4))
        lbl(fc, "oc_sysfans_note", fg=C["dim"], wraplength=470, justify="left").pack(anchor="w", padx=10, pady=(0, 8))

    # ---- helpers UI
    def _slider(self, parent, key, var, lo, hi, step):
        lbl(parent, key, fg=C["dim"]).pack(anchor="w", padx=10, pady=(6, 0))
        s = tk.Scale(parent, from_=lo, to=hi, orient="horizontal", variable=var, resolution=step,
                     bg=C["panel"], fg=C["text"], troughcolor=C["line"], highlightthickness=0, bd=0,
                     activebackground=C["cyan"], font=F_SMALL, length=380)
        s.pack(fill="x", padx=10)
        return s

    def gather(self):
        return {"power": self.v_power.get() if self.rng else None, "core": self.v_core.get(),
                "mem": self.v_mem.get(), "fan_mode": self.v_mode.get(), "fan_manual": self.v_fan.get(),
                "curve": self._curve(), "cpu_max": self.v_cpu.get(), "reset_exit": self.v_rexit.get()}

    def _curve(self):
        pts = []
        for vt, vp in self.curve_vars:
            try:
                pts.append((int(clamp(vt.get(), 20, 100)), int(clamp(vp.get(), 30, 100))))
            except tk.TclError:
                continue
        return FanCurve(pts or DEFAULT_CURVE).points

    def _set_vars(self, p):
        if p.get("power") is not None and self.rng:
            self.v_power.set(int(clamp(p["power"], self.rng["min"], self.rng["max"])))
        self.v_core.set(int(p.get("core", 0)))
        self.v_mem.set(int(p.get("mem", 0)))
        self.v_mode.set(p.get("fan_mode", "auto"))
        self.v_fan.set(int(p.get("fan_manual", 50)))
        for (vt, vp), (tp, pc) in zip(self.curve_vars, p.get("curve") or DEFAULT_CURVE):
            vt.set(int(tp))
            vp.set(int(pc))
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
            f"{t('oc_conf_core')}: {p['core']:+d} MHz", f"{t('oc_conf_mem')}: {p['mem']:+d} MHz",
            f"{t('oc_conf_fan')}: {fan}"]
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
        if not self.be.ready:
            self.status.config(text=t("oc_no_nvml") + self.be.err, fg=C["amber"])
        elif IS_WIN and self.be.needs_admin and not is_admin():
            self.status.config(text=t("oc_need_admin"), fg=C["amber"])
        elif not getattr(self.be, "od_enabled", True):
            self.status.config(text=t("oc_amd_tuning"), fg=C["amber"])
        elif self.app.fan_err:
            self.status.config(text=t("oc_fan_err") + self.app.fan_err, fg=C["red"])
        else:
            a = self.applied
            pw = a.get("power") if a.get("power") is not None else "-"
            txt = (f"{pw} {self.be.power_unit} | {a['core']:+d} / {a['mem']:+d} MHz | {a['fan']}"
                   if a else t("oc_none_applied"))
            gn = f" - {self.be.gpu_name}" if getattr(self.be, "gpu_name", "") else ""
            self.status.config(text=f"{t('oc_ready')}[{self.be.label}{gn}] {t('oc_status')}: {txt}", fg=C["green"])
        g = d["gpus"][0] if d["gpus"] else {}
        st = d.get("stats", {})
        self.live.config(text=(
            f"{t('oc_live')}: {fv(g.get('temp'), '{:.0f}', ' C')}  "
            f"{fv(g.get('power'), '{:.0f}', ' W')}"
            + (f" / {g['limit']:.0f} W" if g.get("limit") else "") + "\n"
            f"{t('clock_core')}: {fv(g.get('core'), '{:.0f}', ' MHz')}  "
            f"{t('clock_mem')}: {fv(g.get('mem'), '{:.0f}', ' MHz')}\n"
            f"{t('fan')}: {fv(g.get('fan'), '{:.0f}', ' %')}  "
            f"{t('stat_temp')}: {frange(st.get('g0_temp'), ' C')}"))
        fans = d.get("sens", {}).get("fans") or []
        self.fans.config(text="\n".join(f"{n[:30]:<30} {v:6.0f} RPM" for n, v in fans[:10]) or t("none"))


class ScoreBar(Bar):
    """Barra di avanzamento dove 'piu' alto' significa 'meglio'."""

    def set(self, p):
        self.p = p
        self.delete("all")
        w = self.winfo_width()
        self.create_rectangle(0, 2, w, 8, fill=C["line"], outline="")
        self.create_rectangle(0, 2, w * clamp(p, 0, 100) / 100, 8,
                              fill=C["green"] if p >= 70 else C["amber"] if p >= 35 else C["red"], outline="")


class ScrollFrame(tk.Frame):
    """Contenitore verticale con barra di scorrimento e rotellina del mouse."""

    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        self.cv = tk.Canvas(self, bg=C["bg"], highlightthickness=0)
        sb = tk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.cv, bg=C["bg"])
        self.win = self.cv.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.cv.bind_all("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, e):
        # attivo solo quando questa pagina e' visibile e il contenuto e' piu' alto della finestra
        if self.winfo_ismapped() and self.inner.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(int(-e.delta / 120), "units")


def tweak_tags(tw):
    tags = [t("opt_tag_admin")] if tw.admin else []
    if tw.reboot:
        tags.append(t("opt_tag_reboot"))
    if tw.logout:
        tags.append(t("opt_tag_logout"))
    if tw.risk == "med":
        tags.append(t("opt_tag_med"))
    return "  ".join(f"[{x}]" for x in tags)


class OptPage(tk.Frame):
    """Ottimizzazione di Windows per le prestazioni: automatica con un clic oppure voce per voce."""

    def __init__(self, master, app):
        super().__init__(master, bg=C["bg"])
        self.app, self.eng = app, app.opt
        self.vars, self.tags = {}, []
        self.need_scan, self.scanning, self.busy, self._lang = True, False, False, LANG
        sf = ScrollFrame(self)
        sf.pack(fill="both", expand=True)
        body = sf.inner

        # ---- ottimizzazione automatica
        card = Card(body, "opt_auto_title")
        card.pack(fill="x", padx=4, pady=4)
        lbl(card, "opt_auto_desc", fg=C["dim"], wraplength=980, justify="left").pack(anchor="w", padx=10, pady=(0, 8))
        row = tk.Frame(card, bg=C["panel"])
        row.pack(fill="x", padx=10, pady=(0, 6))
        self.b_auto = Btn(row, "opt_auto_btn", command=self.auto, accent=C["green"])
        self.b_auto.config(font=("Segoe UI Semibold", 13), padx=28, pady=12)
        self.b_auto.set_active(True)   # pulsante pieno, in evidenza
        self.b_auto.pack(side="left")
        Btn(row, "opt_restore", command=self.restore_all, accent=C["amber"]).pack(side="left", padx=10)
        Btn(row, "opt_scan", command=self.rescan).pack(side="left")
        sc = tk.Frame(card, bg=C["panel"])
        sc.pack(fill="x", padx=10, pady=(4, 2))
        lbl(sc, "opt_score", fg=C["dim"]).pack(side="left")
        self.score = tk.Label(sc, text="--", bg=C["panel"], fg=C["text"], font=F_MONO)
        self.score.pack(side="right")
        self.bar = ScoreBar(card)
        self.bar.pack(fill="x", padx=10, pady=(0, 4))
        self.status = tk.Label(card, text="", bg=C["panel"], fg=C["amber"], font=F_SMALL,
                               wraplength=980, justify="left")
        self.status.pack(anchor="w", padx=10, pady=(0, 8))
        if not IS_WIN:
            lbl(card, "opt_not_win", fg=C["red"]).pack(anchor="w", padx=10, pady=(0, 8))
        elif not is_admin():
            lbl(card, "opt_admin_note", fg=C["dim"]).pack(anchor="w", padx=10, pady=(0, 8))

        # ---- impostazioni singole
        for group, key in (("power", "opt_g_power"), ("gaming", "opt_g_gaming"), ("visual", "opt_g_visual")):
            c = Card(body, key)
            c.pack(fill="x", padx=4, pady=4)
            for tw in self.eng.tweaks:
                if tw.group == group:
                    self._row(c, tw)
            tk.Frame(c, bg=C["panel"], height=6).pack()

        # ---- app all'avvio
        sc_ = Card(body, "opt_g_startup")
        sc_.pack(fill="x", padx=4, pady=4)
        lbl(sc_, "opt_startup_note", fg=C["dim"], wraplength=980, justify="left").pack(anchor="w", padx=10)
        self.su_box = tk.Frame(sc_, bg=C["panel"])
        self.su_box.pack(fill="x", padx=10, pady=(4, 8))

        # ---- pulizia e memoria
        cc = Card(body, "opt_g_clean")
        cc.pack(fill="x", padx=4, pady=4)
        for kind in ("temp", "recycle", "dns", "ram"):
            r = tk.Frame(cc, bg=C["panel"])
            r.pack(fill="x", padx=10, pady=3)
            Btn(r, "opt_clean_" + kind, command=lambda k=kind: self.clean(k)).pack(side="left")
            lbl(r, f"opt_clean_{kind}_d", fg=C["dim"], wraplength=760, justify="left").pack(side="left", padx=10)
        tk.Frame(cc, bg=C["panel"], height=6).pack()

    # ---- costruzione righe
    def _row(self, parent, tw):
        var = tk.BooleanVar(value=False)
        self.vars[tw.id] = var
        top = tk.Frame(parent, bg=C["panel"])
        top.pack(fill="x", padx=10, pady=(5, 0))
        cb = tk.Checkbutton(top, text=t("opt_t_" + tw.id), variable=var, command=lambda tw=tw: self.toggle(tw),
                            bg=C["panel"], fg=C["text"], selectcolor=C["panel2"], activebackground=C["panel"],
                            activeforeground=C["text"], font=F_BTN, highlightthickness=0, bd=0, anchor="w")
        cb.pack(side="left")
        REG.append((cb, "opt_t_" + tw.id))
        tag = tk.Label(top, text=tweak_tags(tw), bg=C["panel"], font=F_SMALL,
                       fg=C["amber"] if tw.risk == "med" else C["dim"])
        tag.pack(side="left", padx=8)
        self.tags.append((tag, tw))
        lbl(parent, "opt_d_" + tw.id, fg=C["dim"], wraplength=960, justify="left").pack(anchor="w", padx=34)

    def _retag(self):
        self._lang = LANG
        for tag, tw in self.tags:
            tag.config(text=tweak_tags(tw))
        self._startup(getattr(self, "su_items", None))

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
        pct = 100 * on / len(known) if known else 0
        self.score.config(text=f"{on} / {len(known)}" if known else t("none"))
        self.bar.set(pct)
        self._startup(items)

    def _startup(self, items):
        self.su_items = items
        for w in self.su_box.winfo_children():
            w.destroy()
        if not items:
            tk.Label(self.su_box, text=t("opt_startup_empty"), bg=C["panel"], fg=C["dim"],
                     font=F_SMALL).pack(anchor="w")
            return
        for it in items[:14]:
            var = tk.BooleanVar(value=it["enabled"])
            tag = "  [ADMIN]" if it["hive"] == "HKLM" and not is_admin() else ""
            cmd = it["cmd"] if len(it["cmd"]) <= 70 else it["cmd"][:67] + "..."
            r = tk.Frame(self.su_box, bg=C["panel"])
            r.pack(fill="x", pady=1)
            tk.Checkbutton(r, text=it["name"], variable=var, bg=C["panel"], fg=C["text"], selectcolor=C["panel2"],
                           activebackground=C["panel"], activeforeground=C["text"], font=F_BTN,
                           highlightthickness=0, bd=0, anchor="w",
                           command=lambda it=it, var=var: self._toggle_startup(it, var)).pack(side="left")
            tk.Label(r, text=f"{cmd}{tag}", bg=C["panel"], fg=C["dim"], font=F_SMALL).pack(side="left", padx=8)
        if len(items) > 14:
            tk.Label(self.su_box, text=t("opt_startup_more") + str(len(items) - 14), bg=C["panel"],
                     fg=C["dim"], font=F_SMALL).pack(anchor="w")

    def _toggle_startup(self, it, var):
        err = startup_set(it["hive"], it["name"], var.get())
        if err:
            var.set(not var.get())
            messagebox.showwarning(APP_NAME, t("opt_err") + err)
        else:
            it["enabled"] = var.get()

    def _set_busy(self, on, text=None):
        self.busy = on
        self.status.config(text=(text or t("opt_working")) if on else (text or ""), fg=C["amber"])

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
        if not todo:
            messagebox.showinfo(APP_NAME, t("opt_auto_none") + "\n\n" + t("opt_clean_temp") + "?")
        lines = [t("opt_auto_confirm")] + [f"  - {t('opt_t_' + tw.id)}" for tw in todo] + \
                [f"  - {t('opt_clean_temp')}"]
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
        (messagebox.showwarning if res["fail"] else messagebox.showinfo)(APP_NAME, t("opt_report") + "\n\n" +
                                                                         "\n".join(lines))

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
        lines.append(f"CPU {c['pct']:3.0f}%" + (f"  {c['temp']:.0f}C" if c["temp"] else "") +
                     (f"  {c['freq'] / 1000:.1f}GHz" if c["freq"] else ""))
        if d["gpus"]:
            g = d["gpus"][0]
            lines.append(f"GPU {g.get('util') or 0:3.0f}%" + (f"  {g['temp']:.0f}C" if g.get("temp") else "") +
                         (f"  {g['power']:.0f}W" if g.get("power") else "") +
                         (f"  {g['fan']:.0f}%fan" if g.get("fan") is not None else ""))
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
        geo = str(self.settings.get("geometry") or "")
        self.geometry(geo if re.fullmatch(r"\d+x\d+(\+-?\d+\+-?\d+)?", geo) else "1200x880")
        self.minsize(1100, 740)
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
        self.mon = Monitor()
        self.mon.start()
        self.overlay = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.show("dash")
        self.after(800, self.tick)

    def _set_icon(self):
        try:
            ico = resource_path("powercontrol.ico")
            if IS_WIN and ico:
                self.iconbitmap(default=ico)
            else:
                self.icon_img = load_logo(LOGO_64_B64)
                if self.icon_img:
                    self.iconphoto(True, self.icon_img)
        except tk.TclError:
            pass

    def report_callback_exception(self, exc, val, tb):   # errori dell'interfaccia nel file di log
        log_exc("".join(traceback.format_exception(exc, val, tb)))

    def _build(self):
        head = tk.Frame(self, bg=C["bg"])
        head.pack(fill="x", padx=14, pady=(12, 4))
        self.logo_img = load_logo(LOGO_56_B64)
        if self.logo_img:
            tk.Label(head, image=self.logo_img, bg=C["bg"]).pack(side="left", padx=(0, 10))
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
                      "ram": RamPage(self.body), "io": IoPage(self.body), "fps": FpsPage(self.body, self.mon),
                      "sens": SensorsPage(self.body, self.mon), "opt": OptPage(self.body, self),
                      "oc": OcPage(self.body, self)}
        self.nav, self.cur = {}, None
        for k in self.pages:
            b = Btn(navf, "nav_" + k, command=lambda k=k: self.show(k),
                    accent=C["amber"] if k == "oc" else C["green"] if k == "opt" else None)
            b.pack(side="left", padx=3)
            self.nav[k] = b
        for i, k in enumerate(list(self.pages)[:9], 1):   # Ctrl+1 ... Ctrl+9
            self.bind(f"<Control-Key-{i}>", lambda e, k=k: self.show(k))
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
            self.pages[key].refresh(d, h)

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
        try:
            if getattr(sys, "frozen", False):
                params = " ".join(f'"{a}"' for a in sys.argv[1:])
            else:
                params = " ".join([f'"{os.path.abspath(__file__)}"'] + [f'"{a}"' for a in sys.argv[1:]])
            ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
            self._close()
        except Exception:  # noqa: BLE001
            pass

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
            self.fan_mode = "auto"      # nessun controllo software da fare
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
        """Chiamata ogni secondo: aggiorna la velocita' ventola in modalita' manuale / curva."""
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
            want = max(want, self.last_fan - 3)  # discesa graduale, niente continui saliscendi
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

    def tick(self):
        try:
            d, h = self.mon.snapshot
            if d:
                self.pages[self.cur].refresh(d, h)
                if self.overlay:
                    self.overlay.update_text(d)
                warn = []
                if d["cpu"]["temp"] and d["cpu"]["temp"] >= CPU_TEMP_WARN:
                    warn.append(t("alert_cpu"))
                if any(g.get("temp") and g["temp"] >= GPU_TEMP_WARN for g in d["gpus"]):
                    warn.append(t("alert_gpu"))
                g0 = d["gpus"][0] if d["gpus"] else {}
                temp0 = g0.get("temp")
                # protezione: temperatura critica con overclock attivo -> valori di fabbrica
                if self.oc_dirty and temp0 and temp0 >= GPU_TEMP_CRIT and not self.crit_done and self.be.ready:
                    self.crit_done = True
                    self.be.emergency()
                    if self.be.software_fan:
                        self.fan_mode, self.last_fan = "curve", 100
                    warn.append(t("alert_crit"))
                elif self.crit_done and temp0 and temp0 < 80:
                    self.crit_done = False
                if self.crit_done:
                    warn.append(t("alert_crit"))
                self.alert.config(text="  |  ".join(dict.fromkeys(warn)))
                self.fan_step(d)
        except Exception:  # noqa: BLE001
            log_exc()
        finally:
            self.after(1000, self.tick)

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
            if self.be.ready and (self.oc_dirty or self.fan_mode != "auto") and \
                    self.pages["oc"].v_rexit.get():
                self.reset_hw()
        except Exception:  # noqa: BLE001
            log_exc()
        self.destroy()


# ------------------------------------------------------------------ logo (PNG incorporati)
LOGO_56_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAADgAAAA4CAYAAACohjseAAAWy0lEQVR42tWae7RkVX3nP7+9zzl16ta9t+luuhsQEd8iIEZ0RNQ0"
    "RFGUqGvQe4OPKBONiK+ocYCY5RRljLziA41RQCVq1EzfjAFkOQyj0K2gsLoBDdAgbxml6cd9dN96nLNfv/mjqh8KaIOSzJy19qpV"
    "Vefsfb779/t9f4/9g8f7UpW9+u1xurLHewER0Ylrey9wY9kzi9xsO6n66fcvFPGoCiL6uK//uM3cVnPkAdibD6wuSvuUb9MWSBOM"
    "d9cvDe61m48Y3zragccVpHlcZl2jlo6km5csvtaPlW+LXe/TvHNxq6v8RPHCeRqnIqKsxf7/qaIrhpoRQnkwfRKJJCK5KoE5Ugwc"
    "9O9lg+b3QiJr1NLWjLYaVHfP6boBh8FH0YFCDThMGpB2q3LboCq01eya4/8JCaoKZ661iAQg7jRo7QztD4AqCHWA4CDPIVmogIrd"
    "dtfpJOl0hjMyAj6lFmZgZjr+BwBUYQ0GkQiE1RffW940ceDqOqVXxdI+J6vdRdUU/wxA7WHgIfldjw4BjrjtGGKzfdfzQ948X0Oc"
    "s83G/ywn03e3nyr37SSq4SZI+vcBOLXGMiORaeLKix5ctSMbf8c11r5VU/YMzYEGaF2UIN/aJcEqgAYQBQXqEqqRHxRRd8btJ6Xm"
    "5NHE7URp/HFYHCwWn9p2edEy/9A7Ra7RnaQ1LfHxBThaZPXF95bX15N/MZvkgylvrSJ66FcBazypKNTHetczdRgOEqBDRW4wtMXR"
    "lXyq6G6PhIHDO5sa2UQqxt8YKvfG/PyFmQnx/212Wm6nrYYz0UfrVsxeqeTUGsu0xPGzf/6Saxda17ls7OwU0yq6s456EAjREDTD"
    "J0Pc4wXqOFTRKo5GgIGDajdCjWoIUQjJEmKGC5Htc177g+glm1rQYn35+fkPSUcSIvpoSSjbmzBLZDo2PnbP6X3N/1aTseyYdxhj"
    "yUxGFob8IDaoMTneT+4G6ITBkDqJFpJA5aHu77rFxlQmkxliSIiJaLIktRigt+BTkbfqsWWfzD7fPfop3f/zX352uiyiapC9s0vz"
    "G8EJtEHyj975ZWfHz1bnoB54omaoCEkVnwJBLZU0zbbetsK5L+2KNeuYqGoY1NB3Q+nVHmqvO9doopeaauEuUVNiGjkpgWrERYhq"
    "iSmxOOtCXr7+nqVP+v6+F9y3PyJpbyVpHtkFIKvb2L/9y5tnvJR/povzTn2AiCUq9OrE1kVhG4X5xcL9+aYtH9739psPq981+UVO"
    "uWGoGXXfUA2gqoZqOfBDoC4ON+CUC7Pu556z7sCJLYfn6Cut760xiiBZjg+R4CFEIWlGb7YOUrxgnpX/q3XRg6vo7B3I7GHj02kM"
    "MxKvec+Gb6bWPieyOFuTNXIxBnZ0oR5EtJmLVW8bO85tlvl5OzoHzW3ZRe1rhxJyzmCzoZtICRJo3kSSGwLc/xlKu21+3jm2Aq4E"
    "rpw47bbzB3HwsZhNvAxXRySCEQHJ6c3WaXLl4VXQb+9/wS+P2/Q96t8WtD90B1ZfbZmRmL/9B+cmU/4Ji7M1iRznYNtm2LYlEEwu"
    "KWwsTDzGn/PUv9rROWiO9tUZqkJHEmtHc4UBOAfBg6vBO8R5qMOvOPpdRDaldvHcQ34Uzz7k5Y3Y+2sBQ0hCHZSQIJHTna1TY+zo"
    "WT/5BWYkMvObidI8xM+tOzYUb/3uf46m8V/pLzggp7cdtj0A/V6gaBU29q+cyLa9uPrU4T+irSNgx4aH7GQdwAXwAZwfqmpdga9/"
    "XWmUmenIjESm1lhtq6nOeuYnMu2/QRRPUHBeCRFiyNk+50Jz/K3lhQvTTEtkjdq9ANg2zNyqrbdcuzKk/AL1dQIM81thfguEEMnH"
    "Cut6V7x4v/qE7ecfu8CUWjoSHlFFvBO8A79Tih5qB5V/ZF82Mx3pSOKdG3J31uHfboTetKgKgYRLiksQg0l1L/lgP73k4vl9uBV9"
    "pCR6N8CpQwU6qa5nP4FprCD5wPwDRrrbgBSxRW5Cd/1++2w+cV3nmEhbDTO/JboIXvFeqd0QnA8jsG74/9rf8OyFz/e8c0M+OPuw"
    "yzLtn45p5DifiAlCMlL1QipaB1Rd+QgdSY+kqtnuEGw6tk669DmDYN6mdT/Q25LhelC2Ehhj1M2NmzD9i09PD5haY+n89kDYRJdi"
    "8IK6BKokTTivmTjvf4W1kdVrVz9EzVZuPSfN7K+Z68jfZWfc/srYXPJyvPcYsSSsdudTsPm7mp/b+pnBtDxAW82vx62/wqJ17T6s"
    "5bKMhfsdgzlD2UJjVCltlqXBadu/On0fq6/OmDk2/EZkx6xNrINGEb83cF3UNkqiUyQrxVcYqf7HCIGOeFvXse7h51wzYwHKscb7"
    "+65/oxqbE1CMitQupImJiRiqPwc6sNYAqa2YjgwzE6HdNnQ6aemf/OsTdwRzW6q6Tdl+n2rWFCkaURuTubHxh+mSk/9QR5Leu5LF"
    "cN7y1V9/ozONtggrycqtJgvn+JkTvwJtg3YUQY+/432N3qZ7TjJ5WFkIUfIqNZuNrIhm/cxzrlhH++qMzrHBnr7xn1K57M2kgSPP"
    "MrIsalFk1vh7nmxXHXrX+3HMTBumZ+JuCa49xkAnLQ78VMpbLbbf6yBlQkSjF9FIaUOn92jD+BH9V9+Vb61uXz2z/i6z4pBWa9sN"
    "Fz7fD/MmSVMzU3aGmbj1vjs/2VxVvEddJGWCKTJSCf1+P77mhlc86zvPO+ZuOip5ccsXnFt8U0KtWCBixaeoZevJD7BlNbLqSiCe"
    "dMfRp4nG/b71zOs/ZFi3NgEk5bUs3AfVvIBCSklMlonvbej+y9uvGrLso01ARZlaY9d1jg39b6zedMOFz/dMrbHD3AlmpmYSgPMc"
    "1VvwcbAYB9WCd9VCdN1tvooGq3n/CYhoW8+U081hPxZXbxQpLE4TPkHQQHOJqVz+NAFefdPxn9R9GufUQV44YtFOar72kgNwg+ez"
    "cI+iGI0ONCWMxaJfFxFl9WMsbww3RYZSU3m4TaqTOB/E+iiZV8liGI4QjIZkI8A3Prss73QkGdL/RgwkH0kpSjle6uyWz7z0aV/9"
    "5ovXve7SAfqhLfeZ1B2MLX/fHcc3MoCYqiO1P9+i7nnKCYsm0Jjhu74xWV7hhtl3Yt1jL3CgCDMzBtbs8fOtCh31dYbJBNWEqKIY"
    "BIjBCjrknmL//RVAklyD8x/QhDWNPDMLvPdVx77sX+5yz/heqdmRulmqomHLwqSVd4bBiiFA3zuSwWaQpGgENQkkk5RuOz5fdffM"
    "Lpv6nSrAurN28xB3mawaLyQxGFFEMrwqEpRkcwCa899TgCK5jb4O0TSaoah771hx1JtvvXHzkT81zXrVoOvrIm/kzoeU52nSpezA"
    "DEAWtz6dagGMQAxgTEJA8BtnZqYjU1OWmZnHVgAaBcOrfvKT1o66cYj3O8hz8JMZy+tt929+7iu3uJipREvSiCEhMhK6jxSjmGD8"
    "GUMJ5qU+IIvJFFJ/vD7/iK9uv+iUTYzFVTJb10WR5c5ZzTITy/GUpxifYgRIvU37EStIUUQDaISUUOfvAmDLs3+nCni7rWb2Qfdt"
    "l1ifVNa7xPrkWT8fmlc9W7VwnuSiIXhLcIYQMkLMiD7H143h2muHYc/+ZTmA8IDLizeVZ9w0ZXuHvDD14/leyqJfZ7FfZQyqpu8O"
    "yrRjR+NggwhU8xOkCBpFNY4ABkTj5sdUddNdwyCinYPvK2KQw7RbKR6vQQI9pyGZJ228//5W9CaGYAnB4pPFe8EFxUcl+KENrjx0"
    "pQJs5NCgqvMpyrNrWmvczX9RZ6Y7S24lRHTgjfTi2NhiPWa6dfNgo6qoHwyJJSbQBElHAH3vUasjMiwMDUdCVWhtEvFSE6yoF8Hr"
    "6BNPmlQfMoI3hDgEGYMluIwUCnwofzWbY62RGC1oote97FmnHleF2DxNB05JmQ0h0zSwnxlszx7o7mi9KNtZ+dkFLFqwAU0JFbWP"
    "lkhWtDePbx0zwnKgIYLIDi6+V7W5TUQUcgExozB/mAFEb8QHQTCIUSBhESQmcpuGPvPWoZnc3l3aIA0mxffMku6R773nJ0vPoLDj"
    "2nf92CzHbDd+qXrfBR9cce67z+lm9oVmGK+lMHQNCdLQ/kQTEJbv7UkSQP6RO/5mthHuNLjbZNFtNPXEHfmFix/n5INrBmKoEtSK"
    "eiAoeGBxh8Q6k+AyvLOEOlcfCmLICS7D90Zp0DHDpRbj9kka+RNsN31k6clHlcm0TtNBqNU0xqQb7xnX+i+54J351tP+4cHBhz53"
    "aTZKa7qIBTGKMZA8Gh2k9JRHLADv/jKkPCC4+g34cj9SAmPRCCHFVwEfxWlSI5BAVFAETGJJnNTFaFJKGSF5RBT1w1RUgu7OB9YO"
    "ZR56259ror88ff3lZ8299OSN0ShqjRC0nljKa+b+9Bs7hucdCDNTJhuGM+bBmBRkZId4QSo0s4cJoOs68WGik4dJcH2XXlexJpAK"
    "JVvMMTqAM4XBCbpzflUzPMjYuU1VgTYKkkQCXlCLIEgGsvsYI6Eq4++/9OfPePBl03de9Kff9CY7JNZ1Rd4qG0vllf4DMrHsD089"
    "ZK7TuY1O20AnjrYn3oaaUbwhIGIIA1VpHrr0qI88Ye66T/wS2gY6CZDy9V97UWosWUaRp1iuNGON6s7F81/yM1zfYkQICEQoSkGD"
    "wJnK4DowdmiDCBgFC9u3qYozGmsdvkJhUVEQxYSMkI1e8YBNwplnyvznOhtv//KpX4zZ2Btjr+oz1hrLGvq2+J7+g/UBXJr1yueO"
    "on3dlQ9a5YYUEyoYJIFJQkpejRnvud6rgYs4flnOFdSNEy5a7UJ2NUSUDGyk58O9z27f8qzb7t+SIAeRIWHlATF1wojSvkYwYfj7"
    "CKCaUTrocqgsmIQSSBgCAetUxUuk3Tac0vGqKksPGlzsMn9yqgeVae0zVtj05/ak7Pvbj4g/E++/P/+TC7fDlIVhYDIkhzGzgVgv"
    "oDFDg5ICpCCEmuD9qe1227D11jQslPkVVLUyWKzobXfs2BzVVeXs3ctzfJ3wNfgB+D7UPbQamKQq9FWpA1QJBgkqhdqyzC9V7Sta"
    "C+oMsYboDSHY6MRKndI4nU464KtnLJ+4+KPfqTJ7cvAayFtl1rRv4t2zVy0ctu2mlEIry+tvA8LqLbJHTaZtundcvs2oXktCSSmi"
    "EYnB4vpBVf/g3Eu3nsgNFw6rDPUg4AbgKotzFl9bqn7KV/hEXY8q1wEGYVTNHhWY+sEwiMP/qgi1Ig60i1AbS2WQQYYMsqR1HmM+"
    "2Qh1Mduw2/5t+Vc+84IFv+THXosTUigwMlGP7zu+Opy6447uE7OfqtcVxtcLxtorAWXd2rgHwLUGwFi+igYheCH6kbsIqB8kF9x5"
    "B76ivQwQDf0C7xRfKa4anjO4PrFnZZfk/AB8NRr1cDcHThkE6HmoE7iRmwDwBpwkdRKUZoYdy82i+/ryunheT098S1fyH3rKp8di"
    "KSLNW/Z51qpDd7zvnlXVftX65KsSk1SMXta/4RubmJralW+OAK6LgBx0uL3MpHCnpJgRfCIGSMEQ6piUgx/cvPkiQCXWA0nJaKhF"
    "fB2lrqCqSP1bhNoZ6lF50IWRNB1nglCNDkPriFQJ6oTWCvMgtXhSw2DHm8abG5vd+hXjK0/4u20TR19cZ83zfGw0UrEMo/kFR+TN"
    "F8++Y/2pYcyu0dpFkiSTNBVZ/pkhwz+0bKiw2t51xRW1sdnZYIQYVFOAFBFNFt/3McmJ+RHvPy9t+PhlNi2caVLKNcZC4yASXDIL"
    "yxVfJ9we0nMD8F7PBB0CjuCSUsVEPwUGSVLESLD7GK93FVX3LSuf8JI3hyf/8asWg7sxmPKPko5jzfhcc+n4ictO+8FZN5x14+XB"
    "cLrWfQcpYKUQCf+9/29fv2lPcvm1uui6CG1z9NNf9DU0bEDJiT4SAxo9xGSpez7G+OH8ee/7Urj+Y50xeLEJ/iYorLh6aapnBV8r"
    "zgVxPhB8JKRIDFEwSl1Hah+pQkYscrKJTOrI9jt/XE30t7596ZOPnuYP3vqULfnktV7KDyY7YcVOkOfF11YuWXVEeM/lrS3L81tT"
    "jC/F9Ws0CinlJsTFiVb5V0Nqfrb+hkagIfqxg15xZF2n65KiZNZgG0KWg22AtZHGZG6z4tayHD+1/+O/+WHjpZ96jVOdWtJa+d75"
    "xS0bGF/1dBBo5NBaCWnhlkNuftqRtx104yyTy8exfocdH1+fLcmvGGs1rqmLYsI3G68P2p/W8cZSNT1MI0ek+mm57+SHi/d+cdP2"
    "RnWuink1blFJyYO3RIJktpEb8476jpkvP5z0HqbTaXhTccDxH/YxnYdoTZbnmBxsDiaHrIw0WrnkJcaUVxbN4vwnPu2AH97xlXcs"
    "Nlf//XOdlaPEFk9NtrFPKpcUNo+3hJkTzytffuEb82XLtpvlyzazbGKizvKjvHCi5vEFOtZCc480S0S69+cTrbOWX/KvV2/dsPFt"
    "MbenawwGN/BoEDQKqkEkaxjxXwn3XP52WJ3xCHXVh0lkhzdn+x/35ZTsnymxlryRq7FgC8gbYItE1hCKcSt5C0TnrS03mLz4kbRa"
    "t2XkD1YU/WwsL7LG+L4B+1QdK1cmaw5NuTlci8aTtDUBVqFI0GwhTX9ftmT875dce9X3F6+46jhfcEZSu4x6RyKF0cmvV4ka1NpG"
    "pvqDp7fK4zZuJMJM2hkP702vmsCUmZqa4rIbZi51Vf8EfL+mHM+xDcgyMA3ICsgaUWyJ5o2cvAWNScibiFjIMrRRIo0xNG9A0YBM"
    "RqAymJiEZgaT5Y+LsvHN8oeX3N7/0fUvjZk5RW22inoRYnQQM5KHGEGDF7KGxW9ojk+8csfGmbkRj6RH2Yw3TFFWX03juo92/tnP"
    "bXmdzt3txBirRVPImpA1IC+Hn7ZQ8jKRl4otwRZCXsjwe67khaUYs0zuA60GMjF+n5ksryoWt1zDuu9k7sEH/igJr1OTN3GLEIJD"
    "gyVFIQWG0VWKiCky5eoVrXzqgdsvmd0jPn4s3YbDh9uq5hOv+acvxKr3Tp27M9GfiwRvwexhlwXY5lB9syZkJdocNzI2CWMtlYnx"
    "rixZ8sus1dzIYNu9/OyGgd5/x5NCHV6imX0yqsMAIQZHShYNMpIYxBghZkImRsI/7nfAxLt/cd3MYG/A7UU7pQoIAlq+Yc0HXB3O"
    "SSkUuAUn6g2oUSNgs6E0yyY0mtiiqabI+mrMHMFtojc/x9YHTJp9cIXWg4PVFssxDI/R/CCgSVE1xCDD2lAATZEUhCSZkdDNTH5a"
    "/fPvfGHPzf999YsKU2sMM9Nx8hWf/U89LT+t1hytySPJezURETEqw64MBCSGJP1+0KqnmnxG0hwZ5YBaQ4iB5JSkhuR3S0uTElNE"
    "g0XFChGjXFI27F9377ps44jlH5FQfreG2NHJUruNOff6z77L+/RBVXlaigPED1Sj86QkaBIQQYYJJujwGCB6HbaIeCHGkaRUiUGJ"
    "MQ1dQMpBkOQwqlfZwpzn7v7OFbqHC3t8O35HR2IA+7/zgrG5e3pvCqF6KzEcpWJyYhyVOtwoKyGhcUhyKSApoTpqDdFgiNEOWy9A"
    "UoToNhkxV2S5+cf6zm//QHdnPOytSv5+Wpr3OCcUYOzYsw/1aXBccvEYDeE54J+I2ExTGt6QFNWApIgmh4kRDQOIaU7U341ync3N"
    "90rLNSPq3+WuHovUfl892ztt81ds4kmr2+W8z57gTP/AVFX7qoalmlIzJW9zNKQYFgSdy2LcZMcn7++u//ysPiSagt8V2O+3Kb3d"
    "NqzFsG6jPoYXE1htYaU+WgLZm+v/AtBm31RySJgIAAAAAElFTkSuQmCC"
)
LOGO_64_B64 = (
    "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"
)


if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        sys.exit(0)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    sys.excepthook = lambda *a: log_exc("".join(traceback.format_exception(*a)))
    threading.excepthook = lambda a: log_exc("".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
    App().mainloop()
