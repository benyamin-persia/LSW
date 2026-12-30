/* SPDX-License-Identifier: LGPL-2.1-or-later
 *
 * Pseudo consoles and the terminal emulation of conhost.
 *
 * A child process writes text with escape sequences to its console. What the
 * console sends to the pseudo terminal is shown by a small terminal here, and
 * its screen has to look like the one of a second terminal that gets the
 * original text, and like the screen buffer that the child can read.
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wintest.h"

#ifndef ENABLE_VIRTUAL_TERMINAL_INPUT
#define ENABLE_VIRTUAL_TERMINAL_INPUT 0x0200
#endif
#ifndef ENABLE_VIRTUAL_TERMINAL_PROCESSING
#define ENABLE_VIRTUAL_TERMINAL_PROCESSING 0x0004
#endif
#ifndef PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE
#define PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE 0x00020016
#endif

typedef VOID *HPCON_;
static HRESULT (WINAPI *pCreatePseudoConsole)( COORD, HANDLE, HANDLE, DWORD, HPCON_ * );
static HRESULT (WINAPI *pResizePseudoConsole)( HPCON_, COORD );
static void (WINAPI *pClosePseudoConsole)( HPCON_ );
static BOOL (WINAPI *pInitializeProcThreadAttributeList)( void *, DWORD, DWORD, SIZE_T * );
static BOOL (WINAPI *pUpdateProcThreadAttribute)( void *, DWORD, DWORD_PTR, void *, SIZE_T, void *, SIZE_T * );

/* ------------------------------------------------------------------------- */
/* a small terminal */

#define MAXW 100
#define MAXH 60

#define F_BOLD 1
#define F_FAINT 2
#define F_ITALIC 4
#define F_UNDER 8
#define F_REVERSE 16
#define F_STRIKE 32

struct attr { unsigned int fg, bg, flags; };    /* color 0 = default, 1 + n = palette, 0x2rrggbb = rgb */
struct cell { WCHAR text[8]; int width; struct attr attr; };  /* width 0 = second half */

struct term
{
    int w, h, x, y, wrap, top, bottom;
    struct attr attr;
    struct { int x, y, wrap; struct attr attr; } saved[2];  /* for both screens */
    struct cell cells[MAXH][MAXW], main[MAXH][MAXW];
    int alt, visible, autowrap;
    unsigned int modes;
    WCHAR title[128];
    int newline;                    /* \n goes to the first column, as in the console */
    int state, len;
    char buf[512];
    unsigned int cp, cpleft, bad;
};

static void t_blank( struct term *t, struct cell *c )
{
    memset( c, 0, sizeof(*c) );
    c->text[0] = ' ';
    c->width = 1;
    c->attr.bg = t->attr.bg;
}

/* the rest of a wide character keeps its colors in the console, but other terminals do that differently */
static void t_split( struct term *t, struct cell *c )
{
    struct attr attr = c->attr;

    t_blank( t, c );
    if (t->newline) c->attr = attr;
}

static void t_erase( struct term *t, int y, int from, int to )
{
    if (from > 0 && from < t->w && !t->cells[y][from].width) t_split( t, &t->cells[y][from - 1] );
    if (to > 0 && to < min( t->w, MAXW ) && !t->cells[y][to].width) t_split( t, &t->cells[y][to] );
    for (; from < to; from++) t_blank( t, &t->cells[y][from] );
}

static void t_init( struct term *t, int w, int h, int newline )
{
    int y;

    memset( t, 0, sizeof(*t) );
    t->w = w;
    t->h = h;
    t->bottom = h - 1;
    t->newline = newline;
    t->visible = t->autowrap = 1;
    for (y = 0; y < MAXH; y++) t_erase( t, y, 0, MAXW );
}

static void t_scroll( struct term *t, int top, int bottom, int n )
{
    int y;

    if (n > bottom - top + 1) n = bottom - top + 1;
    if (-n > bottom - top + 1) n = -(bottom - top + 1);
    if (n > 0)
    {
        for (y = top; y + n <= bottom; y++) memcpy( t->cells[y], t->cells[y + n], sizeof(t->cells[y]) );
        for (; y <= bottom; y++) t_erase( t, y, 0, MAXW );
    }
    else if (n < 0)
    {
        for (y = bottom; y + n >= top; y--) memcpy( t->cells[y], t->cells[y + n], sizeof(t->cells[y]) );
        for (; y >= top; y--) t_erase( t, y, 0, MAXW );
    }
}

static void t_down( struct term *t )
{
    if (t->y == t->bottom) t_scroll( t, t->top, t->bottom, 1 );
    else if (t->y < t->h - 1) t->y++;
}

static int cp_width( unsigned int cp )
{
    if (cp >= 0x300 && cp < 0x370) return 0;
    if ((cp >= 0x3000 && cp < 0xa000) || (cp >= 0xac00 && cp < 0xd7a4) || (cp >= 0x1f300 && cp < 0x1fb00)) return 2;
    return 1;
}

static void t_char( struct term *t, unsigned int cp )
{
    int width = cp_width( cp ), i;
    struct cell *c;
    WCHAR str[3] = { 0 };

    if (cp < 0x10000) str[0] = cp;
    else
    {
        str[0] = 0xd7c0 + (cp >> 10);
        str[1] = 0xdc00 + (cp & 0x3ff);
    }
    if (!width)
    {
        i = t->wrap ? t->x : t->x - 1;
        if (i < 0) return;
        if (!t->cells[t->y][i].width && i) i--;
        c = &t->cells[t->y][i];
        if (lstrlenW( c->text ) < 6) lstrcatW( c->text, str );
        return;
    }
    if (t->wrap || t->x + width > t->w)
    {
        if (t->autowrap)
        {
            if (!t->wrap) t_erase( t, t->y, t->x, t->w );
            t->x = 0;
            t_down( t );
        }
        else t->x = t->w - width;
        t->wrap = 0;
    }
    t_erase( t, t->y, t->x, t->x + width );
    c = &t->cells[t->y][t->x];
    lstrcpyW( c->text, str );
    c->width = width;
    c->attr = t->attr;
    if (width == 2)
    {
        c[1].text[0] = 0;
        c[1].width = 0;
        c[1].attr = t->attr;
    }
    t->x += width;
    if (t->x >= t->w)
    {
        t->x = t->w - 1;
        t->wrap = 1;
    }
}

static unsigned int t_color( int *p, int n, int *i )
{
    if (*i + 2 < n && p[*i + 1] == 5)
    {
        *i += 2;
        return 1 + p[*i];
    }
    if (*i + 4 < n && p[*i + 1] == 2)
    {
        *i += 4;
        return 0x2000000 | p[*i - 2] << 16 | p[*i - 1] << 8 | p[*i];
    }
    return 0;
}

static void t_sgr( struct term *t, int *p, int n )
{
    int i;

    for (i = 0; i < n; i++)
    {
        int v = p[i];

        if (!v) memset( &t->attr, 0, sizeof(t->attr) );
        else if (v == 1) t->attr.flags |= F_BOLD;
        else if (v == 2) t->attr.flags |= F_FAINT;
        else if (v == 3) t->attr.flags |= F_ITALIC;
        else if (v == 4) t->attr.flags |= F_UNDER;
        else if (v == 7) t->attr.flags |= F_REVERSE;
        else if (v == 9) t->attr.flags |= F_STRIKE;
        else if (v == 22) t->attr.flags &= ~(F_BOLD | F_FAINT);
        else if (v == 23) t->attr.flags &= ~F_ITALIC;
        else if (v == 24) t->attr.flags &= ~F_UNDER;
        else if (v == 27) t->attr.flags &= ~F_REVERSE;
        else if (v == 29) t->attr.flags &= ~F_STRIKE;
        else if (v >= 30 && v < 38) t->attr.fg = 1 + v - 30;
        else if (v == 38) t->attr.fg = t_color( p, n, &i );
        else if (v == 39) t->attr.fg = 0;
        else if (v >= 40 && v < 48) t->attr.bg = 1 + v - 40;
        else if (v == 48) t->attr.bg = t_color( p, n, &i );
        else if (v == 49) t->attr.bg = 0;
        else if (v >= 90 && v < 98) t->attr.fg = 9 + v - 90;
        else if (v >= 100 && v < 108) t->attr.bg = 9 + v - 100;
        else t->bad++;
    }
}

static void t_save( struct term *t )
{
    t->saved[t->alt].x = t->x;
    t->saved[t->alt].y = t->y;
    t->saved[t->alt].wrap = t->wrap;
    t->saved[t->alt].attr = t->attr;
}

static void t_restore( struct term *t )
{
    t->x = min( t->saved[t->alt].x, t->w - 1 );
    t->y = min( t->saved[t->alt].y, t->h - 1 );
    t->wrap = t->saved[t->alt].wrap;
    t->attr = t->saved[t->alt].attr;
}

static void t_csi( struct term *t )
{
    int p[16] = { 0 }, n = 1, i, v, y, priv = 0;
    char *s = t->buf, final = t->buf[t->len - 1];

    if (*s == '?')
    {
        priv = 1;
        s++;
    }
    for (; *s != final; s++)
    {
        if (*s >= '0' && *s <= '9') p[n - 1] = p[n - 1] * 10 + *s - '0';
        else if (*s == ';' && n < 16) n++;
        else if (*s == ' ') return;
        else break;
    }
    v = p[0] ? p[0] : 1;

    if (priv)
    {
        for (i = 0; i < n; i++)
        {
            int set = final == 'h';

            if (final != 'h' && final != 'l') break;
            switch (p[i])
            {
            case 7: t->autowrap = set; break;
            case 25: t->visible = set; break;
            case 9001: t->modes = (t->modes & ~1) | set; break;
            case 1004: t->modes = (t->modes & ~2) | set << 1; break;
            case 2004: t->modes = (t->modes & ~4) | set << 2; break;
            case 1000: t->modes = (t->modes & ~8) | set << 3; break;
            case 1002: t->modes = (t->modes & ~16) | set << 4; break;
            case 1003: t->modes = (t->modes & ~32) | set << 5; break;
            case 1006: t->modes = (t->modes & ~64) | set << 6; break;
            case 1049:
                if (t->alt == set) break;
                if (set)
                {
                    memcpy( t->main, t->cells, sizeof(t->main) );
                    t_save( t );
                    t->alt = 1;
                    for (y = 0; y < t->h; y++) t_erase( t, y, 0, MAXW );
                }
                else
                {
                    memcpy( t->cells, t->main, sizeof(t->main) );
                    t->alt = 0;
                    t_restore( t );
                }
                t->top = 0;
                t->bottom = t->h - 1;
                break;
            default: t->bad++;
            }
        }
        return;
    }

    switch (final)
    {
    case 'm': t_sgr( t, p, n ); return;
    case 'H':
        t->y = min( max( p[0], 1 ), t->h ) - 1;
        t->x = min( max( p[1], 1 ), t->w ) - 1;
        break;
    case 'A': t->y = max( t->y - v, t->y >= t->top ? t->top : 0 ); break;
    case 'B': t->y = min( t->y + v, t->y <= t->bottom ? t->bottom : t->h - 1 ); break;
    case 'C': t->x = min( t->x + v, t->w - 1 ); break;
    case 'D': t->x = max( t->x - v, 0 ); break;
    case 'G': t->x = min( v, t->w ) - 1; break;
    case 'd': t->y = min( v, t->h ) - 1; break;
    case 'J':
        if (p[0] == 3) return;
        if (p[0] == 0) t_erase( t, t->y, t->x, MAXW );
        if (p[0] == 1) t_erase( t, t->y, 0, t->x + 1 );
        for (y = p[0] ? 0 : t->y + 1; y < (p[0] == 1 ? t->y : t->h); y++) t_erase( t, y, 0, MAXW );
        break;
    case 'K': t_erase( t, t->y, p[0] ? 0 : t->x, p[0] == 1 ? t->x + 1 : MAXW ); break;
    case 'X': t_erase( t, t->y, t->x, min( t->x + v, t->w )); break;
    case 'P':
        v = min( v, t->w - t->x );
        t_erase( t, t->y, t->x, t->x + v );
        memmove( &t->cells[t->y][t->x], &t->cells[t->y][t->x + v], (t->w - t->x - v) * sizeof(struct cell) );
        for (i = t->w - v; i < t->w; i++) t_blank( t, &t->cells[t->y][i] );
        break;
    case '@':
        v = min( v, t->w - t->x );
        if (t->x && !t->cells[t->y][t->x].width)
        {
            t_split( t, &t->cells[t->y][t->x - 1] );
            t_split( t, &t->cells[t->y][t->x] );
        }
        if (v < t->w && !t->cells[t->y][t->w - v].width) t_erase( t, t->y, t->w - v, t->w );
        memmove( &t->cells[t->y][t->x + v], &t->cells[t->y][t->x], (t->w - t->x - v) * sizeof(struct cell) );
        for (i = t->x; i < t->x + v; i++) t_blank( t, &t->cells[t->y][i] );
        break;
    case 'L':
    case 'M':
        if (t->y < t->top || t->y > t->bottom) return;
        t_scroll( t, t->y, t->bottom, final == 'L' ? -v : v );
        t->x = 0;
        break;
    case 'S': t_scroll( t, t->top, t->bottom, v ); return;
    case 'T': t_scroll( t, t->top, t->bottom, -v ); return;
    case 'r':
        i = min( max( p[0], 1 ), t->h ) - 1;
        y = min( p[1] ? p[1] : t->h, t->h ) - 1;
        if (i >= y) return;
        t->top = i;
        t->bottom = y;
        t->x = t->y = 0;
        break;
    case 'c':
    case 'n':
    case 't':
        return;
    default:
        t->bad++;
        return;
    }
    t->wrap = 0;
}

static void t_byte( struct term *t, unsigned char ch )
{
    switch (t->state)
    {
    case 1:  /* after ESC */
        t->state = 0;
        t->len = 0;
        switch (ch)
        {
        case '[': t->state = 2; return;
        case ']': t->state = 3; return;
        case '7': t_save( t ); return;
        case '8': t_restore( t ); return;
        case 'D': t_down( t ); t->wrap = 0; return;
        case 'E': t->x = 0; t_down( t ); t->wrap = 0; return;
        case 'M':
            if (t->y == t->top) t_scroll( t, t->top, t->bottom, -1 );
            else if (t->y) t->y--;
            t->wrap = 0;
            return;
        }
        t->bad++;
        return;
    case 2:
        if (t->len < sizeof(t->buf) - 1) t->buf[t->len++] = ch;
        if (ch < '@') return;
        t->buf[t->len] = 0;
        t->state = 0;
        t_csi( t );
        return;
    case 3:
        if (ch == 7)
        {
            t->buf[t->len] = 0;
            t->state = 0;
            if (t->buf[0] == '0' && t->buf[1] == ';')
                MultiByteToWideChar( CP_UTF8, 0, t->buf + 2, -1, t->title, ARRAYSIZE(t->title) );
        }
        else if (t->len < sizeof(t->buf) - 1) t->buf[t->len++] = ch;
        return;
    }
    if (t->cpleft)
    {
        t->cp = t->cp << 6 | (ch & 0x3f);
        if (!--t->cpleft) t_char( t, t->cp );
        return;
    }
    if (ch >= 0xf0) { t->cp = ch & 7; t->cpleft = 3; }
    else if (ch >= 0xe0) { t->cp = ch & 15; t->cpleft = 2; }
    else if (ch >= 0xc0) { t->cp = ch & 31; t->cpleft = 1; }
    else if (ch >= ' ') t_char( t, ch );
    else if (ch == 0x1b) t->state = 1;
    else if (ch == '\r') t->x = t->wrap = 0;
    else if (ch == '\b')
    {
        if (t->x) t->x--;
        t->wrap = 0;
    }
    else if (ch == '\n')
    {
        if (t->newline) t->x = 0;
        t_down( t );
        t->wrap = 0;
    }
    else if (ch == '\t')
    {
        t->x = min( (t->x + 8) & ~7, t->w - 1 );
    }
    else if (ch != 7) t->bad++;
}

static void t_write( struct term *t, const char *str, int len )
{
    while (len--) t_byte( t, *str++ );
}

static void t_puts( struct term *t, const char *str )
{
    t_write( t, str, strlen( str ));
}

/* ------------------------------------------------------------------------- */
/* the child process */

enum request { REQ_NONE, REQ_WRITE, REQ_WRITEA, REQ_OUTMODE, REQ_INMODE, REQ_DUMP, REQ_INPUT, REQ_READ, REQ_COUNT,
               REQ_NEWBUF, REQ_OLDBUF, REQ_TITLE, REQ_CP, REQ_EXIT, REQ_HANDLER, REQ_ATTR };

struct shared
{
    LONG request, param;
    DWORD error;
    int len;
    WCHAR text[16384];
    CONSOLE_SCREEN_BUFFER_INFO info;
    CHAR_INFO cells[MAXW * MAXH];
    INPUT_RECORD records[1024];
    LONG ctrl;                      /* events that the handler got */
};

static struct shared *shared;
static HANDLE request_event, reply_event;
static LONG handler_result;

static BOOL WINAPI ctrl_handler( DWORD event )
{
    InterlockedOr( &shared->ctrl, 1 << event );
    return handler_result;
}

static int run_child( int argc, char **argv )
{
    HANDLE mapping, in, out, first;
    DWORD count;

    mapping       = (HANDLE)(ULONG_PTR)strtoul( argv[2], NULL, 16 );
    request_event = (HANDLE)(ULONG_PTR)strtoul( argv[3], NULL, 16 );
    reply_event   = (HANDLE)(ULONG_PTR)strtoul( argv[4], NULL, 16 );
    if (!(shared = MapViewOfFile( mapping, FILE_MAP_ALL_ACCESS, 0, 0, 0 ))) return 1;
    in  = CreateFileA( "CONIN$", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, 0 );
    out = first = CreateFileA( "CONOUT$", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, 0 );
    SetEvent( reply_event );

    for (;;)
    {
        BOOL ret = TRUE;

        WaitForSingleObject( request_event, INFINITE );
        switch (shared->request)
        {
        case REQ_WRITE:
            ret = WriteConsoleW( out, shared->text, shared->len, &count, NULL ) && count == shared->len;
            break;
        case REQ_WRITEA:
            ret = WriteFile( out, shared->text, shared->len, &count, NULL ) && count == shared->len;
            break;
        case REQ_OUTMODE: ret = SetConsoleMode( out, shared->param ); break;
        case REQ_INMODE: ret = SetConsoleMode( in, shared->param ); break;
        case REQ_CP: ret = SetConsoleOutputCP( shared->param ); break;
        case REQ_ATTR: ret = SetConsoleTextAttribute( out, shared->param ); break;
        case REQ_TITLE: ret = SetConsoleTitleW( shared->text ); break;
        case REQ_DUMP:
            if ((ret = GetConsoleScreenBufferInfo( out, &shared->info )))
            {
                SMALL_RECT rect = shared->info.srWindow;
                COORD size = { rect.Right - rect.Left + 1, rect.Bottom - rect.Top + 1 }, pos = { 0, 0 };

                ret = ReadConsoleOutputW( out, shared->cells, size, pos, &rect );
            }
            break;
        case REQ_INPUT:  /* get the events until none come for some time */
            shared->len = 0;
            while (shared->len < ARRAYSIZE(shared->records) && !WaitForSingleObject( in, shared->param ))
            {
                if (!ReadConsoleInputW( in, shared->records + shared->len, ARRAYSIZE(shared->records) - shared->len, &count )) break;
                shared->len += count;
            }
            break;
        case REQ_READ:
            ret = ReadConsoleW( in, shared->text, shared->param, &count, NULL );
            shared->text[count] = 0;
            shared->len = count;
            break;
        case REQ_NEWBUF:
            out = CreateConsoleScreenBuffer( GENERIC_READ | GENERIC_WRITE, 0, NULL, CONSOLE_TEXTMODE_BUFFER, NULL );
            ret = SetConsoleActiveScreenBuffer( out );
            break;
        case REQ_OLDBUF:
            ret = SetConsoleActiveScreenBuffer( first );
            CloseHandle( out );
            out = first;
            break;
        case REQ_HANDLER:
            handler_result = shared->param;
            ret = SetConsoleCtrlHandler( ctrl_handler, TRUE );
            break;
        case REQ_EXIT:
            return shared->param;
        }
        shared->error = ret ? 0 : GetLastError() ? GetLastError() : ~0u;
        SetEvent( reply_event );
    }
}

/* the program that conhost.exe starts: writes the size of the console until it is 50 columns wide */
static int run_size_child( void )
{
    HANDLE out = GetStdHandle( STD_OUTPUT_HANDLE );
    CONSOLE_SCREEN_BUFFER_INFO info;
    char text[64];
    DWORD count;
    int i;

    for (i = 0; i < 500; i++)
    {
        if (!GetConsoleScreenBufferInfo( out, &info )) return 1;
        if (!i || info.dwSize.X == 50)
        {
            sprintf( text, "size %dx%d\r\n", info.dwSize.X, info.dwSize.Y );
            if (!WriteFile( out, text, strlen( text ), &count, NULL )) return 2;
        }
        if (info.dwSize.X == 50) return 5;
        Sleep( 20 );
    }
    return 3;
}

/* ------------------------------------------------------------------------- */
/* the parent process */

static HPCON_ console;
static HANDLE pty_in, pty_out, child_process;
static DWORD child_pid;
static struct term shown, wanted;
static char output[262144];         /* everything the console has written since the last check */
static int output_len;

static DWORD WINAPI close_thread( void *arg )
{
    pClosePseudoConsole( console );
    return 0;
}

static void start_request( int request )
{
    shared->request = request;
    SetEvent( request_event );
}

static BOOL wait_request( DWORD timeout )
{
    HANDLE handles[2] = { reply_event, child_process };
    BOOL ret = WaitForMultipleObjects( 2, handles, FALSE, timeout ) == WAIT_OBJECT_0;

    CHECK( ret, "request %ld didn't end", shared->request );
    if (ret) CHECK( !shared->error, "request %ld failed %lu", shared->request, shared->error );
    return ret;
}

static void read_output( void )
{
    DWORD avail, count;

    for (;;)
    {
        if (output_len >= sizeof(output) - 4096) output_len = 0;
        if (!PeekNamedPipe( pty_out, NULL, 0, NULL, &avail, NULL ) || !avail) break;
        if (!ReadFile( pty_out, output + output_len, min( avail, sizeof(output) - 1 - output_len ), &count, NULL )) break;
        t_write( &shown, output + output_len, count );
        output_len += count;
    }
    output[output_len] = 0;
}

static BOOL request( int req, int param )
{
    HANDLE handles[2] = { reply_event, child_process };
    int i;

    shared->param = param;
    start_request( req );
    /* the console waits while the pipe is full */
    for (i = 0; i < 2000; i++)
    {
        if (WaitForMultipleObjects( 2, handles, FALSE, 10 ) != WAIT_TIMEOUT) break;
        read_output();
    }
    CHECK( i < 2000 && WaitForSingleObject( child_process, 0 ), "request %d didn't end", req );
    CHECK( !shared->error, "request %d failed %lu", req, shared->error );
    return i < 2000 && !shared->error;
}

static void start_console( int w, int h, DWORD flags )
{
    HANDLE child_in, child_out, mapping;
    SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
    STARTUPINFOEXA si = {{ sizeof(si) }};
    PROCESS_INFORMATION pi;
    COORD size = { w, h };
    char path[MAX_PATH], cmdline[MAX_PATH * 2], list[256];
    SIZE_T list_size = sizeof(list);
    HRESULT hr;
    BOOL ret;

    CreatePipe( &child_in, &pty_in, NULL, 0 );
    CreatePipe( &pty_out, &child_out, NULL, 1 << 20 );
    hr = pCreatePseudoConsole( size, child_in, child_out, flags, &console );
    CHECK( hr == S_OK, "got %08lx", hr );
    CloseHandle( child_in );
    CloseHandle( child_out );

    mapping = CreateFileMappingA( INVALID_HANDLE_VALUE, &sa, PAGE_READWRITE, 0, sizeof(*shared), NULL );
    shared = MapViewOfFile( mapping, FILE_MAP_ALL_ACCESS, 0, 0, 0 );
    request_event = CreateEventA( &sa, FALSE, FALSE, NULL );
    reply_event   = CreateEventA( &sa, FALSE, FALSE, NULL );

    GetModuleFileNameA( NULL, path, sizeof(path) );
    sprintf( cmdline, "\"%s\" child %lx %lx %lx", path, (long)(ULONG_PTR)mapping, (long)(ULONG_PTR)request_event,
             (long)(ULONG_PTR)reply_event );
    si.lpAttributeList = (void *)list;
    pInitializeProcThreadAttributeList( si.lpAttributeList, 1, 0, &list_size );
    pUpdateProcThreadAttribute( si.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, console, sizeof(console), NULL, NULL );
    ret = CreateProcessA( NULL, cmdline, NULL, NULL, TRUE, EXTENDED_STARTUPINFO_PRESENT, NULL, NULL, &si.StartupInfo, &pi );
    CHECK( ret, "CreateProcess failed %lu", GetLastError() );
    CloseHandle( pi.hThread );
    CloseHandle( mapping );
    child_process = pi.hProcess;
    child_pid = pi.dwProcessId;

    t_init( &shown, w, h, 0 );
    t_init( &wanted, w, h, 1 );
    wait_request( 20000 );
    request( REQ_OUTMODE, ENABLE_PROCESSED_OUTPUT | ENABLE_WRAP_AT_EOL_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING );
}

static DWORD stop_console( void )
{
    HANDLE thread;
    DWORD code = 0;
    int i;

    /* the output has to be read until the console is closed */
    thread = CreateThread( NULL, 0, close_thread, NULL, 0, NULL );
    for (i = 0; i < 1500 && WaitForSingleObject( thread, 10 ); i++) read_output();
    CHECK( i < 1500, "ClosePseudoConsole didn't return" );
    read_output();
    CHECK( !WaitForSingleObject( child_process, 5000 ), "the program is still running" );
    GetExitCodeProcess( child_process, &code );
    CloseHandle( thread );
    CloseHandle( child_process );
    CloseHandle( pty_in );
    CloseHandle( pty_out );
    CloseHandle( request_event );
    CloseHandle( reply_event );
    return code;
}

static const char *escaped( const char *str, int len )
{
    static char buf[4096];
    char *p = buf;

    for (; len > 0 && p < buf + sizeof(buf) - 8; len--, str++)
    {
        if (*str == 0x1b) p += sprintf( p, "\\e" );
        else if (*str == '\n') p += sprintf( p, "\\n" );
        else if (*str == '\r') p += sprintf( p, "\\r" );
        else if ((unsigned char)*str < ' ') p += sprintf( p, "\\x%02x", *str );
        else *p++ = *str;
    }
    *p = 0;
    return buf;
}

static BOOL same_attr( const struct cell *a, const struct cell *b )
{
    struct attr x = a->attr, y = b->attr;

    if (a->width == 1 && a->text[0] == ' ')
    {
        /* the color of a blank can't be seen */
        if (!((x.flags | y.flags) & (F_UNDER | F_REVERSE | F_STRIKE)))
            return x.bg == y.bg;
        if (!((x.flags | y.flags) & (F_UNDER | F_STRIKE)))
            return x.flags & y.flags & F_REVERSE ? x.fg == y.fg : FALSE;
    }
    return !memcmp( &x, &y, sizeof(x) );
}

static char last_text[4096];
static struct { int x, y, wrap; } before;

/* compare the two terminals with each other and with the contents of the screen buffer */
static BOOL compare( const char *name, const char *text, int len )
{
    BOOL ok = TRUE;
    int x, y;

    read_output();
    for (y = 0; y < wanted.h && ok; y++)
    {
        for (x = 0; x < wanted.w && ok; x++)
        {
            struct cell *a = &shown.cells[y][x], *b = &wanted.cells[y][x];

            if (a->width == b->width && (!a->width || (!lstrcmpW( a->text, b->text ) && same_attr( a, b )))) continue;
            CHECK( FALSE, "%s: cell %d,%d is U+%04x/%d width %d attr %x/%x/%x instead of U+%04x/%d width %d attr %x/%x/%x", name, x, y,
                   a->text[0], lstrlenW( a->text ), a->width, a->attr.fg, a->attr.bg, a->attr.flags,
                   b->text[0], lstrlenW( b->text ), b->width, b->attr.fg, b->attr.bg, b->attr.flags );
            ok = FALSE;
        }
    }
    if (ok && (shown.x != wanted.x || shown.y != wanted.y))
    {
        CHECK( FALSE, "%s: cursor at %d,%d instead of %d,%d", name, shown.x, shown.y, wanted.x, wanted.y );
        ok = FALSE;
    }
    if (shown.bad || wanted.bad)
    {
        CHECK( FALSE, "%s: %u, %u unknown sequences", name, shown.bad, wanted.bad );
        ok = FALSE;
        shown.bad = wanted.bad = 0;
    }
    if (ok && request( REQ_DUMP, 0 ))
    {
        for (y = 0; y < wanted.h && ok; y++)
        {
            for (x = 0; x < wanted.w && ok; x++)
            {
                CHAR_INFO *a = &shared->cells[y * (shared->info.srWindow.Right - shared->info.srWindow.Left + 1) + x];
                struct cell *b = &wanted.cells[y][x];

                if (!b->width || lstrlenW( b->text ) > 1) continue;
                if (a->Char.UnicodeChar == b->text[0] && !(a->Attributes & COMMON_LVB_LEADING_BYTE) == (b->width == 1)) continue;
                CHECK( FALSE, "%s: %d,%d of the screen buffer is %04x attr %04x instead of %04x", name, x, y,
                       a->Char.UnicodeChar, a->Attributes, b->text[0] );
                ok = FALSE;
            }
        }
        if (shared->info.dwCursorPosition.X != wanted.x ||
            shared->info.dwCursorPosition.Y - shared->info.srWindow.Top != wanted.y)
        {
            CHECK( FALSE, "%s: cursor of the screen buffer %d,%d instead of %d,%d", name, shared->info.dwCursorPosition.X,
                   shared->info.dwCursorPosition.Y - shared->info.srWindow.Top, wanted.x, wanted.y );
            ok = FALSE;
        }
    }
    if (ok) CHECK( TRUE, "same" );
    else
    {
        printf( "    before %d,%d %d %s\n", before.x, before.y, before.wrap, escaped( last_text, strlen( last_text )));
        if (text) printf( "    text   %s\n", escaped( text, len ));
        printf( "    region %d-%d\n", wanted.top, wanted.bottom );
        printf( "    output %s\n", escaped( output, output_len ));
        fflush( stdout );
    }
    lstrcpynA( last_text, text ? text : "", min( len + 1, sizeof(last_text) ));
    before.x = wanted.x;
    before.y = wanted.y;
    before.wrap = wanted.wrap;
    output_len = 0;
    return ok;
}

static void write_text( const char *text, int len )
{
    shared->len = MultiByteToWideChar( CP_UTF8, 0, text, len, shared->text, ARRAYSIZE(shared->text) );
    request( REQ_WRITE, 0 );
    t_write( &wanted, text, len );
}

static void write_string( const char *text )
{
    write_text( text, strlen( text ));
}

static BOOL write_compare( const char *name, const char *text )
{
    write_string( text );
    return compare( name, text, strlen( text ));
}

static void reset( void )
{
    write_string( "\x1b[m\x1b[r\x1b[?7h\x1b[?25h\x1b[2J\x1b[H" );
}

static void test_output( void )
{
    static const struct { const char *name, *text; } tests[] =
    {
        { "text", "hello\r\nworld" },
        { "colors", "\x1b[31mred\x1b[42mgreen\x1b[0m normal \x1b[1;4;38;5;200mpink\x1b[24;38;2;1;2;3;48;2;200;100;50mrgb\x1b[m." },
        { "reverse", "\x1b[7mreverse\x1b[27m not \x1b[3;9mitalic\x1b[23;29m" },
        { "cursor", "\x1b[5;10Hfive\x1b[Aup\x1b[3Dleft\x1b[2Bdown\x1b[Gfirst\x1b[8dlast" },
        { "erase line", "0123456789\x1b[5D\x1b[K\r\nabcdefgh\x1b[4D\x1b[1K\r\nxyz\x1b[2K!" },
        { "erase page", "a\r\nb\r\nc\r\nd\x1b[2;1H\x1b[J" },
        { "erase above", "aaaa\r\nbbbb\r\ncccc\r\ndddd\x1b[2;2H\x1b[1J" },
        { "erase with color", "\x1b[44mabc\x1b[K\r\n\x1b[41m\x1b[J\x1b[m" },
        { "wrap", "0123456789012345678901234567890123456789abcde" },
        { "pending wrap", "0123456789012345678901234567890123456789\x1b[31m\rX" },
        { "no wrap", "\x1b[?7l0123456789012345678901234567890123456789abcde\x1b[?7h" },
        { "scroll", "1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n11\n12\n13" },
        { "scroll region", "1\n2\n3\n4\n5\n6\n7\n8\x1b[3;6r\x1b[6;1Hx\ny\nz\x1b[r" },
        { "reverse index", "1\n2\n3\x1b[H\x1bM\x1bMtop" },
        { "insert lines", "1\n2\n3\n4\n5\x1b[2;1H\x1b[2L\x1b[4;1H\x1b[M" },
        { "scroll up", "1\n2\n3\n4\n5\x1b[2S\x1b[1T" },
        { "insert chars", "abcdefgh\x1b[5D\x1b[3@\x1b[8G\x1b[2P\x1b[X" },
        { "wide", "\xe4\xb8\xad\xe6\x96\x87 abc \xf0\x9f\x98\x80\xf0\x9f\x98\x81." },
        { "split wide", "\xe4\xb8\xad\xe6\x96\x87\xe4\xb8\xad\x1b[2Gx\x1b[5Gy" },
        { "wide at the end", "\x1b[40G\xe4\xb8\xad|" },
        { "wide wrap", "\x1b[39G\xe4\xb8\xad|" },
        { "combining", "e\xcc\x81""a\xcc\x80o\xe4\xb8\xad\xcc\x81x" },
        { "combining at the end", "\x1b[40Ge\xcc\x81x" },
        { "tab", "a\tb\tc\x1b[8Gd" },
        { "save", "ab\x1b""7\x1b[32m\x1b[7;7Hxy\x1b""8cd" },
        { "alternate", "main\x1b[?1049h\x1b[3;3Halternate\x1b[?1049lback" },
        { "hidden cursor", "\x1b[?25labc" },
        { "blanks", "\x1b[41m     \x1b[m     \x1b[7m     \x1b[m     x" },
        { "backspace", "abc\b\bX\b\b\b\bY" },
        { "below the region", "\x1b[2;4r\x1b[10;1Ha\nb\nc" },
    };
    int i;

    for (i = 0; i < ARRAYSIZE(tests); i++)
    {
        reset();
        write_compare( tests[i].name, tests[i].text );
        CHECK( shown.visible == wanted.visible, "%s: visible %d", tests[i].name, shown.visible );
    }

    /* sequences can come in pieces */
    reset();
    write_string( "a\x1b" );
    write_string( "[3" );
    write_string( "1mb\x1b[" );
    write_string( "5;5Hc" );
    compare( "pieces", NULL, 0 );

    /* the same for the bytes of a character */
    reset();
    request( REQ_CP, CP_UTF8 );
    memcpy( shared->text, "x\xe4\xb8", 3 );
    shared->len = 3;
    request( REQ_WRITEA, 0 );
    memcpy( shared->text, "\xad\xf0\x9f", 3 );
    shared->len = 3;
    request( REQ_WRITEA, 0 );
    memcpy( shared->text, "\x98\x80y", 3 );
    shared->len = 3;
    request( REQ_WRITEA, 0 );
    t_puts( &wanted, "x\xe4\xb8\xad\xf0\x9f\x98\x80y" );
    compare( "split characters", NULL, 0 );
    request( REQ_CP, 437 );
}

static unsigned int seed;

static unsigned int rnd( unsigned int max )
{
    seed = seed * 1103515245 + 12345;
    return (seed >> 16) % max;
}

static int random_text( char *buf, int w, int h, BOOL wide )
{
    static const char *chars[] = { "\xe4\xb8\xad", "\xe6\x96\x87", "\xf0\x9f\x98\x80", "\xcc\x81", "\xc3\xa9", "\xe2\x82\xac" };
    static const char moves[] = "ABCDGdXP@LMST";
    static const char *simple[] = { "\r", "\n", "\r\n", "\b", "\t", "\x1bM", "\x1b""D", "\x1b""E", "\x1b""7", "\x1b""8", "\x1b[K", "\x1b[1K", "\x1b[2K",
                                    "\x1b[J", "\x1b[1J", "\x1b[2J", "\x1b[m", "\x1b[r", "\x1b[H" };
    char *p = buf;
    int i, count = 1 + rnd( 30 );

    while (count--)
    {
        switch (rnd( 8 ))
        {
        case 0:
        case 1:
        case 2:
            for (i = rnd( rnd( 6 ) ? 12 : 60 ); i > 0; i--) *p++ = rnd( 5 ) ? 'a' + rnd( 26 ) : ' ';
            break;
        case 3:
            if (wide) for (i = rnd( 6 ); i > 0; i--) p += sprintf( p, "%s", chars[rnd( ARRAYSIZE(chars) )] );
            break;
        case 4: p += sprintf( p, "\x1b[%d;%dH", rnd( h + 2 ), rnd( w + 2 )); break;
        case 5: p += sprintf( p, "%s", simple[rnd( ARRAYSIZE(simple) )] ); break;
        case 6:
            if (rnd( 8 )) p += sprintf( p, "\x1b[%d%c", rnd( 6 ), moves[rnd( sizeof(moves) - 1 )] );
            else p += sprintf( p, "\x1b[%d;%dr", rnd( h ), rnd( h + 1 ));
            break;
        case 7:
            switch (rnd( 6 ))
            {
            case 0: p += sprintf( p, "\x1b[%dm", 30 + rnd( 8 )); break;
            case 1: p += sprintf( p, "\x1b[%dm", 40 + rnd( 8 )); break;
            case 2: p += sprintf( p, "\x1b[48;5;%dm", rnd( 256 )); break;
            case 3: p += sprintf( p, "\x1b[38;2;%d;%d;%dm", rnd( 256 ), rnd( 256 ), rnd( 256 )); break;
            case 4: p += sprintf( p, "\x1b[%d;%dm", 1 + rnd( 4 ), rnd( 2 ) ? 7 : 9 ); break;
            case 5: p += sprintf( p, "\x1b[0;%dm", rnd( 2 ) ? 90 + rnd( 8 ) : 100 + rnd( 8 )); break;
            }
            break;
        }
    }
    return p - buf;
}

static void test_random( void )
{
    static char buf[65536];
    int i, len, count = getenv( "FUZZ" ) ? atoi( getenv( "FUZZ" )) : 300, bad = 0;

    reset();
    for (i = 0; i < count && bad < 3; i++)
    {
        char name[32];

        seed = i;
        len = random_text( buf, wanted.w, wanted.h, i & 1 );
        write_text( buf, len );
        sprintf( name, "random %d", i );
        if (!compare( name, buf, len ))
        {
            bad++;
            reset();
        }
    }
}

static void test_title( void )
{
    lstrcpyW( shared->text, L"title 1" );
    request( REQ_TITLE, 0 );
    read_output();
    CHECK( !lstrcmpW( shown.title, L"title 1" ), "got %ls", shown.title );
    write_string( "\x1b]0;title 2\x07" );
    read_output();
    CHECK( !lstrcmpW( shown.title, L"title 2" ), "got %ls", shown.title );
}

static void test_buffers( void )
{
    reset();
    write_compare( "first buffer", "first" );
    request( REQ_NEWBUF, 0 );
    request( REQ_OUTMODE, ENABLE_PROCESSED_OUTPUT | ENABLE_WRAP_AT_EOL_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING );
    t_puts( &wanted, "\x1b""7\x1b[m\x1b[2J\x1b[H" );
    compare( "second buffer", NULL, 0 );
    write_compare( "text in the second buffer", "second\x1b[4;4Hx" );
    request( REQ_OLDBUF, 0 );
    t_puts( &wanted, "\x1b[2J\x1b[Hfirst" );
    compare( "back to the first buffer", NULL, 0 );
}

static void show_events( const char *name )
{
    int i;

    printf( "    %s: %d events\n", name, shared->len );
    for (i = 0; i < shared->len; i++)
    {
        INPUT_RECORD *r = &shared->records[i];
        if (r->EventType == KEY_EVENT)
            printf( "      key %d vk %02x scan %02x char %04x state %lx count %d\n", r->Event.KeyEvent.bKeyDown,
                    r->Event.KeyEvent.wVirtualKeyCode, r->Event.KeyEvent.wVirtualScanCode, r->Event.KeyEvent.uChar.UnicodeChar,
                    r->Event.KeyEvent.dwControlKeyState, r->Event.KeyEvent.wRepeatCount );
        else if (r->EventType == MOUSE_EVENT)
            printf( "      mouse %d,%d buttons %lx state %lx flags %lx\n", r->Event.MouseEvent.dwMousePosition.X,
                    r->Event.MouseEvent.dwMousePosition.Y, r->Event.MouseEvent.dwButtonState,
                    r->Event.MouseEvent.dwControlKeyState, r->Event.MouseEvent.dwEventFlags );
        else printf( "      type %d\n", r->EventType );
    }
}

static void send_input( const char *str )
{
    DWORD count;
    WriteFile( pty_in, str, strlen( str ), &count, NULL );
}

/* get mouse and key events; modifier keys can come as events of their own */
static void get_events( DWORD timeout )
{
    int i, j;

    request( REQ_INPUT, timeout );
    for (i = j = 0; i < shared->len; i++)
    {
        if (shared->records[i].EventType == KEY_EVENT)
        {
            WORD vk = shared->records[i].Event.KeyEvent.wVirtualKeyCode;
            if (vk == VK_SHIFT || vk == VK_CONTROL || vk == VK_MENU) continue;
        }
        else if (shared->records[i].EventType != MOUSE_EVENT) continue;
        shared->records[j++] = shared->records[i];
    }
    shared->len = j;
}

static void test_input( void )
{
    static const struct { const char *str; WORD vk; WCHAR ch; DWORD state; } keys[] =
    {
        { "a", 'A', 'a', 0 },
        { "\x1b[A", VK_UP, 0, 0 },
        { "\x1bOB", VK_DOWN, 0, 0 },
        { "\x1b[1;5C", VK_RIGHT, 0, LEFT_CTRL_PRESSED },
        { "\x1b[15~", VK_F5, 0, 0 },
        { "\x1b[24;2~", VK_F12, 0, SHIFT_PRESSED },
        { "\x1b", VK_ESCAPE, 0x1b, 0 },
        { "\x1bx", 'X', 'x', LEFT_ALT_PRESSED },
        { "\x7f", VK_BACK, 8, 0 },
        { "\r", VK_RETURN, '\r', 0 },
        { "\x1b[65;30;97;1;0;1_\x1b[65;30;97;0;0;1_", 'A', 'a', 0 },
        { "\x1b[112;59;0;1;16;1_\x1b[112;59;0;0;16;1_", VK_F1, 0, SHIFT_PRESSED },
    };
    static const DWORD mode = ENABLE_PROCESSED_INPUT | ENABLE_MOUSE_INPUT | ENABLE_EXTENDED_FLAGS;
    INPUT_RECORD *r = shared->records;
    int i, n;

    request( REQ_INMODE, mode );
    read_output();
    CHECK( shown.modes & 32, "no mouse events requested" );
    send_input( "x" );  /* the first key takes longer, because the desktop starts then */
    for (n = 0; n < 60; n++)
    {
        get_events( 1000 );
        if (shared->len) break;
    }
    for (i = 0; i < ARRAYSIZE(keys); i++)
    {
        send_input( keys[i].str );
        /* the console waits for the rest of a sequence for a while */
        for (n = 0; n < 15; n++)
        {
            get_events( 200 );
            if (shared->len) break;
        }
        CHECK( shared->len == 2, "%d: got %d events", i, shared->len );
        if (shared->len != 2) show_events( escaped( keys[i].str, strlen( keys[i].str )));
        CHECK( r->EventType == KEY_EVENT && r->Event.KeyEvent.bKeyDown && r->Event.KeyEvent.wVirtualKeyCode == keys[i].vk &&
               r->Event.KeyEvent.uChar.UnicodeChar == keys[i].ch &&
               (r->Event.KeyEvent.dwControlKeyState & ~ENHANCED_KEY) == keys[i].state,
               "%d: vk %x char %x state %lx", i, r->Event.KeyEvent.wVirtualKeyCode, r->Event.KeyEvent.uChar.UnicodeChar,
               r->Event.KeyEvent.dwControlKeyState );
        CHECK( !r[1].Event.KeyEvent.bKeyDown, "%d: not released", i );
    }

    /* a sequence in two parts */
    send_input( "\x1b[1" );
    Sleep( 10 );
    send_input( ";5D" );
    get_events( 200 );
    CHECK( shared->len == 2 && r->Event.KeyEvent.wVirtualKeyCode == VK_LEFT, "got %d events, vk %x", shared->len,
           r->Event.KeyEvent.wVirtualKeyCode );

    send_input( "\x1b[<0;5;3M\x1b[<0;5;3m\x1b[<35;6;4M\x1b[<64;6;4M" );
    get_events( 200 );
    CHECK( shared->len == 4, "got %d mouse events", shared->len );
    CHECK( r[0].EventType == MOUSE_EVENT && r[0].Event.MouseEvent.dwButtonState == FROM_LEFT_1ST_BUTTON_PRESSED &&
           r[0].Event.MouseEvent.dwMousePosition.X == 4 && r[0].Event.MouseEvent.dwMousePosition.Y == 2, "wrong click" );
    CHECK( !r[1].Event.MouseEvent.dwButtonState, "not released" );
    CHECK( r[2].Event.MouseEvent.dwEventFlags == MOUSE_MOVED && r[2].Event.MouseEvent.dwMousePosition.X == 5, "not moved" );
    CHECK( r[3].Event.MouseEvent.dwEventFlags == MOUSE_WHEELED && (int)r[3].Event.MouseEvent.dwButtonState > 0, "no wheel" );

    request( REQ_INMODE, mode | ENABLE_QUICK_EDIT_MODE );
    read_output();
    CHECK( !(shown.modes & 32), "mouse events still requested" );
}

/* the characters that a program gets */
static void check_vt_input_( int line, const char *input, const WCHAR *expect )
{
    WCHAR text[256];
    int i, len = 0;

    send_input( input );
    get_events( 200 );
    for (i = 0; i < shared->len && len < 255; i++)
        if (shared->records[i].EventType == KEY_EVENT && shared->records[i].Event.KeyEvent.bKeyDown)
            text[len++] = shared->records[i].Event.KeyEvent.uChar.UnicodeChar;
    text[len] = 0;
    if (lstrcmpW( text, expect ))
    {
        char a[512], b[512], buf[1024];
        WideCharToMultiByte( CP_UTF8, 0, text, -1, a, sizeof(a), NULL, NULL );
        WideCharToMultiByte( CP_UTF8, 0, expect, -1, b, sizeof(b), NULL, NULL );
        strcpy( buf, escaped( a, strlen( a )));
        CHECK( FALSE, "line %d: got %s instead of %s", line, buf, escaped( b, strlen( b )));
    }
    else CHECK( TRUE, "same" );
}
#define check_vt_input( a, b ) check_vt_input_( __LINE__, a, b )

static void test_vt_input( void )
{
    request( REQ_INMODE, ENABLE_VIRTUAL_TERMINAL_INPUT | ENABLE_WINDOW_INPUT );
    get_events( 50 );

    check_vt_input( "abc", L"abc" );
    check_vt_input( "\x1b[A", L"\x1b[A" );
    check_vt_input( "\x1b[1;5C", L"\x1b[1;5C" );
    check_vt_input( "\x1b[15~", L"\x1b[15~" );
    check_vt_input( "\x1bOP", L"\x1bOP" );
    check_vt_input( "\x1bx", L"\x1bx" );
    check_vt_input( "\x1b", L"\x1b" );
    check_vt_input( "\x7f", L"\x7f" );
    check_vt_input( "\r", L"\r" );
    check_vt_input( "\x03", L"\x03" );
    check_vt_input( "\x01\x1a", L"\x01\x1a" );
    check_vt_input( "\xe4\xb8\xad\xf0\x9f\x98\x80", L"\x4e2d\xd83d\xde00" );
    check_vt_input( "\x1b[65;30;97;1;0;1_\x1b[65;30;97;0;0;1_", L"a" );
    check_vt_input( "\x1b[38;72;0;1;256;1_\x1b[38;72;0;0;256;1_", L"\x1b[A" );

    /* application cursor keys */
    write_string( "\x1b[?1h" );
    wanted.bad = 0;
    check_vt_input( "\x1b[A", L"\x1bOA" );
    check_vt_input( "\x1b[1;5A", L"\x1b[1;5A" );
    write_string( "\x1b[?1l" );
    wanted.bad = 0;
    check_vt_input( "\x1bOA", L"\x1b[A" );

    /* pasted text is marked if the program wants it */
    write_string( "\x1b[?2004h" );
    read_output();
    CHECK( shown.modes & 4, "pasted text isn't marked" );
    check_vt_input( "\x1b[200~text\x1b[201~", L"\x1b[200~text\x1b[201~" );
    write_string( "\x1b[?2004l" );

    /* mouse */
    write_string( "\x1b[?1000h\x1b[?1006h" );
    read_output();
    CHECK( (shown.modes & (8 | 64)) == (8 | 64), "modes %x", shown.modes );
    check_vt_input( "\x1b[<0;5;3M\x1b[<0;5;3m", L"\x1b[<0;5;3M\x1b[<0;5;3m" );
    check_vt_input( "\x1b[<65;1;1M", L"\x1b[<65;1;1M" );
    write_string( "\x1b[?1006l\x1b[?1000l" );
    read_output();
    CHECK( !(shown.modes & (8 | 64)), "modes %x", shown.modes );

    /* questions */
    reset();
    write_string( "\x1b[4;7H\x1b[6n" );
    check_vt_input( "", L"\x1b[4;7R" );
    write_string( "\x1b[5n" );
    check_vt_input( "", L"\x1b[0n" );
    read_output();
}

static void test_read( void )
{
    char buf[256];

    request( REQ_INMODE, ENABLE_PROCESSED_INPUT | ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_INSERT_MODE |
                         ENABLE_QUICK_EDIT_MODE | ENABLE_EXTENDED_FLAGS );
    get_events( 50 );
    reset();
    write_compare( "prompt", "prompt> " );

    /* line editing with wide characters */
    shared->param = 200;
    start_request( REQ_READ );
    send_input( "\xe4\xb8\xad\xe6\x96\x87""ab" );
    Sleep( 300 );
    t_puts( &wanted, "\xe4\xb8\xad\xe6\x96\x87""ab" );
    read_output();
    CHECK( shown.x == wanted.x && shown.y == wanted.y, "cursor %d,%d instead of %d,%d", shown.x, shown.y, wanted.x, wanted.y );
    send_input( "\x1b[D\x1b[D\x1b[D" );
    Sleep( 200 );
    read_output();
    CHECK( shown.x == 10, "cursor at %d", shown.x );
    send_input( "\x7f" );
    Sleep( 200 );
    read_output();
    CHECK( shown.x == 8 && shown.cells[0][8].text[0] == 0x6587 && shown.cells[0][10].text[0] == 'a', "cursor at %d, %04x, %04x",
           shown.x, shown.cells[0][8].text[0], shown.cells[0][10].text[0] );
    send_input( "\xf0\x9f\x98\x80\x1b[F!" );
    Sleep( 200 );
    send_input( "\r" );
    wait_request( 5000 );
    CHECK( !lstrcmpW( shared->text, L"\xd83d\xde00\x6587""ab!\r\n" ), "got %d characters: %04x %04x %04x", shared->len,
           shared->text[0], shared->text[1], shared->text[2] );
    wanted.cells[0][0].text[0] = 0;
    t_puts( &wanted, "\x1b[H\x1b[Jprompt> \xf0\x9f\x98\x80\xe6\x96\x87""ab!\n" );
    compare( "edited line", NULL, 0 );

    /* a line that is longer than the window */
    write_compare( "second prompt", "> " );
    memset( buf, 'x', 60 );
    strcpy( buf + 60, "\r" );
    shared->param = 200;
    start_request( REQ_READ );
    send_input( buf );
    wait_request( 5000 );
    CHECK( shared->len == 62, "got %d characters", shared->len );
    t_write( &wanted, buf, 60 );
    t_puts( &wanted, "\n" );
    compare( "long line", NULL, 0 );
}

static void resize( int w, int h )
{
    COORD size = { w, h };
    HRESULT hr;
    int i, y;

    /* what the console sends from now on is for the new size */
    read_output();
    shown.w = w;
    shown.h = h;
    shown.top = 0;
    shown.bottom = h - 1;
    hr = pResizePseudoConsole( console, size );
    CHECK( hr == S_OK, "got %08lx", hr );
    for (i = 0; i < 100; i++)
    {
        request( REQ_DUMP, 0 );
        if (shared->info.dwSize.X == w && shared->info.dwSize.Y == h) break;
        Sleep( 20 );
    }
    CHECK( shared->info.dwSize.X == w && shared->info.dwSize.Y == h, "size %dx%d", shared->info.dwSize.X, shared->info.dwSize.Y );
    wanted.w = w;
    wanted.h = h;
    wanted.top = 0;
    wanted.bottom = h - 1;
    for (y = 0; y < MAXH; y++) t_erase( &wanted, y, 0, MAXW );
}

static void test_resize( void )
{
    INPUT_RECORD *r = shared->records;
    int i;

    /* the lines are wrapped again */
    reset();
    request( REQ_INMODE, ENABLE_WINDOW_INPUT );
    get_events( 50 );
    write_compare( "before", "0123456789012345678901234567890123456789abcdefgh\r\nsecond\r\n\x1b[32mthird" );
    resize( 24, 10 );
    t_puts( &wanted, "\x1b[H\x1b[m012345678901234567890123\r\n4567890123456789abcdefgh\r\nsecond\r\n\x1b[32mthird" );
    wanted.wrap = 0;
    compare( "narrow", NULL, 0 );

    request( REQ_INPUT, 100 );
    for (i = 0; i < shared->len; i++) if (r[i].EventType == WINDOW_BUFFER_SIZE_EVENT) break;
    CHECK( i < shared->len && r[i].Event.WindowBufferSizeEvent.dwSize.X == 24, "no event" );

    resize( 60, 12 );
    t_puts( &wanted, "\x1b[H\x1b[m0123456789012345678901234567890123456789abcdefgh\r\nsecond\r\n\x1b[32mthird" );
    compare( "wide", NULL, 0 );

    resize( 40, 10 );
    t_puts( &wanted, "\x1b[H\x1b[m0123456789012345678901234567890123456789\r\nabcdefgh\r\nsecond\r\n\x1b[32mthird" );
    compare( "original size", NULL, 0 );
    write_compare( "after", " and more\r\nfourth\x1b[m" );
}

static void test_legacy( void )
{
    /* without the mode, escape characters are only shown */
    reset();
    request( REQ_OUTMODE, ENABLE_PROCESSED_OUTPUT | ENABLE_WRAP_AT_EOL_OUTPUT );
    lstrcpyW( shared->text, L"a\x4e2d\x6587z\r\nsecond" );
    shared->len = lstrlenW( shared->text );
    request( REQ_WRITE, 0 );
    t_puts( &wanted, "a\xe4\xb8\xad\xe6\x96\x87z\r\nsecond" );
    compare( "legacy text", NULL, 0 );
    request( REQ_ATTR, FOREGROUND_RED | BACKGROUND_BLUE );
    lstrcpyW( shared->text, L"xyz" );
    shared->len = 3;
    request( REQ_WRITE, 0 );
    request( REQ_ATTR, 7 );
    t_puts( &wanted, "\x1b[31;44mxyz\x1b[m" );
    compare( "legacy colors", NULL, 0 );
    request( REQ_OUTMODE, ENABLE_PROCESSED_OUTPUT | ENABLE_WRAP_AT_EOL_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING );
}

static void test_ctrl( void )
{
    /* these keys are events for all programs */
    request( REQ_HANDLER, TRUE );
    request( REQ_INMODE, ENABLE_PROCESSED_INPUT );
    shared->ctrl = 0;
    send_input( "\x03" );
    Sleep( 500 );
    CHECK( shared->ctrl == 1 << CTRL_C_EVENT, "got events %lx", shared->ctrl );
    shared->ctrl = 0;
    send_input( "\x1b[3;70;0;1;8;1_" );  /* Ctrl+Break */
    Sleep( 500 );
    CHECK( shared->ctrl == 1 << CTRL_BREAK_EVENT, "got events %lx", shared->ctrl );
    CHECK( WaitForSingleObject( child_process, 0 ) == WAIT_TIMEOUT, "the program has exited" );
}

static void test_close( void )
{
    DWORD code;

    shared->ctrl = 0;
    code = stop_console();
    CHECK( shared->ctrl == 1 << CTRL_CLOSE_EVENT, "got events %lx", shared->ctrl );
    CHECK( code == 0xc000013a, "exit code %lx", code );
    UnmapViewOfFile( shared );

    /* the program exits first */
    start_console( 80, 25, 0 );
    write_compare( "another console", "\x1b[31mtext" );
    shared->param = 7;
    start_request( REQ_EXIT );
    CHECK( !WaitForSingleObject( child_process, 5000 ), "the program is still running" );
    code = stop_console();
    CHECK( code == 7, "exit code %lx", code );
    CHECK( !shown.modes, "modes %x are still set", shown.modes );
    UnmapViewOfFile( shared );
}

/* programs like the SSH server start conhost.exe themselves, with pipes and with the program for the new console */
static void test_conhost( const char *size_args, const char *first_size )
{
    HANDLE child_in, child_out, signal_read, signal;
    SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
    unsigned short packet[3] = { 8, 50, 20 };
    char path[MAX_PATH], system[MAX_PATH], cmdline[MAX_PATH * 3];
    STARTUPINFOA si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    DWORD count, code = 0;
    BOOL ret;
    int i;

    CreatePipe( &child_in, &pty_in, &sa, 0 );
    SetHandleInformation( pty_in, HANDLE_FLAG_INHERIT, 0 );
    CreatePipe( &pty_out, &child_out, &sa, 1 << 20 );
    SetHandleInformation( pty_out, HANDLE_FLAG_INHERIT, 0 );
    CreatePipe( &signal_read, &signal, &sa, 0 );
    SetHandleInformation( signal, HANDLE_FLAG_INHERIT, 0 );

    si.dwFlags    = STARTF_USESTDHANDLES;
    si.hStdInput  = child_in;
    si.hStdOutput = child_out;
    si.hStdError  = child_out;
    GetModuleFileNameA( NULL, path, sizeof(path) );
    /* there is no 32-bit conhost.exe */
    GetWindowsDirectoryA( system, sizeof(system) );
    strcat( system, sizeof(void *) == 4 ? "\\sysnative" : "\\system32" );
    sprintf( cmdline, "%s\\conhost.exe --headless %s --signal 0x%lx -- \"%s\" size", system, size_args,
             (long)(ULONG_PTR)signal_read, path );
    ret = CreateProcessA( NULL, cmdline, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi );
    CHECK( ret, "CreateProcess failed %lu", GetLastError() );
    CloseHandle( child_in );
    CloseHandle( child_out );
    CloseHandle( signal_read );

    output_len = 0;
    t_init( &shown, 120, 40, 0 );
    for (i = 0; i < 1000 && !strstr( output, first_size ); i++)
    {
        Sleep( 10 );
        read_output();
    }
    CHECK( strstr( output, first_size ) != NULL, "got %s", escaped( output, output_len ) );
    output_len = 0;
    ret = WriteFile( signal, packet, sizeof(packet), &count, NULL );
    CHECK( ret && count == sizeof(packet), "WriteFile failed %lu", GetLastError() );
    for (i = 0; i < 1000 && WaitForSingleObject( pi.hProcess, 10 ); i++) read_output();
    read_output();
    CHECK( i < 1000, "conhost.exe is still running" );
    CHECK( strstr( output, "size 50x20" ) != NULL, "got %s", escaped( output, output_len ) );
    GetExitCodeProcess( pi.hProcess, &code );
    CHECK( code == 5, "exit code %lu", code );
    CloseHandle( pi.hProcess );
    CloseHandle( pi.hThread );
    CloseHandle( signal );
    CloseHandle( pty_in );
    CloseHandle( pty_out );
}

static void test_conhost_command( void )
{
    test_conhost( "--width 70 --height 12", "size 70x12" );
    test_conhost( "--width 0 --height 0", "size 80x25" );
}

int main( int argc, char **argv )
{
    HMODULE kernel32 = GetModuleHandleA( "kernel32.dll" );

    if (argc == 5 && !strcmp( argv[1], "child" )) return run_child( argc, argv );
    if (argc == 2 && !strcmp( argv[1], "size" )) return run_size_child();

    pCreatePseudoConsole = (void *)GetProcAddress( kernel32, "CreatePseudoConsole" );
    pResizePseudoConsole = (void *)GetProcAddress( kernel32, "ResizePseudoConsole" );
    pClosePseudoConsole  = (void *)GetProcAddress( kernel32, "ClosePseudoConsole" );
    pInitializeProcThreadAttributeList = (void *)GetProcAddress( kernel32, "InitializeProcThreadAttributeList" );
    pUpdateProcThreadAttribute = (void *)GetProcAddress( kernel32, "UpdateProcThreadAttribute" );

    start_console( 40, 10, 0 );
    RUN( test_output );
    RUN( test_random );
    RUN( test_title );
    RUN( test_buffers );
    RUN( test_legacy );
    RUN( test_input );
    RUN( test_vt_input );
    RUN( test_read );
    RUN( test_resize );
    RUN( test_ctrl );
    RUN( test_close );
    RUN( test_conhost_command );
    return finish( "conpty" );
}
