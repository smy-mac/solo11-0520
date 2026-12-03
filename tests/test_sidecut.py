import unittest

from wallbook import fixtures, store
from wallbook.fixtures import Shift
from wallbook.values import number


class SidecutTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'sidecut.sqlite'
        self.book = store.Book(self.path)
        self.addCleanup(lambda: self.book.db.close())
        self.book.init()

    def ready_joint(self, case, joint='A-N'):
        s = Shift(self.book, case)
        s.ready('A', wall='first')
        s.ready('N', wall='neighbor', datum_depth=-600)
        s.submit('concrete.define-joint', joint, left='A', right='N', start=0, end=6000,
                 datum='training-zero')
        s.submit('concrete.receive', 'mix', amount=12000)
        return s

    def pour_two(self, s):
        pa1 = s.pour('A', '934.5')
        pa2 = s.pour('A', '623')
        pn1 = s.pour('N', '934.5')
        self.assertEqual((pa1['interface'], pa2['interface'], pn1['interface']),
                         (4950, 4250, 4950))
        ma1, ma2 = s.placement('A', 0), s.placement('A', 1)
        mn1 = s.placement('N', 0)
        # Local half-open bands reconstructed from committed placements.
        self.assertEqual((number(ma1['interface']), number(ma2['interface'])), (4950, 4250))
        return pa1, pa2, pn1, ma1, ma2, mn1

    def test_cross_layer_split_and_touching_minute_gap(self):
        s = self.ready_joint('cross')
        pa1, pa2, pn1, ma1, ma2, mn1 = self.pour_two(s)
        band = [4900, 5000]
        # N's whole application segment belongs to its first pour (common [4900,5000)
        # maps to local [5500,5600), inside N's first placement [4950,6000)).
        t0 = ma2['_order'][0]
        s.minute = max(s.minute, mn1['_order'][0] + 60)
        s.witness('wa1', 'A', pa1['physical_id'], [4950, 5000],
                  [ma1['_order'][0], ma1['_order'][0] + 60], wait=0)
        s.witness('wn1', 'N', pn1['physical_id'], [4950, 6000],
                  [mn1['_order'][0], mn1['_order'][0] + 60], wait=0)
        s.witness('wa2a', 'A', pa2['physical_id'], [4900, 4950], [t0, t0 + 30], wait=0)
        blocked = s.issue('P1', 'A-N', band, expected='REJECTED')
        self.assertEqual(blocked['reason'], 'PERMIT_NOT_QUALIFIED')
        self.assertEqual(blocked['failures'], [
            dict(side='left', interval=[4900, 4950], reason='CURING_SHORTFALL',
                 placement=pa2['physical_id'], continuous=30, required=60)])
        # Disjoint [t0+31,t0+61) does not accumulate with [t0,t0+30).
        s.witness('wa2b', 'A', pa2['physical_id'], [4900, 4950],
                  [t0 + 31, t0 + 61], wait=1)
        still = s.issue('P1', 'A-N', band, expected='REJECTED')
        self.assertEqual(still['failures'][0]['continuous'], 30)
        # The bridging minute joins the two runs into one continuous 61-minute window.
        s.witness('wa2c', 'A', pa2['physical_id'], [4900, 4950],
                  [t0 + 30, t0 + 31], wait=1)
        issued = s.issue('P1', 'A-N', band)
        self.assertEqual(issued['status'], 'ACCEPTED')
        left = {tuple(seg['local']): seg for seg in issued['sides']['left']['segments']}
        self.assertEqual(set(left), {(4900, 4950), (4950, 5000)})
        self.assertEqual(left[(4900, 4950)]['placement'], pa2['physical_id'])
        self.assertEqual(left[(4950, 5000)]['placement'], pa1['physical_id'])
        right = issued['sides']['right']['segments']
        self.assertEqual(len(right), 1)
        self.assertEqual(right[0]['placement'], pn1['physical_id'])
        self.assertEqual(right[0]['local'], [5500, 5600])
        self.assertEqual(right[0]['common'], [4900, 5000])
        self.assertEqual(self.book.audit('cross')['status'], 'ACCEPTED')

    def test_revocation_blocks_start_but_keeps_history(self):
        s = self.ready_joint('revoke')
        pa1, pa2, pn1, ma1, ma2, mn1 = self.pour_two(s)
        band = [4900, 5000]
        t0 = ma2['_order'][0]
        s.minute = max(s.minute, mn1['_order'][0] + 60)
        s.witness('wa1', 'A', pa1['physical_id'], [4950, 5000],
                  [ma1['_order'][0], ma1['_order'][0] + 60], wait=0)
        s.witness('wn1', 'N', pn1['physical_id'], [4950, 6000],
                  [mn1['_order'][0], mn1['_order'][0] + 60], wait=0)
        bridge = s.witness('wa2-bridge', 'A', pa2['physical_id'], [4900, 4950],
                           [t0, t0 + 60], wait=0)
        issued = s.issue('P1', 'A-N', band)
        start = s.start('start-1', 'P1')
        self.assertEqual(start['status'], 'ACCEPTED')
        self.assertEqual(start['permit'], 'P1')
        start_cut = tuple(self.book.show('revoke')['side-excavation-start'][
            start['start']]['_order'])
        # The work start that completed before the revocation still reconciles at its cutoff.
        s.revoke(bridge['physical_id'])
        historical = self.book.audit('revoke', start_cut)
        self.assertEqual(historical['status'], 'ACCEPTED')
        self.assertTrue(historical['state']['excavation-permit']['P1']['evidence_intact'])
        # Holding the original (now consumed and evidence-broken) permit cannot start again.
        again = s.start('start-2', 'P1', expected='REJECTED')
        self.assertIn(again['reason'], ('PERMIT_USED', 'PERMIT_EVIDENCE_REVOKED'))
        # A fresh permit cannot be issued for that segment: the one-minute evidence is gone.
        fresh = s.issue('P2', 'A-N', band, expected='REJECTED')
        self.assertEqual(fresh['failures'][0]['reason'], 'CURING_SHORTFALL')
        # Even if a permit existed, a start must be blocked: both gates stay enforced.
        view = self.book.show('revoke')
        self.assertFalse(view['excavation-permit']['P1']['evidence_intact'])
        self.assertEqual(self.book.audit('revoke')['status'], 'ACCEPTED')

    def test_reopen_preserves_permit_start_and_revocation_facts(self):
        s = self.ready_joint('reopen')
        pa1, pa2, pn1, ma1, ma2, mn1 = self.pour_two(s)
        t0 = ma2['_order'][0]
        s.minute = max(s.minute, mn1['_order'][0] + 60)
        s.witness('wa1', 'A', pa1['physical_id'], [4950, 5000],
                  [ma1['_order'][0], ma1['_order'][0] + 60], wait=0)
        s.witness('wn1', 'N', pn1['physical_id'], [4950, 6000],
                  [mn1['_order'][0], mn1['_order'][0] + 60], wait=0)
        bridge = s.witness('wa2-bridge', 'A', pa2['physical_id'], [4900, 4950],
                           [t0, t0 + 60], wait=0)
        s.issue('P1', 'A-N', [4900, 5000])
        start = s.start('start-1', 'P1')
        s.revoke(bridge['physical_id'])
        self.book.reopen()
        view = self.book.show('reopen')
        self.assertEqual(view['excavation-permit']['P1']['used'], start['start'])
        self.assertFalse(view['excavation-permit']['P1']['evidence_intact'])
        self.assertEqual(len(view['witness-revocation']), 1)
        self.assertEqual(view['side-excavation-start'][start['start']]['permit'], 'P1')
        self.assertEqual(self.book.audit('reopen')['status'], 'ACCEPTED')

    def test_interruption_band_blocks_until_covered_and_keeps_own_concrete(self):
        s = self.ready_joint('break')
        pa1 = s.pour('A', '934.5')
        # Interface at 4950: overdue interruption opens the pending band [4850,4950).
        s.pour('A', '100', 'REJECTED', wait=19)
        stop = s.submit('concrete.interruption', 'A', 'FACT_EXCEPTION')
        treatment = dict(start=4850, end=4950, interruption=stop['physical_id'],
                         order='A-pour', conflict_free=True, review_passed=True)
        s.submit('concrete.treat', 'A', **treatment)
        # First resumption pour of 44.5 L lifts the interface only to 4900: the break
        # band is not yet covered, so the permit must be refused even if curing evidence
        # for the already-poured segment were sufficient.
        pa2 = s.pour('A', '44.5', original=pa1['physical_id'])
        self.assertEqual(pa2['interface'], 4900)
        pn1 = s.pour('N', '934.5')
        band = [4900, 5000]
        refused = s.issue('PB', 'A-N', band, expected='REJECTED')
        self.assertEqual(refused['reason'], 'PERMIT_NOT_QUALIFIED')
        reasons = [(row['side'], tuple(row['interval']), row['reason'])
                   for row in refused['failures']]
        self.assertIn(('left', (4900, 4950), 'COVERAGE_MISSING'), reasons)
        # The uncovered break band is reported once; no duplicate curing shortfall.
        self.assertNotIn(('left', (4900, 4950), 'CURING_SHORTFALL'), reasons)
        # Finish covering the band: interface reaches 4850.
        pa3 = s.pour('A', '44.5', original=pa1['physical_id'])
        self.assertEqual(pa3['interface'], 4850)
        ma1, ma2, ma3 = (s.placement('A', i) for i in range(3))
        mn1 = s.placement('N', 0)
        t2 = ma2['_order'][0]
        s.minute = max(s.minute, mn1['_order'][0] + 60, ma3['_order'][0] + 60)
        s.witness('wa1', 'A', pa1['physical_id'], [4950, 5000],
                  [ma1['_order'][0], ma1['_order'][0] + 60], wait=0)
        s.witness('wn1', 'N', pn1['physical_id'], [4950, 6000],
                  [mn1['_order'][0], mn1['_order'][0] + 60], wait=0)
        # The [4900,4950) segment must be cured against the 44.5 L pour that left it
        # (pa2). A witness filed against the later pour pa3 cannot qualify it.
        wrong = s.witness('wrong', 'A', pa3['physical_id'], [4850, 4900],
                          [ma3['_order'][0], s.minute], 'ACCEPTED', wait=0)
        self.assertEqual(wrong['status'], 'ACCEPTED')
        short = s.issue('PB', 'A-N', band, expected='REJECTED')
        target = next(row for row in short['failures']
                      if row['interval'] == [4900, 4950] and row['side'] == 'left')
        self.assertEqual(target['placement'], pa2['physical_id'])
        self.assertEqual(target['reason'], 'CURING_SHORTFALL')
        s.witness('wa2', 'A', pa2['physical_id'], [4900, 4950],
                  [t2, t2 + 60], wait=0)
        issued = s.issue('PB', 'A-N', band)
        self.assertEqual(issued['status'], 'ACCEPTED')
        mapping = {tuple(seg['local']): seg['placement']
                   for seg in issued['sides']['left']['segments']}
        self.assertEqual(mapping[(4900, 4950)], pa2['physical_id'])
        self.assertEqual(mapping[(4950, 5000)], pa1['physical_id'])
        self.assertEqual(self.book.audit('break')['status'], 'ACCEPTED')

    def test_witness_validation_rules(self):
        s = self.ready_joint('rules')
        pa1, pa2, pn1, ma1, ma2, mn1 = self.pour_two(s)
        t0 = ma2['_order'][0]
        # Band outside the placement's local half-open interval.
        s.witness('out', 'A', pa1['physical_id'], [4250, 4950],
                  [t0, t0 + 10], 'REJECTED', wait=0)
        # Window starting before the placement was poured.
        s.witness('early', 'A', pa2['physical_id'], [4900, 4950],
                  [t0 - 1, t0 + 10], 'REJECTED', wait=0)
        # Window ending after the reporting minute.
        event = s.event('permit.witness', 'A-witness', trench='A',
                        placement=pa2['physical_id'], band=[4900, 4950],
                        window=[t0, s.minute + 5])
        self.assertEqual(self.book.submit(*event)['reason'], 'WITNESS_WINDOW')
        # A witness for another trench's placement is rejected.
        s.witness('cross', 'N', pa2['physical_id'], [4900, 4950],
                  [t0, t0 + 10], 'REJECTED', wait=0)
        # Repeated revocation of the same witness is a new fact that conflicts.
        good = s.witness('good', 'A', pa2['physical_id'], [4900, 4950],
                         [t0, t0 + 10], 'ACCEPTED', wait=10)
        s.revoke(good['physical_id'])
        s.revoke(good['physical_id'], expected='REJECTED')

    def test_book_without_permits_keeps_original_way(self):
        # A ledger that never uses side-excavation permits still pours and signs joints.
        case = 'plain'
        s = Shift(self.book, case)
        s.ready('A', wall='first')
        s.ready('N', wall='neighbor')
        s.submit('concrete.define-joint', 'A-N', left='A', right='N', start=0, end=6000,
                 datum='training-zero')
        s.submit('concrete.receive', 'mix', amount=16000)
        s.complete('A')
        s.complete('N')
        signed = s.submit('concrete.joint', 'A-N')
        self.assertEqual(signed['status'], 'ACCEPTED')
        self.assertEqual(signed['gaps'], [])
        self.assertNotIn('excavation-permit', self.book.show(case))
        self.assertEqual(self.book.audit(case)['status'], 'ACCEPTED')


if __name__ == '__main__':
    unittest.main()
