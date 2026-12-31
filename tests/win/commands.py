#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Command line programs that come with Windows.

usage: commands.py <lsw> [test...]

LSW_TESTS is the directory with fileop64.exe and fileop32.exe.
"""
import base64
import contextlib
import email
import email.policy
import faulthandler
import fcntl
import fnmatch
import hashlib
import hmac
import http.server
import io
import os
import pty
import re
import select
import shutil
import signal
import socket
import ssl
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import termios
import threading
import time
import uuid
import zipfile
import zlib

# where it was when the time was up
faulthandler.register(signal.SIGTERM, chain=True)

lsw = sys.argv[1]
failures = checks = 0


def check(condition, text):
    global failures, checks
    checks += 1
    if not condition:
        failures += 1
        print('failed: ' + text, flush=True)


def run(*args, stdin=b'', cwd=None):
    """Returns the exit code and the output with the line ends of Linux."""
    child = subprocess.run([lsw, *args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, timeout=200)
    # what the server says about synchronization isn't from the program
    text = child.stdout + re.sub(rb'^(lsw|wineserver|fsync|ntsync): .*\n', b'', child.stderr, flags=re.M)
    return child.returncode, text.decode('cp437').replace('\r\n', '\n')


def expect(code, output, *args, **kwargs):
    """The output may be a string or, for a part of it, a regular expression."""
    ret, text = run(*args, **kwargs)
    if hasattr(output, 'search'):
        fine = output.search(text)
        output = output.pattern
    else:
        fine = output is None or text == output
    check(ret == code and fine, '%s returned %d instead of %d and wrote %r instead of %r' % (args, ret, code, text, output))
    return text


def rx(text, flags=0):
    return re.compile(text, flags | re.M)


def windows(path):
    return 'Z:' + path.replace('/', '\\')


def write(path, data=b'', age=None, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    if age is not None:
        os.utime(path, (time.time() - age, time.time() - age))
    if mode is not None:
        os.chmod(path, mode)


def tree(path):
    """All files with what is in them; directories have None."""
    ret = {}
    for root, dirs, files in os.walk(path):
        for d in dirs:
            ret[os.path.relpath(os.path.join(root, d), path)] = None
        for f in files:
            with open(os.path.join(root, f), 'rb') as file:
                ret[os.path.relpath(os.path.join(root, f), path)] = file.read()
    return ret


def test_choice():
    expect(1, '[Y,N]?Y\n', 'choice.exe', stdin=b'y\n')
    expect(2, 'Go on? [Y,N]?N\n', 'choice.exe', '/m', 'Go on?', stdin=b'n\n')
    expect(3, rx(r'3\n$'), 'choice.exe', '/c', '123', '/n', stdin=b'x3\n')
    expect(1, rx(r'\[a,A\]\?a\n$'), 'choice.exe', '/cs', '/c', 'aA', stdin=b'a\n')
    expect(2, rx(r'\[a,A\]\?A\n$'), 'choice.exe', '/cs', '/c', 'aA', stdin=b'A\n')
    expect(255, rx('^ERROR: '), 'choice.exe', '/c', 'aa')
    expect(255, rx('^ERROR: '), 'choice.exe', '/t', '5')
    expect(255, rx('^ERROR: '), 'choice.exe', '/nothing')
    expect(0, rx(r'^CHOICE \[/C choices\]'), 'choice.exe', '/?')
    # nobody answers, neither the program nor the command of cmd
    for command in ('choice.exe',), ('cmd', '/c', 'choice'):
        child = subprocess.Popen([lsw, *command, '/t', '2', '/d', 'n'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            ret = child.wait(100)
        except subprocess.TimeoutExpired:
            child.kill()
            ret = -1
        text = child.stdout.read() if ret >= 0 else b''
        check(ret == 2 and text == b'[Y,N]?N\r\n', '%s with a time limit returned %d and wrote %r' % (command, ret, text))
        child.stdin.close()


def test_more(d):
    write(d + '/lines', b'one\r\ntwo\r\n\r\n\r\n\r\nthree\tx\r\n')
    write(d + '/unicode', 'ein\r\nzwei\r\n'.encode('utf-16'))
    expect(0, 'one\ntwo\n\n\n\nthree   x\n', 'more.com', windows(d + '/lines'))
    expect(0, 'one\ntwo\n\nthree   x\n', 'more.com', '/s', windows(d + '/lines'))
    expect(0, 'three x\n', 'more.com', '/t2', '+6', windows(d + '/lines'))
    expect(0, 'ein\nzwei\n', 'more.com', windows(d + '/unicode'))
    expect(0, 'from\nstdin\n', 'more.com', stdin=b'from\r\nstdin\r\n')
    ret, _ = run('more.com', windows(d + '/missing'))
    check(ret == 1, 'more.com returned %d for a missing file' % ret)


def test_tree(d):
    for name in ('b/c/file', 'b/file2', 'd/file3', 'file4'):
        write(d + '/' + name)
    text = expect(0, None, 'tree.com', windows(d), '/a')
    check(text.endswith('+---b\n|   \\---c\n\\---d\n'), 'the tree is %r' % text)
    text = expect(0, None, 'tree.com', windows(d), '/a', '/f')
    lines = [line.rstrip() for line in text.split('\n')]
    check(lines[3:] == ['|   file4', '|', '+---b', '|   |   file2', '|   |', '|   \\---c', '|           file', '|',
                        '\\---d', '        file3', '', ''], 'the tree with files is %r' % lines)
    text = expect(0, None, 'tree.com', windows(d))
    check('\u251c\u2500\u2500\u2500b\n\u2502   \u2514\u2500\u2500\u2500c\n\u2514\u2500\u2500\u2500d\n' in text,
          'the tree with lines is %r' % text)


def test_clip():
    expect(0, '', 'clip.exe', stdin=b'some text\r\n')
    expect(1, rx('^ERROR: '), 'clip.exe', '/x')


def test_forfiles(d):
    write(d + '/a.txt', '12345')
    write(d + '/b c.txt', '1')
    write(d + '/old.log', '1', age=10 * 86400)
    write(d + '/sub/deep.txt')
    w = windows(d)
    expect(0, '\n"a.txt"\n"b c.txt"\n"old.log"\n"sub"\n', 'forfiles', '/p', w)
    expect(0, '\n"a" "txt" FALSE 5\n"b c" "txt" FALSE 1\n', 'forfiles', '/p', w, '/m', '*.txt', '/c',
           'cmd /c echo @fname @ext @isdir @fsize')
    expect(0, '\n".\\a.txt"\n".\\b c.txt"\n".\\sub\\deep.txt"\n', 'forfiles', '/p', w, '/s', '/m', '*.TXT', '/c',
           'cmd /c echo @RELPATH')
    expect(0, '\n"%s\\sub\\deep.txt" "x y"\n' % w, 'forfiles', '/p', w, '/s', '/m', 'deep*', '/c', 'cmd /c echo @path 0x22x y0x22')
    expect(0, '\n"old.log"\n', 'forfiles', '/p', w, '/d', '-5')
    expect(0, '\n"a.txt"\n"b c.txt"\n"sub"\n', 'forfiles', '/p', w, '/d', '-0', '/c', 'cmd /c if not @file==0x22old.log0x22 echo @file')
    # runs in the directory of the file, and the name of the program may be there twice
    expect(0, rx(r'^1$'), 'forfiles', '/p', w, '/m', 'b*', '/c', 'cmd cmd /c type @file')
    expect(1, 'ERROR: Files of type "*.no" not found.\n', 'forfiles', '/p', w, '/m', '*.no')
    expect(1, 'ERROR: No files found with the specified search criteria.\n', 'forfiles', '/p', w, '/d', '+01/01/2100')
    expect(1, rx('^ERROR: '), 'forfiles', '/p', w + '\\none')


def test_tzutil():
    text = expect(0, rx(r'^UTC$'), 'tzutil', '/l')
    check(text.count('\n\n') > 100, 'there are only %d time zones' % text.count('\n\n'))
    check('\nW. Europe Standard Time\n' in text, 'the time zone of Berlin is missing')
    zone = expect(0, rx(r'\A[\w .+-]+\Z'), 'tzutil', '/g')
    expect(0, '', 'tzutil', '/s', zone)
    expect(1, rx('is not valid'), 'tzutil', '/s', 'Middle of nowhere')


def test_lists():
    expect(0, rx(r'^Physical Address +Transport Name *\n=+ =+$|^INFO: No network adapters'), 'getmac')
    expect(0, rx(r'^("([0-9A-F]{2}-){5}[0-9A-F]{2}","(\\Device\\Tcpip_\{[0-9A-F-]{36}\}|Media disconnected)"\n)*|INFO: .*\Z', re.I),
           'getmac', '/fo', 'csv', '/nh')
    expect(1, rx('^ERROR: '), 'getmac', '/fo', 'list', '/nh')
    text = expect(0, rx(r'^"Module Name","Display Name","Driver Type","Link Date"$'), 'driverquery', '/fo', 'csv')
    check('"Kernel"' in text and '"File System"' in text, 'driverquery wrote %r' % text)
    expect(0, rx(r'^Path: +C:\\windows\\system32\\drivers\\[^\\]*\.sys$', re.I), 'driverquery', '/v', '/fo', 'list')
    expect(0, rx(r'^DeviceName +InfName +IsSigned Manufacturer'), 'driverquery', '/si')


def test_takeown(d):
    write(d + '/file')
    write(d + '/sub/file2')
    line = r'^SUCCESS: The file \(or folder\): "%s" now owned by user ".+\\.+"\.$'
    expect(0, rx(line % re.escape(windows(d + '/file'))), 'takeown', '/f', windows(d + '/file'))
    text = expect(0, None, 'takeown', '/r', '/d', 'y', '/f', windows(d))
    check(text.count('SUCCESS') == 4, 'takeown /r wrote %r' % text)
    expect(1, rx('^ERROR: '), 'takeown', '/f', windows(d + '/none'))
    expect(1, rx("^ERROR: .*'/F'"), 'takeown')


def test_waitfor():
    start = time.time()
    expect(1, rx("^ERROR: Timed out waiting for 'LswNothing'\\.$"), 'waitfor', '/t', '2', 'LswNothing')
    check(time.time() - start >= 2, 'waitfor did not wait')
    expect(1, rx('^ERROR: '), 'waitfor', '/si', 'LswNothing')
    waiter = subprocess.Popen([lsw, 'waitfor', '/t', '150', 'LswSignal'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for _ in range(50):
        ret, text = run('waitfor', '/si', 'LswSignal')
        if not ret:
            break
        time.sleep(1)
    check(not ret and text == '\nSUCCESS: Specified signal was sent.\n', 'sending a signal returned %d %r' % (ret, text))
    out = waiter.communicate(timeout=160)[0]
    check(waiter.returncode == 0 and b'SUCCESS: Signal received.' in out, 'waiting returned %d %r' % (waiter.returncode, out))


BALANCED = '381b4222-f694-41f0-9685-ff5bb260df2e'
SPEED = '8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c'
COPY = '11111111-2222-3333-4444-555555555555'


def test_sc(d):
    name = 'LswCommandTest'
    program = r'C:\windows\system32\svchost.exe'
    run('sc', 'delete', name)
    # exit codes are those of Windows, of which Linux passes on the lowest byte
    missing = 1060 & 0xff
    expect(missing, rx(r'^\[SC\] .*FAILED 1060:'), 'sc', 'query', name)
    expect(0, rx(r'^\[SC\] CreateService SUCCESS'), 'sc', 'create', name, 'binPath=', program, 'start=', 'demand',
           'DisplayName=', 'A test', 'depend=', 'RpcSs/PlugPlay')
    text = expect(0, rx(r'^SERVICE_NAME: ' + name), 'sc', 'qc', name)
    for line in (r'TYPE +: 10 +WIN32_OWN_PROCESS', r'START_TYPE +: 3 +DEMAND_START', r'BINARY_PATH_NAME +: ' + re.escape(program),
                 r'DISPLAY_NAME +: A test', r'DEPENDENCIES +: RpcSs\n +: PlugPlay'):
        check(re.search(line, text), 'sc qc: %r is missing in %r' % (line, text))
    expect(1073 & 0xff, rx(r'FAILED 1073:'), 'sc', 'create', name, 'binPath=', program)
    expect(0, rx('SUCCESS'), 'sc', 'config', name, 'start=', 'disabled', 'group=', 'My group')
    text = expect(0, None, 'sc', 'qc', name)
    check(re.search(r'START_TYPE +: 4 +DISABLED', text) and re.search(r'LOAD_ORDER_GROUP +: My group', text), 'sc config: %r' % text)
    expect(1058 & 0xff, rx(r'FAILED 1058:'), 'sc', 'start', name)
    expect(0, rx('SUCCESS'), 'sc', 'description', name, 'What it does')
    expect(0, rx('What it does'), 'sc', 'qdescription', name)
    expect(0, rx('A test'), 'sc', 'getdisplayname', name)
    expect(0, rx(name), 'sc', 'getkeyname', 'A test')
    text = expect(0, rx(r'STATE +: 1 +STOPPED'), 'sc', 'query', name)
    check(re.search(r'WIN32_EXIT_CODE +: 1077 ', text), 'sc query: %r' % text)
    expect(0, rx(r'^SERVICE_NAME: %s$' % name), 'sc', 'enumdepend', 'PlugPlay')
    expect(0, rx(r'STATE +: 4 +RUNNING'), 'sc', 'query', 'PlugPlay')
    text = expect(0, rx(r'^SERVICE_NAME: PlugPlay$'), 'sc', 'query')
    check(name not in text, 'sc query: %r is not running' % name)
    expect(0, rx(r'^SERVICE_NAME: %s$' % name), 'sc', 'query', 'type=', 'service', 'state=', 'all')

    # what happens when it fails
    expect(0, rx('SUCCESS'), 'sc', 'failure', name, 'reset=', '60', 'actions=', 'restart/1000/run/2000//', 'command=', 'x.exe')
    text = expect(0, None, 'sc', 'qfailure', name)
    for line in (r'RESET_PERIOD .*: 60$', r'COMMAND_LINE +: x\.exe$', r'RESTART -- Delay = 1000 ', r'RUN PROCESS -- Delay = 2000 '):
        check(re.search(line, text, re.M), 'sc qfailure: %r is missing in %r' % (line, text))
    # who may do what
    text = expect(0, rx(r'^D:\(A;'), 'sc', 'sdshow', name)
    sddl = 'D:(A;;CCLCSWRPWPDTLOCRRC;;;SY)(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)'
    expect(0, rx('SUCCESS'), 'sc', 'sdset', name, sddl)
    text = expect(0, None, 'sc', 'sdshow', name)
    check(text.strip() == sddl, 'sc sdshow: %r' % text)
    expect(0, rx(r'^D:\(A;'), 'sc', 'sdshow', 'scmanager')

    # privileges and the SID
    expect(0, rx(r'^\[SC\] ChangeServiceConfig2 SUCCESS'), 'sc', 'privs', name, 'SeBackupPrivilege/SeRestorePrivilege')
    expect(0, rx(r'^\[SC\] QueryServiceConfig2 SUCCESS\s+SERVICE_NAME: ' + name + r'\s+PRIVILEGES       : SeBackupPrivilege\r?\n'
                 r'                         : SeRestorePrivilege\r?\n$'), 'sc', 'qprivs', name)
    expect(0, rx(r'NAME: TrustedInstaller\r?\nSERVICE SID: S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464\r?\n'),
           'sc', 'showsid', 'TrustedInstaller')

    # quotation marks around the path of the program, as installers do it
    write(d + '/create.bat', '@sc create %s2 binPath= "\\"C:\\Program Files\\x.exe\\" -s" start= auto\r\n'
                             '@sc qc %s2 | find "BINARY"\r\n@sc delete %s2\r\n' % (name, name, name))
    expect(0, rx(r': "C:\\Program Files\\x\.exe" -s$'), 'cmd', '/c', windows(d + '/create.bat'))

    expect(0, rx(r'^\[SC\] DeleteService SUCCESS'), 'sc', 'delete', name)
    expect(missing, rx(r'FAILED 1060:'), 'sc', 'qc', name)
    expect(1639 & 0xff, rx(r'Unrecognized'), 'sc', 'bogus', name)


def test_xcopy(d):
    names = ('one', 'two', 'sub/three', 'sub/deep/four', 'third/five')
    for name in names:
        write(d + '/from/' + name, name)
    source, target = windows(d + '/from'), windows(d + '/to')
    new = {k: v for k, v in tree(d + '/from').items()}

    def reset():
        for name in names:
            write(d + '/to/' + name, 'old')

    def changed():
        return [name for name in names if open(d + '/to/' + name).read() == name]

    expect(0, rx('^5 .*copied'), 'xcopy', source, target + '\\', '/e', '/q')
    check(tree(d + '/to') == new, 'xcopy made %r' % tree(d + '/to'))
    # every question has a line of its own as its answer
    reset()
    text = expect(0, rx('^2 .*copied'), 'xcopy', source, target, '/e', '/q', stdin=b'y\r\nn\r\nn\r\ny\r\nn\r\n')
    check(len(changed()) == 2 and text.count('?') == 5, 'xcopy with answers copied %r and wrote %r' % (changed(), text))
    reset()
    text = expect(0, rx('^4 .*copied'), 'xcopy', source, target, '/e', '/q', stdin=b'n\r\nwhat\r\na\r\n')
    check(len(changed()) == 4 and text.count('?') == 3, 'xcopy with answers copied %r and wrote %r' % (changed(), text))
    # it must not ask for ever
    reset()
    text = expect(2, None, 'xcopy', source, target, '/e', '/q')
    check(not changed() and text.count('?') == 1, 'xcopy without answers copied %r and wrote %r' % (changed(), text[:200]))
    text = expect(2, None, 'xcopy', source, windows(d + '/new'), '/e', '/q')
    check(not os.path.exists(d + '/new'), 'xcopy without answers made a directory')
    expect(0, rx('^5 .*copied'), 'xcopy', source, windows(d + '/new'), '/e', '/q', stdin=b'd\r\n')
    # a file that can't be written ends it, wherever it is, unless /c is there
    reset()
    os.chmod(d + '/to/sub/three', 0o444)
    ret, text = run('xcopy', source, target, '/e', '/q', '/y')
    check(ret in (4, 5) and 'sub/three' not in changed(), 'xcopy to a protected file returned %d: %r' % (ret, text))
    ret, text = run('xcopy', source, target, '/e', '/q', '/y', '/c')
    check(ret == 0 and len(changed()) == 4, 'xcopy /c returned %d: %r' % (ret, text))
    expect(0, rx('^5 .*copied'), 'xcopy', source, target, '/e', '/q', '/y', '/r')


def test_powercfg():
    run('powercfg', '/restoredefaultschemes')
    run('powercfg', '/setactive', 'SCHEME_BALANCED')
    expect(0, '\nExisting Power Schemes (* Active)\n-----------------------------------\n'
           'Power Scheme GUID: %s  (Balanced) *\nPower Scheme GUID: %s  (High performance)\n'
           'Power Scheme GUID: a1841308-3541-4fab-bc81-f71556f20b4a  (Power saver)\n' % (BALANCED, SPEED), 'powercfg', '/list')
    expect(0, '', 'powercfg', '-setactive', SPEED)
    expect(0, 'Power Scheme GUID: %s  (High performance)\n' % SPEED, 'powercfg', '/getactivescheme')
    expect(0, '', 'powercfg', '/s', BALANCED)
    expect(0, 'Power Scheme GUID: %s  (Balanced)\n' % COPY, 'powercfg', '/duplicatescheme', BALANCED, COPY)
    expect(0, '', 'powercfg', '/changename', COPY, 'My plan', 'A test')
    expect(0, rx(r'^Power Scheme GUID: %s  \(My plan\)$' % COPY), 'powercfg', '/l')
    expect(0, '', 'powercfg', '/s', COPY)
    expect(0, '', 'powercfg', '-change', '-standby-timeout-ac', '7')
    expect(0, '', 'powercfg', '/setdcvalueindex', 'SCHEME_CURRENT', 'SUB_SLEEP', 'STANDBYIDLE', '99')
    expect(0, rx(r'GUID Alias: STANDBYIDLE\n(.*\n){4}'
                 r' +Current AC Power Setting Index: 0x000001a4\n +Current DC Power Setting Index: 0x00000063$'),
           'powercfg', '/q', COPY, 'SUB_SLEEP')
    expect(1, rx('.'), 'powercfg', '/delete', COPY)       # it is active
    expect(0, '', 'powercfg', '/s', BALANCED)
    expect(0, '', 'powercfg', '/delete', COPY)
    expect(1, rx('does not exist'), 'powercfg', '/s', COPY)
    expect(0, rx(r'^%s  SCHEME_MIN$' % SPEED), 'powercfg', '/aliases')
    expect(1, rx('^Invalid Parameters'), 'powercfg', '/nothing')


def fill_links(d):
    """A directory with links to others and a deep one below it."""
    shutil.rmtree(d, ignore_errors=True)
    write(d + '/outside/keep', '1')
    write(d + '/junction target/keep', '2')
    write(d + '/file', '3')
    write(d + '/tree' + ('/' + 'x' * 60) * 6 + '/file', '4', mode=0o444)
    write(d + '/cwd/innocent/file', '5')
    write(d + '/cwd/file', '6')
    os.symlink('../outside', d + '/tree/link')
    os.symlink('../file', d + '/tree/file link')
    ret, text = run('cmd', '/c', 'mklink', '/j', windows(d + '/tree/junction'), windows(d + '/junction target'))
    check(not ret, 'mklink returned %d %r' % (ret, text))
    return {k: v for k, v in tree(d).items() if k != 'tree' and not k.startswith('tree/')}


def test_volumes():
    """Each file system of Linux is a volume, also those without a drive letter."""
    exe = os.environ.get('LSW_TESTS', os.path.dirname(os.path.abspath(__file__)) + '/../../build/win')
    for path in '/', '/usr/bin', '/proc/self', '/dev/shm', '/tmp':
        mount = os.path.realpath(path)
        while not os.path.ismount(mount):
            mount = os.path.dirname(mount)
        if mount != '/':
            mount += '/'
        for bits in '64', '32':
            expect(0, windows(mount) + ' NTFS serial\n', exe + '/fileop%s.exe' % bits, 'volume', windows(path))


def test_delete(d):
    """Nothing but what was meant may go: not what links point to, and nothing in the current directory."""
    d += '/work'
    w = windows(d)
    exe = os.environ.get('LSW_TESTS', os.path.dirname(os.path.abspath(__file__)) + '/../../build/win')

    def left(expected, what):
        now = tree(d)
        check(now == expected, 'after %s there is %r' % (what, now))

    # whole directories
    others = fill_links(d)
    expect(0, '', 'cmd', '/c', 'rd', '/s', '/q', w + '\\tree', cwd=d + '/cwd')
    left(others, 'rd /s')
    fill_links(d)
    expect(0, '', 'cmd', '/c', 'rd', '/s', '/q', '..\\tree', cwd=d + '/cwd')
    left(others, 'rd /s of a relative path')
    expect(2, rx('.'), 'cmd', '/c', 'rd', '/s', '/q', w + '\\tree', cwd=d + '/cwd')
    left(others, 'rd /s of nothing')
    for link in 'link', 'junction':
        fill_links(d)
        expect(0, '', 'cmd', '/c', 'rd', '/s', '/q', w + '\\tree\\' + link, cwd=d + '/cwd')
        check(link not in os.listdir(d + '/tree') and {k: v for k, v in tree(d).items() if k in others} == others,
              'after rd /s of a %s there is %r' % (link, tree(d)))
    fill_links(d)
    expect(0, None, 'cmd', '/c', 'del', '/s', '/q', w + '\\tree\\*', cwd=d + '/cwd')
    check({k: v for k, v in tree(d).items() if k in others} == others and not os.path.lexists(d + '/tree/file link'),
          'after del /s there is %r' % tree(d))
    fill_links(d)
    expect(0, rx(r'<SYMLINKD> +link \[\.\.\\outside\]$'), 'cmd', '/c', 'dir', w + '\\tree')
    write(d + '/delete.vbs', 'CreateObject("Scripting.FileSystemObject").DeleteFolder "%s\\tree", True\r\n' % w)
    ret, text = run('cscript.exe', w + '\\delete.vbs')
    os.unlink(d + '/delete.vbs')
    # its paths have an end
    check({k: v for k, v in tree(d).items() if k in others} == others, 'after DeleteFolder there is %r' % tree(d))
    for bits in '64', '32':
        fileop = '%s/fileop%s.exe' % (exe, bits)
        others = fill_links(d)
        expect(0, '', fileop, 'shdelete', w + '\\tree', cwd=d + '/cwd')
        left(others, 'SHFileOperation')

        # single links
        fill_links(d)
        expect(0, '10 0\n', fileop, 'attributes', w + '\\outside')
        expect(0, '410 a000000c\n', fileop, 'attributes', w + '\\tree\\link')
        expect(0, '410 1 ..\\outside|..\\outside\n', fileop, 'readlink', w + '\\tree\\link')
        expect(4390 & 255, '', fileop, 'readlink', w + '\\outside')
        os.symlink(d + '/outside/', d + '/tree/absolute')
        expect(0, '410 0 \\??\\%s\\outside|%s\\outside\n' % (w, w), fileop, 'readlink', w + '\\tree\\absolute')
        os.unlink(d + '/tree/absolute')
        expect(145, '', fileop, 'rmdir', w + '\\outside')
        expect(0, '', fileop, 'rmdir', w + '\\tree\\link')
        expect(0, '', fileop, 'rmdir', w + '\\tree\\junction')
        expect(0, '', fileop, 'delete', w + '\\tree\\file link')
        check(os.listdir(d + '/tree') == ['x' * 60], 'some links are left: %r' % os.listdir(d + '/tree'))
        check({k: v for k, v in tree(d).items() if k in others} == others, 'after deleting links there is %r' % tree(d))
        os.symlink('../file', d + '/tree/file link')
        os.chmod(d + '/file', 0o444)
        expect(0, '', fileop, 'onclose', w + '\\tree\\file link')
        check(os.path.exists(d + '/file') and not os.path.lexists(d + '/tree/file link'), 'FILE_FLAG_DELETE_ON_CLOSE is wrong')
        os.symlink('../file', d + '/tree/file link')
        expect(0, '', fileop, 'onclose-target', w + '\\tree\\file link')
        check(os.path.exists(d + '/file') and not os.path.lexists(d + '/tree/file link'), 'a link to a file is not what goes')
        os.symlink('../file', d + '/tree/file link')
        expect(32, '', fileop, 'delete-open', w + '\\file', w + '\\file')
        expect(0, '', fileop, 'delete-open', w + '\\tree\\file link', w + '\\file')
        check(os.path.exists(d + '/file') and not os.path.lexists(d + '/tree/file link'), 'a link to an open file is not deleted')

        # new names
        fill_links(d)
        expect(0, '', fileop, 'move', w + '\\tree\\link', w + '\\moved')
        expect(0, '', fileop, 'move', w + '\\tree\\file link', w + '\\cwd\\file')
        check(os.path.islink(d + '/moved') and os.readlink(d + '/moved') == '../outside' and not os.path.lexists(d + '/tree/link'),
              'a link to a directory is not renamed')
        check(os.path.islink(d + '/cwd/file') and os.path.isfile(d + '/file') and os.path.isdir(d + '/outside'),
              'a link to a file is not renamed')

        # too deep for SHFileOperation, which must not take the current directory instead
        fill_links(d)
        ret, text = run(fileop, 'shmove', w + '\\tree' + ('\\' + 'x' * 60) * 5, w + '\\outside', cwd=d + '/cwd')
        check({k: v for k, v in tree(d).items() if k.startswith('cwd')} == {k: v for k, v in others.items() if k.startswith('cwd')},
              'after FO_MOVE (%d) there is %r' % (ret, tree(d)))

    # the directories of the user
    prefix = os.environ.get('LSW_PREFIX')
    if prefix:
        profile = prefix + '/drive_c/users/lsw-commands'
        fill_links(d)
        os.makedirs(profile, exist_ok=True)
        os.symlink(d + '/outside', profile + '/Documents')
        # a relative link that leaves drive C:
        os.symlink(os.path.relpath(d + '/outside', os.path.realpath(profile)), profile + '/outside')
        expect(0, '410 0 \\??\\%s\\outside|%s\\outside\n' % (w, w), fileop, 'readlink', 'C:\\users\\lsw-commands\\outside')
        os.unlink(profile + '/outside')
        expect(145, '', fileop, 'rmdir', 'C:\\users\\lsw-commands\\Documents')
        # drives are links in the prefix
        expect(4390 & 255, '', fileop, 'readlink', 'C:\\')
        for path in 'C:', 'C:\\', '\\\\?\\C:', '\\\\?\\C:\\':
            ret, text = run(fileop, 'rmdir', path, cwd=d + '/cwd')
            check(ret and os.path.islink(prefix + '/dosdevices/c:') and os.path.exists(prefix + '/drive_c/windows'),
                  'rmdir of %s returned %d' % (path, ret))
        ret, text = run('cmd', '/c', 'rd', '/s', '/q', 'C:\\users\\lsw-commands', cwd=d + '/cwd')
        check(ret and os.path.islink(profile + '/Documents') and os.path.exists(d + '/outside/keep'), 'the documents are gone')
        os.unlink(profile + '/Documents')
        os.rmdir(profile)


def test_scripts(d):
    script = windows(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scripts.vbs'))
    expect(0, rx(r'^\d+ checks, 0 failures\n\Z'), 'cscript.exe', '//nologo', script, windows(d), '/name:value', 'two words', '/on+', '/off-',
           stdin=b'input\r\n')

    # errors go to stderr; those at run time don't change the exit code
    write(d + '/error.vbs', b'WScript.Echo "one"\r\nCInt "x"\r\nWScript.Echo "two"\r\n')
    expect(0, rx(r'\Aone\n.*error\.vbs\(2, 1\) Microsoft VBScript runtime error: Type mismatch.*\n\Z'), 'cscript.exe', '//nologo', windows(d + '/error.vbs'))
    write(d + '/syntax.vbs', b'WScript.Echo "one"\r\nIf x Then Then\r\n')
    expect(1, rx(r'\A.*syntax\.vbs\(2, \d+\) Microsoft VBScript compilation error: .*\n\Z'), 'cscript.exe', '//nologo', windows(d + '/syntax.vbs'))
    write(d + '/a.js', b'for (var e = new Enumerator(WScript.Arguments); !e.atEnd(); e.moveNext()) WScript.Echo(e.item());\nWScript.Quit(3);\n')
    expect(3, 'a\nb c\n', 'cscript.exe', '//nologo', windows(d + '/a.js'), 'a', 'b c')
    write(d + '/loop.vbs', b'WScript.Timeout = 2\r\nDo\r\nLoop\r\n')
    expect(1, rx('^Script execution time was exceeded'), 'cscript.exe', '//nologo', windows(d + '/loop.vbs'))
    expect(1, rx('^Input Error: '), 'cscript.exe', '//nologo', windows(d + '/none.vbs'))

    # searches don't get into /dev and /proc, but files there have complete names
    write(d + '/names.vbs', '''
        With CreateObject("Scripting.FileSystemObject")
            WScript.Echo .GetFolder("Z:\\DEV").Path, .FolderExists("Z:\\dev\\shm")
            For Each f In .GetFolder("Z:\\").SubFolders
                If LCase(f.Name) = "dev" Or LCase(f.Name) = "proc" Then WScript.Echo "found " & f.Name
            Next
        End With
    ''')
    expect(0, rx(r'\AZ:\\dev -1\n\Z', re.I), 'cscript.exe', '//nologo', windows(d + '/names.vbs'))

    # objects that ask where they are, although a script host is no web page
    write(d + '/objects.vbs', '''
        For Each name In Array("MSXML2.DOMDocument.6.0", "MSXML2.DOMDocument", "Microsoft.XMLDOM", "MSXML2.XMLHTTP.6.0", "Microsoft.XMLHTTP", _
                               "MSXML2.ServerXMLHTTP.6.0", "WinHttp.WinHttpRequest.5.1", "Scripting.FileSystemObject", "Scripting.Dictionary", _
                               "Shell.Application", "htmlfile", "ADODB.Stream", "WScript.Network", "VBScript.RegExp", "Msxml2.XSLTemplate")
            Set o = CreateObject(name)
        Next
        Set x = CreateObject("MSXML2.DOMDocument.6.0")
        x.LoadXML "<a><b c='1'>two</b></a>"
        WScript.Echo x.SelectSingleNode("/a/b[@c=1]").Text
        x.Async = False
        WScript.Echo x.Load(WScript.Arguments(0)), x.DocumentElement.NodeName
    ''')
    write(d + '/x.xml', b'<?xml version="1.0"?><file/>')
    expect(0, 'two\n-1 file\n', 'cscript.exe', '//nologo', windows(d + '/objects.vbs'), windows(d + '/x.xml'))


def robocopy(code, d, *args, stdin=b''):
    ret, text = run('robocopy', windows(d + '/a'), windows(d + '/b'), '/r:0', '/w:0', *args, stdin=stdin)
    check(ret == code, 'robocopy %s returned %d instead of %d: %s' % (args, ret, code, text))
    return text


def counters(text, name):
    m = re.search(r'^ *%s : *([\d.]+(?: [kmgt])?) +([\d.]+(?: [kmgt])?) +([\d.]+(?: [kmgt])?) +([\d.]+(?: [kmgt])?) +'
                  r'([\d.]+(?: [kmgt])?) +([\d.]+(?: [kmgt])?)$' % name, text, re.M)
    return list(m.groups()) if m else None


def fill(d):
    for name in ('a', 'b'):
        shutil.rmtree(d + '/' + name, ignore_errors=True)
    write(d + '/a/one.txt', 'one', age=1000)
    write(d + '/a/two.dat', b'2' * 3000, age=2000000)
    write(d + '/a/sub/three.txt', 'three', age=3000)
    write(d + '/a/sub/deep/f\u00fcnf.txt', 'five', age=5000)
    os.makedirs(d + '/a/empty/more')


def test_robocopy(d):
    a, b = d + '/a', d + '/b'
    fill(d)
    text = robocopy(1, d)
    check(tree(b) == {'one.txt': b'one', 'two.dat': b'2' * 3000}, 'without options there is %r' % tree(b))
    check(counters(text, 'Dirs') == ['1', '1', '0', '0', '0', '0'], 'the directories are %r' % text)
    check(counters(text, 'Files') == ['2', '2', '0', '0', '0', '0'], 'the files are %r' % text)
    check(counters(text, 'Bytes') == ['2.93 k', '2.93 k', '0', '0', '0', '0'], 'the bytes are %r' % text)
    check('\t  New Dir          2\t%s\\\n' % windows(a) in text, 'the line of the directory is not in %r' % text)
    check('\t    New File  \t\t       3\tone.txt\r100%  \n' in text, 'the line of the file is not in %r' % text)
    for name in ('one.txt', 'two.dat'):
        x, y = os.stat(a + '/' + name), os.stat(b + '/' + name)
        check(abs(x.st_mtime - y.st_mtime) < 0.001, 'the time of %s is different' % name)

    text = robocopy(0, d)
    check(counters(text, 'Files') == ['2', '0', '2', '0', '0', '0'], 'again the files are %r' % text)
    check('one.txt' not in text, 'a file that is not copied is in %r' % text)
    check(re.search(r'^\t +same +\t\t +3\tone.txt$', robocopy(0, d, '/v'), re.M), 'the same file is not shown')
    check(counters(robocopy(1, d, '/is'), 'Files') == ['2', '2', '0', '0', '0', '0'], '/IS does not copy')

    # directories
    text = robocopy(1, d, '/s')
    check(tree(b) == {k: v for k, v in tree(a).items() if not k.startswith('empty')}, 'with /S there is %r' % tree(b))
    check(counters(text, 'Dirs') == ['5', '2', '3', '0', '0', '0'], 'with /S the directories are %r' % text)
    robocopy(1, d, '/e')
    check(tree(b) == tree(a), 'with /E there is %r' % tree(b))
    fill(d)
    robocopy(1, d, '/e', '/lev:2')
    check(sorted(tree(b)) == ['empty', 'one.txt', 'sub', 'sub/three.txt', 'two.dat'], 'with /LEV:2 there is %r' % tree(b))

    # what exists only at the destination
    fill(d)
    robocopy(1, d, '/e')
    write(b + '/extra.txt', 'x')
    write(b + '/extra dir/sub/file', 'x', mode=0o444)
    write(b + '/keep/file', 'x')
    text = robocopy(2, d, '/e')
    check('\t  *EXTRA File \t\t       1\textra.txt\n' in text and '\t*EXTRA Dir        -1\t%s\\extra dir\\\n' % windows(b) in text,
          'the extra files are not in %r' % text)
    check(os.path.exists(b + '/extra.txt'), 'an extra file is gone')
    robocopy(2, d, '/mir', '/l')
    check(os.path.exists(b + '/extra.txt'), '/L deletes files')
    robocopy(2, d, '/mir', '/xd', 'keep')
    check(tree(b) == {**tree(a), 'keep': None, 'keep/file': b'x'}, 'with /MIR there is %r' % tree(b))
    robocopy(0, d, '/mir', '/xx')
    check(os.path.exists(b + '/keep'), '/XX deletes directories')
    robocopy(2, d, '/mir')
    check(tree(b) == tree(a), 'after /MIR there is %r' % tree(b))

    # which files
    fill(d)
    robocopy(1, d, '*.txt', '/s')
    check(sorted(tree(b)) == ['one.txt', 'sub', 'sub/deep', 'sub/deep/f\u00fcnf.txt', 'sub/three.txt'], 'with *.txt there is %r' % tree(b))
    for options, names in ((('/xf', 'one*', '/xd', windows(a + '/sub/deep'), 'empty', '/s'), ['sub', 'sub/three.txt', 'two.dat']),
                           (('/max:100',), ['one.txt']), (('/min:1k',), ['two.dat']),
                           (('/maxage:5',), ['one.txt']), (('/minage:5',), ['two.dat']),
                           (('/create', '/e'), sorted(tree(a)))):
        fill(d)
        robocopy(1, d, *options)
        check(sorted(tree(b)) == names, 'with %s there is %r' % (options, tree(b)))
    check(not any(tree(b).values()), '/CREATE copies data')
    fill(d)
    write(b + '/one.txt', 'new', age=10)
    write(b + '/two.dat', 'old', age=3000000)
    text = robocopy(1, d, '/xo')
    check(tree(b) == {'one.txt': b'new', 'two.dat': b'2' * 3000} and re.search(r'^\t    Newer     \t\t', text, re.M),
          'with /XO there is %r %r' % (tree(b), text))
    text = robocopy(1, d)
    check(tree(b)['one.txt'] == b'one' and re.search(r'^\t    Older     \t\t', text, re.M), 'the older file is not copied: %r' % text)
    write(a + '/one.txt', 'four', age=1000)
    shutil.copystat(a + '/one.txt', b + '/one.txt')
    check(re.search(r'^\t    Changed   \t\t', robocopy(1, d), re.M) and tree(b)['one.txt'] == b'four', 'a changed file is not copied')

    # files and directories in the place of each other
    fill(d)
    os.makedirs(b + '/one.txt')
    text = robocopy(5, d)
    check(counters(text, 'Files') == ['2', '1', '0', '1', '0', '0'], 'with a mismatch the files are %r' % text)

    # attributes
    fill(d)
    os.chmod(a + '/one.txt', 0o444)
    write(b + '/one.txt', 'x', mode=0o444)
    robocopy(1, d)
    check(tree(b)['one.txt'] == b'one' and not os.stat(b + '/one.txt').st_mode & stat.S_IWUSR, 'the read-only file is not copied')
    robocopy(1, d, '/is', '/a-:R')
    check(os.stat(b + '/one.txt').st_mode & stat.S_IWUSR, 'the copy still is read-only')

    # moving
    fill(d)
    expected = tree(a)
    robocopy(1, d, '/e', '/mov')
    check(tree(b) == expected and not any(tree(a).values()) and 'sub' in tree(a), 'after /MOV there is %r and %r' % (tree(a), tree(b)))
    fill(d)
    robocopy(1, d, '/e', '/move')
    check(tree(b) == expected and not os.path.exists(a), 'after /MOVE there is %r' % tree(b))

    # links
    fill(d)
    os.symlink('sub', a + '/link')
    robocopy(1, d, '/s', '/xj')
    check(not os.path.lexists(b + '/link') and 'sub' in tree(b), 'a link is copied with /XJ')
    robocopy(1, d, '/e')
    check(os.path.isdir(b + '/link') and not os.path.islink(b + '/link') and os.path.exists(b + '/link/three.txt'),
          'what a link points to is not copied')
    write(d + '/outside/file', 'x')
    os.symlink(d + '/outside', b + '/out')
    os.symlink(d + '/outside/file', b + '/out file')
    robocopy(2, d, '/mir')
    check(not os.path.lexists(b + '/out') and not os.path.lexists(b + '/out file') and tree(d + '/outside') == {'file': b'x'},
          '/MIR follows links: %r' % tree(d + '/outside'))

    # deep directories
    fill(d)
    deep = a + ('/' + 'x' * 60) * 7
    write(deep + '/file', 'deep')
    robocopy(1, d, '/e')
    check(tree(b) == tree(a), 'the deep directory is not copied')

    # a big one, and the progress
    fill(d)
    write(a + '/big', os.urandom(1 << 20) * 20)
    text = robocopy(1, d, 'big')
    check(tree(b) == {'big': tree(a)['big']}, 'the big file is different')
    check('\t  20.0 m\tbig\r' in text, 'the size is not in %r' % text)
    check(counters(text, 'Bytes')[1] == '20.00 m', 'the bytes are %r' % text)

    # the output
    fill(d)
    text = robocopy(1, d, '/njh', '/njs', '/ndl', '/nc', '/ns', '/np', '/fp')
    check(text == '\t\t%s\n\t\t%s\n' % (windows(a + '/one.txt'), windows(a + '/two.dat')), 'the short output is %r' % text)
    fill(d)
    log = d + '/log.txt'
    text = robocopy(1, d, '/log:' + windows(log), '/np')
    with open(log, 'rb') as f:
        data = f.read()
    check('one.txt' not in text and b'\tone.txt\r\n' in data, 'the log is %r' % data)
    robocopy(0, d, '/unilog+:' + windows(log) + '2', '/tee')
    with open(log + '2', 'rb') as f:
        check('Files :' in f.read().decode('utf-16'), 'the log in Unicode is wrong')

    # jobs
    fill(d)
    robocopy(0, d, '*.txt', '/s', '/xd', 'deep', '/save:' + windows(d + '/job'), '/quit')
    check(not os.path.exists(b), '/QUIT copies')
    expect(1, None, 'robocopy', '/job:' + windows(d + '/job'))
    check(sorted(tree(b)) == ['one.txt', 'sub', 'sub/three.txt'], 'the job has copied %r' % tree(b))

    # errors
    expect(16, rx(r'ERROR 2 \(0x00000002\) Accessing Source Directory .*\\none\\$'), 'robocopy', windows(d + '/none'), windows(b))
    expect(16, rx(r'^ERROR : Invalid Parameter #3 : "/nothing"$'), 'robocopy', windows(a), windows(b), '/nothing')
    expect(16, rx('No Destination Directory'), 'robocopy', windows(a))


def test_find(d):
    write(d + '/a.txt', b'one\r\ntwo\r\n\r\nThree one\r\n')
    write(d + '/b.txt', b'ONE\r\nlast one')
    write(d + '/unicode', '\ufeffone\r\ntwo\r\n'.encode('utf-16-le'))

    def find(code, output, command):
        batch(code, output, d, '@' + command)

    find(0, '\n---------- A.TXT\none\nThree one\n', 'find "one" a.txt')
    find(0, '\n---------- A.TXT: 2\n', 'find /c "one" a.txt')
    find(0, '\n---------- A.TXT: 2\n\n---------- B.TXT: 2\n', 'find /i /c "one" *.txt')
    find(1, 'File not found - *.NONE\n', 'find "one" *.none')
    find(0, '\n---------- UNICODE\ntwo\n', 'find "tw" unicode')
    # how scripts count lines and look for something
    find(0, '4\n', 'type a.txt | find /c /v ""')
    find(0, '4\n', 'find /v /c "" < a.txt')
    find(0, '[1]one\n[4]Three one\n', 'type a.txt | find /n "one"')
    find(0, 'two\n\n', 'type a.txt | find /v "one"')
    find(0, 'yes\n', 'type a.txt | find /i "ONE" > nul && echo yes')
    find(1, 'no\n', 'type a.txt | find "xyz" > nul || echo no')
    find(2, 'FIND: Parameter format not correct\n', 'find one a.txt')
    find(0, rx(r'^FIND \[/V\]'), 'find /?')


def test_findstr(d):
    write(d + '/a.txt', b'one\r\ntwo\r\n\r\nThree one\r\nfoo.bar 12-34\r\n')
    write(d + '/b.txt', b'ONE\r\nlast')
    write(d + '/binary', b'one\0\1\r\n')
    write(d + '/dir/c.txt', b'one\r\n')
    write(d + '/dir/sub/d.txt', b'one\r\n')
    write(d + '/words', b'two\r\nlast\r\n')
    write(d + '/names', b'a.txt\r\nb.txt\r\n')

    def lines(code, output, *args):
        expect(code, output, 'findstr', *args, cwd=d)

    lines(0, 'one\nThree one\n', 'one', 'a.txt')
    lines(0, 'one\ntwo\nThree one\n', 'one two', 'a.txt')
    lines(1, '', '/c:one two', 'a.txt')
    lines(0, 'a.txt:one\na.txt:Three one\nb.txt:ONE\n', '/i', 'one', 'a.txt', 'b.txt')
    lines(0, 'a.txt:1:one\na.txt:4:Three one\n', '/n', 'one', '*.txt')
    lines(0, '1:one\n4:Three one\n', '/n', 'one', 'a.txt')
    lines(0, '0:one\n12:Three one\n', '/o', 'one', 'a.txt')
    lines(0, 'one\n', '/b', 'one', 'a.txt')
    lines(0, 'one\nThree one\n', '/e', 'one', 'a.txt')
    lines(0, 'one\n', '/x', 'one', 'a.txt')
    lines(0, 'two\n\nfoo.bar 12-34\n', '/v', 'one', 'a.txt')
    lines(0, 'a.txt\n', '/m', 'one', '*.txt')
    lines(0, 'dir\\c.txt:one\ndir\\sub\\d.txt:one\n', '/s', 'one', 'dir\\*.txt')
    lines(0, 'dir\\sub\\d.txt\n', '/s', '/m', 'one', 'dir\\d.txt')
    lines(0, 'one\nThree one\n', '/p', 'one', 'a.txt')
    lines(1, '', '/p', 'one', 'binary')
    lines(0, 'a.txt:two\nb.txt:last', '/g:words', 'a.txt', 'b.txt')
    lines(0, 'a.txt:one\na.txt:Three one\n', '/f:names', 'one')
    lines(0, '  dir:\nc.txt:one\n', '/d:dir', 'one', '*.txt')
    lines(1, 'FINDSTR: Cannot open none\n', 'one', 'none')
    # several options in one argument, and - instead of /
    lines(0, '1:one\n4:Three one\n', '/inc:ONE', 'a.txt')
    lines(0, 'one\n', '-x', 'one', 'a.txt')
    # regular expressions
    lines(0, 'foo.bar 12-34\n', '/r', '[0-9][0-9]*-[0-9]', 'a.txt')
    lines(0, 'foo.bar 12-34\n', '/r', '/c:[^a-z .T]', 'a.txt')
    lines(0, 'Three one\n', '^T.*e$', 'a.txt')
    lines(0, 'one\ntwo\n', '^[ot][nw][eo]$', 'a.txt')
    lines(0, '\n', '/r', '^$', 'a.txt')
    lines(0, 'one\nThree one\n', '\\<one\\>', 'a.txt')
    lines(1, '', '\\<ne', 'a.txt')
    lines(0, 'foo.bar 12-34\n', '/r', 'foo\\.bar', 'a.txt')
    lines(1, '', '/r', 'foo\\.ba\\.', 'a.txt')
    # without /r the first string decides, and here it has no operators
    lines(1, '', 'foo\\.bar', 'a.txt')
    # /c is literal unless /r is there
    lines(1, '', '/c:o.e', 'a.txt')
    lines(0, 'one\nThree one\n', '/r', '/c:o.e', 'a.txt')
    lines(1, '', '/l', 'o.e', 'a.txt')
    batch(0, 'one\n', d, '@type a.txt | findstr /v /r "^$ two Three foo"')
    batch(0, 'Three one\n', d, '@type a.txt | findstr /c:"ee one"')
    expect(2, 'FINDSTR: Bad command line\n', 'findstr')


def test_icacls(d):
    write(d + '/dir/a.txt')
    write(d + '/dir/sub/b.txt')

    def acl(name):
        """The entries of a file as pairs of a name and the text in parentheses."""
        ret, text = run('icacls', name, cwd=d + '/dir')
        check(ret == 0, 'icacls %s returned %d: %r' % (name, ret, text))
        return [line.strip().rsplit(':', 1) for line in text[len(name):].split('\n\n')[0].split('\n')]

    def inherited(name):
        # what the owner and others have comes from the mode of the directory
        return sorted(entry for entry in acl(name) if entry[0].startswith(('BUILTIN', 'NT AUTHORITY')))

    def change(*args):
        expect(0, rx(r'^processed file: .*\nSuccessfully processed \d+ files; Failed processing 0 files\n$'), 'icacls', *args, cwd=d + '/dir')

    change('a.txt', '/inheritance:r', '/grant:r', '*S-1-1-0:F')
    entries = acl('a.txt')
    check(['Everyone', '(F)'] in entries and not any('(I)' in rights for _, rights in entries), 'the ACL is %r' % entries)
    change('a.txt', '/grant', 'Users:(RX,W)')
    change('a.txt', '/grant', 'Users:(DE)')
    check(['BUILTIN\\Users', '(M)'] in acl('a.txt'), 'rights were not combined: %r' % acl('a.txt'))
    change('a.txt', '/grant:r', 'Users:R')
    check(['BUILTIN\\Users', '(R)'] in acl('a.txt'), 'rights were not replaced: %r' % acl('a.txt'))
    change('a.txt', '/deny', 'Users:(WD,AD)')
    check(acl('a.txt')[0] == ['BUILTIN\\Users', '(DENY)(WD,AD)'], 'the denial is not the first entry: %r' % acl('a.txt'))
    change('a.txt', '/remove', 'Users')
    check(not any(name == 'BUILTIN\\Users' for name, _ in acl('a.txt')), 'the user is still there: %r' % acl('a.txt'))
    # the entries of a directory are inherited in the ways that they say
    change('.', '/inheritance:r', '/grant:r', 'Users:(OI)(CI)F', '*S-1-5-11:(CI)R', '*S-1-5-4:(OI)R', '*S-1-5-18:(OI)(CI)(NP)R')
    change('sub', '/reset')
    check(inherited('sub') == [['BUILTIN\\Users', '(I)(OI)(CI)(F)'], ['NT AUTHORITY\\Authenticated Users', '(I)(CI)(R)'],
                                 ['NT AUTHORITY\\INTERACTIVE', '(I)(OI)(IO)(R)'], ['NT AUTHORITY\\SYSTEM', '(I)(R)']],
          'a directory has %r' % acl('sub'))
    change('a.txt', '/reset')
    check(inherited('a.txt') == [['BUILTIN\\Users', '(I)(F)'], ['NT AUTHORITY\\INTERACTIVE', '(I)(R)'], ['NT AUTHORITY\\SYSTEM', '(I)(R)']],
          'a file has %r' % sorted(acl('a.txt')))
    change('a.txt', '/inheritance:d')
    check(['BUILTIN\\Users', '(F)'] in acl('a.txt'), 'the ACEs were not copied: %r' % acl('a.txt'))
    # protected ACLs stay so when something else is changed
    change('a.txt', '/setowner', 'Administrators')
    change('a.txt', '/grant', 'Everyone:R')
    check(not any('(I)' in rights for _, rights in acl('a.txt')), 'the ACL is not protected any more: %r' % acl('a.txt'))
    before = acl('a.txt')
    change('a.txt', '/save', '..\\saved')
    change('a.txt', '/reset')
    change('.', '/restore', '..\\saved')
    check(acl('a.txt') == before, 'the ACL is %r and not %r' % (acl('a.txt'), before))
    change('a.txt', '/setintegritylevel', 'L')
    expect(0, rx(r'SID Found: a.txt\.\n'), 'icacls', 'a.txt', '/findsid', 'Everyone', cwd=d + '/dir')
    expect(0, rx(r'^Successfully processed 4 files'), 'icacls', '.', '/grant', 'Everyone:F', '/t', '/q', cwd=d + '/dir')
    expect(2, rx(r'^Successfully processed 0 files; Failed processing 1 files'), 'icacls', 'none', cwd=d)
    expect(1332 & 255, None, 'icacls', 'dir', '/grant', 'nobodyknows:F', cwd=d)
    expect(87, rx('^Invalid parameter "/bogus"'), 'icacls', 'dir', '/bogus', cwd=d)
    # the old way
    expect(0, 'processed file: a.txt\n', 'cacls', 'a.txt', '/e', '/p', 'Users:C', cwd=d + '/dir')
    expect(0, rx(r'BUILTIN\\Users:C\n'), 'cacls', 'a.txt', cwd=d + '/dir')
    expect(0, 'Are you sure (Y/N)?processed file: a.txt\n', 'cacls', 'a.txt', '/g', 'Everyone:F', stdin=b'y\n', cwd=d + '/dir')
    expect(0, 'a.txt Everyone:F\n\n', 'cacls', 'a.txt', cwd=d + '/dir')


def test_setx(d):
    def value(name, key='HKCU\\Environment'):
        ret, text = run('reg', 'query', key, '/v', name)
        return text.split(name)[-1].split() if ret == 0 else None

    system = 'HKLM\\System\\CurrentControlSet\\Control\\Session Manager\\Environment'
    expect(0, '\nSUCCESS: Specified value was saved.\n', 'setx', 'LswTest', 'some value')
    check(value('LswTest') == ['REG_SZ', 'some', 'value'], 'the variable is %r' % value('LswTest'))
    expect(0, rx(r'^some value\s*$'), 'cmd', '/c', 'echo %LswTest%')
    expect(0, rx('SUCCESS'), 'setx', 'LswTest', '%SystemRoot%\\x', '/m')
    check(value('LswTest', system) == ['REG_EXPAND_SZ', '%SystemRoot%\\x'], 'the variable is %r' % value('LswTest', system))
    expect(0, rx(r'^Extracted value is: %SystemRoot%\\x\n\nSUCCESS'), 'setx', 'LswTest', '/k', system.replace('HKLM', 'HKEY_LOCAL_MACHINE') + '\\LswTest')
    write(d + '/file', b'first line\r\nIP Address: 10.0.0.1\r\n')
    expect(0, '(0,0 first)(0,1 line)\n(1,0 IP)(1,1 Address:)(1,2 10.0.0.1)\n', 'setx', '/f', 'file', '/x', cwd=d)
    expect(0, rx('^Extracted value is: 10.0.0.1\n'), 'setx', 'LswTest', '/f', 'file', '/a', '1,2', cwd=d)
    expect(0, rx('^Extracted value is: 0\n'), 'setx', 'LswTest', '/f', 'file', '/r', '0,2', 'Address', '/d', ':.', cwd=d)
    expect(1, rx('^ERROR: Invalid syntax'), 'setx', 'LswTest')
    expect(1, rx("^ERROR: Invalid syntax. Default option is not allowed more than '2' time"), 'setx', 'LswTest', 'a', 'b')
    run('reg', 'delete', 'HKCU\\Environment', '/v', 'LswTest', '/f')
    run('reg', 'delete', system, '/v', 'LswTest', '/f')




CERTIFICATE = '''-----BEGIN CERTIFICATE-----
MIIBsTCCAVegAwIBAgIUZgYEDgEfwet+EmzbtEVQYBI5rJEwCgYIKoZIzj0EAwIw
LTEMMAoGA1UECgwDTFNXMR0wGwYDVQQDDBRMU1cgdGVzdCBjZXJ0aWZpY2F0ZTAg
Fw0yNjEyMjkwNzE4MDVaGA8yMDgxMTAwMTA3MTgwNVowLTEMMAoGA1UECgwDTFNX
MR0wGwYDVQQDDBRMU1cgdGVzdCBjZXJ0aWZpY2F0ZTBZMBMGByqGSM49AgEGCCqG
SM49AwEHA0IABDsicdtod+g08ZbS0QCZLvst8ueffVDTP76UkPDgJ6sjccDF+0h7
dQ24Jms0VhQo7HHylACC0FtZjkyxKri3BDmjUzBRMB0GA1UdDgQWBBRS6t8BAsQl
gtsQgWgwoFXNeb6YWTAfBgNVHSMEGDAWgBRS6t8BAsQlgtsQgWgwoFXNeb6YWTAP
BgNVHRMBAf8EBTADAQH/MAoGCCqGSM49BAMCA0gAMEUCIHapdhSsXD26VZZ3CMjH
DvNYyBib2UzojyBGUtysVmj2AiEAuZ5gbYPNstXhBSENSjio8u6KEcLp0LHK8ESr
2bpLmDw=
-----END CERTIFICATE-----
'''


def test_certutil(d):
    write(d + '/text', b'hello world')
    write(d + '/empty')
    done = 'CertUtil: -%s command completed successfully.\n'
    expect(0, 'SHA1 hash of text:\n2aae6c35c94fcfb415dbe95f408b9ce91ee846ed\n' + done % 'hashfile', 'certutil', '-hashfile', 'text', cwd=d)
    expect(0, 'MD5 hash of text:\n5eb63bbbe01eeed093cb22bb8f5acdc3\n' + done % 'hashfile', 'certutil', '/hashfile', 'text', 'md5', cwd=d)
    expect(0, rx('^b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9$'), 'certutil', '-hashfile', 'text', 'SHA256', cwd=d)
    expect(0xee, rx(r'^CertUtil: -hashfile command FAILED: 0x800703ee \(WIN32: 1006 ERROR_FILE_INVALID\)$'), 'certutil', '-hashfile', 'empty', cwd=d)
    expect(2, rx(r'^CertUtil: -hashfile command FAILED: 0x80070002 \(WIN32: 2 ERROR_FILE_NOT_FOUND\)$'), 'certutil', '-hashfile', 'none', cwd=d)
    # base64 and back
    expect(0, 'Input Length = 11\nOutput Length = 74\n' + done % 'encode', 'certutil', '-encode', 'text', 'encoded', cwd=d)
    check(tree(d)['encoded'] == b'-----BEGIN CERTIFICATE-----\r\naGVsbG8gd29ybGQ=\r\n-----END CERTIFICATE-----\r\n', 'encoded is %r' % tree(d)['encoded'])
    expect(80, rx('ERROR_FILE_EXISTS'), 'certutil', '-encode', 'text', 'encoded', cwd=d)
    expect(0, None, 'certutil', '-f', '-encode', 'text', 'encoded', cwd=d)
    expect(0, 'Input Length = 74\nOutput Length = 11\n' + done % 'decode', 'certutil', '-decode', 'encoded', 'decoded', cwd=d)
    check(tree(d)['decoded'] == b'hello world', 'decoded is %r' % tree(d)['decoded'])
    write(d + '/plain', b'aGVsbG8g\r\nd29ybGQ=\r\n')
    expect(0, None, 'certutil', '-f', '-decode', 'plain', 'decoded', cwd=d)
    check(tree(d)['decoded'] == b'hello world', 'decoded is %r' % tree(d)['decoded'])
    expect(0, None, 'certutil', '-encodehex', 'text', 'hex', cwd=d)
    check(tree(d)['hex'].startswith(b'0000\t68 65 6c 6c 6f 20 77 6f  72 6c 64'), 'hex is %r' % tree(d)['hex'])
    expect(0, None, 'certutil', '-decodehex', '-f', 'hex', 'decoded', cwd=d)
    check(tree(d)['decoded'] == b'hello world', 'decoded is %r' % tree(d)['decoded'])
    expect(0, None, 'certutil', '-f', '-encodehex', 'text', 'hex', '12', cwd=d)
    check(tree(d)['hex'].strip() == b'68656c6c6f20776f726c64', 'hex is %r' % tree(d)['hex'])
    # stores
    write(d + '/test.cer', CERTIFICATE)
    expect(0, rx(r'Subject: .*LSW test certificate[^\0]*Cert Hash\(sha1\): 958f54b0ccfd5002b3365048fb2d4f772ce7abf9'), 'certutil', '-dump', 'test.cer', cwd=d)
    for options in (), ('-user',):
        add = ('certutil', *options, '-addstore', 'TrustedPublisher', 'test.cer')
        expect(0, 'TrustedPublisher "Trusted Publishers"\nSignature matches Public Key\nCertificate "LSW test certificate" added to store.\n' +
               done % 'addstore', *add, cwd=d)
        expect(0, rx('already in store'), *add, cwd=d)
        expect(0, rx('Subject: .*LSW test certificate'), 'certutil', *options, '-store', 'TrustedPublisher', '958f54b0ccfd5002b3365048fb2d4f772ce7abf9')
        expect(0, rx('Subject: .*LSW test certificate'), 'certutil', *options, '-store', 'TrustedPublisher')
        expect(0, rx(r'Deleting Certificate \d+'), 'certutil', *options, '-delstore', 'TrustedPublisher', '958f54b0ccfd5002b3365048fb2d4f772ce7abf9')
        expect(4, rx('FAILED: 0x80092004'), 'certutil', *options, '-store', 'TrustedPublisher', '958f54b0ccfd5002b3365048fb2d4f772ce7abf9')
    # downloads
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            found = self.path == '/some/file.bin?x=1'
            self.send_response(200 if found else 404)
            self.send_header('Content-Length', '20000' if found else '0')
            self.end_headers()
            if found:
                self.wfile.write(b'data' * 5000)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = 'http://127.0.0.1:%d/' % server.server_port
        expect(0, '****  Online  ****\n  0000  ...\n  4e20\n' + done % 'URLCache', 'certutil', '-urlcache', '-split', '-f', url + 'some/file.bin?x=1', cwd=d)
        check(tree(d).get('file.bin') == b'data' * 5000, 'the file is not the one from the server')
        expect(0, None, 'certutil', '-urlcache', '-f', url + 'some/file.bin?x=1', 'other', cwd=d)
        check(tree(d).get('other') == b'data' * 5000, 'the file is not the one from the server')
        expect(0x94, rx('FAILED: 0x80190194'), 'certutil', '-urlcache', '-f', url + 'none', 'nothing', cwd=d)
        check('nothing' not in tree(d), 'there is a file without a download')
        server.shutdown()
    expect(0x57, rx('Missing argument'), 'certutil', '-hashfile')
    expect(0, rx('^  -hashfile'), 'certutil', '-?')


def test_shutdown(d):
    expect(0, rx('^Usage: shutdown'), 'shutdown')
    expect(87, rx('^Usage: shutdown'), 'shutdown', '/s', '/t', 'x')
    expect(1116 & 255, rx(r'\(1116\)$'), 'shutdown', '/a')
    expect(53, rx(r'\(53\)$'), 'shutdown', '/s', '/m', '\\\\othermachine')
    # one that is stopped before its time
    sleeper = subprocess.Popen([lsw, 'cmd', '/c', 'ping -n 60 127.0.0.1 >nul'])
    time.sleep(1)
    expect(0, '', 'shutdown', '/s', '/t', '20', '/c', 'some "comment"')
    expect(1190 & 255, rx(r'\(1190\)$'), 'shutdown', '-r')
    expect(0, '', 'shutdown', '-a')
    expect(1116 & 255, None, 'shutdown', '/a')
    expect(0, '', 'shutdown', '/r', '/t', '20')
    expect(0, '', 'shutdown', '/a')
    check(sleeper.poll() is None, 'the program was ended although the shutdown was stopped')
    # and one that takes place
    start = time.monotonic()
    expect(0, '', 'shutdown', '/s', '/t', '2')
    try:
        sleeper.wait(20)
        check(time.monotonic() - start >= 2, 'the shutdown was early')
    except subprocess.TimeoutExpired:
        sleeper.kill()
        check(False, 'the shutdown has not ended the program')
    # a new session starts with the next program, once the last one has come to its end
    time.sleep(2)
    expect(0, rx('Windows'), 'cmd', '/c', 'ver')


def batch(code, output, d, text, *args, **kwargs):
    """Runs the lines as a batch file in the directory d."""
    write(d + '/test.cmd', text.strip('\n').replace('\n', '\r\n') + '\r\n')
    return expect(code, output, 'cmd', '/c', windows(d + '/test.cmd'), *args, cwd=d, **kwargs)


def test_cmd(d):
    write(d + '/dir/a.txt', b'one\r\n')
    write(d + '/dir/b.txt', b'two\r\n')
    write(d + '/list.txt', b';comment\r\nk1=v1;v2\r\n\r\n k2=v3\r\n')
    # the names go to the standard error, but only with a wildcard
    expect(0, 'one\ntwo\n\ndir\\a.txt\n\n\n\ndir\\b.txt\n\n\n', 'cmd', '/c', 'type dir\\*.txt', cwd=d)
    expect(0, 'one\n', 'cmd', '/c', 'type dir\\a.txt', cwd=d)
    expect(1, rx('not found|cannot find'), 'cmd', '/c', 'type dir\\*.none', cwd=d)
    # scripts convert files with TYPE
    write(d + '/unicode.txt', b'\xff\xfe' + ('caf\xe9\r\n' * 1000).encode('utf-16-le'))
    write(d + '/oem.txt', ('caf\xe9\r\n' * 1000).encode('cp437'))
    expect(0, '', 'cmd', '/c', 'type unicode.txt > oem2.txt', cwd=d)
    expect(0, '', 'cmd', '/u', '/c', 'type oem.txt > unicode2.txt', cwd=d)
    with open(d + '/oem2.txt', 'rb') as f:
        check(f.read() == ('caf\xe9\r\n' * 1000).encode('cp437'), 'conversion from Unicode')
    with open(d + '/unicode2.txt', 'rb') as f:
        check(f.read() == ('caf\xe9\r\n' * 1000).encode('utf-16-le'), 'conversion to Unicode')
    batch(0, 'one\n', d, '''
@echo off
for /f "tokens=1" %%a in ('type dir\\a.txt') do @echo %%a&& rem.
''')
    # lines that begin with ; are comments unless it's a delimiter or eol is something else
    batch(0, '[k1] [v1;v2]\n[ k2] [v3]\nk1=v1\n k2=v3\n', d, '''
@echo off
for /f "tokens=1,2 delims==" %%a in (list.txt) do echo [%%a] [%%b]
for /f "eol=c tokens=1 delims=;" %%a in (list.txt) do echo %%a
''')
    # carets count only where there is something to expand later
    batch(0, 'a^b\nX!\nvalue\nyes\n', d, '''
@echo off
setlocal enabledelayedexpansion
set v=value
set n=v
echo a^^b
echo X^^!
echo !%n%!
for %%i in (v) do if "!%%i!"=="value" echo yes
''')
    batch(0, 'x [] [.txt] [a] [dir\\]\n', d, '''
@echo off
for %%i in (dir\\a.txt) do for %%j in (noext) do echo x [%%~xj] [%%~xi] [%%~ni] [dir\\]
''')
    # what echo has in front of its text
    batch(0, 'a\na\na\na\na\na\n\n\n', d, '''
@echo off
echo,a
echo;a
echo=a
echo(a
echo:a
echo[a
echo.
echo(
''')
    text = expect(0, rx(r'^\nMicrosoft Windows \[Version \d+\.\d+\.\d+\.\d+\]\n$'), 'cmd', '/c', 'ver')
    expect(0, rx(r'^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d\d/\d\d/\d{4}\|[ 12]\d:\d\d:\d\d\.\d\d\n$'), 'cmd', '/c', 'echo %DATE%^|%TIME%')
    expect(0, rx(r'^\w{3} \d\d/\d\d/\d{4} ?\n\d\d:\d\d [AP]M\n$'), 'cmd', '/c', 'date /t & time /t')
    expect(0, rx(r'^\d\d/\d\d/\d{4} \d\d:\d\d [AP]M 5\n$'), 'cmd', '/c', 'for %i in (dir\\a.txt) do @echo %~tzi', cwd=d)
    # the last error of set /a is 1073750993, of which only a byte is left here
    batch(209, '1\n1\n9169\n1073750989\n1073750993\nnew\nTarget to GOTO not found\n', d, '''
@echo off
call :missing
echo %errorlevel%
ver > nul
set /p x=< nul
echo %errorlevel%
cmd /c exit 9169
echo %errorlevel%
set /a 1+ 2> nul
echo %errorlevel%
set /a x=1/0 2> nul
echo %errorlevel%
if cmdextversion 2 echo new
''')
    batch(0, 'big\n4 -2147483648\n-1 1 10\n', d, '''
@echo off
if 99999999999 gtr 1 echo big
set /a x=0x10 ^>^> 2
set /a y=2147483647+1
echo %x% %y%
set /a y=-1,z=-7%%3+2
set /a "x=5,x*=2"
echo %y% %z% %x%
''')
    # the result is only there when no batch file runs
    expect(0, '6', 'cmd', '/c', 'set /a 2*3')
    expect(3, '6', 'cmd', '/c', 'set /a 2*3 & exit 3')
    batch(0, '6\n', d, '''
@echo off
for /f %%i in ('set /a 2*3') do echo %%i
''')
    # a writer ends when nobody reads what it writes
    write(d + '/big.txt', b'0123456789abcdef\r\n' * 20000)
    expect(0, rx('version', re.I), 'cmd', '/c', 'type big.txt | ver', cwd=d)


class WebServer:
    """A server for the programs that transfer files."""
    def __init__(self):
        test = self
        self.requests = []
        self.failures = 0

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def handle(self):
                with contextlib.suppress(ConnectionError):
                    super().handle()

            def answer(self, status, data=b'', **headers):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name.replace('_', '-'), value)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(data)

            def do_GET(self):
                size = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(size)
                test.requests.append((self.command, self.path, dict(self.headers), body))
                path = self.path.split('?')[0]
                if path == '/file.bin':
                    data = bytes(range(256)) * 100
                    if 'Range' in self.headers:
                        start, _, end = self.headers['Range'][6:].partition('-')
                        part = data[int(start):int(end) + 1 if end else None]
                        return self.answer(206, part, Content_Range='bytes %s-%d/%d' % (start, int(start) + len(part) - 1, len(data)))
                    return self.answer(200, data, Content_Type='application/x-test', Last_Modified='Fri, 02 Jan 2015 03:04:05 GMT')
                if path == '/named':
                    return self.answer(200, b'named', Content_Disposition='attachment; filename="..\\given.txt"')
                if path == '/moved':
                    return self.answer(302, b'elsewhere', Location='/echo?moved')
                if path == '/other':
                    return self.answer(302, Location='http://localhost:%d/echo' % self.server.server_port)
                if path == '/loop':
                    return self.answer(302, Location='/loop')
                if path == '/cookie':
                    return self.answer(200, b'', Set_Cookie='name=value; Path=/; Max-Age=1000')
                if path == '/flaky':
                    test.failures += 1
                    return self.answer(503 if test.failures < 3 else 200, b'done' if test.failures >= 3 else b'')
                if path == '/slow':
                    time.sleep(5)
                    return self.answer(200)
                if path == '/echo':
                    return self.answer(200, b'%s %s' % (self.command.encode(), body))
                self.answer(404, b'there is no such thing')

            do_POST = do_PUT = do_HEAD = do_DELETE = do_GET

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.handle_error = lambda *args: None  # clients may hang up
        self.url = 'http://127.0.0.1:%d/' % self.server.server_port

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


def test_curl(d):
    data = bytes(range(256)) * 100
    with WebServer() as web:
        def headers():
            return web.requests[-1][2]

        expect(0, 'GET ', 'curl', '-s', web.url + 'echo')
        check(headers()['User-Agent'].startswith('curl/') and headers()['Accept'] == '*/*', 'the headers were %r' % headers())
        expect(0, rx('100 25600  100 25600'), 'curl', '-o', 'out.bin', web.url + 'file.bin', cwd=d)
        check(tree(d)['out.bin'] == data, 'the file is wrong')
        expect(0, '', 'curl', '-fsSLRO', web.url + 'file.bin?x', cwd=d)
        check(tree(d)['file.bin'] == data, 'the file with the name of the server is wrong')
        check(int(os.stat(d + '/file.bin').st_mtime) == 1420167845, 'the time is %d' % os.stat(d + '/file.bin').st_mtime)
        expect(0, '', 'curl', '-sOJ', web.url + 'named', cwd=d)
        check(tree(d).get('given.txt') == b'named', 'the name of the header was not used: %r' % sorted(tree(d)))
        expect(0, '', 'curl', '-s', '--create-dirs', '-o', 'a/b/c.bin', web.url + 'file.bin', cwd=d)
        check(tree(d).get('a/b/c.bin') == data, 'the directories were not made')
        # going on, and parts
        write(d + '/part.bin', data[:10000])
        expect(0, '', 'curl', '-s', '-C', '-', '-o', 'part.bin', web.url + 'file.bin', cwd=d)
        check(tree(d)['part.bin'] == data, 'the rest of the file was not added')
        expect(0, 'ABC', 'curl', '-s', '-r', '65-67', web.url + 'file.bin')
        # data
        expect(0, 'POST a=1&b=2', 'curl', '-s', '-d', 'a=1', '--data', 'b=2', web.url + 'echo')
        check(headers()['Content-Type'] == 'application/x-www-form-urlencoded', 'the headers were %r' % headers())
        write(d + '/data', b'x=1\r\ny')
        expect(0, 'POST x=1y', 'curl', '-s', '-d', '@data', web.url + 'echo', cwd=d)
        expect(0, 'POST x=1\ny', 'curl', '-s', '--data-binary', '@data', web.url + 'echo', cwd=d)
        expect(0, 'POST q=a%20%26b', 'curl', '-s', '--data-urlencode', 'q=a &b', web.url + 'echo', cwd=d)
        expect(0, 'POST [1]', 'curl', '-s', '--json', '[1]', web.url + 'echo')
        check(headers()['Content-Type'] == 'application/json', 'the headers were %r' % headers())
        expect(0, 'GET ', 'curl', '-sG', '-d', 'a=1', web.url + 'echo')
        check(web.requests[-1][1] == '/echo?a=1', 'the address was %r' % web.requests[-1][1])
        expect(0, None, 'curl', '-s', '-F', 'text=some', '-F', 'up=@data;type=text/x', web.url + 'echo', cwd=d)
        check(re.fullmatch(rb'--(-+\w+)\r\nContent-Disposition: form-data; name="text"\r\n\r\nsome\r\n--\1\r\nContent-Disposition: form-data; '
                           rb'name="up"; filename="data"\r\nContent-Type: text/x\r\n\r\nx=1\r\ny\r\n--\1--\r\n', web.requests[-1][3]),
              'the form was %r' % web.requests[-1][3])
        expect(0, 'PUT x=1\ny', 'curl', '-s', '-T', 'data', web.url + 'echo', cwd=d)
        expect(0, 'DELETE ', 'curl', '-s', '-X', 'DELETE', web.url + 'echo')
        # headers, names and redirections
        expect(0, None, 'curl', '-s', '-H', 'X-Test: 1', '-A', 'me', '-e', 'there', '-u', 'user:pass', web.url + 'echo')
        check([headers().get(name) for name in ('X-Test', 'User-Agent', 'Referer', 'Authorization')] ==
              ['1', 'me', 'there', 'Basic dXNlcjpwYXNz'], 'the headers were %r' % headers())
        expect(0, 'elsewhere', 'curl', '-s', web.url + 'moved')
        expect(0, 'GET ', 'curl', '-sL', '-d', 'x', web.url + 'moved')
        expect(0, 'GET ', 'curl', '-sL', '-u', 'user:pass', '-H', 'X-Test: 1', web.url + 'other')
        check('Authorization' not in headers() and headers().get('X-Test') == '1', 'the password went to another server')
        expect(47, rx(r'^curl: \(47\) Maximum \(3\) redirects followed$'), 'curl', '-sSL', '--max-redirs', '3', web.url + 'loop')
        expect(0, rx('^HTTP/1.1 200 OK\n[^\0]*Content-Type: application/x-test\n[^\0]*\n\n$'), 'curl', '-sI', web.url + 'file.bin')
        expect(0, rx('^HTTP/1.1 200 OK\n[^\0]*\n\nGET $'), 'curl', '-si', web.url + 'echo')
        # cookies
        expect(0, None, 'curl', '-s', '-c', 'jar', web.url + 'cookie', cwd=d)
        check(re.search(rb'^127.0.0.1\tFALSE\t/\tFALSE\t\d+\tname\tvalue\r\n', tree(d)['jar'], re.M), 'the cookies are %r' % tree(d)['jar'])
        expect(0, None, 'curl', '-s', '-b', 'jar', web.url + 'echo', cwd=d)
        check(headers().get('Cookie') == 'name=value', 'the cookie was not sent: %r' % headers())
        expect(0, None, 'curl', '-s', '-b', 'a=b', web.url + 'echo')
        check(headers().get('Cookie') == 'a=b', 'the cookie was not sent: %r' % headers())
        # values at the end and errors
        expect(0, '404 22 0\n', 'curl', '-s', '-o', 'x', '-w', '%{http_code} %{size_download} %{num_redirects}\\n', web.url + 'none', cwd=d)
        expect(22, 'curl: (22) The requested URL returned error: 404\n', 'curl', '-sSf', '-o', 'y', web.url + 'none', cwd=d)
        check('y' not in tree(d), 'there is a file after an error')
        expect(22, '', 'curl', '-sf', web.url + 'none')
        expect(22, 'there is no such thing', 'curl', '-s', '--fail-with-body', web.url + 'none')
        expect(0, 'done', 'curl', '-s', '--retry', '5', '--retry-delay', '1', web.url + 'flaky')
        expect(28, rx(r'^curl: \(28\) '), 'curl', '-sS', '-m', '1', web.url + 'slow')
        expect(6, rx(r'^curl: \(6\) Could not resolve host: no.such.invalid$'), 'curl', '-sS', 'http://no.such.invalid/')
        port = socket.socket()
        port.bind(('127.0.0.1', 0))
        expect(7, rx(r'^curl: \(7\) Failed to connect to 127.0.0.1 port \d+'), 'curl', '-sS', 'http://127.0.0.1:%d/' % port.getsockname()[1])
        port.close()
        expect(1, rx(r'^curl: \(1\) Protocol "gopher" not supported'), 'curl', '-sS', 'gopher://x/')
    expect(0, 'x=1\ny', 'curl', '-s', 'file:///Z:%s/data' % d)
    expect(37, rx(r'^curl: \(37\)'), 'curl', 'file:///Z:%s/none' % d)
    expect(2, rx('^curl: option --bogus: is unknown'), 'curl', '--bogus')
    expect(0, rx(r'^curl \d+\.\d+\.\d+ '), 'curl', '--version')


def test_tar(d):
    long_name = 'long' * 20 + '/' + 'name' * 30
    files = {'one.txt': b'one\n', 'sub/two.bin': bytes(range(256)) * 700, 'sub/deep/empty': b'', long_name: b'far', 'ü.txt': b'umlaut'}
    for name, data in files.items():
        write(d + '/src/' + name, data)
    os.utime(d + '/src/one.txt', (1420167845, 1420167845))

    def same(got, wanted, what):
        got = {name: data for name, data in got.items() if data is not None}
        check(got == wanted, '%s: there is %r' % (what, {name: data if len(data) < 20 else len(data) for name, data in got.items()}))

    for archive, options, module in (('a.tar', ['-cf'], tarfile), ('a.tgz', ['-czf'], tarfile), ('b.tar.gz', ['-acf'], tarfile), ('a.zip', ['-a', '-c', '-f'], zipfile)):
        expect(0, '', 'tar', *options, archive, '-C', 'src', '.', cwd=d)
        # what it writes can be read by others
        if module is tarfile:
            with tarfile.open(d + '/' + archive) as tar:
                found = {info.name.removeprefix('./'): tar.extractfile(info).read() for info in tar if info.isfile()}
        else:
            with zipfile.ZipFile(d + '/' + archive) as archive_file:
                check(archive_file.testzip() is None, 'the archive is damaged')
                found = {name.removeprefix('./'): archive_file.read(name) for name in archive_file.namelist() if not name.endswith('/')}
        same(found, files, archive)
        # and by itself
        os.mkdir(d + '/' + archive + '.out')
        expect(0, '', 'tar', '-xf', archive, '-C', archive + '.out', cwd=d)
        same(tree(d + '/' + archive + '.out'), files, archive + ' extracted')
        check(abs(os.stat(d + '/' + archive + '.out/one.txt').st_mtime - 1420167845) < 2, 'the time was not restored')
    # archives of others
    with tarfile.open(d + '/other.tar.gz', 'w:gz', format=tarfile.GNU_FORMAT) as tar:
        tar.add(d + '/src', 'top')
        for name in ('../evil', '/abs.txt'):
            info = tarfile.TarInfo(name)
            info.size = 3
            tar.addfile(info, io.BytesIO(b'bad'))
        info = tarfile.TarInfo('top/link')
        info.type, info.linkname = tarfile.LNKTYPE, 'top/one.txt'
        tar.addfile(info)
    os.mkdir(d + '/other')
    expect(1, "tar: ../evil: Path contains '..'\ntar: Error exit delayed from previous errors.\n", 'tar', 'xzf', '..\\other.tar.gz', cwd=d + '/other')
    same(tree(d + '/other'), {**{'top/' + name: data for name, data in files.items()}, 'abs.txt': b'bad', 'top/link': b'one\n'}, 'other.tar.gz')
    check(not os.path.exists(d + '/evil'), 'a file was written outside')
    os.mkdir(d + '/part')
    expect(0, 'x two.bin\n', 'tar', '-xvf', 'other.tar.gz', '-C', 'part', '--strip-components=2', 'top/sub/two.bin', cwd=d)
    same(tree(d + '/part'), {'two.bin': files['sub/two.bin']}, 'a part')
    with zipfile.ZipFile(d + '/other.zip', 'w') as archive_file:
        archive_file.writestr('stored.txt', 'stored')
        archive_file.writestr(zipfile.ZipInfo('dir/packed.txt'), 'packed' * 100, zipfile.ZIP_DEFLATED)
    expect(0, 'stored.txt\ndir/packed.txt\n', 'tar', '-tf', 'other.zip', cwd=d)
    expect(0, 'packed' * 100, 'tar', '-xOf', 'other.zip', 'dir', cwd=d)
    # lists
    expect(0, rx(r'^-rw-r--r--  0 \S+ +\S+ +4 Jan  2  2015 ./one.txt\n'), 'tar', '-tvf', 'a.tar', '*one.txt', cwd=d)
    expect(1, 'tar: nothing: Not found in archive\ntar: Error exit delayed from previous errors.\n', 'tar', '-tf', 'a.tar', 'nothing', cwd=d)
    # choosing files
    write(d + '/x1.txt', b'1')
    write(d + '/x2.txt', b'2')
    write(d + '/list', b'x2.txt\r\n')
    expect(0, 'a x1.txt\na x2.txt\n', 'tar', '-cvf', 'x.tar', 'x*.txt', cwd=d)
    expect(0, 'x1.txt\nx2.txt\n', 'tar', '-tf', 'x.tar', cwd=d)
    expect(0, '', 'tar', '-rf', 'x.tar', 'list', cwd=d)
    expect(0, 'x1.txt\nx2.txt\nlist\n', 'tar', 'tf', 'x.tar', cwd=d)
    expect(0, '', 'tar', '-cf', 'y.tar', '-T', 'list', cwd=d)
    expect(0, 'x2.txt\n', 'tar', '-tf', 'y.tar', cwd=d)
    expect(0, '', 'tar', '-cf', 'z.tar', '--exclude', '*.txt', '--exclude=deep', 'src/sub', 'x*.txt', cwd=d)
    expect(0, 'src/sub/\nsrc/sub/two.bin\n', 'tar', '-tf', 'z.tar', cwd=d)
    expect(1, rx("^tar: Error opening archive: Failed to open 'none.tar'"), 'tar', '-xf', 'none.tar', cwd=d)
    expect(1, rx('^tar: Unrecognized archive format'), 'tar', '-tf', 'list', cwd=d)
    expect(0, 'x1.txt\nx2.txt\nlist\n', 'cmd', '/c', 'tar -cf - x1.txt x2.txt list | tar -tf -', cwd=d)


def test_cmdkey(d):
    run('cmdkey', '/delete:lsw-test')
    expect(0, '\nCurrently stored credentials for lsw-test:\n\n* NONE *\n', 'cmdkey', '/list:lsw-test')
    expect(1, '\nCMDKEY: Element not found.\n', 'cmdkey', '/delete:lsw-test')
    expect(0, '\nCMDKEY: Credential added successfully.\n', 'cmdkey', '/add:lsw-test', '/user:me', '/pass:secret')
    expect(0, rx(r'^    Target: Domain:target=lsw-test\n    Type: Domain Password\n    User: me\n'), 'cmdkey', '/list')
    expect(0, '\nCMDKEY: Credential deleted successfully.\n', 'cmdkey', '/delete:lsw-test')
    expect(0, rx('added successfully'), 'cmdkey', '/generic:lsw-test', '/user:me', '/pass', stdin=b'secret\r\n')
    expect(0, rx(r'^    Target: LegacyGeneric:target=lsw-test\n    Type: Generic\n    User: me\n'), 'cmdkey', '/list:lsw-test')
    expect(0, None, 'cmdkey', '/delete:LegacyGeneric:target=lsw-test')
    expect(1, rx('parameters are incorrect'), 'cmdkey', '/add:lsw-test')


def test_system():
    expect(0, 'Updating policy...\n\nComputer Policy update has completed successfully.\nUser Policy update has completed successfully.\n\n', 'gpupdate', '/force')
    expect(0, 'Updating policy...\n\nUser Policy update has completed successfully.\n\n', 'gpupdate', '/target:user', '/wait:0')
    expect(1, 'Unrecognized parameter: /x\n', 'gpupdate', '/x')
    expect(0, rx('No items found that satisfy the query'), 'vssadmin', 'list', 'shadows')
    expect(1, rx('No items found that satisfy the query'), 'vssadmin', 'delete', 'shadows', '/all', '/quiet')
    expect(0, rx(r'^Volume path: C:\\\n    Volume name: \\\\\?\\Volume\{'), 'vssadmin', 'list', 'volumes')
    expect(2, rx('Invalid command'), 'vssadmin', 'bogus')
    expect(0, rx('^INFO: No shared open files found.$'), 'openfiles', '/query')
    expect(1, rx("Invalid argument/option - '/x'"), 'openfiles', '/x')


def test_sfc():
    expect(0, rx('^Windows Resource Protection did not find any integrity violations.$'), 'sfc', '/verifyonly')
    expect(0, rx('did not find any integrity violations'), 'sfc', '/verifyfile=c:\\windows\\system32\\kernel32.dll')
    expect(1, rx('could not perform the requested operation'), 'sfc', '/verifyfile=c:\\windows\\system32\\none.dll')
    expect(0, rx('SCANNOW'), 'sfc', '/?')


def test_query():
    for program in (['quser'], ['query', 'user'], ['quser', 'console'], ['quser', '%d' % 1]):
        code, text = run(*program)
        check(code == 0 and re.fullmatch(r' USERNAME              SESSIONNAME        ID  STATE   IDLE TIME  LOGON TIME\n>\S.{20} console +\d+  Active +none   \S.*\n', text),
              '%s returned %d, %r' % (program, code, text))
    expect(1, 'No User exists for nobody-there\n', 'quser', 'nobody-there')
    expect(0, rx(r'^>console +\S+ +\d+  Active'), 'qwinsta')
    expect(0, rx(r'^>console +\S+ +\d+  Active'), 'query', 'session')
    expect(0, rx(r'^ USERNAME              SESSIONNAME         ID    PID  IMAGE\n[^\0]*^>\S.{20} console +\d+ +\d+  qprocess.exe$'), 'qprocess')
    expect(1, None, 'query', 'bogus')
    # the box disappears by itself
    expect(0, rx(r'^Sending message to session Console, display time 1\nTimeout on message to session Console'), 'msg', '*', '/v', '/w', '/time:1', 'some', 'text')
    expect(0, '', 'msg', '1', '/time:1', stdin=b'from a pipe')
    expect(1, 'nobody-there does not exist or is disconnected\n', 'msg', 'nobody-there', 'text')


def test_comp(d):
    write(d + '/a.txt', b'one\r\ntwo\r\n')
    write(d + '/b.txt', b'one\r\nTwO\r\n')
    write(d + '/long.txt', b'one\r\ntwo\r\nthree\r\n')
    write(d + '/x/a.txt', b'one\r\ntwo\r\n')
    write(d + '/x/b.txt', b'0ne\r\nTwO\r\n')
    expect(0, 'Comparing a.txt and x\\a.txt...\nFiles compare OK\n\n', 'comp', 'a.txt', 'x', '/m', cwd=d)
    expect(1, 'Comparing a.txt and b.txt...\nCompare error at OFFSET 5\nfile1 = 74\nfile2 = 54\n'
              'Compare error at OFFSET 7\nfile1 = 6F\nfile2 = 4F\n\n', 'comp', 'a.txt', 'b.txt', '/m', cwd=d)
    expect(1, 'Comparing a.txt and b.txt...\nCompare error at LINE 2\nfile1 = t\nfile2 = T\n'
              'Compare error at LINE 2\nfile1 = o\nfile2 = O\n\n', 'comp', 'a.txt', 'b.txt', '/m', '/a', '/l', cwd=d)
    expect(0, rx('^Files compare OK$'), 'comp', 'a.txt', 'b.txt', '/m', '/c', cwd=d)
    expect(1, 'Comparing a.txt and long.txt...\nFiles are different sizes.\n\n', 'comp', 'a.txt', 'long.txt', '/m', cwd=d)
    expect(0, rx('^Files compare OK$'), 'comp', 'a.txt', 'long.txt', '/m', '/n=2', cwd=d)
    expect(1, rx(r'^Comparing a.txt and x\\a.txt...\nFiles compare OK\n\nComparing b.txt and x\\b.txt...\nCompare error at OFFSET 0\n'),
           'comp', '?.txt', 'x\\*.*', '/m', '/c', cwd=d)
    expect(2, rx("^Can't find/open file: none.txt$"), 'comp', 'none.txt', 'a.txt', '/m', cwd=d)
    expect(0, rx(r'OK\n\nCompare more files \(Y/N\) \? $'), 'comp', 'a.txt', 'a.txt', cwd=d, stdin=b'n\r\n')
    expect(0, rx(r'second file to compare: Option: Comparing a.txt and a.txt'), 'comp', cwd=d, stdin=b'a.txt\r\na.txt\r\n\r\nn\r\n')


def test_replace(d):
    write(d + '/new/a.txt', b'new a')
    write(d + '/new/b.txt', b'new b')
    write(d + '/old/a.txt', b'old a')
    write(d + '/old/sub/a.txt', b'old sub')
    expect(0, 'Replacing old\\a.txt\n1 file(s) replaced\n', 'replace', 'new\\*.txt', 'old', cwd=d)
    expect(0, 'Adding old\\b.txt\n1 file(s) added\n', 'replace', 'new\\*.txt', 'old', '/a', cwd=d)
    expect(0, 'No files added\n', 'replace', 'new\\*.txt', 'old', '/a', cwd=d)
    expect(0, rx(r'^Replacing old\\sub\\a.txt\n2 file\(s\) replaced$'), 'replace', 'new\\a.txt', 'old', '/s', cwd=d)
    check({name: data for name, data in tree(d + '/old').items() if data} == {'a.txt': b'new a', 'b.txt': b'new b', 'sub/a.txt': b'new a'},
          'there is %r' % tree(d + '/old'))
    # only older ones, protected ones and questions
    write(d + '/new/a.txt', b'newer')
    os.utime(d + '/new/a.txt', (1000000000, 1000000000))
    expect(0, 'No files replaced\n', 'replace', 'new\\a.txt', 'old', '/u', cwd=d)
    os.chmod(d + '/old/a.txt', 0o444)
    expect(5, rx(r'^Access denied\. - old\\a.txt$'), 'replace', 'new\\a.txt', 'old', cwd=d)
    expect(0, rx('^1 file'), 'replace', 'new\\a.txt', 'old', '/r', cwd=d)
    expect(0, 'Replace old\\a.txt? (Y/N) No files replaced\n', 'replace', 'new\\a.txt', 'old', '/p', cwd=d, stdin=b'n\r\n')
    expect(2, 'No files found - new\\*.none\n', 'replace', 'new\\*.none', 'old', cwd=d)
    expect(3, None, 'replace', 'new\\a.txt', 'nowhere', cwd=d)
    expect(11, 'Parameter format not correct\n', 'replace', 'new\\a.txt', 'old', '/a', '/u', cwd=d)
    expect(11, 'Source path required\n', 'replace')


def test_compact(d):
    write(d + '/a.txt', b'12345')
    write(d + '/sub/b.txt', b'1')
    expect(0, rx(r'^ Listing Z:.*\\\n New files added to this directory will not be compressed.\n\n        5 : +\d+ = \d+\.\d to 1   a.txt\n\n'
                 r'Of 1 files within 1 directories\n0 are compressed and 1 are not compressed.\n5 total bytes'), 'compact', cwd=d)
    expect(0, rx('^Of 2 files within 2 directories$'), 'compact', '/s', cwd=d)
    expect(0, rx('^Of 1 files within 1 directories$'), 'compact', '/q', 'a.*', cwd=d)
    # what the file system can't do isn't claimed
    expect(1, rx('^The file system does not support compression.$'), 'compact', '/c', 'a.txt', cwd=d)
    expect(0, rx('^0 files within 1 directories were uncompressed.$'), 'compact', '/u', 'a.txt', cwd=d)
    expect(1, None, 'compact', 'none.txt', cwd=d)
    expect(0, rx('not in the Compact state'), 'compact', '/CompactOs:query')


def test_mountvol(d):
    code, text = run('mountvol')
    match = re.search(r'^    (\\\\\?\\Volume\{[-0-9a-f]+\}\\)\n        C:\\$', text, re.M | re.I)
    check(code == 0 and match, 'the volume of C: is not listed: %r' % text)
    expect(0, '    %s\n' % match[1], 'mountvol', 'c:', '/l')
    os.mkdir(d + '/point')
    expect(0, '', 'mountvol', 'point', match[1], cwd=d)
    expect(0, '    %s\n' % match[1], 'mountvol', 'point', '/l', cwd=d)
    expect(0, 'there\n', 'cmd', '/c', 'if exist point\\windows\\system32 echo there', cwd=d)
    expect(0, '', 'mountvol', 'point\\', '/d', cwd=d)
    expect(0, 'empty\n', 'cmd', '/c', 'if not exist point\\windows if exist point echo empty', cwd=d)
    expect(1, None, 'mountvol', 'point', '/l', cwd=d)
    expect(1, None, 'mountvol', 'point', '\\\\?\\Volume{00000000-0000-0000-0000-000000000000}\\', cwd=d)
    expect(1, None, 'mountvol', 'c:', match[1])


def test_bitsadmin(d):
    data = bytes(range(256)) * 100
    run('bitsadmin', '/reset')
    # the jobs end with the service, which ends some time after the last program
    sleeper = subprocess.Popen([lsw, 'cmd', '/c', 'pause >nul'], stdin=subprocess.PIPE)
    with WebServer() as web:
        url = web.url
        expect(0, rx(r"DISPLAY: 'job' TYPE: DOWNLOAD STATE: TRANSFERRED\nPRIORITY: FOREGROUND FILES: 1 / 1 BYTES: 25600 / 25600 \(100%\)\nTransfer complete\.$"),
               'bitsadmin', '/transfer', 'job', '/download', '/priority', 'foreground', url + 'file.bin', windows(d) + '\\got.bin')
        check(open(d + '/got.bin', 'rb').read() == data, 'the file differs')
        check(web.requests[-1][2].get('User-Agent') == 'Microsoft BITS/7.8', 'the headers are %r' % web.requests[-1][2])
        # several files, redirections
        expect(0, rx('FILES: 2 / 2'), 'bitsadmin', '/transfer', 'job', url + 'moved', windows(d) + '\\1', url + 'file.bin', windows(d) + '\\2')
        check(open(d + '/1').read() == 'GET ' and open(d + '/2', 'rb').read() == data, 'the files differ')
        # what is there stays if it fails
        write(d + '/old', b'old')
        expect(0x94, rx(r'^ERROR FILE:    \S+/none -> .*\\old\nERROR CODE:    0x80190194 - Not found \(404\)\.\nERROR CONTEXT: 0x00000005 - The error'),
               'bitsadmin', '/transfer', 'job', url + 'none', windows(d) + '\\old')
        check(open(d + '/old').read() == 'old', 'the old file has changed')
        expect(0, rx(r'^Listed 0 job\(s\)\.$'), 'bitsadmin', '/list')

        # step by step
        code, guid = run('bitsadmin', '/rawreturn', '/create', 'my job')
        check(code == 0 and re.fullmatch(r'\{[-0-9A-F]{36}\}', guid), '/create wrote %r' % guid)
        expect(0, 'SUSPENDED', 'bitsadmin', '/rawreturn', '/getstate', guid)
        expect(0, rx(r'^Added \S+file.bin -> .*\\3$'), 'bitsadmin', '/addfile', 'my job', url + 'file.bin', windows(d) + '\\3')
        expect(0, rx(r'^Priority set to HIGH\.$'), 'bitsadmin', '/setpriority', guid, 'HIGH')
        expect(0, rx(r"^notification command line set to"), 'bitsadmin', '/setnotifycmdline', guid, 'c:\\windows\\system32\\cmd.exe',
               'cmd.exe /c echo done >%s\\done' % windows(d))
        expect(0, rx(r"^%s 'my job' SUSPENDED 0 / 1 0 / UNKNOWN$" % guid), 'bitsadmin', '/list')
        expect(0, rx(r'^Job resumed\.$'), 'bitsadmin', '/resume', guid)
        for i in range(50):
            if run('bitsadmin', '/rawreturn', '/getstate', guid)[1] == 'TRANSFERRED' and os.path.exists(d + '/done'):
                break
            time.sleep(0.2)
        check(not os.path.exists(d + '/3'), 'the file is there before the job is completed')
        check(os.path.exists(d + '/done'), 'the command was not started')
        expect(0, rx(r'NOTIFICATION COMMAND LINE: c:\\windows\\system32\\cmd.exe'), 'bitsadmin', '/info', guid, '/verbose')
        expect(0, '25600', 'bitsadmin', '/rawreturn', '/getbytestransferred', guid)
        expect(0, rx(r'^Job completed\.$'), 'bitsadmin', '/complete', guid)
        check(open(d + '/3', 'rb').read() == data, 'the file differs')
        expect(1, rx('^Unable to find job named "my job"'), 'bitsadmin', '/cancel', 'my job')

        # an error that may go away
        expect(0, None, 'bitsadmin', '/create', 'later')
        expect(0, None, 'bitsadmin', '/setminretrydelay', 'later', '5')
        expect(0, None, 'bitsadmin', '/addfile', 'later', url + 'flaky', windows(d) + '\\4')
        expect(0, None, 'bitsadmin', '/resume', 'later')
        time.sleep(1)
        expect(0, 'TRANSIENT_ERROR', 'bitsadmin', '/rawreturn', '/getstate', 'later')
        for i in range(100):
            if run('bitsadmin', '/rawreturn', '/getstate', 'later')[1] == 'TRANSFERRED':
                break
            time.sleep(0.2)
        expect(0, '2', 'bitsadmin', '/rawreturn', '/geterrorcount', 'later')
        # one that is stopped while it is busy
        expect(0, None, 'bitsadmin', '/addfile', 'later', url + 'slow', windows(d) + '\\5')
        expect(0, None, 'bitsadmin', '/resume', 'later')
        time.sleep(0.5)
        start = time.monotonic()
        expect(0, None, 'bitsadmin', '/suspend', 'later')
        check(time.monotonic() - start < 3, 'the job waited for the server before it stopped')
        expect(0, 'SUSPENDED', 'bitsadmin', '/rawreturn', '/getstate', 'later')

        # jobs are still there after the service was stopped, with the file that they already have
        expect(0, None, 'bitsadmin', '/setdescription', 'later', 'it "stays"')
        expect(0, None, 'bitsadmin', '/create', 'older')
        expect(0, None, 'net', 'stop', 'BITS')
        code, out = run('bitsadmin', '/list')
        check(re.search(r"^\{[-0-9A-F]+\} 'later' SUSPENDED 1 / 2 4 / UNKNOWN$", out, re.M) and "'older' SUSPENDED 0 / 0" in out
              and 'Listed 2 job(s).' in out, '/list after a restart wrote %r' % out)
        expect(0, rx(r'it "stays"'), 'bitsadmin', '/info', 'later', '/verbose')
        expect(0, None, 'bitsadmin', '/cancel', 'older')
        expect(0, None, 'net', 'stop', 'BITS')
        expect(0, rx(r'^Listed 1 job\(s\)\.$'), 'bitsadmin', '/list')
        expect(0, rx(r'^1 out of 1 jobs canceled\.$'), 'bitsadmin', '/reset')
        expect(0, None, 'net', 'stop', 'BITS')
        expect(0, rx(r'^Listed 0 job\(s\)\.$'), 'bitsadmin', '/list')
        time.sleep(5)
        expect(0, rx(r'^Listed 0 job\(s\)\.$'), 'bitsadmin', '/list')
        expect(87, rx('^Invalid command'), 'bitsadmin', '/bogus')
    sleeper.kill()


def test_ping(d):
    expect(0, rx(r'^\nPinging 127.0.0.1 with 32 bytes of data:\n(Reply from 127.0.0.1: bytes=32 time(<|=)\d+ms TTL=\d+\n){2}\n'
                 r'Ping statistics for 127.0.0.1:\n    Packets: Sent = 2, Received = 2, Lost = 0 \(0% loss\),\nApproximate'),
           'ping', '-n', '2', '127.0.0.1')
    expect(1, 'Ping request could not find host no.such.host.invalid. Please check the name and try again.\n', 'ping', 'no.such.host.invalid')
    expect(1, rx('^Bad value for option -n, valid range is from 1 to 4294967295'), 'ping', '-n', '0', '127.0.0.1')
    expect(0, rx(r'^  1    <1 ms    <1 ms    <1 ms  127.0.0.1 \n\nTrace complete.$'), 'tracert', '-d', '127.0.0.1')

    network = ['unshare', '-n', sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'netsim.py')]
    if subprocess.run(network + ['true'], stderr=subprocess.DEVNULL).returncode:
        print('ping: a network of its own needs root, skipped')
        return
    commands = ['ping -n 1 -i 2 10.9.7.7', 'ping -n 1 10.9.7.13', 'ping -n 1 -w 100 10.9.7.14', 'ping -n 1 -f -l 1450 10.9.7.7',
                'ping -n 1 11.1.1.1', 'tracert -d -w 200 10.9.7.77', 'tracert -d 10.9.7.13', 'pathping -n -q 10 -p 0 -w 100 10.9.7.66']
    write(d + '/ping.bat', ''.join('@%s\r\n@echo = %%errorlevel%%\r\n' % command for command in commands))
    # the server and with it the driver have to start in the other network, once as root and once with only ping sockets
    for prefix in [], ['sh', '-c', 'echo 0 0 >/proc/sys/net/ipv4/ping_group_range; exec setpriv --bounding-set=-net_raw "$@"', '']:
        subprocess.run([lsw, 'kill'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child = subprocess.run(network + prefix + [lsw, 'cmd', '/c', windows(d) + '\\ping.bat'], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=200)
        text = child.stdout.decode('cp437').replace('\r\n', '\n')
        for expected in (r'^Reply from 10.9.2.254: TTL expired in transit\.\n(.*\n){3}= 0$',
                         r'^Reply from 10.9.3.254: Destination host unreachable\.\n(.*\n){3}= 0$',
                         r'^Request timed out\.\n(.*\n){3}= 1$',
                         r'^Reply from 10.9.1.254: Packet needs to be fragmented but DF set\.\n(.*\n){3}= 0$',
                         r'^PING: transmit failed\. General failure\. \n(.*\n){3}= 1$',
                         r'^  1 .*  10.9.1.254 \n  2     \*        \*        \*     Request timed out\.\n  3 .*  10.9.3.254 \n  4 .*  10.9.7.77 \n\nTrace',
                         r'^  4 .*  10.9.3.254  reports: Destination host unreachable\.\n\nTrace',
                         r'^                                5/  10 = 50%   \|\n  4    \d+ms     5/  10 = 50%     0/  10 =  0%  10.9.7.66 \n'):
            check(rx(expected).search(text), '%r is missing in %r' % (expected, text))
    subprocess.run([lsw, 'kill'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class NameServer:
    """A server with the records of example.test."""
    def __init__(self):
        def name(text):
            return b''.join(bytes([len(label)]) + label.encode() for label in text.split('.') if label) + b'\0'

        def number(*values):
            return b''.join(value.to_bytes(2, 'big') for value in values)

        self.records = {
            ('example.test', 1): [(1, bytes((10, 1, 2, 3)))],
            ('example.test', 28): [(28, socket.inet_pton(socket.AF_INET6, 'fd00::1')), (28, socket.inet_pton(socket.AF_INET6, 'fd00::2'))],
            ('www.example.test', 1): [(5, name('example.test')), (1, bytes((10, 1, 2, 3)))],
            ('example.test', 15): [(15, number(10) + name('mail.example.test'))],
            ('example.test', 16): [(16, b'\x05v=foo\x03bar')],
            ('example.test', 2): [(2, name('ns.example.test'))],
            ('example.test', 6): [(6, name('ns.example.test') + name('admin.example.test') + b''.join(value.to_bytes(4, 'big') for value in (7, 3600, 90, 86400, 60)))],
            ('_x._tcp.example.test', 33): [(33, number(1, 2, 389) + name('host.example.test'))],
            ('3.2.1.10.in-addr.arpa', 12): [(12, name('example.test'))],
            ('1.0.0.127.in-addr.arpa', 12): [(12, name('localhost'))],
            ('long.example.test', 16): [(16, b'\xff' + b'x' * 255)] * 5,
        }
        self.sockets = [socket.socket(socket.AF_INET, kind) for kind in (socket.SOCK_DGRAM, socket.SOCK_STREAM)]
        self.sockets[0].bind(('127.0.0.1', 0))
        self.port = self.sockets[0].getsockname()[1]
        self.sockets[1].bind(('127.0.0.1', self.port))
        self.sockets[1].listen()

    def answer(self, query, limit):
        labels, pos = [], 12
        while query[pos]:
            labels.append(query[pos + 1:pos + 1 + query[pos]].decode())
            pos += query[pos] + 1
        kind = int.from_bytes(query[pos + 1:pos + 3], 'big')
        found = '.'.join(labels).lower()
        records = self.records.get((found, kind), [])
        code = 0 if any(known == found for known, _ in self.records) else 3
        data, owner = b'', b'\xc0\x0c'
        for value, content in records:
            data += owner + value.to_bytes(2, 'big') + b'\0\1\0\0\1\0' + len(content).to_bytes(2, 'big') + content
            owner = content if value == 5 else owner
        flags = 0x8180 | code
        if len(data) > limit:
            data, records, flags = b'', [], flags | 0x200
        return query[:2] + flags.to_bytes(2, 'big') + b'\0\1' + len(records).to_bytes(2, 'big') + b'\0\0\0\0' + query[12:pos + 5] + data

    def serve_datagrams(self):
        while True:
            try:
                query, address = self.sockets[0].recvfrom(65536)
            except OSError:
                return
            if b'silent' not in query:
                self.sockets[0].sendto(self.answer(query, 400), address)

    def serve_streams(self):
        while True:
            try:
                connection = self.sockets[1].accept()[0]
            except OSError:
                return
            with connection:
                size = int.from_bytes(connection.recv(2, socket.MSG_WAITALL), 'big')
                data = self.answer(connection.recv(size, socket.MSG_WAITALL), 65000)
                connection.sendall(len(data).to_bytes(2, 'big') + data)

    def __enter__(self):
        for target in self.serve_datagrams, self.serve_streams:
            threading.Thread(target=target, daemon=True).start()
        return self

    def __exit__(self, *args):
        for s in self.sockets:
            s.shutdown(socket.SHUT_RDWR) if s.type == socket.SOCK_STREAM else None
            s.close()


def test_nslookup(d):
    head = 'Server:  localhost\nAddress:  127.0.0.1\n\n'
    rest = 'Non-authoritative answer:\n'
    with NameServer() as names:
        def ask(text, *args):
            code, out = run('nslookup', '-port=%d' % names.port, *args, '127.0.0.1')
            wanted = sorted((head + text).split('\n'))
            check(code == 0 and sorted(out.split('\n')) == wanted, 'nslookup %s returned %d and wrote %r instead of %r' % (args, code, out, text))

        ask(rest + 'Name:    example.test\nAddresses:  10.1.2.3\n\t  fd00::1\n\t  fd00::2\n\n', 'example.test')
        ask(rest + 'Name:    example.test\nAddress:  10.1.2.3\n\n', '-type=A', 'example.test')
        ask(rest + 'Name:    example.test\nAddress:  10.1.2.3\nAliases:  www.example.test\n\n', 'www.example.test')
        ask('Name:    example.test\nAddress:  10.1.2.3\n\n', '10.1.2.3')
        ask(rest + '3.2.1.10.in-addr.arpa\tname = example.test\n\n', '-q=ptr', '10.1.2.3')
        ask(rest + 'example.test\tMX preference = 10, mail exchanger = mail.example.test\n\n', '-q=mx', 'example.test')
        ask(rest + 'example.test\tnameserver = ns.example.test\n\n', '-querytype=ns', 'example.test')
        ask(rest + 'example.test\ttext =\n\n\t"v=foo"\n\t"bar"\n\n', '-type=txt', 'example.test')
        ask(rest + '_x._tcp.example.test\tSRV service location:\n\t  priority       = 1\n\t  weight         = 2\n'
            '\t  port           = 389\n\t  svr hostname   = host.example.test\n\n', '-type=srv', '_x._tcp.example.test')
        ask(rest + 'example.test\n\tprimary name server = ns.example.test\n\tresponsible mail addr = admin.example.test\n\tserial  = 7\n'
            '\trefresh = 3600 (1 hour)\n\tretry   = 90 (1 min 30 secs)\n\texpire  = 86400 (1 day)\n\tdefault TTL = 60 (1 min)\n\n',
            '-type=soa', 'example.test')
        # more than a datagram holds
        ask(rest + ('long.example.test\ttext =\n\n\t"%s"\n' % ('x' * 255)) * 5 + '\n', '-type=txt', 'long.example.test')
        ask("*** localhost can't find no.example.test.: Non-existent domain\n", 'no.example.test.')
        ask('DNS request timed out.\n    timeout was 1 seconds.\n*** Request to localhost timed-out\n', '-timeout=1', '-retry=0', 'silent.test.')
        out = run('nslookup', '-port=%d' % names.port, '-', '127.0.0.1', stdin=b'set type=MX\r\nexample.test\r\nset all\r\nset bogus\r\nexit\r\n')[1]
        check('Default Server:  localhost\nAddress:  127.0.0.1\n\n> ' in out, 'interactive: %r' % out)
        check('mail exchanger = mail.example.test' in out and '\n  type=MX\n' in out and '*** Invalid option: bogus' in out, 'interactive: %r' % out)


def test_bcdedit(d):
    expect(0, rx(r'^\nWindows Boot Manager\n-{20}\nidentifier {14}\{bootmgr\}\n(.*\n)*\nWindows Boot Loader\n-{19}\nidentifier {14}\{current\}\n'
                 r'(.*\n)*nx {22}OptIn$'), 'bcdedit')
    out = expect(0, rx(r'^osdevice {16}partition=C:$'), 'bcdedit', '/enum', '{current}')
    check('Boot Manager' not in out, 'one entry: %r' % out)
    expect(0, rx(r'^identifier {14}\{[0-9a-f]{8}-'), 'bcdedit', '/enum', 'all', '/v')
    expect(0, rx(r'^The operation completed successfully\.$'), 'bcdedit', '/set', 'testsigning', 'on')
    expect(0, rx(r'^The operation completed successfully\.$'), 'bcdedit', '-set', '{current}', 'nx', 'OptIn')
    expect(1, rx(r'^The boot configuration data store could not be opened\.\n'), 'bcdedit', '/set', 'hypervisorlaunchtype', 'off')
    expect(1, rx(r'^The boot configuration data store could not be opened\.\n'), 'bcdedit', '/export', 'c:\\bcd')
    expect(1, rx(r'command specified is not valid'), 'bcdedit', '/bogus')


def test_wmic(d):
    def wmic(output, line, code=0, stdin=b''):
        """output has the lines without the \r that wmic writes twice into pipes"""
        write(d + '/test.cmd', '@echo off\r\n%s\r\n' % line)
        result, out = run('cmd', '/c', windows(d + '/test.cmd'), cwd=d, stdin=stdin)
        out = out.replace('\r', '')
        check(result == code & 0xff, '%s: exit code %d' % (line, result))
        check(output.search(out) if hasattr(output, 'search') else out == output, '%s: got %r' % (line, out))
        return out

    # tables have a column for each property, in alphabetical order
    wmic(rx(r'^Caption +Version +\n\S.* +10\.0\.\d+ +\n\n$'), 'wmic os get version, caption')
    wmic(rx(r'^\n\nCaption=\S.*\nVersion=10\.0\.\d+\n\n\n\n$'), 'wmic os get version,caption /value')
    wmic(rx(r'^\n\nCaption=\S.*\n\n\n\n$'), 'wmic os get caption /format:list')
    wmic(rx(r'^\nNode,Caption\n\w+,\S.*\n$'), 'wmic os get caption /format:csv')
    wmic(rx(r'^\nNode,Caption\n\w+,\S.*\n$'), 'wmic os get caption /format:"%SystemRoot%\\System32\\wbem\\en-US\\csv"')
    wmic(rx(r'^\n\nPrimary=TRUE\n'), 'wmic path Win32_OperatingSystem get Primary /value')
    result, out = run('wmic', 'os', 'get', 'caption')
    check(out.endswith('  \r\n\r\n'), 'line ends: %r' % out)
    # what scripts do
    wmic(rx(r'^\[\d{14}\]\n$'), 'for /f "tokens=2 delims==." %%a in (\'wmic os get localdatetime /value\') do echo [%%a]')
    wmic(rx(r'^\[C:\]\n$'), 'for /f "skip=1 tokens=1" %%a in (\'wmic logicaldisk where "DeviceID=\'C:\'" get DeviceID\') do echo [%%a]')

    # every way to write conditions
    for where in ('where "DeviceID=\'C:\'"', "where (DeviceID='C:')", 'where DeviceID="C:"', "where 'DeviceID=\"C:\"'", 'C:', '"C:"', "('C:')",
                  'where "DeviceID=\\"C:\\""', 'where "DeviceID like \'C%%\' and DriveType=3"', 'where DeviceID = "C:"'):
        wmic('DeviceID  \nC:        \n\n', 'wmic logicaldisk %s get DeviceID' % where)
    wmic('DeviceID  \nC:        \n\n', 'wmic path Win32_LogicalDisk.DeviceID="C:" get DeviceID')
    wmic('No Instance(s) Available.\n', 'wmic process where "name=\'nothing.exe\'" get ProcessId 2>&1')
    wmic(rx(r'^DeviceID +DriveType +FreeSpace +ProviderName +Size +VolumeName +\nC: +3 +\d+ +\d+ '), 'wmic logicaldisk c: list brief')
    wmic(rx(r'^HandleCount +Name +Priority +ProcessId +ThreadCount +WorkingSetSize +\n\d+ +services.exe +\d+ +\d+ +\d+ +\d+ +\n\n$'),
         'wmic process where name="services.exe" list brief')
    wmic(rx(r'^Name=services.exe$', re.M), 'wmic process where name="services.exe" list full')
    write(d + '/dir/some file.txt', b'x' * 1234)
    path = windows(d + '/dir/some file.txt').replace('\\', '\\\\')
    wmic('FileSize  \n1234      \n\n', 'wmic datafile where name="%s" get FileSize' % path)
    wmic(rx(r'Deleting instance \\\\\w+\\ROOT\\CIMV2:CIM_DataFile\.Name="Z:\\\\.*some file\.txt"\nInstance deletion successful\.\n'),
         'wmic datafile where name="%s" delete' % path)
    check(not os.path.exists(d + '/dir/some file.txt'), 'the file is still there')

    # methods
    out = wmic(rx(r'^Executing \(Win32_Process\)->Create\(\)\nMethod execution successful\.\nOut Parameters:\ninstance of __PARAMETERS\n\{\n'
                  r'\tProcessId = \d+;\n\tReturnValue = 0;\n\};\n\n$'), 'wmic process call Create "cmd /c ping -n 60 127.0.0.1 >nul", "C:\\"')
    pid = re.search(r'ProcessId = (\d+)', out)
    pid = pid.group(1) if pid else '0'
    wmic('\n\nCommandLine=cmd /c ping -n 60 127.0.0.1 >nul\n\n\n\n', 'wmic process %s get CommandLine /value' % pid)
    wmic(rx(r'^Executing \(\\\\\w+\\ROOT\\CIMV2:Win32_Process\.Handle="%s"\)->setpriority\(\)\n(.*\n)*\tReturnValue = 0;\n' % pid),
         'wmic process where processid=%s call setpriority "below normal"' % pid)
    wmic('Priority  \n6         \n\n', 'wmic process where ProcessId="%s" get Priority' % pid)
    wmic(rx(r'^Executing .*->terminate\(\)\n(.*\n)*\tReturnValue = 0;\n'), 'wmic process where "ProcessId=%s" call terminate' % pid)
    wmic('No Instance(s) Available.\n', 'wmic process %s get Name 2>&1' % pid)
    wmic(rx('Invalid method'), 'wmic process %s call nothing 2>&1' % pid, 0x8004102e)
    wmic(rx(r'\tReturnValue = 9;\n'), 'wmic process call create CommandLine="nosuchprogram.exe"')

    # files are Unicode
    wmic('', 'wmic os get primary > out1.txt')
    wmic('', 'wmic /output:"%s" os get primary /value' % windows(d + '/dir/out2.txt'))
    wmic('', 'wmic /append:"%s" os get primary' % windows(d + '/dir/out2.txt'))
    for name, text in (('out1.txt', 'Primary  \r\nTRUE     \r\n\r\n'),
                       ('dir/out2.txt', '\r\n\r\nPrimary=TRUE\r\n\r\n\r\n\r\nPrimary  \r\nTRUE     \r\n\r\n')):
        with open(d + '/' + name, 'rb') as f:
            data = f.read()
        check(data == b'\xff\xfe' + text.encode('utf-16-le'), '%s: %r' % (name, data))
    wmic('Primary  \nTRUE     \n\n', 'type out1.txt')

    wmic(rx(r'^displayName|^No Instance'), 'wmic /namespace:\\\\root\\SecurityCenter2 path AntiVirusProduct get displayName 2>&1')
    wmic(rx(r'^Primary  \nTRUE '), 'wmic /node:localhost os get primary')
    wmic(rx(r'^Node - nohost\nERROR:\nDescription = '), 'wmic /node:nohost os get primary 2>&1', 0x800706ba)
    wmic(rx('Alias not found'), 'wmic nothing get name 2>&1', 44135)
    wmic(rx('Invalid query'), 'wmic os get nothing 2>&1', 0x80041017)
    wmic(rx('Invalid class'), 'wmic path Win32_Nothing get name 2>&1', 0x80041010)
    wmic(rx('Invalid XSL format'), 'wmic os get name /format:nothing 2>&1', 44)
    wmic(rx(r'^wmic:root\\cli>Primary  \nTRUE     \n\n\nwmic:root\\cli>$'), 'wmic', stdin=b'os get primary\r\nquit\r\n')


def test_wmiscripts(d):
    script = r'''
const HKCU = &H80000001
set wmi = GetObject("winmgmts:{impersonationLevel=impersonate}!\\.\root\cimv2")
set startup = wmi.Get("Win32_ProcessStartup").SpawnInstance_
startup.ShowWindow = 0
startup.EnvironmentVariables = Array("SystemRoot=C:\windows", "WMITEST=some value")
set process = wmi.Get("Win32_Process")
result = process.Create("cmd /c echo %WMITEST%> env.txt", "@DIR@", startup, pid)
wscript.echo "create", result, pid > 0
result = process.Create("nosuchprogram", null, null, pid)
wscript.echo "create", result, isnull(pid)
result = process.Create("cmd /c ping -n 60 127.0.0.1 >nul", null, null, pid)
for each p in wmi.ExecQuery("select * from Win32_Process where ProcessId=" & pid)
    wscript.echo p.CommandLine, p.Priority, p.GetOwner(user, domain), len(user) > 0, p.SetPriority(64), p.Terminate()
next
wscript.sleep 200
wscript.echo wmi.ExecQuery("select * from Win32_Process where ProcessId=" & pid).Count

set reg = GetObject("winmgmts:{impersonationLevel=impersonate}!\\.\root\default:StdRegProv")
key = "Software\LswWmiTest"
wscript.echo reg.CreateKey(HKCU, key), reg.SetStringValue(HKCU, key, "str", "text"), reg.SetDWORDValue(HKCU, key, "num", 12), _
    reg.SetExpandedStringValue(HKCU, key, "exp", "%SystemRoot%\x"), reg.SetMultiStringValue(HKCU, key, "multi", Array("a", "b c")), _
    reg.SetBinaryValue(HKCU, key, "bin", Array(1, 2, 255)), reg.SetQWORDValue(HKCU, key, "q", "12345678901")
wscript.echo reg.GetStringValue(HKCU, key, "str", v), v
wscript.echo reg.GetDWORDValue(HKCU, key, "num", v), v
wscript.echo reg.GetExpandedStringValue(HKCU, key, "exp", v), lcase(v)
wscript.echo reg.GetMultiStringValue(HKCU, key, "multi", v), join(v, "|")
wscript.echo reg.GetBinaryValue(HKCU, key, "bin", v), v(2), ubound(v)
wscript.echo reg.GetQWORDValue(HKCU, key, "q", v), v
wscript.echo reg.GetStringValue(HKCU, key, "none", v) <> 0, isnull(v)
reg.EnumValues HKCU, key, names, types
for i = 0 to ubound(names): line = line & names(i) & types(i) & " ": next
wscript.echo line
wscript.echo reg.CheckAccess(HKCU, key, 1, granted), granted
wscript.echo reg.DeleteValue(HKCU, key, "str"), reg.DeleteKey(HKCU, key)
wscript.echo reg.GetStringValue(, "Software\Microsoft\Windows NT\CurrentVersion", "ProductName", v), left(v, 7)

wmi.Get("CIM_DataFile.Name='@FILE@'").Delete_
wscript.echo CreateObject("Scripting.FileSystemObject").FileExists("file.txt")
'''
    write(d + '/file.txt')
    script = script.replace('@DIR@', windows(d)).replace('@FILE@', windows(d + '/file.txt').replace('\\', '\\\\'))
    write(d + '/test.vbs', script.replace('\n', '\r\n'))
    expect(0, 'create 0 -1\ncreate 9 -1\ncmd /c ping -n 60 127.0.0.1 >nul 8 0 -1 0 0\n0\n0 0 0 0 0 0 0\n0 text\n0 12\n0 c:\\windows\\x\n'
              '0 a|b c\n0 255 2\n0 12345678901\n-1 -1\nstr1 num4 exp2 multi7 bin3 q11 \n0 -1\n0 0\n0 Windows\n0\n',
           'cscript', '//nologo', windows(d + '/test.vbs'), cwd=d)
    with open(d + '/env.txt') as f:
        check(f.read().strip() == 'some value', 'environment of the process')


def test_wmiobjects(d):
    script = r'''
on error resume next
sub check(name)
  if err.number <> 0 then wscript.echo name & ": " & hex(err.number) & " " & err.source: err.clear
end sub
set wmi = GetObject("winmgmts:{impersonationLevel=impersonate,(Debug, !Shutdown)}!\\.\root\cimv2")
wscript.echo typename(wmi), wmi.Security_.ImpersonationLevel, wmi.Security_.Privileges.Count
for each p in wmi.Security_.Privileges: wscript.echo p.Name, p.IsEnabled: next
set disk = wmi.Get("Win32_LogicalDisk='C:'")
wscript.echo typename(disk), disk.Path_.RelPath, disk.Path_.Class, disk.Path_.IsClass, disk.Path_.Keys("DeviceID").Value
wscript.echo disk.Path_.DisplayName = "WINMGMTS:{authenticationLevel=pktPrivacy,impersonationLevel=impersonate," _
    & "(Debug,!Shutdown)}!" & disk.Path_.Path
wscript.echo join(disk.Derivation_, " ")
wscript.echo disk.Properties_("DeviceID").Qualifiers_("key").Value, disk.Properties_("DeviceID").Origin, _
    disk.SystemProperties_("__RELPATH").Value & "."
for each m in wmi.Get("Win32_Process").Methods_
  line = line & m.Name & "("
  if not m.InParameters is nothing then for each p in m.InParameters.Properties_: line = line & p.Name & " ": next
  line = line & ") "
next
wscript.echo line
wscript.echo disk.CompareTo_(disk.Clone_), disk.CompareTo_(wmi.Get("Win32_LogicalDisk"))
check "ready"

wmi.Get "Win32_Nothing": check "Get"
set last = CreateObject("WbemScripting.SWbemLastError")
wscript.echo last.Operation, last.ParameterInfo
set items = wmi.ExecQuery("select * from Win32_Nothing"): check "ExecQuery"
wscript.echo items.Count: check "Count"
for each x in items: next: check "for each"
wscript.echo wmi.InstancesOf("Win32_LogicalDisk")("Win32_LogicalDisk='C:'").DeviceID
GetObject "winmgmts:root\nothing": check "GetObject"
GetObject "winmgmts:{impersonationLevel=nothing}": check "GetObject"

set path = CreateObject("WbemScripting.SWbemObjectPath")
path.Server = "dingle": path.Namespace = "root/default": path.Class = "ho"
path.Keys.Add "one", 10: path.Keys.Add "two", "a""b"
wscript.echo path.Path, path.Keys.Count, path.ParentNamespace

set context = CreateObject("WbemScripting.SWbemNamedValueSet")
context.Add "IncludeQualifiers", true: context.Add "PathLevel", 3
set xml = CreateObject("Microsoft.XMLDOM"): xml.async = false
wscript.echo xml.loadXML(disk.GetText_(2, , context)), xml.documentElement.nodeName, _
    xml.selectSingleNode("//PROPERTY[@NAME='DeviceID']/VALUE").text
wscript.echo xml.loadXML(wmi.Get("Win32_Process").GetText_(1, , context)), xml.selectNodes("//METHOD").length > 3

dim calls, done
set sink = wscript.CreateObject("WbemScripting.SWbemSink", "sink_")
sub sink_OnObjectReady(obj, ctx): wscript.echo "ready", obj.Path_.RelPath: end sub
sub sink_OnObjectPut(path, ctx): wscript.echo "put", path.RelPath: end sub
sub sink_OnCompleted(result, obj, ctx): wscript.echo "completed", hex(result): done = done + 1: end sub
sub wait(name)
  check name
  calls = calls + 1
  do while done < calls: wscript.sleep 20: loop
end sub
wmi.GetAsync sink, "Win32_LogicalDisk='C:'": wait "GetAsync"
wmi.ExecQueryAsync sink, "select * from Win32_Nothing": wait "ExecQueryAsync"
wmi.SubclassesOfAsync sink, "CIM_OperatingSystem": wait "SubclassesOfAsync"
set var = wmi.Get("Win32_Environment").SpawnInstance_
var.Name = "LSWTEST": var.UserName = "<SYSTEM>": var.VariableValue = "1"
var.PutAsync_ sink: wait "PutAsync_"
for each x in wmi.ExecQuery("select * from Win32_Environment where Name='LSWTEST'"): x.DeleteAsync_ sink: wait "DeleteAsync_": next
wscript.echo wmi.ExecQuery("select * from Win32_Environment where Name='LSWTEST'").Count

set refresher = CreateObject("WbemScripting.SWbemRefresher")
set cpus = refresher.AddEnum(wmi, "Win32_PerfFormattedData_PerfOS_Processor").ObjectSet
set system = refresher.Add(wmi, "Win32_PerfFormattedData_PerfOS_System=@").Object
refresher.Refresh
wscript.echo cpus.Count > 1, system.Processes > 0, refresher.Count
check "end"
'''
    write(d + '/test.vbs', script.replace('\n', '\r\n'))
    expect(0, 'SWbemServicesEx 3 2\nSeDebugPrivilege -1\nSeShutdownPrivilege 0\n'
              'SWbemObjectEx Win32_LogicalDisk.DeviceID="C:" Win32_LogicalDisk 0 C:\n-1\n'
              'CIM_LogicalDisk CIM_StorageExtent CIM_LogicalDevice CIM_LogicalElement CIM_ManagedSystemElement\n'
              '-1 CIM_LogicalDevice Win32_LogicalDisk.DeviceID="C:".\n'
              'Create(CommandLine CurrentDirectory ProcessStartupInformation ) GetOwner() GetOwnerSid() SetPriority(Priority ) Terminate(Reason ) \n'
              '-1 0\nGet: 80041002 SWbemServicesEx\nGetObject Win32_Nothing\nCount: 80041010 SWbemObjectSet\nfor each: 80041010 \nC:\n'
              'GetObject: 8004100E \nGetObject: 800401E4 \n'
              '\\\\dingle\\root\\default:ho.one=10,two="a\\"b" 2 root\n-1 VALUE.OBJECTWITHPATH C:\n-1 -1\n'
              'ready Win32_LogicalDisk.DeviceID="C:"\ncompleted 0\ncompleted 80041010\nready Win32_OperatingSystem\ncompleted 0\n'
              'put Win32_Environment.Name="LSWTEST",UserName="<SYSTEM>"\ncompleted 0\ncompleted 0\n0\n-1 -1 2\n',
           'cscript', '//nologo', windows(d + '/test.vbs'), cwd=d)


def test_dism(d):
    expect(0, rx(r'^No component store corruption detected\.\nThe operation completed successfully\.\n$'), 'dism', '/online', '/cleanup-image', '/checkhealth')
    expect(0, rx(r'^The operation completed successfully\.\n$'), 'dism', '/Online', '/Cleanup-Image', '/RestoreHealth', '/NoRestart')
    expect(0, '', 'dism', '/online', '/enable-feature', '/featurename:DirectPlay', '/all', '/norestart', '/quiet')
    expect(0, rx(r'^The operation completed successfully\.\n$'), 'dism', '/online', '/enable-feature', '/featurename:NetFx3', '/All', '/LimitAccess',
           '/Source:D:\\sources\\sxs')
    expect(0x1f, rx(r'^Error: 0x800f081f\n\nThe source files could not be found\.\n'), 'dism', '/online', '/enable-feature', '/featurename:Microsoft-Hyper-V')
    expect(0, rx(r'^The operation completed successfully\.\n$'), 'dism', '/online', '/disable-feature', '/featurename:SMB1Protocol')
    expect(0x0c, rx(r'^Error: 0x800f080c\n\nFeature name Bogus is unknown\.\n'), 'dism', '/online', '/enable-feature', '/featurename:Bogus')
    expect(0, rx(r'^Feature Name : NetFx3\nState : Enabled\n\n(.*\n)*The operation completed successfully\.\n$'), 'dism', '/online', '/get-features')
    expect(0, rx(r'^NetFx3 +\| Enabled$'), 'dism', '/online', '/get-features', '/format:table')
    expect(0, rx(r'^Feature Name : TelnetClient\n(.*\n)*State : Disabled\n'), 'dism', '/online', '/get-featureinfo', '/featurename:telnetclient')
    expect(0, rx(r'^Current Edition : Professional\n'), 'dism', '/online', '/get-currentedition')
    expect(2, rx(r'^Error: 2\n\nAn error occurred trying to open - none.msu\n'), 'dism', '/online', '/add-package', '/packagepath:none.msu', cwd=d)
    expect(87, rx(r'^Error: 87\n\nThe bogus option is unknown\.\n'), 'dism', '/online', '/bogus')


def test_makecab(d):
    text = b'some text that can be compressed\r\n' * 1000
    noise = bytes((i * i * 31 + (i >> 3) * 7) % 251 for i in range(50000))
    write(d + '/file.txt', text, mode=0o644)
    write(d + '/in/noise.bin', noise)
    write(d + '/in/\u00e4\u4e2d.txt', b'name')
    os.makedirs(d + '/out')
    os.utime(d + '/file.txt', (1000000000, 1000000000))
    expect(0, rx(r'^100\.00% - file\.txt\nTotal files: +1\nBytes before: +34000\nBytes after: +\d+\n'), 'makecab', 'file.txt', cwd=d)
    check(os.path.exists(d + '/file.tx_') and os.path.getsize(d + '/file.tx_') < 2000, 'file.tx_')
    expect(0, None, 'makecab', '/l', 'out', 'file.txt', 'other.cab', cwd=d)
    expect(0, 'other.cab: file.txt\n', 'expand', '-d', 'out\\other.cab', cwd=d)
    expect(1, rx(r'^ERROR: Could not find file: none\.txt\n'), 'makecab', 'none.txt', cwd=d)

    # one name for the only file, the original name, and a directory
    expect(0, None, 'expand', 'file.tx_', 'new.txt', cwd=d)
    expect(0, None, 'expand', '-r', 'file.tx_', 'out', cwd=d)
    for name in 'new.txt', 'out/file.txt':
        with open(d + '/' + name, 'rb') as f:
            check(f.read() == text, name)
        check(abs(os.path.getmtime(d + '/' + name) - 1000000000) <= 2, 'time of ' + name)
    expect(1, rx(r'^No destination specified for: file\.tx_\.'), 'expand', 'file.tx_', cwd=d)
    expect(1, rx(r'^Can\'t open input file: none\.cab\.'), 'expand', 'none.cab', 'x', cwd=d)

    write(d + '/test.ddf', """; comment
.OPTION EXPLICIT
.Set CabinetNameTemplate=test*.cab ; another
.Set DiskDirectoryTemplate="out"
.Set MaxDiskSize=0
.Set Cabinet=on
.Set Compress=on
.Set CompressionType=LZX
.Define name=file
%name%.txt
"in\\noise.bin" renamed.bin
.Set DestinationDir=sub\\dir
.Set SourceDir=in
\u00e4\u4e2d.txt
.New Cabinet
.Set DestinationDir=
noise.bin
""".replace('\n', '\r\n').encode('utf-8-sig'))
    expect(0, rx(r'^Total files: +4$'), 'makecab', '/d', 'InfFileName=test.inf', '/f', 'test.ddf', cwd=d)
    with open(d + '/test.inf', encoding='latin-1') as f:
        check('[cabinet list]\n1,1,test1.cab\n2,2,test2.cab\n\n[file list]\n1,1,file.txt,34000\n1,1,renamed.bin,50000\n' in f.read(), 'INF file')
    check(os.path.exists(d + '/setup.rpt'), 'setup.rpt')
    expect(0, rx(r'^test1\.cab: file\.txt\ntest1\.cab: renamed\.bin\ntest1\.cab: sub\\dir\\.*\.txt\n3 files total\.\n$'),
           'expand', '-d', 'out\\test1.cab', cwd=d)
    expect(0, 'test1.cab: renamed.bin\n', 'expand', '-d', 'out\\test1.cab', '-F:*.bin', cwd=d)
    os.makedirs(d + '/all')
    os.makedirs(d + '/flat')
    expect(0, rx(r'^3 files total\.$'), 'expand', 'out\\test1.cab', '-F:*', 'all', cwd=d)
    expect(0, None, 'expand', '-i', 'out\\test1.cab', 'flat', cwd=d)
    for name in 'all/sub/dir/\u00e4\u4e2d.txt', 'flat/\u00e4\u4e2d.txt', 'all/file.txt', 'all/renamed.bin':
        check(os.path.exists(d + '/' + name), name)
    with open(d + '/all/renamed.bin', 'rb') as f:
        check(f.read() == noise, 'renamed.bin')
    expect(1, rx('several files'), 'expand', 'out\\test1.cab', 'one.bin', cwd=d)
    expect(1, rx(r'^No files of .* match\.'), 'expand', 'out\\test1.cab', '-F:*.none', 'all', cwd=d)
    # wildcards, and files that aren't compressed
    expect(0, None, 'expand', 'out\\test?.cab', '-F:*.bin', 'flat', cwd=d)
    check(sorted(os.listdir(d + '/flat')) == ['file.txt', 'noise.bin', 'renamed.bin', '\u00e4\u4e2d.txt'], 'flat: %s' % os.listdir(d + '/flat'))
    expect(0, None, 'expand', 'file.txt', 'copy.txt', cwd=d)
    check(os.path.getsize(d + '/copy.txt') == 34000, 'copy.txt')

    # a cabinet for each disk
    write(d + '/split.ddf', b'.Set MaxDiskSize=20480\r\n.Set DiskDirectoryTemplate=split\r\n.Set Compress=off\r\nin\\noise.bin\r\n')
    expect(0, None, 'makecab', '/f', 'split.ddf', cwd=d)
    check(sorted(os.listdir(d + '/split')) == ['1.cab', '2.cab', '3.cab'], 'split: %s' % os.listdir(d + '/split'))
    expect(0, None, 'expand', 'split\\1.cab', '-F:*', 'all', cwd=d)
    with open(d + '/all/noise.bin', 'rb') as f:
        check(f.read() == noise, 'noise.bin of three cabinets')
    write(d + '/bad.ddf', b'.Set A=1\r\n.Bogus\r\n')
    expect(1, rx(r'^ERROR: Unknown directive: \.Bogus\nbad\.ddf\(2\)\n'), 'makecab', '/f', 'bad.ddf', cwd=d)


def test_where(d):
    write(d + '/a/tool.exe', b'x' * 1234)
    write(d + '/a/tool.txt')
    write(d + '/b c/Tool.bat')
    write(d + '/b c/deep/tool.cmd')
    write(d + '/b c/deep/tool2.cmd')
    w = windows(d)
    expect(0, rx(r'^C:\\windows\\system32\\cmd\.exe\n$', re.I), 'where', 'cmd')
    expect(0, rx(r'^C:\\windows\\system32\\cmd\.exe\n$', re.I), 'where', 'cmd.exe')
    expect(0, '', 'where', '/q', 'cmd')
    expect(1, '', 'where', '/q', 'nosuchprogram')
    expect(1, 'INFO: Could not find files for the given pattern(s).\n', 'where', 'nosuchprogram')
    expect(0, w + '\\a\\tool.exe\n', 'where', 'tool', cwd=d + '/a')
    expect(0, '%s\\a\\tool.exe\n%s\\a\\tool.txt\n' % (w, w), 'where', '%s\\a:tool.*' % w)
    batch(0, '"%s\\a\\tool.exe"\n"%s\\b c\\Tool.bat"\n' % (w, w), d, r'''
@echo off
set LIST=%~dp0a;"%~dp0b c"
where /f $LIST:tool
''')
    batch(0, '%s\\a\\tool.exe\n%s\\b c\\Tool.bat\n%s\\b c\\deep\\tool.cmd\n' % (w, w, w), d, r'''
@echo off
where /r . tool
where /r %~dp0 tool > nul || echo failed
if errorlevel 1 echo failed
''')
    expect(0, w + '\\b c\\deep\\tool2.cmd\n', 'where', '/r', 'b c', 'tool?', cwd=d)
    expect(0, rx(r'^ +1234   \S+   \S.*  Z:.*tool\.exe\n$'), 'where', '/t', '/r', 'a', '*.exe', cwd=d)
    expect(2, rx('^ERROR: '), 'where', '/r', 'none', 'tool', cwd=d)
    expect(2, rx(r"^ERROR: Invalid argument/option - '/bogus'"), 'where', '/bogus')


def test_wsf(d):
    def script(code, output, *args):
        expect(code, output, 'cscript', '//nologo', *args, cwd=d)

    write(d + '/a.vbe', '#@~^swAAAA==o!x^DkKxP:hb^+vxb@#@&P~~,Khb^+,\'P\t~MPyPEPCP@!~(P@*P1~@$,N@#@&AxN~o!x^YbG\t@#@&q?1DkaYc3m4W~JjA3l,JPL~KSkm\x7fc+F*@#@&\x7fjm.raY 214W,Kz2\x7f1lhnv\x7fjmMraY zDTE:\x7fxDd#BP\t?1Dr2DRbMLEs+xDdc!*@#@&4zEAAA==^#~@'.encode('ascii'))
    write(d + '/a.jse', '#@~^QgAAAA==WKD~v\\mDPbP{~!pPrP@!P+I,k_3b@#@&PP,~\t?1DbwOR3^4WcJxj2=PE~3PkbI@#@&yg4AAA==^#~@\r\n'.encode('ascii'))
    write(d + '/b.vbe', '#@~^NQAAAA==\tUm.bwDR21tK~J\xe4rP\'Pd+Ucrl\xe44rb@#@&\x7f?1.rwDRAm4W~qJ!@#@&2Q4AAA==^#~@'.encode('cp1252'))
    write(d + '/c.vbe', b'WScript.Echo "not encoded"\r\n')
    write(d + '/d.vbe', b'#@~^swAAAA==o!x^DkKxP:hb^+vxb@#@&==^#~@')
    script(0, 'VBE: 42\nIArguments2 x\n', 'a.vbe', 'x')
    script(0, 'JSE: 0\nJSE: 1\n', 'a.jse')
    script(0, rx(r'^.3\n.*b\.vbe\(2, 1\) Microsoft VBScript runtime error: Division by zero'), 'b.vbe')
    script(0, 'not encoded\n', 'c.vbe')
    script(1, rx(r'd\.vbe\(1, 1\) Microsoft VBScript compilation error: Invalid character'), 'd.vbe')
    batch(0, 'JSE: 0\nJSE: 1\n', d, '@cscript //nologo //e:jscript.encode a.jse')

    write(d + '/lib/inc.vbs', b'Function Inc(x)\r\nInc = x + 1\r\nEnd Function\r\nSub Fail\r\nx = 1 / 0\r\nEnd Sub\r\n')
    write(d + '/jobs.wsf', r'''<package>
<!-- <job id="comment"/> -->
<job id="first">
  <runtime>
    <description>Does something.</description>
    <named name="server" helpstring="Name of the server" type="string" required="true"/>
    <named name="quiet" helpstring="No output" type="boolean" required="false"/>
    <named name="f" helpstring="Force" type="simple"/>
    <unnamed name="file" helpstring="Files" required="1" many="true"/>
    <example>Example: jobs.wsf /server:a b</example>
  </runtime>
  <object id="fso" progid="Scripting.FileSystemObject"/>
  <object id="dict" classid="clsid:EE09B103-97E0-11CF-978F-00A02463E06F"/>
  <resource id="hello">Hello &amp; <![CDATA[<world>]]></resource>
  <script language="VBScript" src="lib\inc.vbs"/>
  <script language="VBScript">
    ' no quoting needed: 1 < 2 and "a" & "b"
    If 1 < 2 And 3 > 2 Then WScript.Echo Inc(1) & " " & getResource("hello")
    dict.Add "a", fso.GetFileName(WScript.ScriptFullName)
    WScript.Echo dict("a"), WScript.Arguments.Named("server"), WScript.Arguments.Unnamed.Count
  </script>
</job>
<job id="mixed">
  <reference object="Scripting.FileSystemObject"/>
  <reference guid="{420B2830-E718-11CF-893D-00A0C9054228}" version="1.0"/>
  <script language="JScript"><![CDATA[
    function add(a, b) { return a + b; }
    var list = "";
    WScript.Echo("1 " + ForAppending);
  ]]></script>
  <script language="VBScript">
    list2 = "x"
    Function Twice(n)
      Twice = n * 2
    End Function
    WScript.Echo "2 " & add(1, 2) & " " & ForReading
  </script>
  <script language="JScript">
    WScript.Echo("3 " + Twice(4) + list2);
  </script>
</job>
<job id="usage"><runtime><usage>My own usage</usage></runtime>
  <script language="VBScript">WScript.Arguments.ShowUsage : WScript.Echo "after"</script></job>
<job id="error">
<script language="VBScript" src="lib/inc.vbs"/>
<script language="VBScript">
WScript.Echo "before"
Fail
</script>
<script language="VBScript">WScript.Echo "never"</script>
</job>
<job id="syntax">
<script language="VBScript">
x = = 1
</script></job>
<job id="quit"><script>WScript.Quit(5);</script><script>WScript.Echo("never")</script></job>
<job id="language"><script language="Nothing">x</script></job>
<job id="object"><object id="x" progid="No.Such.Object"/></job>
</package>
'''.replace('\n', '\r\n').encode())
    script(0, '2 Hello & <world>\njobs.wsf s1 2\n', 'jobs.wsf', '/server:s1', 'a', 'b')
    script(0, '1 8\n2 3 1\n3 8x\n', 'jobs.wsf', '//job:mixed')
    script(0, '1 8\n2 3 1\n3 8x\nMy own usage\nafter\n', '//job:mixed', '//job:usage', 'jobs.wsf')
    script(0, '''Does something.
Usage: jobs.wsf /server:value [/quiet[+|-]] [/f] file1 [file2...]

Options:

server : Name of the server
quiet  : No output
f      : Force
file   : Files

Example: jobs.wsf /server:a b
''', 'jobs.wsf', '/?')
    script(1, rx(r'^before\n.*lib[/\\]inc\.vbs\(5, 1\) Microsoft VBScript runtime error: Division by zero\n$'), 'jobs.wsf', '//job:error')
    with open(d + '/jobs.wsf') as f:
        line = f.read().split('\n').index('x = = 1') + 1
    script(1, rx(r'^.*jobs\.wsf\(%d, 5\) Microsoft VBScript compilation error: Syntax error' % line), 'jobs.wsf', '//job:syntax')
    script(5, '', 'jobs.wsf', '//job:quit')
    script(1, rx('Can\'t find script engine "Nothing"'), 'jobs.wsf', '//job:language')
    script(1, rx('Could not create the object "No.Such.Object"'), 'jobs.wsf', '//job:object')
    script(1, 'Input Error: Unable to find job "none".\n', 'jobs.wsf', '//job:none')

    write(d + '/x.wsf', '<?xml version="1.0"?>\r\n<job><resource id="r">\u00e4\u00f6</resource><script language="VBScript">\r\nWScript.Echo Len(getResource("r")) &amp; "ok"\r\n</script></job>'.encode())
    script(0, '2ok\n', 'x.wsf')
    write(d + '/bad.wsf', b'<job>\r\n<script language="VBScript">\r\nx = 1\r\n')
    script(1, rx(r'bad\.wsf\(\d, 1\) Windows Script Host: The end of a script element is missing'), 'bad.wsf')
    write(d + '/x.wsh', b'[ScriptFile]\r\nPath=x.wsf\r\n[Options]\r\nTimeout=0\r\nDisplayLogo=0\r\nBatchMode=0\r\n')
    expect(0, '2ok\n', 'cscript', 'x.wsh', cwd=d)
    batch(0, rx('Script File=.*wscript.exe'), d, r'''
@for %%e in (js jse vbs vbe wsf wsh) do @for /f "tokens=1* delims==" %%a in ('assoc .%%e') do @for /f "tokens=1* delims==" %%c in ('ftype %%b') do @echo Script File=%%d
''')


def test_netstat(d):
    """the program that belongs to a connection, and who listens"""
    with socket.create_server(('127.0.0.1', 0)) as server:
        port = server.getsockname()[1]
        client = subprocess.Popen([lsw, 'curl', '-s', 'http://127.0.0.1:%d/' % port], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        connection = server.accept()[0]
        other = connection.getpeername()[1]
        pid = run('tasklist', '/fi', 'imagename eq curl.exe', '/fo', 'csv', '/nh')[1].split('","')[1]
        header = r'^\nActive Connections\n\n  Proto  Local Address          Foreign Address        State'
        line = '  TCP    %-23s%-23s%-16s' % ('127.0.0.1:%d' % other, '127.0.0.1:%d' % port, 'ESTABLISHED') + pid + '\n'
        expect(0, rx(header + r'           PID\n(.*\n)*' + re.escape(line)), 'netstat', '-ano')
        expect(0, rx(r'(?m)^' + re.escape(line) + r' \[curl\.exe\]$'), 'netstat', '-n', '-o', '-b')
        expect(0, rx(r'(?m)^  TCP    127\.0\.0\.1:%d +\S*[A-Za-z]\S*:%d +ESTABLISHED$' % (other, port)), 'netstat')
        batch(0, pid + '\n', d, '@for /f "tokens=5" %%a in (\'netstat -ano ^| findstr /r /c:":' + '%d .*:%d "\') do @echo %%%%a\r\n' % (other, port))
        connection.close()
        client.communicate()
    exe = os.environ.get('LSW_TESTS', os.path.dirname(os.path.abspath(__file__)) + '/../../build/win')
    listener = subprocess.Popen([lsw, exe + '/fileop64.exe', 'listen', 'port'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    port, pid = listener.stdout.readline().decode().split()
    line = '  TCP    %-23s%-23sLISTENING' % ('127.0.0.1:' + port, '0.0.0.0:0')
    expect(0, rx(r'(?m)^' + re.escape(line) + '       ' + pid + '$'), 'netstat', '-ano')
    expect(0, rx(header + r'\n(.*\n)*' + re.escape(line + '\n')), 'netstat', '/a', '/n')
    expect(0, rx(r'(?m)^' + re.escape(line[:32]) + r'\S*[A-Za-z]\S*:0 +LISTENING$'), 'netstat', '-a')
    check('LISTENING' not in run('netstat', '-n')[1], 'netstat -n shows ports that listen')
    check('TCP' not in run('netstat', '-an', '-p', 'udp')[1], 'netstat -p udp shows TCP')
    listener.communicate(b'')
    check(port not in run('netstat', '-an')[1], 'netstat shows a port that is closed')
    expect(0, rx(r'(?s)^\nIPv4 Statistics\n\n  Packets Received                   = \d+\n.*\nICMPv4 Statistics\n\n'
                 r' +Received    Sent\n  Messages +\d+ +\d+\n.*\nTCP Statistics for IPv4\n\n.*\nUDP Statistics for IPv4\n'), 'netstat', '-s')
    expect(0, rx(r'^\nUDP Statistics for IPv4\n\n(  .* = \d+\n){4}\nActive Connections\n'), 'netstat', '-s', '-p', 'udp')
    expect(1, rx(r'\nNETSTAT \[-a\] '), 'netstat', '-w')
    expect(1, rx(r'\nNETSTAT \[-a\] '), 'netstat', '-n', '0')
    # the kernel's names of the columns, whatever is between them
    with open('/proc/net/snmp') as f:
        names, values = [line.split() for line in f if line.startswith('Icmp:')]
    sent = re.search(r'Destination Unreachable +(\d+) +(\d+)\n(?:.*\n)*  Parameter Problems +(\d+) +(\d+)\n',
                     run('netstat', '-s', '-p', 'icmp')[1])
    for number, name in enumerate(('InDestUnreachs', 'OutDestUnreachs', 'InParmProbs', 'OutParmProbs'), 1):
        value = int(values[names.index(name)])
        check(value <= int(sent[number]) <= value + 100, '%s is %d, not %s' % (name, value, sent[number]))


def test_w32tm(d):
    """the clock is compared with servers and never set"""
    done = 'Sending resync command to local computer\n'
    not_started = r'The following error occurred: .*\(0x80070426\)\n$'
    expect(0, 'W32Time successfully registered.\n', 'w32tm', '/register')
    run('net', 'stop', 'w32time')
    expect(0x26, rx('^' + done + not_started), 'w32tm', '/resync')
    expect(0x26, rx('^' + not_started), 'w32tm', '/query', '/source')
    check(run('net', 'start', 'w32time')[0] == 0, 'net start w32time fails')
    expect(0, 'Local CMOS Clock\n', 'w32tm', '/query', '/source')
    expect(0, rx(r'^Leap Indicator: 3\(not synchronized\)\nStratum: 0 (.*\n)+Source: Local CMOS Clock\nPoll Interval: 10 \(1024s\)\n$'),
           'w32tm', '/query', '/status', '/verbose')

    # a server for each second digit of its address: right, two hours ahead, without a time of its own, silent
    shift = {1: 0, 2: 7200, 3: 0, 4: None}
    servers = {}
    try:
        for i in shift:
            servers[i] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            servers[i].bind(('127.0.9.%d' % i, 123))
    except OSError as error:
        print('w32tm: no server on port 123, partly skipped (%s)' % error)
        servers = {}

    def serve(i):
        while True:
            try:
                data, peer = servers[i].recvfrom(100)
            except OSError:
                return
            if shift[i] is None or len(data) < 48:
                continue
            now = time.time() + 2208988800 + shift[i]
            stamp = struct.pack('>II', int(now), int(now % 1 * 2 ** 32))
            servers[i].sendto(struct.pack('>BBBbIII', 0xdc if i == 3 else 0x1c, 0 if i == 3 else 2, 6, -20, 0, 0, 0) + stamp + data[40:48] +
                              stamp + stamp, peer)

    try:
        for i in servers:
            threading.Thread(target=serve, args=(i,), daemon=True).start()
        for i, code, text in ((1, 0, 'The command completed successfully.\n'),
                              (2, 0x76, 'The computer did not resync because the required time change was too big.\n'),
                              (3, 0xb4, 'The computer did not resync because no time data was available.\n'),
                              (4, 0xb4, 'The computer did not resync because no time data was available.\n')):
            if not servers:
                break
            expect(0, 'The command completed successfully.\n', 'w32tm', '/config', '/manualpeerlist:127.0.9.%d,0x8' % i,
                   '/syncfromflags:manual', '/update')
            result, output = run('w32tm', '/resync', '/force')[:2]
            check(output == done + text and (result == 0) == (code == 0), '/resync with server %d returned %d and %r' % (i, result, output))
        if servers:
            expect(0, rx(r'^Tracking 127\.0\.9\.2 \[127\.0\.9\.2:123\]\.\nCollecting 2 samples\.\nThe current time is .*\.\n'
                         r'(\d\d:\d\d:\d\d, \+(7200\.0\d{6}|7199\.9\d{6})s\n){2}$'),
                   'w32tm', '/stripchart', '/computer:127.0.9.2', '/samples:2', '/period:1', '/dataonly')
            expect(0, rx(r'\n\d\d:\d\d:\d\d, d:[+-]00\.0\d{6}s o:[+-]00\.0\d{6}s  \[ {27}\* {27}\]\n$'),
                   'w32tm', '/stripchart', '/computer:127.0.9.1', '/samples:1')
            expect(0, rx(r'\n\d\d:\d\d:\d\d, error: 0x800705B4\n$'), 'w32tm', '/stripchart', '/computer:127.0.9.4', '/samples:1')
    finally:
        for server in servers.values():
            server.close()

    expect(0, 'The command completed successfully.\n', 'w32tm', '/config', '/manualpeerlist:a.example,0x8 b.example', '/reliable:yes')
    expect(0, rx(r'^#Peers: 2\n\nPeer: a\.example,0x8\nState: (.*\n)+\nPeer: b\.example\n'), 'w32tm', '/query', '/peers')
    expect(0, rx(r'^\[Configuration\]\n\n(.*\n)*AnnounceFlags: 5 \(Local\)\n(.*\n)*\[TimeProviders\]\n\nNtpServer: a\.example,0x8 b\.example \(Local\)\nType: NTP'),
           'w32tm', '/query', '/configuration')
    expect(0, rx(r'\nNtpServer +REG_SZ +a\.example,0x8 b\.example\n'), 'w32tm', '/dumpreg', '/subkey:parameters')
    expect(0x57, 'The argument "/syncfromflags:moon" is not valid.\n', 'w32tm', '/config', '/syncfromflags:moon', '/update')
    expect(0, rx(r'^148731 10:09:21\.0000000 - '), 'w32tm', '/ntte', '128503949610000000')
    expect(0, rx(r'^148731 10:09:21\.5000000 - '), 'w32tm', '/ntpte', hex((3414910161 << 32) + 2 ** 31))
    expect(0, rx(r'^Time zone: Current:TIME_ZONE_ID_\w+ Bias: -?\d+min \(UTC=LocalTime\+Bias\)\n  \[Standard Name:"'), 'w32tm', '/tz')
    expect(0, 'W32Time successfully unregistered.\n', 'w32tm', '/unregister')
    check(run('sc', 'query', 'w32time')[0] != 0, 'the service is still there')
    expect(0, 'W32Time successfully registered.\n', 'w32tm', '/register')
    expect(0, rx(r'^#Peers: 1\n\nPeer: time\.windows\.com,0x9\n'), 'cmd', '/c', 'net start w32time >nul && w32tm /query /peers')


def typed(lines, *args):
    """What a program shows in a terminal in which somebody types lines; it has to end after the last one."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 50, 120, 0, 0))
    p = subprocess.Popen([lsw, *args], stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                         env=dict(os.environ, TERM='xterm'), preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
    os.close(slave)
    out, lines, end = b'', list(lines), time.time() + 60
    quiet = time.time() + 3
    while time.time() < end:
        if select.select([master], [], [], 0.1)[0]:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data: break
            out += data
            quiet = max(quiet, time.time() + 0.5)
        elif lines and time.time() > quiet:
            os.write(master, lines.pop(0).encode() + b'\r')
            quiet = time.time() + 1
    if p.poll() is None and time.time() >= end: p.terminate()
    p.wait()
    os.close(master)
    text = re.sub(rb'\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\r', b'', out).decode('utf-8', 'replace')
    return [line.rstrip() for line in text.split('\n')]


def test_doskey(d):
    # without a console there's nothing that a macro could change, but scripts begin with them
    expect(0, '', 'doskey', 'ls=dir $*')
    expect(0, rx('^DOSKEY \\[/REINSTALL\\]'), 'doskey', '/?')
    expect(1, 'DOSKEY: Invalid macro definition.\n', 'doskey', 'something')
    expect(1, 'DOSKEY: Invalid parameter - /wrong\n', 'doskey', '/wrong')
    write(d + '/macros.txt', 'say=echo said $1$techo rest $*\r\n\r\nquoted = echo "$1" $$\r\n')
    lines = typed(['doskey one=echo first $1$gout.txt', 'one a b', 'type out.txt', 'doskey /macrofile=macros.txt', 'say x y',
                   'quoted z', ' say x', 'doskey /exename=other.exe a=b', 'doskey /macros', 'doskey /macros:all',
                   'doskey /macros:other.exe', 'doskey say=', 'say q', 'doskey /history > history.txt', 'exit'],
                  'cmd', '/k', 'cd /d ' + windows(d))
    for line in ('first a', 'said x', windows(d) + '>rest x y', '"z" $', '[cmd.exe]', '[other.exe]'):
        check(line in lines, 'no line %r in %r' % (line, lines))
    for line, count in (('one=echo first $1$gout.txt', 2), ('quoted=echo "$1" $$', 2), ('say=echo said $1$techo rest $*', 2), ('a=b', 2)):
        check(lines.count(line) == count, '%d times %r in %r' % (lines.count(line), line, lines))
    check(len([line for line in lines if "'say" in line]) == 2, 'a macro was used in %r' % lines)
    history = open(d + '/history.txt').read().split('\n')
    check(history[:2] == ['doskey one=echo first $1$gout.txt', 'one a b'] and ' say x' in history, 'the history is %r' % history)


def test_subst(d):
    free = [c for c in 'ZYXWVUTSRQPONMLKJIHGFED' if run('subst', c + ':', windows(d) + '\\nothing')[1].startswith('Path not found - ')]
    one, two = free[0] + ':', free[1] + ':'
    for name in ('sub dir/file.txt', 'sub dir/deep/more.txt', 'other.txt'):
        write(d + '/' + name, name)
    expect(0, '', 'subst')
    expect(0, '', 'subst', one.lower(), windows(d) + '\\')
    expect(0, '', 'subst', two, 'sub dir', cwd=d)
    try:
        expect(0, ''.join(sorted('%s\\: => %s\n' % line for line in ((one, windows(d)), (two, windows(d) + '\\sub dir')))), 'subst')
        batch(0, rx('^other.txt\nsub dir/file.txt\nsub dir/deep/more.txt\n%s\\\\deep\nmore.txt$' % two), d, '''
@type %s\\other.txt
@echo.
@type %s\\file.txt
@echo.
@cd /d %s\\deep
@type more.txt
@echo.
@cd
@dir /b''' % (one, two, two))
        batch(0, None, d, '''
@mkdir %s\\new
@copy %s\\other.txt %s\\new\\copy.txt
@del %s\\other.txt
@ren %s\\file.txt renamed.txt''' % (one, one, one, one, two))
        check(open(d + '/new/copy.txt').read() == 'other.txt' and not os.path.exists(d + '/other.txt'), 'the copy is wrong')
        check(os.path.exists(d + '/sub dir/renamed.txt'), 'the file has not been renamed')
        # programs start from there, too
        shutil.copy(os.environ['LSW_TESTS'] + '/fileop64.exe', d + '/new/fileop.exe')
        expect(0, rx('^' + one + r'\\ \w+ serial$'), one + '\\new\\fileop.exe', 'volume', one + '\\new\\copy.txt')
        expect(1, 'Drive already SUBSTed\n', 'subst', one, 'C:\\')
    finally:
        expect(0, '', 'subst', one, '/d')
        expect(0, '', 'subst', '/D', two.lower())
    expect(0, '', 'subst')
    expect(1, 'Invalid parameter - %s\n' % one, 'subst', one, '/d')
    expect(1, 'Invalid parameter - C:\n', 'subst', 'c:', windows(d))
    expect(1, 'Invalid parameter - C:\n', 'subst', 'c:', '/d')
    expect(1, 'Invalid parameter - cc:\n', 'subst', 'cc:', windows(d))
    expect(1, 'Incorrect number of parameters - %s\n' % one, 'subst', one)
    expect(1, 'Path not found - C:\\none\n', 'subst', one, 'C:\\none')
    expect(0, rx('^SUBST drive1: /D$'), 'subst', '/?')


def test_tskill(d):
    name = os.path.basename(d).replace('-', '')
    for i in 'ab':
        shutil.copy(os.environ['LSW_TESTS'] + '/fileop64.exe', '%s/%s%s.exe' % (d, name, i))
    children = [subprocess.Popen([lsw, '%s\\%s%s.exe' % (windows(d), name, i), 'listen', 'port'], stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL) for i in 'abb']
    time.sleep(3)
    expect(0, rx(r'^End Process\(\d+\)\n$'), 'tskill', name + 'a', '/v')
    check(children[0].wait(10) == 0, 'the program ended with %r' % children[0].returncode)
    check(children[1].poll() is None and children[2].poll() is None, 'other programs were ended')
    expect(1, 'Could not find process: %sa\n' % name, 'tskill', name + 'a')
    expect(0, '', 'tskill', name[:-1].upper() + '*.EXE')
    for child in children: child.wait(10)
    expect(1, 'Could not find process: 999999\n', 'tskill', '999999', '/a')
    expect(1, 'Invalid parameter(s)\n', 'tskill')
    expect(0, rx('^TSKILL processid'), 'tskill', '/?')


def test_session(d):
    """The one session, and what servers have."""
    session = re.search(r'(?m)^>\S+ +\S+ +(\d+) ', run('qwinsta')[1])
    check(session is not None, 'there is no session')
    session = session.group(1) if session else '1'
    expect(1, 'Session other not found\n', 'logoff', 'other')
    expect(1, 'Session 99 not found\n', 'tscon', '99')
    # what scripts do to go on without a remote desktop
    expect(0, '', 'tscon', session, '/dest:console')
    expect(1, rx('^Could not disconnect session ID %s, Error code 7041$' % session), 'tsdiscon')
    expect(0, 'Application EXECUTE mode is enabled.\n', 'change', 'user', '/query')
    expect(0, '', 'change', 'user', '/execute')
    expect(0, rx('^Install mode does not apply'), 'chgusr', '/install')
    expect(0, 'Session logins are currently DISABLED\n', 'change', 'logon', '/query')
    expect(1, rx('^Unable to enable session logins'), 'chglogon', '/enable')
    expect(1, rx('CHANGE LOGON {/QUERY'), 'chglogon')
    expect(1, rx('^Invalid parameter'), 'change', 'other')
    expect(0, rx('^COM1 = |^No serial ports'), 'chgport')
    # logging off ends the programs of the session
    sleeper = subprocess.Popen([lsw, 'ping', '-n', '60', '127.0.0.1'], stdout=subprocess.DEVNULL)
    time.sleep(2)
    expect(0, 'Logging off session ID %s\n' % session, 'logoff', session, '/v')
    try:
        sleeper.wait(20)
    except subprocess.TimeoutExpired:
        sleeper.kill()
        check(False, 'the program was not ended')
    time.sleep(2)


def test_help(d):
    expect(1, rx('^DIR '), 'help', 'dir')
    expect(0, 'No help available for tskill\n', 'help', 'tskill')
    expect(1, rx('XCOPY'), 'help')
    expect(0, rx('no-such-command'), 'help', 'no-such-command')
    expect(1, rx(r'^HELP \[command\]'), 'help', '/?')


def test_label(d):
    drive = 'C:'
    old = re.search(r'(?m)^Volume in drive C: is (.*)$', run('label', drive, stdin=b'\r\n')[1])
    try:
        expect(0, '', 'label', 'c:Some', 'label')
        expect(0, rx(r'^Volume in drive C: is Some label\nVolume Serial Number is [0-9A-F]{4}-[0-9A-F]{4}\n'), 'label', drive, stdin=b'New\r\n')
        expect(0, rx(r'^Volume in drive c is New$', re.I), 'cmd', '/c', 'vol', drive)
        expect(0, rx(r'Delete current volume label \(Y/N\)\?'), 'label', '/mp', 'C:', stdin=b'\r\nn\r\n')
        expect(0, rx(r'is New$'), 'label', drive, stdin=b'\r\ny\r\n')
        expect(0, rx(r'^Volume in drive C: has no label$'), 'label', drive, stdin=b'\r\n')
    finally:
        if old: run('label', drive, old.group(1))
    expect(1, rx('^The volume label is not valid'), 'label', 'C:' + 33 * 'x')
    expect(1, rx('^The system cannot find the drive'), 'label', 'B:name')
    expect(0, rx(r'^LABEL \[drive:\]\[label\]$'), 'label', '/?')


HTA = '''<html>
<head>
<title>First HTA</title>
%s<HTA:APPLICATION ID="oHTA" APPLICATIONNAME="Test" BORDER="dialog" MAXIMIZEBUTTON="no" SCROLL="no" />
<script language="VBScript">
Set out = CreateObject("Scripting.FileSystemObject").GetStandardStream(1)
out.WriteLine "inline " & oHTA.applicationName & " " & oHTA.commandLine
window.resizeTo 500, 300
Sub Window_OnLoad
  out.WriteLine "loaded " & document.title & " " & document.location.protocol & " " & document.body.bgColor
  out.WriteLine "border " & oHTA.border & " caption " & oHTA.caption & " " & document.getElementsByTagName("HTA:APPLICATION").length
  btn.click
End Sub
Sub btn_OnClick
  out.WriteLine "clicked " & CreateObject("WScript.Shell").AppActivate("First HTA")
  document.title = "Second title"
  setTimeout "Finish", 100
End Sub
Sub Finish
  out.WriteLine "activated " & CreateObject("WScript.Shell").AppActivate("Second title")
  self.close
End Sub
Sub window_onunload
  out.WriteLine "unload"
End Sub
</script>
</head>
<body bgcolor="#ffeedd"><h1>Hello</h1><input type="button" id="btn" value="Go"></body>
</html>
'''

HTA_JS = '''<html><head><title>JS</title>
<hta:application id="app" applicationname="Other" singleinstance="yes" />
<script src="lib.js"></script>
</head>
<body onload="start()" onunload="show('unload')"><p id="t">text</p></body></html>
'''

HTA_LIB = '''var out = new ActiveXObject("Scripting.FileSystemObject").GetStandardStream(1);
function show(s) { out.WriteLine(s); }
function start() {
  show(app.applicationName + "," + app.windowState + "," + app.sysMenu + "," + app.version + "," + document.getElementById("t").innerText);
  window.close();
}
'''


HTA = '''<html>
<head>
<title>First HTA</title>
%s<HTA:APPLICATION ID="oHTA" APPLICATIONNAME="Test" BORDER="dialog" MAXIMIZEBUTTON="no" SCROLL="no" />
<script language="VBScript">
Set out = CreateObject("Scripting.FileSystemObject").GetStandardStream(1)
out.WriteLine "inline " & oHTA.applicationName & " " & oHTA.commandLine
window.resizeTo 500, 300
Sub Window_OnLoad
  out.WriteLine "loaded " & document.title & " " & document.location.protocol & " " & document.body.bgColor
  out.WriteLine "border " & oHTA.border & " caption " & oHTA.caption & " " & document.getElementsByTagName("HTA:APPLICATION").length
  btn.click
End Sub
Sub btn_OnClick
  out.WriteLine "clicked " & CreateObject("WScript.Shell").AppActivate("First HTA")
  document.title = "Second title"
  setTimeout "Finish", 100
End Sub
Sub Finish
  out.WriteLine "activated " & CreateObject("WScript.Shell").AppActivate("Second title")
  self.close
End Sub
Sub window_onunload
  out.WriteLine "unload"
End Sub
</script>
</head>
<body bgcolor="#ffeedd"><h1>Hello</h1><input type="button" id="btn" value="Go"></body>
</html>
'''

HTA_JS = '''<html><head><title>JS</title>
<hta:application id="app" applicationname="Other" singleinstance="yes" />
<script src="lib.js"></script>
</head>
<body onload="start()" onunload="show('unload')"><p id="t">text</p></body></html>
'''

HTA_LIB = '''var out = new ActiveXObject("Scripting.FileSystemObject").GetStandardStream(1);
function show(s) { out.WriteLine(s); }
function start() {
  show(app.applicationName + "," + app.windowState + "," + app.sysMenu + "," + app.version + "," + document.getElementById("t").innerText);
  window.close();
}
'''


def test_mshta(d):
    out = ('inline Test a.hta one "two three"\n'
           'loaded First HTA file: #ffeedd\n'
           'border dialog caption yes 1\n'
           'clicked True\n'
           'activated True\n'
           'unload\n')
    write(d + '/a.hta', HTA % '')
    expect(0, out, 'mshta', 'a.hta', 'one', 'two three', cwd=d)
    # the tag at all places in the blocks in which the file is read, and in UTF-16
    for n in range(1024 - 75, 1024 - 45, 3):
        write(d + '/a.hta', HTA % ('<!--%s-->' % ('x' * (n - 7))))
        expect(0, out, 'mshta', 'a.hta', 'one', 'two three', cwd=d)
    write(d + '/a.hta', ('\ufeff' + HTA % ('<!--%s-->' % ('x' * 420))).encode('utf-16-le'))
    expect(0, out, 'mshta', 'a.hta', 'one', 'two three', cwd=d)

    write(d + '/with space/b.hta', HTA_JS)
    write(d + '/with space/lib.js', HTA_LIB)
    expect(0, 'Other,normal,yes,,text\nunload\n', 'mshta', windows(d + '/with space/b.hta'), cwd=d)

    batch(0, 'from js\n0\nfrom vbs\n0\nhi\nfrom about\n', d, '''
        @echo off
        mshta "javascript:var f=new ActiveXObject('Scripting.FileSystemObject');f.GetStandardStream(1).WriteLine('from%%20js');close();"
        echo %errorlevel%
        mshta vbscript:Execute("CreateObject(""Scripting.FileSystemObject"").GetStandardStream(1).WriteLine(""from vbs""):close")
        echo %errorlevel%
        mshta vbscript:CreateObject("WScript.Shell").Run("cmd /c echo hi> hta.txt",0,true)(window.close)
        type hta.txt
        for /f "delims=" %%I in ('mshta "about:<title>x</title><script>new ActiveXObject('Scripting.FileSystemObject').GetStandardStream(1).WriteLine('from about');close();resizeTo(0,0);</script>"') do set "file=%%I"
        echo %file%''')


def wait_for(path, text):
    """Programs that runas starts write to a file, and runas doesn't wait for them."""
    end = time.time() + 30
    data = ''
    while time.time() < end and text not in data:
        time.sleep(0.2)
        if os.path.exists(path):
            with open(path, encoding='cp437') as f:
                data = f.read()
    return data


def test_whoami():
    code, name = run('whoami')
    name = name.strip()
    check(code == 0 and re.fullmatch(r'[^\\]+\\[^\\]+', name) and name == name.lower(), 'whoami: %r' % name)
    expect(0, rx(r'^\nUSER INFORMATION\n-+\n\nUser Name +SID +\n=+ =+\n%s +S-1-5-21-[-\d]+ *\n$' % re.escape(name)), 'whoami', '/user')
    expect(0, rx(r'^"%s","S-1-5-21-[-\d]+"\n$' % re.escape(name)), 'whoami', '/user', '/fo', 'csv', '/nh')
    expect(0, rx(r'^\nGROUP INFORMATION\n-+\n\nGroup Name +Type +SID +Attributes +\n[= ]+\n'
                 r'.*BUILTIN\\Administrators +Alias +S-1-5-32-544 +Mandatory group, Enabled by default, Enabled group, Group owner *\n'
                 r'.*Mandatory Label\\High Mandatory Level +Label +S-1-16-12288 +\n$', re.S), 'whoami', '/groups')
    expect(0, rx(r'^"Privilege Name","Description","State"\n.*"SeShutdownPrivilege","Shut down the system","(En|Dis)abled"\n', re.S),
           'whoami', '/priv', '/fo', 'csv')
    expect(0, rx(r'\nPrivilege Name: SeDebugPrivilege\nDescription:    Debug programs\nState:          Disabled\n'),
           'whoami', '/priv', '/fo', 'list')
    expect(0, rx('USER INFORMATION.*GROUP INFORMATION.*CLAIMS INFORMATION.*PRIVILEGES INFORMATION', re.S), 'whoami', '/all')
    expect(0, rx(r'^S-1-5-5-\d+-\d+\n$'), 'whoami', '/logonid')
    expect(1, rx('^ERROR: Unable to get the User Principal Name'), 'whoami', '/upn')
    expect(1, rx("^ERROR: Invalid argument/option - '/x'"), 'whoami', '/x')
    expect(1, rx('^ERROR: '), 'whoami', '/user', '/fo', 'list', '/nh')
    expect(1, rx('^ERROR: '), 'whoami', '/nh')


def delete_user(name):
    """Also the profile, which net leaves there."""
    expect(0, 'The command completed successfully.\n\n', 'net', 'user', name, '/delete')
    profiles = r'HKLM\Software\Microsoft\Windows NT\CurrentVersion\ProfileList'
    for key, path in re.findall(r'^HKEY_LOCAL_MACHINE.*\\(S-1-[-\d]+)\n(?:    .*\n)*?    ProfileImagePath +REG_EXPAND_SZ +(.*)\n',
                                run('reg', 'query', profiles, '/s')[1], re.M):
        if not re.fullmatch(r'.*\\users\\%s(\.[^\\]*)?' % name, path, re.I): continue
        for i in range(50):
            if run('reg', 'query', 'HKU\\' + key)[0]: break  # it isn't loaded any more
            time.sleep(0.2)
        run('reg', 'delete', profiles + '\\' + key, '/f')
        run('cmd', '/c', 'rmdir', '/s', '/q', path)


def test_runas(d):
    name = run('whoami')[1].strip()
    domain, user = name.split('\\')

    expect(0, rx(r'\n0x20000 \(Basic User\)\n$'), 'runas', '/showtrustlevels')
    expect(1, rx('^RUNAS USAGE:'), 'runas')
    expect(0, rx('^RUNAS USAGE:'), 'runas', '/?')
    expect(1, rx('^RUNAS USAGE:'), 'runas', '/user:' + user)
    expect(1, rx('^RUNAS USAGE:'), 'runas', 'cmd')
    expect(1, rx('^RUNAS USAGE:'), 'runas', '/trustlevel:0x20000', 'cmd', '/c', 'echo')
    expect(1, rx("trust level \"0x500\" isn't available"), 'runas', '/trustlevel:0x500', 'cmd')

    # the rights of administrators are gone, and the program runs in the current directory
    write(d + '/who.cmd', '@whoami /groups > %1\r\n@whoami /priv >> %1\r\n@cd >> %1\r\n@echo %MARK% end >> %1\r\n')
    batch(0, '', d, '@set MARK=marked\n@runas /trustlevel:0x20000 "cmd /c who.cmd level.txt"')
    text = wait_for(d + '/level.txt', ' end')
    check(re.search(r'Administrators +Alias +S-1-5-32-544 .*Group used for deny only', text), 'groups with a trust level: %s' % text)
    check('S-1-16-8192' in text and 'S-1-16-12288' not in text, 'integrity with a trust level: %s' % text)
    check('SeShutdownPrivilege' in text and 'SeDebugPrivilege' not in text, 'privileges with a trust level: %s' % text)
    check(windows(d).lower() in text.lower() and 'marked end' in text, 'environment with a trust level: %s' % text)

    # the own user with all rights; without /env in the system directory and with a new environment
    for i, own in enumerate((user, name, '.\\' + user, user.upper() + '@' + domain, 'localhost\\' + user)):
        batch(0, rx(r'^Enter the password for %s: \nAttempting to start .* as user "(?i:%s)" \.\.\.\n$' % (re.escape(own), re.escape(name))),
              d, '@set MARK=marked\n@runas /user:%s "cmd /c %s %s"' % (own, windows(d + '/who.cmd'), windows(d + '/own%d.txt' % i)))
        text = wait_for(d + '/own%d.txt' % i, ' end')
        check('S-1-16-12288' in text and 'SeDebugPrivilege' in text, 'groups of the own user: %s' % text)
        check('\\windows\\system32\n' in text.lower() and 'marked' not in text, 'environment of the own user: %s' % text)
    batch(0, rx(r'^Attempting to start [^\n]*\n$'), d, '@set MARK=marked\n@runas /env /savecred /user:%s "cmd /c who.cmd env.txt"' % user)
    text = wait_for(d + '/env.txt', ' end')
    check(windows(d).lower() in text.lower() and 'marked end' in text, 'environment with /env: %s' % text)

    # others need their password
    run('net', 'user', 'lsw_runas', '/delete')
    expect(0, None, 'net', 'user', 'lsw_runas', 'Right 1 pw', '/add')
    for other in ('nobody', 'OTHER\\' + user, user + '@example.com', user + 'x', 'lsw_runas'):
        expect(1, rx(r'RUNAS ERROR: Unable to run - cmd /c echo > other.txt\n1326: '),
               'runas', '/user:' + other, 'cmd /c echo > other.txt', cwd=d, stdin=b'wrong\n')
    # an account that isn't active
    expect(1, rx(r'RUNAS ERROR: Unable to run - cmd /c echo > other.txt\n13(26|27|31): '),
           'runas', '/user:Administrator', 'cmd /c echo > other.txt', cwd=d, stdin=b'\n')
    for i, other in enumerate(('lsw_runas', domain + '\\lsw_runas', 'LSW_RUNAS@' + domain)):
        batch(0, rx(r'^Enter the password for %s: \nAttempting to start .* as user "(?i:%s)\\lsw_runas" \.\.\.\n$'
                    % (re.escape(other), re.escape(domain)), re.I),
              d, '@set MARK=marked\n@runas %s/user:%s "cmd /c %s %s"' % ('/env ' if i == 1 else '', other, windows(d + '/who.cmd'),
                                                                       windows(d + '/user%d.txt' % i)), stdin=b'Right 1 pw\r\n')
        text = wait_for(d + '/user%d.txt' % i, ' end')
        check('S-1-16-8192' in text and 'BUILTIN\\Users' in text and 'S-1-5-32-544' not in text and 'SeDebugPrivilege' not in text,
              'groups of another user: %s' % text)
        if i == 1:
            check(windows(d).lower() in text.lower() and 'marked end' in text, 'environment with /env: %s' % text)
        else:
            check('\\windows\\system32\n' in text.lower() and 'marked' not in text, 'environment of another user: %s' % text)
    # its own folders and registry
    write(d + '/own.cmd', '@echo %USERNAME% %USERPROFILE% %APPDATA% > %1\r\n@reg add HKCU\\Software\\LswRunas /v name /d test /f >> %1 2>&1\r\n'
                          '@reg query HKCU\\Software\\LswRunas >> %1 2>&1\r\n@whoami >> %1\r\n'
                          '@reg add HKLM\\System\\CurrentControlSet\\Services\\LswRunas /f >> %1 2>&1\r\n@echo end >> %1\r\n')
    run('runas', '/user:lsw_runas', 'cmd /c %s %s' % (windows(d + '/own.cmd'), windows(d + '/folders.txt')), stdin=b'Right 1 pw\n')
    text = wait_for(d + '/folders.txt', 'end')
    check(re.match(r'lsw_runas (C:\\users\\lsw_runas[^ ]*) \1\\AppData\\Roaming *\n', text, re.I), 'folders of another user: %s' % text)
    check(re.search(r'name +REG_SZ +test\n', text) and domain.lower() + '\\lsw_runas\n' in text.lower(), 'registry of another user: %s' % text)
    expect(1, None, 'reg', 'query', r'HKCU\Software\LswRunas')
    # with /savecred it has to be typed only once
    expect(0, rx('^Enter the password'), 'runas', '/savecred', '/user:lsw_runas', 'cmd /c exit', stdin=b'Right 1 pw\n')
    expect(0, rx('^Attempting to start'), 'runas', '/savecred', '/user:lsw_runas', 'cmd /c exit')
    run('cmdkey', '/delete:Domain:interactive=%s\\lsw_runas' % domain)
    expect(1, rx('^Enter the password'), 'runas', '/savecred', '/user:lsw_runas', 'cmd /c exit')
    lines = typed(['Right 1 pw'], 'runas', '/user:lsw_runas', 'cmd /c exit')
    check(not [line for line in lines if 'Right' in line], 'the password is shown: %s' % lines)
    check(not [line for line in lines if 'ERROR' in line], 'the typed password is wrong: %s' % lines)
    delete_user('lsw_runas')
    time.sleep(1)
    check(not os.path.exists(d + '/other.txt'), 'a program was started for another user')
    expect(1, rx("Smart cards aren't supported"), 'runas', '/smartcard', 'cmd')
    expect(1, rx(r'RUNAS ERROR: Unable to run - nothing.exe\n2: '), 'runas', '/savecred', '/user:' + user, 'nothing.exe')
    expect(1, rx(r'RUNAS ERROR: Unable to run - nothing.exe\n2: '), 'runas', '/trustlevel:0x20000', 'nothing.exe')

    # the password is read from the console and isn't shown
    lines = typed(['secret word'], 'runas', '/user:' + user, 'cmd /c exit')
    check(not [line for line in lines if 'secret' in line], 'the password is shown: %s' % lines)
    check([line for line in lines if line.startswith('Attempting to start')], 'the password is not read: %s' % lines)


def test_accounts(d):
    name = run('whoami')[1].strip()
    domain, own = name.split('\\')
    done = 'The command completed successfully.\n\n'
    line = '-' * 79 + '\n'

    def failed(code, text, more=None):
        if more is None: more = code
        if code >= 2100: return '%s\n\nMore help is available by typing NET HELPMSG %d.\n\n' % (text, code)
        return rx(r'^System error %d has occurred\.\n\n' % code)

    run('net', 'user', 'lsw_test', '/delete')
    run('net', 'localgroup', 'lsw_group', '/delete')
    text = expect(0, rx(r'^\nUser accounts for \\\\%s\n\n%s(.*\n)+%s$' % (re.escape(domain), line, re.escape(done)), re.I), 'net', 'user')
    users = re.findall(r'(.{25})', text.split(line)[1])
    check({'Administrator', 'Guest', own} <= {u.strip() for u in users}, 'net user: %r' % text)
    text = expect(0, rx(r'^User name +%s\n' % own), 'net', 'user', own.upper())
    check(re.search(r'^Account active +Yes\nAccount expires +Never\n', text, re.M) and
          re.search(r'^Local Group Memberships +\*Administrators +\*Users *\nGlobal Group memberships +\*None *\n', text, re.M), text)

    not_found = failed(2221, 'The user name could not be found.')
    for args in ((), ('/active:no',), ('password',), ('/delete',)):
        expect(2, not_found, 'net', 'user', 'lsw_test', *args)
    expect(0, done, 'net', 'user', 'lsw_test', 'Pass word 1', '/add', '/fullname:Test User', '/comment:for a test', '/expires:never')
    expect(2, failed(2224, 'The account already exists.'), 'net', 'user', 'lsw_test', 'x', '/ADD')
    text = expect(0, rx(r'^User name +lsw_test\nFull Name +Test User\nComment +for a test\n'), 'net', 'user', 'lsw_test')
    check(re.search(r'^Password required +Yes\nUser may change password +Yes\n', text, re.M) and
          re.search(r'^Last logon +Never\n\nLogon hours allowed +All\n\nLocal Group Memberships +\*Users *\n', text, re.M), text)
    year = time.gmtime().tm_year
    expect(0, done, 'net', 'user', 'lsw_test', '/active:no', '/passwordchg:no', '/passwordreq:no', '/times:M-W,F,8AM-5PM;Su,22:00-24:00',
           '/expires:3/4/%d' % (year + 2), '/logonpasswordchg:yes', '/homedir:C:\\home', '/scriptpath:logon.cmd', '/usercomment:hello')
    text = expect(0, rx(r"^User's comment +hello\n"), 'net', 'user', 'lsw_test')
    for entry in ('Account active +No', 'Account expires +3/4/%d 12:00:00 AM' % (year + 2), 'Password required +No', 'Full Name +Test User',
                  'User may change password +No', 'Logon script +logon.cmd', r'Home directory +C:\\home',
                  'Logon hours allowed +Sunday 10:00:00 PM - 12:00:00 AM\n +Monday 8:00:00 AM - 5:00:00 PM\n +Tuesday [^\n]*\n +Wednesday [^\n]*\n'
                  ' +Friday 8:00:00 AM - 5:00:00 PM\n'):
        check(re.search('^%s(\n|$)' % entry, text, re.M), 'no %r in %s' % (entry, text))
    # these all mean the same day, the next one with this date if there is no year
    for date in ('jan,9,%d' % (year + 1), 'January,9,%d' % (year + 1), '1/9/%02d' % ((year + 1) % 100), '01/09/%d' % (year + 1)):
        expect(0, done, 'net', 'user', 'lsw_test', '/expires:' + date)
        expect(0, rx(r'^Account expires +1/9/%d 12:00:00 AM$' % (year + 1)), 'net', 'user', 'lsw_test')
    expect(0, done, 'net', 'user', 'lsw_test', '/expires:1/9', '/times:all', '/active:yes')
    text = expect(0, rx(r'^Account expires +1/9/(%d|%d) 12:00:00 AM$' % (year, year + 1)), 'net', 'user', 'lsw_test')
    check(re.search('^Logon hours allowed +All\n', text, re.M), text)
    expect(0, done, 'net', 'user', 'lsw_test', '/times:')
    expect(0, rx('^Logon hours allowed +None\n'), 'net', 'user', 'lsw_test')
    for option in ('/expires:2/30/2030', '/expires:soon', '/expires:foo,3', '/times:M', '/times:X,3', '/times:M,5PM-8AM', '/times:M,8:30',
                   '/active:maybe', '/countrycode:1x', '/passwordchg:'):
        expect(2, rx('^You entered an invalid value for the /%s option' % option[1:].split(':')[0].upper()), 'net', 'user', 'lsw_test', option)
    for args in (('/foo',), ('/pass:yes',), ('/active',), ('/add', '/delete'), ('/add:x',), ('a', 'b', 'c'), ('lsw_test', '/delete', '/active:no'), ('/add',)):
        expect(1, rx(r'^The syntax of this command is:\n\nNET USER\n'), 'net', 'user', *args)

    # passwords: typed ones aren't shown, random ones are
    expect(0, done, 'net', 'user', 'lsw_test', '/times:all', '/expires:never', '/logonpasswordchg:no', '/passwordreq:yes')
    def works(password):
        return run('runas', '/user:lsw_test', 'cmd /c exit', stdin=password.encode() + b'\n')[0] == 0
    expect(0, 'Type a password for the user: \nRetype the password to confirm: \n' + done, 'net', 'user', 'lsw_test', '*', stdin=b'from pipe\nfrom pipe\n')
    check(works('from pipe') and not works('Pass word 1'), 'the password from a pipe is wrong')
    expect(2, rx('^The passwords do not match'), 'net', 'user', 'lsw_test', '*', stdin=b'one\ntwo\n')
    lines = typed(['typed pw', 'typed pw'], 'net', 'user', 'lsw_test', '*')
    check(not [l for l in lines if 'typed' in l], 'the password is shown: %s' % lines)
    check(works('typed pw'), 'the typed password is wrong')
    text = expect(0, rx(r'^Password for lsw_test is: \S{14}\n\nThe command completed successfully\.\n\n$'), 'net', 'user', 'lsw_test', '/random')
    check(works(re.search(r'is: (\S+)', text)[1]), 'the random password is wrong')
    check(not works('typed pw'), 'the old password works')

    # local groups
    text = expect(0, rx(r'^\nAliases for \\\\%s\n\n%s\*' % (re.escape(domain), line), re.I), 'net', 'localgroup')
    groups = re.findall(r'^\*(.*)$', text, re.M)
    check(groups == sorted(groups, key=str.lower) and {'Administrators', 'Guests', 'Users', 'Remote Desktop Users'} <= set(groups), text)
    text = expect(0, rx(r'^Alias name     Administrators\nComment        .+\n\nMembers\n\n%s(.*\n)*%s$' % (line, re.escape(done))),
                  'net', 'localgroup', 'administrators')
    check(own in text.split(line)[1].split('\n'), text)
    expect(2, failed(1376, ''), 'net', 'localgroup', 'lsw_group')
    expect(0, done, 'net', 'localgroup', 'lsw_group', '/add', '/comment:some text')
    expect(2, failed(1379, ''), 'net', 'localgroup', 'lsw_group', '/add')
    expect(0, done, 'net', 'localgroup', 'lsw_group', 'lsw_test', domain + '\\' + own, 'NT AUTHORITY\\INTERACTIVE', '/add')
    expect(0, 'Alias name     lsw_group\nComment        some text\n\nMembers\n\n%slsw_test\nNT AUTHORITY\\INTERACTIVE\n%s\n%s' % (line, own, done),
           'net', 'localgroup', 'lsw_group')
    expect(2, failed(1378, ''), 'net', 'localgroup', 'lsw_group', 'lsw_test', '/add')
    expect(2, failed(3783, 'There is no such global user or group: nobody at all.'), 'net', 'localgroup', 'lsw_group', 'nobody at all', '/add')
    expect(0, rx(r'^Local Group Memberships +\*lsw_group +\*Users *\n'), 'net', 'user', 'lsw_test')
    expect(0, done, 'net', 'localgroup', 'lsw_group', 'lsw_test', '/del')
    expect(2, failed(1377, ''), 'net', 'localgroup', 'lsw_group', 'lsw_test', '/delete')
    expect(0, done, 'net', 'localgroup', 'lsw_group', '/comment:other text')
    expect(0, rx('^Comment        other text\n'), 'net', 'localgroup', 'lsw_group')
    expect(0, done, 'net', 'localgroup', 'lsw_group', '/delete')
    expect(1, rx(r'^The syntax of this command is:\n\nNET LOCALGROUP\n'), 'net', 'localgroup', 'a', 'b')
    expect(2, failed(3515, 'This command can be used only on a Windows Domain Controller.'), 'net', 'group')
    expect(2, failed(1355, ''), 'net', 'user', '/domain')

    # the rules for all accounts
    text = expect(0, rx(r'^Force user logoff how long after time expires\?: +Never\nMinimum password age \(days\): +0\nMaximum password age \(days\): +42\n'
                        r'Minimum password length: +0\nLength of password history maintained: +None\nLockout threshold: +Never\n'
                        r'Lockout duration \(minutes\): +30\nLockout observation window \(minutes\): +30\nComputer role: +WORKSTATION\n'), 'net', 'accounts')
    try:
        expect(0, done, 'net', 'accounts', '/minpwlen:8', '/maxpwage:unlimited', '/uniquepw:3', '/lockoutthreshold:2', '/lockoutwindow:5',
               '/lockoutduration:10', '/forcelogoff:15')
        changed = expect(0, None, 'net', 'accounts')
        for entry in ('time expires\\?: +15', 'Maximum password age.* +Unlimited', 'password length: +8', 'maintained: +3', 'threshold: +2',
                      r'duration \(minutes\): +10', r'window \(minutes\): +5'):
            check(re.search(entry + '\n', changed), 'no %r in %s' % (entry, changed))
        expect(2, rx('^The password does not meet the password policy requirements'), 'net', 'user', 'lsw_test', 'short')
        expect(0, done, 'net', 'user', 'lsw_test', 'long enough')
        check(works('long enough'), 'the new password is wrong')
        check(not works('wrong 1') and not works('wrong 2'), 'wrong passwords work')
        check(not works('long enough'), "the account isn't locked")
        expect(0, rx('^Account active +Locked\n'), 'net', 'user', 'lsw_test')
        expect(0, done, 'net', 'user', 'lsw_test', '/active:yes')
        check(works('long enough'), 'the account is still locked')
        expect(2, rx('^You entered an invalid value for the /MAXPWAGE option'), 'net', 'accounts', '/maxpwage:1000')
        expect(2, rx('^The lockout window'), 'net', 'accounts', '/lockoutwindow:11')
    finally:
        expect(0, done, 'net', 'accounts', '/forcelogoff:no', '/minpwlen:0', '/maxpwage:42', '/minpwage:0', '/uniquepw:0', '/lockoutthreshold:0',
               '/lockoutduration:30', '/lockoutwindow:30')
    expect(0, text, 'net', 'accounts')

    # who isn't an administrator can look, but not change anything, and scripts use "net session" to find out
    expect(0, 'There are no entries in the list.\n\n', 'net', 'session')
    write(d + '/user.cmd', '@net session > %1 2>&1\r\n@echo %errorlevel% >> %1\r\n@net user lsw_other x /add >> %1 2>&1\r\n@net user lsw_test >> %1 2>&1\r\n'
                           '@net localgroup Administrators lsw_test /add >> %1 2>&1\r\n@echo end >> %1\r\n')
    run('runas', '/user:lsw_test', 'cmd /c %s %s' % (windows(d + '/user.cmd'), windows(d + '/user.txt')), stdin=b'long enough\n')
    text = wait_for(d + '/user.txt', 'end')
    check(len(re.findall('System error 5 has occurred', text)) == 3 and '\n2 \n' in text and re.search('User name +lsw_test', text), text)
    delete_user('lsw_test')
    expect(2, not_found, 'net', 'user', 'lsw_other')

    expect(0, '\nThe user name could not be found.\n\n', 'net', 'helpmsg', '2221')
    expect(0, rx('^\n.*denied'), 'net', 'helpmsg', '5')
    expect(2, rx('^This is not a valid Windows network message number'), 'net', 'helpmsg', '3999')
    expect(1, rx('NET HELPMSG'), 'net', 'helpmsg', 'x')
    expect(2, failed(2114, 'The Server service is not started.'), 'net', 'share')
    expect(0, rx(r'^Workstation Statistics for \\\\%s\n\n\nStatistics since +\d+/\d+/\d+ \d+:\d+:\d+ [AP]M\n' % re.escape(domain), re.I), 'net', 'statistics', 'workstation')
    expect(0, rx(r'^The syntax of this command is:\n\nNET USER\n'), 'net', 'help', 'user')
    expect(0, rx(r'^The syntax of this command is:\n\nNET LOCALGROUP\n'), 'net', 'localgroup', '/?')


def test_cipher(d):
    write(d + '/a.txt', 'a')
    write(d + '/b.dat', 'b')
    write(d + '/sub/c.txt', 'c')
    w = re.escape(windows(d))
    expect(0, rx(r'^\n Listing %s\\\n New files added to this directory will not be encrypted\.\n\nU a\.txt\nU b\.dat\nU sub\n$' % w), 'cipher', cwd=d)
    expect(0, rx(r'^\n Listing %s\\\n[^\n]*\n\nU a\.txt\n$' % w), 'cipher', '/c', 'a.txt', cwd=d)
    expect(0, rx(r'Listing %s\\sub\\\n[^\n]*\n\nU c\.txt\n$' % w), 'cipher', 'sub', cwd=d)
    expect(0, rx(r'U a\.txt\n\n Listing %s\\sub\\\n[^\n]*\n\nU c\.txt\n$' % w), 'cipher', '/s:' + windows(d), '*.txt')
    expect(0, rx(r'\na\.txt +\[OK\]\n\n1 file\(s\) \[or directorie\(s\)\] within 1 directorie\(s\) were decrypted\.\n$'), 'cipher', '/d', 'a.txt', cwd=d)
    # nothing gets encrypted, and it says so
    expect(1, rx(r'\na\.txt +\[ERR\]\n.*\n0 file\(s\) \[or directorie\(s\)\] within 1 directorie\(s\) were encrypted\.\n', re.S), 'cipher', '/e', 'a.txt', cwd=d)
    expect(0, rx('There are no encrypted files'), 'cipher', '/u', '/n')
    for args in (['/k'], ['/y'], ['/r:key'], ['/x:a.txt', 'b'], ['/adduser', '/certhash:12', 'a.txt'], ['/nothing'], ['none.txt'], ['/s:none']):
        expect(1, rx('.'), 'cipher', *args, cwd=d)
    expect(1, rx(r'Nothing was written\.\n$'), 'cipher', '/w:' + windows(d))
    check(sorted(os.listdir(d)) == ['a.txt', 'b.dat', 'sub'], 'cipher left files: %s' % os.listdir(d))


def test_wmiperf(d):
    script = r"""
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
For Each c In Array("PerfOS_Processor", "PerfOS_Memory", "PerfOS_System", "PerfProc_Process", "PerfDisk_LogicalDisk", "PerfOS_PagingFile")
    WScript.Echo c, wmi.ExecQuery("SELECT * FROM Win32_PerfRawData_" & c).Count > 0, wmi.ExecQuery("SELECT * FROM Win32_PerfFormattedData_" & c).Count > 0
Next
For Each p In wmi.ExecQuery("SELECT * FROM Win32_PerfFormattedData_PerfOS_Memory")
    WScript.Echo p.AvailableBytes > 1000000, p.AvailableMBytes > 0, Abs(p.AvailableBytes / 1048576 - p.AvailableMBytes) < 2
Next
Set own = CreateObject("Scripting.Dictionary")
For Each p In wmi.ExecQuery("SELECT * FROM Win32_PerfFormattedData_PerfProc_Process WHERE IDProcess<>0")
    own(p.IDProcess) = p.Name
Next
For Each p In wmi.ExecQuery("SELECT * FROM Win32_Process WHERE Name='cscript.exe'")
    WScript.Echo own.Exists(p.ProcessId), own(p.ProcessId)
Next
busy = 0
Set raw = wmi.ExecQuery("SELECT * FROM Win32_PerfRawData_PerfProc_Process WHERE Name='cscript'")
For Each p In raw: first = CDbl(p.PercentProcessorTime): since = CDbl(p.Timestamp_Sys100NS): Next
start = Timer
Do While Timer - start < 1 And Timer >= start: busy = busy + 1: Loop
For Each p In wmi.ExecQuery("SELECT * FROM Win32_PerfRawData_PerfProc_Process WHERE Name='cscript'")
    WScript.Echo CDbl(p.PercentProcessorTime) > first, CDbl(p.Timestamp_Sys100NS) - since > 5000000, p.Frequency_Sys100NS
Next
"""
    write(d + '/test.vbs', script.replace('\n', '\r\n'))
    ret, out = run('cscript', '//nologo', windows(d) + '\\test.vbs')
    names = ['PerfOS_Processor', 'PerfOS_Memory', 'PerfOS_System', 'PerfProc_Process', 'PerfDisk_LogicalDisk', 'PerfOS_PagingFile']
    lines = out.split('\n')
    check(ret == 0 and lines[:6] == [x + ' -1 -1' for x in names], 'the classes are %r' % out)
    check(lines[6:7] == ['-1 -1 -1'], 'the memory is %r' % lines[6:7])
    check(lines[7:8] == ['-1 cscript'], 'the program is %r' % lines[7:8])
    check(lines[8:9] == ['-1 -1 10000000'], 'the processor time is %r' % lines[8:])


def test_wevtutil(d):
    guid = '{1c95126e-7eea-49a9-a3fe-a378b03ddb4d}'
    write(d + '/test.man', '''<?xml version="1.0" encoding="UTF-8"?>
<instrumentationManifest xmlns="http://schemas.microsoft.com/win/2004/08/events" xmlns:win="http://manifests.microsoft.com/win/2004/08/windows/events">
 <instrumentation>
  <events>
   <provider name="Lsw-Test-Publisher" guid="%s" symbol="TEST" resourceFileName="C:\\none\\test.dll" messageFileName="C:\\none\\msg.dll">
    <channels>
     <importChannel chid="A" name="Application"/>
     <channel chid="B" name="Lsw-Test/Operational" type="Operational" enabled="true" isolation="Application">
      <logging><maxSize>2097152</maxSize><retention>true</retention></logging>
     </channel>
     <channel chid="C" name="Lsw-Test/Debug" type="Debug" enabled="false"/>
    </channels>
    <events><event value="1" channel="B" level="win:Informational"/></events>
   </provider>
  </events>
 </instrumentation>
</instrumentationManifest>
''' % guid)
    expect(0, rx(r'^\*\*\*\* Warning: Publisher Lsw-Test-Publisher resources could not be found'), 'wevtutil', 'im', 'test.man', cwd=d)
    expect(0, rx(r'^Application\n(.*\n)*Lsw-Test/Debug\nLsw-Test/Operational\n(.*\n)*Security\n'), 'wevtutil', 'el')
    expect(0, rx(r'^Lsw-Test-Publisher$'), 'wevtutil', 'enum-publishers')
    expect(0, rx(r'^name: Lsw-Test/Operational\nenabled: true\ntype: Operational\nowningPublisher: Lsw-Test-Publisher\nisolation: Application\n'
                 r'channelAccess: O:BAG:SYD:\(A;;0xf0007;;;SY\).*\nlogging:\n'
                 r'  logFileName: %SystemRoot%\\System32\\Winevt\\Logs\\Lsw-Test%4Operational.evtx\n  retention: true\n  autoBackup: false\n'
                 r'  maxSize: 2097152\npublishing:\n  fileMax: 1\n$'), 'wevtutil', 'gl', 'Lsw-Test/Operational')
    # the files of this publisher don't exist, but the registry knows something
    expect(0, rx(r'^name: Lsw-Test-Publisher\nguid: %s\nhelpLink: \nresourceFileName: C:\\none\\test.dll\n(.*\n)*'
                 r'    name: Application\n    id: 9\n    flags: 1\n(.*\n)*    name: Lsw-Test/Debug\n' % guid[1:-1]),
           'wevtutil', 'gp', 'Lsw-Test-Publisher')
    expect(0, rx(r'ProviderGuid'), 'reg', 'query', r'HKLM\System\CurrentControlSet\Services\EventLog\Application\Lsw-Test-Publisher')
    expect(0, '', 'wevtutil', 'sl', 'Lsw-Test/Operational', '/e:false', '/ms:5000000')
    out = expect(0, rx(r'^<channel name="Lsw-Test/Operational" isolation="Application" type="Operational" enabled="false".*\n(.*\n)*'
                       r'    <maxSize>5046272</maxSize>$'), 'wevtutil', 'gl', 'Lsw-Test/Operational', '/f:xml')
    # that output is what /c reads
    write(d + '/config.xml', out.replace('5046272', '3145728').replace('enabled="false"', 'enabled="true"'))
    expect(0, '', 'wevtutil', 'sl', '/c:config.xml', cwd=d)
    expect(0, rx(r'^enabled: true\n(.*\n)*  maxSize: 3145728$'), 'wevtutil', 'gl', 'Lsw-Test/Operational')
    expect(0, '', 'wevtutil', 'qe', 'Lsw-Test/Operational', '/c:3', '/rd:true', '/f:text')
    expect(0, '', 'wevtutil', 'cl', 'Application')
    expect(0, rx(r'^fileSize: \d+\nattributes: \d+\nnumberOfLogRecords: 0\n'), 'wevtutil', 'gli', 'Application')
    # logs that ReportEvent writes to are always enabled
    expect(15023 & 0xff, rx('^Failed to set the property /e:false'), 'wevtutil', 'sl', 'Application', '/e:false')
    # an event source has no manifest, but messages
    expect(0, rx('SUCCESS'), 'eventcreate', '/t', 'ERROR', '/id', '7', '/l', 'APPLICATION', '/d', 'archived text')
    expect(0, rx(r'^name: EventCreate\nguid: 00000000-0000-0000-0000-000000000000\n(.*\n)*messageFileName: .*EventCreate.exe\n(.*\n)*'
                 r'channels:\n  channel:\n    name: Application\n    id: 9\n    flags: 1\n    message: \nlevels:\n(.*\n)*'
                 r'events:\n  event:\n    value: 1\n(.*\n)*    message: %1\n'), 'wevtutil', 'gp', 'EventCreate', '/ge:true', '/gm:true')
    out = expect(0, rx(r'<provider name="EventCreate" '), 'wevtutil', 'gp', 'EventCreate', '/ge:true', '/f:xml')
    from xml.etree import ElementTree
    ns = '{http://schemas.microsoft.com/win/2004/08/events}'
    tree = ElementTree.fromstring(out[out.index('<provider'):])
    check([c.get('name') for c in tree.iter(ns + 'channel')] == ['Application'] and len(list(tree.iter(ns + 'event'))) > 100,
          'the publisher as xml is %r' % out[:1000])
    expect(0, '', 'wevtutil', 'epl', 'Application', 'test.evtx', cwd=d)
    expect(0, '', 'wevtutil', 'al', 'test.evtx', '/l:1033', cwd=d)
    check(os.listdir(d + '/LocaleMetaData') == ['test_1033.MTA'], 'the archive is %r' % os.listdir(d + '/LocaleMetaData'))
    expect(2, rx('^Failed to archive log none.evtx'), 'wevtutil', 'al', 'none.evtx', cwd=d)
    expect(0, '', 'wevtutil', 'cl', 'Application')
    expect(0, rx(r'^numberOfLogRecords: 0$'), 'wevtutil', 'gli', 'Lsw-Test/Operational')

    expect(0, '', 'wevtutil', 'um', 'test.man', cwd=d)
    expect(15007 & 0xff, rx('The specified channel could not be found'), 'wevtutil', 'gl', 'Lsw-Test/Operational')
    expect(15002 & 0xff, rx('publisher metadata cannot be found'), 'wevtutil', 'gp', 'Lsw-Test-Publisher')
    out = expect(0, None, 'wevtutil', 'el')
    check('Lsw-Test' not in out, 'channels are left')
    expect(2, rx('^Failed to open the manifest file'), 'wevtutil', 'im', 'none.man', cwd=d)
    write(d + '/bad.man', '<instrumentationManifest><x></instrumentationManifest>')
    result, out = run('wevtutil', 'im', 'bad.man', cwd=d)
    check(result, 'a bad manifest was installed: %r' % out)
    # performance counters are described by elements with the same names
    write(d + '/counters.man', '\n'.join([
        '<assembly xmlns="urn:schemas-microsoft-com:asm.v3"><instrumentation>',
        ' <events xmlns="http://schemas.microsoft.com/win/2004/08/events"><provider name="Lsw-Test-Publisher" guid="%s"' % guid,
        '   symbol="TEST" resourceFileName="C:\\none\\test.dll" messageFileName="C:\\none\\msg.dll">',
        '  <channels><channel chid="B" name="Lsw-Test/Analytic" type="Analytic"><publishing><level>3</level><keywords>0x10</keywords>',
        '   </publishing></channel></channels></provider></events>',
        ' <counters xmlns="http://schemas.microsoft.com/win/2005/12/counters"><provider providerGuid="{5db760bc-64b2-4da7-b4ef-7dab105fbb8c}"',
        '   applicationIdentity="x.dll" symbol="X"><counterSet name="X" uri="X"/></provider></counters>',
        '</instrumentation></assembly>']))
    expect(0, None, 'wevtutil', 'im', 'counters.man', cwd=d)
    expect(0, rx(r'^enabled: false\ntype: Analytic\n(.*\n)*  logFileName: .*Analytic.etl\n(.*\n)*publishing:\n  level: 3\n  keywords: 0x10\n  fileMax: 1$'),
           'wevtutil', 'gl', 'Lsw-Test/Analytic')
    expect(0, '', 'wevtutil', 'um', 'counters.man', cwd=d)
    expect(87, rx('^Invalid command bogus'), 'wevtutil', 'bogus')


def test_eventcreate(d):
    key = r'HKLM\System\CurrentControlSet\Services\EventLog\Application\Lsw test'
    try:
        expect(0, '', 'wevtutil', 'cl', 'Application')
        expect(0, '', 'wevtutil', 'cl', 'System')
        expect(0, "\nSUCCESS: An event of type 'ERROR' was created in the 'application' log with 'EventCreate' as the source.\n",
               'eventcreate', '/t', 'error', '/id', '100', '/l', 'application', '/d', 'First <event> & more')
        expect(0, rx("^SUCCESS: .* 'INFORMATION' was created in the 'Application' log with 'Lsw test' as the source"),
               'eventcreate', '/T', 'INFORMATION', '/ID', '1000', '/SO', 'Lsw test', '/D', '100% ready')
        expect(0, rx("^SUCCESS: .* 'WARNING' was created in the 'system' log"), 'eventcreate', '/t', 'warning', '/id', '7', '/l', 'system', '/d', 'Third')
        expect(1, rx("ERROR: Source already exists in 'Application' log"), 'eventcreate', '/t', 'error', '/id', '1', '/l', 'system', '/so', 'Lsw test', '/d', 'x')
        expect(1, rx("ID must be in the range of 1 - 1000"), 'eventcreate', '/t', 'error', '/id', '1001', '/d', 'x')
        expect(1, rx("Mandatory option '/D' is missing"), 'eventcreate', '/t', 'error', '/id', '1')
        expect(1, rx("'other' value is not allowed for '/T' option"), 'eventcreate', '/t', 'other', '/id', '1', '/d', 'x')
        expect(1, rx("'Security' value is not allowed for '/L' option"), 'eventcreate', '/t', 'error', '/id', '1', '/l', 'Security', '/d', 'x')
        expect(0, rx(r'CustomSource +REG_DWORD +0x1\n +EventMessageFile +REG_EXPAND_SZ +%SystemRoot%'), 'reg', 'query', key)

        # wevtutil shows them
        expect(0, rx(r'^numberOfLogRecords: 2$'), 'wevtutil', 'gli', 'Application')
        first = (r"<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><Provider Name='EventCreate'/><EventID Qualifiers='0'>100"
                 r"</EventID>.*<Level>2</Level>.*<Channel>Application</Channel>.*<EventData><Data>First &lt;event&gt; &amp; more</Data></EventData></Event>\n")
        expect(0, rx('^' + first + '<Event .*Lsw test.*</Event>\n$', 0), 'wevtutil', 'qe', 'Application')
        expect(0, rx('^' + first + '$', 0), 'wevtutil', 'qe', 'Application', '/q:*[System[(Level=2) and TimeCreated[timediff(@SystemTime) <= 3600000]]]',
               '/sbm:mark.xml', cwd=d)
        text = (r'^Event\[0\]:\n  Log Name: Application\n  Source: Lsw test\n  Date: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\n  Event ID: 1000\n  Task: N/A\n'
                r'  Level: Information\n(  .*\n)*  Description: \n100% ready\n\n')
        expect(0, rx(text + '$', 0), 'wevtutil', 'qe', 'Application', '/bm:mark.xml', '/f:text', cwd=d)
        expect(0, rx(text + r'Event\[1\]:\n', 0), 'wevtutil', 'qe', 'Application', '/rd:true', '/f:text')
        expect(0, rx(text + '$', 0), 'wevtutil', 'qe', 'Application', '/rd:true', '/f:text', '/c:1')
        expect(0, rx(r'^<all>\n.*<RenderingInfo Culture=.en-US.><Message>Third</Message><Level>Warning</Level>.*\n</all>\n$', 0),
               'wevtutil', 'qe', 'System', '/q:*[System[Provider[@Name="EventCreate"]]]', '/f:RenderedXml', '/e:all')
        write(d + '/query.xml', '<QueryList><Query Id="0"><Select Path="Application">*</Select><Select Path="System">*[System[(EventID=7)]]</Select>'
              '<Suppress Path="Application">*[System[(EventID=100)]]</Suppress></Query></QueryList>')
        expect(0, rx(r'^<Event .*Lsw test.*\n<Event .*Third.*\n$', 0), 'wevtutil', 'qe', 'query.xml', '/sq:true', cwd=d)
        expect(15001 & 0xff, rx('The specified query is invalid'), 'wevtutil', 'qe', 'Application', '/q:*[System[')
        expect(0, '', 'wevtutil', 'epl', 'Application', 'export.evtx', '/q:*[System[EventID=1000]]', cwd=d)
        expect(80, rx('Failed to export log Application'), 'wevtutil', 'epl', 'Application', 'export.evtx', cwd=d)
        expect(0, rx(r'^<Event .*Lsw test.*\n$', 0), 'wevtutil', 'qe', 'export.evtx', '/lf:true', cwd=d)
        expect(0, '', 'wevtutil', 'cl', 'Application', '/bu:backup.evtx', cwd=d)
        expect(0, '', 'wevtutil', 'qe', 'Application')
        expect(0, rx(r'^numberOfLogRecords: 2$'), 'wevtutil', 'gli', 'backup.evtx', '/lf:true', cwd=d)
    finally:
        expect(0, None, 'reg', 'delete', key, '/f')
        expect(0, None, 'wevtutil', 'cl', 'System')


def test_auditpol(d):
    done = 'The command was successfully executed.\n'
    guid = '{0CCE922B-69AE-11D9-BED3-505054503030}'
    try:
        expect(0, done, 'auditpol', '/clear', '/y')
        expect(0, rx(r'^System audit policy\nCategory/Subcategory {22}Setting\nSystem\n  Security State Change {19}No Auditing\n(.*\n)*Account Logon\n'),
               'auditpol', '/get', '/category:*')
        expect(0, done, 'auditpol', '/set', '/subcategory:Logon,' + guid, '/success:enable', '/failure:enable')
        expect(0, done, 'auditpol', '/set', '/subcategory:Process Creation', '/success:disable')
        expect(0, 'System audit policy\nCategory/Subcategory                      Setting\nLogon/Logoff\n  Logon                                   Success and Failure\n'
                  'Detailed Tracking\n  Process Creation                        Failure\n', 'auditpol', '/get', '/subcategory:Logon,Process Creation')
        expect(0, rx(r'^Machine Name,Policy Target,Subcategory,Subcategory GUID,Inclusion Setting,Exclusion Setting\n(.*\n)*[^,]+,System,Process Creation,'
                     + guid + ',Failure,$'), 'auditpol', '/get', '/category:Detailed Tracking', '/r')
        expect(0, done, 'auditpol', '/set', '/option:CrashOnAuditFail', '/value:enable')
        expect(0, rx(r'^CrashOnAuditFail +Enabled$'), 'auditpol', '/get', '/option:CrashOnAuditFail')
        expect(0, done, 'auditpol', '/backup', '/file:policy.csv', cwd=d)
        expect(0, done, 'auditpol', '/clear', '/y')
        expect(0, rx(r'^  Process Creation +No Auditing$'), 'auditpol', '/get', '/subcategory:' + guid)
        expect(0, done, 'auditpol', '/restore', '/file:policy.csv', cwd=d)
        expect(0, rx(r'^  Process Creation +Failure$'), 'auditpol', '/get', '/subcategory:' + guid)
        expect(0, rx(r'^CrashOnAuditFail +Enabled$'), 'auditpol', '/get', '/option:CrashOnAuditFail')
        expect(0, rx(r'^System +\{69979848-797A-11D9-BED3-505054503030\}\n(.*\n)*Account Logon '), 'auditpol', '/list', '/category', '/v')
        expect(0, rx(r'^Category/Subcategory\nPrivilege Use\n  Sensitive Privilege Use\n  Non Sensitive Privilege Use\n  Other Privilege Use Events\n$', 0),
               'auditpol', '/list', '/subcategory:Privilege Use')
        for args in (['/get'], ['/get', '/category:Nothing'], ['/set', '/category:System', '/success:maybe'], ['/other']):
            expect(87, rx(r'^Error 0x00000057 occurred:\n'), 'auditpol', *args)
        expect(50, rx("aren't supported"), 'auditpol', '/get', '/user:somebody', '/category:*')
    finally:
        expect(0, done, 'auditpol', '/clear', '/y')


def test_gpresult(d):
    out = expect(0, rx(r'^RSOP data for \S+\\\S+ on \S+ : Logging Mode\n-+\n\nOS Configuration: +Standalone Workstation\nOS Version: +\d+\.\d+\.\d+\n(.*\n)*'
                       r'COMPUTER SETTINGS\n-+\n(.*\n)*    Applied Group Policy Objects\n    -+\n        N/A\n(.*\n)*USER SETTINGS\n(.*\n)*'
                       r'    The user is a part of the following security groups\n    -+\n(        .*\n)*        Everyone\n'), 'gpresult', '/r')
    check('Resultant Set' not in out, 'too much for a summary')
    out = expect(0, rx(r'^USER SETTINGS\n(.*\n)*    The user has the following security privileges\n(.*\n)*    Resultant Set Of Policies for User\n'),
                 'gpresult', '/scope', 'user', '/v')
    check('COMPUTER SETTINGS' not in out, 'the settings of the computer are shown')
    expect(0, '', 'gpresult', '/x', 'report.xml', cwd=d)
    text = open(d + '/report.xml', encoding='utf-16').read()
    check(re.search(r'<Rsop [^>]*>\n(.*\n)*  <UserResults>\n(.*\n)*  <ComputerResults>\n(.*\n)*</Rsop>$', text), 'wrong report %r' % text)
    expect(1, rx('exists'), 'gpresult', '/x', 'report.xml', cwd=d)
    expect(0, '', 'gpresult', '/h', 'report.xml', '/f', cwd=d)
    check('<h1>Group Policy Results</h1>' in open(d + '/report.xml', encoding='utf-16').read(), 'wrong report')
    expect(1, rx('GPRESULT'), 'gpresult')
    expect(1, rx("'other' value is not allowed for '/SCOPE' option"), 'gpresult', '/r', '/scope', 'other')
    expect(1, rx('ERROR: '), 'gpresult', '/s', 'otherhost', '/r')


def test_regini(d):
    key = r'HKLM\Software\Lsw regini test'
    try:
        write(d + '/list.txt', 'one\r\ntwo\r\n')
        write(d + '/data.bin', 'abc')
        write(d + '/test.ini', '''; a comment
\\Registry\\Machine\\Software\\Lsw regini test
    Text = REG_SZ some text  
    Quoted = REG_SZ " more text "
    No type = plain
    = REG_SZ default value
    Path = REG_EXPAND_SZ %windir%\\x
    Number = REG_DWORD 0x10
    Big = REG_QWORD 0x123456789a
    Bytes = REG_BINARY 0x5 0x04030201 0x05
    Nothing = REG_NONE 0
    List = REG_MULTI_SZ "a" "b""c" \\
        "d"
    File list = REG_MULTISZ_FILE list.txt
    File data = REG_BINARYFILE "data.bin"
    "a = b" = REG_DWORD 7
    Child key
        @ = child
        Grandchild
            Level = REG_DWORD 3
    Other child [1 8]
        Level = REG_DWORD 2
USER:\\Software\\Lsw regini test
Same level = REG_SZ here
''')
        expect(0, '', 'regini', 'test.ini', cwd=d)
        out = expect(0, None, 'reg', 'query', key, '/s')
        for line in ('(Default)    REG_SZ    default value', 'Text    REG_SZ    some text', 'Quoted    REG_SZ     more text ', 'No type    REG_SZ    plain',
                     'Path    REG_EXPAND_SZ    %windir%\\x', 'Number    REG_DWORD    0x10', 'Big    REG_QWORD    0x123456789a',
                     'Bytes    REG_BINARY    0102030405', 'Nothing    REG_NONE    ', 'List    REG_MULTI_SZ    a\\0b"c\\0d', 'File list    REG_MULTI_SZ    one\\0two',
                     'File data    REG_BINARY    616263', 'a = b    REG_DWORD    0x7'):
            check('\n    ' + line + '\n' in out, '%r is missing in %r' % (line, out))
        check(re.search(r'Child key\n    \(Default\)    REG_SZ    child\n(.*\n)*.*Child key\\Grandchild\n    Level    REG_DWORD    0x3\n(.*\n)*.*Other child\n'
                        r'    Level    REG_DWORD    0x2\n', out), 'wrong keys in %r' % out)
        expect(0, rx(r'^    Same level    REG_SZ    here$'), 'reg', 'query', r'HKCU\Software\Lsw regini test')

        write(d + '/more.ini', '''HKEY_LOCAL_MACHINE\\Software\\Lsw regini test
    Text = DELETE
    Nothing there = DELETE
    Child key [DELETE]
''')
        # old scripts have no backslashes in binary data
        write(d + '/old.ini', '''HKEY_LOCAL_MACHINE\\Software\\Lsw regini test
    Bytes = REG_BINARY 8
        0x1 0x2
''')
        expect(0, '', 'regini', '-m', '\\\\.', 'more.ini', cwd=d)
        expect(1, rx(r"old.ini\(2\): Invalid data for the value 'Bytes'"), 'regini', 'old.ini', cwd=d)
        expect(0, '', 'regini', '-b', 'old.ini', cwd=d)
        out = expect(0, rx(r'^    Bytes    REG_BINARY    0100000002000000$'), 'reg', 'query', key, '/s')
        check('Text ' not in out and 'Child key' not in out, 'something is left: %r' % out)

        # only the permission to read
        write(d + '/lock.ini', key.replace('HKLM', 'HKEY_LOCAL_MACHINE') + '\\Other child [2 19]\n')
        expect(0, '', 'regini', 'lock.ini', cwd=d)
        code, out = run('reg', 'add', key + '\\Other child', '/v', 'x', '/d', '1', '/f')
        check(code, 'the key can still be changed')
        write(d + '/unlock.ini', key.replace('HKLM', 'HKEY_LOCAL_MACHINE') + '\\Other child [1 17]\n')
        expect(0, '', 'regini', 'unlock.ini', cwd=d)
        expect(0, None, 'reg', 'add', key + '\\Other child', '/v', 'x', '/d', '1', '/f')

        write(d + '/bad.ini', 'Software\\Test\n    a = 1\n')
        expect(1, rx('Invalid key'), 'regini', 'bad.ini', cwd=d)
        expect(1, rx('Failed to load from file'), 'regini', 'nothing.ini', cwd=d)
        expect(1, rx('usage: REGINI'), 'regini')
    finally:
        expect(0, None, 'reg', 'delete', key, '/f')
        run('reg', 'delete', r'HKCU\Software\Lsw regini test', '/f')


class FtpServer(threading.Thread):
    """A small FTP server for one directory, whose files are kept in memory."""

    def __init__(self, files, passive=True):
        super().__init__(daemon=True)
        self.files, self.passive, self.commands = files, passive, []
        self.socket = socket.create_server(('127.0.0.1', 0))
        self.port = self.socket.getsockname()[1]
        self.start()

    def run(self):
        while True:
            try:
                control, _ = self.socket.accept()
            except OSError:
                return
            with control:
                try:
                    self.serve(control)
                except OSError:
                    pass

    def stop(self):
        self.socket.shutdown(socket.SHUT_RDWR)
        self.socket.close()

    def serve(self, control):
        lines = control.makefile('r', encoding='utf-8', newline='\r\n')
        listener = address = source = None

        def reply(text):
            control.sendall(text.replace('\n', '\r\n').encode() + b'\r\n')

        def transfer(send=None):
            if listener:
                data, _ = listener.accept()
            else:
                data = socket.create_connection(address)
            reply('150 Opening data connection')
            received = b''
            with data:
                if send is not None:
                    data.sendall(send)
                else:
                    while block := data.recv(65536):
                        received += block
            reply('226 Transfer complete')
            return received

        reply('220-Test server\n220 Ready')
        while line := lines.readline():
            line = line.rstrip('\r\n')
            self.commands.append(line)
            command, _, arg = line.partition(' ')
            if command == 'USER':
                reply('331 Password required')
            elif command == 'PASS':
                reply('230 Logged in' if arg == 'secret' else '530 Login incorrect')
            elif command == 'PASV' and self.passive:
                listener = socket.create_server(('127.0.0.1', 0))
                port = listener.getsockname()[1]
                reply('227 Entering Passive Mode (127,0,0,1,%d,%d)' % (port >> 8, port & 255))
            elif command == 'PORT':
                values = arg.split(',')
                address, listener = ('.'.join(values[:4]), int(values[4]) * 256 + int(values[5])), None
                reply('200 PORT command successful')
            elif command == 'RETR':
                if arg in self.files:
                    transfer(self.files[arg])
                else:
                    reply('550 %s: not found' % arg)
            elif command == 'STOR':
                self.files[arg] = transfer()
            elif command == 'APPE':
                self.files[arg] = self.files.get(arg, b'') + transfer()
            elif command in ('LIST', 'NLST'):
                names = sorted(n for n in self.files if arg in ('', '.') or fnmatch.fnmatch(n, arg))
                transfer(b''.join((b'-rw-r--r-- ' if command == 'LIST' else b'') + n.encode() + b'\r\n' for n in names))
            elif command == 'DELE' and self.files.pop(arg, None) is not None:
                reply('250 Deleted')
            elif command == 'RNFR' and arg in self.files:
                source = arg
                reply('350 Ready')
            elif command == 'RNTO':
                self.files[arg] = self.files.pop(source)
                reply('250 Renamed')
            elif command in ('CWD', 'TYPE', 'XMKD', 'XRMD'):
                reply('200 %s is fine' % command)
            elif command == 'XPWD':
                reply('257 "/" is current directory.')
            elif command == 'QUIT':
                reply('221 Goodbye')
                return
            else:
                reply('502 Not implemented')


def test_ftp(d):
    def read(path):
        with open(path, 'rb') as f:
            return f.read()

    expect(0, rx('^FTP .*-s:filename'), 'ftp', '-?')
    for passive in (True, False):
        server = FtpServer({'one.txt': b'one\r\n', 'two.txt': b'2' * 100000, 'other.bin': bytes(range(256)), '../evil.txt': b'evil'}, passive)
        for name in ('one.txt', 'two.txt', 'local.txt', 'dir.txt', 'evil.txt', 'missing.txt'):
            if os.path.exists(d + '/' + name):
                os.remove(d + '/' + name)
        write(d + '/up.dat', 'up' * 50000)
        write(d + '/more.dat', 'more')
        write(d + '/script.txt', '''open 127.0.0.1 %d
someone
secret
binary
cd My files
dir
ls . dir.txt
get one.txt
get two.txt local.txt
get missing.txt
prompt
mget *.txt
put up.dat
append more.dat up.dat
mput m*.dat
rename up.dat new.dat
delete other.bin
pwd
quote SITE something
nonsense
status
bye
''' % server.port)
        out = expect(0, None, 'ftp', '-s:script.txt', cwd=d)
        for line in ('ftp> open 127.0.0.1 %d' % server.port, 'Connected to 127.0.0.1.', '220-Test server', '220 Ready', '331 Password required', '230 Logged in',
                     '-rw-r--r-- one.txt', '226 Transfer complete', '550 missing.txt: not found', 'Interactive mode Off .', '257 "/" is current directory.',
                     '502 Not implemented', 'Invalid command.', 'Type: binary; Verbose: On ; Bell: Off ; Prompting: Off ; Globbing: On', '221 Goodbye'):
            check(line in out, '%r is missing in %r' % (line, out))
        check('secret' not in out, 'the password is shown')
        check(re.search(r'^ftp: 100000 bytes received in \d+\.\d\dSeconds ', out, re.M), 'no rate in %r' % out)
        check(read(d + '/one.txt') == b'one\r\n' and read(d + '/local.txt') == b'2' * 100000 == read(d + '/two.txt'), 'wrong files')
        check(read(d + '/dir.txt') == b'../evil.txt\r\none.txt\r\nother.bin\r\ntwo.txt\r\n', 'wrong list')
        check(not os.path.exists(d + '/missing.txt'), 'a file that is not on the server was made')
        check(read(d + '/evil.txt') == b'evil' and not os.path.exists(d + '/../evil.txt'), 'a file was written to another directory')
        check(server.files['new.dat'] == b'up' * 50000 + b'more' and server.files['more.dat'] == b'more', 'wrong files on the server')
        check('other.bin' not in server.files and 'up.dat' not in server.files, 'files are left on the server')
        check('TYPE I' in server.commands and 'CWD My files' in server.commands and 'SITE something' in server.commands, 'wrong commands %r' % server.commands)
        check(any(c.startswith('PORT ') for c in server.commands) != passive, 'wrong kind of data connection')
        server.stop()

    # what scripts without -s: do
    server = FtpServer({'a': b'a'})
    out = expect(0, None, 'ftp', '-n', '-v', '-i', stdin=b'open 127.0.0.1 %d\nuser someone wrong\nuser someone secret\nget a b\nquit\n' % server.port, cwd=d)
    check('Login failed.' in out and '230' not in out and read(d + '/b') == b'a', 'wrong output %r' % out)
    server.stop()
    expect(0, rx('Not connected.'), 'ftp', stdin=b'dir\n')
    expect(0, rx('connect :'), 'ftp', '-n', stdin=b'open 127.0.0.1 %d\n' % server.port)
    expect(1, rx('Error opening script file'), 'ftp', '-s:nothing.txt', cwd=d)


def test_nbtstat(d):
    expect(1, rx(r'^NBTSTAT \[ \[-a RemoteName\]'), 'nbtstat', '-x')
    expect(1, rx(r'^NBTSTAT '), 'nbtstat', '-A')
    expect(1, 'Bad IP address 1.2.3\n', 'nbtstat', '-A', '1.2.3')
    if 'No network adapter' in run('nbtstat', '-c')[1]:
        print('nbtstat: there is no network adapter, the rest is skipped')
        return
    expect(0, rx(r'^Node IpAddress: \[[\d.]+\] Scope Id: \[\]\n\n    No names in cache$'), 'nbtstat', '-c')
    expect(0, rx(r'^    No Connections$'), 'nbtstat', '-S')
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        server.bind(('', 137))
    except OSError:
        print('nbtstat: the port 137 can not be used, skipped')
        return
    queries = []

    def answer():
        while True:
            query, address = server.recvfrom(1500)
            if len(query) != 50:
                return
            name = bytes((a - 65) << 4 | b - 65 for a, b in zip(query[13:45:2], query[14:45:2]))
            queries.append((name, query[46:]))
            if query[46:48] == b'\0\x21':
                data = b'\x03' + b'TESTPC         \0\x04\0' + b'TESTGROUP      \0\x84\0' + b'TESTPC         \x20\x0c\0' + bytes(range(1, 7)) + bytes(40)
            elif name == b'TESTPC          ':
                data = b'\0\0' + socket.inet_aton('127.0.0.1')
            else:
                continue
            server.sendto(query[:2] + b'\x84\0\0\0\0\1\0\0\0\0' + query[12:] + b'\0\0\0\0' + struct.pack('!H', len(data)) + data, address)

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    names = ('       Name               Type         Status\n    ---------------------------------------------\n'
             '    TESTPC         <00>  UNIQUE      Registered  \n    TESTGROUP      <00>  GROUP       Registered  \n'
             '    TESTPC         <20>  UNIQUE      Conflict    \n')
    remote = re.escape('           NetBIOS Remote Machine Name Table\n\n' + names + '\n    MAC Address = 01-02-03-04-05-06\n')
    expect(0, rx(remote), 'nbtstat', '-A', '127.0.0.1')
    check((b'*' + bytes(15), b'\0\x21\0\1') in queries, 'wrong query in %r' % queries)
    expect(0, rx(remote), 'nbtstat', '/a', 'testpc')
    check((b'TESTPC          ', b'\0\x20\0\1') in queries, 'wrong query in %r' % queries)
    expect(0, rx(re.escape('                NetBIOS Local Name Table\n\n' + names)), 'nbtstat', '-n')
    expect(0, rx(r'^    Host not found\.$'), 'nbtstat', '-a', 'other.invalid')
    server.sendto(b'end', ('127.0.0.1', 137))
    thread.join(5)
    server.close()
    expect(0, rx(r'^    Host not found\.$'), 'nbtstat', '-A', '127.0.0.1')
    expect(0, rx(r'^    No names in cache$'), 'nbtstat', '-n')


def test_at(d):
    line = '-------------------------------------------------------------------------------\n'
    head = 'Status ID   Day                     Time          Command Line\n' + line
    expect(0, rx(r'^AT \[\\\\computername\] time '), 'at', '/?')
    for args in (['25:00', 'x'], ['10:00'], ['10:00', '/every:X', 'x'], ['/yes'], ['10:0', 'x'], ['13:00p', 'x'], ['5', 'x']):
        expect(1, rx('^The command or its parameters are invalid'), 'at', *args)
    expect(1, rx('^Bad network path'), 'at', '\\\\no-such-computer')
    expect(0, '', 'at', '/delete', '/yes')
    expect(0, 'There are no entries in the list.\n', 'at')

    ids = []

    def add(*args):
        code, out = run('at', *args)
        match = re.fullmatch(r'Added a new job with job ID = (\d+)\n', out)
        check(code == 0 and match, 'at %s returned %d and wrote %r' % (args, code, out))
        ids.append(int(match.group(1)) if match else 0)

    # without another program the system ends, and its services with it
    keeper = subprocess.Popen([lsw, 'waitfor', '/t', '200', 'nothing'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # wait for a minute that has enough seconds left
        if time.localtime().tm_sec > 40:
            time.sleep(61 - time.localtime().tm_sec)
        soon, late = time.localtime(time.time() + 60), time.localtime(time.time() - 120)
        add('%d:%02d' % (soon.tm_hour, soon.tm_min), 'cmd /c echo one>"%s\\one.txt"' % windows(d))
        add('%d:%02d' % (soon.tm_hour, soon.tm_min), '/every:M,T,W,Th,F,S,Su', 'cmd /c echo two>>"%s\\two.txt"' % windows(d))
        add('%d:%02d' % (soon.tm_hour, soon.tm_min), 'no such program.exe')
        add('%d:%02d' % (late.tm_hour, late.tm_min), 'cmd', '/c', 'x y')
        add('\\\\.', '4:05PM', '/interactive', '/every:F,15,monday', 'c:\\x.exe')
        add('0:30', '/next:1,31', 'c:\\x.exe')
        add('12:15a', '/every:', 'c:\\x.exe')
        out = expect(0, None, 'at')
        check(out.startswith(head), 'wrong list %r' % out)
        day = lambda t: 'Today' if t.tm_yday == time.localtime().tm_yday else 'Tomorrow'
        clock = r'\d+:\d\d [AP]M +'
        for n, text in enumerate((day(soon) + ' +' + clock + 'cmd /c echo one>.*', r'Each M T W Th F S Su +' + clock + 'cmd /c echo two>>.*',
                                  day(soon) + ' +' + clock + r'no such program\.exe', r'Tomorrow +' + clock + r'cmd /c "x y"',
                                  r'Each M F 15 +4:05 PM +c:\\x\.exe', r'Next 1 31 +12:30 AM +c:\\x\.exe',
                                  r'Each %d +12:15 AM +c:\\x\.exe' % time.localtime().tm_mday)):
            check(re.search(r'^ +%d   %s$' % (ids[n], text), out, re.M), '%r is missing in %r' % (text, out))
        expect(0, 'Task ID:       %d\nStatus:        OK\nSchedule:      Each M F 15\nTime of day:   4:05 PM\nInteractive:   Yes\nCommand:       c:\\x.exe\n\n' % ids[4],
               'at', str(ids[4]))
        expect(1, 'The AT job ID does not exist.\n', 'at', '9999')

        # the jobs are still there after the service was started again
        expect(0, None, 'net', 'stop', 'schedule')
        expect(0, rx(r'^ +%d   Each M F 15 ' % ids[4]), 'at')
        check(not os.path.exists(d + '/one.txt'), 'the job ran too early')

        while time.time() < time.mktime(soon[:5] + (0,) + soon[6:]) + 4:
            time.sleep(1)
        for name in ('one', 'two'):
            text = wait_for(d + '/%s.txt' % name, name)
            check(text == name + '\n', 'wrong output of a job: %r' % text)
        time.sleep(1)
        out = expect(0, rx(r'^ERROR +%d   ' % ids[2]), 'at')
        check(not re.search(r'^ +%d ' % ids[0], out, re.M), 'a job that is done is still there: %r' % out)
        check(re.search(r'^ +%d   Each M T' % ids[1], out, re.M), 'a job that is not done is not there: %r' % out)

        expect(0, '', 'at', str(ids[1]), '/delete')
        expect(1, 'The AT job ID does not exist.\n', 'at', str(ids[1]), '/delete')
        expect(1, rx(r'\(Y/N\) \[N\]: '), 'at', '/delete', stdin=b'\n')
        expect(0, rx(r'^ +%d   ' % ids[4]), 'at')
        expect(0, rx(r'\(Y/N\) \[N\]: '), 'at', '/delete', stdin=b'y\n')
        expect(0, 'There are no entries in the list.\n', 'at')
    finally:
        keeper.terminate()
        run('at', '/delete', '/yes')


def test_volume_tools(d):
    """defrag, recover, ktmutil, wbadmin and the boot tools change nothing and don't claim that they did."""
    expect(0, rx(r'^c:: There is nothing to optimize\.$'), 'defrag', 'c:', '/u', '/v')
    expect(0, rx(r'^C:: There is nothing to analyze\.$'), 'defrag', '/c', '/a')
    code, text = run('defrag', '/e', 'c:')
    check(code == 0 and 'C:' not in text, 'defrag /e c: → %d %r' % (code, text))
    expect(0, rx('nothing to optimize'), 'defrag', 'c:', '/m', '4', '/h')
    expect(1, rx('was not found'), 'defrag', 'q:')
    expect(1, rx('was not found'), 'defrag', windows(d))
    expect(1, rx('Syntax:'), 'defrag')
    expect(1, rx('Invalid command line parameter: /y'), 'defrag', 'c:', '/y')
    expect(0, rx('Syntax:'), 'defrag', '/?')

    data = bytes(range(256)) * 9000 + b'end'
    path = os.path.join(d, 'recover.bin')
    write(path, data)
    expect(0, '%d of %d bytes recovered.\n' % (len(data), len(data)), 'recover', windows(path))
    check(open(path, 'rb').read() == data, 'recover changed the file')
    write(os.path.join(d, 'empty.bin'), b'')
    expect(0, '0 of 0 bytes recovered.\n', 'recover', 'empty.bin', cwd=d)
    expect(1, None, 'recover', 'missing.bin', cwd=d)
    expect(1, rx('Wildcards'), 'recover', '*.bin', cwd=d)
    expect(1, rx('^RECOVER'), 'recover')

    expect(0, rx('no transactions'), 'ktmutil', 'list', 'transactions')
    expect(0, rx('no transaction managers'), 'ktmutil', 'list', 'tms')
    expect(1, rx('none to force'), 'ktmutil', 'force', 'commit', '{311a9209-03f4-11dc-918f-00188b8f707b}')
    expect(1, rx('^ktmutil list tms'), 'ktmutil', 'other')
    expect(0, rx('No backup or recovery'), 'wbadmin', 'get', 'status')
    expect(1, rx('No backup was found'), 'wbadmin', 'get', 'versions')
    expect(1, rx('Nothing was done'), 'wbadmin', 'start', 'backup', '-backupTarget:d:', '-include:c:', '-quiet')
    expect(1, rx(r'no BOOT\.INI'), 'bootcfg', '/query')
    expect(0, rx('BOOTCFG /parameter'), 'bootcfg', '/?')
    expect(1, rx('nothing was changed'), 'bcdboot', 'C:\\windows')


def test_remote_tools(d):
    """finger asks a server; winrs, winrm, wecutil and setspn say what this system doesn't have."""
    requests = []

    def serve(sock):
        for _ in range(3):
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            with conn:
                line = b''
                while not line.endswith(b'\n'):
                    part = conn.recv(100)
                    if not part:
                        break
                    line += part
                requests.append(line)
                conn.sendall(b'Login: alice\nShell: \x1b[31m/bin/sh\r\n')

    try:
        sock = socket.create_server(('127.0.0.1', 79))
    except OSError as error:
        print('  finger server: %s, skipped' % error)
    else:
        thread = threading.Thread(target=serve, args=(sock,), daemon=True)
        thread.start()
        expect(0, '\n[127.0.0.1]\nLogin: alice\nShell: .[31m/bin/sh\n', 'finger', 'alice@127.0.0.1')
        expect(0, rx('^Login: alice'), 'finger', '-l', '@127.0.0.1', 'bob@127.0.0.1')
        thread.join(10)
        sock.close()
        check(requests == [b'alice\r\n', b'/W \r\n', b'/W bob\r\n'], 'finger sent %r' % requests)
        expect(1, rx('connect::'), 'finger', 'alice@127.0.0.1')
    expect(1, rx('no finger service on this computer'), 'finger', 'alice')
    expect(1, rx(r'^FINGER \[-l\]'), 'finger')

    expect(1, rx("The command wasn't run"), 'winrs', '-r:other', 'ipconfig')
    expect(1, rx("isn't available"), 'winrm', 'quickconfig', '-q')
    expect(0, rx('^winrm OPERATION'), 'winrm', '-?')
    expect(0, '', 'wecutil', 'es')
    expect(1060 & 0xff, rx("isn't available"), 'wecutil', 'qc', '/q')
    expect(1, rx('1355'), 'setspn', '-L', 'server')
    expect(1, rx('^Usage: setspn'), 'setspn')


def test_sdbinst(d):
    """Databases of compatibility fixes are registered and can be removed by file, GUID and name."""
    def tag(kind, data, sized=True):
        return struct.pack('<H', kind) + (struct.pack('<I', len(data)) if sized else b'') + data + b'\0' * (len(data) & 1)

    guid = '{5a5b1c4e-1d2f-4a3b-8c9d-0123456789ab}'
    item = tag(0x8801, 'Other'.encode('utf-16le') + b'\0\0')
    name = tag(0x8801, 'Lsw test fixes'.encode('utf-16le') + b'\0\0')
    database = tag(0x5001, struct.pack('<Q', 1), False) + tag(0x6001, struct.pack('<I', 6 + len(item)), False) + \
        tag(0x4023, struct.pack('<I', 1), False) + tag(0x9007, uuid.UUID(guid).bytes_le)
    data = struct.pack('<II4s', 2, 1, b'sdbf') + tag(0x7802, b'') + tag(0x7001, database) + tag(0x7801, item + name)
    write(os.path.join(d, 'fixes.sdb'), data)
    write(os.path.join(d, 'broken.sdb'), data[:40])
    write(os.path.join(d, 'text.sdb'), b'not a database, but long enough')
    key = 'HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\AppCompatFlags\\InstalledSDB\\' + guid
    uninstall = 'HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\%s.sdb' % guid

    expect(1, rx('^Usage: sdbinst'), 'sdbinst')
    expect(0, rx('^Usage: sdbinst'), 'sdbinst', '-?')
    for file in ('broken.sdb', 'text.sdb'):
        expect(1, rx("isn't a database"), 'sdbinst', '-q', file, cwd=d)
    expect(1, rx('Unable to open'), 'sdbinst', '-q', 'missing.sdb', cwd=d)
    expect(1, rx("isn't installed"), 'sdbinst', '-u', 'fixes.sdb', cwd=d)

    expect(0, rx(r"^Installation of Lsw test fixes complete\. The fixes of databases aren't applied"), 'sdbinst', 'fixes.sdb', cwd=d)
    expect(0, rx(r'DatabasePath +REG_SZ +C:\\windows\\AppPatch\\Custom\\%s\.sdb' % re.escape(guid)), 'reg', 'query', key)
    expect(0, rx(r'DisplayName +REG_SZ +Lsw test fixes'), 'reg', 'query', uninstall)
    expect(0, rx(r'^Uninstall of Lsw test fixes complete'), 'sdbinst', '-u', 'C:\\windows\\AppPatch\\Custom\\%s.sdb' % guid)
    expect(1, None, 'reg', 'query', key)
    expect(1, None, 'reg', 'query', uninstall)
    expect(0, '', 'sdbinst', '/q', 'fixes.sdb', cwd=d)
    expect(0, '', 'sdbinst', '-q', '-u', '-g', guid)
    expect(1, rx("isn't installed"), 'sdbinst', '-q', '-u', '-g', guid)
    expect(0, '', 'sdbinst', '-q', '-p', 'fixes.sdb', cwd=d)
    expect(0, rx('^Uninstall of Lsw test fixes'), 'sdbinst', '-u', '-n', 'LSW test fixes')
    expect(1, rx("isn't installed"), 'sdbinst', '-u', '-n', 'LSW test fixes')


def test_nltest(d):
    """There is no domain."""
    expect(1, rx('^Getting DC name failed: Status = 1355 0x54b ERROR_NO_SUCH_DOMAIN$'), 'nltest', '/dsgetdc:example.com')
    expect(1, rx('ERROR_NO_SUCH_DOMAIN'), 'nltest', '/server:%s' % run('hostname')[1].strip(), '/sc_query:example')
    expect(1, rx("can't be asked"), 'nltest', '/server:other', '/query')
    expect(1, rx('^Usage: nltest'), 'nltest', '/bogus')
    expect(0, rx('^Usage: nltest'), 'nltest', '/?')


def test_perf(d):
    """typeperf, logman, lodctr, unlodctr"""
    processor = r'\Processor(_Total)\% Processor Time'
    ok = r'\n\nExiting, please wait\.\.\.\nThe command completed successfully\.\n'
    stamp = r'"\d\d/\d\d/\d{4} \d\d:\d\d:\d\d\.\d{3}"'
    text = expect(0, rx(r'\A\n"\(PDH-CSV 4\.0\)","\\\\[^\\]+\\Processor\(_Total\)\\% Processor Time"\n(' + stamp +
                              r',"\d+\.\d{6}"\n){2}\nExiting, please wait\.\.\.\nThe command completed successfully\.\n\Z', 0),
                        'typeperf', processor, '-sc', '2')
    values = [float(v) for v in re.findall(r',"(\d+\.\d+)"\n', text)]
    check(all(0 <= v <= 100 for v in values), values)
    # what batch files do with it
    batch(0, rx(r'^load \d+\.\d+$'), d, '@echo off\r\nfor /f "skip=2 tokens=2 delims=," %%a in (\'typeperf "\\Processor(_Total)\\%% '
          'Processor Time" -sc 1\') do @echo load %%~a\r\n')
    # names with spaces without quotes, several counters, files
    write(d + '/counters.txt', b'; comment\r\n\\Memory\\Available MBytes\r\n"\\System\\Processes"\r\n')
    expect(0, rx(r'\A\nExiting', 0), 'typeperf', '-cf', 'counters.txt', r'\System\System', 'Up', 'Time', '-sc', '1', '-f', 'TSV',
           '-o', 'out.tsv', cwd=d)
    lines = open(d + '/out.tsv').read().splitlines()
    check(len(lines) == 2 and re.match(r'"\(PDH-TSV 4\.0\) \(.*\)\(-?\d+\)"\t"\\\\[^\\]+\\Memory\\Available MBytes"\t'
                                       r'"\\\\[^\\]+\\System\\Processes"\t"\\\\[^\\]+\\System\\System Up Time"$', lines[0]), lines)
    check(re.match(stamp + r'(\t"\d+\.\d{6}"){3}$', lines[-1]), lines)
    check(float(lines[-1].split('\t')[2].strip('"')) >= 3, lines)
    expect(1, rx('already exists'), 'typeperf', processor, '-sc', '1', '-o', 'out.tsv', cwd=d, stdin=b'n\r\n')
    expect(0, rx('completed successfully'), 'typeperf', processor, '-sc', '1', '-o', 'out.tsv', '-y', cwd=d)
    # wildcards become the instances of now
    expect(0, rx(r'Processor\(0\)\\% Idle Time".*Processor\(_Total\)\\% Idle Time"'), 'typeperf', r'\Processor(*)\% Idle Time',
                        '-sc', '1')
    # lists
    expect(0, rx(r'\A\\Processor\(\*\)\\% Processor Time\n(\\Processor\(\*\)\\.+\n)+\nThe command completed successfully\.\n\Z', 0),
           'typeperf', '-q', 'Processor')
    expect(0, rx(r'^\\Processor\(0\)\\% User Time\n(.*\n)*\\Processor\(_Total\)\\% User Time$'), 'typeperf', '-qx', 'Processor')
    expect(0, rx(r'^\\Memory\\Available Bytes$(.*\n)*\\Process\(\*\)\\% Processor Time$|^\\Process\(\*\)\\% Processor Time$(.*\n)*'
                 r'\\Memory\\Available Bytes$'), 'typeperf', '-q')
    # mistakes
    expect(1, rx(r'^Error: No valid counters\.$'), 'typeperf', r'\Nothing\Counter', '-sc', '1')
    expect(1, rx('performance object .Nothing. wasn.t found'), 'typeperf', '-q', 'Nothing')
    expect(1, rx('No counters were given'), 'typeperf')
    expect(1, rx("Invalid value '0'"), 'typeperf', processor, '-sc', '0')
    expect(1, rx("BIN"), 'typeperf', processor, '-f', 'BIN')

    # nothing collects
    expect(0, rx('Data Collector Set.*\n-+\n\nThe command completed'), 'logman', 'query')
    expect(0, rx('The command completed'), 'logman', 'query', '-ets')
    expect(2, rx(r'^Data Collector Set was not found\.$'), 'logman', 'stop', 'lswtest', '-ets')
    expect(1, rx("doesn't have a service"), 'logman', 'create', 'counter', 'lswtest', '-c', processor)
    expect(1, rx('Invalid command'), 'logman', 'nothing')

    # names of other providers
    service = r'HKLM\System\CurrentControlSet\Services\lswperf'
    perflib = r'HKLM\Software\Microsoft\Windows NT\CurrentVersion\Perflib'
    write(d + '/symbols.h', b'#ifndef X\r\n#define X\r\n#define  LSW_OBJECT 0 // first\r\n#define\tLSW_COUNTER\t2\r\n#define LSW_OTHER (4)\r\n#endif\r\n')
    ini = ('[info]\r\ndrivername=lswperf\r\nsymbolfile=symbols.h\r\n[languages]\r\n009=English\r\n[objects]\r\nLSW_OBJECT_009_NAME=x\r\n'
           '[text]\r\nLSW_OBJECT_009_NAME=LSW Object\r\nLSW_OBJECT_009_HELP=An object.\r\nLSW_COUNTER_009_NAME=LSW Counter\r\n'
           'LSW_COUNTER_009_HELP=A counter.\r\nLSW_OTHER_009_NAME=LSW Other\r\n')
    write(d + '/lsw perf.ini', b'\xff\xfe' + ini.encode('utf-16le'))
    run('unlodctr', 'lswperf')
    expect(0, rx("doesn't have a key 'Performance'.*\n(.*\n)*.*weren't installed, error code 2: "), 'lodctr', 'lsw perf.ini', cwd=d)
    expect(0, None, 'reg', 'add', service + r'\Performance', '/f')
    expect(0, '', 'lodctr', 'lsw perf.ini', cwd=d)
    text = expect(0, rx(r'Object List +REG_SZ +\d+$'), 'reg', 'query', service + r'\Performance')
    first = int(re.search('Object List.* (\\d+)', text).group(1))
    for name, value in ('First Counter', first), ('Last Counter', first + 4), ('First Help', first + 1), ('Last Help', first + 5):
        check(re.search(r'%s +REG_DWORD +0x%x$' % (name, value), text, re.M), (name, value, text))
    expect(0, rx(r'Added Counter.*%d\\0LSW Object\\0%d\\0LSW Counter\\0%d\\0LSW Other' % (first, first + 2, first + 4)), 'reg', 'query', perflib)
    expect(0, rx(r'%d\\0LSW Object\\0%d\\0LSW Counter' % (first, first + 2)), 'reg', 'query', perflib + r'\009', '/v', 'Counter')
    expect(0, rx(r'%d\\0An object\.\\0%d\\0A counter\.' % (first + 1, first + 3)), 'reg', 'query', perflib + r'\009', '/v', 'Help')
    expect(0, rx("installed already"), 'lodctr', 'lsw perf.ini', cwd=d)
    expect(0, rx('^Removing .* lswperf'), 'unlodctr', 'lswperf')
    text = expect(0, None, 'reg', 'query', perflib)
    check('LSW' not in text, text)
    text = expect(0, None, 'reg', 'query', service + r'\Performance')
    check('Counter' not in text and 'Help' not in text, text)
    expect(0, rx("aren't installed"), 'unlodctr', 'lswperf')
    expect(0, rx("can't be opened"), 'lodctr', 'nothing.ini', cwd=d)
    expect(0, rx('nothing to rebuild'), 'lodctr', '/r')
    expect(0, rx("aren't supported"), 'lodctr', '/m:x.man')
    expect(1, rx('Invalid option'), 'lodctr', '/x')
    expect(0, None, 'reg', 'delete', service, '/f')


def test_wmievents(d):
    """Event queries of WMI, changes of its objects and the classes of the event log"""
    def script(name, code, want, flags=0):
        write(f'{d}/{name}.vbs', code)
        return expect(0, rx(want, flags), 'cscript', '//nologo', f'{windows(d)}\\{name}.vbs')

    script('evsource', '''
        Set wmi = GetObject("winmgmts:\\\\.\\root\\cimv2")
        Set sh = CreateObject("WScript.Shell")
        Set ev = wmi.ExecNotificationQuery("SELECT * FROM __InstanceCreationEvent WITHIN 1 WHERE " & _
                                           "TargetInstance ISA 'Win32_Process' AND TargetInstance.Name = 'waitfor.exe'")
        sh.Run "waitfor /t 3 evtest", 0, False
        Set o = ev.NextEvent(20000)
        id = o.TargetInstance.ProcessId
        WScript.Echo o.Path_.Class, o.TargetInstance.Path_.Class, o.TargetInstance.Name, id > 0
        WScript.Echo o.Properties_("TargetInstance").Value.Name, o.TargetInstance.Path_.Keys("Handle") = CStr(id)
        Set gone = wmi.ExecNotificationQuery("SELECT * FROM __InstanceDeletionEvent WITHIN 0.5 WHERE " & _
                                             "TargetInstance ISA 'Win32_Process' AND TargetInstance.ProcessId = " & id)
        Set o = gone.NextEvent(20000)
        WScript.Echo o.Path_.Class, o.TargetInstance.Name
        On Error Resume Next
        gone.NextEvent 100
        WScript.Echo Hex(Err.Number) : Err.Clear
        wmi.ExecNotificationQuery "SELECT * FROM __InstanceCreationEvent WHERE TargetInstance ISA 'Win32_Process'"
        WScript.Echo Hex(Err.Number) : Err.Clear
        wmi.ExecQuery("SELECT * FROM Win32_Process WITHIN 1").Count
        WScript.Echo Err.Number <> 0
        On Error Goto 0
        Set tr = wmi.ExecNotificationQuery("SELECT * FROM Win32_ProcessStartTrace WHERE ProcessName = 'waitfor.exe'")
        sh.Run "waitfor /t 1 evtest2", 0, False
        Set o = tr.NextEvent(20000)
        WScript.Echo o.Path_.Class, LCase(o.ProcessName), o.ProcessID > 0
        ''', r'__InstanceCreationEvent Win32_Process waitfor\.exe -1\nwaitfor\.exe -1\n'
             r'__InstanceDeletionEvent waitfor\.exe\n80043001\n80042002\n-1\nWin32_ProcessStartTrace waitfor\.exe -1\n')

    script('evregistry', '''
        Set wmi = GetObject("winmgmts:\\\\.\\root\\default")
        Set sh = CreateObject("WScript.Shell")
        sh.RegWrite "HKLM\\Software\\LswEv\\a", 1, "REG_DWORD"
        Set ev = wmi.ExecNotificationQuery("SELECT * FROM RegistryValueChangeEvent WHERE Hive = 'HKEY_LOCAL_MACHINE' " & _
                                           "AND KeyPath = 'Software\\\\LswEv' AND ValueName = 'a'")
        sh.RegWrite "HKLM\\Software\\LswEv\\a", 2, "REG_DWORD"
        Set o = ev.NextEvent(20000)
        WScript.Echo o.Path_.Class, o.Hive, o.KeyPath, o.ValueName
        sh.RegDelete "HKLM\\Software\\LswEv\\"
        ''', r'RegistryValueChangeEvent HKEY_LOCAL_MACHINE Software\\LswEv a\n')

    script('evsink', '''
        Dim done, got
        Set wmi = GetObject("winmgmts:\\\\.\\root\\cimv2")
        Set sh = CreateObject("WScript.Shell")
        key = "HKLM\\System\\CurrentControlSet\\Control\\Session Manager\\Environment\\EVTEST"
        On Error Resume Next
        sh.RegDelete key
        On Error Goto 0
        Set sink = WScript.CreateObject("WbemScripting.SWbemSink", "Sink_")
        Set ctx = CreateObject("WbemScripting.SWbemNamedValueSet")
        ctx.Add "which", "ctx1"
        wmi.ExecNotificationQueryAsync sink, "SELECT * FROM __InstanceCreationEvent WITHIN 1 WHERE " & _
                                             "TargetInstance ISA 'Win32_Environment'", , , , ctx
        Set v = wmi.Get("Win32_Environment").SpawnInstance_
        v.Name = "EVTEST" : v.UserName = "<SYSTEM>" : v.VariableValue = "%SystemRoot%\\x"
        Set p = v.Put_
        WScript.Echo p.Class, p.RelPath, p.Keys.Count, p.IsClass
        Do Until got : WScript.Sleep 50 : Loop
        sink.Cancel
        Do Until done : WScript.Sleep 50 : Loop
        WScript.Echo LCase(sh.RegRead(key))
        Set v = wmi.Get(p.RelPath)
        v.VariableValue = "changed" : v.Put_
        WScript.Echo sh.RegRead(key)
        v.Delete_
        WScript.Echo wmi.ExecQuery("SELECT * FROM Win32_Environment WHERE Name = 'EVTEST'").Count
        done = False
        wmi.ExecQueryAsync sink, "SELECT * FROM Win32_OperatingSystem"
        Do Until done : WScript.Sleep 50 : Loop
        done = False
        wmi.InstancesOfAsync sink, "Win32_ComputerSystem"
        Do Until done : WScript.Sleep 50 : Loop
        On Error Resume Next
        wmi.Get("Win32_Process").SpawnInstance_.Put_
        WScript.Echo Hex(Err.Number)
        Sub Sink_OnObjectReady(o, c)
          If o.Path_.Class = "__InstanceCreationEvent" Then
            got = True : WScript.Echo "ready", o.TargetInstance.Name, c("which").Value
          Else
            WScript.Echo "ready", o.Path_.Class
          End If
        End Sub
        Sub Sink_OnCompleted(hr, e, c)
          done = True : WScript.Echo "completed", Hex(hr)
        End Sub
        ''', r'Win32_Environment Win32_Environment\.Name="EVTEST",UserName="<SYSTEM>" 2 0\nready EVTEST ctx1\n'
             r'completed 80041032\nc:\\windows\\x\nchanged\n0\nready Win32_OperatingSystem\ncompleted 0\n'
             r'ready Win32_ComputerSystem\ncompleted 0\n80041024\n')

    script('evlog', '''
        Set wmi = GetObject("winmgmts:{impersonationLevel=impersonate,(Security)}!\\\\.\\root\\cimv2")
        Set sh = CreateObject("WScript.Shell")
        Set ev = wmi.ExecNotificationQuery("SELECT * FROM __InstanceCreationEvent WHERE TargetInstance ISA 'Win32_NTLogEvent'")
        sh.LogEvent 2, "disk is nearly full"
        Set o = ev.NextEvent(20000).TargetInstance
        WScript.Echo o.Logfile, o.SourceName, o.EventCode, o.Type, o.EventType, Split(o.Message, vbCr)(0)
        For Each e In wmi.ExecQuery("SELECT * FROM Win32_NTLogEvent WHERE Logfile = 'Application' AND RecordNumber = " & o.RecordNumber)
          WScript.Echo e.InsertionStrings(0), Len(e.TimeGenerated), IsNull(e.CategoryString), IsNull(e.Data)
        Next
        Set fso = CreateObject("Scripting.FileSystemObject")
        If fso.FileExists("c:\\evbak.evt") Then fso.DeleteFile "c:\\evbak.evt" ' of a run that failed
        For Each f In wmi.ExecQuery("SELECT * FROM Win32_NTEventlogFile WHERE LogfileName = 'Application'")
          WScript.Echo f.FileName, f.Extension, f.NumberOfRecords > 0, f.FileSize > 0
          WScript.Echo f.BackupEventlog("c:\\evbak.evt"), f.BackupEventlog("c:\\evbak.evt")
          size = f.MaxFileSize : days = f.OverwriteOutDated
          f.MaxFileSize = 2097152 : f.OverwriteOutDated = 7 : f.Put_
        Next
        For Each f In wmi.ExecQuery("SELECT * FROM Win32_NTEventlogFile WHERE LogfileName = 'Application'")
          WScript.Echo f.MaxFileSize, f.OverwriteOutDated, f.OverWritePolicy
          f.MaxFileSize = size : f.OverwriteOutDated = days : f.Put_
        Next
        fso.DeleteFile "c:\\evbak.evt"
        ''', r'Application WSH 2 Warning 2 disk is nearly full\ndisk is nearly full 25 -1 -1\n'
             r'Application evtx -1 -1\n0 183\n2097152 7 OutDated\n')


def test_diskpart(d):
    """The disks are shown, and everything that would change one is refused, unless it's the disk of an image file"""
    def script(code, want, *lines):
        write(f'{d}/dp.txt', '\r\n'.join(lines) + '\r\n')
        return expect(code, rx(want, re.S), 'diskpart', '/s', windows(d) + '\\dp.txt')

    text = script(0, r'\n  Disk ###  Status +Size +Free +Dyn  Gpt\n.*\n  Disk 0    Online   .*\n\* Volume \d+ +C .*Boot',
                  'rem comment', 'list disk', 'list volume', 'select volume c', 'list volume')
    script(0, r'Disk 0 is now the selected disk\..*Disk ID: .*Status : Online.*'
              r'Partition ###  Type +Size +Offset\n', 'select disk 0', 'detail disk', 'sel dis 0 noerr', 'list partition')
    script(0, r'Read-only +: No.*Volume Capacity .*Volume Free Space .*Current File System\n.*Allocation Unit Size : \d+\n',
           'select volume=C', 'detail volume', 'filesystems')
    for command in ('clean', 'clean all', 'create partition primary', 'delete partition override', 'convert gpt', 'active',
                    'format fs=ntfs quick', 'offline disk', 'uniqueid disk id=12345678', 'attributes disk clear readonly',
                    'attributes disk set readonly', 'inactive', 'remove letter=C', 'remove letter=Z', 'assign letter=Q'):
        text = script(4, r'(belong to Linux|programs run from it|does not have this drive letter)',
                      'select volume c', command, 'list disk')
        check('Disk ###' not in text, '%s: the script went on' % command)
    script(0, r'belong to Linux.*Disk ###', 'select disk 0', 'clean noerr', 'list disk')
    script(4, r'There is no disk 99\.', 'select disk 99')
    script(4, r'No disk is selected\.', 'list partition')
    script(5, r'LIST +- ', 'nonsense', 'list disk')
    script(5, r'not valid', 'list nonsense')
    script(0, r'^((?!Disk ###).)*$', 'exit', 'list disk')

    # virtual disks
    image = windows(d) + '\\a disk.vhdx'
    text = script(0, r'none.*\* VDisk 0 +Added +VHDX .*was attached\..*State +: Attached\n.*Virtual size +: +96 MB.*Associated disk: Disk \d+\n'
                     r'.*Partition 1    System +40 MB +1024 KB\n  Partition 2    Reserved +8 MB +41 MB\n\* Partition 3    Primary +46 MB +49 MB\n'
                     r'.*  Volume \d+ +SYSTEM +FAT32 .*\n\* Volume \d+ +Q   My files     NTFS .*was detached',
                  f'create vdisk file="{image}" maximum=96 type=expandable', 'detail vdisk', 'list vdisk', 'attach vdisk', 'detail vdisk',
                  'convert gpt', 'create partition efi size=40', 'format fs=fat32 quick label=SYSTEM', 'create partition msr size=8',
                  'create partition primary', 'format fs=ntfs quick label="My files"', 'assign letter=Q', 'list partition', 'list volume',
                  'detach vdisk')
    script(0, r'My files.*was deleted.*Partition 1    System[^\n]*\n  Partition 2    Reserved[^\n]*\n\n.*was cleaned.*was converted.*'
              r'\* Partition 1    Primary +20 MB.*Active: Yes.*  D   +RAW +Partition +20 MB  Healthy .*Active: No.*Offset in Bytes: 52428800\n.*exFAT .*was detached',
           f'select vdisk file="{image}"', 'attach vdisk', 'list volume', 'select partition 3', 'delete partition', 'list partition',
           'select partition 1', 'delete partition noerr', 'clean', 'convert mbr', 'create partition primary size=20', 'list partition',
           'active', 'detail partition', 'inactive', 'detail partition', 'create partition primary offset=51200', 'format fs=exfat quick',
           'detail partition', 'offline disk', 'online disk', 'attributes disk set readonly', 'attributes disk clear readonly',
           'detach vdisk')
    child = windows(d) + '\\child.vhdx'
    script(0, r'differencing.*Is Child +: Yes\nParent Filename: .*a disk\.vhdx\n.*was merged.*made smaller.*Virtual size +: +200 MB',
           f'create vdisk file="{child}" parent="{image}"', 'detail vdisk', 'merge vdisk depth=1', f'select vdisk file="{image}"',
           'compact vdisk', 'expand vdisk maximum=200', 'detail vdisk')
    # an attached disk stays for as long as the prefix runs, which without a program is only a few seconds
    keeper = subprocess.Popen([lsw, 'waitfor', '/t', '600', 'nothing'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        script(4, r'protected', f'select vdisk file="{image}"', 'attach vdisk', 'clean', 'convert gpt', 'create partition efi',
               'delete partition', 'list disk')
        script(0, r'was detached', f'select vdisk file="{image}"', 'detach vdisk')
    finally:
        keeper.terminate()
        keeper.wait()
    script(4, r'No virtual disk is selected', 'attach vdisk')
    script(5, r'not valid', f'create vdisk file="{image}"')
    script(4, r'^((?!was created).)*$', f'create vdisk file="{image}" maximum=10')

    expect(3, rx('cannot be opened'), 'diskpart', '/s', 'missing.txt')
    expect(2, rx('DISKPART'), 'diskpart', '/nonsense')
    expect(0, rx(r'DISKPART> .*Disk ###.*DISKPART> .*Leaving DiskPart', re.S), 'diskpart', stdin=b'list disk\r\nexit\r\n')


def test_mode(d):
    """The size and the code page of a console; serial ports are left alone here"""
    write(f'{d}/m.bat', '@echo off\r\ncd /d %~dp0\r\n' + ''.join(f'mode {args}>nul\r\necho {args} %errorlevel%>>out\r\nmode con | find "s:">>out\r\n' for args in
          ('80,25', 'con cols=90,lines=30', 'con:cols=100 lines=40', 'co80,50', 'con: 70,20')) +
          'mode con cp select=850>nul\r\nmode con cp | find "page">>out\r\nmode con cols=0 >nul || echo no>>out\r\n'
          'mode con cols=80;lines=2 >nul || echo no>>out\r\n')
    typed([], 'cmd', '/c', windows(d) + '\\m.bat')
    text = open(f'{d}/out', newline='').read().replace('\r\n', '\n')
    want = ''.join(f'{args} 0\n    Lines:          {lines}\n    Columns:        {cols}\n' for args, cols, lines in
                   (('80,25', 80, 25), ('con cols=90,lines=30', 90, 30), ('con:cols=100 lines=40', 100, 40), ('co80,50', 80, 50),
                    ('con: 70,20', 70, 20)))
    check(text == want + '    Code page:      850\nno\nno\n', 'mode wrote %r' % text)
    expect(1, rx('cannot be rerouted'), 'mode', 'lpt1:=com1:')
    expect(0, rx('is not being rerouted'), 'mode', 'lpt1', '/status')
    expect(1, rx('Illegal device name - nonsense'), 'mode', 'nonsense')


PS_SCRIPT = r'''<# what setup scripts
   look like #>
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Name,
    [int]$Count = 1,
    [switch]$Loud
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. "$PSScriptRoot\lib.ps1"
$script:total = 0
function Add-Total([int]$n) {
    $script:total += $n
}
foreach ($i in 1..$Count) {
    Add-Total $i   # a comment
}
$text = "Hello $Name ($total)"
if ($Loud) { $text = $text.ToUpper() }
Write-Host $text
$here = @"
two
lines $(Get-Name $Name)
"@
$here
& "$PSScriptRoot\child.ps1" 5
"child $LASTEXITCODE in $(Split-Path -Leaf $PSCommandPath)"
exit 3
'''


def test_discs(d):
    """Images of discs and what is there without a recorder (IMAPI2FS and IMAPI2)"""
    os.makedirs(d + '/tree/Sub directory/empty')
    write(d + '/tree/Read me first.txt', b'hello')
    write(d + '/tree/Sub directory/data.bin', bytes(range(256)) * 20)
    write(d + '/boot.img', b'boot' * 512)
    write(d + '/image.vbs', '''
        dir = "%s"
        Function File(name)
            Set File = CreateObject("ADODB.Stream")
            File.Type = 1
            File.Open
            File.LoadFromFile dir & "\\" & name
        End Function
        Sub Failed(what)
            WScript.Echo what, Hex(Err.Number), Err.Description
            Err.Clear
        End Sub

        Set image = CreateObject("IMAPI2FS.MsftFileSystemImage")
        WScript.Echo TypeName(image), image.FileSystemsToCreate, image.FreeMediaBlocks, Hex(image.UDFRevision)
        image.ChooseImageDefaultsForMediaType 13
        WScript.Echo image.FileSystemsToCreate, image.FreeMediaBlocks, UBound(image.UDFRevisionsSupported)
        image.VolumeName = "My disc"
        WScript.Echo image.VolumeName, image.VolumeNameISO9660, image.VolumeNameJoliet, image.VolumeNameUDF

        ' files and directories
        Set root = image.Root
        root.AddTree dir & "\\tree", False
        root.AddDirectory "Sub directory\\new"
        root.AddFile "Sub directory\\new\\copy of boot.img", File("boot.img")
        root.AddTree dir & "\\boot.img", False
        WScript.Echo root.Count, image.FileCount, image.DirectoryCount, image.ChangePoint
        For Each path In root: WScript.Echo path: Next
        Set item = root.Item("sub directory\\DATA.BIN")
        WScript.Echo item.Name, item.FullPath, item.DataSize32BitLow, item.FileSystemPath(1), item.IsHidden, Year(item.LastModifiedTime) >= 2024
        WScript.Echo image.Exists("\\Sub directory"), image.Exists("\\Sub directory\\data.bin"), image.Exists("\\data.bin")
        On Error Resume Next
        root.AddDirectory "Sub directory": Failed "directory"
        root.Remove "Sub directory": Failed "remove"
        root.AddFile "a\\b", File("boot.img"): Failed "file"
        image.UDFRevision = 5: Failed "revision"
        image.VolumeName = String(40, "x"): Failed "name"
        On Error Goto 0
        point = image.ChangePoint
        root.RemoveTree "Sub directory"
        WScript.Echo root.Count, image.FileCount, image.ChangePoint - point
        image.RollbackToChangePoint point
        WScript.Echo root.Count, image.FileCount, image.ChangePoint - point

        ' an image that computers can be started from
        Set boot = CreateObject("IMAPI2FS.BootOptions")
        boot.AssignBootImage File("boot.img")
        boot.Manufacturer = "LSW"
        image.BootImageOptions = boot
        WScript.Echo image.BootImageOptions.Manufacturer, image.BootImageOptions.ImageSize, UBound(image.BootImageOptionsArray)
        Set manager = CreateObject("IMAPI2FS.MsftIsoImageManager")
        For Each systems In Array(1, 3, 7, 4)
            image.FileSystemsToCreate = systems
            Set result = image.CreateResultImage()
            manager.SetStream result.ImageStream
            manager.Validate
            Set items = result.ProgressItems
            last = -1
            sorted = True
            For Each item In items
                If CLng(item.FirstBlock) <= last Or CLng(item.LastBlock) - CLng(item.FirstBlock) + 1 <> CLng(item.BlockCount) Then sorted = False
                last = CLng(item.LastBlock)
            Next
            blocks = 0
            For Each range In result.ModifiedBlocks.BlockRanges
                blocks = blocks + range.EndLba - range.StartLba + 1
            Next
            Set item = items.ProgressItemFromDescription("\\Sub directory\\data.bin")
            WScript.Echo systems, result.BlockSize, result.TotalBlocks > 20, items.Count >= 4, sorted, last < result.TotalBlocks, _
                         blocks <= result.TotalBlocks, item.BlockCount, items.ProgressItemFromBlock(item.LastBlock).Description
        Next

        ' no recorder
        Set master = CreateObject("IMAPI2.MsftDiscMaster2")
        n = 0
        For Each id In master: n = n + 1: Next
        WScript.Echo master.Count - n, master.Count > 0 Or Not master.IsSupportedEnvironment
        Set format = CreateObject("IMAPI2.MsftDiscFormat2Data")
        format.ClientName = "test"
        WScript.Echo format.ClientName, UBound(format.SupportedMediaTypes) > 5
        On Error Resume Next
        format.Write result.ImageStream: Failed "write"
        x = master.Item(master.Count): Failed "item"
        For Each name In Array("MsftDiscRecorder2", "MsftDiscFormat2Erase", "MsftDiscFormat2TrackAtOnce", "MsftDiscFormat2RawCD", "MsftWriteEngine2")
            Set x = CreateObject("IMAPI2." & name)
            If Err Then Failed name
        Next
    ''' % windows(d))
    expect(0, '''IFileSystemImage3 3 332800 102
7 4173824 4
My disc MY_DISC My disc My disc
3 4 3 4
\\boot.img
\\Read me first.txt
\\Sub directory
data.bin \\Sub directory\\data.bin 5120 \\SUB_DIRECTORY\\DATA.BIN 0 -1
1 2 0
directory C0AAB112 'Sub directory' name already exists.
remove C0AAB10A The directory 'Sub directory' is not empty.
file C0AAB11A The directory 'a\\b' not found in FileSystemImage hierarchy.
revision C0AAB101 The value specified for parameter 'newVal' is not valid.
name C0AAB104 The specified Volume Identifier is either too long or contains one or more invalid characters.
2 2 1
3 4 0
LSW 2048 0
1 2048 -1 -1 -1 -1 -1 3 \\Sub directory\\data.bin
3 2048 -1 -1 -1 -1 -1 3 \\Sub directory\\data.bin
7 2048 -1 -1 -1 -1 -1 3 \\Sub directory\\data.bin
4 2048 -1 -1 -1 -1 -1 3 \\Sub directory\\data.bin
0 -1
test -1
write C0AA0003 The request requires a current disc recorder to be selected.
item 5 Invalid procedure call or argument
''', 'cscript', '//nologo', windows(d) + '\\image.vbs')


def test_diskimage(d):
    """Images of disks in WMI and PowerShell; only files of this test"""
    image = windows(d) + "\\it's an image.vhdx"
    write(d + '/dp.txt', f'create vdisk file="{image}" maximum=20 type=expandable\r\n')
    expect(0, rx('was created'), 'diskpart', '/s', windows(d) + '\\dp.txt')
    write(d + '/no image.vhd', b'text')

    # nothing is attached
    quoted = image.replace('\\', '\\\\')
    write(d + '/images.vbs', '''
        Set wmi = GetObject("winmgmts:\\\\.\\root\\Microsoft\\Windows\\Storage")
        Function Find(path)
            Dim i
            Set Find = Nothing
            For Each i In wmi.ExecQuery("SELECT * FROM MSFT_DiskImage WHERE ImagePath=""" & path & """")
                Set Find = i
            Next
        End Function
        Function Attached()
            Dim i
            Attached = 0
            For Each i In wmi.InstancesOf("MSFT_DiskImage")
                If LCase(i.ImagePath) = LCase("%s") Then Attached = Attached + 1
            Next
        End Function
        path = "%s"
        Set i = Find(path)
        WScript.Echo i.StorageType, i.Attached, i.Size, i.LogicalSectorSize, i.BlockSize > 0, i.FileSize > 0, Attached()
        WScript.Echo Find("%s") Is Nothing, Find("C:\\\\none.iso") Is Nothing
        WScript.Echo i.Mount(1, False), i.Mount(3, True), i.Mount(3, True) <> 0
        Set i = Find(path)
        WScript.Echo i.Attached, i.DevicePath = "\\\\.\\PhysicalDrive" & i.Number, Attached()
        For Each disk In wmi.ExecQuery("SELECT * FROM MSFT_Disk WHERE Number=" & i.Number)
            WScript.Echo disk.BusType, disk.Size
        Next
        WScript.Echo i.Dismount(), i.Dismount() <> 0, Find(path).Attached, Attached()
    ''' % (image, quoted, (windows(d) + '\\no image.vhd').replace('\\', '\\\\')))
    expect(0, '3 0 20971520 512 -1 -1 0\n-1 -1\n-2147024809 0 -1\n-1 -1 1\n15 20971520\n0 -1 0 0\n',
           'cscript', '//nologo', windows(d) + '\\images.vbs')

    if '5' not in run('powershell', '-Command', '$PSVersionTable.PSVersion.Major')[1]:
        return      # another one is installed, which doesn't have these
    path = "'" + image.replace("'", "''") + "'"
    expect(0, 'True\n20971520\n3\nFalse\n', 'powershell', '-Command',
           f'$i = Mount-DiskImage -ImagePath {path} -Access ReadOnly -NoDriveLetter -PassThru; $i.Attached; $i.Size; $i.StorageType; '
           f'$i | Dismount-DiskImage; (Get-DiskImage {path}).Attached')
    expect(0, rx('is not the image of a disk'), 'powershell', '-Command', "Mount-DiskImage 'no image.vhd'; 'x'", cwd=d)


def test_powershell(d):
    def ps(code, output, script, **kw):
        return expect(code, output, 'powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script, cwd=d, **kw)

    # the language
    ps(0, 'ab3\nbig\n30\n2.5\n1024\n', "'a' + \"b$(1+2)\"; $x = 5; if ($x -gt 3) { 'big' } else { 'small' }; "
       '1..5 | % { $_ * 2 } | Measure-Object -Sum | Select -Expand Sum; 10/4; 1kb')
    ps(0, '1,234.57 0042     ab|ff\nf0 bar\nTrue\na\nb;c\n',
       "'{0:N2} {1:D4} {2,6}|{3:x}' -f 1234.567, 42, 'ab', 255; 'foo bar' -replace 'o+','0'; 'xa-1' -match '(a)-(\\d)'; $Matches[1]; "
       "('b,c' -split ',') -join ';'")
    ps(0, '10\n4\n3 2 1 0\nA abc\nX\nD\n',
       "$s = 0; for ($i = 0; $i -lt 10; $i++) { if ($i -eq 5) { break }; $s += $i }; $s; "
       "$s = 0; while ($true) { $s++; if ($s -lt 4) { continue }; break }; \"$s\"; (3..0) -join ' '; "
       "switch -Wildcard ('abc','xyz','q') { 'a*' { \"A $_\"; continue } { $_ -like 'x*' } { 'X' } default { 'D' } }")
    ps(0, 'caught oops\ndone\n8\n15\nplain n\nforced def\n',
       "try { throw 'oops' } catch { \"caught $_\" } finally { 'done' }; function f($a, [int]$b = 2) { return $a * $b }; f 4; f -b 3 -a 5; "
       "function Get-X { param([string]$Name = 'def', [switch]$Force) if ($Force) { \"forced $Name\" } else { \"plain $Name\" } }; "
       'Get-X n; Get-X -Force')
    ps(0, '1 z a\n2\nTrue\nz=1\n0\nx,y\n', "$h = [ordered]@{z=1}; $h['a'] = 2; \"$($h.z) $($h.Keys)\"; $h.a; $h.ContainsKey('z'); $h.Remove('a'); "
       "$h.GetEnumerator() | % { \"$($_.Key)=$($_.Value)\" }; $h.Clear(); $h.Count; "
       "$l = New-Object System.Collections.ArrayList; [void]$l.Add('x'); $l.Add('y') | Out-Null; $l -join ','")
    ps(0, 'aGk=\nhi\n3\nv1\n4\n', "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('hi')); "
       "[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('aGk=')); 6 -band 3 -bor 1; "
       "$j = '{\"tag\":\"v1\",\"assets\":[{\"name\":\"a\",\"size\":3},{\"name\":\"b\",\"size\":4}]}' | ConvertFrom-Json; $j.tag; "
       "($j.assets | ? { $_.name -eq 'b' }).size")
    ps(0, '\nName Value\n---- -----\nn        3\n\n', "[pscustomobject]@{Name='n';Value=3}")
    ps(0, '\nA B C D E\n- - - - -\n1 2 3 4 5\n\nx True\nd\n', "[pscustomobject]@{A=1;B=2;C=3;D=4;E=5} | Format-Table A, B, C, D, E; "
       "function g($a, [switch]$b) { \"$a $b\" }; $q = @{a='x';b=$true}; g @q; $o = [pscustomobject]@{'Display Name'='d'}; $o.'Display Name'")
    out = ps(0, None, "Get-Date -Format yyyyMMdd; (Get-Date '2024-02-29').AddYears(1).ToString('yyyy-MM-dd')")
    check(re.fullmatch(r'20\d{6}\n2025-02-28\n', out), 'powershell dates: %r' % out)

    # exit codes and errors
    ps(5, '', 'exit 5')
    ps(1, 'bad\n', "throw 'bad'")
    ps(1, 'Get-Item : C:\\nothing does not exist.\n', 'Get-Item C:\\nothing')
    ps(0, 'E: C:\\nothing does not exist.\nFalse\n1\n',
       "$ErrorActionPreference = 'Stop'; try { Get-Item C:\\nothing } catch { \"E: $($_.Exception.Message)\" }; "
       'Remove-Item C:\\nothing -ErrorAction SilentlyContinue; $?; $LASTEXITCODE; cmd /c exit 1; $LASTEXITCODE')
    ps(0, 'hi there\n7\n"a b"\n2\nOK\n', "cmd /c echo hi there; cmd /c exit 7; $LASTEXITCODE; & \"$env:windir\\system32\\cmd.exe\" /c 'echo \"a b\"'; "
       "$o = cmd /c \"echo 1& echo 2\"; $o.Count; if ($o[1] -eq 2) { 'OK' }")
    ps(4, '3\n4\n', "Start-Process cmd -ArgumentList '/c exit 3' -Wait -PassThru | % ExitCode; "
       "$p = Start-Process -FilePath cmd.exe -ArgumentList '/c','exit','4' -PassThru -Wait -WindowStyle Hidden; $p.ExitCode; exit $p.ExitCode")

    # files and archives
    ps(0, 'baz 1\nbar 2\nf.txt\ng.txt\n', "New-Item -ItemType Directory -Force -Path dir\\a\\b | Out-Null; 'x' > dir\\a\\f.txt; "
       "Set-Content dir\\a\\b\\g.txt 'foo 1','bar 2'; (gc dir\\a\\b\\g.txt) -replace 'foo','baz' | Set-Content dir\\a\\b\\g.txt; "
       'gc dir\\a\\b\\g.txt; Get-ChildItem dir -Recurse -File | % { $_.Name }')
    check(open(d + '/dir/a/f.txt', 'rb').read() == b'\xff\xfex\0\r\0\n\0', 'powershell > writes UTF-16')
    ps(0, 'a\na\\b\na\\f.txt\na\\b\\g.txt\nbaz 1\n', "Compress-Archive -Path dir\\a -DestinationPath z.zip; Expand-Archive z.zip out; "
       'Get-ChildItem out -Recurse -Name; Add-Type -AssemblyName System.IO.Compression.FileSystem; '
       "[IO.Compression.ZipFile]::ExtractToDirectory(\"$PWD\\z.zip\", \"$PWD\\out2\"); (Get-Content out2\\a\\b\\g.txt)[0]")
    ps(1, rx(r'Expand-Archive : .* exists already\.\n'), 'Expand-Archive z.zip out')
    ps(0, rx(r'True\nFalse\nRemove-Item : .*dir is not empty, and -Recurse was not given\.\n'),
       'Remove-Item dir; Test-Path dir; Remove-Item dir -Recurse -Force; Test-Path dir')
    ps(0, 'C:\\windows\\notepad.exe a b\n', "$s = (New-Object -COM WScript.Shell).CreateShortcut(\"$PWD\\x.lnk\"); "
       "$s.TargetPath = 'C:\\windows\\notepad.exe'; $s.Arguments = 'a b'; $s.Save(); "
       "$t = (New-Object -ComObject WScript.Shell).CreateShortcut(\"$PWD\\x.lnk\"); \"$($t.TargetPath) $($t.Arguments)\"")

    # the system
    key = 'HKCU:\\Software\\LSW ps'
    ps(0, '5\ntext\nTrue\nFalse\n', "New-Item -Path '%s' -Force | Out-Null; New-ItemProperty -Path '%s' -Name N -Value 5 -PropertyType DWord -Force | "
       "Out-Null; Set-ItemProperty '%s' S 'text'; (Get-ItemProperty '%s').N; Get-ItemPropertyValue '%s' S; Test-Path '%s'; "
       "Remove-Item '%s' -Recurse; Test-Path '%s'" % ((key,) * 8))
    ps(0, 'True\n5\nMicrosoft Windows 10 Pro\nRunning\nTrue\n',
       '([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('
       '[Security.Principal.WindowsBuiltInRole]::Administrator); $PSVersionTable.PSVersion.Major; '
       '(Get-CimInstance Win32_OperatingSystem).Caption; (Get-Service RpcSs).Status; '
       '[Environment]::OSVersion.Version.Build -eq (Get-WmiObject Win32_OperatingSystem).BuildNumber')
    ps(1, 'Add-MpPreference : There is no Windows Defender here that could be changed.\n', 'Add-MpPreference -ExclusionPath C:\\x')
    with WebServer() as web:
        ps(0, 'True\nTrue\nTrue\n200\n', "[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor "
           "[Net.SecurityProtocolType]::Tls12; $u = '%s/file.bin'; Invoke-WebRequest -Uri $u -OutFile 1.bin -UseBasicParsing; "
           "(New-Object Net.WebClient).DownloadFile($u, \"$PWD\\2.bin\"); Start-BitsTransfer -Source $u -Destination 3.bin; "
           "1..3 | %% { (Get-FileHash \"$_.bin\").Hash -eq (Get-FileHash 1.bin).Hash }; (iwr $u).StatusCode" % web.url)
        data = open(d + '/1.bin', 'rb').read()
        check(data and data == open(d + '/3.bin', 'rb').read(), 'powershell downloads')
        ps(0, rx(r'E: .*404.*\nFalse\n'), "try { Invoke-WebRequest %s/none -OutFile none.bin } catch { \"E: $_\" }; Test-Path none.bin" % web.url)

    # scripts in files
    write(d + '/s 1.ps1', PS_SCRIPT)
    write(d + '/lib.ps1', 'function Get-Name($n) { "<$n>" }\n')
    write(d + '/child.ps1', 'param($x)\n"child: $x $(Split-Path -Leaf $PSCommandPath)"\nexit ($x + 1)\n')
    rest = 'two\nlines <you>\nchild: 5 child.ps1\nchild 6 in s 1.ps1\n'
    expect(3, 'HELLO YOU (10)\n' + rest, 'powershell', '-ExecutionPolicy', 'Bypass', '-File', 's 1.ps1', '-Name', 'you', '-Count', '4',
           '-Loud', cwd=d)
    expect(3, 'Hello you (3)\n' + rest, 'powershell', '-File', '.\\s 1.ps1', 'you', '2', cwd=d)
    expect(0, 'child: 41 child.ps1\n42\n', 'powershell', '& ".\\child.ps1"', '41;', '$LASTEXITCODE', cwd=d)
    code, out = run('powershell', '-File', 'none.ps1', cwd=d)
    check(code and 'none.ps1 cannot be read' in out, 'powershell -File without the file: %r %r' % (code, out))
    text = base64.b64encode('"enc"; 1+1'.encode('utf-16-le')).decode()
    expect(0, 'enc\n2\n', 'powershell', '-enc', text)
    expect(9, 'yes 1\nafter\n', 'powershell', '-NoProfile', '-', stdin=b'$a = 1\r\nif ($a) {\r\n  "yes $a"\r\n}\r\n"after"\r\nexit 9\r\n"never"\r\n')
    expect(0, 'plain\n', 'powershell', stdin=b"'plain'\n")

    # with a real interface it is tested by tests/net/openvpn_tls.py
    ps(0, rx('There is no network interface 4711'), "Set-DnsClient -InterfaceIndex 4711 -ConnectionSpecificSuffix 'a.test'; 'x'")

    # nothing of a script is run if there is something in it that needs the real one
    for script in ("Add-Type -TypeDefinition 'class X {}'", '$x = New-Object System.Net.Sockets.TcpClient', 'Get-Unknown -Name x',
                   'Get-ChildItem -Unknown x', '[System.Unknown]::Do()', 'trap { 1 }', 'class A { }', 'Import-Module Unknown'):
        ps(0, '', "New-Item run.txt; 'x'; " + script)
        check(not os.path.exists(d + '/run.txt'), 'powershell runs a part of %r' % script)
    ps(1, 'This script needs PowerShell 7: Foo-Bar is not known.\n', "iex 'Foo-Bar'; 'x'")


def test_msiexec(d):
    """the errors that scripts know"""
    write(d + '/text.msi', b'no package')
    cases = (('/i missing.msi', 1619), ('/i C:\\no\\directory\\missing.msi', 1619), ('/x missing.msi', 1619), ('/i text.msi', 1620),
             ('/p missing.msp', 1635), ('/p text.msi', 1636), ('/x {5C2A0E1B-7E0F-4B3C-9C57-0E1D2F3A4B5C}', 1605))
    lines = ['@echo off'] + ['start /wait msiexec %s /qn\necho %%errorlevel%%' % args for args, _ in cases]
    write(d + '/msi.cmd', '\n'.join(lines) + '\n')
    out = run('cmd', '/c', 'msi.cmd', cwd=d)[1].split()
    check(out == [str(code) for _, code in cases], 'msiexec: %r' % out)


def test_netsh_http(d):
    """The configuration of the HTTP Server API"""
    def netsh(code, output, *args):
        return expect(code, rx(output), 'netsh', 'http', *args)

    url = 'url=http://+:8123/lsw_test/'
    netsh(0, '^URL reservation successfully added$', 'add', 'urlacl', url, 'user=Everyone', 'delegate=yes')
    netsh(1, '^URL reservation add failed, Error: 183$', 'add', 'urlacl', url, 'user=Everyone')
    text = netsh(0, r'Reserved URL +: http://\+:8123/lsw_test/$', 'show', 'urlacl', url)
    check(all(x in text for x in ('User: Everyone\n', 'Listen: Yes\n', 'Delegate: Yes\n', 'SDDL: D:(A;;GA;;;WD)\n')), 'the reservation is %r' % text)
    netsh(0, r'http://\+:8123/lsw_test/$', 'show', 'urlacl')
    netsh(0, '^URL reservation successfully deleted$', 'delete', 'urlacl', url)
    netsh(1, '^URL reservation deletion failed, Error: 2$', 'delete', 'urlacl', url)
    netsh(1, '^Usage: add urlacl ', 'add', 'urlacl')
    netsh(1, 'was not found: http unknown', 'unknown')

    netsh(0, '^IP address successfully added$', 'add', 'iplisten', 'ipaddress=127.0.0.99')
    netsh(0, r'^    127\.0\.0\.99$', 'show', 'iplisten')
    netsh(0, '^IP address successfully deleted$', 'delete', 'iplisten', 'ipaddress=127.0.0.99')
    check('127.0.0.99' not in netsh(0, 'listen list', 'show', 'iplisten'), 'the address is still there')

    netsh(0, '^Timeout successfully added$', 'add', 'timeout', 'timeouttype=headerwaittimeout', 'value=77')
    netsh(0, r'^Header wait timeout \(secs\) +: 77$', 'show', 'timeout')
    netsh(0, '^Timeout successfully deleted$', 'delete', 'timeout', 'timeouttype=headerwaittimeout')
    netsh(0, r'^Header wait timeout \(secs\) +: 120$', 'show', 'timeout')

    app = 'appid={00112233-4455-6677-8899-aabbccddeeff}'
    netsh(1, '^SSL Certificate add failed, Error: 1312$', 'add', 'sslcert', 'ipport=127.0.0.99:8124', 'certhash=' + '01' * 20, app)
    if not shutil.which('openssl'):
        return
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-subj', '/CN=lsw netsh test',
                    '-keyout', d + '/key', '-out', d + '/crt'], check=True, stderr=subprocess.DEVNULL)
    subprocess.run(['openssl', 'pkcs12', '-export', '-inkey', d + '/key', '-in', d + '/crt', '-out', d + '/x.pfx', '-passout', 'pass:x'], check=True)
    digest = subprocess.run(['openssl', 'x509', '-in', d + '/crt', '-noout', '-fingerprint', '-sha1'], check=True, stdout=subprocess.PIPE).stdout
    digest = digest.decode().strip().split('=')[1].replace(':', '').lower()
    expect(0, None, 'certutil', '-p', 'x', '-importpfx', windows(d) + '\\x.pfx')
    netsh(0, '^SSL Certificate successfully added$', 'add', 'sslcert', 'ipport=127.0.0.99:8124', 'certhash=' + digest, app, 'certstorename=MY')
    text = netsh(0, r'IP:port +: 127\.0\.0\.99:8124$', 'show', 'sslcert', 'ipport=127.0.0.99:8124')
    check(re.search('Certificate Hash +: %s$' % digest, text, re.M) and app[6:] in text.lower(), 'the binding is %r' % text)
    netsh(0, '^SSL Certificate successfully added$', 'add', 'sslcert', 'hostnameport=lsw.test:8124', 'certhash=' + digest, app, 'certstorename=MY')
    netsh(0, 'Hostname:port +: lsw.test:8124$', 'show', 'sslcert')
    netsh(0, '^SSL Certificate successfully deleted$', 'delete', 'sslcert', 'hostnameport=lsw.test:8124')
    netsh(0, '^SSL Certificate successfully deleted$', 'delete', 'sslcert', 'ipport=127.0.0.99:8124')
    netsh(1, '^SSL Certificate deletion failed, Error: 2$', 'delete', 'sslcert', 'ipport=127.0.0.99:8124')
    expect(0, None, 'certutil', '-delstore', 'MY', digest)


class HttpPeer:
    """A server, or a proxy that plays all servers. It notes every request as (connection, name of the server, request
    line, headers, body)."""
    def __init__(self, answer, context=None, connect=None):
        self.answer, self.context, self.connect = answer, context, connect
        self.log = []
        self.users = {}
        self.connections = 0
        self.lock = threading.Lock()
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            try:
                s, _ = self.listener.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self.serve, args=(s, self.connections), daemon=True).start()

    def serve(self, s, number):
        tunnel = None
        try:
            s.settimeout(60)
            f = s.makefile('rb')
            while True:
                line = f.readline().decode('latin-1').strip()
                if not line:
                    return
                headers = {}
                while True:
                    h = f.readline().decode('latin-1').strip()
                    if not h:
                        break
                    name, _, value = h.partition(':')
                    headers[name.lower()] = value.strip()
                body = f.read(int(headers.get('content-length', 0)))
                with self.lock:
                    self.log.append((number, tunnel or headers.get('host'), line, headers, body))
                if line.startswith('CONNECT '):
                    name = line.split()[1].rsplit(':', 1)[0]
                    reply = self.connect(number, name, headers)
                    s.sendall(reply)
                    if b' 200 ' in reply.split(b'\r\n')[0]:
                        s = self.context(name).wrap_socket(s, server_side=True)
                        f = s.makefile('rb')
                        tunnel = name
                    continue
                status, extra, text = self.answer(self, number, tunnel or headers.get('host'), line, headers)
                if 'Content-Type:' not in extra:
                    extra += 'Content-Type: text/plain\r\n'
                s.sendall(f'HTTP/1.1 {status}\r\n{extra}Content-Length: {len(text.encode())}\r\n\r\n{text}'.encode())
        except OSError:
            pass
        finally:
            s.close()

    def take(self):
        with self.lock:
            log, self.log = self.log, []
        return log


def ntlm_login(peer, number, headers, prefix='', target=''):
    """Accepts everybody who logs in with NTLM; returns the challenge or None if somebody has done that with the connection."""
    auth = headers.get(prefix.lower() + 'authorization', '')
    if auth.startswith('NTLM '):
        message = base64.b64decode(auth[5:])
        if message[8] == 1:
            peer.users.pop(number, None)
            info = b''.join(struct.pack('<HH', i, 8) + 'TEST'.encode('utf-16le') for i in (2, 1)) + bytes(4)
            challenge = (b'NTLMSSP\0' + struct.pack('<IHHII', 2, 8, 8, 56, 0xe2898205) + b'8bytes!!' + bytes(8) +
                         struct.pack('<HHI', len(info), len(info), 64) + bytes([10, 0, 0, 0, 0, 0, 0, 15]) + 'TEST'.encode('utf-16le') + info)
            peer.users[number] = None
            return 'NTLM ' + base64.b64encode(challenge).decode()
        if message[8] == 3 and number in peer.users:
            size, _, start = struct.unpack_from('<HHI', message, 36)
            peer.users[number] = message[start:start + size].decode('utf-16le')
    return None if peer.users.get(number) else 'NTLM'


def test_winhttp(d):
    """Which server gets what from WinHTTP: with proxies, redirects, cookies and logins"""
    def script(name, code):
        write(f'{d}/{name}.vbs', '''
            Function Fetch(r, url)
                r.Open "GET", url, False
                Send r
            End Function
            Sub Send(r)
                On Error Resume Next
                r.Send
                If Err.Number Then WScript.Echo Hex(Err.Number) Else WScript.Echo r.Status, r.ResponseText
                Err.Clear
            End Sub
            Function Request(port)
                Dim r
                Set r = CreateObject("WinHttp.WinHttpRequest.5.1")
                If port Then r.SetProxy 2, "http=127.0.0.1:" & port & ";https=http://127.0.0.1:" & port Else r.SetProxy 1
                r.Option(4) = &H3300
                Set Request = r
            End Function
            ''' + code)
        ret, text = run('cscript', '//nologo', f'{windows(d)}\\{name}.vbs')
        check(ret == 0, '%s.vbs returned %d and wrote %r' % (name, ret, text))
        return text.split('\n')[:-1]

    def got(lines, *want):
        check(lines == list(want), 'the program got %r instead of %r' % (lines, list(want)))

    def sent(entry, name):
        return entry[3].get(name)

    def cookies(entry):
        return sorted(filter(None, (sent(entry, 'cookie') or '').split('; ')))

    def answer(peer, number, server, line, headers):
        path = re.sub('^http://[^/]*', '', line.split()[1])
        extra, status = '', '200 OK'
        if path == '/set':
            extra = ''.join('Set-Cookie: %s\r\n' % c for c in (
                'own=1', 'sub=1; Domain=.a.test', 'bad=1; Domain=b.test', 'top=1; Domain=test', 'past=1; Expires=Thu, 01 Jan 2015 00:00:00 GMT',
                'future=1; expires=Tue, 01-Jan-2036 00:00:00 GMT', 'sec=1; Secure; HttpOnly', 'dir=1; path=/dir', 'gone=1; Max-Age=0'))
        elif path == '/unset':
            extra = 'Set-Cookie: own=; Expires=Thu, 01 Jan 2015 00:00:00 GMT\r\n'
        elif path.startswith('/to='):
            extra, status = 'Location: %s\r\n' % path[4:], '302 Found'
        elif path == '/basic' and 'authorization' not in headers:
            extra, status = 'WWW-Authenticate: Basic realm="x"\r\n', '401 Unauthorized'
        elif path == '/ntlm':
            challenge = ntlm_login(peer, number, headers)
            if challenge:
                return '401 Unauthorized', 'WWW-Authenticate: %s\r\n' % challenge, 'who?'
            return status, extra, '%s on %d' % (peer.users[number], number)
        return status, extra, '%s %s' % (server, path)

    # only the scheme and the address of the proxy count, not its name; its own cookies must not get into the session
    established = b'HTTP/1.0 200 Connection established\r\nSet-Cookie: proxy=1\r\nX-Proxy: 1\r\n\r\n'
    required = b'HTTP/1.1 407 Who?\r\nProxy-Authenticate: Basic realm="p"\r\nContent-Length: 5\r\n%s\r\nproxy'

    def connect(number, name, headers):
        if name == 'refused.test':
            return b'HTTP/1.1 502 Bad\r\nContent-Length: 4\r\n\r\nevil'
        # what comes before the tunnel is there isn't from the server
        return established + (b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nevil' if name == 'inject.test' else b'')

    def connect_basic(number, name, headers):
        if headers.get('proxy-authorization') == 'Basic ' + base64.b64encode(b'pu:pp').decode():
            return established
        return required % (b'Connection: close\r\n' if name == 'close.test' else b'')

    def connect_ntlm(number, name, headers):
        challenge = ntlm_login(ntlm_proxy, number, headers, 'Proxy-')
        if challenge:
            return b'HTTP/1.1 407 Who?\r\nProxy-Authenticate: %s\r\nContent-Length: 5\r\n\r\nproxy' % challenge.encode()
        return established

    if not shutil.which('openssl'):
        print('winhttp: openssl is missing')
        return
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-subj', '/CN=lsw winhttp test',
                    '-keyout', d + '/key', '-out', d + '/crt'], check=True, stderr=subprocess.DEVNULL)

    def context(name):
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        c.load_cert_chain(d + '/crt', d + '/key')
        return c

    proxy = HttpPeer(answer, context, connect)
    basic_proxy = HttpPeer(answer, context, connect_basic)
    ntlm_proxy = HttpPeer(answer, context, connect_ntlm)
    server = HttpPeer(answer)

    # every server is reached through its own tunnel, and the proxy only gets to know its name
    lines = script('tunnels', f'''
        Set r = Request({proxy.port})
        r.Open "GET", "https://a.test/one", False
        r.SetRequestHeader "Authorization", "Bearer secret"
        r.SetRequestHeader "Cookie", "app=secret"
        r.SetRequestHeader "X-Private", "secret"
        Send r
        WScript.Echo "[" & r.GetAllResponseHeaders() & "]"
        Fetch Request({proxy.port}), "https://b.test/two"
        Fetch Request({proxy.port}), "https://b.test:444/three"
        Fetch Request({proxy.port}), "https://a.test/four"
        Fetch Request({proxy.port}), "http://a.test/five"
        Fetch Request({proxy.port}), "https://refused.test/"
        Fetch Request({proxy.port}), "https://inject.test/six"
    ''')
    headers = '\n'.join(lines)
    check('X-Proxy' not in headers and 'proxy=1' not in headers, 'headers of the proxy are in the response: %r' % headers)
    got([x for x in lines if re.match('[0-9A-F]+( |$)', x)], '200 a.test /one', '200 b.test /two', '200 b.test /three', '200 a.test /four', '200 a.test /five',
        '80072EFD', '200 inject.test /six')
    log = proxy.take()
    check([x[2] for x in log] == ['CONNECT a.test:443 HTTP/1.1', 'GET /one HTTP/1.1', 'CONNECT b.test:443 HTTP/1.1', 'GET /two HTTP/1.1',
                                  'CONNECT b.test:444 HTTP/1.1', 'GET /three HTTP/1.1', 'GET /four HTTP/1.1', 'GET http://a.test/five HTTP/1.1',
                                  'CONNECT refused.test:443 HTTP/1.1', 'CONNECT inject.test:443 HTTP/1.1', 'GET /six HTTP/1.1'], 'the proxy got %r' % [x[2] for x in log])
    for x in log:
        if x[2].startswith('CONNECT'):
            check(not set(x[3]) - {'host', 'user-agent', 'proxy-connection'}, 'the proxy was told %r' % x[3])
    if len(log) == 11:
        check(sent(log[1], 'x-private') == 'secret' and sent(log[1], 'cookie') == 'app=secret', 'the server got %r' % log[1][3])
        check(log[6][0] == log[1][0], 'the tunnel was not used again')

    # cookies are only for the servers that they were made for
    script('cookies', f'''
        Set r = Request({proxy.port})
        For Each url In Array("https://a.test/set", "https://a.test/x", "https://b.test/x", "http://a.test/x", "https://a.test/dirx", _
                              "https://a.test/dir/x?y", "http://sub.a.test/x", "http://ba.test/x", "http://a.test.b.test/x", _
                              "https://a.test/unset", "https://a.test/dir")
            Fetch r, url
        Next
    ''')
    log = [x for x in proxy.take() if not x[2].startswith('CONNECT')]
    want = [[], ['future=1', 'own=1', 'sec=1', 'sub=1'], [], ['future=1', 'own=1', 'sub=1'], ['future=1', 'own=1', 'sec=1', 'sub=1'],
            ['dir=1', 'future=1', 'own=1', 'sec=1', 'sub=1'], None, [], [], ['future=1', 'own=1', 'sec=1', 'sub=1'],
            ['dir=1', 'future=1', 'sec=1', 'sub=1']]
    check(len(log) == len(want), '%d requests came instead of %d' % (len(log), len(want)))
    for x, y in zip(log, want):
        if y is None:
            check('sub=1' in cookies(x), 'the subdomain got %r' % cookies(x))
        else:
            check(cookies(x) == y, '%s %s got the cookies %r instead of %r' % (x[1], x[2], cookies(x), y))

    # neither a login nor cookies follow a redirect to another server
    lines = script('redirect', f'''
        Set r = Request({proxy.port})
        Fetch r, "https://a.test/set"
        r.Open "GET", "https://a.test/to=https://b.test/basic", False
        r.SetCredentials "user", "secret", 0
        r.SetRequestHeader "Cookie", "app=1"
        Send r
        r.Open "GET", "https://a.test/to=/basic", False
        r.SetCredentials "user", "secret", 0
        Send r
        r.Open "GET", "http://a.test/to=https://a.test/basic", False
        r.SetCredentials "user", "secret", 0
        Send r
    ''')
    got(lines, '200 a.test /set', '401 b.test /basic', '200 a.test /basic', '200 a.test /basic')
    log = [x for x in proxy.take() if not x[2].startswith('CONNECT')]
    for x in log:
        if x[1] == 'b.test':
            check(cookies(x) == ['app=1'] and not sent(x, 'authorization'), 'the other server got %r' % x[3])
        elif not x[2].startswith('GET /set'):
            check(len(cookies(x)) == len(set(cookies(x))), 'cookies were sent twice: %r' % cookies(x))
    check(any(x[1] == 'b.test' for x in log), 'the other server was not asked')
    check(len(log) > 1 and not sent(log[1], 'authorization'), 'the password was sent without being asked for')

    # a request of the program for another one leaves the server of the first alone; the same names, but no proxy
    got(script('direct', f'''
        Set r = Request(0)
        Fetch r, "http://127.0.0.1:{server.port}/to=http://localhost:{server.port}/x"
        Fetch r, "http://127.0.0.1:{server.port}/y"
        Set p = Request({proxy.port})
        p.SetProxy 2, "127.0.0.1:{proxy.port}", "*.local;127.0.0.1"
        Fetch p, "http://127.0.0.1:{server.port}/bypassed"
        Fetch p, "http://a.test/not"
    '''), f'200 localhost:{server.port} /x', f'200 127.0.0.1:{server.port} /y', f'200 127.0.0.1:{server.port} /bypassed', '200 a.test /not')
    server.take(), proxy.take()

    # a proxy that wants to know who it is; the server doesn't get to know that, and nobody else gets the tunnel
    lines = script('proxyauth', f'''
        Set r = Request({basic_proxy.port})
        Fetch r, "https://a.test/one"
        r.Open "GET", "https://a.test/one", False
        r.SetCredentials "pu", "pp", 1
        Send r
        r.Open "GET", "https://close.test/two", False
        r.SetCredentials "pu", "pp", 1
        Send r
        Fetch Request({basic_proxy.port}), "https://a.test/three"
        r.Open "GET", "https://a.test/four", False
        r.SetCredentials "pu", "wrong", 1
        Send r
    ''')
    got(lines, '407 proxy', '200 a.test /one', '200 close.test /two', '407 proxy', '407 proxy')
    log = basic_proxy.take()
    for x in log:
        if not x[2].startswith('CONNECT'):
            check(not any('proxy' in y for y in x[3]) and x[2].endswith('HTTP/1.1'), 'the server got %r, %r' % (x[2], x[3]))

    # with NTLM, a connection belongs to somebody
    lines = script('ntlm', f'''
        url = "http://127.0.0.1:{server.port}/ntlm"
        Set r = Request(0)
        r.Open "GET", url, False
        r.SetCredentials "one", "x", 0
        Send r
        Fetch r, url
        r.Open "GET", url, False
        r.SetCredentials "two", "x", 0
        Send r
        r.Open "GET", url, False
        r.SetCredentials "three", "x", 0
        Send r
        Set o = Request(0)
        o.SetAutoLogonPolicy 2
        Fetch o, url
    ''')
    users = [x.split(' on ') for x in lines]
    check([x[0] for x in users] == ['200 one', '200 one', '200 two', '200 three', '401 who?'], 'the logins are %r' % lines)
    check(len(users) == 5 and users[0] == users[1] and len({x[1] for x in users[:4]}) == 3, 'the connections are %r' % lines)

    # who is logged on is only told to the servers that the settings except from the proxy
    server.take()
    script('logon', f'''
        url = "http://localhost:{server.port}/ntlm"
        Fetch Request(0), url
        Set r = Request(0)
        r.SetProxy 2, "127.0.0.1:{proxy.port}", "other.test"
        Fetch r, "http://a.test/ntlm"
        r.SetProxy 2, "127.0.0.1:{proxy.port}", "other.test;localhost"
        r.SetAutoLogonPolicy 2
        Fetch r, url
    ''')
    for x in server.take() + proxy.take():
        check(not sent(x, 'authorization'), '%s was told %r' % (x[1], x[3]))
    script('bypass', f'''
        Set r = Request(0)
        r.SetProxy 2, "127.0.0.1:{proxy.port}", "other.test;localhost"
        Fetch r, "http://localhost:{server.port}/ntlm"
    ''')
    log = server.take()
    check(len(log) > 1 and (sent(log[1], 'authorization') or '').startswith('NTLM '), 'the server on the list got %r' % [x[3] for x in log])

    lines = script('ntlmproxy', f'''
        Set r = Request({ntlm_proxy.port})
        r.Open "GET", "https://a.test/one", False
        r.SetCredentials "one", "x", 1
        Send r
        Set o = Request({ntlm_proxy.port})
        o.SetAutoLogonPolicy 2
        Fetch o, "https://a.test/two"
    ''')
    got(lines, '200 a.test /one', '407 proxy')
    for peer in proxy, basic_proxy, ntlm_proxy, server:
        peer.listener.close()


class SmtpPeer:
    """A mail server. It notes every message as a dictionary: the commands, the sender, the recipients, the data."""
    def __init__(self, context=None, tls=None, auth='LOGIN PLAIN NTLM', refuse=()):
        self.context, self.tls, self.auth, self.refuse = context, tls, auth, refuse
        self.log = []
        self.lock = threading.Lock()
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            try:
                s, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(s,), daemon=True).start()

    def serve(self, s):
        mail = {'commands': [], 'user': None, 'secure': False, 'from': None, 'to': [], 'data': None}
        with self.lock:
            self.log.append(mail)

        def say(*lines):
            for i, line in enumerate(lines):
                s.sendall((line[:3] + ('-' if i < len(lines) - 1 else ' ') + line[4:] + '\r\n').encode())

        def ask(text):
            say('334 ' + base64.b64encode(text).decode())
            return base64.b64decode(f.readline())

        try:
            s.settimeout(60)
            if self.tls == 'implicit':
                s = self.context.wrap_socket(s, server_side=True)
                mail['secure'] = True
            f = s.makefile('rb')
            say('220 lsw.test ready')
            while True:
                line = f.readline()
                if not line:
                    return
                check(line.endswith(b'\r\n'), 'a command ends with %r' % line)
                line = line.decode().rstrip()
                mail['commands'].append(line)
                verb, _, rest = line.partition(' ')
                if verb == 'EHLO':
                    say('250 lsw.test', '250 8BITMIME', '250 DSN', *(['250 STARTTLS'] if self.tls == 'start' and not mail['secure'] else []),
                        *(['250 AUTH ' + self.auth] if self.auth else []), '250 SIZE')
                elif verb == 'STARTTLS' and self.tls == 'start':
                    say('220 go ahead')
                    s = self.context.wrap_socket(s, server_side=True)
                    f = s.makefile('rb')
                    mail['secure'] = True
                elif verb == 'AUTH':
                    kind, _, first = rest.partition(' ')
                    if kind == 'LOGIN':
                        mail['user'] = (ask(b'Username:').decode(), ask(b'Password:').decode())
                    elif kind == 'PLAIN':
                        mail['user'] = tuple(base64.b64decode(first).decode().split('\0')[1:])
                    elif kind == 'NTLM':
                        check(base64.b64decode(first)[:12] == b'NTLMSSP\0\1\0\0\0', 'NTLM started with %r' % first)
                        answer = ask(b'NTLMSSP\0' + struct.pack('<IHHII', 2, 8, 8, 56, 0xe2898205) + b'8bytes!!' + bytes(8) +
                                     struct.pack('<HHI', 20, 20, 64) + bytes(8) + 'TEST'.encode('utf-16-le') +
                                     struct.pack('<HH8s', 2, 8, 'TEST'.encode('utf-16-le')) + struct.pack('<HHI', 0, 0, 0))
                        size, _, pos = struct.unpack_from('<HHI', answer, 28)
                        user = answer[pos:pos + size].decode('utf-16-le')
                        size, _, pos = struct.unpack_from('<HHI', answer, 36)
                        mail['user'] = (user, answer[pos:pos + size].decode('utf-16-le'))
                    if mail['user'] and mail['user'][0] == 'nobody':
                        say('535 5.7.8 who is that?')
                    else:
                        say('235 welcome')
                elif verb in ('MAIL', 'RCPT'):
                    address = re.match(r'(FROM|TO):<([^<>]*)>', rest).group(2)
                    if address in self.refuse:
                        say('550 5.1.1 not ' + address)
                        continue
                    if verb == 'MAIL':
                        mail['from'] = address
                    else:
                        mail['to'].append(address)
                    say('250 fine')
                elif verb == 'DATA':
                    say('354 go ahead')
                    data = []
                    while True:
                        line = f.readline()
                        check(line.endswith(b'\r\n') and b'\r' not in line[:-2], 'a line of the message ends with %r' % line[-10:])
                        check(len(line) <= 1000, 'a line of the message has %d characters' % len(line))
                        if line == b'.\r\n' or not line:
                            break
                        check(not line.startswith(b'.') or line.startswith(b'..'), 'a line of the message is %r' % line)
                        data.append(line[1:] if line.startswith(b'.') else line)
                    mail['data'] = b''.join(data)
                    if b'\nSubject: spam' in mail['data']:
                        say('554 5.7.1 we do not want this')
                    else:
                        say('250 queued')
                elif verb == 'QUIT':
                    say('221 bye')
                    return
                else:
                    say('502 what?')
        except OSError as e:
            mail['commands'].append(repr(e))
        finally:
            s.close()

    def take(self):
        with self.lock:
            log, self.log = self.log, []
        return log


def test_mail(d):
    """Messages that scripts make with CDO"""
    schemas = 'http://schemas.microsoft.com/cdo/configuration/'
    start = f'''
        Function Message(server, port)
            Dim m, f
            Set m = CreateObject("CDO.Message")
            Set f = m.Configuration.Fields
            f("{schemas}sendusing") = 2
            f("{schemas}smtpserver") = server
            f("{schemas}smtpserverport") = port
            f("{schemas}smtpconnectiontimeout") = 10
            f.Update
            m.From = "LSW <lsw@example.com>"
            m.To = "to@example.com"
            Set Message = m
        End Function
        Sub Configure(m, name, value)
            m.Configuration.Fields.Item("{schemas}" & name) = value
            m.Configuration.Fields.Update
        End Sub
        Sub Send(m)
            On Error Resume Next
            m.Send
            If Err.Number Then WScript.Echo Hex(Err.Number), Err.Source, Err.Description Else WScript.Echo "sent"
        End Sub
        '''

    def script(name, code):
        # the byte order mark makes it Unicode
        write(f'{d}/{name}.vbs', (start + code).encode('utf-16'))
        ret, text = run('cscript', '//nologo', f'{windows(d)}\\{name}.vbs')
        check(ret == 0, '%s.vbs returned %d and wrote %r' % (name, ret, text))
        return text.split('\n')[:-1]

    def got(lines, *want):
        check(lines == list(want), 'the program got %r instead of %r' % (lines, list(want)))

    def same(value, want, what):
        check(value == want, '%s is %r instead of %r' % (what, value, want))

    def message(mail):
        m = email.message_from_bytes(mail['data'], policy=email.policy.SMTP)
        for part in m.walk():
            check(not part.defects, 'the message has defects: %r' % part.defects)
        return m

    def form(part):
        return [part.get_content_type(), *map(form, part.iter_parts())] if part.is_multipart() else part.get_content_type()

    server = SmtpPeer(refuse=('nosender@example.com', 'norcpt@example.com'))
    # a simple text with everything that needs care
    text = 'Eins\n.zwei\r\n..\r\n.\r\nFrom vier\r\n' + 'lang ' * 400 + 'x' * 1500 + ' \r\nletzte = Zeile\t\r\n'
    vbtext = ' & '.join({'\n': 'vbLf', '\r': 'vbCr', '\t': 'vbTab'}.get(x) or '"%s"' % x for x in re.findall('[\r\n\t]|[^\r\n\t]+', text))
    lines = script('text', f'''
        Set m = Message("127.0.0.1", {server.port})
        m.Subject = "Gr\u00fc\u00dfe" & vbCrLf & "Bcc: evil@example.com" & vbCrLf & vbCrLf & "evil"
        m.To = """M\u00fcller, J\u00f6rg"" <joerg@example.com>; Bob <bob@example.com>, plain@example.com"
        m.CC = "cc@example.com (Carla \u010capek)"
        m.BCC = "hidden@example.com"
        m.ReplyTo = "reply@example.com"
        m.TextBody = {vbtext}
        m.Fields("urn:schemas:mailheader:X-Test") = "a" & vbLf & "X-Evil: 1"
        m.Fields("urn:schemas:httpmail:importance") = 2
        m.Fields.Update
        m.DSNOptions = 14
        Send m
        WScript.Echo m.Fields("urn:schemas:mailheader:message-id") <> "", Abs(DateDiff("s", m.SentOn, Now)) < 100
    ''')
    got(lines, 'sent', '-1 -1')
    mail, = server.take()
    m = message(mail)
    same(mail['from'], 'lsw@example.com', 'the sender')
    same(mail['to'], ['joerg@example.com', 'bob@example.com', 'plain@example.com', 'cc@example.com', 'hidden@example.com'], 'the list of recipients')
    check(all(x.endswith(' NOTIFY=SUCCESS,FAILURE,DELAY') for x in mail['commands'] if x.startswith('RCPT')), 'the commands are %r' % mail['commands'])
    same([(x.display_name, x.addr_spec) for x in m['To'].addresses],
         [('M\u00fcller, J\u00f6rg', 'joerg@example.com'), ('Bob', 'bob@example.com'), ('', 'plain@example.com')], 'To')
    same(m['Cc'].addresses[0].display_name, 'Carla \u010capek', 'the name in Cc')
    same(m['Subject'], 'Gr\u00fc\u00dfe Bcc: evil@example.com evil', 'the subject')
    same(m['X-Test'], 'a X-Evil: 1', 'X-Test')
    same(m['Importance'], 'high', 'the importance')
    same(m['Reply-To'], 'reply@example.com', 'Reply-To')
    check(b'hidden' not in mail['data'] and m['Bcc'] is None and m['X-Evil'] is None, 'the headers are %r' % m.items())
    check(m['Message-ID'].endswith('@example.com>') and m['Date'].datetime, 'the headers are %r' % m.items())
    same(form(m), 'text/plain', 'the form')
    same(m.get_payload(decode=True).decode(m.get_content_charset()), re.sub('\r?\n', '\r\n', text), 'the text')

    # HTML with pictures and attachments
    picture, zipped = os.urandom(5000), os.urandom(100000)
    write(d + '/\u00e4 b.png', picture)
    write(d + '/x.zip', zipped)
    write(d + '/note.txt', b'one\ntwo\r\n\xe4')
    http = HttpPeer(lambda peer, number, host, line, headers: ('200 OK', '', 'from the net') if '/f/n%20m.txt' in line else ('404 No', '', 'no'))
    lines = script('html', f'''
        Set m = Message("127.0.0.1", {server.port})
        m.Subject = "HTML"
        m.HTMLBody = "<html><body><p>H\u00e4llo &amp; <b>W\u20aclt</b><br><img src=""cid:pic""></p></body></html>"
        Set p = m.AddRelatedBodyPart("{windows(d)}\\\u00e4 b.png", "pic", 0)
        WScript.Echo p.ContentMediaType, p.Fields("urn:schemas:mailheader:content-id")
        Set p = m.AddAttachment("{windows(d)}\\x.zip")
        WScript.Echo p.FileName, p.ContentTransferEncoding
        m.AddAttachment "file:///Z:{d}/note.txt"
        m.AddAttachment "http://127.0.0.1:{http.port}/f/n%20m.txt?x"
        WScript.Echo m.Attachments.Count, m.BodyPart.BodyParts.Count, m.TextBody
        For Each p In m.Attachments
            WScript.Echo p.FileName
        Next
        On Error Resume Next
        m.AddAttachment "{windows(d)}\\missing"
        WScript.Echo Hex(Err.Number)
        Err.Clear
        m.AddAttachment "note.txt"
        WScript.Echo Hex(Err.Number)
        Err.Clear
        m.AddAttachment "http://127.0.0.1:{http.port}/missing"
        WScript.Echo Hex(Err.Number)
        Send m
    ''')
    got(lines, 'image/png <pic>', 'x.zip base64', '3 4 H\u00e4llo & W?lt', 'x.zip', 'note.txt', 'n m.txt', '80070002', '800C000D', '80040218', 'sent')
    mail, = server.take()
    m = message(mail)
    same(form(m), ['multipart/mixed', ['multipart/related', ['multipart/alternative', 'text/plain', 'text/html'], 'image/png'],
                   m.get_payload(1).get_content_type(), 'text/plain', 'text/plain'], 'the form')
    same(m.get_body(('plain',)).get_content(), 'H\u00e4llo & W\u20aclt', 'the text')
    same(m.get_body(('html',)).get_content(), '<html><body><p>H\u00e4llo &amp; <b>W\u20aclt</b><br><img src="cid:pic"></p></body></html>', 'the HTML text')
    part = m.get_payload(0).get_payload(1)
    same((part['Content-ID'], part.get_content_disposition(), part.get_payload(decode=True) == picture), ('<pic>', 'inline', True), 'the picture')
    parts = m.get_payload()[1:]
    same([x.get_filename() for x in parts], ['x.zip', 'note.txt', 'n m.txt'], 'the list of files')
    check([x.get_payload(decode=True) for x in parts] == [zipped, b'one\ntwo\r\n\xe4', b'from the net'], 'the files are different')

    # names that aren't ASCII, embedded messages, other character sets, saving and loading
    lines = script('more', f'''
        Set m = Message("127.0.0.1", {server.port})
        m.Subject = "\u041f\u0440\u0438\u0432\u0435\u0442"
        m.BodyPart.Charset = "koi8-r"
        m.TextBody = "\u041f\u0440\u0438\u0432\u0435\u0442"
        m.AddAttachment "{windows(d)}\\\u00e4 b.png"
        Set s = m.GetStream
        s.SaveToFile "{windows(d)}\\out.eml", 2
        Set o = Message("127.0.0.1", {server.port})
        o.DataSource.OpenObject s, "_Stream"
        WScript.Echo o.Subject = m.Subject, o.TextBody = m.TextBody, o.Attachments.Count, AscW(o.Attachments(1).FileName), o.AutoGenerateTextBody
        o.Attachments(1).SaveToFile "{windows(d)}\\copy.png"
        Set e = Message("127.0.0.1", {server.port})
        e.TextBody = "outside"
        Set p = e.BodyPart.AddBodyPart
        p.DataSource.OpenObject m, "IMessage"
        WScript.Echo p.ContentMediaType
        Set o = CreateObject("CDO.Message")
        o.DataSource.OpenObject p, "IBodyPart"
        WScript.Echo o.Subject = m.Subject, o.Attachments.Count
        Send m
        Send e
        Set r = m.Reply
        WScript.Echo r.To, r.Subject = "RE: " & m.Subject, InStr(r.TextBody, "-----Original Message-----") > 0, InStr(r.TextBody, m.TextBody) > 0
    ''')
    got(lines, '-1 -1 1 228 0', 'message/rfc822', '-1 1', 'sent', 'sent', '"LSW" <lsw@example.com> -1 -1 -1')
    mails = server.take()
    m = message(mails[0])
    same((m['Subject'], m.get_payload(0).get_content_charset(), m.get_body(('plain',)).get_content()),
         ('\u041f\u0440\u0438\u0432\u0435\u0442', 'koi8-r', '\u041f\u0440\u0438\u0432\u0435\u0442'), 'the Russian message')
    same(m.get_payload(1).get_filename(), '\u00e4 b.png', 'the file name')
    with open(d + '/out.eml', 'rb') as f:
        same(email.message_from_binary_file(f, policy=email.policy.SMTP)['Subject'], m['Subject'], 'the subject in the file')
    with open(d + '/copy.png', 'rb') as f:
        check(f.read() == picture, 'the saved attachment is different')
    m = message(mails[1])
    same(form(m)[:2] + [m.get_payload(1).get_content_type()], ['multipart/mixed', 'text/plain', 'message/rfc822'], 'the form')
    same(m.get_payload(1).get_content()['Subject'], '\u041f\u0440\u0438\u0432\u0435\u0442', 'the subject of the message inside')

    # what goes wrong
    lines = script('errors', f'''
        Set m = CreateObject("CDO.Message")
        Send m
        Configure m, "sendusing", 2
        Send m
        m.To = "a@example.com"
        Send m
        m.From = "nosender@example.com"
        Send m
        Configure m, "smtpserver", "127.0.0.1"
        Configure m, "smtpserverport", 1
        Send m
        Configure m, "smtpserverport", {server.port}
        Send m
        m.From = "x@example.com"
        m.To = "a@example.com, norcpt@example.com"
        Send m
        m.To = "a@example.com"
        m.Subject = "spam"
        Send m
        Configure m, "sendusing", 1
        Send m
    ''')
    got(lines, '80040220 CDO.Message.1 The "SendUsing" configuration value is invalid.',
        '8004020C CDO.Message.1 At least one recipient is required, but none were found.',
        '8004020D CDO.Message.1 At least one of the From or Sender fields is required, and neither was found.',
        '8004020A CDO.Message.1 The SMTP server name is required, and was not found in the configuration source.',
        '80040213 CDO.Message.1 The transport failed to connect to the server.',
        '8004020E CDO.Message.1 The server rejected the sender address. The server response was: 550 5.1.1 not nosender@example.com',
        '8004020F CDO.Message.1 The server rejected one or more recipient addresses. The server response was: 550 5.1.1 not norcpt@example.com',
        '80040211 CDO.Message.1 The message could not be sent to the SMTP server. The transport error code was 0x800ccc6f. The server response was 554 5.7.1 we do not want this',
        '80040222 CDO.Message.1 The pickup directory path is required and was not specified.')
    server.take()

    # a directory for the mail service
    os.mkdir(d + '/pickup')
    lines = script('pickup', f'''
        Set m = Message("", 0)
        Configure m, "sendusing", 1
        Configure m, "smtpserverpickupdirectory", "{windows(d)}\\pickup"
        m.BCC = "hidden@example.com"
        m.Subject = "pickup"
        m.TextBody = "text"
        Send m
        Set l = CreateObject("CDO.DropDirectory").GetMessages("{windows(d)}\\pickup")
        WScript.Echo l.Count, l(1).Subject, l(1).TextBody
    ''')
    got(lines, 'sent', '1 pickup text', '')
    names = os.listdir(d + '/pickup')
    check(len(names) == 1 and names[0].endswith('.eml'), 'the directory has %r' % names)
    with open(d + '/pickup/' + names[0], 'rb') as f:
        data = f.read()
    check(data.startswith(b'x-sender: lsw@example.com\r\nx-receiver: to@example.com\r\nx-receiver: hidden@example.com\r\n') and data.count(b'hidden') == 1,
          'the file is %r' % data)

    # names and passwords
    lines = script('login', f'''
        Set m = Message("127.0.0.1", {server.port})
        m.TextBody = "text"
        Configure m, "smtpauthenticate", 1
        Configure m, "sendusername", "j\u00f6rg"
        Configure m, "sendpassword", "geh\u20acim"
        Send m
        Configure m, "smtpauthenticate", 2
        Configure m, "sendusername", "DOMAIN\\j\u00f6rg"
        Send m
        Configure m, "smtpauthenticate", 1
        Configure m, "sendusername", "nobody"
        Send m
    ''')
    got(lines, 'sent', 'sent', '80040217 CDO.Message.1 The message could not be sent to the SMTP server. The transport error code was 0x80040217. '
        'The server response was 535 5.7.8 who is that?')
    same([x['user'] for x in server.take()], [('j\u00f6rg', 'geh\u20acim'), ('DOMAIN', 'j\u00f6rg'), ('nobody', 'geh\u20acim')], 'the list of users')

    # with TLS; without a certificate that is known, or when the server doesn't have it, nothing gets sent
    if not shutil.which('openssl'):
        print('mail: openssl is missing')
        return
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-subj', '/CN=lsw mail test',
                    '-addext', 'subjectAltName=DNS:localhost', '-keyout', d + '/key', '-out', d + '/crt'], check=True, stderr=subprocess.DEVNULL)
    digest = subprocess.run(['openssl', 'x509', '-in', d + '/crt', '-noout', '-fingerprint', '-sha1'], check=True, stdout=subprocess.PIPE).stdout
    digest = digest.decode().strip().split('=')[1].replace(':', '').lower()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(d + '/crt', d + '/key')
    implicit, starttls = SmtpPeer(context, 'implicit'), SmtpPeer(context, 'start')
    code = f'''
        For Each server In Array("localhost", "127.0.0.1")
            For Each port In Array({implicit.port}, {starttls.port}, {server.port})
                Set m = Message(server, port)
                m.TextBody = String(100000, "t")
                Configure m, "smtpusessl", True
                Configure m, "smtpauthenticate", 1
                Configure m, "sendusername", "user"
                Configure m, "sendpassword", "secret"
                Send m
            Next
        Next
    '''
    failed = '80040213 CDO.Message.1 The transport failed to connect to the server.'
    got(script('tls', code), *[failed] * 6)
    check(all(x['data'] is None and x['user'] is None for x in implicit.take() + starttls.take() + server.take()), 'something was sent')
    expect(0, None, 'certutil', '-addstore', 'Root', windows(d) + '\\crt')
    got(script('tls', code), 'sent', 'sent', *[failed] * 4)
    expect(0, None, 'certutil', '-delstore', 'Root', digest)
    for peer in implicit, starttls:
        mails = [x for x in peer.take() if x['data']]
        check(len(mails) == 1 and mails[0]['secure'] and mails[0]['user'] == ('user', 'secret'), 'the server got %r' % [x['commands'] for x in mails])
        if mails:
            check(message(mails[0]).get_content().rstrip() == 't' * 100000, 'the text is different')
    check(all(x['data'] is None and x['user'] is None for x in server.take()), 'something was sent')

    # a page with what belongs to it
    page = '<html><head><meta charset="utf-8"><link rel="stylesheet" href="s.css"></head><body background="/b.png"><img src=p/a.gif>\u20ac' \
           '<img src="p/a.gif"><img src="file:///etc/passwd"><iframe src="f.html"></iframe><img src="data:x"></body></html>'
    files = {'/d/page.html': page, '/d/s.css': 'b {}', '/b.png': 'back', '/d/p/a.gif': 'gif', '/d/f.html': '<img src=g.png>', '/d/g.png': 'inner'}
    http.answer = lambda peer, number, host, line, headers: \
        ('200 OK', 'Content-Type: text/html\r\n' if '.html' in line else '', files.get(line.split()[1], 'none'))
    http.take()
    for name, data in files.items():
        write(d + '/site' + name, data)
    code = f'''
        Set m = CreateObject("CDO.Message")
        m.CreateMHTMLBody "%s", %d
        m.GetStream.SaveToFile "{windows(d)}\\page.mht", 2
    '''
    web = f'http://127.0.0.1:{http.port}'
    for name, base, flags, want in (('web', web, 0, ['/d/s.css', '/b.png', '/d/p/a.gif', '/d/f.html', '/d/g.png']), ('some', web, 1 | 4, ['/d/s.css']),
                                    ('file', 'file:///Z:' + d + '/site', 31, [])):
        script(name, code % (base + '/d/page.html', flags))
        with open(d + '/page.mht', 'rb') as f:
            m = email.message_from_binary_file(f, policy=email.policy.SMTP)
        same(m.get_body(('html',)).get_content(), page, 'the page')
        same([(x['Content-Location']) for x in m.walk() if x['Content-Location']], [base + x for x in ['/d/page.html'] + want], 'the list of parts')


def test_wininet(d):
    """What a proxy gets to know from WinINet when it opens a tunnel, and what it can do with it"""
    if not shutil.which('openssl'):
        print('wininet: openssl is missing')
        return
    settings = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings'
    evil = b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nevil'
    replies = {
        'fine.test': b'HTTP/1.0 200 Connection established\r\nSet-Cookie: proxy=1\r\n\r\n',
        'inject.test': b'HTTP/1.0 200 Connection established\r\n\r\n' + evil,
        'refused.test': b'HTTP/1.1 502 Bad\r\nSet-Cookie: proxy=2\r\nContent-Length: 4\r\n\r\nevil',
        'moved.test': b'HTTP/1.1 302 Found\r\nLocation: http://fine.test/evil\r\nContent-Length: 0\r\n\r\n',
        'who.test': b'HTTP/1.1 407 Who?\r\nProxy-Authenticate: Basic realm="p"\r\nContent-Length: 5\r\n\r\nproxy',
    }
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-subj', '/CN=lsw wininet test',
                    '-addext', 'subjectAltName=' + ','.join('DNS:' + name for name in replies), '-keyout', d + '/key', '-out', d + '/crt'],
                   check=True, stderr=subprocess.DEVNULL)
    digest = subprocess.run(['openssl', 'x509', '-in', d + '/crt', '-noout', '-fingerprint', '-sha1'], check=True, stdout=subprocess.PIPE).stdout
    digest = digest.decode().strip().split('=')[1].replace(':', '').lower()

    def answer(peer, number, server, line, headers):
        path = re.sub('^http://[^/]*', '', line.split()[1])
        return '200 OK', 'Set-Cookie: own=1; Domain=fine.test\r\n' if path == '/set' else '', '%s %s' % (server, path)

    def context(name):
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        c.load_cert_chain(d + '/crt', d + '/key')
        return c

    proxy = HttpPeer(answer, context, lambda number, name, headers: replies[name])
    write(d + '/x.vbs', '''
        Sub Fetch(url)
            Set r = CreateObject("MSXML2.XMLHTTP.6.0")
            On Error Resume Next
            r.Open "POST", url, False
            r.SetRequestHeader "X-Private", "secret"
            r.SetRequestHeader "Authorization", "Bearer secret"
            r.Send "body"
            If Err.Number Then
                WScript.Echo Hex(Err.Number)
            Else
                WScript.Echo r.Status, r.ResponseText
            End If
        End Sub
        Fetch "http://fine.test/set"
        For Each server In Array("fine.test", "inject.test", "refused.test", "moved.test", "who.test", "fine.test")
            Fetch "https://" & server & "/x"
        Next
    ''')
    expect(0, None, 'certutil', '-addstore', 'Root', windows(d) + '\\crt')
    run('reg', 'add', settings, '/v', 'ProxyServer', '/d', '127.0.0.1:%d' % proxy.port, '/f')
    run('reg', 'add', settings, '/v', 'ProxyEnable', '/t', 'REG_DWORD', '/d', '1', '/f')
    ret, text = run('cscript', '//nologo', windows(d) + '\\x.vbs')
    run('reg', 'delete', settings, '/v', 'ProxyServer', '/f')
    run('reg', 'add', settings, '/v', 'ProxyEnable', '/t', 'REG_DWORD', '/d', '0', '/f')
    expect(0, None, 'certutil', '-delstore', 'Root', digest)
    proxy.listener.close()

    lines = text.split('\n')[:-1]
    check(ret == 0 and len(lines) == 7, 'x.vbs returned %d and wrote %r' % (ret, text))
    if len(lines) != 7:
        return
    check(lines[:3] == ['200 fine.test /set', '200 fine.test /x', '200 inject.test /x'] and lines[6] == '200 fine.test /x', 'the program got %r' % lines)
    check(all(re.match('[0-9A-F]+$', x) for x in lines[3:5]), 'the program got something from the proxy: %r' % lines[3:5])
    log = proxy.take()
    want = ['POST http://fine.test/set', 'CONNECT fine.test:443', 'POST /x', 'CONNECT inject.test:443', 'POST /x', 'CONNECT refused.test:443',
            'CONNECT moved.test:443', 'CONNECT who.test:443', 'CONNECT fine.test:443', 'POST /x']
    check([x[2].rsplit(' ', 1)[0] for x in log] == want, 'the proxy got %r' % [x[2] for x in log])
    for x in log:
        if x[2].startswith('CONNECT'):
            check(not set(x[3]) - {'host', 'user-agent', 'content-length', 'connection', 'proxy-connection', 'pragma', 'cache-control'} and
                  x[3].get('content-length', '0') == '0', 'the proxy was told %r' % x[3])
        else:
            check(x[3].get('x-private') == 'secret' and x[4] == b'body' and 'proxy' not in x[3].get('cookie', ''), 'the server got %r' % (x,))
            if x[1] == 'fine.test' and '/x' in x[2]:
                check(x[3].get('cookie') == 'own=1', 'the cookie is %r' % x[3].get('cookie'))


def openssl(*args, stdin=b''):
    child = subprocess.run(['openssl', *args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    text = child.stdout.decode('utf-8', 'replace')
    check(child.returncode == 0, 'openssl %s returned %d and wrote %r' % (' '.join(args), child.returncode, text))
    return text


def test_certificates(d):
    """Certificates and requests that scripts make with X509Enrollment, and certreq"""
    if not shutil.which('openssl'):
        return
    write(d + '/self.vbs', """
        Function Create(name): Set Create = CreateObject("X509Enrollment." & name): End Function
        Sub Save(name, text)
            With CreateObject("Scripting.FileSystemObject").CreateTextFile("%s\\" & name, True): .Write text: .Close: End With
        End Sub
        context = CLng(WScript.Arguments(0))
        Set name = Create("CX500DistinguishedName")
        name.Encode "CN=scripts.example.test, O=""Example, Inc."", C=DE", 0
        WScript.Echo name.Name

        ' the key
        Set key = Create("CX509PrivateKey")
        key.ProviderName = WScript.Arguments(1)
        If WScript.Arguments(2) <> "" Then
            Set algorithm = Create("CObjectId")
            algorithm.InitializeFromAlgorithmName 3, 0, 0, WScript.Arguments(2)
            key.Algorithm = algorithm
        Else
            key.KeySpec = 1
            key.Length = 2048
        End If
        key.MachineContext = context = 2
        key.ExportPolicy = 3
        key.Create
        WScript.Echo key.LegacyCsp, key.Opened, Len(key.ContainerName) > 10

        ' the certificate
        Set usages = Create("CObjectIds")
        Set oid = Create("CObjectId")
        oid.InitializeFromValue "1.3.6.1.5.5.7.3.1"
        WScript.Echo oid.FriendlyName
        usages.Add oid
        Set usage = Create("CX509ExtensionEnhancedKeyUsage")
        usage.InitializeEncode usages
        Set names = Create("CAlternativeNames")
        For Each host In Array("scripts.example.test", "*.example.test")
            Set alt = Create("CAlternativeName")
            alt.InitializeFromString 3, host
            names.Add alt
        Next
        Set alternative = Create("CX509ExtensionAlternativeNames")
        alternative.InitializeEncode names
        Set hash = Create("CObjectId")
        hash.InitializeFromAlgorithmName 1, 0, 0, "SHA384"
        Set cert = Create("CX509CertificateRequestCertificate")
        cert.InitializeFromPrivateKey context, key, ""
        cert.Subject = name
        cert.Issuer = name
        cert.NotBefore = #1/2/2024 3:04:05 AM#
        cert.NotAfter = #1/2/2055 3:04:05 AM#
        cert.HashAlgorithm = hash
        cert.X509Extensions.Add usage
        cert.X509Extensions.Add alternative
        cert.Encode

        ' into the store and out of it with its key
        Set enroll = Create("CX509Enrollment")
        enroll.CertificateFriendlyName = "made by a script"
        enroll.InitializeFromRequest cert
        data = enroll.CreateRequest(0)
        On Error Resume Next
        enroll.InstallResponse 0, data, 0, ""
        WScript.Echo Hex(Err.Number), Err.Description
        On Error Goto 0
        enroll.InstallResponse 4, data, 0, ""
        WScript.Echo enroll.Status.Status, enroll.Certificate(0) = data
        Save "self.pem", data
        Save "self.pfx", enroll.CreatePFX("pass word", 0, 1)

        ' the same key again
        On Error Resume Next
        Set other = Create("CX509PrivateKey")
        other.ProviderName = key.ProviderName
        other.MachineContext = key.MachineContext
        other.ContainerName = key.ContainerName
        If WScript.Arguments(2) = "" Then other.KeySpec = 1
        other.Create
        WScript.Echo Err.Description
        Err.Clear
        other.Open
        WScript.Echo Err.Number, other.ExportPublicKey().EncodedKey(1) = key.ExportPublicKey().EncodedKey(1)
        key.Delete
        WScript.Echo Err.Number
        other.Close
        other.Open
        WScript.Echo Hex(Err.Number)
    """ % windows(d))
    cases = [('1', 'Microsoft Enhanced RSA and AES Cryptographic Provider', '', '-1', '2048 bit', 'sha384WithRSAEncryption'),
             ('2', 'Microsoft RSA SChannel Cryptographic Provider', '', '-1', '2048 bit', 'sha384WithRSAEncryption'),
             ('1', 'Microsoft Software Key Storage Provider', 'ECDSA_P256', '0', '256 bit', 'ecdsa-with-SHA384')]
    for context, provider, algorithm, legacy, size, signature in cases:
        store = ['-user'] if context == '1' else []
        expect(0, rx(r'^CN=scripts.example.test, O="Example, Inc.", C=DE\n%s -1 -1\nServer Authentication\n'
                     r'800B0109 CertEnroll::CX509Enrollment::InstallResponse: .+ 0x800b0109 \(-2146762487 CERT_E_UNTRUSTEDROOT\)\n1 -1\n'
                     r'CertEnroll::CX509PrivateKey::Create: .*0x8009000f \(-2146893809 NTE_EXISTS\)\n0 -1\n0\n80090016\n$' % legacy),
               'cscript', '//nologo', 'self.vbs', context, provider, algorithm, cwd=d)
        text = openssl('x509', '-in', d + '/self.pem', '-noout', '-text')
        for part in (size, 'Signature Algorithm: ' + signature, 'Subject: C = DE, O = "Example, Inc.", CN = scripts.example.test',
                     'Not Before: Jan  2 03:04:05 2024 GMT', 'Not After : Jan  2 03:04:05 2055 GMT', 'TLS Web Server Authentication',
                     'DNS:scripts.example.test, DNS:*.example.test', 'X509v3 Subject Key Identifier', 'X509v3 Key Usage: critical'):
            check(part in text, 'the certificate has no %r: %s' % (part, text))
        check(openssl('verify', '-CAfile', d + '/self.pem', d + '/self.pem').endswith(': OK\n'), 'the certificate is not valid')
        pfx = base64.b64decode(open(d + '/self.pfx').read())
        text = openssl('pkcs12', '-passin', 'pass:pass word', '-nodes', stdin=pfx)
        check('BEGIN PRIVATE KEY' in text and text.count('BEGIN CERTIFICATE') == 1, 'the PFX has %r' % text)
        write(d + '/key.pem', text)
        check(openssl('pkey', '-in', d + '/key.pem', '-pubout') == openssl('x509', '-in', d + '/self.pem', '-noout', '-pubkey'), 'the key is another one')
        expect(0, rx('Subject: CN=scripts.example.test'), 'certutil', *store, '-store', 'My', 'scripts.example.test')
        expect(0, None, 'certutil', *store, '-delstore', 'My', 'scripts.example.test')
        expect(4, None, 'certutil', *store, '-store', 'REQUEST', 'scripts.example.test')

    # a request, and the answer of an authority to it
    write(d + '/request.inf', '''
; for a server
[Version]
Signature = "$Windows NT$"

[Strings]
names = "2.5.29.17"
usages = "2.5.29.37"

[NewRequest]
Subject = "CN=request.example.test, O=""Example, Inc."""    ; a comment
Exportable = TRUE
KeyLength = 2048
KeySpec = AT_KEYEXCHANGE
KeyUsage = "CERT_DIGITAL_SIGNATURE_KEY_USAGE | CERT_KEY_ENCIPHERMENT_KEY_USAGE"
MachineKeySet = {machine}
ProviderName = "Microsoft RSA SChannel Cryptographic Provider"
ProviderType = 12
RequestType = PKCS10
HashAlgorithm = sha256
FriendlyName = "Web server"
SMIME = FALSE

[Extensions]
%names% = "{{text}}"
_continue_ = "dns=request.example.test&"
_continue_ = "ipaddress=10.0.0.1&"
_continue_ = "email=a@example.test&"
_continue_ = "dn=CN=x,O=y&"
_continue_ = "upn=u@example.test&"
%usages% = "{{text}}1.3.6.1.5.5.7.3.1,"
_continue_ = "1.3.6.1.5.5.7.3.2"
2.5.29.19 = "{{text}}ca=0"
Critical = 2.5.29.19

[RequestAttributes]
CertificateTemplate = WebServer
''')
    template = open(d + '/request.inf').read()
    openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', d + '/ca.key', '-out', d + '/ca.pem', '-subj', '/CN=LSW test authority',
            '-days', '1000', '-addext', 'keyUsage=critical,keyCertSign')
    for machine in False, True:
        store = [] if machine else ['-user']
        write(d + '/request.inf', template.format(machine=str(machine)))
        expect(0, '\nCertReq: Request Created\n', 'certreq', '-new', '-f', 'request.inf', 'request.csr', cwd=d)
        text = openssl('req', '-in', d + '/request.csr', '-noout', '-verify', '-text')
        for part in ('self-signature verify OK', 'Subject: O = "Example, Inc.", CN = request.example.test', 'Digital Signature, Key Encipherment',
                     'DNS:request.example.test, IP Address:10.0.0.1, email:a@example.test, DirName:/O=y/CN=x, othername: UPN::u@example.test',
                     'TLS Web Server Authentication, TLS Web Client Authentication', 'X509v3 Basic Constraints: critical', 'W.e.b.S.e.r.v.e.r'):
            check(part in text, 'the request has no %r: %s' % (part, text))
        openssl('x509', '-req', '-in', d + '/request.csr', '-CA', d + '/ca.pem', '-CAkey', d + '/ca.key', '-CAcreateserial', '-days', '900',
                '-out', d + '/answer.pem')
        openssl('crl2pkcs7', '-nocrl', '-certfile', d + '/answer.pem', '-certfile', d + '/ca.pem', '-out', d + '/answer.p7b')
        expect(10, rx(r'0x800b010a \(-2146762486\)'), 'certreq', '-accept', 'answer.pem', cwd=d)
        expect(9, rx(r'0x800b0109 \(-2146762487\)'), 'certreq', '-accept', 'answer.p7b', cwd=d)
        expect(0, None, 'certutil', *store, '-addstore', '-f', 'Root', 'ca.pem', cwd=d)
        expect(0, rx(r'^Installed Certificate:\n  Serial Number: [0-9a-f]+\n  Subject: CN=request.example.test, O="Example, Inc."\n'), 'certreq', '-accept',
               'answer.p7b', cwd=d)
        expect(4, rx(r'0x80092004 \(-2146885628\)'), 'certreq', '-accept', 'answer.pem', cwd=d)
        expect(0, rx('Subject: CN=request.example.test'), 'certutil', *store, '-store', 'My', 'request.example.test')
        expect(0, None, 'certutil', *store, '-delstore', 'My', 'request.example.test')
        for name in 'Root', 'CA':
            run('certutil', *store, '-delstore', name, 'LSW test authority')
    expect(80, rx('ERROR_FILE_EXISTS'), 'certreq', '-new', 'request.inf', 'request.csr', cwd=d)

    write(d + '/self.inf', "[NewRequest]\nSubject = CN=inf.example.test,O=LSW\nRequestType = Cert\nKeyAlgorithm = ECDSA_P384\nHashAlgorithm = SHA384\n"
          "ValidityPeriod = Years\nValidityPeriodUnits = 3\nNotBefore = 1/31/2024 10:00\nKeyUsage = 0x80\n[EnhancedKeyUsageExtension]\nOID = 1.3.6.1.5.5.7.3.3\n")
    expect(0, rx('^Installed Certificate:\n[^\0]*\n\nCertReq: Certificate Created and Installed\n$'), 'certreq', '-new', 'self.inf', 'self.cer', cwd=d)
    text = openssl('x509', '-in', d + '/self.cer', '-noout', '-text')
    for part in 'ecdsa-with-SHA384', '384 bit', 'Not After : Jan 31 10:00:00 2027 GMT', 'Code Signing', 'Subject: O = LSW, CN = inf.example.test':
        check(part in text, 'the certificate has no %r: %s' % (part, text))
    expect(0, None, 'certutil', '-user', '-delstore', 'My', 'inf.example.test')
    write(d + '/bad.inf', '[NewRequest]\nSubject = nothing\n')
    expect(0x23, rx(r'^\[NewRequest\] Subject = nothing\nCertificate Request Processor: .* 0x80092023'), 'certreq', '-new', 'bad.inf', 'bad.csr', cwd=d)
    write(d + '/bad.inf', '[NewRequest]\nSubject = CN=a\nRequestType = CMC\n')
    expect(50, rx(r'ERROR_NOT_SUPPORTED'), 'certreq', '-new', 'bad.inf', 'bad.csr', cwd=d)

    # no authority
    expect(0xba, rx('RPC_S_SERVER_UNAVAILABLE'), 'certreq', '-submit', '-config', 'nowhere.invalid\\CA', 'request.csr', cwd=d)
    expect(3, rx('ERROR_NO_MORE_ITEMS'), 'certreq', '-submit', 'request.csr', cwd=d)
    write(d + '/ask.vbs', """
        On Error Resume Next
        Set config = CreateObject("CertificateAuthority.Config")
        WScript.Echo config.Reset(0), config.Next
        config.GetConfig 0: WScript.Echo Hex(Err.Number): Err.Clear
        Set request = CreateObject("CertificateAuthority.Request")
        WScript.Echo request.GetLastStatus, request.GetRequestId, Err.Number
        request.Submit 1, "AAAA", "", "nowhere.invalid\\CA": WScript.Echo Hex(Err.Number): Err.Clear    ' the number that VBScript has for it
        WScript.Echo Hex(request.GetLastStatus), Right(request.GetDispositionMessage, 24)
    """)
    expect(0, '0 -1\n80070103\n0 0 0\n1CE\n800706BA 0x800706ba (WIN32: 1722)\n', 'cscript', '//nologo', 'ask.vbs', cwd=d)


def write_png(path, width, height, pixel, depth=8, color=6, palette=None):
    """pixel(x, y) returns the channels of a pixel, or its number in the palette, a list of tuples with four numbers"""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    lines = b''
    for y in range(height):
        values = [value for x in range(width) for value in pixel(x, y)]
        lines += b'\0' + (struct.pack('>%dH' % len(values), *values) if depth == 16 else bytes(values))
    data = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, depth, color, 0, 0, 0))
    if palette:
        data += chunk(b'PLTE', bytes(value for entry in palette for value in entry[:3])) + chunk(b'tRNS', bytes(entry[3] for entry in palette))
    write(path, data + chunk(b'IDAT', zlib.compress(lines)) + chunk(b'IEND', b''))


def read_png(path):
    """Returns the size, the bits per channel, the kind of colors, and the channels of the pixels as lines."""
    with open(path, 'rb') as f:
        data = f.read()
    pos, packed, palette, alpha = 8, b'', b'', b''
    while pos < len(data):
        size, kind = struct.unpack('>I4s', data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + size]
        if kind == b'IHDR':
            width, height, depth, color = struct.unpack('>IIBB', body[:10])
        elif kind == b'PLTE':
            palette = body
        elif kind == b'tRNS':
            alpha = body
        elif kind == b'IDAT':
            packed += body
        pos += size + 12
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    step = max(channels * depth // 8, 1)
    stride = (width * channels * depth + 7) // 8
    raw = zlib.decompress(packed)
    lines, above = [], bytearray(stride)
    for y in range(height):
        kind = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            left, up, corner = line[i - step] if i >= step else 0, above[i], above[i - step] if i >= step else 0
            if kind == 4:
                guess = left + up - corner
                left = min((left, up, corner), key=lambda value: abs(guess - value))
            line[i] = line[i] + (0, left, up, (left + up) // 2, left)[kind] & 255
        above = line
        if depth < 8:
            values = [line[x * depth // 8] >> 8 - depth - x * depth % 8 & (1 << depth) - 1 for x in range(width)]
        else:
            values = list(line) if depth == 8 else list(struct.unpack('>%dH' % (stride // 2), line))
        if palette:
            entries = [tuple(palette[i:i + 3]) + ((alpha + b'\xff' * 256)[i // 3],) * bool(alpha) for i in range(0, len(palette), 3)]
            lines.append([entries[value] for value in values])
        else:
            lines.append([tuple(values[x * channels:(x + 1) * channels]) for x in range(width)])
    return width, height, depth, color, lines


def jpeg_segments(path):
    with open(path, 'rb') as f:
        data = f.read()
    ret, pos = [], 2
    while data[pos + 1] != 0xda:
        size = struct.unpack('>H', data[pos + 2:pos + 4])[0]
        ret.append((data[pos + 1], data[pos + 4:pos + 2 + size]))
        pos += size + 2
    return ret


def test_pictures(d):
    """Pictures that scripts change with WIA.ImageFile and WIA.ImageProcess"""
    def near(name, expected, tolerance=0):
        width, height, depth, color, lines = read_png(d + '/' + name)
        fine = (width, height) == (len(expected[0]), len(expected)) and depth == 8
        worst = max(abs(a - b) for line, other in zip(lines, expected) for p, q in zip(line, other) for a, b in zip(p, q)) if fine else 0
        check(fine and worst <= tolerance, '%s is %dx%d with %d bits, and up to %d away from what it should be' % (name, width, height, depth, worst))

    colors = [[(x * 4, y * 5, 128) for x in range(60)] for y in range(40)]
    write_png(d + '/colors.png', 60, 40, lambda x, y: colors[y][x], color=2)
    write_png(d + '/deep.png', 5, 4, lambda x, y: (x * 1000, y * 1000, 30000, 65535 if x else 0), depth=16)
    write_png(d + '/icons.png', 8, 8, lambda x, y: (int(x == y),), color=3, palette=[(1, 2, 3, 0), (200, 100, 50, 255)])
    write_png(d + '/mark.png', 10, 4, lambda x, y: (255, 255, 255, 0 if y in (0, 3) else 51 * 2 if x < 5 else 255))
    write(d + '/no.jpg', b'this is only text\n')

    common = """
        Option Explicit
        Dim fso: Set fso = CreateObject("Scripting.FileSystemObject")
        Const wiaFormatBMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
        Const wiaFormatPNG = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}"
        Const wiaFormatGIF = "{B96B3CB0-0728-11D3-9D7B-0000F81EF32E}"
        Const wiaFormatJPEG = "{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}"
        Const wiaFormatTIFF = "{B96B3CB1-0728-11D3-9D7B-0000F81EF32E}"
        Function Load(name)
            Set Load = CreateObject("WIA.ImageFile")
            Load.LoadFile name
        End Function
        Sub Save(image, name)
            If fso.FileExists(name) Then fso.DeleteFile name
            image.SaveFile name
        End Sub
        Sub SaveAsPng(image, name)
            Dim ip: Set ip = CreateObject("WIA.ImageProcess")
            ip.Filters.Add ip.FilterInfos("Convert").FilterID
            ip.Filters(1).Properties("FormatID").Value = wiaFormatPNG
            Save ip.Apply(image), name
        End Sub
        Function Tell(image)
            Tell = image.Width & "x" & image.Height & " " & image.FileExtension & " " & image.PixelDepth & " bits"
            If image.IsIndexedPixelFormat Then Tell = Tell & ", indexed"
            If image.IsAlphaPixelFormat Then Tell = Tell & ", alpha"
            If image.IsExtendedPixelFormat Then Tell = Tell & ", extended"
            If image.IsAnimated Then Tell = Tell & ", animated"
            If image.FrameCount <> 1 Then Tell = Tell & ", " & image.FrameCount & " frames"
        End Function
        Dim image, ip, other, i, v, p
    """

    # how programs make thumbnails
    write(d + '/thumb.vbs', common + """
        Set image = Load("colors.png")
        WScript.Echo Tell(image)
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("Scale").FilterID
        ip.Filters(1).Properties("MaximumWidth") = 30
        ip.Filters(1).Properties("MaximumHeight") = 30
        ip.Filters.Add ip.FilterInfos("Convert").FilterID
        ip.Filters(2).Properties("FormatID").Value = wiaFormatJPEG
        ip.Filters(2).Properties("Quality").Value = 95
        Set image = ip.Apply(image)
        WScript.Echo Tell(image)
        Save image, "thumb.jpg"
        SaveAsPng Load("thumb.jpg"), "thumb.png"
        ip.Filters(2).Properties("Quality").Value = 10
        Save ip.Apply(Load("colors.png")), "small.jpg"
        ip.Filters.Remove 2
        ip.Filters(1).Properties("PreserveAspectRatio") = False
        ip.Filters(1).Properties("MaximumWidth") = 120
        WScript.Echo Tell(ip.Apply(image)), ip.Filters.Count
    """)
    expect(0, '60x40 png 24 bits\n30x20 jpg 24 bits\n120x30 jpg 24 bits 1\n', 'cscript', '//nologo', 'thumb.vbs', cwd=d)
    near('thumb.png', [[(x * 8 + 2, y * 10 + 2.5, 128) for x in range(30)] for y in range(20)], 8)
    check(os.path.getsize(d + '/small.jpg') < os.path.getsize(d + '/thumb.jpg'), 'The quality makes no difference')

    # the pixels stay what they are when they only move
    write(d + '/move.vbs', common + """
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("Crop").FilterID
        ip.Filters(1).Properties("Left") = 10
        ip.Filters(1).Properties("Top") = 5
        ip.Filters(1).Properties("Right") = 20
        ip.Filters(1).Properties("Bottom") = 15
        ip.Filters.Add ip.FilterInfos("RotateFlip").FilterID
        ip.Filters(2).Properties("RotationAngle") = 90
        ip.Filters(2).Properties("FlipVertical") = True
        Set image = ip.Apply(Load("colors.png"))
        WScript.Echo Tell(image)
        Save image, "moved.png"
        For Each i In Array("deep.png", "icons.png")
            Set ip = CreateObject("WIA.ImageProcess")
            ip.Filters.Add ip.FilterInfos("RotateFlip").FilterID
            ip.Filters(1).Properties("FlipHorizontal") = True
            WScript.Echo Tell(Load(i))
            Set image = ip.Apply(Load(i))
            WScript.Echo Tell(image)
            Save image, "moved-" & i
        Next
    """)
    expect(0, '20x30 png 24 bits\n5x4 png 64 bits, alpha, extended\n5x4 png 64 bits, alpha, extended\n8x8 png 8 bits, indexed\n'
           '8x8 png 8 bits, indexed\n', 'cscript', '//nologo', 'move.vbs', cwd=d)
    near('moved.png', [[colors[5 + 19 - x][10 + 29 - y] for x in range(20)] for y in range(30)])
    check(read_png(d + '/moved-deep.png') == (5, 4, 16, 6, [[((4 - x) * 1000, y * 1000, 30000, 65535 if x != 4 else 0) for x in range(5)]
                                                          for y in range(4)]), 'A picture with 16 bits per channel changed')
    check(read_png(d + '/moved-icons.png') == (8, 8, 8, 3, [[(200, 100, 50, 255) if 7 - x == y else (1, 2, 3, 0) for x in range(8)] for y in range(8)]),
          'A picture with a palette changed')

    # a stamp, and every pixel by hand
    write(d + '/stamp.vbs', common + """
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("Stamp").FilterID
        Set ip.Filters(1).Properties("ImageFile").Value = Load("mark.png")
        ip.Filters(1).Properties("Left") = 45
        ip.Filters(1).Properties("Top") = 30
        Set image = ip.Apply(Load("colors.png"))
        Save image, "stamped.png"
        Set v = image.ARGBData
        WScript.Echo v.Count, TypeName(v(1)), Hex(v(2))
        For i = 1 To v.Count
            v(i) = v(i) Xor &HFFFFFF
        Next
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("ARGB").FilterID
        Set ip.Filters(1).Properties("ARGBData").Value = v
        Save ip.Apply(image), "inverse.png"
        Set v = CreateObject("WIA.Vector")
        For i = 0 To 99
            If i Mod 10 < 5 Then v.Add &HFFFF0000 Else v.Add &H8000FF00
        Next
        SaveAsPng v.ImageFile(10, 10), "drawn.png"
    """)
    expect(0, '2400 Long FF040080\n', 'cscript', '//nologo', 'stamp.vbs', cwd=d)
    stamped = [line[:] for line in colors]
    for y in range(31, 33):
        for x in range(45, 55):
            stamped[y][x] = tuple(round(value + (255 - value) * (0.4 if x < 50 else 1)) for value in stamped[y][x])
    near('stamped.png', stamped, 1)
    near('inverse.png', [[tuple(255 - value for value in pixel) for pixel in line] for line in stamped], 1)
    near('drawn.png', [[(255, 0, 0, 255) if x < 5 else (0, 255, 0, 128) for x in range(10)] for y in range(10)])

    # what is written into photos
    write(d + '/exif.vbs', common + """
        Sub Add(id, kind, value)
            ip.Filters.Add ip.FilterInfos("Exif").FilterID
            With ip.Filters(ip.Filters.Count)
                .Properties("ID") = id
                .Properties("Type") = kind
                If IsObject(value) Then Set .Properties("Value").Value = value Else .Properties("Value") = value
            End With
        End Sub
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("Convert").FilterID
        ip.Filters(1).Properties("FormatID").Value = wiaFormatJPEG
        Save ip.Apply(Load("colors.png")), "photo.jpg"

        Set ip = CreateObject("WIA.ImageProcess")
        Add 274, 1003, 6
        Add 271, 1002, "Example"
        Add 36867, 1002, "2024:01:02 03:04:05"
        Set v = CreateObject("WIA.Rational")
        v.Numerator = 1: v.Denominator = 125
        Add 33434, 1007, v
        Set v = CreateObject("WIA.Vector")
        v.SetFromString "A title", True, True
        Add 40091, 1101, v
        Save ip.Apply(Load("photo.jpg")), "tagged.jpg"

        ' turns the photo in the way that the camera was held
        Set image = Load("tagged.jpg")
        Set ip = CreateObject("WIA.ImageProcess")
        If image.Properties.Exists("Orientation") Then
            WScript.Echo image.Properties("Orientation").Value
            If image.Properties("Orientation").Value = 6 Then
                ip.Filters.Add ip.FilterInfos("RotateFlip").FilterID
                ip.Filters(1).Properties("RotationAngle") = 90
                Add 274, 1003, 1
            End If
        End If
        Save ip.Apply(image), "turned.jpg"
        Set image = Load("turned.jpg")
        WScript.Echo Tell(image), image.Properties("274").Value
        WScript.Echo image.Properties("EquipMake"), image.Properties("ExifDTOrig").Value
        With image.Properties("ExifExposureTime")
            WScript.Echo .Name, .PropertyID, .Type, .Value.Numerator & "/" & .Value.Denominator, .Value.Value, .IsReadOnly
        End With
        WScript.Echo image.Properties("40091").Value.String
        ip.Filters.Remove 2
        ip.Filters.Remove 1
        Add 282, 1007, 300
        Add 283, 1007, 72
        WScript.Echo ip.Apply(image).HorizontalResolution, ip.Apply(image).VerticalResolution, image.HorizontalResolution
        SaveAsPng image, "turned.png"
    """)
    expect(0, '6\n40x60 jpg 24 bits 1\nExample 2024:01:02 03:04:05\nExifExposureTime 33434 1007 1/125 0.008 -1\nA title\n300 72 96\n',
           'cscript', '//nologo', 'exif.vbs', cwd=d)
    before, tagged = jpeg_segments(d + '/photo.jpg'), jpeg_segments(d + '/tagged.jpg')
    exif = [data for kind, data in tagged if kind == 0xe1]
    check(len(exif) == 1 and exif[0][:6] == b'Exif\0\0' and b'2024:01:02 03:04:05\0' in exif[0], 'There are no Exif data in the photo')
    check([part for part in tagged if part[0] != 0xe1] == [part for part in before if part[0] != 0xe1], 'More than the tags changed')
    near('turned.png', [[colors[39 - x][y] for x in range(40)] for y in range(60)], 8)
    if shutil.which('identify'):
        output = subprocess.run(['identify', '-format', '%m %w %h %[EXIF:Orientation] %[EXIF:ExposureTime] %[EXIF:Make]', d + '/turned.jpg'],
                                stdout=subprocess.PIPE).stdout.decode()
        check(output == 'JPEG 40 60 1 1/125 Example', 'identify finds %r in the photo' % output)

    # documents with pages
    write(d + '/pages.vbs', common + """
        Set ip = CreateObject("WIA.ImageProcess")
        For Each i In Array("mark.png", "icons.png")
            ip.Filters.Add ip.FilterInfos("Frame").FilterID
            Set ip.Filters(ip.Filters.Count).Properties("ImageFile").Value = Load(i)
        Next
        ip.Filters.Add ip.FilterInfos("Convert").FilterID
        ip.Filters(3).Properties("FormatID") = wiaFormatTIFF
        For Each i In Array("LZW", "Uncompressed", "CCITT4")
            ip.Filters(3).Properties("Compression") = i
            Set image = ip.Apply(Load("colors.png"))
            Save image, i & ".tif"
            WScript.Echo Tell(image)
        Next
        Set image = Load("LZW.tif")
        WScript.Echo image.ActiveFrame
        SaveAsPng image, "page1.png"
        image.ActiveFrame = 2
        WScript.Echo Tell(image)
        SaveAsPng image, "page2.png"
    """)
    expect(0, '60x40 tif 24 bits, 3 frames\n60x40 tif 24 bits, 3 frames\n60x40 tif 1 bits, indexed, 3 frames\n1\n'
           '10x4 tif 32 bits, alpha, 3 frames\n', 'cscript', '//nologo', 'pages.vbs', cwd=d)
    near('page1.png', colors)
    near('page2.png', [[(255, 255, 255, 102 if x < 5 else 255) if y in (1, 2) else (255, 255, 255, 0) for x in range(10)] for y in range(4)])
    if shutil.which('identify'):
        for name, compression in ('LZW', 'LZW'), ('Uncompressed', 'None'), ('CCITT4', 'Group4'):
            output = subprocess.run(['identify', '-format', '%w %h %C\n', d + '/' + name + '.tif'], stdout=subprocess.PIPE).stdout.decode()
            check(output == ''.join('%s %s\n' % (size, compression) for size in ('60 40', '10 4', '8 8')),
                  'identify finds %r in the pages with %s' % (output, name))

    # a movie, the second picture only changes a part of the first one
    def frame(left, top, width, height, pixels, disposal=1):
        codes, bits, pos = b'', 0, 0
        for pixel in pixels:                    # with a clear code before each one all codes have three bits
            for code in 4, pixel:
                bits |= code << pos
                pos += 3
        bits |= 5 << pos
        codes = bits.to_bytes((pos + 10) // 8, 'little')
        return (b'\x21\xf9\x04' + struct.pack('<BHBB', disposal << 2 | 1, 10, 0, 0) + b'\x2c' + struct.pack('<HHHHB', left, top, width, height, 0) +
                b'\x02' + bytes([len(codes)]) + codes + b'\0')
    write(d + '/movie.gif', b'GIF89a' + struct.pack('<HHBBB', 4, 2, 0x91, 0, 0) + bytes([9, 9, 9, 255, 0, 0, 0, 255, 0, 0, 0, 255]) +
          b'\x21\xff\x0bNETSCAPE2.0\x03\x01\0\0\0' + frame(0, 0, 4, 2, [1] * 8) + frame(1, 0, 2, 2, [2, 0, 0, 3]) + b';')
    write(d + '/movie.vbs', common + """
        Set image = Load("movie.gif")
        WScript.Echo Tell(image)
        For i = 1 To image.FrameCount
            image.ActiveFrame = i
            SaveAsPng image, "movie" & i & ".png"
        Next
        WScript.Echo image.Properties("FrameDelay").Value(2)
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("Convert").FilterID
        ip.Filters(1).Properties("FormatID") = wiaFormatGIF
        Set image = ip.Apply(Load("mark.png"))
        WScript.Echo Tell(image)
        SaveAsPng image, "gif.png"
    """)
    expect(0, '4x2 gif 8 bits, indexed, animated, 2 frames\n10\n10x4 gif 8 bits, indexed\n', 'cscript', '//nologo', 'movie.vbs', cwd=d)
    red, green, blue = (255, 0, 0), (0, 255, 0), (0, 0, 255)
    near('movie1.png', [[red] * 4] * 2)
    near('movie2.png', [[red, green, red, red], [red, red, blue, red]])
    check([[pixel[3] for pixel in line] for line in read_png(d + '/gif.png')[4]] == [[0] * 10, [0] * 5 + [255] * 5, [0] * 5 + [255] * 5, [0] * 10],
          'The transparent pixels of a GIF picture are wrong')

    # data without files, and what goes wrong
    write(d + '/errors.vbs', common + """
        Dim stream
        Set v = CreateObject("WIA.Vector")
        Set stream = CreateObject("ADODB.Stream")
        stream.Type = 1: stream.Open: stream.LoadFromFile "colors.png"
        v.BinaryData = stream.Read
        WScript.Echo v.Count = fso.GetFile("colors.png").Size, Tell(v.ImageFile)
        stream.Close: stream.Open
        stream.Write Load("icons.png").FileData.BinaryData
        stream.SaveToFile "copy.png", 2
        Set ip = CreateObject("WIA.ImageProcess")
        ip.Filters.Add ip.FilterInfos("Convert").FilterID
        On Error Resume Next
        Load "nothing.jpg": WScript.Echo Hex(Err.Number): Err.Clear
        Set image = Load("no.jpg"): WScript.Echo Hex(Err.Number), image.FileExtension, image.FileData.Count: Err.Clear
        WScript.Echo image.Width: WScript.Echo Hex(Err.Number): Err.Clear
        Load("colors.png").SaveFile "no.jpg": WScript.Echo Hex(Err.Number): Err.Clear
        ip.Filters(1).Properties("Quality") = 0: WScript.Echo Hex(Err.Number): Err.Clear
        ip.Filters(1).Properties("Size") = 0: WScript.Echo Err.Number <> 0: Err.Clear
        ip.Filters.Add "{4EBB0166-C18B-4065-9332-000000000000}": WScript.Echo Hex(Err.Number): Err.Clear

        ' no scanner, no camera
        WScript.Echo CreateObject("WIA.DeviceManager").DeviceInfos.Count
        Set v = CreateObject("WIA.CommonDialog")
        v.ShowAcquireImage: WScript.Echo Hex(Err.Number), Err.Source: Err.Clear
        v.ShowSelectDevice 1, True, False: WScript.Echo Hex(Err.Number), Err.Description: Err.Clear
    """)
    expect(0, '-1 60x40 png 24 bits\n80070002\n0 jpg 18\n8007000D\n80070050\n80070057\n-1\n80070057\n0\n80210015 WIA.CommonDialog.1\n'
           '80210015 No imaging device of the selected type is available.\n', 'cscript', '//nologo', 'errors.vbs', cwd=d)
    with open(d + '/icons.png', 'rb') as f, open(d + '/copy.png', 'rb') as g:
        check(f.read() == g.read(), 'The bytes of a picture changed')


def test_player(d):
    """Sounds that scripts play with WMPlayer.OCX (without a sound device they play silently)"""
    def sound(name, seconds, rate=8000):
        data = b''.join(struct.pack('<h', (i % 18 - 9) * 300) for i in range(int(seconds * rate)))
        write(d + '/' + name, b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 1, rate, rate * 2, 2, 16) +
              b'data' + struct.pack('<I', len(data)) + data)

    sound('one.wav', 1)
    sound('half.wav', 0.5)
    write(d + '/no.wav', b'this is only text\n')
    write(d + '/both.m3u', b'#EXTM3U\r\nhalf.wav\r\none.wav\r\n')

    # the usual ways to wait for the end of a sound
    write(d + '/play.vbs', """
        Option Explicit
        Dim player, start, folder
        folder = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName) & "\\"
        Set player = CreateObject("WMPlayer.OCX")
        WScript.Echo "length", player.newMedia(folder & "one.wav").duration, player.newMedia(folder & "one.wav").durationString
        start = Timer
        player.URL = folder & "one.wav"
        player.controls.play
        Do While player.currentMedia.duration = 0
            WScript.Sleep 100
        Loop
        WScript.Echo "playing", player.currentMedia.name, player.currentMedia.duration, player.playState, player.openState
        Do While player.playState <> 1
            WScript.Sleep 100
        Loop
        WScript.Echo "took one second", Timer - start >= 0.9 And Timer - start < 4
        start = Timer
        player.settings.volume = 20
        player.controls.play
        While player.playState = 3
        Wend
        WScript.Echo "and again", Timer - start >= 0.9 And Timer - start < 4, player.playState, player.settings.volume
        player.URL = folder & "missing.wav"
        WScript.Echo "missing", player.playState, player.Error.errorCount, Hex(player.Error.Item(0).errorCode)
        player.URL = folder & "no.wav"
        WScript.Echo "no sound", player.playState, player.Error.errorCount, Hex(player.Error.Item(1).errorCode)
        player.close
        WScript.Echo "closed", player.playState, "[" & player.URL & "]"
        CreateObject("Scripting.FileSystemObject").DeleteFile folder & "one.wav"
        """)
    expect(0, rx(r"length 1 00:01\r?\nplaying one 1 3 13\r?\ntook one second -1\r?\nand again -1 1 20\r?\nmissing 10 1 C00D1197\r?\n"
                 r"no sound 10 2 C00D1199\r?\nclosed 0 \[\]\s*$"), 'cscript', '//nologo', windows(d + '/play.vbs'))
    check(not os.path.exists(d + '/one.wav'), 'the script could not delete the sound after it was closed')

    sound('one.wav', 1)
    write(d + '/events.vbs', """
        Dim states, items, folder, player, song, list
        folder = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName) & "\\"
        Set player = WScript.CreateObject("WMPlayer.OCX", "player_")
        Sub player_PlayStateChange(NewState)
            states = states & " " & NewState
        End Sub
        Sub player_CurrentItemChange(item)
            items = items & " " & item.name
        End Sub
        Sub player_Error()
            states = states & " error"
        End Sub
        Sub WaitForEnd(what)
            Do
                WScript.Sleep 50
            Loop Until Right(states, 2) = " 1"
            WScript.Echo what & ":" & states & " /" & items
            states = "": items = ""
        End Sub
        player.URL = folder & "half.wav"
        WaitForEnd "one"
        player.settings.playCount = 2
        player.controls.play
        WaitForEnd "twice"
        player.settings.playCount = 1
        Set list = player.newPlaylist("mine", "")
        For Each song In Array("half.wav", "missing.wav", "one.wav")
            list.appendItem player.newMedia(folder & song)
        Next
        WScript.Echo list.count, list.name, list.Item(2).name
        player.currentPlaylist = list
        WaitForEnd "list"
        player.settings.autoStart = False
        player.URL = folder & "both.m3u"
        WScript.Echo player.playState, player.currentPlaylist.count, player.currentPlaylist.Item(1).sourceURL = folder & "one.wav"
        states = "": items = ""
        player.controls.play
        player.controls.pause
        WScript.Echo player.playState, player.controls.isAvailable("play")
        player.controls.play
        player.controls.next
        WScript.Sleep 100
        player.controls.stop
        WaitForEnd "m3u"
        """)
    expect(0, rx(r"one: 9 10 9 3 8 9 1 / half\r?\ntwice: 3 8 9 3 8 9 1 /\r?\n3 mine one\r?\nlist: 9 3 8 9 error 3 8 9 1 / half missing one half\r?\n"
                 r"10 2 -1\r?\n2 -1\r?\nm3u: 9 3 2 3 9 3 1 / one\s*$"), 'cscript', '//nologo', windows(d + '/events.vbs'))


def test_dotnet(d):
    """Classes of .NET that scripts create, like System.Collections.ArrayList"""
    write(d + '/lists.vbs', """
        Option Explicit
        Dim list, x, s, table, queue, stack
        Set list = CreateObject("System.Collections.ArrayList")
        For Each x In Array("banana", "cherry", "apple") : list.Add x : Next
        list.Sort
        For Each x In list : s = s & " " & x : Next
        WScript.Echo TypeName(list), list.Count, list(0), list.Item(2) & s
        list.Reverse : list.Insert 1, "new" : list.Remove "apple" : list(0) = "first"
        WScript.Echo Join(list.ToArray(), ","), list.Contains("new"), list.IndexOf("banana", 0), list.IndexOf_3("cherry")
        On Error Resume Next
        list.RemoveAt 9
        WScript.Echo Hex(Err.Number), Err.Source, Len(Err.Description) > 0
        On Error Goto 0

        Set table = CreateObject("System.Collections.SortedList")
        table.Add "b", 2 : table.Add "a", "one" : table("c") = 3.5
        s = ""
        For Each x In table : s = s & " " & x.Key & "=" & x.Value : Next
        For Each x In table.Keys : s = s & " " & x : Next
        WScript.Echo table.Count, table.GetKey(1), table.GetByIndex(1), table("a") & s
        Set table = CreateObject("System.Collections.Hashtable")
        table.Add "x", 1
        WScript.Echo table.ContainsKey("x"), table.ContainsKey("y"), table.Item("x"), IsEmpty(table("y"))

        Set queue = CreateObject("System.Collections.Queue")
        queue.Enqueue "first" : queue.Enqueue 2
        Set stack = CreateObject("System.Collections.Stack")
        stack.Push "first" : stack.Push queue
        WScript.Echo queue.Dequeue(), queue.Count, stack.Pop() Is queue, stack.Peek(), stack.Count
        """)
    write(d + '/text.vbs', """
        Option Explicit
        Dim utf8, bytes, name, hash, node, o, aes, text
        Function HexText(data)
            Dim i
            For i = 1 To LenB(data)
                HexText = HexText & LCase(Right("0" & Hex(AscB(MidB(data, i, 1))), 2))
            Next
        End Function
        Set utf8 = CreateObject("System.Text.UTF8Encoding")
        bytes = utf8.GetBytes_4("gr" & ChrW(252) & "n")
        WScript.Echo UBound(bytes), HexText(bytes), utf8.GetString((bytes)) = "gr" & ChrW(252) & "n", utf8.GetByteCount_2("abc")
        For Each name In Array("MD5CryptoServiceProvider", "SHA1Managed", "SHA256Managed", "SHA512Managed")
            Set hash = CreateObject("System.Security.Cryptography." & name)
            WScript.Echo name, HexText(hash.ComputeHash_2((bytes)))
        Next
        Set hash = CreateObject("System.Security.Cryptography.HMACSHA256")
        hash.Key = utf8.GetBytes_4("key")
        hash.ComputeHash_2 bytes
        WScript.Echo "HMAC", HexText(hash.Hash)

        Set node = CreateObject("Msxml2.DOMDocument").createElement("n")
        node.dataType = "bin.base64"
        node.nodeTypedValue = bytes
        WScript.Echo node.text

        Set aes = CreateObject("System.Security.Cryptography.RijndaelManaged")
        aes.Key = utf8.GetBytes_4("0123456789abcdef") : aes.IV = utf8.GetBytes_4("fedcba9876543210")
        bytes = utf8.GetBytes_4("secret message")
        bytes = aes.CreateEncryptor().TransformFinalBlock((bytes), 0, LenB(bytes))
        WScript.Echo HexText(bytes), utf8.GetString(aes.CreateDecryptor().TransformFinalBlock((bytes), 0, LenB(bytes)))

        Set o = CreateObject("System.Text.StringBuilder")
        o.Append_3 "text" : o.AppendFormat_4 " {0}/{1:000}", Array("a", 7) : o.Replace "text", "TEXT"
        WScript.Echo o.ToString(), o.Length
        Set o = CreateObject("System.IO.StringWriter")
        o.Write_12 "one " : o.Write_5 2 : WScript.Echo o.GetStringBuilder().ToString()
        Set o = CreateObject("System.Random")
        text = o.Next_2(1, 7) : WScript.Echo text >= 1 And text < 7, o.Next_3(1), o.NextDouble() < 1
        """)
    write(d + '/list.js', """
        var list = new ActiveXObject("System.Collections.ArrayList"), text = "";
        list.Add(3); list.Add(1); list.Add({ name: "object" }); list.Reverse();
        for (var e = new Enumerator(list); !e.atEnd(); e.moveNext()) text += (e.item().name || e.item()) + " ";
        var utf8 = new ActiveXObject("System.Text.UTF8Encoding");
        WScript.Echo(text + list.Count, new VBArray(utf8.GetBytes_4("ab")).toArray());
        try { new ActiveXObject("System.Collections.Queue").Dequeue(); } catch (x) { WScript.Echo(x.number & 0xffff, x.message); }
        """)
    data = 'gr\u00fcn'.encode()
    hashes = ''.join('%s %s\r?\n' % (name, hashlib.new(kind, data).hexdigest()) for name, kind in (
        ('MD5CryptoServiceProvider', 'md5'), ('SHA1Managed', 'sha1'), ('SHA256Managed', 'sha256'), ('SHA512Managed', 'sha512')))
    for host in 'cscript', 'C:\\windows\\syswow64\\cscript.exe':
        expect(0, rx(r"ArrayList 3 apple cherry apple banana cherry\r?\nfirst,new,banana -1 2 -1\r?\n80131502 mscorlib -1\r?\n"
                     r"3 b 2 one a=one b=2 c=3.5 a b c\r?\n-1 0 1 -1\r?\nfirst 1 -1 first 1\s*$"),
               host, '//nologo', windows(d + '/lists.vbs'))
        expect(0, rx(r"4 6772c3bc6e -1 3\r?\n" + hashes + "HMAC " + hmac.new(b'key', data, 'sha256').hexdigest() + r"\r?\n"
                     r"Z3LDvG4=\r?\n121ced52ff960e4df20d1bebc9d36066 secret message\r?\nTEXT a/007 10\r?\none 2\r?\n-1 0 -1\s*$"),
               host, '//nologo', windows(d + '/text.vbs'))
        expect(0, rx(r"object 1 3 3 97,98\r?\n5385 Queue empty\.\s*$"), host, '//nologo', windows(d + '/list.js'))



def test_automation(d):
    """Objects for the administration: script encoder, list of networks, COM+ applications, favorites"""
    write(d + '/encode.vbs', """
        Dim fso, encoder, file
        Set fso = CreateObject("Scripting.FileSystemObject")
        Set encoder = CreateObject("Scripting.Encoder")
        For Each file In Array("plain.vbs", "plain.js")
            fso.CreateTextFile(Replace(Replace(file, ".vbs", ".vbe"), ".js", ".jse"), True).Write _
                encoder.EncodeScriptFile(Mid(file, 6), fso.OpenTextFile(file).ReadAll, 0, "")
        Next
        WScript.Echo Left(fso.OpenTextFile("plain.vbe").ReadAll, 4), InStr(fso.OpenTextFile("plain.vbe").ReadAll, "hidden")
        """)
    write(d + '/plain.vbs', 'WScript.Echo "hidden text", 6 * 7, "<@&>"\r\n')
    write(d + '/plain.js', 'var s = "hidden";\r\nWScript.Echo(s + " text", 6 * 7, "<@&>");\r\n')
    write(d + '/networks.vbs', """
        Option Explicit
        Dim manager, network, connection, count
        Set manager = GetObject("new:{DCB00C01-570F-4A9B-8D69-199FDBA5723B}")
        For Each network In manager.GetNetworks(3)
            If Len(network.GetName()) > 0 And network.GetCategory() >= 0 And network.GetCategory() <= 2 Then count = count + 1
            For Each connection In network.GetNetworkConnections()
                If connection.GetNetwork().GetName() <> network.GetName() Then WScript.Echo "wrong network"
            Next
        Next
        WScript.Echo TypeName(manager), VarType(manager.IsConnected), VarType(manager.IsConnectedToInternet), count >= 0
        """)
    write(d + '/favorites.vbs', """
        CreateObject("Shell.UIHelper").AddFavorite "http://lsw-commands.example/", "LSW: commands"
        file = CreateObject("WScript.Shell").SpecialFolders("Favorites") & "\\LSW_ commands.url"
        Set fso = CreateObject("Scripting.FileSystemObject")
        WScript.Echo InStr(fso.OpenTextFile(file).ReadAll, "URL=http://lsw-commands.example/") > 0
        fso.DeleteFile file
        """)
    write(d + '/applications.vbs', """
        Option Explicit
        Dim catalog, apps, app, i, components, component, roles, role, users, e
        Set catalog = CreateObject("COMAdmin.COMAdminCatalog")
        Set apps = catalog.GetCollection("Applications")
        Sub RemoveTest
            Dim i
            apps.Populate
            For i = apps.Count - 1 To 0 Step -1
                If apps.Item(i).Name = "LSW commands" Then apps.Remove i
            Next
            apps.SaveChanges
        End Sub
        RemoveTest
        Set app = apps.Add
        app.Value("Name") = "LSW commands" : app.Value("Activation") = 0 : app.Value("ShutdownAfter") = "5"
        WScript.Echo app.Value("ID") = app.Key, apps.SaveChanges, apps.SaveChanges
        catalog.ImportComponent "LSW commands", "Scripting.Dictionary"
        Set components = apps.GetCollection("Components", app.Key)
        components.Populate
        For Each component In components
            component.Value("Transaction") = 3
            WScript.Echo component.Name, component.Value("ApplicationID") = app.Key
        Next
        components.SaveChanges
        components.Populate
        WScript.Echo components.Count, components.Item(0).Value("JustInTimeActivation"), components.Item(0).Value("Synchronization")

        Set roles = apps.GetCollection("Roles", app.Key)
        Set role = roles.Add : role.Value("Name") = "Readers" : roles.SaveChanges
        Set users = roles.GetCollection("UsersInRole", role.Key)
        users.Add.Value("User") = "DOMAIN\\someone" : users.SaveChanges
        Set users = catalog.GetCollectionByQuery("UsersInRole", Array(app.Key, "Readers"))
        users.Populate : WScript.Echo users.Count, users.Item(0).Name

        On Error Resume Next
        catalog.InstallComponent "LSW commands", "c:\\missing\\file.dll", "", ""
        WScript.Echo Hex(Err.Number), Len(Err.Description) > 0
        Set e = catalog.GetCollection("ErrorInfo") : e.Populate
        WScript.Echo e.Count, Hex(e.Item(0).Value("ErrorCode")), e.Item(0).Value("MajorRef")
        On Error Goto 0
        RemoveTest
        apps.Populate
        For Each app In apps : WScript.Echo app.Name, app.Value("IsSystem") : Next
        WScript.Echo TypeName(CreateObject("Scripting.Dictionary"))
        """)
    for cscript in 'cscript', 'C:\\windows\\syswow64\\cscript.exe':
        expect(0, '#@~^ 0\n', cscript, '/nologo', 'encode.vbs', cwd=d)
        expect(0, 'hidden text 42 <@&>\n', cscript, '/nologo', 'plain.vbe', cwd=d)
        expect(0, 'hidden text 42 <@&>\n', cscript, '/nologo', 'plain.jse', cwd=d)
        expect(0, 'INetworkListManager 11 11 -1\n', cscript, '/nologo', 'networks.vbs', cwd=d)
        expect(0, '-1\n', cscript, '/nologo', 'favorites.vbs', cwd=d)
        expect(0, '-1 1 0\nScripting.Dictionary -1\n1 -1 3\n1 DOMAIN\\someone\n80110401 -1\n'
                  '1 80110424 c:\\missing\\file.dll\nSystem Application -1\nDictionary\n',
               cscript, '/nologo', 'applications.vbs', cwd=d)



class UpnpDevice:
    """A device for UPnP control points on 127.0.0.1, with a player as embedded device"""
    udn, player = 'uuid:5b9ba5a4-0c6e-4d5a-9f2e-1f0c1e0a0001', 'uuid:5b9ba5a4-0c6e-4d5a-9f2e-1f0c1e0a0002'
    type, player_type = 'urn:schemas-upnp-org:device:Basic:1', 'urn:example-com:device:Player:2'
    service_type = 'urn:example-com:service:Volume:1'

    def __init__(self, location='http://127.0.0.1:%d/desc.xml'):
        device = self
        self.volume, self.requests, self.subscribers, self.location = 20, [], {}, location

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def handle(self):
                with contextlib.suppress(ConnectionError):
                    super().handle()

            def answer(self, status, body=b'', **headers):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                pages = {'/desc.xml': device.description, '/volume/scpd.xml': device.scpd}
                self.answer(200, pages[self.path]().encode()) if self.path in pages else self.answer(404)

            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length'])).decode()
                device.requests.append((self.path, self.headers['SOAPACTION'], body))
                self.answer(*device.control(self.headers['SOAPACTION'].strip('"'), body))

            def do_SUBSCRIBE(self):
                if self.headers['SID'] in device.subscribers:
                    return self.answer(200, SID=self.headers['SID'], TIMEOUT='Second-1800')
                sid = 'uuid:subscription-%d' % (len(device.subscribers) + 1)
                device.subscribers[sid] = [self.headers['CALLBACK'].strip('<>'), 0]
                self.answer(200, SID=sid, TIMEOUT='Second-1800')
                threading.Thread(target=device.notify, args=(sid,)).start()

            def do_UNSUBSCRIBE(self):
                self.answer(200 if device.subscribers.pop(self.headers['SID'], None) else 412)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.ssdp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ssdp.settimeout(0.2)
        self.ssdp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.ssdp.bind(('', 1900))
        self.ssdp.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton('239.255.255.250') + socket.inet_aton('127.0.0.1'))
        self.ssdp.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton('127.0.0.1'))
        self.targets = [('upnp:rootdevice', self.udn), (self.udn, self.udn), (self.type, self.udn),
                        (self.player, self.player), (self.player_type, self.player), (self.service_type, self.player)]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.closing = False
        self.thread = threading.Thread(target=self.answer_searches, daemon=True)
        self.thread.start()

    def url(self):
        return self.location % self.server.server_port if '%d' in self.location else self.location

    def message(self, start, header, target, udn, more=''):
        usn = udn if target == udn else udn + '::' + target
        return (start + '\r\nCACHE-CONTROL: max-age=1800\r\nLOCATION: %s\r\n%s: %s\r\nUSN: %s\r\n%s\r\n'
                % (self.url(), header, target, usn, more)).encode()

    def answer_searches(self):
        while not self.closing:
            try:
                data, address = self.ssdp.recvfrom(2048)
            except TimeoutError:
                continue
            if not data.startswith(b'M-SEARCH * HTTP/1.1') or not re.search(rb'(?im)^man: *"ssdp:discover"', data):
                continue
            wanted = re.search(rb'(?im)^st: *(.*?)\r', data).group(1).decode()
            for target, udn in self.targets:
                base, _, version = target.rpartition(':')
                older = wanted.startswith(base + ':') and target.startswith('urn:') and wanted[len(base) + 1:] <= version
                if wanted in (target, 'ssdp:all') or older:
                    self.ssdp.sendto(self.message('HTTP/1.1 200 OK', 'ST', target if wanted == 'ssdp:all' else wanted, udn), address)

    def announce(self, kind):
        for target, udn in self.targets:
            self.ssdp.sendto(self.message('NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1900', 'NT', target, udn, 'NTS: ssdp:%s\r\n' % kind),
                             ('239.255.255.250', 1900))

    def description(self):
        return """<?xml version="1.0"?>
            <root xmlns="urn:schemas-upnp-org:device-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><device>
            <deviceType>%s</deviceType><friendlyName>Test &amp; more \u00fc</friendlyName><manufacturer>LSW</manufacturer>
            <modelDescription>For tests</modelDescription><modelName>Model</modelName><modelNumber>7</modelNumber>
            <UDN>%s</UDN><presentationURL>/index.html</presentationURL>
            <iconList><icon><mimetype>image/png</mimetype><width>48</width><height>48</height><depth>24</depth><url>/large.png</url></icon>
            <icon><mimetype>image/png</mimetype><width>16</width><height>16</height><depth>24</depth><url>small.png</url></icon></iconList>
            <deviceList><device><deviceType>%s</deviceType><friendlyName>Player</friendlyName><manufacturer>LSW</manufacturer>
            <modelName>Player</modelName><UDN>%s</UDN><serviceList><service><serviceType>%s</serviceType>
            <serviceId>urn:example-com:serviceId:Volume</serviceId><SCPDURL>/volume/scpd.xml</SCPDURL><controlURL>/volume/control</controlURL>
            <eventSubURL>/volume/events</eventSubURL></service></serviceList></device></deviceList></device></root>""" % (
                self.type, self.udn, self.player_type, self.player, self.service_type)

    def scpd(self):
        def argument(name, direction, variable, more=''):
            return '<argument><name>%s</name><direction>%s</direction>%s<relatedStateVariable>%s</relatedStateVariable></argument>' % (
                name, direction, more, variable)
        return """<?xml version="1.0"?><scpd xmlns="urn:schemas-upnp-org:service-1-0"><actionList>
            <action><name>SetVolume</name><argumentList>%s%s%s</argumentList></action>
            <action><name>Echo</name><argumentList>%s%s</argumentList></action><action><name>Mute</name></action></actionList>
            <serviceStateTable><stateVariable sendEvents="yes"><name>Volume</name><dataType>ui2</dataType></stateVariable>
            <stateVariable sendEvents="no"><name>Text</name><dataType>string</dataType></stateVariable>
            <stateVariable sendEvents="no"><name>Loud</name><dataType>boolean</dataType></stateVariable></serviceStateTable></scpd>""" % (
                argument('New', 'in', 'Volume'), argument('Old', 'out', 'Volume', '<retval/>'), argument('Loud', 'out', 'Loud'),
                argument('In', 'in', 'Text'), argument('Out', 'out', 'Text'))

    def control(self, action, body):
        service, action = action.split('#')
        values = dict(re.findall(r'<(?:u:)?(\w+)>([^<]*)</', body))
        if action == 'QueryStateVariable':
            result = {'return': 'a &lt;b&gt;' if values['varName'] == 'Text' else 'yes'}
        elif action == 'SetVolume' and int(values['New']) <= 100:
            result = {'Old': self.volume, 'Loud': int(int(values['New']) > 50)}
            self.volume = int(values['New'])
            for sid in list(self.subscribers):
                threading.Thread(target=self.notify, args=(sid,)).start()
        elif action == 'Echo':
            result = {'Out': values['In']}
        else:
            code, text = (601, 'Too loud') if action == 'SetVolume' else (501, 'Action Failed')
            return 500, ('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><s:Fault><faultcode>s:Client</faultcode>'
                         '<faultstring>UPnPError</faultstring><detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>%d'
                         '</errorCode><errorDescription>%s</errorDescription></UPnPError></detail></s:Fault></s:Body></s:Envelope>' % (code, text)).encode()
        return 200, ('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:%sResponse xmlns:u="%s">%s</u:%sResponse></s:Body>'
                     '</s:Envelope>' % (action, service, ''.join('<%s>%s</%s>' % (n, v, n) for n, v in result.items()), action)).encode()

    def notify(self, sid):
        if sid not in self.subscribers:
            return
        url, seq = self.subscribers[sid]
        self.subscribers[sid][1] += 1
        host, _, path = url.partition('//')[2].partition('/')
        body = ('<e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0"><e:property><Volume>%d</Volume></e:property></e:propertyset>' % self.volume).encode()
        with socket.create_connection((host.split(':')[0], int(host.split(':')[1])), 10) as s:
            s.sendall(('NOTIFY /%s HTTP/1.1\r\nHOST: %s\r\nCONTENT-TYPE: text/xml\r\nNT: upnp:event\r\nNTS: upnp:propchange\r\nSID: %s\r\n'
                       'SEQ: %d\r\nContent-Length: %d\r\n\r\n' % (path, host, sid, seq, len(body))).encode() + body)
            self.requests.append(('NOTIFY', sid, s.recv(4096).decode().split('\r\n')[0]))

    def close(self):
        self.closing = True
        self.thread.join()
        self.ssdp.close()
        self.server.shutdown()
        self.server.server_close()


def test_upnp(d):
    """Finding and controlling devices with UPnP.UPnPDeviceFinder and UPnP.DescriptionDocument"""
    write(d + '/find.vbs', """
        Option Explicit
        Dim finder, devices, device, child, service, result, args, noArgs(0), out, count
        Set finder = CreateObject("UPnP.UPnPDeviceFinder")
        Set devices = finder.FindByType(WScript.Arguments(0), 0)
        For Each device In devices
            If device.UniqueDeviceName = "%s" Or device.UniqueDeviceName = "%s" Then
                count = count + 1
                WScript.Echo device.FriendlyName, device.Type, device.IsRootDevice, device.HasChildren, device.Services.Count
            End If
        Next
        WScript.Echo count
        """ % (UpnpDevice.udn, UpnpDevice.player))
    write(d + '/control.vbs', """
        Option Explicit
        Dim device, service, result, out, args(1), noArgs(0)
        Set device = CreateObject("UPnP.UPnPDeviceFinder").FindByUDN("%s")
        WScript.Echo device.PresentationURL, device.IconURL("image/png", 16, 16, 24), device.IconURL("image/png", 64, 64, 24)
        Set device = device.Children("%s")
        WScript.Echo device.ParentDevice.ModelNumber, device.RootDevice.Children.Count, "[" & device.ModelNumber & "]"
        Set service = device.Services("urn:example-com:serviceId:Volume")
        WScript.Echo service.Id, service.ServiceTypeIdentifier, service.QueryStateVariable("Text"), service.QueryStateVariable("Loud")
        args(0) = 70
        result = service.InvokeAction("SetVolume", args, out)
        WScript.Echo result, UBound(out), out(0), VarType(out(0)), service.LastTransportStatus
        args(0) = "<&> \u00e4\u20ac"
        service.InvokeAction "Echo", args, out
        WScript.Echo out(0) = args(0)
        On Error Resume Next
        args(0) = 170 : service.InvokeAction "SetVolume", args, out : WScript.Echo Hex(Err.Number), Err.Description, service.LastTransportStatus
        args(0) = 70000 : service.InvokeAction "SetVolume", args, out : WScript.Echo Hex(Err.Number)
        service.InvokeAction "Mute", noArgs, noArgs : WScript.Echo Hex(Err.Number), Err.Description
        service.InvokeAction "None", noArgs, noArgs : WScript.Echo Hex(Err.Number)
        service.QueryStateVariable "None" : WScript.Echo Hex(Err.Number)
        """ % (UpnpDevice.udn, UpnpDevice.player))
    write(d + '/events.vbs', """
        Option Explicit
        Dim finder, search, service, args(0), out, i, log
        Sub Changed(kind, service, name, value)
            log = log & kind & " " & service.Id & " " & name & " " & value & vbLf
        End Sub
        Sub Found(device, udn, kind)
            If kind = 2 Then
                log = log & "complete" & vbLf
            ElseIf udn = "%s" Then
                log = log & kind & " " & udn & vbLf
                If kind = 0 Then
                    Set service = device.Services("urn:example-com:serviceId:Volume")
                    service.AddCallback GetRef("Changed")
                End If
            End If
        End Sub
        Function WaitFor(text)
            For i = 1 To 200
                If InStr(log, text) > 0 Then Exit For
                WScript.Sleep 50
            Next
            WScript.Echo i <= 200, text
        End Function
        Set finder = CreateObject("UPnP.UPnPDeviceFinder")
        search = finder.CreateAsyncFind("%s", 0, GetRef("Found"))
        finder.StartAsyncFind search
        WaitFor "0 uuid:"
        WaitFor "Volume Volume 20"
        args(0) = 33 : service.InvokeAction "SetVolume", args, out
        WaitFor "Volume Volume 33"
        WScript.Echo service.QueryStateVariable("Volume")
        WaitFor "complete"
        CreateObject("Scripting.FileSystemObject").CreateTextFile("ready").Close
        WaitFor "1 uuid:"
        finder.CancelAsyncFind search
        """ % (UpnpDevice.player, 'urn:example-com:device:Player:1'))
    write(d + '/document.vbs', """
        Option Explicit
        Dim document, i, result
        Sub Loaded(hr)
            result = Hex(hr)
        End Sub
        Set document = CreateObject("UPnP.DescriptionDocument")
        document.Load WScript.Arguments(0) & "/desc.xml"
        WScript.Echo document.ReadyState, document.LoadResult, document.RootDevice.Description, document.DeviceByUDN("%s").FriendlyName
        document.LoadAsync WScript.Arguments(0) & "/missing.xml", GetRef("Loaded")
        For i = 1 To 200 : If IsEmpty(result) Then WScript.Sleep 50
        Next
        WScript.Echo result, Hex(document.LoadResult), document.ReadyState
        On Error Resume Next
        document.Load WScript.Arguments(0) & "/volume/scpd.xml" : WScript.Echo Hex(Err.Number)
        """ % UpnpDevice.player)

    for cscript in 'cscript', 'C:\\windows\\syswow64\\cscript.exe':
        device = UpnpDevice()
        root = 'Test & more \u00fc %s -1 -1 0\n' % device.type
        player = 'Player %s 0 0 1\n' % device.player_type
        expect(0, root + '1\n', cscript, '/nologo', 'find.vbs', 'upnp:rootdevice', cwd=d)
        expect(0, player + '1\n', cscript, '/nologo', 'find.vbs', device.service_type, cwd=d)
        expect(0, 'http://127.0.0.1:{0}/index.html http://127.0.0.1:{0}/small.png http://127.0.0.1:{0}/large.png\n7 1 []\n'
                  'urn:example-com:serviceId:Volume {1} a <b> -1\n20 0 -1 11 200\n-1\n80040301 Too loud 500\n80040208\n'
                  '80040210 Action Failed\n80040207\n80040213\n'.format(device.server.server_port, device.service_type),
               cscript, '/nologo', 'control.vbs', cwd=d)
        expect(0, '4 0 For tests Player\n80004005 80004005 4\n80040200\n', cscript, '/nologo', 'document.vbs',
               'http://127.0.0.1:%d' % device.server.server_port, cwd=d)

        device.volume, device.requests = 20, []

        def leave():
            for i in range(6000):
                if device.closing:
                    return
                if os.path.exists(d + '/ready'):
                    device.announce('byebye')
                    return
                time.sleep(0.05)
        threading.Thread(target=leave).start()
        expect(0, '-1 0 uuid:\n-1 Volume Volume 20\n-1 Volume Volume 33\n33\n-1 complete\n-1 1 uuid:\n', cscript, '/nologo', 'events.vbs', cwd=d)
        os.unlink(d + '/ready')
        answers = [r[2] for r in device.requests if r[0] == 'NOTIFY']
        check(answers == ['HTTP/1.1 200 OK'] * 2, 'answers to events: %r' % answers)
        device.close()

    # descriptions only come from the computer that announces the device
    for location in 'http://127.0.0.2:%d/desc.xml', 'http://localhost:%d/desc.xml', 'file:///c:/desc.xml':
        device = UpnpDevice(location)
        expect(0, '\n', 'cscript', '/nologo', 'find.vbs', device.type, cwd=d)
        device.close()

def main():
    names = sys.argv[2:] or ['choice', 'more', 'tree', 'clip', 'forfiles', 'tzutil', 'lists', 'takeown', 'waitfor', 'sc', 'xcopy', 'powercfg',
                             'robocopy', 'volumes', 'delete', 'scripts', 'cmd', 'find', 'findstr', 'icacls', 'setx', 'certutil', 'shutdown', 'curl',
                             'tar', 'comp', 'replace', 'compact', 'mountvol', 'cmdkey', 'system', 'sfc', 'query', 'bitsadmin', 'ping', 'nslookup',
                             'bcdedit', 'wmic', 'wmiscripts', 'wmiobjects', 'wmiperf', 'wevtutil', 'dism', 'makecab', 'where', 'wsf', 'netstat', 'w32tm', 'doskey', 'subst',
                             'tskill', 'session', 'help', 'label', 'mshta', 'whoami', 'runas', 'accounts', 'cipher', 'eventcreate', 'auditpol', 'gpresult',
                             'regini', 'ftp', 'nbtstat', 'at', 'volume_tools', 'remote_tools', 'sdbinst', 'nltest', 'perf', 'wmievents', 'diskpart',
                             'diskimage', 'mode', 'powershell', 'msiexec', 'netsh_http', 'winhttp', 'wininet', 'mail', 'discs', 'certificates',
                             'pictures', 'player', 'dotnet', 'automation', 'upnp']
    for name in names:
        test = globals()['test_' + name]
        before = failures
        with tempfile.TemporaryDirectory(prefix='lsw-commands-') as d:
            if test.__code__.co_argcount:
                test(d)
            else:
                test()
        print('%s: %s' % (name, 'failed' if failures > before else 'fine'), flush=True)
    print('commands: %d checks, %d failures' % (checks, failures))
    return min(failures, 100)


sys.exit(main())
