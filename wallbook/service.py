from . import assembly, handover, immersion, liquid, pipe, placement, profile
from .values import Rejected, identity, integer, integral, number, require


RULES = {'training-v1': {'minimum_gap': 55, 'embedment': [850,1900], 'first_clearance': 240}}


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
        spill = liquid.settle(trench,steel)
        if spill:
            self.create('overflow',self.version,dict(trench=trench.get('name', self.target), amount=spill))
        trench.update(debris=profile.debris_volume(trench), hook_load=mass-integral(
            steel,number(trench['surface']),number(trench['interface'])))
        return spill

    def rule(self, name):
        return RULES[name] if name in RULES else self.get('rule-revision', name)['limits']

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
            if action == 'initial-liquid':
                require(not any(t[key] for key in ('initial_liquid','added','drained','overflow','liquid'))
                        and 'opening_liquid' not in t, 'INITIAL_LIQUID_EXISTS')
                t.update(initial_liquid=amount,liquid=amount,opening_liquid=self.version)
            elif d['direction'] == 'add':
                t['added'] = number(t['added'])+amount
                t['liquid'] = number(t['liquid'])+amount
            else:
                require(d['direction']=='drain' and amount <= number(t['liquid']), 'DRAIN_AMOUNT')
                t['drained'] = number(t['drained'])+amount
                t['liquid'] = number(t['liquid'])-amount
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

    def placement_intervals(self, trench_name):
        """Reconstruct each accepted placement's local half-open band [post,pre) from
        the committed placement entities, in ledger entry order. Same-minute pours keep
        their committed sequence via entity order. The first placement starts at the
        trench bottom."""
        rows = [item for _, item in self.find('placement', lambda v: v['trench'] == trench_name)]
        intervals = []
        previous = None
        depth = self.get('trench', trench_name)['depth']
        for item in rows:
            post = number(item['interface'])
            pre = depth if previous is None else number(previous['interface'])
            intervals.append((item['_version'], post, pre))
            previous = item
        return intervals

    def uncovered_local(self, trench, intervals):
        """Effective local coverage of half-open intervals after subtracting every
        uncovered interruption band. Mirrors handover.coverage semantics."""
        covered = [[number(a), number(b)] for a, b in intervals]
        for _, item in self.breaks(trench['name']):
            if not item.get('covered'):
                covered = handover.subtract(covered, [number(p) for p in item['band']])
        return covered

    def valid_witness(self, witness_id):
        witness = self.get('curing-witness', witness_id)
        revoked = self.find('witness-revocation', lambda v: v['witness'] == witness_id)
        return witness, not any(True for _ in revoked)

    def permit_side(self, trench_name, band):
        """Evaluate one side's local application band. Returns atomic segments keyed to
        the concrete placement actually covering each depth, or coverage failures."""
        trench = self.get('trench', trench_name)
        offset = number(trench['datum_depth'])
        local = [number(band[0]) - offset, number(band[1]) - offset]
        require(local[0] < local[1], 'PERMIT_BAND')
        intervals = self.placement_intervals(trench_name)
        covered = self.uncovered_local(trench, [(post, pre) for _, post, pre in intervals])
        gaps = [local]
        for interval in covered:
            gaps = handover.subtract(gaps, interval)
        failures = [dict(interval=[a, b], reason='COVERAGE_MISSING') for a, b in gaps]
        duration = number(self.data['duration'])
        pieces = []
        for placement_id, post, pre in intervals:
            lo, hi = max(post, local[0]), min(pre, local[1])
            if lo >= hi:
                continue
            # Keep only the effectively covered fraction of this placement segment;
            # uncovered interruption depth is reported separately as COVERAGE_MISSING
            # and must not also accrue a curing shortfall.
            missing_here = [[lo, hi]]
            for interval in covered:
                missing_here = handover.subtract(missing_here, interval)
            curing_parts = [[lo, hi]]
            for gap in missing_here:
                curing_parts = handover.subtract(curing_parts, gap)
            for clo, chi in curing_parts:
                witnesses = []
                for witness_id, item in self.find(
                        'curing-witness', lambda v: v['trench'] == trench_name
                        and v['placement'] == placement_id):
                    witness, live = self.valid_witness(witness_id)
                    if live and number(witness['band'][0]) <= clo and chi <= number(witness['band'][1]):
                        witnesses.append((witness_id, witness))
                windows = handover.union_windows((w['window'] for _, w in witnesses))
                run = max((b - a for a, b in windows), default=0)
                if run < duration:
                    failures.append(dict(interval=[clo, chi], reason='CURING_SHORTFALL',
                                         placement=placement_id, continuous=run, required=duration))
                pieces.append(dict(placement=placement_id, local=[clo, chi],
                                   common=[clo + offset, chi + offset],
                                   witnesses=sorted(wid for wid, _ in witnesses), windows=windows,
                                   ok=run >= duration))
        return pieces, failures, offset

    def permit(self, action):
        d, name = self.data, self.target
        if action == 'witness':
            trench = self.get('trench', identity(d['trench']))
            placement = self.get('placement', identity(d['placement']))
            require(placement['trench'] == trench['name'], 'WITNESS_PLACEMENT')
            start, end = number(d['window'][0]), number(d['window'][1])
            require(start < end, 'WITNESS_WINDOW')
            band_a, band_b = number(d['band'][0]), number(d['band'][1])
            require(band_a < band_b, 'PERMIT_BAND')
            post, pre = number(placement['interface']), self.placement_prior_interface(placement)
            require(post <= band_a and band_b <= pre, 'WITNESS_BAND', interval=[post, pre])
            require(start >= placement['_order'][0] and end <= self.minute, 'WITNESS_WINDOW')
            item = dict(trench=trench['name'], placement=placement['_version'], band=[band_a, band_b],
                        window=[start, end])
            self.create('curing-witness', self.version, item)
            return dict(status='ACCEPTED', **item)
        if action == 'revoke':
            witness = self.get('curing-witness', name)
            duplicate = self.find('witness-revocation', lambda v: v['witness'] == name)
            require(not any(True for _ in duplicate), 'WITNESS_REVOKED')
            item = dict(witness=name, trench=witness['trench'], placement=witness['placement'])
            self.create('witness-revocation', self.version, item)
            return dict(status='ACCEPTED', **item)
        if action == 'issue':
            joint = self.get('joint-definition', name)
            permit_name = identity(d['permit'])
            band = [number(d['band'][0]), number(d['band'][1])]
            require(band[0] < band[1], 'PERMIT_BAND')
            require(number(joint['start']) <= band[0] and band[1] <= number(joint['end']), 'PERMIT_BAND')
            duration = number(d['duration'], 1)
            sides = {}
            failures = []
            for side, trench_name in (('left', joint['left']), ('right', joint['right'])):
                pieces, side_failures, offset = self.permit_side(trench_name, band)
                sides[side] = dict(trench=trench_name, datum_depth=offset, segments=pieces)
                failures.extend(dict(side=side, **row) for row in side_failures)
            require(not failures, 'PERMIT_NOT_QUALIFIED', band=band, duration=duration,
                    sides=sides, failures=failures)
            item = dict(joint=name, band=band, duration=duration, sides=sides, used=None)
            self.create('excavation-permit', permit_name, item)
            return dict(status='ACCEPTED', permit=permit_name, joint=name, band=band,
                        duration=duration, sides=sides)
        permit = self.get('excavation-permit', name)
        require(permit.get('used') is None, 'PERMIT_USED', start=permit.get('used'))
        for side, detail in permit['sides'].items():
            for segment in detail['segments']:
                for witness_id in segment['witnesses']:
                    _, live = self.valid_witness(witness_id)
                    require(live, 'PERMIT_EVIDENCE_REVOKED', side=side, witness=witness_id)
        evidence = {side: [dict(placement=seg['placement'], local=seg['local'], witnesses=seg['witnesses'])
                           for seg in detail['segments']]
                    for side, detail in permit['sides'].items()}
        item = dict(permit=name, joint=permit['joint'], band=permit['band'], evidence=evidence)
        self.create('side-excavation-start', self.version, item)
        permit['used'] = self.version
        self.put('excavation-permit', name, permit)
        return dict(status='ACCEPTED', start=self.version, permit=name, joint=permit['joint'],
                    band=permit['band'], evidence=evidence)

    def placement_prior_interface(self, placement):
        """Local pre-pour interface of a placement: the previous placement's post-pour
        interface, or the trench bottom for the first placement."""
        for placement_id, _, pre in self.placement_intervals(placement['trench']):
            if placement_id == placement['_version']:
                return pre
        raise Rejected('WITNESS_PLACEMENT')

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
