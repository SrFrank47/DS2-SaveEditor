"""
DS2-SaveEditor - Servidor web local con integración GarlicSaveMgr y progreso en vivo.
Uso: python app.py [--no-watchdog]
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import json
import mimetypes
import sys
import threading
import webbrowser
from contextlib import nullcontext
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from core.container import DS2Container
from core.facilities import apply_facilities_patch, read_facilities
from core.garlic_client import GarlicClient
from core.player import apply_player_patch, read_player_data
from core.savestate import DS2SaveState
from core.watchdog import BrowserWatchdog

HOST = "127.0.0.1"
PORT = 8747
ROOT_DIR = Path(__file__).resolve().parent
WEB_DIR = ROOT_DIR / "web"
BACKUPS_DIR = ROOT_DIR / "backups"

_LOCK = threading.Lock()
_PROGRESS_LOCK = threading.Lock()

_CURRENT_CONTAINER: Optional[DS2Container] = None
_CURRENT_STATE: Optional[DS2SaveState] = None
_CURRENT_RAW: Optional[bytes] = None
_CURRENT_GARLIC: Optional[dict] = None
_WATCHDOG: Optional[BrowserWatchdog] = None

_PROGRESS: dict = {
    "active": False,
    "percent": 0,
    "step": "",
    "log": [],
}


def _busy_ctx():
    return _WATCHDOG.busy() if _WATCHDOG is not None else nullcontext()


def _reset_progress(step: str = "Iniciando operación...", percent: int = 5) -> None:
    with _PROGRESS_LOCK:
        _PROGRESS["active"] = True
        _PROGRESS["percent"] = percent
        _PROGRESS["step"] = step
        _PROGRESS["log"] = [step]


def _update_progress(percent: int, step: str, active: bool = True) -> None:
    with _PROGRESS_LOCK:
        _PROGRESS["active"] = active
        _PROGRESS["percent"] = max(0, min(100, int(percent)))
        _PROGRESS["step"] = step
        if not _PROGRESS["log"] or _PROGRESS["log"][-1] != step:
            _PROGRESS["log"].append(step)


def _finish_progress(step: str = "Operación completada.") -> None:
    _update_progress(100, step, active=False)


def _build_session_payload() -> dict:
    assert _CURRENT_CONTAINER is not None and _CURRENT_STATE is not None
    c = _CURRENT_CONTAINER
    s = _CURRENT_STATE
    facs = read_facilities(s.payload)
    sections_summary = [
        {
            "id": f"0x{sec.section_id:08X}",
            "offset": f"0x{sec.abs_offset:X}",
            "size": sec.size,
            "version": sec.version,
        }
        for sec in sorted(s.sections.values(), key=lambda x: x.abs_offset)
    ]
    return {
        "filename": c.source_name or "checkpoint.dat",
        "save_kind": c.metadata.save_kind,
        "save_type_raw": s.save_type,
        "title": c.metadata.title,
        "subtitle": c.metadata.subtitle,
        "description": c.metadata.description,
        "build": s.build_string,
        "md5_valid": s.verify_md5(),
        "md5": s.stored_md5().hex(),
        "chunks": c.num_chunks,
        "facilities": [f.to_dict() for f in facs],
        "player": read_player_data(s),
        "sections_count": len(sections_summary),
        "sections": sections_summary,
        "garlic": _CURRENT_GARLIC,
    }


def _apply_patch_and_build(
    patch: dict, p_start: int = 20, p_end: int = 90
) -> tuple[bytes, str, list[int]]:
    if _CURRENT_CONTAINER is None or _CURRENT_STATE is None:
        raise RuntimeError("No hay ningún guardado cargado.")
    _update_progress(p_start, "Aplicando cambios en instalaciones y datos de Sam...")
    work_payload = _CURRENT_CONTAINER.get_payload()
    work_state = DS2SaveState(work_payload)

    if "facilities" in patch:
        apply_facilities_patch(work_state.payload, patch["facilities"])
    if "player" in patch:
        apply_player_patch(work_state, patch["player"])

    mid = (p_start + p_end) // 2
    _update_progress(mid, "Recalculando hash de integridad MD5 (XOR 0x06)...")
    new_md5 = work_state.update_md5().hex()

    _update_progress(p_end, "Recomprimiendo bloques LZ4 modificados...")
    out_bytes, repacked = _CURRENT_CONTAINER.build_bytes(work_state.payload)
    return out_bytes, new_md5, repacked


def _save_local_backup(save_name: str, raw_bytes: bytes) -> str:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = "".join(
        ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in save_name
    )
    target = BACKUPS_DIR / f"{safe_name}_{stamp}_checkpoint.dat"
    target.write_bytes(raw_bytes)
    return str(target.relative_to(ROOT_DIR))


class DS2Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        msg = fmt % args
        if not any(p in msg for p in ("/api/progress", "/api/heartbeat")):
            print(f"[DS2] {msg}", flush=True)

    def _send_json(self, obj: dict, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (WEB_DIR / clean).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Archivo no encontrado")
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        ctype = mime or "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript")):
            ctype += "; charset=utf-8"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/api/progress":
            with _PROGRESS_LOCK:
                snap = {
                    "active": _PROGRESS["active"],
                    "percent": _PROGRESS["percent"],
                    "step": _PROGRESS["step"],
                    "log": list(_PROGRESS["log"]),
                }
            self._send_json(snap)
            return

        if path == "/api/status":
            with _LOCK:
                if _CURRENT_CONTAINER is None or _CURRENT_STATE is None:
                    self._send_json({"loaded": False})
                else:
                    res = _build_session_payload()
                    res["loaded"] = True
                    self._send_json(res)
            return
        self._send_static(path)

    def do_POST(self) -> None:
        global _CURRENT_CONTAINER, _CURRENT_STATE, _CURRENT_RAW, _CURRENT_GARLIC
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b""

        if path in ("/api/heartbeat", "/api/bye"):
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
            except Exception:
                payload = {}
            tab_id = str(payload.get("tab_id", ""))
            if _WATCHDOG is not None:
                if path == "/api/heartbeat":
                    _WATCHDOG.heartbeat(
                        tab_id, visible=bool(payload.get("visible", True))
                    )
                else:
                    _WATCHDOG.bye(tab_id)
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/load":
            fname = unquote(self.headers.get("X-Filename", "checkpoint.dat"))
            try:
                _reset_progress(f"Leyendo {fname}...", 15)
                _update_progress(
                    45, "Detectando clave XOR y descomprimiendo bloques LZ4..."
                )
                container = DS2Container.from_bytes(body, source_name=fname)
                _update_progress(
                    80, "Verificando integridad MD5 y leyendo secciones Decima..."
                )
                state = DS2SaveState(container.get_payload())
                with _LOCK:
                    _CURRENT_CONTAINER = container
                    _CURRENT_STATE = state
                    _CURRENT_RAW = body
                    _CURRENT_GARLIC = None
                    res = _build_session_payload()
                    res["loaded"] = True
                _finish_progress("Guardado local cargado correctamente.")
                self._send_json(res)
            except Exception as exc:
                _update_progress(100, f"Error: {exc}", active=False)
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/export":
            with _busy_ctx():
                try:
                    _reset_progress("Preparando exportación de checkpoint.dat...", 10)
                    patch = json.loads(body.decode("utf-8")) if body else {}
                    with _LOCK:
                        out_bytes, new_md5, repacked = _apply_patch_and_build(
                            patch, p_start=25, p_end=88
                        )
                    _finish_progress(
                        "Archivo checkpoint.dat generado y listo para descargar."
                    )
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header(
                        "Content-Disposition", 'attachment; filename="checkpoint.dat"'
                    )
                    self.send_header("Content-Length", str(len(out_bytes)))
                    self.send_header("X-DS2-MD5", new_md5)
                    self.send_header("X-DS2-Repacked", ",".join(map(str, repacked)))
                    self.end_headers()
                    self.wfile.write(out_bytes)
                except Exception as exc:
                    _update_progress(100, f"Error: {exc}", active=False)
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/garlic/saves":
            try:
                _reset_progress("Conectando con GarlicSaveMgr en la PS5...", 30)
                req = json.loads(body.decode("utf-8")) if body else {}
                print(f"[PS5] Conectando a: {req.get('url', '')!r}", flush=True)
                client = GarlicClient(req.get("url", ""))
                _update_progress(
                    70, "Consultando lista de guardados de Death Stranding 2..."
                )
                slots = client.list_ds2_saves()
                _finish_progress(f"PS5 conectada: {len(slots)} guardados detectados.")
                self._send_json(
                    {"url": client.base_url, "saves": [s.to_dict() for s in slots]}
                )
            except Exception as exc:
                _update_progress(100, f"Error: {exc}", active=False)
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/garlic/load":
            with _busy_ctx():
                try:
                    req = json.loads(body.decode("utf-8")) if body else {}
                    client = GarlicClient(req.get("url", ""))
                    idx = int(req["idx"])
                    save_name = str(req.get("save_name", f"slot_{idx}"))
                    _reset_progress(
                        f"Iniciando descarga de {save_name} desde PS5...", 5
                    )

                    raw = client.download_checkpoint(idx, on_progress=_update_progress)

                    _update_progress(
                        82, "Descifrando XOR y descomprimiendo bloques LZ4..."
                    )
                    container = DS2Container.from_bytes(
                        raw, source_name=f"{save_name}/checkpoint.dat"
                    )
                    _update_progress(
                        92, "Verificando integridad MD5 y secciones Decima..."
                    )
                    state = DS2SaveState(container.get_payload())
                    with _LOCK:
                        _CURRENT_CONTAINER = container
                        _CURRENT_STATE = state
                        _CURRENT_RAW = raw
                        _CURRENT_GARLIC = {
                            "url": client.base_url,
                            "idx": idx,
                            "save_name": save_name,
                        }
                        res = _build_session_payload()
                        res["loaded"] = True
                    _finish_progress(f"{save_name} cargado y desmontado correctamente.")
                    self._send_json(res)
                except Exception as exc:
                    _update_progress(100, f"Error: {exc}", active=False)
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/garlic/save":
            with _busy_ctx():
                try:
                    patch = json.loads(body.decode("utf-8")) if body else {}
                    _reset_progress("Iniciando envío seguro hacia la PS5...", 5)

                    with _LOCK:
                        if not _CURRENT_GARLIC or _CURRENT_RAW is None:
                            raise RuntimeError(
                                "No hay ningún slot de GarlicSaveMgr cargado."
                            )
                        garlic_info = dict(_CURRENT_GARLIC)
                        _update_progress(
                            12,
                            f"Creando copia de seguridad local de {garlic_info['save_name']}...",
                        )
                        backup_rel = _save_local_backup(
                            garlic_info["save_name"], _CURRENT_RAW
                        )
                        out_bytes, new_md5, repacked = _apply_patch_and_build(
                            patch, p_start=24, p_end=64
                        )

                    client = GarlicClient(garlic_info["url"])
                    _, msg = client.upload_checkpoint(
                        garlic_info["idx"], out_bytes, on_progress=_update_progress
                    )

                    new_container = DS2Container.from_bytes(
                        out_bytes,
                        source_name=f"{garlic_info['save_name']}/checkpoint.dat",
                    )
                    new_state = DS2SaveState(new_container.get_payload())
                    with _LOCK:
                        _CURRENT_CONTAINER = new_container
                        _CURRENT_STATE = new_state
                        _CURRENT_RAW = out_bytes

                    _finish_progress(
                        f"{garlic_info['save_name']} actualizado y desmontado en PS5."
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "message": msg,
                            "md5": new_md5,
                            "repacked": repacked,
                            "backup": backup_rel,
                            "save_name": garlic_info["save_name"],
                        }
                    )
                except Exception as exc:
                    _update_progress(100, f"Error: {exc}", active=False)
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint no encontrado")


def main() -> None:
    global _WATCHDOG
    server = ThreadingHTTPServer((HOST, PORT), DS2Handler)
    daemon_threads = True
    _WATCHDOG = BrowserWatchdog(on_shutdown=server.shutdown)
    use_watchdog = "--no-watchdog" not in sys.argv
    if use_watchdog:
        _WATCHDOG.start()

    url = f"http://{HOST}:{PORT}"
    print("=" * 60)
    print("  DS2-SaveEditor — Death Stranding 2 (PS5)")
    print("=" * 60)
    print(f"  Interfaz abierta en : {url}")
    print("  Estado              : Motor local activo (100% offline/LAN)")
    if use_watchdog:
        print("  Cierre automático   : Activo al cerrar la pestaña (o Ctrl+C)")
    else:
        print("  Cierre automático   : Desactivado (--no-watchdog)")
    print("=" * 60)
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando DS2-SaveEditor...")
    finally:
        if _WATCHDOG is not None:
            _WATCHDOG.stop()
        server.server_close()


if __name__ == "__main__":
    main()
