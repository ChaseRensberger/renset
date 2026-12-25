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


def shape(font, text, features=None):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, features)
    require(all(g.codepoint for g in buf.glyph_infos), f"Missing glyph in {text}")
    return [(g.codepoint, p.x_advance, p.x_offset, p.y_offset)
            for g, p in zip(buf.glyph_infos, buf.glyph_positions)]


def check_spacing(font, face, pairs, context, size=250):
    face.set_pixel_sizes(0, size)
    threshold = bytes(int(i > 127) for i in range(256))
    rows = {}
    for text in pairs:
        (first, advance, x, y), (second, _, dx, dy) = shape(font, text)
        for gid in (first, second):
            if gid in rows:
                continue
            face.load_glyph(gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
            slot = face.glyph
            bitmap = slot.bitmap
            data = bytes(bitmap.buffer).translate(threshold)
            rows[gid] = {}
            for i in range(bitmap.rows):
                row = data[i*bitmap.pitch:i*bitmap.pitch+bitmap.width]
                if 1 in row:
                    rows[gid][slot.bitmap_top-i] = (slot.bitmap_left + row.index(1),
                                                   slot.bitmap_left + row.rindex(1) + 1)
        left, right = rows[first], rows[second]
        require(left and right and y == dy, f"{context}: unexpected rendering for {text}")
        for line in left.keys() & right.keys():
            gap = advance + dx - x + face.units_per_EM / size * (right[line][0] - left[line][1])
            require(gap >= 0, f"{context}: {text} collision")


def check_sans(path):
    font = hb.Font(hb.Face(path.read_bytes()))
    face = freetype.Face(str(path))
    weights = range(300, 901, 50) if face.has_multiple_masters else [None]
    for weight in weights:
        if weight is not None:
            font.set_variations({"wght": weight})
            face.set_var_design_coords([weight])
        require(all(advance > 0 for _, advance, _, _ in shape(font, "`´")), f"{path} {weight}: spacing accents")
        for char in "IÌÍÎÏĪĮİĲl0":
            alternate = shape(font, char, {"ss02": True})
            require(alternate[0][0] != shape(font, char)[0][0], f"{path} {weight}: inactive ss02 {char}")
            require(alternate == shape(font, normalize("NFD", char), {"ss02": True}),
                    f"{path} {weight}: inconsistent ss02 {char}")
        for char in "iïäjġ.:;!?¡¿÷":
            face.load_char(char, freetype.FT_LOAD_NO_SCALE)
            outline = face.glyph.outline
            points = outline.points
            count = 0
            start = 0
            for end in outline.contours:
                part = points[start:end+1]
                start = end+1
                if len(part) not in (12, 14):
                    continue
                ys = [y for x, y in part]
                height = max(ys) - min(ys)
                if char.isalpha() and min(ys) < 500:
                    continue
                xs = [x - (.17*y if "Italic" in path.name else 0) for x, y in part]
                require(abs(max(xs)-min(xs)-height) <= 5 and
                        sum(y in (min(ys), max(ys)) for y in ys) >= 8,
                        f"{path} {weight}: distorted dot on {char}")
                count += 1
            require(count == (2 if char in "ïä:÷" else 1), f"{path} {weight}: dot count on {char}")
        for char in "ÌÍÎÏĪĮİŕŗřț":
            decomposed = normalize("NFD", char)
            result = shape(font, char)
            context = f"{path} {weight}: {char}"
            require(result == shape(font, decomposed), context + " normalization")
            advance = result[0][1]
            require(advance == shape(font, decomposed[0])[0][1], context + " accent width")
            face.load_char(char, freetype.FT_LOAD_NO_SCALE)
            require(abs(face.glyph.advance.x - advance) <= 1, context + " renderer mismatch")
        check_spacing(font, face, ("P”", "P’", "r”", "qj"), f"{path} {weight}")
        check_spacing(font, face, ("gj",), f"{path} {weight}", 1000)


def check_serif(face, renderer, context, italic):
    joins = [("n", 9, 31), ("m", 9, 26), ("ŋ", 9, 34), ("h", 12, 35), ("ħ", 56, 17)] if italic else [
        ("n", 21, 45), ("m", 21, 45), ("ŋ", 21, 56), ("h", 18, 42), ("ħ", 12, 46)]
    for char, stem, joint in joins:
        renderer.load_char(char, freetype.FT_LOAD_NO_SCALE)
        points = renderer.glyph.outline.points
        require(points[stem][1] - points[joint][1] >= 10, f"{context}: broken {char} shoulder")
    pairs = ("qf", "Qf", "Qj", "Q,", "Wh", "Yh", "gf", "tA", "tx", "fW", "fY") if italic else (
        "fb", "fh", "fk", "qj", "Qj", "tJ", "Tv", "Ty", "Tz")
    check_spacing(face, renderer, pairs, context)
    for text in ("t", "ft", "fft"):
        result = shape(face, text)
        require(len(result) == 1, f"{context}: missing {text} ligature")
        renderer.load_glyph(result[0][0], freetype.FT_LOAD_NO_SCALE)
        outline = renderer.glyph.outline
        start = 0
        for end in outline.contours:
            if end-start+1 == (25 if italic else 27):
                foot = outline.points[start:end+1]
                break
            start = end+1
        else:
            raise ValueError(f"{context}: missing {text} foot")
        top = 16 if italic else 19
        require(all(y == foot[top][1] for x, y in foot[top:-4]) and
                all(y == foot[0][1] for x, y in foot[-4:-1]), f"{context}: curled {text}")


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
    if "Serif" in path.name and path.suffix == ".ttf":
        face = hb.Font(hb.Face(path.read_bytes()))
        renderer = freetype.Face(str(path))
        check_serif(face, renderer, path, "Italic" in path.name)
    if "Serif" in path.name and "fvar" in font and path.suffix == ".ttf":
        proof = "Renset Ťț Việt Nam Καλημέρα Привет"
        for weight in (300, 400, 550, 700, 900):
            widths = []
            for size in (8, 12, 16, 20, 28, 36, 48, 60):
                coords = {"wght": weight, "opsz": size}
                face.set_variations(coords)
                renderer.set_var_design_coords([coords[a.axisTag] for a in font["fvar"].axes])
                check_serif(face, renderer, f"{path} {coords}", "Italic" in path.name)
                widths.append(sum(advance for _, advance, _, _ in shape(face, proof)))
            require(widths[0] > widths[-1], f"{path} {weight}: optical sizing")
    if "Mono" in path.name:
        hhea = font["hhea"]
        require((hhea.ascent, hhea.descent, hhea.lineGap) == (os.sTypoAscender, os.sTypoDescender, os.sTypoLineGap),
                f"{path}: line metrics")
        cmap = font.getBestCmap()
        if "Italic" in path.name:
            loop = glyf[cmap[ord("g")]]
            p = loop.coordinates
            for thickness in (p[38][0] - p[32][0], p[7][0] - p[44][0]):
                target = 84 + (os.usWeightClass - 400) * .12
                require(abs(thickness - target) <= 3, f"{path}: italic g stroke weight")
            for code, name in cmap.items():
                if normalize("NFD", chr(code)).startswith("g"):
                    require(glyf[name].coordinates[:len(p)] == p[:], f"{path}: inconsistent {name} bowl")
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
