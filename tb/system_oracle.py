"""R3-016 architectural checks on settled samples and external transactions."""
import csv
import struct
from dataclasses import dataclass

RESET = 0x60000010
# vector, selector error, implementation diagnostic reason
FAULTS = {
    2: (11,8,17), 3: (13,8,16), 4: (13,8,16), 5: (13,0,18),
    6: (13,0,9), 7: (11,16,17), 8: (12,24,17), 9: (13,0,6),
    10: (13,0,14), 11: (13,12,15), 12: (13,8,16), 13: (13,0,14),
14: (13,24,16), 15: (13,0,20), 16: (13,0,20), 17: (6,0,7),
    18: (6,0,19), 20: (6,0,4), 21: (6,0,7), 22: (255,0,8),
    24: (12,0,10), 25: (13,8,15), 26: (13,8,16), 27: (13,0,9),
    30: (13,0,6), 31: (13,0,6), 32: (13,0,6), 33: (13,16,16)
}


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


@dataclass(frozen=True)
class Descriptor:
    base: int
    limit: int
    access: int
    flags: int

    @classmethod
    def unpack(cls, data):
        size, low, mid, access, high, top = struct.unpack("<HHBBBB", data)
        units = 4096 if high & 128 else 1
        length = (size + (high % 16)*65536 + 1)*units
        return cls(low + mid*65536 + top*16777216, length-1, access, high//16)

    def permits(self, segment, rpl, cpl=0):
        typ = self.access % 16
        level = self.access // 32 % 4
        if self.access & 0x90 != 0x90 or self.flags & 2:
            return False
        if segment == "ss":
            return typ in (2,3,6,7) and rpl == level == cpl
        if segment == "cs":
            if typ in (12,13,14,15):
                return level <= cpl
            return typ >= 8 and rpl <= cpl == level
        return typ in (14,15) or (typ in (*range(8),10,11) and level >= max(cpl,rpl))

    def linear(self, offset, size, write=False):
        typ = self.access % 16
        ceiling = 2**(32 if self.flags & 4 else 16)
        offsets = range(self.limit+1, ceiling) if 4 <= typ < 8 else range(self.limit+1)
        if not self.access & 128 or (write and typ not in (2,3,6,7)):
            raise ValueError("inaccessible segment")
        if typ in (8,9,12,13) or offset not in offsets or offset+size-1 not in offsets:
            raise ValueError("segment bounds or read permission")
        return (self.base + offset) % 2**32


def resolve(ram, table, limit, selector, segment):
    index, low = divmod(selector, 8)
    ti, rpl = divmod(low, 4)
    check(not ti and index and 8*(index+1) <= limit+1, ("selector", selector))
    start = table + index*8
    desc = Descriptor.unpack(ram[start:start+8])
    check(desc.permits(segment, rpl), ("rights", segment, desc))
    return desc


def control(old, source, lmsw=False):
    if lmsw:
        return old//16*16 + (source % 16 | old % 2)
    if source//16 != RESET//16:
        raise ValueError("unsupported control configuration")
    return source


def replay(text, rom, initial, final, latency):
    ram = bytearray(initial)
    pending = None
    words = []
    for row in csv.reader(text.splitlines()):
        tick, kind = int(row[0])-1, row[1]
        if kind == "R":
            check(pending is None, "reset lost a request")
            continue
        req = tuple(map(int,row[2:6]))
        if kind == "A":
            check(pending is None, ("duplicate",tick))
            pending = tick,req
            continue
        check(pending and pending[1]==req, ("orphan",row))
        start = pending[0]
        pending = None
        if kind == "X":
            continue
        check(kind=="C" and tick-start==latency, ("latency",row))
        addr,wr,mask,data = req
        fault,result = map(int,row[6:])
        check(mask in (1,3), row)
        size = mask.bit_count()
        if mask==3:
            words.append((start,tick,addr,wr,data,fault))
        if fault:
            continue
        if wr:
            check(addr+size<=len(ram), row)
            ram[addr:addr+size] = data.to_bytes(2,"little")[:size]
        else:
            raw = rom[addr-0xfffffff0:addr-0xfffffff0+size] if addr>=0xfffffff0 else ram[addr:addr+size]
            check(len(raw)==size and int.from_bytes(raw,"little")==result, row)
    check(pending is None and ram==final, "journal or RAM mismatch")
    return words


def audit(case, rows, ram, words, injection):
    first, end = rows[0], rows[-1]
    reset = dict(cr0=RESET, cr2=0, cr3=0, cr4=0, cs=0xf000, cs_base=0xffff0000,
                 gdtr_base=0, gdtr_limit=65535, idtr_base=0, idtr_limit=1023,
                 protected_mode=0, eip=0xfff0, diagnostic=0, pending=0, commit=0)
    stable = ("cs cs_base cs_attr cs_max ss_selector ss_base ss_max ss_attr ds ds_base ds_max ds_attr "
              "es_selector fs_selector gs_selector cr0 cr2 cr3 cr4 gdtr_base gdtr_limit idtr_base "
              "idtr_limit eip flags rax rbx rcx rdx rsp rbp rsi rdi").split()
    stable += [k for k in first if k.startswith(("es_", "fs_", "gs_", "tr_", "ldtr_"))]
    changes = []
    for i,r in enumerate(rows):
        check(r["cycle"]==i and r["fetch"]==(r["cs_base"]+r["eip"])%2**32, ("IP",i))
        check(r["protected_mode"]==r["cr0"]%2 and not r["cpl"], ("mode",i))
        if r["reset"]:
            check(all(r[k]==v for k,v in reset.items()), ("reset",i))
            continue
        prev = rows[i-1]
        if not r["commit"]:
            check(all(r[k]==prev[k] for k in stable), ("premature mutation",i))
        if prev["protected_mode"]!=r["protected_mode"]:
            check(all(prev[k]==r[k] for k in stable[:15]+stable[30:]), ("PE cache change",i))
            changes.append(i)
        if r["commit"] and r["ss_selector"]!=prev["ss_selector"]:
            check(r["interrupt_shadow"], "MOV SS shadow missing")
        elif r["commit"] and prev["interrupt_shadow"]:
            check(not r["interrupt_shadow"], "MOV SS shadow retained")
    check(first["reset"] and not end["pending"], "bad boundaries")
    if "CANCEL_CYCLE" in injection:
        check(end["reset"] and end["cycle"]==injection["CANCEL_CYCLE"], "missing cancellation")
        check(end["cancelled"]==injection["EXPECT_CANCEL"], "transaction cancellation count")
        return
    expected = (255,0,3) if "FAULT_WORD" in injection else FAULTS.get(case)
    observed = tuple(end[k] for k in ("exception_vector","exception_code","diagnostic_reason"))
    if expected:
        check(end["diagnostic"] and not end["commit"] and not end["halted"] and
              observed==expected and end["fault_ip"]==end["eip"], (case,observed,expected,end))
    else:
        check(end["halted"] and not end["diagnostic"], (case,end))
    check(len(changes)==(0 if case==9 else 2 if case==19 else 1), ("PE",case,changes))
    check(end["cr2"]==end["cr3"]==end["rcx"]==end["rdx"]==0x12345000 and
          end["cr4"]==0, "control registers")
    check((end["gdtr_base"],end["gdtr_limit"])==(0x600,14 if case==25 else 31), "GDTR")
    check((end["idtr_base"],end["idtr_limit"])==(0xbb000800,1023), "IDTR")
    check(ram[0x700:0x70e]==struct.pack("<HIHIH",end["gdtr_limit"],0x600,1023,0xbb000800,16),
          "SGDT/SIDT/SMSW")
    if case in (10,11,25):
        check(not any(0x600<=w[2]<0x620 and not w[3] for w in words), "illegal GDT read")
    if "FAULT_WORD" in injection:
        check(end["cs"]==0 and end["faults"]==1 and not ram[0x60d]&1, "descriptor fault side effect")
        return
    if case==29:
        check(end["cs_base"]==0x1000 and end["rax"]%65536==0x4321 and end["eip"]<0x1000,
              "nonzero code base")
    if case==34:
        check(ram[0x200fe:0x20100]==b"\x34\x12" and end["rax"]%65536==0x1234,"inclusive limit")
    if case==35:
        check(end["cr0"]==RESET+1,"MOV CR mod bits")
    if case==19:
        check(not end["cs"] and end["ds_base"]==0x20000 and end["cr0"]==RESET, "PE clear")
    if case==23:
        check(not any(end["fs_"+x] for x in ("selector","rights","base_addr","limit")), "null FS")
    if case==28:
        check(end["rax"]%65536==0 and any(w[2]==0x20020 and not w[3] for w in words), "67 moffs")
    if case not in (0,1):
        return
    check(end["cr0"]==control(control(RESET,RESET+1),0,True), "LMSW cleared PE")
    for name,sel in (("cs",8),("ds",16),("ss",24)):
        desc = resolve(ram,0x600,31,sel,name)
        expected_desc = {"cs": Descriptor(0,0xffffffff if case else 65535,0x9b,12 if case else 0),
                         "ds": Descriptor(0x20000,255,0x93,0),
                         "ss": Descriptor(0x30000,65535,0x93,0)}[name]
        check(desc==expected_desc, ("GDT",name,desc))
        check(end[name if name!="ss" else "ss_selector"]==sel and
              end[name+"_base"]==desc.base and end[name+"_max"]==desc.limit and
              end[name+"_attr"]==desc.flags*256+desc.access and desc.access&1, (name,desc))
        updates = [w for w in words if w[2]==0x604+sel and w[3] and w[4]&0x100]
        check(len(updates)==1, ("accessed bit",name,updates))
    data = resolve(ram,0x600,31,16,"ds")
    addr = data.linear(32,4 if case else 2,True)
    check(ram[addr:addr+(4 if case else 2)]==(bytes.fromhex("44332211") if case else b"\x34\x12"),
          "segmented store")
    check(end["rsp"]==0x8000 and end["rax"]==(0x11223347 if case else 0x60001236), "far return")
    if not case:
        check(end["rbx"]==24 and end["rsi"]==17 and ram[0x20030:0x20032]==b"\x10\0",
              "segment or machine status move")
        for seg in ("es","fs","gs"):
            check(end[seg+"_selector"]==16 and end[seg+"_base_addr"]==0x20000,seg)
