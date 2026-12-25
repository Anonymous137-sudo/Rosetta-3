#include <fstream>
#include <iostream>
#ifdef R3_INTEGER
#include "arc_model.hpp"
#else
#include "arc_cpu.hpp"
#endif

static unsigned count = 0;
static void check(bool ok, const char* why) {
    if (!ok) throw std::runtime_error(why);
}
#ifdef R3_INTEGER
static void test(std::ifstream& in) {
    r3::ArcModel cpu;
    unsigned enable, op, lhs, rhs, ax, dx, flags, shift, lo, hi, out, fault, errors = 0;
    while (in >> enable >> op >> lhs >> rhs >> ax >> dx >> flags >> shift >> lo >> hi >> out >> fault) {
        cpu.write(port::enable, enable);
        cpu.write(port::operation, op);
        cpu.write(port::lhs, lhs);
        cpu.write(port::rhs, rhs);
        cpu.write(port::ax, ax);
        cpu.write(port::dx, dx);
        cpu.write(port::flags_in, flags);
        cpu.write(port::shift_count, shift);
        cpu.eval();
        check(cpu.read(port::result) == lo && cpu.read(port::result_high) == hi &&
              cpu.read(port::flags_out) == out && cpu.read(port::divide_error) == fault,
              "Integer vector mismatch");
        errors += fault;
        ++count;
    }
    check(count == 766734 && errors == 24387, "Incomplete integer coverage");
}
#else
static void test(std::ifstream& in) {
    r3::Cpu cpu;
    unsigned insn, len, kind, addr, dst, value, ss;
    const std::array<std::uint64_t,8> seed{
        0xA00000000000A55AULL,0xC011111100001357ULL,0xD022222200005678ULL,0xB03333330000FFF0ULL,
        0x5044444400001111ULL,0xB055555500000100ULL,0x5166666600000020ULL,0xD177777700000040ULL};
    auto tick = [&](bool reset, bool ready, bool valid, unsigned data) {
        r3::MemoryResponse rsp{ready,valid,false,static_cast<std::uint16_t>(data)};
        cpu.respond(rsp);
        auto req = cpu.prepare(reset,false,false,true);
        cpu.rising();
        cpu.falling({});
        return req;
    };
    auto unchanged = [&] {
        auto s = cpu.sample();
        check(!s.commit && s.eip == 0xfff0 && s.gpr == seed && s.flags == 0x0ed7,
              "Mutation before retirement");
    };
    auto transfer = [&](unsigned pa, unsigned mask, bool write, unsigned data) {
        for (unsigned i=0; i<3; ++i) {
            auto r = tick(false,i==2,false,0);
            check(r.valid && r.address==pa && r.write==write && r.enables==mask &&
                  (!write || r.wdata==value), "Incorrect bus request");
            unchanged();
        }
        for (int i=0; i<2; ++i) {
            check(!tick(false,false,false,0).valid && cpu.sample().pending,"Duplicate or lost request");
            unchanged();
        }
        tick(false,false,true,data);
        check(!cpu.sample().pending,"Unconsumed response");
    };
    while (in >> insn >> len >> kind >> addr >> dst >> value >> ss) {
        tick(true,false,true,0xdead);
        unchanged();
        for (unsigned i=0; i<len; ++i) {
            transfer(0xfffffff0u+i,1,false,(insn>>(8*i))&255);
            unchanged();
        }
        if (kind==0 || kind==3)
            check(!tick(false,false,false,0).valid,"Unexpected operand access");
        else
            transfer(addr,3,kind==2,0xc39a);
        auto s = cpu.sample();
        check(!s.unsupported && !s.data_fault && !s.fetch_fault && !s.halted &&
              s.flags==0xed7 && s.ss_base==0x30000 && s.ds_base==0x10000 &&
              s.ss_limit==0xfffe && s.fetch==0xffff0000u+s.eip,"Segment or flags mismatch");
        if (kind==3) {
            unchanged();
            check(s.segment_fault,"Missing segment fault");
        } else {
            auto expected = seed;
            if (kind!=2) expected.at(dst) = (expected.at(dst)&~0xffffULL)|value;
            check(s.commit && !s.segment_fault && s.gpr==expected && s.eip==0xfff0+len,
                  "ModR/M retirement mismatch");
            tick(false,false,true,0xdead);
            check(!cpu.sample().commit && cpu.sample().gpr==expected && cpu.sample().eip==s.eip,
                  "Duplicate retirement");
        }
        ++count;
    }
    check(count == 1840,"Incomplete addressing coverage");
}
#endif
int main(int argc,char** argv) {
    try {
        check(argc==2,"Expected vector file");
        std::ifstream vectors(argv[1]);
        vectors >> std::hex;
        test(vectors);
        check(vectors.eof(),"Malformed vectors");
        std::cout << "ARC VECTORS PASS " << count << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "Vector " << count << ": " << e.what() << '\n';
        return 1;
    }
}
