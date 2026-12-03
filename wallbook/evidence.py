"""联立浓度证据的可行性裁决。

同一具名来源在案内始终是同一份未知浓度。期初液、补液带来的浓度区间和
化验报告给出的（混合）浓度区间都被写成对未知来源浓度的线性不等式组，
用精确有理数 Fourier–Motzkin 消元判断：

* 加入新证据后是否还存在相容的来源浓度（否则报告必须拒收）；
* 一份给定来源配比的泥浆在所有相容情况下的浓度上界（装车裁决）。

例如甲∈[1,2]、乙∈[6,7] 且等份混合样浓度恰为 4 时，混合物真实上界是 4；
不能把两个分别可达的上界 2 和 7 拼成 4.5——那要求甲=2、乙=7，
与甲+乙=8 的共同证据冲突。
"""
from fractions import Fraction
from math import gcd, lcm

from .values import require


def _normalize(row):
    coeffs, bound = row
    # 先放大成整数行，Fraction 之间不能直接做整数 gcd。
    denominator = lcm(1, bound.denominator, *(value.denominator for value in coeffs))
    coeffs = tuple(int(value * denominator) for value in coeffs)
    bound = int(bound * denominator)
    scale = abs(bound)
    for value in coeffs:
        if value:
            scale = gcd(scale, abs(value)) if scale else abs(value)
    if scale:
        coeffs = tuple(v // scale for v in coeffs)
        bound //= scale
    # 注意：零右端行不能做符号翻转——目标行 t-w·x<=0 与反向行 w·x-t<=0
    # 语义相反，翻转会把求上界变成求下界。
    return coeffs, bound


def _eliminate(rows, index):
    kept, positives, negatives = [], [], []
    for row in rows:
        coefficient = row[0][index]
        if coefficient > 0:
            positives.append(row)
        elif coefficient < 0:
            negatives.append(row)
        else:
            kept.append(row)
    for upper in positives:                      # a*x <= u, a > 0
        for lower in negatives:                  # b*x <= l, b < 0（同一 <= 形式）
            a, u = upper[0][index], upper[1]
            b, l = lower[0][index], lower[1]
            # |b|*(a·x<=u) 与 a*(b·x<=l) 相加，x 项抵消，右端直接相加。
            factor = Fraction(abs(a) * abs(b))
            coeffs = tuple(Fraction(abs(b)) * c1 + Fraction(a) * c2
                           for c1, c2 in zip(upper[0], lower[0]))
            bound = Fraction(abs(b)) * u + Fraction(a) * l
            kept.append(_normalize((coeffs, bound / factor)))
    return list({row for row in kept})


def feasible(rows, variables):
    """rows 为 (系数元组, 右端)，含义 coeffs · variables <= bound。"""
    system = [_normalize(row) for row in rows]
    for index in range(len(variables)):
        if any(row[0][index] for row in system):
            system = _eliminate(system, index)
        if any(not any(row[0]) and row[1] < 0 for row in system):
            return False
    return not any(not any(row[0]) and row[1] < 0 for row in system)


def maximum(weight, rows, variables):
    """max  weight · variables  在 rows 约束下的精确上界。

    把 t = weight · variables 作为新变量并入系统并消去全部来源变量，
    剩下的常数行直接给出 t 的闭区间。调用前须先确认系统可行。
    """
    system = [_normalize((tuple(Fraction(v) for v in coeffs) + (Fraction(),), bound))
              for coeffs, bound in rows]
    # t - weight·x <= 0，即 t 不超过加权和；消元后 t 系数为正的行给出其上界。
    system.append(_normalize((tuple(-Fraction(v) for v in weight) + (Fraction(1),), Fraction())))
    for index in range(len(variables)):
        if any(row[0][index] for row in system):
            system = _eliminate(system, index)
    # 只剩 t 一列：a*t <= b。a>0 给出上界 b/a，a<0 给出下界。
    # 消元后是整数行，须用 Fraction 除法避免 int/int 退化成 float。
    upper = [Fraction(row[1], row[0][-1]) for row in system
             if not any(row[0][:-1]) and row[0][-1] > 0]
    require(upper, 'UNBOUNDED_EVIDENCE')
    return min(upper)


def concentration_system(variables, sources, reports):
    """把来源区间与已接受的化验报告组装成线性不等式组。

    sources: {来源: (下界, 上界)}；reports: 含 composition/low/high 的报告列表，
    composition 为 [(来源, 配比)]，配比之和为 1。
    """
    position = {name: i for i, name in enumerate(variables)}
    rows = []
    for name, (low, high) in sources.items():
        i = position[name]
        coeffs = [Fraction()] * len(variables)
        coeffs[i] = 1
        rows.append((tuple(coeffs), high))
        rows.append((tuple(-c for c in coeffs), -low))
    for report in reports:
        coeffs = [Fraction()] * len(variables)
        for name, share in report['composition']:
            coeffs[position[name]] += Fraction(share)
        rows.append((tuple(coeffs), report['high']))
        rows.append((tuple(-c for c in coeffs), -report['low']))
    return rows


def admissible_upper(composition, sources, reports, variables=None):
    """给定来源配比的泥浆在当前全部证据下的浓度上界。"""
    if variables is None:
        variables = sorted(sources)
    rows = concentration_system(variables, sources, reports)
    weight = [Fraction()] * len(variables)
    position = {name: i for i, name in enumerate(variables)}
    for name, share in composition:
        weight[position[name]] += Fraction(share)
    return maximum(weight, rows, variables)


def admissible_lower(composition, sources, reports, variables=None):
    """给定来源配比的泥浆在当前全部证据下的浓度下界。"""
    if variables is None:
        variables = sorted(sources)
    rows = concentration_system(variables, sources, reports)
    weight = [Fraction()] * len(variables)
    position = {name: i for i, name in enumerate(variables)}
    for name, share in composition:
        weight[position[name]] -= Fraction(share)
    return -maximum(weight, rows, variables)
