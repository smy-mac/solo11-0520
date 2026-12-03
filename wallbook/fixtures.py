"""Synthetic inputs exercised through the same ledger entry points as the CLI."""
from fractions import Fraction as F

from .values import integral, number
from .liquid import net_profile
from .immersion import steel_at


class Shift:
    def __init__(self, book, case, sequence=0, minute=0):
        self.book, self.case, self.sequence, self.minute = book,case,sequence,minute
        self.log = []

    def event(self, action, target, /, **values):
        self.sequence += 1
        self.minute += values.pop('wait',1)
        key = f'{self.case}:{self.sequence}'
        return action,dict(case=self.case, target=target,request_id='request:'+key,physical_id=key,
                           minute=self.minute,sequence=self.sequence,**values)

    def submit(self, action, target, /, expected='ACCEPTED', **values):
        event = self.event(action,target,**values)
        result = self.book.submit(*event)
        if result['status'] != expected:
            raise AssertionError((event,result))
        self.log.append(result)
        return result

    def get(self, kind, name):
        return self.book.show(self.case)[kind][name]

    def excavation(self, name, count=12, narrow=False, **options):
        self.submit('trench.open',name,depth=6000, layer_size=500,length=1400,**options)
        for i in range(count):
            self.layer(name,i,left=-324 if narrow and i==4 else -325)

    def layer(self, name, i, **extra):
        fields = dict(layer=i+1,start=i*500,end=(i+1)*500,left=-325,right=325)
        self.submit('trench.excavate',name,**(fields|extra))

    def build_cage(self, name):
        for label in ('lower','upper'):
            self.submit('cage.section',f'{name}-{label}',length=3200,mass='798.8',
                        profile=[[0,3200,540,'1/50']],bottom='lap',top='lap')
        self.submit('cage.join',name,lower=f'{name}-lower',upper=f'{name}-upper',overlap=400)

    def lower(self,name,end=6000,expected='ACCEPTED',limit=1600,**extra):
        return self.submit('cage.lower',name+'-cage',expected,trench=name,end=end,goal=6000,
                           limit=limit,order=name+'-lower',**extra)

    def pipe(self,name,clearance=200):
        return self.submit('concrete.set-pipe',name,top=0,pieces=[dict(id=name+'-p0',length=1100-clearance)]+
                           [dict(id=f'{name}-p{i}',length=700) for i in range(1,8)])

    def ready(self,name,clearance=200,**options):
        self.excavation(name,**options)
        t=self.get('trench',name)
        self.submit('trench.initial-liquid',name,amount=t['capacity'])
        self.submit('trench.finish',name)
        self.build_cage(name+'-cage')
        self.lower(name)
        self.pipe(name,clearance)

    def pour(self,name,amount,expected='ACCEPTED',**extra):
        t = self.get('trench',name)
        if not t['poured']:
            extra |= dict(finish=t['finished'],cage=self.get('cage',t['cage'])['_version'],
                          pipe=self.get('pipe',name)['_version'])
        return self.submit('concrete.pour',name,expected,amount=amount,batch=extra.pop('batch','mix'),
                           order=name+'-pour',**extra)

    def raise_to(self,name,height,**extra):
        t = self.get('trench',name)
        # The demonstration uses two 3200 mm sections with a 400 mm lap.
        steel = steel_at([(0,2800,540,F(1,50)),(2800,3200,540,F(1,25)),(3200,6000,540,F(1,50))],6000)
        amount = integral(net_profile(t,steel),t['depth']-height,t['depth'])-number(t['poured'])
        return self.pour(name,str(amount),**extra) if amount else None

    def remove(self,name,expected='ACCEPTED',**extra):
        piece = self.get('pipe',name)['pieces'][-1][0]
        return self.submit('concrete.remove',name,expected,piece=piece,order=name+'-pour',**extra)

    def open_sheet(self,name,target,tickets,expected='ACCEPTED',**extra):
        return self.submit('concrete.open-sheet',name,expected,target_interface=target,
                           tickets=tickets,**extra)

    def ticket_pour(self,name,ticket,batch,amount,expected='ACCEPTED'):
        return self.submit('concrete.pour',name,expected,amount=amount,batch=batch,ticket=ticket,
                           order=name+'-pour')

    def complete(self,name,height=6000):
        while len(self.get('pipe',name)['pieces'])>1:
            p=self.get('pipe',name)
            threshold = 6000-sum(length for _,length in p['pieces'])+1550
            if threshold > height:
                break
            if 6000-number(self.get('trench',name)['interface']) < threshold:
                self.raise_to(name,threshold)
            self.remove(name,wait=0)
        self.raise_to(name,height)
        if height==6000:
            self.submit('concrete.close',name)


class Draft:
    def __init__(self):
        self.events = []

    def submit(self, action, data):
        self.events.append([action,data])
        return dict(status='ACCEPTED',physical_id=data['physical_id'])


def credential(name):
    draft = Draft()
    shift = Shift(draft,name)
    if name=='trench':
        shift.excavation('A',count=0)
    elif name in ('cage','concrete'):
        shift.excavation('A')
        shift.submit('trench.initial-liquid','A',amount=5460)
        shift.submit('trench.finish','A')
        shift.build_cage('A-cage')
        if name=='concrete':
            shift.lower('A')
            shift.pipe('A')
    else:
        raise ValueError(name)
    return dict(name=name, events=draft.events)


def independent(book, name):
    opening=credential(name)
    assert book.seed(opening)['status']=='ACCEPTED'
    count = len(opening['events'])
    s = Shift(book,name,count,count)
    if name=='trench':
        s.submit('trench.excavate','A','REJECTED',layer=2,start=500,end=1000,left=-325,right=325)
        s.layer('A',0)
        s.submit('trench.excavate','A','REJECTED',layer=1,start=0,end=500,left=-325,right=325)
        s.submit('trench.liquid','A',direction='add',amount=460)
        for i in range(1,11):
            s.layer('A',i)
        s.submit('trench.widen','A',start=0,end=500,left=-975,right=325)
        s.submit('trench.finish','A','REJECTED')
        s.layer('A',11)
        collapse=s.submit('trench.collapse','A',start=5500,end=6000,left=-390,right=390,inner_left=-300,inner_right=300)
        s.submit('trench.finish','A','REJECTED')
        for a,b in ((5500,5750),(5750,6000)):
            s.submit('trench.clear','A',start=a,end=b,collapse=collapse['physical_id'])
        s.submit('trench.finish','A')
    elif name=='cage':
        s.submit('cage.join','duplicate','REJECTED',lower='A-cage-lower',upper='A-cage-upper',overlap=400)
        s.lower('A',3000,'REJECTED',1500)
        s.lower('A',3000)
        s.lower('A')
    else:
        s.submit('concrete.receive','mix',amount=6000)
        s.pour('A','933.61','REJECTED')
        s.pour('A','934.5')
        s.pour('A','934.5')
        s.pour('A','0.89','REJECTED')
        s.remove('A')
        s.complete('A')
    return s


def narrow(book, case, repair):
    s = Shift(book,case)
    for name in 'BCA':
        s.excavation(name,narrow=name=='A' and repair)
        s.submit('trench.liquid',name,direction='add',amount=5460)
        s.submit('trench.finish',name)
        s.build_cage(name+'-cage')
        if name=='A' and repair:
            first=s.lower(name,1800)
            measured = s.get('trench','A')
            s.lower(name,3000,'REJECTED')
            assert s.get('cage','A-cage')['position']==1800
            assert s.get('trench','A') == measured
            assert s.get('trench','B')['closed'] and s.get('trench','C')['closed']
            s.submit('trench.widen',name,start=2000,end=2500,left=-325,right=325)
            s.submit('trench.finish',name)
            s.lower(name,original=first['physical_id'])
        else:
            s.lower(name)
        s.pipe(name)
        if name=='B':
            s.submit('concrete.receive','mix',amount=18000)
        s.raise_to(name,1050)
        s.complete(name)
    s.submit('concrete.wall-close','wall')
    return s


def collapse_case(book,case,collapse):
    s=Shift(book,case)
    s.excavation('A')
    s.submit('trench.finish','A')
    if collapse:
        fall=s.submit('trench.collapse','A',start=5500,end=6000,left=-390,right=390,inner_left=-300,inner_right=300)
        s.submit('trench.clear','A',start=5500,end=6000,collapse=fall['physical_id'])
        s.submit('trench.finish','A')
    s.build_cage('A-cage')
    s.lower('A')
    s.pipe('A')
    s.submit('concrete.receive','mix',amount=6000)
    s.pour('A','1025.5' if collapse else '934.5')
    s.pour('A','534' if collapse else '625')
    if collapse:
        s.remove('A','REJECTED')
        s.pour('A','89')
    s.remove('A')
    s.complete('A')
    return s


def interrupted(book,case,fail):
    s=Shift(book,case)
    s.ready('A',wall='first')
    s.ready('N',wall='neighbor')
    s.submit('concrete.define-joint','A-N',left='A',right='N',start=0,end=600,datum='training-zero')
    s.submit('concrete.receive','mix',amount=16000)
    t=s.get('trench','A')
    event=s.event('concrete.pour','A',amount='934.5',batch='mix',order='A-pour',finish=t['finished'],
                  cage=s.get('cage','A-cage')['_version'],pipe=s.get('pipe','A')['_version'])
    original=book.submit(*event)
    assert original['status']=='ACCEPTED'
    s.log.append(original)
    book.reopen()
    assert book.submit(*event)==original
    action,d=event
    assert book.submit(action,dict(d,request_id=d['request_id']+'-repeat'))==original
    if fail:
        s.pour('A','100','REJECTED',wait=19)
        stop=s.submit('concrete.interruption','A','FACT_EXCEPTION')
        s.submit('concrete.receive','late-mix',amount=100)
        treatment=dict(start=4850,end=4950,interruption=stop['physical_id'],order='A-pour',
                       conflict_free=True,review_passed=True)
        s.submit('concrete.treat','A','REJECTED',**(treatment|dict(review_passed=False)))
        s.submit('concrete.treat','A',**treatment)
        s.pour('A','89','REJECTED',wait=19,original=original['physical_id'])
        s.raise_to('N',1050)
        s.submit('concrete.treat','A',**treatment)
        s.pour('A','89',original=original['physical_id'])
    else:
        s.pour('A','89',wait=18)
        s.raise_to('N',1050)
    s.complete('A')
    s.complete('N',5900)
    s.submit('concrete.joint','A-N','REJECTED')
    s.complete('N')
    s.submit('concrete.joint','A-N')
    return s


def demo(book, name):
    cases = {'narrow-to-wall':narrow,'collapse-to-strip':collapse_case,'interrupted-neighbor':interrupted}
    if name in ('trench','cage','concrete'):
        runs=[independent(book,name)]
    else:
        runs=[cases[name](book,name+suffix,failure) for suffix,failure in [('-normal',False),('-recovery',True)]]
    return dict(status='ACCEPTED',runs=[dict(case=s.case,receipts=s.log,state=book.show(s.case)) for s in runs])
