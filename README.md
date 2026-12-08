PowerControl

Monitor hardware in tempo reale, controllo ventole e overclock GPU/CPU per Windows.

PowerControl è un'applicazione desktop leggera scritta in Python con interfaccia grafica Tkinter, progettata per monitorare i parametri vitali del PC, registrare log e gestire potenza, frequenze e ventole delle schede video NVIDIA e AMD.

Funzionalità principali

Monitoraggio Hardware & Grafici

Panoramica e Grafici Live: indicatori circolari (gauge) e grafici storici in tempo reale per carico e temperature di CPU, GPU, RAM e VRAM, con calcolo automatico di minimo, massimo e media.

CPU dettagliata: utilizzo e temperatura per singolo core, frequenza reale, potenza assorbita, uptime, numero di processi e classifica dei processi più pesanti per CPU e RAM.

GPU completa: supporto per schede NVIDIA (tramite nvidia-smi e contatori Windows) e AMD / Intel (contatori Windows PDH + sensori), con temperatura core, hotspot, temperatura VRAM, clock, potenza, RPM/percentuale ventole e utilizzo per singolo motore (3D, Compute, Copy, Video Encode/Decode).

Dischi, Rete e Batteria: spazio occupato sulle partizioni, velocità di lettura/scrittura disco, traffico di rete (download/upload) e stato della batteria.

Sensori avanzati: lettura automatica di tutti i sensori esposti da LibreHardwareMonitor / OpenHardwareMonitor (scheda madre, dischi NVMe/SSD, ventole di sistema, tensioni) con fallback ACPI.

Overclock & Controllo Ventole

GPU NVIDIA (via NVML nvml.dll): regolazione del Power Limit (W), offset clock core e memoria (MHz), controllo ventole automatico, manuale o tramite curva temperatura/velocità personalizzata.

GPU AMD Radeon Vega/RDNA (via ADL Overdrive8 atiadlxx.dll): regolazione limite di potenza (%), offset frequenze core/memoria e scrittura della curva ventole a 5 punti direttamente nel firmware della scheda.

Profili e Protezioni di sicurezza:

Salvataggio e caricamento rapido di 3 profili personalizzati (settings.json).

Finestra di conferma riepilogativa prima di applicare qualsiasi modifica.

Velocità minima automatica delle ventole in base alla temperatura raggiunta.

Ripristino d'emergenza automatico ai valori di fabbrica in caso di temperatura critica (>= 92 °C) e opzione di ripristino automatico alla chiusura del programma.

Limite CPU: regolazione dello stato massimo del processore tramite powercfg per ridurre temperature e consumi.

Strumenti Extra

Overlay in-game: finestra trasparente ridotta e sempre in primo piano (topmost), trascinabile sullo schermo, con FPS, CPU, GPU e RAM.

Monitoraggio FPS e Frame Time: integrazione opzionale con PresentMon (Intel) per rilevare FPS medi, 1% low e frame time dell'applicazione attiva.

Registrazione CSV: esportazione dei dati telemetrici in tempo reale nella cartella logs/.

Multilingua: interfaccia completa in Italiano e Inglese selezionabile con un clic.

Requisiti e Installazione

Sistema operativo: Windows 10 / Windows 11

Python: 3.8 o superiore

Dipendenze: psutil

pip install psutil


Avvio da sorgente

python powercontrol.py


Permessi di amministratore: molte funzioni (overclock GPU NVIDIA, limite potenza CPU, cattura FPS con PresentMon) richiedono l'avvio come amministratore. Puoi avviare lo script da un terminale con privilegi elevati oppure usare il pulsante "Avvia come admin" direttamente nell'interfaccia.

Sensori aggiuntivi e FPS (Opzionali)

Temperature CPU, GPU AMD/Intel, ventole di sistema e dischi: avvia LibreHardwareMonitor come amministratore e lascialo aperto in background; PowerControl rileverà i sensori automaticamente.

FPS in gioco: scarica PresentMon e posiziona l'eseguibile (PresentMon*.exe) nella stessa cartella di powercontrol.py.

Compilazione in .exe (PyInstaller)

Se desideri creare un eseguibile autonomo per Windows riducendo i falsi positivi degli antivirus:

python -m pip install pyinstaller psutil
python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --uac-admin --name PowerControl powercontrol.py


(Si consiglia l'uso di --onedir e --noupx invece di --onefile per evitare segnalazioni euristiche da parte di Windows Defender).

Avvertenze e Licenza

ATTENZIONE: l'overclock può causare instabilità di sistema, crash e, in casi estremi, danni all'hardware. Utilizza queste funzioni a piccoli passi, monitorando sempre le temperature e a tuo esclusivo rischio.

Distribuito sotto licenza MIT.
