// SPDX-License-Identifier: LGPL-2.1-or-later
/*
 * lsw - run Windows programs and DLLs
 *
 * lsw.ko starts this for every PE file that is executed, as
 *
 *	lsw --exe path args...
 *	lsw --dll path args...
 *
 * and people can call it directly as "lsw program.exe args...".  It picks the
 * prefix, sets up the environment and replaces itself with the Wine loader, so
 * no process is left in between.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <langinfo.h>
#include <limits.h>
#include <locale.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

#include "../include/uapi/lsw.h"
#include "lsw.h"

#ifndef LSW_VERSION
#define LSW_VERSION "unknown"
#endif
#ifndef LSW_ROOT
#define LSW_ROOT "/opt/lsw"
#endif

#define MACHINE_I386	0x014c
#define MACHINE_AMD64	0x8664
#define DLL_CHARACTERISTIC 0x2000

static const char *root;

static void __attribute__((noreturn, format(printf, 1, 2))) die(const char *fmt, ...)
{
	va_list ap;

	fputs("lsw: ", stderr);
	va_start(ap, fmt);
	vfprintf(stderr, fmt, ap);
	va_end(ap);
	fputc('\n', stderr);
	exit(126);
}

char *format(const char *fmt, ...)
{
	va_list ap;
	char *s;

	va_start(ap, fmt);
	if (vasprintf(&s, fmt, ap) < 0)
		die("out of memory");
	va_end(ap);
	return s;
}

void make_dirs(const char *path)
{
	char *copy = format("%s", path), *p;

	for (p = copy + 1; *p; p++) {
		if (*p != '/')
			continue;
		*p = 0;
		mkdir(copy, 0777);
		*p = '/';
	}
	if (mkdir(copy, 0700) && errno != EEXIST)
		die("cannot create %s: %s", copy, strerror(errno));
	free(copy);
}

const char *lsw_root(void)
{
	return root;
}

const char *prefix_path(void)
{
	const char *p;

	if ((p = getenv("LSW_PREFIX")) && *p)
		return p;
	if ((p = getenv("WINEPREFIX")) && *p)
		return p;
	if ((p = getenv("XDG_DATA_HOME")) && *p == '/')
		return format("%s/lsw/prefix", p);
	if ((p = getenv("HOME")) && *p == '/')
		return format("%s/.local/share/lsw/prefix", p);
	die("neither LSW_PREFIX nor HOME is set");
}

/* Put @dir first in the search path @var. */
static void prepend_path(const char *var, const char *dir, const char *fallback)
{
	const char *old = getenv(var);

	if (!old || !*old)
		old = fallback;
	setenv(var, old ? format("%s:%s", dir, old) : dir, 1);
}

/*
 * In the C locale, which is what services and cron jobs get, Wine would think
 * that file names can only be ASCII.
 */
static void fix_locale(void)
{
	const char *all = getenv("LC_ALL");

	if (!setlocale(LC_CTYPE, "") || strcmp(nl_langinfo(CODESET), "ANSI_X3.4-1968"))
		return;
	if (!setlocale(LC_CTYPE, "C.UTF-8"))
		return;
	if (all && *all) {
		setenv("LANG", all, 1);
		unsetenv("LC_ALL");
	}
	setenv("LC_CTYPE", "C.UTF-8", 1);
}

/* Which DLLs come from Wine (b) and which from the program (n), as in Proton. */
static void set_overrides(const char *nvidia)
{
	const char *user = getenv("WINEDLLOVERRIDES");
	int mono = !access(format("%s/share/wine/mono", root), F_OK);
	int gecko = !access(format("%s/share/wine/gecko", root), F_OK);

	/* what comes last wins */
	setenv("WINEDLLOVERRIDES",
	       format("%s%s%s%s;%s;%s;%s",
		      mono ? "" : "mscoree=;", gecko ? "" : "mshtml=;", nvidia,
		      /* its client for Linux, if there is one */
		      "beclient,beclient_x64=b,n",
		      /* the installer of .NET 3.5 cannot work */
		      "dotnetfx35.exe,dotnetfx35setup.exe=b",
		      /* crashes the process that hosts the drivers */
		      "winebth.sys=d",
		      user ? user : ""), 1);
}

static void setup_environment(const char *nvidia)
{
	const char *prefix = prefix_path();
	struct anticheat *ac;
	char *dir;

	make_dirs(prefix);
	setenv("WINEPREFIX", prefix, 1);
	setenv("WINELOADER", format("%s/bin/wine", root), 1);
	setenv("WINESERVER", format("%s/bin/wineserver", root), 1);
	prepend_path("PATH", format("%s/bin", root), "/usr/local/bin:/usr/bin:/bin");

	fix_locale();

	for (ac = anticheats; ac->name; ac++)
		if ((dir = find_anticheat(ac)))
			setenv(ac->variable, dir, 1);

	/* Quiet unless asked otherwise, and no offers to download anything. */
	setenv("WINEDEBUG", "-all", 0);
	setenv("DXVK_LOG_LEVEL", "none", 0);
	setenv("VKD3D_DEBUG", "none", 0);
	setenv("VKD3D_SHADER_DEBUG", "none", 0);
	set_overrides(nvidia);
}

void exec_wine(char **args)
{
	char *wine = format("%s/bin/wine", root);
	char **argv;
	int n;

	for (n = 0; args[n]; n++)
		;
	argv = calloc(n + 3, sizeof(*argv));
	if (!argv)
		die("out of memory");
	memcpy(argv + 2, args, n * sizeof(*argv));
	refresh_windows_files();
	setup_environment(setup_nvidia(prefix_path()));

	/* What bin/wine does for a program, without loading all of ntdll.so for it. */
	argv[0] = format("%s/lib/wine/x86_64-unix/wine-preloader", root);
	argv[1] = format("%s/lib/wine/x86_64-unix/wine", root);
	if (n && args[0][0] != '-' && !access(argv[1], X_OK)) {
		setenv("WINELOADERNOEXEC", "1", 1);
		execv(argv[0], argv);
		unsetenv("WINELOADERNOEXEC");
	}

	argv[1] = wine;
	execv(wine, argv + 1);
	die("cannot run %s: %s", wine, strerror(errno));
}

void exec_wineserver(const char *option)
{
	setup_environment("");
	execl(format("%s/bin/wineserver", root), "wineserver", option, (char *)NULL);
	die("cannot run wineserver: %s", strerror(errno));
}

struct pe {
	uint16_t machine;
	uint16_t characteristics;
};

/* Returns 0 if @path is not a PE file. */
static int read_pe(const char *path, struct pe *pe)
{
	unsigned char mz[64], nt[24];
	int fd = open(path, O_RDONLY | O_CLOEXEC), ok = 0;
	uint32_t off;

	if (fd < 0)
		die("cannot open %s: %s", path, strerror(errno));
	if (pread(fd, mz, sizeof(mz), 0) == sizeof(mz) && mz[0] == 'M' && mz[1] == 'Z') {
		off = mz[60] | mz[61] << 8 | mz[62] << 16 | (uint32_t)mz[63] << 24;
		if (pread(fd, nt, sizeof(nt), off) == sizeof(nt) && !memcmp(nt, "PE\0", 4)) {
			pe->machine = nt[4] | nt[5] << 8;
			pe->characteristics = nt[22] | nt[23] << 8;
			ok = 1;
		}
	}
	close(fd);
	return ok;
}

/* The Windows name of a file, by way of the Z: drive. */
static char *dos_path(const char *path)
{
	char real[PATH_MAX], *dos, *p;

	if (!realpath(path, real))
		die("%s: %s", path, strerror(errno));
	dos = format("Z:%s", real);
	for (p = dos; *p; p++)
		if (*p == '/')
			*p = '\\';
	return dos;
}

/*
 * A DLL runs through rundll32 of the same bitness.  The entry point is the
 * first argument, a name or #ordinal.
 */
static void __attribute__((noreturn)) run_dll(const char *path, char **args)
{
	static const char *const rundll[] = {
		"C:\\windows\\system32\\rundll32.exe",
		"C:\\windows\\syswow64\\rundll32.exe",
	};
	struct pe pe;
	char **argv;
	int n;

	if (!read_pe(path, &pe))
		die("%s is not a Windows DLL", path);
	if (pe.machine != MACHINE_I386 && pe.machine != MACHINE_AMD64)
		die("%s is for an unsupported processor", path);
	if (!args[0])
		die("usage: %s entry-point [arguments]", path);

	for (n = 0; args[n]; n++)
		;
	argv = calloc(n + 2, sizeof(*argv));
	if (!argv)
		die("out of memory");
	argv[0] = (char *)rundll[pe.machine == MACHINE_I386];
	argv[1] = format("%s,%s", dos_path(path), args[0]);
	memcpy(argv + 2, args + 1, (n - 1) * sizeof(*argv));
	exec_wine(argv);
}

static int module_param(const char *name, char *buf, size_t size)
{
	int fd = open(format("/sys/module/lsw/parameters/%s", name), O_RDONLY | O_CLOEXEC);
	ssize_t n;

	if (fd < 0)
		return 0;
	n = read(fd, buf, size - 1);
	close(fd);
	if (n <= 0)
		return 0;
	buf[n] = 0;
	buf[strcspn(buf, "\n")] = 0;
	return 1;
}

/* Windows' network drivers need lsw-net to be allowed to make interfaces */
static int net_admin(void)
{
	const char *path = format("%s/bin/lsw-net", root);

	return !access(path, X_OK) && (!geteuid() || getxattr(path, "security.capability", NULL, 0) > 0);
}

static int status(void)
{
	struct lsw_version_args args = { 0 };
	struct anticheat *ac;
	struct stat st;
	char buf[PATH_MAX], *dir;
	int fd, ok = 1;

	printf("lsw %s\n", LSW_VERSION);
	printf("wine:     %s/bin/wine%s\n", root,
	       access(format("%s/bin/wine", root), X_OK) ? " (missing)" : "");
	printf("d3d:      %s\n", access(format("%s/lib/wine/dxvk", root), F_OK) ?
	       "wined3d (DXVK is not installed)" : "DXVK, vkd3d-proton");
	printf("prefix:   %s%s\n", prefix_path(),
	       stat(format("%s/drive_c", prefix_path()), &st) ? " (will be created)" : "");
	if ((dir = windows_files_summary()))
		printf("windows:  %s\n", dir);
	if ((dir = nvidia_summary()))
		printf("nvidia:   %s\n", dir);
	/* see lsw-net.c */
	printf("network:  drivers can%s add adapters%s\n", net_admin() ? "" : "not",
	       net_admin() ? "" : " (see README.md)");
	for (ac = anticheats; ac->name; ac++) {
		dir = find_anticheat(ac);
		printf("%-9s %s\n", ac == anticheats ? "games:" : "",
		       dir ? format("%s runtime in %s", ac->name, dir) :
		       format("no %s runtime (steam://install/%u)", ac->name, ac->steam_app));
	}
	dir = find_proton();
	printf("%-9s %s\n", "", dir ? format("bridge to Steam of %s", dir) :
	       "no Proton, whose bridge to Steam is needed (steam://install/1493710)");
	fd = open("/dev/lsw", O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		printf("module:   no /dev/lsw: %s\n", strerror(errno));
		printf("          programs run anyway, with ntsync or wineserver instead\n");
		return 1;
	}
	if (ioctl(fd, LSW_IOC_VERSION, &args)) {
		printf("module:   /dev/lsw does not answer: %s\n", strerror(errno));
		return 1;
	}
	printf("module:   abi %u%s%s%s%s%s%s\n", args.abi,
	       args.features & LSW_FEAT_ARENA ? ", shared state" : "",
	       args.features & LSW_FEAT_PORTS ? ", completion ports" : "",
	       args.features & LSW_FEAT_SIGNAL_WAIT ? ", signal-and-wait" : "",
	       args.features & LSW_FEAT_SYSCALL ? ", raw syscalls" : "",
	       args.features & LSW_FEAT_CALLS ? ", server calls" : "",
	       args.features & LSW_FEAT_BIND ? ", bound processes" : "");
	if (args.abi != LSW_ABI_VERSION) {
		printf("          this program expects abi %u\n", LSW_ABI_VERSION);
		ok = 0;
	}
	if (module_param("loader", buf, sizeof(buf)))
		printf("exec:     .exe files are handed to %s%s\n", buf,
		       access(buf, X_OK) ? " (missing)" : "");
	if (module_param("hw", buf, sizeof(buf)))
		printf("hardware: hw=%s%s\n", buf, !strcmp(buf, "off") ?
		       ", drivers have no access" : access("/dev/lsw-hw", R_OK | W_OK) ?
		       ", but not for this user, see /dev/lsw-hw" : ", for drivers");
	close(fd);
	return !ok;
}

static void usage(FILE *out)
{
	fprintf(out,
		"usage: lsw program.exe [arguments]\n"
		"       lsw script.cmd [arguments]\n"
		"                               also .bat .vbs .js .wsf .msi .msix .lnk\n"
		"       lsw name [arguments]    a program that comes with Windows, e.g. lsw cmd\n"
		"       lsw library.dll entry-point [arguments]\n"
		"       lsw status              what is installed and in use\n"
		"       lsw wine arguments...   run Wine tools in the prefix, e.g. lsw wine winecfg\n"
		"       lsw kill                end everything running in the prefix\n"
		"       lsw steam install       let Steam run games with LSW\n"
		"       lsw windows-setup medium.iso\n"
		"                               take fonts and libraries of a Windows that you have\n"
		"\n"
		"environment:\n"
		"  LSW_PREFIX       directory with the Windows environment\n"
		"                   (default ~/.local/share/lsw/prefix)\n"
		"  LSW_DISABLE=1    do not use the kernel module\n"
		"  LSW_WINED3D=1    Direct3D through OpenGL (wined3d) instead of Vulkan\n"
		"  LSW_NVAPI=0|1    hide NVIDIA's interface for DLSS from a program, or show it\n"
		"                   although there is no such card\n");
}

static int has_extension(const char *name, const char *const *extensions)
{
	const char *extension = strrchr(name, '.');

	for (; extension && *extensions; extensions++)
		if (!strcasecmp(extension, *extensions))
			return 1;
	return 0;
}

/* packages of applications, which are opened with their installer */
static int is_package(const char *name)
{
	static const char *const extensions[] = {".msix", ".msixbundle", ".appx", ".appxbundle", ".appinstaller", NULL};

	return has_extension(name, extensions);
}

/* scripts, installers and links, which Wine opens with the right program, and gives it the arguments */
static int is_script(const char *name)
{
	static const char *const extensions[] = {".bat", ".cmd", ".msi", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".lnk", NULL};

	return has_extension(name, extensions);
}

int main(int argc, char **argv)
{
	struct pe pe;
	const char *cmd;

	root = getenv("LSW_ROOT");
	if (!root || !*root)
		root = LSW_ROOT;

	if (argc < 2) {
		usage(stderr);
		return 2;
	}
	cmd = argv[1];

	/* from the kernel, which has looked at the headers already */
	if (!strcmp(cmd, "--exe") && argc > 2)
		exec_wine(argv + 2);
	if (!strcmp(cmd, "--dll") && argc > 2)
		run_dll(argv[2], argv + 3);

	if (!strcmp(cmd, "-h") || !strcmp(cmd, "--help")) {
		usage(stdout);
		return 0;
	}
	if (!strcmp(cmd, "--version")) {
		puts("lsw " LSW_VERSION);
		return 0;
	}
	if (!strcmp(cmd, "status"))
		return status();
	if (!strcmp(cmd, "wine")) {
		if (argc < 3)
			die("what should wine run?");
		exec_wine(argv + 2);
	}
	if (!strcmp(cmd, "kill"))
		exec_wineserver("-k");
	if (!strcmp(cmd, "proton"))
		return steam_proton(argv + 2);
	if (!strcmp(cmd, "steam"))
		return steam_command(argv + 2);
	if (!strcmp(cmd, "windows-setup"))
		return windows_setup(argv + 2);
	if (cmd[0] == '-') {
		usage(stderr);
		return 2;
	}

	/* not here, but it may be one of the programs in the prefix, e.g. cmd */
	if (access(cmd, F_OK) && !strchr(cmd, '/'))
		exec_wine(argv + 1);
	if (!read_pe(cmd, &pe)) {
		if (is_package(cmd)) {
			char *start[] = {"start", "/wait", "/unix", argv[1], NULL};

			exec_wine(start);
		}
		if (is_script(cmd))
			exec_wine(argv + 1);
		die("%s is not a Windows program", cmd);
	}
	if (pe.characteristics & DLL_CHARACTERISTIC)
		run_dll(cmd, argv + 2);
	exec_wine(argv + 1);
}
