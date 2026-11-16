@echo off
rem Abre o Baixador so neste computador.
cd /d "%~dp0"
python -c "import yt_dlp, mutagen" 2>nul || python -m pip install --upgrade -r requirements.txt
python app.py
pause
