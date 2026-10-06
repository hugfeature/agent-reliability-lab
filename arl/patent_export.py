"""Minimal editable Word export of reviewed patent Markdown, standard library only."""
import argparse
import io
from html import unescape
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape

from .contracts import require
from .input import load_json


def to_docx(result):
    require(isinstance(result, dict) and result.get('release_ready') is False
            and result.get('gate') in {'BLOCKED', 'DEGRADED', 'NEEDS_REVIEW'}, 'patent draft result required')
    documents = result.get('documents')
    require(isinstance(documents, dict) and 'disclosure.md' in documents, 'disclosure document required')
    paragraphs = ['<w:p><w:r><w:t>专利技术材料草稿 · 待人工复核 · Gate: '
                  + escape(result['gate']) + '</w:t></w:r></w:p>']
    for name in ('disclosure.md', 'feature-chart.md', 'prior-art-comparison.md'):
        if name not in documents:
            continue
        text = documents[name]
        require(isinstance(text, str) and len(text.encode('utf-8')) <= 2 * 1024 * 1024, 'bounded document required')
        require(all(ord(c) >= 32 or c in '\n\r\t' for c in text), 'invalid XML text control')
        for line in text.splitlines():
            heading = re.match(r'^(#{1,3})\s+(.*)$', line)
            style = f'<w:pPr><w:pStyle w:val="Heading{len(heading[1])}"/></w:pPr>' if heading else ''
            value = heading[2] if heading else line
            value = re.sub(r'\\([\\`*_{}\[\]()#+\-.!|>])', r'\1', unescape(value))
            paragraphs.append(f'<w:p>{style}<w:r><w:t xml:space="preserve">{escape(value)}</w:t></w:r></w:p>')
    document = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>' + ''.join(paragraphs) + '<w:sectPr/></w:body></w:document>')
    types = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
             '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
    relationships = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    doc_relationships = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    styles = ('<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              + ''.join(f'<w:style w:type="paragraph" w:styleId="Heading{i}"><w:name w:val="heading {i}"/>'
                        f'<w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="{i-1}"/></w:pPr>'
                        '<w:rPr><w:b/></w:rPr></w:style>' for i in range(1, 4)) + '</w:styles>')
    output = io.BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
        for path, text in {'[Content_Types].xml': types, '_rels/.rels': relationships,
                           'word/document.xml': document, 'word/styles.xml': styles,
                           'word/_rels/document.xml.rels': doc_relationships}.items():
            archive.writestr(path, text.encode('utf-8'))
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result')
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    output = Path(args.out)
    require(output.suffix == '.docx' and not output.exists(), 'new .docx output path required')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(to_docx(load_json(args.result)))
    print(output)


if __name__ == '__main__':
    main()
