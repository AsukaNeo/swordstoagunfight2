/**
 * Swords to a Gunfight 2: an original Xbox game, recompiled - game entry point.
 *
 * Hosts the game's code, lifted to C by xboxrecomp: loads default.xbe, maps
 * it at its Xbox addresses, brings up the kernel replacement, the APU, USB
 * and the NV2A executor, then calls the lifted entry point.
 *
 * The supported release (tools.xbe_parser):
 *   Release:     USA/Europe, version 1
 *   XDK:         1.0.5849, D3D8LTCG (D3D linked into the game)
 *   Base addr:   0x00010000
 *   Entry point: 0x0026867F
 *   Sections:    18 (.text, XMV, D3DX, DSOUND, XNET, XONLINE, WMADEC,
 *                XACTENG, XGRPH, D3D, XPP, DOLBY, ...)
 *   Kernel imports: 156
 */

#include <windows.h>
#include <dbghelp.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <string.h>
#include <math.h>

/* xboxrecomp runtime headers */
#include <xbox/xboxrecomp.h>
#include "game_check.h"
#include "game_import.h"
#include "uc1_import.h"

/*
 * If xboxrecomp.h is not an umbrella header in your setup, include
 * the individual headers directly:
 *
 * #include "kernel.h"
 * #include "xbox_memory_layout.h"
 * #include "d3d8_xbox.h"
 * #include "dsound_xbox.h"
 * #include "xinput_xbox.h"
 */

/* ── Global register state (defined in xbox_memory_layout.c) ── */

/* RECOMP_TLS is not optional here. The runtime defines these thread-local, and
 * a plain `extern` referencing a __declspec(thread) variable does not resolve
 * to the calling thread's copy -- it resolves to the image's TLS template. The
 * host side then writes g_esp somewhere the generated code never reads, so the
 * guest starts with every register at zero and faults immediately, having
 * apparently ignored the setup that visibly ran. */
extern RECOMP_TLS uint32_t g_eax, g_ecx, g_edx, g_esp;
extern RECOMP_TLS uint32_t g_ebx, g_esi, g_edi;
extern RECOMP_TLS uint32_t g_seh_ebp;
/* x87 and SSE state. Global for the same reason the volatile GPRs are: one
 * guest routine can lift to several C functions, so a value written in one
 * body is read in the next. Defined in xbox_memory_layout.c like the rest of
 * the register file. */
extern RECOMP_TLS double g_fp_stack[8];
extern RECOMP_TLS int g_fp_top;
extern RECOMP_TLS uint16_t g_fp_control_word;
extern RECOMP_TLS uint32_t g_mxcsr;
extern RECOMP_TLS int g_fp_cmp;
extern RECOMP_TLS RecompXmm g_xmm0, g_xmm1, g_xmm2, g_xmm3;
extern RECOMP_TLS RecompXmm g_xmm4, g_xmm5, g_xmm6, g_xmm7;
extern ptrdiff_t g_xbox_mem_offset;

/* ── XBE Constants ─────────────────────────────────────────── */

/*
 * TODO: Set these from your xbe_parser output.
 * Run: py -3 -m tools.xbe_parser game/default.xbe
 */
#define YOUR_GAME_ENTRY_POINT   0x0026867F

/* Where the game's files (default.xbe and its media folder) are, found at
 * start-up rather than fixed at build time, so a build runs wherever it is
 * unpacked. The first of these that holds default.xbe wins:
 *   RECOMP_GAME_DIR          set by hand
 *   <exe folder>\game        a packaged build
 *   <exe folder>\..\..\game  build\Release\ in a checkout (build.bat)
 *   STG_FALLBACK_GAME_DIR     the toolkit's game_files, from CMake */
#ifndef STG_FALLBACK_GAME_DIR
#define STG_FALLBACK_GAME_DIR "..\\xboxrecomp\\game_files"
#endif
static char s_game_dir[MAX_PATH];
static char s_game_xbe[MAX_PATH];
#define YOUR_GAME_DIR           s_game_dir
#define YOUR_GAME_XBE_PATH      s_game_xbe

static int stg_try_game_dir(const char *dir)
{
    char xbe[MAX_PATH];
    if (!dir || !*dir)
        return 0;
    snprintf(xbe, sizeof xbe, "%s\\default.xbe", dir);
    if (GetFileAttributesA(xbe) == INVALID_FILE_ATTRIBUTES)
        return 0;
    if (!GetFullPathNameA(dir, MAX_PATH, s_game_dir, NULL))
        snprintf(s_game_dir, sizeof s_game_dir, "%s", dir);
    snprintf(s_game_xbe, sizeof s_game_xbe, "%s\\default.xbe", s_game_dir);
    return 1;
}

static int stg_find_game_dir(void)
{
    char exe[MAX_PATH], cand[MAX_PATH], *slash;
    GetModuleFileNameA(NULL, exe, MAX_PATH);
    if ((slash = strrchr(exe, '\\')) != NULL)
        *slash = 0;
    if (stg_try_game_dir(getenv("RECOMP_GAME_DIR")))
        return 1;
    stg_game_import_remembered(exe, cand, sizeof cand);  /* a folder picked before */
    if (stg_try_game_dir(cand))
        return 1;
    snprintf(cand, sizeof cand, "%s\\game", exe);
    if (stg_try_game_dir(cand))
        return 1;
    snprintf(cand, sizeof cand, "%s\\..\\..\\game", exe);
    if (stg_try_game_dir(cand))
        return 1;
#ifdef STG_RELEASE
    return 0;                    /* only where a player keeps it */
#else
    return stg_try_game_dir(STG_FALLBACK_GAME_DIR);
#endif
}

/* The switches a playable run needs, which play.sh used to supply. Set
 * here so the exe works when started any other way; a variable already in
 * the environment wins, so play.sh, run.sh and RECOMP_X=0 still decide. */
static void stg_default_env(void)
{
    static const char *const defaults[][2] = {
        { "RECOMP_GDLOCK",          "1" },   /* ISR/DPC vs raised IRQL */
        /* One guest thread at a time, as on the console's single CPU: the
         * loading-screen thread runs below normal priority and must not draw
         * while the main thread waits in D3D's BlockOnFence. */
        { "RECOMP_GUEST_LOCK",      "1" },
        { "RECOMP_VBLANK",          "1" },   /* the intro waits on vblank */
        { "RECOMP_AC97_READY",      "1" },   /* APU: audio, voice stops */
        { "RECOMP_HEAP_RECLAIM",    "1" },
        /* Freed contiguous blocks stay out of use for the next 512 frees.
         * Something (the sound DPC or the APU, on their own host threads)
         * still writes a block for a while after DirectSound frees it; with
         * the pages reused at once that write landed in live DirectSound
         * objects and the APU's voice list, and about 1 match in 3 crashed
         * or froze in DirectSound. Held back: 8 of 8 clean (was 5 of 8
         * failed). Costs about 10 MB of the arena. */
        { "RECOMP_CONTIG_QUARANTINE", "512" },
        { "RECOMP_USB",             "1" },
        { "RECOMP_USB_PADS",        "1" },
        { "RECOMP_USB_NDP",         "4" },   /* pad on the player 1 port */
        { "RECOMP_USB_PORT",        "2" },
        { "RECOMP_KEYBOARD",        "1" },
        { "RECOMP_PB_EXEC",         "1" },   /* the NV2A executor draws */
        /* The fence moves when the walk reaches D3D's own release. Mirroring
         * D3D's counter told the engine work was done before it was, and it
         * overwrote data the walk had not read yet. */
        { "RECOMP_FENCE_SEM",       "1" },
        /* Some frames the engine runs its visibility tests (a 133-index
         * proxy mesh) without setting their state, so they draw with colour
         * and depth writes on through whatever the last object left bound --
         * a character's skinned stream: the spike triangles. Skip those
         * draws and call them visible; proper tests write no colour and are
         * untouched. */
        { "RECOMP_VIS_STRAY",       "133" },
        /* Visibility tests answered at once, not left to the GPU to answer
         * later. The engine culls world zones with them, and with the answer
         * late in busy scenes it dropped whole zones for a frame: black,
         * white, depth-coloured or last frame's world behind the fighters
         * (the user's flicker). 12-fighter busy matches went from 2-5 such
         * frames every 30 s to at most 1 in 150 s, at 56-59 fps
         * (2026-12-22). */
        { "RECOMP_VIS_SYNC",        "1" },
        /* The window shows the previous frame while this one is read back,
         * instead of waiting on the GPU at every flip: 8.4 ms frames against
         * 12.9 in DM-Molten-in-Acid-Rain at 240 Hz, and steadier at 60 (sd
         * 0.85 against 1.39 ms, no more flicker, 12 fighters). One frame of
         * latency. Frame dumps (RECOMP_FB_DUMP_FLIPS) want it off. */
        { "RECOMP_ASYNC_FLIP",      "1" },
        /* D3D draws prebuilt index lists by JUMPing out of the ring and back.
         * The walk used to stop at each such JUMP and lose the list and the
         * rest of the segment after it, state included: shadow maps drawn as
         * 32-bit (flat-black bots), the post-sky depth reset with blending
         * off (black frames), the player's own character not drawn at all.
         * Followed now; RECOMP_BLEND_ZERO_ONE, the earlier patch for the
         * black frames, no longer fires and is left off. */
        { "RECOMP_PB_FOLLOW_JUMPS", "1" },
        /* RECOMP_B8_TARGETS (shadow-map fill quads drawn as 8-bit) is left
         * off: with the JUMPs followed it restored the back buffers as 8-bit
         * on another map. Some fill quads still arrive without their format. */
        /* Shadow maps: 256x256 8-bit targets drawn on the GPU and read back
         * there as luminance. The CPU rasteriser drawing them was half of
         * the game's CPU time; 76-112 fps in a match at a 120 Hz vblank
         * against 47-86 (2026-12-21). */
        { "RECOMP_GPU_8BIT",        "1" },
        { "RECOMP_FB_WINDOW",       "1" },
        { "RECOMP_PRESENT_ON_CLEAR","1" },
        /* Address space above RAM, tracked page by page. The engine's
         * allocator walks the address space with VirtualQuery for a free
         * 64 KB-aligned range and reserves there; without the tracker the
         * walk crawls 4 KB at a time, wraps at 4 GB and never ends. */
        { "RECOMP_EXT_VMA",         "1" },
    };
    size_t i;
    for (i = 0; i < sizeof defaults / sizeof defaults[0]; i++)
        if (!getenv(defaults[i][0]))
            _putenv_s(defaults[i][0], defaults[i][1]);

    /* The renderer: the GPU back end, Direct3D 11 unless [display]
     * renderer=vulkan (which falls back to Direct3D 11 itself if Vulkan won't
     * start), or the CPU with renderer=software. Direct3D 11 stays the default
     * until Vulkan is measured here: this game runs hundreds of visibility
     * tests a second, the case where Vulkan was slower in another port.
     * Settled here, before anything asks, because the back end is chosen
     * once. The ini is the one the window reads (fb_present.c): RECOMP_INI,
     * then the working directory, then beside the exe. STG_PB_BACKEND_SET
     * marks a value set here rather than by you: a copy started by "Restart
     * now" inherits it and must read the ini again. */
    if (getenv("STG_PB_BACKEND_SET")) {
        _putenv_s("RECOMP_PB_BACKEND", "");
        _putenv_s("STG_PB_BACKEND_SET", "");
    }
    if (!getenv("RECOMP_PB_BACKEND")) {
        char ini[MAX_PATH], val[32], *slash;
        const char *v = getenv("RECOMP_INI");
        DWORD a;
        ini[0] = 0;
        if (v && *v)
            snprintf(ini, sizeof ini, "%s", v);
        else {
            if (GetCurrentDirectoryA(sizeof ini, ini))
                strncat(ini, "\\swordstoagunfight2.ini", sizeof ini - strlen(ini) - 1);
            a = GetFileAttributesA(ini);
            if (a == INVALID_FILE_ATTRIBUTES || (a & FILE_ATTRIBUTE_DIRECTORY)) {
                GetModuleFileNameA(NULL, ini, MAX_PATH);
                if ((slash = strrchr(ini, '\\')) != NULL)
                    *slash = 0;
                strncat(ini, "\\swordstoagunfight2.ini", sizeof ini - strlen(ini) - 1);
            }
        }
        GetPrivateProfileStringA("display", "renderer", "gpu", val, sizeof val, ini);
        _putenv_s("RECOMP_PB_BACKEND", !_stricmp(val, "software") ? "cpu"
                                       : !_stricmp(val, "vulkan") ? "vulkan" : "d3d11");
        _putenv_s("STG_PB_BACKEND_SET", "1");

        /* [display] frame_rate: the game's frame rate, 60 (the console's)
         * or more, up to 240. It sets the guest vblank (RECOMP_VBLANK_HZ),
         * which D3D presents on, and recomp_manual.c lowers the game's
         * shortest frame step to match so it runs at the right speed. */
        /* frame_rate=display: the monitor's own refresh rate, with the
         * guest vblank locked to its real vertical blank
         * (RECOMP_VBLANK_SYNC), so each frame is shown for exactly one
         * refresh. A fixed rate the display does not divide judders. */
        if (!getenv("RECOMP_VBLANK_HZ")) {
            char fr[16];
            int fps;
            GetPrivateProfileStringA("display", "frame_rate", "60", fr, sizeof fr, ini);
            if (!_stricmp(fr, "display")) {
                DEVMODEA dm;
                memset(&dm, 0, sizeof dm);
                dm.dmSize = sizeof dm;
                fps = EnumDisplaySettingsA(NULL, ENUM_CURRENT_SETTINGS, &dm)
                      ? (int)dm.dmDisplayFrequency : 60;
                if (!getenv("RECOMP_VBLANK_SYNC"))
                    _putenv_s("RECOMP_VBLANK_SYNC", "1");
                fprintf(stderr, "[BOOT] frame rate: the display's, %d Hz\n", fps);
            } else {
                fps = atoi(fr);
            }
            if (fps >= 60 && fps <= 240 && fps != 60) {
                snprintf(val, sizeof val, "%d", fps);
                _putenv_s("RECOMP_VBLANK_HZ", val);
            }
        }
    }
}

/* The launcher: a title card with Play, Settings and Exit to Windows before
 * the game starts (xboxrecomp fb_present.c). Every start opens it, in
 * a developer build too, except a scripted run (watchdog or live pad set);
 * RECOMP_LAUNCHER=1 or 0 says otherwise. The renderer picked there replaces the ini's, unless you
 * set RECOMP_PB_BACKEND yourself. */
#ifndef STG_VERSION
#define STG_VERSION "dev"
#endif

/* Copy a folder's files and subfolders into another, leaving files already
 * there alone. Small trees only: the game's saves. */
static void stg_copy_tree(const char *from, const char *to)
{
    char pattern[MAX_PATH], src[MAX_PATH], dst[MAX_PATH];
    WIN32_FIND_DATAA fd;
    HANDLE h;

    CreateDirectoryA(to, NULL);
    snprintf(pattern, sizeof pattern, "%s\\*", from);
    h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return;
    do {
        if (!strcmp(fd.cFileName, ".") || !strcmp(fd.cFileName, ".."))
            continue;
        snprintf(src, sizeof src, "%s\\%s", from, fd.cFileName);
        snprintf(dst, sizeof dst, "%s\\%s", to, fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
            stg_copy_tree(src, dst);
        else
            CopyFileA(src, dst, TRUE);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static int stg_has_files(const char *dir)
{
    char pattern[MAX_PATH];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    int any = 0;
    snprintf(pattern, sizeof pattern, "%s\\*", dir);
    h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    do
        any = strcmp(fd.cFileName, ".") && strcmp(fd.cFileName, "..");
    while (!any && FindNextFileA(h, &fd));
    FindClose(h);
    return any;
}

/* Saves beside the game, never in a user-data folder: the game, the
 * settings and the saves move together. A "saves" folder next to the "game"
 * folder (beside the exe in a download, the checkout's root in a developer
 * build; beside the exe when the game was picked from elsewhere) holds the title's E:\UDATA and E:\TDATA (RECOMP_SAVE_DIR, which moves just
 * those); the Xbox's partition images (5 GB, sparse) and caches, which the
 * game rebuilds on its own, stay in old_dir on this machine. [game] saves in
 * swordstoagunfight2.ini names another folder (relative to the exe), and a
 * RECOMP_SAVE_DIR you set wins. Where the exe's folder can't be written
 * (Program Files), the saves stay in old_dir as before. Saves an earlier
 * version left in old_dir are copied over once. */
/* Mods: each folder in "mods" beside the game is laid over the game folder
 * (RECOMP_MODS, kernel_path.c), files there replacing the game's at the same
 * path -- mods\<name>\media\assets\audio\sellout.wma for that song.
 * Folders are taken in name order, the first holding a file winning; one
 * whose name starts with '_' is skipped, which turns a mod off. */
static void stg_mods_base(char *base, size_t n)   /* the folder "mods" is in */
{
    char *slash;
    GetModuleFileNameA(NULL, base, (DWORD)n);
    if ((slash = strrchr(base, '\\')) != NULL)
        *slash = 0;
    if (s_game_dir[0]) {
        char g[MAX_PATH];
        snprintf(g, sizeof g, "%s", s_game_dir);
        if ((slash = strrchr(g, '\\')) != NULL && !_stricmp(slash + 1, "game")) {
            *slash = 0;
            snprintf(base, n, "%s", g);
        }
    }
}

static void stg_mods(void)
{
    char base[MAX_PATH], pattern[MAX_PATH], list[2048];
    WIN32_FIND_DATAA fd;
    HANDLE h;

    if (getenv("RECOMP_MODS"))
        return;
    stg_mods_base(base, sizeof base);
    snprintf(pattern, sizeof pattern, "%s\\mods\\*", base);
    list[0] = 0;
    h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return;
    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || fd.cFileName[0] == '.'
                || fd.cFileName[0] == '_')
            continue;
        if (strlen(list) + strlen(base) + strlen(fd.cFileName) + 8 >= sizeof list)
            break;
        if (list[0])
            strcat(list, ";");
        strcat(list, base);
        strcat(list, "\\mods\\");
        strcat(list, fd.cFileName);
        fprintf(stderr, "[BOOT] mod: %s\n", fd.cFileName);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    if (list[0])
        _putenv_s("RECOMP_MODS", list);
}

/* The Gameplay tab (the toolkit's game_options.h). */
#include "game_options.h"
int recomp_dispatch_init(void);   /* generated recomp_dispatch.c */
static const char *const s_bot_names[] = {
    "Game's own", "None", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15"
};
#define STG_BOT_CHOICES (int)(sizeof s_bot_names / sizeof s_bot_names[0])
/* before "Bots" there was "Fighters", you included; its choices */
static const int s_fighter_counts[] = { 0, 4, 6, 8, 10, 12, 14, 16 };
enum { STG_OPT_BOTS, STG_OPT_UC1, STG_OPT_COUNT };
static XboxGameOption s_stg_opts[STG_OPT_COUNT] = {
    { "bots", "Bots", "Matches",
      "How many bots play against or beside you, in every arena. A change during a "
      "match adds or removes them at once; new matches follow it when their rules "
      "leave Bots on Auto. The ladder and Survival keep their own opponents. "
      "Back to Game's own takes effect when the game starts.",
      s_bot_names, STG_BOT_CHOICES, NULL, 0, 0 },
    /* (last, and left out of a build that came without uc1_maps.exe) */
    { NULL, "Add Unreal Championship maps", "Extra maps (beta)",
      "If you also own the first Unreal Championship (Xbox, 2002), this rebuilds 29 of "
      "its maps for this game, with bots, from your disc image or files. It takes a few "
      "minutes and about 5 GB of free space while it works; the maps take 600 MB. "
      "They join the map lists, under Classic too. Beta: some of the scenery still differs.",
      NULL, 0, stg_uc1_option, 0, 0 },
};

void stg_set_bots(int n);               /* script_log.c */
static void stg_option_changed(int opt, int value)
{
    if (opt == STG_OPT_BOTS)
        stg_set_bots(value - 1);
}

/* The settings file the window reads (fb_present.c): RECOMP_INI, then the
 * working directory, then beside the exe. */
static void stg_ini_path(char *ini, size_t n)
{
    const char *v = getenv("RECOMP_INI");
    char *slash;
    DWORD a;
    if (v && *v) {
        snprintf(ini, n, "%s", v);
        return;
    }
    ini[0] = 0;
    if (GetCurrentDirectoryA((DWORD)n, ini))
        strncat(ini, "\\swordstoagunfight2.ini", n - strlen(ini) - 1);
    a = GetFileAttributesA(ini);
    if (a == INVALID_FILE_ATTRIBUTES || (a & FILE_ATTRIBUTE_DIRECTORY)) {
        GetModuleFileNameA(NULL, ini, (DWORD)n);
        if ((slash = strrchr(ini, '\\')) != NULL)
            *slash = 0;
        strncat(ini, "\\swordstoagunfight2.ini", n - strlen(ini) - 1);
    }
}

/* The file the game would read: the first mod's that has one, else the
 * game's (sub is "System\\Gametypes.ini"). */
static void stg_overlay_file(const char *sub, char *src, size_t n)
{
    const char *m = getenv("RECOMP_MODS");
    snprintf(src, n, "%s\\%s", s_game_dir, sub);
    while (m && *m) {
        const char *end = strchr(m, ';');
        int len = end ? (int)(end - m) : (int)strlen(m);
        char p[MAX_PATH];
        DWORD a;
        snprintf(p, sizeof p, "%.*s\\%s", len, m, sub);
        a = GetFileAttributesA(p);
        if (len && a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY)) {
            snprintf(src, n, "%s", p);
            return;
        }
        m = end ? end + 1 : NULL;
    }
}

/* Maps a mod adds: each XboxMaps\<map>.unr the game has no map of that name
 * for gets its own line in the menus' lists, beside the game's arenas. The
 * lists are two settings files, so copies of yours are written with the maps
 * added -- Maplists.ini's full list and Classic Unreal Maps list of every game
 * type that plays that kind of map (the menus' tabs are a fixed set, so a new
 * list would not show); Gametypes.ini's player counts --
 * into the cache folder and laid over the game. The counts come from
 * [Arena] RecommendedPlayers and MaxPlayers in the map's own
 * System\Localization\int\<map>.int, which also holds the title and
 * description the menus show. recomp_manual.c tells the game the files exist. */
#define STG_MAX_MAPS 64
static struct { char name[64]; int rec, max; } s_new_maps[STG_MAX_MAPS];
static int s_new_map_count;

static void stg_find_maps(void)
{
    const char *m = getenv("RECOMP_MODS");
    while (m && *m) {
        const char *end = strchr(m, ';');
        int len = end ? (int)(end - m) : (int)strlen(m), i;
        char p[MAX_PATH], *dot;
        WIN32_FIND_DATAA fd;
        HANDLE h;
        snprintf(p, sizeof p, "%.*s\\XboxMaps\\*.unr", len, m);
        h = len ? FindFirstFileA(p, &fd) : INVALID_HANDLE_VALUE;
        if (h != INVALID_HANDLE_VALUE) {
            do {
                if ((dot = strrchr(fd.cFileName, '.')) == NULL || dot - fd.cFileName > 60
                        || !strchr(fd.cFileName, '-') || s_new_map_count >= STG_MAX_MAPS)
                    continue;
                *dot = 0;
                snprintf(p, sizeof p, "%s\\XboxMaps\\%s.LIN", s_game_dir, fd.cFileName);
                if (GetFileAttributesA(p) != INVALID_FILE_ATTRIBUTES)
                    continue;                          /* stands in for the game's own */
                for (i = 0; i < s_new_map_count; i++)
                    if (!_stricmp(s_new_maps[i].name, fd.cFileName))
                        break;
                if (i < s_new_map_count)
                    continue;
                snprintf(s_new_maps[i].name, sizeof s_new_maps[i].name, "%s", fd.cFileName);
                snprintf(p, sizeof p, "%.*s\\System\\Localization\\int\\%s.int", len, m, fd.cFileName);
                s_new_maps[i].rec = (int)GetPrivateProfileIntA("Arena", "RecommendedPlayers", 4, p);
                s_new_maps[i].max = (int)GetPrivateProfileIntA("Arena", "MaxPlayers", 8, p);
                s_new_map_count++;
                fprintf(stderr, "[BOOT] new arena: %s\n", fd.cFileName);
            } while (FindNextFileA(h, &fd));
            FindClose(h);
        }
        m = end ? end + 1 : NULL;
    }
}

/* Is map i of the kind this line names (both start "DM-", say)? */
static int stg_same_kind(int i, const char *mapname)
{
    size_t k = strcspn(s_new_maps[i].name, "-") + 1;
    return !_strnicmp(s_new_maps[i].name, mapname, k);
}

/* Copy one of the two files, adding the maps after the last map line of each
 * section that takes them. */
static int stg_add_maps(const char *src, const char *out, int maplists)
{
    static const char level[] = "LevelData=(Name=\"", maps[] = "Maps=";
    const char *key = maplists ? maps : level;
    size_t klen = strlen(key);
    char line[1024], section[64] = "", kind[64] = "";
    FILE *in = NULL, *fo = NULL;
    int i, got;

    if (fopen_s(&in, src, "rb") || !in)
        return 0;
    if (fopen_s(&fo, out, "wb") || !fo) {
        fclose(in);
        return 0;
    }
    do {
        got = fgets(line, sizeof line, in) != NULL;
        if (kind[0] && (!got || _strnicmp(line, key, klen))) {
            /* the run of map lines just ended */
            size_t sl = strlen(section);
            int takes = !maplists || (sl > 5 && !_stricmp(section + sl - 5, "_Full"))
                || (sl > 9 && !_stricmp(section + sl - 9, "_Classics"));
            for (i = 0; takes && i < s_new_map_count; i++) {
                if (!stg_same_kind(i, kind))
                    continue;
                if (!maplists)
                    fprintf(fo, "LevelData=(Name=\"%s\",RecommendedPlayers=%d,MaxPlayers=%d)\r\n",
                            s_new_maps[i].name, s_new_maps[i].rec, s_new_maps[i].max);
                else
                    fprintf(fo, "Maps=%s\r\n", s_new_maps[i].name);
            }
            kind[0] = 0;
        }
        if (!got)
            break;
        if (line[0] == '[')
            snprintf(section, sizeof section, "%.*s", (int)strcspn(line + 1, "]"), line + 1);
        if (!_strnicmp(line, key, klen))
            snprintf(kind, sizeof kind, "%s", line + klen);
        fputs(line, fo);
        if (!strchr(line, '\n'))
            fputs("\r\n", fo);
    } while (got);
    fclose(in);
    fclose(fo);
    return 1;
}

static void stg_maps(const char *cache_dir)
{
    static const char *const files[] = { "System\\Maplists.ini", "System\\Gametypes.ini" };
    const char *mods = getenv("RECOMP_MODS");
    char dir[MAX_PATH], src[MAX_PATH], out[MAX_PATH], list[2300];
    int i;

    if (!mods || !*mods || !cache_dir || !s_game_dir[0])
        return;
    stg_find_maps();
    if (!s_new_map_count)
        return;
    snprintf(dir, sizeof dir, "%s\\maplists", cache_dir);
    CreateDirectoryA(cache_dir, NULL);
    CreateDirectoryA(dir, NULL);
    snprintf(out, sizeof out, "%s\\System", dir);
    CreateDirectoryA(out, NULL);
    for (i = 0; i < 2; i++) {
        stg_overlay_file(files[i], src, sizeof src);
        snprintf(out, sizeof out, "%s\\%s", dir, files[i]);
        if (!stg_add_maps(src, out, i == 0)) {
            fprintf(stderr, "[BOOT] maps: could not copy %s; the new arenas are not listed\n", src);
            return;
        }
    }
    snprintf(list, sizeof list, "%s;%s", dir, mods);
    _putenv_s("RECOMP_MODS", list);
}

/* Fighters per match, you and the bots together: one more than Settings >
 * Gameplay > Bots ([gameplay] bots, 1 for none), or any number from 1 to 16
 * in [game] fighters or STG_FIGHTERS, which win. This is a match's count from
 * its start; script_log.c changes it while one runs. With the rules' Bots
 * left on Auto the game fills each arena up to that arena's
 * RecommendedPlayers in System\Gametypes.ini (2 to 6 for most). So a copy of
 * your own Gametypes.ini -- a mod's, if one replaces it -- is written with
 * every arena's RecommendedPlayers set to the number and MaxPlayers raised to
 * it where lower, into the cache folder, and laid over the game first
 * (RECOMP_MODS). Nothing of the game's is changed; 0 or no setting leaves the
 * game's own numbers. 16 was tested: the lobby lists eight, the rest join as
 * the match starts. */
static void stg_fighters(const char *cache_dir)
{
    char ini[MAX_PATH], val[16], src[MAX_PATH], dir[MAX_PATH], out[MAX_PATH];
    const char *env = getenv("STG_FIGHTERS"), *mods = getenv("RECOMP_MODS");
    FILE *in, *fo;
    char line[1024];
    int n, lines = 0;

    stg_ini_path(ini, sizeof ini);
    if (env && *env)
        n = atoi(env);
    else {
        GetPrivateProfileStringA("game", "fighters", "0", val, sizeof val, ini);
        n = atoi(val);
        if (n <= 0) {
            int k = (int)GetPrivateProfileIntA("gameplay", "bots", s_stg_opts[STG_OPT_BOTS].def, ini);
            n = k > 0 && k < STG_BOT_CHOICES ? k : 0;
        }
    }
    if (n <= 0 || !cache_dir || !s_game_dir[0])
        return;
    if (n > 16) n = 16;

    stg_overlay_file("System\\Gametypes.ini", src, sizeof src);
    snprintf(dir, sizeof dir, "%s\\fighters", cache_dir);
    CreateDirectoryA(cache_dir, NULL);
    CreateDirectoryA(dir, NULL);
    snprintf(out, sizeof out, "%s\\System", dir);
    CreateDirectoryA(out, NULL);
    snprintf(out, sizeof out, "%s\\System\\Gametypes.ini", dir);
    if (fopen_s(&in, src, "rb") || !in) {
        fprintf(stderr, "[BOOT] fighters: could not read %s\n", src);
        return;
    }
    if (fopen_s(&fo, out, "wb") || !fo) {
        fclose(in);
        fprintf(stderr, "[BOOT] fighters: could not write %s\n", out);
        return;
    }
    while (fgets(line, sizeof line, in)) {
        char *rec = strstr(line, "RecommendedPlayers="), *max = strstr(line, "MaxPlayers=");
        if (!_strnicmp(line, "LevelData=(", 11) && rec) {
            char fixed[1024];
            int m = max ? atoi(max + 11) : n;
            char *after_rec = rec + 19, *after_max = max ? max + 11 : NULL;
            while (*after_rec >= '0' && *after_rec <= '9') after_rec++;
            if (after_max)
                while (*after_max >= '0' && *after_max <= '9') after_max++;
            if (max && max > rec) {
                snprintf(fixed, sizeof fixed, "%.*s%d%.*s%d%s", (int)(rec + 19 - line), line, n,
                         (int)(max + 11 - after_rec), after_rec, m > n ? m : n, after_max);
            } else {
                snprintf(fixed, sizeof fixed, "%.*s%d%s", (int)(rec + 19 - line), line, n, after_rec);
            }
            fputs(fixed, fo);
            lines++;
        } else {
            fputs(line, fo);
        }
    }
    fclose(in);
    fclose(fo);
    {
        char list[2048];
        snprintf(list, sizeof list, "%s%s%s", dir, mods && *mods ? ";" : "", mods ? mods : "");
        _putenv_s("RECOMP_MODS", list);
    }
    fprintf(stderr, "[BOOT] fighters: %d per match (%d arenas)\n", n, lines);
}

static void stg_portable_saves(const char *old_dir)
{
    char exe_dir[MAX_PATH], ini[MAX_PATH], want[MAX_PATH], dir[MAX_PATH];
    char probe[MAX_PATH], from[MAX_PATH], to[MAX_PATH], *slash;
    static const char *const subs[] = { "UDATA", "TDATA" };
    char base[MAX_PATH];
    HANDLE f;
    size_t i;

    if (getenv("RECOMP_SAVE_DIR") && *getenv("RECOMP_SAVE_DIR"))
        return;
    GetModuleFileNameA(NULL, exe_dir, MAX_PATH);
    if ((slash = strrchr(exe_dir, '\\')) != NULL)
        *slash = 0;
    snprintf(ini, sizeof ini, "%s\\swordstoagunfight2.ini", exe_dir);
    /* The folder that holds "game", else the exe's. */
    snprintf(base, sizeof base, "%s", exe_dir);
    if (s_game_dir[0]) {
        char g[MAX_PATH];
        snprintf(g, sizeof g, "%s", s_game_dir);
        if ((slash = strrchr(g, '\\')) != NULL && !_stricmp(slash + 1, "game")) {
            *slash = 0;
            snprintf(base, sizeof base, "%s", g);
        }
    }
    GetPrivateProfileStringA("game", "saves", "saves", want, sizeof want, ini);
    if (want[0] == '\\' || (want[0] && want[1] == ':'))
        snprintf(dir, sizeof dir, "%s", want);
    else
        snprintf(dir, sizeof dir, "%s\\%s", base, want);

    /* Writable? Make it and drop a file in it. */
    CreateDirectoryA(dir, NULL);
    snprintf(probe, sizeof probe, "%s\\.write-test", dir);
    f = CreateFileA(probe, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS,
                    FILE_ATTRIBUTE_TEMPORARY | FILE_FLAG_DELETE_ON_CLOSE, NULL);
    if (f == INVALID_HANDLE_VALUE) {
        fprintf(stderr, "[BOOT] saves: %s is not writable; keeping them in %s\n",
                dir, old_dir ? old_dir : "the default folder");
        return;
    }
    CloseHandle(f);

    for (i = 0; old_dir && i < sizeof subs / sizeof subs[0]; i++) {
        snprintf(from, sizeof from, "%s\\%s", old_dir, subs[i]);
        snprintf(to, sizeof to, "%s\\%s", dir, subs[i]);
        if (stg_has_files(from) && !stg_has_files(to)) {
            stg_copy_tree(from, to);
            fprintf(stderr, "[BOOT] saves: copied %s to %s\n", from, to);
        }
    }
    _putenv_s("RECOMP_SAVE_DIR", dir);
    fprintf(stderr, "[BOOT] saves: %s\n", dir);
}

extern void xbox_LauncherRun(const char *version);
extern void xbox_LauncherVersion(const char *version);
extern int xbox_FramebufferWindowGpu(void);

static void stg_launcher(void)
{
    const char *v = getenv("RECOMP_LAUNCHER");
    int on = v ? strcmp(v, "0") != 0 : !getenv("RECOMP_WATCHDOG_SECS") && !getenv("RECOMP_PAD_LIVE");
    xbox_LauncherVersion(STG_VERSION);    /* the About page, with or without the title card */
    if (!on)
        return;
    {
        char exe[MAX_PATH], mods[MAX_PATH], *slash;
        GetModuleFileNameA(NULL, exe, MAX_PATH);
        if ((slash = strrchr(exe, '\\')) != NULL)
            *slash = 0;
        stg_mods_base(mods, sizeof mods);
        strncat(mods, "\\mods", sizeof mods - strlen(mods) - 1);
        stg_uc1_card(exe, s_game_dir, mods);
    }
    xbox_LauncherRun(STG_VERSION);
    stg_uc1_play();
    if (getenv("STG_PB_BACKEND_SET")) {
        int gpu = xbox_FramebufferWindowGpu();      /* 0 software, 1 D3D11, 2 Vulkan */
        _putenv_s("RECOMP_PB_BACKEND", gpu == 2 ? "vulkan" : gpu ? "d3d11" : "cpu");
    }
}

/* ── Forward declarations ──────────────────────────────────── */

static BOOL load_xbe(const char *path, void **out_data, size_t *out_size);

/* Recompiled entry point (generated by recomp pipeline) */
extern void xbe_entry_point(void);

/* ── VEH crash handler ─────────────────────────────────────── */

/*
 * Vectored Exception Handler for crash diagnostics.
 *
 * When the recompiled game hits an access violation, this handler prints
 * the faulting address, all Xbox register values, and a native stack trace.
 * This is your primary debugging tool during bring-up.
 *
 * Customize this for your game:
 *   - Add game-specific address checks (GPU register probes, etc.)
 *   - Add dumps of game-specific globals (heap handles, state flags)
 *   - Add SEH simulation if your game uses __try/__except
 */
/* Name the guest function a fault happened in, and recover the call chain.
 *
 * Recompiled code faults as ordinary native code, so the exception record
 * carries a host RIP and nothing else -- there is no guest program counter to
 * report, and the host address changes every build. Two things recover the
 * guest view:
 *
 *   - every generated function is a real symbol in the image (sub_005A03C0
 *     and so on), so the linker's PDB already maps host address back to guest
 *     function. dbghelp turns an anonymous RIP into that name.
 *
 *   - every lifted call pushes its guest return address onto the guest stack
 *     before jumping, so the stack still holds the chain. Scanning up from esp
 *     for values inside the code sections recovers it.
 *
 * ponytail: the stack scan is a scan, not a frame walk -- these are FPO frames
 * with no reliable ebp chain, so there is nothing to walk. It over-reports,
 * since addresses from returned-from calls linger below esp, but naming the
 * guest function is the whole question at a fault.
 *
 * Requires linking dbghelp and keeping the .pdb beside the .exe.
 */
static void print_guest_context(void *rip)
{
    /* SYMBOL_INFO is variable-length: the name is written past the struct, so
     * it must be over-allocated with MaxNameLen set to the slack. */
    char buf[sizeof(SYMBOL_INFO) + 256];
    SYMBOL_INFO *sym = (SYMBOL_INFO *)buf;
    DWORD64 disp = 0;

    memset(buf, 0, sizeof(buf));
    sym->SizeOfStruct = sizeof(SYMBOL_INFO);
    sym->MaxNameLen = 255;
    if (SymFromAddr(GetCurrentProcess(), (DWORD64)(uintptr_t)rip, &disp, sym))
        fprintf(stderr, "  in %s+0x%llX\n",
                sym->Name, (unsigned long long)disp);

    if (g_xbox_mem_offset && g_esp) {
        const uint32_t *sp =
            (const uint32_t *)((uintptr_t)g_xbox_mem_offset + g_esp);
        int shown = 0, i;
        fprintf(stderr, "  guest stack (return addresses, innermost first):\n");
        for (i = 0; i < 256 && shown < 24; i++) {
            uint32_t v = sp[i];
            if (v > g_xbox_code_lo && v < g_xbox_code_hi) {
                fprintf(stderr, "    [esp+%-4d] 0x%08X\n", i * 4, v);
                shown++;
            }
        }
        /* When the frame is gone, say so, and fall back on what is left.
         *
         * A fault inside a block copy leaves no return address in range: the
         * copy is a host memmove and its caller's frame is further up than
         * this reaches. Worse, a copy that ran past its buffer overwrites the
         * stack itself, so the list comes out empty exactly when it is most
         * needed -- and an empty list under a promising heading reads like
         * "nothing to see" rather than "the evidence is destroyed". */
        if (!shown)
            fprintf(stderr, "    (no return addresses in range)\n");

        /* Everything below only pays for itself when the scan came back
         * empty. A crash where the chain was recovered already says what
         * happened, and burying that under another twenty lines makes the
         * common report worse to read. */
        if (!shown) {
            uint32_t k;

            /* The indirect-call history, which the stack cannot overwrite.
             * recomp_manual.c prints this too, but only from
             * recomp_icall_fail_log -- a page fault inside a block copy
             * never reaches that path, and this is the same information by
             * the route the fault actually took.
             *
             * Declared here rather than included: main.c does not pull in
             * recomp_types.h, and recomp_manual.c spells it the same way. */
            extern volatile uint32_t g_icall_trace[16];
            extern volatile uint32_t g_icall_trace_idx;

            fprintf(stderr, "  recent ICALL targets:");
            for (k = 0; k < 16; k++)
                fprintf(stderr, " %08X",
                        g_icall_trace[(g_icall_trace_idx + k) & 15]);
            fprintf(stderr, "\n");

            /* The frame unfiltered. The pointers and lengths handed to
             * whatever faulted live here and look nothing like code, so the
             * filter above drops exactly what is wanted. On the crash this
             * was written for, one of these words was the end of the mapped
             * RAM mirror -- which is what identified the fault as a copy
             * running off its buffer rather than a stray pointer. */
            for (i = 0; i < 20; i++)
                fprintf(stderr, "    raw[esp+%-4d] 0x%08X\n", i * 4, sp[i]);
        }
    }
}

/* The emulated APU.
 *
 * Two entry points that had no callers anywhere in the tree. apu_mmio_hook.c
 * documents apu_hook_handle_mmio as "called from VEH in main.c" and no main.c
 * called it; apu_decode_and_handle's first line is `if (!g_apu_state) return
 * false` and nothing assigned g_apu_state. So with RECOMP_AC97_READY set the
 * APU's registers were unmapped to be trapped, and every trap was then
 * declined and surfaced as an access violation on the first register
 * DirectSound touched.
 *
 * Declared rather than included so this does not depend on src/apu being on
 * the include path. */
typedef struct MCPXAPUState MCPXAPUState;
extern MCPXAPUState *mcpx_apu_init_standalone(uint8_t *ram_ptr);
extern MCPXAPUState *g_apu_state;

static LONG CALLBACK veh_handler(PEXCEPTION_POINTERS ep)
{
    if (ep->ExceptionRecord->ExceptionCode == EXCEPTION_ACCESS_VIOLATION) {
        uintptr_t fault_addr = ep->ExceptionRecord->ExceptionInformation[1];

        /*
         * GPU register probe at 0xFD000000 range.
         * Some games probe NV2A registers directly. On real hardware this
         * returns GPU state; here we just skip the instruction.
         * TODO: Implement mini x86-64 decoder for instruction skipping,
         * or connect to the xbox_nv2a library for proper handling.
         */
        if (fault_addr >= 0xFD000000 && fault_addr < 0xFE000000) {
            return EXCEPTION_CONTINUE_SEARCH;
        }

        /* Trapped hardware registers (APU, USB OHCI) -> their models,
         * through the toolkit's dispatcher (v0.14). "Handled" means the
         * access was decoded and the instruction stepped over, so
         * execution resumes instead of unwinding. */
        if (xbox_VehMmioFault(ep))
            return EXCEPTION_CONTINUE_EXECUTION;

        fprintf(stderr, "[CRASH] Access violation at RIP=0x%llX, fault addr=0x%llX (%s)\n",
            (unsigned long long)ep->ContextRecord->Rip,
            (unsigned long long)fault_addr,
            ep->ExceptionRecord->ExceptionInformation[0] ? "write" : "read");
        fprintf(stderr, "  Xbox regs: eax=0x%08X ecx=0x%08X edx=0x%08X esp=0x%08X\n",
            g_eax, g_ecx, g_edx, g_esp);
        fprintf(stderr, "  Xbox regs: ebx=0x%08X esi=0x%08X edi=0x%08X\n",
            g_ebx, g_esi, g_edi);
        fprintf(stderr, "  Xbox VA of fault: 0x%08X\n",
            (uint32_t)(fault_addr - (uintptr_t)g_xbox_mem_offset));
        {                                               /* [cr3] for sym.py */
            uintptr_t base = (uintptr_t)GetModuleHandleA(NULL);
            fprintf(stderr, "  image base 0x%llX, rip rva 0x%llX\n",
                    (unsigned long long)base,
                    (unsigned long long)(ep->ContextRecord->Rip - base));
            fflush(stderr);
        }
        print_guest_context((void *)ep->ContextRecord->Rip);
        /*
         * TODO: Add game-specific diagnostics here. Examples:
         *
         * Dump CRT heap handle:
         *   uint32_t heap = *(uint32_t *)((uint8_t *)g_xbox_mem_offset + HEAP_HANDLE_VA);
         *   fprintf(stderr, "  CRT heap handle: 0x%08X\n", heap);
         *
         * Dump game state:
         *   uint32_t state = *(uint32_t *)((uint8_t *)g_xbox_mem_offset + GAME_STATE_VA);
         *   fprintf(stderr, "  Game state: %u\n", state);
         */

        /* Print native stack return addresses for debugging. The exe loads
         * wherever ASLR puts it, so test against the real image range and
         * print RVAs ("rip rva" so sym.py < log resolves them too). [cr3] */
        {
            uintptr_t *sp = (uintptr_t *)ep->ContextRecord->Rsp;
            uintptr_t base = (uintptr_t)GetModuleHandleA(NULL);
            IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(base +
                                   ((IMAGE_DOS_HEADER *)base)->e_lfanew);
            uintptr_t end = base + nt->OptionalHeader.SizeOfImage;
            int shown = 0;
            fprintf(stderr, "  Native stack (first 8 return addrs):\n");
            for (int i = 0; i < 256 && shown < 8; i++) {
                if (sp[i] >= base && sp[i] < end) {
                    fprintf(stderr, "    [%d] rip rva 0x%llX\n", i,
                            (unsigned long long)(sp[i] - base));
                    shown++;
                }
            }
        }
        fflush(stderr);
    }

    return EXCEPTION_CONTINUE_SEARCH;
}

/* ── WinMain ───────────────────────────────────────────────── */

/* Each start keeps the last play's xbox_kernel.log as logs\xbox_kernel.1.log,
 * up to 20 plays back, so a log for a bug report isn't lost to the next
 * start. Run before xbox_kernel_init, which opens the log afresh. And while
 * the game runs, Windows mustn't blank the screen or sleep: pad-only play
 * and long movies send no input it counts. (Both ideas from ClydeyEXE's
 * uc2-recomp, MIT; written here.) */
static void port_session_start(void)
{
    char from[64], to[64];
    int i;
    if (GetFileAttributesA("xbox_kernel.log") != INVALID_FILE_ATTRIBUTES) {
        CreateDirectoryA("logs", NULL);
        DeleteFileA("logs\\xbox_kernel.20.log");
        for (i = 19; i >= 1; i--) {
            snprintf(from, sizeof from, "logs\\xbox_kernel.%d.log", i);
            snprintf(to, sizeof to, "logs\\xbox_kernel.%d.log", i + 1);
            MoveFileA(from, to);
        }
        MoveFileA("xbox_kernel.log", "logs\\xbox_kernel.1.log");
    }
    SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED);
}

int WINAPI WinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance,
                   LPSTR lpCmdLine, int nCmdShow)
{
    void *xbe_data = NULL;
    size_t xbe_size = 0;

    (void)hInstance;
    (void)hPrevInstance;
    (void)lpCmdLine;
    (void)nCmdShow;

    /* Unbuffered output for immediate visibility during debugging */
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    printf("=== " STG_APP " ===\n");
    printf("Loading XBE...\n");

    /* Install VEH handler (first handler in chain) */
    /* Load symbols up front rather than from inside the handler: at fault
     * time the process is already in a bad way, and SymInitialize
     * allocates. Failure is not fatal -- the handler prints no name. */
    SymSetOptions(SYMOPT_DEFERRED_LOADS | SYMOPT_UNDNAME);
    SymInitialize(GetCurrentProcess(), NULL, TRUE);
    AddVectoredExceptionHandler(1, veh_handler);

    /* Step 1: Load XBE */
    stg_default_env();
    {   /* an ini from before "Bots": its "Fighters", less you */
        char ini[MAX_PATH];
        int k;
        stg_ini_path(ini, sizeof ini);
        k = (int)GetPrivateProfileIntA("gameplay", "fighters", 0, ini);
        if (k > 0 && k < (int)(sizeof s_fighter_counts / sizeof s_fighter_counts[0]))
            s_stg_opts[STG_OPT_BOTS].def = s_fighter_counts[k];
    }
    {
        char exe[MAX_PATH], *slash;
        GetModuleFileNameA(NULL, exe, MAX_PATH);
        if ((slash = strrchr(exe, '\\')) != NULL)
            *slash = 0;
        xbox_FramebufferSetGameOptions(s_stg_opts, stg_uc1_available(exe) ? STG_OPT_COUNT : STG_OPT_UC1,
                                       stg_option_changed);
    }
    {
        /* A downloaded build has no game yet. A disc image, default.xbe or
         * the game's folder dropped onto the exe is set up first; with no
         * game found, the player is asked for one (game_import.c). */
        char exe_dir[MAX_PATH], dir[MAX_PATH], arg[MAX_PATH], *slash;
        DWORD attr = INVALID_FILE_ATTRIBUTES;
        int found = 0;
        arg[0] = 0;
        if (__argc > 1) {
            snprintf(arg, sizeof arg, "%s", __argv[1]);
            attr = GetFileAttributesA(arg);
            fprintf(stderr, "[BOOT] opened with %s%s\n", arg,
                    attr == INVALID_FILE_ATTRIBUTES ? " (not found)" : "");
        }
        /* A folder: its default.xbe, used in place like a chosen one. */
        if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) {
            strncat(arg, "\\default.xbe", sizeof arg - strlen(arg) - 1);
            attr = GetFileAttributesA(arg);
        }
        GetModuleFileNameA(NULL, exe_dir, MAX_PATH);
        if ((slash = strrchr(exe_dir, '\\')) != NULL)
            *slash = 0;
        if (attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY)
            && stg_game_import(exe_dir, arg, dir, sizeof dir))
            found = stg_try_game_dir(dir);
        if (!found && !stg_find_game_dir()
            && stg_game_import(exe_dir, NULL, dir, sizeof dir))
            stg_try_game_dir(dir);
    }
    if (!s_game_dir[0]) {
        MessageBoxA(NULL, "Could not find the game files.\n\n"
                    STG_APP " needs your own copy of the game it was made for (original "
                    "Xbox, USA/Europe release). Put its files (default.xbe and "
                    "its media folder) in a folder named 'game' next to this program, "
                    "or set RECOMP_GAME_DIR.",
                    STG_APP, MB_ICONERROR);
        return 1;
    }
    fprintf(stderr, "[BOOT] game files: %s\n", s_game_dir);
    if (!load_xbe(YOUR_GAME_XBE_PATH, &xbe_data, &xbe_size)) {
        MessageBoxA(NULL, "Failed to load default.xbe from the game folder.",
                    STG_APP, MB_ICONERROR);
        return 1;
    }
    printf("XBE loaded: %zu bytes\n", xbe_size);
    {
        char found[41], msg[768];
        if (!stg_game_check(xbe_data, xbe_size, found)) {
            snprintf(msg, sizeof msg,
                     "This is not the supported game release.\n\n"
                     STG_APP " runs only on your own copy of the game it was made "
                     "for: original Xbox, USA/Europe release, "
                     "version 1. No game files are included with it.\n\n"
                     "Found:    %s\nExpected: %s\n\nGame folder: %s",
                     found[0] ? found : "(could not be read)", STG_XBE_SHA1, s_game_dir);
            MessageBoxA(NULL, msg, STG_APP, MB_ICONERROR);
            free(xbe_data);
            return 1;
        }
    }
    stg_launcher();

    /* Step 2: Initialize Xbox memory layout */
    printf("Initializing Xbox memory layout...\n");
    if (!xbox_MemoryLayoutInit(xbe_data, xbe_size)) {
        MessageBoxA(NULL, "Failed to initialize Xbox memory layout.\n"
                    "The required virtual address range may be unavailable.",
                    "Recomp", MB_ICONERROR);
        free(xbe_data);
        return 1;
    }

    g_xbox_mem_offset = xbox_GetMemoryOffset();
    printf("Xbox memory mapped. Offset: 0x%llX\n", (unsigned long long)g_xbox_mem_offset);

    /* Bring up the emulated APU.
     *
     * Gated on the same variable that unmaps its registers, because the two
     * halves are useless apart: a trap with no model declines every access,
     * and a model nothing traps into never sees a register. The APU walks
     * Xbox physical RAM to find voice buffers, so it gets the guest RAM
     * base. */
    if (getenv("RECOMP_AC97_READY")) {
        g_apu_state = mcpx_apu_init_standalone((uint8_t *)xbox_GetMemoryBase());
        fprintf(stderr, "[BOOT] emulated APU %s\n",
                g_apu_state ? "up" : "FAILED to initialise");
    }

    /* Step 3: Initialize Xbox kernel */
    printf("Initializing Xbox kernel replacement...\n");
    port_session_start();
    xbox_kernel_init();

    /* Step 4: Set game directory for file I/O path translation */
    {
        extern void xbox_path_init(const char *game_dir, const char *save_dir);
        const char *save_dir = NULL;
        /* The Xbox's partition images and caches (5 GB sparse, rebuilt by
         * the game on its own) under the game's own name, not the toolkit's
         * shared %LOCALAPPDATA%\xboxrecomp; the saves themselves beside the
         * game (stg_portable_saves), in every build. */
        static char cache_root[MAX_PATH];
        const char *local = getenv("LOCALAPPDATA");
        if (local && *local) {
            snprintf(cache_root, sizeof cache_root, "%s\\" STG_APP, local);
            save_dir = cache_root;
        }
        stg_portable_saves(save_dir);
        stg_mods();
        stg_maps(save_dir);
        stg_fighters(save_dir);
        xbox_path_init(YOUR_GAME_DIR, save_dir);
    }

    /* Step 5: Initialize kernel bridge (thunk table in Xbox memory) */
    printf("Initializing kernel bridge...\n");
    xbox_kernel_bridge_init();
	{
        extern void xbox_OhciInit(void);
        xbox_OhciInit();   /* no-op unless RECOMP_USB is set */
    }

    /* Step 6: Initialize stack */
    g_esp = XBOX_STACK_TOP;

    /*
     * TODO: Pre-initialize CRT globals if needed.
     *
     * Many Xbox games use the MSVC CRT. The CRT's __heap_init sets up a
     * heap descriptor at a game-specific address. You may need to
     * pre-initialize __active_heap to avoid small-block heap issues:
     *
     *   uint32_t *active_heap = (uint32_t *)((uint8_t *)g_xbox_mem_offset + ACTIVE_HEAP_VA);
     *   *active_heap = 1;  // 1 = system heap (HeapAlloc), avoids SBH init
     *
     * Find ACTIVE_HEAP_VA by searching the disassembly for __heap_init
     * or by looking for the CRT's __active_heap global in the data section.
     */

    printf("\n=== Initialization complete ===\n");
    printf("Entry point: 0x%08X\n", YOUR_GAME_ENTRY_POINT);
    printf("ESP: 0x%08X\n", g_esp);

    /* Build the flat dispatch table before the guest runs.
     *
     * Without this recomp_lookup falls back to a binary search over the
     * whole function table -- roughly log2(n) branches on *every*
     * indirect call, which for a 45,000-function C++ title is about 16
     * every time the game goes through a vtable. Half-Life 2 spent most
     * of its static initialisation inside recomp_lookup for exactly this
     * reason, and it read as a hang.
     *
     * Optional by design: if the allocation fails the search still works,
     * so a failure is worth one line and not a fatal error. */
    if (!recomp_dispatch_init())
        fprintf(stderr, "[BOOT] flat dispatch unavailable; "
                        "indirect calls will use the binary search\n");

    /* D3D's BlockOnFence (sub_00386B30) spins on a dword the GPU is meant to
     * write: device = MEM32(0x00393888); mirror MEM32(device+0x2C) into
     * *(device+0x30). XDK 5849 moved both fields down 4 bytes from the
     * 4627/4721 layout Deathrow and Aggressive Inline use. */
    xbox_Nv2aMirrorFence(0x00393888, 0x2C, 0x30);

    /* Arm the hang watchdog. Does nothing unless RECOMP_WATCHDOG_SECS is set,
     * and must be called from this thread -- the guest registers it samples are
     * thread-local, so it has to be handed the copies belonging to the thread
     * that runs guest code.
     *
     * Not optional boilerplate: without this call RECOMP_WATCHDOG_SECS is
     * silently inert, and the one diagnostic that tells a hang from slowness
     * does nothing while appearing to be set. */
    xbox_WatchdogStart();
    {
        extern void stg_manual_init(void);   /* recomp_manual.c */
        stg_manual_init();
    }

    /* Step 7: Call the recompiled entry point */
    printf("\nStarting game...\n");
    fflush(stdout);

    xbe_entry_point();

    printf("\nGame returned. Cleaning up...\n");

    /* Cleanup */
    xbox_kernel_shutdown();
    xbox_MemoryLayoutShutdown();
    free(xbe_data);

    return 0;
}

/* ── XBE Loading ───────────────────────────────────────────── */

static BOOL load_xbe(const char *path, void **out_data, size_t *out_size)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "Cannot open XBE: %s\n", path);
        return FALSE;
    }

    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);

    if (size <= 0) {
        fclose(f);
        return FALSE;
    }

    void *data = malloc((size_t)size);
    if (!data) {
        fclose(f);
        return FALSE;
    }

    if (fread(data, 1, (size_t)size, f) != (size_t)size) {
        free(data);
        fclose(f);
        return FALSE;
    }

    fclose(f);
    *out_data = data;
    *out_size = (size_t)size;
    return TRUE;
}

/* Console entry point (for debugging -- lets you see printf output) */
int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    return WinMain(GetModuleHandle(NULL), NULL, GetCommandLineA(), SW_SHOW);
}
