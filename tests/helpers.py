from __future__ import annotations

import base64
import io

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def add_hyperlink(paragraph, text: str, url: str):
    part = paragraph.part
    r_id = part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    new_run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    r_pr.append(color)
    new_run.append(r_pr)
    text_node = OxmlElement("w:t")
    text_node.text = text
    new_run.append(text_node)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)
    return hyperlink


def make_sample_docx() -> bytes:
    doc = Document()
    doc.add_heading("一级标题", level=1)
    doc.add_heading("二级标题", level=2)

    paragraph = doc.add_paragraph()
    paragraph.add_run("普通文本 ")
    bold = paragraph.add_run("粗体")
    bold.bold = True
    paragraph.add_run(" 和 ")
    italic = paragraph.add_run("斜体")
    italic.italic = True
    paragraph.add_run("，以及 ")
    strike = paragraph.add_run("删除线")
    strike.font.strike = True
    add_hyperlink(paragraph, "示例链接", "https://example.com/a b")

    doc.add_paragraph("第一项", style="List Bullet")
    doc.add_paragraph("子项", style="List Bullet 2")
    doc.add_paragraph("编号一", style="List Number")

    doc.add_paragraph("表格前的段落")
    table = doc.add_table(rows=3, cols=3)
    data = [
        ["列1", "列2", "列3"],
        ["a|b", "c\nd", "e"],
        ["1", "2", "3"],
    ]
    for r, row in enumerate(data):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    doc.add_paragraph("表格后的段落")

    doc.add_paragraph("图片前的段落")
    doc.add_picture(io.BytesIO(PNG_1X1), width=Inches(0.2))
    doc.add_paragraph("结尾段落")

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
