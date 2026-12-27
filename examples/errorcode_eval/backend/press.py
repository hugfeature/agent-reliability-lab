"""Transfer control. A different action, vocabulary and order."""


class Reject(Exception):
    pass


def print_card(card):
    if card.wet:
        raise Reject("CARD_4")
    if card.incomplete:
        raise Reject("CARD_4")
    card.state = "printed"
