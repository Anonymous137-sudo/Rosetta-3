"""Offline known-answer plans. No RTL imports, trace inputs or guest execution hooks."""
from dataclasses import dataclass

REGS = "ax cx dx bx sp bp si di".split()
ROM = 0xfffffff0
RAM = 1 << 20

# Explicit stimuli, never decoded from the observed instruction stream.
# Each MOV is a (register number, literal) pair. Stack operations name registers.
PLANS = {
    "basic": [(4,0x303),(0,0xbeef),"push ax","pop dx"],
    "lifo": [(4,0x400),(1,0x1234),(3,0xabcd),"push cx","push bx","pop si","pop di"],
    "push_sp": [(4,0x3457),"push sp","pop bx"],
    "pop_sp": [(4,0x201),"pop sp"],
    "odd": [(4,0x201),"pop bp","push bp","pop ax"],
    "wrap": [(6,0xf01d),"push si","pop di"],
    "push_limit": [(4,1),"push sp"],
    "pop_limit": [(4,0xffff),"pop cx"],
    "push_cross": [(4,0x1001),"push sp"],
    "pop_cross": [(4,0xfff),"pop bx"],
    "push_gap": [(4,0x1200),"push sp"],
    "pop_gap": [(4,0x1200),"pop di"],
    "rom_write": [(4,0xfff2),"push sp"],
    "rom_read": [(4,0xfff0),"pop ax"],
}
for i,reg in enumerate(REGS):
    PLANS["reg_"+reg] = ([(4,0x480)] + ([] if i == 4 else [(i,0xa100+i)]) +
                         ["push "+reg] + ([] if i == 4 else [(i,0x2222)]) + ["pop "+reg])
BENCH = ("basic","lifo","push_sp","pop_sp","odd","wrap")
EVENTS = ("fetch","write_early","write_due","after_write","read_early","read_due")


# Reuse the same register programs with distinct upper halves and nonzero SS.
SEEDED = tuple("seed_"+r for r in REGS)
for r in REGS:
    PLANS["seed_"+r] = PLANS["reg_"+r]


def capacity(name):
    return 4096 if name.endswith(("_gap","_cross")) else RAM


def segment(name):
    if name in SEEDED:
        return 0x30000
    return 0xffff0000 if name.startswith("rom_") else 0


def encoding(step):
    if isinstance(step,tuple):
        return bytes([0xb8+step[0]]) + step[1].to_bytes(2,"little")
    if step == "hlt":
        return b"\xf4"
    action,reg = step.split()
    return bytes([{"push":0x50,"pop":0x58}[action]+REGS.index(reg)])


def image(name):
    data = b"".join(encoding(s) for s in PLANS[name]+["hlt"])
    if len(data)>16:
        raise ValueError(name)
    return data.ljust(16,b"\x90")


@dataclass
class Answer:
    rows: list
    journal: list
    ram: bytearray
    reset_at: int
    counts: dict


def predict(name,lat,event=None):
    if event and (name!="basic" or event not in EVENTS):
        raise ValueError(event)
    seed = [(0xa000+i)<<48 for i in range(8)] if name in SEEDED else [0]*8
    flags = 0x0ed7 if name in SEEDED else 2
    rom = image(name)
    ram = bytearray(capacity(name))
    ram[0x201:0x203] = b"\xff\x7f"
    rows, journal = [], []
    counts = dict(accepted=0,completed=0,cancelled=0,writes=0,faults=0,commits=0)
    reset_at = 0
    cycle = 0
    pending = None
    g = [0]*8
    ip = 0xfff0

    def sample(kind="",req=(),response=(),commit=0,stop=None):
        nonlocal cycle,pending
        if kind:
            journal.append([str(x) for x in (len(rows)+1,kind,*req,*response)])
        if kind=="A":
            counts["accepted"]+=1
            pending=req
        elif kind=="C":
            counts["completed"]+=1
            counts["faults"]+=response[0]
            counts["writes"]+=req[1]*(1-response[0])
            pending=None
        elif kind=="X":
            counts["cancelled"]+=1
            pending=None
        counts["commits"]+=commit
        row=dict(boot=boot,cycle=cycle,reset=int(kind in ("X","R")),
                 eip=ip,fetch=(0xffff0000+ip)&0xffffffff,flags=flags,cs=0xf000,
                 cs_base=0xffff0000,ds=0,ds_base=0,unsupported=0,unsupported_byte=0,
                 fetch_fault=0,commit=commit,pending=int(pending is not None),
                 halted=int(stop=="hlt"),data_fault=int(stop=="data"),
                 segment_fault=int(stop=="segment"))
        row.update({"r"+reg:value for reg,value in zip(REGS,g)})
        row.update({k:v for k,v in counts.items() if k!="commits"})
        row.update({f"ram{a:x}":ram[a] for a in (513,514,515,516,769,770)})
        rows.append(row)
        cycle+=1

    class InjectReset(Exception):
        pass

    def interrupt(label):
        if not reset_at and event and event==label:
            raise InjectReset

    def issue(req,label):
        sample("A",req)
        interrupt("fetch" if label=="fetch" else label+"_early")
        for _ in range(lat-1):
            sample()
        interrupt(label+"_due")

    for boot in range(1 if event else 2):
        cycle=0
        while True:
            g=seed.copy()
            ip=0xfff0
            sample("X" if pending else "R",pending or ())
            try:
                for step in PLANS[name]+["hlt"]:
                    code=encoding(step)
                    for j,b in enumerate(code):
                        req=(0xffff0000+ip+j,0,1,0)
                        issue(req,"fetch")
                        sample("C",req,(0,b))
                    if step=="hlt":
                        ip+=1
                        sample(commit=1,stop="hlt")
                        break
                    if isinstance(step,tuple):
                        g[step[0]]=(g[step[0]]&~65535)|step[1]
                        ip+=3
                        sample(commit=1)
                        continue
                    op,reg=step.split()
                    idx=REGS.index(reg)
                    push=op=="push"
                    sp=g[4]&65535
                    offset=(sp-2)&65535 if push else sp
                    if offset+1>65535:
                        sample(stop="segment")
                        break
                    addr=segment(name)+offset
                    value=g[idx]&65535 if push else 0
                    req=(addr,int(push),3,value)
                    issue(req,"write" if push else "read")
                    in_ram=addr+1<len(ram)
                    in_rom=ROM<=addr and addr+1<=0xffffffff
                    if not in_ram and (push or not in_rom):
                        sample("C",req,(1,0),stop="data")
                        break
                    result=0
                    if push:
                        ram[addr:addr+2]=value.to_bytes(2,"little")
                        g[4]=(g[4]&~65535)|offset
                    else:
                        data=ram[addr:addr+2] if in_ram else rom[addr-ROM:addr-ROM+2]
                        result=int.from_bytes(data,"little")
                        g[4]=(g[4]&~65535)|((sp+2)&65535)
                        g[idx]=(g[idx]&~65535)|result
                    ip+=1
                    sample("C",req,(0,result),commit=1)
                    if push:
                        interrupt("after_write")
                break
            except InjectReset:
                reset_at=cycle
                # The next sample resets the CPU. Completed RAM writes survive.
    if event and not reset_at:
        raise ValueError("Unreached event "+event)
    return Answer(rows,journal,ram,reset_at,counts)


def per_boot(name,lat):
    commands=PLANS[name]+["hlt"]
    size=sum(len(encoding(s)) for s in commands)
    pushes=sum(str(s).startswith("push ") for s in commands)
    pops=sum(str(s).startswith("pop ") for s in commands)
    tx=size+pushes+pops
    active=2*tx+len(commands)-pushes-pops
    return dict(cycles=1+active+(lat-1)*tx,active_cycles=active,
                reset_cycles=1,stalled_cycles=(lat-1)*tx,halted_cycles=0,
                stopped_cycles=0,commits=len(commands),transactions=tx,
                read_bytes=size+2*pops,write_bytes=2*pushes)
