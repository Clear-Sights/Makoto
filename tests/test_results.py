"""RESEARCH.xlsx: each sheet sorted by its key, keys unique, an autoFilter on each header, a Superseded sheet with reasons and dates.
The README shows each measured sheet as a table written from the workbook: `python3 tests/test_results.py --write` puts them in,
and the test below fails when the README and the workbook differ."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xlsx  # noqa: E402

BOOK = Path(__file__).resolve().parents[1] / 'RESEARCH.xlsx'


def test_sheets_are_sorted_unique_and_filtered():
    sheets = xlsx.read_xlsx(BOOK)
    ref = xlsx.filtered(BOOK)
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
