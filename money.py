"""Money helpers: amounts are whole cents."""


def format_amount(cents):
    return "€%d.%02d" % divmod(cents, 100)


def add(a, b):
    return a + b
