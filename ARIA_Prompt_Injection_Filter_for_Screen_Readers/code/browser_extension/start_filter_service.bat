@echo off
rem Starts the ARIA filter on this computer with the saved model B.
rem Leave this window open while you use the browser extension. Ctrl+C stops it.
cd /d "%~dp0.."
".venv\Scripts\python.exe" aria_gui.py --port 8765 --model d2-split80-w1-window-001 --no-browser
