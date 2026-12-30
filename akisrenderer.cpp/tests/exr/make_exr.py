# AKIŞ — EXR test görüntüleri (Blender ile). CC0 1.0
import bpy, os, sys
out = os.path.dirname(os.path.abspath(sys.argv[-1]))
W, H = 173, 61   # tek sayılı boyutlar: dalgacık tek satır/sütun yollarını sınar
img = bpy.data.images.new("t", W, H, float_buffer=True, alpha=True)
px = []
for y in range(H):
    for x in range(W):
        px += [x / (W - 1) * 4.0, y / (H - 1), ((x * 7 + y * 13) % 17) / 16.0, 0.25 + 0.5 * ((x + y) % 2)]
img.pixels = px
sc = bpy.context.scene
s = sc.render.image_settings
s.file_format = 'OPEN_EXR'; s.color_mode = 'RGBA'
for depth in ('16', '32'):
    for codec in ('NONE', 'RLE', 'ZIPS', 'ZIP', 'PIZ'):
        s.color_depth = depth; s.exr_codec = codec
        img.save_render(os.path.join(out, "t_%s_%s.exr" % (codec, depth)), scene=sc)
print("tamam")
