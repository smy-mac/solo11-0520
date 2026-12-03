from .values import Rejected, number, require

CALIBERS = ('depth', 'span')
BASIS_VERSION = 1


def caliber_of(option):
    """把预演输入里的显式选项归一化为证据口径。

    字符串 ``depth``（分深度担保，日常默认）/``span``（全程余量担保）原样
    接受；布尔 ``true`` 是最朴素的显式启用写法，按日常默认的 ``depth`` 办理；
    缺省或 ``false`` 表示不启用几何依据复用，返回 ``None`` 走原版本规则。
    """
    if option is None or option is False:
        return None
    if option is True:
        return 'depth'
    require(option in CALIBERS, 'INVALID_GEOMETRY_CALIBER', caliber=option)
    return option


class PairMeter:
    """只统计净距核定里的槽壁分段 × 笼分段两两比较。

    ``iterations`` 是嵌套循环访问到的配对总数，``pairs`` 是通过扫掠相交
    判定、真正执行了两侧净距核对的配对数。湿钢、净容量与溢流计算不经此表。
    """

    def __init__(self):
        self.iterations = 0
        self.pairs = 0
        self.local_checks = 0

    def as_dict(self):
        return dict(pair_iterations=self.iterations, pair_checks=self.pairs,
                    local_checks=self.local_checks)


def _gap_pair(width, left, right):
    width = number(width)
    return -width / 2 - number(left), number(right) - width / 2


def sweep(trench, rows, start, end, minimum, meter=None):
    for a, b, _, _, left, right, _ in trench['profile']:
        for u, v, width, _ in rows:
            if meter is not None:
                meter.iterations += 1
            lo, hi = start - v, end - u
            if (lo < b and a < hi) or (a == 0 == hi) or (b == trench['depth'] == lo):
                if meter is not None:
                    meter.pairs += 1
                left_gap, right_gap = _gap_pair(width, left, right)
                for side, gap in (('left', left_gap), ('right', right_gap)):
                    require(gap >= minimum, 'CLEARANCE', interval=[a, b], side=side, gap=gap)


def steel_at(rows, position):
    return [(position-b,position-a,s) for a,b,_,s in rows]


def fits(trench, rows, position):
    for a,b,_,_,left,right,_ in trench['profile']:
        for u,v,width,_ in rows:
            if position-v < b and a < position-u:
                require(-width/2 >= number(left) and width/2 <= number(right),
                        'STEEL_INTERSECTION', interval=[a,b])


def _canonical_rows(rows):
    return [[str(number(a)), str(number(b)), str(number(w)), str(number(s))]
            for a, b, w, s in rows]


def _profile_breaks(profile):
    breaks = set()
    for row in profile:
        breaks.add(number(row[0]))
        breaks.add(number(row[1]))
    return sorted(breaks)


def _bounds_at(profile, depth):
    for a, b, _, _, left, right, _ in profile:
        if number(a) <= depth < number(b):
            return number(left), number(right)
    raise AssertionError('depth outside profile')


def _wall_diff(old_profile, new_profile):
    """返回有效壁线发生变化的基本深度格 [x,y,old_l,old_r,new_l,new_r)。

    比较的是有效壁线（profile 每行第 5、6 列）构成的深度函数，因此仅把
    同一几何多切出等价分段不会产生差异。
    """
    breaks = sorted(set(_profile_breaks(old_profile)) | set(_profile_breaks(new_profile)))
    changes = []
    for x, y in zip(breaks, breaks[1:]):
        if y <= x:
            continue
        old = _bounds_at(old_profile, x)
        new = _bounds_at(new_profile, x)
        if old != new:
            changes.append([x, y, old[0], old[1], new[0], new[1]])
    return changes


def _envelope_width(rows, x, y, start, stop):
    """深度格 [x,y) 内在整个起吊行程中实际扫过该深度的笼外包络最大宽度。

    笼沿自身坐标 z（自笼底向上）在笼位 p 时位于深度 p-z；p 遍历
    [start,stop]、深度遍历 [x,y) 时，涉及的笼坐标并集为 [start-y,stop-x]。
    """
    zlo, zhi = start - y, stop - x
    width = None
    for u, v, w, _ in rows:
        u, v = number(u), number(v)
        if v > zlo and u < zhi:
            wv = number(w)
            width = wv if width is None or wv > width else width
    return width


def _envelope_breaks(rows, start, stop, x, y):
    cuts = {x, y}
    for u, v, _, _ in rows:
        for point in (start - number(u), start - number(v),
                      stop - number(u), stop - number(v)):
            if x < point < y:
                cuts.add(point)
    return sorted(cuts)


def certify(trench, rows, start, stop, minimum, caliber, *, case=None, trench_name=None,
            cage_name=None, order_name=None, rule=None, order_target=None, meter=None):
    """初次预演的完整核定：跑一遍全部分段两两扫掠并落一份可沿用几何依据。

    权威判定仍由这里的同一套配对规则完成（不合格直接抛 CLEARANCE）；证书
    同时保存逐对证据、全程最小余量和有效壁线快照，供后续增量复用。
    """
    require(caliber in CALIBERS, 'INVALID_GEOMETRY_CALIBER', caliber=caliber)
    findings = []
    depth = number(trench['depth'])
    for i, (a, b, _, _, left, right, _) in enumerate(trench['profile']):
        a, b = number(a), number(b)
        for j, (u, v, width, _) in enumerate(rows):
            if meter is not None:
                meter.iterations += 1
            u, v = number(u), number(v)
            lo, hi = start - v, stop - u
            if not ((lo < b and a < hi) or (a == 0 == hi) or (b == depth == lo)):
                continue
            if meter is not None:
                meter.pairs += 1
            lg, rg = _gap_pair(width, left, right)
            require(lg >= minimum, 'CLEARANCE', interval=[a, b], side='left', gap=lg)
            require(rg >= minimum, 'CLEARANCE', interval=[a, b], side='right', gap=rg)
            findings.append(dict(wall_interval=[a, b], wall_index=i,
                                 row_interval=[u, v], row_index=j,
                                 width=str(number(width)), left=str(number(left)),
                                 right=str(number(right)), left_gap=str(lg),
                                 right_gap=str(rg)))
    left_min = min((number(f['left_gap']) for f in findings), default=number(minimum))
    right_min = min((number(f['right_gap']) for f in findings), default=number(minimum))
    return dict(version=BASIS_VERSION, caliber=caliber, minimum_gap=number(minimum),
                case=case, trench=trench_name or trench.get('name'), cage=cage_name,
                order=order_name, order_target=order_target, rule=rule, start=start, end=stop,
                cage_rows=_canonical_rows(rows),
                wall=[list(row) for row in trench['profile']],
                findings=findings,
                span=dict(left_min=str(left_min), right_min=str(right_min)))


def _covered_intervals(cert):
    intervals = sorted((number(f['wall_interval'][0]), number(f['wall_interval'][1]))
                       for f in cert.get('findings', []))
    merged = []
    for a, b in intervals:
        if not merged or a > merged[-1][1]:
            merged.append([a, b])
        elif b > merged[-1][1]:
            merged[-1][1] = b
    return merged


def _relevant(changes, covered):
    result = []
    for cell in changes:
        x, y = cell[0], cell[1]
        if any(max(x, c0) < min(y, c1) for c0, c1 in covered):
            result.append(cell)
    return result


def reuse_clearance(cert, trench, rows, start, stop, minimum, *, basis_id=None, meter=None):
    """凭预演留下的几何依据做增量核定。

    不执行槽壁分段 × 笼分段的全配对扫掠：先核对适用范围与笼几何指纹，再把
    当前有效壁线与证书快照做深度函数 diff；只有扫掠覆盖范围内的变化格需要
    处理。``depth`` 口径把收窄格与该深度实际扫过的笼外包络逐段对上；
    ``span`` 口径只使用全程两侧最小余量预算，任何超过该预算的向内移动都
    拒绝沿用、要求重新预演。
    """
    require(isinstance(cert, dict) and cert.get('version') == BASIS_VERSION,
            'GEOMETRY_BASIS_SCOPE', detail='UNKNOWN_BASIS_VERSION', basis=basis_id)
    require(number(cert.get('start')) == number(start) and
            number(cert.get('end')) == number(stop),
            'GEOMETRY_BASIS_SCOPE', field='start_end', basis=basis_id,
            expected=[cert.get('start'), cert.get('end')], actual=[start, stop])
    require(number(cert.get('minimum_gap')) == number(minimum),
            'GEOMETRY_BASIS_SCOPE', field='minimum_gap', basis=basis_id)
    require(cert.get('cage_rows') == _canonical_rows(rows),
            'GEOMETRY_BASIS_SCOPE', field='cage_geometry', basis=basis_id)
    caliber = cert['caliber']
    require(caliber in CALIBERS, 'GEOMETRY_BASIS_SCOPE', field='caliber', basis=basis_id)

    changes = _wall_diff(cert.get('wall', []), trench['profile'])
    covered = _covered_intervals(cert)
    relevant = _relevant(changes, covered)
    report = dict(status='REUSED', caliber=caliber, basis=basis_id,
                  pair_checks=0, local_checks=0, rechecked=[], changed_cells=[])

    for x, y, old_l, old_r, new_l, new_r in relevant:
        report['changed_cells'].append([x, y, str(new_l), str(new_r)])
        if caliber == 'span':
            margin_l = number(cert['span']['left_min']) - number(cert['minimum_gap'])
            margin_r = number(cert['span']['right_min']) - number(cert['minimum_gap'])
            for side, old_v, new_v, margin in (
                    ('left', old_l, new_l, margin_l), ('right', old_r, new_r, margin_r)):
                inward = (new_v - old_v) if side == 'left' else (old_v - new_v)
                if inward > 0:
                    require(inward <= margin, 'GEOMETRY_BASIS_STALE', caliber='span',
                            basis=basis_id, rehearse_required=True, interval=[x, y],
                            side=side, movement=str(inward), margin=str(margin),
                            old_bound=str(old_v), new_bound=str(new_v))
            if meter is not None:
                meter.local_checks += 1
            report['rechecked'].append(dict(interval=[x, y], kind='span-budget'))
            continue

        # depth 口径：把每个变化格按笼外包络断点细分，逐段用当前有效壁线核两侧。
        bands = _envelope_breaks(rows, start, stop, x, y)
        for z0, z1 in zip(bands, bands[1:]):
            width = _envelope_width(rows, z0, z1, start, stop)
            lg, rg = _gap_pair(width, new_l, new_r)
            if meter is not None:
                meter.local_checks += 1
            seg_a, seg_b = x, y
            for a, b, _, _, _, _, _ in trench['profile']:
                if number(a) <= z0 < number(b):
                    seg_a, seg_b = number(a), number(b)
                    break
            for side, gap in (('left', lg), ('right', rg)):
                report['rechecked'].append(dict(interval=[seg_a, seg_b], band=[z0, z1],
                                                side=side, gap=str(gap), width=str(width)))
                require(gap >= minimum, 'CLEARANCE', interval=[seg_a, seg_b], side=side,
                        gap=gap, caliber='depth', basis=basis_id, rehearse_required=True,
                        changed_interval=[x, y])
    report['local_checks'] = meter.local_checks if meter is not None else len(report['rechecked'])
    return report
