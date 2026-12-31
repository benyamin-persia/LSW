#!/usr/bin/env python3
"""Microsoft's OpenSSH as a service that programs of the same prefix log on to.

    openssh.py <lsw> <directory of OpenSSH-Win64>

The prefix must not have a service with the name sshd.
"""
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

lsw, programs = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
prefix = os.environ.get('LSW_PREFIX') or os.path.expanduser('~/.local/share/lsw/prefix')
folder = prefix + '/drive_c/ProgramData/ssh'
user, password, port = 'lsw_ssh_user', 'Ssh pass 1', 2222
checks = failures = 0


def check(condition, text):
    global checks, failures
    checks += 1
    if not condition:
        failures += 1
        print('failed: ' + text, flush=True)


def windows(path):
    return 'Z:' + path.replace('/', '\\')


def run(*args, stdin=b'', env=None, timeout=120):
    """Returns the exit code and what the program has written."""
    child = subprocess.run([lsw, *args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                           env=dict(os.environ, **(env or {})))
    text = child.stdout + re.sub(rb'^(lsw|wineserver|fsync|ntsync): .*\n', b'', child.stderr, flags=re.M)
    text = re.sub(rb'^Warning: Permanently added.*\n', b'', text, flags=re.M)
    return child.returncode, text.decode('cp437').replace('\r\n', '\n')


def state():
    found = re.search(r'STATE +: \d +(\w+)', run('sc', 'query', 'sshd')[1])
    return found[1] if found else 'no service'


def wait_for_state(name):
    for i in range(60):
        if state() == name: return
        time.sleep(0.5)
    check(False, 'the service is %s instead of %s' % (state(), name))


def terminal(lines, *args, env):
    """What somebody sees who types lines into a terminal."""
    master, slave = pty.openpty()
    child = subprocess.Popen([lsw, *args], stdin=slave, stdout=slave, stderr=slave, env=dict(os.environ, TERM='xterm', **env))
    os.close(slave)
    out, lines, end, quiet = b'', list(lines), time.time() + 90, time.time() + 6
    while time.time() < end:
        if select.select([master], [], [], 0.1)[0]:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data: break
            out += data
            quiet = time.time() + 2
        elif child.poll() is not None:
            break
        elif lines and time.time() > quiet and b'>' in out:
            os.write(master, lines.pop(0).encode() + b'\r')
            quiet = time.time() + 2
    child.kill()
    os.close(master)
    text = re.sub(r'\x1b(\[[0-9;?]*[a-zA-Z]|\][^\x07]*\x07)', '', out.decode('utf-8', 'replace'))
    return child.wait(), text.replace('\r', '')


def test(d):
    if state() != 'no service': sys.exit('there is a service sshd already')
    name = run('whoami')[1].strip()
    own = name.split('\\')[1]
    ssh = programs + '/ssh.exe'

    def options(key):
        ret = ['-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=NUL', '-F', 'NUL']
        return ret + (['-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-i', windows(d + '/key')] if key else
                      ['-o', 'PubkeyAuthentication=no', '-o', 'NumberOfPasswordPrompts=1'])

    # it makes its folder and the keys of the computer
    code, text = run('sc', 'create', 'sshd', 'binPath=', '"%s" -p %d' % (windows(programs + '/sshd.exe'), port), 'start=', 'demand')
    check(code == 0, 'sc create: %d %s' % (code, text))
    run('sc', 'start', 'sshd')
    wait_for_state('RUNNING')
    code, text = run('icacls', 'C:\\ProgramData\\ssh')
    for entry in ('NT AUTHORITY\\SYSTEM:(OI)(CI)(F)', 'BUILTIN\\Administrators:(OI)(CI)(F)', 'NT AUTHORITY\\Authenticated Users:(OI)(CI)(RX)'):
        check(entry in text, 'no %s in %s' % (entry, text))
    check(os.path.exists(folder + '/ssh_host_ed25519_key') and os.path.exists(folder + '/sshd_config'), 'no keys or settings in the folder')

    # the user who has started LSW is an administrator, whose keys are in a file for all of them
    code, text = run(programs + '/ssh-keygen.exe', '-q', '-t', 'ed25519', '-N', '', '-f', windows(d + '/key'))
    check(code == 0, 'ssh-keygen: %d %s' % (code, text))
    keys = folder + '/administrators_authorized_keys'
    shutil.copy(d + '/key.pub', keys)
    run('icacls', 'C:\\ProgramData\\ssh\\administrators_authorized_keys', '/inheritance:r', '/grant:r', '*S-1-5-18:F', '*S-1-5-32-544:F')
    remote = [ssh, '-p', str(port), *options(True), own + '@127.0.0.1']
    code, text = run(*remote, 'whoami& echo %SSH_CONNECTION%& exit 7')
    check(code == 7 and re.fullmatch(r'%s\n127\.0\.0\.1 \d+ 127\.0\.0\.1 %d\n' % (re.escape(name), port), text, re.I), 'command: %d %r' % (code, text))
    data = b'line\r\n' * 50000
    code, text = run(*remote, 'findstr line', stdin=data)
    check(code == 0 and len(text) == 250000, 'input: %d, %d characters' % (code, len(text)))
    code, text = run(ssh, '-p', str(port), *options(True), 'nobody@127.0.0.1', 'whoami')
    check(code == 255 and 'Permission denied' in text, 'unknown user: %d %r' % (code, text))

    # files
    with open(programs + '/libcrypto.dll', 'rb') as f: data = f.read()
    with open(d + '/large', 'wb') as f: f.write(data)
    home = prefix + '/drive_c/users/' + own
    with open(d + '/batch', 'w') as f:
        f.write('mkdir lsw_ssh\nput %s lsw_ssh/a\nrename lsw_ssh/a lsw_ssh/b\nls -l lsw_ssh\nget lsw_ssh/b %s\nrm lsw_ssh/b\nrmdir lsw_ssh\n'
                % ('Z:' + d + '/large', 'Z:' + d + '/back'))
    code, text = run(programs + '/sftp.exe', '-P', str(port), *options(True), '-b', windows(d + '/batch'), own + '@127.0.0.1')
    check(code == 0 and str(len(data)) in text, 'sftp: %d %s' % (code, text))
    with open(d + '/back', 'rb') as f: check(f.read() == data, 'sftp has changed the file')
    check(not os.path.exists(home + '/lsw_ssh'), 'the folder is still there')
    code, text = run(programs + '/scp.exe', '-P', str(port), *options(True), windows(d + '/large'), own + '@127.0.0.1:lsw_ssh_copy')
    check(code == 0, 'scp: %d %s' % (code, text))
    with open(home + '/lsw_ssh_copy', 'rb') as f: check(f.read() == data, 'scp has changed the file')
    os.unlink(home + '/lsw_ssh_copy')

    # a tunnel, through which the next connection goes
    tunnel = subprocess.Popen([lsw, ssh, '-p', str(port), *options(True), '-N', '-L', '%d:127.0.0.1:%d' % (port + 1, port), own + '@127.0.0.1'],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for i in range(20):
        time.sleep(1)
        code, text = run(ssh, '-p', str(port + 1), *options(True), own + '@127.0.0.1', 'echo through the tunnel')
        if code != 255: break
    check(code == 0 and text == 'through the tunnel\n', 'tunnel: %d %r' % (code, text))
    tunnel.kill()
    tunnel.wait()

    # another user, with a password
    code, text = run('net', 'user', user, password, '/add')
    check(code == 0, 'net user: %d %s' % (code, text))
    with open(d + '/ask.cmd', 'w') as f: f.write('@echo %LSW_SSH_PASSWORD%\r\n')
    env = {'SSH_ASKPASS': windows(d + '/ask.cmd'), 'SSH_ASKPASS_REQUIRE': 'force', 'LSW_SSH_PASSWORD': password}
    remote = [ssh, '-p', str(port), *options(False), user + '@127.0.0.1']
    code, text = run(*remote, 'whoami& cd& echo %APPDATA%& net session', env=env)
    lines = text.split('\n')
    check(code == 2 and lines[0].lower().endswith('\\' + user) and re.match(r'(C:\\users\\%s.*)\n\1\\AppData\\Roaming\n' % user, '\n'.join(lines[1:]), re.I)
          and 'System error 5' in text, 'another user: %d %r' % (code, text))
    code, text = run(*remote, 'whoami', env=dict(env, LSW_SSH_PASSWORD='wrong'))
    check(code == 255 and 'Permission denied' in text, 'wrong password: %d %r' % (code, text))
    code, text = terminal(['echo typed %USERNAME%', 'exit 5'], remote[0], '-tt', *remote[1:], env=env)
    check(code == 5 and '\ntyped %s\n' % user in text, 'terminal: %d %r' % (code, text))

    run('sc', 'stop', 'sshd')
    wait_for_state('STOPPED')


def clean_up():
    run('sc', 'stop', 'sshd')
    run('sc', 'delete', 'sshd')
    if user in run('net', 'user')[1]:
        run('net', 'user', user, '/delete')
        profiles = r'HKLM\Software\Microsoft\Windows NT\CurrentVersion\ProfileList'
        for sid, path in re.findall(r'\\(S-1-5-21-[-\d]+)\n(?:    .*\n)*?    ProfileImagePath +REG_EXPAND_SZ +(.*)\n', run('reg', 'query', profiles, '/s')[1]):
            if user not in path: continue
            for i in range(50):
                if run('reg', 'query', 'HKU\\' + sid)[0]: break
                time.sleep(0.2)
            run('reg', 'delete', profiles + '\\' + sid, '/f')
            run('cmd', '/c', 'rmdir', '/s', '/q', path)
    if not had_folder: shutil.rmtree(folder, ignore_errors=True)


# services only run as long as a normal program does
had_folder = os.path.exists(folder)
keep = subprocess.Popen([lsw, 'cmd', '/c', 'pause'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
with tempfile.TemporaryDirectory(prefix='lsw-ssh-') as directory:
    try:
        test(directory)
    finally:
        clean_up()
        keep.stdin.close()
        keep.wait()
print('openssh: %d checks, %d failures' % (checks, failures))
sys.exit(bool(failures))
