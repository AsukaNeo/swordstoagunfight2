"""A UC1 map's level geometry as world-space triangles grouped by texture,
from the UC1 recomp's dump (dump\\maps\\<map>\\out):

  level\\<map>\\bsp.obj     the BSP polygons, one usemtl a material
  level\\<map>\\actors.json  every actor; StaticMeshActors place the meshes
  staticmeshes.json, staticmeshes\\*.obj   the meshes, g/usemtl sectionN
  materials.json            each material's base_texture
  textures.json, textures\\*.dds

  python uc1level.py <dump out dir> <map>     prints the groups

Transforms follow UE2: local -> minus PrePivot -> scale (DrawScale *
DrawScale3D) -> FRotationMatrix(Rotation) -> plus Location.
"""
import hashlib
import json
import math
import os
import sys

import bcn
import uc2mesh


def short(tex):
    """A file name for a texture of the cache. Two textures' names in one made
    paths longer than Windows takes (260) in a game folder of usual depth."""
    return hashlib.sha1(tex.encode()).hexdigest()[:16]


def rotation(r):
    k = math.pi / 32768
    p, y, ro = r.get('Pitch', 0) * k, r.get('Yaw', 0) * k, r.get('Roll', 0) * k
    sp, cp, sy, cy, sr, cr = (math.sin(p), math.cos(p), math.sin(y), math.cos(y),
                              math.sin(ro), math.cos(ro))
    return ((cp * cy, cp * sy, sp),
            (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp),
            (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp))


def vec(d, default=0.0):
    return tuple(d.get(c, default) for c in 'XYZ') if d else (default,) * 3


# What a reflection adds, as light on the texture under it (UC2's meshes get no
# reflections). Fitted to UC1's pixels: 1344 of them on Flux2's cave walls.
SHEEN = {'XceptOne.Flux2.OutSideCubemapA': 0.134}


# The colour DM-Flux2's builder gave the shell behind its finished meshes: 20000
# triangles once split for light, and never in view
SHELL = {'UCGeneric.SolidColours.Blue'}


# more actors that are part of the scenery: cloth and rivers that wave in UC1
# (still here), and the arenas' monitors
LAMP = 320        # a mesh this big round a light's glow is no lamp
DECOR = ('xProcMesh', 'xMonitorA', 'xMonitorB', 'xMonitorC', 'xDOMMonitorA', 'xDOMMonitorB')


class Level:
    def __init__(self, out, m):
        self.out, self.m = out, m
        self.mats = {x['name']: x for x in json.load(open(os.path.join(out, 'materials.json')))}
        self.texs = {x['path']: x for x in json.load(open(os.path.join(out, 'textures.json')))}
        self.meshes = {x['path']: x for x in json.load(open(os.path.join(out, 'staticmeshes.json')))}
        self.groups = {}           # texture path -> (verts, tris)
        # The longest edge a BSP triangle keeps (0: no splitting). Whole, a
        # floor's few corners stood in the walls' shadow and all of it drew
        # black. 256 adds 3,000 to 10,000 triangles a map, at no cost seen.
        self.edge = float(os.environ.get('UC1_EDGE', '256')) or float('inf')
        self.missing = {}
        self.sheens = {}
        self.clear = {}            # textures drawn with their alpha: 'mask' or 'alpha'
        self.clear_textures()
        self.walls = []            # triangles that block but do not draw
        self.shell = []            # those of them that cast shadows
        self.zones()
        self.field = self.playfield()

    def clear_textures(self):
        """Textures whose own flags make them see-through on meshes (UC1
        draws them solid on BSP)."""
        with open(os.path.join(self.out, 'properties.jsonl'), encoding='utf8') as fh:
            for line in fh:
                if '"bAlphaTexture": true' in line or '"bMasked": true' in line:
                    r = json.loads(line)
                    self.clear[r['name']] = 'mask' if r['props'].get('bMasked') else 'alpha'

    def masked(self, tex):
        """A masked texture's own entry, its alpha all or nothing."""
        name = tex + '@mask'
        if name not in self.texs:
            from PIL import Image
            import tempfile
            im = Image.open(os.path.join(self.out, self.texs[tex]['png'])).convert('RGBA')
            im.putalpha(im.getchannel('A').point(lambda a: 255 if a >= 128 else 0))
            path = os.path.join(tempfile.mkdtemp(prefix='uc1mask'), 'mask.png')
            im.save(path)
            self.texs[name] = dict(self.texs[tex], png=path, dds=None, format='DXT5')
        return name

    def baked(self, tex, what, make):
        """A picture made from tex's (make: RGBA in, picture out), as an
        entry of its own named tex~what (no @: it can still go on a sheet)."""
        name = '%s~%s' % (tex, what)
        if name not in self.texs:
            from PIL import Image
            import tempfile
            path = os.path.join(tempfile.mkdtemp(prefix='uc1bake'), 'baked.png')
            im = make(Image.open(os.path.join(self.out, self.texs[tex]['png'])).convert('RGBA'))
            im.save(path)
            self.texs[name] = dict(self.texs[tex], png=path, dds=None, format='DXT5', w=im.size[0], h=im.size[1])
        return name

    def playfield(self):
        """The box round every place a player starts or walks, or None."""
        path = os.path.join(self.out, 'level', self.m, 'actors.json')
        if not os.path.exists(path):
            return None
        at = [a['Location'] for a in json.load(open(path)) if a.get('Location')
              and a['cls'] in ('PlayerStart', 'PathNode', 'InventorySpot', 'JumpPad')]
        return [(min(l[k] for l in at), max(l[k] for l in at)) for k in 'XYZ'] if at else None

    def zones(self):
        """The map's zones: their ambient light, the fog of the one most of
        its meshes stand in, and where its sky is."""
        acts = json.load(open(os.path.join(self.out, 'level', self.m, 'actors.json')))
        infos = {}
        with open(os.path.join(self.out, 'properties.jsonl'), encoding='utf8') as fh:
            for line in fh:
                if 'ZoneInfo' in line or 'LevelInfo' in line:
                    r = json.loads(line)
                    if r['class'] in ('ZoneInfo', 'SkyZoneInfo', 'LevelInfo'):
                        infos[r['name']] = r['props']
        self.ambient = {n: light_colour(q.get('AmbientHue') or 0, q.get('AmbientSaturation') or 0,
                                        q.get('AmbientBrightness') or 0) for n, q in infos.items()}
        zone = lambda a: (a.get('Region') or {}).get('Zone')
        here = [zone(a) for a in acts if a['cls'] == 'StaticMeshActor' and zone(a) in infos
                and 'SkyZoneInfo' not in zone(a)]
        # (a mesh with its origin in solid space is in no zone but the LevelInfo's)
        here = [z for z in here if 'LevelInfo' not in z] or here
        self.zone = infos.get(max(sorted(set(here)), key=here.count)) if here else None
        s = next((a for a in acts if a['cls'] == 'SkyZoneInfo' and a.get('Location')), None)
        self.sky = vec(s['Location']) if s and os.environ.get('UC1_SKY', '1') == '1' else None
        self.sky_no = (s.get('Region') or {}).get('ZoneNumber') if s else None
        self.sky_name = s['name'] if s else None
        self.sky_zone = infos.get(self.sky_name) or {}
        self.sky_meshes = any(a['cls'] == 'StaticMeshActor' and zone(a) == self.sky_name for a in acts)
        # spots whose zone, and so ambient light, is known
        self.spots = [(vec(a['Location']), self.ambient[zone(a)]) for a in acts
                      if a['cls'] == 'StaticMeshActor' and zone(a) in infos and a.get('Location')]

    sheet = None            # the water sheet for the host's own fluid surface
    special = ()               # polygons only special lights reach
    sheets = ()                # the materials of BSP's loose sheets

    def texture(self, mat):
        """The texture a material draws with: itself, or its base_texture."""
        seen = set()
        while mat and mat not in seen:
            seen.add(mat)
            if mat in self.texs and (self.texs[mat].get('dds') or self.texs[mat].get('png')):
                return mat
            m = self.mats.get(mat)
            if not m:
                return None
            pr = m['props']
            if m.get('cls') == 'Shader' and self.masks_itself(pr.get('Diffuse') or pr.get('SelfIllumination')):
                mat = pr.get('Diffuse') or pr.get('SelfIllumination')
                continue
            if self.masks_itself(mat):
                mat = pr['Material2']
                continue
            # WetTexture (procedural liquid): its source picture
            mat = m.get('base_texture') or pr.get('Material') or pr.get('SourceTexture')
        return None

    def masks_itself(self, mat):
        """Is this a Combiner whose second picture, a still one, says by its
        own alpha where the first shows (a wall whose lamps pulse, CTF-Orbital2;
        energy behind bars, CTF-Geothermal)? The second is then the picture."""
        m = self.mats.get(mat) or {}
        pr = m.get('props', {})
        b = pr.get('Material2')
        return m.get('cls') == 'Combiner' and b and b == pr.get('Mask') and b in self.texs \
            and bool(self.texs[b].get('png')) \
            and pr.get('CombineOperation') in ('CO_AlphaBlend_With_Mask', 'CO_Add_With_Mask_Modulation')

    def paired(self, mat, tex):
        """The picture a Combiner puts with tex, for baking the two into one:
        ('under', picture, scale), it shows where tex's alpha is low; ('plus',
        ...) added; ('tint', colour) tex times one flat colour; or None."""
        seen = set()
        while mat in self.mats and mat not in seen and self.mats[mat].get('cls') != 'Combiner':
            seen.add(mat)
            pr = self.mats[mat]['props']
            mat = pr.get('Material') or pr.get('Diffuse') or pr.get('SelfIllumination')
        if self.mats.get(mat, {}).get('cls') != 'Combiner' or not self.texs[tex].get('png'):
            return None
        pr = self.mats[mat]['props']
        one, two, op = pr.get('Material1'), pr.get('Material2'), pr.get('CombineOperation')
        if self.masks_itself(mat):
            pic = self.texture(one) if op == 'CO_AlphaBlend_With_Mask' else None
            if not pic or not self.texs[pic].get('png'):
                return None
            k = self.mats.get(one, {})
            k = k.get('props', {}) if k.get('cls') == 'TexScaler' else {}
            return 'under', pic, (1 / (k.get('UScale') or 1.0), 1 / (k.get('VScale') or 1.0))
        if not self.texs.get(two, {}).get('png') or self.texture(one) != tex:
            return None
        if op == 'CO_Add' and one == tex:
            return 'plus', two, (1.0, 1.0)
        if op == 'CO_Multiply':
            from PIL import Image
            c = Image.open(os.path.join(self.out, self.texs[two]['png'])).convert('RGB').getextrema()
            if all(hi - lo < 4 for lo, hi in c):
                times = 4 if pr.get('Modulate4X') else 2 if pr.get('Modulate2X') else 1
                return 'tint', tuple(hi * times / 255 for _, hi in c)
        return None

    def bake_pair(self, im, pair):
        """im (RGBA) with what paired() found put to it."""
        from PIL import Image
        import numpy as np
        if pair[0] == 'tint':
            return Image.merge('RGB', [c.point([min(255, int(i * k + 0.5)) for i in range(256)])
                                       for c, k in zip(im.convert('RGB').split(), pair[1])])
        _, pic, (su, sv) = pair
        b = Image.open(os.path.join(self.out, self.texs[pic]['png'])).convert('RGB')
        im = im.resize((max(im.size[0], b.size[0]), max(im.size[1], b.size[1])), Image.BILINEAR)
        a, b = np.asarray(im, np.float32), np.asarray(b, np.float32)
        v, u = np.mgrid[0:a.shape[0], 0:a.shape[1]]
        u, v = (u + 0.5) / a.shape[1] * su, (v + 0.5) / a.shape[0] * sv
        b = b[(v % 1 * b.shape[0]).astype(int), (u % 1 * b.shape[1]).astype(int)]
        w = a[..., 3:] / 255
        c = a[..., :3] * w + b * (1 - w) if pair[0] == 'under' else a[..., :3] + b
        if pair[0] == 'under' and 'Lava' in pic:
            c = np.dstack([c, 255 - a[..., 3]])     # it glows where it shows ('lit')
        return Image.fromarray(np.clip(c + 0.5, 0, 255).astype(np.uint8))

    def sheen(self, mat, tex):
        """The light that stands for a Shader's Specular, a cube the surface
        reflects by its SpecularityMask's alpha: the corners' light doubled,
        times the picture, adds what cube times mask does on average. (1.5:
        on CTF-Orbital2's dark walls UC1 shows 1.6 times that, 112 points.)"""
        pr = self.mats.get(mat, {}).get('props', {})
        env = pr.get('Specular')
        if env in SHEEN or not env:
            return SHEEN.get(env, 0)
        mask = self.texture(pr.get('SpecularityMask'))
        if not mask or not self.texs[tex].get('png'):
            return 0
        if (env, mask, tex) not in self.sheens:
            from PIL import Image, ImageStat
            cube = self.texs.get(self.mats.get(env, {}).get('props', {}).get('Material') or env, {})
            mean = lambda f: sum(ImageStat.Stat(Image.open(os.path.join(self.out, f)).convert('RGB')).mean) / 765
            faces = cube.get('faces') or [f for f in [cube.get('png')] if f]
            shine = sum(map(mean, faces)) / len(faces) if faces else 0
            self.sheens[env, mask, tex] = min(0.1, 1.5 * shine * self.alpha_mean(mask) / 2 / max(
                0.02, mean(self.texs[tex]['png'])))
        return self.sheens[env, mask, tex]

    def pulse(self, mat):
        """(a still picture, a moving one) whose product a Shader adds as its
        Specular, unmasked: the light that runs in the cracks of DOM-Deserted's
        and DM-Osiris2's walls. None for others."""
        pr = self.mats.get(mat, {}).get('props', {})
        c = self.mats.get(pr.get('Specular'), {})
        if c.get('cls') != 'Combiner' or pr.get('SpecularityMask') \
                or c['props'].get('CombineOperation') != 'CO_Multiply':
            return None
        two = [self.texture(c['props'].get(k)) for k in ('Material1', 'Material2')]
        return two if all(t and self.texs[t].get('png') for t in two) else None

    def pulsed(self, im, two):
        """im with that light standing still in it: where its alpha is, it
        shows at full brightness ('lit')."""
        from PIL import Image
        import numpy as np
        a, b = (Image.open(os.path.join(self.out, self.texs[t]['png'])).convert('RGB') for t in two)
        size = tuple(max(i.size[k] for i in (im, a, b)) for k in (0, 1))
        im, a, b = (np.asarray(i.convert('RGB').resize(size, Image.BILINEAR), np.float32) for i in (im, a, b))
        glow = a * b / 255
        w = np.minimum(1, glow.max(2, keepdims=True) / 128)
        rgb = im * (1 - w) + np.minimum(255, im * 0.25 + glow) * w
        return Image.fromarray(np.dstack([rgb, w * 255]).clip(0, 255).astype(np.uint8), 'RGBA')

    def faded(self, mat, tex):
        """How much of a solid picture shows through its Shader's Opacity,
        another picture (a monitor's static over its sign), or None."""
        while self.mats.get(mat, {}).get('cls') == 'FinalBlend':
            mat = self.mats[mat]['props'].get('Material')
        o = self.texture(self.mats.get(mat, {}).get('props', {}).get('Opacity'))
        if not o or o == tex or not self.texs[tex].get('png') or self.alpha_mean(tex) < 0.99:
            return None
        return self.alpha_mean(o)

    def look(self, mat):
        """How a material blends: (None, 'alpha', 'add' or 'mod', two-sided, lit by
        itself), from its FinalBlend and Shader. Plain textures draw solid,
        as UC1 draws them."""
        blend, two, glow, seen = None, False, False, set()
        while mat in self.mats and mat not in seen:
            seen.add(mat)
            pr = self.mats[mat]['props']
            two = two or bool(pr.get('TwoSided'))
            fb, ob = pr.get('FrameBufferBlending'), pr.get('OutputBlending')
            if fb in ('FB_Translucent', 'FB_Brighten') or ob in ('OB_Translucent', 'OB_Brighten'):
                blend = blend or 'add'
            elif ob == 'OB_Modulate':
                blend = blend or 'mod'
            elif fb in ('FB_AlphaBlend', 'FB_AlphaModulate_MightNotFogCorrectly') or pr.get('Opacity') \
                    or pr.get('AlphaTest'):
                blend = blend or 'alpha'
            si, di = pr.get('SelfIllumination'), pr.get('Diffuse')
            if si and (not di or si == di) and not pr.get('SelfIlluminationMask'):
                glow = True
            mat = pr.get('Material') or di
        return blend, two, glow

    def brightens(self, mat):
        """Does the material add its picture by the picture's alpha
        (FB_Brighten), not all of it (FB_Translucent)?"""
        seen = set()
        while mat in self.mats and mat not in seen:
            seen.add(mat)
            pr = self.mats[mat]['props']
            if pr.get('FrameBufferBlending') == 'FB_Translucent' or pr.get('OutputBlending') == 'OB_Translucent':
                return False
            if pr.get('FrameBufferBlending') == 'FB_Brighten' or pr.get('OutputBlending') == 'OB_Brighten':
                return True
            mat = pr.get('Material') or pr.get('Diffuse')
        return False

    def lit_by_alpha(self, mat, tex):
        """Does the material light itself where its own picture's alpha says
        (a lamp in a wall panel)?"""
        while self.mats.get(mat, {}).get('cls') == 'FinalBlend':
            mat = self.mats[mat]['props'].get('Material')
        pr = self.mats.get(mat, {}).get('props', {})
        k = pr.get('SelfIlluminationMask')
        return bool(k and pr.get('SelfIllumination') and self.texture(k) == tex and self.texs[tex].get('png')
                    and 0.002 < self.alpha_mean(tex) < 0.99)

    def coronas(self):
        """The light glows: [(place, picture, settings)] of each Light with
        bCorona and a picture we have."""
        out = []
        for line in open(os.path.join(self.out, 'properties.jsonl'), encoding='utf8'):
            if '"bCorona": ' not in line or not line.startswith('{"name": "%s.' % self.m):
                continue
            q = json.loads(line)['props']
            tex = self.texture((q.get('Skins') or [None])[0]) if q.get('bCorona') else None
            if tex and q.get('Location') and (self.texs[tex].get('dds') or self.texs[tex].get('png')):
                out.append((vec(q['Location']), tex, q))
        return out

    def scaler(self, mat):
        """The settings of a material that is a TexScaler, or None."""
        m = self.mats.get(mat, {})
        if m.get('cls') != 'TexScaler':
            return None
        return tuple((k, m['props'].get(k, 0.0)) for k in ('UScale', 'VScale', 'UOffset', 'VOffset')
                     if m['props'].get(k) is not None)

    def alpha_mean(self, tex):
        """The mean alpha of a picture, 0 to 1 (1: none, or no picture)."""
        from PIL import Image
        import numpy as np
        png = self.texs[tex].get('png') if tex else None
        im = Image.open(os.path.join(self.out, png)) if png else None
        return np.asarray(im)[..., 3].mean() / 255 if im is not None and im.mode == 'RGBA' else 1.0

    def layers(self, mat):
        """(the second picture, times what) of clouds that are two pictures
        multiplied (a Combiner), or None."""
        c = self.mats.get(mat) or {}
        pr = c.get('props', {})
        if c.get('cls') != 'Combiner' or pr.get('CombineOperation') != 'CO_Multiply':
            return None
        a, b = self.texture(pr.get('Material1')), self.texture(pr.get('Material2'))
        if not a or not b or not self.texs[a].get('png') or not self.texs[b].get('png') or a != self.texture(mat):
            return None
        return b, 4 if pr.get('Modulate4X') else 2 if pr.get('Modulate2X') else 1

    def motion(self, mat):
        """The modifiers that move a material's texture (TexPanner,
        TexOscillator, a TexRotator that turns), outermost first: [(class,
        its settings)], along the way texture() takes to the picture."""
        pr = self.mats.get(mat, {}).get('props', {})
        o = pr.get('Opacity')
        if self.mats.get(mat, {}).get('cls') == 'Shader' and o and o != pr.get('Diffuse') \
                and self.texture(o) == self.texture(mat):
            # one picture twice: its shape moves as Opacity does, and shape
            # is what shows (BR-EyeOFJahan's sandstorm, a still wall of
            # moving sand: moved whole, its foot came in over its top)
            mat = o
        out, seen = [], set()
        while mat in self.mats and mat not in seen and len(out) < 2:
            seen.add(mat)
            pr = self.mats[mat]['props']
            cls = self.mats[mat].get('cls')
            if cls == 'TexPanner' and pr.get('PanRate'):
                d = pr.get('PanDirection') or {}
                out.append((cls, (('PanRate', pr['PanRate']),
                                  ('PanDirection', tuple(d.get(k, 0) for k in ('Pitch', 'Yaw', 'Roll'))))))
            elif cls == 'TexOscillator':
                out.append((cls, tuple((k, pr[k]) for k in (
                    'UOscillationRate', 'VOscillationRate', 'UOscillationAmplitude',
                    'VOscillationAmplitude') if pr.get(k) is not None)))
            if cls == 'WetTexture':
                out.append((cls, ()))
            if self.masks_itself(mat):
                break                   # (the still picture is the one drawn)
            mat = pr.get('Material') or pr.get('Diffuse') or pr.get('Material1') or pr.get('SelfIllumination')
        return tuple(out)

    def wet_frames(self, tex, n, cache):
        """A UC1 WetTexture as n pictures that loop: UC1 bends its source
        picture by simulated waves every frame; here a sum of waves that
        tile and come round after n frames. DDS paths."""
        import numpy as np
        from PIL import Image
        src = Image.open(os.path.join(self.out, self.texs[tex]['png'])).convert('RGB')
        a = np.asarray(src, np.float32)
        h, w = a.shape[:2]
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        rng = np.random.RandomState(5)
        amp = float(os.environ.get('UC1_WET_AMP', '1.2')) * w / 256
        waves = []
        for _ in range(24):
            k = rng.uniform(3, 11)
            t = rng.uniform(0, 2 * np.pi)
            waves.append((round(k * np.cos(t)), round(k * np.sin(t)), rng.choice([-2, -1, 1, 2]),
                          rng.uniform(0, 2 * np.pi), rng.uniform(0, 2 * np.pi)))
        out = []
        os.makedirs(cache, exist_ok=True)
        for i in range(n):
            dx = dy = 0
            for kx, ky, s, p1, p2 in waves:
                q = 2 * np.pi * (kx * x / w + ky * y / h + s * i / n)
                dx, dy = dx + np.sin(q + p1), dy + np.sin(q + p2)
            c = amp / np.sqrt(len(waves) / 2)
            u, v = (x + dx * c) % w, (y + dy * c) % h
            x0, y0 = u.astype(int) % w, v.astype(int) % h
            fx, fy = (u - np.floor(u))[..., None], (v - np.floor(v))[..., None]
            x1, y1 = (x0 + 1) % w, (y0 + 1) % h
            im = (a[y0, x0] * (1 - fx) + a[y0, x1] * fx) * (1 - fy) + (a[y1, x0] * (1 - fx) + a[y1, x1] * fx) * fy
            im = Image.fromarray(np.clip(im + 0.5, 0, 255).astype(np.uint8))
            data, m = b'', 0
            while True:
                data += bcn.encode(im)
                m += 1
                if min(im.size) <= 4:
                    break
                im = im.resize((im.size[0] // 2, im.size[1] // 2), Image.LANCZOS)
            path = os.path.join(cache, short(tex) + '.wet%d.dds' % i)
            open(path, 'wb').write(bcn.dds_header(w, h, m, False) + data)
            out.append(path)
        return out

    def sign(self, mat, tex):
        """A second picture the material lays over its first where its alpha
        says, self-lit (a banner's symbol): (picture, its matrix) or None."""
        while self.mats.get(mat, {}).get('cls') == 'FinalBlend':
            mat = self.mats[mat]['props'].get('Material')
        pr = self.mats.get(mat, {}).get('props', {})
        k, si = pr.get('SelfIlluminationMask'), pr.get('SelfIllumination')
        pic = self.texture(k) if k and si else None
        if not pic or pic == tex or self.texture(si) != pic or not self.texs[pic].get('png') \
                or not self.texs[tex].get('png') or not 0.002 < self.alpha_mean(pic) < 0.99:
            return None
        m = self.mats.get(k, {})
        if m.get('cls') not in (None, 'Texture', 'TexScaler'):
            return None                 # (one that moves can't be part of the picture)
        M = m.get('props', {}).get('M') if m.get('cls') == 'TexScaler' else None
        M = tuple(M[p][c] for p in ('XPlane', 'YPlane', 'ZPlane') for c in 'XY') if M else (1, 0, 0, 1, 0, 0)
        if any(abs(c - round(c)) > 0.01 for c in M[:4]):
            return None                 # (nor one that doesn't repeat with it)
        return pic, M

    def signed(self, im, sign):
        """im with a sign (sign()) laid over it."""
        from PIL import Image
        import numpy as np
        pic, M = sign
        s = np.asarray(Image.open(os.path.join(self.out, self.texs[pic]['png'])).convert('RGBA'), np.float32)
        a = np.asarray(im.convert('RGB'), np.float32)
        v, u = np.mgrid[0:a.shape[0], 0:a.shape[1]]
        u, v = (u + 0.5) / a.shape[1], (v + 0.5) / a.shape[0]
        su, sv = u * M[0] + v * M[2] + M[4], u * M[1] + v * M[3] + M[5]
        s = s[(sv % 1 * s.shape[0]).astype(int) % s.shape[0], (su % 1 * s.shape[1]).astype(int) % s.shape[1]]
        w = s[..., 3:] / 255
        return Image.fromarray((a * (1 - w) + s[..., :3] * w + 0.5).astype(np.uint8))

    def add(self, mat, tris, sky=False, weight=False, both=False):
        """tris: [((pos, uv, normal) * 3)] in world space. The sky's go under
        a texture name of their own, tex@sky, at full brightness unless sky is
        'lit' (its light is in the corners, as in the level); weight:
        blended by the corners' alpha, under tex@vcol; both: a two-sided BSP
        sheet, see-through too if it is a texture that is."""
        tex = self.texture(mat)
        if tex and weight:
            self.texs.setdefault(tex + '@vcol', dict(self.texs[tex], blend='vcol'))
            tex += '@vcol'
        elif tex and os.environ.get('UC1_BLEND', '1') == '1':
            blend, two, glow = self.look(mat)
            two = two or both
            pair = None if sky else self.paired(mat, tex)
            fade = self.faded(mat, tex) if blend == 'alpha' and not sky else None
            if pair:
                tex = self.baked(tex, '_'.join(str(x) for x in pair[:2]).replace(' ', ''),
                                 lambda im: self.bake_pair(im, pair))
                if pair[0] == 'under' and 'Lava' in pair[1] and not blend:
                    blend = 'lit'       # (CTF-Lavagiant2's sea of it)
            elif fade is not None:
                def fader(im):
                    im.putalpha(im.getchannel('A').point(lambda a: int(a * fade + 0.5)))
                    return im
                tex = self.baked(tex, 'fade%d' % (fade * 100), fader)
            pulse = None if sky or blend or pair else self.pulse(mat)
            if pulse:
                tex = self.baked(tex, 'pulse_' + pulse[1], lambda im: self.pulsed(im, pulse))
                blend = 'lit'
            if sky and not blend and mat in self.sheets and self.alpha_mean(tex) < 0.99:
                blend = 'alpha'
            if not blend and not sky and self.clear.get(tex) and tris and self.texs[tex].get('png') \
                    and (both and mat == tex or not (len(tris[0][0]) > 3 and isinstance(tris[0][0][3], str))) \
                    and self.alpha_mean(tex) < 0.99 \
                    and not (self.clear[tex] == 'alpha' and self.lit_by_alpha(mat, tex)):
                # (a Shader's glow mask is no hole: CTF-Lavagiant2's LavaCactus)
                if self.clear[tex] == 'mask':
                    self.texs.setdefault(tex + '@alpha', dict(self.texs[self.masked(tex)], blend='alpha', two=two))
                blend = 'alpha'
            if not blend and not sky and self.lit_by_alpha(mat, tex):
                blend = 'lit'
            if not blend and not sky:
                sign = self.sign(mat, tex)
                if sign:
                    self.texs.setdefault('%s@%s' % (tex, sign[0]), dict(self.texs[tex], dds=None, sign=sign))
                    tex = '%s@%s' % (tex, sign[0])
            if two and (not blend or blend == 'lit') and not sky:
                # solid and two-sided: back faces of its own, not in collision
                tris = list(tris) + [tuple(tuple(v[:3]) + (v[3] if len(v) > 3 else None, True) for v in (t[0], t[2], t[1]))
                                     for t in tris]
            sheen = self.sheen(mat, tex)
            if sheen:
                tris = [tuple(tuple(v[:3]) + (tuple(x + sheen for x in v[3]),) + tuple(v[4:]) if len(v) > 3
                              and isinstance(v[3], tuple) else v for v in t) for t in tris]
            if glow or sky and sky != 'lit':
                # full bright: the plain texture (the game doubles the
                # vertex light)
                g = 0.5 / float(os.environ.get('UC1_BAKED_SCALE', '1.0'))
                tris = [tuple(tuple(v[:3]) + ((g, g, g),) + tuple(v[4:]) for v in t) for t in tris]
            else:
                g = 0.5 / float(os.environ.get('UC1_BAKED_SCALE', '1.0'))
                tris = [tuple(tuple(v[:3]) + ((g, g, g),) + tuple(v[4:]) if len(v) > 3 and v[3] == 'full' else v
                              for v in t) for t in tris]
            if blend and not self.texs[tex].get('blend'):
                name = '%s@%s%s' % (tex, blend, '2' if two else '')
                self.texs.setdefault(name, dict(self.texs[tex], blend=blend, two=two))
                if blend == 'add' and self.texs[tex].get('png') and self.brightens(mat) and self.alpha_mean(tex) < 0.99:
                    # (Sun Temple's light shaft was solid white without)
                    self.texs[name].update(by_alpha=True, dds=None)
                if blend == 'mod':
                    # (its Opacity weakens it: here by that picture's mean)
                    self.texs[name]['strength'] = self.alpha_mean(self.texture(
                        self.mats[mat]['props'].get('Opacity')))
                tex = name
        two = self.layers(mat) if tex and sky else None
        if two:
            self.texs.setdefault(tex + '@layers', dict(self.texs[tex], dds=None, layers=two))
            tex += '@layers'
        move = self.motion(mat) if tex and os.environ.get('UC1_MOTION', '1') == '1' else ()
        if move:
            # (one picture that moves two ways has a name for each)
            base, k = tex + '@move', 1
            while self.texs.get(base, {}).get('move', move) != move:
                k += 1
                base = '%s@move%d' % (tex, k)
            self.texs.setdefault(base, dict(self.texs[tex], move=move))
            tex = base
            if any(c == 'WetTexture' for c, _ in move):
                # lava: UC1 draws it at the most light, twice its picture
                g = 1.0 / float(os.environ.get('UC1_BAKED_SCALE', '1.0'))
                tris = [tuple(tuple(v[:3]) + ((g, g, g),) + tuple(v[4:]) for v in t) for t in tris]
        if tex and sky:
            self.texs.setdefault(tex + '@sky', self.texs[tex])
            tex += '@sky'
        if not tex:
            self.missing[mat] = self.missing.get(mat, 0) + len(tris)
            return
        if tex in os.environ.get('UC1_SKIP', '').split(','):
            return
        verts, out = self.groups.setdefault(tex, ([], []))
        # UC1 data turns its fronts counter-clockwise; UC2 (D3D) culls those
        # and keeps clockwise ones. Unflipped, the game showed only back
        # faces: cave and room walls gone from inside, sky through them.
        if os.environ.get('UC1_FLIP', '1') == '1':
            tris = [(t[0], t[2], t[1]) for t in tris]
        for t in tris:
            out.append(tuple(range(len(verts), len(verts) + 3)))
            verts.extend(t)

    def obj_groups(self, path, index=False):
        """{group: [(pos, uv, normal) * 3]} of an OBJ, V as the game reads it;
        with index, each corner also carries its OBJ vertex number (from 0)."""
        vs, vts, vns, groups, cur = [], [], [], {}, None
        for line in open(path):
            k = line.split()
            if not k:
                continue
            if k[0] == 'v':
                vs.append(tuple(map(float, k[1:4])))
            elif k[0] == 'vt':
                vts.append((float(k[1]), 1.0 - float(k[2])))
            elif k[0] == 'vn':
                vns.append(tuple(map(float, k[1:4])))
            elif k[0] == 'usemtl':
                cur = groups.setdefault(k[1], [])
            elif k[0] == 'f':
                face = []
                for c in k[1:]:
                    p = (c.split('/') + ['', ''])[:3]
                    face.append((vs[int(p[0]) - 1],
                                 vts[int(p[1]) - 1] if p[1] else (0.0, 0.0),
                                 vns[int(p[2]) - 1] if p[2] else None)
                                + ((int(p[0]) - 1,) if index else ()))
                for i in range(1, len(face) - 1):
                    cur.append(fix_normals((face[0], face[i], face[i + 1])))
        return groups

    def terrain(self):
        """Terrain meshes (the dump's terrain{k}.obj, world space) with
        their layers' textures, blended by their weight maps as UE2 does:
        each square draws solid with the last layer that covers it wholly,
        and the layers above that go over it as sheets of their own (@vcol)
        with the weight in each corner's alpha. UC1_TERRAIN_BLEND=0: the
        last layer that covers a square by half, solid."""
        blend = os.environ.get('UC1_TERRAIN_BLEND', '1') == '1'
        path = os.path.join(self.out, 'level', self.m, 'terrain.json')
        if not os.path.exists(path):
            return
        # squares the mapper switched off: a bit each, row by row
        shown = {}
        for line in open(os.path.join(self.out, 'properties.jsonl')):
            if '"TerrainInfo"' in line:
                d = json.loads(line)
                shown[d['name']] = d['props'].get('QuadVisibilityBitmap') or []
        for tr in json.load(open(path)):
            if not tr.get('obj'):
                print('terrain %s: no mesh in the dump' % tr.get('name'))
                continue
            layers = []
            for l in tr['Layers']:
                if not l.get('Texture') or not self.texture(l['Texture']):
                    continue
                fn = os.path.join(self.out, 'textures', '%s.png' % l.get('LayerWeightMap'))
                alpha = None
                if layers:
                    if not os.path.exists(fn):
                        continue
                    from PIL import Image
                    alpha = Image.open(fn).convert('L')
                # the layer's own matrix, world to texture repeats (one repeat
                # is UScale terrain squares)
                M = l['TerrainMatrix']
                layers.append((l['Texture'], [M[k + 'Plane'] for k in 'XYZW'], alpha, []))
            if not layers:
                continue
            uv = lambda q, rows: tuple(sum(c * x[k] for c, x in zip((*q, 1.0), rows)) for k in 'XY')
            vs_ = []
            for line in open(os.path.join(self.out, 'level', self.m, tr['obj'])):
                if line.startswith('v '):
                    vs_.append(tuple(map(float, line.split()[1:4])))
            # a w x w grid, row by row; every step-th point (UC1_TERRAIN_STEP,
            # default 1: the whole grid)
            w = int(round(len(vs_) ** 0.5))
            step = int(os.environ.get('UC1_TERRAIN_STEP', '1'))
            at = lambda x, y: vs_[min(y, w - 1) * w + min(x, w - 1)]
            # which way (a, b, c) of the grid's quads turns from above
            nz = sum((at(x + 1, y)[0] - at(x, y)[0]) * (at(x, y + 1)[1] - at(x, y)[1])
                     - (at(x + 1, y)[1] - at(x, y)[1]) * (at(x, y + 1)[0] - at(x, y)[0])
                     for y in range(0, w - 1, 8) for x in range(0, w - 1, 8))
            up = nz > 0

            def normal(x, y):
                # smooth, from the points on either side
                p, q = at(max(x - 1, 0), y), at(x + 1, y)
                g, h = at(x, max(y - 1, 0)), at(x, y + 1)
                a, b = [q[k] - p[k] for k in range(3)], [h[k] - g[k] for k in range(3)]
                n = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
                m = math.sqrt(sum(c * c for c in n)) or 1.0
                return tuple(c / m if n[2] >= 0 else -c / m for c in n)
            if os.environ.get('UC1_TERRAIN_FLIP') in ('0', '1'):
                up = os.environ['UC1_TERRAIN_FLIP'] == '1'
            over = [[] for _ in layers]
            bits = shown.get(tr.get('name'), [])
            if len(bits) * 32 < w * w:
                bits = []
            off = 0
            for y in range(0, w - 1, step):
                for x in range(0, w - 1, step):
                    if bits and not bits[(y * w + x) >> 5] >> ((y * w + x) & 31) & 1:
                        off += 1
                        continue
                    a, b, c, d = ((at(i, j), normal(i, j)) for i, j in (
                        (x, y), (x + step, y), (x, y + step), (x + step, y + step)))
                    # counter-clockwise from above, like the rest of the UC1
                    # data (add() turns it round for UC2). The grid decides,
                    # in case a dump runs its rows the other way.
                    faces = ((a, b, c), (b, d, c)) if up else ((a, c, b), (b, c, d))
                    rows, tris = layers[0][1], layers[0][3]
                    if blend:
                        # a weight map has a texel a grid point
                        ws = [[1.0] * 4] + [[l[2].getpixel((
                            min(int(i * l[2].width / w), l[2].width - 1),
                            min(int(j * l[2].height / w), l[2].height - 1))) / 255.0
                            for i, j in ((x, y), (x + step, y), (x, y + step), (x + step, y + step))]
                            for l in layers[1:]]
                        low = max(k for k, q in enumerate(ws) if min(q) > 0.97)
                        rows, tris = layers[low][1], layers[low][3]
                        for k in range(low + 1, len(layers)):
                            if max(ws[k]) < 0.03:
                                continue
                            # a little off the layer below, or the two flicker
                            up_ = 0.5 * k
                            pt = [((q[0], q[1], q[2] + up_), n, g) for (q, n), g in zip((a, b, c, d), ws[k])]
                            A, B, C, D = pt
                            for face in ((A, B, C), (B, D, C)) if up else ((A, C, B), (B, C, D)):
                                u = [uv(q, layers[k][1]) for q, n, g in face]
                                base = [math.floor(min(z[i] for z in u)) for i in (0, 1)]
                                over[k].append(tuple((q, (z[0] - base[0], z[1] - base[1]), n, 'land', True, g)
                                                     for (q, n, g), z in zip(face, u)))
                    for _, m, alpha, ts in () if blend else layers[1:]:
                        if alpha.getpixel((min(int((x + step / 2) * alpha.width / w), alpha.width - 1),
                                           min(int((y + step / 2) * alpha.height / w), alpha.height - 1))) > 127:
                            rows, tris = m, ts
                    for face in faces:
                        # (repeats counted from the triangle's own first
                        # corner's, so U and V stay small)
                        u = [uv(q, rows) for q, n in face]
                        base = [math.floor(min(x[k] for x in u)) for k in (0, 1)]
                        tris.append(tuple((q, (x[0] - base[0], x[1] - base[1]), n, 'land')
                                          for (q, n), x in zip(face, u)))
            if off:
                print('terrain %s: %d of %d squares off' % (tr.get('name'), off, (w - 1) ** 2))
            for (mat, _, _, tris), sheet in zip(layers, over):
                if tris:
                    self.add(mat, tris)
                if sheet:
                    self.add(mat, sheet, weight=True)

    def fluids(self, cache):
        """UC1 FluidSurfaceInfos (water sheets) as flat grids, drawn but not
        solid (their corners carry the passable flag, like the banners).
        A hexagonal grid of FluidXSize x FluidYSize points, FluidGridSpacing
        apart (rows sqrt(3)/2 of that), centred on the actor. UC2 static
        meshes ignore Style but not their material: the sheet's is a Shader
        that blends (uc1build.set_material) the shader's environment map (a
        cubemap's side face) at its Opacity texture's alpha, as UC1 does."""
        from PIL import Image
        props = {}
        fn = os.path.join(self.out, 'properties.jsonl')
        for line in open(fn):
            if '"FluidSurfaceInfo"' in line:
                d = json.loads(line)
                props[d['name']] = d['props']
        acts = json.load(open(os.path.join(self.out, 'level', self.m, 'actors.json')))
        # The biggest sheet with a reflection of its own goes on the host's
        # one real FluidSurfaceInfo (uc1build.place_fluid)
        area = lambda a: props[a['name']].get('FluidXSize', 0) * props[a['name']].get('FluidYSize', 0) \
            * (props[a['name']].get('FluidGridSpacing') or 24.0) ** 2
        for a in sorted((a for a in acts if a['cls'] == 'FluidSurfaceInfo' and not a.get('bHidden')
                         and a['name'] in props), key=area, reverse=True):
            m = self.mats.get((a.get('Skins') or [None])[0] or '', {}).get('props', {})
            env = m.get('Diffuse') or ''
            c = self.mats.get(env, {})
            if c.get('cls') == 'Combiner' and c['props'].get('CombineOperation') == 'CO_AlphaBlend_With_Mask':
                # a picture over the reflection (DM-Antalus's moss): left out,
                # as such a Combiner made the sheet invisible in UC2
                env = c['props'].get('Material1') or ''
            cube = self.mats.get(env, {}).get('props', {}).get('Material')
            faces = self.texs.get(cube or '', {}).get('faces')
            if faces and self.texture(m.get('Opacity')) and os.environ.get('UC1_FLUID', '1') == '1':
                self.sheet = dict(name=a['name'], loc=vec(a.get('Location')), props=props[a['name']],
                                  faces=faces, opacity=self.texture(m['Opacity']),
                                  scale=self.scaler(m['Opacity']))
                break
        for a in acts:
            if a['cls'] != 'FluidSurfaceInfo' or a.get('bHidden') or a['name'] not in props:
                continue
            if self.sheet and a['name'] == self.sheet['name']:
                continue
            pr = props[a['name']]
            skin = (a.get('Skins') or [None])[0]
            pr_ = pr
            sp = pr_.get('FluidGridSpacing') or 24.0
            hexa = pr_.get('FluidGridType', 'FGT_Hexagonal') == 'FGT_Hexagonal'
            w = ((pr_.get('FluidXSize') or 2) - 1) * sp
            h = ((pr_.get('FluidYSize') or 2) - 1) * sp * (math.sqrt(3) / 2 if hexa else 1.0)
            loc = vec(a.get('Location'))
            floor = self.floor_under(loc, w, h) if os.environ.get('UC1_BLEND', '1') != '1' else None
            tex = self.water_texture(skin, cache, floor)
            if not tex:
                self.missing[skin] = self.missing.get(skin, 0) + 1
                continue
            # one repeat per the floor texture's size in units (UC1 draws
            # the floor through the water); else the sheet's UTiles/VTiles
            if floor:
                us, vs_ = 1.0 / self.texs[floor]['usize'], 1.0 / self.texs[floor]['vsize']
            else:
                us = (pr.get('UTiles') or 1.0) / w
                vs_ = (pr.get('VTiles') or 1.0) / h
            # cells about 64 units, so the light bake has corners to work with
            nx, ny = max(1, int(round(w / 64))), max(1, int(round(h / 64)))
            pt = lambda i, j: ((loc[0] - w / 2 + w * i / nx, loc[1] - h / 2 + h * j / ny, loc[2]),
                               (i / nx * w * us, j / ny * h * vs_), (0.0, 0.0, 1.0), None, True)
            tris = []
            for j in range(ny):
                for i in range(nx):
                    a_, b_, c_, d_ = pt(i, j), pt(i + 1, j), pt(i, j + 1), pt(i + 1, j + 1)
                    # counter-clockwise from above, like the UC1 data
                    tris += [(a_, b_, c_), (b_, d_, c_)]
            self.add(tex, tris)
            print('water %s: %.0f x %.0f at %s, %s' % (a['name'], w, h,
                  ','.join('%.0f' % x for x in loc), tex))

    def floor_under(self, loc, w, h):
        """The texture with the most upward-facing area under a water sheet
        (within 300 units below it), or None."""
        area = {}
        for tex, (verts, tris) in self.groups.items():
            if tex.startswith('UC1Water.') or self.texs[tex].get('blend'):
                continue
            for t in tris:
                p = [verts[i][0] for i in t]
                cx, cy, cz = (sum(q[k] for q in p) / 3 for k in range(3))
                if abs(cx - loc[0]) > w / 2 or abs(cy - loc[1]) > h / 2 or not (loc[2] - 300 < cz < loc[2]):
                    continue
                ux, uy, uz = (p[1][k] - p[0][k] for k in range(3))
                vx, vy, vz = (p[2][k] - p[0][k] for k in range(3))
                nz = ux * vy - uy * vx
                area[tex] = area.get(tex, 0.0) + abs(nz) / 2
        best = max(area, key=area.get) if area else None
        return best if best and self.texs[best].get('png') and self.texs[best].get('usize') else None

    def water_texture(self, mat, cache, floor=None):
        """A texture entry for a water shader: its Diffuse environment map's
        cubemap side face mixed with its Opacity texture's colour; with a
        floor texture, half that colour over the floor, as UC1 blends the
        shader at half opacity over what lies under it."""
        m = self.mats.get(mat)
        if not m:
            return self.texture(mat)
        pr = m['props']
        env = self.mats.get(pr.get('Diffuse') or '', {})
        cube = env.get('props', {}).get('Material') or env.get('base_texture') or m.get('base_texture')
        ct = self.texs.get(cube or '')
        if not ct or not ct.get('faces'):
            return self.texture(mat)
        from PIL import Image
        face = Image.open(os.path.join(self.out, ct['faces'][0])).convert('RGB').resize((64, 64), Image.BILINEAR)
        op = self.texture(pr.get('Opacity'))
        if op and self.texs[op].get('png'):
            tint = Image.open(os.path.join(self.out, self.texs[op]['png'])).convert('RGB').resize((64, 64))
            face = Image.blend(face, tint, float(os.environ.get('UC1_WATER_TINT', '0.5')))
        name = 'UC1Water.' + mat
        blend = os.environ.get('UC1_BLEND', '1') == '1'
        if blend:
            # softened towards its mean: UC1's reflection moves with the view,
            # a painted one must not read as a picture on the water
            avg = face.resize((1, 1), Image.BOX).getpixel((0, 0))
            face = Image.blend(face, Image.new('RGB', face.size, avg), 0.5)
            a = 128
            if op and self.texs[op].get('png'):
                a = Image.open(os.path.join(self.out, self.texs[op]['png'])).convert('RGBA').getchannel(
                    'A').resize((1, 1), Image.BOX).getpixel((0, 0))
            face = face.convert('RGBA')
            face.putalpha(a)
        if floor:
            fl = Image.open(os.path.join(self.out, self.texs[floor]['png'])).convert('RGB')
            fl = fl.resize((min(256, fl.size[0]), min(256, fl.size[1])), Image.LANCZOS)
            avg = face.resize((1, 1), Image.BOX).getpixel((0, 0))
            face = Image.blend(fl, Image.new('RGB', fl.size, avg), float(os.environ.get('UC1_WATER_MIX', '0.5')))
            name += '.' + floor
        os.makedirs(cache, exist_ok=True)
        png = os.path.join(os.path.abspath(cache), name + '.png')
        face.save(png)
        self.texs[name] = {'path': name, 'png': png, 'usize': face.size[0], 'vsize': face.size[1], 'format': 'RGB8'}
        if blend:
            self.texs[name].update(blend='alpha', two=True)
        return name

    def bsp(self):
        # The dump scales a surface's UVs by its texture's USize/VSize, or by
        # 1 when the material is not a texture (a TexPanner on a procedural
        # liquid): those are in texels, so scale them by the picture's size.
        model = json.load(open(os.path.join(self.out, 'level', self.m, 'bsp.json')))
        surfs = model['surfs']
        # the corners of the sky room's polygons
        at = lambda q: tuple(int(round(x)) for x in q)
        # how far off the corners of the sky room's polygons are
        far = [max(abs(q[0] - self.sky[0]), abs(q[1] - self.sky[1])) for g in model.get('polys', [])
               if self.sky and self.sky_no in g['zone'] for q in g['points']]
        self.sky_reach = sum(far) / len(far) if far else 0.0
        sky = {at(q) for g in model.get('polys', []) if self.sky_no in g['zone'] and self.sky
               for q in g['points']}
        # PF_Unlit (0x400000): the sky room's other faces take its lamps' light
        lit_sky = {surfs[g['surf']]['material'] for g in model.get('polys', []) if self.sky_no in g['zone']
                   and 0 <= g['surf'] < len(surfs) and not surfs[g['surf']].get('poly_flags', 0) & 0x400000}
        # PF_FakeBackdrop (0x80): the sky shows there, and it still blocks
        back = {}
        sized = {s['material'] for s in surfs if s.get('usize')}
        # Zone portals and other invisible sheets (PF_Invisible 0x1,
        # PF_Portal 0x4000000) neither draw nor block in UC1; kept, they drew
        # as black panels and walled players and bots in. The obj groups by
        # material: one only such surfaces use is left out, and of one that
        # others use too (DM-Curse3's plain black), the triangles whose
        # corners are all one such polygon's.
        # (PF_NotSolid 0x8: loose sheets. In the sky, such as DM-Antalus's
        # clouds, they draw by their picture's alpha; a wall's alpha can mean
        # something else, as in DM-Curse3)
        self.sheets = {s['material'] for s in surfs} - {
            s['material'] for s in surfs if not s.get('poly_flags', 0) & 0x8}
        hide = {}
        gone, twice, open_, bright = {}, {}, {}, {}
        for k, g in enumerate(model.get('polys', [])):
            if 0 <= g['surf'] < len(surfs) and surfs[g['surf']].get('poly_flags', 0) & 0x4000001:
                for q in g['points']:
                    gone.setdefault((surfs[g['surf']]['material'], at(q)), set()).add(k)
            elif 0 <= g['surf'] < len(surfs) and surfs[g['surf']].get('poly_flags', 0) & 0x100:
                # PF_TwoSided: a sheet to be seen from both sides (DOM-Frigid's
                # floor grates face down)
                for q in g['points']:
                    twice.setdefault((surfs[g['surf']]['material'], at(q)), set()).add(k)
            if 0 <= g['surf'] < len(surfs) and surfs[g['surf']].get('poly_flags', 0) & 0x80:
                for q in g['points']:
                    open_.setdefault((surfs[g['surf']]['material'], at(q)), set()).add(k)
            elif 0 <= g['surf'] < len(surfs) and surfs[g['surf']].get('poly_flags', 0) & 0x400000:
                # PF_Unlit: always at full brightness (CTF-Chrome's tubes)
                for q in g['points']:
                    bright.setdefault((surfs[g['surf']]['material'], at(q)), set()).add(k)
        # PF_SpecialLit (0x100000): these take only the lights with bSpecialLit
        self.special = [g['points'] for g in model.get('polys', []) if 0 <= g['surf'] < len(surfs)
                        and surfs[g['surf']].get('poly_flags', 0) & 0x100000]
        unseen = lambda mat, t: bool(set.intersection(*(gone.get((mat, at(v[0])), set()) for v in t)))
        for s in surfs:
            inv = bool(s.get('poly_flags', 0) & 0x4000001)
            hide[s['material']] = hide.get(s['material'], True) and inv
            back[s['material']] = back.get(s['material'], True) and (inv or bool(s.get('poly_flags', 0) & 0x80))
        for mat, tris in self.obj_groups(os.path.join(
                self.out, 'level', self.m, 'bsp.obj')).items():
            if hide.get(mat):
                continue
            seen = [t for t in tris if not unseen(mat, t)]
            if len(seen) < len(tris):
                print('BSP %s: %d of %d triangles unseen' % (mat, len(tris) - len(seen), len(tris)))
                tris = seen
                if not tris:
                    continue
            if back.get(mat) and self.sky:
                self.walls += [t for t in tris if not all(at(v[0]) in sky for v in t)]
                continue
            if self.sky:
                # (a backdrop that shares its picture with real walls:
                # CTF-Citadel drew as a closed room)
                sees = [t for t in tris if set.intersection(*(open_.get((mat, at(v[0])), set()) for v in t))]
                if sees:
                    print('BSP %s: %d of %d triangles show the sky' % (mat, len(sees), len(tris)))
                    self.walls += [t for t in sees if not all(at(v[0]) in sky for v in t)]
                    gone_ = set(map(id, sees))
                    tris = [t for t in tris if id(t) not in gone_]
                    if not tris:
                        continue
            tex = self.texture(mat)
            if tex in SHELL:
                self.walls += tris
                self.shell += tris
                continue
            if tex and mat not in sized:
                us, vs = self.texs[tex]['usize'], self.texs[tex]['vsize']
                tris = [tuple((v[0], (v[1][0] / us, v[1][1] / vs), v[2]) for v in t)
                        for t in tris]
            # BSP polygons are large: split them so vertex light has points
            # to land on
            if sky:
                # (before the split: its new corners are not the polygons')
                up = [t for t in tris if all(at(v[0]) in sky for v in t)]
                if up and mat in lit_sky:
                    out = []
                    for t in up:
                        subdivide(t, self.edge, out, self.field)
                    self.add(mat, [tuple(tuple(v[:3]) + ('bsp',) for v in t) for t in out], 'lit')
                else:
                    self.add(mat, up, True)
                tris = [t for t in tris if not all(at(v[0]) in sky for v in t)]
            sheet = lambda t: bool(set.intersection(*(twice.get((mat, at(v[0])), set()) for v in t)))
            unlit = lambda t: bool(set.intersection(*(bright.get((mat, at(v[0])), set()) for v in t)))
            for both in (False, True):
                out, full = [], []
                for t in tris:
                    if sheet(t) == both:
                        if unlit(t):
                            full.append(t)          # (no light to land on it)
                        else:
                            subdivide(t, self.edge, out, self.field)
                self.add(mat, [tuple(tuple(v[:3]) + (how,) for v in t)
                               for ts, how in ((out, 'bsp'), (full, 'full')) for t in ts], both=both)

    def actors(self):
        acts = json.load(open(os.path.join(self.out, 'level', self.m, 'actors.json')))
        lit = [a for a in acts if a.get('LightType') not in (None, 'LT_None') and a.get('Location')]
        # (the actor list has no cone or special flag)
        for line in open(os.path.join(self.out, 'properties.jsonl')):
            if '"LightCone"' in line:
                d = json.loads(line)
                for a in lit:
                    if a.get('name') == d['name']:
                        a.update({k: d['props'].get(k) for k in ('LightCone', 'bSpecialLit')})
        self.lights = [a for a in lit if a.get('LightEffect') != 'LE_Sunlight']
        self.suns = [a for a in lit if a.get('LightEffect') == 'LE_Sunlight']
        # UC1's own light for each placed mesh: the StaticMeshInstance colour
        # stream it baked (with shadows), one RGBA per OBJ vertex
        baked, black = {}, set()
        if os.environ.get('UC1_BAKED', '1') == '1':
            import numpy as np
            fn = os.path.join(self.out, 'staticmesh_instances.json')
            for r in (json.load(open(fn)) if os.path.exists(fn) else []):
                if r.get('all_black'):
                    black.add(r['actor'])
                if r.get('colors') and not r.get('all_black'):
                    baked[r['actor']] = np.load(os.path.join(self.out, r['colors']))
        glows, painted, skinned, still, unlit = {}, {}, {}, set(), set()
        for line in open(os.path.join(self.out, 'properties.jsonl')):
            if '"StaticMeshActor"' in line and '"AmbientGlow"' in line:
                d = json.loads(line)
                glows[d['name']] = d['props'].get('AmbientGlow') or 0
                if d['props'].get('bUnlit'):
                    unlit.add(d['name'])
                if d['props'].get('UV2Texture') and os.environ.get('UC1_UV2', '1') == '1':
                    (skinned if d['props'].get('UV2Mode') == 'UVM_Skin' else painted)[d['name']] = \
                        d['props']['UV2Texture']
            elif '"Mover"' in line and '"class": "Mover"' in line:
                # a mover that goes nowhere is a wall like any other
                d = json.loads(line)
                keys = d['props'].get('KeyPos') or []
                if len(keys) < 2 or max(abs(x) for x in vec(keys[1])) < 1:
                    still.add(d['name'])
        # Movers (lifts) are kept apart: each becomes a UC2 Mover with its own
        # mesh (uc1build.lifts), so it is no part of the level's chunks
        self.movers = []
        level = self.groups
        glow_at, lamps = [at for at, _, _ in self.coronas()], 0
        for a in acts:
            if a['cls'] not in ('StaticMeshActor', 'Mover') + DECOR or a.get('bHidden') or not a.get('StaticMesh'):
                continue
            lift = a['cls'] == 'Mover' and a.get('name') not in still
            self.groups = {} if lift else level
            sm = self.meshes.get(a['StaticMesh'])
            if not sm or not sm.get('obj'):
                self.missing[a['StaticMesh']] = self.missing.get(a['StaticMesh'], 0) + 1
                continue
            g = self.obj_groups(os.path.join(self.out, sm['obj']), index=True)
            cols = baked.get(a.get('name'))
            # banners and the like neither block nor collide in UC1: their
            # corners carry a fifth field, True, and collision leaves them out
            solid = a['cls'] != 'xProcMesh' and a.get('bCollideActors', True) is not False and a.get('bBlockActors', True) is not False
            if cols is not None and len(cols) != sm.get('vertices'):
                cols = None
            rot = rotation(a.get('Rotation') or {})
            s = a.get('DrawScale', 1.0) or 1.0
            sc = tuple(s * x for x in vec(a.get('DrawScale3D'), 1.0))
            pp, loc = vec(a.get('PrePivot')), vec(a.get('Location'))
            mirror = sc[0] * sc[1] * sc[2] < 0
            if solid and glow_at:
                # A light's glow draws only with a clear line to the eye, and
                # UC2 counts the lamp it is in: a small mesh round one lets all by
                pts = [[loc[j] + sum((v[0][i] - pp[i]) * sc[i] * rot[i][j] for i in range(3)) for j in range(3)]
                       for tris in g.values() for t in tris for v in t]
                lo, hi = ([fn(q[j] for q in pts) for j in range(3)] for fn in (min, max)) if pts else ([0] * 3, [0] * 3)
                if max(hi[j] - lo[j] for j in range(3)) < LAMP and any(
                        all(lo[j] - 4 < at[j] < hi[j] + 4 for j in range(3)) for at in glow_at):
                    solid, lamps = False, lamps + 1
            skins = a.get('Skins') or []
            zone = (a.get('Region') or {}).get('Zone')
            sky = self.sky is not None and zone == self.sky_name
            if sky and a.get('name') not in unlit and (cols is not None or a.get('name') in black):
                # UC1 lights a sky's meshes too (CTF-Citadel's clouds: three
                # dim green lamps; its horizon: none)
                sky = 'lit'
                if cols is None:
                    cols = [(0, 0, 0)] * sm['vertices']
            # UC1 adds the zone's ambient light as it draws: it is not in the
            # baked colours
            # (nor is the actor's own glow)
            glow = glows.get(a.get('name'), 0) / 255.0
            amb = tuple(x + glow for x in self.ambient.get(zone, (0.0, 0.0, 0.0)))

            # full bright: the plain texture (the game doubles the light)
            full = (0.5 / float(os.environ.get('UC1_BAKED_SCALE', '1.0')),) * 3

            def xf(v):
                p = [(v[0][i] - pp[i]) * sc[i] for i in range(3)]
                w = tuple(loc[j] + sum(p[i] * rot[i][j] for i in range(3)) for j in range(3))
                n = [v[2][i] / (sc[i] or 1) for i in range(3)]
                wn = tuple(sum(n[i] * rot[i][j] for i in range(3)) for j in range(3))
                if a.get('name') in unlit:
                    c = full            # (its painted light, if it has one, is all of it)
                else:
                    c = None if cols is None else tuple(x / 255.0 + y for x, y in zip(cols[v[3]][:3], amb))
                if c is None and a['cls'] == 'xProcMesh':
                    c = 'cloth'
                if c is None and solid:
                    return (w, v[1], wn)
                return (w, v[1], wn, c) + (() if solid else (True,))

            shade = Shade(self, painted[a['name']], a['StaticMesh']) if a.get('name') in painted else None
            # UVM_Skin: a picture of the whole mesh, unwrapped onto its second
            # texture coordinates, in place of its sections' own materials
            skin = skinned.get(a.get('name'))
            if skin and self.texture(skin):
                import numpy as np
                uv = np.load(os.path.join(self.out, 'staticmeshes', a['StaticMesh'] + '.uv.npy'))
                if len(uv) > 1:
                    uv = uv[1].tolist()
                    g = {'section0': [tuple((v[0], tuple(uv[v[3]])) + tuple(v[2:]) for v in t)
                                      for tris in g.values() for t in tris]}
                    skins = [skin]
            for gi, tris in g.items():
                # (a few meshes name their sections by material)
                i = sm['materials'].index(gi) if gi in sm['materials'] else int(gi.replace('section', ''))
                mat = (skins[i] if i < len(skins) and skins[i] else None) or \
                      (sm['materials'][i] if i < len(sm['materials']) else None)
                if not self.texture(mat):
                    # an environment map (chrome) has no picture of its own:
                    # draw it with the actor's other skin
                    mat = next((m for m in skins if self.texture(m)), mat)
                out = []
                for t in tris:
                    w = tuple(xf(v) for v in t)
                    if shade and all(len(v) > 3 and v[3] for v in w):
                        w = [tuple(c[:3]) + (shade.colour(c),) + (() if solid else (True,))
                             for c in shade.split(w, [v[3] for v in t])]
                    for k in range(0, len(w), 3):
                        out.append((w[k], w[k + 2], w[k + 1]) if mirror else tuple(w[k:k + 3]))
                self.add(mat, out, sky)
            if lift and self.groups:
                self.movers.append((a, self.groups))
        self.groups = level
        if lamps:
            print('lamps: %d small meshes round a glow do not collide' % lamps)

    def lifts(self):
        """The map's movers that go somewhere: [{name, tag, loc, move (the
        second key's offset), time, stay, tex, verts, tris}]. A UC2 mover
        gets one single-section mesh, so a lift of several textures takes
        the one with the most area."""
        props = {}
        for line in open(os.path.join(self.out, 'properties.jsonl'), encoding='utf8'):
            if '"Mover"' in line:
                d = json.loads(line)
                if d['class'] == 'Mover':
                    props.setdefault(d['name'], d['props'])
        out = []
        for a, groups in self.movers:
            pr = props.get(a['name'], {})
            keys = pr.get('KeyPos') or []
            move = vec(keys[1]) if len(keys) > 1 else (0.0, 0.0, 0.0)
            if max(abs(x) for x in move) < 1:
                print('mover %s: stays put, left out' % a['name'])
                continue
            verts, tris, area = [], [], {}
            for tex, (gv, gt) in groups.items():
                for t in gt:
                    p = [gv[i][0] for i in t]
                    u = [p[1][k] - p[0][k] for k in range(3)]
                    w = [p[2][k] - p[0][k] for k in range(3)]
                    area[tex] = area.get(tex, 0.0) + math.sqrt(
                        (u[1] * w[2] - u[2] * w[1]) ** 2 + (u[2] * w[0] - u[0] * w[2]) ** 2
                        + (u[0] * w[1] - u[1] * w[0]) ** 2)
                    tris.append(tuple(range(len(verts), len(verts) + 3)))
                    verts.extend(gv[i] for i in t)
            out.append(dict(name=a['name'], tag=pr.get('Tag'), loc=vec(a['Location']), move=move,
                            time=pr.get('MoveTime') or 1.0, stay=pr.get('StayOpenTime') or 4.0,
                            tex=max(area, key=area.get), verts=verts, tris=tris))
        return out

    def emitters(self):
        """The map's xEmitters: [(name, world place, direction, properties,
        texture)]."""
        props = {}
        for line in open(os.path.join(self.out, 'properties.jsonl'), encoding='utf8'):
            if '"xEmitter"' in line:
                d = json.loads(line)
                if d['class'] == 'xEmitter':
                    props.setdefault(d['name'], d['props'])
        out = []
        for a in json.load(open(os.path.join(self.out, 'level', self.m, 'actors.json'))):
            pr = props.get(a['name'])
            if a['cls'] != 'xEmitter' or not pr or pr.get('bHidden') or not pr.get('mRegen'):
                continue
            tex = self.texture((pr.get('Skins') or [None])[0])
            if not tex or not self.texs[tex].get('png'):
                continue
            name = tex
            if pr.get('Style') == 'STY_Alpha':
                name = tex + '@alpha'
                self.texs.setdefault(name, dict(self.texs[tex], blend='alpha', two=False))
            out.append((a['name'], vec(a['Location']), rotation(pr.get('Rotation') or {}), pr, name))
        return out

    def chunks(self, max_tris=12000, max_verts=65000, cell=None):
        """[(texture, verts, tris)]: corners alike in all that is drawn
        are shared (same()); each chunk under max_tris triangles and
        max_verts vertices. With cell, a texture's triangles are also cut
        by the cube of that size their middle is in."""
        known = self.__dict__.setdefault('_known', {})      # a corner's id -> it, same()
        out = []
        groups = []
        if cell and not hasattr(self, 'lo'):
            self.lo = [min(v[0][a] for vs, _ in self.groups.values() for v in vs)
                       for a in range(3)]
        for tex, (verts, tris) in sorted(self.groups.items()):
            if not cell or tex.endswith('@sky'):
                groups.append((tex, verts, tris))
                continue
            cut = {}
            for t in tris:
                k = tuple(int(((verts[t[0]][0][a] + verts[t[1]][0][a] + verts[t[2]][0][a])
                               / 3 - self.lo[a]) // cell) for a in range(3))
                cut.setdefault(k, []).append(t)
            for k in sorted(cut):
                groups.append((tex, verts, cut[k]))
        for tex, verts, tris in groups:
            cv, ct, index = [], [], {}
            for t in tris:
                if len(ct) >= max_tris or len(cv) + 3 > max_verts:
                    out.append((tex, cv, ct))
                    cv, ct, index = [], [], {}
                tri = []
                for i in t:
                    v = verts[i]
                    if DEDUPE:
                        # (the same corners are asked for up to four times)
                        k = known.get(id(v))
                        if k is None or k[0] is not v:
                            k = known[id(v)] = v, same(v)
                        key = k[1]
                    else:
                        key = (len(cv),)
                    if key not in index:
                        index[key] = len(cv)
                        cv.append(verts[i])
                    tri.append(index[key])
                ct.append(tuple(tri))
            if ct:
                out.append((tex, cv, ct))
        return out

    def smallest_cell(self, room, max_tris=12000):
        """The smallest cube size (512 to 32768) whose chunks() are room
        at most, or None. Counts them without building them: a dozen sizes
        took minutes on the big levels."""
        import numpy as np
        lo = np.array([min(v[0][a] for vs, _ in self.groups.values() for v in vs) for a in range(3)])
        whole, mids = 0, []
        for tex, (verts, tris) in self.groups.items():
            if tex.endswith('@sky'):
                whole += -(-len(tris) // max_tris)
            elif tris:
                at = np.array([v[0] for v in verts], np.float64)
                mids.append(at[np.array(tris)].mean(1) - lo)
        for size in [*range(512, 8193, 128), *range(8704, 32769, 512)]:
            n = whole
            for m in mids:
                k = (m // size).astype(np.int64)
                c = np.unique(k[:, 0] << 40 | k[:, 1] << 20 | k[:, 2], return_counts=True)[1]
                n += int((-(-c // max_tris)).sum())
            if n <= room:
                return size
        return None

    def dds(self, tex, cache, opaque=False):
        """A DDS of the texture: the dump's, or (paletted textures, which
        the dump writes only as PNG) its PNG made DXT1 with mips in cache;
        opaque makes DXT1 of an alpha texture too."""
        t = self.texs[tex]
        alpha = t.get('blend') in ('alpha', 'lit') and opaque is not None
        if alpha:
            opaque = False
        mod = t.get('strength', 1.0)
        if mod == 1.0 and t.get('dds') and (t.get('format') == 'DXT1' or not opaque):
            return os.path.join(self.out, t['dds'])
        from PIL import Image
        os.makedirs(cache, exist_ok=True)
        path = os.path.join(cache, short(tex) + '.dds')
        im = Image.open(os.path.join(self.out, t['png'])).convert('RGBA' if alpha or t.get('by_alpha') else 'RGB')
        if t.get('by_alpha'):
            im = Image.composite(im.convert('RGB'), Image.new('RGB', im.size), im.getchannel('A'))
        if t.get('layers'):
            # (they drift apart in UC1; here one picture, the second layer
            # moved over in case it is the same one)
            from PIL import ImageChops
            b, times = t['layers']
            b = Image.open(os.path.join(self.out, self.texs[b]['png'])).convert('RGB').resize(im.size)
            b = ImageChops.offset(b, im.size[0] // 3, im.size[1] // 2)
            im = Image.merge('RGB', [ImageChops.multiply(x, y).point([min(255, i * times) for i in range(256)])
                                     for x, y in zip(im.convert('RGB').split(), b.split())])
        if t.get('sign'):
            im = self.signed(im, t['sign'])
        if mod != 1.0:                  # half grey changes nothing
            im = Image.blend(Image.new(im.mode, im.size, (128,) * len(im.mode)), im, mod)
        size, data, n = im.size, b'', 0
        while True:
            data += bcn.encode(im)
            n += 1
            if min(im.size) <= 4 or n == t.get('mips_max'):
                break
            im = im.resize((im.size[0] // 2, im.size[1] // 2), Image.LANCZOS)
        open(path, 'wb').write(bcn.dds_header(*size, n, alpha) + data)
        return path


# Corners that agree in everything drawn are one vertex: the graphics thread
# fetches and copies each vertex of every draw, and that sets the frame time.
# UC1_DEDUPE=0: three of its own for each triangle.
DEDUPE = os.environ.get('UC1_DEDUPE', '1') == '1'


def same(v):
    """What two corners must share to be one: place, texture spot, direction,
    light, and the flags after them."""
    m = math.sqrt(sum(c * c for c in v[2])) or 1.0
    lit = v[3] if len(v) > 3 else None
    return (tuple(round(c, 2) for c in v[0]), tuple(round(c, 4) for c in v[1]),
            tuple(round(c / m, 2) for c in v[2]),
            tuple(round(c, 2) for c in lit) if isinstance(lit, tuple) else lit) + tuple(v[4:])


def light_colour(hue, sat, bright):
    """UE2's FGetHSV: a light's colour from its hue, saturation (255 is
    white) and brightness."""
    b = bright * 1.4 / 255.0
    b = min(1.0, max(0.0, b * 0.70 / (0.01 + math.sqrt(b)))) if b > 0 else 0.0
    h = hue
    if h < 86:
        c = ((85 - h) / 85.0, h / 85.0, 0.0)
    elif h < 171:
        c = (0.0, (170 - h) / 85.0, (h - 85) / 85.0)
    else:
        c = ((h - 170) / 85.0, 0.0, (255 - h) / 84.0)
    return tuple((x + sat / 255.0 * (1 - x)) * b for x in c)


def _casters(lv):
    """Every drawn triangle of the level as an (n, 3, 3) array, for shadows."""
    import numpy as np
    if getattr(lv, '_casters', None) is None:
        tris = [[verts[i][0] for i in t] for k, (verts, ts) in lv.groups.items()
                if not k.endswith(('@sky', '@vcol')) for t in ts]
        tris += [[v[0] for v in t] for t in lv.shell]
        lv._casters = np.array(tris, np.float32).reshape(-1, 3, 3)
    return lv._casters


def _lit(P, L, T, lo, hi):
    """Which points P (n, 3) see the light at L: no triangle of T (m, 3, 3)
    crosses the segment between (Moller-Trumbore, either face)."""
    import numpy as np
    seen = np.ones(len(P), bool)
    if not len(T) or not len(P):
        return seen
    for size in (1024.0, 256.0):
        if len(P) < 2 or len(T) <= 64:
            break
        # by blocks of points, each against only the triangles that reach
        # into the box round it and the light (lo, hi: each triangle's box,
        # an axis a row); big blocks first, so the small ones have few to sift
        key = np.floor(P / size).astype(int)
        order = np.lexsort(key.T)
        cut = np.nonzero(np.any(np.diff(key[order], axis=0), axis=1))[0] + 1
        if size > 256 and not len(cut):
            continue
        for idx in np.split(order, cut):
            Q = P[idx]
            a, b = np.minimum(Q.min(0), L) - 1, np.maximum(Q.max(0), L) + 1
            k = np.nonzero((lo[0] <= b[0]) & (hi[0] >= a[0]) & (lo[1] <= b[1])
                           & (hi[1] >= a[1]) & (lo[2] <= b[2]) & (hi[2] >= a[2]))[0]
            if size > 256:
                seen[idx] = _lit(Q, L, T[k], lo[:, k], hi[:, k])
            else:
                seen[idx] = _segments(Q, L, T[k])
        return seen
    return _segments(P, L, T)


def _segments(P, L, T):
    import numpy as np
    seen = np.ones(len(P), bool)
    if not len(T):
        return seen
    # an axis at a time: numpy's cross and sum took five times as long
    A, E1, E2 = T[:, 0].T, (T[:, 1] - T[:, 0]).T, (T[:, 2] - T[:, 0]).T
    (e1x, e1y, e1z), (e2x, e2y, e2z) = E1, E2
    # small blocks stay in the processor's cache (and big ones crashed
    # Python on DM-Osiris2)
    step = max(1, 60000 // len(T))
    for k in range(0, len(P), step):
        O = P[k:k + step].T[:, :, None]                  # 3 of (b, 1)
        dx, dy, dz = (L[i] - O[i] for i in range(3))
        hx, hy, hz = dy * e2z - dz * e2y, dz * e2x - dx * e2z, dx * e2y - dy * e2x    # (b, m)
        a = e1x * hx + e1y * hy + e1z * hz
        ok = np.abs(a) > 1e-6
        f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
        sx, sy, sz = (O[i] - A[i] for i in range(3))
        u = f * (sx * hx + sy * hy + sz * hz)
        ok &= (u >= 0) & (u <= 1.001)
        qx, qy, qz = sy * e1z - sz * e1y, sz * e1x - sx * e1z, sx * e1y - sy * e1x
        v = f * (dx * qx + dy * qy + dz * qz)
        t = f * (e2x * qx + e2y * qy + e2z * qz)
        hit = ok & (v >= 0) & (u + v <= 1) & (t > 1e-3) & (t < 0.999)
        seen[k:k + step] = ~hit.any(1)
    return seen


def _sunlit(lv, P, d):
    """Which points P see a sun that shines along d: no solid triangle of the
    level lies back along d. In the plane across d, the triangles are sorted
    into squares, so each point meets only those over its own square."""
    import numpy as np
    size = 128.0
    d = d / np.linalg.norm(d)
    u = np.cross(d, (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0))
    u /= np.linalg.norm(u)
    M = np.stack([u, np.cross(d, u), d], 1)
    if not hasattr(lv, '_sun'):
        lv._sun = {}
    if tuple(d) not in lv._sun:
        tris = [[verts[i][0] for i in t] for k, (verts, ts) in lv.groups.items()
                if '@' not in k for t in ts]
        T = np.array(tris, float).reshape(-1, 3, 3) @ M
        lo = np.floor(T[:, :, :2].min(1) / size).astype(int)
        hi = np.floor(T[:, :, :2].max(1) / size).astype(int)
        cells = {}
        for k in range(len(T)):
            for x in range(lo[k, 0], hi[k, 0] + 1):
                for y in range(lo[k, 1], hi[k, 1] + 1):
                    cells.setdefault((x, y), []).append(k)
        lv._sun[tuple(d)] = T, cells
    T, cells = lv._sun[tuple(d)]
    Q = P @ M
    key = np.floor(Q[:, :2] / size).astype(int)
    seen = np.ones(len(P), bool)
    order = np.lexsort((key[:, 1], key[:, 0]))
    cut = np.nonzero(np.any(np.diff(key[order], axis=0), axis=1))[0] + 1
    for idx in np.split(order, cut) if len(order) else []:
        ts = cells.get(tuple(key[idx[0]]))
        if not ts:
            continue
        A, B, C = (T[ts][:, k][None] for k in range(3))
        q = Q[idx][:, None]
        side = lambda a, b, c: (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) \
            - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])
        area = side(A, B, C)
        ok = np.abs(area) > 1e-3
        area = np.where(ok, area, 1.0)
        a, b = side(B, C, q) / area, side(C, A, q) / area
        z = a * A[..., 2] + b * B[..., 2] + (1 - a - b) * C[..., 2]
        seen[idx] = ~(ok & (a >= 0) & (b >= 0) & (a + b <= 1) & (z < q[..., 2] - 1.0)).any(1)
    return seen


def bake_light(lv, verts, scale=1.0):
    """Vertex light from the map's Light actors, by the engine's own rule,
    checked on UC1's baked mesh corners (2026-12-28; five maps, one factor of
    1.97 to 1.99 for lamps and sun alike): the light's colour, straight by its
    brightness, times 2, times the facing, times 2x^3 - 3x^2 + 1 at x of its
    world radius, 25 * (LightRadius + 1). A spotlight fades to nothing at its
    cone's edge. A light hidden from a corner by any of the level's triangles
    adds nothing (UC1_SHADOWS=0 turns that off). Bytes B, G, R, A a vertex."""
    import numpy as np
    P = np.array([v[0] for v in verts], np.float32)
    N = np.array([v[2] for v in verts], np.float32)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-6)
    # The whole bake takes the baked meshes' scale (UC1_BAKED_SCALE), so BSP
    # and meshes agree.
    bs = float(os.environ.get('UC1_BAKED_SCALE', '1.0'))
    gain = float(os.environ.get('UC1_LIGHT_FIT', '1.98'))
    acc = np.zeros((len(verts), 3), np.float32)
    # the ambient light of the zone each corner is in: its nearest mesh's
    if any(max(c) > 0 for _, c in lv.spots):
        S = np.array([s for s, _ in lv.spots], np.float32)
        near = np.concatenate([((P[k:k + 4096, None] - S[None]) ** 2).sum(2).argmin(1)
                               for k in range(0, len(P), 4096)])
        acc += np.array([c for _, c in lv.spots], np.float32)[near]
    # corners with UC1's baked light keep it (times UC1_BAKED_SCALE); the
    # rest (BSP, terrain) get the Light actors below
    has = np.array([len(v) > 3 and v[3] is not None and not isinstance(v[3], str) for v in verts])
    bsp = np.array([len(v) > 3 and v[3] == 'bsp' for v in verts])
    land = np.array([len(v) > 3 and v[3] == 'land' for v in verts])
    # banners: UC1 lights them as they wave, from both sides and unshadowed
    cloth = np.array([len(v) > 3 and v[3] == 'cloth' for v in verts])
    special = np.zeros(len(verts), bool)
    for q in lv.special:
        q = np.array(q, np.float32)
        n = np.cross(q[1] - q[0], q[2] - q[0])
        n /= max(np.linalg.norm(n), 1e-6)
        special |= (bsp & (P >= q.min(0) - 1).all(1) & (P <= q.max(0) + 1).all(1)
                    & (np.abs((P - q[0]) @ n) < 1) & (np.abs(N @ n) > 0.99))
    shadows = os.environ.get('UC1_SHADOWS', '1') == '1'
    T = _casters(lv) if shadows else None
    if not hasattr(lv, '_near'):
        lv._near, lv._box = {}, None

    def one(a):
        L = np.array(vec(a['Location']), np.float32)
        r = 25.0 * (a.get('LightRadius', 0) + 1)
        d = L - P
        dist = np.maximum(np.linalg.norm(d, axis=1), 1e-3)
        x = np.clip(dist / r, 0, 1)
        f = 2 * x ** 3 - 3 * x ** 2 + 1
        fx = a.get('LightEffect')
        if fx != 'LE_NonIncidence':
            face = (d * N).sum(1) / dist
            f = f * np.clip(np.where(cloth, np.abs(face), face), 0, 1)
        if fx in ('LE_Spotlight', 'LE_StaticSpot'):
            axis = np.array(rotation(a.get('Rotation') or {})[0], np.float32)
            edge = 1 - (a.get('LightCone') or 128) / 256.0
            f = f * np.clip((-(d @ axis) / dist - edge) / (1 - edge), 0, 1) ** 2
        f = np.where(special == bool(a.get('bSpecialLit')), f, 0)
        if shadows:
            idx = np.nonzero((f > 0) & ~has & ~cloth)[0]
            if len(idx):
                # only triangles that reach into the light's sphere can cast
                # (found once a light, not again for every texture)
                if a['name'] not in lv._near:
                    if lv._box is None:
                        lv._box = T.min(1), T.max(1)
                    lo, hi = lv._box
                    k = (lo <= L + r).all(1) & (hi >= L - r).all(1)
                    lv._near[a['name']] = T[k], lo[k].T.copy(), hi[k].T.copy()
                # each corner starts a little off its surface, so it does not
                # shadow itself
                f[idx[~_lit(P[idx] + N[idx] * 2.0, L, *lv._near[a['name']])]] = 0
        return f

    def colour(a):
        full = light_colour(a.get('LightHue', 0), a.get('LightSaturation', 255), 255)
        return np.array(full, np.float32) * (a.get('LightBrightness', 64) / 255.0) * gain
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(int(os.environ.get('UC1_THREADS', '6'))) as pool:
        for a, f in zip(lv.lights, pool.map(one, lv.lights)):
            acc += f[:, None] * colour(a)
    for a in lv.suns:
        # no falloff
        d = np.array(rotation(a.get('Rotation') or {})[0])
        f = np.clip(np.where(cloth, np.abs(N @ d), -(N @ d)), 0, 1)
        idx = np.nonzero((f > 0) & ~has & ~cloth)[0]
        if shadows and len(idx):
            f[idx[~_sunlit(lv, P[idx] + N[idx] * 2.0, d)]] = 0
        acc += f[:, None] * colour(a)
    acc *= bs
    # (by eye on Lost Faith's: unlike baked meshes, their light isn't doubled)
    acc[cloth] *= 0.5
    # BSP is lit by lightmaps in UC1: its pixels over its texture, on five
    # maps (6300 of them, fog taken off), come out a little under the meshes'
    # light, over a small floor.
    acc[bsp] = acc[bsp] * float(os.environ.get('UC1_BSP_SCALE', '0.86')) + float(os.environ.get('UC1_BSP_FLOOR', '0.03'))
    # terrain takes 0.6 of it (0.60 on Flux2's snow, 0.56 and 0.60 on Antalus)
    acc[land] *= float(os.environ.get('UC1_LAND_SCALE', '0.6'))
    # and never goes black: 0.11 to 0.16 where no light reaches it on Maul,
    # Sun Temple and Kalendra
    acc[land] = np.sqrt(acc[land] ** 2 + 0.10 ** 2)
    if has.any():
        acc[has] = np.array([v[3] for v, h in zip(verts, has) if h], np.float32) * bs
    c = np.clip(acc * scale * 255, 0, 255).astype(np.uint8)
    out = np.full((len(verts), 4), 255, np.uint8)
    out[:, 3] = [int(255 * v[5] + 0.5) if len(v) > 5 else 255 for v in verts]
    out[:, 0], out[:, 1], out[:, 2] = c[:, 2], c[:, 1], c[:, 0]
    return out.tobytes()


OUTSKIRTS = 2500        # past this from where players walk, pieces may grow


def subdivide(t, edge, out, field=None):
    """Halve a triangle's edges until none is longer than edge, or, far from
    field (the box players walk in), than half the way there: the
    desert round DOM-Deserted took 414000 triangles. An edge is judged by
    itself alone, so neighbours split alike and no crack opens."""
    def over(a, b):
        most = edge
        if field:
            d = math.dist([(p + q) / 2 for p, q in zip(a[0], b[0])],
                          [min(max((p + q) / 2, lo), hi) for p, q, (lo, hi) in zip(a[0], b[0], field)])
            most = max(edge, (d - OUTSKIRTS) / 2)
        n = math.dist(a[0], b[0])
        return n if n > most else 0     # (the longest first: slivers otherwise)
    stack = [t]
    while stack:
        t = stack.pop()
        ls = [over(t[i], t[(i + 1) % 3]) for i in range(3)]
        i = max(range(3), key=ls.__getitem__)
        if not ls[i]:
            out.append(t)
            continue
        a, b, c = t[i], t[(i + 1) % 3], t[(i + 2) % 3]
        m = (tuple((a[0][k] + b[0][k]) / 2 for k in range(3)),
             tuple((a[1][k] + b[1][k]) / 2 for k in range(2)), a[2])
        stack.append((a, m, c))
        stack.append((m, b, c))


class Shade:
    """A mesh actor's UV2Texture: shadows painted for the whole mesh, laid
    over it by its second texture coordinates. UC1 draws the mesh times twice
    this picture (fitted to 986 of its pixels in Molten's water cave). UC2's
    meshes have no room for it, so it goes into the corners' light, with the
    triangles split where its shapes would be lost: at edges over
    UC1_UV2_EDGE units along which it strays from a straight blend of the
    ends by more than UC1_UV2_TOL (splitting every edge cost 1 to 2 ms a
    frame)."""
    def __init__(self, lv, tex, mesh):
        import numpy as np
        from PIL import Image
        self.edge = float(os.environ.get('UC1_UV2_EDGE', '64'))
        self.tol = float(os.environ.get('UC1_UV2_TOL', '0.04'))
        self.uv = np.load(os.path.join(lv.out, 'staticmeshes', mesh + '.uv.npy'))[1].tolist()
        self.im = np.asarray(Image.open(os.path.join(lv.out, lv.texs[tex]['png'])).convert('RGB'), np.float32) / 127.5
        self.size, self.im, self.seen = self.im.shape[:2], self.im.tolist(), {}

    def split(self, w, ix):
        """Corners (pos, uv, normal, light, second uv), three a triangle.
        An edge of the mesh is judged by itself alone, so neighbours split
        alike and no crack opens; a new edge inside the triangle splits only
        as its triangle's longest, or slivers would split without end."""
        out, stack = [], [([tuple(v[:4]) + (tuple(self.uv[i]),) for v, i in zip(w, ix)], (True,) * 3)]
        while stack:
            t, rim = stack.pop()
            n = [math.dist(t[i][0], t[(i + 1) % 3][0]) for i in range(3)]
            ls = [self.strays(t[i], t[(i + 1) % 3]) if rim[i] or n[i] >= max(n) else 0 for i in range(3)]
            i = max(range(3), key=ls.__getitem__)
            if not ls[i]:
                out += t
                continue
            if len(stack) + len(out) > 30000:
                raise RuntimeError('UV2 split ran away')
            a, b, c = t[i], t[(i + 1) % 3], t[(i + 2) % 3]
            m = tuple(tuple((x + y) / 2 for x, y in zip(p, q)) for p, q in zip(a, b))
            stack += [([a, m, c], (rim[i], False, rim[(i + 2) % 3])), ([m, b, c], (rim[i], rim[(i + 1) % 3], False))]
        return out

    def strays(self, a, b):
        """The length of an edge that needs a corner in the middle, or 0."""
        n = math.dist(a[0], b[0])
        if n <= self.edge:
            return 0
        key = (a[0], b[0], a[4], b[4]) if a[0] < b[0] else (b[0], a[0], b[4], a[4])
        if key not in self.seen:
            self.seen[key] = n if self.bent(a, b) else 0
        return self.seen[key]

    def bent(self, a, b):
        mix = lambda k: tuple(tuple(x + (y - x) * k for x, y in zip(p, q)) for p, q in zip(a, b))
        ca, cb = self.colour(a), self.colour(b)
        for k in (0.5, 0.25, 0.75):
            if max(abs(c - x - (y - x) * k) for c, x, y in zip(self.colour(mix(k)), ca, cb)) > self.tol:
                return True
        return False

    def colour(self, c):
        """The corner's light times twice the picture there (bilinear)."""
        h, w = self.size
        x, y = c[4][0] * w - 0.5, c[4][1] * h - 0.5
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        p, q = self.im[y0 % h], self.im[(y0 + 1) % h]
        p0, p1, q0, q1 = p[x0 % w], p[(x0 + 1) % w], q[x0 % w], q[(x0 + 1) % w]
        return tuple(c[3][k] * ((p0[k] * (1 - fx) + p1[k] * fx) * (1 - fy) + (q0[k] * (1 - fx) + q1[k] * fx) * fy)
                     for k in range(3))


def fix_normals(t):
    """A face normal for corners the OBJ gave none."""
    if all(v[2] is not None for v in t):
        return t
    a, b, c = (v[0] for v in t)
    u = [b[i] - a[i] for i in range(3)]
    w = [c[i] - a[i] for i in range(3)]
    n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
    return tuple((v[0], v[1], v[2] if v[2] is not None else n) + tuple(v[3:]) for v in t)


def load(out, m, cache=None):
    lv = Level(out, m)
    lv.bsp()
    if os.environ.get('UC1_TERRAIN', '1') == '1':
        lv.terrain()
    lv.actors()
    if os.environ.get('UC1_WATER', '1') == '1':
        lv.fluids(cache or '_uc1water')
    return lv


if __name__ == '__main__':
    lv = load(sys.argv[1], sys.argv[2])
    total = 0
    for tex, verts, tris in lv.chunks():
        lo, hi, c, e, r = uc2mesh.bounds(verts)
        total += len(tris)
        print('%-50s %6d tris  box %s..%s' % (tex, len(tris), [round(x) for x in lo],
                                               [round(x) for x in hi]))
    print('%d chunks, %d triangles; no texture for: %s' % (
        len(lv.chunks()), total, lv.missing))
