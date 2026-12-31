#!/bin/bash
# make_icons.sh — rasterize assets/earditor-icon.svg into the two icons the
# builds consume: assets/Earditor.icns (macOS) and assets/Earditor.ico (Windows).
#
# Run this after editing the SVG, then commit both regenerated icons (the builds
# consume the icons, not the SVG):
#
#     packaging/make_icons.sh && git add packaging/assets/Earditor.ic{ns,o}
#
# ALPHA MUST SURVIVE. The icon is a squircle with rounded corners; a rasterizer
# that flattens transparency to white produces the white-slab Dock icon this
# script exists to avoid. `qlmanage` does exactly that — it is deliberately NOT
# used here.
#
# THE TWO PLATFORMS ARE NOT RENDERED THE SAME. Apple's grid wants the art inset
# to 824/1024 on a transparent canvas, because macOS adds no padding of its own.
# Windows draws icons edge-to-edge, so an inset .ico would render ~20% undersized
# in the taskbar. The SVG therefore holds full-bleed art (what Windows wants) and
# the inset is applied here, in vector space, only for the .icns.
#
# Needs:
#   rsvg-convert   brew install librsvg      (or: pip install cairosvg)
#   Pillow         pip install Pillow        (packs the .ico; nothing else can)
set -euo pipefail

# 2026-12-30: the icon is now a picture (assets/earditor-icon.png, record and loupe), so the SVG is the OLD icon.
# The .icns and .ico come from ~/Code/2026-12-30-app-icons/install_icons.py. Set OLD_ICON=1 to rebuild the old one.
if [ "${OLD_ICON:-0}" != 1 ]; then echo "make_icons.sh draws the old icon; see the note at the top of this script"; exit 1; fi
cd "$(dirname "$0")"

SVG="assets/earditor-icon.svg"
ICNS="assets/Earditor.icns"
ICO="assets/Earditor.ico"

TMP="$(mktemp -d)"
ICONSET="$TMP/Earditor.iconset"
ICODIR="$TMP/ico"
mkdir -p "$ICONSET" "$ICODIR"
trap 'rm -rf "$TMP"' EXIT

[ -f "$SVG" ] || { echo "missing $SVG"; exit 1; }

if command -v rsvg-convert >/dev/null 2>&1; then
  RENDERER=rsvg-convert
elif python3 -c "import cairosvg" >/dev/null 2>&1; then
  RENDERER=cairosvg
else
  echo "No SVG rasterizer found. Install one:" >&2
  echo "  brew install librsvg        # provides rsvg-convert" >&2
  echo "  pip install cairosvg        # needs: brew install cairo" >&2
  exit 1
fi

python3 -c "import PIL" >/dev/null 2>&1 || {
  echo "Pillow not found — needed to pack the .ico. pip install Pillow" >&2
  exit 1
}
echo "renderer: $RENDERER"

# The macOS inset is applied by wrapping the art in a transform and rasterizing
# THAT, rather than by shrinking a finished bitmap: at the 16px slot the art is
# 12.875px, so a bitmap paste would round both the scale and the centring and
# leave the icon visibly off-centre. Vector space has no such rounding.
MACOS_SVG="$TMP/earditor-icon-macos.svg"
python3 - "$SVG" "$MACOS_SVG" <<'PY'
import pathlib, re, sys

core = pathlib.Path(sys.argv[1]).read_text()
inner = re.sub(r"^.*?<svg[^>]*>", "", core, flags=re.S)
inner = re.sub(r"</svg>\s*$", "", inner, flags=re.S)
# 824/1024 = 0.8046875, centred by the 100px margin it leaves on each side.
pathlib.Path(sys.argv[2]).write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
    '<g transform="translate(100 100) scale(0.8046875)">'
    f"{inner}</g></svg>"
)
PY

render() {  # render <src.svg> <px> <outfile>
  case "$RENDERER" in
    rsvg-convert)
      rsvg-convert -w "$2" -h "$2" -f png -o "$3" "$1" ;;
    cairosvg)
      python3 -c "import cairosvg,sys; cairosvg.svg2png(url=sys.argv[1], write_to=sys.argv[2], output_width=int(sys.argv[3]), output_height=int(sys.argv[3]))" \
        "$1" "$3" "$2" ;;
  esac
}

# --- macOS -------------------------------------------------------------------
# iconutil wants this exact set of names; @2x is the same pixel size as the next
# size up, drawn for a retina slot.
for size in 16 32 128 256 512; do
  render "$MACOS_SVG" "$size"         "$ICONSET/icon_${size}x${size}.png"
  render "$MACOS_SVG" "$((size * 2))" "$ICONSET/icon_${size}x${size}@2x.png"
done

# Fail loudly rather than shipping a white slab: a correct render has a
# transparent corner pixel (the squircle's rounded corner).
if command -v sips >/dev/null 2>&1; then
  if ! sips -g hasAlpha "$ICONSET/icon_512x512.png" | grep -q "hasAlpha: yes"; then
    echo "ERROR: rendered PNGs have no alpha channel — the Dock icon would be a white slab." >&2
    exit 1
  fi
fi

iconutil -c icns "$ICONSET" -o "$ICNS"
echo "wrote $ICNS ($(du -h "$ICNS" | cut -f1))"

# --- Windows -----------------------------------------------------------------
# Every layer is rendered from the SVG at its true size rather than downscaled
# from one big bitmap, which is what keeps the 16px taskbar layer legible.
ICO_SIZES="16 32 48 64 128 256"
for size in $ICO_SIZES; do
  render "$SVG" "$size" "$ICODIR/${size}.png"
done

# iconutil is icns-only, so the .ico needs its own packer; Pillow is the one
# that keeps a real alpha channel per layer.
python3 - "$ICO" "$ICODIR" $ICO_SIZES <<'PY'
import pathlib, sys

from PIL import Image

out = pathlib.Path(sys.argv[1])
srcdir = pathlib.Path(sys.argv[2])
sizes = sorted(int(s) for s in sys.argv[3:])

layers = [Image.open(srcdir / f"{s}.png").convert("RGBA") for s in sizes]
for layer, size in zip(layers, sizes):
    if layer.size != (size, size):
        sys.exit(f"ERROR: {size}.png rendered at {layer.size}")
    if layer.getpixel((0, 0))[3] != 0:
        sys.exit(f"ERROR: {size}.png has an opaque corner — alpha was flattened.")

# append_images hands Pillow each native render; without it, ICO would resample
# every layer down from the largest one.
layers[-1].save(
    out,
    format="ICO",
    sizes=[(s, s) for s in sizes],
    append_images=layers[:-1],
)
print(f"wrote {out} ({out.stat().st_size / 1024:.0f}K, layers: {', '.join(map(str, sizes))})")
PY
