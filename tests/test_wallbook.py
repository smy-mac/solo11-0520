import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from wallbook import assembly, fixtures, handover, immersion, liquid, pipe, placement, profile, service, store
from wallbook.fixtures import Shift, collapse_case, credential, independent, interrupted, narrow
from wallbook.values import number


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        for module in (assembly,fixtures,handover,immersion,liquid,pipe,placement,profile,service,store):
            print(module.__file__, flush=True)
            assert Path(module.__file__).resolve().is_relative_to(root / 'wallbook')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'ledger.sqlite'
        self.book = store.Book(self.path)
        self.addCleanup(lambda: self.book.db.close())
        self.book.init()

    def test_trench_opening_layers_and_liquid(self):
        opening = credential('trench')
        self.assertEqual(self.book.seed(opening),self.book.seed(opening))
        changed = credential('trench')
        changed['events'][0][1]['length']=1401
        self.assertEqual(self.book.seed(changed)['reason'],'SEED_ID')
        s = independent(self.book,'trench')
        self.assertEqual([x['reason'] for x in s.log if x['status']=='REJECTED'],
                         ['LAYER_SEQUENCE','LAYER_SEQUENCE','BOTTOM_NOT_READY','BOTTOM_NOT_READY'])
        cutoff = self.book.show('trench')['profile-action']['trench:3']['_order']
        self.assertEqual(self.book.audit('trench',tuple(cutoff))['state']['trench']['A']['capacity'],455)
        fill = next(x for x in s.log if x['action']=='trench.liquid')
        self.assertEqual((fill['liquid'],fill['overflow'],fill['surface']),(455,5,0))
        self.assertEqual(s.get('trench','A')['debris'],0)
        self.assertEqual(s.get('trench','A')['collapsed'],91)
        self.assertEqual(self.book.init()['schema_version'],1)
        self.assertEqual(self.book.audit('trench')['status'],'ACCEPTED')

    def test_cage_boundaries_and_conservation(self):
        s = independent(self.book,'cage')
        self.assertEqual([x['reason'] for x in s.log if x['status']=='REJECTED'],['PORT_OCCUPIED','HOOK_LOAD'])
        first,last = [x for x in s.log if x['action']=='cage.lower' and x['status']=='ACCEPTED']
        self.assertEqual((first['position'],first['start_load'],first['end_load'],first['spill']),
                         (3000,'7988/5','7668/5',64))
        self.assertEqual((last['position'],last['end_load'],last['spill']),(6000,'7348/5',64))
        self.assertEqual(s.get('trench','A')['liquid'],5332)
        self.assertEqual(s.get('cage','A-cage')['length'],6000)

    def test_concrete_boundaries(self):
        s = independent(self.book,'concrete')
        pours = [x for x in s.log if x['action']=='concrete.pour']
        self.assertEqual(pours[0]['embedment'],849)
        self.assertEqual((pours[1]['height'],pours[1]['embedment']),(1050,850))
        self.assertEqual((pours[2]['height'],pours[2]['embedment']),(2100,1900))
        self.assertEqual(pours[3]['embedment'],1901)
        self.assertEqual(next(x for x in s.log if x['action']=='concrete.remove')['embedment'],1200)
        self.assertEqual(s.get('batch','mix')['remainder'],668)
        for clearance,amount,status in [(240,'970.1','ACCEPTED'),(241,'970.99','REJECTED')]:
            with self.subTest(clearance=clearance):
                row = Shift(self.book,f'clearance-{clearance}')
                row.ready('A',clearance)
                row.submit('concrete.receive','mix',amount=9000)
                self.assertEqual(row.get('trench','A')['interface'],6000)
                verdict=row.pour('A',amount,status)
                self.assertEqual(verdict.get('embedment',verdict.get('reason')),
                                 850 if clearance==240 else 'FIRST_SHOE_CLEARANCE')
        row = Shift(self.book,'removal')
        row.ready('A')
        row.submit('concrete.receive','mix',amount=6000)
        row.pour('A','1556.61')
        self.assertEqual(row.remove('A','REJECTED')['embedment'],849)
        self.assertEqual(len(row.get('pipe','A')['pieces']),8)
        row.pour('A','0.89')
        self.assertEqual(row.remove('A')['embedment'],850)

    def test_cross_system_paths(self):
        for name, runner in [('narrow',narrow),('collapse',collapse_case),('interrupt',interrupted)]:
            for recovery in (False,True):
                case = f'{name}-{recovery}'
                s = runner(self.book,case,recovery)
                with self.subTest(case=case):
                    self.assertEqual(self.book.audit(case)['status'],'ACCEPTED')
                    self.assertTrue(s.get('trench','A')['closed'])
                    if name=='narrow':
                        self.assertEqual(s.get('wall-handover','wall')['trenches'].keys(),set('ABC'))
                        self.assertEqual(s.get('trench','A')['overflow'],5460)
                        if recovery:
                            rejected = next(x for x in s.log if x.get('reason')=='CLEARANCE')
                            self.assertEqual((rejected['gap'],rejected['side'],rejected['interval']),(54,'left',[2000,2500]))
                    if name=='collapse':
                        rows = [x for x in s.log if x['action']=='concrete.remove']
                        self.assertEqual(s.get('trench','A')['poured'],5423 if recovery else 5332)
                        if recovery:
                            self.assertEqual([x['embedment'] for x in rows[:2]],[750,850])
                        else:
                            self.assertEqual(rows[0]['embedment'],'75850/89')
                    if name=='interrupt':
                        miss = next(x for x in s.log if x.get('reason')=='JOINT_GAP')
                        self.assertEqual(miss['gaps'][0]['interval'],[0,100])
                        self.assertEqual(s.get('joint','A-N')['intersection'],[[0,6000]])
                        self.assertEqual(s.get('batch','mix')['remainder'],5336)
                        if recovery:
                            stop = next(x for x in s.log if x['status']=='FACT_EXCEPTION')
                            item = s.get('interruption',stop['physical_id'])
                            self.assertEqual(item['band'],[4850,4950])
                            self.assertEqual(len(item['treatments']),2)
                            self.assertEqual(item['covered'],item['resumed'])

    def test_pending_collapse_retains_last_calculable_liquid(self):
        s = Shift(self.book,'unstable')
        s.ready('A')
        before = s.get('trench','A')
        fall = s.submit('trench.collapse','A','FACT_EXCEPTION',start=5500,end=6000,left=-390,right=390,
                        inner_left=-250,inner_right=250)
        for key in ('liquid','surface','capacity','hook_load'):
            self.assertEqual(s.get('trench','A')[key],before[key])
        s.submit('trench.liquid','A','REJECTED',direction='drain',amount=1)
        s.submit('trench.clear','A','FACT_EXCEPTION',start=5500,end=5750,collapse=fall['physical_id'])
        s.submit('trench.clear','A',start=5750,end=6000,collapse=fall['physical_id'])
        self.assertEqual(s.get('trench','A')['capacity'],5423)
        s.submit('trench.finish','A')
        self.assertEqual(self.book.audit('unstable')['status'],'ACCEPTED')

    def test_plan_staleness_and_identity_normalization(self):
        s = Shift(self.book,'plan')
        s.excavation('A')
        s.submit('trench.finish','A')
        s.build_cage('A-cage')
        fields = dict(trench='A',goal=6000,end=3000,limit='1600.0',order='A-lower')
        plan = s.submit('plan','A-cage',action='cage.lower',input=fields)
        self.assertEqual(s.get('cage','A-cage')['position'],0)
        s.submit('trench.liquid','A',direction='add',amount=5460)
        rejected = s.submit('cage.lower','A-cage','REJECTED',plan=plan['physical_id'],**fields)
        self.assertEqual(rejected['reason'],'PLAN_EXPIRED')
        action,data = s.event('cage.lower','A-cage',**fields)
        saved = self.book.submit(action,data)
        self.assertEqual(self.book.submit(action,dict(data,limit='3200/2')),saved)
        self.assertEqual(self.book.submit(action,dict(data,end=3001))['reason'],'REQUEST_ID')
        self.assertEqual(self.book.submit(action,dict(data,request_id='alias')),saved)
        self.assertEqual(self.book.submit(action,dict(data,request_id='conflict',end=3001))['reason'],'PHYSICAL_ID')
        self.assertEqual(self.book.audit('plan')['status'],'ACCEPTED')

    def test_offset_coverage_equal_volume(self):
        s = Shift(self.book,'datum')
        s.ready('A',wall='one')
        s.ready('B',wall='two',datum_depth=1100)
        s.submit('concrete.receive','mix',amount=5000)
        s.pour('A','934.5')
        s.pour('B','934.5')
        s.submit('concrete.define-joint','AB',left='A',right='B',start=5500,end=5600,datum='training-zero')
        result = s.submit('concrete.joint','AB','REJECTED')
        self.assertEqual(result['intersection'],[])
        self.assertEqual(result['left'],[[4950,6000]])
        self.assertEqual(result['right'],[[6050,7100]])

    def test_failed_transaction_can_replay_original_identity(self):
        s = Shift(self.book,'storage')
        s.ready('A')
        s.submit('concrete.receive','mix',amount=6000)
        t=s.get('trench','A')
        event=s.event('concrete.pour','A',amount='934.5',batch='mix',order='A-pour',finish=t['finished'],
                      cage=s.get('cage','A-cage')['_version'],pipe=s.get('pipe','A')['_version'])
        def fail(action,key):
            if key[1]=='batch':
                raise sqlite3.OperationalError('synthetic write failure')
        with store.Book(self.path,fault=fail) as broken:
            self.assertEqual(broken.submit(*event)['status'],'RETRY_STORAGE')
        self.assertEqual(s.get('batch','mix')['remainder'],6000)
        self.assertEqual(s.get('trench','A')['interface'],6000)
        self.assertEqual(self.book.submit(*event)['height'],1050)
        self.assertEqual(s.get('batch','mix')['remainder'],'10131/2')
        self.assertEqual(self.book.audit('storage')['status'],'ACCEPTED')

    def race(self,*events):
        barrier=Barrier(len(events))
        def send(event):
            with store.Book(self.path) as contender:
                barrier.wait(timeout=5)
                return contender.submit(*event)
        with ThreadPoolExecutor(max_workers=len(events)) as pool:
            return list(pool.map(send,events))

    def test_concurrent_last_batch_and_pipe(self):
        s=Shift(self.book,'race')
        for name in 'AB':
            s.ready(name)
        s.submit('concrete.receive','mix',amount='1557.5')
        events=[]
        for name in 'AB':
            t=s.get('trench',name)
            events.append(s.event('concrete.pour',name,amount='1557.5',batch='mix',order=name+'-pour',
                          finish=t['finished'],cage=s.get('cage',t['cage'])['_version'],pipe=s.get('pipe',name)['_version']))
        results=self.race(*events)
        winner=next(x['target'] for x in results if x['status']=='ACCEPTED')
        self.assertEqual(sorted(x['status'] for x in results),['ACCEPTED','REJECTED'])
        self.assertEqual(s.get('batch','mix')['remainder'],0)
        events=[s.event('concrete.remove',winner,piece=winner+'-p7',order=winner+'-pour') for _ in range(2)]
        results=self.race(*events)
        self.assertEqual(sorted(x['status'] for x in results),['ACCEPTED','REJECTED'])
        self.assertEqual(len(s.get('pipe',winner)['pieces']),7)
        self.assertEqual(self.book.audit('race')['status'],'ACCEPTED')

    def test_invalid_numeric_and_late_inventory(self):
        s=Shift(self.book,'numeric')
        for amount in (1.0,'1/0',-1,True):
            s.submit('concrete.receive','mix','REJECTED',amount=amount)
        s.ready('A')
        action,data=s.event('concrete.receive','mix',amount=6000,wait=2)
        self.assertEqual(self.book.submit(action,data)['status'],'ACCEPTED')
        s.pour('A','934.5','REJECTED',wait=-1)
        s.pour('A','934.5',wait=1)
        self.assertEqual(number(s.get('batch','mix')['remainder']),number('5065.5'))

    def test_fresh_plan_and_frozen_rule_revisions(self):
        s = Shift(self.book,'rule')
        s.excavation('A')
        s.submit('trench.rule','training-revision',source='training-v1',label='同一公式新版本')
        duplicate=s.submit('trench.rule','training-revision','REJECTED',source='training-v1',label='替换')
        self.assertEqual(duplicate['reason'],'ENTITY_EXISTS')
        s.excavation('B',count=0,rule='training-revision')
        self.assertEqual(s.get('trench','A')['rule'],'training-v1')
        self.assertEqual(s.get('trench','B')['rule'],'training-revision')
        s.submit('trench.finish','A')
        s.build_cage('A-cage')
        goal=dict(trench='A',goal=6000,end=3000,limit=1600,order='A-lower')
        plan=s.submit('plan','A-cage',input=goal,action='cage.lower')
        actual=s.submit('cage.lower','A-cage',plan=plan['physical_id'],**goal)
        self.assertEqual(actual['position'],plan['forecast']['position'])
        self.assertEqual(self.book.audit('rule')['status'],'ACCEPTED')

    def test_timeout_query_and_remeasurement(self):
        s=Shift(self.book,'timeout')
        s.ready('A')
        s.submit('concrete.receive','mix',amount=6000)
        s.pour('A','934.5')
        last=s.minute
        self.assertFalse(self.book.show(s.case,at=last+18)['trench']['A']['blocked'])
        self.assertTrue(self.book.show(s.case,at=last+19)['trench']['A']['blocked'])
        s.pour('A','89',wait=18)
        self.assertEqual(s.get('trench','A')['interface'],4850)
        s=Shift(self.book,'remeasured')
        s.ready('A')
        fall=s.submit('trench.collapse','A','FACT_EXCEPTION',start=5500,end=6000,left=-390,right=390,
                      inner_left=-240,inner_right=240)
        s.submit('trench.remeasure','A',start=5500,end=6000,left=-390,right=390,
                 inner_left=-390,inner_right=390,evidence=fall['physical_id'])
        self.assertFalse(s.get('trench','A')['pending'])
        self.assertEqual(s.get('trench','A')['debris'],0)
        s.submit('trench.finish','A')
        self.assertEqual(self.book.audit(s.case)['status'],'ACCEPTED')
