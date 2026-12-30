#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Make the signed programs for the tests "ci" and "signing": cifiles.py PROGRAM OUTPUT-DIRECTORY

Each is a copy of PROGRAM with a signature (Authenticode: PKCS #7 with the digest of the file) that is right or wrong in
its own way.  The certificates are made here too.  expected.txt says what the check has to find:

    name status algorithm subject time subject-of-the-stamp

trust.txt says the same for WinVerifyTrust(), with different lists of the roots that vouch for programs, each in a directory:

    directory name error (1: any)"""
import datetime, hashlib, importlib.util, os, struct, sys
from msix import der, oid, openssl, SPC_INDIRECT_DATA

DATA, SIGNED_DATA = oid('1.2.840.113549.1.7.1'), oid('1.2.840.113549.1.7.2')
CONTENT_TYPE, DIGEST, SIGNING_TIME, COUNTERSIGNATURE = (oid('1.2.840.113549.1.9.%d' % i) for i in (3, 4, 5, 6))
TOKEN, TOKEN_INFO = oid('1.3.6.1.4.1.311.3.3.1'), oid('1.2.840.113549.1.9.16.1.4')
NESTED = oid('1.3.6.1.4.1.311.2.4.1')
CODE_SIGNING, TIME_STAMPING, SERVER, LIFETIME = ('1.3.6.1.5.5.7.3.3', '1.3.6.1.5.5.7.3.8', '1.3.6.1.5.5.7.3.1',
                                                 '1.3.6.1.4.1.311.10.3.13')
HASHES = {'md5': ('1.2.840.113549.2.5', 0x8003), 'sha1': ('1.3.14.3.2.26', 0x8004),
          'sha256': ('2.16.840.1.101.3.4.2.1', 0x800c), 'sha384': ('2.16.840.1.101.3.4.2.2', 0x800d),
          'sha512': ('2.16.840.1.101.3.4.2.3', 0x800e)}
RSA = der(0x30, oid('1.2.840.113549.1.1.1'), der(5))
OK, INVALID_FORMAT, INVALID_HASH, REVOKED, EXPIRED, INVALID_SIGNATURE = (0, 0xc000007b, 0xc0000428, 0xc0000603, 0xc0000605,
                                                                         0xc000a000)
TRUST = {OK: 0, REVOKED: 0x800b0111, EXPIRED: 0x800b0101}
NO_SIGNATURE, UNKNOWN_FORM, BAD_DIGEST, BAD_SIGNATURE = 0x800b0100, 0x800b0003, 0x80096010, 0x80096004
ANY_ERROR = 1
UNTRUSTED, CHAINING, WRONG_USAGE, NO_AUTHORITY = 0x800b0109, 0x800b010a, 0x800b0110, 0x80096019


def signing_roots():
    """scripts/signing-roots.py"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'scripts', 'signing-roots.py')
    spec = importlib.util.spec_from_file_location('signing_roots', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def number(value):
    return der(2, value.to_bytes(value.bit_length() // 8 + 1, 'big'))


def algorithm(name):
    return der(0x30, oid(HASHES[name][0]), der(5))


def digest(name, data):
    return hashlib.new(name, data).digest()


def utc(year, month=1):
    return der(0x17, b'%02d%02d01000000Z' % (year % 100, month))


def name(text):
    return der(0x30, der(0x31, der(0x30, oid('2.5.4.10'), der(0x0c, b'LSW'))),
               der(0x31, der(0x30, oid('2.5.4.3'), der(0x0c, text.encode()))))


class Certificate:
    serial = 0x5000

    def __init__(self, directory, subject, issuer=None, usages=(), years=(2010, 2049), curve=False, authority=False):
        self.name, self.curve, self.years = subject, curve, years
        self.key = os.path.join(directory, subject.replace(' ', '-') + '.key')
        self.issuer = issuer or self
        Certificate.serial += 1
        self.serial = Certificate.serial
        if curve:
            openssl('genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256', '-out', self.key)
        else:
            openssl('genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-out', self.key)
        extensions = [der(0x30, oid('2.5.29.19'), der(1, b'\xff'), der(4, der(0x30, *[der(1, b'\xff')] * (authority or not issuer))))]
        if usages:
            extensions.append(der(0x30, oid('2.5.29.37'), der(4, der(0x30, *map(oid, usages)))))
        self.tbs = der(0x30, der(0xa0, number(2)), number(self.serial), self.issuer.signature_algorithm(),
                       name(self.issuer.name), der(0x30, utc(years[0]), utc(years[1])), name(subject),
                       openssl('pkey', '-in', self.key, '-pubout', '-outform', 'DER'), der(0xa3, der(0x30, *extensions)))
        self.der = der(0x30, self.tbs, self.issuer.signature_algorithm(), der(3, b'\0' + self.issuer.sign('sha256', self.tbs)))

    def signature_algorithm(self):
        if self.curve:
            return der(0x30, oid('1.2.840.10045.4.3.2'))
        return der(0x30, oid('1.2.840.113549.1.1.11'), der(5))

    def sign(self, hash, data):
        return openssl('dgst', '-' + hash, '-sign', self.key, data=data)

    def signer_info(self, hash, attributes, unsigned=b''):
        """the signature of some attributes; returns also what a countersignature is about"""
        attributes = b''.join(sorted(attributes))
        signature = self.sign(hash, der(0x31, attributes))
        info = der(0x30, number(1), der(0x30, name(self.issuer.name), number(self.serial)), algorithm(hash),
                   der(0xa0, attributes), der(0x30, oid('1.2.840.10045.2.1')) if self.curve else RSA, der(4, signature),
                   der(0xa1, unsigned(signature)) if callable(unsigned) else b'')
        return info


def attribute(type, *values):
    return der(0x30, type, der(0x31, *values))


def message(version, hash, content, certificates, signer):
    return der(0x30, SIGNED_DATA, der(0xa0, der(0x30, number(version), der(0x31, algorithm(hash)), content,
                                                der(0xa0, *[c.der for c in certificates]), der(0x31, signer))))


def countersignature(stamper, time, hash='sha1', claim=None):
    """the older time stamps; with claim, somebody has changed the time"""
    def make(signature):
        def attributes(t):
            return [attribute(CONTENT_TYPE, DATA), attribute(SIGNING_TIME, t),
                    attribute(DIGEST, der(4, digest(hash, signature)))]
        info = stamper.signer_info(hash, attributes(time))
        if claim:
            info = info.replace(time, claim)
        return attribute(COUNTERSIGNATURE, info)
    return make


def token_message(stamper, time, hash, data, *optional, type=TOKEN_INFO):
    """a time stamp as in RFC 3161"""
    info = der(0x30, number(1), oid('1.2.3.4'), der(0x30, algorithm(hash), der(4, digest(hash, data))), number(77),
               der(0x18, time), *optional)
    attributes = [attribute(CONTENT_TYPE, type), attribute(DIGEST, der(4, digest(hash, info)))]
    return message(3, hash, der(0x30, type, der(0xa0, der(4, info))), [stamper], stamper.signer_info(hash, attributes))


def token(stamper, time, hash='sha256', other=b''):
    """the same as an attribute; with other, for some other signature"""
    return lambda signature: attribute(TOKEN, token_message(stamper, time, hash, other or signature))


class Program:
    def __init__(self, data):
        data = bytearray(data)
        data += bytes(-len(data) % 8)
        self.header = struct.unpack_from('<I', data, 0x3c)[0] + 24
        self.directory = self.header + (144 if data[self.header:self.header + 2] == b'\x0b\2' else 128)
        assert data[self.directory:self.directory + 8] == bytes(8)
        self.data = data

    def digest(self, hash):
        return digest(hash, self.data[:self.header + 64] + self.data[self.header + 68:self.directory] +
                      self.data[self.directory + 8:])

    kind = der(0x30, oid('1.3.6.1.4.1.311.2.1.15'), der(0x30, der(3, b'\0'), der(0xa0, der(0xa2, der(0x80)))))

    def signature(self, signer, others=(), hash='sha256', unsigned=b'', file_digest=None, wrong_content=None):
        def content(d):
            return self.kind + der(0x30, algorithm(hash), der(4, d))
        inner = content(file_digest or self.digest(hash))
        info = signer.signer_info(hash, [attribute(CONTENT_TYPE, SPC_INDIRECT_DATA), attribute(DIGEST, der(4, digest(hash, inner)))],
                                  unsigned)
        return message(1, hash, der(0x30, SPC_INDIRECT_DATA, der(0xa0, der(0x30, content(wrong_content) if wrong_content else inner))),
                       [signer, *others], info)

    def signed(self, *signatures, behind=b''):
        table = b''
        for data in signatures:
            size = 8 + len(data)
            data += bytes(-size % 8)
            table += struct.pack('<IHH', 8 + len(data), 0x200, 2) + data
        out = bytearray(self.data)
        struct.pack_into('<II', out, self.directory, len(out), len(table))
        struct.pack_into('<I', out, self.header + 64, 0x12345678)   # not part of the digest
        return out + table + behind


class Installer(Program):
    """an MSI file, [MS-CFB]: names with the data of the streams, or with a dict for a storage"""
    kind = der(0x30, oid('1.3.6.1.4.1.311.2.1.30'), der(0x30, number(1), der(4, bytes.fromhex('f1100c0000000000c000000000000046')),
                                                       *[number(0)] * 5))
    CLASS = bytes.fromhex('84100c0000000000c000000000000046')
    SIGNATURE, METADATA = '\5DigitalSignature', '\5MsiDigitalSignatureEx'

    def __init__(self, content, metadata=None):
        self.content, self.metadata = content, metadata

    def entry(self, name, data):
        """class or size, state bits, and times"""
        if not name:
            return self.CLASS + struct.pack('<I', 5)
        times = struct.pack('<QQ', len(name) << 50, len(name) << 51)
        return (bytes(range(16)) + struct.pack('<I', 6) if isinstance(data, dict) else struct.pack('<II', len(data), 0)) + times

    def walk(self, name, data, metadata):
        """what the digests are of: the names in the order of their bytes"""
        own = self.entry(name, data)
        out = name.encode('utf-16le') + own if metadata else b''
        if not isinstance(data, dict):
            return out or data
        for child in sorted(data, key=lambda n: n.encode('utf-16le')):
            out += self.walk(child, data[child], metadata)
        return out if metadata else out + own[:16]

    def digest(self, hash):
        first = digest(self.metadata, self.walk('', self.content, True)) if self.metadata else b''
        return digest(hash, first + self.walk('', self.content, False))

    def signed(self, signature):
        content = {**self.content, self.SIGNATURE: signature}
        if self.metadata:
            content[self.METADATA] = digest(self.metadata, self.walk('', self.content, True))
        return self.file(content)

    def file(self, content):
        NONE, END = 0xffffffff, 0xfffffffe
        entries, sectors, fat, small, small_fat = [], [], [], [], []

        def store(data, sectors, fat, size):
            first = len(sectors)
            sectors += [data[i:i + size].ljust(size, b'\0') for i in range(0, len(data), size)]
            fat += [*range(first + 1, len(sectors)), END]
            return first

        def tree(names, content):
            """all entries are black, so it has to be balanced only as well as it can"""
            if not names:
                return NONE
            index, middle = len(entries), len(names) // 2
            entries.append(None)
            name, data = names[middle], content[names[middle]]
            children, start, size = NONE, 0, 0
            left, right = tree(names[:middle], content), tree(names[middle + 1:], content)
            if isinstance(data, dict):
                children = order(data)
            else:
                size = len(data)
                start = store(data, small, small_fat, 64) if size < 4096 else store(data, sectors, fat, 512)
            add(index, name, data, left, right, children, start, size)
            return index

        def order(content):
            return tree(sorted(content, key=lambda n: (len(n), n.upper())), content)

        def add(index, name, data, left, right, children, start, size):
            own, text = self.entry(name, data), (name or 'Root Entry').encode('utf-16le')
            if not name:
                own += bytes(16)
            elif not isinstance(data, dict):
                own = bytes(16) + own[4:]
            entries[index] = text.ljust(64, b'\0') + struct.pack(
                '<HBBIII', len(text) + 2, 5 if not name else 1 if isinstance(data, dict) else 2, 1, left, right, children
            ) + own + struct.pack('<IQ', start, size)

        entries.append(None)
        children = order(content)
        together = b''.join(small)
        add(0, '', content, NONE, NONE, children, store(together, sectors, fat, 512), len(together))
        directory = store(b''.join(entries).ljust(-(-len(entries) // 4) * 512, b'\0'), sectors, fat, 512)
        table = struct.pack('<%dI' % len(small_fat), *small_fat)
        small_table = store(table.ljust(-(-len(table) // 512) * 512, b'\xff'), sectors, fat, 512)
        count = next(n for n in range(1, 110) if n * 128 >= len(fat) + n)
        first = len(sectors)
        fat += [0xfffffffd] * count
        table = struct.pack('<%dI' % len(fat), *fat).ljust(count * 512, b'\xff')
        return bytearray(bytes.fromhex('d0cf11e0a1b11ae1') + bytes(16) + struct.pack(
            '<HHHHH6xIIIIIIIII', 0x3e, 3, 0xfffe, 9, 6, 0, count, directory, 0, 4096, small_table, -(-len(small_fat) // 128), END, 0
        ) + struct.pack('<109I', *range(first, first + count), *[NONE] * (109 - count)) + b''.join(sectors) + table)


def filetime(year, month):
    delta = datetime.datetime(year, month, 1) - datetime.datetime(1601, 1, 1)
    return delta.days * 86400 * 10**7


def main(source, directory):
    os.makedirs(directory, exist_ok=True)
    with open(source, 'rb') as f:
        program = Program(f.read())
    root = Certificate(directory, 'LSW Test Root')
    foreign = Certificate(directory, 'LSW Foreign Root')
    middle = Certificate(directory, 'LSW Test CA', root, authority=True)
    signer = Certificate(directory, 'LSW Test Signer', middle, [CODE_SIGNING])
    curve = Certificate(directory, 'LSW Test Curve', middle, [CODE_SIGNING], curve=True)
    old = Certificate(directory, 'LSW Test Old', middle, [CODE_SIGNING], years=(2015, 2018))
    lifetime = Certificate(directory, 'LSW Test Lifetime', middle, [CODE_SIGNING, LIFETIME], years=(2015, 2018))
    server = Certificate(directory, 'LSW Test Server', middle, [SERVER])
    anything = Certificate(directory, 'LSW Test Anything', middle)
    stranger = Certificate(directory, 'LSW Foreign Signer', foreign, [CODE_SIGNING])
    usurper = Certificate(directory, 'LSW Test Usurper', signer, [CODE_SIGNING])   # its issuer isn't an authority
    banned = Certificate(directory, 'LSW Test Banned', middle, [CODE_SIGNING])
    stamper = Certificate(directory, 'LSW Test Clock', root, [TIME_STAMPING], years=(2014, 2024))
    false_stamper = Certificate(directory, 'LSW Foreign Clock', foreign, [TIME_STAMPING], years=(2014, 2024))
    for file, cert in (('test', root), ('foreign', foreign), ('test-banned', banned), ('ca', middle), ('signer', signer),
                       ('server', server), ('usurper', usurper), ('clock', stamper)):
        with open(os.path.join(directory, file + '.cer'), 'wb') as f:
            f.write(cert.der)

    expected, trust = [], []

    def add(name, data, status, hash='', subject='', time=0, clock='', error=None):
        with open(os.path.join(directory, name), 'wb') as f:
            f.write(data)
        trust.append(('normal', name, TRUST[status] if error is None else error))
        expected.append('%s;%x;%x;%s;%x;%s\r\n' % (name, status, HASHES[hash][1] if hash else 0, subject, time, clock))

    def sign(cert, *others, **args):
        return program.signature(cert, [middle, *others], **args)

    t2017, late, before = utc(2017, 3), utc(2019, 3), filetime(2017, 3)
    add('unsigned.exe', program.data, INVALID_HASH, error=NO_SIGNATURE)
    add('text.exe', b'This is not a program. ' * 100, INVALID_FORMAT, error=UNKNOWN_FORM)
    add('tiny.exe', b'MZ', INVALID_FORMAT, error=ANY_ERROR)
    add('good.exe', program.signed(sign(signer)), OK, 'sha256', signer.name)
    add('sha1.exe', program.signed(sign(signer, hash='sha1')), OK, 'sha1', signer.name)
    add('sha384.exe', program.signed(sign(signer, hash='sha384')), OK, 'sha384', signer.name)
    add('sha512.exe', program.signed(sign(signer, hash='sha512')), OK, 'sha512', signer.name)
    add('md5.exe', program.signed(sign(signer, hash='md5')), INVALID_HASH, error=0)   # as in Windows without a policy
    add('curve.exe', program.signed(sign(curve)), OK, 'sha256', curve.name)
    add('two.exe', program.signed(sign(old, hash='sha1'), sign(signer)), OK, 'sha256', signer.name, error=TRUST[EXPIRED])
    add('nested.exe', program.signed(sign(signer, hash='sha1', unsigned=lambda s: attribute(NESTED, sign(curve)))), OK, 'sha256',
        curve.name)
    # the digest in the inner signature is wrong, but the outer one is good
    add('half.exe', program.signed(sign(signer, hash='sha1', unsigned=lambda s: attribute(NESTED, sign(
        curve, file_digest=bytes(32))))), OK, 'sha1', signer.name)

    changed = program.signed(sign(signer))
    changed[program.directory + 200] ^= 1
    add('changed.exe', changed, INVALID_HASH, 'sha256', error=BAD_DIGEST)
    add('behind.exe', program.signed(sign(signer), behind=b'something more..'), INVALID_HASH, error=ANY_ERROR)
    # somebody writes the digest of another program into a signature that is right
    add('swapped.exe', program.signed(sign(signer, file_digest=bytes(32), wrong_content=program.digest('sha256'))),
        INVALID_SIGNATURE, 'sha256', error=BAD_SIGNATURE)
    broken = sign(signer)
    broken = broken[:-20] + bytes(20)
    add('broken.exe', program.signed(broken), INVALID_SIGNATURE, 'sha256', error=BAD_SIGNATURE)
    add('short.exe', program.signed(sign(signer)[:-300]), INVALID_HASH, error=ANY_ERROR)
    add('foreign.exe', program.signed(program.signature(stranger, [foreign])), INVALID_HASH, 'sha256', stranger.name,
        error=UNTRUSTED)
    add('alone.exe', program.signed(program.signature(signer)), INVALID_HASH, 'sha256', signer.name, error=CHAINING)
    add('usurper.exe', program.signed(sign(usurper, signer)), INVALID_HASH, 'sha256', usurper.name, error=NO_AUTHORITY)
    add('server.exe', program.signed(sign(server)), INVALID_HASH, 'sha256', server.name, error=WRONG_USAGE)
    add('anything.exe', program.signed(sign(anything)), INVALID_HASH, 'sha256', anything.name, error=0)
    add('banned.exe', program.signed(sign(banned)), REVOKED, 'sha256', banned.name)

    add('expired.exe', program.signed(sign(old)), EXPIRED, 'sha256', old.name)
    add('stamped.exe', program.signed(sign(old, stamper, unsigned=countersignature(stamper, t2017))), OK, 'sha256', old.name,
        before, stamper.name)
    add('stamped256.exe', program.signed(sign(old, stamper, unsigned=countersignature(stamper, t2017, 'sha256'))), OK, 'sha256',
        old.name, before, stamper.name)
    add('token.exe', program.signed(sign(old, unsigned=token(stamper, b'20170301000000Z'))), OK, 'sha256', old.name,
        before, stamper.name)
    add('fraction.exe', program.signed(sign(old, unsigned=token(stamper, b'20170301000000.25Z', 'sha512'))), OK, 'sha256', old.name,
        before + 2500000, stamper.name)
    add('late.exe', program.signed(sign(old, stamper, unsigned=countersignature(stamper, late))), EXPIRED, 'sha256', old.name,
        filetime(2019, 3), stamper.name)
    add('lifetime.exe', program.signed(sign(lifetime, stamper, unsigned=countersignature(stamper, t2017))), EXPIRED, 'sha256',
        lifetime.name, before, stamper.name)
    # stamps that prove nothing
    add('claim.exe', program.signed(sign(old, stamper, unsigned=countersignature(stamper, late, claim=t2017))), EXPIRED, 'sha256',
        old.name)
    add('other.exe', program.signed(sign(old, unsigned=token(stamper, b'20170301000000Z', other=b'other'))), EXPIRED, 'sha256',
        old.name)
    add('clock.exe', program.signed(sign(old, unsigned=token(false_stamper, b'20170301000000Z'))), EXPIRED, 'sha256', old.name)
    add('noclock.exe', program.signed(sign(old, unsigned=token(signer, b'20170301000000Z'))), EXPIRED, 'sha256', old.name)
    add('future.exe', program.signed(sign(signer, unsigned=token(stamper, b'20480301000000Z'))), OK, 'sha256', signer.name)

    # installers: the digest is of the streams, and in newer ones of their names, sizes and times too
    streams = {'aa': b'small', 'b': b'large' * 2000, '\u0141': b'before the others', 'empty': b'',
               'storage': {'c': b'inside' * 100, 'inner': {}, Installer.SIGNATURE: b'only one of the root is left out'}}
    for prefix, metadata in ('old', None), ('new', 'sha256'):
        installer = Installer(streams, metadata)
        good = installer.signed(installer.signature(signer, [middle]))
        times, stream = struct.pack('<Q', len('storage') << 50), b'c' + bytes(63)
        for change, found, instead, error in (
                ('good', b'', b'', 0), ('changed', b'largelarge', b'largeLarge', BAD_DIGEST),
                ('inner', b'insideinside', b'insideInside', BAD_DIGEST),
                ('class', Installer.CLASS, b'\x86' + Installer.CLASS[1:], BAD_DIGEST),      # a patch instead of a package
                ('name', stream, b'd' + stream[1:], BAD_DIGEST if metadata else 0),
                ('time', times, bytes(8), BAD_DIGEST if metadata else 0),
                ('state', Installer.CLASS + b'\5', Installer.CLASS + b'\4', BAD_DIGEST if metadata else 0)):
            assert not found or found in good
            add('%s-%s.msi' % (prefix, change), good.replace(found, instead, 1) if found else good, INVALID_FORMAT, error=error)
        outer, inner = (good.index(n.encode('utf-16le').ljust(64, b'\0')) + 76 for n in ('storage', 'inner'))
        loop = good[:inner] + good[outer:outer + 4] + good[inner + 4:]     # a storage that contains itself
        add(prefix + '-loop.msi', loop, INVALID_FORMAT, error=ANY_ERROR)
        add(prefix + '-foreign.msi', installer.signed(installer.signature(stranger, [foreign])), INVALID_FORMAT, error=UNTRUSTED)
        add(prefix + '-none.msi', installer.file(streams), INVALID_FORMAT, error=ANY_ERROR)

    # the roots that vouch for programs only
    def add_roots(name, change=lambda data: data, cert=root, **args):
        os.makedirs(os.path.join(directory, name), exist_ok=True)
        data = b'\0\0\0\0CERT' + roots.Root('', **args).serialize(cert.der)
        with open(os.path.join(directory, name, 'signing-roots.sst'), 'wb') as f:
            f.write(change(data) + bytes(12))

    roots = signing_roots()
    day, both = datetime.date, {'code': None, 'time': None}
    add_roots('normal', dates=both)
    add_roots('code', dates={'code': None})                             # time stamps don't count
    trust += [('code', 'good.exe', 0), ('code', 'expired.exe', TRUST[EXPIRED]), ('code', 'stamped.exe', TRUST[EXPIRED]),
              ('code', 'token.exe', TRUST[EXPIRED])]
    add_roots('time', dates={'time': None})
    add_roots('before', dates={'code': day(2014, 12, 1), 'time': None})  # the certificate of "good.exe" is from 2010
    trust += [('before', 'good.exe', 0), ('before', 'expired.exe', UNTRUSTED), ('before', 'stamped.exe', UNTRUSTED)]
    add_roots('clock', dates={'code': None, 'time': day(2013, 12, 1)})   # the one of the time stamps is from 2014
    trust += [('clock', 'good.exe', 0), ('clock', 'stamped.exe', TRUST[EXPIRED]), ('clock', 'token.exe', TRUST[EXPIRED])]
    add_roots('until', dates=both, until=day(2017, 6, 1))
    trust += [('until', 'good.exe', UNTRUSTED), ('until', 'token.exe', 0), ('until', 'stamped.exe', 0),
              ('until', 'expired.exe', UNTRUSTED)]
    add_roots('earlier', dates=both, until=day(2017, 2, 1))
    trust += [('earlier', 'token.exe', UNTRUSTED), ('earlier', 'stamped.exe', UNTRUSTED)]
    # a file that ends too early or isn't what it should be, and none at all
    add_roots('cut', change=lambda data: data[:-20], dates=both)
    add_roots('damaged', change=lambda data: data[::-1], dates=both)
    add_roots('other', cert=foreign, dates=both)
    trust.append(('other', 'foreign.exe', 0))
    os.makedirs(os.path.join(directory, 'none'), exist_ok=True)
    trust += [(name, file, error) for name in ('time', 'cut', 'damaged', 'other', 'none') for file, error in (
        ('good.exe', UNTRUSTED if name in ('time', 'cut') else CHAINING), ('changed.exe', BAD_DIGEST))]
    with open(os.path.join(directory, 'trust.txt'), 'w', newline='') as f:
        f.write(''.join('%s;%s;%x\r\n' % t for t in sorted(trust, key=lambda t: t[0])))

    # time stamps for CryptVerifyTimeStampSignature(): with everything that is optional, or with something that isn't one
    everything = (der(0x30, number(5), der(0x80, b'\x1e'), der(0x81, b'\x64')), der(1, b'\xff'), number(0x123456789abcdef0),
                  der(0xa0, der(0xa4, name('LSW Test Clock'))),
                  der(0xa1, der(0x30, oid('1.2.3.5'), der(4, b'\x05\0')), der(0x30, oid('1.2.3.6'), der(1, b'\xff'), der(4, b'x'))))
    for file, data in (('full', token_message(stamper, b'20170301000000.5Z', 'sha384', b'some data', *everything)),
                       ('small', token_message(stamper, b'20170301000000Z', 'sha256', b'some data')),
                       ('type', token_message(stamper, b'20170301000000Z', 'sha256', b'some data', type=oid('1.2.3.7')))):
        with open(os.path.join(directory, file + '.stamp'), 'wb') as f:
            f.write(data)

    with open(os.path.join(directory, 'expected.txt'), 'w', newline='') as f:
        f.write(''.join(expected))
    for file in os.listdir(directory):
        if file.endswith('.key'):
            os.unlink(os.path.join(directory, file))


if __name__ == '__main__':
    main(*sys.argv[1:])
