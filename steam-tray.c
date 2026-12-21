#define UNICODE
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

static BOOL changed;

static BOOL CALLBACK steam_window(HWND window, LPARAM hidden) {
    DWORD pid, length = MAX_PATH;
    WCHAR path[MAX_PATH];
    if (!GetWindowThreadProcessId(window, &pid)) return TRUE;
    HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (!process) return TRUE;
    BOOL steam = QueryFullProcessImageNameW(process, 0, path, &length) &&
        !_wcsicmp(path, L"C:\\Program Files (x86)\\Steam\\steam.exe");
    CloseHandle(process);
    if (!steam) return TRUE;
    NOTIFYICONDATAW icon = { .cbSize = sizeof(icon), .hWnd = window, .uID = 1,
        .uFlags = NIF_STATE, .dwStateMask = NIS_HIDDEN, .dwState = (DWORD)hidden };
    changed = Shell_NotifyIconW(NIM_MODIFY, &icon);
    return !changed;
}

int main(int argc, char **argv) {
    if (argc != 2 || (strcmp(argv[1], "hide") && strcmp(argv[1], "show"))) return 2;
    EnumWindows(steam_window, !strcmp(argv[1], "hide") ? NIS_HIDDEN : 0);
    if (!changed) return 1;
    printf("Steam tray: %s\n", argv[1]);
    return 0;
}
