import unittest
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

from wallbook import evidence, store
from wallbook.fixtures import Shift
from wallbook.values import number


def open_bucket_trench(s, name, source, low, high):
    """长 1000 mm、净宽 1000 mm、深 500 mm 的无笼空槽，启用接收桶记账。"""
    s.submit('trench.open', name, depth=500, layer_size=500, length=1000, buckets=True)
    s.submit('trench.excavate', name, layer=1, start=0, end=500, left=-500, right=500)
    result = s.submit('trench.initial-liquid', name, amount=510, source=source, low=low, high=high)
    return result


class EvidenceMathTests(unittest.TestCase):
    def test_box_bounds_and_joint_mixture_upper(self):
        variables = ['jia', 'yi']
        sources = {'jia': (F(1), F(2)), 'yi': (F(6), F(7))}
        self.assertTrue(evidence.feasible(
            evidence.concentration_system(variables, sources, []), variables))
        self.assertEqual(evidence.admissible_upper([['jia', F(1)]], sources, [], variables), 2)
        self.assertEqual(evidence.admissible_upper([['yi', F(1)]], sources, [], variables), 7)
        # 无共同证据时等份混合上界 4.5 确实可达（甲=2、乙=7）。
        self.assertEqual(
            evidence.admissible_upper([['jia', F(1, 2)], ['yi', F(1, 2)]], sources, [], variables),
            F(9, 2))

    def test_joint_report_pins_real_mixture_upper_to_four(self):
        variables = ['jia', 'yi']
        sources = {'jia': (F(1), F(2)), 'yi': (F(6), F(7))}
        report = dict(low=F(4), high=F(4),
                      composition=[['jia', F(1, 2)], ['yi', F(1, 2)]])
        system = evidence.concentration_system(variables, sources, [report])
        self.assertTrue(evidence.feasible(system, variables))
        # 联立后等份混合的真实上界是 4，不能把 2 和 7 拼成 4.5。
        self.assertEqual(
            evidence.admissible_upper([['jia', F(1, 2)], ['yi', F(1, 2)]],
                                      sources, [report], variables), 4)
        self.assertEqual(evidence.admissible_upper([['jia', F(1)]], sources, [report], variables), 2)
        self.assertEqual(evidence.admissible_upper([['yi', F(1)]], sources, [report], variables), 7)

    def test_late_report_tightens_and_conflicting_report_is_infeasible(self):
        variables = ['jia', 'yi']
        sources = {'jia': (F(1), F(2)), 'yi': (F(6), F(7))}
        mix = dict(low=F(4), high=F(4),
                   composition=[['jia', F(1, 2)], ['yi', F(1, 2)]])
        jia_two = dict(low=F(2), high=F(2), composition=[['jia', F(1)]])
        self.assertTrue(evidence.feasible(
            evidence.concentration_system(variables, sources, [mix, jia_two]), variables))
        self.assertEqual(
            evidence.admissible_upper([['yi', F(1)]], sources, [mix, jia_two], variables), 6)
        yi_seven = dict(low=F(7), high=F(7), composition=[['yi', F(1)]])
        self.assertFalse(evidence.feasible(
            evidence.concentration_system(variables, sources, [mix, jia_two, yi_seven]), variables))


class ReclaimBucketTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'ledger.sqlite'
        self.book = store.Book(self.path)
        self.addCleanup(lambda: self.book.db.close())
        self.book.init()

    def entities(self, case, kind):
        return self.book.show(case)[kind]

    def test_full_bucket_lab_load_reopen_and_collapse_story(self):
        s = Shift(self.book, 'reclaim')
        spill_a = open_bucket_trench(s, 'A', 'src-jia', 1, 2)
        spill_b = open_bucket_trench(s, 'B', 'src-yi', 6, 7)
        self.assertEqual((spill_a['liquid'], spill_a['overflow']), (500, 10))
        self.assertEqual((spill_b['liquid'], spill_b['overflow']), (500, 10))
        bucket_a = self.entities('reclaim', 'bucket')[spill_a['physical_id']]
        bucket_b = self.entities('reclaim', 'bucket')[spill_b['physical_id']]
        self.assertEqual((bucket_a['kind'], bucket_a['amount'], bucket_a['remaining']),
                         ('raw', 10, 10))
        self.assertEqual([[n, number(v)] for n, v in bucket_a['composition']], [['src-jia', F(1)]])
        self.assertEqual([[n, number(v)] for n, v in bucket_b['composition']], [['src-yi', F(1)]])
        trench = self.entities('reclaim', 'trench')['A']
        self.assertEqual([[n, number(v)] for n, v in trench['blend']], [['src-jia', 500]])

        # 化验员从两只原始桶各取等体积样，配混合样，报告浓度恰为 4。
        report = s.submit('reclaim.sample', 'lab-1', low=4, high=4, parts=[
            dict(bucket=bucket_a['name'], amount=5),
            dict(bucket=bucket_b['name'], amount=5)])
        self.assertEqual([[name, number(share)] for name, share in report['composition']],
                         [['src-jia', F(1, 2)], ['src-yi', F(1, 2)]])
        saved_report = self.entities('reclaim', 'lab-report')[report['physical_id']]
        self.assertEqual([part['bucket'] for part in saved_report['parts']],
                         [bucket_a['name'], bucket_b['name']])

        # 原条件下只报乙桶不能装（乙上界 7 > 接收上限 4）。
        rejected = s.submit('reclaim.load', 'truck-0', 'REJECTED',
                            amount=10, limit=4, buckets=[bucket_b['name']])
        self.assertEqual(rejected['reason'], 'NO_ADMISSIBLE_LOAD')
        self.assertEqual(self.entities('reclaim', 'bucket')[bucket_b['name']]['remaining'], 10)

        # 日常办理原则 mix-first：两桶整桶混合后交出 10 L，混合物裁决上界恰为 4。
        first_action, first_envelope = s.event('reclaim.load', 'truck-1', amount=10, limit=4,
                                               buckets=[bucket_a['name'], bucket_b['name']])
        first = s.book.submit(first_action, first_envelope)
        self.assertEqual(first['status'], 'ACCEPTED')
        s.log.append(first)
        self.assertEqual(first['mode'], 'mixed')
        self.assertEqual(first['amount'], 10)
        self.assertEqual(number(first['concentration_upper']), 4)
        self.assertEqual([[name, number(share)] for name, share in first['composition']],
                         [['src-jia', F(1, 2)], ['src-yi', F(1, 2)]])
        self.assertEqual(first['evidence']['reports'], [report['physical_id']])
        self.assertTrue(first['evidence']['sources'])

        buckets = self.entities('reclaim', 'bucket')
        mixed_name = first['mixed_bucket']
        mixed = buckets[mixed_name]
        self.assertEqual(mixed['kind'], 'mixed')
        self.assertEqual((mixed['amount'], mixed['remaining']), (20, 10))
        self.assertEqual(mixed['merged_from'], [bucket_a['name'], bucket_b['name']])
        # 原桶已并入混合物，账上再也挑不出某一只原桶的液体。
        self.assertEqual(buckets[bucket_a['name']]['remaining'], 0)
        self.assertEqual(buckets[bucket_b['name']]['remaining'], 0)
        self.assertEqual(buckets[bucket_a['name']]['merged_into'], mixed_name)
        shipment = self.entities('reclaim', 'shipment')[first['physical_id']]
        self.assertEqual(shipment['concentration_upper'], 4)
        self.assertEqual(self.book.audit('reclaim')['status'], 'ACCEPTED')

        # 车走以后重开账簿，迟到的原甲桶样实测 2 仍可入账（检验的是当初所取液体）。
        self.book.reopen()
        late = s.submit('reclaim.sample', 'lab-2', low=2, high=2, parts=[
            dict(bucket=bucket_a['name'], amount=3)])
        self.assertEqual(late['status'], 'ACCEPTED')
        sources = self.entities('reclaim', 'source')
        # 来源表保留原始申报区间；收紧来自联立证据而非改写申报。
        self.assertEqual((number(sources['src-jia']['low']), number(sources['src-jia']['high'])),
                         (F(1), F(2)))
        self.assertEqual((number(sources['src-yi']['low']), number(sources['src-yi']['high'])),
                         (F(6), F(7)))
        # 共同证据下：甲恰为 2，乙随之收紧到恰为 6。
        live = self.book.show('reclaim')
        report_items = list(live['lab-report'].values())
        ranges = {name: (number(item['low']), number(item['high'])) for name, item in sources.items()}
        report_rows = [dict(low=number(r['low']), high=number(r['high']),
                            composition=[[n, number(v)] for n, v in r['composition']])
                       for r in report_items]
        variables = sorted(ranges)
        self.assertEqual(evidence.admissible_lower([['src-jia', F(1)]], ranges, report_rows, variables), 2)
        self.assertEqual(evidence.admissible_upper([['src-jia', F(1)]], ranges, report_rows, variables), 2)
        self.assertEqual(evidence.admissible_lower([['src-yi', F(1)]], ranges, report_rows, variables), 6)
        self.assertEqual(evidence.admissible_upper([['src-yi', F(1)]], ranges, report_rows, variables), 6)

        # 同条件第二辆车取走混合桶剩余 10 L；共同证据收紧后混合物上界仍是 4。
        second = s.submit('reclaim.load', 'truck-2', amount=10, limit=4, buckets=[mixed_name])
        self.assertEqual(second['mode'], 'single')
        self.assertEqual(second['concentration_upper'], 4)
        self.assertEqual(self.entities('reclaim', 'bucket')[mixed_name]['remaining'], 0)

        # 再报原乙桶恰为 7 与已收证据冲突，拒收；库存与回执原样。
        conflict = s.submit('reclaim.sample', 'lab-3', 'REJECTED', low=7, high=7, parts=[
            dict(bucket=bucket_b['name'], amount=2)])
        self.assertEqual(conflict['reason'], 'EVIDENCE_CONFLICT')
        self.assertNotIn('lab-3', [x for x in self.entities('reclaim', 'lab-report')])
        self.assertEqual(self.entities('reclaim', 'bucket')[mixed_name]['remaining'], 0)

        # 重发第一车报送：取回原回执，不重扣库存，迟到化验不改写该回执。
        replay = self.book.submit(first_action, dict(first_envelope))
        self.assertEqual(replay, first)
        self.assertEqual(replay['evidence'], first['evidence'])
        self.assertEqual(replay['evidence']['reports'], [report['physical_id']])
        self.assertEqual(len(self.entities('reclaim', 'shipment')), 2)

        # 甲槽仍满 500 L 时整层坍落，净宽 1000 -> 980 mm，无补液另记一只 10 L 原始桶。
        collapse = s.submit('trench.collapse', 'A', start=0, end=500,
                            left=-500, right=500, inner_left=-490, inner_right=490)
        self.assertEqual(collapse['liquid'], 490)
        self.assertEqual(collapse['overflow'], 20)
        new_bucket = self.entities('reclaim', 'bucket')[collapse['physical_id']]
        self.assertEqual((new_bucket['kind'], new_bucket['amount'], new_bucket['remaining']),
                         ('raw', 10, 10))
        self.assertEqual(new_bucket['trench'], 'A')
        self.assertEqual([[n, number(v)] for n, v in new_bucket['composition']], [['src-jia', F(1)]])
        self.assertEqual(
            [[n, number(v)] for n, v in self.entities('reclaim', 'trench')['A']['blend']],
            [['src-jia', 490]])
        # 先前车次回执与库存仍对得上。
        self.assertEqual(len(self.entities('reclaim', 'shipment')), 2)
        self.assertEqual(self.book.audit('reclaim')['status'], 'ACCEPTED')

    def test_single_bucket_delivery_keeps_other_bucket_separable(self):
        s = Shift(self.book, 'separable')
        spill_a = open_bucket_trench(s, 'A', 'src-jia', 1, 2)
        spill_b = open_bucket_trench(s, 'B', 'src-yi', 6, 7)
        bucket_a = self.entities('separable', 'bucket')[spill_a['physical_id']]
        bucket_b = self.entities('separable', 'bucket')[spill_b['physical_id']]
        # 只申请甲桶：甲上界 2 <= 4，单桶提取，乙整桶保留且仍可单独处置。
        first = s.submit('reclaim.load', 'truck-1', amount=10, limit=4,
                         buckets=[bucket_a['name']])
        self.assertEqual(first['mode'], 'single')
        self.assertEqual(first['concentration_upper'], 2)
        self.assertIsNone(first['mixed_bucket'])
        self.assertEqual(self.entities('separable', 'bucket')[bucket_a['name']]['remaining'], 0)
        self.assertEqual(self.entities('separable', 'bucket')[bucket_b['name']]['remaining'], 10)
        # 原条件下第二辆车不能来提乙。
        refused = s.submit('reclaim.load', 'truck-2', 'REJECTED', amount=10, limit=4,
                           buckets=[bucket_b['name']])
        self.assertEqual(refused['reason'], 'NO_ADMISSIBLE_LOAD')
        self.assertEqual(self.entities('separable', 'bucket')[bucket_b['name']]['remaining'], 10)
        self.assertEqual(self.book.audit('separable')['status'], 'ACCEPTED')

    def test_mixed_bucket_cannot_be_sampled_as_raw_and_old_trench_has_no_buckets(self):
        s = Shift(self.book, 'reclaim-2')
        spill_a = open_bucket_trench(s, 'A', 'src-jia', 1, 2)
        spill_b = open_bucket_trench(s, 'B', 'src-yi', 6, 7)
        ba = self.entities('reclaim-2', 'bucket')[spill_a['physical_id']]['name']
        bb = self.entities('reclaim-2', 'bucket')[spill_b['physical_id']]['name']
        loaded = s.submit('reclaim.load', 'truck-1', amount=10, limit=7, buckets=[ba, bb])
        mixed = loaded['mixed_bucket']
        refused = s.submit('reclaim.sample', 'lab-x', 'REJECTED', low=4, high=4,
                           parts=[dict(bucket=mixed, amount=2)])
        self.assertEqual(refused['reason'], 'MIXED_BUCKET_SAMPLE')

        # 未启用接收桶的旧槽道：溢流照常累计，但不产生任何具来源桶库存。
        s.submit('trench.open', 'old', depth=500, layer_size=500, length=1000)
        s.submit('trench.excavate', 'old', layer=1, start=0, end=500, left=-500, right=500)
        legacy = s.submit('trench.initial-liquid', 'old', amount=510)
        self.assertEqual(legacy['overflow'], 10)
        view = self.book.show('reclaim-2')
        self.assertTrue(all(item['trench'] != 'old' for item in view['bucket'].values()))
        self.assertEqual(self.book.audit('reclaim-2')['status'], 'ACCEPTED')

    def test_source_ranges_must_stay_compatible(self):
        s = Shift(self.book, 'ranges')
        s.submit('trench.open', 'A', depth=500, layer_size=500, length=1000, buckets=True)
        s.submit('trench.excavate', 'A', layer=1, start=0, end=500, left=-500, right=500)
        s.submit('trench.initial-liquid', 'A', amount=10, source='src', low=1, high=3)
        # 同一来源后来给出不相容区间，整笔拒收且槽内液体不动。
        clash = s.submit('trench.liquid', 'A', 'REJECTED', direction='add', amount=1,
                         source='src', low=4, high=5)
        self.assertEqual(clash['reason'], 'SOURCE_RANGE_CONFLICT')
        source = self.entities('ranges', 'source')['src']
        self.assertEqual((number(source['low']), number(source['high'])), (1, 3))

    def test_drain_scales_blend_and_spill_keeps_mixture_ratio(self):
        s = Shift(self.book, 'blend')
        s.submit('trench.open', 'A', depth=1000, layer_size=500, length=1000, buckets=True)
        for i, (a, b) in enumerate([(0, 500), (500, 1000)]):
            s.submit('trench.excavate', 'A', layer=i + 1, start=a, end=b, left=-500, right=500)
        s.submit('trench.initial-liquid', 'A', amount=400, source='j', low=1, high=2)
        s.submit('trench.liquid', 'A', direction='add', amount=600, source='y', low=6, high=7)
        # 实排四分之一：余液 750 L，来源比例 40/60 保留为 300/450。
        s.submit('trench.liquid', 'A', direction='drain', amount=250)
        trench = self.entities('blend', 'trench')['A']
        blend = {n: number(v) for n, v in trench['blend']}
        self.assertEqual((number(trench['liquid']), blend), (750, {'j': F(300), 'y': F(450)}))
        # 再补 350 L 第三来源：槽容 1000，实际挤出 100 L，桶沿用排出前混合比例。
        s.submit('trench.liquid', 'A', direction='add', amount=350, source='k', low=3, high=5)
        trench = self.entities('blend', 'trench')['A']
        self.assertEqual(number(trench['liquid']), 1000)
        self.assertEqual(number(trench['overflow']), 100)
        self.assertEqual(sum((number(v) for _, v in trench['blend']), F(0)), 1000)
        bucket = next(iter(self.entities('blend', 'bucket').values()))
        self.assertEqual(number(bucket['amount']), 100)
        self.assertEqual(sum((number(v) for _, v in bucket['composition']), F(0)), 1)
        # 液量守恒：槽内 + 实排 + 溢流 = 400 + 600 + 350。
        self.assertEqual(number(trench['liquid']) + number(trench['drained'])
                         + number(trench['overflow']), 1350)
        self.assertEqual(self.book.audit('blend')['status'], 'ACCEPTED')
