"""
PowerControl 3.4 - Monitor hardware + ottimizzazione di Windows + overclock GPU (NVIDIA / AMD) e ventole
Hardware monitor + Windows optimization + GPU overclock / fan control for Windows.

Novita' 3.4 / What's new
  - Interfaccia grafica rinnovata: pannelli piu' puliti, badge stato live nell'intestazione,
    grafici migliorati e anteprima grafica interattiva della curva ventola GPU.
  - Supporto logo esterno (PNG/ICO/JPG, es. logo.png / powercontrol.png / Designer (6).png) con
    ridimensionamento opzionale via Pillow e fallback vettoriale integrato.
  - Filtro di ricerca istantaneo nella pagina Sensori e maggiore stabilita' del refresh.

Novita' 3.3 / What's new
  - Menu OTTIMIZZAZIONE: tasto "Ottimizza ora" (impostazioni sicure e reversibili), piano energetico,
    USB / PCI Express / dischi in alimentazione di rete, Modalita' Gioco, registrazione Xbox,
    HAGS, accelerazione mouse, effetti visivi, app all'avvio, pulizia file temporanei, cestino, DNS, RAM.
    I valori originali vengono salvati: "Ripristina originali" annulla tutto.
  - Logo e icona del programma, impostazioni salvate in %APPDATA% se la cartella non e' scrivibile,
    file di log degli errori, finestra che ricorda posizione e dimensione, scorciatoie Ctrl+1..9,
    meno sfarfallio nelle pagine GPU e Dischi.

Novita' 3.0 / What's new
  - Menu OVERCLOCK (GPU NVIDIA via NVML / AMD ADL Overdrive8): power limit, offset clock core e memoria,
    ventole manuali o con CURVA personalizzata, profili salvabili, reset sicuro.
    Protezioni: conferma prima di applicare, minimo ventola in base alla temperatura,
    ripristino automatico all'uscita e in caso di temperatura critica.
  - Limite stato massimo CPU (powercfg) per ridurre calore e consumi.
  - Pagina SENSORI: tutti i sensori di LibreHardwareMonitor con min / max / media.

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
import tempfile
import threading
import time
import traceback
import tkinter as tk
from tkinter import messagebox

import psutil

try:
    from PIL import Image, ImageTk  # type: ignore
    HAS_PIL = True
except Exception:  # noqa: BLE001
    HAS_PIL = False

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


DATA_DIR = BASE if _writable(BASE) else os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"), "PowerControl")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
LOG_DIR = os.path.join(DATA_DIR, "logs")
ERROR_LOG = os.path.join(DATA_DIR, "powercontrol_error.log")
NO_WINDOW = 0x08000000 if IS_WIN else 0

CPU_TEMP_WARN = 90
GPU_TEMP_WARN = 85
GPU_TEMP_CRIT = 92

LUID_RE = re.compile(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)", re.I)
ENG_RE = re.compile(r"engtype_([A-Za-z0-9]+)", re.I)
CORE_RE = re.compile(r"core #(\d+)")

DEFAULT_CURVE = [(40, 30), (55, 40), (65, 55), (75, 75), (85, 100)]

# ------------------------------------------------------------------ tema 3.4
C = dict(
    bg="#060911",
    panel="#0d1424",
    panel2="#090e19",
    line="#1c2942",
    line_hi="#2b426b",
    text="#eef6ff",
    dim="#7e92b6",
    cyan="#00e5ff",
    violet="#a855f7",
    green="#2ef28a",
    amber="#ffb32c",
    red="#ff3b5c",
    pink="#ff3399",
)
F_TITLE = ("Segoe UI Semibold", 11)
F_SMALL = ("Segoe UI", 9)
F_MONO = ("Consolas", 10)
F_BTN = ("Segoe UI Semibold", 9)
F_BIG = ("Segoe UI Semibold", 20)

# ------------------------------------------------------------------ lingue
TR = {
    "it": {
        "app_sub": "v3.4  //  MONITOR  •  OTTIMIZZAZIONE  •  OVERCLOCK",
        "nav_dash": "Panoramica", "nav_cpu": "CPU", "nav_gpu": "GPU", "nav_ram": "Memoria",
        "nav_io": "Dischi e rete", "nav_fps": "Gioco / FPS", "nav_sens": "Sensori",
        "nav_opt": "Ottimizzazione", "nav_oc": "Overclock",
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
        "hotspot": "GPU hotspot", "memjunc": "Temp. VRAM", "disk_temp": "Temp. disco",
        "fan_rpm": "Ventole (max)", "mobo_temp": "Scheda madre", "engines": "Motori GPU",
        "stat_temp": "Temp. min/max/media", "stat_load": "Carico min/max/media",
        "stat_power": "Potenza min/max/media",
        "sensors": "Tutti i sensori", "sens_name": "Sensore", "sens_type": "Tipo",
        "sens_val": "Valore", "sens_min": "Min", "sens_max": "Max", "sens_avg": "Media",
        "sens_reset": "Azzera min/max/media", "sens_filter": "Filtro:",
        "sens_none": "Nessun sensore disponibile. Avvia LibreHardwareMonitor come amministratore "
                     "e tienilo aperto: PowerControl leggera' tutti i suoi sensori.",
        "src_lhm": "Sorgente: LibreHardwareMonitor", "src_acpi": "Sorgente: ACPI (solo temperatura)",
        "src_none": "Sorgente: nessuna",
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
        "oc_ready": "Overclock pronto. ",
        "oc_gpu": "GPU (NVIDIA / AMD)",
        "oc_core": "Offset clock core (MHz)", "oc_mem": "Offset clock memoria (MHz)",
        "oc_fan": "Ventole GPU", "oc_fan_auto": "Automatico (driver)", "oc_fan_manual": "Manuale",
        "oc_fan_curve": "Curva", "oc_fan_pct": "Velocita' manuale (%)",
        "oc_curve": "Curva ventola:  temperatura (C)  ->  velocita' (%)",
        "oc_curve_prev": "Anteprima curva ventola",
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
        "opt_startup_empty": "Nessuna app all'avvio trovata.",
        "opt_startup_note": "Disattivare un'app non la disinstalla: puoi riattivarla qui quando vuoi. Lascia attivi "
                            "antivirus e driver.",
        "opt_startup_more": "... e altre ",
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
    },
    "en": {
        "app_sub": "v3.4  //  MONITOR  •  OPTIMIZATION  •  OVERCLOCK",
        "nav_dash": "Overview", "nav_cpu": "CPU", "nav_gpu": "GPU", "nav_ram": "Memory",
        "nav_io": "Storage & Network", "nav_fps": "Game / FPS", "nav_sens": "Sensors",
        "nav_opt": "Optimization", "nav_oc": "Overclock",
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
        "sens_reset": "Reset min/max/avg", "sens_filter": "Filter:",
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
        "oc_ready": "Overclock ready. ",
        "oc_gpu": "GPU (NVIDIA / AMD)",
        "oc_core": "Core clock offset (MHz)", "oc_mem": "Memory clock offset (MHz)",
        "oc_fan": "GPU fans", "oc_fan_auto": "Automatic (driver)", "oc_fan_manual": "Manual",
        "oc_fan_curve": "Curve", "oc_fan_pct": "Manual speed (%)",
        "oc_curve": "Fan curve:  temperature (C)  ->  speed (%)",
        "oc_curve_prev": "Fan curve preview",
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
    },
}

LANG = "it"
REG = []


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


def _wmi_query(namespace, wql):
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
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    except OSError:
        pass


def log_exc(text=None):
    try:
        os.makedirs(os.path.dirname(ERROR_LOG), exist_ok=True)
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + APP_VERSION + "\n" + (text or traceback.format_exc()) + "\n")
    except OSError:
        pass


LOGO_CANDIDATES = (
    "logo.png",
    "powercontrol_logo.png",
    "powercontrol.png",
    "Designer (6).png",
    "Designer (6)_2.png",
    "powercontrol.ico",
    "logo.ico",
)


def find_logo_file():
    roots = [getattr(sys, "_MEIPASS", None), BASE, os.path.join(BASE, "assets"), os.getcwd()]
    for r in roots:
        if not r or not os.path.isdir(r):
            continue
        for name in LOGO_CANDIDATES:
            p = os.path.join(r, name)
            if os.path.isfile(p):
                return p
    return None


def make_vector_logo(size=56):
    """Fallback vettoriale leggero se non viene trovato un file logo esterno."""
    try:
        img = tk.PhotoImage(width=size, height=size)
        img.put(C["panel2"], to=(0, 0, size, size))
        pad = max(3, size // 12)
        for x in range(pad, size - pad):
            img.put(C["cyan"], to=(x, pad, x + 1, pad + 2))
            img.put(C["cyan"], to=(x, size - pad - 2, x + 1, size - pad))
        for y in range(pad, size - pad):
            img.put(C["cyan"], to=(pad, y, pad + 2, y + 1))
            img.put(C["cyan"], to=(size - pad - 2, y, size - pad, y + 1))
        cx, cy, r = size // 2, size // 2, size // 3
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                d2 = (x - cx) ** 2 + (y - cy) ** 2
                if (r - 3) ** 2 <= d2 <= r ** 2:
                    img.put(C["green"] if y > cy else C["cyan"], to=(x, y, x + 1, y + 1))
        for y in range(cy - r - 2, cy):
            img.put(C["cyan"], to=(cx - 1, y, cx + 2, y + 1))
        return img
    except tk.TclError:
        return None


def load_logo_image(size=56):
    """Carica il logo da file esterno (PNG/ICO/JPG) ridimensionandolo in modo pulito, o usa il fallback."""
    path = find_logo_file()
    if path:
        if HAS_PIL:
            try:
                im = Image.open(path).convert("RGBA")
                im = im.resize((size, size), Image.Resampling.LANCZOS)
                return ImageTk.PhotoImage(im)
            except Exception:  # noqa: BLE001
                pass
        try:
            raw = tk.PhotoImage(file=path)
            w, h = raw.width(), raw.height()
            if w > 0 and h > 0:
                if max(w, h) > size * 1.5:
                    factor = max(1, round(max(w, h) / size))
                    raw = raw.subsample(factor, factor)
                return raw
        except tk.TclError:
            pass
    return make_vector_logo(size)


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


class _PdhFmt(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("value", ctypes.c_double)]


class _PdhItem(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("fmt", _PdhFmt)]


class PdhGpu:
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
    if IS_WIN and not _PDH["bad"]:
        try:
            if _PDH["obj"] is None:
                _PDH["obj"] = PdhGpu()
            r = _PDH["obj"].read()
            if r is not None:
                _PDH["empty"] = 0 if r else _PDH["empty"] + 1
                if r or _PDH["empty"] < 6:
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
            nm = ctypes.create_string_buffer(256)
            fn = getattr(self.lib, "nvmlDeviceGetName", None)
            if fn and fn(self.h, nm, 256) == 0:
                self.gpu_name = nm.value.decode(errors="replace").strip()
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
        for tp, pc in pts:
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
    pct = int(clamp(pct, 30, 100))
    if temp >= 85:
        return 100
    if temp >= 75:
        return max(pct, 70)
    if temp >= 65:
        return max(pct, 40)
    return pct


# ------------------------------------------------------------------ overclock (AMD ADL, Overdrive8)
class _AdapterInfo(ctypes.Structure):
    _fields_ = [("iSize", ctypes.c_int), ("iAdapterIndex", ctypes.c_int), ("strUDID", ctypes.c_char * 256),
                ("iBusNumber", ctypes.c_int), ("iDeviceNumber", ctypes.c_int),
                ("iFunctionNumber", ctypes.c_int), ("iVendorID", ctypes.c_int),
                ("strAdapterName", ctypes.c_char * 256), ("strDisplayName", ctypes.c_char * 256),
                ("iPresent", ctypes.c_int), ("iExist", ctypes.c_int),
                ("strDriverPath", ctypes.c_char * 256), ("strDriverPathExt", ctypes.c_char * 256),
                ("strPNPString", ctypes.c_char * 256), ("iOSDisplayIndex", ctypes.c_int)]


class _OD8Init(ctypes.Structure):
    _fields_ = [("featureID", ctypes.c_int), ("minValue", ctypes.c_int),
                ("maxValue", ctypes.c_int), ("defaultValue", ctypes.c_int)]


OD8_GFX_MAX, OD8_UCLK_MAX, OD8_POWER = 0, 8, 9
OD8_FAN_T = (19, 21, 23, 25, 27)
OD8_FAN_S = (20, 22, 24, 26, 28)
ADL_ERRORS = {-1: "generic error", -2: "ADL not initialised", -3: "invalid parameter",
              -4: "invalid parameter size", -8: "not supported", -9: "null pointer",
              -10: "adapter disabled", -20: "set incomplete (some values refused)",
              -23: "administrator rights required", -27: "GPU in use"}


class AmdOd8:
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
            cands.sort()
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
        if i >= len(self._init):
            return None
        f = self._init[i]
        return f if f[0] and (self._caps & f[0]) and f[2] > f[1] else None

    def _write(self, changes):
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
    errs = []
    for flag in ("/setacvalueindex", "/setdcvalueindex"):
        rc, out = sh(["powercfg", flag, "SCHEME_CURRENT", "SUB_PROCESSOR", "PROCTHROTTLEMAX", str(int(pct))])
        if rc != 0:
            errs.append(out)
    rc, out = sh(["powercfg", "/setactive", "SCHEME_CURRENT"])
    if rc != 0:
        errs.append(out)
    return " ".join(errs)


# ------------------------------------------------------------------ ottimizzazione di sistema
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


def _hkey(name):
    import winreg
    return winreg.HKEY_CURRENT_USER if name == "HKCU" else winreg.HKEY_LOCAL_MACHINE


def reg_read(hive, path, name):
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


def pc_active():
    rc, out = sh(["powercfg", "/getactivescheme"], timeout=8)
    m = GUID_RE.search(out) if rc == 0 else None
    return m.group(0).lower() if m else None


def pc_set_active(guid):
    rc, out = sh(["powercfg", "/setactive", guid], timeout=8)
    return "" if rc == 0 else (out or "powercfg error")


def pc_ac(sub, setting):
    rc, out = sh(["powercfg", "/query", "SCHEME_CURRENT", sub, setting], timeout=8)
    vals = HEX_RE.findall(out) if rc == 0 else []
    if len(vals) < 2:
        return None
    try:
        return int(vals[-2], 16)
    except ValueError:
        return None


def pc_set_ac(sub, setting, value):
    rc, out = sh(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", sub, setting, str(int(value))], timeout=8)
    if rc != 0:
        return out or "powercfg error"
    return pc_set_active("SCHEME_CURRENT")


class Tweak:
    id = group = ""
    admin = reboot = logout = auto = False
    risk = "safe"

    def state(self):
        return None

    def snapshot(self):
        return None

    def apply(self):
        return ""

    def restore(self, snap):
        return ""


class RegTweak(Tweak):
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
        self.fast = fast_plans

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


def clean_temp():
    if not IS_WIN:
        return 0
    freed, cutoff = 0, time.time() - 86400
    dirs = [tempfile.gettempdir()]
    if is_admin():
        dirs.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp"))
    for base in dirs:
        if os.path.basename(os.path.normpath(base)).lower() not in ("temp", "tmp"):
            continue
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
                    os.rmdir(root)
                except OSError:
                    pass
    return freed


def empty_recycle():
    if not IS_WIN:
        return ""
    try:
        rc = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7) & 0xFFFFFFFF
    except Exception as e:  # noqa: BLE001
        return str(e)
    return "" if rc in (0, 1, 0x8000FFFF) else f"0x{rc:08X}"


def flush_dns():
    rc, out = sh(["ipconfig", "/flushdns"], timeout=15)
    return "" if rc == 0 else out


def trim_ram():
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
                if self.active:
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
                if IS_WIN and time.time() - last_acpi > 30:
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

        dio, nio = psutil.disk_io_counters(), psutil.net_io_counters()
        io = {"r": 0.0, "w": 0.0, "dn": 0.0, "up": 0.0,
              "sent": nio.bytes_sent if nio else 0, "recv": nio.bytes_recv if nio else 0}
        if self._last_io and dio and nio:
            lt, ld, ln = self._last_io
            dt = max(now - lt, 0.001)
            io.update(r=max(0.0, (dio.read_bytes - ld.read_bytes) / dt),
                      w=max(0.0, (dio.write_bytes - ld.write_bytes) / dt),
                      dn=max(0.0, (nio.bytes_recv - ln.bytes_recv) / dt),
                      up=max(0.0, (nio.bytes_sent - ln.bytes_sent) / dt))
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


# ------------------------------------------------------------------ widget grafici 3.4
class Card(tk.Frame):
    def __init__(self, master, key=None, **kw):
        super().__init__(master, bg=C["panel"], highlightbackground=C["line"], highlightthickness=1, **kw)
        if key:
            hdr = tk.Frame(self, bg=C["panel"])
            hdr.pack(fill="x", padx=10, pady=(8, 3))
            tk.Frame(hdr, bg=C["cyan"], width=3, height=14).pack(side="left", padx=(0, 7))
            lbl(hdr, key, fg=C["text"], font=F_TITLE).pack(side="left")


def kv(parent, key):
    row = tk.Frame(parent, bg=C["panel"])
    row.pack(fill="x", padx=10, pady=1)
    lbl(row, key, fg=C["dim"]).pack(side="left")
    v = tk.Label(row, text="--", bg=C["panel"], fg=C["text"], font=F_MONO, anchor="e")
    v.pack(side="right")
    return v


class Btn(tk.Label):
    def __init__(self, master, key=None, text=None, command=None, accent=None):
        super().__init__(master, text=t(key) if key else text, bg=C["panel2"], fg=C["text"], font=F_BTN,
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
            self.config(bg=C["line"] if hover else C["panel2"], fg=C["text"],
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
            self.itemconfig(self.val