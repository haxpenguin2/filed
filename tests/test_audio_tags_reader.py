import base64
import struct
import tempfile
import unittest
from pathlib import Path

from filed.audiotags import read_audio_tags

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20


def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def id3_text(text, encoding=3):
    codec = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}[encoding]
    return bytes([encoding]) + text.encode(codec)


def id3_frame(frame_id, body, version=4):
    size = syncsafe(len(body)) if version == 4 else struct.pack(">I", len(body))
    return frame_id.encode() + size + b"\x00\x00" + body


def id3_tag(frames, version=4, flags=0):
    body = b"".join(frames)
    return b"ID3" + bytes([version, 0, flags]) + syncsafe(len(body)) + body


def vorbis_comments(pairs, extra=b""):
    out = struct.pack("<I", 6) + b"vendor" + struct.pack("<I", len(pairs))
    for key, value in pairs:
        raw = ("%s=%s" % (key, value)).encode("utf-8") if isinstance(value, str) else key.encode() + b"=" + value
        out += struct.pack("<I", len(raw)) + raw
    return out + extra


def flac_picture(image=PNG):
    mime = b"image/png"
    return (struct.pack(">I", 3) + struct.pack(">I", len(mime)) + mime + struct.pack(">I", 0)
            + struct.pack(">IIII", 1, 1, 24, 0) + struct.pack(">I", len(image)) + image)


def ogg_page(payload, seq, header_type=0, continues=False):
    segments, rest = [], len(payload)
    while rest >= 255:
        segments.append(255)
        rest -= 255
    if not continues:
        segments.append(rest)
    return (b"OggS" + bytes([0, header_type]) + b"\x00" * 8 + b"\x01\x00\x00\x00" + struct.pack("<I", seq)
            + b"\x00\x00\x00\x00" + bytes([len(segments)]) + bytes(segments) + payload)


def mp4_box(kind, payload):
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def mp4_item(kind, flags, payload):
    return mp4_box(kind, mp4_box(b"data", b"\x00" + flags.to_bytes(3, "big") + b"\x00\x00\x00\x00" + payload))


class AudioTagReaderTests(unittest.TestCase):
    def read(self, data, cover=False):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "x.bin"
            path.write_bytes(data)
            return read_audio_tags(path, want_cover=cover)

    def test_id3v24_multi_value_artist_and_front_cover_preferred(self):
        apic_other = id3_frame("APIC", b"\x00image/png\x00\x00\x00" + b"OTHER" + PNG)
        apic_front = id3_frame("APIC", b"\x00image/png\x00\x03\x00" + PNG)
        data = id3_tag([
            id3_frame("TIT2", id3_text("Song")), id3_frame("TPE1", id3_text("A\x00B")),
            id3_frame("TALB", id3_text("Album")), id3_frame("TRCK", id3_text("4/10")),
            id3_frame("TPOS", id3_text("2/2")), id3_frame("TDRC", id3_text("2004-03-02")),
            id3_frame("TCON", id3_text("(17)")), apic_other, apic_front,
        ]) + b"\xff\xfb" * 10
        tags = self.read(data, cover=True)
        self.assertEqual((tags["title"], tags["artist"], tags["album"]), ("Song", "A, B", "Album"))
        self.assertEqual((tags["track"], tags["track_total"], tags["disc"], tags["year"]), (4, 10, 2, 2004))
        self.assertEqual(tags["genre"], "Rock")
        self.assertTrue(tags["has_cover"])
        self.assertEqual(tags["cover"], ("image/png", PNG))

    def test_cover_skipped_unless_requested_but_flagged(self):
        data = id3_tag([id3_frame("TIT2", id3_text("S")), id3_frame("APIC", b"\x00image/png\x00\x03\x00" + PNG)])
        tags = self.read(data)
        self.assertTrue(tags["has_cover"])
        self.assertNotIn("cover", tags)

    def test_id3v23_utf16_and_v22(self):
        v23 = id3_tag([id3_frame("TIT2", id3_text("Ünï", 1), 3), id3_frame("TYER", id3_text("1999", 0), 3)], version=3)
        tags = self.read(v23)
        self.assertEqual((tags["title"], tags["year"]), ("Ünï", 1999))
        body = id3_text("Old")
        v22 = b"ID3" + bytes([2, 0, 0]) + syncsafe(6 + len(body)) + b"TT2" + len(body).to_bytes(3, "big") + body
        self.assertEqual(self.read(v22)["title"], "Old")

    def test_id3_whole_tag_unsynchronisation(self):
        frame = id3_frame("TIT2", id3_text("Hi"), 3)
        raw = id3_tag([frame], version=3, flags=0x80)
        self.assertEqual(self.read(raw)["title"], "Hi")

    def test_id3v1_fallback_and_merge(self):
        tag = (b"TAG" + b"T1".ljust(30, b"\0") + b"Ar".ljust(30, b"\0") + b"Al".ljust(30, b"\0")
               + b"1985" + b"\0" * 28 + b"\0" + bytes([5]) + bytes([17]))
        tags = self.read(b"\xff\xfb" * 300 + tag)
        self.assertEqual((tags["title"], tags["artist"], tags["album"], tags["year"], tags["track"], tags["genre"]),
                         ("T1", "Ar", "Al", 1985, 5, "Rock"))

    def test_flac_comments_and_picture(self):
        comments = vorbis_comments([("TITLE", "F"), ("artist", "G"), ("TRACKNUMBER", "2/9"), ("DATE", "2001-01-01"),
                                    ("DISCNUMBER", "1")])
        data = (b"fLaC" + b"\x00" + (34).to_bytes(3, "big") + b"\x00" * 34
                + bytes([4]) + len(comments).to_bytes(3, "big") + comments
                + bytes([0x80 | 6]) + len(flac_picture()).to_bytes(3, "big") + flac_picture())
        tags = self.read(data, cover=True)
        self.assertEqual((tags["title"], tags["artist"], tags["track"], tags["track_total"], tags["disc"], tags["year"]),
                         ("F", "G", 2, 9, 1, 2001))
        self.assertEqual(tags["cover"], ("image/png", PNG))

    def test_ogg_vorbis_and_opus_with_picture_spanning_pages(self):
        picture = base64.b64encode(flac_picture(PNG + b"y" * 70000))
        comments = vorbis_comments([("TITLE", "O"), ("ALBUM", "OA"), ("METADATA_BLOCK_PICTURE", picture)])
        for head, prefix in ((b"\x01vorbis" + b"\x00" * 23, b"\x03vorbis"), (b"OpusHead" + b"\x00" * 11, b"OpusTags")):
            packet = prefix + comments
            first, second = packet[:51000], packet[51000:]
            data = (ogg_page(head, 0, 2) + ogg_page(first, 1, continues=True) + ogg_page(second, 2, 1))
            tags = self.read(data, cover=True)
            self.assertEqual((tags["title"], tags["album"]), ("O", "OA"))
            self.assertEqual(tags["cover"][0], "image/png")
            self.assertTrue(tags["cover"][1].endswith(b"y" * 70000))

    def test_mp4_ilst(self):
        items = (mp4_item(b"\xa9nam", 1, b"M") + mp4_item(b"\xa9ART", 1, b"Ar") + mp4_item(b"\xa9alb", 1, b"Al")
                 + mp4_item(b"aART", 1, b"AA") + mp4_item(b"\xa9day", 1, b"2010-10-10")
                 + mp4_item(b"trkn", 0, struct.pack(">HHHH", 0, 3, 8, 0))
                 + mp4_item(b"disk", 0, struct.pack(">HHHH", 0, 2, 2, 0))
                 + mp4_item(b"gnre", 0, struct.pack(">H", 18)) + mp4_item(b"covr", 14, PNG))
        meta = mp4_box(b"meta", b"\x00\x00\x00\x00" + mp4_box(b"ilst", items))
        data = mp4_box(b"ftyp", b"M4A \x00\x00\x00\x00") + mp4_box(b"mdat", b"z" * 500) + mp4_box(b"moov", mp4_box(b"udta", meta))
        tags = self.read(data, cover=True)
        self.assertEqual((tags["title"], tags["artist"], tags["album"], tags["albumartist"]), ("M", "Ar", "Al", "AA"))
        self.assertEqual((tags["track"], tags["track_total"], tags["disc"], tags["year"], tags["genre"]),
                         (3, 8, 2, 2010, "Rock"))
        self.assertEqual(tags["cover"], ("image/png", PNG))

    def test_garbage_and_truncated_files_never_raise(self):
        for data in (b"", b"ID3", b"ID3\x04\x00\x00\x00\x00\x7f\x7f", b"fLaC\x04\xff\xff\xff", b"OggS" + b"\x00" * 40,
                     b"\x00\x00\x00\x08ftyp", b"random bytes" * 100,
                     id3_tag([id3_frame("TIT2", id3_text("x"))])[:14]):
            tags = self.read(data, cover=True)
            self.assertIn("title", tags)
        self.assertEqual(read_audio_tags(Path("/definitely/not/here.mp3"))["title"], "")


if __name__ == "__main__":
    unittest.main()
