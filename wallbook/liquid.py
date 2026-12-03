from .profile import area
from .values import integral, number, require


def net_profile(trench, steel):
    rows = []
    for a,b,_,_,left,right,_ in trench['profile']:
        cuts = sorted({a,b, *(p for x,y,_ in steel for p in (x,y) if a < p < b)})
        for x,y in zip(cuts,cuts[1:]):
            rate = area(trench,left,right) - sum(s for lo,hi,s in steel if lo <= x < hi)
            require(rate > 0, 'NONPOSITIVE_NET_AREA', interval=[x,y])
            rows.append((x,y,rate))
    return rows


def invert(rows, base, volume):
    if volume == 0:
        return base
    for a,b,rate in reversed(rows):
        b = min(b,base)
        if b <= a:
            continue
        if volume <= (b-a)*rate:
            return b-volume/rate
        volume -= (b-a)*rate
    raise AssertionError('volume exceeds profile')


def settle(trench, steel):
    rows = net_profile(trench, steel)
    depth = trench['depth']
    capacity = integral(rows,0,depth)
    poured = number(trench['poured'])
    require(poured <= capacity, 'NET_CAPACITY')
    base = invert(rows,depth,poured)
    available = capacity-poured
    liquid = number(trench['liquid'])
    spill = max(0,liquid-available)
    trench.update(capacity=capacity, interface=base, liquid=liquid-spill,
                  surface=invert(rows,base,liquid-spill), overflow=number(trench['overflow'])+spill)
    require(number(trench['initial_liquid'])+number(trench['added']) ==
            trench['liquid']+number(trench['drained'])+trench['overflow'], 'LIQUID_BALANCE')
    return spill
