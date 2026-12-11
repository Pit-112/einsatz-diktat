"""Erzeugt das App-Symbol: Mikrofon vor Flammen, rot."""
import sys, pathlib, resvg_py

def flamme(x, tip, basis, b, neig=0.0):
    """Tropfen/Flamme: Spitze (x+neig, tip), Bauch bis basis, Breite b."""
    h = basis - tip
    sx = x + neig
    r = b / 2
    return (f"M{sx:.1f} {tip:.1f} "
            f"C{sx + b*0.10:.1f} {tip + h*0.28:.1f} {x + r:.1f} {tip + h*0.40:.1f} {x + r:.1f} {basis - r:.1f} "
            f"A{r:.1f} {r:.1f} 0 0 1 {x - r:.1f} {basis - r:.1f} "
            f"C{x - r:.1f} {tip + h*0.40:.1f} {sx - b*0.10:.1f} {tip + h*0.28:.1f} {sx:.1f} {tip:.1f} Z")

def flammen(grund):
    """Gruppe aus drei Flammenzungen; grund = Skalierung um die Mitte (256, 440)."""
    pfade = [flamme(256, 34, 446, 236, 14), flamme(170, 128, 440, 150, -62), flamme(342, 128, 440, 150, 62),
              flamme(118, 250, 440, 92, -48), flamme(394, 250, 440, 92, 48)]
    return pfade

def mikrofon(farbe, gitter):
    return f'''
  <rect x="204" y="126" width="104" height="196" rx="52" fill="{farbe}"/>
  <g stroke="{gitter}" stroke-width="9" stroke-linecap="round">
    <line x1="226" y1="178" x2="286" y2="178"/><line x1="226" y1="206" x2="286" y2="206"/><line x1="226" y1="234" x2="286" y2="234"/>
  </g>
  <path d="M168 262 A88 88 0 0 0 344 262" fill="none" stroke="{farbe}" stroke-width="20" stroke-linecap="round"/>
  <line x1="256" y1="352" x2="256" y2="398" stroke="{farbe}" stroke-width="20"/>
  <rect x="196" y="392" width="120" height="22" rx="11" fill="{farbe}"/>'''

def svg(hintergrund=True):
    """Mikrofon links der Mitte, eine Flamme rechts daneben (nicht dahinter)."""
    aussen = " ".join([flamme(376, 140, 412, 120, 16), flamme(336, 236, 410, 74, -30), flamme(412, 250, 410, 66, 26)])
    innen = " ".join([flamme(372, 238, 406, 68, 6), flamme(346, 300, 404, 40, -14)])
    hg = ('<rect width="512" height="512" fill="url(#hg)"/>' if hintergrund else "")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <defs>
    <linearGradient id="hg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d32f2f"/><stop offset="1" stop-color="#8e1414"/></linearGradient>
    <linearGradient id="fa" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#ff6d00"/><stop offset="1" stop-color="#ffab00"/></linearGradient>
    <linearGradient id="fi" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#ffc400"/><stop offset="1" stop-color="#fff176"/></linearGradient>
  </defs>
  {hg}
  <g transform="translate(-52 0)">{mikrofon("#ffffff", "#b01e1e")}</g>
  <path d="{aussen}" fill="url(#fa)"/>
  <path d="{innen}" fill="url(#fi)"/>
</svg>'''

ziel = pathlib.Path(sys.argv[1])
ziel.mkdir(parents=True, exist_ok=True)
(ziel / "icon.svg").write_text(svg(True), encoding="utf-8")
(ziel / "logo.svg").write_text(svg(False), encoding="utf-8")
for groesse in (180, 512):
    png = resvg_py.svg_to_bytes(svg_string=svg(True), width=groesse, height=groesse)
    (ziel / f"icon-{groesse}.png").write_bytes(bytes(png))
print("ok")
