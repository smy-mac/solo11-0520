import re
from fractions import Fraction


class Rejected(ValueError):
    def __init__(self, reason, **details):
        super().__init__(reason)
        self.reason = reason
        self.details = details


def require(condition, reason, **details):
    if not condition:
        raise Rejected(reason, **details)


def number(value, minimum=None, maximum=None):
    require(type(value) is int or isinstance(value, Fraction) or (
        isinstance(value, str) and re.fullmatch(r'-?[0-9]+(?:\.[0-9]+|/-?[0-9]+)?', value)
    ), 'INVALID_NUMBER')
    try:
        value = Fraction(value)
    except (ValueError, ZeroDivisionError):
        raise Rejected('INVALID_NUMBER') from None
    require((minimum is None or value >= minimum) and
            (maximum is None or value <= maximum), 'OUT_OF_RANGE')
    return value


def integer(value, minimum=0):
    value = number(value, minimum)
    require(value.denominator == 1, 'INTEGER_REQUIRED')
    return int(value)


def identity(value):
    require(isinstance(value, str) and bool(value.strip()), 'INVALID_ID')
    return value


def encode(value):
    if isinstance(value, Fraction):
        return value.numerator if value.denominator == 1 else str(value)
    raise TypeError(type(value).__name__)


def integral(rows, start, end):
    return sum((max(0, min(end, b) - max(start, a)) * rate for a, b, rate in rows), Fraction())
