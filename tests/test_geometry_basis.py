"""几何依据复用（geometry basis reuse）回归。

覆盖任务要求的四条主线：
1. 6000 mm 标准槽 + 540 mm 组合笼的完整验收账（实降 500、1590 预演 1000、
   排浆 455 后凭原预演被吊钩净载 1597.6 拒绝、补浆 455 后新报送号办成并多
   记 10 L 溢流），以及重开、原回执重送、审计回放与历史查账。
2. [900,1000) 有效左壁事后内移到 -330 的两种证据口径：全程余量担保拒用并
   要求重新预演；分深度担保与实际扫过包络对上 60 mm 后凭原预演办成。
3. 同一初态改成 -320 后两种口径都不放行，普通实降报 50 mm 左侧净距不足。
4. 多段、宽度不恒定笼与多断点槽壁的几何工作量计数：初次全配对核定，复用
   零分段两两比较，局部变化只做定点核对。
"""
import copy
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

from wallbook import immersion, store
from wallbook.fixtures import Shift
from wallbook.values import Rejected, number


STANDARD_FIELDS = dict(trench='A', order='A-lower', goal=6000, end=1000, limit=1590)


class GeometryReuseAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / 'accept.sqlite'
        self.book = store.Book(self.path)
        self.addCleanup(lambda: self.book.db.close())
        self.book.init()

    def test_full_acceptance_flow_reopen_replay_and_history(self):
        book = self.book
        s = Shift(book, 'main')
        s.excavation('A')
        s.submit('trench.initial-liquid', 'A', amount=s.get('trench', 'A')['capacity'])
        s.submit('trench.finish', 'A')
        s.build_cage('A-cage')

        first_event = s.event('cage.lower', 'A-cage', trench='A', goal=6000, end=500,
                              limit=1600, order='A-lower')
        first = book.submit(*first_event)
        self.assertEqual((first['position'], first['start_load'], first['end_load'],
                           first['spill']), (500, '7988/5', '7938/5', 10))
        self.assertEqual(s.get('trench', 'A')['overflow'], 10)

        plan_event = s.event('plan', 'A-cage', action='cage.lower',
                             input=dict(STANDARD_FIELDS, geometry_reuse='depth'))
        plan = book.submit(*plan_event)
        self.assertEqual(plan['status'], 'ACCEPTED')
        # 预演时笼位 500，起点湿钢 10 L：1597.6-10=1587.6 kg。
        self.assertEqual(plan['forecast']['start_load'], '7938/5')
        self.assertEqual(number(plan['forecast']['start_load']), number('1587.6'))
        self.assertEqual((plan['forecast']['position'], plan['forecast']['spill']),
                         (1000, 10))
        self.assertEqual(plan['forecast']['geometry']['status'], 'FULL')
        self.assertEqual(plan['forecast']['geometry']['pair_checks'], 2)
        cert = plan['geometry']
        self.assertEqual(cert['caliber'], 'depth')
        self.assertEqual((cert['start'], cert['end']), (500, 1000))
        self.assertEqual(cert['span'], {'left_min': '55', 'right_min': '55'})
        self.assertEqual(len(cert['wall']), 12)

        drain_event = s.event('trench.liquid', 'A', direction='drain', amount=455)
        drain = book.submit(*drain_event)
        self.assertEqual((drain['liquid'], drain['drained']), (4995, 455))
        # 液面约 510.99 mm，起点钢材（最深到 500）全部露出。
        self.assertGreater(number(s.get('trench', 'A')['surface']), 500)

        book.reopen()
        reject_event = s.event('cage.lower', 'A-cage', plan=plan['physical_id'],
                               geometry_reuse='depth', **STANDARD_FIELDS)
        rejected = book.submit(*reject_event)
        self.assertEqual(rejected['status'], 'REJECTED')
        self.assertEqual(rejected['reason'], 'HOOK_LOAD')
        self.assertEqual(number(rejected['load']), number('1597.6'))
        self.assertEqual(rejected['limit'], 1590)
        # 几何依据仍被核定可用，拒绝只来自当前账的吊钩净载。
        self.assertEqual(rejected['geometry']['status'], 'REUSED')
        self.assertEqual(rejected['geometry']['pair_checks'], 0)
        self.assertEqual(rejected['geometry']['changed_cells'], [])
        # 查账仍是 500 mm；排浆有效；拒绝没有新增下笼段或溢流。
        self.assertEqual(s.get('cage', 'A-cage')['position'], 500)
        trench = s.get('trench', 'A')
        self.assertEqual((trench['liquid'], trench['overflow']), (4995, 10))
        self.assertEqual(s.get('lower-order', 'A-lower')['segments'],
                         [first['physical_id']])

        # 审计式重放：从排浆截止的持久快照重建实体，重放被拒报送得到同一决定。
        cut = (drain_event[1]['minute'], drain_event[1]['sequence'])
        entities = copy.deepcopy(book._snapshot('main', cut))
        with self.assertRaises(Rejected) as caught:
            store.execute(entities, reject_event[0], dict(reject_event[1]))
        self.assertEqual(caught.exception.reason, 'HOOK_LOAD')
        self.assertEqual(number(caught.exception.details['load']), number('1597.6'))
        self.assertEqual(caught.exception.details['geometry']['status'], 'REUSED')

        add_event = s.event('trench.liquid', 'A', direction='add', amount=455)
        added = book.submit(*add_event)
        self.assertEqual(added['liquid'], 5450)

        ok_event = s.event('cage.lower', 'A-cage', plan=plan['physical_id'],
                           geometry_reuse='depth', **STANDARD_FIELDS)
        ok = book.submit(*ok_event)
        self.assertEqual(ok['status'], 'ACCEPTED')
        self.assertEqual((ok['position'], ok['start_load'], ok['spill']),
                         (1000, '7938/5', 10))
        self.assertEqual(ok['geometry']['status'], 'REUSED')
        self.assertEqual(ok['geometry']['pair_checks'], 0)
        trench = s.get('trench', 'A')
        self.assertEqual((s.get('cage', 'A-cage')['position'], trench['overflow'],
                         trench['liquid']), (1000, 20, 5440))

        # 重开账簿后用原报送号重送，拿回原回执，不依赖任何进程内缓存。
        book.reopen()
        self.assertEqual(book.submit(*reject_event), rejected)
        self.assertEqual(book.submit(*ok_event), ok)

        audit = book.audit('main')
        self.assertEqual(audit['status'], 'ACCEPTED')
        receipts = audit['receipts']
        plan_saved = next(r for r in receipts if r.get('physical_id') == plan['physical_id'])
        self.assertEqual(plan_saved['forecast']['start_load'], '7938/5')
        self.assertEqual(plan_saved['forecast']['geometry']['pair_checks'], 2)
        self.assertEqual(plan_saved['geometry']['caliber'], 'depth')
        first_saved = next(r for r in receipts if r.get('physical_id') == first['physical_id'])
        self.assertEqual((first_saved['position'], first_saved['spill']), (500, 10))
        rejected_saved = next(r for r in receipts
                              if r.get('physical_id') == rejected['physical_id'])
        self.assertEqual((rejected_saved['status'], rejected_saved['reason']),
                         ('REJECTED', 'HOOK_LOAD'))
        self.assertEqual(rejected_saved['geometry']['status'], 'REUSED')
        ok_saved = next(r for r in receipts if r.get('physical_id') == ok['physical_id'])
        self.assertEqual((ok_saved['position'], ok_saved['spill'],
                          ok_saved['geometry']['status']), (1000, 10, 'REUSED'))

        # 原预演预测在预演当时的历史账况中可查回。
        historical = book.show('main', cutoff=(plan_event[1]['minute'],
                                              plan_event[1]['sequence']))
        self.assertEqual(historical['plan'][plan['physical_id']]['forecast']['position'], 1000)
        self.assertEqual(historical['plan'][plan['physical_id']]['geometry']['caliber'], 'depth')

    def test_cannot_borrow_basis_across_committed_cage_position_change(self):
        book = self.book
        s = Shift(book, 'cross')
        s.excavation('A')
        s.submit('trench.initial-liquid', 'A', amount=s.get('trench', 'A')['capacity'])
        s.submit('trench.finish', 'A')
        s.build_cage('A-cage')
        s.submit('cage.lower', 'A-cage', trench='A', goal=6000, end=500,
                 limit=1600, order='A-lower')
        plan_event = s.event('plan', 'A-cage', action='cage.lower',
                             input=dict(STANDARD_FIELDS, geometry_reuse='depth'))
        plan = book.submit(*plan_event)
        self.assertEqual(plan['status'], 'ACCEPTED')
        # 预演之后另走一笔已提交实降，把笼位从 500 移到 600。
        moved = s.submit('cage.lower', 'A-cage', trench='A', goal=6000, end=600,
                         limit=1600, order='A-lower')
        self.assertEqual(moved['position'], 600)
        # 再拿 500→1000 的原预演报实降：起止笼位范围已不一致，依据不得借用。
        refused = book.submit(*s.event('cage.lower', 'A-cage', plan=plan['physical_id'],
                                        geometry_reuse='depth', **STANDARD_FIELDS))
        self.assertEqual(refused['status'], 'REJECTED')
        self.assertEqual(refused['reason'], 'GEOMETRY_BASIS_SCOPE')
        self.assertEqual(refused['field'], 'start_end')
        self.assertEqual(refused['geometry_reuse'], 'REFUSED')
        self.assertEqual(s.get('cage', 'A-cage')['position'], 600)
        self.assertEqual(book.audit('cross')['status'], 'ACCEPTED')


class CaliberScenarioTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _ledger_with_widened_narrow_band(self, case, caliber):
        book = store.Book(Path(self._tmp.name) / f'{case}.sqlite')
        self.addCleanup(lambda: book.db.close())
        book.init()
        s = Shift(book, case)
        s.excavation('A')
        s.submit('trench.initial-liquid', 'A', amount=s.get('trench', 'A')['capacity'])
        s.submit('trench.finish', 'A')
        s.build_cage('A-cage')
        s.submit('cage.lower', 'A-cage', trench='A', goal=6000, end=500,
                 limit=1600, order='A-lower')
        # 预演前把 [900,1000) 左壁外扩到 -375，其余有效壁线如常 ±325。
        s.submit('trench.widen', 'A', start=900, end=1000, left=-375, right=325)
        plan_event = s.event('plan', 'A-cage', action='cage.lower',
                            input=dict(STANDARD_FIELDS, geometry_reuse=caliber))
        plan = book.submit(*plan_event)
        self.assertEqual(plan['status'], 'ACCEPTED')
        # 具名坍落：该小段有效左壁内移到 -330，右壁仍 +325（外壁仍 -375）。
        fall = s.submit('trench.collapse', 'A', start=900, end=1000, left=-375, right=325,
                        inner_left=-330, inner_right=325)
        self.assertEqual(fall['status'], 'ACCEPTED')
        return book, s, plan

    def _reuse(self, s, book, plan, caliber):
        event = s.event('cage.lower', 'A-cage', plan=plan['physical_id'],
                        geometry_reuse=caliber, **STANDARD_FIELDS)
        return book.submit(*event)

    def test_span_guarantee_refuses_local_45mm_narrowing_and_requires_replan(self):
        book, s, plan = self._ledger_with_widened_narrow_band('span330', 'span')
        refused = self._reuse(s, book, plan, 'span')
        self.assertEqual(refused['status'], 'REJECTED')
        self.assertEqual(refused['reason'], 'GEOMETRY_BASIS_STALE')
        self.assertTrue(refused['rehearse_required'])
        self.assertEqual(refused['interval'], [900, 1000])
        self.assertEqual(refused['side'], 'left')
        self.assertEqual(number(refused['movement']), 45)
        # 其余深度左侧最小净距只有 55，相对 55 限值的全程余量为 0。
        self.assertEqual(number(refused['margin']), 0)
        self.assertEqual(s.get('cage', 'A-cage')['position'], 500)

        # 重新预演（按当前坍落后几何完整核定）后才能凭新预演办理。
        replan_event = s.event('plan', 'A-cage', action='cage.lower',
                               input=dict(STANDARD_FIELDS, geometry_reuse='depth'))
        replan = book.submit(*replan_event)
        self.assertEqual(replan['status'], 'ACCEPTED')
        self.assertEqual(replan['forecast']['geometry']['pair_checks'], 3)
        done = self._reuse(s, book, replan, 'depth')
        self.assertEqual(done['status'], 'ACCEPTED')
        self.assertEqual((done['position'], done['geometry']['status']), (1000, 'REUSED'))
        self.assertEqual(done['geometry']['pair_checks'], 0)
        self.assertEqual(book.audit('span330')['status'], 'ACCEPTED')

    def test_depth_guarantee_matches_swept_envelope_and_passes_60mm(self):
        book, s, plan = self._ledger_with_widened_narrow_band('depth330', 'depth')
        done = self._reuse(s, book, plan, 'depth')
        self.assertEqual(done['status'], 'ACCEPTED')
        self.assertEqual(done['position'], 1000)
        self.assertEqual(done['geometry']['pair_checks'], 0)
        left = [row for row in done['geometry']['rechecked']
                if row['side'] == 'left' and row['interval'] == [900, 1000]]
        self.assertEqual(len(left), 1)
        self.assertEqual(number(left[0]['gap']), 60)
        self.assertEqual(number(left[0]['width']), 540)
        right = [row for row in done['geometry']['rechecked'] if row['side'] == 'right']
        self.assertTrue(any(number(row['gap']) == 55 for row in right))
        self.assertEqual(book.audit('depth330')['status'], 'ACCEPTED')

    def test_minus_320_blocks_every_basis_and_plain_lower_reports_50(self):
        book = store.Book(Path(self._tmp.name) / 'c320.sqlite')
        self.addCleanup(lambda: book.db.close())
        book.init()
        s = Shift(book, 'c320')
        s.excavation('A')
        s.submit('trench.initial-liquid', 'A', amount=s.get('trench', 'A')['capacity'])
        s.submit('trench.finish', 'A')
        s.build_cage('A-cage')
        first_lower = s.submit('cage.lower', 'A-cage', trench='A', goal=6000, end=500,
                               limit=1600, order='A-lower')
        s.submit('trench.widen', 'A', start=900, end=1000, left=-375, right=325)
        plans = {}
        for caliber in ('depth', 'span'):
            event = s.event('plan', 'A-cage', action='cage.lower',
                            input=dict(STANDARD_FIELDS, geometry_reuse=caliber))
            plans[caliber] = book.submit(*event)
        s.submit('trench.collapse', 'A', start=900, end=1000, left=-375, right=325,
                 inner_left=-320, inner_right=325)

        depth_refused = self._reuse(s, book, plans['depth'], 'depth')
        self.assertEqual(depth_refused['status'], 'REJECTED')
        self.assertEqual(depth_refused['reason'], 'CLEARANCE')
        self.assertEqual((depth_refused['interval'], depth_refused['side'],
                          number(depth_refused['gap'])), ([900, 1000], 'left', 50))
        self.assertTrue(depth_refused['rehearse_required'])

        span_refused = self._reuse(s, book, plans['span'], 'span')
        self.assertEqual(span_refused['status'], 'REJECTED')
        self.assertEqual(span_refused['reason'], 'GEOMETRY_BASIS_STALE')
        self.assertTrue(span_refused['rehearse_required'])

        plain = s.submit('cage.lower', 'A-cage', 'REJECTED', trench='A', order='A-lower',
                         goal=6000, end=1000, limit=1590)
        self.assertEqual(plain['reason'], 'CLEARANCE')
        self.assertEqual((plain['interval'], plain['side'], number(plain['gap'])),
                         ([900, 1000], 'left', 50))
        # 所有被拒实降都没有移动笼位或新增下笼工单段。
        self.assertEqual(s.get('cage', 'A-cage')['position'], 500)
        self.assertEqual(s.get('lower-order', 'A-lower')['segments'],
                         [first_lower['physical_id']])
        self.assertEqual(book.audit('c320')['status'], 'ACCEPTED')


class ImmersionWorkloadTests(unittest.TestCase):
    """直接在 immersion 层核对几何工作量与增量口径。"""

    def test_caliber_option_normalization(self):
        self.assertIsNone(immersion.caliber_of(None))
        self.assertIsNone(immersion.caliber_of(False))
        self.assertEqual(immersion.caliber_of(True), 'depth')
        self.assertEqual(immersion.caliber_of('depth'), 'depth')
        self.assertEqual(immersion.caliber_of('span'), 'span')
        with self.assertRaises(Rejected):
            immersion.caliber_of('coarse')

    STANDARD_ROWS = [
        (0, 2800, F(540), F(1, 50)),
        (2800, 3200, F(540), F(1, 25)),
        (3200, 6000, F(540), F(1, 50)),
    ]

    @staticmethod
    def standard_trench():
        return {'depth': 6000, 'profile': [
            [i * 500, (i + 1) * 500, -325, 325, -325, 325, None] for i in range(12)]}

    def test_55mm_exact_is_accepted_and_basis_records_minima(self):
        trench = self.standard_trench()
        meter = immersion.PairMeter()
        cert = immersion.certify(trench, self.STANDARD_ROWS, 500, 1000, 55, 'depth',
                                 meter=meter)
        self.assertEqual(meter.pairs, 2)
        self.assertTrue(all(number(f['left_gap']) == 55 for f in cert['findings']))
        self.assertEqual(cert['span'], {'left_min': '55', 'right_min': '55'})

    def test_unchanged_reuse_performs_zero_pair_comparisons(self):
        trench = self.standard_trench()
        cert = immersion.certify(trench, self.STANDARD_ROWS, 500, 1000, 55, 'depth')
        meter = immersion.PairMeter()
        report = immersion.reuse_clearance(cert, trench, self.STANDARD_ROWS, 500, 1000,
                                           55, meter=meter)
        self.assertEqual(report['status'], 'REUSED')
        self.assertEqual(report['pair_checks'], 0)
        self.assertEqual(meter.iterations, 0)
        self.assertEqual(meter.pairs, 0)

    def test_safe_changes_do_not_invalidate_basis(self):
        base = self.standard_trench()
        cert_d = immersion.certify(base, self.STANDARD_ROWS, 500, 1000, 55, 'depth')
        cert_s = immersion.certify(base, self.STANDARD_ROWS, 500, 1000, 55, 'span')

        # 补排液不改 profile：同一几何直接沿用。
        for label, mutate, caliber, expect_gap in (
            ('drain-only', lambda p: None, 'depth', None),
            ('unrelated-depth-reshape',
             lambda p: p['profile'].__setitem__(11, [5500, 6000, -400, 325, -400, 325, None]),
             'depth', None),
            ('outward-move-in-sweep',
             lambda p: p['profile'].__setitem__(1, [500, 1000, -375, 325, -375, 325, None]),
             'depth', '105'),
            ('equivalent-extra-segments',
             lambda p: p.__setitem__('profile',
                 [row for row in p['profile'][:1]] +
                 [[500, 700, -325, 325, -325, 325, None],
                  [700, 900, -325, 325, -325, 325, None],
                  [900, 1000, -325, 325, -325, 325, None]] + p['profile'][2:]),
             'depth', None),
            ('outward-move-span',
             lambda p: p['profile'].__setitem__(1, [500, 1000, -375, 325, -375, 325, None]),
             'span', None),
        ):
            with self.subTest(label=label):
                trench = copy.deepcopy(base)
                mutate(trench)
                cert = cert_d if caliber == 'depth' else cert_s
                meter = immersion.PairMeter()
                report = immersion.reuse_clearance(cert, trench, self.STANDARD_ROWS, 500,
                                                   1000, 55, meter=meter)
                self.assertEqual(report['status'], 'REUSED')
                self.assertEqual(meter.pairs, 0)
                if expect_gap is not None:
                    left = [r for r in report['rechecked'] if r['side'] == 'left']
                    self.assertTrue(any(r['gap'] == expect_gap for r in left))

    def test_depth_caliber_local_matching_60_pass_and_50_fail(self):
        trench = {'depth': 6000, 'profile': [
            [0, 500, -325, 325, -325, 325, None],
            [500, 900, -325, 325, -325, 325, None],
            [900, 1000, -375, 325, -375, 325, None],
            *[[i * 500, (i + 1) * 500, -325, 325, -325, 325, None] for i in range(2, 12)]]}
        cert = immersion.certify(trench, self.STANDARD_ROWS, 500, 1000, 55, 'depth')

        narrowed = copy.deepcopy(trench)
        narrowed['profile'][2] = [900, 1000, -375, 325, -330, 325, 'fall-1']
        report = immersion.reuse_clearance(cert, narrowed, self.STANDARD_ROWS, 500, 1000, 55)
        self.assertEqual(report['status'], 'REUSED')
        self.assertEqual(number(next(r for r in report['rechecked']
                                    if r['side'] == 'left')['gap']), 60)

        blocked = copy.deepcopy(trench)
        blocked['profile'][2] = [900, 1000, -375, 325, -320, 325, 'fall-2']
        with self.assertRaises(Rejected) as caught:
            immersion.reuse_clearance(cert, blocked, self.STANDARD_ROWS, 500, 1000, 55)
        self.assertEqual(caught.exception.reason, 'CLEARANCE')
        self.assertEqual((caught.exception.details['interval'],
                           caught.exception.details['side'],
                           number(caught.exception.details['gap'])), ([900, 1000], 'left', 50))
        # 同一段若误用坍落前的外壁 -375 计算，左净距会是 105 而错误放行；
        # 核定与复用 diff 必须读 profile 的有效壁线（第 5、6 列）。
        outer_left_gap = -F(540) / 2 - F(-375)
        effective_left_gap = -F(540) / 2 - F(-320)
        self.assertEqual((outer_left_gap, effective_left_gap), (105, 50))

    def test_scope_change_of_start_position_refused(self):
        trench = self.standard_trench()
        cert = immersion.certify(trench, self.STANDARD_ROWS, 500, 1000, 55, 'depth')
        with self.assertRaises(Rejected) as caught:
            immersion.reuse_clearance(cert, trench, self.STANDARD_ROWS, 600, 1000, 55)
        self.assertEqual(caught.exception.reason, 'GEOMETRY_BASIS_SCOPE')

    def test_rich_multi_segment_cage_and_multi_break_wall_workload(self):
        profile = [
            [0, 500, -400, 400, -400, 400, None],
            [500, 900, -420, 410, -420, 410, None],
            [900, 1000, -380, 400, -380, 400, None],
            [1000, 1500, -400, 400, -400, 400, None],
            [1500, 2300, -430, 420, -430, 420, None],
            [2300, 2500, -410, 430, -410, 430, None],
            [2500, 3000, -400, 400, -400, 400, None],
            [3000, 4000, -420, 420, -420, 420, None],
            [4000, 4500, -400, 400, -400, 400, None],
            [4500, 5500, -440, 440, -440, 440, None],
            [5500, 6000, -400, 400, -400, 400, None],
        ]
        trench = {'depth': 6000, 'profile': profile}
        rows = [
            (0, 800, F(540), F(1, 50)),
            (800, 1600, F(620), F(1, 50)),
            (1600, 2600, F(500), F(1, 50)),
            (2600, 3200, F(560), F(1, 25)),
            (3200, 5600, F(540), F(1, 50)),
        ]
        start, stop, minimum = 300, 2400, 55

        full = immersion.PairMeter()
        immersion.sweep(trench, rows, start, stop, minimum, meter=full)
        # 每个壁段 × 笼段都进入嵌套循环；净距配对数由同一相交判定独立清点。
        oracle = 0
        for a, b, *_ in profile:
            for u, v, *_ in rows:
                lo, hi = start - v, stop - u
                if (lo < b and a < hi) or (a == 0 == hi) or (b == 6000 == lo):
                    oracle += 1
        self.assertEqual(full.iterations, len(profile) * len(rows))
        self.assertEqual(full.pairs, oracle)
        self.assertGreater(full.pairs, 10)

        cert = immersion.certify(trench, rows, start, stop, minimum, 'depth')
        reuse_meter = immersion.PairMeter()
        report = immersion.reuse_clearance(cert, trench, rows, start, stop, minimum,
                                           meter=reuse_meter)
        self.assertEqual(report['status'], 'REUSED')
        self.assertEqual(reuse_meter.pairs, 0)
        self.assertEqual(reuse_meter.iterations, 0)

        # 局部向内变化：复用只定点核对变化格，绝不重扫全部 11×5 配对；
        # 其裁定与对变化后几何的完整扫掠一致。
        changed = copy.deepcopy(trench)
        changed['profile'][2] = [900, 1000, -380, 400, -330, 400, 'fall-rich']
        local_meter = immersion.PairMeter()
        try:
            local_report = immersion.reuse_clearance(cert, changed, rows, start, stop,
                                                     minimum, meter=local_meter)
            reuse_verdict = ('PASS', local_report)
        except Rejected as exc:
            reuse_verdict = ('REJECT', exc)
        self.assertEqual(local_meter.pairs, 0)
        self.assertGreaterEqual(local_meter.local_checks, 1)
        full_after = immersion.PairMeter()
        try:
            immersion.sweep(changed, rows, start, stop, minimum, meter=full_after)
            full_verdict = 'PASS'
        except Rejected as exc:
            full_verdict = ('REJECT', exc)
        if reuse_verdict[0] == 'PASS':
            self.assertEqual(full_verdict, 'PASS')
        else:
            self.assertEqual(full_verdict[0], 'REJECT')
            self.assertEqual(reuse_verdict[1].reason, full_verdict[1].reason)
            self.assertEqual(number(reuse_verdict[1].details['gap']),
                             number(full_verdict[1].details['gap']))


class LedgerWorkloadTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.book = store.Book(Path(self._tmp.name) / 'rich.sqlite')
        self.addCleanup(lambda: self.book.db.close())
        self.book.init()

    def test_ledger_rich_nonconstant_cage_counts_clearance_only(self):
        s = Shift(self.book, 'rich')
        s.excavation('A')
        # 多断点槽壁：在两个非层界位置切出额外有效分段。
        s.submit('trench.widen', 'A', start=900, end=1000, left=-375, right=325)
        s.submit('trench.widen', 'A', start=2300, end=2500, left=-360, right=340)
        # 多段且宽度不恒定的组合笼（合并后 5 个宽度带）。
        s.submit('cage.section', 'rich-lower', length=3000, mass='1200',
                 profile=[[0, 1000, 540, '1/50'], [1000, 2000, 520, '1/50'],
                          [2000, 3000, 500, '1/50']], bottom='lap', top='lap')
        s.submit('cage.section', 'rich-upper', length=3000, mass='1000',
                 profile=[[0, 3000, 540, '1/50']], bottom='lap', top='lap')
        s.submit('cage.join', 'rich-cage', lower='rich-lower', upper='rich-upper', overlap=400)

        plan_event = s.event('plan', 'rich-cage', action='cage.lower', input={
            'trench': 'A', 'order': 'rich-order', 'goal': 6000, 'end': 2000,
            'limit': 100000, 'geometry_reuse': 'depth'})
        plan = self.book.submit(*plan_event)
        self.assertEqual(plan['status'], 'ACCEPTED')
        self.assertGreater(plan['forecast']['geometry']['pair_checks'], 0)
        # 14 个槽壁分段 × 5 个合并笼分段 = 70 次嵌套配对访问。
        self.assertEqual(plan['forecast']['geometry']['pair_iterations'], 14 * 5)

        ok_event = s.event('cage.lower', 'rich-cage', plan=plan['physical_id'],
                           geometry_reuse='depth', trench='A', order='rich-order',
                           goal=6000, end=2000, limit=100000)
        ok = self.book.submit(*ok_event)
        self.assertEqual(ok['status'], 'ACCEPTED')
        self.assertEqual(ok['geometry']['pair_checks'], 0)
        # 湿钢/净容量/溢流计算照常执行（无液账时溢流为 0，结果字段齐全）。
        self.assertIn('end_load', ok)
        self.assertEqual(ok['spill'], 0)
        self.assertEqual(self.book.audit('rich')['status'], 'ACCEPTED')


if __name__ == '__main__':
    unittest.main()
