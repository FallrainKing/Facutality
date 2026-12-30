"""Exhaust the abstract transition graph. Python 3.10+, standard library only."""
from collections import deque, Counter, defaultdict
from dataclasses import dataclass, replace as change
import json

@dataclass(frozen=True)
class State:
    room: str = 'running'
    planned: bool = False
    seats: tuple = ('ready', 'ready')
    insert: str = 'none'
    version: int = 0
    query: str = ''
    unknown: bool = False
    partial_note: bool = False

CLOSED = {'done', 'partial'}

def successors(s, fault=''):
    def step(**kw):
        return change(s, **kw)
    if s.room in ('running', 'paused', 'answering'):
        yield 'stop', step(room='stopped')
    if s.room in ('running', 'paused') and s.insert == 'none':
        yield 'insert', step(insert='queued')
    if s.room == 'paused':
        yield 'resume', step(room='running')
    if s.room == 'running':
        yield 'pause', step(room='paused')
        yield 'unknown', step(room='failed', unknown=True)
        yield 'local_failure', step(room='failed')
        if not s.planned:
            yield 'plan', step(planned=True)
        else:
            for seat, phase in enumerate(s.seats):
                for result in {'ready': ('working',),'working': ('partial','done')}.get(phase, ()):
                    members = list(s.seats)
                    members[seat] = result
                    yield 'seat%d.%s' % (seat+1,result), step(seats=tuple(members))
            if s.insert == 'queued':
                yield 'respond', step(insert='handled')
            if (set(s.seats) <= CLOSED or fault == 'early') and (s.insert != 'queued' or fault == 'skip'):
                yield 'publish', step(room='complete',version=1,
                    partial_note='partial' in s.seats and fault != 'inflate')
    if s.room == 'failed' and (not s.unknown or fault == 'retry'):
        seats = tuple('ready' if phase == 'working' else phase for phase in s.seats)
        yield 'retry', step(room='running', seats=seats)
    if s.room == 'complete' and s.version < 2:
        for action in ('follow','supplement'):
            yield action, step(room='answering', query=action)
    if s.room == 'answering':
        yield 'answer_failed', step(room='complete', query='')
        delta = int(s.query == 'supplement' or fault == 'increment')
        yield 'reply', step(room='complete', query='', version=s.version+delta)
    if s.room == 'stopped' and fault == 'late':
        yield 'resume', step(room='running')

def violation(s,a,t):
    if s.room == 'stopped': return 'stop is terminal'
    if s.unknown and a == 'retry': return 'retry with unconfirmed receipt'
    if a.startswith('seat') and (not s.planned or s.room != 'running'):
        return 'dispatch without active plan'
    if (t.version or t.room=='complete') and not set(t.seats) <= CLOSED:
        return 'published before both deliveries'
    if t.version and t.insert == 'queued': return 'queued insertion omitted'
    if t.version and ('partial' in t.seats) != t.partial_note: return 'partial status lost'
    expected = int(a == 'publish' or (a == 'reply' and s.query == 'supplement'))
    if t.version != s.version + expected: return 'invalid version change'
    if any(x in CLOSED and x != y for x,y in zip(s.seats,t.seats)):
        return 'sealed delivery changed'
    if t.room == 'answering' and not t.version: return 'question without report'
    if s.room == 'paused' and a not in ('stop','resume','insert'): return 'advance while paused'

def explore(fault=''):
    start=State()
    q=deque([start])
    trace={start:[]}
    incoming=defaultdict(set)
    labels=Counter()
    while q:
        s=q.popleft()
        any_step=False
        for action,t in successors(s, fault):
            any_step=True
            labels[action]+=1
            cause=violation(s,action,t)
            if cause:
                return dict(reason=cause, counterexample=trace[s]+[action])
            incoming[t].add(s)
            if t not in trace:
                trace[t]=trace[s]+[action]
                q.append(t)
        if not any_step and s.room not in ('failed','complete','stopped'):
            raise AssertionError(('dead end',trace[s]))
    ok={s for s in trace if s.room=='complete'}
    q=deque(ok)
    while q:
        for p in incoming[q.popleft()]:
            if p not in ok:
                ok.add(p)
                q.append(p)
    expected={s for s in trace if s.room!='stopped' and not s.unknown}
    if ok!=expected: raise AssertionError('progress path missing')
    return dict(states=len(trace), transitions=sum(labels.values()), actions=dict(labels),
                can_reach_report=len(ok), first_report_states=sum(s.version==1 and s.room=='complete' for s in trace),
                revision_states=sum(s.version==2 and s.room=='complete' for s in trace),
                violations=0)

if __name__=='__main__':
    stats=explore()
    if 'reason' in stats:raise SystemExit(str(stats))
    tests={k:explore(k) for k in ('early','skip','inflate','retry','increment','late')}
    if any('counterexample' not in r for r in tests.values()):raise SystemExit('missed negative control')
    print(json.dumps(dict(result=stats, negative_controls=tests),indent=2))
