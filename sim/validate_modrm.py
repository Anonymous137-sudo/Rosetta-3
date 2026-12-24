"""R3-011. Keep R3-010D immutable, including its historical source lock."""
import csv
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import traceback

import modrm_oracle
import performance as perf
import validate_hybrid as d
import validate_memory as mem
import validate_native as native
import validate_structural as st

check, save = d.check, d.save
HERE = Path(__file__).resolve().parent / "r3e"
ALL = [d.P, d.N, *d.HY]
PROFILES = [d.P, d.N, "direct_256"]
EXTRA = ("x86_modrm16.sv","x86_agu16.sv")
ACTIVE = (*EXTRA,*st.ACTIVE_RTL)
LAT = (1,2,5)
# Fixed external observations. Each retirement names its byte length and
# optional 16-bit register result. These are known answers, not a guest CPU.
CASES = {
    "mr_bx": ("bb0003b9efbe894f018b5701f4",
        [(3,3,0x300),(3,1,0xbeef),(3,None,0),(3,2,0xbeef),(1,None,0)],0x301,0xbeef),
    "mr_bp": ("bd1103ba57138956f08b76f0f4",
        [(3,5,0x311),(3,2,0x1357),(3,None,0),(3,6,0x1357),(1,None,0)],0x301,0x1357),
    "mr_disp": ("bb00f0b9feca898f34128bbf3412f4",
        [(3,3,0xf000),(3,1,0xcafe),(4,None,0),(4,7,0xcafe),(1,None,0)],0x234,0xcafe),
    "mr_abs": ("b96824890e03038b3e0303f4",
        [(3,1,0x2468),(4,None,0),(4,7,0x2468),(1,None,0)],0x303,0x2468),
    "mr_reg": ("bc5aa589e68bfef4",
        [(3,4,0xa55a),(2,6,0xa55a),(2,7,0xa55a),(1,None,0)],None,0),
    "mr_limit": ("bdffff8b4e00f4",[(3,5,0xffff)],None,0),
    "mr_boundary": ("bbff0fbafeca8917f4",[(3,3,0xfff),(3,2,0xcafe)],None,0),
    "mr_read_fault": ("bbff0f8b17f4",[(3,3,0xfff)],None,0),
}
FAULTS = ("mr_boundary","mr_read_fault")


def prepare(base, root, production):
    source = root/"candidate"
    shutil.copytree(production["source"], source)
    for name in (*EXTRA,"x86_retire16.sv","x86_bus16.sv"):
        shutil.copy2(base.PROJECT/"rtl/r3_011"/name,source/name)
    for name in ("x86_memory16_tb.sv","x86_structural_miter_tb.sv"):
        shutil.copy2(base.PROJECT/"tb/r3_011"/name,source/name)
    shutil.copy2(base.PROJECT/"tb/x86_modrm16_tb.sv",source)
    cmake=source/"CMakeLists.txt"
    line='    "${CMAKE_CURRENT_SOURCE_DIR}/x86_bus16.sv"'
    check(cmake.read_text().count(line)==1,"Unexpected CMake source list")
    cmake.write_text(cmake.read_text().replace(line,
        "\n".join([line.replace("x86_bus16.sv",x) for x in EXTRA]+[line])))
    out=root/"rtl"
    out.mkdir()
    stats={}
    # The unmodified D miter already ran in d.promote. Test the common ISA
    # again against the promoted RTL with only new opcode fetches excluded.
    previous=st.ACTIVE_RTL
    try:
        st.ACTIVE_RTL=ACTIVE
        stats["diagnostics"]=st.diagnostics(base,source,out)
        stats["common_miter"]=st.run_miter(base,production["source"],source,out)
    finally:
        st.ACTIVE_RTL=previous
    images=base.assemble_firmware(source,out)
    images.update(mem.assemble_new_images(base,source,out))
    check(images==production["images"] and len(images)==9,"Historical ROM change")
    stats["legacy"]=base.regressions(source,out)
    check(len(stats["legacy"])==8,"Missing legacy suite")
    stats["matrix"]=modrm_oracle.generate(out/"modrm.vec")
    for top, marker in [
        ("x86_memory16_tb","R3-010 RTL PASS"),
        ("x86_modrm16_tb","R3-011 MATRIX PASS vectors="+str(stats["matrix"]["vectors"])),
    ]:
        obj=out/("obj_"+top)
        _,compile_s=base.execute(["verilator","--binary","--timing",
            "--timescale-override","1ns/1ps","--top-module",top,"--Mdir",obj,
            *[source/file for file in ACTIVE],source/(top+".sv")],out,out/(top+".build.log"))
        exe=obj/("V"+top)
        base.native_check(exe,out)
        log,run_s=base.execute([exe],out,out/(top+".run.log"))
        check(marker in log,top+" missing PASS")
        stats[top]=dict(compile_seconds=compile_s,run_seconds=run_s)
    save(out/"checks.json",stats)
    save(out/"source_hashes.json",st.source_manifest(source))
    return dict(production,source=source)


def build11(base,root,prod,cc,prefix,sdk,hybrid):
    folder=root/("hybrid" if hybrid else "references")
    src=folder/"src"
    out=folder/"results"
    shutil.copytree(prod["source"],src)
    out.mkdir()
    shutil.copy2(d.HERE/"physical_memory.hpp",src)
    for name in ("memory_sim.hpp","memory_standalone.cpp","memory_systemc.cpp"):
        shutil.copy2(HERE/name,src)
    if hybrid:
        for name in ("platform.cpp","bridge.hpp"):
            shutil.copy2(d.HERE/name,src)
        shutil.copy2(HERE/"hybrid_cpu.cpp",src)
        cm=src/"CMakeLists.txt"
        check(cm.read_text().count("memory_standalone.cpp")==1,"Hybrid CMake mismatch")
        cm.write_text(cm.read_text().replace("memory_standalone.cpp","hybrid_cpu.cpp platform.cpp")
                      +"\n"+(d.HERE/"Hybrid.cmake").read_text())
    for name in ACTIVE:
        check(native.digest(src/name)==native.digest(prod["source"]/name),name)
    save(folder/"source_hashes.json",st.source_manifest(src))
    exes={}
    for b in (["standalone"] if hybrid else ["systemc","standalone"]):
        name="hybrid" if hybrid else (d.P if b=="systemc" else d.N)
        exe,details=mem.build_backend(base,src,out,b,cc,prefix,"O3",False)
        details["systemc"]=d.verify_flags(out,b,prod["configuration"],sdk,name!=d.N)
        args=d.load(out/f"{b}.effective_flags.json")["verilator"]
        check(all(any(Path(arg).name==x for arg in args) for x in ACTIVE),
              "Missing processor source")
        details["model"]=st.inspect_generated(out,b)
        details["executable"]=str(exe.relative_to(root))
        save(folder/(name+".json"),details)
        exes[name]=exe
    return exes


def firmware(base,root):
    checks={}
    for name,(encoding,*_) in CASES.items():
        path=root/"new"/name
        path.mkdir(parents=True)
        src=path/(name+".asm")
        shutil.copy2(base.PROJECT/"firmware"/src.name,src)
        rom=path/"firmware.bin"
        base.execute(["nasm","-f","bin",src,"-o",rom],path,path/"nasm.log")
        expected=bytes.fromhex(encoding).ljust(16,b"\x90")
        check(len(expected)==16 and rom.read_bytes()==expected,"NASM mismatch "+name)
        checks[name]=expected.hex()
    save(root/"new/images.json",checks)


def verify_new(path,case,lat,metrics,boots):
    encoding,steps,addr,value=CASES[case]
    image=bytes.fromhex(encoding).ljust(16,b"\x90")
    capacity=4096 if case in FAULTS else mem.RAM_SIZE
    rows=mem.read_trace(path)
    effects=d.oracle(path,rows,image,lat,capacity)
    journal,snapshot=d.sidecars(path)
    fault=case in FAULTS
    limit=case=="mr_limit"
    check(len(rows)>0 and metrics["commits"]==boots*len(steps),case+" commits")
    check(metrics["writes"]==boots*int(addr is not None) and
          metrics["faults"]==boots*int(fault) and metrics["cancelled"]==0,case+" effects")
    expected=bytearray(capacity)
    expected[0x201:0x203]=b"\xff\x7f"
    if addr is not None:
        expected[addr:addr+2]=value.to_bytes(2,"little")
    check(snapshot.read_bytes()==expected,case+" unexpected RAM")
    with journal.open() as f:
        transactions=[(int(r[2]),int(r[3]),int(r[4]),int(r[5])) for r in csv.reader(f)
                      if r[1]=="A" and int(r[4])==3]
    expected_bus=[]
    if addr is not None:
        expected_bus=[(addr,1,3,value),(addr,0,3,0)]
    if fault:
        expected_bus=[(4095,1,3,0xcafe)] if case=="mr_boundary" else [(4095,0,3,0)]
    check(transactions==expected_bus*boots,case+" wrong word transactions")
    for boot in range(boots):
        seq=[r for r in rows if int(r["boot"])==boot]
        check(seq and seq[0]["reset"]=="1",case+" missing reset")
        g=[0]*8
        ip=0xfff0
        n=0
        for i,r in enumerate(seq):
            if int(r["commit"]):
                check(i>0 and n<len(steps),"Unexpected retirement")
                size,reg,data=steps[n]
                if reg is not None:
                    g[reg]=data
                ip+=size
                n+=1
            check(int(r["cycle"])==i and int(r["reset"])==int(i==0) and
                  [int(r[k],16) for k in mem.GPRS]==g and int(r["eip"],16)==ip and
                  int(r["fetch"],16)==0xffff0000+ip and int(r["flags"],16)==2 and
                  int(r["cs"],16)==0xf000 and int(r["cs_base"],16)==0xffff0000 and
                  not int(r["unsupported"]) and not int(r["fetch_fault"]),
                  f"{case} wrong state boot={boot} cycle={i}")
        last=seq[-1]
        check(n==len(steps) and int(last["halted"])==int(not (fault or limit))
              and int(last["segment_fault"])==int(limit) and
              int(last["data_fault"])==int(fault) and not int(last["pending"]),
              case+" bad stop")
        if not (limit or fault):
            check(len(seq)==per_boot(case,lat)["cycles"],case+" cycle count")
    return effects


def per_boot(case,lat):
    encoding,steps,address,_=CASES[case]
    size=len(bytes.fromhex(encoding))
    data=2 if address is not None else 0
    tx=size+data
    active=2*tx+len(steps)-data
    return dict(cycles=1+active+(lat-1)*tx,active_cycles=active,
                reset_cycles=1,stalled_cycles=(lat-1)*tx,halted_cycles=0,
                stopped_cycles=0,commits=len(steps),transactions=tx,
                read_bytes=size+data,write_bytes=data)


def directed(root,exes):
    results={}
    for name in CASES:
        directory=root/"new"/name
        firmware=directory/"firmware.bin"
        for lat in LAT:
            expected=None
            for profile in PROFILES:
                path=directory/f"{profile}_L{lat}.csv"
                values,_=d.execute(exes,profile,firmware,path,"trace",lat,2,
                                   capacity=4096 if name in FAULTS else mem.RAM_SIZE)
                effects=verify_new(path,name,lat,values,2)
                if expected is None:
                    reference,expected=path,effects
                else:
                    mem.compare_traces(reference,path,path.stem)
                    check(effects==expected,"Transaction or RAM divergence")
                results[name+"/"+path.stem]=dict(effects=effects,metrics=values)
    check(len(results)==len(CASES)*9,"Incomplete ModR/M coverage")
    save(root/"directed.json",results)


def cancellation(root,prod,exes):
    results={}
    for case in ("memory_reload","mr_bx"):
        firmware=(prod["output"]/"cases"/case if case=="memory_reload"
                  else root/"new"/case)/"firmware.bin"
        for lat in LAT:
            for p in PROFILES:
                path=root/"cancel"/f"{case}_{lat}_{p}.csv"
                if p in d.HY:
                    metrics,_=d.execute(exes,p,firmware,path,"trace",lat,1,"reset",reset_ps)
                else:
                    metrics,_=d.execute(exes,p,firmware,path,"cancel",lat,1)
                rows=mem.read_trace(path)
                effects=d.oracle(path,rows,firmware.read_bytes(),lat)
                resets=[i for i,r in enumerate(rows) if r["reset"]=="1"]
                check(len(resets)==2 and resets[0]==0,"Cancellation reset count")
                reset_ps=resets[1]*10000
                r=rows[resets[1]]
                check(r["pending"]==r["commit"]==r["ram301"]==r["ram302"]=="0"
                      and int(r["eip"],16)==0xfff0 and int(r["flags"],16)==2
                      and all(int(r[k],16)==0 for k in mem.GPRS),"Cancellation mutated state")
                check(metrics["cancelled"]==metrics["writes"]==1 and
                      metrics["commits"]==(6 if case=="memory_reload" else 7)
                      and rows[-1]["halted"]=="1" and rows[-1]["ram301"]=="ef"
                      and rows[-1]["ram302"]=="be","Incorrect recovery")
                if case=="mr_bx":
                    check(int(rows[-1]["rdx"],16)==0xbeef,"Recovery load")
                else:
                    mem.validate_cancellation(rows,metrics)
                if p==d.P:
                    ref,expected=path,effects
                else:
                    mem.compare_traces(ref,path,path.stem)
                    check(expected==effects,"Cancellation effects mismatch")
                results[path.stem]=dict(reset_ps=reset_ps,effects=effects)
    save(root/"cancellation.json",results)


def measure(exes,p,rom,log,lat,boots):
    # Existing benchmark verification is deliberately strict about its two
    # workloads. Use the same counter parser and new known answers here.
    case=rom.parent.name
    if case in native.WORKLOADS:
        return d.execute(exes,p,rom,log,"benchmark",lat,boots)[1]
    hybrid=p in d.HY
    backend="hybrid" if hybrid else ("systemc" if p==d.P else "standalone")
    exe=exes["hybrid" if hybrid else p]
    env=dict(os.environ,R3_MEMORY="direct",R3_QUANTUM="256",R3_PROFILE="0",R3_TEST="none")
    cmd=[str(exe),"benchmark",str(rom),str(log),str(lat),str(boots),str(mem.RAM_SIZE)]
    run=subprocess.run(cmd,cwd=log.parent,env=env,text=True,capture_output=True)
    text=run.stdout+"\n"+run.stderr
    log.with_suffix(".log").write_text(text)
    check(run.returncode==0 and "R3_MEMORY_UNIT_PASS" in text,str(log))
    raw=d.record(text,"R3_MEMORY_METRICS")
    check(raw.pop("backend")==backend,"Silent fallback")
    m={k:int(v) if v.isdecimal() else float(v) for k,v in raw.items()}
    if hybrid:
        values={k:int(v) if v.isdecimal() else float(v)
                for k,v in d.record(text,"R3_OPT001").items()}
        bus={k:int(v) for k,v in d.record(text,"R3_BRIDGE").items()}
        check(bus["q"]==256 and bus["direct"]==1 and bus["calls"]==m["cycles"] and
              bus["entries"]==values["kernel_entries"] and bus["stores"]==m["writes"]
              and values["rtl_evaluations"]==5*m["cycles"],"Bridge counters")
        values.update(synchronizations=bus["syncs"],direct_hits=bus["checks"])
    else:
        values=perf.parse_opt_metrics(text,backend,m,False)
    check(all(v is None or (math.isfinite(v) and v>=0) for v in values.values()),
          "Nonfinite metric")
    for k,v in per_boot(case,lat).items():
        check(values[k]==boots*v,f"{case} incorrect {k}")
    check(m["writes"]==boots*int(CASES[case][2] is not None) and
          m["accepted"]==m["completed"]==values["transactions"] and
          m["commits"]==values["commits"] and m["cycles"]==values["cycles"] and
          m["faults"]==m["cancelled"]==0,"Benchmark effects")
    return values


def benchmarks(root,prod,old,new,archive):
    saved=d.load(archive/"benchmarks/confirmation/measurements.json")
    data={}
    report={}
    for name in (*native.WORKLOADS,"mr_bx","mr_bp","mr_abs","mr_disp","mr_reg"):
        hist=name in native.WORKLOADS
        rom=(prod["output"]/"cases"/name if hist else root/"new"/name)/"firmware.bin"
        for lat in LAT:
            tag=f"{name}_L{lat}"
            folder=root/"performance"/tag
            folder.mkdir(parents=True)
            jobs=[(version,p) for version in (("D","R11") if hist else ("R11",)) for p in PROFILES]
            raw={v+"_"+p:[] for v,p in jobs}
            order=[]
            def sample(v,p,i,n):
                return measure(old if v=="D" else new,p,rom,folder/f"{v}_{p}_{i}.csv",lat,n)
            for v,p in jobs:
                sample(v,p,"warm",5000)
            for i in range(6):
                shift=i//2
                seq=jobs[shift:]+jobs[:shift]
                if i%2:
                    seq.reverse()
                order.append(seq)
                for v,p in seq:
                    raw[v+"_"+p].append(sample(v,p,i,100000))
            summaries={k:perf.summarize(vals) for k,vals in raw.items()}
            def rate(k):
                return summaries[k]["commits_per_second"]["median"]
            def delta(k,ref):
                return (rate(k)/rate(ref)-1)*100
            item=dict(hybrid_vs_precision_percent=delta("R11_direct_256","R11_precision"),
                      hybrid_vs_native_percent=delta("R11_direct_256","R11_native"),
                      median_ips={k:rate(k) for k in raw})
            if hist:
                item["historical"]={}
                for p in PROFILES:
                    a,b="D_"+p,"R11_"+p
                    noise=sum(summaries[k]["commits_per_second"]["relative_mad_percent"]
                              for k in (a,b))
                    change=delta(b,a)
                    fields=("cycles","commits","transactions","active_cycles","stalled_cycles",
                            "reset_cycles","halted_cycles","read_bytes","write_bytes")
                    check(all(x[f]==y[f] for x,y in zip(raw[a],raw[b]) for f in fields),
                          "Historical guest work changed")
                    arch=saved[tag][p]["summary"]["commits_per_second"]["median"]
                    item["historical"][p]=dict(change_percent=change,noise_percent=noise,
                        archival_ips=arch,vs_archival_percent=100*(rate(b)/arch-1),
                        review=change < -noise,
                        paired_percent=[100*(y["commits_per_second"]/x["commits_per_second"]-1)
                                        for x,y in zip(raw[a],raw[b])],
                        cpu_ns_change_percent=100*(summaries[b]["cpu_ns_per_commit"]["median"]/
                                                   summaries[a]["cpu_ns_per_commit"]["median"]-1))
            report[tag]=item
            data[tag]=dict(raw=raw,summary=summaries,order=order)
            save(root/"performance/measurements.json",data)
            save(root/"performance/comparison.json",report)
            print("R3-011 IPS",tag,item["median_ips"],flush=True)
    return report


def campaign(base,root):
    cc,prefix=base.check_environment()
    sdk=native.resolve_macos_sdk()
    os.environ.update(SDKROOT=str(sdk),CCACHE_DISABLE="1",CMAKE_GENERATOR="Unix Makefiles")
    save(root/"host.json",dict(perf.host_configuration(cc),sdk=str(sdk)))
    archive=base.PROJECT/"build/r3_010d.vgpfv7a1/results"
    old_status=d.load(archive/"validation.json")
    check(old_status["selected"]=="direct_256" and
          all(old_status[k]=="PASS" for k in ("architecture","three_backend_equivalence",
                                              "synchronization")), "R3-010D evidence changed")
    oldroot=root/"R3-010D"
    oldroot.mkdir()
    prod = d.promote(
        base,
        oldroot,
        cc,
        prefix,
        sdk,
    )

    # R3-011 FIX-002
    # Preserve separate historical execution selections
    # for performance measurement and architectural auditing.

    old = {
        d.P: prod["executables"]["systemc"],
        d.N: prod["executables"]["standalone"],
    }

    # Instrumented R3-010D precision and native references.
    # These emit architectural CSVs, transaction journals
    # and complete physical RAM snapshots.

    old_audit = d.build(
        base,
        oldroot,
        prod,
        cc,
        prefix,
        sdk,
        False,
    )

    # A single historical hybrid build supports both
    # trace mode and benchmark mode.

    old_hybrid = d.build(
        base,
        oldroot,
        prod,
        cc,
        prefix,
        sdk,
        True,
    )

    old.update(old_hybrid)
    old_audit.update(old_hybrid)

    check(
        set(old) == {d.P, d.N, "hybrid"},
        "Incomplete historical performance backends",
    )

    check(
        set(old_audit) == {d.P, d.N, "hybrid"},
        "Incomplete historical audit backends",
    )

    check(
        old[d.P] != old_audit[d.P] and
        old[d.N] != old_audit[d.N],
        "Historical audit and performance binaries "
        "must remain independently selectable",
    )

    save(
        root / "historical_executables.json",
        {
            "performance": {
                key: str(path.relative_to(root))
                for key, path in old.items()
            },

            "architectural_audit": {
                key: str(path.relative_to(root))
                for key, path in old_audit.items()
            },
        },
    )

    print(
        "R3-011 HISTORICAL REFERENCE "
        "INSTRUMENTATION READY"
    )
    firmware(base,root)
    candidate=prepare(base,root,prod)
    exes=build11(base,root,candidate,cc,prefix,sdk,False)
    exes.update(build11(base,root,candidate,cc,prefix,sdk,True))
    save(root/"executables.json",{name:{k:str(v.relative_to(root)) for k,v in group.items()}
                                  for name,group in (("D",old),("R3-011",exes))})
    historical=d.validate(base,root,prod,exes,ALL)
    for p in ALL:
        traces=list((root/"traces"/p).glob("*/*.csv"))
        check(len(traces)==28,"Missing canonical traces")
        for file in traces:
            ref=archive/file.relative_to(root)
            for a,b in zip((file,*d.sidecars(file)),(ref,*d.sidecars(ref))):
                check(native.digest(a)==native.digest(b),"Archived D mismatch "+str(a))
    d.fault_cases(base,root,exes,ALL)
    tests=d.synchronization(base,root,prod,exes,ALL)
    check(len(tests)==40 and len(historical)==12,"D coverage incomplete")
    directed(root,exes)
    cancellation(root,prod,exes)
    # Compare the freshly rebuilt hybrid D reference under actual D workloads too.
    # R3-011 FIX-002
    # Historical architectural validation requires
    # instrumented reference binaries with bus journals
    # and complete RAM snapshot generation.

    historical_audit = d.validate(
        base,
        oldroot,
        prod,
        old_audit,
        PROFILES,
    )

    check(
        len(historical_audit) == len(PROFILES),
        "Incomplete historical architectural audit",
    )

    for profile, evidence in historical_audit.items():
        check(
            evidence["cycles"] == 2363,
            f"Historical cycle coverage mismatch: {profile}",
        )

        check(
            evidence["fields"] == 87431,
            f"Historical field coverage mismatch: {profile}",
        )

    save(
        root / "historical_audit.json",
        historical_audit,
    )

    print(
        "R3-011 HISTORICAL ARCHITECTURAL AUDIT PASS"
    )
    save(root/"correctness.json",dict(status="PASS",selected="direct_256",
        matrix=d.load(root/"rtl/checks.json")["matrix"],historical_profiles=len(historical),
        historical_cycles_each=2363,historical_fields_each=87431,
        archived_scenarios=28*len(ALL),new_runs=len(CASES)*9,cancellations=18,
        extra_segment_fields_per_trace_sample=4))
    results=benchmarks(root,prod,old,exes,archive)
    check(len(results)==21,"Incomplete performance measurements")
    review=[(name,p) for name,item in results.items()
            for p,entry in item.get("historical",{}).items() if entry["review"]]
    if review:
        follow_up={}
        for tag,p in review:
            case,lat=tag.rsplit("_L",1)
            rom=prod["output"]/"cases"/case/"firmware.bin"
            folder=root/"performance"/tag
            tests={"D":[],"R11":[]}
            for i in range(4):
                seq=[("D",old),("R11",exes)]
                if i%2:
                    seq.reverse()
                for label,group in seq:
                    tests[label].append(measure(group,p,rom,
                        folder/f"review_{p}_{label}_{i}.csv",int(lat),100000))
            summary={k:perf.summarize(v) for k,v in tests.items()}
            def ratio(key):
                before=summary["D"][key]
                after=summary["R11"][key]
                if before is None or after is None or not before["median"]:
                    return None
                return 100*(after["median"]/before["median"]-1)
            follow_up[tag+"/"+p]=dict(samples=tests,changes_percent={
                k:ratio(k) for k in ("commits_per_second","cpu_ns_per_commit",
                                     "cycles","transactions","kernel_entries",
                                     "delta_cycles","rtl_evaluations","peak_rss_bytes")})
        save(root/"performance/follow_up.json",follow_up)
    # Preserve evidence for focused follow-up without changing the compiler matrix.
    for label,group in (("old",old),("new",exes)):
        for key,exe in group.items():
            base.execute(["/usr/bin/nm","-n",exe],root,root/f"{label}_{key}.symbols.txt")
            if review:
                base.execute(["/usr/bin/otool","-tvV",exe],root,root/f"{label}_{key}.arm64.txt")
    result=dict(milestone="R3-011",architecture="PASS",benchmarks="MEASURED",
                review=review,profile="direct_256",comparison="performance/comparison.json",
                compiler=["-O3","-flto=thin"],repetitions=6,boots=100000)
    save(root/"validation.json",result)
    return result


def run(base):
    builds=base.PROJECT/"build"
    builds.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="r3-011.",dir="/tmp") as stage:
        root=Path(stage)/"results"
        root.mkdir()
        try:
            result=campaign(base,root)
        except BaseException:
            (root/"failure.txt").write_text(traceback.format_exc())
            failed=Path(tempfile.mkdtemp(prefix="r3_011.failed.",dir=builds))
            shutil.move(str(root),str(failed/"results"))
            print("R3-011 FAILURE EVIDENCE",failed)
            raise
        dest=Path(tempfile.mkdtemp(prefix="r3_011.",dir=builds))
        shutil.move(str(root),str(dest/"results"))
    print("Artifacts:",dest)
    print("R3-011 VALIDATION PASS")
    print("Performance measured. Historical changes requiring review:",result["review"])
