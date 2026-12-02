"""Money helpers: amounts are whole cents."""


def format_amount(cents):
    return "\u20ac%d.%02d" % divmod(cents, 100)


def add(a, b):
    return a + b
