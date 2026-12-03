from .values import identity, integer, number, require


def section(data):
    length = integer(data['length'], 1)
    profile = []
    end = 0
    for a,b,width,steel in data['profile']:
        a,b = integer(a),integer(b)
        require(a == end and a < b <= length, 'SECTION_PROFILE')
        profile.append([a,b,number(width, 1),number(steel, 0)])
        end = b
    require(end == length, 'SECTION_PROFILE')
    return dict(length=length, mass=number(data['mass'], 0), profile=profile,
                bottom=identity(data['bottom']), top=identity(data['top']))


def join(cage, lower_id, upper_id, lower, upper, overlap):
    require(lower_id != upper_id and lower['top'] == upper['bottom'], 'PORT_TYPE_OR_CYCLE')
    require(0 < overlap < min(lower['length'], upper['length']), 'LAP_LENGTH')
    if cage:
        require(cage['position'] == 0 and cage['sections'][-1][0] == lower_id
                and upper_id not in [name for name, _ in cage['sections']], 'PORT_OCCUPIED')
        offset = cage['length'] - overlap
    else:
        cage = dict(position=0, sections=[[lower_id,0]], length=lower['length'], joints=[])
        offset = lower['length'] - overlap
    cage['sections'].append([upper_id,offset])
    cage['length'] = offset + upper['length']
    cage['joints'].append([lower_id, upper_id, overlap])
    return cage


def dimensions(cage, sections):
    rows = []
    mass = 0
    for name,offset in cage['sections']:
        section = sections[name]
        mass += number(section['mass'])
        rows.extend((a+offset,b+offset,number(w),number(s)) for a,b,w,s in section['profile'])
    cuts = sorted({p for a,b,_,_ in rows for p in (a,b)})
    profile = []
    for a,b in zip(cuts,cuts[1:]):
        covering = [(w,s) for lo,hi,w,s in rows if lo <= a < hi]
        profile.append((a,b,max(w for w,_ in covering),sum(s for _,s in covering)))
    return mass, profile
