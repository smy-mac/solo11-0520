from .values import identity, integer, require


def install(data, depth):
    top = integer(data['top'], -depth)
    pieces = [[identity(row['id']),integer(row['length'],1)] for row in data['pieces']]
    require(pieces and len({name for name,_ in pieces}) == len(pieces), 'PIPE_ID_REUSED')
    pipe = dict(top=top,pieces=pieces)
    require(0 <= shoe(pipe) <= depth, 'SHOE_OUTSIDE')
    return pipe


def shoe(pipe):
    return pipe['top'] + sum(length for _,length in pipe['pieces'])


def embedding(pipe, interface, limits):
    value = shoe(pipe)-interface
    require(limits[0] <= value <= limits[1], 'EMBEDMENT', embedment=value)
    return value
