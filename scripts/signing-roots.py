#!/usr/bin/env python3
"""The roots that vouch for signed programs and drivers, and for their time stamps.

Linux distributions only ship the roots for web sites.  Which ones Windows trusts for code is
published in the CCADB (https://www.ccadb.org), under the terms in CDLA-Permissive-2.0.txt.
scripts/signing-roots.txt says which of them we take, each with the SHA-256 of its certificate.

  signing-roots.py build LIST OUTPUT CSV...
      Look up the certificates in the CCADB's lists of all certificates and write a serialized
      certificate store, which Wine's crypt32 reads.  Only certificates with the right hash get in.

  signing-roots.py list REPORT.csv NOTICE.html...
      Print a new list from Microsoft's part of the CCADB,
      https://ccadb.my.salesforce-sites.com/microsoft/IncludedCACertificateReportForMSFTCSV
      It doesn't say since when a root is only trusted for older certificates or signatures.  This is in
      the "deployment notices" at https://learn.microsoft.com/security/trusted-root/release-notes,
      to be saved as <year>_<month>*.html.
"""
import base64
import csv
import datetime
import hashlib
import html
import os
import re
import struct
import sys

CODE, TIME = 'code', 'time'
OIDS = {CODE: '1.3.6.1.5.5.7.3.3', TIME: '1.3.6.1.5.5.7.3.8'}
MONTHS = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()

# property ids of a certificate (wincrypt.h)
USAGES = 9
CERTIFICATE = 32
DISALLOWED_DATE, DISALLOWED_USAGES = 104, 122
NOT_BEFORE_DATE, NOT_BEFORE_USAGES = 126, 127


def die(message):
    sys.exit('signing-roots.py: ' + message)


def der(tag, data):
    size = len(data)
    if size < 128:
        return bytes([tag, size]) + data
    octets = size.to_bytes((size.bit_length() + 7) // 8, 'big')
    return bytes([tag, 128 | len(octets)]) + octets + data


def oid(text):
    parts = [int(p) for p in text.split('.')]
    out = bytes([parts[0] * 40 + parts[1]])
    for part in parts[2:]:
        octets = [part & 127]
        while part := part >> 7:
            octets.append(part & 127 | 128)
        out += bytes(reversed(octets))
    return der(6, out)


def usages(names):
    return der(0x30, b''.join(oid(OIDS[n]) for n in names))


def filetime(date):
    days = (date - datetime.date(1601, 1, 1)).days
    return struct.pack('<Q', days * 86400 * 10**7)


def prop(number, data):
    return struct.pack('<III', number, 1, len(data)) + data


class Root:
    """A line of the list:  SHA-256 USAGE[<DATE]... [until=DATE]  # name
    code<DATE: only certificates for code that have been issued before that day
    until=DATE: only what has been signed before that day, according to a time stamp"""

    def __init__(self, sha256, dates, until=None, name=''):
        self.sha256, self.dates, self.until, self.name = sha256, dates, until, name

    @classmethod
    def parse(cls, line):
        fields, _, name = line.partition('#')
        sha256, *fields = fields.split()
        dates, until = {}, None
        for field in fields:
            m = re.fullmatch(r'(code|time)(?:<(\S+))?|until=(\S+)', field)
            if not m or not re.fullmatch('[0-9A-F]{64}', sha256):
                raise ValueError(line)
            if m[1]:
                dates[m[1]] = m[2] and datetime.date.fromisoformat(m[2])
            else:
                until = datetime.date.fromisoformat(m[3])
        if not dates:
            raise ValueError(line)
        return cls(sha256, dates, until, name.strip())

    def __str__(self):
        fields = [n + (f'<{d}' if d else '') for n, d in self.dates.items()]
        if self.until:
            fields.append(f'until={self.until}')
        return f'{self.sha256} {" ".join(fields)}  # {self.name}'

    def serialize(self, certificate):
        """The certificate, followed by its properties.  crypt32 stops at a property that it can't
        read, and a root without usages isn't trusted, so these come last."""
        out = prop(CERTIFICATE, certificate)
        limited = {n: d for n, d in self.dates.items() if d}
        if limited:
            # there is only one date for all usages
            out += prop(NOT_BEFORE_USAGES, usages(limited))
            out += prop(NOT_BEFORE_DATE, filetime(min(limited.values())))
        if self.until:
            out += prop(DISALLOWED_USAGES, usages(self.dates))
            out += prop(DISALLOWED_DATE, filetime(self.until))
        return out + prop(USAGES, usages(self.dates))


def build(list_file, output, *csv_files):
    with open(list_file, encoding='utf-8') as f:
        try:
            roots = [Root.parse(line) for line in f if line.strip() and line[0] != '#']
        except ValueError as e:
            die(f'{list_file}: can\'t read this line: {e}')
    wanted = {root.sha256 for root in roots}
    found = {}
    csv.field_size_limit(1 << 24)
    for name in csv_files:
        with open(name, encoding='utf-8-sig', newline='') as f:
            for row in csv.reader(f):
                for pem in row:
                    m = re.search('-----BEGIN CERTIFICATE-----([^-]+)-----END CERTIFICATE-----', pem)
                    if not m:
                        continue
                    data = base64.b64decode(m[1])
                    sha256 = hashlib.sha256(data).hexdigest().upper()
                    if sha256 in wanted:
                        found[sha256] = data
    if not found:
        die('none of the certificates is in ' + ' '.join(csv_files))
    for root in roots:
        if root.sha256 not in found:
            print(f'signing-roots.py: warning: the CCADB has no certificate {root.sha256} ({root.name}), '
                  'programs signed below it will not be trusted', file=sys.stderr)
    data = b'\0\0\0\0CERT' + b''.join(r.serialize(found[r.sha256]) for r in roots if r.sha256 in found)
    data += struct.pack('<III', 0, 0, 0)
    with open(output + '.new', 'wb') as f:
        f.write(data)
    os.replace(output + '.new', output)
    print(f'{output}: {len(found)} of {len(roots)} roots')


def notice(name):
    """Yields (date, heading, lines below it) for the sections of a deployment notice."""
    m = re.match(r'(\d{4})_([a-z]{3})', os.path.basename(name))
    if not m or m[2] not in MONTHS:
        die(f'{name}: the name should start with the date of the notice, e.g. 2025_sep')
    date = datetime.date(int(m[1]), MONTHS.index(m[2]) + 1, 1)
    with open(name, encoding='utf-8', errors='replace') as f:
        text = re.sub(r'(?s)<(script|style).*?</\1>', '', f.read())
    text = text[max(text.find('<h1'), 0):]
    text = re.sub(r'(?i)</(p|li|h\d|tr|ul|ol|div)>|<br ?/?>', '\n', text)
    text = html.unescape(re.sub('<[^>]+>', '', text))
    # the dates are the first of the month unless the notice says otherwise
    m = re.search(r'NotBefore date is set to (\w{3})\w* (\d+), (\d{4})', text)
    if m:
        date = datetime.date(int(m[3]), MONTHS.index(m[1].lower()) + 1, int(m[2]))
    heading, lines = '', []
    for line in text.split('\n'):
        line = ' '.join(line.split())
        if re.search(r'\b[0-9A-Fa-f]{40}\b|\b[0-9A-Fa-f]{64}\b', line):
            lines.append(line)
        elif re.search(r'(?i)\bthis release will\b', line):
            yield date, heading, lines
            heading, lines = line.lower(), []
    yield date, heading, lines


def limited_usages(heading):
    """The usages that the heading of a list of roots is about."""
    ret = [n for n, pattern in ((CODE, 'code ?sign'), (TIME, r'time-?\s?stamp')) if re.search(pattern, heading)]
    if ret or re.search('server|client|tls|ocsp|smime|email|document|encrypting|efs|ip |ipsec', heading):
        return ret
    return [CODE, TIME]


def make_list(report, *notices):
    not_before, disabled = {}, {}
    events = [e for name in notices for e in notice(name)]
    for date, heading, lines in sorted(events, key=lambda e: e[0]):
        for hashed in re.findall('[0-9A-F]{40,64}', ' '.join(lines).upper()):
            dates = not_before.setdefault(hashed, {})
            if 'notbefore' in heading and re.search('remove', heading):
                dates.clear()
            elif 'notbefore' in heading:
                for usage in limited_usages(heading):
                    dates.setdefault(usage, date)
            elif 'will disable' in heading:
                disabled.setdefault(hashed, date)
    with open(report, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    roots = []
    for row in rows:
        have = row['Microsoft EKUs'].split(';')
        names = [n for n, eku in ((CODE, 'Code Signing'), (TIME, 'Time Stamping')) if eku in have]
        if not names:
            continue
        hashes = [row['SHA-1 Fingerprint'].upper(), row['SHA-256 Fingerprint'].upper()]
        dates = {n: next((not_before[h][n] for h in hashes if n in not_before.get(h, {})), None) for n in names}
        until = next((disabled[h] for h in hashes if h in disabled), None)
        name = row['CA Common Name or Certificate Name']
        status = row['Microsoft Status']
        if status not in ('Included', 'NotBefore', 'Disabled'):
            die(f'{report}: unknown status "{status}" of {name}')
        if status == 'Disabled' and not until or status == 'NotBefore' and not any(dates.values()):
            print(f'left out, no date is known: {status} {hashes[1]} {name}', file=sys.stderr)
            continue
        roots.append(Root(hashes[1], dates, until if status == 'Disabled' else None, name))
    print('# The roots that Windows trusts for signed code (code) and time stamps (time), made by\n'
          '# scripts/signing-roots.py, which also explains the format.  From the Common CA Database,\n'
          '# https://www.ccadb.org, under the terms in CDLA-Permissive-2.0.txt.\n'
          f'# {len(roots)} roots, {datetime.date.today()}')
    for root in sorted(roots, key=lambda r: (r.name.lower(), r.sha256)):
        print(root)


if __name__ == '__main__':
    commands = {'build': (build, 3), 'list': (make_list, 2)}
    function, count = commands.get(sys.argv[1] if len(sys.argv) > 1 else '', (None, 0))
    if not function or len(sys.argv) - 2 < count:
        die('see the start of this file for how to use it')
    function(*sys.argv[2:])
