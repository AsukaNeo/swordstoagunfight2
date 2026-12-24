/**
 * Script call log: STG_SCRIPT_LOG=<file>[,<filter>[,<filter>...]]
 *
 * Writes each UnrealScript function call the interpreter makes by name
 * (virtual calls, opcode 0x1B: an FName follows the opcode) or by object
 * (final calls, 0x1C: a UFunction pointer follows), as
 *
 *     <ms> <class> <object> . <function>
 *
 * keeping the lines that contain one of the filters (case ignored; class,
 * object or function), or every call with no filter. Events the engine's
 * C++ sends do not pass through these opcodes, but the script calls they
 * make do: a pain volume's Touch shows as CausePainTo, its timer as
 * TimerPop.
 *
 * UC2 addresses: GNatives at 0x0041CF78 (4096 entries; execUndefined is
 * sub_0003A120, which reads FFrame::Code at +0xC). UObject: +0x1C Outer,
 * +0x20 Flags, +0x24 Name, +0x28 Class (UC1 has them 4 bytes lower).
 * GNames (0x00440560 in a match) is found by scanning .data for a TArray
 * whose entry 0 is "None"; entry text at +0xC. Natives register during
 * startup, so the hooks start once 0x1B and 0x1C are filled in.
 */

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>

#include "gen/recomp_types.h"

__declspec(dllimport) unsigned long __stdcall GetTickCount(void);

typedef void (*recomp_func_t)(void);
recomp_func_t recomp_lookup(uint32_t xbox_va);

#define GNATIVES_VA   0x0041CF78u
#define DATA_LO       0x003FF8A0u
#define DATA_HI       0x0046D9A0u

static int s_on = -1;
static FILE *s_log;
static char s_filter[16][48];
static int s_nfilter;
static uint32_t s_virt, s_final, s_gnames, s_t0;
static recomp_func_t s_virt_fn, s_final_fn;

static int ok_ptr(uint32_t p)
{
    return (p >= 0x1000u && p < 0x04000000u) || (p >= 0x74000000u && p < 0x78000000u)
        || (p >= 0x80000000u && p < 0x84000000u);
}

static uint32_t s_text = 12;   /* FNameEntry text offset */

static int is_none(uint32_t t)
{
    return MEM8(t) == 'N' && MEM8(t + 1) == 'o' && MEM8(t + 2) == 'n' && MEM8(t + 3) == 'e' && !MEM8(t + 4);
}

static uint32_t find_gnames(void)
{
    static int tries;
    uint32_t a, off, best = 0, bestn = 0, besto = 12;
    if (tries++ > 3) return 0;
    for (a = DATA_LO; a + 12 <= DATA_HI; a += 4) {
        uint32_t data = MEM32(a), num = MEM32(a + 4), max = MEM32(a + 8), e;
        int hit = -1;
        if (!ok_ptr(data))
            continue;
        __try {
            if (ok_ptr(e = MEM32(data)))
                for (off = 0; off <= 0x14 && hit < 0; off += 4)
                    if (is_none(e + off)) hit = (int)off;
        } __except (1) { hit = -1; }
        if (hit >= 0) {
                off = (uint32_t)hit;
                if (num > bestn && num < 1000000 && max >= num) best = a, bestn = num, besto = off;
        }
    }
    if (best) {
        s_text = besto;
        fprintf(s_log, "# GNames %08X (%u names, text at +%u)\n", best, bestn, besto);
    } else
        fprintf(s_log, "# GNames not found\n");
    fflush(s_log);
    return best;
}

static const char *name_of(uint32_t i, char *buf, size_t n)
{
    uint32_t e;
    size_t k;
    if (!s_gnames || i >= MEM32(s_gnames + 4) || !(e = MEM32(MEM32(s_gnames) + 4 * i))) {
        snprintf(buf, n, "#%u", i);
        return buf;
    }
    k = 0;
    __try {
        for (; k + 1 < n && MEM8(e + s_text + k); k++) buf[k] = (char)MEM8(e + s_text + k);
    } __except (1) { }
    buf[k] = 0;
    return buf;
}

static const char *obj_name(uint32_t o, char *buf, size_t n)
{
    if (!ok_ptr(o)) { snprintf(buf, n, "%08X", o); return buf; }
    return name_of(MEM32(o + 0x24), buf, n);
}

static int wanted(const char *fn)
{
    int i;
    if (!s_nfilter) return 1;
    for (i = 0; i < s_nfilter; i++) {
        const char *h = fn;
        size_t m = strlen(s_filter[i]);
        for (; *h; h++)
            if (!_strnicmp(h, s_filter[i], m)) return 1;
    }
    return 0;
}

static void log_call(uint32_t self, const char *fn)
{
    char cls[64], obj[64], line[200];
    obj_name(ok_ptr(self) ? MEM32(self + 0x28) : 0, cls, sizeof cls);
    obj_name(self, obj, sizeof obj);
    snprintf(line, sizeof line, "%s %s . %s", cls, obj, fn);
    if (!wanted(line)) return;
    fprintf(s_log, "%u %s\n", (unsigned)(GetTickCount() - s_t0), line);
    fflush(s_log);
}

static void hook_virtual(void)
{
    uint32_t stack = MEM32(g_esp + 4), code = MEM32(stack + 0xC);
    char fn[64];
    if (!s_gnames) s_gnames = find_gnames();
    log_call(g_ecx, name_of(MEM32(code), fn, sizeof fn));
    s_virt_fn();
}

static void hook_final(void)
{
    uint32_t stack = MEM32(g_esp + 4), code = MEM32(stack + 0xC);
    char fn[64];
    if (!s_gnames) s_gnames = find_gnames();
    log_call(g_ecx, obj_name(MEM32(code), fn, sizeof fn));
    s_final_fn();
}

/* From recomp_lookup_manual: the hook for this target, if it is one. */
recomp_func_t stg_script_log_lookup(uint32_t va)
{
    if (s_on < 0) {
        const char *v = getenv("STG_SCRIPT_LOG");
        s_on = 0;
        if (v && *v) {
            char path[260], *c;
            snprintf(path, sizeof path, "%s", v);
            if ((c = strchr(path, ',')) != NULL) {
                char *tok = c + 1;
                *c = 0;
                while (tok && *tok && s_nfilter < 16) {
                    char *nx = strchr(tok, ',');
                    if (nx) *nx++ = 0;
                    snprintf(s_filter[s_nfilter++], sizeof s_filter[0], "%s", tok);
                    tok = nx;
                }
            }
            s_log = fopen(path, "w");
            s_on = s_log != NULL;
            s_t0 = GetTickCount();
        }
    }
    if (!s_on) return 0;
    if (!s_virt) {
        s_virt = MEM32(GNATIVES_VA + 0x1B * 4);
        s_final = MEM32(GNATIVES_VA + 0x1C * 4);
        if (!s_virt || s_virt == 0x0003A120u || s_final == 0x0003A120u || !recomp_lookup(s_virt)) {
            s_virt = 0;                    /* not registered yet */
            return 0;
        }
        s_virt_fn = recomp_lookup(s_virt);
        s_final_fn = recomp_lookup(s_final);
        fprintf(s_log, "# virtual %08X final %08X\n", s_virt, s_final);
        fflush(s_log);
        if (!s_virt_fn || !s_final_fn) { s_on = 0; return 0; }
    }
    if (va == s_virt) return hook_virtual;
    if (va == s_final) return hook_final;
    return 0;
}
