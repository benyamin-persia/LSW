/* SPDX-License-Identifier: LGPL-2.1-or-later */
/*
 * What the service manager remembers about services and does with it: actions after a failure, dependents, security,
 * privileges, accounts, drivers that take their time, and that `net` waits for services
 *
 *   services64.exe
 *
 * The program is the service, too: `services64.exe service <file>` writes a line to the file each time it starts.
 * With `slow` as another argument it takes its time to start and to stop, with `broken` it doesn't start, and with
 * `account` it writes down who it is, and starts `services64.exe whoami <file>` in some ways, which does the same.
 */

#include <stdio.h>
#include <stdlib.h>
#include <windows.h>
#include <winsvc.h>
#include <setupapi.h>
#include <sddl.h>
#include <shlobj.h>
#include <userenv.h>
#include <wtsapi32.h>
#include <lm.h>
#include <ntsecapi.h>

#include "wintest.h"

#define NAME L"LswTestService"

static SERVICE_STATUS_HANDLE handle;
static SERVICE_STATUS status = { SERVICE_WIN32_OWN_PROCESS };
static HANDLE stop_event;
static WCHAR log_path[MAX_PATH], kind[16];

static void set_state( DWORD state, DWORD error )
{
    status.dwCurrentState = state;
    status.dwControlsAccepted = state == SERVICE_RUNNING ? SERVICE_ACCEPT_STOP : 0;
    status.dwWin32ExitCode = error;
    SetServiceStatus( handle, &status );
}

static DWORD WINAPI control( DWORD code, DWORD type, void *data, void *context )
{
    switch (code)
    {
    case SERVICE_CONTROL_STOP:
        SetEvent( stop_event );
        return NO_ERROR;
    case 200:  /* crash */
        TerminateProcess( GetCurrentProcess(), 7 );
        break;
    case 201:  /* give up in an orderly way */
        set_state( SERVICE_STOPPED, ERROR_GEN_FAILURE );
        return NO_ERROR;
    }
    return NO_ERROR;
}

static void add_line( const char *text )
{
    HANDLE file = CreateFileW( log_path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, 0, NULL );
    DWORD size;

    WriteFile( file, text, strlen( text ), &size, NULL );
    CloseHandle( file );
}

static void add_text( const WCHAR *name, const WCHAR *value )
{
    char line[1000];

    snprintf( line, sizeof(line), "%ls=%ls\n", name, value );
    add_line( line );
}

static void add_number( const WCHAR *name, DWORD value )
{
    WCHAR text[20];

    swprintf( text, ARRAYSIZE(text), L"%lu", value );
    add_text( name, text );
}

/* who is it that runs this? */
static void write_identity( const WCHAR *kind )
{
    BYTE buffer[4096];
    TOKEN_USER *user = (TOKEN_USER *)buffer;
    TOKEN_GROUPS *groups = (TOKEN_GROUPS *)buffer;
    TOKEN_MANDATORY_LABEL *label = (TOKEN_MANDATORY_LABEL *)buffer;
    WCHAR text[MAX_PATH], *str;
    HANDLE token, station;
    DWORD size, value, i;
    BOOL ret;
    HKEY key;

    add_text( L"begin", kind );
    size = ARRAYSIZE(text);
    add_text( L"name", GetUserNameW( text, &size ) ? text : L"?" );
    OpenProcessToken( GetCurrentProcess(), TOKEN_QUERY, &token );
    GetTokenInformation( token, TokenUser, user, sizeof(buffer), &size );
    ConvertSidToStringSidW( user->User.Sid, &str );
    add_text( L"sid", str );
    LocalFree( str );
    GetTokenInformation( token, TokenIntegrityLevel, label, sizeof(buffer), &size );
    ConvertSidToStringSidW( label->Label.Sid, &str );
    add_text( L"label", str );
    LocalFree( str );
    GetTokenInformation( token, TokenSessionId, &value, sizeof(value), &size );
    add_number( L"session", value );
    GetTokenInformation( token, TokenElevationType, &value, sizeof(value), &size );
    add_number( L"elevation", value );
    GetTokenInformation( token, TokenGroups, groups, sizeof(buffer), &size );
    for (i = 0; i < groups->GroupCount; i++)
    {
        ConvertSidToStringSidW( groups->Groups[i].Sid, &str );
        if (!wcsncmp( str, L"S-1-5-6", 8 ) || !wcsncmp( str, L"S-1-5-80-", 9 )) add_text( L"group", str );
        LocalFree( str );
    }
    CloseHandle( token );

    if (ProcessIdToSessionId( GetCurrentProcessId(), &value )) add_number( L"process", value );
    add_number( L"console", WTSGetActiveConsoleSessionId() );
    station = GetProcessWindowStation();
    if (GetUserObjectInformationW( station, UOI_NAME, text, sizeof(text), &size ))
        add_text( L"station", !wcsicmp( text, L"WinSta0" ) ? L"user" : L"other" );

    text[0] = 0;
    GetEnvironmentVariableW( L"USERPROFILE", text, ARRAYSIZE(text) );
    add_text( L"profile", text );
    text[0] = 0;
    SHGetFolderPathW( NULL, CSIDL_LOCAL_APPDATA, NULL, 0, text );
    add_text( L"local", text );
    add_number( L"exists", GetFileAttributesW( text ) != INVALID_FILE_ATTRIBUTES );
    text[0] = 0;
    GetEnvironmentVariableW( L"SystemRoot", text, ARRAYSIZE(text) );
    add_text( L"root", text );

    /* its own part of the registry */
    ret = !RegCreateKeyExW( HKEY_CURRENT_USER, L"Software\\LswTestAccount", 0, NULL, 0, KEY_ALL_ACCESS, NULL, &key, NULL );
    ret = ret && !RegSetValueExW( key, kind, 0, REG_SZ, (BYTE *)kind, (wcslen( kind ) + 1) * sizeof(WCHAR) );
    RegCloseKey( key );
    add_number( L"registry", ret );
    add_text( L"end", kind );
}

static void run_as( HANDLE token, const WCHAR *kind, BOOL with_desktop )
{
    WCHAR desktop[] = L"winsta0\\default", path[MAX_PATH], command[3 * MAX_PATH];
    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    void *env = NULL;

    if (with_desktop) si.lpDesktop = desktop;
    GetModuleFileNameW( NULL, path, MAX_PATH );
    swprintf( command, ARRAYSIZE(command), L"\"%ls\" whoami \"%ls\" %ls", path, log_path, kind );
    if (!CreateEnvironmentBlock( &env, token, FALSE )) add_number( L"environment", GetLastError() );
    if (CreateProcessAsUserW( token, NULL, command, NULL, NULL, FALSE, CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW,
                              env, NULL, &si, &pi ))
    {
        WaitForSingleObject( pi.hProcess, 30000 );
        CloseHandle( pi.hProcess );
        CloseHandle( pi.hThread );
    }
    else add_number( L"process", GetLastError() );
    DestroyEnvironmentBlock( env );
}

/* what services do that show something to the user */
static void start_programs( void )
{
    HANDLE token, copy;
    DWORD session = WTSGetActiveConsoleSessionId();
    WCHAR *name;
    DWORD size;

    if (WTSQueryUserToken( session, &token ))
    {
        run_as( token, L"user", TRUE );
        run_as( token, L"default", FALSE );
        CloseHandle( token );
    }
    else add_number( L"token", GetLastError() );
    if (WTSQueryUserToken( 0, &token )) add_text( L"token", L"?" );
    else add_number( L"token", GetLastError() );

    OpenProcessToken( GetCurrentProcess(), TOKEN_ALL_ACCESS, &token );
    if (DuplicateTokenEx( token, TOKEN_ALL_ACCESS, NULL, SecurityImpersonation, TokenPrimary, &copy ))
    {
        if (!SetTokenInformation( copy, TokenSessionId, &session, sizeof(session) )) add_number( L"set", GetLastError() );
        run_as( copy, L"desktop", TRUE );
        CloseHandle( copy );
    }
    CloseHandle( token );
    if (WTSQuerySessionInformationW( NULL, session, WTSUserName, &name, &size ))
    {
        add_text( L"user", name );
        WTSFreeMemory( name );
    }
}

static void take_time( DWORD state )
{
    int i;

    status.dwWaitHint = 1000;
    for (i = 0; i < 5; i++)
    {
        status.dwCheckPoint++;
        set_state( state, 0 );
        Sleep( 400 );
    }
    status.dwCheckPoint = status.dwWaitHint = 0;
}

static void WINAPI service_main( DWORD argc, WCHAR **argv )
{
    handle = RegisterServiceCtrlHandlerExW( NAME, control, NULL );
    stop_event = CreateEventW( NULL, TRUE, FALSE, NULL );
    add_line( "s" );
    if (!wcscmp( kind, L"broken" ))
    {
        status.dwServiceSpecificExitCode = 4711;
        set_state( SERVICE_STOPPED, ERROR_SERVICE_SPECIFIC_ERROR );
        return;
    }
    if (!wcscmp( kind, L"slow" )) take_time( SERVICE_START_PENDING );
    set_state( SERVICE_RUNNING, 0 );
    if (!wcscmp( kind, L"account" ))
    {
        write_identity( L"service" );
        if (IsUserAnAdmin()) start_programs();
        add_line( "done\n" );
    }
    WaitForSingleObject( stop_event, INFINITE );
    if (!wcscmp( kind, L"slow" )) take_time( SERVICE_STOP_PENDING );
    set_state( SERVICE_STOPPED, 0 );
}

static SC_HANDLE manager, service;

/* the letters that the service and the command have written */
static const char *read_log( void )
{
    static char text[100];
    HANDLE file = CreateFileW( log_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL );
    DWORD size = 0;

    ReadFile( file, text, sizeof(text) - 1, &size, NULL );
    text[size] = 0;
    CloseHandle( file );
    return text;
}

static BOOL wait_log( const char *expect, DWORD timeout )
{
    ULONGLONG end = GetTickCount64() + timeout;

    while (strcmp( read_log(), expect ))
    {
        if (GetTickCount64() > end) return FALSE;
        Sleep( 50 );
    }
    return TRUE;
}

static DWORD wait_state( SC_HANDLE handle, DWORD state, DWORD timeout )
{
    ULONGLONG end = GetTickCount64() + timeout;
    SERVICE_STATUS status;

    for (;;)
    {
        if (!QueryServiceStatus( handle, &status )) return 0;
        if (status.dwCurrentState == state || GetTickCount64() > end) return status.dwCurrentState;
        Sleep( 50 );
    }
}

static void test_settings( void )
{
    static WCHAR message[] = L"Restarting", command[] = L"cmd /c rem", empty[] = L"", privileges[] = L"SeBackupPrivilege\0SeTcbPrivilege\0";
    BYTE buffer[1024], bufferA[1024];
    SERVICE_FAILURE_ACTIONSW actions = { 0 }, *info = (SERVICE_FAILURE_ACTIONSW *)buffer;
    SERVICE_FAILURE_ACTIONSA *infoA = (SERVICE_FAILURE_ACTIONSA *)bufferA;
    SERVICE_FAILURE_ACTIONS_FLAG flag = { TRUE }, *flag_info = (SERVICE_FAILURE_ACTIONS_FLAG *)buffer;
    SERVICE_REQUIRED_PRIVILEGES_INFOW priv = { privileges }, *priv_info = (SERVICE_REQUIRED_PRIVILEGES_INFOW *)buffer;
    SERVICE_REQUIRED_PRIVILEGES_INFOA *priv_infoA = (SERVICE_REQUIRED_PRIVILEGES_INFOA *)bufferA;
    SERVICE_SID_INFO sid = { SERVICE_SID_TYPE_UNRESTRICTED }, *sid_info = (SERVICE_SID_INFO *)buffer;
    SC_ACTION list[] = { { SC_ACTION_RESTART, 100 }, { SC_ACTION_RUN_COMMAND, 200 }, { SC_ACTION_NONE, 300 } };
    DWORD size, needed;
    SC_HANDLE other;
    BOOL ret;

    /* nothing is set */
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, NULL, 0, &needed );
    CHECK( !ret && GetLastError() == ERROR_INSUFFICIENT_BUFFER, "error %lu", GetLastError() );
    memset( buffer, 0xcc, sizeof(buffer) );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, buffer, sizeof(buffer), &size );
    CHECK( ret && size == needed && !info->cActions && !info->dwResetPeriod && !info->lpCommand && !info->lpRebootMsg,
           "%d %lu %lu %lu", ret, size, needed, info->cActions );

    actions.dwResetPeriod = 1234;
    actions.lpRebootMsg = message;
    actions.lpCommand = command;
    actions.cActions = 3;
    actions.lpsaActions = list;
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, NULL, 0, &needed );
    CHECK( !ret && GetLastError() == ERROR_INSUFFICIENT_BUFFER && needed > sizeof(*info), "%lu, error %lu", needed, GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, buffer, needed, &size );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( info->dwResetPeriod == 1234 && info->cActions == 3 && !memcmp( info->lpsaActions, list, sizeof(list) ), "%lu %lu",
           info->dwResetPeriod, info->cActions );
    CHECK( info->lpRebootMsg && !wcscmp( info->lpRebootMsg, message ), "%ls", info->lpRebootMsg );
    CHECK( info->lpCommand && !wcscmp( info->lpCommand, command ), "%ls", info->lpCommand );
    ret = QueryServiceConfig2A( service, SERVICE_CONFIG_FAILURE_ACTIONS, bufferA, sizeof(bufferA), &size );
    CHECK( ret && infoA->cActions == 3 && !memcmp( infoA->lpsaActions, list, sizeof(list) ) && !strcmp( infoA->lpCommand, "cmd /c rem" )
           && !strcmp( infoA->lpRebootMsg, "Restarting" ), "%d error %lu", ret, GetLastError() );

    /* parts of it */
    memset( &actions, 0, sizeof(actions) );
    actions.lpRebootMsg = empty;
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, buffer, sizeof(buffer), &size );
    CHECK( ret && info->cActions == 3 && info->dwResetPeriod == 1234 && !info->lpRebootMsg && info->lpCommand
           && !wcscmp( info->lpCommand, command ), "%d %lu", ret, info->cActions );
    actions.lpCommand = empty;
    actions.lpsaActions = list;
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, buffer, sizeof(buffer), &size );
    CHECK( ret && !info->cActions && !info->dwResetPeriod && !info->lpCommand, "%d %lu", ret, info->cActions );

    /* restarting needs the right to do that */
    other = OpenServiceW( manager, NAME, SERVICE_CHANGE_CONFIG );
    actions.cActions = 1;
    SetLastError( 0xdeadbeef );
    ret = ChangeServiceConfig2W( other, SERVICE_CONFIG_FAILURE_ACTIONS, &actions );
    CHECK( !ret && GetLastError() == ERROR_ACCESS_DENIED, "%d, error %lu", ret, GetLastError() );
    CloseServiceHandle( other );

    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, buffer, sizeof(buffer), &size );
    CHECK( ret && size == sizeof(flag) && !flag_info->fFailureActionsOnNonCrashFailures, "%d %lu", ret, size );
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, &flag );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2A( service, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, buffer, sizeof(buffer), &size );
    CHECK( ret && flag_info->fFailureActionsOnNonCrashFailures == TRUE, "%d", ret );
    flag.fFailureActionsOnNonCrashFailures = FALSE;
    ret = ChangeServiceConfig2A( service, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, &flag );
    CHECK( ret, "error %lu", GetLastError() );

    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_SERVICE_SID_INFO, buffer, sizeof(buffer), &size );
    CHECK( ret && sid_info->dwServiceSidType == SERVICE_SID_TYPE_NONE, "%d", ret );
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_SERVICE_SID_INFO, &sid );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_SERVICE_SID_INFO, buffer, sizeof(buffer), &size );
    CHECK( ret && sid_info->dwServiceSidType == SERVICE_SID_TYPE_UNRESTRICTED, "%d", ret );
    sid.dwServiceSidType = 2;
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_SERVICE_SID_INFO, &sid );
    CHECK( !ret && GetLastError() == ERROR_INVALID_PARAMETER, "%d, error %lu", ret, GetLastError() );

    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, buffer, sizeof(buffer), &size );
    CHECK( ret && !priv_info->pmszRequiredPrivileges, "%d", ret );
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, &priv );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, buffer, sizeof(buffer), &size );
    CHECK( ret && priv_info->pmszRequiredPrivileges && !memcmp( priv_info->pmszRequiredPrivileges, privileges, sizeof(privileges) - sizeof(WCHAR) ),
           "%d, error %lu", ret, GetLastError() );
    ret = QueryServiceConfig2A( service, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, bufferA, sizeof(bufferA), &size );
    CHECK( ret && priv_infoA->pmszRequiredPrivileges && !memcmp( priv_infoA->pmszRequiredPrivileges, "SeBackupPrivilege\0SeTcbPrivilege\0", 34 ),
           "%d, error %lu", ret, GetLastError() );
    priv.pmszRequiredPrivileges = empty;
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, &priv );
    CHECK( ret, "error %lu", GetLastError() );
    ret = QueryServiceConfig2W( service, SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, buffer, sizeof(buffer), &size );
    CHECK( ret && !priv_info->pmszRequiredPrivileges, "%d", ret );
}

static void test_security( void )
{
    BYTE buffer[1024];
    SECURITY_INFORMATION info = OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION;
    PSECURITY_DESCRIPTOR sd;
    DWORD size, needed;
    SC_HANDLE other;
    WCHAR *str;
    BOOL ret;

    ret = QueryServiceObjectSecurity( service, info, NULL, 0, &needed );
    CHECK( !ret && GetLastError() == ERROR_INSUFFICIENT_BUFFER, "error %lu", GetLastError() );
    ret = QueryServiceObjectSecurity( service, info, buffer, needed, &size );
    CHECK( ret && size == needed, "%lu %lu, error %lu", size, needed, GetLastError() );
    ret = ConvertSecurityDescriptorToStringSecurityDescriptorW( buffer, SDDL_REVISION_1, info, &str, NULL );
    CHECK( ret && wcsstr( str, L"O:SY" ) && wcsstr( str, L"(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)" ), "%ls", str );
    LocalFree( str );

    ConvertStringSecurityDescriptorToSecurityDescriptorW( L"D:(A;;GA;;;WD)", SDDL_REVISION_1, &sd, NULL );
    ret = SetServiceObjectSecurity( service, DACL_SECURITY_INFORMATION, sd );
    CHECK( ret, "error %lu", GetLastError() );
    LocalFree( sd );
    ret = QueryServiceObjectSecurity( service, info, buffer, sizeof(buffer), &size );
    CHECK( ret, "error %lu", GetLastError() );
    ConvertSecurityDescriptorToStringSecurityDescriptorW( buffer, SDDL_REVISION_1, info, &str, NULL );
    CHECK( !wcscmp( str, L"O:SYD:(A;;GA;;;WD)" ), "%ls", str );
    LocalFree( str );

    other = OpenServiceW( manager, NAME, SERVICE_QUERY_STATUS );
    ret = QueryServiceObjectSecurity( other, DACL_SECURITY_INFORMATION, buffer, sizeof(buffer), &size );
    CHECK( !ret && GetLastError() == ERROR_ACCESS_DENIED, "%d, error %lu", ret, GetLastError() );
    CloseServiceHandle( other );

    ret = QueryServiceObjectSecurity( manager, DACL_SECURITY_INFORMATION, buffer, sizeof(buffer), &size );
    CHECK( ret, "error %lu", GetLastError() );
}

static SC_HANDLE create_dependent( const WCHAR *name, const WCHAR *path, const WCHAR *depend )
{
    SC_HANDLE ret = CreateServiceW( manager, name, NULL, SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS, SERVICE_DEMAND_START,
                                    SERVICE_ERROR_IGNORE, path, NULL, NULL, depend, NULL, NULL );
    CHECK( ret != NULL, "error %lu", GetLastError() );
    return ret;
}

static void test_dependents( const WCHAR *path )
{
    ENUM_SERVICE_STATUSW list[16];
    ENUM_SERVICE_STATUSA listA[16];
    SERVICE_STATUS state;
    SC_HANDLE first, second;
    DWORD size, needed, count;
    BOOL ret;

    ret = EnumDependentServicesW( service, SERVICE_STATE_ALL, NULL, 0, &size, &count );
    CHECK( ret && !count, "%d %lu, error %lu", ret, count, GetLastError() );

    /* the second one needs the first one, which needs the service */
    first = create_dependent( L"LswTestFirst", path, NAME L"\0" );
    second = create_dependent( L"LswTestSecond", path, L"LswTestFirst\0" );

    ret = EnumDependentServicesW( service, SERVICE_STATE_ALL, NULL, 0, &needed, &count );
    CHECK( !ret && GetLastError() == ERROR_MORE_DATA && needed > 2 * sizeof(*list), "%d %lu, error %lu", ret, needed, GetLastError() );
    ret = EnumDependentServicesW( service, SERVICE_STATE_ALL, list, needed, &size, &count );
    CHECK( ret && count == 2, "%d %lu, error %lu", ret, count, GetLastError() );
    if (count == 2)
    {
        CHECK( !wcscmp( list[0].lpServiceName, L"LswTestSecond" ), "%ls", list[0].lpServiceName );
        CHECK( !wcscmp( list[1].lpServiceName, L"LswTestFirst" ), "%ls", list[1].lpServiceName );
        CHECK( list[0].ServiceStatus.dwCurrentState == SERVICE_STOPPED, "%lu", list[0].ServiceStatus.dwCurrentState );
    }
    ret = EnumDependentServicesA( service, SERVICE_STATE_ALL, listA, sizeof(listA), &size, &count );
    CHECK( ret && count == 2 && !strcmp( listA[1].lpServiceName, "LswTestFirst" ), "%d %lu", ret, count );
    ret = EnumDependentServicesW( service, SERVICE_ACTIVE, list, sizeof(list), &size, &count );
    CHECK( ret && !count, "%d %lu", ret, count );
    ret = EnumDependentServicesW( service, 0, list, sizeof(list), &size, &count );
    CHECK( !ret && GetLastError() == ERROR_INVALID_PARAMETER, "%d, error %lu", ret, GetLastError() );

    /* the first one starts the service, which can't stop before it */
    ret = StartServiceW( first, 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( first, SERVICE_RUNNING, 20000 ) == SERVICE_RUNNING, "not running" );
    CHECK( wait_state( service, SERVICE_RUNNING, 1000 ) == SERVICE_RUNNING, "not running" );
    ret = EnumDependentServicesW( service, SERVICE_ACTIVE, list, sizeof(list), &size, &count );
    CHECK( ret && count == 1, "%d %lu", ret, count );
    ret = ControlService( service, SERVICE_CONTROL_STOP, &state );
    CHECK( !ret && GetLastError() == ERROR_DEPENDENT_SERVICES_RUNNING, "%d, error %lu", ret, GetLastError() );
    ret = ControlService( first, SERVICE_CONTROL_STOP, &state );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( first, SERVICE_STOPPED, 20000 ) == SERVICE_STOPPED, "not stopped" );
    ret = ControlService( service, SERVICE_CONTROL_STOP, &state );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( service, SERVICE_STOPPED, 20000 ) == SERVICE_STOPPED, "not stopped" );

    CHECK( DeleteService( second ), "error %lu", GetLastError() );
    CHECK( DeleteService( first ), "error %lu", GetLastError() );
    CloseServiceHandle( second );
    CloseServiceHandle( first );
}

/* the exit code of `net` with these arguments, and what it says */
static DWORD run_net( const WCHAR *args, char *output, DWORD size )
{
    SECURITY_ATTRIBUTES attr = { sizeof(attr), NULL, TRUE };
    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    DWORD code = ~0u, len, pos = 0;
    WCHAR command[200];
    HANDLE read;

    swprintf( command, ARRAYSIZE(command), L"net %ls", args );
    CreatePipe( &read, &si.hStdOutput, &attr, 0 );
    SetHandleInformation( read, HANDLE_FLAG_INHERIT, 0 );
    si.dwFlags = STARTF_USESTDHANDLES;
    if (CreateProcessW( NULL, command, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi ))
    {
        CloseHandle( si.hStdOutput );
        while (pos < size - 1 && ReadFile( read, output + pos, size - 1 - pos, &len, NULL ) && len) pos += len;
        WaitForSingleObject( pi.hProcess, 60000 );
        GetExitCodeProcess( pi.hProcess, &code );
        CloseHandle( pi.hProcess );
        CloseHandle( pi.hThread );
    }
    else CloseHandle( si.hStdOutput );
    output[pos] = 0;
    CloseHandle( read );
    return code;
}

static void test_net( const WCHAR *path )
{
    WCHAR command[2 * MAX_PATH + 50];
    SC_HANDLE slow, broken;
    char text[1000];
    ULONGLONG time;
    DWORD code;
    int i;

    swprintf( command, ARRAYSIZE(command), L"%ls slow", path );
    slow = CreateServiceW( manager, L"LswTestSlow", L"LSW's slow service", SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS,
                           SERVICE_DEMAND_START, SERVICE_ERROR_IGNORE, command, NULL, NULL, NULL, NULL, NULL );
    CHECK( slow != NULL, "error %lu", GetLastError() );
    swprintf( command, ARRAYSIZE(command), L"%ls broken", path );
    broken = create_dependent( L"LswTestBroken", command, NULL );

    /* it returns when the service has started or stopped, so that this can be repeated */
    for (i = 0; i < 2; i++)
    {
        time = GetTickCount64();
        code = run_net( i ? L"start \"LSW's slow service\"" : L"start LswTestSlow", text, sizeof(text) );
        time = GetTickCount64() - time;
        CHECK( !code && strstr( text, "LSW's slow service" ), "%lu, %s", code, text );
        CHECK( wait_state( slow, SERVICE_RUNNING, 0 ) == SERVICE_RUNNING && time >= 1500, "after %llu ms", time );
        code = run_net( L"start LswTestSlow", text, sizeof(text) );
        CHECK( code == 2, "%lu, %s", code, text );

        time = GetTickCount64();
        code = run_net( L"stop LswTestSlow", text, sizeof(text) );
        time = GetTickCount64() - time;
        CHECK( !code, "%lu, %s", code, text );
        CHECK( wait_state( slow, SERVICE_STOPPED, 0 ) == SERVICE_STOPPED && time >= 1500, "after %llu ms", time );
    }
    code = run_net( L"stop LswTestSlow", text, sizeof(text) );
    CHECK( code == 2, "%lu, %s", code, text );

    code = run_net( L"start LswTestBroken", text, sizeof(text) );
    CHECK( code == 2 && strstr( text, "4711" ), "%lu, %s", code, text );
    code = run_net( L"start LswTestMissing", text, sizeof(text) );
    CHECK( code == 2, "%lu, %s", code, text );

    CHECK( DeleteService( slow ), "error %lu", GetLastError() );
    CHECK( DeleteService( broken ), "error %lu", GetLastError() );
    CloseServiceHandle( slow );
    CloseServiceHandle( broken );
}

/* what NAME has in the part of the log about KIND */
static const char *get_entry( const char *log, const char *kind, const char *name )
{
    static char result[2][500];
    static int index;
    char line[100];
    const char *p, *end;

    index = !index;
    result[index][0] = 0;
    snprintf( line, sizeof(line), "begin=%s\n", kind );
    if (!(p = strstr( log, line ))) return "no part";
    snprintf( line, sizeof(line), "end=%s\n", kind );
    if (!(end = strstr( p, line ))) return "no end";
    snprintf( line, sizeof(line), "\n%s=", name );
    if (!(p = strstr( p, line )) || p > end) return "nothing";
    p += strlen( line );
    snprintf( result[index], sizeof(result[index]), "%.*s", (int)strcspn( p, "\n" ), p );
    return result[index];
}

static BOOL has_value( HKEY root, const WCHAR *path, const WCHAR *name )
{
    return !RegGetValueW( root, path, name, RRF_RT_REG_SZ, NULL, NULL, NULL );
}

static void test_account( const WCHAR *path, const WCHAR *account, DWORD type, const char *name, const char *sid, const char *profile )
{
    static const WCHAR key[] = L"Software\\LswTestAccount";
    WCHAR command[2 * MAX_PATH + 50], windows[MAX_PATH], user[100];
    char log[8192], expect[MAX_PATH], computer[100];
    BOOL admin = !strcmp( sid, "S-1-5-18" );
    SERVICE_SID_INFO info = { SERVICE_SID_TYPE_UNRESTRICTED };
    SERVICE_STATUS state;
    SC_HANDLE handle;
    HANDLE file;
    DWORD size;
    int i;

    swprintf( command, ARRAYSIZE(command), L"%ls account", path );
    handle = CreateServiceW( manager, L"LswTestAccount", NULL, SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS | type,
                             SERVICE_DEMAND_START, SERVICE_ERROR_IGNORE, command, NULL, NULL, NULL, account, NULL );
    CHECK( handle != NULL, "%ls: error %lu", account, GetLastError() );
    if (!handle) return;
    ChangeServiceConfig2W( handle, SERVICE_CONFIG_SERVICE_SID_INFO, &info );
    DeleteFileW( log_path );
    CHECK( StartServiceW( handle, 0, NULL ), "%ls: error %lu", account, GetLastError() );
    for (i = 0; i < 600; i++)
    {
        size = 0;
        file = CreateFileW( log_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL );
        if (file != INVALID_HANDLE_VALUE)
        {
            ReadFile( file, log, sizeof(log) - 1, &size, NULL );
            CloseHandle( file );
        }
        log[size] = 0;
        if (strstr( log, "done\n" )) break;
        Sleep( 100 );
    }
    if (type) printf( "%s", log );
    CHECK( i < 600, "%ls: not done: %s", account, log );

    size = ARRAYSIZE(computer) - 1;
    GetComputerNameA( computer, &size );
    strcat( computer, "$" );
    if (!name) name = computer;
    CHECK( !strcmp( get_entry( log, "service", "name" ), name ), "%ls: %s", account, get_entry( log, "service", "name" ) );
    CHECK( !strcmp( get_entry( log, "service", "sid" ), sid ), "%ls: %s", account, get_entry( log, "service", "sid" ) );
    CHECK( !strcmp( get_entry( log, "service", "label" ), "S-1-16-16384" ), "%ls: %s", account, get_entry( log, "service", "label" ) );
    CHECK( !strcmp( get_entry( log, "service", "elevation" ), "1" ), "%ls: %s", account, get_entry( log, "service", "elevation" ) );
    /* services with windows are on the desktop of the user, as in Windows XP */
    CHECK( !strcmp( get_entry( log, "service", "session" ), type ? "1" : "0" ), "%ls: %s", account, get_entry( log, "service", "session" ) );
    CHECK( !strcmp( get_entry( log, "service", "process" ), type ? "1" : "0" ), "%ls: %s", account, get_entry( log, "service", "process" ) );
    CHECK( !strcmp( get_entry( log, "service", "station" ), type ? "user" : "other" ), "%ls: %s", account, get_entry( log, "service", "station" ) );
    CHECK( !strcmp( get_entry( log, "service", "console" ), "1" ), "%ls: %s", account, get_entry( log, "service", "console" ) );
    CHECK( !strcmp( get_entry( log, "service", "registry" ), "1" ), "%ls: %s", account, get_entry( log, "service", "registry" ) );
    CHECK( strstr( log, "group=S-1-5-80-" ) != NULL, "%ls: no group of the service", account );
    if (!admin) CHECK( strstr( log, "group=S-1-5-6\n" ) != NULL, "%ls: no group of services", account );

    GetWindowsDirectoryW( windows, ARRAYSIZE(windows) );
    snprintf( expect, sizeof(expect), "%ls\\%s", windows, profile );
    CHECK( !_stricmp( get_entry( log, "service", "profile" ), expect ), "%ls: %s", account, get_entry( log, "service", "profile" ) );
    strcat( expect, "\\AppData\\Local" );
    if (sizeof(void *) == 4)  /* its files are in the other directory */
    {
        char *p = strstr( expect, "system32" );
        if (p && strstr( get_entry( log, "service", "local" ), "wow64" )) memcpy( p, "SysWOW64", 8 );
    }
    CHECK( !_stricmp( get_entry( log, "service", "local" ), expect ), "%ls: %s", account, get_entry( log, "service", "local" ) );
    CHECK( !strcmp( get_entry( log, "service", "exists" ), "1" ), "%ls: %s", account, get_entry( log, "service", "exists" ) );
    CHECK( !_stricmp( get_entry( log, "service", "root" ), "C:\\windows" ), "%ls: %s", account, get_entry( log, "service", "root" ) );

    /* its settings are not those of the user */
    swprintf( windows, ARRAYSIZE(windows), L"%hs\\%ls", sid, key );
    CHECK( has_value( HKEY_USERS, windows, L"service" ), "%ls: no value", account );
    swprintf( windows, ARRAYSIZE(windows), L".Default\\%ls", key );
    if (admin) CHECK( has_value( HKEY_USERS, windows, L"service" ), "%ls: no value", account );
    CHECK( !has_value( HKEY_CURRENT_USER, key, L"service" ), "%ls: the user has the value", account );

    if (admin)
    {
        size = ARRAYSIZE(user);
        GetUserNameW( user, &size );
        snprintf( expect, sizeof(expect), "\nuser=%ls\n", user );
        CHECK( strstr( log, expect ) != NULL, "%ls: no user", account );
        CHECK( strstr( log, "\ntoken=1008\n" ) != NULL, "%ls: %s", account, log );
        snprintf( expect, sizeof(expect), "%ls", user );
        CHECK( !strcmp( get_entry( log, "user", "name" ), expect ), "%ls: %s", account, get_entry( log, "user", "name" ) );
        CHECK( !strncmp( get_entry( log, "user", "sid" ), "S-1-5-21-", 9 ), "%ls: %s", account, get_entry( log, "user", "sid" ) );
        CHECK( !strcmp( get_entry( log, "user", "session" ), "1" ), "%ls: %s", account, get_entry( log, "user", "session" ) );
        CHECK( !strcmp( get_entry( log, "user", "station" ), "user" ), "%ls: %s", account, get_entry( log, "user", "station" ) );
        /* the desktop of services isn't there in the session of the user */
        CHECK( !strcmp( get_entry( log, "default", "station" ), "user" ), "%ls: %s", account, get_entry( log, "default", "station" ) );
        CHECK( has_value( HKEY_CURRENT_USER, key, L"user" ), "%ls: no value", account );
        CHECK( !strcmp( get_entry( log, "desktop", "name" ), name ), "%ls: %s", account, get_entry( log, "desktop", "name" ) );
        CHECK( !strcmp( get_entry( log, "desktop", "sid" ), sid ), "%ls: %s", account, get_entry( log, "desktop", "sid" ) );
        CHECK( !strcmp( get_entry( log, "desktop", "process" ), "1" ), "%ls: %s", account, get_entry( log, "desktop", "process" ) );
        CHECK( !strcmp( get_entry( log, "desktop", "station" ), "user" ), "%ls: %s", account, get_entry( log, "desktop", "station" ) );
        CHECK( !has_value( HKEY_CURRENT_USER, key, L"desktop" ), "%ls: the user has the value", account );
    }

    RegDeleteKeyW( HKEY_CURRENT_USER, key );
    RegDeleteKeyW( HKEY_USERS, windows );
    swprintf( windows, ARRAYSIZE(windows), L"%hs\\%ls", sid, key );
    RegDeleteKeyW( HKEY_USERS, windows );
    ControlService( handle, SERVICE_CONTROL_STOP, &state );
    CHECK( wait_state( handle, SERVICE_STOPPED, 20000 ) == SERVICE_STOPPED, "%ls: not stopped", account );
    CHECK( DeleteService( handle ), "%ls: error %lu", account, GetLastError() );
    CloseServiceHandle( handle );
}

static BOOL add_right( const WCHAR *name, const WCHAR *right )
{
    LSA_OBJECT_ATTRIBUTES attr = { sizeof(attr) };
    LSA_UNICODE_STRING str = { wcslen( right ) * 2, wcslen( right ) * 2 + 2, (WCHAR *)right };
    char sid[SECURITY_MAX_SID_SIZE];
    WCHAR domain[100];
    DWORD size = sizeof(sid), len = ARRAYSIZE(domain);
    LSA_HANDLE policy;
    SID_NAME_USE use;
    NTSTATUS status;

    if (!LookupAccountNameW( NULL, name, sid, &size, domain, &len, &use )) return FALSE;
    if (LsaOpenPolicy( NULL, &attr, POLICY_ALL_ACCESS, &policy )) return FALSE;
    status = LsaAddAccountRights( policy, sid, &str, 1 );
    LsaClose( policy );
    return !status;
}

static DWORD start_and_wait( SC_HANDLE handle, char log[8192] )
{
    DWORD size, i;
    HANDLE file;

    log[0] = 0;
    DeleteFileW( log_path );
    if (!StartServiceW( handle, 0, NULL )) return GetLastError();
    for (i = 0; i < 600 && !strstr( log, "done\n" ); i++)
    {
        Sleep( 100 );
        size = 0;
        file = CreateFileW( log_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL );
        if (file == INVALID_HANDLE_VALUE) continue;
        ReadFile( file, log, 8191, &size, NULL );
        CloseHandle( file );
        log[size] = 0;
    }
    return 0;
}

/* an account with a password, as installers of databases make one */
static void test_user( const WCHAR *path )
{
    static WCHAR name[] = L"lsw_service_user", password[] = L"Pass word 1!";
    char log[8192], expect[MAX_PATH], account_name[] = "lsw_service_user", sidA[200];
    WCHAR command[2 * MAX_PATH + 50], account[100], domain[100], *str;
    USER_INFO_1 info = { name, password, 0, USER_PRIV_USER, NULL, NULL, UF_SCRIPT | UF_DONT_EXPIRE_PASSWD };
    char sid[SECURITY_MAX_SID_SIZE];
    DWORD size, len, ret, i;
    SERVICE_STATUS state;
    SC_HANDLE handle;
    SID_NAME_USE use;
    HKEY key;

    NetUserDel( NULL, name );
    swprintf( command, ARRAYSIZE(command), L"%ls account", path );
    handle = CreateServiceW( manager, L"LswTestUser", NULL, SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS, SERVICE_DEMAND_START,
                             SERVICE_ERROR_IGNORE, command, NULL, NULL, NULL, L".\\lsw_service_user", password );
    CHECK( !handle && GetLastError() == ERROR_INVALID_SERVICE_ACCOUNT, "error %lu", GetLastError() );
    if (handle)
    {
        DeleteService( handle );
        CloseServiceHandle( handle );
    }

    ret = NetUserAdd( NULL, 1, (BYTE *)&info, NULL );
    CHECK( !ret, "error %lu", ret );
    handle = CreateServiceW( manager, L"LswTestUser", NULL, SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS, SERVICE_DEMAND_START,
                             SERVICE_ERROR_IGNORE, command, NULL, NULL, NULL, L".\\lsw_service_user", password );
    CHECK( handle != NULL, "error %lu", GetLastError() );
    if (!handle) return;
    ret = start_and_wait( handle, log );
    CHECK( ret == ERROR_SERVICE_LOGON_FAILED, "without the right: error %lu", ret );
    CHECK( add_right( name, L"SeServiceLogonRight" ), "can't add the right" );

    for (i = 0; i < 2; i++)
    {
        ret = start_and_wait( handle, log );
        CHECK( !ret, "error %lu", ret );
        CHECK( !strcmp( get_entry( log, "service", "name" ), account_name ), "%s", log );
        size = sizeof(sid);
        len = ARRAYSIZE(domain);
        LookupAccountNameW( NULL, name, sid, &size, domain, &len, &use );
        ConvertSidToStringSidW( sid, &str );
        WideCharToMultiByte( CP_ACP, 0, str, -1, sidA, sizeof(sidA), NULL, NULL );
        LocalFree( str );
        CHECK( !strcmp( get_entry( log, "service", "sid" ), sidA ), "%s", log );
        CHECK( !strcmp( get_entry( log, "service", "label" ), "S-1-16-12288" ), "%s", log );
        CHECK( !strcmp( get_entry( log, "service", "session" ), "0" ), "%s", log );
        CHECK( !strcmp( get_entry( log, "service", "station" ), "other" ), "%s", log );
        CHECK( !strcmp( get_entry( log, "service", "registry" ), "1" ), "%s", log );
        CHECK( strstr( log, "group=S-1-5-6\n" ) != NULL, "%s", log );
        sprintf( expect, "C:\\users\\%s", account_name );
        CHECK( !_strnicmp( get_entry( log, "service", "profile" ), expect, strlen( expect ) ), "%s", log );
        CHECK( strstr( get_entry( log, "service", "local" ), "\\AppData\\Local" ) != NULL, "%s", log );
        CHECK( !strcmp( get_entry( log, "service", "exists" ), "1" ), "%s", log );
        ControlService( handle, SERVICE_CONTROL_STOP, &state );
        ret = wait_state( handle, SERVICE_STOPPED, 30000 );
        CHECK( ret == SERVICE_STOPPED, "state %lu", ret );

        if (i) break;
        /* the name can have the computer in front, too */
        size = ARRAYSIZE(account);
        GetComputerNameW( account, &size );
        wcscat( account, L"\\lsw_service_user" );
        ret = ChangeServiceConfigW( handle, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE, NULL, NULL, NULL, NULL,
                                    account, L"wrong", NULL );
        CHECK( ret, "error %lu", GetLastError() );
        ret = start_and_wait( handle, log );
        CHECK( ret == ERROR_SERVICE_LOGON_FAILED, "with a wrong password: error %lu", ret );
        ret = ChangeServiceConfigW( handle, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE, NULL, NULL, NULL, NULL,
                                    L"nobody at all", password, NULL );
        CHECK( !ret && GetLastError() == ERROR_INVALID_SERVICE_ACCOUNT, "error %lu", GetLastError() );
        ret = ChangeServiceConfigW( handle, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE, SERVICE_NO_CHANGE, NULL, NULL, NULL, NULL,
                                    account, password, NULL );
        CHECK( ret, "error %lu", GetLastError() );
    }
    CHECK( DeleteService( handle ), "error %lu", GetLastError() );
    CloseServiceHandle( handle );

    /* the profile is unloaded a little later */
    MultiByteToWideChar( CP_ACP, 0, sidA, -1, account, ARRAYSIZE(account) );
    for (i = 0; i < 100 && !RegOpenKeyExW( HKEY_USERS, account, 0, KEY_READ, &key ); i++)
    {
        RegCloseKey( key );
        Sleep( 100 );
    }
    CHECK( i < 100, "the profile is still loaded" );
    CHECK( DeleteProfileW( account, NULL, NULL ), "error %lu", GetLastError() );
    ret = NetUserDel( NULL, name );
    CHECK( !ret, "error %lu", ret );
}

static void test_accounts( const WCHAR *path )
{
    WTS_SESSION_INFOW *sessions;
    DWORD count, i, size, *state;
    HANDLE token;
    BOOL ret;

    test_account( path, NULL, 0, "SYSTEM", "S-1-5-18", "system32\\config\\systemprofile" );
    test_account( path, L"LocalSystem", SERVICE_INTERACTIVE_PROCESS, "SYSTEM", "S-1-5-18", "system32\\config\\systemprofile" );
    test_account( path, L"NT AUTHORITY\\LocalService", 0, "LOCAL SERVICE", "S-1-5-19", "ServiceProfiles\\LocalService" );
    test_account( path, L"NT AUTHORITY\\NetworkService", 0, NULL, "S-1-5-20", "ServiceProfiles\\NetworkService" );

    test_user( path );

    ret = WTSEnumerateSessionsW( NULL, 0, 1, &sessions, &count );
    CHECK( ret && count == 2, "%d %lu", ret, count );
    for (i = 0; ret && i < count; i++)
    {
        CHECK( sessions[i].SessionId == i, "%lu", sessions[i].SessionId );
        CHECK( sessions[i].State == (i ? WTSActive : WTSDisconnected), "%d", sessions[i].State );
        CHECK( !wcscmp( sessions[i].pWinStationName, i ? L"Console" : L"Services" ), "%ls", sessions[i].pWinStationName );
        ret = WTSQuerySessionInformationW( NULL, i, WTSConnectState, (WCHAR **)&state, &size );
        CHECK( ret && *state == (i ? WTSActive : WTSDisconnected), "%d %lu", ret, *state );
        WTSFreeMemory( state );
    }
    WTSFreeMemory( sessions );
    ret = WTSQuerySessionInformationW( NULL, 7, WTSConnectState, (WCHAR **)&state, &size );
    CHECK( !ret && GetLastError() == ERROR_FILE_NOT_FOUND, "%d, error %lu", ret, GetLastError() );
    /* only for services */
    ret = WTSQueryUserToken( 1, &token );
    CHECK( !ret && GetLastError() == ERROR_PRIVILEGE_NOT_HELD, "%d, error %lu", ret, GetLastError() );
}

static void test_failure( void )
{
    WCHAR command[MAX_PATH + 100];
    SC_ACTION list[] = { { SC_ACTION_RESTART, 100 }, { SC_ACTION_RUN_COMMAND, 100 }, { SC_ACTION_NONE, 0 } };
    SERVICE_FAILURE_ACTIONSW actions = { 3600, NULL, command, 3, list };
    SERVICE_FAILURE_ACTIONS_FLAG flag = { TRUE };
    SERVICE_STATUS state;
    BOOL ret;

    /* the command gets the number of failures */
    swprintf( command, ARRAYSIZE(command), L"cmd /c <nul (set /p x=%%1%%)>>\"%ls\"", log_path );
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions );
    CHECK( ret, "error %lu", GetLastError() );
    DeleteFileW( log_path );

    ret = StartServiceW( service, 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_log( "s", 120000 ), "log '%s'", read_log() );

    /* it comes back after the first failure */
    wait_state( service, SERVICE_RUNNING, 60000 );
    ControlService( service, 200, &state );
    CHECK( wait_log( "ss", 120000 ), "log '%s'", read_log() );
    CHECK( wait_state( service, SERVICE_RUNNING, 60000 ) == SERVICE_RUNNING, "not running" );

    /* after the second one there is a command */
    ControlService( service, 200, &state );
    CHECK( wait_log( "ss2", 120000 ), "log '%s'", read_log() );
    CHECK( wait_state( service, SERVICE_STOPPED, 1000 ) == SERVICE_STOPPED, "not stopped" );
    QueryServiceStatus( service, &state );
    CHECK( state.dwWin32ExitCode == ERROR_PROCESS_ABORTED, "error %lu", state.dwWin32ExitCode );

    /* and nothing any more */
    ret = StartServiceW( service, 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_log( "ss2s", 120000 ), "log '%s'", read_log() );
    wait_state( service, SERVICE_RUNNING, 60000 );
    ControlService( service, 200, &state );
    CHECK( wait_state( service, SERVICE_STOPPED, 60000 ) == SERVICE_STOPPED, "not stopped" );
    Sleep( 3000 );
    CHECK( !strcmp( read_log(), "ss2s" ), "log '%s'", read_log() );

    /* a service that stops with an error hasn't failed, unless somebody says that */
    actions.cActions = 1;
    actions.dwResetPeriod = 0;
    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions );
    CHECK( ret, "error %lu", GetLastError() );
    ret = StartServiceW( service, 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_log( "ss2ss", 120000 ), "log '%s'", read_log() );
    wait_state( service, SERVICE_RUNNING, 60000 );
    ControlService( service, 201, &state );
    CHECK( wait_state( service, SERVICE_STOPPED, 60000 ) == SERVICE_STOPPED, "not stopped" );
    Sleep( 5000 );
    CHECK( !strcmp( read_log(), "ss2ss" ), "log '%s'", read_log() );

    ret = ChangeServiceConfig2W( service, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, &flag );
    CHECK( ret, "error %lu", GetLastError() );
    ret = StartServiceW( service, 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_log( "ss2sss", 120000 ), "log '%s'", read_log() );
    wait_state( service, SERVICE_RUNNING, 60000 );
    ControlService( service, 201, &state );
    CHECK( wait_log( "ss2ssss", 120000 ), "log '%s'", read_log() );

    /* who stops it doesn't want it back */
    wait_state( service, SERVICE_RUNNING, 60000 );
    ret = ControlService( service, SERVICE_CONTROL_STOP, &state );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( service, SERVICE_STOPPED, 60000 ) == SERVICE_STOPPED, "not stopped" );
    Sleep( 3000 );
    CHECK( !strcmp( read_log(), "ss2ssss" ), "log '%s'", read_log() );
}

static void set_driver_value( const WCHAR *name, const WCHAR *value, DWORD data )
{
    WCHAR key[100];
    LONG ret;

    swprintf( key, ARRAYSIZE(key), L"SYSTEM\\CurrentControlSet\\Services\\%ls", name );
    ret = RegSetKeyValueW( HKEY_LOCAL_MACHINE, key, value, REG_DWORD, &data, sizeof(data) );
    CHECK( !ret, "error %ld", ret );
}

/* A driver may need longer to start than the service manager waits.  Its answer still comes, but isn't the one to
 * what the manager has asked the same process for since then. */
static void test_slow_driver( void )
{
    static const WCHAR *const names[] = { L"LswTestSlow0", L"LswTestSlow1", L"LswTestSlow2" };
    static const GUID class = { 0x6c737773, 0x1f2a, 0x4c5b, { 0x9d, 0x3e, 0x52, 0x11, 0x7a, 0x60, 0x3c, 0x81 } };
    SP_DEVINFO_DATA device = { sizeof(device) };
    HDEVINFO set;
    WCHAR driver[MAX_PATH], paths[ARRAYSIZE(names)][MAX_PATH];
    SC_HANDLE drivers[ARRAYSIZE(names)];
    SERVICE_STATUS state;
    unsigned int i, j;
    BOOL ret;

    GetModuleFileNameW( NULL, driver, MAX_PATH );
    swprintf( wcsrchr( driver, '\\' ) + 1, 20, L"testslow%u.sys", (unsigned int)sizeof(void *) * 8 );
    for (i = 0; i < ARRAYSIZE(names); i++)
    {
        /* a process loads a file only once */
        GetTempPathW( MAX_PATH, paths[i] );
        wcscat( paths[i], names[i] );
        wcscat( paths[i], L".sys" );
        ret = CopyFileW( driver, paths[i], FALSE );
        CHECK( ret, "error %lu", GetLastError() );
        if ((drivers[i] = OpenServiceW( manager, names[i], SERVICE_ALL_ACCESS )))  /* of an earlier run */
        {
            DeleteService( drivers[i] );
            CloseServiceHandle( drivers[i] );
        }
        /* those of a group are in one process; each needs the one before */
        drivers[i] = CreateServiceW( manager, names[i], NULL, SERVICE_ALL_ACCESS, SERVICE_KERNEL_DRIVER,
                                     SERVICE_DEMAND_START, SERVICE_ERROR_IGNORE, paths[i], L"LswTestSlow", NULL,
                                     i == 2 ? L"LswTestSlow1\0" : NULL, NULL, NULL );
        CHECK( drivers[i] != NULL, "error %lu", GetLastError() );
    }
    ret = StartServiceW( drivers[0], 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );

    for (i = 0; i < 2; i++)
    {
        /* the slow one fails and the other one doesn't, and the other way round */
        set_driver_value( names[1], L"Delay", 12000 );
        set_driver_value( names[1], L"Status", i ? 0 : 0xc00000bb /* STATUS_NOT_SUPPORTED */ );
        set_driver_value( names[2], L"Status", i ? 0xc0000022 /* STATUS_ACCESS_DENIED */ : 0 );
        SetLastError( 0xdeadbeef );
        ret = StartServiceW( drivers[2], 0, NULL );
        if (!i) CHECK( ret, "error %lu", GetLastError() );
        else CHECK( !ret && GetLastError() == ERROR_ACCESS_DENIED, "%d, error %lu", ret, GetLastError() );

        /* the service manager is still there, and so is the process */
        for (j = 0; j < 20; j++)
        {
            ret = QueryServiceStatus( drivers[0], &state );
            CHECK( ret, "error %lu", GetLastError() );
            CHECK( state.dwCurrentState == SERVICE_RUNNING, "state %lu", state.dwCurrentState );
            Sleep( 10 );
        }
        /* a driver that has started late can be stopped like any other */
        CHECK( wait_state( drivers[2 - i], SERVICE_RUNNING, 5000 ) == SERVICE_RUNNING, "not running" );
        CHECK( wait_state( drivers[1 + i], SERVICE_STOPPED, 5000 ) == SERVICE_STOPPED, "not stopped" );
        ret = ControlService( drivers[2 - i], SERVICE_CONTROL_STOP, &state );
        CHECK( ret, "error %lu", GetLastError() );
        CHECK( wait_state( drivers[2 - i], SERVICE_STOPPED, 5000 ) == SERVICE_STOPPED, "not stopped" );
    }

    /* the driver has started, but needs too long for a device: nobody waits for that */
    set = SetupDiCreateDeviceInfoList( &class, NULL );
    ret = SetupDiCreateDeviceInfoW( set, names[1], &class, NULL, NULL, DICD_GENERATE_ID, &device );
    CHECK( ret, "error %lu", GetLastError() );
    ret = SetupDiSetDeviceRegistryPropertyW( set, &device, SPDRP_SERVICE, (const BYTE *)names[1],
                                             (wcslen( names[1] ) + 1) * sizeof(WCHAR) );
    CHECK( ret, "error %lu", GetLastError() );
    ret = SetupDiCallClassInstaller( DIF_REGISTERDEVICE, set, &device );
    CHECK( ret, "error %lu", GetLastError() );
    set_driver_value( names[1], L"Delay", 0 );
    set_driver_value( names[1], L"DeviceDelay", 12000 );
    ret = StartServiceW( drivers[1], 0, NULL );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( drivers[1], SERVICE_RUNNING, 20000 ) == SERVICE_RUNNING, "not running" );
    ret = ControlService( drivers[1], SERVICE_CONTROL_STOP, &state );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( drivers[1], SERVICE_STOPPED, 5000 ) == SERVICE_STOPPED, "not stopped" );
    ret = SetupDiCallClassInstaller( DIF_REMOVE, set, &device );
    CHECK( ret, "error %lu", GetLastError() );
    SetupDiDestroyDeviceInfoList( set );

    ret = ControlService( drivers[0], SERVICE_CONTROL_STOP, &state );
    CHECK( ret, "error %lu", GetLastError() );
    CHECK( wait_state( drivers[0], SERVICE_STOPPED, 5000 ) == SERVICE_STOPPED, "not stopped" );
    for (i = 0; i < ARRAYSIZE(names); i++)
    {
        ret = DeleteService( drivers[i] );
        CHECK( ret, "error %lu", GetLastError() );
        CloseServiceHandle( drivers[i] );
        DeleteFileW( paths[i] );
    }
}

int main( void )
{
    WCHAR path[MAX_PATH], command[2 * MAX_PATH + 32], **argv;
    int argc;

    setvbuf( stdout, NULL, _IONBF, 0 );
    argv = CommandLineToArgvW( GetCommandLineW(), &argc );
    if (argc >= 3 && !wcscmp( argv[1], L"service" ))
    {
        WCHAR name[] = L"";
        SERVICE_TABLE_ENTRYW table[] = { { name, service_main }, { NULL, NULL } };

        wcscpy( log_path, argv[2] );
        if (argc > 3) lstrcpynW( kind, argv[3], ARRAYSIZE(kind) );
        if (!StartServiceCtrlDispatcherW( table )) return 1;
        /* the next service with this name doesn't have to wait for the end of the process */
        if (!wcscmp( kind, L"account" )) Sleep( 1000 );
        return 0;
    }

    if (argc >= 4 && !wcscmp( argv[1], L"whoami" ))
    {
        wcscpy( log_path, argv[2] );
        write_identity( argv[3] );
        return 0;
    }

    GetTempPathW( MAX_PATH, log_path );
    wcscat( log_path, L"lsw-services.txt" );
    GetModuleFileNameW( NULL, path, MAX_PATH );
    swprintf( command, ARRAYSIZE(command), L"\"%ls\" service \"%ls\"", path, log_path );

    manager = OpenSCManagerW( NULL, NULL, SC_MANAGER_ALL_ACCESS );
    if ((service = OpenServiceW( manager, NAME, SERVICE_ALL_ACCESS )))  /* of an earlier run */
    {
        SERVICE_STATUS state;

        ControlService( service, SERVICE_CONTROL_STOP, &state );
        DeleteService( service );
        CloseServiceHandle( service );
        Sleep( 1000 );
    }
    service = CreateServiceW( manager, NAME, L"LSW's test service", SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS,
                              SERVICE_DEMAND_START, SERVICE_ERROR_IGNORE, command, NULL, NULL, NULL, NULL, NULL );
    CHECK( service != NULL, "error %lu", GetLastError() );
    if (service)
    {
        RUN( test_settings );
        RUN( test_security );
        test_dependents( command );
        test_net( command );
        test_accounts( command );
        RUN( test_failure );
        RUN( test_slow_driver );
        CHECK( DeleteService( service ), "error %lu", GetLastError() );
        CloseServiceHandle( service );
    }
    CloseServiceHandle( manager );
    DeleteFileW( log_path );
    return finish( "services" );
}
