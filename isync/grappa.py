"""Grappa .cig signer. Algorithm recovered by rustunes (MIT), independently verified against
its known-answer vectors. Standard AES/HMAC/SHA-1 only. See re/MECHANICS.md section 11."""
import hmac, hashlib
from Crypto.Cipher import AES  # pycryptodome (installed via pymobiledevice3)

HOST_REQUEST = bytes.fromhex(
    "0101111111111111111111111111111111110440"
    "bc2785e0dbf166361e07980a5ea48dba95b3b8ea265d62aefea51bb7"
    "b190e0b77126290ad39bb13fecc08c25a9561c517ac11e64905da029e61bdfd0ba22c313")
assert len(HOST_REQUEST) == 84, len(HOST_REQUEST)

_CBC_KEY = b"\x95" * 16
_WRAP    = bytes.fromhex("7776eb98ab6ce602e8e892e41ba7e915")
_KEY_XOR = bytes.fromhex("c6c7c4c5cacbc8c9cecfcccdb2b3b0b1")
_TAG_XOR = bytes.fromhex("f9fafbfcfdfefff0f1f2f3f4f5f6f7e8e9eaebec")

def _xor(a, b, c=None):
    return bytes(x ^ y ^ (c[i] if c else 0) for i, (x, y) in enumerate(zip(a, b)))

def sign(reply: bytes, operation_bytes: bytes) -> bytes:
    """21-byte .cig for the exact serialized operation bytes and this session's 83-byte reply."""
    if len(reply) != 83 or reply[0] != 1 or reply[1] != 1 or reply[18] != 0x40:
        raise ValueError("unexpected Grappa reply envelope (want 83 bytes, prefix 01 01, byte18=0x40)")
    if not (1 <= len(operation_bytes) <= 4 * 1024 * 1024):
        raise ValueError("operation length must be 1 byte .. 4 MiB")
    d = AES.new(_CBC_KEY, AES.MODE_CBC, reply[2:18]).decrypt(reply[19:83])  # 64 bytes
    k = AES.new(_WRAP, AES.MODE_ECB).encrypt(_xor(d[1:17], d[39:55], _KEY_XOR))
    tag = hmac.new(k, operation_bytes, hashlib.sha1).digest()
    return b"\x01" + _xor(tag, d[18:38], _TAG_XOR)
