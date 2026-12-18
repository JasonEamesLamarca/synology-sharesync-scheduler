"""Generate the package icons (stdlib only): blue rounded square with a pause/clock mark."""
import os
import struct
import sys
import zlib


def png(size):
    rows = []
    r = size * 0.22
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            # rounded square mask
            cx = min(max(x + 0.5, r), size - r)
            cy = min(max(y + 0.5, r), size - r)
            inside = (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r
            if not inside:
                row += bytes([0, 0, 0, 0])
                continue
            # two white pause bars
            u, v = (x + 0.5) / size, (y + 0.5) / size
            bar = 0.28 <= v <= 0.72 and (0.30 <= u <= 0.44 or 0.56 <= u <= 0.70)
            row += bytes([255, 255, 255, 255]) if bar else bytes([10, 111, 214, 255])
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def main(out):
    for s in (16, 24, 32, 48, 64, 72, 256):
        with open(os.path.join(out, "ui", "images", f"icon_{s}.png"), "wb") as f:
            f.write(png(s))
    with open(os.path.join(out, "PACKAGE_ICON.PNG"), "wb") as f:
        f.write(png(64))
    with open(os.path.join(out, "PACKAGE_ICON_256.PNG"), "wb") as f:
        f.write(png(256))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "package")
