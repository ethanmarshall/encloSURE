"""Download the Stencil tab's fonts from Google Fonts (github.com/google/fonts) into enclosure/fonts/,
with each family's license, and write enclosure/fonts/fonts.json. Run from the repo root:

    python tools/fetch_fonts.py

The files are committed, so this only needs running to change the list. Pinned to one commit of
google/fonts so the same files come back every time. All are under the SIL Open Font License,
the Apache License 2.0 or the Ubuntu Font Licence, which allow bundling them.
"""

import json
import sys
import urllib.request
from pathlib import Path

COMMIT = "1179807583d55291a13604e30b6affd988d08bb4"
RAW = f"https://raw.githubusercontent.com/google/fonts/{COMMIT}/"
OUT = Path(__file__).resolve().parent.parent / "enclosure" / "fonts"

# key, label, category, path in google/fonts, weight to set on a variable font (None for static files)
FONTS = [
    ("stencil", "Stardos Stencil", "stencil", "ofl/stardosstencil/StardosStencil-Bold.ttf", None),
    ("stencil-sans", "Allerta Stencil", "stencil", "ofl/allertastencil/AllertaStencil-Regular.ttf", None),
    ("saira-stencil", "Saira Stencil One", "stencil", "ofl/sairastencilone/SairaStencilOne-Regular.ttf", None),
    ("black-ops", "Black Ops One", "stencil", "ofl/blackopsone/BlackOpsOne-Regular.ttf", None),
    ("wallpoet", "Wallpoet", "stencil", "ofl/wallpoet/Wallpoet-Regular.ttf", None),
    ("sirin-stencil", "Sirin Stencil", "stencil", "ofl/sirinstencil/SirinStencil-Regular.ttf", None),
    ("big-shoulders-stencil", "Big Shoulders Stencil", "stencil", "ofl/bigshouldersstencildisplay/BigShouldersStencilDisplay[wght].ttf", 800),
    ("montserrat", "Montserrat", "sans", "ofl/montserrat/Montserrat[wght].ttf", 800),
    ("oswald", "Oswald", "sans", "ofl/oswald/Oswald[wght].ttf", 700),
    ("bebas", "Bebas Neue", "sans", "ofl/bebasneue/BebasNeue-Regular.ttf", None),
    ("anton", "Anton", "sans", "ofl/anton/Anton-Regular.ttf", None),
    ("archivo-black", "Archivo Black", "sans", "ofl/archivoblack/ArchivoBlack-Regular.ttf", None),
    ("barlow-condensed", "Barlow Condensed", "sans", "ofl/barlowcondensed/BarlowCondensed-Bold.ttf", None),
    ("lato", "Lato Black", "sans", "ofl/lato/Lato-Black.ttf", None),
    ("poppins", "Poppins", "sans", "ofl/poppins/Poppins-Bold.ttf", None),
    ("rubik", "Rubik", "sans", "ofl/rubik/Rubik[wght].ttf", 700),
    ("work-sans", "Work Sans", "sans", "ofl/worksans/WorkSans[wght].ttf", 700),
    ("fira-sans", "Fira Sans", "sans", "ofl/firasans/FiraSans-Bold.ttf", None),
    ("ubuntu", "Ubuntu", "sans", "ufl/ubuntu/Ubuntu-Bold.ttf", None),
    ("source-sans", "Source Sans 3", "sans", "ofl/sourcesans3/SourceSans3[wght].ttf", 800),
    ("fjalla", "Fjalla One", "sans", "ofl/fjallaone/FjallaOne-Regular.ttf", None),
    ("russo", "Russo One", "sans", "ofl/russoone/RussoOne-Regular.ttf", None),
    ("passion", "Passion One", "sans", "ofl/passionone/PassionOne-Bold.ttf", None),
    ("teko", "Teko", "sans", "ofl/teko/Teko[wght].ttf", 600),
    ("exo2", "Exo 2", "sans", "ofl/exo2/Exo2[wght].ttf", 800),
    ("nunito", "Nunito", "sans", "ofl/nunito/Nunito[wght].ttf", 900),
    ("playfair", "Playfair Display", "serif", "ofl/playfairdisplay/PlayfairDisplay[wght].ttf", 800),
    ("roboto-slab", "Roboto Slab", "serif", "apache/robotoslab/RobotoSlab[wght].ttf", 800),
    ("alfa-slab", "Alfa Slab One", "serif", "ofl/alfaslabone/AlfaSlabOne-Regular.ttf", None),
    ("abril", "Abril Fatface", "serif", "ofl/abrilfatface/AbrilFatface-Regular.ttf", None),
    ("cinzel", "Cinzel", "serif", "ofl/cinzel/Cinzel[wght].ttf", 800),
    ("bitter", "Bitter", "serif", "ofl/bitter/Bitter[wght].ttf", 800),
    ("zilla-slab", "Zilla Slab", "serif", "ofl/zillaslab/ZillaSlab-Bold.ttf", None),
    ("arvo", "Arvo", "serif", "ofl/arvo/Arvo-Bold.ttf", None),
    ("patua", "Patua One", "serif", "ofl/patuaone/PatuaOne-Regular.ttf", None),
    ("ultra", "Ultra", "serif", "apache/ultra/Ultra-Regular.ttf", None),
    ("rye", "Rye (western)", "serif", "ofl/rye/Rye-Regular.ttf", None),
    ("fraktur", "UnifrakturMaguntia (blackletter)", "serif", "ofl/unifrakturmaguntia/UnifrakturMaguntia-Book.ttf", None),
    ("bungee", "Bungee", "display", "ofl/bungee/Bungee-Regular.ttf", None),
    ("titan-one", "Titan One", "display", "ofl/titanone/TitanOne-Regular.ttf", None),
    ("luckiest-guy", "Luckiest Guy", "display", "apache/luckiestguy/LuckiestGuy-Regular.ttf", None),
    ("bangers", "Bangers", "display", "ofl/bangers/Bangers-Regular.ttf", None),
    ("righteous", "Righteous", "display", "ofl/righteous/Righteous-Regular.ttf", None),
    ("audiowide", "Audiowide", "display", "ofl/audiowide/Audiowide-Regular.ttf", None),
    ("orbitron", "Orbitron", "display", "ofl/orbitron/Orbitron[wght].ttf", 900),
    ("bowlby", "Bowlby One SC", "display", "ofl/bowlbyonesc/BowlbyOneSC-Regular.ttf", None),
    ("racing-sans", "Racing Sans One", "display", "ofl/racingsansone/RacingSansOne-Regular.ttf", None),
    ("staatliches", "Staatliches", "display", "ofl/staatliches/Staatliches-Regular.ttf", None),
    ("sigmar", "Sigmar One", "display", "ofl/sigmarone/SigmarOne-Regular.ttf", None),
    ("chewy", "Chewy", "display", "apache/chewy/Chewy-Regular.ttf", None),
    ("fugaz", "Fugaz One", "display", "ofl/fugazone/FugazOne-Regular.ttf", None),
    ("creepster", "Creepster", "display", "ofl/creepster/Creepster-Regular.ttf", None),
    ("carter-one", "Carter One", "display", "ofl/carterone/CarterOne.ttf", None),
    ("black-han-sans", "Black Han Sans", "display", "ofl/blackhansans/BlackHanSans-Regular.ttf", None),
    ("press-start", "Press Start 2P (pixel)", "display", "ofl/pressstart2p/PressStart2P-Regular.ttf", None),
    ("silkscreen", "Silkscreen (pixel)", "display", "ofl/silkscreen/Silkscreen-Bold.ttf", None),
    ("vt323", "VT323 (terminal)", "display", "ofl/vt323/VT323-Regular.ttf", None),
    ("lobster", "Lobster", "script", "ofl/lobster/Lobster-Regular.ttf", None),
    ("pacifico", "Pacifico", "script", "ofl/pacifico/Pacifico-Regular.ttf", None),
    ("permanent-marker", "Permanent Marker", "script", "apache/permanentmarker/PermanentMarker-Regular.ttf", None),
    ("caveat", "Caveat", "script", "ofl/caveat/Caveat[wght].ttf", 700),
    ("dancing-script", "Dancing Script", "script", "ofl/dancingscript/DancingScript[wght].ttf", 700),
    ("kaushan", "Kaushan Script", "script", "ofl/kaushanscript/KaushanScript-Regular.ttf", None),
    ("satisfy", "Satisfy", "script", "apache/satisfy/Satisfy-Regular.ttf", None),
    ("rock-salt", "Rock Salt", "script", "apache/rocksalt/RockSalt-Regular.ttf", None),
    ("shadows-into-light", "Shadows Into Light", "script", "ofl/shadowsintolight/ShadowsIntoLight.ttf", None),
    ("amatic", "Amatic SC", "script", "ofl/amaticsc/AmaticSC-Bold.ttf", None),
    ("special-elite", "Special Elite (typewriter)", "script", "apache/specialelite/SpecialElite-Regular.ttf", None),
    ("roboto-mono", "Roboto Mono", "mono", "ofl/robotomono/RobotoMono[wght].ttf", 700),
    ("space-mono", "Space Mono", "mono", "ofl/spacemono/SpaceMono-Bold.ttf", None),
    ("jetbrains-mono", "JetBrains Mono", "mono", "ofl/jetbrainsmono/JetBrainsMono[wght].ttf", 800),
    ("courier-prime", "Courier Prime", "mono", "ofl/courierprime/CourierPrime-Bold.ttf", None),
    ("share-tech-mono", "Share Tech Mono", "mono", "ofl/sharetechmono/ShareTechMono-Regular.ttf", None),
]
LICENSES = {"ofl": "OFL.txt", "apache": "LICENSE.txt", "ufl": "UFL.txt"}


def get(path: str) -> bytes:
    with urllib.request.urlopen(RAW + path, timeout=60) as r:
        return r.read()


def main() -> int:
    OUT.mkdir(exist_ok=True)
    (OUT / "licenses").mkdir(exist_ok=True)
    manifest = []
    for key, label, cat, path, weight in FONTS:
        kind, family = path.split("/")[:2]
        dest = OUT / f"{key}.ttf"
        if not dest.exists():
            dest.write_bytes(get(path))
        lic = OUT / "licenses" / f"{family}-{LICENSES[kind]}"
        if not lic.exists():
            try:
                lic.write_bytes(get(f"{kind}/{family}/{LICENSES[kind]}"))
            except Exception as e:  # some Apache families keep the license one level up
                print("no license file for", family, e, file=sys.stderr)
        manifest.append({"key": key, "label": label, "category": cat, "file": dest.name, "source": path,
                         "license": {"ofl": "SIL Open Font License 1.1", "apache": "Apache License 2.0", "ufl": "Ubuntu Font Licence 1.0"}[kind],
                         **({"weight": weight} if weight else {})})
        print("ok", key)
    (OUT / "fonts.json").write_text(json.dumps({"source": f"github.com/google/fonts@{COMMIT}", "fonts": manifest}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
