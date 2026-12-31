/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Directories whose contents come from a program (projectedfslib.dll). One process is the provider of a tree
 * that is made up from a number. Another one does things with the files at random, and compares every
 * result with what it knows should come out. Meanwhile the provider gets killed again and again.
 * The options are described in virttree.h. */
#define OWN_OPERATIONS 0
#define CAN_RENAME_DIRS FALSE
#include "virttree.h"
#include <projectedfslib.h>

#define FUNCS \
	F(PrjStartVirtualizing) F(PrjStopVirtualizing) F(PrjMarkDirectoryAsPlaceholder) F(PrjWritePlaceholderInfo) \
	F(PrjWriteFileData) F(PrjAllocateAlignedBuffer) F(PrjFreeAlignedBuffer) F(PrjFillDirEntryBuffer) \
	F(PrjFileNameMatch) F(PrjFileNameCompare) F(PrjGetOnDiskFileState) F(PrjDeleteFile)
#define F(name) static typeof(name) *p##name;
FUNCS
#undef F

static const GUID instance = { 0x5ab1c0de, 0x1234, 0x4321, { 1, 2, 3, 4, 5, 6, 7, 8 } };

struct session {
	struct session *next;
	GUID id;
	int pos;
	WCHAR dir[PATH_LEN];
	WCHAR pattern[NAME_LEN];
	BOOL started;
	struct vitem items[MAX_NAMES];
	int count;
};

static CRITICAL_SECTION session_cs;
static struct session *sessions;
static HRESULT CALLBACK start_enum(const PRJ_CALLBACK_DATA *data, const GUID *id)
{
	struct session *s = calloc(1, sizeof(*s));

	s->id = *id;
	lstrcpyW(s->dir, data->FilePathName);
	EnterCriticalSection(&session_cs);
	s->next = sessions;
	sessions = s;
	LeaveCriticalSection(&session_cs);
	return S_OK;
}

static HRESULT CALLBACK end_enum(const PRJ_CALLBACK_DATA *data, const GUID *id)
{
	struct session **p, *s;

	EnterCriticalSection(&session_cs);
	for (p = &sessions; (s = *p); p = &s->next)
		if (IsEqualGUID(&s->id, id)) {
			*p = s->next;
			free(s);
			break;
		}
	LeaveCriticalSection(&session_cs);
	return S_OK;
}

static int __cdecl compare_items(const void *a, const void *b)
{
	return pPrjFileNameCompare(((const struct vitem *)a)->name, ((const struct vitem *)b)->name);
}

static void fill_basic_info(const struct vitem *item, PRJ_FILE_BASIC_INFO *info)
{
	memset(info, 0, sizeof(*info));
	info->IsDirectory = item->dir;
	info->FileSize = item->size;
	info->CreationTime.QuadPart = info->LastAccessTime.QuadPart = info->LastWriteTime.QuadPart =
		info->ChangeTime.QuadPart = 0x01d0000000000000 + (UINT64)item->id * 100;
	info->FileAttributes = item->dir ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_ARCHIVE;
}

static HRESULT CALLBACK get_enum(const PRJ_CALLBACK_DATA *data, const GUID *id, const WCHAR *pattern,
				 PRJ_DIR_ENTRY_BUFFER_HANDLE buffer)
{
	PRJ_FILE_BASIC_INFO info;
	HRESULT hr = S_OK;
	struct session *s;

	delay();
	EnterCriticalSection(&session_cs);
	for (s = sessions; s; s = s->next)
		if (IsEqualGUID(&s->id, id))
			break;
	LeaveCriticalSection(&session_cs);
	if (!s)
		return E_INVALIDARG;
	if (!s->started || (data->Flags & PRJ_CB_DATA_FLAG_ENUM_RESTART_SCAN)) {
		s->started = TRUE;
		s->pos = 0;
		s->count = get_items(s->dir, s->items);
		qsort(s->items, s->count, sizeof(*s->items), compare_items);
		lstrcpynW(s->pattern, pattern ? pattern : L"", NAME_LEN);
	}
	for (; s->pos < s->count; s->pos++) {
		if (s->pattern[0] && !pPrjFileNameMatch(s->items[s->pos].name, s->pattern))
			continue;
		fill_basic_info(&s->items[s->pos], &info);
		hr = pPrjFillDirEntryBuffer(s->items[s->pos].name, &info, buffer);
		if (hr != S_OK)
			break;
	}
	return hr == HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER) ? S_OK : hr;
}

static HRESULT CALLBACK get_placeholder(const PRJ_CALLBACK_DATA *data)
{
	PRJ_PLACEHOLDER_INFO info = { 0 };
	WCHAR path[PATH_LEN], *end;
	struct vitem item;

	delay();
	if (!find_vitem(data->FilePathName, &item))
		return HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND);
	lstrcpyW(path, data->FilePathName);
	end = wcsrchr(path, '\\');
	lstrcpyW(end ? end + 1 : path, item.name);
	fill_basic_info(&item, &info.FileBasicInfo);
	memcpy(info.VersionInfo.ContentID, &item.id, sizeof(item.id));
	return pPrjWritePlaceholderInfo(data->NamespaceVirtualizationContext, path, &info, sizeof(info));
}

static HRESULT CALLBACK get_data(const PRJ_CALLBACK_DATA *data, UINT64 offset, UINT32 length)
{
	unsigned int i, len;
	struct vitem item;
	HRESULT hr = S_OK;
	BYTE *buffer;

	if (!find_vitem(data->FilePathName, &item))
		return HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND);
	if (memcmp(data->VersionInfo->ContentID, &item.id, sizeof(item.id)))
		return HRESULT_FROM_WIN32(ERROR_INVALID_DATA);
	buffer = pPrjAllocateAlignedBuffer(data->NamespaceVirtualizationContext, 0x10000);
	for (; length && hr == S_OK; offset += len, length -= len) {
		delay();
		len = 1 + rand() % 0x10000;
		if (len > length)
			len = length;
		for (i = 0; i < len; i++)
			buffer[i] = content(item.id, offset + i);
		hr = pPrjWriteFileData(data->NamespaceVirtualizationContext, &data->DataStreamId, buffer, offset, len);
	}
	pPrjFreeAlignedBuffer(buffer);
	return hr;
}

static const PRJ_CALLBACKS callbacks = { start_enum, end_enum, get_enum, get_placeholder, get_data };

static BOOL connect_provider(void)
{
	PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT context;
	HRESULT hr = pPrjStartVirtualizing(root, &callbacks, NULL, NULL, &context);

	CHECK(hr == S_OK, "got %#lx", hr);
	return hr == S_OK;
}

static BOOL is_away(DWORD error)
{
	return error == ERROR_FILE_SYSTEM_VIRTUALIZATION_UNAVAILABLE;
}

static void do_own_operation(int op)
{
}

static void after_reading(struct node *node, const WCHAR *path)
{
}

/* the files of the provider can only be deleted while there is one, so this one has none */
static HRESULT CALLBACK no_items(const PRJ_CALLBACK_DATA *data, const GUID *id, const WCHAR *pattern,
				 PRJ_DIR_ENTRY_BUFFER_HANDLE buffer)
{
	return S_OK;
}

static HRESULT CALLBACK no_file(const PRJ_CALLBACK_DATA *data)
{
	return HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND);
}

static void delete_root(void)
{
	static const PRJ_CALLBACKS empty = { start_enum, end_enum, no_items, no_file, get_data };
	PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT context;
	WCHAR path[MAX_PATH + 4];
	HRESULT hr;

	if (GetFileAttributesW(root) != INVALID_FILE_ATTRIBUTES) {
		hr = pPrjStartVirtualizing(root, &empty, NULL, NULL, &context);
		swprintf(path, ARRAYSIZE(path), L"\\\\?\\%ls", root);
		delete_tree(path);
		if (hr == S_OK)
			pPrjStopVirtualizing(context);
	}
	delete_tree(outside);
	CHECK(GetFileAttributesW(root) == INVALID_FILE_ATTRIBUTES, "%ls is still there", root);
}

static void create_root(void)
{
	HRESULT hr;

	delete_root();
	CHECK(CreateDirectoryW(root, NULL), "%ls", root);
	CreateDirectoryW(outside, NULL);
	hr = pPrjMarkDirectoryAsPlaceholder(root, NULL, NULL, &instance);
	CHECK(hr == S_OK, "got %#lx", hr);
}

/* a program that knows nothing of this, with a tree that is easy to describe */

static HRESULT CALLBACK simple_enum(const PRJ_CALLBACK_DATA *data, const GUID *id, const WCHAR *pattern,
				    PRJ_DIR_ENTRY_BUFFER_HANDLE buffer)
{
	PRJ_FILE_BASIC_INFO info = { .FileSize = 7 };
	struct session *s;

	EnterCriticalSection(&session_cs);
	for (s = sessions; s; s = s->next)
		if (IsEqualGUID(&s->id, id))
			break;
	LeaveCriticalSection(&session_cs);
	if (data->Flags & PRJ_CB_DATA_FLAG_ENUM_RESTART_SCAN)
		s->pos = 0;
	if (data->FilePathName[0] || s->pos++)
		return S_OK;
	pPrjFillDirEntryBuffer(L"one.txt", &info, buffer);
	pPrjFillDirEntryBuffer(L"two.txt", &info, buffer);
	return S_OK;
}

static HRESULT CALLBACK simple_placeholder(const PRJ_CALLBACK_DATA *data)
{
	PRJ_PLACEHOLDER_INFO info = { .FileBasicInfo.FileSize = 7 };

	if (lstrcmpiW(data->FilePathName, L"one.txt") && lstrcmpiW(data->FilePathName, L"two.txt"))
		return HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND);
	return pPrjWritePlaceholderInfo(data->NamespaceVirtualizationContext, data->FilePathName, &info, sizeof(info));
}

static HRESULT CALLBACK simple_data(const PRJ_CALLBACK_DATA *data, UINT64 offset, UINT32 length)
{
	return pPrjWriteFileData(data->NamespaceVirtualizationContext, &data->DataStreamId,
				 lstrcmpiW(data->FilePathName, L"one.txt") ? "second\n" : "first!\n", offset, length);
}

static void test_cmd(void)
{
	static const PRJ_CALLBACKS simple = { start_enum, end_enum, simple_enum, simple_placeholder, simple_data };
	PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT context;
	PRJ_FILE_STATE state;
	WCHAR path[MAX_PATH];
	HRESULT hr;

	create_root();
	hr = pPrjStartVirtualizing(root, &simple, NULL, NULL, &context);
	CHECK(hr == S_OK, "got %#lx", hr);
	run_cmd(L"dir /b", "one.txt\r\ntwo.txt\r\n");
	run_cmd(L"type ONE.TXT", "first!\n");
	run_cmd(L"echo more>> two.txt", "");
	run_cmd(L"type two.txt", "second\nmore\r\n");
	run_cmd(L"ren one.txt three.txt", "");
	run_cmd(L"dir /b", "three.txt\r\ntwo.txt\r\n");
	run_cmd(L"type three.txt", "first!\n");
	run_cmd(L"if exist one.txt echo it is there", "");
	run_cmd(L"del two.txt", "");
	run_cmd(L"dir /b", "three.txt\r\n");
	run_cmd(L"for %f in (*) do @echo %f", "three.txt\r\n");
	swprintf(path, MAX_PATH, L"%ls\\two.txt", root);
	hr = pPrjGetOnDiskFileState(path, &state);
	CHECK(hr == S_OK && state == PRJ_FILE_STATE_TOMBSTONE, "got %#lx, state %#x", hr, state);
	pPrjStopVirtualizing(context);
	delete_root();
}

int main(void)
{
	HMODULE module = LoadLibraryW(L"projectedfslib.dll");
	BOOL keep = FALSE;
	int ret;

	InitializeCriticalSection(&session_cs);
	if (!module) {
		printf("there is no projectedfslib.dll\n");
		return 1;
	}
#define F(name) if (!(p##name = (void *)GetProcAddress(module, #name))) return 1;
	FUNCS
#undef F
	if (do_command("projfs", &keep, &ret))
		return ret;

	RUN(test_cmd);
	RUN(test_readers);
	RUN(test_leftovers);
	RUN(test_kill);
	RUN(test_operations);
	if (!keep)
		delete_root();
	return finish("projfs");
}
