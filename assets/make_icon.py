import sys, cairocffi as cairo

def draw(size, dark=False):
    s = size / 512.0
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(surf)
    c.scale(s, s)
    # bakgrund: rundad kvadrat
    r = 112
    c.new_sub_path()
    for cx, cy, a0 in ((512 - r, r, -90), (512 - r, 512 - r, 0), (r, 512 - r, 90), (r, r, 180)):
        c.arc(cx, cy, r, a0 * 3.14159265 / 180, (a0 + 90) * 3.14159265 / 180)
    c.close_path()
    g = cairo.LinearGradient(0, 0, 0, 512)
    if dark:
        g.add_color_stop_rgb(0, 0.10, 0.14, 0.22); g.add_color_stop_rgb(1, 0.05, 0.08, 0.14)
    else:
        g.add_color_stop_rgb(0, 0.10, 0.30, 0.50); g.add_color_stop_rgb(1, 0.06, 0.17, 0.32)
    c.set_source(g); c.fill()

    # värmekurva (trappsteg/linje) längst ned med en justerad punkt
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_line_width(22)
    c.set_source_rgba(1, 1, 1, 0.92)
    c.move_to(92, 392); c.curve_to(190, 400, 330, 430, 420, 448)
    c.stroke()
    # tune-punkt på kurvan
    c.arc(300, 418, 26, 0, 6.2832)
    c.set_source_rgb(1.0, 0.78, 0.25); c.fill_preserve()
    c.set_source_rgb(1, 1, 1); c.set_line_width(10); c.stroke()

    # låga
    def flame(scale, ox, oy, rgb_top, rgb_bot):
        c.save()
        c.translate(ox, oy); c.scale(scale, scale)
        c.move_to(0, -250)
        c.curve_to(48, -176, 110, -120, 110, -52)
        c.curve_to(110, 12, 62, 56, 0, 56)
        c.curve_to(-62, 56, -110, 12, -110, -52)
        c.curve_to(-110, -100, -82, -134, -56, -158)
        c.curve_to(-52, -122, -34, -102, -16, -102)
        c.curve_to(-24, -156, -16, -206, 0, -250)
        c.close_path()
        gg = cairo.LinearGradient(0, -250, 0, 56)
        gg.add_color_stop_rgb(0, *rgb_top); gg.add_color_stop_rgb(1, *rgb_bot)
        c.set_source(gg); c.fill()
        c.restore()
    flame(1.0, 256, 340, (1.0, 0.55, 0.12), (0.93, 0.25, 0.10))
    flame(0.52, 256, 345, (1.0, 0.92, 0.45), (1.0, 0.68, 0.18))
    return surf

for name, size, dark in (("icon.png", 256, False), ("icon@2x.png", 512, False),
                         ("dark_icon.png", 256, True), ("dark_icon@2x.png", 512, True)):
    draw(size, dark).write_to_png(name)
print("ok")
