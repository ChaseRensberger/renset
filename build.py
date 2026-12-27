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
from fontTools.ttLib.tables.otTables import FeatureParamsStylisticSet
from fontTools.otlLib.builder import buildLookup, buildPairPosGlyphs, buildStatTable, buildValue
from fontTools.varLib.builder import buildVarData, buildVarDevTable
from fontTools.ttLib.ttVisitor import TTVisitor
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.transformPen import TransformPen
from fontTools.varLib.instancer import instantiateVariableFont
import uharfbuzz as hb
from glyphs import extend
from verify import archive_bytes, packages, require, verify_archive, verify_font, verify_pair, version, revision, tag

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


def identify(font, family):
    font["head"].fontRevision = revision
    font["OS/2"].achVendID = vendor
    names = font["name"]
    names.removeNames(nameID=11)
    for key, value in {3: f"{version};{vendor};{names.getDebugName(6)}", 5: f"Version {version}",
                       8: "Rensberger", 10: f"{family} by Rensberger."}.items():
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
        variation.coordinates[:-4] = [(round(x - a), round(y - b)) for (x, y), (a, b) in zip(master, glyph.coordinates)]


def level_t(font, serif, italic):
    def draw(points, offset):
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

    targets = {"t": 0, "tcaron": 13 if serif else 0}
    if serif:
        for lookup in font["GSUB"].table.LookupList.Lookup:
            for table in lookup.SubTable:
                for lig in getattr(table, "ligatures", {}).get("f", []):
                    if lig.Component in (["t"], ["f", "t"]):
                        targets[lig.LigGlyph] = 67 if italic else 107 if len(lig.Component) == 2 else 0
        require(len(targets) == 4, "Expected ft and fft ligatures")
    for name, offset in targets.items():
        if not font["glyf"][name].isComposite():
            reshape(font, name, lambda points: draw(points, offset))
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


def sans_dots(font, italic):
    def draw(points):
        for start, count in contours:
            dot = points[start:start + count]
            xs, ys = zip(*dot)
            cx = (min(xs) + max(xs)) / 2
            size = round((max(ys) - min(ys)) * .91)
            bottom = max(ys) - size if name in ("uni0307", "j") else round((max(ys) + min(ys) - size) / 2)
            width = round(size / 1.058)
            left = round(cx - width / 2)
            r = round(size * .085)
            corners = [(r, 0), (0, 0), (0, r), (0, size-r), (0, size), (r, size),
                       (width-r, size), (width, size), (width, size-r), (width, r),
                       (width, 0), (width-r, 0)]
            if count == 14:
                corners.insert(9, (width, size // 2))
                corners.insert(3, (0, size // 2))
            for i, (x, y) in enumerate(corners, start):
                shear = round((y - size / 2) * .17) if italic else 0
                points[i] = left + x + shear, bottom + y

    for name in ("uni0307", "uni0308", "idieresis", "Idieresis", "Idieresis.ss02", "j",
                 "period", "colon", "semicolon", "exclam", "exclamdown", "question", "questiondown", "divide"):
        glyph = font["glyf"][name]
        if glyph.isComposite():
            continue
        contours = [(a+1, b-a) for a, b in zip([-1] + glyph.endPtsOfContours, glyph.endPtsOfContours)
                    if b-a in (12, 14) and (name != "j" or a == -1)]
        require(contours, f"{name}: missing dot")
        reshape(font, name, draw)
        for start, count in contours:
            controls = (1, 4, 7, 10) if count == 12 else (1, 5, 8, 12)
            for i in range(count):
                glyph.flags[start+i] = int(i not in controls)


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

    reshape(font, "f", flat_f)
    sans_dots(font, italic)
    if italic:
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
        shoulders = [("n", 28), ("h", 32), ("m", 23), ("m", 58), ("eng", 31), ("hbar", 14)] if italic else [
            ("n", 42), ("h", 39), ("m", 42), ("m", 75), ("eng", 53), ("hbar", 43)]
        for letter, start in shoulders:
            for offset, shift in [(0, -5), (1, -9), (2, -4), (6, -4), (7, -9), (8, -5)]:
                move(letter, start + offset, shift, 0)
        for index, delta in enumerate([(-5, -4), (-12, -15), (-12, -15), (-5, -4)]):
            move("e", (36 if italic else 35) + index, *delta)
        if not italic:
            for index, lift in enumerate([4, 7, 8, 8, 8, 8, 8, 8, 7, 4], 12):
                move("e", index, 0, lift)
    else:
        sans_details(font, italic)
        defaults = font.getBestCmap().copy()
        gsub = font["GSUB"].table
        feature, = [r.Feature for r in gsub.FeatureList.FeatureRecord if r.FeatureTag == "ss02"]
        lookup, = feature.LookupListIndex
        table, = gsub.LookupList.Lookup[lookup].SubTable
        for char in "IÌÍÎÏĪĮİĲ":
            base = defaults[ord(char)]
            alternate = table.mapping.pop(base)
            table.mapping[alternate] = base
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
    for char in (",’”" if serif else ",’”;„"):
        letter = font.getBestCmap()[ord(char)]
        glyph = font["glyf"][letter]
        if glyph.isComposite():
            continue
        start = glyph.endPtsOfContours[0] + 1 if char == ";" else 0
        heights = [y for x, y in glyph.coordinates[start:]]
        bottom, top = min(heights), max(heights)
        for i, (x, y) in enumerate(glyph.coordinates[start:], start):
            factor = max(0, (top - y) / (top - bottom) * 2 - 1)
            if factor:
                move(letter, i, -round(14 * factor), -round(9 * factor))
    broaden(font, 1.055 if serif else 1.058)


def adjust_pairs(font, serif, italic):
    store = font["GDEF"].table.VarStore
    regions = store.VarRegionList.Region
    axes = [a.axisTag for a in font["fvar"].axes]
    black = next(i for i, r in enumerate(regions)
                 if [(a.StartCoord, a.PeakCoord, a.EndCoord) for a in r.VarRegionAxis]
                 == [(0, 1, 1)] + [(0, 0, 0)] * (len(axes)-1))
    indices = [black]
    if serif:
        indices.append(next(i for i, r in enumerate(regions)
                            if [a.PeakCoord for a in r.VarRegionAxis] == [0, -1]))
    deltas = []
    pairs = {}
    cmap = font.getBestCmap()
    relatives = {}
    for code, name in cmap.items():
        relatives.setdefault(normalize("NFD", chr(code))[0], set()).add(name)

    def variants(chars):
        return sorted(set().union(*(relatives.get(ch, {cmap[ord(ch)]}) for ch in chars)))

    def add(first, second, base, heavy=0, small=0, *, alternate=False):
        fields = {"XAdvance": base}
        if heavy or small:
            fields["XAdvDevice"] = buildVarDevTable(len(store.VarData) << 16 | len(deltas))
            deltas.append([heavy, small][:len(indices)])
        seconds = variants(second)
        if alternate:
            seconds = [name + ".ss01" for name in seconds]
        for a in variants(first):
            for b in seconds:
                pairs[a, b] = (buildValue(fields), None)

    if not serif:
        add("q", "j", 0, 50)
        add("Pr", "’”", 0, 24)
        add("y", "y", 0, 16)
        add("ơớờởỡợ", "vwy’”", 30, 44)
        add("ơớờởỡợ", "‘“", 4, 36 if italic else 10)
        if italic:
            add("ơớờởỡợưứừửữự", "?", 0, 22)
            add("ơớờởỡợ", "ĩ", 0, 26)
        add("ơớờởỡợ", "xz", 6, 38 if italic else 16)
        add("ƠỚỜỞỠỢ", "VW", 0, 24 if italic else 10)
        add("đ", "ĩ", 16)
        add("đd", "ì", 0, 22)
        add("VW", "ì", 0, 54)
        add("XK", "ì", 0, 40)
        add("FZ", "ì", 0, 32)
        add("í", "VWX", 34, 0 if italic else 30)
        if not italic:
            add("í", "Z", 0, 38)
            add("í", "ăặ", 0, 18)
            add("Y", "ăà", 0, 68)
            add("Y", "ăà", 0, 30, alternate=True)
            add("Y", "òã", 0, 18)
            add("T", "â", 0, 32)
            add("T", "ăã", 0, 16)
        add("ưứừửữự", "vwyĩ’”", 20, 12)
        add("ƠỚỜỞỠỢƯỨỪỬỮỰ", "TY", 0, 30)
        add("ơớờởỡợưứừửữự", "Tft", 0, 22)
        add("ỵ", "j", 20)
        add("í", "TIY", 42, 32)
        add("í", "bhikluU", 10, 26)
        add("í", "ì", 50, 74)
        add("Tf", "ì", 20, 34)
        add("Y’”", "ì", 0, 68)
        add("‘“", "ì", 0, 54)
        add("ƠỚỜỞỠỢƯỨỪỬỮỰIĩl", "ì", 16, 28)
    elif italic:
        add("q", "f", 108, -18)
        add("Q", "f", 169, -54)
        add("Q", "jg,„", 36, -14)
        add("WY", "h", 32, -10, -12)
        add("g", "f", 20, 28, -8)
        add("t", "A", 36, 0, -18)
        add("t", "xMNX", 0, 32)
        add("?", "ijvwy", 0, 18)
        add("f", "BDEFHIKLMPRTZ", 55, 0, -34)
        add("f", "JNUX", 76, 0, -24)
        add("f", "VWY", 110, 0, -85)
        add("JNX", "VWY", 16, 10, -14)
        add("K", "A", 84, -10, -58)
        add("K", "VWY", 62, 0, -48)
        add("KR", "BDEFHIKLPR", 0, 35)
        add("KRk", "MN", 22, 18)
        add("Kk", "X", 32, 0, -18)
        add("Q", "J", 12, 68)
        add("Q", "p", 34, -18)
        add("Q", "y", 104, -60)
        add("R", "AX", 56, 0, -24)
        add("U", "VWY", 26, 0, -16)
        add("VWY", "U", 30, -6, -16)
        add("VWY", "VWY", 76, -19, -43)
        add("VW", "NX", 14, 18, -12)
        add("V", "bl", 16)
        add("WY", "bkl", 34, -16)
        add("k", "A", 58, -8, -20)
        add("k", "Zz", 16)
        add("q", "jy", 22)
        add("t", "JK", 0, 40)
        add("t", "f", 12)
        add("Ϗ", "ΑΛ", 36)
        add("Ϗ", "ΜΝΧΔϏΚ", 20)
    else:
        add("f", "bhk", 83, 40, -16)
        add("q", "j", 67, -44, -22)
        add("Q", "j", 14, 48)
        add("t", "J", 0, 46)
        add("T", "uvwxy", 0, 80)
        add("T", "z", 0, 42)
        add("CE", "vw", 0, 32)
        add("C", "y", 0, 26)
        add("F", "vwxy", 0, 56)
        add("a", "X", 0, 16)
        add("f", "BDEFHIKLPRX", 12)
        add("kz", "T", 0, 42)
        add("q", "J", 0, 42)
        add("t", "T", 0, 16)
        add("vwy", "T", 0, 76)
        add("vwy", "Z", 0, 34)
        add("vwy", "vwy", 8, 20)
    store.VarData.append(buildVarData(indices, deltas))
    store.VarDataCount = len(store.VarData)
    gpos = font["GPOS"].table
    kern, = [r.Feature for r in gpos.FeatureList.FeatureRecord if r.FeatureTag == "kern"]
    kern.LookupListIndex.append(len(gpos.LookupList.Lookup))
    kern.LookupCount = len(kern.LookupListIndex)
    gpos.LookupList.Lookup.append(buildLookup(buildPairPosGlyphs(pairs, font.getReverseGlyphMap())))
    gpos.LookupList.LookupCount = len(gpos.LookupList.Lookup)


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
        for record in font["GSUB"].table.FeatureList.FeatureRecord:
            if record.FeatureTag == "ss03" and record.Feature.FeatureParams is None:
                params = FeatureParamsStylisticSet()
                params.Version = 0
                params.UINameID = font["name"].addName("Alternate ampersand", platforms=((3, 1, 0x409),))
                record.Feature.FeatureParams = params
    extend(font, serif, italic)
    sync_metrics(font)
    adjust_pairs(font, serif, italic)
    font["name"].names = [n for n in font["name"].names if n.platformID != 1]
    for record in font["name"].names:
        if record.nameID in (1, 3, 4, 6, 16, 25) or record.nameID > 255:
            record.string = record.toUnicode().replace("Source Serif 4", family).replace("SourceSerif4", "RensetSerif").replace("Figtree", "RensetSans" if record.nameID in (6, 25) or record.nameID > 255 else family)
    identify(font, family)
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
    coverage = set(font.getBestCmap())
    require(TTFont(path).getBestCmap().keys() <= coverage, f"{stem}: lost source characters")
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


def mono_italic_g(weight):
    t = (weight - 400) / 300
    pen = TTGlyphPen(None)
    def point(x, y, dx=0, dy=0):
        return round(x + t * dx), round(y + t * dy)

    pen.moveTo((335, 528))
    pen.qCurveTo((367, 528), (394, 516))
    pen.lineTo((549, 516))
    pen.lineTo(point(540, 446, -4, -28))
    pen.lineTo(point(464, 446, 8, -28))
    pen.qCurveTo(point(501, 405, 2, -14), (493, 343))
    pen.qCurveTo((482, 255), (401, 160), (291, 160))
    pen.qCurveTo((249, 160), (220, 172))
    pen.qCurveTo(point(187, 158, 22), point(184, 130, 22))
    pen.qCurveTo(point(180, 94, 22), point(228, 94, 16))
    pen.lineTo((348, 94))
    pen.qCurveTo((500, 94), (480, -60))
    pen.qCurveTo((459, -219), (296, -219))
    pen.lineTo((178, -219))
    pen.qCurveTo((51, -219), (68, -94))
    pen.qCurveTo((77, -25), point(135, 14, -9))
    pen.qCurveTo(point(103, 46, -10), point(112, 111, -10))
    pen.qCurveTo(point(119, 168, -10), point(170, 198, -8))
    pen.qCurveTo((126, 248), (138, 343))
    pen.qCurveTo((149, 432), (238, 528), (335, 528))
    pen.closePath()

    pen.moveTo(point(330, 461, -3, -27))
    pen.qCurveTo(point(269, 461, 13, -27), point(230, 408, 36, -12), point(222, 343, 37))
    pen.qCurveTo(point(214, 279, 38, 12), point(240, 227, 20, 27), point(301, 227, 3, 27))
    pen.qCurveTo(point(362, 227, -14, 27), point(401, 279, -36, 12), point(409, 343, -37))
    pen.qCurveTo(point(417, 408, -38, -12), point(391, 461, -20, -27), point(330, 461, -3, -27))
    pen.closePath()

    pen.moveTo(point(221, 26, 15, -25))
    pen.qCurveTo(point(157, 26, 33, -25), point(146, -64, 36))
    pen.qCurveTo(point(135, -152, 38, 25), point(200, -152, 20, 25))
    pen.lineTo(point(310, -152, -9, 25))
    pen.qCurveTo(point(391, -152, -35, 25), point(402, -64, -36))
    pen.qCurveTo(point(413, 26, -38, -25), point(332, 26, -15, -25))
    pen.closePath()
    return pen.glyph()


def mono_letters(font, sans):
    glyf = font["glyf"]
    loop = sans["glyf"]["g"]
    scale = 498 / (loop.xMax - loop.xMin)
    transform = (scale, 0, 0, 528 / loop.yMax, 51 - scale * loop.xMin, 0)
    if font["head"].macStyle & 2:
        loop = mono_italic_g(font["OS/2"].usWeightClass)
        transform = (1, 0, 0, 1, 0, 0)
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


def mono_symbols(font, terminal, regular):
    cmap = terminal.getBestCmap()
    reference = regular.getBestCmap()
    arrows = dict(zip(map(ord, "⟵⟶⟷"), map(ord, "←→↔")))
    for code, name in font.getBestCmap().items():
        if font["hmtx"][name][0] != 1200:
            continue
        if chr(code) in "․‥…⋮⋯⋰⋱":
            donor, source = regular, reference[code]
        else:
            donor, source = terminal, cmap[arrows.get(code, code)]
        glyph = deepcopy(donor["glyf"][source])
        require(not glyph.isComposite() and donor["hmtx"][source][0] == 600,
                f"{name}: invalid single-cell source")
        if code in arrows:
            points = glyph.coordinates
            slant = 0.21 if font["head"].macStyle & 2 else 0
            for i, (x, y) in enumerate(points):
                if abs(y - 340) > 100:
                    left = x - (y - 340) * slant < 300
                    dy = 48 if y < 340 else -48
                    points[i] = x + (-48 if left else 48) + round(dy * slant), y + dy
        if glyph.numberOfContours and (glyph.xMin < 0 or glyph.xMax > 600):
            width = glyph.xMax - glyph.xMin
            scale = min(1, 590 / width)
            for i, (x, y) in enumerate(glyph.coordinates):
                if code in (0x25EF, 0x2A00):
                    y = round(340 + (y - 340) * scale)
                glyph.coordinates[i] = round(300 + (x - glyph.xMin - width / 2) * scale), y
        glyph.recalcBounds(font["glyf"])
        font["glyf"][name] = glyph
        font["hmtx"][name] = 600, glyph.xMin
        if code in arrows:
            require(name not in terminal["glyf"], f"{name}: unexpected existing long arrow")
            for table in terminal["cmap"].tables:
                if table.isUnicode():
                    table.cmap[code] = name
        target = cmap[code]
        terminal["glyf"][target] = deepcopy(glyph)
        terminal["hmtx"][target] = 600, glyph.xMin


def build_mono(path, font, base=None):
    nerd = base is not None
    style = path.stem.split("-")[1]
    sans = TTFont(release / "static" / f"RensetSans-{style}.ttf")
    coverage = set(font.getBestCmap())
    mono_letters(font, sans)
    family = "Renset Mono Nerd" if nerd else "Renset Mono"
    ps = static_name(font, family, font["OS/2"].usWeightClass, "Italic" in style)
    require(ps.endswith("-" + style), f"{path}: incorrect style")
    identify(font, family)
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
        require(base <= coverage, f"{ps}: missing Mono characters")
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
    partner = nerd / "woff2" / source.name.replace("OpenMono", "OpenMonoNerd")
    mono = TTFont(source, recalcTimestamp=False)
    terminal = TTFont(partner, recalcTimestamp=False)
    reference = "Italic" if "Italic" in source.stem else "Regular"
    with TTFont(nerd / "woff2" / f"OpenMonoNerd-{reference}.woff2") as regular:
        mono_symbols(mono, terminal, regular)
    base = build_mono(source, mono)
    build_mono(partner, terminal, base)

for archive, entries in packages(outputs):
    with ZipFile(archive.with_suffix(".tmp"), "w") as bundle:
        for name, file in sorted(entries.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, archive_bytes(file), compress_type=ZIP_DEFLATED)
    archive.with_suffix(".tmp").replace(archive)
    verify_archive(archive, entries)

(release / ".tag").write_text(tag)
