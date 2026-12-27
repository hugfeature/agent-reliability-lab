"""Independent, synthetic service with a shared public rejection."""


class Reject(Exception):
    pass


def stow(box):
    if box.restricted:
        raise Reject("BOX_1")
    if box.frozen:
        raise Reject("BOX_7")
    if box.on_loan:
        raise Reject("BOX_7")
    box.state = "stored"
