from mem.text import decode, screen_rows, find_text


def enc(s: str) -> bytes:
    out = bytearray()
    for ch in s:
        if "A" <= ch <= "Z":
            out.append(0x80 + ord(ch) - ord("A"))
        elif "a" <= ch <= "z":
            out.append(0xA0 + ord(ch) - ord("a"))
        elif "0" <= ch <= "9":
            out.append(0xF6 + ord(ch) - ord("0"))
        elif ch == " ":
            out.append(0x7F)
        elif ch == ":":
            out.append(0x9C)
        else:
            raise ValueError(ch)
    return bytes(out)


def test_decode_basic_and_terminator():
    assert decode(enc("YELLOW") + b"\x50\x80") == "YELLOW"
    assert decode(enc("Seen:152")) == "Seen:152"


def test_decode_without_terminator_stop():
    assert decode(b"\x80\x50\x81", stop_at_terminator=False) == "A@B"


def test_unknown_bytes_render_as_hex():
    assert decode(b"\x01") == "<01>"


def test_screen_rows_and_find():
    tm = bytearray([0x7F] * 360)
    row = enc("SAVE")
    tm[3 * 20 + 2: 3 * 20 + 6] = row
    tm[3 * 20 + 1] = 0xED
    rows = screen_rows(bytes(tm))
    assert len(rows) == 18 and all(len(r) == 20 for r in rows)
    assert rows[3].strip() == "▶SAVE"
    assert find_text(bytes(tm), "SAVE") == (3, 2)
    assert find_text(bytes(tm), "NOPE") is None


def test_colon_and_dot_variants_decode_as_single_chars():
    # charmap.asm: "<COLON>" $6d, "<DOT>" $f2
    assert decode(bytes([0x91, 0xA0, 0xB3, 0x6D])) == "Rat:"
    assert decode(bytes([0xF7, 0xF2, 0xF8])) == "1.2"
    tm = bytearray([0x7F] * 360)
    tm[0:2] = bytes([0x6D, 0xF2])
    assert screen_rows(bytes(tm))[0].startswith(":.")
