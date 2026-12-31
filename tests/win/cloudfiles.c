/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Cloud files (cldapi.dll): the same as projfs.c, with a provider of placeholders. Files and directories keep
 * their identity when they are moved, and lose their data and get it back all the time.
 * The options are described in virttree.h. */
#define OWN_OPERATIONS 6
#define CAN_RENAME_DIRS TRUE
#include "virttree.h"
#include <cfapi.h>

#define FUNCS \
	F(CfRegisterSyncRoot) F(CfUnregisterSyncRoot) F(CfConnectSyncRoot) F(CfDisconnectSyncRoot) F(CfExecute) \
	F(CfDehydratePlaceholder) F(CfHydratePlaceholder) F(CfGetPlaceholderInfo) F(CfSetPinState) \
	F(CfGetPlaceholderStateFromFindData)
#define F(name) static typeof(name) *p##name;
FUNCS
#undef F

#define PARAM_SIZE(type, field) \
	(FIELD_OFFSET(CF_##type##_PARAMETERS, field) + sizeof(((CF_##type##_PARAMETERS *)0)->field))

/* the provider; the identity of a file is the path that it had when it was made */

static HRESULT execute(const CF_CALLBACK_INFO *info, CF_OPERATION_TYPE type, CF_OPERATION_PARAMETERS *params)
{
	CF_OPERATION_INFO op = { .StructSize = sizeof(op), .Type = type, .ConnectionKey = info->ConnectionKey,
				 .TransferKey = info->TransferKey, .RequestKey = info->RequestKey };

	return pCfExecute(&op, params);
}

static void CALLBACK fetch_data(const CF_CALLBACK_INFO *info, const CF_CALLBACK_PARAMETERS *params)
{
	CF_OPERATION_PARAMETERS op = { .ParamSize = PARAM_SIZE(OPERATION, TransferData) };
	unsigned int offset = params->FetchData.RequiredFileOffset.QuadPart, i, len;
	unsigned int end = offset + params->FetchData.RequiredLength.QuadPart;
	struct vitem item;
	HRESULT hr;
	BYTE *data;

	if (!find_vitem(info->FileIdentity, &item) || end > item.size) {
		CHECK(0, "%ls: wrong identity \"%ls\" or range %#x-%#x", info->NormalizedPath,
		      (const WCHAR *)info->FileIdentity, offset, end);
		op.TransferData.CompletionStatus = 0xc000cf08;	/* STATUS_CLOUD_FILE_UNSUCCESSFUL */
		op.TransferData.Offset = params->FetchData.RequiredFileOffset;
		op.TransferData.Length = params->FetchData.RequiredLength;
		execute(info, CF_OPERATION_TYPE_TRANSFER_DATA, &op);
		return;
	}
	data = malloc(end - offset);
	for (i = 0; i < end - offset; i++)
		data[i] = content(item.id, offset + i);
	for (i = 0; i < end - offset; i += len) {
		delay();
		len = (1 + rand() % 32) * 0x1000;
		if (len > end - offset - i)
			len = end - offset - i;
		op.TransferData.Buffer = data + i;
		op.TransferData.Offset.QuadPart = offset + i;
		op.TransferData.Length.QuadPart = len;
		hr = execute(info, CF_OPERATION_TYPE_TRANSFER_DATA, &op);
		/* the file can be gone when nobody waits for it any more */
		CHECK(hr == S_OK || hr == HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND) ||
		      hr == HRESULT_FROM_WIN32(ERROR_PATH_NOT_FOUND), "%ls: got %#lx", info->NormalizedPath, hr);
		if (hr != S_OK)
			break;
	}
	free(data);
}

static void CALLBACK validate_data(const CF_CALLBACK_INFO *info, const CF_CALLBACK_PARAMETERS *params)
{
	CF_OPERATION_PARAMETERS op = { .ParamSize = PARAM_SIZE(OPERATION, RetrieveData) };
	unsigned int offset = params->ValidateData.RequiredFileOffset.QuadPart, i;
	unsigned int len = params->ValidateData.RequiredLength.QuadPart;
	struct vitem item;
	BOOL good = FALSE;
	BYTE *data;
	HRESULT hr;

	delay();
	data = malloc(len);
	op.RetrieveData.Buffer = data;
	op.RetrieveData.Offset.QuadPart = offset;
	op.RetrieveData.Length.QuadPart = len;
	hr = execute(info, CF_OPERATION_TYPE_RETRIEVE_DATA, &op);
	if (hr == S_OK && find_vitem(info->FileIdentity, &item)) {
		for (i = 0; i < len && data[i] == content(item.id, offset + i); i++)
			;
		good = i == len;
	}
	free(data);
	/* when it isn't good it was dehydrated in the meantime, and then this has no effect */
	memset(&op, 0, sizeof(op));
	op.ParamSize = PARAM_SIZE(OPERATION, AckData);
	op.AckData.CompletionStatus = good ? 0 : 0xc000cf16;	/* STATUS_CLOUD_FILE_VALIDATION_FAILED */
	op.AckData.Offset.QuadPart = offset;
	op.AckData.Length.QuadPart = len;
	execute(info, CF_OPERATION_TYPE_ACK_DATA, &op);
}

static void CALLBACK fetch_placeholders(const CF_CALLBACK_INFO *info, const CF_CALLBACK_PARAMETERS *params)
{
	CF_OPERATION_PARAMETERS op = { .ParamSize = PARAM_SIZE(OPERATION, TransferPlaceholders) };
	WCHAR (*paths)[PATH_LEN] = calloc(MAX_NAMES, sizeof(*paths));
	CF_PLACEHOLDER_CREATE_INFO infos[MAX_NAMES] = { 0 };
	const WCHAR *dir = info->FileIdentity;
	struct vitem items[MAX_NAMES];
	int i, count, len;
	HRESULT hr;

	delay();
	count = get_items(dir, items);
	for (i = 0; i < count; i++) {
		swprintf(paths[i], PATH_LEN, L"%ls%ls%ls", dir, *dir ? L"\\" : L"", items[i].name);
		infos[i].RelativeFileName = items[i].name;
		infos[i].FileIdentity = paths[i];
		infos[i].FileIdentityLength = (lstrlenW(paths[i]) + 1) * sizeof(WCHAR);
		infos[i].Flags = CF_PLACEHOLDER_CREATE_FLAG_MARK_IN_SYNC;
		infos[i].FsMetadata.FileSize.QuadPart = items[i].size;
		infos[i].FsMetadata.BasicInfo.FileAttributes = items[i].dir ? FILE_ATTRIBUTE_DIRECTORY :
									      FILE_ATTRIBUTE_ARCHIVE;
		infos[i].FsMetadata.BasicInfo.LastWriteTime.QuadPart = 0x01d0000000000000 + (UINT64)items[i].id * 100;
	}
	op.TransferPlaceholders.PlaceholderTotalCount.QuadPart = count;
	for (i = 0; i < count; i += len) {
		len = 1 + rand() % count;
		if (len > count - i)
			len = count - i;
		if (len == count - i)
			op.TransferPlaceholders.Flags =
				CF_OPERATION_TRANSFER_PLACEHOLDERS_FLAG_DISABLE_ON_DEMAND_POPULATION;
		op.TransferPlaceholders.PlaceholderArray = infos + i;
		op.TransferPlaceholders.PlaceholderCount = len;
		hr = execute(info, CF_OPERATION_TYPE_TRANSFER_PLACEHOLDERS, &op);
		/* the provider before may have done a part of it */
		CHECK(hr == S_OK || hr == HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS), "%ls: got %#lx",
		      info->NormalizedPath, hr);
		delay();
	}
	free(paths);
}

static const CF_CALLBACK_REGISTRATION callbacks[] = {
	{ CF_CALLBACK_TYPE_FETCH_DATA, fetch_data },
	{ CF_CALLBACK_TYPE_VALIDATE_DATA, validate_data },
	{ CF_CALLBACK_TYPE_FETCH_PLACEHOLDERS, fetch_placeholders },
	CF_CALLBACK_REGISTRATION_END
};

static BOOL connect_provider(void)
{
	CF_CONNECTION_KEY key;
	HRESULT hr = pCfConnectSyncRoot(root, callbacks, NULL, 0, &key);

	CHECK(hr == S_OK, "got %#lx", hr);
	return hr == S_OK;
}

static BOOL is_away(DWORD error)
{
	return error == ERROR_CLOUD_FILE_PROVIDER_NOT_RUNNING || error == ERROR_CLOUD_FILE_PROVIDER_TERMINATED;
}

static void delete_root(void)
{
	WCHAR path[MAX_PATH + 4];
	HRESULT hr;

	if (GetFileAttributesW(root) != INVALID_FILE_ATTRIBUTES) {
		hr = pCfUnregisterSyncRoot(root);
		CHECK(hr == S_OK || hr == HRESULT_FROM_WIN32(ERROR_CLOUD_FILE_NOT_UNDER_SYNC_ROOT), "got %#lx", hr);
		swprintf(path, ARRAYSIZE(path), L"\\\\?\\%ls", root);
		delete_tree(path);
	}
	delete_tree(outside);
	CHECK(GetFileAttributesW(root) == INVALID_FILE_ATTRIBUTES, "%ls is still there", root);
}

static void create_root_with(CF_HYDRATION_POLICY_PRIMARY hydration, CF_HYDRATION_POLICY_MODIFIER modifier)
{
	CF_SYNC_REGISTRATION reg = { .StructSize = sizeof(reg), .ProviderName = L"LSW test", .ProviderVersion = L"1",
				     .FileIdentity = L"", .FileIdentityLength = sizeof(WCHAR) };
	CF_SYNC_POLICIES policies = { .StructSize = sizeof(policies) };
	HRESULT hr;

	delete_root();
	CHECK(CreateDirectoryW(root, NULL), "%ls", root);
	CreateDirectoryW(outside, NULL);
	policies.Hydration.Primary = hydration;
	policies.Hydration.Modifier = modifier;
	policies.Population.Primary = CF_POPULATION_POLICY_FULL;
	hr = pCfRegisterSyncRoot(root, &reg, &policies, 0);
	CHECK(hr == S_OK, "got %#lx", hr);
}

static void create_root(void)
{
	create_root_with(seed % 4 == 1 ? CF_HYDRATION_POLICY_FULL :
			 seed % 4 == 2 ? CF_HYDRATION_POLICY_PROGRESSIVE : CF_HYDRATION_POLICY_PARTIAL,
			 seed % 4 == 3 ? CF_HYDRATION_POLICY_MODIFIER_VALIDATION_REQUIRED : 0);
}

/* more operations */

static BOOL again_hr(HRESULT hr)
{
	SetLastError(HRESULT_CODE(hr));
	return again(hr == S_OK);
}

static HRESULT dehydrate(HANDLE file, unsigned int start, LONGLONG size)
{
	LARGE_INTEGER offset = { .QuadPart = start }, length = { .QuadPart = size };
	HRESULT hr;

	do
		hr = pCfDehydratePlaceholder(file, offset, length, 0, NULL);
	while (again_hr(hr));
	return hr;
}

static void leave_tree(struct node *node)
{
	node->placeholder = node->pinned = node->vdir = FALSE;
	if (!node->dir)
		return;
	load_node(node);
	for (node = node->children; node; node = node->next)
		leave_tree(node);
}

static void do_own_operation(int op)
{
	const HRESULT not_cloud = HRESULT_FROM_WIN32(ERROR_NOT_A_CLOUD_FILE);
	WCHAR path[PATH_LEN], path2[PATH_LEN], name[NAME_LEN];
	LARGE_INTEGER offset, length;
	unsigned int start, size;
	WIN32_FIND_DATAW data;
	struct node *node;
	HANDLE file;
	HRESULT hr;
	BOOL ret;

	if (op == 4) {			/* a whole directory goes out of the root, and in again */
		node = random_node(TRUE);
		if (!node->parent)
			return;
		full_path(node, path);
		random_name(node->parent, name);
		new_path(node->parent, name, path2);
		leave_tree(node);
		if (!model_only) {
			WCHAR away[MAX_PATH + 8];

			swprintf(away, ARRAYSIZE(away), L"\\\\?\\%ls\\moved", outside);
			do
				ret = MoveFileExW(path, away, 0);
			while (again(ret));
			CHECK(ret, "%ls to %ls", path, away);
			check_dir(node, away);
			ret = MoveFileExW(away, path2, 0);
			CHECK(ret, "%ls to %ls", away, path2);
		}
		move_node(node, node->parent, name);
		return;
	}

	node = random_node(FALSE);
	if (!node)
		return;
	full_path(node, path);
	start = rnd(node->size / 0x1000 + 1) * 0x1000;
	size = (rnd(16) + 1) * 0x1000;	/* can be more than there is */
	offset.QuadPart = start;
	length.QuadPart = size;
	if (model_only) {
		if (op == 3 && node->placeholder)
			node->pinned = rnd(3) == 0;
		return;
	}
	file = open_path(path, GENERIC_READ | GENERIC_WRITE, OPEN_EXISTING, 0);
	CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
	switch (op) {
	case 0: case 1:			/* the data goes away, or a part of it */
		hr = op ? dehydrate(file, start, size) : dehydrate(file, 0, CF_EOF);
		if (!node->placeholder)
			CHECK(hr == not_cloud, "%ls: got %#lx", path, hr);
		else if (node->pinned || node->data)
			CHECK((node->pinned && hr == HRESULT_FROM_WIN32(ERROR_CLOUD_FILE_PINNED)) ||
			      (node->data && hr == HRESULT_FROM_WIN32(ERROR_CLOUD_FILE_NOT_IN_SYNC)),
			      "%ls: got %#lx", path, hr);
		else
			CHECK(hr == S_OK, "%ls: got %#lx", path, hr);
		if (hr != S_OK || op || !node->size)
			break;
		CloseHandle(file);
		do
			file = FindFirstFileW(path, &data);
		while (again(file != INVALID_HANDLE_VALUE));
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", path);
		if (file == INVALID_HANDLE_VALUE)
			return;
		FindClose(file);
		file = NULL;
		CHECK(pCfGetPlaceholderStateFromFindData(&data) & CF_PLACEHOLDER_STATE_PARTIAL, "%ls: attributes %#lx",
		      path, data.dwFileAttributes);
		break;
	case 2:				/* get a part, or all of it */
		if (rnd(2)) {
			offset.QuadPart = 0;
			length.QuadPart = CF_EOF;
		}
		do
			hr = pCfHydratePlaceholder(file, offset, length, 0, NULL);
		while (again_hr(hr));
		CHECK(hr == (node->placeholder ? S_OK : not_cloud), "%ls: got %#lx", path, hr);
		break;
	case 3:				/* keep it, or not */
		ret = rnd(3) == 0;
		hr = pCfSetPinState(file, ret ? CF_PIN_STATE_PINNED : CF_PIN_STATE_UNSPECIFIED, 0, NULL);
		CHECK(hr == (node->placeholder ? S_OK : not_cloud), "%ls: got %#lx", path, hr);
		if (node->placeholder)
			node->pinned = ret;
		break;
	case 5: {			/* what is known of it */
		CF_PLACEHOLDER_STANDARD_INFO *info = malloc(sizeof(*info) + PATH_LEN * sizeof(WCHAR));
		DWORD got;

		hr = pCfGetPlaceholderInfo(file, CF_PLACEHOLDER_INFO_STANDARD, info,
					   sizeof(*info) + PATH_LEN * sizeof(WCHAR), &got);
		CHECK(hr == (node->placeholder ? S_OK : not_cloud), "%ls: got %#lx", path, hr);
		if (hr == S_OK) {
			CHECK(info->InSyncState == (node->data ? CF_IN_SYNC_STATE_NOT_IN_SYNC : CF_IN_SYNC_STATE_IN_SYNC),
			      "%ls: state %u", path, info->InSyncState);
			CHECK(info->PinState == (node->pinned ? CF_PIN_STATE_PINNED : CF_PIN_STATE_UNSPECIFIED),
			      "%ls: state %u", path, info->PinState);
			CHECK(!lstrcmpW((WCHAR *)info->FileIdentity, node->vpath), "%ls: identity %ls", path,
			      (WCHAR *)info->FileIdentity);
			CHECK(info->OnDiskDataSize.QuadPart <= node->size &&
			      (!node->data || info->OnDiskDataSize.QuadPart == node->size), "%ls: %#lx of %#x", path,
			      info->OnDiskDataSize.u.LowPart, node->size);
			CHECK(info->ModifiedDataSize.QuadPart <= (node->data ? node->size : 0), "%ls: %#lx of %#x",
			      path, info->ModifiedDataSize.u.LowPart, node->size);
		}
		free(info);
		break;
	}
	}
	if (file)
		CloseHandle(file);
}

/* the data goes away while others read it */
static void after_reading(struct node *node, const WCHAR *path)
{
	HANDLE file;
	HRESULT hr;

	if (rnd(3) || node->data || !node->placeholder)
		return;
	file = open_path(path, GENERIC_READ | GENERIC_WRITE, OPEN_EXISTING, 0);
	hr = dehydrate(file, 0, CF_EOF);
	CHECK(hr == S_OK || hr == HRESULT_FROM_WIN32(ERROR_CLOUD_FILE_IN_USE) ||
	      hr == HRESULT_FROM_WIN32(ERROR_CLOUD_FILE_PINNED), "%ls: got %#lx", path, hr);
	CloseHandle(file);
}

/* programs that know nothing of this */

static void CALLBACK simple_data(const CF_CALLBACK_INFO *info, const CF_CALLBACK_PARAMETERS *params)
{
	CF_OPERATION_PARAMETERS op = { .ParamSize = PARAM_SIZE(OPERATION, TransferData) };

	op.TransferData.Buffer = info->FileIdentity;
	op.TransferData.Length.QuadPart = 7;
	execute(info, CF_OPERATION_TYPE_TRANSFER_DATA, &op);
}

static void CALLBACK simple_placeholders(const CF_CALLBACK_INFO *info, const CF_CALLBACK_PARAMETERS *params)
{
	CF_OPERATION_PARAMETERS op = { .ParamSize = PARAM_SIZE(OPERATION, TransferPlaceholders) };
	CF_PLACEHOLDER_CREATE_INFO infos[2] = {
		{ .RelativeFileName = L"one.txt", .FileIdentity = "first!\n", .FileIdentityLength = 7 },
		{ .RelativeFileName = L"two.txt", .FileIdentity = "second\n", .FileIdentityLength = 7 } };

	infos[0].Flags = infos[1].Flags = CF_PLACEHOLDER_CREATE_FLAG_MARK_IN_SYNC;
	infos[0].FsMetadata.FileSize.QuadPart = infos[1].FsMetadata.FileSize.QuadPart = 7;
	infos[0].FsMetadata.BasicInfo.LastWriteTime.QuadPart = 0x01d0000000000000;
	op.TransferPlaceholders.Flags = CF_OPERATION_TRANSFER_PLACEHOLDERS_FLAG_DISABLE_ON_DEMAND_POPULATION;
	op.TransferPlaceholders.PlaceholderArray = infos;
	op.TransferPlaceholders.PlaceholderCount = 2;
	op.TransferPlaceholders.PlaceholderTotalCount.QuadPart = 2;
	execute(info, CF_OPERATION_TYPE_TRANSFER_PLACEHOLDERS, &op);
}

static void test_cmd(void)
{
	static const CF_CALLBACK_REGISTRATION simple[] = {
		{ CF_CALLBACK_TYPE_FETCH_DATA, simple_data },
		{ CF_CALLBACK_TYPE_FETCH_PLACEHOLDERS, simple_placeholders },
		CF_CALLBACK_REGISTRATION_END
	};
	CF_CONNECTION_KEY key;
	HRESULT hr;

	create_root_with(CF_HYDRATION_POLICY_PARTIAL, 0);
	hr = pCfConnectSyncRoot(root, simple, NULL, 0, &key);
	CHECK(hr == S_OK, "got %#lx", hr);
	run_cmd(L"dir /b", "one.txt\r\ntwo.txt\r\n");
	run_cmd(L"type ONE.TXT", "first!\n");
	run_cmd(L"copy two.txt copy.txt > nul", "");
	run_cmd(L"type copy.txt", "second\n");
	run_cmd(L"echo more>> two.txt", "");
	run_cmd(L"type two.txt", "second\nmore\r\n");
	run_cmd(L"ren one.txt three.txt", "");
	run_cmd(L"dir /b", "copy.txt\r\nthree.txt\r\ntwo.txt\r\n");
	run_cmd(L"type three.txt", "first!\n");
	run_cmd(L"if exist one.txt echo it is there", "");
	run_cmd(L"del two.txt", "");
	run_cmd(L"dir /b", "copy.txt\r\nthree.txt\r\n");
	run_cmd(L"for %f in (*) do @echo %f", "copy.txt\r\nthree.txt\r\n");
	run_cmd(L"findstr first *.txt", "three.txt:first!\n");
	hr = pCfDisconnectSyncRoot(key);
	CHECK(hr == S_OK, "got %#lx", hr);
	delete_root();
}

int main(void)
{
	HMODULE module = LoadLibraryW(L"cldapi.dll");
	BOOL keep = FALSE;
	int ret;

	if (!module) {
		printf("there is no cldapi.dll\n");
		return 1;
	}
#define F(name) if (!(p##name = (void *)GetProcAddress(module, #name))) return 1;
	FUNCS
#undef F
	if (do_command("cloudfiles", &keep, &ret))
		return ret;

	RUN(test_cmd);
	RUN(test_readers);
	RUN(test_leftovers);
	RUN(test_kill);
	RUN(test_operations);
	if (!keep)
		delete_root();
	return finish("cloudfiles");
}
