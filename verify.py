from os import environ
from pathlib import Path
from re import fullmatch
from unicodedata import normalize
from zipfile import ZipFile

import freetype
import ots
import uharfbuzz as hb
from fontTools.ttLib import TTFont


def require(condition, message):
    if not condition:
        raise ValueError(message)


tag = environ["GITHUB_REF_NAME"] if environ.get("GITHUB_REF_TYPE") == "tag" else ""
if tag:
    require(fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag),
            f"Expected a vMAJOR.MINOR.PATCH tag, got {tag}")
version = tag[1:] or "0.0.0"
major, minor, patch = map(int, version.split("."))
require(major < 32768 and minor < 64 and patch < 1024, f"{tag}: exceeds OpenType revision allocation")
revision = major + ((minor << 10) | patch) / 65536


def shape(font, text):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    require(all(g.codepoint for g in buf.glyph_infos), f"Missing glyph in {text}")
    return [(g.codepoint, p.x_advance, p.x_offset, p.y_offset)
            for g, p in zip(buf.glyph_infos, buf.glyph_positions)]


def check_sans(path):
    font = hb.Font(hb.Face(path.read_bytes()))
    face = freetype.Face(str(path))
    face.set_pixel_sizes(0, 1000)
    weights = range(300, 901, 50) if face.has_multiple_masters else [None]
    for weight in weights:
        if weight is not None:
            font.set_variations({"wght": weight})
            face.set_var_design_coords([weight])
        require(all(advance > 0 for _, advance, _, _ in shape(font, "`´")), f"{path} {weight}: spacing accents")
        for char in "ÌÍÎÏĪĮİŕŗřț":
            decomposed = normalize("NFD", char)
            result = shape(font, char)
            context = f"{path} {weight}: {char}"
            require(result == shape(font, decomposed), context + " normalization")
            advance = result[0][1]
            require(advance == shape(font, decomposed[0])[0][1], context + " accent width")
            face.load_char(char, freetype.FT_LOAD_NO_HINTING)
            require(abs(face.glyph.advance.x / 64 - advance) <= 1, context + " renderer mismatch")
        if "Italic" in path.name:
            pixels = set()
            origin = 0
            for gid, advance, dx, dy in shape(font, "gj"):
                face.load_glyph(gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
                slot = face.glyph
                bitmap = slot.bitmap
                left = origin + dx + slot.bitmap_left
                top = dy + slot.bitmap_top
                ink = {(left + i % bitmap.pitch, top - i // bitmap.pitch)
                       for i, value in enumerate(bitmap.buffer) if value > 128}
                require(ink and pixels.isdisjoint(ink), f"{path} {weight}: gj collision")
                pixels = ink
                origin += advance


def verify_font(path):
    result = ots.sanitize(str(path), capture_output=True)
    require(result.returncode == 0, f"{path}: {result.stderr.decode()}")
    font = TTFont(path, checkChecksums=2)
    family = families[path.stem.split("-")[0]]
    require(font["name"].getDebugName(10) == f"Renset {family} by Rensberger.",
            f"{path}: unexpected description")
    require(font["name"].getDebugName(5) == f"Version {version}" and
            font["name"].getDebugName(3).startswith(version + ";") and
            font["head"].fontRevision == revision,
            f"{path}: expected version {version}")
    glyf = font["glyf"]
    os = font["OS/2"]
    require(not any(n.platformID == 1 for n in font["name"].names), f"{path}: legacy Macintosh names")
    require(font["name"].getDebugName(8) == "Rensberger" and os.achVendID == "Rens",
            f"{path}: inconsistent manufacturer")
    require(os.usWinAscent >= font["head"].yMax and os.usWinDescent >= -font["head"].yMin,
            f"{path}: Windows clipping bounds")
    require(font["STAT"].table.DesignAxisRecord.Axis[-1].AxisTag == "ital", f"{path}: missing italic metadata")
    if "fvar" in font:
        require(font["head"].flags & 2, f"{path}: missing head bit 1")
        for name, (_, bearing) in font["hmtx"].metrics.items():
            glyph = glyf[name]
            require(getattr(glyph, "xMin", 0) == bearing, f"{path}: {name} sidebearing")
            if glyph.isComposite():
                require(all(not glyf[c.glyphName].isComposite() for c in glyph.components),
                        f"{path}: nested components in {name}")
    if "Sans" in path.name and path.suffix == ".ttf":
        check_sans(path)
    if "Serif" in path.name and "fvar" in font and path.suffix == ".ttf":
        face = hb.Font(hb.Face(path.read_bytes()))
        proof = "Renset Ťț Việt Nam Καλημέρα Привет"
        for weight in (300, 400, 550, 700, 900):
            widths = []
            for size in (8, 12, 16, 20, 28, 36, 48, 60):
                face.set_variations({"wght": weight, "opsz": size})
                widths.append(sum(advance for _, advance, _, _ in shape(face, proof)))
            require(widths[0] > widths[-1], f"{path} {weight}: optical sizing")
    if "Mono" in path.name:
        hhea = font["hhea"]
        require((hhea.ascent, hhea.descent, hhea.lineGap) == (os.sTypoAscender, os.sTypoDescender, os.sTypoLineGap),
                f"{path}: line metrics")
        cmap = font.getBestCmap()
        foot = {glyf[cmap[ord("t")]].coordinates[i] for i in (0, 25)}
        for code, name in cmap.items():
            if normalize("NFD", chr(code)).startswith("t"):
                require(foot.issubset(glyf[name].coordinates), f"{path}: inconsistent {name} foot")
    return font


def verify_pair(desktop, web):
    font = verify_font(desktop)
    browser = verify_font(web)
    require(browser.getBestCmap() == font.getBestCmap(), f"{web}: cmap mismatch")
    require(browser["hmtx"].metrics == font["hmtx"].metrics, f"{web}: metric mismatch")
    return font


families = {"RensetSans": "Sans", "RensetSerif": "Serif", "RensetMono": "Mono",
            "RensetMonoNerd": "Mono Nerd"}
icons = {file.name: f"Icons/{i:02}.txt" for i, file in
         enumerate(sorted(Path("sources/OpenMonoNerd-1.002/licenses").glob("*.txt")), 1)}


def archive_bytes(file):
    if file.name == "NERD-FONTS.md":
        text = file.read_text()
        text = "# Renset Mono Nerd icon notices\n\n" + text[text.index("- Patcher:"):]
        text = text.replace("OpenMono Nerd", "the source font").replace("`licenses`", "`Icons`")
        for original, target in icons.items():
            require(f"`licenses/{original}`" in text, f"Missing icon notice: {original}")
            text = text.replace(f"`licenses/{original}`", f"`{target}`")
        return text.encode()
    if file.name == "nerd-fonts.txt":
        return file.read_bytes().replace(b"made OpenMono Nerd's icons", b"made these icons")
    return file.read_bytes()


def packages(outputs):
    release = Path("release")
    require(len(set(outputs)) == len(outputs) == 68, "Incomplete font family")
    for name in ("Renset", "RensetMono", "RensetMonoNerd", "RensetWeb"):
        licenses = f"{name}/Licenses"
        entries = {
            f"{licenses}/Sans-OFL.txt": release / "figtree-OFL.txt",
            f"{licenses}/Mono-OFL.txt": release / "openmono-OFL.txt",
        }
        if name in ("Renset", "RensetWeb"):
            entries[f"{licenses}/Serif-OFL.txt"] = release / "sourceserif4-OFL.txt"
        if name != "RensetMono":
            entries[f"{licenses}/Icons.md"] = release / "NERD-FONTS.md"
            for original, target in icons.items():
                entries[f"{licenses}/{target}"] = release / "licenses" / original
        for font in outputs:
            key = font.stem.split("-")[0]
            family = families[key]
            folder = font.parent.name.capitalize()
            if name == "Renset":
                folder = f"{family}/{folder}"
            elif name == "RensetWeb":
                if font.suffix != ".woff2":
                    continue
                folder = family
            elif name != key:
                continue
            entries[f"{name}/{folder}/{font.name}"] = font
        yield Path("public/fonts") / (name + ".zip"), entries


def verify_archive(path, files):
    with ZipFile(path) as bundle:
        require(sorted(bundle.namelist()) == sorted(files), f"{path}: unexpected contents")
        for name, source in files.items():
            require(bundle.read(name) == archive_bytes(source), f"{path}: stale {name}")


if __name__ == "__main__":
    release = Path("release")
    files = sorted(release.rglob("Renset*.ttf"))
    require(len(files) == 48, "Expected 48 desktop fonts")
    for path in files:
        if path.parent.name == "variable" or "Mono" in path.name:
            verify_pair(path, release / "web" / (path.stem + ".woff2"))
        else:
            verify_font(path)
    for path, entries in packages(files + list((release / "web").glob("Renset*.woff2"))):
        verify_archive(path, entries)
    print("Verified 48 TTF, 20 WOFF2 and 4 ZIP files")
