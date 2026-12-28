import io
from pathlib import Path

from PIL import Image, ImageOps

from . import look as looks
from . import sheet
from .markup import plain, runs, titled
from .package import Package, escape

SPACE = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"
MARGIN = 22
EMU = 36000


def picture(path, widest=2000):
    path = Path(path)
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            size, clear = image.size, image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            if path.suffix.lower() in (".png", ".jpg", ".jpeg") and max(size) <= widest and image.format in ("PNG", "JPEG") and not image.getexif():
                return path.read_bytes(), "png" if image.format == "PNG" else "jpeg", size
            image = image.convert("RGBA" if clear else "RGB")
            image.thumbnail((widest, widest))
            output = io.BytesIO()
            image.save(output, "PNG" if clear else "JPEG", **({} if clear else {"quality": 88}))
            return output.getvalue(), "png" if clear else "jpeg", size
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise ValueError(f"The picture {path.name} could not be read") from error


def letters(text):
    parts = []
    for place, line in enumerate(text.split("\n")):
        if place:
            parts.append("<w:br/>")
        for at, piece in enumerate(line.split("\t")):
            if at:
                parts.append("<w:tab/>")
            if piece:
                parts.append(f'<w:t xml:space="preserve">{escape(piece)}</w:t>')
    return "".join(parts)


class Body:
    def __init__(self, host, width):
        self.host, self.width, self.count = host, width, 100

    def runs(self, parts, extra=""):
        out = []
        for text, marks, link in parts:
            look = "".join([
                f'<w:rStyle w:val="{self.host.style("Hyperlink")}"/>' if link else "", '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/>' if "code" in marks else "",
                "<w:b/>" if "bold" in marks else "", "<w:i/>" if "italic" in marks else "", "<w:strike/>" if "strike" in marks else "", extra, '<w:sz w:val="20"/>' if "code" in marks and not extra else "",
                '<w:u w:val="single"/>' if "under" in marks else "", '<w:shd w:val="clear" w:color="auto" w:fill="F1F1EF"/>' if "code" in marks else "", f'<w:vertAlign w:val="{"subscript" if "low" in marks else "superscript"}"/>' if marks & {"low", "high"} else "",
            ])
            run = f'<w:r>{f"<w:rPr>{look}</w:rPr>" if look else ""}{letters(text)}</w:r>'
            if link and link.split(":")[0] in ("http", "https", "mailto"):
                run = f'<w:hyperlink r:id="{self.host.link("hyperlink", link, True)}">{run}</w:hyperlink>'
            out.append(run)
        return "".join(out)

    def paragraph(self, inner, style="", more="", side=""):
        about = "".join([f'<w:pStyle w:val="{self.host.style(style)}"/>' if style else "", more, f'<w:jc w:val="{side}"/>' if side else ""])
        return f'<w:p>{f"<w:pPr>{about}</w:pPr>" if about else ""}{inner}</w:p>'

    def draw(self, blocks):
        return "".join(getattr(self, block["kind"])(block) for block in blocks)

    def heading(self, block):
        return self.paragraph(self.runs(block["runs"]), f"Heading{min(4, block['level'])}" if block["level"] else "Title")

    def text(self, block, style="", more=""):
        return self.paragraph(self.runs(block["runs"]), style, more, block.get("side", ""))

    def list(self, block):
        out, numbers = [], {}
        for place, item in enumerate(block["items"]):
            level = item["level"]
            for deeper in [key for key in numbers if key[0] > level]:
                del numbers[deeper]
            gap = '<w:spacing w:after="160"/>' if place == len(block["items"]) - 1 else ""
            if item["done"] is not None:
                out.append(self.paragraph(self.runs([("\u2612\t" if item["done"] else "\u2610\t", frozenset(), "")]) + self.runs(item["runs"]), "ListParagraph", f'{gap}<w:ind w:left="{(level + 1) * 400 + 40}" w:hanging="400"/>'))
                continue
            key = (level, item["ordered"])
            if key not in numbers:
                numbers[key] = self.host.number(item["ordered"], level, item["number"] or 1)
            out.append(self.paragraph(self.runs(item["runs"]), "ListParagraph", f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{numbers[key]}"/></w:numPr>{gap}'))
        return "".join(out)

    def quote(self, block):
        out = []
        for inner in block["blocks"]:
            out.append(self.text(inner, "Quote") if inner["kind"] == "text" else self.draw([inner]))
        return "".join(out)

    def code(self, block):
        rows = block["text"].split("\n")
        return "".join(self.paragraph(f'<w:r>{letters(row)}</w:r>' if row else "", "Code", '<w:spacing w:before="0" w:after="160"/>' if place == len(rows) - 1 else "") for place, row in enumerate(rows))

    def rule(self, _):
        return self.paragraph("", "", '<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="C9C9C4"/></w:pBdr><w:spacing w:before="60" w:after="200"/>')

    def break_(self, _):
        return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'

    def table(self, block):
        wide = len(block["head"])
        weight = [max(4, min(38, max([len(plain(runs(row[place]))) for row in [block["head"], *block["rows"]]] + [0]))) ** 0.8 for place in range(wide)]
        full = round(self.width * 56.7)
        sizes = [round(full * part / sum(weight)) for part in weight]

        def row(values, head):
            line = []
            for place, value in enumerate(values):
                fill = f'<w:shd w:val="clear" w:color="auto" w:fill="{self.host.colour}"/>' if head else ""
                parts = [(text, marks | {"bold"}, link) for text, marks, link in runs(value)] if head else runs(value)
                line.append(f'<w:tc><w:tcPr><w:tcW w:w="{sizes[place]}" w:type="dxa"/>{fill}<w:vAlign w:val="center"/></w:tcPr>{self.paragraph(self.runs(parts, chr(60) + "w:color w:val=" + chr(34) + "FFFFFF" + chr(34) + "/>" if head else ""), "", "<w:spacing w:before=%s0%s w:after=%s0%s/>" % ((chr(34),) * 4), block["sides"][place])}</w:tc>')
            return f'<w:tr><w:trPr><w:cantSplit/>{"<w:tblHeader/>" if head else ""}</w:trPr>{"".join(line)}</w:tr>'

        edge = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="D5D5D0"/>' for side in ("top", "bottom", "insideH"))
        head = f'<w:tbl><w:tblPr><w:tblW w:w="{sum(sizes)}" w:type="dxa"/><w:tblBorders>{edge}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="70" w:type="dxa"/><w:left w:w="110" w:type="dxa"/><w:bottom w:w="70" w:type="dxa"/><w:right w:w="110" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>{"".join(chr(60) + f"w:gridCol w:w={chr(34)}{size}{chr(34)}/>" for size in sizes)}</w:tblGrid>'
        titles = row(block["head"], True) if any(block["head"]) else ""
        return head + titles + "".join(row(values, False) for values in block["rows"]) + "</w:tbl>" + self.paragraph("", "", '<w:spacing w:before="0" w:after="60" w:line="200" w:lineRule="exact"/>')

    def chart(self, block):
        across, down = round(min(self.width, 165) * EMU), round(82 * EMU)
        self.count += 1
        name = escape(block.get("title") or "Chart")
        return self.paragraph(f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{across}" cy="{down}"/><wp:docPr id="{self.count}" name="Chart {self.count}" descr="{name}"/><wp:cNvGraphicFramePr/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="{self.host.graph(block)}"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>', "", "", "center")

    def image(self, block):
        data, kind, size = picture(block["path"])
        return self.paragraph(self.drawing(data, kind, size, block.get("about", ""), block.get("wide") or min(self.width, size[0] * 25.4 / 96)), "", '<w:keepNext/>' if block.get("about") and block.get("caption") else "", "center")

    def drawing(self, data, kind, size, about, wide):
        high = wide * size[1] / size[0]
        if high > 200:
            wide, high = wide * 200 / high, 200
        self.count += 1
        across, down, name = round(wide * EMU), round(high * EMU), escape(about or "Picture")
        return f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{across}" cy="{down}"/><wp:docPr id="{self.count}" name="Picture {self.count}" descr="{name}"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:nvPicPr><pic:cNvPr id="{self.count}" name="Picture {self.count}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{self.host.media(data, kind)}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{across}" cy="{down}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'


setattr(Body, "break", Body.break_)


def level(place, ordered, id_, start=1):
    marks = ("\u2022", "\u25e6", "\u25aa")
    shape = f'<w:start w:val="{start}"/><w:numFmt w:val="{("decimal", "lowerLetter", "lowerRoman")[place % 3] if ordered else "bullet"}"/><w:lvlText w:val="{f"%{place + 1}." if ordered else marks[place % 3]}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{(place + 1) * 400 + 40}" w:hanging="400"/></w:pPr>'
    return f'<w:lvl w:ilvl="{place}">{shape}</w:lvl>'


class New:
    source = "word/document.xml"

    def __init__(self, style):
        self.package, self.colour, self.font, self.numbers, self.pictures, self.graphs, self.look = Package(), style["colour"], style["font"], [], 0, 0, style
        self.serif = style["look"] == "classic"

    def style(self, name):
        return name

    def link(self, kind, target, outside=False):
        return self.package.link(self.source, kind, target, outside)

    def media(self, data, kind):
        self.pictures += 1
        return self.link("image", self.package.add(f"word/media/picture{self.pictures}.{kind}", data))

    def graph(self, chart):
        self.graphs += 1
        return self.link("chart", sheet.embedded(self.package, "word", self.graphs, chart, self.look))

    def number(self, ordered, place, start):
        self.numbers.append((ordered, place, start))
        return len(self.numbers)

    def numbering(self):
        base = "".join(f'<w:abstractNum w:abstractNumId="{at}"><w:multiLevelType w:val="hybridMultilevel"/>{"".join(level(place, bool(at), at) for place in range(6))}</w:abstractNum>' for at in (0, 1))
        rows = "".join(f'<w:num w:numId="{at}"><w:abstractNumId w:val="{int(ordered)}"/>{f"<w:lvlOverride w:ilvl={chr(34)}{place}{chr(34)}><w:startOverride w:val={chr(34)}{start}{chr(34)}/></w:lvlOverride>" if ordered else ""}</w:num>' for at, (ordered, place, start) in enumerate(self.numbers, 1))
        return f'<w:numbering {SPACE}>{base}{rows}</w:numbering>'

    def styles(self):
        language, region = looks.place()
        head = lambda place, size, before, after: f'<w:style w:type="paragraph" w:styleId="Heading{place}"><w:name w:val="heading {place}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="9"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/><w:spacing w:before="{before}" w:after="{after}" w:line="252" w:lineRule="auto"/><w:outlineLvl w:val="{place - 1}"/></w:pPr><w:rPr><w:b/><w:color w:val="{self.colour if place < 3 else "2B2B2B"}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr></w:style>'
        return f'''<w:styles {SPACE}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{self.font}" w:hAnsi="{self.font}" w:eastAsia="{self.font}" w:cs="{self.font}"/><w:color w:val="262626"/><w:sz w:val="{23 if self.serif else 21}"/><w:szCs w:val="{23 if self.serif else 21}"/><w:lang w:val="{language}-{region}"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="283" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style><w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="10"/><w:qFormat/><w:pPr><w:spacing w:before="0" w:after="220" w:line="240" w:lineRule="auto"/></w:pPr><w:rPr><w:b/><w:color w:val="{self.colour}"/><w:sz w:val="46"/><w:szCs w:val="46"/></w:rPr></w:style>
{head(1, 32, 380, 120)}{head(2, 26, 300, 90)}{head(3, 23, 240, 70)}{head(4, 21, 200, 60)}
<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:uiPriority w:val="34"/><w:qFormat/><w:pPr><w:spacing w:after="60"/><w:ind w:left="440"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:uiPriority w:val="29"/><w:qFormat/><w:pPr><w:pBdr><w:left w:val="single" w:sz="18" w:space="10" w:color="{looks.mix(self.colour, "FFFFFF", 0.55)}"/></w:pBdr><w:ind w:left="300"/></w:pPr><w:rPr><w:color w:val="4A4A48"/></w:rPr></w:style>
<w:style w:type="paragraph" w:customStyle="1" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="F4F4F2"/><w:spacing w:before="0" w:after="0" w:line="252" w:lineRule="auto"/><w:ind w:left="80" w:right="80"/></w:pPr><w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/><w:noProof/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr></w:style>
<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:uiPriority w:val="99"/><w:rPr><w:color w:val="{self.colour if looks.light(self.colour) > 0.03 else "1F5FA8"}"/><w:u w:val="single"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/><w:basedOn w:val="Normal"/><w:uiPriority w:val="99"/><w:pPr><w:spacing w:after="0"/><w:jc w:val="right"/></w:pPr><w:rPr><w:color w:val="80807C"/><w:sz w:val="17"/></w:rPr></w:style></w:styles>'''


def write(path, blocks, title="", style=None, landscape=False):
    host = New(style or looks.choose())
    wide, high = looks.page(landscape)
    body = Body(host, wide - 2 * MARGIN)
    blocks, name = titled(blocks)
    inner = body.draw(blocks)
    package = host.package
    footer = package.add("word/footer1.xml", f'<w:ftr {SPACE}><w:p><w:pPr><w:pStyle w:val="Footer"/></w:pPr><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>2</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>', f"{TYPE}.footer+xml")
    size = f'<w:pgSz w:w="{round(wide * 56.7)}" w:h="{round(high * 56.7)}"{" w:orient=" + chr(34) + "landscape" + chr(34) if landscape else ""}/>'
    edge = round(MARGIN * 56.7)
    package.add(host.source, f'<w:document {SPACE}><w:body>{inner}<w:sectPr><w:footerReference w:type="default" r:id="{host.link("footer", footer)}"/>{size}<w:pgMar w:top="{edge}" w:right="{edge}" w:bottom="{edge}" w:left="{edge}" w:header="700" w:footer="620" w:gutter="0"/><w:titlePg/></w:sectPr></w:body></w:document>', f"{TYPE}.document.main+xml")
    host.link("styles", package.add("word/styles.xml", host.styles(), f"{TYPE}.styles+xml"))
    host.link("numbering", package.add("word/numbering.xml", host.numbering(), f"{TYPE}.numbering+xml"))
    host.link("settings", package.add("word/settings.xml", f'<w:settings {SPACE}><w:defaultTabStop w:val="709"/><w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>', f"{TYPE}.settings+xml"))
    package.about(host.source, title or name or Path(path).stem)
    return package.save(path)
