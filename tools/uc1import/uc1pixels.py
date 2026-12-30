"""pixels.py - decode texture data to RGBA, write PNG and DDS. Needs numpy."""
import struct, zlib
import numpy as np

def png(path, rgba):
    h, w = rgba.shape[:2]
    raw = b"".join(b"\0" + rgba[y].tobytes() for y in range(h))
    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))

def dds(path, w, h, fourcc, data, mips):
    """A DXT DDS (fourcc b'DXT1', b'DXT3', b'DXT5') holding every mip."""
    linear = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (8 if fourcc == b"DXT1" else 16)
    hdr = struct.pack("<4sIIIIIII44x", b"DDS ", 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000,
                      h, w, linear, 0, mips)
    pf = struct.pack("<II4s20x", 32, 0x4, fourcc)
    caps = struct.pack("<IIII4x", 0x1000 | 0x400000 | 0x8, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(hdr + pf + caps + data)

def _rgb565(c):
    r = ((c >> 11) & 31).astype(np.uint32); g = ((c >> 5) & 63).astype(np.uint32); b = (c & 31).astype(np.uint32)
    return np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], -1)

def _dxt_color(blk, w, h, dxt1):
    """blk: (n, 8) color blocks. Returns (h, w, 4) uint8."""
    c0 = blk[:, 0].astype(np.uint16) | (blk[:, 1].astype(np.uint16) << 8)
    c1 = blk[:, 2].astype(np.uint16) | (blk[:, 3].astype(np.uint16) << 8)
    p0, p1 = _rgb565(c0), _rgb565(c1)
    four = (c0 > c1) | (not dxt1)
    pal = np.zeros((len(blk), 4, 4), np.uint32)
    pal[:, 0, :3], pal[:, 1, :3] = p0, p1
    pal[:, :, 3] = 255
    pal[:, 2, :3] = np.where(four[:, None], (2 * p0 + p1) // 3, (p0 + p1) // 2)
    pal[:, 3, :3] = np.where(four[:, None], (p0 + 2 * p1) // 3, 0)
    if dxt1:
        pal[:, 3, 3] = np.where(four, 255, 0)
    bits = blk[:, 4:8].astype(np.uint32)
    idx = bits[:, 0] | (bits[:, 1] << 8) | (bits[:, 2] << 16) | (bits[:, 3] << 24)
    sel = np.stack([(idx >> (2 * k)) & 3 for k in range(16)], 1)          # (n,16)
    px = np.take_along_axis(pal, sel[:, :, None].repeat(4, 2).astype(np.int64), 1)  # (n,16,4)
    return px

def _assemble(px, w, h):
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    img = px.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return img[:h, :w].astype(np.uint8)

def dxt(data, w, h, kind):
    """kind 1, 3 or 5."""
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    bs = 8 if kind == 1 else 16
    a = np.frombuffer(data, np.uint8, bw * bh * bs).reshape(-1, bs)
    if kind == 1:
        return _assemble(_dxt_color(a, w, h, True), w, h)
    px = _dxt_color(a[:, 8:], w, h, False)
    if kind == 3:
        al = a[:, :8]
        nib = np.stack([(al[:, k // 2] >> (4 * (k & 1))) & 15 for k in range(16)], 1).astype(np.uint32)
        px[:, :, 3] = nib * 17
    else:
        a0, a1 = a[:, 0].astype(np.int32), a[:, 1].astype(np.int32)
        bits = np.zeros(len(a), np.uint64)
        for k in range(6):
            bits |= a[:, 2 + k].astype(np.uint64) << np.uint64(8 * k)
        sel = np.stack([(bits >> np.uint64(3 * k)) & np.uint64(7) for k in range(16)], 1).astype(np.int32)
        pal = np.zeros((len(a), 8), np.int32)
        pal[:, 0], pal[:, 1] = a0, a1
        big = a0 > a1
        for k in range(1, 7):
            pal[:, 1 + k] = np.where(big, ((7 - k) * a0 + k * a1) // 7, 0)
        for k in range(1, 5):
            pal[:, 1 + k] = np.where(big, pal[:, 1 + k], ((5 - k) * a0 + k * a1) // 5)
        pal[:, 6] = np.where(big, pal[:, 6], 0)
        pal[:, 7] = np.where(big, pal[:, 7], 255)
        px[:, :, 3] = np.take_along_axis(pal, sel, 1)
    return _assemble(px, w, h)

def unswizzle(a, w, h):
    """Xbox swizzle (Morton order, x in the low bit) to linear. a: (w*h, ...)"""
    xs, ys = np.meshgrid(np.arange(w), np.arange(h))
    off = np.zeros((h, w), np.int64)
    bit, xb, yb = 0, 1, 1
    while xb < w or yb < h:
        if xb < w:
            off |= ((xs & xb) != 0).astype(np.int64) << bit; bit += 1; xb <<= 1
        if yb < h:
            off |= ((ys & yb) != 0).astype(np.int64) << bit; bit += 1; yb <<= 1
    return a[off.reshape(-1)].reshape((h, w) + a.shape[1:])

def bgra8(data, w, h, swizzled):
    a = np.frombuffer(data, np.uint8, w * h * 4).reshape(-1, 4)
    a = unswizzle(a, w, h) if swizzled else a.reshape(h, w, 4)
    return a[..., [2, 1, 0, 3]].copy()

def x8(data, w, h, swizzled):
    out = bgra8(data, w, h, swizzled); out[..., 3] = 255; return out

def l8(data, w, h, swizzled):
    a = np.frombuffer(data, np.uint8, w * h)
    a = unswizzle(a, w, h) if swizzled else a.reshape(h, w)
    return np.stack([a, a, a, np.full_like(a, 255)], -1)

def g16(data, w, h, swizzled):
    a = np.frombuffer(data, "<u2", w * h)
    a = unswizzle(a, w, h) if swizzled else a.reshape(h, w)
    v = (a >> 8).astype(np.uint8)
    return np.stack([v, v, v, np.full_like(v, 255)], -1)

def r16(data, w, h, swizzled, kind):
    a = np.frombuffer(data, "<u2", w * h).astype(np.uint32)
    a = unswizzle(a, w, h) if swizzled else a.reshape(h, w)
    if kind == "565":
        return np.concatenate([_rgb565(a), np.full(a.shape + (1,), 255, np.uint32)], -1).astype(np.uint8)
    if kind == "1555":
        r, g, b, al = (a >> 10) & 31, (a >> 5) & 31, a & 31, np.where(a >> 15, 255, 0)
        return np.stack([(r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2), al], -1).astype(np.uint8)
    r, g, b, al = (a >> 8) & 15, (a >> 4) & 15, a & 15, a >> 12   # 4444
    return np.stack([r * 17, g * 17, b * 17, al * 17], -1).astype(np.uint8)

def p8(data, w, h, swizzled, pal):
    a = np.frombuffer(data, np.uint8, w * h)
    a = unswizzle(a, w, h) if swizzled else a.reshape(h, w)
    return pal[a]

def mip_bytes(fmt, w, h):
    """Bytes in one mip of an Unreal texture format."""
    if fmt == 3: return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 8
    if fmt in (7, 8): return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 16
    return w * h * {0: 1, 1: 4, 2: 2, 4: 3, 5: 4, 9: 1, 10: 2}.get(fmt, 4)
