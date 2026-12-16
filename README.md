# NovaDL

**NovaDL** es una aplicación de escritorio para Windows diseñada para gestionar descargas multimedia mediante una interfaz moderna, intuitiva y minimalista, con una estética oscura y acentos morados.

Desarrollada en Python, ofrece una experiencia sencilla para analizar enlaces, configurar descargas y gestionar archivos multimedia desde una única aplicación.

## Características

- **Interfaz moderna:** diseño oscuro con temática morada.
- **Análisis de enlaces:** identificación y análisis del contenido disponible.
- **Gestión de descargas:** configuración de formatos y calidad.
- **Cookies de navegador:** posibilidad de importar archivos Netscape `.txt` para contenido que requiere autenticación.
- **Conversión de audio:** compatibilidad con conversión a MP3 mediante FFmpeg.
- **Versión portable:** posibilidad de ejecutar NovaDL sin instalar Python mediante el ejecutable generado.

## Requisitos

- Windows 10 o Windows 11.
- Python 3.10 o superior.
- FFmpeg (recomendado para combinar pistas de vídeo/audio y convertir a MP3).

## Instalación

Clona el repositorio o descarga el código fuente. Abre PowerShell en la carpeta del proyecto y ejecuta:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

## Compilación a ejecutable (.exe)

NovaDL utiliza PyInstaller para generar una versión ejecutable de Windows.

Primero instala PyInstaller:

```powershell
pip install pyinstaller
```

**Versión portable en carpeta:**

```powershell
pyinstaller --noconfirm --clean --windowed --name NovaDL main.py
```

**Versión de un solo archivo:**

```powershell
pyinstaller --noconfirm --clean --windowed --onefile --name NovaDL main.py
```

El resultado se encontrará en:

- Carpeta: `dist\NovaDL\NovaDL.exe`
- Archivo único: `dist\NovaDL.exe`

## Gestión de cookies y privacidad

NovaDL permite importar archivos de cookies en formato Netscape (`.txt`) para acceder a contenido que requiere autenticación.

Los archivos se utilizan localmente y no deben compartirse ni publicarse. Contienen información privada que puede permitir el acceso a sesiones personales.

**Importante:** no subas cookies, credenciales ni archivos de sesión a repositorios públicos.

## Tecnologías

- Python
- PySide6
- yt-dlp
- FFmpeg
- PyInstaller

## Aviso legal

NovaDL es una herramienta destinada a la gestión de descargas de contenido que el usuario tenga autorización para guardar.

El usuario es responsable de respetar los derechos de autor, las condiciones de uso y las políticas de las plataformas correspondientes.

---

**NovaDL — Simple, moderno y enfocado en tus descargas.**
