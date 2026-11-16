@echo off
rem Abre o Baixador tambem para celular e outros aparelhos no mesmo Wi-Fi.
cd /d "%~dp0"
python -c "import yt_dlp, mutagen" 2>nul || python -m pip install --upgrade -r requirements.txt
python app.py --lan
pause
