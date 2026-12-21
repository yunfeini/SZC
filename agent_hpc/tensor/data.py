import hashlib
import io
import json
import os
import pickle
import struct
import subprocess
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(os.environ["TENSOR_HOME"])
URL = "https://zenodo.org/records/11477304/files/instances.zip?download=1"


class Loader(pickle.Unpickler):
    def find_class(self, m, n):
        return {
            ("numpy", "dtype"): np.dtype,
            ("numpy", "ndarray"): np.ndarray,
            ("numpy.core.multiarray", "_reconstruct"): np._core.multiarray._reconstruct,
            ("numpy.core.multiarray", "scalar"): np._core.multiarray.scalar,
        }[m, n]


def load(name):
    raw = (ROOT / (name + ".pkl")).read_bytes()
    if Path("sources.json").exists():
        assert (
            hashlib.sha256(raw).hexdigest()
            == json.loads(Path("sources.json").read_text())[name]["sha256"]
        )
    return Loader(io.BytesIO(raw)).load()


def fetch(row):
    name, offset, length, size, crc = row
    dst = ROOT / (name + ".pkl")
    for attempt in range(6):
        try:
            if dst.exists():
                raw = dst.read_bytes()
            else:
                file = ROOT / "instances.zip"
                if not file.exists():
                    file = ROOT / "instances.part"
                if file.exists() and file.stat().st_size >= offset + length + 1024:
                    with file.open("rb") as f:
                        f.seek(offset)
                        chunk = f.read(length + 1024)
                else:
                    url = (
                        URL
                        if attempt % 2 == 0
                        else "https://zenodo.org/api/records/11477304/files/instances.zip/content"
                    )
                    chunk = subprocess.check_output(
                        [
                            "curl",
                            "-fsSL",
                            "--max-time",
                            "16",
                            "--max-filesize",
                            str(length + 2048),
                            "-r",
                            f"{offset}-{offset + length + 1023}",
                            url,
                        ]
                    )
                h = struct.unpack("<4s5H3L2H", chunk[:30])
                assert (
                    h[0] == b"PK\x03\x04"
                    and chunk[30 : 30 + h[-2]].decode() == "instances/" + name + ".pkl"
                )
                start = 30 + h[-2] + h[-1]
                raw = zlib.decompress(chunk[start : start + length], -15)
            assert len(raw) == size and zlib.crc32(raw) == crc
            if not dst.exists():
                dst.write_bytes(raw)
            print(name, size, flush=True)
            return name, {
                "sha256": hashlib.sha256(raw).hexdigest(),
                "crc": crc,
                "bytes": size,
            }
        except Exception as e:
            if attempt == 5:
                raise
            print("retry", name, str(e)[:55], flush=True)


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        result = dict(pool.map(fetch, json.loads(Path("members.json").read_text())))
    assert len(result) == 32
    src = Path("sources.json")
    if src.exists():
        assert json.loads(src.read_text()) == result
    else:
        src.write_text(json.dumps(result, indent=2) + "\n")
