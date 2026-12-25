"""Offline architectural predictions from independent known-answer ROM bytes."""
from stack_oracle import Answer, REGS, RAM, ROM

HEX = {
    "wrap_call": "eb0bc390909090909090909090e8f2ff",
    "adjust4": "bc0303e80100f4c20400",
    "cs_split": "eb0790909090909090e9",
    "forward": "eb03909090f4",
    "back8": "eb01f4ebfd",
    "back16": "e90100f4e9fcff",
    "zero": "eb00e90000f4",
    "counter": "b80c002d010075fbf4",
    "invoke": "bc0303e80100f4c3",
    "nested": "e80100f4e80100c3c3",
    "adjust": "bc0303e80100f4c2feff",
    "call_back": "eb01c3e8fcfff4",
    "call_loop": "b80500e806002d010075f8f4c3",
    "wrap_target": "eb0e",
    "wrap_halt": "eb0d90909090909090909090909090f4",
    "split": "eb0d90909090909090909090909090e9",
    "cs_jmp": "eb0a",
    "cs_taken": "750a",
    "cs_untaken": "740af4",
    "cs_call": "e80900",
    "cs_ret": "b8ffff50c3",
    "ss_call": "bc0100e80000f4",
    "ss_ret": "bcffffc3",
    "call_gap": "bc0012e80000f4",
    "ret_gap": "bc0012c3",
    "rom_call": "bcf2ffe80000f4",
    "ret_unmapped": "c3",
    "seed_call": "bc0303e80100f4c3",
    "jo_2": "b802002d01007003bb5713f4",
    "jo_32768": "b800802d01007003bb5713f4",
    "jno_2": "b802002d01007103bb5713f4",
    "jno_32768": "b800802d01007103bb5713f4",
    "jb_2": "b802002d01007203bb5713f4",
    "jb_0": "b800002d01007203bb5713f4",
    "jae_2": "b802002d01007303bb5713f4",
    "jae_0": "b800002d01007303bb5713f4",
    "je_2": "b802002d01007403bb5713f4",
    "je_1": "b801002d01007403bb5713f4",
    "jne_2": "b802002d01007503bb5713f4",
    "jne_1": "b801002d01007503bb5713f4",
    "jbe_2": "b802002d01007603bb5713f4",
    "jbe_0": "b800002d01007603bb5713f4",
    "ja_2": "b802002d01007703bb5713f4",
    "ja_0": "b800002d01007703bb5713f4",
    "js_2": "b802002d01007803bb5713f4",
    "js_0": "b800002d01007803bb5713f4",
    "jns_2": "b802002d01007903bb5713f4",
    "jns_0": "b800002d01007903bb5713f4",
    "jp_2": "b802002d01007a03bb5713f4",
    "jp_1": "b801002d01007a03bb5713f4",
    "jnp_2": "b802002d01007b03bb5713f4",
    "jnp_1": "b801002d01007b03bb5713f4",
    "jl_2": "b802002d01007c03bb5713f4",
    "jl_0": "b800002d01007c03bb5713f4",
    "jge_2": "b802002d01007d03bb5713f4",
    "jge_0": "b800002d01007d03bb5713f4",
    "jle_2": "b802002d01007e03bb5713f4",
    "jle_1": "b801002d01007e03bb5713f4",
    "jg_2": "b802002d01007f03bb5713f4",
    "jg_1": "b801002d01007f03bb5713f4",
}
BENCH = ("counter","call_loop","nested","invoke")
EVENTS = ("fetch","write_early","write_due","after_write","read_early","read_due")


def image(name):
    return bytes.fromhex(HEX[name]).ljust(16,b"\x90")


def capacity(name):
    return 4096 if name.endswith("_gap") else RAM


def segment(name):
    return {"rom_call":0xffff0000,"seed_call":0x30000}.get(name,0)


def condition(n,flags):
    c,p,z,s,o = [bool(flags & (1<<b)) for b in (0,2,6,7,11)]
    return (o,not o,c,not c,z,not z,c or z,not c and not z,
            s,not s,p,not p,s!=o,s==o,z or s!=o,not z and s==o)[n]


def sub_flags(a,b,f):
    out=(a-b)&65535
    signed=lambda v:v-65536 if v>=32768 else v
    overflow=not -32768<=signed(a)-signed(b)<=32767
    bits=(a<b,bin(out&255).count("1")%2==0,(a&15)<(b&15),out==0,out>=32768,overflow)
    return (f&~0x8d5)|sum(int(v)<<i for i,v in zip((0,2,4,6,7,11),bits))


def predict(name,lat,event=None,boots=2):
    limit=0xfff9 if name.startswith("cs_") else 65535
    seeded=name=="seed_call"
    seed=[(0xa000+i)<<48 for i in range(8)] if seeded else [0]*8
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
                 fetch_fault=int(stop=="fetch"),commit=commit,pending=int(pending is not None),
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

    class Terminal(Exception):
        pass

    def fetch(offset):
        if offset>limit:
            sample(stop="segment")
            raise Terminal
        address=0xffff0000+offset
        req=(address,0,1,0)
        issue(req,"fetch")
        if address<ROM:
            sample("C",req,(1,0),stop="fetch")
            raise Terminal
        byte=rom[address-ROM]
        sample("C",req,(0,byte))
        return byte

    decisions=[]
    for boot in range(boots):
        cycle=0
        while True:
            ip=0xfff0
            g=seed.copy()
            flags=0xed7 if seeded else 2
            sample("X" if pending else "R",pending or ())
            try:
                for _ in range(128):
                    op=fetch(ip)
                    jcc=0x70<=op<=0x7f
                    length=2 if jcc or op==0xeb else 1 if op in (0xc3,0xf4,0x50) else 3
                    raw=bytes(fetch(ip+j) for j in range(1,length))
                    arg=int.from_bytes(raw,"little")
                    seq=(ip+length)&65535
                    if op==0xf4:
                        ip=seq
                        sample(commit=1,stop="hlt")
                        break
                    if op in (0xb8,0xbb,0xbc,0x2d):
                        index=0 if op==0x2d else op-0xb8
                        if op==0x2d:
                            lhs=g[0]&65535
                            flags=sub_flags(lhs,arg,flags)
                            arg=(lhs-arg)&65535
                        g[index]=(g[index]&~65535)|arg
                        ip=seq
                        sample(commit=1)
                        continue
                    dest=seq
                    if jcc or op in (0xe8,0xe9,0xeb):
                        take=not jcc or condition(op&15,flags)
                        if jcc:
                            decisions.append((op,take))
                        if take:
                            dest=(seq+int.from_bytes(raw,"little",signed=True))&65535
                        if dest>limit:
                            sample(stop="segment")
                            break
                        if op!=0xe8:
                            ip=dest
                            sample(commit=1)
                            continue
                    if op not in (0xe8,0x50,0xc2,0xc3):
                        raise ValueError((name,ip,op))
                    write=op in (0xe8,0x50)
                    sp=g[4]&65535
                    offset=(sp-2)&65535 if write else sp
                    if offset==65535:
                        sample(stop="segment")
                        break
                    addr=segment(name)+offset
                    payload=seq if op==0xe8 else (g[0]&65535) if write else 0
                    req=(addr,int(write),3,payload)
                    issue(req,"write" if write else "read")
                    if addr+1>=len(ram) and (write or addr<ROM or addr>=0xffffffff):
                        sample("C",req,(1,0),stop="data")
                        break
                    result=0
                    if write:
                        ram[addr:addr+2]=payload.to_bytes(2,"little")
                        new_sp=offset
                    else:
                        pair=ram[addr:addr+2] if addr<ROM else rom[addr-ROM:addr-ROM+2]
                        result=int.from_bytes(pair,"little")
                        if result>limit:
                            sample("C",req,(0,result),stop="segment")
                            break
                        dest=result
                        new_sp=(sp+2+(arg if op==0xc2 else 0))&65535
                    g[4]=(g[4]&~65535)|new_sp
                    ip=dest
                    sample("C",req,(0,result),commit=1)
                    if write:
                        interrupt("after_write")
                else:
                    raise ValueError("Nonterminating fixture "+name)
                break
            except Terminal:
                break
            except InjectReset:
                reset_at=cycle
    if event and (not reset_at or boots!=1):
        raise ValueError("Bad reset schedule")
    answer=Answer(rows,journal,ram,reset_at,counts)
    answer.decisions=decisions
    return answer


def per_boot(name,lat):
    plan=predict(name,lat,boots=1)
    if not plan.rows[-1]["halted"]:
        raise ValueError(name)
    tx=plan.counts["completed"]
    writes=plan.counts["writes"]
    reads=sum(int(line[4]) for line in plan.journal
              if line[1]=="C" and line[3]=="0" and line[4]=="1")
    reads+=2*sum(line[1]=="C" and line[3]=="0" and line[4]=="3" for line in plan.journal)
    stalls=tx*(lat-1)
    return dict(cycles=len(plan.rows),active_cycles=len(plan.rows)-1-stalls,
                stalled_cycles=stalls,reset_cycles=1,halted_cycles=0,stopped_cycles=0,
                commits=plan.counts["commits"],transactions=tx,read_bytes=reads,
                write_bytes=2*writes)
