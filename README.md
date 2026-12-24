# Rosetta 3

**An experimental Intel 64 virtual processor architecture for Apple Silicon.**

Rosetta 3 is an independent, open-source research and development project exploring an alternative approach to x86-64 execution on ARM64-based systems, particularly Apple Silicon Macs.

Inspired by Apple's Rosetta 2, this project aims to develop an RTL-defined virtual Intel 64 processor rather than relying on conventional binary translation as its primary execution mechanism.

> **Development status:** Early-stage architectural development. Not yet suitable for general-purpose application execution.

## Motivation

With Apple gradually transitioning away from Rosetta 2, the long-term availability of x86-64 compatibility on macOS is becoming increasingly uncertain.

Rosetta 2 is an exceptionally mature compatibility technology. However, Rosetta 3 explores a fundamentally different architectural approach to the same broader problem.

Instead of translating x86-64 instruction streams into ARM64 instructions through a conventional binary translation engine, Rosetta 3 aims to implement the architectural behavior of an Intel 64 processor using SystemVerilog, native host-side execution infrastructure, and x86 assembly-based validation.

The objective is to investigate how efficiently an RTL-defined virtual processor can execute on modern ARM64 hardware while preserving architectural correctness.

## Architectural Approach

Rosetta 3 is being developed around the following principles:

- **RTL-defined processor architecture:** SystemVerilog serves as the authoritative implementation of processor behavior.
- **Native ARM64 execution:** Processor models are compiled into native host executables using Verilator and optimized compilation pipelines.
- **Hybrid execution infrastructure:** Native processor execution is integrated with SystemC-based platform simulation.
- **Architectural correctness:** Processor state, instruction execution, memory transactions, and retirement behavior are validated through regression and differential testing.
- **Hardware-aware optimization:** ARM64 capabilities are leveraged wherever they provide measurable performance benefits without compromising architectural semantics.
- **Incremental ISA expansion:** Intel 64 functionality is introduced progressively through independently defined development milestones.

Not every x86 architectural feature has a direct ARM64 equivalent. Consequently, certain instructions and architectural behaviors will require additional implementation strategies, and compatibility limitations should be expected.

## Current Development Progress

The project has established the initial foundations of its processor architecture, including:

- Intel-compatible reset and instruction acquisition
- General-purpose register storage
- Basic scalar arithmetic and logical execution
- Architectural FLAGS handling
- Instruction retirement
- Memory transaction infrastructure
- Native ARM64 compilation with ThinLTO
- Hybrid SystemC execution infrastructure
- Multi-backend differential validation

Development is currently focused on expanding instruction decoding, general operand addressing, and segmented memory access.

Full Intel 64 compatibility remains a long-term objective.

## Development Philosophy

**Architectural correctness and execution performance are equally important engineering objectives.**

Rosetta 3 follows a milestone-driven development process in which architectural expansion is accompanied by regression testing, performance measurement, and independent validation.

Major architectural milestones will be published to this repository alongside their relevant implementations and validation results.

The intention is to build a technically credible foundation rather than announce ambitious capabilities before they actually exist.

## Development Roadmap

- [x] Initial processor reset architecture
- [x] Basic instruction acquisition and decoding
- [x] General-purpose register infrastructure
- [x] Scalar arithmetic and logical operations
- [x] Initial memory subsystem
- [x] Hybrid execution infrastructure
- [ ] General ModR/M decoding and effective address generation
- [ ] Stack operations
- [ ] Branching and control flow
- [ ] Extended integer instruction support
- [ ] Architectural exceptions and interrupts
- [ ] Protected-mode execution
- [ ] Paging and memory management
- [ ] Intel 64 long-mode execution
- [ ] Floating-point and SIMD extensions
- [ ] Application and operating-system compatibility

This roadmap is subject to revision as development progresses.

## A Note on Expectations

Before anyone starts preparing Reddit threads about the future of x86 gaming on Apple Silicon, please keep in mind that Rosetta 3 is still an experimental project.

The initial development estimate is approximately six to seven months of intensive work. This is an estimate, not a release commitment. Achieving meaningful Intel 64 compatibility may require considerably more time.

I would rather publish measurable engineering progress than generate unnecessary hype around functionality that does not yet exist.

Community feedback, architectural suggestions, constructive criticism, and technical discussions are always welcome.

## Technologies

| Technology | Purpose |
|---|---|
| SystemVerilog | Authoritative processor architecture |
| x86 Assembly | Firmware and architectural validation |
| Verilator | Native RTL compilation |
| SystemC | Platform simulation and integration |
| C/C++ | Host-side execution infrastructure |
| Python | Validation and automation |
| ARM64 | Primary host execution architecture |

## Disclaimer

Rosetta 3 is an independent project and is not affiliated with, endorsed by, or developed by Apple Inc. or Intel Corporation.

The project name reflects its inspiration and intended research direction. It does not represent an official successor to Apple's Rosetta 2.

## Contact

For technical discussions, suggestions, or collaboration:

**Email:** Anon-Sec-BTCC@proton.me

GitHub Issues may also be used for constructive technical discussions and reproducible bug reports.

---

**One architectural milestone at a time.**

Let's see how far we can take this. 🚀
