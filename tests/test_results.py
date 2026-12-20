"""RESEARCH.xlsx: each sheet sorted by its key, keys unique, an autoFilter on each header, a Superseded sheet with reasons and dates.
The README shows each measured sheet as a table written from the workbook: `python3 tests/test_results.py --write` puts them in,
and the test below fails when the README and the workbook differ."""
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xlsx  # noqa: E402

BOOK = Path(__file__).resolve().parents[1] / 'RESEARCH.xlsx'


def swapped_book(tmp_path, first='Target="./worksheets/sheet2.xml"'):
    book = tmp_path / 'swapped.xlsx'
    ns = xlsx.NS[1:-1]
    with ZipFile(book, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{xlsx.RNS[1:-1]}"><sheets>'
                   '<sheet name="First" r:id="a"/><sheet name="Second" r:id="b"/><sheet name="Third" r:id="c"/>'
                   '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships>'
                   f'<Relationship Id="b" Type="{xlsx.RNS[1:-1]}/worksheet" TargetMode="Internal" '
                   'Target="/xl/worksheets/sheet1.xml"/>'
                   f'<Relationship Id="a" {first}/>'
                   '<Relationship Id="c" Target="worksheets/../worksheets/sheet3.xml"/>'
                   '</Relationships>')
        z.writestr('xl/sharedStrings.xml', f'<sst xmlns="{ns}"><si><t>two</t></si></sst>')
        sheet = f'<worksheet xmlns="{ns}"><sheetData><row r="1">%s</row></sheetData>%s</worksheet>'
        z.writestr('xl/worksheets/sheet1.xml', sheet % ('<c r="A1" t="s"><v>0</v></c>', '<autoFilter ref="A1:B2"/>'))
        z.writestr('xl/worksheets/sheet2.xml', sheet % ('<c r="A1"><v>1</v></c>', '<autoFilter ref="A1:C3"/>'))
        z.writestr('xl/worksheets/sheet3.xml', sheet % ('<c r="A1"><v>3</v></c>', ''))
    return book


def test_rows_and_filters_follow_the_sheet_relationships(tmp_path):
    book = swapped_book(tmp_path)
    rows = [('First', [['1']]), ('Second', [['two']]), ('Third', [['3']])]
    refs = {'First': 'A1:C3', 'Second': 'A1:B2'}
    assert xlsx.filtered(book) == refs
    assert xlsx.read_xlsx(book) == rows
    assert xlsx.read_xlsx(book, with_filters=True) == (rows, refs)
    assert xlsx.read_xlsx(book, only='Third', with_filters=True) == (rows[2:], {})


def test_prefixed_rows_and_cells_are_kept_alongside_unprefixed_ones(tmp_path):
    book = tmp_path / 'prefixes.xlsx'
    ns = xlsx.NS[1:-1]
    sheet = f'<worksheet xmlns="{ns}" xmlns:s="{ns}"><sheetData>%s</sheetData></worksheet>'
    cell = '<c r="A1" t="s"><v>0</v></c>'
    with ZipFile(swapped_book(tmp_path)) as src, ZipFile(book, 'w') as dst:
        for part in src.namelist():
            data = src.read(part)
            if part == 'xl/worksheets/sheet1.xml':
                data = ET.tostring(ET.fromstring(data))
            elif part == 'xl/worksheets/sheet2.xml':
                data = sheet % f'<row r="1">{cell}</row><s:row r="2"><c r="A2"><v>2</v></c></s:row>'
            elif part == 'xl/worksheets/sheet3.xml':
                data = sheet % f'<row r="1">{cell}<s:c r="B1"><v>3</v></s:c></row>'
            dst.writestr(part, data)
    rows = [('First', [['two'], ['2']]), ('Second', [['two']]), ('Third', [['two', '3']])]
    assert xlsx.read_xlsx(book) == rows
    assert xlsx.read_xlsx(book, with_filters=True) == (rows, {'Second': 'A1:B2'})


def test_rows_without_numbers_and_tags_split_across_lines(tmp_path):
    original = swapped_book(tmp_path)
    book = tmp_path / 'whitespace.xlsx'
    with ZipFile(original) as src, ZipFile(book, 'w') as dst:
        for part in src.namelist():
            data = src.read(part)
            if part == 'xl/worksheets/sheet1.xml':
                data = data.replace(b'<row r="1">', b'<row>')
            elif part == 'xl/worksheets/sheet2.xml':
                data = data.replace(b'<row ', b'<row\n')
            elif part == 'xl/worksheets/sheet3.xml':
                data = data.replace(b'<c ', b'<c\n')
            dst.writestr(part, data)
    rows = xlsx.read_xlsx(original)
    assert xlsx.read_xlsx(book) == rows
    assert xlsx.read_xlsx(book, with_filters=True) == (rows, xlsx.filtered(original))


def test_only_internal_worksheet_relationships_are_followed(tmp_path):
    import pytest

    for first in ('TargetMode="External" Target="worksheets/sheet2.xml"',
                  f'Type="{xlsx.RNS[1:-1]}/styles" Target="worksheets/sheet2.xml"',
                  'Target="part?x/../worksheets/sheet2.xml"',
                  'Target="part#x/../worksheets/sheet2.xml"',
                  'Target="//xl/worksheets/sheet2.xml"',
                  'Target="/../xl/worksheets/sheet2.xml"',
                  'Target="../../xl/worksheets/sheet2.xml"'):
        book = swapped_book(tmp_path, first)
        assert xlsx.read_xlsx(book, only='Second', with_filters=True) == ([('Second', [['two']])], {'Second': 'A1:B2'})
        for read in (xlsx.read_xlsx, xlsx.filtered):
            with pytest.raises(ValueError):
                read(book)
    # The absolute target is missing even though xl/worksheets/sheet2.xml exists.
    book = swapped_book(tmp_path, 'Target="/worksheets/sheet2.xml"')
    with pytest.raises(KeyError):
        xlsx.filtered(book)


def test_sheets_are_sorted_unique_and_filtered():
    sheets, ref = xlsx.read_xlsx(BOOK, with_filters=True)
    for name, rows in sheets:
        assert name in ref, name + ': no autoFilter'
        if name == 'Superseded':
            assert all(r[2] and r[3] for r in rows[1:]), 'a superseded row needs a reason and a date'
            continue
        n = 2 if rows[0][1] == 'model' else 1
        keys = [tuple(r[:n]) for r in rows[1:]]
        assert keys == sorted(keys), name + ': unsorted'
        assert len(set(keys)) == len(keys), name + ': a key repeats'
        assert all(len(r) == len(rows[0]) for r in rows), name + ': ragged'


README = BOOK.parent / 'README.md'


def table(rows):
    """One sheet's rows as a Markdown table."""
    lines = ['| ' + ' | '.join(rows[0]) + ' |', '|' + '---|' * len(rows[0])]
    return '\n'.join(lines + ['| ' + ' | '.join(r) + ' |' for r in rows[1:]])


def with_tables(text):
    """The README's text with the table of each measured sheet written between that sheet's two marks."""
    for name, rows in xlsx.read_xlsx(BOOK):
        begin, end = '<!-- sheet: %s -->' % name, '<!-- end of sheet: %s -->' % name
        if begin in text:
            head, rest = text.split(begin, 1)
            text = head + begin + '\n' + table(rows) + '\n' + end + rest.split(end, 1)[1]
    return text


def test_the_readme_shows_the_workbook_rows_as_they_are():
    text = README.read_text(encoding='utf-8')
    assert text == with_tables(text), 'README tables differ from RESEARCH.xlsx: python3 tests/test_results.py --write'
    for name, rows in xlsx.read_xlsx(BOOK):
        assert name == 'Superseded' or table(rows) in text, name + ': not shown in the README'


if __name__ == '__main__' and sys.argv[1:] == ['--write']:
    README.write_text(with_tables(README.read_text(encoding='utf-8')), encoding='utf-8')
