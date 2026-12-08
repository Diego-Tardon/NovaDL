import hashlib
import importlib.util
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
import tkinter as tk
import urllib.request
from tkinter import filedialog, messagebox

import customtkinter as ctk  # type: ignore[reportMissingImports]
import yt_dlp  # type: ignore[reportMissingModuleSource]
from yt_dlp.utils import DownloadCancelled, download_range_func  # type: ignore[reportMissingModuleSource]

# Al importarlos aquí, PyInstaller empaqueta requests/urllib3/certifi dentro del .exe.
# Con requests, yt-dlp reutiliza conexiones (pooling): clave en HLS con miles de fragmentos.
try:
    import requests  # type: ignore  # noqa: F401
    import urllib3  # type: ignore  # noqa: F401
    import certifi  # type: ignore  # noqa: F401
    HAS_REQUESTS = True
except Exception:
    HAS_REQUESTS = False

# ── Icono en la barra de tareas de Windows ────────────────────────────────
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NovaDL.App.1")
    except Exception:
        pass


APP_NAME = "NovaDL"
APP_VERSION = "v1.5"
DEFAULT_FOLDER = Path.home() / "Downloads"
CONFIG_FILE = Path.home() / ".media_downloader.json"
LEGACY_TEMP_NAME = ".MediaDownloader_Temp"
FRAGMENT_THREADS = 16          # hilos de fragmentos en modo rápido (genérico)
HLS_THREADS = 16               # hilos para HLS (Twitch, Vimeo...): muchos fragmentos pequeños
KICK_THREADS = 16              # Kick: más de ~16 suele provocar 429/403 y la descarga va más lenta
FALLBACK_THREADS = 8           # hilos en modo seguro (si el servidor limita)
THROTTLE_HITS_LIMIT = 12       # reintentos por 429/403/timeout dentro de la ventana antes de bajar hilos
THROTTLE_WINDOW = 30.0         # segundos de la ventana para contar reintentos
ARIA2_CONNECTIONS = 16         # conexiones por archivo con aria2c
STALE_TEMP_DAYS = 7
TMP_IN_DEST_NAME = ".NovaDL_tmp"
PROGRESS_INTERVAL = 0.15       # segundos entre actualizaciones de la barra
POLL_MS = 60
MIN_SPEED_BYTES = 100_000      # bajo esta velocidad yt-dlp pide un enlace nuevo (anti-throttling)
SLOW_BPS = 50_000              # vigilante global: velocidad considerada "atascada"
SLOW_GRACE = 15                # segundos de margen al iniciar antes de vigilar
SLOW_WINDOW = 40               # segundos seguidos atascado antes de cambiar de modo
INFO_MAX_AGE = 600             # segundos que se reutiliza el análisis (evita extraer dos veces)
SPEED_ALPHA = 0.3              # suavizado de la velocidad mostrada (0-1, menor = más suave)

# Intentos en cascada: (modo, hilos). Cada uno reanuda lo ya descargado.
ATTEMPTS = (("fast", FRAGMENT_THREADS), ("safe", FALLBACK_THREADS), ("ffmpeg", 1))

# Claves que hay que quitar de un info ya procesado para poder re-seleccionar formatos.
SELECTION_KEYS = ("requested_formats", "requested_downloads", "requested_subtitles")

PP_LABELS = {
    "Merger": "Uniendo vídeo y audio...",
    "FFmpegVideoRemuxer": "Convirtiendo a MP4...",
    "FFmpegExtractAudio": "Extrayendo audio MP3...",
    "MoveFiles": "Moviendo el archivo final a tu carpeta...",
}

QUALITIES = {
    "Mejor disponible": None,
    "2160p (4K)": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}


class C:
    bg = "#0b0a12"
    side = "#100e1a"
    card = "#171422"
    card2 = "#1d192b"
    field = "#100e1a"
    border = "#39304e"
    accent = "#9147ff"
    accent_h = "#7b35e8"
    lilac = "#c9a5ff"
    text = "#eee7ff"
    sub = "#b4a8cc"
    muted = "#766b8c"
    green = "#a6e3b5"
    yellow = "#f9d98a"
    red = "#ff829b"
    btn = "#292238"


# Heredan de DownloadCancelled para que yt-dlp NO las trague aunque ignoreerrors esté activo.
class Cancelled(DownloadCancelled):
    pass


class SlowDownload(DownloadCancelled):
    """La descarga lleva demasiado tiempo atascada: se reintenta en otro modo."""


class Throttled(DownloadCancelled):
    """El servidor limita las conexiones (429/403/timeouts): se reintenta con menos hilos."""


class _YDLLogger:
    """Guarda los errores de yt-dlp y cuenta los reintentos por limitación del servidor."""

    def __init__(self):
        self.errors = []
        self.hit_times = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        low = str(msg).lower()
        if any(k in low for k in ("429", "too many requests", "403", "forbidden", "timed out", "retrying")):
            self.hit_times.append(time.monotonic())

    def error(self, msg):
        self.errors.append(str(msg))

    def recent_throttle(self, window: float = THROTTLE_WINDOW) -> int:
        cutoff = time.monotonic() - window
        return sum(1 for t in self.hit_times[-200:] if t >= cutoff)

    def last(self) -> str:
        return " ".join(self.errors[-2:]).strip()


class Ewma:
    """Media móvil exponencial: velocidad estable en pantalla y en el vigilante."""

    def __init__(self, alpha: float = SPEED_ALPHA):
        self.alpha = alpha
        self.value: float | None = None

    def update(self, x: float) -> float:
        self.value = x if self.value is None else self.alpha * x + (1 - self.alpha) * self.value
        return self.value

    def reset(self):
        self.value = None


@dataclass
class DownloadSettings:
    url: str
    folder: str
    fmt: str
    height: int | None
    start: int | None
    end: int | None
    precise_cut: bool = False
    protocols: tuple = ()
    duration: float | None = None
    info: dict | None = None        # análisis previo reutilizable
    info_time: float = 0.0
    insecure: bool = False          # solo se activa si hay un error SSL real
    cookies: str = "Ninguno"        # navegador del que tomar la sesión (contenido con login)


# ───────────────────────── UTILIDADES ─────────────────────────

def parse_time(value: str):
    value = value.strip()
    if not value:
        return None
    try:
        nums = [int(p) for p in value.split(":")]
    except ValueError:
        raise ValueError(f"Tiempo no válido: {value}")

    if len(nums) == 1:
        h, m, s = 0, 0, nums[0]
    elif len(nums) == 2:
        h, (m, s) = 0, nums
    elif len(nums) == 3:
        h, m, s = nums
    else:
        raise ValueError("Usa HH:MM:SS, MM:SS o segundos.")

    if (h < 0 or m < 0 or s < 0 or (len(nums) > 1 and s >= 60) or (len(nums) > 2 and m >= 60)):
        raise ValueError(f"Tiempo no válido: {value}")

    return h * 3600 + m * 60 + s


def human_size(value):
    if not value:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return "—"


def format_duration(seconds):
    if seconds is None:
        return "desconocida"
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02}:{m:02}:{s:02}"


def build_format(fmt: str, height: int | None) -> str:
    """Selector de formato. 'bv*' incluye vídeos con audio integrado (sitios sin streams separados)."""
    if fmt == "MP3":
        return "bestaudio/best"
    h = f"[height<={height}]" if height else ""
    return (
        f"bv*{h}[ext=mp4]+ba[ext=m4a]/"
        f"bv*{h}+ba/"
        f"b{h}/best"
    )


def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(data: dict):
    try:
        CONFIG_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def friendly_error(exc) -> str:
    raw = str(exc).strip()
    low = raw.lower()
    if "unsupported url" in low:
        return "yt-dlp no reconoce este enlace o la plataforma no está soportada."
    if "no video could be found" in low:
        return ("X no entregó ningún vídeo para este enlace. Si el post es de contenido sensible/+18 "
                "o de una cuenta protegida, hace falta sesión iniciada: elige tu navegador en «Cookies» "
                "(barra lateral), inicia sesión en X en ese navegador y vuelve a analizar. "
                "Si el post de verdad no tiene vídeo, no hay nada que descargar.")
    if "cookie" in low and any(k in low for k in ("copy", "decrypt", "database", "could not find")):
        return ("No se pudieron leer las cookies del navegador elegido. Ciérralo por completo e inténtalo "
                "de nuevo, o prueba con Firefox (el más fiable). Alternativa: coloca un cookies.txt junto a la app.\n\n"
                + raw[:600])
    if "private video" in low or "sign in" in low or "login" in low:
        return "El contenido puede ser privado o requerir iniciar sesión."
    if "video unavailable" in low or "not available" in low:
        return "El contenido no está disponible (eliminado, privado o bloqueado en tu región)."
    if "429" in raw or "too many requests" in low:
        return "La plataforma limitó las solicitudes (HTTP 429). Espera unos minutos e inténtalo de nuevo."
    if "ssl" in low or "certificate" in low:
        return raw[:1200] + "\n\nError de certificado SSL. Revisa la fecha/hora del sistema o tu antivirus/proxy."
    if "ffmpeg" in low:
        return raw + "\n\nComprueba que FFmpeg esté instalado y disponible en PATH."
    return raw[:1800] or "Error desconocido."


def detect_protocols(info) -> tuple:
    """Protocolos de transporte que ofrece el enlace (http, https, m3u8_native...)."""
    if not info:
        return ()
    formats = info.get("requested_formats") or info.get("formats") or []
    return tuple(sorted({str(f.get("protocol")) for f in formats if f.get("protocol")}))


def select_protocols(info, fmt: str, height: int | None) -> tuple:
    """Protocolos del formato que REALMENTE se va a descargar (según formato y calidad elegidos),
    simulando la selección de yt-dlp sin red. Si falla, usa el análisis genérico."""
    if not info:
        return ()
    try:
        probe = {k: v for k, v in info.items() if k not in SELECTION_KEYS}
        opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
                "format": build_format(fmt, height)}
        with yt_dlp.YoutubeDL(opts) as ydl:
            res = ydl.process_ie_result(probe, download=False)
        protos = detect_protocols(res)
        if protos:
            return protos
    except Exception:
        pass
    return detect_protocols(info)


def stream_weights(info_dict, duration=None) -> list:
    """Peso de cada stream (vídeo/audio) para que la barra avance proporcional al tamaño real."""
    fmts = (info_dict or {}).get("requested_formats") or []
    if not fmts:
        return [1.0]
    dur = (info_dict or {}).get("duration") or duration or 0
    weights = []
    for f in fmts:
        w = f.get("filesize") or f.get("filesize_approx") or ((f.get("tbr") or 0) * dur * 125)
        weights.append(float(w or 0))
    return weights if all(weights) else [1.0] * len(fmts)


def open_folder(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(folder))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def resource_path(name: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / name if base else Path(__file__).resolve().parent / name


def _local_tool_dirs() -> list:
    return [
        resource_path("bin"),
        resource_path("."),
        Path(sys.executable).resolve().parent / "bin",
        Path(__file__).resolve().parent / "bin",
    ]


_FFMPEG_DIR_CACHE: dict = {}
_ARIA2_CACHE: dict = {}


def ffmpeg_dir() -> str | None:
    if "v" in _FFMPEG_DIR_CACHE:
        return _FFMPEG_DIR_CACHE["v"]
    names = ("ffmpeg.exe", "ffprobe.exe") if sys.platform == "win32" else ("ffmpeg", "ffprobe")
    found = None
    for base in _local_tool_dirs():
        if all((base / n).exists() for n in names):
            found = str(base)
            break
    _FFMPEG_DIR_CACHE["v"] = found
    return found


def find_aria2c() -> str | None:
    """Busca aria2c junto a la app (carpeta bin) o en el PATH del sistema."""
    if "v" in _ARIA2_CACHE:
        return _ARIA2_CACHE["v"]
    name = "aria2c.exe" if sys.platform == "win32" else "aria2c"
    found = None
    for base in _local_tool_dirs():
        p = base / name
        if p.exists():
            found = str(p)
            break
    if not found:
        found = shutil.which("aria2c")
    _ARIA2_CACHE["v"] = found
    return found


def add_local_runtimes_to_path():
    """Si hay deno/aria2c junto a la app, los añade al PATH (deno lo necesita
    yt-dlp para resolver el 'n challenge' de YouTube y evitar velocidades bajas)."""
    names = ("deno.exe", "aria2c.exe") if sys.platform == "win32" else ("deno", "aria2c")
    for base in _local_tool_dirs():
        try:
            if any((base / n).exists() for n in names):
                os.environ["PATH"] = str(base) + os.pathsep + os.environ.get("PATH", "")
        except OSError:
            pass
    _ARIA2_CACHE.clear()


def impersonation_opts() -> dict:
    try:
        if importlib.util.find_spec("curl_cffi") is None:
            return {}
        ImpersonateTarget = importlib.import_module(
            "yt_dlp.networking.impersonate"
        ).ImpersonateTarget
        return {"impersonate": ImpersonateTarget()}
    except Exception:
        return {}


def network_engine() -> str:
    """Motor de red disponible (se muestra en la barra lateral como diagnóstico)."""
    parts = ["requests" if HAS_REQUESTS else "urllib (sin pooling)"]
    try:
        if importlib.util.find_spec("curl_cffi") is not None:
            parts.append("curl_cffi")
    except Exception:
        pass
    return " + ".join(parts)


COOKIE_BROWSERS = ("Ninguno", "Firefox", "Chrome", "Edge", "Brave", "Opera")


def cookie_opts(browser: str) -> dict:
    """Sesión para contenido que exige login (X +18/sensible, cuentas protegidas, etc.).
    Usa el navegador elegido, o un cookies.txt junto a la app si no hay ninguno."""
    if browser and browser != "Ninguno":
        return {"cookiesfrombrowser": (browser.lower(),)}
    for base in _local_tool_dirs():
        f = base / "cookies.txt"
        if f.exists():
            return {"cookiefile": str(f)}
    return {}


def is_kick(url: str) -> bool:
    return "kick.com" in url.lower()


def apply_site_overrides(opts: dict, url: str, cookies: str = "Ninguno", download: bool = False):
    if "rule34video.com" in url.lower():
        opts["allowed_extractors"] = ["generic"]
    # Kick: la suplantación (curl_cffi) solo hace falta para extraer; los fragmentos del CDN
    # van mucho más rápido sin ella. Si el modo rápido falla, el modo seguro vuelve a extraer con ella.
    if not (download and is_kick(url)):
        opts.update(impersonation_opts())
    opts.update(cookie_opts(cookies))


def is_youtube(url: str) -> bool:
    return any(h in url.lower() for h in ("youtube.com", "youtu.be"))


def _extract(url: str, cookies: str = "Ninguno") -> dict:
    """Una sola extracción de metadatos (la reutiliza luego la descarga)."""
    opts = {
        "quiet": True, "no_warnings": True, "noplaylist": True,
        "skip_download": True, "socket_timeout": 20, "retries": 2, "extractor_retries": 2,
    }
    apply_site_overrides(opts, url, cookies)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("No se pudo obtener información del enlace.")
    return info


def is_x_url(url: str) -> bool:
    return re.search(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/", url, re.I) is not None


def resolve_x_video(url: str) -> str | None:
    """Sin login: pregunta a servicios públicos (fxtwitter / vxtwitter) por el mp4 directo
    del post cuando el extractor de yt-dlp no encuentra vídeo. Devuelve la mejor calidad."""
    m = re.search(r"(?:x|twitter)\.com/([^/?#]+)/status/(\d+)", url, re.I)
    if not m:
        return None
    user, tid = m.groups()
    for host in ("api.fxtwitter.com", "api.vxtwitter.com"):
        try:
            req = urllib.request.Request(
                f"https://{host}/{user}/status/{tid}", headers={"User-Agent": "Mozilla/5.0"}
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            continue
        candidates = []
        tweet = data.get("tweet") or {}
        for t in (tweet, tweet.get("quote") or {}):
            for v in (t.get("media") or {}).get("videos") or []:
                candidates.append((v.get("height") or 0, v.get("url")))
        for item in data.get("media_extended") or []:
            if item.get("type") in ("video", "gif"):
                candidates.append(((item.get("size") or {}).get("height") or 0, item.get("url")))
        candidates = [c for c in candidates if c[1]]
        if candidates:
            return max(candidates, key=lambda c: c[0])[1]
    return None


def extract_quick(url: str, cookies: str = "Ninguno") -> dict:
    """Extrae metadatos. Si X no entrega vídeo, intenta una vía pública sin sesión."""
    try:
        return _extract(url, cookies)
    except Exception as exc:
        if is_x_url(url) and "no video could be found" in str(exc).lower():
            direct = resolve_x_video(url)
            if direct:
                info = _extract(direct, "Ninguno")
                info["_nova_url"] = direct     # URL real a descargar
                return info
        raise


def pick_strategy(s: "DownloadSettings", mode: str = "fast") -> str:
    """Devuelve 'native', 'aria2' o 'ffmpeg' según el protocolo real del enlace.

    - HLS/DASH (fragmentos): descargador nativo con fragmentos en paralelo (también clips cortos:
      FFmpeg baja los fragmentos uno tras otro y es mucho más lento).
    - Archivo directo http(s) (incluye YouTube): aria2c con varias conexiones si está disponible.
    - Recortes: nativo (yt-dlp usa FFmpeg internamente).
    - Sin aria2c, YouTube usa nativo con chunks.
    """
    if mode == "ffmpeg":
        return "ffmpeg"
    if mode == "safe" or s.start is not None:
        return "native"

    protos = set(s.protocols)
    hls = any("m3u8" in p for p in protos)
    dash = any(("dash" in p) or ("ism" in p) for p in protos)
    direct = bool(protos & {"http", "https"})

    if direct and not hls and not dash and find_aria2c():
        return "aria2"
    return "native"


# ───────────────────────── TEMPORALES ─────────────────────────

def temp_root() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "MediaDownloader" / "tmp"


def job_temp_dir(url: str) -> Path:
    return temp_root() / hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def pick_temp_dir(url: str, dest: Path) -> Path:
    default = job_temp_dir(url)
    try:
        temp_root().mkdir(parents=True, exist_ok=True)
        dest.mkdir(parents=True, exist_ok=True)
        if same_volume(dest, temp_root()):
            return default
    except OSError:
        return default
    return dest / TMP_IN_DEST_NAME / default.name


def dir_size(path: Path) -> int:
    total = 0
    try:
        for entry in os.scandir(path):
            try:
                if entry.is_dir(follow_symlinks=False):
                    total += dir_size(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def clean_temp(max_age_days=None) -> int:
    root = temp_root()
    if not root.exists():
        return 0
    limit = None if max_age_days is None else time.time() - max_age_days * 86400
    freed = 0
    for job in root.iterdir():
        try:
            if limit is not None:
                newest = max((f.stat().st_mtime for f in job.rglob("*")), default=job.stat().st_mtime)
                if newest > limit:
                    continue
            if job.is_dir():
                freed += dir_size(job)
            shutil.rmtree(job, ignore_errors=True)
        except OSError:
            pass
    return freed


def estimate_size(info, height, audio_only=False):
    if not info or not info.get("duration"):
        return None
    duration = info["duration"]
    if audio_only:
        return int(duration * 40_000)
    formats = info.get("formats") or []
    video = [f for f in formats if f.get("vcodec") not in (None, "none") and (not height or (f.get("height") or 0) <= height)]
    tbr = max((f.get("tbr") or 0 for f in video), default=0)
    if not tbr:
        return info.get("filesize_approx")
    abr = max((f.get("abr") or 0 for f in formats if f.get("vcodec") in (None, "none")), default=0)
    return int(duration * (tbr + abr) * 125)


def same_volume(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_dev == b.stat().st_dev
    except OSError:
        return False


def check_disk_space(dest: Path, tmp: Path, estimate):
    if not estimate:
        return None
    tmp.mkdir(parents=True, exist_ok=True)
    need_tmp = int(estimate * 2.1)
    need_dest = int(estimate * 1.1)
    try:
        free_tmp = shutil.disk_usage(tmp).free
        free_dest = shutil.disk_usage(dest).free
    except OSError:
        return None

    if same_volume(dest, tmp):
        if free_dest < need_tmp + need_dest:
            return f"La descarga necesitará unos {human_size(need_tmp + need_dest)} y solo hay {human_size(free_dest)} libres en esa unidad."
        return None

    problems = []
    if free_tmp < need_tmp:
        problems.append(f"Temporales: se necesitan ~{human_size(need_tmp)} y hay {human_size(free_tmp)} libres.")
    if free_dest < need_dest:
        problems.append(f"Destino: se necesitan ~{human_size(need_dest)} y hay {human_size(free_dest)} libres.")
    return "\n".join(problems) or None


# ───────────────────────── APLICACIÓN ─────────────────────────

class MediaDownloader(ctk.CTk):

    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        super().__init__()

        self.title(APP_NAME)
        self.geometry("1120x820")
        self.minsize(940, 700)
        self.configure(fg_color=C.bg)

        self._icon_ref = None
        self._set_window_icon()
        self.after(120, self._set_window_icon)
        self.after(400, self._set_window_icon)
        self.after(900, self._set_window_icon)

        cfg = load_config()
        self.download_dir = tk.StringVar(value=cfg.get("folder", str(DEFAULT_FOLDER)))
        self.url_var = tk.StringVar()
        self.format_var = tk.StringVar(value=cfg.get("format", "MP4"))
        self.quality_var = tk.StringVar(value=cfg.get("quality", "Mejor disponible"))
        self.precise_var = tk.BooleanVar(value=cfg.get("precise_cut", False))
        self.start_var = tk.StringVar()
        self.end_var = tk.StringVar()
        self.cookies_var = tk.StringVar(value=cfg.get("cookies", "Ninguno"))
        self.status_var = tk.StringVar(value="Listo para analizar un enlace.")
        self.details_var = tk.StringVar(value="Pega un enlace para comenzar.")

        self.busy = False
        self.cancel_event = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.current_info = None
        self.current_info_url = None
        self.current_info_time = 0.0

        self._build_ui()
        self._format_changed(self.format_var.get())
        self.url_var.trace_add("write", lambda *_: self._url_changed())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(POLL_MS, self._poll_events)

        threading.Thread(target=clean_temp, args=(STALE_TEMP_DAYS,), daemon=True).start()

    # ───────────────────────── INTERFAZ ─────────────────────────

    def _set_window_icon(self):
        for name in ("nova-png.ico", "NovaDL.ico"):
            p = resource_path(name)
            if p.exists():
                try:
                    self.iconbitmap(default=str(p))
                    return
                except tk.TclError:
                    pass

        try:
            for name in ("nova-png.png", "NovaDL.png"):
                p = resource_path(name)
                if p.exists():
                    img = tk.PhotoImage(file=str(p))
                    self._icon_ref = img
                    self.iconphoto(True, img)
                    return
        except Exception:
            pass

    def _label(self, parent, text, **kw):
        kw.setdefault("text_color", C.sub)
        return ctk.CTkLabel(parent, text=text, **kw)

    def _section_label(self, parent, text, row):
        self._label(parent, text, text_color=C.lilac, font=ctk.CTkFont(size=12, weight="bold")).grid(row=row, column=0, sticky="w", padx=20, pady=(15, 0))

    def _card(self, parent, row, color=C.card, radius=15, pady=(8, 18)):
        frame = ctk.CTkFrame(parent, fg_color=color, corner_radius=radius)
        frame.grid(row=row, column=0, sticky="ew", padx=8, pady=pady)
        return frame

    def _menu_card(self, parent, col, title, values, variable, command=None):
        card = ctk.CTkFrame(parent, fg_color=C.card, corner_radius=15)
        pad = (0 if col == 0 else 7, 0 if col == 1 else 7)
        card.grid(row=0, column=col, sticky="ew", padx=pad)
        self._label(card, title).pack(anchor="w", padx=16, pady=(14, 6))

        menu = ctk.CTkOptionMenu(
            card, values=values, variable=variable, height=40, corner_radius=9,
            fg_color=C.btn, button_color=C.accent, button_hover_color=C.accent_h,
            dropdown_fg_color=C.card, dropdown_hover_color=C.card2, dropdown_text_color=C.text,
            text_color=C.text, command=command
        )
        menu.pack(fill="x", padx=16, pady=(0, 15))
        return menu

    def _build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()

        workspace = ctk.CTkFrame(self, fg_color=C.bg, corner_radius=0)
        workspace.grid(row=0, column=1, sticky="nsew")
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(1, weight=1)

        topbar = ctk.CTkFrame(workspace, fg_color="transparent")
        topbar.grid(row=0, column=0, sticky="ew", padx=30, pady=(25, 15))
        topbar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(topbar, text="NovaDL Downloader", text_color=C.text, font=ctk.CTkFont(size=25, weight="bold")).grid(row=0, column=0, sticky="w")
        self._label(topbar, "Tu descarga, a otro nivel.", text_color=C.sub, font=ctk.CTkFont(size=12)).grid(row=1, column=0, sticky="w", pady=(5, 0))

        self.badge = ctk.CTkLabel(topbar, text="●  LISTO", text_color=C.green, fg_color="#1e2b2a", corner_radius=9, font=ctk.CTkFont(size=10, weight="bold"))
        self.badge.grid(row=0, column=1, rowspan=2, sticky="e", padx=(10, 0), ipadx=12, ipady=8)

        body = ctk.CTkScrollableFrame(workspace, fg_color="transparent", scrollbar_button_color=C.border, scrollbar_button_hover_color=C.accent)
        body.grid(row=1, column=0, sticky="nsew", padx=24, pady=(0, 14))
        body.grid_columnconfigure(0, weight=1)

        # 01 - Enlace
        self._section_label(body, "01  ·  ENLACE", 0)
        url_card = self._card(body, 1, radius=16, pady=(8, 16))
        url_card.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(url_card, textvariable=self.url_var, height=48, placeholder_text="Pega aquí el enlace del vídeo o publicación...", border_color=C.border, fg_color=C.field, text_color=C.text, placeholder_text_color=C.muted, corner_radius=10, font=ctk.CTkFont(size=13))
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(16, 10), pady=16)
        self.url_entry.bind("<Return>", lambda e: self.analyze())
        # Al pegar con Ctrl+V / menú contextual se analiza solo: cuando pulses "Descargar" ya está listo.
        self.url_entry.bind("<<Paste>>", lambda e: self.after(80, self._auto_analyze))

        self.paste_btn = ctk.CTkButton(url_card, text="Pegar", width=80, height=48, corner_radius=10, fg_color=C.btn, hover_color=C.border, text_color=C.text, command=self.paste_url)
        self.paste_btn.grid(row=0, column=1, padx=(0, 10), pady=16)

        self.analyze_btn = ctk.CTkButton(url_card, text="Analizar enlace", width=145, height=48, corner_radius=10, fg_color=C.accent, hover_color=C.accent_h, text_color="#ffffff", font=ctk.CTkFont(size=12, weight="bold"), command=self.analyze)
        self.analyze_btn.grid(row=0, column=2, padx=(0, 16), pady=16)

        # Detalles
        info_card = self._card(body, 2, color=C.card2, radius=13, pady=(0, 18))
        info_card.grid_columnconfigure(0, weight=1)
        self._label(info_card, "DETALLES DEL CONTENIDO", text_color=C.lilac, font=ctk.CTkFont(size=10, weight="bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2))

        self.details_label = ctk.CTkLabel(info_card, textvariable=self.details_var, text_color=C.sub, justify="left", anchor="w", wraplength=760, font=ctk.CTkFont(size=12))
        self.details_label.grid(row=1, column=0, sticky="ew", padx=16, pady=(2, 14))
        info_card.bind("<Configure>", lambda e: self.details_label.configure(wraplength=max(200, e.width - 32)))

        # 02 - Formato
        self._section_label(body, "02  ·  FORMATO Y CALIDAD", 3)
        options = ctk.CTkFrame(body, fg_color="transparent")
        options.grid(row=4, column=0, sticky="ew", padx=8, pady=(8, 18))
        options.grid_columnconfigure((0, 1), weight=1, uniform="opt")

        self.format_menu = self._menu_card(options, 0, "Formato de salida", ["MP4", "MP3"], self.format_var, self._format_changed)
        self.quality_menu = self._menu_card(options, 1, "Calidad de vídeo", list(QUALITIES), self.quality_var)

        # 03 - Recorte
        self._section_label(body, "03  ·  RECORTE OPCIONAL", 5)
        clip = self._card(body, 6)
        clip.grid_columnconfigure((0, 1), weight=1)
        self._label(clip, "Inicio").grid(row=0, column=0, sticky="w", padx=16, pady=(14, 5))
        self._label(clip, "Final").grid(row=0, column=1, sticky="w", padx=16, pady=(14, 5))

        entry_kw = dict(height=42, placeholder_text="00:00:00", fg_color=C.field, border_color=C.border, text_color=C.text, placeholder_text_color=C.muted, corner_radius=9)
        self.start_entry = ctk.CTkEntry(clip, textvariable=self.start_var, **entry_kw)
        self.end_entry = ctk.CTkEntry(clip, textvariable=self.end_var, **entry_kw)
        self.start_entry.grid(row=1, column=0, sticky="ew", padx=(16, 7), pady=(0, 8))
        self.end_entry.grid(row=1, column=1, sticky="ew", padx=(7, 16), pady=(0, 8))

        self.precise_check = ctk.CTkCheckBox(clip, text="Corte preciso al fotograma (más lento: recodifica)", variable=self.precise_var, text_color=C.sub, fg_color=C.accent, hover_color=C.accent_h, border_color=C.border, font=ctk.CTkFont(size=11))
        self.precise_check.grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 8))

        self._label(clip, "HH:MM:SS, MM:SS o segundos · Deja ambos campos vacíos para descargar completo.", text_color=C.muted, font=ctk.CTkFont(size=10)).grid(row=3, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 14))

        # 04 - Destino
        self._section_label(body, "04  ·  DESTINO", 7)
        dest = ctk.CTkFrame(body, fg_color="transparent")
        dest.grid(row=8, column=0, sticky="ew", padx=8, pady=(8, 18))
        dest.grid_columnconfigure(0, weight=1)

        ctk.CTkEntry(dest, textvariable=self.download_dir, height=43, fg_color=C.card, border_color=C.border, text_color=C.text, corner_radius=9).grid(row=0, column=0, sticky="ew", padx=(0, 9))
        ctk.CTkButton(dest, text="Examinar", width=112, height=43, corner_radius=9, fg_color=C.btn, hover_color=C.border, text_color=C.text, command=self.choose_folder).grid(row=0, column=1)

        self.download_btn = ctk.CTkButton(body, text="↓   INICIAR DESCARGA", height=52, corner_radius=12, font=ctk.CTkFont(size=14, weight="bold"), fg_color=C.accent, hover_color=C.accent_h, text_color="#ffffff", command=self.start_download)
        self.download_btn.grid(row=9, column=0, sticky="ew", padx=8, pady=(0, 16))

        # Progreso
        progress_card = self._card(body, 10, pady=(0, 18))
        progress_card.grid_columnconfigure(0, weight=1)

        status_row = ctk.CTkFrame(progress_card, fg_color="transparent")
        status_row.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(14, 6))
        status_row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(status_row, textvariable=self.status_var, text_color=C.text, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=0, sticky="w")
        self.percent_label = ctk.CTkLabel(status_row, text="0%", text_color=C.lilac, font=ctk.CTkFont(size=12, weight="bold"))
        self.percent_label.grid(row=0, column=1, sticky="e")

        self.progress = ctk.CTkProgressBar(progress_card, height=11, corner_radius=8, progress_color=C.lilac, fg_color=C.border)
        self.progress.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(3, 8))
        self.progress.set(0)

        self.speed_label = ctk.CTkLabel(progress_card, text="Esperando descarga...", text_color=C.sub, font=ctk.CTkFont(size=10), anchor="w")
        self.speed_label.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 14))

        self.cancel_btn = ctk.CTkButton(progress_card, text="Cancelar", width=96, height=30, corner_radius=8, fg_color=C.btn, hover_color="#5b2a3a", text_color=C.red, state="disabled", command=self.cancel_download)
        self.cancel_btn.grid(row=2, column=1, padx=16, pady=(0, 14))

        self._label(workspace, "NovaDL · Descarga contenido multimedia que tengas derecho a guardar.", text_color=C.muted, font=ctk.CTkFont(size=10)).grid(row=2, column=0, pady=(0, 10))

    # ───────────────────────── BARRA LATERAL ─────────────────────────

    def _build_sidebar(self):
        sidebar = ctk.CTkFrame(self, width=218, corner_radius=0, fg_color=C.side)
        sidebar.grid(row=0, column=0, sticky="nsw")
        sidebar.grid_propagate(False)

        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=20, pady=(30, 35))
        brand_text = ctk.CTkFrame(brand, fg_color="transparent")
        brand_text.pack(side="left")

        ctk.CTkLabel(brand_text, text="NovaDL", text_color=C.text, font=ctk.CTkFont(size=23, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(brand_text, text="MEDIA DOWNLOADER", text_color=C.lilac, font=ctk.CTkFont(size=9, weight="bold")).pack(anchor="w", pady=(2, 0))

        def caption(text, top):
            ctk.CTkLabel(sidebar, text=text, text_color=C.muted, font=ctk.CTkFont(size=10, weight="bold")).pack(anchor="w", padx=22, pady=(top, 10))

        caption("ESPACIO DE TRABAJO", 0)
        ctk.CTkButton(sidebar, text="  ↓   Descargador", anchor="w", height=43, corner_radius=10, fg_color="#302442", hover_color="#3b2d50", text_color=C.lilac, font=ctk.CTkFont(size=13, weight="bold"), command=lambda: self.url_entry.focus_set()).pack(fill="x", padx=13, pady=3)

        caption("HERRAMIENTAS", 28)
        ctk.CTkButton(sidebar, text="  ▣   Carpeta de descargas", anchor="w", height=40, corner_radius=10, fg_color="transparent", hover_color="#242436", text_color=C.sub, font=ctk.CTkFont(size=12), command=self.open_download_folder).pack(fill="x", padx=13, pady=3)
        ctk.CTkButton(sidebar, text="  ✕   Limpiar temporales", anchor="w", height=40, corner_radius=10, fg_color="transparent", hover_color="#242436", text_color=C.sub, font=ctk.CTkFont(size=12), command=self.clear_temp).pack(fill="x", padx=13, pady=3)

        caption("COOKIES (X +18, LOGIN)", 22)
        ctk.CTkOptionMenu(
            sidebar, values=list(COOKIE_BROWSERS), variable=self.cookies_var, height=34, corner_radius=9,
            fg_color=C.btn, button_color=C.accent, button_hover_color=C.accent_h,
            dropdown_fg_color=C.card, dropdown_hover_color=C.card2, dropdown_text_color=C.text,
            text_color=C.text, command=lambda v: self._save_settings(),
        ).pack(fill="x", padx=13, pady=3)

        ctk.CTkFrame(sidebar, height=1, fg_color=C.btn).pack(fill="x", padx=18, pady=(25, 15))
        ctk.CTkLabel(sidebar, text="MOTOR DE DESCARGA", text_color=C.muted, font=ctk.CTkFont(size=9, weight="bold")).pack(anchor="w", padx=22)
        ctk.CTkLabel(sidebar, text="yt-dlp  ·  FFmpeg", text_color=C.sub, font=ctk.CTkFont(size=11)).pack(anchor="w", padx=22, pady=(5, 0))
        boost = f"Turbo · aria2c x{ARIA2_CONNECTIONS}" if find_aria2c() else f"VOD Boost · {FRAGMENT_THREADS} fragmentos"
        ctk.CTkLabel(sidebar, text=boost, text_color=C.green, font=ctk.CTkFont(size=10)).pack(anchor="w", padx=22, pady=(5, 0))
        net_ok = HAS_REQUESTS
        ctk.CTkLabel(sidebar, text=f"Red: {network_engine()}", text_color=C.green if net_ok else C.yellow, font=ctk.CTkFont(size=10)).pack(anchor="w", padx=22, pady=(5, 0))
        ctk.CTkLabel(sidebar, text=f"{APP_VERSION}  ·  yt-dlp {yt_dlp.version.__version__}", text_color=C.muted, font=ctk.CTkFont(size=10)).pack(side="bottom", anchor="w", padx=22, pady=22)

    # ───────────────────────── EVENTOS ─────────────────────────

    def _emit(self, kind, *args):
        self.events.put((kind, *args))

    def _poll_events(self):
        try:
            pending = []
            while True:
                pending.append(self.events.get_nowait())
        except queue.Empty:
            pass

        try:
            # Solo se pinta el último "progress" de cada ráfaga: la UI nunca se atrasa.
            last_progress = None
            for ev in pending:
                if ev[0] == "progress":
                    last_progress = ev
                    continue
                if last_progress is not None:
                    self._dispatch(last_progress)
                    last_progress = None
                self._dispatch(ev)
            if last_progress is not None:
                self._dispatch(last_progress)
        finally:
            self.after(POLL_MS, self._poll_events)

    def _dispatch(self, ev):
        kind, *args = ev
        getattr(self, f"_on_{kind}")(*args)

    def _on_status(self, status, detail=None):
        self.status_var.set(status)
        if detail is not None:
            self.speed_label.configure(text=detail)

    def _on_progress(self, fraction, detail):
        fraction = max(0.0, min(1.0, float(fraction)))
        if self.progress.cget("mode") != "determinate":
            self._set_indeterminate(False)
        self.progress.set(fraction)
        self.percent_label.configure(text=f"{fraction * 100:.1f}%")
        self.speed_label.configure(text=detail)
        self.status_var.set("Descargando...")

    def _on_processing(self, message="Procesando archivo con FFmpeg..."):
        self.status_var.set(message)
        self.speed_label.configure(text="Esto puede tardar en vídeos largos. No cierres el programa.")
        if self.progress.cget("mode") != "indeterminate":
            self._set_indeterminate(True)

    def _on_info(self, info, url, details, max_height):
        self.current_info = info
        self.current_info_url = url
        self.current_info_time = time.monotonic()
        self.details_var.set(details)
        self._restrict_qualities(max_height)
        self._on_status("Enlace analizado correctamente.", "Listo para descargar.")

    def _on_done(self, folder):
        self._set_indeterminate(False)
        self.progress.set(1)
        self.percent_label.configure(text="100%")
        self._on_status("¡Descarga completada!", "Revisa la carpeta de destino.")
        self._set_busy(False)
        self._set_badge("●  LISTO", C.green, "#1e2b2a")
        if messagebox.askyesno(APP_NAME, "La descarga ha finalizado.\n\n¿Abrir la carpeta de destino?"):
            open_folder(Path(folder))

    def _on_cancelled(self):
        self._set_indeterminate(False)
        self.progress.set(0)
        self.percent_label.configure(text="0%")
        self._on_status("Descarga cancelada.", "Los fragmentos parciales se conservan para poder reanudar.")
        self._set_busy(False)
        self._set_badge("●  LISTO", C.green, "#1e2b2a")

    def _on_error(self, title, message):
        self._set_indeterminate(False)
        self._on_status(title, message[:250])
        self._set_busy(False)
        self._set_badge("●  ERROR", C.red, "#2e1f27")
        messagebox.showerror(title, message)

    def _on_idle(self):
        self._set_busy(False)
        self._set_badge("●  LISTO", C.green, "#1e2b2a")

    # ───────────────────────── ESTADO ─────────────────────────

    def _set_badge(self, text, fg, bg):
        self.badge.configure(text=text, text_color=fg, fg_color=bg)

    def _set_indeterminate(self, on):
        if on:
            self.progress.configure(mode="indeterminate")
            self.progress.start()
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate")

    def _set_busy(self, busy, status=None, cancellable=False):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for btn in (self.analyze_btn, self.download_btn, self.paste_btn):
            btn.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy and cancellable else "disabled")
        if busy:
            self._set_badge("●  TRABAJANDO", C.yellow, "#2e2a1f")
        if status:
            self.status_var.set(status)

    def _format_changed(self, value):
        self.quality_menu.configure(state="disabled" if value == "MP3" else "normal")

    def _restrict_qualities(self, max_height):
        if max_height:
            values = [k for k, h in QUALITIES.items() if h is None or h <= max_height]
        else:
            values = list(QUALITIES)
        self.quality_menu.configure(values=values)
        if self.quality_var.get() not in values:
            self.quality_var.set("Mejor disponible")

    def _url_changed(self):
        if self.current_info is not None and not self.busy:
            if self.url_var.get().strip() == self.current_info_url:
                return
            self.current_info = None
            self.current_info_url = None
            self.details_var.set("Pega un enlace para comenzar.")
            self.quality_menu.configure(values=list(QUALITIES))

    # ───────────────────────── ACCIONES ─────────────────────────

    def paste_url(self):
        try:
            self.url_var.set(self.clipboard_get().strip())
        except tk.TclError:
            return
        self._auto_analyze()

    def _auto_analyze(self):
        url = self.url_var.get().strip()
        if self.busy or url == self.current_info_url:
            return
        if url.lower().startswith(("http://", "https://")):
            self.analyze()

    def choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.download_dir.get() or str(DEFAULT_FOLDER))
        if folder:
            self.download_dir.set(folder)

    def open_download_folder(self):
        try:
            open_folder(Path(self.download_dir.get()).expanduser())
        except OSError as exc:
            messagebox.showerror("Carpeta no válida", str(exc))

    def clear_temp(self):
        if self.busy:
            messagebox.showinfo(APP_NAME, "Espera a que termine la tarea actual.")
            return
        root = temp_root()
        size = dir_size(root) if root.exists() else 0
        if not size:
            messagebox.showinfo(APP_NAME, "No hay archivos temporales.")
            return
        if messagebox.askyesno(APP_NAME, f"Se liberarán {human_size(size)}.\n\nLas descargas interrumpidas ya no se podrán reanudar. ¿Continuar?"):
            clean_temp()
            messagebox.showinfo(APP_NAME, "Temporales eliminados.")

    def cancel_download(self):
        if self.busy:
            self.cancel_event.set()
            self.cancel_btn.configure(state="disabled")
            self.status_var.set("Cancelando...")

    def _valid_url(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning(APP_NAME, "Pega primero un enlace.")
            return None
        if not url.lower().startswith(("http://", "https://")):
            messagebox.showwarning(APP_NAME, "El enlace debe empezar por http:// o https://")
            return None
        return url

    def _read_clip(self):
        start = parse_time(self.start_var.get())
        end = parse_time(self.end_var.get())
        if (start is None) != (end is None):
            raise ValueError("Debes indicar tanto el inicio como el final, o dejar ambos vacíos.")
        if start is not None:
            if end <= start:
                raise ValueError("El final debe ser posterior al inicio.")
            duration = (self.current_info or {}).get("duration")
            if duration and start >= duration:
                raise ValueError(f"El inicio supera la duración del contenido ({format_duration(duration)}).")
            if duration and end > duration:
                end = int(duration)
        return start, end

    def _save_settings(self, folder=None):
        save_config({
            "folder": folder or self.download_dir.get(),
            "format": self.format_var.get(),
            "quality": self.quality_var.get(),
            "precise_cut": bool(self.precise_var.get()),
            "cookies": self.cookies_var.get(),
        })

    # ───────────────────────── ANÁLISIS ─────────────────────────

    def analyze(self):
        if self.busy:
            return
        url = self._valid_url()
        if not url:
            return
        self._set_busy(True, "Analizando enlace...")
        threading.Thread(target=self._analyze_worker, args=(url, self.cookies_var.get()), daemon=True).start()

    def _analyze_worker(self, url, cookies="Ninguno"):
        try:
            info = extract_quick(url, cookies)
            title = info.get("title") or "Sin título"
            uploader = info.get("uploader") or info.get("channel") or "Origen no identificado"
            details = f"{title}\n{uploader}  ·  Duración: {format_duration(info.get('duration'))}"
            max_height = max((f.get("height") or 0 for f in info.get("formats") or []), default=0)
            self._emit("info", info, url, details, max_height)
        except Exception as exc:
            self._emit("error", "Error al analizar", friendly_error(exc))
            return
        self._emit("idle")

    # ───────────────────────── DESCARGA ─────────────────────────

    def start_download(self):
        if self.busy:
            return
        url = self._valid_url()
        if not url:
            return
        folder = Path(self.download_dir.get()).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Carpeta no válida", str(exc))
            return

        try:
            start, end = self._read_clip()
        except ValueError as exc:
            messagebox.showwarning("Recorte no válido", str(exc))
            return

        self._save_settings(str(folder))
        height = QUALITIES.get(self.quality_var.get())
        info = self.current_info if self.current_info_url == url else None
        warning = check_disk_space(folder, pick_temp_dir(url, folder).parent, estimate_size(info, height, self.format_var.get() == "MP3"))

        if warning and not messagebox.askyesno("Poco espacio en disco", warning + "\n\n¿Intentar la descarga igualmente?"):
            return

        settings = DownloadSettings(
            url=url, folder=str(folder), fmt=self.format_var.get(),
            height=height, start=start, end=end,
            precise_cut=bool(self.precise_var.get()),
            info=info, info_time=self.current_info_time if info else 0.0,
            cookies=self.cookies_var.get(),
        )

        self.cancel_event.clear()
        self._set_indeterminate(False)
        self.progress.set(0)
        self.percent_label.configure(text="0%")
        self._set_busy(True, "Preparando descarga...", cancellable=True)
        threading.Thread(target=self._download_worker, args=(settings,), daemon=True).start()

    def _build_ydl_opts(self, s: DownloadSettings, temp_dir: Path, hook, pp_hook, threads: int = FRAGMENT_THREADS, mode: str = "fast", logger=None):
        fast = mode == "fast"
        opts = {
            "format": build_format(s.fmt, s.height),
            "paths": {"home": s.folder, "temp": str(temp_dir)},
            "outtmpl": "%(title).120B [%(id)s].%(ext)s",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "windowsfilenames": True,
            "merge_output_format": "mp4",
            "progress_hooks": [hook],
            "postprocessor_hooks": [pp_hook],

            "concurrent_fragment_downloads": threads,
            "buffersize": 1024 * 1024,
            "throttledratelimit": MIN_SPEED_BYTES,
            "continuedl": True,
            "retries": 20,
            "fragment_retries": 30,
            "extractor_retries": 5,
            "file_access_retries": 5,
            "retry_sleep_functions": {
                "http": lambda n: min(2 ** n, 5),
                "fragment": lambda n: min(2 ** n, 5),
            },
            "socket_timeout": 20,
            # Rápido: nunca se omiten fragmentos (evita vídeos con saltos). Solo en modo seguro se tolera.
            "skip_unavailable_fragments": not fast,
            "ignoreerrors": "only_download",
            # HLS: descargador nativo (fragmentos en paralelo) en vez de FFmpeg (uno tras otro).
            "hls_prefer_native": True,
        }
        if s.insecure:
            opts["nocheckcertificate"] = True

        apply_site_overrides(opts, s.url, s.cookies, download=(mode == "fast"))

        # ── ESTRATEGIA UNIVERSAL: se elige según el protocolo real del formato elegido ──
        #  · HLS / DASH (Kick, Twitch, Vimeo, Facebook...): nativo con fragmentos en paralelo.
        #  · Archivo directo http(s) (YouTube incluido): aria2c con varias conexiones (si existe).
        #  · HLS corto (clips): FFmpeg de corrido.
        #  · Último recurso (mode "ffmpeg"): FFmpeg para todo.
        strategy = pick_strategy(s, mode)

        if strategy == "ffmpeg":
            opts["external_downloader"] = {
                k: "ffmpeg" for k in ("m3u8", "m3u8_native", "http", "https")
            }
            opts["external_downloader_args"] = {
                "ffmpeg_i": ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
            }
            opts["concurrent_fragment_downloads"] = 1
        elif strategy == "aria2":
            n = ARIA2_CONNECTIONS
            opts["external_downloader"] = {"http": "aria2c", "https": "aria2c"}
            opts["external_downloader_args"] = {
                "aria2c": [f"-x{n}", f"-s{n}", "-k1M", "--file-allocation=none", "--disk-cache=32M"]
            }
        else:
            hls = any("m3u8" in p for p in s.protocols)
            if fast and hls:
                opts["concurrent_fragment_downloads"] = KICK_THREADS if is_kick(s.url) else HLS_THREADS
            else:
                opts["concurrent_fragment_downloads"] = threads
            if is_youtube(s.url):
                opts["http_chunk_size"] = 10 * 1024 * 1024

        if mode == "safe":
            opts["fragment_retries"] = 10

        local_ffmpeg = ffmpeg_dir()
        if local_ffmpeg:
            opts["ffmpeg_location"] = local_ffmpeg

        if s.start is not None:
            opts["download_ranges"] = download_range_func(None, [(s.start, s.end)])
            opts["force_keyframes_at_cuts"] = s.precise_cut

        # ── POSTPROCESAMIENTO RÁPIDO (sin recodificar) ──
        if s.fmt == "MP3":
            opts["postprocessors"] = [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }]
            opts["postprocessor_args"] = {"ffmpeg": ["-threads", "0"]}
        else:
            opts["postprocessors"] = [{
                "key": "FFmpegVideoRemuxer",
                "preferedformat": "mp4",
            }]
            opts["postprocessor_args"] = {"ffmpeg": ["-threads", "0", "-c", "copy"]}

        if logger is not None:
            opts["logger"] = logger

        return opts

    def _ensure_info(self, s: DownloadSettings) -> dict:
        """Garantiza un análisis fresco (una sola extracción por descarga) y detecta
        los protocolos del formato que realmente se va a bajar."""
        fresh = s.info is not None and (time.monotonic() - s.info_time) < INFO_MAX_AGE
        if not fresh:
            self._emit("status", "Analizando enlace...", "Obteniendo información del contenido...")
            s.info = extract_quick(s.url, s.cookies)
            s.info_time = time.monotonic()
        if s.info.get("_nova_url"):
            s.url = s.info["_nova_url"]
        s.duration = s.info.get("duration")
        s.protocols = select_protocols(s.info, s.fmt, s.height)
        return s.info

    @staticmethod
    def _run_ydl(ydl, s: DownloadSettings, info: dict | None, logger: _YDLLogger):
        """Descarga reutilizando el análisis (sin segunda extracción). Si eso falla por
        cualquier motivo ajeno a cancelación/lentitud, cae a la descarga clásica por URL."""
        if info is not None:
            try:
                probe = {k: v for k, v in info.items() if k not in SELECTION_KEYS}
                if ydl.process_ie_result(probe, download=True) is not None:
                    return
            except DownloadCancelled:
                raise
            except Exception:
                pass
            logger.errors.clear()
        if ydl.download([s.url]):
            raise RuntimeError(logger.last() or "La descarga falló.")

    def _download_worker(self, s: DownloadSettings):
        temp_dir = pick_temp_dir(s.url, Path(s.folder))
        state = {
            "done": 0, "last": 0.0, "mode": "fast", "t0": time.monotonic(),
            "slow_since": None, "speed": Ewma(), "overall": 0.0, "logger": None,
        }

        def progress_hook(data):
            if self.cancel_event.is_set():
                raise Cancelled("Cancelado por el usuario")
            status = data.get("status")
            if status == "downloading":
                # Si el servidor está limitando (muchos 429/403/timeouts seguidos), se baja el número de hilos.
                lg = state.get("logger")
                if state["mode"] == "fast" and lg is not None and lg.recent_throttle() >= THROTTLE_HITS_LIMIT:
                    raise Throttled("Servidor limitando conexiones")

                now = time.monotonic()
                raw = data.get("speed")
                # Se ignoran velocidades nulas o negativas (FFmpeg a veces las reporta).
                speed = state["speed"].update(raw) if (raw and raw > 0) else state["speed"].value

                # Vigilante global: si la descarga queda atascada, cambia de modo y reanuda.
                if state["mode"] == "fast" and now - state["t0"] > SLOW_GRACE and speed is not None:
                    if speed < SLOW_BPS:
                        if state["slow_since"] is None:
                            state["slow_since"] = now
                        elif now - state["slow_since"] > SLOW_WINDOW:
                            raise SlowDownload("Descarga atascada")
                    else:
                        state["slow_since"] = None

                if now - state["last"] < PROGRESS_INTERVAL:
                    return
                state["last"] = now

                info_dict = data.get("info_dict") or {}
                weights = stream_weights(info_dict, s.duration)
                streams = len(weights)
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                downloaded = data.get("downloaded_bytes") or 0

                # El avance por fragmentos es más estable que la estimación por bytes.
                if data.get("fragment_count"):
                    part = (data.get("fragment_index") or 0) / data["fragment_count"]
                elif total:
                    part = downloaded / total
                else:
                    part = 0

                idx = min(state["done"], streams - 1)
                overall = (sum(weights[:idx]) + weights[idx] * min(part, 1.0)) / sum(weights)
                overall = max(overall, state["overall"])   # la barra nunca retrocede
                state["overall"] = overall

                detail = f"Descargado: {human_size(downloaded)}"
                if total:
                    detail += f" / {human_size(total)}"
                if streams > 1:
                    detail += f"  ·  Parte {min(state['done'] + 1, streams)} de {streams}"
                if speed:
                    detail += f"  ·  {human_size(speed)}/s"
                eta = data.get("eta")
                if eta is None or eta < 0:
                    eta = max(0, (total - downloaded) / speed) if (speed and total and downloaded) else None
                detail += f"  ·  Restante: {format_duration(eta)}" if eta is not None else "  ·  Calculando tiempo restante..."
                self._emit("progress", overall, detail)

            elif status == "finished":
                streams = len(stream_weights(data.get("info_dict") or {}, s.duration))
                state["done"] += 1
                if state["done"] >= streams:
                    self._emit("processing")

        def pp_hook(data):
            label = PP_LABELS.get(data.get("postprocessor"))
            if label and data.get("status") == "started":
                self._emit("processing", label)

        try:
            if not ffmpeg_dir() and (not shutil.which("ffmpeg") or not shutil.which("ffprobe")):
                raise RuntimeError("No se encontró FFmpeg. Asegúrate de tener ffmpeg.exe y ffprobe.exe en la misma carpeta que NovaDL.exe.")

            temp_dir.mkdir(parents=True, exist_ok=True)
            info = self._ensure_info(s)

            for idx, (mode, threads) in enumerate(ATTEMPTS):
                state["done"] = 0
                state["mode"] = mode
                state["t0"] = time.monotonic()
                state["slow_since"] = None
                state["speed"].reset()
                logger = _YDLLogger()
                state["logger"] = logger
                last_attempt = idx == len(ATTEMPTS) - 1
                try:
                    opts = self._build_ydl_opts(s, temp_dir, progress_hook, pp_hook, threads, mode, logger)
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        # Solo el primer intento reutiliza el análisis; los siguientes piden enlaces nuevos.
                        self._run_ydl(ydl, s, info if idx == 0 else None, logger)
                    break
                except SlowDownload:
                    if last_attempt:
                        raise RuntimeError("La descarga está demasiado lenta o atascada.")
                    self._emit("status", "Descarga lenta. Cambiando de método...", "Los fragmentos ya descargados se conservan.")
                    continue
                except Throttled:
                    if last_attempt:
                        raise RuntimeError("El servidor limita demasiado las conexiones. Inténtalo más tarde.")
                    self._emit("status", "El servidor limita las conexiones. Reanudando con menos hilos...", "Los fragmentos ya descargados se conservan.")
                    if self.cancel_event.wait(3):
                        raise Cancelled("Cancelado por el usuario")
                    continue
                except Cancelled:
                    raise
                except Exception as exc:
                    if self.cancel_event.is_set():
                        raise Cancelled("Cancelado por el usuario") from exc
                    low = str(exc).lower()
                    throttled = "429" in low or "too many requests" in low
                    ssl_err = "ssl" in low or "certificate" in low
                    if last_attempt:
                        raise
                    next_mode = ATTEMPTS[idx + 1][0]
                    if ssl_err:
                        s.insecure = True
                        self._emit("status", "Problema de certificado. Reintentando...", "Se reanuda lo ya descargado.")
                    elif throttled:
                        self._emit("status", "El servidor limitó las conexiones. Reanudando con menos hilos...", "Los fragmentos ya descargados se conservan.")
                        if self.cancel_event.wait(5):
                            raise Cancelled("Cancelado por el usuario") from exc
                    elif next_mode == "ffmpeg":
                        self._emit("status", "Modo seguro falló. Probando con FFmpeg...", "Último método disponible.")
                    else:
                        self._emit("status", "Descarga fallida. Cambiando a modo seguro...", "Los fragmentos ya descargados se conservan.")
                    continue

            shutil.rmtree(temp_dir, ignore_errors=True)
            if temp_dir.parent.name == TMP_IN_DEST_NAME:
                try:
                    temp_dir.parent.rmdir()
                except OSError:
                    pass
            shutil.rmtree(Path(s.folder) / LEGACY_TEMP_NAME, ignore_errors=True)
            self._emit("done", s.folder)

        except Exception as exc:
            if isinstance(exc, Cancelled) or self.cancel_event.is_set():
                self._emit("cancelled")
            else:
                self._emit("error", "Error de descarga", friendly_error(exc))

    # ───────────────────────── CIERRE ─────────────────────────

    def _on_close(self):
        if self.busy:
            if not messagebox.askyesno(APP_NAME, "Hay una tarea en curso. ¿Cerrar igualmente?"):
                return
            self.cancel_event.set()
        self._save_settings()
        self.destroy()


if __name__ == "__main__":
    add_local_runtimes_to_path()
    MediaDownloader().mainloop()