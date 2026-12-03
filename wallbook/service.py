from . import assembly, evidence, handover, immersion, liquid, pipe, placement, profile
from .values import Rejected, identity, integer, integral, number, require


RULES = {'training-v1': {'minimum_gap': 55, 'embedment': [850,1900], 'first_clearance': 240}}

# 日常装车办理原则：能把选中的桶整桶混合成可接收泥浆时优先混合；
# 混合不成立时才考虑单桶提取。混合不可逆，账上保留混合物而不再保留原桶。
DAILY_PRINCIPLE = 'mix-first'


def blank_blend():
    return []


def blend_add(blend, source, amount):
    for row in blend:
        if row[0] == source:
            row[1] = number(row[1]) + amount
            return blend
    blend.append([source, amount])
    blend.sort()
    return blend


def blend_scale(blend, factor):
    return [[source, share * factor] for source, share in blend]


def blend_combine(items):
    """items 为 [(配比行/配比字典, 升数)]，返回按体积加权后的配比行。"""
    total = sum((amount for _, amount in items), number(0))
    require(total > 0, 'EMPTY_BLEND')
    result = {}
    for composition, amount in items:
        rows = composition.items() if isinstance(composition, dict) else composition
        for source, share in rows:
            result[source] = result.get(source, number(0)) + number(share) * amount / total
    return composition_rows(result)


def composition_rows(blend):
    if isinstance(blend, dict):
        return [[source, blend[source]] for source in sorted(blend)]
    return sorted(blend)


class Event:
    def __init__(self, entities, action, data):
        self.entities = entities
        self.action = action
        self.data = data
        self.case = identity(data.get('case', 'training'))
        self.version = identity(data['physical_id'])
        self.order = [integer(data['minute']),integer(data['sequence'])]
        self.minute = self.order[0]
        self.target = identity(data['target'])
        self.dependencies = {}

    def get(self, kind, name, optional=False):
        item = self.entities.get((self.case,kind,name))
        if item is None:
            require(optional, 'UNKNOWN_ENTITY', kind=kind, name=name)
        else:
            require(item['_order'] < self.order or item['_version'] == self.version,
                    'STALE_EVENT', kind=kind, name=name)
            self.dependencies.setdefault((kind,name), item['_version'])
        return item

    def put(self, kind, name, item):
        self.entities[self.case,kind,name] = dict(item, _order=self.order, _version=self.version)

    def create(self, kind, name, item):
        require(self.get(kind,name,True) is None, 'ENTITY_EXISTS', kind=kind,name=name)
        self.put(kind,name,item)

    def find(self, kind, predicate):
        for case, group, name in list(self.entities):
            if case == self.case and group == kind and predicate(self.entities[case,group,name]):
                yield name, self.get(kind,name)

    def cage_data(self, trench):
        name = trench['cage']
        if not name:
            return 0, [], 0
        cage = self.get('cage',name)
        sections = {key:self.get('section',key) for key,_ in cage['sections']}
        mass, rows = assembly.dimensions(cage,sections)
        return mass,rows,cage['position']

    def settle(self, trench):
        mass,rows,pos = self.cage_data(trench)
        steel = immersion.steel_at(rows,pos)
        if rows:
            immersion.fits(trench, rows, pos)
        prior_liquid = number(trench['liquid'])
        spill = liquid.settle(trench,steel)
        if spill:
            self.create('overflow',self.version,dict(trench=trench.get('name', self.target), amount=spill))
            if trench.get('buckets'):
                # 接收桶只记实际挤出的升数；补液、剖面或占位变化若未挤出则不进桶。
                # 溢流先于结算发生，桶内沿用排出前槽内液体的来源比例。
                composition = composition_rows(
                    blend_scale(trench['blend'], number(1) / prior_liquid))
                self.create('bucket',self.version,dict(
                    name=self.version, kind='raw', trench=trench.get('name', self.target),
                    overflow=self.version, amount=spill, remaining=spill,
                    composition=composition, merged_from=[], samples=[]))
        if trench.get('buckets') and prior_liquid and number(trench['liquid']) != prior_liquid:
            # 均匀混合：溢流与实排都按排出前的混合比例扣减，槽内余液保留来源比例。
            trench['blend'] = blend_scale(trench['blend'], number(trench['liquid']) / prior_liquid)
        trench.update(debris=profile.debris_volume(trench), hook_load=mass-integral(
            steel,number(trench['surface']),number(trench['interface'])))
        return spill

    def rule(self, name):
        return RULES[name] if name in RULES else self.get('rule-revision', name)['limits']

    def register_source(self, source, low, high):
        item = self.get('source', source, True)
        if item is None:
            self.create('source', source, dict(low=low, high=high))
            return
        # 同一来源在案内始终代表同一份未知浓度：新区间须与旧区间相容并收紧到交集。
        new_low, new_high = max(low, number(item['low'])), min(high, number(item['high']))
        require(new_low <= new_high, 'SOURCE_RANGE_CONFLICT', source=source)
        self.put('source', source, dict(item, low=new_low, high=new_high))

    def source_ranges(self):
        return {name: (number(item['low']), number(item['high']))
                for name, item in self.find('source', lambda item: True)}

    def accepted_reports(self):
        return [item for _, item in self.find('lab-report', lambda item: True)]

    def evidence_context(self):
        sources = self.source_ranges()
        reports = self.accepted_reports()
        variables = sorted(sources)
        return sources, reports, variables, evidence.concentration_system(variables, sources, reports)

    def stored_composition(self, rows):
        return [[name, number(share)] for name, share in rows]

    def reclaim(self, action):
        d = self.data
        if action == 'sample':
            return self.lab_sample(d)
        if action == 'load':
            return self.truck_load(d)
        require(False, 'UNKNOWN_ACTION')

    def lab_sample(self, d):
        low, high = number(d['low'],0), number(d['high'],0)
        require(low <= high, 'CONCENTRATION_RANGE')
        parts = d['parts']
        require(isinstance(parts, list) and parts, 'SAMPLE_PARTS')
        blended, references = [], []
        for part in parts:
            bucket_name = identity(part['bucket'])
            sampled = number(part['amount'], 1)
            bucket = self.get('bucket', bucket_name)
            # 报告检验的是当初所取的液体：桶后来被混合或提走不影响报告受理。
            require(bucket['kind'] == 'raw', 'MIXED_BUCKET_SAMPLE', bucket=bucket_name)
            require(sampled > 0, 'SAMPLE_AMOUNT')
            composition = self.stored_composition(bucket['composition'])
            blended.append(({name: share for name, share in composition}, sampled))
            references.append(dict(bucket=bucket_name, amount=sampled,
                                   overflow=bucket['overflow'], trench=bucket['trench']))
        composition = composition_rows(blend_combine(blended))
        sources, reports, variables, _ = self.evidence_context()
        # 配比只能引用本案已登记的具名来源。
        for name, _ in composition:
            require(name in sources, 'UNKNOWN_SOURCE', source=name)
        candidate = dict(low=low, high=high, composition=composition)
        require(evidence.feasible(
            evidence.concentration_system(variables, sources, reports + [candidate]), variables),
            'EVIDENCE_CONFLICT')
        item = dict(name=self.version, low=low, high=high, parts=references,
                    composition=composition)
        self.create('lab-report', self.version, item)
        for reference in references:
            bucket = self.get('bucket', reference['bucket'])
            bucket['samples'].append(self.version)
            self.put('bucket', reference['bucket'], bucket)
        return dict(item, status='ACCEPTED')

    def truck_load(self, d):
        amount = number(d['amount'], 1)
        limit = number(d['limit'], 0)
        candidates = [identity(name) for name in d['buckets']]
        require(candidates, 'LOAD_BUCKETS')
        buckets = []
        for name in candidates:
            bucket = self.get('bucket', name)
            require(number(bucket['remaining']) > 0, 'BUCKET_EMPTY', bucket=name)
            buckets.append((name, bucket))
        require(sum((number(bucket['remaining']) for _, bucket in buckets), number(0)) >= amount,
                'LOAD_AMOUNT')
        sources, reports, variables, _ = self.evidence_context()

        plan = None
        if len(buckets) > 1:
            # 日常办理原则 mix-first：选中的桶整桶倒入空桶匀混，再从中提取。
            combined = blend_combine([({name: share for name, share in
                                        self.stored_composition(bucket['composition'])},
                                       number(bucket['remaining']))
                                      for _, bucket in buckets])
            combined_rows = composition_rows(combined)
            bound = evidence.admissible_upper(combined_rows, sources, reports, variables)
            if bound <= limit:
                plan = ('mixed', combined_rows, bound)
        if plan is None:
            for name, bucket in buckets:
                composition = self.stored_composition(bucket['composition'])
                bound = evidence.admissible_upper(composition, sources, reports, variables)
                if number(bucket['remaining']) >= amount and bound <= limit:
                    plan = ('single', composition, bound, name)
                    break
        require(plan is not None, 'NO_ADMISSIBLE_LOAD')

        evidence_snapshot = dict(
            sources={name: self.get('source', name)['_version'] for name in sources},
            reports=[report['name'] for report in reports])
        if plan[0] == 'mixed':
            _, combined_rows, bound = plan
            mixed_name = self.version
            total = sum((number(bucket['remaining']) for _, bucket in buckets), number(0))
            self.create('bucket', mixed_name, dict(
                name=mixed_name, kind='mixed', trench=None, overflow=None,
                amount=total, remaining=total - amount, composition=combined_rows,
                merged_from=candidates, samples=[]))
            for name, _ in buckets:
                bucket = self.get('bucket', name)
                bucket['remaining'] = 0
                bucket['merged_into'] = mixed_name
                self.put('bucket', name, bucket)
            mode, composition = 'mixed', combined_rows
        else:
            _, composition, bound, bucket_name = plan
            bucket = self.get('bucket', bucket_name)
            bucket['remaining'] = number(bucket['remaining']) - amount
            self.put('bucket', bucket_name, bucket)
            mode, mixed_name = 'single', None
        shipment = dict(name=self.version, amount=amount, limit=limit, mode=mode,
                        buckets=candidates, mixed_bucket=mixed_name,
                        composition=composition, concentration_upper=bound,
                        principle=DAILY_PRINCIPLE, evidence=evidence_snapshot)
        self.create('shipment', self.version, shipment)
        return dict(shipment, status='ACCEPTED')

    def trench(self, action):
        d, name = self.data,self.target
        if action == 'rule':
            require(name not in RULES, 'RULE_IMMUTABLE')
            source = identity(d['source'])
            item = dict(source=source, limits=self.rule(source), label=identity(d['label']))
            self.create('rule-revision', name, item)
            return item
        if action == 'open':
            t = profile.new_design(d)
            rule = identity(d.get('rule','training-v1'))
            self.rule(rule)
            t.update(rule=rule, name=name, wall=identity(d.get('wall','wall')), datum=identity(d.get('datum','training-zero')),
                     datum_depth=integer(d.get('datum_depth',0),-1000000000))
            if d.get('buckets') is True:
                # 显式启用接收桶记账；不开通的槽道仍只记无来源证据的溢流总量。
                t.update(buckets=True, blend=blank_blend())
            self.create('trench',name,t)
            return t
        t = self.get('trench',name)
        if action in ('excavate','collapse','clear','widen','remeasure'):
            require(not t['poured'], 'PROFILE_FROZEN')
            require(not t['pending'] or action in ('clear','remeasure','collapse'), 'PROFILE_PENDING')
            if action == 'excavate':
                profile.excavate(t,d)
            else:
                if action in ('clear','remeasure'):
                    source = self.get('profile-action',identity(d['collapse' if action=='clear' else 'evidence']))
                    require(source['trench']==name and source['action']=='collapse', 'EVIDENCE_REFERENCE')
                if action == 'remeasure':
                    require(d['evidence'] == t.get('pending_evidence'), 'EVIDENCE_REFERENCE')
                profile.reshape(t,d,action)
            t['finished'] = None
            self.create('profile-action',self.version,dict(trench=name,action=action,
                        start=d['start'],end=d['end'],source=d.get('collapse',d.get('evidence'))))
            try:
                self.settle(t)
            except Rejected as exc:
                if exc.reason not in ('STEEL_INTERSECTION','NONPOSITIVE_NET_AREA') or (
                        action != 'collapse' and not (action in ('clear','remeasure') and t['pending'])):
                    raise
                t.update(pending=True,pending_evidence=self.version if action == 'collapse' else t['pending_evidence'],
                         debris=profile.debris_volume(t))
                self.put('trench',name,t)
                return dict(status='FACT_EXCEPTION',reason=exc.reason,**exc.details)
            t['pending'] = False
        elif action in ('liquid','initial-liquid'):
            require(not t['pending'] and not t['closed'], 'TRENCH_FROZEN')
            amount = number(d['amount'],0)
            tracked = bool(t.get('buckets'))
            source = low = high = None
            # 实排按排出前混合比例扣减，不带来新来源；只有入液才登记具名来源。
            if tracked and amount and (action == 'initial-liquid' or d['direction'] == 'add'):
                source = identity(d['source'])
                low, high = number(d['low'],0), number(d['high'],0)
                require(low <= high, 'CONCENTRATION_RANGE')
                self.register_source(source, low, high)
            if action == 'initial-liquid':
                require(not any(t[key] for key in ('initial_liquid','added','drained','overflow','liquid'))
                        and 'opening_liquid' not in t, 'INITIAL_LIQUID_EXISTS')
                t.update(initial_liquid=amount,liquid=amount,opening_liquid=self.version)
                if tracked:
                    t['blend'] = blend_add(t['blend'], source, amount)
            elif d['direction'] == 'add':
                t['added'] = number(t['added'])+amount
                t['liquid'] = number(t['liquid'])+amount
                if tracked:
                    t['blend'] = blend_add(t['blend'], source, amount)
            else:
                require(d['direction']=='drain' and amount <= number(t['liquid']), 'DRAIN_AMOUNT')
                before = number(t['liquid'])
                t['drained'] = number(t['drained'])+amount
                t['liquid'] = before-amount
                if tracked and before:
                    # 实排按排出前混合比例扣减，余液保留来源比例；排干则清空来源份额。
                    t['blend'] = (blank_blend() if t['liquid'] == 0
                                  else blend_scale(t['blend'], t['liquid'] / before))
            self.settle(t)
        elif action == 'finish':
            require(not t['pending'] and not t['poured'] and t['depth']==t['design']
                    and not any(row[-1] for row in t['profile']), 'BOTTOM_NOT_READY')
            t['finished'] = self.version
        self.put('trench',name,t)
        return t

    def order_record(self, kind, target, default_rule):
        d = self.data
        name = identity(d['order'])
        order = self.get(kind,name,True)
        if order is None:
            rule = identity(d.get('rule',default_rule))
            self.rule(rule)
            order = dict(target=target,rule=rule,segments=[])
        require(d.get('rule',order['rule']) == order['rule'], 'RULE_VERSION')
        require(order['target'] == target and ('original' not in d or d['original'] in order['segments']),
                'ORDER_REFERENCE')
        order['segments'].append(self.version)
        self.put(kind,name,order)
        return name,order

    def cage(self, action):
        d,name = self.data,self.target
        if action == 'section':
            item = assembly.section(d)
            self.create('section',name,item)
            return item
        if action == 'join':
            low,high = identity(d['lower']),identity(d['upper'])
            lower,upper = self.get('section',low),self.get('section',high)
            for key in (low,high):
                owner = self.get('section-owner',key,True)
                require(owner is None or (key == low and owner['cage']==name), 'PORT_OCCUPIED')
                self.put('section-owner',key,dict(cage=name))
            previous = self.get('cage',name,True)
            rule = identity(d.get('rule',previous['rule'] if previous else 'training-v1'))
            require(previous is None or previous['rule']==rule,'RULE_VERSION')
            self.rule(rule)
            cage = assembly.join(previous,low,high,lower,upper,integer(d['overlap'],1))
            cage['rule'] = rule
            self.create('cage-joint',self.version,dict(cage=name,lower=low,upper=high,overlap=d['overlap']))
            self.put('cage',name,cage)
            return cage
        cage = self.get('cage',name)
        trench_name = identity(d['trench'])
        t = self.get('trench',trench_name)
        require(not t['poured'] and not t['pending'], 'TRENCH_FROZEN')
        require(t['cage'] in (None,name) and cage.get('trench',trench_name)==trench_name,'CAGE_BOUND')
        stop, goal = integer(d['end'],1),integer(d['goal'],1)
        start = cage['position']
        require(start < stop <= goal <= t['depth'], 'LOWER_RANGE')
        self.order_record('lower-order',[name,trench_name,goal],cage['rule'])
        sections = {key:self.get('section',key) for key,_ in cage['sections']}
        mass,rows = assembly.dimensions(cage,sections)
        try:
            immersion.sweep(t,rows,start,stop,self.rule(cage['rule'])['minimum_gap'])
        except Rejected as exc:
            exc.details['trench'] = trench_name
            raise
        load = mass-integral(immersion.steel_at(rows,start),number(t['surface']),t['depth'])
        limit = number(d['limit'],0)
        require(load <= limit, 'HOOK_LOAD', load=load, limit=limit)
        require(stop != t['depth'] or t['finished'], 'BOTTOM_NOT_READY')
        cage.update(trench=trench_name,position=stop)
        self.put('cage',name,cage)
        t['cage'] = name
        spill = self.settle(t)
        self.put('trench',trench_name,t)
        return dict(start=start,position=stop,start_load=load,end_load=t['hook_load'],spill=spill)

    def concrete(self, action):
        d,name = self.data,self.target
        if action == 'receive':
            qty = number(d['amount'],0)
            require(qty > 0,'EMPTY_BATCH')
            self.create('batch',name,dict(received=qty,remainder=qty))
            return dict(remainder=qty)
        if action in ('define-joint','joint','wall-close'):
            return self.handover(action)
        t = self.get('trench',name)
        require(not t['pending'] and not t['closed'],'TRENCH_FROZEN')
        if action == 'set-pipe':
            require(not t['poured'], 'PIPE_FROZEN')
            p = pipe.install(d,t['depth'])
            old = self.get('pipe',name,True)
            incoming = {key for key,_ in p['pieces']}
            for key in incoming | {key for key,_ in (old or {'pieces':[]})['pieces']}:
                item = self.get('pipe-piece',key,True)
                require(item is None or item['owner'] in (None,name), 'PIPE_ID_REUSED', piece=key)
                length = dict(p['pieces']).get(key) if key in incoming else item['length']
                require(item is None or item['length']==length,'PIPE_LENGTH_CONFLICT')
                self.put('pipe-piece',key,dict(owner=name if key in incoming else None,length=length))
            self.put('pipe',name,p)
            return dict(shoe=pipe.shoe(p),pieces=p['pieces'])
        p = self.get('pipe',name)
        break_id = t.get('active_break')
        current = self.get('interruption',break_id) if break_id else None
        if action == 'interruption':
            require(placement.overdue(t,self.minute) and (current is None or current.get('resumed')),'NO_NEW_INTERRUPTION')
            self.create('interruption',self.version,dict(trench=name,band=placement.pending_band(t),
                        shoe=pipe.shoe(p), interface=t['interface'], source=t['_version'],
                        last_pour=t['last_pour'],order=t['pour_order'], treatments=[]))
            t['active_break'] = self.version
            self.put('trench',name,t)
            return dict(status='FACT_EXCEPTION',reason='POUR_INTERRUPTED',band=placement.pending_band(t))
        if action == 'treat':
            require(current and d['interruption']==t['active_break'] and not current.get('resumed')
                    and d['order']==current['order'], 'INTERRUPTION_REFERENCE')
            start,end = number(d['start'],0,t['depth']),number(d['end'],0,t['depth'])
            require(start <= number(current['band'][0]) and end >= number(current['band'][1])
                    and d['conflict_free'] is True and d['review_passed'] is True,'TREATMENT_FAILED')
            current['treated_at'] = self.minute
            current['treatments'].append(self.version)
            self.put('interruption',t['active_break'],current)
            return dict(window=[self.minute,self.minute+19],band=current['band'])
        if action == 'close':
            require(number(t['interface']) == 0 and t['depth'] > 0 and t['poured'] and current is None,
                    'WALL_INCOMPLETE')
            t['closed'] = True
            self.put('trench',name,t)
            return dict(coverage=self.coverage(name,t))
        resuming = current and not current.get('resumed')
        if placement.overdue(t,self.minute):
            require(action=='pour' and resuming and placement.window_active(current,self.minute),
                    'POUR_TIMEOUT', last_pour=t['last_pour'])
        require(not resuming or (action=='pour' and placement.window_active(current,self.minute)), 'TREATMENT_REQUIRED')
        interface = number(t['interface'])
        if action == 'remove':
            require(t['poured'] and interface > 0,'REMOVAL_PHASE')
            require(d['piece']==p['pieces'][-1][0] and len(p['pieces'])>1,'PIPE_NOT_TOP')
            require(d['order']==t['pour_order'],'ORDER_REFERENCE')
            limits = self.rule(self.get('pour-order',d['order'])['rule'])['embedment']
            pipe.embedding(p,interface,limits)
            key,length = p['pieces'].pop()
            self.get('pipe-piece',key)
            require(0 <= pipe.shoe(p) <= t['depth'],'SHOE_OUTSIDE')
            embedment = pipe.embedding(p,interface,limits)
            self.put('pipe-piece',key,dict(owner=None,length=length))
            self.put('pipe',name,p)
            self.put('trench',name,t)
            return dict(embedment=embedment,shoe=pipe.shoe(p),pieces=p['pieces'])
        batch_name = identity(d['batch'])
        batch = self.get('batch',batch_name)
        amount = number(d['amount'],0)
        require(0 < amount <= number(batch['remainder']),'BATCH_BALANCE')
        require(d.get('direct',True) is True,'NOT_DIRECT_PLACEMENT')
        first = not t['poured']
        order_name, order = self.order_record('pour-order',name,t['rule'])
        rule = self.rule(order['rule'])
        if first:
            require(t['cage'] and t['finished'], 'FIRST_POUR_DEPENDENCIES')
            cage = self.get('cage',t['cage'])
            require(cage['position']==t['depth'] and d['finish']==t['finished'] and
                    d['cage']==cage['_version'] and d['pipe']==p['_version'],'FIRST_POUR_DEPENDENCIES')
            require(0 <= t['depth']-pipe.shoe(p) <= rule['first_clearance'],'FIRST_SHOE_CLEARANCE')
        else:
            require(d['order']==t['pour_order'],'ORDER_REFERENCE')
            pipe.embedding(p,interface,rule['embedment'])
        t['poured'] = number(t['poured'])+amount
        spill = self.settle(t)
        embedment = pipe.embedding(p,number(t['interface']),rule['embedment'])
        batch['remainder'] = number(batch['remainder'])-amount
        self.put('batch',batch_name,batch)
        self.create('placement',self.version,dict(batch=batch_name,amount=amount,trench=name,order=order_name,
                    interface=t['interface'],shoe=pipe.shoe(p)))
        if first:
            t['first_dependencies'] = dict(finish=d['finish'],cage=d['cage'],pipe=d['pipe'])
        t.update(last_pour=self.minute,pour_order=order_name)
        if current and resuming:
            current['resumed'] = self.version
            self.put('interruption',break_id,current)
        for key, item in self.find('interruption',lambda v: v['trench']==name and v.get('resumed')
                                   and not v.get('covered')):
            if number(t['interface']) <= number(item['band'][0]):
                item['covered'] = self.version
                self.put('interruption',key,item)
                if key == break_id:
                    t['active_break'] = None
        self.put('trench',name,t)
        return dict(interface=t['interface'],height=t['depth']-number(t['interface']),embedment=embedment,
                    remainder=batch['remainder'],spill=spill)

    def breaks(self,name):
        return list(self.find('interruption',lambda item:item['trench']==name))

    def coverage(self,name,trench):
        return handover.coverage(trench,[item for _,item in self.breaks(name)])

    def handover(self, action):
        d,name = self.data,self.target
        if action == 'define-joint':
            left,right = (identity(d[k]) for k in ('left','right'))
            a,b = number(d['start']),number(d['end'])
            l,r = self.get('trench',left),self.get('trench',right)
            require(l['wall']!=r['wall'] and l['datum']==r['datum']==d['datum'] and a<b,'JOINT_DEFINITION')
            joint = dict(left=left,right=right,start=a,end=b,datum=d['datum'])
            self.create('joint-definition',name,joint)
            return joint
        if action == 'wall-close':
            trenches = list(self.find('trench',lambda t:t['wall']==name))
            require(len(trenches)==3 and all(t['closed'] for _,t in trenches),'WALL_INCOMPLETE')
            by_name = {key:t for key,t in trenches}
            joints = list(self.find('joint-definition',lambda j:j['left'] in by_name or j['right'] in by_name))
            for key,joint in joints:
                signed = self.get('joint',key,True)
                versions = [self.get('trench',joint[side])['_version'] for side in ('left','right')]
                require(signed and signed['versions']==versions,'JOINT_NOT_CURRENT', joint=key)
            self.create('wall-handover',name,dict(trenches={k:t['_version'] for k,t in trenches},
                        joints={key:self.get('joint',key)['_version'] for key,_ in joints}))
            return self.entities[self.case,'wall-handover',name]
        joint = self.get('joint-definition',name)
        left,right = joint['left'],joint['right']
        l,r = self.get('trench',left),self.get('trench',right)
        left_rows,right_rows = self.coverage(left,l),self.coverage(right,r)
        versions = [l['_version'],r['_version']]
        common,gaps = handover.compare(left_rows,right_rows,[number(joint[k]) for k in ('start','end')])
        breaks = {}
        for side,trench in [('left',l),('right',r)]:
            breaks[side] = [dict(id=key,version=item['_version'],covered=item.get('covered'),
                                band=[number(z)+trench['datum_depth'] for z in item['band']])
                            for key,item in self.breaks(trench['name'])]
        for gap in gaps:
            a,b = gap['interval']
            gap['pending_bands'] = [dict(side=side,break_id=item['id']) for side in gap['missing']
                                    for item in breaks[side] if not item['covered']
                                    and a < item['band'][1] and item['band'][0] < b]
        result = dict(versions=versions,left=left_rows,right=right_rows,intersection=common,gaps=gaps,breaks=breaks)
        require(not gaps,'JOINT_GAP',**result)
        self.put('joint',name,result)
        return result

    def run(self):
        group,action = self.action.split('.')
        if 'plan' in self.data:
            plan = self.get('plan',identity(self.data['plan']))
            planned = plan['input']
            require(plan['action']==self.action and all(self.data.get(k)==v for k,v in planned.items()),'PLAN_TARGET')
            for kind,name,version in plan['dependencies']:
                entity = self.get(kind,name,True)
                require((entity and entity['_version'])==version,'PLAN_EXPIRED',kind=kind,name=name)
        return getattr(self,group)(action)
