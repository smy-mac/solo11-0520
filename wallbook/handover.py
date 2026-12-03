from .values import number


def subtract(intervals, cut):
    a,b = cut
    result = []
    for x,y in intervals:
        if b <= x or y <= a:
            result.append([x,y])
        else:
            if x < a:
                result.append([x,a])
            if b < y:
                result.append([b,y])
    return result


def coverage(trench, breaks):
    offset = number(trench['datum_depth'])
    interface = number(trench['interface'])
    intervals = [[interface,trench['depth']]] if interface < trench['depth'] else []
    for item in breaks:
        if not item.get('covered'):
            intervals = subtract(intervals, [number(p) for p in item['band']])
    return [[a+offset,b+offset] for a,b in intervals]


def compare(left, right, required):
    common = sorted([max(a,x),min(b,y)] for a,b in left for x,y in right if max(a,x)<min(b,y))
    gaps = [required]
    for interval in common:
        gaps = subtract(gaps,interval)
    details = []
    for a,b in gaps:
        cuts = sorted({a,b,*(p for x,y in left+right for p in (x,y) if a<p<b)})
        for x,y in zip(cuts,cuts[1:]):
            missing = [side for side,rows in [('left',left),('right',right)]
                       if not any(lo <= x and y <= hi for lo,hi in rows)]
            details.append(dict(interval=[x,y],missing=missing,reason='COVERAGE_MISSING'))
    return common,details
