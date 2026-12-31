"""
DS2-SaveEditor - Servidor web local con integración GarlicSaveMgr.
Uso: python app.py
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import json
import mimetypes
import threading
import webbrowser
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

HOST = "127.0.0.1"
PORT = 8747
ROOT_DIR = Path(__file__).resolve().parent
WEB_DIR = ROOT_DIR / "web"
BACKUPS_DIR = ROOT_DIR / "backups"

_LOCK = threading.Lock()
_CURRENT_CONTAINER: Optional[DS2Container] = None
_CURRENT_STATE: Optional[DS2SaveState] = None
_CURRENT_RAW: Optional[bytes] = None
_CURRENT_GARLIC: Optional[dict] = None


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


def _apply_patch_and_build(patch: dict) -> tuple[bytes, str, list[int]]:
    if _CURRENT_CONTAINER is None or _CURRENT_STATE is None:
        raise RuntimeError("No hay ningún guardado cargado.")
    work_payload = _CURRENT_CONTAINER.get_payload()
    work_state = DS2SaveState(work_payload)

    if "facilities" in patch:
        apply_facilities_patch(work_state.payload, patch["facilities"])
    if "player" in patch:
        apply_player_patch(work_state, patch["player"])

    new_md5 = work_state.update_md5().hex()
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
        return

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

        if path == "/api/load":
            fname = unquote(self.headers.get("X-Filename", "checkpoint.dat"))
            try:
                container = DS2Container.from_bytes(body, source_name=fname)
                state = DS2SaveState(container.get_payload())
                with _LOCK:
                    _CURRENT_CONTAINER = container
                    _CURRENT_STATE = state
                    _CURRENT_RAW = body
                    _CURRENT_GARLIC = None
                    res = _build_session_payload()
                    res["loaded"] = True
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/export":
            try:
                patch = json.loads(body.decode("utf-8")) if body else {}
                with _LOCK:
                    out_bytes, new_md5, repacked = _apply_patch_and_build(patch)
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
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/garlic/saves":
            try:
                req = json.loads(body.decode("utf-8")) if body else {}
                client = GarlicClient(req.get("url", ""))
                slots = client.list_ds2_saves()
                self._send_json(
                    {"url": client.base_url, "saves": [s.to_dict() for s in slots]}
                )
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/garlic/load":
            try:
                req = json.loads(body.decode("utf-8")) if body else {}
                client = GarlicClient(req.get("url", ""))
                idx = int(req["idx"])
                save_name = str(req.get("save_name", f"slot_{idx}"))
                raw = client.download_checkpoint(idx)
                container = DS2Container.from_bytes(
                    raw, source_name=f"{save_name}/checkpoint.dat"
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
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/garlic/save":
            try:
                patch = json.loads(body.decode("utf-8")) if body else {}
                with _LOCK:
                    if not _CURRENT_GARLIC or _CURRENT_RAW is None:
                        raise RuntimeError(
                            "No hay ningún slot de GarlicSaveMgr cargado."
                        )
                    garlic_info = dict(_CURRENT_GARLIC)
                    backup_rel = _save_local_backup(
                        garlic_info["save_name"], _CURRENT_RAW
                    )
                    out_bytes, new_md5, repacked = _apply_patch_and_build(patch)

                client = GarlicClient(garlic_info["url"])
                _, msg = client.upload_checkpoint(garlic_info["idx"], out_bytes)

                # Actualizar estado en memoria al nuevo archivo subido
                new_container = DS2Container.from_bytes(
                    out_bytes, source_name=f"{garlic_info['save_name']}/checkpoint.dat"
                )
                new_state = DS2SaveState(new_container.get_payload())
                with _LOCK:
                    _CURRENT_CONTAINER = new_container
                    _CURRENT_STATE = new_state
                    _CURRENT_RAW = out_bytes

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
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint no encontrado")


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), DS2Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"DS2-SaveEditor activo en {url}  (Ctrl+C para salir)")
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando DS2-SaveEditor...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
