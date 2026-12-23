"""Read and write workbooks (.xlsx), standard library only. The one copy to change is Clear-Sights/Hub-Reborn code/xlsx.py.
  python3 xlsx.py --xlsx FILE    print each sheet as `## sheet` and its rows, tab-separated"""
import hashlib, posixpath, re, sys, zipfile
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
SEEN = {}   # a workbook's rows and filters by its digest: several checks read the same one


def col(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1

def letters(n):
    return (letters((n - 1) // 26) if n > 26 else '') + chr(65 + (n - 1) % 26)


def read_xlsx(book, only=None):
    """[(sheet name, [row, ...])] in workbook order, from a path, bytes or an open file; only the sheet `only` when given."""
    return read_with_filters(book, only)[0]

def read_with_filters(book, only=None):
    """The sheets as read_xlsx gives them, and {sheet name: autoFilter ref}, from one read of the workbook."""
    if hasattr(book, 'seek'):
        book.seek(0)
        book = book.read()
    data = book if isinstance(book, bytes) else Path(book).read_bytes()
    if (key := (hashlib.sha256(data).digest(), only)) not in SEEN:
        SEEN[key] = parse(BytesIO(data), only)
    sheets, filters = SEEN[key]
    return [(n, [list(r) for r in rows]) for n, rows in sheets], dict(filters)


def member(rel):
    """The part a worksheet relationship points at; a target outside the workbook is refused."""
    t = rel.get('Target', '')
    part = posixpath.normpath(t[1:] if t.startswith('/') else 'xl/' + re.sub(r'^(\./)*(xl/)?', '', t))
    if (rel.get('TargetMode', 'Internal') != 'Internal' or rel.get('Type', RNS[1:-1] + '/worksheet') != RNS[1:-1] + '/worksheet'
            or re.search(r'//|[:?#\\]', t) or posixpath.basename(t) in ('', '.', '..') or part.partition('/')[0] == '..'):
        raise ValueError('not a worksheet of this workbook: %r' % t)
    return part


def parse(file, only):
    with zipfile.ZipFile(file) as z:
        def xml(n):
            return ET.fromstring(z.read(n))

        def text(node):
            return ''.join(''.join(t.itertext()) for t in node.iter(NS + 't'))
        shared = [text(si) for si in xml('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in z.namelist() else []
        rels = {r.get('Id'): r for r in xml('xl/_rels/workbook.xml.rels')}
        sheets, filters = [], {}
        for sh in xml('xl/workbook.xml').find(NS + 'sheets'):
            if only and sh.get('name') != only:
                continue
            sheet, rows = xml(member(rels[sh.get(RNS + 'id')])), []
            if (f := sheet.find(NS + 'autoFilter')) is not None:
                filters[sh.get('name')] = f.get('ref')
            for r in sheet.iter(NS + 'row'):
                cells = []
                for c in r.iter(NS + 'c'):
                    i, v = col(c.get('r')), c.find(NS + 'v')
                    cells += [''] * (i - len(cells) + 1)
                    cells[i] = shared[int(v.text)] if c.get('t') == 's' else text(c) if c.get('t') == 'inlineStr' \
                        else '' if v is None else ''.join(v.itertext())
                rows.append(cells)
            sheets.append((sh.get('name'), rows))
        return sheets, filters


def write_xlsx(book, sheets, filters=True):
    """Write [(name, rows)] to a path or an open file: deflated, fixed timestamps, so the same rows give the same bytes."""
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    office = 'application/vnd.openxmlformats-officedocument.spreadsheetml.%s+xml'
    pkg, parts, names = 'http://schemas.openxmlformats.org/package/2006/', [], []
    for i, (name, rows) in enumerate(sheets):
        body, span = ''.join('<row r="%d">%s</row>' % (n, ''.join(
            '<c r="%s%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (letters(j), n, escape(v, {'\r': '&#13;'}))
            for j, v in enumerate(r, 1))) for n, r in enumerate(rows, 1)), ''
        if filters and rows and rows[0]:   # an empty sheet has nothing to filter
            last = letters(len(rows[0])), len(rows)
            span = '<autoFilter ref="A1:%s%d"/>' % last
            names.append('<definedName name="_xlnm._FilterDatabase" localSheetId="%d" hidden="1">\'%s\'!$A$1:$%s$%d</definedName>'
                         % (i, escape(name.replace("'", "''")), *last))
        parts.append(('xl/worksheets/sheet%d.xml' % (i + 1), head + '<worksheet xmlns="%s"><sheetData>%s</sheetData>%s</worksheet>' % (NS[1:-1], body, span)))
    ids = range(1, len(sheets) + 1)
    files = [('[Content_Types].xml', head + '<Types xmlns="%scontent-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="%s"/>%s</Types>' % (
                  pkg, office % 'sheet.main', ''.join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="%s"/>' % (i, office % 'worksheet') for i in ids))),
             ('_rels/.rels', head + '<Relationships xmlns="%srelationships"><Relationship Id="rId1" Type="%s/officeDocument" Target="xl/workbook.xml"/></Relationships>' % (pkg, RNS[1:-1])),
             ('xl/workbook.xml', head + '<workbook xmlns="%s" xmlns:r="%s"><sheets>%s</sheets>%s</workbook>' % (
                 NS[1:-1], RNS[1:-1], ''.join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(n, {'"': '&quot;'}), i, i) for i, (n, _) in zip(ids, sheets)),
                 '<definedNames>%s</definedNames>' % ''.join(names) if names else '')),
             ('xl/_rels/workbook.xml.rels', head + '<Relationships xmlns="%srelationships">%s</Relationships>' % (pkg, ''.join(
                 '<Relationship Id="rId%d" Type="%s/worksheet" Target="worksheets/sheet%d.xml"/>' % (i, RNS[1:-1], i) for i in ids)))]
    with zipfile.ZipFile(book, 'w') as z:
        for name, data in files + parts:
            z.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)


def show_xlsx(book):
    for name, rows in read_xlsx(book):
        print('## ' + name)
        for r in rows:
            print('\t'.join(c.replace('\t', ' ').replace('\n', '\\n') for c in r))


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--xlsx':
        sys.exit(__doc__)
    show_xlsx(sys.argv[2])
