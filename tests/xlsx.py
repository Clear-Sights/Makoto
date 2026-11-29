#!/usr/bin/env python3
"""xlsx.py: read .xlsx workbooks with the standard library only.
  python3 xlsx.py --xlsx FILE    print each sheet as `## sheet` and its rows, tab-separated
  read_xlsx(path) -> [(sheet, [row, ...])]
  filtered(path) -> {sheet: autoFilter ref}
Copied from Clear-Sights/hub-reborn check.py."""
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def col(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


SIMPLE = re.compile(r'<c r="([A-Z]+)\d+" t="s"><v>(\d+)</v></c>')
ROW = re.compile(r'<row r="\d+">(.*?)</row>', re.S)


def fast(data, shared):
    """The rows of a sheet written by write_xlsx with shared strings, read by pattern; None for any other sheet."""
    rows = []
    for body in ROW.findall(data):
        found = SIMPLE.findall(body)
        if len(found) != body.count('<c '):
            return None
        cells = []
        for letters, n in found:
            i = col(letters)
            cells += [''] * (i - len(cells) + 1)
            cells[i] = shared[int(n)]
        rows.append(cells)
    return rows if data.count('<row ') == len(rows) else None


def read_xlsx(path, only=None):
    """[(sheet name, [row, ...])] in workbook order, from a .xlsx, standard library only; only the sheet `only` when it is given."""
    with zipfile.ZipFile(path) as z:
        def xml(n):
            return ET.fromstring(z.read(n))
        shared = [''.join(t.text or '' for t in si.iter(NS + 't')) for si in xml('xl/sharedStrings.xml')] \
            if 'xl/sharedStrings.xml' in z.namelist() else []
        targets = {r.get('Id'): r.get('Target') for r in xml('xl/_rels/workbook.xml.rels')}
        out = []
        for sh in xml('xl/workbook.xml').find(NS + 'sheets'):
            if only is not None and sh.get('name') != only:
                continue
            t = targets[sh.get(RNS + 'id')].lstrip('/')
            data = z.read(t if t.startswith('xl/') else 'xl/' + t).decode('utf-8')
            rows = fast(data, shared)
            if rows is not None:
                out.append((sh.get('name'), rows))
                continue
            rows = []
            for r in ET.fromstring(data).iter(NS + 'row'):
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
            out.append((sh.get('name'), rows))
        return out


def filtered(path):
    """{sheet name: autoFilter ref} of a .xlsx."""
    with zipfile.ZipFile(path) as z:
        names = [sh.get('name') for sh in ET.fromstring(z.read('xl/workbook.xml')).find(NS + 'sheets')]
        found = {}
        for i, n in enumerate(names, 1):
            f = ET.fromstring(z.read('xl/worksheets/sheet%d.xml' % i)).find(NS + 'autoFilter')
            if f is not None:
                found[n] = f.get('ref')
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
