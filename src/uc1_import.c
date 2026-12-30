/*
 * Unreal Championship's maps, from the title card.
 *
 * The work is uc1_maps.exe's (src/setup/uc1maps.c, tools/uc1import/uc1setup.py):
 * this asks for the player's disc, runs it without a window and shows how far
 * it is on the card. It fills mods\uc1-maps, which the game reads after Play,
 * so the maps are there without a restart.
 *
 * It runs only while the card is up: it takes most of the PC, and it goes on
 * where it stopped. A job object ends it with this program, however that ends.
 */
#include <windows.h>
#include <commdlg.h>
#include <stdio.h>
#include <string.h>

#include "game_options.h"
#include "uc1_import.h"

#pragma comment(lib, "comdlg32.lib")

#define UC1_MAPS 29                     /* uc1setup.py's MAPS */

static char s_tool[MAX_PATH], s_game[MAX_PATH], s_mods[MAX_PATH];
static int  s_in_game = 1;              /* until the title card says otherwise */
static volatile LONG s_busy, s_stopping, s_have;
static HANDLE s_job, s_process, s_thread;

static int is_file(const char *p)
{
    DWORD a = GetFileAttributesA(p);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

/* How many of the maps are in mods\uc1-maps, however they got there. */
static int maps_there(void)
{
    char p[MAX_PATH];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    int n = 0;
    snprintf(p, sizeof p, "%s\\uc1-maps\\XboxMaps\\*-UC1*.unr", s_mods);
    h = FindFirstFileA(p, &fd);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    do
        n++;
    while (FindNextFileA(h, &fd));
    FindClose(h);
    return n;
}

/* The card's row: gone once every map is there. */
static const char *card_label(void)
{
    static char s[32];
    int n = (int)s_have;
    if (s_busy) {
        snprintf(s, sizeof s, "UC1 maps: %d of %d", n, UC1_MAPS);
        return s;
    }
    if (n >= UC1_MAPS)
        return NULL;
    return n ? "Finish UC1 maps" : "Add UC1 maps (beta)";
}

static void error_box(const char *utf8)
{
    wchar_t w[1024];
    fprintf(stderr, "[UC1] %s\n", utf8);
    if (!MultiByteToWideChar(CP_UTF8, 0, utf8, -1, w, 1024))
        return;
    MessageBoxW(NULL, w, L"Unreal Championship maps", MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST);
}

/* The tool's lines as they come. Those left over say what went wrong. */
static DWORD WINAPI follow(void *arg)
{
    HANDLE out = (HANDLE)arg;
    char line[1024], said[1024] = "";
    size_t n = 0;
    DWORD got, code = 1;
    char c;

    while (ReadFile(out, &c, 1, &got, NULL) && got) {
        if (c != '\n') {
            if (c != '\r' && n < sizeof line - 1)
                line[n++] = c;
            continue;
        }
        line[n] = 0;
        n = 0;
        fprintf(stderr, "[UC1] %s\n", line);
        if (!strncmp(line, "Reading the disc", 16)) {
            xbox_LauncherNote("Reading your Unreal Championship disc.");
        } else if (!strncmp(line, "Building", 8)) {
            xbox_LauncherNote("This takes a few minutes. Play stops it for now.");
        } else if (line[0] == '[') {
            InterlockedExchange(&s_have, maps_there());
        } else if (line[0]) {
            size_t k = strlen(said);
            snprintf(said + k, sizeof said - k, "%s%s", k ? "\n" : "", line);
        }
    }
    CloseHandle(out);
    WaitForSingleObject(s_process, INFINITE);
    GetExitCodeProcess(s_process, &code);
    InterlockedExchange(&s_have, maps_there());
    xbox_LauncherNote(s_stopping ? "Stopped. It goes on from here next time."
                      : code ? NULL : "The maps are in. Look under Classic in the map lists.");
    InterlockedExchange(&s_busy, 0);
    if (code && !s_stopping)
        error_box(said[0] ? said : "The import stopped. Choose it again to go on.");
    return 0;
}

/* The disc: the one an unfinished import was given (the tool keeps it: an
 * empty name here), else the player's pick. */
static int pick(HWND owner, wchar_t *disc, DWORD n)
{
    char p[MAX_PATH];
    OPENFILENAMEW o;

    disc[0] = 0;
    snprintf(p, sizeof p, "%s\\_uc1-import\\source.txt", s_mods);
    if (is_file(p))
        return 1;
    memset(&o, 0, sizeof o);
    o.lStructSize = sizeof o;
    o.hwndOwner = owner;
    o.lpstrFilter = L"Xbox disc image or default.xbe\0*.iso;*.xiso;default.xbe\0All files\0*.*\0";
    o.lpstrFile = disc;
    o.nMaxFile = n;
    o.lpstrTitle = L"Your copy of the first Unreal Championship (Xbox, 2002): its disc image, or default.xbe";
    o.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_HIDEREADONLY;
    return GetOpenFileNameW(&o) != 0;
}

static int start(HWND owner)
{
    static wchar_t disc[4096], cmd[8192];
    wchar_t tool[MAX_PATH], game[MAX_PATH], mods[MAX_PATH];
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION lim;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    HANDLE rd = NULL, wr = NULL, nul;
    int ok;

    if (!pick(owner, disc, 4096))
        return 0;
    if (s_thread) {                     /* the last run's */
        WaitForSingleObject(s_thread, 0);
        CloseHandle(s_thread);
        CloseHandle(s_process);
        s_thread = s_process = NULL;
    }
    MultiByteToWideChar(CP_ACP, 0, s_tool, -1, tool, MAX_PATH);
    MultiByteToWideChar(CP_ACP, 0, s_game, -1, game, MAX_PATH);
    MultiByteToWideChar(CP_ACP, 0, s_mods, -1, mods, MAX_PATH);
    if (disc[0])
        swprintf(cmd, 8192, L"\"%ls\" \"%ls\" \"--game=%ls\" \"--mods=%ls\"", tool, disc, game, mods);
    else
        swprintf(cmd, 8192, L"\"%ls\" \"--game=%ls\" \"--mods=%ls\"", tool, game, mods);
    if (!s_job) {
        s_job = CreateJobObjectW(NULL, NULL);
        memset(&lim, 0, sizeof lim);
        lim.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(s_job, JobObjectExtendedLimitInformation, &lim, sizeof lim);
    }
    if (!CreatePipe(&rd, &wr, &sa, 0))
        return 0;
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
    nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    memset(&si, 0, sizeof si);
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul;
    si.hStdOutput = si.hStdError = wr;
    ok = CreateProcessW(tool, cmd, NULL, NULL, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, NULL, NULL, &si, &pi);
    CloseHandle(wr);
    CloseHandle(nul);
    if (!ok) {
        CloseHandle(rd);
        error_box("uc1_maps.exe could not be started.");
        return 0;
    }
    AssignProcessToJobObject(s_job, pi.hProcess);
    s_process = pi.hProcess;
    InterlockedExchange(&s_stopping, 0);
    InterlockedExchange(&s_busy, 1);
    xbox_LauncherNote("Checking your copy of Unreal Championship.");
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    s_thread = CreateThread(NULL, 0, follow, rd, 0, NULL);
    return 1;
}

static void stop(void)
{
    InterlockedExchange(&s_stopping, 1);
    TerminateJobObject(s_job, 1);
}

static void card_press(void *hwnd)
{
    if (s_busy)
        stop();
    else
        start((HWND)hwnd);
}

int stg_uc1_available(const char *exe_dir)
{
    char dll[MAX_PATH];
    snprintf(s_tool, sizeof s_tool, "%s\\uc1_maps.exe", exe_dir);
    snprintf(dll, sizeof dll, "%s\\uc1tool\\python310.dll", exe_dir);
    return is_file(s_tool) && is_file(dll);
}

void stg_uc1_card(const char *exe_dir, const char *game_dir, const char *mods)
{
    if (!stg_uc1_available(exe_dir))
        return;                         /* a build without it: no row */
    snprintf(s_game, sizeof s_game, "%s", game_dir);
    snprintf(s_mods, sizeof s_mods, "%s", mods);
    s_have = maps_there();
    s_in_game = 0;
    xbox_LauncherSetAction(card_label, card_press);
}

const char *stg_uc1_option(void)
{
    if (s_in_game)
        return "Maps are added from the title screen, before Play.";
    if (s_busy)
        return "They are being built. The title screen shows how far it is.";
    if (s_have >= UC1_MAPS)
        return "All of them are in. Look under Classic in the map lists.";
    return start(GetActiveWindow()) ? "Building them. The title screen shows how far it is." : NULL;
}

void stg_uc1_play(void)
{
    s_in_game = 1;
    if (!s_busy)
        return;
    stop();
    WaitForSingleObject(s_thread, 5000);    /* before the mods are read */
}
