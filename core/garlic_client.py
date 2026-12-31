"""
DS2-SaveEditor - Cliente LAN para GarlicSaveMgr (PS5).
Automatiza: listar saves DS2 -> montar -> descargar/subir checkpoint.dat -> desmontar.
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import List, Tuple

DS2_TITLE_IDS = {"PPSA02015"}


@dataclass
class GarlicSaveSlot:
    idx: int
    title_id: str
    save_name: str
    uid: str
    save_kind: str  # manual | autosave | checkpoint | other

    def to_dict(self) -> dict:
        return {
            "idx": self.idx,
            "title_id": self.title_id,
            "save_name": self.save_name,
            "uid": self.uid,
            "save_kind": self.save_kind,
        }


def _normalize_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    if not clean:
        raise ValueError(
            "Debes indicar la dirección de GarlicSaveMgr (ej: http://192.168.1.9:8082)."
        )
    if not clean.startswith(("http://", "https://")):
        clean = "http://" + clean
    return clean


def _classify_slot(save_name: str) -> str:
    up = save_name.upper()
    if "MANUALSAVE" in up:
        return "manual"
    if "AUTOSAVE" in up:
        return "autosave"
    if "CHECKPOINTSAVE" in up:
        return "checkpoint"
    return "other"


class GarlicClient:
    def __init__(self, base_url: str, timeout: int = 12):
        self.base_url = _normalize_url(base_url)
        self.timeout = timeout

    def _request(
        self,
        path: str,
        method: str = "GET",
        data: bytes | None = None,
        headers: dict | None = None,
        timeout: int | None = None,
    ) -> bytes:
        url = f"{self.base_url}{path}"
        req_headers = {"Connection": "close", "User-Agent": "DS2-SaveEditor/1.0"}
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        # Ignorar cualquier proxy/VPN de Windows para tráfico LAN directo hacia la PS5
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=timeout or self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:200]
            raise RuntimeError(f"GarlicSaveMgr respondió HTTP {exc.code} en {path}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(
                f"No se pudo conectar con GarlicSaveMgr en {self.base_url} ({exc}). "
                "Verifica la IP, que GarlicSaveMgr esté abierto y que el Firewall de Windows permita python.exe."
            ) from exc


    def _get_json(self, path: str) -> dict:
        raw = self._request(path, method="GET")
        try:
            return json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Respuesta JSON inválida en {path}") from exc

    def list_ds2_saves(self, include_all_titles: bool = False) -> List[GarlicSaveSlot]:
        payload = self._get_json("/api/saves")
        items = payload.get("saves", []) if isinstance(payload, dict) else []
        slots: List[GarlicSaveSlot] = []

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            tid = str(item.get("title_id", "")).upper()
            name = str(item.get("save_name", ""))
            if not include_all_titles and tid not in DS2_TITLE_IDS:
                continue
            if "PROFILE" in name.upper():
                continue  # profile.dat no contiene checkpoint.dat
            slots.append(
                GarlicSaveSlot(
                    idx=idx,
                    title_id=tid,
                    save_name=name,
                    uid=str(item.get("uid", "")),
                    save_kind=_classify_slot(name),
                )
            )

        # Priorizar guardados manuales arriba
        order = {"manual": 0, "autosave": 1, "checkpoint": 2, "other": 3}
        slots.sort(key=lambda s: (order.get(s.save_kind, 9), s.save_name))
        return slots

    def mount(self, idx: int) -> dict:
        res = self._get_json(f"/api/mount?idx={int(idx)}")
        if res.get("error"):
            raise RuntimeError(f"Error al montar slot #{idx}: {res['error']}")
        return res

    def unmount(self) -> dict:
        res = self._get_json("/api/unmount")
        if res.get("error") or res.get("ok") is not True:
            raise RuntimeError(
                f"Desmontaje no confirmado en PS5: {res.get('error', res)}"
            )
        return res

    def download_checkpoint(
        self,
        idx: int,
        filename: str = "checkpoint.dat",
        on_progress=None,
    ) -> bytes:
        if on_progress:
            on_progress(15, f"Montando slot #{idx} en GarlicSaveMgr...")
        self.mount(idx)
        try:
            if on_progress:
                on_progress(45, f"Descargando {filename} desde la PS5 por LAN...")
            q = urllib.parse.quote(filename, safe="")
            data = self._request(
                f"/api/download_file?name={q}", method="GET", timeout=30
            )
            if on_progress:
                on_progress(70, "Desmontando guardado en la PS5...")
            return data
        finally:
            try:
                self.unmount()
            except Exception:
                pass

    def upload_checkpoint(
        self,
        idx: int,
        content: bytes,
        filename: str = "checkpoint.dat",
        on_progress=None,
    ) -> Tuple[bool, str]:
        if on_progress:
            on_progress(72, f"Montando slot #{idx} en GarlicSaveMgr...")
        self.mount(idx)
        upload_err: Exception | None = None
        try:
            if on_progress:
                on_progress(
                    82, f"Subiendo {filename} ({len(content):,} bytes) a la PS5..."
                )
            q = urllib.parse.quote(filename, safe="")
            raw = self._request(
                f"/api/upload_file?name={q}",
                method="POST",
                data=content,
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(len(content)),
                },
                timeout=30,
            )
            if raw:
                try:
                    resp = json.loads(raw.decode("utf-8", errors="replace"))
                    if isinstance(resp, dict) and resp.get("error"):
                        raise RuntimeError(f"Error subiendo archivo: {resp['error']}")
                except json.JSONDecodeError:
                    pass
        except Exception as exc:
            upload_err = exc
        finally:
            if on_progress:
                on_progress(
                    94, "Desmontando guardado en la PS5 (confirmando cierre limpio)..."
                )
            try:
                self.unmount()
            except Exception as um_exc:
                if upload_err is None:
                    raise RuntimeError(
                        f"El archivo subió, pero falló el desmontaje automático: {um_exc}"
                    ) from um_exc

        if upload_err is not None:
            raise upload_err

        if on_progress:
            on_progress(
                100, "Guardado actualizado y desmontado correctamente en la PS5."
            )
        return True, "Subido y desmontado correctamente en la PS5."
