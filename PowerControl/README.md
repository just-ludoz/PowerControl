# PowerControl

Pannello di controllo per **monitoraggio e gestione di prestazioni/consumi** su Windows.
Non è un overclock a voltaggi e moltiplicatori: usa strumenti ufficiali con limiti di sicurezza.

## Funzioni
- Monitoraggio di CPU, RAM, GPU NVIDIA (temperatura, clock, potenza)
- Limite di potenza GPU NVIDIA (tramite `nvidia-smi`, entro i limiti del driver)
- CPU: stato massimo del processore e modalità boost (piano di alimentazione dedicato, quello originale non viene modificato)
- AMD Ryzen (opzionale): limiti STAPM/Fast/Slow e temperatura con [RyzenAdj](https://github.com/FlyGoat/RyzenAdj)
- Profili (Silenzioso, Bilanciato, Prestazioni) salvabili
- **Watchdog termico**: se la GPU supera la soglia, torna ai valori di fabbrica
- Pulsante **Ripristina tutto**; i valori vengono ripristinati anche alla chiusura

## Requisiti
- Windows 10/11, Python 3.9+ (solo per eseguire dal sorgente)
- Permessi di amministratore (il programma li richiede da solo)
- GPU NVIDIA con driver installati (per le funzioni GPU)
- Facoltativo: `ryzenadj.exe` nella stessa cartella del programma

## Uso dal sorgente
```
pip install -r requirements.txt
python powercontrol.py
```

## Creare l'eseguibile (.exe)
- **Automatico su GitHub:** a ogni push, la scheda *Actions* costruisce `PowerControl.exe` (scaricalo da *Artifacts*). Con un tag `v1.0` viene pubblicato anche in *Releases*.
- **In locale:** esegui `build_exe.bat`: troverai `PowerControl.exe` nella cartella `dist`.

## Limiti noti
- La temperatura CPU non è disponibile su Windows senza driver aggiuntivi.
- Le impostazioni RyzenAdj non vengono annullate dal pulsante di ripristino: riavvia il PC.
- Alcuni portatili bloccano le modifiche di potenza dal firmware.

## Avvertenza
Modificare i limiti di potenza può causare instabilità. Usa il programma a tuo rischio:
il software è fornito "così com'è", senza garanzie (vedi LICENSE).
