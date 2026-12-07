"""Build report figures from prototype screenshots. usage: python3 crop.py SHOTDIR FIGDIR"""
import json, sys
from PIL import Image
SH, FIG, S = sys.argv[1], sys.argv[2], 2
# Fig A: full app in Approval mode, trimmed bottom whitespace
im = Image.open(f"{SH}/release_approval.png")
r = dict((k, v) for k, *v in [(x[0], *x[1:]) for x in json.load(open(f"{SH}/release_approval.json"))])
bottom = int((r["stage"][1] + r["stage"][3] + 24) * S)
im.crop((0, 0, im.width, bottom)).save(f"{FIG}/prototype_overview.png", optimize=True)
# Fig B: per mode, stage + golden-item card side by side
for m in ["dialog", "approval", "checking"]:
    im = Image.open(f"{SH}/release_{m}.png")
    r = {x[0]: x[1:] for x in json.load(open(f"{SH}/release_{m}.json"))}
    def crop(k, pad=6):
        x, y, w, h = r[k]; return im.crop((int((x-pad)*S), int((y-pad)*S), int((x+w+pad)*S), int((y+h+pad)*S)))
    st, su = crop("stage"), crop("surfacing")
    # trim the empty lower part of the stage card (keep 28px below its last content row)
    from PIL import ImageChops
    inner = st.crop((40, 40, st.width - 40, st.height - 40)).convert("L")
    bbox = ImageChops.invert(inner).point(lambda v: 255 if v > 18 else 0).getbbox()
    if bbox:
        bottom = min(st.height, 40 + bbox[3] + 56)
        st = st.crop((0, 0, st.width, bottom))
    gap = 16 * S
    out = Image.new("RGB", (st.width + gap + su.width, max(st.height, su.height)), (245, 244, 241))
    out.paste(st, (0, 0)); out.paste(su, (st.width + gap, 0))
    out.save(f"{FIG}/prototype_{m}.png", optimize=True)
    print(m, out.size)
