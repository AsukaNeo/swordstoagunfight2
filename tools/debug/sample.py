#!/usr/bin/env python3
"""sample.py - what is each thread of a running game doing?

  py -3 tools/debug/sample.py [samples] [ms between]

Suspends every thread a moment at a time, reads RIP and the top of its native
stack, and resolves whatever points into the exe through the link map. Lifted
functions are sub_XXXXXXXX there, so this names guest code without a debugger.
Stack words are scanned, not unwound: old return addresses show up too, so read
the counts, not a single chain.
"""
import bisect, collections, ctypes, ctypes.wintypes as w, re, struct, sys, time

MAP = "build/Release/swordstoagunfight2.map"
EXE = "swordstoagunfight2.exe"
STACK_BYTES = 0x1800
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.OpenProcess.restype = w.HANDLE
k.OpenThread.restype = w.HANDLE
k.CreateToolhelp32Snapshot.restype = w.HANDLE
k.SuspendThread.argtypes = [w.HANDLE]
k.ResumeThread.argtypes = [w.HANDLE]
k.CloseHandle.argtypes = [w.HANDLE]
k.GetThreadContext.argtypes = [w.HANDLE, ctypes.c_void_p]
k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]

class PE32(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("u", w.DWORD), ("pid", w.DWORD), ("h", ctypes.c_size_t), ("m", w.DWORD),
                ("t", w.DWORD), ("ppid", w.DWORD), ("p", w.LONG), ("f", w.DWORD), ("name", ctypes.c_char * 260)]
class TE32(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("u", w.DWORD), ("tid", w.DWORD), ("pid", w.DWORD), ("b", w.LONG), ("d", w.LONG), ("f", w.DWORD)]
class ME32(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("id", w.DWORD), ("pid", w.DWORD), ("g", w.DWORD), ("pg", w.DWORD),
                ("base", ctypes.c_void_p), ("size", w.DWORD), ("hm", ctypes.c_void_p), ("name", ctypes.c_char * 256), ("path", ctypes.c_char * 260)]

def load_map():
    rx = re.compile(r'^\s*[0-9a-fA-F]{4}:[0-9a-fA-F]{8}\s+(\S+)\s+([0-9a-fA-F]{8,16})\s+(?:f\s+)?(?:i\s+)?(\S+)\s*$')
    pref, syms = None, []
    for ln in open(MAP, errors="replace"):
        if pref is None:
            if "Preferred load address is" in ln:
                pref = int(ln.split()[-1], 16)
            continue
        m = rx.match(ln)
        if m and int(m.group(2), 16) >= pref:
            syms.append((int(m.group(2), 16) - pref, m.group(1)))
    syms.sort()
    return [s[0] for s in syms], [s[1] for s in syms]

def find_pid():
    snap = k.CreateToolhelp32Snapshot(2, 0)
    e = PE32(); e.dwSize = ctypes.sizeof(e)
    ok, pid = k.Process32First(snap, ctypes.byref(e)), None
    while ok:
        if e.name.decode(errors="replace").lower() == EXE:
            pid = e.pid
        ok = k.Process32Next(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return pid

def threads(pid):
    snap = k.CreateToolhelp32Snapshot(4, 0)
    e = TE32(); e.dwSize = ctypes.sizeof(e)
    out, ok = [], k.Thread32First(snap, ctypes.byref(e))
    while ok:
        if e.pid == pid:
            out.append(e.tid)
        ok = k.Thread32Next(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return out

def module_base(pid):
    snap = k.CreateToolhelp32Snapshot(8 | 0x10, pid)
    e = ME32(); e.dwSize = ctypes.sizeof(e)
    k.Module32First(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return e.base, e.size

def main():
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    gap = int(sys.argv[2]) if len(sys.argv) > 2 else 25
    rvas, names = load_map()
    pid = find_pid()
    if not pid:
        sys.exit("game not running")
    proc = k.OpenProcess(0x1F0FFF, False, pid)
    base, size = module_base(pid)
    def sym(addr):
        rva = addr - base
        if not 0 <= rva < size:
            return None
        return names[max(bisect.bisect_right(rvas, rva) - 1, 0)]
    buf = ctypes.create_string_buffer(1232 + 16)
    ctx = ctypes.cast(ctypes.addressof(buf) + (16 - ctypes.addressof(buf) % 16) % 16, ctypes.c_void_p)
    top = collections.defaultdict(collections.Counter)
    seen = collections.defaultdict(collections.Counter)
    count = collections.Counter()
    for _ in range(samples):
        for tid in threads(pid):
            h = k.OpenThread(0x1FFFFF, False, tid)
            if not h:
                continue
            k.SuspendThread(h)
            ctypes.memset(ctx, 0, 1232)
            struct.pack_into("<I", (ctypes.c_char * 1232).from_address(ctx.value), 0x30, 0x10000B)
            if k.GetThreadContext(h, ctx):
                raw = ctypes.string_at(ctx.value, 1232)
                rsp, rip = struct.unpack_from("<Q", raw, 0x98)[0], struct.unpack_from("<Q", raw, 0xF8)[0]
                stack = ctypes.create_string_buffer(STACK_BYTES)
                got = ctypes.c_size_t(0)
                k.ReadProcessMemory(proc, ctypes.c_void_p(rsp), stack, STACK_BYTES, ctypes.byref(got))
                count[tid] += 1
                frames = [sym(rip) or "(outside exe)"]
                for off in range(0, got.value - 7, 8):
                    s = sym(struct.unpack_from("<Q", stack.raw, off)[0])
                    if s and s not in frames:
                        frames.append(s)
                top[tid][frames[0]] += 1
                for f in frames:
                    seen[tid][f] += 1
            k.ResumeThread(h)
            k.CloseHandle(h)
        time.sleep(gap / 1000)
    for tid in sorted(count, key=lambda t: -sum(1 for f in seen[t] if f.startswith("sub_"))):
        print(f"--- thread {tid} ({count[tid]} samples)")
        print("  at:", ", ".join(f"{n}x{c}" for n, c in top[tid].most_common(5)))
        guest = [(n, c) for n, c in seen[tid].most_common() if n.startswith("sub_")][:24]
        print("  guest on stack:", " ".join(f"{n[4:]}x{c}" for n, c in guest))
        other = [(n, c) for n, c in seen[tid].most_common() if not n.startswith("sub_")][:8]
        print("  native on stack:", " ".join(f"{n}x{c}" for n, c in other))

main()
