"""
DS2-SaveEditor - Lector y escritor del contenedor checkpoint.dat (Decima Engine).
Licencia: GPL-3.0-or-later
"""

from __future__ import annotations
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

CONTAINER_MAGIC = bytes.fromhex("49f60ec12db5fba9")
PAYLOAD_MAGIC = b"ds2re "
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
BLOCK_SIZE = 262144  # 256 KiB


def xor_bytes(buf: bytes, key: bytes) -> bytes:
    """Aplica XOR cíclico con clave de 16 bytes reiniciando en índice 0."""
    klen = len(key)
    return bytes(b ^ key[i % klen] for i, b in enumerate(buf))


def lz4_decompress(src: bytes) -> bytes:
    """Descompresor de bloques LZ4 en Python puro."""
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        out.extend(src[i : i + lit_len])
        i += lit_len
        if i >= n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"Offset LZ4 inválido: {offset} (out={len(out)})")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        start = len(out) - offset
        for j in range(match_len):
            out.append(out[start + j])
    return bytes(out)


def lz4_compress(src: bytes) -> bytes:
    """Compresor de bloques LZ4 en Python puro con tabla hash."""
    n = len(src)
    out = bytearray()
    ht = {}
    anchor = 0
    i = 0
    limit = n - 12

    while i < limit:
        h = src[i : i + 4]
        ref = ht.get(h)
        ht[h] = i
        if ref is not None and 0 < (i - ref) <= 65535 and src[ref : ref + 4] == h:
            mlen = 4
            max_end = n - 5
            while i + mlen < max_end and src[ref + mlen] == src[i + mlen]:
                mlen += 1

            lit_len = i - anchor
            out.append((min(lit_len, 15) << 4) | min(mlen - 4, 15))
            if lit_len >= 15:
                rem = lit_len - 15
                while rem >= 255:
                    out.append(255)
                    rem -= 255
                out.append(rem)
            out.extend(src[anchor:i])

            off = i - ref
            out.append(off & 0xFF)
            out.append((off >> 8) & 0xFF)

            if mlen - 4 >= 15:
                rem = (mlen - 4) - 15
                while rem >= 255:
                    out.append(255)
                    rem -= 255
                out.append(rem)

            i += mlen
            anchor = i
        else:
            i += 1

    lit_len = n - anchor
    out.append(min(lit_len, 15) << 4)
    if lit_len >= 15:
        rem = lit_len - 15
        while rem >= 255:
            out.append(255)
            rem -= 255
        out.append(rem)
    out.extend(src[anchor:])
    return bytes(out)


def _read_cstr(buf: bytes, offset: int, max_len: int = 256) -> str:
    chunk = buf[offset : offset + max_len]
    nul = chunk.find(b"\x00")
    if nul != -1:
        chunk = chunk[:nul]
    return chunk.decode("utf-8", errors="replace").strip()


@dataclass
class SaveMetadata:
    title: str = ""
    subtitle: str = ""
    description: str = ""
    save_kind: str = "unknown"  # manual | autosave | checkpoint | unknown
    has_thumbnail: bool = False


@dataclass
class DS2Container:
    header: bytes
    key: bytes
    num_chunks: int
    sizes: List[int]
    chunks_enc: List[bytes]
    chunks_dec: List[bytes]
    pay_chunk_start: int
    metadata: SaveMetadata = field(default_factory=SaveMetadata)
    source_name: str = ""

    @classmethod
    def from_bytes(cls, data: bytes, source_name: str = "") -> "DS2Container":
        if len(data) < 0x30 or data[:8] != CONTAINER_MAGIC:
            raise ValueError(
                "El archivo no es un contenedor válido de Death Stranding 2."
            )

        body = data[0x20:]
        num_chunks: Optional[int] = None
        key: Optional[bytes] = None
        sizes: Optional[List[int]] = None

        for cand in range(1, 512):
            if 16 + 4 * cand >= len(body):
                break
            k = bytearray(body[:16])
            k[2] ^= cand & 0xFF
            k[3] ^= (cand >> 8) & 0xFF
            k_bytes = bytes(k)
            tab = xor_bytes(body[16 : 16 + 4 * cand], k_bytes)
            szs = list(struct.unpack(f"<{cand}I", tab))
            if 16 + 4 * cand + sum(szs) == len(body) and all(
                0 < s <= BLOCK_SIZE for s in szs
            ):
                num_chunks, key, sizes = cand, k_bytes, szs
                break

        if num_chunks is None or key is None or sizes is None:
            raise ValueError(
                "No se pudo detectar la clave XOR ni la tabla de bloques del archivo."
            )

        table_len = 16 + 4 * num_chunks
        chunks_enc: List[bytes] = []
        chunks_dec: List[bytes] = []
        p = 0x20 + table_len

        for idx, sz in enumerate(sizes):
            raw_enc = data[p : p + sz]
            p += sz
            chunks_enc.append(raw_enc)
            dec = xor_bytes(raw_enc, key)
            if idx > 0 and len(dec) == BLOCK_SIZE:
                chunks_dec.append(dec)
            else:
                chunks_dec.append(lz4_decompress(dec))

        pay_chunk_start = next(
            (i for i, c in enumerate(chunks_dec) if c.startswith(PAYLOAD_MAGIC)),
            None,
        )
        if pay_chunk_start is None:
            raise ValueError("No se encontró el payload 'ds2re ' dentro del archivo.")

        meta = cls._parse_metadata(chunks_dec, source_name)
        return cls(
            header=data[:0x20],
            key=key,
            num_chunks=num_chunks,
            sizes=sizes,
            chunks_enc=chunks_enc,
            chunks_dec=chunks_dec,
            pay_chunk_start=pay_chunk_start,
            metadata=meta,
            source_name=source_name,
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "DS2Container":
        p = Path(path)
        return cls.from_bytes(p.read_bytes(), source_name=p.name)

    @staticmethod
    def _parse_metadata(chunks_dec: List[bytes], source_name: str) -> SaveMetadata:
        blk0 = chunks_dec[0] if chunks_dec else b""
        title = _read_cstr(blk0, 0x10, 0x80) if len(blk0) > 0x10 else ""
        subtitle = _read_cstr(blk0, 0x90, 0x80) if len(blk0) > 0x90 else ""
        description = _read_cstr(blk0, 0x110, 0x100) if len(blk0) > 0x110 else ""
        has_thumb = any(c.startswith(PNG_MAGIC) for c in chunks_dec)

        probe = f"{subtitle} {source_name}".lower()
        if "manual" in probe:
            kind = "manual"
        elif "auto" in probe:
            kind = "autosave"
        elif "checkpoint" in probe or "punto de control" in probe:
            kind = "checkpoint"
        else:
            kind = "unknown"

        return SaveMetadata(
            title=title,
            subtitle=subtitle,
            description=description,
            save_kind=kind,
            has_thumbnail=has_thumb,
        )

    def get_payload(self) -> bytearray:
        """Devuelve el payload concatenado (bloques desde pay_chunk_start)."""
        return bytearray(b"".join(self.chunks_dec[self.pay_chunk_start :]))

    def build_bytes(self, new_payload: bytes | bytearray) -> Tuple[bytes, List[int]]:
        """
        Reempaqueta el .dat recomprimiendo únicamente los bloques modificados.
        Devuelve (bytes_finales, indices_bloques_recompresion).
        """
        expected_len = sum(len(c) for c in self.chunks_dec[self.pay_chunk_start :])
        if len(new_payload) != expected_len:
            raise ValueError(
                f"El tamaño del payload cambió ({len(new_payload)} != {expected_len})."
            )

        new_chunks_enc = list(self.chunks_enc)
        new_sizes = list(self.sizes)
        repacked: List[int] = []

        off = 0
        for idx in range(self.pay_chunk_start, self.num_chunks):
            old_blk = self.chunks_dec[idx]
            blen = len(old_blk)
            new_blk = bytes(new_payload[off : off + blen])
            off += blen
            if new_blk != old_blk:
                comp = lz4_compress(new_blk)
                if blen == BLOCK_SIZE and len(comp) >= BLOCK_SIZE:
                    comp = new_blk
                else:
                    if lz4_decompress(comp) != new_blk:
                        raise RuntimeError(f"Falló verificación LZ4 en bloque {idx}")
                new_chunks_enc[idx] = xor_bytes(comp, self.key)
                new_sizes[idx] = len(new_chunks_enc[idx])
                repacked.append(idx)

        meta16 = bytearray(16)
        struct.pack_into("<H", meta16, 2, self.num_chunks)
        new_table_dec = bytes(meta16) + struct.pack(f"<{self.num_chunks}I", *new_sizes)
        new_table_enc = xor_bytes(new_table_dec, self.key)

        out = self.header + new_table_enc + b"".join(new_chunks_enc)
        return out, repacked
