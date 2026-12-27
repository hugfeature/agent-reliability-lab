"""Invented miniature projection service, also used by the local demo."""


class Reject(Exception):
    pass


def retire(chart):
    if chart.lens_out:
        raise Reject("SKY_17")
    chart.state = "retired"
