"""Draw the logo PNG, the README banner and the GitHub social previews: python scripts/make_assets.py

The pictures use the demo dashboard in assets/screenshots/ (run scripts/make_screenshots.py first if it is missing).
Needs: cairosvg, Pillow, and the Inter font installed for the intended look (falls back to a system sans)."""
import base64
import io
from pathlib import Path

import cairosvg
from PIL import Image

A = Path(__file__).resolve().parent.parent / "assets"
SANS = "Inter, Helvetica, Arial, sans-serif"
MONO = "DejaVu Sans Mono, Menlo, Consolas, monospace"

LOGO = """<g transform="translate({x} {y}) scale({s})">
  <rect width="512" height="512" rx="120" fill="url(#{tile})"/>
  <path d="M64 262 C128 150 384 150 448 262 C384 374 128 374 64 262 Z" fill="none" stroke="#fff" stroke-width="28" stroke-linejoin="round"/>
  <circle cx="256" cy="262" r="78" fill="url(#gold)"/>
  <rect x="216" y="270" width="26" height="38" rx="7" fill="#1B2A4A"/><rect x="246" y="244" width="26" height="64" rx="7" fill="#1B2A4A"/><rect x="276" y="220" width="26" height="88" rx="7" fill="#1B2A4A"/>
</g>"""

DEFS = """<defs>
  <linearGradient id="tile" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2447A0"/><stop offset="1" stop-color="#4C8DFF"/></linearGradient>
  <linearGradient id="tiledark" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0F1D45"/><stop offset="1" stop-color="#1D3A8A"/></linearGradient>
  <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFE08A"/><stop offset="1" stop-color="#F2A93B"/></linearGradient>
  <linearGradient id="bgdark" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0A101D"/><stop offset="1" stop-color="#101B33"/></linearGradient>
  <linearGradient id="bgblue" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1D44A0"/><stop offset="1" stop-color="#3D7BEA"/></linearGradient>
  <radialGradient id="glow" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#4C8DFF" stop-opacity=".38"/><stop offset="1" stop-color="#4C8DFF" stop-opacity="0"/></radialGradient>
</defs>"""


def b64(path, width=None):
    im = Image.open(path).convert("RGB")
    if width and im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), im.size


def shadow(x, y, w, h, r, spread=14, step=2.2, opacity=0.028):
    """A soft drop shadow made of stacked translucent rounded rectangles (cairosvg has no blur filter)."""
    out = []
    for i in range(spread, 0, -1):
        d = i * step
        out.append(f'<rect x="{x - d + 4}" y="{y - d + 18}" width="{w + 2 * d - 8}" height="{h + 2 * d - 8}" rx="{r + d}" fill="#000" opacity="{opacity}"/>')
    return "".join(out)


def panel(x, y, w, h, img_uri, img_w, img_h, scale_w, r=24):
    """A framed 'window' that shows the top-left of the dashboard and bleeds off the picture edge."""
    sc = scale_w / img_w
    return (shadow(x, y, w, h, r)
            + f'<clipPath id="pc"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}"/></clipPath>'
            + f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="#fff"/>'
            + f'<g clip-path="url(#pc)"><image href="{img_uri}" x="{x}" y="{y}" width="{scale_w}" height="{img_h * sc:.0f}"/></g>'
            + f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="none" stroke="#ffffff" stroke-opacity=".22" stroke-width="2"/>')


def chat_card(x, y):
    """A chat bubble pair: somebody joins a shared budget with an invite code."""
    w, h = 340, 268
    t = [shadow(x, y, w, h, 20, spread=12, step=2, opacity=0.035),
         f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="20" fill="#16202E"/>',
         f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="20" fill="none" stroke="#fff" stroke-opacity=".10" stroke-width="2"/>',
         f'<rect x="{x + w - 188}" y="{y + 18}" width="168" height="34" rx="17" fill="#2B6BDC"/>',
         f'<text x="{x + w - 104}" y="{y + 41}" text-anchor="middle" font-family="{MONO}" font-size="16" font-weight="600" fill="#fff">/join K7M2-QX4D</text>',
         f'<rect x="{x + 18}" y="{y + 66}" width="{w - 36}" height="{h - 84}" rx="16" fill="#202D3F"/>',
         f'<text x="{x + 34}" y="{y + 96}" font-family="{SANS}" font-size="17" font-weight="700" fill="#fff">You joined Our budget</text>',
         f'<text x="{x + 34}" y="{y + 124}" font-family="{SANS}" font-size="15" fill="#B6C2D9">couple budget · you are an editor</text>']
    people = [("Ada", "owner", "#F2A93B"), ("Bita", "editor", "#4ADE80")]
    for i, (name, role, col) in enumerate(people):
        yy = y + 160 + i * 30
        t.append(f'<circle cx="{x + 42}" cy="{yy - 5}" r="10" fill="{col}"/>')
        t.append(f'<text x="{x + 62}" y="{yy}" font-family="{SANS}" font-size="16" fill="#fff">{name}</text>')
        t.append(f'<text x="{x + w - 34}" y="{yy}" text-anchor="end" font-family="{MONO}" font-size="14" fill="#8E9BB8">{role}</text>')
    t.append(f'<rect x="{x + 34}" y="{y + h - 52}" width="130" height="30" rx="15" fill="#E5484D"/>')
    t.append(f'<text x="{x + 99}" y="{y + h - 32}" text-anchor="middle" font-family="{SANS}" font-size="14" font-weight="600" fill="#fff">Add expense</text>')
    t.append(f'<rect x="{x + 174}" y="{y + h - 52}" width="130" height="30" rx="15" fill="#30A46C"/>')
    t.append(f'<text x="{x + 239}" y="{y + h - 32}" text-anchor="middle" font-family="{SANS}" font-size="14" font-weight="600" fill="#fff">Add income</text>')
    return "".join(t)


def social(variant, uri, size):
    W, H = 1280, 640
    dark = variant == "dark"
    bg = "bgdark" if dark else "bgblue"
    muted = "#8E9BB8" if dark else "#D5E3FF"
    soft = "#C9D5EE" if dark else "#FFFFFF"
    glow = '<circle cx="1000" cy="330" r="470" fill="url(#glow)"/>' if dark else ""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
{DEFS}<rect width="{W}" height="{H}" fill="url(#{bg})"/>{glow}
{LOGO.format(x=68, y=104, s=0.215, tile="tile" if dark else "tiledark")}
<text x="64" y="304" font-family="{SANS}" font-size="86" font-weight="800" fill="#fff" letter-spacing="-2">DidbaanBot</text>
<text x="66" y="366" font-family="{SANS}" font-size="33" font-weight="500" fill="{soft}">Private budgets, shared</text>
<text x="66" y="408" font-family="{SANS}" font-size="33" font-weight="500" fill="{soft}">in Telegram and Bale</text>
<text x="66" y="468" font-family="{SANS}" font-size="20" fill="{muted}">You · couples · families · businesses ·</text>
<text x="66" y="498" font-family="{SANS}" font-size="20" fill="{muted}">SQLite or PostgreSQL · Jalali · forecasts</text>
{panel(660, 92, 700, 620, uri, size[0], size[1], 930)}
{chat_card(560, 340)}
</svg>"""


def banner(uri, size):
    W, H = 1280, 320
    return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
{DEFS}<rect width="{W}" height="{H}" fill="url(#bgdark)"/><circle cx="1000" cy="170" r="330" fill="url(#glow)"/>
{LOGO.format(x=60, y=62, s=0.17, tile="tile")}
<text x="166" y="124" font-family="{SANS}" font-size="62" font-weight="800" fill="#fff" letter-spacing="-1.5">DidbaanBot</text>
<text x="62" y="196" font-family="{SANS}" font-size="30" font-weight="500" fill="#C9D5EE">Private budgets, shared in Telegram and Bale.</text>
<text x="62" y="240" font-family="{SANS}" font-size="19" fill="#8E9BB8">You · couples · families · businesses · Jalali calendar</text>
{panel(780, 40, 560, 330, uri, size[0], size[1], 760, r=20)}
</svg>"""


def render(svg, name, w, h):
    cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(A / name), output_width=w, output_height=h)


uri, size = b64(A / "screenshots" / "dashboard.png", width=1000)
for name, svg, w, h in [("social-preview", social("dark", uri, size), 1280, 640),
                        ("social-preview-blue", social("blue", uri, size), 1280, 640), ("banner", banner(uri, size), 1280, 320)]:
    render(svg, f"{name}.png", w, h)
    if name != "social-preview-blue":
        (A / f"{name}.svg").write_text(svg, encoding="utf-8")
cairosvg.svg2png(url=str(A / "logo.svg"), write_to=str(A / "logo.png"), output_width=512, output_height=512)
print("rendered:", ", ".join(p.name for p in sorted(A.glob("*.png"))))
