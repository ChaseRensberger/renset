from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from shutil import copyfile, copytree
from unicodedata import normalize
from fontTools.pens.recordingPen import RecordingPen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._g_l_y_f import USE_MY_METRICS
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.ttLib.tables.ttProgram import Program
from fontTools.otlLib.builder import buildStatTable
from fontTools.ttLib.ttVisitor import TTVisitor
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
from fontTools.varLib.instancer import instantiateVariableFont
import uharfbuzz as hb
from verify import packages, require, verify_archive, verify_font, verify_pair, version, revision, tag

vendor = "Rens"
sources = sorted(p for p in Path("sources").rglob("*") if p.suffix in (".ttf", ".woff2"))
checksums = {path: digest for digest, path in (line.split() for line in Path("sources/fonts.sha256").read_text().splitlines())}
require(set(checksums) == {p.as_posix() for p in sources}, "Unexpected or missing source fonts")
for path in sources:
    require(sha256(path.read_bytes()).hexdigest() == checksums[path.as_posix()], f"Source changed: {path}")

web = Path("public/fonts")
release = Path("release")
outputs = []
for directory in (web, release / "static", release / "variable", release / "web"):
    directory.mkdir(parents=True, exist_ok=True)
for license in Path("sources").glob("*txt"):
    for directory in (release, web):
        copyfile(license, directory / license.name)


def flatten_components(font):
    glyf = font["glyf"]
    variations = font["gvar"].variations

    def expand(name):
        glyph = glyf[name]
        if not glyph.isComposite() or not any(glyf[c.glyphName].isComposite() for c in glyph.components):
            return
        parts = []
        regions = {tuple(sorted(v.axes.items())): v.coordinates for v in variations[name]}
        for i, parent in enumerate(glyph.components):
            child = glyf[parent.glyphName]
            if not child.isComposite():
                parts.append((parent, i, 1, {}))
                continue
            expand(parent.glyphName)
            sign, xy, yx, sy, x, y = parent.getComponentInfo()[1]
            require(sign == sy and sign in (-1, 1) and not xy and not yx, f"{name}: unsupported transform")
            for j, original in enumerate(child.components):
                part = deepcopy(original)
                part.x, part.y = round(x + sign * part.x), round(y + sign * part.y)
                if sign == -1:
                    if hasattr(part, "transform"):
                        del part.transform
                    else:
                        part.transform = [[-1, 0], [0, -1]]
                if not parent.flags & USE_MY_METRICS:
                    part.flags &= ~USE_MY_METRICS
                deltas = {tuple(sorted(v.axes.items())): v.coordinates[j] for v in variations[parent.glyphName]}
                parts.append((part, i, sign, deltas))
        empty = [None] * (len(glyph.components) + 4)
        glyph.components = [part for part, *_ in parts]
        variations[name] = []
        for region in sorted(set(regions).union(*(d for *_, d in parts))):
            original = regions.get(region, empty)
            offsets = []
            for _, i, sign, deltas in parts:
                x, y = original[i] or (0, 0)
                dx, dy = deltas.get(region) or (0, 0)
                offsets.append((round(x + sign * dx), round(y + sign * dy)))
            variations[name].append(TupleVariation(dict(region), offsets + original[-4:]))

    for name in font.getGlyphOrder():
        expand(name)


def sync_metrics(font):
    glyf = font["glyf"]
    metrics = font["hmtx"].metrics
    for name in font.getGlyphOrder():
        glyph = glyf[name]
        if not glyph.numberOfContours:
            continue
        glyph.recalcBounds(glyf)
        width = metrics[name][0]
        metrics[name] = width, glyph.xMin
        if glyph.isComposite():
            for component in glyph.components:
                if width != metrics[component.glyphName][0]:
                    component.flags &= ~USE_MY_METRICS
    font["OS/2"].recalcAvgCharWidth(font)


def identify(font, family, origin):
    font["head"].fontRevision = revision
    font["OS/2"].achVendID = vendor
    names = font["name"]
    names.removeNames(nameID=11)
    for key, value in {3: f"{version};{vendor};{names.getDebugName(6)}", 5: f"Version {version}",
                       8: "Rensberger", 10: f"{family} by Rensberger, adapted from {origin}."}.items():
        names.removeNames(nameID=key)
        names.setName(value, key, 3, 1, 0x409)


def broaden(font, ratio):
    def scale(value):
        return round(value * ratio)

    class Positioning(TTVisitor):
        def visitAttr(self, obj, attr, value):
            if attr in {"XCoordinate", "XAdvance", "XPlacement"}:
                setattr(obj, attr, scale(value))
                return False
            return super().visitAttr(obj, attr, value)

    Positioning().visit(font["GPOS"])
    for name in font.getGlyphOrder():
        glyph = font["glyf"][name]
        if glyph.isComposite():
            for component in glyph.components:
                component.x = scale(component.x)
        elif glyph.numberOfContours:
            for i, (x, y) in enumerate(glyph.coordinates):
                glyph.coordinates[i] = scale(x), y
        width, bearing = font["hmtx"][name]
        font["hmtx"][name] = scale(width), scale(bearing)
        for variation in font["gvar"].variations.get(name, []):
            variation.coordinates = [
                (scale(delta[0]), delta[1]) if delta is not None else None
                for delta in variation.coordinates
            ]
    for data in font["HVAR"].table.VarStore.VarData:
        data.Item = [[scale(v) for v in row] for row in data.Item]
        data.calculateNumShorts()
    sync_metrics(font)


def reshape(font, name, draw):
    glyph = font["glyf"][name]
    coords, _ = font["glyf"]._getCoordinatesAndControls(name, font["hmtx"].metrics)
    original = list(glyph.coordinates)
    draw(glyph.coordinates)
    for variation in font["gvar"].variations[name]:
        variation.calcInferredDeltas(coords, glyph.endPtsOfContours)
        master = [(x + dx, y + dy) for (x, y), (dx, dy) in zip(original, variation.coordinates)]
        draw(master)
        variation.coordinates[:-4] = [(x - a, y - b) for (x, y), (a, b) in zip(master, glyph.coordinates)]


def level_t(font, serif, italic):
    def draw(points):
        offset = 13 if serif and len(points) > 33 else 0
        p = list(points)[offset:]
        if not serif:
            top, bottom = 17, 0
            end = 20
            right = p[21][0] + 8
            p[11] = p[11][0] + 23, p[10][1]
            p[12] = p[12][0] + 23, p[13][1]
        elif italic:
            top, bottom, end = 24, 8, 28
            right = p[29][0] - 8
            for i in range(8):
                p[i] = p[i][0] + (12 if i in (4, 5) else 0), p[3 if i in (1, 2, 3, 4) else 0][1]
            p[2] = p[3][0] - 18, p[3][1]
        else:
            top, bottom, end = 23, 4, 26
            right = p[27][0] - 10
            for i in (2, 3):
                p[i] = p[i][0] + 10, p[3 - i][1]
            p[13] = p[13][0], p[1][1]
            p[14] = p[14][0], p[1][1]
        finish = right + (round((p[top][1] - p[bottom][1]) * .17) if italic else 0)
        for i in range(top + 1, end + 1):
            p[i] = round(p[top][0] + (finish - p[top][0]) * (i - top) / (end - top)), p[top][1]
        for i in range(end + 1, end + 4):
            p[i] = round(right + (p[bottom][0] - right) * (i - end - 1) / 3), p[bottom][1]
        for i, point in enumerate(p):
            points[offset + i] = point

    for name in ("t", "tcaron"):
        if not font["glyf"][name].isComposite():
            reshape(font, name, draw)
        if not serif:
            width, bearing = font["hmtx"][name]
            font["hmtx"][name] = width + 17, bearing


def loop_g(font, italic):
    def master(heavy):
        raw = TTGlyphPen(None)
        pen = TransformPen(raw, (1, 0, .17, 1, -36, 0)) if italic else raw
        x = 274 + 12 * heavy
        ear = 542 + 27 * heavy
        pen.moveTo((x, 512))
        pen.qCurveTo((x + 38, 512), (x + 72, 500))
        pen.lineTo((ear, 500))
        pen.lineTo((ear, 445 - 64 * heavy))
        pen.lineTo((438 + 41 * heavy, 445 - 64 * heavy))
        pen.qCurveTo((482 + 42 * heavy, 402 - 36 * heavy), (482 + 42 * heavy, 332))
        pen.qCurveTo((482 + 42 * heavy, 248), (408 + 38 * heavy, 155), (x, 155))
        pen.qCurveTo((223, 155), (184, 168))
        pen.qCurveTo((138 + 46 * heavy, 156), (138 + 46 * heavy, 124))
        pen.qCurveTo((138 + 46 * heavy, 91), (198 + 32 * heavy, 91))
        pen.lineTo((365, 91))
        edge = 534 + (14 if italic else 42) * heavy
        pen.qCurveTo((edge, 91), (edge, -58))
        pen.qCurveTo((edge, -212), (350, -212))
        pen.lineTo((202, -212))
        pen.qCurveTo((45 - 19 * heavy, -212), (45 - 19 * heavy, -91))
        pen.qCurveTo((45 - 19 * heavy, -24), (112 - 22 * heavy, 14))
        pen.qCurveTo((78 - 38 * heavy, 45), (78 - 38 * heavy, 110))
        pen.qCurveTo((78 - 38 * heavy, 166), (131 - 40 * heavy, 192))
        pen.qCurveTo((66 - 28 * heavy, 239), (66 - 28 * heavy, 332))
        pen.qCurveTo((66 - 28 * heavy, 418), (162 - 18 * heavy, 512), (x, 512))
        pen.closePath()
        rx, ry = 146 - 70 * heavy, 125 - 58 * heavy
        pen.moveTo((x, 333 + ry))
        dx, dy = round(.44 * rx), round(.44 * ry)
        pen.qCurveTo((x - dx, 333 + ry), (x - rx, 333 + dy), (x - rx, 333))
        pen.qCurveTo((x - rx, 333 - dy), (x - dx, 333 - ry), (x, 333 - ry))
        pen.qCurveTo((x + dx, 333 - ry), (x + rx, 333 - dy), (x + rx, 333))
        pen.qCurveTo((x + rx, 333 + dy), (x + dx, 333 + ry), (x, 333 + ry))
        pen.closePath()
        high, low = 36 - 57 * heavy, -158 + 55 * heavy
        left, right = 105 + 67 * heavy, 473 - (62 if italic else 48) * heavy
        pen.moveTo((209, high))
        pen.qCurveTo((left, high), (left, (high + low) // 2))
        pen.qCurveTo((left, low), (209, low))
        pen.lineTo((354, low))
        pen.qCurveTo((right, low), (right, (high + low) // 2))
        pen.qCurveTo((right, high), (354, high))
        pen.closePath()
        return raw.glyph()

    light, black = master(0), master(1)
    variation, = font["gvar"].variations["g"]
    variation.coordinates[:-4] = list(black.coordinates - light.coordinates)
    font["glyf"]["g"] = light
    light.recalcBounds(font["glyf"])
    font["hmtx"]["g"] = font["hmtx"]["g"][0], light.xMin


def sans_details(font, italic):
    def flat_f(p):
        start = 4 if italic else 8
        end = p[start + 3][0] - 4
        for i in range(1, 4):
            x, y = p[start]
            p[start + i] = round(x + (end - x) * i / 3), y
        for i in range(3):
            x, y = p[start + 7]
            edge = end - (round(.17 * (p[start][1] - y)) if italic else 0)
            p[start + 4 + i] = round(edge + (x - edge) * i / 3), y

    def block_dot(p):
        cx = p[0][0]
        w = round((p[9][0] - p[3][0]) * .43)
        h = p[6][1]
        bottom = round(582 + (p[0][1] - 548) * .28)
        shear = round((h - bottom) * .085) if italic else 0
        for i, (x, y) in enumerate([(0,0),(-.94,0),(-1,.02),(-1,.5),(-1,.98),(-.94,1),(0,1),(.94,1),(1,.98),(1,.5),(1,.02),(.94,0)]):
            p[i] = round(cx + w*x + shear*(2*y-1)), round(bottom + (h-bottom)*y)

    reshape(font, "f", flat_f)
    reshape(font, "uni0307", block_dot)
    if not italic:
        reshape(font, "j", block_dot)
    else:
        widths = font["HVAR"].table.AdvWidthMap.mapping
        for name, offset, delta in (("grave", -28, 44), ("acute", 10, -190)):
            glyph = font["glyf"][name]
            glyph.components[0].x = offset
            font["hmtx"][name] = 225, 0
            variation, = font["gvar"].variations[name]
            variation.coordinates[0] = delta, 0
            variation.coordinates[-3] = 101, 0
            widths[name] = widths["I.ss02"]
    loop_g(font, italic)


def edit(font, serif, italic):
    level_t(font, serif, italic)
    def move(letter, index, x, y):
        glyph = font["glyf"][letter]
        for variation in font["gvar"].variations[letter]:
            variation.calcInferredDeltas(font["glyf"]._getCoordinatesAndControls(letter, font["hmtx"].metrics)[0], glyph.endPtsOfContours)
        a, b = glyph.coordinates[index]
        glyph.coordinates[index] = a + x, b + y

    if serif:
        shoulders = [("n", 28), ("h", 32), ("m", 23), ("m", 58)] if italic else [
            ("n", 42), ("h", 39), ("m", 42), ("m", 75)]
        for letter, start in shoulders:
            for offset, lift in enumerate([0, 12, 22, 29, 28, 28, 22, 12]):
                move(letter, start + offset, 0, lift)
        for index, delta in enumerate([(-5, -4), (-12, -15), (-12, -15), (-5, -4)]):
            move("e", (36 if italic else 35) + index, *delta)
        if not italic:
            for index, lift in enumerate([4, 7, 8, 8, 8, 8, 8, 8, 7, 4], 12):
                move("e", index, 0, lift)
    else:
        sans_details(font, italic)
        defaults = font.getBestCmap().copy()
        for cmap in font["cmap"].tables:
            if cmap.isUnicode():
                for char in "IÌÍÎÏĪĮİĲ":
                    if ord(char) in cmap.cmap:
                        cmap.cmap[ord(char)] = defaults[ord(char)] + ".ss02"
        for letter, index, extension in [("r", 6, 35), ("f", 18 if italic else 20, 20)]:
            move(letter, index, extension, 0)
            move(letter, index + 1, extension, 0)
            width, bearing = font["hmtx"][letter]
            font["hmtx"][letter] = width + extension - 6, bearing
        for char in "ŕŗřț":
            name = font.getBestCmap()[ord(char)]
            base = normalize("NFD", char)[0]
            font["hmtx"][name] = font["hmtx"][base][0], font["hmtx"][name][1]
        if italic:
            font["glyf"]["tcaron"].components[0].flags &= ~USE_MY_METRICS
        move("r", 5, -12, 0)
        move("r", 8, -12, 0)
        for letter, index, direction in [("c", 11 + italic, 1), ("c", 26 + italic, -1), ("e", 19 + italic, -1)]:
            for i in (index, index + 1):
                move(letter, i, -6, 9 * direction)
    for char in ",’”":
        letter = font.getBestCmap()[ord(char)]
        glyph = font["glyf"][letter]
        if glyph.isComposite():
            continue
        bottom, top = glyph.yMin, glyph.yMax
        for i, (x, y) in enumerate(glyph.coordinates):
            factor = max(0, (top - y) / (top - bottom) * 2 - 1)
            if factor:
                move(letter, i, -round(14 * factor), -round(9 * factor))
    broaden(font, 1.055 if serif else 1.058)


def static_name(font, family, weight, italic):
    label = ["Light", "Regular", "Medium", "SemiBold", "Bold", "ExtraBold", "Black"][weight // 100 - 3]
    style = ("Italic" if label == "Regular" else label + " Italic") if italic else label
    legacy = family if weight in (400, 700) else family + " " + label
    sub = style if weight in (400, 700) else ("Italic" if italic else "Regular")
    ps = family.replace(" ", "") + "-" + style.replace(" ", "")
    names = font["name"]
    for key, value in {1: legacy, 2: sub, 3: f"{version};{vendor};{ps}", 4: family + " " + style, 6: ps, 16: family, 17: style}.items():
        names.removeNames(nameID=key)
        names.setName(value, key, 3, 1, 0x409)
    font["head"].macStyle = int(weight == 700) | (italic << 1)
    os = font["OS/2"]
    os.fsSelection = (os.fsSelection & ~97) | (32 if weight == 700 else 0) | (64 if sub == "Regular" else 0) | italic
    return ps


def build(path):
    font = TTFont(path, recalcTimestamp=False)
    serif = "Serif" in path.name
    italic = "Italic" in path.name
    family = "Renset Serif" if serif else "Renset Sans"
    stem = family.replace(" ", "") + ("-Italic" if italic else "")
    font.flavor = "woff2"
    font.save(web / ("Base" + stem.removeprefix("Renset") + ".woff2"))
    font.flavor = None
    edit(font, serif, italic)
    if "DSIG" in font:
        del font["DSIG"]
    if serif:
        font["OS/2"].usWinAscent, font["OS/2"].usWinDescent = 1036, 335
        instantiateVariableFont(font, {"wght": (300, 400, 900)}, inplace=True)
        stat = font["STAT"]
        del font["STAT"]
        instantiateVariableFont(font, {"opsz": (8, 20, 28)}, inplace=True)
        next(axis for axis in font["fvar"].axes if axis.axisTag == "opsz").maxValue = 60
        font["STAT"] = stat
        flatten_components(font)
        sync_metrics(font)
    font["name"].names = [n for n in font["name"].names if n.platformID != 1]
    for record in font["name"].names:
        if record.nameID in (1, 3, 4, 6, 16, 25) or record.nameID > 255:
            record.string = record.toUnicode().replace("Source Serif 4", family).replace("SourceSerif4", "RensetSerif").replace("Figtree", "RensetSans" if record.nameID in (6, 25) or record.nameID > 255 else family)
    identify(font, family, "Source Serif 4" if serif else "Figtree")
    for instance in font["fvar"].instances:
        if all(instance.coordinates[a.axisTag] == a.defaultValue for a in font["fvar"].axes):
            instance.postscriptNameID = 6
    vf = release / "variable" / (stem + ".ttf")
    font.save(vf)
    font.flavor = "woff2"
    font.save(web / (stem + ".woff2"))
    copyfile(web / (stem + ".woff2"), release / "web" / (stem + ".woff2"))
    font.flavor = None
    outputs.extend([vf, release / "web" / (stem + ".woff2")])
    verify_pair(vf, outputs[-1])
    coverage = TTFont(path).getBestCmap().keys()
    for weight in range(300, 901, 100):
        location = {"wght": weight}
        if serif:
            location["opsz"] = 16
        static = instantiateVariableFont(font, location)
        sync_metrics(static)
        ps = static_name(static, family, weight, italic)
        out = release / "static" / (ps + ".ttf")
        static.save(out)
        outputs.append(out)
        checked = verify_font(out)
        require(checked.getBestCmap().keys() == coverage and "fvar" not in checked, f"{ps}: static coverage")
        t = checked["glyf"]["t"].coordinates
        level = [(6, 11), (5, 12), (17, 20), (0, 21)] if not serif else (
            [(1, 4), (0, 5), (24, 28), (8, 29)] if italic else [(1, 2), (0, 3), (23, 26), (4, 27)])
        require(all(t[a][1] == t[b][1] for a, b in level), f"{ps}: uneven t")
        buf = hb.Buffer()
        buf.add_str("Il1 0O research, café — inference 42%")
        buf.guess_segment_properties()
        hb.shape(hb.Font(hb.Face(out.read_bytes())), buf)
        require(all(g.codepoint for g in buf.glyph_infos), f"{ps}: missing glyph")
    print(stem, "verified")


def mono_letters(font, sans):
    glyf = font["glyf"]
    loop = sans["glyf"]["g"]
    scale = 498 / (loop.xMax - loop.xMin)
    transform = (scale, 0, 0, 528 / loop.yMax, 51 - scale * loop.xMin, 0)
    for code, name in font.getBestCmap().items():
        if not normalize("NFD", chr(code)).startswith("g"):
            continue
        pen = TTGlyphPen(None)
        loop.draw(TransformPen(pen, transform), sans["glyf"])
        if name != "g":
            accent = RecordingPen()
            glyf[name].draw(accent, glyf)
            start = 0
            for i, (op, args) in enumerate(accent.value):
                if op == "moveTo":
                    start = i
                elif op == "closePath" and accent.value[start][1][0][1] > 528:
                    for method, points in accent.value[start:i+1]:
                        getattr(pen, method)(*points)
        glyph = pen.glyph()
        require(glyph.numberOfContours == (3 if name == "g" else 4), f"{name}: missing accent")
        glyf[name] = glyph
        font["hmtx"][name] = 600, 51
    foot = {glyf["t"].coordinates[i] for i in (0, 25)}
    for code, name in font.getBestCmap().items():
        if normalize("NFD", chr(code)).startswith("t"):
            points = glyf[name].coordinates
            matches = [i for i, point in enumerate(points) if point in foot]
            require(len(matches) == 2, f"{name}: unexpected terminal")
            for i in matches:
                x, y = points[i]
                points[i] = x - 34, y
    for name in ("i", "j", "period", "colon", "semicolon"):
        glyph = glyf[name]
        start = 0
        for end in glyph.endPtsOfContours:
            if end - start == 3:
                for i in range(start, end + 1):
                    x, y = glyph.coordinates[i]
                    glyph.coordinates[i] = x + (-7 if i < start + 2 else 7), y
            start = end + 1
        glyph.recalcBounds(glyf)
        font["hmtx"][name] = 600, glyph.xMin


def build_mono(path, base=None):
    nerd = base is not None
    font = TTFont(path, recalcTimestamp=False)
    style = path.stem.split("-")[1]
    if not nerd:
        copyfile(path, web / f"BaseMono-{style}.woff2")
    sans = TTFont(release / "static" / f"RensetSans-{style}.ttf")
    coverage = set(font.getBestCmap())
    mono_letters(font, sans)
    family = "Renset Mono Nerd" if nerd else "Renset Mono"
    ps = static_name(font, family, font["OS/2"].usWeightClass, "Italic" in style)
    require(ps.endswith("-" + style), f"{path}: incorrect style")
    identify(font, family, "OpenMono 1.002 and Renset Sans")
    os = font["OS/2"]
    weight = dict(value=os.usWeightClass, name=style.removesuffix("Italic") or "Regular")
    if os.usWeightClass == 400:
        weight.update(flags=2, linkedValue=700)
    slant = dict(value=1, name="Italic") if "Italic" in style else dict(value=0, name="Roman", flags=2, linkedValue=1)
    buildStatTable(font, [
        dict(tag="wght", name="Weight", values=[weight]),
        dict(tag="ital", name="Italic", values=[slant]),
    ], macNames=False)
    os.usWinAscent, os.usWinDescent = 1038, 645
    font["hhea"].descent = os.sTypoDescender
    font["hhea"].lineGap = os.sTypoLineGap
    os.recalcAvgCharWidth(font)
    font["prep"] = newTable("prep")
    font["prep"].program = Program()
    font["prep"].program.fromAssembly(["PUSHW[] 511", "SCANCTRL[]", "PUSHB[] 4", "SCANTYPE[]"])
    font["maxp"].maxStackElements = max(1, font["maxp"].maxStackElements)
    font.flavor = None
    out = release / "static" / (ps + ".ttf")
    font.save(out)
    font.flavor = "woff2"
    font.save(web / (ps + ".woff2"))
    copyfile(web / (ps + ".woff2"), release / "web" / (ps + ".woff2"))
    outputs.extend([out, release / "web" / (ps + ".woff2")])
    checked = verify_pair(out, outputs[-1])
    cmap = checked.getBestCmap()
    require(coverage == cmap.keys() and checked["post"].isFixedPitch, f"{ps}: lost coverage or fixed pitch")
    require(all(checked["hmtx"][cmap[c]][0] == 600 for c in range(32, 127)), f"{ps}: ASCII widths")
    if nerd:
        require(base - coverage == {0x27f5, 0x27f6, 0x27f7}, f"{ps}: unexpected missing symbols")
        require(len(coverage - base) == 10905, f"{ps}: icon coverage")
        require(all(checked["hmtx"][cmap[c]][0] == 600 for c in coverage - base), f"{ps}: icon widths")
    text = "git != 0 -> { Il1 }" + ("\ue0b0\uf09b" if nerd else "")
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(out.read_bytes())), buf)
    require(all(g.codepoint for g in buf.glyph_infos), f"{ps}: missing glyph")
    require(sum(p.x_advance for p in buf.glyph_positions) == len(text) * 600, f"{ps}: shaping width")
    print(ps, "verified")
    return coverage


for source in sorted(Path("sources").glob("*.ttf")):
    build(source)

plain = Path("sources/OpenMono-1.002")
nerd = Path("sources/OpenMonoNerd-1.002")
for directory in (release, web):
    copyfile(plain / "OFL.txt", directory / "openmono-OFL.txt")
    copytree(nerd / "licenses", directory / "licenses", dirs_exist_ok=True)
    copyfile(nerd / "NERD-FONTS.md", directory / "NERD-FONTS.md")
for source in sorted((plain / "woff2").glob("*.woff2")):
    base = build_mono(source)
    build_mono(nerd / "woff2" / source.name.replace("OpenMono", "OpenMonoNerd"), base)

for archive, entries in packages(outputs):
    with ZipFile(archive.with_suffix(".tmp"), "w") as bundle:
        for file in entries:
            info = ZipInfo(archive.stem + "/" + file.relative_to(release).as_posix())
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, file.read_bytes(), compress_type=ZIP_DEFLATED)
    archive.with_suffix(".tmp").replace(archive)
    verify_archive(archive, entries)

(release / ".tag").write_text(tag)
