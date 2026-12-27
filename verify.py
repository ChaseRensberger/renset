from functools import cache
from os import environ
from itertools import product
from pathlib import Path
from re import fullmatch
from string import ascii_letters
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


def check_spacing(font, face, pairs, context, size=250, features=None):
    face.set_pixel_sizes(0, size)
    rows = {}
    for text in pairs:
        result = shape(font, text, features)
        if len(result) == 1:
            continue
        (first, advance, x, y), (second, _, dx, dy) = result
        for gid in (first, second):
            if gid in rows:
                continue
            face.load_glyph(gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_TARGET_MONO)
            slot = face.glyph
            bitmap = slot.bitmap
            data = bytes(bitmap.buffer)
            lines = {}
            edge = slot.bitmap_left + bitmap.pitch * 8
            for i in range(bitmap.rows):
                row = int.from_bytes(data[i*bitmap.pitch:(i+1)*bitmap.pitch], "big")
                if row:
                    lines[slot.bitmap_top-i] = (edge - row.bit_length(), edge - (row & -row).bit_length() + 1)
            rows[gid] = lines, slot.bitmap_left, slot.bitmap_left + bitmap.width
        left, _, end = rows[first]
        right, start, _ = rows[second]
        require(left and right and y == dy, f"{context}: unexpected rendering for {text}")
        scale = face.units_per_EM / size
        if advance + dx - x + scale * (start - end) >= 0:
            continue
        for line in left.keys() & right.keys():
            gap = advance + dx - x + scale * (right[line][0] - left[line][1])
            require(gap >= 0, f"{context}: {text} collision")


letter_pairs = tuple(a+b for a, b in product(ascii_letters, repeat=2))
vowels = "ĨĩŨũƠơƯư" + "".join(map(chr, range(0x1ea0, 0x1efa)))
sans_letters = ascii_letters + vowels + "ÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝàáâãèéêìíòóôõùúýĂăĐđ"
sans_pairs = tuple(a+b for a, b in product(sans_letters, repeat=2))
alternate_a = "".join(c for c in sans_letters if normalize("NFD", c)[0] == "a")
alternate_pairs = tuple(pair for pair in sans_pairs if pair[0] in alternate_a or pair[1] in alternate_a)
horn_pairs = tuple(a+b for a, b in product("ƠỚỜỞỠỢƯỨỪỬỮỰơớờởỡợưứừửữự", "‘“’”?!"))


def check_sans_details(font, face, context, italic):
    def contours(char, features=None):
        gid, = shape(font, char, features)
        face.load_glyph(gid[0], freetype.FT_LOAD_NO_SCALE)
        outline = face.glyph.outline
        points, ends = outline.points, outline.contours
        return [points[a+1:b+1] for a, b in zip([-1]+ends, ends)]

    reference = [y for x, y in contours("Ã")[-1]]
    for char in "ẼĨŨỮỸ":
        for features in ((None, {"ss02": True}) if char == "Ĩ" else (None,)):
            tilde = [y for x, y in contours(char, features)[-1]]
            require(abs(min(tilde)-min(reference)) <= 2 and abs(max(tilde)-max(reference)) <= 2,
                    f"{context}: {char} tilde height differs from Ã")

    face.set_pixel_sizes(0, 1000)
    for char in "ơớờởỡợ":
        horn, = [part for part in contours(char)[2:] if min(y for x, y in part) == 355]
        face.load_char("o", freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
        slot = face.glyph
        bitmap = slot.bitmap
        for x, y in horn[:2]:
            row = slot.bitmap_top - y - 1
            col = x - slot.bitmap_left
            require(0 <= row < bitmap.rows and 0 <= col < bitmap.width and
                    bitmap._FT_Bitmap.buffer[row*bitmap.pitch+col] > 127,
                    f"{context}: {char} horn outside bowl")

    for char in "ƯỨỪỬỮỰưứừửữự":
        top = 700 if char.isupper() else 500
        parts = contours(char)
        left, right = sorted(x for x, y in parts[0] if y == top)[-2:]
        horn, = [part for part in parts[1:] if min(y for x, y in part) == top-84]
        for x, y in horn[:2]:
            require(left+5 < x + .17*italic*(top-y) < right-5, f"{context}: {char} horn outside stem")
        if char == "ữ":
            require(max(x for x, y in parts[-1]) + 12 < horn[4][0], f"{context}: crowded {char} tilde")

    for original, char in zip("ÂĂÊÔâăêôÓÒÕÚÙóòõúù", "ẬẶỆỘậặệộỚỜỠỨỪớờỡứừ"):
        for features in ((None, {"ss01": True}) if original in "âă" else (None,)):
            expected = contours(original, features)
            actual = contours(char, features)[:-1]
            require(len(expected) == len(actual) and all(
                len(a) == len(b) and all(abs(x-u) <= 2 and abs(y-v) <= 2 for (x,y),(u,v) in zip(a,b))
                for a,b in zip(expected,actual)), f"{context}: {char} differs from {original}")

    dollar = contours("$")[-1]
    for bar in contours("₿")[-4:]:
        require(abs(bar[2][0]-bar[1][0] - (dollar[2][0]-dollar[1][0])) <= 2, f"{context}: ₿ bar")
    crossbar, *_, underline = contours("₫")
    def height(part):
        return max(y for x,y in part) - min(y for x,y in part)
    require(abs(height(crossbar)-height(underline)) <= 2 and
            abs(underline[1][0]-underline[0][0] - .17*italic*height(underline)) <= 2,
            f"{context}: ₫ underline")


def check_rounds(face, context):
    for chars, level in (("OÒÓÔÕÖŌỌỎỐỚ", 350), ("oòóôõöōọỏốớ", 250)):
        strokes = []
        for char in chars:
            face.load_char(char, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
            slot = face.glyph
            bitmap = slot.bitmap
            offset = (slot.bitmap_top-level)*bitmap.pitch
            require(0 <= offset < bitmap.pitch * bitmap.rows, f"{context}: missing stroke in {char}")
            line = bytes(bitmap._FT_Bitmap.buffer[offset:offset+bitmap.width])
            strokes.append(sum(line.lstrip(b"\0").split(b"\0")[0])/255)
        require(min(strokes) > 0 and max(strokes)-min(strokes) <= 3, f"{context}: inconsistent {chars}: {strokes}")


def check_sans(path):
    font = hb.Font(hb.Face(path.read_bytes()))
    face = freetype.Face(str(path))
    weights = range(300, 901, 50) if face.has_multiple_masters else [None]
    for weight in weights:
        if weight is not None:
            font.set_variations({"wght": weight})
            face.set_var_design_coords([weight])
        require(all(advance > 0 for _, advance, _, _ in shape(font, "`´")), f"{path} {weight}: spacing accents")
        for char in alternate_a:
            alternate = shape(font, char, {"ss01": True})
            context = f"{path} {weight}: ss01 {char}"
            require(alternate[0][0] != shape(font, char)[0][0], context + " inactive")
            require(alternate == shape(font, normalize("NFD", char), {"ss01": True}), context + " normalization")
            require(alternate[0][1] == shape(font, "a", {"ss01": True})[0][1], context + " width")
        for pair in ("Tạ", "Tẹ", "Tọ", "Tụ", "ẠV", "ỌY", "Ỵa"):
            base = "".join(normalize("NFD", c)[0] for c in pair)
            for features in (None, {"ss01": True}):
                require(shape(font, pair, features)[0][1:] == shape(font, base, features)[0][1:],
                        f"{path} {weight}: {pair} kerning")
        for char in "IÌÍÎÏĪĮİĲĨỊỈl0":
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
        for char in "ÌÍÎÏĪĮİŕŗřț" + vowels:
            decomposed = normalize("NFD", char)
            result = shape(font, char)
            context = f"{path} {weight}: {char}"
            require(result == shape(font, decomposed), context + " normalization")
            advance = result[0][1]
            require(advance == shape(font, decomposed[0])[0][1], context + " accent width")
            face.load_char(char, freetype.FT_LOAD_NO_SCALE)
            require(abs(face.glyph.advance.x - advance) <= 1, context + " renderer mismatch")
        context = f"{path} {weight}"
        shape(font, "≈∞₿₫ Việt Nam Đường phố")
        check_spacing(font, face, sans_pairs + ("P”", "P’", "r”", "ŕ”", "ýÿ", "ơ”", "”ì"), context, 500)
        check_spacing(font, face, alternate_pairs, context + " ss01", 500, {"ss01": True})
        check_sans_details(font, face, context, "Italic" in path.name)
        check_spacing(font, face, horn_pairs + ("gj", "‘ì", "“ì"), context, 1000)
        check_rounds(face, context)


def check_serif(face, renderer, context, italic):
    joins = [("n", 9, 31), ("m", 9, 26), ("ŋ", 9, 34), ("h", 12, 35), ("ħ", 56, 17)] if italic else [
        ("n", 21, 45), ("m", 21, 45), ("ŋ", 21, 56), ("h", 18, 42), ("ħ", 12, 46)]
    for char, stem, joint in joins:
        renderer.load_char(char, freetype.FT_LOAD_NO_SCALE)
        points = renderer.glyph.outline.points
        require(points[stem][1] - points[joint][1] >= 10, f"{context}: broken {char} shoulder")
    shape(face, "ϏϘϚϜϠ")
    check_spacing(face, renderer, letter_pairs + ("Q,", "KÁ", "RÀ", "Qý", "Tÿ", "ÝÝ", "ϏΑ", "ϏΛ"), context, 500)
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


@cache
def source_notices(family):
    if family == "Sans":
        source = Path("sources/Figtree[wght].ttf")
    elif family == "Serif":
        source = Path("sources/SourceSerif4[opsz,wght].ttf")
    else:
        name = "Open" + family.replace(" ", "")
        source = Path(f"sources/{name}-1.002/woff2/{name}-Regular.woff2")
    with TTFont(source) as font:
        return {key: font["name"].getDebugName(key) for key in (0, 7, 13, 14)}


def verify_notices(font, path, family):
    for key, expected in source_notices(family).items():
        if key == 7 and expected is None:
            continue
        require(expected and font["name"].getDebugName(key) == expected,
                f"{path}: missing or changed upstream notice (name ID {key})")


@cache
def mono_widths():
    with TTFont("sources/OpenMono-1.002/woff2/OpenMono-Regular.woff2") as source:
        return {code: source["hmtx"][name][0] for code, name in source.getBestCmap().items()}


def check_mono(font, path):
    widths = mono_widths()
    cmap = font.getBestCmap()
    require(widths.keys() <= cmap.keys(), f"{path}: missing base characters")
    require(font["post"].isFixedPitch, f"{path}: missing fixed pitch flag")
    for code, name in cmap.items():
        original = widths.get(code, 600)
        expected = 600 if original else 0
        require(font["hmtx"][name][0] == expected, f"{path}: U+{code:04X} expected {expected} advance")
        if original == 1200:
            glyph = font["glyf"][name]
            if code not in (0x2001, 0x2003):
                require(glyph.numberOfContours and 0 <= glyph.xMin < glyph.xMax <= 600,
                        f"{path}: U+{code:04X} outside cell or empty")
    if path.suffix == ".ttf":
        face = hb.Font(hb.Face(path.read_bytes()))
        symbols = "".join(chr(k) for k, width in widths.items() if width == 1200)
        require(all(advance == 600 for _, advance, _, _ in shape(face, symbols)),
                f"{path}: shaped symbol outside grid")
        for text in (symbols, "x→x←x⇒x—x…x", "a->b != c === d => e <=> f"):
            for enabled in (False, True):
                result = shape(face, text, {"calt": enabled})
                require(sum(item[1] for item in result) == 600 * len(text),
                        f"{path}: shaping changed grid width with calt={enabled}")


def check_shared_symbols(font, path, reference, codes):
    cmap = font.getBestCmap()
    other = reference.getBestCmap()
    for code in codes:
        name, target = cmap[code], other[code]
        require(font["hmtx"][name] == reference["hmtx"][target] and
                font["glyf"][name].getCoordinates(font["glyf"]) ==
                reference["glyf"][target].getCoordinates(reference["glyf"]),
                f"{path}: U+{code:04X} differs from {reference['name'].getDebugName(6)}")


def verify_font(path):
    result = ots.sanitize(str(path), capture_output=True)
    require(result.returncode == 0, f"{path}: {result.stderr.decode()}")
    font = TTFont(path, checkChecksums=2)
    family = families[path.stem.split("-")[0]]
    verify_notices(font, path, family)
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
        check_mono(font, path)
        if path.suffix == ".ttf":
            check_spacing(hb.Font(hb.Face(path.read_bytes())), freetype.Face(str(path)), letter_pairs, path, 500)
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
    if "Mono" in desktop.name:
        symbols = [code for code, width in mono_widths().items() if width == 1200]
        check_shared_symbols(browser, web, font, symbols)
        if "Nerd" in desktop.name:
            with TTFont(desktop.with_name(desktop.name.replace("MonoNerd", "Mono"))) as base:
                require(base.getBestCmap().keys() <= font.getBestCmap().keys(), f"{desktop}: missing Mono characters")
                check_shared_symbols(font, desktop, base, symbols)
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
    for path in outputs:
        if path.name.startswith("RensetMono-") and path.suffix == ".ttf":
            style = "Italic" if "Italic" in path.name else "Regular"
            reference = path.with_name(f"RensetMono-{style}.ttf")
            if path != reference:
                with TTFont(path) as font, TTFont(reference) as regular:
                    check_shared_symbols(font, path, regular, map(ord, "․‥…⋮⋯⋰⋱"))
    sources = Path("sources")
    nerd = sources / "OpenMonoNerd-1.002"
    mono_license = sources / "OpenMono-1.002/OFL.txt"
    require(mono_license.read_bytes() == (nerd / "OFL.txt").read_bytes(),
            "Mono Nerd needs a separate license")
    require(len(icons) == 16, "Unexpected number of icon notices")
    require(len(set(outputs)) == len(outputs) == 68, "Incomplete font family")
    for name in ("Renset", *families, "RensetWeb"):
        licenses = f"{name}/Licenses"
        entries = {}
        if name != "RensetSerif":
            entries[f"{licenses}/Sans-OFL.txt"] = sources / "figtree-OFL.txt"
        if name in ("Renset", "RensetWeb", "RensetSerif"):
            entries[f"{licenses}/Serif-OFL.txt"] = sources / "sourceserif4-OFL.txt"
        if name in ("Renset", "RensetWeb", "RensetMono", "RensetMonoNerd"):
            entries[f"{licenses}/Mono-OFL.txt"] = mono_license
        if name in ("Renset", "RensetWeb", "RensetMonoNerd"):
            entries[f"{licenses}/Icons.md"] = nerd / "NERD-FONTS.md"
            for original, target in icons.items():
                entries[f"{licenses}/{target}"] = nerd / "licenses" / original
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
    print("Verified 48 TTF, 20 WOFF2 and 6 ZIP files")
