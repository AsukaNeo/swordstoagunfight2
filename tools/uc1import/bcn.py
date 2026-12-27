"""DXT1/DXT5 blocks of an image, in numpy. (Pillow's encoder reads out of
bounds on some pictures: UCBarrensArchitecture.Skins.pillar01mt took Python
down with it.)"""
import numpy as np


def _pack565(c):
    q = np.rint(np.clip(c, 0, 255) * (31, 63, 31) / 255.0).astype(np.int64)
    return q[:, 0] << 11 | q[:, 1] << 5 | q[:, 2]


def _unpack565(v):
    r, g, b = v >> 11, v >> 5 & 63, v & 31
    return np.stack([r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2], 1).astype(np.float64)


def _fit(px, a, b):
    """Indices and squared error of each block for end colours a, b (565)."""
    hi, lo = np.maximum(a, b), np.minimum(a, b)          # hi > lo: four colours
    A, B = _unpack565(hi), _unpack565(lo)
    pal = np.stack([A, B, (2 * A + B) / 3, (A + 2 * B) / 3], 1)
    d = ((px[:, :, None] - pal[:, None]) ** 2).sum(3)
    i = d.argmin(2)
    i[hi == lo] = 0
    return hi, lo, i, np.take_along_axis(d, i[..., None], 2)[..., 0].sum(1)


def color_blocks(px):
    """(n, 16, 3) pixels to (n, 8) bytes."""
    px = px.astype(np.float64)
    mean = px.mean(1, keepdims=True)
    c = px - mean
    cov = np.einsum('nij,nik->njk', c, c)
    ax = np.linalg.eigh(cov)[1][:, :, 2]
    t = np.einsum('nij,nj->ni', c, ax)
    best = None
    for inset in (0.0, 1 / 16.0):
        lo, hi = t.min(1), t.max(1)
        w = (hi - lo) * inset
        a = _pack565(mean[:, 0] + (hi - w)[:, None] * ax)
        b = _pack565(mean[:, 0] + (lo + w)[:, None] * ax)
        for _ in range(4):
            r = _fit(px, a, b)
            if best is None:
                best = [x.copy() for x in r]
            else:
                m = r[3] < best[3]
                for x, y in zip(best, r):
                    x[m] = y[m]
            # the end colours that fit those indices best
            w1 = np.array([1.0, 0.0, 2 / 3, 1 / 3])[r[2]]
            w2 = 1 - w1
            aa, bb, ab = (w1 * w1).sum(1), (w2 * w2).sum(1), (w1 * w2).sum(1)
            pa, pb = (w1[..., None] * px).sum(1), (w2[..., None] * px).sum(1)
            det = aa * bb - ab * ab
            ok = np.abs(det) > 1e-6
            det = np.where(ok, det, 1.0)[:, None]
            na = (pa * bb[:, None] - pb * ab[:, None]) / det
            nb = (pb * aa[:, None] - pa * ab[:, None]) / det
            a = np.where(ok, _pack565(na), r[0])
            b = np.where(ok, _pack565(nb), r[1])
    hi, lo, i, _ = best
    bits = (i.astype(np.uint64) << (2 * np.arange(16, dtype=np.uint64))).sum(1).astype('<u4')
    out = np.empty((len(px), 8), np.uint8)
    out[:, 0:2] = hi.astype('<u2').view(np.uint8).reshape(-1, 2)
    out[:, 2:4] = lo.astype('<u2').view(np.uint8).reshape(-1, 2)
    out[:, 4:] = bits.view(np.uint8).reshape(-1, 4)
    return out


def alpha_blocks(al):
    """(n, 16) alphas to (n, 8) bytes: eight levels between the ends."""
    al = al.astype(np.float64)
    hi, lo = al.max(1), al.min(1)
    k = np.arange(8)
    w = np.where(k == 0, 1.0, np.where(k == 1, 0.0, (8 - k) / 7.0))
    pal = hi[:, None] * w + lo[:, None] * (1 - w)
    i = np.abs(al[:, :, None] - pal[:, None]).argmin(2)
    i[hi == lo] = 0
    bits = (i.astype(np.uint64) << (3 * np.arange(16, dtype=np.uint64))).sum(1).astype('<u8')
    out = np.empty((len(al), 8), np.uint8)
    out[:, 0], out[:, 1] = hi, lo
    out[:, 2:] = bits.view(np.uint8).reshape(-1, 8)[:, :6]
    return out


def encode(im):
    """The blocks of a PIL image: RGB as DXT1, RGBA as DXT5."""
    p = np.asarray(im)
    h, w = p.shape[:2]
    p = np.pad(p, ((0, -h % 4), (0, -w % 4), (0, 0)), 'edge')
    H, W, n = p.shape
    b = p.reshape(H // 4, 4, W // 4, 4, n).swapaxes(1, 2).reshape(-1, 16, n)
    c = color_blocks(b[..., :3])
    return (np.concatenate([alpha_blocks(b[..., 3]), c], 1) if n == 4 else c).tobytes()


def dds_header(w, h, mips, alpha):
    import struct
    fourcc = b'DXT5' if alpha else b'DXT1'
    size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * (16 if alpha else 8)
    return (b'DDS ' + struct.pack('<7I44x', 124, 0xA1007, h, w, size, 0, mips)
            + struct.pack('<2I4s5I', 32, 4, fourcc, 0, 0, 0, 0, 0)
            + struct.pack('<5I', 0x401008, 0, 0, 0, 0))
