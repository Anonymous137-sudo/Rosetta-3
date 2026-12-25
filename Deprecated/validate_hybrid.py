"""R3-010D. All compilation and simulation take place outside the checkout."""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import statistics as stat
import subprocess
import tempfile
import traceback

import performance as perf
import validate_memory as mem
import validate_native as native
import validate_structural as st

HERE = Path(__file__).resolve().parent / "r3d"
Q = (1, 4, 16, 64, 256)
P, N = "precision", "native"
HY = {f"{mode}_{q}": (mode, q)
      for mode in ("conventional", "direct") for q in Q}
BOOTS = 100000
ROUNDS = 6
check, save = native.require, native.save


def load(path):
    return json.loads(path.read_text())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_flags(output, kind, config, sdk, platform):
    native.inspect_effective_flags(output, kind, config)
    actual = load(output / f"{kind}.effective_flags.json")
    link = actual["link"]
    for args in [link] + [row["arguments"] for row in actual["compilation_units"]]:
        check("-isysroot" in args and Path(args[args.index("-isysroot")+1]).resolve() == sdk,
              "Unexpected SDK")
        check("-O3" in args and "-flto=thin" in args and
              not any(s in args for s in ("-fno-lto", "-flto", "-flto=full", "-Ofast",
                                         "-ffast-math", "-funsafe-math-optimizations")),
              "Compiler or linker policy mismatch")
    libs = [s for s in link if "libsystemc" in s or s == "-lsystemc"]
    check(bool(libs) == platform, f"SystemC linkage mismatch: {libs}")
    flags = actual["verilator"]
    check(("--sc" in flags) == (kind == "systemc") and
          ("--cc" in flags) == (kind == "standalone"), "Wrong core type")
    return libs


def promote(base, root, cc, prefix, sdk):
    spec = load(HERE / "production.json")
    check(spec["flags"]==["-O3","-flto=thin"],"Invalid production flags")
    archive = base.PROJECT / "build" / spec["reference"] / "results"
    old = load(archive / "validation.json")
    check(old["status"] == "VALIDATION_PASS" and
          old["adoption"]["performance_adoption"] == "ADOPTED" and
          old["adoption"]["recommended_variant"] == spec["variant"], "Winner changed")
    win = archive / "variants" / spec["variant"]
    reference = native.inspect_reference(base, root)
    frozen = {b: st.frozen_results(base, b)[0] for b in native.BACKENDS}
    original = root / "original"
    original.mkdir()
    base.copy_sources(original)
    mem.install_sources(base, original)
    shutil.copy2(base.PROJECT / "tb/x86_structural_miter_tb.sv", original)
    native.verify_original(original, reference)
    save(root / "original.json", st.source_manifest(original))
    check(set(st.ACTIVE_RTL) == set(spec["rtl"]), "Unexpected production files")
    for name, row in spec["rtl"].items():
        check(native.digest(base.PROJECT / row["source"]) == row["sha256"] ==
              native.digest(win / "src" / name), f"Production lock mismatch: {name}")
    # Two builds only. Original reference, then selected production profile.
    args = (base, cc, prefix, original, reference, frozen, root)
    baseline = native.build_candidate(*args, native.configuration("baseline"), None, {})
    cfg = native.configuration("production", structure="combined", native="ThinLTO")
    prod = native.build_candidate(*args, cfg, baseline, {})
    for name, row in spec["rtl"].items():
        check(native.digest(prod["source"] / name) == row["sha256"], name)
    for b in native.BACKENDS:
        verify_flags(prod["output"], b, cfg, sdk, b == "systemc")
        paths = list((prod["output"] / "cases").glob(f"*/{b}.*.csv"))
        check(len(paths) == 28, "Incomplete production coverage")
        for file in paths:
            mem.compare_traces(win / "results/cases" / file.parent.name / file.name,
                               file, "Frozen R3-010C winner")
    check(prod["report"]["miter"]["comparisons"] >= 100000 and
          len(prod["report"]["regressions"]) == 9, "Promotion regression failure")
    save(root / "promotion.json", dict(status="PASS", profile=spec,
         original=baseline["equivalence"], production=prod["equivalence"],
         compiler=cfg, frozen_winner_traces=56, builds=prod["report"]["builds"]))
    print("R3-010C PRODUCTION PROFILE VERIFIED", flush=True)
    return prod


def build(base, root, prod, cc, prefix, sdk, hybrid):
    kind = "hybrid" if hybrid else "references"
    folder = root / kind
    src = folder / "src"
    out = folder / "results"
    shutil.copytree(prod["source"], src)
    out.mkdir()
    for name in ("memory_sim.hpp", "physical_memory.hpp"):
        shutil.copy2(HERE / name, src)
    if hybrid:
        for name in ("hybrid_cpu.cpp", "platform.cpp", "bridge.hpp"):
            shutil.copy2(HERE / name, src)
        cmake = src / "CMakeLists.txt"
        text = cmake.read_text()
        check(text.count("memory_standalone.cpp") == 1, "CMake source mismatch")
        cmake.write_text(text.replace("memory_standalone.cpp","hybrid_cpu.cpp platform.cpp")
                         + "\n" + (HERE / "Hybrid.cmake").read_text())
    for rtl in st.ACTIVE_RTL:
        check(native.digest(src / rtl) == native.digest(prod["source"] / rtl),
              "Profile changed processor RTL")
    save(folder / "source_hashes.json", st.source_manifest(src))
    result = {}
    for b in (["standalone"] if hybrid else ["systemc", "standalone"]):
        name = "hybrid" if hybrid else (P if b == "systemc" else N)
        exe, details = mem.build_backend(base, src, out, b, cc, prefix, "O3", False)
        details["systemc"] = verify_flags(out, b, prod["configuration"], sdk, name != N)
        details["model"] = st.inspect_generated(out, b)
        details["executable"] = str(exe.relative_to(root))
        save(folder / f"{name}.json", details)
        result[name] = exe
    return result


def record(text, prefix):
    lines = [line for line in text.splitlines() if line.startswith(prefix+" ")]
    check(len(lines) == 1, f"Expected one {prefix} record")
    return dict(word.split("=",1) for word in lines[0].split()[1:])


def execute(exes, profile, firmware, path, mode, latency, boots, test="none",
            reset_ps=0, timed=False, capacity=mem.RAM_SIZE):
    hybrid = profile in HY
    backend = "hybrid" if hybrid else ("systemc" if profile == P else "standalone")
    mempath, q = HY.get(profile, ("conventional", 1))
    env = dict(os.environ, R3_QUANTUM=str(q), R3_MEMORY=mempath, R3_TEST=test,
               R3_RESET_PS=str(reset_ps), R3_PROFILE=str(int(timed)))
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(exes["hybrid" if hybrid else profile]), mode, str(firmware), str(path),
           str(latency), str(boots), str(capacity)]
    run = subprocess.run(cmd, cwd=path.parent, capture_output=True, text=True, env=env)
    log = run.stdout + "\n" + run.stderr
    path.with_suffix(".log").write_text(log)
    check(run.returncode == 0 and "R3_MEMORY_UNIT_PASS" in log,
          f"{profile} failed at {path.name}\n{log[-1200:]}")
    raw = record(log, "R3_MEMORY_METRICS")
    check(raw.pop("backend") == backend, "Backend identity mismatch")
    metrics = {k: int(v) if v.isdecimal() else float(v) for k,v in raw.items()}
    check(metrics["accepted"] == metrics["completed"] + metrics["cancelled"],
          "Transaction imbalance")
    if hybrid:
        counters = {k:int(v) if v.isdecimal() else float(v)
                    for k,v in record(log,"R3_OPT001").items()}
        bus = {k:int(v) for k,v in record(log,"R3_BRIDGE").items()}
        cycles = counters["cycles"]
        check(bus["calls"] == cycles == metrics["cycles"] and
              counters["rtl_evaluations"] == 5*cycles and
              counters["kernel_entries"] == bus["entries"] >= bus["syncs"] > 0 and
              counters["commits"] == metrics["commits"] and
              counters["transactions"] == metrics["completed"] and
              bus["direct"] == int(mempath=="direct") and bus["q"] == q,
              "Bridge counter mismatch")
        check(sum(counters[k+"_cycles"] for k in
                  ("active","stalled","reset","halted","stopped")) == cycles,
              "Incorrect hybrid cycle distribution")
        check(bus["stores"] == (metrics["writes"] if bus["direct"] else 0),
              "Incorrect fast path store count")
        if not bus["direct"]:
            check(bus["checks"] == 0, "Unrequested direct access")
        if mode == "benchmark" and bus["direct"]:
            check(bus["checks"] >= 2*boots, "Fast path not exercised")
        check(bus["markers"] == {"none":0,"boundary":3,"reset":1}[test],
              "Event delivery mismatch")
        counters.update(bridge_calls=bus["calls"], synchronizations=bus["syncs"],
                        service_ns=bus["service_ns"] if timed else None,
                        sync_ns=bus["sync_ns"] if timed else None,
                        direct_hits=bus["checks"], direct_stores=bus["stores"])
        counters["memory_activations"] = None
    else:
        counters = perf.parse_opt_metrics(log, backend, metrics, False)
    if mode == "benchmark":
        perf.verify_benchmark(counters, firmware.parent.name, latency, boots)
        check(metrics["writes"] == boots and not metrics["faults"] and
              not metrics["cancelled"], "Incorrect benchmark effects")
    check(all(x is None or (math.isfinite(x) and x >= 0) for x in counters.values()),
          "Invalid performance values")
    return metrics, counters


def sidecars(path):
    return Path(str(path)+".bus"), Path(str(path)+".ram")


def oracle(path, rows, image, latency, capacity=mem.RAM_SIZE):
    """Independently replay only observed bus transactions, never instructions."""
    bus, snapshot = sidecars(path)
    ram = bytearray(capacity)
    ram[0x201:0x203] = b"\xff\x7f"
    pending = None
    last = 0
    counts = dict(accepted=0, completed=0, cancelled=0, writes=0, faults=0)
    with bus.open() as stream:
        for line in csv.reader(stream):
            edge, kind = int(line[0]), line[1]
            check(last < edge <= len(rows), "Invalid transaction edge")
            last = edge
            sample = rows[edge-1]
            check(int(sample["reset"]) == int(kind in ("R","X")), "Bad reset ordering")
            if kind == "R":
                check(pending is None, "Lost outstanding request")
            elif kind == "A":
                check(pending is None, "Overlapping request")
                pending = (edge, list(map(int,line[2:])))
                counts["accepted"] += 1
            else:
                check(pending is not None, "Orphan completion")
                start, req = pending
                pending = None
                check(req == list(map(int,line[2:6])), "Request changed in flight")
                if kind == "X":
                    check(edge-start <= latency and not int(sample["commit"]), "Bad cancel")
                    counts["cancelled"] += 1
                else:
                    check(kind=="C" and edge-start==latency, "Bad response latency")
                    addr, write, mask, value = req
                    indices = [i for i in (0,1) if mask & (1<<i)]
                    def region(a):
                        if 0 <= a < len(ram):
                            return "ram"
                        if 0xfffffff0 <= a <= 0xffffffff:
                            return "rom"
                        return "bad"
                    types = {region(addr+i) for i in indices}
                    fault = (mask not in (1,2,3) or len(types)!=1 or "bad" in types
                             or (write and types != {"ram"}))
                    result = 0
                    if fault:
                        counts["faults"] += 1
                    elif write:
                        check(int(sample["commit"])==1, "Store without retirement")
                        counts["writes"] += 1
                        for i in indices:
                            ram[addr+i] = (value >> (8*i)) & 255
                    else:
                        for i in indices:
                            a = addr+i
                            result |= (ram[a] if a<len(ram) else image[a-0xfffffff0]) << (8*i)
                    check([int(fault), result]==list(map(int,line[6:])), "Incorrect bus response")
                    counts["completed"] += 1
            check(all(int(sample[k])==v for k,v in counts.items()), "Bus accounting mismatch")
    check(pending is None and all(int(rows[-1][k])==v for k,v in counts.items()),
          "Unfinished request")
    check(snapshot.read_bytes()==ram, "RAM differs from bus replay")
    return dict(bus=native.digest(bus), ram=digest(ram), **counts)


def validate(base, root, prod, exes, profiles):
    cases = [(case,lat,"trace",2,f"latency_{lat}") for case in prod["images"]
             for lat in native.LATENCIES]
    cases.append(("memory_reload",5,"cancel",1,"cancel_store"))
    reference = {}
    reports = {}
    for profile in profiles:
        report = {}
        cycles = fields = 0
        for case,lat,mode,boots,label in cases:
            directory = prod["output"] / "cases" / case
            path = root/"traces"/profile/case/(label+".csv")
            metrics, _ = execute(exes,profile,directory/"firmware.bin",path,mode,lat,boots)
            rows = mem.compare_traces(directory/f"systemc.{label}.csv",path,profile)
            mem.compare_traces(directory/f"standalone.{label}.csv",path,profile)
            if mode=="cancel":
                mem.validate_cancellation(rows,metrics)
            else:
                mem.verify_samples(base,case,rows,boots,lat)
            check(sum(int(row["commit"]) for row in rows)==metrics["commits"],
                  "Commit accounting failure")
            data = oracle(path,rows,prod["images"][case],lat)
            tag = case+"/"+label
            if tag in reference:
                check(data==reference[tag],"Journal or RAM mismatch: "+tag)
            reference[tag] = data
            report[tag] = data
            cycles += len(rows)
            fields += len(rows)*len(rows[0])
        check((cycles,fields)==(2363,87431), "Trace coverage changed")
        reports[profile] = dict(cycles=cycles,fields=fields,effects=report)
        save(root/"equivalence.json",reports)
        print("TRACE AND RAM PASS",profile,flush=True)
    return reports


def synchronization(base,root,prod,exes,profiles):
    tests = {}
    case = "memory_reload"
    directory = prod["output"]/"cases"/case
    firmware = directory/"firmware.bin"
    for latency in native.LATENCIES:
        # Nine boots keep even Q=256 inside the test at latency one.
        ref = root/"events"/f"reference_{latency}.csv"
        execute(exes,P,firmware,ref,"trace",latency,9)
        rows = mem.read_trace(ref)
        mem.verify_samples(base,case,rows,9,latency)
        expected = oracle(ref,rows,prod["images"][case],latency)
        for profile in profiles:
            if profile not in HY:
                continue
            file = ref.parent/f"{profile}_{latency}.csv"
            execute(exes,profile,firmware,file,"trace",latency,9,"boundary")
            current = mem.compare_traces(ref,file,"Timed event ordering")
            check(oracle(file,current,prod["images"][case],latency)==expected,
                  "Boundary test changed RAM")
            q = HY[profile][1]
            tests[f"{profile}/{latency}"] = [q*10000+i for i in (-1,0,1)]
            if latency==5:
                old = directory/"systemc.cancel_store.csv"
                resets = [i for i,row in enumerate(mem.read_trace(old)) if int(row["reset"])]
                check(len(resets)==2, "Cancellation reference changed")
                # The harness is in trace mode. Only the platform callback asserts reset.
                cancel = ref.parent/f"{profile}_callback.csv"
                metrics,_ = execute(exes,profile,firmware,cancel,"trace",5,1,
                                    "reset",resets[1]*10000)
                current = mem.compare_traces(old,cancel,"SystemC reset injection")
                mem.validate_cancellation(current,metrics)
                oracle(cancel,current,prod["images"][case],5)
                tests[profile+"/reset_ps"] = resets[1]*10000
    save(root/"synchronization.json",tests)
    return tests


def benchmark(root, prod, exes, profiles, phase, repetitions, boots):
    folder = root/"benchmarks"/phase
    data = {}
    order = []
    for case in native.WORKLOADS:
        for lat in native.LATENCIES:
            name=f"{case}_L{lat}"
            firmware=prod["output"]/"cases"/case/"firmware.bin"
            def sample(p, label, n, timed=False):
                path=folder/name/f"{p}_{label}.csv"
                return execute(exes,p,firmware,path,"benchmark",lat,n,timed=timed)[1]
            raw = {p:[] for p in profiles}
            for p in profiles:
                sample(p,"warm",5000)
            for i in range(repetitions):
                start=(i//2)%len(profiles)
                seq=profiles[start:]+profiles[:start]
                if i%2:
                    seq.reverse()
                order.append([name,i,seq])
                for p in seq:
                    raw[p].append(sample(p,i,boots))
            data[name]={}
            for p in profiles:
                samples = raw[p]
                summary = perf.summarize(samples)
                data[name][p]=dict(raw=samples,summary=summary)
                if p in HY:
                    t=sample(p,"service",5000,True)
                    data[name][p]["separate_sync_ns_per_edge"]=t["sync_ns"]/t["bridge_calls"]
                    data[name][p]["separate_service_ns_per_edge"]=t["service_ns"]/t["bridge_calls"]
                print(phase,name,p,round(summary["commits_per_second"]["median"]),"IPS",flush=True)
            save(folder/"measurements.json",data)
            save(folder/"order.json",order)
    return data


def score(data,p,reference):
    speed="commits_per_second"
    ratios,noise,details=[],[],{}
    rounds=[]
    for name,work in data.items():
        a,b=work[reference],work[p]
        x,y=a["summary"][speed],b["summary"][speed]
        ratio=y["median"]/x["median"]
        ratios.append(ratio)
        noise.append(x["relative_mad_percent"]+y["relative_mad_percent"])
        details[name]=dict(reference=x,candidate=y,change_percent=100*(ratio-1))
        pairs=[v[speed]/u[speed] for u,v in zip(a["raw"],b["raw"])]
        if not rounds:
            rounds=[[] for _ in pairs]
        for r,value in zip(rounds,pairs):
            r.append(value)
    changes=[100*(stat.geometric_mean(r)-1) for r in rounds]
    return dict(change_percent=100*(stat.geometric_mean(ratios)-1),
                worst_percent=100*(min(ratios)-1),noise_percent=stat.median(noise),
                paired_changes=changes,positive=sum(x>0 for x in changes),workloads=details)


def decision(screen,final):
    report={}
    for p in HY:
        a,b=score(screen,p,P),score(final,p,P)
        eligible=(a["change_percent"]>0 and b["positive"]>=5 and
                  b["change_percent"]>b["noise_percent"])
        report[p]=dict(screen=a,vs_precision=b,vs_native=score(final,p,N),eligible=eligible)
    choices=[p for p in HY if report[p]["eligible"]]
    selected=max(choices,key=lambda p:report[p]["vs_precision"]["change_percent"],
                 default=P)
    return dict(selected=selected,
                recommendation="HYBRID RECOMMENDED" if choices else "PRECISION RETAINED",
                profiles=report,production_files_changed=False)


def campaign(base,root,selection):
    cc,prefix=base.check_environment()
    sdk=native.resolve_macos_sdk()
    os.environ.update(SDKROOT=str(sdk), CCACHE_DISABLE="1", CMAKE_GENERATOR="Unix Makefiles")
    save(root/"host.json",dict(perf.host_configuration(cc),sdk=str(sdk)))
    save(root/"runner_hashes.json",{p.name:native.digest(p)
         for p in [*HERE.glob("*"), *HERE.parent.glob("*.py")] if p.is_file()})
    prod=promote(base,root,cc,prefix,sdk)
    exes=build(base,root,prod,cc,prefix,sdk,False)
    if selection in ("all","hybrid"):
        exes.update(build(base,root,prod,cc,prefix,sdk,True))
    profiles=([P,N,*HY] if selection=="all" else
              list(HY) if selection=="hybrid" else [selection])
    save(root/"executables.json",{k:str(v.relative_to(root)) for k,v in exes.items()})
    reports=validate(base,root,prod,exes,profiles)
    fault_cases(base,root,exes,profiles)
    tests=synchronization(base,root,prod,exes,profiles) if selection in ("all","hybrid") else {}
    if selection!="all":
        save(root/"profile_only.json",dict(selection=selection,status="PROFILE_ONLY",
             tests=len(tests),profiles=profiles))
        return None
    check(set(reports)=={P,N,*HY} and len(tests)==4*len(HY),"Incomplete hybrid gates")
    # Score the exact promoted binaries. Audit builds add trace-only journals.
    exes[P]=prod["executables"]["systemc"]
    exes[N]=prod["executables"]["standalone"]
    save(root/"scored_executables.json",{k:str(v.relative_to(root)) for k,v in exes.items()})
    screen=benchmark(root,prod,exes,profiles,"screen",2,20000)
    final=benchmark(root,prod,exes,list(reversed(profiles)),"confirmation",ROUNDS,BOOTS)
    result=decision(screen,final)
    save(root/"adoption.json",result)
    save(root/"validation.json",dict(milestone="R3-010D",architecture="PASS",
         three_backend_equivalence="PASS",synchronization="PASS",
         performance_confirmation="MEASURED",confirmation_repetitions=ROUNDS,
         boots=BOOTS,profiles=profiles,trace_cycles_per_profile=2363,
         fields_per_profile=87431,boundary_callbacks=90,platform_reset_cases=10,
         recommendation=result["recommendation"],selected=result["selected"]))
    return result


def run(base,selection="all"):
    build_root=base.PROJECT/"build"
    build_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="r3-010d.") as stage:
        root=Path(stage)/"results"
        root.mkdir()
        try:
            result=campaign(base,root,selection)
        except BaseException:
            (root/"failure.txt").write_text(traceback.format_exc())
            failed=Path(tempfile.mkdtemp(dir=build_root,prefix="r3_010d.failed."))
            shutil.move(str(root),str(failed/"results"))
            print("R3-010D FAILURE EVIDENCE",failed)
            raise
        prefix="r3_010d." if result else "r3_010d.profile."
        dest=Path(tempfile.mkdtemp(dir=build_root,prefix=prefix))
        shutil.move(str(root),str(dest/"results"))
    print("Artifacts:",dest)
    if result is None:
        print("R3-010D PROFILE ONLY",selection)
        return
    print("R3-010D VALIDATION PASS")
    print("Performance recommendation:",result["recommendation"])
    print("Recommended profile:",result["selected"])


def fault_cases(base,root,exes,profiles):
    # A test-only 4 KiB region forces an otherwise unreachable bus fault.
    # All production and benchmark cases keep 1 MiB.
    out=root/"faults"
    out.mkdir()
    report={}
    for name,asm,encoding,retired in (
        ("read","mov ax, [0x0fff]","a1ff0f",0),
        ("write","mov ax, 0xbeef\nmov [0x0fff], ax","b8efbea3ff0f",1),
    ):
        source=out/f"{name}.asm"
        binary=out/f"{name}.bin"
        source.write_text("bits 16\n"+asm+"\nhlt\ntimes 16-($-$$) db 0x90\n")
        base.execute(["nasm","-f","bin",source,"-o",binary],out)
        check(binary.read_bytes()==bytes.fromhex(encoding+"f4").ljust(16,b"\x90"),
              "Fault fixture encoding")
        for lat in native.LATENCIES:
            ref=None
            expected=None
            for p in dict.fromkeys([P,*profiles]):
                path=out/f"{name}_{lat}_{p}.csv"
                metrics,_=execute(exes,p,binary,path,"trace",lat,2,capacity=4096)
                rows=mem.read_trace(path)
                effects=oracle(path,rows,binary.read_bytes(),lat,4096)
                check(metrics["faults"]==2 and metrics["writes"]==0 and
                      metrics["commits"]==2*retired, "Fault side effects")
                for boot in (0,1):
                    seq=[r for r in rows if int(r["boot"])==boot]
                    check(seq[0]["reset"]=="1" and seq[0]["data_fault"]=="0" and
                          seq[-1]["data_fault"]=="1" and seq[-1]["commit"]=="0" and
                          int(seq[-1]["eip"],16)==0xfff0+3*retired and
                          int(seq[-1]["rax"],16)==0xbeef*retired,"Fault recovery")
                if ref is None:
                    ref,expected=path,effects
                else:
                    mem.compare_traces(ref,path,"Fault "+name)
                    check(effects==expected,"Fault journal mismatch")
                report[path.stem]=effects
    save(out/"faults.json",report)
