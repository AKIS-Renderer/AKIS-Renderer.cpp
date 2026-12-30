# AKIŞ — GTX 1650 sınıfı kartlar için hibrit voksel ışık akışı render motoru
bl_info = {
    "name": "AKIŞ Render",
    "author": "AKIŞ",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "Render Özellikleri > Render Motoru > AKIŞ",
    "description": "Voksel ışık akışı GI, PCSS gölgeler, sıvılar ve hacimsel sis ile GPU render motoru",
    "category": "Render",
}

import os
import time
import traceback
import blf
import numpy as np
import bpy
import gpu
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty)
from gpu_extras.presets import draw_texture_2d
from mathutils import Vector

ENGINE_ID = 'AKIS'
_PERSIST = {}  # kalıcı veri: sahne adı -> AkisRenderer (kareler arası önbellek)


# ------------------------------------------------------------------ ayarlar

class AkisSceneSettings(bpy.types.PropertyGroup):
    samples: IntProperty(name="Örnek", default=16, min=1, max=1024,
                         description="Son render için örnek sayısı (kenar yumuşatma, yumuşak gölge ve sis gürültüsünü temizler)")
    viewport_samples: IntProperty(name="Görünüm Örneği", default=16, min=1, max=256)
    gi_resolution: EnumProperty(name="Işık Izgarası", default='128', items=[
        ('64', "64³", "Hızlı"), ('96', "96³", ""), ('128', "128³", "Dengeli (GTX 1650 için önerilen)"),
        ('160', "160³", "Yüksek"), ('192', "192³", "Çok yüksek (≈1 GB VRAM)")])
    viewport_gi_resolution: EnumProperty(name="Görünüm Izgarası", default='64', items=[
        ('48', "48³", ""), ('64', "64³", ""), ('96', "96³", ""), ('128', "128³", "")])
    gi_bounces: IntProperty(name="Sekme", default=2, min=0, max=6,
                            description="Işığın voksel ızgarasında kaç kez 'akacağı' (dolaylı sekme sayısı)")
    viewport_bounces: IntProperty(name="Görünüm Sekmesi", default=1, min=0, max=4)
    gi_range: FloatProperty(name="Işık Alanı", default=40.0, min=1.0, max=10000.0, unit='LENGTH',
                            description="Kameraya odaklı ışık ızgarasının en büyük boyutu")
    gi_intensity: FloatProperty(name="Dolaylı Işık", default=1.0, min=0.0, max=10.0)
    ao_strength: FloatProperty(name="Ortam Örtmesi", default=1.0, min=0.0, max=1.0,
                               description="Ekran uzayı örtme: ışık ızgarasının yakalayamadığı ince köşe/temas gölgeleri")
    ao_radius: FloatProperty(name="Örtme Yarıçapı", default=0.5, min=0.02, max=10.0, unit='LENGTH')
    specular_intensity: FloatProperty(name="Yansıma", default=1.0, min=0.0, max=4.0)
    shadow_resolution: EnumProperty(name="Gölge Çözünürlüğü", default='2048', items=[
        ('1024', "1024", ""), ('2048', "2048", ""), ('4096', "4096", "")])
    shadow_softness: FloatProperty(name="Yumuşaklık", default=1.0, min=0.0, max=4.0,
                                   description="Işık yarıçapına göre gölge yumuşaklığı çarpanı (PCSS)")
    use_ssr: BoolProperty(name="Ekran Uzayı Yansımaları", default=True)
    use_fog: BoolProperty(name="Sis", default=False)
    fog_density: FloatProperty(name="Yoğunluk", default=0.03, min=0.0, max=10.0, precision=4)
    fog_color: FloatVectorProperty(name="Saçılma Rengi", subtype='COLOR', default=(1.0, 1.0, 1.0), min=0.0, max=1.0)
    fog_absorption: FloatProperty(name="Soğurma", default=0.0, min=0.0, max=5.0)
    fog_height: FloatProperty(name="Taban Yüksekliği", default=0.0, unit='LENGTH')
    fog_falloff: FloatProperty(name="Yükseklik Azalması", default=0.15, min=0.0, max=10.0)
    fog_anisotropy: FloatProperty(name="Anizotropi", default=0.35, min=-0.95, max=0.95,
                                  description="Pozitif: ışık yönünde ileri saçılma (ışık hüzmeleri belirginleşir)")
    fog_noise: FloatProperty(name="Gürültü", default=0.0, min=0.0, max=1.0)
    fog_noise_scale: FloatProperty(name="Gürültü Ölçeği", default=0.35, min=0.001, max=100.0)
    fog_wind: FloatProperty(name="Rüzgar", default=0.4, min=0.0, max=20.0)
    fog_steps: IntProperty(name="Adım", default=48, min=8, max=128)
    fog_distance: FloatProperty(name="Uzaklık", default=120.0, min=1.0, max=100000.0, unit='LENGTH')
    use_dof: BoolProperty(name="Alan Derinliği (DOF)", default=True,
                          description="Kamerada Depth of Field açıksa odak bulanıklığı uygulanır")
    use_emit_lights: BoolProperty(name="Yayıcı Mesh'ler Işık Gibi", default=True,
                                  description="Güçlü yayıcı nesneleri gölge haritalı sanal ışıklara çevirir (ışık sızmasını önler)")
    use_node_glsl: BoolProperty(name="Piksel Başına Malzeme (Düğüm → GLSL)", default=True,
                                description="Malzeme ve dünya düğüm ağaçlarını GPU shader'ına derler: gürültü, bump, doku piksel başına hesaplanır")
    use_fake_fog: BoolProperty(name="Sahte Mesafe Sisini Tanı", default=True,
                               description="Malzemelerdeki 'kamera uzaklığı + Light Path' sis hilesini algılar ve ekran sisine çevirir")
    liquid_absorption: FloatProperty(name="Sıvı Soğurması", default=1.0, min=0.0, max=50.0,
                                     description="Taban rengi 1 metre kalınlıktaki sıvının rengi kabul edilir; bu çarpan derinliği ölçekler")
    hair_blur: FloatProperty(name="Saç Birleştirme", default=0.35, min=0.0, max=3.0,
                             description="Saç pikselleri saç yönünde kenar korumalı süzülür; tek tek şeritler akan bir kütleye kaynaşır (0 = kapalı)")
    hair_gpu_children: BoolProperty(name="Çocuk Saçlar GPU'da", default=True,
                                    description="Render sırasında Blender'ın çocuk saç yollarını CPU'da hesaplamasını engeller (çocukları AKIŞ GPU'da üretir). Büyük kürklerde GB'larca bellek ve saniyeler kazandırır")
    texture_budget: IntProperty(name="Doku Bütçesi (MB)", default=1024, min=64, max=16384,
                                description="Görüntü dokularına ayrılan GPU belleği; aşılırsa dokular otomatik küçültülür (4 GB kart için ~1024)")
    use_bloom: BoolProperty(name="Parlama (Bloom)", default=True)
    bloom_intensity: FloatProperty(name="Şiddet", default=0.04, min=0.0, max=1.0)
    bloom_radius: FloatProperty(name="Yayılım", default=0.75, min=0.0, max=1.0)
    show_overlay_info: BoolProperty(name="Görünüm Bilgisi", default=True,
                                    description="Görünüm penceresinin köşesinde örnek sayısı ve süreleri göster")
    debug_view: EnumProperty(name="Görünüm", default='0', items=[
        ('0', "Son Görüntü", ""), ('1', "Albedo", ""), ('2', "Normal", ""), ('3', "Doğrudan Işık", ""),
        ('4', "Dolaylı Işık (GI)", ""), ('5', "Ortam Kapanması", ""), ('6', "Işık Izgarası (voksel)", "")])


# ------------------------------------------------------------------ motor

class AkisRenderEngine(bpy.types.RenderEngine):
    bl_idname = ENGINE_ID
    bl_label = "AKIŞ"
    bl_use_gpu_context = True
    bl_use_preview = False
    bl_use_eevee_viewport = True
    bl_use_postprocess = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.r = None
        self.dirty = True
        self.dirty_keys = set()
        self.view_sig = None
        self.acc = 0
        self.err = None
        self._prepared_once = False
        self._final_r = None

    # ---------------------------------------------------------- son render
    def render(self, depsgraph):
        from .renderer import AkisRenderer, Settings
        scene = depsgraph.scene
        rd = scene.render
        sc = rd.resolution_percentage / 100.0
        w, h = int(rd.resolution_x * sc), int(rd.resolution_y * sc)
        t0 = time.time()
        try:
            st = Settings(scene, False)
            # Kalıcı veri açıksa (animasyon) motor kareler arasında korunur: değişmeyen mesh, VBO ve shader'lar yeniden kullanılır
            key = scene.name
            if rd.use_persistent_data and key in _PERSIST:
                r = _PERSIST[key]
            else:
                r = AkisRenderer()
            if rd.use_persistent_data:
                _PERSIST.clear()
                _PERSIST[key] = r
            else:
                _PERSIST.clear()
            cam = scene.camera
            if cam is None:
                self.report({'ERROR'}, "AKIŞ: sahnede kamera yok")
                return
            cam_eval = cam.evaluated_get(depsgraph)
            focus = tuple(cam_eval.matrix_world.translation)
            self.update_stats("AKIŞ", "Sahne vokselleştiriliyor, ışık akıtılıyor…")
            fwd = tuple((cam_eval.matrix_world.to_3x3() @ Vector((0, 0, -1))).normalized())
            from .renderer import scene_focus
            try:
                fp = scene_focus(depsgraph, cam_eval.matrix_world.translation, cam_eval.matrix_world.to_3x3().normalized(),
                                 cam_eval.data.view_frame(scene=scene))
            except Exception:
                fp = None
            st.tex_res = max(w, h)
            from .renderer import _tr
            _tr('render start persist=%s' % bool(rd.use_persistent_data))
            if os.environ.get('AKIS_UPDDUMP'):
                ups = [(type(u.id).__name__, u.id.name, u.is_updated_geometry, u.is_updated_transform) for u in depsgraph.updates]
                kinds = {}
                for t_, n_, g_, tr_ in ups:
                    kinds.setdefault(t_, []).append((n_, g_, tr_))
                print('UPDATES', len(ups), {k: len(v) for k, v in kinds.items()})
                for k, v in kinds.items():
                    print('  UPD', k, v[:12])
            r.prepare(depsgraph, st, focus, forward=fwd, focus_point=fp)
            r.set_dof(cam_eval, w, h, depsgraph)
            view = cam_eval.matrix_world.inverted()
            proj = cam_eval.calc_matrix_camera(depsgraph, x=w, y=h, scale_x=rd.pixel_aspect_x, scale_y=rd.pixel_aspect_y)
            ortho = cam_eval.data.type == 'ORTHO'
            done = 0
            for s in range(st.samples):
                if self.test_break():
                    break
                _ts = time.time()
                r.draw_sample(view, proj, tuple(cam_eval.matrix_world.translation), ortho, w, h, s, st.samples)
                if getattr(r, 'hair', None):
                    r.gpu_sync()
                if os.environ.get('AKIS_GDBG'):
                    _ac = np.asarray(r.screen['accum'].read(), dtype=np.float32)
                    print('SAMPLE', s, '%.2fs' % (time.time() - _ts), 'accum nan', int(np.isnan(_ac).sum()), 'mean', np.nanmean(_ac.reshape(-1, 4), 0).round(3).tolist())
                done += 1
                if s % 4 == 3 or s == st.samples - 1:
                    gpu.state.active_framebuffer_get()  # akışı tetikle
                    self.update_progress(done / st.samples)
                    self.update_stats("AKIŞ", "Örnek %d / %d" % (done, st.samples))
            out = r.resolve(max(done, 1))
            px = np.asarray(out.read(), dtype=np.float32)
            result = self.begin_result(0, 0, w, h)
            result.layers[0].passes["Combined"].rect.foreach_set(px.ravel())
            self.end_result(result)
            msg = "AKIŞ | %.2fs | hazırlık %.2fs (sahne %.2fs, malzeme %.2fs, voksel %.2fs) | %d dolu voksel" % (
                time.time() - t0, r.stats.get('prepare', 0), r.stats.get('collect', 0), r.stats.get('vattr', 0),
                r.stats.get('voxelize', 0) - r.stats.get('collect', 0) - r.stats.get('vattr', 0), r.stats.get('voxels', 0))
            self.update_stats("", msg)
            print(msg)
        except Exception as e:
            traceback.print_exc()
            self.report({'ERROR'}, "AKIŞ hata: %s" % e)

    # ---------------------------------------------------------- etkileşimli görünüm
    def view_update(self, context, depsgraph):
        for upd in depsgraph.updates:
            if isinstance(upd.id, bpy.types.Object) and upd.is_updated_geometry:
                self.dirty_keys.add(upd.id.name)
                self.dirty_keys.add('I:' + upd.id.name)
            self.dirty = True

    def view_draw(self, context, depsgraph):
        from .renderer import AkisRenderer, Settings
        region = context.region
        rv3d = context.region_data
        scene = depsgraph.scene
        w, h = region.width, region.height
        if w < 8 or h < 8:
            return
        try:
            if self.r is None:
                self.r = AkisRenderer()
                self.dirty = True
            st = Settings(scene, True)
            st.tex_res = max(w, h)
            view = rv3d.view_matrix.copy()
            proj = rv3d.window_matrix.copy()
            if self.dirty:
                vi = view.inverted()
                focus = tuple(vi.translation)
                fwd = tuple((vi.to_3x3() @ Vector((0, 0, -1))).normalized())
                self.r.prepare(depsgraph, st, focus, self.dirty_keys, forward=fwd, warm=self._prepared_once)
                self._prepared_once = True
                self.dirty_keys = set()
                self.dirty = False
                self.acc = 0
                self.err = None
            sig = (tuple(map(tuple, view)), tuple(map(tuple, proj)), w, h)
            if sig != self.view_sig:
                self.view_sig = sig
                self.acc = 0
            self.r.st = st
            if self.acc < st.samples:
                cam_pos = tuple(view.inverted().translation)
                self.r.draw_sample(view, proj, cam_pos, not rv3d.is_perspective, w, h, self.acc, st.samples)
                self.acc += 1
            self.r.dof = None
            if scene.camera is not None and rv3d.view_perspective == 'CAMERA':
                self.r.set_dof(scene.camera.evaluated_get(depsgraph), w, h, depsgraph)
            tex = self.r.resolve(self.acc)
            gpu.state.blend_set('ALPHA_PREMULT')
            self.bind_display_space_shader(scene)
            draw_texture_2d(tex, (0, 0), w, h)
            self.unbind_display_space_shader()
            gpu.state.blend_set('ALPHA')
            if scene.akis.show_overlay_info:
                txt = "AKIŞ  örnek %d/%d  |  ışık akışı %.0f ms  |  %d voksel" % (
                    self.acc, st.samples, self.r.stats.get('prepare', 0) * 1000, self.r.stats.get('voxels', 0))
                blf.size(0, 11 * context.preferences.system.ui_scale)
                blf.color(0, 1, 1, 1, 0.75)
                blf.position(0, 12, 12, 0)
                blf.draw(0, txt)
            gpu.state.blend_set('NONE')
            if os.environ.get('AKIS_DEBUG'):
                print('[AKIS] view_draw acc=%d prep=%.3f' % (self.acc, self.r.stats.get('prepare', 0)))
            if self.acc < st.samples:
                self.tag_redraw()
        except Exception as e:
            if self.err != str(e):
                traceback.print_exc()
                self.err = str(e)
            self.dirty = True


# ------------------------------------------------------------------ arayüz

class AkisPanel:
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'render'
    COMPAT_ENGINES = {ENGINE_ID}

    @classmethod
    def poll(cls, context):
        return context.engine in cls.COMPAT_ENGINES


class AKIS_PT_sampling(AkisPanel, bpy.types.Panel):
    bl_label = "Örnekleme"

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        try:
            ren = gpu.platform.renderer_get()
        except Exception:
            ren = "?"
        if any(k in ren.upper() for k in ("NVIDIA", "GEFORCE", "RADEON", "RTX", "GTX")):
            l.label(text="GPU: " + ren.split('/')[0], icon='CHECKMARK')
        else:
            box = l.box()
            box.label(text="Blender tümleşik GPU'da çalışıyor: " + ren.split('/')[0][:40], icon='ERROR')
            box.label(text="NVIDIA ile başlatın: akis_blender.sh (bkz. BENIOKU)")
        l.use_property_split = True
        col = l.column(align=True)
        col.prop(p, "samples", text="Render")
        col.prop(p, "viewport_samples", text="Görünüm")


class AKIS_PT_gi(AkisPanel, bpy.types.Panel):
    bl_label = "Işık Akışı (Global Aydınlatma)"

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        l.use_property_split = True
        col = l.column(align=True)
        col.prop(p, "gi_resolution", text="Izgara (Render)")
        col.prop(p, "viewport_gi_resolution", text="Izgara (Görünüm)")
        col = l.column(align=True)
        col.prop(p, "gi_bounces", text="Sekme (Render)")
        col.prop(p, "viewport_bounces", text="Sekme (Görünüm)")
        l.prop(p, "gi_range")
        col = l.column(align=True)
        col.prop(p, "gi_intensity")
        col.prop(p, "specular_intensity")
        col = l.column(align=True)
        col.prop(p, "ao_strength")
        col.prop(p, "ao_radius")
        l.prop(p, "use_ssr")
        l.prop(p, "use_node_glsl")
        l.prop(p, "use_emit_lights")


class AKIS_PT_shadows(AkisPanel, bpy.types.Panel):
    bl_label = "Gölgeler"

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        l.use_property_split = True
        l.prop(p, "shadow_resolution")
        l.prop(p, "shadow_softness")


class AKIS_PT_fog(AkisPanel, bpy.types.Panel):
    bl_label = "Sis"

    def draw_header(self, context):
        self.layout.prop(context.scene.akis, "use_fog", text="")

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        l.use_property_split = True
        l.active = p.use_fog
        col = l.column(align=True)
        col.prop(p, "fog_density")
        col.prop(p, "fog_color")
        col.prop(p, "fog_absorption")
        col.prop(p, "fog_anisotropy")
        col = l.column(align=True)
        col.prop(p, "fog_height")
        col.prop(p, "fog_falloff")
        col = l.column(align=True)
        col.prop(p, "fog_noise")
        col.prop(p, "fog_noise_scale")
        col.prop(p, "fog_wind")
        col = l.column(align=True)
        col.prop(p, "fog_steps")
        col.prop(p, "fog_distance")
        l.prop(p, "use_fake_fog")
        l.label(text="Hacim nesneleri: malzemenin Volume çıkışına Principled Volume bağlayın", icon='INFO')


class AKIS_PT_liquid(AkisPanel, bpy.types.Panel):
    bl_label = "Sıvılar"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        l.use_property_split = True
        l.prop(p, "liquid_absorption")
        l.prop(p, "texture_budget")
        l.prop(p, "hair_blur")
        l.prop(p, "hair_gpu_children")
        l.label(text="Transmission ≥ 0.5 olan malzemeler sıvı/cam olarak işlenir", icon='INFO')


class AKIS_PT_effects(AkisPanel, bpy.types.Panel):
    bl_label = "Efektler"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        l.use_property_split = True
        l.prop(p, "use_dof")
        l.prop(p, "use_bloom")
        col = l.column(align=True)
        col.active = p.use_bloom
        col.prop(p, "bloom_intensity")
        col.prop(p, "bloom_radius")


class AKIS_PT_debug(AkisPanel, bpy.types.Panel):
    bl_label = "Hata Ayıklama"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        p = context.scene.akis
        l = self.layout
        l.use_property_split = True
        l.prop(p, "debug_view")
        l.prop(p, "show_overlay_info")


class AKIS_PT_material_volume(bpy.types.Panel):
    bl_label = "AKIŞ Hacim"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'material'
    COMPAT_ENGINES = {ENGINE_ID}

    @classmethod
    def poll(cls, context):
        return context.engine == ENGINE_ID and context.material is not None

    def draw(self, context):
        m = context.material
        l = self.layout
        l.use_property_split = True
        l.prop(m, "akis_vol_noise")
        l.prop(m, "akis_vol_edge")


# ------------------------------------------------------------------ kayıt

def _compat_panels():
    exclude = {'VIEWLAYER_PT_filter', 'VIEWLAYER_PT_layer_passes', 'RENDER_PT_simplify_greasepencil'}
    keep_ctx = {'material', 'data', 'world', 'object', 'output', 'view_layer', 'scene', 'physics', 'particle',
                'modifier', 'constraint', 'texture', 'bone', 'bone_constraint', 'shaderfx', 'render'}
    out = []
    for p in bpy.types.Panel.__subclasses__():
        ce = getattr(p, 'COMPAT_ENGINES', None)
        if not ce or p.__name__ in exclude or p.__name__.startswith('AKIS_'):
            continue
        ctx = getattr(p, 'bl_context', '')
        if 'BLENDER_RENDER' in ce:
            out.append(p)
        elif ('BLENDER_EEVEE' in ce or 'BLENDER_EEVEE_NEXT' in ce) and ctx in {'material', 'data', 'world'}:
            out.append(p)
        elif ctx in {'render'} and p.__name__ in {'RENDER_PT_color_management', 'RENDER_PT_color_management_curves',
                                                   'RENDER_PT_color_management_display_settings',
                                                   'RENDER_PT_color_management_white_balance',
                                                   'RENDER_PT_film', 'RENDER_PT_format'}:
            out.append(p)
    return out


classes = (AkisSceneSettings, AkisRenderEngine, AKIS_PT_sampling, AKIS_PT_gi, AKIS_PT_shadows, AKIS_PT_fog,
           AKIS_PT_liquid, AKIS_PT_effects, AKIS_PT_debug, AKIS_PT_material_volume)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.akis = PointerProperty(type=AkisSceneSettings)
    bpy.types.Material.akis_vol_noise = FloatProperty(name="Hacim Gürültüsü", default=0.0, min=0.0, max=1.0,
                                                      description="Hacim yoğunluğunu fraktal gürültüyle böler (duman/bulut görünümü)")
    bpy.types.Material.akis_vol_edge = FloatProperty(name="Kenar Yumuşaklığı", default=0.15, min=0.0, max=1.0)
    for p in _compat_panels():
        p.COMPAT_ENGINES.add(ENGINE_ID)
    from . import hair as _hair
    h = bpy.app.handlers
    for lst, fn in ((h.render_pre, _hair_pre), (h.render_post, _hair_post), (h.render_cancel, _hair_post)):
        if fn not in lst:
            lst.append(fn)


@bpy.app.handlers.persistent
def _hair_pre(scene, *_a):
    from . import hair as _hair
    _hair.suppress_children(scene)


@bpy.app.handlers.persistent
def _hair_post(*_a):
    from . import hair as _hair
    _hair.restore_children()


def unregister():
    h = bpy.app.handlers
    for lst, fn in ((h.render_pre, _hair_pre), (h.render_post, _hair_post), (h.render_cancel, _hair_post)):
        while fn in lst:
            lst.remove(fn)
    for p in _compat_panels():
        if ENGINE_ID in p.COMPAT_ENGINES:
            p.COMPAT_ENGINES.remove(ENGINE_ID)
    del bpy.types.Material.akis_vol_noise
    del bpy.types.Material.akis_vol_edge
    del bpy.types.Scene.akis
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
