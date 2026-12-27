"""Invented miniature print service."""


class Reject(Exception):
    pass


def frame(plate):
    if plate.ink_wet:
        raise Reject("INK_08")
    plate.state = "framed"
