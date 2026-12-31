# How LSW works

```
   program.exe / library.dll          Direct3D 8-11 ──► DXVK ─────────┐
        │  Win32 API                  Direct3D 12 ────► vkd3d-proton ─┤► Vulkan driver
        ▼                                                             │
   Proton's Wine: kernel32, user32, ntdll ... ────────────────────────┘
        │
   ─────┼──────── lsw.ko ───────────────────────────────────────────────
        ├─ execve("program.exe")    PE images are executable files
        ├─ /dev/lsw                 events, mutexes, semaphores, waits,
        │                           completion ports; shared-memory fast path;
        │                           requests to wineserver
        └─ raw `syscall`            NT system calls made by the program itself
```

Windows programs need two things: an implementation of the Windows API, and a
kernel that behaves like NT. The first is a huge amount of work that the Wine
and Proton projects have done, and LSW uses it instead of starting over. The
second is where an ordinary Linux process has to pretend, and where Proton
spends time that Windows does not. That is what `lsw.ko` is for.

## Running `.exe` and `.dll` files (`kernel/lsw_binfmt.c`)

The module registers a binary format. When `execve()` meets a file that starts
with `MZ`, it reads the PE headers. For i386 and x86-64 programs and DLLs it
starts `/usr/bin/lsw --exe path args...` (or `--dll`), like `#!` does for
scripts. Everything else with an `MZ` header (DOS programs, EFI applications,
kernel images, drivers, ARM code) is left alone, which a `binfmt_misc` rule cannot
do.

`lsw` (`tools/lsw.c`) selects the prefix, sets up the environment and replaces
itself with Wine's loader, so no process stays in between and signals and exit
codes work. DLLs run through `rundll32` of the right bitness: `./x.dll Entry args`.

32-bit programs run in 64-bit processes through Wine's WoW64 layer. No 32-bit
Linux libraries are needed.

## Synchronization objects (`kernel/lsw_sync.c`)

`/dev/lsw` understands everything that Linux's `/dev/ntsync` does, with the same
ioctl numbers and semantics, and passes the kernel's own tests for it. It adds
the following.

**State in shared memory.** ntsync needs a system call for every operation, even
for setting an event that nobody waits for. In LSW each object has a 64-byte slot
in an area that every process of the prefix maps. As long as nobody waits, the
slot *is* the object: programs signal, reset and acquire it with one atomic
instruction. When a thread has to block, the kernel sets the `LSW_STATE_KERNEL`
bit, which takes the object over until the last waiter is gone; atomic
operations in user space then fail and use the ioctl. The bit is in the same word
as the state, so there is no window between the two.

Processes of a prefix trust each other with the state of their objects, as they
always have in Wine. The kernel does not trust it: it validates what it reads and
keeps wait queues, ownership and references in its own memory, so a corrupted
slot confuses programs in that prefix and nothing else.

**Completion ports.** I/O completion ports are the center of most Windows server
software, thread pools and many game engines. Wine keeps them in the server
process, so every packet costs several round trips. LSW has them in the kernel:
packets are queued by an ioctl, threads are released last-in first-out, several
packets can be removed at once, and a port can be waited on like any object.

**Wait completion packets** (`NtCreateWaitCompletionPacket()` and its relatives) wait for an object in
place of a thread and queue a packet to a port when it is signaled. Programs written in Go use them for
their timers, WinUI 3 for its event loop. In `lsw.ko` such a packet stands in the queue of the object
like a thread would, and whoever signals the object passes it on to the port once all locks are
dropped. Without the module, a thread of the program's own thread pool does the waiting.

**Waitable timers** (`CreateWaitableTimer()`) are events with a timer of the kernel attached to them. Frame
limiters, audio engines and event loops set, cancel and query them all the time, which takes a system call
each in place of a request, and the kernel wakes the waiting thread itself when the time has come, without a
detour through the server. A periodic timer that nobody waits for expires once and then rests until somebody
does, without losing its rhythm. Timers with an APC function stay with the server, which queues the APC. The
server reserves such a timer in the module, so other processes with a handle of it notice.

**Threads that end** abandon their mutexes. One call to the module does that for all of them, also for one
without any handle left that another thread still waits for.

**Signal and wait in one call**, for `SignalObjectAndWait()`.

## Requests to `wineserver` (`kernel/lsw_call.c`)

What is not an operation on one of these objects (creating them, opening files and registry keys, most
of what concerns windows) is a request to `wineserver`. In Proton a request goes through pipes. The
thread blocks signals, writes the request into one pipe, reads the reply from another and unblocks the
signals; the server returns from `epoll_wait()`, reads the request, writes the reply and goes back to
`epoll_wait()`. That is seven system calls, or more, and twice the scheduler has to find out that one process
has nothing left to do and another one has.

With the module every thread has a *channel* to the server, and there are two system calls, one on each
side. The thread's `LSW_IOC_CALL` takes the request and returns with the reply, and it blocks the
signals meanwhile. The server's `LSW_IOC_SERVER_SERVE` sends the reply to the last request and waits for
the next one, or for the server's epoll file descriptor, which still stands for everything else. If both
are ready they take turns, so neither can starve the other.

When a thread has made its request, there is nothing for it to do until the reply arrives. So the module
wakes the server on the same processor, if no other thread is waiting for that one, and likewise on the
way back: the two then run one after the other with warm caches, and no sleeping processor has to be
woken. `SignalObjectAndWait()` does the same. Waking the other processor is most of what a
request costs; [BENCHMARKS.md](BENCHMARKS.md) has numbers, and says what has not been measured yet.

Some replies come with a file: opening a file, a mapping or a registry hive, or the first use of an object.
Such a file descriptor used to go through a Unix socket, which takes a `sendmsg()` of the server and a
`recvmsg()` of the thread in addition to the request. Now the server names the file along with its reply
(`reply_fd` of `LSW_IOC_SERVER_SERVE`), and the module installs it in the thread that gets the reply, so
the whole request is still one system call on each side. The descriptor appears only there, with
`O_CLOEXEC`, and only when nothing else can go wrong any more; if the thread is killed, or there is no
space for another file descriptor, the file is closed. The module passes on regular files, directories,
pipes, Internet sockets and its own objects. Everything else could itself hold other files, among them the
channel that it is in, and nobody would ever close that circle, so the server sends the rest through the
socket as before. It does the same with a module that can't do this, and a program that doesn't ask for
files gets them through the socket, too.

The pipes still exist. A thread uses them until it has its channel and for requests of more than 64 KB,
and their end is how the server learns that a thread is gone. `LSW_PIPES=1` in the environment of
`wineserver` turns the channels off, for comparison.

If the server itself is gone, because it crashed or was killed, no program can go on without it. A thread
notices that with its next request, but those that wait for an object don't make any. So each thread that
gets a channel binds its process to it (`LSW_IOC_BIND`), and the module ends all bound processes when the
last file descriptor of the server is closed. Without the module, the first thread that notices ends the
whole process; a process whose threads all wait in `ntsync` stays until somebody ends it.

## Handles without the server (`kernel/lsw_handle.c`)

Most events, semaphores and mutexes have no name and are never used by anybody but the process that made
them; Python, for example, makes one or two semaphores for every file that it opens. Such an object needs no request:
the process has a table in the module, which `wineserver` has made for it, and creates and closes objects there through its channel
(`LSW_IOC_CREATE_HANDLE`, `LSW_IOC_CLOSE_HANDLE`). These handles have values from 0x8000 to 0xfffc, which the server
leaves out in processes that have such a table, and if there are more than 8192 of them, from 0x04008000 on, beyond all handles of the server. They begin
that low because programs expect small numbers, and because `SystemHandleInformation` only has space for 16 bits.

The server learns of an object when it is asked about its handle, because somebody duplicates it, queries it, wants to
pass it on to a child, uses it from another process or waits for it together with things that only the server knows. It
doesn't find the handle in its own table then, and takes it out of the one of the module (`LSW_IOC_SERVER_TAKE_HANDLE`), with its file, its
type and its access rights. From then on it is a handle like all others; only the number stays
reserved in the module until the handle is closed. A process that closes such a handle gets told to ask the server.
So all the rules about handles are still in one place, and only the usual life of an object, from its creation to `CloseHandle()`, passes the
server by. Whoever wants to see all handles (`NtQuerySystemInformation()`) makes the server take all of them;
to count them (`NtQueryObject()`, `GetProcessHandleCount()`), it asks the module for the numbers.

The process ends, and the server removes the table; mutexes that a thread still owns are abandoned by the module as
before. Objects with a name, with a security descriptor, for children (`OBJ_INHERIT`) or with generic access rights go to the server
from the start, and so does everything in processes that run drivers. The table refers to at most 16 million handles, and every entry counts for
the limit of the user (`max_user_mb`). Each object has a file descriptor in its process, but if more than half of
those that a process may have are in use, `ntdll` closes them again and gets one from the server when it needs it, so that a program with very many
events can still open files.

## Raw system calls (`kernel/lsw_syscall.c`)

Some programs, copy protection above all, contain `syscall` instructions with NT
system call numbers. To Linux those are Linux system calls. Proton installs a
seccomp filter, which is run for *every* system call of the process, and gets a
`SIGSYS` signal for the ones coming from Windows code; the handler then repairs the
registers.

LSW uses syscall user dispatch, a Linux feature that catches system calls from
outside a given address range without a filter. Instead of sending the signal, the
module makes the thread continue in Wine's system call dispatcher, as if the
program had called it. The registers are what they would be on Windows. The
module only does this for threads that ask for it by placing a descriptor with a
magic number where the dispatch selector byte is; other users of the feature are
not affected.

`int 0x80`, a Linux system call from 32-bit code, is an access violation, as on
Windows.

Because Linux has no interface for this, the module hooks the function that sends
the signal with ftrace. If the kernel has no ftrace, the feature is reported as
missing and Wine uses seccomp.

## Wine (`patches/wine`)

The patches are small and apply to the Proton branch named in
`scripts/versions.sh`. `wineserver` opens `/dev/lsw` and still creates all objects,
checks access rights and handles names. `ntdll` caches the file descriptor and
slot of each handle and works directly on them; its requests to the server go through a channel of the
module. Without the module (or with
`LSW_DISABLE=1`), everything goes back to what Proton does: ntsync, then fsync,
then the server.

`include/uapi/lsw.h` is the interface, and `lib/lsw_fast.h` holds the lock-free
operations. Wine has a copy of both; `scripts/export-patches.sh` checks that
they are the same.

Not everything belongs in the module. Advanced local procedure calls (ALPC), for example,
are a kernel interface on Windows, but here they live in `wineserver` (`server/alpc.c`):
a message always means a switch to another process, checks of who the sender is, and
views of shared memory, all of which the server knows about already. The events, semaphores
and completion ports that announce the messages are those of the module.

### Fixes from later versions of Wine

Proton's Wine is version 11 with some changes from later on. LSW adds the fixes that Wine has made up to
12.0-rc3 for most of its libraries and programs, the C runtime and the parts of `ntdll` that run as Windows
code. Where Proton had changed the same place, the behaviour of Proton stays unless Wine has the same fix.
Not taken over, because Proton or LSW has code of its own there: `user32`, `win32u`, Direct3D, the media
libraries, the game controllers, `setupapi`, and the server, of which only parts are.

Some modules belong together and must come from the same version: the sound drivers have no Windows part
of their own in Wine 12 and don't work with the `mmdevapi` of Proton 11, so they stay as they are. Two
errors that Wine 12.0-rc3 has as well are fixed: the first call of a function in a delay-loaded library
lost its floating-point arguments, and the name of a sound device that isn't there any more grew with
each start of a program.

### Fewer requests

Most of the time that a small program needs is spent on starting it, and most of that on requests to `wineserver`. What they are saved with:

* **Things that belong together come together.** The reply to a request that makes a handle for a file or a section brings the file
  descriptor along, and for a section also what is necessary to map it. `open_image_mapping` opens a DLL and makes its section in one go. An fd that nobody uses
  costs 2 to 3 microseconds, a request much more.
* **The volume of a file** (`get_mountmgr_fs_info()` in `ntdll/unix/file.c`) used to be a question to the mount manager, which is a driver in another
  process, for each `GetFileInformationByHandle()`. `ntdll` keeps the answers. `mountmgr.sys` counts changes of drives and volumes in
  `KUSER_SHARED_DATA.DismountCount`, which each process can read; the file with a volume's label is looked at each time.
* **Names in directories** (`find_file_in_dir()`): a name that isn't there as it is written may be there in another case, so a file that doesn't exist
  means reading its whole directory. From the second time on, `ntdll` keeps the names, and compares the time stamps of the directory each time.
  Only for local file systems, whose time stamps can be relied on, and only if the last change is more than 3 seconds ago, so that the next one must get
  another time stamp.
* **New processes** share the memory of the one that starts them until they run the loader, as with `vfork()`. Everything that needs memory
  (arguments, environment, paths) is prepared before, because the child must not change any. `fork()` copies the page tables: 60 milliseconds for a
  program that uses 500 MB.
* **Sockets that are ready need no request.** A program used to ask the server twice for each `send()` and `recv()`:
  whether it may do it, and to tell the result, even if the data fitted into the buffer of the system or was there
  already. Now the server says in memory, which programs can read but not write (`include/wine/fd_shm.h`), whether
  anything is in the way of sending or receiving on a TCP or UDP socket: an operation that waits already, whichever
  process has started it, `shutdown()`, a reset connection, `AcceptEx()` that wants the first data, a firewall rule or
  a driver. It changes that before it replies to the request that is the reason. If nothing is in the way, `ntdll`
  sends or receives at once, and asks only if there is no room or no data, that is, if the operation has to wait. Then
  it does what the server would do at the end, in the same order: I/O status block, completion port, event. The module
  isn't needed for that, but without it `ntdll` can't signal events or queue packets to ports itself: operations with
  an event (`OVERLAPPED.hEvent`) go through the server as before (fsync, which can change events, is the exception),
  and those for a port need one request instead of two. With the module both need none. What still takes one request
  in any case: a completion routine (user APC), reporting `FD_READ` or `FD_WRITE` again to a program that has asked
  for these events, and the first operation on each socket, which resets the socket's own state. UDP sockets are
  always handled by the server while there are rules in the filtering platform (WFP), because each datagram has to be
  checked, and so are connections whose data goes through a driver. `LSW_NO_SOCKET_CACHE=1` in the environment of a
  program turns all this off, for comparison.
  What can be different from before:
  * If one thread receives and the server sees the data at the same time, `FD_READ` can be reported although the data
    is gone. Windows allows that, and programs have to expect `WSAEWOULDBLOCK` there.
  * If a program closes a socket in one thread while another one sends or receives on it, and the end of the operation
    needs a request (see above), its completion can get lost, though the data has been sent or received.
  * All programs of a prefix can read the completion keys of each other's sockets. They belong to the same user, who
    can read the memory of these programs anyway.
* **Handles are closed without waiting for the server**, if nobody can notice it. Closing was a sixth to two fifths of the
  requests of most programs. The server names such a handle to the module along with the reply that has made it. `NtClose()`
  then only leaves a note in the module and returns. The module gives these notes to the server together with the next request,
  whichever process and thread it comes from, and the server closes the handles before it looks at the request. It asks for the
  notes again when a file descriptor that it waits for is ready, because somebody may have written to a pipe after the close. So
  whoever learns through the server that a handle has been closed finds it closed. At the latest, that happens with the server's
  clock, after 16 ms.
  The server decides for each handle, and the answer is no unless the kind is known to be harmless: events, semaphores,
  mutexes, threads, processes, tokens, directories and links of the object manager, registry keys, sections, and files and directories
  that have been opened only for reading. Never for:
  * files that can be written to: whoever opens or starts the file next, perhaps without the server, would get `ETXTBSY`, or on a
    network file system not the data;
  * files that go away with the last handle, or were opened with `DELETE` access, and files with locks: `NtQueryAttributesFile()`
    and Linux programs look at the disk themselves;
  * devices, pipes, sockets, consoles, mailslots, ports, jobs and debug objects: the other side notices the end;
  * completion ports, timers and wait packets, on which the module itself lets threads wait;
  * directories that are watched, files on removable media, keys of hives that are unloaded with the last handle;
  * all files while there is a file system filter, and all handles of processes that run drivers.

  If one of these becomes true later, or the handle gets protected from being closed, the server takes the permission back.
  This needs the module; without it, closing is a request as before.
* **DLLs of the system directory need fewer requests.** There are two files for most of them, a placeholder in the prefix and the
  one of the installation. The server remembers which one belongs to which, and sends the second one along with a section of the first. The
  program uses it only if it would have opened the same file itself. A known DLL takes two requests and a close that doesn't wait, instead of
  four requests, the others one less than before. The server keeps up to 256 of these files open.
* **The first child of each window** is in the shared memory of the session. `winex11` needs it for every frame that a game shows.
* **Things that few programs need** are done when they are needed: loading fonts, the names of the time zone.

File system filters still see everything: if there are any, information by name opens the file.

What can be different from before: a Linux program that looks into `/proc`, or an unmount, can find a file that a Windows program has had open for
reading still open up to 16 ms after it has been closed.

### Libraries that programs bring with them

A program finds a library in its own directory before those of Windows. Proton nevertheless uses its own
one if it has one of that name, unless it is told otherwise with `WINEDLLOVERRIDES`. Mods for games and
some plugins replace `version.dll`, `dinput8.dll` or `winhttp.dll` that way and do nothing then.

As in Wine 12, the version resource decides: a library of Microsoft is replaced by ours, any other one,
or one without that resource, is used. `ntdll` gets the resource from the server together with the
description of the image. Exceptions are the libraries that talk to a driver of Windows and have a
counterpart here: AMD AGS, ADL, CUDA, OpenCL, the Vulkan loader and `wpcap.dll`. What
`WINEDLLOVERRIDES` or `winecfg` say goes first, as before.

### Files of a Windows that the user has (`tools/winsetup.c`)

`lsw windows-setup` reads an installation medium (`iso.c`, `wim.c`, `decompress.c`) or an installed Windows (`winsource.c`) and
copies fonts and libraries into the prefix. Everything in these files is seen as hostile: sizes and offsets are checked against
the file, the SHA-1 hash of each file in an image is compared, links are not followed, and names can't lead out of a directory.

`winfiles.h` is the list of what can be taken, with reasons. The core of Windows can't: `ntdll`, `kernel32`, `user32`, COM, the
libraries for network, sound, graphics and drivers talk to the kernel or to services of Windows through interfaces that are not
documented and change with each version, and some of ours have a part for Linux. Of the others, those are taken by default
that are missing here or are mostly stubs, and that only calculate.

`winpe.c` reads what a library imports. Each function has to be there, in our libraries, in those that are set up or in
others of the same Windows, which are then taken too; forwards and the names of API sets are followed. If a function is
missing that is only loaded when it's needed, the library is left out as well, unless the user names it. Functions that are only
stubs here are recognized by their code and mentioned.

The files are unpacked and checked before anything in the prefix is changed. From then on `windows-files/run` in the prefix has a journal, the
old files and copies of the registry. Each library is loaded and registered with `regsvr32`; if one fails, it is put back
together with what depends on it, the registry becomes what it was, and the others are registered again. In the end, the
difference between both states of the registry is written to `windows-files/state` for `--remove`, which only undoes
what still is as it was set up. A run that was interrupted, even with `kill -9`, is undone by the next `lsw`.

In the prefix, libraries that we have too get an entry `native,builtin` in `HKCU\Software\Wine\DllOverrides`. This is an exception
to the section above: programs then also load their own copy of such a library, even if it is from Microsoft, as they do
on Windows. Libraries that we don't have need no entry.

An update of the prefix by a new version of LSW doesn't touch files that aren't from Wine, but registers our classes and leaves
out those of the libraries that were replaced. So before the next program runs, the launcher lets the update happen and registers the
libraries of Windows once more. `--remove` after such an update lets Wine update the prefix again, since our libraries that come back
are those of the older version.

### Pipes of the shell

In `ls | lsw program.exe | less`, the program gets a pipe of Linux as its input and one as its output. Wine reads from
and writes to them directly, but programs do more with pipes: they look what is there without taking it, wait until something
comes, ask how much room there is, or switch a pipe to a mode that never waits. Upstream Wine says that these are pipes, but these
functions fail; Proton says that they are character devices, and then programs believe that they talk to a person. Python, for example,
started its prompt instead of reading a script.

In LSW they are pipes, and the functions work. Data can be looked at with `tee()`, which copies it to another pipe without taking it
from the first. A thread that has to wait for data lets wineserver wait, so that `CancelSynchronousIo()` can end it; if
data is there already, wineserver has nothing to do with it. Sockets, which Node.js and others use for the programs that they start,
are treated the same way.

### Notifications

`Windows.UI.Notifications` (`wpnapps.dll`) makes a notification out of XML, for which `windows.data.xml.dom.dll` is a small document
object model on top of `msxml3`. A notification goes to the service that shows those of Linux programs
(`org.freedesktop.Notifications` on D-Bus), with its text, picture and buttons. Such services differ in what they can do, and they
say so: a field for a reply, for example, is only sent to those that have one, and elsewhere the program gets the text that it
gave the field itself. If no service answers, a window of our own in the corner of the screen shows the notification with all its
parts. Clicks come back as events, or go to the COM class that the program has registered for them, if nothing waits for the event.

### Packages (`appxpackaging.dll`, `appxdeploymentclient.dll`, `appinstaller.exe`)

A package is a ZIP archive with a manifest (`AppxManifest.xml`), a list with the SHA-256 hashes of all blocks of 64 KB of its files
(`AppxBlockMap.xml`) and a signature (`AppxSignature.p7x`: four bytes, then PKCS #7) over the hashes of these parts and of the
archive's directory. A bundle is such an archive with packages in it. `appxpackaging.dll` reads both for programs
(`IAppxFactory`, `IAppxBundleFactory`); `appxdeploymentclient.dll` uses the same sources and implements `PackageManager`. There is no
service: the program that asks for an installation does it itself.

Installing goes in steps, and each can be undone:

1. The signature is checked, then the manifest, the version of Windows, the architecture and the dependencies. Of a bundle, the
   package for this machine and those for the languages of the user are taken.
2. The files are unpacked below `C:\Program Files\WindowsApps\Staging`, and each block is compared with its hash. Names that lead out of the
   directory or that the block map doesn't have are refused. Then the directory is renamed to
   `C:\Program Files\WindowsApps\<full name>`.
3. The package is registered: `HKLM\...\AppModel\PackageRepository\Packages\<full name>` has what others need to know of the manifest
   (`include/wine/appmodel.h` lists the keys), so nobody else has to read XML. `extension.c` creates what the manifest declares. Each key,
   value, file and service is first written down in a list in the registry of the user (`Undo`). Removing the package goes through this list
   backwards, and an installation that fails half-way does the same.

An update ends the programs of the old version if it is told to, otherwise it fails while they run. The data of an application
(`%LOCALAPPDATA%\Packages\<family>`) stays with an update and goes with the package.

### Identity of processes (`ntdll/package.c`, `server/token.c`, `kernelbase/package.c`)

The package of a process is in its token, as on Windows: the attribute `WIN://SYSAPPID` has the full name and the application. So
children inherit it, and others can ask for it with `GetPackageFullName()`. When a process starts, `ntdll` decides whether that stays so:

* A program in the directory of a package gets the identity of the application with this executable, however it was started.
* A program outside with the element `msix` in its own manifest gets the identity of that package, if the package was registered with this
  directory as its external location.
* A child of a process with an identity keeps it only if it belongs to the package, unless
  `PROC_THREAD_ATTRIBUTE_DESKTOP_APP_POLICY` says something else. The private attribute `WINE://PKGPOLICY` carries this policy.

`kernelbase` has the functions for packages, including the dynamic dependencies (`TryCreatePackageDependency()`). The directories of the
packages that a package depends on are searched for DLLs, and `combase` looks for classes of the Windows Runtime in their manifests.

`shell32` starts applications (`activation.c`): it creates a token for the application with the private function
`__wine_create_package_token()` of `kernelbase`, and a process with it. That is how one executable can be several applications. Applications
without full trust are refused there. `shell:AppsFolder\<application>` takes the same way; the folder itself can't be listed.

An execution alias is an empty file with a reparse point (`IO_REPARSE_TAG_APPEXECLINK`) in `%LOCALAPPDATA%\Microsoft\WindowsApps`, which is in the
search path. `CreateProcess()` reads it and starts what it points to.

The settings of `ApplicationData` are in the registry
(`HKCU\...\AppModel\SystemAppData\<family>\ApplicationData`), not in a file `settings.dat` as on Windows. A value's type is 0x5f5e100 plus that of the Windows Runtime.

### Accounts of services (`programs/services`, `server/token.c`)

Wine has one user, and runs all services as this one. Programs notice: a service that finds itself without
the rights of `SYSTEM` starts itself again to get them, WireGuard refuses to work, and one that looks for its settings in
the profile of the system finds those of the user. So:

* `services.exe` creates a token for the account that a service is configured for (`LogonUserExExW()`), with the
  groups that mark services, and with one of the service itself if it has a type for its SID, and starts the program with it. The services that
  come with LSW keep the token of the user, whose files and settings many of them work with. A command
  interpreter, a script host or `svchost.exe` with a foreign library counts as a foreign service.
* These tokens belong to session 0, and the user is in session 1. Session 0 has its own `\BaseNamedObjects` and window station.
  Interactive services get session 1. `WTSQueryUserToken()` gives `SYSTEM` the token of the user; with it, or
  with its own token moved to session 1, a service starts programs on the desktop.
* `HKEY_USERS\S-1-5-18`, `S-1-5-19` and `S-1-5-20` are links to `.Default`, and `HKEY_CURRENT_USER` of a service leads there. The
  settings of Wine itself (`Software\Wine`) remain those of the user.
* The profiles are where Windows has them, `system32\config\systemprofile` and
  `ServiceProfiles`, and are created when a service first needs them.

For Linux, all of them are the user who started LSW. The accounts are there for compatibility, not for protection.

### Users, groups and the security policy (`dlls/samlib`, `dlls/netapi32/access.c`, `dlls/advapi32/policy.c`)

Installers and services make accounts, put them into groups and give them rights. In Wine, `NetUserAdd()` changed a list
in the memory of the process, and nobody else ever saw the user. LSW has a database:

* `samlib.dll` keeps it in `HKLM\SAM\SAM`, in a layout of its own: two domains (the computer and `BUILTIN`), and in
  each the users, groups and aliases by the number at the end of their SID, with an index of the names. A mutex guards
  changes of several values. There is no server: every process works on the registry with its own rights, and the
  access rights of the keys decide. Everybody can read accounts, administrators can change them.
* The hashes of passwords are in keys that only administrators and `SYSTEM` can open. The registry's files get the mode
  0600. That's all the protection there is: who can read the files of the prefix gets the hashes, and a
  program that isn't elevated can't change even its own user's password.
* `netapi32.dll` is a layer above it, as on Windows. Its many structures are described by tables with one line for each field.
* The user who started LSW is the one with the number 1000. LSW doesn't know this user's password.
* `netmsg.dll` has the texts for the error codes of the network functions, for `net` and for programs that look there.
* `HKLM\SECURITY\Policy` has the rights of accounts, with Windows' defaults, and private data, which isn't
  encrypted, only protected like the hashes.
* `LookupAccountName()` and its relatives look at the accounts that every Windows has, then at services, the
  user, the database, and names that programs have given to SIDs below `S-1-5-80` to `S-1-5-111`. Those are gone with the last
  program, as they are gone on Windows after a restart.

### Logons and profiles (`advapi32/logon.c`, `userenv/profile.c`, `msv1_0`, `secur32/logon.c`)

`LogonUser()` of Wine returned success for each name and password, with a token that is good for nothing. A program that
checks passwords with it let everybody in, and one that needs the token couldn't go on. Now:

* `__wine_logon_user()` in `advapi32.dll` does what the local security authority does on Windows: it finds the account, checks
  the password against the stored hash with the rules for wrong passwords, expired accounts and logon hours, and then
  whether the account may log on in this way (`SeServiceLogonRight` and so on). `LogonUser()` hides
  the reason for some of the failures, as on Windows; `services.exe`, `runas` and others go through the same function.
* The token gets the user's SID, the groups and aliases, the SIDs that tell how the user has logged on, one for the session, and
  the privileges of all these. An administrator who logs on interactively gets two: one without these rights, and the full
  one linked to it (`TokenLinkedToken`). wineserver keeps the number of the logon session and the linked token; the
  program that started everything has the full one.
* The password of the user who started LSW is the one on Linux, if none was set in the prefix. `unix_chkpwd` checks it, which
  screen lockers use, too; it answers only for the own user. The password goes there through a socket and
  isn't in the arguments. If the program isn't there, or the account has no local password, the logon fails.
* `LoadUserProfile()` creates a directory below `C:\users` from the one of the default user, and an entry in the list of profiles.
  The user's part of the registry is the file `NTUSER.DAT` there, which is loaded at `HKEY_USERS\<SID>`. New ones get the settings of
  Wine itself from the user who started LSW, because the display wouldn't work without them. `DeleteProfile()`
  removes only directories that are directly below `C:\users`, and doesn't follow links.
* `CreateProcessWithLogonW()` puts all of this together. It leaves the profile loaded until the last program ends.
* Servers don't get a password from their clients with NTLM, but an answer that depends on it. `msv1_0.dll` calculates the same from
  the stored hash (`check_response()`, versions 1 and 2 of NTLM) and creates the token. Administrators of this computer that log on
  through the network get one without their rights, unless `LocalAccountTokenFilterPolicy` is set. Accounts that aren't
  local go to Samba's `ntlm_auth`, if it's there.
* `LsaLogonUser()` (`secur32/logon.c`) takes the same three ways: a password, an answer to a challenge, or nothing at all for programs
  that have checked the user themselves (`MSV1_0_S4U_LOGON`, which `sshd` uses after it has checked a key). A program
  that doesn't act as part of the system gets a token without password that is only good to look at; wineserver refuses to start
  programs with it.
* wineserver has a list of all tokens, and so knows the logon sessions (`get_logon_session`). A session ends with its last token.
* The password of a service's account is a private datum of the policy, `_SC_<name of the service>`, like on Windows. If the logon
  fails, `StartService()` returns 1069.

For Linux, the programs of all accounts are the same user. An account is therefore no protection against a program that calls Linux
directly, or that opens files: only objects, the registry and what LSW itself checks tell accounts apart.

### Hotkeys

With X11, a program gets the keys that are typed into its windows. Hotkeys of Windows programs therefore only worked there, which is
of little use for launchers, screenshot tools and recorders. `winex11.drv` now asks the X server for each hotkey
(`XGrabKey()`), once for each state of Caps Lock, Num Lock and Scroll Lock. When the key arrives while a program of Linux has the focus, Wine
doesn't know of the modifiers that are pressed: they are sent before the key, and released after it, so that wineserver finds the hotkey and
keyboard hooks see the same as on Windows. The time of the key goes to the window manager together with a window that the
program shows then; else it would think that the window takes the focus from the user.

### Links

Wine follows the links of Linux. In upstream Wine, deleting is no exception: `DeleteFile()` on a link deletes the file that it
points to and leaves the link; `rd /s` goes through links to directories and empties what is there. LSW deletes and renames the
link, in wineserver, so that this holds for all programs.

Many programs go through directories themselves when they delete them, and need to know what they must not enter. So
a link to a directory has the attributes and the tag that a symbolic link of Windows has, and its target can be
read (`FSCTL_GET_REPARSE_POINT`): relative as it is on Linux if it stays on the same drive, otherwise with the drive.
A link to a file isn't shown as one, because many programs refuse links where they expect a file. When a file is deleted by the
name of such a link, it is the link that goes, as on Linux.

Two kinds of links are exceptions. The drives of a prefix are links in `dosdevices`, but programs only see the
root of a drive. The directories of the user, such as `Documents`, may be links to those in the home directory:
a program can't delete these links, because uninstallers do so with directories that they find empty, and the link would be gone.

### Registry (`server/registry.c`, `server/hive.c`)

The registry lives in `wineserver`, as in Wine. What is different:

* **Reading** needs no request in most cases. Keys and values are in a file in memory that the server
  maps writable and every process read-only. The server makes a sequence number odd while it changes
  something; a reader that finds another number at the end than at the beginning starts again. Changes
  are therefore visible to all processes at once. Access rights are checked when a key is opened,
  which still is a request; the client keeps the rights that a handle has. A missing key, which programs
  ask for all the time, is found out without a request as well.
* **Writing** adds a record to a journal next to the file (`system.reg.*.log`) before the program gets
  its answer, so nothing is lost if the server is killed. `RegFlushKey()` also waits for the disk. The
  text files are only written again when the journal has become large and when the server exits: first a
  new journal is started, then the file is replaced, then the old journal is deleted. The number of the
  journal is in the file. Older versions of LSW and Wine can read the files after a clean end; they
  ignore a journal.
* **Hives** of Windows (`regf`) are read into the same structures. A loaded hive is written as a whole
  some seconds after a change and when it's unloaded. `offreg.dll` uses the same code
  (`include/wine/regf.h`) without the server.
* **Transactions.** A handle to a key in a transaction refers to a view of the key that only this
  transaction has. The view shows the real key until the transaction changes it, then it gets a copy
  of the values and of the list of subkeys. A commit does the changes to the real keys, with one
  group of records in the journal of each file: after a crash, all or none of the changes to a file are
  there, but not necessarily the same for `system.reg` and `user.reg`. If something else changes what
  a transaction has changed, the transaction is rolled back, as Microsoft documents it.

### `HKEY_CLASSES_ROOT` (`dlls/kernelbase/registry.c`)

`HKEY_CLASSES_ROOT` is `HKEY_LOCAL_MACHINE\Software\Classes` merged with `HKEY_CURRENT_USER\Software\Classes`.
The kernel's functions and the server know nothing about it. A handle to a key in this view is one to a real key,
that of the user if there is one and otherwise that of the machine, with bit 1 set, which the server ignores.
Windows marks such handles the same way (Wine's tests check it). So `NtQueryKey()`, `DuplicateHandle()` or `NtClose()`
work with them, but a copy made by `DuplicateHandle()` only shows the one key.

With each call for a marked handle `kernelbase` gets the name of the key and looks for the key of the same name in the
other part. Handles without the mark take the same way as before.

* Subkeys and values of both parts are there. A value of the user hides that of the machine.
* New keys are created for the machine, also below a key that only the user has. Values are set in the user's key
  if it exists, otherwise in that of the machine.
* Deleting a key or a value takes that of the user first; the one of the machine is visible then and goes with a
  second call. `RegDeleteTree()` works on one part in the same way.
* Enumerating returns what the user has, then what only the machine has. The place of the last enumerations is
  remembered, so that the next index doesn't start from the beginning.
* `RegNotifyChangeKeyValue()` watches both keys. One that is created later in the other part isn't noticed.
* `RegSaveKey()`, `RegGetKeySecurity()`, `RegSetKeySecurity()` and `RegFlushKey()` are about the key behind the handle.
* A key set with `RegOverridePredefKey()` is used as it is, without merging. COM doesn't look there.
* With a transaction, a key is opened or created in it, but the other key for a handle is looked up outside. Deleting a
  value that only the machine's key has through a handle to the user's key is therefore not part of the transaction.

Microsoft's text about this view says that a key which both have is shown without the contents of the machine's one.
The example on the same page and the tests of Wine, which run on Windows, merge the contents. That is what LSW does.

On Windows, COM ignores the classes of the user in processes with high integrity if UAC is switched off. Programs in LSW
always have the rights of an administrator, so this would mean that classes registered for the user never work.
LSW therefore always takes them into account.

The keys `CLSID`, `Interface`, `DirectShow`, `Media Type` and `MediaFoundation` below `Software\Classes\Wow6432Node` of the
user come from `wine.inf`, as those of the machine. In a user's registry without them, 32-bit programs that open
`HKEY_CURRENT_USER\Software\Classes\CLSID` get the one of 64-bit programs, and their classes aren't found.

### Stored keys (`ncrypt.dll`)

A CNG key with a name is a file in `%APPDATA%\Microsoft\Crypto\Keys`, or in
`%ProgramData%\Microsoft\Crypto\Keys` for keys of the machine. Its name is a
hash of the key's name and the machine's GUID. The private part goes through
`CryptProtectData()`, which hides it but is no protection against other programs
of the user. The file only grants access to its owner (the SID "owner rights"),
because the server gives everything that the user's own SID may do to the Unix
group as well. A changed key is written to a new file that replaces the old one,
so that other processes never see half of it.

### Event tracing (`server/etw.c`, `ntdll/etw.c`, `sechost`)

The server keeps the names and settings of sessions and who wants what from which provider. Events never
go through it. Each session has a section with buffers; writers reserve room in them with atomic operations,
without a lock and without waiting. If there is no free buffer, the event is counted as lost, because it's
better to lose one than to block a program. Consumers read the same section.

Every provider has a number in a section that all programs can read. It is 0 while no session wants its events,
so an unused provider costs one read of memory. When the number changes, the program asks the server for
the details. Callbacks of providers run on a thread that the server has the process create.

A thread can be killed while it writes an event. Readers recognize what it has left unfinished, and reuse
the buffer. The `EventLog` service writes the log files, so a session goes on without the program that has started it,
as on Windows. The format of the files is our own.

`tdh` finds the description of an event in three places: in the resource of a provider that is installed
(below `WINEVT\Publishers` in the registry; `wevtapi` reads the same resource, see `wine/evtmanifest.h`),
in a manifest that the program has loaded, or in the event itself (TraceLogging). It keeps the parsed
manifests until the registry changes.

The channels of the event log are filled by a session of the `EventLog` service. It exists only if a
publisher with an enabled channel is installed, and asks publishers only for the events of these channels (a
private filter in `wine/etw.h`). The records keep the documented form of the old event log; what it has no
room for follows behind the data (`wine/evtrecord.h`), and `wevtapi` makes the XML from it.

The events of the kernel logger (processes, threads, images) come from the wineserver itself, which writes
into the buffers of the sessions like any other program. That way killed processes get their end events too,
and without such a session it costs one comparison.

### Database engine (`esent.dll`)

`dlls/esent` is an implementation of its own, in C. From Microsoft's published source (MIT license) it only has the names and descriptions
of the errors.

* Database files are those of Windows 10: the header and its copy, both kinds of checksums, prefix compression, space trees, the catalog
  and its copy, and long values with the three kinds of compression. Text in keys is what `LCMapStringEx()` makes of it, and an index
  remembers the language and version it was made with, as on Windows.
* The log isn't in the format of Windows. There is one file, `<base>.log`, or `<base>lsw.log` if a log of Windows has that name, which is
  left alone. After each checkpoint the first change of a page puts the whole page in the log, later ones only what has changed, so a page that
  was only written in part does no harm. A checkpoint writes all pages, makes a new log and renames it over the old one. The log is deleted
  when the program closes the engine properly.
* A commit returns when the log is on the disk, unless the program asks for less. The lock of the instance is free while a commit waits
  for the disk, so sessions share a write.
* What a transaction sees comes from a store of old versions in memory. Old values, records and entries of indexes stay until no transaction
  needs them.

### WMI (`wbemprox.dll`, `wbemdisp.dll`, `wmiutils.dll`)

`wbemprox` answers queries in the calling program, there's no service and no provider. `builtin.c` fills tables when a
query needs them, `schema.c` describes all classes (properties, types, keys, base classes) whether something fills them
or not, `perf.c` makes the performance classes from the counters of the registry. `wql.y` parses queries.

- Whoever sets `WBEM_FLAG_RETURN_IMMEDIATELY` doesn't wait for a query, so its errors come from the enumerator. Scripts
  set it by default; that's why a query for an unknown class fails in the line with `For Each`.
- `wbemdisp` puts the objects for scripts on top. All of them get `IDispatch` from the type library through the macros of
  `dispatch.h`, tell their class to `TypeName()`, and turn error codes of WMI into exceptions with a source and a text.
- Asynchronous calls come from other threads. `sink.c` posts them to a hidden window of the thread that made the sink, so
  a script gets its events while it waits.
- `wmiutils` parses paths. The key list of a path is a view of it: `path.Keys.Add` changes the path.

### Mail from scripts (`cdosys.dll`)

A message is a tree of parts (`struct part`: headers as they'd be in the message, decoded content or children).
`mime.c` reads and writes them, `bodypart.c` and `message.c` put the documented interfaces on top and change the
tree when a program adds bodies, attachments or related parts, `fields.c` is ADO's `Fields` over a table of
callbacks (header fields, configuration), `html.c` loads what a page refers to, `smtp.c` is the client. Header
values are cleaned when they are written, so no program can add headers or SMTP commands with a line break in a
subject or an address. Every interface has its own `IUnknown`: .NET keeps one object for each, and
`$message.DataSource.OpenObject(…)` in PowerShell would otherwise look for the method in the message.

## Images of discs (`imapi2fs.dll`, `imapi2.dll`)

`item.c` keeps the tree that a script builds, `content.c` what a file consists of (a path, a stream or memory; nothing is read before it is needed, unless `StageFiles` is set),
`image.c` a log of changes, so that a failed `AddTree()` or `RollbackToChangePoint()` can undo them. `result.c` asks the writers (`iso9660.c`, `udf.c`, `boot.c`) twice: they first
reserve blocks and then write descriptors and directories to memory. The result is a list of pieces, and the stream that the script reads puts them together, so an image of any size
needs little memory. The file systems share the contents of the files. UDF 2.50 gets a metadata partition, with a second copy if asked for.

### HTTP clients (`winhttp.dll`, `wininet.dll`)

`winhttp.dll` has one pool of connections for all sessions of a process. A connection is only used again if it fits in all of this:

* the server that it leads to, which behind a proxy isn't the one it is made to (`is_connected_to_server()`): a tunnel belongs to a server
  and a proxy;
* how strictly the certificate was checked, and the certificate of the client (`is_checked_connection()`, `is_connection_allowed()`);
* who has logged in. NTLM and Negotiate log somebody in for a connection, not for a request, so the connection remembers the session
  and the name, for the server and for the proxy.

A request has a server and a proxy of its own; a redirect changes only them, not the connect handle. `is_other_server` notes that a
redirect has led to another server or from HTTPS to HTTP: from then on, the login isn't used, and headers that were made from it are taken out.

The `CONNECT` request for a tunnel is built separately (`build_connect_request()`) and has only what is for the proxy. Its answer never gets
into the response, and bytes that come before the tunnel is there are thrown away: whoever sits between the program and the proxy
could have sent them.

### HTTP servers (`http.sys`)

`httpapi.dll` passes everything on to the driver `http.sys`, which has one
thread for all sockets. The driver owns the connections; a program only
gets requests from its queue. For HTTPS the driver uses `schannel`. It
finds a certificate like Windows does, below
`HKLM\System\CurrentControlSet\Services\HTTP\Parameters`:
`SslSniBindingInfo\host:port` first, then `SslBindingInfo\address:port`,
then `0.0.0.0:port`. If the certificate of a binding can't be used, no more
general one takes its place. The keys belong to the computer
(`CRYPT_MACHINE_KEYSET`), and can be those of the old providers or of CNG.
If a key must not be exported, `schannel` reads its container or file
itself.

Nobody can check passwords of Windows in LSW, so the driver never reports
a client as authenticated.

## Certificates from scripts (`certenroll.dll`, `certcli.dll`, `certreq.exe`)

`key.c` has one class for keys of both kinds of providers (`csp.c` lists them), `request.c` the requests and certificates, which are encoded and signed with crypt32, `extension.c` and `attribute.c`
one table of kinds each instead of a class for every extension. `enrollment.c` keeps the request as a certificate in the store `REQUEST` until the answer comes, like Windows, so another process can install it (`certreq -accept`). `certcli` only has the
classes and the errors of a computer that doesn't reach an authority.

## Pictures and sounds from scripts (`wiaaut.dll`, `wmp.dll`)

`picture.c` reads and writes files with WIC and puts the frames of animations together, `tags.c` has its own reader and writer for the tags, so that filters which only change them don't touch the pixels. `process.c` runs the filters over
a list of frames: moving pixels (RotateFlip, Crop) keeps their format, palettes and 16-bit channels included, and what isn't converted keeps the format of the file. If nothing changes, the result has the same bytes.

`player.c` has the interfaces, `playback.c` the graph of quartz and the states. The events of the graph are looked at in the window procedure and when a script asks for a state, so a loop that never looks after messages sees the end of a sound, too.
A handler can change the media while its event is sent; `generation` in the player tells the code that sent it to stop there. `silent.c` is a renderer that throws the sound away in time; it is used when quartz can't make one for the sound device.

## .NET, COM+, networks and UPnP from scripts (`mscoree.dll`, `comadmin.dll`, `netprofm.dll`, `upnp.dll`)

Mono makes the COM wrappers of managed objects, but their `IDispatch` can't call anything. The slots of `IDispatch` in Mono's tables are replaced when a wrapper is handed out, and calls go through Mono's embedding functions. The dispatch ids and the
names of overloads depend on the order of the methods in .NET Framework, which Mono's `mscorlib` doesn't keep: `sort_overloads()` has a table for the classes where it matters, and methods with `Span` or `Memory` are left out, because .NET Framework doesn't have them.

`tables.c` lists every collection with its properties, types, defaults and limits, everything else goes by these tables. An object is a key in `HKLM\Software\Wine\COMAdmin` (the 64-bit view, both architectures see the same catalog) named after its key property,
its related collections are folders below it, and only values that aren't the default are written. `install.c` runs `regsvr32` of the right architecture and takes the classes that have the DLL as server afterwards; interfaces and methods come from the type library. Removing the last component of an installed DLL
unregisters it, like on Windows; imported ones are left alone. Passwords of applications aren't stored.

What a script or program calls a network, and its category, is in `NetworkList\Profiles\{guid}` like on Windows. The profile is made when the interface is seen for the first time.

`finder.c` speaks SSDP with a socket for every IPv4 address, because the routing table only sends multicast to one interface. `device.c` reads a description once into a tree (`struct description`) that never changes; the objects for devices and services are small and share it. `service.c` loads the
description of a service when it is needed and turns arguments and results into SOAP and back with the types from there (`value.c`). A subscription to events (`events.c`) has a thread with a socket of its own, on the address that the device sees, and doesn't keep the service alive.
Calls to programs go through `callback.c`: in a single-threaded apartment they arrive as window messages in the thread that registered the callback, so scripts get them in `WScript.Sleep`. What devices say isn't trusted: a description has to be on the computer that announced it, addresses for requests on the
computer with the description, there are limits for sizes and depths, redirections aren't followed, and an event needs the right subscription.

## Directories that a program provides (`server/virtfs.c`, `dlls/ntdll/unix/virtfile.c`)

A provider (`projectedfslib.dll`) says what is in a directory, and all programs see it. A program that misses a file, or
data of a file, leaves a command in the server and waits; the provider gets it from there and creates or fills the file on
the Linux file system. The server itself never waits, and as soon as a provider is gone everybody gets an error. Which
files are complete is in extended attributes (`user.LSWVIRT`), together with the sticky bit, so that nobody has to look for the
attribute of other files; where these don't exist, or have no more space, it is in files in the prefix directory. While there are no such directories this
costs nothing: a number in the shared user data says so. While there are some, files aren't closed late (see "Handles are
closed without waiting" above), because the provider wants to know when it happens. Linux programs see what is on the disk.

`cldapi.dll` uses the same way. The difference is that parts of a file can be there: `user.LSWVIRT` then says so, and the parts are in an attribute of
their own (`dlls/ntdll/unix/cloudfile.c`). A program that reads leaves a command for the part that is missing; the provider answers with
`CfExecute()`, which writes the data while holding a lock on the file, and gives the program the result. As data may be given up again at any time,
who has read looks at the version of the state once more, and reads again if it has changed in between. Data that a provider writes doesn't
change the time of the file, blocks that are given up are punched out of the file, and what a program has written is remembered as a range, so that it
isn't given up before the provider has seen it.

The callbacks of a provider run in threads of the DLL that wait alertably, because providers read with `ReadFileEx()` in them. The provider's own process
never waits for itself: it sees files as they are on the disk. A new file or directory is made under a name that nobody sees and renamed when it is
complete, so a provider can be killed at any moment; what is left under such a name goes away together with the directory.

## Kernel drivers (`dlls/ntoskrnl.exe`)

Wine runs drivers in `winedevice.exe`, where its `ntoskrnl.exe` stands in for the kernel
and `wineserver` passes on the requests of programs. That is enough for the drivers Wine
brings along, but others count on being in the address space of the program that calls
them. LSW adds:

* **An address range of its own.** On Windows, programs and the kernel share one address
  space and use different ends of it. A driver process keeps everything that is its own
  above `0x700000000000` (`0x80000000` for 32-bit drivers), so the addresses of programs
  are free. When a driver uses one, it faults, and `ntoskrnl.exe` fetches those pages
  from the program; changes are written back when the driver waits or returns. This also
  holds for the time between `KeStackAttachProcess()` and `KeUnstackDetachProcess()`.
* **Handles that can be told apart.** Those of the driver process have bit 31 set, like
  the kernel's own on Windows. All others are the program's.
* **Notifications** of processes, threads and images, and object callbacks. `wineserver`
  asks the drivers that want to know and holds up the thread in question, so that they
  can refuse a process, or take rights away from a handle, before anybody uses it.
* **No access checks.** The rights of a handle and the security of an object don't matter to a
  driver, unless it asks for the check with `OBJ_FORCE_ACCESS_CHECK`. This gives a driver nothing
  that the user couldn't have: the files and processes of others are out of reach for all of Wine.
* **Shared memory.** Large buffers that a driver locks and maps are in both processes at the same time;
  see [Network drivers](#network-drivers-ndissys).
* **A list of the drivers** in `NtQuerySystemInformation(SystemModuleInformation)` and
  `EnumDeviceDrivers()`, which programs use to find out whether theirs is loaded and which version it is.
* **Requests that wait.** On Windows, the thread of the program is in the driver, which can let it wait there for as long
  as it wants, even for something that another request brings. Here one thread gets the requests of a driver host
  and calls the drivers one after the other, because that is fast and spares simple drivers some trouble. When a driver
  begins to wait, another thread goes on with the next requests, and the first one reports the result once the driver returns.
  Only closing a file is different: a program can count on the driver having finished when `CloseHandle()` returns, so
  later requests for the same device wait for that. File system drivers get each request in a thread of its own.
* **Threads of drivers.** Many drivers let a thread set an event as the last thing it does and wait for that while they are
  unloaded. The thread still has a few instructions of the driver ahead of it then. On Windows that nearly always goes well.
  Here the code stays until the driver's threads have ended, for a second at most.
* **Interrupt levels, DPCs, APCs** and the locks that depend on them, as far as they make
  sense for threads that the Linux scheduler can preempt at any time.
* **Privileged instructions** are emulated if they have a meaning here, such as reading
  `cr8`, the interrupt level.
* **A say in what happens to files.** A driver can refuse to open one of its devices, or
  leave the answer for later; it is asked for information about files, and sees the name
  behind the name of a device (`\\.\Device\name`).
* **Hardware.** `in`, `out`, `rdmsr`, `wrmsr`, `HalGetBusData()` and `MmMapIoSpace()` go to
  `/dev/lsw-hw`, a device of `lsw.ko` that only exists if the administrator has asked for it
  (`hw=sensors` or `hw=full`). Without it, port reads return all ones, as if there was
  nothing at that port, and so does device memory; MSRs read as zero and writes are dropped.
  Drivers seldom check for errors here, because on Windows there are none.
* **Functions that can't work here** fail, as their documentation allows, instead of ending the
  driver: memory for registers and callbacks for crash dumps (`MmAllocateMdlForIoSpace()`,
  `KeInitializeCrashDumpHeader()` ...), IOMMUs, `MmProtectDriverSection()`, `IoSetSystemPartition()`.
  Entropy from a driver is accepted, but doesn't count: the random numbers are those of Linux.

The security of devices: the server checks the security descriptor of a device when it's opened, for `FILE_DEVICE_SECURE_OPEN` also for names below
the device. Services count as SYSTEM for this. The flag is only noticed if it's given to `IoCreateDevice()`, not if a driver
sets it later. The `Security` value of an `.inf` file isn't applied to physical devices.

### Microsoft's driver framework (`kmdf/`)

Drivers for the Kernel-Mode Driver Framework contain little more than callbacks; what
belongs to every driver is in `wdf01000.sys`. LSW does not imitate it. Microsoft has published
the source, `scripts/build-kmdf.sh` builds it with GCC, and `patches/kmdf` and `kmdf/compat`
have what that takes. It is version 1.33, which also serves drivers for older versions; the
tests go back to 1.15. `wdfldr.sys`, which connects drivers to the framework, is new and part
of the Wine patches.

The framework relies on more of the Windows kernel than most drivers do, so `ntoskrnl.exe`
follows Windows closely where devices are concerned:

* a driver's extension of a device lies directly behind the device,
* a new device is asked for its IDs, capabilities, texts, resources and bus before its drivers
  are loaded, and the drivers for their opinion on the resources, then for the state of the
  device and the devices behind it, in the order in which Windows does,
* a driver can say later on that its device has failed, and it is removed,
* a driver hears at once that a device is gone, and programs do, but it is only asked to forget the
  device (`IRP_MN_REMOVE_DEVICE`) when no program has it open any more, and nobody can open it until
  then,
* the drivers of a device without a bus that is disabled or uninstalled are asked first, and don't get
  a surprise removal if nobody uses it. If a program has it open, it goes all the same, and the
  handles become invalid. Windows would want a restart of the computer.

### Drivers for UMDF 2 (`wudfrd.sys`, `wudfx02000.dll`)

On Windows, such a driver is a DLL in a process of its own, and the reflector `WUDFRd.sys` passes requests on to it from the kernel. Here all
drivers run in user mode anyway, so `WUDFRd.sys` loads the DLL into the process that all drivers of devices share. It reads which drivers a device
has, and in which order, from the values that the `.Wdf` sections of an `.inf` file make.

Microsoft has published the source of the user-mode framework, too, but not of its host. The framework calls about 200 methods of the host's
interfaces, whose headers aren't there, so it can't be built without inventing them. But UMDF 2 and KMDF come from the same source: of the 274
functions of version 2.33, 248 are in KMDF 1.33 under the same name, with the same arguments and structures. So `wudfx02000.dll` gives a driver a
table with the functions of `wdf01000.sys` at the places where it expects them, and has the others itself. `patches/kmdf` tells the framework where
the two differ: callbacks are always at passive level, there are always file objects, and the buffers of `METHOD_NEITHER` requests can be used,
because `WUDFRd.sys` has made copies.

A driver only gets as far in impersonating a program as both the program (`SECURITY_SQOS_PRESENT`) and the `.inf` file
(`UmdfImpersonationLevel`) allow.

### Drivers for UMDF 1 (`wudfx.dll`)

Version 1 of the user-mode framework looks quite different: a driver is a COM class, whose CLSID is in the `.inf` file (`DriverCLSID`), and gets
and implements COM interfaces. But behind the interfaces are the same queues, requests, I/O targets and memory objects. So `wudfx.dll` is a layer
above `wudfx02000.dll`, and each object of version 1 is the context of an object of KMDF. Queues, power states, cancellation and the order in which
objects go away are those of Microsoft's framework. `WUDFRd.sys` looks at `UmdfLibraryVersion` to decide what a driver gets. A stack can have
drivers for both versions.

What differs from version 2:
- The input and the output of a buffered request are two buffers, as in the host process of Windows, where the driver gets copies.
- With the locking constraint `WdfDeviceLevel`, the default, callbacks for queues, files and cancellation of a device don't run at the same time.
  `wudfx.dll` has its own lock for that; the one of KMDF doesn't cover the same callbacks.
- Queues with that constraint `None` are really parallel. A driver waits with functions of user mode that `ntoskrnl.exe` doesn't notice, so another
  thread goes on with the requests before a callback starts. A program that starts an asynchronous request still waits until the callback has returned.
- USB targets use `winusb.sys`, which the `.inf` file makes a lower filter of the device. `winusb.dll` does the work for programs and for `wudfx.dll`.
- Drivers may let their USB device sleep while it is idle. `wineusb.sys` reports the devices that can wake up the computer, and accepts the request
  for that, but never asks the driver to turn the device off: Linux suspends devices by itself.
- Co-installers that update the framework (`WudfUpdate_*.dll`) aren't called, and may be missing.

Many drivers for UMDF 1 are for smart card readers. Programs use these through `winscard.dll`, which on Windows asks a service. Here `winscard.dll`
opens the devices with the interface for readers itself (`reader.c`), and named objects tell the other programs about connections, transactions and the
protocol. That has consequences:
- If a driver allows only one open file, only one program at a time can use the reader.
- A program isn't told when another one has reset the card (`SCARD_W_RESET_CARD`).
- No service always waits for a card. Some drivers, `vpcd` for one, only notice a card while somebody waits, so a program has to be in
  `SCardGetStatusChange()` when the card arrives; most are.

The documentation lists the methods of the interfaces in alphabetical order. The real order and the IIDs are from the interface definitions that
Microsoft publishes for the metadata of the WDK (`microsoft/wdkmetadata`).

### HID minidrivers for the frameworks (`mshidkmdf.sys`, `mshidumdf.sys`)

A driver for a virtual or unusual HID device normally registers itself with `hidclass.sys`, which then takes over its driver object. The frameworks
want that object, too. So Windows has two small drivers that register with `hidclass.sys` and pass everything on, and the real one is a lower filter
below them. `mshidkmdf.sys` doesn't change the requests. UMDF drivers get no internal requests and can only use buffers whose size is known, so
`mshidumdf.sys` makes ordinary requests of them: the report and its number become the input and the output buffer, with the control codes
`IOCTL_UMDF_HID_*`.

The filters come from the `.HW` section of the `.inf` file or from its `AddFilter` directives; `setupapi` makes them properties of the device.

### Indirect display drivers (`iddcx.dll`, `indirectkmd.sys`)

A driver for a virtual or USB display is a UMDF driver with the class extension IddCx. It says which monitors there are, and gets the picture of
each through a swap chain. `wudfx02000.dll` binds `iddcx.dll` when a driver asks for it. `indirectkmd.sys` is only there because the `.inf` files
name it as a filter.

- `iddcx.dll` lists the monitors in a volatile registry key, and makes a section with room for a frame for each.
- `win32u` adds them to the right of the monitors of the display driver, which never gets to see them. Nobody else can show windows there, so every
  program copies the contents of such windows to a section, and draws their frames itself. Direct3D, Vulkan and OpenGL go through the window surface.
- `explorer.exe`, the owner of the desktop, has a thread for each of these monitors. It puts the windows together at the refresh rate, if something
  has changed, and moves windows back when their monitor goes away.
- `iddcx.dll` gives the frame to the driver, as a Direct3D 11 texture or in memory.

The documentation has the functions of IddCx, but not their places in its table. Most were found by running drivers; the code says which weren't.

Limits of UMDF:
- Drivers share a process, whatever `UmdfHostProcessSharing` says. If one crashes, the others of the same architecture go with it.
- A 64-bit prefix takes 64-bit drivers only, as Windows does. Programs can be of either kind.
- `UmdfKernelModeClientPolicy` isn't enforced, and activity IDs aren't kept.
- There are no companions (UMDF 2.23 and later), and IddCx is the only class extension; a driver that needs another one is refused, and its device
  has problem code 31.
- Indirect displays have no cursor and no wallpaper, and aren't used on a virtual desktop.

### Kernel streaming (`ks.sys`, `ksproxy.ax`)

Drivers for cameras are written with AVStream, the part of `ks.sys` that has the device, its filters and their pins, and calls the driver only for what is
special about it. The driver describes these with descriptors, and programs reach them as files: `\\?\...\global` is a filter, and a file that is opened
below it with a `KSPIN_CONNECT` structure as its name is a pin.

- The rest of `ks.sys` is for drivers that do this themselves: tables of properties, methods and events, object bags, queues that can be cancelled, clocks and
  allocators. `portcls.sys` has its own code for what it needs of that and wasn't changed.
- The frames of a pin are the buffers of its `IOCTL_KS_READ_STREAM` and `IOCTL_KS_WRITE_STREAM` requests. The driver has *stream pointers* to them, and
  can clone these to keep a frame while the others go on. A request is completed when no pointer is left at any of its frames. A request that is cancelled
  waits until the driver has unlocked its frames, and a clone that isn't locked is taken away with its cancel callback.
- The structures of 32-bit programs have other sizes. `ks.sys` converts the connection, stream headers and events; what follows a header is copied as it is.
- `ksproxy.ax` makes a DirectShow filter of such a device: `devenum.dll` lists the interfaces of the capture category whose `.inf` file names a filter
  (`CLSID` in `AddInterface`), as on Windows, and the filter has an output pin for each pin that gives data.
- A pin that streams keeps as many requests in the driver as there are buffers, starting with the first `Run()`, not in the paused state. When it stops
  it sets the pin's state before it waits for the requests, because drivers may keep their clones until then.
- A program that connects a camera to the preview and the capture pin gets a Smart Tee between them. That one has buffers of its own for each output now, and
  can change the format while it is connected.

Limits:
- No DMA: `KSPIN_FLAG_GENERATE_MAPPINGS` has no effect, and there are no adapter objects.
- The proxy only has output pins. Filters with inputs (transforms, renderers) can be used through `ks.sys`, but not in DirectShow.
- A time stamp is the time at which a frame arrives; the driver isn't told about the clock of the graph.
- `KsPinSubmitFrame()`, the default allocator, nodes that are opened, and bus enumerators (`KsCreateBusEnumObject()`) are missing.

### The stack of a device

A device has a driver for its bus, one for its function, and any number of filters above and
below that. They call each other directly, so all drivers of devices run in one process, one
for 64-bit and one for 32-bit drivers. `services.exe` recognizes them by the devices and device
classes in the registry that refer to them; every other driver gets a process for itself.

The filters of a class (`UpperFilters` and `LowerFilters` in its key) are attached to each of its
devices, and that includes devices that need no driver besides that of their bus, like those of
HID controllers. `ntoskrnl.exe` looks for devices before the system starts any service that is
started automatically, as Windows does; HidHide has a service that removes the filter again when
the driver isn't running by then.

A driver is unloaded when the last of its devices is gone. The next device gets the file that is there then,
so a program can bring its driver up to date without a restart.

The parent, the status and the problem code of each device are in its registry key. From there
the functions of `cfgmgr32.dll` and `setupapi.dll` that walk the device tree read them.

### File system filters (`fltmgr.sys`, `fltlib.dll`)

Files are not opened by a driver here: `ntdll` and `wineserver` do it with the system calls of
Linux. So there is no stack of drivers that a filter could join, and no place in the kernel where
it would see every file operation. Instead, `ntdll` asks the filter manager in a driver process
before an operation, and after it if a filter wants to know how it went. A mask in the memory that
all processes share says which operations any filter has registered for. If the bit isn't set,
which is always so without filters, that is all it costs.

`fltmgr.sys` does what it does on Windows: it calls the filters in the order of their altitudes,
gives each of them the parameters the way the ones above have left them, calls them again in the
opposite order afterwards, and keeps the contexts that they attach to volumes, instances, files,
streams, sections and open files. The operations are creating and opening, reading and writing, listing directories, querying and
setting information, including renaming and deleting, control codes, locks, creating a
section, flushing, and closing.

The work is done in the process of the program, so a filter's change to a parameter travels back in
the reply. The buffers stay where they are; a filter that looks into one gets its pages like any
driver gets the memory of a program. A read or write that a filter wants to see afterwards runs
with a private status block, and the program is told only when the filter is through.

Two operations can take as long as they like while the program does something else: waiting for changes in a
directory, and waiting for a lock with an overlapped request. The filter manager does those completely, in a
thread of its own for each one that waits, and the program gets the result when the filters have seen it. To the
program it is an operation of the file: events, completion ports, cancelling and the end of the thread or the
process work as without filters.

What a filter does with files itself (`FltCreateFile()`, `FltReadFile()`, `FltPerformSynchronousIo()` and so on)
is seen by the instances below the one that it does it for, and not by that one or those above.

If the process with the filters dies, programs carry on without them.

What differs from Windows:

* Filters see reads and writes, but not what a program does through a mapped file. They can refuse
  the mapping.
* All filters of one kind, 64-bit or 32-bit, share a process. Windows has no 32-bit filters on
  64-bit systems; here they can see how 64-bit programs open files, but nothing else that those do,
  because they can't reach their memory.
* The services that are part of Wine are not filtered. A filter that waited for one of them, while
  that waited for the filter, would never end.
* What other drivers do with files (`ZwCreateFile()`, `ZwReadFile()`), no filter sees, also not if a
  filter does it with a handle from `FltCreateFile()`. The same is true for `FltIsDirectory()`,
  `FltQueryInformationByName()`, `FltQueryVolumeInformation()`, the functions for quotas, security and
  extended attributes, files that are opened by their ID, `FltCreateNamedPipeFile()` and
  `FltCreateMailslotFile()`.
* A filter that manages oplocks itself (`FltOplockFsctrl()` and its relatives) never grants one.
* A program learns some milliseconds later about a change in a directory if a filter wants to see the
  result. When a directory is closed, the notifications that wait for it end before the filters hear
  that it is being closed.
* If a 64-bit and a 32-bit filter both want to see the same notification or the same overlapped lock,
  only the 64-bit one does.
* There are no transactions.
* A program that closes a file doesn't wait for the filters. They hear about it a little later, still
  in the context of the thread that had opened the file.

When a program closes a file, the filters are told by another thread. The program's next request to a file
that is filtered waits for that, because Windows does both one after the other, and filters rely on it.
Programs without a filter don't wait for anything.

### File system drivers

Here a driver does own the files. `wineserver` finds out that a name leads to a device of a driver,
behind a drive letter, a directory, `\\?\Volume{...}` or `\\server\share`, and sends the
request to the driver process: opening with everything that belongs to it, reading, writing, listing
directories, information about files and volumes, locks, control codes, notifications, security. There
is no Unix file behind such a handle, and nothing in `ntdll` tries to find one.

`ntoskrnl.exe` has what a file system expects around it:

* **Volumes.** A device for a disk has a volume parameter block. The first program that opens a file
  makes the system ask the registered file systems whether they know the disk. Those that only want
  to ask the disk itself reach its driver.
* **Worker threads.** Requests of different programs don't wait for each other; a driver may keep as
  many as it likes. A file that was opened for synchronous access is locked, as on Windows.
* **Sections and the cache manager.** A program that maps a file, or is started from it, needs memory
  that Linux can map. The first section of a file gets a temporary file, which is filled with the
  driver's data; what programs change there is written to the driver when they flush or unmap it. The
  cache manager's copy functions (`CcCopyRead()` and so on) use the same memory, so that mapped and
  read data agree. All sections of a file share it, and the driver's locks and callbacks are used in
  the order that Windows defines. Drivers can also map and pin parts of a file, which those for disks
  do with their metadata: they get views of 256 KB of the same memory, and a thread writes what they
  have changed a second later, or when they flush it.
* **The run-time library for file systems** (`FsRtl...`): locks, oplocks, notifications, names with
  wildcards, lists of the parts of a file on the disk, the names of files that were just replaced.
* **Shares.** `\Device\Mup` asks the registered network redirectors which of them knows a server and
  a share, and remembers the answer with the file. A share in the directory `dosdevices/unc` of the
  prefix comes first.
* **Links.** A driver can say that a file is somewhere else, with another name or with a reparse
  point. The search goes on there, on another driver's volume or in a Linux file system.

The mount manager (`mountmgr.sys`) deals with volumes of drivers: it gives them their names and drive
letters, remembers these by the volume's unique ID, and forgets them when the volume disappears. It
keeps a list of the directories on which volumes are mounted. The network providers that come with
file systems (`mpr.dll`) connect drives to shares, which is what `net use` does.

All file system drivers of one kind, 64-bit or 32-bit, share a process, because they share
`\Device\Mup`. Those for real disks need the devices of the disks instead. The service manager
recognises them by the functions that they import (nobody else asks whether the disk in a drive has
changed), and puts them into the process of the device drivers. Some, like WinBtrfs, are installed as
device drivers of the load order group "File System"; it looks at those as well. Drivers that don't belong to a device
come there too as long as such a file system is installed, because some of them make disks.

#### Disks (`diskfs.sys`)

Drivers that show an image file as a drive, like ImDisk's, only provide sectors. On Windows, the file
systems of the system read them. `diskfs.sys` has those for LSW. It's a file system driver like those
above, it uses the same functions of `ntoskrnl.exe` as foreign ones, and it runs in the same process
as the driver of the disk. It is loaded when a disk is opened that no other file system wants.

`main.c` has everything that doesn't depend on the format: the tree of open files, opening and
sharing, the cache and sections, renaming and deleting, listing directories, notifications, locking
and dismounting the volume. A file system (`fat.c`, `exfat.c`, `ntfs.c`, `iso.c`, `udf.c`) has functions that
find and list entries, and read, write, make and remove them. Below them, `disk.c` keeps the blocks
with metadata in memory. The order of the changes is chosen so that a disk that disappears in the
middle loses clusters rather than files: the volume is marked as in use before the first change
(exFAT, NTFS), and the entry of a file is written when it is closed or flushed.

NTFS (`ntfs.c`) needs more than the others. A file that is used has all its attributes in memory, and
its records are made anew when something has changed, with a list of them if there are several. The
indexes (directories, and the lists of reparse points and object ids that the volume has) are B-trees,
and a change to one of them first gets all the blocks that it might need, so it can't fail in the
middle if the disk is full. The journal isn't written: it is emptied, and the volume has the mark that
makes Windows check it if it isn't dismounted. If a journal still has something that must be done, or
if Windows is hibernated on the volume, it can only be read. Compressed files are read, and the parts
of them that a program changes aren't compressed any more. A file with several names (hard links) is
one `node` in `main.c`, with a `link` for each other name that somebody uses, because deleting and
renaming is about a name, and everything else about the file.

Security descriptors are in a file of the volume that has each of them once, and files have its number.
Checking one needs several requests to `wineserver`, so that is only done if the descriptor doesn't
allow everybody what the program wants. Files that Windows compresses for its own programs are reparse
points without contents, with the data in a stream. `ntfs.c` hides both, and `wof.c` has the
decompression. The first change to such a file writes its contents back as a normal file; if that
fails, for example because the disk is full, the file stays as it was.

A block that the disk doesn't take stays in the cache and is tried again, the program gets the error,
and the volume keeps its mark ("dirty") on the disk. Before a change the mark is written, and it is
cleaned when everything has been stored for a while. A thread's next request to a volume waits until the
files that it has closed are really closed, because file systems know the owners of their locks by thread.

`chkdsk.exe` only shows what `Chkdsk()` in `fmifs.dll` tells it. That works on the volume itself, without
the file system: it is locked first if anything is to be corrected, and mounted again afterwards. An index
of NTFS has nothing that the files don't have, so it isn't repaired, but made again as a whole. Whether a
drive belongs to a driver is asked with `FSCTL_ALLOW_EXTENDED_DASD_IO`, which only their file systems know.

Disks without a known file system can be opened as a whole, which is how `fmifs.dll` formats them. It
locks the volume, writes the new file system, the first sector last, and dismounts the old one. Before
that it makes sure that a driver of the prefix is behind the drive. The other drives are directories
of Linux, and nothing that a Windows program does may format the disk below them.

What differs from Windows, for all file systems:

* All of a file is read when it is mapped for the first time, not page by page.
* Programs notice changes to a mapped file that another computer makes only when the driver purges the
  cache.
* Shares can only come from the 64-bit or the 32-bit drivers, not from both at the same time.

#### Storage adapters (`storport.sys`, `scsiport.sys`, `disk.sys`, `cdrom.sys`)

A miniport is a driver that knows only how to handle SCSI commands. Everything else is in Microsoft's library
`storport.sys`: it is the driver of the adapter's device for the PnP manager, asks the miniport which units there are,
makes a device for each, queues the requests, and tells the miniport when something takes too long or goes away. LSW has a
library with the same functions for *virtual* miniports, those without hardware. The miniport's functions are called as on
Windows: `HwStorStartIo` with the lock or without it, depending on the synchronization that the miniport wants, and
completed requests are finished in a DPC, never inside of the miniport's call.

`scsiport.sys` is the same for older drivers: miniports for the library that Windows had before `storport.sys`, which many
drivers of virtual CD and disk drives use. Both are built from one source; `scsiport.sys` has the older functions and rules on top of
it. Such a miniport gets one request at a time and asks for the next one, with or without another one for the same unit
(`NextRequest`, `NextLuRequest`), and all of its functions are called with one lock, the timer's too. Commands with and without a
tag are never mixed on a unit. When a request takes too long, the miniport is told to reset the bus. If the miniport doesn't
fetch the sense data of a failed command itself, the library sends it the command for that. Units are found by asking every target,
and every logical unit of the targets that answer, who they are; `REPORT LUNS` is only for units that say that they know it.

A miniport says with `Parameters\PnpInterface` in its service's registry key that the PnP manager brings its adapters, as on Windows.
Without that it looks for them when it is loaded, once for each kind of bus, and says itself what it has found; those adapters appear as
devices `ROOT\<service>\0000` and so on. They have to be removed before the service can be stopped. The settings below
`Parameters\Device<n>` (`DriverParameter`, `InitiatorTargetId`, `MaximumLogicalUnit`, `DisableTaggedQueuing`, `DisableMultipleRequests`)
are used as well. `\\.\Scsi<n>:` counts the adapters of both libraries together.

There are no adapters with hardware here either: `ScsiPortGetDeviceBase()` returns nothing, reading a port gives all ones, and a bus has no
configuration data. A miniport that looks for a real adapter finds none.

`disk.sys` is the driver for units that are disks. It does what `disk.sys`, `partmgr.sys` and `volmgr.sys` do together on
Windows: `\Device\HarddiskN\DR0` for the whole disk, and a volume `\Device\HarddiskVolumeN` for every partition in the
table. The volumes are announced to the mount manager, which gives them letters, and the first program that opens a file
there lets `diskfs.sys` or another file system driver mount them. A disk without a partition table gets no volume, unless
it's a removable one, as on Windows. The numbers follow those of the disks of Linux, which no driver can write to. When a
program changes the table, only the volumes of partitions that have changed go away. `cdrom.sys` is the same program for
CD-ROM drives, which have no partitions.

When a disk goes away, the PnP manager sends the requests about it to the mounted file system first. It writes what it
still has in memory when the removal is an orderly one, and gives up the volume. For removable media, the file system asks
the drive at every open whether it still has the same medium.

What `disk.sys` knows about partition tables is in `ntoskrnl.exe` (`disk.c`), so that drivers for disks can use it with
`IoReadPartitionTableEx()`, `IoWritePartitionTableEx()`, `IoVerifyPartitionTable()` etc. The latter can restore one copy of a
GPT from the other.

#### Virtual disks (`vhdmp.sys`, `virtdisk.dll`)

`vhdmp.sys` is a virtual miniport for our `storport.sys`, like those of other vendors. `virtdisk.dll` opens its control
device and passes the image's path; the driver opens the file with the rights of the program, and all further work is done with
requests to that handle. An attached image is a unit of the adapter: `disk.sys` or `cdrom.sys` find it, look at its
partitions, and the volumes get letters and file systems as those of any other driver's disk. The driver keeps the formats
itself: block allocation tables, sector bitmaps for differencing disks, and for VHDX the log, which makes changes to these
tables survive a crash. Reads and writes are done by a thread of each image, never in the dispatch routine.

When the last handle is closed, an image is detached, unless the program wanted a permanent attachment. The file system
above has to write everything before, and programs expect to be able to delete or open the file as soon as `CloseHandle()`
returns. That's why there is `FILE_DEVICE_WAIT_CLOSE`: `NtClose()` of the last handle of a file on such a device waits for
the driver's `IRP_MJ_CLOSE`. The server gives the program a handle to wait for in the reply to `close_handle`. Other
devices don't have the flag, as programs could hang there when a driver does.

`diskpart` checks that a disk belongs to `vhdmp.sys` before it changes anything. Nothing else can be written to: the disks
of Linux have the same kind of names but no driver behind them that writes.

#### Disks of Linux (`mountmgr.sys`)

`sysfs.c` collects what sysfs and the database of udev have, which every user may read, and `harddisk.c`
answers requests from that. The disks themselves are never opened, so a mistake there can't damage one. A
drive is found on its disk by the device number of its directory; device mapper and Btrfs have numbers of
their own, so for those the slaves in sysfs and the source in `mountinfo` are followed. `ntdll` sends
`\\.\C:` to `mountmgr.sys` even if the user could open the block device, except for CD-ROMs, floppies and
loop devices.

### Registry callbacks (`CmRegisterCallbackEx()`)

The registry lives in `wineserver`, which can't call a driver either, so `ntdll` asks here, too: before
and after the operation, with the parameters, in the context of the program. A mask in the shared
memory has one bit for each driver process that has callbacks. Without any, that is all that is looked
at.

A callback can refuse an operation, do it itself, change its result, and attach its own context to a
key. What it does in the registry itself is only reported to callbacks with a lower altitude. If the
first callback lets an operation pass and the second refuses it, the first hears about the result and
the second doesn't, as on Windows.

What differs from Windows:

* `NtQueryMultipleValueKey()`, asking for the name of a key, and replacing and restoring keys are
  not reported.
* Operations in a transaction are reported, but `Transaction` is always `NULL`, and commit and rollback
  are not reported.
* What drivers do in the registry is only seen by callbacks in the same process.
* If a program ends without closing its keys, callbacks get their contexts back, but are not told that
  the keys are closed. The copy of a handle counts as a key of its own.
* 32-bit callbacks don't see operations of 64-bit programs that have their data beyond 4 GB.

### Signatures and security packages for drivers (`ci.dll`, `ksecdd.sys`)

Some drivers check who has signed a program before they let it do something. The functions for this, `CiCheckSignedFile()`,
`CiValidateFileObject()` and `CiFreePolicyInfo()`, aren't documented; ours follow what open source drivers expect from them.
They only report a signature as valid if it is:

* the digest of the file (SHA-1, SHA-256, SHA-384 or SHA-512) is the signed one, and the table of signatures is the end of the
  file,
* the signature is right, and so is what it says about its content,
* the chain of certificates ends in a root that the machine trusts (`LocalMachine\Root`, which includes those of Linux) and is
  valid for signing code, at the time that a verified time stamp says, otherwise now; and none of the machine's disallowed
  certificates is in it.

The best of several signatures counts. There are no lists of revoked certificates and no catalogs, so files of Windows that are
only in a catalog count as not signed. The roots for signed code come with
LSW, see the next section.

The functions say nothing about the system: there is no Secure Boot here, no code integrity policy, and nothing pretends that
there was.

`ksecdd.sys` gives drivers the security packages (SSPI) of `secur32.dll`. The contexts belong to the driver host. For accounts and
SIDs, it asks as the user of the program for which the thread works.

### Signatures of programs and installers (`wintrust.dll`, `crypt32.dll`)

`WinVerifyTrust()` tells a program who has signed a file, e.g. an updater before it starts what it has downloaded. A file is only trusted if

* its content has the signed digest: programs, and installers (MSI) with all of their streams, in newer signatures also their names, sizes and times,
* the chain of certificates is complete, ends in a trusted root, and each issuer was allowed to issue the next one,
* the certificate is for signing code and isn't in one of the stores "Disallowed",
* all certificates are valid now, or were at the time of a time stamp. Both kinds count, the older countersignatures and those of RFC 3161. They need a certificate for time stamps and a chain of their own.
  The time of the file doesn't matter, since everybody can change it.

Linux distributions only ship the roots for web sites. The ones that Windows trusts for signed code are published in the CCADB, a database that Mozilla runs for all browsers and systems.
`scripts/signing-roots.txt` names them, each with the SHA-256 of the certificate, and `scripts/fetch-sources.sh` downloads the certificates at build time.
Only what has one of these hashes gets into `share/wine/signing-roots.sst`. So a change on the server can't add a root, at most one is missing, which gives a warning.

These roots are for signed code and time stamps *only*. They aren't in the store "Root", where a program would find them, and `CertGetCertificateChain()` only trusts them if the caller asks for one of these two purposes and for nothing else.
A web site with a certificate from one of them is refused. Microsoft restricts some roots, and the list has these conditions, too:
`until=` a date means that only what has a time stamp from before is valid, `code<` a date that only certificates issued before count. The conditions also apply if the distribution has the root as well.

Without the file (it wasn't built in, or the server couldn't be reached) only the roots of the distribution count, and crypt32 says so once with a `fixme`. Many signed programs are not trusted then, but nothing is trusted that shouldn't be.
An own root goes into the store "Root" of the machine or the user, as on Windows.

A few files don't bring the certificate between their own and the root. As on Windows, it is downloaded from the address in the certificate, so these need the network the first time.

`scripts/signing-roots.py list` makes a new version of the list from Microsoft's report. It explains what else it needs.

Not there: lists of revoked certificates are only asked if the program wants it, as before, and an unknown answer isn't an error. Microsoft's own list of disallowed certificates isn't included.
Other signatures than the first one of a file aren't looked at (`ci.dll` does that). The digests of cabinet files aren't checked, which gives a `fixme`.

### Loading drivers without a service

Many tools that bring a driver along write its registry key themselves and call `NtLoadDriver()`.
`ntdll` checks that the program has the privilege to do so (`SeLoadDriverPrivilege`, which has to be
enabled first) and passes the name of the key on to `services.exe`, because that is where it is decided
which process a driver runs in. The driver becomes an entry in the list of services only when somebody
creates a service with its name.

`services.exe` waits 10 seconds for a process with drivers (`ServicesPipeTimeout`). A driver that needs longer goes on if it
shares the process with others: the process reports it when it is loaded, and it can be stopped like any other then. The answers
of a process come in the order of the commands; the ones that nobody waited for are read before the next command.

### USB devices (`wineusb.sys`, `usbccgp.sys`, `winusb.sys`)

`wineusb.sys` stands for the USB host controller. It gets the devices from Linux through
libusb, which works on `/dev/bus/usb`, and makes a device behind a root hub of each. Drivers
send it the same requests (URBs) as on Windows: control, bulk, interrupt and isochronous
transfers, choosing a configuration or another setting of an interface, resetting a pipe or the
device. An interface is taken from its Linux driver when somebody sends something to it, and
given back afterwards.

`usbccgp.sys` divides a device with several functions, so that each can have its own driver. Which
driver that is follows from the `.inf` files that have been installed, or from the device itself:
Microsoft's descriptors (versions 1.0 and 2.0) can ask for WinUSB. `winusb.sys` and `winusb.dll`
are for these, and for the programs that talk to a device on their own.

Audio, storage, printers, network adapters and the like stay with Linux, whose sound system, file systems
and network programs see anyway. The devices are in the list of devices, without a problem.
HID devices and game controllers come from `winebus.sys`, not from here.

A bulk or interrupt pipe of WinUSB has a queue of its own, so that a program can wait for data in
one pipe while it writes to another. Isochronous transfers start as soon as possible, since Linux
doesn't let programs choose the frame.

Drivers of others can sit above the hubs and devices. A filter of the class `USB` gets each controller and hub in
`AddDevice`; it finds the devices with `IRP_MN_QUERY_DEVICE_RELATIONS` and attaches to them before their own drivers do.
`URB_FUNCTION_ABORT_PIPE` ends after the transfers of the pipe. `IOCTL_INTERNAL_USB_CYCLE_PORT` only resets the device,
it doesn't go away and come back.

### Devices on a USB of their own (`hidusb.sys`, `xusb22.sys`)

Real controllers come from Linux, by way of `winebus.sys`. A Windows driver can create devices
too: ViGEmBus is a bus whose devices speak USB, and expects the drivers that Windows has for
them. `hidusb.sys` serves HID devices, `xusb22.sys` Xbox 360 controllers. They keep eight
requests for input in the pipe, since a driver may drop what comes in when there is none.

When a program cancels a request with `CancelIoEx()`, the function returns after the driver's
cancel routine has. Programs with their `OVERLAPPED` structure on the stack depend on that.

### Keyboards and mice (`kbdclass.sys`, `mouclass.sys`, `kbdhid.sys`, `mouhid.sys`)

Input of the host comes in through the display driver and goes to the server, which gives it to the programs. The device
stacks that filters expect are there all the time, with `\Device\KeyboardClass0` and `\Device\PointerClass0` on top and
the port drivers (`kbdhid.sys`, `mouhid.sys`) below, connected by `IOCTL_INTERNAL_KEYBOARD_CONNECT` and
`IOCTL_INTERNAL_MOUSE_CONNECT`. But input only goes through them while a driver that isn't ours takes part: as a filter of
the class or a device, attached to one of the class devices, or with a pointer to one of the driver objects, whose
functions it may replace. Then an *input port* is enabled in the server, which gives the input of the hardware to our
drivers instead of the programs. What can be read at the top of the stack goes back to the server, marked as filtered, and
from there to hooks, raw input and the programs. If nobody takes the input for two seconds it goes to the programs as
before, so that a broken filter can't lock the user out.

Limits:
- A filter that doesn't use the usual names runs in a process of its own, where it doesn't see the class drivers of others.
- While a filter is installed, buttons that are pressed outside of Wine's windows don't get to raw input in the background.
- The first key after a driver has attached to `\Device\KeyboardClass0` may go past it, as on Windows.
- On Wayland the pointer can't be moved freely; a filter that changes movements only changes what programs see.
- Existing prefixes get the new drivers with the second start after an update.

### Network drivers (`ndis.sys`)

`ndis.sys` is the library that drivers for network adapters (miniports) are written for. For each
adapter that a driver starts, it creates a TAP interface, or a TUN interface if the adapter
carries IP packets without Ethernet headers. What Linux sends to the interface goes to the driver as if Windows'
own network protocols had sent it, and what the driver receives goes to Linux. So there is one network, that of
Linux, and all programs use it. The interface has a carrier while the driver says that the medium is
connected, and Linux ignores its routes otherwise.

Drivers for NDIS 4 and 5 are adapters of the new kind to everything else. `miniport5.c` registers them as such, with
functions that translate: lists of frames to packets, received packets or pieces of frames to lists. It also does what NDIS
did for these drivers and later versions leave to them. Calls into a driver come one at a time unless it says that it doesn't need
that ("deserialized"), frames wait when it has no place for them, and it is asked every two seconds whether it hangs, and reset if so.

Intermediate drivers (`intermediate.c`) are both: a protocol for the adapters below, and a miniport with adapters of its own.
Those have devices like others, but they start when the driver says so, not when the device does, because
they need something below them. The driver has two services on Windows, one for each side, with the same file. Both sides need the same instance
of it, so it is loaded only once, and services with the same image are started in one process.

A driver is the same for all of its adapters. A new version of it can only be loaded when all of them have let go of the old one,
so `UpdateDriverForPlugAndPlayDevices` stops them all before it installs the first one.

Some drivers want to know which multicast groups the computer has joined, because the program behind them asks (ZeroTier's
does, to join them in its own network). Linux doesn't report changes of that list, but it announces them on the interface
itself, with IGMP or MLD. So `ndis.sys` reads the list again whenever such a packet comes along.

Making an interface takes a right that programs shouldn't have. `lsw-net` (`tools/lsw-net.c`) can be given it, a
small program that only knows a few commands, for interfaces that it has made itself, and only
for the process that has the file of the interface. The exceptions are `lsw-net capture`, which is about the packets of all
interfaces (see "Packets for drivers" below), `lsw-net frames` for protocol drivers and
`lsw-net divert` for filter drivers.

What Windows keeps about an adapter is in the registry, and its name, type and GUID also in the
alias of the Linux interface (`ip link` shows it), where `nsiproxy.sys` in another prefix finds them, too.
`iphlpapi.dll` sends changes of addresses, routes, neighbours, the MTU and name servers to `ndis.sys`, which
applies them with `lsw-net`:

* Windows adds the metric of the interface to that of a route. A route that has the best metric on Windows gets one
  that is at least as good as those that Linux has for the same destination, and goes in front of them.
* VPN clients add a route to their server through the adapter that is used now, before they send everything else
  into the VPN. That is the only change to other interfaces that is possible: `lsw-net` asks the kernel how it reaches
  the server, and adds a route that says so.
* `ndis.sys` has a DHCP client of its own for Ethernet adapters, because adapters like that of OpenVPN bring a
  DHCP server along that answers nobody but Windows.
* Name servers go to systemd-resolved, for the interface. If there is a route to everything through the interface, all
  names are asked there. Without systemd-resolved they are only shown.

Protocol drivers, such as the ones of WinPcap, bind to network adapters. The adapters that they find are the Ethernet
interfaces of Linux, whose drivers have nothing to do with Windows. So `ndis.sys` answers what a driver asks of its adapter (the
"OIDs") itself:

* `lsw-net frames` opens a packet socket for one interface and hands it over. The socket gets no frames until the driver
  has set a packet filter; the filter becomes a program (BPF) in the kernel, so that frames that nobody wants cost little.
* Linux joins small packets to large ones before a packet socket sees them, and leaves checksums and VLAN tags to the
  network card. The socket says so, and `ndis.sys` splits and completes them, because drivers expect what was on the wire.
* A process of a driver has one thread for each interface that is in use, and passes frames on in batches.
* The driver sees what it has sent itself where Windows would show it. Linux's own network protocols don't.
* Drivers for NDIS 5 get packets and buffers of the old kind. `protocol5.c` makes them from those of NDIS 6.

Filter drivers ("light-weight filters") are between an adapter and all that uses it. Here that includes Linux:

* `lsw-net divert` makes two TAP interfaces for an interface, one for the frames that arrive there and one for those that are
  sent, `lswi2.1` and `lswo2.1` for the first drivers of interface number 2. Small programs (BPF, attached with TCX) lead the frames there
  before anything else in Linux sees them. What the driver passes on is written to the same TAP interface, and leads back to
  where it was taken. All of it belongs to file descriptors, so if the driver's process ends, the frames go the usual way again.
* Each frame that comes back has a mark with a number. So several processes can have drivers for the same interface, one
  behind the other, and a frame doesn't get to a driver twice. Protocol drivers only take frames that have been through all.
* In `ndis.sys`, `filter.c` has the stack of the drivers of one process. All go through it: frames in both directions, requests (OIDs) down
  to the adapter, and changes of the link up from there. When a driver comes or goes, the others are paused as on
  Windows, and the frames that arrive in the meantime wait in the kernel.
* The registry says where in the stack a driver wants to be (`FilterClass`). Without that, a new one is above the others.
* Linux cuts large frames up and completes the checksums before a driver sees them, because the TAP interface can't do that.

Before NDIS 6, a filter was an intermediate driver, too: a protocol that opens an adapter, with one adapter
on top that everything else uses in place of the first. The network on top is the one of Linux here, so the second
adapter would need an interface that takes over addresses and routes of the first one. Instead, `filter5.c` makes the driver one of the filters of
the adapter below. What a light-weight filter gets from above is sent through the driver's adapter, and what
comes from below arrives at its protocol. The adapter on top has neither a device nor an interface. The driver is recognized by its component in the registry
(`Characteristics` has `NCF_FILTER`), and is started with the system, because there is no device that would start it.

Drivers that start with the system may do so before `nsiproxy.sys`, which knows the network interfaces. `ndis.sys` then tries again every 50 ms
until it is there.

Drivers of both kinds are parts of the network configuration, which `netcfgx.dll` keeps in the registry where Windows has it.
Setup programs use its COM objects (`INetCfg`), and so does `netcfg.exe`:

* A component (an adapter, protocol, service, filter or client) says in its INF file what it offers to those above it, and what it needs
  below (`UpperRange`, `LowerRange`). From that follow the binding paths, from the top down to an adapter.
* A path can be disabled. This is written to the key `Linkage\Disabled` of the driver's service. `ndis.sys` watches
  the configuration, and binds or unbinds the driver while it runs.
* A component can bring a DLL whose object hears about its installation, its removal and each new path, and
  can disable paths.
* The interfaces of Linux are in there as adapters that nobody can remove, and Linux's IP as TCP/IP, with the names that programs look for.

If the driver of WinPcap or Win10Pcap is installed, programs use the `wpcap.dll` that came with it. Otherwise they get Wine's,
which uses the libpcap of Linux and needs the rights to capture itself.

Wintun, the driver that WireGuard's authors wrote and that many VPN clients use, has more in common with a program
than with a network card. It needs a few things that are useful elsewhere, too:

* Software devices (`SwDeviceCreate()`). `wineswd.sys` is the bus that they are on. A device goes away when
  the program that made it closes its handle, or crashes.
* Queries for device objects (`DevCreateObjectQuery()`), which report interfaces as they come and go, with all
  of the operators that filters can have.
* Private namespaces (`CreatePrivateNamespace()`): directories of named objects that only processes with certain
  SIDs can find. Programs in different sessions and prefixes don't share them.
* Memory that the driver and the program have at the same time. The packets are in two rings of up to
  64 MB, and both sides watch the indices without telling each other. A driver has its own process here, so usually
  the memory that it locks is a copy, which is compared and updated when the driver waits. When a driver maps 64 KB or more
  of private memory, its pages are replaced by shared ones instead, while the program runs: a thread that
  writes to them in that moment waits until that has happened, and doesn't notice.

`netsh interface`, `route`, `arp` and `ipconfig` work on the same functions as programs do, because many VPN clients run them
instead of calling the functions. Routes that are added with `route -p` are kept in the registry, and `ndis.sys` adds them
when the adapter starts.

The Windows Filtering Platform, which firewalls and VPN clients use directly (`fwpuclnt.dll`), has its engine in a service
as on Windows (`dlls/bfe`, the Base Filtering Engine), which starts when the first program needs it. It keeps the
providers, sublayers, callouts, provider contexts and filters, with sessions, transactions, notifications, access rights and
the objects that outlive a restart, and it knows the layers of Windows with their fields, so filters are checked and
weighted as there.

Filters take effect in the wineserver (`server/wfp.c`), which all sockets of Windows programs go through. The engine
translates the filters of the layers that decide what a socket may do (`FWPM_LAYER_ALE_*`: bind, listen, accept, connect, for
IPv4 and IPv6) into a flat list, sorted in the order in which they are evaluated, and hands it over in one piece. The server
looks at it when a program binds a socket, listens, accepts, connects or sends a datagram to a new address, and remembers
which datagram conversations it has allowed, so that answers get through. When the list changes, connections that are no
longer allowed stop until they are allowed again. Without filters, all of this is one comparison.
Programs send and receive on connections that are allowed without asking the server; it tells them in shared memory
when that ends (see "Fewer requests").

This covers less than on Windows:

* Only sockets of Windows programs in the same prefix are filtered. Linux programs, name lookups (the resolver of Linux does
  them) and pings are not.
* It is no security boundary. A Windows program is a Linux process and can make system calls of Linux.
* Filters for single packets only have an effect while a driver has a callout, see below. Those in the remaining layers are
  kept but have none; a message in the log says so.
* A filter with a callout blocks if its driver isn't there, unless its flags say otherwise. That is the rule of Windows.
  If it is there, it is asked; see "Connections for drivers" below.
* Linux has already accepted a connection when the filters see it. If they block it, the other side sees a connection that
  is closed at once, and not one that nobody answers.

#### Network drivers for the framework (`netadaptercx.sys`)

Newer network drivers are written for KMDF and its class extension NetAdapterCx: the driver has the device, says what
its adapter can do, and exchanges packets with the system through rings in memory instead of lists. `wdfldr.sys` loads
`netadaptercx.sys` when a driver asks for it. It is a driver of its own to both sides:

- To the framework it is a class extension. It adds its data to the driver's devices as contexts, and follows their
  life with the same functions as a driver would.
- To `ndis.sys` it is a miniport for NDIS 6.30. An adapter that a client starts is registered there with the client's
  name, address, speed and registry key. So interfaces of Linux, DHCP, filters, protocols and `nsiproxy.sys` see no difference.

Each adapter has a queue for sending and one for receiving, and each queue a thread that calls the driver's `EvtPacketQueueAdvance` until there
is nothing left to do, then switches on the driver's notification and waits.

- A frame that is sent is described by fragments that point into the memory of its MDLs. If it has too many parts for the
  driver, or if the driver wants gaps or an alignment that they do not have, it is copied.
- For receiving, the buffers belong to the system or to the driver, which then gets each back when the last user is done with it.
- Optional data for packets and fragments ("extensions") is found by name. Those for virtual addresses, MDLs, checksums and the return context of buffers
  exist; asking for others fails, or finds nothing.

It is an own implementation. Microsoft publishes its source under the MIT licence, but not the
headers that it needs from Windows, among them those of the engine for its state machines and of about 30 private functions of Microsoft's `ndis.sys`.

What drivers call has no names, only places in a table. The places in the source without a remark are certain, because ovpn-dco
calls them and works. The others are marked with `unconfirmed`. A driver that calls an unknown one gets an exception, and the log says so
(`WINEDEBUG=err+netcx`).

There is no DMA, because an adapter with real hardware needs the module's access to it, and nobody has tried one.

An adapter is in IP's table of interfaces as soon as it is there, not only with its first address (`nsiproxy.sys`): programs like WireGuard for
Windows wait for that before they configure it. `ndis.sys` also makes devices and registry keys for the interfaces of Linux; it tells them apart by their GUID,
which ends in "NetDev" in ASCII, and leaves everything else to the adapter's driver and its installation.

#### CNG for drivers

OpenVPN's driver encrypts with CNG at DISPATCH_LEVEL. `cng.sys` passes everything on to `bcrypt.dll` in the driver's process.
That is a pure Windows library with Microsoft's SymCrypt (`libs/symcrypt` of Wine) in it, so no call leaves the process or goes to Unix code.

#### Packets for drivers (`fwpkclnt.sys`)

A driver can register functions, callouts, that are asked about each packet which matches a filter. Packet filters like WinDivert
consist of little else: they take packets out, let a program look at them, and send them again, changed or not.

`fwpkclnt.sys` is the library that such drivers use, and runs in their process. It gets the filters for the layers of IP packets
from the engine, sorted, and evaluates them for each packet with the rules of Windows: which sublayer is asked first, who may
overrule whom, what it means to "absorb" a packet. The functions of `ndis.sys` for network buffers do the rest. A function
that changes filters returns when the processes of drivers use the new ones, because programs rely on that.

The packets come from Linux. `lsw-net capture` makes a table for nftables that sends the packets of the layers in question to a
queue, passes them on through a socket, and returns what the driver decided. Details that matter:

* The table belongs to the socket of `lsw-net`, so the kernel removes it when that ends, for whatever reason. It lets packets
  through when nobody reads the queue, and `lsw-net` does that when a driver doesn't answer for two seconds. A driver that hangs or
  crashes doesn't take the network away.
* A driver that wants to change a packet blocks it and sends another one. For 100 ms, `lsw-net` keeps the packet that was
  blocked, and if a similar one is sent, the first one continues with the new contents. So the kernel still knows which
  socket and connection it belongs to. Otherwise the packet is sent with a raw socket. If it is one that is to be received, it is written
  to a TUN interface, and traffic control moves it to the interface that the driver has named.
* Packets that a driver sends are shown to the callouts again, as on Windows, with the note that they are its own.
* It is about the network namespace that LSW runs in, and all programs there, not only those of Windows.

Antivirus software and parental controls often want what is inside: the segments of TCP, datagrams, and ICMP messages. The
layers for transport protocols and for datagrams are further stations of the same packets (`classify_layers()` in `packet.c`).
A packet that comes in goes through the layers for IP, the transport protocol and datagrams, and one that is sent takes the
opposite way. The first callout that blocks it ends this. On Windows the data of a packet starts somewhere else in each layer,
and drivers count on it, so `fwpkclnt.sys` moves the start.

* With each packet comes a handle of the socket and of the conversation (flow). The wineserver finds them by the addresses
  and ports; `transport.c` remembers the answers, as asking for every packet would take long. Sockets of Linux programs have
  a handle too, but no flow.
* A driver can attach data to a flow when it is established, and gets it back with each packet. That takes place in another
  thread, so the first packet of a flow waits until the driver has been told about it, for 200 ms at most.
* What a driver sends in these layers has no IP header. It gets the one of the packet that it is a copy of, or a new one, and
  correct checksums. `FwpsConstructIpHeaderForTransportPacket0` makes a header for packets that are to be received.
* Packets inside the machine come by twice, when they are sent and when they are received. The layers for IP only
  show the first, as described above.
* A driver may send a datagram of a program to another address. The answers from there belong to the program's socket, and
  are a flow of their own.

Supported are the layers for incoming, outgoing and forwarded IP packets, for transport protocols and datagrams, version 4 and
6, and those for sockets and connections and their data (next sections). **Not supported** are the layers for ICMP errors,
for packets that Windows throws away, for frames (`MAC`) and for virtual switches. Such callouts can be registered but aren't
called; a message in the log says so.

What it costs: with WinDivert's example that takes out and sends again every packet, the round trip of a small
packet between two ends in the same machine took 2.7 ms instead of 0.03 ms, and TCP reached 1 to 5 MB/s. That was in a virtual machine
without the module, and is a rough indication.

#### Connections for drivers

Application firewalls and the split tunnelling of VPN clients want to know which program makes a connection, and decide about it
or lead it elsewhere. Their callouts are in the layers that belong to sockets (`FWPM_LAYER_ALE_*`): bind, listen, accept, connect,
redirection of bind and connect, established flow, release of a port and end of a socket.

These filters are evaluated by the wineserver, together with those of programs. When it comes to one with a callout, it leaves a
question for the process that has the driver, and the operation of the socket waits. `fwpkclnt.sys` (`socket.c`) fetches the
question, calls the driver with the values and metadata of Windows, and sends the answer back. The server then evaluates all
filters again from the start with the answers that it has so far, because the list can have changed meanwhile.

* The wineserver never waits itself. A program that connects without blocking gets `WSAEWOULDBLOCK` as usual, and datagrams are
  held back in their order.
* A driver can take its time (`FwpsPendOperation0`, `FwpsPendClassify0`). When its process ends, the filters work as if it had
  never been there.
* Things that can't be prevented, such as the end of a connection, are only reported, and nobody waits for the driver.
* Drivers want to see the first packet of a connection that comes from outside, and give it back when they have decided. There is
  none to be had for a socket of Linux, so `fwpkclnt.sys` makes one up from the addresses. If a driver keeps it, it gets two more,
  like on Windows, where the other side would send them, and then the connection is refused.
* A connection that a driver redirects goes to the new address, and the program is told the old one. The program that gets the
  connection can ask where it was meant to go (`SIO_QUERY_WFP_CONNECTION_REDIRECT_CONTEXT`), and make its own one without being
  redirected again (`SIO_SET_WFP_CONNECTION_REDIRECT_RECORDS`).
* A socket that connects without a port of its own gets one before the drivers are asked, if there are any, because they recognize
  the connection's packets by it later.

* When a driver has delayed something and says that it can go on, it is asked again before that function returns
  (`FwpsCompleteOperation0`). Drivers rely on it, Microsoft's sample `inspect` among them.

What is different from Windows: datagrams to changing addresses aren't redirected, only those of connected sockets. As for all
filters here, only the sockets of the prefix's Windows programs are seen.

#### Data of connections for drivers

Antivirus software and parental controls read what goes through a connection, and change it. Their callouts are in the layers
`FWPM_LAYER_STREAM_V4` and `V6`. They see the data in order, without packets, and say for each piece: pass it on, drop it, wait
for more, take a break, or end the connection. They can also insert data of their own (`FwpsStreamInjectAsync0`).

When a TCP connection of a Windows program is established and a filter with such a callout matches it, the wineserver makes a
pair of Unix sockets. The program gets one end instead of the connection. The process with the driver gets the other end and the
connection, and `fwpkclnt.sys` (`stream.c`) passes the data on in both directions, through the callouts. So neither packets nor
sequence numbers have to be changed, and a program that isn't concerned doesn't pay for it.

* The wineserver keeps the real socket for what belongs to the connection: addresses, options, the state of TCP. Programs don't
  see that they have another one.
* Each filter has a queue of data that it still has to look at. What a callout inserts goes behind its own filter, so that those
  with less weight see it as well. A callout that asks for more data gets up to 8 MB at once.
* The end of the data, a reset and urgent data are passed on as such. The program can close its socket while there is
  data on the way.
* If filters belong to drivers in different processes, the data goes through one after the other.
* When a driver is unloaded, its connections go on: a small process that remains copies their data until they end. It can't tell
  the program about a reset any more; the program sees an ordinary end. If the driver's process crashes, its connections end.

What is different from Windows: only connections that begin while the filter is there go through the driver. Of the metadata,
there is only the handle of the flow. With drivers in several processes, outgoing data goes through them in the reverse
order. Sending and receiving at the end of a program is a little different, because data that the program has sent is already
out of its hands when it is with the driver.

#### Windows Firewall

The Windows Firewall is a user of these filters, as on Windows. Programs add, change and look up its rules through its objects
(`HNetCfg.FwPolicy2` and the older ones) or with `netsh advfirewall` and `netsh firewall`; installers and VPN clients do that,
and many give up when it fails. The rules are in the registry where Windows has them. The service `MpsSvc` (`dlls/mpssvc`)
watches them and makes filters of those that block. It only runs when there is something to block.

There is one difference on purpose: Windows blocks connections from outside by default and asks the user when a program
listens for the first time. Here they are allowed by default, since nothing would ask. If a program or the user sets the default
action to "block", it is enforced, and then the rules that allow something count, too. Rules for a service, for packages, for
certain ICMP messages or for authenticated connections have no effect.

#### Sockets for drivers (`netio.sys`)

Drivers don't have Winsock, but Winsock Kernel (WSK). WireGuard's driver for Windows sends and receives its encrypted packets
with it. In LSW these are sockets of Linux that belong to the process of the driver. They don't go through wineserver, so
filters and the rules of the Windows Firewall don't apply to them.

WSK never waits: each function takes a request (IRP) and finishes it later. What Linux can do at once is finished at
once. For the rest there is one thread for all sockets of a driver host, which waits with `epoll` and also calls the functions
that the driver has registered for data, connections and ends of connections. Datagrams are sent and received many at a time
where Linux and the driver allow it.

`netio.sys` has the functions of `iphlpapi.dll` for drivers, too: interfaces, addresses, routes, and notifications
about them. `WskSendEx` and `WskReceiveEx` are missing.

The Network Module Registrar (NMR), also in `netio.sys`, connects network modules with each other: drivers register as a client or
provider of a programming interface, and each client is attached to each matching provider, no matter which of them comes first.
Winsock Kernel is such a provider, too, so a driver can use it either with `WskRegister()` or by registering as a client of it. The
registrar only knows the drivers in its own driver host. Drivers of the same load order group and the same width share one, others don't see
each other.

What is missing: intermediate drivers and filter drivers for NDIS 5, addresses that an adapter gives itself (169.254.x.x), and IPv6 addresses that are kept when the adapter is started again. Adapters of
network cards need interrupts and DMA, so their drivers don't work at all.

### Serial ports (`msports.dll`)

A port that a driver makes, like those of com0com or of USB adapters, needs a number. `msports.dll` keeps a list of the numbers
that belong to a device, whether it is there or not, in the registry where Windows has it. When a device of the class "Ports" is
installed, it gets the first free number, and gives it back when it is removed. `mountmgr.sys`, which gives numbers to the ports
of Linux (`/dev/ttyS0`, `/dev/ttyUSB0`), leaves out those that are taken.

### Classes of the Windows Runtime

`dlls/appxdeploymentclient` has the parts that all of them need, and other modules take the source files with `PARENTSRC`:
`object.c` (`IInspectable`, weak references, activation factories, events, simple properties), `result.c` (asynchronous
operations), `vector.c` and `map.c` (lists), `wait.c`.

Pictures (`Windows.Graphics.Imaging`) are in `windowscodecs.dll`, as a layer over its codecs. An encoder only remembers what it
gets; the frame is written by `FlushAsync()` or `GoToNextFrameAsync()` in a thread of the pool. `metadatawriter.c` makes the Exif
segment of a JPEG file from the metadata.

The clipboard (`windows.applicationmodel.datatransfer.dll`) is the normal one: the content of a package is put there as soon as
the program sets it, and only what a program makes on request waits until somebody asks. The windows for that and for notices
about changes belong to the thread that has called, if it has a single-threaded apartment. Otherwise each has a thread of its own, so
that a handler that waits for a lock of the program can't block the clipboard.

`cryptowinrt.dll` leaves all computations to `bcrypt.dll`. What it has itself are the names of the algorithms, the counter modes for
the derivation of keys (SP 800-108 and SP 800-56A), and a small reader and writer for DER, as `bcrypt.dll` has no functions for PKCS #1,
PKCS #8 and X.509. `vaultcli.dll` keeps the passwords of a `PasswordVault` as generic credentials of the credential manager
(`WindowsRuntime:<length>:<resource>/<user>`), so they are as safe as all others that programs keep there, and no safer.

`windows.web.http.dll` sends requests with `winhttp.dll`, in threads of the thread pool. WinHTTP is only used for connections, TLS,
decompression and logins. Redirects, cookies and the choice between a known length and `chunked` are its own, as programs can look at
them and change them. A blocked call of WinHTTP can't be ended from outside, so cancelling an operation completes it at once, while the
thread ends later without anyone noticing. A program that wants to check certificates itself must see them before anything is sent.
WinHTTP has no such step, so there is a `HEAD /` without any data before the real request, which then uses the same connection.

Programs ask for sensors, vibration motors, Bluetooth and the like at their start. They handle that there are none, but not always that
the class is missing. So the classes are complete: `GetDefault()` gives NULL, lists are empty, `IsSupported` is FALSE, and watchers for
Bluetooth stop at once with the error `RadioNotAvailable`. Real functions are behind MIDI (over `winmm.dll`) and the battery.

`ApiInformation` says that members of classes exist only if the class is in the table `complete_types` of `dlls/wintypes/main.c`; the table
`missing_members` has the exceptions. Classes belong there only if all their members work, because programs leave out what they are told
is missing.

### Installing drivers (`setupapi.dll`, `newdev.dll`, `pnputil.exe`)

A driver package goes into the driver store (`C:\windows\system32\driverstore`), from where
devices that show up later get their driver; the copy of its INF file in `C:\windows\inf` is called
`oem<n>.inf`. Of the drivers that match a device, the one with the best match gets it, then
the newest one. When a driver is removed, its devices get the next best one.

An INF file can have different drivers for different versions of Windows
(`%Maker%=Models,NTamd64.6.1,NTamd64.10.0...17763`). `setupapi.dll` compares all parts, the
architecture, version, product type, suite and build, with the Windows version of the prefix. A package
that needs a newer Windows than that finds no device; `lsw winecfg` can change the version.

Devices can be given another driver, disabled, enabled, restarted, removed and looked for again while the
system runs. Those that have no parent, like most virtual ones, belong to a service that is started
and stopped. A device behind a bus lives in the process that has its bus driver. That
process has a control device (`\Device\WinePlugPlay` and its process ID), and the registry says for every device
which one it is, so that `setupapi.dll` in any program can ask it. The drivers are asked first, as on
Windows: while a program has the device open, or one behind it, nothing happens, and the
program that wanted the change hears that the computer has to be restarted.

A virtual device whose driver can't be loaded is present nevertheless, with a problem code, as on Windows. Uninstallers look
for their devices that way, and would leave them behind otherwise.

Devices of `winebus.sys` (controllers and other HID devices from Linux) can't be restarted yet, because their
bus driver forgets them when they are stopped. A new driver for them takes effect the next time they show up.

`pnputil` has the commands of Windows 11 for drivers and devices, and the older options.

### Why not in the Linux kernel?

Windows drivers are written for one kernel with its own memory layout, scheduler and
structures. A bug in one would crash Linux, and any program could load one and own the
machine.

### `/dev/lsw-hw`

The interface (`include/uapi/lsw_hw.h`) has one operation for ports, PCI configuration space
and MSRs, and `mmap()` for device memory. What the module refuses at every level:

* RAM, persistent memory, and the registers of interrupt controllers, IOMMUs and the HPET,
* writes to MSRs that decide where the kernel is entered, what it may execute and where the processor or
  a hypervisor writes to memory, to the interrupt controllers, the timer, the DMA controllers and the reset port,
* writing to tables of the firmware (ACPI) and to its code, which the kernel runs. They can be read.
* **devices that do DMA** (bus masters), and turning that on. Drivers are given made-up
  physical addresses for their memory. A device that was told to write there would write to
  the memory of somebody else.

Whether a device does DMA is checked when its memory is mapped. Who can open `/dev/lsw-hw` is up to
the permissions of the file: only root, unless the administrator changes them.

The index registers of the PCI and CMOS ports (`0xcf8`, `0x70`) exist once per open file, so
that a driver and the kernel, or two drivers, do not disturb each other between selecting a
register and using it. MSR writes taint the kernel, and kernel lockdown applies.

## Direct3D

DXVK and vkd3d-proton are installed in `lib/wine/dxvk` and take the place of Wine's
OpenGL-based Direct3D for all programs. `LSW_WINED3D=1` brings the latter back,
for machines without a Vulkan 1.3 driver. Shaders that programs compile at run time
with `D3DCompile()` go through vkd3d's HLSL compiler, which LSW updates to a
newer version than Proton has. `patches/vkd3d` adds arrays of resources in shader model 5.1 with indices that are
only known at run time; programs that use wgpu with Direct3D 12 don't start without them.

Games get DLSS and Reflex through NVAPI, the interface of NVIDIA's driver for Windows. dxvk-nvapi provides it on top of
DXVK and vkd3d-proton. Programs conclude from the files in `system32` which card there is, so its DLLs are not builtin
ones that every program finds, but in `lib/wine/nvapi`. When the launcher (`tools/nvidia.c`) sees the kernel driver of an
NVIDIA card, proprietary or not, it makes links to them in the prefix, and to the loader of DLSS (`nvngx.dll`), which is
part of the proprietary driver (`nvidia/wine` next to `libGLX_nvidia.so.0`), and tells DXVK not to disguise the card as
one of AMD. Without such a card it removes the links. Files in their places that are not such links stay.

`patches/dxvk` has these changes:

* DXVK gives up on a graphics card that takes longer than five seconds, and most programs crash
  then. A software renderer can need that time on a busy machine, while it compiles the first
  shaders, so it may take as long as it wants.
* Swap chains for DirectComposition, which have no window. DXVK presents them to a hidden window,
  and `dcomp.dll` tells `win32u` where the contents of that window belong. Surfaces of
  DirectComposition are textures that `dcomp.dll` copies to such a swap chain with each commit.
  Popups that have no contents of their own (`WS_EX_NOREDIRECTIONBITMAP`) need an alpha channel where
  the visuals leave something free. `dcomp.dll` mixes the visuals of such windows itself and hands
  `win32u` an image, which appears like the contents of a layered window.
* The interfaces that WinUI 3 programs ask the device for, whose compositor comes with the program.
* Swap chains with alpha are mixed with a background colour when they are presented. X11 can't blend
  the hidden windows, so `dcomp.dll` looks up which colour is behind the contents and tells DXVK. The
  values are mixed as they are stored (gamma-encoded), as Windows does. When the colour changes, the
  last image is shown again.
* A minimized full screen window of Direct3D 9 has no client area. Games look at that to see that they are minimized.
* DXVK's threads keep their DLL loaded. Programs unload `d3d9.dll` while a device is still there, and then the threads ran into code that was gone.
* `Present1()` with dirty rectangles, where the swap chain doesn't allow it, is refused before an image is
  taken. The next `Present()` waited for ever otherwise.
* While one thread changes to full screen, the thread of the window doesn't wait for it. The change sends
  messages to the window, and both waited for each other if its procedure used the swap chain.
* Alt+Enter changes to full screen and back, unless the program refuses it with `MakeWindowAssociation()`.
  A keyboard hook in the thread of the window does this; it sees real key strokes, not posted messages.
* `RegisterOcclusionStatusWindow()` and `RegisterOcclusionStatusEvent()`: programs stop drawing when their
  window is minimized and wait for this notice.
* `IDXGIFactory1::IsCurrent()`, `GetRestrictToOutput()` and swap chain descriptions that Windows refuses.
* Shared textures: keyed mutexes with drivers that can't share semaphores, handles with security attributes
  (which programs need for handles that child processes inherit), and `OpenSharedResourceByName()`.
* `d3d11.dll` and `dxgi.dll` have the D3DKMT functions of `gdi32.dll`, as on Windows.
* Desktop duplication (`DuplicateOutput()`, `DuplicateOutput1()`), for remote control and screen recorders. It
  reads the screen with GDI and compares it with the last image in tiles of 32x32 pixels to find what has
  changed. There are no move rectangles, the image is always B8G8R8A8, and it is never in system memory.
  The screen is read once per refresh, but for at most half of the time, and a third as often when nothing has
  changed for a second. Changes of the display mode end the duplication, as on Windows.
  On desktops that aren't on the screen it fails with `E_ACCESSDENIED`. Pointers of other processes are
  returned as an arrow, because Wine keeps the images of cursors in the process that has loaded them.
* There is a message or event right after `RegisterOcclusionStatusWindow()` or `RegisterOcclusionStatusEvent()`,
  which some programs wait for before they draw.
* `d3d11.dll` has the two functions that make devices and surfaces of the Windows Runtime. They are in `graphicscapture.dll`
  and only use DXGI, so they are the same for DXVK and Wine's Direct3D.

That compositor also puts its shaders together at run time, from functions of a compiled library.
`d3dcompiler_47.dll` does this now: every call of a function in the graph gets registers of its own,
the resources get the slots that the program asked for, and the inputs and outputs are placed as
Microsoft's linker places them, because the two shaders of a pipeline are linked one by one and
have to agree. For the 230 functions in the two libraries of that compositor the signatures were
the same as Microsoft's, and so were the pixels drawn with them (up to rounding).

`patches/vkd3d-proton` has these:

* An empty blob makes an empty pipeline library. Programs pass their cache file, which is empty at first.
* `OpenExistingHeapFromFileMapping()` keeps the memory mapped as long as the heap exists.
* Shared handles with a name or security attributes, and `OpenSharedHandleByName()`.
* The index of the back buffer starts from 0 after `ResizeBuffers()`.

### Screen capture

`Windows.Graphics.Capture` is in `graphicscapture.dll`. Each session has a thread that reads the window with `PrintWindow()` or
the monitor with `BitBlt()` and compares the picture with the last one in tiles. When something has changed, it makes a new
texture that has the picture as its initial data. So it never uses the immediate context of the program's device, which other
threads must not touch.

`PrintWindow()` for windows of other processes copies what the X server has of the window. As X only keeps what is visible,
`winex11.drv` redirects the window with XComposite when somebody reads it (automatically, so that it stays on the screen), and ends
that ten seconds after the last reader at the earliest. The program paints what was covered until then, which doesn't raise the window.

Without a monitor, `CreateForMonitor()` gives an item for all displays.

A copy of the screen shows windows with the affinity `WDA_MONITOR` in black, and leaves windows with `WDA_EXCLUDEFROMCAPTURE` out:
what is behind them is seen. `win32u` finds the areas (`get_protected_windows()`), copies the screen around them, and asks the driver for
the picture without these windows (`GetScreenImage`). `winex11.drv` goes through the windows of the X server from the lowest to the topmost and
draws them with XRender, with their opacity and shape. With a compositor it has the contents of all of them. Without one the windows are redirected
as above, so the first copy after a window was covered can have black parts until the program has painted them. Other drivers don't have the
function; there such windows are black.
