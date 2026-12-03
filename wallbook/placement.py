from .values import number, require


def overdue(trench, minute):
    last = trench.get('last_pour')
    return last is not None and number(trench['interface']) > 0 and minute-last > 18


def pending_band(trench):
    top = number(trench['interface'])
    return [max(0,top-100),top]


def window_active(interruption, minute):
    start = interruption.get('treated_at')
    return start is not None and start <= minute < start+19
