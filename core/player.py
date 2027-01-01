"""
DS2-SaveEditor - Lectura y edición de datos del jugador (Cristales de Sam, Criptobiota, Likes, reloj, tiempo jugado).
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import struct
from typing import Dict, Any
from .savestate import DS2SaveState

LIKES_SECTION_ID = 0x202659D5
CLOCK_SECTION_ID = 0x3926C2C4
SAM_CHIRAL_SECTION_ID = 0x58FF61E3
SAM_CHIRAL_OFFSETS = (0x98E, 0x176D)
SAM_CRYPTOBIOTES_OFFSET = 0x09FE

MAX_LIKES = 99_999_999
MAX_SAM_CHIRAL = 999_999.0
MAX_CRYPTOBIOTES = 999.0


def read_player_data(state: DS2SaveState) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "playtime_hours": round(state.playtime_seconds / 3600.0, 2),
        "sam_chiral_supported": False,
        "sam_chiral_crystals": 0,
        "sam_cryptobiotes_supported": False,
        "sam_cryptobiotes": 0,
        "likes_supported": False,
        "likes_npc": 0,
        "likes_porters": 0,
        "likes_given": 0,
        "clock_supported": False,
        "clock_hour": 0.0,
        "clock_day": 0,
    }

    sam_sec = state.get_section_bytes(SAM_CHIRAL_SECTION_ID)
    if sam_sec and len(sam_sec) >= max(SAM_CHIRAL_OFFSETS) + 4:
        data["sam_chiral_supported"] = True
        val = struct.unpack_from("<f", sam_sec, SAM_CHIRAL_OFFSETS[0])[0]
        data["sam_chiral_crystals"] = int(round(val))

    if sam_sec and len(sam_sec) >= SAM_CRYPTOBIOTES_OFFSET + 4:
        data["sam_cryptobiotes_supported"] = True
        c_val = struct.unpack_from("<f", sam_sec, SAM_CRYPTOBIOTES_OFFSET)[0]
        data["sam_cryptobiotes"] = int(round(c_val))

    likes_sec = state.get_section_bytes(LIKES_SECTION_ID)
    if likes_sec and len(likes_sec) >= 48:
        data["likes_supported"] = True
        data["likes_npc"] = struct.unpack_from("<I", likes_sec, 4)[0]
        data["likes_porters"] = struct.unpack_from("<I", likes_sec, 12)[0]
        data["likes_given"] = struct.unpack_from("<I", likes_sec, 44)[0]

    clock_sec = state.get_section_bytes(CLOCK_SECTION_ID)
    if clock_sec and len(clock_sec) >= 12:
        data["clock_supported"] = True
        data["clock_hour"] = round(struct.unpack_from("<f", clock_sec, 4)[0], 2)
        data["clock_day"] = struct.unpack_from("<I", clock_sec, 8)[0]

    return data


def apply_player_patch(state: DS2SaveState, patch: Dict[str, Any]) -> None:
    if not patch:
        return

    if "playtime_hours" in patch:
        hrs = max(0.0, float(patch["playtime_hours"]))
        state.set_playtime_seconds(hrs * 3600.0)

    sam_sec = state.get_section_bytes(SAM_CHIRAL_SECTION_ID)
    if (
        sam_sec
        and len(sam_sec) >= max(SAM_CHIRAL_OFFSETS) + 4
        and "sam_chiral_crystals" in patch
    ):
        cq = max(0.0, min(MAX_SAM_CHIRAL, float(patch["sam_chiral_crystals"])))
        packed = struct.pack("<f", cq)
        for off in SAM_CHIRAL_OFFSETS:
            state.write_section_bytes(SAM_CHIRAL_SECTION_ID, off, packed)

    if (
        sam_sec
        and len(sam_sec) >= SAM_CRYPTOBIOTES_OFFSET + 4
        and "sam_cryptobiotes" in patch
    ):
        cb = max(0.0, min(MAX_CRYPTOBIOTES, float(patch["sam_cryptobiotes"])))
        state.write_section_bytes(
            SAM_CHIRAL_SECTION_ID,
            SAM_CRYPTOBIOTES_OFFSET,
            struct.pack("<f", cb),
        )

    likes_sec = state.get_section_bytes(LIKES_SECTION_ID)
    if likes_sec and len(likes_sec) >= 48:
        orig_npc = struct.unpack_from("<I", likes_sec, 4)[0]
        orig_porters = struct.unpack_from("<I", likes_sec, 12)[0]
        orig_total = struct.unpack_from("<I", likes_sec, 20)[0]

        new_npc = max(0, min(MAX_LIKES, int(patch.get("likes_npc", orig_npc))))
        new_porters = max(
            0, min(MAX_LIKES, int(patch.get("likes_porters", orig_porters)))
        )
        new_given = max(
            0,
            min(
                MAX_LIKES,
                int(
                    patch.get("likes_given", struct.unpack_from("<I", likes_sec, 44)[0])
                ),
            ),
        )

        state.write_section_bytes(LIKES_SECTION_ID, 4, struct.pack("<I", new_npc))
        state.write_section_bytes(LIKES_SECTION_ID, 12, struct.pack("<I", new_porters))
        state.write_section_bytes(LIKES_SECTION_ID, 44, struct.pack("<I", new_given))

        if orig_total == orig_npc + orig_porters:
            state.write_section_bytes(
                LIKES_SECTION_ID,
                20,
                struct.pack("<I", min(MAX_LIKES, new_npc + new_porters)),
            )

    clock_sec = state.get_section_bytes(CLOCK_SECTION_ID)
    if clock_sec and len(clock_sec) >= 12:
        if "clock_hour" in patch:
            hour = max(0.0, min(23.99, float(patch["clock_hour"])))
            state.write_section_bytes(CLOCK_SECTION_ID, 4, struct.pack("<f", hour))
        if "clock_day" in patch:
            day = max(0, min(99999, int(patch["clock_day"])))
            state.write_section_bytes(CLOCK_SECTION_ID, 8, struct.pack("<I", day))
