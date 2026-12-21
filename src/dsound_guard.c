/* dsound_guard.c - DirectSound's voice service with its list walk checked.
 *
 * Built like a generated file (its body is the lifter's output for
 * sub_002F9374 with three checks added); recomp_manual.c's sub_002F9374
 * calls it, or the generated body when STG_DSOUND_GUARD=0. */
#include <windows.h>
#include <stdio.h>
#define RECOMP_GENERATED_CODE
#include "recomp/gen/recomp_funcs.h"

/* DirectSound's voice service (sub_002F9374, from its DPC sub_002F9B88)
 * walks three voice lists at this+0x488/0x490/0x498 and calls each voice's
 * method +0x18, then drains the list at this+0x4A0. At a 120 Hz vblank with
 * many fighters it met a voice freed while still listed: an empty vtable,
 * then a null link, and the walk faulted at 0 - 0x4C. On the console the
 * DPC never runs alongside the game thread; here it runs on the timer
 * thread in parallel with it, and holding it back for a guest thread was
 * far too slow (a game at under 20 fps). So the walk checks each entry
 * first: a null, misaligned or out-of-RAM link, or an object with no
 * vtable or method, ends that list for this pass -- the next interrupt
 * services the voices again. STG_DSOUND_GUARD=0 runs the original. */
static volatile LONG s_dsound_skips;

/* A list that no longer comes back to its head (a cycle left by the voice
 * lists' corruption) must not keep the DPC, and the dispatch lock, for
 * ever: a walk gives up after this many entries. */
#define DSOUND_WALK_MAX 512

static int dsound_walk_long(const char *which)
{
    LONG n = InterlockedIncrement(&s_dsound_skips);
    if (n <= 5 || n == 50 || n == 500)
        fprintf(stderr, "[dsound] %s ran past %d entries (a cycle?): pass ended (%ld)\n",
                which, DSOUND_WALK_MAX, (long)n);
    return 0;
}

static int dsound_link_ok(uint32_t link)
{
    return !(link & 3u) && ((link >= 0x1000u && link < 0x08000000u)
                           || (link >= 0x80000000u && link < 0x88000000u));
}

static int dsound_entry_ok(uint32_t link, uint32_t back)
{
    uint32_t obj, vt;
    if (dsound_link_ok(link) && dsound_link_ok(MEM32(link))) {
        obj = link - back;
        vt = MEM32(obj);
        if (dsound_link_ok(vt) && MEM32(vt + 0x18) >= 0x1000u)
            return 1;
    }
    {
        LONG n = InterlockedIncrement(&s_dsound_skips);
        if (n <= 5 || n == 50 || n == 500)
            fprintf(stderr, "[dsound] voice list entry %08X is not a live voice: pass ended (%ld)\n",
                    link, (long)n);
    }
    return 0;
}

void stg_dsound_service(void)
{
    uint32_t ebp = 0;
    ebp = g_ebp;  /* prologue saves caller's frame */
    int _flags = 0; /* fallback flag var */
    uint32_t _fa = 0, _fb = 0;
    int32_t _fas = 0, _fbs = 0;
    (void)_fa; (void)_fb; (void)_fas; (void)_fbs;
    int _cf = 0; /* carry flag */
    int walked = 0;

loc_002F9374: ;
    PUSH32(esp, ebp);
    ebp = esp;
    g_ebp = ebp; /* publish frame for frameless callees */
    g_seh_ebp = ebp;
    PUSH32(esp, ecx);
    PUSH32(esp, ebx);
    PUSH32(esp, esi);
    PUSH32(esp, edi);
    esi = ecx;
    g_ebp = ebp; /* frame stays current across calls */
    g_seh_ebp = ebp;
    PUSH32(esp, 0x002F9382u); RECOMP_ABI_CALL(0x002F9311u, sub_002F9311); /* call 0x002F9311 */

loc_002F9382: ;
    ebx = esi + 0x488;
    MEM32(ebp + -4) = 3;

loc_002F938F: ;
    walked = 0;
    edi = MEM32(ebx);
    goto loc_002F93B3;

loc_002F9393: ;
    if (!dsound_entry_ok(edi, 76)) goto loc_002F93B7;   /* a voice freed in the list */
    if (++walked > DSOUND_WALK_MAX) { dsound_walk_long("voice list"); goto loc_002F93B7; }
    ecx = edi + -76;
    eax = MEM32(ecx);
    { uint32_t _icall_esp = g_esp;
    g_ebp = ebp; g_seh_ebp = ebp; { uint32_t _icall_target = MEM32(eax + 0x18); PUSH32(esp, 0x002F939Bu); RECOMP_ICALL_SAFE_AT(_icall_target, _icall_esp, 0x002F9398u); } /* indirect call */
    }

loc_002F939B: ;
    { uint32_t _d = MEM32(esi + 0x84), _r = _d + 1;
      _fb = (uint32_t)(1) & 0xFFFFFFFFu; _fbs = (int32_t)(int32_t)(_fb); /* add source, before the write */
      _cf = (int)((((uint64_t)(_d) + (uint64_t)(1)) >> 32) & 1);
      MEM32(esi + 0x84) = _r;
      _fa = (uint32_t)(_r) & 0xFFFFFFFFu; _fas = (int32_t)(int32_t)(_fa); /* add result */ }
    if (!dsound_link_ok(edi)) { MEM32(esi + 0x84) -= 1; goto loc_002F93B7; }
    eax = MEM32(edi);
    _fa = (uint32_t)(eax) & 0xFFFFFFFFu; _fb = (uint32_t)(edi) & 0xFFFFFFFFu;
    _fas = (int32_t)(int32_t)(_fa); _fbs = (int32_t)(int32_t)(_fb); /* cmp eax, edi (32-bit) */
    _cf = (int)(_fa < _fb);
    edi = eax;
    if (CMP_NE(_fa, _fb)) goto loc_002F93AC; /* jne: not equal / not zero */

loc_002F93AA: ;
    edi = MEM32(ebx);

loc_002F93AC: ;
    { uint32_t _d = MEM32(esi + 0x84), _r = _d - 1;
      _fb = (uint32_t)(1) & 0xFFFFFFFFu; _fbs = (int32_t)(int32_t)(_fb); /* sub source, before the write */
      _cf = (int)((uint32_t)(_d) < (uint32_t)(1));
      MEM32(esi + 0x84) = _r;
      _fa = (uint32_t)(_r) & 0xFFFFFFFFu; _fas = (int32_t)(int32_t)(_fa); /* sub result */ }

loc_002F93B3: ;
    _fa = (uint32_t)(edi) & 0xFFFFFFFFu; _fb = (uint32_t)(ebx) & 0xFFFFFFFFu;
    _fas = (int32_t)(int32_t)(_fa); _fbs = (int32_t)(int32_t)(_fb); /* cmp edi, ebx (32-bit) */
    _cf = (int)(_fa < _fb);
    if (CMP_NE(_fa, _fb)) { RECOMP_BACK_EDGE(0x002F93B5u); goto loc_002F9393; } /* jne: not equal / not zero */

loc_002F93B7: ;
    _fb = (uint32_t)(8) & 0xFFFFFFFFu; _fbs = (int32_t)(int32_t)(_fb); /* add source, before the write */
    _cf = (int)((((uint64_t)(ebx) + (uint64_t)(8)) >> 32) & 1);
    ebx = ebx + 8;
    _fa = (uint32_t)(ebx) & 0xFFFFFFFFu; _fas = (int32_t)(int32_t)(_fa); /* add result */
    { uint32_t _r = MEM32(ebp + -4) - 1;
      MEM32(ebp + -4) = _r;
      _fa = (uint32_t)(_r) & 0xFFFFFFFFu;
      _fas = (int32_t)(int32_t)(_fa); _fb = (_fa == 0x7FFFFFFFu); /* dec result/SF/OF; CF unchanged */ }
    if ((_fa != 0)) { RECOMP_BACK_EDGE(0x002F93BDu); goto loc_002F938F; } /* jne: not equal / not zero */

loc_002F93BF: ;
    walked = 0;
    edi = esi + 0x4A0;

loc_002F93C5: ;
    PUSH32(esp, MEM32(edi));
    { uint32_t _d = MEM32(esi + 0x84), _r = _d + 1;
      _fb = (uint32_t)(1) & 0xFFFFFFFFu; _fbs = (int32_t)(int32_t)(_fb); /* add source, before the write */
      _cf = (int)((((uint64_t)(_d) + (uint64_t)(1)) >> 32) & 1);
      MEM32(esi + 0x84) = _r;
      _fa = (uint32_t)(_r) & 0xFFFFFFFFu; _fas = (int32_t)(int32_t)(_fa); /* add result */ }
    g_ebp = ebp; /* frame stays current across calls */
    g_seh_ebp = ebp;
    PUSH32(esp, 0x002F93D3u); RECOMP_ABI_CALL(0x002F4CE0u, sub_002F4CE0); /* call 0x002F4CE0 */

loc_002F93D3: ;
    { uint32_t _d = MEM32(esi + 0x84), _r = _d - 1;
      _fb = (uint32_t)(1) & 0xFFFFFFFFu; _fbs = (int32_t)(int32_t)(_fb); /* sub source, before the write */
      _cf = (int)((uint32_t)(_d) < (uint32_t)(1));
      MEM32(esi + 0x84) = _r;
      _fa = (uint32_t)(_r) & 0xFFFFFFFFu; _fas = (int32_t)(int32_t)(_fa); /* sub result */ }
    _fa = (uint32_t)(edi) & 0xFFFFFFFFu; _fb = (uint32_t)(eax) & 0xFFFFFFFFu;
    _fas = (int32_t)(int32_t)(_fa); _fbs = (int32_t)(int32_t)(_fb); /* cmp edi, eax (32-bit) */
    _cf = (int)(_fa < _fb);
    if (CMP_EQ(_fa, _fb)) goto loc_002F93E8; /* je: equal / zero */

loc_002F93DE: ;
    if (!dsound_entry_ok(eax, 84)) goto loc_002F93E8;
    if (++walked > DSOUND_WALK_MAX) { dsound_walk_long("done list"); goto loc_002F93E8; }
    ecx = eax + -84;
    eax = MEM32(ecx);
    { uint32_t _icall_esp = g_esp;
    g_ebp = ebp; g_seh_ebp = ebp; { uint32_t _icall_target = MEM32(eax + 0x18); PUSH32(esp, 0x002F93E6u); RECOMP_ICALL_SAFE_AT(_icall_target, _icall_esp, 0x002F93E3u); } /* indirect call */
    }

loc_002F93E6: ;
    { RECOMP_BACK_EDGE(0x002F93E6u); goto loc_002F93C5; }

loc_002F93E8: ;
    POP32(esp, edi);
    POP32(esp, esi);
    POP32(esp, ebx);
    esp = ebp;
    POP32(esp, ebp); /* leave */
    g_eflags = (g_eflags & ~0x8C5u) | ((CMP_B(_fa, _fb)) ? 0x1u : 0u) | ((RECOMP_PARITY8((_fa) - (_fb))) ? 0x4u : 0u) | ((CMP_EQ(_fa, _fb)) ? 0x40u : 0u) | (((((uint32_t)((uint32_t)(_fas) - (uint32_t)(_fbs)) >> 31) != 0)) ? 0x80u : 0u) | ((((((uint32_t)(((uint32_t)(_fa) ^ (uint32_t)(_fb)) & ((uint32_t)(_fa) ^ (uint32_t)((_fa) - (_fb))))) >> 31) != 0)) ? 0x800u : 0u); /* flags across call boundary */
    g_ebp = ebp; g_seh_ebp = ebp; esp += 4; return; /* ret */

}
