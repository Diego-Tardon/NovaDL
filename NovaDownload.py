import os
import re
import sys
import json
import shutil
import subprocess
import threading
import glob
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText


APP_NAME = "NovaDownload"

# ---------- Paleta ----------
BG = "#12101c"
PANEL = "#1b1829"
PANEL_2 = "#241f36"
FIELD = "#2b2540"
BORDER = "#3a3254"
TEXT = "#f1edf9"
MUTED = "#9d94b5"
ACCENT = "#9b5de5"
ACCENT_HOVER = "#b57cf5"
ACCENT_DARK = "#7a42c4"
OK = "#5fd6a0"
WARN = "#f2c14e"
ERR = "#ff6b81"
DANGER = "#c9455c"

QUALITIES = {
    "Mejor calidad (MP4)": ["-f", "bv*+ba/b", "--merge-output-format", "mp4"],
    "1080p (MP4)": ["-f", "bv*[height<=1080]+ba/b[height<=1080]",
                    "--merge-output-format", "mp4"],
    "720p (MP4)": ["-f", "bv*[height<=720]+ba/b[height<=720]",
                   "--merge-output-format", "mp4"],
    "480p (MP4)": ["-f", "bv*[height<=480]+ba/b[height<=480]",
                   "--merge-output-format", "mp4"],
    "Solo audio (MP3)": ["-f", "ba/b", "-x", "--audio-format", "mp3"],
}

PROGRESS_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def find_ytdlp():
    found = shutil.which("yt-dlp")
    if found:
        return found

    local = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local, "Microsoft", "WinGet", "Packages",
                     "yt-dlp.yt-dlp_*", "yt-dlp.exe"),
        os.path.join(local, "Programs", "yt-dlp", "yt-dlp.exe"),
    ]
    for pattern in patterns:
        matches = glob.glob(pattern)
        if matches:
            return matches[0]
    return None


class NovaDownload(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("900x780")
        self.minsize(780, 680)
        self.configure(bg=BG)

        self.ytdlp = find_ytdlp()
        self.cookie_path = tk.StringVar()
        self.output_dir = tk.StringVar(
            value=os.path.join(os.path.expanduser("~"), "Videos", "NovaDownload")
        )
        self.url = tk.StringVar()
        self.quality = tk.StringVar(value=list(QUALITIES)[0])
        self.status = tk.StringVar(value="Listo para analizar un enlace")
        self.percent_text = tk.StringVar(value="")
        self.info_title = tk.StringVar(value="—")
        self.info_channel = tk.StringVar(value="—")
        self.info_duration = tk.StringVar(value="—")
        self.info_formats = tk.StringVar(value="—")
        self.busy = False
        self.proc = None
        self.cancelled = False

        self._style()
        self._build()

        self.log("NovaDownload iniciado.", "muted")
        if self.ytdlp:
            self.log(f"yt-dlp encontrado: {self.ytdlp}", "ok")
        else:
            self.log("No se encontró yt-dlp. Instálalo con: winget install yt-dlp.yt-dlp", "err")
            self.set_status("yt-dlp no encontrado", ERR)

    # ------------------------------------------------------------ estilos
    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")

        s.configure("TFrame", background=BG)
        s.configure("Card.TFrame", background=PANEL)
        s.configure("Header.TFrame", background=BG)

        s.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        s.configure("Card.TLabel", background=PANEL, foreground=TEXT, font=("Segoe UI", 10))
        s.configure("Title.TLabel", background=BG, foreground="#e8b7ff",
                    font=("Segoe UI", 26, "bold"))
        s.configure("Sub.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 10))
        s.configure("Section.TLabel", background=PANEL, foreground=ACCENT_HOVER,
                    font=("Segoe UI", 9, "bold"))
        s.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("Key.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("Value.TLabel", background=PANEL, foreground=TEXT,
                    font=("Segoe UI", 10, "bold"))
        s.configure("Percent.TLabel", background=BG, foreground=TEXT,
                    font=("Segoe UI", 10, "bold"))
        s.configure("Footer.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))

        s.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, padding=9)
        s.map("TEntry", bordercolor=[("focus", ACCENT)],
              lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])

        s.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                    arrowcolor=TEXT, bordercolor=BORDER, lightcolor=BORDER,
                    darkcolor=BORDER, padding=8)
        s.map("TCombobox", fieldbackground=[("readonly", FIELD)],
              foreground=[("readonly", TEXT)], bordercolor=[("focus", ACCENT)])
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "white")

        base_btn = dict(font=("Segoe UI", 10, "bold"), padding=(16, 10),
                        borderwidth=0, focusthickness=0, relief="flat")
        s.configure("TButton", background=PANEL_2, foreground=TEXT, **base_btn)
        s.map("TButton", background=[("disabled", PANEL), ("active", BORDER)],
              foreground=[("disabled", "#665f7a")])

        s.configure("Accent.TButton", background=ACCENT, foreground="white", **base_btn)
        s.map("Accent.TButton",
              background=[("disabled", ACCENT_DARK), ("active", ACCENT_HOVER)],
              foreground=[("disabled", "#d9c8f5")])

        s.configure("Danger.TButton", background=DANGER, foreground="white", **base_btn)
        s.map("Danger.TButton",
              background=[("disabled", PANEL), ("active", "#e0566e")],
              foreground=[("disabled", "#665f7a")])

        s.configure("Small.TButton", font=("Segoe UI", 9, "bold"), padding=(12, 9),
                    background=PANEL_2, foreground=TEXT, borderwidth=0)
        s.map("Small.TButton", background=[("active", BORDER)])

        s.configure("Nova.Horizontal.TProgressbar", troughcolor=FIELD, background=ACCENT,
                    bordercolor=FIELD, lightcolor=ACCENT, darkcolor=ACCENT, thickness=10)

    # ------------------------------------------------------------ interfaz
    def _card(self, parent, title, pady=(0, 12)):
        outer = tk.Frame(parent, bg=BORDER)
        outer.pack(fill="x", pady=pady)
        card = ttk.Frame(outer, style="Card.TFrame", padding=(16, 12))
        card.pack(fill="x", padx=1, pady=1)
        ttk.Label(card, text=title, style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        return card

    def _build(self):
        root = ttk.Frame(self, padding=(26, 20))
        root.pack(fill="both", expand=True)

        # Encabezado
        header = ttk.Frame(root, style="Header.TFrame")
        header.pack(fill="x", pady=(0, 16))
        ttk.Label(header, text="⬇  NovaDownload", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header,
                  text="Descarga vídeos pegando un enlace · Impulsado por yt-dlp",
                  style="Sub.TLabel").pack(anchor="w", pady=(2, 0))
        tk.Frame(root, bg=ACCENT, height=2).pack(fill="x", pady=(0, 16))

        # Enlace + calidad
        c1 = self._card(root, "ENLACE DEL VIDEO")
        urlrow = ttk.Frame(c1, style="Card.TFrame")
        urlrow.pack(fill="x")
        self.url_entry = ttk.Entry(urlrow, textvariable=self.url, font=("Segoe UI", 11))
        self.url_entry.pack(side="left", fill="x", expand=True)
        self.url_entry.bind("<Return>", lambda e: self.analyze())
        ttk.Button(urlrow, text="📋  Pegar", style="Small.TButton",
                   command=self.paste_url).pack(side="left", padx=(8, 0))
        ttk.Button(urlrow, text="✕", style="Small.TButton", width=3,
                   command=lambda: self.url.set("")).pack(side="left", padx=(6, 0))

        qrow = ttk.Frame(c1, style="Card.TFrame")
        qrow.pack(fill="x", pady=(12, 0))
        ttk.Label(qrow, text="Calidad / formato", style="Key.TLabel").pack(side="left")
        self.quality_box = ttk.Combobox(qrow, textvariable=self.quality, state="readonly",
                                        values=list(QUALITIES), width=26)
        self.quality_box.pack(side="left", padx=(12, 0))

        # Carpeta y cookies en dos columnas
        grid = ttk.Frame(root)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="c")
        grid.columnconfigure(1, weight=1, uniform="c")

        left = tk.Frame(grid, bg=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
        lcard = ttk.Frame(left, style="Card.TFrame", padding=(16, 12))
        lcard.pack(fill="both", expand=True, padx=1, pady=1)
        ttk.Label(lcard, text="CARPETA DE DESCARGA", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        orow = ttk.Frame(lcard, style="Card.TFrame")
        orow.pack(fill="x")
        ttk.Entry(orow, textvariable=self.output_dir).pack(side="left", fill="x", expand=True)
        ttk.Button(orow, text="📁", style="Small.TButton", width=3,
                   command=self.choose_output).pack(side="left", padx=(6, 0))

        right = tk.Frame(grid, bg=BORDER)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 12))
        rcard = ttk.Frame(right, style="Card.TFrame", padding=(16, 12))
        rcard.pack(fill="both", expand=True, padx=1, pady=1)
        ttk.Label(rcard, text="COOKIES (OPCIONAL)", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        crow = ttk.Frame(rcard, style="Card.TFrame")
        crow.pack(fill="x")
        ttk.Entry(crow, textvariable=self.cookie_path).pack(side="left", fill="x", expand=True)
        ttk.Button(crow, text="📄", style="Small.TButton", width=3,
                   command=self.choose_cookies).pack(side="left", padx=(6, 0))
        ttk.Label(rcard, text="Úsalas solo si el sitio requiere sesión.",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        # Información del video
        c3 = self._card(root, "INFORMACIÓN DEL VIDEO")
        info = ttk.Frame(c3, style="Card.TFrame")
        info.pack(fill="x")
        info.columnconfigure(1, weight=1)
        rows = [("Título", self.info_title), ("Canal", self.info_channel),
                ("Duración", self.info_duration), ("Formatos", self.info_formats)]
        for i, (k, var) in enumerate(rows):
            ttk.Label(info, text=k, style="Key.TLabel", width=9).grid(
                row=i, column=0, sticky="w", pady=2)
            ttk.Label(info, textvariable=var, style="Value.TLabel",
                      wraplength=640, justify="left").grid(row=i, column=1, sticky="w", pady=2)

        # Acciones
        actions = ttk.Frame(root)
        actions.pack(fill="x", pady=(0, 12))
        self.analyze_btn = ttk.Button(actions, text="🔍  Analizar enlace",
                                      command=self.analyze)
        self.analyze_btn.pack(side="left")
        self.download_btn = ttk.Button(actions, text="⬇  Descargar", style="Accent.TButton",
                                       command=self.download)
        self.download_btn.pack(side="left", padx=8)
        self.cancel_btn = ttk.Button(actions, text="⏹  Cancelar", style="Danger.TButton",
                                     command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left")
        self.open_btn = ttk.Button(actions, text="📂  Abrir carpeta", command=self.open_output)
        self.open_btn.pack(side="right")

        # Progreso
        prow = ttk.Frame(root)
        prow.pack(fill="x")
        self.progress = ttk.Progressbar(prow, mode="determinate", maximum=100,
                                        style="Nova.Horizontal.TProgressbar")
        self.progress.pack(side="left", fill="x", expand=True)
        ttk.Label(prow, textvariable=self.percent_text, style="Percent.TLabel",
                  width=7, anchor="e").pack(side="left", padx=(8, 0))

        srow = ttk.Frame(root)
        srow.pack(fill="x", pady=(6, 0))
        self.status_dot = tk.Label(srow, text="●", bg=BG, fg=OK, font=("Segoe UI", 10))
        self.status_dot.pack(side="left")
        self.status_label = ttk.Label(srow, textvariable=self.status, style="Sub.TLabel")
        self.status_label.pack(side="left", padx=(6, 0))

        # Registro
        ttk.Label(root, text="REGISTRO", style="Sub.TLabel",
                  font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(14, 6))
        logwrap = tk.Frame(root, bg=BORDER)
        logwrap.pack(fill="both", expand=True)
        self.logbox = ScrolledText(logwrap, height=8, bg="#0d0b15", fg="#e8e3f0",
                                   insertbackground="white", relief="flat", borderwidth=0,
                                   padx=10, pady=8, font=("Consolas", 9), wrap="word")
        self.logbox.pack(fill="both", expand=True, padx=1, pady=1)
        self.logbox.tag_configure("ok", foreground=OK)
        self.logbox.tag_configure("err", foreground=ERR)
        self.logbox.tag_configure("warn", foreground=WARN)
        self.logbox.tag_configure("muted", foreground=MUTED)
        self.logbox.tag_configure("info", foreground="#cdb8f5")
        self.logbox.configure(state="disabled")

        ttk.Label(root,
                  text="🔒 Tus cookies son privadas: no las compartas ni las envíes a terceros.",
                  style="Footer.TLabel").pack(anchor="w", pady=(10, 0))

    # ------------------------------------------------------------ utilidades UI
    def log(self, text, tag=None):
        self.logbox.configure(state="normal")
        if tag is None:
            low = text.lower()
            if "error" in low:
                tag = "err"
            elif "warning" in low:
                tag = "warn"
            elif text.startswith("[download]"):
                tag = "info"
        self.logbox.insert("end", text + "\n", tag or ())
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def set_status(self, text, color=OK):
        self.status.set(text)
        self.status_dot.configure(fg=color)

    def set_progress(self, value):
        self.progress.configure(mode="determinate")
        self.progress["value"] = value
        self.percent_text.set(f"{value:.0f}%")

    def reset_progress(self):
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress["value"] = 0
        self.percent_text.set("")

    def paste_url(self):
        try:
            self.url.set(self.clipboard_get().strip())
        except tk.TclError:
            messagebox.showinfo(APP_NAME, "No hay texto en el portapapeles.")

    def choose_cookies(self):
        path = filedialog.askopenfilename(
            title="Selecciona tu archivo de cookies",
            filetypes=[("Archivos de cookies", "*.txt"), ("Todos los archivos", "*.*")]
        )
        if path:
            self.cookie_path.set(path)
            self.log("Archivo de cookies seleccionado.", "muted")

    def choose_output(self):
        path = filedialog.askdirectory(title="Selecciona la carpeta de descarga")
        if path:
            self.output_dir.set(path)

    def open_output(self):
        path = self.output_dir.get().strip()
        if not path:
            return
        os.makedirs(path, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    # ------------------------------------------------------------ lógica
    def command_base(self):
        if not self.ytdlp or not os.path.isfile(self.ytdlp):
            raise RuntimeError("No se encontró yt-dlp. Instálalo con: winget install yt-dlp.yt-dlp")
        url = self.url.get().strip()
        if not url.startswith(("http://", "https://")):
            raise RuntimeError("Pega un enlace válido que comience con http:// o https://")
        cmd = [self.ytdlp]
        cookies = self.cookie_path.get().strip()
        if cookies:
            if not os.path.isfile(cookies):
                raise RuntimeError("No se encuentra el archivo de cookies seleccionado.")
            cmd += ["--cookies", cookies]
        return cmd, url

    def start_task(self, label, worker, indeterminate=False):
        if self.busy:
            return
        self.busy = True
        self.cancelled = False
        self.set_status(label, WARN)
        self.reset_progress()
        if indeterminate:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        self.analyze_btn.configure(state="disabled")
        self.download_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        threading.Thread(target=self._run_task, args=(worker,), daemon=True).start()

    def _run_task(self, worker):
        try:
            worker()
        except Exception as exc:
            self.after(0, lambda e=str(exc): self._finish_error(e))

    def _finish(self, status="Terminado", color=OK, keep_progress=False):
        self.busy = False
        self.proc = None
        self.progress.stop()
        self.progress.configure(mode="determinate")
        if not keep_progress:
            self.progress["value"] = 0
            self.percent_text.set("")
        self.analyze_btn.configure(state="normal")
        self.download_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.set_status(status, color)

    def _finish_error(self, error):
        if self.cancelled:
            self.log("Descarga cancelada.", "warn")
            self._finish("Descarga cancelada", WARN)
            return
        self.log("ERROR: " + error, "err")
        self._finish("Ocurrió un error", ERR)
        messagebox.showerror(APP_NAME, error)

    def cancel(self):
        if self.busy:
            self.cancelled = True
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            self.log("Cancelando...", "warn")

    def analyze(self):
        if self.busy:
            return
        try:
            base, url = self.command_base()
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return

        def worker():
            cmd = base + ["--dump-single-json", "--skip-download", "--no-warnings", url]
            self.after(0, lambda: self.log("Analizando enlace...", "muted"))
            result = subprocess.run(cmd, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace",
                                    creationflags=NO_WINDOW)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                raise RuntimeError(detail or "No se pudo analizar el enlace.")
            try:
                data = json.loads(result.stdout)
            except json.JSONDecodeError:
                raise RuntimeError("yt-dlp no devolvió información válida.")
            title = data.get("title") or "Sin título"
            uploader = data.get("uploader") or data.get("channel") or "No disponible"
            duration = data.get("duration")
            if isinstance(duration, (int, float)):
                h, rem = divmod(int(duration), 3600)
                m, s = divmod(rem, 60)
                duration_text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
            else:
                duration_text = "No disponible"
            formats = len(data.get("formats") or [])

            def done():
                self.info_title.set(title)
                self.info_channel.set(uploader)
                self.info_duration.set(duration_text)
                self.info_formats.set(str(formats))
                self.log(f"Análisis correcto: {title}", "ok")
                self._finish("Enlace analizado correctamente", OK)

            self.after(0, done)

        self.start_task("Analizando enlace...", worker, indeterminate=True)

    def download(self):
        if self.busy:
            return
        try:
            base, url = self.command_base()
            output = self.output_dir.get().strip()
            if not output:
                raise RuntimeError("Selecciona una carpeta de descarga.")
            os.makedirs(output, exist_ok=True)
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return

        quality_args = QUALITIES.get(self.quality.get(), QUALITIES[list(QUALITIES)[0]])

        def worker():
            cmd = base + [
                "--no-warnings", "--newline",
                "-P", output,
                "-o", "%(title).100s [%(id)s].%(ext)s",
                "--windows-filenames",
            ] + quality_args + [url]
            self.after(0, lambda: self.log("Iniciando descarga...", "muted"))
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=NO_WINDOW)
            for line in self.proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                m = PROGRESS_RE.search(line)
                if m:
                    pct = float(m.group(1))
                    self.after(0, lambda p=pct: self.set_progress(p))
                    # solo registrar cada ~10 % para no saturar
                    if int(pct) % 10 != 0 and pct < 100:
                        continue
                self.after(0, lambda s=line: self.log(s))
            code = self.proc.wait()
            if self.cancelled:
                raise RuntimeError("cancelado")
            if code != 0:
                raise RuntimeError(
                    "La descarga falló. Revisa el registro. Si el sitio requiere sesión, "
                    "selecciona un cookies.txt válido con el botón correspondiente."
                )

            def done():
                self.set_progress(100)
                self.log("Descarga completada ✔", "ok")
                self._finish("Descarga completada", OK, keep_progress=True)

            self.after(0, done)

        self.start_task("Descargando...", worker)


if __name__ == "__main__":
    app = NovaDownload()
    app.mainloop()