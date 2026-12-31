/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Files on normal drives: what programs expect beyond what Wine does (fsdrive.c has the basics) */
#include "wintest.h"
#include <winioctl.h>
#include <ddk/mountmgr.h>
#include <psapi.h>
#include <stddef.h>

#ifndef STATUS_INFO_LENGTH_MISMATCH
#define STATUS_INFO_LENGTH_MISMATCH ((NTSTATUS)0xc0000004)
#endif
#ifndef STATUS_LOCK_NOT_GRANTED
#define STATUS_LOCK_NOT_GRANTED ((NTSTATUS)0xc0000055)
#endif
#ifndef STATUS_BUFFER_OVERFLOW
#define STATUS_BUFFER_OVERFLOW ((NTSTATUS)0x80000005)
#endif

static WCHAR dir[MAX_PATH], self[MAX_PATH];

static const WCHAR *path(const WCHAR *name)
{
	static WCHAR buffers[4][MAX_PATH * 2];
	static int n;
	WCHAR *ret = buffers[n++ % 4];

	swprintf(ret, MAX_PATH * 2, L"%ls\\%ls", dir, name);
	return ret;
}

static HANDLE create(const WCHAR *name, DWORD flags)
{
	return CreateFileW(path(name), GENERIC_READ | GENERIC_WRITE | DELETE, FILE_SHARE_READ | FILE_SHARE_WRITE |
			   FILE_SHARE_DELETE, NULL, OPEN_ALWAYS, flags, NULL);
}

static HANDLE start_child(const WCHAR *args)
{
	STARTUPINFOW si = { .cb = sizeof(si) };
	PROCESS_INFORMATION pi;
	WCHAR cmd[MAX_PATH * 3];

	swprintf(cmd, ARRAYSIZE(cmd), L"\"%ls\" %ls", self, args);
	if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi))
		return NULL;
	CloseHandle(pi.hThread);
	return pi.hProcess;
}

static IO_STATUS_BLOCK *apc_io;

static void NTAPI lock_apc(void *context, IO_STATUS_BLOCK *io, ULONG reserved)
{
	(void)reserved;
	if (context == lock_apc)
		apc_io = io;
}

#define PENDING(x) (SetLastError(0), !(x) && GetLastError() == ERROR_IO_PENDING)

static void test_lock_waits(void)
{
	OVERLAPPED ov[4] = {{0}}, *result;
	HANDLE a, b, c, port, process, event;
	NTSTATUS (NTAPI *lock)(HANDLE, HANDLE, PIO_APC_ROUTINE, void *, IO_STATUS_BLOCK *, LARGE_INTEGER *,
			       LARGE_INTEGER *, ULONG *, BOOLEAN, BOOLEAN) =
		(void *)GetProcAddress(GetModuleHandleW(L"ntdll"), "NtLockFile");
	LARGE_INTEGER offset = { .QuadPart = 0 }, count = { .QuadPart = 10 };
	WCHAR args[MAX_PATH * 2];
	IO_STATUS_BLOCK io;
	NTSTATUS status;
	ULONG_PTR key;
	DWORD size;
	int i;

	for (i = 0; i < 4; i++)
		ov[i].hEvent = CreateEventW(NULL, TRUE, TRUE, NULL);
	a = create(L"locks", FILE_FLAG_OVERLAPPED);
	b = create(L"locks", FILE_FLAG_OVERLAPPED);
	c = create(L"locks", FILE_FLAG_OVERLAPPED);

	/* without a conflict it's done at once */
	CHECK(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov[0]));
	CHECK(WaitForSingleObject(ov[0].hEvent, 0) == WAIT_OBJECT_0);
	/* this has a status of its own, not that of reads and writes */
	status = lock(b, NULL, NULL, NULL, &io, &offset, &count, NULL, TRUE, TRUE);
	CHECK(status == STATUS_LOCK_NOT_GRANTED, "%#lx", status);

	/* shared ones all get the lock when the exclusive one goes, the exclusive one behind them has to wait */
	CHECK(PENDING(LockFileEx(b, 0, 0, 5, 0, &ov[1])));
	CHECK(PENDING(LockFileEx(c, 0, 0, 5, 0, &ov[2])));
	CHECK(PENDING(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 5, 0, &ov[3])));
	CHECK(WaitForSingleObject(ov[1].hEvent, 50) == WAIT_TIMEOUT);
	SetLastError(0);
	CHECK(!GetOverlappedResult(b, &ov[1], &size, FALSE) && GetLastError() == ERROR_IO_INCOMPLETE);
	CHECK(UnlockFileEx(a, 0, 10, 0, &ov[0]));
	CHECK(WaitForSingleObject(ov[1].hEvent, 5000) == WAIT_OBJECT_0);
	CHECK(WaitForSingleObject(ov[2].hEvent, 5000) == WAIT_OBJECT_0);
	CHECK(GetOverlappedResult(b, &ov[1], &size, FALSE) && !size);
	CHECK(GetOverlappedResult(c, &ov[2], &size, FALSE) && !size);
	CHECK(WaitForSingleObject(ov[3].hEvent, 50) == WAIT_TIMEOUT);
	CHECK(UnlockFileEx(b, 0, 5, 0, &ov[1]));
	CHECK(WaitForSingleObject(ov[3].hEvent, 50) == WAIT_TIMEOUT);
	CloseHandle(c);	/* that unlocks as well */
	CHECK(WaitForSingleObject(ov[3].hEvent, 5000) == WAIT_OBJECT_0);
	CHECK(GetOverlappedResult(a, &ov[3], &size, FALSE));
	SetLastError(0);
	CHECK(!LockFileEx(b, LOCKFILE_FAIL_IMMEDIATELY, 0, 5, 0, &ov[1]) && GetLastError() == ERROR_LOCK_VIOLATION);

	/* cancel */
	CHECK(PENDING(LockFileEx(b, LOCKFILE_EXCLUSIVE_LOCK, 0, 5, 0, &ov[1])));
	CHECK(PENDING(LockFileEx(b, LOCKFILE_EXCLUSIVE_LOCK, 0, 5, 0, &ov[2])));
	CHECK(CancelIoEx(b, &ov[1]));
	SetLastError(0);
	CHECK(!GetOverlappedResult(b, &ov[1], &size, TRUE) && GetLastError() == ERROR_OPERATION_ABORTED);
	CHECK(WaitForSingleObject(ov[2].hEvent, 0) == WAIT_TIMEOUT);
	CHECK(UnlockFileEx(a, 0, 5, 0, &ov[3]));
	CHECK(GetOverlappedResult(b, &ov[2], &size, TRUE));
	CHECK(UnlockFileEx(b, 0, 5, 0, &ov[2]));
	SetLastError(0);
	CHECK(!UnlockFileEx(b, 0, 5, 0, &ov[2]) && GetLastError() == ERROR_NOT_LOCKED);

	/* closing the file with a wait in progress */
	CHECK(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov[0]));
	CHECK(PENDING(LockFileEx(b, LOCKFILE_EXCLUSIVE_LOCK, 0, 5, 0, &ov[1])));
	CloseHandle(b);
	CHECK(WaitForSingleObject(ov[1].hEvent, 5000) == WAIT_OBJECT_0);
	CHECK(UnlockFileEx(a, 0, 10, 0, &ov[0]));
	CHECK(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov[0]));

	/* completion port */
	b = create(L"locks", FILE_FLAG_OVERLAPPED);
	port = CreateIoCompletionPort(b, NULL, 123, 0);
	CHECK(port != NULL);
	CHECK(PENDING(LockFileEx(b, LOCKFILE_EXCLUSIVE_LOCK, 0, 5, 0, &ov[1])));
	CHECK(!GetQueuedCompletionStatus(port, &size, &key, &result, 20) && !result);
	CHECK(UnlockFileEx(a, 0, 10, 0, &ov[0]));
	CHECK(GetQueuedCompletionStatus(port, &size, &key, &result, 5000));
	CHECK(result == &ov[1] && key == 123 && !size, "%p %d %ld", result, (int)key, size);
	CloseHandle(b);
	CloseHandle(port);

	/* APC */
	b = create(L"locks", FILE_FLAG_OVERLAPPED);
	CHECK(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov[0]));
	event = CreateEventW(NULL, TRUE, FALSE, NULL);
	status = lock(b, event, lock_apc, lock_apc, &io, &offset, &count, NULL, FALSE, TRUE);
	CHECK(status == STATUS_PENDING, "%lx", status);
	CHECK(SleepEx(20, TRUE) == 0);
	CHECK(UnlockFileEx(a, 0, 10, 0, &ov[0]));
	CHECK(SleepEx(5000, TRUE) == WAIT_IO_COMPLETION);
	CHECK(apc_io == &io);
	CHECK(WaitForSingleObject(event, 0) == WAIT_OBJECT_0);
	CHECK(!io.Status && !io.Information);
	CloseHandle(event);
	CloseHandle(b);

	/* another process has the lock and dies */
	swprintf(args, ARRAYSIZE(args), L"lock \"%ls\"", path(L"locks"));
	ResetEvent(ov[0].hEvent);
	event = CreateEventW(NULL, TRUE, FALSE, L"lsw_files_locked");
	process = start_child(args);
	CHECK(process != NULL);
	CHECK(WaitForSingleObject(event, 60000) == WAIT_OBJECT_0);
	CHECK(PENDING(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov[0])));
	CHECK(WaitForSingleObject(ov[0].hEvent, 50) == WAIT_TIMEOUT);
	TerminateProcess(process, 0);
	CHECK(WaitForSingleObject(ov[0].hEvent, 5000) == WAIT_OBJECT_0);
	CHECK(GetOverlappedResult(a, &ov[0], &size, FALSE));
	CloseHandle(process);

	/* and one that dies while it's waiting */
	ResetEvent(event);
	swprintf(args, ARRAYSIZE(args), L"wait \"%ls\"", path(L"locks"));
	process = start_child(args);
	CHECK(WaitForSingleObject(event, 60000) == WAIT_OBJECT_0);
	TerminateProcess(process, 0);
	CHECK(WaitForSingleObject(process, 5000) == WAIT_OBJECT_0);
	CHECK(UnlockFileEx(a, 0, 10, 0, &ov[0]));
	CHECK(LockFileEx(a, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov[0]));
	CloseHandle(process);
	CloseHandle(event);

	CloseHandle(a);
	for (i = 0; i < 4; i++)
		CloseHandle(ov[i].hEvent);
	CHECK(DeleteFileW(path(L"locks")));
}

/* Make a drive of a directory, or remove it again without one. Windows has no such request. */
static BOOL define_drive(WCHAR letter, const WCHAR *directory)
{
	struct {
		ULONG size, type, fs_type;
		DWORD serial;
		ULONGLONG unix_dev;
		WCHAR letter;
		USHORT mount_point, device, label;
		char path[MAX_PATH * 3];
	} drive = { .letter = letter, .type = DRIVE_NO_ROOT_DIR };
	char *(CDECL *get_unix_name)(const WCHAR *) =
		(void *)GetProcAddress(GetModuleHandleW(L"kernel32"), "wine_get_unix_file_name");
	HANDLE manager;
	char *name;
	DWORD size;
	BOOL ret;

	if (directory) {
		if (!get_unix_name || !(name = get_unix_name(directory)))
			return FALSE;
		lstrcpynA(drive.path, name, sizeof(drive.path));
		HeapFree(GetProcessHeap(), 0, name);
		drive.type = DRIVE_FIXED;
		drive.mount_point = offsetof(__typeof__(drive), path);
	}
	manager = CreateFileW(MOUNTMGR_DOS_DEVICE_NAME, GENERIC_READ | GENERIC_WRITE,
			      FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
	ret = DeviceIoControl(manager, CTL_CODE(MOUNTMGRCONTROLTYPE, 32, METHOD_BUFFERED, FILE_READ_ACCESS | FILE_WRITE_ACCESS),
			      &drive, sizeof(drive), NULL, 0, &size, NULL);
	CloseHandle(manager);
	return ret;
}

static int child(int argc, WCHAR **argv)
{
	OVERLAPPED ov = {0};
	HANDLE file, event;

	if (argc < 3)
		return 1;
	if (!wcscmp(argv[1], L"drive"))
		return !define_drive(argv[2][0], argc > 3 ? argv[3] : NULL);
	if (!wcscmp(argv[1], L"label") && argc > 3) {
		WCHAR root[4] = { argv[2][0], ':', '\\', 0 };

		return !SetVolumeLabelW(root, argv[3]);
	}
	if (!wcscmp(argv[1], L"move") && argc > 3)
		return !MoveFileW(argv[2], argv[3]);
	file = CreateFileW(argv[2], GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE |
			   FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, NULL);
	event = OpenEventW(EVENT_MODIFY_STATE, FALSE, L"lsw_files_locked");
	LockFileEx(file, LOCKFILE_EXCLUSIVE_LOCK, 0, 10, 0, &ov);
	SetEvent(event);
	Sleep(60000);
	return 0;
}

/* the drives also have names with GUIDs */
static void test_volume_names(void)
{
	WCHAR volume[60], name[MAX_PATH * 2], final[MAX_PATH * 2], root[4] = { dir[0], ':', '\\', 0 }, *file;
	BY_HANDLE_FILE_INFORMATION info1, info2;
	WIN32_FIND_DATAW data;
	HANDLE handle, find;
	DWORD len;

	CloseHandle(create(L"volume.txt", 0));
	CHECK(GetVolumeNameForVolumeMountPointW(root, volume, ARRAYSIZE(volume)));
	swprintf(name, ARRAYSIZE(name), L"%ls%ls", volume, path(L"volume.txt") + 3);
	CHECK(GetFileAttributesW(name) != INVALID_FILE_ATTRIBUTES, "%ls", name);
	handle = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(handle != INVALID_HANDLE_VALUE);
	CHECK(GetFileInformationByHandle(handle, &info1));
	len = GetFinalPathNameByHandleW(handle, final, ARRAYSIZE(final), VOLUME_NAME_GUID);
	CHECK(len && len < ARRAYSIZE(final) && !wcsnicmp(final, volume, wcslen(volume)), "%ls", final);
	CloseHandle(handle);
	handle = create(L"volume.txt", 0);
	CHECK(GetFileInformationByHandle(handle, &info2));
	CHECK(info1.nFileIndexLow == info2.nFileIndexLow && info1.nFileIndexHigh == info2.nFileIndexHigh);
	CloseHandle(handle);

	/* new ones, with the name in another case */
	file = wcsrchr(name, '\\') + 1;
	wcscpy(file, L"volume2.txt");
	CharUpperBuffW(name + 4, 6);
	handle = CreateFileW(name, GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
	CHECK(handle != INVALID_HANDLE_VALUE);
	CloseHandle(handle);
	CHECK(GetFileAttributesW(path(L"volume2.txt")) != INVALID_FILE_ATTRIBUTES);
	wcscpy(file, L"volume*");
	find = FindFirstFileW(name, &data);
	CHECK(find != INVALID_HANDLE_VALUE);
	CHECK(FindNextFileW(find, &data));
	CHECK(!FindNextFileW(find, &data) && GetLastError() == ERROR_NO_MORE_FILES);
	FindClose(find);
	wcscpy(file, L"missing");
	SetLastError(0);
	CHECK(GetFileAttributesW(name) == INVALID_FILE_ATTRIBUTES && GetLastError() == ERROR_FILE_NOT_FOUND);
	wcscpy(file, L"volume2.txt");
	CHECK(DeleteFileW(name));

	/* the drive mounted in a folder */
	CHECK(CreateDirectoryW(path(L"mounted"), NULL));
	swprintf(name, ARRAYSIZE(name), L"%ls\\", path(L"mounted"));
	CHECK(SetVolumeMountPointW(name, volume));
	CHECK(GetFileAttributesW(path(L"mounted")) & FILE_ATTRIBUTE_REPARSE_POINT);
	wcscat(name, path(L"volume.txt") + 3);
	CHECK(GetFileAttributesW(name) != INVALID_FILE_ATTRIBUTES);
	handle = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(handle != INVALID_HANDLE_VALUE);
	CloseHandle(handle);
	swprintf(name, ARRAYSIZE(name), L"%ls\\", path(L"mounted"));
	CHECK(DeleteVolumeMountPointW(name));
	CHECK(GetFileAttributesW(path(L"volume.txt")) != INVALID_FILE_ATTRIBUTES);
	CHECK(RemoveDirectoryW(path(L"mounted")));
	CHECK(DeleteFileW(path(L"volume.txt")));

	/* a volume that doesn't exist */
	SetLastError(0);
	handle = CreateFileW(L"\\\\?\\Volume{12345678-1234-1234-1234-123456789012}\\x", GENERIC_READ, 0, NULL,
			     OPEN_EXISTING, 0, NULL);
	CHECK(handle == INVALID_HANDLE_VALUE && GetLastError() == ERROR_PATH_NOT_FOUND);
}

/* which drive a device is, as programs find out that got the name of a file from the system */
static WCHAR get_device_letter(const WCHAR *device)
{
	static ULONGLONG in[64], out[2048];
	MOUNTMGR_MOUNT_POINTS *points = (MOUNTMGR_MOUNT_POINTS *)out;
	MOUNTMGR_MOUNT_POINT *point = (MOUNTMGR_MOUNT_POINT *)in;
	HANDLE manager = CreateFileW(MOUNTMGR_DOS_DEVICE_NAME, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
				     OPEN_EXISTING, 0, NULL);
	DWORD size = 0, i;
	WCHAR ret = 0;

	memset(point, 0, sizeof(*point));
	point->DeviceNameOffset = sizeof(*point);
	point->DeviceNameLength = lstrlenW(device) * sizeof(WCHAR);
	memcpy(point + 1, device, point->DeviceNameLength);
	CHECK(DeviceIoControl(manager, IOCTL_MOUNTMGR_QUERY_POINTS, point, sizeof(*point) + point->DeviceNameLength,
			      points, sizeof(out), &size, NULL));
	for (i = 0; size && i < points->NumberOfMountPoints; i++) {
		const WCHAR *link = (WCHAR *)((char *)points + points->MountPoints[i].SymbolicLinkNameOffset);

		if (points->MountPoints[i].SymbolicLinkNameLength == 14 * sizeof(WCHAR) &&
		    !memcmp(link, L"\\DosDevices\\", 12 * sizeof(WCHAR)))
			ret = link[12];
	}
	CloseHandle(manager);
	return ret;
}

/* The object manager has the names of devices, and the DOS names come from the mount manager. */
static void test_object_names(void)
{
	static ULONGLONG buffer[1024];
	NTSTATUS (NTAPI *query)(HANDLE, int, void *, ULONG, ULONG *) =
		(void *)GetProcAddress(GetModuleHandleW(L"ntdll"), "NtQueryObject");
	NTSTATUS (NTAPI *open)(HANDLE *, ACCESS_MASK, OBJECT_ATTRIBUTES *, IO_STATUS_BLOCK *, ULONG, ULONG) =
		(void *)GetProcAddress(GetModuleHandleW(L"ntdll"), "NtOpenFile");
	UNICODE_STRING *str = (UNICODE_STRING *)buffer;
	WCHAR file[MAX_PATH], drive[3], device[MAX_PATH], expect[MAX_PATH * 2], name[MAX_PATH * 2];
	OBJECT_ATTRIBUTES attr = { .Length = sizeof(attr), .Attributes = OBJ_CASE_INSENSITIVE };
	IO_STATUS_BLOCK io;
	HANDLE a, b, mapping;
	ULONG size, needed;
	NTSTATUS status;
	void *view;
	int i;

	for (i = 0; i < 3; i++) {
		if (i == 0)
			lstrcpyW(file, path(L"object name.txt"));
		else if (i == 1)
			lstrcpyW(file, self);
		else
			GetWindowsDirectoryW(file, MAX_PATH);
		lstrcpynW(drive, file, 3);
		CHECK(QueryDosDeviceW(drive, device, MAX_PATH) && !_wcsnicmp(device, L"\\Device\\", 8), "%ls", device);
		swprintf(expect, ARRAYSIZE(expect), L"%ls%ls", device, file + 2);
		a = CreateFileW(file, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
				i ? OPEN_EXISTING : OPEN_ALWAYS, FILE_FLAG_BACKUP_SEMANTICS, NULL);
		CHECK(a != INVALID_HANDLE_VALUE);

		status = query(a, 1, buffer, sizeof(buffer), &size);
		CHECK(!status, "%#lx", status);
		CHECK(!_wcsicmp(str->Buffer, expect), "%ls %ls", str->Buffer, expect);
		CHECK(str->Length == lstrlenW(expect) * sizeof(WCHAR), "%u", str->Length);
		CHECK(str->MaximumLength == str->Length + sizeof(WCHAR));
		CHECK(size == sizeof(*str) + str->MaximumLength, "%lu", size);
		CHECK(query(a, 1, buffer, 0, &needed) == STATUS_INFO_LENGTH_MISMATCH && needed == size, "%lu", needed);
		status = query(a, 1, buffer, size - 2, &needed);
		CHECK(status == STATUS_BUFFER_OVERFLOW && needed == size, "%#lx %lu", status, needed);
		CHECK(!query(a, 1, buffer, size, &needed) && needed == size, "%lu", needed);

		attr.ObjectName = str;
		status = open(&b, GENERIC_READ | SYNCHRONIZE, &attr, &io, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
			      FILE_SYNCHRONOUS_IO_NONALERT);
		CHECK(!status, "%#lx", status);
		size = GetFinalPathNameByHandleW(b, name, ARRAYSIZE(name), VOLUME_NAME_DOS);
		CHECK(size && !_wcsicmp(name + 4, file), "%ls", name);
		size = GetFinalPathNameByHandleW(b, name, ARRAYSIZE(name), VOLUME_NAME_NT);
		CHECK(size && !_wcsicmp(name, expect), "%ls", name);
		CloseHandle(b);

		if (i == 1) {
			mapping = CreateFileMappingW(a, NULL, PAGE_READONLY, 0, 0, NULL);
			view = MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, 0);
			CHECK(GetMappedFileNameW(GetCurrentProcess(), view, name, ARRAYSIZE(name)) &&
			      !_wcsicmp(name, expect), "%ls", name);
			UnmapViewOfFile(view);
			CloseHandle(mapping);
			CHECK(GetProcessImageFileNameW(GetCurrentProcess(), name, ARRAYSIZE(name)) &&
			      !_wcsicmp(name, expect), "%ls", name);
		}
		CloseHandle(a);
		CHECK(get_device_letter(device) == drive[0], "%ls %c %ls", device, get_device_letter(device), drive);
	}
	DeleteFileW(path(L"object name.txt"));

	/* other files have the names of their devices */
	a = CreateFileW(L"NUL", GENERIC_READ, 0, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(!query(a, 1, buffer, sizeof(buffer), &size) && !_wcsicmp(str->Buffer, L"\\Device\\Null"), "%ls", str->Buffer);
	CloseHandle(a);
	a = CreateNamedPipeW(L"\\\\.\\pipe\\lsw object name", PIPE_ACCESS_DUPLEX, 0, 1, 0, 0, 0, NULL);
	CHECK(!query(a, 1, buffer, sizeof(buffer), &size) &&
	      !_wcsicmp(str->Buffer, L"\\Device\\NamedPipe\\lsw object name"), "%ls", str->Buffer);
	CloseHandle(a);
}

static void test_find(void)
{
	WIN32_FIND_DATAW data;
	HANDLE find;
	int count;

	/* *.* means everything */
	CloseHandle(create(L"noext", 0));
	find = FindFirstFileW(path(L"*.*"), &data);
	CHECK(find != INVALID_HANDLE_VALUE);
	for (count = 1; FindNextFileW(find, &data); count++)
		;
	CHECK(count == 3, "%d", count);

	/* the search doesn't keep anyone from deleting the directory's files */
	CHECK(DeleteFileW(path(L"noext")));
	FindClose(find);

	/* nor the directory itself */
	CHECK(CreateDirectoryW(path(L"sub"), NULL));
	find = FindFirstFileW(path(L"sub\\*"), &data);
	CHECK(find != INVALID_HANDLE_VALUE);
	CHECK(RemoveDirectoryW(path(L"sub")));
	FindClose(find);
	CHECK(GetFileAttributesW(path(L"sub")) == INVALID_FILE_ATTRIBUTES);
}

static void test_attributes(void)
{
	FILETIME time = { 0, 0x01d00000 }, time2;
	HANDLE a, b;
	DWORD size;

	CloseHandle(create(L"attr", 0));
	CHECK(SetFileAttributesW(path(L"attr"), FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_READONLY));
	SetLastError(0);
	a = CreateFileW(path(L"attr"), GENERIC_WRITE, 7, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(a == INVALID_HANDLE_VALUE && GetLastError() == ERROR_ACCESS_DENIED);
	a = CreateFileW(path(L"attr"), FILE_WRITE_ATTRIBUTES, 7, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(a != INVALID_HANDLE_VALUE);
	/* changing the time leaves the attributes alone */
	CHECK(SetFileTime(a, NULL, NULL, &time));
	CloseHandle(a);
	CHECK((GetFileAttributesW(path(L"attr")) & 0x27) == 3 ||
	      (GetFileAttributesW(path(L"attr")) & 0x27) == 0x23, "%lx", GetFileAttributesW(path(L"attr")));
	a = CreateFileW(path(L"attr"), GENERIC_READ, 7, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(GetFileTime(a, NULL, NULL, &time2) && !CompareFileTime(&time, &time2));
	CloseHandle(a);
	CHECK(SetFileAttributesW(path(L"attr"), FILE_ATTRIBUTE_NORMAL));

	/* handles know the new name after a rename through another one */
	a = create(L"attr", 0);
	b = create(L"attr", 0);
	{
		WCHAR name[MAX_PATH * 2];
		struct { FILE_RENAME_INFO info; WCHAR more[MAX_PATH]; } rename = {0};

		wcscpy(rename.info.FileName, path(L"attr2"));
		rename.info.FileNameLength = wcslen(rename.info.FileName) * sizeof(WCHAR);
		CHECK(SetFileInformationByHandle(a, FileRenameInfo, &rename, sizeof(rename)));
		size = GetFinalPathNameByHandleW(b, name, ARRAYSIZE(name), 0);
		CHECK(size && size < ARRAYSIZE(name) && !wcscmp(wcsrchr(name, '\\'), L"\\attr2"), "%ls", name);
	}
	CloseHandle(a);
	CloseHandle(b);
	CHECK(DeleteFileW(path(L"attr2")));
}

/* files with holes */
static void test_sparse(void)
{
	FILE_ALLOCATED_RANGE_BUFFER query, ranges[4];
	FILE_ZERO_DATA_INFORMATION zero;
	static char buffer[0x10000];
	LARGE_INTEGER size, pos;
	DWORD flags = 0, count, i, sum = 0;
	WCHAR root[4] = { dir[0], ':', '\\', 0 };
	HANDLE file;
	BOOL ret;

	CHECK(GetVolumeInformationW(root, NULL, 0, NULL, NULL, &flags, NULL, 0), "error %lu", GetLastError());
	CHECK(flags & FILE_SUPPORTS_SPARSE_FILES, "no sparse files: %#lx", flags);
	CHECK(flags & FILE_SUPPORTS_REPARSE_POINTS, "no links: %#lx", flags);
	CHECK(flags & FILE_UNICODE_ON_DISK, "no Unicode: %#lx", flags);

	file = create(L"sparse.bin", FILE_FLAG_DELETE_ON_CLOSE);
	CHECK(file != INVALID_HANDLE_VALUE, "error %lu", GetLastError());
	CHECK(DeviceIoControl(file, FSCTL_SET_SPARSE, NULL, 0, NULL, 0, &count, NULL), "error %lu", GetLastError());

	/* an empty file has no ranges */
	query.FileOffset.QuadPart = 0;
	query.Length.QuadPart = 0x1000000;
	count = 0xdead;
	ret = DeviceIoControl(file, FSCTL_QUERY_ALLOCATED_RANGES, &query, sizeof(query), ranges, sizeof(ranges), &count, NULL);
	CHECK(ret && !count, "ret %d error %lu, %lu bytes", ret, GetLastError(), count);

	/* two parts with data: 0-64K and 1M-1M+64K, the file ends at 4 MB */
	memset(buffer, 0x55, sizeof(buffer));
	WriteFile(file, buffer, sizeof(buffer), &count, NULL);
	pos.QuadPart = 0x100000;
	SetFilePointerEx(file, pos, NULL, FILE_BEGIN);
	WriteFile(file, buffer, sizeof(buffer), &count, NULL);
	size.QuadPart = 0x400000;
	SetFilePointerEx(file, size, NULL, FILE_BEGIN);
	CHECK(SetEndOfFile(file), "error %lu", GetLastError());

	pos.QuadPart = 0x1234;
	SetFilePointerEx(file, pos, NULL, FILE_BEGIN);
	ret = DeviceIoControl(file, FSCTL_QUERY_ALLOCATED_RANGES, &query, sizeof(query), ranges, sizeof(ranges), &count, NULL);
	CHECK(ret, "error %lu", GetLastError());
	CHECK(count == 2 * sizeof(*ranges), "%lu bytes", count);
	CHECK(!ranges[0].FileOffset.QuadPart && ranges[0].Length.QuadPart == 0x10000, "range %#llx + %#llx",
	      ranges[0].FileOffset.QuadPart, ranges[0].Length.QuadPart);
	CHECK(ranges[1].FileOffset.QuadPart == 0x100000 && ranges[1].Length.QuadPart == 0x10000, "range %#llx + %#llx",
	      ranges[1].FileOffset.QuadPart, ranges[1].Length.QuadPart);
	pos.QuadPart = 0;
	SetFilePointerEx(file, pos, &pos, FILE_CURRENT);
	CHECK(pos.QuadPart == 0x1234, "the file position moved to %#llx", pos.QuadPart);

	/* not enough room, and only a part of the file */
	SetLastError(0);
	ret = DeviceIoControl(file, FSCTL_QUERY_ALLOCATED_RANGES, &query, sizeof(query), ranges, sizeof(*ranges), &count, NULL);
	CHECK(!ret && GetLastError() == ERROR_MORE_DATA && count == sizeof(*ranges), "ret %d error %lu, %lu bytes",
	      ret, GetLastError(), count);
	query.FileOffset.QuadPart = 0x8000;
	query.Length.QuadPart = 0x10000;
	ret = DeviceIoControl(file, FSCTL_QUERY_ALLOCATED_RANGES, &query, sizeof(query), ranges, sizeof(ranges), &count, NULL);
	CHECK(ret && count == sizeof(*ranges) && ranges[0].FileOffset.QuadPart == 0x8000 &&
	      ranges[0].Length.QuadPart == 0x8000, "ret %d error %lu, %lu bytes, range %#llx + %#llx", ret, GetLastError(),
	      count, ranges[0].FileOffset.QuadPart, ranges[0].Length.QuadPart);
	query.FileOffset.QuadPart = -1;
	SetLastError(0);
	ret = DeviceIoControl(file, FSCTL_QUERY_ALLOCATED_RANGES, &query, sizeof(query), ranges, sizeof(ranges), &count, NULL);
	CHECK(!ret && GetLastError() == ERROR_INVALID_PARAMETER, "ret %d error %lu", ret, GetLastError());

	/* zeros in the middle of the data, and beyond the end of the file */
	zero.FileOffset.QuadPart = 0x101000;
	zero.BeyondFinalZero.QuadPart = 0x10f000;
	CHECK(DeviceIoControl(file, FSCTL_SET_ZERO_DATA, &zero, sizeof(zero), NULL, 0, &count, NULL), "error %lu", GetLastError());
	pos.QuadPart = 0x100000;
	SetFilePointerEx(file, pos, NULL, FILE_BEGIN);
	CHECK(ReadFile(file, buffer, sizeof(buffer), &count, NULL) && count == sizeof(buffer), "error %lu", GetLastError());
	for (i = 0; i < sizeof(buffer); i++)
		sum += buffer[i];
	CHECK(sum == 0x2000 * 0x55 && !buffer[0x1000] && !buffer[0xefff] && buffer[0xfff] == 0x55 && buffer[0xf000] == 0x55,
	      "sum %#lx", sum);
	zero.FileOffset.QuadPart = 0x3f0000;
	zero.BeyondFinalZero.QuadPart = 0x500000;
	CHECK(DeviceIoControl(file, FSCTL_SET_ZERO_DATA, &zero, sizeof(zero), NULL, 0, &count, NULL), "error %lu", GetLastError());
	CHECK(GetFileSizeEx(file, &size) && size.QuadPart == 0x400000, "the size changed to %#llx", size.QuadPart);
	zero.BeyondFinalZero.QuadPart = 0;
	SetLastError(0);
	ret = DeviceIoControl(file, FSCTL_SET_ZERO_DATA, &zero, sizeof(zero), NULL, 0, &count, NULL);
	CHECK(!ret && GetLastError() == ERROR_INVALID_PARAMETER, "ret %d error %lu", ret, GetLastError());
	CloseHandle(file);
}

static BOOL write_text(const WCHAR *name, const char *text)
{
	HANDLE file = CreateFileW(path(name), GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, 0, NULL);
	DWORD size;
	BOOL ret = WriteFile(file, text, lstrlenA(text), &size, NULL);

	CloseHandle(file);
	return ret;
}

static DWORD run_child(const WCHAR *args)
{
	HANDLE process = start_child(args);
	DWORD ret = ~0u;

	WaitForSingleObject(process, 30000);
	GetExitCodeProcess(process, &ret);
	CloseHandle(process);
	return ret;
}

/* The serial number and the label of the volume that a file is on, however often somebody asks: they have to be
 * right after another process has changed them. */
static void test_volume_changes(void)
{
	WCHAR label[64], expect[64], args[MAX_PATH * 2], letter;
	BY_HANDLE_FILE_INFORMATION info;
	DWORD serial, old_serial, i;
	char text[64];
	HANDLE file;

	for (letter = 'Y'; letter > 'D' && (GetLogicalDrives() & (1 << (letter - 'A'))); letter--)
		;
	CHECK(CreateDirectoryW(path(L"volume"), NULL));
	CHECK(write_text(L"volume\\.windows-serial", "12345678\n"));
	file = create(L"volume\\file", FILE_FLAG_DELETE_ON_CLOSE);
	for (i = 0; i < 3; i++)
		CHECK(GetFileInformationByHandle(file, &info));
	old_serial = info.dwVolumeSerialNumber;
	CHECK(old_serial != 0x12345678);

	swprintf(args, ARRAYSIZE(args), L"drive %lc \"%ls\"", letter, path(L"volume"));
	if (run_child(args)) {
		printf("can't make drives of directories, not checked\n");
		goto done;
	}
	if (GetFileInformationByHandle(file, &info) && info.dwVolumeSerialNumber == old_serial) {
		Sleep(1100);
		if (GetFileInformationByHandle(file, &info) && info.dwVolumeSerialNumber == old_serial) {
			/* on overlayfs files have other device numbers than their directories */
			printf("the drive of a file isn't found on this file system, not checked\n");
			define_drive(letter, NULL);
			goto done;
		}
		CHECK(0, "the new drive is found late");
	}
	for (i = 0; i < 3; i++) {
		CHECK(GetFileInformationByHandle(file, &info));
		CHECK(info.dwVolumeSerialNumber == 0x12345678, "%lx", info.dwVolumeSerialNumber);
		CHECK(GetVolumeInformationByHandleW(file, label, ARRAYSIZE(label), NULL, NULL, NULL, NULL, 0));
		CHECK(!label[0], "%ls", label);
	}

	/* the label is a file, too */
	for (i = 0; i < 40; i++) {
		sprintf(text, "label %lu\n", i / 2 % 10);
		swprintf(expect, ARRAYSIZE(expect), L"label %lu", i / 2 % 10);
		if (i == 30)	/* old enough to be remembered */
			Sleep(1500);
		if (!(i % 2))
			CHECK(write_text(L"volume\\.windows-label", text));
		CHECK(GetVolumeInformationByHandleW(file, label, ARRAYSIZE(label), &serial, NULL, NULL, NULL, 0));
		CHECK(!lstrcmpW(label, expect) && serial == 0x12345678, "%lu: %ls %lx", i, label, serial);
	}
	Sleep(1500);
	for (i = 0; i < 3; i++) {
		CHECK(GetVolumeInformationByHandleW(file, label, ARRAYSIZE(label), NULL, NULL, NULL, NULL, 0));
		CHECK(!lstrcmpW(label, expect), "%ls", label);
	}
	swprintf(args, ARRAYSIZE(args), L"label %lc other", letter);
	CHECK(!run_child(args));
	CHECK(GetVolumeInformationByHandleW(file, label, ARRAYSIZE(label), NULL, NULL, NULL, NULL, 0));
	CHECK(!lstrcmpW(label, L"other"), "%ls", label);
	CHECK(DeleteFileW(path(L"volume\\.windows-label")));
	CHECK(GetVolumeInformationByHandleW(file, label, ARRAYSIZE(label), NULL, NULL, NULL, NULL, 0));
	CHECK(!label[0], "%ls", label);

	/* another volume with the same letter */
	CHECK(write_text(L"volume\\.windows-serial", "87654321\n"));
	swprintf(args, ARRAYSIZE(args), L"drive %lc", letter);
	CHECK(!run_child(args));
	CHECK(GetFileInformationByHandle(file, &info));
	CHECK(info.dwVolumeSerialNumber == old_serial, "%lx %lx", info.dwVolumeSerialNumber, old_serial);
	swprintf(args, ARRAYSIZE(args), L"drive %lc \"%ls\"", letter, path(L"volume"));
	CHECK(!run_child(args));
	CHECK(GetFileInformationByHandle(file, &info));
	CHECK(info.dwVolumeSerialNumber == 0x87654321, "%lx", info.dwVolumeSerialNumber);
	CHECK(define_drive(letter, NULL));
	CHECK(GetFileInformationByHandle(file, &info));
	CHECK(info.dwVolumeSerialNumber == old_serial, "%lx %lx", info.dwVolumeSerialNumber, old_serial);
done:
	CloseHandle(file);
	CHECK(DeleteFileW(path(L"volume\\.windows-serial")));
	CHECK(RemoveDirectoryW(path(L"volume")));
}

/* Information about files that nobody has to open: what newer versions of Python and Node ask for with each stat().
 * It has to be the same as that of an open file. */
static void test_information_by_name(void)
{
	struct stat_basic {
		LARGE_INTEGER id, creation, access, write, change, allocation, size;
		ULONG attributes, tag, links, device_type, characteristics, reserved;
		LARGE_INTEGER serial;
		BYTE id128[16];
	} info, info2;
	struct {
		LARGE_INTEGER id, creation, access, write, change, allocation, size;
		ULONG attributes, tag, links, access_mask;
	} stat;
	BOOL (WINAPI *get_info)(const WCHAR *, int, void *, ULONG) =
		(void *)GetProcAddress(LoadLibraryW(L"api-ms-win-core-file-l2-1-4"), "GetFileInformationByName");
	NTSTATUS (NTAPI *query)(OBJECT_ATTRIBUTES *, IO_STATUS_BLOCK *, void *, ULONG, int) =
		(void *)GetProcAddress(GetModuleHandleW(L"ntdll"), "NtQueryInformationByName");
	WCHAR name[MAX_PATH], windows[MAX_PATH], root[4] = { dir[0], ':', '\\', 0 };
	OBJECT_ATTRIBUTES attr = { .Length = sizeof(attr), .Attributes = OBJ_CASE_INSENSITIVE };
	const WCHAR *names[8];
	BY_HANDLE_FILE_INFORMATION by_handle;
	FILE_ID_INFO id;
	FILE_BASIC_INFO basic;
	UNICODE_STRING str;
	IO_STATUS_BLOCK io;
	NTSTATUS status;
	HANDLE file;
	DWORD size, i, count = 0;

	if (!get_info || !query) {
		printf("no GetFileInformationByName, not checked\n");
		return;
	}
	CHECK(CreateDirectoryW(path(L"by name"), NULL));
	file = create(L"by name\\file.txt", 0);
	CHECK(WriteFile(file, "12345", 5, &size, NULL));
	CloseHandle(file);
	CHECK(CreateHardLinkW(path(L"by name\\link.txt"), path(L"by name\\file.txt"), NULL));
	CHECK(SetFileAttributesW(path(L"by name\\link.txt"), FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_HIDDEN));
	GetWindowsDirectoryW(windows, MAX_PATH);
	names[count++] = path(L"by name");
	names[count++] = path(L"by name\\file.txt");
	names[count++] = L"file.TXT";
	names[count++] = self;
	names[count++] = windows;
	names[count++] = root;
	CHECK(SetCurrentDirectoryW(names[0]));
	/* only with the right to make them */
	if (CreateSymbolicLinkW(L"symlink", windows, SYMBOLIC_LINK_FLAG_DIRECTORY))
		names[count++] = L"symlink";

	for (i = 0; i < count; i++) {
		memset(&info, 0xcc, sizeof(info));
		SetLastError(0xdead);
		CHECK(get_info(names[i], 3, &info, sizeof(info)), "%ls", names[i]);
		CHECK(!info.reserved);
		CHECK(info.device_type == FILE_DEVICE_DISK, "%lx", info.device_type);

		file = CreateFileW(names[i], FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
				   NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
		CHECK(file != INVALID_HANDLE_VALUE, "%ls", names[i]);
		CHECK(GetFileInformationByHandle(file, &by_handle));
		CHECK(GetFileInformationByHandleEx(file, FileBasicInfo, &basic, sizeof(basic)));
		CHECK(GetFileInformationByHandleEx(file, FileIdInfo, &id, sizeof(id)));
		CHECK(info.attributes == by_handle.dwFileAttributes, "%ls %lx %lx", names[i], info.attributes, by_handle.dwFileAttributes);
		CHECK(info.size.LowPart == by_handle.nFileSizeLow, "%ls %lx %lx", names[i], info.size.LowPart, by_handle.nFileSizeLow);
		CHECK(info.links == by_handle.nNumberOfLinks, "%ls %lu %lu", names[i], info.links, by_handle.nNumberOfLinks);
		CHECK(info.id.LowPart == by_handle.nFileIndexLow && info.id.HighPart == by_handle.nFileIndexHigh, "%ls", names[i]);
		CHECK(info.serial.LowPart == by_handle.dwVolumeSerialNumber, "%ls %llx %lx", names[i], info.serial.QuadPart,
		      by_handle.dwVolumeSerialNumber);
		CHECK(info.serial.QuadPart == id.VolumeSerialNumber, "%ls %llx %llx", names[i], info.serial.QuadPart, id.VolumeSerialNumber);
		CHECK(!memcmp(info.id128, &id.FileId, sizeof(info.id128)), "%ls", names[i]);
		CHECK(info.creation.QuadPart == basic.CreationTime.QuadPart, "%ls", names[i]);
		CHECK(info.write.QuadPart == basic.LastWriteTime.QuadPart, "%ls", names[i]);
		CHECK(info.change.QuadPart == basic.ChangeTime.QuadPart, "%ls", names[i]);
		CloseHandle(file);

		memset(&stat, 0xcc, sizeof(stat));
		CHECK(get_info(names[i], 0, &stat, sizeof(stat)), "%ls", names[i]);
		CHECK(!memcmp(&stat.creation, &info.creation, offsetof(struct stat_basic, device_type) - sizeof(info.id)) ||
		      stat.access.QuadPart != info.access.QuadPart, "%ls", names[i]);
	}
	CHECK(get_info(L"link.txt", 3, &info, sizeof(info)));
	CHECK((info.attributes & (FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_HIDDEN)) == (FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_HIDDEN) &&
	      info.links == 2 && info.size.QuadPart == 5, "%lx %lu", info.attributes, info.links);
	if (count > 6 && !lstrcmpW(names[count - 1], L"symlink")) {
		CHECK(get_info(L"symlink", 3, &info, sizeof(info)));
		CHECK((info.attributes & FILE_ATTRIBUTE_REPARSE_POINT) && info.tag == IO_REPARSE_TAG_SYMLINK, "%lx %lx",
		      info.attributes, info.tag);
	}

	/* a file that others may not open; links have the same attributes */
	CHECK(SetFileAttributesW(L"link.txt", FILE_ATTRIBUTE_NORMAL));
	file = CreateFileW(L"file.txt", GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
	CHECK(file != INVALID_HANDLE_VALUE);
	CHECK(get_info(L"file.txt", 3, &info2, sizeof(info2)));
	CHECK(WriteFile(file, "1234567", 7, &size, NULL));
	CHECK(get_info(L"file.txt", 3, &info2, sizeof(info2)) && info2.size.QuadPart == 7);
	CloseHandle(file);

	/* errors */
	SetLastError(0);
	CHECK(!get_info(L"missing", 3, &info, sizeof(info)) && GetLastError() == ERROR_FILE_NOT_FOUND);
	SetLastError(0);
	CHECK(!get_info(L"missing\\file", 3, &info, sizeof(info)) && GetLastError() == ERROR_PATH_NOT_FOUND);
	SetLastError(0);
	CHECK(!get_info(L"file.txt", 3, &info, sizeof(info) - 1) && GetLastError() == ERROR_BAD_LENGTH);
	SetLastError(0);
	CHECK(!get_info(L"file.txt", 4, &info, sizeof(info)) && GetLastError() == ERROR_INVALID_PARAMETER);
	swprintf(name, MAX_PATH, L"\\??\\%ls", path(L"by name\\file.txt"));
	str.Buffer = name;
	str.Length = lstrlenW(name) * sizeof(WCHAR);
	str.MaximumLength = str.Length + sizeof(WCHAR);
	attr.ObjectName = &str;
	memset(&io, 0xcc, sizeof(io));
	status = query(&attr, &io, &info, sizeof(info) + 10, 77);
	CHECK(!status && !io.Status && io.Information == sizeof(info), "%lx %lx %lu", status, io.Status, (long)io.Information);
	status = query(&attr, &io, &info, sizeof(info), 4);
	CHECK(status == STATUS_INVALID_PARAMETER, "%lx", status);
	status = query(&attr, &io, &info, sizeof(info) - 1, 77);
	CHECK(status == STATUS_INFO_LENGTH_MISMATCH, "%lx", status);

	SetCurrentDirectoryW(root);
	RemoveDirectoryW(path(L"by name\\symlink"));
	CHECK(DeleteFileW(path(L"by name\\link.txt")));
	CHECK(DeleteFileW(path(L"by name\\file.txt")));
	CHECK(RemoveDirectoryW(path(L"by name")));
}

/* every name of a file (hard link) can be deleted and renamed on its own, whatever is open by another one */
static void test_links(void)
{
	FILE_DISPOSITION_INFO info = { TRUE };
	BY_HANDLE_FILE_INFORMATION data;
	HANDLE file, link, other;
	WCHAR name[MAX_PATH];

	CHECK(CreateDirectoryW(path(L"links"), NULL));
	file = create(L"links\\one", 0);
	CHECK(CreateHardLinkW(path(L"links\\two"), path(L"links\\one"), NULL));
	CHECK(CreateHardLinkW(path(L"links\\three"), path(L"links\\one"), NULL));

	/* the last handle for this name, but not for the file */
	link = create(L"links\\two", 0);
	CHECK(SetFileInformationByHandle(link, FileDispositionInfo, &info, sizeof(info)));
	CloseHandle(link);
	CHECK(GetFileAttributesW(path(L"links\\two")) == INVALID_FILE_ATTRIBUTES && GetLastError() == ERROR_FILE_NOT_FOUND);
	link = create(L"links\\three", FILE_FLAG_DELETE_ON_CLOSE);
	other = create(L"links\\three", 0);
	CHECK(other != INVALID_HANDLE_VALUE);  /* deleted when it's closed, and not before */
	CloseHandle(link);
	SetLastError(0);
	CHECK(create(L"links\\three", 0) == INVALID_HANDLE_VALUE && GetLastError() == ERROR_ACCESS_DENIED);
	CloseHandle(other);
	CHECK(GetFileAttributesW(path(L"links\\three")) == INVALID_FILE_ATTRIBUTES);
	CHECK(GetFileInformationByHandle(file, &data) && data.nNumberOfLinks == 1);

	/* nobody can open a file whose deletion has been requested, until that is taken back */
	CHECK(SetFileInformationByHandle(file, FileDispositionInfo, &info, sizeof(info)));
	SetLastError(0);
	CHECK(create(L"links\\one", 0) == INVALID_HANDLE_VALUE && GetLastError() == ERROR_ACCESS_DENIED);
	info.DeleteFile = FALSE;
	CHECK(SetFileInformationByHandle(file, FileDispositionInfo, &info, sizeof(info)));
	CloseHandle(file);

	/* one name takes the place of another one */
	CHECK(CreateHardLinkW(path(L"links\\two"), path(L"links\\one"), NULL));
	SetLastError(0);
	CHECK(!MoveFileExW(path(L"links\\one"), path(L"links\\two"), 0) && GetLastError() == ERROR_ALREADY_EXISTS);
	file = create(L"links\\two", 0);
	SetLastError(0);
	CHECK(!MoveFileExW(path(L"links\\one"), path(L"links\\two"), MOVEFILE_REPLACE_EXISTING) &&
	      GetLastError() == ERROR_ACCESS_DENIED);
	CloseHandle(file);
	file = create(L"links\\one", 0);
	CHECK(MoveFileExW(path(L"links\\one"), path(L"links\\two"), MOVEFILE_REPLACE_EXISTING));
	CHECK(GetFinalPathNameByHandleW(file, name, MAX_PATH, 0) && !lstrcmpW(wcsrchr(name, '\\'), L"\\two"));
	CHECK(GetFileInformationByHandle(file, &data) && data.nNumberOfLinks == 1);
	CloseHandle(file);
	CHECK(GetFileAttributesW(path(L"links\\one")) == INVALID_FILE_ATTRIBUTES);

	/* only the case changes */
	CHECK(CreateHardLinkW(path(L"other name"), path(L"links\\two"), NULL));
	CHECK(MoveFileExW(path(L"links\\two"), path(L"links\\TWO"), 0));
	CHECK(GetFileAttributesW(path(L"links\\two")) != INVALID_FILE_ATTRIBUTES);
	CHECK(DeleteFileW(path(L"other name")) && DeleteFileW(path(L"links\\two")));
	CHECK(RemoveDirectoryW(path(L"links")));
}

/* Names are found whatever their case is.  That must stay right however often somebody looked for a name before,
 * when another process creates, renames or deletes files. */
static void test_names_in_directory(void)
{
	WCHAR name[MAX_PATH], other[MAX_PATH], args[MAX_PATH * 2];
	WIN32_FIND_DATAW data;
	HANDLE file, find;
	int i, round;

	CHECK(CreateDirectoryW(path(L"names"), NULL));
	for (i = 0; i < 50; i++) {
		swprintf(name, MAX_PATH, L"names\\Some long name %02d.txt", i);
		CloseHandle(create(name, 0));
	}
	for (round = 0; round < 3; round++) {
		/* not a directory that changes all the time */
		if (round)
			Sleep(4500);
		for (i = 0; i < 4; i++) {
			SetLastError(0);
			CHECK(GetFileAttributesW(path(L"names\\missing.txt")) == INVALID_FILE_ATTRIBUTES &&
			      GetLastError() == ERROR_FILE_NOT_FOUND);
			SetLastError(0);
			CHECK(GetFileAttributesW(path(L"names\\missing\\file")) == INVALID_FILE_ATTRIBUTES &&
			      GetLastError() == ERROR_PATH_NOT_FOUND);
			CHECK(GetFileAttributesW(path(L"NAMES\\SOME LONG NAME 07.TXT")) != INVALID_FILE_ATTRIBUTES);
			CHECK(GetShortPathNameW(path(L"names\\Some long name 08.txt"), other, MAX_PATH));
			CHECK(GetFileAttributesW(other) != INVALID_FILE_ATTRIBUTES, "%ls", other);
			CharLowerW(other);
			CHECK(GetFileAttributesW(other) != INVALID_FILE_ATTRIBUTES, "%ls", other);
		}
		swprintf(args, ARRAYSIZE(args), L"move \"%ls\" \"%ls\"", path(L"names\\Some long name 09.txt"),
			 path(L"names\\Missing.txt"));
		CHECK(!run_child(args));
		CHECK(GetFileAttributesW(path(L"names\\missing.txt")) != INVALID_FILE_ATTRIBUTES);
		CHECK(GetFileAttributesW(path(L"names\\SOME LONG NAME 09.TXT")) == INVALID_FILE_ATTRIBUTES);
		find = FindFirstFileW(path(L"names\\MISSING.TXT"), &data);
		CHECK(find != INVALID_HANDLE_VALUE && !wcscmp(data.cFileName, L"Missing.txt"), "%ls", data.cFileName);
		FindClose(find);
		swprintf(args, ARRAYSIZE(args), L"move \"%ls\" \"%ls\"", path(L"names\\Missing.txt"),
			 path(L"names\\Some long name 09.txt"));
		CHECK(!run_child(args));
		CHECK(GetFileAttributesW(path(L"names\\MISSING.txt")) == INVALID_FILE_ATTRIBUTES);
		CHECK(GetFileAttributesW(path(L"names\\SOME LONG NAME 09.TXT")) != INVALID_FILE_ATTRIBUTES);
	}
	for (i = 0; i < 200; i++) {
		CHECK(GetFileAttributesW(path(L"names\\NEW.TXT")) == INVALID_FILE_ATTRIBUTES, "%d", i);
		file = CreateFileW(path(i & 1 ? L"names\\new.txt" : L"names\\New.txt"), GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
		CHECK(file != INVALID_HANDLE_VALUE, "%d", i);
		CloseHandle(file);
		CHECK(GetFileAttributesW(path(L"names\\NEW.TXT")) != INVALID_FILE_ATTRIBUTES, "%d", i);
		CHECK(DeleteFileW(path(L"names\\NEW.txt")), "%d", i);
	}
	for (i = 0; i < 50; i++) {
		swprintf(name, MAX_PATH, L"names\\SOME long name %02d.txt", i);
		CHECK(DeleteFileW(path(name)), "%d", i);
	}
	CHECK(RemoveDirectoryW(path(L"names")));
}

/* Linux file systems that are mounted below the directories of a drive */
static void test_mounts(void)
{
	WCHAR name[MAX_PATH], guid[MAX_PATH], volume[MAX_PATH], fs[32];
	FILE_ATTRIBUTE_TAG_INFO tag;
	WIN32_FIND_DATAW data;
	HANDLE find, file;
	DWORD serial;

	/* one with files is a directory like all others */
	if (GetFileAttributesW(L"Z:\\dev\\shm") != INVALID_FILE_ATTRIBUTES) {
		CHECK(GetFileAttributesW(L"Z:\\dev\\shm") == FILE_ATTRIBUTE_DIRECTORY, "%#lx", GetFileAttributesW(L"Z:\\dev\\shm"));
		find = FindFirstFileW(L"Z:\\dev\\shm", &data);
		CHECK(find != INVALID_HANDLE_VALUE);
		CHECK(data.dwFileAttributes == FILE_ATTRIBUTE_DIRECTORY && !data.dwReserved0, "%#lx %#lx", data.dwFileAttributes,
		      data.dwReserved0);
		FindClose(find);
		file = CreateFileW(L"Z:\\dev\\shm", 0, 7, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
				   NULL);
		CHECK(file != INVALID_HANDLE_VALUE);
		CHECK(GetFileInformationByHandleEx(file, FileAttributeTagInfo, &tag, sizeof(tag)));
		CHECK(tag.FileAttributes == FILE_ATTRIBUTE_DIRECTORY && !tag.ReparseTag, "%#lx %#lx", tag.FileAttributes, tag.ReparseTag);
		CloseHandle(file);

		/* those who ask for the volume get it, they want to know its size or its kind */
		CHECK(GetVolumePathNameW(L"Z:\\dev\\shm\\missing\\file", name, MAX_PATH));
		CHECK(!wcscmp(name, L"Z:\\dev\\shm\\"), "%ls", name);
		CHECK(GetVolumePathNameW(L"Z:\\dev\\shm", name, MAX_PATH));
		CHECK(!wcscmp(name, L"Z:\\dev\\shm\\"), "%ls", name);
		CHECK(GetVolumeInformationW(name, volume, MAX_PATH, &serial, NULL, NULL, fs, 32));
		CHECK(!GetVolumeNameForVolumeMountPointW(name, guid, MAX_PATH) && GetLastError() == ERROR_NOT_A_REPARSE_POINT);
		CHECK(!GetVolumeInformationW(L"Z:\\usr\\bin\\", volume, MAX_PATH, &serial, NULL, NULL, fs, 32) &&
		      GetLastError() == ERROR_DIR_NOT_ROOT);
	}
	CHECK(GetVolumePathNameW(self, name, MAX_PATH));
	CHECK(GetVolumePathNameW(L"C:\\windows\\system32", name, MAX_PATH));
	CHECK(!wcscmp(name, L"C:\\"), "%ls", name);

	/* those of the system are something that isn't looked through */
	if (GetFileAttributesW(L"Z:\\proc\\cpuinfo") != INVALID_FILE_ATTRIBUTES) {
		find = FindFirstFileW(L"Z:\\proc", &data);
		CHECK(find != INVALID_HANDLE_VALUE);
		CHECK((data.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) && data.dwReserved0 == IO_REPARSE_TAG_MOUNT_POINT,
		      "%#lx %#lx", data.dwFileAttributes, data.dwReserved0);
		FindClose(find);
	}
}

int wmain(int argc, WCHAR **argv)
{
	WCHAR temp[MAX_PATH];

	if (argc > 1)
		return child(argc, argv);
	GetModuleFileNameW(NULL, self, MAX_PATH);
	GetTempPathW(MAX_PATH, temp);
	GetLongPathNameW(temp, temp, MAX_PATH);
	swprintf(dir, MAX_PATH, L"%lslsw files %lu", temp, GetCurrentProcessId());
	CHECK(CreateDirectoryW(dir, NULL));
	RUN(test_lock_waits);
	RUN(test_volume_names);
	RUN(test_object_names);
	RUN(test_find);
	RUN(test_attributes);
	RUN(test_sparse);
	RUN(test_volume_changes);
	RUN(test_information_by_name);
	RUN(test_links);
	RUN(test_names_in_directory);
	RUN(test_mounts);
	CHECK(RemoveDirectoryW(dir));
	return finish("files");
}
