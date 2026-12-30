// SPDX-License-Identifier: LGPL-2.1-or-later
/*
 * Who vouches for a signed program:  WinVerifyTrust(), its time stamps, and the roots that only count for
 * programs, not for web sites.  cifiles.py makes the files; each directory next to them has another list of roots,
 * which crypt32 takes from WINEDATADIR.
 *
 *	signing.exe [directory]
 */
#include "wintest.h"
#include <wincrypt.h>
#include <wintrust.h>
#include <softpub.h>
#include <mscat.h>

#ifndef TIMESTAMP_INFO
#define TIMESTAMP_INFO ((LPCSTR)80)
#endif

static char dir[MAX_PATH];

static BYTE *read_file(const char *name, DWORD *size)
{
	char path[MAX_PATH * 2];
	HANDLE file;
	BYTE *data;

	sprintf(path, "%s\\%s", dir, name);
	file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(file != INVALID_HANDLE_VALUE, "%s", name);
	*size = GetFileSize(file, NULL);
	data = calloc(1, *size + 1);
	CHECK(ReadFile(file, data, *size, size, NULL));
	CloseHandle(file);
	return data;
}

static const CERT_CONTEXT *load_certificate(const char *name)
{
	DWORD size;
	BYTE *data = read_file(name, &size);
	const CERT_CONTEXT *cert = CertCreateCertificateContext(X509_ASN_ENCODING, data, size);

	CHECK(cert != NULL, "%s", name);
	free(data);
	return cert;
}

static const CERT_CONTEXT *add_certificate(DWORD where, const WCHAR *store_name, const char *name)
{
	HCERTSTORE store = CertOpenStore(CERT_STORE_PROV_SYSTEM_W, 0, 0, where, store_name);
	const CERT_CONTEXT *cert = load_certificate(name), *ret = NULL;

	CHECK(CertAddCertificateContextToStore(store, cert, CERT_STORE_ADD_REPLACE_EXISTING, &ret));
	CertFreeCertificateContext(cert);
	CertCloseStore(store, 0);
	return ret;
}

typedef void (*look_func)(const CRYPT_PROVIDER_DATA *data);

/* look gets to see what the check has found */
static ULONG verify(const char *name, DWORD flags, look_func look)
{
	GUID policy = WINTRUST_ACTION_GENERIC_VERIFY_V2;
	WINTRUST_FILE_INFO file = { sizeof(file) };
	WINTRUST_DATA data = { sizeof(data) };
	WCHAR path[MAX_PATH * 2];
	ULONG ret;

	swprintf(path, MAX_PATH * 2, L"%hs\\%hs", dir, name);
	file.pcwszFilePath = path;
	data.dwUIChoice = WTD_UI_NONE;
	data.dwUnionChoice = WTD_CHOICE_FILE;
	data.dwStateAction = WTD_STATEACTION_VERIFY;
	data.dwProvFlags = flags;
	data.pFile = &file;
	ret = WinVerifyTrust(INVALID_HANDLE_VALUE, &policy, &data);
	if (look) {
		CRYPT_PROVIDER_DATA *found = WTHelperProvDataFromStateData(data.hWVTStateData);

		CHECK(found != NULL);
		look(found);
	}
	data.dwStateAction = WTD_STATEACTION_CLOSE;
	CHECK(!WinVerifyTrust(INVALID_HANDLE_VALUE, &policy, &data));
	return ret;
}

/* trust.txt says what is right with this list of roots */
static void test_files(const char *roots)
{
	DWORD size;
	char *list = (char *)read_file("trust.txt", &size), *line;
	int count = 0;

	for (line = strtok(list, "\r\n"); line; line = strtok(NULL, "\r\n")) {
		char *name = strchr(line, ';'), *error;
		ULONG ret, expected;

		*name++ = 0;
		error = strchr(name, ';');
		*error++ = 0;
		if (strcmp(line, roots))
			continue;
		expected = strtoul(error, NULL, 16);
		ret = verify(name, 0, NULL);
		CHECK(expected == 1 ? ret : ret == expected, "%s with the roots \"%s\": %lx, not %lx", name, roots, ret, expected);
		count++;
	}
	CHECK(count, "%s", roots);
	free(list);
}

static ULONG verify_chain(HCERTCHAINENGINE engine, const CERT_CONTEXT *cert, HCERTSTORE store, const char *policy,
			  const char *usage, const char *usage2, DWORD *errors)
{
	SSL_EXTRA_CERT_CHAIN_POLICY_PARA ssl = { { sizeof(ssl) }, AUTHTYPE_SERVER };
	CERT_CHAIN_POLICY_PARA policy_para = { sizeof(policy_para) };
	CERT_CHAIN_POLICY_STATUS status = { sizeof(status) };
	CERT_CHAIN_PARA para = { sizeof(para) };
	const CERT_CHAIN_CONTEXT *chain;
	char *usages[2] = { (char *)usage, (char *)usage2 };

	para.RequestedUsage.dwType = USAGE_MATCH_TYPE_OR;
	para.RequestedUsage.Usage.cUsageIdentifier = !!usage + !!usage2;
	para.RequestedUsage.Usage.rgpszUsageIdentifier = usages;
	CHECK(CertGetCertificateChain(engine, cert, NULL, store, &para, 0, NULL, &chain));
	*errors = chain->TrustStatus.dwErrorStatus;
	if (policy == CERT_CHAIN_POLICY_SSL)
		policy_para.pvExtraPolicyPara = &ssl;
	CHECK(CertVerifyCertificateChainPolicy(policy, chain, &policy_para, &status));
	CertFreeCertificateChain(chain);
	return status.dwError;
}

/* The root in the list is there for programs.  Nothing else may trust it. */
static void test_usage(void)
{
	static const struct {
		const char *cert, *usage, *usage2;
		BOOL trusted;
	} tests[] = {
		{ "signer.cer", szOID_PKIX_KP_CODE_SIGNING, NULL, TRUE },
		{ "clock.cer", szOID_PKIX_KP_TIMESTAMP_SIGNING, NULL, TRUE },
		{ "signer.cer", szOID_PKIX_KP_CODE_SIGNING, szOID_PKIX_KP_TIMESTAMP_SIGNING, TRUE },
		{ "signer.cer" },
		{ "signer.cer", szOID_PKIX_KP_CODE_SIGNING, szOID_PKIX_KP_SERVER_AUTH },
		{ "signer.cer", szOID_PKIX_KP_EMAIL_PROTECTION },
		{ "signer.cer", "2.5.29.37.0" },
		{ "server.cer", szOID_PKIX_KP_SERVER_AUTH },
		{ "server.cer", szOID_PKIX_KP_SERVER_AUTH, szOID_SERVER_GATED_CRYPTO },
		{ "server.cer" },
		{ "server.cer", szOID_PKIX_KP_CLIENT_AUTH },
	};
	const char *ca[] = { "ca.cer", "test.cer" };
	HCERTSTORE store = CertOpenStore(CERT_STORE_PROV_MEMORY, 0, 0, CERT_STORE_CREATE_NEW_FLAG, NULL);
	HCERTSTORE empty = CertOpenStore(CERT_STORE_PROV_MEMORY, 0, 0, CERT_STORE_CREATE_NEW_FLAG, NULL);
	HCERTSTORE roots;
	CERT_CHAIN_ENGINE_CONFIG config = { sizeof(config) };
	const CERT_CONTEXT *cert, *found;
	HCERTCHAINENGINE engine;
	ULONG ret;
	DWORD errors;
	int i, j;

	/* first without the root, then as servers do that send it along */
	for (j = 0; j < 2; j++) {
		cert = load_certificate(ca[j]);
		CHECK(CertAddCertificateContextToStore(store, cert, CERT_STORE_ADD_NEW, NULL));
		CertFreeCertificateContext(cert);
		for (i = 0; i < ARRAYSIZE(tests); i++) {
			cert = load_certificate(tests[i].cert);
			ret = verify_chain(NULL, cert, store, CERT_CHAIN_POLICY_BASE, tests[i].usage, tests[i].usage2, &errors);
			if (tests[i].trusted) {
				/* the certificate for time stamps has expired */
				CHECK(!(errors & ~CERT_TRUST_IS_NOT_TIME_VALID), "%d %d: %lx", j, i, errors);
			} else {
				CHECK(ret == (ULONG)(j ? CERT_E_UNTRUSTEDROOT : CERT_E_CHAINING), "%d %d: %lx", j, i, ret);
				CHECK(errors & (j ? CERT_TRUST_IS_UNTRUSTED_ROOT : CERT_TRUST_IS_PARTIAL_CHAIN), "%d %d: %lx", j, i,
				      errors);
				ret = verify_chain(NULL, cert, store, CERT_CHAIN_POLICY_SSL, tests[i].usage, tests[i].usage2, &errors);
				CHECK(ret == (ULONG)CERT_E_UNTRUSTEDROOT, "%d %d: %lx", j, i, ret);
				ret = verify_chain(HCCE_LOCAL_MACHINE, cert, store, CERT_CHAIN_POLICY_SSL, tests[i].usage,
						   tests[i].usage2, &errors);
				CHECK(ret == (ULONG)CERT_E_UNTRUSTEDROOT, "%d %d: %lx", j, i, ret);
			}
			CertFreeCertificateContext(cert);
		}
	}

	/* who says which roots to trust, only trusts these */
	cert = load_certificate("signer.cer");
	CHECK(!verify_chain(HCCE_LOCAL_MACHINE, cert, store, CERT_CHAIN_POLICY_BASE, szOID_PKIX_KP_CODE_SIGNING, NULL, &errors));
	config.hExclusiveRoot = empty;
	CHECK(CertCreateCertificateChainEngine(&config, &engine));
	ret = verify_chain(engine, cert, store, CERT_CHAIN_POLICY_BASE, szOID_PKIX_KP_CODE_SIGNING, NULL, &errors);
	CHECK(ret == (ULONG)CERT_E_UNTRUSTEDROOT, "%lx", ret);
	CertFreeCertificateChainEngine(engine);
	CertFreeCertificateContext(cert);

	/* programs that take all of the machine's roots for their own check don't get it */
	cert = load_certificate("test.cer");
	roots = CertOpenSystemStoreW(0, L"Root");
	found = CertFindCertificateInStore(roots, X509_ASN_ENCODING, 0, CERT_FIND_EXISTING, cert, NULL);
	CHECK(!found);
	CertCloseStore(roots, 0);
	CertFreeCertificateContext(cert);
	CertCloseStore(store, 0);
	CertCloseStore(empty, 0);
}

/* Anybody can have a certificate for a web site.  It isn't one to make others with. */
static void test_authority(void)
{
	const char *ca[] = { "ca.cer", "signer.cer" };
	const CERT_CONTEXT *cert, *root = add_certificate(CERT_SYSTEM_STORE_CURRENT_USER, L"Root", "test.cer");
	HCERTSTORE store = CertOpenStore(CERT_STORE_PROV_MEMORY, 0, 0, CERT_STORE_CREATE_NEW_FLAG, NULL);
	ULONG ret;
	DWORD errors;
	int i;

	for (i = 0; i < 2; i++) {
		cert = load_certificate(ca[i]);
		CHECK(CertAddCertificateContextToStore(store, cert, CERT_STORE_ADD_NEW, NULL));
		CertFreeCertificateContext(cert);
	}
	cert = load_certificate("server.cer");
	ret = verify_chain(NULL, cert, store, CERT_CHAIN_POLICY_SSL, szOID_PKIX_KP_SERVER_AUTH, NULL, &errors);
	CHECK(!ret && !errors, "%lx %lx", ret, errors);
	CertFreeCertificateContext(cert);
	cert = load_certificate("usurper.cer");
	ret = verify_chain(NULL, cert, store, CERT_CHAIN_POLICY_SSL, NULL, NULL, &errors);
	CHECK(ret == (ULONG)TRUST_E_BASIC_CONSTRAINTS && errors & CERT_TRUST_INVALID_BASIC_CONSTRAINTS, "%lx %lx", ret, errors);
	ret = verify_chain(NULL, cert, store, CERT_CHAIN_POLICY_BASE, NULL, NULL, &errors);
	CHECK(ret == (ULONG)TRUST_E_BASIC_CONSTRAINTS, "%lx", ret);
	CertFreeCertificateContext(cert);
	CHECK(CertDeleteCertificateFromStore(root));
	CertCloseStore(store, 0);
}

/* what the check tells about a program with a time stamp */
static void look_at_stamp(const CRYPT_PROVIDER_DATA *data)
{
	static const SYSTEMTIME expected = { 2017, 3, 3, 1 };
	CRYPT_PROVIDER_SGNR *signer, *stamp;
	CRYPT_PROVIDER_CERT *cert;
	FILETIME time;

	SystemTimeToFileTime(&expected, &time);
	signer = WTHelperGetProvSignerFromChain((CRYPT_PROVIDER_DATA *)data, 0, FALSE, 0);
	CHECK(signer && !signer->dwError && signer->csCounterSigners == 1);
	CHECK(!CompareFileTime(&signer->sftVerifyAsOf, &time));
	CHECK(signer->csCertChain == 3 && signer->pChainContext && !signer->pChainContext->TrustStatus.dwErrorStatus);
	cert = WTHelperGetProvCertFromChain(signer, 0);
	CHECK(cert && !cert->dwError && !cert->fSelfSigned && !cert->fTrustedRoot);
	CHECK(cert->dwConfidence == (CERT_CONFIDENCE_SIG | CERT_CONFIDENCE_TIME | CERT_CONFIDENCE_TIMENEST), "%lx",
	      cert->dwConfidence);
	cert = WTHelperGetProvCertFromChain(signer, 2);
	CHECK(cert && !cert->dwError && cert->fSelfSigned && cert->fTrustedRoot);

	stamp = WTHelperGetProvSignerFromChain((CRYPT_PROVIDER_DATA *)data, 0, TRUE, 0);
	CHECK(stamp && !stamp->dwError && stamp->dwSignerType == SGNR_TYPE_TIMESTAMP && stamp->psSigner);
	CHECK(!CompareFileTime(&stamp->sftVerifyAsOf, &time));
	CHECK(stamp->csCertChain == 2 && stamp->pChainContext, "%lu", stamp->csCertChain);
	cert = WTHelperGetProvCertFromChain(stamp, 1);
	CHECK(cert && cert->fSelfSigned && cert->fTrustedRoot);
	CHECK(!WTHelperGetProvSignerFromChain((CRYPT_PROVIDER_DATA *)data, 0, TRUE, 1));
}

static void look_at_future(const CRYPT_PROVIDER_DATA *data)
{
	CRYPT_PROVIDER_SGNR *stamp = WTHelperGetProvSignerFromChain((CRYPT_PROVIDER_DATA *)data, 0, TRUE, 0);

	/* the clock's certificate wasn't valid any more */
	CHECK(stamp && stamp->dwError == CERT_E_EXPIRED, "%lx", stamp ? stamp->dwError : 0);
}

static void look_at_nothing(const CRYPT_PROVIDER_DATA *data)
{
	CHECK(!data->csSigners);
}

static void test_details(void)
{
	static const SYSTEMTIME system_time = { 2017, 3, 3, 1 };
	const CERT_CONTEXT *cert;
	char path[MAX_PATH * 2], copy[MAX_PATH], temp[MAX_PATH];
	FILETIME time;
	HANDLE file;
	ULONG ret;

	CHECK(!verify("stamped.exe", 0, look_at_stamp));
	CHECK(!verify("token.exe", 0, look_at_stamp));
	CHECK(!verify("future.exe", 0, look_at_future));

	/* time stamps don't count for whoever doesn't want them to */
	ret = verify("token.exe", WTD_LIFETIME_SIGNING_FLAG, NULL);
	CHECK(ret == (ULONG)CERT_E_EXPIRED, "%lx", ret);
	CHECK(!verify("good.exe", WTD_LIFETIME_SIGNING_FLAG, NULL));

	/* only whether the file has been changed */
	CHECK(!verify("good.exe", WTD_HASH_ONLY_FLAG, look_at_nothing));
	CHECK(!verify("foreign.exe", WTD_HASH_ONLY_FLAG, look_at_nothing));
	ret = verify("changed.exe", WTD_HASH_ONLY_FLAG, look_at_nothing);
	CHECK(ret == (ULONG)TRUST_E_NOSIGNATURE, "%lx", ret);
	ret = verify("unsigned.exe", WTD_HASH_ONLY_FLAG, look_at_nothing);
	CHECK(ret == (ULONG)TRUST_E_NOSIGNATURE, "%lx", ret);

	/* anybody can set the date of a file, so it says nothing about the signature */
	sprintf(path, "%s\\expired.exe", dir);
	GetTempPathA(MAX_PATH, temp);
	CHECK(GetTempFileNameA(temp, "sig", 0, copy));
	CHECK(CopyFileA(path, copy, FALSE));
	SetFileAttributesA(copy, FILE_ATTRIBUTE_NORMAL);
	SystemTimeToFileTime(&system_time, &time);
	file = CreateFileA(copy, GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(file != INVALID_HANDLE_VALUE);
	CHECK(SetFileTime(file, &time, &time, &time));
	CloseHandle(file);
	strcpy(path, dir);
	*strrchr(copy, '\\') = 0;
	strcpy(dir, copy);
	ret = verify(copy + strlen(copy) + 1, 0, NULL);
	CHECK(ret == (ULONG)CERT_E_EXPIRED, "%lx", ret);
	strcpy(dir, path);
	copy[strlen(copy)] = '\\';
	CHECK(DeleteFileA(copy));

	/* what the user or the administrator doesn't trust */
	CHECK(!verify("half.exe", 0, NULL));
	cert = add_certificate(CERT_SYSTEM_STORE_CURRENT_USER, L"Disallowed", "ca.cer");
	ret = verify("half.exe", 0, NULL);
	CHECK(ret == (ULONG)TRUST_E_EXPLICIT_DISTRUST, "%lx", ret);
	CHECK(CertDeleteCertificateFromStore(cert));
	cert = add_certificate(CERT_SYSTEM_STORE_LOCAL_MACHINE, L"Disallowed", "test.cer");
	ret = verify("half.exe", 0, NULL);
	CHECK(ret == (ULONG)TRUST_E_EXPLICIT_DISTRUST, "%lx", ret);
	CHECK(CertDeleteCertificateFromStore(cert));
	/* a clock that isn't trusted */
	cert = add_certificate(CERT_SYSTEM_STORE_CURRENT_USER, L"Disallowed", "clock.cer");
	ret = verify("stamped.exe", 0, NULL);
	CHECK(ret == (ULONG)CERT_E_EXPIRED, "%lx", ret);
	CHECK(!verify("half.exe", 0, NULL));
	CHECK(CertDeleteCertificateFromStore(cert));
	CHECK(!verify("stamped.exe", 0, NULL));
}

/* the machine's own roots count for programs, unless the list says otherwise */
/* a certificate on its own; the policy for chains takes one for any usage, the one for programs only for code */
static ULONG verify_certificate(GUID policy, const char *name)
{
	WINTRUST_CERT_INFO info = { sizeof(info) };
	WINTRUST_DATA data = { sizeof(data) };
	const CERT_CONTEXT *cert = load_certificate(name), *ca = load_certificate("ca.cer");
	HCERTSTORE store = CertOpenStore(CERT_STORE_PROV_MEMORY, 0, 0, CERT_STORE_CREATE_NEW_FLAG, NULL);
	ULONG ret;

	CHECK(CertAddCertificateContextToStore(store, ca, CERT_STORE_ADD_NEW, NULL));
	info.psCertContext = (CERT_CONTEXT *)cert;
	info.chStores = 1;
	info.pahStores = &store;
	data.dwUIChoice = WTD_UI_NONE;
	data.dwUnionChoice = WTD_CHOICE_CERT;
	data.dwStateAction = WTD_STATEACTION_VERIFY;
	data.pCert = &info;
	ret = WinVerifyTrust(INVALID_HANDLE_VALUE, &policy, &data);
	data.dwStateAction = WTD_STATEACTION_CLOSE;
	CHECK(!WinVerifyTrust(INVALID_HANDLE_VALUE, &policy, &data));
	CertFreeCertificateContext(cert);
	CertFreeCertificateContext(ca);
	CertCloseStore(store, 0);
	return ret;
}

static void test_certificates(BOOL machine_root)
{
	const GUID chain = WINTRUST_ACTION_GENERIC_CHAIN_VERIFY, code = WINTRUST_ACTION_GENERIC_VERIFY_V2;
	ULONG ret;

	ret = verify_certificate(chain, "server.cer");
	CHECK(ret == (machine_root ? 0 : (ULONG)CERT_E_CHAINING), "%lx", ret);
	ret = verify_certificate(chain, "signer.cer");
	CHECK(ret == (machine_root ? 0 : (ULONG)CERT_E_CHAINING), "%lx", ret);
	ret = verify_certificate(code, "server.cer");
	CHECK(ret == (ULONG)CERT_E_WRONG_USAGE, "%lx", ret);
	ret = verify_certificate(code, "signer.cer");
	CHECK(!ret, "%lx", ret);
}

static void test_machine_root(const char *roots)
{
	const CERT_CONTEXT *cert = add_certificate(CERT_SYSTEM_STORE_CURRENT_USER, L"Root", "test.cer");
	ULONG ret;

	ret = verify("good.exe", 0, NULL);
	CHECK(ret == (strcmp(roots, "until") ? 0 : (ULONG)CERT_E_UNTRUSTEDROOT), "%s: %lx", roots, ret);
	CHECK(!verify("token.exe", 0, NULL), "%s", roots);
	if (!strcmp(roots, "normal"))
		test_certificates(TRUE);
	CHECK(CertDeleteCertificateFromStore(cert));
}

static BOOL (WINAPI *verify_stamp)(const BYTE *, DWORD, const BYTE *, DWORD, HCERTSTORE, CRYPT_TIMESTAMP_CONTEXT **,
				   const CERT_CONTEXT **, HCERTSTORE *);

static void test_stamps(void)
{
	static const SYSTEMTIME system_time = { 2017, 3, 3, 1 };
	static const BYTE data[] = "some data";
	const CERT_CONTEXT *signer, *cert = load_certificate("clock.cer");
	CRYPT_TIMESTAMP_CONTEXT *stamp;
	CRYPT_TIMESTAMP_INFO *info;
	HCERTSTORE store;
	ULARGE_INTEGER time;
	BYTE *token, *copy;
	DWORD size, i, count;

	verify_stamp = (void *)GetProcAddress(GetModuleHandleA("crypt32"), "CryptVerifyTimeStampSignature");
	CHECK(verify_stamp != NULL);
	if (!verify_stamp)
		return;
	SystemTimeToFileTime(&system_time, (FILETIME *)&time);

	token = read_file("small.stamp", &size);
	CHECK(verify_stamp(token, size, data, 9, NULL, &stamp, &signer, &store), "%lx", GetLastError());
	CHECK(stamp->cbEncoded == size && !memcmp(stamp->pbEncoded, token, size));
	info = stamp->pTimeStamp;
	CHECK(info->dwVersion == 1 && !strcmp(info->pszTSAPolicyId, "1.2.3.4"));
	CHECK(!strcmp(info->HashAlgorithm.pszObjId, szOID_NIST_sha256) && info->HashedMessage.cbData == 32);
	CHECK(info->SerialNumber.cbData == 1 && *info->SerialNumber.pbData == 77);
	CHECK(!memcmp(&info->ftTime, &time, sizeof(time)));
	CHECK(!info->pvAccuracy && !info->fOrdering && !info->Nonce.cbData && !info->Tsa.cbData && !info->cExtension);
	CHECK(CertCompareCertificate(X509_ASN_ENCODING, signer->pCertInfo, cert->pCertInfo));
	CHECK(CertEnumCertificatesInStore(store, NULL) != NULL);
	CryptMemFree(stamp);
	CertFreeCertificateContext(signer);
	CertCloseStore(store, 0);
	/* everything but the first result is optional */
	CHECK(verify_stamp(token, size, NULL, 0, NULL, &stamp, NULL, NULL));
	CryptMemFree(stamp);
	stamp = (void *)1;
	SetLastError(0);
	CHECK(!verify_stamp(token, size, data, 8, NULL, &stamp, &signer, &store) && !stamp && !signer && !store);
	CHECK(GetLastError() == (DWORD)CRYPT_E_HASH_VALUE, "%lx", GetLastError());

	/* no damage may go unnoticed, nor lead outside */
	copy = malloc(size);
	for (i = count = 0; i < size; i++) {
		memcpy(copy, token, size);
		copy[i] ^= 0x41;
		if (verify_stamp(copy, size, data, 9, NULL, &stamp, NULL, NULL)) {
			CHECK(!strcmp(stamp->pTimeStamp->pszTSAPolicyId, "1.2.3.4"), "%lu", i);
			CHECK(!memcmp(&stamp->pTimeStamp->ftTime, &time, sizeof(time)), "%lu", i);
			CryptMemFree(stamp);
			count++;
		}
	}
	/* the certificate itself isn't checked, only its key is used */
	CHECK(count < size / 2, "%lu of %lu", count, size);
	free(copy);
	for (i = 0; i < size; i += 7) {
		copy = malloc(i);
		memcpy(copy, token, i);
		CHECK(!verify_stamp(copy, i, data, 9, NULL, &stamp, NULL, NULL), "%lu", i);
		free(copy);
	}
	free(token);

	token = read_file("full.stamp", &size);
	CHECK(verify_stamp(token, size, data, 9, NULL, &stamp, NULL, NULL), "%lx", GetLastError());
	info = stamp->pTimeStamp;
	time.QuadPart += 5000000;
	CHECK(!memcmp(&info->ftTime, &time, sizeof(time)));
	CHECK(!strcmp(info->HashAlgorithm.pszObjId, szOID_NIST_sha384) && info->HashedMessage.cbData == 48);
	CHECK(info->pvAccuracy && info->pvAccuracy->dwSeconds == 5 && info->pvAccuracy->dwMillis == 30 &&
	      info->pvAccuracy->dwMicros == 100);
	CHECK(info->fOrdering);
	CHECK(info->Nonce.cbData == 8 && *(ULONG64 *)info->Nonce.pbData == 0x123456789abcdef0ull, "%lu", info->Nonce.cbData);
	CHECK(info->Tsa.cbData > 20 && info->Tsa.pbData[0] == 0xa4, "%lu", info->Tsa.cbData);
	CHECK(info->cExtension == 2, "%lu", info->cExtension);
	CHECK(!strcmp(info->rgExtension[0].pszObjId, "1.2.3.5") && !info->rgExtension[0].fCritical);
	CHECK(info->rgExtension[0].Value.cbData == 2 && !memcmp(info->rgExtension[0].Value.pbData, "\5", 2));
	CHECK(!strcmp(info->rgExtension[1].pszObjId, "1.2.3.6") && info->rgExtension[1].fCritical);
	CHECK(info->rgExtension[1].Value.cbData == 1 && *info->rgExtension[1].Value.pbData == 'x');
	CryptMemFree(stamp);
	free(token);

	/* a signature of something else isn't a time stamp, even if it looks the same inside */
	token = read_file("type.stamp", &size);
	CHECK(!verify_stamp(token, size, data, 9, NULL, &stamp, NULL, NULL));
	CHECK(GetLastError() == (DWORD)CRYPT_E_UNEXPECTED_MSG_TYPE, "%lx", GetLastError());
	free(token);
	CertFreeCertificateContext(cert);
}

static DWORD WINAPI verify_often(void *arg)
{
	int i;

	for (i = 0; i < 20; i++)
		if (verify("token.exe", 0, NULL) || verify("foreign.exe", 0, NULL) != (ULONG)CERT_E_UNTRUSTEDROOT)
			return 1;
	return 0;
}

static void test_threads(void)
{
	HANDLE threads[8];
	DWORD code;
	int i;

	for (i = 0; i < 8; i++)
		threads[i] = CreateThread(NULL, 0, verify_often, NULL, 0, NULL);
	CHECK(WaitForMultipleObjects(8, threads, TRUE, 120000) < 8);
	for (i = 0; i < 8; i++) {
		CHECK(GetExitCodeThread(threads[i], &code) && !code);
		CloseHandle(threads[i]);
	}
}

/* with one of the lists of roots */
static void child(const char *roots)
{
	const CERT_CONTEXT *banned = NULL;
	char data_dir[MAX_PATH * 2];

	/* new processes always have the real one, but crypt32 looks at it only when it needs the list */
	sprintf(data_dir, "\\??\\%s\\%s", dir, roots);
	SetEnvironmentVariableA("WINEDATADIR", data_dir);
	if (!strcmp(roots, "normal")) {
		test_threads();		/* which all want to be the first to load the list */
		banned = add_certificate(CERT_SYSTEM_STORE_LOCAL_MACHINE, L"Disallowed", "test-banned.cer");
	}
	test_files(roots);
	if (!strcmp(roots, "normal")) {
		CHECK(CertDeleteCertificateFromStore(banned));
		test_usage();
		test_authority();
		test_details();
		test_certificates(FALSE);
	}
	if (!strcmp(roots, "none") || !strcmp(roots, "until") || !strcmp(roots, "normal"))
		test_machine_root(roots);
}

static void run_child(const char *program, const char *roots)
{
	STARTUPINFOA startup = { sizeof(startup) };
	PROCESS_INFORMATION process;
	char command[MAX_PATH * 4];
	DWORD code;

	sprintf(command, "\"%s\" child %s \"%s\"", program, roots, dir);
	CHECK(CreateProcessA(NULL, command, NULL, NULL, FALSE, 0, NULL, NULL, &startup, &process));
	CHECK(!WaitForSingleObject(process.hProcess, 300000));
	CHECK(GetExitCodeProcess(process.hProcess, &code));
	CHECK(!code, "roots \"%s\": %lu", roots, code);
	CloseHandle(process.hThread);
	CloseHandle(process.hProcess);
}

int main(int argc, char **argv)
{
	static const char *const lists[] = { "normal", "code", "time", "before", "clock", "until", "earlier", "cut", "damaged",
					     "other", "none" };
	const char *arg = argc > 3 ? argv[3] : argc == 2 ? argv[1] : NULL;
	int i;

	if (arg) {
		GetFullPathNameA(arg, MAX_PATH, dir, NULL);
	} else {
		GetModuleFileNameA(NULL, dir, MAX_PATH);
		strcpy(strrchr(dir, '\\') + 1, "ci");
	}
	if (argc > 3) {
		child(argv[2]);
		if (failures)
			printf("roots \"%s\": %ld checks, %ld failures\n", argv[2], checks, failures);
		return failures > 125 ? 125 : failures;
	}
	RUN(test_stamps);
	for (i = 0; i < ARRAYSIZE(lists); i++)
		if (test_wanted(lists[i])) {
			LONG before = failures;

			run_child(argv[0], lists[i]);
			printf("%-4s roots \"%s\"\n", failures == before ? "ok" : "FAIL", lists[i]);
			fflush(stdout);
		}
	return finish("signing");
}
