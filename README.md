# NOVA DOWNLOAD
### Descarga videos y música en un solo lugar.

**NOVA DOWNLOAD** es una aplicación de escritorio para Windows 10 y 11 diseñada para descargar contenido multimedia de forma sencilla, rápida y eficiente.

Solo tienes que pegar el enlace del video, analizarlo y elegir cómo quieres descargarlo. NOVA se encarga del resto.

## Características principales

- **Descarga de videos MP4:** obtiene automáticamente la máxima calidad disponible en el contenido original, incluyendo 1080p, 1440p, 4K o superior cuando esté disponible.
- **Descarga de audio MP3:** extrae el audio del contenido y permite convertirlo a MP3 con una calidad de hasta 320 kbps.
- **Análisis automático:** muestra el título, canal, duración y demás información disponible antes de descargar.
- **Interfaz moderna:** diseño oscuro, minimalista y fácil de utilizar.
- **Progreso en tiempo real:** visualiza el porcentaje, velocidad de descarga, tamaño y tiempo restante estimado.
- **Carpeta personalizada:** selecciona dónde guardar tus videos y canciones.
- **Procesamiento independiente:** las descargas funcionan en segundo plano sin bloquear la interfaz.

## ¿Cómo funciona?

1. Pega la URL del video.
2. Presiona **Analizar** para obtener su información.
3. Selecciona el formato:
   - **MP4:** máxima calidad de video y audio disponible.
   - **MP3:** extracción de audio con calidad de hasta 320 kbps.
4. Selecciona dónde guardar el archivo.
5. Presiona **Descargar** y espera a que finalice.

## Tecnologías utilizadas

- Python 3.11+
- CustomTkinter
- yt-dlp
- FFmpeg
- FFprobe
- Threading
- PyInstaller

## Requisitos

- Windows 10/11 de 64 bits.
- Python 3.11 o superior.
- FFmpeg y FFprobe configurados en PATH.
- Conexión a Internet.

## Instalación

1. Instala Python desde https://www.python.org/downloads/windows/
2. Instala FFmpeg:
   ```powershell
   winget install --id Gyan.FFmpeg -e
   ```
3. Abre la carpeta de NOVA DOWNLOAD.
4. Ejecuta `install.ps1`.
5. Cuando termine la instalación, ejecuta `run.ps1`.

## Actualización

Mantén yt-dlp actualizado:

```powershell
.\.venv\Scripts\python.exe -m pip install -U yt-dlp
```

## Distribución

Puedes generar una versión ejecutable para Windows mediante PyInstaller. FFmpeg debe instalarse por separado o distribuirse junto a la aplicación.

## Importante

La disponibilidad de formatos y resoluciones depende del contenido original y de la plataforma. NOVA DOWNLOAD no está diseñado para eludir DRM, restricciones de acceso ni sistemas de protección. Utiliza la aplicación respetando los derechos de autor y las condiciones de cada servicio.

---

**NOVA DOWNLOAD**

*Your media. Your quality. Your choice.*