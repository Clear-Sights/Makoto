#!/usr/bin/env python3
"""xlsx.py: read .xlsx workbooks with the standard library only.
  python3 xlsx.py --xlsx FILE    print each sheet as `## sheet` and its rows, tab-separated
  read_xlsx(path) -> [(sheet, [row, ...])]
  read_xlsx(path, with_filters=True) -> (sheets, {sheet: autoFilter ref})
  filtered(path) -> {sheet: autoFilter ref}
Copied from Clear-Sights/hub-reborn check.py."""
import posixpath
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
WORKSHEET = RNS[1:-1] + '/worksheet'


def col(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


SIMPLE = re.compile(r'<c r="([A-Z]+)\d+" t="s"><v>(\d+)</v></c>')
ROW = re.compile(r'<row r="\d+">(.*?)</row>', re.S)
CELL_START = re.compile(r'<(?:[^\s<>/:]+:)?c(?=[\s/>])')
ROW_START = re.compile(r'<(?:[^\s<>/:]+:)?row(?=[\s/>])')


def fast(data, shared):
    """The rows of a sheet written by write_xlsx with shared strings, read by pattern; None for any other sheet."""
    # Comments and CDATA can contain text that looks like a tag.
    if '<!' in data:
        return None
    rows = []
    for body in ROW.findall(data):
        found = SIMPLE.findall(body)
        if len(found) != len(CELL_START.findall(body)):
            return None
        cells = []
        for letters, n in found:
            i = col(letters)
            cells += [''] * (i - len(cells) + 1)
            cells[i] = shared[int(n)]
        rows.append(cells)
    return rows if len(ROW_START.findall(data)) == len(rows) else None


def _sheet_path(rel):
    """Resolve an internal worksheet target relative to xl/workbook.xml."""
    target = rel.get('Target', '')
    if (rel.get('TargetMode', 'Internal') != 'Internal' or rel.get('Type', WORKSHEET) != WORKSHEET
            or '//' in target or any(c in target for c in ':?#\\') or posixpath.basename(target) in ('', '.', '..')):
        raise ValueError('Expected an internal worksheet relationship')
    target = re.sub(r'^(?:\./)+', '', target)
    if not target.startswith(('/', 'xl/')):
        target = 'xl/' + target
    # Normalize as a ZIP member so that a leading / cannot hide an escape above the package root.
    path = posixpath.normpath(target.lstrip('/'))
    if path == '..' or path.startswith('../'):
        raise ValueError('Worksheet target escapes the package')
    return path


def _sheets(z, only=None):
    """Yield each sheet's name and XML in workbook order, following its relationship."""
    relationships = {r.get('Id'): r for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    for sh in ET.fromstring(z.read('xl/workbook.xml')).find(NS + 'sheets'):
        name = sh.get('name')
        if only is not None and name != only:
            continue
        yield name, z.read(_sheet_path(relationships[sh.get(RNS + 'id')]))


def _record_filter(refs, name, sheet):
    f = sheet.find(NS + 'autoFilter')
    if f is not None:
        refs[name] = f.get('ref')


def read_xlsx(path, only=None, *, with_filters=False):
    """Read rows in workbook order, optionally with filter ranges. Set `only` to read one named sheet."""
    with zipfile.ZipFile(path) as z:
        shared = []
        if 'xl/sharedStrings.xml' in z.namelist():
            shared = [''.join(t.text or '' for t in si.iter(NS + 't'))
                      for si in ET.fromstring(z.read('xl/sharedStrings.xml'))]
        out, refs = [], {}
        for name, data in _sheets(z, only):
            if not with_filters:
                rows = fast(data.decode('utf-8'), shared)
                if rows is not None:
                    out.append((name, rows))
                    continue
            sheet = ET.fromstring(data)
            if with_filters:
                _record_filter(refs, name, sheet)
            rows = []
            for r in sheet.iter(NS + 'row'):
                cells = []
                for c in r.iter(NS + 'c'):
                    i = col(c.get('r'))
                    cells += [''] * (i - len(cells) + 1)
                    v = c.find(NS + 'v')
                    if c.get('t') == 's':
                        cells[i] = shared[int(v.text)]
                    elif c.get('t') == 'inlineStr':
                        cells[i] = ''.join(x.text or '' for x in c.iter(NS + 't'))
                    elif v is not None:
                        cells[i] = v.text or ''
                rows.append(cells)
            out.append((name, rows))
        return (out, refs) if with_filters else out


def filtered(path):
    """{sheet name: autoFilter ref} of a .xlsx."""
    with zipfile.ZipFile(path) as z:
        found = {}
        for name, data in _sheets(z):
            _record_filter(found, name, ET.fromstring(data))
        return found


def show_xlsx(path):
    for name, rows in read_xlsx(path):
        print('## ' + name)
        for r in rows:
            print('\t'.join(c.replace('\t', ' ').replace('\n', '\\n') for c in r))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--xlsx':
        show_xlsx(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(2)
