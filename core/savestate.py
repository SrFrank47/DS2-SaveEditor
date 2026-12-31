"""
DS2-SaveEditor - Gestión del payload ds2re, MD5 (XOR 0x06) y directorio de secciones Decima.
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import hashlib
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DIR_MAGIC = bytes.fromhex("05a00e53ffffeeee")
SAVE_TYPE_OFFSET = 0x134
PLAYTIME_OFFSET = 0x178
MD5_OFFSET = 0x1EC
DATA_LEN_OFFSET = 0x1FC
DATA_START = 0x200


@dataclass
class SectionInfo:
    section_id: int
    rel_offset: int  # Offset relativo dentro de data_block (payload + 0x200)
    abs_offset: int  # Offset absoluto dentro de payload
    size: int
    version: int


def _read_vint(buf: bytes | bytearray, pos: int) -> Tuple[int, int]:
    """Entero variable Decima: -128 (0x80) -> int32, -127 (0x81) -> int16, resto -> int8."""
    v = struct.unpack_from("<b", buf, pos)[0]
    pos += 1
    if v == -128:
        val = struct.unpack_from("<i", buf, pos)[0]
        return val, pos + 4
    if v == -127:
        val = struct.unpack_from("<h", buf, pos)[0]
        return val, pos + 2
    return v, pos


class DS2SaveState:
    def __init__(self, payload: bytearray):
        if not payload.startswith(b"ds2re "):
            raise ValueError("Payload inválido: no comienza con 'ds2re '.")
        self.payload = payload
        self.save_type = struct.unpack_from("<i", self.payload, SAVE_TYPE_OFFSET)[0]
        self.playtime_seconds = struct.unpack_from("<d", self.payload, PLAYTIME_OFFSET)[
            0
        ]
        self.data_len = struct.unpack_from("<I", self.payload, DATA_LEN_OFFSET)[0]

        if DATA_START + self.data_len > len(self.payload):
            raise ValueError(
                f"dataLength ({self.data_len}) excede el tamaño del payload ({len(self.payload)})."
            )

        data_end = DATA_START + self.data_len
        self.type_off, self.raw_off = struct.unpack_from(
            "<II", self.payload, data_end - 8
        )
        self.sections: Dict[int, SectionInfo] = {}
        self.dir_offset: Optional[int] = None
        self._parse_directory()

    @property
    def build_string(self) -> str:
        raw = bytes(self.payload[:0x20])
        return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")

    def set_playtime_seconds(self, seconds: float) -> None:
        self.playtime_seconds = max(0.0, float(seconds))
        struct.pack_into("<d", self.payload, PLAYTIME_OFFSET, self.playtime_seconds)

    def compute_md5(self) -> bytes:
        """MD5 de payload[0x200 : 0x200 + data_len] con primer byte XOR 0x06."""
        digest = bytearray(
            hashlib.md5(self.payload[DATA_START : DATA_START + self.data_len]).digest()
        )
        digest[0] ^= 0x06
        return bytes(digest)

    def stored_md5(self) -> bytes:
        return bytes(self.payload[MD5_OFFSET : MD5_OFFSET + 16])

    def verify_md5(self) -> bool:
        return self.compute_md5() == self.stored_md5()

    def update_md5(self) -> bytes:
        new_hash = self.compute_md5()
        self.payload[MD5_OFFSET : MD5_OFFSET + 16] = new_hash
        return new_hash

    def _parse_directory(self) -> None:
        data_end = DATA_START + self.data_len
        idx = self.payload.rfind(DIR_MAGIC, DATA_START, data_end)
        if idx == -1:
            return
        self.dir_offset = idx
        pos = idx + 8
        count, pos = _read_vint(self.payload, pos)
        raw_entries: List[Tuple[int, int, int]] = []
        for _ in range(count):
            sec_id, pos = _read_vint(self.payload, pos)
            sec_off, pos = _read_vint(self.payload, pos)
            sec_ver, pos = _read_vint(self.payload, pos)
            raw_entries.append((sec_id & 0xFFFFFFFF, sec_off, sec_ver))

        ordered = sorted(raw_entries, key=lambda t: t[1])
        for i, (sec_id, rel_off, ver) in enumerate(ordered):
            next_rel = ordered[i + 1][1] if i + 1 < len(ordered) else self.type_off
            size = max(0, next_rel - rel_off)
            self.sections[sec_id] = SectionInfo(
                section_id=sec_id,
                rel_offset=rel_off,
                abs_offset=DATA_START + rel_off,
                size=size,
                version=ver,
            )

    def get_section_bytes(self, section_id: int) -> Optional[bytes]:
        info = self.sections.get(section_id)
        if not info:
            return None
        return bytes(self.payload[info.abs_offset : info.abs_offset + info.size])

    def write_section_bytes(self, section_id: int, rel_pos: int, data: bytes) -> None:
        """Sobrescribe bytes dentro de una sección existente sin cambiar su tamaño."""
        info = self.sections.get(section_id)
        if not info:
            raise KeyError(
                f"Sección 0x{section_id:08X} no encontrada en este guardado."
            )
        if rel_pos < 0 or rel_pos + len(data) > info.size:
            raise ValueError("Escritura fuera de los límites de la sección.")
        abs_pos = info.abs_offset + rel_pos
        self.payload[abs_pos : abs_pos + len(data)] = data
