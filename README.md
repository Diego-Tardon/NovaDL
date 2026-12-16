# NovaDL

Aplicación de escritorio para Windows con interfaz oscura morada, inspirada en la referencia visual.

## Requisitos
- Windows 10/11
- Python 3.10 o superior
- FFmpeg recomendado para combinar vídeo/audio y convertir a MP3

## Instalar
Abre PowerShell en esta carpeta y ejecuta:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

## Crear un EXE portable
Con el entorno virtual activado:

```powershell
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --name NovaDL main.py
```

El ejecutable quedará en `dist\NovaDL\NovaDL.exe` (modo carpeta). Para generar un único archivo:

```powershell
pyinstaller --noconfirm --clean --windowed --onefile --name NovaDL main.py
```

## Cookies
Puedes seleccionar un archivo Netscape cookies `.txt` exportado desde tu navegador. NovaDL lo usa localmente y no lo sube a ningún servidor. No compartas ese archivo: contiene sesiones privadas.

## Nota
Usa NovaDL únicamente para descargar contenido que tengas derecho a guardar y respeta los términos de cada plataforma.
