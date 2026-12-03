import copy
import json
import sqlite3

from . import handover, placement
from .service import Event, RULES
from .values import Rejected, encode, identity, integer, number, require


ACTIONS = {
    'trench': 'rule open excavate widen collapse clear remeasure liquid initial-liquid finish'.split(),
    'cage': 'section join lower'.split(),
    'concrete': ('set-pipe receive pour remove interruption treat close '
                 'define-joint joint wall-close').split(),
    'permit': 'witness revoke issue start'.split(),
}
NUMERIC = set('minute sequence depth layer_size length datum_depth layer start end left right '
              'inner_left inner_right amount mass overlap goal limit top duration'.split())


def dump(value):
    return json.dumps(value, default=encode, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',',':'))


def reject_floats(value):
    if isinstance(value,float):
        raise Rejected('INVALID_NUMBER')
    if isinstance(value,list):
        for item in value:
            reject_floats(item)
    if isinstance(value,dict):
        for item in value.values():
            reject_floats(item)


def normalize(data, action):
    reject_floats(data)
    result = dict(data)
    for key in result.keys() & NUMERIC:
        if key in ('left','right') and action.endswith('define-joint'):
            continue
        if action=='cage.section' and key=='top':
            continue
        result[key] = encode(number(result[key]))
    if 'profile' in result and action=='cage.section':
        result['profile'] = [[encode(number(v)) for v in row] for row in result['profile']]
    if 'pieces' in result and action=='concrete.set-pipe':
        result['pieces'] = [dict(row,length=encode(number(row['length']))) for row in result['pieces']]
    if 'band' in result:
        result['band'] = [encode(number(v)) for v in result['band']]
    if 'window' in result and action=='permit.witness':
        result['window'] = [encode(number(v)) for v in result['window']]
    return result


SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY CHECK(version=1));
INSERT OR IGNORE INTO schema_version VALUES(1);
CREATE TABLE IF NOT EXISTS rules(name TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS immutable_rule_update BEFORE UPDATE ON rules
BEGIN SELECT RAISE(ABORT,'immutable rule'); END;
CREATE TRIGGER IF NOT EXISTS immutable_rule_delete BEFORE DELETE ON rules
BEGIN SELECT RAISE(ABORT,'immutable rule'); END;
CREATE TABLE IF NOT EXISTS receipt(
 id INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, result TEXT NOT NULL,
 canonical INTEGER REFERENCES receipt(id));
CREATE TABLE IF NOT EXISTS event(
 receipt INTEGER PRIMARY KEY REFERENCES receipt(id), physical TEXT UNIQUE NOT NULL,
 case_name TEXT NOT NULL, minute INTEGER NOT NULL, sequence INTEGER NOT NULL,
 UNIQUE(case_name,sequence));
CREATE TABLE IF NOT EXISTS used_sequence(
 case_name TEXT, sequence INTEGER, receipt INTEGER REFERENCES receipt(id), PRIMARY KEY(case_name,sequence));
CREATE TABLE IF NOT EXISTS entity_revision(
 case_name TEXT, kind TEXT, name TEXT, receipt INTEGER REFERENCES event(receipt), body TEXT NOT NULL,
 PRIMARY KEY(case_name,kind,name,receipt));
CREATE TABLE IF NOT EXISTS opening(
 name TEXT PRIMARY KEY, body TEXT NOT NULL, result TEXT NOT NULL);
'''


def execute(entities, action, data):
    if action == 'plan':
        proposed = identity(data['action'])
        require(proposed in ('cage.lower','concrete.pour','concrete.remove'), 'INVALID_PLAN_ACTION')
        controls = {'request_id','physical_id','minute','sequence','case','target','plan'}
        inputs = {k:v for k,v in data['input'].items() if k not in controls}
        inputs = normalize(inputs,proposed)
        trial = Event(copy.deepcopy(entities),proposed,dict(inputs, **{k:v for k,v in data.items() if k in controls}))
        verdict = trial.run()
        plan = Event(entities,action,data)
        dependencies = sorted([kind,name,version] for (kind,name),version in trial.dependencies.items()
                              if version != trial.version)
        for case, kind, name in sorted(set(trial.entities)-set(entities)):
            if kind.endswith('-order'):
                dependencies.append([kind,name,None])
        body = dict(action=proposed,input=dict(inputs,target=plan.target),dependencies=dependencies,forecast=verdict)
        plan.create('plan',plan.version,body)
        return body
    group, _, verb = action.partition('.')
    require(verb in ACTIONS.get(group,()),'UNKNOWN_ACTION')
    event = Event(entities,action,data)
    result = event.run()
    result = dict(result)
    result['dependencies'] = [[kind,name,version] for (kind,name),version in sorted(event.dependencies.items())
                              if version != event.version]
    return result


class Book:
    def __init__(self, path, fault=None):
        self.path = path
        self.fault = fault
        self.db = self._connect()

    def _connect(self):
        connection = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    def reopen(self):
        self.db.close()
        self.db = self._connect()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def init(self):
        try:
            self.db.executescript('BEGIN IMMEDIATE;\n'+SCHEMA)
            for key,value in RULES.items():
                self.db.execute('INSERT OR IGNORE INTO rules VALUES(?,?)',(key,dump(value)))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return dict(status='ACCEPTED',schema_version=1)

    def _snapshot(self, case, cutoff=None):
        sql = '''SELECT r.kind,r.name,r.body FROM entity_revision r JOIN event e ON e.receipt=r.receipt
                 WHERE r.case_name=?'''
        args = [case]
        if cutoff is not None:
            sql += ' AND (e.minute,e.sequence)<=(?,?)'
            args.extend(cutoff)
        sql += ' ORDER BY r.receipt'
        return {(case,k,n):json.loads(b) for k,n,b in self.db.execute(sql,args)}

    def _submit(self, action, supplied):
        request = identity(supplied['request_id'])
        invalid = None
        try:
            data = normalize(supplied,action)
            if action == 'plan':
                data['input'] = normalize(data['input'],data['action'])
        except Rejected as exc:
            data,invalid = supplied,exc
        payload = dump([action,data])
        row = self.db.execute('SELECT payload,result FROM receipt WHERE request_id=?',(request,)).fetchone()
        if row:
            return json.loads(row[1]) if row[0]==payload else dict(status='CONFLICT',reason='REQUEST_ID')
        try:
            physical = identity(data['physical_id'])
            case = identity(data.get('case','training'))
            minute,seq = (integer(data[k]) for k in ('minute','sequence'))
            require(max(minute,seq) <= 2**63-1,'OUT_OF_RANGE')
        except (Rejected,KeyError) as exc:
            return self._record(request,payload,dict(status='REJECTED',reason=getattr(exc,'reason','MISSING_FIELD')))[1]
        row = self.db.execute('''SELECT r.id,r.payload,r.result FROM event e JOIN receipt r ON r.id=e.receipt
                                 WHERE e.physical=?''',(physical,)).fetchone()
        if row:
            old_action,old = json.loads(row[1])
            if old_action!=action or {k:v for k,v in old.items() if k!='request_id'} != {
                    k:v for k,v in data.items() if k!='request_id'}:
                return self._record(request,payload,dict(status='CONFLICT',reason='PHYSICAL_ID'))[1]
            return self._record(request,payload,json.loads(row[2]),row[0])[1]
        if self.db.execute('SELECT 1 FROM used_sequence WHERE case_name=? AND sequence=?',(case,seq)).fetchone():
            return self._record(request,payload,dict(status='CONFLICT',reason='SEQUENCE'))[1]
        before = self._snapshot(case)
        entities = copy.deepcopy(before)
        try:
            if invalid:
                raise invalid
            result = execute(entities,action,data)
            result.setdefault('status','ACCEPTED')
        except Rejected as exc:
            result = dict(status='REJECTED',reason=exc.reason,**exc.details)
        except (KeyError,TypeError,ValueError) as exc:
            result = dict(status='REJECTED',reason='INVALID_INPUT',field=str(exc))
        result.update(request_id=request,physical_id=physical,action=action,target=data.get('target'))
        receipt,result = self._record(request,payload,result)
        self.db.execute('INSERT INTO used_sequence VALUES(?,?,?)',(case,seq,receipt))
        if result['status'] == 'REJECTED':
            return result
        self.db.execute('INSERT INTO event VALUES(?,?,?,?,?)',(receipt,physical,case,minute,seq))
        for key, item in entities.items():
            if item != before.get(key):
                self.db.execute('INSERT INTO entity_revision VALUES(?,?,?,?,?)',(*key,receipt,dump(item)))
                if self.fault:
                    self.fault(action,key)
        return result

    def _record(self, request, payload, result, canonical=None):
        body = dump(result)
        cursor = self.db.execute('INSERT INTO receipt(request_id,payload,result,canonical) VALUES(?,?,?,?)',
                                 (request,payload,body,canonical))
        return cursor.lastrowid,json.loads(body)

    def submit(self, action, data):
        try:
            self.db.execute('BEGIN IMMEDIATE')
            result = self._submit(action,data)
            self.db.commit()
            return result
        except (sqlite3.Error,OSError):
            self.db.rollback()
            return dict(status='RETRY_STORAGE',reason='TRANSACTION_ROLLED_BACK')
        except (KeyError,TypeError,Rejected):
            self.db.rollback()
            return dict(status='REJECTED',reason='INVALID_ENVELOPE')
        except BaseException:
            self.db.rollback()
            raise

    def seed(self, credential):
        try:
            name = identity(credential['name'])
            events = [[action,normalize(data,action)] for action,data in credential['events']]
            body = dump(events)
            self.db.execute('BEGIN IMMEDIATE')
            previous = self.db.execute('SELECT body,result FROM opening WHERE name=?',(name,)).fetchone()
            if previous:
                self.db.commit()
                return json.loads(previous[1]) if previous[0]==body else dict(status='CONFLICT',reason='SEED_ID')
            results = []
            for action,data in events:
                result = self._submit(action,data)
                if result['status'] != 'ACCEPTED':
                    self.db.rollback()
                    return dict(status='REJECTED',reason='SEED_EVENT',event=result)
                results.append(result['physical_id'])
            result = dict(status='ACCEPTED',name=name,events=results)
            self.db.execute('INSERT INTO opening VALUES(?,?,?)',(name,body,dump(result)))
            self.db.commit()
            return result
        except (sqlite3.Error,OSError):
            self.db.rollback()
            return dict(status='RETRY_STORAGE',reason='TRANSACTION_ROLLED_BACK')
        except (KeyError,TypeError,ValueError):
            self.db.rollback()
            return dict(status='REJECTED',reason='INVALID_SEED')
        except BaseException:
            self.db.rollback()
            raise

    def show(self, case='training', cutoff=None, at=None, target=None):
        entities = self._snapshot(case,cutoff)
        return self._view(entities,at,target)

    @staticmethod
    def _view(entities, at, target):
        if at is None:
            at = max((v['_order'][0] for v in entities.values()),default=0)
        view = {}
        for (case,kind,name),item in entities.items():
            if target is not None and name!=target:
                continue
            item = dict(item)
            if kind=='plan':
                item['expired'] = any(entities.get((case,group,key),{}).get('_version') != version
                                      for group,key,version in item['dependencies'])
            if kind=='trench':
                breaks = [row for (c,k,_),row in entities.items() if c==case and k=='interruption' and row['trench']==name]
                item['coverage'] = handover.coverage(item,breaks)
                current = entities.get((case,'interruption',item.get('active_break')))
                item['timeout'] = placement.overdue(item,at)
                item['blocked'] = item['timeout'] and not (current and not current.get('resumed') and placement.window_active(current,at))
            if kind=='excavation-permit':
                revoked = {row['witness'] for (c,k,_),row in entities.items()
                           if c==case and k=='witness-revocation'}
                item['evidence_intact'] = all(wid not in revoked for detail in item['sides'].values()
                                              for seg in detail['segments'] for wid in seg['witnesses'])
            view.setdefault(kind,{})[name] = item
        return view

    def audit(self, case='training', cutoff=None):
        self.db.execute('BEGIN')
        try:
            return self._audit(case,cutoff)
        finally:
            self.db.rollback()

    def _audit(self, case, cutoff):
        rows = list(self.db.execute('''SELECT r.payload,r.result,e.receipt FROM receipt r
                    LEFT JOIN event e ON e.receipt=r.id WHERE r.canonical IS NULL ORDER BY r.id'''))
        entities = {}
        receipts = []
        evidence = []
        for payload,result,committed in rows:
            action,data = json.loads(payload)
            if data.get('case','training') != case:
                continue
            try:
                order = tuple(integer(data[k]) for k in ('minute','sequence'))
            except (Rejected, KeyError):
                continue
            if cutoff is not None and order > cutoff:
                continue
            saved = json.loads(result)
            if committed:
                fresh = execute(entities,action,data)
                fresh.setdefault('status','ACCEPTED')
                fresh.update(request_id=data['request_id'],physical_id=data['physical_id'],action=action,target=data['target'])
                if dump(fresh)!=dump(saved):
                    return dict(status='AUDIT_MISMATCH',receipt=saved)
            receipts.append(saved)
            evidence.append(dict(action=action,input=data,committed=committed is not None))
        result = dict(status='ACCEPTED' if dump(sorted(entities.items()))==dump(sorted(self._snapshot(case,cutoff).items()))
                      else 'AUDIT_MISMATCH', receipts=receipts, evidence=evidence, state=self._view(entities,None,None))
        return result
