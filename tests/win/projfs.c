/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Directories whose contents come from a program (projectedfslib.dll). One process is the provider of a tree
 * that is made up from a number. Another one does things with the files at random, and compares every
 * result with what it knows should come out. Meanwhile the provider gets killed again and again.
 *	projfs [-seed n] [-ops n] [-keep]	the tests; -keep leaves the files of the last one
 *	projfs -verify [-seed n] [-ops n]	compare what -keep has left, for example after a restart
 *	projfs -delete				remove it */
#include "wintest.h"
#include <wchar.h>
#include <shlwapi.h>
#include <projectedfslib.h>

#define FUNCS \
	F(PrjStartVirtualizing) F(PrjStopVirtualizing) F(PrjMarkDirectoryAsPlaceholder) F(PrjWritePlaceholderInfo) \
	F(PrjWriteFileData) F(PrjAllocateAlignedBuffer) F(PrjFreeAlignedBuffer) F(PrjFillDirEntryBuffer) \
	F(PrjFileNameMatch) F(PrjFileNameCompare) F(PrjGetOnDiskFileState) F(PrjDeleteFile)
#define F(name) static typeof(name) *p##name;
FUNCS
#undef F

#define MAX_NAMES 12
#define NAME_LEN  256
#define PATH_LEN  1200

static WCHAR root[MAX_PATH], outside[MAX_PATH], self[MAX_PATH];
static unsigned int seed = 1, ops = 1500;
static const GUID instance = { 0x5ab1c0de, 0x1234, 0x4321, { 1, 2, 3, 4, 5, 6, 7, 8 } };

/* the tree: everything follows from the path */

struct vitem {
	WCHAR name[NAME_LEN];
	BOOL dir;
	unsigned int size, id;
};

static unsigned int mix(unsigned int h, unsigned int v)
{
	h ^= v + 0x9e3779b9 + (h << 6) + (h >> 2);
	h *= 0x85ebca6b;
	return h ^ (h >> 15);
}

static unsigned int path_id(const WCHAR *path)
{
	unsigned int h = mix(12345, seed);

	for (; *path; path++)
		h = mix(h, (WCHAR)(ULONG_PTR)CharUpperW((WCHAR *)(ULONG_PTR)*path));
	return h;
}

static BYTE content(unsigned int id, unsigned int pos)
{
	/* a third of the files has long parts that are empty */
	if (id % 3 == 0 && (pos >> 16) % 2)
		return 0;
	return mix(id, pos >> 2) >> (8 * (pos & 3));
}

/* the files that the provider has in a directory */
static int get_items(const WCHAR *dir, struct vitem *items)
{
	static const WCHAR *const names[] = { L"plain%u.txt", L"With Space %u.Dat", L"\x00e4\x00f6\x00fc \x0416%u.txt",
					      L"\x4e2d\x6587%u", L"UPPER%u.BIN", L"a.b.c.%u", L"$x{%u}'~" };
	unsigned int h = path_id(dir), i, depth = 0, count = 3 + h % (MAX_NAMES - 3);
	const WCHAR *p;

	for (p = dir; *p; p++)
		if (*p == '\\')
			depth++;
	if (*dir)
		depth++;
	for (i = 0; i < count; i++) {
		unsigned int r = mix(h, i), len;
		WCHAR full[PATH_LEN];

		swprintf(items[i].name, NAME_LEN, names[r % ARRAYSIZE(names)], i);
		items[i].dir = depth < 3 && (r >> 8) % 4 == 0;
		if (!items[i].dir && i == 2 && depth < 2)	/* the longest name that there can be: 255 bytes */
			for (len = WideCharToMultiByte(CP_UTF8, 0, items[i].name, -1, NULL, 0, NULL, NULL) - 1,
			     len = 255 - (len - lstrlenW(items[i].name)), r = lstrlenW(items[i].name); r < len; r++)
				items[i].name[r] = 'l', items[i].name[r + 1] = 0;
		swprintf(full, PATH_LEN, L"%ls\\%ls", dir, items[i].name);
		items[i].id = path_id(full);
		r = mix(h, i) >> 12;
		items[i].size = items[i].dir || r % 10 == 0 ? 0 : r % 10 < 7 ? r % 5000 : r % 400000;
	}
	return count;
}

static BOOL find_vitem(const WCHAR *path, struct vitem *item)
{
	struct vitem items[MAX_NAMES];
	WCHAR dir[PATH_LEN] = L"";
	const WCHAR *end;
	int i, count;

	for (;;) {
		end = wcschr(path, '\\');
		if (!end)
			end = path + lstrlenW(path);
		count = get_items(dir, items);
		for (i = 0; i < count; i++)
			if (lstrlenW(items[i].name) == end - path && !_wcsnicmp(items[i].name, path, end - path))
				break;
		if (i == count)
			return FALSE;
		*item = items[i];
		if (!*end)
			return TRUE;
		if (!item->dir)
			return FALSE;
		if (*dir)
			lstrcatW(dir, L"\\");
		lstrcatW(dir, item->name);
		path = end + 1;
	}
}

/* the provider */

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
static BOOL slow_provider;

static void delay(void)
{
	if (slow_provider)
		Sleep(rand() % 4);
}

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

static int provider(HANDLE ready, BOOL slow)
{
	PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT context;
	HRESULT hr;

	slow_provider = slow;
	hr = pPrjStartVirtualizing(root, &callbacks, NULL, NULL, &context);
	CHECK(hr == S_OK, "got %#lx", hr);
	SetEvent(ready);
	if (hr == S_OK)
		Sleep(INFINITE);
	return failures;
}

/* what should be there */

struct node {
	struct node *parent, *next, *children;
	WCHAR name[NAME_LEN];
	BOOL dir, vdir, loaded;		/* vdir: it comes from the provider, and other files can appear in it */
	unsigned int id, size;		/* contents of the provider, or a copy of its own */
	BYTE *data;
};

static struct node tree;
static BOOL model_only;		/* only see what the model would be like */
static unsigned int random_state;
static LONG *restarts;		/* of the provider, shared with the parent */

static unsigned int rnd(unsigned int limit)
{
	random_state = random_state * 1103515245 + 12345;
	return (random_state >> 8) % limit;
}

static struct node *add_node(struct node *dir, const WCHAR *name, BOOL is_dir)
{
	struct node *node = calloc(1, sizeof(*node));

	lstrcpynW(node->name, name, NAME_LEN);
	node->dir = is_dir;
	node->loaded = TRUE;
	node->parent = dir;
	node->next = dir->children;
	dir->children = node;
	return node;
}

static void get_node_path(const struct node *node, WCHAR *path)
{
	if (!node->parent) {
		path[0] = 0;
		return;
	}
	get_node_path(node->parent, path);
	if (*path)
		lstrcatW(path, L"\\");
	lstrcatW(path, node->name);
}

static void load_node(struct node *dir)
{
	struct vitem items[MAX_NAMES];
	WCHAR path[PATH_LEN];
	int i, count;

	if (dir->loaded)
		return;
	dir->loaded = TRUE;
	get_node_path(dir, path);
	count = get_items(path, items);
	for (i = 0; i < count; i++) {
		struct node *node = add_node(dir, items[i].name, items[i].dir);

		node->vdir = items[i].dir;
		node->loaded = !items[i].dir;
		node->id = items[i].id;
		node->size = items[i].size;
	}
}

static struct node *find_node(struct node *dir, const WCHAR *name)
{
	struct node *node;

	for (node = dir->children; node; node = node->next)
		if (!lstrcmpiW(node->name, name))
			return node;
	return NULL;
}

static void unlink_node(struct node *node)
{
	struct node **p;

	for (p = &node->parent->children; *p != node; p = &(*p)->next)
		;
	*p = node->next;
}

static void remove_node(struct node *node)
{
	unlink_node(node);
	free(node->data);
	free(node);
}

/* any file or directory; NULL if there is none in the directories that it has tried */
static struct node *random_node(BOOL dir)
{
	int tries;

	for (tries = 0; tries < 20; tries++) {
		struct node *pos = &tree, *node, *found = NULL;

		for (;;) {
			int count = 0;

			load_node(pos);
			if (dir && rnd(3) == 0)
				return pos;
			for (node = pos->children; node; node = node->next)
				if (rnd(++count) == 0)
					found = node;
			if (!count)
				break;
			if (!found->dir) {
				if (!dir)
					return found;
				break;
			}
			pos = found;
		}
	}
	return dir ? &tree : NULL;
}

static BYTE node_byte(const struct node *node, unsigned int pos)
{
	return node->data ? node->data[pos] : content(node->id, pos);
}

static void own_data(struct node *node, unsigned int size)
{
	BYTE *data = calloc(1, size + 1);
	unsigned int i;

	for (i = 0; i < min(size, node->size); i++)
		data[i] = node_byte(node, i);
	free(node->data);
	node->data = data;
	node->size = size;
}

/* full path, with letters in the other case now and then */
static WCHAR *full_path(const struct node *node, WCHAR *path)
{
	unsigned int i, len;

	lstrcpyW(path, L"\\\\?\\");
	lstrcatW(path, root);
	len = lstrlenW(path);
	if (node->parent) {
		path[len++] = '\\';
		get_node_path(node, path + len);
	}
	if (rnd(3) == 0)
		for (i = len; path[i]; i++)
			if (path[i] < 128 && rnd(2))
				path[i] = iswupper(path[i]) ? towlower(path[i]) : towupper(path[i]);
	return path;
}

static WCHAR *new_path(const struct node *dir, const WCHAR *name, WCHAR *path)
{
	full_path(dir, path);
	lstrcatW(path, L"\\");
	return lstrcatW(path, name);
}

/* The provider can be away at any time. Then nothing has happened, and it has to be tried again. */
static BOOL again(BOOL ret)
{
	static DWORD start;
	DWORD error = GetLastError();

	if (ret) {
		start = 0;
		return FALSE;
	}
	if (error != ERROR_FILE_SYSTEM_VIRTUALIZATION_UNAVAILABLE || !restarts) {
		start = 0;
		SetLastError(error);
		return FALSE;
	}
	if (!start)
		start = GetTickCount();
	if (GetTickCount() - start > 20000) {
		CHECK(0, "the provider doesn't come back");
		SetLastError(error);
		return FALSE;
	}
	Sleep(5);
	return TRUE;
}

static HANDLE open_path(const WCHAR *path, DWORD access, DWORD disposition, DWORD flags)
{
	HANDLE file;

	do
		file = CreateFileW(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
				   disposition, flags, NULL);
	while (again(file != INVALID_HANDLE_VALUE));
	return file;
}

static BOOL read_file(HANDLE file, unsigned int pos, void *buffer, DWORD size, DWORD *got)
{
	OVERLAPPED ov = { .Offset = pos };
	BOOL ret;

	*got = 0;
	do
		ret = ReadFile(file, buffer, size, got, &ov) || GetLastError() == ERROR_HANDLE_EOF;
	while (again(ret));
	return ret;
}

static void compare_data(const struct node *node, const WCHAR *path, const BYTE *data, unsigned int pos,
			 unsigned int size)
{
	unsigned int i;

	for (i = 0; i < size; i++)
		if (data[i] != node_byte(node, pos + i))
			break;
	if (i < size) {
		unsigned int same = 0, zeros = 0, j;

		for (j = 0; j < size; j++) {
			same += data[j] == node_byte(node, pos + j);
			zeros += !data[j];
		}
		CHECK(0, "%ls: different at %#x of %#x: %u of %u bytes are right, %u are zero, it %s", path, pos + i,
		      node->size, same, size, zeros, node->data ? "was changed" : "has the provider's data");
	}
}

static void check_file(const struct node *node, const WCHAR *path)
{
	HANDLE file = open_path(path, GENERIC_READ, OPEN_EXISTING, 0);
	BYTE *buffer = malloc(node->size + 100);
	DWORD got = 0;
	BOOL ret;

	CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
	if (file != INVALID_HANDLE_VALUE) {
		CHECK(GetFileSize(file, NULL) == node->size, "%ls: %lu, expected %u", path, GetFileSize(file, NULL),
		      node->size);
		ret = read_file(file, 0, buffer, node->size + 100, &got);
		CHECK(ret && got == node->size, "%ls: %lu, expected %u", path, got, node->size);
		compare_data(node, path, buffer, 0, min(got, node->size));
		CloseHandle(file);
	}
	free(buffer);
}

static void check_dir(struct node *dir, const WCHAR *path)
{
	WCHAR mask[PATH_LEN];
	WIN32_FIND_DATAW data;
	struct node *node;
	HANDLE find;
	int count = 0, expect = 0;
	BOOL ret;

	load_node(dir);
	swprintf(mask, PATH_LEN, L"%ls\\*", path);
	do
		find = FindFirstFileW(mask, &data);
	while (again(find != INVALID_HANDLE_VALUE));
	CHECK(find != INVALID_HANDLE_VALUE, "%ls", mask);
	if (find == INVALID_HANDLE_VALUE)
		return;
	for (ret = TRUE; ret; ret = FindNextFileW(find, &data)) {
		if (!lstrcmpW(data.cFileName, L".") || !lstrcmpW(data.cFileName, L".."))
			continue;
		count++;
		node = find_node(dir, data.cFileName);
		CHECK(node, "%ls has %ls", path, data.cFileName);
		if (!node)
			continue;
		CHECK(!lstrcmpW(node->name, data.cFileName), "%ls, expected %ls", data.cFileName, node->name);
		CHECK(!(data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == !node->dir, "%ls\\%ls: attributes %#lx",
		      path, data.cFileName, data.dwFileAttributes);
		if (!node->dir)
			CHECK(data.nFileSizeLow == node->size, "%ls\\%ls: %lu, expected %u", path, data.cFileName,
			      data.nFileSizeLow, node->size);
	}
	FindClose(find);
	for (node = dir->children; node; node = node->next)
		expect++;
	CHECK(count == expect, "%ls: %d files, expected %d", path, count, expect);
}

static void check_tree(struct node *dir)
{
	WCHAR path[PATH_LEN];
	struct node *node;

	random_state = 0x100;	/* any case will do */
	check_dir(dir, full_path(dir, path));
	for (node = dir->children; node; node = node->next)
		if (node->dir)
			check_tree(node);
		else
			check_file(node, full_path(node, path));
}

static void random_name(struct node *dir, WCHAR *name)
{
	static const WCHAR *const formats[] = { L"new%u.txt", L"plain%u.txt", L"UPPER%u.BIN", L"\x4e2d\x6587%u" };

	load_node(dir);
	do
		swprintf(name, NAME_LEN, formats[rnd(ARRAYSIZE(formats))], rnd(1000));
	while (find_node(dir, name));
}

static void move_node(struct node *node, struct node *dir, const WCHAR *name)
{
	unlink_node(node);
	lstrcpyW(node->name, name);
	node->parent = dir;
	node->next = dir->children;
	dir->children = node;
}

/* one random operation; everything that needs a random number does so with model_only as well */
static void do_operation(int op)
{
	WCHAR path[PATH_LEN], path2[PATH_LEN], name[NAME_LEN];
	struct node *node, *dir;
	unsigned int pos, size, i;
	BYTE buffer[4096];
	HANDLE file;
	DWORD got;
	BOOL ret;

	switch (op) {
	case 0: case 1: case 2:		/* read a file */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		if (!model_only)
			check_file(node, path);
		break;
	case 3:				/* a part of it */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		pos = rnd(node->size + 1000);
		if (model_only)
			break;
		file = open_path(path, GENERIC_READ, OPEN_EXISTING, 0);
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
		ret = read_file(file, pos, buffer, sizeof(buffer), &got);
		size = pos >= node->size ? 0 : min(sizeof(buffer), node->size - pos);
		CHECK(ret && got == size, "%ls: got %lu, expected %u", path, got, size);
		compare_data(node, path, buffer, pos, min(size, got));
		CloseHandle(file);
		break;
	case 4:				/* map it */
		if (!(node = random_node(FALSE)) || !node->size)
			break;
		full_path(node, path);
		if (!model_only) {
			HANDLE mapping;
			void *view;

			file = open_path(path, GENERIC_READ, OPEN_EXISTING, 0);
			CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
			do
				mapping = CreateFileMappingW(file, NULL, PAGE_READONLY, 0, 0, NULL);
			while (again(mapping != NULL));
			CHECK(mapping != NULL, "%ls", path);
			view = MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, 0);
			CHECK(view != NULL, "%ls", path);
			if (view)
				compare_data(node, path, view, 0, node->size);
			UnmapViewOfFile(view);
			CloseHandle(mapping);
			CloseHandle(file);
		}
		break;
	case 5:				/* write a file from the beginning */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		size = rnd(3) ? rnd(sizeof(buffer)) : 0;
		node->size = 0;
		own_data(node, size);
		for (i = 0; i < size; i++)
			node->data[i] = rnd(256);
		if (model_only)
			break;
		file = open_path(path, GENERIC_WRITE, CREATE_ALWAYS, 0);
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
		ret = WriteFile(file, node->data, size, &got, NULL);
		CHECK(ret && got == size, "%ls: %lu, expected %u", path, got, size);
		CloseHandle(file);
		break;
	case 6: case 7:			/* change a part of it */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		pos = rnd(node->size + 100);
		size = 1 + rnd(500);
		own_data(node, max(node->size, pos + size));
		for (i = 0; i < size; i++)
			node->data[pos + i] = rnd(256);
		if (model_only)
			break;
		file = open_path(path, GENERIC_READ | GENERIC_WRITE, OPEN_EXISTING, 0);
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
		SetFilePointer(file, pos, NULL, FILE_BEGIN);
		ret = WriteFile(file, node->data + pos, size, &got, NULL);
		CHECK(ret && got == size, "%ls: %lu, expected %u", path, got, size);
		CloseHandle(file);
		break;
	case 8:				/* other size */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		size = rnd(node->size + 1000);
		own_data(node, size);
		if (model_only)
			break;
		file = open_path(path, GENERIC_WRITE, OPEN_EXISTING, 0);
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
		SetFilePointer(file, size, NULL, FILE_BEGIN);
		CHECK(SetEndOfFile(file), "%ls", path);
		CloseHandle(file);
		break;
	case 9:				/* delete */
		if (rnd(2) || !(node = random_node(FALSE)))
			break;
		full_path(node, path);
		if (!model_only) {
			do
				ret = DeleteFileW(path);
			while (again(ret));
			CHECK(ret, "%ls", path);
			do
				ret = GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES;
			while (again(ret));
			CHECK(!ret && GetLastError() == ERROR_FILE_NOT_FOUND, "%ls", path);
		}
		remove_node(node);
		break;
	case 10: case 11:		/* a new file, maybe with a name that was there before */
		dir = random_node(TRUE);
		random_name(dir, name);
		new_path(dir, name, path);
		node = add_node(dir, name, FALSE);
		size = rnd(300);
		own_data(node, size);
		for (i = 0; i < size; i++)
			node->data[i] = rnd(256);
		if (model_only)
			break;
		file = open_path(path, GENERIC_WRITE, CREATE_NEW, 0);
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
		ret = WriteFile(file, node->data, size, &got, NULL);
		CHECK(ret && got == size, "%ls: %lu, expected %u", path, got, size);
		CloseHandle(file);
		break;
	case 12:			/* this one is there already */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		if (model_only)
			break;
		file = open_path(path, GENERIC_WRITE, CREATE_NEW, 0);
		CHECK(file == INVALID_HANDLE_VALUE && GetLastError() == ERROR_FILE_EXISTS, "%ls", path);
		break;
	case 13: case 14:		/* another name in another directory */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		dir = random_node(TRUE);
		random_name(dir, name);
		new_path(dir, name, path2);
		if (!model_only) {
			do
				ret = MoveFileExW(path, path2, 0);
			while (again(ret));
			CHECK(ret, "%ls to %ls", path, path2);
		}
		move_node(node, dir, name);
		break;
	case 15: {			/* instead of another file */
		struct node *other = random_node(FALSE);

		if (!(node = random_node(FALSE)) || other == node)
			break;
		full_path(node, path);
		full_path(other, path2);
		if (!model_only) {
			do
				ret = MoveFileExW(path, path2, 0);
			while (again(ret));
			CHECK(!ret && GetLastError() == ERROR_ALREADY_EXISTS, "%ls to %ls", path, path2);
			do
				ret = MoveFileExW(path, path2, MOVEFILE_REPLACE_EXISTING);
			while (again(ret));
			CHECK(ret, "%ls to %ls", path, path2);
		}
		/* the upper and lower case letters of the request, not those of the file that was there */
		lstrcpyW(name, wcsrchr(path2, '\\') + 1);
		dir = other->parent;
		remove_node(other);
		move_node(node, dir, name);
		break;
	}
	case 16:			/* out of the directory, and in again */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		dir = random_node(TRUE);
		random_name(dir, name);
		new_path(dir, name, path2);
		if (!model_only) {
			WCHAR away[MAX_PATH];

			swprintf(away, MAX_PATH, L"%ls\\moved %u", outside, rnd(1000));
			do
				ret = MoveFileExW(path, away, MOVEFILE_REPLACE_EXISTING);
			while (again(ret));
			CHECK(ret, "%ls to %ls", path, away);
			check_file(node, away);
			do
				ret = MoveFileExW(away, path2, 0);
			while (again(ret));
			CHECK(ret, "%ls to %ls", away, path2);
		} else
			rnd(1000);
		move_node(node, dir, name);
		break;
	case 17: {			/* copy */
		struct node *copy;

		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		dir = random_node(TRUE);
		random_name(dir, name);
		new_path(dir, name, path2);
		if (!model_only) {
			do
				ret = CopyFileW(path, path2, FALSE);
			while (again(ret));
			CHECK(ret, "%ls to %ls", path, path2);
		}
		copy = add_node(dir, name, FALSE);
		copy->id = node->id;
		copy->size = node->size;
		if (node->data) {
			copy->data = malloc(node->size + 1);
			memcpy(copy->data, node->data, node->size);
		}
		break;
	}
	case 18: case 19:		/* list a directory */
		dir = random_node(TRUE);
		full_path(dir, path);
		if (!model_only)
			check_dir(dir, path);
		break;
	case 20:			/* new directory */
		dir = random_node(TRUE);
		random_name(dir, name);
		new_path(dir, name, path);
		if (!model_only) {
			do
				ret = CreateDirectoryW(path, NULL);
			while (again(ret));
			CHECK(ret, "%ls", path);
		}
		add_node(dir, name, TRUE);
		break;
	case 21: {			/* delete one, and what is in it now and then */
		BOOL empty_it = rnd(4) == 0;

		dir = random_node(TRUE);
		if (!dir->parent)
			break;
		load_node(dir);
		while (empty_it && dir->children && !dir->children->dir) {
			full_path(dir->children, path);
			if (!model_only) {
				do
					ret = DeleteFileW(path);
				while (again(ret));
				CHECK(ret, "%ls", path);
			}
			remove_node(dir->children);
		}
		full_path(dir, path);
		if (!model_only) {
			do
				ret = RemoveDirectoryW(path);
			while (again(ret));
			if (dir->children)
				CHECK(!ret && GetLastError() == ERROR_DIR_NOT_EMPTY, "%ls", path);
			else
				CHECK(ret, "%ls", path);
		}
		if (!dir->children)
			remove_node(dir);
		break;
	}
	case 22:			/* rename one: only those that the provider doesn't have */
		dir = random_node(TRUE);
		if (!dir->parent)
			break;
		full_path(dir, path);
		random_name(dir->parent, name);
		new_path(dir->parent, name, path2);
		if (!model_only) {
			do
				ret = MoveFileExW(path, path2, 0);
			while (again(ret));
			if (dir->vdir)
				CHECK(!ret && GetLastError() == ERROR_NOT_SUPPORTED, "%ls to %ls", path, path2);
			else
				CHECK(ret, "%ls to %ls", path, path2);
		}
		if (!dir->vdir)
			move_node(dir, dir->parent, name);
		break;
	case 23:			/* a name that isn't there */
		dir = random_node(TRUE);
		random_name(dir, name);
		new_path(dir, name, path);
		if (model_only)
			break;
		file = open_path(path, GENERIC_READ, OPEN_EXISTING, 0);
		CHECK(file == INVALID_HANDLE_VALUE && GetLastError() == ERROR_FILE_NOT_FOUND, "%ls", path);
		break;
	case 24:			/* information about a file */
		if (!(node = random_node(FALSE)))
			break;
		full_path(node, path);
		if (!model_only) {
			WIN32_FILE_ATTRIBUTE_DATA info;

			do
				ret = GetFileAttributesExW(path, GetFileExInfoStandard, &info);
			while (again(ret));
			CHECK(ret && info.nFileSizeLow == node->size, "%ls: %lu, expected %u", path, info.nFileSizeLow,
			      node->size);
		}
		break;
	}
}

static void run_model(BOOL only)
{
	unsigned int i;

	random_state = mix(seed, 77);
	model_only = only;
	tree.dir = tree.vdir = TRUE;
	tree.loaded = FALSE;
	for (i = 0; i < ops; i++) {
		unsigned int op = rnd(25), state = random_state;
		LONG before = failures;

		do_operation(op);
		/* the same number of random numbers with and without files; the tree decides about everything else */
		random_state = mix(state, i);
		if (failures != before)
			printf("  in operation %u of kind %u\n", i, op);
		if (failures > 50)
			break;
	}
}

static HANDLE start(const WCHAR *args, HANDLE inherit)
{
	STARTUPINFOW si = { sizeof(si) };
	PROCESS_INFORMATION pi;
	WCHAR cmd[MAX_PATH * 2];

	swprintf(cmd, ARRAYSIZE(cmd), L"\"%ls\" -seed %u -ops %u %ls", self, seed, ops, args);
	if (!CreateProcessW(self, cmd, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
		CHECK(0, "%ls", cmd);
		return NULL;
	}
	CloseHandle(pi.hThread);
	return pi.hProcess;
}

static HANDLE start_provider(BOOL slow)
{
	SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
	HANDLE ready = CreateEventW(&sa, TRUE, FALSE, NULL), process;
	WCHAR args[100];

	swprintf(args, ARRAYSIZE(args), L"-provider %Iu %d", (UINT_PTR)ready, slow);
	process = start(args, ready);
	CHECK(WaitForSingleObject(ready, 30000) == WAIT_OBJECT_0, "the provider doesn't start");
	CloseHandle(ready);
	return process;
}

static void stop(HANDLE process)
{
	TerminateProcess(process, 0);
	WaitForSingleObject(process, INFINITE);
	CloseHandle(process);
}

static void wait_child(HANDLE process, const char *what)
{
	DWORD code = 1;

	if (WaitForSingleObject(process, 600000) == WAIT_TIMEOUT) {
		CHECK(0, "%s hangs", what);
		TerminateProcess(process, 1);
	}
	GetExitCodeProcess(process, &code);
	CHECK(!code, "%s: %lu failures", what, code);
	CloseHandle(process);
}

static void delete_tree(const WCHAR *path)
{
	WCHAR name[PATH_LEN];
	WIN32_FIND_DATAW data;
	HANDLE find;

	swprintf(name, PATH_LEN, L"%ls\\*", path);
	find = FindFirstFileW(name, &data);
	if (find != INVALID_HANDLE_VALUE) {
		do {
			if (!lstrcmpW(data.cFileName, L".") || !lstrcmpW(data.cFileName, L".."))
				continue;
			swprintf(name, PATH_LEN, L"%ls\\%ls", path, data.cFileName);
			if (data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
				delete_tree(name);
			else
				DeleteFileW(name);
		} while (FindNextFileW(find, &data));
		FindClose(find);
	}
	RemoveDirectoryW(path);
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

static void test_operations(void)
{
	HANDLE process;

	create_root();
	process = start_provider(FALSE);
	wait_child(start(L"-operations 0", NULL), "operations");
	stop(process);
}

/* the same with a slow provider that never lives for long */
static void test_kill(void)
{
	SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
	HANDLE process, consumer, mapping;
	WCHAR args[100];
	LONG *count;

	create_root();
	mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, &sa, PAGE_READWRITE, 0, sizeof(*count), NULL);
	count = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, 0);
	seed += 1000;
	swprintf(args, ARRAYSIZE(args), L"-operations %Iu", (UINT_PTR)mapping);
	process = start_provider(TRUE);
	consumer = start(args, mapping);
	while (WaitForSingleObject(consumer, rand() % (rand() % 5 ? 60 : 500)) == WAIT_TIMEOUT) {
		stop(process);
		if (rand() % 3 == 0)
			Sleep(rand() % 50);
		process = start_provider(TRUE);
		InterlockedIncrement(count);
	}
	wait_child(consumer, "operations");
	stop(process);
	printf("     the provider was killed %ld times\n", *count);
	CHECK(*count > 3, "only %ld times", *count);
	UnmapViewOfFile(count);
	CloseHandle(mapping);
	seed -= 1000;
}

/* several programs and threads want the same files at the same time */

static DWORD WINAPI reader_thread(void *arg)
{
	check_tree(arg);
	return 0;
}

static struct node *load_tree(void)
{
	struct node *copy = calloc(1, sizeof(*copy)), *stack[64];
	int depth = 0;

	copy->dir = copy->vdir = TRUE;
	stack[depth++] = copy;
	while (depth) {
		struct node *node, *dir = stack[--depth];

		load_node(dir);
		for (node = dir->children; node; node = node->next)
			if (node->dir && depth < ARRAYSIZE(stack))
				stack[depth++] = node;
	}
	return copy;
}

static int readers(void)
{
	HANDLE threads[4];
	unsigned int i;

	for (i = 0; i < ARRAYSIZE(threads); i++)
		threads[i] = CreateThread(NULL, 0, reader_thread, load_tree(), 0, NULL);
	WaitForMultipleObjects(ARRAYSIZE(threads), threads, TRUE, INFINITE);
	return failures;
}

static void test_readers(void)
{
	HANDLE process, children[3];
	unsigned int i;

	create_root();
	process = start_provider(TRUE);
	for (i = 0; i < ARRAYSIZE(children); i++)
		children[i] = start(L"-readers", NULL);
	for (i = 0; i < ARRAYSIZE(children); i++)
		wait_child(children[i], "readers");
	stop(process);
}

static void run_cmd(const WCHAR *command, const char *expect)
{
	SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
	STARTUPINFOW si = { .cb = sizeof(si), .dwFlags = STARTF_USESTDHANDLES };
	PROCESS_INFORMATION pi;
	WCHAR cmd[1000];
	char buffer[4096];
	HANDLE read;
	DWORD got, size = 0;

	swprintf(cmd, ARRAYSIZE(cmd), L"cmd.exe /c %ls", command);
	CreatePipe(&read, &si.hStdOutput, &sa, 0);
	SetHandleInformation(read, HANDLE_FLAG_INHERIT, 0);
	si.hStdError = si.hStdOutput;
	CHECK(CreateProcessW(NULL, cmd, NULL, NULL, TRUE, 0, NULL, root, &si, &pi), "%ls", cmd);
	CloseHandle(si.hStdOutput);
	while (size < sizeof(buffer) - 1 && ReadFile(read, buffer + size, sizeof(buffer) - 1 - size, &got, NULL) && got)
		size += got;
	buffer[size] = 0;
	CHECK(!strcmp(buffer, expect), "%ls printed \"%s\", expected \"%s\"", command, buffer, expect);
	WaitForSingleObject(pi.hProcess, INFINITE);
	CloseHandle(pi.hThread);
	CloseHandle(pi.hProcess);
	CloseHandle(read);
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
	int argc, i, ret;
	BOOL keep = FALSE;
	WCHAR **argv = CommandLineToArgvW(GetCommandLineW(), &argc);

	InitializeCriticalSection(&session_cs);
	if (!module) {
		printf("there is no projectedfslib.dll\n");
		return 1;
	}
#define F(name) if (!(p##name = (void *)GetProcAddress(module, #name))) return 1;
	FUNCS
#undef F
	GetModuleFileNameW(NULL, self, MAX_PATH);
	/* the longest names have to fit into any path */
	GetEnvironmentVariableW(L"SystemDrive", root, MAX_PATH);
	swprintf(outside, MAX_PATH, L"%ls\\lsw-projfs%d.out", root, (int)sizeof(void *) * 8);
	swprintf(root + lstrlenW(root), 64, L"\\lsw-projfs%d", (int)sizeof(void *) * 8);

	for (i = 1; i < argc; i++) {
		srand(GetCurrentProcessId() ^ GetTickCount());
		if (!lstrcmpW(argv[i], L"-seed") && i + 1 < argc)
			seed = wcstoul(argv[++i], NULL, 10);
		else if (!lstrcmpW(argv[i], L"-ops") && i + 1 < argc)
			ops = wcstoul(argv[++i], NULL, 10);
		else if (!lstrcmpW(argv[i], L"-keep"))
			keep = TRUE;
		else if (!lstrcmpW(argv[i], L"-delete")) {
			delete_root();
			return failures;
		} else if (!lstrcmpW(argv[i], L"-provider") && i + 2 < argc)
			return provider((HANDLE)(UINT_PTR)_wcstoui64(argv[i + 1], NULL, 10), argv[i + 2][0] == '1');
		else if (!lstrcmpW(argv[i], L"-readers"))
			return readers();
		else if (!lstrcmpW(argv[i], L"-operations") && i + 1 < argc) {
			HANDLE mapping = (HANDLE)(UINT_PTR)_wcstoui64(argv[i + 1], NULL, 10);

			if (mapping)
				restarts = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, 0);
			run_model(FALSE);
			check_tree(&tree);
			ret = failures > 125 ? 125 : failures;
			return ret;
		} else if (!lstrcmpW(argv[i], L"-verify")) {
			HANDLE process = start_provider(FALSE);

			run_model(TRUE);
			model_only = FALSE;
			check_tree(&tree);
			stop(process);
			return finish("projfs -verify");
		}
	}

	RUN(test_cmd);
	RUN(test_readers);
	RUN(test_kill);
	RUN(test_operations);
	if (!keep)
		delete_root();
	return finish("projfs");
}
