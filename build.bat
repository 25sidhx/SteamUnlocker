# Build SteamUnlocker to standalone .exe

pip install requests pyinstaller

pyinstaller --onefile --windowed --name SteamUnlocker gui.py

# Output: dist/SteamUnlocker.exe
