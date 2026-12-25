"""Generate testbench expectations only. Never imported into processor execution."""
from itertools import product

LOW = (0xa55a,0x1357,0x5678,0xfff0,0x1111,0x0100,0x0020,0x0040)
TERMS = ((3,6),(3,7),(5,6),(5,7),(6,),(7,),(5,),(3,))


def vector(op, mod, reg, rm, disp):
    direct = mod == 0 and rm == 6
    size = 2 if direct or mod == 2 else int(mod == 1)
    packet = bytes([op, mod*64 + reg*8 + rm]) + disp.to_bytes(size, "little")
    pa = dst = value = stack = 0
    if mod == 3:
        src,dst = (reg,rm) if op == 0x89 else (rm,reg)
        kind,value = 0,LOW[src]
    else:
        terms = () if direct else TERMS[rm]
        stack = int(5 in terms)
        bias = int.from_bytes(packet[2:], "little", signed=(size==1))
        offset = (sum(LOW[i] for i in terms) + bias) % 65536
        pa = (0x30000 if stack else 0x10000) + offset
        if offset+1 > (65534 if stack else 65535):
            kind = 3
        elif op == 0x89:
            kind,value = 2,LOW[reg]
        else:
            kind,dst,value = 1,reg,0xc39a
    return (int.from_bytes(packet,"little"),len(packet),kind,pa,dst,value,stack)


def generate(path):
    rows=[]
    for op,mod,reg,rm in product((0x89,0x8b),range(4),range(8),range(8)):
        if mod == 0 and rm == 6:
            values=(0,0x1234,0xfffe,0xffff)
        elif mod == 1:
            values=(0,1,0x7f,0x80,0xff)
        elif mod == 2:
            base=sum(LOW[i] for i in TERMS[rm])
            values=(0x1234,0x8001,0xffff,*((x-base)%65536 for x in (0,0xfffd,0xfffe,0xffff)))
        else:
            values=(0,)
        for disp in values:
            rows.append(vector(op,mod,reg,rm,disp))
    if sum(row[2]==0 for row in rows)!=128:
        raise RuntimeError("Register coverage failure")
    path.write_text("".join(" ".join(format(x,"x") for x in row)+"\n" for row in rows))
    return dict(vectors=len(rows), register_direct=128, encodings=512,
                loads=sum(row[2]==1 for row in rows),stores=sum(row[2]==2 for row in rows),
                limit_faults=sum(row[2]==3 for row in rows))
