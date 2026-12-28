"""UC1's background sounds for the host map.

UC2 plays an AmbientSound actor's cue from the map's own XACT files,
Sounds\\A_AcidRain.xsb (cues) and .xwb (waves). Its background cues are given
UC1's recordings, volumes, pitches and distances, and its AmbientSound actors
UC1's places; the lifts' cues stay. Both games' waves are read from the
player's own copies.

Xbox ADPCM: blocks of 36 bytes, a start sample, a step index and 64 nibbles
(63 used), 64 samples."""
import json
import math
import os
import struct

import numpy as np

STEPS = np.array([
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
    107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
    876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428,
    4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350,
    22385, 24623, 27086, 29794, 32767], np.int64)
MOVE = np.array([-1, -1, -1, -1, 2, 4, 6, 8] * 2, np.int64)
RATE = 22050
FORMAT = 0xac445                # ADPCM, mono, 22050 Hz: all of the host's waves


def _step(nib, pred, idx):
    s = STEPS[idx]
    d = (s >> 3) + np.where(nib & 1, s >> 2, 0) + np.where(nib & 2, s >> 1, 0) + np.where(nib & 4, s, 0)
    return np.clip(pred + np.where(nib & 8, -d, d), -32768, 32767), np.clip(idx + MOVE[nib], 0, 88)


def decode(b):
    b = np.frombuffer(b[:len(b) // 36 * 36], np.uint8).reshape(-1, 36)
    pred = b[:, :2].copy().view('<i2')[:, 0].astype(np.int64)
    idx = np.clip(b[:, 2].astype(np.int64), 0, 88)
    nib = np.stack([b[:, 4:] & 15, b[:, 4:] >> 4], 2).reshape(len(b), 64).astype(np.int64)
    out = np.empty((len(b), 64), np.int64)
    out[:, 0] = pred
    for i in range(63):
        pred, idx = _step(nib[:, i], pred, idx)
        out[:, i + 1] = pred
    return out.reshape(-1)


def encode(x):
    """Each block on its own, from the start index that fits it best."""
    x = np.asarray(x, np.int64).reshape(-1, 64)
    best, keep = np.full(len(x), np.inf), np.zeros((len(x), 65), np.int64)
    for start in range(0, 89, 2):
        pred, idx = x[:, 0], np.full(len(x), start, np.int64)
        err, nibs = np.zeros(len(x)), []
        for i in range(1, 65):
            want = x[:, min(i, 63)]
            d, s = want - pred, STEPS[idx]
            nib = np.minimum(7, (np.abs(d) * 4 + s // 2) // np.maximum(s, 1)) | np.where(d < 0, 8, 0)
            pred, idx = _step(nib, pred, idx)
            nibs.append(nib)
            if i < 64:
                err += (pred - want) ** 2.0
        k = err < best
        best[k] = err[k]
        keep[k, 0] = start
        keep[k, 1:] = np.stack(nibs, 1)[k]
    out = np.zeros((len(x), 36), np.uint8)
    out[:, :2] = x[:, :1].astype('<i2').view(np.uint8).reshape(-1, 2)
    out[:, 2] = keep[:, 0]
    out[:, 4:] = keep[:, 1::2] | keep[:, 2::2] << 4
    return out.tobytes()


class Uc1Sounds:
    """UC1's sound names (Everything.xsb) and its wave banks."""
    def __init__(self, game):
        self.dir = os.path.join(game, 'Sounds')
        b = self.b = open(os.path.join(self.dir, 'Everything.xsb'), 'rb').read()
        if b[:4] != b'SDBK' or b[4] != 5:
            raise ValueError('Everything.xsb is not the cue file expected')
        text = struct.unpack('<I', b[8:12])[0]
        count, banks = struct.unpack('<H', b[20:22])[0], struct.unpack('<H', b[30:32])[0]
        at = lambda o: b[o:b.index(b'\0', o)].decode('latin1')
        self.banks = [at(text + 16 * k) for k in range(banks)]
        self.sounds = 48 + 16 * count
        self.names = {}
        for k in range(count):
            _, sound, name = struct.unpack('<HHI', b[48 + 16 * k:56 + 16 * k])
            self.names[at(name).upper()] = sound
        # (the maps leave out some groups: OutdoorAmbience.rain5 for
        # OutdoorAmbience.BThunder.rain5)
        for n, sound in list(self.names.items()):
            self.names.setdefault(n.split('.')[0] + '.' + n.split('.')[-1], sound)

    def wave(self, name):
        """(samples at RATE, or None; ADPCM bytes ready for the host, or None)"""
        o = self.sounds + 20 * self.names[name.upper()]
        num, bank = struct.unpack('<HH', self.b[o:o + 4])
        if not self.b[o + 11] & 8:              # by way of a track and its first event
            t = struct.unpack('<I', self.b[o:o + 4])[0]
            e = struct.unpack('<I', self.b[t:t + 4])[0] >> 8
            num, bank = struct.unpack('<HH', self.b[e + 8:e + 12])
        with open(os.path.join(self.dir, self.banks[bank] + '.xwb'), 'rb') as f:
            h = f.read(0x4000)
            seg = [struct.unpack('<2I', h[8 + 8 * k:16 + 8 * k]) for k in range(4)]
            size = struct.unpack('<I', h[seg[0][0] + 24:seg[0][0] + 28])[0]
            e = seg[1][0] + num * size
            _, fmt, off, n = struct.unpack('<4I', h[e:e + 16])
            f.seek(seg[3][0] + off)
            data = f.read(n)
        codec, channels, rate = fmt & 3, fmt >> 2 & 7, fmt >> 5 & 0x3ffff
        if channels != 1 or codec > 1:
            raise ValueError('%s: format %x' % (name, fmt))
        if fmt & 0x7fffff == FORMAT:
            return None, data[:len(data) // 36 * 36]
        if codec:
            x = decode(data)
        elif fmt >> 31:
            x = np.frombuffer(data[:len(data) // 2 * 2], '<i2').astype(np.int64)
        else:
            x = (np.frombuffer(data, np.uint8).astype(np.int64) - 128) * 256
        # to the host's rate and a whole number of blocks, end joined to start
        n = max(1, round(len(x) * RATE / rate / 64)) * 64
        x = np.interp(np.arange(n) * len(x) / n, np.arange(len(x) + 1), np.append(x, x[0]))
        return np.round(x).astype(np.int64), None

    def adpcm(self, name):
        x, b = self.wave(name)
        return b if b is not None else encode(x)


def crc(d):
    c = 0xffff
    for v in d:
        c ^= v
        for _ in range(8):
            c = (c >> 1) ^ 0x8408 if c & 1 else c >> 1
    return c ^ 0xffff


def name_hash(s, size):
    h = 0
    for c in s.encode('latin1'):
        h = (h * 3 + (h >> 1) + c) & 0xffffffff
    return h % size


def read_bank(xsb, xwb):
    """UC2's cue file (SDBK 11) and wave bank (WBND 3, compact entries):
    {cue: (20-byte sound entry, 40-byte 3D settings, wave bytes, its track's
    events: how many, their bytes, where in them the wave's number is)}.
    An event is a time in ms, a byte count, a kind, two bytes, and that many."""
    b, w = xsb, xwb
    if b[4] != 11 or struct.unpack('<I', w[4:8])[0] != 3 or crc(b[8:]) != struct.unpack('<H', b[6:8])[0]:
        raise ValueError('the host map\'s sound files are not the kind expected')
    seg = [struct.unpack('<2I', w[8 + 8 * k:16 + 8 * k]) for k in range(4)]
    count = struct.unpack('<I', w[seg[0][0] + 4:seg[0][0] + 8])[0]
    ent = struct.unpack('<%dI' % count, w[seg[1][0]:seg[1][0] + 4 * count])
    waves = []
    for i, e in enumerate(ent):
        end = (ent[i + 1] & 0x1fffff) * 512 if i + 1 < count else seg[3][1]
        waves.append(w[seg[3][0] + (e & 0x1fffff) * 512:seg[3][0] + end - (e >> 21)])
    d3 = struct.unpack('<I', b[16:20])[0]
    cues = struct.unpack('<H', b[28:30])[0]
    out = {}
    for k in range(cues):
        _, s, o = struct.unpack('<HHI', b[56 + 20 * k:64 + 20 * k])
        e = b[56 + 20 * (cues + s):76 + 20 * (cues + s)]
        num = struct.unpack('<H', e[:2])[0]
        track = (1, PLAY + bytes(4), 8)
        if not e[11] & 8:
            t = struct.unpack('<I', e[:4])[0]
            ev = struct.unpack('<I', b[t:t + 4])[0]
            o1, plays = ev >> 8, []
            for _ in range(ev & 0xff):
                if b[o1 + 4:o1 + 6] == PLAY[4:6]:
                    plays.append(o1 - (ev >> 8) + 8)
                o1 += 8 + b[o1 + 4]
            if len(plays) != 1:
                raise ValueError('a host cue plays %d waves' % len(plays))
            track = (ev & 0xff, b[ev >> 8:o1], plays[0])
            num = struct.unpack('<H', track[1][plays[0]:plays[0] + 2])[0]
        out[b[o:b.index(b'\0', o)].decode('latin1')] = (e, b[d3 + 40 * e[12]:d3 + 40 * e[12] + 40], waves[num],
                                                           track)
    return out


PLAY = bytes.fromhex('000000000400ffff')            # at 0 ms, play a wave (then its number and bank)


def write_bank(xsb, xwb, cues):
    """The two files again, holding only `cues` (as read_bank gives them)."""
    bank = xsb[40:56]
    data, ent, nums = b'', [], {}
    for _, _, wave, _ in cues.values():
        if wave not in nums:
            nums[wave] = len(ent)
            pad = -len(wave) % 512
            ent.append(len(data) // 512 | pad << 21)
            data += wave + bytes(pad)
    head = bytearray(xwb[:40])
    o = struct.unpack('<I', xwb[8:12])[0]
    info = bytearray(xwb[o:o + 40])
    struct.pack_into('<I', info, 4, len(ent))
    start = -(-(80 + 4 * len(ent)) // 512) * 512
    struct.pack_into('<8I', head, 8, 40, 40, 80, 4 * len(ent), 0, 0, start, len(data))
    w = bytes(head) + bytes(info) + struct.pack('<%dI' % len(ent), *ent)
    w += bytes(start - len(w)) + data

    n = len(cues)
    text_at = 56 + 40 * n
    text, at = bytes(bank), []
    for name in cues:
        at.append(text_at + len(text))
        text += name.encode('latin1') + b'\0'
    text += bytes(-len(text) % 4)
    d3 = text_at + len(text)
    tracks = d3 + 40 * n
    events = tracks + 4 * n
    end = events + sum(len(c[3][1]) for c in cues.values())
    head = bytearray(xsb[:56])
    struct.pack_into('<4I', head, 8, text_at, tracks, d3, end)
    struct.pack_into('<3H', head, 26, n, n, n)
    a = s = t = v = g = b''
    for k, (name, (e, d, wave, (count, ev, play))) in enumerate(cues.items()):
        a += struct.pack('<HHIIHHI', 0, k, at[k], 0xffffffff, 0, name_hash(name, n), 0x07ffffff)
        e = bytearray(e)
        struct.pack_into('<I', e, 0, nums[wave] if e[11] & 8 else tracks + 4 * k)
        e[12] = k
        s += bytes(e)
        g += d
        t += struct.pack('<I', count | (events + len(v)) << 8)
        v += ev[:play] + struct.pack('<H', nums[wave]) + ev[play + 2:]
    b = bytearray(bytes(head) + a + s + text + g + t + v)
    struct.pack_into('<H', b, 6, crc(b[8:]))
    return bytes(b), w


def places(dump, uc1_map):
    """[(sound, where, radius, volume, pitch)] of the map's background sounds."""
    out = []
    with open(os.path.join(dump, 'properties.jsonl'), encoding='utf-8') as f:
        for line in f:
            if '"AmbientSound": "' not in line:
                continue
            r = json.loads(line)['props']
            l = r['Location']
            if r.get('SoundVolume', 0) and r.get('SoundPitch', 0) and r.get('SoundRadius', 0):
                out.append((r['AmbientSound'], (l['X'], l['Y'], l['Z']), r['SoundRadius'],
                            r['SoundVolume'], r['SoundPitch']))
    return out


def cue(like, wave, radius, volume, pitch):
    """A host cue's settings with UC1's: its level is 10 log10 of the volume
    over 255 (UC2 counts it in 0.16 dB), its pitch over 64 a speed (4096 an
    octave), and its radius the distance the level starts to fall at."""
    e, d = bytearray(like[0]), bytearray(like[1])
    e[4] = min(255, round(-1000 * math.log10(volume / 255) / 16))
    struct.pack_into('<h', e, 6, round(4096 * math.log2(pitch / 64)))
    struct.pack_into('<f', d, 8, radius)
    struct.pack_into('<f', d, 20, 1.0)
    return bytes(e), bytes(d), wave, (1, PLAY + bytes(4), 8)
