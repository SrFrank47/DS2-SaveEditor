"""
Empaquetador portable de DS2-SaveEditor (Windows x64) usando Python Embeddable oficial (PSF).
Genera:
  - dist/DS2-SaveEditor-vX.Y.Z-win64-portable.zip
  - dist/SHA256SUMS.txt
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import hashlib
import shutil
import urllib.request
import zipfile
from pathlib import Path

APP_VERSION = "1.0.0"
PYTHON_VER = "3.13.2"
EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_VER}/python-{PYTHON_VER}-embed-amd64.zip"

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
STAGE = DIST / "DS2-SaveEditor"
ZIP_NAME = f"DS2-SaveEditor-v{APP_VERSION}-win64-portable.zip"
ZIP_OUT = DIST / ZIP_NAME
SHA_OUT = DIST / "SHA256SUMS.txt"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def patch_embeddable_pth(py_dir: Path) -> None:
    """Agrega '..' al archivo python*._pth para que python\\python.exe encuentre 'core'."""
    pth_files = list(py_dir.glob("python*._pth"))
    if not pth_files:
        return
    pth = pth_files[0]
    lines = pth.read_text(encoding="utf-8").splitlines()
    if ".." not in lines:
        lines.insert(0, "..")
    pth.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    DIST.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True)

    py_dir = STAGE / "python"
    py_dir.mkdir()
    embed_zip = DIST / f"python-{PYTHON_VER}-embed-amd64.zip"

    if not embed_zip.exists():
        print(f"Descargando Python {PYTHON_VER} Embeddable oficial...")
        urllib.request.urlretrieve(EMBED_URL, embed_zip)

    with zipfile.ZipFile(embed_zip, "r") as zf:
        zf.extractall(py_dir)

    patch_embeddable_pth(py_dir)

    # Copiar fuentes auditables (.py / web / docs)
    for fname in ("app.py", "LICENSE", "README.md"):
        src = ROOT / fname
        if src.exists():
            shutil.copy2(src, STAGE / fname)

    shutil.copytree(
        ROOT / "core",
        STAGE / "core",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        ROOT / "web",
        STAGE / "web",
        ignore=shutil.ignore_patterns("ds2-logo.png"),
    )

    # Lanzador .bat limpio
    bat = (
        "@echo off\r\n"
        "title DS2-SaveEditor\r\n"
        'cd /d "%~dp0"\r\n'
        "python\\python.exe app.py\r\n"
        "if errorlevel 1 pause\r\n"
    )
    (STAGE / "DS2_SaveEditor.bat").write_text(bat, encoding="ascii")

    # Empaquetar ZIP final
    if ZIP_OUT.exists():
        ZIP_OUT.unlink()
    with zipfile.ZipFile(ZIP_OUT, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(STAGE.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(DIST))

    digest = sha256_file(ZIP_OUT)
    SHA_OUT.write_text(f"{digest}  {ZIP_NAME}\n", encoding="utf-8")

    print(
        f"Paquete portable listo: {ZIP_OUT} ({ZIP_OUT.stat().st_size / 1024 / 1024:.2f} MB)"
    )
    print(f"SHA-256 ({ZIP_NAME}): {digest}")
    print(f"Archivo de verificación: {SHA_OUT}")


if __name__ == "__main__":
    main()
