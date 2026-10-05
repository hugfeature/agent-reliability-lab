"""Bounded UTF-8 and strict JSON input for untrusted agent responses."""

import json
import math
from pathlib import Path

from .contracts import InputError, require

MAX_INPUT_BYTES = 4 * 1024 * 1024


def read_text(path, limit=MAX_INPUT_BYTES):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "input exceeds byte budget")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise InputError("input must be UTF-8") from None
    require("\x00" not in text, "binary input is unsupported")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_json(text):
    def object_pairs(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "duplicate JSON key")
            value[key] = item
        return value

    def invalid_constant(value):
        raise InputError("non-finite JSON number")

    def finite_float(value):
        number = float(value)
        require(math.isfinite(number), "non-finite JSON number")
        return number

    try:
        return json.loads(text, object_pairs_hook=object_pairs,
                          parse_constant=invalid_constant, parse_float=finite_float)
    except (json.JSONDecodeError, RecursionError):
        raise InputError("invalid JSON document") from None


def load_json(path):
    return parse_json(read_text(path))
