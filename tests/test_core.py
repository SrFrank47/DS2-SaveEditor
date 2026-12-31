import hashlib
import struct
import unittest
from pathlib import Path

from core.container import DS2Container, lz4_compress, lz4_decompress, xor_bytes
from core.facilities import apply_facilities_patch, read_facilities
from core.player import apply_player_patch, read_player_data
from core.savestate import DATA_START, DS2SaveState, MD5_OFFSET

SAMPLE_SAVE = Path("DS2-Save/_dec/PPSA02015/sdimg_MANUALSAVE0/checkpoint.dat")


class TestCoreEngine(unittest.TestCase):
    def test_xor_roundtrip(self) -> None:
        key = bytes(range(16))
        src = b"Death Stranding 2 - Drawbridge Terminal" * 7
        enc = xor_bytes(src, key)
        self.assertNotEqual(enc, src)
        self.assertEqual(xor_bytes(enc, key), src)

    def test_lz4_roundtrip_mixed_data(self) -> None:
        samples = [
            b"",
            b"A" * 4096,
            b"ds2re 208/7246013" * 500 + bytes(range(256)) * 40,
            bytes((i * 37 + 13) % 256 for i in range(65536)),
        ]
        for raw in samples:
            comp = lz4_compress(raw)
            self.assertEqual(lz4_decompress(comp), raw)

    def test_md5_xor06_convention(self) -> None:
        data_block = b"\x01\x02\x03\x04" * 64 + struct.pack("<II", 0, 0)
        payload = bytearray(DATA_START + len(data_block))
        payload[:6] = b"ds2re "
        struct.pack_into("<I", payload, 0x1FC, len(data_block))
        payload[DATA_START:] = data_block

        state = DS2SaveState(payload)
        expected = bytearray(hashlib.md5(data_block).digest())
        expected[0] ^= 0x06

        state.update_md5()
        self.assertEqual(payload[MD5_OFFSET : MD5_OFFSET + 16], bytes(expected))
        self.assertTrue(state.verify_md5())

    @unittest.skipUnless(
        SAMPLE_SAVE.exists(), "No hay guardado local de prueba en DS2-Save/"
    )
    def test_real_save_roundtrip(self) -> None:
        c = DS2Container.from_file(SAMPLE_SAVE)
        s = DS2SaveState(c.get_payload())
        self.assertTrue(s.verify_md5())

        facs = read_facilities(s.payload)
        self.assertEqual(len(facs), 44)

        # Simular edición en memoria y reconstruir .dat
        apply_facilities_patch(
            s.payload,
            [{"id": 101, "connection_level": 5, "materials": {"metals": 12345}}],
        )
        apply_player_patch(s, {"sam_chiral_crystals": 54321, "likes_npc": 9999})
        s.update_md5()
        rebuilt_bytes, repacked = c.build_bytes(s.payload)
        self.assertTrue(len(repacked) >= 2)

        # Releer el archivo reconstruido y confirmar integridad + valores
        c2 = DS2Container.from_bytes(rebuilt_bytes, source_name="rebuilt.dat")
        s2 = DS2SaveState(c2.get_payload())
        self.assertTrue(s2.verify_md5())

        c1 = next(f for f in read_facilities(s2.payload) if f.facility_id == 101)
        self.assertEqual(c1.materials["metals"], 12345)
        self.assertEqual(c1.connection_level, 5)

        p2 = read_player_data(s2)
        self.assertEqual(p2["sam_chiral_crystals"], 54321)
        self.assertEqual(p2["likes_npc"], 9999)


if __name__ == "__main__":
    unittest.main()
