/**
 * Manual function overrides and ICALL diagnostics
 *
 * This file provides:
 *   - recomp_lookup_manual()  : intercept specific Xbox VAs with hand-written code
 *   - recomp_icall_fail_log() : log when an indirect call target can't be resolved
 *   - ICALL trace ring buffer  : globals used by the RECOMP_ICALL macro
 *
 * The recomp pipeline generates an auto-dispatch table (recomp_lookup) that
 * resolves most function addresses. recomp_lookup_manual() is called FIRST,
 * giving you a chance to override any function with a custom implementation.
 *
 * Common reasons to add manual overrides:
 *   - Trace a function to understand call flow (wrap the generated version)
 *   - Fix a function the lifter translated incorrectly
 *   - Stub out a function that crashes (return early, set eax to a safe value)
 *   - Redirect a function to a native implementation (e.g., skip CRT init)
 *   - Intercept D3D/audio calls for custom rendering or sound
 */

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>

/* ── ICALL trace ring buffer ───────────────────────────────── */

/*
 * These globals are written by the RECOMP_ICALL macro (defined in
 * recomp_types.h) every time an indirect call is dispatched. When a
 * crash occurs, the VEH handler or recomp_icall_fail_log() can dump
 * the last 16 call targets to help you trace what happened.
 *
 * The runtime owns them: xbox_kernel defines all three in
 * src/kernel/xbox_memory_layout.c, and recomp_types.h declares them extern.
 * Declare, do not define -- a definition here as well is a duplicate symbol,
 * and a project copied from this template failed to link on all three:
 *
 *   xbox_memory_layout.obj : error LNK2005: g_icall_count already defined
 *                            in recomp_manual.obj
 */
extern volatile uint32_t g_icall_trace[16];
extern volatile uint32_t g_icall_trace_idx;
extern volatile uint64_t g_icall_count;

typedef void (*recomp_func_t)(void);

/* ── Register state (defined in xbox_memory_layout.c) ──────── */

#include "gen/recomp_types.h"   /* thread-local register model (replaces a plain extern) */
__declspec(dllimport) unsigned long __stdcall GetCurrentThreadId(void);
extern ptrdiff_t g_xbox_mem_offset;


/* ── Manual function overrides ─────────────────────────────── */

/*
 * Return a function pointer to override the given Xbox VA, or NULL
 * to fall through to the auto-generated dispatch table.
 *
 * This is called on every indirect call (RECOMP_ICALL) and every
 * direct call through the dispatch table, so keep it fast. A chain
 * of if-statements on uint32_t compiles to a simple comparison
 * sequence; for large override tables, consider a sorted array
 * with binary search.
 *
 * Examples of common override patterns:
 *
 *   // Trace wrapper: log entry/exit around the generated function
 *   extern void sub_00012345(void);
 *   static void traced_sub_00012345(void) {
 *       fprintf(stderr, "[TRACE] sub_00012345 entered, eax=0x%08X\n", g_eax);
 *       sub_00012345();
 *       fprintf(stderr, "[TRACE] sub_00012345 returned, eax=0x%08X\n", g_eax);
 *   }
 *
 *   // Stub: skip a function entirely (return 0 in eax)
 *   static void stub_00067890(void) {
 *       g_eax = 0;
 *   }
 *
 *   // Fix: replace a broken lifted function with correct C
 *   static void fixed_sub_000ABCDE(void) {
 *       // Read arguments from stack/registers per calling convention
 *       uint32_t arg1 = g_ecx;
 *       uint32_t arg2 = MEM32(g_esp + 4);
 *       // ... correct implementation ...
 *       g_eax = result;
 *   }
 */
recomp_func_t recomp_lookup_manual(uint32_t xbox_va)
{
    extern void stg_begin_linear(void);
    extern void stg_proxy_seek(void);
    extern void stg_file_size(void);
    extern void stg_file_path(void);
    extern void stg_file_list(void);
    extern void stg_proxy_serialize(void);

    extern recomp_func_t stg_script_log_lookup(uint32_t va);
    recomp_func_t hook;

    if (xbox_va == 0x00017840u) return stg_begin_linear;   /* maps as ordinary packages */
    if (xbox_va == 0x00017A70u) return stg_file_size;      /* the files mods add */
    if (xbox_va == 0x00017B70u) return stg_file_path;
    if (xbox_va == 0x00017D30u) return stg_file_list;
    if (xbox_va == 0x00017670u) return stg_proxy_seek;
    if (xbox_va == 0x000176A0u) return stg_proxy_serialize;
    if ((hook = stg_script_log_lookup(xbox_va)) != 0) return hook;   /* STG_SCRIPT_LOG */
    return (recomp_func_t)0;
}

/* ── ICALL failure logging ─────────────────────────────────── */

/*
 * Called when RECOMP_ICALL cannot resolve a target address.
 * This usually means one of:
 *   - A vtable dispatch to an address not in the dispatch table
 *   - A function pointer loaded from uninitialized or corrupt memory
 *   - A kernel thunk address that the bridge doesn't handle
 *
 * During early bring-up you will see many of these. Most are harmless
 * (the ICALL macro pops the dummy return address and continues).
 * Focus on the ones that cause crashes or incorrect behavior.
 */
void recomp_icall_fail_log(uint32_t va)
{
    fprintf(stderr, "[ICALL] Failed to resolve VA 0x%08X (total calls: %llu)\n",
            va, (unsigned long long)g_icall_count);

    /* Dump last 16 call targets from the ring buffer */
    fprintf(stderr, "  Recent ICALL targets:\n");
    for (int i = 0; i < 16; i++) {
        int idx = (g_icall_trace_idx - 16 + i) & 15;
        if (g_icall_trace[idx])
            fprintf(stderr, "    [%2d] 0x%08X\n", i, g_icall_trace[idx]);
    }
    fflush(stderr);
}

/* An indirect call whose target is not code: a null or wild function pointer.
 *
 * Skipping these is right -- calling a data address is worse -- but skipping
 * them *silently* is not. They almost always arrive inside a loop, so the
 * symptom is a hang with no output rather than a diagnosable null vtable call.
 *
 * Rate-limited per address: a spin can produce millions of these, and the
 * useful information is which addresses occur, not how often.
 */
void recomp_icall_not_code_log(uint32_t va)
{
    enum { SLOTS = 16 };
    static uint32_t seen[SLOTS];
    static uint64_t hits[SLOTS];
    static int count;
    int i;

    for (i = 0; i < count; i++)
        if (seen[i] == va)
            break;
    if (i == count) {
        if (count == SLOTS)
            return;
        seen[count] = va;
        hits[count] = 0;
        count++;
    }
    hits[i]++;
    /* Report at 1, 10, 100, 1000 ... rather than once. A single line says a
     * wild pointer was skipped; the progression says it is being skipped in a
     * loop, which is the difference between a curiosity and the reason the
     * title is hung. */
    {
        uint64_t n = hits[i];
        while (n >= 10 && n % 10 == 0)
            n /= 10;
        if (n != 1)
            return;
    }
    fprintf(stderr, "[NULLCALL] ret=%08X arg0=%08X eax=%08X ecx=%08X edx=%08X esi=%08X edi=%08X ebx=%08X"
                    " esp=%08X\n", (unsigned)MEM32(g_esp), (unsigned)MEM32(g_esp+4), (unsigned)g_eax,
            (unsigned)g_ecx, (unsigned)g_edx, (unsigned)g_esi, (unsigned)g_edi, (unsigned)g_ebx, (unsigned)g_esp);
    { uint32_t o = g_esi - 16; int q; if (o < 0x08000000u) { fprintf(stderr, "[NULLOBJ] esi-16:");
      for (q = 0; q < 80; q++) fprintf(stderr, "%s%02X", (q%16==0)?"\n  ":" ", (unsigned)MEM8(o+q));
      fprintf(stderr, "\n"); } }
    fprintf(stderr, "[ICALL] target 0x%08X is not code -- skipped %llu time(s) "
                    "(null or wild function pointer, at call #%llu)\n",
            va, (unsigned long long)hits[i],
            (unsigned long long)g_icall_count);
    fflush(stderr);
}

/* ── Untranslated instructions ───────────────────────────────────────────
 *
 * The lifter emits RECOMP_UNIMPL(text, va) at every instruction it has no
 * translation for, in place of the bare comment it used to leave. The
 * instruction is still a no-op; this only stops the omission being silent.
 * RECOMP_UNIMPL_TRAP=1 aborts at the first hit, at the guest address of the
 * cause rather than wherever the damage surfaces. */
#include <stdlib.h>

int xbox_gdlock_insn(const char *text, uint32_t va);   /* gd1 */
void recomp_unimpl(const char *text, uint32_t va)
{
    extern int xbox_gdlock_insn(const char *text, uint32_t va);
    /* cli and sti around a few memory accesses: hold off ISRs and DPCs, as on
     * the console, instead of doing nothing (kernel_hal.c, gd1). */
    if (xbox_gdlock_insn(text, va))
        return;
    if (xbox_gdlock_insn(text, va)) return;   /* gd1: cli/sti */
    static int printed;
    const char *trap = getenv("RECOMP_UNIMPL_TRAP");
    int stop = trap && *trap && *trap != '0';

    if (printed < 50 || stop) {
        printed++;
        fprintf(stderr,
                "[UNIMPL] untranslated instruction REACHED: `%s` at 0x%08X"
                " (a no-op; set RECOMP_UNIMPL_TRAP=1 to stop here)\n",
                text, va);
        fflush(stderr);
    }
    if (stop) abort();
}

/* ── Swords to a Gunfight 2 overrides ────────────────────────────────────────────────────────────────── */

#include <windows.h>

int xbox_Ac97CompleteReset(void);   /* xboxrecomp kernel */

/* Every round of a spin-wait loop (lift.sh --spin-wait). [ack1] bring-up
 * probe: D3D's interrupt DPC (sub_0038CFA0) writes PCRTC_INTR_0 = 1 and
 * waits for PMC_INTR_0 bit 24 to drop, and once froze the title screen
 * there with the dispatch lock held. Logs what the registers say while it
 * waits. */
void xbox_Nv2aAckKick(void);       /* xboxrecomp kernel: clears PFB 0x100410 bit 16 */
uint32_t xbox_Nv2aPbLag(void);     /* ring bytes the walk is behind PUT */
int xbox_IrqlAtDispatch(void);      /* an ISR, a DPC, or raised */

static void stg_spin_wait_hook(uint32_t va)
{
    static __declspec(thread) uint64_t n;
    static __declspec(thread) uint32_t last_va;

    /* D3D's write-back flush (sub_00386FA0) sets PFB 0x100410 bit 16 and
     * waits for the GPU to clear it -- on the console a cache flush, over at
     * once. The runtime's ack thread clears it between commands, so the title
     * waited for whatever segment the walk was drawing: half the main
     * thread's time, 20-35 fps in a match. Nothing here caches GPU writes;
     * answer it now. RECOMP_FLUSH_WAIT=1 keeps the old wait. */
    if (va == 0x00386FCAu) {
        /* ...but not while the walk is far behind: D3D queues pushbuffer
         * patches that a GPU interrupt's DPC applies (sub_003863F0), and a
         * title let run that far ahead overwrote them before the walk got
         * there (the DPC crashed on a wild copy list, 2 runs in 3). The wait
         * held it back; now it holds back only past RECOMP_FLUSH_LAG bytes
         * of the ring (0 = the old wait every time). The title runs 128-512 KB
         * ahead most of the time; the ring is 1 MB. */
        static long limit = -1;
        if (limit < 0) {
            const char *e = getenv("RECOMP_FLUSH_LAG");
            limit = e ? strtol(e, NULL, 0) : 0x40000;   /* 1 MB crashed; 512 KB lost the walk once in ~16 runs */
            fprintf(stderr, "[flush] answered at once while the walk is within %ld bytes\n", limit);
        }
        static int hist_on = -1;
        if (hist_on < 0) hist_on = getenv("RECOMP_FLUSH_HIST") != NULL;
        if (hist_on) {  /* how far ahead the title runs */
            static unsigned hist[24], total;
            uint32_t lag = xbox_Nv2aPbLag();
            int b = 0;
            while (b < 23 && (1u << (b + 1)) <= lag) b++;
            hist[lag ? b : 0]++;
            if (++total % 4000 == 0) {
                fprintf(stderr, "[flush] lag at %u flushes:", total);
                for (b = 8; b < 24; b++) if (hist[b]) fprintf(stderr, " %uK:%u", (1u << b) >> 10, hist[b]);
                fprintf(stderr, " (<256: %u)\n", hist[0] + hist[1] + hist[2] + hist[3] + hist[4] + hist[5] + hist[6] + hist[7]);
            }
        }
        /* Never in interrupt context: D3D's callback DPC (sub_0038D600)
         * flushes too, on the timer thread that delivers the walk's
         * software methods. Held there, it waited on a walk that was waiting
         * on it: a match froze (2026-12-15). And never for long. */
        {
            static __declspec(thread) DWORD held_since, last_round;
            static __declspec(thread) int holding;
            DWORD now = GetTickCount();
            if (!holding || now - last_round > 20) {   /* a new flush */
                holding = 1;
                held_since = now;
            }
            last_round = now;
            if (limit > 0 && (xbox_Nv2aPbLag() <= (uint32_t)limit || xbox_IrqlAtDispatch()
                              || now - held_since > 100)) {
                if (hist_on) {  /* time held per second, and how many holds */
                    static LARGE_INTEGER f, t0, held_qpc;
                    static unsigned holds, quick;
                    LARGE_INTEGER c;
                    QueryPerformanceCounter(&c);
                    if (!f.QuadPart) { QueryPerformanceFrequency(&f); t0 = c; }
                    if (now - held_since >= 1) holds++; else quick++;
                    held_qpc.QuadPart += (LONGLONG)(now - held_since) * f.QuadPart / 1000;
                    if (c.QuadPart - t0.QuadPart > f.QuadPart * 5) {
                        fprintf(stderr, "[flush] last 5 s: %u flushes held >= 1 ms, %u answered at once; held %.0f ms in all\n",
                                holds, quick, (double)held_qpc.QuadPart * 1000.0 / (double)f.QuadPart);
                        holds = quick = 0; held_qpc.QuadPart = 0; t0 = c;
                    }
                }
                holding = 0;
                xbox_Nv2aAckKick();
                return;
            }
        }
    }

    if (va != last_va) {
        last_va = va;
        n = 0;
    }
    n++;

    /* DirectSound's AC97 channel reset (sub_002FFA6A) writes RR (bit 1) to a
     * channel's control byte, reads it back once into cl and loops on cl
     * without reading again: on the console the controller has finished
     * the reset by the time of that read. The runtime clears RR from a write
     * trap that opens the page for one instruction, and a write from this
     * thread that lands while another thread (DirectSound's DPC writes the
     * same page) has it open is cleared only afterwards -- after the read. So
     * each round reads the register again, as the loop would on hardware if
     * it ever had to. The first trigger pull of a match hung here most times
     * (2026-10-28), and a menu sound now and then.
     *
     * A write that lands while the other thread has the page open is not
     * trapped at all, and RR then stays set in the register too: about one
     * match in four froze mid-game that way. The controller always finishes
     * a reset, so finish it here. */
    if (va == 0x002FFAA2u && g_eax < 0x80u) {
        if ((MEM8(0xFEC0010Bu + g_eax) & 2u) && n > 1 && xbox_Ac97CompleteReset())
            fprintf(stderr, "[ac97] finished a missed channel reset (channel %02X, round %llu)\n",
                    g_eax, (unsigned long long)n);
        SET_LO8(g_ecx, MEM8(0xFEC0010Bu + g_eax) & 2u);
        return;
    }
    if (n != 1000 && n != 100000 && n % 10000000 != 0)
        return;
    if (va == 0x0038D026u) {
        fprintf(stderr, "[ack1] D3D DPC ack wait round %llu tid %lu: PMC_INTR_0 %08X"
                        " PMC_INTR_EN_0 %08X PCRTC_INTR_0 %08X PCRTC_INTR_EN_0 %08X"
                        " PGRAPH_INTR %08X\n",
                (unsigned long long)n, GetCurrentThreadId(),
                MEM32(0xFD000100u), MEM32(0xFD000140u), MEM32(0xFD600100u),
                MEM32(0xFD600140u), MEM32(0xFD400100u));
    } else {
        /* [spin] the match-start stall: D3D's fence loop (0x386C68) and
         * latch wait (0x386AE0), DirectSound's AC97 reset (0x2FFAA2). */
        uint32_t dev = MEM32(0x00393888u);
        uint32_t fptr = dev ? MEM32(dev + 0x30) : 0;
        fprintf(stderr, "[spin] %08X round %llu tid %lu: eax %08X ecx %08X edx %08X"
                        " esi %08X edi %08X | D3D fence counter %08X word %08X"
                        " latch %08X | AC97 control byte %02X\n",
                va, (unsigned long long)n, GetCurrentThreadId(), g_eax, g_ecx,
                g_edx, g_esi, g_edi, dev ? MEM32(dev + 0x2C) : 0,
                fptr ? MEM32(fptr) : 0, MEM32(0xFD400B10u),
                va == 0x002FFAA2u && g_eax < 0x80u ? MEM8(0xFEC0010Bu + g_eax) : 0);
    }
    fflush(stderr);
}

/* ── Streamed sounds and movies ──────────────────────────────────────────
 *
 * The next two are from ClydeyEXE's port of the same disc
 * (https://github.com/ClydeyEXE), under the MIT License, Copyright (c) 2026
 * ClydeyEXE (see NOTICE). The switches are ours. */

#include <intrin.h>

/* 1 when the variable is set to 0. */
static int stg_off(int *cache, const char *name)
{
    if (*cache < 0) {
        const char *e = getenv(name);
        *cache = e && e[0] == '0';
    }
    return *cache;
}

/*
 * XACT's "is any packet of this voice still in flight", wrapping the generated
 * body. A voice playing from a streaming wave bank (A_Weapon.xwb) has two packet
 * slots, each filled by an overlapped disc read: state 0xAAAA while it is read
 * or waits to go to DirectSound, read status 0x103 while the read runs. When a
 * voice runs out of data (sub_003698E6, the call returning to 0x00369C08) XACT
 * asks this, and if nothing is in flight it ends the stream without handing it
 * the slots it has.
 *
 * A slot whose read has finished but which has not been handed over counts as
 * done here. On the Xbox that cannot happen at this call: a sound short enough
 * to fit one packet reaches it just after issuing its only read, which is still
 * running. The runtime completes reads before they return, so the read was
 * already done, the packet was dropped and nothing played: the countdown tick
 * before a match (A_Gameplay.Countdown) and short weapon sounds such as
 * A_Weapon.SN_Raise. At this call such a slot now counts as in flight, and is
 * handed over as soon as XACT next services the voice, as on the Xbox. The
 * other callers, which free a voice's buffers once nothing is in flight, keep
 * the original answer.
 */
#define XACT_EOS_RET         0x00369C08u  /* after the call in sub_003698E6 */
#define XACT_PKT_PENDING     0x8000000Au  /* slot status: not yet played */
#define XACT_PKT_READING     0x0000AAAAu  /* slot state: read issued */
#define XACT_PKT_END         0x0000DEADu  /* slot state: past the end of the data */
#define XACT_READ_PENDING    0x00000103u  /* STATUS_PENDING */

extern void sub_00362D65_gen(void);

void sub_00362D65(void)
{
    static int off = -1, logged = -1;             /* STG_XACT_LOG=1: log them */
    char *mem = (char *)g_xbox_mem_offset;
    uint32_t *slot = (uint32_t *)(mem + g_ecx + 0x10);
    int i;

    if (logged < 0)
        logged = getenv("STG_XACT_LOG") != NULL;
    if (logged && *(const uint32_t *)(mem + g_esp) == XACT_EOS_RET)
        for (i = 0; i < 2; i++) {                 /* the packets this is about */
            const uint32_t *s = slot + i * 8;
            if (s[2] == XACT_PKT_READING && s[3] != XACT_READ_PENDING && s[0] == XACT_PKT_PENDING)
                fprintf(stderr, "[xact] read packet not yet handed over at the end of the stream (%s)\n",
                        stg_off(&off, "STG_XACT_EOS") ? "dropped" : "kept");
        }
    if (*(const uint32_t *)(mem + g_esp) != XACT_EOS_RET || stg_off(&off, "STG_XACT_EOS")) {
        sub_00362D65_gen();
        return;
    }
    g_eax = 0;
    for (i = 0; i < 2; i++, slot += 8) {          /* 0x20-byte slots */
        if (slot[2] == XACT_PKT_END)
            continue;
        if (slot[2] == XACT_PKT_READING && slot[3] == XACT_READ_PENDING)
            slot[0] = XACT_PKT_PENDING;
        if (slot[0] == XACT_PKT_PENDING) {
            g_eax = 1;
            break;
        }
    }
    g_esp += 4; /* ret */
}

/* ── XMV colour conversion ────────────────────────────────── */

/*
 * The movie player's YUV 4:2:0 to 32-bit BGRA converter for one 16x16
 * macroblock, written in MMX and SSE. Lifted, it took half the guest core
 * during Story Mode cutscenes: every MMX and XMM register is a thread-local
 * global, every op goes lane by lane through memory, and frames that decoded
 * overran 33 ms. This is the same instruction sequence in SSE2 intrinsics on
 * locals, so it gives the same bits: the MMX registers live in the low halves
 * of __m128i, and the packs pair their operands first because the 128-bit
 * forms put the second operand's lanes in the upper half.
 *
 * The caller loads the constants into mm4-mm7 and xmm4-xmm7 once, so they are
 * read from the guest registers here, and mm0-mm3 and xmm0-xmm3 are written
 * back with what the original leaves in them.
 *
 * stdcall(y, u, v, y_stride, uv_stride, dst, dst_stride), ret 28.
 */
#include <emmintrin.h>

extern void sub_002C6B80_gen(void);   /* the lifted body, kept to compare */
#ifndef RECOMP_MMX_DEFINED         /* recomp_types.h shows it to lifted code only */
#define RECOMP_MMX_DEFINED
typedef union RecompMmx {
    int8_t   b[8];
    uint8_t  ub[8];
    int16_t  w[4];
    uint16_t uw[4];
    int32_t  d[2];
    uint32_t ud[2];
    uint64_t q;
} RecompMmx;
#endif
extern RECOMP_TLS RecompMmx g_mm0, g_mm1, g_mm2, g_mm3, g_mm4, g_mm5, g_mm6, g_mm7;

#define MMX_LOAD(r)     _mm_loadl_epi64((const __m128i *)&(r))
#define MMX_SAVE(r, v)  _mm_storel_epi64((__m128i *)&(r), (v))

/* punpckhwd on 64-bit registers: words 2 and 3 of each, interleaved. */
static __forceinline __m128i mmx_punpckhwd(__m128i a, __m128i b)
{
    return _mm_srli_si128(_mm_unpacklo_epi16(a, b), 8);
}

/* cvtpi2ps: two dwords into lanes 0 and 1, lanes 2 and 3 kept. */
static __forceinline __m128 sse_cvtpi2ps(__m128 dst, __m128i src)
{
    return _mm_shuffle_ps(_mm_cvtepi32_ps(src), dst, _MM_SHUFFLE(3, 2, 1, 0));
}

/* cvtps2pi, psrad 15, packssdw zero, packuswb zero, punpcklbw zero,
 * punpcklwd zero: two channel values as the low bytes of two dwords. */
static __forceinline __m128i xmv_channel(__m128 v, __m128i z)
{
    __m128i r = _mm_srai_epi32(_mm_cvtps_epi32(v), 15);
    r = _mm_packs_epi32(_mm_unpacklo_epi64(r, z), z);
    r = _mm_packus_epi16(_mm_unpacklo_epi64(r, z), z);
    r = _mm_unpacklo_epi8(r, z);
    return _mm_unpacklo_epi16(r, z);
}

typedef struct XmvRegs {
    __m128i mm0, mm1, mm2, mm4, mm5, mm7;
    __m128 xmm0, xmm1, xmm2, xmm3, xmm4, xmm5, xmm6, xmm7;
} XmvRegs;

/* The routine at 0x002C6C86: four luma bytes in mm0 to four pixels in mm0:mm1. */
static __forceinline void xmv_four_pixels(XmvRegs *r)
{
    __m128i m0, m1;

    m0 = _mm_add_epi16(_mm_unpacklo_epi8(r->mm0, r->mm4), r->mm7);
    m1 = _mm_shufflelo_epi16(m0, 250);
    m0 = _mm_shufflelo_epi16(m0, 80);
    m0 = _mm_madd_epi16(m0, r->mm5);
    m1 = _mm_madd_epi16(m1, r->mm5);
    r->xmm0 = sse_cvtpi2ps(r->xmm0, m0);
    r->xmm3 = sse_cvtpi2ps(r->xmm3, m1);
    r->xmm0 = _mm_shuffle_ps(r->xmm0, r->xmm3, 0x44);

    r->xmm3 = _mm_add_ps(_mm_mul_ps(r->xmm1, r->xmm4), r->xmm0);
    m0 = _mm_slli_epi32(r->mm7, 20);
    r->mm2 = xmv_channel(r->xmm3, r->mm4);
    m0 = _mm_or_si128(m0, r->mm2);
    m1 = _mm_slli_epi32(r->mm7, 20);
    r->xmm3 = _mm_shuffle_ps(r->xmm3, r->xmm3, 0x2E);
    r->mm2 = xmv_channel(r->xmm3, r->mm4);
    m1 = _mm_or_si128(m1, r->mm2);

    r->xmm3 = _mm_add_ps(_mm_mul_ps(r->xmm2, r->xmm7), r->xmm0);
    r->mm2 = _mm_slli_epi64(xmv_channel(r->xmm3, r->mm4), 16);
    m0 = _mm_or_si128(m0, r->mm2);
    r->xmm3 = _mm_shuffle_ps(r->xmm3, r->xmm3, 0x2E);
    r->mm2 = _mm_slli_epi64(xmv_channel(r->xmm3, r->mm4), 16);
    m1 = _mm_or_si128(m1, r->mm2);

    r->xmm3 = _mm_mul_ps(r->xmm2, r->xmm5);
    r->xmm0 = _mm_add_ps(r->xmm0, r->xmm3);
    r->xmm3 = _mm_mul_ps(r->xmm1, r->xmm6);
    r->xmm0 = _mm_add_ps(r->xmm0, r->xmm3);
    r->mm2 = _mm_slli_epi64(xmv_channel(r->xmm0, r->mm4), 8);
    m0 = _mm_or_si128(m0, r->mm2);
    r->xmm0 = _mm_shuffle_ps(r->xmm0, r->xmm0, 0x2E);
    r->mm2 = _mm_slli_epi64(xmv_channel(r->xmm0, r->mm4), 8);
    m1 = _mm_or_si128(m1, r->mm2);

    r->mm0 = m0;
    r->mm1 = m1;
}

/* Two pixel rows from the four luma bytes at y and y + y_stride. */
static __forceinline void xmv_two_rows(XmvRegs *r, char *mem, uint32_t y, uint32_t y_stride,
                                       uint32_t dst, uint32_t dst_stride)
{
    r->mm0 = _mm_cvtsi32_si128(*(const int *)(mem + y));
    xmv_four_pixels(r);
    _mm_storel_epi64((__m128i *)(mem + dst), r->mm0);
    _mm_storel_epi64((__m128i *)(mem + dst + 8), r->mm1);
    r->mm0 = _mm_cvtsi32_si128(*(const int *)(mem + y + y_stride));
    xmv_four_pixels(r);
    _mm_storel_epi64((__m128i *)(mem + dst + dst_stride), r->mm0);
    _mm_storel_epi64((__m128i *)(mem + dst + dst_stride + 8), r->mm1);
}

static void xmv_macroblock(void)
{
    char *mem = (char *)g_xbox_mem_offset;
    uint32_t sp = g_esp;
    const uint32_t *arg = (const uint32_t *)(mem + sp + 4);
    uint32_t y = arg[0], u = arg[1], v = arg[2], y_stride = arg[3], uv_stride = arg[4];
    uint32_t dst = arg[5], dst_stride = arg[6];
    __m128i mm3, mm6 = MMX_LOAD(g_mm6);
    XmvRegs r;
    uint32_t n;

    r.mm4 = MMX_LOAD(g_mm4);
    r.mm5 = MMX_LOAD(g_mm5);
    r.mm7 = MMX_LOAD(g_mm7);
    r.mm1 = MMX_LOAD(g_mm1);
    r.mm2 = MMX_LOAD(g_mm2);
    mm3 = MMX_LOAD(g_mm3);
    r.xmm0 = _mm_loadu_ps(g_xmm0.f);
    r.xmm1 = _mm_loadu_ps(g_xmm1.f);
    r.xmm2 = _mm_loadu_ps(g_xmm2.f);
    r.xmm3 = _mm_loadu_ps(g_xmm3.f);
    r.xmm4 = _mm_loadu_ps(g_xmm4.f);
    r.xmm5 = _mm_loadu_ps(g_xmm5.f);
    r.xmm6 = _mm_loadu_ps(g_xmm6.f);
    r.xmm7 = _mm_loadu_ps(g_xmm7.f);

    for (n = 16; ; ) {
        __m128i m0;

        m0 = _mm_unpacklo_epi8(_mm_cvtsi32_si128(*(const int *)(mem + u)), r.mm4);
        mm3 = m0;
        m0 = _mm_add_epi32(_mm_unpacklo_epi16(m0, r.mm4), mm6);
        r.xmm1 = sse_cvtpi2ps(r.xmm1, m0);
        r.xmm1 = _mm_shuffle_ps(r.xmm1, r.xmm1, 0x50);
        m0 = _mm_unpacklo_epi8(_mm_cvtsi32_si128(*(const int *)(mem + v)), r.mm4);
        r.mm1 = m0;
        m0 = _mm_add_epi32(_mm_unpacklo_epi16(m0, r.mm4), mm6);
        r.xmm2 = sse_cvtpi2ps(r.xmm2, m0);
        r.xmm2 = _mm_shuffle_ps(r.xmm2, r.xmm2, 0x50);
        mm3 = mmx_punpckhwd(mm3, r.mm1);
        xmv_two_rows(&r, mem, y, y_stride, dst, dst_stride);

        m0 = _mm_add_epi32(_mm_srli_epi32(_mm_slli_epi32(mm3, 16), 16), mm6);
        r.xmm1 = sse_cvtpi2ps(r.xmm1, m0);
        r.xmm1 = _mm_shuffle_ps(r.xmm1, r.xmm1, 0x50);
        mm3 = _mm_add_epi32(_mm_srli_epi32(mm3, 16), mm6);
        r.xmm2 = sse_cvtpi2ps(r.xmm2, mm3);
        r.xmm2 = _mm_shuffle_ps(r.xmm2, r.xmm2, 0x50);
        xmv_two_rows(&r, mem, y + 4, y_stride, dst + 0x10, dst_stride);

        if (--n == 0)
            break;
        if (n & 1) {
            dst += 0x20;
            y += 8;
            u += 4;
            v += 4;
        } else {
            dst += dst_stride * 2 - 32;
            y += y_stride * 2 - 8;
            u += uv_stride - 4;
            v += uv_stride - 4;
        }
    }

    MMX_SAVE(g_mm0, r.mm0);
    MMX_SAVE(g_mm1, r.mm1);
    MMX_SAVE(g_mm2, r.mm2);
    MMX_SAVE(g_mm3, mm3);
    _mm_storeu_ps(g_xmm0.f, r.xmm0);
    _mm_storeu_ps(g_xmm1.f, r.xmm1);
    _mm_storeu_ps(g_xmm2.f, r.xmm2);
    _mm_storeu_ps(g_xmm3.f, r.xmm3);
    g_eax = 0;
    g_ecx = u;
    g_edx = v;
    g_ebp = sp - 4;           /* the original publishes its frame and leaves it */
    g_seh_ebp = sp - 4;
    g_esp = sp + 32;          /* ret 28 */
}

/* STG_XMV_CHECK=1: run both bodies on every macroblock and compare the 1 KB
 * written and the registers left. */
typedef struct { RecompMmx mm[8]; RecompXmm xmm[8]; uint32_t r[7]; } XmvState;

static void xmv_state(XmvState *s, int put)
{
    RecompMmx *mm[8] = { &g_mm0, &g_mm1, &g_mm2, &g_mm3, &g_mm4, &g_mm5, &g_mm6, &g_mm7 };
    RecompXmm *xm[8] = { &g_xmm0, &g_xmm1, &g_xmm2, &g_xmm3, &g_xmm4, &g_xmm5, &g_xmm6, &g_xmm7 };
    uint32_t *r[7] = { &g_eax, &g_ecx, &g_edx, &g_ebx, &g_esi, &g_edi, &g_esp };
    int i;

    for (i = 0; i < 8; i++)
        if (put) { *mm[i] = s->mm[i]; *xm[i] = s->xmm[i]; }
        else     { s->mm[i] = *mm[i]; s->xmm[i] = *xm[i]; }
    for (i = 0; i < 7; i++)
        if (put) *r[i] = s->r[i]; else s->r[i] = *r[i];
}

static void xmv_check(void)
{
    static uint64_t n, bad_px, bad_reg;
    char *mem = (char *)g_xbox_mem_offset;
    const uint32_t *arg = (const uint32_t *)(mem + g_esp + 4);
    uint32_t dst = arg[5], stride = arg[6], row, differs = 0;
    uint32_t ebp = g_ebp, seh = g_seh_ebp;
    XmvState in, a, b;
    uint8_t px[16][64];

    memset(&in, 0, sizeof in); memset(&a, 0, sizeof a); memset(&b, 0, sizeof b);
    xmv_state(&in, 0);
    xmv_macroblock();
    xmv_state(&a, 0);
    for (row = 0; row < 16; row++)
        memcpy(px[row], mem + dst + row * stride, 64);
    xmv_state(&in, 1);
    g_ebp = ebp; g_seh_ebp = seh;
    sub_002C6B80_gen();
    xmv_state(&b, 0);
    for (row = 0; row < 16; row++)
        differs |= memcmp(px[row], mem + dst + row * stride, 64) != 0;
    bad_px += differs;
    bad_reg += memcmp(&a, &b, sizeof a) != 0;
    if (++n % 100000 == 0)
        fprintf(stderr, "[xmv] checked %llu macroblocks: %llu with other pixels, %llu with other registers\n",
                (unsigned long long)n, (unsigned long long)bad_px, (unsigned long long)bad_reg);
}

/* STG_XMV_SSE=0 runs the lifted body instead. STG_XMV_TIME=1 logs the mean
 * cost of a macroblock. */
void sub_002C6B80(void)
{
    static int off = -1, timed = -1, check = -1;
    static uint64_t cycles, calls;
    uint64_t t0;

    if (timed < 0) {
        check = getenv("STG_XMV_CHECK") != NULL;
        timed = getenv("STG_XMV_TIME") != NULL;
    }
    if (check) {
        xmv_check();
        return;
    }
    t0 = timed ? __rdtsc() : 0;
    if (stg_off(&off, "STG_XMV_SSE"))
        sub_002C6B80_gen();
    else
        xmv_macroblock();
    if (timed) {
        cycles += __rdtsc() - t0;
        if (++calls % 100000 == 0)
            fprintf(stderr, "[xmv] %llu macroblocks, %llu host cycles each (%s)\n",
                    (unsigned long long)calls, (unsigned long long)(cycles / calls),
                    off ? "lifted" : "SSE2");
    }
}

/* ── D3D's fence wait ────────────────────────────────────────────────────
 *
 * BlockOnTime(fence, flags). When the GPU is far behind, the original writes a
 * software method ahead of it in the ring and sleeps on an event (device
 * +0x1DCC) that the GPU's interrupt sets when it gets there. Here the walk
 * could already have read that slot, or the part of it that was patched: then
 * nothing ever set the event and the match froze, two in four on 2026-12-20
 * ("[KEVT] title event 003931AC still unsignalled", returning to 0x00386C8B).
 *
 * This keeps what the wait means: kick the fence if it is the newest one, then
 * wait for the GPU's own fence word to reach it. It gives up only when the
 * walk has been still for a while, since a lost release must not freeze the
 * title. The title's callback at device+0x19FC is not called.
 *
 * After ClydeyEXE's port (MIT, (c) 2026 ClydeyEXE, as above).
 * STG_FENCE_WAIT=0 runs the original. */
#define D3D_DEVICE_PTR_VA     0x00393888u
#define D3D_DEV_WRITE_SEQ     0x2Cu        /* next fence to issue */
#define D3D_DEV_SEMAPHORE_PTR 0x30u        /* address of the fence word */
#define D3D_DEV_FLAGS         0x08u
#define D3D_DEV_REGISTERS     0x1C20u      /* USER register block */
#define D3D_DEV_ALT_PUT       0x00000004u  /* flag: the put slot is at +0x770 */
#define D3D_DEV_SUSPENDED     0x00002000u  /* flag: kicks do nothing */
#define D3D_FENCE_WAIT_MS     1000u

extern void sub_00386B30_gen(void);
extern void sub_00386840(void);            /* pushes a fence */

void sub_00386B30(void)
{
    extern volatile uint32_t g_pb_walk_pos;
    static int off = -1;
    uint32_t dev = MEM32(D3D_DEVICE_PTR_VA), fence = MEM32(g_esp + 4), word, pos, seen;
    ULONGLONG still;
    int kicked = 0;

    if (stg_off(&off, "STG_FENCE_WAIT")) {
        sub_00386B30_gen();
        return;
    }
    word = MEM32(dev + D3D_DEV_SEMAPHORE_PTR);
    /* Already reached: nothing to wait for, as in the original. With [display]
     * widescreen=1 the title makes a draw call before it has a device: every
     * field reads 0, and pushing a fence then wants room in a buffer that is
     * not there, which waits here again until the stack is gone. */
    if (MEM32(dev + D3D_DEV_WRITE_SEQ) - fence >= MEM32(dev + D3D_DEV_WRITE_SEQ) - MEM32(word)) {
        g_esp += 12;                       /* ret 8 */
        return;
    }
    if (fence == MEM32(dev + D3D_DEV_WRITE_SEQ)) {
        PUSH32(g_esp, 0);
        PUSH32(g_esp, 0x00386B5Fu);
        sub_00386840();
    }
    pos = g_pb_walk_pos;
    seen = MEM32(word);
    still = GetTickCount64();
    while (MEM32(dev + D3D_DEV_WRITE_SEQ) - fence < MEM32(dev + D3D_DEV_WRITE_SEQ) - MEM32(word)) {
        ULONGLONG now = GetTickCount64();

        if (g_pb_walk_pos != pos || MEM32(word) != seen) {
            pos = g_pb_walk_pos;
            seen = MEM32(word);
            still = now;
        }
        if (!kicked && now - still >= 2) {
            /* The release may be in the part D3D has not kicked: its own
             * KickOff (sub_00386EA0), less the wait for an idle GPU. */
            uint32_t flags = MEM32(dev + D3D_DEV_FLAGS);
            kicked = 1;
            if (!(flags & D3D_DEV_SUSPENDED))
                MEM32(MEM32(dev + D3D_DEV_REGISTERS) + 0x40) =
                    MEM32(dev + ((flags & D3D_DEV_ALT_PUT) ? 0x770u : 0u)) & 0x0FFFFFFFu;
        } else if (now - still >= D3D_FENCE_WAIT_MS) {
            static unsigned told;
            if (told++ < 8)
                fprintf(stderr, "[fence] %08X given up: word %08X, walk still at %08X for %u ms\n",
                        fence, MEM32(word), pos, D3D_FENCE_WAIT_MS);
            break;
        }
        RECOMP_SPIN_WAIT(0x00386C68u);
    }
    g_esp += 12;                           /* ret 8 */
}


/* DirectSound's voice service: the checked walk in dsound_guard.c, or the
 * generated body with STG_DSOUND_GUARD=0. */
extern void sub_002F9374_gen(void);
extern void stg_dsound_service(void);

void sub_002F9374(void)
{
    static int off = -1;
    if (stg_off(&off, "STG_DSOUND_GUARD"))
        sub_002F9374_gen();
    else
        stg_dsound_service();
}

/* Called from main.c just before the lifted entry point. */
void stg_manual_init(void)
{
    extern void (*g_xbox_spin_wait_hook)(uint32_t va);
    g_xbox_spin_wait_hook = stg_spin_wait_hook;
}


/* ── Maps as ordinary packages (UC1 map import) ─────────────────────────
 *
 * UGameEngine::LoadMap (sub_000C52E0) appends ".LIN" to the map's name and
 * starts linear loading (vtable 0x003C3DD8 slot 0, sub_00017840): one reader
 * (global 0x0042F5CC) streams the .LIN, which is a recording of every read
 * the loader made, and each linker's file object (a proxy: Tell sub_00017640,
 * Seek sub_00017670, Serialize sub_000176A0) reads that stream and ignores
 * Seeks. With no linear reader the same proxy opens the package by name and
 * seeks like any file. So a map that has an ordinary package beside it --
 * XboxMaps\<map>.unr, from a mods folder -- loads without linear loading.
 * STG_MAP_UNR=0 turns this off.
 *
 * STG_LIN_TRACE=<file> writes each proxy Seek's target and how far into the
 * recording the reader was (global 0x0042F5B8, reset by sub_00017840), which
 * places every object of a stock map's package in its .LIN
 * (tools/uc1import/uc2unlin.py). */
extern void sub_00017840(void);
extern void sub_00017670(void);
BOOL xbox_translate_path(const char *xbox_path, WCHAR *host_path_buf, DWORD buf_size);

static FILE *s_lin_trace;

/* The file manager takes file sizes from a table in the XBE (0x00407460,
 * 0x65F entries of dir, name, size; it lists the maps' original .unr sizes
 * too) and reads stop at that size. Give <map>.unr the real file's size. */
#define FILE_TABLE_VA    0x00407460u
#define FILE_TABLE_COUNT 0x65Fu
static uint32_t s_table = FILE_TABLE_VA, s_table_count = FILE_TABLE_COUNT;

/* Files a mod adds or replaces. The game knows no file outside that table:
 * its file manager (vtable 0x003C4048; table and count at +0x110 and +0x114,
 * set in sub_0001A4xx) looks sizes, paths and wildcards up there. So the
 * first of those three calls swaps in a longer copy: every file in the mod
 * folders with its real size, new ones after the game's (the table ends with
 * an empty entry). Sounds and movies are listed with no folder, as the
 * game's are. */
extern void sub_00017A70(void);     /* a file's size */
extern void sub_00017B70(void);     /* a file's full path */
extern void sub_00017D30(void);     /* list files */
uint32_t xbox_HeapAlloc(uint32_t size, uint32_t alignment);

typedef struct { char dir[120], name[100]; uint32_t size; } stg_file_t;
static stg_file_t *s_files;
static uint32_t s_nfiles, s_files_cap;

static void stg_scan_mod(const char *root, const char *rel, int depth)
{
    char p[MAX_PATH], sub[MAX_PATH];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    snprintf(p, sizeof p, "%s\\%s*", root, rel);
    if (depth > 6 || (h = FindFirstFileA(p, &fd)) == INVALID_HANDLE_VALUE)
        return;
    do {
        uint32_t i;
        stg_file_t f;
        if (fd.cFileName[0] == '.')
            continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            snprintf(sub, sizeof sub, "%s%s\\", rel, fd.cFileName);
            stg_scan_mod(root, sub, depth + 1);
            continue;
        }
        if (!rel[0] || strlen(rel) > 110 || strlen(fd.cFileName) > 99)
            continue;                       /* a readme beside the folders */
        f.dir[0] = 0;
        if (_strnicmp(rel, "Sounds\\", 7) && _strnicmp(rel, "Textures\\Movies\\", 16))
            snprintf(f.dir, sizeof f.dir, "D:\\%s", rel);
        snprintf(f.name, sizeof f.name, "%s", fd.cFileName);
        f.size = fd.nFileSizeLow;
        for (i = 0; i < s_nfiles; i++)      /* the first mod that has a file wins */
            if (!_stricmp(s_files[i].name, f.name) && !_stricmp(s_files[i].dir, f.dir))
                break;
        if (i < s_nfiles)
            continue;
        if (s_nfiles == s_files_cap) {
            uint32_t cap = s_files_cap ? 2 * s_files_cap : 128;
            stg_file_t *n = (stg_file_t *)realloc(s_files, cap * sizeof *n);
            if (!n) break;
            s_files = n;
            s_files_cap = cap;
        }
        s_files[s_nfiles++] = f;
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void guest_str(uint32_t va, char *out, size_t n)
{
    size_t k = 0;
    for (; va && k + 1 < n && MEM8(va + k); k++) out[k] = (char)MEM8(va + k);
    out[k] = 0;
}

static uint32_t guest_put(uint32_t *at, const char *s)
{
    uint32_t va = *at;
    do MEM8((*at)++) = (uint8_t)*s; while (*s++);
    return va;
}

static void stg_extend_table(uint32_t manager)
{
    const char *m = getenv("RECOMP_MODS");
    uint32_t i, k, added = 0, bytes = 0, table, at, end;
    char dir[160], name[160];
    uint8_t *known;

    if (MEM32(manager + 0x110) != FILE_TABLE_VA || MEM32(manager + 0x114) != FILE_TABLE_COUNT)
        return;
    while (m && *m) {
        const char *e = strchr(m, ';');
        char root[MAX_PATH];
        snprintf(root, sizeof root, "%.*s", e ? (int)(e - m) : (int)strlen(m), m);
        if (root[0]) stg_scan_mod(root, "", 0);
        m = e ? e + 1 : NULL;
    }
    if (!s_nfiles || (known = (uint8_t *)calloc(s_nfiles, 1)) == NULL)
        return;
    for (i = 0; i < FILE_TABLE_COUNT; i++) {
        uint32_t e = FILE_TABLE_VA + 12 * i;
        guest_str(MEM32(e + 4), name, sizeof name);
        if (!name[0]) continue;
        guest_str(MEM32(e), dir, sizeof dir);
        for (k = 0; k < s_nfiles; k++)
            if (!known[k] && !_stricmp(name, s_files[k].name) && !_stricmp(dir, s_files[k].dir)) {
                MEM32(e + 8) = s_files[k].size;
                known[k] = 1;
                break;
            }
    }
    for (k = 0; k < s_nfiles; k++)
        if (!known[k]) {
            added++;
            bytes += (uint32_t)(strlen(s_files[k].dir) + strlen(s_files[k].name) + 2);
        }
    if (added && (table = xbox_HeapAlloc(12 * (FILE_TABLE_COUNT + added) + bytes, 16)) != 0) {
        for (i = 0; i < 3 * (FILE_TABLE_COUNT - 1); i++)
            MEM32(table + 4 * i) = MEM32(FILE_TABLE_VA + 4 * i);
        end = table + 12 * (FILE_TABLE_COUNT - 1);
        at = table + 12 * (FILE_TABLE_COUNT + added);
        for (k = 0; k < s_nfiles; k++) {
            if (known[k]) continue;
            MEM32(end) = s_files[k].dir[0] ? guest_put(&at, s_files[k].dir) : 0;
            MEM32(end + 4) = guest_put(&at, s_files[k].name);
            MEM32(end + 8) = s_files[k].size;
            end += 12;
        }
        MEM32(end) = MEM32(end + 4) = MEM32(end + 8) = 0;
        s_table = table;
        s_table_count = FILE_TABLE_COUNT + added;
        MEM32(manager + 0x110) = s_table;
        MEM32(manager + 0x114) = s_table_count;
    }
    fprintf(stderr, "[maps] file table: %u mod files, %u new to the game\n", s_nfiles, added);
    free(known);
    free(s_files);
    s_files = NULL;
}

static void stg_table_once(void)
{
    static int done;
    if (!done) {
        done = 1;
        stg_extend_table(g_ecx);
    }
}
void stg_file_size(void) { stg_table_once(); sub_00017A70(); }
void stg_file_path(void) { stg_table_once(); sub_00017B70(); }
void stg_file_list(void) { stg_table_once(); sub_00017D30(); }
static void stg_set_table_size(const char *map, const WCHAR *host)
{
    WIN32_FILE_ATTRIBUTE_DATA fa;
    char want[160];
    uint32_t i;

    if (!GetFileAttributesExW(host, GetFileExInfoStandard, &fa))
        return;
    snprintf(want, sizeof want, "%s.unr", map);
    for (i = 0; i < s_table_count; i++) {
        uint32_t e = s_table + 12 * i, n = MEM32(e + 4);
        char got[160];
        int k;
        for (k = 0; k < 159 && n && MEM8(n + k); k++) got[k] = (char)MEM8(n + k);
        got[k] = 0;
        if (!_stricmp(got, want)) {
            if (MEM32(e + 8) != fa.nFileSizeLow)
                fprintf(stderr, "[maps] %s: size %u (the table had %u)\n", want,
                        (unsigned)fa.nFileSizeLow, MEM32(e + 8));
            MEM32(e + 8) = fa.nFileSizeLow;
            return;
        }
    }
    fprintf(stderr, "[maps] %s is not in the file table; reads may stop short\n", want);
}

void stg_begin_linear(void)
{
    static int off = -1;
    char name[160], xpath[200], *dot;
    WCHAR host[MAX_PATH];
    uint32_t p = MEM32(g_esp + 4);
    int i;

    if (off < 0) {
        const char *e = getenv("STG_MAP_UNR"), *t = getenv("STG_LIN_TRACE");
        off = e && *e == '0';
        if (t && *t) s_lin_trace = fopen(t, "w");
    }
    for (i = 0; i < 159 && p && MEM8(p + i); i++) name[i] = (char)MEM8(p + i);
    name[i] = 0;
    if (s_lin_trace) {
        fprintf(s_lin_trace, "begin %s\n", name);
        fflush(s_lin_trace);
    }
    if (!off && (dot = strrchr(name, '.')) != NULL && !_stricmp(dot, ".LIN")) {
        *dot = 0;
        snprintf(xpath, sizeof xpath, "D:\\XboxMaps\\%s.unr", name);
        if (xbox_translate_path(xpath, host, MAX_PATH)
                && GetFileAttributesW(host) != INVALID_FILE_ATTRIBUTES) {
            stg_set_table_size(name, host);
            fprintf(stderr, "[maps] %s: loading %S as an ordinary package\n", name, host);
            /* The linker opens the package by this same name, and the lookup
             * would find the .LIN (or its copy in the Z: cache) first. */
            MEM8(p + (dot - name) + 1) = 'u';
            MEM8(p + (dot - name) + 2) = 'n';
            MEM8(p + (dot - name) + 3) = 'r';
            g_esp += 8;                    /* ret 4: no linear reader */
            return;
        }
    }
    sub_00017840();
}

void stg_proxy_seek(void)
{
    if (s_lin_trace && MEM32(0x0042F5CCu)) {
        uint32_t p = MEM32(g_ecx + 0x48);
        char name[96];
        int i;
        for (i = 0; i < 95 && MEM32(g_ecx + 0x4C) && p && MEM8(p + i); i++) name[i] = (char)MEM8(p + i);
        name[i] = 0;
        fprintf(s_lin_trace, "seek %08X %08X %08X %s\n", g_ecx, MEM32(g_esp + 4), MEM32(0x0042F5B8u), name);
    }
    sub_00017670();
}

/* STG_SER_TRACE=<file>,<start>,<end>: every read the linker file proxy
 * serves between those file offsets, as "pos len caller", to learn an
 * object's layout from the engine's own loader (Tell is sub_00017640). */
void stg_proxy_serialize(void)
{
    static int init;
    static FILE *f;
    static uint32_t lo, hi;
    if (!init) {
        const char *v = getenv("STG_SER_TRACE");
        char path[260];
        init = 1;
        if (v && sscanf(v, "%259[^,],%u,%u", path, &lo, &hi) == 3)
            f = fopen(path, "w");
    }
    if (f && !MEM32(0x0042F5CCu)) {
        uint32_t ecx = g_ecx, eax = g_eax, ret = MEM32(g_esp), len = MEM32(g_esp + 8);
        PUSH32(g_esp, 0);
        sub_00017640();
        if (g_eax >= lo && g_eax < hi)
            fprintf(f, "%u %u %08X\n", g_eax, len, ret);
        g_ecx = ecx;
        g_eax = eax;
    }
    sub_000176A0();
}
