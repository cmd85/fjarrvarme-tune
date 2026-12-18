import math
import cairocffi as cairo

def rrect(c, x, y, w, h, r):
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    c.close_path()

def draw(size, dark=False):
    s = size / 512.0
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(surf)
    c.scale(s, s)
    # blue circle
    c.arc(256, 256, 256, 0, 2 * math.pi)
    g = cairo.LinearGradient(0, 0, 0, 512)
    if dark:
        g.add_color_stop_rgb(0, 0.10, 0.22, 0.38); g.add_color_stop_rgb(1, 0.05, 0.12, 0.24)
    else:
        g.add_color_stop_rgb(0, 0.12, 0.46, 0.74); g.add_color_stop_rgb(1, 0.05, 0.27, 0.50)
    c.set_source(g); c.fill()

    # house (white)
    c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_source_rgb(1, 1, 1)
    rrect(c, 132, 232, 248, 170, 22); c.fill()
    c.set_line_width(40)
    c.move_to(92, 258); c.line_to(256, 104); c.line_to(420, 258); c.stroke()
    # chimney
    rrect(c, 332, 120, 34, 64, 8); c.fill()

    # thermometer in the house
    blue = (0.08, 0.33, 0.58)
    c.set_source_rgb(*blue)
    rrect(c, 236, 214, 40, 128, 20); c.fill()           # tube
    c.arc(256, 360, 38, 0, 2 * math.pi); c.fill()       # bulb
    c.set_source_rgb(1, 1, 1)
    rrect(c, 246, 224, 20, 118, 10); c.fill()           # inner part
    c.arc(256, 360, 28, 0, 2 * math.pi); c.fill()
    c.set_source_rgb(0.93, 0.25, 0.14)                  # mercury
    rrect(c, 250.5, 268, 11, 92, 5.5); c.fill()
    c.arc(256, 360, 22, 0, 2 * math.pi); c.fill()
    # scale marks
    c.set_source_rgb(*blue); c.set_line_width(8)
    for y in (238, 262, 286, 310):
        c.move_to(288, y); c.line_to(308, y); c.stroke()

    # heating curve under the house with an adjusted point
    c.set_source_rgba(1, 1, 1, 0.95); c.set_line_width(16)
    c.move_to(150, 434); c.curve_to(220, 438, 300, 448, 362, 458)
    c.stroke()
    c.arc(258, 444, 19, 0, 2 * math.pi)
    c.set_source_rgb(1.0, 0.78, 0.25); c.fill_preserve()
    c.set_source_rgb(1, 1, 1); c.set_line_width(8); c.stroke()
    return surf

for name, size, dark in (("icon.png", 256, False), ("icon@2x.png", 512, False),
                         ("dark_icon.png", 256, True), ("dark_icon@2x.png", 512, True)):
    draw(size, dark).write_to_png(name)
print("ok")
