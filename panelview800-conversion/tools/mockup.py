"""Draw an 800x480 PanelView 800 mockup of one converted screen.

Each object gets a numbered marker that matches its row in REBUILD_GUIDE.md.
Old function-key labels ("F1-RECIPES") are drawn as the on-screen buttons that replace them.
"""
import os, re
from PIL import Image, ImageDraw, ImageFont

K = 2                      # render at 2x for a sharp image in print
SX, SY = 2.5, 2.0          # 320x240 -> 800x480
W, H = 800, 480
FONT = '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf'
FONT_B = '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf'

BTN = (222, 226, 232); BTN_EDGE = (90, 98, 110)
BADGE = (0, 84, 166)


def rgb(c, default=(0, 0, 0)):
    try:
        c = int(c)
    except (TypeError, ValueError):
        return default
    return (c & 255, (c >> 8) & 255, (c >> 16) & 255)  # Windows COLORREF is BGR


def font(px, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, max(8, int(px)))


def box(e):
    x, y = int(e['X']) * SX * K, int(e['Y']) * SY * K
    return [x, y, x + int(e['Width']) * SX * K - 1, y + int(e['Height']) * SY * K - 1]


def text_in(d, b, text, size_pt, color=(0, 0, 0), align='34', bold=False):
    lines = [l.strip() for l in text.replace('\r\n', '\n').split('\n')]
    lines = [l for l in lines if l] or ['']
    px = float(size_pt or 10) * 1.7 * K
    bw, bh = b[2] - b[0] - 8 * K, b[3] - b[1] - 4 * K
    while True:
        f = font(px, bold)
        lh = f.getbbox('Ag')[3] + 2 * K
        widest = max(d.textlength(l, font=f) for l in lines)
        if (widest <= bw and lh * len(lines) <= bh) or px <= 9 * K:
            break
        px -= K
    y = b[1] + (b[3] - b[1] - lh * len(lines)) / 2
    for l in lines:
        tw = d.textlength(l, font=f)
        if align in ('33', '32', '1'):
            x = b[0] + 4 * K
        elif align == '36':
            x = b[2] - 4 * K - tw
        else:
            x = b[0] + (b[2] - b[0] - tw) / 2
        d.text((x, y), l, fill=color, font=f)
        y += lh


def button(d, b, label, size, sub=None):
    d.rounded_rectangle(b, radius=6 * K, fill=BTN, outline=BTN_EDGE, width=2 * K)
    d.line([b[0] + 4 * K, b[3] - 3 * K, b[2] - 4 * K, b[3] - 3 * K], fill=(160, 166, 175), width=2 * K)
    text_in(d, [b[0], b[1], b[2], b[3] - (14 * K if sub else 0)], label, size, (20, 20, 20), bold=True)
    if sub:
        f = font(11 * K)
        d.text((b[0] + (b[2] - b[0] - d.textlength(sub, font=f)) / 2, b[3] - 18 * K), sub, fill=(90, 90, 90), font=f)


def dashed(d, b, color=(150, 150, 150)):
    step = 8 * K
    for x in range(int(b[0]), int(b[2]), step * 2):
        d.line([x, b[1], min(x + step, b[2]), b[1]], fill=color, width=K)
        d.line([x, b[3], min(x + step, b[2]), b[3]], fill=color, width=K)
    for y in range(int(b[1]), int(b[3]), step * 2):
        d.line([b[0], y, b[0], min(y + step, b[3])], fill=color, width=K)
        d.line([b[2], y, b[2], min(y + step, b[3])], fill=color, width=K)


def sample(mask):
    digits = iter('1234567890' * 3)
    return ''.join(next(digits) if c == '#' else c for c in mask)


# fields the guide splits into side-by-side PanelView fields (digits per field)
SPLIT = {'$40': (4, 3, 3), '$10': (4, 3), '$20': (4, 3)}
DROP = {'$920', '$511.1'}


def var(e):
    w = e.get('WriteVar')
    return w if w not in (None, 'None') else e.get('ReadVar')


FKEY = re.compile(r'^F(\d)\s*-\s*(.*)$', re.S)


def draw(screen, numbered, images_dir, out_path, scr_by_id, banner=None):
    img = Image.new('RGB', (W * K, H * K), rgb(screen['bg']))
    d = ImageDraw.Draw(img)
    num = {id(e): i for i, e in enumerate(numbered, 1)}
    fkeys = {int(k['KeyID']) + 1: scr_by_id.get(int(k.get('GoToScreenID', 0)), k.get('GoToScreenName'))
             for k in screen.get('fkeys', [])}

    # pictures first (background), then everything else in file order
    order = sorted(screen['elements'], key=lambda e: 0 if any(st.get('picture') for st in e['states']) else 1)
    for e in order:
        k = e['kind']; b = box(e)
        st = e['states'][0] if e['states'] else {}
        txt = st.get('text', '') or ''
        size = st.get('size') or 10
        pic = next((s.get('picture') for s in e['states'] if s.get('picture')), None)
        if pic:
            p = os.path.join(images_dir, pic + '.png')
            if os.path.exists(p):
                im = Image.open(p).convert('RGB')
                bw, bh = b[2] - b[0] + 1, b[3] - b[1] + 1
                f = min(bw / im.width, bh / im.height)   # keep proportions
                im = im.resize((int(im.width * f), int(im.height * f)), Image.LANCZOS)
                img.paste(im, (int(b[0] + (bw - im.width) / 2), int(b[1] + (bh - im.height) / 2)))
                d.rectangle(b, outline=(200, 200, 200), width=K)
                continue
        if k == 'Static Text':
            m = FKEY.match(txt.replace('\r\n', ' ').strip())
            if m and int(m.group(1)) in fkeys:
                button(d, [b[0] + 2 * K, b[1] + 2 * K, b[2] - 2 * K, b[3] - 2 * K], m.group(2).strip(), 9)
            elif txt:
                text_in(d, b, txt, size, rgb(st.get('font')), st.get('align', '34'), bold=True)
        elif k == 'Rectangle':
            d.rectangle(b, outline=(150, 150, 150), width=2 * K)
        elif k in ('Momentary Button', 'Maintained Button', 'Multistate Button', 'Enter Password Button',
                   'Password Table Button', 'Increment Button', 'Decrement Button'):
            if k in ('Increment Button', 'Decrement Button'):
                dashed(d, b); text_in(d, b, txt + '\n(optional)', 12, (150, 150, 150))
            else:
                button(d, b, txt, size)
        elif k == 'Goto Screen Button':
            if e.get('_goto') == 'Recipe Name Edit':
                dashed(d, b); text_in(d, b, txt.replace('\r\n', ' ') + '\n(drop)', 12, (150, 150, 150))
            elif txt:
                button(d, b, txt, size)
            else:
                dashed(d, b, (0, 84, 166))
                f = font(12 * K)
                lab = 'touch area -> %s' % e.get('_goto', '')
                d.text((b[0] + 6 * K, b[3] - 18 * K), lab, fill=(0, 84, 166), font=f)
        elif k == 'Indicator Lamp':
            if txt:
                fill = rgb(st.get('fg'), (200, 200, 200))
                d.rectangle(b, fill=fill, outline=(80, 80, 80), width=K)
                text_in(d, b, txt, size, rgb(st.get('font')), bold=True)
            else:
                on = next((s.get('text') for s in e['states'][1:] if s.get('text')), '')
                dashed(d, b)
                if on:
                    text_in(d, b, '(' + on.replace('\r\n', ' ') + ')', 9, (150, 150, 150))
        elif var(e) in SPLIT:
            parts = SPLIT[var(e)]; entry = 'Entry' in k
            gap = 6 * K; tot = sum(parts); x0 = b[0]; avail = b[2] - b[0] - gap * (len(parts) - 1)
            for i, n in enumerate(parts):
                x1 = x0 + avail * n / tot
                bb = [x0, b[1], x1, b[3]]
                d.rectangle(bb, fill=(255, 255, 255) if entry else (236, 238, 240), outline=(60, 60, 60), width=2 * K)
                text_in(d, bb, ('1234' if i == 0 else '567')[:n] if n < 4 else '1234'[:n], size, (0, 0, 0))
                x0 = x1 + gap
        elif var(e) in DROP or e.get('_goto') == 'Recipe Name Edit':
            dashed(d, b); text_in(d, b, (txt.replace('\r\n', ' ') + '\n' if txt and '*' not in txt else '') + '(drop)', 12, (150, 150, 150))
        elif k in ('Numeric Entry', 'Numeric Display', 'String Display', 'String Entry'):
            entry = 'Entry' in k
            d.rectangle(b, fill=(255, 255, 255) if entry else (236, 238, 240), outline=(60, 60, 60), width=2 * K)
            if entry:
                d.line([b[0] + 2 * K, b[1] + 2 * K, b[2] - 2 * K, b[1] + 2 * K], fill=(150, 150, 150), width=2 * K)
            val = sample(txt) if set(txt) <= set('#.') and txt else ('RECIPE 1' if 'String' in k else txt)
            text_in(d, b, val, size, (0, 0, 0))
        elif k in ('Active Alarm List', 'Alarm History List'):
            d.rectangle(b, fill=(255, 255, 255), outline=(60, 60, 60), width=2 * K)
            rh = 26 * K
            d.rectangle([b[0], b[1], b[2], b[1] + rh], fill=(220, 224, 230))
            f = font(14 * K, True)
            d.text((b[0] + 8 * K, b[1] + 5 * K), 'Time', fill=(0, 0, 0), font=f)
            d.text((b[0] + 120 * K, b[1] + 5 * K), 'Alarm message', fill=(0, 0, 0), font=f)
            y = b[1] + rh
            while y + rh < b[3]:
                y += rh; d.line([b[0], y, b[2], y], fill=(225, 225, 225), width=K)

    # markers last so they sit on top
    f = font(11 * K, True)
    for e in numbered:
        b = box(e); n = str(num[id(e)])
        r = 10 * K
        cx, cy = b[0] + r + 1, b[1] + r + 1
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BADGE, outline=(255, 255, 255), width=K)
        d.text((cx - d.textlength(n, font=f) / 2, cy - 7 * K), n, fill=(255, 255, 255), font=f)

    if banner:
        f = font(30 * K, True); tw = d.textlength(banner, font=f)
        bx = [(W * K - tw) / 2 - 20 * K, H * K / 2 - 30 * K, (W * K + tw) / 2 + 20 * K, H * K / 2 + 30 * K]
        d.rectangle(bx, fill=(255, 240, 200), outline=(200, 120, 0), width=3 * K)
        d.text((bx[0] + 20 * K, bx[1] + 12 * K), banner, fill=(150, 70, 0), font=f)
    d.rectangle([0, 0, W * K - 1, H * K - 1], outline=(40, 40, 40), width=2 * K)
    img.save(out_path, optimize=True)
