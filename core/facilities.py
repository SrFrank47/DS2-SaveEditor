"""
DS2-SaveEditor - Lectura y edición de materiales y conexión en las 44 instalaciones.
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional
from .facility_names import KNOWN_NAMES


FACILITY_SECTION_ID = 0x73DACF23
FACILITY_SECTION_OFFSET = 106  # 0x6A dentro de la sección 0x73DACF23
FACILITY_STRIDE = 0x70
SIGNATURE_IDS = [101, 102, 103, 104, 105, 107, 108, 202]

MATERIAL_KEYS = (
    "chiral_crystals",
    "resins",
    "metals",
    "ceramics",
    "chemicals",
    "special_alloys",
)
MAX_SAFE_VALUE = 999999


@dataclass
class FacilityRecord:
    facility_id: int
    index: int
    connection_level: int
    offset: int
    materials: Dict[str, int]

    @property
    def discovered(self) -> bool:
        return self.connection_level > 0 or any(v > 0 for v in self.materials.values())

    @property
    def name(self) -> str:
        return KNOWN_NAMES.get(self.facility_id, f"Instalación #{self.facility_id}")

    def to_dict(self) -> dict:
        return {
            "id": self.facility_id,
            "index": self.index,
            "name": self.name,
            "connection_level": self.connection_level,
            "offset": f"0x{self.offset:X}",
            "discovered": self.discovered,
            "materials": dict(self.materials),
        }


def find_facility_table(payload: bytes | bytearray) -> Optional[int]:
    pat101 = struct.pack("<I", 101)
    search_pos = 0
    sig_len = len(SIGNATURE_IDS)
    plen = len(payload)

    while True:
        idx = payload.find(pat101, search_pos)
        if idx == -1:
            return None
        if idx + sig_len * FACILITY_STRIDE <= plen:
            ids = [
                struct.unpack_from("<I", payload, idx + k * FACILITY_STRIDE)[0]
                for k in range(sig_len)
            ]
            if ids == SIGNATURE_IDS:
                return idx
        search_pos = idx + 1


def read_facilities(payload: bytes | bytearray) -> List[FacilityRecord]:
    table_off = find_facility_table(payload)
    if table_off is None:
        return []

    records: List[FacilityRecord] = []
    pos = table_off
    plen = len(payload)

    while pos + FACILITY_STRIDE <= plen:
        fid, idx, conn_lvl = struct.unpack_from("<IHH", payload, pos)
        if not (1 <= fid <= 500):
            break
        mats_tuple = struct.unpack_from("<6Q", payload, pos + 0x10)
        if any(m > 10_000_000 for m in mats_tuple):
            break
        mats_dict = dict(zip(MATERIAL_KEYS, mats_tuple))
        records.append(
            FacilityRecord(
                facility_id=fid,
                index=idx,
                connection_level=conn_lvl,
                offset=pos,
                materials=mats_dict,
            )
        )
        pos += FACILITY_STRIDE

    return records


def apply_facilities_patch(payload: bytearray, updates: List[dict]) -> int:
    """Aplica cambios individuales a instalaciones por ID."""
    by_id = {f.facility_id: f for f in read_facilities(payload)}
    patched = 0

    for item in updates:
        fid = int(item.get("id", -1))
        fac = by_id.get(fid)
        if not fac:
            continue

        mats = item.get("materials", {})
        vals = []
        for key in MATERIAL_KEYS:
            v = int(mats.get(key, fac.materials[key]))
            vals.append(max(0, min(MAX_SAFE_VALUE, v)))
        struct.pack_into("<6Q", payload, fac.offset + 0x10, *vals)

        if "connection_level" in item:
            lvl = max(0, min(5, int(item["connection_level"])))
            struct.pack_into("<H", payload, fac.offset + 6, lvl)

        patched += 1

    return patched
