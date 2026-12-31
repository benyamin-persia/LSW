# LSW - Linux Subsystem for Windows

Run Windows executables and DLLs on Linux as if they were native programs:

```
$ ./setup.exe
$ ./tool.exe --help | grep output
$ ./library.dll ExportedFunction arguments
```

[![Two minutes of LSW: a race in SuperTuxKart, drawn by Direct3D 9 on Vulkan](docs/demo/poster.jpg)](docs/demo/lsw-demo.mp4)

*[A video of two minutes](docs/demo/lsw-demo.mp4): the module, programs, a driver, Direct3D 9, 11 and 12.
[How it was recorded](docs/demo/README.md)*

LSW is WSL turned around. A kernel module, `lsw.ko`, gives Windows code the kernel
services it expects, underneath the Windows user space that Valve's Proton
provides. Direct3D 8 to 12 are translated to Vulkan.

* i386 and x86-64 programs, reporting to be the Windows version you choose, from
  Windows 7 to 11
* `.exe` files are executable files: from a shell, from scripts, from other
  programs, by double click
* events, mutexes, semaphores, waits and I/O completion ports are in the kernel,
  and mostly not even there: when nobody has to wait, they are one atomic
  instruction in shared memory
* what is left to `wineserver`, Wine's server process, is asked in one system call that
  returns with the answer, in place of four and two pipes
* NT system calls that programs make themselves go straight to the implementation,
  without a signal or a seccomp filter
* kernel drivers (`.sys`) that serve programs run in a process of their own, see below
* everything goes on working, as in Proton, on kernels where the module is not loaded

**This is new software.** Read [docs/STATUS.md](docs/STATUS.md) for what has been
tested and what has not, before relying on it. It is built on Proton and runs what
Proton runs; not every Windows program is among that.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how it works,
[docs/BENCHMARKS.md](docs/BENCHMARKS.md) what it gains.

## Requirements

* x86-64, Linux 6.8 or later with `CONFIG_FTRACE` and kernel headers. Secure Boot
  needs the module to be signed, which DKMS does if it has been set up to.
* a Vulkan 1.3 driver for Direct3D
* fonts for Chinese, Japanese or Korean if programs need them, for example `fonts-noto-cjk`
* to build: gcc, mingw-w64 for both architectures, meson, ninja, glslang, flex,
  bison, autoconf, and the development files Wine needs. On Ubuntu 24.04:

```
sudo apt install build-essential dkms linux-headers-$(uname -r) flex bison autoconf \
  gcc-mingw-w64 g++-mingw-w64 meson ninja-build glslang-tools git curl python3 \
  libx11-dev libxext-dev libxrandr-dev libxi-dev libxcursor-dev libxfixes-dev \
  libxinerama-dev libxcomposite-dev libxdamage-dev libxxf86vm-dev libwayland-dev libxkbcommon-dev \
  libvulkan-dev libgl-dev libegl-dev libfreetype-dev libfontconfig-dev libpulse-dev \
  libasound2-dev libgnutls28-dev libdbus-1-dev libudev-dev libusb-1.0-0-dev libsdl2-dev \
  libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev libcups2-dev libunwind-dev
```

## Installing

```
make fetch           # Wine, DXVK, vkd3d-proton, dxvk-nvapi and Microsoft's driver framework, at fixed versions
make                 # takes about an hour
sudo make install    # to /opt/lsw, /usr/bin/lsw and DKMS
lsw status
```

`sudo make uninstall` removes it.

## Using it

Run programs directly, or with `lsw`:

```
lsw program.exe arguments     the same as ./program.exe arguments
lsw script.cmd arguments      a script (also .bat, .vbs, .js, .wsf), an installer (.msi, .msix) or a link (.lnk)
lsw cmd                       a program that comes with Windows
lsw wine winecfg              Wine's own tools: winecfg, regedit, msiexec, wineboot ...
lsw status                    what is installed, and whether it is in use
lsw kill                      end all Windows programs in the prefix
```

Programs find their `C:` drive in `~/.local/share/lsw/prefix`, or where `LSW_PREFIX`
says. These variables turn things off when looking for the cause of a problem:

| | |
|---|---|
| `LSW_DISABLE=1` | do not use the module |
| `LSW_PIPES=1` | use the module, but not for requests to `wineserver` |
| `LSW_WINED3D=1` | Direct3D on OpenGL (Wine's) instead of Vulkan |
| `LSW_NVAPI=0` | hide NVIDIA's interface for DLSS and Reflex; `LSW_NVAPI=1` shows it without such a card, too |
| `WINEDEBUG=...`, `DXVK_LOG_LEVEL=...`, `VKD3D_DEBUG=...` | as in Wine, DXVK and vkd3d-proton |

### Parts of Windows that are not included

Windows PowerShell has no free implementation. On its own, `powershell` runs only simple scripts, like those of setup
programs and batch files: files, registry, services, processes, archives, downloads. A script that needs more than that is
ignored as a whole; `WINEDEBUG=fixme+powershell` shows what it needs. PowerShell 7 has the same language and most of the
commands. Once it is installed in the prefix, `powershell` runs it, also for the scripts and setup programs that call it:

```
lsw msiexec /i PowerShell-7.4.6-win-x64.msi /qn      # from https://github.com/PowerShell/PowerShell/releases
```

Some programs need libraries that Windows has always had but that only Microsoft may give away: the runtime of Visual
Basic 6 (`msvbvm60.dll`) and the first MFC (`mfc42.dll`), or the fonts of Windows. If you have an installation medium of
Windows 7 or later, or an installed Windows, LSW can take them from there:

```sh
lsw windows-setup --dry-run Win10_22H2_x64.iso       # only shows what it would do
lsw windows-setup Win10_22H2_x64.iso
lsw windows-setup /mnt/windows visualbasic gdiplus   # an installed Windows, and only these groups
```

It reads the `.iso` itself, without mounting it, and also `install.wim`, `install.esd` and `install.swm`. You need a license
of Windows that covers this use; LSW neither downloads anything nor accepts a license for you. Only 64-bit and 32-bit
Windows for x86 processors can be used, not the one for ARM64.

By default it takes the fonts, color profiles, the instruments of DirectMusic, the first MFC, the runtime of Visual Basic 6,
`msxml3` and `msxml6`, `d3dcompiler_47`, `esent`, `uiribbon` and `msdelta`. `lsw windows-setup --list` shows what else there
is, and what stays that of LSW and why. A library is only taken if all functions that it needs are there, and only stays if it
can be loaded and registered; you are told what was left out. In the prefix these libraries are then preferred to those of LSW, and,
as on Windows, a program's own copy of such a library is preferred to both.

`lsw windows-setup --status` shows what is set up, and `lsw windows-setup --remove` puts back what was there before. New
versions of LSW leave these files as they are. Each prefix has its own; for the one of a game of Steam, set `LSW_PREFIX`.

**This has not been tried with files of a real Windows yet**, only with images and libraries made for its tests. So look at what
`--dry-run` says, and remove the files again if a program works worse with them.

Without such a medium, [Winetricks](https://github.com/Winetricks/winetricks) gets some of these libraries from Microsoft, if you
agree to their licences, and it works with LSW:

```sh
lsw kill
WINE=/opt/lsw/bin/wine WINESERVER=/opt/lsw/bin/wineserver WINEPREFIX=~/.local/share/lsw/prefix winetricks vb6run mfc42
```

## Kernel drivers

Programs can install and start drivers for Windows, 32-bit and 64-bit. Each runs in a
process of its own, with the rights of the user, and never in the Linux kernel: a bug in
it, or a program that abuses it, cannot take the machine down or take it over. Only the
drivers of devices share a process, because several of them work on one device. Inside
that process a driver finds the kernel functions that it expects, can use the memory of the
programs that call it, and is told about new processes, threads, images and handles.

Drivers that are written for Microsoft's Kernel-Mode Driver Framework (KMDF), as most newer
ones are, run on that framework itself: Microsoft has published its source, and LSW builds
it. Drivers for plug and play devices work too, with `.inf` files, the driver store, and
buses that have devices of their own. `lsw pnputil` lists, adds and removes drivers, and
restarts devices. Drivers for versions 1 and 2 of the User-Mode Driver Framework (UMDF) run on the same
framework. Setup programs for drivers have to be 64-bit, as on 64-bit Windows. Virtual game controllers of ViGEmBus, for example, show up in games, and
HidHide can hide controllers from them. PawnIO, which programs for monitoring hardware use today, installs
and runs its signed modules; see below for the access to the hardware.

File system filters (minifilters), which security software, encryption and monitoring programs
install, are asked about what Windows programs do with files, and can refuse, change or redirect
it. They don't see what Linux programs do, and don't protect files from them. `fltmc` loads,
lists and unloads them, as on Windows. In the same way, drivers can watch and control what
programs do with the registry. Process Monitor, for example, uses both to show what a program does.

Drivers can also bring file systems of their own. WinFsp and Dokan, on which SSHFS-Win, rclone and many
others are built, install with their own setup programs, and their drives, folders and network shares
work in all Windows programs, `net use` included. Linux programs don't see them.

Network drivers work without a network card of their own: virtual adapters of VPN clients, also of those from the time of
Windows XP and the current ones for Microsoft's NetAdapterCx, protocols that capture and send
frames, as WinPcap does, and filters between an adapter and everything that uses it. They are installed as on Windows, from `.inf` files,
by setup programs or with `lsw netcfg`.

Scripts and setup programs often run the small command line programs of Windows. LSW brings along more of them than
Wine does, such as `robocopy`, `curl`, `icacls`, `certutil`, `wmic`, `schtasks` and `powercfg`; see [docs/STATUS.md](docs/STATUS.md) for what is missing.

Virtual serial ports work too: com0com makes pairs of connected ports for programs that expect a device at `COM5`.

Network adapters that a driver makes, such as the TAP adapter of OpenVPN or those of Wintun, become network
interfaces of Linux with the names `lsw0`, `lsw1` and so on. So a VPN client for Windows works for the whole machine, Linux
programs included, like one for Linux. The administrator has to allow it, for the members of a group:

```sh
sudo groupadd -f lsw-net && sudo usermod -aG lsw-net "$USER"      # and log in again
sudo chown root:lsw-net /opt/lsw/bin/lsw-net && sudo chmod 750 /opt/lsw/bin/lsw-net
sudo setcap cap_net_admin,cap_net_raw,cap_bpf+ep /opt/lsw/bin/lsw-net
```

`sudo make install NET_GROUP=lsw-net` does the last two, and later versions keep it. **Members of the group,
and every Windows program that they run, can then read and change the traffic of this machine and send it where they
want**, as anybody can who installs a VPN client or a packet filter. They can't change the interfaces that Linux has
itself. Name servers that a VPN brings along are used where systemd-resolved is in charge of them.

WireGuard for Windows and its own driver work, too, with the encryption and the sockets in the driver as on Windows, and so does OpenVPN's
for data channel offload, which is several times as fast as OpenVPN with TAP. (On Linux, the WireGuard
that Linux has is faster; this is for programs that bring theirs along.)

The same right lets drivers look at packets: WinDivert, and programs that are built on it such as GoodbyeDPI, can read, block,
change and make up the IP packets of the machine, those of Linux programs included. Each packet then takes a detour through
the driver and often through the program too, which costs a lot of speed while such a program runs. Its rules go away with it,
also when it crashes. Filter drivers for network adapters work in the same way with Ethernet frames (this needs Linux 6.6).

Programs that capture traffic can do that with the driver of WinPcap or Win10Pcap, on the Ethernet interfaces of Linux. The
driver gets the frames of an interface as they are, and can send some. This, too, is for the members of the group above.

Virtual sound cards work as well, for example Scream, which sends the sound over the network. Programs of the same
prefix can choose them next to the devices of Linux. Linux programs can't use them.

Drivers can also decide about the connections of the prefix's Windows programs, as application firewalls and the split tunnelling
of VPN clients do: allow or block them, or lead them elsewhere. They can read and change the data of new TCP connections, too, as
the web protection of antivirus software does. No access rights are needed for that.

Rules of the Windows Firewall that block something, and filters that programs add to the Windows Filtering Platform, such
as the "kill switch" of a VPN client, apply to the Windows programs of the same prefix. **They don't apply to Linux programs,
and they are no protection against a program that means harm**, because it can go around them. Name lookups are not covered
either, which Linux does for the Windows programs, nor what drivers send themselves. Unlike on Windows, connections from outside are allowed unless something
blocks them. To protect the machine, use the firewall of Linux.

Programs that talk to USB devices themselves, such as tools that flash, configure or debug a
device with WinUSB or libusb, need access to it. Linux gives it only to root, unless a rule says
otherwise. For a device with the ID 1234:5678, which `lsusb` shows:

```sh
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="1234", ATTR{idProduct}=="5678", TAG+="uaccess"' |
	sudo tee /etc/udev/rules.d/70-my-device.rules
sudo udevadm control --reload && sudo udevadm trigger
```

By default drivers do not reach any hardware except USB and HID devices. Tools for monitoring,
tuning and flashing need more than that, and the administrator can let them have it with a
parameter of the module:

| `hw=` | Drivers can |
|-------|-------------|
| `off` | do nothing; this is the default |
| `sensors` | read the processor's clock and temperature registers and identify PCI devices |
| `full` | use I/O ports, processor registers, PCI configuration space and device memory |

```sh
echo 'options lsw hw=sensors' | sudo tee /etc/modprobe.d/lsw.conf
# only root can open the device, unless you say otherwise; this is for a group "lsw-hw"
sudo groupadd -f lsw-hw && sudo usermod -aG lsw-hw "$USER"
echo 'KERNEL=="lsw-hw", GROUP="lsw-hw", MODE="0660"' | sudo tee /etc/udev/rules.d/70-lsw.rules
```

It takes effect when you start the machine again; `lsw status` shows whether it did.

Another parameter, `max_user_mb=`, limits how much memory of the kernel one user can occupy through
`/dev/lsw`, for example with messages that no program collects, or events that it never closes (1 KB each). The default is an eighth of
the RAM. Programs get the error "not enough memory" then.

**Treat `full` like root access.** Whoever may open `/dev/lsw-hw` then, and any Windows
program they run, can break the machine for good, for example by overwriting its firmware,
and could take it over. The module refuses access to RAM, to registers that the kernel
depends on, and to devices that write to RAM on their own, but that does not make it safe.
If the kernel is locked down, as it is with Secure Boot on many distributions, only reading
processor registers and PCI configuration space remains.

What does not work: drivers that need interrupts or DMA, which most drivers for PCI cards
do, and drivers that look into undocumented structures of the Windows kernel, or patch it. Drivers
that sit between a network adapter and Windows and change its traffic, and file systems for disks that bring their
own metadata cache, need parts of the Windows kernel that LSW does not have yet.

## Games of Steam

`make install` registers LSW as a compatibility tool of Steam. Restart Steam, then choose
LSW in the properties of a game, under Compatibility. If LSW was installed in another way,
`lsw steam install` does this for one user. Lutris and Heroic can run the tool, too: it is
`/usr/share/steam/compatibilitytools.d/lsw/proton` and takes the same arguments and
variables as Proton's (`PROTON_LOG=1`, `PROTON_USE_WINED3D=1`, ...).

Games talk to the Steam client through a library of Proton that LSW cannot contain, as it
is under the license of the Steamworks SDK. So LSW takes it from an installed Proton 10 or
later; install "Proton Experimental" in Steam if there is none. `lsw steam` tells which one
it uses, and `LSW_PROTON=<directory>` chooses another. Without one, games run without Steam.

A game's prefix is in Steam's `compatdata`, where Proton has it. To switch between the two,
it is safest to delete that prefix first, after saving games that aren't in the cloud.

The Steam of Flatpak and Snap cannot use LSW, as it does not see `/opt/lsw`.

The Steam client itself and real games have not been tested yet, only the way from a Windows
program through Proton's library to a stand-in for the client.

## Anti-cheat systems

EasyAntiCheat and BattlEye have clients for Linux. Steam distributes them as "Proton
EasyAntiCheat Runtime" and "Proton BattlEye Runtime"; LSW finds them in the libraries of
Steam, Lutris and Heroic, and `lsw status` shows whether it did. They work in the games
whose developers have enabled them, and in no others. Most of these games have to be
started by Steam, see above.

Systems that check that they run on a genuine Windows kernel, such as Vanguard or
Ricochet, do not work. LSW does not pretend to be one: that would be circumventing them,
and get players banned. Only their makers can change this.

## Testing

`make check` runs the module's and the Windows tests in a virtual machine, so that a
bug cannot take the host down. `tests/wine/run.sh` runs Wine's conformance tests with
LSW and with the stock ntsync driver and compares the results.

## Security

`/dev/lsw` is, like `/dev/ntsync`, open to all users. Windows programs are not
sandboxed: they run with the rights of the user who starts them, and `Z:` is the whole
file system. With the module loaded, *executing* an untrusted `.exe` is as easy, and as
dangerous, as executing an untrusted ELF file.

Unless the administrator has allowed them to access hardware, see above, drivers have no
more rights than the programs of the same user. So a driver that refuses
access to a process protects it from other Windows programs only, not from Linux ones.

## License

The kernel module is GPL-2.0. The launcher, scripts, tests and Wine patches are
LGPL-2.1-or-later, like Wine. DXVK is under the zlib license, vkd3d-proton under
LGPL-2.1, dxvk-nvapi, Microsoft's driver framework (`kmdf/LICENSE.MIT`) and Microsoft's library SymCrypt in Wine
(`libs/symcrypt`) and the texts of the errors of `esent.dll` under the MIT license, and the fonts, which are the
Liberation fonts under the names that Windows uses, under the SIL Open Font License, and the icons of the
Uno Platform under the Apache License 2.0. The list of games in `tools/steam-games.h` comes from Proton, under a BSD
license. Wine's header `mi.h` is that of mingw-w64, in the public domain. The list of certificate
authorities that vouch for signed programs (`signing-roots.sst`) comes from the [Common CA Database](https://www.ccadb.org)
under the Community Data License Agreement – Permissive – Version 2.0 (`scripts/CDLA-Permissive-2.0.txt`).
