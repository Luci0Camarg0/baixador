"""Baixador local: Spotify (via busca no YouTube, como o spotDL) + YouTube (como o y2mate)
+ Instagram (reels, vídeos, fotos e carrossel, como o SaveClip).

Uso:  python app.py         -> só neste computador (http://127.0.0.1:8765)
      python app.py --lan   -> também para celular/outros aparelhos no mesmo Wi-Fi
Requer: pip install -r requirements.txt   e   ffmpeg + Node.js no PATH.
"""
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yt_dlp

LAN = "--lan" in sys.argv
HOST, PORT = ("0.0.0.0" if LAN else "127.0.0.1"), int(os.environ.get("BAIXADOR_PORT", 8765))
BASE = Path(__file__).resolve().parent
OUT = BASE   # as músicas são salvas na mesma pasta do programa
COOKIES = BASE / "cookies.txt"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
WORKERS = 4
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")   # endereços do Tailscale (acesso de fora de casa)

jobs = {}            # id -> dict (ordem de inserção = ordem da fila)
lock = threading.Lock()
pool = ThreadPoolExecutor(max_workers=WORKERS)


# ----------------------------------------------------------------- utilidades
def http_get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read()
        return data if binary else data.decode("utf-8", "replace")


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:150] or "audio"


def base_opts():
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "concurrent_fragment_downloads": 4,
        "retries": 5,
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg não encontrado no PATH")
    if COOKIES.is_file():   # opcional: login do Instagram exportado do seu navegador
        opts["cookiefile"] = str(COOKIES)
    return opts


# -------------------------------------------------------------------- Spotify
SPOTIFY_RE = re.compile(r"(?:open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?|spotify:)(track|album|playlist)[/:]([A-Za-z0-9]+)")


def spotify_entity(kind, sid):
    """Lê os metadados públicos da página de embed do Spotify (sem login/chave)."""
    html = http_get(f"https://open.spotify.com/embed/{kind}/{sid}")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.+?)</script>', html, re.S)
    if not m:
        raise RuntimeError("Não consegui ler os dados do Spotify")
    data = json.loads(m.group(1))
    try:
        return data["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError):
        raise RuntimeError("Link do Spotify não encontrado ou privado")


def best_image(ent):
    imgs = (ent.get("visualIdentity") or {}).get("image") or (ent.get("coverArt") or {}).get("sources") or []
    if not imgs:
        return ""
    return max(imgs, key=lambda i: i.get("maxHeight") or i.get("height") or 0).get("url", "")


def spotify_track_meta(ent):
    artists = ", ".join(a.get("name", "") for a in ent.get("artists") or []) or ent.get("subtitle", "")
    return {
        "source": "spotify",
        "title": ent.get("name") or ent.get("title") or "",
        "artist": artists,
        "duration": (ent.get("duration") or 0) / 1000,
        "thumb": best_image(ent),
        "year": ((ent.get("releaseDate") or {}).get("isoString") or "")[:4],
        "spotify_id": ent.get("id") or (ent.get("uri") or "").split(":")[-1],
    }


def resolve_spotify(kind, sid):
    ent = spotify_entity(kind, sid)
    if kind == "track":
        return [spotify_track_meta(ent)]
    cover = best_image(ent)
    album = (ent.get("name") or ent.get("title") or "") if kind == "album" else ""
    items = []
    for t in ent.get("trackList") or []:
        items.append({
            "source": "spotify",
            "title": t.get("title", ""),
            "artist": t.get("subtitle", "").replace(" ", " "),
            "duration": (t.get("duration") or 0) / 1000,
            "thumb": cover,
            "album": album,
            "spotify_id": (t.get("uri") or "").split(":")[-1],
            "lazy_cover": kind == "playlist",
        })
    if not items:
        raise RuntimeError("Nenhuma faixa encontrada nesse link do Spotify")
    return items


BAD_WORDS = ("live", "ao vivo", "cover", "remix", "karaoke", "instrumental", "sped up", "slowed", "8d", "nightcore")


def find_on_youtube(title, artist, duration):
    """Mesma ideia do spotDL: busca no YouTube Music e escolhe pela duração/título."""
    query = f"{artist} - {title}".strip(" -")
    flat = {**base_opts(), "extract_flat": True, "playlistend": 6}
    entries = []
    for target in (
        "https://music.youtube.com/search?q=" + urllib.parse.quote(query) + "#songs",
        "ytsearch6:" + query,
    ):
        try:
            with yt_dlp.YoutubeDL(flat) as y:
                info = y.extract_info(target, download=False)
            entries = [e for e in (info.get("entries") or []) if e and e.get("id")]
        except Exception:
            entries = []
        if entries:
            break
    if not entries:
        raise RuntimeError("Não achei essa música no YouTube")
    want = title.lower()

    def score(pair):
        i, e = pair
        s = i * 0.5
        d = e.get("duration")
        if duration and d:
            s += abs(d - duration)
        name = (e.get("title") or "").lower()
        s += sum(25 for w in BAD_WORDS if w in name and w not in want)
        return s

    best = min(enumerate(entries), key=score)[1]
    return "https://www.youtube.com/watch?v=" + best["id"]


# -------------------------------------------------------------------- YouTube
def resolve_youtube(url):
    flat = {**base_opts(), "extract_flat": "in_playlist"}
    with yt_dlp.YoutubeDL(flat) as y:
        info = y.extract_info(url, download=False)
    entries = info.get("entries") if info.get("_type") == "playlist" else [info]
    items = []
    for e in entries or []:
        if not e:
            continue
        thumbs = e.get("thumbnails") or []
        link = e.get("webpage_url") or e.get("url")
        if e.get("id") and (not link or not link.startswith("http")):
            link = "https://www.youtube.com/watch?v=" + e["id"]
        items.append({
            "source": "youtube",
            "title": e.get("title") or "Sem título",
            "artist": e.get("uploader") or e.get("channel") or "",
            "duration": e.get("duration") or 0,
            "thumb": e.get("thumbnail") or (thumbs[-1]["url"] if thumbs else ""),
            "url": link,
        })
    if not items:
        raise RuntimeError("Nada encontrado nesse link")
    return items


# ------------------------------------------------------------------ Instagram
INSTAGRAM_RE = re.compile(r"instagram\.com/(?:[\w.]+/)?(p|reels?|tv)/([\w-]+)")
LOGIN_HINT = ("Não consegui abrir esse post. Confira o link; se ele for de conta privada ou story, "
              "o Instagram exige login: salve o cookies.txt da sua conta na pasta do Baixador (veja o README).")


def best_photo(e):
    """Maior foto que o post oferece (o yt-dlp lista as versões em 'thumbnails')."""
    thumbs = [t for t in e.get("thumbnails") or [] if t.get("url")]
    if not thumbs:
        return e.get("thumbnail") or ""
    return max(thumbs, key=lambda t: ((t.get("width") or 0) * (t.get("height") or 0), t.get("preference") or 0))["url"]


def resolve_instagram(kind, code):
    post = f"https://www.instagram.com/{'reel' if kind.startswith('reel') else kind}/{code}/"
    # ignore_no_formats_error: em post de foto o yt-dlp devolve os dados (com as fotos) em vez de dar erro
    try:
        with yt_dlp.YoutubeDL({**base_opts(), "ignore_no_formats_error": True}) as y:
            info = y.extract_info(post, download=False)
    except Exception as e:
        if any(w in str(e).lower() for w in ("login", "rate-limit", "empty media response")):
            raise RuntimeError(LOGIN_HINT)
        raise
    playlist = info.get("_type") == "playlist"
    entries = [e for e in (info.get("entries") if playlist else [info]) or [] if e]
    items = []
    for i, e in enumerate(entries, 1):
        owner = e.get("channel") or e.get("uploader_id") or info.get("channel") or ""
        caption = (e.get("description") or info.get("description") or "").split("\n")[0][:80]
        name = safe_name(f"instagram {owner} {code}" + (f" {i}" if len(entries) > 1 else ""))
        base = {"source": "instagram", "artist": "@" + owner if owner else "Instagram", "name": name}
        if e.get("formats"):
            items.append({**base, "title": caption or "Vídeo", "duration": e.get("duration") or 0,
                          "thumb": e.get("thumbnail") or "", "url": post, "pl_index": i if playlist else None})
        elif best_photo(e):
            photo = best_photo(e)
            items.append({**base, "kind": "image", "duration": 0, "thumb": photo, "url": photo,
                          "title": (f"Foto {i}" if len(entries) > 1 else "Foto") + (f" · {caption}" if caption else "")})
    if not items:
        raise RuntimeError("Não encontrei vídeo nem foto nesse link do Instagram")
    return items


def resolve(text):
    text = text.strip()
    m = INSTAGRAM_RE.search(text)
    if m:
        return resolve_instagram(m.group(1), m.group(2))
    if "spotify.link" in text or "spotify.app.link" in text:
        req = urllib.request.Request(text, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            text = r.geturl()
    m = SPOTIFY_RE.search(text)
    if m:
        return resolve_spotify(m.group(1), m.group(2))
    if re.match(r"https?://", text):
        return resolve_youtube(text)
    return resolve_youtube("ytsearch1:" + text)   # texto livre = busca


# ------------------------------------------------------------------- download
def tag_audio(path, job, cover):
    if path.suffix == ".mp3":
        from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TDRC, TIT2, TPE1
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        tags.setall("TIT2", [TIT2(encoding=3, text=job["title"])])
        tags.setall("TPE1", [TPE1(encoding=3, text=job["artist"])])
        if job.get("album"):
            tags.setall("TALB", [TALB(encoding=3, text=job["album"])])
        if job.get("year"):
            tags.setall("TDRC", [TDRC(encoding=3, text=job["year"])])
        if cover:
            tags.setall("APIC", [APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover)])
        tags.save(path, v2_version=3)
    elif path.suffix == ".m4a":
        from mutagen.mp4 import MP4, MP4Cover
        f = MP4(path)
        f["\xa9nam"], f["\xa9ART"] = [job["title"]], [job["artist"]]
        if job.get("album"):
            f["\xa9alb"] = [job["album"]]
        if job.get("year"):
            f["\xa9day"] = [job["year"]]
        if cover:
            f["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_JPEG)]
        f.save()


# O YouTube às vezes entrega links que respondem 403 para um "cliente" específico.
# Quando isso acontece, tentamos de novo fingindo ser outro cliente e baixando em blocos.
CLIENT_LADDER = (None, ["mweb"], ["web_embedded", "tv_simply"], ["web_safari"], ["tv"])


def is_forbidden(err):
    """Vale tentar outro cliente? Só não vale se o vídeo realmente não existe/é privado."""
    s = str(err).lower()
    return not any(w in s for w in ("unavailable", "private video", "removed", "copyright", "members-only",
                                    "login", "rate-limit", "instagram"))


def download_with_fallback(url, opts, set_):
    last = None
    for n, clients in enumerate(CLIENT_LADDER):
        o = dict(opts)
        if n:
            set_(status=f"tentativa {n + 1}", progress=0)
            o["http_chunk_size"] = 10 * 1024 * 1024
            o["concurrent_fragment_downloads"] = 1
            o["continuedl"] = False   # não reaproveita o pedaço baixado pela tentativa que falhou
            o["extractor_args"] = {"youtube": {"player_client": clients}}
        try:
            with yt_dlp.YoutubeDL(o) as y:
                if n:
                    y.cache.remove()
                y.download([url])
            return
        except Exception as e:
            last = e
            if not is_forbidden(e):
                raise
    raise last


def run_job(jid):
    job = jobs[jid]

    def set_(**kw):
        with lock:
            job.update(kw)

    try:
        fmt, quality = job["format"], job["quality"]
        spotify = job["source"] == "spotify"
        url = job.get("url")
        if job.get("kind") == "image":
            set_(status="baixando")
            path = OUT / (job["name"] + ".jpg")
            path.write_bytes(http_get(url, binary=True))
            return set_(status="pronto", progress=100, file=path.name)
        if job.get("name"):
            name = job["name"]
        elif spotify:
            set_(status="buscando")
            if job.get("lazy_cover") and job.get("spotify_id"):
                try:   # faixa de playlist: pega capa/ano da própria faixa
                    meta = spotify_track_meta(spotify_entity("track", job["spotify_id"]))
                    set_(thumb=meta["thumb"] or job["thumb"], year=meta["year"])
                except Exception:
                    pass
            url = find_on_youtube(job["title"], job["artist"], job["duration"])
            name = safe_name(f'{job["artist"]} - {job["title"]}')
        else:
            name = safe_name(job["title"])

        def hook(d):
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if total:
                    set_(status="baixando", progress=round(d.get("downloaded_bytes", 0) / total * 100))
            elif d["status"] == "finished":
                set_(status="convertendo", progress=100)

        opts = {**base_opts(), "outtmpl": str(OUT / (name + ".%(ext)s")), "progress_hooks": [hook],
                "noplaylist": True, "overwrites": True}
        if job.get("pl_index"):   # um vídeo específico de um carrossel do Instagram
            opts.update(noplaylist=False, playlist_items=str(job["pl_index"]))
        if fmt == "mp4":
            h = int(quality)
            opts["format"] = (f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/"
                              f"bv*[height<={h}]+ba/b[height<={h}]/b")
            if job["source"] == "instagram":
                # sem login o Instagram só dá até 720p; os formatos "1/2/3" são H.264 com áudio,
                # que abrem em qualquer celular (os DASH são VP9, que iPhone/WhatsApp não aceitam bem)
                opts["format"] = "1/2/3/bv*[vcodec^=avc1]+ba/b[acodec!=none]/bv*+ba/b"
            opts["merge_output_format"] = "mp4"
            opts["postprocessors"] = [{"key": "FFmpegMetadata"}]
        else:
            opts["format"] = "bestaudio/best"
            pps = [{"key": "FFmpegExtractAudio", "preferredcodec": fmt, "preferredquality": str(quality)}]
            if not spotify:
                opts["writethumbnail"] = True
                pps += [{"key": "FFmpegMetadata"}, {"key": "EmbedThumbnail"}]
            opts["postprocessors"] = pps
        set_(status="baixando")
        download_with_fallback(url, opts, set_)
        path = OUT / f"{name}.{fmt}"
        if spotify and fmt != "mp4":
            cover = None
            if job.get("thumb"):
                try:
                    cover = http_get(job["thumb"], binary=True)
                except Exception:
                    pass
            tag_audio(path, job, cover)
        set_(status="pronto", progress=100, file=path.name)
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
        if job["source"] == "instagram" and "login" in msg.lower():
            msg = LOGIN_HINT
        set_(status="erro", error=msg[:300])


def add(text, fmt, quality):
    if fmt not in ("mp3", "m4a", "mp4"):
        raise RuntimeError("Formato inválido")
    quality = int(quality)
    created = []
    for it in resolve(text):
        jid = uuid.uuid4().hex[:10]
        job = {**it, "id": jid, "format": "jpg" if it.get("kind") == "image" else fmt,
               "quality": quality, "status": "na fila", "progress": 0}
        with lock:
            jobs[jid] = job
        pool.submit(run_job, jid)
        created.append(jid)
    return created


# ----------------------------------------------------------------------- HTTP
PUBLIC = ("id", "title", "artist", "thumb", "duration", "status", "progress", "format", "error", "file", "source")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def is_local_client(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def local_only(self):
        """Só aceita acesso por IP da rede local (ou localhost) e vindo da própria página.
        Isso impede que um site qualquer aberto no navegador comande o Baixador."""
        host_header = self.headers.get("Host") or ""
        name = host_header.rsplit(":", 1)[0].strip("[]")
        ok = name == "localhost"
        if not ok:
            try:
                ip = ipaddress.ip_address(name)
                ok = ip.is_loopback or (LAN and (ip.is_private or ip in TAILSCALE))
            except ValueError:
                ok = False
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + host_header:
            ok = False
        if not ok:
            self.send_json({"error": "forbidden"}, 403)
        return ok

    def send_file(self, jid):
        with lock:
            job = jobs.get(jid)
            name = job.get("file") if job and job["status"] == "pronto" else None
        path = OUT / name if name else None
        if not path or not path.is_file():
            return self.send_json({"error": "arquivo não encontrado"}, 404)
        mime = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "video/mp4", ".jpg": "image/jpeg"}.get(path.suffix, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(path.name))
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def do_GET(self):
        if not self.local_only():
            return
        if self.path == "/":
            body = (BASE / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/jobs":
            with lock:
                data = [{k: j.get(k) for k in PUBLIC} for j in jobs.values()]
            self.send_json({"jobs": data, "folder": str(OUT), "local": self.is_local_client()})
        elif self.path.startswith("/file/"):
            self.send_file(self.path[6:])
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        if not self.local_only():
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send_json({"error": "json inválido"}, 400)
        try:
            if self.path == "/api/add":
                ids = add(str(body.get("url", "")), body.get("format", "mp3"), body.get("quality", 192))
                self.send_json({"added": len(ids)})
            elif self.path == "/api/clear":
                with lock:
                    for k in [k for k, j in jobs.items() if j["status"] in ("pronto", "erro")]:
                        del jobs[k]
                self.send_json({"ok": True})
            elif self.path == "/api/open":
                if not self.is_local_client():   # abrir a pasta só faz sentido no próprio computador
                    return self.send_json({"error": "Disponível só no computador onde o Baixador roda"}, 403)
                if sys.platform == "win32":
                    os.startfile(OUT)
                else:
                    subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(OUT)])
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:
            msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
            self.send_json({"error": msg[:300]}, 400)


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # não envia nada; só descobre a interface de saída
        return s.getsockname()[0]
    except OSError:
        return "IP-deste-computador"
    finally:
        s.close()


if __name__ == "__main__":
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Baixador rodando — pasta das músicas: {OUT}")
    print(f"  Neste computador:  http://127.0.0.1:{PORT}")
    if LAN:
        print(f"  Celular / outros aparelhos no mesmo Wi-Fi:  http://{lan_ip()}:{PORT}")
        print("  (se o Windows perguntar sobre o firewall, permita em redes privadas)")
        print(f"  Fora de casa: instale o Tailscale e use http://<IP 100.x deste PC>:{PORT} — veja o README")
    print("Ctrl+C para sair")
    if not os.environ.get("BAIXADOR_NO_BROWSER"):
        threading.Timer(0.6, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
