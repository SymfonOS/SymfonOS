# Hardware, Treiber und Firmware

- Firmware für Grafik, WLAN, Bluetooth (`linux-firmware`) und den Ton neuerer Intel-Notebooks (`sof-firmware`) sowie Microcode für AMD- und Intel-Prozessoren (`linux-firmware`, `intel-ucode`) ist vorinstalliert.
- AMD- und Intel-Grafik laufen mit Mesa (OpenGL und Vulkan).
- **NVIDIA**: läuft mit dem freien Treiber `nouveau`. Den Hersteller-Treiber von NVIDIA (und damit CUDA) gibt es für symfonOS noch nicht.
- Drucker: Netzwerk- und USB-Drucker mit IPP Everywhere/AirPrint laufen treiberlos über CUPS. Einrichten unter Systemeinstellungen › Drucker. Scanner werden noch nicht unterstützt.
- Fehlende Firmware im Protokoll („Direct firmware load failed“): `sudo syp upgrade`.
