PowerControl
Real-time hardware monitor, fan control, and GPU/CPU overclocking utility for Windows.

PowerControl is a lightweight desktop application written in Python with a Tkinter graphical interface, designed to monitor vital PC parameters, record logs, and manage power, clock speeds, and fan curves for NVIDIA and AMD graphics cards.

Main Features
Hardware Monitoring & Charts
Overview & Live Charts: Circular gauges and real-time historical charts for CPU, GPU, RAM, and VRAM load and temperatures, with automatic calculation of minimum, maximum, and average values.

Detailed CPU: Per-core usage and temperature, real-time clock speed, power draw, uptime, process count, and a ranking of the heaviest processes by CPU and RAM usage.

Complete GPU: Support for NVIDIA GPUs (via nvidia-smi and Windows counters) and AMD / Intel GPUs (Windows PDH counters + sensors), displaying core temperature, hotspot, VRAM temperature, clock speeds, power draw, fan RPM/percentage, and per-engine utilization (3D, Compute, Copy, Video Encode/Decode).

Disks, Network & Battery: Partition storage usage, disk read/write speeds, network traffic (download/upload), and battery status.

Advanced Sensors: Automatic reading of all sensors exposed by LibreHardwareMonitor / OpenHardwareMonitor (motherboard, NVMe/SSD drives, system fans, voltages) with ACPI fallback.

Overclocking & Fan Control
NVIDIA GPUs (via NVML nvml.dll): Power Limit adjustment (W), core and memory clock offsets (MHz), and automatic, manual, or custom temperature/speed fan curve control.

AMD Radeon Vega/RDNA GPUs (via ADL Overdrive8 atiadlxx.dll): Power limit adjustment (%), core/memory frequency offsets, and writing a 5-point fan curve directly to the card's firmware.

Profiles & Safety Protections:

Quick save and load for 3 custom profiles (settings.json).

Summary confirmation dialog before applying any changes.

Automatic minimum fan speed based on current temperature.

Automatic emergency reset to factory defaults upon reaching critical temperatures (>= 92 °C) and optional automatic reset when closing the program.

CPU Limit: Maximum processor state adjustment via powercfg to lower temperatures and power consumption.

Extra Tools & Optimization
System Optimization: Built-in optimization option to streamline system performance, manage power states, and free up resources for gaming or heavy workloads.

In-Game Overlay: Compact, transparent, always-on-top (topmost) draggable window displaying FPS, CPU, GPU, and RAM metrics.

FPS & Frame Time Monitoring: Optional integration with Intel PresentMon to detect average FPS, 1% lows, and frame time of the active application.

CSV Logging: Real-time telemetry data export to the logs/ folder.

Multilingual: Full interface in English and Italian, switchable with a single click.

Requirements & Installation
Operating System: Windows 10 / Windows 11

Python: 3.8 or higher

Dependencies: psutil

Bash
pip install psutil
Running from Source
Bash
python powercontrol.py
Administrator Privileges: Many features (NVIDIA GPU overclocking, CPU power limit, FPS capture with PresentMon, and system optimizations) require running as administrator. You can launch the script from an elevated terminal or use the "Run as admin" button directly inside the interface.

Additional Sensors & FPS (Optional)
CPU, AMD/Intel GPU temperatures, system fans, and drives: Run LibreHardwareMonitor as administrator and leave it open in the background; PowerControl will detect the sensors automatically.

In-game FPS: Download PresentMon and place the executable (PresentMon*.exe) in the same folder as powercontrol.py.

Compiling to .exe (PyInstaller)
To create a standalone Windows executable while minimizing antivirus false positives:

Bash
python -m pip install pyinstaller psutil
python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --uac-admin --name PowerControl powercontrol.py
(Using --onedir and --noupx instead of --onefile is recommended to avoid heuristic flags from Windows Defender.)

Disclaimer & License
WARNING: Overclocking can cause system instability, crashes, and, in extreme cases, hardware damage. Apply adjustments in small increments, always monitor temperatures, and use these features at your own risk.

Distributed under the MIT License.
