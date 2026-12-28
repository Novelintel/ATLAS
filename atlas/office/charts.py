from . import look as looks
from .package import escape

SPACE = 'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
KIND = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"


def text(size, colour="5B5B58", bold=False):
    return f'<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{size}" b="{int(bold)}"><a:solidFill><a:srgbClr val="{colour}"/></a:solidFill></a:defRPr></a:pPr><a:endParaRPr lang="en-US"/></a:p></c:txPr>'


def fill(colour):
    return f'<a:solidFill><a:srgbClr val="{colour}"/></a:solidFill>'


def words(where, values):
    rows = "".join(f'<c:pt idx="{at}"><c:v>{escape(value)}</c:v></c:pt>' for at, value in enumerate(values))
    if not where:
        return f'<c:strLit><c:ptCount val="{len(values)}"/>{rows}</c:strLit>'
    return f'<c:strRef><c:f>{escape(where)}</c:f><c:strCache><c:ptCount val="{len(values)}"/>{rows}</c:strCache></c:strRef>'


def numbers(where, values, shape="General"):
    rows = "".join(f'<c:pt idx="{at}"><c:v>{value}</c:v></c:pt>' for at, value in enumerate(values) if value is not None)
    if not where:
        return f'<c:numLit><c:formatCode>{escape(shape)}</c:formatCode><c:ptCount val="{len(values)}"/>{rows}</c:numLit>'
    return f'<c:numRef><c:f>{escape(where)}</c:f><c:numCache><c:formatCode>{escape(shape)}</c:formatCode><c:ptCount val="{len(values)}"/>{rows}</c:numCache></c:numRef>'


def xml(chart, colour, places, shape="General", outside="", size=900):
    tones, kind, rows = looks.series(colour), chart["type"], chart["series"][:8]
    parts = []
    for at, row in enumerate(rows if kind != "pie" else rows[:1]):
        tone = tones[at % len(tones)]
        name, names, values = places[at]
        look = {
            "bar": f"<c:spPr>{fill(tone)}</c:spPr><c:invertIfNegative val=\"0\"/>",
            "area": f'<c:spPr>{fill(looks.mix(tone, "FFFFFF", 0.45))}<a:ln w="25400">{fill(tone)}</a:ln></c:spPr>',
            "line": f'<c:spPr><a:ln w="28575" cap="rnd">{fill(tone)}<a:round/></a:ln></c:spPr><c:marker><c:symbol val="circle"/><c:size val="6"/><c:spPr>{fill(tone)}<a:ln w="9525">{fill("FFFFFF")}</a:ln></c:spPr></c:marker>',
            "scatter": f'<c:spPr><a:ln w="19050"><a:noFill/></a:ln></c:spPr><c:marker><c:symbol val="circle"/><c:size val="7"/><c:spPr>{fill(tone)}<a:ln w="9525">{fill("FFFFFF")}</a:ln></c:spPr></c:marker>',
            "pie": "".join(f'<c:dPt><c:idx val="{piece}"/><c:bubble3D val="0"/><c:spPr>{fill(tones[piece % len(tones)])}<a:ln w="19050">{fill("FFFFFF")}</a:ln></c:spPr></c:dPt>' for piece in range(max(12, len(chart["labels"])))) + f'<c:dLbls><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>{text(size, "FFFFFF", True)}<c:showLegendKey val="0"/><c:showVal val="0"/><c:showCatName val="0"/><c:showSerName val="0"/><c:showPercent val="1"/><c:showBubbleSize val="0"/><c:showLeaderLines val="0"/></c:dLbls>',
        }[kind]
        label = f'<c:dLbls><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>{text(size)}<c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="0"/><c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbls>' if kind == "bar" and len(rows) == 1 and len(chart["labels"]) <= 12 else ""
        cats = "xVal" if kind == "scatter" else "cat"
        parts.append(f'<c:ser><c:idx val="{at}"/><c:order val="{at}"/><c:tx>{words(name, [row["name"]]) if name else f"<c:v>{escape(row['name'])}</c:v>"}</c:tx>{look}{label}<c:{cats}>{words(names, chart["labels"])}</c:{cats}><c:{"yVal" if kind == "scatter" else "val"}>{numbers(values, row["values"], shape)}</c:{"yVal" if kind == "scatter" else "val"}>{"<c:smooth val=" + chr(34) + "0" + chr(34) + "/>" if kind in ("line", "scatter") else ""}</c:ser>')
    inner = "".join(parts)
    axes = '<c:axId val="111"/><c:axId val="222"/>'
    plot = {
        "bar": f'<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>{inner}<c:gapWidth val="{60 if len(rows) > 1 else 45}"/><c:overlap val="-4"/>{axes}</c:barChart>',
        "area": f'<c:areaChart><c:grouping val="standard"/><c:varyColors val="0"/>{inner}{axes}</c:areaChart>',
        "line": f'<c:lineChart><c:grouping val="standard"/><c:varyColors val="0"/>{inner}<c:marker val="1"/>{axes}</c:lineChart>',
        "scatter": f'<c:scatterChart><c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>{inner}{axes}</c:scatterChart>',
        "pie": f'<c:doughnutChart><c:varyColors val="1"/>{inner}<c:firstSliceAng val="0"/><c:holeSize val="56"/></c:doughnutChart>',
    }[kind]
    unit = chart.get("unit") or ""
    shape = shape if shape != "General" or not unit else f'#,##0" {unit}"'.replace('" %"', '"%"')
    low = '<c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/>'
    under = f'<c:{"valAx" if kind == "scatter" else "catAx"}><c:axId val="111"/>{low}<c:axPos val="b"/><c:numFmt formatCode="General" sourceLinked="0"/><c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="low"/><c:spPr><a:ln w="9525">{fill("B9B9B4")}</a:ln></c:spPr>{text(size)}<c:crossAx val="222"/><c:crosses val="autoZero"/></c:{"valAx" if kind == "scatter" else "catAx"}>'
    side = f'<c:valAx><c:axId val="222"/>{low}<c:axPos val="l"/><c:majorGridlines><c:spPr><a:ln w="9525">{fill("E3E3DF")}</a:ln></c:spPr></c:majorGridlines><c:numFmt formatCode="{escape(shape)}" sourceLinked="0"/><c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:spPr><a:ln><a:noFill/></a:ln></c:spPr>{text(size)}<c:crossAx val="111"/><c:crosses val="autoZero"/></c:valAx>'
    title = f'<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{size + 300}" b="1">{fill("262626")}</a:defRPr></a:pPr><a:r><a:rPr lang="en-US" sz="{size + 300}" b="1">{fill("262626")}</a:rPr><a:t>{escape(chart["title"])}</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>' if chart.get("title") else ""
    legend = f'<c:legend><c:legendPos val="{"r" if kind == "pie" else "b"}"/><c:overlay val="0"/>{text(size)}</c:legend>' if len(rows) > 1 or kind == "pie" else ""
    link = f'<c:externalData r:id="{outside}"><c:autoUpdate val="0"/></c:externalData>' if outside else ""
    return f'<c:chartSpace {SPACE}><c:roundedCorners val="0"/><c:chart>{title}<c:autoTitleDeleted val="{int(not title)}"/><c:plotArea><c:layout/>{plot}{"" if kind == "pie" else under + side}</c:plotArea>{legend}<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart><c:spPr>{fill("FFFFFF")}<a:ln><a:noFill/></a:ln></c:spPr>{link}</c:chartSpace>'
