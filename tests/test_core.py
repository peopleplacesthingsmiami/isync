"""Unit tests for the pure logic in the newer modules (no device needed).
Run from the repo root: .venv/bin/python -m pytest  (needs pymobiledevice3 importable)."""
import gzip
from isync import data_export as dx
from isync import spyware


def _pb(field, blob):
    def ve(n):
        out = bytearray()
        while True:
            x = n & 0x7f; n >>= 7
            out.append(x | (0x80 if n else 0))
            if not n: break
        return bytes(out)
    return ve((field << 3) | 2) + ve(len(blob)) + blob


def test_varint_roundtrip():
    for n in (0, 1, 127, 128, 300, 16384, 2**31):
        buf = b""
        x = n
        while True:
            b = x & 0x7f; x >>= 7
            buf += bytes([b | (0x80 if x else 0)])
            if not x: break
        val, i = dx._varint(buf, 0)
        assert val == n and i == len(buf)


def test_note_text_decodes_body():
    text = "My Title\nBody line one.".encode()
    blob = gzip.compress(_pb(2, _pb(3, _pb(2, text))))  # Document=2 -> Note=3 -> noteText=2
    assert dx._note_text(blob) == "My Title\nBody line one."


def test_note_text_bad_input():
    assert dx._note_text(b"not gzip") is None


def test_safe_filename():
    assert dx._safe("A/B:c*?.txt") == "A_B_c_.txt"
    assert dx._safe("") == "note"


def test_time_conversions():
    assert dx._cocoa(0).startswith("2001-01-01")
    assert dx._unix(0).startswith("1970-01-01")
    assert dx._cocoa("bad") == ""


def test_spyware_host_and_domain_match():
    assert spyware._host("https://sub.evil.com/path?q=1") == "sub.evil.com"
    doms = {"evil.com"}
    assert spyware._dom_hit("sub.evil.com", doms)
    assert spyware._dom_hit("evil.com", doms)
    assert not spyware._dom_hit("notevil.com", doms)
    assert not spyware._dom_hit("", doms)


def test_stix_pattern_extract():
    pat = spyware._PAT
    s = "[domain-name:value = 'bad.com'] AND [process:name = 'bh']"
    found = dict(pat.findall(s))
    assert found.get("domain-name") == "bad.com"
    assert found.get("process") == "bh"
