"""Fixed synthetic service. The simulated handler is separate from the declared mapping."""


class Reject(Exception):
    pass


def seal(tray):
    if tray.occupied:
        raise Reject("TRAY_OCCUPIED")
    tray.state = "sealed"


def public_code(error):
    if str(error) == "TRAY_OCCUPIED":
        return "DISPLAY_09"
    return "DISPLAY_OTHER"
