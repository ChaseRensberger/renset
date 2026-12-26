from copy import deepcopy
from itertools import product
from unicodedata import normalize

from fontTools.otlLib.builder import buildAnchor, buildMarkRecord
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.varLib.models import VariationModel


def polygon(pen, *points):
    pen.moveTo(points[0])
    for point in points[1:]:
        pen.lineTo(point)
    pen.closePath()


def copy_outline(gs, name, pen, transform=(1, 0, 0, 1, 0, 0)):
    drawing = DecomposingRecordingPen(gs)
    gs[name].draw(drawing)
    drawing.replay(TransformPen(pen, transform))


def fit(gs, name, pen, x, y, width, height):
    bounds = BoundsPen(gs)
    gs[name].draw(bounds)
    l, b, r, t = bounds.bounds
    sx, sy = width / (r-l), height / (t-b)
    copy_outline(gs, name, pen, (sx, 0, 0, sy, x - sx*l, y - sy*b))


def symbol(ch, gs, pen, width, heavy, italic):
    center = width / 2
    if ch == "≈":
        h = 131 + heavy*55
        for dy in (-1, 1):
            fit(gs, "asciitilde", pen, center-230, 300 + dy*(93+heavy*21)-h/2, 460, h)
    elif ch == "∞":
        s = 33 + 45*heavy
        p = TransformPen(pen, (1, 0, .1 if italic else 0, 1, center, 300))
        p.moveTo((0, 61))
        p.qCurveTo((97, 205), (191, 205))
        p.qCurveTo((365, 205), (365, 0))
        p.qCurveTo((365, -205), (191, -205))
        p.qCurveTo((94, -205), (0, -61))
        p.qCurveTo((-94, -205), (-191, -205))
        p.qCurveTo((-365, -205), (-365, 0))
        p.qCurveTo((-365, 205), (-191, 205))
        p.qCurveTo((-97, 205), (0, 61))
        p.closePath()
        for sign in (1, -1):
            q = TransformPen(p, (sign, 0, 0, sign, 0, 0))
            q.moveTo((s+10, 0))
            q.qCurveTo((136, -205+1.8*s), (191, -205+1.8*s))
            q.qCurveTo((365-2*s, -205+1.8*s), (365-2*s, 0))
            q.qCurveTo((365-2*s, 205-1.8*s), (191, 205-1.8*s))
            q.qCurveTo((136, 205-1.8*s), (s+10, 0))
            q.closePath()
    elif ch == "₿":
        copy_outline(gs, "B", pen)
        dollar = TTGlyphPen(None)
        copy_outline(gs, "dollar", dollar)
        left, right = dollar.points[-3:-1]
        stroke = right[0] - left[0]
        p = TransformPen(pen, (1, 0, .17*italic, 1, center-24*heavy, 350))
        for x in (-32-stroke, 32):
            for bottom, top in ((-436, -302), (302, 436)):
                polygon(p, (x, bottom), (x, top), (x+stroke, top), (x+stroke, bottom))
    elif ch == "₫":
        copy_outline(gs, "dcroat", pen)
        ys = [y for x, y in pen.points[:4]]
        bottom = -70 - (max(ys) - min(ys))
        p = TransformPen(pen, (1, 0, .17*italic, 1, 0, 0))
        polygon(p, (42, bottom), (42, -70), (width-42, -70), (width-42, bottom))


def vietnamese(ch, gs, pen, width, heavy, italic, base, cmap):
    letter, *marks = normalize("NFD", ch)
    if not marks:
        marks = [ch]
        pen = TransformPen(pen, (1, 0, 0, 1, {"\u0323": 70, "\u0309": -58, "\u031b": -51}[ch]*italic, 0))
    else:
        if letter == "i" and "\u0323" not in marks:
            base = "dotlessi"
        above = [m for m in marks if m not in "\u0323\u031b"]
        if len(above) == 1:
            original = normalize("NFC", letter + above[0])
            if len(original) == 1 and ord(original) in cmap:
                base = cmap[ord(original)] + (".ss01" if base.endswith(".ss01") else "")
                marks.remove(above[0])
        copy_outline(gs, base, pen)
    cap = letter.isupper()
    center = width/2 + (92 if cap else 58) * italic
    if letter in "Ee":
        center += 12
    if "\u0323" in marks:
        size = 74 + 62*heavy
        x = width/2 - 70*italic
        if letter == "y":
            x += 111 + 72*heavy
        fit(gs, "period", pen, x-size/2, -65-size, size*(1+.16*italic), size)
        marks.remove("\u0323")
    if "\u031b" in marks:
        x = width - (108 if cap else 82) + italic*(76 if cap else 51)
        y = (700 if cap else 500) - (97 if letter in "Oo" else 36)
        p = TransformPen(pen, (1, 0, .16*italic, 1, x, y))
        inner = -79
        if letter in "Uu":
            left, right = sorted(px for px, py in pen.points if py == y + 36)[-2:]
            inner = (left+right)/2 - x - 6*italic
        elif letter == "o" and not italic:
            inner += 28*(1-heavy)
        p.moveTo((inner+6, -48))
        p.lineTo((inner, 12))
        p.qCurveTo((-13, 20), (16-22*heavy, 54), (-1-22*heavy, 154+19*heavy))
        p.lineTo((59+21*heavy, 154+19*heavy))
        p.qCurveTo((71+21*heavy, 67), (64, -27), (inner+6, -48))
        p.closePath()
        marks.remove("\u031b")
    stacked = len(marks) == 2
    y = 742 if cap else 558
    for mark in marks:
        if mark in "\u0302\u0306":
            height = 99
            w = 323 + 70*heavy
            fit(gs, "uni0302" if mark == "\u0302" else "uni0306", pen, center-w/2, y, w, height)
            y += height + 24
            center += 22*italic
        elif mark == "\u0303" and not stacked:
            if ch == "ữ":
                center -= 42*heavy
            bounds = BoundsPen(gs)
            gs["tildecomb"].draw(bounds)
            l, _, r, _ = bounds.bounds
            scale = min(1, (width-14)/(r-l))
            lift = 170 + 30*heavy if cap else 0
            copy_outline(gs, "tildecomb", pen, (scale, 0, 0, 1, center-scale*(l+r)/2, lift))
        elif mark == "\u0303":
            w = 321 + 70*heavy
            fit(gs, "tildecomb", pen, center-w/2, y, w, 99)
        elif mark in "\u0300\u0301":
            w = 163 + 45*heavy
            x = center-w/2 + (31 if mark == "\u0301" else -31)
            fit(gs, "acutecomb" if mark == "\u0301" else "gravecomb", pen, x, y, w, 103)
        elif mark == "\u0309":
            p = TransformPen(pen, (.88, 0, .16*italic, .64 if stacked else 1, center, y))
            p.moveTo((-31, 0))
            p.qCurveTo((-31, 61), (37, 65), (37, 94))
            p.qCurveTo((37, 122-19*heavy), (-25, 122-19*heavy), (-63, 96-19*heavy))
            p.lineTo((-83-12*heavy, 131))
            p.qCurveTo((-48, 158), (84+18*heavy, 174), (91+18*heavy, 97))
            p.qCurveTo((96+18*heavy, 45), (27+11*heavy, 39), (27+11*heavy, 0))
            p.closePath()
        else:
            raise ValueError(f"Unsupported mark in {ch}")


def historic(ch, gs, pen, width, heavy, italic):
    heavy = max(-.42, heavy)
    if ch == "Ϝ":
        copy_outline(gs, "F", pen)
        return
    if ch == "Ϗ":
        copy_outline(gs, "K", pen)
        p = TransformPen(pen, (width/700, 0, .18*italic, 1, 0, 0))
        p.moveTo((665, 12))
        p.qCurveTo((585, -249), (277, -249))
        p.qCurveTo((60, -249), (60, -121))
        p.qCurveTo((60, -76), (125+48*heavy, -79))
        p.qCurveTo((148+48*heavy, -193+54*heavy), (310, -193+54*heavy))
        p.qCurveTo((508, -193+54*heavy), (608-33*heavy, 12))
        p.closePath()
        return
    s = 93 + 77*heavy
    if ch == "Ϙ":
        copy_outline(gs, "O", pen, (1, 0, 0, .8, 0, 134))
    if ch in "ϘϚ":
        x = width*(.5 if ch == "Ϙ" else .58) - 55*italic
        p = TransformPen(pen, (1, 0, .18*italic, 1, x, 0))
        polygon(p, (-s/2, 0), (-s/2, 151), (s/2, 151), (s/2, 0))
        polygon(p, (-147, 0), (-147, 38), (-10, 54), (10, 54), (147, 38), (147, 0))
        if ch == "Ϛ":
            p.moveTo((s/2, 121))
            p.qCurveTo((-301, 99), (-301, 397))
            p.qCurveTo((-301, 685), (-8, 685))
            p.qCurveTo((179, 685), (179, 554))
            p.qCurveTo((179, 506), (99-22*heavy, 506))
            p.qCurveTo((90-22*heavy, 625-39*heavy), (-10, 625-39*heavy))
            p.qCurveTo((-301+s, 625-39*heavy), (-301+s, 403))
            p.qCurveTo((-301+s, 179+42*heavy), (s/2, 179+42*heavy))
            p.closePath()
    if ch == "Ϡ":
        p = TransformPen(pen, (width/700, 0, .16*italic, 1, -40*italic, 0))
        p.moveTo((245, -12))
        p.lineTo((245, 45+32*heavy))
        p.qCurveTo((537-68*heavy, 45+32*heavy), (537-68*heavy, 326))
        p.qCurveTo((537-68*heavy, 625-30*heavy), (265, 625-30*heavy))
        p.qCurveTo((149+42*heavy, 625-30*heavy), (139+42*heavy, 481))
        p.qCurveTo((54, 481), (54, 546))
        p.qCurveTo((54, 685), (267, 685))
        p.qCurveTo((635, 685), (635, 327))
        p.qCurveTo((635, -12), (245, -12))
        p.closePath()
        for x, y, end in ((144, 366, 506-54*heavy), (222, 213, 565-55*heavy)):
            h = 53 + 24*heavy
            polygon(p, (x, y), (x-20, y+h), (end, y+136+h), (end, y+136))


def inherit_pairs(font, derivatives):
    for lookup in font["GPOS"].table.LookupList.Lookup:
        if lookup.LookupType != 2:
            continue
        for table in lookup.SubTable:
            if table.Format != 1:
                continue
            for first, pairs in list(zip(table.Coverage.glyphs, table.PairSet)):
                for record in pairs.PairValueRecord.copy():
                    for second in derivatives.get(record.SecondGlyph, ()):
                        extra = deepcopy(record)
                        extra.SecondGlyph = second
                        pairs.PairValueRecord.append(extra)
                pairs.PairValueRecord.sort(key=lambda r: font.getGlyphID(r.SecondGlyph))
                pairs.PairValueCount = len(pairs.PairValueRecord)
                for name in derivatives.get(first, ()):
                    table.Coverage.glyphs.append(name)
                    table.PairSet.append(deepcopy(pairs))
            table.PairSetCount = len(table.PairSet)
            coverage = sorted(zip(table.Coverage.glyphs, table.PairSet), key=lambda item: font.getGlyphID(item[0]))
            table.Coverage.glyphs = [name for name, _ in coverage]
            table.PairSet = [pairs for _, pairs in coverage]


def extend(font, serif, italic):
    cmap = font.getBestCmap().copy()
    axes = ["wght", "opsz"] if serif else ["wght"]
    grid = list(product((-1, 0, 1), repeat=2)) if serif else [(0,), (1,)]
    sets = {}
    widths = font["HVAR"].table.AdvWidthMap.mapping
    derivatives = {}
    if serif:
        additions = dict(zip("ϏϘϚϜϠ", "KOCFO"))
    else:
        additions = dict(zip("≈∞₿₫", "=OBđ"))
        for ch in "ĨĩŨũƠơƯư\u0309\u031b\u0323" + "".join(map(chr, range(0x1ea0, 0x1efa))):
            if ord(ch) not in cmap:
                additions[ch] = normalize("NFD", ch)[0] if ch.isalpha() else "\u0307"
        gsub = font["GSUB"].table
        alternates = {r.FeatureTag: gsub.LookupList.Lookup[r.Feature.LookupListIndex[0]].SubTable[0].mapping
                      for r in gsub.FeatureList.FeatureRecord if r.FeatureTag in ("ss01", "ss02")}

    def install(ch, name, base):
        points = grid if serif else sorted({(0,)} | {(v.axes["wght"][1],) for v in font["gvar"].variations[base]})
        locations = [dict(zip(axes, loc)) for loc in points]
        model = VariationModel(locations, axisOrder=axes)
        drawings = []
        coords = []
        for loc, location in zip(points, locations):
            if loc not in sets:
                sets[loc] = font.getGlyphSet(location=location, normalized=True)
            gs = sets[loc]
            heavy = loc[0]
            pen = TTGlyphPen(None)
            width = gs[base].width
            if serif:
                historic(ch, gs, pen, width, heavy, italic)
            elif ch in "≈∞₿₫":
                symbol(ch, gs, pen, width, heavy, italic)
            else:
                vietnamese(ch, gs, pen, width, heavy, italic, base, cmap)
            drawing = pen.glyph()
            drawings.append(drawing)
            coordinates = drawing.coordinates.copy()
            coordinates.extend([(0, 0), (round(width), 0), (0, 0), (0, 0)])
            coords.append(coordinates)
        default = drawings[model.reverseMapping[0]]
        if any(g.endPtsOfContours != default.endPtsOfContours or g.flags != default.flags for g in drawings):
            raise ValueError(f"Incompatible outlines for {ch}")
        font["glyf"][name] = default
        default.recalcBounds(font["glyf"])
        font["hmtx"][name] = font["hmtx"][base][0], default.xMin
        widths[name] = widths[base]
        if not serif and ch.isalpha():
            if normalize("NFD", ch)[1:] == "\u0323":
                derivatives.setdefault(base, []).append(name)
            for lookup in font["GPOS"].table.LookupList.Lookup:
                if lookup.LookupType != 2:
                    continue
                for table in lookup.SubTable:
                    if table.Format != 2:
                        continue
                    if base in table.Coverage.glyphs:
                        table.Coverage.glyphs.append(name)
                    for classes in (table.ClassDef1.classDefs, table.ClassDef2.classDefs):
                        if base in classes:
                            classes[name] = classes[base]
        deltas = model.getDeltas(coords)
        font["gvar"].variations[name] = [TupleVariation(region, list(delta))
                                          for region, delta in zip(model.supports[1:], deltas[1:])]

    for ch, letter in additions.items():
        name = f"uni{ord(ch):04X}"
        install(ch, name, cmap[ord(letter)])
        if letter == "\u0307":
            font["GDEF"].table.GlyphClassDef.classDefs[name] = 3
            if ch in "\u0323\u0309":
                target, anchor = ("uni0326", 0) if ch == "\u0323" else ("uni0307", 478)
                for lookup in font["GPOS"].table.LookupList.Lookup:
                    for table in lookup.SubTable:
                        if hasattr(table, "MarkCoverage") and target in table.MarkCoverage.glyphs:
                            table.MarkCoverage.glyphs.append(name)
                            table.MarkArray.MarkRecord.append(buildMarkRecord(0, buildAnchor(0, anchor)))
                            table.MarkArray.MarkCount = len(table.MarkArray.MarkRecord)
        if not serif and letter in ("a", "I"):
            mapping = alternates["ss01" if letter == "a" else "ss02"]
            alternate = name + (".ss01" if letter == "a" else ".plain")
            install(ch, alternate, mapping[cmap[ord(letter)]])
            mapping[name] = alternate
        for table in font["cmap"].tables:
            if table.isUnicode():
                table.cmap[ord(ch)] = name
    font.setGlyphOrder(font["glyf"].glyphOrder)
    if derivatives:
        inherit_pairs(font, derivatives)
    font["OS/2"].recalcUnicodeRanges(font)
