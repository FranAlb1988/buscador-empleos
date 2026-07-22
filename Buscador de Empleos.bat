@echo off
title Buscador de Empleos Chile
cd /d "%~dp0"
python -m pip install -q -r requirements.txt
start "" cmd /c "timeout /t 2 >nul & start http://127.0.0.1:5178"
python app.py
