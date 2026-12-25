"""R3-013. Preserve the R3-012 validation path and build fresh references."""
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
import flow_oracle as oracle
import validate_stack as stack
import validate_hybrid as d
import validate_memory as mem
import validate_modrm as mr
import validate_native as native
import validate_structural as st

check, save = d.check, d.save
PROFILES, LAT = mr.PROFILES, mr.LAT
HERE = Path(__file__).resolve().parent
HISTORY = (*stack.HISTORY,*stack.oracle.BENCH)
ACTIVE = ("x86_flow16.sv",*mr.ACTIVE)


def prepare(base,root,production):
    source=root/"candidate"
    shutil.copytree(production["source"],source)
    for name in ("x86_bus16.sv","x86_retire16.sv","x86_flow16.sv"):
        shutil.copy2(base.PROJECT/"rtl/r3_013"/name,source/name)
    for name in ("x86_structural_miter_tb.sv","x86_flow16_tb.sv","x86_near_tb.sv","x86_flow_fault_tb.sv"):
        shutil.copy2(base.PROJECT/"tb/r3_013"/name,source/name)
    cmake=source/"CMakeLists.txt"
    line='    "${CMAKE_CURRENT_SOURCE_DIR}/x86_bus16.sv"'
    text=cmake.read_text()
    check(text.count(line)==1,"Unexpected CMake source list")
    cmake.write_text(text.replace(line,line.replace("x86_bus16","x86_flow16")+"\n"+line))
    out=root/"rtl"
    out.mkdir()
    stats={}
    # Compare directly against R3-012, filtering only new opcode fetches.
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
        ("x86_flow16_tb","R3-013 FLOW PASS predicates=512"),
        ("x86_near_tb","R3-013 NEAR PASS"),
        ("x86_flow_fault_tb","R3-013 FLOW FAULT PASS"),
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


def assemble(base,root):
    images={}
    for name in oracle.HEX:
        folder=root/"flow"/name
        folder.mkdir(parents=True)
        src=folder/(name+".asm")
        shutil.copy2(base.PROJECT/"firmware/r3_013"/src.name,src)
        rom=folder/"firmware.bin"
        base.execute(["nasm","-f","bin",src,"-o",rom],folder,folder/"nasm.log")
        expected=oracle.image(name)
        check(rom.read_bytes()==expected,"NASM encoding mismatch "+name)
        images[name]=expected.hex()
    check(len(images)==60,"Missing flow fixtures")
    save(root/"flow/images.json",images)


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
    check(snapshot.read_bytes()==answer.ram,f"{path} flow RAM mismatch")
    for key,v in answer.counts.items():
        check(metrics[key]==v,f"{path} {key} mismatch")
    check(metrics["cycles"]==len(rows),f"{path} cycle counter")
    return d.oracle(path,rows,oracle.image(name),lat,oracle.capacity(name))


def firmware_path(root,prod,case):
    if case in oracle.BENCH:
        return root/"flow"/case/"firmware.bin"
    if case in native.WORKLOADS:
        return prod["output"]/"cases"/case/"firmware.bin"
    return root/("new" if case in mr.CASES else "stack")/case/"firmware.bin"


def measure(exes,p,rom,log,lat,boots):
    case=rom.parent.name
    if case in HISTORY:
        return stack.measure(exes,p,rom,log,lat,boots)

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
            jobs=[(version,p) for version in (("R12","R13") if hist else ("R13",)) for p in PROFILES]
            raw={v+"_"+p:[] for v,p in jobs}
            order=[]
            def sample(v,p,i,n):
                return measure(old if v=="R12" else new,p,rom,folder/f"{v}_{p}_{i}.csv",lat,n)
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
            item=dict(hybrid_vs_precision_percent=delta("R13_direct_256","R13_precision"),
                      hybrid_vs_native_percent=delta("R13_direct_256","R13_native"),
                      median_ips={k:rate(k) for k in raw})
            if hist:
                item["historical"]={}
                for p in PROFILES:
                    a,b="R12_"+p,"R13_"+p
                    noise=sum(summaries[k]["commits_per_second"]["relative_mad_percent"]
                              for k in (a,b))
                    change=delta(b,a)
                    fields=("cycles","commits","transactions","active_cycles","stalled_cycles",
                            "reset_cycles","halted_cycles","read_bytes","write_bytes")
                    check(all(x[f]==y[f] for x,y in zip(raw[a],raw[b]) for f in fields),
                          "Historical guest work changed")
                    arch=saved[tag]["summary"]["R12_"+p]["commits_per_second"]["median"]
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
            print("R3-013 IPS",tag,item["median_ips"],flush=True)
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
            tests={"R12":[],"R13":[]}
            for i in range(4):
                seq=[("R12",old),("R13",exes)]
                if i%2:
                    seq.reverse()
                for label,group in seq:
                    tests[label].append(measure(group,p,rom,
                        folder/f"review_{p}_{label}_{i}.csv",int(lat),100000))
            summary={k:perf.summarize(v) for k,v in tests.items()}
            def ratio(key):
                before=summary["R12"][key]
                after=summary["R13"][key]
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



def flow_cases(root,groups):
    reports={}
    coverage={(p,l):set() for p in PROFILES for l in LAT}
    jobs=[(k,None,2) for k in oracle.HEX]
    jobs.extend(("invoke",e,1) for e in oracle.EVENTS)
    jobs.extend((k,"boundary",5) for k in ("counter","call_loop"))
    for name,event,boots in jobs:
        folder=root/"flow"/name
        group=("limit" if name.startswith("cs_") else
               "rom" if name=="rom_call" else "seed" if name=="seed_call" else "cpu")
        exes=groups[group]
        reset_event=None if event=="boundary" else event
        os.environ["R3_RESET_KIND"]=("after_write" if event=="after_write" else
            "read" if event and (event=="fetch" or event.startswith("read")) else "write")
        for lat in LAT:
            answer=oracle.predict(name,lat,reset_event,boots)
            tag=f"{event or 'ordinary'}_L{lat}"
            save(folder/(tag+".expected.json"),dict(rows=answer.rows,journal=answer.journal,
                decisions=answer.decisions,reset_cycle=answer.reset_at,ss_base=oracle.segment(name),
                ram_sha256=d.digest(answer.ram),counts=answer.counts))
            for profile in PROFILES:
                path=folder/f"{tag}_{profile}.csv"
                test="reset" if reset_event else (
                    "boundary" if event=="boundary" and profile in d.HY else "none")
                metrics,_=d.execute(exes,profile,folder/"firmware.bin",path,"trace",lat,
                                    boots,test,answer.reset_at*10000,capacity=oracle.capacity(name))
                effects=verify(path,name,lat,answer,metrics)
                if test=="boundary":
                    text=path.with_suffix(".log").read_text()
                    for ps in (2559999,2560000,2560001):
                        check(f"R3_EVENT ps={ps} edges=256" in text,"Hybrid callback ordering")
                coverage[profile,lat].update(answer.decisions)
                if profile==d.P:
                    reference,first=path,effects
                else:
                    mem.compare_traces(reference,path,name+" "+path.stem)
                    check(effects==first,"Flow sidecar divergence")
                reports[name+"/"+path.stem]=dict(metrics=metrics,effects=effects,
                    reset_cycle=answer.reset_at,group=group,stimulus=test)
        save(root/"flow/cases.json",reports)
    os.environ["R3_RESET_KIND"]="write"
    wanted={(op,t) for op in range(112,128) for t in (False,True)}
    check(all(v==wanted for v in coverage.values()),"Incomplete branch directions")
    check(len(reports)==612,"Control-flow coverage")
    return dict(runs=len(reports),differential_pairs=len(reports)*2//3,
                oracle_samples=sum(x["metrics"]["cycles"] for x in reports.values()),
                directions={f"{p}_L{l}":sorted(v) for (p,l),v in coverage.items()},
                reset_runs=sum(v["stimulus"]=="reset" for v in reports.values()),
                boundary_runs=sum(v["stimulus"]=="boundary" for v in reports.values()))


def build_set(base,root,candidate,env,with_limit):
    groups={"cpu":stack.build_group(base,root,candidate,env)}
    fixtures={"rom":0xffff0000,"seed":0x30000}
    if with_limit:
        fixtures["limit"]=0
    for name,ss in fixtures.items():
        folder=root/(name+"_fixture")
        source=folder/"candidate"
        shutil.copytree(candidate["source"],source)
        bus=source/"x86_bus16.sv"
        inputs=bus.read_text()
        edits=[]
        if ss:
            edits.append(("SS_RESET_BASE = {12'd0, SS_RESET_SELECTOR, 4'd0}",
                          f"SS_RESET_BASE = 32'h{ss:08X}"))
        if name=="seed":
            edits.extend([("FLAGS_RESET_VALUE = 16'h0002","FLAGS_RESET_VALUE = 16'h0ED7"),
                ("GPR_RESET_BANK = {8{GPR_RESET_VALUE}}",
                 "GPR_RESET_BANK = {"+",".join(f"64'hA00{i}_0000_0000_0000"
                                                for i in reversed(range(8)))+"}")])
        if name=="limit":
            edits.append(("CS_LIMIT = 16'hFFFF","CS_LIMIT = 16'hFFF9"))
        for before,after in edits:
            check(inputs.count(before)==1,"Fixture input changed "+before)
            inputs=inputs.replace(before,after)
        bus.write_text(inputs)
        groups[name]=stack.build_group(base,folder,dict(candidate,source=source),env,ss)
    if with_limit:
        for key in groups:
            where=root if key=="cpu" else root/(key+"_fixture")
            for folder,kind in (("hybrid","standalone"),("references","systemc"),
                                ("references","standalone")):
                flags=d.load(where/folder/"results"/(kind+".effective_flags.json"))
                check(any(Path(a).name=="x86_flow16.sv" for a in flags["verilator"]),
                      "Missing branch execution module")
    save(root/"executables.json",{k:{p:str(x.relative_to(root)) for p,x in v.items()}
                                  for k,v in groups.items()})
    return groups


def replay(base,root,prod,groups,archive,baseline):
    stack.assemble(base,root)
    history=stack.historical(base,root,prod,groups["cpu"],archive)
    cases=stack.stack_cases(root,groups["cpu"],groups["rom"],groups["seed"])
    check(cases==d.load(baseline/"correctness.json")["stack"],"Stack coverage changed")
    for group,count in dict(history,stack=324).items():
        paths=list((root/group).rglob("*.csv"))
        check(len(paths)==count,"Missing R3-012 traces "+group)
        for path in paths:
            ref=baseline/path.relative_to(root)
            for x,y in zip((path,*d.sidecars(path)),(ref,*d.sidecars(ref))):
                check(native.digest(x)==native.digest(y),"R3-012 mismatch "+str(x))
    save(root/"r12_replay.json",dict(history=history,stack=cases,triples=sum(history.values())+324))


def check_sources(root,archive,files):
    for folder in ("references","hybrid"):
        manifest=d.load(archive/folder/"source_hashes.json")
        for f in (root/folder/"src").iterdir():
            if f.is_file() and f.suffix in (".cpp",".hpp",".sv"):
                check(native.digest(f)==manifest[f.name],"Historical source drift "+f.name)
    expected=d.load(archive/"rtl/source_hashes.json")
    for name in files:
        check(native.digest(root/"candidate"/name)==expected[name],"Historical RTL drift "+name)


def known_answers(root):
    # Independent constants for checking the validation model before compilation.
    expected={
        "counter": (26,64,0,0xfff9,0,0x46),
        "call_loop": (22,59,5,0xfffc,0,0x46),
        "invoke": (4,10,1,0xfff7,0x303,2),
        "nested": (5,13,2,0xfff4,0,2),
        "adjust4": (4,12,1,0xfff7,0x307,2),
        "adjust": (4,12,1,0xfff7,0x301,2),
    }
    for name,want in expected.items():
        a=oracle.predict(name,1,boots=1)
        r=a.rows[-1]
        got=(a.counts["commits"],a.counts["completed"],a.counts["writes"],
             r["eip"],r["rsp"],r["flags"])
        check(r["halted"] and got==want,f"Oracle check {name}: {got} expected {want}")
        if name=="invoke":
            check(a.ram[0x301:0x303]==bytes.fromhex("f6ff"),"Return bytes")
        if name=="nested":
            check(a.ram[0xfffc:0x10000]==bytes.fromhex("f7fff3ff"),"Nested bytes")
    for name,field,commits in (("cs_call","segment_fault",0),("cs_ret","segment_fault",2),
            ("cs_untaken","halted",2),("wrap_target","fetch_fault",1),
            ("wrap_call","fetch_fault",3),("wrap_halt","halted",2),
            ("split","segment_fault",1),("rom_call","data_fault",1)):
        a=oracle.predict(name,1,boots=1)
        check(a.rows[-1][field] and a.counts["commits"]==commits,"Oracle fault "+name)
    save(root/"oracle_preflight.json",expected)


def campaign(base,root):
    scripts=sorted(HERE.glob("*.py"))
    for path in scripts:
        ast.parse(path.read_bytes(),filename=str(path))
    save(root/"syntax.json",{f.name:native.digest(f) for f in scripts})
    print("R3-013 Python syntax checked",flush=True)
    known_answers(root)
    archive=base.PROJECT/"build/r3_011.dass0_15/results"
    baseline=base.PROJECT/"build/r3_012.vkixkc9s/results"
    for folder in (archive,baseline):
        status=d.load(folder/"validation.json")
        check(status["architecture"]=="PASS" and status["profile"]=="direct_256" and
              status["compiler"]==["-O3","-flto=thin"],"Bad baseline "+str(folder))
    cc,prefix=base.check_environment()
    sdk=native.resolve_macos_sdk()
    env=(cc,prefix,sdk)
    os.environ.update(SDKROOT=str(sdk),CCACHE_DISABLE="1",CMAKE_GENERATOR="Unix Makefiles",
                      R3_RESET_KIND="write",R3_TEST="none",R3_RESET_PS="0")
    save(root/"host.json",dict(perf.host_configuration(cc),sdk=str(sdk)))
    assemble(base,root)
    promotion=root/"R3-010D"
    prior=root/"R3-011"
    reference=root/"R3-012"
    for directory in (promotion,prior,reference):
        directory.mkdir()
    prod=d.promote(base,promotion,*env)
    eleven=mr.prepare(base,prior,prod)
    twelve=stack.prepare(base,reference,eleven)
    candidate=prepare(base,root,twelve)
    legacy=mr.build11(base,prior,eleven,*env,False)
    legacy.update(mr.build11(base,prior,eleven,*env,True))
    check_sources(prior,archive,mr.ACTIVE)
    stack.historical(base,prior,prod,legacy,archive)
    old=build_set(base,reference,twelve,env,False)
    check_sources(reference,baseline,mr.ACTIVE)
    replay(base,reference,prod,old,archive,baseline)
    groups=build_set(base,root,candidate,env,True)
    replay(base,root,prod,groups,archive,baseline)
    flow=flow_cases(root,groups)
    checks=d.load(root/"rtl/checks.json")
    gates={name:"PASS" for name in (
        "decode","jcc_512","jcc_both_directions","rel8","rel16","wrap",
        "call","nested","ret","ret_imm16","segment_limits","memory_faults",
        "flags_and_gpr","retirement","cancellation","post_commit_reset",
        "oracle","three_backends","synchronization","historical")}
    save(root/"correctness.json",dict(architecture="PASS",gates=gates,flow=flow,
        rtl=checks,replay=d.load(root/"r12_replay.json"),profiles=PROFILES,latencies=LAT))
    print("R3-013 correctness gates complete. Starting measurements.",flush=True)
    results=benchmarks(root,prod,old["cpu"],groups["cpu"],baseline)
    check(len(results)==51,"Incomplete workload matrix")
    review=investigate(base,root,prod,old["cpu"],groups["cpu"],results)
    result=dict(milestone="R3-013",architecture="PASS",benchmarks="MEASURED",
                profile="direct_256",compiler=["-O3","-flto=thin"],review=review,
                repetitions=6,boots=100000,baseline=str(baseline),
                comparisons="performance/comparison.json",correctness="correctness.json")
    save(root/"validation.json",result)
    return result


def run(base):
    builds=base.PROJECT/"build"
    builds.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="r3-013.",dir="/tmp") as stage:
        root=Path(stage)/"results"
        root.mkdir()
        try:
            result=campaign(base,root)
        except BaseException:
            (root/"failure.txt").write_text(traceback.format_exc())
            failed=Path(tempfile.mkdtemp(prefix="r3_013.failed.",dir=builds))
            shutil.move(str(root),str(failed/"results"))
            print("R3-013 FAILURE EVIDENCE",failed)
            raise
        dest=Path(tempfile.mkdtemp(prefix="r3_013.",dir=builds))
        shutil.move(str(root),str(dest/"results"))
    print("Artifacts:",dest)
    print("R3-013 VALIDATION PASS")
    print("Performance measured. Historical changes requiring review:",result["review"])
