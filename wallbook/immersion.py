from .values import number, require


def sweep(trench, rows, start, end, minimum):
    for a,b,_,_,left,right,_ in trench['profile']:
        for u,v,width,_ in rows:
            lo, hi = start-v, end-u
            if (lo < b and a < hi) or (a == 0 == hi) or (b == trench['depth'] == lo):
                for side, gap in [('left', -width/2-number(left)), ('right', number(right)-width/2)]:
                    require(gap >= minimum, 'CLEARANCE', interval=[a,b], side=side, gap=gap)


def steel_at(rows, position):
    return [(position-b,position-a,s) for a,b,_,s in rows]


def fits(trench, rows, position):
    for a,b,_,_,left,right,_ in trench['profile']:
        for u,v,width,_ in rows:
            if position-v < b and a < position-u:
                require(-width/2 >= number(left) and width/2 <= number(right),
                        'STEEL_INTERSECTION', interval=[a,b])
