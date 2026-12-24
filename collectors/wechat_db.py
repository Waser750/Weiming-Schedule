"""Read-only WeChat 4.x local data: SQLCipher keys, decrypted databases, image containers.

Only reads databases, images and keys belonging to the local, logged-in client on this
machine. Source files are opened read-only; no network request is made.

License: the project's own code is MIT (see LICENSE at the repo root). Key extraction
approach references wcdb-key-tool (MIT, Copyright (c) 2025 CloudDreamAI / TANGandXUE,
third_party/LICENSE-wcdb-key-tool.txt); image container and wxgf handling references
chatlog v0.0.31 (Apache-2.0, third_party/LICENSE-chatlog.txt). This file is an
independent rewrite; attribution notices and modification notes are retained.
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

PAGE_SZ = 4096
KEY_SZ = 32
SALT_SZ = 16
IV_SZ = 16
HMAC_SZ = 64
RESERVE_SZ = 80
SQLITE_HDR = b"SQLite format 3\x00"

CONFIG_NEEDLE = b"com.Tencent.WCDB.Config.Cipher"
CONFIG_XOR_MASK = bytes.fromhex(
    "d2c7442458020000004889442450488b"
    "450048844c2448488944254048584c24"
)
MAX_USER_ADDRESS = 0x0000_8000_0000_0000
CONFIG_BLOB_MAX = 1024
HEX_LITERAL = __import__("re").compile(rb"[xX]'([0-9a-fA-F]{64,192})'")

DAT_MAGICS = (b"\x07\x08V1\x08\x07", b"\x07\x08V2\x08\x07")
IMAGE_MAGICS = ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG", "png"), (b"RIFF", "webp"),
                (b"wxgf", "wxgf"), (b"GIF8", "gif"))
CORES = ("session/session.db", "contact/contact.db",
         "message/message_0.db", "message/biz_message_0.db")


# --------------------------------------------------------------------------- crypto

def aes_ecb_decrypt(key, data):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def aes_cbc_decrypt(key, iv, data):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def verify_key(enc_key, page1):
    """SQLCipher4 page-1 HMAC; a key is accepted only when this matches."""
    salt = page1[:SALT_SZ]
    mac_salt = bytes(b ^ 0x3A for b in salt)
    mac_key = hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=KEY_SZ)
    hm = hmac.new(mac_key, page1[SALT_SZ:PAGE_SZ - RESERVE_SZ + IV_SZ], hashlib.sha512)
    hm.update(struct.pack("<I", 1))
    return hmac.compare_digest(hm.digest(), page1[PAGE_SZ - HMAC_SZ:PAGE_SZ])


def config_key_candidates(blob):
    """Decode a Config.Cipher blob (XOR-masked) into (key_hex, salt_hex|None) pairs."""
    if not blob or len(blob) > CONFIG_BLOB_MAX:
        return []
    decoded = bytes(value ^ CONFIG_XOR_MASK[i % len(CONFIG_XOR_MASK)]
                    for i, value in enumerate(blob))
    out, seen = [], set()
    for match in HEX_LITERAL.finditer(decoded):
        run = match.group(1).decode("ascii").lower()
        starts = [0]
        if len(run) > 96:
            starts.extend(range(0, len(run) - 63, 32))
            starts.append(len(run) - 64)
        for start in dict.fromkeys(starts):
            if start < 0 or start + 64 > len(run):
                continue
            enc_key_hex = run[start:start + 64]
            try:
                enc_key = bytes.fromhex(enc_key_hex)
            except ValueError:
                continue
            if len(enc_key) != KEY_SZ or len(set(enc_key)) < 15 or enc_key in (b"\x00" * 32, b"\xff" * 32):
                continue
            embedded = run[start + 64:start + 96] if start + 96 <= len(run) else None
            item = (enc_key_hex, embedded)
            if item not in seen:
                seen.add(item)
                out.append(item)
    return out


def match_key(enc_key_hex, embedded, db_files, remaining, out):
    """Verify one candidate key against remaining salts and collect matches."""
    try:
        enc_key = bytes.fromhex(enc_key_hex)
    except ValueError:
        return 0
    targets = [embedded] if embedded in remaining else list(remaining)
    hit = 0
    for salt in targets:
        if salt not in remaining:
            continue
        for _rel, _path, _size, file_salt, page1 in db_files:
            if file_salt == salt and verify_key(enc_key, page1):
                out[salt] = enc_key_hex
                remaining.discard(salt)
                hit += 1
                break
    return hit


# --------------------------------------------------------------------------- memory scan

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _MBI(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_uint64), ("AllocationBase", ctypes.c_uint64),
            ("AllocationProtect", wintypes.DWORD), ("_pad1", wintypes.DWORD),
            ("RegionSize", ctypes.c_uint64), ("State", wintypes.DWORD),
            ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD), ("_pad2", wintypes.DWORD),
        ]

    def _pids(name="Weixin.exe"):
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + name, "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, timeout=20,
                                 creationflags=subprocess.CREATE_NO_WINDOW).stdout
        except OSError:
            return []
        pids = []
        for line in out.splitlines():
            parts = [x.strip('"') for x in line.split('","')]
            if len(parts) >= 2 and name.lower() in parts[0].lower():
                try:
                    pids.append(int(parts[1]))
                except ValueError:
                    pass
        return pids

    def _regions(handle):
        regions = []
        addr = 0
        mbi = _MBI()
        while addr < 0x7FFFFFFFFFFF:
            if not _kernel32.VirtualQueryEx(handle, ctypes.c_uint64(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
                break
            size = mbi.RegionSize
            if (mbi.State == 0x1000 and mbi.Protect in (0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80)
                    and 0 < size <= 200 * 1024 * 1024):
                regions.append((mbi.BaseAddress, size))
            nxt = mbi.BaseAddress + size
            if nxt <= addr:
                break
            addr = nxt
        return regions

    def _read(handle, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if _kernel32.ReadProcessMemory(handle, ctypes.c_uint64(addr), buf, size, ctypes.byref(got)):
            return buf.raw[:got.value]
        return None

    def _open(pid):
        return _kernel32.OpenProcess(0x0010 | 0x0400, False, pid)


def _iter_memory(handle, chunk=48 * 1024 * 1024):
    """Yield (address, bytes) for committed readable regions, chunked."""
    for base, size in _regions(handle):
        offset = 0
        while offset < size:
            current = min(chunk, size - offset)
            data = _read(handle, base + offset, current)
            if data:
                yield base + offset, data
            offset += current


def _scan_config_cipher(handle, db_files, remaining, out, seen):
    """4.1+ runtime Config.Cipher object scan: read-only, verified by HMAC."""
    needle_addrs = set()
    name_len = len(CONFIG_NEEDLE)
    for base, data in _iter_memory(handle):
        pos = data.find(CONFIG_NEEDLE)
        while pos >= 0:
            needle_addrs.add(base + pos)
            pos = data.find(CONFIG_NEEDLE, pos + 1)
    if not needle_addrs:
        return 0
    patterns = [struct.pack("<Q", addr) + struct.pack("<Q", name_len) for addr in needle_addrs]
    hits = 0
    for base, data in _iter_memory(handle):
        if not remaining:
            break
        for pattern in patterns:
            pos = data.find(pattern)
            while pos >= 0:
                qaddr = base + pos
                node = _read(handle, qaddr - 0x10, 0x50)
                if node and len(node) >= 0x40:
                    def u64(offset):
                        return struct.unpack_from("<Q", node, offset)[0]
                    if u64(0x10) in needle_addrs and u64(0x18) == name_len:
                        config_ptr = u64(0x28)
                        if 0x10000 <= config_ptr < MAX_USER_ADDRESS:
                            obj = _read(handle, config_ptr + 0x88, 0x28)
                            if obj and len(obj) >= 0x18:
                                data_ptr = struct.unpack_from("<Q", obj, 0x8)[0]
                                data_len = struct.unpack_from("<Q", obj, 0x10)[0]
                                if 0 < data_len <= CONFIG_BLOB_MAX and 0x10000 <= data_ptr < MAX_USER_ADDRESS:
                                    blob = _read(handle, data_ptr, int(data_len))
                                    if blob and len(blob) == data_len:
                                        for key_hex, embedded in config_key_candidates(blob):
                                            if (key_hex, embedded) in seen:
                                                continue
                                            seen.add((key_hex, embedded))
                                            hits += match_key(key_hex, embedded, db_files, remaining, out)
                pos = data.find(pattern, pos + 1)
    return hits


def _scan_legacy_hex(handle, db_files, remaining, out):
    """4.0.x raw key scan: x'<64hex key><32hex salt>' literal in process memory."""
    hex_re = __import__("re").compile(rb"x'([0-9a-fA-F]{64,192})'")
    hits = 0
    for _base, data in _iter_memory(handle):
        if not remaining:
            break
        for match in hex_re.finditer(data):
            run = match.group(1).decode("ascii")
            if len(run) < 96:
                continue
            key_hex, salt = run[:64].lower(), run[64:96].lower()
            if salt in remaining:
                hits += match_key(key_hex, None, db_files, remaining, out)
    return hits


def scan_memory_keys(db_files):
    """Return {salt_hex: encrypted key hex} found in Weixin.exe memory."""
    out = {}
    if sys.platform != "win32":
        return out
    remaining = {salt for _rel, _p, _s, salt, _page in db_files}
    seen = set()
    for pid in _pids():
        handle = _open(pid)
        if not handle:
            continue
        try:
            _scan_config_cipher(handle, db_files, remaining, out, seen)
            if remaining:
                _scan_legacy_hex(handle, db_files, remaining, out)
        finally:
            _kernel32.CloseHandle(handle)
        if not remaining:
            break
    return out


# --------------------------------------------------------------------------- key files

def collect_db_files(db_dir):
    files = []
    for root, _dirs, names in os.walk(db_dir):
        for name in names:
            if not name.endswith(".db") or name.endswith(("-wal", "-shm")):
                continue
            path = os.path.join(root, name)
            try:
                size = os.path.getsize(path)
                if size < PAGE_SZ:
                    continue
                with open(path, "rb") as fh:
                    page1 = fh.read(PAGE_SZ)
            except OSError:
                continue
            salt = page1[:SALT_SZ].hex()
            rel = os.path.relpath(path, db_dir).replace(os.sep, "/")
            files.append((rel, path, size, salt, page1))
    return files


def read_status(db_dir):
    path = Path(db_dir)
    if not path.is_dir():
        raise ValueError("微信数据目录不存在")
    if not (path / "message").is_dir():
        raise ValueError("目录不像微信 db_storage（缺少 message 目录）")
    return path


def discover_keys(db_dir, cache_file):
    """Find and verify database keys; cache them locally (runtime only)."""
    db_dir = read_status(db_dir)
    db_files = collect_db_files(db_dir)
    if not db_files:
        raise ValueError("目录里没有可解密的 .db 文件")
    keys = {}
    try:
        saved = json.loads(Path(cache_file).read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    for rel, _path, _size, salt, page1 in db_files:
        item = saved.get(rel)
        if not item:
            continue
        try:
            if verify_key(bytes.fromhex(item["enc_key"]), page1):
                keys[salt] = item["enc_key"]
        except (KeyError, ValueError):
            pass
    missing = [rel for rel, _p, _s, salt, _page in db_files if salt not in keys]
    result = {}
    if missing:
        found = scan_memory_keys(db_files)
        keys.update(found)
    if not keys:
        raise ValueError("未能取得数据库密钥：请确认微信已登录，并以相同权限运行本程序")
    for rel, _path, _size, salt, _page1 in db_files:
        if salt in keys:
            result[rel] = {"salt": salt, "enc_key": keys[salt]}
    result["_db_dir"] = str(db_dir)
    cache = Path(cache_file)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def auto_db_dir():
    """Locate xwechat_files/<user>/db_storage through Tencent's config ini.

    The ini may carry `MyDocument: <path>` (empty means the default Documents folder).
    """
    if sys.platform != "win32":
        return None
    appdata = os.environ.get("APPDATA", "")
    config_dir = os.path.join(appdata, "Tencent", "xwechat", "config")
    if not os.path.isdir(config_dir):
        return None
    roots = []
    for ini in Path(config_dir).glob("*.ini"):
        try:
            text = ini.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = ini.read_text(encoding="gbk", errors="replace")
        for line in text.splitlines():
            if ":" in line and line.split(":", 1)[0].strip().lower() == "mydocument":
                value = line.split(":", 1)[1].strip().strip('"')
                if value:
                    roots.append(value)
                else:
                    roots.append(str(Path.home() / "Documents"))
    if not roots:
        roots.append(str(Path.home() / "Documents"))
    seen = []
    for root in roots:
        for match in Path(root).glob("xwechat_files/*/db_storage"):
            if match.is_dir() and str(match) not in seen:
                seen.append(str(match))
    if not seen:
        home_docs = Path.home() / "Documents"
        for match in home_docs.glob("xwechat_files/*/db_storage"):
            if match.is_dir():
                seen.append(str(match))
    if not seen:
        return None
    # Designed for a machine with a single WeChat account. With several account
    # directories we refuse to guess: the caller must set `local_db` explicitly.
    return seen[0] if len(seen) == 1 else None


# --------------------------------------------------------------------------- decryption

def decrypt_database(src, dst, enc_key):
    """Decrypt one SQLCipher database after page-1 HMAC verification."""
    size = os.path.getsize(src)
    total = (size + PAGE_SZ - 1) // PAGE_SZ
    with open(src, "rb") as fh:
        page1 = fh.read(PAGE_SZ)
    if len(page1) < PAGE_SZ or not verify_key(enc_key, page1):
        raise ValueError("数据库 HMAC 校验失败，密钥不匹配：" + os.path.basename(src))
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    temp = dst.with_name(dst.name + ".refreshing")
    try:
        with open(src, "rb") as fin, temp.open("wb") as fout:
            for pgno in range(1, total + 1):
                page = fin.read(PAGE_SZ)
                if len(page) < PAGE_SZ:
                    if not page:
                        break
                    page += b"\x00" * (PAGE_SZ - len(page))
                iv = page[PAGE_SZ - RESERVE_SZ:PAGE_SZ - RESERVE_SZ + IV_SZ]
                if pgno == 1:
                    plain = aes_cbc_decrypt(enc_key, iv, page[SALT_SZ:PAGE_SZ - RESERVE_SZ])
                    page = SQLITE_HDR + plain + b"\x00" * RESERVE_SZ
                else:
                    plain = aes_cbc_decrypt(enc_key, iv, page[:PAGE_SZ - RESERVE_SZ])
                    page = plain + b"\x00" * RESERVE_SZ
                fout.write(page)
        with open(temp, "rb") as fh:
            if fh.read(16) != SQLITE_HDR:
                raise ValueError("解密结果不是 SQLite")
        os.replace(temp, dst)
    finally:
        temp.unlink(missing_ok=True)
    return dst


def refresh_databases(keys, dec_root, force=False):
    """Decrypt core databases from keys dict into dec_root; returns refreshed list."""
    home = keys.get("_db_dir")
    if not home or not Path(home).is_dir():
        raise ValueError("密钥文件记录的微信数据库目录不存在")
    dec_root = Path(dec_root)
    recopied = []
    for rel in CORES:
        src = Path(home) / rel
        dst = dec_root / rel
        if not src.is_file():
            continue
        info = keys.get(rel)
        if not info or not info.get("enc_key"):
            continue
        if not force and dst.is_file() and dst.stat().st_mtime_ns >= src.stat().st_mtime_ns:
            continue
        with open(src, "rb") as fh:
            salt = fh.read(SALT_SZ).hex()
        if (info.get("salt") or "").lower() != salt:
            raise ValueError("库 salt 已变化，拒绝沿用旧密钥：" + rel)
        decrypt_database(src, dst, bytes.fromhex(info["enc_key"]))
        recopied.append(rel)
    return recopied


# --------------------------------------------------------------------------- images

def decrypt_image(data, aes_key, xor_key=0x37):
    """WeChat 4.x .dat container -> image payload bytes.

    [6B magic][4B aes_len][4B xor_len][1B pad][AES-128-ECB over next 16B-multiple]
    [plain middle][xor_len single-byte XOR tail]. aes_len0 rounds up to a full
    16-byte block, then is truncated back to aes_len.
    """
    if data[:6] not in DAT_MAGICS:
        raise ValueError("不是微信 4.x .dat 容器")
    aes_len, xor_len = struct.unpack("<II", data[6:14])
    body = data[15:]
    aes_len0 = (aes_len // 16) * 16 + 16
    if aes_len0 > len(body):
        aes_len0 = len(body)
    plain = aes_ecb_decrypt(aes_key, body[:aes_len0])[:aes_len0]
    out = bytearray(plain[:aes_len] if len(plain) > aes_len else plain)
    mid_start, mid_end = aes_len0, len(body) - xor_len
    if mid_start < mid_end:
        out += body[mid_start:mid_end]
    if xor_len and mid_end < len(body):
        out += bytes(b ^ xor_key for b in body[mid_end:])
    return bytes(out)


def image_kind(payload):
    for magic, ext in IMAGE_MAGICS:
        if payload.startswith(magic):
            return ext
    return None


def wxgf_partitions(payload):
    """Split a WeChat HEVC container: headerLen=payload[4]; slice length precedes start code."""
    if len(payload) < 15 or payload[:4] != b"wxgf":
        raise ValueError("不是 wxgf 容器")
    header_len = payload[4]
    for pattern in (b"\x00\x00\x00\x01", b"\x00\x00\x01"):
        parts, offset = [], 0
        while True:
            idx = payload.find(pattern, header_len + offset)
            if idx < 0:
                break
            length = struct.unpack(">I", payload[idx - 4:idx])[0]
            if length <= 0 or idx + length > len(payload):
                offset = idx - header_len + 1
                continue
            parts.append((idx, length))
            offset = idx - header_len + length
        if parts:
            return header_len, parts
    raise ValueError("wxgf 容器里没有分片")


def wxgf_to_image(payload, out_base, ffmpeg=None):
    header_len, parts = wxgf_partitions(payload)
    off, size = max(parts, key=lambda item: item[1])
    exe = ffmpeg or shutil.which("ffmpeg")
    if not exe:
        raise ValueError("wxgf 图片需要 ffmpeg 才能解码")
    base = Path(out_base)
    hevc = base.with_suffix(".hevc")
    png = base.with_suffix(".png")
    base.parent.mkdir(parents=True, exist_ok=True)
    hevc.write_bytes(payload[off:off + size])
    try:
        subprocess.run([exe, "-y", "-loglevel", "error", "-f", "hevc", "-i", str(hevc),
                        "-vframes", "1", str(png)], capture_output=True, text=True, timeout=60)
    finally:
        hevc.unlink(missing_ok=True)
    if not png.exists():
        raise ValueError("ffmpeg 没有产出 wxgf 图像")
    return png


def completeness(path):
    """Bottom-third brightness stddev; a solid-colour output means a broken decrypt."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            gray = image.convert("L")
            width, height = gray.size
            crop = gray.crop((0, int(height * 0.7), width, height)).resize((100, 40))
            pixels = list(crop.getdata())
        mean = sum(pixels) / len(pixels)
        return (sum((value - mean) ** 2 for value in pixels) / len(pixels)) ** 0.5
    except Exception:
        return 0.0


def decode_dat(path, aes_key, xor_key, out_dir, ffmpeg=None):
    """Decrypt one .dat into out_dir; returns (path, kind, status, stddev)."""
    payload = decrypt_image(Path(path).read_bytes(), aes_key, xor_key)
    kind = image_kind(payload)
    if not kind:
        raise ValueError("解密后的图片类型未知")
    out = Path(out_dir) / Path(path).stem
    if kind == "wxgf":
        result = wxgf_to_image(payload, out, ffmpeg)
        kind = "png"
    else:
        result = out.with_suffix("." + kind)
        result.write_bytes(payload)
    std = completeness(result)
    return result, kind, ("ok" if std > 8 else "partial"), round(std, 1)


def load_image_key(cache_file):
    """Image key is a 16-char ASCII string (AES-128 key), not hex."""
    try:
        cfg = json.loads(Path(cache_file).read_text("utf-8"))
        raw = cfg["aes_key"]
        key = raw.encode("ascii") if isinstance(raw, str) else bytes(raw)
        if len(key) != 16:
            return None, None
        return key, int(cfg.get("xor_key", 0x37))
    except (OSError, ValueError, KeyError):
        return None, None


def save_image_key(cache_file, aes_key_hex, xor_key):
    cache = Path(cache_file)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(dict(aes_key=aes_key_hex, xor_key=int(xor_key),
                                     found_at=dt.datetime.now().isoformat(timespec="seconds")),
                                ensure_ascii=False, indent=1), encoding="utf-8")


def find_dat_sample(root):
    """Most recent V2 .dat and its first AES block, used to test candidate keys."""
    patterns = ("msg/attach/*/*/Img/*_t.dat", "msg/attach/*/*/Img/*_h.dat",
                "msg/attach/*/*/Img/*.dat", "cache/*/Message/*/Bubble/*.dat")
    candidates = []
    for pattern in patterns:
        try:
            candidates.extend(Path(root).glob(pattern))
        except OSError:
            continue
    candidates = sorted({str(p) for p in candidates}, key=lambda p: os.stat(p).st_mtime, reverse=True)
    for path in candidates[:200]:
        try:
            with open(path, "rb") as fh:
                head = fh.read(31)
        except OSError:
            continue
        if head[:6] == b"\x07\x08V2\x08\x07" and len(head) >= 31:
            return Path(path), head[15:31]
    return None, None


def xor_key_from(root):
    """Infer single-byte XOR tail key from the JPEG end marker FF D9."""
    counts = {}
    try:
        bubbles = list(Path(root).glob("cache/*/Message/*/Bubble/*.dat"))[:64]
    except OSError:
        bubbles = []
    for path in bubbles:
        try:
            size = path.stat().st_size
            with path.open("rb") as fh:
                if fh.read(6) != b"\x07\x08V2\x08\x07":
                    continue
                fh.seek(size - 2)
                a, b = fh.read(2)
        except (OSError, ValueError):
            continue
        key = a ^ 0xFF
        if key == (b ^ 0xD9):
            counts[key] = counts.get(key, 0) + 1
    return max(counts, key=counts.get) if counts else None


def dat_key_matches(aes_key, cipher_block):
    if len(cipher_block) % 16:
        return False
    try:
        head = aes_ecb_decrypt(aes_key, cipher_block)[:8]
    except Exception:
        return False
    return image_kind(head) is not None


def scan_image_key(root):
    """Read Weixin.exe memory for the 16-char ASCII image AES key.

    Returns (key_hex, xor_key) or (None, None). Tries any cached key against a fresh
    cipher block first.
    """
    sample, block = find_dat_sample(root)
    if not block:
        raise ValueError("没有找到 V2 格式的 .dat 样本（先在微信里点开几张图片）")
    if sys.platform != "win32":
        return None, None
    re16 = __import__("re").compile(rb"(?<![A-Za-z0-9])[A-Za-z0-9]{16}(?![A-Za-z0-9])")
    re32 = __import__("re").compile(rb"(?<![A-Za-z0-9])[A-Za-z0-9]{32}(?![A-Za-z0-9])")
    for pid in _pids():
        handle = _open(pid)
        if not handle:
            continue
        try:
            for _base, data in _iter_memory(handle):
                for match in re32.finditer(data):
                    full = match.group()
                    for candidate in (full[:16], full):
                        if dat_key_matches(candidate, block):
                            return candidate.decode("ascii"), xor_key_from(root)
                for match in re16.finditer(data):
                    if dat_key_matches(match.group(), block):
                        return match.group().decode("ascii"), xor_key_from(root)
        finally:
            _kernel32.CloseHandle(handle)
    return None, None
