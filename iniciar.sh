#!/bin/sh
# macOS / Linux.  Uso: ./iniciar.sh        (só neste computador)
#                      ./iniciar.sh --lan  (também para o celular no mesmo Wi-Fi)
cd "$(dirname "$0")" || exit 1
python3 -c "import yt_dlp, mutagen" 2>/dev/null || python3 -m pip install --upgrade -r requirements.txt
exec python3 app.py "$@"
