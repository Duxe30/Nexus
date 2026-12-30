#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE prior,LPWSTR args,int show) {
    wchar_t root[4096], python[4200];
    DWORD n=GetModuleFileNameW(NULL,root,4096);
    if (!n || n>=4096) return 1;
    wchar_t *tail=wcsrchr(root,L'\\');
    if (!tail) return 1;
    *tail=0;
    wcscpy(python,root);
    wcscat(python,L"\\runtime\\python.exe");
    STARTUPINFOW si={0}; si.cb=sizeof(si);
    PROCESS_INFORMATION process={0};
    wchar_t cmd[]=L"python.exe -B -u app.py";
    wchar_t probe[]=L"python.exe -B -u app.py --verify-window";
    BOOL check=(wcscmp(args,L"--verify-window")==0);
    if (!CreateProcessW(python,check?probe:cmd,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,root,&si,&process)) {
        MessageBoxW(NULL,L"Extract the complete NEXUS folder before running Nexus.exe.",L"NEXUS",MB_ICONERROR);
        return 2;
    }
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess,INFINITE);
    DWORD code=0;
    GetExitCodeProcess(process.hProcess,&code);
    CloseHandle(process.hProcess);
    if(code && !check) MessageBoxW(NULL,L"Unable to run the transfer service. Run Start.cmd to see the diagnostic output.",L"NEXUS",MB_ICONERROR);
    return code?1:0;
}
