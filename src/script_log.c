/**
 * Script call hooks: the call log (STG_SCRIPT_LOG=<file>[,<filter>...])
 * and unlock all (STG_UNLOCK_ALL, on by default).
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
 *
 * Unlock all (on unless STG_UNLOCK_ALL=0): the same hooks answer true for
 * the profile's availability checks (PlayerProfile.IsCharacterAvailable,
 * IsVariantAvailable, IsMutatorAvailable, IsMapAvailable,
 * UC2Arena_Character.VariantAvailable), so every fighter, costume, mutator
 * and map can be picked. Nothing is saved to the profile. A native's
 * result pointer is its second argument ([esp+8]); a bool is a 32-bit 1.
 *
 * Bots (Settings > Gameplay > Bots, stg_set_bots): the match asks
 * NeedPlayers about once a second; from there the count is brought to the
 * player's number with the game's own AddBot and KillBots, called as the
 * engine calls an event (find the function, ProcessEvent, vtable +4).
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
#define GNAMES_VA     0x00440560u
#define DATA_LO       0x003FF8A0u
#define DATA_HI       0x0046D9A0u

static int s_on = -1, s_unlock;
static const char *const s_unlock_fn[] = {
    "IsCharacterAvailable", "IsVariantAvailable", "IsMutatorAvailable",
    "IsMapAvailable", "VariantAvailable", "IsMaplistAvailable",
    /* the bot count's, not unlocked */
    "NeedPlayers", "AddBot", "KillBots", "IsLadderMatch", "GameInfo", "UCSurvivalGame",
};
#define N_NAMES (sizeof s_unlock_fn / sizeof s_unlock_fn[0])
enum { N_UNLOCK = N_NAMES - 6, NM_NEED = N_UNLOCK, NM_ADD, NM_KILL, NM_LADDER, NM_GAMEINFO, NM_SURVIVAL };
static uint32_t s_unlock_name[N_NAMES];    /* FName index + 1 */
static int s_unlock_ready;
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
    int scan = 0;
    if (tries++ > 3) return 0;
    /* where every run so far had it, first: the scan's wrong guesses each
     * fault once (handled, but some 600 crash reports in the log) */
    for (a = GNAMES_VA; a + 12 <= DATA_HI; a = a == GNAMES_VA && !scan ? (scan = 1, DATA_LO) : a + 4) {
        if (best == GNAMES_VA && bestn > 1000) break;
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
    if (best) s_text = besto;
    if (s_log) {
        if (best) fprintf(s_log, "# GNames %08X (%u names, text at +%u)\n", best, bestn, besto);
        else fprintf(s_log, "# GNames not found\n");
        fflush(s_log);
    }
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

/* The FName indices of the availability checks: looked up again whenever
 * GNames has grown (the menu's packages load after the hooks start). */
static uint32_t s_unlock_scanned, s_unlock_missing = 0xFFFFFFFFu;
static void unlock_names(void)
{
    uint32_t i, num, k, missing = 0;
    char buf[64];
    if (!s_gnames) return;
    num = MEM32(s_gnames + 4);
    if (num == s_unlock_scanned) return;
    for (i = s_unlock_scanned; i < num; i++)
        for (k = 0; k < N_NAMES; k++)
            if (!s_unlock_name[k] && !strcmp(name_of(i, buf, sizeof buf), s_unlock_fn[k]))
                s_unlock_name[k] = i + 1;
    s_unlock_scanned = num;
    for (k = 0; k < N_NAMES; k++) missing += !s_unlock_name[k];
    if (!missing) s_unlock_ready = 1;
    if (s_log && missing != s_unlock_missing) {
        s_unlock_missing = missing;
        fprintf(s_log, "# unlock names scanned to %u, %u of %u found\n", num,
                (unsigned)(N_NAMES - missing), (unsigned)N_NAMES);
        fflush(s_log);
    }
}

static int is_unlock(uint32_t name)
{
    uint32_t k;
    for (k = 0; k < N_UNLOCK; k++)
        if (s_unlock_name[k] == name + 1) return 1;
    return 0;
}

/* ── Bots while the match runs ── */
extern void sub_00054570(void);    /* find a function: edi the object, edx 0, the FName on the stack */
#define GAME_MAXPLAYERS 0x290u
#define GAME_NUMPLAYERS 0x294u     /* GameInfo's own fields, all games alike */
#define GAME_NUMBOTS    0x2A4u
#define GAME_REMAINING  0x448u     /* UnrealMPGameInfo: bots still to join */
#define GAME_INITIAL    0x44Cu     /* more bots than this are sent away */
#define GAME_AUTOBOTS   0x4D4u     /* DeathMatch.bAutoNumBots, bit 0x40: the rules' Bots on Auto */
static volatile long s_bots_want = -1, s_bots_serial;

/* -1: leave matches as they are. Any thread; the next second of the match
 * (or of the next one) brings it to n. */
void stg_set_bots(int n)
{
    s_bots_want = n;
    s_bots_serial++;
}

/* Call an object's script function with one int; returns what it leaves in
 * that slot (a bool result when it takes nothing). */
static uint32_t call_event(uint32_t obj, uint32_t fname, uint32_t arg)
{
    uint32_t a = g_eax, b = g_ebx, c = g_ecx, d = g_edx, si = g_esi, di = g_edi, bp = g_ebp, sp = g_esp;
    uint32_t parms, fn, r = 0;
    recomp_func_t pe = recomp_lookup(MEM32(MEM32(obj) + 4));
    g_esp -= 64;
    parms = g_esp;
    for (r = 0; r < 64; r += 4) MEM32(parms + r) = 0;
    MEM32(parms) = arg;
    r = 0;
    g_edi = obj;
    g_edx = 0;
    PUSH32(g_esp, fname);
    PUSH32(g_esp, 0);
    sub_00054570();
    fn = g_eax;
    if (fn && pe) {
        PUSH32(g_esp, 0);
        PUSH32(g_esp, parms);
        PUSH32(g_esp, fn);
        g_ecx = obj;
        PUSH32(g_esp, 0);
        pe();
        r = MEM32(parms);
    }
    g_eax = a; g_ebx = b; g_ecx = c; g_edx = d; g_esi = si; g_edi = di; g_ebp = bp; g_esp = sp;
    return r;
}

static int is_a(uint32_t obj, int name)
{
    uint32_t c = ok_ptr(obj) ? MEM32(obj + 0x28) : 0;
    int n;
    for (n = 0; ok_ptr(c) && n < 16; n++, c = MEM32(c + 0x2C))
        if (MEM32(c + 0x24) + 1 == s_unlock_name[name]) return 1;
    return 0;
}

static void bots_tick(uint32_t game, uint32_t name)
{
    static int busy;
    static uint32_t last_game, settled;
    static long done;
    uint32_t bots;
    int want, first;

    if (busy || name + 1 != s_unlock_name[NM_NEED])
        return;
    {   /* STG_BOTS_AT=<s>:<n>[,...]: change the count that long into the match, to test */
        static const char *at;
        static uint32_t t0;
        int s, n;
        if (!t0) { at = getenv("STG_BOTS_AT"); t0 = GetTickCount(); }
        if (at && sscanf(at, "%d:%d", &s, &n) == 2 && GetTickCount() - t0 >= 1000u * s) {
            stg_set_bots(n);
            if ((at = strchr(at, ',')) != NULL) at++;
        }
    }
    if (s_bots_want < 0)
        return;
    if (!s_unlock_name[NM_ADD] || !s_unlock_name[NM_KILL] || !is_a(game, NM_GAMEINFO))
        return;
    if (game != last_game) {            /* another match */
        last_game = game;
        settled = 0;
        done = 0;
    }
    /* a new match with a bot count of its own in the rules keeps it, until
     * the player changes the setting during it */
    first = done == 0 && settled == 0;
    if (first) {
        settled = 1;
        if (!(MEM32(game + GAME_AUTOBOTS) & 0x40)) done = s_bots_serial;
    }
    if (done == s_bots_serial || !MEM32(game + GAME_NUMPLAYERS) || (int)MEM32(game + GAME_REMAINING) > 0)
        return;
    busy = 1;
    want = (int)s_bots_want;
    bots = MEM32(game + GAME_NUMBOTS);
    /* the ladder's and Survival's opponents are part of the match */
    if (is_a(game, NM_SURVIVAL)
            || (s_unlock_name[NM_LADDER] && call_event(game, s_unlock_name[NM_LADDER] - 1, 0))) {
        done = s_bots_serial;
    } else if ((int)bots > want) {
        call_event(game, s_unlock_name[NM_KILL] - 1, bots - want);
        /* it leaves the count of bots still to join below zero */
        if ((int)MEM32(game + GAME_REMAINING) < 0)
            MEM32(game + GAME_REMAINING) = 0;
        done = s_bots_serial;
    } else {
        /* AddBots, the script's own way to add several, stops at 8 fighters
         * (the number is written into it); AddBot stops at MaxPlayers. Two a
         * second, so they don't all arrive on the same start points. */
        int n;
        uint32_t all = want + MEM32(game + GAME_NUMPLAYERS);
        if (MEM32(game + GAME_MAXPLAYERS) < all) MEM32(game + GAME_MAXPLAYERS) = all;
        if (MEM32(game + GAME_INITIAL) < (uint32_t)want) MEM32(game + GAME_INITIAL) = want;
        for (n = 0; n < 2 && (int)MEM32(game + GAME_NUMBOTS) < want; n++)
            call_event(game, s_unlock_name[NM_ADD] - 1, 0);     /* no name: any fighter */
        if ((int)MEM32(game + GAME_NUMBOTS) >= want || MEM32(game + GAME_NUMBOTS) == bots)
            done = s_bots_serial;
    }
    if (done == s_bots_serial)
        fprintf(stderr, "[game] bots: %d wanted, %u now\n", want, MEM32(game + GAME_NUMBOTS));
    busy = 0;
}

static void call_native(recomp_func_t fn, uint32_t name)
{
    uint32_t result = MEM32(g_esp + 8);
    fn();
    if (s_unlock && is_unlock(name) && ok_ptr(result))
        MEM32(result) = 1;
}

static void hook_virtual(void)
{
    uint32_t stack = MEM32(g_esp + 4), code = MEM32(stack + 0xC), name = MEM32(code);
    char fn[64];
    if (!s_gnames) s_gnames = find_gnames();
    if (!s_unlock_ready) unlock_names();
    if (s_log) log_call(g_ecx, name_of(name, fn, sizeof fn));
    bots_tick(g_ecx, name);
    call_native(s_virt_fn, name);
}

static void hook_final(void)
{
    uint32_t stack = MEM32(g_esp + 4), code = MEM32(stack + 0xC), f = MEM32(code);
    uint32_t name = ok_ptr(f) ? MEM32(f + 0x24) : 0xFFFFFFFFu;
    char fn[64];
    if (!s_gnames) s_gnames = find_gnames();
    if (!s_unlock_ready) unlock_names();
    if (s_log) log_call(g_ecx, obj_name(f, fn, sizeof fn));
    bots_tick(g_ecx, name);
    call_native(s_final_fn, name);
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
            s_t0 = GetTickCount();
        }
        v = getenv("STG_UNLOCK_ALL");
        s_unlock = !(v && *v == '0');
        s_on = 1;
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
        if (s_log) {
            fprintf(s_log, "# virtual %08X final %08X\n", s_virt, s_final);
            fflush(s_log);
        }
        if (!s_virt_fn || !s_final_fn) { s_on = 0; return 0; }
    }
    if (va == s_virt) return hook_virtual;
    if (va == s_final) return hook_final;
    return 0;
}
