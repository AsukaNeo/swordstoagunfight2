"""Files out of an Xbox disc image (XDVDFS), after src/xiso.c.

2048-byte sectors; "MICROSOFT*XBOX*MEDIA", then the root folder's sector and
size, at sector 32 of the game partition, which starts at one of a few
places depending on how the image was made. A folder is a tree of entries:
left, right (in 4-byte steps), sector, size, flags, name length, name.
"""
import struct

SECTOR, MAGIC = 2048, b'MICROSOFT*XBOX*MEDIA'
BASES = (0, 0xFD90, 0x30600, 0xFD90000, 0x18300000)


class Image:
    def __init__(self, path):
        self.f = open(path, 'rb')
        self.f.seek(0, 2)
        self.size = self.f.tell()
        for self.base in BASES:
            d = self.read(32 * SECTOR, SECTOR)
            if d[:20] == MAGIC and d[-20:] == MAGIC:
                break
        else:
            raise ValueError('not an Xbox disc image')
        self.files = {}         # path in lower case, with / -> (its spelling, sector, size)
        self.folder('', *struct.unpack_from('<2I', d, 20), set())

    def read(self, at, n):
        self.f.seek(self.base + at)
        return self.f.read(n)

    def folder(self, prefix, sector, size, seen):
        if not size:
            return
        if sector in seen:
            raise ValueError('the disc image is damaged: a folder holds itself')
        seen = seen | {sector}
        d = self.read(sector * SECTOR, size)
        if len(d) != size:
            raise ValueError('the disc image is damaged: folder "%s" cannot be read' % prefix)
        todo, done = [0], set()
        while todo:
            o = todo.pop()
            if o in done:
                continue
            done.add(o)
            if o + 14 > size:
                raise ValueError('the disc image is damaged: folder "%s"' % prefix)
            left, right, at, n, flags, k = struct.unpack_from('<2H2I2B', d, o)
            if left == 0xFFFF:              # an empty folder is all FF
                continue
            name = prefix + d[o + 14:o + 14 + k].decode('latin1')
            if '..' in name or '\\' in name or ':' in name:
                raise ValueError('the disc image is damaged: a file named %r' % name)
            todo += [4 * x for x in (left, right) if x]
            if flags & 0x10:
                self.folder(name + '/', at, n, seen)
            else:
                self.files[name.lower()] = name, at, n

    def copy(self, name, to):
        """One file of the image to the path `to`."""
        _, at, n = self.files[name.lower()]
        self.f.seek(self.base + at * SECTOR)
        with open(to, 'wb') as f:
            while n:
                d = self.f.read(min(n, 1 << 20))
                if not d:
                    raise ValueError('the disc image is damaged: "%s" is cut short' % name)
                f.write(d)
                n -= len(d)
