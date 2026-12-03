from .values import integer, number, require


def new_design(data):
    depth, layer, length = (integer(data[k], 1) for k in ('depth', 'layer_size', 'length'))
    require(depth % layer == 0, 'INCOMPLETE_DESIGN_LAYER')
    return dict(design=depth, layer_size=layer, length=length, profile=[], depth=0,
                excavated=0, widened=0, collapsed=0, finished=None, pending=False,
                liquid=0, initial_liquid=0, added=0, drained=0, overflow=0,
                surface=0, interface=0, capacity=0, poured=0, cage=None, closed=False)


def bounds(data, left='left', right='right'):
    x, y = number(data[left]), number(data[right])
    require(x < y, 'INVALID_BOUNDARIES')
    return x, y


def area(trench, left, right):
    return trench['length'] * (number(right) - number(left)) / 1000000


def excavate(trench, data):
    a, b = integer(data['start']), integer(data['end'])
    step = trench['layer_size']
    require(a == trench['depth'] and b == a + step and b <= trench['design']
            and integer(data['layer'], 1) == b // step, 'LAYER_SEQUENCE')
    require(integer(data.get('length', trench['length']), 1) == trench['length'], 'LONGITUDINAL_LENGTH')
    left, right = bounds(data)
    trench['profile'].append([a, b, left, right, left, right, None])
    trench['depth'] = b
    trench['excavated'] = number(trench['excavated']) + (b-a)*area(trench, left, right)


def reshape(trench, data, action):
    a, b = integer(data['start']), integer(data['end'])
    require(a < b <= trench['depth'], 'PROFILE_INTERVAL')
    if action in ('widen', 'collapse', 'remeasure'):
        left, right = bounds(data)
    measured_inner = action == 'remeasure' and ('inner_left' in data or 'inner_right' in data)
    if action == 'collapse' or measured_inner:
        inner_left, inner_right = bounds(data, 'inner_left', 'inner_right')
        require(left <= inner_left < inner_right <= right, 'DEBRIS_OUTSIDE_WALL')
    updated = []
    for start, end, wall_l, wall_r, eff_l, eff_r, debris in trench['profile']:
        cuts = sorted({start, end, max(start, min(end, a)), max(start, min(end, b))})
        for x, y in zip(cuts, cuts[1:]):
            row = [x, y, wall_l, wall_r, eff_l, eff_r, debris]
            if a <= x and y <= b:
                if action == 'clear':
                    require(debris is not None and debris == data['collapse'], 'DEBRIS_REFERENCE')
                    row[4:] = [wall_l, wall_r, None]
                else:
                    if action != 'remeasure':
                        require(left <= number(wall_l) and right >= number(wall_r), 'WALL_NOT_EXPANDED')
                    account = 'collapsed' if action == 'collapse' else 'widened'
                    delta = (y-x)*(area(trench, left, right)-area(trench, wall_l, wall_r))
                    if action == 'remeasure':
                        trench['remeasured'] = number(trench.get('remeasured', 0)) + delta
                    else:
                        trench[account] = number(trench[account]) + delta
                    row[2:4] = [left, right]
                    if action == 'collapse':
                        require(debris is None, 'DEBRIS_ALREADY_PRESENT')
                        row[4:] = [inner_left, inner_right, data['physical_id']]
                    elif measured_inner:
                        require(debris == data['evidence'] or debris is None, 'DEBRIS_REFERENCE')
                        fully_clear = inner_left == left and inner_right == right
                        require(debris is not None or fully_clear, 'DEBRIS_REFERENCE')
                        row[4:] = [inner_left, inner_right, None if fully_clear else debris]
                    elif debris is None:
                        row[4:] = [left, right, None]
                    else:
                        require(left <= number(eff_l) < number(eff_r) <= right, 'DEBRIS_OUTSIDE_WALL')
            updated.append(row)
    trench['profile'] = updated


def debris_volume(trench):
    return sum((b-a)*(area(trench, l, r)-area(trench, el, er))
               for a,b,l,r,el,er,_ in trench['profile'])
