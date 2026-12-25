"""R3-012. Stage a fresh R3-011 reference and a separate stack candidate."""
import ast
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
import stack_oracle as oracle
import validate_hybrid as d
import validate_memory as mem
import validate_modrm as mr
import validate_native as native
import validate_structural as st

check, save = d.check, d.save
ACTIVE, PROFILES, LAT = mr.ACTIVE, mr.PROFILES, mr.LAT
HERE = Path(__file__).resolve().parent
HISTORY = (*native.WORKLOADS,"mr_bx","mr_bp","mr_abs","mr_disp","mr_reg")


def prepare(base,root,production):
    source=root/"candidate"
    shutil.copytree(production["source"],source)
    for name in ("x86_bus16.sv","x86_retire16.sv"):
        shutil.copy2(base.PROJECT/"rtl/r3_012"/name,source/name)
    for name in ("x86_structural_miter_tb.sv","x86_stack16_tb.sv","x86_stack_lifo_tb.sv"):
        shutil.copy2(base.PROJECT/"tb/r3_012"/name,source/name)
    out=root/"rtl"
    out.mkdir()
    stats={}
    # Compare directly against R3-011, filtering only new opcode fetches.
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
    check(stats["matrix"]["vectors"]==1840 and
          stats["common_miter"]["comparisons"]>=100000,"Regression coverage")
    for top, marker in [
        ("x86_stack_lifo_tb","R3-012 LIFO RTL PASS"),
        ("x86_stack16_tb","R3-012 STACK RTL PASS encodings=16"),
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


def build12(base,root,prod,cc,prefix,sdk,hybrid,fixture_base=0):
    folder=root/("hybrid" if hybrid else "references")
    src=folder/"src"
    out=folder/"results"
    shutil.copytree(prod["source"],src)
    out.mkdir()
    shutil.copy2(d.HERE/"physical_memory.hpp",src)
    for name in ("memory_standalone.cpp","memory_systemc.cpp"):
        shutil.copy2(mr.HERE/name,src)
    header=(HERE/"r3f/memory_sim.hpp").read_text()
    if fixture_base:
        header=f"#define R3_EXPECT_SS_BASE {fixture_base:#x}u\n"+header
    (src/"memory_sim.hpp").write_text(header)
    if hybrid:
        shutil.copy2(HERE/"r3f/platform.cpp",src)
        shutil.copy2(d.HERE/"bridge.hpp",src)
        shutil.copy2(mr.HERE/"hybrid_cpu.cpp",src)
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



def build_group(base,root,prod,env,fixture=0):
    exes={}
    for hybrid in (False,True):
        exes.update(build12(base,root,prod,*env,hybrid,fixture))
    check(set(exes)=={d.P,d.N,"hybrid"},"Missing backend")
    return exes


def assemble(base,root):
    images={}
    for name in oracle.PLANS:
        folder=root/"stack"/name
        folder.mkdir(parents=True)
        src=folder/(name+".asm")
        shutil.copy2(base.PROJECT/"firmware/r3_012"/src.name.replace("seed_","reg_"),src)
        rom=folder/"firmware.bin"
        base.execute(["nasm","-f","bin",src,"-o",rom],folder,folder/"nasm.log")
        expected=oracle.image(name)
        check(rom.read_bytes()==expected,"NASM encoding mismatch "+name)
        images[name]=expected.hex()
    check(len(images)==30,"Missing stack fixtures")
    save(root/"stack/images.json",images)


def verify(path,name,lat,answer,metrics):
    rows=mem.read_trace(path)
    check(len(rows)==len(answer.rows),f"{path} expected {len(answer.rows)} samples, got {len(rows)}")
    decimal={"boot","cycle","reset","accepted","completed","writes","faults","cancelled"}
    for i,(actual,wanted) in enumerate(zip(rows,answer.rows)):
        check(actual.keys()==wanted.keys(),f"{path} unexpected columns {actual.keys() ^ wanted.keys()}")
        for key,v in wanted.items():
            observed=int(actual[key],10 if key in decimal else 16)
            check(observed==v,f"{path} edge {i+1} {key}: {observed:#x} expected {v:#x}")
    journal,snapshot=d.sidecars(path)
    with journal.open() as stream:
        events=list(csv.reader(stream))
    check(len(events)==len(answer.journal),f"{path} transaction count")
    for i,(actual,expected) in enumerate(zip(events,answer.journal)):
        check(actual==expected,f"{path} journal {i} got {actual} expected {expected}")
    check(snapshot.read_bytes()==answer.ram,f"{path} stack RAM mismatch")
    for key,v in answer.counts.items():
        check(metrics[key]==v,f"{path} {key} mismatch")
    check(metrics["cycles"]==len(rows),f"{path} cycle counter")
    return d.oracle(path,rows,oracle.image(name),lat,oracle.capacity(name))


def stack_cases(root,normal,fixture,seeded):
    results={}
    cases=[(k,None) for k in oracle.PLANS]+[("basic",k) for k in oracle.EVENTS]
    for name,event in cases:
        folder=root/"stack"/name
        exes=seeded if name in oracle.SEEDED else fixture if oracle.segment(name) else normal
        for lat in LAT:
            expected=oracle.predict(name,lat,event)
            tag=f"{event or 'ordinary'}_L{lat}"
            save(folder/(tag+".expected.json"),dict(rows=expected.rows,journal=expected.journal,
                 reset_cycle=expected.reset_at,ss_base=oracle.segment(name),
                 ram_sha256=d.digest(expected.ram),counts=expected.counts))
            os.environ["R3_RESET_KIND"]=("after_write" if event=="after_write" else
                                         "read" if event and (event=="fetch" or event.startswith("read"))
                                         else "write")
            for profile in PROFILES:
                path=folder/f"{tag}_{profile}.csv"
                metrics,_=d.execute(exes,profile,folder/"firmware.bin",path,"trace",lat,
                                    1 if event else 2,"reset" if event else "none",
                                    expected.reset_at*10000,capacity=oracle.capacity(name))
                effects=verify(path,name,lat,expected,metrics)
                if profile==d.P:
                    reference,first=path,effects
                else:
                    mem.compare_traces(reference,path,name+" "+path.stem)
                    check(effects==first,"Stack sidecar mismatch")
                results[name+"/"+path.stem]=dict(effects=effects,metrics=metrics,
                    reset_cycle=expected.reset_at,ss_base=oracle.segment(name))
        save(root/"stack/cases.json",results)
    os.environ["R3_RESET_KIND"]="write"
    check(len(results)==324,"Incomplete stack matrix")
    return dict(runs=len(results),reset_runs=len(oracle.EVENTS)*9,
                oracle_samples=sum(x["metrics"]["cycles"] for x in results.values()),
                differential_pairs=len(results)*2//3)


def historical(base,root,prod,exes,archive):
    traces=d.validate(base,root,prod,exes,mr.ALL)
    d.fault_cases(base,root,exes,mr.ALL)
    sync=d.synchronization(base,root,prod,exes,mr.ALL)
    mr.firmware(base,root)
    mr.directed(root,exes)
    mr.cancellation(root,prod,exes)
    check(len(sync)==40 and len(traces)==12,"Historical profile coverage")
    comparisons={}
    for group,count in (("traces",336),("new",72),("cancel",18)):
        paths=sorted((root/group).rglob("*.csv"))
        check(len(paths)==count,"Missing archived cases "+group)
        for path in paths:
            ref=archive/path.relative_to(root)
            for a,b in zip((path,*d.sidecars(path)),(ref,*d.sidecars(ref))):
                check(native.digest(a)==native.digest(b),f"R3-011 difference {a}")
        comparisons[group]=count
    save(root/"archive_comparison.json",comparisons)
    return comparisons


def firmware_path(root,prod,case):
    if case in native.WORKLOADS:
        return prod["output"]/"cases"/case/"firmware.bin"
    return root/("new" if case in mr.CASES else "stack")/case/"firmware.bin"


def measure(exes,p,rom,log,lat,boots):
    case=rom.parent.name
    if case in HISTORY:
        return mr.measure(exes,p,rom,log,lat,boots)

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
    for k,v in oracle.per_boot(case,lat).items():
        check(values[k]==boots*v,f"{case} incorrect {k}")
    check(m["writes"]==boots*(oracle.per_boot(case,lat)["write_bytes"]//2) and
          m["accepted"]==m["completed"]==values["transactions"] and
          m["commits"]==values["commits"] and m["cycles"]==values["cycles"] and
          m["faults"]==m["cancelled"]==0,"Benchmark effects")
    return values


def benchmarks(root,prod,old,new,archive):
    saved=d.load(archive/"performance/measurements.json")
    data={}
    report={}
    for name in (*HISTORY,*oracle.BENCH):
        hist=name in HISTORY
        rom=firmware_path(root,prod,name)
        for lat in LAT:
            tag=f"{name}_L{lat}"
            folder=root/"performance"/tag
            folder.mkdir(parents=True)
            jobs=[(version,p) for version in (("R11","R12") if hist else ("R12",)) for p in PROFILES]
            raw={v+"_"+p:[] for v,p in jobs}
            order=[]
            def sample(v,p,i,n):
                return measure(old if v=="R11" else new,p,rom,folder/f"{v}_{p}_{i}.csv",lat,n)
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
            for samples in raw.values():
                for record in samples:
                    for field in ("commits_per_second","cycles_per_second",
                                  "transactions_per_second","cpu_ns_per_commit","peak_rss_bytes"):
                        check(record[field]>0,tag+" invalid "+field)
            summaries={k:perf.summarize(vals) for k,vals in raw.items()}
            def rate(k):
                return summaries[k]["commits_per_second"]["median"]
            def delta(k,ref):
                return (rate(k)/rate(ref)-1)*100
            item=dict(hybrid_vs_precision_percent=delta("R12_direct_256","R12_precision"),
                      hybrid_vs_native_percent=delta("R12_direct_256","R12_native"),
                      median_ips={k:rate(k) for k in raw})
            if hist:
                item["historical"]={}
                for p in PROFILES:
                    a,b="R11_"+p,"R12_"+p
                    noise=sum(summaries[k]["commits_per_second"]["relative_mad_percent"]
                              for k in (a,b))
                    change=delta(b,a)
                    fields=("cycles","commits","transactions","active_cycles","stalled_cycles",
                            "reset_cycles","halted_cycles","read_bytes","write_bytes")
                    check(all(x[f]==y[f] for x,y in zip(raw[a],raw[b]) for f in fields),
                          "Historical guest work changed")
                    arch=saved[tag]["summary"]["R11_"+p]["commits_per_second"]["median"]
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
            print("R3-012 IPS",tag,item["median_ips"],flush=True)
    return report


def investigate(base,root,prod,old,exes,results):
    review=[(name,p) for name,item in results.items()
            for p,entry in item.get("historical",{}).items() if entry["review"]]
    if review:
        follow_up={}
        for tag,p in review:
            case,lat=tag.rsplit("_L",1)
            rom=firmware_path(root,prod,case)
            folder=root/"performance"/tag
            tests={"R11":[],"R12":[]}
            for i in range(4):
                seq=[("R11",old),("R12",exes)]
                if i%2:
                    seq.reverse()
                for label,group in seq:
                    tests[label].append(measure(group,p,rom,
                        folder/f"review_{p}_{label}_{i}.csv",int(lat),100000))
            summary={k:perf.summarize(v) for k,v in tests.items()}
            def ratio(key):
                before=summary["R11"][key]
                after=summary["R12"][key]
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
    return review


def campaign(base,root):
    scripts=sorted(HERE.glob("*.py"))
    for path in scripts:
        ast.parse(path.read_bytes(),filename=str(path))
    save(root/"syntax.json",{f.name:native.digest(f) for f in scripts})
    print("R3-012 Python syntax checked",flush=True)
    archive=base.PROJECT/"build/r3_011.dass0_15/results"
    status=d.load(archive/"validation.json")
    check(status["architecture"]=="PASS" and status["profile"]=="direct_256" and
          status["compiler"]==["-O3","-flto=thin"],"R3-011 baseline unavailable")
    cc,prefix=base.check_environment()
    sdk=native.resolve_macos_sdk()
    env=(cc,prefix,sdk)
    os.environ.update(SDKROOT=str(sdk),CCACHE_DISABLE="1",CMAKE_GENERATOR="Unix Makefiles",
                      R3_RESET_KIND="write",R3_TEST="none",R3_RESET_PS="0")
    save(root/"host.json",dict(perf.host_configuration(cc),sdk=str(sdk)))
    assemble(base,root)
    promotion=root/"R3-010D"
    promotion.mkdir()
    prod=d.promote(base,promotion,*env)
    reference=root/"R3-011"
    reference.mkdir()
    previous=mr.prepare(base,reference,prod)
    frozen=d.load(archive/"rtl/source_hashes.json")
    for name in ACTIVE:
        check(native.digest(previous["source"]/name)==frozen[name],"R3-011 source drift "+name)
    candidate=prepare(base,root,previous)
    old=mr.build11(base,reference,previous,*env,False)
    old.update(mr.build11(base,reference,previous,*env,True))
    for folder in ("references","hybrid"):
        manifest=d.load(archive/folder/"source_hashes.json")
        for f in (reference/folder/"src").iterdir():
            if f.is_file() and f.suffix in (".cpp",".hpp",".sv"):
                check(native.digest(f)==manifest[f.name],"Historical harness drift "+f.name)
    exes=build_group(base,root,candidate,env)
    # A separate elaboration places SS at the top of physical memory.
    # Only the default parameter in a private input copy changes.
    fixture=root/"rom_fixture"
    fixture.mkdir()
    source=fixture/"candidate"
    shutil.copytree(candidate["source"],source)
    bus=source/"x86_bus16.sv"
    template="SS_RESET_BASE = {12'd0, SS_RESET_SELECTOR, 4'd0}"
    text=bus.read_text()
    check(text.count(template)==1,"Fixture parameter mismatch")
    bus.write_text(text.replace(template,"SS_RESET_BASE = 32'hFFFF_0000"))
    rom_group=build_group(base,fixture,dict(candidate,source=source),env,0xffff0000)
    seeded=root/"seed_fixture"
    seeded.mkdir()
    seed_source=seeded/"candidate"
    shutil.copytree(candidate["source"],seed_source)
    bus=seed_source/"x86_bus16.sv"
    inputs=bus.read_text()
    for before,after in (
        (template,"SS_RESET_BASE = 32'h0003_0000"),
        ("FLAGS_RESET_VALUE = 16'h0002","FLAGS_RESET_VALUE = 16'h0ED7"),
        ("GPR_RESET_BANK = {8{GPR_RESET_VALUE}}",
         "GPR_RESET_BANK = {"+",".join(f"64'hA00{i}_0000_0000_0000" for i in reversed(range(8)))+"}"),
    ):
        check(inputs.count(before)==1,"Seed parameter mismatch "+before)
        inputs=inputs.replace(before,after)
    bus.write_text(inputs)
    seed_group=build_group(base,seeded,dict(candidate,source=seed_source),env,0x30000)
    save(root/"executables.json",{k:{p:str(v.relative_to(root)) for p,v in group.items()}
          for k,group in (("R11",old),("R12",exes),("test_rom",rom_group),("test_seed",seed_group))})
    archived=historical(base,root,prod,exes,archive)
    # The fresh reference must also reproduce the archived results.
    historical(base,reference,prod,old,archive)
    stack=stack_cases(root,exes,rom_group,seed_group)
    checks=d.load(root/"rtl/checks.json")
    gates=dict(decode="PASS",stack_pointer="PASS",push_sp="PASS",pop_sp="PASS",
               stack_segment="PASS",registers_flags="PASS",transactions="PASS",
               independent_oracle="PASS",reset_cancellation="PASS",
               historical="PASS",three_backend_parity="PASS")
    save(root/"correctness.json",dict(gates=gates,stack=stack,archived_per_version=archived,
         matrix=checks["matrix"],miter=checks["common_miter"],legacy=checks["legacy"],
         profiles=PROFILES,latencies=LAT,architecture="PASS",
         limitations=["16-bit register PUSH/POP only","modeled terminal faults, no #SS delivery",
                      "ROM tests use an artificial hidden SS base","no stack switching"]))
    print("R3-012 correctness gates complete. Starting continuous measurements.",flush=True)
    results=benchmarks(root,prod,old,exes,archive)
    check(len(results)==39,"Incomplete throughput coverage")
    review=investigate(base,root,prod,old,exes,results)
    result=dict(milestone="R3-012",architecture="PASS",benchmarks="MEASURED",
                compiler=["-O3","-flto=thin"],profile="direct_256",review=review,
                baseline=str(archive),repetitions=6,boots=100000,
                comparisons="performance/comparison.json",correctness="correctness.json")
    save(root/"validation.json",result)
    return result


def run(base):
    builds=base.PROJECT/"build"
    builds.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="r3-012.",dir="/tmp") as stage:
        root=Path(stage)/"results"
        root.mkdir()
        try:
            result=campaign(base,root)
        except BaseException:
            (root/"failure.txt").write_text(traceback.format_exc())
            failed=Path(tempfile.mkdtemp(prefix="r3_012.failed.",dir=builds))
            shutil.move(str(root),str(failed/"results"))
            print("R3-012 FAILURE EVIDENCE",failed)
            raise
        dest=Path(tempfile.mkdtemp(prefix="r3_012.",dir=builds))
        shutil.move(str(root),str(dest/"results"))
    print("Artifacts:",dest)
    print("R3-012 VALIDATION PASS")
    print("Performance measured. Historical changes requiring review:",result["review"])
