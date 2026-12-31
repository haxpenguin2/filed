"""Small, dependency-free readers for the tags embedded in audio files.

Supported: MP3 (ID3v2.2/2.3/2.4 and ID3v1), FLAC and Ogg Vorbis/Opus (Vorbis
comments), and MP4/M4A/AAC (iTunes ``ilst`` atoms).  ``read_audio_tags`` never
raises for a damaged or unknown file; it returns whatever could be read.
"""

import base64
import io
import re
import struct

MAX_COVER_BYTES = 12 * 1024 * 1024
MAX_TEXT_FRAME_BYTES = 256 * 1024
MAX_OGG_HEADER_BYTES = 24 * 1024 * 1024

TEXT_FIELDS = ("title", "artist", "album", "albumartist", "genre")

ID3V1_GENRES = (
    "Blues,Classic Rock,Country,Dance,Disco,Funk,Grunge,Hip-Hop,Jazz,Metal,New Age,Oldies,Other,Pop,R&B,Rap,"
    "Reggae,Rock,Techno,Industrial,Alternative,Ska,Death Metal,Pranks,Soundtrack,Euro-Techno,Ambient,Trip-Hop,"
    "Vocal,Jazz+Funk,Fusion,Trance,Classical,Instrumental,Acid,House,Game,Sound Clip,Gospel,Noise,AlternRock,"
    "Bass,Soul,Punk,Space,Meditative,Instrumental Pop,Instrumental Rock,Ethnic,Gothic,Darkwave,Techno-Industrial,"
    "Electronic,Pop-Folk,Eurodance,Dream,Southern Rock,Comedy,Cult,Gangsta,Top 40,Christian Rap,Pop/Funk,Jungle,"
    "Native American,Cabaret,New Wave,Psychadelic,Rave,Showtunes,Trailer,Lo-Fi,Tribal,Acid Punk,Acid Jazz,Polka,"
    "Retro,Musical,Rock & Roll,Hard Rock"
).split(",")


def _empty():
    return {"title": "", "artist": "", "album": "", "albumartist": "", "genre": "",
            "track": 0, "track_total": 0, "disc": 0, "year": 0, "has_cover": False}


def _clean(text):
    return " ".join(str(text or "").replace("\x00", " ").split())


def _leading_int(text):
    match = re.match(r"\s*(\d+)", str(text or ""))
    return int(match.group(1)) if match else 0


def _split_pair(text):
    """'3/12' -> (3, 12); '3' -> (3, 0)."""
    text = str(text or "")
    first, _, second = text.partition("/")
    return _leading_int(first), _leading_int(second)


def _year(text):
    match = re.search(r"(?<!\d)(\d{4})(?!\d)", str(text or ""))
    return int(match.group(1)) if match else 0


def _genre(text):
    text = _clean(text)
    match = re.match(r"^\((\d{1,3})\)\s*(.*)$", text)
    if match:
        if match.group(2):
            return match.group(2)
        index = int(match.group(1))
        return ID3V1_GENRES[index] if index < len(ID3V1_GENRES) else ""
    if text.isdigit():
        index = int(text)
        return ID3V1_GENRES[index] if index < len(ID3V1_GENRES) else ""
    return text


def _set_text(tags, name, value):
    value = _clean(value)
    if value and not tags[name]:
        tags[name] = value


# --------------------------------------------------------------------- ID3

def _decode_id3_text(encoding, data):
    try:
        if encoding == 1:
            return data.decode("utf-16")
        if encoding == 2:
            return data.decode("utf-16-be")
        if encoding == 3:
            return data.decode("utf-8")
    except UnicodeError:
        return data.decode("utf-8", "replace")
    return data.decode("latin-1")


def _id3_text_values(data):
    """Decode a text frame body into a list of non-empty strings."""
    if not data:
        return []
    encoding, body = data[0], data[1:]
    text = _decode_id3_text(encoding, body)
    if encoding in (1, 2) and text.startswith("﻿"):
        text = text[1:]
    return [_clean(part) for part in text.split("\x00") if _clean(part)]


def _id3_terminated(data, start, encoding):
    """Return (text, index after terminator) for a NUL-terminated string."""
    if encoding in (1, 2):
        index = start
        while index + 1 < len(data):
            if data[index] == 0 and data[index + 1] == 0 and (index - start) % 2 == 0:
                return _decode_id3_text(encoding, data[start:index]), index + 2
            index += 1
        return _decode_id3_text(encoding, data[start:]), len(data)
    index = data.find(b"\x00", start)
    if index < 0:
        return _decode_id3_text(encoding, data[start:]), len(data)
    return _decode_id3_text(encoding, data[start:index]), index + 1


def _id3_picture(data, version):
    """Return (picture_type, mime, image bytes) from an APIC/PIC frame body."""
    if len(data) < 6:
        return None
    encoding = data[0]
    if version == 2:
        fmt = data[1:4].decode("latin-1", "replace").upper()
        mime = "image/png" if fmt == "PNG" else "image/jpeg"
        index = 4
    else:
        mime_text, index = _id3_terminated(data, 1, 0)
        mime = mime_text.strip().lower()
    picture_type = data[index] if index < len(data) else 0
    _description, index = _id3_terminated(data, index + 1, encoding)
    image = data[index:]
    if not mime.startswith("image/"):
        mime = _sniff_image_mime(image) or "image/jpeg"
    return picture_type, mime, image


def _sniff_image_mime(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _syncsafe(raw):
    value = 0
    for byte in raw:
        value = (value << 7) | (byte & 0x7F)
    return value


def _unsync(data):
    return data.replace(b"\xff\x00", b"\xff")


ID3_V22_MAP = {"TT2": "TIT2", "TP1": "TPE1", "TAL": "TALB", "TP2": "TPE2", "TRK": "TRCK",
               "TPA": "TPOS", "TYE": "TYER", "TCO": "TCON", "PIC": "APIC"}
ID3_WANTED = {"TIT2", "TPE1", "TALB", "TPE2", "TRCK", "TPOS", "TYER", "TDRC", "TDRL", "TORY", "TCON"}


def _apply_id3_frame(tags, frame_id, data):
    values = _id3_text_values(data)
    if not values:
        return
    first = values[0]
    if frame_id == "TIT2":
        _set_text(tags, "title", first)
    elif frame_id == "TPE1":
        _set_text(tags, "artist", ", ".join(values))
    elif frame_id == "TALB":
        _set_text(tags, "album", first)
    elif frame_id == "TPE2":
        _set_text(tags, "albumartist", ", ".join(values))
    elif frame_id == "TCON":
        _set_text(tags, "genre", _genre(first))
    elif frame_id == "TRCK" and not tags["track"]:
        tags["track"], tags["track_total"] = _split_pair(first)
    elif frame_id == "TPOS" and not tags["disc"]:
        tags["disc"] = _split_pair(first)[0]
    elif frame_id in ("TDRC", "TYER", "TDRL", "TORY") and not tags["year"]:
        tags["year"] = _year(first)


def _read_id3v2(f, tags, want_cover, cover_holder):
    f.seek(0)
    header = f.read(10)
    if len(header) < 10 or header[:3] != b"ID3":
        return False
    version, flags = header[3], header[5]
    if version not in (2, 3, 4):
        return False
    size = _syncsafe(header[6:10])
    source, base, end = f, 10, 10 + size
    if flags & 0x80 and version < 4:
        # Whole-tag unsynchronisation changes sizes, so work on a decoded copy.
        raw = f.read(size)
        source = io.BytesIO(_unsync(raw))
        base, end = 0, len(source.getvalue())
    if flags & 0x40 and version >= 3:
        source.seek(base)
        ext = source.read(4)
        if len(ext) == 4:
            ext_size = _syncsafe(ext) if version == 4 else struct.unpack(">I", ext)[0] + 4
            base += max(ext_size, 0)
    position = base
    best_picture = None
    header_size = 6 if version == 2 else 10
    while position + header_size <= end:
        source.seek(position)
        frame_header = source.read(header_size)
        if len(frame_header) < header_size or frame_header[0] == 0:
            break
        if version == 2:
            frame_id = frame_header[:3].decode("latin-1", "replace")
            frame_size = int.from_bytes(frame_header[3:6], "big")
            frame_flags = 0
        else:
            frame_id = frame_header[:4].decode("latin-1", "replace")
            raw_size = frame_header[4:8]
            frame_size = _syncsafe(raw_size) if version == 4 else struct.unpack(">I", raw_size)[0]
            frame_flags = struct.unpack(">H", frame_header[8:10])[0]
        data_start = position + header_size
        position = data_start + frame_size
        if frame_size <= 0 or position > end or not re.fullmatch(r"[A-Z0-9]{3,4}", frame_id):
            if frame_size <= 0 and re.fullmatch(r"[A-Z0-9]{3,4}", frame_id):
                continue
            break
        canonical = ID3_V22_MAP.get(frame_id, frame_id) if version == 2 else frame_id
        compressed_or_encrypted = (frame_flags & 0x00C0) if version == 3 else (frame_flags & 0x000C)
        if compressed_or_encrypted:
            continue
        if canonical == "APIC":
            tags["has_cover"] = True
            if not want_cover or frame_size > MAX_COVER_BYTES:
                continue
        elif canonical not in ID3_WANTED or frame_size > MAX_TEXT_FRAME_BYTES:
            continue
        source.seek(data_start)
        data = source.read(frame_size)
        if version == 4:
            if frame_flags & 0x0001:  # data length indicator
                data = data[4:]
            if frame_flags & 0x0002:  # per-frame unsynchronisation
                data = _unsync(data)
        if canonical == "APIC":
            picture = _id3_picture(data, version)
            if picture and picture[2]:
                if best_picture is None or (picture[0] == 3 and best_picture[0] != 3):
                    best_picture = picture
            continue
        _apply_id3_frame(tags, canonical, data)
    if best_picture:
        cover_holder.append((best_picture[1], best_picture[2]))
    return True


def _read_id3v1(f, tags):
    f.seek(0, io.SEEK_END)
    length = f.tell()
    if length < 128:
        return False
    f.seek(length - 128)
    block = f.read(128)
    if block[:3] != b"TAG":
        return False

    def field(raw):
        return _clean(raw.split(b"\x00", 1)[0].decode("latin-1", "replace"))

    _set_text(tags, "title", field(block[3:33]))
    _set_text(tags, "artist", field(block[33:63]))
    _set_text(tags, "album", field(block[63:93]))
    if not tags["year"]:
        tags["year"] = _year(field(block[93:97]))
    if block[125] == 0 and block[126] != 0 and not tags["track"]:
        tags["track"] = block[126]
    if block[127] < len(ID3V1_GENRES):
        _set_text(tags, "genre", ID3V1_GENRES[block[127]])
    return True


# ---------------------------------------------------------- Vorbis comments

def _apply_vorbis_comments(tags, data, cover_holder, want_cover):
    """Parse a Vorbis-comment block (without any framing prefix)."""
    position = 0
    if len(data) < 8:
        return
    vendor_length = struct.unpack_from("<I", data, 0)[0]
    position = 4 + vendor_length
    if position + 4 > len(data):
        return
    count = struct.unpack_from("<I", data, position)[0]
    position += 4
    for _ in range(min(count, 5000)):
        if position + 4 > len(data):
            break
        length = struct.unpack_from("<I", data, position)[0]
        position += 4
        raw = data[position:position + length]
        position += length
        if b"=" not in raw:
            continue
        key, _, value = raw.partition(b"=")
        key = key.decode("ascii", "replace").upper()
        if key == "METADATA_BLOCK_PICTURE":
            tags["has_cover"] = True
            if want_cover and len(value) <= MAX_COVER_BYTES * 2:
                try:
                    picture = _parse_flac_picture(base64.b64decode(value))
                except (ValueError, struct.error):
                    picture = None
                if picture:
                    cover_holder.append(picture)
            continue
        text = value.decode("utf-8", "replace")
        if key == "TITLE":
            _set_text(tags, "title", text)
        elif key == "ARTIST":
            _set_text(tags, "artist", text)
        elif key == "ALBUM":
            _set_text(tags, "album", text)
        elif key in ("ALBUMARTIST", "ALBUM ARTIST"):
            _set_text(tags, "albumartist", text)
        elif key == "GENRE":
            _set_text(tags, "genre", text)
        elif key == "TRACKNUMBER" and not tags["track"]:
            tags["track"], total = _split_pair(text)
            tags["track_total"] = tags["track_total"] or total
        elif key == "TRACKTOTAL" and not tags["track_total"]:
            tags["track_total"] = _leading_int(text)
        elif key == "DISCNUMBER" and not tags["disc"]:
            tags["disc"] = _split_pair(text)[0]
        elif key in ("DATE", "YEAR") and not tags["year"]:
            tags["year"] = _year(text)


def _parse_flac_picture(data):
    """Return (mime, image bytes) from a FLAC PICTURE block body."""
    position = 4  # picture type
    mime_length = struct.unpack_from(">I", data, position)[0]
    position += 4
    mime = data[position:position + mime_length].decode("ascii", "replace").lower()
    position += mime_length
    description_length = struct.unpack_from(">I", data, position)[0]
    position += 4 + description_length + 16  # description, width/height/depth/colors
    image_length = struct.unpack_from(">I", data, position)[0]
    position += 4
    image = data[position:position + image_length]
    if not image:
        return None
    if not mime.startswith("image/"):
        mime = _sniff_image_mime(image) or "image/jpeg"
    return mime, image


def _read_flac(f, tags, want_cover, cover_holder):
    f.seek(0)
    if f.read(4) != b"fLaC":
        return False
    while True:
        header = f.read(4)
        if len(header) < 4:
            break
        last = bool(header[0] & 0x80)
        block_type = header[0] & 0x7F
        length = int.from_bytes(header[1:4], "big")
        if block_type == 4 and length <= MAX_OGG_HEADER_BYTES:
            _apply_vorbis_comments(tags, f.read(length), cover_holder, want_cover)
        elif block_type == 6:
            tags["has_cover"] = True
            if want_cover and length <= MAX_COVER_BYTES + 4096:
                try:
                    picture = _parse_flac_picture(f.read(length))
                except (ValueError, struct.error):
                    picture = None
                if picture:
                    cover_holder.append(picture)
            else:
                f.seek(length, io.SEEK_CUR)
        else:
            f.seek(length, io.SEEK_CUR)
        if last:
            break
    return True


# --------------------------------------------------------------------- Ogg

def _ogg_packets(f, count):
    """Yield up to ``count`` complete packets from the start of an Ogg stream."""
    packet = bytearray()
    produced = 0
    consumed = 0
    while produced < count:
        header = f.read(27)
        if len(header) < 27 or header[:4] != b"OggS":
            return
        segment_count = header[26]
        table = f.read(segment_count)
        if len(table) < segment_count:
            return
        payload = f.read(sum(table))
        consumed += 27 + segment_count + len(payload)
        if consumed > MAX_OGG_HEADER_BYTES:
            return
        offset = 0
        for lacing in table:
            packet += payload[offset:offset + lacing]
            offset += lacing
            if lacing < 255:
                yield bytes(packet)
                packet = bytearray()
                produced += 1
                if produced >= count:
                    return


def _read_ogg(f, tags, want_cover, cover_holder):
    f.seek(0)
    if f.read(4) != b"OggS":
        return False
    f.seek(0)
    for index, packet in enumerate(_ogg_packets(f, 2)):
        if index == 0:
            if not (packet.startswith(b"\x01vorbis") or packet.startswith(b"OpusHead")
                    or packet.startswith(b"\x7fFLAC")):
                return False
            if packet.startswith(b"\x7fFLAC"):
                return False
        elif packet.startswith(b"\x03vorbis"):
            _apply_vorbis_comments(tags, packet[7:], cover_holder, want_cover)
        elif packet.startswith(b"OpusTags"):
            _apply_vorbis_comments(tags, packet[8:], cover_holder, want_cover)
    return True


# --------------------------------------------------------------------- MP4

def _mp4_boxes(f, start, end):
    """Yield (type, payload_start, payload_end) for the boxes in [start, end)."""
    position = start
    while position + 8 <= end:
        f.seek(position)
        header = f.read(8)
        if len(header) < 8:
            return
        size = struct.unpack(">I", header[:4])[0]
        box_type = header[4:8]
        header_length = 8
        if size == 1:
            extended = f.read(8)
            if len(extended) < 8:
                return
            size = struct.unpack(">Q", extended)[0]
            header_length = 16
        elif size == 0:
            size = end - position
        if size < header_length:
            return
        box_end = min(position + size, end)
        yield box_type, position + header_length, box_end
        position += size


MP4_TEXT_ATOMS = {b"\xa9nam": "title", b"\xa9ART": "artist", b"\xa9alb": "album",
                  b"aART": "albumartist", b"\xa9gen": "genre"}


def _mp4_data_boxes(f, start, end):
    for box_type, payload_start, payload_end in _mp4_boxes(f, start, end):
        if box_type != b"data" or payload_end - payload_start < 8:
            continue
        f.seek(payload_start)
        head = f.read(8)
        flags = int.from_bytes(head[1:4], "big")
        yield flags, payload_start + 8, payload_end


def _read_mp4(f, tags, want_cover, cover_holder):
    f.seek(0, io.SEEK_END)
    length = f.tell()
    f.seek(4)
    if f.read(4) != b"ftyp":
        return False
    ilst = None
    for box_type, start, end in _mp4_boxes(f, 0, length):
        if box_type != b"moov":
            continue
        for sub_type, sub_start, sub_end in _mp4_boxes(f, start, end):
            if sub_type != b"udta":
                continue
            for meta_type, meta_start, meta_end in _mp4_boxes(f, sub_start, sub_end):
                if meta_type == b"meta":
                    for item_type, item_start, item_end in _mp4_boxes(f, meta_start + 4, meta_end):
                        if item_type == b"ilst":
                            ilst = (item_start, item_end)
        break
    if not ilst:
        return True
    for atom, start, end in _mp4_boxes(f, ilst[0], ilst[1]):
        for flags, data_start, data_end in _mp4_data_boxes(f, start, end):
            size = data_end - data_start
            if atom in MP4_TEXT_ATOMS:
                f.seek(data_start)
                _set_text(tags, MP4_TEXT_ATOMS[atom],
                          f.read(min(size, MAX_TEXT_FRAME_BYTES)).decode("utf-8", "replace"))
            elif atom == b"gnre" and size >= 2:
                f.seek(data_start)
                index = struct.unpack(">H", f.read(2))[0] - 1
                if 0 <= index < len(ID3V1_GENRES):
                    _set_text(tags, "genre", ID3V1_GENRES[index])
            elif atom == b"\xa9day":
                f.seek(data_start)
                if not tags["year"]:
                    tags["year"] = _year(f.read(min(size, 64)).decode("utf-8", "replace"))
            elif atom in (b"trkn", b"disk") and size >= 6:
                f.seek(data_start)
                raw = f.read(8).ljust(8, b"\x00")
                number, total = struct.unpack(">HH", raw[2:6])
                if atom == b"trkn" and not tags["track"]:
                    tags["track"], tags["track_total"] = number, total
                elif atom == b"disk" and not tags["disc"]:
                    tags["disc"] = number
            elif atom == b"covr":
                tags["has_cover"] = True
                if want_cover and size <= MAX_COVER_BYTES and not cover_holder:
                    f.seek(data_start)
                    image = f.read(size)
                    mime = {13: "image/jpeg", 14: "image/png"}.get(flags) or _sniff_image_mime(image) or "image/jpeg"
                    cover_holder.append((mime, image))
    return True


# ------------------------------------------------------------------ public

def read_audio_tags(path, want_cover=False):
    """Read embedded tags from an audio file.

    Returns a dict with title, artist, album, albumartist, genre (text), track,
    track_total, disc, year (ints, 0 when unknown) and has_cover.  With
    ``want_cover`` it also holds ``cover`` as ``(mime, bytes)`` or ``None``.
    """
    tags = _empty()
    cover_holder = []
    try:
        with open(path, "rb") as handle:
            magic = handle.read(12)
            handle.seek(0)
            if magic[:4] == b"fLaC":
                _read_flac(handle, tags, want_cover, cover_holder)
            elif magic[:4] == b"OggS":
                _read_ogg(handle, tags, want_cover, cover_holder)
            elif magic[4:8] == b"ftyp":
                _read_mp4(handle, tags, want_cover, cover_holder)
            else:
                _read_id3v2(handle, tags, want_cover, cover_holder)
                _read_id3v1(handle, tags)
    except (OSError, struct.error, ValueError, UnicodeError, IndexError, OverflowError, MemoryError):
        pass
    if want_cover:
        cover = cover_holder[0] if cover_holder else None
        # Trust the bytes, never the tag: only real raster images are ever returned
        # (an "image/svg+xml" claim could otherwise carry script).
        mime = _sniff_image_mime(cover[1]) if cover else ""
        tags["cover"] = (mime, cover[1]) if mime else None
    return tags
