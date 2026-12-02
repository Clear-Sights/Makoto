"""Renders the report text."""


def render(title, rows):
    return "\n".join([title] + ["row %d" % i for i in range(1, rows + 1)]) + "\n"
