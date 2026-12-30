# SPDX-License-Identifier: GPL-3.0-or-later
# AKIŞ C++ — Blender köprüsü.
#
# Bu eklenti Blender Python API'sini kullandığı için GPL-3.0-or-later lisanslıdır.
# Çekirdek görüntüleyici (libakis.so) ayrı bir programdır ve CC0 1.0 (kamu malı) lisanslıdır;
# köprü onu yalnızca C arayüzü (ctypes) üzerinden çağırır, çekirdeğe Blender kodu girmez.
#
# Fark motoru (kareler arası):
#   * mesh verisi CRC ile karşılaştırılır; değişmeyen mesh yeniden gönderilmez (GPU kopyası korunur)
#   * aynı boyutta değişen mesh yerinde güncellenir (yeni ayırma yok)
#   * sahneden kalkan mesh/dokular hemen bırakılır -> bellek kare sayısıyla büyümez

import ctypes
import math
import os
import zlib

import bpy
import numpy as np

# ------------------------------------------------------------------ C arayüzü


class Material(ctypes.Structure):
    _fields_ = [("base", ctypes.c_float * 4), ("rough", ctypes.c_float), ("metal", ctypes.c_float),
                ("ior", ctypes.c_float), ("opacity", ctypes.c_float), ("emit", ctypes.c_float * 3),
                ("tex_base", ctypes.c_int), ("tex_rough", ctypes.c_int), ("tex_metal", ctypes.c_int),
                ("tex_normal", ctypes.c_int), ("tex_emit", ctypes.c_int), ("tex_occl", ctypes.c_int),
                ("rough_channel", ctypes.c_int), ("metal_channel", ctypes.c_int),
                ("transmission", ctypes.c_float), ("absorb_dist", ctypes.c_float)]


class Light(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("color", ctypes.c_float * 3), ("intensity", ctypes.c_float),
                ("radius", ctypes.c_float), ("width", ctypes.c_float), ("height", ctypes.c_float),
                ("angle_deg", ctypes.c_float), ("cone_deg", ctypes.c_float), ("softness", ctypes.c_float),
                ("xform", ctypes.c_float * 16), ("shadow", ctypes.c_int)]


class Settings(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("iterations", ctypes.c_int), ("superfast", ctypes.c_int),
                ("denoiser", ctypes.c_int), ("low_vram", ctypes.c_int), ("gi_res", ctypes.c_int), ("shadow_res", ctypes.c_int),
                ("hair_blur", ctypes.c_float), ("dof", ctypes.c_int), ("use_lut", ctypes.c_int)]


DENOISER_NONE, DENOISER_NATIVE = 0, 1


_F = ctypes.POINTER(ctypes.c_float)
_U32 = ctypes.POINTER(ctypes.c_uint32)
_lib = None


def lib_path():
    env = os.environ.get("AKIS_LIB")
    if env and os.path.isfile(env):
        return env
    here = os.path.join(os.path.dirname(__file__), "lib", "libakis.so")
    return here


def load_lib():
    global _lib
    if _lib is not None:
        return _lib
    L = ctypes.CDLL(lib_path())
    P, I, V, S = ctypes.c_void_p, ctypes.c_int, None, ctypes.c_size_t
    sig = {
        "akis_version": (ctypes.c_char_p, []),
        "akis_physical_memory": (S, []),
        "akis_default_settings": (V, [ctypes.POINTER(Settings)]),
        "akis_default_material": (V, [ctypes.POINTER(Material)]),
        "akis_scene_new": (P, [S]),
        "akis_scene_free": (V, [P]),
        "akis_scene_set_ram_budget": (V, [P, S]),
        "akis_scene_set_up_axis_z": (V, [P, I]),
        "akis_scene_ram_bytes": (S, [P]),
        "akis_scene_load_usd": (I, [P, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, I]),
        "akis_add_mesh": (I, [P, _F, _F, _F, ctypes.c_uint32, _U32, ctypes.c_uint32]),
        "akis_update_mesh": (I, [P, I, _F, _F, _F, ctypes.c_uint32, _U32, ctypes.c_uint32]),
        "akis_drop_mesh": (V, [P, I]),
        "akis_add_texture": (I, [P, I, I, P, I, I]),
        "akis_drop_texture": (V, [P, I]),
        "akis_add_material": (I, [P, ctypes.POINTER(Material)]),
        "akis_set_material": (I, [P, I, ctypes.POINTER(Material)]),
        "akis_add_instance": (I, [P, I, I, _F, I, I]),
        "akis_clear_instances": (V, [P]),
        "akis_add_light": (I, [P, ctypes.POINTER(Light)]),
        "akis_clear_lights": (V, [P]),
        "akis_set_camera": (V, [P, _F, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float,
                                ctypes.c_float, I, ctypes.c_float]),
        "akis_set_environment": (V, [P, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, I, _F]),
        "akis_set_fog": (V, [P] + [ctypes.c_float] * 10),
        "akis_add_curves": (I, [P, _F, ctypes.c_uint32, _U32, ctypes.c_uint32, I, _F, I, ctypes.c_float, ctypes.c_float, I]),
        "akis_clear_curves": (V, [P]),
        "akis_add_fog_volume": (I, [P, _F] + [ctypes.c_float] * 8),
        "akis_clear_fog_volumes": (V, [P]),
        "akis_renderer_new": (P, [ctypes.c_char_p, I]),
        "akis_renderer_free": (V, [P]),
        "akis_renderer_release": (V, [P]),
        "akis_render": (I, [P, P, ctypes.POINTER(Settings), P, _F, _F, ctypes.c_char_p, I]),
        "akis_last_stats": (V, [P, P, ctypes.c_double * 8]),
    }
    for name, (res, args) in sig.items():
        f = getattr(L, name)
        f.restype = res
        f.argtypes = args
    _lib = L
    return L


def fptr(a):
    return a.ctypes.data_as(_F) if a is not None else None


def mat16(m):
    """Blender Matrix (satır-öncelikli erişim) -> sütun-öncelikli 16 float."""
    a = (ctypes.c_float * 16)()
    for c in range(4):
        for r in range(4):
            a[c * 4 + r] = m[r][c]
    return a


# ------------------------------------------------------------------ durum (oturum boyunca kalıcı)


class State:
    def __init__(self):
        self.L = load_lib()
        self.scene = None
        self.renderer = None
        self.meshes = {}      # anahtar -> [(mesh_id, mat_slot, crc, nverts, nidx)]
        self.free_ids = []
        self.textures = {}    # görüntü adı -> (tex_id, imza)
        self.materials = {}   # malzeme adı -> mat_id
        self.ram_budget = None

    def ensure(self, budget):
        if self.scene is None:
            self.scene = self.L.akis_scene_new(budget)
            self.L.akis_scene_set_up_axis_z(self.scene, 1)
        if budget != self.ram_budget:
            self.L.akis_scene_set_ram_budget(self.scene, budget)
            self.ram_budget = budget
        if self.renderer is None:
            err = ctypes.create_string_buffer(512)
            self.renderer = self.L.akis_renderer_new(err, 512)
            if not self.renderer:
                raise RuntimeError("AKIŞ GPU: " + err.value.decode("utf-8", "replace"))

    def free(self):
        if self.renderer:
            self.L.akis_renderer_free(self.renderer)
        if self.scene:
            self.L.akis_scene_free(self.scene)
        self.__init__()

    # ---- dokular
    def texture(self, img):
        if img is None or img.size[0] == 0:
            return -1
        try:
            if not img.has_data:
                img.pixels[0]   # yüklemeyi tetikle
        except Exception:
            return -1
        sig = (img.size[0], img.size[1], img.is_float, img.colorspace_settings.name, getattr(img, "is_dirty", False))
        old = self.textures.get(img.name)
        if old and old[1] == sig:
            return old[0]
        if old:
            self.L.akis_drop_texture(self.scene, old[0])
        w, h = img.size
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
        px = px.reshape(h, w, 4)[::-1]   # Blender: alt satır ilk -> üst satır ilk
        cs = img.colorspace_settings.name
        if img.is_float:
            buf = np.ascontiguousarray(px, np.float32)
            tid = self.L.akis_add_texture(self.scene, w, h, buf.ctypes.data, 1, 0)
        else:
            buf = np.ascontiguousarray(np.clip(px * 255.0 + 0.5, 0, 255).astype(np.uint8))
            tid = self.L.akis_add_texture(self.scene, w, h, buf.ctypes.data, 0, 1 if cs == "sRGB" else 0)
        self.textures[img.name] = (tid, sig)
        return tid

    # ---- malzemeler (Principled BSDF)
    def material(self, mat):
        m = Material()
        self.L.akis_default_material(ctypes.byref(m))
        if mat is not None:
            c = mat.diffuse_color
            m.base[:] = (c[0], c[1], c[2], 1.0)
            m.rough = mat.roughness
            m.metal = mat.metallic
            bsdf = principled(mat)
            if bsdf is not None:
                def inp(name):
                    return bsdf.inputs.get(name)

                def tex_of(sock):
                    if sock is None or not sock.is_linked:
                        return None
                    n = sock.links[0].from_node
                    if n.type == "NORMAL_MAP":
                        return tex_of(n.inputs.get("Color"))
                    if n.type in {"SEPARATE_COLOR", "SEPRGB", "SEPARATE_RGB"}:
                        return tex_of(n.inputs[0])
                    return n.image if n.type == "TEX_IMAGE" else None

                def chan_of(sock):
                    if sock is None or not sock.is_linked:
                        return 0
                    ln = sock.links[0]
                    if ln.from_node.type in {"SEPARATE_COLOR", "SEPRGB", "SEPARATE_RGB"}:
                        return {"Red": 0, "R": 0, "Green": 1, "G": 1, "Blue": 2, "B": 2}.get(ln.from_socket.name, 0)
                    return 3 if ln.from_socket.name == "Alpha" else 0

                bc = inp("Base Color")
                if bc is not None:
                    img = tex_of(bc)
                    if img is not None:
                        m.tex_base = self.texture(img)
                        m.base[:] = (1.0, 1.0, 1.0, 1.0)
                    elif not bc.is_linked:
                        v = bc.default_value
                        m.base[:] = (v[0], v[1], v[2], 1.0)
                for name, attr, tattr, cattr in (("Roughness", "rough", "tex_rough", "rough_channel"),
                                                  ("Metallic", "metal", "tex_metal", "metal_channel")):
                    s = inp(name)
                    if s is None:
                        continue
                    img = tex_of(s)
                    if img is not None:
                        setattr(m, tattr, self.texture(img))
                        setattr(m, cattr, chan_of(s))
                        setattr(m, attr, 1.0)
                    elif not s.is_linked:
                        setattr(m, attr, float(s.default_value))
                a = inp("Alpha")
                if a is not None and not a.is_linked:
                    m.opacity = float(a.default_value)
                t = inp("Transmission Weight") or inp("Transmission")
                if t is not None and not t.is_linked and t.default_value > 0.0:
                    m.transmission = float(t.default_value)   # cam/sıvı: ekran uzayı kırılma + soğurma
                    m.absorb_dist = 1.0
                    vn = volume_node(mat.node_tree, "OUTPUT_MATERIAL")
                    if vn is not None:   # sıvı: Volume Absorption/Principled Volume -> soğurma rengi ve mesafesi
                        dens, vcol, _g, _e = volume_params(vn)
                        if vn.type == "VOLUME_ABSORPTION":
                            c = vn.inputs["Color"].default_value
                            vcol = (c[0], c[1], c[2])
                        m.absorb_dist = 1.0 / max(dens, 1e-3)
                        m.base[:] = (m.base[0] * vcol[0], m.base[1] * vcol[1], m.base[2] * vcol[2], 1.0)
                i = inp("IOR")
                if i is not None and not i.is_linked:
                    m.ior = float(i.default_value)
                ec, es = inp("Emission Color") or inp("Emission"), inp("Emission Strength")
                k = float(es.default_value) if es is not None and not es.is_linked else 1.0
                if ec is not None:
                    img = tex_of(ec)
                    if img is not None:
                        m.tex_emit = self.texture(img)
                        m.emit[:] = (k, k, k)
                    elif not ec.is_linked:
                        v = ec.default_value
                        m.emit[:] = (v[0] * k, v[1] * k, v[2] * k)
                n = inp("Normal")
                img = tex_of(n)
                if img is not None:
                    m.tex_normal = self.texture(img)
        key = mat.name if mat is not None else "__varsayılan__"
        mid = self.materials.get(key)
        if mid is None:
            mid = self.L.akis_add_material(self.scene, ctypes.byref(m))
            self.materials[key] = mid
        else:
            self.L.akis_set_material(self.scene, mid, ctypes.byref(m))
        return mid

    # ---- mesh: köşe = döngü (loop), malzeme yuvası başına ayrı mesh
    def mesh(self, key, obj):
        try:
            me = obj.to_mesh()
        except RuntimeError:
            return []
        if me is None:
            return []
        try:
            me.calc_loop_triangles()
            nt = len(me.loop_triangles)
            if nt == 0:
                return []
            nl = len(me.loops)
            tri = np.empty(nt * 3, np.uint32)
            me.loop_triangles.foreach_get("loops", tri)
            tmat = np.empty(nt, np.int32)
            me.loop_triangles.foreach_get("material_index", tmat)
            lv = np.empty(nl, np.int32)
            me.loops.foreach_get("vertex_index", lv)
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            pos = co.reshape(-1, 3)[lv]
            nor = np.empty(nl * 3, np.float32)
            me.corner_normals.foreach_get("vector", nor)
            nor = nor.reshape(-1, 3)
            uv = None
            if me.uv_layers.active is not None:
                uv = np.empty(nl * 2, np.float32)
                me.uv_layers.active.uv.foreach_get("vector", uv)
                uv = uv.reshape(-1, 2)
            slots = [s.material for s in obj.material_slots] or [None]
            out = []
            parts = np.unique(tmat)
            for mi in parts:
                sel = tri.reshape(-1, 3)[tmat == mi].reshape(-1)
                if len(parts) == 1:
                    idx, P, N, U = sel, pos, nor, uv
                else:
                    used, idx = np.unique(sel, return_inverse=True)
                    idx = idx.astype(np.uint32)
                    P, N, U = pos[used], nor[used], (uv[used] if uv is not None else None)
                P = np.ascontiguousarray(P, np.float32)
                N = np.ascontiguousarray(N, np.float32)
                U = np.ascontiguousarray(U, np.float32) if U is not None else None
                idx = np.ascontiguousarray(idx, np.uint32)
                crc = zlib.crc32(P.tobytes(), zlib.crc32(N.tobytes(), zlib.crc32(idx.tobytes())))
                if U is not None:
                    crc = zlib.crc32(U.tobytes(), crc)
                out.append((int(mi), P, N, U, idx, crc))
            mat_of = lambda mi: slots[mi] if 0 <= mi < len(slots) else None
            return [(mi, P, N, U, idx, crc, mat_of(mi)) for (mi, P, N, U, idx, crc) in out]
        finally:
            obj.to_mesh_clear()

    def sync_mesh(self, key, obj):
        parts = self.mesh(key, obj)
        old = self.meshes.get(key, [])
        res = []
        for k, (mi, P, N, U, idx, crc, mat) in enumerate(parts):
            nv, ni = len(P), len(idx)
            if k < len(old):
                mid, _, ocrc, onv, oni = old[k]
                if ocrc != crc:   # değişti: aynı boyutta yerinde, değilse yeniden kur
                    self.L.akis_update_mesh(self.scene, mid, fptr(P), fptr(N), fptr(U), nv, idx.ctypes.data_as(_U32), ni)
            else:
                if self.free_ids:
                    mid = self.free_ids.pop()
                    self.L.akis_update_mesh(self.scene, mid, fptr(P), fptr(N), fptr(U), nv, idx.ctypes.data_as(_U32), ni)
                else:
                    mid = self.L.akis_add_mesh(self.scene, fptr(P), fptr(N), fptr(U), nv, idx.ctypes.data_as(_U32), ni)
            res.append((mid, mi, crc, nv, ni, mat))
        for (mid, *_rest) in old[len(parts):]:
            self.L.akis_drop_mesh(self.scene, mid)
            self.free_ids.append(mid)
        self.meshes[key] = [(a, b, c, d, e) for (a, b, c, d, e, _m) in res]
        return res

    # ---- tüm sahne
    def sync(self, depsgraph, scene):
        L = self.L
        L.akis_clear_instances(self.scene)
        L.akis_clear_lights(self.scene)
        L.akis_clear_fog_volumes(self.scene)
        L.akis_clear_curves(self.scene)
        self._mat_frame = {}
        seen = set()
        cache = {}
        for inst in depsgraph.object_instances:
            ob = inst.object
            if ob.type == "LIGHT":
                self.light(ob, inst.matrix_world)
                continue
            if ob.type == "CURVES":
                self.hair_curves(ob, inst.matrix_world)
                continue
            if ob.type == "MESH" and not inst.is_instance:
                self.particle_hair(ob, inst.matrix_world)
            if ob.type not in {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES"} or ob.type == "CURVES":
                continue
            vol = self.fog_volume(ob, inst.matrix_world)
            if vol:
                continue
            key = ob.name
            if key not in cache:
                cache[key] = self.sync_mesh(key, ob)
                seen.add(key)
            parts = cache[key]
            if not parts:
                continue
            m16 = mat16(inst.matrix_world)
            shadow = 1 if getattr(ob, "visible_shadow", True) else 0
            camera = 1 if getattr(ob, "visible_camera", True) else 0
            for (mid, mi, _crc, _nv, _ni, mat) in parts:
                mk = mat.name if mat is not None else None
                if mk not in self._mat_frame:
                    self._mat_frame[mk] = self.material(mat)
                L.akis_add_instance(self.scene, mid, self._mat_frame[mk], m16, shadow, camera)
        # sahneden kalkan mesh'leri bırak
        for key in list(self.meshes.keys()):
            if key not in seen:
                for (mid, *_r) in self.meshes.pop(key):
                    L.akis_drop_mesh(self.scene, mid)
                    self.free_ids.append(mid)
        self.camera(scene)
        self.world(scene.world)

    def fog_volume(self, ob, mw):
        """Yüzeyi olmayan, Volume çıkışlı malzemeli nesne -> yerel sis kutusu (sınır kutusu)."""
        if ob.type != "MESH" or not ob.material_slots:
            return False
        mat = ob.material_slots[0].material
        if mat is None or not mat.node_tree:
            return False
        n = volume_node(mat.node_tree, "OUTPUT_MATERIAL")
        if n is None:
            return False
        out = next((x for x in mat.node_tree.nodes if x.type == "OUTPUT_MATERIAL" and x.is_active_output), None)
        if out is not None and out.inputs["Surface"].is_linked:
            return False
        from mathutils import Matrix, Vector
        bb = [Vector(c) for c in ob.bound_box]
        lo = Vector((min(c.x for c in bb), min(c.y for c in bb), min(c.z for c in bb)))
        hi = Vector((max(c.x for c in bb), max(c.y for c in bb), max(c.z for c in bb)))
        ctr, half = (lo + hi) * 0.5, (hi - lo) * 0.5
        m = mw @ Matrix.Translation(ctr) @ Matrix.Diagonal((max(half.x, 1e-4), max(half.y, 1e-4), max(half.z, 1e-4), 1.0))
        d, col, g, em = volume_params(n)
        self.L.akis_add_fog_volume(self.scene, mat16(m), d, g, col[0], col[1], col[2], em[0], em[1], em[2])
        return True

    # ---- saç: yeni Curves nesneleri (geometri düğümleri çocukları dahil, değerlendirilmiş)
    def hair_curves(self, ob, mw):
        cv = ob.data
        npt, nc = len(cv.points), len(cv.curves)
        if npt < 2 or nc == 0:
            return
        pos = np.empty(npt * 3, np.float32)
        cv.points.foreach_get("position", pos)
        rad = np.full(npt, 0.005, np.float32)
        if "radius" in cv.attributes:
            cv.attributes["radius"].data.foreach_get("value", rad)
        off = np.empty(nc + 1, np.int32)
        cv.curve_offset_data.foreach_get("value", off)
        cnt = np.ascontiguousarray(np.diff(off).astype(np.uint32))
        p4 = np.ascontiguousarray(np.concatenate([pos.reshape(-1, 3), rad.reshape(-1, 1)], axis=1).astype(np.float32))
        mat = ob.material_slots[0].material if ob.material_slots else None
        mid = self.hair_material(mat)
        self.L.akis_add_curves(self.scene, fptr(p4), npt, cnt.ctypes.data_as(_U32), nc, mid, mat16(mw), 0, 0.0, 0.0, 1)

    # ---- eski parçacık saçı: ana teller dışa aktarılır, çocuklar GPU'da (Blender "Simple" benzeri) üretilir
    def particle_hair(self, ob, mw):
        for ps in ob.particle_systems:
            st = ps.settings
            if st.type != "HAIR" or not st.render_type == "PATH" or len(ps.particles) == 0:
                continue
            steps = 2 ** st.render_step + 1
            parts = ps.particles
            n = len(parts)
            pts = np.empty((n * steps, 4), np.float32)
            inv = mw.inverted()
            k = 0
            for i in range(n):
                for j in range(steps):
                    co = inv @ ps.co_hair(ob, particle_no=i, step=j)
                    pts[k, :3] = co
                    k += 1
            # kökten uca incelme (Blender saç şekli: kök/uç yarıçapı)
            root = getattr(st, "root_radius", 1.0) * getattr(st, "radius_scale", 0.01) * 0.5
            tip = getattr(st, "tip_radius", 0.0) * getattr(st, "radius_scale", 0.01) * 0.5
            t = np.tile(np.linspace(0, 1, steps, dtype=np.float32), n)
            pts[:, 3] = root + (tip - root) * t
            cnt = np.full(n, steps, np.uint32)
            mat = ob.material_slots[st.material - 1].material if 0 < st.material <= len(ob.material_slots) else None
            mid = self.hair_material(mat)
            ch = st.rendered_child_count if st.child_type != "NONE" else 0
            cr = st.child_radius if st.child_type != "NONE" else 0.0
            cl = max(0.0, st.clump_factor) if st.child_type != "NONE" else 0.0
            p4 = np.ascontiguousarray(pts)
            self.L.akis_add_curves(self.scene, fptr(p4), n * steps, cnt.ctypes.data_as(_U32), n, mid, mat16(mw), ch, cr, cl, 1)

    def hair_material(self, mat):
        """Principled Hair BSDF -> taban rengi (doğrudan renk ya da melanin yaklaşımı) + pürüzlülük."""
        m = Material()
        self.L.akis_default_material(ctypes.byref(m))
        m.base[:] = (0.3, 0.18, 0.09, 1.0)
        m.rough = 0.35
        if mat is not None and mat.node_tree:
            hb = next((n for n in mat.node_tree.nodes if n.type in {"BSDF_HAIR_PRINCIPLED", "BSDF_HAIR"}), None)
            if hb is not None:
                def v(name, d):
                    s = hb.inputs.get(name)
                    return d if s is None or s.is_linked else s.default_value
                mode = getattr(hb, "parametrization", "COLOR")
                if mode == "MELANIN":
                    mel, red = float(v("Melanin", 0.8)), float(v("Melanin Redness", 1.0))
                    # koyulaşma: melanin yoğunluğuyla üstel; kızıllık kırmızı/sarıyı korur
                    dark = math.exp(-4.0 * mel)
                    c = (0.95 * (dark + (1 - dark) * 0.18 * red), 0.8 * (dark + (1 - dark) * 0.08 * red), 0.6 * dark + 0.02)
                    m.base[:] = (c[0], c[1], c[2], 1.0)
                else:
                    c = v("Color", (0.3, 0.18, 0.09, 1.0))
                    m.base[:] = (c[0], c[1], c[2], 1.0)
                m.rough = float(v("Roughness", 0.3))
            else:
                bsdf = principled(mat)
                if bsdf is not None and not bsdf.inputs["Base Color"].is_linked:
                    c = bsdf.inputs["Base Color"].default_value
                    m.base[:] = (c[0], c[1], c[2], 1.0)
        key = "__saç__" + (mat.name if mat is not None else "")
        mid = self.materials.get(key)
        if mid is None:
            mid = self.L.akis_add_material(self.scene, ctypes.byref(m))
            self.materials[key] = mid
        else:
            self.L.akis_set_material(self.scene, mid, ctypes.byref(m))
        return mid

    def light(self, ob, mw):
        d = ob.data
        l = Light()
        k = d.energy * (2.0 ** getattr(d, "exposure", 0.0))
        l.color[:] = tuple(d.color)
        l.xform[:] = list(mat16(mw))
        l.shadow = 1 if getattr(d, "use_shadow", True) else 0
        l.cone_deg = 180.0
        PI = math.pi
        if d.type == "SUN":
            l.type, l.intensity, l.angle_deg = 0, k, math.degrees(d.angle)
        elif d.type in {"POINT", "SPOT"}:
            r = max(d.shadow_soft_size, 1e-3)
            l.type, l.radius = 1, r
            l.intensity = (k / (4.0 * PI)) / (PI * r * r)    # ışınım şiddeti P/4π -> yüzey parlaklığı
            if d.type == "SPOT":
                l.cone_deg = math.degrees(d.spot_size * 0.5)
                l.softness = d.spot_blend
        elif d.type == "AREA":
            sx = d.size
            sy = d.size_y if d.shape in {"RECTANGLE", "ELLIPSE"} else d.size
            if d.shape in {"DISK", "ELLIPSE"}:
                l.type, l.radius = 3, 0.5 * math.sqrt(sx * sy)
                l.intensity = (k / PI) / (PI * l.radius * l.radius)
            else:
                l.type, l.width, l.height = 2, sx, sy
                l.intensity = (k / PI) / max(sx * sy, 1e-6)
        self.L.akis_add_light(self.scene, ctypes.byref(l))

    def camera(self, scene):
        cam = scene.camera
        if cam is None:
            return
        c = cam.data
        r = scene.render
        w = r.resolution_x * r.resolution_percentage / 100.0
        h = r.resolution_y * r.resolution_percentage / 100.0
        aspect = (w * r.pixel_aspect_x) / max(h * r.pixel_aspect_y, 1e-6)
        fit = c.sensor_fit
        if fit == "VERTICAL":
            fov_y = 2 * math.atan(c.sensor_height * 0.5 / c.lens)
        elif fit == "HORIZONTAL" or aspect >= 1.0:
            fov_x = 2 * math.atan(c.sensor_width * 0.5 / c.lens)
            fov_y = 2 * math.atan(math.tan(fov_x * 0.5) / aspect)
        else:
            fov_y = 2 * math.atan(c.sensor_width * 0.5 / c.lens)
        ap_v = 2 * c.lens * math.tan(fov_y * 0.5)
        fstop, focus = 0.0, 0.0
        if c.dof.use_dof:
            fstop = c.dof.aperture_fstop
            if c.dof.focus_object is not None:
                focus = (c.dof.focus_object.matrix_world.translation - cam.matrix_world.translation).length
            else:
                focus = c.dof.focus_distance
        ortho = 1 if c.type == "ORTHO" else 0
        oh = c.ortho_scale / aspect if aspect >= 1.0 else c.ortho_scale
        # USD birimi: sahne biriminin onda biri (mm -> m/10)
        ap_tenths = ap_v * 0.001 / max(scene.unit_settings.scale_length, 1e-6) * 10.0
        self.L.akis_set_camera(self.scene, mat16(cam.matrix_world), fov_y, c.clip_start, c.clip_end, fstop, focus, ap_tenths, ortho, oh)

    def world(self, world):
        col, k, tex = (0.05, 0.05, 0.05), 1.0, -1
        if world is not None:
            col = tuple(world.color)
            if world.use_nodes and world.node_tree:
                out = next((n for n in world.node_tree.nodes if n.type == "OUTPUT_WORLD" and n.is_active_output), None)
                if out is not None and out.inputs["Surface"].is_linked:
                    bg = out.inputs["Surface"].links[0].from_node
                    if bg.type == "BACKGROUND":
                        cs = bg.inputs["Color"]
                        if cs.is_linked and cs.links[0].from_node.type == "TEX_ENVIRONMENT":
                            tex = self.texture(cs.links[0].from_node.image)
                            col = (1.0, 1.0, 1.0)
                        elif not cs.is_linked:
                            col = tuple(cs.default_value)[:3]
                        st = bg.inputs["Strength"]
                        k = float(st.default_value) if not st.is_linked else 1.0
        # dünya hacmi -> küresel sis
        fog = (0.0, (1.0, 1.0, 1.0), 0.0, (0.0, 0.0, 0.0))
        if world is not None and world.node_tree:
            vn = volume_node(world.node_tree, "OUTPUT_WORLD")
            if vn is not None:
                fog = volume_params(vn)
        d, fc, g, em = fog
        self.L.akis_set_fog(self.scene, d, 0.0, 0.0, g, fc[0], fc[1], fc[2], em[0], em[1], em[2])
        # Blender eş-dikdörtgen eşlemesi (Z yukarı) -> çekirdeğin Y yukarı eşlemesi
        m = (ctypes.c_float * 16)(*([0.0] * 16))
        m[1], m[6], m[8], m[15] = -1.0, 1.0, -1.0, 1.0   # Cycles: u = 0.5 - atan2(y, x) / 2π
        self.L.akis_set_environment(self.scene, col[0], col[1], col[2], k, tex, m)


def volume_node(tree, out_type):
    """Çıkış düğümünün Volume girişine bağlı Principled Volume / Volume Scatter düğümü."""
    if tree is None:
        return None
    out = next((n for n in tree.nodes if n.type == out_type and getattr(n, "is_active_output", True)), None)
    if out is None or "Volume" not in out.inputs or not out.inputs["Volume"].is_linked:
        return None
    n = out.inputs["Volume"].links[0].from_node
    return n if n.type in {"PRINCIPLED_VOLUME", "VOLUME_SCATTER", "VOLUME_ABSORPTION"} else None


def volume_params(n):
    """(yoğunluk, renk, anizotropi, emisyon) — bağlı girişlerde varsayılan değer kullanılır."""
    def val(name, d):
        s = n.inputs.get(name)
        return d if s is None or s.is_linked else s.default_value
    dens = float(val("Density", 1.0))
    col = tuple(val("Color", (0.5, 0.5, 0.5, 1.0)))[:3]
    if n.type == "VOLUME_ABSORPTION":
        col = (0.0, 0.0, 0.0)
    g = float(val("Anisotropy", 0.0))
    ek = float(val("Emission Strength", 0.0))
    ec = tuple(val("Emission Color", (1.0, 1.0, 1.0, 1.0)))[:3]
    return dens, col, g, tuple(c * ek * dens for c in ec)


def principled(mat):
    if not mat.use_nodes or mat.node_tree is None:
        return None
    out = next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if out is None or not out.inputs["Surface"].is_linked:
        return None
    n = out.inputs["Surface"].links[0].from_node
    for _ in range(8):   # karışım düğümlerinde ilk BSDF'yi izle
        if n.type == "BSDF_PRINCIPLED":
            return n
        if n.type in {"MIX_SHADER", "ADD_SHADER"}:
            nxt = None
            for s in n.inputs[1:] if n.type == "MIX_SHADER" else n.inputs:
                if s.is_linked:
                    nxt = s.links[0].from_node
                    if nxt.type == "BSDF_PRINCIPLED":
                        return nxt
            if nxt is None:
                return None
            n = nxt
        else:
            return None
    return None


_state = None


def state():
    global _state
    if _state is None:
        _state = State()
    return _state


# ------------------------------------------------------------------ Blender arayüzü


class AkisCppSettings(bpy.types.PropertyGroup):
    iterations: bpy.props.IntProperty(name="Yineleme", default=32, min=1, max=1024,
                                      description="Biriktirilen yineleme (örnek) sayısı")
    superfast: bpy.props.BoolProperty(name="Süper hızlı", default=False,
                                      description="İki aşamalı kip: tek yineleme + kenar yumuşatma (süzgeçle birlikte)")
    denoiser: bpy.props.EnumProperty(name="Gürültü giderici", default="AUTO", items=[
        ("AUTO", "Otomatik", "Süper hızlıda yerel süzgeç, değilse yok"),
        ("NONE", "Yok", "Süzgeç uygulanmaz"),
        ("NATIVE", "Yerel", "AKIŞ'ın G-tamponu yönlendirmeli süzgeci (GPU'da, çizimin içinde)"),
        ("BLENDER", "Blender", "Blender'ın Denoise düğümü: köprü normal/albedo geçişlerini yazar, birleştirici süzer")])
    low_ram: bpy.props.BoolProperty(name="Düşük RAM", default=False,
                                    description="RAM'in yalnızca %20'si ham; kalanı AKZ ile sıkıştırılmış")
    low_vram: bpy.props.BoolProperty(name="Düşük VRAM", default=False,
                                     description="Gölge 1024, GI 64, doku kenarı en çok 1024")
    gi_res: bpy.props.IntProperty(name="GI çözünürlüğü", default=0, min=0, max=256, description="0 = otomatik (128; düşük VRAM 64)")
    shadow_res: bpy.props.IntProperty(name="Gölge çözünürlüğü", default=0, min=0, max=8192, description="0 = otomatik")
    keep_data: bpy.props.BoolProperty(name="Veriyi koru", default=True,
                                      description="Kareler arasında GPU/RAM verisini koru (fark motoru)")


def _ensure_blender_denoise(scene):
    """Birleştiricide Render Katmanları -> Denoise -> çıkış zinciri yoksa kurar. Var olan bir düğüm ağacına dokunmaz."""
    try:
        tree = getattr(scene, "compositing_node_group", None)
        if tree is None:
            tree = bpy.data.node_groups.new("AKIŞ Denoise", "CompositorNodeTree")
            tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
            rl = tree.nodes.new("CompositorNodeRLayers")
            dn = tree.nodes.new("CompositorNodeDenoise")
            out = tree.nodes.new("NodeGroupOutput")
            rl.location, dn.location, out.location = (-400, 0), (0, 0), (300, 0)
            tree.links.new(rl.outputs["Image"], dn.inputs["Image"])
            for nm in ("Normal", "Albedo"):
                if rl.outputs.get("Denoising " + nm) is not None:
                    tree.links.new(rl.outputs["Denoising " + nm], dn.inputs[nm])
            tree.links.new(dn.outputs["Image"], out.inputs[0])
            scene.compositing_node_group = tree
            return True
        return any(n.bl_idname == "CompositorNodeDenoise" for n in tree.nodes)
    except Exception:
        return False


class AKIS_CPP_RenderEngine(bpy.types.RenderEngine):
    bl_idname = "AKIS_CPP"
    bl_label = "AKIŞ C++"
    bl_use_preview = False
    bl_use_postprocess = True
    bl_use_eevee_viewport = True

    def update_render_passes(self, scene=None, renderlayer=None):
        self.register_pass(scene, renderlayer, "Combined", 4, "RGBA", "COLOR")
        if scene is not None and scene.akis_cpp.denoiser == "BLENDER":
            self.register_pass(scene, renderlayer, "Denoising Normal", 3, "XYZ", "VECTOR")
            self.register_pass(scene, renderlayer, "Denoising Albedo", 3, "RGB", "COLOR")

    def render(self, depsgraph):
        scene = depsgraph.scene
        st_ = scene.akis_cpp
        r = scene.render
        w = int(r.resolution_x * r.resolution_percentage / 100)
        h = int(r.resolution_y * r.resolution_percentage / 100)
        S = state()
        L = S.L
        budget = L.akis_physical_memory() // 5 if st_.low_ram else 0
        try:
            S.ensure(budget)
            self.update_stats("AKIŞ C++", "sahne eşitleniyor")
            S.sync(depsgraph, scene)
            if self.test_break():
                return
            cfg = Settings()
            L.akis_default_settings(ctypes.byref(cfg))
            cfg.width, cfg.height = w, h
            cfg.iterations = st_.iterations
            cfg.superfast = 1 if st_.superfast else 0
            native = st_.denoiser == "NATIVE" or (st_.denoiser == "AUTO" and st_.superfast)
            cfg.denoiser = DENOISER_NATIVE if native else DENOISER_NONE
            cfg.low_vram = 1 if st_.low_vram else 0
            cfg.gi_res, cfg.shadow_res = st_.gi_res, st_.shadow_res
            cfg.use_lut = 0   # Blender renk yönetimi uygular
            blender_dn = st_.denoiser == "BLENDER"
            buf = np.empty(w * h * 4, np.float32)
            aux = np.empty(w * h * 6, np.float32) if blender_dn else None
            err = ctypes.create_string_buffer(512)
            self.update_stats("AKIŞ C++", "çiziliyor")
            if L.akis_render(S.renderer, S.scene, ctypes.byref(cfg), None, fptr(buf), fptr(aux), err, 512) != 0:
                self.report({"ERROR"}, "AKIŞ: " + err.value.decode("utf-8", "replace"))
                return
            res = self.begin_result(0, 0, w, h)
            lay = res.layers[0]
            lay.passes["Combined"].rect.foreach_set(buf)
            if blender_dn:
                a = aux.reshape(-1, 6)
                pn, pa = lay.passes.get("Denoising Normal"), lay.passes.get("Denoising Albedo")
                if pn is not None:
                    pn.rect.foreach_set(np.ascontiguousarray(a[:, 0:3]).ravel())
                if pa is not None:
                    pa.rect.foreach_set(np.ascontiguousarray(a[:, 3:6]).ravel())
                if not _ensure_blender_denoise(scene):
                    self.report({"WARNING"}, "AKIŞ: birleştiricide Denoise düğümü yok; Render Katmanları'nın Denoising Normal/Albedo çıktılarını bir Denoise düğümüne bağlayın")
            self.end_result(res)
            stats = (ctypes.c_double * 8)()
            L.akis_last_stats(S.renderer, S.scene, stats)
            self.update_stats("AKIŞ C++", "%.2f s (gölge %.2f, GI %.2f) | RAM %.0f MB ham, %.0f MB sıkışık" %
                              (stats[0], stats[1], stats[2], stats[6], stats[7]))
        except Exception as e:
            self.report({"ERROR"}, "AKIŞ: %s" % e)
        finally:
            if not st_.keep_data:
                S.free()


class AKIS_CPP_PT_settings(bpy.types.Panel):
    bl_label = "AKIŞ C++"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    COMPAT_ENGINES = {"AKIS_CPP"}

    @classmethod
    def poll(cls, context):
        return context.engine == "AKIS_CPP"

    def draw(self, context):
        s = context.scene.akis_cpp
        lay = self.layout
        lay.use_property_split = True
        lay.prop(s, "superfast")
        row = lay.row()
        row.enabled = not s.superfast
        row.prop(s, "iterations")
        lay.prop(s, "denoiser")
        col = lay.column(heading="Bellek")
        col.prop(s, "low_ram")
        col.prop(s, "low_vram")
        col.prop(s, "keep_data")
        lay.prop(s, "gi_res")
        lay.prop(s, "shadow_res")
        try:
            lay.label(text=state().L.akis_version().decode("utf-8"))
        except Exception as e:
            lay.label(text="libakis.so yüklenemedi: %s" % e, icon="ERROR")


def _panels():
    # Blender'ın standart panellerinden uygun olanları bu motora aç (malzeme, ışık, dünya, kamera)
    out = []
    for name in ("RENDER_PT_format", "RENDER_PT_color_management", "DATA_PT_lens", "DATA_PT_camera_dof",
                 "DATA_PT_light", "DATA_PT_EEVEE_light", "EEVEE_MATERIAL_PT_surface", "WORLD_PT_context_world",
                 "EEVEE_WORLD_PT_surface", "MATERIAL_PT_preview", "DATA_PT_camera"):
        p = getattr(bpy.types, name, None)
        if p is not None and hasattr(p, "COMPAT_ENGINES"):
            out.append(p)
    return out


classes = (AkisCppSettings, AKIS_CPP_RenderEngine, AKIS_CPP_PT_settings)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.akis_cpp = bpy.props.PointerProperty(type=AkisCppSettings)
    for p in _panels():
        p.COMPAT_ENGINES.add("AKIS_CPP")


def unregister():
    global _state
    for p in _panels():
        p.COMPAT_ENGINES.discard("AKIS_CPP")
    if _state is not None:
        _state.free()
        _state = None
    del bpy.types.Scene.akis_cpp
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
