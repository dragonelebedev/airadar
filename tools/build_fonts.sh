#!/usr/bin/env bash
# AI RADAR Latvija — fontu vendorings (dizaina brief 4.4, ceļš A).
# Sofia Sans (OFL): iesaldē krievu kirilicas formas (locl cyrl/"RUS ") cmap tabulā,
# apgriež līdz latin + latin-ext + cyrillic + tipogrāfijas zīmēm un saglabā woff2 failus web/vendor/fonts/.
# Rīki tiek uzstādīti izolētā mapē (bez globālas instalācijas). Palaist no projekta saknes:
#   bash tools/build_fonts.sh
set -euo pipefail
PY="${PY:-python}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${WORK:-$ROOT/tools/.fontbuild}"
OUT="$ROOT/web/vendor/fonts"
mkdir -p "$WORK" "$OUT"
cd "$WORK"

# 0. rīki
"$PY" -m pip install --quiet --target ./py fonttools brotli opentype-feature-freezer
export PYTHONPATH="$WORK/py"

# 1. avoti (OFL, Google Fonts repozitorijs)
G="https://github.com/google/fonts/raw/main/ofl"
curl -sSL -o SofiaSans.ttf              "$G/sofiasans/SofiaSans%5Bwght%5D.ttf"
curl -sSL -o SofiaSansSemiCondensed.ttf "$G/sofiasanssemicondensed/SofiaSansSemiCondensed%5Bwght%5D.ttf"
curl -sSL -o SofiaSansCondensed.ttf     "$G/sofiasanscondensed/SofiaSansCondensed%5Bwght%5D.ttf"
curl -sSL -o OFL.txt                    "$G/sofiasans/OFL.txt"

# 2. krievu formas cmap tabulā (valodas tags ar atstarpi "RUS ")
for f in SofiaSans SofiaSansSemiCondensed SofiaSansCondensed; do
  "$PY" -c "import sys; from opentype_feature_freezer.cli import main; sys.argv=['pyftfeatfreeze','-f','locl','-s','cyrl','-l','RUS ','-S','-U','RU','$f.ttf','$f-RU.ttf']; main()"
done

# 3. apakškopa + woff2 (σ un Δ – aprēķina komponentam)
U="U+0000-00FF,U+0100-017F,U+0400-045F,U+0490-0491,U+2009,U+2010-2015,U+2018-201E,U+2022,U+2026,U+2030,U+2032-2033,U+2039-203A,U+202F,U+20AC,U+2116,U+2122,U+2190-2193,U+2212,U+2264-2265,U+00B1,U+00D7,U+03C3,U+0394"
for f in SofiaSans SofiaSansSemiCondensed SofiaSansCondensed; do
  "$PY" -m fontTools.subset "$f-RU.ttf" --unicodes="$U" \
    --layout-features='kern,liga,calt,ccmp,locl,mark,mkmk,tnum,pnum,lnum,case,frac,numr,dnom' \
    --flavor=woff2 --output-file="$OUT/$f.woff2"
done
cp OFL.txt "$OUT/OFL.txt"

# 4. pārbaude: ass diapazons un krievu "д" (platums 507, bulgāru forma 539)
"$PY" - "$OUT" <<'EOF'
import sys, os
from fontTools.ttLib import TTFont
for n in ("SofiaSans", "SofiaSansSemiCondensed", "SofiaSansCondensed"):
    f = TTFont(os.path.join(sys.argv[1], n + ".woff2"))
    g = f.getBestCmap()[0x0434]
    print(n, [(a.axisTag, a.minValue, a.maxValue) for a in f["fvar"].axes], "d-advance", f["hmtx"][g][0])
EOF
