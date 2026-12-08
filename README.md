# NOVA DOWNLOAD
### Descarga videos y música en un solo lugar.

**NOVA DOWNLOAD** es una aplicación de escritorio para Windows 10 y 11 diseñada para descargar contenido multimedia de forma sencilla, rápida y eficiente.

Solo tienes que pegar el enlace del video, analizarlo y elegir cómo quieres descargarlo. NOVA se encarga del resto.

## Descarga

**[⬇ Descargar NovaDL_v2.exe](https://github.com/Diego-Tardon/NovaDL/releases/latest)**

No necesitas instalar nada: ni Python ni FFmpeg. Todo viene incluido en el `.exe`. Descárgalo y ábrelo.

> **Aviso de Windows:** si aparece "Windows protegió su PC", pulsa **Más información → Ejecutar de todos modos**. Es normal en programas que no tienen firma digital.

## Características principales

- **Descarga de videos MP4:** obtiene la máxima calidad disponible en el contenido original, incluyendo 1080p, 1440p, 4K o superior cuando esté disponible.
- **Descarga de audio MP3:** extrae el audio del contenido y lo convierte a MP3 (192 kbps).
- **Análisis automático:** muestra el título, canal, duración y demás información disponible antes de descargar.
- **Recorte opcional:** descarga solo un fragmento indicando inicio y final.
- **Interfaz moderna:** diseño oscuro, minimalista y fácil de utilizar.
- **Progreso en tiempo real:** porcentaje, velocidad de descarga, tamaño y tiempo restante estimado.
- **Carpeta personalizada:** elige dónde guardar tus videos y canciones.
- **Segundo plano:** las descargas no bloquean la interfaz.

## ¿Cómo funciona?

1. Pega la URL del video.
2. Presiona **Analizar enlace** (también se analiza solo al pegar).
3. Selecciona el formato:
   - **MP4:** máxima calidad de video y audio disponible.
   - **MP3:** extracción de audio.
4. Selecciona dónde guardar el archivo.
5. Presiona **Iniciar descarga** y espera a que finalice.

## Requisitos

- Windows 10/11 de 64 bits.
- Conexión a Internet.

## Para desarrolladores (ejecutar desde el código)

Solo hace falta si quieres modificar el programa. Los usuarios normales usan el `.exe`.

1. Instala Python 3.11 o superior: https://www.python.org/downloads/windows/
2. Coloca `ffmpeg.exe` y `ffprobe.exe` en una carpeta `bin/` junto a `main.py`, o instala FFmpeg:
   ```powershell
   winget install --id Gyan.FFmpeg -e
   ```
3. Ejecuta `install.ps1` y después `run.ps1`.

### Generar el .exe

Con `ffmpeg.exe` y `ffprobe.exe` en `bin/`:

```powershell
pyinstaller --clean NovaDL.spec
```

El resultado queda en `dist/NovaDL_v2.exe`, con FFmpeg incluido.

### Actualizar yt-dlp

```powershell
.\.venv\Scripts\python.exe -m pip install -U yt-dlp
```

## Tecnologías utilizadas

Python, CustomTkinter, yt-dlp, FFmpeg, FFprobe, PyInstaller.

## Licencias de terceros

NOVA DOWNLOAD incluye [FFmpeg](https://ffmpeg.org/) y usa [yt-dlp](https://github.com/yt-dlp/yt-dlp). Cada uno se distribuye bajo su propia licencia; consulta sus sitios para más información y para obtener su código fuente.

## Importante

La disponibilidad de formatos y resoluciones depende del contenido original y de la plataforma. NOVA DOWNLOAD no está diseñado para eludir DRM, restricciones de acceso ni sistemas de protección. Utiliza la aplicación respetando los derechos de autor y las condiciones de cada servicio.

---

**NOVA DOWNLOAD**

*Your media. Your quality. Your choice.*
